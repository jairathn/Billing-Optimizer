"""
The weekly self-audit's lines no item works (its gaps), read one by one (release 2, 21 Dec 2026). Some of them were no
money at all: the audit read a line the payer owes nothing on as money left on the table, where detection's own rules
read it right. Each rule here is the audit reading such a line as the lists do:

- a line billed at a token ($1 or less: a drug the practice did not buy, billed at a penny so the line goes out) is
  nothing to appeal, denied or written off, and a claim never answered owes nothing on a line under $1;
- the payer's note that it processed the practice's adjustment request (CO-129 with remark N770) is no answer to the
  service where another answer of that payer stands;
- a payer that answered a service again with its takeback gave it a new price: a second payer's share worked out again,
  or a later procedure cut by the multiple-procedure rule. Counted apart, with its dollars;
- a denial EMA wrote off is dated by the plan its own remittance names (a Medicare Advantage plan's 120 days, where EMA's
  name for the company gives the commercial plans' two years).

Invented data only (tests/test_selfcheck.py's and tests/test_audit_money_rules.py's builders). Every rule test runs on
the server's file store, the compact store of the serverless host and that store's image opened again.
"""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import selfcheck as sc  # noqa: E402
from tests.test_audit_money_rules import TODAY, _env, _sent_837, audit, denial, gaps, kind, usual  # noqa: E402,F401  (fixtures)
from tests.test_audit_more_writeoffs import posted, written_off  # noqa: E402
from tests.test_selfcheck import add_item, ema_line, payment, remit  # noqa: E402

SVC = "2026-09-20"
CATS = ("denial_in_window", "auto_written_off_appealable", "second_payer_denied", "unanswered_in_filing_limit",
        "taken_back_in_window")


def on_list(kind, lst: str = "gap") -> dict[str, tuple]:
    """The audit's lines on one list: {key: (category, cents, sized or with their charge)}."""
    kind.reopen()
    audit(kind.conn)
    return {x["key"]: (x["category"], x["cents"]) for x in gaps(kind.conn, lst=lst) if x["category"] in CATS}


# ====================================================================================== 1. a line billed at a token
def test_a_denied_line_billed_at_a_dollar_or_less_is_nothing_to_appeal(kind):
    """The payer denied three lines of a drug nobody has a usual price for: billed at a penny, at $1.00 and at $1.50. The
    first two are tokens, as detection's rule for a line paid nothing reads them (a charge of $1 or less is nothing to
    appeal); the third is a line with no usual payment, counted with its charge."""
    c = kind.conn
    for n, charge in ((11, 0.01), (12, 1.00), (13, 1.50)):
        denial(c, n, charge=charge, code="J3590", carc="197")
    assert on_list(kind) == {f"ZZ00T0013|{SVC}|J3590": ("denial_in_window", 0)}


def test_a_token_line_beside_a_denied_service_of_its_code_is_no_unit_of_it(kind):
    """One claim bills a code twice, at $150 and at a penny, and both lines are denied: one unit is owed, not two."""
    c = kind.conn
    usual(c)
    remit(c, "2026-10-01", "ZZ00T0014C001", [("99213", 150, 0, [("CO", "197", 150)], SVC), ("99213", 0.01, 0, [("CO", "197", 0.01)], SVC)])
    assert on_list(kind) == {f"ZZ00T0014|{SVC}|99213": ("denial_in_window", 9000)}


def test_a_second_payers_denial_of_a_token_line_is_nothing_either(kind):
    c = kind.conn
    for n, charge, paid, share in ((15, 1.00, 0.60, 0.40), (16, 2.00, 0.50, 1.50)):
        pcn = f"ZZ00T{n:04d}C001"
        remit(c, "2026-10-01", pcn, [("J3590", charge, paid, [("PR", "2", share)], SVC)], payer="MEDICARE KY", payer_id="15102", cfi="MB")
        remit(c, "2026-10-10", pcn, [("J3590", charge, 0, [("CO", "197", charge)], SVC)], status="2")
    assert on_list(kind) == {f"ZZ00T0016|{SVC}|J3590": ("second_payer_denied", 150)}


def test_ema_writing_off_a_token_line_is_no_money(kind):
    """EMA wrote three denied lines off by its posting rule: billed at a penny, at $1.00 and at $6.00. Only the last is a
    line to look at."""
    c = kind.conn
    for link, cents in ((21, 1), (22, 100), (23, 600)):
        written_off(c, link, code="J3590", charges=cents, written=cents, svc=SVC, posted="2026-10-02",
                    reasons=(("CO", "197", "other"),))
    assert on_list(kind) == {f"ZZ00T0023|{SVC}|J3590": ("auto_written_off_appealable", 0)}


def test_a_claim_never_answered_owes_nothing_on_a_line_under_a_dollar(kind):
    """The never-answered rule's own bar, as detection's: a line under $1 is owed nothing; one billed at $1.00 is a line."""
    c = kind.conn
    for link, cents in ((31, 1), (32, 99), (33, 100)):
        ema_line(c, link, svc="2026-06-20", cpt="J3590", bill=f"ZZ00T{link:04d}", charges=cents, ins_charges=cents, balance=cents,
                 first_charge_posted="2026-06-21")
    assert on_list(kind) == {"ZZ00T0033|2026-06-20|J3590": ("unanswered_in_filing_limit", 0)}


def test_the_token_bars_are_detections_own():
    from remitwatch import detect
    assert sc.TOKEN_CHARGE_CENTS == 100 and detect.NO_CHARGE_CENTS == 100


# ============================================================ 2. the payer's note that it processed an adjustment request
def notice(c, pcn: str, paid_on: str, lines: list, *, remark: str | None = "N770", level: str = "line", number: str | None = None,
           **kw) -> list[str]:
    """The payer's note on a corrected claim: each line at $0 with CO-129 alone, and remark N770 (the adjustment request was
    processed, the original claim has been adjusted), on the lines or on the claim."""
    keys = remit(c, paid_on, pcn, [(code, charge, 0, [("CO", "129", charge)] if level == "line" else [], svc)
                                   for code, charge, svc in lines], status="4", **kw)
    ck = keys[0].rsplit("-L", 1)[0]
    tk = ck.rsplit("-C", 1)[0]
    if level == "claim":
        for code, charge, _svc in lines:
            c.execute("""INSERT INTO adjustments (transaction_key, claim_key, line_key, level, group_code, reason_code, amount_cents)
                         VALUES (?,?,NULL,'claim','CO','129',?)""", (tk, ck, int(charge * 100)))
    if remark:
        for lk in keys if level == "line" else [None]:
            c.execute("""INSERT INTO remarks (transaction_key, claim_key, line_key, level, qualifier, code) VALUES (?,?,?,?,'HE',?)""",
                      (tk, ck, lk, level, remark))
    if number:
        c.execute("UPDATE claims SET payer_claim_control_number = ? WHERE claim_key = ?", (number, ck))
    c.commit()
    return keys


def back(c, pcn: str, paid_on: str, code: str, charge: float, paid: float, adj: list, svc: str = SVC, **kw) -> None:
    """The payer's reversal of an answer (claim status 22): its amounts negated."""
    remit(c, paid_on, pcn, [(code, -charge, -paid, [(g, r, -a) for g, r, a in adj], svc)], status="22", **kw)


def test_the_payers_note_of_an_adjustment_request_is_no_answer_where_another_stands(kind):
    """The practice corrected a claim; the payer reversed its first answer, answered the corrected claim onto the patient's
    deductible, and on the same day sent the note that it processed the request (CO-129 with remark N770). The note is no
    denial: the answer it speaks of stands. Read as the newest answer, it was a denial of $90 that no item works."""
    c = kind.conn
    usual(c)
    for n, level in ((41, "line"), (42, "claim")):
        pcn = f"ZZ00T{n:04d}C001"
        first = [("CO", "45", 60), ("PR", "1", 90)]
        remit(c, "2026-10-01", pcn, [("99213", 150, 0, first, SVC)])
        back(c, pcn, "2026-10-20", "99213", 150, 0, first)
        remit(c, "2026-10-20", pcn, [("99213", 150, 0, first, SVC)])
        notice(c, pcn, "2026-10-20", [("99213", 150, SVC)], level=level)
    assert on_list(kind) == {}


def test_a_denial_behind_the_note_is_judged_as_the_newest_answer(kind):
    """The payer denied the claim (CO-197), and then sent only its note on the corrected claim: the denial is still the
    payer's answer to the service, by its own reason and its own date."""
    c = kind.conn
    usual(c)
    denial(c, 43)
    notice(c, "ZZ00T0043C001", "2026-10-20", [("99213", 150, SVC)])
    assert on_list(kind) == {f"ZZ00T0043|{SVC}|99213": ("denial_in_window", 9000)}
    g = next(x for x in gaps(kind.conn) if x["key"].startswith("ZZ00T0043"))
    assert g["reason"] == "197", g


def test_a_note_with_nothing_else_standing_stays_on_the_table(kind):
    """The payer took back its only answer and sent the note: nothing it said about the service stands, and nobody was paid.
    The line stays counted, never dropped with the note."""
    c = kind.conn
    usual(c)
    first = [("CO", "45", 60), ("PR", "1", 90)]
    remit(c, "2026-10-01", "ZZ00T0044C001", [("99213", 150, 0, first, SVC)])
    back(c, "ZZ00T0044C001", "2026-10-20", "99213", 150, 0, first)
    notice(c, "ZZ00T0044C001", "2026-10-20", [("99213", 150, SVC)])
    # and a claim whose only 835 is the note
    notice(c, "ZZ00T0045C001", "2026-10-20", [("99213", 150, SVC)])
    assert on_list(kind) == {f"ZZ00T0044|{SVC}|99213": ("denial_in_window", 9000), f"ZZ00T0045|{SVC}|99213": ("denial_in_window", 9000)}


def test_reason_129_without_the_remark_or_beside_another_reason_is_a_denial_of_its_own(kind):
    c = kind.conn
    usual(c)
    allowed = [("CO", "45", 60), ("PR", "1", 90)]
    remit(c, "2026-10-01", "ZZ00T0046C001", [("99213", 150, 0, allowed, SVC)])
    notice(c, "ZZ00T0046C001", "2026-10-20", [("99213", 150, SVC)], remark=None)
    remit(c, "2026-10-01", "ZZ00T0047C001", [("99213", 150, 0, allowed, SVC)])
    keys = notice(c, "ZZ00T0047C001", "2026-10-20", [("99213", 150, SVC)])
    c.execute("UPDATE adjustments SET amount_cents = 10000 WHERE line_key = ?", (keys[0],))
    c.execute("""INSERT INTO adjustments (transaction_key, claim_key, line_key, level, group_code, reason_code, amount_cents)
                 SELECT transaction_key, claim_key, line_key, level, 'CO', '252', 5000 FROM adjustments WHERE line_key = ?""", (keys[0],))
    c.commit()
    got = on_list(kind)
    assert set(got) == {f"ZZ00T0046|{SVC}|99213", f"ZZ00T0047|{SVC}|99213"}, got


def test_a_note_the_payer_took_back_leaves_the_other_answer_as_it_is(kind):
    """The payer reversed its own note (CO-129 on a claim status 22): the reversal takes the note back, never the answer."""
    c = kind.conn
    usual(c)
    allowed = [("CO", "45", 60), ("PR", "1", 90)]
    pcn = "ZZ00T0048C001"
    remit(c, "2026-10-01", pcn, [("99213", 150, 0, allowed, SVC)])
    notice(c, pcn, "2026-10-20", [("99213", 150, SVC)])
    back(c, pcn, "2026-10-25", "99213", 150, 0, [("CO", "129", 150)])
    notice(c, pcn, "2026-10-28", [("99213", 150, SVC)])
    assert on_list(kind) == {}


# ===================================================== 3. a takeback whose payer answered the service again (its new price)
SECOND = dict(payer="OTHERCARE PLAN", payer_id="OC001")
PAID_ON, TAKEN_ON = "2026-10-01", "2026-10-20"


def second(c, pcn: str, paid_on: str, paid: float, adj: list, *, charge: float = 150, status: str = "2") -> None:
    """The second payer's answer (claim status 2: processed as secondary) to the service."""
    remit(c, paid_on, pcn, [("99213", charge, paid, adj, SVC)], status=status, **SECOND)


def takebacks(kind) -> dict[str, int]:
    return {k: cents for k, (cat, cents) in on_list(kind).items() if cat == "taken_back_in_window"}


def apart(kind) -> dict[str, int]:
    """What the takeback rule counted apart from its lines, by the page's own row."""
    r = audit(kind.conn)["rows"]["takebacks"]
    return {k: v for k, v in r.items() if k.startswith(("to_patient", "repriced")) and v}


def test_a_second_payer_that_answered_again_onto_the_patient_leaves_no_takeback(kind):
    """The first payer paid on paper (no 835 on file); the second payer paid its share, took it back and answered the
    claim again in the same remittance: not covered by the patient's plan (PR-204). Its new answer is its answer: the share
    is the patient's, as a first payer's such answer is read (TB10), never money taken back that no item works."""
    c = kind.conn
    pcn = "ZZ00T0051C001"
    second(c, pcn, PAID_ON, 40, [("OA", "23", 70), ("CO", "45", 40)])
    second(c, pcn, TAKEN_ON, 0, [("PR", "204", 150)])
    back(c, pcn, TAKEN_ON, "99213", 150, 40, [("OA", "23", 70), ("CO", "45", 40)], **SECOND)
    assert takebacks(kind) == {}
    assert apart(kind) == {"to_patient_n": 1, "to_patient_cents": 4000}


def test_a_second_payers_new_answer_after_the_first_payers_is_its_share(kind):
    """The second payer paid $60, took it back and answered again: $20 beside the first payer's payment (OA-23), or $0 with
    the first payer's payment covering all of it. What it pays now is its share: nothing was taken that it did not
    answer again."""
    c = kind.conn
    for n, paid in ((52, 20), (53, 0)):
        pcn = f"ZZ00T{n:04d}C001"
        second(c, pcn, PAID_ON, 60, [("CO", "45", 90)])
        second(c, pcn, TAKEN_ON, paid, [("OA", "23", 70), ("CO", "45", 80 - paid)])
        back(c, pcn, TAKEN_ON, "99213", 150, 60, [("CO", "45", 90)], **SECOND)
    assert takebacks(kind) == {}
    assert apart(kind) == {"repriced_n": 2, "repriced_cents": 10000}         # $40 of the $60, and all of it: counted, never dropped


def test_a_second_payers_takeback_it_never_answered_again_stays(kind):
    """No new answer; a $0 answer that names neither the first payer's payment nor anybody's share; an answer it gave
    before the takeback; and a new answer it took back too: the share is still out."""
    c = kind.conn
    share = [("OA", "23", 90), ("CO", "45", 40)]
    for n in (54, 55, 56, 57):
        second(c, f"ZZ00T{n:04d}C001", PAID_ON, 20, share)
    back(c, "ZZ00T0054C001", TAKEN_ON, "99213", 150, 20, share, **SECOND)
    second(c, "ZZ00T0055C001", TAKEN_ON, 0, [("CO", "45", 150)])
    back(c, "ZZ00T0055C001", TAKEN_ON, "99213", 150, 20, share, **SECOND)
    second(c, "ZZ00T0056C001", "2026-10-05", 0, [("PR", "204", 150)])
    back(c, "ZZ00T0056C001", TAKEN_ON, "99213", 150, 20, share, **SECOND)
    back(c, "ZZ00T0057C001", TAKEN_ON, "99213", 150, 20, share, **SECOND)
    second(c, "ZZ00T0057C001", TAKEN_ON, 0, [("PR", "204", 150)])
    back(c, "ZZ00T0057C001", "2026-10-28", "99213", 150, 0, [("PR", "204", 150)], **SECOND)
    assert takebacks(kind) == {f"ZZ00T{n:04d}|{SVC}|99213": 2000 for n in (54, 55, 56, 57)}


def test_a_second_payers_new_denial_no_rule_counts_leaves_the_takeback(kind):
    """The second payer took its share back and denied it (CO-252). With no first payer's answer on file the denial rule
    sees nothing of it, so the takeback stays the line."""
    c = kind.conn
    pcn, share = "ZZ00T0059C001", [("OA", "23", 90), ("CO", "45", 40)]
    second(c, pcn, PAID_ON, 20, share)
    second(c, pcn, TAKEN_ON, 0, [("CO", "252", 150)])
    back(c, pcn, TAKEN_ON, "99213", 150, 20, share, **SECOND)
    assert on_list(kind) == {f"ZZ00T0059|{SVC}|99213": ("taken_back_in_window", 2000)}


