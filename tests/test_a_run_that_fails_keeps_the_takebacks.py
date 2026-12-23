"""An analysis that fails, or is killed, before it saves its items leaves the takebacks as the last good run left them.

The run's ledger says what each recoupment took of each payment, and whether an item carries it (ledger_taken's 'listed'). The
pages read it beside the items. It is worked out when the run loads the remittances and marked once the takeback items are
made, long before the items are saved. It used to be written to the store at once, so a run that stopped in between left a
ledger with no marks beside the last run's items: a payment whose takeback has an item of its own then read as unpaid on the
service's other items too, until the next good run.

Every name, claim id, payer claim number, trace, payer id and amount here is invented. Each test runs on both kinds of
store: the server's file and the serverless image held in memory (compact)."""
from __future__ import annotations

import os
import sqlite3
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from remitwatch import cloud, detect, ema_ledger as el, ema_reports as er, once  # noqa: E402
from remitwatch.detect import Detector  # noqa: E402
from tests.review3.r3helpers import clm, sv, visit_paid  # noqa: E402
from tests.test_features import clean_visits  # noqa: E402
from tests.test_fx_ledger import BILL, KY, OTHER, World  # noqa: E402
from tests.test_states import SALT_HEX, later, load  # noqa: E402

TABLES = ("ledger_taken", "ledger_reversed")


@pytest.fixture(params=["file", "compact"])
def kind(request):
    return request.param


def _world(tmp_path, kind) -> World:
    """C017's one payment, $117.60, withheld again in full on a later check: one TAKEBACK item of its own."""
    w = World(tmp_path, kind)
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60"), "20260301")
    w.remit([visit_paid(f"{BILL}C017", payer_ctl="PC300")], "20260415")
    w.remit([visit_paid("CB0000900C017", who=OTHER, payer_ctl="PC900")], "20260803", plb=f"PLB*1777777772*20261231*WO:{BILL}C017*117.60~")
    return w


def _kept(conn: sqlite3.Connection) -> dict:
    """What the store itself holds of each table (never a table of the run's own)."""
    have = {r[0] for r in conn.execute("SELECT name FROM main.sqlite_master WHERE type = 'table'")}
    return {t: [tuple(r) for r in conn.execute(f"SELECT * FROM main.{t} ORDER BY line_key")] for t in TABLES if t in have}


def _as_a_page_reads(w: World, tmp_path) -> dict:
    """The tables as the next reader finds them: another connection to the server's file, the same one for the image in memory."""
    path = tmp_path / "s.sqlite"
    if not path.exists():
        return {t: [tuple(r) for r in w.store.conn.execute(f"SELECT * FROM {t} ORDER BY line_key")] for t in TABLES}
    c = sqlite3.connect(str(path))
    try:
        return _kept(c)
    finally:
        c.close()


class Stopped(Exception):
    """The fault the test puts in a run."""


STEPS = ["build_baselines", "run_line_rules", "run_aggregate_rules", "resolve_elsewhere", "_set_states", "carry_to_heirs"]


def _stop_at(monkeypatch, step: str) -> None:
    def stop(*_a, **_k):
        raise Stopped(step)
    if step == "carry_to_heirs":            # inside the transaction that saves the items
        monkeypatch.setattr(detect, step, stop)
    else:
        monkeypatch.setattr(Detector, step, stop)


