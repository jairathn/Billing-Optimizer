"""
A cycle the system killed (the memory limit, the time limit) makes the cycles after it take less at once, whoever finds it
first.

The regulation (selfcheck.plan_next) steps back by one level for each run that was killed. On a server two processes look
for such runs: the web process as soon as its child ends (pipeline.Scheduler.run_child, runlog.note_child_exit) and the
next cycle as it starts (runlog.start_run). The one that finds the run records it and takes its open marker away. When the
web process was first, the next cycle found nothing, took as much as before, and could be killed the same way every time.

Every run here is invented, and so is the store: it holds no patient at all.
"""
from __future__ import annotations

import json
import os
import signal
import sys
import time
from datetime import datetime, timedelta, timezone

import pytest

from remitwatch import cloud, pipeline, repair, runlog, selfcheck as sc
from remitwatch.store import Store
from tests.test_cloud import DATA, box, visits_with_downcodes, write_remits  # noqa: F401
from tests.test_hooks import _cloud

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GONE = 2 ** 22 + 4321                       # no process has this number here
NO_FEED = ("DROPBOX_APP_KEY", "DROPBOX_APP_SECRET", "DROPBOX_REFRESH_TOKEN", "TRIZETTO_SFTP_USER", "SRFAX_ACCESS_ID",
           "SMTP_HOST", "REPORT_TO", "ALERT_WEBHOOK_URL", "ANTHROPIC_API_KEY", "REMITWATCH_MEMORY_BUDGET_MB",
           "REMITWATCH_CYCLE_BUDGET_SECONDS", "VERCEL", "VERCEL_ENV")

# A real cycle in a process of its own, as the scheduler starts it, killed by the system in its analysis: no block of code
# ends it, so it writes no summary, keeps its lock and leaves its open marker
KILLED_CYCLE = r'''
import os, signal, sys
sys.path.insert(0, sys.argv[1])
from remitwatch import detect, pipeline
def killed(*_a, **_k):
    os.kill(os.getpid(), signal.SIGKILL)
detect.run_detection = killed
pipeline.run_cycle(sys.argv[2], sync=False, force_detect=True, email=False, report=False, log=lambda *a: None)
'''


@pytest.fixture()
def db(tmp_path, monkeypatch) -> str:
    for k in NO_FEED:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("REMITWATCH_MODE", "server")
    monkeypatch.setenv("REMITWATCH_TMP", str(tmp_path / "scratch"))
    path = str(tmp_path / "data" / "remitwatch.sqlite")
    os.makedirs(os.path.dirname(path))
    Store(path).close()
    return path


def cycle(db: str) -> dict:
    return pipeline.run_cycle(db, sync=False, email=False, report=False, log=lambda *a: None)


def killed_cycle(db: str, monkeypatch, *, stopping: bool = False) -> str:
    """A cycle under the scheduler that the system kills in its analysis: the scheduler sees its child end, frees its lock
    and records the run. `stopping`: the server's own shutdown has begun. Returns the run's id."""
    s = pipeline.Scheduler()
    s.db_path = db
    monkeypatch.setattr(s, "argv", lambda path: [sys.executable, "-B", "-c", KILLED_CYCLE, ROOT, path])
    if stopping:
        s._stop.set()
    assert s.run_child("schedule") == -signal.SIGKILL
    last = index(db)[-1]
    assert last["outcome"] == "killed" and sink(db).list("open") == []      # found by the web process: its marker is gone
    return last["run_id"]


def sink(db: str):
    return runlog.sink_for(db_path=db)


def index(db: str) -> list[dict]:
    return runlog.read_index(sink(db))


def marker(db: str, run_id: str, started: datetime, *, step: str = "detect", kind: str = "cycle") -> None:
    """The open marker a killed run left on this machine."""
    sink(db).write_json(f"open/{run_id}.json", {
        "run_id": run_id, "kind": kind, "host_mode": "server", "trigger": "schedule", "started_at": runlog._iso(started),
        "last_step": step, "last_at": runlog._iso(started + timedelta(seconds=40)), "pid": GONE, "host": runlog._host_tag(),
        "peak_mb": 2900})