def test_a_first_payer_that_cut_a_later_procedure_is_not_a_takeback(kind):
    """The payer took its $90 back and answered again at $44: the multiple-procedure cut (CO-59). That answer is its price
    now, and whether the cut is right is the short payment rule's to say. The same $44 with no such reason is a repayment
    under half of what was taken, and a CO-59 answer the payer took back again is no answer."""
    c = kind.conn
    usual(c)
    paid = [("CO", "45", 60)]
    cut = [("CO", "45", 60), ("CO", "59", 46)]
    for n, reasons in ((61, cut), (62, [("CO", "45", 106)]), (63, cut)):
        pcn = f"ZZ00T{n:04d}C001"
        remit(c, PAID_ON, pcn, [("99213", 150, 90, paid, SVC)])
        remit(c, TAKEN_ON, pcn, [("99213", 150, 44, reasons, SVC)])
        back(c, pcn, TAKEN_ON, "99213", 150, 90, paid)
    back(c, "ZZ00T0063C001", "2026-10-28", "99213", 150, 44, cut)
    assert takebacks(kind) == {f"ZZ00T0062|{SVC}|99213": 4600, f"ZZ00T0063|{SVC}|99213": 9000}
    assert apart(kind) == {"repriced_n": 1, "repriced_cents": 4600}


# ====================================================================== 4. the plan the payer's own remittance names
BC = dict(payer="BLUE CROSS TEST", payer_id="BC001")            # EMA files it under Anthem / BCBS, a commercial plan
CARC = (("CO", "197", "other"),)
POSTED = "2026-05-20"


def refused(c, n: int, day: str, code: str = "99213", **kw) -> str:
    """A payer's denial of a $150 service of claim ZZ00T<n> (CO-197), for the invented patient. Returns its payment's key."""
    lk = remit(c, day, f"ZZ00T{n:04d}C001", [(code, 150, 0, [("CO", "197", 150)], "2026-04-20")], **{**BC, **kw})[0]
    c.execute("UPDATE claims SET patient_last = 'TESTPATIENT', patient_first = 'ALPHA' WHERE claim_key = (SELECT claim_key FROM lines WHERE line_key = ?)", (lk,))
    c.commit()
    return c.execute("SELECT transaction_key FROM lines WHERE line_key = ?", (lk,)).fetchone()[0]


def off(c, n: int, **kw) -> None:
    """EMA wrote claim ZZ00T<n>'s denied $150 line off on the day it posted the denial."""
    written_off(c, n, svc="2026-04-20", code="99213", charges=15000, written=15000, **{"posted": POSTED, "reasons": CARC, **kw})


def windows(kind) -> dict[str, str]:
    """The written-off lines with no item and the last day the audit gives each."""
    kind.reopen()
    audit(kind.conn)
    return {x["key"][:9]: x["deadline"] for x in gaps(kind.conn) if x["category"] == "auto_written_off_appealable"}


def test_a_written_off_line_is_dated_by_the_plan_its_remittance_names(kind):
    """EMA names the payer 'Blue Cross', a commercial plan with two years to appeal. The remittance that denied the line
    names the plan it belongs to: a Medicare Advantage plan (filing indicator 16) of the same company, with 120 days. That
    window decides, whether the check EMA posted is matched to the remittance, here under another claim id of the same patient
    (bill 71), or the denial is only on the bill's own remittance (72). A commercial remittance (73) and none at all (74)
    keep the two years; a remittance of September (75) leaves its 120 days open."""
    c = kind.conn
    usual(c, **BC)
    tk = refused(c, 171, "2026-05-10", cfi="16")
    refused(c, 72, "2026-05-10", cfi="16")
    refused(c, 73, "2026-05-10", cfi="BL")
    refused(c, 75, "2026-09-10", cfi="16")
    for n in (71, 72, 73, 74):
        off(c, n)
    off(c, 75, posted="2026-09-20")
    posted(c, 71, tk, svc="2026-04-20", code="99213", day=POSTED, payer=BC["payer"])
    got = windows(kind)
    assert sorted(got) == ["ZZ00T0073", "ZZ00T0074", "ZZ00T0075"]
    assert got["ZZ00T0073"] == got["ZZ00T0074"] == "2028-05-20" and got["ZZ00T0075"] == "2027-01-18"


def test_a_remittance_that_is_not_the_denial_never_dates_a_written_off_line(kind):
    """What else a bill's remittances hold says nothing of the plan that denied it: another company's Medicare Advantage
    plan (bill 81), the same company's plan as the second payer (82: EMA's denial is the first payer's), an answer that came
    after EMA wrote the line off (83), and one the payer took back (84: only its reversal is left to read)."""
    c = kind.conn
    usual(c, **BC)
    refused(c, 81, "2026-05-10", payer="HUMANA TEST", payer_id="HU001", cfi="16")
    refused(c, 82, "2026-05-10", cfi="16", status="2")
    refused(c, 83, "2026-07-10", cfi="16")
    back(c, "ZZ00T0084C001", "2026-05-10", "99213", 150, 0, [("CO", "197", 150)], cfi="16", svc="2026-04-20", **BC)
    for n in (81, 82, 83, 84):
        off(c, n)
    assert windows(kind) == {f"ZZ00T{n:04d}": "2028-05-20" for n in (81, 82, 83, 84)}


def test_the_newest_answer_of_the_payer_that_denied_names_the_plan(kind):
    """Two remittances of one company before EMA's posting name two of its plans. The one whose check EMA posted decides (bill
    88); with no check matched, the plan EMA names (85, 86), which keeps the longer window rather than drop the line; and
    between two plans EMA names neither of, the newer (87)."""
    c = kind.conn
    usual(c, **BC)
    refused(c, 85, "2026-05-02", cfi="16")
    refused(c, 85, "2026-05-10", cfi="BL")
    refused(c, 86, "2026-05-10", cfi="16")
    refused(c, 86, "2026-05-02", cfi="BL")
    refused(c, 87, "2026-05-02", payer="BLUE CROSS MEDICARE ADVANTAGE TEST", cfi="16")
    refused(c, 87, "2026-05-10", cfi="16")
    refused(c, 88, "2026-05-02", cfi="BL")
    tk = refused(c, 88, "2026-05-10", cfi="16")
    for n in (85, 86, 87, 88):
        off(c, n)
    posted(c, 88, tk, svc="2026-04-20", code="99213", day=POSTED, payer=BC["payer"])
    assert windows(kind) == {"ZZ00T0085": "2028-05-20", "ZZ00T0086": "2028-05-20"}


def test_a_next_payers_plan_dates_its_own_denial(kind):
    """EMA posted the second payer's denial first: the payer that denied is the next payer, whose own answers name its plan
    (claim status 2, or 4 for a whole claim denied). The same company's answer as the first payer is not that denial."""
    c = kind.conn
    usual(c, **BC)
    by_blue = (("CO", "197", "other", "Blue Cross Test", 15000, POSTED),)
    for n, status in ((91, "2"), (92, "4"), (93, "1")):
        refused(c, n, "2026-05-10", cfi="16", status=status)
        off(c, n, group="Testcare Health", kind="other", payer="TESTCARE HEALTH", secondary_payer="Blue Cross Test", reasons=by_blue)
    assert windows(kind) == {"ZZ00T0093": "2028-05-20"}


def test_one_companys_two_names_in_ema_are_one_payer(kind):
    """EMA's claim names the company's Medicare Advantage plan, and its denial is posted under the company's general name:
    one payer, never a next one. The plan's window decides by the plan's remittance (bill 94), and by EMA's own claim where
    no remittance is on file (95). A denial posted in September (96) is still inside it."""
    c = kind.conn
    usual(c, **BC)
    plan = dict(group="Anthem Medicare Advantage", kind="medicare_advantage", payer="BLUE CROSS MEDICARE ADVANTAGE TEST")
    refused(c, 94, "2026-05-10", cfi="16")
    for n, day in ((94, POSTED), (95, POSTED), (96, "2026-09-20")):
        off(c, n, posted=day, reasons=(("CO", "197", "other", "BLUE CROSS TEST", 15000, day),), **plan)
    assert windows(kind) == {"ZZ00T0096": "2027-01-18"}


# ================================================================================ 5. what the patient paid of the service
def billed(c, n: int, patient: int, *, off_cents: int = 0, **kw) -> None:
    """EMA's line of claim ZZ00T<n>: its $150 charge, the payer's $0 answer, what the patient paid (in cents), and the rest
    written off (off_cents) or open."""
    ema_line(c, n, svc=SVC, bill=f"ZZ00T{n:04d}", pat_paid_joined=patient, noncontractual=off_cents, ins_answer_rows=1,
             first_ins_posting="2026-10-02", balance=15000 - patient - off_cents, first_charge_posted=SVC, status_class="denied", **kw)


def denials(kind) -> dict[str, int]:
    return {k[:9]: cents for k, (cat, cents) in on_list(kind).items() if cat == "denial_in_window"}


def test_what_the_patient_paid_of_a_denied_service_is_money_in(kind):
    """The payer usually allows $90 for the service, the patient's part included, and denied it (CO-16). What the patient paid
    is money in, as the share a later answer moves to them is: with $30 paid, $60 is left; with $75 (80% of $90 is $72),
    or the whole charge, a payment from the payer now would go back to the patient. With nothing paid the $90 is left."""
    c = kind.conn
    usual(c)
    for n, patient in ((111, 0), (112, 3000), (113, 7500), (114, 15000)):
        denial(c, n, carc="16")
        billed(c, n, patient)
    assert denials(kind) == {"ZZ00T0111": 9000, "ZZ00T0112": 6000}


def test_a_patients_payment_that_may_be_owed_back_settles_nothing(kind):
    """What the patient paid may have to go back where the reason leaves the service on the practice (no authorization, CO-197),
    or the patient has Medicaid (payment in full: as the payer that denied, or as the second payer on file). The payer's
    money is still the practice's to recover, whatever the patient paid."""
    c = kind.conn
    usual(c)
    usual(c, payer="KENTUCKY MEDICAID", payer_id="KYMCD", start=420)
    denial(c, 115, carc="197")
    denial(c, 116, carc="16", payer="KENTUCKY MEDICAID", payer_id="KYMCD")
    denial(c, 117, carc="16")
    denial(c, 118, carc="16")
    billed(c, 115, 9000)
    billed(c, 116, 9000, payer_group="Kentucky Medicaid", payer_kind="medicaid")
    billed(c, 117, 9000, secondary_payer="KENTUCKY MEDICAID")
    billed(c, 118, 9000, secondary_payer="BLUE CROSS TEST")
    assert denials(kind) == {"ZZ00T0115": 9000, "ZZ00T0116": 9000, "ZZ00T0117": 9000}


def test_the_patients_share_of_another_unit_is_not_the_denied_ones(kind):
    """One claim bills the code twice: the payer paid one line $70 with a $20 copay and denied the other (CO-16). The $20 the
    patient paid is the first line's (bill 121); of the $50 paid on bill 122, $30 is beyond it. An earlier answer's share
    on another claim of the bill counts the same (123)."""
    c = kind.conn
    usual(c)
    one = ("99213", 150, 70, [("CO", "45", 60), ("PR", "3", 20)], SVC)
    two = ("99213", 150, 0, [("CO", "16", 150)], SVC)
    for n, patient in ((121, 2000), (122, 5000)):
        remit(c, "2026-10-01", f"ZZ00T{n:04d}C001", [one, two])
        billed(c, n, patient)
    remit(c, "2026-09-28", "ZZ00T0123C001", [("99213", 150, 10, [("CO", "45", 120), ("PR", "3", 20)], SVC)])
    remit(c, "2026-10-01", "ZZ00T0123C002", [two])
    billed(c, 123, 2000)
    assert denials(kind) == {"ZZ00T0121": 9000, "ZZ00T0122": 6000, "ZZ00T0123": 8000}


def test_the_share_a_later_answer_moved_and_the_patients_payment_of_it_are_one_money(kind):
    """The payer denied the service and later put $30 of it on the patient's deductible; the patient paid it. That is $30,
    not $60: $60 of the usual $90 is left. A patient who paid $45 paid that much."""
    c = kind.conn
    usual(c)
    for n, patient in ((124, 0), (125, 3000), (126, 4500)):
        denial(c, n, carc="16")
        remit(c, "2026-10-20", f"ZZ00T{n:04d}C001", [("99213", 150, 0, [("CO", "45", 120), ("PR", "1", 30)], SVC)])
        billed(c, n, patient)
    assert denials(kind) == {"ZZ00T0124": 6000, "ZZ00T0125": 6000, "ZZ00T0126": 4500}


def test_a_denial_with_no_usual_payment_reads_the_patients_payment_too(kind):
    """No usual amount is on file for the code. The patient paid the whole charge (131): nothing is left. They paid $40 of it
    (132): some money came, and nothing says what is left, so the line is counted apart as part paid. Nothing paid (133):
    a line with its charge."""
    c = kind.conn
    for n, patient in ((131, 15000), (132, 4000), (133, 0)):
        denial(c, n, carc="16", code="11102")
        billed(c, n, patient, cpt="11102")
    assert denials(kind) == {"ZZ00T0133": 0}
    d = audit(kind.conn)["rows"]["denials"]
    assert (d["part_paid_n"], d["part_paid_charge_cents"]) == (1, 15000)


@pytest.mark.parametrize("carc,group,reason,share", [("242", "PR", "1", 65), ("16", "PR", "1", 65), ("147", "PR", "1", 65), ("16", "PR", "3", 20)],
                         ids=["no_referral", "missing_information", "no_contract", "a_copay"])
def test_a_price_put_on_the_patient_with_no_usual_payment_is_counted_apart(kind, carc, group, reason, share):
    """No usual amount is on file for the code. The payer denied the line and put part of its $150.00 on the patient on that very
    line: its whole price on the deductible ($65.00), or a copay. Nothing on file tells the two apart, so nothing says what is
    left: the line is counted apart as part paid. Held to half of the charge, a price no payer pays, it was money missed."""
    c = kind.conn
    answer(c, 134, "2026-10-01", 0, [("CO", carc, 150 - share), (group, reason, share)], code="11102")
    billed(c, 134, 0, cpt="11102")
    assert denials(kind) == {}
    d = audit(kind.conn)["rows"]["denials"]
    assert (d["part_paid_n"], d["part_paid_charge_cents"]) == (1, 15000)


def test_a_second_payers_denial_leaves_what_the_patient_has_not_paid_of_the_share(kind):
    """The first payer paid $60 and left $30 to the patient; the second payer denied it (CO-16). The patient paid $10 of it
    (134: $20 is left), $25 (135: over 80%, settled), or nothing (136). A Medicaid second payer owes it whatever the
    patient paid (137): that money may be owed back."""
    c = kind.conn
    usual(c, payer="KENTUCKY MEDICAID", payer_id="KENTU")          # its own rate, $90: the first payer's $60 leaves it $30
    for n, patient, second_payer in ((134, 1000, "BLUE CROSS TEST"), (135, 2500, "BLUE CROSS TEST"), (136, 0, "BLUE CROSS TEST"),
                                     (137, 2500, "KENTUCKY MEDICAID")):
        pcn = f"ZZ00T{n:04d}C001"
        remit(c, "2026-10-01", pcn, [("99213", 150, 60, [("CO", "45", 60), ("PR", "2", 30)], SVC)])
        remit(c, "2026-10-10", pcn, [("99213", 150, 0, [("CO", "16", 150)], SVC)], status="2", payer=second_payer,
              payer_id=second_payer[:5])
        ema_line(c, n, svc=SVC, bill=f"ZZ00T{n:04d}", ins_paid=6000, contractual=6000, pat_paid_joined=patient,
                 balance=3000 - patient, ins_answer_rows=2, first_ins_posting="2026-10-02", first_charge_posted=SVC,
                 status_class="patient", secondary_payer=second_payer)
    assert shares(kind) == {"ZZ00T0134": 2000, "ZZ00T0136": 3000, "ZZ00T0137": 3000}


