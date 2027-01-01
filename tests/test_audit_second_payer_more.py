"""
The weekly self-audit's second payer and open balance (selfcheck._cov_secondary, _second_end and _Facts), made to agree
with detection (detect.Detector.run_secondary_not_billed) for the same money: the catalog's SB14, SB6, SB15, SB16 with its
other findings 4 and 12, SB7 with other finding 3, SB1 with OB1, and SB17 with OB7 (plans/progress/money-gaps.md, "A
second payer never billed and an open balance"; readers/reproduce_second_payer.json). Part B, how the audit holds and
counts these lines: SB5 with OB3, SB11 with OB4 and SB20, other finding 2, SB19, SB8, other finding 5, SB2 with OB2 and
SB21.

Two kinds of tests. The audit's own rule on rows written straight into the store (tests/test_selfcheck.py's builders), on
the server's file store, the compact store and its image (the kind fixture). And the readers' scenarios, each turned into
a test of the fixed behaviour: EMA's reports read through the real readers and the posting ledger, the Detector run as
the cycle runs it, then the self-audit, on the file store, the compact store and its image (the w fixture).

Invented data only: ZZ00T bills, invented payers, checks and patients (tests/ema_fixtures.py).
"""
from __future__ import annotations

import datetime as dt
import json

import pytest

from remitwatch import actions, ema_checks as ec, ema_ledger as el, ema_reports as er, selfcheck as sc, silence, states, story
from remitwatch.detect import Detector
from remitwatch.store import Store
from tests import ema_fixtures as F
from tests import test_ema_wiring as WR
from tests.test_audit_money_rules import kind, named  # noqa: F401  (kind: the file store, the compact store and its image)
from tests.test_audit_more_denials import send as send_837
from tests.test_selfcheck import CAN_SERIALIZE, add_item, ema_line, payment, remit

D = dt.date
P = F.PAYERS
SVC = "2026-03-02"
NEXT = ("secondary_not_billed", "open_balance_in_window")
CIGNA = "CIGNA TEST PLAN"           # a commercial second payer: 90 days, its rule does not say how it counts a second claim
TODAY = "2026-05-10"                # 37 days after EMA posted the first payer's payment (April 3), inside Cigna's 90 days
EMPTY = {"gap": [], "listed": [], "held": [], "past_window": []}
# EMA's word on the claim and its line, as the two rules that read a next payer's $0 answer divide it (its money is counted
# once, by one of them). While EMA holds money open on the line, a denial of the share is the denials row's
# (second_payer_denied: the review of the denials, critic-4), a line of its own or, where no payer owes it, counted apart
# there: on a claim EMA has open ('pending') and on one it calls paid, by the first payer's payment ('paid'), since that
# status is the whole claim's and carries no date (B of the release review). 'closed', EMA calls the claim paid and holds
# nothing open on the line: the denials' rules leave it out, and the note on the $0 answers keeps the denial in sight. An
# answer that denies nothing (the share on its own deductible) is the note's on each
SAYS = ("pending", "paid", "closed")
OPEN = ("pending", "paid")
EMA_STATUS = {"pending": "Payment Pending", "paid": "Resolved/Paid"}
F_ITEM = "f" * 24
_N = iter(range(1, 10_000))


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setattr(er, "CLAIM_HOST_SUFFIX", F.HOST_SUFFIX)
    monkeypatch.setenv("REMITWATCH_MODE", "server")
    monkeypatch.setenv("REMITWATCH_EMA_STRICT", "1")
    for k in ("VERCEL", "VERCEL_ENV", "REMITWATCH_EMA_REPORTS", "REMITWATCH_EMA_CLAIM_URL", "REMITWATCH_EMA_PAYER_ALIASES",
              "REMITWATCH_EMA_LEDGER", "REMITWATCH_EMA_REPORT_KEEP", "REMITWATCH_EMA_CLOSES", "REMITWATCH_STATE_DIR",
              "REMITWATCH_TODAY", "REMITWATCH_MEMORY_BUDGET_MB", "REMITWATCH_MAX_SECONDS", "REMITWATCH_CYCLE_BUDGET_SECONDS",
              "REMITWATCH_STALE_DAYS", "REMITWATCH_AUDIT_GAP_CENTS", "REMITWATCH_AUDIT_WASTED_ITEMS"):
        monkeypatch.delenv(k, raising=False)
    ec._LAST_POST.clear()
    states._RESPONSE_CACHE.clear()
    states._RECOVERY_CACHE.clear()
    sc._GROUPS.clear()


# ====================================================================================== the audit's own rule (kind)
def first(c, n: int, *, adjs: list | None = None, paid: float = 90, paid_on: str = "2026-04-01", status: str = "1",
          payer: str = "TESTCARE HEALTH", payer_id: str = "TC001", cfi: str = "CI", carrier: str | None = None, svc: str = SVC,
          code: str = "99213", charge: float = 150) -> str:
    """The first payer's 835 for bill n: by default $90 paid of a $150 99213 on April 1, CO-45 $30 and the patient's $30
    coinsurance (PR-2). `carrier`: the carrier the remittance says it sent the claim on to (NM1*TT). Returns the line."""
    adjs = [("CO", "45", 30), ("PR", "2", 30)] if adjs is None else adjs
    lk = remit(c, paid_on, f"ZZ00T{n:04d}C001", [(code, charge, paid, adjs, svc)], payer=payer, payer_id=payer_id,
               status=status, cfi=cfi)[0]
    if carrier is not None:
        c.execute("UPDATE claims SET crossover_carrier_name = ? WHERE claim_key = (SELECT claim_key FROM lines WHERE line_key = ?)",
                  (carrier, lk))
        c.commit()
    return lk


def ema(c, n: int, *, second: str | None = CIGNA, ins_paid: int = 9000, balance: int = 3000, posted: str = "2026-04-03",
        pat: int = 0, group: str = "Testcare Health", kind_: str = "commercial", primary: str = "TESTCARE HEALTH",
        svc: str = SVC, code: str = "99213", says: str = "pending", **kw) -> None:
    """EMA's line of bill n (EMA claim 500 + n): the first payer's payment posted on `posted` (an 835's check), `second`
    on file as the second payer, `balance` open, `pat` what the patient paid on the line (pat_paid_joined), `says` EMA's
    status of the claim (its class: SAYS; 'closed' is a claim it calls paid with nothing left open)."""
    link = 500 + n
    if says == "closed":
        says, balance = "paid", 0
    ema_line(c, link, svc=svc, cpt=code, bill=f"ZZ00T{n:04d}", secondary_payer=second, primary_payer=primary,
             payer_group=group, payer_kind=kind_, ins_paid=ins_paid, balance=balance, pat_paid_joined=pat,
             last_ins_paid=posted if ins_paid else None, status_class=says, first_charge_posted=svc, **kw)
    if ins_paid:
        payment(c, link, posted, ins_paid, svc=svc, cpt=code, in_835=1, payer=primary)


def lines(c, today: str = TODAY) -> dict:
    """The self-audit on `today`, and its lines of the two next-payer kinds in each list: {list: [(key, category,
    reason, cents, deadline)]} (what nothing on file can judge yet only where there is any: 'unseen')."""
    sc.self_audit(c, today=today, force=True)
    got = {lst: sorted((x["key"], x["category"], x["reason"], int(x["cents"]), x["deadline"])
                       for x in sc.audit_lists(c, lst, limit=10_000) if x["category"] in NEXT)
           for lst in ("gap", "listed", "held", "unseen", "past_window")}
    return {lst: v for lst, v in got.items() if v or lst != "unseen"}


def cents_of(got: dict) -> list[int]:
    """The dollars of every next-payer line the audit counts, in whichever list."""
    return sorted(x[3] for lst in got.values() for x in lst)


# ----------------------------------------------------------------------------- SB14: the spending account's offset
@pytest.mark.parametrize("adjs,paid,want", [
    ([("CO", "45", 30), ("PR", "2", 30), ("PR", "187", -30)], 120, []),             # the account paid the whole share
    ([("CO", "45", 30), ("PR", "2", 30), ("PR", "187", -29)], 119, []),             # $1 left: no second payer's money
    ([("CO", "45", 30), ("PR", "2", 30), ("PR", "187", -28.99)], 118.99, [101]),    # $1.01 left
    ([("CO", "45", 30), ("PR", "2", 30), ("PR", "187", -20)], 110, [1000]),         # the account paid $20 of the $30
    ([("CO", "45", 30), ("PR", "2", 30)], 90, [3000]),                              # no account: the whole share
    ([("CO", "45", 30), ("PR", "1", 10), ("PR", "3", 20), ("PR", "187", -5)], 95, [2500]),   # a deductible and a copay
])
def test_SB14_the_share_is_what_the_spending_account_left_of_the_patients_share(kind, adjs, paid, want):
    """The first payer put the patient's share on PR 1, 2 or 3 and took the part the patient's spending account paid
    through it off again (PR-187, a negative amount), as detection's share reads it (detect.SNB_SHARE): the second payer
    is owed what is left, and nothing at $1 or less. EMA posted only the plan's $90 and still holds $30 open: an open
    balance is no second payer's money."""
    c = kind.conn
    first(c, 8, adjs=adjs, paid=paid)
    ema(c, 8)
    kind.reopen()
    assert cents_of(lines(kind.conn)) == want


def test_SB14_a_reprocessing_that_moved_the_share_to_the_account_leaves_nothing(kind):
    """The first payer paid $90 and left $30 coinsurance, then reversed its answer (status 22) and paid again with the
    share set off by the spending account (PR-187): the share nets to nothing over the three answers. EMA posted only the
    first payment and holds $30."""
    c = kind.conn
    first(c, 8)
    first(c, 8, paid_on="2026-04-10", status="22", paid=-90, charge=-150, adjs=[("CO", "45", -30), ("PR", "2", -30)])
    first(c, 8, paid_on="2026-04-10", paid=120, adjs=[("CO", "45", 30), ("PR", "2", 30), ("PR", "187", -30)])
    ema(c, 8)
    kind.reopen()
    assert lines(kind.conn) == EMPTY


@pytest.mark.parametrize("balance,want", [(5000, [4000]), (3500, [3500])])
def test_SB14_a_spending_account_amount_above_zero_adds_to_the_share(kind, balance, want):
    """The 835 put $10 on PR-187 above zero (more of the patient's share for the spending account, nothing set off):
    the share is PR 1-3 and 187 net, $40, as detection's owed reads it (detect.SNB_SHARE), never more than EMA's
    balance. Read by PR 1-3 alone it was $30."""
    c = kind.conn
    first(c, 8, adjs=[("CO", "45", 30), ("PR", "2", 30), ("PR", "187", 10)], paid=80)
    ema(c, 8, ins_paid=8000, balance=balance)
    kind.reopen()
    assert cents_of(lines(kind.conn)) == want


# ----------------------------------------------------------------------------- SB6: the patient paid the share
@pytest.mark.parametrize("pat,balance,want", [
    (3000, 3000, []),           # the patient paid the share; EMA's $30 open is the first payer's write-down, never posted
    (2900, 3000, []),           # $1 left: no second payer's money
    (2899, 3000, [101]),        # $1.01 left
    (1000, 2000, [2000]),       # the patient paid $10: the $20 left (EMA's balance says the same)
    (1000, 5000, [2000]),       # the patient paid $10 and EMA never posted the write-down: still the $20 left
    (-500, 3000, [3000]),       # a refund to the patient pays none of the share
    (-500, 5000, [3000]),       # nor does it add to it, with more open than the share
])
def test_SB6_what_the_patient_paid_on_the_line_comes_off_the_share(kind, pat, balance, want):
    """Detection's owed is the share less what EMA shows the patient paid on the line (pat_paid_joined); the audit reads
    the share the same way, so a balance EMA holds only because it never posted the first payer's write-down is no second
    payer's money."""
    c = kind.conn
    first(c, 8)
    ema(c, 8, pat=pat, balance=balance)
    kind.reopen()
    assert cents_of(lines(kind.conn)) == want


def test_SB6_the_patients_payment_pays_the_patients_share_never_the_next_payers_209_money(kind):
    """The first payer paid $90 of $180, wrote $30 off (CO-45), left $30 coinsurance (PR-2) and put $30 on OA-209 (the
    patient cannot be billed for it; a next payer may be). The patient paid $40 and EMA posted nothing else ($50 open):
    the share is paid (and $10 over, the patient's credit), the $30 of 209 money is still the next payer's question
    (SB4), never cut by the patient's payment."""
    c = kind.conn
    first(c, 8, charge=180, adjs=[("CO", "45", 30), ("PR", "2", 30), ("OA", "209", 30)])
    ema(c, 8, pat=4000, balance=5000, charges=18000, ins_charges=18000)
    kind.reopen()
    assert cents_of(lines(kind.conn)) == [3000]


# ----------------------------------------------------------------------------- SB15: the patient named as the second payer
@pytest.mark.parametrize("second,want", [
    ("SELF PAY", []),
    ("PATIENT RESPONSIBILITY", []),
    ("CASH", []),
    ("Private  Pay", []),               # detection reads the name with its spaces made single
    ("NO INSURANCE ON FILE", []),
    ("Uninsured", []),
    (CIGNA, [3000]),                    # a plan: the share is its money
])
def test_SB15_the_patient_named_as_the_second_payer_is_no_payer_to_bill(kind, second, want):
    """EMA's second payer on file names the patient (self pay, cash, no insurance): detection's rule makes no item of the
    share (detect.SELF_PAY) and the audit, reading the name by the same pattern (codes.SELF_PAY), counts no line."""
    c = kind.conn
    first(c, 8)
    ema(c, 8, second=second)
    kind.reopen()
    assert cents_of(lines(kind.conn)) == want


def test_SB15_money_on_209_with_the_patient_as_the_second_payer_is_no_ones_to_bill(kind):
    """The first payer put $30 on OA-209 (the patient cannot be billed for it; a next payer may be) and EMA wrote it off.
    With the patient on file as the second payer there is no next payer to bill it to; with Cigna on file the audit
    still counts it (whether that money is a next payer's stays the owner's question, SB4)."""
    c = kind.conn
    for n, second in ((8, "SELF PAY"), (9, CIGNA)):
        first(c, n, adjs=[("CO", "45", 30), ("OA", "209", 30)])
        ema(c, n, second=second, balance=0)
    kind.reopen()
    got = lines(kind.conn)
    assert [(x[0].split("|")[0], x[2], x[3]) for lst in got.values() for x in lst] == [
        ("ZZ00T0009", "209_to_second_payer", 3000)], got


def test_SB15_one_pattern_for_both_sides():
    """Detection's self-pay test and the audit's are one pattern (codes.SELF_PAY): neither module keeps a copy of its
    words (Python's own cache would hand back the same object for a copy compiled twice), so the two can never drift
    apart."""
    import inspect
    from remitwatch import codes, detect
    assert detect.SELF_PAY is codes.SELF_PAY
    for mod in (detect, sc):
        assert "SELF|PATIENT" not in inspect.getsource(mod), mod.__name__
    assert all(codes.SELF_PAY.search(x) for x in ("SELF PAY", "Patient", "cash", "PRIVATE PAY", "No Insurance", "UNINSURED"))
    assert not any(codes.SELF_PAY.search(x) for x in (CIGNA, "TESTCARE HEALTH", "TEST MEDIGAP LIFE", "OTHERPLAN HEALTH"))


# ----------------------------------------------------------------------------- SB16: one Medicaid test for both sides
ALIAS = {"Invented State Plan": "Medicaid KY"}      # the owner's EMA payer alias: an invented plan read as Kentucky Medicaid


@pytest.mark.parametrize("second,alias,want", [
    ("INVENTED STATE PLAN", True, []),              # Medicaid by the owner's alias alone (payer_group_of)
    ("Invented  state plan", True, []),             # the alias reads the name whatever its case and spacing
    ("INVENTED STATE PLAN", False, [3000]),         # with no alias the same name is a plan to bill
    ("PASSPORT HEALTH PLAN TEST", False, []),       # a Medicaid brand (codes.MEDICAID_BRANDS)
    ("AETNA BETTER HEALTH TEST PLAN", False, []),   # a Medicaid brand the payer name rules read as Aetna's
    ("UHC COMMUNITY PLAN TEST", False, []),
    ("MEDICAID TEST STATE", False, []),             # the word Medicaid
    ("PASSPORT BY TEST HEALTHCARE", False, []),     # Passport under another name, as the audit has always read it
    ("TEST HEALTHY HORIZONS PLAN", False, []),
    ("AETNA TEST PLAN", False, [3000]),             # Aetna's commercial plan: a second payer to bill
    (CIGNA, False, [3000]),
])
def test_SB16_a_medicaid_second_payer_is_read_by_the_one_test_both_sides_call(kind, monkeypatch, second, alias, want):
    """Medicaid as the second payer pays the share only up to its own rate and its member cannot be billed: no second
    payer's money. The audit reads the name by the one test detection's rule calls (ema_reports.medicaid_payer): the
    owner's and learned aliases (payer_group_of), the payer name rules, the Medicaid brands, and the words the audit has
    always read as Medicaid."""
    if alias:
        monkeypatch.setenv("REMITWATCH_EMA_PAYER_ALIASES", json.dumps(ALIAS))
    c = kind.conn
    first(c, 8)
    ema(c, 8, second=second)
    kind.reopen()
    assert cents_of(lines(kind.conn)) == want


def test_SB16_209_money_with_a_medicaid_second_payer_is_skipped_as_it_always_was(kind, monkeypatch):
    """The first payer put $30 on OA-209 and EMA wrote it off. The Medicaid test skips a Medicaid second payer's 209
    money as it always has (the word Medicaid), now by the owner's alias and a Medicaid brand too; with Aetna's
    commercial plan on file the audit still counts it (whether a next payer that is not Medicaid owes it stays the
    owner's question, SB4)."""
    monkeypatch.setenv("REMITWATCH_EMA_PAYER_ALIASES", json.dumps(ALIAS))
    c = kind.conn
    for n, second in ((8, "INVENTED STATE PLAN"), (9, "AETNA BETTER HEALTH TEST PLAN"), (10, "MEDICAID TEST STATE"),
                      (11, "AETNA TEST PLAN")):
        first(c, n, adjs=[("CO", "45", 30), ("OA", "209", 30)])
        ema(c, n, second=second, balance=0)
    kind.reopen()
    got = lines(kind.conn)
    assert [(x[0].split("|")[0], x[2], x[3]) for lst in got.values() for x in lst] == [
        ("ZZ00T0011", "209_to_second_payer", 3000)], got


@pytest.mark.parametrize("name,alias,medicaid", [
    ("INVENTED STATE PLAN", True, True), ("INVENTED STATE PLAN", False, False), ("PASSPORT HEALTH PLAN TEST", False, True),
    ("PASSPORT BY TEST HEALTHCARE", False, True), ("AETNA BETTER HEALTH TEST PLAN", False, True),
    ("TEST HEALTHY HORIZONS PLAN", False, True), ("medicaid of test", False, True), ("AETNA TEST PLAN", False, False),
    (CIGNA, False, False), ("TEST MEDIGAP LIFE", False, False), ("", False, False), (None, False, False),
])
def test_SB16_the_one_medicaid_test(kind, monkeypatch, name, alias, medicaid):
    """ema_reports.medicaid_payer on its own: the owner's alias, a Medicaid brand, the word Medicaid in any case, the
    audit's own words; a commercial plan, a supplement, an empty name and none are no Medicaid plan."""
    if alias:
        monkeypatch.setenv("REMITWATCH_EMA_PAYER_ALIASES", json.dumps(ALIAS))
    assert er.medicaid_payer(kind.conn, name) is medicaid


# ----------------------------------------------------------------------------- SB7 and other finding 3: the same payer
@pytest.mark.parametrize("payer,cfi,group,kind_,second,want", [
    # the first payer itself, a duplicate entry, and spelt with two spaces
    ("TESTCARE HEALTH", "CI", "Testcare Health", "commercial", "TESTCARE HEALTH", []),
    ("TESTCARE HEALTH", "CI", "Testcare Health", "commercial", "Testcare  Health", []),
    # the first payer's company under another name
    ("BLUE CROSS TEST", "CI", "Anthem / BCBS", "commercial", "ANTHEM BLUE CROSS TEST", []),
    # a company's Medicare Advantage plan as its 835 spells it (CLP06 16) and as EMA's name rules spell it
    ("ANTHEM TEST", "16", "Anthem / BCBS Medicare Advantage", "medicare_advantage", "ANTHEM MEDICARE ADVANTAGE TEST", []),
    # the company's other kind of plan, and another company: a second payer to bill
    ("BLUE CROSS TEST", "CI", "Anthem / BCBS", "commercial", "ANTHEM MEDICARE ADVANTAGE TEST", [3000]),
    ("TESTCARE HEALTH", "CI", "Testcare Health", "commercial", CIGNA, [3000]),
])
def test_SB7_the_second_payer_on_file_is_the_first_payer_itself(kind, payer, cfi, group, kind_, second, want):
    """EMA names the first payer (or its company's same plan under another spelling) as the second payer on file:
    detection's rule matches the two by ema_checks._same_payer and makes no item, and so does the audit. A company's
    other kind of plan (its Medicare Advantage plan after its commercial one) is another payer, as detection reads it."""
    c = kind.conn
    first(c, 8, payer=payer, payer_id="FP001", cfi=cfi)
    ema(c, 8, second=second, group=group, kind_=kind_, primary="FIRST PAYER ON FILE")
    kind.reopen()
    assert cents_of(lines(kind.conn)) == want


def test_SB7_the_first_payers_company_on_file_where_no_835_answered_the_service(kind):
    """EMA shows the first payer's payment but no 835 answered the service (the audit sizes it by EMA's balance, basis
    'ema'): the second payer on file is the first payer's own company by EMA's group alone, no second payer to bill;
    another company on file still is, once the 45 days a claim the first payer may have sent on gets have passed."""
    c = kind.conn
    ema(c, 8, second="ANTHEM BLUE CROSS TEST", group="Anthem / BCBS", primary="FIRST PAYER ON FILE")
    ema(c, 9, second=CIGNA, group="Anthem / BCBS", primary="FIRST PAYER ON FILE")
    kind.reopen()
    assert lines(kind.conn, "2026-05-17") == EMPTY                  # the 44th day from EMA's posting of Apr 3
    got = lines(kind.conn, "2026-05-18")
    assert [(x[0].split("|")[0], x[2], x[3]) for lst in got.values() for x in lst] == [("ZZ00T0009", "second_payer", 3000)], got


def test_SB7_the_second_payer_is_the_first_payers_own_835_group(kind):
    """Detection matches the second payer on file against the group of the first payer's own 835 as well as EMA's group:
    EMA names Medicare plainly (its catch-all group) while the 835 and the second payer on file name its Kentucky
    contractor. Medicare is never its own second payer."""
    c = kind.conn
    first(c, 10, payer="MEDICARE OF KENTUCKY TEST", payer_id="MK001", cfi="MB", status="19", paid=72,
          adjs=[("CO", "45", 60), ("PR", "2", 18)])
    ema(c, 10, second="KENTUCKY MEDICARE TEST", group="Medicare (other)", kind_="medicare", primary="MEDICARE TEST REGION",
        ins_paid=7200, balance=1800)
    kind.reopen()
    assert lines(kind.conn, "2026-05-25") == EMPTY


@pytest.mark.parametrize("ema_paid", [7200, 0])
@pytest.mark.parametrize("payer,cfi,group,kind_,want", [
    # other finding 3: Medicare's 835 under its contractor's group, EMA's Medicare under its catch-all: one payer
    ("MEDICARE OF KENTUCKY TEST", "MB", "Medicare (other)", "medicare", [1800]),
    ("MEDICARE TEST REGION", "MB", "Medicare (other)", "medicare", [1800]),            # the same group: as before
    # a company's Medicare Advantage plan as its 835 spells it (with CLP06 16) and as EMA's name rules spell it
    ("ANTHEM TEST", "16", "Anthem Medicare Advantage", "medicare_advantage", [1800]),
    # another payer paid the line: no second payer's turn
    ("OTHERPLAN HEALTH", "CI", "Medicare (other)", "medicare", []),
    ("ANTHEM TEST", "CI", "Anthem Medicare Advantage", "medicare_advantage", []),       # the company's commercial plan
])
def test_other3_the_first_payers_own_answer_under_another_spelling_of_its_group(kind, payer, cfi, group, kind_, want, ema_paid):
    """The first payer's own 835 answer is read as its own whatever spelling of its group it comes under (ema_checks.
    _same_payer, and traditional Medicare as one payer whatever contractor answers for it), both where EMA posted its
    payment and where only the 835 shows it: compared by exact group names, Medicare's own payment under its
    contractor's name was read as another payer's and the line was in neither list, while detection lists it."""
    c = kind.conn
    first(c, 10, payer=payer, payer_id="FP001", cfi=cfi, status="19", paid=72, adjs=[("CO", "45", 60), ("PR", "2", 18)])
    ema(c, 10, second=SUP, group=group, kind_=kind_, primary="FIRST PAYER ON FILE", ins_paid=ema_paid,
        balance=1800 if ema_paid else 9000)
    kind.reopen()
    assert cents_of(lines(kind.conn, "2026-05-25")) == want


@pytest.mark.parametrize("alias,want", [(True, [3000]), (False, [])])
def test_other3_a_reason_the_first_payer_posted_under_another_name_is_its_own(kind, monkeypatch, alias, want):
    """EMA posted a reason of the first payer's (CO-45) under another of its names. Read by EMA's own name rules and the
    owner's aliases (payer_group_of, as detection reads EMA's names) and matched by ema_checks._same_payer, it is the
    first payer's own reason, not another payer's answer; with no alias the name is another payer's, as detection
    reads it too."""
    if alias:
        monkeypatch.setenv("REMITWATCH_EMA_PAYER_ALIASES", json.dumps({"Testcare Claims Office": "Testcare Health"}))
    c = kind.conn
    first(c, 8)
    ema(c, 8)
    c.execute("""INSERT INTO ema_line_reasons (link, svc, cpt, grp, code, reason_class, payer, contractual, noncontractual, rows,
                 first_posted, last_posted) VALUES (508, ?, '99213', 'CO', '45', 'routine', 'TESTCARE CLAIMS OFFICE', 3000, 0, 1,
                 '2026-04-03', '2026-04-03')""", (SVC,))
    c.commit()
    kind.reopen()
    assert cents_of(lines(kind.conn)) == want


# ----------------------------------------------------------------------------- SB1 and OB1: the second payer's last day
def one(key: str, lst: str, cents: int, day: str, category: str = "secondary_not_billed",
        reason: str = "second_payer") -> dict:
    """The audit's next-payer lists holding one line, in `lst`, with its day."""
    return {**EMPTY, lst: [(key, category, reason, cents, day)]}


K8 = f"ZZ00T0008|{SVC}|99213"
A_YEAR = "2027-04-01"                # a year from the day the first payer left the share: how long a limit nobody confirmed leaves it open (usual_limit)


@pytest.mark.parametrize("ins_paid,balance", [(9000, 3000), (0, 12000)])
@pytest.mark.parametrize("today,lst,day", [(TODAY, "gap", "2026-05-31"), ("2026-05-31", "gap", "2026-05-31"),
                                           ("2026-06-01", "gap", A_YEAR), (A_YEAR, "gap", A_YEAR), ("2027-04-02", "past_window", A_YEAR)])
def test_SB1_a_second_payer_silent_on_how_it_counts_keeps_its_limit_from_the_date_of_service(kind, today, lst, day, ins_paid,
                                                                                            balance):
    """C22 (stakes.second_limit, the owner's default of 2 Dec 2026): Cigna's 90 days, its rule silent on how it counts a
    claim it gets second, end 90 days from the date of service (May 31), as detection dates its item, never on a later day
    counted from the first payer's payment (posted in EMA on April 3, or on its 835 alone on April 1). Nobody has confirmed
    those 90 days either, so they close nothing (usual_limit): past May 31 the line stays on the table until a year from the day
    the first payer left the share, as its item stays in Work now, and is counted past its window after that day."""
    c = kind.conn
    first(c, 8)
    ema(c, 8, ins_paid=ins_paid, balance=balance)
    kind.reopen()
    assert lines(kind.conn, today) == one(K8, lst, 3000, day)


def test_SB1_the_money_on_209_keeps_the_same_last_day(kind):
    """The money the first payer put on CO-209 for a next payer, EMA's balance written off: the second payer's same
    limit dates it, May 31 from the date of service, and a year from the first payer's answer once that usual limit has passed."""
    c = kind.conn
    first(c, 8, adjs=[("CO", "45", 30), ("CO", "209", 30)])
    ema(c, 8, balance=0)
    kind.reopen()
    for today, lst, day in ((TODAY, "gap", "2026-05-31"), ("2026-06-15", "gap", A_YEAR), ("2027-04-15", "past_window", A_YEAR)):
        assert lines(kind.conn, today) == one(K8, lst, 3000, day, reason="209_to_second_payer")


def test_SB1_a_year_end_service(kind):
    """A service on December 31: Cigna's usual 90 days end on March 31, whatever day EMA posted the first payer's payment, and the year
    that leaves the share open past them runs from the day of that payment's remittance, January 30."""
    c = kind.conn
    first(c, 8, svc="2025-12-31", paid_on="2026-01-30")
    ema(c, 8, svc="2025-12-31", posted="2026-02-02")
    kind.reopen()
    key = "ZZ00T0008|2025-12-31|99213"
    assert lines(kind.conn, "2026-03-31") == one(key, "gap", 3000, "2026-03-31")
    assert lines(kind.conn, "2026-04-01") == one(key, "gap", 3000, "2027-01-30")
    assert lines(kind.conn, "2027-01-31") == one(key, "past_window", 3000, "2027-01-30")


@pytest.mark.parametrize("today,lst", [("2026-06-15", "gap"), ("2026-09-28", "gap"), ("2026-09-29", "past_window")])
def test_SB1_a_payer_that_counts_from_the_remittance_counts_from_the_first_payers_835(kind, today, lst):
    """Ambetter counts a claim it gets second from the first payer's remittance (cob 'remit': 180 days): from the 835's
    day (April 1: September 28), as detection dates its item, never from the day EMA posted the payment (April 20:
    October 17)."""
    c = kind.conn
    first(c, 8)
    ema(c, 8, second="AMBETTER TEST PLAN", posted="2026-04-20")
    kind.reopen()
    assert lines(kind.conn, today) == one(K8, lst, 3000, "2026-09-28")


@pytest.mark.parametrize("later,day", [
    ("repaid", "2026-10-17"),       # it took its April 1 payment back and paid again on April 20: its newest remittance
    ("zero", "2026-09-28"),         # a $0 answer of its own on April 20 pays nothing: April 1 stays its day
    ("reversal", "2026-09-28"),     # a reversal on April 20 that pays back a takeback (status 22, $10) answers nothing
    ("undated", "2026-09-28"),      # a remittance of its own with no payment date dates nothing
    # another payer's $0 answer on March 25 is no payment of the first payer's (one after April 1 answers the share: SB2)
    ("other", "2026-09-28"),
    (None, "2026-09-28"),
])
def test_SB1_the_first_payers_newest_own_835_payment_dates_it(kind, later, day):
    """The day counted is the first payer's newest own 835 payment on the service that left the share (status 1 or 19,
    more than $0), as detection dates its item from its newest standing payment that left one, never EMA's posting of
    the first (April 3)."""
    c = kind.conn
    first(c, 8)
    if later == "repaid":
        first(c, 8, paid=-90, paid_on="2026-04-20", status="22", adjs=[("CO", "45", -30), ("PR", "2", -30)], charge=-150)
        first(c, 8, paid_on="2026-04-20")
    elif later == "zero":
        first(c, 8, paid=0, paid_on="2026-04-20", adjs=[("CO", "18", 150)])
    elif later == "reversal":
        first(c, 8, paid=10, paid_on="2026-04-20", status="22", adjs=[], charge=0)
    elif later == "undated":
        first(c, 8, paid_on=None, adjs=[("CO", "45", 30)], paid=120)
    elif later == "other":
        first(c, 8, paid=0, paid_on="2026-03-25", payer="OTHERPLAN HEALTH", payer_id="OP001", adjs=[("CO", "22", 150)])
    ema(c, 8, second="AMBETTER TEST PLAN")
    kind.reopen()
    assert lines(kind.conn, "2026-06-15") == one(K8, "gap", 3000, day)


AMB = "AMBETTER TEST PLAN"          # counts a claim it gets second from the first payer's remittance: 180 days


@pytest.mark.parametrize("today,lst", [("2026-04-30", None), ("2026-05-01", "gap"), ("2026-09-28", "gap"),
                                       ("2026-09-29", "past_window")])
