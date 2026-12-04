"""Review F-1 (2026-11-30): the serverless run's check of the dashboard's copy must reach the next run's checks.

cloud.save_serving runs selfcheck.check_serving after the run saved the store image (save_raw comes first), and the
result went into meta selfcheck:serving of the in-memory store, which the run then threw away. The critical check "The
dashboard's copy shows what the store holds" was so in no run's results, history, panel or alert, on the only host that
has a copy (the server's pages read the store itself). The copy and its check exist only in the serverless cycle, on the
compact in-memory store it builds; the stored result is read by selfcheck.after_detection, which runs on both store
kinds (the last test here).

Invented data only (tests.test_cloud's fake Dropbox and visits)."""
from __future__ import annotations

import json
import os
import sqlite3
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import cloud, selfcheck  # noqa: E402
from tests.test_cloud import DATA, box, raw_conn, visits_with_downcodes, write_remits  # noqa: E402,F401


def _cloud(state, client, **kw):
    kw.setdefault("budget_s", 600)
    return cloud.run_cloud_cycle(state, client, email=False, log=lambda *a: None, **kw)


def _lossy(monkeypatch):
    """build_serving with a filter bug (invented here: the copy loses one listed item after it is built)."""
    real = cloud.build_serving

    def lossy(conn, path):
        size = real(conn, path)
        c = sqlite3.connect(path)
        c.execute("DELETE FROM findings WHERE rowid = (SELECT MIN(rowid) FROM findings WHERE COALESCE(stale,0)=0)")
        c.commit()
        c.close()
        return size
    monkeypatch.setattr(cloud, "build_serving", lossy)
    return real


def _checks(conn) -> dict:
    return {c["id"]: c["status"] for c in (selfcheck.meta_get(conn, selfcheck.K_LAST) or {}).get("checks") or []}


# ---------------------------------------------------------------------------------------------- the reviewer's tests
def test_the_serverless_copy_check_is_kept_and_read_by_the_next_runs_checks(box):
    """CHECKS['serving_copy'] (critical): "The dashboard's copy shows what the store holds". The next run (a press: it
    analyses again and reads the stored checks) must find the copy's check and keep it with the store it saves."""
    root, client, state = box
    write_remits(root / DATA, visits_with_downcodes())
    first = _cloud(state, client)
    assert "detect" in first and "serving" in first and "store" in first
    second = _cloud(state, client, force_detect=True)
    assert "detect" in second
    conn = raw_conn(state)
    assert selfcheck.meta_get(conn, "selfcheck:serving") is not None, "the copy's check never reached the saved store"
    assert _checks(conn).get("serving_copy") == "ok", _checks(conn)


def test_a_copy_that_differs_from_the_store_is_said_on_the_data_tab(box, monkeypatch):
    """The same guard, broken copy: a copy that lost an item must fail the serving_copy check in the next run's results
    (the Data tab's panel and the CHECK_FAILED alert read them); on main the failure was written to the in-memory store
    after its save and lost."""
    root, client, state = box
    write_remits(root / DATA, visits_with_downcodes())
    _cloud(state, client)
    real = _lossy(monkeypatch)
    _cloud(state, client, force_detect=True)                   # builds the lossy copy (and checks it)
    monkeypatch.setattr(cloud, "build_serving", real)
    _cloud(state, client, force_detect=True)                   # the next run reads the stored result
    conn = raw_conn(state)
    got = _checks(conn)
    assert got.get("serving_copy") == "fail", got
    # the panel the Data tab draws (from the copy the pages read) and the alert say it too
    panel = selfcheck.panel(conn)
    assert any(c["id"] == "serving_copy" and c["status"] == "fail" for c in panel["checks"]), panel["checks"]
    kinds = [(a["kind"], (a.get("detail") or {}).get("check")) for a in selfcheck.alert_candidates(conn)]
    assert ("CHECK_FAILED", "serving_copy") in kinds, kinds


# ---------------------------------------------------------------------------------------------------------- controls
def test_control_the_copy_check_itself_finds_a_lossy_copy(box, monkeypatch, tmp_path):
    """Control (passes on main too): check_serving, called on a copy that lost an item, fails. What was broken is only
    that its result never reached a saved store."""
    root, client, state = box
    write_remits(root / DATA, visits_with_downcodes())
    _cloud(state, client)
    conn = raw_conn(state)
    real = _lossy(monkeypatch)
    path = str(tmp_path / "copy.sqlite")
    cloud.build_serving(conn, path)
    monkeypatch.setattr(cloud, "build_serving", real)
    copy = sqlite3.connect(path)
    try:
        assert selfcheck.check_serving(conn, copy)["status"] == "fail"
    finally:
        copy.close()


# ------------------------------------------------------------------------------------------------- the fix's details
def test_the_copys_check_is_kept_beside_the_copy_at_no_cost_to_the_store_image(box):
    """The result goes into serving.json (the small mark written beside the copy, which every run reads already), never
    by a second save of the store image: one run that builds the copy saves the image once."""
    root, client, state = box
    write_remits(root / DATA, visits_with_downcodes())
    saves = []
    real = cloud.save_raw

    def counted(*a, **k):
        saves.append(1)
        return real(*a, **k)
    import unittest.mock as um
    with um.patch.object(cloud, "save_raw", counted):
        out = _cloud(state, client)
    assert len(saves) == 1 and "serving" in out
    mark = json.loads(state.get(cloud.SERVING_MARK))
    check = mark.get("check") or {}
    assert check.get("status") == "ok" and check.get("data_rev") == mark.get("data_rev"), mark
    assert set(check) <= {"status", "n", "cents", "text", "at", "data_rev", "error"}
    assert len(json.dumps(mark)) < 600, len(json.dumps(mark))


