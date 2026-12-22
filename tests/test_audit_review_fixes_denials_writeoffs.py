"""
Money on the table: the independent review's findings on how the weekly self-audit reads EMA's automatic write-offs
(selfcheck._cov_auto_writeoffs) and the 835's denials (selfcheck._cov_denials), each pinned on the file store, the compact
store and its image.

denials_writeoffs-1. A priced denial: the payer priced a visit (its allowed amount reported), paid nothing of it and
denied it (CO-97, bundled into a procedure paid the same day), with nothing put on the patient; EMA's posting rule wrote the
denial off. The write-off rule read all of EMA's allowed amount beyond the insurance money as the patient's share, so the
denied money itself settled the line and it left the audit silently, while detection lists it in Work now
(EM_BUNDLED_NO_MODIFIER from the 835, EMA_DENIED from EMA's postings alone). EMA's allowed amount beyond the insurance money
is the patient's only as far as EMA left it on the patient's side: what no payer paid and no adjustment wrote off. A line
whose charge EMA posted before Production's span begins has no charge row to read that from (the review's second round):
there it is the patient's only where EMA posted a patient's share under the payer that denied, never a first payer's share
that a second payer then denied.

denials_writeoffs-2. CO-42 and B6 are a price cut beside what the payer allowed (paid, or put on the patient or a next
payer), and the audit read them as routine everywhere. Alone on a line that brought nothing and put nothing there they
refused the whole line, which detection lists (EMA_DENIED, DENIED_OTHER), while both audit rules dropped it: EMA's
automatic write-off of it, and the 835's own denial. Both rules now count it; beside an allowance they stay a cut.

denials_writeoffs-3. In a group of many payers (the self-funded plans' administrators, the Medicare supplement carriers)
each payer has its own G2211 question, named as its 835s name it. The write-off rule looked the question up by EMA's
spelling of the payer, so a G2211 EMA wrote off under another spelling was a gap while the owner's question was open. It
now names the payer as the service's newest 835 answer of that group does, EMA's name only with none on file.

Invented data only (the builders of tests/test_selfcheck.py, tests/test_audit_money_rules.py, tests/test_audit_holdings.py
and tests/test_audit_more_writeoffs.py, the invented bills ZZ00T... and invented payers). Every EMA line of the first
finding keeps the ledger's own identity (balance = charges - insurance paid - contractual - non-contractual - patient
paid - patient adjustments).
"""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch.detect import Detector  # noqa: E402
from tests.test_audit_holdings import BILL, G2211_KEY, SVC, _g2211_question, _g2211_written_off  # noqa: E402
from tests.test_audit_holdings import _lines as _g2211_lines  # noqa: E402
from tests.test_audit_money_rules import WO_POSTED, WO_SVC, _ema_writeoff, _env, audit, gaps, kind, usual  # noqa: E402,F401
from tests.test_audit_more_writeoffs import answered, posted, written_off  # noqa: E402
from tests.test_selfcheck import ema_line, remit, set_item  # noqa: E402

TODAY_IN_WINDOW = "2026-05-03"          # Cigna's appeal window from the Mar 28 answer is still open
CAT = "auto_written_off_appealable"


# ================================================================== denials_writeoffs-1: a priced denial EMA wrote off
PRICED_KEY = "ZZ00T0631|2026-03-02|99214"


def _reason(c, link: int, grp: str, carc: str, cls: str, contractual: int, noncontractual: int) -> None:
    c.execute("""INSERT INTO ema_line_reasons (link, svc, cpt, grp, code, reason_class, payer, contractual, noncontractual, rows,
                 first_posted, last_posted) VALUES (?, ?, '99214', ?, ?, ?, 'CIGNA', ?, ?, 1, ?, ?)""",
              (link, WO_SVC, grp, carc, cls, contractual, noncontractual, WO_POSTED, WO_POSTED))


def _visit_in_ema(c, link: int, *, ins_paid: int, co45: int, co97: int, open_on_patient: int, allowed: int,
                  pr: str | None = None) -> None:
    """EMA claim `link`'s 99214 (charged $200, seen Mar 2): Cigna's answer posted Mar 28 with EMA's allowed amount as given,
    the insurance money as given, a CO-45 contractual cut and a CO-97 denial EMA's posting rule wrote off that day; what is
    left of the charge is open on the patient (the balance). Claim status Resolved/Paid (zero balance on the insurer)."""
    ema_line(c, link, svc=WO_SVC, cpt="99214", bill=f"ZZ00T{link:04d}", payer_group="Cigna", payer_kind="commercial",
             charges=20000, ins_charges=20000, ins_paid=ins_paid, contractual=co45, noncontractual=co97, nonroutine=co97,
             balance=20000 - ins_paid - co45 - co97, allowed=allowed, denial_first_posted=WO_POSTED, first_charge_posted=WO_SVC,
             last_ins_paid=WO_POSTED if ins_paid else None, status_class="paid")
    assert 20000 - ins_paid - co45 - co97 == open_on_patient          # the ledger's own identity holds
    _reason(c, link, "CO", "97", "bundling", 0, co97)
    if co45:
        _reason(c, link, "CO", "45", "routine", co45, 0)
    if pr:
        _reason(c, link, "PR", pr, "patient", 0, 0)
    c.commit()


