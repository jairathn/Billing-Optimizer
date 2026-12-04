"""Review rvE4-3: a put-back an older release saved still counted as work on the scoreboard, while Today left it out.

The release brief's item (b): "Put it back on the list" wrote 'manual' lines (the report's own status line and the
put-back's) that the scoreboard counted as work; make them not count, and the scoreboard, Today and the weekly email must
agree on it. The branch changed mistakes.apply_undo so a NEW put-back relabels both lines ('undone' and 'undo'). The lines
a put-back saved before (two 'manual' lines) stayed as they were: Today left both out (mistakes.report_event_sql finds them
by their words and the moments item_reports keeps), while the scoreboard (its week row, the list it opens, the Since line),
Results (results.work_of), Who is working (api.people) and the weekly email's "items worked" still counted the item as
worked. Reports reached main in the night of 1 to 2 Dec 2026, so every such line is in a week that has not frozen yet.

Now detect.ensure_schema relabels them (mistakes.relabel_older_put_backs), once, as a put-back is relabeled now: at a
server's start and at the start of every run on both hosts (a Detector, a serverless run after it loads the store). The
put-back below saves what mistakes.apply_undo saved at the parent d732590: a person's status line back to the status before
the report, with the put-back's words (UNDO_NOTE), and the report marked undone in item_reports.

Every patient, claim, payer, person and amount is invented (the builders of tests/test_results.py, tests/test_rv_g1_undo.py
and tests/test_status_and_sends.py, the helpers of tests/test_rv_e4_undo_work.py); the store fixture of
tests/test_scoreboard_year.py runs a test on the file store and the compact in-memory image, the kind fixture of
tests/test_rv_g1_undo.py too.
"""
from __future__ import annotations

import json
import sqlite3
import time
from datetime import datetime, timedelta, timezone

import pytest

from remitwatch import actions, cloud, detect, hindsight, insights, mistakes, results, runtime
from remitwatch.detect import Detector
from tests.test_cloud import box, cycle, raw_conn  # noqa: F401  (box is a fixture)
from tests.test_results import _env, denial  # noqa: F401  (_env: the practice in US Eastern time)
from tests.test_rv_e4_undo_work import ONE, TODAY, TWO, WEEK, _at, _email_worked, _history, _undo_of, _worked
from tests.test_rv_g1_undo import T0, _analysed, _api_world, kind  # noqa: F401  (kind is a fixture)
from tests.test_scoreboard_year import store  # noqa: F401  (the file store and the compact image)


def _put_back_as_saved_before_this_branch(c, fid: str, actor: str, at: str) -> None:
    """'Put it back on the list' as mistakes.apply_undo saved it at d732590: the status before the report comes back by a
    person's status line with the put-back's words, and the report is marked undone (the state columns are left out: they
    do not bear on work)."""
    rid, reason, before = c.execute("SELECT report_id, reason, status_before FROM item_reports WHERE finding_id=? "
                                    "AND ended_at IS NULL ORDER BY reported_at DESC LIMIT 1", (fid,)).fetchone()
    assert actions.apply_status(c, fid, before if before in actions.STATUSES else "open",
                                f'{mistakes.UNDO_NOTE}: the report "{mistakes.label(reason)}" was taken back',
                                None, actor, at, mistakes.status_of(reason), None)
    c.execute("UPDATE item_reports SET undone_at=?, undone_by=?, ended_at=?, ended_how='undone' WHERE report_id=?",
              (at, actor, at, rid))
    c.commit()