def test_SB1_the_share_is_dated_by_the_remittance_that_left_it(kind, today, lst):
    """The first payer left $30 coinsurance on April 1 and paid a second 99213 line of the visit in full on April 20,
    leaving nothing. Detection dates its item from its candidate, the newest own payment that left more than $1 of the
    share and still stands (April 1), never from a later payment that left none. Ambetter's 180 days count from April 1
    (September 28), and so do the 30 days (May 1); from April 20 they were October 17 and May 20, so the audit counted a
    gap held as expired once detection's item expired (review of SB1)."""
    c = kind.conn
    first(c, 8)
    first(c, 8, paid_on="2026-04-20", paid=150, adjs=[])
    ema(c, 8, second=AMB, ins_paid=24000, balance=3000, charges=30000, ins_charges=30000)
    kind.reopen()
    assert lines(kind.conn, today) == (one(K8, lst, 3000, "2026-09-28") if lst else EMPTY)


@pytest.mark.parametrize("later,day", [
    ("one_dollar", "2026-09-28"),       # the second line left $1: no share, detection makes no candidate of it
    ("dollar_and_cent", "2026-10-17"),  # it left $1.01: the newest payment that left a share
    ("account", "2026-09-28"),          # it left $30 the patient's spending account paid through the payer (PR-187)
    ("back_paid", "2026-09-28"),        # after a line paid in full on April 10, a status 22 that pays $10 back takes nothing
    ("back_zero", "2026-09-28"),        # nor does a status 22 for $0 (a denial reversed)
    ("back_on_209", "2026-10-17"),      # the share taken back and paid again on April 20 as 209 money: the new payment
    ("back_then_full", "2026-10-17"),   # taken back and paid again with the share on April 20, a line paid in full on May 5
])
def test_SB1_the_share_is_dated_by_the_newest_payment_that_left_it_and_still_stands(kind, later, day):
    """The first payer paid on April 1 and left $30 coinsurance, then answered the service again. The day counted is its
    newest own payment that left more than $1 of the second payer's share (PR 1-3 net of PR-187, detect.SNB_SHARE) and
    that none of its reversals taking money back (status 22 below zero) is dated after, as detection dates its item from
    its candidate (a reversal cancels only a payment dated before it). Where no payment left a share that still stands
    (the share taken back and paid again on OA-209), its newest own payment dates the 209 money, as before."""
    c = kind.conn
    first(c, 8)
    if later == "one_dollar":
        first(c, 8, paid_on="2026-04-20", paid=149, adjs=[("PR", "2", 1)])
    elif later == "dollar_and_cent":
        first(c, 8, paid_on="2026-04-20", paid=148.99, adjs=[("PR", "2", 1.01)])
    elif later == "account":
        first(c, 8, paid_on="2026-04-20", paid=150, adjs=[("PR", "2", 30), ("PR", "187", -30)])
    elif later in ("back_paid", "back_zero"):
        first(c, 8, paid_on="2026-04-10", paid=150, adjs=[])
        if later == "back_paid":
            first(c, 8, paid=10, paid_on="2026-04-20", status="22", adjs=[], charge=0)
        else:
            first(c, 8, paid=0, paid_on="2026-04-20", status="22", adjs=[("CO", "16", -150)], charge=-150)
    elif later == "back_on_209":
        first(c, 8, paid=-90, paid_on="2026-04-20", status="22", adjs=[("CO", "45", -30), ("PR", "2", -30)], charge=-150)
        first(c, 8, paid_on="2026-04-20", adjs=[("CO", "45", 30), ("OA", "209", 30)])
    elif later == "back_then_full":
        first(c, 8, paid=-90, paid_on="2026-04-20", status="22", adjs=[("CO", "45", -30), ("PR", "2", -30)], charge=-150)
        first(c, 8, paid_on="2026-04-20")
        first(c, 8, paid_on="2026-05-05", paid=150, adjs=[])
    ema(c, 8, second=AMB, ins_paid=24000, balance=3000, charges=30000, ins_charges=30000)
    kind.reopen()
    assert lines(kind.conn, "2026-06-15") == one(K8, "gap", 3000, day)


def test_SB1_where_no_835_answered_the_service_emas_posting_dates_it(kind):
    """No 835 answered the service: the day EMA posted the first payer's payment is the only one on file (Ambetter,
    April 20: October 17)."""
    c = kind.conn
    ema(c, 8, second="AMBETTER TEST PLAN", posted="2026-04-20")
    kind.reopen()
    assert lines(kind.conn, "2026-06-15") == one(K8, "gap", 3000, "2026-10-17")


@pytest.mark.parametrize("today,lst,day", [("2026-11-10", "gap", "2026-11-10"), ("2026-11-22", "gap", "2027-05-09"),
                                           ("2027-05-09", "gap", "2027-05-09"), ("2027-05-10", "past_window", "2027-05-09")])
def test_OB1_a_supplements_year_on_a_crossover_counts_from_the_date_of_service(kind, today, lst, day):
    """Medicare crossed the claim over to a supplement carrier (12 months, its rule silent on how it counts a claim it
    gets second): its year ends on November 10, a year from the date of service, as detection dates its item, never a
    year from the day EMA posted Medicare's payment (December 5). The carrier had the claim from Medicare long before that
    and never answered: its answer can still be asked for, as for any claim nobody answered, until the days to dispute
    one are over too (180 more: May 9), and the line is on the table until then."""
    c = kind.conn
    first(c, 10, payer="MEDICARE TEST REGION", payer_id="MR001", cfi="MB", status="19", paid=72,
          adjs=[("CO", "45", 60), ("PR", "2", 18)], svc="2025-11-10", paid_on="2025-12-01")
    ema(c, 10, second=SUP, group="Medicare (other)", kind_="medicare", primary="MEDICARE TEST REGION", ins_paid=7200,
        balance=1800, posted="2025-12-05", svc="2025-11-10")
    kind.reopen()
    assert lines(kind.conn, today) == one("ZZ00T0010|2025-11-10|99213", lst, 1800, day, "open_balance_in_window",
                                          "crossover_no_answer")


# ----------------------------------------------------------------------------- SB17 and OB7: the waits
MED = dict(payer="MEDICARE TEST REGION", payer_id="MR001", cfi="MB", status="19", paid=72,
           adjs=[("CO", "45", 60), ("PR", "2", 18)])          # Medicare paid $72 of $150, the patient's $18 left, crossed over
MED_BACK = dict(MED, status="22", paid=-72, adjs=[("CO", "45", -60), ("PR", "2", -18)], charge=-150)     # its reversal


def ema_med(c, n: int, **kw) -> None:
    """EMA's line of Medicare's payment, a supplement carrier on file as the second payer."""
    ema(c, n, second=SUP, group="Medicare (other)", kind_="medicare", primary="MEDICARE TEST REGION", ins_paid=7200,
        balance=1800, **kw)


@pytest.mark.parametrize("carrier,today,want", [
    ("TEST SUPPLEMENT CO", "2026-05-15", None),           # 44 days from the 835: the carrier's usual time has not passed
    ("TEST SUPPLEMENT CO", "2026-05-16", "crossover"),    # 45 days: the carrier is chased for its payment
    ("  ", TODAY, "second"),                              # a blank carrier names none: a second payer to bill
    (None, TODAY, "second"),
])
def test_SB17_a_remittance_that_names_the_carrier_is_a_crossover(kind, carrier, today, want):
    """The first payer paid with claim status 1 and named the carrier it sent the claim on to (NM1*TT): a crossover, as
    detection reads one (Detector.crossover_carrier), whatever the status says. It waits the carrier's 45 days from the
    835 and is counted as an open balance to chase, never as a second payer to bill after 30 days."""
    c = kind.conn
    first(c, 8, carrier=carrier)
    ema(c, 8)
    kind.reopen()
    lists = {None: EMPTY, "crossover": one(K8, "gap", 3000, "2026-05-31", "open_balance_in_window", "crossover_no_answer"),
             "second": one(K8, "gap", 3000, "2026-05-31")}
    assert lines(kind.conn, today) == lists[want]


@pytest.mark.parametrize("other", ["zero", "reversal"])
def test_SB17_a_carrier_named_on_a_remittance_that_paid_nothing_is_no_crossover(kind, other):
    """The carrier is named on a remittance of the first payer's that paid nothing of the service (a denial, a reversal
    that pays a takeback back): no crossover, as detection reads one only on the payment it dates the share from; its
    payment of April 1 names none, a second payer to bill after 30 days."""
    c = kind.conn
    if other == "zero":
        first(c, 8, paid=0, paid_on="2026-03-20", adjs=[("CO", "16", 150)], carrier="TEST SUPPLEMENT CO")
    else:
        first(c, 8, paid=10, paid_on="2026-03-20", status="22", adjs=[], charge=0, carrier="TEST SUPPLEMENT CO")
    first(c, 8)
    ema(c, 8)
    kind.reopen()
    assert lines(kind.conn) == one(K8, "gap", 3000, "2026-05-31")


@pytest.mark.parametrize("today,counted", [("2026-04-30", False), ("2026-05-01", True)])
def test_SB17_the_30_days_count_from_the_first_payers_835(kind, today, counted):
    """The first payer's 835 paid on April 1 and EMA posted it on April 20: the 30 days count from the 835 (May 1), as
    detection lists its item from that remittance, never from EMA's posting (May 20)."""
    c = kind.conn
    first(c, 8)
    ema(c, 8, posted="2026-04-20")
    kind.reopen()
    assert lines(kind.conn, today) == (one(K8, "gap", 3000, "2026-05-31") if counted else EMPTY)


@pytest.mark.parametrize("today,counted", [("2026-05-19", False), ("2026-05-20", True)])
def test_SB17_the_30_days_count_from_the_first_payers_newest_835(kind, today, counted):
    """The first payer took its April 1 payment back and paid again on April 20, a reprocessing EMA never posted (it
    posted the first on April 3): the 30 days count from April 20, the remittance detection dates the share from."""
    c = kind.conn
    first(c, 8)
    first(c, 8, paid=-90, paid_on="2026-04-20", status="22", adjs=[("CO", "45", -30), ("PR", "2", -30)], charge=-150)
    first(c, 8, paid_on="2026-04-20")
    ema(c, 8)
    kind.reopen()
    assert lines(kind.conn, today) == (one(K8, "gap", 3000, "2026-05-31") if counted else EMPTY)


def test_SB17_a_payment_ema_took_back_opens_no_second_payers_turn(kind):
    """EMA posted the first payer's payment and took it back (its insurance money on the line nets to $0, the day of
    the posting kept), and no 835 of the first payer's paid the service: the first payer paid nothing, no second
    payer's turn, as before. The day EMA posted the payment dates nothing."""
    c = kind.conn
    ema_line(c, 508, svc=SVC, cpt="99213", bill="ZZ00T0008", secondary_payer=CIGNA, primary_payer="TESTCARE HEALTH",
             ins_paid=0, balance=15000, last_ins_paid="2026-04-03", status_class="pending", first_charge_posted=SVC)
    kind.reopen()
    assert lines(kind.conn) == EMPTY


@pytest.mark.parametrize("today,counted", [("2026-05-25", False), ("2026-06-28", False), ("2026-06-29", True)])
def test_OB7_the_crossovers_wait_counts_from_the_first_payers_newest_835(kind, today, counted):
    """Medicare crossed the claim over on April 1 (EMA posted it on April 3), then took its payment back and paid again on
    May 15, a reprocessing EMA never posted: the carrier's 45 days count from May 15 (June 29), as detection waits from
    its newest remittance, never from EMA's posting of the first (May 18)."""
    c = kind.conn
    first(c, 10, **MED)
    first(c, 10, paid_on="2026-05-15", **MED_BACK)
    first(c, 10, paid_on="2026-05-15", **MED)
    ema_med(c, 10)
    kind.reopen()
    want = one("ZZ00T0010|2026-03-02|99213", "gap", 1800, "2027-03-02", "open_balance_in_window", "crossover_no_answer")
    assert lines(kind.conn, today) == (want if counted else EMPTY)


@pytest.mark.parametrize("today,counted", [("2026-01-28", False), ("2026-01-29", True)])
def test_OB7_a_crossover_over_the_year_end(kind, today, counted):
    """Medicare crossed the claim over on December 15 and EMA posted it on December 30: the carrier's 45 days end on
    January 29, counted from the 835 over the year end (from EMA's posting they would end on February 13)."""
    c = kind.conn
    first(c, 10, svc="2025-12-01", paid_on="2025-12-15", **MED)
    ema_med(c, 10, svc="2025-12-01", posted="2025-12-30")
    kind.reopen()
    want = one("ZZ00T0010|2025-12-01|99213", "gap", 1800, "2026-12-01", "open_balance_in_window", "crossover_no_answer")
    assert lines(kind.conn, today) == (want if counted else EMPTY)


@pytest.mark.parametrize("today,counted", [("2026-05-15", False), ("2026-05-16", True)])
def test_OB7_the_crossovers_wait_counts_from_the_payment_that_left_the_share(kind, today, counted):
    """Medicare crossed the claim over on April 1 and left the patient's $18, then paid a second 99213 line of the visit
    in full on April 20, leaving nothing: the carrier's 45 days count from April 1 (May 16), the payment detection dates
    the share from, never from April 20 (June 4) (review of SB1)."""
    c = kind.conn
    first(c, 10, **MED)
    first(c, 10, paid_on="2026-04-20", **dict(MED, paid=150, adjs=[]))
    ema(c, 10, second=SUP, group="Medicare (other)", kind_="medicare", primary="MEDICARE TEST REGION", ins_paid=22200,
        balance=1800, charges=30000, ins_charges=30000)
    kind.reopen()
    want = one("ZZ00T0010|2026-03-02|99213", "gap", 1800, "2027-03-02", "open_balance_in_window", "crossover_no_answer")
    assert lines(kind.conn, today) == (want if counted else EMPTY)


# ====================================================================== the readers' scenarios, end to end (w)
S = SVC
SALT_HEX = "ab" * 32


class W:
    """One store of one kind with its ledger: the server's file store, the compact in-memory store a serverless run works
    on (EMA's reports read in full), or that store's image saved and opened again before each run and each audit."""

    def __init__(self, kind_: str, tmp_path, monkeypatch):
        self.kind, self.tmp = kind_, tmp_path
        if kind_ == "file":
            self.s = Store(str(tmp_path / "store.sqlite"))
        else:
            monkeypatch.setenv("REMITWATCH_MODE", "serverless")
            monkeypatch.setenv("REMITWATCH_EMA_REPORTS", "all")
            self.s = Store(":memory:", compact=True)
        er.ensure_schema(self.s.conn)
        self.s.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('ema:key_salt', ?)", (SALT_HEX,))
        self.s.conn.commit()
        actions.ensure_fax_tables(self.s.conn)
        self.lg = el.Ledger.open(str(tmp_path / f"ema_ledger_{kind_}.sqlite"))

    @property
    def conn(self):
        return self.s.conn

    def reopen(self):
        """The serverless host's next invocation: the image saved and opened again (nothing for the other kinds)."""
        if self.kind == "image":
            data = self.s.to_bytes()
            self.s.close()
            self.s = Store.from_bytes(data)
            er.ensure_schema(self.s.conn)

    def load(self, rows, ar_rows=None):
        if ar_rows is not None:
            n = next(_N)            # each A/R saved after the last: two with the same dates are ordered by that time
            p = F.write(str(self.tmp / f"ar{n}.xlsx"), F.ar_xlsx(ar_rows, created=dt.datetime(2026, 1, 1) + dt.timedelta(minutes=n)))
            r = er.ingest_file(self.s, p, via="test", log=WR.Log())
            assert r["status"] == "current", r
        if rows:
            p = F.write(str(self.tmp / f"prod{next(_N)}.csv"), F.production_csv(rows))
            r = er.ingest_file(self.s, p, via="test", ledger=self.lg, log=WR.Log())
            assert r["status"] == "current", r
        el.refresh(self.s, self.lg, parts="AB", log=WR.Log())

    def run(self, today):
        self.reopen()
        det = Detector(self.s, run_id=f"r{next(_N)}", today=today)
        det.run()
        assert det.ema_errors == [], det.ema_errors
        return det

    def items(self, where="1=1", *args):
        self.conn.row_factory = None
        cols = [r[1] for r in self.conn.execute("PRAGMA table_info(findings)")]
        return [dict(zip(cols, r)) for r in self.conn.execute(f"SELECT * FROM findings WHERE {where} ORDER BY finding_id", args)]

    def snb(self):
        """The second payer's items: (work state, rule, status, stale, dollars, its day, its last day)."""
        return [(f["work_state"], f["state_rule"], f["status"], int(f["stale"] or 0), f["shortfall_cents"], f["appeal_deadline"],
                 f["legal_deadline"]) for f in self.items("signal = 'SECONDARY_NOT_BILLED'")]

    def audit(self, today):
        """The self-audit, and its lines of the two next-payer kinds: {list: [(key without the bill, category, reason,
        cents, held as: (work_state, state_rule, signal) of the line's item or 'no_item')]}, and the summary."""
        self.reopen()
        summ = sc.self_audit(self.conn, today=today, force=True)
        out = {}
        for lst in ("gap", "listed", "held", "unseen", "past_window"):
            got = []
            for x in sc.audit_lists(self.conn, lst, limit=10_000):
                if x["category"] not in NEXT:
                    continue
                how = "no_item"
                if x["finding_id"]:
                    r = self.conn.execute("SELECT work_state, state_rule, signal FROM findings WHERE finding_id = ?",
                                          (x["finding_id"],)).fetchone()
                    how = tuple(r) if r else "gone"
                got.append((x["key"].split("|", 1)[1], x["category"], x["reason"], int(x["cents"]), how))
            if got or lst != "unseen":          # (what nothing on file can judge yet: only where there is any)
                out[lst] = sorted(got)
        return out, summ

    def deadlines(self):
        """The audit's day for each next-payer line it counts, in whichever list."""
        return sorted(x["deadline"] for lst in ("gap", "listed", "held", "unseen", "past_window")
                      for x in sc.audit_lists(self.conn, lst, limit=10_000) if x["category"] in NEXT)

    def close(self):
        self.s.close()
        self.lg.close()


@pytest.fixture(params=["file", "compact", "image"])
def w(request, tmp_path, monkeypatch):
    if request.param == "image" and not CAN_SERIALIZE:
        pytest.skip("this SQLite build cannot serialize a store image")
    got = W(request.param, tmp_path, monkeypatch)
    yield got
    got.close()


def first_payer(w, n, *, paid_on="2026-04-01", status="1", crossover=None, payer="BLUE CROSS TEST", lines_=None, svc=S,
                trace=None):
    """The first payer's 835: by default $90 paid of a $150 99213, CO-45 $30 and the patient's $30 coinsurance (PR-2)."""
    lines_ = lines_ or [(svc, "99213", 150, 90, [("CO", "45", 30), ("PR", "2", 30)], {"allowed_cents": 12000})]
    return WR.remit(w.s, trace=trace or F.check_no(100 + n), paid_on=paid_on, payer=payer, status=status,
                    claims=[{"pcn": F.claim_id(n), "last": "SAMPLE", "first": "DELTA", "crossover": crossover, "lines": lines_}])


def ema_claim(n, *, second=CIGNA, posted=D(2026, 4, 3), paid=90, co45=30, svc=D(2026, 3, 2), cpt="99213", amount=150,
              patient=2, primary=P["bcbs"], payer=P["bcbs"], check=None, **kw):
    """EMA's claim n: the charge, the first payer's payment and its CO-45 write-down, with `second` on file."""
    kk = dict(patient=patient, secondary=second, primary=primary, **kw)
    rows = [WR.charge(F.link_no(n), cpt=cpt, amount=amount, svc=svc, **kk)]
    if paid is not None:
        rows.append(WR.pay(F.link_no(n), check or F.check_no(100 + n), paid, cpt=cpt, svc=svc, posted=posted, payer=payer, **kk))
    if co45:
        rows.append(WR.adj(F.link_no(n), "CO-45", co45, cpt=cpt, svc=svc, posted=posted, contractual=True, payer=payer, **kk))
    return rows


def ar(n, *, second=CIGNA, current=30, svc=D(2026, 3, 2), primary=P["bcbs"], patient=2, aging=D(2026, 4, 3), **kw):
    return F.ar_row(claim=F.claim_id(n), link=F.link_no(n), status=kw.pop("status", "Payment Pending"), current=current,
                    aging=aging, svc=svc, patient=patient, primary=primary, secondary=second, **kw)


def late(day):
    """A later posting on another EMA claim (another patient, a 2024 visit the audit never reads): it carries Production's
    as_of up to `day`."""
    return WR.charge(F.link_no(999), cpt="99212", patient=3, svc=D(2024, 12, 2), posted=day, status="Payment Pending")


def other_items(w, n=8, code="99213"):
    """The items other than SECONDARY_NOT_BILLED on bill n's service: (signal, work_state, state_rule, payer)."""
    return [(f["signal"], f["work_state"], f["state_rule"], f["payer_group"]) for f in w.items(
        "patient_control_number LIKE ? AND procedure_code = ? AND signal <> 'SECONDARY_NOT_BILLED' AND COALESCE(stale, 0) = 0",
        F.bill_id(n) + "%", code)]


def wiring(w):
    r = w.conn.execute("SELECT value FROM meta WHERE key = 'ema:wiring'").fetchone()
    got = json.loads(r[0]) if r else {}
    return {k: v for k, v in (got.get("counts") or {}).items() if str(k).startswith(("snb_", "SECONDARY"))}


MED835 = "MEDICARE TEST REGION"      # Medicare's 835 payer name: group Medicare (other), as EMA's P["medicare"] reads
SUP = "TEST MEDIGAP LIFE"            # a Medicare supplement carrier (group Medicare Supplement carriers, 1 year)


def medicare_crossed(w, n, *, paid_on="2026-04-01", carrier=SUP, svc=S, status="19", lines_=None, payer=MED835):
    """Medicare paid $72 of a $150 99213 (CO-45 $60, the patient's $18 coinsurance) and crossed the claim over."""
    lines_ = lines_ or [(svc, "99213", 150, 72, [("CO", "45", 60), ("PR", "2", 18)], {"allowed_cents": 9000})]
    return first_payer(w, n, paid_on=paid_on, status=status, crossover=carrier, payer=payer, lines_=lines_)


def ema_medicare(n, *, second=SUP, posted=D(2026, 4, 3), paid=72, co45=60, **kw):
    return ema_claim(n, second=second, posted=posted, paid=paid, co45=co45, primary=P["medicare"], payer=P["medicare"], **kw)


def control(w, n=8):
    """The base both sides agree on: Blue Cross paid and left $30, Cigna is on file and was never billed (May 10)."""
    first_payer(w, n)
    w.load(ema_claim(n) + [late(D(2026, 5, 8))], [ar(n)])


# ----------------------------------------------------------------------------- SB14, end to end
def test_SB14_the_spending_account_paid_the_share_and_neither_side_counts_it(w):
    """The 835 put $30 coinsurance on the patient and took it off again with PR-187 (paid $120); EMA posted only the
    plan's $90 and holds $30 open. Detection: the share nets to $0, no item. The audit: no line either."""
    first_payer(w, 8, lines_=[(S, "99213", 150, 120, [("CO", "45", 30), ("PR", "2", 30), ("PR", "187", -30)],
                               {"allowed_cents": 12000})])
    w.load(ema_claim(8) + [late(D(2026, 5, 8))], [ar(8)])
    w.run(TODAY)
    assert w.snb() == [] and other_items(w) == [], (w.snb(), other_items(w))
    got, _ = w.audit(TODAY)
    assert got == EMPTY, got


def test_SB14_an_offset_of_part_of_the_share_leaves_both_sides_the_same_rest(w):
    """The account paid $20 of the $30: detection lists $10 and the audit counts the same $10 as listed."""
    first_payer(w, 8, lines_=[(S, "99213", 150, 110, [("CO", "45", 30), ("PR", "2", 30), ("PR", "187", -20)],
                               {"allowed_cents": 12000})])
    w.load(ema_claim(8) + [late(D(2026, 5, 8))], [ar(8)])
    w.run(TODAY)
    assert [(x[0], x[4]) for x in w.snb()] == [("work_now", 1000)], w.snb()
    got, _ = w.audit(TODAY)
    assert got["gap"] == [] and [x[:4] for x in got["listed"]] == [("2026-03-02|99213", "secondary_not_billed", "second_payer",
                                                                    1000)], got


def test_SB14_a_spending_account_amount_above_zero_is_the_same_share_on_both_sides(w):
    """PR-187 of $10 above zero beside the $30 coinsurance (paid $80): detection's owed is the $40 net, EMA's balance $40
    (the plan's $80 and its CO-45 posted); the audit counts the same $40 listed with detection's item."""
    first_payer(w, 8, lines_=[(S, "99213", 150, 80, [("CO", "45", 30), ("PR", "2", 30), ("PR", "187", 10)],
                               {"allowed_cents": 12000})])
    w.load(ema_claim(8, paid=80) + [late(D(2026, 5, 8))], [ar(8, current=40)])
    w.run(TODAY)
    assert [(x[0], x[4]) for x in w.snb()] == [("work_now", 4000)], w.snb()
    got, _ = w.audit(TODAY)
    assert got["gap"] == [] and [x[:4] for x in got["listed"]] == [("2026-03-02|99213", "secondary_not_billed", "second_payer",
                                                                    4000)], got


def test_SB14_on_a_crossover_the_offset_share_is_no_open_balance(w):
    """OB8's mirror: Medicare crossed the claim over with $18 coinsurance the spending account set off (PR-187); after
    the crossover's 45 days neither side counts it."""
    medicare_crossed(w, 10, lines_=[(S, "99213", 150, 90, [("CO", "45", 60), ("PR", "2", 18), ("PR", "187", -18)],
                                     {"allowed_cents": 9000})])
    w.load(ema_medicare(10) + [late(D(2026, 5, 23))], [ar(10, second=SUP, current=18, primary=P["medicare"])])
    w.run("2026-05-25")
    assert w.snb() == [] and other_items(w, 10) == [], (w.snb(), other_items(w, 10))
    got, _ = w.audit("2026-05-25")
    assert got == EMPTY, got


# ----------------------------------------------------------------------------- SB6, end to end
def patient_paid(n, cents, *, on_link=False, cpt="99213", posted=D(2026, 4, 10), patient=2, svc=D(2026, 3, 2), **kw):
    """The patient's own payment, posted off the claim (EMA joins it to the one line of the patient, day and code) or on
    the claim's link (a 'Patient' row on the claim: the line's flag 16)."""
    return F.production_row(link=F.link_no(n) if on_link else None, cpt=cpt, pat_paid=cents / 100, patient=patient, svc=svc,
                            posted=posted, payer="Patient", **kw)


def test_SB6_the_patient_paid_the_share_and_neither_side_counts_emas_unposted_write_down(w):
    """EMA posted the first payer's $90 but not its CO-45 $30, and the patient's $30 (joined to the line): EMA's balance
    is the $30 write-down. Detection: owed = the share less what the patient paid = $0, no item. The audit: no line."""
    first_payer(w, 8)
    w.load(ema_claim(8, co45=0) + [patient_paid(8, 3000), late(D(2026, 5, 8))], [ar(8)])
    w.run(TODAY)
    line = w.conn.execute("SELECT balance, pat_paid_joined, flags FROM ema_lines WHERE link = ?", (F.link_no(8),)).fetchone()
    assert tuple(line) == (3000, 3000, 0), tuple(line)
    assert w.snb() == [] and other_items(w) == [], (w.snb(), other_items(w))
    got, _ = w.audit(TODAY)
    assert got == EMPTY, got


def test_SB6_the_patient_paid_part_of_the_share_and_both_sides_count_the_rest(w):
    """The patient paid $10 of the $30 and EMA never posted the write-down ($50 open): detection lists $20 and the audit
    counts the same $20 as listed (before: the whole $30 up to EMA's balance)."""
    first_payer(w, 8)
    w.load(ema_claim(8, co45=0) + [patient_paid(8, 1000), late(D(2026, 5, 8))], [ar(8, current=50)])
    w.run(TODAY)
    assert [(x[0], x[4]) for x in w.snb()] == [("work_now", 2000)], w.snb()
    got, _ = w.audit(TODAY)
    assert got["gap"] == [] and [x[:4] for x in got["listed"]] == [("2026-03-02|99213", "secondary_not_billed", "second_payer",
                                                                    2000)], got


def test_SB6_on_a_crossover_the_patients_payment_of_the_share_leaves_no_open_balance(w):
    """OB8's mirror: Medicare crossed the claim over with $18 coinsurance; the patient paid it and EMA never posted the
    CO-45 write-down. After the crossover's 45 days neither side counts it."""
    medicare_crossed(w, 10)
    w.load(ema_medicare(10, co45=0) + [patient_paid(10, 1800), late(D(2026, 5, 23))],
           [ar(10, second=SUP, current=60, primary=P["medicare"])])
    w.run("2026-05-25")
    assert w.snb() == [] and other_items(w, 10) == [], (w.snb(), other_items(w, 10))
    got, _ = w.audit("2026-05-25")
    assert got == EMPTY, got


# ----------------------------------------------------------------------------- SB15, end to end
@pytest.mark.parametrize("second", ["SELF PAY", "PATIENT RESPONSIBILITY", "CASH"])
def test_SB15_the_patient_named_as_the_second_payer_and_neither_side_counts_it(w, second):
    """EMA names the patient as the second payer: detection makes no item (detect.SELF_PAY) and the audit counts no line
    (before: a gap of the $30 share with no item)."""
    first_payer(w, 8)
    w.load(ema_claim(8, second=second) + [late(D(2026, 5, 8))], [ar(8, second=second)])
    w.run(TODAY)
    assert w.snb() == [] and other_items(w) == [], (w.snb(), other_items(w))
    got, _ = w.audit(TODAY)
    assert got == EMPTY, got


def test_SB15_on_a_crossover_self_pay_as_the_next_payer_is_no_open_balance(w):
    """OB8's mirror: Medicare crossed the claim over with $18 coinsurance while EMA names self pay as the second payer.
    After the crossover's 45 days the audit, which reads the second payer from EMA, counts nothing. Detection lists the share
    under the insurer Medicare's remittance names: that one has the claim (the read of 24 Dec 2026)."""
    medicare_crossed(w, 10)
    w.load(ema_medicare(10, second="SELF PAY") + [late(D(2026, 5, 23))],
           [ar(10, second="SELF PAY", current=18, primary=P["medicare"])])
    w.run("2026-05-25")
    assert [x[:2] + (x[4],) for x in w.snb()] == [("work_now", "open", 1800)] and other_items(w, 10) == [], (w.snb(), other_items(w, 10))
    title, = [f["title"] for f in w.items("signal = 'SECONDARY_NOT_BILLED'")]
    assert title.startswith("99213: crossed over to ") and "SELF PAY" not in title.upper(), title
    got, _ = w.audit("2026-05-25")
    assert got == EMPTY, got


# ----------------------------------------------------------------------------- SB16, end to end
def medicaids_share(w, cents: int) -> bool:
    """Whether the one item is a share beside the first payer's payment that a Medicaid plan may owe a part of: since rules 2.29 such a
    share is read by the plan's own answers (remitwatch.medicaid_second), and a plan with none on file is asked. Until then none was."""
    got = w.items("signal = 'SECONDARY_NOT_BILLED'")
    evs = [json.loads(f["evidence"]) for f in got]
    return ([(f["work_state"], f["shortfall_cents"]) for f in got] == [("work_now", cents)]
            and [(e["second_payer_kind"], e.get("medicaid_less_paid")) for e in evs] == [("medicaid", True)])


def test_SB16_medicaid_by_the_owners_alias_and_the_audit_has_no_line_for_it(w, monkeypatch):
    """The owner's alias reads an invented plan as Kentucky Medicaid: detection holds the share as a Medicaid second
    payer's; the audit, reading the same alias, counts no line (before: a gap of $30 with no item)."""
    monkeypatch.setenv("REMITWATCH_EMA_PAYER_ALIASES", json.dumps(ALIAS))
    second = "INVENTED STATE PLAN"
    first_payer(w, 8)
    w.load(ema_claim(8, second=second) + [late(D(2026, 5, 8))], [ar(8, second=second)])
    w.run(TODAY)
    assert medicaids_share(w, 3000) and other_items(w) == [], (w.snb(), other_items(w))
    got, _ = w.audit(TODAY)
    assert got == EMPTY, got


@pytest.mark.parametrize("second", ["PASSPORT HEALTH PLAN TEST", "AETNA BETTER HEALTH TEST PLAN", "PASSPORT BY TEST HEALTHCARE"])
def test_SB16_a_medicaid_plan_named_by_its_brand_is_read_as_medicaid_by_both_sides(w, second):
    """Other finding 4: a Medicaid plan named by its brand, which the payer name rules read as a company's other plan.
    Detection listed it as any second payer to bill; now both sides read it as Medicaid: an item that says what such a
    plan pays and never sends anyone to its member, and no line of the audit."""
    first_payer(w, 8)
    w.load(ema_claim(8, second=second) + [late(D(2026, 5, 8))], [ar(8, second=second)])
    w.run(TODAY)
    assert medicaids_share(w, 3000) and other_items(w) == [], (w.snb(), other_items(w))
    got, _ = w.audit(TODAY)
    assert got == EMPTY, got


