"""Medicare takes a payment back (a reversal and nothing else), a person works the takeback, Medicare approves the claim again on a
check of $0.00, and the money comes by an entry on a later check. $120.00 came once: the claim's items count it once, and the one
closed by the approval says, as every refusal so closed does, that the check it names brought no money and where the money came.

Every name, claim id, insurer's number, trace and amount here is invented. Both kinds of store."""
from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import actions, story  # noqa: E402
from tests.test_medicare_gives_money_back import (  # noqa: E402
    C, FULL, LATER, World, approved, names, others, paid_then_withheld, reversed_only, usual, visit, withheld)
from tests.test_rv_check_pattern_dates import _page  # noqa: E402


@pytest.fixture(params=["file", "compact"])
def kind(request):
    return request.param


@pytest.mark.parametrize("pressed", ["in_progress", "appealed"])
def test_money_that_came_back_once_is_counted_once(tmp_path, kind, pressed):
    w = World(tmp_path, kind)
    usual(w), reversed_only(w, ("20260515", "WO", 120.0))
    w.run("r1", today="2026-05-20")
    first = w.takeback()
    actions.apply_status(w.store.conn, first["finding_id"], pressed, actor="oda", at="2026-05-21T12:00:00")
    w.store.conn.commit()
    w.remit([visit("1", FULL, 3)], "20260615", [("J1", names(2), 120.0)], amount="0.00")     # approved again: a check of $0.00
    w.run("r2", today="2026-06-20")
    w.remit([others(5)], "20260702", [("WO", withheld(3), -120.0)], amount="240.00")         # and the money, on another check
    w.run("r3", today="2026-07-10")
    items = w.rows(f"patient_control_number = '{C}' AND COALESCE(stale, 0) = 0")
    assert {f["status"] for f in items} == {"resolved"}, items
    told = [(f["finding_id"][:6], f["recovered_cents"], f["recovered_date"], f["auto_note"]) for f in items]
    assert sum(f["recovered_cents"] or 0 for f in items) == 12000, told
    assert all("2026-07-02" in f["auto_note"] for f in items), told


def test_an_appeal_that_worked_is_no_open_work_while_its_payment_is_followed_on_its_own_item(tmp_path, kind):
    """A biller sent the refusal's appeal, and Medicare approved the claim and held the payment back. "The payer paid $120.00: mark it Paid" said that
    money came which did not. The appeal is over; the payment is followed on its own item, first waiting and then as a call, and what
    comes is counted once."""
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w)
    w.run("r1", today="2026-05-20")
    actions.apply_status(w.store.conn, w.one(f"patient_control_number = '{C}'")["finding_id"], "appealed", actor="Biller One", at="2026-05-21T15:00:00+00:00")
    w.store.conn.commit()
    approved(w)
    for run, today, money in (("r2", "2026-06-20", ("waiting", "approved_no_payment_yet")), ("r3", LATER, ("work_now", "approved_not_paid"))):
        w.run(run, today=today)
        refusal = w.one(f"patient_control_number = '{C}' AND signal <> 'TAKEBACK'")
        assert (refusal["status"], refusal["work_state"], refusal["state_rule"]) == ("appealed", "done", "approved_on_its_own_item"), refusal["state_basis"]
        assert "mark it Paid" not in refusal["state_basis"] and "$120.00" in refusal["state_basis"], refusal["state_basis"]
        got = story.explain(w.store.conn, refusal["finding_id"], today=today)
        assert "mark it paid" not in json.dumps(got).lower(), got
        step = (got.get("explain") or got)["next_step"]["action"]
        assert step.startswith("Nothing to do: ") and "followed on its own item" in step and "Paid on a later" not in step, step
        takeback = w.takeback(C)
        assert (takeback["work_state"], takeback["state_rule"]) == money, takeback["state_basis"]
    w.remit([others(5)], "20261221", [("WO", withheld(3), -120.0)], amount="240.00")
    w.run("r4", today="2026-12-23")
    assert {(r["signal"] == "TAKEBACK", r["work_state"], r["recovered_cents"]) for r in w.rows(f"patient_control_number = '{C}'")} == {
        (True, "done", 0), (False, "done", 12000)}


def test_the_drawer_says_where_the_money_is_counted(tmp_path):
    """One amount came for two items of a service, and one of them counts it: the other's drawer said "Paid $0.00"."""
    item = lambda cents, ev: {"finding_id": "a" * 24, "signal": "TAKEBACK", "status": "resolved", "shortfall_cents": 12000,      # noqa: E731
                              "recovered_cents": cents, "recovered_date": "2026-07-02", "evidence": ev}
    there, here = _page(tmp_path, "2026-07-10", [item(0, {"recovery_counted_elsewhere": True}), item(12000, {})])
    assert "Paid counted on another item of this service" in there["drawer"] and "$0.00" not in there["drawer"], there["drawer"]
    assert "Paid $120.00 on 2026-07-02" in here["drawer"], here["drawer"]
