"""
Money on the table, the takeback rule (selfcheck._cov_takebacks): the ways a payment taken back landed on no list that
the catalog of plans/progress/money-gaps.md names, each fixed in the audit's own rule (never detection's code):

- TB9: paid again under another code on the same claim (the payer recoded it, or a corrected claim replaced the code),
  or billed again on another bill of the same patient and paid there; a denial of that new bill holds the line.
- TB14: one service a payer filed under two codes (its SVC06 on some processings only) is one takeback, and two
  services of a day are never merged by it (its review); its payer's reprocessing of the service, its payment again
  written without SVC06 beside the other service's code, pays it again (its third review).
- TB15: a second payer's share taken back after the first payer's standing denial (nothing paid, nothing on the patient)
  was owed nothing: no takeback; the money is the first payer's denial.
- TB10: the payer that took a payment back answered the service again with a denial: the denial rule's line (its window,
  its items); an answer that put it on the patient (PR-204, PR-96) is the patient's, counted apart.

And the independent review's findings on the rule (plans/progress/money-gaps/review/), each under its id: takebacks-6, a
malformed 835 (a value missing) never stops the audit; takebacks-1, a takeback paid again is worth the usual amount of
every unit it paid, and a repayment its payer took back again is no repayment; takebacks-2, a takeback of a payment no
835 on file carries took that payment, as if it were on file: counted, never dropped, and in every part of the rule the
taking payer's rows are told from another payer's by payer id, else name (two ids under one name are one payer), never
by the filing indicator, and two ids under two names are two payers unless the reversal names the payment's own claim
number within one payer company (its third review), the payer of that payment then answering as the taking payer, and
the line is dated and named by the whole payment its newest takeback took (its third and fourth reviews); takebacks-3,
an answer processed after another payer's (CARC 22 or 23: a supplement answering with claim status 1) is never the
service's price; takebacks-5, money paid again on a check no 835 on file carries settles a takeback only at the bar its
item closes on.

Invented data only: made-up claim ids (ZZ00T..., CB...), payers (TESTCARE HEALTH, OTHERPLAN HEALTH), members, names and
amounts (tests/test_selfcheck.py's builders). Every test runs on the server's file store, the compact store of the
serverless host and that store's image opened again (the `kind` fixture); the few that also run detection on remittance
files (tests/test_takebacks_and_recoveries.World) run on the file store and the compact store.
"""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import selfcheck as sc  # noqa: E402
from remitwatch.detect import Detector  # noqa: E402
from tests.limits import every_limit_confirmed
from tests.review3.r3helpers import NPI, WHO, sv, visit_denied_line, visit_paid, visit_reversed  # noqa: E402
from tests.test_audit_money_rules import OTHER, _env, audit, gaps, kind, plus, tk_of, usual  # noqa: E402,F401  (fixtures by name)
from tests.test_features import clean_visits  # noqa: E402
from tests.test_selfcheck import add_item, ema_line, payment, remit  # noqa: E402
from tests.test_takebacks_and_recoveries import World  # noqa: E402

SVC_DAY, PAID_ON, TAKEN_ON, ON = "2026-03-02", "2026-03-10", "2026-05-01", "2026-06-01"


# ------------------------------------------------------------------------------------------------------------ the world
def add_claim(c, tk: str, pcn: str, lines: list, *, status: str = "1", payer: str = "TESTCARE HEALTH", payer_id: str = "TC001",
              cfi: str = "CI") -> list[str]:
    """Another claim answered in the remittance `tk` (one 835 answers several claims: a reversal and the claim paid again
    come together). Lines as remit's: (code, charge, paid, [(group, reason, dollars)], date of service). Returns the line keys."""
    cents = lambda v: int(round(v * 100))      # noqa: E731
    n = c.execute("SELECT COUNT(*) FROM claims WHERE transaction_key = ?", (tk,)).fetchone()[0]
    paid_on, trace = c.execute("SELECT payment_date, trace_number FROM transactions WHERE transaction_key = ?", (tk,)).fetchone()
    ck = f"{tk}-C{n}"
    dos = lines[0][4]
    c.execute("""INSERT INTO claims (claim_key, transaction_key, patient_control_number, claim_status_code, charge_cents, paid_cents,
                 claim_filing_indicator, payer_name, payer_id, payment_date, trace_number, statement_from, statement_to)
                 VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
              (ck, tk, pcn, status, sum(cents(x[1]) for x in lines), sum(cents(x[2]) for x in lines), cfi, payer, payer_id, paid_on,
               trace, dos, dos))
    keys = []
    for j, (code, charge, paid, adj, day) in enumerate(lines):
        lk = f"{ck}-L{j}"
        c.execute("""INSERT INTO lines (line_key, claim_key, transaction_key, procedure_code, charge_cents, paid_cents, allowed_cents,
                     paid_units, service_date, patient_control_number, claim_status_code, payer_name, payer_id, payment_date)
                     VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                  (lk, ck, tk, code, cents(charge), cents(paid), cents(paid) if paid else None, 1, day, pcn, status, payer, payer_id,
                   paid_on))
        for g, r, a in adj:
            c.execute("""INSERT INTO adjustments (transaction_key, claim_key, line_key, level, group_code, reason_code, amount_cents)
                         VALUES (?,?,?,?,?,?,?)""", (tk, ck, lk, "line", g, r, cents(a)))
        keys.append(lk)
    c.commit()
    return keys


def patient(c, pcn: str, member: str = "MEMB990081", last: str = "TESTMAN", first: str = "ALPHA") -> None:
    """The invented patient (member id and name) the payer's answers to a claim id name."""
    c.execute("UPDATE claims SET patient_id = ?, patient_last = ?, patient_first = ? WHERE patient_control_number = ?",
              (member, last, first, pcn))
    c.commit()


def line(c, code: str = "99213", paid: float = 90, charge: float = 150, day: str = SVC_DAY) -> tuple:
    """One paid line (the rest of the charge CO-45), as remit takes it."""
    return (code, charge, paid, [("CO", "45", charge - paid)] if charge > paid else [], day)


def back(c, code: str = "99213", paid: float = 90, charge: float = 150, day: str = SVC_DAY) -> tuple:
    """The reversal of such a line (claim status 22 takes the payment back)."""
    return (code, -charge, -paid, [("CO", "45", -(charge - paid))] if charge > paid else [], day)


def takeback_rows(c, on: str = ON) -> list[tuple]:
    """The takeback lines of the newest audit, in every list: (list, key, cents, finding id)."""
    out = []
    for lst in sc.AUDIT_LISTS:
        out += [(lst, g["key"], g["cents"], g["finding_id"]) for g in gaps(c, "takebacks", lst)]
    return sorted(out)


# detection's own reading of the same money, from remittance files, on both kinds of store (tests/test_takebacks_and_recoveries)
WORLD_ON, WORLD_BILL = "2026-09-20", "CB0000300"
TESTCARE = dict(payer="TESTCARE HEALTH", payer_id="TC001")


def _answer_as(pcn: str, status: str, charge: str, paid: str, lines: str, cfi: str, ctl: str = "PC1",
               patient: str = "0.00", plan: str = "") -> str:
    """One claim of a remittance file, its filing indicator (CLP06) `cfi` ('' for none) and its plan (REF*CE, the
    contract class) `plan` ('' for none)."""
    ref = f"REF*CE*{plan}~" if plan else ""
    return (f"CLP*{pcn}*{status}*{charge}*{paid}*{patient}*{cfi}*{ctl}*11~NM1*QC*1*{WHO}~NM1*82*2*TEST PROVIDER*****XX*{NPI}~"
            f"{ref}DTM*232*20260401~{lines}")


def _both_read(w: World) -> tuple[list, list]:
    """Detection's open items of the bill (signal, state), and the audit's lines of it in every list, any kind of money."""
    Detector(w.store, run_id="r1", today=WORLD_ON).run()
    items = sorted((r["signal"], r["work_state"]) for r in w.rows("status = 'open' AND COALESCE(stale, 0) = 0")
                   if r["patient_control_number"].startswith(WORLD_BILL))
    audit(w.store.conn, WORLD_ON)
    return items, sorted((lst, g["category"], g["cents"]) for lst in sc.AUDIT_LISTS for g in gaps(w.store.conn, None, lst)
                         if g["key"].startswith(WORLD_BILL))


# ============================================================================== TB9 (a): paid again under another code
def _recoded(c, case: str) -> None:
    """Testcare paid 11102 $90 on Mar 10 (ZZ00T0071C001, Mar 2) and took it back on May 1; `case` says what came with or after
    the takeback."""
    whole = case.startswith("whole_again")
    first = [line(c, "11102")] + ([line(c, "99213")] if whole else [])
    remit(c, PAID_ON, "ZZ00T0071C001", first)
    taken = [back(c, "11102")] + ([back(c, "99213")] if whole else [])
    tk = tk_of(c, remit(c, TAKEN_ON, "ZZ00T0071C001", taken, status="22")[0])
    if case == "same_remit":                    # the payer's recode, or the corrected claim, answered with the reversal
        add_claim(c, tk, "ZZ00T0071C001", [line(c, "11104")])
    elif case in ("same_remit_at_its_usual", "same_remit_token"):
        usual(c, code="11104", paid=40, start=440)
        add_claim(c, tk, "ZZ00T0071C001", [line(c, "11104", paid=40 if case.endswith("usual") else 10)])
    elif case == "same_remit_denied":           # the new code denied ($0): nothing paid it again
        add_claim(c, tk, "ZZ00T0071C001", [("11104", 150, 0, [("CO", "97", 150)], SVC_DAY)])
    elif case == "two_new":                     # two new codes: which one replaced 11102 is not known
        add_claim(c, tk, "ZZ00T0071C001", [line(c, "11104"), line(c, "11105", paid=50)])
    elif case == "same_remit_no_code":          # a line with no code (an SVC01 with none: a malformed 835), paid $10
        add_claim(c, tk, "ZZ00T0071C001", [(None, 150, 10, [("CO", "45", 140)], SVC_DAY)])
    elif case == "taken_code_answered":         # the new answer denies 11102 itself and pays another code: no recode
        add_claim(c, tk, "ZZ00T0071C001", [("11102", 150, 0, [("CO", "97", 150)], SVC_DAY), line(c, "11104")])
    elif case == "later_remit":                 # a code paid on a remittance of its own, the first answer had only 11102
        remit(c, "2026-05-20", "ZZ00T0071C001", [line(c, "11104")])
    elif case == "another_payer":
        remit(c, "2026-05-20", "ZZ00T0071C001", [line(c, "11104")], **OTHER)
    elif case == "whole_again":                 # the claim answered again whole, 11102 replaced by 11104 beside the visit
        remit(c, "2026-05-20", "ZZ00T0071C001", [line(c, "11104"), line(c, "99213")])
    elif case == "whole_again_by_another_payer":    # another payer answered the claim whole: no recode by the payer
        remit(c, "2026-05-20", "ZZ00T0071C001", [line(c, "11104"), line(c, "99213")], **OTHER)


@pytest.mark.parametrize("case,gap", [
    ("same_remit", None),                    # paid again as 11104 with the reversal: nothing to collect back
    ("same_remit_at_its_usual", None),       # paid again at the payer's usual $40 for 11104
    ("same_remit_token", 3000),              # $10 of a usual $40 for 11104: $30 short of it, never the $90 taken
    ("same_remit_denied", 9000),             # the new code denied, $0: nothing came back
    ("two_new", 9000),                       # two new codes: which replaced 11102 is unknown, the takeback stands
    ("same_remit_no_code", 9000),            # a line with no code is no code that replaced it: the takeback stands
    ("taken_code_answered", 9000),           # 11102 answered again on the new claim: the new code is no recode of it
    ("later_remit", 9000),                   # another code paid on its own later: a service of its own, not a recode
    ("another_payer", 9000),                 # another payer's payment of another code is no recode by the payer
    ("whole_again", None),                   # the claim answered whole again (its visit too), 11102 as 11104
    ("whole_again_by_another_payer", 9000),  # another payer answered it whole: no recode by the payer that took it back
])
def test_a_takeback_paid_again_under_another_code_on_the_claim_is_settled_by_that_payment(kind, case, gap):
    """TB9 (a). The payer that took 11102's payment back paid the claim's date again under one code it had not answered there
    before, with the takeback (in the same remittance) or answering the whole claim again (every other code the first answer
    had, beside it), and the new answer leaves 11102 out: the service was paid again under its new code (a payer's recode,
    or a corrected claim), and what came back is that payment, judged against the payer's usual amount for the code paid
    (detection decides its takeback done: once.replaced_by). Two new codes, a new answer that still answers 11102, a code
    paid on its own later or another payer's payment are no recode: the takeback stands. So is a line with no code (a
    malformed 835), which never stops the audit."""
    c = kind.conn
    _recoded(c, case)
    kind.reopen()
    audit(kind.conn, ON)
    got = [(x["key"], x["cents"]) for x in gaps(kind.conn, "takebacks")]
    assert got == ([] if gap is None else [("ZZ00T0071|2026-03-02|11102", gap)])


def test_an_item_on_the_code_that_replaced_the_taken_one_holds_what_is_left(kind):
    """TB9 (a): paid again as 11104 at $10 of its usual $40 ($30 left of the takeback). The work on that new code (an item
    on 11104 in Work now) is the work on the service: it holds the takeback's line."""
    c = kind.conn
    _recoded(c, "same_remit_token")
    add_item(c, "F-recode-short", signal="UNDERPAID_VS_OWN_RATE", category="underpayment", patient_control_number="ZZ00T0071C001",
             service_date=SVC_DAY, procedure_code="11104", payment_date=TAKEN_ON)
    kind.reopen()
    audit(kind.conn, ON)
    assert takeback_rows(kind.conn) == [("listed", "ZZ00T0071|2026-03-02|11102", 3000, "F-recode-short")]


# ============================================================================== TB9 (b, c): billed again on another bill
def _rebilled(c, case: str, day: str = SVC_DAY) -> None:
    """Testcare paid ZZ00T0081C001's 99213 $90 (the patient TESTMAN ALPHA) and took it back; `case` says what the same
    patient's other bill ZZ00T0082C001 shows for the same code and date."""
    paid_on, taken_on, again, before = (("2026-01-05", "2026-02-01", "2026-02-10", "2026-01-02") if day < "2026-01-01"
                                        else (PAID_ON, TAKEN_ON, "2026-05-20", "2026-03-05"))
    remit(c, paid_on, "ZZ00T0081C001", [line(c, day=day)])
    remit(c, taken_on, "ZZ00T0081C001", [back(c, day=day)], status="22")
    if case in ("paid", "another_patient", "same_member_other_name"):
        remit(c, again, "ZZ00T0082C001", [line(c, day=day)])
    elif case == "paid_part":
        remit(c, again, "ZZ00T0082C001", [line(c, paid=30, day=day)])
    elif case == "paid_by_another_payer":
        remit(c, again, "ZZ00T0082C001", [line(c, day=day)], **OTHER)
    elif case.startswith("denied"):
        remit(c, again, "ZZ00T0082C001", [("99213", 150, 0, [("CO", "18", 150)], day)])
    elif case == "before_the_payment":          # answered before the payment taken back: a payment of its own, no rebill
        remit(c, before, "ZZ00T0082C001", [line(c, day=day)])
    elif case == "paid_then_taken_back":
        remit(c, again, "ZZ00T0082C001", [line(c, day=day)])
        remit(c, "2026-05-25", "ZZ00T0082C001", [back(c, day=day)], status="22")
    patient(c, "ZZ00T0081C001")
    if case == "another_patient":
        patient(c, "ZZ00T0082C001", member="MEMB990082", last="OTHERPERSON", first="BETA")
    elif case == "same_member_other_name":      # a family member under the same member id is another person
        patient(c, "ZZ00T0082C001", first="GAMMA")
    else:
        patient(c, "ZZ00T0082C001")


@pytest.mark.parametrize("day", [SVC_DAY, "2025-12-31"])
@pytest.mark.parametrize("case,gap", [
    ("paid", None),                          # billed again and paid there: nothing to collect back
    ("paid_part", 6000),                     # $30 came back on the new bill: $60 left of the $90 taken
    ("paid_by_another_payer", None),         # the new bill went to another payer, which paid it
    ("another_patient", 9000),               # another patient's bill pays nothing of this one's
    ("same_member_other_name", 9000),        # one member id, another person (a family's plan)
    ("before_the_payment", 9000),            # answered before the payment taken back: no bill again since
])
def test_a_takeback_billed_again_on_another_bill_of_the_patient_counts_what_came_back_there(kind, case, gap, day):
    """TB9 (b). The service was billed again on another bill of the same patient (the member id and the name the 835s give,
    as detection's patient key reads them: detect.patient_keys), answered there after the payment taken back: that bill's
    payments of the code and date are what came back (detection lists no takeback: the new claim's answer is the work).
    Another patient, a family member under the same member id, or an answer from before the payment taken back pays nothing
    of it. Across a year end too."""
    c = kind.conn
    _rebilled(c, case, day)
    kind.reopen()
    audit(kind.conn, ON)
    got = [(x["key"], x["cents"]) for x in gaps(kind.conn, "takebacks") if x["key"].startswith("ZZ00T0081")]
    assert got == ([] if gap is None else [(f"ZZ00T0081|{day}|99213", gap)])


@pytest.mark.parametrize("state,want", [("work_now", "listed"), ("done", "gap")])
def test_a_denial_of_the_bill_the_service_was_billed_again_on_holds_the_takeback(kind, state, want):
    """TB9 (c). Billed again on another bill of the patient and denied there (CO-18): the item of that denial is the work on
    the service (detection lists it, and no takeback), so it holds the takeback's line: listed while it is listed, a gap
    named with it when RemitWatch closed it by itself."""
    c = kind.conn
    _rebilled(c, "denied")
    add_item(c, "F-rebill-denied", signal="DENIED_DUPLICATE_UNPAID", category="denial", patient_control_number="ZZ00T0082C001",
             service_date=SVC_DAY, procedure_code="99213", payment_date="2026-05-20", carc="18", work_state=state,
             status="open" if state == "work_now" else "resolved", auto_note=None if state == "work_now" else "Closed by RemitWatch")
    kind.reopen()
    audit(kind.conn, ON)
    rows = [x for x in takeback_rows(kind.conn) if x[1].startswith("ZZ00T0081")]
    assert rows == [(want, "ZZ00T0081|2026-03-02|99213", 9000, "F-rebill-denied")]


def test_a_takeback_billed_again_and_denied_with_no_item_stays_a_gap(kind):
    c = kind.conn
    _rebilled(c, "denied_no_item")
    kind.reopen()
    audit(kind.conn, ON)
    assert [x for x in takeback_rows(kind.conn) if x[1].startswith("ZZ00T0081")] == [
        ("gap", "ZZ00T0081|2026-03-02|99213", 9000, None)]


def test_a_service_billed_again_paid_and_taken_back_there_too_is_one_line(kind):
    """TB9 (b): paid on the first bill and taken back, billed again on the patient's other bill, paid and taken back there
    too: one service unpaid, one line of money (the newer bill's takeback), never two."""
    c = kind.conn
    _rebilled(c, "paid_then_taken_back")
    kind.reopen()
    audit(kind.conn, ON)
    assert [(x[1], x[2]) for x in takeback_rows(kind.conn)] == [("ZZ00T0082|2026-03-02|99213", 9000)]


# ============================================================================== TB14: one service under two codes (SVC06)
def billed_as(c, line_key: str, code: str) -> None:
    """The payer's SVC06 on a line: the code the practice billed, when the payer paid another (SVC01)."""
    c.execute("UPDATE lines SET original_procedure_code = ? WHERE line_key = ?", (code, line_key))
    c.commit()


def _svc06(c, case: str) -> None:
    """Testcare paid ZZ00T0091C001's 17311 $200 on Mar 10 and took it back on May 1; `case` says which of its processings
    carry the billed code 17312 in SVC06 (the payer's answers name 17311 in SVC01 every time)."""
    pay = remit(c, PAID_ON, "ZZ00T0091C001", [line(c, "11102" if case == "other_service" else "17311", paid=200, charge=300)])[0]
    if case == "own_code_paid":                 # a service of its own paid under 17312 that day, the same $200
        remit(c, PAID_ON, "ZZ00T0091C001", [line(c, "17312", paid=200, charge=300)])
    elif case == "two_matches":                 # another $200 of SVC01 17311 that day, billed 17313
        billed_as(c, remit(c, PAID_ON, "ZZ00T0091C001", [line(c, "17311", paid=200, charge=300)])[0], "17313")
    if case == "two_services":                  # a second service of the day, billed 17312 and paid as 17311
        second = remit(c, PAID_ON, "ZZ00T0091C001", [line(c, "17311", paid=100, charge=150)])[0]
        billed_as(c, second, "17312")
        rev = remit(c, TAKEN_ON, "ZZ00T0091C001", [back(c, "17311", paid=100, charge=150)], status="22")[0]
        billed_as(c, rev, "17312")
        return
    if case == "payment_billed_as":
        billed_as(c, pay, "17312")
    payer = OTHER if case == "another_payers_reversal" else {}
    rev = remit(c, TAKEN_ON, "ZZ00T0091C001", [back(c, "17311", paid=150 if case == "partial" else 200, charge=300)],
                status="22", **payer)[0]
    if case != "payment_billed_as":
        billed_as(c, rev, "17312")
    if case in ("repaid", "repaid_then_taken_again"):   # paid again with the reversal, SVC06 17312 too
        again = add_claim(c, tk_of(c, rev), "ZZ00T0091C001", [line(c, "17311", paid=200, charge=300)])[0]
        billed_as(c, again, "17312")
        if case == "repaid_then_taken_again":   # and that payment taken back on May 20 (its own amount, its own code)
            billed_as(c, remit(c, "2026-05-20", "ZZ00T0091C001", [back(c, "17311", paid=200, charge=300)], status="22")[0],
                      "17312")
    elif case == "to_patient":                  # answered again with the reversal, SVC06 17312: all on the deductible
        again = add_claim(c, tk_of(c, rev), "ZZ00T0091C001", [("17311", 300, 0, [("PR", "1", 200), ("CO", "45", 100)], SVC_DAY)])[0]
        billed_as(c, again, "17312")


@pytest.mark.parametrize("case,want", [
    ("repaid", None),                        # reversed and paid again, both with SVC06 17312: the service is paid
    ("repaid_then_taken_again", 20000),      # the same-day repayment under 17312 is no payment the reversal took
    ("reversal_only", 20000),                # only the reversal carries SVC06: its payment, taken back, under 17311
    ("payment_billed_as", 20000),            # only the payment carries SVC06 17312, the reversal plain 17311
    ("two_services", ("17312", 10000)),      # two services of the day: the one taken back is the one paid under 17312
    ("another_payers_reversal", ("17312", 20000)),  # another payer's reversal is never joined: 17312's, of a payment not on file
    ("to_patient", None),                    # answered again under 17312 onto the patient's deductible: the patient's
    ("own_code_paid", ("17312", 20000)),     # a payment of its own amount under its own code: the takeback is that one's
    ("partial", ("17312", 15000)),           # $150 of the $200: no payment matches it exactly, not joined: 17312's own
    ("other_service", ("17312", 20000)),     # the $200 paid was 11102's, another SVC01: not joined, 17312's own
    ("two_matches", ("17312", 20000)),       # $200 paid under two other codes of 17311: which it took is unknown, not joined
])
def test_one_service_answered_under_two_codes_is_one_takeback(kind, case, want):
    """TB14. A payer that writes the billed code in SVC06 on some processings of a service and not on others files one
    service under two codes. A takeback with no payment of its own amount before it under its code, that matches a payment
    of the same payer group under one other code of the same SVC01 exactly, is a processing of that payment's service:
    the two codes' rows of that SVC01 are one service, under the SVC01's code. Two services of the day (each paid under its
    own code) are never merged, nor a takeback of another payer. A takeback joined to no payment stays its own code's, a
    takeback of a payment no 835 on file carries: what it took is counted (the review's takebacks-2), never dropped."""
    c = kind.conn
    _svc06(c, case)
    kind.reopen()
    audit(kind.conn, ON)
    got = [(x["key"], x["cents"]) for x in gaps(kind.conn, "takebacks")]
    if want is None:
        assert got == []
    elif isinstance(want, tuple):
        assert got == [(f"ZZ00T0091|2026-03-02|{want[0]}", want[1])]
    else:
        assert got == [("ZZ00T0091|2026-03-02|17311", want)]


@pytest.mark.parametrize("case", ["reversal_only", "payment_billed_as"])
@pytest.mark.parametrize("code,billed", [("17311", None), ("17312", None), ("17311", "17312")])
def test_a_takeback_of_one_service_under_two_codes_is_held_by_an_item_under_either(kind, case, code, billed):
    """TB14: the takeback's item names the paying line (detection: its SVC01, and its SVC06 when it has one); an item under
    either code of the service holds the one line."""
    c = kind.conn
    _svc06(c, case)
    add_item(c, "F-svc06", signal="TAKEBACK", category="takeback", patient_control_number="ZZ00T0091C001", service_date=SVC_DAY,
             procedure_code=code, original_procedure_code=billed, payment_date=TAKEN_ON)
    kind.reopen()
    audit(kind.conn, ON)
    assert takeback_rows(kind.conn) == [("listed", "ZZ00T0091|2026-03-02|17311", 20000, "F-svc06")]


