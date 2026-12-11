"""Fourth review of the denials group (invented data only): cases probing 6a74175 (DN9, settled._carried_answer) and
bbbe186 (TB12, _Facts.void_takebacks). Each runs on the server's file store, the compact store and that store's image
opened again (the `kind` fixture), with detection, the states and the audit."""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch.detect import Detector  # noqa: E402
from tests.test_audit_money_rules import _env, audit, kind, usual  # noqa: E402,F401
from tests.test_audit_more_denials import (OP, RA, TBB, TB_SVC, TC, _ema, _paid,  # noqa: E402
                                           _takebacks, _taken, send)
from tests.test_selfcheck import TODAY, remit  # noqa: E402


def _items(kind):
    return [tuple(x) for x in kind.conn.execute("""SELECT substr(patient_control_number, 10), signal, work_state, state_rule
                                                    FROM findings WHERE patient_control_number LIKE ? AND COALESCE(stale, 0) = 0
                                                    ORDER BY 1, 2""", (RA + "%",))]


def _bundled_then_resent(kind, again: dict, again_carc: str, first_kind: str = "allowed", runs=("2026-04-01", TODAY)) -> tuple:
    """TESTCARE HEALTH answered the visit (C001, sent Mar 5) on Mar 20: `first_kind` 'allowed', the visit bundled into the
    biopsy it paid (CO-97) with $90 allowed and nothing paid; 'denied', the visit's line denied CO-22. A first analysis lists
    the visit's line item on Apr 1. The visit was sent again alone (C002, Oct 1) to `again`, which denied the whole claim
    on Oct 15 (`again_carc`); then a person took the charge off in EMA (newest posting Oct 20). Returns the bill's items,
    the audit's denials row and the owner's report of staff write-offs (items, cents) after a second analysis."""
    from remitwatch import settled
    c = kind.conn
    usual(c)
    if again["payer_id"] != TC["payer_id"]:
        usual(c, payer=again["payer"], payer_id=again["payer_id"], start=640)
    usual(c, code="11102", paid=100, charge=180, start=620)
    visit = {"allowed": ("99213", 150, 0, [("CO", "97", 150)], TB_SVC, {"allowed": 90}),
             "denied": ("99213", 150, 0, [("CO", "22", 150)], TB_SVC),
             "deductible": ("99213", 150, 0, [("PR", "1", 90), ("CO", "45", 60)], TB_SVC, {"allowed": 90}),
             "copay_on_denial": ("99213", 150, 0, [("CO", "16", 130), ("PR", "3", 20)], TB_SVC),
             "bundled_no_allowed": ("99213", 150, 0, [("CO", "97", 150)], TB_SVC)}[first_kind]
    first = [visit, ("11102", 180, 100, [("CO", "45", 80)], TB_SVC)]
    send(c, "K1", RA + "C001", "2026-03-05", "1", codes=tuple(x[0] for x in first), svc=TB_SVC)
    remit(c, "2026-03-20", RA + "C001", first, status="1", **TC)
    if runs[0]:
        Detector(kind.store, "d1", today=runs[0]).run()
        kind.reopen()
    c = kind.conn
    send(c, "K2", RA + "C002", "2026-10-01", "1", payer=again["payer"], svc=TB_SVC)
    remit(c, "2026-10-15", RA + "C002", [("99213", 150, 0, [("CO", again_carc, 150)], TB_SVC)], status="4", **again)
    _ema(c, link=986, bill=RA, svc=TB_SVC, claim_id=RA + "C002", first_charge_posted="2026-03-05", last_posted="2026-10-20",
         as_of="2026-11-20", person=986001)
    c.execute("INSERT INTO ema_link_map (link, bill, claim_id, method, conflict, facility) VALUES (986, ?, ?, 'test', 0, 0)",
              (RA, RA + "C002"))
    c.commit()
    Detector(kind.store, "d2", today=runs[1]).run()
    kind.reopen()
    staff = settled.staff_figure(kind.conn, runs[1])
    return _items(kind), audit(kind.conn, runs[1])["rows"]["denials"], (staff["items"], staff["cents"])