def test_a_line_ema_wrote_off_reads_the_patients_payment_too(kind):
    """EMA wrote the denied $150 off beyond what the patient paid. The usual amount is $90: with nothing paid $90 is left,
    with $30 paid $60, and with $90 paid nothing. A code with no usual amount, $90 of it paid and $60 written off (144): some
    money came, and nothing says what is left, so the line is counted apart with the $60."""
    c = kind.conn
    usual(c)
    for n, patient, code in ((141, 0, "99213"), (142, 3000, "99213"), (143, 9000, "99213"), (144, 9000, "11102")):
        written_off(c, n, code=code, svc=SVC, group="Testcare Health", payer="TESTCARE HEALTH", charges=15000,
                    written=15000 - patient, posted="2026-10-02", reasons=(("CO", "16", "other"),), pat_paid_joined=patient)
    got = {k[:9]: cents for k, (cat, cents) in on_list(kind).items() if cat == "auto_written_off_appealable"}
    assert got == {"ZZ00T0141": 9000, "ZZ00T0142": 6000}
    d = audit(kind.conn)["rows"]["denials"]
    assert (d["part_paid_n"], d["part_paid_charge_cents"]) == (1, 6000)


# ================================================================ 6. a denial read beside the payers' other answers
def answer(c, n: int, day: str, paid: float, adj: list, *, claim: str = "C001", number: str | None = None, charge: float = 150,
           code: str = "99213", mods: str | None = None, units: float = 1, svc: str = SVC, also: tuple = (), **kw) -> str:
    """One payer's answer to one line of claim ZZ00T<n><claim>, with the payer's own number for the claim (CLP07) when given, and
    to more lines of the code on it (`also`: each its money and its reasons)."""
    lk = remit(c, day, f"ZZ00T{n:04d}{claim}", [(code, charge, p, why, svc, {"mods": mods, "units": units})
                                                for p, why in ((paid, adj), *also)], **kw)[0]
    if number:
        c.execute("UPDATE claims SET payer_claim_control_number = ? WHERE claim_key = (SELECT claim_key FROM lines WHERE line_key = ?)",
                  (number, lk))
        c.commit()
    return lk


def denied(c, n: int, day: str, carc: str = "16", group: str = "CO", charge: float = 150, **kw) -> str:
    return answer(c, n, day, 0, [(group, carc, charge)], charge=charge, **kw)


def row(kind) -> dict:
    return audit(kind.conn)["rows"]["denials"]


def words(kind) -> str:
    """What the denials row says it counted apart (the page's own words)."""
    return " ".join(next(r for r in sc.money_table(kind.conn, TODAY)["latest"]["rows"] if r["key"] == "denials")["notes"])


def test_a_denial_the_payer_took_back_is_no_denial_where_another_answer_of_it_stands(kind):
    """The payer denied the visit (CO-16) and reversed that answer. What its answer that stands says is the payer's word now: it
    paid $40 (151), put $20 on the deductible (152), or denied it for another reason (155: that denial is the line). With
    nothing of the payer's in its place (153), only another payer's $0 answer (154), or a $0 answer of its own that cut the
    whole charge as over its fee and says no more (156), the service is still unpaid."""
    c = kind.conn
    usual(c)
    for n in (151, 152, 153, 154, 155, 156):
        denied(c, n, "2026-10-01")
        answer(c, n, "2026-10-10", 0, [("CO", "16", -150)], charge=-150, status="22")
    answer(c, 151, "2026-10-10", 40, [("CO", "45", 110)])
    answer(c, 152, "2026-10-10", 0, [("CO", "45", 130), ("PR", "1", 20)])
    answer(c, 154, "2026-10-15", 0, [("OA", "23", 150)], status="2", payer="BLUE CROSS TEST", payer_id="BCBST")
    denied(c, 155, "2026-10-10", "197")
    answer(c, 156, "2026-10-10", 0, [("CO", "45", 150)])
    kind.reopen()
    d = row(kind)
    got = {g["key"][:9]: (g["reason"], g["cents"]) for g in gaps(kind.conn, "denials")}
    assert got == {"ZZ00T0153": ("16", 9000), "ZZ00T0154": ("16", 9000), "ZZ00T0155": ("197", 9000), "ZZ00T0156": ("16", 9000)}
    assert (d["gap_n"], d.get("answered_n", 0)) == (4, 0)


def test_a_service_the_payer_put_on_the_patient_then_took_every_answer_back_is_the_patients(kind):
    """The payer first allowed $90 and put it all on the patient's deductible; it reversed that answer, denied the claim (CO-129)
    and reversed the denial too. Nothing of its stands: its own money for the service was $0, so the $90 is the patient's
    (161), counted apart. Where the payer had paid part of it, what it took back is the line (162: $10). Not for a Medicaid
    patient (163: never billed), nor while a denial of it stands (164) or a $0 answer that says no more (165)."""
    c = kind.conn
    usual(c)
    usual(c, payer="KENTUCKY MEDICAID", payer_id="KYMCD", start=420)
    mcd = {"payer": "KENTUCKY MEDICAID", "payer_id": "KYMCD"}
    for n, paid, kw, last in ((161, 0, {}, True), (162, 10, {}, True), (163, 0, mcd, True), (164, 0, {}, False), (165, 0, {}, True)):
        first = [("CO", "45", 60), ("PR", "1", 90 - paid)]
        answer(c, n, "2026-09-25", paid, first, **kw)
        answer(c, n, "2026-10-10", -paid, [(g, r, -a) for g, r, a in first], charge=-150, status="22", **kw)
        denied(c, n, "2026-10-10", "129", status="4", **kw)
        if last:
            answer(c, n, "2026-10-20", 0, [("CO", "129", -150)], charge=-150, status="22", **kw)
    answer(c, 165, "2026-10-20", 0, [("CO", "45", 150)])
    kind.reopen()
    d = row(kind)
    assert {g["key"][:9]: g["cents"] for g in gaps(kind.conn, "denials")} == {f"ZZ00T0{n}": 9000 for n in (163, 164, 165)}
    assert {k[:9]: v for k, v in on_list(kind).items() if v[0] == "taken_back_in_window"} == {"ZZ00T0162": ("taken_back_in_window", 1000)}
    assert (d["to_patient_n"], d["to_patient_cents"]) == (1, 9000)
    assert "the patient's to pay" in words(kind)


def test_a_denial_of_another_claim_beside_an_answer_that_allowed_the_service_is_counted_apart(kind):
    """The payer allowed the visit on one claim (its number A: $60, on the deductible) and denied it on another (its number B),
    later (171) or the same day (172). Its first answer stands and says what the service is worth: nothing is owed on the
    denial, so it is counted apart. The same claim number denied since is the claim processed again: that denial is the
    payer's word (173). So is one with no number to tell the claims apart (174), one after the allowed answer was reversed
    (175), and one beside a $0 answer that allowed nothing (176). An answer given after the denial is read as a later answer:
    what its $60 leaves of the usual $90 stays (179)."""
    c = kind.conn
    usual(c)
    denied(c, 179, "2026-09-25", "97", number="A")
    answer(c, 179, "2026-10-01", 0, [("CO", "45", 90), ("PR", "1", 60)], claim="C002", number="B")
    for n in range(171, 177):
        first = [("CO", "45", 90), ("PR", "1", 60)] if n != 176 else [("CO", "45", 150)]
        answer(c, n, "2026-09-25", 0, first, number=None if n == 174 else "A")
        if n == 175:
            answer(c, n, "2026-09-28", 0, [(g, r, -a) for g, r, a in first], charge=-150, status="22", number="A")
        denied(c, n, "2026-09-25" if n == 172 else "2026-10-01", "133" if n == 172 else "97", claim="C002",
               number={173: "A", 174: None}.get(n, "B"), status="4" if n == 172 else "1")
    kind.reopen()
    d = row(kind)
    assert {g["key"][:9]: g["cents"] for g in gaps(kind.conn, "denials")} == {
        **{f"ZZ00T0{n}": 9000 for n in (173, 174, 175, 176)}, "ZZ00T0179": 3000}
    assert (d["answered_n"], d["answered_cents"], d["answered_charge_cents"]) == (2, 18000, 0)
    assert "Answered on another claim: not counted" in words(kind)


def test_an_answer_speaks_only_for_its_own_payer(kind):
    """An answer that put the visit on the deductible says nothing of another payer's denial: two carriers filed under one
    payer group are two payers (177), and a remittance that names no payer is nobody's word (178)."""
    c = kind.conn
    one, other = dict(payer="MUTUAL OF OMAHA", payer_id="MO001"), dict(payer="CONTINENTAL LIFE INSURANCE", payer_id="CL001")
    usual(c)
    usual(c, start=410, **one)
    for n, first, second_answer in ((177, one, other), (178, {}, dict(payer="", payer_id=""))):
        answer(c, n, "2026-09-25", 0, [("CO", "45", 60), ("PR", "1", 90)], number="A", **first)
        denied(c, n, "2026-10-01", "97", claim="C002", number="B", **second_answer)
    kind.reopen()
    assert row(kind).get("answered_n", 0) == 0


def test_a_second_lesion_the_claim_file_billed_is_counted_beside_the_first_ones_claim(kind):
    """The claim file billed two lines of the code. The payer allowed one on its claim A and denied the other on its claim B: the
    second lesion is money (181). Billed once, the denial is of the same service again (182)."""
    c = kind.conn
    usual(c)
    for n, lines in ((181, 2), (182, 1)):
        _sent_837(c, f"K{n}", f"ZZ00T{n:04d}C001", SVC, [("99213", 150)] * lines)
        answer(c, n, "2026-09-25", 0, [("CO", "45", 90), ("PR", "1", 60)], number="A")
        denied(c, n, "2026-10-01", "97", claim="C002", number="B")
    kind.reopen()
    assert row(kind)["answered_n"] == 1
    assert {g["key"][:9]: g["cents"] for g in gaps(kind.conn, "denials")} == {"ZZ00T0181": 9000}


def test_a_denial_no_usual_payment_sizes_is_counted_apart_with_its_charge(kind):
    c = kind.conn
    answer(c, 185, "2026-09-25", 0, [("CO", "45", 90), ("PR", "1", 60)], number="A", code="11102")
    denied(c, 185, "2026-10-01", "97", claim="C002", number="B", code="11102")
    kind.reopen()
    d = row(kind)
    assert (d["gap_n"], d["answered_n"], d["answered_cents"], d["answered_charge_cents"], d.get("part_paid_n", 0)) == (0, 1, 0, 15000, 0)


def test_an_item_that_lists_the_denial_still_holds_its_line(kind):
    """A denial an open item lists stays on the lists, whatever another claim says: a person is asked to look at it."""
    c = kind.conn
    usual(c)
    answer(c, 186, "2026-09-25", 0, [("CO", "45", 90), ("PR", "1", 60)], number="A")
    lk = denied(c, 186, "2026-10-01", "97", claim="C002", number="B")
    add_item(c, "f186", signal="PROCEDURE_BUNDLED", patient_control_number="ZZ00T0186C002", line_key=lk, procedure_code="99213",
             service_date=SVC, work_state="work_now")
    kind.reopen()
    d = row(kind)
    assert (d["listed_n"], d["gap_n"], d.get("answered_n", 0)) == (1, 0, 0)


def test_a_later_payment_at_half_the_price_less_the_sequestration_settles_the_denial(kind):
    """The payer paid the visit it had denied as a second procedure: half of the usual $90, less Medicare's 2% sequestration
    ($44.10 paid, CO-253 $0.90). That is half paid, the same as $45. With no sequestration on it, $44.10 is short of half: the
    denial keeps what is left."""
    c = kind.conn
    usual(c)
    for n, held in ((191, 0.90), (192, 0)):
        denied(c, n, "2026-10-01")
        answer(c, n, "2026-10-20", 44.10, [("CO", "45", 105.90 - held)] + ([("CO", "253", held)] if held else []), claim="C002")
    assert denials(kind) == {"ZZ00T0192": 4590}


def test_a_later_payment_cut_as_a_second_procedure_is_the_payers_price(kind):
    """The payer paid the denied visit at a quarter of its usual $90 as a later procedure of the day (reason 59, the
    multiple-procedure cut): its price now, counted apart with what it leaves. The same money with no such reason leaves the
    denial open for the rest."""
    c = kind.conn
    usual(c)
    for n, reason in ((195, "59"), (196, "45")):
        denied(c, n, "2026-10-01")
        answer(c, n, "2026-10-20", 22.50, [("CO", reason, 127.50)], claim="C002")
    kind.reopen()
    d = row(kind)
    assert {g["key"][:9]: g["cents"] for g in gaps(kind.conn, "denials")} == {"ZZ00T0196": 6750}
    assert (d["repriced_n"], d["repriced_cents"]) == (1, 6750)
    assert "its price now" in words(kind)


# ------------------------------------------------------------------------------------ 6b. a second payer's denial
FIRST, ON_PATIENT = [("CO", "45", 60), ("PR", "2", 18)], [("CO", "45", 60), ("PR", "1", 90)]
NEXT = dict(payer="BLUE CROSS TEST", payer_id="BC001")          # another company, asked after the first payer


def shares(kind) -> dict[str, int]:
    return {k[:9]: cents for k, (cat, cents) in on_list(kind).items() if cat == "second_payer_denied"}


def test_a_payer_asked_after_another_one_allowed_the_service_denied_the_share_it_left(kind):
    """The first payer paid $72 and left $18 to the patient; the plan asked next denied the claim, and its remittance calls the
    answer a claim denied (status 4, 201) or processed as primary (status 1, 202). What it owes is the $18, never the $90 it
    usually pays the visit as a first payer. A first payer that put the whole $90 on the deductible leaves all of it (203). A
    denial from before the first payer's answer was asked for no share: it is a denial of the service, which the payment since
    settles (204) or, when it is a token, leaves open for the rest (206). So is one beside a first answer that allowed
    nothing (205), or beside an answer that says itself another payer's came before it (217: claim status 1 with OA-23, as a
    supplement sends its share): no first payer's answer is on file."""
    c = kind.conn
    usual(c)
    usual(c, start=420, **NEXT)
    for n, status in ((201, "4"), (202, "1"), (203, "4")):
        answer(c, n, "2026-09-25", 0 if n == 203 else 72, ON_PATIENT if n == 203 else FIRST)
        denied(c, n, "2026-10-10", "252", status=status, **NEXT)
    denied(c, 204, "2026-09-22", "252", status="4", **NEXT)
    answer(c, 204, "2026-10-10", 72, FIRST)
    denied(c, 205, "2026-09-25", "16")
    denied(c, 205, "2026-10-10", "252", status="4", **NEXT)
    denied(c, 206, "2026-09-22", "252", status="4", **NEXT)
    answer(c, 206, "2026-10-10", 10, [("CO", "45", 135), ("PR", "1", 5)])
    answer(c, 217, "2026-09-25", 36, [("CO", "45", 65), ("OA", "23", 40), ("PR", "2", 9)])
    denied(c, 217, "2026-10-10", "22", status="1", **NEXT)
    assert shares(kind) == {"ZZ00T0201": 1800, "ZZ00T0202": 1800, "ZZ00T0203": 9000}
    assert denials(kind) == {"ZZ00T0205": 9000, "ZZ00T0206": 7500, "ZZ00T0217": 5400}
    assert next(g["reason"] for g in gaps(kind.conn, "denials") if g["key"].startswith("ZZ00T0205")) == "252"     # the newest


def test_a_plan_of_the_same_company_is_the_first_payers_own_denial(kind):
    """The company's other plan denied the visit after its first plan's answer: one company's word on its own claim, never a
    second payer's share."""
    c = kind.conn
    usual(c, **NEXT)
    answer(c, 207, "2026-09-25", 0, ON_PATIENT, **NEXT)
    denied(c, 207, "2026-10-10", "252", status="4", payer="ANTHEM TEST MEDICARE ADVANTAGE", payer_id="BC002")
    assert (shares(kind), denials(kind)) == ({}, {"ZZ00T0207": 0})      # (no usual payment of that plan sizes it)


def test_a_patients_second_plan_of_the_same_company_denied_what_the_first_plan_left(kind):
    """The patient has two plans of one company. The first paid $72 and left $18 (208), or put the whole $90 on the deductible
    (209), and the second denied what was left; its remittance says another plan came first (claim status 2). That share is
    the second plan's to pay, whatever the first paid. With the first plan's $90 not left to the patient (210: it denied the
    visit), there is no share: the denials are the line."""
    c = kind.conn
    usual(c, **NEXT)
    for n in (208, 209, 210):
        answer(c, n, "2026-09-25", 72 if n == 208 else 0, {208: FIRST, 209: ON_PATIENT, 210: [("CO", "16", 150)]}[n], **NEXT)
        denied(c, n, "2026-10-10", "16", status="2", **NEXT)
    assert shares(kind) == {"ZZ00T0208": 1800, "ZZ00T0209": 9000}
    assert denials(kind) == {"ZZ00T0210": 9000}