@pytest.mark.parametrize("reason", ["paid", "worked_waiting"])
def test_a_put_back_saved_before_this_branch_is_no_work_on_the_scoreboard_as_on_today(store, monkeypatch, reason):
    """Biller One reports F1 listed by mistake (Already paid, or Already worked and waiting on the payer) and Biller Two
    puts it back a minute later, on the release before this branch. Biller Two also sent F2. Today counts the one item
    really sent (F2); the scoreboard, Results and the weekly email count F1 as worked too."""
    f1, _ = denial(store, 1)
    f2, _ = denial(store, 2)
    c = store.conn
    assert actions.apply_status(c, f2, "appealed", "Appeal mailed (invented)", None, TWO, _at(10), "open")
    assert mistakes.apply_report(c, {"finding_id": f1, "reason": reason, "note": "Invented note", "actor": ONE,
                                     "at": _at(0), "seen": "open"})
    c.commit()
    _put_back_as_saved_before_this_branch(c, f1, TWO, _at(60))
    # as the older release left the history: the report's line and the put-back's, both a person's status line
    assert [r[0] for r in c.execute("SELECT kind FROM finding_events WHERE finding_id=? ORDER BY id", (f1,))] == ["manual", "manual"]
    detect.ensure_schema(c)             # what a server's start and every run (both hosts) do first
    # Today leaves the report and its put-back out: one item sent this week (F2)
    assert insights.done(c, TODAY)["week_n"] == 1
    # the scoreboard (week row, its list and the Since line) must agree with Today: F1 was nobody's work
    assert _worked(c) == {f2}, ("the scoreboard counts a put-back saved before this branch as work", _worked(c))
    assert "items worked: 1 item (" in _email_worked(store, monkeypatch)
    assert results.work_of(c, [f1])[f1] == [], results.work_of(c, [f1])[f1]
    assert hindsight._acted_since(c, {f1: WEEK}) == set()
    # the history still shows both, as a put-back is written now: the report's line undone, the put-back's an Undo of it
    lines = _history(c, f1)
    assert [(k, a, (n or "").split(":")[0]) for k, a, n in lines] == [("undone", ONE, mistakes.REPORT_NOTE),
                                                                       ("undo", TWO, mistakes.UNDO_NOTE)], lines
    ids = [r[0] for r in c.execute("SELECT id FROM finding_events WHERE finding_id=? ORDER BY id", (f1,))]
    assert _undo_of(c, ids[0])["was"] == "manual"
    # nothing for safe mode to put back: the item may have changed since an older release saved the put-back
    assert _undo_of(c, ids[1])["line"] == ids[0] and _undo_of(c, ids[1])["restored"] is None
    # once only: the next start finds nothing to relabel and changes nothing
    detect.ensure_schema(c)
    assert mistakes.relabel_older_put_backs(c) == 0 and _history(c, f1) == lines
    assert [tuple(r) for r in c.execute("SELECT kind FROM finding_events WHERE finding_id=?", (f2,))] == [("manual",)]


def test_the_next_run_takes_back_the_day_an_older_put_back_left_among_the_work_days(tmp_path, kind, monkeypatch):
    """Both kinds of store. Biller One reports an item Already worked, waiting on the payer; a run reads the report's Sent
    and keeps its day among the item's work days; Biller Two puts it back on the release before this one. The next run (its
    Detector relabels the older put-back as it starts) leaves no day of work and no "Marked Sent", as for a put-back now."""
    monkeypatch.setenv("REMITWATCH_MODE", "server")
    s, fid = _analysed(tmp_path, kind)
    c = s.conn
    assert mistakes.apply_report(c, {"finding_id": fid, "reason": "worked_waiting", "actor": ONE, "at": T0, "seen": "open"})
    c.commit()
    Detector(s, run_id="r2", today="2026-08-21").run()
    days = c.execute("SELECT work_days FROM findings WHERE finding_id=?", (fid,)).fetchone()[0]
    assert "2026-08-20" in json.loads(days or "[]"), days
    _put_back_as_saved_before_this_branch(c, fid, TWO, "2026-08-21T16:00:00+00:00")
    assert [k for k, _a, _n in _history(c, fid) if k in ("manual", "undone", "undo")] == ["manual", "manual"]
    Detector(s, run_id="r3", today="2026-08-22").run()
    assert [k for k, _a, _n in _history(c, fid) if k in ("manual", "undone", "undo")] == ["undone", "undo"]
    ws, basis, days = c.execute("SELECT work_state, state_basis, work_days FROM findings WHERE finding_id=?", (fid,)).fetchone()
    assert ws == "work_now" and "Marked Sent" not in (basis or ""), (ws, basis)
    assert "2026-08-20" not in json.loads(days or "[]"), days
    assert results.work_of(c, [fid])[fid] == []
    sb = results.scoreboard(c, "2026-08-22")
    assert next(w for w in sb["weeks"] if w["week"] == "2026-08-17")["worked_n"] == 0
    s.close()