def _priced_denial_835(c) -> None:
    """One Cigna claim: the biopsy paid, the visit priced at $110 and denied as bundled into it (no modifier 25). EMA's claim
    status is claim-level: Resolved/Paid on every line, because the biopsy was paid."""
    remit(c, WO_POSTED, "ZZ00T0631C001",
          [("11102", 150, 100, [("CO", "45", 50)], WO_SVC),
           ("99214", 200, 0, [("CO", "45", 90), ("CO", "97", 110)], WO_SVC, {"allowed": 110})],
          payer="CIGNA", payer_id="CG001")
    ema_line(c, 631, svc=WO_SVC, cpt="11102", bill="ZZ00T0631", payer_group="Cigna", payer_kind="commercial",
             charges=15000, ins_charges=15000, ins_paid=10000, contractual=5000, balance=0, allowed=10000,
             last_ins_paid=WO_POSTED, first_charge_posted=WO_SVC, status_class="paid")


def _on_the_table(kind, key: str = PRICED_KEY) -> list[tuple]:
    """Every line of the service the audit counts: a gap, listed, or held by a person's decision."""
    kind.reopen()
    audit(kind.conn, TODAY_IN_WINDOW)
    return sorted((x["category"], x["cents"]) for lst in ("gap", "listed", "held")
                  for x in gaps(kind.conn, lst=lst) if x["key"] == key)


PRICED = {
    # case: (an 835 on file, insurance paid, CO-45 cut, CO-97 written off, open on the patient, EMA's allowed amount;
    # the money the audit must count on the table)
    "ema_only_whole_charge_written_off": (False, 0, 0, 20000, 0, 11000, 11000),
    "ema_only_co97_beside_co45": (False, 0, 9000, 11000, 0, 11000, 11000),
    "835_on_file_ema_claim_paid_for_the_biopsy": (True, 0, 9000, 11000, 0, 11000, 11000),
    "ema_only_part_paid_rest_denied": (False, 4000, 9000, 7000, 0, 11000, 7000),
    "ema_only_part_paid_allowed_on_each_row": (False, 4000, 9000, 7000, 0, 33000, 7000),
    "ema_only_copay_open_beside_the_denial": (False, 0, 9000, 9000, 2000, 11000, 9000),
    "control_ema_allowed_nothing": (False, 0, 0, 20000, 0, 0, 11000),
}


@pytest.mark.parametrize("case", sorted(PRICED))
def test_a_priced_denial_ema_wrote_off_is_money_on_the_table(kind, case):
    """The payer priced the visit at its usual $110 and paid nothing (or $40) of it; nothing, or only a $20 copay, went on
    the patient. The audit counts what the payment and the patient's share leave of the usual amount (no item holds it
    here: a gap), whatever EMA's allowed amount says and whether or not an 835 is on file."""
    c = kind.conn
    with_835, ins_paid, co45, co97, open_on_patient, allowed, want = PRICED[case]
    usual(c, code="99214", payer="CIGNA", payer_id="CG001", paid=110, charge=200)
    if with_835:
        _priced_denial_835(c)
    _visit_in_ema(c, 631, ins_paid=ins_paid, co45=co45, co97=co97, open_on_patient=open_on_patient, allowed=allowed,
                  pr="3" if open_on_patient else None)
    got = _on_the_table(kind)
    assert sum(cents for _cat, cents in got) == want, (case, got)
    assert {cat for cat, _cents in got} <= {CAT, "denial_in_window"}, (case, got)


def test_the_patients_share_still_settles_a_write_off_beside_it(kind):
    """The rule's reading stands where the charge does leave the allowed amount to the patient: Cigna allowed $110 onto the
    deductible (PR-1, open on the patient) and cut the other $90 under CO-97; EMA wrote off the $90. No money
    (tests/test_audit_money_rules.py's ema_only_on_the_deductible, with the balance the ledger's identity gives)."""
    c = kind.conn
    usual(c, code="99214", payer="CIGNA", payer_id="CG001", paid=110, charge=200)
    _visit_in_ema(c, 631, ins_paid=0, co45=0, co97=9000, open_on_patient=11000, allowed=11000, pr="1")
    assert _on_the_table(kind) == []


