"""
Money on the table: the independent review's findings on how the weekly self-audit reads a line's holders
(selfcheck._item_index, selfcheck._line_entries), each pinned on the file store, the compact store and its image.

holdings-1 and holdings-3. A whole claim's denial (detection's CLAIM_DENIED_UNPAID, or the owner's enrollment question that
keeps its id) is one item for the claim that names no code. Its evidence lists the services it pursues ('unpaid': [code,
date] pairs; the owner's codes go under 'not_pursued'), as detection reads it (detect._service_keys,
archive_rules.listed_codes). The audit read it by its bill alone, so it held every denial, write-off and takeback of the
bill: another service of the bill, a code the owner never pursues, a payment taken back after the payer's denial. It now
holds the services its evidence lists (its whole bill only when the evidence lists none), and a takeback only when the
whole-claim denial came on or after the day of the payment the takeback took: the payer answered the service again since
that payment, and detection reads that answer as the work, never a takeback of its own (detect._taken_back_items).

Invented data only (the builders of tests/test_selfcheck.py, tests/test_audit_money_rules.py and
tests/test_audit_holdings.py).
"""
from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.test_audit_holdings import BILL, SVC, _lines, _listed_holders_of_gaps, _owner_rule  # noqa: E402
from tests.test_audit_money_rules import OTHER, _env, _paid_then_taken, _written_off, audit, kind, usual  # noqa: E402,F401
from tests.test_selfcheck import add_item, remit  # noqa: E402

TB_BILL, TB_SVC = "ZZ00T0601", "2026-03-02"
TB_KEY = f"{TB_BILL}|{TB_SVC}|99213"


def _whole(c, fid: str, pcn: str, svc: str, answered: str, unpaid: list | None, codes: list | None = None, **kw) -> None:
    """Detection's item for a claim the payer denied as a whole: it names the claim and no code; its evidence lists the
    services it pursues ('unpaid': [code, date]), its codes, and the owner's codes it left out ('not_pursued')."""
    ev, left = kw.pop("evidence", None), kw.pop("not_pursued", None)
    if ev is None:
        ev = {"codes": codes if codes is not None else sorted({p[0] for p in unpaid or []}), "claim_charge_cents": 15000}
        if unpaid is not None:
            ev["unpaid"] = unpaid
            ev["not_pursued_alone"] = []
        if left:
            ev["not_pursued"] = left
    add_item(c, fid, signal=kw.pop("signal", "CLAIM_DENIED_UNPAID"), patient_control_number=pcn, service_date=svc,
             procedure_code=None, payment_date=answered, shortfall_cents=15000, expected_cents=15000,
             evidence=ev if isinstance(ev, str) else json.dumps(ev), **kw)


def _usual_11102(c) -> None:
    usual(c, code="11102", paid=110, charge=200, start=520)


# ================================================================================== holdings-1: the services a whole claim lists
def test_a_whole_claim_item_never_holds_a_takeback_of_a_service_it_does_not_list(kind):
    """Bill 601's 99213: $90 paid on Mar 10 and taken back on May 1, with no TAKEBACK item. The bill's claim C002 for 11102
    alone was denied as a whole on May 20, and its item (listing 11102) is in Work now. The item holds its 11102; the 99213
    takeback is money no item works: a $90 gap with no item, never listed under the 11102 item."""
    c = kind.conn
    usual(c)
    _usual_11102(c)
    _paid_then_taken(c, n=601)
    remit(c, "2026-05-20", TB_BILL + "C002", [("11102", 200, 0, [("CO", "197", 200)], TB_SVC)], status="4")
    _whole(c, "F-cdu-11102", TB_BILL + "C002", TB_SVC, "2026-05-20", [["11102", TB_SVC]])
    kind.reopen()
    a = audit(kind.conn, "2026-06-01")
    lines = _lines(kind.conn)
    assert lines["gap"] == [(TB_KEY, "taken_back_in_window", 9000, None)], lines
    assert lines["listed"] == [(f"{TB_BILL}|{TB_SVC}|11102", "denial_in_window", 11000, "F-cdu-11102")], lines
    assert a["gaps_by_holding"] == [{"held_as": "no_item", "n": 1, "cents": 9000}]
    assert not _listed_holders_of_gaps(kind.conn)


