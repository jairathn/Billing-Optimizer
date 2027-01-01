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

holdings-2. A person's decision on an item the rules no longer raise (stale) held every later line of any kind on its
service or bill: a takeback after a Paid, a line a new item of the same kind is about (detect.save: a new item is a new
matter, never the earlier Let go), a second payer never billed after a Let go of the first payer's denial, the denial or
the short payment a payer answered a claim with after a Let go of the claim's chase. It now holds only what it was about
(selfcheck.LINE_WORKS): a denial or EMA's write-off of one by a decision on a denial, a level denied or the owner's G2211
question; a takeback by one on the takeback or on the payer's denial, made on or after the takeback or on a denial since
the payment taken back; a short payment by one on the payer's rate or a level cut; a claim no payer answered by one on a
claim's item; the next payer's line by one on the next payer's item; a payment EMA never posted by one on the payment's
item. And never beside a current item of that work: detection raised it as a new matter, its state decides, and a gap
names it.

Invented data only (the builders of tests/test_selfcheck.py, tests/test_audit_money_rules.py and
tests/test_audit_holdings.py).
"""
from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.test_audit_holdings import (BILL, G2211_KEY, SHORT_BILL, SHORT_SVC, SVC, _claim_row, _ema_denied_item,  # noqa: E402
                                       _g2211_denied, _g2211_question, _g2211_written_off, _lines, _listed_holders_of_gaps,
                                       _owner_rule, _rate_item, _short_held, _short_paid)
from tests.test_audit_money_rules import (AFTER, OTHER, SVC2, _env, _paid_then_taken, _partial,  # noqa: E402,F401
                                          _second_payer_world, _written_off, audit, gaps, kind, usual)
from tests.limits import confirm_filing  # noqa: E402
from tests.test_selfcheck import add_item, ema_line, payment, remit  # noqa: E402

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


# the row a whole claim's denial that holds the money counts it in: the denials row when the payer that took the payment
# back denied the service since that payment (TB10, takebacks' rule merged in release 2: the denial is the money, held by
# the same item), else the takebacks row (another payer's denial, one on the day of the payment, or before it)
@pytest.mark.parametrize("answered,payer,held,row", [
    ("2026-05-01", None, True, "denial_in_window"),         # the payer took the payment back and denied the claim the same day
    ("2026-05-20", None, True, "denial_in_window"),         # denied it after the takeback
    ("2026-04-30", None, True, "denial_in_window"),         # denied it after the payment, the day before taking it back
    ("2026-03-10", None, True, "taken_back_in_window"),     # the day of the payment, on another claim of the bill
    ("2026-03-09", None, False, "taken_back_in_window"),    # the day before the payment: not that takeback's work
    ("2026-05-20", OTHER, True, "taken_back_in_window"),    # another payer denied it as primary since (detection's reading:
                                                            # that is the work)
])
def test_a_whole_claim_item_holds_a_takeback_only_when_its_denial_came_after_the_payment_taken_back(kind, answered, payer,
                                                                                                    held, row):
    """Bill 601's 99213: $90 paid on Mar 10 (claim C001), taken back on May 1. The bill's claim C002 was denied as a whole,
    its item listing the 99213, and there is no TAKEBACK item. Detection reads a service the payer answered again since the
    payment as that answer's work, never a takeback of its own (detect._taken_back_items): the whole claim's item holds
    the takeback when its denial came on or after the day of the payment, even before the money was taken back. A denial
    that came before the payment is not that takeback's work: a gap with no item. When the payer that took the payment
    back is the one that denied the service since the payment, the money is that denial's line (TB10), in the denials
    row, held by the same item."""
    c = kind.conn
    usual(c)
    _paid_then_taken(c, n=601)
    remit(c, answered, TB_BILL + "C002", [("99213", 150, 0, [("CO", "197", 150)], TB_SVC)], status="4", **(payer or {}))
    _whole(c, "F-cdu-601", TB_BILL + "C002", TB_SVC, answered, [["99213", TB_SVC]])
    kind.reopen()
    a = audit(kind.conn, "2026-06-01")
    lines = _lines(kind.conn)
    if held:
        assert lines["listed"] == [(TB_KEY, row, 9000, "F-cdu-601")] and not lines["gap"], lines
    else:
        assert lines["gap"] == [(TB_KEY, row, 9000, None)] and not lines["listed"], lines
    assert not _listed_holders_of_gaps(kind.conn)
    assert not [h for h in a["gaps_by_holding"] if h["held_as"] in ("work_now", "waiting")]


def test_a_takeback_the_payer_finished_after_the_claims_denial_is_held_by_that_denial(kind):
    """Paid $90 on Mar 10; the payer took back $50 on May 1, denied the claim as a whole on May 20, then took the other $40
    on Jun 10. Both takebacks took the Mar 10 payment, and the denial came after it: detection reads the denial as the
    work for the whole takeback (one item per payment taken back, answered again since), so its item holds the line. The
    payer that took the payment back denied the service since it: the line is that denial's (TB10), in the denials row."""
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
    assert lines["listed"] == [(TB_KEY, "denial_in_window", 9000, "F-cdu-601")] and not lines["gap"], lines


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
    """Taken back on Dec 31, 2025 and the claim denied as a whole on Jan 2, 2026: the denial came after the takeback. The
    payer that took the payment back denied the service since it: the line is that denial's (TB10), in the denials row."""
    c = kind.conn
    usual(c)
    remit(c, "2025-12-01", TB_BILL + "C001", [("99213", 150, 90, [("CO", "45", 60)], "2025-11-20")])
    remit(c, "2025-12-31", TB_BILL + "C001", [("99213", -150, -90, [("CO", "45", -60)], "2025-11-20")], status="22")
    remit(c, "2026-01-02", TB_BILL + "C002", [("99213", 150, 0, [("CO", "197", 150)], "2025-11-20")], status="4")
    _whole(c, "F-cdu-601", TB_BILL + "C002", "2025-11-20", "2026-01-02", [["99213", "2025-11-20"]])
    kind.reopen()
    audit(kind.conn, "2026-02-01")
    assert _lines(kind.conn)["listed"] == [(f"{TB_BILL}|2025-11-20|99213", "denial_in_window", 9000, "F-cdu-601")]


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


# ================================================================================== holdings-2: a person's decision on a stale item
CLOSED = dict(status="resolved", auto_note="Paid on a later remittance", work_state="done")     # closed by RemitWatch itself