def test_a_second_payer_that_answered_the_share_on_another_claim_denied_a_copy_of_it(kind):
    """The second payer denied the $18 on one claim and answered it on another: it put the share on the patient after its
    denial (211), says it owes nothing past the first payer's payment (212, OA-23), or put it on the patient before a copy came
    (213, CO-18). Its answer stands: counted apart. Its denials alone (214), its answer since taken back (215) and a denial of
    the claim it had answered under the same number (216: that claim processed again) leave the share to collect."""
    c = kind.conn
    usual(c)
    onto = [("OA", "23", 132), ("PR", "2", 18)]
    second_payer = dict(status="2", **SECOND)
    for n in range(211, 217):
        answer(c, n, "2026-09-25", 72, FIRST)
        if n in (211, 212, 214, 215):
            denied(c, n, "2026-10-05", "16", number="A", **second_payer)
        if n == 214:
            denied(c, n, "2026-10-15", "18", group="OA", claim="C002", number="B", **second_payer)
        else:
            answer(c, n, "2026-10-01" if n in (213, 216) else "2026-10-15", 0, [("OA", "23", 150)] if n == 212 else onto,
                   claim="C002", number="A" if n == 216 else "B", **second_payer)
        if n in (213, 216):
            denied(c, n, "2026-10-15", "18" if n == 213 else "16", group="OA" if n == 213 else "CO", number="A", **second_payer)
        if n == 215:
            answer(c, n, "2026-10-20", 0, [(g, r, -a) for g, r, a in onto], charge=-150, claim="C002", number="B",
                   **{**second_payer, "status": "22"})
    assert shares(kind) == {"ZZ00T0214": 1800, "ZZ00T0215": 1800, "ZZ00T0216": 1800}
    d = row(kind)
    assert (d["answered_n"], d["answered_cents"], d["answered_charge_cents"]) == (3, 5400, 0)


def test_a_second_payer_that_says_the_patient_is_not_its_member_leaves_the_share_to_the_patient(kind):
    """The second payer says the claim is not its to pay (CO-27, coverage ended: 221), and no other plan answered: no payer owes
    the $18, it is the patient's. Not where another plan of the patient's answered too (222: the share goes there), where it
    says another payer comes first (223, CO-22: it is asked again with the first payer's payment), or for Medicaid (224: its
    patients are never billed)."""
    c = kind.conn
    usual(c)
    usual(c, payer="KENTUCKY MEDICAID", payer_id="KYMCD", start=430)
    for n in range(221, 225):
        answer(c, n, "2026-09-25", 72, FIRST)
        if n == 222:
            denied(c, n, "2026-10-01", "252", status="2", **NEXT)
        who = {"payer": "KENTUCKY MEDICAID", "payer_id": "KYMCD"} if n == 224 else SECOND
        denied(c, n, "2026-10-05", "22" if n == 223 else "27", status="2", **who)
    assert shares(kind) == {"ZZ00T0222": 1800, "ZZ00T0223": 1800, "ZZ00T0224": 1800}
    d = row(kind)
    assert (d["to_patient_n"], d["to_patient_cents"]) == (1, 1800)


@pytest.mark.parametrize("first_rate,rate,by", [(90, None, SECOND["payer"]), (90, 150, SECOND["payer"]), (160, None, None)],
                         ids=["no_usual_payment", "its_usual_payment", "ema_names_no_payer"])
def test_emas_write_off_of_a_second_payers_answered_denial_is_no_money_either(kind, first_rate, rate, by):
    """EMA wrote off the share on the day the second payer's denial posted. The second payer answered the share on another
    claim: the write-off is of the same dollars, so it is no line of its own, inside the window or past it, and the share is
    counted apart once, as answered. The write-off rule would ask for the $18 (a gap beside that figure, before) where the
    second payer's usual payment is on file ($150, for a visit it pays as the first payer: $72 of it came in), and where EMA
    names no payer behind the reason and the first payer paid under its own usual $160."""
    c = kind.conn
    usual(c, paid=first_rate)
    if rate:
        usual(c, paid=rate, start=440, **SECOND)
    answer(c, 231, "2026-09-25", 72, FIRST)
    denied(c, 231, "2026-10-01", "16", number="A", status="2", **SECOND)
    answer(c, 231, "2026-10-15", 0, [("OA", "23", 132), ("PR", "2", 18)], claim="C002", number="B", status="2", **SECOND)
    written_off(c, 231, code="99213", svc=SVC, group="Testcare Health", payer="TESTCARE HEALTH", charges=15000, written=1800,
                posted="2026-10-02", reasons=(("CO", "16", "other", by, 1800, "2026-10-02"),), ins_paid=7200)
    assert {k[:9]: v for k, v in on_list(kind).items() if k.startswith("ZZ00T0231")} == {}
    d = row(kind)
    assert (d["answered_n"], d["answered_cents"]) == (1, 1800)
    audit(kind.conn, "2027-05-20")
    assert [g for lst in ("gap", "past_window") for g in gaps(kind.conn, lst=lst)
            if g["key"].startswith("ZZ00T0231") and g["category"] in CATS] == []


def test_emas_write_off_of_a_second_payers_denial_is_one_line_unless_it_answered_since(kind):
    """EMA wrote off the share, the whole deductible, on the day the second payer's denial posted. The second payer answered the
    share on another claim: the write-off is of the same dollars, so it is no line of its own (231). Where it answered it nowhere,
    the $90 is one line: the write-off, first in the audit's order (232)."""
    c = kind.conn
    usual(c)
    usual(c, start=440, **SECOND)
    for n in (231, 232):
        answer(c, n, "2026-09-25", 0, ON_PATIENT)
        denied(c, n, "2026-10-01", "16", number="A", status="2", **SECOND)
        written_off(c, n, code="99213", svc=SVC, group="Testcare Health", payer="TESTCARE HEALTH", charges=15000, written=9000,
                    posted="2026-10-02", reasons=(("CO", "16", "other", SECOND["payer"]),))
    answer(c, 231, "2026-10-15", 0, [("OA", "23", 60), ("PR", "1", 90)], claim="C002", number="B", status="2", **SECOND)
    assert {k[:9]: v for k, v in on_list(kind).items()} == {"ZZ00T0232": ("auto_written_off_appealable", 9000)}


# ------------------------------------------------------------------------ 6c. a part of a service, and the whole of it
def patient(c, *bills: int, member: str = "ZZM0000241", first: str = "ALPHA") -> None:
    """The invented patient on every answer of these bills: member id and name."""
    for n in bills:
        c.execute("UPDATE claims SET patient_id = ?, patient_last = 'TESTPERSON', patient_first = ? WHERE patient_control_number LIKE ?",
                  (member, first, f"ZZ00T{n:04d}C%"))
    c.commit()


def test_a_part_of_a_service_whose_whole_was_answered_on_another_bill_is_counted_apart(kind):
    """The pathologist's reading (88305 with modifier 26) was denied on one bill while the whole service, reading and slide, was
    paid on another bill of the same patient, code and date (241), or put on the deductible there (242): nothing more is
    owed. Not where that answer was taken back (243) or allowed nothing (244), where the other bill's answer is a reading of
    its own (245: another specimen), where it covers fewer units than were denied (246), or for another patient (247)."""
    c = kind.conn
    usual(c, code="88305")
    for n in range(241, 248):
        paid, adj = (0, [("PR", "1", 90), ("CO", "45", 60)]) if n == 242 else (0, [("CO", "45", 150)]) if n == 244 else (90, [("CO", "45", 60)])
        mods = "26" if n == 245 else None
        answer(c, n + 100, "2026-09-28", paid, adj, code="88305", mods=mods)
        if n == 243:
            answer(c, n + 100, "2026-10-05", -paid, [(g, r, -a) for g, r, a in adj], code="88305", charge=-150, status="22")
        denied(c, n, "2026-10-01", "97", code="88305", mods="26", units=2 if n == 246 else 1)
        patient(c, n, n + 100, member=f"ZZM0000{n}")
        if n == 247:
            patient(c, n + 100, member="ZZM0000999", first="GAMMA")
    kind.reopen()
    d = row(kind)
    assert {g["key"][:9]: g["cents"] for g in gaps(kind.conn, "denials")} == {
        **{f"ZZ00T0{n}": 9000 for n in (243, 244, 245, 247)}, "ZZ00T0246": 15000}         # (two units, up to the charge)
    assert (d["answered_n"], d["answered_cents"]) == (2, 18000)


def test_a_whole_service_both_of_whose_parts_were_answered_on_other_bills_is_counted_apart(kind):
    """The whole of 88305 was denied and billed again in its two parts, each on a bill of its own: the reading paid, the slide on
    the deductible (251). With one part answered (252) the other is still owed: the denial stays."""
    c = kind.conn
    usual(c, code="88305")
    for n in (251, 252):
        denied(c, n, "2026-09-28", "129", code="88305")
        answer(c, n + 100, "2026-10-20", 40, [("CO", "45", 20)], code="88305", mods="26", charge=60)
        if n == 251:
            answer(c, n + 200, "2026-10-20", 0, [("PR", "1", 50), ("CO", "45", 40)], code="88305", mods="TC", charge=90)
        patient(c, n, n + 100, n + 200, member=f"ZZM0000{n}")
    kind.reopen()
    d = row(kind)
    assert {g["key"][:9]: g["cents"] for g in gaps(kind.conn, "denials")} == {"ZZ00T0252": 9000}
    assert (d["answered_n"], d["answered_cents"]) == (1, 9000)


def test_a_medicaid_plan_asked_next_owes_no_more_than_its_own_rate(kind):
    """The first payer paid $72 and left $18; the patient's Medicaid plan denied the claim as a whole (status 4). Medicaid pays
    up to its own rate: at $80 it owes $8 of the $18 (261), at $70 nothing (262, 11102). With no Medicaid rate on file for
    the code (263, 88305) what it owes is not known: counted apart with its charge."""
    c = kind.conn
    mcd = {"payer": "KENTUCKY MEDICAID", "payer_id": "KYMCD"}
    usual(c, paid=80, start=430, **mcd)
    usual(c, code="11102", paid=70, start=440, **mcd)
    for n, code in ((261, "99213"), (262, "11102"), (263, "88305")):
        answer(c, n, "2026-09-25", 72, FIRST, code=code)
        denied(c, n, "2026-10-05", "96", code=code, status="4", **mcd)
    assert shares(kind) == {"ZZ00T0261": 800}
    d = row(kind)
    assert (d["medicaid_second_n"], d["medicaid_second_charge_cents"]) == (1, 15000)


def test_a_sister_companys_reversal_by_claim_number_never_undoes_its_own_new_denial(kind):
    """UMR paid the visit $90 (its claim number PC271); Wausau, its administrator's former name, reversed that payment by the
    number and denied the visit itself in the same remittance (CO-50). The denial stands and is the line: the payment it
    took back is no answer that stands beside it."""
    c = kind.conn
    umr, wausau = dict(payer="UMR", payer_id="39026"), dict(payer="WAUSAU BENEFITS", payer_id="39027")
    usual(c, **wausau)
    answer(c, 271, "2026-09-25", 90, [("CO", "45", 60)], number="PC271", **umr)
    answer(c, 271, "2026-10-10", -90, [("CO", "45", -60)], charge=-150, status="22", number="PC271", **wausau)
    denied(c, 271, "2026-10-10", "50", **wausau)
    assert denials(kind) == {"ZZ00T0271": 9000}


def test_emas_write_off_of_a_denial_answered_on_another_claim_is_no_money_either(kind):
    """EMA wrote the visit off on the day the payer's denial posted, and the payer's answer on another of its claims had put the
    visit on the deductible: the denial is of a copy, counted apart once, and its write-off is no line of its own."""
    c = kind.conn
    usual(c)
    answer(c, 281, "2026-09-25", 0, [("CO", "45", 90), ("PR", "1", 60)], number="A")
    denied(c, 281, "2026-10-01", "97", claim="C002", number="B")
    written_off(c, 281, code="99213", svc=SVC, group="Testcare Health", payer="TESTCARE HEALTH", charges=15000, written=15000,
                posted="2026-10-02", reasons=(("CO", "97", "other"),))
    assert {k: v for k, v in on_list(kind).items() if k.startswith("ZZ00T0281")} == {}
    assert row(kind)["answered_n"] == 1


def test_a_denied_copy_past_its_window_is_in_no_figure(kind):
    """The payer put a visit of Mar 2025 on the deductible on one claim and denied its copy on another. Nobody can ask for it any
    more, so the row's note leaves it out (the note is of money still in time), and it is no loss of the window either. The same
    denial with no other answer is one (283)."""
    c = kind.conn
    usual(c)
    answer(c, 282, "2025-04-01", 0, [("CO", "45", 90), ("PR", "1", 60)], number="A", svc="2025-03-20")
    denied(c, 282, "2025-04-10", "97", claim="C002", number="B", svc="2025-03-20")
    denied(c, 283, "2025-04-10", "97", svc="2025-03-20")
    assert on_list(kind) == {} and row(kind).get("answered_n", 0) == 0
    past = audit(kind.conn)["past_window"]["denials"]
    assert (past["n"], past["cents"]) == (1, 9000)


# ================================================================ 7. whose answer speaks for whom (the reviews of 21 Dec)
MA, ITS_MEDICAID = dict(payer="HUMANA TEST", payer_id="61101", cfi="16"), dict(payer="HUMANA TEST", payer_id="61101", cfi="MC")
MEDICAID, MEDICARE = dict(payer="KENTUCKY MEDICAID", payer_id="KYMCD"), dict(payer="MEDICARE KY", payer_id="15102", cfi="MB")
REFUSED = [("CO", "16", 150)]
ONTO = [("CO", "45", 90), ("PR", "1", 60)]                  # $60 of the usual $90 put on the patient, nothing paid
SHARE = [("OA", "23", 132), ("PR", "2", 18)]                # a next payer that puts the $18 left to it on the patient


def undo(c, n: int, day: str, paid: float, adj: list, charge: float = 150, **kw) -> str:
    """The payer's reversal of an answer on bill n (claim status 22): its amounts negated."""
    return answer(c, n, day, -paid, [(g, r, -a) for g, r, a in adj], charge=-charge, **{**kw, "status": "22"})


def usual_of(c, start: int, paid: float, code: str = "99213", n: int = 4, **payer) -> None:
    """A payer's usual payment for a code, with its filing indicator (usual() names none)."""
    for i in range(n):
        remit(c, "2026-02-05", f"ZZ00T{start + i:04d}C001", [(code, 150, paid, [("CO", "45", 150 - paid)], "2026-02-01")], **payer)


def test_two_plans_of_one_company_each_answer_for_themselves(kind):
    """A patient has two plans of one company: one name, one payer id, each claim with a number of its own. The second plan
    denied the $18 the first left (301), or the $90 it put on the deductible (302): the first plan's own answer is no answer of
    the second's, so the share is to collect. The first plan took its $72 back and denied the visit after the second had put
    the $18 on the patient (303), or took its denial back and said nothing more, the second's "nothing past the first payer"
    (OA-23) being all that stands (304): the visit is unpaid, all $90 of it."""
    c = kind.conn
    usual(c, **NEXT)
    second_plan = dict(status="2", number="B", **NEXT)
    answer(c, 301, "2026-09-25", 72, FIRST, number="A", **NEXT)
    denied(c, 301, "2026-10-05", **second_plan)
    answer(c, 302, "2026-09-25", 0, ON_PATIENT, number="A", **NEXT)
    denied(c, 302, "2026-10-05", **second_plan)
    answer(c, 303, "2026-09-22", 72, FIRST, number="A", **NEXT)
    answer(c, 303, "2026-09-28", 0, SHARE, **second_plan)
    undo(c, 303, "2026-10-05", 72, FIRST, number="A", **NEXT)
    denied(c, 303, "2026-10-05", number="A2", **NEXT)
    denied(c, 304, "2026-09-25", number="A", **NEXT)
    answer(c, 304, "2026-09-28", 0, [("OA", "23", 150)], **second_plan)
    undo(c, 304, "2026-10-05", 0, REFUSED, number="A", **NEXT)
    assert shares(kind) == {"ZZ00T0301": 1800, "ZZ00T0302": 9000}
    assert denials(kind) == {"ZZ00T0303": 9000, "ZZ00T0304": 9000}