def test_SB16_on_a_crossover_medicaid_by_the_owners_alias_is_no_line_of_the_audit(w, monkeypatch):
    """OB8's mirror: Medicare crossed the claim over with $18 coinsurance to a plan the owner's alias reads as Medicaid.
    After the crossover's 45 days detection holds it as Medicaid's, and the audit has no line for it."""
    monkeypatch.setenv("REMITWATCH_EMA_PAYER_ALIASES", json.dumps(ALIAS))
    second = "INVENTED STATE PLAN"
    medicare_crossed(w, 10, carrier=second)
    w.load(ema_medicare(10, second=second) + [late(D(2026, 5, 23))], [ar(10, second=second, current=18, primary=P["medicare"])])
    w.run("2026-05-25")
    assert medicaids_share(w, 1800) and other_items(w, 10) == [], (w.snb(), other_items(w, 10))
    got, _ = w.audit("2026-05-25")
    assert got == EMPTY, got


def test_SB16_a_crossover_to_a_medicaid_brand_the_remittance_alone_names_is_medicaids_too(w):
    """Medicare crossed the claim over to a Medicaid plan its 835 names by the brand (NM1*TT) and EMA's line is not on
    the map (forced, as OB6): detection reads the carrier the remittance alone names by the same test. The audit reads
    EMA's line, with the same plan on file: no line."""
    second = "PASSPORT HEALTH PLAN TEST"
    medicare_crossed(w, 10, carrier=second)
    w.load(ema_medicare(10, second=second) + [late(D(2026, 5, 23))], [ar(10, second=second, current=18, primary=P["medicare"])])
    w.conn.execute("UPDATE ema_link_map SET conflict = 1 WHERE link = ?", (F.link_no(10),))
    w.conn.execute("UPDATE ema_lines SET bill = NULL WHERE link = ?", (F.link_no(10),))
    w.conn.execute("DELETE FROM meta WHERE key = 'ema:map_dirty'")
    w.conn.commit()
    det = w.run("2026-05-25")
    assert medicaids_share(w, 1800) and other_items(w, 10) == [], (w.snb(), other_items(w, 10))
    assert det.ema_counts["snb_from_remittance_only"] == 1, wiring(w)
    got, _ = w.audit("2026-05-25")
    assert got == EMPTY, got


@pytest.mark.parametrize("says", [True, False])
def test_SB16_detection_and_the_audit_call_one_medicaid_test(w, monkeypatch, says):
    """Both sides read a second payer as Medicaid by ema_reports.medicaid_payer and by nothing else. Told every name is
    Medicaid, detection reads Cigna's share as a Medicaid plan's and the audit has no line for it; told none is, both list
    the share of a plan named Medicaid as any second payer's (neither side keeps words of its own)."""
    monkeypatch.setattr(er, "medicaid_payer", lambda conn, name: says)
    second = CIGNA if says else "MEDICAID TEST STATE"
    first_payer(w, 8)
    w.load(ema_claim(8, second=second) + [late(D(2026, 5, 8))], [ar(8, second=second)])
    w.run(TODAY)
    got, _ = w.audit(TODAY)
    assert medicaids_share(w, 3000) == says, w.snb()
    if says:
        assert got == EMPTY, got
    else:
        assert [(x[0], x[4]) for x in w.snb()] == [("work_now", 3000)], w.snb()
        assert got["gap"] == [] and [x[:4] for x in got["listed"]] == [("2026-03-02|99213", "secondary_not_billed",
                                                                        "second_payer", 3000)], got


def check(w, cid: str) -> dict:
    """The newest run's self-check `cid` (meta selfcheck:last)."""
    last = sc.meta_get(w.conn, sc.K_LAST) or {}
    got = [x for x in last.get("checks") or [] if x.get("id") == cid]
    assert got, f"no {cid} check in the run's results: {[x.get('id') for x in last.get('checks') or []]}"
    return got[0]


def gone_rule(w, fid: str) -> str | None:
    """The rule the decision log names for the item's leaving (item_decisions, kind 'gone')."""
    r = w.conn.execute("SELECT rule FROM item_decisions WHERE kind = 'gone' AND finding_id = ? ORDER BY rowid DESC",
                       (fid,)).fetchone()
    return r[0] if r else None


@pytest.mark.parametrize("how", ["alias", "brand"])
def test_SB16_an_item_listed_before_its_plan_was_read_as_medicaid_leaves_by_the_medicaid_rule(w, monkeypatch, how):
    """The share was listed while the rules read the second payer on file as a plan to bill. Then the owner's alias names
    the plan Kentucky Medicaid, or the one Medicaid test reads its brand (a release: the run before is told the brand is
    no Medicaid plan, as detection read it before the one test). The plan has nothing left to pay (remitwatch.medicaid_second:
    told so here), so the next run raises no item and counts the share with its dollars (snb_medicaid_pays_nothing): the item
    leaves by that named rule, as a share past its limit leaves by snb_past_limit, never as an item the self-check cannot
    explain (kept on the list with a note until a person accepts the change)."""
    from remitwatch import medicaid_second
    monkeypatch.setattr(medicaid_second, "left", lambda *_a, **_k: medicaid_second.Left("snb_medicaid_pays_nothing"))
    second = "INVENTED STATE PLAN" if how == "alias" else "PASSPORT HEALTH PLAN TEST"
    first_payer(w, 8)
    w.load(ema_claim(8, second=second) + [late(D(2026, 5, 8))], [ar(8, second=second)])
    with monkeypatch.context() as m:
        if how == "brand":
            m.setattr(er, "medicaid_payer", lambda conn, name: er.payer_group_of(conn, name)[1] == "medicaid")
        w.run(TODAY)
    assert [x[:2] + (x[4],) for x in w.snb()] == [("work_now", "open", 3000)], w.snb()
    fid = w.items("signal = 'SECONDARY_NOT_BILLED'")[0]["finding_id"]
    if how == "alias":
        monkeypatch.setenv("REMITWATCH_EMA_PAYER_ALIASES", json.dumps(ALIAS))
    det = w.run("2026-05-11")
    assert w.snb() == [], w.snb()
    assert (det.ema_counts["snb_medicaid_pays_nothing"], det.ema_counts["snb_medicaid_pays_nothing_cents"]) == (1, 3000), wiring(w)
    assert det.retired.get(fid) == "snb_medicaid_pays_nothing", det.retired
    van = check(w, "vanished")
    assert van["status"] == "ok" and ((van.get("info") or {}).get("routes") or {}).get("retired:snb_medicaid_pays_nothing") == 1, van
    assert gone_rule(w, fid) == "detect:snb_medicaid_pays_nothing"
    got, _ = w.audit("2026-05-11")
    assert got == EMPTY, got


def test_SB16_an_item_a_person_billed_stays_when_its_plan_is_read_as_medicaid(w, monkeypatch):
    """A person billed the second payer (Sent) before the owner's alias named the plan Medicaid: a person's work is never
    dropped by a rule. The item stays on a list, and the retirement route is never used for it."""
    second = "INVENTED STATE PLAN"
    first_payer(w, 8)
    w.load(ema_claim(8, second=second) + [late(D(2026, 5, 8))], [ar(8, second=second)])
    w.run(TODAY)
    fid = w.items("signal = 'SECONDARY_NOT_BILLED'")[0]["finding_id"]
    assert actions.apply_status(w.conn, fid, "appealed", "Billed the second payer", None, "Test Biller",
                                "2026-05-10T15:00:00+00:00", "open")
    w.conn.commit()
    monkeypatch.setenv("REMITWATCH_EMA_PAYER_ALIASES", json.dumps(ALIAS))
    w.run("2026-05-11")
    row = w.conn.execute("SELECT status, work_state, COALESCE(stale, 0) FROM findings WHERE finding_id = ?", (fid,)).fetchone()
    assert row is not None and row[0] == "appealed" and row[1] in ("work_now", "waiting"), row
    routes = {**((check(w, "vanished").get("info") or {}).get("routes") or {}),
              **((check(w, "left_record").get("info") or {}).get("routes") or {})}
    assert not any(k.startswith("retired:") for k in routes), routes


# ----------------------------------------------------------------------------- SB7 and other finding 3, end to end
@pytest.mark.parametrize("second", ["BLUE CROSS TEST PLAN", "ANTHEM BLUE CROSS TEST"])
def test_SB7_the_first_payers_own_company_on_file_as_the_second_payer_and_neither_side_counts_it(w, second):
    """EMA names Blue Cross's own company as the second payer on file: detection matches the two (ema_checks._same_payer)
    and makes no item; the audit, by the same test, counts no line (before: a gap of $30 with no item). Whether a true
    second policy with the same company is ever on file stays a sample's question."""
    first_payer(w, 8)
    w.load(ema_claim(8, second=second) + [late(D(2026, 5, 8))], [ar(8, second=second)])
    w.run(TODAY)
    assert er.payer_group_of(w.conn, second)[0] == "Anthem / BCBS"
    assert w.snb() == [] and other_items(w) == [], (w.snb(), other_items(w))
    got, _ = w.audit(TODAY)
    assert got == EMPTY, got


def test_SB7_on_a_crossover_to_the_first_payers_own_company_is_no_open_balance(w):
    """OB8's mirror: Blue Cross crossed the claim over (status 19) with $18 coinsurance while EMA names its own company as
    the second payer. After the crossover's 45 days neither side counts it."""
    second = "ANTHEM BLUE CROSS TEST"
    first_payer(w, 10, status="19", lines_=[(S, "99213", 150, 72, [("CO", "45", 60), ("PR", "2", 18)], {"allowed_cents": 9000})])
    w.load(ema_claim(10, second=second, paid=72, co45=60) + [late(D(2026, 5, 23))], [ar(10, second=second, current=18)])
    w.run("2026-05-25")
    assert w.snb() == [] and other_items(w, 10) == [], (w.snb(), other_items(w, 10))
    got, _ = w.audit("2026-05-25")
    assert got == EMPTY, got


def test_other3_medicares_own_payment_under_its_contractors_name_is_the_first_payers(w):
    """Other finding 3: Medicare's 835 comes under its Kentucky contractor's name (group Medicare KY), while EMA names
    Medicare plainly (its catch-all group). Detection lists the crossover's share; compared by exact group names the
    audit read Medicare's own payment as another payer's and the line was in neither its listed nor its gaps. Now the
    audit counts it listed, held by detection's item."""
    medicare_crossed(w, 10, payer="MEDICARE OF KENTUCKY TEST")
    w.load(ema_medicare(10) + [late(D(2026, 5, 23))], [ar(10, second=SUP, current=18, primary=P["medicare"])])
    w.run("2026-05-25")
    assert sc._group_kind("MEDICARE OF KENTUCKY TEST")[0] == "Medicare KY (CGS J15)"
    assert er.payer_group_of(w.conn, P["medicare"])[0] == "Medicare (other)"
    assert [x[:2] + (x[4],) for x in w.snb()] == [("work_now", "open", 1800)], w.snb()
    got, _ = w.audit("2026-05-25")
    assert got["gap"] == [] and got["listed"] == [("2026-03-02|99213", "open_balance_in_window", "crossover_no_answer", 1800,
                                                   ("work_now", "open", "SECONDARY_NOT_BILLED"))], got


# ----------------------------------------------------------------------------- SB1 and OB1, end to end
LINE8 = ("2026-03-02|99213", "secondary_not_billed", "second_payer", 3000)


def test_SB1_cignas_limit_from_the_date_of_service_on_both_sides(w):
    """C22: Cigna's usual 90 days end on February 1, 90 days from the date of service, on both sides. In its window the line is
    listed with detection's day. Past it the item stays in Work now, for nobody has confirmed that limit (usual_limit), and the
    line stays listed with it. A year from the first payer's answer detection's item is expired and the audit counts the line past its window,
    never a gap held as expired; once detection retires the item, a month later, the line stays past its window."""
    svc, line = D(2025, 11, 3), ("2025-11-03|99213", "secondary_not_billed", "second_payer", 3000)
    first_payer(w, 8, svc="2025-11-03", paid_on="2025-12-03")
    w.load(ema_claim(8, svc=svc, posted=D(2025, 12, 5)) + [late(D(2026, 1, 9))], [ar(8, svc=svc, aging=D(2025, 12, 5))])
    w.run("2026-01-12")
    got, _ = w.audit("2026-01-12")
    assert got == {**EMPTY, "listed": [line + (("work_now", "open", "SECONDARY_NOT_BILLED"),)]}, got
    assert w.deadlines() == ["2026-02-01"]
    w.load([late(D(2026, 2, 12))])
    w.run("2026-02-15")
    assert w.snb() == [("work_now", "past_usual_limit", "open", 0, 3000, "2026-02-01", None)], w.snb()
    got, _ = w.audit("2026-02-15")
    assert got == {**EMPTY, "listed": [line + (("work_now", "past_usual_limit", "SECONDARY_NOT_BILLED"),)]}, got
    assert w.deadlines() == ["2026-12-03"]
    w.load([late(D(2026, 12, 4))])
    w.run("2026-12-07")
    assert w.snb() == [("expired", "expired", "open", 0, 3000, "2026-02-01", None)], w.snb()
    got, _ = w.audit("2026-12-07")
    assert got == {**EMPTY, "past_window": [line + (("expired", "expired", "SECONDARY_NOT_BILLED"),)]}, got
    assert w.deadlines() == ["2026-12-03"]
    w.load([late(D(2026, 12, 31))])
    det = w.run("2027-01-05")
    assert w.snb() == [] and (det.ema_counts["snb_past_limit"], det.ema_counts["snb_past_limit_cents"]) == (1, 3000)
    got, _ = w.audit("2027-01-05")
    assert got == {**EMPTY, "past_window": [line + ("no_item",)]}, got


def test_SB1_a_payer_that_counts_from_the_remittance_on_both_sides(w):
    """Ambetter counts a claim it gets second from the first payer's remittance (180 days): both sides count from the
    835's day (April 1: September 28), never from the day EMA posted the payment (April 20: October 17). Listed in its
    window, past its window once detection's item is expired."""
    first_payer(w, 8)
    w.load(ema_claim(8, second="AMBETTER TEST PLAN", posted=D(2026, 4, 20)) + [late(D(2026, 9, 18))],
           [ar(8, second="AMBETTER TEST PLAN", aging=D(2026, 4, 20))])
    w.run("2026-09-20")
    assert w.snb() == [("work_now", "open", "open", 0, 3000, "2026-06-30", "2026-09-28")], w.snb()
    got, _ = w.audit("2026-09-20")
    assert got == {**EMPTY, "listed": [LINE8 + (("work_now", "open", "SECONDARY_NOT_BILLED"),)]}, got
    assert w.deadlines() == ["2026-09-28"]
    w.load([late(D(2026, 10, 8))])
    w.run("2026-10-10")
    assert w.snb() == [("expired", "expired", "open", 0, 3000, "2026-06-30", "2026-09-28")], w.snb()
    got, _ = w.audit("2026-10-10")
    assert got == {**EMPTY, "past_window": [LINE8 + (("expired", "expired", "SECONDARY_NOT_BILLED"),)]}, got
    assert w.deadlines() == ["2026-09-28"]


def test_SB1_the_share_is_dated_by_the_remittance_that_left_it_on_both_sides(w):
    """Blue Cross paid the 99213 on April 1 and left $30 coinsurance, then paid a second 99213 line of the visit in full
    on April 20, leaving nothing. Ambetter counts 180 days from the first payer's remittance: detection dates its item
    from the payment that left the share (April 1: September 28). The audit dated the line from April 20 (October 17),
    and once detection's item expired it counted a gap held as expired. Now both count from April 1: listed in its
    window, past its window after (review of SB1)."""
    first_payer(w, 8)
    first_payer(w, 8, paid_on="2026-04-20", trace=F.check_no(400), lines_=[(S, "99213", 150, 150, [], {"allowed_cents": 15000})])
    kk = dict(patient=2, secondary=AMB, primary=P["bcbs"])
    rows = ema_claim(8, second=AMB) + [
        WR.charge(F.link_no(8), cpt="99213", amount=150, svc=D(2026, 3, 2), **kk),
        WR.pay(F.link_no(8), F.check_no(400), 150, cpt="99213", svc=D(2026, 3, 2), posted=D(2026, 4, 22), payer=P["bcbs"], **kk)]
    w.load(rows + [late(D(2026, 9, 18))], [ar(8, second=AMB)])
    w.run("2026-09-20")
    assert w.snb() == [("work_now", "open", "open", 0, 3000, "2026-06-30", "2026-09-28")], w.snb()
    got, _ = w.audit("2026-09-20")
    assert got == {**EMPTY, "listed": [LINE8 + (("work_now", "open", "SECONDARY_NOT_BILLED"),)]}, got
    assert w.deadlines() == ["2026-09-28"]
    w.load([late(D(2026, 10, 8))])
    w.run("2026-10-10")
    assert w.snb() == [("expired", "expired", "open", 0, 3000, "2026-06-30", "2026-09-28")], w.snb()
    got, _ = w.audit("2026-10-10")
    assert got == {**EMPTY, "past_window": [LINE8 + (("expired", "expired", "SECONDARY_NOT_BILLED"),)]}, got
    assert w.deadlines() == ["2026-09-28"]


def test_OB1_a_supplements_year_from_the_date_of_service_on_both_sides(w):
    """Medicare crossed the claim over to a supplement carrier: its year ends on June 2, a year from the date of service, on
    both sides (the audit dated it a year from EMA's posting, July 3). The carrier had the claim and never answered, so past its
    year the item stays in Work now and the line listed, until the days to dispute an answer are over too (180 more: November
    29). Past its window once detection's item is expired."""
    medicare_crossed(w, 10, paid_on="2025-07-01", svc="2025-06-02")
    w.load(ema_medicare(10, svc=D(2025, 6, 2), posted=D(2025, 7, 3)) + [late(D(2026, 5, 29))],
           [ar(10, second=SUP, current=18, primary=P["medicare"], svc=D(2025, 6, 2), aging=D(2025, 7, 3))])
    line = ("2025-06-02|99213", "open_balance_in_window", "crossover_no_answer", 1800)
    w.run("2026-05-31")
    got, _ = w.audit("2026-05-31")
    assert got == {**EMPTY, "listed": [line + (("work_now", "open", "SECONDARY_NOT_BILLED"),)]}, got
    assert w.deadlines() == ["2026-06-02"]
    w.load([late(D(2026, 6, 12))])
    w.run("2026-06-15")
    assert w.snb() == [("work_now", "open_late", "open", 0, 1800, "2026-06-02", None)], w.snb()
    got, _ = w.audit("2026-06-15")
    assert got == {**EMPTY, "listed": [line + (("work_now", "open_late", "SECONDARY_NOT_BILLED"),)]}, got
    assert w.deadlines() == ["2026-11-29"]
    w.load([late(D(2026, 12, 8))])
    w.run("2026-12-10")
    assert w.snb() == [("expired", "expired", "open", 0, 1800, "2026-06-02", None)], w.snb()
    got, _ = w.audit("2026-12-10")
    assert got == {**EMPTY, "past_window": [line + (("expired", "expired", "SECONDARY_NOT_BILLED"),)]}, got
    assert w.deadlines() == ["2026-11-29"]


# ----------------------------------------------------------------------------- SB17 and OB7, end to end
def test_SB17_a_status_1_remittance_that_names_the_carrier_waits_45_days_on_both_sides(w):
    """The first payer paid with claim status 1 and named the carrier it sent the claim on to. Detection reads a
    crossover and waits the carrier's 45 days from the 835 (April 1): no item on May 10. The audit counted it after 30
    days as a second payer never billed, a gap with no item; now it waits as detection does, then counts the open
    balance listed with detection's item."""
    first_payer(w, 8, crossover="TEST SUPPLEMENT CO")
    w.load(ema_claim(8) + [late(D(2026, 5, 8))], [ar(8)])
    w.run(TODAY)
    assert w.snb() == [], w.snb()
    got, _ = w.audit(TODAY)
    assert got == EMPTY, got
    w.load([late(D(2026, 5, 15))])
    w.run("2026-05-17")
    assert [x[:2] for x in w.snb()] == [("work_now", "open")], w.snb()
    got, _ = w.audit("2026-05-17")
    assert got == {**EMPTY, "listed": [("2026-03-02|99213", "open_balance_in_window", "crossover_no_answer", 3000,
                                        ("work_now", "open", "SECONDARY_NOT_BILLED"))]}, got


def test_SB17_the_30_days_count_from_the_835_on_both_sides(w):
    """EMA posted the first payer's payment on April 20, 19 days after its 835: detection lists its item from the 835 on
    May 10; the audit counted nothing until 30 days after EMA's posting, and now counts the line listed with it."""
    first_payer(w, 8)
    w.load(ema_claim(8, posted=D(2026, 4, 20)) + [late(D(2026, 5, 8))], [ar(8, aging=D(2026, 4, 20))])
    w.run(TODAY)
    assert [x[:2] for x in w.snb()] == [("work_now", "open")], w.snb()
    got, _ = w.audit(TODAY)
    assert got == {**EMPTY, "listed": [LINE8 + (("work_now", "open", "SECONDARY_NOT_BILLED"),)]}, got


def test_OB7_the_45_days_count_from_a_reprocessing_ema_never_posted(w):
    """Medicare crossed the claim over on April 1 (EMA posted it on April 3), then took its payment back and paid it
    again on May 15, a reprocessing EMA never posted. Detection waits the carrier's 45 days from May 15: no item on May
    25. The audit counted it from EMA's posting, a gap with no item; now it waits as detection does, then counts it
    listed with detection's item."""
    medicare_crossed(w, 10)
    first_payer(w, 10, paid_on="2026-05-15", status="22", crossover=SUP, payer=MED835, trace=F.check_no(310),
                lines_=[(S, "99213", -150, -72, [("CO", "45", -60), ("PR", "2", -18)], {"allowed_cents": -9000})])
    first_payer(w, 10, paid_on="2026-05-15", status="19", crossover=SUP, payer=MED835, trace=F.check_no(310),
                lines_=[(S, "99213", 150, 72, [("CO", "45", 60), ("PR", "2", 18)], {"allowed_cents": 9000})])
    w.load(ema_medicare(10) + [late(D(2026, 5, 23))], [ar(10, second=SUP, current=18, primary=P["medicare"])])
    w.run("2026-05-25")
    assert w.snb() == [], w.snb()
    got, _ = w.audit("2026-05-25")
    assert got == EMPTY, got
    w.load([late(D(2026, 5, 24)), late(D(2026, 6, 28))])    # EMA's reports end the day before the 45 days are over: nobody can tell yet
    w.run("2026-06-30")
    assert [x[:2] for x in w.snb()] == [("cant_check", silence.RULE)], w.snb()
    w.load([late(D(2026, 6, 29))])
    w.run("2026-06-30")
    assert [x[:2] for x in w.snb()] == [("work_now", "open")], w.snb()
    got, _ = w.audit("2026-06-30")
    assert got == {**EMPTY, "listed": [("2026-03-02|99213", "open_balance_in_window", "crossover_no_answer", 1800,
                                        ("work_now", "open", "SECONDARY_NOT_BILLED"))]}, got


# ====================================================================================== part B
# How the audit holds and counts the next payer's lines (part B of plans/progress/money-gaps.md's second payer group):
# SB5 with OB3, SB11 with OB4 and SB20, other finding 2, SB19, SB8, other finding 5, SB2 with OB2 and SB21.

# ----------------------------------------------------------------------------- SB5 and OB3: paid on the claim's other line
TWO = [("99213", 150, 90, [("CO", "45", 30), ("PR", "2", 30)], SVC), ("11102", 150, 90, [("CO", "45", 30), ("PR", "2", 30)], SVC)]


def two_line_claim(c, n: int, *, other_balance: int = -3000, other_paid: int = 15000, more: list | None = None) -> None:
    """The first payer's 835 for bill n with two lines (99213 and 11102, each $90 paid and $30 coinsurance), and EMA's two
    lines of its claim: the 99213 with its $30 open, the 11102 with `other_balance` (by default the -$30 credit the second
    payer's $60 for both shares left on it) and `other_paid` insurance money. `more`: EMA's other lines of the claim, as
    (code, balance)."""
    remit(c, "2026-04-01", f"ZZ00T{n:04d}C001", TWO)
    ema(c, n)
    ema(c, n, code="11102", ins_paid=other_paid, balance=other_balance)
    for code, bal in more or []:
        ema(c, n, code=code, ins_paid=0, balance=bal)


def posting(c, n: int, cents: int, *, code: str = "11102", posted: str = "2026-04-20", payer: str = CIGNA,
            group: str | None = None, role: str = "secondary") -> None:
    """A payment EMA posted on bill n's EMA claim (500 + n) by `payer` (EMA's payer group `group`, else read from the
    name), on the line of `code`."""
    payment(c, 500 + n, posted, cents, cpt=code, check=f"PAPER{n}{code}", role=role, payer=payer)
    if group is not None:
        c.execute("UPDATE ema_line_payments SET payer_group = ? WHERE link = ? AND cpt = ? AND posted = ?",
                  (group, 500 + n, code, posted))
        c.commit()


def test_SB5_the_second_payers_payment_of_the_whole_claim_on_its_other_line_settles_the_share(kind):
    """Cigna paid both lines' coinsurance, $60, in one posting on the 11102 line: that line's -$30 credit covers the
    99213's $30 and the claim nets to $0. The state closes detection's item done (states._second_paid_on_claim); the
    audit reads the claim the same way and counts no line (before: a $30 gap held as done)."""
    c = kind.conn
    two_line_claim(c, 16)
    posting(c, 16, 6000)
    kind.reopen()
    assert lines(kind.conn) == EMPTY


def test_OB3_a_supplements_lump_on_the_claims_other_line_after_a_crossover(kind):
    """OB3: Medicare crossed the claim over (status 19) with $18 coinsurance on each line; the supplement's $36 for both
    is posted on the 11102 line. After the crossover's 45 days, no open balance is counted."""
    c = kind.conn
    remit(c, "2026-04-01", "ZZ00T0017C001", [(code, 150, 72, [("CO", "45", 60), ("PR", "2", 18)], SVC) for code in ("99213", "11102")],
          payer="MEDICARE TEST REGION", payer_id="MR001", status="19", cfi="MB")
    ema_med(c, 17)
    ema(c, 17, code="11102", second=SUP, group="Medicare (other)", kind_="medicare", primary="MEDICARE TEST REGION",
        ins_paid=10800, balance=-1800)
    posting(c, 17, 3600, payer=SUP)
    kind.reopen()
    assert lines(kind.conn, "2026-05-25") == EMPTY


@pytest.mark.parametrize("case", ["first_payers_duplicate", "before_the_first_payment", "claim_still_open", "credit_too_small",
                                  "credit_on_a_line_it_never_paid", "another_payer", "posting_too_small"])
def test_SB5_a_credit_that_is_not_the_second_payers_payment_of_the_share_settles_nothing(kind, case):
    """The guards (the fix's risk: a claim that nets to $0 through a credit unrelated to the second payer would hide a
    real unpaid share). The share stays counted when the credit on the other line is the first payer's own duplicate
    payment, when the second payer's posting came before the first payer's payment, when the claim still has money open,
    when the second payer's credit covers less than the line shows open (another line's credit making the claim net to
    $0 is no payment by it), when a payer other than the second payer on file posted it, or when the posting is smaller
    than the line's balance. The state keeps detection's item open in each (states._second_paid_on_claim)."""
    c = kind.conn
    if case == "first_payers_duplicate":
        two_line_claim(c, 16, other_paid=18000, other_balance=-3000)
        posting(c, 16, 9000, payer="TESTCARE HEALTH", group="Testcare Health", role="primary")
    elif case == "before_the_first_payment":
        two_line_claim(c, 16)
        posting(c, 16, 6000, posted="2026-03-25")
    elif case == "claim_still_open":
        two_line_claim(c, 16, more=[("17000", 5000)])
        posting(c, 16, 6000)
    elif case == "credit_too_small":
        two_line_claim(c, 16, other_balance=-1000, other_paid=13000)
        posting(c, 16, 4000)
    elif case == "credit_on_a_line_it_never_paid":
        two_line_claim(c, 16, other_balance=-1000, other_paid=13000, more=[("17000", -2000)])
        posting(c, 16, 4000)
    elif case == "another_payer":
        two_line_claim(c, 16)
        posting(c, 16, 6000, payer="AETNA TEST PLAN")
    else:
        two_line_claim(c, 16, other_balance=-3000, other_paid=14900)
        posting(c, 16, 2900)
    kind.reopen()
    got = lines(kind.conn)
    # the 11102 the first payer's duplicate left at a credit is no line of its own: that payer paid its $30 itself, and nobody
    # wrote it off (D1 of the review of 22 Dec 2026)
    assert [x[:4] for x in got["gap"]] == [("ZZ00T0016|2026-03-02|99213", "secondary_not_billed", "second_payer", 3000)], got


TWO_E2E = [(S, "99213", 150, 90, [("CO", "45", 30), ("PR", "2", 30)], {"allowed_cents": 12000}),
           (S, "11102", 150, 90, [("CO", "45", 30), ("PR", "2", 30)], {"allowed_cents": 12000})]


def test_SB5_the_second_payers_lump_on_the_other_line_is_done_on_both_sides(w):
    """The reader's SB5 end to end: Cigna's $60 for both lines' coinsurance is posted on the 11102 line, the claim nets to
    $0. Detection lists the 99213 and the state closes it done (second_payer_paid); the audit counts no line (before: a
    $30 gap held as done)."""
    first_payer(w, 16, lines_=TWO_E2E)
    kk = dict(patient=2, secondary=CIGNA, primary=P["bcbs"])
    rows = ema_claim(16) + ema_claim(16, cpt="11102") + [
        WR.pay(F.link_no(16), "PAPER-C16", 60, cpt="11102", posted=D(2026, 4, 20), payer=CIGNA, **kk)]
    w.load(rows + [late(D(2026, 5, 8))], [ar(16, current=0)])
    w.run(TODAY)
    snb = [(f["procedure_code"], f["work_state"], f["state_rule"]) for f in w.items("signal = 'SECONDARY_NOT_BILLED'")]
    assert snb == [("99213", "done", "second_payer_paid")], snb
    got, summ = w.audit(TODAY)
    assert got == EMPTY, got


def test_SB5_the_first_payers_duplicate_on_the_other_line_is_listed_on_both_sides(w):
    """The guard end to end: the credit on the 11102 line is the first payer's own second $90 (a duplicate), never the
    second payer's money. Detection's item stays in Work now and the audit counts the $30 listed with it."""
    first_payer(w, 16, lines_=TWO_E2E)
    kk = dict(patient=2, secondary=CIGNA, primary=P["bcbs"])
    rows = ema_claim(16) + ema_claim(16, cpt="11102") + [
        WR.pay(F.link_no(16), "PAPER-C16", 90, cpt="11102", posted=D(2026, 4, 20), payer=P["bcbs"], **kk)]
    w.load(rows + [late(D(2026, 5, 8))], [ar(16, current=0)])
    w.run(TODAY)
    snb = [(f["procedure_code"], f["work_state"]) for f in w.items("signal = 'SECONDARY_NOT_BILLED' AND procedure_code = '99213'")]
    assert snb == [("99213", "work_now")], snb
    got, _ = w.audit(TODAY)
    mine = {lst: [x[:4] for x in v if x[0].endswith("99213")] for lst, v in got.items()}
    assert mine == {**EMPTY, "listed": [("2026-03-02|99213", "secondary_not_billed", "second_payer", 3000)]}, got
    # the 11102 the duplicate left at a credit: the first payer paid its own $30 share too, so while that payment stands no second
    # payer owes it and EMA wrote nothing off (D1 of the review of 22 Dec 2026); the credit is work of its own
    dup = {lst: [x[:4] for x in v if x[0].endswith("11102")] for lst, v in got.items()}
    assert dup == EMPTY and wiring(w).get("snb_answered_since_cents") == 3000, (got, wiring(w))