def _line_item(c, fid: str, pcn: str, svc: str, answered: str, code: str = "99213", **kw) -> None:
    """Detection's item for one line (by default the builders' denial, DENIED_AUTH, CO-197), worth $90."""
    add_item(c, fid, **{"patient_control_number": pcn, "service_date": svc, "procedure_code": code, "payment_date": answered,
                        "shortfall_cents": 9000, "expected_cents": 9000, **kw})


@pytest.mark.parametrize("status,decided,held", [
    ("resolved", "2026-03-12T15:00:00+00:00", False),     # marked Paid when the payer paid, before it took the money back
    ("dismissed", "2026-03-12T15:00:00+00:00", False),    # let go before the takeback
    ("dismissed", None, False),                            # no day of the decision on file: the day of its answer (Mar 5)
    ("dismissed", "2026-05-01T03:00:00+00:00", False),    # 11 PM on Apr 30 where the practice is: the day before it
    ("dismissed", "2026-05-01T15:00:00+00:00", True),     # let go on the day the payer took the money back
    ("dismissed", "2026-05-20T15:00:00+00:00", True),     # let go after it
])
def test_a_stale_decision_holds_a_takeback_only_when_it_came_on_or_after_it(kind, status, decided, held, monkeypatch):
    """Bill 601's 99213 was denied on Mar 5 and paid $90 on Mar 10; the denial's item, which a person decided, is no longer
    raised. The payer took the $90 back on May 1, and there is no TAKEBACK item. A decision made before the takeback was
    not about that money: a $90 gap with no item, never a person's decision (the owner's rule 2 would count it as owned).
    One made on or after the day of the takeback, where the practice is, holds it."""
    monkeypatch.delenv("REMITWATCH_TZ", raising=False)
    c = kind.conn
    usual(c)
    remit(c, "2026-03-05", TB_BILL + "C001", [("99213", 150, 0, [("CO", "197", 150)], TB_SVC)])
    _paid_then_taken(c, n=601)
    _line_item(c, "F-den-601", TB_BILL + "C001", TB_SVC, "2026-03-05", status=status, work_state="done", stale=1,
               status_changed_at=decided)
    kind.reopen()
    a = audit(kind.conn, "2026-06-01")
    lines = _lines(kind.conn)
    if held:
        assert lines["held"] == [(TB_KEY, "taken_back_in_window", 9000, "F-den-601")] and not lines["gap"], lines
        assert (a["coverage"]["missed"], a["coverage"]["held_by_reason"]) == (0, 1)
    else:
        assert lines["gap"] == [(TB_KEY, "taken_back_in_window", 9000, None)] and not lines["held"], lines
        assert (a["coverage"]["missed"], a["coverage"]["held_by_reason"]) == (1, 0)
        assert a["gaps_by_holding"] == [{"held_as": "no_item", "n": 1, "cents": 9000}]


@pytest.mark.parametrize("again,decided,held", [
    (False, "2026-05-05T15:00:00+00:00", True),
    (False, None, True),                        # no day of the decision on file: its own takeback's day (May 1)
    (True, "2026-05-05T15:00:00+00:00", False),
])
def test_a_takeback_a_person_let_go_holds_it_and_never_the_next_one(kind, again, decided, held):
    """Bill 601's 99213: $90 paid on Mar 10, taken back on May 1. A person let the TAKEBACK item go on May 5, and the rules no
    longer raise it: that takeback is held by the decision. When the payer paid again on Jun 1 and took that back too on
    Jul 1, the newest takeback came after the decision: a gap."""
    c = kind.conn
    usual(c)
    _paid_then_taken(c, n=601)
    if again:
        remit(c, "2026-06-01", TB_BILL + "C001", [("99213", 150, 90, [("CO", "45", 60)], TB_SVC)])
        remit(c, "2026-07-01", TB_BILL + "C001", [("99213", -150, -90, [("CO", "45", -60)], TB_SVC)], status="22")
    _line_item(c, "F-tb-601", TB_BILL + "C001", TB_SVC, "2026-05-01", signal="TAKEBACK", category="fees", carc=None,
               status="dismissed", work_state="done", stale=1, status_changed_at=decided)
    kind.reopen()
    audit(kind.conn, "2026-07-15")
    lines = _lines(kind.conn)
    assert lines["held" if held else "gap"] == [(TB_KEY, "taken_back_in_window", 9000, "F-tb-601" if held else None)], lines


def _ema_let_go_then_835(c, category: str = "denial") -> None:
    """Bill 501's 99213 (usual $90): EMA saw its denial first, and a person let that EMA-only item go. The 835 then brought
    the denial (CO-197, Oct 1), and the EMA item is no longer raised (it stays, stale: detect.save)."""
    usual(c)
    remit(c, "2026-10-01", BILL + "C001", [("99213", 150, 0, [("CO", "197", 150)], SVC)])
    c.execute("INSERT INTO ema_link_map (link, bill) VALUES (501, ?)", (BILL,))
    c.commit()
    _ema_denied_item(c, "F-ema-501", 501, [("99213", 15000)], status="dismissed", work_state="done", stale=1,
                     status_changed_at="2026-09-25T15:00:00+00:00", category=category)


@pytest.mark.parametrize("new,lst,held_as", [
    (CLOSED, "gap", "closed_by_remitwatch"),                          # RemitWatch closed the new item by itself
    (dict(status="open", work_state="expired"), "gap", "expired"),    # set aside by RemitWatch: past its window
    (dict(status="open", work_state="work_now"), "listed", None),
    (dict(status="dismissed", work_state="done"), "held", None),      # a person let the new item go too
    (None, "held", None),                                              # no new item: the Let go holds its line
])
def test_a_stale_decision_never_holds_a_line_a_new_item_of_its_kind_is_about(kind, new, lst, held_as):
    """The 835's item for the line is a new matter (detect.save: it starts To do and never takes the earlier Let go): its
    state decides how the line is held, and a gap names it, never the old Let go. With no new item, the person's decision
    still holds the line it was about."""
    c = kind.conn
    _ema_let_go_then_835(c)
    if new is not None:
        _line_item(c, "F-new-501", BILL + "C001", SVC, "2026-10-01", **new)
    kind.reopen()
    a = audit(kind.conn)
    lines = _lines(kind.conn)
    assert lines[lst] == [(f"{BILL}|{SVC}|99213", "denial_in_window", 9000, "F-ema-501" if new is None else "F-new-501")], lines
    assert sum(len(v) for v in lines.values()) == 1, lines
    if lst == "gap":
        assert a["gaps_by_holding"] == [{"held_as": held_as, "n": 1, "cents": 9000}]
        assert (a["coverage"]["missed"], a["coverage"]["held_by_reason"]) == (1, 0)


