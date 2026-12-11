"""Third review of the denials group (invented data only): the cases the reviewer's verdicts rest on. Each runs on the
server's file store, the compact store and that store's image opened again (the `kind` fixture), with detection.

DN9 (d3410df, settled._carried_answer): the first item carries the payer's later whole-claim denial of the claim sent
again only when the same payer GROUP answered it. Detection folds such a denial by other rules (detect.run_claim_rules):
- a line's item carries a whole-claim denial of its service by ANY payer (its settled(): 'denied again as a line' reads no
  payer), so the visit billed to the right payer after a coordination denial (CO-22, CO-27), and denied there as a whole
  claim, is on the first line's item only;
- a bill's whole-claim denials are grouped by the remittance's payer id, else its name, never by group: one payer id
  answering the resend as its Medicare Advantage product is folded into the first item; another payer id of the same group
  is an item of its own.
Where the two readings differ, the person's write-off is on no report (charge_moved while nothing follows that bill: rule 2)
or on it twice. The audit holds the line either way, so it cannot show the difference.

TB12 (9824270, _Facts.void_takebacks), a refinement: a takeback is read against its payer's NEWEST payment, while
detection pairs a reversal with the payment under its own claim id first. One payer paid a claim and its duplicate, the
practice voided the duplicate, and the payer took back both payments: the original's takeback is real (listed by
detection when the claim files name the payer so that no send of the duplicate lists the service for it), but the audit
reads it against the duplicate's voided payment and counts the line apart."""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch.detect import Detector  # noqa: E402
from tests.test_audit_money_rules import _env, audit, kind, usual  # noqa: E402,F401
from tests.test_audit_more_denials import (OP, RA, TBB, TB_SVC, TC, _carried_then_removed, _ema, _paid,  # noqa: E402
                                           _takebacks, _taken, send)
from tests.test_selfcheck import TODAY, remit  # noqa: E402


def _coordination(kind, first_carc: str, again_carc: str, runs: tuple) -> tuple:
    """TESTCARE processed the claim (C001, status 1) and denied its only line on Mar 20 (`first_carc`: CO-22, another
    payer pays first; CO-27, coverage ended); the visit was billed to OTHERPLAN (C002, Oct 1), which denied the whole claim
    on Oct 15 (`again_carc`); then a person took the charge off in EMA (newest posting Oct 20). Returns the bill's items
    (claim id's last part, work state, state rule), the audit's denials row and the owner's report of staff write-offs."""
    from remitwatch import settled
    c = kind.conn
    usual(c)
    send(c, "K1", RA + "C001", "2026-03-05", "1", svc=TB_SVC)
    remit(c, "2026-03-20", RA + "C001", [("99213", 150, 0, [("CO", first_carc, 150)], TB_SVC)], status="1", **TC)
    if runs[0]:
        Detector(kind.store, "d1", today=runs[0]).run()
        kind.reopen()
    c = kind.conn
    send(c, "K2", RA + "C002", "2026-10-01", "1", payer=OP["payer"], svc=TB_SVC)
    remit(c, "2026-10-15", RA + "C002", [("99213", 150, 0, [("CO", again_carc, 150)], TB_SVC)], status="4", **OP)
    _ema(c, link=986, bill=RA, svc=TB_SVC, claim_id=RA + "C002", first_charge_posted="2026-03-05", last_posted="2026-10-20",
         as_of="2026-11-20", person=986001)
    c.execute("INSERT INTO ema_link_map (link, bill, claim_id, method, conflict, facility) VALUES (986, ?, ?, 'test', 0, 0)",
              (RA, RA + "C002"))
    c.commit()
    Detector(kind.store, "d2", today=runs[1]).run()
    kind.reopen()
    got = [tuple(x) for x in kind.conn.execute("""SELECT substr(patient_control_number, 10), work_state, state_rule FROM findings
                                                   WHERE patient_control_number LIKE ? AND COALESCE(stale, 0) = 0 ORDER BY 1""",
                                               (RA + "%",))]
    staff = settled.staff_figure(kind.conn, runs[1])
    return got, audit(kind.conn, runs[1])["rows"]["denials"], (staff["items"], staff["cents"])


@pytest.mark.parametrize("first_carc, again_carc, runs", [("22", "31", ("2026-04-01", TODAY)), ("27", "16", (None, TODAY))],
                         ids=["other_payer_first_two_analyses", "coverage_ended_one_analysis"])
def test_rv3_dn9_a_line_denial_billed_to_another_payer_and_denied_there_as_a_whole_claim_is_removed(kind, first_carc,
                                                                                                    again_carc, runs):
    got, r, staff = _coordination(kind, first_carc, again_carc, runs)
    assert got == [("C001", "done", "charge_removed")], got
    assert (r["gap_n"], r["held_n"], r.get("voided_n", 0)) == (0, 1, 0)
    assert staff == (1, 9000)


def test_rv3_dn9_the_visit_sent_again_alone_to_another_payer_beside_a_paid_biopsy_is_removed(kind):
    got, r, staff = _carried_then_removed(kind, "line", again=OP)
    assert got == [("C001", "done", "charge_removed")], got
    assert (r["gap_n"], r["held_n"]) == (0, 1)
    assert staff == (1, 9000)


def test_rv3_dn9_the_resend_answered_under_the_same_payer_id_as_its_other_product_is_carried(kind):
    got, r, staff = _carried_then_removed(kind, again=dict(payer="TESTCARE HEALTH", payer_id="TC001", cfi="16"))
    assert got == [("C001", "done", "charge_removed")], got
    assert (r["gap_n"], r["held_n"]) == (0, 1)
    assert staff == (1, 9000)


def test_rv3_dn9_the_resend_answered_under_another_payer_id_of_the_group_is_its_own_item_and_reported_once(kind):
    got, r, staff = _carried_then_removed(kind, again=dict(payer="TESTCARE HEALTH", payer_id="TC002"))
    assert got == [("C001", "done", "charge_moved"), ("C002", "done", "charge_removed")], got
    assert (r["gap_n"], r["held_n"], r["held_cents"]) == (0, 1, 9000)
    assert staff == (1, 9000)


@pytest.mark.parametrize("send_payer, listed", [("TESTCARE HEALTH", False), ("TESTCARE", True)],
                         ids=["sends_list_the_service_for_the_payer", "sends_name_the_payer_otherwise"])
def test_rv3_tb12_a_takeback_is_read_against_the_payment_under_its_own_claim_id_first(kind, send_payer, listed):
    c = kind.conn
    send(c, "K1", TBB + "C001", "2026-03-05", "1", payer=send_payer, svc=TB_SVC)
    _paid(c, "2026-03-10", TBB + "C001", 90)
    send(c, "K2", TBB + "C002", "2026-03-25", "1", payer=send_payer, svc=TB_SVC)
    _paid(c, "2026-04-01", TBB + "C002", 90)
    send(c, "K3", TBB + "C002", "2026-04-05", "8", payer=send_payer, svc=TB_SVC)
    _taken(c, "2026-04-20", TBB + "C002", 90)
    _taken(c, "2026-05-01", TBB + "C001", 90)
    items, r = _takebacks(kind)
    if listed:
        assert items == [("TAKEBACK", "work_now")]
        assert (r["gap_n"], r["listed_n"], r["listed_cents"], r.get("voided_n", 0)) == (0, 1, 9000, 0)
    else:
        assert items == []
        assert (r["gap_n"], r.get("voided_n", 0), r.get("voided_cents", 0)) == (0, 1, 9000)