def finished_hours_ago(conn, db: str, hours: int) -> datetime:
    """Hours have passed since the last cycle finished: its summary in the store and its line in the list of runs both say
    so, since either one alone tells which killed runs are over. Returns when it started."""
    last, at = pipeline._meta_json_or_none(conn, pipeline.LAST_KEY), datetime.now(timezone.utc) - timedelta(hours=hours)
    pipeline._meta_set(conn, pipeline.LAST_KEY, dict(last, started=runlog._iso(at), finished=runlog._iso(at + timedelta(minutes=1))))
    line = next(r for r in index(db) if r["run_id"] == last["run_id"])
    assert line["outcome"] in runlog.FINISHED
    runlog.update_index(sink(db), dict(line, started_at=runlog._iso(at)))
    return at


def regulation(db: str) -> dict:
    s = Store(db)
    try:
        return sc.regulation_state(s.conn)
    finally:
        s.close()


def kills_noted(db: str) -> dict:
    """The self-repair's count of killed runs, by the step they were in."""
    s = Store(db)
    try:
        reg = repair.Registry(conn=s.conn, sink=sink(db))
        return {e["target"]: e["failed_runs"] for e in reg.state["entries"].values() if e.get("remedy") == "killed_run"}
    finally:
        s.close()


def test_a_cycle_the_web_process_found_killed_steps_the_next_cycle_back(db, monkeypatch):
    """The cycle runs in a child of the web process and is killed. The web process sees it end first and records it, so
    the next cycle finds no open marker: it must take less at once all the same, once."""
    assert cycle(db)["plan"]["level"] == 0
    rid = killed_cycle(db, monkeypatch)
    after = cycle(db)
    reg = regulation(db)
    assert after["plan"]["level"] == 1, (after["plan"], reg.get("last_pressure"))
    assert reg["killed_seen"] == [rid]
    assert "in its step detect" in reg["changes"][-1]["why"]                 # and says in which step it was killed
    again = cycle(db)                                                        # the same run is not counted a second time
    assert again["plan"]["level"] == 1 and regulation(db)["killed_seen"] == [rid]


def test_cycles_killed_in_a_row_each_step_back_once_and_raise_the_alert(db, monkeypatch):
    """Two cycles in a row are killed in the same step. The second counted the first before it was killed too; the third
    counts the second alone, and the self-repair says that runs keep stopping at one step (two of them, not three)."""
    assert cycle(db)["plan"]["level"] == 0
    first = killed_cycle(db, monkeypatch)
    second = killed_cycle(db, monkeypatch)
    assert regulation(db)["level"] == 1 and regulation(db)["killed_seen"] == [first]
    noted = []
    real = repair.note_killed_runs
    monkeypatch.setattr(repair, "note_killed_runs", lambda reg, killed, **k: (noted.append([x["run_id"] for x in killed]),
                                                                             real(reg, killed, **k), noted.append(kills(reg)))[1])

    def kills(reg):
        return {e["target"]: (e["failed_runs"], bool(e.get("alert"))) for e in reg.state["entries"].values() if e.get("remedy") == "killed_run"}
    assert cycle(db)["plan"]["level"] == 2
    assert regulation(db)["killed_seen"] == [first, second]
    assert noted == [[second], {"step:detect": (2, True)}], noted
    assert kills_noted(db) == {}                                             # this cycle passed the step: the count is over


def test_a_cycle_killed_before_its_run_log_started_counts_too(db):
    """Killed while it opened the store: no marker and no log. The scheduler records it from its exit code."""
    assert cycle(db)["plan"]["level"] == 0
    soon = time.time() + 1                                                   # (a second after the cycle above, which was quick)
    got = runlog.note_child_exit(db, -signal.SIGKILL, trigger="schedule", started=soon, now=datetime.fromtimestamp(soon + 1, timezone.utc))
    assert got["outcome"] == "killed" and got["exit_code"] == -signal.SIGKILL
    assert cycle(db)["plan"]["level"] == 1 and regulation(db)["killed_seen"] == [got["run_id"]]


@pytest.mark.parametrize("found_by", ["the web process", "the next cycle"])
def test_a_killed_run_from_before_the_last_cycle_that_finished_is_over(db, found_by):
    """A run killed weeks ago, which no cycle ever counted: cycles have finished since, so nothing steps back for it. The
    same where its marker comes to light only now."""
    long_ago = datetime.now(timezone.utc) - timedelta(days=20)
    marker(db, "run-20261103T101700Z-0a0a", long_ago)
    if found_by == "the web process":
        assert runlog.note_child_exit(db, -9, started=long_ago.timestamp() - 5)["outcome"] == "killed"
    s = Store(db)
    pipeline._meta_set(s.conn, pipeline.LAST_KEY, {"started": runlog._iso(long_ago + timedelta(days=1)), "run_id": "run-20261104T101700Z-0b0b",
                                                   "finished": runlog._iso(long_ago + timedelta(days=1, minutes=2))})
    s.conn.commit()
    s.close()
    assert cycle(db)["plan"]["level"] == 0 and not regulation(db)["killed_seen"]


