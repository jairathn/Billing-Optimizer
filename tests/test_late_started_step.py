"""
A person's Started on an item open only under a later window keeps that window's words and day in the item's step (the
release review of 15 Dec 2026, story_export-2).

Past an appeal's window to appeal and inside its payer's corrected-claim limit, the item is open only under that limit
(open_late, late window 'corrected'): its step says "Do not appeal: ... A corrected claim can still go until Apr 1, 2027",
dated Apr 1, 2027. A biller presses Started and the next analysis runs: the rule is the person's (person_started), the late
window is still the corrected claim's, and the route, the row, the export and Ask all still work and date it by that window
(states.LATE_KIND_RULES). But the drawer's step read the later window under open_late and medicare_open only
(story.LATE_RULES): it lost the "Do not appeal" words and was dated by our target, which had passed ("By Aug 8, 2026
(passed)"). A biller reading the drawer saw only passed dates and could let a recoverable corrected claim go. The same held
for an appeal past its own deadline inside the payer's dispute window: after a Started its step fell back to the passed
deadline.

Now the step reads the later window under the same rules route_of does (story.LATE_RULES is states.LATE_KIND_RULES).

Every claim, patient, payer and amount here is invented (tests/test_corrected_claim_limit_late's post-op visit, tests/
test_story's Blue Cross denial). Detection runs on the server's store file and on the compact store the serverless cycle
builds; the dashboard's copy gives the same step.
"""
from __future__ import annotations

import pytest

from remitwatch import states, story
from tests.test_corrected_claim_limit_late import LATE, _item, _postop_visit
from tests.test_expected_amounts import World
from tests.test_story import _env  # noqa: F401  (test_story's own setting for its Blue Cross world, used by the last test)

KINDS = ["file", "compact"]


def _started(w: World, f: dict, today: str) -> dict:
    """A biller presses Started on the item, and the next analysis runs on the same day."""
    from remitwatch import actions
    assert actions.apply_status(w.store.conn, f["finding_id"], "in_progress", actor="Biller One", at=today + "T15:00:00+00:00")
    w.store.conn.commit()
    w.run(run_id="r2", today=today)
    return dict(w.store.conn.execute("SELECT * FROM findings WHERE finding_id=?", (f["finding_id"],)).fetchone())


def test_the_step_reads_a_later_window_under_every_rule_route_of_reads_it_under():
    assert set(story.LATE_RULES) == set(states.LATE_KIND_RULES)


@pytest.mark.parametrize("kind", KINDS)
def test_a_started_corrected_claim_keeps_the_later_windows_words_and_day_in_its_step(tmp_path, kind):
    """The review's case: the post-op visit past the plan's window to appeal (Sep 12, 2026), inside its corrected-claim year
    (Apr 1, 2027), Started by a biller and analysed again. The step still says not to appeal and is dated by the corrected-
    claim limit, as before the Started and as the row, the export and Ask date it."""
    from remitwatch import api
    w = World(tmp_path, kind)
    _postop_visit(w)
    w.run(today=LATE)
    before = _item(w)
    assert (before["state_rule"], before["late_kind"]) == ("open_late", "corrected"), before["state_basis"]
    b = story.next_step(w.store.conn, before["finding_id"], today=LATE)
    assert b["deadline"] == "2027-04-01" and b["action"].startswith("Do not appeal:"), (b["deadline"], b["action"])
    f = _started(w, before, LATE)
    try:
        assert (f["state_rule"], f["late_kind"], f["closes_on"]) == ("person_started", "corrected", "2027-04-01"), f["state_basis"]
        assert api.file_by_day(f, LATE) == "2027-04-01"
        nxt = story.next_step(w.store.conn, f["finding_id"], today=LATE)
        assert nxt["route"] == "corrected", nxt["route"]
        assert nxt["deadline"] == "2027-04-01", (nxt["deadline"], nxt["deadline_basis"] if "deadline_basis" in nxt else None)
        assert nxt["action"].startswith("Do not appeal: Anthem / BCBS Medicaid's window to appeal closed on Sep 12, 2026. A corrected "
                                        "claim can still go until Apr 1, 2027"), nxt["action"]
        assert "build_packet" not in nxt["buttons"], nxt["buttons"]
    finally:
        w.store.close()


def test_the_dashboards_copy_gives_the_same_started_step(tmp_path):
    """The serverless dashboard's copy of the analysed store gives the same step and day after the Started."""
    from tests.test_story import dashboard_copy
    w = World(tmp_path, "file")
    _postop_visit(w)
    w.run(today=LATE)
    f = _started(w, _item(w), LATE)
    server = story.next_step(w.store.conn, f["finding_id"], today=LATE)
    copy = dashboard_copy(w.store, tmp_path)
    there = story.next_step(copy.conn, f["finding_id"], today=LATE)
    assert (there["deadline"], there["action"]) == (server["deadline"], server["action"])
    assert there["deadline"] == "2027-04-01" and there["action"].startswith("Do not appeal:"), there["action"]
    copy.close()
    w.store.close()


def test_a_started_appeal_inside_the_payers_dispute_window_keeps_that_window_in_its_step(store, ledger, tmp_path):
    """The general case (test_story's M1 world): an appeal past its own deadline (Apr 20, 2026) inside Anthem's two-year
    dispute window (Mar 28, 2028). A biller's Started kept the route but dated the step by the passed deadline and dropped
    the words naming the open window."""
    from tests.test_story import TODAY, auto_writeoff_world, event
    auto_writeoff_world(store, ledger, tmp_path, reason=("CO", "50"), signal="DENIED_MEDICAL_NECESSITY", carc="50", appeal_deadline="2026-04-20")
    event(store, "F1", "manual", at="2026-04-28T09:00:00", frm="open", to="in_progress", actor="Biller One")
    store.conn.execute("UPDATE findings SET status='in_progress', status_changed_at='2026-04-28'")
    store.conn.commit()
    out = story.explain(store.conn, "F1", ledger=ledger, today=TODAY)
    n = out["next_step"]
    assert out["state"]["rule"] == "person_started", out["state"]["rule"]
    assert (n["deadline"], n["route"]) == ("2028-03-28", "appeal"), (n["deadline"], n["route"], n["action"])
    assert n["action"].startswith("Its own deadline passed on Apr 20, 2026; the payer's dispute window is open until Mar 28, 2028"), n["action"]


@pytest.fixture
def store(tmp_path):
    from tests.test_story import new_store
    s = new_store(str(tmp_path / "store.sqlite"))
    yield s
    s.close()


@pytest.fixture
def ledger(tmp_path):
    from remitwatch import ema_ledger as el
    lg = el.Ledger.open(str(tmp_path / "ema_ledger.sqlite"))
    yield lg
    lg.close()