def test_OB3_the_supplements_lump_on_the_other_line_is_done_on_both_sides(w):
    """The reader's OB3 end to end: Medicare crossed the claim over; the supplement's $36 for both lines is posted on the
    11102 line. After the crossover's 45 days the state closes detection's 99213 item done and the audit counts no open
    balance (before: an $18 gap held as done)."""
    two = [(S, code, 150, 72, [("CO", "45", 60), ("PR", "2", 18)], {"allowed_cents": 9000}) for code in ("99213", "11102")]
    medicare_crossed(w, 17, lines_=two)
    kk = dict(patient=2, secondary=SUP, primary=P["medicare"])
    rows = ema_medicare(17) + ema_medicare(17, cpt="11102") + [
        WR.pay(F.link_no(17), "PAPER-C17", 36, cpt="11102", posted=D(2026, 4, 20), payer=SUP, **kk)]
    w.load(rows + [late(D(2026, 5, 23))], [ar(17, second=SUP, current=0, primary=P["medicare"])])
    w.run("2026-05-25")
    snb = [(f["procedure_code"], f["work_state"], f["state_rule"]) for f in w.items("signal = 'SECONDARY_NOT_BILLED'")]
    assert snb == [("99213", "done", "second_payer_paid")], snb
    got, _ = w.audit("2026-05-25")
    assert got == EMPTY, got


def test_N2_the_second_payers_payment_of_the_other_lines_own_share_settles_nothing(kind):
    """N2 of the review of part B: Cigna paid $30 on the 11102 line, that line's own share, and the first payer paid the
    11102 $50 too much: its $50 credit covers the 99213's $30 and the claim nets below $0, but no money of Cigna's is left
    for the 99213. Its $30 stays counted (before: settled, counted nowhere)."""
    c = kind.conn
    two_line_claim(c, 16, other_balance=-5000, other_paid=17000)
    posting(c, 16, 3000)
    posting(c, 16, 5000, payer="TESTCARE HEALTH", group="Testcare Health", role="primary", posted="2026-04-21")
    kind.reopen()
    assert lines(kind.conn) == one("ZZ00T0016|2026-03-02|99213", "gap", 3000, "2026-05-31")


@pytest.mark.parametrize("case", ["first_payers_duplicate_beside_it", "its_own_write_down", "its_own_835_of_the_other", "a_write_off_in_ema",
                                  "patient_paid_the_other", "the_other_answered_twice", "the_other_reversed_and_paid_again",
                                  "a_deductible_with_no_payment", "no_835_of_the_other"])
def test_N2_the_second_payers_payment_of_both_shares_still_settles_the_line(kind, case):
    """The other direction: a payment that covers what the 11102 still owed the second payer and the 99213's $30 settles
    the 99213, whatever else is on the 11102. first_payers_duplicate_beside_it: Cigna's $60, and the first payer's $50 too
    much. its_own_write_down: Cigna allowed $10 less on the 11102 and paid $50. its_own_835_of_the_other: the same, with
    Cigna's remittance of the 11102 on file. a_write_off_in_ema: the same $10 written off by a person as non-contractual.
    patient_paid_the_other: the patient paid the 11102's $30, so Cigna's $30 there is the
    99213's. the_other_answered_twice: the first payer sent the same answer of the 11102 again (one share, never two).
    the_other_reversed_and_paid_again: it took its answer back and left $20 in the new one. a_deductible_with_no_payment:
    it put the 11102's whole $120 on the deductible, and Cigna paid $150. no_835_of_the_other: no remittance answers the
    11102, so nothing says what it owed: EMA's credit decides, as before."""
    c = kind.conn
    if case in ("a_deductible_with_no_payment", "no_835_of_the_other"):
        two = TWO[:1] + ([("11102", 150, 0, [("CO", "45", 30), ("PR", "1", 120)], SVC)] if case.startswith("a_") else [])
        remit(c, "2026-04-01", "ZZ00T0016C001", two)
        ema(c, 16)
        ema(c, 16, code="11102", ins_paid=15000, balance=-3000, contractual=3000)
        posting(c, 16, 15000 if case.startswith("a_") else 6000)
    else:
        kw, cents = {"first_payers_duplicate_beside_it": (dict(ins_paid=20000, balance=-8000, contractual=3000), 6000),
                     "its_own_write_down": (dict(ins_paid=14000, balance=-3000, contractual=4000), 5000),
                     "its_own_835_of_the_other": (dict(ins_paid=14000, balance=-3000, contractual=4000), 5000),
                     "a_write_off_in_ema": (dict(ins_paid=14000, balance=-3000, contractual=3000, noncontractual=1000), 5000),
                     "patient_paid_the_other": (dict(ins_paid=12000, balance=-3000, contractual=3000, pat=3000), 3000),
                     "the_other_answered_twice": (dict(ins_paid=15000, balance=-3000, contractual=3000), 6000),
                     "the_other_reversed_and_paid_again": (dict(ins_paid=15000, balance=-3000, contractual=3000), 5000)}[case]
        remit(c, "2026-04-01", "ZZ00T0016C001", TWO)
        if case == "its_own_835_of_the_other":
            remit(c, "2026-04-18", "ZZ00T0016C001", [("11102", 150, 50, [("OA", "23", 90), ("CO", "45", 10)], SVC)], payer="CIGNA TEST",
                  payer_id="CG001", status="2")
        elif case == "the_other_answered_twice":
            remit(c, "2026-04-02", "ZZ00T0016C001", TWO[1:])
        elif case == "the_other_reversed_and_paid_again":
            remit(c, "2026-04-02", "ZZ00T0016C001", [("11102", -150, -90, [("CO", "45", -30), ("PR", "2", -30)], SVC)], status="22")
            remit(c, "2026-04-02", "ZZ00T0016C001", [("11102", 150, 100, [("CO", "45", 30), ("PR", "2", 20)], SVC)])
        ema(c, 16)
        ema(c, 16, code="11102", **kw)
        posting(c, 16, cents)
        if case == "first_payers_duplicate_beside_it":
            posting(c, 16, 5000, payer="TESTCARE HEALTH", group="Testcare Health", role="primary", posted="2026-04-21")
    kind.reopen()
    assert lines(kind.conn) == EMPTY


@pytest.mark.parametrize("case,settled", [
    ("its_own_share", False),               # Cigna's $30 is the 11102's; the credit is the first payer's $50 too much
    ("a_dollar_short", False),              # $59 beside the same $50: $29 is left for the 99213's $30
    ("both_shares", True),                  # $60 beside the same $50
    ("its_own_write_down", True),           # $50, and the $10 Cigna did not allow on the 11102 written off
    ("its_own_835_of_the_other", True),     # the same, with Cigna's remittance of the 11102 on file
    ("patient_paid_the_other", True),       # the patient paid the 11102's $30 before Cigna's $30 came
    ("a_new_answer_left_less", True),       # the first payer took its answer back and left $20 on the 11102: Cigna's $50
])
def test_N2_what_the_second_payer_paid_on_the_other_line_is_read_the_same_on_both_sides(w, case, settled):
    """N2 end to end. Where Cigna's posting on the 11102 covers that line's own share and the 99213's $30, the state closes
    detection's item done and the audit counts no line. Where it does not, the item stays in Work now and the audit counts
    its $30 with it (before: the first payer's money closed the item as paid by Cigna, and the audit counted nothing)."""
    first_payer(w, 16, lines_=TWO_E2E)
    kk = dict(patient=2, secondary=CIGNA, primary=P["bcbs"])
    on = dict(cpt="11102", posted=D(2026, 4, 20))
    cigna = lambda usd: WR.pay(F.link_no(16), "PAPER-C16", usd, payer=CIGNA, **on, **kk)       # noqa: E731
    twice = WR.pay(F.link_no(16), "PAPER-B16", 50, payer=P["bcbs"], **on, **kk)
    less = WR.adj(F.link_no(16), "CO-45", 10, contractual=True, payer=CIGNA, **on, **kk)
    more = {"its_own_share": [cigna(30), twice], "a_dollar_short": [cigna(59), twice], "both_shares": [cigna(60), twice],
            "its_own_write_down": [cigna(50), less], "its_own_835_of_the_other": [cigna(50), less],
            "patient_paid_the_other": [cigna(30), F.production_row(payer="Patient", link=None, cpt="11102", patient=2,
                                                                   svc=D(2026, 3, 2), posted=D(2026, 4, 5), pat_paid=30)],
            "a_new_answer_left_less": [cigna(50)] + [WR.pay(F.link_no(16), F.check_no(260), usd, cpt="11102", posted=D(2026, 4, 12),
                                                            payer=P["bcbs"], **kk) for usd in (-90, 100)]}[case]
    if case == "its_own_835_of_the_other":
        first_payer(w, 16, payer="CIGNA TEST", status="2", paid_on="2026-04-18", trace=F.check_no(270),
                    lines_=[(S, "11102", 150, 50, [("OA", "23", 90), ("CO", "45", 10)], {"allowed_cents": 14000})])
    if case == "a_new_answer_left_less":
        back = [(S, c, -150, -90, [("CO", "45", -30), ("PR", "2", -30)], {"allowed_cents": -12000}) for c in ("99213", "11102")]
        first_payer(w, 16, lines_=back, status="22", paid_on="2026-04-10", trace=F.check_no(260))
        first_payer(w, 16, lines_=[TWO_E2E[0], (S, "11102", 150, 100, [("CO", "45", 30), ("PR", "2", 20)], {"allowed_cents": 12000})],
                    paid_on="2026-04-10", trace=F.check_no(261))
    w.load(ema_claim(16) + ema_claim(16, cpt="11102") + more + [late(D(2026, 5, 15))], [ar(16, current=0)])
    today = "2026-05-15"
    w.run(today)
    snb = [(f["procedure_code"], f["work_state"], f["state_rule"] == "second_payer_paid")
           for f in w.items("signal = 'SECONDARY_NOT_BILLED'")]
    assert snb == [("99213", "done", True) if settled else ("99213", "work_now", False)], snb
    got, _ = w.audit(today)
    mine = {lst: [x[:4] for x in v] for lst, v in got.items()}
    assert mine == (EMPTY if settled else {**EMPTY, "listed": [("2026-03-02|99213", "secondary_not_billed", "second_payer", 3000)]}), got


@pytest.mark.parametrize("cigna,settled", [(30, False), (60, True)])
def test_N2_on_a_claim_entered_again_the_other_lines_share_is_on_the_voided_claims_remittance(w, cigna, settled):
    """N2 on a claim EMA voided and entered again (N1): the only remittance that says what the 11102 needed names the voided
    claim. Cigna pays the new claim's 11102 $30, its own share, beside $50 the first payer paid too much: the new claim's
    99213 keeps its $30 on both sides. Its $60 for both lines closes the item done."""
    first_payer(w, 8, lines_=TWO_E2E)
    codes = ("99213", "11102")
    void = [r for c in codes for r in (
        WR.charge(F.link_no(8), cpt=c, amount=-150, posted=D(2026, 4, 10), **KK),
        WR.pay(F.link_no(8), F.check_no(108), -90, cpt=c, posted=D(2026, 4, 10), payer=P["bcbs"], **KK),
        WR.adj(F.link_no(8), "CO-45", -30, cpt=c, posted=D(2026, 4, 10), contractual=True, payer=P["bcbs"], **KK))]
    new = [r for c in codes for r in ema_claim(9, cpt=c, posted=D(2026, 4, 10), check=F.check_no(108))]
    w.load([r for c in codes for r in ema_claim(8, cpt=c)] + void + new + [
        WR.pay(F.link_no(9), "PAPER-C9", cigna, cpt="11102", posted=D(2026, 4, 20), payer=CIGNA, **KK),
        WR.pay(F.link_no(9), "PAPER-B9", 50, cpt="11102", posted=D(2026, 4, 21), payer=P["bcbs"], **KK),
        late(D(2026, 5, 8))], [ar(8, current=0), ar(9, current=0)])
    w.run(TODAY)
    snb = [(f["procedure_code"], f["work_state"], f["state_rule"] == "second_payer_paid")
           for f in w.items("signal = 'SECONDARY_NOT_BILLED' AND COALESCE(stale, 0) = 0")]
    assert snb == [("99213", "done", True) if settled else ("99213", "work_now", False)], snb
    got, _ = w.audit(TODAY)
    mine = {lst: [x[:4] for x in v] for lst, v in got.items()}
    assert mine == (EMPTY if settled else {**EMPTY, "listed": [("2026-03-02|99213", "secondary_not_billed", "second_payer", 3000)]}), got


# ----------------------------------------------------------------------------- SB11, OB4 and SB20: the patient's other EMA claim
def other_ema_claim(c, n: int, *, person: int | None = 7, payer: str = CIGNA, cents: int = 3000, posted: str = "2026-04-20",
                    svc: str = SVC, code: str = "99213", group: str | None = None, **kw) -> None:
    """EMA claim 500 + n of another bill for a patient (`person`: the keyed name and birth date), with `payer`'s payment of
    `cents` posted on `posted` for the date and code: the second payer's own claim, which EMA keeps apart. Its line names no
    second payer and holds no balance, so it is no line of its own to the audit."""
    ema_line(c, 500 + n, svc=svc, cpt=code, bill=f"ZZ00T{n:04d}", person=person, primary_payer=payer, payer_group=group,
             ins_paid=cents, balance=0, status_class="paid", first_charge_posted=svc, **kw)
    payment(c, 500 + n, posted, cents, svc=svc, cpt=code, check=f"PAPER{n}", role="primary", payer=payer)


def test_SB11_the_second_payers_payment_on_the_patients_other_ema_claim_answers_the_line(kind):
    """Cigna paid the $30 on another EMA claim of the patient for the same date and code (another bill): detection reads
    it through the patient's other claims (other_paid) and makes no item; the audit, reading the patient's other EMA lines
    (ema_lines.person) the same way, counts no line (before: a $30 gap with no item)."""
    c = kind.conn
    first(c, 8)
    ema(c, 8, person=7)
    other_ema_claim(c, 18)
    kind.reopen()
    assert lines(kind.conn) == EMPTY


def test_OB4_the_supplements_payment_on_the_patients_other_ema_claim_answers_the_crossover(kind):
    """OB4: Medicare crossed the claim over; the supplement paid its $18 on the patient's other EMA claim of the date and
    code. After the crossover's 45 days, no open balance."""
    c = kind.conn
    first(c, 10, **MED)
    ema_med(c, 10, person=7)
    other_ema_claim(c, 18, payer=SUP, cents=1800)
    kind.reopen()
    assert lines(kind.conn, "2026-05-25") == EMPTY


@pytest.mark.parametrize("case", ["no_person", "another_person", "before_the_first_payment", "the_first_payers_own", "medicare_again",
                                  "another_code", "another_day", "a_product_row", "a_facility_line", "a_zero_row"])
def test_SB11_what_is_no_answer_on_the_patients_other_claims(kind, case):
    """The guards (the fix's risk: a payment that is no answer of this line hides a real share). The share stays counted
    when the line has no person (no birth date: a name alone proves nothing), when the other claim is another person's (a
    namesake: SB12), when the other payment came before the first payer's payment, when it is the first payer's own
    (Testcare under any of its names, or Medicare's under another of its contractors' names), when it is for another code
    or another day, when the other line is a product row or the surgery center's claim, or when it paid nothing."""
    c = kind.conn
    if case == "medicare_again":
        first(c, 8, **MED)
        ema_med(c, 8, person=7)
    else:
        first(c, 8)
        ema(c, 8, person=None if case == "no_person" else 7)
    kw = {"no_person": {}, "another_person": {"person": 9}, "before_the_first_payment": {"posted": "2026-03-20"},
          "the_first_payers_own": {"payer": "TESTCARE HEALTH", "group": "Testcare Health"},
          "medicare_again": {"payer": "MEDICARE OF KENTUCKY TEST", "group": "Medicare KY (CGS J15)", "cents": 1800},
          "another_code": {"code": "99214"}, "another_day": {"svc": "2026-03-03"}, "a_product_row": {"flags": 1},
          "a_facility_line": {"facility": 1}, "a_zero_row": {"cents": 0}}[case]
    other_ema_claim(c, 18, **kw)
    kind.reopen()
    day, cents, cat, why = ("2026-05-25", 1800, "open_balance_in_window", "crossover_no_answer") if case == "medicare_again" else \
        (TODAY, 3000, "secondary_not_billed", "second_payer")
    got = lines(kind.conn, day)
    assert [x[:4] for x in got["gap"]] == [(K8, cat, why, cents)], got


def other_claim(n, *, payer=CIGNA, paid=30, contractual=120, patient=2, dob=None, cpt="99213", posted=D(2026, 4, 20), **kw):
    """EMA claim n for the same date and code: the second payer's own claim, which it paid (the patient's other claim)."""
    pk = dict(patient=patient, primary=payer, **({"dob": dob} if dob else {}), **kw)
    return [WR.charge(F.link_no(n), cpt=cpt, **pk),
            WR.pay(F.link_no(n), f"PAPER-{n}", paid, cpt=cpt, posted=posted, payer=payer, **pk),
            WR.adj(F.link_no(n), "CO-45", contractual, cpt=cpt, posted=posted, contractual=True, payer=payer, **pk)]


def test_SB11_the_second_payer_paid_on_the_patients_other_claim_and_neither_side_counts_it(w):
    """The reader's SB11 end to end: Cigna paid the $30 on another EMA claim of the patient (same name and birth date) for
    the date and code. Detection: other_paid, no item. The audit: no line (before: a $30 gap with no item)."""
    first_payer(w, 8)
    w.load(ema_claim(8) + other_claim(18) + [late(D(2026, 5, 8))], [ar(8)])
    w.run(TODAY)
    ln = {r[0]: r[1] for r in w.conn.execute("SELECT link, person FROM ema_lines WHERE link IN (?, ?)", (F.link_no(8), F.link_no(18)))}
    assert ln[F.link_no(8)] is not None and ln[F.link_no(8)] == ln[F.link_no(18)], ln
    assert w.snb() == [] and other_items(w) == [], (w.snb(), other_items(w))
    got, _ = w.audit(TODAY)
    assert got == EMPTY, got


def test_OB4_the_supplement_paid_on_the_patients_other_claim_and_neither_side_counts_it(w):
    """The reader's OB4 end to end: Medicare crossed the claim over and the supplement paid its $18 on the patient's other
    EMA claim. Detection makes no item; after the 45 days the audit counts no open balance."""
    medicare_crossed(w, 10)
    w.load(ema_medicare(10) + other_claim(18, payer=SUP, paid=18, contractual=132) + [late(D(2026, 5, 23))],
           [ar(10, second=SUP, current=18, primary=P["medicare"])])
    w.run("2026-05-25")
    assert w.snb() == [], w.snb()
    got, _ = w.audit("2026-05-25")
    assert got == EMPTY, got


def test_SB20_a_billed_item_closed_paid_on_the_patients_other_claim_is_no_gap(w):
    """The reader's SB20 end to end: a person billed Cigna (Sent) and Cigna's payment came on the patient's other EMA claim
    of the date and code. Detection's _snb_billed_answer finds it by the person and closes the item as Paid; the audit
    reads the patient's other claims the same way and counts no line (before: a $30 gap held as done)."""
    first_payer(w, 8)
    w.load(ema_claim(8) + [late(D(2026, 5, 8))], [ar(8)])
    w.run(TODAY)
    fid = w.items("signal = 'SECONDARY_NOT_BILLED'")[0]["finding_id"]
    assert actions.apply_status(w.conn, fid, "appealed", "Billed: Cigna, May 10", None, "Biller One", at="2026-05-10T15:00:00+00:00")
    w.conn.commit()
    w.load(ema_claim(8) + other_claim(18, posted=D(2026, 5, 20)) + [late(D(2026, 5, 23))])
    w.run("2026-05-25")
    f = w.items("signal = 'SECONDARY_NOT_BILLED'")
    assert [(x["status"], x["work_state"]) for x in f] == [("resolved", "done")], f
    got, _ = w.audit("2026-05-25")
    assert got == EMPTY, got


def test_SB12_another_patient_of_the_same_name_keeps_the_audits_line(w):
    """The guard end to end: another person of the same name (another birth date) was paid by another payer that day for
    the same code. The audit reads the patient's other claims by name and birth date together, so it still counts the $30
    nobody paid (detection's own join by name alone is the detection group's SB12)."""
    first_payer(w, 8)
    w.load(ema_claim(8) + other_claim(18, patient=F.PATIENTS[2][0], dob=D(1980, 5, 5)) + [late(D(2026, 5, 8))], [ar(8)])
    w.run(TODAY)
    got, _ = w.audit(TODAY)
    assert [x[:4] for x in got["gap"] + got["listed"]] == [("2026-03-02|99213", "secondary_not_billed", "second_payer", 3000)], got


# ----------------------------------------------------------------------------- other finding 2: whose item holds the line
def item_on(c, n: int, fid: str, signal: str, group: str = "Testcare Health", *, code: str = "99213", status: str = "open",
            work_state: str = "work_now", **kw) -> None:
    """An item on bill n's service: `signal` for payer group `group`."""
    add_item(c, fid, signal=signal, payer_group=group, payer_name=group.upper(), patient_control_number=f"ZZ00T{n:04d}C001",
             procedure_code=code, status=status, work_state=work_state, **kw)


def holding(c, today: str = TODAY) -> list:
    """The next payer's lines with how the audit holds each: (list, key, category, cents, the holding item or None)."""
    sc.self_audit(c, today=today, force=True)
    return sorted((lst, x["key"], x["category"], int(x["cents"]), x["finding_id"])
                  for lst in ("gap", "listed", "held") for x in sc.audit_lists(c, lst, limit=10_000) if x["category"] in NEXT)


@pytest.mark.parametrize("signal,group,status,work_state,want", [
    # the first payer's own item on the service (a downcode, a rate review): it asks nobody to bill the second payer
    ("DOWNCODE_SVC06", "Testcare Health", "open", "work_now", "gap"),
    ("DENIED_AUTH", "Testcare Health", "open", "waiting", "gap"),
    # a person's dismissal of the first payer's item decides nothing about the next payer
    ("DOWNCODE_SVC06", "Testcare Health", "dismissed", "done", "gap"),
    ("DOWNCODE_SVC06", "Testcare Health", "resolved", "done", "gap"),
    # the next payer's own items: billing it, chasing the carrier, its own denial or claim
    ("SECONDARY_NOT_BILLED", "Testcare Health", "open", "work_now", "listed"),
    ("SECONDARY_NOT_BILLED", "Testcare Health", "dismissed", "done", "held"),
    ("FORWARDED_TO_CARRIER", "Testcare Health", "open", "work_now", "listed"),
    ("DENIED_OTHER", "Cigna", "open", "work_now", "listed"),
    ("DENIED_OTHER", "Cigna", "dismissed", "done", "held"),
])
def test_other2_only_an_item_that_works_the_next_payer_holds_its_line(kind, signal, group, status, work_state, want):
    """Other finding 2: the audit held a next payer's line by any item on the service, so a first payer's downcode in Work
    now held Cigna's $30 as listed, and a person's dismissal of it held it as decided, while no item asked anyone to bill
    Cigna. Only an item that asks someone to bill or chase the next payer holds its line now: detection's second payer
    item, the item that expects the carrier's payment, or an item of the second payer on file itself (its denial, its
    claim). A gap names the next payer's items only (none here: no item)."""
    c = kind.conn
    first(c, 8)
    ema(c, 8)
    item_on(c, 8, "a" * 24, signal, group, status=status, work_state=work_state)
    kind.reopen()
    got = holding(kind.conn)
    assert got == [(want, K8, "secondary_not_billed", 3000, None if want == "gap" else "a" * 24)], got


def test_other2_the_first_payers_item_still_holds_the_first_payers_own_line(kind):
    """The guard: the same first payer's item still holds the first payer's own money on the service (its denial, its
    short payment), as before; the next payer's line is judged by the next payer's items. And the other way round (the
    release review's H1): the item that bills Cigna for its share holds none of the first payer's money."""
    c = kind.conn
    item_on(c, 8, "b" * 24, "DOWNCODE_SVC06")
    item_on(c, 8, "c" * 24, "SECONDARY_NOT_BILLED")
    kind.reopen()
    idx = sc._item_index(kind.conn)
    for cat in ("denial_in_window", "short_vs_payer_rate", "auto_written_off_appealable"):
        assert [e[0] for e in sc._line_entries(idx, {"key": K8, "category": cat})] == ["b" * 24], cat
    for cat in NEXT:
        assert [e[0] for e in sc._line_entries(idx, {"key": K8, "category": cat, "second_group": "Cigna"})] == ["c" * 24], cat


RECODED = [(S, "99212", 150, 70, [("CO", "45", 50), ("PR", "2", 30)], {"allowed_cents": 10000, "original_procedure_code": "99213"})]


@pytest.mark.parametrize("decided", [False, True])
def test_other2_the_first_payers_downcode_never_holds_the_second_payers_share(w, decided):
    """The reader's SB13 world end to end: the first payer paid the 99213 as 99212 (SVC06) and left $30 coinsurance.
    Detection lists the downcode (the first payer's item) and, since it keys a recoded line by the code billed (SB13 of the
    detection group: it keyed the code paid, and listed nothing), Cigna's $30 on a second payer item of its own: the audit's
    line is listed by that item, never by the downcode. On a day detection misses the share (its item taken away here), the
    audit does not read the downcode in Work now, or a person's letting it go, as holding Cigna's $30: a gap with no item
    (before: listed, or held by the dismissal)."""
    first_payer(w, 8, lines_=RECODED)
    w.load(ema_claim(8, paid=70, co45=50) + [late(D(2026, 5, 8))], [ar(8)])
    w.run(TODAY)
    dc = w.items("signal = 'DOWNCODE_SVC06'")
    assert len(dc) == 1 and [x[:5] for x in w.snb()] == [("work_now", "open", "open", 0, 3000)], (dc, w.snb())
    if decided:
        assert actions.apply_status(w.conn, dc[0]["finding_id"], "dismissed", "Recode accepted", None, "Biller One",
                                    at="2026-05-10T15:00:00+00:00")
        w.conn.commit()
        w.run("2026-05-11")
    got, _ = w.audit("2026-05-11")
    line = ("2026-03-02|99213", "secondary_not_billed", "second_payer", 3000)
    assert got == {**EMPTY, "listed": [line + (("work_now", "open", "SECONDARY_NOT_BILLED"),)]}, got
    w.conn.execute("DELETE FROM findings WHERE signal = 'SECONDARY_NOT_BILLED'")
    w.conn.commit()
    got, _ = w.audit("2026-05-11")
    assert got == {**EMPTY, "gap": [line + ("no_item",)]}, got


@pytest.mark.parametrize("says", OPEN)
def test_other2_the_second_payers_own_denial_holds_its_line(w, says):
    """The guard end to end (the reader's SB2 status 19 case): Cigna's own $0 answer with status 19 (CO-22). Detection
    lists DENIED_OTHER for Cigna, the second payer on file: that item works the next payer. Since SB2 the answer itself
    answers the share (another payer group's answer after the first payer's payment, at any status, as detection reads
    it): no open balance line; the denial is the work. That denial is a $30 line of the denials row, listed by its item, while
    EMA holds the $30 open, whether it calls the claim pending or paid."""
    first_payer(w, 8)
    WR.remit(w.s, trace=F.check_no(208), paid_on="2026-04-15", payer="CIGNA TEST", status="19",
             claims=[{"pcn": F.claim_id(8), "last": "SAMPLE", "first": "DELTA", "lines": [(S, "99213", 150, 0, [("CO", "22", 30)])]}])
    w.load(ema_claim(8, status=EMA_STATUS[says]) + [late(D(2026, 5, 18))], [ar(8, status=EMA_STATUS[says])])
    w.run("2026-05-20")
    assert other_items(w) == [("DENIED_OTHER", "work_now", "open", "Cigna")], other_items(w)
    (item,) = w.items("signal = 'DENIED_OTHER'")
    got, summ = w.audit("2026-05-20")
    every = [(lst, x["category"], int(x["cents"]), x["finding_id"]) for lst in ("gap", "listed", "held", "unseen", "past_window")
             for x in sc.audit_lists(w.conn, lst, limit=10_000) if x["key"].endswith("|99213")]
    assert got == EMPTY, got
    assert every == [("listed", "second_payer_denied", 3000, item["finding_id"])] and zero_figures(summ) == {}, every


def past_held(c, today: str = "2027-04-15") -> list:
    """The next payer's lines past their window with the item each names: (key, cents, the item or None)."""
    sc.self_audit(c, today=today, force=True)
    return sorted((x["key"], int(x["cents"]), x["finding_id"]) for x in sc.audit_lists(c, "past_window", limit=10_000)
                  if x["category"] in NEXT)


@pytest.mark.parametrize("items,want", [
    ([], None),
    # the first payer's own items on the service, open or decided by a person: they ask nobody to bill the second payer
    ([("DENIED_AUTH", "Testcare Health", "open", "work_now")], None),
    ([("DOWNCODE_SVC06", "Testcare Health", "dismissed", "done")], None),
    # the second payer's own, alone and beside the first payer's (whose id sorts first)
    ([("SECONDARY_NOT_BILLED", "Testcare Health", "open", "expired")], 0),
    ([("DENIED_OTHER", "Cigna", "open", "expired")], 0),
    ([("DENIED_AUTH", "Testcare Health", "open", "work_now"), ("SECONDARY_NOT_BILLED", "Testcare Health", "open", "expired")], 1),
])
def test_N6_a_line_past_its_window_names_only_an_item_that_works_the_next_payer(kind, items, want):
    """The review's N6: Cigna's $30 is past its window (a year from the first payer's answer), and the service has the first payer's own denial item. The
    list of lines past their window named that denial as the item that holds Cigna's money, so a person who opened it found
    nothing about Cigna. It now names only an item that works the next payer, as the lines inside their window do, and no
    item where there is none."""
    c = kind.conn
    first(c, 8)
    ema(c, 8)
    for i, (signal, group, status, work_state) in enumerate(items):
        item_on(c, 8, "ab"[i] * 24, signal, group, status=status, work_state=work_state)
    kind.reopen()
    assert past_held(kind.conn) == [(K8, 3000, None if want is None else "ab"[want] * 24)]


def test_N6_a_line_past_its_window_on_a_claim_entered_again_names_the_item_on_the_voided_claim(kind):
    """EMA voided bill 8 and entered the claim again as bill 9: detection's item names bill 8, whose remittance it bills. Past
    the window the new claim's line names that item too, never the first payer's denial item on the new claim."""
    c = kind.conn
    first(c, 8)
    voided(c, 8, person=7)
    ema(c, 9, balance=3000, person=7, posted="2026-04-20")
    item_on(c, 8, "b" * 24, "SECONDARY_NOT_BILLED", work_state="expired")
    item_on(c, 9, "a" * 24, "DENIED_AUTH")
    kind.reopen()
    assert past_held(kind.conn) == [(f"ZZ00T0009|{SVC}|99213", 3000, "b" * 24)]


def test_N6_the_first_payers_line_past_its_window_still_names_its_item(kind):
    """The guard: a first payer's denial past its window (a year from its answer) names the first payer's item, as before."""
    c = kind.conn
    remit(c, "2025-09-20", "ZZ00T0008C001", [("99213", 150, 0, [("CO", "197", 150)], "2025-09-10")], status="1")
    item_on(c, 8, "a" * 24, "DENIED_AUTH", work_state="expired")
    c.execute("UPDATE findings SET service_date = '2025-09-10'")
    c.commit()
    kind.reopen()
    sc.self_audit(kind.conn, today="2026-09-25", force=True)
    got = [(x["key"], x["category"], x["finding_id"]) for x in sc.audit_lists(kind.conn, "past_window", limit=10_000)]
    assert got == [("ZZ00T0008|2025-09-10|99213", "denial_in_window", "a" * 24)], got


# ----------------------------------------------------------------------------- SB19: the second payer's claim item
K8G = f"ZZ00T0008|{SVC}|G2211"
CLAIM_LINES = {"lines": [["99213", SVC, 3000], ["G2211", SVC, 300]]}


def claim_and_g2211(c) -> None:
    """The first payer's 835 for bill 8 with a 99213 ($30 coinsurance left) and a G2211 ($3 left) on one claim, and EMA's two
    lines with those balances, Cigna on file."""
    remit(c, "2026-04-01", "ZZ00T0008C001", [("99213", 150, 90, [("CO", "45", 30), ("PR", "2", 30)], SVC),
                                            ("G2211", 30, 12, [("CO", "45", 15), ("PR", "2", 3)], SVC)])
    ema(c, 8)
    ema(c, 8, code="G2211", ins_paid=1200, balance=300, charges=3000, ins_charges=3000)


@pytest.mark.parametrize("signal", ["NOT_SENT", "REJECTED_PRE_PAYER", "NO_ANSWER"])
def test_SB19_the_second_payers_open_claim_item_holds_every_line_it_lists(kind, signal):
    """EMA's A/R shows the claim to Cigna not sent, rejected or never answered: detection makes one claim item for Cigna
    that names the largest line (99213) and lists both lines in its evidence. While it is open it holds both: the G2211
    is listed by it too (before: a $3 gap with no item)."""
    c = kind.conn
    claim_and_g2211(c)
    item_on(c, 8, "d" * 24, signal, "Cigna", evidence=json.dumps(CLAIM_LINES))
    kind.reopen()
    assert holding(kind.conn) == [("listed", K8, "secondary_not_billed", 3000, "d" * 24),
                                  ("listed", K8G, "secondary_not_billed", 300, "d" * 24)]