def test_detection_lists_the_priced_denial_and_the_audit_counts_it_with_that_item(kind):
    """The real Detector on the world with the 835 on file lists the visit in Work now, worth $110 (D2: a visit priced and
    denied as bundled, EM_BUNDLED_NO_MODIFIER). The audit counts the same money, listed by that item; once RemitWatch sets
    the item aside by itself, a gap naming it."""
    c = kind.conn
    usual(c, code="99214", payer="CIGNA", payer_id="CG001", paid=110, charge=200)
    _priced_denial_835(c)
    _visit_in_ema(c, 631, ins_paid=0, co45=9000, co97=11000, open_on_patient=0, allowed=11000)
    Detector(kind.store, "d1", today=TODAY_IN_WINDOW).run()
    kind.reopen()
    c = kind.conn
    items = c.execute("""SELECT finding_id, signal, expected_cents - paid_cents FROM findings
                         WHERE work_state IN ('work_now', 'waiting') AND procedure_code = '99214'""").fetchall()
    assert [(s, cents) for _f, s, cents in items] == [("EM_BUNDLED_NO_MODIFIER", 11000)], items
    fid = items[0][0]
    audit(c, TODAY_IN_WINDOW)
    listed = [(x["category"], x["cents"], x["finding_id"]) for x in gaps(c, lst="listed") if x["key"] == PRICED_KEY]
    assert sum(cents for _cat, cents, _f in listed) == 11000 and {f for _c, _cents, f in listed} == {fid}, listed
    assert not [x for x in gaps(c) if x["key"] == PRICED_KEY]
    set_item(c, fid, status="resolved", work_state="done", auto_note="Invented automatic closure")
    kind.reopen()
    audit(kind.conn, TODAY_IN_WINDOW)
    got = [(x["cents"], x["finding_id"]) for x in gaps(kind.conn) if x["key"] == PRICED_KEY]
    assert sum(cents for cents, _f in got) == 11000 and {f for _cents, f in got} == {fid}, got


# The review's second round on denials_writeoffs-1: a line whose charge EMA posted before Production's span begins holds no
# charge row, so what the charge left on the patient's side cannot be read from EMA's books
REASON_CLASS = {"97": "bundling", "16": "information", "45": "routine"}


def _no_charge_row(c, link: int, *, co45: int, written: int, carc: str = "97", by: str = "CIGNA", allowed: int = 11000,
                   share: tuple | None = None, second: str | None = None, charged: bool = False) -> None:
    """EMA claim `link`'s 99214 (seen Mar 2), charged $200 before Production's span begins: the span holds no charge row
    (charges $0, no first charge posting; with `charged`, the control, its $200 charge row is on file). Cigna, the first
    payer, answered on Mar 28 inside the span: EMA's allowed amount as given, nothing paid, a CO-45 contractual cut, and a
    CO-<carc> that EMA's posting rule wrote off that day under the payer `by` posted it under; with `share`, the patient's
    share EMA posted, (PR code, the payer it was posted under), with no money on its row. `second`: the second payer on
    file. The balance, which the rule never reads, is left at $0."""
    ema_line(c, link, svc=WO_SVC, cpt="99214", bill=f"ZZ00T{link:04d}", payer_group="Cigna", payer_kind="commercial",
             primary_payer="CIGNA", secondary_payer=second, charges=20000 if charged else 0,
             ins_charges=20000 if charged else 0, ins_paid=0, contractual=co45, noncontractual=written, nonroutine=written,
             balance=0, allowed=allowed, denial_first_posted=WO_POSTED, first_charge_posted=WO_SVC if charged else None,
             status_class="paid")
    rows = [("CO", carc, by, 0, written)] + ([("CO", "45", "CIGNA", co45, 0)] if co45 else [])
    for grp, code, payer, contractual, noncontractual in rows + ([("PR", share[0], share[1], 0, 0)] if share else []):
        c.execute("""INSERT INTO ema_line_reasons (link, svc, cpt, grp, code, reason_class, payer, contractual, noncontractual,
                     rows, first_posted, last_posted) VALUES (?, ?, '99214', ?, ?, ?, ?, ?, ?, 1, ?, ?)""",
                  (link, WO_SVC, grp, code, "patient" if grp == "PR" else REASON_CLASS[code], payer, contractual,
                   noncontractual, WO_POSTED, WO_POSTED))
    c.commit()


NO_CHARGE_ROW = {
    # case: (CO-45 cut, CO-97 written off, the patient's share EMA posted: (PR code, under the payer's name) or None; the
    # money the audit must count on the table). Cigna's 99214, its usual payment $110, EMA's allowed amount $110
    "deductible_posted": (0, 9000, ("1", "CIGNA"), 0),
    "coinsurance_posted_under_another_spelling_of_the_payer": (0, 9000, ("2", "CIGNA HEALTHCARE"), 0),
    "priced_denial_nothing_posted": (9000, 11000, None, 11000),
    "cut_above_the_allowed_nothing_posted": (0, 9000, None, 9000),
    "share_posted_under_no_payer_name": (0, 9000, ("1", ""), 9000),
}


