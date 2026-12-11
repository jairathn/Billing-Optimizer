"""Third review probes (invented data only; never committed). DN9: does _carried_answer read the payer as detection folds
the resend's denial (run_claim_rules groups a bill's whole-claim denials by the remittance's payer id, else its name)?"""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.test_audit_money_rules import _env, kind  # noqa: E402,F401
from tests.test_audit_more_denials import _carried_then_removed  # noqa: E402


@pytest.mark.parametrize("again", [
    dict(payer="TESTCARE HEALTH", payer_id="TC001", cfi="16"),     # one payer id, the resend answered as its MA product
    dict(payer="TESTCARE HEALTH", payer_id="TC002"),               # one payer name and group, another payer id
], ids=["same_id_other_product", "same_group_other_id"])
def test_probe_dn9_payer_key(kind, again):
    got, r, staff = _carried_then_removed(kind, again=again)
    print("\nPROBE", again, got, (r["gap_n"], r["held_n"], r["held_cents"], r.get("voided_n", 0)), staff)
    assert False, (got, (r["gap_n"], r["held_n"], r["held_cents"], r.get("voided_n", 0)), staff)


OP = dict(payer="OTHERPLAN HEALTH", payer_id="OP001")


@pytest.mark.parametrize("runs", [("2026-04-01", "2026-11-22"), (None, "2026-11-22")], ids=["two_analyses", "one_analysis"])
def test_probe_dn9_line_other_payer(kind, runs):
    got, r, staff = _carried_then_removed(kind, "line", runs, again=OP)
    allf = [tuple(x) for x in kind.conn.execute("SELECT substr(patient_control_number, 10), signal, procedure_code, work_state, state_rule FROM findings WHERE patient_control_number LIKE 'ZZ00T0986%' ORDER BY 1")]
    print("\nPROBE", got, allf, (r["gap_n"], r["held_n"], r["held_cents"], r.get("voided_n", 0)), staff)
    assert False, (got, allf, (r["gap_n"], r["held_n"], r["held_cents"], r.get("voided_n", 0)), staff)


def _custom(kind, first_reason, again, status="4", runs=("2026-04-01", "2026-11-22"), dup=False):
    """C001: the visit's line denied with `first_reason` beside a paid biopsy (TESTCARE), C002 the visit sent again alone to
    `again`, answered on Oct 15 (status `status`), then the charge taken off in EMA."""
    from remitwatch import settled
    from remitwatch.detect import Detector
    from tests.test_audit_money_rules import audit, usual
    from tests.test_audit_more_denials import RA, TC, _ema, send
    from tests.test_selfcheck import remit
    c = kind.conn
    svc = "2026-03-02"
    usual(c)
    usual(c, code="11102", paid=100, charge=180, start=620)
    first = [("99213", 150, 0, first_reason, svc), ("11102", 180, 100, [("CO", "45", 80)], svc)]
    send(c, "K1", RA + "C001", "2026-03-05", "1", codes=("99213", "11102"), svc=svc)
    remit(c, "2026-03-20", RA + "C001", first, status="1", **TC)
    if runs[0]:
        Detector(kind.store, "d1", today=runs[0]).run()
        kind.reopen()
    c = kind.conn
    send(c, "K2", RA + "C002", "2026-10-01", "1", codes=("99213",), payer=again["payer"], svc=svc)
    remit(c, "2026-10-15", RA + "C002", [("99213", 150, 0, [("CO", "18" if dup else "16", 150)], svc)], status=status, **again)
    _ema(c, link=986, bill=RA, svc=svc, claim_id=RA + "C002", first_charge_posted="2026-03-05", last_posted="2026-10-20",
         as_of="2026-11-20", person=986001)
    c.execute("INSERT INTO ema_link_map (link, bill, claim_id, method, conflict, facility) VALUES (986, ?, ?, 'test', 0, 0)",
              (RA, RA + "C002"))
    c.commit()
    Detector(kind.store, "d2", today=runs[1]).run()
    kind.reopen()
    allf = [tuple(x) for x in kind.conn.execute("""SELECT substr(patient_control_number, 10), signal, procedure_code, work_state,
                                                   state_rule FROM findings WHERE patient_control_number LIKE ? AND COALESCE(stale, 0) = 0
                                                   ORDER BY 1, 3""", (RA + "%",))]
    staff = settled.staff_figure(kind.conn, runs[1])
    r = audit(kind.conn, runs[1])["rows"]["denials"]
    return allf, (r["gap_n"], r["held_n"], r["held_cents"], r.get("voided_n", 0)), (staff["items"], staff["cents"])


@pytest.mark.parametrize("who", ["same_payer", "other_payer"])
@pytest.mark.parametrize("reason", ["PR96", "CO16"])
def test_probe_dn9_line_reason(kind, who, reason):
    from tests.test_audit_more_denials import TC
    again = TC if who == "same_payer" else OP
    first_reason = [("PR", "96", 150)] if reason == "PR96" else [("CO", "16", 150)]
    got = _custom(kind, first_reason, again)
    print("\nPROBE", who, reason, got)
    assert False, got