@pytest.mark.parametrize("answers", ["one", "two"])
@pytest.mark.parametrize("held", [False, True])
def test_a_takeback_of_one_of_two_services_under_one_svc01_is_that_services(kind, answers, held):
    """The review of TB14 (i). On Mar 10 Testcare paid ZZ00T0361C001's 11102 $90, and 11103 answered as 11102 (SVC01 11102,
    the billed code 11103 in SVC06) $50, on one answer or on two. On May 1 it reversed $50 under 11102 with no SVC06: the
    11103 payment, by its amount. 11102's own $90, paid before the takeback, is a service of its own: only the takeback
    joins 11103, never 11102's rows, so the $50 is on the table under 11103 (never settled by the other service's $90), and
    an item under 11102 (detection names the paying line by its SVC01) holds it."""
    c = kind.conn
    first = line(c, "11102")
    second = line(c, "11102", paid=50, charge=100)
    keys = (remit(c, PAID_ON, "ZZ00T0361C001", [first, second]) if answers == "one"
            else remit(c, PAID_ON, "ZZ00T0361C001", [first]) + remit(c, PAID_ON, "ZZ00T0361C001", [second]))
    billed_as(c, keys[1], "11103")
    remit(c, TAKEN_ON, "ZZ00T0361C001", [back(c, "11102", paid=50, charge=100)], status="22")
    if held:
        add_item(c, "F-one-of-two", signal="TAKEBACK", category="takeback", patient_control_number="ZZ00T0361C001",
                 service_date=SVC_DAY, procedure_code="11102", payment_date=TAKEN_ON)
    kind.reopen()
    audit(kind.conn, ON)
    assert takeback_rows(kind.conn) == [("listed" if held else "gap", "ZZ00T0361|2026-03-02|11103", 5000,
                                         "F-one-of-two" if held else None)]


@pytest.mark.parametrize("answers", ["one", "two"])
@pytest.mark.parametrize("billed", [False, True])
def test_a_mohs_stage_answered_under_the_first_stages_code_and_taken_back_is_that_stages(kind, answers, billed):
    """The review of TB14 (ii). Testcare paid ZZ00T0371C001's first Mohs stage, 17311, $200, and the second stage, 17312
    answered as 17311 (SVC06 17312), $100, on one answer or two. On May 1 it took the $100 back under 17311, without SVC06
    or with it. The $100 is the second stage's: a line under 17312, never settled by the first stage's $200."""
    c = kind.conn
    first = line(c, "17311", paid=200, charge=300)
    second = line(c, "17311", paid=100, charge=150)
    keys = (remit(c, PAID_ON, "ZZ00T0371C001", [first, second]) if answers == "one"
            else remit(c, PAID_ON, "ZZ00T0371C001", [first]) + remit(c, PAID_ON, "ZZ00T0371C001", [second]))
    billed_as(c, keys[1], "17312")
    rev = remit(c, TAKEN_ON, "ZZ00T0371C001", [back(c, "17311", paid=100, charge=150)], status="22")[0]
    if billed:
        billed_as(c, rev, "17312")
    kind.reopen()
    audit(kind.conn, ON)
    assert takeback_rows(kind.conn) == [("gap", "ZZ00T0371|2026-03-02|17312", 10000, None)]


@pytest.mark.parametrize("case,want", [
    ("two_stages", 30000),                   # the two Mohs stages both answered as 17311 ($600, $300): the $300 taken
    ("two_alike", 60000),                    # two first stages (two lesions), $600 each, one taken back
    ("paid_twice", None),                    # 17311 paid $200 on two answers: one service paid twice, the duplicate returned
])
def test_a_takeback_matching_a_code_that_holds_two_payments(kind, case, want):
    """The review of TB14 (iii). Testcare paid ZZ00T0381C001's 17311 twice before May 1, when it took back the amount of one
    of those payments under 17311 with SVC06 17312. Two payments of 17311 on one answer are two services coded alike:
    joined, the takeback would be weighed against both and hidden, so it stays under 17312, what it took counted (a
    takeback of a payment no 835 on file carries). Two payments on two answers are one service paid twice, as detection
    reads a duplicate returned (once.correction_net, by its answers): joined as before, nothing to collect."""
    c = kind.conn
    if case == "paid_twice":
        remit(c, PAID_ON, "ZZ00T0381C001", [line(c, "17311", paid=200, charge=300)])
        remit(c, "2026-03-20", "ZZ00T0381C001", [line(c, "17311", paid=200, charge=300)])
        amount, charge = 200, 300
    else:
        amount, charge = (300, 450) if case == "two_stages" else (600, 900)
        remit(c, PAID_ON, "ZZ00T0381C001", [line(c, "17311", paid=600, charge=900), line(c, "17311", paid=amount, charge=charge)])
    billed_as(c, remit(c, TAKEN_ON, "ZZ00T0381C001", [back(c, "17311", paid=amount, charge=charge)], status="22")[0], "17312")
    kind.reopen()
    audit(kind.conn, ON)
    assert takeback_rows(kind.conn) == ([] if want is None else [("gap", "ZZ00T0381|2026-03-02|17312", want, None)])


def test_a_takeback_matching_two_services_coded_alike_is_held_by_an_item_under_their_code(kind):
    """The review of TB14 (iii) held: the two Mohs stages answered as 17311 on one answer, the $300 taken back under SVC06
    17312. Detection's TAKEBACK names the paying line (17311): it holds the line under 17312."""
    c = kind.conn
    remit(c, PAID_ON, "ZZ00T0381C001", [line(c, "17311", paid=600, charge=900), line(c, "17311", paid=300, charge=450)])
    billed_as(c, remit(c, TAKEN_ON, "ZZ00T0381C001", [back(c, "17311", paid=300, charge=450)], status="22")[0], "17312")
    add_item(c, "F-coded-alike", signal="TAKEBACK", category="takeback", patient_control_number="ZZ00T0381C001",
             service_date=SVC_DAY, procedure_code="17311", payment_date=TAKEN_ON)
    kind.reopen()
    audit(kind.conn, ON)
    assert takeback_rows(kind.conn) == [("listed", "ZZ00T0381|2026-03-02|17312", 30000, "F-coded-alike")]


def test_two_services_coded_alike_on_a_second_payers_answer_are_never_joined(kind):
    """The review of TB14 (iii), told by another payer's answer. Testcare paid the two Mohs stages of ZZ00T0382C001, both
    answered as 17311, on two answers ($600 on Mar 10, $300 on Mar 12); Otherplan, the second payer, answered both on one
    answer ($100 and $50, claim status 2). On May 1 Testcare took back $300 under 17311 with SVC06 17312. Otherplan's one
    answer shows two services coded alike under 17311, whoever paid it: the takeback is not joined, and the $300 is on the
    table under 17312."""
    c = kind.conn
    remit(c, PAID_ON, "ZZ00T0382C001", [line(c, "17311", paid=600, charge=900)])
    remit(c, "2026-03-12", "ZZ00T0382C001", [line(c, "17311", paid=300, charge=450)])
    remit(c, "2026-03-20", "ZZ00T0382C001", [line(c, "17311", paid=100, charge=900), line(c, "17311", paid=50, charge=450)],
          status="2", **OTHER)
    billed_as(c, remit(c, TAKEN_ON, "ZZ00T0382C001", [back(c, "17311", paid=300, charge=450)], status="22")[0], "17312")
    kind.reopen()
    audit(kind.conn, ON)
    assert takeback_rows(kind.conn) == [("gap", "ZZ00T0382|2026-03-02|17312", 30000, None)]


def test_a_second_payers_share_under_the_takebacks_own_code_is_no_service_of_its_own(kind):
    """The review of TB14 (i), another payer's answer under the takeback's code. Testcare answered ZZ00T0362C001's 11103 as
    11102 (SVC06 11103) and paid $50 on Mar 10; Otherplan, the second payer, paid its $10 share on Mar 20 under 11102 with
    no SVC06 (the same service, written without it). On May 1 Testcare took its $50 back under 11102, no SVC06. Only the
    taking payer's own payment of 11102 would make it a service of its own: one service, joined under 11102, and the $50
    taken is on the table: Otherplan's $10 that still stands is a second payer's share, under half of the worth, never
    money that came back for the payment taken back (gate L2 of release 2's detection group, as detection reads it; the
    takeback rules read it as money back, $40, before release 2's merge)."""
    c = kind.conn
    billed_as(c, remit(c, PAID_ON, "ZZ00T0362C001", [line(c, "11102", paid=50, charge=100)])[0], "11103")
    remit(c, "2026-03-20", "ZZ00T0362C001", [line(c, "11102", paid=10, charge=100)], status="2", **OTHER)
    remit(c, TAKEN_ON, "ZZ00T0362C001", [back(c, "11102", paid=50, charge=100)], status="22")
    kind.reopen()
    audit(kind.conn, ON)
    assert takeback_rows(kind.conn) == [("gap", "ZZ00T0362|2026-03-02|11102", 5000, None)]


def _svc_line(code: str, charge: str, paid: str, billed: str = "") -> str:
    """One service line of a remittance file answered as `code` (SVC01), the billed code in SVC06 when the payer wrote it."""
    return (f"SVC*HC:{code}*{charge}*{paid}**1{'*HC:' + billed if billed else ''}~DTM*472*20260401~"
            f"CAS*CO*45*{float(charge) - float(paid):.2f}~")


@pytest.mark.parametrize("wkind", ["file", "compact"])
@pytest.mark.parametrize("case", ["one_of_two", "two_stages", "paid_twice"])
def test_detection_and_the_audit_read_a_takeback_filed_under_another_code_alike(tmp_path, wkind, case):
    """The review of TB14, read by detection and by the audit from remittance files. (i) 11102 $90 and 11103 answered as
    11102 $50 on one answer, the $50 taken back under 11102: detection lists a TAKEBACK (the code change was measured on the
    payment that is gone: the service is one item, the review of release 3), and the audit lists $50 under 11103. (iii) the two Mohs stages answered as 17311 on one answer ($600, $300), the $300 taken back
    with SVC06 17312: a TAKEBACK, and $300 listed under 17312. 17311 paid $200 on two answers and $200 taken back with
    SVC06 17312: a duplicate returned, nothing listed by either."""
    w = World(tmp_path, wkind)
    bill = f"{WORLD_BILL}C017"
    if case == "one_of_two":
        w.remit(clean_visits(1, 25, "11102", "150.00", "90.00") + clean_visits(30, 25, "11103", "100.00", "50.00"), "20260301",
                **TESTCARE)
        w.remit([_answer_as(bill, "1", "250.00", "140.00", _svc_line("11102", "150.00", "90.00")
                            + _svc_line("11102", "100.00", "50.00", "11103"), "12")], "20260520", **TESTCARE)
        w.remit([_answer_as(bill, "22", "-100.00", "-50.00", _svc_line("11102", "-100.00", "-50.00"), "12")], "20260610", **TESTCARE)
        want = ([("TAKEBACK", "work_now")], [("listed", "taken_back_in_window", 5000)])
    else:
        w.remit(clean_visits(1, 25, "17311", "900.00", "600.00") + clean_visits(30, 25, "17312", "450.00", "300.00"), "20260301",
                **TESTCARE)
        if case == "two_stages":
            w.remit([_answer_as(bill, "1", "1350.00", "900.00", _svc_line("17311", "900.00", "600.00")
                                + _svc_line("17311", "450.00", "300.00"), "12")], "20260520", **TESTCARE)
            charge, paid = "450.00", "300.00"
            want = ([("TAKEBACK", "work_now")], [("listed", "taken_back_in_window", 30000)])
        else:
            for day, ctl in (("20260520", "PC1"), ("20260525", "PC2")):
                w.remit([_answer_as(bill, "1", "300.00", "200.00", _svc_line("17311", "300.00", "200.00"), "12", ctl=ctl)], day,
                        **TESTCARE)
            charge, paid = "300.00", "200.00"
            want = ([], [])
        w.remit([_answer_as(bill, "22", f"-{charge}", f"-{paid}", _svc_line("17311", f"-{charge}", f"-{paid}", "17312"), "12")],
                "20260610", **TESTCARE)
    assert _both_read(w) == want
    w.store.close()


def _reprocessed(c, case: str, own_charge: float) -> None:
    """The third review of TB14. On Mar 10 one answer paid ZZ00T0391C001's 11102 $90 (its charge `own_charge`) and 11103
    answered as 11102 (SVC06 11103) $50 (charge $100). On May 1 Testcare reversed the $50 under 11102 with no SVC06, as its
    reprocessing writes the service; `case` says what else that reprocessing did, also written without SVC06."""
    pcn = "ZZ00T0391C001"
    keys = remit(c, PAID_ON, pcn, [line(c, "11102", charge=own_charge), line(c, "11102", paid=50, charge=100)])
    billed_as(c, keys[1], "11103")
    taken = [back(c, "11102", paid=50, charge=100)]
    if case in ("whole_claim", "own_service_reprocessed"):      # 11102's own $90 reversed with it
        taken = [back(c, "11102", charge=own_charge)] + taken
    tk = tk_of(c, remit(c, TAKEN_ON, pcn, taken, status="22")[0])
    again = {"repaid": [line(c, "11102", paid=50, charge=100)],
             "repaid_less": [line(c, "11102", paid=30, charge=100)],
             "whole_claim": [line(c, "11102", charge=own_charge), line(c, "11102", paid=50, charge=100)],
             "own_service_reprocessed": [line(c, "11102", charge=own_charge)],
             "repaid_then_taken_again": [line(c, "11102", paid=50, charge=100)]}.get(case)
    if case == "repaid_later":                  # paid again on a remittance of its own, two weeks on
        remit(c, "2026-05-15", pcn, [line(c, "11102", paid=50, charge=100)])
    elif case == "second_payers_share_since":   # Otherplan's $10 share of 11102 at the $100 charge, on May 10
        remit(c, "2026-05-10", pcn, [line(c, "11102", paid=10, charge=100)], status="2", **OTHER)
    elif again:                                 # paid again in the reversal's own remittance
        add_claim(c, tk, pcn, again)
    if case == "repaid_then_taken_again":       # and that repayment taken back on May 20
        remit(c, "2026-05-20", pcn, [back(c, "11102", paid=50, charge=100)], status="22")


@pytest.mark.parametrize("own_charge", [150, 100])      # the other service's charge: another than the $100, or the same
@pytest.mark.parametrize("case,want", [
    ("repaid", None),                        # reversed and paid again $50 in one remittance: the service is paid
    ("repaid_later", None),                  # paid again $50 on May 15, on a remittance of its own
    ("whole_claim", None),                   # the whole claim reversed and paid again: both services paid
    ("repaid_less", None),                   # paid again $30: what is short is a short payment's, never a takeback's
    ("unrepaid", 5000),                      # nothing since: the $50 is on the table
    ("own_service_reprocessed", 5000),       # 11102's own $90 reversed and paid again, the 11103 takeback stands: $50
    ("repaid_then_taken_again", 5000),       # the repayment taken back again on May 20: no repayment, $50
    ("second_payers_share_since", 5000),     # another payer's answer is never the taking payer's reprocessing: $50
])
def test_a_takeback_filed_under_another_code_and_paid_again_without_svc06_is_paid(kind, own_charge, case, want):
    """The third review of TB14. A payer that reprocesses a service it filed under another code (11103 answered as 11102,
    SVC06 11103) writes the reversal and the payment again without SVC06, under 11102, beside the other service it paid
    under 11102 itself. The reversal joins 11103's service alone (11102's own $90 is a service of its own), and its payer's
    answers of 11102 since it that carry its charge ($100) and are not a processing of 11102's own service (that service's
    charge and amount) join with it: the same service paid again, nothing to collect. Its own service's reprocessing stays
    11102's, a repayment taken back again is no repayment, and another payer's answer since stays where it was filed (its
    $10 is no repayment of the taking payer's $50)."""
    c = kind.conn
    _reprocessed(c, case, own_charge)
    kind.reopen()
    audit(kind.conn, ON)
    assert takeback_rows(kind.conn) == ([] if want is None else [("gap", "ZZ00T0391|2026-03-02|11103", want, None)])


@pytest.mark.parametrize("own_charge", [150, 100])
def test_the_other_service_taken_back_is_never_settled_by_the_joined_ones_payment_again(kind, own_charge):
    """The third review of TB14, the other way. As above, on May 1 Testcare reversed the whole claim (11102's own $90 and
    the 11103 payment answered as 11102, $50, both with no SVC06) and paid again only $50 at 11103's charge ($100). The $50
    is 11103's service paid again; 11102's own $90 was taken back and never paid again: $90 on the table under 11102. Left
    under 11102, the $50 was read as 11102's payment again (more than half its $90 settles it), and 11103's $50 was
    counted taken back instead."""
    c = kind.conn
    keys = remit(c, PAID_ON, "ZZ00T0396C001", [line(c, "11102", charge=own_charge), line(c, "11102", paid=50, charge=100)])
    billed_as(c, keys[1], "11103")
    tk = tk_of(c, remit(c, TAKEN_ON, "ZZ00T0396C001", [back(c, "11102", charge=own_charge), back(c, "11102", paid=50, charge=100)],
                        status="22")[0])
    add_claim(c, tk, "ZZ00T0396C001", [line(c, "11102", paid=50, charge=100)])
    kind.reopen()
    audit(kind.conn, ON)
    assert takeback_rows(kind.conn) == [("gap", "ZZ00T0396|2026-03-02|11102", 9000, None)]


def test_a_repriced_payment_of_the_other_service_is_told_apart_by_its_charge(kind):
    """The third review of TB14, the charge. As above, 11102's own service charged $150: on May 1 Testcare reversed the
    11103 payment ($50, charged $100) under 11102, and in the same remittance reversed 11102's own $90 and paid it again at
    $85. The $85 carries 11102's own charge ($150), never the $100 the reversal carries: it is 11102's own service repriced,
    and the $50 taken back from 11103 is still on the table. (With the two charges equal, a repriced payment of the other
    service cannot be told from the joined one's: _one_service_two_codes names it.)"""
    c = kind.conn
    keys = remit(c, PAID_ON, "ZZ00T0393C001", [line(c, "11102"), line(c, "11102", paid=50, charge=100)])
    billed_as(c, keys[1], "11103")
    tk = tk_of(c, remit(c, TAKEN_ON, "ZZ00T0393C001", [back(c, "11102"), back(c, "11102", paid=50, charge=100)], status="22")[0])
    add_claim(c, tk, "ZZ00T0393C001", [line(c, "11102", paid=85)])
    kind.reopen()
    audit(kind.conn, ON)
    assert takeback_rows(kind.conn) == [("gap", "ZZ00T0393|2026-03-02|11103", 5000, None)]


def test_two_services_filed_under_another_code_and_taken_back_each_join_their_own(kind):
    """The third review of TB14, two takebacks joined alone. On Mar 10 one answer paid ZZ00T0395C001's 11102 $90 (charged
    $150), and 11103 and 11104 both answered as 11102 (SVC06 11103, 11104), $50 and $40, each charged $100. On May 1
    Testcare reversed $50 and $40 under 11102 with no SVC06. Each reversal joins the service of the payment it matches,
    whichever is read first, never the other's: $50 under 11103 and $40 under 11104."""
    c = kind.conn
    keys = remit(c, PAID_ON, "ZZ00T0395C001", [line(c, "11102"), line(c, "11102", paid=50, charge=100),
                                               line(c, "11102", paid=40, charge=100)])
    billed_as(c, keys[1], "11103")
    billed_as(c, keys[2], "11104")
    remit(c, TAKEN_ON, "ZZ00T0395C001", [back(c, "11102", paid=50, charge=100), back(c, "11102", paid=40, charge=100)],
          status="22")
    kind.reopen()
    audit(kind.conn, ON)
    assert takeback_rows(kind.conn) == [("gap", "ZZ00T0395|2026-03-02|11103", 5000, None),
                                        ("gap", "ZZ00T0395|2026-03-02|11104", 4000, None)]


@pytest.mark.parametrize("order", ["50_first", "40_first"])
@pytest.mark.parametrize("repaid,want", [
    ((50, 40), []),                                         # both paid again: nothing owed
    ((50,), [("ZZ00T0397|2026-03-02|11104", 4000)]),        # 11103's $50 paid again: 11104's $40 is owed
    ((40,), [("ZZ00T0397|2026-03-02|11103", 5000)]),        # 11104's $40 paid again: 11103's $50 is owed
    ((), [("ZZ00T0397|2026-03-02|11103", 5000), ("ZZ00T0397|2026-03-02|11104", 4000)]),
])
def test_two_services_of_one_charge_paid_again_without_svc06_each_join_their_own(kind, order, repaid, want):
    """The fourth review of TB14 (a residual the third review's commit named). As above, 11103 and 11104 both answered
    as 11102 ($50 and $40, each charged $100) and reversed under 11102 with no SVC06, in either order; in the same
    remittance Testcare paid them again under 11102 with no SVC06, at the $100 charge: $50, $40, both or neither. The
    charge cannot tell the two services apart, so a payment again joins the service whose takeback was of its own
    amount (it joined the one read first: both payments settled one service, and the other's money was counted taken
    back)."""
    c = kind.conn
    keys = remit(c, PAID_ON, "ZZ00T0397C001", [line(c, "11102"), line(c, "11102", paid=50, charge=100),
                                               line(c, "11102", paid=40, charge=100)])
    billed_as(c, keys[1], "11103")
    billed_as(c, keys[2], "11104")
    taken = [back(c, "11102", paid=50, charge=100), back(c, "11102", paid=40, charge=100)]
    tk = tk_of(c, remit(c, TAKEN_ON, "ZZ00T0397C001", taken if order == "50_first" else taken[::-1], status="22")[0])
    if repaid:
        add_claim(c, tk, "ZZ00T0397C001", [line(c, "11102", paid=x, charge=100) for x in repaid])
    kind.reopen()
    audit(kind.conn, ON)
    assert [(k, cents) for _l, k, cents, _f in takeback_rows(kind.conn)] == want


@pytest.mark.parametrize("wkind", ["file", "compact"])
@pytest.mark.parametrize("repaid,lines", [
    (("50.00", "40.00"), []),
    (("40.00",), [("listed", "taken_back_in_window", 5000)]),
])
def test_detection_and_the_audit_read_two_services_of_one_charge_paid_again_without_svc06_alike(tmp_path, wkind, repaid,
                                                                                                lines):
    """The fourth review of TB14, read by both. One answer paid C017's 11102 $90 (charged $150), and 11103 and 11104
    both answered as 11102 (SVC06), $50 and $40, each charged $100; on Jun 10 Testcare reversed both under 11102 with
    no SVC06 and, in the same remittance, paid them again so: both, or only the $40. Detection lists no TAKEBACK either
    way. Both paid again, the audit counts nothing taken back (it listed $40); only the $40, it lists the $50 still
    owed for 11103 (it listed $40, as if 11104's)."""
    w = World(tmp_path, wkind)
    bill = f"{WORLD_BILL}C017"
    w.remit(clean_visits(1, 25, "11102", "150.00", "90.00") + clean_visits(30, 25, "11103", "100.00", "50.00")
            + clean_visits(60, 25, "11104", "100.00", "40.00"), "20260301", **TESTCARE)
    paid = (_svc_line("11102", "150.00", "90.00") + _svc_line("11102", "100.00", "50.00", "11103")
            + _svc_line("11102", "100.00", "40.00", "11104"))
    w.remit([_answer_as(bill, "1", "350.00", "180.00", paid, "12")], "20260520", **TESTCARE)
    taken = _svc_line("11102", "-100.00", "-50.00") + _svc_line("11102", "-100.00", "-40.00")
    again = "".join(_svc_line("11102", "100.00", x) for x in repaid)
    total = f"{sum(float(x) for x in repaid):.2f}"
    w.remit([_answer_as(bill, "22", "-200.00", "-90.00", taken, "12"),
             _answer_as(bill, "1", f"{100 * len(repaid):.2f}", total, again, "12", ctl="PC2")], "20260610", **TESTCARE)
    items, got = _both_read(w)
    assert got == lines and "TAKEBACK" not in {signal for signal, _state in items}
    w.store.close()


@pytest.mark.parametrize("wkind", ["file", "compact"])
def test_a_second_payment_of_one_service_is_no_payment_of_the_other_one_taken_back(tmp_path, wkind):
    """Testcare answered 11103 ($100 charged, $50 paid) and 11104 ($120, $40) both as 11102. On Jun 10 it reversed 11104's answer and in the
    same remittance paid $50 on a $100 charge again: 11103's money a second time, not 11104's, so nothing of it is short."""
    w = World(tmp_path, wkind)
    bill = f"{WORLD_BILL}C017"
    w.remit(clean_visits(1, 25, "11102", "150.00", "90.00") + clean_visits(30, 25, "11103", "100.00", "50.00")
            + clean_visits(60, 25, "11104", "120.00", "40.00"), "20260301", **TESTCARE)
    paid = (_svc_line("11102", "150.00", "90.00") + _svc_line("11102", "100.00", "50.00", "11103") + _svc_line("11102", "120.00", "40.00", "11104"))
    w.remit([_answer_as(bill, "1", "370.00", "180.00", paid, "12")], "20260520", **TESTCARE)
    w.remit([_answer_as(bill, "22", "-120.00", "-40.00", _svc_line("11102", "-120.00", "-40.00"), "12"),
             _answer_as(bill, "1", "100.00", "50.00", _svc_line("11102", "100.00", "50.00"), "12", ctl="PC2")], "20260610", **TESTCARE)
    items, got = _both_read(w)
    assert ("DOWNCODE_CHARGE", "done") in items and ("DOWNCODE_CHARGE", "work_now") not in items, items
    assert got == [("listed", "taken_back_in_window", 4000)], got
    w.store.close()


def test_an_answer_of_the_other_service_before_the_takeback_stays_that_services(kind):
    """The third review of TB14, the date. Both services charged $100: on Mar 10 Testcare paid ZZ00T0394C001's 11102 $90 and
    11103 answered as 11102 (SVC06 11103) $50. On Apr 1 it reversed 11102's $90 and denied it again in the same remittance
    ($0, CO-50, under 11102); on May 1 it reversed the $50 under 11102 with no SVC06. Only the taking payer's answers of
    11102 since the takeback can be its reprocessing: the Apr 1 denial is 11102's own (its takeback the denial rule's
    money, TB10), and the $50 is on the table under 11103."""
    c = kind.conn
    usual(c, "11102")
    keys = remit(c, PAID_ON, "ZZ00T0394C001", [line(c, "11102", charge=100), line(c, "11102", paid=50, charge=100)])
    billed_as(c, keys[1], "11103")
    tk = tk_of(c, remit(c, "2026-04-01", "ZZ00T0394C001", [back(c, "11102", charge=100)], status="22")[0])
    add_claim(c, tk, "ZZ00T0394C001", [("11102", 100, 0, [("CO", "50", 100)], SVC_DAY)])
    remit(c, TAKEN_ON, "ZZ00T0394C001", [back(c, "11102", paid=50, charge=100)], status="22")
    kind.reopen()
    audit(kind.conn, ON)
    assert takeback_rows(kind.conn) == [("gap", "ZZ00T0394|2026-03-02|11103", 5000, None)]
    assert [(x["category"], x["cents"]) for x in gaps(kind.conn) if x["key"] == "ZZ00T0394|2026-03-02|11102"] == [
        ("denial_in_window", 9000)]


