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
    # the release review's hosts_and_whole-1: the 837 feed's span on the dashboard's copy, and an 837 line's units
    "remitwatch/states.py": ("_context", "span_837", "_units"),
    "remitwatch/api.py": ("_preparing",),
    "remitwatch/diagnose.py": ("_decision_counts",),
    # the release check of 4 Dec 2026 (F6): Undo's moment check, a record's JSON read, and the held run's fax records
    "remitwatch/actions.py": ("_soon_after", "_json_dict"),
    "remitwatch/selfcheck.py": ("_unmove_heirs",),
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


@pytest.mark.parametrize("kind", ["file", "compact"])
def test_undo_moments_records_and_a_held_runs_fax_records_keep_their_fallbacks_and_say_so(kind, tmp_path):
    """F6 of the release check of 4 Dec 2026. Undo's check of two moments that do not read as dates, a record that is not
    JSON, and a payer's fax whose record does not read while a held run's items are put back: each carries on as before
    (not soon after, an empty record, that fax left as it was while the item's own fax comes back) and now says so in the
    run's log. Invented data only."""
    from remitwatch import actions, selfcheck
    from remitwatch.detect import HEIRS_DDL
    store = make_store(kind, tmp_path)
    conn = store.conn
    actions.ensure_fax_tables(conn)
    conn.execute(HEIRS_DDL)
    old, new = "a1" * 12, "b2" * 12
    conn.execute("INSERT INTO findings (finding_id) VALUES (?)", (old,))
    conn.execute("INSERT INTO finding_heirs (old_id, new_id, at, run_id) VALUES (?, ?, '2026-12-04T10:00:00+00:00', 'rheld')", (old, new))
    conn.execute("INSERT INTO faxes (fax_key, direction, finding_id, status) VALUES ('fx-out', 'out', ?, 'sent')", (new,))
    conn.execute("INSERT INTO faxes (fax_key, direction, status, doc) VALUES ('fx-in', 'in', 'received', '{not a record')")
    rl = runlog.start_run("cycle", conn=conn, logs_dir=str(tmp_path / "logs"), host="server")
    try:
        assert actions._soon_after("not a moment", "2026-12-04T10:00:00Z") is False
        assert actions._json_dict("{not a record") == {}
        assert selfcheck._unmove_heirs(conn, "rheld") == 1
    finally:
        rl.finish(conn=conn)
    assert conn.execute("SELECT finding_id FROM faxes WHERE fax_key = 'fx-out'").fetchone()[0] == old
    assert conn.execute("SELECT doc FROM faxes WHERE fax_key = 'fx-in'").fetchone()[0] == "{not a record"
    steps = [e.get("step") for e in rl.manifest["errors"]]
    assert {"actions:soon_after", "actions:json_dict", "selfcheck:unmove_heirs"} <= set(steps), steps
    assert not [e for e in rl.manifest["errors"] if "not a moment" in str(e) or "not a record" in str(e)], rl.manifest["errors"]
    store.close()


def test_an_837_span_read_with_no_meta_and_a_units_value_that_is_no_number_are_logged_and_carry_on(tmp_path):
    """The release review's hosts_and_whole-1: span_837 reads whether the store is the dashboard's copy (meta cache:built);
    a store whose meta cannot be read is read as the server's, and the run's log says so. An 837 line's units that are no
    number are compared as the text stored, and logged. Both carry on as before."""
    import sqlite3
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE claims_837 (bht_created TEXT)")
    conn.executemany("INSERT INTO claims_837 VALUES (?)", [("2026-03-02",), ("2026-04-10",)])
    rl = runlog.start_run("cycle", logs_dir=str(tmp_path / "logs"), host="server")
    try:
        assert states.span_837(conn) == ("2026-03-02", "2026-04-10")
        assert states._units("2 UN") == "2 UN" and states._units("2") == "2" and states._units(None) == "1"
    finally:
        rl.finish()
    steps = [e.get("step") for e in rl.manifest["errors"]]
    assert "states:span_837" in steps and "states:units" in steps, steps
    assert "2 UN" not in str(rl.manifest["errors"]), rl.manifest["errors"]
    conn.close()