@pytest.mark.parametrize("case", sorted(NO_CHARGE_ROW))
def test_with_no_charge_row_the_allowed_amount_is_the_patients_only_where_ema_posted_the_patients_share(kind, case):
    """With no charge row the ledger's identity says nothing of the patient's side, so EMA's allowed amount beyond the
    insurance money is read by what EMA posted. Where it posted the patient's share under the payer that denied (PR-1 for
    the deductible, the review's case: Cigna allowed $110 onto it and cut the $90 above it under CO-97, EMA's posting rule
    wrote the $90 off), that payer put what it allowed on the patient and owes nothing: no money (it was a $90 gap with no
    item). Where EMA posted none, nothing is read as the patient's: a visit priced at $110 and denied counts $110, and the
    review's other shape (CO-97 alone, $90) counts EMA's $90. A share posted under no payer's name says nothing of whose
    it was: it is not read as the denying payer's, and the line counts (a gap shown, never a line dropped). No item holds
    any of them here: gaps."""
    c = kind.conn
    co45, written, share, want = NO_CHARGE_ROW[case]
    usual(c, code="99214", payer="CIGNA", payer_id="CG001", paid=110, charge=200)
    _no_charge_row(c, 641, co45=co45, written=written, share=share)
    got = _on_the_table(kind, f"ZZ00T0641|{WO_SVC}|99214")
    assert got == ([(CAT, want)] if want else []), (case, got)


@pytest.mark.parametrize("charged", [False, True], ids=["no_charge_row", "charge_row_on_file"])
def test_with_no_charge_row_a_second_payers_denial_of_the_share_the_first_payer_left_still_counts(kind, charged):
    """Cigna, the first payer, allowed the visit $110, put it all on the deductible (EMA posted PR-1 under Cigna) and cut
    the other $90 (CO-45); Otherplan, the second payer on file, denied that $110 share (CO-16, information missing) the
    same day and EMA's posting rule wrote it off. The patient's share EMA posted is the first payer's: the share the second
    payer was asked to pay, never what the payer that denied put on the patient. The line counts at Otherplan's usual
    payment, $110, with no charge row as with the charge row on file (the ledger's identity: the write-off took it all)."""
    c = kind.conn
    usual(c, code="99214", payer="CIGNA", payer_id="CG001", paid=110, charge=200)
    usual(c, code="99214", payer="OTHERPLAN HEALTH", payer_id="OP001", paid=110, charge=200, start=420)
    _no_charge_row(c, 643, co45=9000, written=11000, carc="16", by="OTHERPLAN HEALTH", share=("1", "CIGNA"),
                   second="OTHERPLAN HEALTH", charged=charged)
    kind.reopen()
    audit(kind.conn, TODAY_IN_WINDOW)
    got = [(lst, x["category"], x["cents"], x["payer_group"]) for lst in ("gap", "listed", "held")
           for x in gaps(kind.conn, lst=lst) if x["key"] == f"ZZ00T0643|{WO_SVC}|99214"]
    assert got == [("gap", CAT, 11000, "Otherplan Health")], (charged, got)


def test_with_no_charge_row_detection_lists_neither_and_the_audit_counts_only_the_priced_denial(kind):
    """The real Detector on both worlds at once: EMA's check of automatic write-offs (C5) leaves out a line whose charge is
    $1 or less, so it lists neither the deductible (bill 641: no money, as the payer owes nothing) nor the visit priced and
    denied (bill 642). The audit counts only the denial, $110, a gap no item holds: detection's miss, named on the page."""
    c = kind.conn
    usual(c, code="99214", payer="CIGNA", payer_id="CG001", paid=110, charge=200)
    _no_charge_row(c, 641, co45=0, written=9000, share=("1", "CIGNA"))
    _no_charge_row(c, 642, co45=9000, written=11000)
    Detector(kind.store, "d1", today=TODAY_IN_WINDOW).run()
    kind.reopen()
    c = kind.conn
    items = c.execute("""SELECT signal, ema_link, patient_control_number FROM findings
                         WHERE work_state IN ('work_now', 'waiting')""").fetchall()
    assert [tuple(r) for r in items] == [], [tuple(r) for r in items]
    audit(c, TODAY_IN_WINDOW)
    got = sorted((lst, x["key"], x["category"], x["cents"], x["finding_id"]) for lst in ("gap", "listed", "held")
                 for x in gaps(c, lst=lst) if x["key"].endswith(f"|{WO_SVC}|99214"))
    assert got == [("gap", f"ZZ00T0642|{WO_SVC}|99214", CAT, 11000, None)], got