@pytest.mark.parametrize("answers", ["one", "two"])
@pytest.mark.parametrize("repaid", [False, True])
def test_a_mohs_stage_filed_under_the_first_stages_code_and_paid_again_without_svc06_is_paid(kind, answers, repaid):
    """The third review of TB14 (ii). Testcare paid ZZ00T0392C001's first Mohs stage, 17311, $200 (charge $300), and the
    second stage, 17312 answered as 17311 (SVC06 17312), $100 (charge $150), on one answer or two. On May 1 it reversed the
    $100 under 17311 with no SVC06 and, in the same remittance, paid it again under 17311 with no SVC06: the second stage
    is paid, nothing to collect. Not paid again, the $100 is on the table under 17312."""
    c = kind.conn
    first = line(c, "17311", paid=200, charge=300)
    second = line(c, "17311", paid=100, charge=150)
    keys = (remit(c, PAID_ON, "ZZ00T0392C001", [first, second]) if answers == "one"
            else remit(c, PAID_ON, "ZZ00T0392C001", [first]) + remit(c, PAID_ON, "ZZ00T0392C001", [second]))
    billed_as(c, keys[1], "17312")
    tk = tk_of(c, remit(c, TAKEN_ON, "ZZ00T0392C001", [back(c, "17311", paid=100, charge=150)], status="22")[0])
    if repaid:
        add_claim(c, tk, "ZZ00T0392C001", [line(c, "17311", paid=100, charge=150)])
    kind.reopen()
    audit(kind.conn, ON)
    assert takeback_rows(kind.conn) == ([] if repaid else [("gap", "ZZ00T0392|2026-03-02|17312", 10000, None)])


@pytest.mark.parametrize("wkind", ["file", "compact"])
@pytest.mark.parametrize("case", ["biopsy", "mohs"])
def test_detection_and_the_audit_read_a_reprocessing_without_svc06_alike(tmp_path, wkind, case):
    """The third review of TB14, read by detection and by the audit from remittance files. One answer paid 11102 $90 and
    11103 answered as 11102 (SVC06 11103) $50; on Jun 10 the payer reversed the $50 under 11102 with no SVC06 and paid it
    again so in the same remittance. Detection lists no TAKEBACK (the code change is its work), and the audit counts no
    money taken back. The same for the two Mohs stages (17311 $200, 17312 answered as 17311 $100, the $100 reversed and
    paid again under 17311)."""
    w = World(tmp_path, wkind)
    bill = f"{WORLD_BILL}C017"
    if case == "biopsy":
        a, b, ca, pa, cb, pb = "11102", "11103", "150.00", "90.00", "100.00", "50.00"
        items = [("DOWNCODE_CHARGE", "work_now"), ("DOWNCODE_SVC06", "done")]
    else:
        a, b, ca, pa, cb, pb = "17311", "17312", "300.00", "200.00", "150.00", "100.00"
        items = [("CODE_CHANGED", "done")]
    w.remit(clean_visits(1, 25, a, ca, pa) + clean_visits(30, 25, b, cb, pb), "20260301", **TESTCARE)
    w.remit([_answer_as(bill, "1", f"{float(ca) + float(cb):.2f}", f"{float(pa) + float(pb):.2f}",
                        _svc_line(a, ca, pa) + _svc_line(a, cb, pb, b), "12")], "20260520", **TESTCARE)
    w.remit([_answer_as(bill, "22", f"-{cb}", f"-{pb}", _svc_line(a, f"-{cb}", f"-{pb}"), "12"),
             _answer_as(bill, "1", cb, pb, _svc_line(a, cb, pb), "12", ctl="PC2")], "20260610", **TESTCARE)
    assert _both_read(w) == (items, [])
    w.store.close()


# ============================================================ the review's takebacks-6: an answer with a value missing
@pytest.mark.parametrize("missing", ["filing_indicator", "payer_name"])
def test_two_answers_of_a_day_one_with_a_value_missing_never_stop_the_audit(kind, missing):
    """Takebacks-6. $90 paid Mar 10 and taken back May 1; on May 20 the payer answers the service on two claims of the bill,
    $10 each, one with no filing indicator (CLP06) or no payer name (a malformed 835). The rule picks the newest of the
    answers since the takeback by comparing them: a value missing never stops it (a TypeError stopped the whole weekly
    audit), and the takeback is judged as any other: $20 came back of the $90 taken, against the payer's usual $90."""
    c = kind.conn
    usual(c, n=4, paid=90)
    remit(c, PAID_ON, "ZZ00T0111C001", [line(c)])
    remit(c, TAKEN_ON, "ZZ00T0111C001", [back(c)], status="22")
    remit(c, "2026-05-20", "ZZ00T0111C001", [line(c, paid=10)])
    remit(c, "2026-05-20", "ZZ00T0111C002", [line(c, paid=10)],
          **({"cfi": None} if missing == "filing_indicator" else {"payer": None}))
    kind.reopen()
    audit(kind.conn, ON)
    assert [(x["key"], x["cents"]) for x in gaps(kind.conn, "takebacks")] == [("ZZ00T0111|2026-03-02|99213", 7000)]


# ================================================== the review's takebacks-1: the worth of a takeback paid again
def units(code: str, charge: float, paid: float, n: float, adj: list | None = None) -> tuple:
    """A line of `n` units, as remit takes it (the rest of the charge CO-45 unless `adj` says otherwise)."""
    return (code, charge, paid, adj if adj is not None else ([("CO", "45", charge - paid)] if charge > paid else []), SVC_DAY,
            {"units": n})


@pytest.mark.parametrize("case,gap", [
    ("one_of_three_again", 6000),            # 3 units paid $90, again 1 unit $30 (CO-151 on two): $60 short of 3 units
    ("three_again", None),                   # paid again for the 3 units at the usual $30 each: settled
    ("overpaid_one_of_three_again", 6000),   # $150 for 3 units (the usual is $90 for 3), again $30 for 1: $60, never $120
    ("one_unit_again_at_usual", None),       # a one-unit payment, again at the usual for one unit: settled, as before
    ("no_units_again_under_half", 2000),     # payments with no unit count (0) are one unit's: $10 again, $20 short of $30
])
def test_a_takeback_paid_again_is_judged_by_the_usual_amount_of_every_unit_it_paid(kind, case, gap):
    """Takebacks-1 (units). The payer's usual amount for a code is read from its one-unit lines ($30 for 11103). A payment
    taken back that paid three units is worth three times that ($90), whatever unit count the payment again has: paid again
    for one unit ($30, CO-151 on the other two), $60 of the three units is still short, as detection measures a takeback
    by the units the payment paid. A payment above the usual for its units ($150 for three) is judged by the usual for
    those units ($90): the overpayment is no money, the two units the payer did not pay again are. A payment with no unit
    count (0) is one unit's."""
    c = kind.conn
    usual(c, code="11103", paid=30, n=4)
    n, first = {"one_unit_again_at_usual": (1, 30), "no_units_again_under_half": (0, 90),
                "overpaid_one_of_three_again": (3, 150)}.get(case, (3, 90))
    remit(c, PAID_ON, "ZZ00T0121C001", [units("11103", 300, first, n)])
    remit(c, TAKEN_ON, "ZZ00T0121C001", [units("11103", -300, -first, n)], status="22")
    if case in ("one_of_three_again", "overpaid_one_of_three_again"):
        remit(c, TAKEN_ON, "ZZ00T0121C001", [units("11103", 300, 30, 1, [("CO", "151", 200), ("CO", "45", 70)])])
    elif case == "three_again":
        remit(c, TAKEN_ON, "ZZ00T0121C001", [units("11103", 300, 90, 3)])
    elif case == "no_units_again_under_half":
        remit(c, TAKEN_ON, "ZZ00T0121C001", [units("11103", 300, 10, 0)])
    else:
        remit(c, TAKEN_ON, "ZZ00T0121C001", [units("11103", 300, 30, 1)])
    kind.reopen()
    audit(kind.conn, ON)
    got = [(x["key"], x["cents"]) for x in gaps(kind.conn, "takebacks")]
    assert got == ([] if gap is None else [("ZZ00T0121|2026-03-02|11103", gap)])


@pytest.mark.parametrize("case,gap", [
    ("repaid_then_taken_again", 9000),       # repaid $90 Apr 1, that taken back May 1: nothing stands, worth $90
    ("repaid_standing", None),               # repaid $40 with the takeback, its usual $60: half of it, settled
    ("another_payers_share_taken_since", None),  # the same $40 stands; a second payer's own share taken back later
])
def test_a_repayment_the_payer_took_back_again_is_no_repayment(kind, case, gap):
    """Takebacks-1 (taken again). $90 paid Mar 10 and taken back Apr 1. The usual amount of the payer that paid the service
    again stands in for the payment taken back only while that payment again stands: repaid $90 on Apr 1 and that taken
    back on May 1, nothing of the payer stands, and the takeback is worth the $90 its own payments say, never its usual
    $60. A repayment no later takeback of its payer group took back still stands ($40 of a usual $60 settles it), whatever
    another payer took back since."""
    c = kind.conn
    usual(c, n=4, paid=60)
    remit(c, PAID_ON, "ZZ00T0131C001", [line(c)])
    remit(c, "2026-04-01", "ZZ00T0131C001", [back(c)], status="22")
    if case == "repaid_then_taken_again":
        remit(c, "2026-04-01", "ZZ00T0131C001", [line(c)])
        remit(c, TAKEN_ON, "ZZ00T0131C001", [back(c)], status="22")
    else:
        remit(c, "2026-04-01", "ZZ00T0131C001", [line(c, paid=40)])
    if case == "another_payers_share_taken_since":
        remit(c, "2026-04-20", "ZZ00T0131C001", [line(c, paid=10)], status="2", **OTHER)
        remit(c, TAKEN_ON, "ZZ00T0131C001", [back(c, paid=10)], status="22", **OTHER)
    kind.reopen()
    audit(kind.conn, ON)
    got = [(x["key"], x["cents"]) for x in gaps(kind.conn, "takebacks")]
    assert got == ([] if gap is None else [("ZZ00T0131|2026-03-02|99213", gap)])


# ======================================================== the review's takebacks-2: a takeback of a payment not on file
def _not_on_file(c, case: str) -> None:
    """Testcare reverses (claim status 22) on May 1 a $90 payment of ZZ00T0141C001's 99213 (Mar 2) that no 835 on file
    carries (the 835 that paid it never arrived); `case` says what else is on file."""
    if case == "small_payment_on_file":
        remit(c, PAID_ON, "ZZ00T0141C001", [line(c, paid=5)], status="2", **OTHER)
    elif case == "another_payers_payment_stands":
        remit(c, PAID_ON, "ZZ00T0141C001", [line(c)], **OTHER)
    rev = remit(c, TAKEN_ON, "ZZ00T0141C001", [back(c, paid=0.8 if case == "under_a_dollar" else 90)], status="22")[0]
    if case.startswith("taken_twice"):
        remit(c, "2026-05-03", "ZZ00T0141C001", [back(c)], status="22")
    if case in ("repaid", "taken_twice_then_repaid"):
        remit(c, "2026-05-20", "ZZ00T0141C001", [line(c)])
    elif case == "repaid_with_the_reversal":     # the claim paid again in the reversal's own remittance
        add_claim(c, tk_of(c, rev), "ZZ00T0141C001", [line(c)])
    elif case in ("repaid_off_feed", "taken_twice_then_repaid_off_feed"):   # EMA posted the reversal and a paper check
        ema_line(c, 7141, svc=SVC_DAY, cpt="99213", bill="ZZ00T0141", ins_paid=0, balance=15000)
        payment(c, 7141, "2026-05-03", -9000, svc=SVC_DAY, check="880000141", in_835=1)
        payment(c, 7141, "2026-05-20", 9000, svc=SVC_DAY, check="880000142")


@pytest.mark.parametrize("case,gap", [
    ("reversal_only", 9000),                 # nothing else on file: the $90 taken is on the table
    ("taken_twice", 9000),                   # reversed twice: one payment's worth, never $180
    ("small_payment_on_file", 9000),         # another payer's $5 share on file: a second payer's share, no money back (gate L2)
    ("under_a_dollar", None),                # $0.80 taken: under the $1 the rule counts from
    ("repaid", None),                        # Testcare paid it again ($90, claim status 1) on May 20
    ("repaid_with_the_reversal", None),      # paid again in the reversal's remittance: a repayment, not the payment taken
    ("repaid_off_feed", None),               # EMA posted $90 from the payer on May 20, on a check no 835 on file carries
    ("taken_twice_then_repaid", None),       # each reversal took a payment of its own not on file; the repayment stands
    ("taken_twice_then_repaid_off_feed", None),  # and the paper check after both: no reversal before it took it back
    ("another_payers_payment_stands", None),  # another payer's $90 on file stands: the reversal took Testcare's own payment
])
def test_a_takeback_of_a_payment_no_835_on_file_carries_is_counted(kind, case, gap):
    """Takebacks-2. A payer reverses a payment of a 2026 visit, and the 835 that paid it is not on file (detection's ledger
    counts such a reversal only for the Data tab: it cancels no payment on file, and no item lists it). The reversal took
    back a payment of the payer's own that is not on file, as if that payment were on file: the payment counts as paid and
    the reversal as taken, so with nothing else paid the $90 is money on the table (a gap with its dollars, never dropped),
    and a payment on file that stands (the payer's repayment, on an 835 or a paper check EMA posted, or another payer's
    payment) settles it as it would were the payment on file. The service is worth at least what the payer says it paid:
    a takeback is never more than the payment it takes back. Another payer's $5 share as second payer (claim status 2)
    is no money that came back while under half of the worth (gate L2 of release 2's detection group: $90, where the
    takeback rules read $85 before release 2's merge)."""
    c = kind.conn
    _not_on_file(c, case)
    kind.reopen()
    a = audit(kind.conn, ON)
    got = [(x["key"], x["cents"]) for x in gaps(kind.conn, "takebacks")]
    assert got == ([] if gap is None else [("ZZ00T0141|2026-03-02|99213", gap)])
    assert a["rows"]["takebacks"]["gap_cents"] == (gap or 0)


@pytest.mark.parametrize("pay,rev", [
    ({"cfi": "16"}, {"cfi": None}),          # paid as a Medicare Advantage plan (16), reversed with CLP06 missing
    ({"cfi": "16"}, {"cfi": "CI"}),          # paid as 16, reversed as a commercial plan (CI)
    ({"cfi": "MC"}, {"cfi": None}),          # paid as a Medicaid plan (MC), reversed with CLP06 missing
    ({}, {"payer": None}),                   # reversed with no payer name, the payer id the payment's
    ({}, {"payer": None, "payer_id": None}),  # reversed with no payer id and no name: it takes the payment before it
])
def test_a_reversal_whose_filing_indicator_or_name_differs_takes_its_payers_payment(kind, pay, rev):
    """Takebacks-2, the payer's key. Testcare (payer id TC001) paid $90 on Mar 10 and reversed it on May 1, the reversal's
    filing indicator (CLP06) or payer name missing or other than the payment's. The reversal takes its own payer's payment
    on file, as detection's ledger pairs them (by payer id, else the payer's name; a reversal naming no payer takes any
    payment before it): the $90 is on the table, never read as a payment no 835 on file carries, which left the payment
    on file standing and the line dropped with no trace."""
    c = kind.conn
    remit(c, PAID_ON, "ZZ00T0151C001", [line(c)], **pay)
    remit(c, TAKEN_ON, "ZZ00T0151C001", [back(c)], status="22", **{**pay, **rev})
    kind.reopen()
    a = audit(kind.conn, ON)
    got = [(x["key"], x["cents"]) for x in gaps(kind.conn, "takebacks")]
    assert got == [("ZZ00T0151|2026-03-02|99213", 9000)]
    assert a["rows"]["takebacks"]["gap_cents"] == 9000


@pytest.mark.parametrize("pay,rev,gap", [
    (dict(OTHER), {}, None),                 # Otherplan (OP001) paid: another payer's payment, which stands
    (dict(OTHER, payer=None), {}, None),     # OP001 with no name on file: two ids, nothing says they are one payer
    (dict(OTHER, payer="TESTCARE HEALTH"), {}, 9000),   # OP001 under Testcare's own name: one payer under two ids
    ({}, {"payer_id": "TC002"}, 9000),       # Testcare reversed under another of its ids (TC002), the same name
    ({}, {"payer_id": "TC002", "payer": "Testcare-Health"}, 9000),  # the same name by its letters and digits, case aside
])
def test_a_reversal_under_another_payer_id_takes_the_payment_only_under_the_same_name(kind, pay, rev, gap):
    """Takebacks-2, the payer's key (its review). A $90 payment on Mar 10 under one payer id, its reversal on May 1 under
    another. Two ids under one payer name (its letters and digits, upper case) are one payer: a payer reverses under
    another of its ids, and detection's ledger joins the ids a name carries (tests/test_taken_back.py), so the reversal
    takes that payment and the $90 is on the table. Two ids under two names, or an id with no name on file, are two
    payers: the reversal took a payment of its own no 835 on file carries, and the payment on file stands and settles the
    line, as before."""
    c = kind.conn
    remit(c, PAID_ON, "ZZ00T0153C001", [line(c)], **pay)
    remit(c, TAKEN_ON, "ZZ00T0153C001", [back(c)], status="22", **rev)
    kind.reopen()
    a = audit(kind.conn, ON)
    assert takeback_rows(kind.conn) == ([] if gap is None else [("gap", "ZZ00T0153|2026-03-02|99213", gap, None)])
    assert a["rows"]["takebacks"]["gap_cents"] == (gap or 0)


@pytest.mark.parametrize("rev", [{"cfi": "MC"}, {"cfi": None}, {"payer": None}])
def test_a_repayment_taken_back_again_under_another_filing_indicator_is_no_repayment(kind, rev):
    """Takebacks-1 and -2, the payer's key. Testcare paid $90, took it back on Apr 1 and paid $90 again that day (its usual
    amount is $60), then took the repayment back on May 1 with another filing indicator, or none, or no payer name. The
    repayment is its own payer's, taken back again: nothing stands, and the takeback is worth the $90 its payments say,
    never the $60 a repayment that still stood would set."""
    c = kind.conn
    usual(c, n=4, paid=60)
    remit(c, PAID_ON, "ZZ00T0152C001", [line(c)])
    remit(c, "2026-04-01", "ZZ00T0152C001", [back(c)], status="22")
    remit(c, "2026-04-01", "ZZ00T0152C001", [line(c)])
    remit(c, TAKEN_ON, "ZZ00T0152C001", [back(c)], status="22", **rev)
    kind.reopen()
    audit(kind.conn, ON)
    got = [(x["key"], x["cents"]) for x in gaps(kind.conn, "takebacks")]
    assert got == [("ZZ00T0152|2026-03-02|99213", 9000)]


# ============================ the review of takebacks-2: the taking payer's rows by its payer key in every part of the rule
def usual_as(c, cfi: str, code: str = "99213", paid: float = 90, start: int = 490) -> None:
    """Testcare's usual amount for a code under a filing indicator (its Medicare Advantage plan, CLP06 16, is a payer group
    of its own): four paid one-unit lines."""
    for i in range(4):
        remit(c, "2026-02-05", f"ZZ00T{start + i:04d}C001", [(code, 150, paid, [("CO", "45", 150 - paid)], "2026-02-01")],
              cfi=cfi)


@pytest.mark.parametrize("rev_cfi", ["16", None, "CI"])
def test_a_reversal_under_another_filing_indicator_answered_onto_the_deductible_is_the_patients(kind, rev_cfi):
    """The review of takebacks-2 (b). Testcare's Medicare Advantage plan (CLP06 16) paid $90 on Mar 10. On May 1 it reversed
    the payment, the reversal's filing indicator 16, missing or another, and in the same remittance answered the claim again
    under 16: $0 paid, $90 on the patient's deductible (PR-1). The share the taking payer's answers moved is read by its
    payer id, else name, as its reversal is paired with its payment: the $90 is the patient's, counted apart in the row's
    note (detection lists nothing), never a line the payer owes."""
    c = kind.conn
    remit(c, PAID_ON, "ZZ00T0291C001", [line(c)], cfi="16")
    tk = tk_of(c, remit(c, TAKEN_ON, "ZZ00T0291C001", [back(c)], status="22", cfi=rev_cfi)[0])
    add_claim(c, tk, "ZZ00T0291C001", [("99213", 150, 0, [("CO", "45", 60), ("PR", "1", 90)], SVC_DAY)], cfi="16")
    kind.reopen()
    a = audit(kind.conn, ON)
    assert takeback_rows(kind.conn) == []
    r = a["rows"]["takebacks"]
    assert (r.get("to_patient_n"), r.get("to_patient_cents")) == (1, 9000)


@pytest.mark.parametrize("rev_cfi", ["MC", None])
def test_a_second_payers_share_reversed_under_another_filing_indicator_is_the_first_payers_denial(kind, rev_cfi):
    """The review of takebacks-2 with TB15 (c). Testcare (its usual $90 for 99213) denied the service CO-50 on Mar 10: $0,
    nothing on the patient. Otherplan's Medicaid plan (CLP06 MC) paid $20 as the second payer on Mar 20 and reversed it on
    May 1, the reversal's filing indicator MC or missing. Otherplan's rows are told from Testcare's by payer id, else name,
    whatever filing indicator they carry: its share was owed nothing, and the money is Testcare's denial at its usual $90,
    never a $20 takeback that hides it."""
    c = kind.conn
    usual(c)
    remit(c, "2026-03-10", "ZZ00T0301C001", [("99213", 150, 0, [("CO", "50", 150)], SVC_DAY)])
    remit(c, "2026-03-20", "ZZ00T0301C001", [line(c, paid=20)], status="2", cfi="MC", **OTHER)
    remit(c, TAKEN_ON, "ZZ00T0301C001", [back(c, paid=20)], status="22", cfi=rev_cfi, **OTHER)
    kind.reopen()
    audit(kind.conn, ON)
    assert [(x["category"], x["cents"]) for x in gaps(kind.conn) if x["key"].startswith("ZZ00T0301")] == [
        ("denial_in_window", 9000)]


@pytest.mark.parametrize("rev_cfi", ["16", None])
def test_a_recode_beside_a_reversal_under_another_filing_indicator_paid_the_service_again(kind, rev_cfi):
    """The review of takebacks-2 with TB9 (d). Testcare's Medicare Advantage plan (CLP06 16) paid 11102 $90 on Mar 10; on
    May 1 it reversed the payment, the reversal's filing indicator 16 or missing, and in the same remittance paid the claim
    again as 11104, $90 under 16. The first answer and the recode are the taking payer's by payer id, else name: the
    service was paid again under the code that replaced it, nothing to collect."""
    c = kind.conn
    remit(c, PAID_ON, "ZZ00T0311C001", [line(c, "11102")], cfi="16")
    tk = tk_of(c, remit(c, TAKEN_ON, "ZZ00T0311C001", [back(c, "11102")], status="22", cfi=rev_cfi)[0])
    add_claim(c, tk, "ZZ00T0311C001", [line(c, "11104")], cfi="16")
    kind.reopen()
    audit(kind.conn, ON)
    assert takeback_rows(kind.conn) == []


def test_a_recode_beside_a_reversal_is_read_whatever_filing_indicator_the_newest_takeback_names(kind):
    """The review of takebacks-2 with TB9. Testcare's Medicare Advantage plan (CLP06 16) paid 11102 $90 on Mar 10; on Apr 1
    it reversed it with no filing indicator and paid the claim again as 11104, $90 under 16, in the same remittance (the
    recode). It paid 11102 again on Apr 20 under 16 and took that back on May 1. The recode came with its payer's own
    reversal, whatever filing indicator that payer's newest takeback names: the service was paid again (11104), and the
    later payment and its takeback come to nothing."""
    c = kind.conn
    remit(c, PAID_ON, "ZZ00T0312C001", [line(c, "11102")], cfi="16")
    tk = tk_of(c, remit(c, "2026-04-01", "ZZ00T0312C001", [back(c, "11102")], status="22", cfi=None)[0])
    add_claim(c, tk, "ZZ00T0312C001", [line(c, "11104")], cfi="16")
    remit(c, "2026-04-20", "ZZ00T0312C001", [line(c, "11102")], cfi="16")
    remit(c, TAKEN_ON, "ZZ00T0312C001", [back(c, "11102")], status="22", cfi="16")
    kind.reopen()
    audit(kind.conn, ON)
    assert takeback_rows(kind.conn) == []


def test_a_reversal_under_another_filing_indicator_answered_again_with_a_denial_is_the_denials_money(kind):
    """The review of takebacks-2 with TB10. Testcare's Medicare Advantage plan (CLP06 16, its usual $90 for 99213) paid $90
    on Mar 10; on May 1 it reversed the payment with no filing indicator and, in the same remittance, denied the service
    again under 16 ($0, CO-50). The denial is the taking payer's new answer by payer id, else name: the money is the denial
    rule's line, never a takeback beside it."""
    c = kind.conn
    usual_as(c, "16")
    remit(c, PAID_ON, "ZZ00T0321C001", [line(c)], cfi="16")
    tk = tk_of(c, remit(c, TAKEN_ON, "ZZ00T0321C001", [back(c)], status="22", cfi=None)[0])
    add_claim(c, tk, "ZZ00T0321C001", [("99213", 150, 0, [("CO", "50", 150)], SVC_DAY)], cfi="16")
    kind.reopen()
    audit(kind.conn, ON)
    assert [(x["category"], x["cents"]) for x in gaps(kind.conn) if x["key"].startswith("ZZ00T0321")] == [
        ("denial_in_window", 9000)]


