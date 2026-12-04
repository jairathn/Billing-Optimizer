"""CLAUDE.md: never catch an exception without logging it (runlog.caught in the except block). These reads used to swallow
an error and carry on with a default: the EMA denial pass when the 835 check, the paid share or the paid ratio raised
(the line was then listed although an 835 item may already stand for it), the items' context when the reports'
freshness could not be read, the fax line's "appeal being prepared" check, and the diagnostic bundle's decision counts.
Each still carries on as before, and now says so in the run's log. Invented data only."""
from __future__ import annotations

import ast
import os

import pytest

from remitwatch import ema_checks, runlog, states
from tests.test_runlog import make_store

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# the functions whose except blocks must each log through runlog.caught (or re-raise)
FUNCTIONS = {
    "remitwatch/ema_checks.py": ("ema_denials",),
    "remitwatch/states.py": ("_context",),
    "remitwatch/api.py": ("_preparing",),
    "remitwatch/diagnose.py": ("_decision_counts",),
}


def _logs(h: ast.ExceptHandler) -> bool:
    for st in h.body:
        for n in ast.walk(st):
            if isinstance(n, ast.Raise):
                return True
            if isinstance(n, ast.Call):
                f = n.func
                if isinstance(f, ast.Attribute) and f.attr == "caught" and isinstance(f.value, ast.Name) and f.value.id == "runlog":
                    return True
    return False


def test_every_except_block_of_these_reads_logs_through_runlog_caught():
    silent = []
    for rel, names in FUNCTIONS.items():
        with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        found = set()
        for fn in ast.walk(tree):
            if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) and fn.name in names:
                found.add(fn.name)
                silent += [f"{rel}:{h.lineno} {fn.name}" for h in ast.walk(fn) if isinstance(h, ast.ExceptHandler) and not _logs(h)]
        assert found == set(names), f"{rel}: not found {set(names) - found}"
    assert not silent, "except blocks with no runlog.caught: " + "; ".join(sorted(silent))


@pytest.mark.parametrize("kind", ["file", "compact"])
def test_freshness_that_cannot_be_read_is_logged_and_reads_as_not_fresh(kind, tmp_path, monkeypatch):
    store = make_store(kind, tmp_path)
    conn = store.conn
    conn.execute("CREATE TABLE IF NOT EXISTS ema_report_files (report TEXT, as_of TEXT, status TEXT)")
    conn.execute("INSERT INTO ema_report_files (report, as_of, status) VALUES ('production', '2026-11-30', 'current')")

    def broken(*_a, **_k):
        raise RuntimeError("freshness broke")
    monkeypatch.setattr(ema_checks, "freshness", broken)
    rl = runlog.start_run("cycle", conn=conn, logs_dir=str(tmp_path / "logs"), host="server")
    try:
        ctx = states._context(conn, "2026-12-04")
    finally:
        rl.finish(conn=conn)
    assert ctx["prod_fresh"] is False and ctx["prod_as_of"] == "2026-11-30"
    steps = [e.get("step") for e in rl.manifest["errors"]]
    assert "states:freshness" in steps, steps
    store.close()


def test_a_callback_that_keeps_failing_in_the_ema_denial_pass_is_logged_once_a_pass():
    """ema_denials logs a callback of detection's that raises the first time only (it is asked once for each of thousands
    of lines), and each callback on its own; a new pass logs again."""
    once = ema_checks._once_a_pass()
    assert [once("has_835_finding") for _ in range(5)] == [True, False, False, False, False]
    assert once("ratio") is True and once("paid_share") is True and once("ratio") is False
    assert ema_checks._once_a_pass()("has_835_finding") is True
