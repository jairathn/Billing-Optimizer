"""Second review's probes of merge 6baa0a1 and its follow-up ee6ef83 (one service under two bills). Invented data only.
Run with RW_TREE=<tree>; each prints its outcome on every list."""
from __future__ import annotations

import pytest

from tests.test_audit_money_rules import kind, usual  # noqa: F401  (kind: a fixture)
from wo_helpers import (BC, BC_EMA, CLOSED_BY_US, LET_GO, _env, answered, bill_item, every_list, out,  # noqa: F401
                        posted, written_off)


def _w(c, *, alt_day="2026-03-20", post_day="2026-03-28"):
    usual(c, code="11102", paid=100, charge=200, **BC)
    tk = answered(c, 691, day=alt_day)
    written_off(c, 681, code="11102", payer=BC_EMA, reasons=(("CO", "97", "bundling"),), charges=20000, written=20000)
    posted(c, 681, tk, day=post_day)
    return tk


def test_pa_newer_own_denial_nobody_decided_beside_a_decision_on_the_other_bill(kind):
    """Bill 691 denied Mar 20 (EMA posted it on line 681 on Mar 28 and wrote it off); a person let bill 691's item go on
    Mar 25. Bill 681's own 835 denied the service again on Apr 5, a check EMA never posted on the line; nobody decided it
    and no item names it."""
    c = kind.conn
    _w(c)
    answered(c, 681, day="2026-04-05")
    bill_item(c, 691, "2026-03-20", status_changed_at="2026-03-25T15:00:00+00:00", **LET_GO)
    _a, got = every_list(kind)
    out("pa", got)


def test_pa_same_bill_variant(kind):
    """The holdings side's own variant: bill 681's own 835 denied Mar 20 (EMA posted it on line 681 Mar 28, wrote it
    off), a person let bill 681's item go on Mar 25, and 681 was denied again on Apr 5 with no item."""
    c = kind.conn
    usual(c, code="11102", paid=100, charge=200, **BC)
    tk = answered(c, 681, day="2026-03-20")
    written_off(c, 681, code="11102", payer=BC_EMA, reasons=(("CO", "97", "bundling"),), charges=20000, written=20000)
    posted(c, 681, tk)
    answered(c, 681, day="2026-04-05")
    bill_item(c, 681, "2026-03-20", status_changed_at="2026-03-25T15:00:00+00:00", **LET_GO)
    _a, got = every_list(kind)
    out("pa_same_bill", got)


def test_pb_write_off_past_its_window_beside_the_835s_line_inside_its_own(kind):
    """The reverse of ee6ef83's past-window test: bill 691 denied Mar 20 2026 (posted on line 681 the day EMA wrote it
    off: the write-off's window runs from Mar 20), and denied again on Sep 1 2026 (the 835's line's window runs from
    then). On 2028-04-01 the write-off is past its window and the 835's line inside its own."""
    c = kind.conn
    _w(c)
    answered(c, 691, day="2026-09-01")
    _a, got = every_list(kind, "2026-10-01")
    out("pb_inside_both", got)
    _a, got = every_list(kind, "2028-04-01")
    out("pb_wo_past", got)


def test_pc_two_other_bills_posted_on_the_line(kind):
    """Bills 691 and 692 (the same patient, date and code) were each denied, both checks posted by EMA on line 681."""
    c = kind.conn
    usual(c, code="11102", paid=100, charge=200, **BC)
    tk1 = answered(c, 691, day="2026-03-20")
    tk2 = answered(c, 692, day="2026-03-22")
    written_off(c, 681, code="11102", payer=BC_EMA, reasons=(("CO", "97", "bundling"),), charges=20000, written=20000)
    posted(c, 681, tk1)
    posted(c, 681, tk2, check="880000002")
    _a, got = every_list(kind)
    out("pc", got)


@pytest.mark.parametrize("state", ["listed", "decided", "closed_by_us"])
def test_pd_the_other_bills_item_in_each_state_with_no_own_item(kind, state):
    """Bill 691's item in Work now, let go on Mar 25 (stale), or closed by RemitWatch; nothing under bill 681."""
    c = kind.conn
    _w(c)
    kw = {"listed": {}, "decided": dict(status_changed_at="2026-03-25T15:00:00+00:00", **LET_GO),
          "closed_by_us": CLOSED_BY_US}[state]
    bill_item(c, 691, "2026-03-20", **kw)
    _a, got = every_list(kind)
    out(f"pd[{state}]", got)


def test_pe_own_bill_decided_current_and_the_other_bills_item_in_work_now(kind):
    """Bill 681's own item is current (the rules still raise it) and a person let it go; bill 691's item is in Work now.
    The write-off reads its own bill's decision first (held by reason); the 835's line under bill 691 is listed."""
    c = kind.conn
    _w(c)
    bill_item(c, 681, "2026-03-28", status="dismissed", work_state="done", status_changed_at="2026-03-30T15:00:00+00:00")
    bill_item(c, 691, "2026-03-20")
    a, got = every_list(kind)
    got["coverage"] = a.get("coverage")
    out("pe", got)