@pytest.mark.parametrize("status,work_state,want", [
    ("open", "done", "gap"),            # closed by RemitWatch (NEW1's wrong closure on the first payer's payment): holds nothing
    ("open", "expired", "gap"),
    ("resolved", "done", "gap"),        # closed by RemitWatch with its note
    ("dismissed", "done", "held"),      # a person let the claim to Cigna go: the money has its owner
    ("lost", "accepted", "held"),
])
def test_SB19_a_closed_claim_item_never_holds_the_lines_it_lists(kind, status, work_state, want):
    """Only while the claim item is open does it hold the other lines it lists, so a closure the rules made (a wrong one,
    NEW1: the first payer's own earlier payment read as the second payer's) never hides the G2211; a person's decision on
    the claim to Cigna holds them, as it holds the line it names."""
    c = kind.conn
    claim_and_g2211(c)
    auto = "Closed by RemitWatch: invented" if status == "resolved" else None
    item_on(c, 8, "d" * 24, "REJECTED_PRE_PAYER", "Cigna", status=status, work_state=work_state, evidence=json.dumps(CLAIM_LINES),
            auto_note=auto)
    kind.reopen()
    got = dict(((x[1], (x[0], x[4])) for x in holding(kind.conn)))
    assert got[K8G] == ((want, "d" * 24) if want == "held" else ("gap", None)), got


def test_SB19_the_first_payers_claim_item_holds_none_of_the_next_payers_lines(kind):
    """The guard (the fix's risk, SB13's masking): the claim item of the Primary coverage, the first payer's own, holds
    none of the next payer's lines, the one it names nor the ones it lists."""
    c = kind.conn
    claim_and_g2211(c)
    item_on(c, 8, "e" * 24, "NO_ANSWER", "Testcare Health", evidence=json.dumps(CLAIM_LINES))
    kind.reopen()
    assert holding(kind.conn) == [("gap", K8, "secondary_not_billed", 3000, None), ("gap", K8G, "secondary_not_billed", 300, None)]


def test_SB19_a_claim_item_holds_only_the_next_payers_lines(kind):
    """The second payer's claim item holds the lines it lists for the next payer's money only: the first payer's own
    lines on those services are judged by the first payer's items, as before (the index of the first payer's lines is
    unchanged)."""
    c = kind.conn
    item_on(c, 8, "d" * 24, "NOT_SENT", "Cigna", evidence=json.dumps(CLAIM_LINES))
    kind.reopen()
    idx = sc._item_index(kind.conn)
    assert sc._line_entries(idx, {"key": K8G, "category": "denial_in_window"}) == []
    assert [e[0] for e in sc._line_entries(idx, {"key": K8G, "category": "secondary_not_billed", "second_group": "Cigna"})] == ["d" * 24]


@pytest.mark.parametrize("status", ["Batched for Printing", "Rejected"])
def test_SB19_the_second_payers_claim_item_holds_both_lines_end_to_end(w, status):
    """The reader's SB19 end to end: the first payer paid by paper check (no 835, as SB3), so nothing closes the claim item
    detection makes for Cigna (NOT_SENT or REJECTED_PRE_PAYER): it names the 99213 and lists both lines. The audit holds
    the G2211 by it too (before: a $3 gap with no item)."""
    rows = (ema_claim(8, check="PAPER-8") + ema_claim(8, cpt="G2211", amount=30, paid=12, co45=15, check="PAPER-8")
            + [late(D(2026, 5, 8))])
    a = [F.ar_row(claim=F.claim_id(8), link=F.link_no(8), coverage="Secondary", status=status, current=c, aging=D(2026, 5, 8),
                  patient=2, svc=D(2026, 3, 2), cpt=cpt, primary=P["bcbs"], secondary=CIGNA) for cpt, c in (("99213", 30.0), ("G2211", 3.0))]
    w.load(rows, a)
    w.run(TODAY)
    sig = "NOT_SENT" if status.startswith("Batched") else "REJECTED_PRE_PAYER"
    made = w.items("COALESCE(stale,0)=0")
    assert [(f["signal"], f["procedure_code"], f["work_state"]) for f in made] == [(sig, "99213", "work_now")], made
    got, _ = w.audit(TODAY)
    assert got["gap"] == [] and [x[:4] for x in got["listed"]] == [
        ("2026-03-02|99213", "secondary_not_billed", "second_payer", 3000),
        ("2026-03-02|G2211", "secondary_not_billed", "second_payer", 300)], got
    assert {x[4][2] for x in got["listed"]} == {sig}, got


@pytest.mark.parametrize("status", ["Batched for Printing", "Rejected"])
def test_SB19_with_the_first_payers_835_the_lines_follow_the_claim_items_state(w, status):
    """NEW1's world end to end: the first payer's 835 is on file and EMA's lines are flagged (a patient's row on the claim's
    link). The state no longer closes the claim item for Cigna on the first payer's own payment (NEW1), and detection lists
    the 99213's $30 on a flagged line too (SB10): both items stay listed, as the detection group holds them, and the
    audit counts each line once. The G2211, which gets no second payer item, is listed by the claim item. Without the second
    payer item the claim item lists both, and the lines follow its state: closed by RemitWatch, as NEW1's wrong closure
    left it, it holds neither, and both are gaps."""
    lines_ = [(S, "99213", 150, 90, [("CO", "45", 30), ("PR", "2", 30)], {"allowed_cents": 12000}),
              (S, "G2211", 30, 12, [("CO", "45", 15), ("PR", "2", 3)], {"allowed_cents": 1500})]
    first_payer(w, 8, lines_=lines_)
    kk = dict(primary=P["bcbs"], secondary=CIGNA)
    rows = (ema_claim(8) + ema_claim(8, cpt="G2211", amount=30, paid=12, co45=15) + [late(D(2026, 5, 8))]
            + [patient_paid(8, 0, on_link=True, cpt=c, **kk) for c in ("99213", "G2211")])
    a = [F.ar_row(claim=F.claim_id(8), link=F.link_no(8), coverage="Secondary", status=status, current=c, aging=D(2026, 5, 8),
                  patient=2, svc=D(2026, 3, 2), cpt=cpt, primary=P["bcbs"], secondary=CIGNA) for cpt, c in (("99213", 30.0), ("G2211", 3.0))]
    w.load(rows, a)
    w.run(TODAY)
    sig = "NOT_SENT" if status.startswith("Batched") else "REJECTED_PRE_PAYER"
    made = sorted((f["signal"], f["procedure_code"], f["work_state"]) for f in w.items("COALESCE(stale,0)=0"))
    # (the claim to Cigna and the share it asks for are one row: the share waits under a rejected claim since 24 Dec 2026, under one that
    # never left EMA since 28 Dec 2026)
    assert made == sorted([(sig, "99213", "work_now"), ("SECONDARY_NOT_BILLED", "99213", "waiting")]), made
    both = [("2026-03-02|99213", "secondary_not_billed", "second_payer", 3000),
            ("2026-03-02|G2211", "secondary_not_billed", "second_payer", 300)]
    got, _ = w.audit(TODAY)
    assert got["gap"] == [] and [x[:4] for x in got["listed"]] == both, got
    assert got["listed"][1][4] == ("work_now", "open", sig), got
    w.conn.execute("DELETE FROM findings WHERE signal = 'SECONDARY_NOT_BILLED'")
    w.conn.commit()
    got, _ = w.audit(TODAY)
    assert got["gap"] == [] and got["listed"] == [x + (("work_now", "open", sig),) for x in both], got
    w.conn.execute("UPDATE findings SET work_state = 'done', state_rule = 'paid_later_835' WHERE signal = ?", (sig,))
    w.conn.commit()
    got, _ = w.audit(TODAY)
    assert got["listed"] == [] and [x[:4] for x in got["gap"]] == both, got
    assert got["gap"][1][4] == "no_item", got          # the G2211: the closed item never names it


# ----------------------------------------------------------------------------- SB8 and OB5: a G2211 beside an E/M with an item
def em_and_g2211(c, n: int = 8, *, em: str = "99213", svc: str = SVC, crossed: bool = False) -> None:
    """The first payer's 835 for bill n with an E/M (`em`) and a G2211 on one claim, and EMA's two lines with what is left
    open: by default $30 and $3 coinsurance after a commercial payer, Cigna on file; `crossed`: Medicare's $18 and $3.20
    after it crossed the claim over to a supplement (status 19)."""
    if crossed:
        remit(c, "2026-04-01", f"ZZ00T{n:04d}C001", [(em, 150, 72, [("CO", "45", 60), ("PR", "2", 18)], svc),
                                                    ("G2211", 30, 12.8, [("CO", "45", 14), ("PR", "2", 3.2)], svc)],
              payer="MEDICARE TEST REGION", payer_id="MR001", status="19", cfi="MB")
        ema_med(c, n, code=em, svc=svc)
        ema(c, n, code="G2211", svc=svc, second=SUP, group="Medicare (other)", kind_="medicare", primary="MEDICARE TEST REGION",
            ins_paid=1280, balance=320)
        return
    remit(c, "2026-04-01", f"ZZ00T{n:04d}C001", [(em, 150, 90, [("CO", "45", 30), ("PR", "2", 30)], svc),
                                                ("G2211", 30, 12, [("CO", "45", 15), ("PR", "2", 3)], svc)])
    ema(c, n, code=em, svc=svc)
    ema(c, n, code="G2211", svc=svc, ins_paid=1200, balance=300, charges=3000, ins_charges=3000)


@pytest.mark.parametrize("em", ["99213", "99215", "99202"])
def test_SB8_a_listed_second_payer_item_on_the_em_holds_the_g2211(kind, em):
    """SB8 (the owner's G2211 question is open): detection bills the second payer for the E/M's $30 and makes no item of
    its own for the G2211's $3 (it leaves G2211 out). Until the owner answers, the audit holds the G2211 by the second payer
    item listed on an E/M of the same bill and date, whose work bills the claim: listed (before: a $3 gap with no item)."""
    c = kind.conn
    em_and_g2211(c, em=em)
    item_on(c, 8, "f" * 24, "SECONDARY_NOT_BILLED", code=em)
    kind.reopen()
    assert holding(kind.conn) == [("listed", f"ZZ00T0008|{SVC}|{em}", "secondary_not_billed", 3000, "f" * 24),
                                  ("listed", K8G, "secondary_not_billed", 300, "f" * 24)]


def test_OB5_a_listed_second_payer_item_on_the_em_holds_the_g2211_after_a_crossover(kind):
    """OB5: the same after Medicare crossed the claim over: the supplement's item on the 99213, listed, holds the G2211's
    $3.20 open balance after the crossover's 45 days."""
    c = kind.conn
    em_and_g2211(c, crossed=True)
    item_on(c, 8, "f" * 24, "SECONDARY_NOT_BILLED", "Medicare (other)")
    kind.reopen()
    assert holding(kind.conn, "2026-05-25") == [("listed", K8, "open_balance_in_window", 1800, "f" * 24),
                                                ("listed", K8G, "open_balance_in_window", 320, "f" * 24)]


@pytest.mark.parametrize("case", ["closed_done", "closed_expired", "resolved_by_remitwatch", "dismissed_by_a_person",
                                  "not_an_em", "another_day", "another_bill", "the_first_payers_item", "a_carrier_item"])
def test_SB8_only_a_listed_second_payer_item_on_the_same_claims_em_holds_the_g2211(kind, case):
    """The guards (the fix's risk: the E/M item's closure would hold the G2211 when the second payer paid the E/M's share and
    not the G2211's). The G2211 stays a gap with no item when the E/M's item is closed (done, expired, closed by
    RemitWatch), when a person let the E/M's share go (a decision about that line only), when the item is on a code that is
    no E/M, on another day or another bill, or when it is the first payer's own item or a carrier's item on the E/M."""
    c = kind.conn
    em_and_g2211(c)
    n, signal, kw = 8, "SECONDARY_NOT_BILLED", {}
    if case == "closed_done":
        kw = dict(work_state="done")
    elif case == "closed_expired":
        kw = dict(work_state="expired")
    elif case == "resolved_by_remitwatch":
        kw = dict(status="resolved", work_state="done", auto_note="Closed by RemitWatch: invented")
    elif case == "dismissed_by_a_person":
        kw = dict(status="dismissed", work_state="done")
    elif case == "not_an_em":
        remit(c, "2026-04-01", "ZZ00T0008C001", [("11102", 150, 90, [("CO", "45", 30), ("PR", "2", 30)], SVC)])
        ema(c, 8, code="11102")
        kw = dict(code="11102")
    elif case == "another_day":
        kw = dict(service_date="2026-03-03")
    elif case == "another_bill":
        em_and_g2211(c, 9)
        n = 9
    elif case == "the_first_payers_item":
        signal = "DOWNCODE_SVC06"
    elif case == "a_carrier_item":
        signal = "FORWARDED_TO_CARRIER"
    item_on(c, n, "f" * 24, signal, **kw)
    kind.reopen()
    got = {x[1]: (x[0], x[4]) for x in holding(kind.conn)}
    assert got[K8G] == ("gap", None), got


def test_SB8_the_g2211_beside_an_em_is_listed_end_to_end(w):
    """The reader's SB8 end to end: Blue Cross paid a 99213 and a G2211 and left $30 and $3 coinsurance; Cigna on file was
    never billed. Detection lists its second payer item for the 99213 only; the audit lists both lines by it (before: the
    G2211 a $3 gap with no item)."""
    lines_ = [(S, "99213", 150, 90, [("CO", "45", 30), ("PR", "2", 30)], {"allowed_cents": 12000}),
              (S, "G2211", 30, 12, [("CO", "45", 15), ("PR", "2", 3)], {"allowed_cents": 1500})]
    first_payer(w, 8, lines_=lines_)
    w.load(ema_claim(8) + ema_claim(8, cpt="G2211", amount=30, paid=12, co45=15) + [late(D(2026, 5, 8))], [ar(8, current=33)])
    w.run(TODAY)
    snb = [(f["procedure_code"], f["work_state"]) for f in w.items("signal = 'SECONDARY_NOT_BILLED'")]
    assert snb == [("99213", "work_now")], snb
    got, _ = w.audit(TODAY)
    assert got["gap"] == [] and [x[:4] for x in got["listed"]] == [
        ("2026-03-02|99213", "secondary_not_billed", "second_payer", 3000),
        ("2026-03-02|G2211", "secondary_not_billed", "second_payer", 300)], got
    assert got["listed"][1][4][2] == "SECONDARY_NOT_BILLED", got


def test_OB5_the_g2211_after_a_crossover_is_listed_end_to_end(w):
    """The reader's OB5 end to end: Medicare crossed the claim over with $18 and $3.20 coinsurance and the supplement never
    paid. After the 45 days detection lists the 99213 only; the audit lists the G2211's open balance by that item too."""
    lines_ = [(S, "99213", 150, 72, [("CO", "45", 60), ("PR", "2", 18)], {"allowed_cents": 9000}),
              (S, "G2211", 30, 12.8, [("CO", "45", 14), ("PR", "2", 3.2)], {"allowed_cents": 1600})]
    medicare_crossed(w, 10, lines_=lines_)
    w.load(ema_medicare(10) + ema_medicare(10, cpt="G2211", amount=30, paid=12.8, co45=14) + [late(D(2026, 5, 23))],
           [ar(10, second=SUP, current=21.2, primary=P["medicare"])])
    w.run("2026-05-25")
    snb = [(f["procedure_code"], f["work_state"]) for f in w.items("signal = 'SECONDARY_NOT_BILLED'")]
    assert snb == [("99213", "work_now")], snb
    got, _ = w.audit("2026-05-25")
    assert got["gap"] == [] and [x[:4] for x in got["listed"]] == [
        ("2026-03-02|99213", "open_balance_in_window", "crossover_no_answer", 1800),
        ("2026-03-02|G2211", "open_balance_in_window", "crossover_no_answer", 320)], got


def test_SB8_the_g2211_after_the_second_payer_paid_the_em_only_is_a_gap_end_to_end(w):
    """The fix's risk end to end: Cigna paid the 99213's $30 by paper check (EMA posted it on the 99213) and not the G2211's
    $3. The E/M's item leaves the list (closed or no longer raised), and nothing holds the G2211: a $3 gap with no item, as
    before."""
    lines_ = [(S, "99213", 150, 90, [("CO", "45", 30), ("PR", "2", 30)], {"allowed_cents": 12000}),
              (S, "G2211", 30, 12, [("CO", "45", 15), ("PR", "2", 3)], {"allowed_cents": 1500})]
    first_payer(w, 8, lines_=lines_)
    kk = dict(patient=2, secondary=CIGNA, primary=P["bcbs"])
    rows = ema_claim(8) + ema_claim(8, cpt="G2211", amount=30, paid=12, co45=15) + [late(D(2026, 5, 8))]
    w.load(rows, [ar(8, current=33)])
    w.run(TODAY)
    assert [(f["procedure_code"], f["work_state"]) for f in w.items("signal = 'SECONDARY_NOT_BILLED'")] == [("99213", "work_now")]
    w.load(rows + [WR.pay(F.link_no(8), "PAPER-8S", 30, cpt="99213", svc=D(2026, 3, 2), posted=D(2026, 5, 12), payer=CIGNA, **kk),
                   late(D(2026, 5, 13))], [ar(8, current=3, aging=D(2026, 5, 12))])
    w.run("2026-05-14")
    snb = [(f["procedure_code"], f["work_state"], f["status"]) for f in w.items("signal = 'SECONDARY_NOT_BILLED'")]
    assert all(x[1] not in sc.LISTED for x in snb), snb
    got, _ = w.audit("2026-05-14")
    assert got["listed"] == [] and got["held"] == [], got
    assert [x[:4] for x in got["gap"]] == [("2026-03-02|G2211", "secondary_not_billed", "second_payer", 300)], got


# ----------------------------------------------------------------------------- other finding 5: EMA wrote the share off
WO = "share_written_off"


@pytest.mark.parametrize("balance,pat,adjs,paid,want", [
    (0, 0, None, 90, [3000]),                   # EMA wrote the whole $30 off: balance $0, no 209
    (50, 0, None, 90, [3000]),                  # 50 cents left, as detection reads it ($1 or less): written off (before: 50)
    (-1000, 0, None, 90, [3000]),               # the line holds a credit: nothing open, the share was never billed
    (0, 1000, None, 90, [2000]),                # the patient paid $10 of it: the rest
    (0, 3000, None, 90, []),                    # the patient paid the share: nothing for a second payer
    (0, 2950, None, 90, []),                    # 50 cents left: no second payer's money
    (0, 0, [("CO", "45", 30), ("PR", "2", 30), ("CO", "209", 10)], 80, [4000]),   # and $10 the payer put on 209
    (0, 0, [("CO", "45", 30), ("PR", "2", 1)], 119, []),                          # a share of $1: none
])
def test_other5_a_share_ema_wrote_off_is_counted_as_detection_lists_it(kind, balance, pat, adjs, paid, want):
    """Other finding 5: EMA wrote the patient's $30 share off (a small-balance write-off, no 209): balance $0. Detection
    lists the share ('EMA wrote the share off': the first payer's share less what the patient paid, EMA's balance at $1 or
    less read as written off); the audit skipped every line at $0 with no 209, so an item that later closed or vanished
    left no trace. The audit counts it now, worth the share as detection's item is (and the 209 money beside it), with
    the reason share_written_off; a gap here (no item)."""
    c = kind.conn
    first(c, 8, adjs=adjs, paid=paid)
    ema(c, 8, balance=balance, pat=pat)
    kind.reopen()
    got = lines(kind.conn)
    assert [(x[2], x[3]) for x in got["gap"]] == [(WO, x) for x in want] and got["listed"] == got["held"] == [], got
    assert all(x[1] == "secondary_not_billed" for x in got["gap"]), got


def test_other5_a_share_ema_wrote_off_after_a_crossover_is_an_open_balance(kind):
    """The same after Medicare crossed the claim over (status 19): after the crossover's 45 days the $18 EMA wrote off is an
    open balance to chase, as detection lists it."""
    c = kind.conn
    remit(c, "2026-04-01", "ZZ00T0008C001", [("99213", 150, 72, [("CO", "45", 60), ("PR", "2", 18)], SVC)],
          payer="MEDICARE TEST REGION", payer_id="MR001", status="19", cfi="MB")
    ema(c, 8, second=SUP, group="Medicare (other)", kind_="medicare", primary="MEDICARE TEST REGION", ins_paid=7200, balance=0)
    kind.reopen()
    assert lines(kind.conn, "2026-05-15")["gap"] == []           # 44 days: the carrier's usual time has not passed
    got = lines(kind.conn, "2026-05-25")
    assert [(x[1], x[2], x[3]) for x in got["gap"]] == [("open_balance_in_window", WO, 1800)], got


@pytest.mark.parametrize("case", ["second_payer_paid", "another_payers_answer", "medicaid", "self_pay", "too_soon"])
def test_other5_a_line_at_zero_that_no_rule_would_bill_stays_uncounted(kind, case):
    """The guards: a line EMA closed at $0 is no written-off share when the second payer paid it (EMA's posting), another
    payer answered the service on its 835, the second payer on file is Medicaid or the patient, or the first payer paid
    less than 30 days ago."""
    c = kind.conn
    first(c, 8, paid_on="2026-04-20" if case == "too_soon" else "2026-04-01")
    second = {"medicaid": "TEST STATE MEDICAID", "self_pay": "SELF PAY"}.get(case, CIGNA)
    ema(c, 8, balance=0, second=second)
    if case == "second_payer_paid":
        posting(c, 8, 3000, code="99213")
    elif case == "another_payers_answer":
        remit(c, "2026-04-20", "ZZ00T0008C001", [("99213", 30, 30, [], SVC)], payer="CIGNA TEST", payer_id="CG001", status="2")
    kind.reopen()
    assert lines(kind.conn) == EMPTY


def test_other5_ema_wrote_the_share_off_and_both_sides_count_it(w):
    """The reader's scenario end to end: EMA wrote the $30 share off (SMALL BAL WO), balance $0. Detection lists it ('EMA
    wrote the share off', $30); the audit lists it by that item (before: in neither its listed nor its gaps)."""
    first_payer(w, 8)
    kk = dict(patient=2, secondary=CIGNA, primary=P["bcbs"])
    w.load(ema_claim(8) + [WR.adj(F.link_no(8), "SMALL BAL WO", 30, posted=D(2026, 4, 3), **kk), late(D(2026, 5, 8))],
           [ar(8, current=0)])
    w.run(TODAY)
    assert w.conn.execute("SELECT balance FROM ema_lines WHERE link = ?", (F.link_no(8),)).fetchone()[0] == 0
    f = w.items("signal = 'SECONDARY_NOT_BILLED'")
    assert [(x["work_state"], x["shortfall_cents"]) for x in f] == [("work_now", 3000)] and "wrote the share off" in f[0]["title"], f
    got, _ = w.audit(TODAY)
    assert got["gap"] == [] and [x[:4] for x in got["listed"]] == [("2026-03-02|99213", "secondary_not_billed", WO, 3000)], got
    assert got["listed"][0][4][2] == "SECONDARY_NOT_BILLED", got


def test_other5_fifty_cents_left_is_the_whole_share_on_both_sides(w):
    """EMA wrote $29.50 off and left 50 cents: detection reads a balance of $1 or less as written off and lists the whole
    $30; the audit counted 50 cents. Both count $30 now."""
    first_payer(w, 8)
    kk = dict(patient=2, secondary=CIGNA, primary=P["bcbs"])
    w.load(ema_claim(8) + [WR.adj(F.link_no(8), "SMALL BAL WO", 29.5, posted=D(2026, 4, 3), **kk), late(D(2026, 5, 8))],
           [ar(8, current=0.5)])
    w.run(TODAY)
    assert [(x["work_state"], x["shortfall_cents"]) for x in w.items("signal = 'SECONDARY_NOT_BILLED'")] == [("work_now", 3000)]
    got, _ = w.audit(TODAY)
    assert got["gap"] == [] and [x[:4] for x in got["listed"]] == [("2026-03-02|99213", "secondary_not_billed", WO, 3000)], got


def test_other5_the_written_off_share_stays_counted_once_its_item_is_gone(w):
    """The trace the finding asked for: once detection's item for the written-off share is gone (a person's mark that it was
    billed, then the record removed; here the item deleted by hand on a copy), the audit still counts the share, a gap."""
    first_payer(w, 8)
    kk = dict(patient=2, secondary=CIGNA, primary=P["bcbs"])
    w.load(ema_claim(8) + [WR.adj(F.link_no(8), "SMALL BAL WO", 30, posted=D(2026, 4, 3), **kk), late(D(2026, 5, 8))],
           [ar(8, current=0)])
    w.run(TODAY)
    w.conn.execute("DELETE FROM findings WHERE signal = 'SECONDARY_NOT_BILLED'")
    w.conn.commit()
    got, _ = w.audit(TODAY)
    assert got["gap"] == [("2026-03-02|99213", "secondary_not_billed", WO, 3000, "no_item")] and got["listed"] == [], got


def test_N5_a_line_no_second_payer_can_owe_reads_no_remittance(kind, monkeypatch):
    """The review's N5: since the share EMA wrote off is counted, every line EMA closed at $0 with a second payer on file had
    its remittances read one by one, and most of those the second payer had paid. Four lines the first payer left $30 on,
    each closed at $0: paid by Cigna in EMA (bill 8), Kentucky Medicaid on file (bill 9), the patient on file (bill 10), and
    written off with Cigna never billed (bill 11). Only bill 11's remittances are read, and it is the one line counted."""
    c = kind.conn
    for n, second in ((8, CIGNA), (9, "KENTUCKY MEDICAID"), (10, "SELF PAY"), (11, CIGNA)):
        first(c, n)
        ema(c, n, second=second, balance=0)
    payment(c, 508, "2026-04-20", 3000, svc=SVC, cpt="99213", role="secondary", payer=CIGNA)
    kind.reopen()
    read: list = []
    one_by_one = sc._Facts.second_answers
    monkeypatch.setattr(sc._Facts, "second_answers", lambda self, key: read.append(key[0]) or one_by_one(self, key))
    assert lines(kind.conn) == one(f"ZZ00T0011|{SVC}|99213", "gap", 3000, "2026-05-31", reason=WO)
    assert read == ["ZZ00T0011"], read


@pytest.mark.parametrize("role,cents,allowed,answered", [
    ("secondary", 3000, None, True),        # Cigna paid the share
    ("other", 3000, None, True),            # a payer EMA names neither first nor second on the line
    (None, 3000, None, True),               # a posting with no role on file
    ("secondary", -3000, None, True),       # Cigna's money taken back
    ("secondary", 0, 12000, True),          # Cigna's $0 answer: the row carries the amount it allowed
    ("secondary", 0, None, False),          # a $0 row on a check that lists the claim and says nothing of it: no answer
    ("primary", 500, None, False),          # the first payer's own second payment
])
@pytest.mark.parametrize("balance", [3000, 0])
def test_N5_what_answers_a_line_in_ema_is_read_as_before(kind, role, cents, allowed, answered, balance):
    """The guard: EMA's payment rows are read once for the whole store, by the same rule as before. Another payer's row that
    pays, takes back or answers $0 with its proof answers the line, open or closed at $0; a bare $0 row, or the first
    payer's own, does not, and the share stays counted."""
    c = kind.conn
    first(c, 8)
    ema(c, 8, balance=balance)
    payment(c, 508, "2026-04-20", cents, svc=SVC, cpt="99213", check="880000002", role=role, payer=CIGNA if role != "primary" else
            "TESTCARE HEALTH")
    c.execute("UPDATE ema_line_payments SET allowed = ? WHERE check_no = '880000002'", (allowed,))
    c.commit()
    kind.reopen()
    want = EMPTY if answered else one(K8, "gap", 3000, "2026-05-31", reason="second_payer" if balance else WO)
    assert lines(kind.conn) == want


@pytest.mark.parametrize("case", ["one_posting_of_both", "its_own_share_twice"])
def test_N5_a_share_written_off_before_a_lump_on_another_line_stays_listed_on_both_sides(w, case):
    """N5's rare case, left as it is on purpose. A person wrote the 99213's $30 off, then Cigna's money came on the 11102: $60
    in one posting (both lines' shares), or its own $30 on two checks (a duplicate). EMA's lines show the same in both: the
    99213 closed at $0, the 11102 $30 in credit. Only a claim with nothing open settles a share by its other line, and here
    the write-off is still to reverse, so the share stays in Work now beside the credit's own item, and the audit counts it
    once, as listed. Settling it on these figures would hide the duplicate's $30, which nobody ever billed."""
    first_payer(w, 16, lines_=TWO_E2E)
    kk = dict(patient=2, secondary=CIGNA, primary=P["bcbs"])
    cigna = lambda usd, check, posted: WR.pay(F.link_no(16), check, usd, payer=CIGNA, cpt="11102", posted=posted, **kk)    # noqa: E731
    more = ([cigna(60, "PAPER-C16", D(2026, 4, 20))] if case == "one_posting_of_both" else
            [cigna(30, "PAPER-C16", D(2026, 4, 20)), cigna(30, "PAPER-D16", D(2026, 4, 28))])
    off = WR.adj(F.link_no(16), "SMALL BAL WO", 30, posted=D(2026, 4, 10), **kk)
    w.load(ema_claim(16) + ema_claim(16, cpt="11102") + [off] + more + [late(D(2026, 5, 15))], [ar(16, current=0)])
    today = "2026-05-15"
    w.run(today)
    assert [tuple(r) for r in w.conn.execute("SELECT cpt, balance, ins_paid FROM ema_lines WHERE link = ? ORDER BY cpt",
                                             (F.link_no(16),))] == [("11102", -3000, 15000), ("99213", 0, 9000)]
    assert sorted((f["signal"], f["procedure_code"], f["work_state"], f["shortfall_cents"]) for f in w.items("1 = 1")) == [
        ("CREDIT_BALANCE", "11102", "work_now", 3000), ("SECONDARY_NOT_BILLED", "99213", "work_now", 3000)]
    got, _ = w.audit(today)
    assert {lst: [x[:4] for x in v] for lst, v in got.items()} == {
        **EMPTY, "listed": [("2026-03-02|99213", "secondary_not_billed", WO, 3000)]}, got


# ----------------------------------------------------------------------------- SB2 and OB2: the next payer's $0 answer
ZERO = ("second_zero_n", "second_zero_cents")
ZERO_HELD = ("second_zero_held_n", "second_zero_held_cents")


def zero_figures(summ: dict) -> dict:
    """The rows' count of next payers' $0 answers: {row: (lines, cents)} where any."""
    return {k: (r.get(ZERO[0]), r.get(ZERO[1])) for k, r in summ["rows"].items() if r.get(ZERO[0])}


def zero_held(summ: dict) -> dict:
    """The part of those an item of the next payer works or a person decided: {row: (lines, cents)} where any."""
    return {k: (r.get(ZERO_HELD[0]), r.get(ZERO_HELD[1])) for k, r in summ["rows"].items() if r.get(ZERO_HELD[0])}


def denied(c, summ: dict) -> tuple[list, dict]:
    """A next payer's denial of the share as the denials row counts it: its lines [(list, cents, the item)], and what the
    row counts apart of it: no payer's to pay (to_patient), a claim the practice withdrew (withdrawn), Medicaid's with no
    rate on file (medicaid_second, with its charge): {name: (lines, cents)}."""
    d = summ["rows"]["denials"]
    apart = {"to_patient": "to_patient_cents", "withdrawn": "withdrawn_cents", "medicaid_second": "medicaid_second_charge_cents"}
    return ([(lst, int(x["cents"]), x["finding_id"]) for lst in ("gap", "listed", "held", "unseen", "past_window")
             for x in sc.audit_lists(c, lst, limit=10_000) if x["category"] == "second_payer_denied"],
            {k: (d[f"{k}_n"], d[cents]) for k, cents in apart.items() if d.get(f"{k}_n")})


def row_words(c, key: str, today: str) -> str:
    return " ".join(next(x for x in sc.money_table(c, today)["latest"]["rows"] if x["key"] == key)["notes"])