@pytest.mark.parametrize("again_carc", ["18", "B13"])
def test_rv4_a_bundled_line_then_the_same_payers_duplicate_denial_of_the_resend_is_on_the_report_once(kind, again_carc):
    """PROBE. The payer bundled the visit (allowed $90, paid nothing) and listed it; the visit sent again alone was denied
    as a duplicate (CO-18) by the same payer id. Detection's settled() reads that denial as the service 'processed to the
    patient' by the same payer (dup), so C002 has no item of its own: the first line's item carries it. The charge a person
    took off should be on the owner's report once."""
    got, r, staff = _bundled_then_resent(kind, TC, again_carc)
    print("ITEMS", got, "DENIALS", {k: r.get(k) for k in ("gap_n", "held_n", "held_cents", "voided_n")}, "STAFF", staff)
    assert not any(x[0] == "C002" for x in got), got
    assert staff == (1, 9000), (got, staff)


@pytest.mark.parametrize("first_kind", ["deductible", "copay_on_denial", "bundled_no_allowed", "denied"])
@pytest.mark.parametrize("again_carc", ["18", "16"])
def test_rv4_probe_shapes(kind, first_kind, again_carc):
    """PROBE (prints only): which items detection makes and how the states read them."""
    got, r, staff = _bundled_then_resent(kind, TC, again_carc, first_kind=first_kind)
    print("SHAPE", first_kind, again_carc, "ITEMS", got, "DENIALS", {k: r.get(k) for k in ("gap_n", "held_n", "held_cents")}, "STAFF", staff)


def test_rv4_guard_a_bundled_line_then_another_payers_duplicate_denial_is_its_own_item_and_on_the_report_once(kind):
    """GUARD. Another payer denied the visit sent again as a duplicate: detection's 'processed to the patient' reads the same
    payer only (or one that paid on the resend's claim id), so the resend's denial is an item of its own; the first line's
    item carries none of it, and the write-off is on the owner's report once."""
    got, r, staff = _bundled_then_resent(kind, OP, "18")
    print("ITEMS", got, "STAFF", staff)
    assert [x[0] for x in got] == ["C001", "C002"], got
    assert staff == (1, 9000), (got, staff)


def _reversed_then_resent(kind, rev_payer: dict, again: dict) -> tuple:
    """TESTCARE HEALTH (TC001) denied the visit's only line (CO-22, C001) on Mar 20, listed Apr 1; a reversal of that answer
    came May 1 under `rev_payer`; the visit was sent again (C002, Oct 1) to `again`, which denied the whole claim (CO-16) on
    Oct 15; then a person took the charge off in EMA."""
    from remitwatch import settled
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
    _ema(c, link=986, bill=RA, svc=TB_SVC, claim_id=RA + "C002", first_charge_posted="2026-03-05", last_posted="2026-10-20",
         as_of="2026-11-20", person=986001)
    c.execute("INSERT INTO ema_link_map (link, bill, claim_id, method, conflict, facility) VALUES (986, ?, ?, 'test', 0, 0)",
              (RA, RA + "C002"))
    c.commit()
    Detector(kind.store, "d2", today=TODAY).run()
    kind.reopen()
    staff = settled.staff_figure(kind.conn, TODAY)
    return _items(kind), audit(kind.conn, TODAY)["rows"]["denials"], (staff["items"], staff["cents"])


@pytest.mark.parametrize("again", [TC, OP], ids=["resend_same_payer", "resend_other_payer"])
def test_rv4_probe_a_reversal_under_another_payer_id_of_the_group(kind, again):
    """PROBE (prints only)."""
    got, r, staff = _reversed_then_resent(kind, dict(payer="TESTCARE HEALTH", payer_id="TC002"), again)
    print("REVID", again["payer_id"], "ITEMS", got, "DENIALS", {k: r.get(k) for k in ("gap_n", "held_n", "held_cents")}, "STAFF", staff)


@pytest.mark.parametrize("again", [TC, OP], ids=["resend_same_payer", "resend_other_payer"])
def test_rv4_a_reversal_under_another_payer_id_of_the_group_leaves_the_line_denied_as_detection_reads_it(kind, again):
    """PROBE (secondary). The payer reversed its denial of the line under another payer id of its group (TC002). Detection's
    run_claim_rules keys a reversal by payer id (reversed_at), so it still reads the line as denied and folds the resend's
    whole-claim denial into the line's item (no item of its own). The states pair the reversal by group (reversed_by), so
    the line's item carries nothing: done as charge_moved, and the person's write-off is on no report."""
    got, r, staff = _reversed_then_resent(kind, dict(payer="TESTCARE HEALTH", payer_id="TC002"), again)
    print("REVID", again["payer_id"], "ITEMS", got, "STAFF", staff)
    assert [x[0] for x in got] == ["C001"], got
    assert staff == (1, 9000), (got, staff)