# ================================================== denials_writeoffs-2: CO-42 or B6 refusing the whole line, nothing paid
WHOLE_KEY = f"ZZ00T0611|{WO_SVC}|99214"
CLASS = {"42": "other", "B6": "other", "97": "bundling"}     # EMA's own reason classes (ema_ledger.reason_class)


def _whole_world(c, carc: str, with_835: bool) -> None:
    """A 99214 seen Mar 2, charged $200; Cigna's usual payment for it is $110. Cigna's first answer (posted Mar 28) paid
    $0, allowed $0, put nothing on the patient and adjusted the whole $200 under CO-<carc>; EMA's posting rule wrote the
    $200 off that day (no person decided it). With `with_835`, the 835 of that answer is on file too."""
    usual(c, code="99214", payer="CIGNA", payer_id="CG001", paid=110, charge=200)
    if with_835:
        remit(c, WO_POSTED, "ZZ00T0611C001", [("99214", 200, 0, [("CO", carc, 200)], WO_SVC)], payer="CIGNA", payer_id="CG001")
    _ema_writeoff(c, 611, written=20000, reasons=(("CO", carc, CLASS[carc]),))


def _cat_lines(c, cat: str = CAT) -> dict:
    return {lst: sorted((x["key"], x["category"], x["cents"], x["finding_id"]) for x in gaps(c, lst=lst) if x["category"] == cat)
            for lst in ("gap", "listed")}


@pytest.mark.parametrize("with_835", [False, True], ids=["ema_only", "with_835"])
@pytest.mark.parametrize("carc", ["42", "B6", "97"])
def test_a_whole_line_written_off_under_co42_or_b6_with_nothing_paid_is_a_gap_when_no_item_holds_it(kind, carc, with_835):
    """No item holds the line: the $110 the payer usually pays is money on the table and no list holds it, a gap. CO-97
    (a bundling denial, which the audit always read as a denial) is the control."""
    _whole_world(kind.conn, carc, with_835)
    kind.reopen()
    a = audit(kind.conn, TODAY_IN_WINDOW)
    got = _cat_lines(kind.conn)
    assert got == {"gap": [(WHOLE_KEY, CAT, 11000, None)], "listed": []}, (carc, with_835, got)
    cov = a["coverage"]
    assert (cov["lines"], cov["missed"], cov["missed_cents"]) == (1, 1, 11000), (carc, with_835, cov)


@pytest.mark.parametrize("with_835,signal", [(False, "EMA_DENIED"), (True, None)], ids=["ema_only", "with_835"])
@pytest.mark.parametrize("carc", ["42", "B6", "97"])
def test_detection_lists_the_whole_line_so_the_audit_counts_it_listed_then_a_gap_once_remitwatch_sets_it_aside(kind, carc,
                                                                                                             with_835, signal):
    """Detection (the real Detector) lists the line in Work now worth $110: EMA_DENIED from EMA's postings, DENIED_OTHER
    from the 835 (CO-97 on a visit with no modifier: EM_BUNDLED_NO_MODIFIER). The audit sees the same money, listed and
    held by that item. Once RemitWatch closes the item by itself (no person decided), the line is the disagreement the
    audit exists to show: a gap naming that item."""
    _whole_world(kind.conn, carc, with_835)
    Detector(kind.store, "d1", today=TODAY_IN_WINDOW).run()
    kind.reopen()
    c = kind.conn
    want = signal or {"42": "DENIED_OTHER", "B6": "DENIED_OTHER", "97": "EM_BUNDLED_NO_MODIFIER"}[carc]
    items = c.execute("""SELECT finding_id, signal, work_state, status, expected_cents, carc FROM findings
                         WHERE work_state IN ('work_now', 'waiting')""").fetchall()
    assert [(s, w, st, e, r) for _f, s, w, st, e, r in items] == [(want, "work_now", "open", 11000, carc)], items
    fid = items[0][0]
    audit(c, TODAY_IN_WINDOW)
    got = _cat_lines(c)
    assert got == {"gap": [], "listed": [(WHOLE_KEY, CAT, 11000, fid)]}, ("detection lists it; the audit must too", carc, got)
    set_item(c, fid, status="resolved", work_state="done", auto_note="Invented automatic closure")
    kind.reopen()
    a = audit(kind.conn, TODAY_IN_WINDOW)
    got = _cat_lines(kind.conn)
    assert got == {"gap": [(WHOLE_KEY, CAT, 11000, fid)], "listed": []}, ("a wrongly closed item must show", carc, got)
    assert a["gaps_by_holding"] == [{"held_as": "closed_by_remitwatch", "n": 1, "cents": 11000}], a["gaps_by_holding"]