@pytest.mark.parametrize("says", SAYS)
@pytest.mark.parametrize("status,adjs,row,filed", [
    ("4", [("CO", "27", 30)], "second_payer", ([], {"to_patient": (1, 3000)})),    # denied: coverage ended, the patient's
    ("1", [("PR", "1", 30)], "second_payer", None),      # paid nothing as if primary, the share on its own deductible
    ("23", [("OA", "23", 30)], "second_payer", None),
    ("22", [("CO", "27", 30)], "second_payer", None),
    # any status 19 on the service reads as a crossover: its row; denied, another payer covers it first
    ("19", [("CO", "22", 30)], "open_balance", ([("gap", 3000, None)], {})),
])
def test_SB2_the_second_payers_zero_answer_at_any_status_answers_the_line_and_is_counted_apart(kind, status, adjs, row, filed, says):
    """SB2: Cigna's own 835 answered the share with $0 after the first payer paid, with a status the audit did not read as
    an answer (4, 1, 23, 22 or 19). Detection reads another payer group's answer after the first payer's payment, at any
    status, as an answer (snb_second_answered_835) and makes no item; the audit counted a $30 gap with no item. Now it
    reads it so too, and the $30 is counted once. A denial of the share, while EMA holds it open, is the denials row's
    (`filed`): Cigna's CO-27 is no payer's to pay (its coverage ended, and no other plan answered), counted apart there; its
    CO-22 is a $30 line, a gap with no item. Any other $0 answer, and a denial on a claim EMA calls paid with nothing open, is
    counted apart in the row of the line it answers, a named figure with its dollars, never dropped silently."""
    c = kind.conn
    first(c, 8)
    ema(c, 8, says=says)
    remit(c, "2026-04-15", "ZZ00T0008C001", [("99213", 150, 0, adjs, SVC)], payer="CIGNA TEST", payer_id="CG001", status=status)
    kind.reopen()
    got = lines(kind.conn, "2026-05-20")
    assert got == EMPTY, got
    summ = sc.self_audit(kind.conn, today="2026-05-20", force=True)
    got = denied(kind.conn, summ)
    if filed and says != "closed":
        assert got == filed and zero_figures(summ) == {}, (got, zero_figures(summ))
        return
    assert got == ([], {}), got
    assert zero_figures(summ) == {row: (1, 3000)} and zero_held(summ) == {}, (zero_figures(summ), zero_held(summ))
    words = row_words(kind.conn, row, "2026-05-20")
    assert "$30 on 1 line the next payer answered with $0" in words, words
    assert "None of it has an item or a person's decision" in words, words


def denied_by(status: str, held: bool) -> tuple[list, dict]:
    """The denials row's reading (`denied`) of a next payer's $30 denial CO-27 with item F_ITEM of status `status` on the
    service: its line, listed by the open item or held by a person's decision on it, when that item works the payer that
    answered (`held`); else counted apart, no payer's to pay."""
    return ([("held" if status == "dismissed" else "listed", 3000, F_ITEM)], {}) if held else ([], {"to_patient": (1, 3000)})


@pytest.mark.parametrize("status,work_state,held", [
    ("open", "work_now", True),         # the second payer's own denial item works the answer
    ("dismissed", "done", True),        # a person let Cigna's denial go: the money has its owner
    ("open", "done", False),            # closed by RemitWatch: no one works the answer
])
@pytest.mark.parametrize("says", SAYS)
def test_SB2_the_part_of_the_zero_answers_an_item_works_is_named(kind, status, work_state, held, says):
    """The $0 answers counted apart say how much of them an item of the next payer works (its denial, DENIED_OTHER) or a
    person decided, so the row's words name the part nobody works instead of 'only some'. The line itself stays out of
    the lists either way: the share was answered. While EMA holds the $30 open the same denial is the denials row's: a $30 line
    its item lists, or a person's decision on it holds, and with neither, counted apart there as no payer's to pay."""
    c = kind.conn
    first(c, 8)
    ema(c, 8, says=says)
    remit(c, "2026-04-15", "ZZ00T0008C001", [("99213", 150, 0, [("CO", "27", 30)], SVC)], payer="CIGNA TEST", payer_id="CG001",
          status="4")
    item_on(c, 8, F_ITEM, "DENIED_OTHER", "Cigna", status=status, work_state=work_state)
    kind.reopen()
    assert lines(kind.conn, "2026-05-20") == EMPTY
    summ = sc.self_audit(kind.conn, today="2026-05-20", force=True)
    if says != "closed":
        assert denied(kind.conn, summ) == denied_by(status, held), denied(kind.conn, summ)
        assert zero_figures(summ) == {}, zero_figures(summ)
        return
    assert denied(kind.conn, summ) == ([], {}), denied(kind.conn, summ)
    assert zero_figures(summ) == {"second_payer": (1, 3000)}, zero_figures(summ)
    assert zero_held(summ) == ({"second_payer": (1, 3000)} if held else {}), zero_held(summ)
    words = row_words(kind.conn, "second_payer", "2026-05-20")
    want = "Each has an item or a person's decision" if held else "None of it has an item or a person's decision"
    assert want in words, words


@pytest.mark.parametrize("says", SAYS)
@pytest.mark.parametrize("status,adjs", [("4", [("CO", "27", 18)]), ("1", [("PR", "1", 18)])])
def test_OB2_the_supplements_zero_answer_after_a_crossover_answers_it_and_is_counted_apart(kind, status, adjs, says):
    """OB2: Medicare crossed the claim over; the supplement's own 835 answered $0 (status 4 or 1). After the 45 days the
    audit counted an $18 open balance with no item, while detection reads the supplement's answer as an answer. Now
    neither counts a line, and the audit names the $18 in the open balance row. The supplement's denial (CO-27), while EMA
    holds the $18 open, is named in the denials row instead: no payer's to pay, once."""
    c = kind.conn
    remit(c, "2026-04-01", "ZZ00T0008C001", [("99213", 150, 72, [("CO", "45", 60), ("PR", "2", 18)], SVC)],
          payer="MEDICARE TEST REGION", payer_id="MR001", status="19", cfi="MB")
    ema_med(c, 8, says=says)
    remit(c, "2026-04-20", "ZZ00T0008C001", [("99213", 150, 0, adjs, SVC)], payer=SUP, payer_id="SP001", status=status)
    kind.reopen()
    assert lines(kind.conn, "2026-05-25") == EMPTY
    summ = sc.self_audit(kind.conn, today="2026-05-25", force=True)
    of_the_denials = status == "4" and says != "closed"
    assert denied(kind.conn, summ) == ([], {"to_patient": (1, 1800)} if of_the_denials else {}), denied(kind.conn, summ)
    assert zero_figures(summ) == ({} if of_the_denials else {"open_balance": (1, 1800)}), zero_figures(summ)


@pytest.mark.parametrize("says", SAYS)
@pytest.mark.parametrize("case,want_line,want_zero", [
    ("the_first_payers_own_zero", True, False),         # the first payer's own later $0 (a reprocessing): no next payer's word
    ("before_the_first_payment", True, False),          # another payer's $0 before the payment that left the share
    ("same_day", False, True),                          # on the day of the first payment: after it, as detection reads it
    ("another_payer_paid", False, False),               # a payment, not a $0 answer: settled, nothing to count apart
    ("too_soon", False, False),                         # the first payer paid less than 30 days ago: no line, no figure
])
def test_SB2_what_is_a_next_payers_zero_answer(kind, case, want_line, want_zero, says):
    """The guards: the first payer's own later $0 answer (its group under any of its names) answers nothing, and another
    payer's $0 before the first payer's payment that left the share is no answer to it (detection reads one after it):
    the share stays counted. A payment by another payer settles the line (as before) and is no $0 answer; and a line too
    recent to count is not counted apart either. While EMA holds the share open, a next payer's denial of it is the denials
    row's from the day it came, with no 30 days to wait: it answered. The same day's and the one that came soon are named
    there, once, and the two that answer nothing are named nowhere."""
    c = kind.conn
    first(c, 8, paid_on="2026-04-20" if case == "too_soon" else "2026-04-01")
    ema(c, 8, says=says)
    if case == "the_first_payers_own_zero":
        remit(c, "2026-04-15", "ZZ00T0008C001", [("99213", 150, 0, [("CO", "27", 30)], SVC)], status="4")
    elif case == "before_the_first_payment":
        remit(c, "2026-03-20", "ZZ00T0008C001", [("99213", 150, 0, [("CO", "27", 30)], SVC)], payer="CIGNA TEST", payer_id="CG001",
              status="4")
    elif case == "same_day":
        remit(c, "2026-04-01", "ZZ00T0008C001", [("99213", 150, 0, [("CO", "27", 30)], SVC)], payer="CIGNA TEST", payer_id="CG001",
              status="4")
    elif case == "another_payer_paid":
        remit(c, "2026-04-15", "ZZ00T0008C001", [("99213", 150, 30, [("CO", "45", 120)], SVC)], payer="CIGNA TEST",
              payer_id="CG001", status="1")
    else:
        remit(c, "2026-04-25", "ZZ00T0008C001", [("99213", 150, 0, [("CO", "27", 30)], SVC)], payer="CIGNA TEST", payer_id="CG001",
              status="4")
    kind.reopen()
    got = lines(kind.conn)
    why = WO if says == "closed" else "second_payer"        # nothing open on the line: EMA wrote the share off
    assert [x[:4] for x in got["gap"]] == ([(K8, "secondary_not_billed", why, 3000)] if want_line else []), got
    summ = sc.self_audit(kind.conn, today=TODAY, force=True)
    of_the_denials = says != "closed" and case in ("same_day", "too_soon")
    assert denied(kind.conn, summ) == ([], {"to_patient": (1, 3000)} if of_the_denials else {}), denied(kind.conn, summ)
    assert zero_figures(summ) == ({"second_payer": (1, 3000)} if want_zero and says == "closed" else {}), zero_figures(summ)


@pytest.mark.parametrize("says", OPEN)
@pytest.mark.parametrize("status,adjs", [("4", [("CO", "27", 30)]), ("1", [("PR", "1", 30)]), ("23", [("OA", "23", 30)]),
                                         ("22", [("CO", "27", 30)])])
def test_SB2_the_second_payers_zero_answer_end_to_end(w, status, adjs, says):
    """The reader's SB2 end to end: Cigna's own 835 answered the share with $0; EMA posted nothing of it. Detection: answered
    (snb_second_answered_835), and nothing to work: its refusal of the whole claim (status 4, CO-27: the coverage had ended) is an item of its
    own since 23 Dec 2026, done, as the same answer given as second payer is. The audit: no line in any list (before: a $30 gap with no
    item), and the $30 named in the second payer row, so the money is not lost from every figure (other finding 8); Cigna's denial is named
    in the denials row instead, as no payer's to pay, whatever EMA calls the claim."""
    first_payer(w, 8)
    WR.remit(w.s, trace=F.check_no(208), paid_on="2026-04-15", payer="CIGNA TEST", status=status,
             claims=[{"pcn": F.claim_id(8), "last": "SAMPLE", "first": "DELTA", "lines": [(S, "99213", 150, 0, adjs)]}])
    w.load(ema_claim(8, status=EMA_STATUS[says]) + [late(D(2026, 5, 8))], [ar(8, status=EMA_STATUS[says])])
    det = w.run(TODAY)
    assert w.snb() == [] and det.ema_counts["snb_second_answered_835"] == 1
    of_the_denials = status == "4"
    assert other_items(w) == ([("DENIED_NONCOVERED", "done", "archive_other_payer_paid", "Cigna")] if of_the_denials else []), other_items(w)
    got, summ = w.audit(TODAY)
    assert got == EMPTY, got
    assert denied(w.conn, summ) == ([], {"to_patient": (1, 3000)} if of_the_denials else {}), denied(w.conn, summ)
    assert zero_figures(summ) == ({} if of_the_denials else {"second_payer": (1, 3000)}), zero_figures(summ)
    every = [(lst, x["category"]) for lst in ("gap", "listed", "held", "unseen", "past_window")
             for x in sc.audit_lists(w.conn, lst, limit=10_000) if x["key"].endswith("|99213")]
    assert every == [], every


@pytest.mark.parametrize("says", OPEN)
@pytest.mark.parametrize("status,adjs", [("4", [("CO", "27", 18)]), ("1", [("PR", "1", 18)])])
def test_OB2_the_supplements_zero_answer_end_to_end(w, status, adjs, says):
    """The reader's OB2 end to end: Medicare crossed over and the supplement answered $0. Neither side counts an open
    balance; the audit names the $18 in the open balance row, and the supplement's denial in the denials row, as no payer's
    to pay, whatever EMA calls the claim."""
    medicare_crossed(w, 10)
    WR.remit(w.s, trace=F.check_no(210), paid_on="2026-04-20", payer=SUP, status=status,
             claims=[{"pcn": F.claim_id(10), "last": "SAMPLE", "first": "DELTA", "lines": [(S, "99213", 150, 0, adjs)]}])
    w.load(ema_medicare(10, status=EMA_STATUS[says]) + [late(D(2026, 5, 23))],
           [ar(10, second=SUP, current=18, primary=P["medicare"], status=EMA_STATUS[says])])
    det = w.run("2026-05-25")
    assert w.snb() == [] and det.ema_counts["snb_second_answered_835"] == 1
    got, summ = w.audit("2026-05-25")
    assert got == EMPTY, got
    of_the_denials = status == "4"
    assert denied(w.conn, summ) == ([], {"to_patient": (1, 1800)} if of_the_denials else {}), denied(w.conn, summ)
    assert zero_figures(summ) == ({} if of_the_denials else {"open_balance": (1, 1800)}), zero_figures(summ)


def zero_past(summ: dict) -> dict:
    """The part of those nobody works and whose own window has closed: {row: (lines, cents)} where any."""
    return {k: (r.get("second_zero_past_n"), r.get("second_zero_past_cents")) for k, r in summ["rows"].items()
            if r.get("second_zero_past_n")}


def zero_answer(c, *, day: str = "2026-04-15", payer: str = "CIGNA TEST", payer_id: str = "CG001", cfi: str = "CI",
                plan: str | None = None, reason: str = "27") -> None:
    """A next payer's 835 answers bill 8's $30 with $0 on `day` (denied, by default CO-27), on a claim of contract class
    `plan`."""
    lk = remit(c, day, "ZZ00T0008C001", [("99213", 150, 0, [("CO", reason, 30)], SVC)], payer=payer, payer_id=payer_id, status="4",
               cfi=cfi)[0]
    c.execute("UPDATE claims SET contract_class = ? WHERE claim_key = (SELECT claim_key FROM lines WHERE line_key = ?)", (plan, lk))
    c.commit()


# while EMA holds the $30 open, the cases the denials row counts, by whether every window has closed: Cigna's CO-27 is no payer's to
# pay while Cigna's window is open; two payers' is a $30 line; and Medicaid's, with no rate on file, is counted with its charge
IN_THE_DENIALS_ROW = {("cigna", False): ([], {"to_patient": (1, 3000)}), ("two_payers", False): ([("gap", 3000, None)], {}),
                      ("two_payers", True): ([("past_window", 3000, None)], {}), ("plan", True): ([("past_window", 0, None)], {}),
                      ("plan", False): ([], {"medicaid_second": (1, 15000)})}


@pytest.mark.parametrize("says", SAYS)
@pytest.mark.parametrize("case,today,past", [
    # Cigna's usual 180 days from its answer of April 15 end on October 12. Nobody has confirmed them, so the answer stays open until
    # a year from it (usual_limit). Its limit for a claim it gets second ended on May 31: its answer shows it got the claim, so that
    # day closes nothing
    ("cigna", "2026-06-15", False), ("cigna", "2026-10-13", False), ("cigna", "2027-04-15", False), ("cigna", "2027-04-16", True),
    # a second $0 answer on June 1: a year from it
    ("again", "2027-04-16", False), ("again", "2027-06-02", True),
    # two payers answered on that day (UnitedHealthcare's window is a year by its own rule)
    ("two_payers", "2026-10-13", False), ("two_payers", "2027-04-16", True),
    # a Medicaid plan's window is its state's: the claim's plan names Kentucky (125 days: August 18, never June 14)
    ("plan", "2026-06-15", False), ("plan", "2026-08-18", False), ("plan", "2026-08-19", True),
])
def test_N3_a_zero_answer_is_past_its_window_by_its_own_payers_days_to_appeal(kind, case, today, past, says):
    """The review's N3: the row's note counted every $0 answer of a next payer alike and asked a biller to check each, those
    too late to appeal too. It now names apart the ones nobody works whose window has closed, by the window of the payer
    that answered, from the day it answered, as a denial is dated. They stay in the note with their dollars: in no list, never
    on the table, and never in the lines past their window (the second payer's filing limit is not the answer's window).
    While EMA holds the $30 open the denials row counts the ones it reads (IN_THE_DENIALS_ROW), and the note the rest, so no $30
    is ever in both or in neither: a denial that is the patient's to pay leaves that row when its window closes, and the
    note then has it as too late to appeal. One Cigna repeated on June 1 is dated there from its first denial (DN3) and here
    from its last: until June 1 of the next year the note still asks to check it."""
    c = kind.conn
    first(c, 8)
    ema(c, 8, says=says)
    if case == "plan":
        zero_answer(c, payer="ANTHEM TEST", payer_id="AN001", cfi="MC", plan="KENTUCKY MEDICAID PLAN")
    else:
        zero_answer(c)
    if case == "again":
        zero_answer(c, day="2026-06-01")
    if case == "two_payers":
        zero_answer(c, payer="UNITEDHEALTHCARE TEST", payer_id="UH001")
    kind.reopen()
    assert lines(kind.conn, today) == EMPTY
    summ = sc.self_audit(kind.conn, today=today, force=True)
    there = IN_THE_DENIALS_ROW.get((case, past)) if says != "closed" else None
    assert denied(kind.conn, summ) == (there or ([], {})), denied(kind.conn, summ)
    if there:
        assert zero_figures(summ) == {}, zero_figures(summ)
        return
    assert zero_figures(summ) == {"second_payer": (1, 3000)} and zero_held(summ) == {}, (zero_figures(summ), zero_held(summ))
    assert zero_past(summ) == ({"second_payer": (1, 3000)} if past else {}), zero_past(summ)
    words = row_words(kind.conn, "second_payer", today)
    assert "$30 on 1 line the next payer answered with $0" in words, words
    if past:
        assert "All of it is past that payer's appeal window, with no item and no person's decision." in words, words
        assert "Check" not in words, words
    else:
        assert "Check each answer: a wrong denial is still money to appeal." in words, words


OPEN_CASES = [
    # one payer: Cigna's usual 180 days from its denial of April 15, and the year nobody's own limit ends (usual_limit)
    ("cigna", "2026-10-12", ("gap", "2026-10-12", "Cigna")), ("cigna", "2026-10-13", ("gap", "2027-04-15", "Cigna")),
    ("cigna", "2027-04-16", ("past_window", "2027-04-15", "Cigna")),
    # two payers denied it the same day: UnitedHealthcare's confirmed year, and Cigna's by the same count
    ("two_payers", "2026-10-12", ("gap", "2026-10-12", "Cigna")),
    ("two_payers", "2026-10-13", ("gap", "2027-04-15", "Cigna")),
    ("two_payers", "2027-04-16", ("past_window", "2027-04-15", "Cigna")),
    # Cigna denied it after UnitedHealthcare: the newest denial, then, past its usual 180 days (October 28), still that one for its year
    ("cigna_last", "2026-10-28", ("gap", "2026-10-28", "Cigna")),
    ("cigna_last", "2026-10-29", ("gap", "2027-05-01", "Cigna")),
    ("cigna_last", "2027-05-02", ("past_window", "2027-05-01", "Cigna")),
    # and the other way round: UnitedHealthcare's newest denial has the longer window all along
    ("united_last", "2026-10-13", ("gap", "2027-05-01", "UnitedHealthcare")),
    # Aetna's 180 days are its own, confirmed: its denial after UnitedHealthcare's is the line until October 28, then the older one's
    ("aetna_last", "2026-10-28", ("gap", "2026-10-28", "Aetna")),
    ("aetna_last", "2026-10-29", ("gap", "2027-04-15", "UnitedHealthcare")),
    ("aetna_last", "2027-04-16", ("past_window", "2027-04-15", "UnitedHealthcare")),
]


@pytest.mark.parametrize("case,today,want", OPEN_CASES)
def test_N3_on_a_claim_ema_has_open_a_denied_share_is_past_its_window_only_when_every_payers_is(kind, case, today, want):
    """The merge of the review's N3 with the denials' rule (critic-4): on a claim EMA has open a next payer's denial of the
    share (CO-16, information missing) is a $30 line of the denials row, once, whether one payer denied it or two. It is
    dated by the window of the payer that denied it. Where two next payers did, the line is the newest denial still inside
    its payer's window, so the $30 stays on the table while one of them can still be asked, as N3 reads two answers (before:
    the newest denial's window alone, or on one day the first read's, moved the $30 past its window six months early)."""
    c = kind.conn
    first(c, 8)
    ema(c, 8)
    united = dict(payer="UNITEDHEALTHCARE TEST", payer_id="UH001", reason="16")
    zero_answer(c, day="2026-05-01" if case in ("cigna_last", "aetna_last") else "2026-04-15", reason="16",
                **(dict(payer="AETNA TEST", payer_id="60054") if case == "aetna_last" else {}))
    if case != "cigna":
        zero_answer(c, day="2026-05-01" if case == "united_last" else "2026-04-15", **united)
    kind.reopen()
    assert lines(kind.conn, today) == EMPTY
    summ = sc.self_audit(kind.conn, today=today, force=True)
    got = [(lst, x["deadline"], x["payer_group"], int(x["cents"]), x["finding_id"]) for lst in ("gap", "listed", "held", "unseen", "past_window")
           for x in sc.audit_lists(kind.conn, lst, limit=10_000) if x["key"] == K8 and x["category"] == "second_payer_denied"]
    assert got == [want + (3000, None)], got
    assert zero_figures(summ) == {} and denied(kind.conn, summ)[1] == {}, (zero_figures(summ), denied(kind.conn, summ))


@pytest.mark.parametrize("group,status,today,want", [
    # Cigna denied it last (May 1), UnitedHealthcare before it (April 15): either one's item in Work now works the $30
    ("Cigna", "open", "2026-06-15", "listed"), ("UnitedHealthcare", "open", "2026-06-15", "listed"),
    # let go by a person: the newest denial's own decision holds it, an older one's decides nothing about the newer denial
    ("Cigna", "dismissed", "2026-06-15", "held"), ("UnitedHealthcare", "dismissed", "2026-06-15", "gap"),
    # nor past the newest one's usual 180 days, which nobody has confirmed (usual_limit)
    ("Cigna", "dismissed", "2026-10-29", "held"), ("UnitedHealthcare", "dismissed", "2026-10-29", "gap"),
    # once the newest denial's window has closed (Aetna's own 180 days) the line is UnitedHealthcare's, held as that denial is
    ("Aetna", "dismissed", "2026-10-28", "held"), ("Aetna", "dismissed", "2026-10-29", "gap"),
    ("UnitedHealthcare", "dismissed", "after Aetna", "held"),
])
def test_N3_a_share_two_payers_denied_is_one_line_held_by_the_item_that_works_it(kind, group, status, today, want):
    """Two next payers denied the $30: it is one share, so one line. An item in Work now for either payer's denial works it
    (before: only the newest denial's payer was read, so the other's item was no item: a $30 gap for money on the list)."""
    c = kind.conn
    first(c, 8)
    ema(c, 8)
    last = dict(payer="AETNA TEST", payer_id="60054") if group == "Aetna" or today == "after Aetna" else {}
    today = "2026-10-29" if today == "after Aetna" else today
    zero_answer(c, payer="UNITEDHEALTHCARE TEST", payer_id="UH001", reason="16")
    zero_answer(c, day="2026-05-01", reason="16", **last)
    item_on(c, 8, F_ITEM, "DENIED_MISSING_INFO", group, status=status, work_state="done" if status == "dismissed" else "work_now")
    kind.reopen()
    summ = sc.self_audit(kind.conn, today=today, force=True)
    assert denied(kind.conn, summ) == ([(want, 3000, None if want == "gap" else F_ITEM)], {}), denied(kind.conn, summ)
    assert zero_figures(summ) == {}, zero_figures(summ)


@pytest.mark.parametrize("group,paid_codes,want", [
    ("Cigna", ["99213"], "listed"),             # Cigna denied the claim: the item is worth the share left on its paid services
    ("Cigna", ["99214"], "gap"),                # the claim it denied holds another paid service, never the 99213
    ("Cigna", None, "gap"),                     # another claim of the bill, with no paid service on it
    ("Testcare Health", ["99213"], "gap"),      # the first payer's denial of a claim of the bill: its money, never Cigna's
    ("Thirdplan Health", ["99213"], "gap"),     # a third payer's
])
def test_N3_the_denial_of_the_whole_claim_works_the_share_of_the_services_it_names_as_paid(kind, group, paid_codes, want):
    """Cigna denied the whole claim of a bill whose 99213 the first payer paid. Detection makes one item for the claim: it
    lists the 11102 nobody paid, names the 99213 as paid, and is worth the $30 the first payer left on it. The audit read
    the services the item lists alone, so on a claim EMA has open the 99213's $30 was a gap with no item. The item holds the
    share of the services it names as paid, for the payer that denied the claim only."""
    c = kind.conn
    first(c, 8)
    ema(c, 8)
    zero_answer(c, reason="16")
    ev = {"codes": ["11102"], "unpaid": [["11102", SVC]], **({"codes_paid_on_the_bill": paid_codes} if paid_codes else {})}
    item_on(c, 8, F_ITEM, "CLAIM_DENIED_UNPAID", group, code=None, evidence=json.dumps(ev))
    kind.reopen()
    summ = sc.self_audit(kind.conn, today="2026-05-20", force=True)
    assert denied(kind.conn, summ) == ([(want, 3000, F_ITEM if want == "listed" else None)], {}), denied(kind.conn, summ)


@pytest.mark.parametrize("says", SAYS)
@pytest.mark.parametrize("today", ["2026-10-13", "2027-04-15", "2027-04-16"])
def test_N3_a_denial_on_a_claim_voided_since_is_counted_apart_once(kind, says, today):
    """The practice voided the claim it sent Cigna after Cigna denied the $30. While EMA holds it open the denials row counts
    it apart as withdrawn while Cigna's window is open (a year from its denial: nobody has confirmed its own), and the note on
    $0 answers leaves it out (before: the same $30 in both). Where that row does not count it, the note does."""
    c = kind.conn
    first(c, 8)
    ema(c, 8, says=says)
    zero_answer(c, reason="16")
    send_837(c, "K208", "ZZ00T0008C001", "2026-04-20", "8", payer="CIGNA TEST", svc=SVC)
    kind.reopen()
    summ = sc.self_audit(kind.conn, today=today, force=True)
    there = says != "closed" and today <= "2027-04-15"
    assert denied(kind.conn, summ) == ([], {"withdrawn": (1, 3000)} if there else {}), denied(kind.conn, summ)
    assert zero_figures(summ) == ({} if there else {"second_payer": (1, 3000)}), zero_figures(summ)


def test_N3_a_share_two_payers_denied_is_the_others_line_when_one_claim_was_voided(kind):
    """The practice voided the claim it sent Cigna, whose denial is the newest; UnitedHealthcare's denial of the same $30
    still stands: a $30 line for that payer (before: the $30 counted apart as withdrawn, off the table)."""
    c = kind.conn
    first(c, 8)
    ema(c, 8)
    zero_answer(c, payer="UNITEDHEALTHCARE TEST", payer_id="UH001", reason="16")
    zero_answer(c, day="2026-05-01", reason="16")
    send_837(c, "K208", "ZZ00T0008C009", "2026-05-04", "8", payer="CIGNA TEST", svc=SVC)
    kind.reopen()
    summ = sc.self_audit(kind.conn, today="2026-06-15", force=True)
    assert denied(kind.conn, summ) == ([("gap", 3000, None)], {}), denied(kind.conn, summ)
    (x,) = [x for x in sc.audit_lists(kind.conn, "gap", limit=10_000) if x["category"] == "second_payer_denied"]
    assert x["payer_group"] == "UnitedHealthcare", x


# where the audit names the $30 Cigna denied: the denials row's line, that row's 'no payer owes', the second payer row's
# note on $0 answers, or a share never billed
APPEAL, NO_PAYERS = ("gap", "second_payer_denied", 3000), ("denials", "to_patient", 1, 3000)
ANSWERED_0, NEVER_BILLED = ("second_payer", "second_zero", 1, 3000), ("gap", "secondary_not_billed", 3000)


@pytest.mark.parametrize("says", SAYS)
@pytest.mark.parametrize("reason,after,want", [
    ("16", "nothing", {"open": APPEAL, "closed": ANSWERED_0}),
    ("27", "nothing", {"open": NO_PAYERS, "closed": ANSWERED_0}),
    ("16", "first_payer_again", {"open": APPEAL, "closed": NEVER_BILLED}),
    ("27", "first_payer_again", {"open": NEVER_BILLED, "closed": NEVER_BILLED}),
    ("16", "entered_again", {"open": ANSWERED_0, "closed": ANSWERED_0}),
    ("27", "entered_again", {"open": ANSWERED_0, "closed": ANSWERED_0}),
])
def test_N3_a_share_a_next_payer_denied_is_named_in_one_place_whatever_came_after(kind, reason, after, want, says):
    """The first payer left $30 on April 1 and Cigna denied it on April 15: its CO-16 can be appealed, and its CO-27 says the
    patient was not its member. Two rows read that answer: the denials row (while EMA holds the $30 open) and the second payer
    row. Whatever came after, the $30 is named once:
    - the first payer answered again on April 25 and left the $30 again: Cigna gave no answer to that one, so the share is a
      line never billed, as detection lists it (before: the denials row said beside it that no payer owes the same $30).
      Cigna's CO-16, still open to appeal, stays the line;
    - EMA voided the claim and entered it again: the share is the new claim's, whose row names Cigna's $0 answer (before: the
      denials row counted it as withdrawn too, 'nothing to recover there').
    Past May 31, Cigna's usual last day for a claim never billed, that line is still on the table (usual_limit). A year from the
    visit it is past its window, and still named once."""
    c = kind.conn
    first(c, 8)
    if after == "entered_again":
        voided(c, 8, person=7)
        ema(c, 9, says=says, person=7, posted="2026-04-20")
    else:
        ema(c, 8, says=says)
    remit(c, "2026-04-15", "ZZ00T0008C001", [("99213", 150, 0, [("CO", reason, 30)], SVC)], payer="CIGNA TEST", payer_id="CG001",
          status="4")
    if after == "first_payer_again":
        first(c, 8, paid_on="2026-04-25")
    kind.reopen()
    a_year = "2027-04-25" if after == "first_payer_again" else A_YEAR           # (from the first payer's answer that left the share)
    for today in ("2026-05-26", "2026-07-20", "2027-04-10"):
        got = named(kind.conn, sc.self_audit(kind.conn, today=today, force=True))
        its = want["closed" if says == "closed" else "open"]
        past = its == NEVER_BILLED and today > a_year
        assert got == [("past_window", *NEVER_BILLED[1:]) if past else its], (today, got)


@pytest.mark.parametrize("says", SAYS)
def test_N3_a_denial_on_the_voided_claim_is_never_counted_apart_beside_the_new_claims_line(kind, says):
    """The first payer paid the visit in two halves, $45 and $15 of coinsurance each, on April 1 and 25; Cigna denied the first
    half's $15 between them (CO-16). EMA voided the claim and entered it again with the $90. Cigna gave no answer since the
    second half, so the new claim's $30 is a line never billed, and that is the one place it is named (before: $15 of it was
    also 'withdrawn, nothing to recover there', for the claim EMA voided)."""
    c = kind.conn
    half = dict(paid=45, charge=75, adjs=[("CO", "45", 15), ("PR", "2", 15)])
    first(c, 8, **half)
    remit(c, "2026-04-15", "ZZ00T0008C001", [("99213", 75, 0, [("CO", "16", 15)], SVC)], payer="CIGNA TEST", payer_id="CG001",
          status="4")
    first(c, 8, paid_on="2026-04-25", **half)
    voided(c, 8, person=7)
    ema(c, 9, says=says, person=7, posted="2026-04-28")
    kind.reopen()
    for today, lst in (("2026-05-26", "gap"), ("2026-07-20", "gap"), ("2027-05-15", "past_window")):
        got = named(kind.conn, sc.self_audit(kind.conn, today=today, force=True))
        assert got == [(lst, *NEVER_BILLED[1:])], (today, got)