@pytest.mark.parametrize("category", ["denial", "bundling", "downcoding"])
def test_an_ema_only_denial_of_each_of_emas_kinds_gives_way_to_the_835s_item(kind, category):
    """EMA's denial classes give its item the category denial, bundling, or downcoding (a level denied on a visit code:
    ema_checks._class_category): each is the same money as the 835's denial item, which decides."""
    c = kind.conn
    _ema_let_go_then_835(c, category)
    _line_item(c, "F-new-501", BILL + "C001", SVC, "2026-10-01", **CLOSED)
    kind.reopen()
    a = audit(kind.conn)
    assert _lines(kind.conn)["gap"] == [(f"{BILL}|{SVC}|99213", "denial_in_window", 9000, "F-new-501")]
    assert a["gaps_by_holding"] == [{"held_as": "closed_by_remitwatch", "n": 1, "cents": 9000}]


@pytest.mark.parametrize("whole,lst", [(CLOSED, "gap"), (dict(status="open", work_state="work_now"), "listed")])
def test_a_stale_decision_on_a_line_gives_way_to_the_whole_claims_item_that_lists_it(kind, whole, lst):
    """Bill 501's 99213: a person let its line denial's item go, and it is no longer raised since the payer denied the whole
    claim (status 4), whose item lists the 99213. That item decides: on Work now it lists the line; closed by RemitWatch
    itself, the line is a gap that names it."""
    c = kind.conn
    usual(c)
    remit(c, "2026-10-01", BILL + "C001", [("99213", 150, 0, [("CO", "197", 150)], SVC)], status="4")
    _line_item(c, "F-den-501", BILL + "C001", SVC, "2026-09-25", status="dismissed", work_state="done", stale=1,
               status_changed_at="2026-09-28T15:00:00+00:00")
    _whole(c, "F-cdu-501", BILL + "C001", SVC, "2026-10-01", [["99213", SVC]], **whole)
    kind.reopen()
    a = audit(kind.conn)
    lines = _lines(kind.conn)
    assert lines[lst] == [(f"{BILL}|{SVC}|99213", "denial_in_window", 9000, "F-cdu-501")] and not lines["held"], lines
    if lst == "gap":
        assert a["gaps_by_holding"] == [{"held_as": "closed_by_remitwatch", "n": 1, "cents": 9000}]


def test_a_stale_decision_on_the_payers_rate_still_holds_its_short_payment_beside_a_closed_denial(kind):
    """Bill 601's 99214 was denied, then paid $110 where the payer's own rate is $120, and RemitWatch closed the denial's
    item (paid on a later remittance). The routine-rate review that lists the line was let go by a person and is no longer
    raised. The denial's item is about other money than the payer's rate: the review's decision still holds the $10."""
    c = kind.conn
    lk = _short_paid(c)
    _rate_item(c, "SECOND_RATE", [lk], [_claim_row("SECOND_RATE")], stale=1, status="dismissed", work_state="done")
    _line_item(c, "F-den-601", SHORT_BILL + "C001", SHORT_SVC, "2026-08-25", code="99214", **CLOSED)
    kind.reopen()
    audit(kind.conn)
    assert _short_held(kind.conn) == ("held", "F-rate-601")


@pytest.mark.parametrize("signal,category", [("UNDERPAID_VS_OWN_RATE", "underpayment"), ("CHARGE_BELOW_RATE", "contract")])
@pytest.mark.parametrize("beside,lst,fid", [
    ("denial_closed", "held", "F-one-601"),      # a denial's item RemitWatch closed: other money; the Let go still holds
    ("review_set_aside", "gap", "F-rate-601"),   # the routine-rate review the line went to, set aside by RemitWatch
    ("review_listed", "listed", "F-rate-601"),
])
def test_a_stale_decision_on_a_short_payment_gives_way_only_to_an_item_about_the_payers_rate(kind, signal, category, beside,
                                                                                               lst, fid):
    """Bill 601's 99214 paid $110 where the payer's own rate is $120. A person let the one-off item for the $10 go, and it is
    no longer raised. A denial's item RemitWatch closed on the service is about other money: the Let go still holds the
    $10. When the line went to a routine-rate review instead (detection sends a short line to one rather than a one-off),
    the review decides: listed in Work now, and a gap naming it once RemitWatch set it aside."""
    c = kind.conn
    lk = _short_paid(c)
    _line_item(c, "F-one-601", SHORT_BILL + "C001", SHORT_SVC, "2026-09-01", code="99214", signal=signal, category=category,
               carc=None, status="dismissed", work_state="done", stale=1, shortfall_cents=1000)
    if beside == "denial_closed":
        _line_item(c, "F-den-601", SHORT_BILL + "C001", SHORT_SVC, "2026-08-25", code="99214", **CLOSED)
    else:
        kw = {"review_set_aside": dict(work_state="expired", status="expired", auto_note="every claim is past its window"),
              "review_listed": {}}[beside]
        _rate_item(c, "SECOND_RATE", [lk], [_claim_row("SECOND_RATE")], **kw)
    kind.reopen()
    audit(kind.conn)
    assert _short_held(kind.conn) == (lst, fid)


NEXT_LAST_DAY = "2026-11-18"        # Aetna's last day for a claim it gets second: 90 days from the date of service (SVC2)


def _next_payers_line(c, category: str, lst: str, confirmed: bool) -> None:
    """Bill 961's $30 of the next payer, once and in `lst` alone on that payer's last day ('gap' with no item, or 'held' by
    F-961), and the day after (AFTER) past its window at the same dollars, named by the same item or by none. Where nobody has
    `confirmed` that day it closes nothing: the day after, the line is where it was (usual_limit)."""
    key, fid = f"ZZ00T0961|{SVC2}|99213", "F-961" if lst == "held" else None
    for today in (NEXT_LAST_DAY, *(() if confirmed else (AFTER,))):
        audit(c, today)
        got = {k: [x for x in v if x[0] == key] for k, v in _lines(c).items()}
        assert got[lst] == [(key, category, 3000, fid)], (today, got)
        assert sum(len(v) for v in got.values()) == 1, (today, got)
        assert gaps(c, lst="past_window") == [], (today, gaps(c, lst="past_window"))
    if not confirmed:
        return
    audit(c, AFTER)
    past = [(x["key"], x["category"], x["cents"], x["deadline"], x["finding_id"]) for x in gaps(c, lst="past_window")]
    assert past == [(key, category, 3000, NEXT_LAST_DAY, fid)], past
    assert not any(_lines(c).values()), _lines(c)