def test_a_killed_run_no_cycle_followed_yet_counts_when_none_ever_finished(db):
    """A new server whose very first cycle was killed: there is no cycle that finished to count from."""
    marker(db, "run-20261203T101700Z-0c0c", datetime.now(timezone.utc) - timedelta(minutes=30))
    assert runlog.note_child_exit(db, -9, started=time.time() - 3600)["run_id"] == "run-20261203T101700Z-0c0c"
    assert cycle(db)["plan"]["level"] == 1


def five_killed_months_ago(where) -> None:
    """Five runs killed over the last five months, with a cycle that finished the day after each, as the index keeps them."""
    for days in (150, 90, 60, 30, 10):
        for ago, outcome, steps in ((days, "killed", []), (days - 1, "ok", ["detect"])):
            at = datetime.now(timezone.utc) - timedelta(days=ago)
            runlog.update_index(where, {"run_id": runlog.new_run_id(at), "kind": "cycle", "started_at": runlog._iso(at), "outcome": outcome,
                                        "last_step": None if steps else "detect", "steps_ok": steps})


@pytest.mark.parametrize("summary", [None, 200])
def test_killed_runs_that_finished_cycles_followed_are_over_whatever_the_store_remembers(db, summary):
    """A store made anew beside the old logs has no last cycle, and one put back from a backup has an old one (`summary`: how
    many days old). Every run killed since counted at once: the first cycle ran at the last level, and left out the weekly
    report and the self-audit. The index knows the cycles that finished after them. One killed since those still counts."""
    five_killed_months_ago(sink(db))
    if summary:
        s = Store(db)
        ago = datetime.now(timezone.utc) - timedelta(days=summary)
        pipeline._meta_set(s.conn, pipeline.LAST_KEY, {"started": runlog._iso(ago), "run_id": "run-20260601T101700Z-0b0b",
                                                       "finished": runlog._iso(ago + timedelta(minutes=2))})
        s.conn.commit()
        s.close()
    marker(db, "run-20261203T101700Z-0a0b", datetime.now(timezone.utc) - timedelta(minutes=30))
    assert cycle(db)["plan"]["level"] == 1, regulation(db)["killed_seen"]
    assert regulation(db)["killed_seen"] == ["run-20261203T101700Z-0a0b"] and kills_noted(db) == {}


@pytest.mark.parametrize("host", ["server", "serverless"])
def test_the_runs_killed_since_the_last_one_that_finished_are_the_same_on_both_hosts(tmp_path, host):
    from remitwatch.state import LocalState
    where = runlog.sink_for(db_path=str(tmp_path / "s.sqlite")) if host == "server" else runlog.sink_for(state=LocalState(str(tmp_path / "state")))
    five_killed_months_ago(where)
    assert runlog.killed_since(where, None) == []
    at = datetime.now(timezone.utc) - timedelta(minutes=30)
    # a run that failed or was skipped went past nothing, nor did one that stopped at once (its store was missing: partial, no step)
    for i, outcome in enumerate(("killed", "failed", "skipped", "partial")):
        runlog.update_index(where, {"run_id": f"run-20261203T10170{i}Z-0c0{i}", "started_at": runlog._iso(at + timedelta(minutes=i)), "outcome": outcome})
    assert [k["run_id"] for k in runlog.killed_since(where, None)] == ["run-20261203T101700Z-0c00"]