def test_N3_the_note_names_each_part_of_the_zero_answers(kind):
    """Three $0 answers in one row, on claims EMA calls paid and closed: bill 8's, which a person let go though its window has closed (a
    decision, whenever); bill 9's, past its window with nobody on it; and bill 10's, answered in July and still open to
    appeal. The note names each with its dollars and asks to check the last alone."""
    c = kind.conn
    for n, day in ((8, "2026-04-15"), (9, "2026-04-15"), (10, "2026-07-20")):
        first(c, n)
        ema(c, n, says="closed")
        remit(c, day, f"ZZ00T{n:04d}C001", [("99213", 150, 0, [("CO", "27", 30)], SVC)], payer="CIGNA TEST", payer_id="CG001",
              status="4")
    item_on(c, 8, "f" * 24, "DENIED_OTHER", "Cigna", status="dismissed", work_state="done")
    kind.reopen()
    summ = sc.self_audit(kind.conn, today="2027-04-20", force=True)         # a year from their answers ended on April 15
    assert zero_figures(summ) == {"second_payer": (3, 9000)}, zero_figures(summ)
    assert zero_held(summ) == {"second_payer": (1, 3000)} and zero_past(summ) == {"second_payer": (1, 3000)}, zero_past(summ)
    words = row_words(kind.conn, "second_payer", "2027-04-20")
    assert ("$90 on 3 lines the next payer answered with $0 (a denial, or the share put on its own deductible): answered, so not "
            "counted here. $30 of it on 1 line has an item or a person's decision. $30 of it on 1 line is past that payer's appeal "
            "window, with no item and no person's decision. Check the rest: a wrong denial is still money to appeal.") in words, words
    summ = sc.self_audit(kind.conn, today="2027-07-25", force=True)         # bill 10's year ended on July 20
    assert zero_held(summ) == {"second_payer": (1, 3000)} and zero_past(summ) == {"second_payer": (2, 6000)}, zero_past(summ)
    words = row_words(kind.conn, "second_payer", "2027-07-25")
    assert "$60 of it on 2 lines is past that payer's appeal window, with no item and no person's decision." in words, words
    assert "Check" not in words, words


@pytest.mark.parametrize("payer,signal,group,code,status,work_state,held", [
    # Cigna's denial of the whole claim: one item for the claim, which names no code
    ("CIGNA TEST", "CLAIM_DENIED_UNPAID", "Cigna", None, "open", "work_now", True),
    ("CIGNA TEST", "CLAIM_DENIED_UNPAID", "Cigna", None, "dismissed", "done", True),
    ("CIGNA TEST", "CLAIM_DENIED_UNPAID", "Cigna", None, "open", "done", False),                # closed by RemitWatch
    ("CIGNA TEST", "CLAIM_DENIED_UNPAID", "Testcare Health", None, "open", "work_now", False),  # the first payer's own
    # a payer that is not the one on file answered: its own denial item works its answer
    ("OTHERPLAN HEALTH", "DENIED_OTHER", "Otherplan Health", "99213", "open", "work_now", True),
    ("OTHERPLAN HEALTH", "DENIED_OTHER", "Otherplan Health", "99213", "dismissed", "done", True),
    ("OTHERPLAN HEALTH", "CLAIM_DENIED_UNPAID", "Otherplan Health", None, "open", "waiting", True),
    ("OTHERPLAN HEALTH", "DENIED_OTHER", "Testcare Health", "99213", "open", "work_now", False),        # the first payer's own
    ("OTHERPLAN HEALTH", "CLAIM_DENIED_UNPAID", "Thirdplan Health", None, "open", "work_now", False),   # another payer's
])
@pytest.mark.parametrize("says", SAYS)
def test_N3_every_item_of_the_payer_that_answered_works_its_zero_answer(kind, payer, signal, group, code, status, work_state,
                                                                       held, says):
    """The review's N3: the note said nobody works a $0 answer when the item that works it is the denial of the whole claim
    (one item with no code), or the denial item of a payer that is not the second payer on file. Both are read now, by the
    payer that answered; an item of the first payer, or of a third, still works nothing here. The denials row, which has the
    same denial while EMA holds the $30 open, reads its line's items the same way. A plan that is not the one on file says its cover
    had ended: EMA names Cigna, which nobody has asked, so with no item of that plan the $30 is still to bill, never the
    patient's."""
    c = kind.conn
    first(c, 8)
    ema(c, 8, says=says)
    zero_answer(c, payer=payer)
    item_on(c, 8, F_ITEM, signal, group, code=code, status=status, work_state=work_state)
    kind.reopen()
    assert lines(kind.conn, "2026-05-20") == EMPTY
    summ = sc.self_audit(kind.conn, today="2026-05-20", force=True)
    if says != "closed":
        want = denied_by(status, held) if held or payer == "CIGNA TEST" else ([("gap", 3000, None)], {})
        assert denied(kind.conn, summ) == want, denied(kind.conn, summ)
        assert zero_figures(summ) == {}, zero_figures(summ)
        return
    assert denied(kind.conn, summ) == ([], {}), denied(kind.conn, summ)
    assert zero_figures(summ) == {"second_payer": (1, 3000)}, zero_figures(summ)
    assert zero_held(summ) == ({"second_payer": (1, 3000)} if held else {}), zero_held(summ)
    words = row_words(kind.conn, "second_payer", "2026-05-20")
    want = "Each has an item or a person's decision" if held else "None of it has an item or a person's decision"
    assert want in words, words


@pytest.mark.parametrize("says", SAYS)
@pytest.mark.parametrize("status,work_state", [("open", "work_now"), ("dismissed", "done")])
@pytest.mark.parametrize("evidence,dated,held", [
    ({"unpaid": [["99213", SVC], ["11102", SVC]], "codes": ["99213", "11102"]}, SVC, True),
    ({"unpaid": [["99213", None]]}, SVC, True),                     # a line with no date of its own: the item's
    ({"unpaid": [["99213", None]]}, None, True),                    # nor the item: the code on any day
    ({"codes": ["11102", "99213"]}, SVC, True),
    # the 99213 named as paid: the item is worth the share the first payer left on it (archive_rules._claim_after_primary)
    ({"unpaid": [["11102", SVC]], "codes": ["11102"], "codes_paid_on_the_bill": ["99213"]}, SVC, True),
    (None, SVC, True),                                              # an item that lists no service: its whole claim
    ({"unpaid": [], "codes": []}, SVC, True),
    ("unreadable", SVC, True),
    ({"unpaid": [["11102", SVC]], "codes": ["11102"]}, SVC, False),     # the claim's other line alone, nothing of the 99213
    ({"unpaid": [["11102", SVC]], "codes_paid_on_the_bill": ["17000"]}, SVC, False),    # a third service named as paid
    ({"unpaid": [["99213", "2026-03-09"]]}, SVC, False),            # the same code on another day
    ({"unpaid": [["99213", None]]}, "2026-03-09", False),
    ({"codes": ["11102"]}, SVC, False),
])
def test_N3_a_whole_claims_item_works_only_the_services_it_lists(kind, evidence, dated, held, status, work_state, says):
    """The denial of a whole claim is one item for the claim, and its evidence says which services it works: the ones nobody
    paid, and the share of those it names as paid. An item that says nothing of the 99213, or a person's decision on it, is
    nothing about the 99213's $30: on a claim EMA calls paid and closed the note asks to check the answer (before: "each has an
    item"), and while EMA holds it open the denials row has it as no item's. Both rows read the item the same way."""
    c = kind.conn
    first(c, 8)
    ema(c, 8, says=says)
    zero_answer(c, reason="16")
    item_on(c, 8, F_ITEM, "CLAIM_DENIED_UNPAID", "Cigna", code=None, status=status, work_state=work_state)
    c.execute("UPDATE findings SET evidence = ?, service_date = ?", (json.dumps(evidence) if isinstance(evidence, dict) else evidence, dated))
    c.commit()
    kind.reopen()
    summ = sc.self_audit(kind.conn, today="2026-05-20", force=True)
    if says != "closed":
        lst = ("held" if status == "dismissed" else "listed") if held else "gap"
        assert denied(kind.conn, summ) == ([(lst, 3000, F_ITEM if held else None)], {}), denied(kind.conn, summ)
        assert zero_figures(summ) == {}, zero_figures(summ)
        return
    assert zero_figures(summ) == {"second_payer": (1, 3000)}, zero_figures(summ)
    assert zero_held(summ) == ({"second_payer": (1, 3000)} if held else {}), zero_held(summ)
    words = row_words(kind.conn, "second_payer", "2026-05-20")
    assert ("Each has an item or a person's decision." if held else "Check each answer") in words, words


@pytest.mark.parametrize("says", OPEN)
@pytest.mark.parametrize("payer,group", [("CIGNA TEST", "Cigna"), ("OTHERPLAN HEALTH", "Otherplan Health")])
def test_N3_a_persons_decision_on_the_whole_claims_denial_end_to_end(w, payer, group, says):
    """The same with detection's own item: the payer that answered denied the whole claim (a 99213, and an 11102 no other
    remittance answered) with a reason on the claim alone, so detection's item names no code. Once a person lets that denial
    go, the 99213's $30 has a person's decision: the denials row's line, held by it, whether EMA calls the claim pending or
    paid. Detection reads the answer as the audit does, from the second payer on file
    or from another payer that is not (the review's first loose end: SB2 has both read it so): no second payer item."""
    first_payer(w, 8)
    tk = WR.remit(w.s, trace=F.check_no(208), paid_on="2026-04-15", payer=payer, status="4",
                  claims=[{"pcn": F.claim_id(8), "last": "SAMPLE", "first": "DELTA",
                           "lines": [(S, "99213", 150, 0, []), (S, "11102", 200, 0, [])]}])
    w.conn.execute("""INSERT INTO adjustments (transaction_key, claim_key, line_key, level, group_code, reason_code, amount_cents)
                      VALUES (?, ?, NULL, 'claim', 'CO', '27', 35000)""", (tk, f"{tk}-0"))
    w.conn.commit()
    w.load(ema_claim(8, status=EMA_STATUS[says]) + [late(D(2026, 5, 18))], [ar(8, status=EMA_STATUS[says])])
    det = w.run("2026-05-20")
    assert w.snb() == [] and det.ema_counts["snb_second_answered_835"] == 1
    (item,) = w.items("signal = 'CLAIM_DENIED_UNPAID'")
    assert (item["payer_group"], item["procedure_code"]) == (group, None), dict(item)
    assert json.loads(item["evidence"])["unpaid"] == [["11102", "2026-03-02"]], item["evidence"]
    assert actions.apply_status(w.conn, item["finding_id"], "dismissed", "Not worth an appeal", None, "Biller One",
                                at="2026-05-20T15:00:00+00:00")
    w.conn.commit()
    got, summ = w.audit("2026-05-20")
    assert got == EMPTY, got
    assert denied(w.conn, summ) == ([("held", 3000, item["finding_id"])], {}), denied(w.conn, summ)
    assert zero_figures(summ) == {}, zero_figures(summ)


# ----------------------------------------------------------------------------- SB21: the second payer step failed, or is older
RAN = "2026-05-09T12:00:00+00:00"   # the last analysis (meta ema:wiring's at)
STEP_FAILED = [{"step": "secondary_not_billed", "error": "RuntimeError: invented"}]


def set_wiring(c, *, at: str = RAN, errors: list | None = None) -> None:
    """What the last analysis did with EMA's reports (detect._save_ema_wiring): its time and the steps that failed."""
    sc.meta_set(c, "ema:wiring", {"at": at, "on": True, "counts": {}, "errors": errors or []})
    c.commit()


def read_835(c, at: str, status: str = "ok") -> None:
    """An 835 file read into the store at `at` (the files table the cycle writes)."""
    c.execute("INSERT INTO files (sha256, kind, ingested_at, status) VALUES (?, '835', ?, ?)", (f"{next(_N):064x}", at, status))
    c.commit()


def blind_figures(summ: dict) -> dict:
    """The rows' lines the last analysis could not check: {row: (lines, cents)} where any."""
    return {k: (r.get("rule_blind_n"), r.get("rule_blind_cents")) for k, r in summ["rows"].items() if r.get("rule_blind_n")}


def audit_of(c, today: str = TODAY) -> tuple[dict, dict]:
    """The self-audit's next-payer lines in each list ({list: [(key, category, cents)]}, 'unseen' only where there is any) and its
    summary."""
    summ = sc.self_audit(c, today=today, force=True)
    got = {lst: sorted((x["key"], x["category"], int(x["cents"])) for x in sc.audit_lists(c, lst, limit=10_000)
                       if x["category"] in NEXT) for lst in ("gap", "listed", "held", "unseen", "past_window")}
    return {lst: v for lst, v in got.items() if v or lst != "unseen"}, summ


@pytest.mark.parametrize("errors,blind", [
    (STEP_FAILED, True),                                                            # the second payer step failed
    ([{"step": "credit_balances", "error": "RuntimeError: invented"}], False),      # another step's failure
    ([], False),                                                                    # a good analysis
])
def test_SB21_a_failed_second_payer_step_counts_its_unlisted_lines_blind_not_as_gaps(kind, errors, blind):
    """SB21: the last analysis's second payer step failed (detection caught the error and went on, meta ema:wiring names
    the step), so no item could be made for a share new since the last good run. The audit counted it as a gap, a miss
    of the lists, and said nothing of the failure. Now the line no item holds is counted blind in its row, with its
    dollars, and kept out of the gaps and the week's figure until a good analysis; another step's failure changes
    nothing."""
    c = kind.conn
    first(c, 8)
    ema(c, 8)
    set_wiring(c, errors=errors)
    kind.reopen()
    got, summ = audit_of(kind.conn)
    if blind:
        assert got == {**EMPTY} and blind_figures(summ) == {"second_payer": (1, 3000)}, (got, blind_figures(summ))
        assert summ["rule_blind"]["why"] == "failed" and summ["gaps_n"] == 0, summ["rule_blind"]
        assert summ["coverage"]["lines"] == 0, summ["coverage"]
        words = row_words(kind.conn, "second_payer", TODAY)
        assert "$30 on 1 line no item holds" in words and "the second payer rule failed" in words, words
        said = " ".join(sc.money_table(kind.conn, TODAY)["words"]["lines"])
        assert "could not check $30" in said, said
    else:
        assert got == {**EMPTY, "gap": [(K8, "secondary_not_billed", 3000)]} and blind_figures(summ) == {}, got
        assert not summ["rule_blind"], summ["rule_blind"]


def test_SB21_a_line_an_item_still_lists_stays_listed_while_the_step_fails(kind):
    """A failing run after a good one keeps the good run's items: the line its item lists is listed as before, never
    blind; only the line no item holds (bill 9, new since the good run) is counted blind."""
    c = kind.conn
    first(c, 8)
    ema(c, 8)
    first(c, 9)
    ema(c, 9)
    item_on(c, 8, "a" * 24, "SECONDARY_NOT_BILLED")
    set_wiring(c, errors=STEP_FAILED)
    kind.reopen()
    got, summ = audit_of(kind.conn)
    assert got == {**EMPTY, "listed": [(K8, "secondary_not_billed", 3000)]}, got
    assert blind_figures(summ) == {"second_payer": (1, 3000)}, blind_figures(summ)


def test_SB21_an_open_balance_no_item_holds_is_blind_too(kind):
    """The open balance after a crossover is the same step's: blind in its own row while the step fails."""
    c = kind.conn
    first(c, 10, **MED)
    ema_med(c, 10)
    set_wiring(c, at="2026-05-24T12:00:00+00:00", errors=STEP_FAILED)
    kind.reopen()
    got, summ = audit_of(kind.conn, "2026-05-25")
    assert got == EMPTY and blind_figures(summ) == {"open_balance": (1, 1800)}, (got, blind_figures(summ))


@pytest.mark.parametrize("why", ["failed", "stale"])
def test_SB21_a_next_payers_denial_no_item_holds_is_a_gap_whatever_became_of_that_step(kind, why):
    """The merge of SB21 with the denials' rule (critic-4): a next payer's denial of the share is a next payer's line too, in
    the denials row, but detection lists it by its denial rule, never by the second payer step. While that step fails, or
    the last analysis is older than the newest data, a denial no item lists is a miss as any denial is: a $30 gap, never
    named 'not checked' for another step's failure. Bill 9's share, which Cigna never answered, is that step's: blind."""
    c = kind.conn
    for n in (8, 9):
        first(c, n)
        ema(c, n)
    zero_answer(c, reason="16")
    set_wiring(c, errors=STEP_FAILED if why == "failed" else None)
    if why == "stale":
        read_835(c, "2026-05-09T12:05:00+00:00")
    kind.reopen()
    got, summ = audit_of(kind.conn)
    assert summ["rule_blind"]["why"] == why, summ["rule_blind"]
    assert got == EMPTY and blind_figures(summ) == {"second_payer": (1, 3000)}, (got, blind_figures(summ))
    assert denied(kind.conn, summ) == ([("gap", 3000, None)], {}) and summ["gaps_n"] == 1, denied(kind.conn, summ)


@pytest.mark.parametrize("case,blind", [
    ("an_835_after", True),                 # a remittance read after the last analysis: its shares were never analysed
    ("a_report_after", True),               # EMA's report applied after it
    ("an_835_before", False),               # read before the analysis: analysed
    ("a_copy_after", False),                # a copy of a remittance on file (nothing new) read after it
    ("the_same_second", False),             # read in the analysis's own second: analysed, as the cycle orders them
    ("no_analysis_on_file", False),         # nothing to compare with: counted as before
])
def test_SB21_an_analysis_older_than_the_newest_data_counts_its_unlisted_lines_blind(kind, case, blind):
    """The audit reads data newer than the last analysis (a remittance or EMA's report read after it, as a hand-run
    audit between a read and the analysis can): the shares in it were never analysed, so a line no item holds is blind,
    not a gap. Data read before the analysis, a copy of a file on file, or no analysis on file: counted as before."""
    c = kind.conn
    first(c, 8)
    ema(c, 8)
    if case != "no_analysis_on_file":
        set_wiring(c)
    if case == "an_835_after":
        read_835(c, "2026-05-09T12:05:00+00:00")
    elif case == "a_report_after":
        c.execute("INSERT INTO ema_report_files (file_id, report, status, applied_at) VALUES ('r1', 'ar_report', 'current', ?)",
                  ("2026-05-09T13:00:00+00:00",))
        c.commit()
    elif case == "an_835_before":
        read_835(c, "2026-05-09T11:59:59+00:00")
    elif case == "a_copy_after":
        read_835(c, "2026-05-09T12:05:00+00:00", status="duplicate")
    elif case == "the_same_second":
        read_835(c, RAN)
    kind.reopen()
    got, summ = audit_of(kind.conn)
    if blind:
        assert got == EMPTY and blind_figures(summ) == {"second_payer": (1, 3000)}, (got, blind_figures(summ))
        assert summ["rule_blind"]["why"] == "stale", summ["rule_blind"]
        assert "arrived after the last analysis" in row_words(kind.conn, "second_payer", TODAY)
    else:
        assert got == {**EMPTY, "gap": [(K8, "secondary_not_billed", 3000)]} and blind_figures(summ) == {}, got


def test_SB21_the_step_fails_then_a_good_run_lists_the_line_end_to_end(w, monkeypatch):
    """The reader's SB21 end to end: an invented error in the second payer step, the strict switch off (as on the live
    hosts): detection records the step's failure and makes no item; the audit counts the $30 blind, no gap (before: a
    gap with no item, the failure said nowhere). The next good analysis lists the item, and the audit counts it listed,
    nothing blind."""
    first_payer(w, 8)
    w.load(ema_claim(8) + [late(D(2026, 5, 8))], [ar(8)])
    monkeypatch.delenv("REMITWATCH_EMA_STRICT", raising=False)

    def boom(self):
        raise RuntimeError("invented failure")
    with monkeypatch.context() as m:
        m.setattr(Detector, "run_secondary_not_billed", boom)
        w.reopen()
        det = Detector(w.s, run_id=f"r{next(_N)}", today=TODAY)
        det.run()
    assert [e["step"] for e in det.ema_errors] == ["secondary_not_billed"], det.ema_errors
    assert w.snb() == []
    got, summ = w.audit(TODAY)
    assert got == EMPTY, got
    assert blind_figures(summ) == {"second_payer": (1, 3000)} and summ["rule_blind"]["why"] == "failed", summ["rule_blind"]
    w.run(TODAY)
    got, summ = w.audit(TODAY)
    assert got == {**EMPTY, "listed": [("2026-03-02|99213", "secondary_not_billed", "second_payer", 3000,
                                        ("work_now", got["listed"][0][4][1], "SECONDARY_NOT_BILLED"))]}, got
    assert blind_figures(summ) == {} and not summ["rule_blind"], summ["rule_blind"]


def test_N4_the_second_payer_steps_failure_is_seen_behind_many_others(w, monkeypatch):
    """N4 of the review of part B: a step that runs once for each payer failed 25 times, then the second payer step
    failed. The analysis keeps every step that failed, each once with its first error, so the Data tab names both and the
    audit counts the $30 blind (before: the first 20 errors only, the second payer step's cut off: a gap)."""
    first_payer(w, 8)
    w.load(ema_claim(8) + [late(D(2026, 5, 8))], [ar(8)])
    monkeypatch.delenv("REMITWATCH_EMA_STRICT", raising=False)

    def one_payer(i):
        raise RuntimeError(f"invented failure {i}")

    def boom(self):
        for i in range(25):
            self._ema_step("turnaround_days", one_payer, i)
        raise RuntimeError("invented failure")
    monkeypatch.setattr(Detector, "run_secondary_not_billed", boom)
    w.reopen()
    det = Detector(w.s, run_id=f"r{next(_N)}", today=TODAY)
    det.run()
    assert len(det.ema_errors) == 26 and w.snb() == [], det.ema_errors
    got, summ = w.audit(TODAY)
    assert got == EMPTY, got
    assert blind_figures(summ) == {"second_payer": (1, 3000)} and summ["rule_blind"]["why"] == "failed", summ["rule_blind"]
    kept = json.loads(w.conn.execute("SELECT value FROM meta WHERE key = 'ema:wiring'").fetchone()[0])["errors"]
    assert [(e["step"], e["error"]) for e in kept] == [("turnaround_days", "RuntimeError: invented failure 0"),
                                                       ("secondary_not_billed", "RuntimeError: invented failure")], kept


# ============================================================ the review of part B (18 Dec 2026)
# ----------------------------------------------------------------------------- N1: a claim EMA voided owes no share
K9 = f"ZZ00T0009|{SVC}|99213"


def voided(c, n: int, *, status: str = "void", **kw) -> None:
    """EMA's line of bill n once EMA voided the claim: its charge (posted on the date of service) taken back, by default
    with the first payer's payment and its write-down: charges, insurance money and balance $0."""
    ema(c, n, **{**dict(charges=0, ins_charges=0, ins_paid=0, balance=0), **kw})
    c.execute("UPDATE ema_lines SET status_class = ? WHERE link = ?", (status, 500 + n))
    c.commit()


@pytest.mark.parametrize("status", ["void", "pending"])
@pytest.mark.parametrize("line", [
    dict(),                                                         # the charge, the payment and the write-down taken back
    dict(ins_paid=9000),                                            # the review's P3: the first payer's $90 left on it
    dict(ins_paid=9000, balance=-9000),                             # the same, its credit the credit item's work
    dict(charges=-15000, ins_charges=-15000, balance=-15000),       # the charge taken back twice: below zero
    dict(balance=3000),                                             # $30 left open: a balance on a charge taken back
], ids=["reversed", "payment_left", "credit", "below_zero", "balance_left"])
def test_N1_a_claim_ema_voided_has_no_share_to_count(kind, line, status):
    """The review's P3: the first payer paid $90 of a $150 99213 and left $30 coinsurance; EMA then voided the claim (its
    charge reversed), as its charge postings show, whatever status its reports name. Nothing is billed on it any more, so
    no second payer owes a share of it: the audit counts no line, as its write-off rule counts none (before: $30 'EMA
    wrote off the share the next payer owes', a gap for money that does not exist)."""
    c = kind.conn
    first(c, 8)
    voided(c, 8, status=status, **line)
    kind.reopen()
    assert lines(kind.conn) == EMPTY


def test_N1_the_209_money_of_a_claim_ema_voided_is_no_one_s_to_bill(kind):
    """The first payer put $30 on OA-209 (a next payer may be billed for it). On a claim EMA voided there is nothing to
    bill it for; on bill 9, whose charge stands, the audit counts it as before."""
    c = kind.conn
    for n in (8, 9):
        first(c, n, adjs=[("CO", "45", 30), ("OA", "209", 30)])
    voided(c, 8)
    ema(c, 9, balance=0)
    kind.reopen()
    assert lines(kind.conn) == one(K9, "gap", 3000, "2026-05-31", reason="209_to_second_payer")


@pytest.mark.parametrize("case", ["status_alone", "no_charge_on_file"])
def test_N1_a_line_no_posting_shows_voided_still_counts_its_share(kind, case):
    """The guard reads the charge, never EMA's status alone: a claim EMA calls voided whose charge stands still owes its
    share ($30 written off). Nor does a line with no charge posting on file (EMA's Production report begins after it was
    billed: charges $0) read as voided: nothing shows its charge taken back."""
    c = kind.conn
    first(c, 8)
    ema(c, 8, balance=0)
    if case == "status_alone":
        c.execute("UPDATE ema_lines SET status_class = 'void'")
    else:
        c.execute("UPDATE ema_lines SET charges = 0, ins_charges = 0, first_charge_posted = NULL")
    c.commit()
    kind.reopen()
    assert lines(kind.conn) == one(K8, "gap", 3000, "2026-05-31", reason=WO)


@pytest.mark.parametrize("balance,reason,cents", [
    (3000, "second_payer", 3000),       # the share open on the new claim (the review's P3b: $60 counted for one $30)
    (2000, "second_payer", 2000),       # $20 open: at most EMA's balance
    (5000, "second_payer", 3000),       # $50 open: at most the share the first payer left
    (0, WO, 3000),                      # EMA wrote it off on the new claim: the voided claim's 835 still names it
    (100, WO, 3000),
])
def test_N1_a_claim_ema_voided_and_entered_again_counts_the_share_once_on_the_new_claim(kind, balance, reason, cents):
    """EMA voided bill 8 and entered the claim again as bill 9: the same patient, date and code, the first payer's $90
    moved to it on April 20. The first payer's 835 names bill 8 only. The voided claim counts nothing; the new one counts
    the share once, by the 835's figures and day (its April 1 payment, never the day EMA moved it: 20 days before this
    audit, too soon to count), whether EMA holds it open or wrote it off."""
    c = kind.conn
    first(c, 8)
    voided(c, 8, person=7)
    ema(c, 9, balance=balance, person=7, posted="2026-04-20")
    kind.reopen()
    assert lines(kind.conn) == one(K9, "gap", cents, "2026-05-31", reason=reason)


@pytest.mark.parametrize("status,work_state,lst", [("open", "work_now", "listed"), ("open", "waiting", "listed"),
                                                   ("dismissed", "done", "held")])
@pytest.mark.parametrize("n,balance,reason", [(8, 3000, "second_payer"), (8, 0, WO), (9, 3000, "second_payer")])
def test_N1_the_item_on_the_voided_claims_remittance_holds_the_new_claims_share(kind, n, balance, reason, status, work_state, lst):
    """Detection's second payer item names the claim of the remittance it bills (bill 8, the one EMA voided); one made on
    the new claim names bill 9. Either holds the new claim's share: listed while it is open, held once a person let it
    go."""
    c = kind.conn
    first(c, 8)
    voided(c, 8, person=7)
    ema(c, 9, balance=balance, person=7, posted="2026-04-20")
    item_on(c, n, "a" * 24, "SECONDARY_NOT_BILLED", status=status, work_state=work_state)
    kind.reopen()
    assert lines(kind.conn) == one(K9, lst, 3000, "2026-05-31", reason=reason)
    assert holding(kind.conn) == [(lst, K9, "secondary_not_billed", 3000, "a" * 24)]


@pytest.mark.parametrize("case", ["another_patient", "no_birth_date", "another_day", "another_code", "not_paid", "another_amount",
                                  "another_payer", "taken_back", "two_claims", "voided_too"])
def test_N1_no_other_claim_takes_a_voided_claims_share(kind, case):
    """The voided claim's 835 speaks for another claim only when it took its place for certain: the same patient (name and
    birth date), date and code, the first payer's payment moved to it whole. Each case misses one of these, and EMA wrote
    the other claim's balance off: no 835 names a share on it, so nothing is counted."""
    c = kind.conn
    first(c, 8)
    if case == "taken_back":            # the first payer took its payment back since: what EMA holds on bill 9 is another's
        first(c, 8, paid=-90, paid_on="2026-04-15", status="22", adjs=[("CO", "45", -30), ("PR", "2", -30)], charge=-150)
    voided(c, 8, person=7)
    new = dict(balance=0, person=7)
    new.update({"another_patient": dict(person=8), "no_birth_date": dict(person=None), "another_day": dict(svc="2026-03-03"),
                "another_code": dict(code="99214"), "not_paid": dict(ins_paid=0), "another_amount": dict(ins_paid=8000),
                "another_payer": dict(group="Aetna", primary="AETNA TEST PLAN"),
                "voided_too": dict(charges=0, ins_charges=0)}.get(case, {}))
    ema(c, 9, **new)
    if case == "two_claims":            # two live claims could stand for it: which one, nothing shows
        ema(c, 10, **new)
    kind.reopen()
    assert lines(kind.conn) == EMPTY


def test_N1_a_new_claim_the_payer_answered_is_judged_by_its_own_835(kind):
    """The claim entered again went to the first payer, which paid it too and left $20: bill 9 counts its own $20, never
    the voided claim's $30."""
    c = kind.conn
    first(c, 8)
    first(c, 9, adjs=[("CO", "45", 40), ("PR", "2", 20)], paid_on="2026-04-06")
    voided(c, 8, person=7)
    ema(c, 9, balance=0, person=7, posted="2026-04-08")
    kind.reopen()
    assert lines(kind.conn) == one(K9, "gap", 2000, "2026-05-31", reason=WO)


@pytest.mark.parametrize("balance,reason", [(3000, "second_payer"), (0, WO)])
def test_N1_a_new_claim_the_payer_denied_as_a_duplicate_keeps_the_share(kind, balance, reason):
    """The claim entered again went to the first payer, which denied it as a duplicate (CO-18, $0): its answer to the
    voided claim is the one that counts, and the share it left is the new claim's."""
    c = kind.conn
    first(c, 8)
    first(c, 9, paid=0, adjs=[("CO", "18", 150)], paid_on="2026-04-28", status="4")
    voided(c, 8, person=7)
    ema(c, 9, balance=balance, person=7, posted="2026-04-20")
    kind.reopen()
    assert lines(kind.conn) == one(K9, "gap", 3000, "2026-05-31", reason=reason)


@pytest.mark.parametrize("n", [8, 9])
@pytest.mark.parametrize("paid", [30, 0])
def test_N1_the_second_payers_answer_on_either_claim_answers_the_new_one(kind, n, paid):
    """Cigna answered the share as second payer, under the voided claim's number or the new one's: it paid the $30 (EMA
    posted it on neither), or nothing (its denial, counted apart as any next payer's $0 answer). No line either way."""
    c = kind.conn
    first(c, 8)
    voided(c, 8, person=7)
    ema(c, 9, person=7, posted="2026-04-20")
    remit(c, "2026-04-28", f"ZZ00T{n:04d}C001", [("99213", 150, paid, [] if paid else [("CO", "27", 30)], SVC)],
          payer="CIGNA TEST", payer_id="CG001", status="1" if paid else "4")
    kind.reopen()
    assert lines(kind.conn) == EMPTY
    assert zero_figures(sc.self_audit(kind.conn, today=TODAY, force=True)) == ({} if paid else {"second_payer": (1, 3000)})


@pytest.mark.parametrize("balance,reason", [(3000, "second_payer"), (0, WO)])
def test_N1_a_code_ema_replaced_with_the_code_the_payer_paid_keeps_its_share(kind, balance, reason):
    """The first payer paid the 99214 billed as a 99213 (SVC06) and left $30. EMA took the 99214 off the claim (its charge
    reversed) and charged the 99213, the payment moved to it. The line taken off counts nothing; the share is the
    99213's, once, open or written off."""
    c = kind.conn
    lk = first(c, 8)
    c.execute("UPDATE lines SET original_procedure_code = '99214' WHERE line_key = ?", (lk,))
    c.commit()
    voided(c, 8, code="99214", person=7)
    ema(c, 8, balance=balance, person=7, posted="2026-04-20")
    kind.reopen()
    assert lines(kind.conn) == one(K8, "gap", 3000, "2026-05-31", reason=reason)


def void_rows(n: int, *, posted=D(2026, 4, 20), units: float = -1.0, cpt="99213", amount=150, paid=90, co45=30, **kw) -> list[dict]:
    """EMA's void of its claim n on April 20: the charge taken back with its unit (or the unit left on it: units=1.0), the
    first payer's payment and its write-down each taken back."""
    kk = {**dict(patient=2, secondary=CIGNA, primary=P["bcbs"]), **kw}
    return [WR.charge(F.link_no(n), cpt=cpt, amount=-amount, units=units, posted=posted, **kk),
            WR.pay(F.link_no(n), F.check_no(100 + n), -paid, cpt=cpt, posted=posted, payer=P["bcbs"], **kk),
            WR.adj(F.link_no(n), "CO-45", -co45, cpt=cpt, posted=posted, contractual=True, payer=P["bcbs"], **kk)]