@pytest.mark.parametrize("step", STEPS)
def test_a_run_that_stops_before_its_items_are_saved_leaves_the_last_runs_takebacks(tmp_path, kind, monkeypatch, step):
    """The last good run listed the takeback (listed 1). A new recoupment, of another claim's payment, arrives; the run that
    reads it stops at `step`. The pages read the takebacks of the last good run, with their mark; the next good run brings
    the new one."""
    w = _world(tmp_path, kind)
    w.run("r1", today="2026-09-20")
    good, items = _kept(w.store.conn), w.rows()
    assert [(r[1], r[4]) for r in good["ledger_taken"]] == [(11760, 1)], good
    lk = good["ledger_taken"][0][0]
    assert once._taken_of(w.store.conn, [lk]) == {}, "an item of its own carries the takeback"
    w.remit([visit_paid("CB0000901C017", who="ELM*IV****MI*W55500305", payer_ctl="PC901")], "20260810",
            plb="PLB*1777777772*20261231*WO:CB0000900C017*117.60~")
    with monkeypatch.context() as m:
        _stop_at(m, step)
        with pytest.raises(Stopped):
            w.run("r2", today="2026-09-21")
    assert _as_a_page_reads(w, tmp_path) == good and w.rows() == items
    assert once._taken_of(w.store.conn, [lk]) == {}, "the payment still answers the service's other items"
    if kind == "compact":                   # and what the failed run's cycle saves and shows: the dashboard's copy
        path = str(tmp_path / "copy.sqlite")
        cloud.build_serving(w.store.conn, path)
        c = sqlite3.connect(path)
        assert [tuple(r) for r in c.execute("SELECT * FROM ledger_taken")] == good["ledger_taken"]
        c.close()
    w.run("r3", today="2026-09-21")
    now = _kept(w.store.conn)["ledger_taken"]
    assert len(now) == 2 and {(r[1], r[4]) for r in now} == {(11760, 1)}, now
    assert _as_a_page_reads(w, tmp_path)["ledger_taken"] == now
    w.store.close()


def test_the_pages_read_the_last_runs_takebacks_while_a_run_goes_on(tmp_path, monkeypatch):
    """The server: the pages read the file through connections of their own while the analysis works. Until the run saves its
    items they see the last run's takebacks, with their marks."""
    w = _world(tmp_path, "file")
    w.run("r1", today="2026-09-20")
    good, seen = _kept(w.store.conn), {}
    for step in ("build_baselines", "resolve_elsewhere", "_set_states"):
        was = getattr(Detector, step)

        def look(self, *a, _was=was, _step=step, **k):
            seen[_step] = _as_a_page_reads(w, tmp_path)
            return _was(self, *a, **k)
        monkeypatch.setattr(Detector, step, look)
    w.run("r2", today="2026-09-21")
    assert seen == {"build_baselines": good, "resolve_elsewhere": good, "_set_states": good}, seen
    assert _kept(w.store.conn) == good
    w.store.close()


def test_a_first_run_that_stops_leaves_no_takebacks_and_the_next_one_makes_them(tmp_path, kind, monkeypatch):
    """No good run yet: the store holds neither items nor takebacks, and the next run makes both. The run reads its own while
    it works (the store has no such table yet)."""
    w = _world(tmp_path, kind)
    with monkeypatch.context() as m:
        _stop_at(m, "_set_states")
        with pytest.raises(Stopped):
            w.run("r1", today="2026-09-20")
    assert _kept(w.store.conn) == {} and w.rows() == []
    assert once._taken_of(w.store.conn, ["x"]) == {}
    w.run("r2", today="2026-09-20")
    assert [(r[1], r[4]) for r in _kept(w.store.conn)["ledger_taken"]] == [(11760, 1)]
    assert [r["signal"] for r in w.rows("signal = 'TAKEBACK'")] == ["TAKEBACK"]
    assert not w.store.conn.execute("SELECT COUNT(*) FROM sqlite_temp_master WHERE name IN ('ledger_taken', 'ledger_reversed')").fetchone()[0]
    w.store.close()


def test_a_run_starts_anew_where_a_failed_one_left_its_own_takebacks_on_the_connection(tmp_path, kind):
    """The connection still holds the tables a failed run made for itself (it could not drop them): the next run makes its own."""
    w = _world(tmp_path, kind)
    for name in ("ledger_taken", "ledger_reversed"):
        w.store.conn.execute(f"CREATE TEMP TABLE {name} (left_over TEXT)")
        w.store.conn.execute(f"INSERT INTO temp.{name} VALUES ('from the failed run')")
    w.store.conn.commit()
    w.run("r1", today="2026-09-20")
    assert [(r[1], r[4]) for r in _kept(w.store.conn)["ledger_taken"]] == [(11760, 1)]
    w.store.close()


