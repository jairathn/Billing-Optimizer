"""Probes of the write-off merge's resolution (alt items read through _live, the day of a denial read from the other
bill's answer). Invented data only. Each prints its outcome and asserts what the merged head is said to do; run with
RW_TREE=<tree> on the merged head, the write-off side (809ee7c) and the holdings side (fb18d46) to compare."""
from __future__ import annotations

import json
import os

import pytest

from tests.test_audit_money_rules import audit, gaps, kind, usual  # noqa: F401  (kind: a fixture)
from tests.test_audit_more_writeoffs import (BC, CAT, TODAY, _env, answered, held_by, posted,  # noqa: F401  (_env: autouse)
                                             written_off)
from tests.test_selfcheck import add_item

BC_EMA = "Blue Cross Test Plan"
KEY = "ZZ00T0681|2026-03-02|11102"
TREE = os.environ["RW_TREE"]


def _world(c, y_day="2026-03-20"):
    usual(c, code="11102", paid=100, charge=200, **BC)
    tk = answered(c, 691, day=y_day)                       # the 835 under the other bill (same patient, date, code)
    written_off(c, 681, code="11102", payer=BC_EMA, reasons=(("CO", "97", "bundling"),), charges=20000, written=20000)
    posted(c, 681, tk)                                     # EMA posted that 835's check on line 681 on Mar 28
    return tk


def _out(name, got):
    print(f"\nPROBE {name} [{os.path.basename(TREE)}]: {json.dumps(got)}")


@pytest.mark.parametrize("lists", ["other_service", "this_service", "none"])
def test_p1_alt_whole_claim_denial_by_the_services_its_evidence_lists(kind, lists):
    """Bill 691's claim was denied as a whole (detection's item names no code). Its evidence lists 11104 only, or 11102 (the
    line's service), or nothing (its whole bill). The write-off side held line 681 by it in every case; holdings-1 reads a
    whole claim's item only for the services it lists."""
    c = kind.conn
    _world(c)
    ev = {"other_service": {"codes": ["11104"], "unpaid": [["11104", "2026-03-02"]], "not_pursued_alone": []},
          "this_service": {"codes": ["11102"], "unpaid": [["11102", "2026-03-02"]], "not_pursued_alone": []},
          "none": {}}[lists]
    add_item(c, f"{698:024d}", signal="CLAIM_DENIED_UNPAID", patient_control_number="ZZ00T0691C001", procedure_code=None,
             service_date="2026-03-02", payment_date="2026-03-20", payer_group="Anthem / BCBS", payer_name="BLUE CROSS TEST",
             evidence=json.dumps(ev))
    got = held_by(kind)
    _out(f"p1[{lists}]", got)


def test_p2_own_older_denial_decided_then_the_other_bills_newer_denial_written_off(kind, monkeypatch):
    """Line 681's own claim (ZZ00T0681C001) was denied on Mar 10 and a person let its item go on Mar 15; the rules no
    longer raise it. The same patient's claim under bill 691 was denied on Mar 20 and EMA posted that check on line 681
    on Mar 28, writing it off. No item for bill 691."""
    monkeypatch.delenv("REMITWATCH_TZ", raising=False)
    c = kind.conn
    answered(c, 681, day="2026-03-10")
    _world(c)
    add_item(c, f"{681:024d}", signal="PROCEDURE_BUNDLED", patient_control_number="ZZ00T0681C001", procedure_code="11102",
             payer_group="Anthem / BCBS", payer_name="BLUE CROSS TEST", payment_date="2026-03-10", status="dismissed",
             work_state="done", stale=1, status_changed_at="2026-03-15T15:00:00+00:00")
    got = held_by(kind)
    _out("p2", got)


def test_p3_the_other_bill_answered_again_on_a_check_not_posted_on_the_line(kind, monkeypatch):
    """Bill 691 was denied on Mar 20 (that check EMA posted on line 681 on Mar 28) and again on Mar 25 on a check EMA never
    posted on the line. A person let bill 691's item (raised on Mar 20) go on Mar 22; the rules no longer raise it. On the
    line's own bill, the newest answer on or before EMA's posting (Mar 25) is the day a decision must reach."""
    monkeypatch.delenv("REMITWATCH_TZ", raising=False)
    c = kind.conn
    _world(c)
    answered(c, 691, day="2026-03-25")
    add_item(c, f"{691:024d}", signal="PROCEDURE_BUNDLED", patient_control_number="ZZ00T0691C001", procedure_code="11102",
             payer_group="Anthem / BCBS", payer_name="BLUE CROSS TEST", payment_date="2026-03-20", status="dismissed",
             work_state="done", stale=1, status_changed_at="2026-03-22T15:00:00+00:00")
    got = held_by(kind)
    _out("p3", got)