@pytest.mark.parametrize("case,answer,ema_allowed", [
    # the case that made CO-42 routine in the write-off rule: a $160 CO-42 cut beside $40 paid is a short payment's to
    # judge, never a denial
    ("co42_beside_a_payment", (40, [("CO", "42", 160)], 40), 4000),
    # all the payer allowed went to the deductible, the rest cut under CO-42 or B6: the patient's, no denial
    ("deductible_beside_co42", (0, [("PR", "1", 110), ("CO", "42", 90)], 110), 11000),
    ("deductible_beside_b6", (0, [("PR", "1", 110), ("CO", "B6", 90)], 110), 11000),
])
def test_co42_or_b6_beside_what_the_payer_allowed_stays_no_denial(kind, case, answer, ema_allowed):
    """The other side, which a fix must keep: CO-42 and B6 beside money the payer allowed (paid, or put on the patient's
    share) are a price cut, never a written-off denial or a denial of the 835."""
    c = kind.conn
    usual(c, code="99214", payer="CIGNA", payer_id="CG001", paid=110, charge=200)
    paid, adjs, allowed = answer
    remit(c, WO_POSTED, "ZZ00T0611C001", [("99214", 200, paid, adjs, WO_SVC, {"allowed": allowed})], payer="CIGNA", payer_id="CG001")
    carc = next(r for g, r, _a in adjs if g == "CO")
    _ema_writeoff(c, 611, reasons=(("CO", carc, "other"),), allowed=ema_allowed)
    kind.reopen()
    audit(kind.conn, TODAY_IN_WINDOW)
    assert _cat_lines(kind.conn) == {"gap": [], "listed": []}, case
    assert _cat_lines(kind.conn, "denial_in_window") == {"gap": [], "listed": []}, case


@pytest.mark.parametrize("ema_allowed,patient_reason,on_835", [(6000, False, False), (0, True, False), (0, False, True)],
                         ids=["allowed_amount", "patient_reason", "the_835"])
def test_co42_beside_a_deductible_stays_a_cut(kind, ema_allowed, patient_reason, on_835):
    """Cigna allowed $60 for the visit, all on the deductible (open on the patient), and cut the other $140 under CO-42,
    which EMA's posting rule wrote off; nothing paid. The payer refused nothing: a $60 allowance below its usual $110 is
    the short payment rule's to judge, never a denial worth the $50 the deductible leaves. Whatever shows that share (EMA's
    allowed amount left on the patient's side; where EMA posted no allowed amount, the patient's reason PR-1 it posted, or
    the 835's PR-1), CO-42 is a cut beside it."""
    c = kind.conn
    usual(c, code="99214", payer="CIGNA", payer_id="CG001", paid=110, charge=200)
    if on_835:
        remit(c, WO_POSTED, "ZZ00T0611C001", [("99214", 200, 0, [("PR", "1", 60), ("CO", "42", 140)], WO_SVC, {"allowed": 60})],
              payer="CIGNA", payer_id="CG001")
    ema_line(c, 611, svc=WO_SVC, cpt="99214", bill="ZZ00T0611", payer_group="Cigna", payer_kind="commercial", charges=20000,
             ins_charges=20000, ins_paid=0, noncontractual=14000, nonroutine=14000, balance=6000, allowed=ema_allowed,
             denial_first_posted=WO_POSTED, first_charge_posted=WO_SVC, status_class="paid")
    for grp, carc, cls, cents in (("CO", "42", "other", 14000),) + ((("PR", "1", "patient", 0),) if patient_reason else ()):
        c.execute("""INSERT INTO ema_line_reasons (link, svc, cpt, grp, code, reason_class, payer, contractual, noncontractual,
                     rows, first_posted, last_posted) VALUES (611, ?, '99214', ?, ?, ?, 'CIGNA', 0, ?, 1, ?, ?)""",
                  (WO_SVC, grp, carc, cls, cents, WO_POSTED, WO_POSTED))
    c.commit()
    kind.reopen()
    audit(kind.conn, TODAY_IN_WINDOW)
    assert _cat_lines(kind.conn) == {"gap": [], "listed": []}