def test_a_whole_claim_item_never_holds_the_write_off_of_a_service_it_does_not_list(kind):
    """Bill 501: EMA's posting rule wrote off the 99213's denial ($90 usual, still appealable). The bill's claim C002 for
    11102 alone was denied as a whole, its item in Work now: the 99213 write-off is a gap with no item."""
    c = kind.conn
    usual(c)
    _usual_11102(c)
    _written_off(c, 501, SVC, "2026-10-01", code="197", cls="auth", group="Testcare Health", payer="TESTCARE HEALTH")
    remit(c, "2026-10-01", BILL + "C002", [("11102", 200, 0, [("CO", "197", 200)], SVC)], status="4")
    _whole(c, "F-cdu-11102", BILL + "C002", SVC, "2026-10-01", [["11102", SVC]])
    kind.reopen()
    a = audit(kind.conn)
    lines = _lines(kind.conn)
    assert lines["gap"] == [(f"{BILL}|{SVC}|99213", "auto_written_off_appealable", 9000, None)], lines
    assert lines["listed"] == [(f"{BILL}|{SVC}|11102", "denial_in_window", 11000, "F-cdu-11102")], lines
    assert a["gaps_by_holding"] == [{"held_as": "no_item", "n": 1, "cents": 9000}]


@pytest.mark.parametrize("pair_date", [SVC, None])
def test_a_whole_claim_item_holds_a_denial_of_another_date_only_when_it_lists_that_date(kind, pair_date):
    """The same code on two dates of one bill: the item that lists Sep 20 (on its pair, or as its own date for a pair with
    none) holds that day's denial, never Sep 21's."""
    c = kind.conn
    usual(c)
    remit(c, "2026-10-01", BILL + "C001", [("99213", 150, 0, [("CO", "197", 150)], SVC)], status="4")
    remit(c, "2026-10-01", BILL + "C002", [("99213", 150, 0, [("CO", "197", 150)], "2026-09-21")], status="4")
    _whole(c, "F-cdu-0920", BILL + "C001", SVC, "2026-10-01", [["99213", pair_date]])
    kind.reopen()
    audit(kind.conn)
    lines = _lines(kind.conn)
    assert lines["listed"] == [(f"{BILL}|{SVC}|99213", "denial_in_window", 9000, "F-cdu-0920")], lines
    assert lines["gap"] == [(f"{BILL}|2026-09-21|99213", "denial_in_window", 9000, None)], lines


@pytest.mark.parametrize("unpaid,codes,held", [
    ([["99213", None]], ["99213"], True),           # a pair with no date: the item's own date (detect._service_keys)
    (None, ["99213"], True),                         # no 'unpaid' (an item saved before it): its codes on its date
    (None, ["11102"], False),
    ([], [], True),                                  # a claim with no service lines lists none: its whole bill, as before
    ([["11102", SVC]], ["99213"], False),            # the pairs say which services; 'codes' only when there are none
])
def test_a_whole_claim_item_reads_its_services_as_detection_does(kind, unpaid, codes, held):
    c = kind.conn
    usual(c)
    remit(c, "2026-10-01", BILL + "C001", [("99213", 150, 0, [("CO", "197", 150)], SVC)], status="4")
    _whole(c, "F-cdu-501", BILL + "C001", SVC, "2026-10-01", unpaid, codes=codes)
    kind.reopen()
    audit(kind.conn)
    lines = _lines(kind.conn)
    got = (lines["listed"] if held else lines["gap"])
    assert got == [(f"{BILL}|{SVC}|99213", "denial_in_window", 9000, "F-cdu-501" if held else None)], lines