def test_a_payer_asked_again_after_another_one_speaks_for_the_denial_it_took_back(kind):
    """A supplement was sent the claim first and denied it; the first payer paid $72 and left $18; the supplement then took its
    denial back and put the $18 on the patient, as the next payer (305). That is its answer now: nothing is owed. Asked second,
    it denied the share, took that back, and paid the visit as the first payer (306): nothing either."""
    c = kind.conn
    usual(c)
    usual(c, start=420, **NEXT)
    denied(c, 305, "2026-09-22", number="B1", **NEXT)
    answer(c, 305, "2026-09-25", 72, FIRST)
    answer(c, 305, "2026-10-05", 0, SHARE, status="2", number="B2", **NEXT)
    undo(c, 305, "2026-10-05", 0, REFUSED, number="B1", **NEXT)
    answer(c, 306, "2026-09-22", 10, [("CO", "45", 60), ("PR", "1", 80)])
    denied(c, 306, "2026-09-25", status="2", number="B1", **NEXT)
    undo(c, 306, "2026-10-05", 0, REFUSED, number="B1", **NEXT)
    answer(c, 306, "2026-10-05", 90, [("CO", "45", 60)], number="B2", **NEXT)
    assert (shares(kind), denials(kind)) == ({}, {})


def test_a_companys_medicare_advantage_and_medicaid_plans_are_two_payers(kind):
    """A patient has a company's Medicare Advantage plan (filing indicator 16) and its Medicaid plan (MC), under one name and one
    payer id. The first paid $72 and left $18; the Medicaid plan denied it, whatever claim status its remittance gives (311: 2,
    312: 4): it pays up to its own $85, so $13. Where the first put the $90 on the deductible, it owes the $85 (313: status 2,
    314: 4, 315: 1). A denial it took back with nothing in its place leaves the share unanswered (316)."""
    c = kind.conn
    usual_of(c, 450, 90, **MA)
    usual_of(c, 460, 85, **ITS_MEDICAID)
    for n, status in ((311, "2"), (312, "4"), (313, "2"), (314, "4"), (315, "1"), (316, "2")):
        whole = n in (313, 314, 315)
        answer(c, n, "2026-09-25", 0 if whole else 72, ON_PATIENT if whole else FIRST, number="A", **MA)
        denied(c, n, "2026-10-05", number="B", status=status, **ITS_MEDICAID)
    undo(c, 316, "2026-10-12", 0, REFUSED, number="B", **ITS_MEDICAID)
    assert shares(kind) == {"ZZ00T0311": 1300, "ZZ00T0312": 1300, "ZZ00T0313": 8500, "ZZ00T0314": 8500, "ZZ00T0315": 8500,
                            "ZZ00T0316": 1300}
    assert denials(kind) == {}


def test_one_claim_answered_under_two_filing_indicators_is_one_payers(kind):
    """The company's remittances call one claim Medicare Advantage and then Medicaid (one claim number): one plan's two answers,
    never two payers."""
    c = kind.conn
    usual_of(c, 450, 90, **MA)
    usual_of(c, 460, 85, **ITS_MEDICAID)
    answer(c, 317, "2026-09-25", 0, ON_PATIENT, number="A", **MA)
    denied(c, 317, "2026-10-05", number="A", **ITS_MEDICAID)
    assert (shares(kind), denials(kind)) == ({}, {"ZZ00T0317": 8500})


def test_only_a_line_of_the_same_service_is_a_copy_of_what_the_payer_allowed(kind):
    """The payer put a service on the deductible on its claim A and denied a line of the same code on its claim B. The same line
    again is a copy, counted apart (321). No copy, so money still owed: the reading of a slide it allowed (322: 26 beside TC),
    a second lesion by its modifier (323: 59) or the other side (324: RT beside LT), and three units where it allowed one
    (325). Of two lines denied, the one it allowed takes one: the other is owed (326)."""
    c = kind.conn
    usual(c, code="11102")
    usual(c, code="88305", start=410)
    for n, on_a, on_b in ((321, None, None), (323, None, '["59"]'), (324, '["LT"]', '["RT"]'), (325, None, None), (326, None, None)):
        answer(c, n, "2026-09-25", 0, ONTO, number="A", code="11102", mods=on_a)
        denied(c, n, "2026-10-01", claim="C002", number="B", code="11102", mods=on_b, units=3 if n == 325 else 1,
               charge=450 if n == 325 else 150, also=((0, REFUSED),) if n == 326 else ())
    answer(c, 322, "2026-09-25", 0, [("CO", "45", 40), ("PR", "1", 50)], number="A", code="88305", mods='["TC"]', charge=90)
    denied(c, 322, "2026-10-01", claim="C002", number="B", code="88305", mods='["26"]', charge=60)
    assert denials(kind) == {"ZZ00T0322": 6000, "ZZ00T0323": 9000, "ZZ00T0324": 9000, "ZZ00T0325": 18000, "ZZ00T0326": 9000}
    d = row(kind)
    assert (d["answered_n"], d["answered_cents"]) == (1, 9000)


def test_the_money_of_the_lesion_the_payer_paid_never_settles_the_one_it_denied(kind):
    """The claim file billed two biopsies; the payer paid one on its claim A ($72, with $18 on the patient) and denied the other
    on its claim B: the second one's $90 is owed (327). Billed once, the denied line is of the biopsy it paid (328)."""
    c = kind.conn
    usual(c, code="11102")
    for n, lines in ((327, 2), (328, 1)):
        _sent_837(c, f"K{n}", f"ZZ00T{n:04d}C001", SVC, [("11102", 150)] * lines)
        answer(c, n, "2026-09-25", 72, FIRST, number="A", code="11102")
        denied(c, n, "2026-10-01", "97", claim="C002", number="B", code="11102")
    assert denials(kind) == {"ZZ00T0327": 9000}


def test_a_visit_paid_once_a_day_has_no_second_line_to_owe(kind):
    """An office visit is paid once a day: two lines of it denied beside the one the payer allowed on another claim are copies
    of that one visit, never a second one."""
    c = kind.conn
    usual(c, n=20)
    answer(c, 329, "2026-09-25", 0, ONTO, number="A")
    denied(c, 329, "2026-10-01", claim="C002", number="B", also=((0, REFUSED),))
    assert denials(kind) == {}
    assert row(kind)["answered_n"] == 1


def test_medicaids_rate_is_paid_for_each_unit(kind):
    """Medicare paid two lesions $40 each and left $25 of each; Medicaid's usual $60 leaves $20 of each to pay, on two lines (331)
    or on one line of two units (332): $40."""
    c = kind.conn
    usual(c, code="11103", paid=60, **MEDICAID)
    half = [("CO", "45", 85), ("PR", "2", 25)]
    answer(c, 331, "2026-09-25", 40, half, code="11103", also=((40, half),), **MEDICARE)
    denied(c, 331, "2026-10-05", status="2", code="11103", also=((0, REFUSED),), **MEDICAID)
    answer(c, 332, "2026-09-25", 80, [("CO", "45", 170), ("PR", "2", 50)], code="11103", units=2, charge=300, **MEDICARE)
    denied(c, 332, "2026-10-05", status="2", code="11103", units=2, charge=300, **MEDICAID)
    assert shares(kind) == {"ZZ00T0331": 4000, "ZZ00T0332": 4000}


def test_a_second_payers_answer_covers_the_share_of_its_own_line_only(kind):
    """The first payer paid two lesions $72 each and left $18 of each. The second payer put one $18 on the patient on one claim
    and denied the other on another (333), or paid one and denied the other on one claim (334): the denied $18 is to collect.
    Both answered on one claim, a denial of both on another is of a copy: counted apart, once (335)."""
    c = kind.conn
    usual(c, code="11102")
    second_payer = dict(status="2", code="11102", **NEXT)
    for n in (333, 334, 335):
        answer(c, n, "2026-09-25", 72, FIRST, code="11102", also=((72, FIRST),))
    answer(c, 333, "2026-10-05", 0, SHARE, number="B1", **second_payer)
    denied(c, 333, "2026-10-05", claim="C002", number="B2", **second_payer)
    answer(c, 334, "2026-10-05", 18, [("OA", "23", 132)], also=((0, REFUSED),), **second_payer)
    answer(c, 335, "2026-10-05", 0, SHARE, number="B1", also=((0, SHARE),), **second_payer)
    denied(c, 335, "2026-10-12", claim="C002", number="B2", also=((0, REFUSED),), **second_payer)
    assert shares(kind) == {"ZZ00T0333": 1800, "ZZ00T0334": 1800}
    d = row(kind)
    assert (d["answered_n"], d["answered_cents"]) == (1, 3600)


def test_a_share_put_on_a_next_payer_is_no_answer_to_it(kind):
    """The second payer denied the $18, then put it on a next payer (CO-209: the patient cannot be billed for it): nobody has
    paid it and it is not the patient's, so it stays to collect."""
    c = kind.conn
    usual(c)
    answer(c, 336, "2026-09-25", 72, FIRST)
    denied(c, 336, "2026-10-05", number="B", status="2", **NEXT)
    answer(c, 336, "2026-10-15", 0, [("OA", "23", 132), ("CO", "209", 18)], claim="C002", number="C", status="2", **NEXT)
    assert shares(kind) == {"ZZ00T0336": 1800}


def test_a_share_that_is_not_its_payers_waits_for_the_other_second_payer_ema_names(kind):
    """The second payer says the patient's coverage had ended (CO-27). EMA names another second payer on the claim, never asked: the
    $18 is that payer's (337), or Medicaid's, whose member is never billed (338). EMA naming the payer that answered (339), or
    the patient (340), leaves it to the patient."""
    c = kind.conn
    usual(c)
    for n, second_in_ema in ((337, "BLUE CROSS TEST"), (338, "KENTUCKY MEDICAID"), (339, SECOND["payer"]), (340, "SELF PAY")):
        answer(c, n, "2026-09-25", 72, FIRST)
        denied(c, n, "2026-10-05", "27", status="2", **SECOND)
        ema_line(c, n, svc=SVC, bill=f"ZZ00T{n:04d}", ins_paid=7200, contractual=6000, balance=1800, ins_answer_rows=2,
                 primary_payer="TESTCARE HEALTH", first_ins_posting="2026-09-26", first_charge_posted=SVC, status_class="patient",
                 secondary_payer=second_in_ema)
    assert shares(kind) == {"ZZ00T0337": 1800, "ZZ00T0338": 1800}
    d = row(kind)
    assert (d["to_patient_n"], d["to_patient_cents"]) == (2, 3600)


def test_a_share_the_second_payer_paid_took_back_and_denied_is_to_collect_once(kind):
    """The second payer paid the $18 the first left, took it back and denied it (CO-252): $18 to collect (341). Where the first
    payer had put the whole $90 on the deductible, the $90 it took back is one line, never two (342)."""
    c = kind.conn
    usual(c)
    second_payer = dict(status="2", **SECOND)
    for n, paid, share, first in ((341, 72, 18, FIRST), (342, 0, 90, ON_PATIENT)):
        rest = [("OA", "23", 150 - share)]
        answer(c, n, "2026-09-25", paid, first)
        answer(c, n, "2026-10-05", share, rest, **second_payer)
        undo(c, n, "2026-10-20", share, rest, **second_payer)
        denied(c, n, "2026-10-20", "252", **second_payer)
    got = [(x["key"][:9], x["cents"]) for x in (on_list(kind) and gaps(kind.conn))]
    assert sorted(got) == [("ZZ00T0341", 1800), ("ZZ00T0342", 9000)]


def test_emas_write_off_closes_only_with_the_denial_of_the_payer_it_names(kind):
    """The first payer put the visit on the deductible. The second payer had put the $90 on the patient on another claim and
    denied a copy (352): EMA's write-off of that denial is the same money, counted apart once, no line. Where it was the first
    payer that denied a copy (353), EMA's write-off of the second payer's own denial is another payer's money: it stays. The
    second payer said its coverage had ended (351): the $90 is the patient's, but EMA wrote it off by itself, so nobody will
    bill it. That write-off is the line, and the one place the $90 is named."""
    c = kind.conn
    usual(c)
    usual(c, start=420, **SECOND)
    for n in (351, 352, 353):
        answer(c, n, "2026-09-25", 0, ON_PATIENT, number="A")
    denied(c, 351, "2026-10-05", "27", status="2", **SECOND)
    answer(c, 352, "2026-10-05", 0, [("OA", "23", 60), ("PR", "1", 90)], status="2", number="B1", **SECOND)
    denied(c, 352, "2026-10-12", status="2", claim="C002", number="B2", **SECOND)
    denied(c, 353, "2026-10-01", claim="C002", number="B")
    for n, carc, day in ((351, "27", "2026-10-06"), (352, "16", "2026-10-13"), (353, "16", "2026-10-20")):
        written_off(c, n, code="99213", svc=SVC, group="Testcare Health", payer="TESTCARE HEALTH", charges=15000, written=9000,
                    posted=day, reasons=(("CO", carc, "other", SECOND["payer"], 9000, day),), secondary_payer=SECOND["payer"],
                    contractual=6000, ins_answer_rows=2, first_ins_posting="2026-09-26")
    written = ("auto_written_off_appealable", 9000)
    assert {k[:9]: v for k, v in on_list(kind).items()} == {"ZZ00T0351": written, "ZZ00T0353": written}
    d = row(kind)
    assert (d["to_patient_n"], d["to_patient_cents"], d["answered_n"], d["answered_cents"]) == (0, 0, 2, 18000)


def test_the_payer_ema_names_first_denied_the_service_never_a_share(kind):
    """A supplement was billed first by mistake and paid $20; Medicare, the payer EMA names first on the claim, then denied the
    visit: it owes the visit less what came in, $70 (361). With no EMA line to say who comes first, the denial after another
    payer's payment is read as the next payer's, of the $5 left (362)."""
    c = kind.conn
    usual_of(c, 450, 90, **MEDICARE)
    usual(c, start=420, paid=20, **SECOND)
    for n in (361, 362):
        answer(c, n, "2026-09-25", 20, [("CO", "45", 125), ("PR", "2", 5)], **SECOND)
        denied(c, n, "2026-10-05", **MEDICARE)
    ema_line(c, 361, svc=SVC, bill="ZZ00T0361", payer_group="Medicare (other)", payer_kind="medicare", primary_payer="MEDICARE KY",
             ins_paid=2000, contractual=0, balance=13000, ins_answer_rows=2, first_ins_posting="2026-09-26", first_charge_posted=SVC,
             status_class="denied")
    assert (shares(kind), denials(kind)) == ({"ZZ00T0362": 500}, {"ZZ00T0361": 7000})


# ================================================================ 8. answers read line by line, in their place and time
L = "11102"                 # a biopsy: two lesions, two lines
UMBRELLA = [("OA", "23", 150)]                              # nothing owed past the first payer's payment


def test_a_claim_processed_again_under_a_version_of_its_number_is_the_payers_word(kind):
    """The payer put the visit on the deductible, then processed the same claim again (the practice's claim id is the same) and
    denied it, under its number with a new version: A100 to A101 (501), or A1 added (502). That denial is its word, as one
    under the very same number is. A claim the practice sent apart (another claim id) with a number close to it (503), or the
    claim sent again and given a number of its own (504), is a copy."""
    c = kind.conn
    usual(c)
    for n, first, again, claim in ((501, "E12345678A100", "E12345678A101", "C001"), (502, "240000001", "240000001A1", "C001"),
                                   (503, "E12345678A100", "E12345678A101", "C002"), (504, "E12345678A100", "E99995678A100", "C001")):
        answer(c, n, "2026-09-25", 0, ON_PATIENT, number=first)
        denied(c, n, "2026-10-05", number=again, claim=claim)
    assert denials(kind) == {"ZZ00T0501": 9000, "ZZ00T0502": 9000}
    assert row(kind)["answered_n"] == 2


def test_a_denial_taken_back_is_answered_line_by_line(kind):
    """Two biopsies. The payer allowed one on its claim A and denied the other on its claim B, then took that denial back and said
    nothing more: the second biopsy is unpaid (511). It denied both, took both denials back and answered one again (512): the
    other is unpaid. With only the note that it processed the request on claim B (513), the same. Where the claim billed one
    biopsy (514), the denial taken back was of a copy; and an answer of two units answers both lines (515)."""
    c = kind.conn
    usual(c, code=L)
    for n in (511, 512, 513, 515):
        _sent_837(c, f"K{n}", f"ZZ00T{n:04d}C001", SVC, [(L, 150)] * 2)
    b = dict(claim="C002", number="B", code=L)
    for n in (511, 513, 514):
        answer(c, n, "2026-09-25", 0, ON_PATIENT, number="A", code=L)
        denied(c, n, "2026-10-01", **b)
        undo(c, n, "2026-10-10", 0, REFUSED, **b)
    notice(c, "ZZ00T0513C002", "2026-10-10", [(L, 150, SVC)], number="B")
    for n, units in ((512, 1), (515, 2)):
        denied(c, n, "2026-10-01", number="A", code=L, also=((0, REFUSED),))
        undo(c, n, "2026-10-10", 0, REFUSED, number="A", code=L)
        undo(c, n, "2026-10-10", 0, REFUSED, number="A", code=L)
        answer(c, n, "2026-10-10", 0, [(g, r, a * units) for g, r, a in ON_PATIENT], number="A", code=L, units=units, charge=150 * units)
    assert denials(kind) == {"ZZ00T0511": 9000, "ZZ00T0512": 9000, "ZZ00T0513": 9000}
    assert row(kind)["answered_n"] == 1


