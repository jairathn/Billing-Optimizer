"""
Money on the table, plan step 3c (plans/HANDOFF.md): the weekly self-audit's money rules for credits, takebacks and
payment fees (every dollar of the payments' own adjustments, the PLB segments, in a named bucket), and its four known
holes: a line with no usual payment on file is counted with its charge instead of a 40% guess; a check EMA posted only in
part; the four denial codes it left out (246 stays out, 209 goes to the second payer, 24 and 29 are judged); and the
windows it shares with detection (a line past its window is counted, never dropped).

Invented data only: made-up claim ids, payers, vendors and amounts (tests/test_selfcheck.py's builders). Every rule test runs
on the server's file store, the compact store of the serverless host and that store's image opened again.
"""
from __future__ import annotations

import datetime as dt
import gzip
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import ema_reports as er  # noqa: E402
from remitwatch import selfcheck as sc  # noqa: E402
from tests import ema_fixtures as F  # noqa: E402
from tests.limits import confirm_filing  # noqa: E402
from tests.test_selfcheck import CAN_SERIALIZE, TODAY, Kind, add_item, ema_line, payment, remit  # noqa: E402

REAL_AUDIT_DUE = sc.audit_due          # taken before the Vercel box fixture turns the audit off
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SVC = "2026-09-20"
TC = dict(payer_name="TESTCARE HEALTH", payer_id="TC001", cfi="CI")      # the invented payer's plan facts (remit's defaults)
# a row of lines past their window with none that no usual payment sizes (those are counted with their charge)
NO_UNSIZED_PAST = {"unsized_n": 0, "unsized_charge_cents": 0, "recent_unsized_n": 0, "recent_unsized_charge_cents": 0}
LONG_AFTER = "2030-01-01"           # a day past every window: what a limit nobody confirmed leaves open has ended too (usual_limit)


@pytest.fixture(autouse=True)
def _env(monkeypatch):
    monkeypatch.setattr(er, "CLAIM_HOST_SUFFIX", F.HOST_SUFFIX)
    monkeypatch.setenv("REMITWATCH_MODE", "server")
    for k in ("VERCEL", "VERCEL_ENV", "REMITWATCH_EMA_REPORTS", "REMITWATCH_EMA_PAYER_ALIASES", "REMITWATCH_EMA_LEDGER",
              "REMITWATCH_TODAY", "REMITWATCH_MEMORY_BUDGET_MB", "REMITWATCH_MAX_SECONDS", "REMITWATCH_CYCLE_BUDGET_SECONDS",
              "REMITWATCH_STALE_DAYS", "REMITWATCH_AUDIT_WASTED_ITEMS", "REMITWATCH_STATE_DIR", "DROPBOX_APP_KEY",
              "DROPBOX_APP_SECRET", "DROPBOX_REFRESH_TOKEN", "SMTP_HOST", "REPORT_TO", "ALERT_WEBHOOK_URL", "TRIZETTO_SFTP_USER",
              "SRFAX_ACCESS_ID", "CRON_SECRET"):
        monkeypatch.delenv(k, raising=False)
    sc._GROUPS.clear()


@pytest.fixture(params=["file", "compact", "image"])
def kind(request, tmp_path):
    if request.param == "image" and not CAN_SERIALIZE:
        pytest.skip("this SQLite build cannot serialize a store image")
    k = Kind(request.param, tmp_path)
    yield k
    k.store.close()


# ------------------------------------------------------------------------------------------------------------ the world
def usual(c, code: str = "99213", payer: str = "TESTCARE HEALTH", payer_id: str = "TC001", n: int = 4, paid: float = 90,
          charge: float = 150, start: int = 400) -> None:
    """The payer's usual amount for a code: n paid one-unit lines, before Production's span."""
    for i in range(n):
        remit(c, "2026-02-05", f"ZZ00T{start + i:04d}C001", [(code, charge, paid, [("CO", "45", charge - paid)], "2026-02-01")],
              payer=payer, payer_id=payer_id)


def denial(c, n: int, svc: str = SVC, paid_on: str = "2026-10-01", charge: float = 150, code: str = "99213", carc: str = "197",
           payer: str = "TESTCARE HEALTH", payer_id: str = "TC001") -> str:
    """A line the payer denied outright (CO-<carc>)."""
    return remit(c, paid_on, f"ZZ00T{n:04d}C001", [(code, charge, 0, [("CO", carc, charge)], svc)], payer=payer, payer_id=payer_id)[0]


def tk_of(c, line_key: str) -> str:
    return c.execute("SELECT transaction_key FROM lines WHERE line_key = ?", (line_key,)).fetchone()[0]


def ema_check(c, check: str, first: str, last: str, trace_key: str | None = None, cents: int = 0) -> None:
    """A check EMA posted (its Production report): its first and last posting, and the 835 payment it was matched to."""
    c.execute("INSERT INTO ema_checks (check_no, payer, first_posted, last_posted, trace_key, ins_paid) VALUES (?,?,?,?,?,?)",
              (check, "Testcare Health", first, last, trace_key, cents))
    c.commit()