@pytest.mark.parametrize("ema", ["none", "open"])
@pytest.mark.parametrize("carc", ["42", "B6", "97"])
def test_the_835s_whole_line_refused_under_co42_or_b6_is_a_denial_detection_lists(kind, carc, ema):
    """The denial rule reads the 835 the same way. Cigna's first answer paid $0 and adjusted the whole $200 under CO-<carc>,
    nothing on the patient, and EMA wrote nothing off (no EMA line, or one still open on the insurance). Detection lists it
    (DENIED_OTHER, or EM_BUNDLED_NO_MODIFIER for CO-97, the control) in Work now worth $110; the audit counts a denial in
    its window held by that item, and with no item a gap."""
    c = kind.conn
    usual(c, code="99214", payer="CIGNA", payer_id="CG001", paid=110, charge=200)
    remit(c, WO_POSTED, "ZZ00T0611C001", [("99214", 200, 0, [("CO", carc, 200)], WO_SVC)], payer="CIGNA", payer_id="CG001")
    if ema == "open":
        ema_line(c, 611, svc=WO_SVC, cpt="99214", bill="ZZ00T0611", payer_group="Cigna", payer_kind="commercial",
                 charges=20000, ins_charges=20000, balance=20000, status_class="denied", first_charge_posted=WO_SVC)
    kind.reopen()
    audit(kind.conn, TODAY_IN_WINDOW)
    assert _cat_lines(kind.conn, "denial_in_window") == {"gap": [(WHOLE_KEY, "denial_in_window", 11000, None)], "listed": []}
    Detector(kind.store, "d1", today=TODAY_IN_WINDOW).run()
    kind.reopen()
    c = kind.conn
    items = c.execute("""SELECT finding_id, signal, expected_cents FROM findings WHERE work_state IN ('work_now', 'waiting')
                         AND procedure_code = '99214'""").fetchall()
    want = "EM_BUNDLED_NO_MODIFIER" if carc == "97" else "DENIED_OTHER"
    assert [(s, cents) for _f, s, cents in items] == [(want, 11000)], items
    audit(c, TODAY_IN_WINDOW)
    assert _cat_lines(c, "denial_in_window") == {"gap": [], "listed": [(WHOLE_KEY, "denial_in_window", 11000, items[0][0])]}


@pytest.mark.parametrize("case,adjs", [
    ("deductible", [("PR", "1", 110), ("CO", "42", 90)]),
    ("noncovered_on_the_patient", [("PR", "204", 110), ("CO", "B6", 90)]),
    ("next_payers_share", [("CO", "209", 110), ("CO", "42", 90)]),
])
def test_the_835s_co42_or_b6_beside_a_share_of_the_patient_or_a_next_payer_stays_a_cut(kind, case, adjs):
    """The 835 rule's other side: CO-42 or B6 on a line that paid nothing but put the rest on the patient (PR, any reason)
    or on a next payer (CO-209) cut a price; the payer refused nothing, and the audit counts no denial."""
    c = kind.conn
    usual(c, code="99214", payer="CIGNA", payer_id="CG001", paid=110, charge=200)
    remit(c, WO_POSTED, "ZZ00T0611C001", [("99214", 200, 0, adjs, WO_SVC, {"allowed": 110})], payer="CIGNA", payer_id="CG001")
    kind.reopen()
    audit(kind.conn, TODAY_IN_WINDOW)
    assert _cat_lines(kind.conn, "denial_in_window") == {"gap": [], "listed": []}, case


@pytest.mark.parametrize("carc,cents", [("42", 0), ("16", 2200)])
def test_a_second_payers_co42_on_the_share_the_first_payer_left_stays_its_cut(kind, carc, cents):
    """Cigna paid $88 of the $110 it allowed and put $22 of coinsurance on the patient; the second payer on file answered
    the $22 with nothing paid, OA-23 for the first payer's payment and CO-<carc> for the $22. Its CO-42 says the share is
    above what it allows: a cut, never a denial (detection lists nothing either), so the whole-line reading of CO-42 is a
    first payer's only. Its CO-16 (information missing) stays the second payer's denial of the share, the control."""
    c = kind.conn
    usual(c, code="99214", payer="CIGNA", payer_id="CG001", paid=110, charge=200)
    remit(c, "2026-03-20", "ZZ00T0611C001", [("99214", 200, 88, [("CO", "45", 90), ("PR", "2", 22)], WO_SVC, {"allowed": 110})],
          payer="CIGNA", payer_id="CG001")
    remit(c, WO_POSTED, "ZZ00T0611C001", [("99214", 200, 0, [("OA", "23", 178), ("CO", carc, 22)], WO_SVC)],
          payer="TESTCARE HEALTH", payer_id="TC001", status="2")
    kind.reopen()
    audit(kind.conn, TODAY_IN_WINDOW)
    got = _cat_lines(kind.conn, "second_payer_denied")
    assert got == ({"gap": [(WHOLE_KEY, "second_payer_denied", cents, None)], "listed": []} if cents else {"gap": [], "listed": []}), got


# ================================== denials_writeoffs-3: the G2211 question of a many-payer group, by the 835's own name
TPA = "Self-funded plan TPAs"
ZORBLE = "ZORBLE BENEFIT ADMINISTRATORS"          # an invented administrator, as its 835s name it
ZORBLE_EMA = "Zorble Benefit Admin"               # the same administrator as EMA's payer list spells it