def test_a_first_run_reads_its_own_takebacks_as_the_next_one_does(tmp_path, kind):
    """Medicaid denied the claim, Medicare paid it, then withheld the payment again: the takeback is an item of its own, so
    Medicaid's denial still rests on Medicare's answer and is done. The store has no ledger of takebacks until the first run
    saves its items, and that run decides the states with it all the same."""
    w = World(tmp_path, kind)
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60"), "20260301", **KY)
    w.remit([clm(f"{BILL}C017", "4", "223.65", "0.00", sv("99214", "223.65", "0.00", 1, "CAS*CO*22*223.65~"), payer_ctl="PC300D")],
            "20260415", payer="KENTUCKY MEDICAID", payer_id="MCDKY")
    w.remit([visit_paid(f"{BILL}C017", payer_ctl="PC300M")], "20260520", **KY)
    w.remit([visit_paid("CB0000900C017", who=OTHER, payer_ctl="PC900")], "20260615",
            plb=f"PLB*1777777772*20261231*WO:87654321 {BILL}C017*117.60~", **KY)
    said = []
    for run in ("r1", "r2"):
        w.run(run, today="2026-09-20")
        said.append(sorted((r["signal"], r["work_state"], r["state_rule"], r["state_basis"]) for r in w.rows("stale = 0")))
    assert [x[:2] for x in said[0]] == [("CLAIM_DENIED_UNPAID", "done"), ("TAKEBACK", "work_now")], said[0]
    assert "took" in said[0][0][3] and "back" in said[0][0][3], "the denial's proof names the takeback, on the first run too"
    assert said[0] == said[1]
    w.store.close()


@pytest.mark.parametrize("after", ["_save_taken", "_mark_taken_listed"])
def test_a_check_that_fails_and_is_passed_over_undoes_nothing_of_the_ledger(tmp_path, kind, monkeypatch, after):
    """A check of EMA's reports that fails is noted and passed over: what it had begun to write is undone, and the run goes on and
    saves its items. The run's ledger came before it, so it keeps what the recoupment took, and the mark of the item that carries it."""
    w = _world(tmp_path, kind)
    er.ensure_schema(w.store.conn)
    detect.ensure_schema(w.store.conn)
    w.store.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('ema:key_salt', ?)", (SALT_HEX,))
    w.store.conn.commit()
    lg = el.Ledger.open(str(tmp_path / "ema_ledger.sqlite"))
    load(w.store, lg, tmp_path, [later()])
    lg.close()
    was, step, done, failed = getattr(Detector, after), Detector._ema_step, [], []

    def then(self, *a):
        was(self, *a)
        done.append(1)

    def fail_once(self, name, fn, *a, **k):
        def broken(*_a, **_k):
            raise Stopped(name)
        if done and not failed:
            failed.append(name)
            fn = broken
        return step(self, name, fn, *a, **k)
    monkeypatch.setattr(Detector, after, then)
    monkeypatch.setattr(Detector, "_ema_step", fail_once)
    w.run("r1", today="2026-09-20")
    assert failed, "a check ran after it, and failed"
    assert [r["signal"] for r in w.rows("signal = 'TAKEBACK'")] == ["TAKEBACK"]
    assert [(r[1], r[4]) for r in _kept(w.store.conn)["ledger_taken"]] == [(11760, 1)], (failed, _kept(w.store.conn))
    w.store.close()


KILLED = """
import os, sys
from remitwatch.detect import Detector, run_detection
Detector.resolve_elsewhere = lambda self: os._exit(9)
run_detection(sys.argv[1], "r2")
"""


def test_a_run_killed_in_between_leaves_the_last_runs_takebacks(tmp_path):
    """The server's process killed in the middle: nothing after the kill runs, and the next process opens the file as it is."""
    w = _world(tmp_path, "file")
    w.run("r1", today="2026-09-20")
    good, path = _kept(w.store.conn), str(tmp_path / "s.sqlite")
    w.store.close()
    got = subprocess.run([sys.executable, "-c", KILLED, path], cwd=ROOT, capture_output=True, text=True, timeout=100)
    assert got.returncode == 9, got.stderr[-2000:]
    c = sqlite3.connect(path)
    assert _kept(c) == good
    c.close()