@pytest.mark.parametrize("item,lst", [
    (dict(signal="DENIED_MISSING_INFO", carc="16", payment_date="2026-08-25"), "gap"),     # the first payer's denial
    (dict(signal="SECONDARY_NOT_BILLED", carc=None, payment_date="2026-09-01"), "held"),   # the second payer's own item
    (dict(signal="FORWARDED_TO_CARRIER", carc="B11", payment_date="2026-09-01"), "held"),  # the claim sent on to it
])
@pytest.mark.parametrize("confirmed", [True, False])
def test_a_stale_decision_holds_a_second_payers_line_only_when_it_was_about_the_second_payer(kind, item, lst, confirmed, monkeypatch):
    """Bill 961's 99213: the primary paid $90 on Sep 1 and left $30 for the second payer on file, never billed. A person let
    go an item of the service that the rules no longer raise. A Let go of the first payer's denial (before it paid) was
    never about the second payer: the $30 is a gap with no item. A Let go of the second payer's own item holds it. So it is
    to the second payer's last day (Aetna's 90 days from the date of service, C22), and the line past its window, from the
    day after, names the same item or none."""
    if confirmed:
        confirm_filing(monkeypatch, r"^Aetna$")
    c = kind.conn
    _second_payer_world(c, None)
    add_item(c, "F-961", patient_control_number="ZZ00T0961C001", service_date=SVC2, procedure_code="99213",
             status="dismissed", work_state="done", stale=1, shortfall_cents=3000, expected_cents=3000, **item)
    kind.reopen()
    _next_payers_line(kind.conn, "secondary_not_billed", lst, confirmed)


@pytest.mark.parametrize("new,lst,fid", [(CLOSED, "gap", "F-na-c024"), (dict(status="open", work_state="work_now"), "listed", "F-na-c024"),
                                         (None, "held", "F-na-c001")])
def test_a_bill_sent_again_is_judged_by_its_new_claims_item_never_by_a_let_go_of_the_first(kind, new, lst, fid):
    """Bill 61's claim C001 was never answered; a person let its item go, and the bill went out again as claim C024, a new
    matter (detect.save: it never takes the earlier Let go); the old item stays, stale. EMA still shows the line
    unanswered. The new claim's item decides: in Work now it lists the line, and RemitWatch's own closing of it is a gap that
    names it. With no new item, the Let go holds the line."""
    c = kind.conn
    usual(c)
    ema_line(c, 601, svc="2026-09-01", cpt="99213", bill="ZZ00T0061", balance=15000, first_charge_posted="2026-09-02")
    claim = dict(signal="NO_ANSWER", service_date="2026-09-01", procedure_code=None, line_key=None, payment_date=None, carc=None)
    add_item(c, "F-na-c001", patient_control_number="ZZ00T0061C001", status="dismissed", work_state="done", stale=1, **claim)
    if new is not None:
        add_item(c, "F-na-c024", patient_control_number="ZZ00T0061C024", **claim, **new)
    kind.reopen()
    a = audit(kind.conn)
    lines = _lines(kind.conn)
    assert lines[lst] == [("ZZ00T0061|2026-09-01|99213", "unanswered_in_filing_limit", 9000, fid)], lines
    assert sum(len(v) for v in lines.values()) == 1, lines
    if lst == "gap":
        assert a["gaps_by_holding"] == [{"held_as": "closed_by_remitwatch", "n": 1, "cents": 9000}]


@pytest.mark.parametrize("item", ["stale_decision", "whole_claim"])
def test_a_takeback_of_no_known_day_is_never_held_by_an_earlier_denial_or_decision(kind, item):
    """A takeback line that does not say when the money was taken (the audit's own rule always says) cannot show that a
    whole claim's denial, or a person's decision on an item the rules no longer raise, came after it: neither holds it.
    Given its day (May 1), each does."""
    from remitwatch import selfcheck as sc
    c = kind.conn
    if item == "stale_decision":
        _line_item(c, "F-601", TB_BILL + "C001", TB_SVC, "2026-05-20", status="dismissed", work_state="done", stale=1,
                   status_changed_at="2026-05-25T15:00:00+00:00")
    else:
        _whole(c, "F-601", TB_BILL + "C002", TB_SVC, "2026-05-20", [["99213", TB_SVC]])
    kind.reopen()
    idx = sc._item_index(kind.conn)
    line = {"key": TB_KEY, "category": "taken_back_in_window"}
    assert sc._line_entries(idx, line) == []
    assert [e[0] for e in sc._line_entries(idx, dict(line, taken_on="2026-05-01"))] == ["F-601"]


# ================================================================================== holdings-2: what a stale decision was about
def _stale(**kw) -> dict:
    """A person's decision (let go) on an item the rules no longer raise, made after every answer below."""
    return {"carc": None, "status": "dismissed", "work_state": "done", "stale": 1,
            "status_changed_at": "2026-10-05T15:00:00+00:00", **kw}


@pytest.mark.parametrize("line", ["denial", "write_off"])
@pytest.mark.parametrize("item,held", [
    (dict(signal="DENIED_AUTH", category="denial"), True),                 # the denial's own item
    (dict(signal="EMA_DENIED", category="bundling"), True),                # EMA's denial of the line, a bundling class
    (dict(signal="DOWNCODE_LEVEL_DENIED", category="downcoding"), True),   # a level denied: the same denial
    (dict(signal="UNDERPAID_VS_OWN_RATE", category="underpayment"), False),
    (dict(signal="NO_ANSWER", category="denial", line_key=None), False),   # the chase of a claim no payer had answered
    (dict(signal="TAKEBACK", category="fees"), False),
    (dict(signal="SECONDARY_NOT_BILLED", category="denial"), False),
    (dict(signal="REMIT_NOT_POSTED", category="fees"), False),
])
def test_a_stale_decision_holds_a_denial_or_its_write_off_only_when_it_was_about_a_denial(kind, line, item, held):
    """Bill 501's 99213 ($90 usual), denied CO-197 on Oct 1 (or that denial written off by EMA's posting rule). A person let
    go an item of the service that the rules no longer raise. A decision on a denial, its bundling or its level holds the
    line; one on the payer's rate, on a claim no payer had answered, on a takeback, on the next payer or on a payment to post
    was never about the denial: a $90 gap with no item."""
    c = kind.conn
    usual(c)
    if line == "denial":
        remit(c, "2026-10-01", BILL + "C001", [("99213", 150, 0, [("CO", "197", 150)], SVC)])
        cat = "denial_in_window"
    else:
        _written_off(c, 501, SVC, "2026-10-01", code="197", cls="auth", group="Testcare Health", payer="TESTCARE HEALTH")
        cat = "auto_written_off_appealable"
    _line_item(c, "F-501", BILL + "C001", SVC, "2026-10-01", **_stale(**item))
    kind.reopen()
    a = audit(kind.conn)
    lines = _lines(kind.conn)
    key = f"{BILL}|{SVC}|99213"
    if held:
        assert lines["held"] == [(key, cat, 9000, "F-501")] and not lines["gap"], lines
    else:
        assert lines["gap"] == [(key, cat, 9000, None)] and not lines["held"], lines
        assert a["gaps_by_holding"] == [{"held_as": "no_item", "n": 1, "cents": 9000}]