@pytest.mark.parametrize("evidence", ["not json", '"a string"', '{"unpaid": "99213", "codes": 7}', '{"unpaid": [null, [7, 8], []]}'])
def test_a_whole_claim_item_whose_services_cannot_be_read_holds_its_bill_and_never_fails(kind, evidence, monkeypatch):
    """Evidence that names no service it pursues (unreadable, or of another shape) leaves the item holding its whole bill,
    as it did before: the audit never fails on it, and evidence that is not JSON is logged."""
    from remitwatch import selfcheck as sc
    seen = []
    real = sc._caught
    monkeypatch.setattr(sc, "_caught", lambda exc, step, inputs=None: (seen.append(step), real(exc, step, inputs)))
    c = kind.conn
    usual(c)
    remit(c, "2026-10-01", BILL + "C001", [("99213", 150, 0, [("CO", "197", 150)], SVC)], status="4")
    _whole(c, "F-cdu-501", BILL + "C001", SVC, "2026-10-01", None, evidence=evidence)
    kind.reopen()
    audit(kind.conn)
    assert _lines(kind.conn)["listed"] == [(f"{BILL}|{SVC}|99213", "denial_in_window", 9000, "F-cdu-501")]
    assert seen.count("audit_whole_lines") == (1 if evidence == "not json" else 0), seen


def test_a_whole_claim_item_with_no_date_holds_the_codes_it_lists_on_any_date_of_its_bill(kind):
    """An item whose claim and pairs carry no date of service (an undated claim) holds its codes on the bill, whatever the
    date: never another code of the bill."""
    c = kind.conn
    usual(c)
    _usual_11102(c)
    remit(c, "2026-10-01", BILL + "C001", [("99213", 150, 0, [("CO", "197", 150)], SVC)], status="4")
    remit(c, "2026-10-01", BILL + "C002", [("11102", 200, 0, [("CO", "197", 200)], SVC)], status="4")
    _whole(c, "F-cdu-501", BILL + "C001", None, "2026-10-01", [["99213", None]])
    kind.reopen()
    audit(kind.conn)
    lines = _lines(kind.conn)
    assert lines["listed"] == [(f"{BILL}|{SVC}|99213", "denial_in_window", 9000, "F-cdu-501")], lines
    assert lines["gap"] == [(f"{BILL}|{SVC}|11102", "denial_in_window", 11000, None)], lines


def test_the_owners_enrollment_question_on_a_whole_claim_holds_the_services_it_lists(kind):
    """The owner's enrollment question keeps the whole claim's item, its id and its evidence (stakes.after_rules): it holds
    the services that evidence lists, and not the bill's other ones."""
    c = kind.conn
    usual(c)
    _usual_11102(c)
    remit(c, "2026-10-01", BILL + "C001", [("99213", 150, 0, [("CO", "208", 150)], SVC)], status="4")
    remit(c, "2026-10-01", BILL + "C002", [("11102", 200, 0, [("CO", "197", 200)], SVC)], status="4")
    _whole(c, "F-enr-501", BILL + "C001", SVC, "2026-10-01", [["99213", SVC]], signal="DENIED_ENROLLMENT")
    kind.reopen()
    audit(kind.conn)
    lines = _lines(kind.conn)
    assert lines["listed"] == [(f"{BILL}|{SVC}|99213", "denial_in_window", 9000, "F-enr-501")], lines
    assert lines["gap"] == [(f"{BILL}|{SVC}|11102", "denial_in_window", 11000, None)], lines


# ================================================================================== holdings-1: a takeback after the claim's denial
@pytest.mark.parametrize("stale", [0, 1])
def test_a_takeback_of_a_payment_after_a_whole_claim_item_a_person_marked_paid_is_a_gap(kind, stale):
    """Bill 601's claim was denied as a whole on Feb 20, paid on appeal on Mar 10, and a person marked the item Paid. The
    payer took the payment back on May 1, and there is no TAKEBACK item. The item's denial came before the payment it
    took back, so it is not that takeback's work (detection lists a takeback the service was not answered again since):
    a $90 gap with no item, never a person's decision, whether the rules still raise the item or not."""
    c = kind.conn
    usual(c)
    remit(c, "2026-02-20", TB_BILL + "C001", [("99213", 150, 0, [("CO", "197", 150)], "2026-02-02")], status="4")
    _paid_then_taken(c, n=601, svc="2026-02-02")
    _whole(c, "F-cdu-paid", TB_BILL + "C001", "2026-02-02", "2026-02-20", [["99213", "2026-02-02"]], status="resolved",
           work_state="done", stale=stale, status_changed_at="2026-03-12T15:00:00+00:00")
    kind.reopen()
    a = audit(kind.conn, "2026-06-01")
    lines = _lines(kind.conn)
    assert lines["gap"] == [(f"{TB_BILL}|2026-02-02|99213", "taken_back_in_window", 9000, None)] and not lines["held"], lines
    assert (a["coverage"]["missed"], a["coverage"]["held_by_reason"]) == (1, 0)
    assert a["gaps_by_holding"] == [{"held_as": "no_item", "n": 1, "cents": 9000}]