def test_a_kill_whose_step_nobody_knows_is_over_once_a_cycle_finishes(db):
    """Killed before its run log started: its step is not known, and no run ever passes a step of that name. Two such runs,
    however far apart and with good cycles between them, left "a problem could not be repaired automatically" on the Data tab
    and its alert for good. A cycle that finishes went past whatever step it was. The words name no step and no run as None."""
    def problems() -> list:
        s = Store(db)
        try:
            return repair.open_problems(conn=s.conn, sink=sink(db))
        finally:
            s.close()
    cycle(db)
    for _ in range(2):
        soon = time.time() + 1                                               # (a second after the cycle above, which was quick)
        assert runlog.note_child_exit(db, -signal.SIGKILL, started=soon, now=datetime.fromtimestamp(soon + 1, timezone.utc))["outcome"] == "killed"
        time.sleep(1.1)
        cycle(db)                                                            # it counts the killed run, and finishes
        assert kills_noted(db) == {} and problems() == []
    s = Store(db)
    try:
        reg = repair.Registry(conn=s.conn, sink=sink(db))
        # two in a row, the second known by the lock it left alone: the alert is raised, in words a person can read
        repair.note_killed_runs(reg, [{"run_id": "run-20261203T101700Z-0d0e", "last_step": None}, {"started_at": "2026-12-03T10:20:00+00:00", "last_step": None}])
        said = [p["reason"] for p in reg.open_problems()]
        assert len(said) == 1 and "None" not in said[0], said
        # the next run reads in the index that a run has finished since
        runlog.update_index(sink(db), {"run_id": "run-20990101T000000Z-0d0f", "kind": "cycle", "started_at": "2099-01-01T00:00:00+00:00", "outcome": "ok",
                                       "steps_ok": ["detect"]})
        assert repair.clear_killed_by_index(reg) == 1 and reg.open_problems() == []
    finally:
        s.close()


def test_a_killed_run_counts_when_the_index_of_runs_cannot_be_read(db, monkeypatch):
    """The next cycle found the killed run itself. It counts, whatever becomes of the list of runs after that."""
    assert cycle(db)["plan"]["level"] == 0
    marker(db, "run-20261203T101700Z-0e0e", datetime.now(timezone.utc))
    real, calls = runlog.read_index, []

    def broken(where):
        calls.append(sys._getframe(1).f_code.co_name)
        if calls[-1] == "killed_since":
            raise OSError("the disk did not answer")
        return real(where)
    monkeypatch.setattr(runlog, "read_index", broken)
    assert cycle(db)["plan"]["level"] == 1 and "killed_since" in calls


def test_a_cycle_that_finished_is_never_counted_as_killed(db):
    """The cycle wrote its summary and freed its lock, then was killed while it closed its log: its marker stayed, so it is
    recorded as killed. It finished: it is no sign that a cycle takes too much."""
    out = cycle(db)
    started = datetime.fromisoformat(out["started"])
    marker(db, out["run_id"], started)
    assert runlog.note_child_exit(db, -9, started=started.timestamp() - 1)["run_id"] == out["run_id"]
    assert cycle(db)["plan"]["level"] == 0


def test_a_cycle_the_server_ended_as_it_stopped_is_no_sign_of_too_much_work(db, monkeypatch):
    """docker compose stop, or up -d after a change to .env: the web process ends its own cycle. Nothing ran short, so the
    next start's cycles take as much as before. The run is still on record as killed."""
    assert cycle(db)["plan"]["level"] == 0
    rid = killed_cycle(db, monkeypatch, stopping=True)
    assert {r["run_id"]: r["outcome"] for r in index(db)}[rid] == "killed"
    assert cycle(db)["plan"]["level"] == 0


def test_a_lock_the_last_finished_cycle_could_not_remove_is_no_killed_cycle(db):
    """It finished hours ago and wrote its summary; only its lock stayed. The next cycle takes the lock over: nothing died."""
    cycle(db)
    s = Store(db)
    ago = finished_hours_ago(s.conn, db, 4)
    pipeline._meta_set(s.conn, pipeline.LOCK_KEY, {"started": runlog._iso(ago), "heartbeat": runlog._iso(ago), "pid": GONE, "token": "feedfacefeedface"})
    s.conn.commit()
    s.close()
    assert cycle(db)["plan"]["level"] == 0


@pytest.mark.parametrize("recorded", [True, False])
def test_a_lock_left_by_a_killed_cycle_and_its_record_count_once(db, recorded):
    """The whole container was killed hours ago: its cycle's lock is taken over now. Its record may be found as well, now
    or by a later cycle: one run, counted once."""
    assert cycle(db)["plan"]["level"] == 0
    s = Store(db)
    finished_hours_ago(s.conn, db, 9)
    took = datetime.now(timezone.utc) - timedelta(hours=4)
    pipeline._meta_set(s.conn, pipeline.LOCK_KEY, {"started": runlog._iso(took), "heartbeat": runlog._iso(took), "pid": GONE, "token": "feedfacefeedface"})
    s.conn.commit()
    s.close()
    rid = "run-20261203T081700Z-0d0d"
    if recorded:
        marker(db, rid, took + timedelta(seconds=2))
    assert cycle(db)["plan"]["level"] == 1
    if not recorded:                                                         # its marker comes to light only now
        marker(db, rid, took + timedelta(seconds=2))
    assert cycle(db)["plan"]["level"] == 1, regulation(db)["changes"]