@pytest.mark.parametrize("line", ["denial", "write_off"])
@pytest.mark.parametrize("beside", [None, "closed"])
def test_the_owners_g2211_question_decided_and_no_longer_raised_holds_its_payers_g2211(kind, line, beside):
    """The owner's G2211 question, decided and no longer raised, still holds its payer's G2211 of the year, denied or written
    off by EMA. It is about the payer's policy for every G2211, never one line's denial: a person's decision on the line
    stands beside it when RemitWatch closed the question by itself."""
    c = kind.conn
    if line == "denial":
        _g2211_denied(c)
    else:
        _g2211_written_off(c)
    if beside is None:
        _g2211_question(c, status="dismissed", work_state="accepted", stale=1)
        fid = "F-g2211"
    else:
        _g2211_question(c, **CLOSED)
        add_item(c, "F-line", signal="DENIED_MISSING_INFO", patient_control_number=BILL + "C001", service_date=SVC,
                 procedure_code="G2211", payment_date="2026-10-01", shortfall_cents=1600, expected_cents=1600,
                 **_stale(carc="16"))
        fid = "F-line"
    kind.reopen()
    audit(kind.conn, "2026-11-24")
    lines = _lines(kind.conn)
    cat = "denial_in_window" if line == "denial" else "auto_written_off_appealable"
    got = {lst: [x for x in lines[lst] if x[0] == G2211_KEY] for lst in lines}
    assert got["held"] == [(G2211_KEY, cat, 1600, fid)] and not got["gap"], got


@pytest.mark.parametrize("item,held", [
    (dict(signal="UNDERPAID_VS_OWN_RATE", category="underpayment"), True),
    (dict(signal="CHARGE_BELOW_RATE", category="contract"), True),
    (dict(signal="DOWNCODE_RATE", category="downcoding"), True),        # paid at a lower level's rate: the same shortfall
    (dict(signal="DENIED_AUTH", category="denial"), False),             # let go when the payer denied it; paid short since
    (dict(signal="NO_ANSWER", category="denial", line_key=None), False),
    (dict(signal="TAKEBACK", category="fees"), False),
    (dict(signal="REMIT_NOT_POSTED", category="fees"), False),
])
def test_a_stale_decision_holds_a_short_payment_only_when_it_was_about_the_payers_payment(kind, item, held):
    """Bill 601's 99214 paid $110 where the payer's own rate is $120. A person let go an item of the service the rules no
    longer raise. A decision on the payer's rate or on a level cut holds the $10; one on a denial, on a claim no payer had
    answered, on a takeback or on a payment to post was never about it: a gap with no item."""
    c = kind.conn
    _short_paid(c)
    _line_item(c, "F-601", SHORT_BILL + "C001", SHORT_SVC, "2026-08-25", code="99214", shortfall_cents=1000, **_stale(**item))
    kind.reopen()
    audit(kind.conn)
    assert _short_held(kind.conn) == (("held", "F-601") if held else ("gap", None))


@pytest.mark.parametrize("beside,lst,fid", [
    ("closed", "gap", "F-one-601"),          # RemitWatch closed the one-off for the shortfall by itself
    ("listed", "listed", "F-one-601"),
])
@pytest.mark.parametrize("signal,category", [("NO_ANSWER", "denial"), ("DOWNCODE_RATE", "downcoding")])
def test_a_stale_decision_gives_way_to_the_current_item_for_the_short_payment(kind, signal, category, beside, lst, fid):
    """Bill 601's 99214 paid $110 where the payer's own rate is $120, and detection's one-off item for the $10 is current. A
    person's Let go of the claim's chase (before the payer answered) never holds the $10, and one of a level cut on the line
    is the same shortfall, which the current item now carries: its state decides, and a gap names it."""
    c = kind.conn
    _short_paid(c)
    _line_item(c, "F-old-601", SHORT_BILL + "C001", SHORT_SVC, "2026-08-25", code="99214", shortfall_cents=1000,
               **_stale(signal=signal, category=category, status_changed_at="2026-08-28T15:00:00+00:00"))
    _line_item(c, "F-one-601", SHORT_BILL + "C001", SHORT_SVC, "2026-09-01", code="99214", signal="UNDERPAID_VS_OWN_RATE",
               category="underpayment", carc=None, shortfall_cents=1000, **(CLOSED if beside == "closed" else {}))
    kind.reopen()
    audit(kind.conn)
    assert _short_held(kind.conn) == (lst, fid)


@pytest.mark.parametrize("item,held", [
    (dict(signal="TAKEBACK", category="fees"), True),
    (dict(signal="DENIED_AUTH", category="denial"), True),
    (dict(signal="ADDON_BUNDLED", category="bundling"), True),
    (dict(signal="UNDERPAID_VS_OWN_RATE", category="underpayment"), False),    # measured on the payment taken back
    (dict(signal="DOWNCODE_RATE", category="downcoding"), False),
    (dict(signal="NO_ANSWER", category="denial", line_key=None), False),
])
def test_a_stale_decision_holds_a_takeback_only_when_it_was_about_the_takeback_or_the_payers_denial(kind, item, held):
    """Bill 601's 99213: $90 paid on Mar 10 and taken back on May 1. A person let go an item of the service on May 5, after the
    takeback, and the rules no longer raise it. A decision on the takeback or on the payer's denial of the service holds
    it; one on the payer's rate, a level cut measured on the payment taken back, or the chase of a claim no payer had
    answered was never about it: a gap with no item."""
    c = kind.conn
    usual(c)
    _paid_then_taken(c, n=601)
    _line_item(c, "F-601", TB_BILL + "C001", TB_SVC, "2026-05-01",
               **_stale(status_changed_at="2026-05-05T15:00:00+00:00", **item))
    kind.reopen()
    audit(kind.conn, "2026-06-01")
    lines = _lines(kind.conn)
    if held:
        assert lines["held"] == [(TB_KEY, "taken_back_in_window", 9000, "F-601")] and not lines["gap"], lines
    else:
        assert lines["gap"] == [(TB_KEY, "taken_back_in_window", 9000, None)] and not lines["held"], lines