def test_a_copy_check_that_could_not_run_is_said_as_a_check_that_could_not_run(box, monkeypatch):
    """A check that raised is a guard that is off: the next run's results carry it as 'error' (the CHECK_FAILED alert
    says it could not run), never as a pass and never missing."""
    root, client, state = box
    write_remits(root / DATA, visits_with_downcodes())

    def broken(*_a, **_k):
        raise RuntimeError("an invented fault in the check")
    with monkeypatch.context() as m:
        m.setattr(selfcheck, "check_serving", broken)
        _cloud(state, client)
    mark = json.loads(state.get(cloud.SERVING_MARK))
    assert (mark.get("check") or {}).get("status") == "error", mark
    assert "invented fault" not in json.dumps(mark)            # only the exception's type is kept
    _cloud(state, client, force_detect=True)
    conn = raw_conn(state)
    assert _checks(conn).get("serving_copy") == "error", _checks(conn)
    kinds = [(a["kind"], (a.get("detail") or {}).get("check")) for a in selfcheck.alert_candidates(conn)]
    assert ("CHECK_FAILED", "serving_copy") in kinds, kinds


def test_a_run_that_does_not_analyse_keeps_the_copys_check_for_the_next_analysis(box, monkeypatch):
    """Vercel analyses only on a press: a run of the chain that builds a copy and does not analyse (here a line a person
    added to an item's history is folded in: no status, so no analysis) checks that copy, and the press after it reads
    that newest result."""
    root, client, state = box
    write_remits(root / DATA, visits_with_downcodes())
    _cloud(state, client)
    conn = raw_conn(state)
    fid = conn.execute("SELECT finding_id FROM findings WHERE COALESCE(stale,0)=0 AND status='open' LIMIT 1").fetchone()[0]
    conn.close()
    cloud.record_action(state, {"kind": "event", "finding_id": fid, "event": "fax", "note": "Followed up by fax",
                                "actor": "a biller", "at": "2026-11-20T15:00:00+00:00"})
    _lossy(monkeypatch)
    out = _cloud(state, client)                                  # folds the line, builds the copy: no analysis
    assert "detect" not in out and "serving" in out, sorted(out)
    assert (json.loads(state.get(cloud.SERVING_MARK)).get("check") or {}).get("status") == "fail"
    monkeypatch.undo()
    _cloud(state, client, force_detect=True)
    assert _checks(raw_conn(state)).get("serving_copy") == "fail"


@pytest.mark.parametrize("kind", ["file", "compact"])
def test_the_stored_copy_check_is_read_on_either_store_kind(tmp_path, kind):
    """selfcheck._stored_results (after_detection's) reads the copy's check the run put in meta, on the server's file
    store as on the compact in-memory one: 'ok', 'fail' with its count and dollars, and 'error'."""
    from remitwatch.store import Store
    s = Store(str(tmp_path / "s.sqlite")) if kind == "file" else Store(":memory:", compact=True)
    try:
        c = s.conn
        selfcheck.ensure_tables(c)
        for status, n, cents in (("ok", 0, 0), ("fail", 2, 12345), ("error", None, None)):
            cloud.fold_serving_check(c, {"check": {"status": status, "n": n, "cents": cents, "text": "invented",
                                                   "at": "2026-11-20T15:00:00+00:00", "data_rev": "3",
                                                   **({"error": "RuntimeError"} if status == "error" else {})}})
            got = [r for r in selfcheck._stored_results(c) if r["id"] == "serving_copy"]
            assert len(got) == 1 and got[0]["status"] == status, got
            if status == "fail":
                assert got[0]["n"] == 2 and got[0]["cents"] == 12345
        cloud.fold_serving_check(c, {})                         # a mark with no check (an older build's) changes nothing
        assert [r["status"] for r in selfcheck._stored_results(c) if r["id"] == "serving_copy"] == ["error"]
    finally:
        s.close()


def test_the_move_to_a_server_leaves_the_copys_check_behind(box, tmp_path, monkeypatch, capsys):
    """The server has no dashboard copy: a store moved from Vercel (import-cloud) does not bring Vercel's last copy check,
    or every analysis on the server would repeat it (a 'fail' would be a CHECK_FAILED alert no server run could clear)."""
    from remitwatch import cli
    root, client, state = box
    write_remits(root / DATA, visits_with_downcodes())
    _cloud(state, client)
    _cloud(state, client, force_detect=True)                   # folds the first copy's check into the saved store
    assert selfcheck.meta_get(raw_conn(state), "selfcheck:serving") is not None
    monkeypatch.setenv("REMITWATCH_STATE_DIR", str(root / "RemitWatch-state"))
    db = str(tmp_path / "server" / "remitwatch.sqlite")
    capsys.readouterr()
    assert cli.main(["--db", db, "import-cloud"]) == 0
    conn = sqlite3.connect(db)
    try:
        assert conn.execute("SELECT COUNT(*) FROM meta WHERE key='selfcheck:serving'").fetchone()[0] == 0
    finally:
        conn.close()