@pytest.mark.parametrize("ar_names", [True, False])
@pytest.mark.parametrize("wrote_off", [False, True])
def test_N1_a_void_and_its_new_claim_read_from_emas_reports(w, ar_names, wrote_off):
    """The void as EMA's Production report posts it, read through the real readers: the claim's three postings each
    reversed, its charges $0 after a charge posting. Alone it leaves nothing to count. Entered again as claim 9 with the
    payment moved (the A/R naming its bill, or no A/R row, which leaves the payment's check to pair it with bill 8), its
    share is counted once, open or written off. The audit's own count: the analysis's items taken off a copy, a gap."""
    def count() -> dict:
        w.run(TODAY)
        w.conn.execute("DELETE FROM findings")
        w.conn.commit()
        return w.audit(TODAY)[0]
    first_payer(w, 8)
    w.load(ema_claim(8) + void_rows(8) + [late(D(2026, 5, 8))], [ar(8, current=0)])
    row = w.conn.execute("SELECT charges, ins_paid, balance, first_charge_posted IS NOT NULL FROM ema_lines WHERE link = ?",
                         (F.link_no(8),)).fetchone()
    assert tuple(row) == (0, 0, 0, 1), tuple(row)
    assert count() == EMPTY
    new = ema_claim(9, posted=D(2026, 4, 20), check=F.check_no(108))
    if wrote_off:
        new.append(WR.adj(F.link_no(9), "SMALL BAL WO", 30, posted=D(2026, 4, 20), patient=2, secondary=CIGNA, primary=P["bcbs"]))
    w.load(ema_claim(8) + void_rows(8) + new + [late(D(2026, 5, 9))],
           [ar(8, current=0), ar(9, current=0 if wrote_off else 30)] if ar_names else None)
    assert count() == {**EMPTY, "gap": [("2026-03-02|99213", "secondary_not_billed", WO if wrote_off else "second_payer", 3000,
                                         "no_item")]}
    keys = {x["key"].split("|")[0] for x in sc.audit_lists(w.conn, "gap", limit=10_000) if x["category"] in NEXT}
    assert keys == {F.bill_id(9 if ar_names else 8)}, keys


# --------------------------------------------------------------- N1, detection: the item on a claim EMA voided
KK = dict(patient=2, secondary=CIGNA, primary=P["bcbs"])
ON9 = "EMA voided the claim this remittance answered and entered it again: bill the new claim, never the voided one"


def again(n: int = 9, **kw) -> list[dict]:
    """The voided claim 8 entered again as claim n on April 20, the first payer's payment (its check) moved to it."""
    return ema_claim(n, posted=D(2026, 4, 20), check=F.check_no(108), **kw)


def item(w) -> dict:
    """The one second payer item on record."""
    got = w.items("signal = 'SECONDARY_NOT_BILLED'")
    assert len(got) == 1, got
    return got[0]


def steps(w, today=TODAY) -> str:
    """The next step the item's drawer gives: the action and its steps."""
    x = story.explain(w.conn, item(w)["finding_id"], today=today)["next_step"]
    return " ".join([x["action"], *x["steps"]])


def bill_it(w, day="2026-05-01") -> str:
    """A person presses Mark billed on the item: its id."""
    fid, at = item(w)["finding_id"], f"{day}T15:00:00+00:00"
    assert actions.apply_event(w.conn, {"finding_id": fid, "event": "billed", "note": "Billed", "actor": "Biller One", "at": at})
    assert actions.apply_status(w.conn, fid, "appealed", "Billed", None, "Biller One", at=at)
    w.conn.commit()
    return fid


@pytest.mark.parametrize("payment", ["taken_back", "left_on_it"])
def test_N1_detection_lists_no_share_of_a_claim_ema_voided(w, payment):
    """The review's P3e2e. Blue Cross paid $90 of a $150 99213 and left $30; Cigna is on file, and the share is listed. EMA
    then voids the claim: its charge taken back, with the payment and the write-down or without them (the $120 then on it
    is the credit item's). Before: the item stayed on Work now, 'EMA wrote the share off', with the step to reverse a
    write-off nobody made and to bill Cigna on a void claim. Now it leaves by a rule of its own, counted with its $30, and
    the audit counts nothing."""
    first_payer(w, 8)
    w.load(ema_claim(8) + [late(D(2026, 4, 15))], [ar(8)])
    w.run("2026-05-01")
    fid = item(w)["finding_id"]
    void = void_rows(8) if payment == "taken_back" else void_rows(8)[:1]
    w.load(ema_claim(8) + void + [late(D(2026, 5, 8))], [ar(8, current=0 if payment == "taken_back" else -120)])
    det = w.run(TODAY)
    assert w.snb() == [], w.snb()
    assert (det.ema_counts["snb_ema_voided"], det.ema_counts["snb_ema_voided_cents"]) == (1, 3000), wiring(w)
    van = check(w, "vanished")
    assert van["status"] == "ok" and ((van.get("info") or {}).get("routes") or {}).get("retired:snb_ema_voided") == 1, van
    assert gone_rule(w, fid) == "detect:snb_ema_voided"
    assert w.audit(TODAY)[0] == EMPTY
    det = w.run("2026-05-11")               # the next day's run: still counted, nothing listed
    assert w.snb() == [] and det.ema_counts["snb_ema_voided"] == 1


@pytest.mark.parametrize("case", ["status_alone", "no_charge_on_file"])
def test_N1_detection_keeps_a_share_no_posting_shows_voided(w, case):
    """EMA's status alone voids nothing: a claim it calls Inactive/Voided whose charge stands still owes its $30. Nor does a
    line whose charge is on no Production report (billed before the report begins): nothing shows it taken back."""
    first_payer(w, 8)
    rows = ema_claim(8, status="Inactive/Voided") if case == "status_alone" else ema_claim(8)[1:]
    w.load(rows + [late(D(2026, 5, 8))], [ar(8, status="Inactive/Voided" if case == "status_alone" else "Payment Pending")])
    det = w.run(TODAY)
    assert (item(w)["work_state"], item(w)["shortfall_cents"], det.ema_counts["snb_ema_voided"]) == ("work_now", 3000, 0), wiring(w)


@pytest.mark.parametrize("wrote_off", [False, True])
@pytest.mark.parametrize("ar_names", [True, False])
def test_N1_a_claim_entered_again_is_listed_once_on_the_new_claim(w, ar_names, wrote_off):
    """EMA voided claim 8 and entered it again as claim 9 with the payment moved, the share open on it or written off. The
    voided claim counts nothing; the new one is listed once, $30, whether EMA's A/R names its bill or the payment's check
    pairs it with bill 8. The item opens claim 9 in EMA (before: claim 8, with 'EMA wrote the share off' over the $30 that
    stands open on claim 9), and its step says which claim to bill. The audit counts the share once, held by it."""
    first_payer(w, 8)
    w.load(ema_claim(8) + [late(D(2026, 4, 15))], [ar(8)])
    w.run("2026-05-01")
    fid = item(w)["finding_id"]
    new = again() + ([WR.adj(F.link_no(9), "SMALL BAL WO", 30, posted=D(2026, 4, 20), **KK)] if wrote_off else [])
    w.load(ema_claim(8) + void_rows(8) + new + [late(D(2026, 5, 8))],
           [ar(8, current=0)] + ([ar(9, current=0 if wrote_off else 30)] if ar_names else []))
    det = w.run(TODAY)
    f = item(w)
    assert (f["finding_id"], f["work_state"], f["shortfall_cents"], f["ema_link"]) == (fid, "work_now", 3000, F.link_no(9)), f
    assert ("EMA wrote the share off" in f["title"]) is wrote_off and det.ema_counts["snb_ema_voided"] == 0, (f["title"], wiring(w))
    said = steps(w)
    assert ON9 in said and "Bill Cigna for $30.00" in said and ("reverse that write-off" in said) is wrote_off, said
    assert check(w, "vanished")["status"] == "ok"
    got, _ = w.audit(TODAY)
    assert got == {**EMPTY, "listed": [("2026-03-02|99213", "secondary_not_billed", WO if wrote_off else "second_payer", 3000,
                                        ("work_now", got["listed"][0][4][1], "SECONDARY_NOT_BILLED"))]}, got


def test_N1_one_line_of_a_claim_taken_back_and_entered_again(w):
    """Two services on claim 8. EMA took the 99213 alone off it and entered that one again as claim 9: its $30 is followed
    there, and the 11102's $40 stays on claim 8, in the same words as before."""
    first_payer(w, 8, lines_=[(S, "99213", 150, 90, [("CO", "45", 30), ("PR", "2", 30)], {"allowed_cents": 12000}),
                              (S, "11102", 200, 100, [("CO", "45", 60), ("PR", "2", 40)], {"allowed_cents": 14000})])
    w.load(ema_claim(8) + ema_claim(8, cpt="11102", amount=200, paid=100, co45=60) + void_rows(8) + again() + [late(D(2026, 5, 8))],
           [ar(8, current=40), ar(9)])
    w.run(TODAY)
    got = {f["procedure_code"]: f for f in w.items("signal = 'SECONDARY_NOT_BILLED'")}
    assert {c: (f["ema_link"], f["shortfall_cents"], bool(json.loads(f["evidence"]).get("ema_entered_again"))) for c, f in got.items()} == {
        "99213": (F.link_no(9), 3000, True), "11102": (F.link_no(8), 4000, False)}
    assert [x[3] for x in w.audit(TODAY)[0]["listed"]] == [4000, 3000]


@pytest.mark.parametrize("case", ["another_patient", "part_of_it", "its_own_answer", "its_own_answer_no_share", "two_claims", "not_moved"])
def test_N1_detection_gives_no_other_claim_a_voided_claims_share(w, case):
    """The voided claim's share is followed only to the claim that took its place for certain, as the audit reads it. Another
    patient's claim, one that holds only $80 of the $90, one the first payer answered itself (its own $20 is listed, never
    the voided claim's $30; where it paid $90 and left the patient nothing, no share is), two claims that each hold the
    $90, or one with no payment on it: the $30 is counted under the void, on no other claim."""
    first_payer(w, 8)
    new, rows = again(), [ar(9)]
    if case == "another_patient":
        new, rows = ema_claim(9, posted=D(2026, 4, 20), check=F.check_no(109), patient=3), [ar(9, patient=3)]
    elif case == "part_of_it":
        new, rows = again(paid=80), [ar(9, current=40)]
    elif case == "its_own_answer":
        first_payer(w, 9, paid_on="2026-04-28", lines_=[(S, "99213", 150, 90, [("CO", "45", 40), ("PR", "2", 20)], {"allowed_cents": 11000})])
        new, rows = ema_claim(9, posted=D(2026, 4, 30), co45=40), [ar(9, current=20)]
    elif case == "its_own_answer_no_share":
        first_payer(w, 9, paid_on="2026-04-28", lines_=[(S, "99213", 150, 90, [("CO", "45", 60)], {"allowed_cents": 9000})])
        new, rows = ema_claim(9, posted=D(2026, 4, 30), co45=60), [ar(9, current=0)]
    elif case == "two_claims":
        new, rows = again() + again(10), [ar(9), ar(10)]
    elif case == "not_moved":
        new, rows = [WR.charge(F.link_no(9), amount=150, posted=D(2026, 4, 20), **KK)], [ar(9, current=150)]
    w.load(ema_claim(8) + void_rows(8) + new + [late(D(2026, 5, 8))], [ar(8, current=0), *rows])
    det = w.run(TODAY)
    assert (det.ema_counts["snb_ema_voided"], det.ema_counts["snb_ema_voided_cents"]) == (1, 3000), wiring(w)
    assert [(x[4], f["ema_link"]) for x, f in zip(w.snb(), w.items("signal = 'SECONDARY_NOT_BILLED'"))] == (
        [(2000, F.link_no(9))] if case == "its_own_answer" else [])


def test_N1_a_claim_the_first_payer_denied_as_a_duplicate_keeps_the_share(w):
    """The claim entered again went to Blue Cross, which denied it as a duplicate (CO-18): its answer to the voided claim is
    the one that counts, and the $30 it left is listed on the new claim."""
    first_payer(w, 8)
    first_payer(w, 9, paid_on="2026-04-28", status="4", lines_=[(S, "99213", 150, 0, [("CO", "18", 150)])])
    w.load(ema_claim(8) + void_rows(8) + again() + [late(D(2026, 5, 8))], [ar(8, current=0), ar(9)])
    w.run(TODAY)
    assert (item(w)["ema_link"], item(w)["shortfall_cents"], item(w)["work_state"]) == (F.link_no(9), 3000, "work_now")


def cigna(w, n: int, paid: float) -> None:
    """Cigna's 835 on bill n, processed as second payer: the share paid, or $0 with its reason."""
    WR.remit(w.s, trace="770000333", paid_on="2026-05-04", payer="CIGNA TEST", status="2",
             claims=[{"pcn": F.claim_id(n), "last": "SAMPLE", "first": "DELTA",
                      "lines": [(S, "99213", 150, paid, [("OA", "23", 120)] if paid else [("CO", "96", 150)])]}])


@pytest.mark.parametrize("listed_before", [False, True])
@pytest.mark.parametrize("how,paid", [("835", 30), ("835", 0), ("ema", 30), ("ema", 0)])
def test_N1_the_second_payer_answered_the_claim_entered_again(w, how, paid, listed_before):
    """Cigna answered the new claim: on its 835, which names bill 9, or in EMA alone (a paper answer); it paid the $30, or
    nothing. Nobody has to bill it: no item, and one listed before the void leaves with its reason, never as a row the
    self-check cannot explain. The audit counts no line."""
    first_payer(w, 8)
    fid = None
    if listed_before:
        w.load(ema_claim(8) + [late(D(2026, 4, 15))], [ar(8)])
        w.run("2026-05-01")
        fid = item(w)["finding_id"]
    new = again()
    if how == "835":
        cigna(w, 9, paid)
    else:
        new.append(WR.pay(F.link_no(9), "PAPER-9", paid, posted=D(2026, 5, 6), payer=CIGNA, **KK))
        if not paid:
            new.append(WR.adj(F.link_no(9), "CO-96", 30, posted=D(2026, 5, 6), payer=CIGNA, **KK))
    w.load(ema_claim(8) + void_rows(8) + new + [late(D(2026, 5, 8))], [ar(8, current=0), ar(9, current=30 if how == "835" else 0)])
    det = w.run(TODAY)
    assert w.snb() == [] and det.ema_counts["snb_ema_voided"] == 0, (w.snb(), wiring(w))
    assert w.audit(TODAY)[0] == EMPTY
    if listed_before:
        assert check(w, "vanished")["status"] == "ok", check(w, "vanished")
        if how == "835":
            assert gone_rule(w, fid) == "detect:snb_second_answered_835"


def test_N1_a_second_payers_answer_to_the_voided_claim_answers_nothing_on_the_new_one(w):
    """Cigna denied claim 8 on paper (EMA posted its CO-96), and EMA voided the claim, that posting with it, and entered it
    again. The new claim was never billed to Cigna: its $30 is listed, and the audit reads it the same way."""
    first_payer(w, 8)
    old = [WR.pay(F.link_no(8), "PAPER-9", 0, posted=D(2026, 4, 10), payer=CIGNA, **KK),
           WR.adj(F.link_no(8), "CO-96", 30, posted=D(2026, 4, 10), payer=CIGNA, **KK),
           WR.adj(F.link_no(8), "CO-96", -30, posted=D(2026, 4, 20), payer=CIGNA, **KK)]
    w.load(ema_claim(8) + old + void_rows(8) + again() + [late(D(2026, 5, 8))], [ar(8, current=0), ar(9)])
    w.run(TODAY)
    assert (item(w)["ema_link"], item(w)["shortfall_cents"], item(w)["work_state"]) == (F.link_no(9), 3000, "work_now")
    got, _ = w.audit(TODAY)
    assert (got["gap"], [x[3] for x in got["listed"]]) == ([], [3000]), got


def test_N1_an_item_a_person_billed_stays_when_ema_voids_the_claim(w):
    """A person billed Cigna, then EMA voided the claim with none in its place. A person's work is never overwritten: the
    item stays Sent, waiting for Cigna, and no word of it says EMA wrote the share off."""
    first_payer(w, 8)
    w.load(ema_claim(8) + [late(D(2026, 4, 15))], [ar(8)])
    w.run("2026-05-01")
    fid = bill_it(w)
    w.load(ema_claim(8) + void_rows(8) + [late(D(2026, 5, 8))], [ar(8, current=0)])
    det = w.run(TODAY)
    f = item(w)
    assert (f["finding_id"], f["status"], f["work_state"], int(f["stale"] or 0)) == (fid, "appealed", "waiting", 0), f
    assert "wrote the share off" not in f["title"] and json.loads(f["evidence"])["ema_wrote_off_share"] is False, f["title"]
    assert "write-off" not in steps(w), steps(w)
    assert det.ema_counts["snb_ema_voided"] == 0 and check(w, "vanished")["status"] == "ok"


@pytest.mark.parametrize("how", ["835", "ema"])
def test_N1_a_billed_item_is_paid_on_the_claim_entered_again(w, how):
    """A person billed Cigna, EMA entered the claim again as claim 9, and Cigna paid the $30 there: the item closes as Paid
    with that payment as its proof (before: it waited on the voided claim for an answer that had come)."""
    first_payer(w, 8)
    w.load(ema_claim(8) + [late(D(2026, 4, 15))], [ar(8)])
    w.run("2026-05-01")
    fid = bill_it(w)
    new = again()
    if how == "835":
        cigna(w, 9, 30)
    else:
        new.append(WR.pay(F.link_no(9), "PAPER-9", 30, posted=D(2026, 5, 6), payer=CIGNA, **KK))
    w.load(ema_claim(8) + void_rows(8) + new + [late(D(2026, 5, 8))], [ar(8, current=0), ar(9, current=30 if how == "835" else 0)])
    w.run(TODAY)
    f = item(w)
    assert (f["finding_id"], f["status"], f["work_state"]) == (fid, "resolved", "done"), (f["status"], f["work_state"], f["title"])
    assert w.audit(TODAY)[0] == EMPTY


# --------------------------------------------------------------- the review of N1 (G1): the drawer of a followed item
def followed(w, monkeypatch, *, units: float = -1.0, ar_names: bool = True) -> str:
    """Claim 8 listed on May 1, then voided and entered again as claim 9 ($30 open there), its unit taken back with the
    charge or left; the item's id. A link to EMA's claims is set, so the drawer has its Open in EMA button."""
    monkeypatch.setenv("REMITWATCH_EMA_CLAIM_URL", "https://ema.example.test/claim/{claim}")
    first_payer(w, 8)
    w.load(ema_claim(8) + [late(D(2026, 4, 15))], [ar(8)])
    w.run("2026-05-01")
    w.load(ema_claim(8) + void_rows(8, units=units) + again() + [late(D(2026, 5, 8))],
           [ar(8, current=0)] + ([ar(9)] if ar_names else []))
    return item(w)["finding_id"]


def reads_claim_9(x: dict) -> None:
    """Every part of a drawer reads the claim entered again: its verdict is the list's, its money is claim 9's to the cent,
    its rows hold no posting of claim 8's void, and Open in EMA opens claim 9."""
    v, b, rows = x["verdict"], x["story"]["balance"], x["story"]["rows"]
    assert v["sentence"].startswith(("Not billed to Cigna: Anthem / BCBS paid $90.00 on Apr 1, 2026 and left $30.00",
                                     "Work now: Nothing from Cigna on file: bill it for the share the first payer left")), v["sentence"]
    assert "would say" not in v["sentence"] and "reversed this charge" not in v["sentence"], v["sentence"]
    assert (b["charge_cents"], b["insurer_paid_cents"], b["contractual_cents"], b["open_cents"], b["reconciles"]) == (
        15000, 9000, 3000, 3000, True), b["text"]
    assert not [r for r in rows if r["kind"] in ("charge_void", "takeback")], rows
    assert x["next_step"]["claim_url"] == f"https://ema.example.test/claim/{F.link_no(9)}", x["next_step"]["claim_url"]
    assert ON9 in " ".join(x["next_step"]["steps"])


@pytest.mark.parametrize("ar_names", [True, False])
@pytest.mark.parametrize("units", [-1.0, 1.0])
def test_G1_the_drawer_reads_the_claim_the_list_works(w, monkeypatch, units, ar_names):
    """The share of the voided claim 8 is worked on claim 9. Before, the drawer read claim 8: 'On the newest data RemitWatch
    would say Done: EMA took this charge off the claim' (no later run did; on a server, with the void's unit left on it,
    'Check first: EMA reversed this charge'), a balance $120 apart, and a button that opened the voided claim beside the
    step that says it opens the new one. Now the drawer reads what the run read, on each day, whether the void took the
    charge's unit back (as EMA posts it) or left it, on the summaries and on a server's posting ledger; so does the state
    a Paid with $0 is checked against (states.state_of)."""
    fid = followed(w, monkeypatch, units=units, ar_names=ar_names)
    for day in (TODAY, "2026-05-11", "2026-05-17"):
        w.run(day)
        f = item(w)
        assert (f["finding_id"], f["work_state"], f["state_rule"], f["shortfall_cents"], f["ema_link"]) == (
            fid, "work_now", "open", 3000, F.link_no(9)), f
        assert states.state_of(w.conn, dict(f), today=day)["rule"] == "open"
        for lg in (None, w.lg) if w.kind == "file" else (None,):
            reads_claim_9(story.explain(w.conn, fid, ledger=lg, today=day))


def test_G1_the_dashboards_copy_reads_the_claim_entered_again(w, monkeypatch, tmp_path):
    """The serverless dashboard's copy of the store: the same drawer (before: the voided claim's rows, balance and button)."""
    import sqlite3

    from remitwatch import cloud
    fid = followed(w, monkeypatch)
    w.run(TODAY)
    path = str(tmp_path / "serving.sqlite")
    cloud.build_serving(w.conn, path)
    c = sqlite3.connect(path)
    try:
        reads_claim_9(story.explain(c, fid, today=TODAY))
    finally:
        c.close()


@pytest.mark.parametrize("units", [-1.0, 1.0])
def test_G1_a_closure_on_the_new_claim_is_shown_with_its_own_proof(w, units):
    """Two services, both entered again on claim 9, where EMA posted Cigna's one payment for both ($70) on the 11102 line:
    the 99213's $30 is done, paid by it. Before, the drawer gave the voided claim's takeback as the reason, so the closure
    was shown without its proof."""
    first_payer(w, 8, lines_=[(S, "99213", 150, 90, [("CO", "45", 30), ("PR", "2", 30)], {"allowed_cents": 12000}),
                              (S, "11102", 200, 100, [("CO", "45", 60), ("PR", "2", 40)], {"allowed_cents": 14000})])
    second = dict(cpt="11102", amount=200, paid=100, co45=60)
    w.load(ema_claim(8) + ema_claim(8, **second) + [late(D(2026, 4, 15))], [ar(8, current=70)])
    w.run("2026-05-01")
    w.load(ema_claim(8) + ema_claim(8, **second) + void_rows(8, units=units) + void_rows(8, units=units, **second)
           + again() + again(**second) + [WR.pay(F.link_no(9), F.check_no(777), 70, cpt="11102", posted=D(2026, 5, 4), payer=CIGNA, **KK),
                                          late(D(2026, 5, 8))], [ar(8, current=0), ar(9, current=0)])
    w.run(TODAY)
    f = next(f for f in w.items("signal = 'SECONDARY_NOT_BILLED'") if f["procedure_code"] == "99213")
    assert (f["work_state"], f["state_rule"], f["ema_link"]) == ("done", "second_payer_paid", F.link_no(9)), f
    x = story.explain(w.conn, f["finding_id"], today=TODAY)
    assert "Paid by Cigna: EMA shows $70.00 from it" in x["verdict"]["sentence"], x["verdict"]["sentence"]
    assert "took this charge off" not in x["verdict"]["sentence"], x["verdict"]["sentence"]


def test_G1_the_drawer_names_the_voided_claim_as_what_it_is(w, monkeypatch):
    """The drawer shows EMA's other claim for the patient, date and code beside the item, never counted: here the claim EMA
    voided. Before, it was called 'the surgery center's facility claim', in the row and in a note."""
    fid = followed(w, monkeypatch)
    w.run(TODAY)
    x = story.explain(w.conn, fid, today=TODAY)
    tw = [r for r in x["story"]["rows"] if "twin" in r["tags"]]
    assert len(tw) == 1 and tw[0]["counted"] is False and "EMA voided" in tw[0]["text"], tw
    said = " ".join([x["verdict"]["sentence"], *x["story"]["notes"], *[str(r["text"]) for r in x["story"]["rows"]]])
    assert "surgery center" not in said and "EMA voided" in x["story"]["twin"]["note"], said


# --------------------------------------------------------- the review of N1 (G2): the patient's payment on such a claim
def tie(w) -> list[tuple]:
    """How EMA's lines of the visit's 99213 hold the patient's money: (claim, tie, what the patient paid, open)."""
    return [(lk - 90_000_000, *r) for lk, *r in w.conn.execute(
        "SELECT link, pat_join, pat_paid_joined, balance FROM ema_lines WHERE svc = ? AND cpt = '99213' ORDER BY link", (S,))]


@pytest.mark.parametrize("cents", [3000, 1000])
@pytest.mark.parametrize("posted,units,ar_names", [(D(2026, 4, 10), -1.0, True), (D(2026, 5, 2), -1.0, True), (D(2026, 4, 10), 1.0, True),
                                                   (D(2026, 5, 2), -1.0, False)],
                         ids=["before_the_void", "after_the_new_entry", "the_unit_left", "no_ar_row_names_the_new_claim"])
def test_G2_what_the_patient_paid_comes_off_the_share_on_the_claim_entered_again(w, posted, units, ar_names, cents):
    """EMA voided claim 8 and entered it again as claim 9; the patient paid the $30 coinsurance, or $10 of it, before the
    void or after the new entry, posted with no claim number as EMA posts a patient's payment. The voided claim counted
    beside the new one, so the payment was tied to neither: Work now asked Cigna for the whole $30, and the audit counted
    $30 as listed. It is claim 9's: nothing is left to bill, or $20, in the list, the drawer and the audit, as on a claim
    never voided."""
    first_payer(w, 8)
    w.load(ema_claim(8) + [late(D(2026, 4, 15))], [ar(8)])
    w.run("2026-05-01")
    fid, left = item(w)["finding_id"], 3000 - cents
    w.load(ema_claim(8) + void_rows(8, units=units) + again() + [patient_paid(8, cents, posted=posted), late(D(2026, 5, 8))],
           [ar(8, current=0)] + ([ar(9, current=left / 100)] if ar_names else []))
    w.run(TODAY)
    assert tie(w) == [(8, None, 0, 0), (9, "one", cents, left)], tie(w)
    got, _ = w.audit(TODAY)
    if not left:
        assert w.snb() == [] and gone_rule(w, fid) == "detect:snb_patient_paid", w.snb()       # as on a claim never voided
        assert got == EMPTY, got
        return
    f = item(w)
    assert (f["finding_id"], f["work_state"], f["shortfall_cents"], f["expected_cents"], f["ema_link"]) == (
        fid, "work_now", left, left, F.link_no(9)), f
    assert got["gap"] == [] and [x[3] for x in got["listed"]] == [left], got
    for lg in (None, w.lg) if w.kind == "file" else (None,):
        x = story.explain(w.conn, fid, ledger=lg, today=TODAY)
        b = x["story"]["balance"]
        assert (b["charge_cents"], b["insurer_paid_cents"], b["patient_paid_cents"], b["contractual_cents"], b["open_cents"],
                b["reconciles"]) == (15000, 9000, cents, 3000, left, True), b["text"]
        assert x["next_step"]["expected_cents"] == left and "Bill Cigna for $20.00" in steps_of(x), steps_of(x)


def steps_of(x: dict) -> str:
    return " ".join([x["next_step"]["action"], *x["next_step"]["steps"]])


def test_G2_a_store_summarized_before_is_made_again_once(w):
    """On release: a store whose lines an older build summarized (the payment tied to neither claim) and whose ledger has
    not changed is summarized again at the next refresh, so the share is right at once; then not again."""
    first_payer(w, 8)
    w.load(ema_claim(8) + void_rows(8) + again() + [patient_paid(8, 3000), late(D(2026, 5, 8))], [ar(8, current=0), ar(9, current=0)])
    for rule in ("3", "4"):         # this branch's build before, and the released one
        w.conn.execute("UPDATE ema_lines SET pat_join = 'several', pat_paid_joined = 0, balance = CASE WHEN link = ? THEN 3000 ELSE 0 END "
                       "WHERE cpt = '99213' AND svc = ?", (F.link_no(9), S))
        w.conn.execute("UPDATE meta SET value = ? WHERE key = 'ema:keep_rule'", (rule,))
        w.conn.commit()
        assert el.refresh(w.s, w.lg, parts="auto", log=WR.Log())["part_a"]
        assert tie(w) == [(8, None, 0, 0), (9, "one", 3000, 0)], tie(w)
        assert not el.refresh(w.s, w.lg, parts="auto", log=WR.Log())["part_a"]
    w.run(TODAY)
    assert w.snb() == [] and w.audit(TODAY)[0] == EMPTY


# ------------------------------------- the review of N1 (L1): who pays, read from the claim that stands on one bill
@pytest.mark.parametrize("ar_names", [True, False])
@pytest.mark.parametrize("case", ["added", "taken_off", "changed"])
def test_L1_the_second_payer_is_read_from_the_claim_that_stands(w, case, ar_names):
    """The practice voided claim 8 and entered it again as claim 9 to correct the second payer: Cigna put on file, taken
    off, or a supplement carrier in its place. With no A/R row for claim 9 both claims pair with bill 8, and the audit read
    the second payer from the voided one: a share detection rightly lists was not counted, one nobody owes was a $30 gap,
    and the carrier's year read as Cigna's 90 days. It reads the claim that stands, as detection does."""
    was, now = {"added": ("None", CIGNA), "taken_off": (CIGNA, "None"), "changed": (CIGNA, SUP)}[case]
    first_payer(w, 8)
    w.load(ema_claim(8, second=was) + void_rows(8, secondary=was) + again(second=now) + [late(D(2026, 5, 8))],
           [ar(8, second=was, current=0)] + ([ar(9, second=now)] if ar_names else []))
    bills = {lk: b for lk, b in w.conn.execute("SELECT link, bill FROM ema_lines WHERE svc = ?", (S,))}
    assert ar_names or bills == {F.link_no(8): F.bill_id(8), F.link_no(9): F.bill_id(8)}, bills
    w.run(TODAY)
    got, _ = w.audit(TODAY)
    if case == "taken_off":
        assert w.snb() == [] and got == EMPTY, (w.snb(), got)
        return
    f = item(w)
    assert (f["work_state"], f["shortfall_cents"], f["ema_link"]) == ("work_now", 3000, F.link_no(9)), f
    assert got["gap"] == [] and [x[3] for x in got["listed"]] == [3000], got
    assert w.deadlines() == [f["appeal_deadline"]] == ["2026-05-31" if case == "added" else "2027-03-02"]


@pytest.mark.parametrize("ar_names", [True, False])
@pytest.mark.parametrize("paid", [0, 30])
def test_L1_a_second_payers_answer_on_the_voided_claim_reads_the_same_on_one_bill(w, paid, ar_names):
    """Cigna's posting on claim 8 before the void, with or without an A/R row for claim 9. Its $0 answer went with the void:
    the new claim was never billed to it, so the $30 is listed and counted (before, on one bill, the audit read the share
    as answered). Its payment still there is the share paid: nothing is listed or counted."""
    first_payer(w, 8)
    old = [WR.pay(F.link_no(8), "PAPER-9", paid, posted=D(2026, 4, 10), payer=CIGNA, **KK)]
    if not paid:
        old += [WR.adj(F.link_no(8), "CO-96", 30, posted=D(2026, 4, 10), payer=CIGNA, **KK),
                WR.adj(F.link_no(8), "CO-96", -30, posted=D(2026, 4, 20), payer=CIGNA, **KK)]
    w.load(ema_claim(8) + old + void_rows(8) + again() + [late(D(2026, 5, 8))], [ar(8, current=0)] + ([ar(9)] if ar_names else []))
    w.run(TODAY)
    got, _ = w.audit(TODAY)
    want = [] if paid else [3000]
    assert ([x[4] for x in w.snb()], got["gap"], [x[3] for x in got["listed"]]) == (want, [], want), (w.snb(), got)