@pytest.mark.parametrize("answered,held,row", [("2026-04-30", True, "denial_in_window"),
                                               ("2026-03-10", True, "taken_back_in_window"),
                                               ("2026-03-05", False, "taken_back_in_window")])
def test_a_decision_on_the_payers_denial_since_the_payment_holds_its_takeback_whenever_it_came(kind, answered, held, row):
    """Bill 601's 99213: $90 paid on Mar 10 and taken back on May 1, with no TAKEBACK item. The payer denied the service on
    the bill's claim C002, and a person let that denial's item go the day it came; the rules no longer raise it. A denial
    since the payment is the takeback's work as detection reads it (detect._taken_back_items): the decision on it holds the
    takeback, though it came before the money was taken back. A denial before the payment is not: a gap. A denial after
    the day of the payment is the money itself (TB10): the denials row, held by the same decision."""
    c = kind.conn
    usual(c)
    _paid_then_taken(c, n=601)
    remit(c, answered, TB_BILL + "C002", [("99213", 150, 0, [("CO", "197", 150)], TB_SVC)])
    _line_item(c, "F-den-601", TB_BILL + "C002", TB_SVC, answered, **_stale(signal="DENIED_AUTH", category="denial",
                                                                             status_changed_at=answered + "T15:00:00+00:00"))
    kind.reopen()
    audit(kind.conn, "2026-06-01")
    lines = _lines(kind.conn)
    if held:
        assert lines["held"] == [(TB_KEY, row, 9000, "F-den-601")] and not lines["gap"], lines
    else:
        assert lines["gap"] == [(TB_KEY, row, 9000, None)] and not lines["held"], lines


@pytest.mark.parametrize("denial,lst", [(CLOSED, "gap"), (dict(status="open", work_state="work_now"), "listed")])
def test_a_takeback_a_person_let_go_gives_way_to_the_payers_denial_since_the_payment(kind, denial, lst):
    """Bill 601's 99213: $90 paid on Mar 10, taken back on May 1; a person let the TAKEBACK item go on May 5. On Jun 1 the
    payer denied the service on the bill's claim C002: detection reads that denial as the takeback's work (answered again
    since the payment), an item of a new matter that never takes the earlier Let go, and the TAKEBACK item is no longer
    raised. The denial's item decides: listed in Work now, a gap naming it once RemitWatch closed it by itself. The payer
    that took the payment back denied the service since it: the line is that denial's (TB10), in the denials row."""
    c = kind.conn
    usual(c)
    _paid_then_taken(c, n=601)
    remit(c, "2026-06-01", TB_BILL + "C002", [("99213", 150, 0, [("CO", "197", 150)], TB_SVC)])
    _line_item(c, "F-tb-601", TB_BILL + "C001", TB_SVC, "2026-05-01",
               **_stale(signal="TAKEBACK", category="fees", status_changed_at="2026-05-05T15:00:00+00:00"))
    _line_item(c, "F-den-601", TB_BILL + "C002", TB_SVC, "2026-06-01", **denial)
    kind.reopen()
    a = audit(kind.conn, "2026-07-01")
    lines = _lines(kind.conn)
    assert lines[lst] == [(TB_KEY, "denial_in_window", 9000, "F-den-601")] and not lines["held"], lines
    if lst == "gap":
        assert a["gaps_by_holding"] == [{"held_as": "closed_by_remitwatch", "n": 1, "cents": 9000}]


def test_a_takeback_a_person_let_go_never_gives_way_to_a_denial_from_before_the_payment(kind):
    """Bill 601's 99213 was denied on Mar 5 and paid $90 on Mar 10, which the payer took back on May 1. RemitWatch set the
    Mar 5 denial's item aside by itself (past its window), and a person let the TAKEBACK item go on May 5; the rules no
    longer raise it. A denial from before the payment is not the takeback's work: the Let go still holds the $90."""
    c = kind.conn
    usual(c)
    remit(c, "2026-03-05", TB_BILL + "C001", [("99213", 150, 0, [("CO", "197", 150)], TB_SVC)])
    _paid_then_taken(c, n=601)
    _line_item(c, "F-den-601", TB_BILL + "C001", TB_SVC, "2026-03-05", status="expired", work_state="expired",
               auto_note="past its window")
    _line_item(c, "F-tb-601", TB_BILL + "C001", TB_SVC, "2026-05-01",
               **_stale(signal="TAKEBACK", category="fees", status_changed_at="2026-05-05T15:00:00+00:00"))
    kind.reopen()
    a = audit(kind.conn, "2026-06-01")
    lines = _lines(kind.conn)
    assert [x[:3] for x in lines["held"]] == [(TB_KEY, "taken_back_in_window", 9000)] and not lines["gap"], lines
    assert (a["coverage"]["missed"], a["coverage"]["held_by_reason"]) == (0, 1)


@pytest.mark.parametrize("item,held", [
    (dict(signal="NO_ANSWER"), True),
    (dict(signal="REJECTED_PRE_PAYER"), True),
    (dict(signal="NOT_SENT"), True),
    (dict(signal="DENIED_AUTH", carc="197"), False),
    (dict(signal="UNDERPAID_VS_OWN_RATE", category="underpayment"), False),
])
def test_a_stale_decision_holds_a_claim_no_payer_answered_only_when_it_was_about_the_claim(kind, item, held):
    """Bill 61's 99213: EMA shows it billed and never answered. A person let go an item of the service the rules no longer
    raise: one on the claim (unanswered, rejected before the payer, never sent) holds the line, any other was never about
    it."""
    c = kind.conn
    usual(c)
    ema_line(c, 601, svc="2026-09-01", cpt="99213", bill="ZZ00T0061", balance=15000, first_charge_posted="2026-09-02")
    add_item(c, "F-61", patient_control_number="ZZ00T0061C001", service_date="2026-09-01", procedure_code="99213",
             line_key=None, payment_date=None, **_stale(**{"category": "denial", **item}))
    kind.reopen()
    audit(kind.conn)
    lines = _lines(kind.conn)
    key = "ZZ00T0061|2026-09-01|99213"
    assert lines["held" if held else "gap"] == [(key, "unanswered_in_filing_limit", 9000, "F-61" if held else None)], lines