def test_the_first_payers_denial_reversed_under_another_filing_indicator_no_longer_stands(kind):
    """The review of takebacks-2 with TB15. Testcare's Medicare Advantage plan (CLP06 16) denied the service CO-50 on Mar 5
    and reversed that denial on Apr 1 with no filing indicator, no answer of it since; Otherplan paid $40 as the second
    payer on Mar 20 and took it back on May 1. A reversal undoes its own payer's answer by payer id, else name: the denial
    no longer stands, Otherplan owed its share, and its takeback is the money ($40), as when the denial is reversed under
    its own filing indicator (TB15's co50_undone)."""
    c = kind.conn
    usual(c)
    remit(c, "2026-03-05", "ZZ00T0331C001", [("99213", 150, 0, [("CO", "50", 150)], SVC_DAY)], cfi="16")
    remit(c, "2026-04-01", "ZZ00T0331C001", [("99213", -150, 0, [("CO", "50", -150)], SVC_DAY)], status="22", cfi=None)
    remit(c, "2026-03-20", "ZZ00T0331C001", [("99213", 150, 40, [("CO", "45", 110)], SVC_DAY)], status="2", **OTHER)
    remit(c, TAKEN_ON, "ZZ00T0331C001", [("99213", -150, -40, [("CO", "45", -110)], SVC_DAY)], status="22", **OTHER)
    kind.reopen()
    audit(kind.conn, ON)
    assert [(x["category"], x["cents"]) for x in gaps(kind.conn) if x["key"].startswith("ZZ00T0331")] == [
        ("taken_back_in_window", 4000)]


def test_one_payer_answering_as_first_and_second_payer_keeps_its_takeback(kind):
    """The review of takebacks-2 with TB15. One payer id and name answered the service twice: Testcare's Medicare Advantage
    plan (CLP06 16) denied it CO-50 on Mar 5, and its Medicaid plan (MC) paid $40 as the second payer on Mar 20 and took
    that back on May 1. By payer id and name both answers are one payer's (detection's once.second_share_correct tells the
    first payer from the second by name, and cannot either): which answer is the first payer's is not known, so TB15 does
    not apply and the takeback stays a line, counted, never dropped."""
    c = kind.conn
    usual(c)
    remit(c, "2026-03-05", "ZZ00T0341C001", [("99213", 150, 0, [("CO", "50", 150)], SVC_DAY)], cfi="16")
    remit(c, "2026-03-20", "ZZ00T0341C001", [("99213", 150, 40, [("CO", "45", 110)], SVC_DAY)], status="2", cfi="MC")
    remit(c, TAKEN_ON, "ZZ00T0341C001", [("99213", -150, -40, [("CO", "45", -110)], SVC_DAY)], status="22", cfi="MC")
    kind.reopen()
    audit(kind.conn, ON)
    assert [(x["category"], x["cents"]) for x in gaps(kind.conn) if x["key"].startswith("ZZ00T0341")] == [
        ("taken_back_in_window", 4000)]


@pytest.mark.parametrize("held", [False, True])
def test_one_service_under_two_codes_reversed_under_another_filing_indicator_is_one_takeback(kind, held):
    """The review of takebacks-2 with TB14. Testcare's Medicare Advantage plan (CLP06 16) paid 17311 $200 on Mar 10 and
    reversed it on May 1 with no filing indicator, the reversal carrying the billed code 17312 in SVC06. The reversal is
    matched with its payer's payment by payer id, else name: one service under two codes, one takeback of $200 under
    17311, held by the TAKEBACK item of the paying line."""
    c = kind.conn
    pay = remit(c, PAID_ON, "ZZ00T0351C001", [line(c, "17311", paid=200, charge=300)], cfi="16")[0]
    billed_as(c, remit(c, TAKEN_ON, "ZZ00T0351C001", [back(c, "17311", paid=200, charge=300)], status="22", cfi=None)[0], "17312")
    if held:
        add_item(c, "F-cfi-svc06", signal="TAKEBACK", category="takeback", line_key=pay, patient_control_number="ZZ00T0351C001",
                 service_date=SVC_DAY, procedure_code="17311", payment_date=TAKEN_ON)
    kind.reopen()
    audit(kind.conn, ON)
    assert takeback_rows(kind.conn) == [("listed" if held else "gap", "ZZ00T0351|2026-03-02|17311", 20000,
                                         "F-cfi-svc06" if held else None)]


@pytest.mark.parametrize("wkind", ["file", "compact"])
def test_detection_and_the_audit_read_a_reversal_under_another_payer_id_of_the_same_name_alike(tmp_path, wkind):
    """The review of takebacks-2 (a), read by detection and by the audit. Testcare (TC001) paid C024's visit $117.60 on May
    20 and reversed it on Jun 10 under another of its payer ids (TC002), the same name. Detection's ledger takes the payment
    back and lists a TAKEBACK in Work now; the audit counts the same $117.60, listed by it."""
    w = World(tmp_path, wkind)
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60"), "20260301", **TESTCARE)
    w.remit([visit_paid(f"{WORLD_BILL}C024", payer_ctl="PC300B")], "20260520", **TESTCARE)
    w.remit([visit_reversed(f"{WORLD_BILL}C024", payer_ctl="PC300B")], "20260610", payer="TESTCARE HEALTH", payer_id="TC002")
    assert _both_read(w) == ([("TAKEBACK", "work_now")], [("listed", "taken_back_in_window", 11760)])
    w.store.close()


@pytest.mark.parametrize("wkind", ["file", "compact"])
@pytest.mark.parametrize("cfi", ["16", ""])
def test_detection_and_the_audit_read_a_reversal_answered_onto_the_deductible_alike(tmp_path, wkind, cfi):
    """The review of takebacks-2 (b), read by both. Testcare's Medicare Advantage plan (CLP06 16) paid C017's visit $117.60
    on May 20; on Jun 10 it reversed it (CLP06 16, or none) and answered it again under 16 in the same remittance: $0 paid,
    all of it on the patient's deductible. Detection lists nothing, and the audit counts no line either."""
    w = World(tmp_path, wkind)
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60"), "20260301", **TESTCARE)
    w.remit([_answer_as(f"{WORLD_BILL}C017", "1", "223.65", "117.60",
                        sv("99214", "223.65", "117.60", 1, "CAS*CO*45*106.05~", allowed="117.60"), "16")], "20260520", **TESTCARE)
    w.remit([_answer_as(f"{WORLD_BILL}C017", "22", "-223.65", "-117.60",
                        sv("99214", "-223.65", "-117.60", -1, "CAS*CO*45*-106.05~"), cfi),
             _answer_as(f"{WORLD_BILL}C017", "1", "223.65", "0.00",
                        sv("99214", "223.65", "0.00", 1, "CAS*CO*45*106.05~CAS*PR*1*117.60~", allowed="117.60"), "16", ctl="PC2",
                        patient="117.60")], "20260610", **TESTCARE)
    assert _both_read(w) == ([], [])
    w.store.close()


# ============== the third review of takebacks-2: a reversal under another id and name of the payer's company, by claim number
UMR = dict(payer="UNITED MEDICAL RESOURCES", payer_id="UMR01")
WAUSAU = dict(payer="WAUSAU", payer_id="WAUS1")
PAYERS = {"umr": UMR, "wausau": WAUSAU, "aetna": dict(payer="AETNA", payer_id="AETN1"),
          "anthem": dict(payer="ANTHEM", payer_id="00660"), "anthem_bc": dict(payer="ANTHEM BLUE CROSS", payer_id="ANTHM")}


def claim_number(c, line_key: str, number: str | None) -> None:
    """The payer's own claim number (CLP07) on the claim of a line."""
    c.execute("UPDATE claims SET payer_claim_control_number = ? WHERE claim_key = (SELECT claim_key FROM lines WHERE line_key = ?)",
              (number, line_key))
    c.commit()


@pytest.mark.parametrize("pay,rev,paid_number,number,taken,gap", [
    ("umr", "wausau", "PC300B", "PC300B", 90, 9000),        # UMR's administrator reverses under its former name, naming
                                                            # UMR's claim number
    ("umr", "wausau", "PC300B", "PC300X", 90, None),        # another claim number: another version's payment, UMR's stands
    ("umr", "wausau", "PC300B", None, 90, None),            # the reversal names none: two ids under two names, two payers
    ("umr", "wausau", None, None, 90, None),                # neither names one: two payers, as before
    ("umr", "aetna", "PC300B", "PC300B", 90, None),         # another company, whatever claim number it names
    ("umr", "anthem", "PC300B", "PC300B", 90, None),        # another company
    ("umr", "wausau", "PC300B", "PC300B", 50, None),        # another amount: no payment of the reversal's own, UMR's stands
    ("anthem_bc", "anthem", "PC300B", "PC300B", 90, 9000),  # two names of one payer group under two ids, one claim number
    ("anthem_bc", "anthem", "PC300B", "PC300X", 90, None),  # the same names, another claim number
])
def test_a_reversal_under_another_id_and_name_of_the_company_takes_the_payment_whose_claim_number_it_names(
        kind, pay, rev, paid_number, number, taken, gap):
    """The third review of takebacks-2. A $90 payment on Mar 10 under one payer id and name, its claim number PC300B; on
    May 1 a reversal under another id and another name. Two ids under two names are two payers, unless the reversal names
    the payment's own claim number within one payer company (detect.payer_company with LEDGER_COMPANIES: UMR is
    UnitedHealthcare's, and its administrator reverses under its former name, Wausau), as detection's ledger pairs it:
    then it takes the payment of its own amount made before it, and the $90 is on the table (it was read as cancelling a
    payment no 835 carries, and the payment on file settled the line with no trace). Another claim number, another
    company or another amount pair nothing: the reversal took a payment of its own no 835 on file carries, and the payment
    on file stands and settles the line."""
    c = kind.conn
    claim_number(c, remit(c, PAID_ON, "ZZ00T0401C001", [line(c)], **PAYERS[pay])[0], paid_number)
    claim_number(c, remit(c, TAKEN_ON, "ZZ00T0401C001", [back(c, paid=taken)], status="22", **PAYERS[rev])[0], number)
    kind.reopen()
    a = audit(kind.conn, ON)
    assert takeback_rows(kind.conn) == ([] if gap is None else [("gap", "ZZ00T0401|2026-03-02|99213", gap, None)])
    assert a["rows"]["takebacks"]["gap_cents"] == (gap or 0)


@pytest.mark.parametrize("case,gap", [
    ("paid_after", None),                    # UMR's payment of that claim number came after the reversal: never taken by it
    ("repaid", None),                        # UMR paid it again on May 20: the service is paid
    ("paid_twice", None),                    # UMR paid it twice under the claim number: the reversal took one, one stands
    ("own_payment_first", 6000),             # Wausau's own $30 payment first, then UMR's of the claim number: $60 more
])
def test_a_reversal_by_claim_number_within_the_company_takes_only_what_stands_before_it(kind, case, gap):
    """The third review of takebacks-2, the edges. Wausau (WAUS1) reverses $90 on May 1 naming UMR's claim number PC300B.
    It takes a payment of the company made before it (never one made after), a payment again settles it, a second payment
    of the claim number stands beside the one it took, and what its own payer's payments on file stand at is taken first."""
    c = kind.conn
    pay_on = "2026-05-05" if case == "paid_after" else PAID_ON
    if case == "own_payment_first":         # $30 Wausau paid of the service before, under no claim number
        remit(c, "2026-03-05", "ZZ00T0402C001", [line(c, paid=30)], **WAUSAU)
    claim_number(c, remit(c, pay_on, "ZZ00T0402C001", [line(c)], **UMR)[0], "PC300B")
    if case == "paid_twice":
        claim_number(c, remit(c, "2026-03-20", "ZZ00T0402C001", [line(c)], **UMR)[0], "PC300B")
    claim_number(c, remit(c, TAKEN_ON, "ZZ00T0402C001", [back(c)], status="22", **WAUSAU)[0], "PC300B")
    if case == "repaid":
        remit(c, "2026-05-20", "ZZ00T0402C001", [line(c)], **UMR)
    kind.reopen()
    audit(kind.conn, ON)
    assert takeback_rows(kind.conn) == ([] if gap is None else [("gap", "ZZ00T0402|2026-03-02|99213", gap, None)])


@pytest.mark.parametrize("wkind", ["file", "compact"])
@pytest.mark.parametrize("pay,rev,number,want", [
    ("umr", "wausau", "PC300B", ([("TAKEBACK", "work_now")], [("listed", "taken_back_in_window", 11760)])),
    ("umr", "wausau", "PC300X", ([], [])),
    ("umr", "aetna", "PC300B", ([], [])),
    ("anthem_bc", "anthem", "PC300B", ([("TAKEBACK", "work_now")], [("listed", "taken_back_in_window", 11760)])),
])
def test_detection_and_the_audit_read_a_reversal_by_claim_number_within_the_company_alike(tmp_path, wkind, pay, rev, number,
                                                                                         want):
    """The third review of takebacks-2, read by detection and by the audit (tests/test_fx_ledger.py's Wausau for UMR). UMR
    (UMR01) paid C024's visit $117.60 on May 20, its claim number PC300B; on Jun 10 Wausau (WAUS1) reversed it naming
    PC300B. Detection's ledger pairs the two by the claim number within one company and lists a TAKEBACK in Work now; the
    audit counts the same $117.60, listed by it. The same for Anthem Blue Cross (ANTHM) paying and Anthem (00660)
    reversing. Another claim number, or another company, pairs nothing in either."""
    w = World(tmp_path, wkind)
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60"), "20260301", **PAYERS[pay])
    w.remit([visit_paid(f"{WORLD_BILL}C024", payer_ctl="PC300B")], "20260520", **PAYERS[pay])
    w.remit([visit_reversed(f"{WORLD_BILL}C024", payer_ctl=number)], "20260610", **PAYERS[rev])
    assert _both_read(w) == want
    w.store.close()


# ============ the fourth review of takebacks-2: the paying payer answers as the taker after its company's reversal
@pytest.mark.parametrize("after,want,to_patient", [
    ("deductible", [], 9000),                          # $0, the $90 on the deductible (PR-1): the patient's, apart
    ("coinsurance", [], 5000),                         # $40 paid again, $50 on the coinsurance (PR-2): the patient's
    ("co50", [("denial_in_window", 9000)], 0),         # $0, CO-50: its denial is the money, the denial rule's line
    ("pr204", [], 9000),                               # $0, PR-204 (not covered by the plan): the patient's, apart
    ("nothing", [("taken_back_in_window", 9000)], 0),  # no new answer: the $90 Wausau took is on the table, as before
])
def test_the_paying_payers_new_answer_after_its_companys_reversal_is_the_taking_payers(kind, after, want, to_patient):
    """The fourth review of takebacks-2. UMR (UMR01, its usual $90 for 99213) paid $90 on Mar 10, its claim number
    PC300B; on May 1 Wausau (WAUS1), the name its administrator reverses under, reversed it naming PC300B, which takes
    UMR's payment (the third review); on May 20 UMR answered the service again in a remittance of its own. The payer of
    a payment its company's reversal took by claim number is the taking payer too, in the share its new answers moved
    and in TB10, as detection reads UMR's new answer as the work (no TAKEBACK beside it): its deductible or coinsurance
    is the patient's, counted apart, and its denial is the denial rule's line. Read by Wausau's payer key alone, UMR's
    answer was nobody's, and the $90 (or the $50 it did not pay again) was a gap."""
    c = kind.conn
    usual(c, payer=UMR["payer"], payer_id=UMR["payer_id"])
    claim_number(c, remit(c, PAID_ON, "ZZ00T0421C001", [line(c)], **UMR)[0], "PC300B")
    claim_number(c, remit(c, TAKEN_ON, "ZZ00T0421C001", [back(c)], status="22", **WAUSAU)[0], "PC300B")
    again = {"deductible": (0, [("PR", "1", 90), ("CO", "45", 60)]),
             "coinsurance": (40, [("PR", "2", 50), ("CO", "45", 60)]),
             "co50": (0, [("CO", "50", 150)]), "pr204": (0, [("PR", "204", 150)])}.get(after)
    if again:
        remit(c, "2026-05-20", "ZZ00T0421C001", [("99213", 150, again[0], again[1], SVC_DAY)], **UMR)
    kind.reopen()
    a = audit(kind.conn, ON)
    assert [(x["category"], x["cents"]) for x in gaps(kind.conn) if x["key"].startswith("ZZ00T0421")] == want
    r = a["rows"]["takebacks"]
    assert (r.get("to_patient_n") or 0, r.get("to_patient_cents") or 0) == ((1, to_patient) if to_patient else (0, 0))


def test_another_payers_reversal_by_claim_number_never_makes_its_payer_the_takers(kind):
    """The fourth review of takebacks-2, the edge: only the taking payer's own takebacks make the payer of a payment
    they took by claim number a taker. UMR paid $90 on Mar 10 (PC300B) and Wausau reversed it on Apr 1 naming PC300B;
    Testcare paid $90 as the first payer on Apr 5 and took it back on May 1 (the newest takeback: Testcare is the
    taker). On May 20 UMR answered the service as the second payer, $90 on the coinsurance. That is no answer of
    Testcare's, and detection keeps its TAKEBACK in Work now: the $90 Testcare took is still owed, never the
    patient's."""
    c = kind.conn
    claim_number(c, remit(c, PAID_ON, "ZZ00T0422C001", [line(c)], **UMR)[0], "PC300B")
    claim_number(c, remit(c, "2026-04-01", "ZZ00T0422C001", [back(c)], status="22", **WAUSAU)[0], "PC300B")
    remit(c, "2026-04-05", "ZZ00T0422C001", [line(c)], **TESTCARE)
    remit(c, TAKEN_ON, "ZZ00T0422C001", [back(c)], status="22", **TESTCARE)
    remit(c, "2026-05-20", "ZZ00T0422C001", [("99213", 150, 0, [("PR", "2", 90), ("CO", "45", 60)], SVC_DAY)],
          status="2", **UMR)
    kind.reopen()
    a = audit(kind.conn, ON)
    assert [(x["category"], x["cents"]) for x in gaps(kind.conn) if x["key"].startswith("ZZ00T0422")] == [
        ("taken_back_in_window", 9000)]
    assert (a["rows"]["takebacks"].get("to_patient_n") or 0) == 0


@pytest.mark.parametrize("wkind", ["file", "compact"])
def test_detection_and_the_audit_read_another_payers_takeback_after_a_reversal_by_claim_number_alike(tmp_path, wkind):
    """The edge above, read by both. UMR paid C024's visit $117.60 on Apr 20 (PC300B) and Wausau reversed it on May 1
    naming PC300B; Testcare paid it as the first payer on May 5 and took that back on Jun 10; on Jun 20 UMR answered it
    as the second payer, all of it on the coinsurance. Detection lists Testcare's TAKEBACK in Work now; the audit counts
    the same $117.60, listed by it, never the patient's."""
    w = World(tmp_path, wkind)
    pcn = f"{WORLD_BILL}C024"
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60"), "20260301", **UMR)
    w.remit([visit_paid(pcn, payer_ctl="PC300B")], "20260420", **UMR)
    w.remit([visit_reversed(pcn, payer_ctl="PC300B")], "20260501", **WAUSAU)
    w.remit([visit_paid(pcn, payer_ctl="TC9")], "20260505", **TESTCARE)
    w.remit([visit_reversed(pcn, payer_ctl="TC9")], "20260610", **TESTCARE)
    second = sv("99214", "223.65", "0.00", 1, "CAS*PR*2*117.60~CAS*CO*45*106.05~")
    w.remit([_answer_as(pcn, "2", "223.65", "0.00", second, "12", ctl="PC300C", patient="117.60")], "20260620", **UMR)
    assert _both_read(w) == ([("TAKEBACK", "work_now")], [("listed", "taken_back_in_window", 11760)])
    w.store.close()


@pytest.mark.parametrize("wkind", ["file", "compact"])
@pytest.mark.parametrize("after,want", [
    ("deductible", ([], [])),
    ("coinsurance", ([], [])),
    ("co50", ([("DENIED_MEDICAL_NECESSITY", "work_now")], [("listed", "denial_in_window", 11760)])),
    ("deductible_with_the_reversal", ([], [])),
])
def test_detection_and_the_audit_read_the_paying_payers_new_answer_after_its_companys_reversal_alike(
        tmp_path, wkind, after, want):
    """The fourth review of takebacks-2, read by detection and by the audit. UMR (UMR01) paid C024's visit $117.60 on
    May 20 (PC300B); on Jun 10 Wausau (WAUS1) reversed it naming PC300B; on Jun 20 UMR answered it again in its own
    remittance: $0 on the deductible, $57.60 with $60 of coinsurance, or $0 with CO-50. Detection reads UMR's new
    answer as the work: nothing listed for the patient's share, the denial listed in Work now. The audit reads it as the
    taking payer's: no line for the patient's share, and the denial rule's $117.60, listed by the denial. The same when
    Wausau's own remittance carries the new answer onto the deductible beside its reversal."""
    w = World(tmp_path, wkind)
    pcn = f"{WORLD_BILL}C024"
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60"), "20260301", **UMR)
    w.remit([visit_paid(pcn, payer_ctl="PC300B")], "20260520", **UMR)
    paid, cas, patient = {"coinsurance": ("57.60", "CAS*PR*2*60.00~CAS*CO*45*106.05~", "60.00"),
                          "co50": ("0.00", "CAS*CO*50*223.65~", "0.00")}.get(
        after, ("0.00", "CAS*PR*1*117.60~CAS*CO*45*106.05~", "117.60"))
    again = _answer_as(pcn, "1", "223.65", paid, sv("99214", "223.65", paid, 1, cas), "12", ctl="PC300C",
                       patient=patient)
    if after == "deductible_with_the_reversal":
        w.remit([visit_reversed(pcn, payer_ctl="PC300B"), again], "20260610", **WAUSAU)
    else:
        w.remit([visit_reversed(pcn, payer_ctl="PC300B")], "20260610", **WAUSAU)
        w.remit([again], "20260620", **UMR)
    assert _both_read(w) == want
    w.store.close()


@pytest.mark.parametrize("after,want,to_patient", [
    ("co50", [("denial_in_window", 9000)], 0),   # $0, CO-50 beside the reversal: its denial is the money
    ("pr204", [], 9000),                         # $0, PR-204 beside it: the patient's, counted apart
    ("deductible", [], 9000),                    # the deductible beside it: the patient's, as before
])
def test_a_new_answer_beside_a_reversal_by_claim_number_stands(kind, after, want, to_patient):
    """The fourth review of takebacks-2, TB10 beside the reversal. UMR paid $90 on Mar 10 (PC300B); on May 1 Wausau
    reversed it naming PC300B and, in the same remittance, answered the service again itself: $0 with CO-50, PR-204 or
    the deductible. The reversal undoes the payment it took by claim number, as the states pair it (the reasons it
    negates, the payment it takes back), never its own new answer beside it: that answer stands, and TB10 reads it (its
    denial the denial rule's line, its PR-204 the patient's). Read as undoing its own new answer, no answer stood: the
    takeback stood beside the denial, and the PR-204 was a $90 gap."""
    c = kind.conn
    usual(c, payer=WAUSAU["payer"], payer_id=WAUSAU["payer_id"])
    claim_number(c, remit(c, PAID_ON, "ZZ00T0423C001", [line(c)], **UMR)[0], "PC300B")
    rev = remit(c, TAKEN_ON, "ZZ00T0423C001", [back(c)], status="22", **WAUSAU)[0]
    claim_number(c, rev, "PC300B")
    adj = {"co50": [("CO", "50", 150)], "pr204": [("PR", "204", 150)],
           "deductible": [("PR", "1", 90), ("CO", "45", 60)]}
    add_claim(c, tk_of(c, rev), "ZZ00T0423C001", [("99213", 150, 0, adj[after], SVC_DAY)], **WAUSAU)
    kind.reopen()
    a = audit(kind.conn, ON)
    assert [(x["category"], x["cents"]) for x in gaps(kind.conn) if x["key"].startswith("ZZ00T0423")] == want
    r = a["rows"]["takebacks"]
    assert (r.get("to_patient_n") or 0, r.get("to_patient_cents") or 0) == ((1, to_patient) if to_patient else (0, 0))


@pytest.mark.parametrize("wkind", ["file", "compact"])
@pytest.mark.parametrize("after,want", [
    ("pr204", ([("DENIED_PLAN_EXCLUSION", "cant_check")], [])),
    ("co50", ([("DENIED_MEDICAL_NECESSITY", "work_now")], [("listed", "taken_back_in_window", 11760)])),
])
def test_detection_and_the_audit_read_a_new_answer_beside_a_reversal_by_claim_number_alike(tmp_path, wkind, after,
                                                                                            want):
    """The fourth review of takebacks-2, read by both. UMR paid C024's visit $117.60 on May 20 (PC300B); on Jun 10
    Wausau's own remittance carried its reversal naming PC300B and its own new answer of the visit, $0 with PR-204 or
    CO-50. Detection reads the new answer as the work: the plan's exclusion on the patient, or the denial in Work now.
    The audit reads it as TB10 does: the PR-204 is the patient's, no line (a $117.60 gap before); the CO-50 is a denial
    no usual amount of Wausau's sizes, so what was taken stays the line, listed by the denial's item."""
    w = World(tmp_path, wkind)
    pcn = f"{WORLD_BILL}C024"
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60"), "20260301", **UMR)
    w.remit([visit_paid(pcn, payer_ctl="PC300B")], "20260520", **UMR)
    cas = "CAS*PR*204*223.65~" if after == "pr204" else "CAS*CO*50*223.65~"
    again = _answer_as(pcn, "1", "223.65", "0.00", sv("99214", "223.65", "0.00", 1, cas), "12", ctl="PC300C")
    w.remit([visit_reversed(pcn, payer_ctl="PC300B"), again], "20260610", **WAUSAU)
    assert _both_read(w) == want
    w.store.close()


