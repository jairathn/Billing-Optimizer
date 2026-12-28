"""A refusal a person appealed, that Medicare approved again on a check of $0.00 and paid by an entry on a later check: every
figure of money paid back says the $120.00 once.

Every name, claim id, insurer's number, trace and amount here is invented. Both kinds of store."""
from __future__ import annotations

import os
import sys
from datetime import datetime

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import actions, api, cloud, detect, report, results, runtime  # noqa: E402
from tests.test_activity import PW  # noqa: E402
from tests.test_medicare_gives_money_back import C, World, approved, others, paid_then_withheld, usual, withheld  # noqa: E402


@pytest.fixture(params=["file", "compact"])
def kind(request):
    return request.param


def on(monkeypatch, day: str) -> str:
    """The clock of the run and of the pages, set to noon of `day`."""
    now = datetime.fromisoformat(day + "T16:00:00+00:00")

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now.astimezone(tz) if tz else now.replace(tzinfo=None)
    monkeypatch.setenv("REMITWATCH_TODAY", day)
    monkeypatch.setattr(runtime, "_utc_now", lambda: now)
    monkeypatch.setattr(detect, "datetime", Clock)
    return day


def pages(w: World, kind: str, monkeypatch) -> tuple[int, int]:
    """(cents Progress says were paid back, cents Results says came back)."""
    from fastapi.testclient import TestClient
    db = str(w.tmp / "s.sqlite")
    if kind == "compact":
        db = str(w.tmp / f"copy{w.n}.sqlite")
        cloud.build_serving(w.store.conn, db)
    monkeypatch.setattr(api, "DB_PATH", db)
    monkeypatch.setattr(api, "PASSWORD", PW)
    monkeypatch.setattr(api, "USERNAME", "oda")
    monkeypatch.delenv("REMITWATCH_MODE", raising=False)
    c = TestClient(api.app)
    progress = c.get("/api/progress", auth=("oda", PW)).json()
    got = c.get("/api/results", auth=("oda", PW)).json()
    return sum(r["recovered_cents"] for r in progress["pipeline"] if r["status"] == "resolved"), got["money"]["returned_cents"]


def test_money_that_came_by_an_entry_is_in_every_figure_of_money_paid_back(tmp_path, kind, monkeypatch):
    w = World(tmp_path, kind)
    usual(w), paid_then_withheld(w)
    w.run("r1", today=on(monkeypatch, "2026-05-20"))
    refusal = w.one(f"patient_control_number = '{C}'")
    assert (refusal["category"], refusal["status"], refusal["shortfall_cents"]) == ("bundling", "open", 12000), refusal
    actions.apply_status(w.store.conn, refusal["finding_id"], "appealed", actor="oda", at="2026-05-21T12:00:00")
    w.store.conn.commit()
    approved(w)
    w.run("r2", today=on(monkeypatch, "2026-06-20"))
    w.remit([others(5)], "20260702", [("WO", withheld(3), -120.0)], amount="240.00")
    w.run("r3", today=on(monkeypatch, "2026-07-10"))
    results.refresh(w.store.conn, today="2026-07-10")
    w.store.conn.commit()
    assert {r["status"] for r in w.rows(f"patient_control_number = '{C}'")} == {"resolved"}
    # the week's email: the row "Paid" of the items by status
    mail = report.build_report(w.store)
    paid = [line for line in mail.split("\n") if line.startswith("| Paid ")]
    progress, returned = pages(w, kind, monkeypatch)
    said = {"Results, what came back": returned, "Progress, paid back": progress, "the weekly email": paid}
    assert said == {"Results, what came back": 12000, "Progress, paid back": 12000, "the weekly email": ["| Paid | 1 | $120 |"]}, said
