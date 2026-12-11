"""Fourth review of the denials group (invented data only): cases against 6a74175 (DN9, settled._carried_answer). Each
runs on the server's file store, the compact store and that store's image opened again (the `kind` fixture), with
detection, the states, the audit and the owner's report of staff write-offs.

6a74175 makes a line's item carry nothing later when its own line is not denied outright (_denied_as_line), on the reading
that detection then lists the resend's denial on an item of its own. Detection's run_claim_rules settled() has a second
branch for such a line: a line the payer allowed (or put on the patient) and paid nothing for, as primary, settles the SAME
payer's later whole-claim denial whose top reason is a duplicate's (CO-18, B13) as 'processed to the patient'. That denial
gets no item, so the line's item must carry it. At 6a74175 it does not: the resend's claim file reads as a new bill, the
item is done as charge_moved ('its money is followed on that bill') while no item follows that bill, and the person's
write-off is on no report. At its parent (9824270, the payer-group reading) it was charge_removed and on the report once.

Secondary: _denied_as_line reads 'reversed since' by the states' pairing (reversed_by: by payer group, charge and received
date). Detection's run_claim_rules keys a reversal by claim id, code, date and payer id (else name): reversed_at. A payer
that reverses the line's denial under another payer id of its group leaves the line denied for detection, which folds the
resend's whole-claim denial into the line's item; the states read it reversed and carry nothing: charge_moved, no report.
"""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch.detect import Detector  # noqa: E402
from tests.test_audit_money_rules import _env, audit, kind, usual  # noqa: E402,F401
from tests.test_audit_more_denials import OP, RA, TB_SVC, TC, _ema, send  # noqa: E402
from tests.test_selfcheck import TODAY, remit  # noqa: E402


def _items(kind) -> list:
    return [tuple(x) for x in kind.conn.execute("""SELECT substr(patient_control_number, 10), signal, work_state, state_rule
                                                    FROM findings WHERE patient_control_number LIKE ? AND COALESCE(stale, 0) = 0
                                                    ORDER BY 1, 2""", (RA + "%",))]


def _removed(kind, again: dict) -> tuple:
    """After C002's answer: a person took the charge off in EMA (newest posting Oct 20), and a second analysis on TODAY."""
    from remitwatch import settled
    c = kind.conn
    _ema(c, link=986, bill=RA, svc=TB_SVC, claim_id=RA + "C002", first_charge_posted="2026-03-05", last_posted="2026-10-20",
         as_of="2026-11-20", person=986001)
    c.execute("INSERT INTO ema_link_map (link, bill, claim_id, method, conflict, facility) VALUES (986, ?, ?, 'test', 0, 0)",
              (RA, RA + "C002"))
    c.commit()
    Detector(kind.store, "d2", today=TODAY).run()
    kind.reopen()
    staff = settled.staff_figure(kind.conn, TODAY)
    return _items(kind), audit(kind.conn, TODAY)["rows"]["denials"], (staff["items"], staff["cents"])


def _bundled_then_resent(kind, again: dict, again_carc: str) -> tuple:
    """TESTCARE HEALTH (TC001) answered the visit (C001, sent Mar 5) on Mar 20: the visit bundled into the biopsy it paid
    (CO-97, $90 allowed, nothing paid), and a first analysis lists the visit's line item on Apr 1. The visit was sent again
    alone (C002, Oct 1) to `again`, which denied the whole claim on Oct 15 (CO-`again_carc`); then a person took the charge
    off in EMA."""
    c = kind.conn
    usual(c)
    if again["payer_id"] != TC["payer_id"]:
        usual(c, payer=again["payer"], payer_id=again["payer_id"], start=640)
    usual(c, code="11102", paid=100, charge=180, start=620)
    first = [("99213", 150, 0, [("CO", "97", 150)], TB_SVC, {"allowed": 90}), ("11102", 180, 100, [("CO", "45", 80)], TB_SVC)]
    send(c, "K1", RA + "C001", "2026-03-05", "1", codes=("99213", "11102"), svc=TB_SVC)
    remit(c, "2026-03-20", RA + "C001", first, status="1", **TC)
    Detector(kind.store, "d1", today="2026-04-01").run()
    kind.reopen()
    c = kind.conn
    send(c, "K2", RA + "C002", "2026-10-01", "1", payer=again["payer"], svc=TB_SVC)
    remit(c, "2026-10-15", RA + "C002", [("99213", 150, 0, [("CO", again_carc, 150)], TB_SVC)], status="4", **again)
    return _removed(kind, again)