# ============ the fifth review of takebacks-2: the paying payer's recode after its company's reversal is the taker's (TB9)
def _recoded_by_number(c, case: str) -> None:
    """UMR (UMR01) paid ZZ00T0431C001's 11102 $90 on Mar 10 (Mar 2), its claim number PC300B, with the visit (99213) beside
    it where the claim is answered again whole; on Apr 1 Wausau (WAUS1), the name its administrator reverses under,
    reversed it naming PC300B (UMR itself on the `_by_umr` cases). `case` says what came with or after the reversal."""
    whole = not case.startswith("beside")
    rev = UMR if case.endswith("_by_umr") else WAUSAU
    first = [line(c, "11102")] + ([line(c, "99213")] if whole else [])
    claim_number(c, remit(c, PAID_ON, "ZZ00T0431C001", first, **UMR)[0], "PC300B")
    taken = [back(c, "11102")] + ([back(c, "99213")] if whole else [])
    r = remit(c, "2026-04-01", "ZZ00T0431C001", taken, status="22", **rev)[0]
    claim_number(c, r, "PC300B")
    if case == "beside_denied":                 # the new code denied ($0) beside the reversal: nothing paid it again
        add_claim(c, tk_of(c, r), "ZZ00T0431C001", [("11104", 150, 0, [("CO", "97", 150)], SVC_DAY)], **rev)
    elif not whole:                             # the reversal's own remittance answers the claim again as 11104
        add_claim(c, tk_of(c, r), "ZZ00T0431C001", [line(c, "11104")], **rev)
    else:                                       # UMR answers the claim again whole on Apr 20, 11102 as 11104 beside the visit
        remit(c, "2026-04-20", "ZZ00T0431C001", [line(c, "11104"), line(c, "99213")], **UMR)
    if case == "another_payers_newest":         # Testcare pays 11102 as the first payer, then takes it back (the newest)
        remit(c, "2026-04-25", "ZZ00T0431C001", [line(c, "11102")], **TESTCARE)
        remit(c, TAKEN_ON, "ZZ00T0431C001", [back(c, "11102")], status="22", **TESTCARE)


@pytest.mark.parametrize("case,gap", [
    ("beside", None),                        # Wausau's remittance pays it again as 11104 beside its reversal: paid again
    ("beside_by_umr", None),                 # UMR reverses and recodes it itself: the same, as before
    ("whole_again", None),                   # UMR answers the claim again whole after Wausau's reversal: paid as 11104
    ("whole_again_by_umr", None),            # the same after its own reversal, as before
    ("beside_denied", 9000),                 # 11104 denied beside Wausau's reversal: nothing paid the service again
    ("another_payers_newest", 9000),         # Testcare's takeback is the newest: UMR's recode is no answer of Testcare's
])
def test_the_paying_payers_recode_after_its_companys_reversal_paid_the_service_again(kind, case, gap):
    """The fifth review of takebacks-2, TB9. UMR paid 11102 $90 on Mar 10 (PC300B) and Wausau reversed it on Apr 1 naming
    PC300B, which takes UMR's payment (the third review). The payer of a payment one of the taking payer's takebacks took
    by claim number answers as the taking payer in the recode too (as in the share moved and TB10: the fourth review):
    Wausau's remittance paying the claim again as 11104 beside its reversal, or UMR answering the claim again whole after
    it (11102 as 11104 beside the visit), paid the service again, as when UMR reverses it itself. Read by Wausau's payer
    key alone, the claim UMR paid was no claim of the taking payer's, and the $90 was a gap. A new code denied pays
    nothing, and when another payer's takeback is the newest (Testcare's), UMR's recode is no answer of that payer's:
    detection keeps Testcare's TAKEBACK in Work now, and the $90 stays."""
    c = kind.conn
    _recoded_by_number(c, case)
    kind.reopen()
    audit(kind.conn, ON)
    assert takeback_rows(kind.conn) == ([] if gap is None else [("gap", "ZZ00T0431|2026-03-02|11102", gap, None)])


def _c024(status: str, ctl: str, *services: tuple[str, str, str]) -> str:
    """C024's claim of a remittance file (CLP06 12, the payer's claim number `ctl`): each service (code, charge, paid), the
    rest of its charge CO-45; its amounts below zero for a reversal (claim status 22)."""
    neg = "-" if status == "22" else ""
    lines = "".join(sv(code, f"{neg}{charge}", f"{neg}{paid}", -1 if neg else 1,
                       f"CAS*CO*45*{neg}{float(charge) - float(paid):.2f}~", allowed=None if neg else paid)
                    for code, charge, paid in services)
    total = [f"{neg}{sum(float(s[i]) for s in services):.2f}" for i in (1, 2)]
    return _answer_as(f"{WORLD_BILL}C024", status, total[0], total[1], lines, "12", ctl=ctl)


@pytest.mark.parametrize("wkind", ["file", "compact"])
@pytest.mark.parametrize("case,want", [
    ("beside", ([("TAKEBACK", "done")], [])),
    ("beside_by_umr", ([("TAKEBACK", "done")], [])),
    ("whole_again", ([("TAKEBACK", "done")], [])),
    ("whole_again_by_umr", ([("TAKEBACK", "done")], [])),
    ("another_payers_newest", ([("TAKEBACK", "done"), ("TAKEBACK", "work_now")], [("listed", "taken_back_in_window", 9000)])),
])
def test_detection_and_the_audit_read_the_paying_payers_recode_after_its_companys_reversal_alike(tmp_path, wkind, case,
                                                                                                  want):
    """The fifth review of takebacks-2, TB9, read by detection and by the audit. UMR (UMR01) paid C024 on Apr 20, its claim
    number PC300B: the visit (99214, $117.60), or 11102 ($90) beside it; on May 1 Wausau (WAUS1) reversed it naming PC300B
    (UMR itself on the `_by_umr` cases). Wausau's remittance answered the visit again as 99213 at $80 beside its reversal,
    or UMR answered the claim again whole on May 3, 11102 as 11104 beside the visit. Detection reads the service paid
    again under its new code (its TAKEBACK done: part of a correction), and the audit lists nothing, as when UMR reverses
    it itself (it counted a gap of what was taken, $117.60 or $90). When Testcare then paid 11102 as the first payer on
    May 5 and took it back on Jun 10 (the newest takeback), detection keeps Testcare's TAKEBACK in Work now, and the
    audit lists the same $90."""
    w = World(tmp_path, wkind)
    pcn = f"{WORLD_BILL}C024"
    rev = UMR if case.endswith("_by_umr") else WAUSAU
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60") + clean_visits(40, 25, "99213", "223.65", "80.00")
            + clean_visits(70, 25, "11102", "150.00", "90.00") + clean_visits(100, 25, "11104", "150.00", "90.00"), "20260301",
            **UMR)
    if case.startswith("beside"):
        w.remit([visit_paid(pcn, payer_ctl="PC300B")], "20260420", **UMR)
        w.remit([visit_reversed(pcn, payer_ctl="PC300B"),
                 visit_paid(pcn, paid="80.00", code="99213", charge="223.65", payer_ctl="PC300C")], "20260501", **rev)
    else:
        visit = ("99214", "223.65", "117.60")
        w.remit([_c024("1", "PC300B", ("11102", "150.00", "90.00"), visit)], "20260420", **UMR)
        w.remit([_c024("22", "PC300B", ("11102", "150.00", "90.00"), visit)], "20260501", **rev)
        w.remit([_c024("1", "PC300C", ("11104", "150.00", "90.00"), visit)], "20260503", **UMR)
    if case == "another_payers_newest":
        w.remit([_c024("1", "TC9", ("11102", "150.00", "90.00"))], "20260505", **TESTCARE)
        w.remit([_c024("22", "TC9", ("11102", "150.00", "90.00"))], "20260610", **TESTCARE)
    assert _both_read(w) == want
    w.store.close()


# ============ the fifth review of takebacks-2: a repayment its company's reversal took again by claim number (the price)
@pytest.mark.parametrize("first_rev,again_rev,number,gap", [
    ("wausau", "wausau", "PC300C", 9000),    # Wausau took UMR's repayment again naming PC300C: nothing of UMR's stands
    ("umr", "umr", "PC300C", 9000),          # UMR took both back itself: the same, as before
    ("umr", "wausau", "PC300C", 9000),       # UMR took the first back itself, Wausau the repayment by its claim number
    ("wausau", "wausau", "PC300X", None),    # the second reversal names another claim number: no payment of UMR's taken
    ("wausau", None, None, None),            # the repayment not taken again: paid again, nothing owed
])
def test_a_repayment_its_companys_reversal_took_again_by_claim_number_is_no_repayment(kind, first_rev, again_rev, number,
                                                                                     gap):
    """The fifth review of takebacks-2, the price. UMR (UMR01, its usual $60 for 99213) paid $90 on Mar 10 (PC300B) and
    Wausau (WAUS1) reversed it on Apr 1 naming PC300B; UMR paid $90 again on Apr 20 (PC300C) and Wausau reversed that on
    May 1 naming PC300C. A payment its own payer took back after it is no payment again (nothing of that payer stands,
    and its own payments say the price: takebacks-1), and so is one its company's reversal took by the claim number it
    names: the takeback is worth the $90 UMR's payments say, as when UMR takes both back itself. Read as standing, UMR's
    repayment set the price at its usual $60. A reversal naming another claim number takes no payment of UMR's: the
    repayment stands and settles the line."""
    c = kind.conn
    usual(c, payer=UMR["payer"], payer_id=UMR["payer_id"], paid=60)
    claim_number(c, remit(c, PAID_ON, "ZZ00T0441C001", [line(c)], **UMR)[0], "PC300B")
    claim_number(c, remit(c, "2026-04-01", "ZZ00T0441C001", [back(c)], status="22", **PAYERS[first_rev])[0], "PC300B")
    claim_number(c, remit(c, "2026-04-20", "ZZ00T0441C001", [line(c)], **UMR)[0], "PC300C")
    if again_rev:
        claim_number(c, remit(c, TAKEN_ON, "ZZ00T0441C001", [back(c)], status="22", **PAYERS[again_rev])[0], number)
    kind.reopen()
    audit(kind.conn, ON)
    assert takeback_rows(kind.conn) == ([] if gap is None else [("gap", "ZZ00T0441|2026-03-02|99213", gap, None)])


def test_a_repayment_its_companys_reversal_took_again_stays_taken_under_another_payers_newer_takeback(kind):
    """The fifth review of takebacks-2, the price, by every reversal that took a payment by claim number. Wausau took
    UMR's $90 payment (Apr 1, PC300B) and its $90 repayment (Apr 20, PC300C) by their claim numbers; then Testcare paid $90
    as the first payer on Apr 25 and took it back on May 1, the newest takeback. Every such reversal counts, whoever took
    the service back last, as every payer's takebacks do: nothing of UMR's or Testcare's stands, and the line is worth
    the $90 the payments say, never UMR's usual $60."""
    c = kind.conn
    usual(c, payer=UMR["payer"], payer_id=UMR["payer_id"], paid=60)
    claim_number(c, remit(c, PAID_ON, "ZZ00T0442C001", [line(c)], **UMR)[0], "PC300B")
    claim_number(c, remit(c, "2026-04-01", "ZZ00T0442C001", [back(c)], status="22", **WAUSAU)[0], "PC300B")
    claim_number(c, remit(c, "2026-04-10", "ZZ00T0442C001", [line(c)], **UMR)[0], "PC300C")
    claim_number(c, remit(c, "2026-04-20", "ZZ00T0442C001", [back(c)], status="22", **WAUSAU)[0], "PC300C")
    remit(c, "2026-04-25", "ZZ00T0442C001", [line(c)], **TESTCARE)
    remit(c, TAKEN_ON, "ZZ00T0442C001", [back(c)], status="22", **TESTCARE)
    kind.reopen()
    audit(kind.conn, ON)
    assert takeback_rows(kind.conn) == [("gap", "ZZ00T0442|2026-03-02|99213", 9000, None)]


# ============ the fifth review of takebacks-2, its note: two takebacks of the newest day, read in the order of their keys
def keyed(c, line_key: str, new: str) -> str:
    """A line under another key, its place in the table kept: the store's own keys are made from the remittance file, in
    no order of arrival, so the order a store holds two lines in is not their keys' order."""
    for table in ("adjustments", "lines"):
        c.execute(f"UPDATE {table} SET line_key = ? WHERE line_key = ?", (new, line_key))
    c.commit()
    return new


@pytest.mark.parametrize("order", ["plan_first", "otherplan_first"])
def test_two_takebacks_on_the_newest_day_are_read_in_the_order_of_their_keys(kind, order):
    """The fifth review of takebacks-2, its note on the order. Testcare's Medicare Advantage plan (CLP06 16) paid $90 on
    Mar 10 and Otherplan paid $90 on Mar 12; both took their payments back on May 1, in two remittances stored in either
    order. The newest takeback names the taking payer and dates the line, and of two of its day it is the one whose line
    key comes last (the store's own keys, the same on both hosts whatever order the files came in): Otherplan's here, so
    the line is dated by Otherplan's window from May 1. Read in the order the store held them, the line took the plan's
    window (Jul 5) when the plan's remittance was stored first."""
    c = kind.conn
    remit(c, PAID_ON, "ZZ00T0451C001", [line(c)], cfi="16")
    remit(c, "2026-03-12", "ZZ00T0451C001", [line(c)], **OTHER)
    plan = dict(cfi="16")
    for who in ((plan, OTHER) if order == "plan_first" else (OTHER, plan)):
        lk = remit(c, TAKEN_ON, "ZZ00T0451C001", [back(c)], status="22", **who)[0]
        keyed(c, lk, ("K2-" if who is OTHER else "K1-") + lk)
    kind.reopen()
    audit(kind.conn, ON)
    assert dated_rows(kind.conn, "ZZ00T0451") == [("gap", "ZZ00T0451|2026-03-02|99213", 9000, CI_END)]


@pytest.mark.parametrize("wkind", ["file", "compact"])
@pytest.mark.parametrize("case,want", [
    ("taken_again", ([("TAKEBACK", "work_now")], [("listed", "taken_back_in_window", 11760)])),
    ("taken_again_by_umr", ([("TAKEBACK", "work_now")], [("listed", "taken_back_in_window", 11760)])),
    ("repaid_stands", ([], [])),
])
def test_detection_and_the_audit_read_a_repayment_its_companys_reversal_took_again_alike(tmp_path, wkind, case, want):
    """The fifth review of takebacks-2, the price, read by detection and by the audit. UMR's usual for 99214 is $80. UMR
    paid C024's visit $117.60 on Apr 20 (PC300B) and Wausau reversed it on May 1 naming PC300B; UMR paid it again on May
    20 (PC300C) and Wausau reversed that on Jun 10 naming PC300C. The visit is owed once: detection lists one TAKEBACK in Work
    now, the newest payment's (it listed one for each payment before the review of release 3), and the audit lists $117.60,
    one payment's worth, as when UMR takes both back itself (it listed $80: UMR's usual, read as the price of a repayment
    that no longer stood). A repayment not taken again settles the service in both."""
    w = World(tmp_path, wkind)
    pcn = f"{WORLD_BILL}C024"
    rev = UMR if case.endswith("_by_umr") else WAUSAU
    w.remit(clean_visits(1, 25, "99214", "223.65", "80.00"), "20260301", **UMR)
    w.remit([visit_paid(pcn, payer_ctl="PC300B")], "20260420", **UMR)
    w.remit([visit_reversed(pcn, payer_ctl="PC300B")], "20260501", **rev)
    w.remit([visit_paid(pcn, payer_ctl="PC300C")], "20260520", **UMR)
    if case != "repaid_stands":
        w.remit([visit_reversed(pcn, payer_ctl="PC300C")], "20260610", **rev)
    assert _both_read(w) == want
    w.store.close()


# ============ the third review of takebacks-2: a takeback dated by the filing indicator of the payment it took back
def dated_rows(c, bill: str) -> list[tuple]:
    """The takeback lines of a bill in every list, with their deadlines: (list, key, cents, deadline)."""
    return sorted((lst, g["key"], g["cents"], g.get("deadline")) for lst in sc.AUDIT_LISTS for g in gaps(c, "takebacks", lst)
                  if g["key"].startswith(bill))


MA_END, CI_END = "2026-07-05", "2026-10-28"     # Testcare's windows from May 1: its Medicare Advantage plan's, its own


@pytest.mark.parametrize("pay_cfi,rev_cfi,on_file,want", [
    ("16", None, True, ("past_window", MA_END)),    # the reversal names no CLP06: the Medicare Advantage payment's window
    ("16", "16", True, ("past_window", MA_END)),    # it names the payment's own
    ("16", "CI", True, ("past_window", MA_END)),    # it names another: the plan that paid, as the item on the paying line
    (None, "16", True, ("gap", CI_END)),            # the payment names none: as filed, Testcare's own (fourth review)
    (None, None, False, ("gap", CI_END)),           # no payment on file to take: the reversal's own, none named
    ("16", None, False, ("gap", CI_END)),           # the payment is another bill's: nothing on this one taken, its own
])
def test_a_takeback_is_dated_by_the_filing_indicator_of_the_payment_it_took(kind, pay_cfi, rev_cfi, on_file, want, monkeypatch):
    """The third review of takebacks-2, the window. Testcare paid ZZ00T0411C001's 99213 $90 on Mar 10 and reversed it on May
    1. Detection's TAKEBACK sits on the paying line, and the states date it by that line's plan: a payment by Testcare's
    Medicare Advantage plan (CLP06 16) taken back is worked inside that plan's window, whatever filing indicator the
    reversal names or none. On Aug 1 that window (from May 1) has closed: the $90 is past its window, never a gap inside
    the commercial plan's. A payment that names none is dated as it was filed, by Testcare's own window, as detection's
    item on it is in Work now (the fourth review); the reversal's own dates it only when it took no payment on file (the
    payment's 835 missing)."""
    every_limit_confirmed(monkeypatch)
    c = kind.conn
    remit(c, PAID_ON, "ZZ00T0411C001" if on_file else "ZZ00T0412C001", [line(c)], cfi=pay_cfi)
    remit(c, TAKEN_ON, "ZZ00T0411C001", [back(c)], status="22", cfi=rev_cfi)
    kind.reopen()
    a = audit(kind.conn, "2026-08-01")
    assert dated_rows(kind.conn, "ZZ00T0411") == [(want[0], "ZZ00T0411|2026-03-02|99213", 9000, want[1])]
    assert a["rows"]["takebacks"].get("gap_cents", 0) == (9000 if want[0] == "gap" else 0)


def test_a_takeback_is_dated_by_the_payment_the_newest_takeback_took(kind):
    """The third review of takebacks-2, the window: of the payment the newest takeback took. Testcare's Medicare Advantage
    plan (CLP06 16) paid $90 on Mar 10 and took it back on Apr 1; Testcare paid it again under its commercial plan (CI)
    on Apr 5 and took that back on May 1 with no filing indicator. The newest takeback took the commercial payment: the
    line is dated by the commercial plan's window from May 1, still open on Aug 1, never by the first payment's plan."""
    c = kind.conn
    remit(c, PAID_ON, "ZZ00T0413C001", [line(c)], cfi="16")
    remit(c, "2026-04-01", "ZZ00T0413C001", [back(c)], status="22", cfi="16")
    remit(c, "2026-04-05", "ZZ00T0413C001", [line(c)], cfi="CI")
    remit(c, TAKEN_ON, "ZZ00T0413C001", [back(c)], status="22", cfi=None)
    kind.reopen()
    audit(kind.conn, "2026-08-01")
    assert dated_rows(kind.conn, "ZZ00T0413") == [("gap", "ZZ00T0413|2026-03-02|99213", 9000, CI_END)]


def test_a_takeback_is_dated_by_a_payment_it_took_money_from(kind, monkeypatch):
    """The window, the payment the newest takeback took money from. Testcare paid $90 under its Medicare Advantage plan
    (CLP06 16) on Mar 10 and again under its commercial plan (CI) on Apr 5; it took the commercial payment back on Apr 10
    (CI) and the plan's on May 1 with no filing indicator. The newest payment was all taken back already: the May 1
    takeback took the plan's payment, and the line is dated by the plan's window, closed on Aug 1."""
    every_limit_confirmed(monkeypatch)
    c = kind.conn
    remit(c, PAID_ON, "ZZ00T0415C001", [line(c)], cfi="16")
    remit(c, "2026-04-05", "ZZ00T0415C001", [line(c)], cfi="CI")
    remit(c, "2026-04-10", "ZZ00T0415C001", [back(c)], status="22", cfi="CI")
    remit(c, TAKEN_ON, "ZZ00T0415C001", [back(c)], status="22", cfi=None)
    kind.reopen()
    audit(kind.conn, "2026-08-01")
    assert dated_rows(kind.conn, "ZZ00T0415") == [("past_window", "ZZ00T0415|2026-03-02|99213", 9000, MA_END)]


def test_a_takeback_of_two_payments_is_dated_by_the_newest_it_took(kind):
    """The window when one takeback takes two payments: Testcare paid $50 under its Medicare Advantage plan (CLP06 16) on
    Mar 10 and $40 under its commercial plan (CI) on Mar 20, and took $90 back on May 1 with no filing indicator. It
    takes the newest payment first, as detection's ledger pairs a reversal with the most recent payment first: the line
    is dated by the commercial plan's window, still open on Aug 1."""
    c = kind.conn
    remit(c, PAID_ON, "ZZ00T0416C001", [line(c, paid=50)], cfi="16")
    remit(c, "2026-03-20", "ZZ00T0416C001", [line(c, paid=40)], cfi="CI")
    remit(c, TAKEN_ON, "ZZ00T0416C001", [back(c)], status="22", cfi=None)
    kind.reopen()
    audit(kind.conn, "2026-08-01")
    assert dated_rows(kind.conn, "ZZ00T0416") == [("gap", "ZZ00T0416|2026-03-02|99213", 9000, CI_END)]


def test_a_takeback_with_no_filing_indicator_across_a_year_end_is_dated_by_the_plan_that_paid(kind, monkeypatch):
    """The window across a year end: Testcare's Medicare Advantage plan (CLP06 16) paid a Dec 15, 2025 visit on Dec 20 and
    reversed it on Dec 31 with no filing indicator. The plan's window from Dec 31 closed in early 2026: on Jun 1, 2026 the
    $90 is past its window, never inside the commercial plan's 180 days (to Jun 29)."""
    every_limit_confirmed(monkeypatch)
    c = kind.conn
    remit(c, "2025-12-20", "ZZ00T0414C001", [line(c, day="2025-12-15")], cfi="16")
    remit(c, "2025-12-31", "ZZ00T0414C001", [back(c, day="2025-12-15")], status="22", cfi=None)
    kind.reopen()
    a = audit(kind.conn, ON)
    got = dated_rows(kind.conn, "ZZ00T0414")
    assert [(x[0], x[1], x[2]) for x in got] == [("past_window", "ZZ00T0414|2025-12-15|99213", 9000)]
    assert got[0][3] < "2026-03-31" and a["rows"]["takebacks"].get("gap_cents", 0) == 0


# ============== the fourth review of takebacks-2: a takeback dated and named by the whole payment the newest one took
def named_rows(c, bill: str) -> list[tuple]:
    """The takeback lines of a bill in every list, with their deadlines and the payer group they name: (list, cents,
    deadline, payer group)."""
    return sorted((lst, g["cents"], g.get("deadline"), g.get("payer_group")) for lst in sc.AUDIT_LISTS
                  for g in gaps(c, "takebacks", lst) if g["key"].startswith(bill))


def contract_class(c, line_key: str, plan: str | None) -> None:
    """The plan (the contract class, REF*CE) on the claim of a line."""
    c.execute("UPDATE claims SET contract_class = ? WHERE claim_key = (SELECT claim_key FROM lines WHERE line_key = ?)",
              (plan, line_key))
    c.commit()


# who paid (its payer name and id, its filing indicator, its plan) and who took it back (the same, the plan none)
WHOLE = {
    # UnitedHealthcare's Medicaid plan (CLP06 MC) reversed by the same payer id under its community plan's name
    "community_plan_name": (dict(payer="UNITEDHEALTHCARE", payer_id="87726"), "MC", None,
                            dict(payer="UNITED HEALTHCARE COMMUNITY PLAN", payer_id="87726"), "MC"),
    # Aetna's Medicare Advantage plan (16) reversed by the same payer id naming no payer and no CLP06
    "nameless_reversal": (dict(payer="AETNA", payer_id="AETN1"), "16", None, dict(payer=None, payer_id="AETN1"), None),
    # Anthem's Kentucky Medicaid plan (its plan's name on the payment) reversed naming no plan
    "plan_named_on_the_payment": (dict(payer="ANTHEM", payer_id="ANTHM"), "MC", "KENTUCKY MEDICAID",
                                  dict(payer="ANTHEM", payer_id="ANTHM"), "MC"),
    # UMR's payment reversed by Wausau naming its claim number (the third review)
    "company_reversal": (UMR, "CI", None, WAUSAU, "CI"),
}


@pytest.mark.parametrize("case,on,want", [
    # UnitedHealthcare Medicaid's 365 days from May 1, never the community plan's 90 (past on Jul 30)
    ("community_plan_name", "2026-11-01", ("gap", "2027-05-01", "UnitedHealthcare Medicaid")),
    # Aetna Medicare Advantage's 180 days, never those of an unknown payer's Medicare Advantage plan (past on Jul 5)
    ("nameless_reversal", "2026-08-01", ("gap", "2026-10-28", "Aetna Medicare Advantage")),
    # Kentucky's 90 days and its law's 125, never the 60 days of an Anthem Medicaid plan of no known state (Jun 30)
    ("plan_named_on_the_payment", "2026-08-01", ("gap", "2026-09-03", "Anthem / BCBS Medicaid")),
    # UMR's own window and name, never its administrator's former name
    ("company_reversal", ON, ("gap", "2027-05-01", "UMR")),
])
def test_a_takeback_is_dated_and_named_by_the_whole_payment_it_took(kind, case, on, want):
    """The fourth review of takebacks-2, the window. A payer paid ZZ00T0431C001's 99213 $90 on Mar 10 and took it back
    on May 1. Detection's TAKEBACK is the paying line's own claim: the states date it by that line's payer group and
    kind, and by its plan facts (its payer's name and id, its filing indicator as filed, its plan). The line is dated
    and named by that whole payment, whatever name, filing indicator, plan or payer id the takeback names: dated by
    the filing indicator of the payment alone, with the takeback's name, plan and id, the first three were past their
    window while detection's item is in Work now, and Wausau's named another payer than UMR's paying line."""
    c = kind.conn
    paid_by, paid_cfi, plan, taken_by, taken_cfi = WHOLE[case]
    pay = remit(c, PAID_ON, "ZZ00T0431C001", [line(c)], cfi=paid_cfi, **paid_by)[0]
    rev = remit(c, TAKEN_ON, "ZZ00T0431C001", [back(c)], status="22", cfi=taken_cfi, **taken_by)[0]
    contract_class(c, pay, plan)
    if case == "company_reversal":
        claim_number(c, pay, "PC300B")
        claim_number(c, rev, "PC300B")
    kind.reopen()
    audit(kind.conn, on)
    assert named_rows(kind.conn, "ZZ00T0431") == [(want[0], 9000, want[1], want[2])]


