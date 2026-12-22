"""
The Data tab's and Ask's count of claims to a Medicaid plan kept on the Work now list for a person's check (the release
review's patient-2).

The panel ("They stay on the Work now list"), Ask's claims_to_medicaid_kept_for_a_check and docs/OPERATIONS.md count the
claims to a Medicaid plan after another payer whose own rate finds nothing owed, kept listed for a person to check the
plan's answer. Detection counted each one as it emitted it, before the states were decided, so a claim a person let go (or
one expired, or decided) stayed in the count, and the count never fell when billers did the check. The figure is now read
from the items as their states left them: the ones on Work now.

Every patient, claim, payer, code and amount is invented (the builders of tests/test_list_never_answered.py); each test runs
detection on the server's file store and on the compact in-memory image the serverless site builds.
"""
from __future__ import annotations

import pytest

from remitwatch import actions, ask_status, selfcheck
from tests import ema_fixtures as F
from tests.test_837_sends import KINDS
from tests.test_gap_unseen import _run
from tests.test_list_never_answered import TODAY, m1_world


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("then", ["let_go", "started"])
def test_a_claim_a_person_let_go_is_no_longer_counted_as_kept_on_the_list(tmp_path, kind, monkeypatch, then):
    """The judges' claim: the plan's own rate finds $0 owed on the $43.00 share, kept on Work now for a check and counted with
    its $43.00. A person checks the plan's answer and lets it go: the next run's panel and Ask count nothing, as the item is
    off the list. A person's Started keeps it on Work now, and counted."""
    s, lg = m1_world(tmp_path, kind, monkeypatch)
    _det, listed, _unseen = _run(s, lg, today=TODAY)
    cid = F.claim_id(77)
    assert listed[cid]["work_state"] == "work_now", listed[cid]
    assert selfcheck.panel(s.conn).get("medicaid_nothing_owed") == {"n": 1, "cents": 4300}
    fid = s.conn.execute("SELECT finding_id FROM findings WHERE patient_control_number = ? AND signal = 'NO_ANSWER'", (cid,)).fetchone()[0]
    status, note = ("dismissed", "the plan's $0 answer came: adjusted off in EMA") if then == "let_go" else ("in_progress", "checking the plan")
    assert actions.apply_status(s.conn, fid, status, note, None, "Biller One", at="2026-06-01T15:00:00+00:00")
    s.conn.commit()
    _det, listed, _unseen = _run(s, None, today="2026-06-02")
    panel = selfcheck.panel(s.conn)
    money = ask_status._money(panel)
    if then == "let_go":
        assert listed[cid]["work_state"] == "accepted", listed[cid]
        assert panel.get("medicaid_nothing_owed") is None, panel.get("medicaid_nothing_owed")
        assert money["claims_to_medicaid_kept_for_a_check"] is None, money
        assert not any("Claims to a Medicaid plan" in x for x in panel["lines"]), panel["lines"]
    else:
        assert listed[cid]["work_state"] == "work_now", listed[cid]
        assert panel.get("medicaid_nothing_owed") == {"n": 1, "cents": 4300}, panel.get("medicaid_nothing_owed")
        assert money["claims_to_medicaid_kept_for_a_check"]["claims"] == 1, money
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_claim_marked_sent_leaves_the_count_at_once_and_one_reopened_comes_back(tmp_path, kind, monkeypatch):
    """The gate review of the branch, r1left-10: Biller One marks the $43.00 claim Sent after the newest run. Every list reads
    it as Waiting from that moment (a status a person set since the run decides), while the panel still counted it on Work
    now until the next run. To do puts it back on Work now, and in the count. The next run's own state then stands, on the
    store and on the dashboard's copy of it."""
    import datetime as dt

    from tests.test_story import dashboard_copy

    def count(conn):
        return selfcheck.panel(conn).get("medicaid_nothing_owed")

    s, lg = m1_world(tmp_path, kind, monkeypatch)
    _run(s, lg, today=TODAY)
    fid = s.conn.execute("SELECT finding_id FROM findings WHERE patient_control_number = ? AND signal = 'NO_ANSWER'",
                         (F.claim_id(77),)).fetchone()[0]
    one = {"n": 1, "cents": 4300}
    assert count(s.conn) == one
    run = dt.datetime.fromisoformat(s.conn.execute("SELECT MAX(started_at) FROM detection_runs").fetchone()[0])

    def mark(status: str, hours: int) -> None:
        assert actions.apply_status(s.conn, fid, status, "a person's note", None, "Biller One", at=(run + dt.timedelta(hours=hours)).isoformat())
        s.conn.commit()

    mark("appealed", 1)
    assert s.conn.execute("SELECT status, work_state FROM findings WHERE finding_id = ?", (fid,)).fetchone()[:] == ("appealed", "work_now")
    assert count(s.conn) is None, count(s.conn)
    assert ask_status._money(selfcheck.panel(s.conn))["claims_to_medicaid_kept_for_a_check"] is None
    copy = dashboard_copy(s, tmp_path)
    assert count(copy.conn) is None, count(copy.conn)
    copy.close()
    mark("open", 2)
    assert count(s.conn) == one, count(s.conn)
    # an item the run had waiting, started since: on Work now again, and counted
    s.conn.execute("UPDATE findings SET work_state = 'waiting' WHERE finding_id = ?", (fid,))
    mark("in_progress", 3)
    assert count(s.conn) == one, count(s.conn)
    # with no newer status the state the run stored decides: Sent before the run and put back on Work now by it is counted
    s.conn.execute("UPDATE findings SET status = 'appealed', status_changed_at = ?, work_state = 'work_now' WHERE finding_id = ?",
                   ((run - dt.timedelta(days=60)).isoformat(), fid))
    assert count(s.conn) == one, count(s.conn)
    s.conn.execute("UPDATE findings SET work_state = 'waiting' WHERE finding_id = ?", (fid,))
    assert count(s.conn) is None, count(s.conn)
    s.close()