def test_the_payers_note_beside_an_answer_that_says_nothing_or_another_plans_stays(kind):
    """The payer's note (CO-129 with N770) sends the reader to another answer of its. Where that other answer is $0 with the whole
    charge as a price cut, nobody said what becomes of the service (521); where it is the company's Medicaid plan's, asked
    next (522), the first plan's own answer is missing. The service is unpaid: the note is the denial that says so."""
    c = kind.conn
    usual(c)
    usual_of(c, 450, 90, **MA)
    answer(c, 521, "2026-09-25", 0, [("CO", "45", 150)])
    notice(c, "ZZ00T0521C001", "2026-10-10", [("99213", 150, SVC)])
    denied(c, 522, "2026-09-25", number="A", **MA)
    undo(c, 522, "2026-10-10", 0, REFUSED, number="A", **MA)
    notice(c, "ZZ00T0522C001", "2026-10-10", [("99213", 150, SVC)], **MA)
    answer(c, 522, "2026-10-12", 0, UMBRELLA, status="2", number="B", **ITS_MEDICAID)
    assert denials(kind) == {"ZZ00T0521": 9000, "ZZ00T0522": 9000}


def test_the_share_to_collect_is_what_the_first_payers_answers_leave_now(kind):
    """The first payer put $90 on the deductible and the second denied it. Then the first payer paid the $90, taking its answer back
    (531) or on a second claim with no reversal (532): nothing is left. It paid $72 and left $18 (533): $18. Two biopsies, the
    second billed with modifier 59, that it answered on two claims and two days, both denied by the second payer on one (534): both
    shares. With nothing that tells them apart they are one biopsy, answered again (536): one share. A second payer that owed
    nothing past the first payer's $90, then was asked for the $18 a new answer left and denied it (535): $18."""
    c = kind.conn
    usual(c)
    usual(c, code=L, start=410)
    for n, paid, left in ((531, 90, [("CO", "45", 60)]), (532, 90, [("CO", "45", 60)]), (533, 72, FIRST)):
        answer(c, n, "2026-09-25", 0, ON_PATIENT, number="A")
        denied(c, n, "2026-10-05", status="2", **SECOND)
        if n != 532:
            undo(c, n, "2026-10-20", 0, ON_PATIENT, number="A")
        answer(c, n, "2026-10-20", paid, left, number="A" if n != 532 else "Z", claim="C001" if n != 532 else "C002")
    for n, mods in ((534, "59"), (536, None)):
        answer(c, n, "2026-09-22", 0, ON_PATIENT, number="A", code=L)
        answer(c, n, "2026-09-25", 0, ON_PATIENT, number="Z", claim="C002", code=L, mods=mods)
        denied(c, n, "2026-10-05", status="2", code=L, also=((0, REFUSED),), **SECOND)
    answer(c, 535, "2026-09-22", 90, [("CO", "45", 60)], number="A")
    answer(c, 535, "2026-09-28", 0, UMBRELLA, status="2", number="B1", **SECOND)
    undo(c, 535, "2026-10-05", 90, [("CO", "45", 60)], number="A")
    answer(c, 535, "2026-10-05", 72, FIRST, number="A")
    denied(c, 535, "2026-10-12", status="2", number="B2", **SECOND)
    assert shares(kind) == {"ZZ00T0533": 1800, "ZZ00T0534": 18000, "ZZ00T0535": 1800, "ZZ00T0536": 9000}


def test_two_plans_run_by_two_administrators_are_two_payers(kind):
    """EMA files the administrators of self-funded plans under one name. Meritain paid $72 and left $18; Auxiant, another plan's
    administrator, denied the claim as a whole (status 4): the $18 is to collect from it."""
    c = kind.conn
    meritain, auxiant = dict(payer="MERITAIN HEALTH", payer_id="MRT01"), dict(payer="AUXIANT", payer_id="AUX01")
    usual(c, **auxiant)
    answer(c, 541, "2026-09-25", 72, FIRST, **meritain)
    denied(c, 541, "2026-10-05", status="4", **auxiant)
    assert (shares(kind), denials(kind)) == ({"ZZ00T0541": 1800}, {})


def test_a_copy_the_first_payer_denied_never_hides_the_second_payers_denial(kind):
    """The first payer put $90 on the deductible and denied a copy of the claim (551), or paid $72 and denied the copy as one
    (CO-18: 552): the second payer's denial of the share is still to collect, once where the second had paid it and taken it
    back (553). The first payer denied, then paid $72 and left $18 (554): the second payer's denial of that is to collect.
    Where the first payer took every answer back, the second payer's denial is the line, never the patient's share (555)."""
    c = kind.conn
    usual(c)
    second_payer = dict(status="2", number="S", **SECOND)
    answer(c, 551, "2026-09-25", 0, ON_PATIENT, number="A")
    denied(c, 551, "2026-10-01", claim="C002", number="B")
    denied(c, 551, "2026-10-05", **second_payer)
    answer(c, 552, "2026-09-25", 72, FIRST, number="A")
    denied(c, 552, "2026-10-01", "18", claim="C002", number="B")
    denied(c, 552, "2026-10-05", **second_payer)
    answer(c, 553, "2026-09-25", 0, ON_PATIENT, number="A")
    denied(c, 553, "2026-10-01", claim="C002", number="B")
    answer(c, 553, "2026-10-05", 90, [("OA", "23", 60)], **second_payer)
    undo(c, 553, "2026-10-12", 90, [("OA", "23", 60)], **second_payer)
    denied(c, 553, "2026-10-12", **second_payer)
    denied(c, 554, "2026-09-22", number="A")
    answer(c, 554, "2026-10-01", 72, FIRST, number="A")
    denied(c, 554, "2026-10-05", **second_payer)
    answer(c, 555, "2026-09-25", 0, ON_PATIENT, number="A")
    denied(c, 555, "2026-10-01", **second_payer)
    undo(c, 555, "2026-10-05", 0, ON_PATIENT, number="A")
    denied(c, 555, "2026-10-05", number="A")
    undo(c, 555, "2026-10-15", 0, REFUSED, number="A")
    kind.reopen()
    d = row(kind)
    assert sorted((x["key"][:9], x["category"], x["cents"]) for x in gaps(kind.conn)) == [
        ("ZZ00T0551", "second_payer_denied", 9000), ("ZZ00T0552", "second_payer_denied", 1800),
        ("ZZ00T0553", "second_payer_denied", 9000), ("ZZ00T0554", "second_payer_denied", 1800),
        ("ZZ00T0555", "second_payer_denied", 9000)]
    assert (d["answered_n"], d.get("to_patient_n", 0)) == (2, 0)


def test_a_payment_of_one_line_at_the_cut_price_never_settles_the_two_denied(kind):
    """Two biopsies denied; the payer has since paid one, at $44 with the multiple-procedure cut (561), or Medicare paid one at
    $88.20 with its 2% held back (562): the other is unpaid, so what is left of both stays on the table. Two payments taken back
    and one answered again at the cut price (563): money is still out, never a new price (a takeback's line is sized at one
    payment at most, $90 less the $44)."""
    c = kind.conn
    usual(c, code=L)
    usual_of(c, 440, 90, code=L, **MEDICARE)
    cut = [("CO", "45", 60), ("CO", "59", 46)]
    denied(c, 561, "2026-09-25", code=L, also=((0, REFUSED),))
    answer(c, 561, "2026-10-10", 44, cut, code=L)
    denied(c, 562, "2026-09-25", code=L, also=((0, REFUSED),), **MEDICARE)
    answer(c, 562, "2026-10-10", 88.2, [("CO", "253", 1.8), ("CO", "45", 60)], code=L, **MEDICARE)
    paid = [("CO", "45", 60)]
    answer(c, 563, "2026-09-25", 90, paid, code=L, also=((90, paid),))
    for _ in range(2):
        undo(c, 563, "2026-10-10", 90, paid, code=L)
    answer(c, 563, "2026-10-10", 44, cut, code=L)
    assert denials(kind) == {"ZZ00T0561": 13600, "ZZ00T0562": 9180}
    assert takebacks(kind) == {f"ZZ00T0563|{SVC}|{L}": 4600}


def test_a_whole_service_paid_answers_each_bill_that_repeats_a_part_of_it(kind):
    """The whole of a slide (88305, reading and slide) was paid on one bill, and two bills repeat its reading (88305-26), with no mark
    of another specimen: both are repeats, whatever reason the payer gave (571, 572). Paid for two units, then taken back and
    paid again for one, it answers one: a denial of two readings stays (574)."""
    c = kind.conn
    usual(c, code="88305")
    whole = [("CO", "45", 60)]
    for n in (571, 572):
        denied(c, n, "2026-10-01", code="88305", mods="26", charge=60)
    answer(c, 573, "2026-10-05", 90, whole, code="88305")
    denied(c, 574, "2026-10-01", code="88305", mods="26", charge=60, also=((0, [("CO", "16", 60)]),))
    two = [("CO", "45", 120)]
    answer(c, 575, "2026-10-05", 180, two, code="88305", units=2, charge=300, number="W")
    undo(c, 575, "2026-10-10", 180, two, code="88305", units=2, charge=300, number="W")
    answer(c, 575, "2026-10-10", 90, whole, code="88305", number="W")
    patient(c, 571, 572, 573, member="ZZM0000571")
    patient(c, 574, 575, member="ZZM0000574", first="GAMMA")
    kind.reopen()
    assert set(denials(kind)) == {"ZZ00T0574"}
    assert row(kind)["answered_n"] == 2


def test_a_written_off_line_is_dated_by_the_remittance_of_that_very_denial(kind):
    """EMA posts a check a day before the remittance's own date (its bank day): the check it matched names the plan, Medicare
    Advantage with 120 days (581). An older remittance of the company's Medicare Advantage plan, billed by mistake, denied the line
    for another reason (CO-27: no coverage): it says nothing of the denial EMA posted from paper, whose two years stand (582)."""
    c = kind.conn
    usual(c, **BC)
    tk = refused(c, 581, "2026-05-21", cfi="16")
    off(c, 581)
    posted(c, 581, tk, svc="2026-04-20", code="99213", day=POSTED, payer=BC["payer"])
    lk = refused(c, 582, "2026-04-25", cfi="16")
    c.execute("UPDATE adjustments SET reason_code = '27' WHERE transaction_key = ?", (lk,))
    c.commit()
    off(c, 582)
    assert windows(kind) == {"ZZ00T0582": "2028-05-20"}


def test_a_penny_written_off_with_no_charge_on_file_is_a_token_too(kind):
    """EMA wrote a line of a penny off, and its charge was posted before the reports on file begin: a token all the same. A line
    written off at $60 is not."""
    c = kind.conn
    for link, cents in ((591, 1), (592, 6000)):
        written_off(c, link, code="J3590", charges=0, written=cents, svc=SVC, posted="2026-10-02", reasons=(("CO", "197", "other"),))
    c.execute("UPDATE ema_lines SET first_charge_posted = NULL")
    c.commit()
    assert {k[:9] for k in on_list(kind)} == {"ZZ00T0592"}


def test_a_medicaid_members_share_is_never_put_on_the_patient(kind):
    """Medicaid, the second payer, paid the $18 the first left (its answer came on paper), took it back and said its plan does not
    cover it (PR-204). A Medicaid member is never billed: the $18 stays money taken back (595). A first payer that put the visit
    on the patient and took every answer back leaves it to the patient only where EMA names no second payer to ask (596: it
    names Medicaid)."""
    c = kind.conn
    usual(c)
    share = [("OA", "23", 132)]
    answer(c, 595, "2026-10-05", 18, share, status="2", **MEDICAID)
    undo(c, 595, "2026-10-20", 18, share, status="2", **MEDICAID)
    answer(c, 595, "2026-10-20", 0, [("PR", "204", 150)], status="2", **MEDICAID)
    answer(c, 596, "2026-09-25", 0, ON_PATIENT)
    undo(c, 596, "2026-10-01", 0, ON_PATIENT)
    denied(c, 596, "2026-10-01")
    undo(c, 596, "2026-10-10", 0, REFUSED)
    billed(c, 596, 0, secondary_payer="KENTUCKY MEDICAID")
    assert (takebacks(kind), denials(kind)) == ({f"ZZ00T0595|{SVC}|99213": 1800}, {"ZZ00T0596": 9000})


def test_the_share_of_another_line_of_the_claim_is_not_the_denied_ones(kind):
    """One claim: a biopsy on the deductible and a second one denied. The payer took both answers back and said nothing more (601): the
    share it had put on the patient was the first one's, so the second is the payer's $90. And a visit the payer put on the
    deductible, which the patient paid, then processed again and denied under the same number (602): the practice has its $90,
    of that very visit, never another unit's copay."""
    c = kind.conn
    usual(c)
    usual(c, code=L, start=410)
    answer(c, 601, "2026-09-25", 0, ON_PATIENT, number="A", code=L, also=((0, REFUSED),))
    undo(c, 601, "2026-10-10", 0, ON_PATIENT, number="A", code=L)
    undo(c, 601, "2026-10-10", 0, REFUSED, number="A", code=L)
    answer(c, 602, "2026-09-25", 0, ON_PATIENT, number="A")
    denied(c, 602, "2026-10-10", number="A")
    billed(c, 602, 9000)
    assert denials(kind) == {"ZZ00T0601": 9000}


def test_a_second_payer_that_names_another_plan_leaves_the_share_to_that_plan(kind):
    """Medicare, asked for the $18 the employer's plan left, says another plan covers the patient (CO-109, or CO-24: a managed care
    plan), or that it does not know the patient (CO-31: the member id on the claim is often wrong). The share is still to bill:
    money to collect, never the patient's yet. No coverage that day (CO-27) leaves it to the patient."""
    c = kind.conn
    usual(c)
    for n, carc in ((611, "109"), (612, "24"), (613, "27"), (614, "31")):
        answer(c, n, "2026-09-25", 72, FIRST)
        denied(c, n, "2026-10-05", carc, status="2", **MEDICARE)
    assert shares(kind) == {"ZZ00T0611": 1800, "ZZ00T0612": 1800, "ZZ00T0614": 1800}
    assert row(kind)["to_patient_n"] == 1


# ================================================================ 9. units, sites and marks
def test_the_line_denied_beside_an_allowed_one_and_sent_again_is_no_copy_of_it(kind):
    """The payer's own claim shows two biopsies: one on the deductible (621) or paid (622), one denied. The denied one, sent again on
    a claim of its own, was denied again: $90 is owed, with no claim file to say so. So is a visit's (623), as its first denial
    said."""
    c = kind.conn
    usual(c, code=L)
    usual(c, start=410, n=24)
    for n, code, paid, left in ((621, L, 0, ON_PATIENT), (622, L, 90, [("CO", "45", 60)]), (623, "99213", 0, ON_PATIENT)):
        answer(c, n, "2026-09-25", paid, left, number="A", code=code, also=((0, REFUSED),))
        denied(c, n, "2026-10-05", claim="C002", number="B", code=code)
    assert denials(kind) == {"ZZ00T0621": 9000, "ZZ00T0622": 9000, "ZZ00T0623": 9000}


def test_a_denied_line_of_several_units_is_worth_each_of_them(kind):
    """Three more biopsies billed on one line (11103, 3 units): the usual $90 is one unit's, so the denial leaves $270 (631), or $180
    where another claim's answer allowed one of them (632). Three lines of one unit beside one line that allowed all three are
    copies (633)."""
    c = kind.conn
    usual(c, code="11103")
    three = dict(code="11103", units=3, charge=450)
    denied(c, 631, "2026-10-01", **three)
    answer(c, 632, "2026-09-25", 0, ON_PATIENT, number="A", code="11103")
    denied(c, 632, "2026-10-01", claim="C002", number="B", **three)
    answer(c, 633, "2026-09-25", 0, [("CO", "45", 180), ("PR", "1", 270)], number="A", **three)
    denied(c, 633, "2026-10-01", claim="C002", number="B", code="11103", also=((0, REFUSED), (0, REFUSED)))
    assert denials(kind) == {"ZZ00T0631": 27000, "ZZ00T0632": 18000}