def test_a_run_counted_by_its_lock_is_not_counted_again_by_its_record(db, monkeypatch):
    """The whole container was killed in a cycle, hours ago. The next cycle took its lock over, counted it by that lock and
    was killed too, so no cycle has finished since. The first one's record comes to light only now: the third cycle counts
    the second one alone."""
    assert cycle(db)["plan"]["level"] == 0
    s = Store(db)
    finished_hours_ago(s.conn, db, 9)
    took = datetime.now(timezone.utc) - timedelta(hours=4)
    pipeline._meta_set(s.conn, pipeline.LOCK_KEY, {"started": runlog._iso(took), "heartbeat": runlog._iso(took), "pid": GONE, "token": "feedfacefeedface"})
    s.conn.commit()
    s.close()
    second = killed_cycle(db, monkeypatch)
    assert regulation(db)["level"] == 1 and regulation(db)["killed_seen"] == [runlog._iso(took)]
    marker(db, "run-20261203T081700Z-0f0f", took + timedelta(seconds=2))
    assert cycle(db)["plan"]["level"] == 2, regulation(db)["changes"]
    assert regulation(db)["killed_seen"] == [runlog._iso(took), second]


def test_serverless_runs_killed_in_a_row_each_step_back_once(box, monkeypatch):
    """On the serverless host no web process looks for killed runs, but a run that found the marker of the run before it and
    was then killed too saved nothing of it. The press after them counts both, once each."""
    root, client, state = box
    write_remits(root / DATA, visits_with_downcodes())
    assert _cloud(state, client)["plan"]["level"] == 0
    monkeypatch.setattr(cloud, "lock_stale_seconds", lambda: 0)
    monkeypatch.setattr(runlog, "SERVERLESS_STALE_SECONDS", 0)
    killed = []
    for _ in range(2):
        time.sleep(1.1)                                                      # a later second: each run is older than the next
        rid = runlog.new_run_id()
        assert cloud.acquire(state, run_id=rid)
        rl = runlog.start_run("cycle", trigger="press", state=state, host="serverless", run_id=rid)
        rl.step("detect").__enter__()                                        # the step never ends: no finish, no release, no status
        killed.append(rid)
    time.sleep(1.1)
    for press in range(2):
        out = _cloud(state, client, trigger="press", force_detect=True)
        reg = json.loads(state.get(cloud.STATUS))["regulate"]
        assert out["plan"]["level"] == 2 and reg["killed_seen"] == killed, (press, out["plan"], reg["killed_seen"], killed)


@pytest.mark.parametrize("counted_first", [False, True])
def test_a_press_that_found_no_store_neither_ends_nor_forgets_a_killed_run(box, monkeypatch, counted_first):
    """A run was killed. The press after it stopped at once: the store was not in its folder. That press counted nothing, so the
    first press once the store is back counts the killed run. Where a press with nothing to do had counted it before
    (`counted_first`), in its status alone since it saves no store, the level it set is still there."""
    root, client, state = box
    write_remits(root / DATA, visits_with_downcodes())
    assert _cloud(state, client)["plan"]["level"] == 0
    monkeypatch.setattr(cloud, "lock_stale_seconds", lambda: 0)
    monkeypatch.setattr(runlog, "SERVERLESS_STALE_SECONDS", 0)
    time.sleep(1.1)                                                          # a later second: each run is older than the next
    rid = runlog.new_run_id()
    assert cloud.acquire(state, run_id=rid)
    runlog.start_run("cycle", trigger="press", state=state, host="serverless", run_id=rid).step("save_store").__enter__()
    time.sleep(1.1)
    if counted_first:
        assert _cloud(state, client, trigger="press")["plan"]["level"] == 1
        time.sleep(1.1)
    image = state.get(cloud.RAW)
    state.delete(cloud.RAW)
    out = _cloud(state, client, trigger="press")
    assert out["error"] == cloud.IMAGE_MISSING and "plan" not in out
    state.put(cloud.RAW, image)
    for press in range(2):                                                   # once, however often it runs after that
        time.sleep(1.1)
        out = _cloud(state, client, trigger="press")
        assert (out["plan"]["level"], json.loads(state.get(cloud.STATUS))["regulate"]["killed_seen"]) == (1, [rid]), (press, out["plan"])
