"""Medicare takes a payment back (a reversal and nothing else), a person works the takeback, Medicare approves the claim again on a
check of $0.00, and the money comes by an entry on a later check. $120.00 came once: the claim's items count it once, and the one
closed by the approval says, as every refusal so closed does, that the check it names brought no money and where the money came.

Every name, claim id, insurer's number, trace and amount here is invented. Both kinds of store."""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import actions  # noqa: E402
from tests.test_medicare_gives_money_back import C, FULL, World, names, others, reversed_only, usual, visit, withheld  # noqa: E402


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