def test_a_surgery_centers_bill_is_the_technical_part_of_a_service(kind):
    """The doctors' reading of a slide (88305-26) was denied. The surgery center's own claim (F before its number) for the same slide
    was paid, with no modifier: it is the technical part, so the reading is still owed (641). Where the doctors billed the whole
    slide and it was denied (642), the center's payment is no payment of it either."""
    c = kind.conn
    usual(c, code="88305", n=24)
    denied(c, 641, "2026-10-01", code="88305", mods="26", charge=60)
    denied(c, 642, "2026-10-01", code="88305")
    for n, bill in ((641, "FZZ00T0643C001"), (642, "FZZ00T0644C001")):
        remit(c, "2026-10-05", bill, [("88305", 150, 60, [("CO", "45", 90)], SVC)])
        patient(c, n, member=f"ZZM0000{n}")
        c.execute("UPDATE claims SET patient_id = ?, patient_last = 'TESTPERSON', patient_first = 'ALPHA' WHERE patient_control_number = ?",
                  (f"ZZM0000{n}", bill))
    c.commit()
    kind.reopen()
    assert denials(kind) == {"ZZ00T0641": 6000, "ZZ00T0642": 9000}


def test_a_whole_service_answers_a_reading_of_its_own_specimen_and_as_many_units(kind):
    """The whole slide paid on another bill answers the denied reading of it. A reading marked as distinct (59: another specimen,
    651) is not that one's; nor are three readings one whole (653: the denial names no units, the claim file billed three)."""
    c = kind.conn
    usual(c, code="88305")
    denied(c, 651, "2026-10-01", code="88305", mods="26,59", charge=60)
    answer(c, 652, "2026-10-05", 90, [("CO", "45", 60)], code="88305")
    _sent_837(c, "K653", "ZZ00T0653C001", SVC, [("88305", 180)])
    c.execute("UPDATE lines_837 SET units = 3, modifiers = ? WHERE claim_837_key = 'K653'", ('["26"]',))
    denied(c, 653, "2026-10-01", code="88305", mods="26", charge=180, units=0)
    answer(c, 654, "2026-10-05", 90, [("CO", "45", 60)], code="88305")
    patient(c, 651, 652, member="ZZM0000651")
    patient(c, 653, 654, member="ZZM0000653", first="GAMMA")
    kind.reopen()
    assert set(denials(kind)) == {"ZZ00T0651", "ZZ00T0653"}


def test_an_answer_negated_is_taken_back_whatever_its_status(kind):
    """Some payers take an answer back by sending it again with every amount negated, under the claim status it had (1 or 2), not
    22. The $90 the payer had put on the deductible (661), or the $18 the second payer had paid (662), then denied under a new
    claim number, is unpaid: the denial is no copy."""
    c = kind.conn
    usual(c)
    answer(c, 661, "2026-09-25", 0, ON_PATIENT, number="A")
    answer(c, 661, "2026-10-05", 0, [(g, r, -a) for g, r, a in ON_PATIENT], charge=-150, number="A")
    denied(c, 661, "2026-10-05", number="B")
    share = [("OA", "23", 132)]
    answer(c, 662, "2026-09-25", 72, FIRST, number="A")
    answer(c, 662, "2026-10-01", 18, share, number="S", status="2", **SECOND)
    answer(c, 662, "2026-10-10", -18, [(g, r, -a) for g, r, a in share], charge=-150, number="S", status="2", **SECOND)
    denied(c, 662, "2026-10-10", number="T", status="2", **SECOND)
    assert (denials(kind), shares(kind)) == ({"ZZ00T0661": 9000}, {"ZZ00T0662": 1800})


def test_a_copys_denial_never_hides_the_payers_own_denial(kind):
    """The payer put the visit on the deductible, then processed that claim again and denied it (CO-50): its word, $90 owed. A copy it
    denied too (CO-97, a claim number of its own), a week later (671) or the same day, whichever file came in first (672, 673),
    does not hide it. A claim denied, then allowed when the payer processed it again, is settled, whatever a later copy says (674)."""
    c = kind.conn
    usual(c)
    for n in (671, 672, 673):
        answer(c, n, "2026-09-25", 0, ON_PATIENT, number="A")
        for step in ("copy", "own") if n == 673 else ("own", "copy"):
            if step == "own":
                denied(c, n, "2026-10-05", "50", number="A")
            else:
                denied(c, n, "2026-10-12" if n == 671 else "2026-10-05", "97", claim="C002", number="B")
    denied(c, 674, "2026-09-25", "50", number="A")
    answer(c, 674, "2026-10-01", 0, ON_PATIENT, number="A")
    denied(c, 674, "2026-10-12", "97", claim="C002", number="B")
    assert denials(kind) == {"ZZ00T0671": 9000, "ZZ00T0672": 9000, "ZZ00T0673": 9000}
    d = row(kind)
    assert (d["answered_n"], d["answered_cents"]) == (1, 9000)


def test_a_next_payers_copy_never_hides_its_own_denial_of_the_share(kind):
    """The second payer put the $18 the first left on the patient, processed that claim again and denied it (CO-16): $18 to collect. A
    copy it denied a week later (CO-97) does not hide it (675)."""
    c = kind.conn
    usual(c)
    second_payer = dict(status="2", **SECOND)
    answer(c, 675, "2026-09-25", 72, FIRST)
    answer(c, 675, "2026-10-01", 0, [("OA", "23", 132), ("PR", "2", 18)], number="S", **second_payer)
    denied(c, 675, "2026-10-08", number="S", **second_payer)
    denied(c, 675, "2026-10-15", "97", claim="C002", number="T", **second_payer)
    assert shares(kind) == {"ZZ00T0675": 1800}


def test_the_answer_again_of_a_lesion_it_had_paid_is_no_answer_to_the_one_it_denied(kind):
    """Two lesions on one claim: one paid $100, the other (59) denied. The payer took the claim back and answered it again with the
    first lesion only, at $100 (681) or $110 (682), or without the modifier told apart (683: two lines alike): the second lesion's
    $100 is still owed. Answered again with both paid (684), or denied again (685: one line, never two), it is as that answer
    says."""
    c = kind.conn
    usual(c, code="11402", paid=100)
    m59 = {"mods": '["59"]'}
    for n in range(681, 686):
        marks = {} if n == 683 else m59
        remit(c, "2026-09-25", f"ZZ00T{n:04d}C001", [("11402", 150, 100, [("CO", "45", 50)], SVC),
                                                     ("11402", 150, 0, [("CO", "16", 150)], SVC, marks)])
        remit(c, "2026-10-05", f"ZZ00T{n:04d}C001", [("11402", -150, -100, [("CO", "45", -50)], SVC),
                                                     ("11402", -150, 0, [("CO", "16", -150)], SVC, marks)], status="22")
        paid = 110 if n == 682 else 100
        lines = [("11402", 150, paid, [("CO", "45", 150 - paid)], SVC)]
        if n == 684:
            lines.append(("11402", 150, 100, [("CO", "45", 50)], SVC, marks))
        if n == 685:
            lines.append(("11402", 150, 0, [("CO", "16", 150)], SVC, marks))
        remit(c, "2026-10-05", f"ZZ00T{n:04d}C001", lines)
    assert denials(kind) == {f"ZZ00T0{n}": 10000 for n in (681, 682, 683, 685)}


def test_a_second_payers_takeback_stands_beside_a_copy_the_first_payer_denied(kind):
    """The first payer put the visit on the deductible, and denied a copy of its claim (CO-97: 691). The second payer paid the $90 and
    took it back: $90 to collect, as with no copy (692). Where the first payer processed the claim itself again and denied it
    (693), the second payer owed no share: the money is that denial's."""
    c = kind.conn
    usual(c)
    share = [("OA", "23", 60)]
    second_payer = dict(number="S", **SECOND)
    for n in (691, 692, 693):
        answer(c, n, "2026-09-25", 0, ON_PATIENT, number="A")
        if n != 692:
            denied(c, n, "2026-10-01", "97", claim="C002" if n == 691 else "C001", number="B" if n == 691 else "A")
        answer(c, n, "2026-10-05", 90, share, status="2", **second_payer)
        undo(c, n, "2026-10-15", 90, share, **second_payer)
    assert {k[:9]: v for k, v in on_list(kind).items()} == {
        "ZZ00T0691": ("taken_back_in_window", 9000), "ZZ00T0692": ("taken_back_in_window", 9000), "ZZ00T0693": ("denial_in_window", 9000)}


def test_one_denial_is_counted_apart_once(kind):
    """EMA wrote off a denial the denial rule had counted apart: Medicaid's of the share, with no Medicaid rate on file (695), and a
    copy's with no usual payment on file (696, a claim EMA never posted the $60 of). Each is counted once, in one row."""
    c = kind.conn
    usual(c)
    answer(c, 695, "2026-09-25", 72, FIRST)
    denied(c, 695, "2026-10-10", "96", status="2", payer="KENTUCKY MEDICAID", payer_id="KYMCD")
    written_off(c, 695, code="99213", svc=SVC, group="Testcare Health", payer="TESTCARE HEALTH", charges=15000, written=1800,
                posted="2026-10-11", reasons=(("CO", "96", "other", "KENTUCKY MEDICAID"),), ins_paid=7200, secondary_payer="KENTUCKY MEDICAID")
    answer(c, 696, "2026-09-25", 60, [("CO", "45", 90)], number="A", code=L)
    denied(c, 696, "2026-10-01", "97", claim="C002", number="B", code=L)
    written_off(c, 696, code=L, svc=SVC, group="Testcare Health", payer="TESTCARE HEALTH", charges=15000, written=15000,
                posted="2026-10-02", reasons=(("CO", "97", "other"),))
    assert on_list(kind) == {}
    d = row(kind)
    assert (d["medicaid_second_n"], d["answered_n"], d["part_paid_n"]) == (1, 1, 0)


# ------------------------------------------------------------------ 10. what the lists had closed, and the audit read as open
def test_a_service_paid_whole_and_billed_again_in_its_two_parts_is_paid(kind):
    """The payer paid three slides whole (88305 x 3, 703). The practice billed them again in parts, the technical part on one bill
    (701) and the reading on another (702), and the payer refused each as not paid separately (CO-234): nothing is owed. The
    other way round: the whole denied (704), the two parts first denied as bundled too (CO-97), those denials taken back and
    the parts paid (705, 706). Taking back a denial takes no payment back."""
    c = kind.conn
    usual(c, code="88305")
    for n, mods, charge in ((701, "TC", 93), (702, "26", 102)):
        denied(c, n, "2026-10-01", "234", code="88305", mods=mods, units=3, charge=charge)
    answer(c, 703, "2026-09-25", 194, [("CO", "45", 1)], code="88305", units=3, charge=195)
    patient(c, 701, 702, 703, member="ZZM0000701")
    denied(c, 704, "2026-10-01", "129", code="88305", charge=65)
    for n, mods, charge, paid in ((705, "TC", 47, 10), (706, "26", 17, 17)):
        bundled = [("CO", "97", charge)]
        answer(c, n, "2026-10-05", 0, bundled, code="88305", mods=mods, charge=charge, number="P1")
        undo(c, n, "2026-10-20", 0, bundled, code="88305", mods=mods, charge=charge, number="P1")
        answer(c, n, "2026-10-20", paid, [("CO", "45", charge - paid)] if charge > paid else [], code="88305", mods=mods, charge=charge, number="P2")
    patient(c, 704, 705, 706, member="ZZM0000704", first="GAMMA")
    assert on_list(kind) == {}
    assert row(kind)["answered_n"] == 3


def test_a_next_payers_answer_stands_when_the_first_payer_only_answers_its_claim_again(kind):
    """The first payer put $90 on the deductible, and the second said it is the patient's (PR-275). The first payer then processed its
    claim again and left $68; the second, sent it again, denied a duplicate (OA-18): the $68 is the patient's still (711). So is a
    share the second payer had paid in part, putting the rest on the patient, before it (712). Where the claim processed again
    left more than before, $90 after $18, what is beyond the $18 it answered is to collect: $72 (713). An answer to a claim the
    first payer had denied, with no share to pay, answers nothing of the $18 it leaves now (714)."""
    c = kind.conn
    usual(c)
    second = dict(status="2", **SECOND)
    deductible = lambda usd: [("CO", "45", 60), ("PR", "1", usd)]      # noqa: E731
    for n, before, now, said in ((711, (0, deductible(90)), (22, deductible(68)), (0, [("OA", "23", 60), ("PR", "275", 90)])),
                                 (712, (0, deductible(90)), (22, deductible(68)), (20, [("OA", "23", 60), ("PR", "2", 5), ("PR", "96", 65)])),
                                 (713, (72, FIRST), (0, ON_PATIENT), (0, [("OA", "23", 132), ("PR", "2", 18)])),
                                 (714, (0, REFUSED), (72, FIRST), (0, [("OA", "23", 150)]))):
        answer(c, n, "2026-09-25", *before, number="A")
        answer(c, n, "2026-10-01", *said, number="S1", **second)
        undo(c, n, "2026-10-10", *before, number="A")
        answer(c, n, "2026-10-10", *now, number="A")
        denied(c, n, "2026-10-15", "18", "OA", number="S2", **second)
    assert shares(kind) == {"ZZ00T0713": 7200, "ZZ00T0714": 1800}
    d = row(kind)
    assert (d["answered_n"], d["answered_cents"]) == (2, 6800 + 4800)


def test_original_medicare_never_owes_what_a_medicare_advantage_plan_left(kind):
    """The patient's Medicare Advantage plan paid $72 and left $18, and the claim went on to Original Medicare, which refused it: the
    plan stands in Medicare's place, so the $18 is the patient's, whatever reason Medicare gave (721 to 723). Where a commercial plan
    paid first, Medicare may owe the share: its refusal for a plan it says to bill (CO-24, 724), or for missing information
    (CO-16, 725), stays money to collect. So does it where EMA names another payer to ask after the plan (726)."""
    c = kind.conn
    usual(c)
    for n, carc in ((721, "109"), (722, "24"), (723, "16"), (724, "24"), (725, "16"), (726, "109")):
        answer(c, n, "2026-09-25", 72, FIRST, **({} if n in (724, 725) else MA))
        denied(c, n, "2026-10-01", carc, "OA" if carc == "109" else "CO", status="2", **MEDICARE)
        ema_line(c, n, svc=SVC, bill=f"ZZ00T{n:04d}", ins_paid=7200, contractual=6000, balance=1800, ins_answer_rows=2,
                 first_ins_posting="2026-09-26", secondary_payer="BLUE CROSS TEST" if n == 726 else "MEDICARE KY")
    assert shares(kind) == {"ZZ00T0724": 1800, "ZZ00T0725": 1800, "ZZ00T0726": 1800}
    d = row(kind)
    assert (d["to_patient_n"], d["to_patient_cents"]) == (3, 5400)


def test_nothing_is_to_collect_on_a_service_ema_shows_overpaid(kind):
    """The second payer denied the $18 the first payer left. Where EMA shows more money on the service than it was billed for (a
    credit, 731), nothing is left for anyone to pay: the credit is a line of its own. With a balance open, the $18 is (732)."""
    c = kind.conn
    usual(c)
    for n, balance in ((731, -7200), (732, 1800)):
        answer(c, n, "2026-09-25", 72, FIRST)
        denied(c, n, "2026-10-01", "129", status="2", **SECOND)
        ema_line(c, n, svc=SVC, bill=f"ZZ00T{n:04d}", ins_paid=7200, contractual=6000, balance=balance, ins_answer_rows=2,
                 first_ins_posting="2026-09-26", secondary_payer="OTHERCARE PLAN")
    assert shares(kind) == {"ZZ00T0732": 1800}


@pytest.mark.parametrize("sent", [None, "2026-09-28"])
def test_a_share_refused_as_filed_late_is_lost_unless_a_timely_send_is_on_file(kind, sent):
    """The second payer refused the $18 as filed late (CO-29). As for a first payer, it is money to collect only with a send to that
    payer on file inside its limit; with none it is counted apart as filed late, never a gap."""
    c = kind.conn
    usual(c)
    answer(c, 741, "2026-09-25", 72, FIRST)
    denied(c, 741, "2026-10-01", "29", status="2", **NEXT)
    _sent_837(c, "K740", "ZZ00T0740C001", "2026-09-01", [("99213", 150)])      # (the sends on file reach back to the service)
    if sent:
        _sent_837(c, "K741", "ZZ00T0741C001", sent, [("99213", 150)])
        c.execute("UPDATE claims_837 SET payer_name = ? WHERE claim_837_key = 'K741'", (NEXT["payer"],))
        c.commit()
    got = shares(kind)
    late = row(kind)["filed_late_n"], row(kind)["filed_late_cents"]
    assert (got, late) == (({"ZZ00T0741": 1800}, (0, 0)) if sent == "2026-09-28" else ({}, (1, 1800)))