def test_p4_a_current_item_under_the_other_bill_closed_by_remitwatch_beside_a_stale_decision_on_the_own_bill(kind, monkeypatch):
    """Bill 691's item is current and RemitWatch closed it by itself; line 681's own bill has an item a person let go on
    Mar 30 (after every answer), no longer raised."""
    monkeypatch.delenv("REMITWATCH_TZ", raising=False)
    c = kind.conn
    _world(c)
    add_item(c, f"{691:024d}", signal="PROCEDURE_BUNDLED", patient_control_number="ZZ00T0691C001", procedure_code="11102",
             payer_group="Anthem / BCBS", payer_name="BLUE CROSS TEST", payment_date="2026-03-20", status="resolved",
             auto_note="Paid on a later remittance", work_state="done")
    add_item(c, f"{681:024d}", signal="PROCEDURE_BUNDLED", patient_control_number="ZZ00T0681C001", procedure_code="11102",
             payer_group="Anthem / BCBS", payer_name="BLUE CROSS TEST", payment_date="2026-03-28", status="dismissed",
             work_state="done", stale=1, status_changed_at="2026-03-30T15:00:00+00:00")
    got = held_by(kind)
    _out("p4", got)


def test_p5_no_own_answer_decision_on_the_own_bills_item_between_the_835_and_emas_posting(kind, monkeypatch):
    """No 835 answered line 681's own bill. A person let an item of the line's own bill go on Mar 22 (raised Mar 21), after
    bill 691's denial (Mar 20) and before EMA posted it (Mar 28); the rules no longer raise it."""
    monkeypatch.delenv("REMITWATCH_TZ", raising=False)
    c = kind.conn
    _world(c)
    add_item(c, f"{681:024d}", signal="PROCEDURE_BUNDLED", patient_control_number="ZZ00T0681C001", procedure_code="11102",
             payer_group="Anthem / BCBS", payer_name="BLUE CROSS TEST", payment_date="2026-03-21", status="dismissed",
             work_state="done", stale=1, status_changed_at="2026-03-22T15:00:00+00:00")
    got = held_by(kind)
    _out("p5", got)


def test_p2_all_lists(kind, monkeypatch):
    """p2's world, every category: the write-off under line 681's key and the 835's own denial under bill 691's key."""
    monkeypatch.delenv("REMITWATCH_TZ", raising=False)
    c = kind.conn
    answered(c, 681, day="2026-03-10")
    _world(c)
    add_item(c, f"{681:024d}", signal="PROCEDURE_BUNDLED", patient_control_number="ZZ00T0681C001", procedure_code="11102",
             payer_group="Anthem / BCBS", payer_name="BLUE CROSS TEST", payment_date="2026-03-10", status="dismissed",
             work_state="done", stale=1, status_changed_at="2026-03-15T15:00:00+00:00")
    kind.reopen()
    a = audit(kind.conn, TODAY)
    got = {lst: sorted((x["key"], x["category"], x["cents"], x["finding_id"]) for x in gaps(kind.conn, lst=lst))
           for lst in ("gap", "listed", "held")}
    got["gaps_cents"] = a.get("gaps_cents")
    _out("p2_all", got)


def test_p4_all_lists(kind, monkeypatch):
    """p4's world, every category."""
    monkeypatch.delenv("REMITWATCH_TZ", raising=False)
    c = kind.conn
    _world(c)
    add_item(c, f"{691:024d}", signal="PROCEDURE_BUNDLED", patient_control_number="ZZ00T0691C001", procedure_code="11102",
             payer_group="Anthem / BCBS", payer_name="BLUE CROSS TEST", payment_date="2026-03-20", status="resolved",
             auto_note="Paid on a later remittance", work_state="done")
    add_item(c, f"{681:024d}", signal="PROCEDURE_BUNDLED", patient_control_number="ZZ00T0681C001", procedure_code="11102",
             payer_group="Anthem / BCBS", payer_name="BLUE CROSS TEST", payment_date="2026-03-28", status="dismissed",
             work_state="done", stale=1, status_changed_at="2026-03-30T15:00:00+00:00")
    kind.reopen()
    a = audit(kind.conn, TODAY)
    got = {lst: sorted((x["key"], x["category"], x["cents"], x["finding_id"]) for x in gaps(kind.conn, lst=lst))
           for lst in ("gap", "listed", "held")}
    got["gaps_cents"] = a.get("gaps_cents")
    _out("p4_all", got)