@pytest.mark.parametrize("wkind", ["file", "compact"])
@pytest.mark.parametrize("case,want", [
    ("community_plan_name", ("UnitedHealthcare Medicaid", "2027-06-10")),
    ("nameless_reversal", ("Aetna Medicare Advantage", "2026-12-07")),
    ("plan_named_on_the_payment", ("Anthem / BCBS Medicaid", "2026-10-13")),
    ("no_filing_indicator_reversed_under_16", ("Testcare Health", "2026-12-07")),
    ("company_reversal", ("UMR", "2027-06-10")),
])
def test_detection_and_the_audit_date_and_name_a_takeback_by_the_payment_it_took_alike(tmp_path, wkind, case, want):
    """The fourth review of takebacks-2, read by both. C024's visit was paid $117.60 on May 20 and reversed on Jun 10 as
    in the cases above, and as a payment naming no filing indicator reversed under 16 (Testcare's Medicare Advantage
    plan's). Detection's TAKEBACK on the paying line is in Work now on Sep 20, named by that line's payer group, its
    last day the later of its own deadline and the payer's own limit; the audit's line names the same group and the
    same last day, listed by it. Dated by the reversal's name, plan or filing indicator, each was past its window on
    Sep 20 or named another group."""
    if case == "no_filing_indicator_reversed_under_16":
        paid_by, paid_cfi, plan, taken_by, taken_cfi = TESTCARE, "", None, TESTCARE, "16"
    else:
        paid_by, paid_cfi, plan, taken_by, taken_cfi = WHOLE[case]
    w = World(tmp_path, wkind)
    pcn = f"{WORLD_BILL}C024"
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60"), "20260301", **paid_by)
    paid = sv("99214", "223.65", "117.60", 1, "CAS*CO*45*106.05~", allowed="117.60")
    w.remit([_answer_as(pcn, "1", "223.65", "117.60", paid, paid_cfi or "", ctl="PC300B", plan=plan or "")], "20260520",
            **paid_by)
    taken = sv("99214", "-223.65", "-117.60", -1, "CAS*CO*45*-106.05~")
    w.remit([_answer_as(pcn, "22", "-223.65", "-117.60", taken, taken_cfi or "", ctl="PC300B")], "20260610",
            **dict(taken_by, payer=taken_by["payer"] or ""))
    Detector(w.store, run_id="r1", today=WORLD_ON).run()
    last_day = lambda r: max(d for d in (r["appeal_deadline"], r["legal_deadline"]) if d)     # noqa: E731
    items = [(r["signal"], r["work_state"], r["payer_group"], last_day(r))
             for r in w.rows("status = 'open' AND COALESCE(stale, 0) = 0") if r["patient_control_number"].startswith(WORLD_BILL)]
    audit(w.store.conn, WORLD_ON)
    lines = [(lst, g["category"], g["cents"], g.get("payer_group"), g.get("deadline")) for lst in sc.AUDIT_LISTS
             for g in gaps(w.store.conn, None, lst) if g["key"].startswith(WORLD_BILL)]
    assert items == [("TAKEBACK", "work_now") + want]
    assert lines == [("listed", "taken_back_in_window", 11760) + want]
    w.store.close()


# ===================================================== the review's takebacks-3: an answer processed after another payer's
def claim_adjustment(c, line_key: str, group: str, reason: str, dollars: float) -> None:
    """An adjustment the payer wrote at the claim's level (no service line named) of the claim `line_key` is on."""
    ck, tk = c.execute("SELECT claim_key, transaction_key FROM lines WHERE line_key = ?", (line_key,)).fetchone()
    c.execute("""INSERT INTO adjustments (transaction_key, claim_key, line_key, level, group_code, reason_code, amount_cents)
                 VALUES (?,?,NULL,'claim',?,?,?)""", (tk, ck, group, reason, int(round(dollars * 100))))
    c.commit()


def _crossover(c, case: str) -> None:
    """Testcare, the first payer, pays ZZ00T0151C001's 99213 (Mar 2) $80 on Mar 10, $20 on the patient's coinsurance, and
    takes it back on May 1. Otherplan, the second payer (its usual amount for the code is $20, the size of a coinsurance),
    answers on May 15 with claim status 1, as a supplement does; `case` says how."""
    usual(c, n=4, paid=20, start=450, **OTHER)
    remit(c, PAID_ON, "ZZ00T0151C001", [("99213", 150, 80, [("CO", "45", 50), ("PR", "2", 20)], SVC_DAY)])
    remit(c, TAKEN_ON, "ZZ00T0151C001", [("99213", -150, -80, [("CO", "45", -50), ("PR", "2", -20)], SVC_DAY)], status="22")
    if case == "after_the_repayment":            # Testcare paid $30 again with its takeback, then Otherplan $8
        remit(c, TAKEN_ON, "ZZ00T0151C001", [("99213", 150, 30, [("CO", "45", 120)], SVC_DAY)])
    if case == "own_repayment_patient_23":       # no second payer: Testcare's own repayment, $30 of its usual $40
        usual(c, n=4, paid=40, start=460)
        remit(c, "2026-05-15", "ZZ00T0151C001", [("99213", 150, 30, [("CO", "45", 110), ("PR", "23", 10)], SVC_DAY)])
        return
    paid = 8 if case == "after_the_repayment" else 20
    adj = ([("CO", "22", 150 - paid)] if case == "co_22" else [] if case == "oa_23_on_the_claim"
           else [("OA", "23", 150 - paid)])
    on = TAKEN_ON if case == "oa_23_on_the_takeback_day" else "2026-05-15"
    lk = remit(c, on, "ZZ00T0151C001", [("99213", 150, paid, adj, SVC_DAY)], **OTHER)[0]
    if case == "oa_23_on_the_claim":
        claim_adjustment(c, lk, "OA", "23", 150 - paid)


@pytest.mark.parametrize("case,gap", [
    ("oa_23", 8000),                         # the supplement's $20 after the takeback: $80 taken, none of it back, never $0
    ("co_22", 8000),                         # the same with CO-22 (covered by another payer)
    ("oa_23_on_the_claim", 8000),            # the same with OA-23 written at the claim's level
    ("oa_23_on_the_takeback_day", 8000),     # the supplement's answer on the day of the takeback itself
    ("after_the_repayment", 5000),           # Testcare paid $30 again, then the supplement $8: $50 of the $80, never $0
    ("own_repayment_patient_23", None),      # a patient's share named 23 is no sign of another payer: its own usual $40
])
def test_a_supplements_answer_after_a_takeback_is_never_the_services_price(kind, case, gap):
    """Takebacks-3. An answer processed after another payer's (CARC 22 or 23 by the payer, on its line or at its claim's
    level, whatever claim status it reports: a supplement answering with claim status 1) pays a second payer's share,
    never the first payer's price for the service, as detection and the states read it (detect._after_other_payer): its
    usual amount, the size of a coinsurance, never stands in for the payment taken back. So the $80 Testcare took back
    is judged by that payment, never $0. What the share paid on the service itself is the patient's coinsurance, no
    money that came back for the payment taken back, while it stays under half of the worth (gate L2 of release 2's
    detection group, merged on release 2's merge branch: detection lists the TAKEBACK at $80 here, and the audit counted
    $60 beside it): $80 left when the supplement paid $20, $50 when Testcare paid $30 again first (its own repayment is
    the newest answer that can set the price, and it came back). Takebacks-3 read the share as money back ($60 and $42):
    the two reviewed readings of this one case disagree, and the merge keeps detection's. A patient's share named 23
    (group PR) is no answer of another payer's: the payer's own repayment, $30 of its usual $40, settles the line."""
    c = kind.conn
    _crossover(c, case)
    kind.reopen()
    audit(kind.conn, ON)
    got = [(x["key"], x["cents"]) for x in gaps(kind.conn, "takebacks")]
    assert got == ([] if gap is None else [("ZZ00T0151|2026-03-02|99213", gap)])


@pytest.mark.parametrize("case", ["oa_23", "co_22", "oa_23_on_the_claim", "oa_23_on_the_takeback_day"])
def test_a_supplements_share_after_a_takeback_leaves_the_audit_at_detections_takeback(kind, case):
    """Release 2's merge of the detection group (gate L2) with the takeback rules (takebacks-3): in takebacks-3's world,
    Testcare's $80 taken back and Otherplan's $20 share (claim status 1, CARC 22 or 23) after it, detection lists the
    TAKEBACK at $80 (a second payer's share under half of the worth covers nothing: detect._taken_back_items), and the
    audit counted $60 beside it, the share read as money that came back. Now the audit's line is detection's: listed, held
    by the TAKEBACK, at $80, on every store kind. Broken on purpose (the share left in what came back), it reads $60."""
    c = kind.conn
    _crossover(c, case)
    kind.reopen()
    Detector(kind.store, run_id="r1", today=ON).run()
    c = kind.conn
    got = [tuple(r) for r in c.execute("""SELECT signal, work_state, shortfall_cents FROM findings
                                          WHERE patient_control_number LIKE 'ZZ00T0151%' AND COALESCE(stale, 0) = 0""")]
    assert got == [("TAKEBACK", "work_now", 8000)]
    audit(c, ON)
    lines = sorted((lst, x["category"], x["cents"]) for lst in ("gap", "listed", "held")
                   for x in sc.audit_lists(c, lst, limit=10_000) if x["key"] == "ZZ00T0151|2026-03-02|99213")
    assert lines == [("listed", "taken_back_in_window", 8000)]


@pytest.mark.parametrize("where", ["recoded", "rebilled"])
def test_a_supplements_answer_under_another_key_is_never_the_services_price(kind, where):
    """Takebacks-3 under another key (TB9). Testcare paid $90 and took it back on May 1. The answer that paid the service
    again under another key was processed after another payer's (OA-23): Testcare's recode of the claim to 11104 ($10, in
    the takeback's remittance, its usual for 11104 $40), or the patient's other bill answered by the supplement ($20, its
    usual $20). What it paid came back, and the $90 payment taken back is the service's price: $80 or $70 left. (On the
    service's own key, a second payer's share under half of the worth is no money back: gate L2, the test above. Under
    another key it is that key's payment again, as here.)"""
    c = kind.conn
    if where == "recoded":
        usual(c, code="11104", paid=40, start=470)
        remit(c, PAID_ON, "ZZ00T0161C001", [line(c, "11102")])
        tk = tk_of(c, remit(c, TAKEN_ON, "ZZ00T0161C001", [back(c, "11102")], status="22")[0])
        add_claim(c, tk, "ZZ00T0161C001", [("11104", 150, 10, [("OA", "23", 140)], SVC_DAY)])
        want = [("ZZ00T0161|2026-03-02|11102", 8000)]
    else:
        usual(c, n=4, paid=20, start=480, **OTHER)
        remit(c, PAID_ON, "ZZ00T0171C001", [line(c)])
        remit(c, TAKEN_ON, "ZZ00T0171C001", [back(c)], status="22")
        remit(c, "2026-05-20", "ZZ00T0172C001", [("99213", 150, 20, [("OA", "23", 130)], SVC_DAY)], **OTHER)
        patient(c, "ZZ00T0171C001")
        patient(c, "ZZ00T0172C001")
        want = [("ZZ00T0171|2026-03-02|99213", 7000)]
    kind.reopen()
    audit(kind.conn, ON)
    assert [(x["key"], x["cents"]) for x in gaps(kind.conn, "takebacks")] == want


# ================================================== the review's takebacks-5: money paid again on paper, the item's own bar
def _paper(c, case: str, svc: str = SVC_DAY, paid_on: str = PAID_ON, taken_on: str = TAKEN_ON, posted: str = "2026-05-20") -> str:
    """Testcare pays ZZ00T0191C001's 99213 $90 and takes it back (a reversal), and EMA posted both from the 835s (in_835);
    `case` says what came back since: checks no 835 on file carries (paper checks EMA posted, from `posted`), Testcare's
    own repayment on an 835 (claim status 1, and EMA's posting of it), or both. Returns the paying line's key."""
    lk = remit(c, paid_on, "ZZ00T0191C001", [line(c, day=svc)])[0]
    remit(c, taken_on, "ZZ00T0191C001", [back(c, day=svc)], status="22")
    ema_line(c, 7191, svc=svc, cpt="99213", bill="ZZ00T0191", ins_paid=0, balance=15000)
    payment(c, 7191, plus(paid_on, 2), 9000, svc=svc, check="880000191", in_835=1)
    payment(c, 7191, plus(taken_on, 2), -9000, svc=svc, check="880000192", in_835=1)
    repaid = {"an_835_at_half": 50, "an_835_and_a_check": 30, "an_835_at_half_and_a_check": 50,
              "an_835_and_a_check_at_the_bar": 40}.get(case)
    if repaid:
        remit(c, plus(taken_on, 14), "ZZ00T0191C001", [line(c, paid=repaid, day=svc)])
        payment(c, 7191, plus(taken_on, 16), repaid * 100, svc=svc, check="880000193", in_835=1)
    checks = {"half": [5000], "most": [8500], "at_the_bar": [8550], "in_full": [9000], "under_half": [3000],
              "two_checks": [3000, 3000], "taken_back_in_part": [9000, -4000], "a_zero_check": [0],
              "another_payers_check": [5000], "an_835_and_a_check": [3000], "an_835_at_half_and_a_check": [2000],
              "an_835_and_a_check_at_the_bar": [4600]}
    for i, cents in enumerate(checks.get(case, [])):
        payment(c, 7191, plus(posted, 5 * i), cents, svc=svc, check=f"88000019{4 + i}",
                payer="Otherplan Health" if case == "another_payers_check" else "Testcare Health")
    return lk


@pytest.mark.parametrize("case,gap", [
    ("half", 4000),                          # a $50 paper check: $40 still owed, never $0
    ("most", 500),                           # $85, under 95% of the $90 taken: $5 still owed
    ("at_the_bar", None),                    # $85.50, 95% of it: the item's own bar, settled
    ("in_full", None),                       # $90: settled
    ("under_half", 6000),                    # $30: $60 still owed, as before
    ("two_checks", 3000),                    # $30 and $30: $60 came back, $30 still owed
    ("taken_back_in_part", 4000),            # $90 on paper, then $40 of it taken back again (EMA's -$40): $40 owed
    ("a_zero_check", 9000),                  # a $0 posting brings nothing back
    ("another_payers_check", 4000),          # Otherplan's $50 paper check came back too: $40 owed
    ("an_835_at_half", None),                # Testcare paid $50 again on an 835: the half rule, as before
    ("an_835_and_a_check", 3000),            # $30 on an 835 and a $30 paper check: $30 owed
    ("an_835_at_half_and_a_check", None),    # $50 on an 835 settles it alone, a $20 paper check beside it
    ("an_835_and_a_check_at_the_bar", None),  # $40 on an 835 and a $46 paper check: $86 of the $90, past 95%
])
def test_a_takeback_paid_again_on_paper_settles_only_at_the_bar_its_item_closes_on(kind, case, gap):
    """Takebacks-5. $90 paid and taken back on May 1 (a reversal), then money came back on checks no 835 on file carries
    (paper checks EMA posted). The takeback's own item closes on that money only once it reaches 95% of what was taken
    (states: repaid_after_takeback); below it the item stays in Work now, and no other rule sees what is still owed (the
    short payment rule reads the 835s alone). So money off the 835 feed settles the line only at 95% of its worth, and
    below that the line is worth what is still owed: $40 after a $50 check, $5 after $85, nothing at $85.50. A payment on
    an 835 is the payer's answer and settles it at half, as before (what it leaves short is a short payment's); when the
    835s' money alone is under half, a paper check beside it is held to 95% too, of all that came back. A check taken
    back again in part brings back what is left of it, a $0 posting brings nothing, and another payer's check is money
    that came back."""
    c = kind.conn
    _paper(c, case)
    kind.reopen()
    a = audit(kind.conn, ON)
    got = [(x["key"], x["cents"]) for x in gaps(kind.conn, "takebacks")]
    assert got == ([] if gap is None else [("ZZ00T0191|2026-03-02|99213", gap)])
    assert a["rows"]["takebacks"]["gap_cents"] == (gap or 0)
    assert a["rows"]["takebacks"]["listed_n"] == a["rows"]["takebacks"]["held_n"] == 0


@pytest.mark.parametrize("paper", [False, True])
def test_a_takeback_paid_again_on_an_835_under_another_key_settles_at_half(kind, paper):
    """Takebacks-5: the 835s' money settles a takeback at half of its worth wherever it paid the service again, under its
    own key or another (TB9 (b): the patient's other bill, here $60 of the $90 taken), with a $10 paper check beside it
    or not: the payer answered the service again, and what it left short is a short payment's."""
    c = kind.conn
    remit(c, PAID_ON, "ZZ00T0201C001", [line(c)])
    remit(c, TAKEN_ON, "ZZ00T0201C001", [back(c)], status="22")
    remit(c, "2026-05-20", "ZZ00T0202C001", [line(c, paid=60)])
    patient(c, "ZZ00T0201C001")
    patient(c, "ZZ00T0202C001")
    if paper:
        ema_line(c, 7201, svc=SVC_DAY, cpt="99213", bill="ZZ00T0201", ins_paid=0, balance=15000)
        payment(c, 7201, "2026-03-12", 9000, svc=SVC_DAY, check="880000201", in_835=1)
        payment(c, 7201, "2026-05-03", -9000, svc=SVC_DAY, check="880000202", in_835=1)
        payment(c, 7201, "2026-05-25", 1000, svc=SVC_DAY, check="880000203")
    kind.reopen()
    audit(kind.conn, ON)
    assert takeback_rows(kind.conn) == []


@pytest.mark.parametrize("pr,paid,paper,gap,to_patient", [
    (10, 0, "half", 3000, None),             # $10 on the patient and $50 on paper: $30 still owed by the payer
    (40, 0, "half", None, 4000),             # $40 on the patient and $50 on paper: the $40 the check left is the patient's
    (30, 20, "none", None, 7000),            # $30 on the patient and $20 paid on the 835: half reached, as before
])
def test_a_takeback_paid_again_on_paper_after_its_payer_put_a_share_on_the_patient(kind, pr, paid, paper, gap, to_patient):
    """Takebacks-5 with the patient's share: the payer's new answer on the day of the takeback puts a deductible on the
    patient (PR-1), then a $50 paper check comes. The patient's share settles the line with what came back by the same
    bars as that money alone: at half of its worth with the 835s' money, at 95% with money paid off the feed. $10 on the
    patient leaves $30 the payer still owes (a line, never the patient's $40); $40 on the patient brings what came back
    to the whole $90, so the $40 the check left is the patient's, counted apart in the row's note. With no paper check,
    the answer's own $20 and the patient's $30 reach half: counted apart, as before."""
    c = kind.conn
    _paper(c, paper)
    remit(c, TAKEN_ON, "ZZ00T0191C002", [("99213", 150, paid, [("CO", "45", 150 - pr - paid), ("PR", "1", pr)], SVC_DAY)])
    kind.reopen()
    a = audit(kind.conn, ON)
    assert [(x["key"], x["cents"]) for x in gaps(kind.conn, "takebacks")] == (
        [] if gap is None else [("ZZ00T0191|2026-03-02|99213", gap)])
    r = a["rows"]["takebacks"]
    assert (r.get("to_patient_n") or 0, r.get("to_patient_cents") or 0) == ((1, to_patient) if to_patient else (0, 0))


def test_a_takeback_paid_again_on_paper_at_the_year_end_counts_what_is_still_owed(kind):
    """Takebacks-5 at the year's end: a Dec 1, 2025 visit paid on Dec 10, taken back on Dec 31, and a $50 paper check
    posted on Jan 5, 2026 (after the takeback, in the next year): $40 still owed."""
    c = kind.conn
    _paper(c, "half", svc="2025-12-01", paid_on="2025-12-10", taken_on="2025-12-31", posted="2026-01-05")
    kind.reopen()
    audit(kind.conn, "2026-02-01")
    assert [(x["key"], x["cents"]) for x in gaps(kind.conn, "takebacks")] == [("ZZ00T0191|2025-12-01|99213", 4000)]


@pytest.mark.parametrize("case,state,cents", [
    ("half", "work_now", 4000),              # $50 of $90 on paper: the item stays in Work now, and lists the $40 owed
    ("most", "work_now", 500),               # $85, under 95%: the same, $5
    ("at_the_bar", "done", None),            # $85.50, 95%: the item closes on the paper check; the line is settled too
])
def test_a_takeback_paid_again_on_paper_is_listed_while_its_item_stays_open(kind, case, state, cents):
    """Takebacks-5, the item's side: the TAKEBACK item of the paying line holds what is still owed while it stays in Work
    now (listed, never dropped: the list asks for the work, so the audit counts it), and once it closes on the paper check
    (repaid_after_takeback, at 95% of what was taken) the line is settled too: never a gap the item's own closing made."""
    c = kind.conn
    lk = _paper(c, case)
    add_item(c, "F-paper", signal="TAKEBACK", category="fees", line_key=lk, patient_control_number="ZZ00T0191C001",
             service_date=SVC_DAY, procedure_code="99213", payment_date=TAKEN_ON, work_state=state,
             status="open" if state == "work_now" else "resolved",
             auto_note=None if state == "work_now" else "Paid again after the takeback")
    kind.reopen()
    audit(kind.conn, ON)
    assert takeback_rows(kind.conn) == ([] if cents is None else [("listed", "ZZ00T0191|2026-03-02|99213", cents, "F-paper")])


@pytest.mark.parametrize("again,gap", [
    (90, 9000),                              # the whole $90 paper check taken back again on an 835: $90 owed
    (40, 4000),                              # $40 of it taken back again: $40 owed (what was taken, up to the worth)
])
def test_a_paper_repayment_a_later_835_reversal_takes_back_again_is_no_money(kind, again, gap):
    """Takebacks-5 with a reversal after the paper check: $90 paid and taken back on May 1, a $90 paper check posted on
    May 20 (it would settle the line alone), then on May 28 Testcare takes money back on an 835 again, with no payment of
    its on the 835s still standing. That reversal takes the paper money back (_what_stands' pool): what is left of the
    check is what came back, never the whole check."""
    c = kind.conn
    _paper(c, "in_full")
    remit(c, "2026-05-28", "ZZ00T0191C001", [back(c, paid=again)], status="22")
    kind.reopen()
    audit(kind.conn, ON)
    assert [(x["key"], x["cents"]) for x in gaps(kind.conn, "takebacks")] == [("ZZ00T0191|2026-03-02|99213", gap)]


# ======================================================================= TB9, parts the first tests did not reach (review)
def test_a_second_payers_share_on_the_bill_billed_again_is_never_the_services_price(kind):
    """TB9 (b): billed again on the patient's other bill, where Otherplan paid $20 as second payer (claim status 2). That
    $20 came back, but a second payer's share is never the service's price: only a payer's first answer (claim status 1
    or 19) stands in with its usual amount (Otherplan's usual $20 would settle the line). The service is still worth the
    $90 taken: $70 left."""
    c = kind.conn
    usual(c, payer="OTHERPLAN HEALTH", payer_id="OP001", paid=20, start=460)
    remit(c, PAID_ON, "ZZ00T0241C001", [line(c)])
    remit(c, TAKEN_ON, "ZZ00T0241C001", [back(c)], status="22")
    remit(c, "2026-05-20", "ZZ00T0242C001", [line(c, paid=20)], status="2", **OTHER)
    patient(c, "ZZ00T0241C001")
    patient(c, "ZZ00T0242C001")
    kind.reopen()
    audit(kind.conn, ON)
    assert [(x["key"], x["cents"]) for x in gaps(kind.conn, "takebacks") if x["key"].startswith("ZZ00T0241")] == [
        ("ZZ00T0241|2026-03-02|99213", 7000)]


def test_a_claim_that_answered_the_code_again_after_the_takeback_is_no_first_answer_a_recode_replaced(kind):
    """TB9 (a): a recode replaces the code a payment taken back paid, so the first answer it is read against paid the code
    before the takeback. 17311 paid $90 on Mar 10 and taken back on May 1; with the reversal Testcare answers the claim
    again, 17311 $10 beside 11102 $50 (the code answered again: no recode). On May 20 it pays 11102 and 17312 on a claim of
    their own. Read against the May 1 answer (17311 gone, 17312 new) that would look like a recode, and its $80 would
    settle the takeback; but 17311 was answered again on May 1, so 17312 is a service of its own: $10 came back, $80 left."""
    c = kind.conn
    remit(c, PAID_ON, "ZZ00T0251C001", [line(c, "17311")])
    tk = tk_of(c, remit(c, TAKEN_ON, "ZZ00T0251C001", [back(c, "17311")], status="22")[0])
    add_claim(c, tk, "ZZ00T0251C001", [line(c, "17311", paid=10), line(c, "11102", paid=50)])
    remit(c, "2026-05-20", "ZZ00T0251C001", [line(c, "11102", paid=50), line(c, "17312", paid=80)])
    kind.reopen()
    audit(kind.conn, ON)
    assert [(x["key"], x["cents"]) for x in gaps(kind.conn, "takebacks")] == [("ZZ00T0251|2026-03-02|17311", 8000)]