@pytest.mark.parametrize("item,held", [("payment", True), ("service", True), ("denial", False)])
def test_a_stale_decision_holds_a_payment_ema_never_posted_only_when_it_was_about_that_payment(kind, item, held):
    """One check pays bill 52's 99212 $60, which EMA never posted. A person let go an item the rules no longer raise: the
    payment's own item (REMIT_NOT_POSTED, by its 835 payment or naming the service) holds the $60; a denial's item on the
    service was never about posting it: a gap with no item."""
    c = kind.conn
    tk = _partial(c)
    kw = {"payment": dict(signal="REMIT_NOT_POSTED", category="fees", transaction_key=tk, patient_control_number=None,
                          service_date=None, procedure_code=None),
          "service": dict(signal="REMIT_NOT_POSTED", category="fees", patient_control_number="ZZ00T0052C001",
                          service_date=SVC2, procedure_code="99212"),
          "denial": dict(signal="DENIED_AUTH", category="denial", patient_control_number="ZZ00T0052C001",
                         service_date=SVC2, procedure_code="99212")}[item]
    add_item(c, "F-52", payment_date="2026-09-01", shortfall_cents=6000, expected_cents=6000, **_stale(**kw))
    kind.reopen()
    audit(kind.conn, AFTER)
    key = f"ZZ00T0052|{SVC2}|99212"
    got = {lst: [(x["key"], x["finding_id"]) for x in gaps(kind.conn, "not_posted", lst)] for lst in ("held", "gap")}
    assert got == ({"held": [(key, "F-52")], "gap": []} if held else {"held": [], "gap": [(key, None)]}), got


def _crossed_over(c) -> None:
    """Bill 961's 99213 as _second_payer_world, but the primary paid $90 on Sep 1 and crossed the claim over to the second
    payer on file (status 19), which never answered: $30 open, an open balance nobody answered."""
    usual(c)
    remit(c, "2026-09-01", "ZZ00T0961C001", [("99213", 150, 90, [("CO", "45", 30), ("PR", "2", 30)], SVC2)], status="19",
          method="NON")
    ema_line(c, 961, svc=SVC2, cpt="99213", bill="ZZ00T0961", secondary_payer="AETNA", ins_paid=9000, balance=3000,
             last_ins_paid="2026-09-05", status_class="pending", first_charge_posted="2026-08-21")
    payment(c, 961, "2026-09-05", 9000, svc=SVC2, cpt="99213", in_835=1)


@pytest.mark.parametrize("item,lst", [
    (dict(signal="DENIED_MISSING_INFO", carc="16", payment_date="2026-08-25"), "gap"),
    (dict(signal="FORWARDED_TO_CARRIER", carc="B11", payment_date="2026-09-01"), "held"),
])
def test_a_stale_decision_holds_an_open_balance_after_a_crossover_only_when_it_was_about_the_next_payer(kind, item, lst):
    """The open balance the second payer never answered after the crossover is the next payer's turn: held by a decision on
    the next payer's item, never by one on the first payer's denial. Aetna had the claim in time and never answered, so its
    last day for a first claim (C22) closes nothing, and the day after the line is where it was (usual_limit)."""
    c = kind.conn
    _crossed_over(c)
    add_item(c, "F-961", patient_control_number="ZZ00T0961C001", service_date=SVC2, procedure_code="99213",
             status="dismissed", work_state="done", stale=1, shortfall_cents=3000, expected_cents=3000, **item)
    kind.reopen()
    _next_payers_line(kind.conn, "open_balance_in_window", lst, confirmed=False)


# ================================================================================== holdings-2, second round: the day a decision came
@pytest.mark.parametrize("item_on,decided,held", [
    ("2026-03-05", "2026-03-06T15:00:00+00:00", False),   # let go the day after the first denial: the new one came later
    ("2026-03-05", None, False),                           # no day of the decision on file: the day of its answer (Mar 5)
    ("2026-03-05", "2026-06-05T15:00:00+00:00", True),    # let go after the new denial came: that decision is about it
    ("2026-06-01", None, True),                            # the item answered the new denial itself (no decision day)
])
def test_a_stale_decision_never_holds_a_denial_that_came_after_it(kind, item_on, decided, held, monkeypatch):
    """Bill 601's 99213 (usual $90) was denied CO-197 on Mar 5 on claim C001, and a person let that item go; the rules no
    longer raise it. On Jun 1 the payer denied the service again, CO-16 on claim C002, and no item is about that denial
    (detection raises a new denial as a new matter: detect.save, so a missing item is a detection miss). A decision made
    before the newest denial, on an item raised on an answer before it, was not about it: a $90 gap with no item. A
    decision on or after the newest denial, or on an item raised on it, holds it."""
    monkeypatch.delenv("REMITWATCH_TZ", raising=False)
    c = kind.conn
    usual(c)
    remit(c, "2026-03-05", TB_BILL + "C001", [("99213", 150, 0, [("CO", "197", 150)], TB_SVC)])
    remit(c, "2026-06-01", TB_BILL + "C002", [("99213", 150, 0, [("CO", "16", 150)], TB_SVC)])
    _line_item(c, "F-den-601", TB_BILL + "C001", TB_SVC, item_on, status="dismissed", work_state="done", stale=1,
               status_changed_at=decided)
    kind.reopen()
    a = audit(kind.conn, "2026-07-01")
    lines = _lines(kind.conn)
    if held:
        assert lines["held"] == [(TB_KEY, "denial_in_window", 9000, "F-den-601")] and not lines["gap"], lines
        assert (a["coverage"]["missed"], a["coverage"]["held_by_reason"]) == (0, 1)
    else:
        assert lines["gap"] == [(TB_KEY, "denial_in_window", 9000, None)] and not lines["held"], lines
        assert (a["coverage"]["missed"], a["coverage"]["held_by_reason"]) == (1, 0)
        assert a["gaps_by_holding"] == [{"held_as": "no_item", "n": 1, "cents": 9000}]


