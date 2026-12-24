"""Opening one item reads two figures of whole tables (the codes the practice bills in parts, the days EMA posted a reason in bulk). On a
practice's store that took a second of the second and a half an item's page needed, each time. A server keeps them between page
openings for one store file, and makes them again as soon as what they read has changed (24 Dec 2026). Invented data only."""
from __future__ import annotations

import sqlite3

import pytest

from remitwatch import ema_checks as ec, settled, stakes
from remitwatch.ema_reports import ensure_schema
from remitwatch.store import Store
from tests.test_sizes_and_rates import World, sv
from tests.test_plan_rates import claim


@pytest.fixture(autouse=True)
def nothing_kept():
    ec._REMEMBERED.clear()
    yield
    ec._REMEMBERED.clear()


def reader(path) -> sqlite3.Connection:
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True)


def counted(monkeypatch, module, name) -> list:
    made, real = [], getattr(module, name)
    monkeypatch.setattr(module, name, lambda conn: (made.append(1), real(conn))[1])
    return made


def test_a_store_file_is_read_once_until_it_grows(tmp_path, monkeypatch):
    w = World(tmp_path, "file")
    w.remit([claim(1, sv("88305", "190.00", "60.00", "60.00", "1", "CAS*CO*45*130.00~", "20260401", "26"), "190.00", "60.00", dos="20260401")], "20260410")
    made = counted(monkeypatch, ec, "split_codes")
    path = w.store.conn.execute("PRAGMA database_list").fetchone()[2]
    for _ in range(3):                      # three people open three items, each on a connection of its own
        conn = reader(path)
        assert stakes._split_codes(conn) == {"88305"}
        conn.close()
    assert len(made) == 1
    w.remit([claim(2, sv("77300", "190.00", "60.00", "60.00", "1", "CAS*CO*45*130.00~", "20260402", "TC"), "190.00", "60.00", dos="20260402")], "20260411")
    conn = reader(path)
    assert stakes._split_codes(conn) == {"88305", "77300"} and len(made) == 2
    conn.close()
    w.store.close()


def test_the_bulk_days_are_made_again_when_the_ledger_changed(tmp_path, monkeypatch):
    s = Store(str(tmp_path / "a.sqlite"))
    ensure_schema(s.conn)
    s.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('ema:ledger_seq', '4')")
    s.conn.commit()
    made = counted(monkeypatch, settled, "_bulk_days")
    path = s.conn.execute("PRAGMA database_list").fetchone()[2]
    for seq in ("4", "4", "5"):
        s.conn.execute("UPDATE meta SET value = ? WHERE key = 'ema:ledger_seq' AND value <> ?", (seq, seq))
        s.conn.commit()
        conn = reader(path)
        assert settled.bulk_days(conn) == (set(), {})
        conn.close()
    assert len(made) == 2
    s.close()


@pytest.mark.parametrize("why", ["a store in memory", "a line read again", "ten minutes on", "another store"])
def test_what_is_made_again(tmp_path, monkeypatch, why):
    """A page fills working tables of its own first: that alone changes nothing."""
    made: list = []
    make = lambda conn: made.append(1) or len(made)      # noqa: E731
    now = [1000.0]
    monkeypatch.setattr(ec.time, "monotonic", lambda: now[0])
    s = Store(":memory:", compact=True) if why == "a store in memory" else Store(str(tmp_path / "a.sqlite"))
    marks = ["SELECT COUNT(*), MAX(rowid) FROM ema_rows"]
    put = "INSERT OR REPLACE INTO ema_rows (row_fingerprint, family) VALUES (?, 'charge_lines')"
    for k in "xy":
        s.conn.execute(put, (k,))
    ask = lambda conn: ec.remembered(conn, "x", marks, make)      # noqa: E731
    assert ask(s.conn) == 1
    s.conn.execute("CREATE TEMP TABLE of_the_page (k TEXT)")
    s.conn.execute("INSERT INTO temp.of_the_page VALUES ('a')")
    assert ask(s.conn) == (2 if why == "a store in memory" else 1)
    other = None
    if why == "a line read again":
        s.conn.execute(put, ("x",))
    elif why == "ten minutes on":
        now[0] += ec.REMEMBER_SECONDS + 1
    elif why == "another store":
        other = Store(str(tmp_path / "b.sqlite"))
        for k in "xy":
            other.conn.execute(put, (k,))
    assert ask((other or s).conn) == (3 if why == "a store in memory" else 2)
    for x in (s, other):
        if x is not None:
            x.close()
