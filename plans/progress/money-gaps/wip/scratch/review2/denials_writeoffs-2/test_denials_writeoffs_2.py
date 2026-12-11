"""
Review check denials_writeoffs-2 (commit e731bc59): EMA's automatic write-off of a whole line under CO-42 or B6, with
nothing paid, nothing allowed and nothing on the patient's share, is a denial detection lists (EMA_DENIED from EMA's
postings, DENIED_OTHER from an 835) in Work now, worth the payer's usual amount. The weekly self-audit must count that
money as detection does: listed while detection's item holds it, a gap when no item holds it or when RemitWatch set its
item aside by itself. Since e731bc59 the write-off rule reads CO-42 and B6 as routine whatever was paid, so the line is
dropped from the audit silently (no gap, no line, no note), and a wrongly closed item of this kind can never show.

CO-97 (a bundling denial, which the audit reads as a denial) is the control: the same world, the same figures, passing.

Invented data only: the builders of tests/test_audit_money_rules.py and tests/test_selfcheck.py (bill ZZ00T0611, the
payer and payer id the write-off tests already use). Every test runs on the server's file store, the serverless compact
store and that store's image opened again.
"""
from __future__ import annotations

import os
import sys

import pytest

REPO = os.getcwd()
sys.path.insert(0, REPO)

from remitwatch.detect import Detector  # noqa: E402
from tests.test_audit_money_rules import (WO_POSTED, WO_SVC, _ema_writeoff, _env, audit, gaps, kind,  # noqa: E402,F401
                                          usual)
from tests.test_selfcheck import remit, set_item  # noqa: E402

TODAY = "2026-05-03"                       # inside Cigna's window from the Mar 28 answer
KEY = f"ZZ00T0611|{WO_SVC}|99214"
CAT = "auto_written_off_appealable"
CLASS = {"42": "other", "B6": "other", "97": "bundling"}     # EMA's own reason classes (ema_ledger.reason_class)


def _world(c, carc: str, with_835: bool) -> None:
    """A 99214 seen Mar 2, charged $200; Cigna's usual payment for it is $110. Cigna's first answer (posted Mar 28) paid
    $0, allowed $0, put nothing on the patient and adjusted the whole $200 under CO-<carc>; EMA's posting rule wrote the
    $200 off that day (no person decided it). With `with_835`, the 835 of that answer is on file too."""
    usual(c, code="99214", payer="CIGNA", payer_id="CG001", paid=110, charge=200)
    if with_835:
        remit(c, WO_POSTED, "ZZ00T0611C001", [("99214", 200, 0, [("CO", carc, 200)], WO_SVC)], payer="CIGNA", payer_id="CG001")
    _ema_writeoff(c, 611, written=20000, reasons=(("CO", carc, CLASS[carc]),))


def _lines(c) -> dict:
    return {lst: sorted((x["key"], x["category"], x["cents"], x["finding_id"]) for x in gaps(c, lst=lst) if x["category"] == CAT)
            for lst in ("gap", "listed")}


@pytest.mark.parametrize("with_835", [False, True], ids=["ema_only", "with_835"])
@pytest.mark.parametrize("carc", ["42", "B6", "97"])
def test_a_whole_line_written_off_under_co42_or_b6_with_nothing_paid_is_a_gap_when_no_item_holds_it(kind, carc, with_835):
    """No item holds the line: the $110 the payer usually pays is money on the table and no list holds it, a gap."""
    _world(kind.conn, carc, with_835)
    kind.reopen()
    a = audit(kind.conn, TODAY)
    got = _lines(kind.conn)
    assert got == {"gap": [(KEY, CAT, 11000, None)], "listed": []}, (carc, with_835, got)
    cov = a["coverage"]
    assert (cov["lines"], cov["missed"], cov["missed_cents"]) == (1, 1, 11000), (carc, with_835, cov)


@pytest.mark.parametrize("with_835,signal", [(False, "EMA_DENIED"), (True, None)], ids=["ema_only", "with_835"])
@pytest.mark.parametrize("carc", ["42", "B6", "97"])
def test_detection_lists_it_so_the_audit_counts_it_listed_then_a_gap_once_remitwatch_sets_the_item_aside(kind, carc, with_835,
                                                                                                         signal):
    """Detection (the real Detector) lists the line in Work now worth $110: EMA_DENIED from EMA's postings, DENIED_OTHER
    from the 835 (CO-97 on a visit with no modifier: EM_BUNDLED_NO_MODIFIER). The audit must see the same money: listed,
    held by that item. Once RemitWatch closes the item by itself (no person decided), the line is the disagreement the audit
    exists to show: a gap naming that item."""
    _world(kind.conn, carc, with_835)
    Detector(kind.store, "d1", today=TODAY).run()
    kind.reopen()
    c = kind.conn
    want = signal or {"42": "DENIED_OTHER", "B6": "DENIED_OTHER", "97": "EM_BUNDLED_NO_MODIFIER"}[carc]
    items = c.execute("""SELECT finding_id, signal, work_state, status, expected_cents, carc FROM findings
                         WHERE work_state IN ('work_now', 'waiting')""").fetchall()
    assert [(s, w, st, e, r) for _f, s, w, st, e, r in items] == [(want, "work_now", "open", 11000, carc)], items
    fid = items[0][0]
    audit(c, TODAY)
    got = _lines(c)
    assert got == {"gap": [], "listed": [(KEY, CAT, 11000, fid)]}, ("detection lists it; the audit must too", carc, with_835, got)
    # RemitWatch sets the item aside by itself (an automatic closure, as a wrong rule would): the money stays on the table
    set_item(c, fid, status="resolved", work_state="done", auto_note="Invented automatic closure")
    kind.reopen()
    a = audit(kind.conn, TODAY)
    got = _lines(kind.conn)
    assert got == {"gap": [(KEY, CAT, 11000, fid)], "listed": []}, ("a wrongly closed item must show", carc, with_835, got)
    assert a["gaps_by_holding"] == [{"held_as": "closed_by_remitwatch", "n": 1, "cents": 11000}], a["gaps_by_holding"]


@pytest.mark.parametrize("case,answer,ema_allowed", [
    # the motivating case of e731bc59: a $160 CO-42 cut beside $40 paid is a short payment's to judge, never a denial
    ("co42_beside_a_payment", (40, [("CO", "42", 160)], 40), 4000),
    # all the payer allowed went to the deductible, the rest cut under CO-42 or B6: the patient's, no denial
    ("deductible_beside_co42", (0, [("PR", "1", 110), ("CO", "42", 90)], 110), 11000),
    ("deductible_beside_b6", (0, [("PR", "1", 110), ("CO", "B6", 90)], 110), 11000),
])
def test_co42_or_b6_beside_what_the_payer_allowed_stays_no_denial(kind, case, answer, ema_allowed):
    """The other side, which e731bc59 rightly fixed and a fix must keep: CO-42 and B6 beside money the payer allowed (paid,
    or put on the patient's share) are a price cut, never a written-off denial."""
    c = kind.conn
    usual(c, code="99214", payer="CIGNA", payer_id="CG001", paid=110, charge=200)
    paid, adjs, allowed = answer
    remit(c, WO_POSTED, "ZZ00T0611C001", [("99214", 200, paid, adjs, WO_SVC, {"allowed": allowed})], payer="CIGNA", payer_id="CG001")
    carc = next(r for g, r, _a in adjs if g == "CO")
    _ema_writeoff(c, 611, reasons=(("CO", carc, "other"),), allowed=ema_allowed)
    kind.reopen()
    audit(kind.conn, TODAY)
    assert _lines(kind.conn) == {"gap": [], "listed": []}, case