def test_a_put_back_to_sent_an_older_run_read_as_a_sent_leaves_no_day_of_work(tmp_path, kind, monkeypatch):
    """Both kinds of store. Biller Two sent the appeal on 20 Aug; Biller One reported the item Already paid and put it back
    the next day on the release before this one, back to Sent. A run of that release read the put-back as a new Sent and
    kept its day (21 Aug) among the item's work days. The next run takes that day back and keeps Biller Two's own day."""
    monkeypatch.setenv("REMITWATCH_MODE", "server")
    s, fid = _analysed(tmp_path, kind)
    c = s.conn
    assert actions.apply_status(c, fid, "appealed", "Appeal mailed (invented)", None, TWO, "2026-08-20T14:00:00+00:00", "open")
    assert mistakes.apply_report(c, {"finding_id": fid, "reason": "paid", "actor": ONE, "at": T0, "seen": "appealed"})
    c.commit()
    _put_back_as_saved_before_this_branch(c, fid, ONE, "2026-08-21T16:00:00+00:00")
    with monkeypatch.context() as m:        # a run of the release before: it relabels nothing
        m.setattr(mistakes, "relabel_older_put_backs", lambda conn: 0)
        Detector(s, run_id="r2", today="2026-08-22").run()
    days = json.loads(c.execute("SELECT work_days FROM findings WHERE finding_id=?", (fid,)).fetchone()[0] or "[]")
    assert {"2026-08-20", "2026-08-21"} <= {str(d)[:10] for d in days}, days
    Detector(s, run_id="r3", today="2026-08-23").run()
    days = {str(d)[:10] for d in json.loads(c.execute("SELECT work_days FROM findings WHERE finding_id=?", (fid,)).fetchone()[0] or "[]")}
    assert "2026-08-20" in days and "2026-08-21" not in days, days
    assert c.execute("SELECT status FROM findings WHERE finding_id=?", (fid,)).fetchone()[0] == "appealed"
    assert [(w["date"], w["who"]) for w in results.work_of(c, [fid])[fid]] == [("2026-08-20", TWO)]
    s.close()


def _ago(seconds: int) -> str:
    """A moment `seconds` before now, as the pages stamp one (actions._now): Who is working reads the last day."""
    return (datetime.now(timezone.utc) - timedelta(seconds=seconds)).isoformat(timespec="seconds")


def _older_put_back(conn, fid: str) -> None:
    assert mistakes.apply_report(conn, {"finding_id": fid, "reason": "paid", "note": "Invented note", "actor": ONE, "at": _ago(20),
                                        "seen": "open"})
    conn.commit()
    _put_back_as_saved_before_this_branch(conn, fid, TWO, _ago(10))


def test_an_older_put_back_on_a_server_is_no_work_once_the_server_starts(tmp_path, monkeypatch):
    """The server's pages: a report and its put-back saved by the release before this one count for Who is working and the
    scoreboard as before; the server's start (api.ensure_server_schema) relabels them, and neither counts any more."""
    c, h, db, api, fid = _api_world(tmp_path, monkeypatch)
    n0 = c.get("/api/results/scoreboard", headers=h).json()["since"]["worked_n"]
    con = sqlite3.connect(db)
    try:
        _older_put_back(con, fid)
    finally:
        con.close()
    staff = c.get("/api/people?days=1", headers=h).json()["people"]
    assert sorted(p["name"] for p in staff) == [ONE, TWO], staff
    assert c.get("/api/results/scoreboard", headers=h).json()["since"]["worked_n"] == n0 + 1
    api.ensure_server_schema(db)        # what the server's start does
    assert c.get("/api/people?days=1", headers=h).json()["people"] == []
    assert c.get("/api/results/scoreboard", headers=h).json()["since"]["worked_n"] == n0
    got = c.get(f"/api/findings/{fid}", headers=h).json()
    assert [(e["kind"], e["actor"]) for e in got["events"]][:2] == [("undo", TWO), ("undone", ONE)], got["events"]
    con = sqlite3.connect(db)
    try:
        assert results.work_of(con, [fid])[fid] == []
        assert insights.done(con, runtime.practice_today())["week_n"] == 0
    finally:
        con.close()


def test_an_older_put_back_on_vercel_is_relabeled_by_the_next_run_and_its_copy(box, monkeypatch):
    """The serverless host: a report and its put-back the release before this one folded into the store image. The next run
    relabels them as it loads the store and saves the store with them, and the dashboard's copy it makes shows them so:
    nobody's work."""
    from tests.test_status_and_sends import _denied_site
    s = _denied_site(box, monkeypatch)
    fid = s.ids[0]
    store, _existed = cloud.load_raw(s.state)
    try:
        _older_put_back(store.conn, fid)
        cloud.save_raw(s.state, store)
    finally:
        store.close()
    time.sleep(1.05)
    out = cycle(s.state, s.client)
    assert "error" not in out, out
    conn = raw_conn(s.state)
    try:
        assert [k for k, _a, _n in _history(conn, fid) if k in ("manual", "undone", "undo")] == ["undone", "undo"]
        assert results.work_of(conn, [fid])[fid] == []
    finally:
        conn.close()
    fresh = cloud.ServingCopy().connection()            # the dashboard's copy the run made
    try:
        assert [k for k, _a, _n in _history(fresh, fid) if k in ("manual", "undone", "undo")] == ["undone", "undo"]
        assert results.work_of(fresh, [fid])[fid] == []
    finally:
        fresh.close()
    assert s.c.get("/api/people?days=1", headers=s.h).json()["people"] == []