@pytest.mark.parametrize("again_carc", ["18", "B13"])
def test_rv4_dn9_the_same_payers_duplicate_denial_of_the_resend_of_a_bundled_line_is_carried_and_on_the_report_once(kind,
                                                                                                                 again_carc):
    """Detection reads the same payer's duplicate denial of the visit sent again as the service 'processed to the patient'
    on the bundled line (settled(), dup): no item of its own. The line's item carries it, so the resend's claim file is no
    new bill: the charge a person took off is done as charge_removed, on the owner's report once."""
    got, r, staff = _bundled_then_resent(kind, TC, again_carc)
    assert got == [("C001", "EM_BUNDLED_NO_MODIFIER", "done", "charge_removed")], got
    assert (r["gap_n"], r["held_n"], r["held_cents"]) == (0, 1, 9000)
    assert staff == (1, 9000), (got, staff)


def test_rv4_dn9_another_payers_duplicate_denial_of_the_resend_of_a_bundled_line_is_its_own_item_and_on_the_report_once(kind):
    """Guard: 'processed to the patient' reads the same payer only (or one that paid something on the resend's claim id), so
    another payer's duplicate denial of the resend is an item of its own; the bundled line's item carries none of it."""
    got, r, staff = _bundled_then_resent(kind, OP, "18")
    assert got == [("C001", "EM_BUNDLED_NO_MODIFIER", "done", "charge_moved"), ("C002", "CLAIM_DENIED_UNPAID", "done", "charge_removed")], got
    assert staff == (1, 9000), (got, staff)


def _reversed_then_resent(kind, rev_payer: dict, again: dict) -> tuple:
    """TESTCARE HEALTH (TC001) denied the visit's only line (CO-22, C001) on Mar 20, listed Apr 1; a reversal of that answer
    came May 1 under `rev_payer`, nothing in its place; the visit was sent again (C002, Oct 1) to `again`, which denied the
    whole claim (CO-16) on Oct 15; then a person took the charge off in EMA."""
    c = kind.conn
    usual(c)
    if again["payer_id"] != TC["payer_id"]:
        usual(c, payer=again["payer"], payer_id=again["payer_id"], start=640)
    send(c, "K1", RA + "C001", "2026-03-05", "1", svc=TB_SVC)
    remit(c, "2026-03-20", RA + "C001", [("99213", 150, 0, [("CO", "22", 150)], TB_SVC)], status="1", **TC)
    Detector(kind.store, "d1", today="2026-04-01").run()
    kind.reopen()
    c = kind.conn
    remit(c, "2026-05-01", RA + "C001", [("99213", -150, 0, [("CO", "22", -150)], TB_SVC)], status="22", **rev_payer)
    send(c, "K2", RA + "C002", "2026-10-01", "1", payer=again["payer"], svc=TB_SVC)
    remit(c, "2026-10-15", RA + "C002", [("99213", 150, 0, [("CO", "16", 150)], TB_SVC)], status="4", **again)
    return _removed(kind, again)


@pytest.mark.parametrize("again", [TC, OP], ids=["resend_same_payer", "resend_other_payer"])
def test_rv4_dn9_a_reversal_under_another_payer_id_of_the_group_is_read_as_detection_reads_it(kind, again):
    """Secondary. The payer reversed its denial of the line under another payer id of its group (TC002). Detection keys a
    reversal by payer id (run_claim_rules' reversed_at): the line stays denied there, and the resend's whole-claim denial is
    folded into the line's item (no item of its own). The line's item must carry it: charge_removed, on the report once."""
    got, r, staff = _reversed_then_resent(kind, dict(payer="TESTCARE HEALTH", payer_id="TC002"), again)
    assert got == [("C001", "DENIED_OTHER", "done", "charge_removed")], got
    assert staff == (1, 9000), (got, staff)
