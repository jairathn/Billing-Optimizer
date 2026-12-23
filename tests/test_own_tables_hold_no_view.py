"""An analysis fills small tables of its own (temporary ones) in about a hundred places, and often has no row to write. Python opens a
transaction before each of those writes all the same, and from its next read on the analysis would see the store as it was then: as soon
as a person saved anything, its own next write was refused at once with "database is locked". The step was skipped, or the run ended.
The store's connection leaves no transaction behind a write that wrote nothing to the store (remitwatch.store.Connection). Invented
data only."""
from __future__ import annotations

import os
import sqlite3
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import api, detect, insurer_map, results, runlog, selfcheck, store  # noqa: E402
from remitwatch import ema_reports as er  # noqa: E402
from tests import ema_fixtures as F  # noqa: E402
from tests import test_ema_pages as pages  # noqa: E402

META = "INSERT INTO meta (key, value) VALUES (?, ?)"


def _saves(path: str) -> bool:
    """Somebody saves something on a connection of their own, as the site does. False where the store is taken just then."""
    c = sqlite3.connect(path, timeout=0)
    try:
        c.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('somebody:saved', datetime('now'))")
        c.commit()
        return True
    except sqlite3.OperationalError as exc:
        assert "locked" in str(exc)
        return False
    finally:
        c.close()


def _busy(path: str, saved: list) -> type:
    """The store's connection, with somebody saving after every statement of it, before what a query found is read."""
    class Busy(store.Connection):
        def execute(self, sql, *a):
            out = super().execute(sql, *a)
            saved.append(_saves(path))
            return out

        def executemany(self, sql, *a):
            out = super().executemany(sql, *a)
            saved.append(_saves(path))
            return out
    return Busy


@pytest.mark.parametrize("fill", ["INSERT INTO temp.own VALUES (1)", "insert or ignore into own values (1)", "DELETE FROM own", "UPDATE own SET a=2",
                                  "INSERT INTO own SELECT 1 FROM meta LIMIT 1", "REPLACE INTO \"own\" VALUES (3)", "many", "no rows"])
def test_a_write_that_puts_nothing_in_the_store_leaves_it_free(tmp_path, fill):
    path = str(tmp_path / "remitwatch.sqlite")
    conn = store.connect(path)
    conn.execute("CREATE TEMP TABLE IF NOT EXISTS own (a INTEGER PRIMARY KEY)")
    if fill == "many":
        conn.executemany("INSERT INTO own VALUES (?)", [(n,) for n in range(3)])
        assert [r[0] for r in conn.execute("SELECT a FROM own")] == [0, 1, 2]
    elif fill == "no rows":
        conn.executemany(META, [])
    else:
        conn.execute(fill)
    conn.execute("SELECT COUNT(*) FROM meta").fetchone()
    assert _saves(path)
    assert conn.execute("SELECT COUNT(*) FROM meta WHERE key='somebody:saved'").fetchone()[0] == 1, "it reads what is there now"
    conn.execute(META, ("mine", "1"))
    conn.commit()
    conn.close()


def test_a_transaction_that_is_open_stays_open(tmp_path):
    """What is written to the store before and after stands or falls together, as it always did."""
    path = str(tmp_path / "remitwatch.sqlite")
    conn = store.connect(path)
    conn.execute("CREATE TEMP TABLE own (a)")
    for begin in (lambda: conn.execute("BEGIN IMMEDIATE"), lambda: conn.execute(META, ("first", "1")),
                  lambda: conn.executemany(META, [("first", "1"), ("third", "1")])):
        begin()
        conn.executemany("INSERT INTO own VALUES (?)", [(1,), (2,)])
        conn.execute("DELETE FROM own")
        conn.executemany(META, [])
        conn.execute(META, ("second", "1"))
        assert conn.in_transaction and not _saves(path)
        conn.rollback()
        assert conn.execute("SELECT COUNT(*) FROM meta WHERE key IN ('first', 'second', 'third')").fetchone()[0] == 0
    # a table of the store's that has the name of one of its own from before is the store's
    conn.execute("DROP TABLE own")
    conn.execute("CREATE TABLE own (a)")
    conn.commit()
    conn.execute("INSERT INTO own VALUES (1)")
    assert conn.in_transaction
    conn.rollback()
    assert conn.execute("SELECT COUNT(*) FROM own").fetchone()[0] == 0
    conn.close()


def _world(folder) -> str:
    path = str(folder / "remitwatch.sqlite")
    pages.build_world(path, folder)
    c = sqlite3.connect(path)
    c.execute("UPDATE claims SET line_paid_total_cents=paid_cents")     # as the reader of a remittance stores it
    c.commit()
    c.close()
    return path


def test_people_who_save_all_through_a_run_neither_stop_it_nor_a_step_of_it(tmp_path, monkeypatch):
    """Somebody saves after every statement of the analysis, the insurer map, the weekly self-audit and the Results figures. They
    find what they find on a quiet day, and log no error."""
    monkeypatch.setattr(er, "CLAIM_HOST_SUFFIX", F.HOST_SUFFIX)
    got, saved = {}, []
    for day in ("quiet", "busy"):
        folder = tmp_path / day
        folder.mkdir()
        path, errors = _world(folder), []
        with monkeypatch.context() as m:
            if day == "busy":
                m.setattr(store, "Connection", _busy(path, saved))
            m.setattr(runlog, "caught", lambda exc, where, *a, **kw: errors.append((where, str(exc))))
            s = store.Store(path)
            det = detect.Detector(s, run_id="c2", today=pages.TODAY)
            det.keep_rate_lines = True
            det.run()
            insurer_map.refresh(det)
            selfcheck.self_audit(s.conn, today=pages.TODAY, force=True)
            results.refresh(s.conn, host="server", force=True)
            s.close()
        c = sqlite3.connect(path)
        got[day] = {t: sorted(c.execute(q).fetchall(), key=str) for t, q in {
            "items": "SELECT signal, status, work_state, stale, shortfall_cents, expected_cents FROM findings",
            "map": "SELECT use, lines, paid_cents, year_allowed_cents FROM imap_uses",
            "audit": "SELECT list, category, reason, cents FROM selfcheck_audit_items"}.items()}
        c.close()
        assert (det.ema_errors, errors) == ([], []), day
    assert got["busy"] == got["quiet"] and got["quiet"]["items"] and got["quiet"]["map"]
    assert sum(saved) > 1000, "and people did save, all the time"


def test_the_site_reads_and_writes_on_the_same_kind_of_connection(tmp_path, monkeypatch):
    """Here with the figures the Results tab brings up to date behind the page."""
    monkeypatch.setattr(er, "CLAIM_HOST_SUFFIX", F.HOST_SUFFIX)
    path, saved = _world(tmp_path), []
    monkeypatch.setattr(api, "DB_PATH", path)
    monkeypatch.setattr(store, "Connection", _busy(path, saved))
    conn = api.db()
    try:
        results.refresh(conn, host="server", force=True)
        assert results.dashboard(conn) and not results.needs_compute(conn)
    finally:
        conn.close()
    assert any(saved)
