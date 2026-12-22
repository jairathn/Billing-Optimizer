"""
The row's Due cell names the later window an item is open under the same way before and after a person's Started (the gate
review of the branch, r1left-8).

Past its own last day, a denial still open for a corrected claim says "Correct by Apr 1, 2027, late, in 91 days" on the
Worklist, and a corrected claim still open to dispute says "Dispute by". After a Started, the same row said only "Act by",
where release 1 had named an action: a biller could not tell from the list what may still go. The run stores the window and
its kind under every rule that keeps such an item on Work now (states.LATE_KIND_RULES), so the cell and Ask read them there
too. A decision not to appeal that a person confirms keeps "Decide by". Where the last analysis was before the item's own
last day, the run has not named the window, and the cell still says "Act by" (tests/test_appeal_own_limit_row.py).

Every claim, patient, payer and amount is invented. Detection runs on the server's store file and on the serverless host's
compact store, and the rows are the ones each host's own site serves.
"""
from __future__ import annotations

import datetime as dt

import pytest

from remitwatch import api_chat
from tests import test_dispute_after_corrected_limit as surgery
from tests.test_appeal_own_limit_row import _due_cell, _pin
from tests.test_corrected_claim_limit_late import LATE, VISIT, _item, _postop_visit
from tests.test_decided_no_appeal_words import NOTES, _noted
from tests.test_dispute_after_corrected_limit import _surgery_day
from tests.test_expected_amounts import World
from tests.test_late_started_step import _started
from tests.test_own_limit_on_the_pages import _site

HOSTS = ["server", "serverless"]
CASES = {"a corrected claim": (_postop_visit, _item, LATE, "Correct by", "Apr 1, 2027", "in 91 days"),
         "a dispute": (_surgery_day, surgery._item, surgery.LATE, "Dispute by", "Apr 6, 2027", "in 265 days")}


def _world(host: str, tmp_path) -> World:
    return World(tmp_path, "file" if host == "server" else "compact")


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("started", [False, True], ids=["untouched", "started"])
@pytest.mark.parametrize("case", CASES)
def test_the_due_cell_names_what_can_still_go_before_and_after_a_started(host, case, started, tmp_path, monkeypatch):
    build, find, day, verb, last, left = CASES[case]
    _pin(monkeypatch, day)
    w = _world(host, tmp_path)
    build(w)
    w.run(today=day)
    f = find(w)
    if started:
        f = _started(w, f, day)
    assert f["state_rule"] == ("person_started" if started else "open_late"), f["state_basis"]
    _c, _page, row = _site(w, host, tmp_path, monkeypatch, f, day)
    assert api_chat.due_words(row) == f"{verb}: late, {left}", api_chat.due_words(row)
    cell = _due_cell(row, day)
    if cell:
        assert (cell["l1"], cell["l2"]) == (f"{verb} {last}", f"late, {left}"), cell
        assert cell["twDue"] == row["closes_on"], cell


@pytest.mark.parametrize("host", HOSTS)
def test_a_decision_not_to_appeal_past_the_appeals_own_day_is_decided_by_the_day_a_corrected_claim_ends(host, tmp_path, monkeypatch):
    """The row asks for the person's decision, as it does before the appeal closes, never for the corrected claim itself."""
    day = "2026-09-20"
    _pin(monkeypatch, day)
    w = _world(host, tmp_path)
    _postop_visit(w)
    _noted(w, tmp_path, claim=VISIT, code="99214", charge=210, svc=dt.date(2026, 4, 1), posted=dt.date(2026, 5, 12),
           note=NOTES["no appeal rights"], on=dt.date(2026, 6, 5))
    w.run(today=day)
    f = _item(w)
    assert (f["work_state"], f["state_rule"], f["late_kind"]) == ("work_now", "decided_no_appeal", "corrected"), f["state_basis"]
    _c, _page, row = _site(w, host, tmp_path, monkeypatch, f, day)
    assert api_chat.due_words(row) == "Act by: late, in 193 days", api_chat.due_words(row)
    cell = _due_cell(row, day)
    if cell:
        assert (cell["l1"], cell["l2"]) == ("Decide by Apr 1, 2027", "late, in 193 days"), cell


@pytest.mark.parametrize("rule", ["open_late", "person_started"])
def test_a_started_row_open_under_two_later_windows_names_the_nearer_one_too(rule):
    """The last day the counts use leads, and the nearer window stands beside it, whatever the rule (docs/OPERATIONS.md)."""
    row = {"finding_id": "F1", "signal": "EM_BUNDLED_MOD24", "actionable": "appeal", "carc": "97", "status": "in_progress", "work_state": "work_now",
           "state_rule": rule, "appeal_deadline": "2026-01-05", "legal_deadline": None, "late_until": "2026-12-18", "late_kind": "corrected",
           "closes_on": "2027-03-20", "state_basis": "Past its own deadline"}
    cell = _due_cell(row, "2026-12-10")
    if cell:
        assert (cell["l1"], cell["l2"]) == ("Act by Mar 20, 2027", "late, in 100 days; correct by Dec 18 first"), cell
