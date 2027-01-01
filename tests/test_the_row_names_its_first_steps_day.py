"""A row's Due cell names the last day its money can be asked for. Where the first step on its own page ends earlier (a Medicare reopening in January, its
appeal in April), the cell says both: on 1 January 2027 twenty-one rows named only the later day. Invented data only."""
from __future__ import annotations

import sqlite3

import pytest

from remitwatch.insights import first_by
from tests.conftest import _own_scratch_folder  # noqa: F401
from tests.test_merge_last_day import _day, _due, _short, _site, _world, site_world  # noqa: F401
from tests.test_skin_subs import _items

NOW, LAST = "2026-12-28", "2027-04-04"


@pytest.mark.parametrize("step, last, want", [
    ("Ask Medicare for a reopening by Jan 14, 2027. Else appeal by Apr 4, 2027.", LAST, "2027-01-14"),
    ("Correct the charge on 2 claims, the first by Mar 16, 2027 (up to $100.00).", LAST, "2027-03-16"),
    ("Dispute the denial by Apr 4, 2027.", LAST, None),                             # the row's own day
    ("Dispute the denial by Jun 1, 2027.", LAST, None),                             # a later one
    ("Its limit passed on Dec 1, 2026; ask by Dec 2, 2026.", LAST, None),           # a day that is over
    ("Its answer of Jan 14, 2027 is posted: read it.", LAST, None),                 # a day that is no limit
    ("Ask by Dec 28, 2026.", LAST, NOW),                                            # today
    ("Ask for a reopening by Jan 14, 2027.", None, None),                           # a row with no day of its own
    (None, LAST, None), ("", LAST, None), ("Ask by Foo 14, 2027.", LAST, None),
])
def test_the_day_is_the_first_one_the_step_names_as_a_limit(step, last, want):
    assert first_by(step, last, NOW) == want


def row(**more) -> dict:
    return {"finding_id": "a" * 24, "signal": "DENIED_PLAN_EXCLUSION", "category": "denial", "actionable": "appeal", "status": "open", "work_state": "work_now",
            "state_rule": "open", "appeal_deadline": _day(97), "deadline_basis": "Its appeal", "shortfall_cents": 5550, **more}


def test_the_due_cell_says_both_days(tmp_path):
    both, near, plain, over, check = _due([row(first_by=_day(17)), row(first_by=_day(3)), row(), row(first_by=_day(-1)),
                                           row(first_by=_day(17), state_rule="corrected_denied_again")], tmp_path)
    assert both["l1"].endswith(_short(_day(97))) and both["l2"] == f"first step by {_short(_day(17))}" and both["cls"] == "", both
    assert f"Its first step has to be done by {_short(_day(17))}. " in both["title"], both["title"]
    assert near["l2"] == f"first step by {_short(_day(3))}" and near["cls"] == "due-now", near
    assert plain["l2"] == "in 97 days" and over["l2"] == "in 97 days" and "first step" not in plain["title"] + over["title"], (plain, over)
    assert f"first step by {_short(_day(17))}" in check["l2"], check


@pytest.mark.parametrize("mode", ["server", "serverless"])
def test_the_list_sends_it(site_world, tmp_path, tmp_path_factory, monkeypatch, mode):  # noqa: F811
    c = sqlite3.connect(f"file:{site_world}?mode=ro", uri=True)
    fid, = c.execute("SELECT finding_id FROM findings WHERE work_state = 'work_now' AND category = 'denial' ORDER BY finding_id LIMIT 1").fetchone()
    c.close()
    months = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
    said = lambda d: f"{months[int(d[5:7]) - 1]} {int(d[8:])}, {d[:4]}"           # noqa: E731
    world = _world(site_world, tmp_path_factory, f"first_{mode}", [
        ("UPDATE findings SET state_rule = 'open', appeal_deadline = ?, legal_deadline = NULL, page_step = ?, page_step_to = ? WHERE finding_id = ?",
         (_day(97), f"Ask for a reopening by {said(_day(17))}.", _day(17), fid))])
    site = _site(world, tmp_path, monkeypatch, mode)
    rows = {r["finding_id"]: r for r in _items(site, state="work_now")["items"]}
    assert rows[fid]["first_by"] == _day(17) and rows[fid]["page_step"].startswith("Ask for a reopening"), rows[fid]
    assert not [r for k, r in rows.items() if k != fid and r.get("first_by")]