@pytest.mark.parametrize("answered,payer,held", [
    ("2026-05-01", None, True),             # the payer took the payment back and denied the claim the same day
    ("2026-05-20", None, True),             # denied it after the takeback
    ("2026-04-30", None, True),             # denied it after the payment, the day before taking the payment back
    ("2026-03-10", None, True),             # the day of the payment, on another claim of the bill
    ("2026-03-09", None, False),            # the day before the payment: not that takeback's work
    ("2026-05-20", OTHER, True),            # another payer denied it as primary since (detection's reading: that is the work)
])
def test_a_whole_claim_item_holds_a_takeback_only_when_its_denial_came_after_the_payment_taken_back(kind, answered, payer,
                                                                                                    held):
    """Bill 601's 99213: $90 paid on Mar 10 (claim C001), taken back on May 1. The bill's claim C002 was denied as a whole,
    its item listing the 99213, and there is no TAKEBACK item. Detection reads a service the payer answered again since the
    payment as that answer's work, never a takeback of its own (detect._taken_back_items): the whole claim's item holds
    the takeback when its denial came on or after the day of the payment, even before the money was taken back. A denial
    that came before the payment is not that takeback's work: a gap with no item."""
    c = kind.conn
    usual(c)
    _paid_then_taken(c, n=601)
    remit(c, answered, TB_BILL + "C002", [("99213", 150, 0, [("CO", "197", 150)], TB_SVC)], status="4", **(payer or {}))
    _whole(c, "F-cdu-601", TB_BILL + "C002", TB_SVC, answered, [["99213", TB_SVC]])
    kind.reopen()
    a = audit(kind.conn, "2026-06-01")
    lines = _lines(kind.conn)
    if held:
        assert lines["listed"] == [(TB_KEY, "taken_back_in_window", 9000, "F-cdu-601")] and not lines["gap"], lines
    else:
        assert lines["gap"] == [(TB_KEY, "taken_back_in_window", 9000, None)] and not lines["listed"], lines
    assert not _listed_holders_of_gaps(kind.conn)
    assert not [h for h in a["gaps_by_holding"] if h["held_as"] in ("work_now", "waiting")]


def test_a_takeback_the_payer_finished_after_the_claims_denial_is_held_by_that_denial(kind):
    """Paid $90 on Mar 10; the payer took back $50 on May 1, denied the claim as a whole on May 20, then took the other $40
    on Jun 10. Both takebacks took the Mar 10 payment, and the denial came after it: detection reads the denial as the
    work for the whole takeback (one item per payment taken back, answered again since), so its item holds the line."""
    c = kind.conn
    usual(c)
    remit(c, "2026-03-10", TB_BILL + "C001", [("99213", 150, 90, [("CO", "45", 60)], TB_SVC)])
    remit(c, "2026-05-01", TB_BILL + "C001", [("99213", 0, -50, [], TB_SVC)], status="22")
    remit(c, "2026-05-20", TB_BILL + "C002", [("99213", 150, 0, [("CO", "197", 150)], TB_SVC)], status="4")
    remit(c, "2026-06-10", TB_BILL + "C001", [("99213", 0, -40, [], TB_SVC)], status="22")
    _whole(c, "F-cdu-601", TB_BILL + "C002", TB_SVC, "2026-05-20", [["99213", TB_SVC]])
    kind.reopen()
    audit(kind.conn, "2026-07-01")
    lines = _lines(kind.conn)
    assert lines["listed"] == [(TB_KEY, "taken_back_in_window", 9000, "F-cdu-601")] and not lines["gap"], lines