@pytest.mark.parametrize("paid,gap", [
    (40, None),                              # $40 of Testcare's usual $60: half of it, settled (a short payment's rest)
    (20, 4000),                              # $20 of the usual $60: $40 short of it, never the $70 left of the $90
])
def test_a_first_answer_on_the_bill_billed_again_is_judged_by_its_payers_usual_amount(kind, paid, gap):
    """TB9 (b): billed again on the patient's other bill and paid there by Testcare as first payer (claim status 1). That
    payment is the payer's answer again: the service is worth Testcare's usual amount for 99213 ($60, below the $90 taken
    back), so $40 settles it at half, and $20 leaves $40 short of the usual."""
    c = kind.conn
    usual(c, paid=60, start=470)
    remit(c, PAID_ON, "ZZ00T0261C001", [line(c)])
    remit(c, TAKEN_ON, "ZZ00T0261C001", [back(c)], status="22")
    remit(c, "2026-05-20", "ZZ00T0262C001", [line(c, paid=paid)])
    patient(c, "ZZ00T0261C001")
    patient(c, "ZZ00T0262C001")
    kind.reopen()
    audit(kind.conn, ON)
    assert [(x["key"], x["cents"]) for x in gaps(kind.conn, "takebacks") if x["key"].startswith("ZZ00T0261")] == (
        [] if gap is None else [("ZZ00T0261|2026-03-02|99213", gap)])


def test_a_recode_paid_as_second_payer_is_never_the_services_price(kind):
    """TB9 (a): with the reversal of 11102's $90, Testcare answers the claim again as second payer (claim status 2) and pays
    11104 $10. That $10 came back, but a second payer's share is never the service's price (its usual $15 for 11104 would
    settle the line): the service stays worth the $90 taken, $80 left."""
    c = kind.conn
    usual(c, code="11104", paid=15, start=480)
    remit(c, PAID_ON, "ZZ00T0271C001", [line(c, "11102")])
    tk = tk_of(c, remit(c, TAKEN_ON, "ZZ00T0271C001", [back(c, "11102")], status="22")[0])
    add_claim(c, tk, "ZZ00T0271C001", [line(c, "11104", paid=10)], status="2")
    kind.reopen()
    audit(kind.conn, ON)
    assert [(x["key"], x["cents"]) for x in gaps(kind.conn, "takebacks")] == [("ZZ00T0271|2026-03-02|11102", 8000)]


# ================================================================== TB15: a second payer's share taken back rightly
def _answer(c, on: str, paid: float, adj: list, *, status: str = "1", charge: float = 150, who: dict | None = None) -> str:
    """One answer of ZZ00T0101C001's 99213 (Testcare's unless `who`); returns its line key."""
    return remit(c, on, "ZZ00T0101C001", [("99213", charge, paid, adj, SVC_DAY)], status=status, **(who or {}))[0]


def _second_share(c, first: str) -> None:
    """Testcare (usual $90 for 99213) answered ZZ00T0101C001's 99213 ($150 charged) first, on Mar 5; OTHERPLAN paid $40 as
    the second payer (claim status 2; $80 after a first payment) on Mar 20 and took it back on May 1. `first` says
    Testcare's answers (and OTHERPLAN's before its payment)."""
    usual(c)
    co50, undo = [("CO", "50", 150)], [("CO", "50", -150)]
    if first in ("co50", "co50_undone", "co50_denied_again", "co50_then_deductible", "co50_taken_as_first", "share_forwarded"):
        _answer(c, "2026-03-05", 0, co50)
    elif first == "co50_claim_level":
        # the reason written at the claim's level only, none on the line
        lk = _answer(c, "2026-03-05", 0, [])
        tk, ck = c.execute("SELECT transaction_key, claim_key FROM lines WHERE line_key = ?", (lk,)).fetchone()
        c.execute("""INSERT INTO adjustments (transaction_key, claim_key, line_key, level, group_code, reason_code, amount_cents)
                     VALUES (?,?,NULL,'claim','CO','50',15000)""", (tk, ck))
        c.commit()
    elif first == "co50_whole_claim":
        _answer(c, "2026-03-05", 0, co50, status="4")
    elif first == "paid_no_share":
        _answer(c, "2026-03-05", 10, [("CO", "45", 140)])
    elif first == "deductible":
        _answer(c, "2026-03-05", 0, [("CO", "45", 60), ("PR", "1", 90)])
    elif first == "co50_after":
        _answer(c, "2026-05-10", 0, co50)
    elif first == "paid_then_denied":
        # paid, denied on a new answer, then the payment reversed: the reversal undoes the payment, the denial stands
        _answer(c, "2026-03-05", 90, [("CO", "45", 60)])
        _answer(c, "2026-03-25", 0, co50)
        _answer(c, "2026-04-01", -90, [("CO", "45", -60)], status="22", charge=-150)
    elif first == "second_answered_first":
        # OTHERPLAN answered $0 before Testcare's answer was on file, and reversed that answer: its reversal undoes its
        # own answer, never Testcare's
        _answer(c, "2026-03-03", 0, [("OA", "23", 150)], status="2", who=OTHER)
        _answer(c, "2026-03-05", 0, co50)
        _answer(c, "2026-03-15", 0, [("OA", "23", -150)], status="22", charge=-150, who=OTHER)
    if first in ("co50_undone", "co50_denied_again", "co50_then_deductible"):
        _answer(c, "2026-04-01", 0, undo, status="22", charge=-150)          # Testcare reversed its denial
    if first == "co50_denied_again":
        _answer(c, "2026-04-01", 0, co50)
    elif first == "co50_then_deductible":
        _answer(c, "2026-04-01", 0, [("CO", "45", 60), ("PR", "1", 90)])
    status = {"co50_taken_as_first": "1", "share_forwarded": "20"}.get(first, "2")
    share = 80 if first == "paid_no_share" else 40
    _answer(c, "2026-03-20", share, [("CO", "45", 150 - share)], status=status, who=OTHER)
    _answer(c, TAKEN_ON, -share, [("CO", "45", share - 150)], status="22", charge=-150, who=OTHER)


@pytest.mark.parametrize("first,want", [
    ("co50", [("denial_in_window", 9000)]),             # the first payer's denial is the money: its own line, at its usual
    ("co50_claim_level", [("denial_in_window", 9000)]),  # the same written at the claim's level (the line has no reason)
    ("co50_denied_again", [("denial_in_window", 9000)]),  # reversed and denied again: the new denial stands
    ("paid_then_denied", [("denial_in_window", 9000)]),  # its payment reversed, its denial stands: the first payer's money
    ("second_answered_first", [("denial_in_window", 9000)]),  # OTHERPLAN's reversal of its own $0 answer leaves Testcare's
    ("paid_no_share", [("taken_back_in_window", 7000)]),  # the first payer paid $10: a payment, no denial (its $80 less $10)
    ("deductible", [("taken_back_in_window", 4000)]),   # $90 on the patient's deductible: the second payer's share stands
    ("co50_undone", [("taken_back_in_window", 4000)]),  # the denial reversed with no answer since: no standing answer
    ("co50_then_deductible", [("taken_back_in_window", 4000)]),  # reversed and answered onto the deductible since
    ("co50_after", [("taken_back_in_window", 4000)]),   # the denial came after the takeback: not the answer it relied on
    ("none", [("taken_back_in_window", 4000)]),         # no first payer's answer on file
    ("co50_taken_as_first", [("taken_back_in_window", 4000)]),  # OTHERPLAN paid as the first payer: its takeback is money
    ("share_forwarded", [("taken_back_in_window", 4000)]),  # claim status 20: not read as a second payer's (as detection)
    ("co50_whole_claim", [("taken_back_in_window", 4000)]),  # the claim denied as a whole (4): no answer detection reads
])
def test_a_second_payers_share_taken_back_after_the_first_payers_denial_is_the_denials_money(kind, first, want):
    """TB15. A second payer (claim status 2 or 3) that took its share back after the first payer's newest standing answer
    (claim status 1 or 19, no reversal of its own payer group undid it) on or before the takeback paid nothing and put
    nothing on the patient (a CO, OA or PI denial, on the line or, for a line with no reason of its own, at the claim's
    level) owed no share: its takeback is right, never a line. The money is the first payer's denial, which the denial
    rule counts (the takeback's line no longer hides it on the service). A first payer that paid, put a share on the
    patient, answered only after the takeback, or whose denial a reversal undid, or a payer that took back a share it
    paid as the first payer or forwarded on (status 20), leaves the takeback standing, as detection's
    once.second_share_correct does."""
    c = kind.conn
    _second_share(c, first)
    kind.reopen()
    audit(kind.conn, ON)
    got = [(x["category"], x["cents"]) for x in gaps(kind.conn) if x["key"].startswith("ZZ00T0101")]
    assert got == want


def _reversed_answer(c, case: str) -> None:
    """Which answer of the service a reversal undid, as the states pair them (by payer group, charge, the reasons it
    negates, then an answer before it over one of its own day, then the newest): Testcare's answers of ZZ00T0101C001's
    99213, then OTHERPLAN's $40 share paid on Mar 20 (claim status 2) and taken back on May 1."""
    usual(c)
    ded = [("CO", "45", 60), ("PR", "1", 90)]
    if case == "other_payers_bare_reversal":
        # OTHERPLAN's $0 answer reversed with no reasons of its own: it undoes OTHERPLAN's answer, never Testcare's denial
        _answer(c, "2026-03-03", 0, [("OA", "23", 150)], status="2", who=OTHER)
        _answer(c, "2026-03-05", 0, [("CO", "50", 150)])
        _answer(c, "2026-03-15", 0, [], status="22", charge=-150, who=OTHER)
    elif case == "another_charge_reversed":
        # a Testcare reversal of another charge ($175) reverses no answer on file: the denial stands
        _answer(c, "2026-03-05", 0, [("CO", "50", 150)])
        _answer(c, "2026-04-01", 0, [], status="22", charge=-175)
    elif case == "bare_reversal_and_new_denial":
        # the deductible answer reversed with no reasons beside a new CO-50 answer of the same day: the reversal undoes the
        # answer given before it, the new denial stands
        _answer(c, "2026-03-05", 0, ded)
        _answer(c, "2026-04-01", 0, [], status="22", charge=-150)
        _answer(c, "2026-04-01", 0, [("CO", "50", 150)])
    elif case in ("denied_then_deductible", "deductible_then_denied"):
        # two answers of Testcare, neither reversed: the newer is the one that stands
        first, then = ([("CO", "50", 150)], ded) if case == "denied_then_deductible" else (ded, [("CO", "50", 150)])
        _answer(c, "2026-03-05", 0, first)
        _answer(c, "2026-04-01", 0, then)
    elif case == "older_answer_reversed":
        # the deductible answer of Mar 5 reversed on Apr 1 (its reasons negated) after a CO-50 answer of Mar 10: the denial
        # stands, never undone in its place for being the newer
        _answer(c, "2026-03-05", 0, ded)
        _answer(c, "2026-03-10", 0, [("CO", "50", 150)])
        _answer(c, "2026-04-01", 0, [(g, r, -a) for g, r, a in ded], status="22", charge=-150)
    _answer(c, "2026-03-20", 40, [("CO", "45", 110)], status="2", who=OTHER)
    _answer(c, TAKEN_ON, -40, [("CO", "45", -110)], status="22", charge=-150, who=OTHER)


@pytest.mark.parametrize("case,want", [
    ("other_payers_bare_reversal", ("denial_in_window", 9000)),
    ("another_charge_reversed", ("denial_in_window", 9000)),
    ("bare_reversal_and_new_denial", ("denial_in_window", 9000)),
    ("older_answer_reversed", ("denial_in_window", 9000)),
    ("deductible_then_denied", ("denial_in_window", 9000)),     # the newer answer, the denial, stands
    ("denied_then_deductible", ("taken_back_in_window", 4000)),  # the newer answer put $90 on the patient: a share owed
])
def test_the_first_payers_answer_that_stands_decides_the_second_share(kind, case, want):
    """TB15: the first payer's newest answer that stands decides. Its denial stands whatever reversal came beside it that
    is not its own (another payer's, one of another charge, one that undid the answer before it or the one whose reasons
    it negates): the second payer's share was owed nothing, and the money is the denial's. A newer answer that put the
    service on the patient's deductible leaves the second payer a share: its takeback is money."""
    c = kind.conn
    _reversed_answer(c, case)
    kind.reopen()
    audit(kind.conn, ON)
    assert [(x["category"], x["cents"]) for x in gaps(kind.conn) if x["key"].startswith("ZZ00T0101")] == [want]


@pytest.mark.parametrize("first_on,want", [("2025-12-31", [("denial_in_window", 9000)]),
                                           ("2026-01-06", [("taken_back_in_window", 4000)])])
def test_a_second_share_taken_back_across_a_year_end(kind, first_on, want):
    """TB15 across a year end: Testcare denied the Dec 29 service CO-50 on Dec 31 (or on Jan 6, after the takeback);
    OTHERPLAN paid $40 as the second payer on Jan 2 and took it back on Jan 5."""
    c = kind.conn
    usual(c)
    remit(c, first_on, "ZZ00T0102C001", [("99213", 150, 0, [("CO", "50", 150)], "2025-12-29")])
    remit(c, "2026-01-02", "ZZ00T0102C001", [("99213", 150, 40, [("CO", "45", 110)], "2025-12-29")], status="2", **OTHER)
    remit(c, "2026-01-05", "ZZ00T0102C001", [("99213", -150, -40, [("CO", "45", -110)], "2025-12-29")], status="22", **OTHER)
    kind.reopen()
    audit(kind.conn, "2026-03-01")
    assert [(x["category"], x["cents"]) for x in gaps(kind.conn) if x["key"].startswith("ZZ00T0102")] == want


def test_the_first_payers_listed_denial_holds_the_service_once_the_second_share_is_set_aside(kind):
    """TB15 held: the first payer's denial listed (Work now) holds the service once the second payer's share it left
    nothing of is set aside: no gap, the denial listed at its usual $90, and the takeback row counts nothing."""
    c = kind.conn
    _second_share(c, "co50")
    add_item(c, "F-first-denial", signal="DENIED_MEDICAL_NECESSITY", patient_control_number="ZZ00T0101C001", service_date=SVC_DAY,
             procedure_code="99213", payment_date="2026-03-05", carc="50")
    kind.reopen()
    a = audit(kind.conn, ON)
    assert [x for x in gaps(kind.conn) if x["key"].startswith("ZZ00T0101")] == []
    assert [(x["category"], x["cents"], x["finding_id"]) for x in gaps(kind.conn, lst="listed") if x["key"].startswith("ZZ00T0101")] == [
        ("denial_in_window", 9000, "F-first-denial")]
    assert a["rows"]["takebacks"]["listed_n"] == a["rows"]["takebacks"]["gap_n"] == 0


# ============ the sixth review of takebacks-2 with TB15: a second payer's share its company's reversal took by claim number
@pytest.mark.parametrize("rev,number,first,want", [
    ("wausau", "PC300B", "co50", [("denial_in_window", 9000)]),        # Wausau took UMR's share by its claim number
    ("umr", "PC300B", "co50", [("denial_in_window", 9000)]),           # UMR took its share back itself: the same, as before
    ("wausau", "PC300B", "deductible", [("taken_back_in_window", 2000)]),  # $90 on the patient's deductible: a share owed
    ("wausau", "PC300B", "co50_after", [("taken_back_in_window", 2000)]),  # the denial came after the takeback
    ("wausau", "PC300X", "co50", [("denial_in_window", 9000)]),        # another claim number: UMR's share stands, as before
    ("aetna", "PC300B", "co50", [("denial_in_window", 9000)]),         # another company: the same
])
def test_a_second_payers_share_its_companys_reversal_took_by_claim_number_is_the_first_payers_denial(kind, rev, number, first,
                                                                                                   want):
    """The sixth review of takebacks-2 with TB15. Testcare (its usual $90 for 99213) denied the service CO-50 on Mar 5:
    $0, nothing on the patient. UMR (UMR01) paid a $20 share as the second payer on Mar 20 (claim status 2, its claim
    number PC300B), and on May 1 Wausau (WAUS1), the name UMR's administrator reverses under, reversed it naming PC300B,
    which takes UMR's share (the third review). The payer of a payment its company's reversal took by claim number
    answers as the taking payer, in TB15 too: UMR's share was owed nothing, so its takeback is right, never a line, and
    the money is Testcare's denial, as when UMR takes its share back itself and as detection reads it (its TAKEBACK of
    UMR's line done: second_share_taken_back_correctly). Read by Wausau's payer key alone, Wausau had paid nothing, the
    share was counted as a takeback, and the denial behind it was never counted. A first payer that left a share on the
    patient, or denied only after the takeback, leaves the takeback standing; a reversal naming another claim number, or
    of another company, takes no share of UMR's: it took a payment of its own no 835 on file carries, UMR's share stands
    and settles it, and the denial is counted, as before."""
    c = kind.conn
    usual(c)
    if first == "deductible":
        remit(c, "2026-03-05", "ZZ00T0461C001", [("99213", 150, 0, [("CO", "45", 60), ("PR", "1", 90)], SVC_DAY)])
    else:
        remit(c, "2026-05-10" if first == "co50_after" else "2026-03-05", "ZZ00T0461C001",
              [("99213", 150, 0, [("CO", "50", 150)], SVC_DAY)])
    claim_number(c, remit(c, "2026-03-20", "ZZ00T0461C001", [line(c, paid=20)], status="2", **UMR)[0], "PC300B")
    claim_number(c, remit(c, TAKEN_ON, "ZZ00T0461C001", [back(c, paid=20)], status="22", **PAYERS[rev])[0], number)
    kind.reopen()
    audit(kind.conn, ON)
    assert [(x["category"], x["cents"]) for x in gaps(kind.conn) if x["key"].startswith("ZZ00T0461")] == want


@pytest.mark.parametrize("wkind", ["file", "compact"])
@pytest.mark.parametrize("rev", ["wausau", "umr"])
def test_detection_and_the_audit_read_a_second_share_its_companys_reversal_took_by_claim_number_alike(tmp_path, wkind, rev):
    """The sixth review of takebacks-2 with TB15, read by detection and by the audit. Testcare denied C024's visit CO-50 on
    Apr 20; UMR paid a $20 share as the second payer on May 20 (PC300B), and on Jun 10 Wausau reversed it naming PC300B
    (or UMR reversed it itself). Detection lists Testcare's denial in Work now and closes the TAKEBACK of UMR's share as
    taken back correctly; the audit counts the denial's $117.60, listed by the denial, never the $20 share as a
    takeback."""
    w = World(tmp_path, wkind)
    pcn = f"{WORLD_BILL}C024"
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60"), "20260301", **TESTCARE)
    w.remit([visit_denied_line(pcn, carc="50")], "20260420", **TESTCARE)
    share = sv("99214", "223.65", "20.00", 1, "CAS*CO*45*203.65~", allowed="20.00")
    w.remit([_answer_as(pcn, "2", "223.65", "20.00", share, "12", ctl="PC300B")], "20260520", **UMR)
    taken = sv("99214", "-223.65", "-20.00", -1, "CAS*CO*45*-203.65~")
    w.remit([_answer_as(pcn, "22", "-223.65", "-20.00", taken, "12", ctl="PC300B")], "20260610", **PAYERS[rev])
    assert _both_read(w) == ([("DENIED_MEDICAL_NECESSITY", "work_now"), ("TAKEBACK", "done")],
                             [("listed", "denial_in_window", 11760)])
    w.store.close()


def test_a_reversal_by_claim_number_undoes_the_payment_it_took_never_its_payers_denial_beside_it(kind):
    """The sixth review of takebacks-2 with TB15, which first answer stands. Wausau (WAUS1) denied the service CO-50 on
    Mar 5 as the first payer; UMR (UMR01) paid $10 as the first payer on Mar 10 (PC300B), and Wausau reversed that on
    Apr 1 naming PC300B; Otherplan paid a $40 share as the second payer on Mar 20 and took it back on May 1. Wausau's
    reversal undoes the payment it took by claim number, never Wausau's own denial beside it (as the states pair a
    reversal, and as TB10 reads it): the first payer's answer that stands is the denial, so Otherplan's share was owed
    nothing, and the line is the $10 Wausau took from UMR. Read as undoing Wausau's denial, UMR's $10 stood as the first
    payer's answer, and Otherplan's $40 was counted as a takeback."""
    c = kind.conn
    usual(c)
    remit(c, "2026-03-05", "ZZ00T0462C001", [("99213", 150, 0, [("CO", "50", 150)], SVC_DAY)], **WAUSAU)
    claim_number(c, remit(c, PAID_ON, "ZZ00T0462C001", [line(c, paid=10)], **UMR)[0], "PC300B")
    claim_number(c, remit(c, "2026-04-01", "ZZ00T0462C001", [back(c, paid=10)], status="22", **WAUSAU)[0], "PC300B")
    remit(c, "2026-03-20", "ZZ00T0462C001", [line(c, paid=40)], status="2", **OTHER)
    remit(c, TAKEN_ON, "ZZ00T0462C001", [back(c, paid=40)], status="22", **OTHER)
    kind.reopen()
    audit(kind.conn, ON)
    assert [(x["category"], x["cents"]) for x in gaps(kind.conn) if x["key"].startswith("ZZ00T0462")] == [
        ("taken_back_in_window", 1000)]


@pytest.mark.parametrize("wkind", ["file", "compact"])
def test_detection_and_the_audit_read_a_reversal_by_claim_number_beside_its_payers_denial_alike(tmp_path, wkind):
    """The case above, read by detection and by the audit. Wausau denied C024's visit CO-50 on Apr 20; UMR paid $10 as
    the first payer on May 1 (PC300B); Otherplan paid a $40 share as the second payer on May 5; Wausau reversed UMR's
    $10 on May 10 naming PC300B, and Otherplan took its share back on Jun 10. Detection closes Otherplan's TAKEBACK as
    taken back correctly (Wausau's denial stands) and lists UMR's $10 TAKEBACK in Work now, beside Wausau's denial; the
    audit counts the $10, listed by it, never Otherplan's $40."""
    w = World(tmp_path, wkind)
    pcn = f"{WORLD_BILL}C024"
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60"), "20260301", **WAUSAU)
    w.remit([visit_denied_line(pcn, carc="50")], "20260420", **WAUSAU)
    pay = sv("99214", "223.65", "10.00", 1, "CAS*CO*45*213.65~", allowed="10.00")
    w.remit([_answer_as(pcn, "1", "223.65", "10.00", pay, "12", ctl="PC300B")], "20260501", **UMR)
    share = sv("99214", "223.65", "40.00", 1, "CAS*CO*45*183.65~", allowed="40.00")
    w.remit([_answer_as(pcn, "2", "223.65", "40.00", share, "12", ctl="OP9")], "20260505", **OTHER)
    taken = sv("99214", "-223.65", "-10.00", -1, "CAS*CO*45*-213.65~")
    w.remit([_answer_as(pcn, "22", "-223.65", "-10.00", taken, "12", ctl="PC300B")], "20260510", **WAUSAU)
    back_share = sv("99214", "-223.65", "-40.00", -1, "CAS*CO*45*-183.65~")
    w.remit([_answer_as(pcn, "22", "-223.65", "-40.00", back_share, "12", ctl="OP9")], "20260610", **OTHER)
    assert _both_read(w) == ([("DENIED_MEDICAL_NECESSITY", "work_now"), ("TAKEBACK", "done"), ("TAKEBACK", "work_now")],
                             [("listed", "taken_back_in_window", 1000)])
    w.store.close()


# ==================================================================== TB10: the payer answered it again with a denial
def _redenied(c, case: str, *, code: str = "99213", svc: str = SVC_DAY, paid_on: str = PAID_ON, taken_on: str = TAKEN_ON) -> None:
    """Testcare (usual $90 for 99213, none for 11102) paid ZZ00T0201C001's `code` $90 and took it back with a reversal;
    `case` says how it answered the service again (a claim of its own beside the reversal, unless said)."""
    usual(c)
    bill = "ZZ00T0201C001"
    if case == "denied_before_payment":     # denied first, paid on appeal, then taken back: no answer since the payment
        remit(c, plus(paid_on, -5), bill, [(code, 150, 0, [("CO", "50", 150)], svc)])
    remit(c, paid_on, bill, [line(c, code, day=svc)])
    tk = tk_of(c, remit(c, taken_on, bill, [back(c, code, day=svc)], status="22")[0])
    again = {"co50": [("CO", "50", 150)], "co50_undone": [("CO", "50", 150)], "pr204": [("PR", "204", 150)],
             "pr96": [("CO", "45", 50), ("PR", "96", 100)], "co45": [("CO", "45", 150)], "co18": [("CO", "18", 150)],
             "co50_paid_again": [("CO", "50", 150)], "co50_and_pr204": [("CO", "50", 100), ("PR", "204", 50)],
             "pr1_part": [("CO", "45", 120), ("PR", "1", 30)], "pr204_as_second": [("PR", "204", 150)],
             "paid_part_pr204": [("PR", "204", 140)]}.get(case)
    if case == "co50_before":               # denied on a remittance of its own, then the payment reversed
        remit(c, plus(taken_on, -10), bill, [(code, 150, 0, [("CO", "50", 150)], svc)])
    elif case == "co50_whole_claim":        # the claim denied as a whole (status 4)
        add_claim(c, tk, bill, [(code, 150, 0, [("CO", "50", 150)], svc)], status="4")
    elif again is not None:                 # (as the second payer: status 2)
        add_claim(c, tk, bill, [(code, 150, 10 if case.startswith("paid_part") else 0, again, svc)],
                  status="2" if case.endswith("as_second") else "1")
    if case == "co50_undone":               # the payer reversed its denial since: no answer of it stands
        remit(c, plus(taken_on, 20), bill, [(code, -150, 0, [("CO", "50", -150)], svc)], status="22")
    elif case == "co50_paid_again":         # and paid it since
        remit(c, plus(taken_on, 20), bill, [line(c, code, day=svc)])
    elif case == "negative_line_pr204":     # a line paid below zero since, PR-204 on it: a takeback, never a $0 answer
        remit(c, plus(taken_on, 5), bill, [(code, 150, -90, [("PR", "204", 150), ("CO", "45", -60)], svc)])