def test_a_supplement_ema_spells_another_way_is_the_payer_that_answered(kind):
    """The supplement said the patient's coverage had ended (OA-27). EMA names the same company with more words (751): no other payer is
    left to ask, so the $18 is the patient's. Where EMA names another supplement (752), or another payer (753), that one was never
    asked: the $18 stays to collect."""
    c = kind.conn
    usual(c)
    for n, second in ((751, "TESTER NATIONAL INSURANCE COMPANY"), (752, "SAMPLE MUTUAL LIFE INSURANCE CO"), (753, "BLUE CROSS TEST")):
        answer(c, n, "2026-09-25", 72, FIRST, **MEDICARE)
        denied(c, n, "2026-10-01", "27", "OA", status="2", payer="TESTER NATIONAL INS CO SUPP", payer_id="TN001", cfi="15")
        ema_line(c, n, svc=SVC, bill=f"ZZ00T{n:04d}", ins_paid=7200, contractual=6000, balance=1800, ins_answer_rows=2,
                 first_ins_posting="2026-09-26", payer_group="Medicare (other)", payer_kind="medicare", primary_payer="MEDICARE KY",
                 secondary_payer=second)
    assert shares(kind) == {"ZZ00T0752": 1800, "ZZ00T0753": 1800}
    assert row(kind)["to_patient_n"] == 1


def test_a_claim_the_plan_passed_to_the_right_payer_is_worth_what_that_payer_allowed(kind):
    """The Medicare Advantage plan EMA names passed the claim to the group that pays for it (CO-B11), and that payer allowed $55: $10 paid
    and a $45 copay. Its price is the price: nothing of the plan's own usual $90 is left (761). Where nobody has answered since (762), or
    the plan refused for missing information (763), the plan's $90 stays."""
    c = kind.conn
    usual_of(c, 1761, 90, n=6, **MA)
    for n, carc in ((761, "B11"), (762, "B11"), (763, "16")):
        denied(c, n, "2026-10-01", carc, status="19", number="M", **MA)
        if n != 762:
            answer(c, n, "2026-10-01", 10, [("PR", "3", 45), ("CO", "45", 95)], number="R", payer="RIGHTPAYER GROUP", payer_id="RG001")
        ema_line(c, n, svc=SVC, bill=f"ZZ00T{n:04d}", ins_paid=1000 if n != 762 else 0, contractual=9500 if n != 762 else 0,
                 balance=4500 if n != 762 else 15000, ins_answer_rows=2, first_ins_posting="2026-10-02",
                 payer_group="Humana Medicare Advantage", payer_kind="medicare_advantage", primary_payer="HUMANA TEST")
    got = denials(kind)
    assert set(got) == {"ZZ00T0762", "ZZ00T0763"} and got["ZZ00T0762"] == 9000
    assert row(kind)["answered_n"] == 1


def test_a_price_the_payer_put_on_the_patient_on_the_denied_line_itself_is_never_the_payers_money(kind):
    """The payer priced the line without the clinician's contract (CO-147) and put its price on the patient's deductible. With the usual
    $90 on file: $61 on the patient leaves $29 (771), and $90 leaves nothing (772). With no usual payment on file nothing says what is
    left: counted apart with its charge (773), as money the patient paid is; an item that lists the line still holds it (774)."""
    c = kind.conn
    usual(c)
    priced = lambda n, share, **kw: answer(c, n, "2026-10-01", 0, [("CO", "147", 150 - share), ("PR", "1", share)], **kw)      # noqa: E731
    priced(771, 61)
    priced(772, 90)
    priced(773, 100, code="11102")
    lk = priced(774, 100, code="11102")
    add_item(c, "f774", signal="DENIED_OTHER", patient_control_number="ZZ00T0774C001", line_key=lk, procedure_code="11102",
             service_date=SVC, work_state="work_now")
    kind.reopen()
    assert denials(kind) == {"ZZ00T0771": 2900}
    d = row(kind)
    assert (d["part_paid_n"], d["part_paid_charge_cents"], d["listed_n"]) == (1, 15000, 1)
    assert "part paid, or put on the patient, with no usual payment on file" in words(kind)


# ================================================================ 10. a share all on the patient that the second payer never answered
def second_row(kind) -> tuple[dict, str]:
    """The second payer row's figures, and what it says it counted apart (the page's own words)."""
    kind.reopen()
    r = audit(kind.conn)["rows"]["second_payer"]
    return r, " ".join(next(x for x in sc.money_table(kind.conn, TODAY)["latest"]["rows"] if x["key"] == "second_payer")["notes"])


def with_second(c, n: int, second: str | None = "OTHERCARE PLAN", *, svc: str = SVC, cpt: str = "99213", **kw) -> None:
    """EMA's line of a service: its first payer posted nothing, a second payer on file, and $90 open unless told otherwise."""
    ema_line(c, n, svc=svc, cpt=cpt, bill=f"ZZ00T{n:04d}", primary_payer="TESTCARE HEALTH",
             **{"secondary_payer": second, "balance": 9000, "contractual": 6000, "status_class": "paid", **kw})


@pytest.mark.parametrize("second", ["OTHERCARE PLAN", "KENTUCKY MEDICAID"])
def test_a_share_all_on_the_patient_that_no_second_payer_answered_is_a_line_of_the_row(kind, second):
    """The first payer paid nothing: it put the whole $90 on the patient (the deductible). The second payer on file may cover it, and
    sent no answer. Since the owner's decision of 22 Dec 2026 (question 7) it is a line as a share beside a payment is, whether
    the first payer sent the claim on (782) or not (781): a gap where no item holds it. The row says how much of it is of this kind.
    Medicaid as the second payer is one since the owner's decision of 23 Dec 2026, which lists these bills too: at most Medicaid's
    own price, and the whole share where none is on file, as here."""
    c = kind.conn
    for n in (781, 782):
        answer(c, n, "2026-09-25", 0, ON_PATIENT, status="19" if n == 782 else "1")      # sent on by the first payer, or not
        with_second(c, n, second)
    kind.reopen()
    got = audit(kind.conn)["rows"]
    notes = {x["key"]: " ".join(x["notes"]) for x in sc.money_table(kind.conn, TODAY)["latest"]["rows"]}
    for row_, category, bill in (("second_payer", "secondary_not_billed", "ZZ00T0781"), ("open_balance", "open_balance_in_window", "ZZ00T0782")):
        r = got[row_]
        assert (r["on_patient_n"], r["on_patient_cents"], r["gap_n"], r["gap_cents"], r["listed_n"]) == (1, 9000, 1, 9000, 0), (row_, r)
        assert [(x["key"][:9], x["cents"]) for x in sc.audit_lists(kind.conn, "gap", limit=100) if x["category"] == category] == [(bill, 9000)]
        said = notes[row_]
        assert "$90 of this row is 1 service" in said and "whole allowed amount on the patient" in said and "\u2014" not in said, said


def test_a_row_the_rules_before_stored_still_says_they_were_counted_apart(kind):
    """An audit by version 5's rules counted these shares apart, and its row is the newest until the week's audit runs: its words
    say so, never that they are money of the row."""
    c = kind.conn
    answer(c, 781, "2026-09-25", 0, ON_PATIENT)
    with_second(c, 781)
    _r, said = second_row(kind)
    assert "of this row is" in said and "Not counted" not in said, said
    au = sc.meta_get(kind.conn, "selfcheck:audit", {})
    au["latest"]["audit_version"] = "5"
    sc.meta_set(kind.conn, "selfcheck:audit", au)
    kind.conn.commit()
    row_ = next(x for x in sc.money_table(kind.conn, TODAY)["latest"]["rows"] if x["key"] == "second_payer")
    was = " ".join(row_["notes"])
    assert "of this row is" not in was and "put wholly on the patient" in was and "Not counted" in was, was


@pytest.mark.parametrize("why", ["second_answered", "second_answered_status_1", "second_in_ema", "patient_paid",
                                 "patient_paid_all_but_a_dollar",
                                 "self_pay", "no_second", "same_company", "taken_back", "paid_since", "too_soon",
                                 "too_soon_after_a_crossover", "past_the_limit", "token"])
def test_a_share_all_on_the_patient_is_no_line_where_nothing_is_left_to_ask(kind, why):
    """Each reason that leaves nothing to ask a second payer: it answered (as second payer, with claim status 1, or in EMA alone);
    the patient paid; the patient is second, nobody is, or the first payer's own company is; the first payer took its answer
    back, or paid since; fewer than 30 days have passed, or 45 where the first payer sent the claim on; its filing limit has; $1
    is left. (Medicaid as the second payer was one of them until the owner's decision of 23 Dec 2026: the test above.)"""
    c = kind.conn
    n, day, put, svc, line, status = 783, "2026-09-25", ON_PATIENT, SVC, {}, "1"
    if why == "too_soon":
        day = "2026-10-25"
    if why == "too_soon_after_a_crossover":
        day, status = "2026-10-20", "19"
    if why == "past_the_limit":
        svc, day = "2025-01-10", "2025-01-25"
    if why == "token":
        put = [("CO", "45", 149), ("PR", "1", 1)]
        line = {"balance": 100}
    answer(c, n, day, 0, put, svc=svc, status=status)
    second = {"self_pay": "SELF PAY", "no_second": None, "same_company": "TESTCARE HEALTH"}.get(why, "OTHERCARE PLAN")
    line = {"patient_paid": {"pat_paid_joined": 9000}, "patient_paid_all_but_a_dollar": {"pat_paid_joined": 8900}}.get(why, line)
    with_second(c, n, second, svc=svc, **line)
    if why in ("second_answered", "second_answered_status_1"):
        answer(c, n, "2026-10-05", 0, [("OA", "23", 60), ("PR", "1", 90)], svc=svc,
               status="2" if why == "second_answered" else "1", **SECOND)
    elif why == "second_in_ema":
        payment(c, n, "2026-10-05", 3000, svc=svc, cpt="99213", role="secondary", payer="OTHERCARE PLAN")
    elif why == "taken_back":
        back(c, f"ZZ00T{n:04d}C001", "2026-10-05", "99213", 150, 0, put, svc=svc)
    elif why == "paid_since":
        answer(c, n, "2026-10-05", 90, [("CO", "45", 60)], svc=svc)
    r, said = second_row(kind)
    assert (r["on_patient_n"], r["on_patient_cents"], r["gap_n"], r["listed_n"], r["held_n"]) == (0, 0, 0, 0, 0), (why, r)
    assert "on the patient" not in said, said
    past = next(x for x in sc.money_table(kind.conn, TODAY)["latest"]["rows"] if x["key"] == "second_payer")["past"]
    assert (past["n"], past["cents"]) == ((1, 9000) if why == "past_the_limit" else (0, 0)), (why, past)


@pytest.mark.parametrize("decided,held", [(False, "listed"), (True, "held")])
def test_the_item_of_a_share_all_on_the_patient_holds_its_line(kind, decided, held):
    """Detection's item of the service holds the line, and so does a person's decision on it."""
    c = kind.conn
    answer(c, 783, "2026-09-25", 0, ON_PATIENT)
    with_second(c, 783)
    add_item(c, "F-783", signal="SECONDARY_NOT_BILLED", category="secondary", patient_control_number="ZZ00T0783C001", service_date=SVC,
             payment_date="2026-09-25", procedure_code="99213", **({"status": "lost", "work_state": "done"} if decided else {"work_state": "work_now"}))
    r, _said = second_row(kind)
    assert (r[held + "_n"], r[held + "_cents"], r["gap_n"], r["on_patient_n"], r["on_patient_cents"]) == (1, 9000, 0, 1, 9000), r


@pytest.mark.parametrize("cents,want", [(9000, ("2026-09-25", 9000)), (101, ("2026-09-25", 101)), (100, None), (0, None)])
def test_a_dollar_or_less_on_the_patient_is_no_share_at_all(cents, want):
    ans = [("2026-09-25", 0, "1", "TESTCARE HEALTH", "12", cents, "L1")]
    assert sc._put_on_patient(ans, *sc._group_kind("TESTCARE HEALTH", "12")) == want


def test_a_share_all_on_the_patient_is_worth_what_is_left_of_it(kind):
    """The first payer put $90 on the patient, who paid $30 of it: $60 is left (791). EMA holds $50 of it open: $50 (792). Answered
    twice, the newest answer's share counts, never both (793). G2211 is the owner's question, on no list: no line (794). EMA wrote
    the $90 off (its balance is $0, with nothing from the patient or a second payer): still that payer's to answer (795)."""
    c = kind.conn
    for n, line in ((791, {"pat_paid_joined": 3000}), (792, {"balance": 5000}), (793, {}), (795, {"balance": 0, "noncontractual": 9000})):
        answer(c, n, "2026-09-25", 0, ON_PATIENT)
        with_second(c, n, **line)
    answer(c, 793, "2026-10-01", 0, [("CO", "45", 80), ("PR", "1", 70)])
    answer(c, 794, "2026-09-25", 0, [("CO", "45", 134), ("PR", "1", 16)], code="G2211")
    with_second(c, 794, cpt="G2211", balance=1600)
    r, _said = second_row(kind)
    assert (r["on_patient_n"], r["on_patient_cents"], r["gap_n"], r["gap_cents"]) == (4, 6000 + 5000 + 7000 + 9000, 4, 27000)


def test_what_the_second_payer_said_decides_whether_its_denied_share_is_a_line(kind):
    """The first payer paid $72 and left $18; the second payer denied it. That the patient was not covered that day (CO-27) puts
    the share on the patient (801); the same with CO-22 beside it asks for the plan that comes first, so it stays a line (802).
    The share it answered on another claim is counted apart (803), but a denial an item works keeps its line (804). Past that
    payer's window, a share it answered is neither counted apart nor lost to a deadline (805)."""
    c = kind.conn
    usual(c)
    second_payer = dict(status="2", **SECOND)
    onto = [("OA", "23", 132), ("PR", "2", 18)]
    for n in range(801, 806):
        svc, paid, said, again = (("2025-01-10", "2025-01-25", "2025-02-01", "2025-02-10") if n == 805 else
                                  (SVC, "2026-09-25", "2026-10-05", "2026-10-12"))
        answer(c, n, paid, 72, FIRST, svc=svc)
        why = [("CO", "27", 100), ("CO", "22", 50)] if n == 802 else [("CO", "27" if n == 801 else "16", 150)]
        answer(c, n, said, 0, why, svc=svc, number="A", **second_payer)
        if n >= 803:
            answer(c, n, again, 0, onto, svc=svc, number="B", claim="C002", **second_payer)
    add_item(c, "F-804", signal="DENIED_MISSING_INFO", category="denial", work_state="work_now", patient_control_number="ZZ00T0804C001",
             service_date=SVC, payment_date="2026-10-05", procedure_code="99213", payer_group="Othercare Plan", payer_name=SECOND["payer"])
    assert shares(kind) == {"ZZ00T0802": 1800}
    listed = {x["key"][:9]: x["cents"] for x in gaps(kind.conn, "denials", lst="listed")}
    d = row(kind)
    assert listed == {"ZZ00T0804": 1800}
    assert (d["to_patient_n"], d["answered_n"], d["answered_cents"]) == (1, 1, 1800)
    said = words(kind)
    assert "(about $18)" in said and "Past its window" not in said          # (no usual payment sizes a share)


def test_a_copy_of_a_share_the_second_payer_answered_is_answered_whatever_the_order(kind):
    """The second payer put the $18 on the patient, then denied a copy of the claim as a duplicate (CO-18), with no claim number of
    its own on either answer: the earlier answer is what the duplicate copies (811). A denial for another reason after that
    answer, on the same claim, is its newer word: a line (812)."""
    c = kind.conn
    usual(c)
    second_payer = dict(status="2", **SECOND)
    for n, carc in ((811, "18"), (812, "16")):
        answer(c, n, "2026-09-25", 72, FIRST)
        answer(c, n, "2026-10-05", 0, [("OA", "23", 132), ("PR", "2", 18)], **second_payer)
        denied(c, n, "2026-10-12", carc, claim="C002", **second_payer)
    assert shares(kind) == {"ZZ00T0812": 1800}