@pytest.mark.parametrize("item_on,decided,held", [
    ("2026-09-01", "2026-09-02T15:00:00+00:00", False),   # decided a month before EMA wrote off the denial
    ("2026-09-01", None, False),                           # no day of the decision on file: its answer's day (Sep 1)
    ("2026-10-01", None, True),                            # the item was raised on the denial EMA wrote off
    ("2026-09-01", "2026-10-01T15:00:00+00:00", True),    # decided the day EMA wrote it off
])
def test_a_stale_decision_never_holds_a_write_off_of_a_denial_that_came_after_it(kind, item_on, decided, held, monkeypatch):
    """Bill 501's 99213 ($90 usual): EMA wrote off its denial (CO-197) by its posting rule on Oct 1. A person let go a denial
    item of the service the rules no longer raise. A decision made before that denial, on an item raised before it, was not
    about it: a $90 gap. One on or after it, or on an item raised on it, holds it."""
    monkeypatch.delenv("REMITWATCH_TZ", raising=False)
    c = kind.conn
    usual(c)
    _written_off(c, 501, SVC, "2026-10-01", code="197", cls="auth", group="Testcare Health", payer="TESTCARE HEALTH")
    _line_item(c, "F-501", BILL + "C001", SVC, item_on, signal="DENIED_AUTH", category="denial", status="dismissed",
               work_state="done", stale=1, status_changed_at=decided)
    kind.reopen()
    audit(kind.conn)
    lines = _lines(kind.conn)
    key = f"{BILL}|{SVC}|99213"
    if held:
        assert lines["held"] == [(key, "auto_written_off_appealable", 9000, "F-501")] and not lines["gap"], lines
    else:
        assert lines["gap"] == [(key, "auto_written_off_appealable", 9000, None)] and not lines["held"], lines


@pytest.mark.parametrize("status,auto,held", [
    ("resolved", None, False),                      # marked Paid: the payment came, the very money the takeback took
    ("dismissed", None, True),                      # let go after the takeback: the person's decision on that money
])
def test_a_denial_marked_paid_after_a_takeback_never_holds_it(kind, status, auto, held, monkeypatch):
    """Bill 601's 99213 was denied on Mar 5, paid $90 on Mar 10 and taken back on May 1, with no TAKEBACK item. A person
    decided the denial's item on May 3, after the takeback's day (before its 835 could have come); the rules no longer raise
    it. Marked Paid, it says the payment came, which is the money the takeback took: it can never own that loss (the
    owner's rule 2), a $90 gap. Let go on that day, it is the person's decision on the service's money and holds it."""
    monkeypatch.delenv("REMITWATCH_TZ", raising=False)
    c = kind.conn
    usual(c)
    remit(c, "2026-03-05", TB_BILL + "C001", [("99213", 150, 0, [("CO", "197", 150)], TB_SVC)])
    _paid_then_taken(c, n=601)
    _line_item(c, "F-den-601", TB_BILL + "C001", TB_SVC, "2026-03-05", status=status, auto_note=auto, work_state="done",
               stale=1, status_changed_at="2026-05-03T15:00:00+00:00")
    kind.reopen()
    a = audit(kind.conn, "2026-06-01")
    lines = _lines(kind.conn)
    if held:
        assert lines["held"] == [(TB_KEY, "taken_back_in_window", 9000, "F-den-601")] and not lines["gap"], lines
    else:
        assert lines["gap"] == [(TB_KEY, "taken_back_in_window", 9000, None)] and not lines["held"], lines
        assert a["gaps_by_holding"] == [{"held_as": "no_item", "n": 1, "cents": 9000}]


def test_a_denial_since_the_payment_marked_paid_still_holds_its_takeback(kind):
    """Bill 601's 99213: paid $90 on Mar 10, taken back on May 1. The payer denied the service on Apr 1 on claim C002, after
    the payment: detection reads that denial as the takeback's work. A person marked its item Paid on Apr 2, and the rules no
    longer raise it: the decision on the takeback's own work holds it. The payer that took the payment back denied the
    service since it: the line is that denial's (TB10), in the denials row."""
    c = kind.conn
    usual(c)
    _paid_then_taken(c, n=601)
    remit(c, "2026-04-01", TB_BILL + "C002", [("99213", 150, 0, [("CO", "197", 150)], TB_SVC)])
    _line_item(c, "F-den-601", TB_BILL + "C002", TB_SVC, "2026-04-01", status="resolved", work_state="done", stale=1,
               status_changed_at="2026-04-02T15:00:00+00:00")
    kind.reopen()
    audit(kind.conn, "2026-06-01")
    lines = _lines(kind.conn)
    assert lines["held"] == [(TB_KEY, "denial_in_window", 9000, "F-den-601")] and not lines["gap"], lines


def test_a_stale_decision_holds_the_write_off_emas_posting_made_after_it_of_the_denial_it_decided(kind, monkeypatch):
    """Bill 501's 99213 ($90 usual) was denied CO-197 in the 835 of Oct 1, and a person let its item go on Oct 2; the rules no
    longer raise it. EMA posted that denial, and wrote it off by its posting rule, on Oct 5: the same denial, posted after
    the payer's check. Its day is the 835's answer (Oct 1), so the decision holds the write-off: no gap."""
    monkeypatch.delenv("REMITWATCH_TZ", raising=False)
    c = kind.conn
    usual(c)
    remit(c, "2026-10-01", BILL + "C001", [("99213", 150, 0, [("CO", "197", 150)], SVC)])
    _written_off(c, 501, SVC, "2026-10-05", code="197", cls="auth", group="Testcare Health", payer="TESTCARE HEALTH")
    _line_item(c, "F-501", BILL + "C001", SVC, "2026-10-01", signal="DENIED_AUTH", category="denial", status="dismissed",
               work_state="done", stale=1, status_changed_at="2026-10-02T15:00:00+00:00")
    kind.reopen()
    audit(kind.conn)
    lines = _lines(kind.conn)
    assert not lines["gap"] and lines["held"] and all(x[3] == "F-501" for x in lines["held"]), lines
    assert all(x[0] == f"{BILL}|{SVC}|99213" for x in lines["held"]), lines


@pytest.mark.parametrize("item_on,held", [("2026-06-01", True), ("2026-03-05", False)])
def test_a_stale_decision_on_a_level_denied_with_no_day_on_file_is_dated_by_its_answer(kind, item_on, held):
    """Bill 601's 99213 was denied CO-16 on Jun 1. A person let go an item about a level denied (a downcoding), with no day
    of the decision on file, and the rules no longer raise it. Raised on that denial, it holds the line; raised on an answer
    of Mar 5, before the denial, it was not about it: a $90 gap."""
    c = kind.conn
    usual(c)
    remit(c, "2026-06-01", TB_BILL + "C002", [("99213", 150, 0, [("CO", "16", 150)], TB_SVC)])
    _line_item(c, "F-lvl-601", TB_BILL + "C002", TB_SVC, item_on, signal="DOWNCODE_LEVEL_DENIED", category="downcoding",
               status="dismissed", work_state="done", stale=1)
    kind.reopen()
    audit(kind.conn, "2026-07-01")
    lines = _lines(kind.conn)
    if held:
        assert lines["held"] == [(TB_KEY, "denial_in_window", 9000, "F-lvl-601")] and not lines["gap"], lines
    else:
        assert lines["gap"] == [(TB_KEY, "denial_in_window", 9000, None)] and not lines["held"], lines