@pytest.mark.parametrize("case,want,to_patient", [
    ("co50", [("denial_in_window", 9000)], 0),          # its denial is the money: the denial rule's line
    ("co50_before", [("denial_in_window", 9000)], 0),   # denied before the reversal came: the same
    ("co50_whole_claim", [("denial_in_window", 9000)], 0),  # the claim denied as a whole
    ("pr204", [], 9000),                                # not covered by the plan: the patient's, counted apart
    ("pr96", [], 9000),                                 # a non-covered charge on the patient: the same
    ("co50_and_pr204", [("denial_in_window", 9000)], 0),  # a denial on the practice beside it: the denial's
    ("co45", [("taken_back_in_window", 9000)], 0),      # a routine reason only (TB7's): the takeback stands
    ("co18", [("taken_back_in_window", 9000)], 0),      # a copy of the payment: the payer restating it, the takeback stands
    ("co50_undone", [("taken_back_in_window", 9000)], 0),   # its denial reversed since: no answer stands
    ("co50_paid_again", [], 0),                         # paid again since: nothing to collect
    ("denied_before_payment", [("taken_back_in_window", 9000)], 0),  # no answer since the payment taken back
    ("none", [("taken_back_in_window", 9000)], 0),      # taken back and never answered again
    ("pr1_part", [("taken_back_in_window", 6000)], 0),  # $30 on the deductible: a share moved, read as before ($60 owed)
    ("pr204_as_second", [("taken_back_in_window", 9000)], 0),  # answered again as a second payer: no first answer
    ("paid_part_pr204", [("taken_back_in_window", 8000)], 0),  # $10 paid again: a payment, $80 still owed by the payer
    ("negative_line_pr204", [("taken_back_in_window", 9000)], 0),  # a line paid below zero is no answer onto the patient
])
def test_a_takeback_its_payer_answered_again_with_a_denial_is_the_denials_money(kind, case, want, to_patient):
    """TB10. The payer that took a payment back answered the service again since, and that answer stands: $0 with a denial
    reason the denial rule counts. As detection reads it, the new answer is the work (no TAKEBACK beside it), so the
    money is the denial rule's line (its reading of EMA, the patient's share, its window, held by the denial's items),
    never a takeback beside it. One that put the service on the patient (PR-204, PR-96) is the patient's, counted apart
    in the row's note. A routine reason only, a copy (CO-18), a denial undone since, a payment since, or no answer since
    the payment leave the takeback as it was."""
    c = kind.conn
    _redenied(c, case)
    kind.reopen()
    a = audit(kind.conn, ON)
    assert [(x["category"], x["cents"]) for x in gaps(kind.conn) if x["key"].startswith("ZZ00T0201")] == want
    r = a["rows"]["takebacks"]
    assert (r.get("to_patient_n") or 0, r.get("to_patient_cents") or 0) == ((1, to_patient) if to_patient else (0, 0))


def test_a_takeback_answered_again_with_a_denial_no_usual_amount_sizes_stays_a_takeback(kind):
    """TB10 with no usual amount for the code (11102 at Testcare): the denial rule could count the service only with its
    charge, never in the dollars, so the takeback's own $90, what was taken, stays the line."""
    c = kind.conn
    _redenied(c, "co50", code="11102")
    kind.reopen()
    audit(kind.conn, ON)
    assert [(x["category"], x["cents"]) for x in gaps(kind.conn) if x["key"].startswith("ZZ00T0201")] == [
        ("taken_back_in_window", 9000)]


@pytest.mark.parametrize("state,lst", [("work_now", "listed"), ("done", "held")])
def test_a_takeback_answered_again_with_a_denial_is_held_by_the_denials_item(kind, state, lst):
    """TB10 held: the denial's own item holds the service as its state says (Work now: listed; done: held by it), the
    line the denial's, never the takeback's."""
    c = kind.conn
    _redenied(c, "co50")
    add_item(c, "F-redenied", signal="DENIED_MEDICAL_NECESSITY", patient_control_number="ZZ00T0201C001", service_date=SVC_DAY,
             procedure_code="99213", payment_date=TAKEN_ON, carc="50", work_state=state, status="open" if state == "work_now" else "resolved")
    kind.reopen()
    audit(kind.conn, ON)
    got = [(x["category"], x["cents"]) for x in gaps(kind.conn, lst=lst) if x["key"].startswith("ZZ00T0201")]
    assert got == [("denial_in_window", 9000)]


def test_a_takeback_answered_again_with_a_denial_takes_the_denials_window(kind, monkeypatch):
    """TB10's window: Testcare paid on Jan 10, 2025, denied the service again on Nov 21, 2025 and took the payment back on
    Dec 1, 2025. On May 25, 2026 the denial's window, from Nov 21, has closed while the takeback's, from Dec 1, has not:
    the line is the denial's, past its window (as the denial's item expires), never a takeback still inside one."""
    every_limit_confirmed(monkeypatch)
    c = kind.conn
    _redenied(c, "co50_before", svc="2025-01-06", paid_on="2025-01-10", taken_on="2025-12-01")
    kind.reopen()
    audit(kind.conn, "2026-05-25")
    assert [x for x in gaps(kind.conn) if x["key"].startswith("ZZ00T0201")] == []
    assert [(x["category"], x["cents"], x["deadline"]) for x in gaps(kind.conn, lst="past_window")
            if x["key"].startswith("ZZ00T0201")] == [("denial_in_window", 9000, "2026-05-20")]


@pytest.mark.parametrize("on,to_patient", [("2026-05-25", 9000), ("2026-07-01", 0)])
def test_a_takeback_answered_again_onto_the_patient_is_counted_apart_inside_its_window(kind, on, to_patient, monkeypatch):
    """TB10's patient part inside the takeback's window only: Testcare paid on Jan 10, 2025 and on Dec 1, 2025 took it back
    and answered it again with PR-204. Counted apart as the patient's while the window from Dec 1 is open (May 25, 2026),
    never once it has closed (Jul 1, 2026), as the share a new answer moved is."""
    every_limit_confirmed(monkeypatch)
    c = kind.conn
    _redenied(c, "pr204", svc="2025-01-06", paid_on="2025-01-10", taken_on="2025-12-01")
    kind.reopen()
    a = audit(kind.conn, on)
    assert [x for x in gaps(kind.conn) if x["key"].startswith("ZZ00T0201")] == []
    r = a["rows"]["takebacks"]
    assert (r.get("to_patient_n") or 0, r.get("to_patient_cents") or 0) == ((1, to_patient) if to_patient else (0, 0))


def test_a_takeback_answered_again_with_a_denial_across_a_year_end(kind):
    """TB10 across a year end: a Dec 29, 2025 visit paid on Dec 31 and answered again on Jan 5, 2026 with the reversal and a
    $0 CO-50: the denial's line."""
    c = kind.conn
    _redenied(c, "co50", svc="2025-12-29", paid_on="2025-12-31", taken_on="2026-01-05")
    kind.reopen()
    audit(kind.conn, "2026-03-01")
    assert [(x["category"], x["cents"]) for x in gaps(kind.conn) if x["key"].startswith("ZZ00T0201")] == [("denial_in_window", 9000)]


# ======= the fourth review of takebacks-2, its first note: another payer's first answer since the takeback put it on the patient
@pytest.mark.parametrize("case,want,to_patient", [
    ("deductible", [], 9000),                           # UMR as the first payer: $0, the $90 on the deductible (PR-1)
    ("coinsurance", [], 5000),                          # UMR as the first payer: $40 paid, $50 on the coinsurance (PR-2)
    ("deductible_as_second", [("taken_back_in_window", 9000)], 0),  # UMR as the second payer (status 2): no first answer
    ("deductible_after_another", [("taken_back_in_window", 9000)], 0),  # processed after another payer's (CO-23): a share
    ("deductible_reversed", [("taken_back_in_window", 9000)], 0),  # UMR reversed that answer since: nothing of it stands
])
def test_another_payers_first_answer_since_the_takeback_onto_the_patient_is_the_patients(kind, case, want, to_patient):
    """The fourth review of takebacks-2, its first note (on the group's base too). Testcare (its usual $90 for 99213) paid
    $90 on Mar 10 and took it back on May 1; on May 20 UMR (UMR01) answered the service as the first payer (claim status
    1): the right payer was billed, and detection reads that answer as the work on the service (no TAKEBACK beside it,
    detect._taken_back_items). What it put on the patient (a deductible, a coinsurance or a copay) is the patient's to
    pay, never Testcare's: counted apart, as the taking payer's own new answer onto the patient is. Read as nobody's, the
    $90 (or the $50 UMR did not pay) was a gap no item could hold. An answer as the second payer, one processed after
    another payer's (CARC 22 or 23: a second payer's share, as detection reads it), or one UMR reversed since, leaves
    Testcare's takeback standing."""
    c = kind.conn
    usual(c)
    remit(c, PAID_ON, "ZZ00T0471C001", [line(c)])
    remit(c, TAKEN_ON, "ZZ00T0471C001", [back(c)], status="22")
    paid, adj = (40, [("PR", "2", 50), ("CO", "45", 60)]) if case == "coinsurance" else (0, [("PR", "1", 90), ("CO", "45", 60)])
    if case == "deductible_after_another":
        adj = [("PR", "1", 90), ("OA", "23", 60)]
    remit(c, "2026-05-20", "ZZ00T0471C001", [("99213", 150, paid, adj, SVC_DAY)],
          status="2" if case == "deductible_as_second" else "1", **UMR)
    if case == "deductible_reversed":
        remit(c, "2026-05-25", "ZZ00T0471C001", [("99213", -150, 0, [(g, r, -a) for g, r, a in adj], SVC_DAY)], status="22",
              **UMR)
    kind.reopen()
    a = audit(kind.conn, ON)
    assert [(x["category"], x["cents"]) for x in gaps(kind.conn) if x["key"].startswith("ZZ00T0471")] == want
    r = a["rows"]["takebacks"]
    assert (r.get("to_patient_n") or 0, r.get("to_patient_cents") or 0) == ((1, to_patient) if to_patient else (0, 0))


@pytest.mark.parametrize("wkind", ["file", "compact"])
@pytest.mark.parametrize("status,want", [
    ("1", ([], [])),
    ("2", ([("TAKEBACK", "work_now")], [("listed", "taken_back_in_window", 11760)])),
])
def test_detection_and_the_audit_read_another_payers_first_answer_onto_the_deductible_alike(tmp_path, wkind, status, want):
    """The note above, read by detection and by the audit. Testcare paid C024's visit $117.60 on May 20 and reversed it
    on Jun 10; on Jun 20 UMR answered it with $0, all $117.60 on the deductible. As the first payer (status 1), detection
    reads UMR's answer as the work and lists nothing, and the audit counts nothing on the table (the patient's share,
    counted apart). As the second payer (status 2), both list Testcare's takeback."""
    w = World(tmp_path, wkind)
    pcn = f"{WORLD_BILL}C024"
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60"), "20260301", **TESTCARE)
    w.remit([visit_paid(pcn, payer_ctl="TC9")], "20260520", **TESTCARE)
    w.remit([visit_reversed(pcn, payer_ctl="TC9")], "20260610", **TESTCARE)
    ded = sv("99214", "223.65", "0.00", 1, "CAS*PR*1*117.60~CAS*CO*45*106.05~")
    w.remit([_answer_as(pcn, status, "223.65", "0.00", ded, "12", ctl="PC300C", patient="117.60")], "20260620", **UMR)
    assert _both_read(w) == want
    w.store.close()


@pytest.mark.parametrize("case,want,to_patient", [
    ("between", [], 9000),                              # Apr 1, after the payment and before the takeback: the work too
    ("before_the_payment", [("taken_back_in_window", 9000)], 0),  # Mar 5, before the payment: Testcare paid after it
    ("before_the_repayment", [("taken_back_in_window", 9000)], 0),  # Apr 5, before the repayment the newest takeback took
    ("payment_not_on_file", [("taken_back_in_window", 9000)], 0),  # a payment no 835 on file carries: whose, not known
    ("second_share", [("taken_back_in_window", 9000)], 0),  # Testcare paid a second payer's share: UMR's deductible is its
                                                        # basis, the share still owed
])
def test_another_payers_first_answer_onto_the_patient_counts_after_the_payment_the_newest_takeback_took(kind, case, want,
                                                                                                      to_patient):
    """The fourth review's note, its edge: when. Detection reads another payer's first answer as the work on a payment
    taken back once it came after that payment (detect._taken_back_items: answered again since the payment). Testcare
    paid $90 on Mar 10 and took it back on May 1; UMR answered as the first payer, $0 with the $90 on the deductible. On
    Apr 1, between the payment and the takeback, the answer is the work, and its deductible the patient's, as after the
    takeback. On Mar 5, before Testcare paid, it is no answer since the payment: Testcare's takeback stands, as
    detection lists it. And when Testcare took a first payment back on Apr 1, paid again on Apr 10 and took that back
    on May 1, an answer of Apr 5 came before the repayment the newest takeback took: detection lists the repayment's
    TAKEBACK, and the audit counts it (read from the first takeback, it was set apart as the patient's). Only a first
    payer's payment taken back is so answered: a second payer's share taken back (claim status 2) is owed on what the
    first payer put on the patient, and stays counted, as TB15 reads it; and a takeback of a payment no 835 on file
    carries, whose kind is not known, stays counted as before (never set apart on a guess)."""
    c = kind.conn
    usual(c)
    if case != "payment_not_on_file":
        remit(c, PAID_ON, "ZZ00T0472C001", [line(c)], status="2" if case == "second_share" else "1")
    if case == "before_the_repayment":
        remit(c, "2026-04-01", "ZZ00T0472C001", [back(c)], status="22")
        remit(c, "2026-04-10", "ZZ00T0472C001", [line(c)])
    remit(c, TAKEN_ON, "ZZ00T0472C001", [back(c)], status="22")
    on = {"between": "2026-04-01", "before_the_payment": "2026-03-05",
          "before_the_repayment": "2026-04-05"}.get(case, "2026-05-20")
    remit(c, on, "ZZ00T0472C001", [("99213", 150, 0, [("PR", "1", 90), ("CO", "45", 60)], SVC_DAY)], **UMR)
    kind.reopen()
    a = audit(kind.conn, ON)
    assert [(x["category"], x["cents"]) for x in gaps(kind.conn) if x["key"].startswith("ZZ00T0472")] == want
    r = a["rows"]["takebacks"]
    assert (r.get("to_patient_n") or 0, r.get("to_patient_cents") or 0) == ((1, to_patient) if to_patient else (0, 0))


@pytest.mark.parametrize("wkind", ["file", "compact"])
@pytest.mark.parametrize("case,want", [
    ("between", ([], [])),
    ("before_the_payment", ([("TAKEBACK", "work_now")], [("listed", "taken_back_in_window", 11760)])),
    ("before_the_repayment", ([("TAKEBACK", "work_now")], [("listed", "taken_back_in_window", 11760)])),
])
def test_detection_and_the_audit_read_when_another_payers_first_answer_onto_the_deductible_came_alike(tmp_path, wkind, case,
                                                                                                     want):
    """The edge above, read by detection and by the audit. Testcare paid C024's visit $117.60 on May 20 and reversed it
    on Jun 10 (or reversed a first payment of May 1 on May 10 and paid again on May 20); UMR answered as the first payer,
    $0 with all of it on the deductible, on Jun 1 (between the payment and the takeback), on May 15 (before the payment)
    or on May 15 (before the repayment). Between, detection lists nothing and the audit counts nothing on the table;
    before the payment the newest takeback took, both list Testcare's takeback."""
    w = World(tmp_path, wkind)
    pcn = f"{WORLD_BILL}C024"
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60"), "20260301", **TESTCARE)
    ded = sv("99214", "223.65", "0.00", 1, "CAS*PR*1*117.60~CAS*CO*45*106.05~")
    umr = _answer_as(pcn, "1", "223.65", "0.00", ded, "12", ctl="PC300C", patient="117.60")
    if case == "before_the_repayment":
        w.remit([visit_paid(pcn, payer_ctl="TC8")], "20260501", **TESTCARE)
        w.remit([visit_reversed(pcn, payer_ctl="TC8")], "20260510", **TESTCARE)
    if case != "between":
        w.remit([umr], "20260515", **UMR)
    w.remit([visit_paid(pcn, payer_ctl="TC9")], "20260520", **TESTCARE)
    if case == "between":
        w.remit([umr], "20260601", **UMR)
    w.remit([visit_reversed(pcn, payer_ctl="TC9")], "20260610", **TESTCARE)
    assert _both_read(w) == want
    w.store.close()


# ================================= release 2's merge with release 1: where the takeback rule meets release 1's audit rules
def _cut_alone(c, case: str) -> str:
    """Testcare (usual $90 for 99213) paid ZZ00T0801C001's 99213 $90 on Mar 10 and took it back on May 1; beside the
    reversal its new answer pays nothing, with the reasons `case` names (on the line, unless said). Returns the bill."""
    usual(c)
    bill = "ZZ00T0801C001"
    if case == "co42_claim_after_denial":   # denied on Mar 5 (CO-50), paid on appeal, then taken back
        remit(c, "2026-03-05", bill, [("99213", 150, 0, [("CO", "50", 150)], SVC_DAY)])
    remit(c, PAID_ON, bill, [line(c)])
    tk = tk_of(c, remit(c, TAKEN_ON, bill, [back(c)], status="22")[0])
    again = {"co42": [("CO", "42", 150)], "b6": [("CO", "B6", 150)], "oa42": [("OA", "42", 150)],
             "co42_pr1": [("CO", "42", 120), ("PR", "1", 30)], "co42_pr204": [("CO", "42", 100), ("PR", "204", 50)],
             "co42_co18": [("CO", "42", 100), ("CO", "18", 50)], "co42_co209": [("CO", "42", 100), ("CO", "209", 50)],
             "co42_as_second": [("CO", "42", 150)]}.get(case, [])
    keys = add_claim(c, tk, bill, [("99213", 150, 0, again, SVC_DAY)], status="2" if case.endswith("as_second") else "1")
    if case.startswith("co42_claim"):       # CO-42 written at the claim's level only, the line with no reason of its own
        ck = c.execute("SELECT claim_key FROM lines WHERE line_key = ?", (keys[0],)).fetchone()[0]
        c.execute("""INSERT INTO adjustments (transaction_key, claim_key, line_key, level, group_code, reason_code, amount_cents)
                     VALUES (?, ?, NULL, 'claim', 'CO', '42', 15000)""", (tk, ck))
        c.commit()
    return bill


@pytest.mark.parametrize("case,want,to_patient", [
    ("co42", [("denial_in_window", 9000)], 0),          # CO-42 alone, nothing paid or put on anyone: the whole line refused
    ("b6", [("denial_in_window", 9000)], 0),            # B6 alone: the same
    ("oa42", [("denial_in_window", 9000)], 0),          # under OA: the same, as the denial rule reads it
    ("co42_pr1", [("taken_back_in_window", 6000)], 0),  # $30 on the deductible: a price cut and a share moved ($60 owed)
    ("co42_pr204", [], 9000),                           # the rest on the patient (PR-204): the patient's, counted apart
    ("co42_co18", [("taken_back_in_window", 9000)], 0),  # beside a copy of the payment: the takeback stands (TB10's CO-18)
    ("co42_co209", [("taken_back_in_window", 9000)], 0),  # beside money for a next payer (CO-209): a price cut
    ("co42_as_second", [("taken_back_in_window", 9000)], 0),  # answered as a second payer: no first answer
    ("co42_claim", [("taken_back_in_window", 9000)], 0),  # at the claim's level only: the denial rule never reads it there
    ("co42_claim_after_denial", [("taken_back_in_window", 9000)], 0),  # nor beside a denial from before the payment
])
def test_a_takeback_answered_again_with_co42_or_b6_alone_is_the_denials_money_as_release_1_reads_it(kind, case, want,
                                                                                                   to_patient):
    """TB10 against release 1's denials_writeoffs-2 (the first review of the r2a merge, M1). Release 1's denial rule counts
    CO-42 or B6 alone on a first payer's line that paid nothing and put nothing on the patient (PR, any reason) or a next
    payer (CO-209) as the payer's refusal of the whole line, as detection lists it (DENIED_OTHER). TB10 read such an
    answer as no denial (both codes are routine elsewhere), so the takeback beside it stayed the line: counted in the
    takebacks row, by the takeback's window, while the denial rule found the same money. Now TB10 reads them as the
    denial rule does: the payer's new answer is the denial's money. Beside a patient share, a copy of the payment, as a
    second payer's answer, or written at the claim's level only (where the denial rule never reads them) they are a
    price cut, and the takeback is read as before."""
    c = kind.conn
    bill = _cut_alone(c, case)
    kind.reopen()
    a = audit(kind.conn, ON)
    assert [(x["category"], x["cents"]) for x in gaps(kind.conn) if x["key"].startswith(bill[:9])] == want
    r = a["rows"]["takebacks"]
    assert (r.get("to_patient_n") or 0, r.get("to_patient_cents") or 0) == ((1, to_patient) if to_patient else (0, 0))


@pytest.mark.parametrize("wkind", ["file", "compact"])
@pytest.mark.parametrize("cas", ["CAS*CO*42*223.65~", "CAS*CO*B6*223.65~"])
def test_detection_and_the_audit_read_a_takeback_answered_again_with_co42_or_b6_alone_alike(tmp_path, wkind, cas):
    """M1, read by both. Testcare paid C024's visit $117.60 on May 20 and on Jun 10 reversed it, its new answer beside
    the reversal $0 with CO-42 (or B6) for the whole charge. Detection lists the payer's refusal as the work (no
    TAKEBACK beside the new answer of the same payer); the audit lists it as the denial's money, by its item."""
    w = World(tmp_path, wkind)
    pcn = f"{WORLD_BILL}C024"
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60"), "20260301", **TESTCARE)
    w.remit([visit_paid(pcn, payer_ctl="TC9")], "20260520", **TESTCARE)
    again = _answer_as(pcn, "1", "223.65", "0.00", sv("99214", "223.65", "0.00", 1, cas), "12", ctl="TC10")
    w.remit([visit_reversed(pcn, payer_ctl="TC9"), again], "20260610", **TESTCARE)
    assert _both_read(w) == ([("DENIED_OTHER", "work_now")], [("listed", "denial_in_window", 11760)])
    w.store.close()


@pytest.mark.parametrize("field,category,held", [
    ("also_keys", "taken_back_in_window", True),    # a takeback's other key (TB9, TB14): its items hold the line
    ("also", "denial_in_window", False),            # release 1's other bill of one service under two bills: who it is only
    ("also", "taken_back_in_window", False),
])
def test_a_takebacks_other_keys_and_release_1s_other_bill_are_two_fields(kind, field, category, held):
    """The r2a merge's silent clash: the line field 'also' had two meanings. Release 1's names the other bill of one
    service under two bills (selfcheck._one_service), which _idents reads so a gap is the same line as last week's under
    either bill; takebacks' named the keys whose items hold a takeback, which _line_entries read. Each side read the
    other's value. A takeback's keys are now 'also_keys': an item on such a key holds the line, and the gap stays its own
    key's; release 1's other bill never holds a line by its items (_alt_entries reads that bill's items for EMA's line)."""
    c = kind.conn
    key, other = f"ZZ00T0811|{SVC_DAY}|99213", f"ZZ00T0812|{SVC_DAY}|99213"
    add_item(c, "F-other", signal="DENIED_AUTH", patient_control_number="ZZ00T0812C001", service_date=SVC_DAY,
             procedure_code="99213", payment_date="2026-05-20", carc="197")
    kind.reopen()
    idx = sc._item_index(kind.conn)
    ln = {"key": key, "category": category, "taken_on": TAKEN_ON, "paid_on": PAID_ON, field: [other]}
    assert [e[0] for e in sc._line_entries(idx, ln)] == (["F-other"] if held else [])
    kind_, turn = sc._kind_of(ln), sc._turn_of(category)
    assert sc._idents(ln) == [(key, kind_, turn)] + ([(other, kind_, turn)] if field == "also" else [])


def test_a_whole_claim_denial_holds_a_takeback_from_the_payment_the_takeback_took_not_another_payers_share(kind):
    """Release 1 dated a takeback's payment (the line's 'paid_on', which a whole claim's denial must reach to hold it) as
    the newest payment before the takeback, any payer's; takebacks reads which payment the newest takeback took
    (_what_stands, by its payer). Testcare paid ZZ00T0821C001's 99213 $90 on Mar 10; Otherplan denied the claim as a whole
    on Apr 1 (C002), its item listing the 99213; Thirdplan paid a $20 share as a second payer on Apr 10 (C003); Testcare
    took its $90 back on May 1. The payment taken back is Mar 10's: the denial came after it and holds the $90 still
    taken (Thirdplan's $20 share as second payer, under half of the worth, is no money that came back: gate L2 of release
    2's detection group, merged after this test was written at $70). Read as Thirdplan's share of Apr 10, the denial
    looked too early and the line was a gap with no item."""
    c = kind.conn
    usual(c)
    bill, svc = "ZZ00T0821", SVC_DAY
    remit(c, PAID_ON, bill + "C001", [line(c)])
    remit(c, "2026-04-01", bill + "C002", [("99213", 150, 0, [("CO", "197", 150)], svc)], status="4", **OTHER)
    remit(c, "2026-04-10", bill + "C003", [("99213", 150, 20, [("CO", "45", 130)], svc)], status="2",
          payer="THIRDPLAN HEALTH", payer_id="TP001")
    remit(c, TAKEN_ON, bill + "C001", [back(c)], status="22")
    add_item(c, "F-cdu-821", signal="CLAIM_DENIED_UNPAID", patient_control_number=bill + "C002", service_date=svc,
             procedure_code=None, payment_date="2026-04-01", shortfall_cents=15000, expected_cents=15000,
             evidence='{"codes": ["99213"], "unpaid": [["99213", "%s"]], "not_pursued_alone": []}' % svc)
    kind.reopen()
    audit(kind.conn, ON)
    got = [(lst, x["category"], x["cents"], x["finding_id"]) for lst in sc.AUDIT_LISTS for x in gaps(kind.conn, None, lst)
           if x["key"].startswith(bill)]
    assert got == [("listed", "taken_back_in_window", 9000, "F-cdu-821")], got