def _zorble_g2211_written_off(c, on_835: bool, ema_name: str) -> None:
    """Bill 501's visit (99213, paid) and its G2211 (Zorble's usual $16, from other claims), which Zorble denied CO-16 on
    Oct 1 (on file with `on_835`) and EMA's posting rule wrote off on Oct 2 under `ema_name`. The owner's G2211 question
    for Zorble and 2026 is open on the owner's line, named as Zorble's 835s name it."""
    usual(c, code="G2211", paid=16, charge=30, start=760, payer=ZORBLE, payer_id="ZB001")
    if on_835:
        remit(c, "2026-10-01", BILL + "C001", [("99213", 150, 90, [("CO", "45", 60)], SVC), ("G2211", 30, 0, [("CO", "16", 30)], SVC)],
              payer=ZORBLE, payer_id="ZB001")
    _g2211_written_off(c, payer=ema_name, group=TPA)
    _g2211_question(c, payer_group=TPA, payer_name=ZORBLE)


@pytest.mark.parametrize("ema_name", [ZORBLE_EMA, ZORBLE], ids=["ema_spells_it_otherwise", "same_name"])
@pytest.mark.parametrize("on_835", [True, False], ids=["835_on_file", "no_835"])
def test_a_g2211_ema_wrote_off_in_a_group_of_many_payers_is_held_by_the_question_of_the_payer_its_835_names(kind, on_835,
                                                                                                            ema_name):
    """In a group of many payers (the self-funded plans' administrators) each payer has its own G2211 question, named as
    its 835s name it (detection counts a G2211 under its 835's name: stakes.g2211_who). EMA's payer list can spell the same
    administrator another way: when the 835 that answered the G2211 is on file, the question of the payer it names holds
    EMA's write-off of it, whatever EMA calls that payer, on the owner's line. With no 835 of the service on file, EMA's
    name is all there is: a name no question carries is never held by a guess; the same name is held. Detection never
    lists a G2211 only EMA shows (ema_checks.POLICY_CODES), so the line nothing holds is the payer's G2211 policy, counted
    apart in the denials row with its words, never a gap the lists could never hold (critic-1 of 11 Dec)."""
    c = kind.conn
    _zorble_g2211_written_off(c, on_835, ema_name)
    kind.reopen()
    a = audit(kind.conn, "2026-11-24")
    lines = _g2211_lines(kind.conn)
    got = {lst: [(x[1], x[2], x[3]) for x in lines[lst] if x[0] == G2211_KEY] for lst in ("listed", "gap")}
    held = on_835 or ema_name == ZORBLE
    assert got == ({"listed": [(CAT, 1600, "F-g2211")], "gap": []} if held else {"listed": [], "gap": []}), got
    d = a["rows"]["denials"]
    assert d["listed_owner_n"] == (1 if held else 0)
    assert (d.get("g2211_policy_n") or 0, d.get("g2211_policy_cents") or 0) == ((0, 0) if held else (1, 1600)), d


@pytest.mark.parametrize("ema_name", [ZORBLE_EMA, ZORBLE], ids=["ema_spells_it_otherwise", "same_name"])
def test_a_g2211_whose_835_ema_posted_under_another_claim_id_is_held_by_the_question_of_the_payer_that_835_names(kind, ema_name):
    """EMA's A/R names claim ZZ00T0681C001 for its claim, but the 835 whose check EMA posted on its G2211 ($0, written off at
    posting under EMA's spelling of the administrator) answered claim ZZ00T0691C001 for the same patient, date and code.
    That 835 names the payer as the owner's question does: the question holds the write-off under the A/R's bill too, as
    it holds the 835's own denial under its bill. The two are one service's money under two bills, counted once
    (selfcheck._one_service): one line, held by the question, under the A/R's bill, naming the 835's bill. Were the
    write-off left a gap (EMA's spelling read as another payer), that one line would be a gap."""
    c = kind.conn
    usual(c, code="G2211", paid=16, charge=30, start=760, payer=ZORBLE, payer_id="ZB001")
    tk = answered(c, 691, code="G2211", charge=30, payer={"payer": ZORBLE, "payer_id": "ZB001"})
    written_off(c, 681, code="G2211", group=TPA, payer=ema_name, reasons=(("CO", "97", "bundling"),), charges=3000, written=3000)
    posted(c, 681, tk, code="G2211", payer=ema_name)
    _g2211_question(c, payer_group=TPA, payer_name=ZORBLE)
    kind.reopen()
    audit(kind.conn, TODAY_IN_WINDOW)
    got = sorted((lst, x["key"], x["category"], x["cents"], x["finding_id"]) for lst in ("gap", "listed", "held")
                 for x in gaps(kind.conn, lst=lst))
    assert got == [("listed", "ZZ00T0681|2026-03-02|G2211", CAT, 1600, "F-g2211")], got