def check(c, paid_on: str, bills: list[tuple], payer: str = "TESTCARE HEALTH") -> str:
    """One remittance (one check) that pays several bills: (bill, date of service, code, dollars) each, one claim per bill.
    Returns its transaction key."""
    first = bills[0]
    lk = remit(c, paid_on, first[0] + "C001", [(first[2], 150, first[3], [], first[1])], payer=payer)[0]
    tk = tk_of(c, lk)
    trace = c.execute("SELECT trace_number FROM transactions WHERE transaction_key = ?", (tk,)).fetchone()[0]
    for j, (bill, dos, code, paid) in enumerate(bills[1:], 1):
        ck, cents = f"{tk}-C{j}", int(round(paid * 100))
        c.execute("""INSERT INTO claims (claim_key, transaction_key, patient_control_number, claim_status_code, charge_cents, paid_cents,
                     claim_filing_indicator, payer_name, payer_id, payment_date, trace_number, statement_from, statement_to)
                     VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""", (ck, tk, bill + "C001", "1", 15000, cents, "CI", payer, "TC001", paid_on, trace,
                                                            dos, dos))
        c.execute("""INSERT INTO lines (line_key, claim_key, transaction_key, procedure_code, charge_cents, paid_cents, allowed_cents,
                     paid_units, service_date, patient_control_number, claim_status_code, payer_name, payer_id, payment_date)
                     VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (f"{ck}-L0", ck, tk, code, 15000, cents, cents, 1, dos, bill + "C001", "1",
                                                                payer, "TC001", paid_on))
    c.commit()
    return tk


def plb(c, tk: str, code: str, reference: str, cents: int, payer: str, day: str) -> None:
    """One adjustment of a whole payment (an 835 PLB segment): positive is money the payer kept from the check."""
    c.execute("""INSERT INTO plb (transaction_key, reason_code, reference, amount_cents, payer_name, payment_date)
                 VALUES (?,?,?,?,?,?)""", (tk, code, reference, cents, payer, day))
    c.commit()


def sent(c, pcn: str, day: str, payer: str = "CIGNA", freq: str = "1") -> None:
    """An 837 the practice sent on `day` (BHT, the day the file was made) for this claim id."""
    from remitwatch import x12_837
    x12_837.ensure_schema(c)
    n = c.execute("SELECT COUNT(*) FROM claims_837").fetchone()[0]
    c.execute("""INSERT INTO claims_837 (claim_837_key, patient_control_number, bht_created, frequency_code, payer_name, payer_id,
                 filing_indicator) VALUES (?,?,?,?,?,?,?)""", (f"K837-{n}", pcn, day, freq, payer, "P" + payer[:4], "CI"))
    c.commit()


def credit(c, link: int, balances: list[int], kind: str = "commercial", group: str = "Testcare Health", as_of: str = "2026-11-20",
           svc: str = "2026-06-02") -> None:
    """An EMA claim whose lines hold these balances (cents: below zero, more was paid than owed)."""
    for i, bal in enumerate(balances):
        ema_line(c, link, svc=svc, cpt=("99213", "99212", "11102")[i], bill=f"ZZ00T{link:04d}", payer_group=group, payer_kind=kind,
                 charges=15000, ins_charges=15000, ins_paid=15000 - bal, balance=bal, as_of=as_of, status_class="paid")


def audit(c, today: str = TODAY, why: str = "weekly") -> dict:
    return sc.self_audit(c, today=today, force=True, why=why)


def gaps(c, row: str | None = None, lst: str = "gap") -> list[dict]:
    return sc.audit_lists(c, lst, row=row, limit=10_000)


def named(c, a: dict) -> list[tuple]:
    """Every place audit `a` names money, so a test can say that a share is named once: each line, (its list, its category,
    its cents), and each figure a row counts apart (selfcheck.NOTE_FIGURES), (the row, the figure, how many, their cents or,
    with none, their charge). Left out: the payments too recent or too old to check (they name no share), and the two parts
    of the next payers' $0 answers (the whole is there)."""
    out = [(lst, x["category"], x["cents"]) for lst in ("gap", "listed", "held", "unseen", "past_window") for x in gaps(c, lst=lst)]
    for row, r in a["rows"].items():
        for f in (x[:-2] for x in sc.NOTE_FIGURES if x.endswith("_n")):
            if r.get(f"{f}_n") and f not in ("unchecked", "second_zero_held", "second_zero_past"):
                out.append((row, f, r[f"{f}_n"], r.get(f"{f}_cents") or r.get(f"{f}_charge_cents") or 0))
    return out


def plus(day: str, n: int) -> str:
    return (dt.date.fromisoformat(day) + dt.timedelta(days=n)).isoformat()


# ============================================================================== 1. credits (money owed back)
def test_a_credit_with_no_item_is_owed_back_beside_the_money_on_the_table(kind):
    """An EMA claim whose lines hold $45 more than they were owed (one line at -$45, one at $0) and no item: a credits gap of
    $45, money owed back (never in the money on the table); Medicare's credit is due back 60 days after the report that
    shows it (42 CFR 401.305), another payer's has no deadline."""
    c = kind.conn
    credit(c, 501, [-4500, 0])
    credit(c, 505, [-2000], kind="medicare", group="Medicare KY (CGS J15)")
    kind.reopen()
    a = audit(kind.conn)
    r = a["rows"]["credits"]
    assert (r["kind"], r["has_rule"], r["gap_n"], r["gap_cents"], r["listed_n"]) == ("owed_back", True, 2, 6500, 0)
    assert a["totals"]["on_table_cents"] == 0 and a["totals"]["beside"]["owed_back_cents"] == 6500
    assert (a["gaps_n"], a["gaps_cents"]) == (0, 0)                        # money to recover only
    assert (a["gaps_owed_back_n"], a["gaps_owed_back_cents"]) == (2, 6500)
    got = {g["key"]: (g["category"], g["cents"], g["deadline"]) for g in gaps(kind.conn, "credits")}
    assert got == {"credit|501": ("credit_owed_back", 4500, None), "credit|505": ("credit_owed_back", 2000, "2027-01-19")}


def test_a_credit_another_line_absorbs_is_nothing_and_an_item_lists_or_a_person_decides_the_rest(kind):
    c = kind.conn
    credit(c, 502, [-4500, 4500])                   # absorbed by the claim's other line: a posting, not money owed back
    credit(c, 503, [-4500])
    add_item(c, "F-cred-listed", signal="CREDIT_BALANCE", category="refund", ema_link=503, patient_control_number="ZZ00T0503",
             service_date="2026-06-02", procedure_code="99213")
    credit(c, 504, [-3000])
    add_item(c, "F-cred-decided", signal="CREDIT_BALANCE", category="refund", ema_link=504, patient_control_number="ZZ00T0504",
             service_date="2026-06-02", procedure_code="99213", status="dismissed", work_state="accepted")
    credit(c, 506, [-1000])
    add_item(c, "F-cred-auto", signal="CREDIT_BALANCE", category="refund", ema_link=506, patient_control_number="ZZ00T0506",
             service_date="2026-06-02", procedure_code="99213", status="resolved", work_state="done", auto_note="Refunded")
    kind.reopen()
    a = audit(kind.conn)
    r = a["rows"]["credits"]
    assert (r["listed_n"], r["listed_cents"], r["held_n"], r["held_cents"], r["gap_n"], r["gap_cents"]) == (1, 4500, 1, 3000, 1, 1000)
    assert [x["finding_id"] for x in gaps(kind.conn, "credits", "listed")] == ["F-cred-listed"]
    assert [x["finding_id"] for x in gaps(kind.conn, "credits", "held")] == ["F-cred-decided"]
    # a credit only RemitWatch set aside by itself is a gap, named with that item (its key is no service: never split)
    g = gaps(kind.conn, "credits")
    assert [(x["key"], x["finding_id"]) for x in g] == [("credit|506", "F-cred-auto")]
    assert not [x for x in gaps(kind.conn) if x["key"].startswith("credit|502")]


# ============================================================================== 2. takebacks
def _paid_then_taken(c, n: int = 21, taken_on: str = "2026-05-01", svc: str = "2026-03-02") -> str:
    """$90 paid on Mar 10, taken back in full (a reversal, claim status 22) on `taken_on`."""
    lk = remit(c, "2026-03-10", f"ZZ00T{n:04d}C001", [("99213", 150, 90, [("CO", "45", 60)], svc)])[0]
    remit(c, taken_on, f"ZZ00T{n:04d}C001", [("99213", -150, -90, [("CO", "45", -60)], svc)], status="22")
    return lk


def test_a_payment_taken_back_and_never_paid_again_is_a_takeback_gap(kind):
    c = kind.conn
    _paid_then_taken(c)
    kind.reopen()
    a = audit(kind.conn, "2026-06-01")
    r = a["rows"]["takebacks"]
    assert (r["kind"], r["has_rule"], r["gap_n"], r["gap_cents"]) == ("collect", True, 1, 9000)
    assert a["totals"]["on_table_cents"] == 9000 and (a["gaps_n"], a["gaps_cents"]) == (1, 9000)
    g = gaps(kind.conn, "takebacks")
    deadline = sc._appeal_end("Testcare Health", "other", "2026-05-01", "2026-03-02", **TC, paid=True)
    assert [(x["key"], x["category"], x["cents"], x["deadline"]) for x in g] == [
        ("ZZ00T0021|2026-03-02|99213", "taken_back_in_window", 9000, deadline)]


@pytest.mark.parametrize("then", ["paid_again", "paid_again_lower", "duplicate_returned"])
def test_a_takeback_paid_again_or_a_duplicate_returned_is_nothing(kind, then):
    """Paid again (in full, or at $60 of the $90 taken: at least half of the largest payment, the spec's SETTLED_SHARE), or
    a duplicate payment returned: nothing to collect back. Whether $60 was the right amount is the short-payment rule's."""
    c = kind.conn
    if then in ("paid_again", "paid_again_lower"):
        _paid_then_taken(c)
        paid = 90 if then == "paid_again" else 60
        remit(c, "2026-05-20", "ZZ00T0021C002", [("99213", 150, paid, [("CO", "45", 150 - paid)], "2026-03-02")])
    else:                                           # paid twice, and the payer took the second payment back
        remit(c, "2026-03-12", "ZZ00T0021C001", [("99213", 150, 90, [("CO", "45", 60)], "2026-03-02")])
        _paid_then_taken(c)
    kind.reopen()
    a = audit(kind.conn, "2026-06-01")
    r = a["rows"]["takebacks"]
    assert r["gap_n"] == r["listed_n"] == r["held_n"] == 0 and not a.get("past_window", {}).get("takebacks")


def test_a_takeback_paid_again_in_part_is_the_part_still_short(kind):
    """$90 paid, taken back, then $30 paid again: what the payments left ($30) does not reach half of the largest one, so
    the line stands, at what the payments leave short of it ($60), never the whole $90 taken."""
    c = kind.conn
    _paid_then_taken(c)
    remit(c, "2026-05-20", "ZZ00T0021C002", [("99213", 150, 30, [("CO", "45", 120)], "2026-03-02")])
    kind.reopen()
    audit(kind.conn, "2026-06-01")
    assert [(x["key"], x["cents"]) for x in gaps(kind.conn, "takebacks")] == [("ZZ00T0021|2026-03-02|99213", 6000)]


def test_a_takeback_item_lists_the_takeback(kind):
    c = kind.conn
    lk = _paid_then_taken(c)
    add_item(c, "F-tb", signal="TAKEBACK", category="fees", line_key=lk, patient_control_number="ZZ00T0021C001",
             service_date="2026-03-02", procedure_code="99213", payment_date="2026-05-01")
    kind.reopen()
    r = audit(kind.conn, "2026-06-01")["rows"]["takebacks"]
    assert (r["listed_n"], r["listed_cents"], r["gap_n"]) == (1, 9000, 0)


def test_a_takeback_past_its_window_is_counted_past_the_window(kind):
    c = kind.conn
    _paid_then_taken(c)
    kind.reopen()
    deadline = sc._appeal_end("Testcare Health", "other", "2026-05-01", "2026-03-02", today=LONG_AFTER, **TC, paid=True)
    assert deadline == "2027-05-01"                  # a year from the takeback: nobody has confirmed this payer's own (usual_limit)
    a = audit(kind.conn, plus(deadline, 10))
    assert a["rows"]["takebacks"]["gap_n"] == 0
    assert a["past_window"]["takebacks"] == {"n": 1, "cents": 9000, "recent_n": 1, "recent_cents": 9000, **NO_UNSIZED_PAST}


OTHER = dict(payer="OTHERPLAN HEALTH", payer_id="OP001")


@pytest.mark.parametrize("case,gap", [
    ("same_payer_at_its_usual", None),       # $90 was an overpayment: paid again at the payer's usual $40
    ("same_payer_under_half", 2500),         # paid again $15 of a usual $40: $25 short of its usual, never $75 of the $90
    ("right_primary_at_its_usual", None),    # coordination of benefits: the right primary paid its usual $35
    ("right_primary_token", 3200),           # the right primary paid $3 of its usual $35: $32 short
    ("secondary_after_the_primary", None),   # the right primary paid its usual, then the first payer paid $5 as second
    ("no_usual_for_the_new_payer", 6000),    # paid again $30 by a payer with no usual on file: judged by the $90 payment
    ("not_paid_again", 9000),                # nothing paid since: the $90 taken (a line of two units pays twice the usual)
    ("short_first_paid_over_half", None),    # the $90 taken was short of a usual $120: $50 again is half of it, settled
    ("short_first_paid_under_half", 7000),   # $20 again of that $90: $70 short of the payment, never the usual's $100
])
def test_a_takeback_paid_again_is_judged_by_the_paying_payers_usual_amount(kind, case, gap):
    """$90 paid and taken back on May 1. Once a payer has paid the service as primary since, the service is worth that
    payer's usual amount for the code, not the payment taken back: a repayment of half of it or more settles the line,
    and a smaller one leaves the usual amount short, never the first payment (detection's underpayment item measures the
    same). A second payer's payment after the right primary's is never the primary's price. With no usual amount on file
    for the payer that paid again, the largest payment stands in for it, as before; with nothing paid since, the payment
    taken back stands too (the payment before the takeback is no repayment, and a line of two units is paid twice the
    usual amount of one). A usual amount above the payment taken back never raises the bar: the takeback is judged by
    that payment, and what the repayment leaves short of the usual amount is a short payment's to count."""
    c = kind.conn
    _paid_then_taken(c)
    if case.startswith("same_payer"):
        usual(c, n=4, paid=40)
        remit(c, "2026-05-01", "ZZ00T0021C001", [("99213", 150, 40 if case.endswith("usual") else 15,
                                                  [("CO", "45", 110 if case.endswith("usual") else 135)], "2026-03-02")])
    elif case.startswith("right_primary") or case == "secondary_after_the_primary":
        usual(c, n=4, paid=35, start=410, **OTHER)
        usual(c, n=4, paid=90, start=420)
        paid = 3 if case.endswith("token") else 35
        remit(c, "2026-05-20", "ZZ00T0021C001", [("99213", 150, paid, [("CO", "45", 150 - paid)], "2026-03-02")], **OTHER)
        if case == "secondary_after_the_primary":
            remit(c, "2026-05-25", "ZZ00T0021C001", [("99213", 150, 5, [("CO", "45", 110)], "2026-03-02")], status="2")
    elif case == "not_paid_again":
        usual(c, n=4, paid=40)
    elif case.startswith("short_first"):
        usual(c, n=4, paid=120)
        again = 50 if case.endswith("over_half") else 20
        remit(c, "2026-05-20", "ZZ00T0021C001", [("99213", 150, again, [("CO", "45", 150 - again)], "2026-03-02")])
    else:
        remit(c, "2026-05-20", "ZZ00T0021C001", [("99213", 150, 30, [("CO", "45", 120)], "2026-03-02")], **OTHER)
    kind.reopen()
    a = audit(kind.conn, "2026-06-01")
    got = [(x["key"], x["cents"]) for x in gaps(kind.conn, "takebacks")]
    assert got == ([] if gap is None else [("ZZ00T0021|2026-03-02|99213", gap)])
    assert a["rows"]["takebacks"]["listed_n"] == a["rows"]["takebacks"]["held_n"] == 0


def test_a_takeback_paid_again_short_of_the_rate_is_one_line_of_money(kind):
    """$90 paid, taken back on May 1, and paid again $30 by the same payer, whose rate for the code is $90 on twenty lines.
    The takeback rule finds $60 not paid again, and the short-payment rule finds the repayment $60 short of the rate: the
    same dollars of the same payer on one service. The money table counts them once, as a takeback (the first rule of
    CATEGORY_ORDER), never $120."""
    c = kind.conn
    usual(c, n=20, paid=90)
    _paid_then_taken(c)
    remit(c, "2026-05-20", "ZZ00T0021C001", [("99213", 150, 30, [("CO", "45", 120)], "2026-03-02")])
    kind.reopen()
    a = audit(kind.conn, "2026-06-01")
    tb, sp = a["rows"]["takebacks"], a["rows"]["short_payments"]
    assert (tb["gap_n"], tb["gap_cents"], sp["gap_n"], sp["gap_cents"]) == (1, 6000, 0, 0)
    assert [(x["key"], x["cents"]) for x in gaps(kind.conn)] == [("ZZ00T0021|2026-03-02|99213", 6000)]
    assert a["totals"]["on_table_cents"] == 6000


@pytest.mark.parametrize("listed", [False, True])
def test_two_takebacks_of_one_payment_are_one_payments_worth(kind, listed):
    """$90 paid and taken back twice, on two remittances of their own (the second takes back a payment no 835 on file
    carries): the service is worth one payment, $90, whether it is a gap or listed by the takeback's item, never $180."""
    c = kind.conn
    lk = _paid_then_taken(c)
    remit(c, "2026-05-03", "ZZ00T0021C001", [("99213", -150, -90, [("CO", "45", -60)], "2026-03-02")], status="22")
    if listed:
        add_item(c, "F-tb2", signal="TAKEBACK", category="fees", line_key=lk, patient_control_number="ZZ00T0021C001",
                 service_date="2026-03-02", procedure_code="99213", payment_date="2026-05-03")
    kind.reopen()
    r = audit(kind.conn, "2026-06-01")["rows"]["takebacks"]
    assert (r["listed_n"], r["listed_cents"], r["gap_n"], r["gap_cents"]) == ((1, 9000, 0, 0) if listed else (0, 0, 1, 9000))


@pytest.mark.parametrize("code", ["G2211", "99024"])
def test_a_g2211_or_post_op_visit_taken_back_is_not_chased_and_is_counted_apart(kind, code):
    """Detection never chases a takeback of G2211 or of a post-op visit (99024): the audit counts it apart, in the takebacks
    row's note, never as money on the table."""
    c = kind.conn
    remit(c, "2026-03-10", "ZZ00T0021C001", [(code, 30, 16, [("CO", "45", 14)], "2026-03-02")])
    remit(c, "2026-05-01", "ZZ00T0021C001", [(code, -30, -16, [("CO", "45", -14)], "2026-03-02")], status="22")
    kind.reopen()
    a = audit(kind.conn, "2026-06-01")
    r = a["rows"]["takebacks"]
    assert r["gap_n"] == r["listed_n"] == r["held_n"] == 0 and not a.get("past_window", {}).get("takebacks")
    assert (r["not_chased_n"], r["not_chased_cents"]) == (1, 1600)
    words = " ".join(next(x for x in sc.money_table(kind.conn, "2026-06-01")["latest"]["rows"] if x["key"] == "takebacks")["notes"])
    assert "$16 of G2211 or 99024 taken back on 1 line" in words, words


def _ema_takeback(c, then: str) -> None:
    """EMA's postings of the service _paid_then_taken builds ($90 paid Mar 10, taken back May 1), as its Production report
    gives them: the 835's payment and takeback (in_835), and what `then` adds."""
    ema_line(c, 7021, svc="2026-03-02", cpt="99213", bill="ZZ00T0021", ins_paid=0, balance=15000)
    payment(c, 7021, "2026-03-12", 9000, svc="2026-03-02", check="880000021", in_835=1)
    payment(c, 7021, "2026-05-03", -9000, svc="2026-03-02", check="880000022", in_835=1)
    if then == "paid_off_feed":
        payment(c, 7021, "2026-05-20", 9000, svc="2026-03-02", check="880000023")
    elif then == "part_off_feed":
        payment(c, 7021, "2026-05-20", 3000, svc="2026-03-02", check="880000023")
    elif then == "posted_before":
        payment(c, 7021, "2026-04-02", 9000, svc="2026-03-02", check="880000023")
    elif then == "taken_again_off_feed":
        payment(c, 7021, "2026-05-20", 9000, svc="2026-03-02", check="880000023")
        payment(c, 7021, "2026-05-28", -9000, svc="2026-03-02", check="880000024")
    elif then == "taken_again_in_835":
        payment(c, 7021, "2026-05-20", 9000, svc="2026-03-02", check="880000023")
        remit(c, "2026-05-27", "ZZ00T0021C001", [("99213", -150, -90, [("CO", "45", -60)], "2026-03-02")], status="22")
    elif then == "an_835s_check":
        payment(c, 7021, "2026-05-20", 9000, svc="2026-03-02", check="880000023", in_835=1)
    elif then == "loosely_an_835s":
        payment(c, 7021, "2026-05-20", 9000, svc="2026-03-02", check="880000023")
        c.execute("INSERT INTO ema_checks (check_no, payer, match) VALUES (?,?,?)", ("880000023", "Testcare Health", "loose"))
        c.commit()
    elif then == "another_line":
        payment(c, 7021, "2026-05-20", 9000, svc="2026-03-02", cpt="11102", check="880000023")


@pytest.mark.parametrize("then,gap", [
    ("paid_off_feed", None), ("part_off_feed", 6000), ("posted_before", 9000), ("taken_again_off_feed", 9000),
    ("taken_again_in_835", 9000), ("an_835s_check", 9000), ("loosely_an_835s", 9000), ("another_line", 9000)])
def test_a_takeback_ema_shows_paid_again_off_the_835s_counts_what_came_back(kind, then, gap):
    """$90 taken back on May 1, and EMA posted $90 from a payer on May 20 on a check no 835 on file carries (a paper check):
    paid again, nothing to collect back, on the proof the takeback's own state rule closes it on (repaid_after_takeback).
    $30 of it leaves $60 short. An off-feed posting before the takeback is the payment it took; one taken back again (off
    the feed, or by a second reversal in an 835) brings nothing back; a posting of an 835's check (in_835, or a check the
    ledger matched loosely) is that 835's own money, never counted twice; a posting to another line is that line's."""
    c = kind.conn
    _paid_then_taken(c)
    _ema_takeback(c, then)
    kind.reopen()
    a = audit(kind.conn, "2026-06-01")
    got = [(x["key"], x["cents"]) for x in gaps(kind.conn, "takebacks")]
    assert got == ([] if gap is None else [("ZZ00T0021|2026-03-02|99213", gap)])
    assert a["rows"]["takebacks"]["listed_n"] == a["rows"]["takebacks"]["held_n"] == 0
    assert not a["rows"]["takebacks"].get("to_patient_n")


def _taken_to_patient(c, case: str) -> None:
    """$90 paid Mar 10 and taken back May 1 (_paid_then_taken; a coinsurance of $10 on the payment in the `coins` cases),
    then the payer's new answer on the takeback day, paying nothing."""
    if case.startswith("coins"):
        remit(c, "2026-03-10", "ZZ00T0021C001", [("99213", 150, 80, [("CO", "45", 60), ("PR", "2", 10)], "2026-03-02")])
        remit(c, "2026-05-01", "ZZ00T0021C001", [("99213", -150, -80, [("CO", "45", -60), ("PR", "2", -10)], "2026-03-02")],
              status="22")
    else:
        _paid_then_taken(c)
    new = {"all": (0, [("CO", "45", 60), ("PR", "1", 90)]), "part": (0, [("CO", "45", 120), ("PR", "1", 30)]),
           "coins_all": (0, [("CO", "45", 60), ("PR", "1", 90)]), "other_payer": (0, [("CO", "45", 60), ("PR", "1", 90)]),
           "other_payer_as_second": (0, [("CO", "45", 60), ("PR", "1", 90)]),
           "coins_repaid_part": (30, [("CO", "45", 120)])}.get(case)
    if new:
        other = dict(payer="OTHERPLAN HEALTH", payer_id="OP001") if case.startswith("other_payer") else {}
        remit(c, "2026-05-01", "ZZ00T0021C002", [("99213", 150, new[0], new[1], "2026-03-02")],
              status="2" if case == "other_payer_as_second" else "1", **other)


@pytest.mark.parametrize("case,gap", [("all", None), ("part", 6000), ("coins_all", None), ("coins_only", 8000),
                                      ("coins_repaid_part", 5000), ("other_payer", None), ("other_payer_as_second", 9000)])
def test_a_takeback_the_payer_moved_to_the_patients_share_is_the_patients(kind, case, gap):
    """$90 paid and taken back on May 1, and the payer's new answer that day pays nothing and puts $90 on the patient's
    deductible (PR-1): the patient's to pay, never the payer's money on the table, counted apart in the takebacks row's note.
    Putting $30 there (the rest CO-45) leaves $60 short: counted at $60. A payment that carried a $10 coinsurance has it
    netted by its reversal's own -$10, so a new answer putting $90 on the patient moves $80, the whole payment; the reversal
    alone moves nothing (its -$10 is no money to anyone), so a new answer paying $30 leaves $50 short, never $60. Another
    payer that answered as the first payer since the payment (claim status 1) was the right payer billed, and its answer is
    the work, as detection reads it (no TAKEBACK beside it): its deductible is the patient's too (the fourth review of
    takebacks-2, its note; this case counted the $90 before). Another payer's answer as the second payer (claim status 2)
    is no such answer: the takeback stands."""
    c = kind.conn
    _taken_to_patient(c, case)
    kind.reopen()
    a = audit(kind.conn, "2026-06-01")
    got = [(x["key"], x["cents"]) for x in gaps(kind.conn, "takebacks")]
    assert got == ([] if gap is None else [("ZZ00T0021|2026-03-02|99213", gap)])
    r = a["rows"]["takebacks"]
    words = " ".join(next(x for x in sc.money_table(kind.conn, "2026-06-01")["latest"]["rows"] if x["key"] == "takebacks")["notes"])
    if gap is None:
        whole = case in ("all", "other_payer")
        assert (r["to_patient_n"], r["to_patient_cents"]) == (1, 9000 if whole else 8000)
        assert r["listed_n"] == r["held_n"] == r["gap_n"] == 0
        assert f"${90 if whole else 80} taken back on 1 line that the payer's new answer put on the patient" in words, words
        assert "not counted" in words
    else:
        assert not r.get("to_patient_n") and "put on the patient" not in words


def test_a_takeback_moved_to_the_patient_past_its_window_is_not_counted_apart(kind):
    c = kind.conn
    _taken_to_patient(c, "all")
    kind.reopen()
    deadline = sc._appeal_end("Testcare Health", "other", "2026-05-01", "2026-03-02", today=LONG_AFTER, **TC, paid=True)
    assert deadline == "2027-05-01"                  # a year from the takeback: nobody has confirmed this payer's own (usual_limit)
    a = audit(kind.conn, plus(deadline, 10))
    r = a["rows"]["takebacks"]
    assert not r.get("to_patient_n") and r["gap_n"] == 0 and not a.get("past_window", {}).get("takebacks")


# ============================================================================== 3. payment fees and the PLB account
def _fees_world(c) -> str:
    lk = remit(c, "2026-04-10", "ZZ00T0031C001", [("99213", 150, 90, [("CO", "45", 60)], "2026-04-01")], payer="VENDORLY PAYMENTS",
               payer_id="VP001")[0]
    tk = tk_of(c, lk)
    for code, ref, cents in (("AH", "ORIGINATION FEE", 1250), ("CS", "VENDORLY TRANSACTION FEE", 200), ("WO", "OVERPAYMENT RECOVERY", 3000),
                             ("FB", "FORWARDING BALANCE", -2000), ("L6", "INTEREST", -115), ("CS", "ADJUSTMENT", 500),
                             ("ZZ", "UNKNOWN", 700)):
        plb(c, tk, code, ref, cents, "VENDORLY PAYMENTS", "2026-04-10")
    return tk


def test_payment_fees_with_no_item_are_withheld_beside_the_money_on_the_table_and_every_plb_dollar_is_named(kind):
    """A payment vendor's fees on April's checks ($12.50 origination, $2 transaction): one line for the payer and month,
    money withheld (said beside the figure, never in it, recoverable $0); every dollar of the checks' own adjustments is in
    one named bucket, and a reason no bucket names ("ZZ", $7) is said with its dollars, never silent."""
    c = kind.conn
    _fees_world(c)
    kind.reopen()
    a = audit(kind.conn)
    r = a["rows"]["fees"]
    assert (r["kind"], r["has_rule"], r["gap_n"], r["gap_cents"]) == ("withheld", True, 1, 1450)
    assert a["totals"]["on_table_cents"] == 0 and a["totals"]["beside"]["withheld_cents"] == 1450
    assert (a["gaps_n"], a["gaps_withheld_n"], a["gaps_withheld_cents"]) == (0, 1, 1450)
    assert [(g["key"], g["category"], g["cents"], g["deadline"]) for g in gaps(kind.conn, "fees")] == [
        ("fee|VENDORLY PAYMENTS|2026-04", "fee_withheld", 1450, None)]
    p = a["plb"]
    assert {k: p[k] for k in ("fee_cents", "recouped_cents", "returned_cents", "interest_cents", "adjustment_cents", "other_cents")} == {
        "fee_cents": 1450, "recouped_cents": 3000, "returned_cents": -2000, "interest_cents": -115, "adjustment_cents": 500,
        "other_cents": 700}
    assert p["other_by_reason"] == {"ZZ": 700} and p["total_cents"] == 3535 == sum(
        x[0] for x in kind.conn.execute("SELECT amount_cents FROM plb"))
    t = sc.money_table(kind.conn, TODAY)
    rows = {x["key"]: x for x in t["latest"]["rows"]}
    fee_words, tb_words = " ".join(rows["fees"]["notes"]), " ".join(rows["takebacks"]["notes"])
    assert "$7" in fee_words and "ZZ" in fee_words and "$7" in tb_words
    assert "$30" in tb_words and "not judged claim by claim" in tb_words          # the recoupments of whole payments
    assert "Not counted as money on the table" in " ".join(t["words"]["lines"])


def test_a_fee_item_for_that_payer_and_month_lists_the_fees_on_the_owners_line(kind):
    c = kind.conn
    _fees_world(c)
    add_item(c, "F-fee", signal="FEE_SKIM", category="fees", actionable="opt_out", payer_name="VENDORLY PAYMENTS",
             payer_group="Vendorly Payments", payment_date="2026-04-10", patient_control_number=None, service_date=None,
             procedure_code=None)
    kind.reopen()
    r = audit(kind.conn)["rows"]["fees"]
    assert (r["listed_n"], r["listed_cents"], r["listed_owner_n"], r["gap_n"]) == (1, 1450, 1, 0)


def test_a_plb_reason_of_any_other_shape_is_counted_without_its_text(kind):
    """Every dollar of the payments' own adjustments is named, by a reason code's own shape only: text read from a file
    where a two-character code belongs (an invented name here) is counted as a reason that could not be read, and never
    reaches meta, the summary or the page's words (the privacy rules: meta carries counts, dollars and codes)."""
    c = kind.conn
    lk = remit(c, "2026-04-10", "ZZ00T0032C001", [("99213", 150, 90, [("CO", "45", 60)], "2026-04-01")])[0]
    tk = tk_of(c, lk)
    plb(c, tk, "ZZ", "UNKNOWN", 700, "TESTCARE HEALTH", "2026-04-10")
    plb(c, tk, "Zorvexa Quillmarrow", "X", 300, "TESTCARE HEALTH", "2026-04-10")
    kind.reopen()
    a = audit(kind.conn)
    assert (a["plb"]["other_cents"], a["plb"]["other_by_reason"]) == (1000, {"ZZ": 700, "?": 300})
    t = sc.money_table(kind.conn, TODAY)
    blob = json.dumps(sc.meta_get(kind.conn, sc.K_AUDIT)) + json.dumps(t)
    assert "QUILLMARROW" not in blob.upper() and "ZORVEXA" not in blob.upper()
    words = " ".join(next(x for x in t["latest"]["rows"] if x["key"] == "fees")["notes"])
    assert "reason ZZ $7" in words and "a reason that could not be read $3" in words, words


# ============================================================================== 4. hole 1: no 40% guess
def _two_paid_11102(c) -> None:
    for i in range(2):                              # two paid lines: too few for a usual amount (three at least)
        remit(c, "2026-02-05", f"ZZ00T{410 + i:04d}C001", [("11102", 200, 90, [("CO", "45", 110)], "2026-02-01")])


def test_a_denial_with_no_usual_payment_is_counted_with_its_charge_never_a_guess(kind):
    """The payer has paid 11102 only twice: no usual amount. Its CO-197 denial of a $200 charge was a gap of $80 (40% of
    the charge); now it is a line with no usual payment on file: in the lines, its $200 charge said apart, $0 in the
    dollars, never shown as $0 owed."""
    c = kind.conn
    _two_paid_11102(c)
    denial(c, 41, code="11102", charge=200)
    kind.reopen()
    a = audit(kind.conn)
    d = a["rows"]["denials"]
    assert (d["gap_n"], d["gap_cents"], d["unsized_n"], d["unsized_charge_cents"]) == (1, 0, 1, 20000)
    assert a["totals"]["on_table_cents"] == 0 and a["totals"]["unsized_n"] == 1
    assert (a["gaps_n"], a["gaps_cents"], a["gaps_unsized_n"], a["gaps_unsized_charge_cents"]) == (1, 0, 1, 20000)
    g = gaps(kind.conn, "denials")
    assert [(x["cents"], x["sized"], x["charge_cents"]) for x in g] == [(0, 0, 20000)]
    words = " ".join(sc.money_table(kind.conn, TODAY)["words"]["lines"])
    assert "no usual payment on file" in words and "$200 charged" in words


def test_a_denial_with_a_usual_payment_is_sized_by_it(kind):
    c = kind.conn
    usual(c, code="11102", paid=90, charge=200, n=3)
    denial(c, 41, code="11102", charge=200)
    kind.reopen()
    audit(kind.conn)
    assert [(x["cents"], x["sized"], x["charge_cents"]) for x in gaps(kind.conn, "denials")] == [(9000, 1, 20000)]


def test_a_part_paid_denial_with_no_usual_payment_is_counted_apart(kind):
    c = kind.conn
    _two_paid_11102(c)
    denial(c, 41, code="11102", charge=200)
    # $5 came in later, from a second payer (its answers never make a usual amount: that is the primary's paid lines)
    remit(c, "2026-10-20", "ZZ00T0041C002", [("11102", 200, 5, [("OA", "23", 195)], SVC)], status="2")
    kind.reopen()
    a = audit(kind.conn)
    d = a["rows"]["denials"]
    assert d["gap_n"] == 0 and (d["part_paid_n"], d["part_paid_charge_cents"]) == (1, 20000)
    assert "part paid" in " ".join(sc.money_table(kind.conn, TODAY)["words"]["lines"])


def test_never_answered_lines_are_sized_by_the_usual_payment_or_counted_with_their_charge(kind):
    """The owner's choice 2 (default): a claim never answered is worth the payer's usual payment, with EMA's amount said
    beside it; with no usual payment on file it is counted with its charge, never in the dollars."""
    c = kind.conn
    usual(c)                                        # 99213: $90
    ema_line(c, 601, svc="2026-09-01", cpt="99213", bill="ZZ00T0061", balance=15000, first_charge_posted="2026-09-02")
    ema_line(c, 602, svc="2026-09-01", cpt="99215", bill="ZZ00T0062", charges=25000, ins_charges=25000, balance=25000,
             first_charge_posted="2026-09-02")
    kind.reopen()
    a = audit(kind.conn)
    got = {g["key"]: (g["cents"], g["sized"], g["charge_cents"]) for g in gaps(kind.conn, "never_answered")}
    assert got == {"ZZ00T0061|2026-09-01|99213": (9000, 1, 15000), "ZZ00T0062|2026-09-01|99215": (0, 0, 25000)}
    n = a["rows"]["never_answered"]
    assert (n["gap_n"], n["gap_cents"], n["unsized_n"], n["unsized_charge_cents"]) == (2, 9000, 1, 25000)


# ============================================================================== 5. hole 2: a check EMA posted in part
SVC2 = "2026-08-20"


def _partial(c, *, paid_on: str = "2026-09-01") -> str:
    """One check pays bill 51 $90 and bill 52 $60; EMA matched the check and posted bill 51's $90, and bill 52 shows $0."""
    ema_check(c, "CHK-0", "2026-06-01", "2026-06-01")          # Production's first posting
    tk = check(c, paid_on, [("ZZ00T0051", SVC2, "99213", 90), ("ZZ00T0052", SVC2, "99212", 60)])
    ema_check(c, "CHK-T", "2026-09-05", "2026-10-20", trace_key=tk)
    ema_line(c, 551, svc=SVC2, cpt="99213", bill="ZZ00T0051", ins_paid=9000, balance=0, status_class="paid",
             first_charge_posted="2026-08-21")
    ema_line(c, 552, svc=SVC2, cpt="99212", bill="ZZ00T0052", charges=8000, ins_charges=8000, balance=8000,
             first_charge_posted="2026-08-21")
    return tk


AFTER = "2026-11-19"                               # 30 days after EMA's newest posting (Oct 20)


def test_a_check_ema_posted_in_part_leaves_the_rest_posted_short(kind):
    c = kind.conn
    _partial(c)
    kind.reopen()
    a = audit(kind.conn, AFTER)
    g = [(x["key"], x["category"], x["reason"], x["cents"]) for x in gaps(kind.conn, "not_posted")]
    assert g == [("ZZ00T0052|2026-08-20|99212", "era_payment_not_posted", "posted_short", 6000)]
    assert a["rows"]["not_posted"]["gap_cents"] == 6000


@pytest.mark.parametrize("then", ["posted_on_another_line", "reversed_later", "too_recent"])
def test_a_check_posted_in_full_reversed_or_too_recent_is_never_posted_short(kind, then):
    c = kind.conn
    if then == "too_recent":
        _partial(c, paid_on="2026-10-10")           # inside the 21 days before EMA's newest posting: not checked yet
    else:
        _partial(c)
    if then == "posted_on_another_line":
        ema_line(c, 553, svc=SVC2, cpt="99211", bill="ZZ00T0052", ins_paid=6000, balance=0, status_class="paid")
    if then == "reversed_later":
        remit(c, "2026-11-10", "ZZ00T0052C001", [("99212", -150, -60, [], SVC2)], status="22")
    kind.reopen()
    a = audit(kind.conn, AFTER)
    assert not [x for x in gaps(kind.conn, "not_posted") if x["reason"] == "posted_short"], gaps(kind.conn, "not_posted")
    assert a["rows"]["not_posted"]["gap_n"] == 0


def test_a_bill_on_a_check_ema_never_posted_and_one_it_posted_in_full_is_only_the_unposted_line(kind):
    """Bill 58: one check EMA posted in full pays its 99213 ($60), another EMA never posted pays its 99212 ($40). The
    unposted check is a line of its own ($40, check_not_posted); the check EMA posted is checked without it, so nothing is
    posted short (never the same dollars twice)."""
    c = kind.conn
    ema_check(c, "CHK-0", "2026-06-01", "2026-06-01")
    posted = check(c, "2026-09-01", [("ZZ00T0058", SVC2, "99213", 60)])
    ema_check(c, "CHK-P", "2026-09-05", "2026-10-20", trace_key=posted)
    check(c, "2026-09-02", [("ZZ00T0058", SVC2, "99212", 40)])
    ema_line(c, 558, svc=SVC2, cpt="99213", bill="ZZ00T0058", ins_paid=6000, balance=0, status_class="paid")
    ema_line(c, 559, svc=SVC2, cpt="99212", bill="ZZ00T0058", charges=8000, ins_charges=8000, balance=8000)
    kind.reopen()
    audit(kind.conn, AFTER)
    got = [(x["key"], x["reason"], x["cents"]) for x in gaps(kind.conn, "not_posted")]
    assert got == [("ZZ00T0058|2026-08-20|99212", "check_not_posted", 4000)], got


def test_a_service_paid_twice_with_ema_holding_one_payment_is_counted_apart_not_a_gap(kind):
    c = kind.conn
    ema_check(c, "CHK-0", "2026-06-01", "2026-06-01")
    tk1 = check(c, "2026-09-01", [("ZZ00T0054", SVC2, "99213", 90)])
    tk2 = check(c, "2026-09-08", [("ZZ00T0054", SVC2, "99213", 90)])
    ema_check(c, "CHK-1", "2026-09-05", "2026-09-05", trace_key=tk1)
    ema_check(c, "CHK-2", "2026-09-12", "2026-10-20", trace_key=tk2)
    ema_line(c, 554, svc=SVC2, cpt="99213", bill="ZZ00T0054", ins_paid=9000, balance=0, status_class="paid")
    check(c, "2026-09-01", [("ZZ00T0056", SVC2, "99213", 90)])         # a bill EMA has no lines for (its check unmatched)
    tk3 = check(c, "2026-09-02", [("ZZ00T0057", SVC2, "99213", 70)])
    ema_check(c, "CHK-3", "2026-09-06", "2026-09-06", trace_key=tk3)
    kind.reopen()
    a = audit(kind.conn, AFTER)
    p = a["rows"]["not_posted"]
    assert not [x for x in gaps(kind.conn, "not_posted") if x["key"].startswith("ZZ00T0054")]
    assert (p["paid_twice_n"], p["paid_twice_cents"]) == (1, 9000)
    assert (p["nolines_n"], p["nolines_cents"]) == (1, 7000)            # bill 57: paid on a check EMA posted, no EMA lines


def test_the_new_rules_read_only_their_candidates_lines(kind):
    """The compact store keeps few indexes, and a lookup for every line of the store is a pass over its biggest table in the
    serverless tidy run: the check EMA posted in part reads only its candidate bills' claims (by the claim-id index) and
    their lines, and the CO-209 money only the lines that carry it (each by its key), on every store kind. Each query's
    first loop is its own short list; every table after it is reached by an index."""
    c = kind.conn
    _partial(c)
    _cost_share_to_second(c, "AETNA")
    kind.reopen()
    facts = sc._Facts(kind.conn, TODAY)
    try:
        kind.conn.execute("CREATE TEMP TABLE sc_pb (bill TEXT PRIMARY KEY)")
        for sql in (sc.PARTIAL_LINES_SQL, sc.COST_SHARE_209_SQL):
            plan = [r[3] for r in kind.conn.execute("EXPLAIN QUERY PLAN " + sql, (sc.SERVICE_FROM,))]
            assert plan[0].startswith("SCAN p") and not [s for s in plan[1:] if s.startswith("SCAN")], plan
    finally:
        kind.conn.execute("DROP TABLE IF EXISTS temp.sc_pb")
        facts.close()


# ============================================================================== 6. hole 3: the four codes left out
def test_a_reporting_code_denial_is_never_money(kind):
    c = kind.conn
    denial(c, 71, code="G8417", charge=0.01, carc="246")
    kind.reopen()
    a = audit(kind.conn)
    assert not gaps(kind.conn) and a["rows"]["denials"]["gap_n"] == 0


def _cost_share_to_second(c, second: str | None) -> None:
    """The primary paid $90 and put $30 on OA-209 (the patient cannot be billed; it may go to a next payer); EMA names
    the second payer, wrote the rest off (balance $0), and no other payer answered."""
    remit(c, "2026-09-25", "ZZ00T0072C001", [("99213", 150, 90, [("CO", "45", 30), ("OA", "209", 30)], "2026-09-15")])
    ema_line(c, 572, svc="2026-09-15", cpt="99213", bill="ZZ00T0072", secondary_payer=second, ins_paid=9000, balance=0,
             last_ins_paid="2026-09-28", status_class="paid", first_charge_posted="2026-09-16")
    payment(c, 572, "2026-09-28", 9000, svc="2026-09-15", cpt="99213")


def test_money_the_payer_says_the_patient_cannot_be_billed_goes_to_a_second_payer_on_file(kind):
    c = kind.conn
    _cost_share_to_second(c, "AETNA")
    kind.reopen()
    audit(kind.conn)
    g = [(x["key"], x["category"], x["reason"], x["cents"]) for x in gaps(kind.conn, "second_payer")]
    assert g == [("ZZ00T0072|2026-09-15|99213", "secondary_not_billed", "209_to_second_payer", 3000)]


def test_money_for_a_next_payer_is_never_a_denial(kind):
    """CO-209 on a line paid $0 (the patient cannot be billed for it; it may go to a next payer) stays out of the denials:
    the second-payer rule counts 209 money once the first payer paid something. A control: nothing before and after."""
    c = kind.conn
    usual(c)
    denial(c, 75, carc="209")
    kind.reopen()
    a = audit(kind.conn)
    assert not gaps(kind.conn) and a["rows"]["denials"]["gap_n"] == 0


@pytest.mark.parametrize("second", ["KENTUCKY MEDICAID", None])
def test_209_money_with_a_medicaid_second_payer_or_none_is_nothing(kind, second):
    c = kind.conn
    _cost_share_to_second(c, second)
    kind.reopen()
    audit(kind.conn)
    assert not gaps(kind.conn, "second_payer")


def test_a_capitation_denial_is_a_denial_unless_the_owners_policy_accepts_its_pattern(kind):
    """The owner's choice 4 (default, a to-do): CO-24 counts as a denial at the usual amount; the owner accepts the
    pattern on the Write-off policy page to hold it."""
    c = kind.conn
    usual(c)
    denial(c, 73, carc="24")
    kind.reopen()
    a = audit(kind.conn)
    assert [(x["reason"], x["cents"]) for x in gaps(kind.conn, "denials")] == [("24", 9000)]
    sc.meta_set(kind.conn, "ema:writeoff_policy", {"Testcare Health|99213||CO-24": {"decision": "accept", "by": "owner"}})
    kind.conn.commit()
    b = audit(kind.conn, why="by hand")
    d = b["rows"]["denials"]
    assert (d["gap_n"], d["held_n"], d["held_cents"]) == (0, 1, 9000) and a["rows"]["denials"]["gap_n"] == 1


def _timely(c, *, own: str | None, earlier: bool, payer: str = "CIGNA", freq: str = "1") -> None:
    """Cigna (90 days to file) denied a Feb 2 service CO-29 on Sep 1; the bill's 837 (to `payer`, of frequency `freq`) went
    out on `own`; with `earlier`, another bill's 837 of Jan 15 shows the store's 837s reach back before the service."""
    usual(c, payer="CIGNA", payer_id="CG001")
    denial(c, 74, svc="2026-02-02", paid_on="2026-09-01", carc="29", payer="CIGNA", payer_id="CG001")
    if earlier:
        sent(c, "ZZ00T0099C001", "2026-01-15")
    if own:
        sent(c, "ZZ00T0074C001", own, payer=payer, freq=freq)


def test_a_timely_filing_denial_with_a_timely_send_on_file_is_a_denial(kind):
    c = kind.conn
    _timely(c, own="2026-02-05", earlier=True)
    kind.reopen()
    a = audit(kind.conn)
    g = gaps(kind.conn, "denials")
    assert [(x["key"], x["category"], x["cents"]) for x in g] == [("ZZ00T0074|2026-02-02|99213", "denial_in_window", 9000)]
    assert g[0]["reason"].startswith("29") and "2026-02-05" in g[0]["reason"]          # the proof's date kept with it
    assert a["rows"]["denials"]["filed_late_n"] == 0


@pytest.mark.parametrize("own, earlier, payer, freq", [("2026-06-01", True, "CIGNA", "1"), ("2026-02-05", False, "CIGNA", "1"),
                                                     ("2026-02-05", True, "AETNA", "1"), ("2026-02-05", True, "CIGNA", "8")],
                         ids=["sent_late", "no_837_before_the_service", "sent_to_another_payer", "only_a_void"])
def test_a_timely_filing_denial_with_no_proof_of_a_timely_send_is_counted_as_filed_late(kind, own, earlier, payer, freq):
    """The owner's choice 5 (default): the first 837 after the 90 days, a store whose 837s begin after the service (nothing
    is proven), a send in time to another payer group only, or only a void in time: lost, said with its count and usual
    dollars, never on the table and never a gap."""
    c = kind.conn
    _timely(c, own=own, earlier=earlier, payer=payer, freq=freq)
    kind.reopen()
    a = audit(kind.conn)
    d = a["rows"]["denials"]
    assert not gaps(kind.conn, "denials") and (d["filed_late_n"], d["filed_late_cents"]) == (1, 9000)
    assert a["totals"]["on_table_cents"] == 0
    assert "filed late" in " ".join(sc.money_table(kind.conn, TODAY)["words"]["lines"])


def _written_off(c, link: int, svc: str, posted: str, code: str = "29", cls: str = "timely", group: str = "Cigna",
                 payer: str = "CIGNA", status_class: str = "paid") -> None:
    """An EMA line whose denial (CO-<code>) EMA wrote off by its posting rule on the payer's first answer, `posted`."""
    ema_line(c, link, svc=svc, cpt="99213", bill=f"ZZ00T{link:04d}", payer_group=group, payer_kind="commercial", nonroutine=15000,
             noncontractual=15000, balance=0, denial_first_posted=posted, first_charge_posted=svc, status_class=status_class)
    c.execute("""INSERT INTO ema_line_reasons (link, svc, cpt, grp, code, reason_class, payer, contractual, noncontractual, rows,
                 first_posted, last_posted) VALUES (?, ?, '99213', 'CO', ?, ?, ?, 0, 15000, 1, ?, ?)""",
              (link, svc, code, cls, payer, posted, posted))
    c.commit()


def test_an_automatic_write_off_for_timely_filing_is_judged_by_the_same_proof(kind):
    """EMA wrote off two CO-29 denials of Feb 2 services: bill 81's 837 to Cigna went out in time (a line, sized by the
    usual payment with EMA's $150 beside it: the owner's choice 2); bill 82's went out after Cigna's 90 days (filed late,
    counted apart, never a gap)."""
    c = kind.conn
    usual(c, payer="CIGNA", payer_id="CG001")
    _written_off(c, 581, "2026-02-02", "2026-09-01")
    _written_off(c, 582, "2026-02-02", "2026-09-01")
    sent(c, "ZZ00T0099C001", "2026-01-15")
    sent(c, "ZZ00T0581C001", "2026-02-05")
    sent(c, "ZZ00T0582C001", "2026-06-01")
    kind.reopen()
    a = audit(kind.conn)
    g = [(x["key"], x["category"], x["cents"], x["charge_cents"]) for x in gaps(kind.conn, "denials")]
    assert g == [("ZZ00T0581|2026-02-02|99213", "auto_written_off_appealable", 9000, 15000)]
    d = a["rows"]["denials"]
    assert (d["filed_late_n"], d["filed_late_cents"]) == (1, 9000)


def test_a_service_inside_another_rules_window_is_that_line_never_also_past_a_window(kind):
    """One service, two rules: the payer's 835 denial of Mar 20 is past its window, but EMA posted the denial (and wrote it
    off) only lately, so its automatic write-off can still be appealed: the service is that line, never also counted past
    its window."""
    c = kind.conn
    usual(c)
    denial(c, 91, svc="2026-03-02", paid_on="2026-03-20")
    deadline = sc._appeal_end("Testcare Health", "other", "2026-03-20", "2026-03-02", **TC, carc="197", paid=False)
    day = plus(deadline, 10)
    _written_off(c, 91, "2026-03-02", plus(deadline, -5), code="197", cls="auth", group="Testcare Health", payer="TESTCARE HEALTH",
                 status_class="denied")
    kind.reopen()
    a = audit(kind.conn, day)
    assert [(x["key"], x["category"]) for x in gaps(kind.conn, "denials")] == [
        ("ZZ00T0091|2026-03-02|99213", "auto_written_off_appealable")]
    assert a["past_window"] == {} and a["totals"]["past_window"]["n"] == 0


# ============================================================================== 7. hole 4: past its window, counted
def test_a_denial_past_its_window_is_counted_past_the_window_never_dropped(kind):
    c = kind.conn
    usual(c)
    denial(c, 91, svc="2026-03-02", paid_on="2026-03-20")
    denial(c, 92, svc="2025-05-20", paid_on="2025-06-01")              # closed long before: past, not of the last 90 days
    deadline = sc._appeal_end("Testcare Health", "other", "2026-03-20", "2026-03-02", today=LONG_AFTER, **TC, carc="197", paid=False)
    assert deadline == "2027-03-20"                  # a year from the denial: nobody has confirmed this payer's own (usual_limit)
    kind.reopen()
    a = audit(kind.conn, plus(deadline, 10))
    assert a["rows"]["denials"]["gap_n"] == 0 and not gaps(kind.conn, "denials")
    assert a["past_window"]["denials"] == {"n": 2, "cents": 18000, "recent_n": 1, "recent_cents": 9000, **NO_UNSIZED_PAST}
    assert a["totals"]["on_table_cents"] == 0
    past = gaps(kind.conn, lst="past_window")
    assert [(x["key"], x["category"], x["cents"], x["deadline"]) for x in past] == [
        ("ZZ00T0091|2026-03-02|99213", "denial_in_window", 9000, deadline)]
    words = " ".join(sc.money_table(kind.conn, plus(deadline, 10))["words"]["lines"])
    assert "Past its window by RemitWatch's window rules: $180 on 2 lines ($90 closed in the last 90 days)" in words


# ============================================================================== 8. the first audit with the new rules
def test_the_first_audit_with_the_new_rules_names_them_and_the_gaps_stay_money_to_recover(kind):
    c = kind.conn
    usual(c)
    audit(c, "2026-11-15")
    # that audit was made by the build before these rules (version 1)
    s = json.loads(c.execute("SELECT summary FROM selfcheck_audits").fetchone()[0])
    s["audit_version"] = "1"
    c.execute("UPDATE selfcheck_audits SET summary = ?", (json.dumps(s),))
    c.commit()
    denial(c, 1)
    _paid_then_taken(c, taken_on="2026-08-01")
    credit(c, 501, [-4500])
    _fees_world(c)
    kind.reopen()
    c = kind.conn
    a = audit(c)
    assert a["audit_version"] == sc.AUDIT_VERSION and a["new_rules"] is True and a["alert"]
    # the new gaps' figures mean what gaps_n and gaps_cents mean (money to recover: the denial and the takeback); every new
    # gap of any kind raises the alert (decision 9) and is counted in it, the credit and the fees by kind beside them
    assert (a["gaps_n"], a["gaps_cents"]) == (2, 18000)
    assert (a["new_gaps_n"], a["new_gaps_cents"], a["new_big_gaps"]) == (2, 18000, 4)
    by = a["new_gaps_by_kind"]
    assert by["collect"]["n"] == 2 and by["owed_back"] == {"n": 1, "cents": 4500, "unsized_n": 0, "unsized_charge_cents": 0}
    alert = next(x for x in sc.alert_candidates(c, today=TODAY) if x["kind"] == "AUDIT_GAPS")
    assert (alert["n"], alert["cents"]) == (4, 18000)
    title = alert["title"]
    assert "2 new lines with money to recover" in title and "$180" in title
    assert "1 credit to refund or fix" in title and "$45" in title and "payment fees" in title and "$15" in title
    assert "first audit with its new rules" in title
    # every version's new rules since the one it is counted against: 2's and 3's
    assert "takebacks, credits" in title and "claims denied as a whole" in title, title
    assert "—" not in title and "_" not in title
    nxt = audit(c, "2026-11-29")
    assert nxt["new_rules"] is False and nxt["new_gaps_n"] == nxt["new_big_gaps"] == 0


def test_the_first_audit_after_the_verification_rules_names_only_them(kind):
    """An audit by version 2's rules, then this build's: the new lines are named as counted for the first time by the
    rules of version 3 (a whole claim's denial among them) and later, never by version 2's."""
    c = kind.conn
    usual(c)
    audit(c, "2026-11-15")
    s = json.loads(c.execute("SELECT summary FROM selfcheck_audits").fetchone()[0])
    s["audit_version"] = "2"
    c.execute("UPDATE selfcheck_audits SET summary = ?", (json.dumps(s),))
    c.commit()
    remit(c, "2026-10-01", "ZZ00T0951C001", [("99213", 150, 0, [("CO", "197", 150)], SVC)], status="4")
    kind.reopen()
    c = kind.conn
    a = audit(c)
    assert a["new_rules"] is True and a["rules_since"] == "2" and a["new_gaps_n"] == 1
    title = next(x for x in sc.alert_candidates(c, today=TODAY) if x["kind"] == "AUDIT_GAPS")["title"]
    assert "claims denied as a whole" in title and "takebacks, credits" not in title, title


def test_the_first_audit_with_the_rate_read_beside_the_patients_share_names_only_it(kind):
    """An audit by version 3's rules, then this build's. A payer that repeats the payment as the amount allowed beside a
    copay: twenty visits paid $60 beside $30 (allowed $90), and one allowed $60. Version 3 read the payer's rate as $60 and
    never counted that visit; read beside the patient's share the rate is $90 and the visit is $30 short: a line counted
    for the first time, named with version 4's rule only."""
    c = kind.conn
    usual(c)
    audit(c, "2026-05-20")
    s = json.loads(c.execute("SELECT summary FROM selfcheck_audits").fetchone()[0])
    s["audit_version"] = "3"
    c.execute("UPDATE selfcheck_audits SET summary = ?", (json.dumps(s),))
    c.commit()
    for i in range(20):
        _paid_line(c, 500 + i, 60, [("CO", "45", 60), ("PR", "3", 30)], allowed=60, paid_on="2026-02-05")
    _paid_line(c, 35, 50, [("CO", "45", 90), ("PR", "2", 10)], allowed=50)
    kind.reopen()
    c = kind.conn
    a = audit(c, SP_TODAY)
    assert a["new_rules"] is True and a["rules_since"] == "3" and (a["new_gaps_n"], a["new_gaps_cents"]) == (1, 3000)
    title = next(x for x in sc.alert_candidates(c, today=SP_TODAY) if x["kind"] == "AUDIT_GAPS")["title"]
    assert "allowed beside the patient's share" in title and "claims denied as a whole" not in title, title


def test_the_first_audit_of_release_2s_rules_names_only_them(kind):
    """An audit by version 4's rules (release 1), then this build's: the new line is named as counted for the first time by the
    rules of version 5, in plain words, and by none of the versions before it."""
    c = kind.conn
    usual(c)
    audit(c, "2026-11-15")
    s = json.loads(c.execute("SELECT summary FROM selfcheck_audits").fetchone()[0])
    s["audit_version"] = "4"
    c.execute("UPDATE selfcheck_audits SET summary = ?", (json.dumps(s),))
    c.commit()
    denial(c, 1)
    kind.reopen()
    a = audit(kind.conn)
    assert a["new_rules"] is True and a["rules_since"] == "4" and a["new_gaps_n"] == 1
    title = next(x for x in sc.alert_candidates(kind.conn, today=TODAY) if x["kind"] == "AUDIT_GAPS")["title"]
    assert "first audit with its new rules (takebacks judged by what came back for them" in title, title
    for older in ("takebacks, credits", "claims denied as a whole", "allowed beside the patient's share"):
        assert older not in title, title
    assert "\u2014" not in title and "_" not in title


def test_the_first_audit_of_the_owners_answers_of_22_december_names_only_them(kind):
    """An audit by version 5's rules (release 2), then this build's: the new line is named as counted for the first time by the
    rules of version 6, in plain words, and by none of the versions before it."""
    c = kind.conn
    usual(c)
    audit(c, "2026-11-15")
    s = json.loads(c.execute("SELECT summary FROM selfcheck_audits").fetchone()[0])
    s["audit_version"] = "5"
    c.execute("UPDATE selfcheck_audits SET summary = ?", (json.dumps(s),))
    c.commit()
    denial(c, 1)
    kind.reopen()
    a = audit(kind.conn)
    assert a["new_rules"] is True and a["rules_since"] == "5" and a["new_gaps_n"] == 1
    title = next(x for x in sc.alert_candidates(kind.conn, today=TODAY) if x["kind"] == "AUDIT_GAPS")["title"]
    assert "first audit with its new rules (a payment $1 to $2 below the payer's usual one" in title, title
    for word in ("bundled with another service of the day", "put wholly on the patient (a deductible)", "Kentucky Medicaid took back"):
        assert word in title, title
    for older in ("takebacks, credits", "claims denied as a whole", "allowed beside the patient's share", "takebacks judged by"):
        assert older not in title, title
    assert "\u2014" not in title and "_" not in title


def test_a_new_credit_alone_raises_the_alert_with_no_money_to_recover(kind):
    """Decision 9: any new gap of any kind raises AUDIT_GAPS. A week whose only new gap is a credit owed back: the alert is
    raised and counts it, its money to recover is none, and its words name the credit with its dollars."""
    c = kind.conn
    usual(c)
    audit(c, "2026-11-15")
    credit(c, 501, [-4500])
    kind.reopen()
    a = audit(kind.conn)
    assert a["alert"] and (a["new_gaps_n"], a["new_gaps_cents"], a["new_big_gaps"]) == (0, 0, 1)
    alert = next(x for x in sc.alert_candidates(kind.conn, today=TODAY) if x["kind"] == "AUDIT_GAPS")
    assert (alert["n"], alert["cents"]) == (1, 0)
    assert "1 credit to refund or fix with no item ($45)" in alert["title"] and "($0)" not in alert["title"], alert["title"]


def test_the_data_tab_and_data_health_name_lines_with_no_usual_payment_with_their_charge(kind):
    c = kind.conn
    _two_paid_11102(c)
    denial(c, 41, code="11102", charge=200)
    usual(c)
    denial(c, 1)
    kind.reopen()
    audit(kind.conn)
    line = next(x for x in sc.panel(kind.conn)["lines"] if x.startswith("Self-audit of"))
    assert "1 line with money and no item ($90), and 1 more with no usual payment on file ($200 charged)" in line, line
    dh = next(x for x in sc.data_health(kind.conn, TODAY) if x["key"] == "selfcheck_audit")
    assert "1 more with no usual payment on file ($200 charged)" in dh["title"] and "_" not in dh["detail"], dh


# ============================================================================== 9. the lists and the dashboard's copy
# the self-audit's list table as a build before plan step 3c made it (no sized or charge_cents)
OLD_ITEMS_DDL = """CREATE TABLE selfcheck_audit_items (audit_id TEXT NOT NULL, list TEXT NOT NULL, key TEXT NOT NULL,
                   finding_id TEXT, category TEXT, reason TEXT, payer_group TEXT, service_month TEXT, cents INTEGER,
                   deadline TEXT, new INTEGER, PRIMARY KEY (audit_id, list, key)) WITHOUT ROWID"""


def test_a_store_made_before_the_new_columns_gains_them_and_keeps_each_lines_charge(kind):
    """A store (or Vercel's store image) saved by an older build has the list table without sized and charge_cents: the
    next audit adds them (ensure_tables) and writes its lines with them."""
    c = kind.conn
    c.execute("DROP TABLE IF EXISTS selfcheck_audit_items")
    c.execute(OLD_ITEMS_DDL)
    c.commit()
    _two_paid_11102(c)
    denial(c, 41, code="11102", charge=200)
    kind.reopen()
    audit(kind.conn)
    assert {"sized", "charge_cents"} <= {r[1] for r in kind.conn.execute("PRAGMA table_info(selfcheck_audit_items)")}
    assert [(g["cents"], g["sized"], g["charge_cents"]) for g in gaps(kind.conn, "denials")] == [(0, 0, 20000)]


def test_the_copy_carries_the_new_kinds_and_columns_and_an_older_copy_still_reads(kind, tmp_path):
    from remitwatch import cloud
    c = kind.conn
    credit(c, 501, [-4500])
    _two_paid_11102(c)
    denial(c, 41, code="11102", charge=200)
    kind.reopen()
    c = kind.conn
    audit(c)
    path = str(tmp_path / "serving.sqlite")
    cloud.build_serving(c, path)
    copy = sqlite3.connect(path)
    try:
        assert sc.money_table(copy, TODAY) == sc.money_table(c, TODAY)
        for lst in ("gap", "listed", "held", "unseen", "past_window"):
            assert sc.audit_lists(copy, lst) == sc.audit_lists(c, lst), lst
        assert {g["category"] for g in sc.audit_lists(copy, "gap")} == {"credit_owed_back", "denial_in_window"}
        assert [(g["sized"], g["charge_cents"]) for g in sc.audit_lists(copy, "gap", row="denials")] == [(0, 20000)]
    finally:
        copy.close()
    # 20 makes the copy again for the sized and charge columns (main's 19, the flags, made one without them)
    assert int(cloud.SERVING_BUILD) >= 20
    # a copy an older build made has no sized or charge columns: its lists still read (every line sized, no charge)
    old = sqlite3.connect(str(tmp_path / "old.sqlite"))
    try:
        old.executescript(sc.DDL)                    # every table of an older build's copy, its list table in the old shape
        old.execute("DROP TABLE selfcheck_audit_items")
        old.execute(OLD_ITEMS_DDL)
        old.execute("INSERT INTO meta VALUES (?, ?)", (sc.K_AUDIT, json.dumps({"latest": {"audit_id": "a1", "today": TODAY}})))
        old.execute("INSERT INTO selfcheck_audit_items VALUES ('a1', 'gap', 'k|2026-09-20|99213', NULL, 'denial_in_window', '197', "
                    "'Testcare Health', '2026-09', 9000, NULL, 0)")
        old.commit()
        old.execute("PRAGMA query_only = 1")         # the pages never write to the copy they read
        got = sc.audit_lists(old, "gap")
        assert [(g["cents"], g["sized"], g["charge_cents"]) for g in got] == [(9000, 1, None)]
    finally:
        old.close()


def test_a_credit_and_a_fee_gap_row_opens_with_its_own_label_and_no_service_parts(kind):
    from remitwatch import results
    c = kind.conn
    credit(c, 501, [-4500])
    _fees_world(c)
    kind.reopen()
    c = kind.conn
    audit(c)
    rows = results.list_rows(c, "audit:gap:credits", today=TODAY)["items"]
    assert [(r["label"], r["procedure_code"], r["cents"]) for r in rows] == [("Credits to refund or fix", None, 4500)]
    assert "claim_id" not in rows[0]
    # the EMA claim number (a claim's own number: only with the names switch on), never a bill split from the key
    assert results.list_rows(c, "audit:gap:credits", today=TODAY, show_phi=True)["items"][0]["claim_id"] == "501"
    fees = results.list_rows(c, "audit:gap:fees", today=TODAY, show_phi=True)["items"]
    assert [(r["label"], r["procedure_code"], r.get("claim_id"), r["service_date"]) for r in fees] == [
        ("Payment fees withheld", None, None, "2026-04")]


# ============================================================================== 10. both hosts
def _feed(folder) -> None:
    """835s: clean Anthem visits, one paid and later taken back in full, and a check with a $12.50 origination fee."""
    from tests.test_features import claim, clean_visits, svc
    from tests.test_remitwatch import remit as x12
    os.makedirs(folder, exist_ok=True)
    visits = clean_visits(1, 25, "99214", "223.65", "127.80")
    paid = claim(300, svc("99213", "150.00", "90.00", "90.00", "CAS*CO*45*60.00~", dos="20260902"), dos="20260902")
    back = claim(300, svc("99213", "-150.00", "-90.00", "-90.00", "CAS*CO*45*-60.00~", dos="20260902"), status="22", dos="20260902")
    files = [("r001.RMT", "".join(visits) + paid, "20260910", ""),
             ("r002.RMT", back, "20261015", "PLB*1777777772*20261231*AH:ORIGINATION FEE*12.50~")]
    for n, (name, body, day, adj) in enumerate(files, 1):
        with open(os.path.join(folder, name), "wb") as fh:
            fh.write(x12(body, "100.00", seg_count=99, isa_ctrl=f"{n:09d}", pay_date=day, plb=adj))


def _seed_credit(c) -> None:
    ema_line(c, 901, svc="2026-07-01", cpt="99213", bill="ZZ00T0901", payer_group="Anthem / BCBS", payer_kind="commercial",
             charges=15000, ins_charges=15000, ins_paid=19500, balance=-4500, as_of="2026-11-20", status_class="paid")


def _kinds_counted(rows: dict) -> dict:
    return {k: rows[k]["listed_n"] + rows[k]["gap_n"] + rows[k]["held_n"] for k in ("credits", "takebacks", "fees")}


def _pin_day(monkeypatch, day: str = TODAY) -> None:
    from remitwatch import runtime
    monkeypatch.setattr(runtime, "_utc_now", lambda: dt.datetime.fromisoformat(day + "T17:00:00+00:00"))


def _route_world(c) -> None:
    """A credit, a month's payment fees, a denial past its window (closed in the last 90 days) and a denial with no usual
    payment on file."""
    usual(c)
    credit(c, 501, [-4500])
    _fees_world(c)
    denial(c, 91, svc="2025-10-01", paid_on="2025-10-15")
    _two_paid_11102(c)
    denial(c, 41, code="11102", charge=200)


@pytest.fixture(params=["server", "vercel"])
def host(request, tmp_path, monkeypatch):
    """The web app on each host: the server reads its store, Vercel the dashboard's copy (a page never runs the audit)."""
    from fastapi.testclient import TestClient

    from remitwatch import actions, api, cloud
    from remitwatch.state import LocalState
    k = Kind("file" if request.param == "server" else "compact", tmp_path)
    actions.ensure_fax_tables(k.conn)
    _route_world(k.conn)
    audit(k.conn)
    if request.param == "vercel":
        root = tmp_path / "state"
        cloud.save_serving(LocalState(str(root)), k.conn)
        monkeypatch.setenv("REMITWATCH_MODE", "serverless")
        monkeypatch.setenv("REMITWATCH_STATE_DIR", str(root))
        monkeypatch.setattr(cloud, "SERVING_COPY", cloud.ServingCopy())
    else:
        monkeypatch.setattr(api, "DB_PATH", str(tmp_path / "s.sqlite"))     # where Kind("file") keeps its store
    k.store.close()
    _pin_day(monkeypatch)
    monkeypatch.setattr(api, "SHOW_PHI", False)

    def refuse(*a, **kw):
        raise AssertionError("a page ran the self-audit")
    monkeypatch.setattr(sc, "_cov_all", refuse)
    monkeypatch.setattr(sc, "self_audit", refuse)
    return TestClient(api.app)


def test_the_new_lists_open_on_both_hosts(host):
    """The Data tab's lists of the new kinds and of the lines past their window, and Results' list of a kind, read the
    same on the server's store and on Vercel's copy; a credit's EMA claim number shows only with names on."""
    past = host.get("/api/ops/selfcheck/audit/past_window").json()["items"]
    assert [(x["category"], x["cents"]) for x in past] == [("denial_in_window", 9000)], past
    credits = host.get("/api/ops/selfcheck/audit/gap", params={"row": "credits"}).json()["items"]
    assert [(x["category"], x["cents"]) for x in credits] == [("credit_owed_back", 4500)]
    fees = host.get("/api/ops/selfcheck/audit/gap", params={"row": "fees"}).json()["items"]
    assert [(x["category"], x["cents"]) for x in fees] == [("fee_withheld", 1450)]
    unsized = host.get("/api/ops/selfcheck/audit/gap", params={"row": "denials"}).json()["items"]
    assert [(x["cents"], x["sized"], x["charge_cents"]) for x in unsized] == [(0, 0, 20000)]
    lst = host.get("/api/results/list", params={"key": "audit:gap:credits"}).json()
    assert [(x["label"], x["cents"]) for x in lst["items"]] == [("Credits to refund or fix", 4500)]
    assert "claim_id" not in lst["items"][0]
    rows = {r["key"]: r for r in host.get("/api/results").json()["table"]["latest"]["rows"]}
    assert (rows["credits"]["gap_cents"], rows["fees"]["gap_cents"], rows["denials"]["past"]["recent_n"]) == (4500, 1450, 1)


def test_a_run_that_left_the_self_audit_names_the_last_ones_lines_with_their_charge_never_as_0(kind):
    """Vercel's run that shed the weekly self-audit says what the last one found (cloud.unchecked_note): its lines with no
    usual payment on file by their charge (never "$0"), and the credits and fees beside the money, as the Data tab says."""
    from remitwatch import cloud
    c = kind.conn
    _two_paid_11102(c)
    denial(c, 41, code="11102", charge=200)
    credit(c, 501, [-4500])
    kind.reopen()
    audit(kind.conn)
    note = cloud.unchecked_note(kind.conn, pending=False, waiting_files=False, plan={"level": 3, "skip": ["audit"]}, analysed=None)
    text = note["text"]
    assert ("The last one found 1 line with money to recover and no item, with no usual payment on file ($200 charged). "
            "Beside it, with no item: 1 credit to refund or fix ($45).") in text, text
    assert "($0)" not in text and "|" not in text


def test_the_server_cycle_counts_a_credit_a_takeback_and_a_fee(tmp_path, monkeypatch):
    from remitwatch import pipeline
    from remitwatch.detect import ensure_schema
    from remitwatch.store import Store
    _pin_day(monkeypatch)
    db = str(tmp_path / "data" / "remitwatch.sqlite")
    s = Store(db)
    ensure_schema(s.conn)
    _seed_credit(s.conn)
    s.close()
    _feed(tmp_path / "feed")
    out = pipeline.run_cycle(db, sync=False, local=str(tmp_path / "feed"), email=False, report=False, log=lambda *a: None)
    au = out["self_audit"]
    conn = sqlite3.connect(db)
    try:
        meta = sc.meta_get(conn, sc.K_AUDIT)
        rows = meta["latest"]["rows"]
        assert _kinds_counted(rows) == {"credits": 1, "takebacks": 1, "fees": 1}, {k: rows[k] for k in ("credits", "takebacks", "fees")}
        assert meta["latest"]["audit_version"] == sc.AUDIT_VERSION and meta["latest"]["plb"]["fee_cents"] == 1250
        # privacy: the cycle's own figures and meta hold counts, dollars, codes and row keys only, never a line's key
        for blob in (json.dumps(meta), json.dumps(au)):
            assert "|" not in blob and "ZZ00T0901" not in blob and "credit|" not in blob, blob[:300]
    finally:
        conn.close()


def test_on_vercel_the_tidy_run_counts_them_and_the_copy_carries_them(tmp_path, monkeypatch):
    from remitwatch import cloud
    from remitwatch.state import DropboxState
    from tests.fakes import FakeDropbox
    from tests.test_cloud import DATA, raw_conn
    from tests.test_hook_review import _chain
    monkeypatch.setenv("REMITWATCH_TMP", str(tmp_path / "scratch"))
    monkeypatch.setenv("DROPBOX_ROOT_PATH", f"/{DATA}")
    _pin_day(monkeypatch)
    root = tmp_path / "dbx"
    client = FakeDropbox(str(root))
    state = DropboxState(client, "/RemitWatch-state")
    assert sc.audit_due is REAL_AUDIT_DUE
    store, existed = cloud.load_raw(state)
    assert not existed
    from remitwatch.detect import ensure_schema
    ensure_schema(store.conn)
    _seed_credit(store.conn)
    cloud.save_raw(state, store, lambda *a: None)
    store.close()
    _feed(root / DATA)
    runs = _chain(state, client)
    last = runs[-1]
    assert last["trigger"] == "tidy" and "self_audit" in last, [r.get("trigger") for r in runs]
    conn = raw_conn(state)
    try:
        rows = sc.meta_get(conn, sc.K_AUDIT)["latest"]["rows"]
        assert _kinds_counted(rows) == {"credits": 1, "takebacks": 1, "fees": 1}
        path = tmp_path / "copy.sqlite"
        path.write_bytes(gzip.decompress(state.get(cloud.SERVING)))
        copy = sqlite3.connect(str(path))
        try:
            assert sc.money_table(copy) == sc.money_table(conn)
            for lst in ("gap", "listed", "held"):
                assert sc.audit_lists(copy, lst) == sc.audit_lists(conn, lst), lst
        finally:
            copy.close()
        assert "|" not in json.dumps(last["self_audit"])
    finally:
        conn.close()


# ============================================================================== 11. the pages
PAGE_JS = r"""
const fs = require('fs'), vm = require('vm'), path = require('path');
const dir = process.argv[2], data = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
const read = f => fs.readFileSync(path.join(dir, f), 'utf8');
const html = read('index.html');
const grab = re => { const m = html.match(re); if (!m) throw new Error('not found: ' + re); return m[0]; };
const helpers = [/const money = [^\n]*\n/, /const money2 = [^\n]*\n/, /const esc = [^\n]*\n/, /function qs\([^\n]*\n/].map(grab).join('\n');
const ctx = { console, state: {}, $: () => null, document: { querySelector: () => null, getElementById: () => null }, api: async () => ({}) };
vm.createContext(ctx);
for (const src of [helpers, read('today.js'), read('results.js'), read('ops.js')]) vm.runInContext(src, ctx);
ctx.state.rsData = { table: data.table, labels: { states: {}, closures: {}, work: {}, signals: {} } };
console.log(JSON.stringify({ table: ctx.rsTableHtml(data.table), ops: ctx.opSelfcheckHtml({ checks: [], audit: data.audit, lines: [] }),
  items: ctx.opItemsHtml(data.items, 'x'), timely: ctx.opItemsHtml(data.timely, 'x') }));
"""


@pytest.fixture
def page(tmp_path):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    k = Kind("compact", tmp_path)
    try:
        c = k.conn
        _fees_world(c)
        credit(c, 501, [-4500])
        _two_paid_11102(c)
        denial(c, 41, code="11102", charge=200)
        usual(c)
        denial(c, 91, svc="2025-10-01", paid_on="2025-10-15")
        audit(c)
        data = {"table": sc.money_table(c, TODAY), "audit": sc.meta_get(c, sc.K_AUDIT), "items": gaps(c)}
    finally:
        k.store.close()
    # a timely-filing denial with its proof (a timely 837 on file): its stored reason keeps the send's day
    (tmp_path / "timely").mkdir()
    k = Kind("compact", tmp_path / "timely")
    try:
        _timely(k.conn, own="2026-02-05", earlier=True)
        audit(k.conn)
        data["timely"] = gaps(k.conn)
        assert [g["reason"] for g in data["timely"]] == ["29: sent 2026-02-05"]
    finally:
        k.store.close()
    (tmp_path / "data.json").write_text(json.dumps(data), encoding="utf-8")
    (tmp_path / "page.js").write_text(PAGE_JS, encoding="utf-8")
    res = subprocess.run([node, str(tmp_path / "page.js"), os.path.join(REPO, "remitwatch", "static"), str(tmp_path / "data.json")],
                         capture_output=True, text=True, timeout=60)
    assert res.returncode == 0, res.stderr[-3000:]
    return json.loads(res.stdout)


def test_the_panel_says_each_kinds_own_notes_and_no_row_says_no_money_rule_yet(page):
    html = page["table"]
    assert "no money rule yet" not in html                       # takebacks, credits and fees have their rules now
    assert "its list is counted on Today" in html                # the owner's line has none of its own
    for words in ("not judged claim by claim", "ZZ", "1 line with no usual payment to size it (", "Past its window"):
        assert words in html, words
    assert "—" not in html


def test_the_data_tab_names_the_new_kinds_and_opens_the_lines_past_their_window(page):
    ops = page["ops"]
    # its one line with money to recover has no usual payment on file: named with its charge, never "$0"
    assert "1 line with money to recover and no item, with no usual payment on file ($200 charged)" in ops
    assert "credit to refund or fix" in ops and "payment fees" in ops
    assert 'data-op-audit="past_window"' in ops and "Past its window by RemitWatch&#39;s window rules" in ops
    items = page["items"]
    for words in ("a credit to refund or fix", "payment fees withheld", "no usual payment on file ($200 charged)"):
        assert words in items, words
    assert "_" not in re.sub(r'data-[a-z-]+="[^"]*"|class="[^"]*"', "", items)


def test_the_data_tab_says_a_payers_reason_in_words_and_never_a_lines_own_dates(page):
    """A denial's reason shows as the payer's code in words, and the timely-filing proof as words: the day the 837 went
    out stays in the store (exact dates of one claim are shown nowhere on this tab; Results shows the month)."""
    assert "reason 197" in page["items"]
    timely = page["timely"]
    assert "denied as filed late, with a timely send on file" in timely, timely
    assert not re.search(r"\d{4}-\d{2}-\d{2}", timely), timely


# ============================================================================== 12. denials no line held (the verification of 0b08e9d)
def _denied_lines(c) -> list[tuple]:
    return sorted((x["key"], x["category"], x["cents"]) for lst in ("gap", "listed", "held") for x in gaps(c, lst=lst))


def _whole_claim(c, how: str) -> None:
    """Bill 951's 99213 (usual $90 for this payer) is denied outright, CO-197 (no authorization), and nothing came since. EMA
    shows it denied with its $150 open. The payer said so in one of two usual ways: the claim's status 4 (denied), or status
    1 with the CO-197 written at the claim's level (the line paid $0 with no reason of its own)."""
    usual(c)
    if how == "status_4":
        remit(c, "2026-10-01", "ZZ00T0951C001", [("99213", 150, 0, [("CO", "197", 150)], SVC)], status="4")
    else:
        lk = remit(c, "2026-10-01", "ZZ00T0951C001", [("99213", 150, 0, [], SVC)], status="1")[0]
        ck, tk = c.execute("SELECT claim_key, transaction_key FROM lines WHERE line_key = ?", (lk,)).fetchone()
        c.execute("""INSERT INTO adjustments (transaction_key, claim_key, line_key, level, group_code, reason_code, amount_cents)
                     VALUES (?,?,?,?,?,?,?)""", (tk, ck, None, "claim", "CO", "197", 15000))
        c.commit()
    ema_line(c, 951, svc=SVC, cpt="99213", bill="ZZ00T0951", balance=15000, status_class="denied",
             first_charge_posted="2026-09-21")


@pytest.mark.parametrize("how", ["status_4", "claim_level_reason"])
def test_a_whole_claim_denial_is_money_to_collect(kind, how):
    """A claim the payer denied as a whole (status 4, detection's CLAIM_DENIED_UNPAID) or with its reason at the claim's
    level is a denial: $90 to collect, never "answered, so nothing" (the never-answered rule sees the answer)."""
    _whole_claim(kind.conn, how)
    kind.reopen()
    a = audit(kind.conn)
    d = a["rows"]["denials"]
    assert (d["gap_n"], d["gap_cents"]) == (1, 9000), (d["gap_n"], d["gap_cents"], _denied_lines(kind.conn))
    assert a["totals"]["on_table_cents"] == 9000


def test_a_whole_claim_denial_detection_lists_is_on_the_lists(kind):
    """The same status-4 denial with detection's whole-claim item (CLAIM_DENIED_UNPAID: the claim, no code) on Work now:
    the item holds the line (selfcheck._line_entries), so the $90 is on the lists."""
    c = kind.conn
    _whole_claim(c, "status_4")
    add_item(c, "F-cdu-951", signal="CLAIM_DENIED_UNPAID", patient_control_number="ZZ00T0951C001", service_date=SVC,
             procedure_code=None, payment_date="2026-10-01", shortfall_cents=15000, expected_cents=15000)
    kind.reopen()
    d = audit(kind.conn)["rows"]["denials"]
    assert (d["listed_n"], d["listed_cents"], d["gap_n"]) == (1, 9000, 0), (d["listed_n"], d["gap_n"], _denied_lines(kind.conn))


def test_a_line_denial_is_still_a_gap(kind):
    c = kind.conn
    usual(c)
    remit(c, "2026-10-01", "ZZ00T0951C001", [("99213", 150, 0, [("CO", "197", 150)], SVC)], status="1")
    ema_line(c, 951, svc=SVC, cpt="99213", bill="ZZ00T0951", balance=15000, status_class="denied",
             first_charge_posted="2026-09-21")
    kind.reopen()
    d = audit(kind.conn)["rows"]["denials"]
    assert (d["gap_n"], d["gap_cents"]) == (1, 9000)


def _second_payer_world(c, second_answer: list | None) -> None:
    """Bill 961's 99213: the primary paid $90 on Sep 1, leaving $30 coinsurance (PR-2) for the second payer on file
    (Aetna); EMA posted the $90 and holds $30 open. second_answer: the second payer's remittance lines (status 2) or None."""
    usual(c)
    remit(c, "2026-09-01", "ZZ00T0961C001", [("99213", 150, 90, [("CO", "45", 30), ("PR", "2", 30)], SVC2)], method="NON")
    if second_answer is not None:
        remit(c, "2026-09-20", "ZZ00T0961C001", second_answer, status="2", payer="AETNA", payer_id="AE001", method="NON")
    ema_line(c, 961, svc=SVC2, cpt="99213", bill="ZZ00T0961", secondary_payer="AETNA", ins_paid=9000, balance=3000,
             last_ins_paid="2026-09-05", status_class="pending", first_charge_posted="2026-08-21")
    payment(c, 961, "2026-09-05", 9000, svc=SVC2, cpt="99213", in_835=1)


@pytest.mark.parametrize("answer", ["denied", "not_yet", "not_yet_by_its_manual", "paid"])
def test_the_second_payers_denied_share_is_money_to_collect(kind, answer, monkeypatch):
    """The second payer answered the $30 with a denial it can be asked to correct (CO-16, information missing; OA-23 for
    the primary's part): $30 to collect from it, one line. Before it answered, the same $30 is a second-payer line while
    the second payer's limit lasts (Aetna's 90 days from the date of service end on Nov 18: C22, as detection dates the
    item), and past its window the day after where its own manual says so; where nobody has confirmed it, the line stays until
    a year from the first payer's answer that left the share (usual_limit). Once it paid, nothing."""
    confirmed, answer = answer == "not_yet_by_its_manual", "not_yet" if answer.startswith("not_yet") else answer
    if confirmed:
        confirm_filing(monkeypatch, r"^Aetna$")
    c = kind.conn
    second = {"denied": [("99213", 150, 0, [("OA", "23", 120), ("CO", "16", 30)], SVC2)], "not_yet": None,
              "paid": [("99213", 150, 30, [("OA", "23", 120)], SVC2)]}[answer]
    _second_payer_world(c, second)
    kind.reopen()
    a = audit(kind.conn, "2026-11-18" if answer == "not_yet" else AFTER)
    lines = _denied_lines(kind.conn)
    if answer == "paid":
        assert a["totals"]["on_table_cents"] == 0 and lines == [], lines
        return
    assert a["totals"]["on_table_cents"] == 3000, (a["totals"]["on_table_cents"], lines)
    assert [(k, cat) for k, cat, _c in lines] == [("ZZ00T0961|2026-08-20|99213",
                                                   "second_payer_denied" if answer == "denied" else "secondary_not_billed")], lines
    if answer == "not_yet":
        a = audit(kind.conn, AFTER)
        if not confirmed:
            assert a["totals"]["on_table_cents"] == 3000 and [x["deadline"] for x in gaps(kind.conn)] == ["2027-09-01"], gaps(kind.conn)
            a = audit(kind.conn, "2027-09-02")
        past = [(x["key"], x["category"], x["cents"], x["deadline"]) for x in gaps(kind.conn, lst="past_window")]
        assert a["totals"]["on_table_cents"] == 0 and _denied_lines(kind.conn) == [], _denied_lines(kind.conn)
        assert past == [("ZZ00T0961|2026-08-20|99213", "secondary_not_billed", 3000, "2026-11-18" if confirmed else "2027-09-01")], past


SECOND_BESIDE = {
    # the first payer's own money on the service beside the second payer's $20 denial: its line, the stored lines (key,
    # category, cents) and the money on the table
    "first_paid_short": [("ZZ00T0962|2026-08-20|99213", "second_payer_denied", 2000),
                         ("ZZ00T0962|2026-08-20|99213|short_payments", "short_vs_payer_rate", 1000)],
    "first_took_its_payment_back": [("ZZ00T0962|2026-08-20|99213", "taken_back_in_window", 7000),
                                    ("ZZ00T0962|2026-08-20|99213|denials", "second_payer_denied", 2000)],
    "first_paid_in_full": [("ZZ00T0962|2026-08-20|99213", "second_payer_denied", 2000)],
}


@pytest.mark.parametrize("detect", [False, True])
@pytest.mark.parametrize("case", sorted(SECOND_BESIDE))
def test_a_second_payers_denial_and_the_first_payers_own_money_are_two_lines(kind, case, detect):
    """The payer's rate is $90 (24 lines). The first payer answered bill 962's visit on Sep 1 leaving $20 coinsurance to
    the second payer on file (Aetna), which denied it on Oct 20 (CO-16, information missing): $20 to collect from Aetna.
    The first payer's own money on the service is another payer's: allowed $80, it paid $10 short of its rate, or it took
    its $70 payment back on Oct 5. The audit filed the second payer's denial as the first payer's turn and kept one line
    of the two (CATEGORY_ORDER): the $20 denial hid the $10 short payment, and the $70 takeback hid the $20 denial. Each
    payer's money is a line of its own, in its own row (the second payer's denial in the denials row), with or without
    detection's items."""
    from remitwatch.detect import Detector
    c = kind.conn
    usual(c, n=24, start=400)
    allowed, paid = (80, 60) if case == "first_paid_short" else (90, 70)
    remit(c, "2026-09-01", "ZZ00T0962C001", [("99213", 150, paid, [("CO", "45", 150 - allowed), ("PR", "2", 20)], SVC2,
                                              {"allowed": allowed})], method="NON")
    if case == "first_took_its_payment_back":
        remit(c, "2026-10-05", "ZZ00T0962C001", [("99213", -150, -paid, [("CO", "45", allowed - 150), ("PR", "2", -20)], SVC2,
                                                  {"allowed": -allowed})], status="22", method="NON")
    remit(c, "2026-10-20", "ZZ00T0962C001", [("99213", 150, 0, [("OA", "23", 130), ("CO", "16", 20)], SVC2)], status="2",
          payer="AETNA", payer_id="AE001", method="NON")
    taken = case == "first_took_its_payment_back"
    ema_line(c, 962, svc=SVC2, cpt="99213", bill="ZZ00T0962", secondary_payer="AETNA", ins_paid=0 if taken else paid * 100,
             balance=2000 + (paid * 100 if taken else 0), last_ins_paid="2026-09-05", status_class="pending",
             first_charge_posted="2026-08-21")
    payment(c, 962, "2026-09-05", paid * 100, svc=SVC2, cpt="99213", in_835=1)
    if taken:
        payment(c, 962, "2026-10-07", -paid * 100, svc=SVC2, cpt="99213", check="880000002", in_835=1)
    kind.reopen()
    if detect:
        Detector(kind.store, "d1", today=AFTER).run()
        kind.reopen()
    a = audit(kind.conn, AFTER)
    want = SECOND_BESIDE[case]
    assert _denied_lines(kind.conn) == want, (case, _denied_lines(kind.conn))
    assert a["totals"]["on_table_cents"] == sum(x[2] for x in want)
    assert a["rows"]["denials"]["listed_cents"] + a["rows"]["denials"]["gap_cents"] + a["rows"]["denials"]["held_cents"] \
        == sum(x[2] for x in want if x[1] == "second_payer_denied")


def test_two_denied_lines_of_one_code_on_one_date_are_both_counted(kind):
    """Bill 971: two excisions of the same size on one date, 11402 and 11402-59 (usual $100 each), both denied CO-197:
    $200, each unit its own usual amount."""
    c = kind.conn
    usual(c, code="11402", paid=100, charge=250, n=3)
    remit(c, "2026-10-01", "ZZ00T0971C001", [("11402", 250, 0, [("CO", "197", 250)], SVC),
                                              ("11402", 250, 0, [("CO", "197", 250)], SVC, {"mods": '["59"]'})])
    ema_line(c, 971, svc=SVC, cpt="11402", bill="ZZ00T0971", charges=50000, ins_charges=50000, balance=50000,
             status_class="denied", first_charge_posted="2026-09-21")
    kind.reopen()
    d = audit(kind.conn)["rows"]["denials"]
    assert (d["gap_n"], d["gap_cents"]) == (1, 20000), (d["gap_n"], d["gap_cents"], _denied_lines(kind.conn))


def _sent_837(c, key: str, pcn: str, svc: str, lines: list[tuple[str, int]]) -> None:
    """A claim file (837) the practice sent: one line per (code, charge in dollars) given, each one unit."""
    from remitwatch import x12_837
    x12_837.ensure_schema(c)
    c.execute("""INSERT INTO claims_837 (claim_837_key, bht_created, patient_control_number, total_charge_cents, frequency_code,
                 payer_name, service_date, filing_indicator) VALUES (?,?,?,?,?,?,?,?)""",
              (key, svc + "T10:00:00", pcn, 100 * sum(d for _c, d in lines), "1", "TESTCARE HEALTH", svc, "CI"))
    for j, (code, dollars) in enumerate(lines):
        c.execute("""INSERT INTO lines_837 (line_837_key, claim_837_key, patient_control_number, line_seq, procedure_code,
                     charge_cents, units, service_date) VALUES (?,?,?,?,?,?,?,?)""",
                  (f"{key}L{j}", key, pcn, j + 1, code, 100 * dollars, 1, svc))
    c.commit()


# the payer's first answer of bill 981's 99213 (usual $90), on its claim C001 of Sep 25: all on the deductible, or $30 paid
# with $60 on it; then a copy of the claim (C002) the payer denies as a duplicate
ON_DEDUCTIBLE = ("99213", 150, 0, [("PR", "1", 90), ("CO", "45", 60)], SVC, {"allowed": 90})
PART_PAID = ("99213", 150, 30, [("PR", "1", 60), ("CO", "45", 60)], SVC, {"allowed": 90})
COPY_CASES = {
    # case: (first answer, its payer, the copy's reason, the copy's day, the copy's claim status, a reversal of the first)
    "deductible_took_it_whole": (ON_DEDUCTIBLE, None, ("CO", "18"), "2026-10-01", "1", False),
    "part_paid_rest_on_the_deductible": (PART_PAID, None, ("CO", "18"), "2026-10-01", "1", False),
    "copy_on_a_claim_denied_whole": (ON_DEDUCTIBLE, None, ("CO", "18"), "2026-10-01", "4", False),
    "copy_answered_the_same_day": (ON_DEDUCTIBLE, None, ("OA", "18"), "2026-09-25", "1", False),
    "paid_before_b13": (PART_PAID, None, ("CO", "B13"), "2026-10-01", "1", False),
    "first_answer_reversed": (ON_DEDUCTIBLE, None, ("CO", "18"), "2026-10-01", "1", True),
    "first_answer_another_payers": (ON_DEDUCTIBLE, OTHER, ("CO", "18"), "2026-10-01", "1", False),
}


@pytest.mark.parametrize("case,gap", [("deductible_took_it_whole", 0), ("part_paid_rest_on_the_deductible", 0),
                                      ("copy_on_a_claim_denied_whole", 0), ("copy_answered_the_same_day", 0),
                                      ("paid_before_b13", 0), ("first_answer_reversed", 9000),
                                      ("first_answer_another_payers", 9000)])
def test_a_copy_of_a_service_the_payer_already_allowed_is_no_money(kind, case, gap):
    """The payer's own answer allowed the service and put it on the patient's share (or paid part of it): its duplicate
    denial (CO-18, OA-18, B13) of a copy of the claim, on another claim of the bill, says that answer stands. Nothing more
    is owed by the payer. A copy is money only when no answer of that payer still allows the service: it reversed the
    answer, or the answer was another payer's."""
    c = kind.conn
    usual(c)
    first, payer, (grp, carc), day, status, reversed_ = COPY_CASES[case]
    remit(c, "2026-09-25", "ZZ00T0981C001", [first], **(payer or {}))
    if reversed_:
        code, charge, paid, adj, svc, extra = first
        remit(c, "2026-09-28", "ZZ00T0981C001", [(code, -charge, -paid, [(g, r, -a) for g, r, a in adj], svc, extra)], status="22")
    remit(c, day, "ZZ00T0981C002", [("99213", 150, 0, [(grp, carc, 150)], SVC)], status=status)
    kind.reopen()
    d = audit(kind.conn)["rows"]["denials"]
    lines = [x for x in _denied_lines(kind.conn) if x[0].startswith("ZZ00T0981|")]
    assert (d["gap_n"], d["gap_cents"]) == ((1, gap) if gap else (0, 0)), (case, lines)


LATER_ANSWERS = {
    # case: the later answer's (paid, patient share PR-1, contractual CO-45) on the claim sent again; the gap it leaves
    "paid_part_rest_on_the_deductible": ((35, 55, 60), 0),     # $90 allowed: $35 paid, $55 the patient's deductible
    "allowed_short_patient_part": ((20, 30, 100), 4000),       # $50 allowed of a usual $90: $40 left, never the patient's
    "allowed_near_the_usual_amount": ((30, 45, 75), 0),        # $75 allowed of a usual $90 (83%): an answer, not a denial
    "token_payment": ((3.5, 0, 146.5), 8650),                   # $3.50 allowed: the payer's $86.50 is still owed
}


@pytest.mark.parametrize("case", sorted(LATER_ANSWERS))
def test_a_denial_a_later_answer_settled_between_payment_and_the_patients_share_is_no_money(kind, case):
    """The payer denied the visit (CO-16), and its answer to the claim sent again allowed it: part paid, part put on the
    patient's deductible, the rest contractual. What came back and what moved to the patient settle the denial together
    at 80% of the usual amount ($35 paid and $55 on the deductible of a usual $90; $75 allowed of it: what a lower rate
    leaves is a short payment's to judge). Short of that, the denial is worth what both leave of the usual amount: the
    patient's share is never the payer's money. A token payment leaves the payer's money owed."""
    c = kind.conn
    usual(c)
    (paid, pr, co), gap = LATER_ANSWERS[case]
    remit(c, "2026-09-25", "ZZ00T0103C001", [("99213", 150, 0, [("CO", "16", 150)], SVC)])
    adj = [("PR", "1", pr)] if pr else []
    remit(c, "2026-10-20", "ZZ00T0103C002", [("99213", 150, paid, adj + [("CO", "45", co)], SVC, {"allowed": paid + pr})])
    kind.reopen()
    d = audit(kind.conn)["rows"]["denials"]
    lines = [x for x in _denied_lines(kind.conn) if x[0].startswith("ZZ00T0103|")]
    assert (d["gap_n"], d["gap_cents"]) == ((1, gap) if gap else (0, 0)), (case, lines)


MOHS = "17311"                                       # one Mohs lesion: the payer's usual $600, charged $900
MOHS_DEDUCTIBLE = (MOHS, 900, 0, [("PR", "1", 600), ("CO", "45", 300)], SVC, {"allowed": 600})


@pytest.mark.parametrize("sends,gap", [([[(MOHS, 900), (MOHS, 900)]], 60000), ([[(MOHS, 900)]], 0),
                                       ([[(MOHS, 900)], [(MOHS, 900)]], 0), ([[(MOHS, 900), (MOHS, 0)]], 0),
                                       (None, 0)])
def test_a_second_lesion_the_claim_file_billed_and_the_payer_denied_as_a_copy_is_counted(kind, sends, gap):
    """The claim file (837) billed two lines of 17311 that day, two Mohs lesions: the payer allowed one (on the
    deductible) and denied the other as its duplicate on an answer of its own. One allowed answer covers one billed line
    only: the second is money ($600). Billed once (a resend repeats the visit: its sends are never added; a $0.00 note
    line bills nothing), or no claim file on file: a copy, nothing."""
    c = kind.conn
    usual(c, code=MOHS, paid=600, charge=900)
    for i, lines in enumerate(sends or []):
        _sent_837(c, f"K981-{i}", "ZZ00T0981C001", SVC, lines)
    remit(c, "2026-09-25", "ZZ00T0981C001", [MOHS_DEDUCTIBLE])
    remit(c, "2026-10-01", "ZZ00T0981C002", [(MOHS, 900, 0, [("CO", "18", 900)], SVC)])
    kind.reopen()
    d = audit(kind.conn)["rows"]["denials"]
    assert (d["gap_n"], d["gap_cents"]) == ((1, gap) if gap else (0, 0)), _denied_lines(kind.conn)


LESION_CASES = {
    # case: (bill 984's remittances of 17311 [(day, claim, [(paid, copy reason or None) per line])], the claim file billed
    # two lines, the audit's line in cents (0: none), detection's item and its state (None: no item))
    "paid_and_copy_on_one_answer": ([("2026-10-01", "C001", [(600, None), (0, "18")])], True, 60000, "work_now"),
    "paid_and_copy_on_one_answer_no_claim_file": ([("2026-10-01", "C001", [(600, None), (0, "18")])], False, 60000,
                                                  "work_now"),
    "copy_then_paid_on_a_new_answer": ([("2026-10-01", "C001", [(0, "18")]), ("2026-10-08", "C001", [(600, None)])], True,
                                       60000, "work_now"),
    "copy_then_paid_no_claim_file": ([("2026-10-01", "C001", [(0, "18")]), ("2026-10-08", "C001", [(600, None)])], False,
                                     0, None),
    "paid_then_copy_on_another_claim": ([("2026-10-01", "C001", [(600, None)]), ("2026-10-05", "C002", [(0, "18")])], True,
                                        60000, "done"),
}


@pytest.mark.parametrize("detect", [False, True])
@pytest.mark.parametrize("case", sorted(LESION_CASES))
def test_a_second_lesion_denied_as_the_firsts_copy_is_counted_as_detections_duplicate_rule_counts_it(kind, case, detect):
    """Two Mohs lesions on one day (17311, the payer's usual $600): the payer paid one and denied the other as its
    duplicate (CO-18). Detection lists such a copy (DENIED_DUPLICATE_UNPAID, guard-ML D1) while the lines the payer paid
    are fewer than the units the copy is about: the lines of the code the same claim paid beside it, or the units the
    claim file (837) billed. The audit dropped a copy beside a paid line on the same answer before it read the claim
    file, and counted the first lesion's payment as the copy's money, so a copy the payer answered on another answer was
    settled whenever the first lesion was paid: both are money detection lists, in no audit figure. Now each is a line
    of $600 (detection sizes a second procedure at the payer's share of its rate: the audit's sizing is its own), held
    by detection's item when it is listed. A copy answered before the payment, with no claim file, stays a copy, as
    detection reads it. A copy on another claim after the payment is $600 detection's own rule lists, which its state
    rule closes as done ("already paid by this payer, denied again"): the gap names that item, the disagreement the audit
    exists to show."""
    from remitwatch.detect import Detector
    c = kind.conn
    usual(c, code=MOHS, paid=600, charge=900)
    answers, claim_file, cents, state = LESION_CASES[case]
    if claim_file:
        _sent_837(c, "K984", "ZZ00T0984C001", SVC, [(MOHS, 900), (MOHS, 900)])
    for day, claim, lines in answers:
        remit(c, day, f"ZZ00T0984{claim}", [(MOHS, 900, paid, [("CO", "45", 300)] if paid else [("CO", reason, 900)], SVC,
                                             {} if j == 0 else {"mods": '["59"]'}) for j, (paid, reason) in enumerate(lines)])
    kind.reopen()
    if detect:
        Detector(kind.store, "d1", today=AFTER).run()
        kind.reopen()
    a = audit(kind.conn, AFTER)
    lines = [x for x in _denied_lines(kind.conn) if x[0].startswith("ZZ00T0984|")]
    assert lines == ([("ZZ00T0984|2026-09-20|17311", "denial_in_window", cents)] if cents else []), (case, lines)
    if not detect:
        assert (a["rows"]["denials"]["gap_n"], a["rows"]["denials"]["gap_cents"]) == ((1, cents) if cents else (0, 0))
        return
    items = dict(kind.conn.execute("""SELECT finding_id, work_state FROM findings WHERE signal = 'DENIED_DUPLICATE_UNPAID'
                                       AND patient_control_number LIKE 'ZZ00T0984%' AND COALESCE(stale, 0) = 0""").fetchall())
    assert set(items.values()) == ({state} if state else set()), (case, items)
    gap = [x for x in gaps(kind.conn, lst="gap") if x["key"].startswith("ZZ00T0984|")]
    if state == "work_now":
        assert gap == [] and a["rows"]["denials"]["listed_cents"] == cents, (case, gap)
    elif state == "done":
        assert [(x["cents"], items.get(x["finding_id"])) for x in gap] == [(cents, "done")], (case, gap)


@pytest.mark.parametrize("detect", [False, True])
@pytest.mark.parametrize("case", ["copy_on_one_answer", "billed_twice_on_the_deductible"])
def test_an_office_visit_denied_as_a_copy_is_never_a_second_lesion(kind, case, detect):
    """An office visit is paid at most once a day (the payer's 24 visits, none twice: detection's once_codes): a second
    line of it is a charge posted twice, never a second service, whatever the claim file billed. The visit paid beside a
    copy on one answer, or put on the deductible with the claim file billing it twice and the copy denied on another
    claim: nothing is owed by the payer. Detection lists nothing or closes its item as done; the audit counted the second
    a $90 gap naming that item."""
    from remitwatch.detect import Detector
    c = kind.conn
    usual(c, n=24, start=400)
    if case == "copy_on_one_answer":
        remit(c, "2026-10-01", "ZZ00T0985C001", [("99213", 150, 90, [("CO", "45", 60)], SVC),
                                                  ("99213", 150, 0, [("CO", "18", 150)], SVC)])
    else:
        _sent_837(c, "K985", "ZZ00T0985C001", SVC, [("99213", 150), ("99213", 150)])
        remit(c, "2026-09-25", "ZZ00T0985C001", [ON_DEDUCTIBLE])
        remit(c, "2026-10-01", "ZZ00T0985C002", [("99213", 150, 0, [("CO", "18", 150)], SVC)])
    kind.reopen()
    if detect:
        Detector(kind.store, "d1", today=AFTER).run()
        kind.reopen()
        items = {w for (w,) in kind.conn.execute("""SELECT work_state FROM findings WHERE patient_control_number LIKE 'ZZ00T0985%'
                                                     AND signal = 'DENIED_DUPLICATE_UNPAID' AND COALESCE(stale, 0) = 0""")}
        assert items <= {"done"}, items
    audit(kind.conn, AFTER)
    assert [x for x in _denied_lines(kind.conn) if x[0].startswith("ZZ00T0985|")] == []


def test_a_claim_file_of_another_bill_never_counts_for_this_one(kind):
    """Bill 9812's claim file billed two lines of 99213 that day: its id begins with bill 981's, and its lines are its own.
    Bill 981's copy is still a copy."""
    c = kind.conn
    usual(c)
    _sent_837(c, "K9812", "ZZ00T09812C001", SVC, [("99213", 150), ("99213", 150)])
    remit(c, "2026-09-25", "ZZ00T0981C001", [ON_DEDUCTIBLE])
    remit(c, "2026-10-01", "ZZ00T0981C002", [("99213", 150, 0, [("CO", "18", 150)], SVC)])
    kind.reopen()
    d = audit(kind.conn)["rows"]["denials"]
    assert (d["gap_n"], d["gap_cents"]) == (0, 0), _denied_lines(kind.conn)


def test_a_copy_denied_after_a_denial_is_still_a_denial(kind):
    """Nothing allowed the service: the payer denied it (CO-16), and then denied the copy sent again as a duplicate. The
    service is still unpaid: $90."""
    c = kind.conn
    usual(c)
    remit(c, "2026-09-25", "ZZ00T0981C001", [("99213", 150, 0, [("CO", "16", 150)], SVC)])
    remit(c, "2026-10-01", "ZZ00T0981C002", [("99213", 150, 0, [("CO", "18", 150)], SVC)])
    kind.reopen()
    d = audit(kind.conn)["rows"]["denials"]
    assert (d["gap_n"], d["gap_cents"]) == (1, 9000), _denied_lines(kind.conn)


@pytest.mark.parametrize("second_line", ["denied_16", "copy_18"])
def test_a_second_lesion_denied_beside_a_paid_one_of_the_same_code_is_counted(kind, second_line):
    """Bill 972: 11402 paid $100 and 11402-59 (a second lesion) denied CO-16 (information missing, correctable): the first
    lesion's $100 pays the first, never the second, so $100 is to collect. Denied CO-18 as the paid line's duplicate on
    the same answer, it is still a second lesion, as detection's duplicate rule reads it (the line the claim paid beside
    it is a unit of its own: DENIED_DUPLICATE_UNPAID): $100 too, never dropped."""
    c = kind.conn
    usual(c, code="11402", paid=100, charge=250, n=3)
    reason = ("CO", "16", 250) if second_line == "denied_16" else ("CO", "18", 250)
    remit(c, "2026-10-01", "ZZ00T0972C001", [("11402", 250, 100, [("CO", "45", 150)], SVC),
                                              ("11402", 250, 0, [reason], SVC, {"mods": '["59"]'})])
    ema_line(c, 972, svc=SVC, cpt="11402", bill="ZZ00T0972", charges=50000, ins_charges=50000, ins_paid=10000, balance=25000,
             status_class="pending", first_charge_posted="2026-09-21")
    kind.reopen()
    d = audit(kind.conn)["rows"]["denials"]
    assert (d["gap_n"], d["gap_cents"]) == (1, 10000), (d["gap_n"], d["gap_cents"], _denied_lines(kind.conn))


# ============================================================================== short payments: what the payer allowed
SP_SVC, SP_PAID, SP_TODAY = "2026-04-01", "2026-04-15", "2026-06-01"


def _paid_line(c, n: int, paid: float, adj: list, *, allowed: float | None = None, charge: float = 150, paid_on: str = SP_PAID,
               status: str = "1", lcn: str | None = None, suffix: str = "C001", payer: dict | None = None) -> str:
    """One paid one-unit 99213 of bill ZZ00T<n>, seen on SP_SVC: AMT*B6 `allowed` (the payment when not given), with its
    adjustments [(group, reason, dollars)] and its line control number (REF*6R)."""
    extra = {} if allowed is None else {"allowed": allowed}
    lk = remit(c, paid_on, f"ZZ00T{n:04d}{suffix}", [("99213", charge, paid, adj, SP_SVC, extra)], status=status, **(payer or {}))[0]
    if lcn:
        c.execute("UPDATE lines SET line_control_number = ? WHERE line_key = ?", (lcn, lk))
        c.commit()
    return lk


def _short_gaps(kind, today: str = SP_TODAY) -> tuple:
    kind.reopen()
    r = audit(kind.conn, today)["rows"]["short_payments"]
    return (r["gap_n"], r["gap_cents"]), [(x["key"], x["cents"]) for x in gaps(kind.conn, "short_payments")]


B6_CASES = {
    # case: (paid, AMT*B6, the line's adjustments, the gap it leaves); the payer's rate is $90 on twenty lines
    "b6_the_true_allowed_amount": (50, 90, [("CO", "45", 60), ("PR", "3", 40)], 0),
    "b6_repeats_the_payment_beside_a_copay": (50, 50, [("CO", "45", 60), ("PR", "3", 40)], 0),
    "b6_repeats_it_and_the_payer_allowed_less": (50, 50, [("CO", "45", 70), ("PR", "3", 30)], 1000),
    "b6_repeats_it_with_no_patient_share": (50, 50, [("CO", "45", 100)], 4000),
}


@pytest.mark.parametrize("case", sorted(B6_CASES))
def test_an_allowed_amount_that_only_repeats_the_payment_beside_the_patients_share_is_read_as_detection_reads_it(kind, case):
    """AMT*B6 is what the payer allowed, but some payers repeat the payment there beside a patient share: a $90 visit paid
    $50 beside a $40 copay says B6 $50. Detection reads the allowed amount as the charge less the payer's own adjustments
    (CO, OA, PI): $150 less $60, $90, the rate: no item and no money. The audit read B6 as it stands and counted the copay
    as $40 short. Read as detection reads it, a payer that allowed $80 ($70 contractual) left $10, and a line with no
    patient share is read as it stands."""
    c = kind.conn
    usual(c, n=20, paid=90)
    paid, b6, adj, gap = B6_CASES[case]
    _paid_line(c, 31, paid, adj, allowed=b6)
    got, lines = _short_gaps(kind)
    assert got == ((1, gap) if gap else (0, 0)), (case, lines)


def test_the_payers_rate_is_read_from_what_it_allowed_beside_the_patients_share(kind):
    """A payer that repeats the payment in AMT*B6 on every visit with a copay: twenty visits paid $60 beside a $30 copay
    (B6 $60), each allowed $90 ($150 less $60 contractual). Its rate is $90, as detection reads it, never $60: a visit paid
    $50 beside a $40 copay is at the rate, and one allowed $60 ($90 contractual, $10 coinsurance) is $30 short."""
    c = kind.conn
    for i in range(20):
        _paid_line(c, 400 + i, 60, [("CO", "45", 60), ("PR", "3", 30)], allowed=60, paid_on="2026-02-05")
    _paid_line(c, 34, 50, [("CO", "45", 60), ("PR", "3", 40)], allowed=50)
    _paid_line(c, 35, 50, [("CO", "45", 90), ("PR", "2", 10)], allowed=50)
    got, lines = _short_gaps(kind)
    assert lines == [("ZZ00T0035|2026-04-01|99213", 3000)] and got == (1, 3000), lines


CHARGE_CASES = {
    # case: (charge, allowed, the gap it leaves); the payer's rate is $90 on twenty lines
    "allowed_its_whole_charge": (80, 80, 0),
    "short_only_up_to_the_charge": (85, 80, 500),
    "charge_above_the_rate": (150, 80, 1000),
}


@pytest.mark.parametrize("case", sorted(CHARGE_CASES))
def test_a_charge_below_the_payers_rate_caps_what_it_owes(kind, case):
    """A payer allows the lesser of the charge and its rate: a visit charged $80 and allowed $80 is paid in full (its fee
    is below the rate: the owner's CHARGE_BELOW_RATE question, nothing to appeal), and one charged $85 and allowed $80 is
    $5 short, never $10. Detection caps the rate at the line's charge; the audit does the same."""
    c = kind.conn
    usual(c, n=20, paid=90)
    charge, allowed, gap = CHARGE_CASES[case]
    _paid_line(c, 32, allowed, [("CO", "45", charge - allowed)] if charge > allowed else [], charge=charge)
    got, lines = _short_gaps(kind)
    assert got == ((1, gap) if gap else (0, 0)), (case, lines)


def _paid_since(c, case: str) -> None:
    """Bill 33's visit, paid $70 on Apr 15 against the payer's $90, and what came after."""
    _paid_line(c, 33, 70, [("CO", "45", 80)])
    reverse = lambda: _paid_line(c, 33, -70, [("CO", "45", -80)], charge=-150, paid_on="2026-05-20", status="22")  # noqa: E731
    if case == "reversed_and_paid_again_at_the_rate":
        reverse()
        _paid_line(c, 33, 90, [("CO", "45", 60)], paid_on="2026-05-20")
    elif case == "reprocessed_at_the_same_amount":
        reverse()
        _paid_line(c, 33, 70, [("CO", "45", 80)], paid_on="2026-05-20")
    elif case == "paid_again_with_the_patients_share":
        reverse()
        _paid_line(c, 33, 60, [("CO", "45", 60), ("PR", "1", 30)], allowed=90, paid_on="2026-05-20")
    elif case == "supplemental_payment":
        _paid_line(c, 33, 20, [("CO", "45", 60), ("OA", "B13", 70)], allowed=90, paid_on="2026-05-20")
    elif case == "corrected_claim_paid_in_full":
        _paid_line(c, 33, 90, [("CO", "45", 60)], paid_on="2026-05-20", suffix="C002")
    elif case == "another_payer_paid_the_rest_since":
        _paid_line(c, 33, 20, [("CO", "45", 130)], paid_on="2026-05-20", payer=OTHER)
    elif case == "another_payer_paid_part_of_the_rest":
        _paid_line(c, 33, 12, [("CO", "45", 138)], paid_on="2026-05-20", payer=OTHER)


PAID_SINCE = {"reversed_and_paid_again_at_the_rate": 0, "reprocessed_at_the_same_amount": 2000,
              "paid_again_with_the_patients_share": 0, "supplemental_payment": 0, "corrected_claim_paid_in_full": 0,
              "another_payer_paid_the_rest_since": 0, "another_payer_paid_part_of_the_rest": 800}


@pytest.mark.parametrize("case", sorted(PAID_SINCE))
def test_a_short_payment_the_same_payer_made_up_since_is_no_money(kind, case):
    """A visit paid $70 against the payer's $90. The same payer made it up since: a reversal and a payment again at $90, a
    payment again of $60 with $30 on the deductible ($90 allowed), a supplemental $20 (OA-B13 for what it paid before), or
    the corrected claim paid $90. RemitWatch closes such an item with its proof (states: paid_later_835), and the audit,
    reading on its own, finds nothing left either. Another payer's $20 brings the visit to its $90 too: the money came from
    elsewhere, so nothing is owed (the owner, 22 Dec 2026), and another payer's $12 leaves $8: only what is still missing is
    owed, on the list and here. A reprocessing at the same $70 leaves the $20 (thirty lines at $90: two at $70 are no schedule
    of the payer's own)."""
    c = kind.conn
    usual(c, n=30, paid=90)
    _paid_since(c, case)
    got, lines = _short_gaps(kind)
    gap = PAID_SINCE[case]
    assert got == ((1, gap) if gap else (0, 0)), (case, lines)


REVERSED_CASES = {
    # case: (the payer's new answer after it reversed the $70 payment: paid, adjustments, AMT*B6; the short payment left)
    "reversed_onto_the_patients_share": ((0, [("CO", "45", 60), ("PR", "1", 90)], 90), 0),
    "reversed_and_paid_again_short": ((64, [("CO", "45", 70), ("PR", "2", 16)], 80), 1000),
    "reversed_with_no_new_answer": (None, 0),
    "never_reversed": (False, 2000),
}


@pytest.mark.parametrize("detect", [True, False])
@pytest.mark.parametrize("case", sorted(REVERSED_CASES))
def test_a_payment_the_payer_reversed_is_never_judged_short_its_new_answer_is(kind, case, detect):
    """A visit paid $56 of a $70 allowed amount against the payer's $90, which the payer then reversed (claim status 22) and
    answered again. The payment it took back is no money on the table: the new answer is (detection reads the standing
    answer, states.standing_rows). Reprocessed to $90 allowed, all on the patient's deductible, nothing is short and the
    item is done ("Allowed in full, on the patient"); the audit read the reversed payment and showed a $20 gap naming that
    done item. Paid again $64 of an $80 allowed amount, $10 is short, and the item lists $10; the audit held $20. Taken
    back with no new answer, the takeback's line carries the service. Never reversed, the $20 stands."""
    from remitwatch.detect import Detector
    c = kind.conn
    usual(c, n=30, paid=90)
    _paid_line(c, 37, 56, [("CO", "45", 80), ("PR", "2", 14)], allowed=70)
    new, gap = REVERSED_CASES[case]
    if new is not False:
        _paid_line(c, 37, -56, [("CO", "45", -80), ("PR", "2", -14)], allowed=-70, charge=-150, paid_on="2026-05-20",
                   status="22")
    if new:
        paid, adj, allowed = new
        _paid_line(c, 37, paid, adj, allowed=allowed, paid_on="2026-05-20")
    kind.reopen()
    if detect:
        Detector(kind.store, "d1", today=SP_TODAY).run()
        kind.reopen()
    r = audit(kind.conn, SP_TODAY)["rows"]["short_payments"]
    lines = [(x["key"], x["cents"]) for lst in ("gap", "listed", "held") for x in gaps(kind.conn, "short_payments", lst=lst)]
    assert lines == ([("ZZ00T0037|2026-04-01|99213", gap)] if gap else []), (case, lines)
    if detect:
        items = {(s, w, cents) for s, w, cents in kind.conn.execute(
            """SELECT signal, work_state, shortfall_cents FROM findings WHERE signal = 'UNDERPAID_VS_OWN_RATE'
               AND patient_control_number LIKE 'ZZ00T0037%' AND COALESCE(stale, 0) = 0""")}
        if case == "reversed_onto_the_patients_share":
            assert {w for _s, w, _c in items} == {"done"}, items
        elif gap:
            assert {(w, cents) for _s, w, cents in items} == {("work_now", gap)}, items
        assert (r["listed_n"], r["listed_cents"], r["gap_n"]) == ((1, gap, 0) if gap else (0, 0, 0)), (case, r)
    else:
        assert (r["gap_n"], r["gap_cents"], r["listed_n"]) == ((1, gap, 0) if gap else (0, 0, 0)), (case, r)


SPLIT_CASES = {
    # case: [(charge, allowed) of each piece, in the remittance's order], the line control numbers alike, the gap it leaves
    "pieces_add_up_to_the_rate": ([(100, 70), (50, 20)], True, 0),
    "smaller_piece_first": ([(50, 20), (100, 70)], True, 0),
    "pieces_short_together": ([(100, 70), (50, 10)], True, 1000),
    "two_services_not_one_split": ([(150, 90), (150, 70)], False, 2000),
}


@pytest.mark.parametrize("case", sorted(SPLIT_CASES))
def test_a_line_the_payer_split_is_judged_by_its_pieces_together(kind, case):
    """The payer split one visit across two claims of one remittance (MA15), the pieces sharing its line control number
    (REF*6R): allowed $70 and $20, the $90 rate together (states: paid_in_full_split). The audit judged each piece alone
    and kept whichever came first: $20 or $70 short. Together, nothing is owed; pieces of $70 and $10 leave $10. Two lines
    with their own control numbers are two services: a visit paid $70 beside one paid $90 is $20 short."""
    c = kind.conn
    usual(c, n=20, paid=90)
    pieces, alike, gap = SPLIT_CASES[case]
    for i, (charge, allowed) in enumerate(pieces):
        _paid_line(c, 36, allowed, [("CO", "45", charge - allowed)], charge=charge, lcn="1" if alike else str(i + 1))
    got, lines = _short_gaps(kind)
    assert got == ((1, gap) if gap else (0, 0)), (case, lines)


EMA_PAID = {
    # case: (EMA's patient payments, its balance, its charges for the service; the gap it leaves)
    "paid_in_full": (2000, 0, 15000, 0),
    "patient_paid_less": (1000, 0, 15000, 1000),
    "balance_left": (2000, 1000, 15000, 2000),
    "two_lines_on_the_claim": (2000, 0, 30000, 2000),
}


@pytest.mark.parametrize("case", sorted(EMA_PAID))
def test_a_short_payment_ema_shows_paid_in_full_is_no_money(kind, case):
    """A visit paid $70 against the payer's $90, and EMA's line for it shows $70 from insurance and $20 from the patient,
    no balance (states: paid_in_full_ema). Nothing is owed. With $10 from the patient, $10 is still missing. With a balance
    left, or two lines of the code on EMA's claim (its charges twice the line's), the $20 stays."""
    c = kind.conn
    usual(c, n=20, paid=90)
    pat, bal, charges, gap = EMA_PAID[case]
    _paid_line(c, 37, 70, [("CO", "45", 80)])
    ema_line(c, 37, svc=SP_SVC, bill="ZZ00T0037", charges=charges, ins_charges=charges, ins_paid=7000, pat_paid_joined=pat,
             balance=bal, status_class="paid" if not bal else "pending", first_charge_posted="2026-04-02")
    got, lines = _short_gaps(kind)
    assert got == ((1, gap) if gap else (0, 0)), (case, lines)


# ============================================================================== short payments: each plan's own rate
def _plan_line(c, n: int, paid: float, *, cfi: str = "CI", plan: str | None = None, group: str | None = None,
               state: str | None = None, charge: float = 150, paid_on: str = SP_PAID, svc: str = SP_SVC) -> str:
    """One paid one-unit 99213 of bill ZZ00T<n>, seen on `svc`, allowed what it paid (the rest contractual): its claim's
    filing indicator (CLP06), contract class (REF*CE) and group number (REF*1L) as given, and the state of the office
    its 837 names (the service facility's; the billing provider's is Kentucky)."""
    pcn = f"ZZ00T{n:04d}C001"
    lk = remit(c, paid_on, pcn, [("99213", charge, paid, [("CO", "45", round(charge - paid, 2))], svc)], cfi=cfi)[0]
    c.execute("UPDATE claims SET contract_class = ?, group_number = ? WHERE claim_key = (SELECT claim_key FROM lines WHERE line_key = ?)",
              (plan, group, lk))
    if state:
        from remitwatch import x12_837
        x12_837.ensure_schema(c)
        c.execute("""INSERT INTO claims_837 (claim_837_key, patient_control_number, bht_created, frequency_code, payer_name, payer_id,
                     facility_name, facility_state, billing_state) VALUES (?,?,?,?,?,?,?,?,?)""",
                  (f"K837-{pcn}", pcn, svc, "1", "TESTCARE HEALTH", "TC001", "TEST OFFICE", state, "KY"))
    c.commit()
    return lk


MA_PLAN = "TEST MEDICARE ADVANTAGE PPO"


def test_a_plan_its_contract_class_names_medicare_advantage_is_read_at_that_rate(kind):
    """A payer's commercial visits are allowed $120 (forty lines) and its Medicare Advantage visits $95 (twenty filed CLP06
    16).
    A visit filed as commercial (CI) whose contract class (REF*CE) names a Medicare Advantage plan is allowed $95: the
    plan's rate, read in the payer's Medicare Advantage base as detection reads it (insurer_key.product_of): no item and
    no money. The audit read it in the commercial group and counted $25. A second such visit allowed $85 is $10 short of
    the Medicare Advantage rate, never $35 of the commercial one. (Two visits of the plan are too few for a rate of the
    plan's own: the base's rate decides.)"""
    c = kind.conn
    usual(c, n=40, paid=120)
    for i in range(20):
        _plan_line(c, 500 + i, 95, cfi="16", paid_on="2026-02-05", svc="2026-02-01")
    _plan_line(c, 31, 95, plan=MA_PLAN)
    _plan_line(c, 34, 85, plan=MA_PLAN)
    got, lines = _short_gaps(kind)
    assert lines == [("ZZ00T0034|2026-04-01|99213", 1000)] and got == (1, 1000), lines


PLAN_CASES = {
    # case: the plan its lines carry (a group number, a contract class, or the state of the office); the payer's rate is
    # $120 on eighty lines of no plan in Kentucky's offices
    "employer_group": {"group": "BIG001"},
    "named_product": {"plan": "TEST HMO PLAN"},
    "office_state": {"state": "IN"},
}


@pytest.mark.parametrize("case", sorted(PLAN_CASES))
def test_a_plan_paid_at_its_own_rate_is_judged_against_it(kind, case):
    """Eighty visits of no plan allowed $120: the payer's rate. Six of one plan (an employer group, a named product, or the
    offices of another state) allowed $108: that plan's own rate (three lines or more of the code that year, two in three
    of them at one amount), as detection reads it (its plans read apart, and K12: a product's own amount). No item and no
    money: a plan that pays less is the owner's contract question, never a biller's appeal. The audit held them to the
    payer's $120 and counted $12 each. Another of the plan allowed $95 is $13 short of the plan's rate, never $25; one at
    $91.80 is the plan's rate less a PA's or NP's 15 percent, no short payment."""
    c = kind.conn
    for i in range(80):
        _plan_line(c, 400 + i, 120, paid_on="2026-02-05", svc="2026-02-01", state="KY")
    plan = PLAN_CASES[case]
    for n in range(31, 37):
        _plan_line(c, n, 108, **plan)
    _plan_line(c, 37, 95, **plan)
    _plan_line(c, 38, 91.80, **plan)
    got, lines = _short_gaps(kind)
    assert lines == [("ZZ00T0037|2026-04-01|99213", 1300)] and got == (1, 1300), (case, lines)


def test_a_plan_with_no_rate_of_its_own_is_held_to_the_payers(kind):
    """The same plan with two visits at $108 and two at $120 has no rate of its own (two in four): its visits are held to
    the payer's $120, as before, and the two at $108 are $12 short each."""
    c = kind.conn
    usual(c, n=40, paid=120)
    for n, paid in ((31, 108), (32, 108), (33, 120), (36, 120)):
        _plan_line(c, n, paid, group="BIG001")
    got, lines = _short_gaps(kind)
    assert got == (2, 2400), lines


def test_a_plan_that_pays_more_never_makes_a_visit_short(kind):
    """An employer group paying $130 on four visits (above the payer's $120): its visit allowed the payer's $120 is no
    short payment, and its visit allowed $110 is $10 short of the payer's rate, never $20 of the plan's. A line is held to
    the lower of its plan's rate and its payer's, so a plan's own rate only explains a payment and never adds money the
    payer's rate does not show."""
    c = kind.conn
    usual(c, n=40, paid=120)
    for n in (31, 32, 33, 34):
        _plan_line(c, n, 130, group="BIG002")
    _plan_line(c, 35, 120, group="BIG002")
    _plan_line(c, 36, 110, group="BIG002")
    got, lines = _short_gaps(kind)
    assert lines == [("ZZ00T0036|2026-04-01|99213", 1000)] and got == (1, 1000), lines


def test_without_its_plan_a_visit_is_held_to_the_payers_rate(kind):
    """The control: the same visits with no plan, no contract class and no office state are held to the payer's $120:
    three at $108 are $12 short each (three of forty-three is under a tenth: no schedule of the payer's own)."""
    c = kind.conn
    usual(c, n=40, paid=120)
    for n in (31, 32, 33):
        _plan_line(c, n, 108)
    assert _short_gaps(kind)[0] == (3, 3600)


# ============================================================================== EMA's write-offs: what the payer allowed
WO_SVC, WO_POSTED = "2026-03-02", "2026-03-28"


def _ema_writeoff(c, link: int, *, code: str = "99214", charges: int = 20000, written: int = 9000, reasons=(("CO", "42", "other"),),
                  allowed: int = 0, ins_paid: int = 0, first_charge: str | None = WO_SVC, pr: int = 0) -> None:
    """EMA claim `link`'s line for `code`, seen Mar 2: Cigna's first answer posted Mar 28 and EMA's posting rule wrote off
    `written` under the reasons given ((group, code, EMA's class)); EMA's allowed amount, its insurance money and its
    patient share posted (PR-1) as given."""
    ema_line(c, link, svc=WO_SVC, cpt=code, bill=f"ZZ00T{link:04d}", payer_group="Cigna", payer_kind="commercial", charges=charges,
             ins_charges=charges, ins_paid=ins_paid, nonroutine=written, noncontractual=written, balance=0, allowed=allowed,
             denial_first_posted=WO_POSTED, first_charge_posted=first_charge, status_class="paid")
    for grp, carc, cls in reasons:
        c.execute("""INSERT INTO ema_line_reasons (link, svc, cpt, grp, code, reason_class, payer, contractual, noncontractual, rows,
                     first_posted, last_posted) VALUES (?, ?, ?, ?, ?, ?, 'CIGNA', 0, ?, 1, ?, ?)""",
                  (link, WO_SVC, code, grp, carc, cls, written, WO_POSTED, WO_POSTED))
    if pr:
        c.execute("""INSERT INTO ema_line_reasons (link, svc, cpt, grp, code, reason_class, payer, contractual, noncontractual, rows,
                     first_posted, last_posted) VALUES (?, ?, ?, 'PR', '1', 'patient', 'CIGNA', 0, ?, 1, ?, ?)""",
                  (link, WO_SVC, code, pr, WO_POSTED, WO_POSTED))
    c.commit()


def _writeoff_gaps(kind, today: str = "2026-05-03") -> list[tuple]:
    kind.reopen()
    audit(kind.conn, today)
    return sorted((x["key"], x["category"], x["cents"]) for lst in ("gap", "listed") for x in gaps(kind.conn, lst=lst)
                  if x["category"] == "auto_written_off_appealable")


ALLOWED_TO_PATIENT = {
    # case: (the 835's answer as (paid, [(group, reason, dollars)], allowed) or None for EMA only; EMA's reasons; EMA's
    # allowed; the usual amount; the gap it leaves). 99214 charged $200, $90 written off
    "deductible_beside_co42": ((0, [("PR", "1", 110), ("CO", "42", 90)], 110), (("CO", "42", "other"),), 11000, 110, 0),
    "deductible_beside_b6": ((0, [("PR", "1", 110), ("CO", "B6", 90)], 110), (("CO", "B6", "other"),), 11000, 110, 0),
    "deductible_beside_co97": ((0, [("PR", "1", 110), ("CO", "97", 90)], 110), (("CO", "97", "bundling"),), 11000, 110, 0),
    "ema_only_on_the_deductible": (None, (("CO", "97", "bundling"),), 11000, 110, 0),
    "copay_beside_co97": ((0, [("PR", "3", 10), ("CO", "97", 90)], 10), (("CO", "97", "bundling"),), 1000, 100, 9000),
    "deductible_near_the_usual": ((0, [("PR", "1", 100), ("CO", "97", 100)], 100), (("CO", "97", "bundling"),), 10000, 110, 0),
    "co42_alone_beside_a_payment": ((40, [("CO", "42", 160)], 40), (("CO", "42", "other"),), 4000, 110, 0),
}


@pytest.mark.parametrize("case", sorted(ALLOWED_TO_PATIENT))
def test_an_automatic_write_off_of_what_the_payer_allowed_onto_the_patients_share_is_no_money(kind, case):
    """Cigna allowed its usual $110 for a 99214 charged $200, all on the patient's deductible (PR-1), paid $0 and cut the
    other $90; EMA wrote the cut off at posting. The payer owes nothing: what it allowed is the patient's, and the cut is
    the part above the allowed amount. CO-42 and B6 are routine reasons to the denial rule too, and with any reason what
    the patient owes settles the line beside what the payer paid (80% of the usual amount, as the denial rule reads it),
    from the 835 or from EMA's allowed amount ($100 on the deductible of a usual $110 settles it). A $10 copay beside a $90
    CO-97 cut of a $100 service leaves the $90. A payment of $40 beside a CO-42 cut is a short payment's to judge, never a
    denial EMA wrote off."""
    c = kind.conn
    answer, reasons, ema_allowed, usual_amt, gap = ALLOWED_TO_PATIENT[case]
    usual(c, code="99214", payer="CIGNA", payer_id="CG001", paid=usual_amt, charge=200)
    if answer:
        paid, adjs, allowed = answer
        remit(c, WO_POSTED, "ZZ00T0611C001", [("99214", 200, paid, adjs, WO_SVC, {"allowed": allowed})], payer="CIGNA", payer_id="CG001")
    _ema_writeoff(c, 611, reasons=reasons, allowed=ema_allowed)
    got = _writeoff_gaps(kind)
    assert got == ([("ZZ00T0611|2026-03-02|99214", "auto_written_off_appealable", gap)] if gap else []), (case, got)


def test_an_automatic_write_off_the_payer_answered_again_onto_the_deductible_is_no_money(kind):
    """Cigna denied a 99213 (CO-16, information missing) and EMA wrote it off at posting. The claim sent again was allowed,
    $90 on the patient's deductible, paid $0 (RemitWatch closes the item: processed to the patient's responsibility). The
    payer owes nothing, whether or not EMA posted the $0 answer; the denial rule reads it so already (what moved to the
    patient)."""
    c = kind.conn
    usual(c, payer="CIGNA", payer_id="CG001")
    remit(c, WO_POSTED, "ZZ00T0612C001", [("99213", 150, 0, [("CO", "16", 150)], WO_SVC)], payer="CIGNA", payer_id="CG001")
    remit(c, "2026-04-25", "ZZ00T0612C002", [("99213", 150, 0, [("PR", "1", 90), ("CO", "45", 60)], WO_SVC, {"allowed": 90})],
          payer="CIGNA", payer_id="CG001")
    _ema_writeoff(c, 612, code="99213", charges=15000, written=15000, reasons=(("CO", "16", "information"),))
    assert _writeoff_gaps(kind) == []


REVERSED = {
    # case: (EMA's net charges, its first charge posting; the gap it leaves)
    "charge_reversed": (0, WO_SVC, 0),
    "more_reversed_than_charged": (-20000, WO_SVC, 0),
    "no_charge_row_in_the_span": (0, None, 9000),
}


@pytest.mark.parametrize("case", sorted(REVERSED))
def test_an_automatic_write_off_of_a_charge_ema_reversed_is_no_money(kind, case):
    """EMA wrote off a 99214's CO-97 at posting, then the claim was voided and its $200 charge reversed: nothing is billed,
    so nothing is owed (the credit item that holds the line is not money to recover). A line with no charge row in
    Production's span (charged before it) is still sized by what EMA wrote off."""
    c = kind.conn
    usual(c, code="99214", payer="CIGNA", payer_id="CG001", paid=110, charge=200)
    charges, first, gap = REVERSED[case]
    _ema_writeoff(c, 613, charges=charges, first_charge=first, reasons=(("CO", "97", "bundling"),))
    got = _writeoff_gaps(kind)
    assert got == ([("ZZ00T0613|2026-03-02|99214", "auto_written_off_appealable", gap)] if gap else []), (case, got)