@pytest.mark.parametrize("denied", ["2026-05-20", "2026-06-01"])
def test_a_takeback_of_a_payment_made_after_the_claims_denial_is_a_gap(kind, denied):
    """Paid $90 on Mar 10 and taken back on May 1; the claim denied as a whole (C002); paid again on Jun 1 and that payment
    taken back too on Jul 1. The newest takeback took the Jun 1 payment: a denial that came before it (May 20) is not its
    work, and the line is a gap; one on the day of that payment holds it."""
    c = kind.conn
    usual(c)
    _paid_then_taken(c, n=601)
    remit(c, denied, TB_BILL + "C002", [("99213", 150, 0, [("CO", "197", 150)], TB_SVC)], status="4")
    remit(c, "2026-06-01", TB_BILL + "C001", [("99213", 150, 90, [("CO", "45", 60)], TB_SVC)])
    remit(c, "2026-07-01", TB_BILL + "C001", [("99213", -150, -90, [("CO", "45", -60)], TB_SVC)], status="22")
    _whole(c, "F-cdu-601", TB_BILL + "C002", TB_SVC, denied, [["99213", TB_SVC]])
    kind.reopen()
    audit(kind.conn, "2026-07-15")
    lines = _lines(kind.conn)
    if denied == "2026-05-20":
        assert lines["gap"] == [(TB_KEY, "taken_back_in_window", 9000, None)] and not lines["listed"], lines
    else:
        assert lines["listed"] == [(TB_KEY, "taken_back_in_window", 9000, "F-cdu-601")] and not lines["gap"], lines


def test_a_takeback_paid_again_in_part_is_held_by_a_denial_since_the_payment_taken_back(kind):
    """Paid $90 on Mar 10, taken back on May 1; the claim denied as a whole on May 20 (C002); the payer then paid $30 on
    Jun 1, less than half: $60 still taken. The payment taken back is Mar 10's, never the later one: the denial came after
    it and holds the line."""
    c = kind.conn
    usual(c)
    _paid_then_taken(c, n=601)
    remit(c, "2026-05-20", TB_BILL + "C002", [("99213", 150, 0, [("CO", "197", 150)], TB_SVC)], status="4")
    remit(c, "2026-06-01", TB_BILL + "C001", [("99213", 150, 30, [("CO", "45", 120)], TB_SVC)])
    _whole(c, "F-cdu-601", TB_BILL + "C002", TB_SVC, "2026-05-20", [["99213", TB_SVC]])
    kind.reopen()
    audit(kind.conn, "2026-07-01")
    lines = _lines(kind.conn)
    assert lines["listed"] == [(TB_KEY, "taken_back_in_window", 6000, "F-cdu-601")] and not lines["gap"], lines


@pytest.mark.parametrize("status", ["1", "2"])
def test_the_payment_taken_back_is_the_one_before_the_takeback_whatever_its_turn(kind, status):
    """Paid $90 on Mar 10 (as primary, or as a second payer: status 2), the claim denied as a whole on Apr 30 (C002), and on
    May 1 the payer took the Mar 10 payment back and paid $20 on another claim (C003): that new payment is its answer, never
    the payment it took back. The denial came after the Mar 10 payment and holds the $70 still taken."""
    c = kind.conn
    usual(c)
    remit(c, "2026-03-10", TB_BILL + "C001", [("99213", 150, 90, [("CO", "45", 60)], TB_SVC)], status=status)
    remit(c, "2026-04-30", TB_BILL + "C002", [("99213", 150, 0, [("CO", "197", 150)], TB_SVC)], status="4")
    remit(c, "2026-05-01", TB_BILL + "C001", [("99213", -150, -90, [("CO", "45", -60)], TB_SVC)], status="22")
    remit(c, "2026-05-01", TB_BILL + "C003", [("99213", 150, 20, [("CO", "45", 130)], TB_SVC)])
    _whole(c, "F-cdu-601", TB_BILL + "C002", TB_SVC, "2026-04-30", [["99213", TB_SVC]])
    kind.reopen()
    audit(kind.conn, "2026-06-01")
    lines = _lines(kind.conn)
    assert lines["listed"] == [(TB_KEY, "taken_back_in_window", 7000, "F-cdu-601")] and not lines["gap"], lines


