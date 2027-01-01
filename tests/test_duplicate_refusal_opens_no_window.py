"""
A claim the payer denied, sent again and refused as a duplicate (reason 18): the refusal only says "we answered this already", so the
window to appeal still runs from the first answer (the owner's decision of 22 Dec 2026, question 6: kept as it was). The work
list, the item and the weekly check all date the money by that first answer, and the refusal makes no item of its own.
All data are invented.
"""
from __future__ import annotations

import os
import sys

import pytest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)

from remitwatch import selfcheck as sc, story  # noqa: E402
from tests.limits import every_limit_confirmed
from tests.test_sizes_and_rates import World, clean, clm, kind, sv  # noqa: E402,F401

DOS = "20260105"
CIGNA = {"payer": "CIGNA HEALTH AND LIFE INSURANCE COMPANY", "payer_id": "62308"}       # 180 days from its remittance
ENDS = "2026-07-14"             # 180 days from the first answer, Jan 15; from the refusal of Jun 20 it would be Dec 17


def denied_then_refused(w, carc: str, again: str) -> None:
    """A payer that pays 11102 $100.00. One line denied `carc` on Jan 15, the same claim sent again and refused on Jun 20."""
    w.remit(clean(100, 40, "11102", "150.00", "100.00"), "20260110", **CIGNA)
    for reason, day in ((f"CO*{carc}", "20260115"), (again, "20260620")):
        line = sv("11102", "150.00", "0", "0", "1", f"CAS*{reason}*150~", DOS)
        w.remit([clm("ZZ0009001C001", "1", "150.00", "0", line, i=9001, dos=DOS)], day, **CIGNA)


def _item(w) -> dict:
    rows = w.rows("procedure_code = '11102'")
    assert len(rows) == 1, [(f["signal"], f["carc"], f["payment_date"], f["status"]) for f in rows]
    return rows[0]


def _check(w, today: str) -> tuple[list, list, int]:
    """The weekly check's denials that day: missed, on a list, and how many past their window."""
    a = sc.self_audit(w.store.conn, today=today, force=True, why="weekly")
    lst = lambda name: [(x["key"].split("|")[2], x["cents"], x["deadline"]) for x in sc.audit_lists(w.store.conn, name, limit=1000)]
    return lst("gap"), lst("listed"), ((a.get("past_window") or {}).get("denials") or {}).get("n", 0)


@pytest.mark.parametrize("again", ["CO*18", "OA*18"])
@pytest.mark.parametrize("carc", ["50", "16", "97"])
def test_the_window_runs_from_the_first_answer(tmp_path, kind, carc, again):  # noqa: F811
    """Days after the refusal: one item, the first denial's, whose window closes 180 days from the first answer, in the list, in
    the item's words and in the weekly check."""
    w = World(tmp_path, kind)
    denied_then_refused(w, carc, again)
    w.run("2026-07-01")
    f = _item(w)
    assert (f["carc"], f["payment_date"], f["appeal_deadline"], f["work_state"]) == (carc, "2026-01-15", ENDS, "work_now")
    said = story.explain(w.store.conn, f["finding_id"], today="2026-07-01")["verdict"]["sentence"]
    assert "Jul 14, 2026" in said and "Dec 17, 2026" not in said, said
    assert _check(w, "2026-07-01") == ([], [("11102", 10000, ENDS)], 0)
    w.store.close()


@pytest.mark.parametrize("again", ["CO*18", "OA*18"])
def test_the_refusal_never_brings_an_expired_denial_back(tmp_path, kind, again, monkeypatch):  # noqa: F811
    """After Jul 14 the denial is past its window, though the refusal is six weeks old: no new item, and the weekly check counts
    the money as past its window, never as missed."""
    every_limit_confirmed(monkeypatch)
    w = World(tmp_path, kind)
    denied_then_refused(w, "50", again)
    w.run("2026-07-01")
    w.run("2026-08-03")
    f = _item(w)
    assert (f["payment_date"], f["appeal_deadline"], f["work_state"]) == ("2026-01-15", ENDS, "expired"), f["work_state"]
    assert _check(w, "2026-08-03") == ([], [], 1)
    w.store.close()
