"""
Every except block logs what it contained (CLAUDE.md: runlog.caught in the except block). Two of the serverless run's
report paths logged a line and went on without it: a Production report whose read failed (cloud.apply_production_items)
and a report kept waiting whose second read failed (cloud.reread_waiting). The run's own error log must carry each, by its
step and kind, and never the exception's message (a converter's message can hold a cell of patient data).

Every report, name and message here is invented.
"""
from __future__ import annotations

import time

from remitwatch import cloud, runlog
from remitwatch import ema_reports as er
from remitwatch.state import LocalState
from remitwatch.store import Store
from tests import ema_fixtures as F

PLANTED = "Testpatient, Alpha"


def _store(tmp_path):
    return Store(str(tmp_path / "s.sqlite"))


def _errors(rl):
    return [e for e in rl.events if e.get("event") == "error"]


def _boom(*a, **k):
    raise ValueError(f"could not convert string to float: '{PLANTED}'")


def test_a_report_kept_waiting_whose_read_fails_is_in_the_runs_error_log(tmp_path, monkeypatch):
    store = _store(tmp_path)
    folder = LocalState(str(tmp_path / "state"))
    kept = "uploads/" + "cd" * 16 + "__AR 2026.xlsx"
    folder.put(kept, F.ar_xlsx([]))
    er.record_waiting(store.conn, file_id="cd" * 32, report="ar_report", source_name="AR 2026.xlsx", via="upload",
                      origin={"state_path": kept, "name": "AR 2026.xlsx"}, reason="Waiting to be read.")
    monkeypatch.setattr(er, "ingest_file", _boom)
    rl = runlog.start_run("cycle", logs_dir=str(tmp_path / "logs"), host="serverless")
    try:
        cloud.reread_waiting(store, None, folder, None, deadline=time.time() + 20, log=lambda *a, **k: None)
    finally:
        rl.finish(out={})
    errs = _errors(rl)
    assert any(e.get("step") == "cloud.reread_waiting" for e in errs), errs
    assert PLANTED not in repr(rl.events)


def test_a_production_report_whose_read_fails_is_in_the_runs_error_log(tmp_path):
    store = _store(tmp_path)

    class Slot:
        apply = staticmethod(_boom)

    rl = runlog.start_run("cycle", logs_dir=str(tmp_path / "logs"), host="serverless")
    try:
        out = cloud.apply_production_items(store, Slot(), [({"name": "Production 2026.xlsx", "id": "id:test1"}, b"not a workbook")],
                                           log=lambda *a, **k: None)
    finally:
        rl.finish(out={})
    assert out["failed"] == ["Production 2026.xlsx (could not be read: ValueError)"], out
    errs = _errors(rl)
    assert any(e.get("step") == "cloud.apply_production_items" for e in errs), errs
    assert PLANTED not in repr(rl.events)