@pytest.mark.parametrize("taken_on,paid_on,answered,held", [
    ("2026-05-01", "2026-03-10", "2026-04-30", True),     # its denial came after the payment the takeback took
    ("2026-05-01", "2026-03-10", "2026-03-09", False),
    ("2026-05-01", None, "2026-04-30", False),            # no payment on file: from the takeback's own day
    ("2026-05-01", None, "2026-05-01", True),
    ("2026-05-01", "2026-06-01", "2026-05-20", True),     # a payment day after the takeback: never later than the takeback
    (None, "2026-03-10", "2026-05-20", False),            # a takeback of no known day: nothing shows the denial came after
])
def test_a_whole_claim_item_reads_the_payment_a_takeback_took_from_its_line(kind, taken_on, paid_on, answered, held):
    """The takeback's line says the day of the newest takeback ('taken_on') and of the payment it took back ('paid_on': the
    newest payment on or before it, _cov_takebacks). The whole claim's denial holds the line from the payment's day; with
    no payment on file, from the takeback's own day; with no day of the takeback, never."""
    from remitwatch import selfcheck as sc
    c = kind.conn
    _whole(c, "F-601", TB_BILL + "C002", TB_SVC, answered, [["99213", TB_SVC]])
    kind.reopen()
    idx = sc._item_index(kind.conn)
    line = {"key": TB_KEY, "category": "taken_back_in_window", "taken_on": taken_on, "paid_on": paid_on}
    assert [e[0] for e in sc._line_entries(idx, line)] == (["F-601"] if held else [])


def test_a_takeback_across_the_year_end_is_held_by_a_denial_of_the_new_year(kind):
    """Taken back on Dec 31, 2025 and the claim denied as a whole on Jan 2, 2026: the denial came after the takeback."""
    c = kind.conn
    usual(c)
    remit(c, "2025-12-01", TB_BILL + "C001", [("99213", 150, 90, [("CO", "45", 60)], "2025-11-20")])
    remit(c, "2025-12-31", TB_BILL + "C001", [("99213", -150, -90, [("CO", "45", -60)], "2025-11-20")], status="22")
    remit(c, "2026-01-02", TB_BILL + "C002", [("99213", 150, 0, [("CO", "197", 150)], "2025-11-20")], status="4")
    _whole(c, "F-cdu-601", TB_BILL + "C002", "2025-11-20", "2026-01-02", [["99213", "2025-11-20"]])
    kind.reopen()
    audit(kind.conn, "2026-02-01")
    assert _lines(kind.conn)["listed"] == [(f"{TB_BILL}|2025-11-20|99213", "taken_back_in_window", 9000, "F-cdu-601")]


# ================================================================================== holdings-3: a code the owner never pursues
def test_a_code_the_owner_never_pursues_left_out_of_a_whole_claim_item_is_held_by_the_owners_decision(kind):
    """Bill 501's 99213 ($90 usual) and 77600 ($120 usual) were denied as a whole on Oct 1. The owner's rule for every payer
    never pursues 77600: detection's item lists the 99213 alone and records the 77600 under not_pursued, in Work now. The
    99213 is on the list under that item; the 77600 is held by the owner's decision, never counted as worked on a list."""
    c = kind.conn
    usual(c)
    usual(c, code="77600", paid=120, charge=300, start=700)
    remit(c, "2026-10-01", BILL + "C001", [("99213", 150, 0, [("CO", "197", 150)], SVC), ("77600", 300, 0, [("CO", "197", 300)], SVC)],
          status="4")
    _owner_rule(c)
    _whole(c, "F-cdu-501", BILL + "C001", SVC, "2026-10-01", [["99213", SVC]],
           not_pursued={"codes": ["77600"], "cents": 12000, "lines": [["77600", SVC, 12000]]})
    kind.reopen()
    a = audit(kind.conn)
    lines = _lines(kind.conn)
    assert lines["listed"] == [(f"{BILL}|{SVC}|99213", "denial_in_window", 9000, "F-cdu-501")], lines
    assert lines["held"] == [(f"{BILL}|{SVC}|77600", "denial_in_window", 12000, None)] and not lines["gap"], lines
    assert (a["coverage"]["listed"], a["coverage"]["held_by_reason"], a["coverage"]["missed"]) == (1, 1, 0)