@pytest.mark.parametrize("send_payer", ["TESTCARE HEALTH", "TESTCARE"])
def test_probe_tb12_two_payments_of_one_payer(kind, send_payer):
    """TESTCARE paid C001 $90 (Mar 10) and a duplicate C002 $90 (Apr 1); the practice voided C002 (Apr 5); TESTCARE took
    back C002's payment (Apr 20, answering the void) and then C001's too (May 1): C001 stands, so that takeback is real."""
    from tests.test_audit_more_denials import TBB, TB_SVC, _paid, _takebacks, _taken, send
    c = kind.conn
    send(c, "K1", TBB + "C001", "2026-03-05", "1", payer=send_payer, svc=TB_SVC)
    _paid(c, "2026-03-10", TBB + "C001", 90)
    send(c, "K2", TBB + "C002", "2026-03-25", "1", payer=send_payer, svc=TB_SVC)
    _paid(c, "2026-04-01", TBB + "C002", 90)
    send(c, "K3", TBB + "C002", "2026-04-05", "8", payer=send_payer, svc=TB_SVC)
    _taken(c, "2026-04-20", TBB + "C002", 90)
    _taken(c, "2026-05-01", TBB + "C001", 90)
    items, r = _takebacks(kind)
    got = (items, (r["gap_n"], r["listed_n"], r.get("listed_cents"), r.get("voided_n", 0), r.get("voided_cents", 0)))
    print("\nPROBE", send_payer, got)
    assert False, got


@pytest.mark.parametrize("first_carc, again_carc", [("22", "31"), ("16", "16"), ("27", "16")])
def test_probe_dn9_cob_line_then_other_payer(kind, first_carc, again_carc):
    """TESTCARE processed the claim (status 1) and denied its only line (CO-22: another payer is primary); the visit was
    sent to OTHERPLAN (C002), which denied the whole claim; a person then took the charge off in EMA."""
    from remitwatch import settled
    from remitwatch.detect import Detector
    from tests.test_audit_money_rules import audit, usual
    from tests.test_audit_more_denials import RA, TC, _ema, send
    from tests.test_selfcheck import remit
    c = kind.conn
    svc = "2026-03-02"
    usual(c)
    send(c, "K1", RA + "C001", "2026-03-05", "1", codes=("99213",), svc=svc)
    remit(c, "2026-03-20", RA + "C001", [("99213", 150, 0, [("CO", first_carc, 150)], svc)], status="1", **TC)
    Detector(kind.store, "d1", today="2026-04-01").run()
    kind.reopen()
    c = kind.conn
    send(c, "K2", RA + "C002", "2026-10-01", "1", codes=("99213",), payer=OP["payer"], svc=svc)
    remit(c, "2026-10-15", RA + "C002", [("99213", 150, 0, [("CO", again_carc, 150)], svc)], status="4", **OP)
    _ema(c, link=986, bill=RA, svc=svc, claim_id=RA + "C002", first_charge_posted="2026-03-05", last_posted="2026-10-20",
         as_of="2026-11-20", person=986001)
    c.execute("INSERT INTO ema_link_map (link, bill, claim_id, method, conflict, facility) VALUES (986, ?, ?, 'test', 0, 0)",
              (RA, RA + "C002"))
    c.commit()
    Detector(kind.store, "d2", today="2026-11-22").run()
    kind.reopen()
    allf = [tuple(x) for x in kind.conn.execute("""SELECT substr(patient_control_number, 10), signal, procedure_code, work_state,
                                                   state_rule, substr(state_basis, 1, 160) FROM findings WHERE patient_control_number LIKE ?
                                                   AND COALESCE(stale, 0) = 0 ORDER BY 1, 3""", (RA + "%",))]
    staff = settled.staff_figure(kind.conn, "2026-11-22")
    r = audit(kind.conn, "2026-11-22")["rows"]["denials"]
    got = (allf, (r["gap_n"], r["held_n"], r["held_cents"], r.get("voided_n", 0)), (staff["items"], staff["cents"]))
    print("\nPROBE", first_carc, again_carc, got)
    assert False, got


@pytest.mark.parametrize("again", [dict(payer="TESTCARE HEALTH", payer_id="TC001"),
                                   dict(payer="TESTCARE HEALTH", payer_id="TC001", cfi="16")], ids=["same_product", "other_product"])
def test_probe_dn3_window_same_id_other_product(kind, again):
    """No charge removal: C001's whole claim denied Mar 20 (listed Apr 1), C002 sent Oct 1 and denied Oct 15 under the same
    payer id (as its other product or not). Which item lists it, its state, its window; and the audit's row."""
    from remitwatch.detect import Detector
    from tests.test_audit_money_rules import audit, usual
    from tests.test_audit_more_denials import RA, TC, send
    from tests.test_selfcheck import remit
    c = kind.conn
    svc = "2026-03-02"
    usual(c)
    send(c, "K1", RA + "C001", "2026-03-05", "1", svc=svc)
    remit(c, "2026-03-20", RA + "C001", [("99213", 150, 0, [("CO", "16", 150)], svc)], status="4", **TC)
    Detector(kind.store, "d1", today="2026-04-01").run()
    kind.reopen()
    c = kind.conn
    send(c, "K2", RA + "C002", "2026-10-01", "1", svc=svc)
    remit(c, "2026-10-15", RA + "C002", [("99213", 150, 0, [("CO", "16", 150)], svc)], status="4", **again)
    Detector(kind.store, "d2", today="2026-11-22").run()
    kind.reopen()
    allf = [tuple(x) for x in kind.conn.execute("""SELECT substr(patient_control_number, 10), signal, work_state, state_rule, closes_on
                                                   FROM findings WHERE patient_control_number LIKE ? AND COALESCE(stale, 0) = 0
                                                   ORDER BY 1""", (RA + "%",))]
    r = audit(kind.conn, "2026-11-22")["rows"]["denials"]
    got = (allf, (r["gap_n"], r["gap_cents"], r["listed_n"], r.get("past_n")))
    print("\nPROBE", again, got)
    assert False, got
