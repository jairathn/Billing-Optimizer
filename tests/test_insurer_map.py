"""The build of the insurer map (remitwatch/insurer_map.py, refresh): what the step after detection saves of a finished run.

Its rows for one whole invented practice are compared one by one with those tests/imap_world.py works out by counting. The
rest here is what that practice does not hold: every use of a line and the totals they have to give, each step of a price,
money answered more than once, Medicare's fee by state and place, odd dates and odd files, what may never be stored, and that
whatever goes wrong the run is finished and the last good map stays.

Everything is invented: names, member numbers, NPIs, claim ids, group numbers, plan names and amounts. Each test runs on both
kinds of store, the server's file and the image held in memory, unless it needs the file."""
from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import sys
from collections import Counter

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import activity, archive, detect, ema_reports, pipeline, ratebook, runlog, runtime, selfcheck, x12_837  # noqa: E402
from remitwatch import insurer_map as im, insurer_map_read as read  # noqa: E402
from remitwatch.mpfs import medicare_amount  # noqa: E402
from remitwatch.store import Store  # noqa: E402
from tests import imap_world as world  # noqa: E402
from tests.test_plan_rates import DOC, DOC2, DR, NP, NR, claim, many, pcn, reversal, types, visit  # noqa: E402
from tests.test_sizes_and_rates import World, sv  # noqa: E402

KINDS = ("file", "compact")
# Unless a test says otherwise a visit is of April 1, 2026, paid on April 15, and the newest remittance of every payer is of
# May 5 (run), so the year is the 12 full months before: May 2025 to April 2026
PAID, TODAY = "20260415", "2026-05-12"
ANTHEM, UNITED, UMR = ("ANTHEM", "ANTHM"), ("UNITED HEALTHCARE", "UHC"), ("UMR", "UMRTEST")
FULL = ("99213", "160.00", "72.00")         # the visit most tests bill: its code, the charge, what Anthem allows


@pytest.fixture(params=KINDS)
def w(request, tmp_path):
    made = World(tmp_path, request.param)
    yield made
    made.store.close()


def staff(w: World) -> None:
    """Medicare's payments that show DOC to be a physician and NP a nurse practitioner, 25 visits each (claims 1 to 64). Without
    them no clinician here has a known type."""
    types(w, (DOC, "127.80", DR, 1), (NP, "108.63", NR, 40))


def build(det: detect.Detector) -> None:
    """The map of a finished run, whole: no error, and nothing missed by any of its checks."""
    im.refresh(det)
    assert im.last_error(det.conn) == {}
    assert [c for c in im.info(det.conn)["checks"] if c["missed"]] == []


def close(w: World) -> None:
    """The newest remittance of every payer on file, with no claim on it."""
    for payer in w.store.conn.execute("SELECT DISTINCT payer_name, payer_id FROM transactions").fetchall():
        w.remit([""], "20260505", *payer)


def run(w: World) -> detect.Detector:
    close(w)
    det = w.run(today=TODAY)
    build(det)
    return det


def got(conn: sqlite3.Connection, table: str, where: str = "1=1", *args) -> list[dict]:
    cur = conn.execute(f"SELECT * FROM {table} WHERE {where}", args)
    names = [d[0] for d in cur.description]
    return [dict(zip(names, r)) for r in cur.fetchall()]


def plan(w: World, name: str) -> dict:
    """The one row of a plan, by its whole name."""
    rows = got(w.store.conn, "imap_plans", "name = ?", name)
    assert len(rows) == 1, [r["name"] for r in got(w.store.conn, "imap_plans")]
    return rows[0]


def cells(w: World, name: str, **by) -> list[dict]:
    where = " AND ".join(["plan_id = ?", *(f"{k} = ?" for k in by)])
    return got(w.store.conn, "imap_cells", where + " ORDER BY code, part, place, clinician", plan(w, name)["plan_id"], *by.values())


def cell(w: World, name: str, **by) -> dict:
    rows = cells(w, name, **by)
    assert len(rows) == 1, [(r["code"], r["part"], r["place"], r["clinician"]) for r in rows]
    return rows[0]


def uses(w: World, plan_id: str) -> dict[str, int]:
    return {r["use"]: r["lines"] for r in got(w.store.conn, "imap_uses", "plan_id = ?", plan_id)}


def tables(conn: sqlite3.Connection, mine: bool) -> dict[str, list[str]]:
    """Every row of the store as text: the map's own (mine), or all the others."""
    out = {}
    names = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
    for t in names:
        rows = [tuple(r) for r in conn.execute(f'SELECT * FROM "{t}"')]
        if t == "meta":
            rows = [r for r in rows if str(r[0]).startswith("imap:") == mine and r[0] != im.ERROR_KEY]
        elif t.startswith("imap_") != mine:
            continue
        out[t] = sorted(map(repr, rows))
    return out


def on_patient(i: int, allowed: str = "72.00", *, code: str = FULL[0], charge: str = FULL[1], **kw) -> str:
    """A visit allowed in full and paid nothing: all of it goes to the patient's deductible."""
    cas = f"CAS*CO*45*{float(charge) - float(allowed):.2f}~CAS*PR*1*{allowed}~"
    dos = kw.pop("dos", "20260301")
    return claim(i, sv(code, charge, "0.00", allowed, "1", cas, dos, kw.pop("mods", "")), charge, "0.00", dos=dos, **kw)


def taken_off_patient(i: int, allowed: str = "72.00") -> str:
    """The insurer's reversal of on_patient: the charge and the patient's share again, below zero."""
    code, charge, _ = FULL
    line = (f"SVC*HC:{code}*-{charge}*0.00**-1~DTM*472*20260301~CAS*CO*45*-{float(charge) - float(allowed):.2f}~"
            f"CAS*PR*1*-{allowed}~")
    return claim(i, line, f"-{charge}", "0.00", dos="20260301", status="22")


def denied(i: int, dos: str = "20260301", status: str = "1", **kw) -> str:
    return claim(i, sv(FULL[0], FULL[1], "0.00", None, "1", f"CAS*CO*16*{FULL[1]}~", dos), FULL[1], "0.00", dos=dos, status=status, **kw)


# ============================================================================================ the shared practice, row by row
@pytest.mark.parametrize("kind", KINDS)
def test_the_build_saves_the_shared_practice_row_by_row(kind, tmp_path):
    """Every row of every table, as counting the practice's visits gives it (imap_world: the prices, Medicare's fee, the
    folds, the ids, the lines behind each row and the short payments)."""
    st = Store(str(tmp_path / "s.sqlite")) if kind == "file" else Store(":memory:", compact=True)
    world.load(st)
    det = detect.Detector(st, world.RUN, today=world.TODAY)
    det.run()
    build(det)
    assert world.wrong_rows(st.conn) == []
    st.close()


# =============================================================================================== every line once, by its use
def every_use(w: World) -> None:
    """Twelve visits paid in full and a line of every other use, all Anthem's; the last three are made in the store itself."""
    w.remit(many(100, 12, *FULL), PAID, *ANTHEM)
    cut = sv("17110", "180.00", "50.00", "50.00", "1", "CAS*CO*45*80.00~CAS*CO*59*50.00~")          # the second procedure's half
    w.remit([visit(200, *FULL), claim(201, cut, "180.00", "50.00"),
             claim(202, sv("99213", "160.00", "72.00", None, "1", "CAS*CO*45*88.00~"), "160.00", "72.00"),        # no allowed amount
             on_patient(203), denied(204), on_patient(205, status="4"), visit(206, "99213", "160.00", "20.00", status="2"),
             denied(207, status="23"), visit(208, "11102", "150.00", "90.00")], "20260402", *ANTHEM)
    w.remit([reversal(200, *FULL)], PAID, *ANTHEM)
    w.remit([visit(300, *FULL)], "20260410", *ANTHEM)           # its remittance goes missing
    w.remit([visit(301, *FULL)], "20260411", *ANTHEM)           # its claim does
    c = w.store.conn
    c.execute("UPDATE lines SET procedure_code = NULL WHERE patient_control_number = ?", (pcn(208),))
    c.execute("DELETE FROM transactions WHERE transaction_key = (SELECT transaction_key FROM lines WHERE patient_control_number = ?)", (pcn(300),))
    c.execute("DELETE FROM claims WHERE patient_control_number = ?", (pcn(301),))
    c.commit()


def test_every_line_on_file_has_one_use_and_the_totals_are_the_stores_own(w):
    every_use(w)
    # and a remittance sent twice: the store hides one of the two
    twice = w.tmp / "twice.RMT"
    twice.write_bytes((w.tmp / "r0001.RMT").read_bytes().replace(b"MAIN ST", b"MAIN STREET"))
    w.store.ingest_835_paths([str(twice)])
    w.store.mark_superseded()
    run(w)
    conn, info = w.store.conn, im.info(w.store.conn)
    row = plan(w, "Anthem commercial PPO")
    assert uses(w, row["plan_id"]) == {"no_code": 1, "reversal": 1, "second": 1, "other": 1, "replaced": 1, "patient": 1, "nothing": 2,
                                       "no_allowed": 1, "full": 12, "special": 1}
    assert uses(w, im.NO_PLAN) == {"orphan": 2}
    direct = tuple(conn.execute("""SELECT COUNT(*), SUM(paid_cents) FROM lines WHERE transaction_key NOT IN
                                   (SELECT transaction_key FROM transactions WHERE superseded = 1)""").fetchone())
    assert (info["lines"], info["paid_cents"]) == direct
    assert tuple(conn.execute("SELECT SUM(lines), SUM(paid_cents) FROM imap_uses").fetchone()) == direct
    assert (info["copies_lines"], info["copies_paid_cents"]) == (12, 12 * 7200)
    ratebook.build(conn, log=lambda *_a: None)
    assert tuple(conn.execute("SELECT SUM(lines), SUM(paid_cents) FROM rate_book_recon").fetchone()) == direct


def test_an_answer_that_does_not_stand_is_no_other_procedure_of_the_day(w):
    """Two excisions of one patient and day on one claim, both left to the patient. The insurer answers again: one still is, the other it refuses. It
    allowed one procedure that day. Where its newest answer allows both, each is beside the other."""
    staff(w)
    day = "20260301"
    owed, refused = (sv("11402", "250.00", "0.00", allowed, "1", cas, day) for allowed, cas in (
        ("100.00", "CAS*CO*45*150.00~CAS*PR*1*100.00~"), ("250.00", "CAS*CO*97*250.00~")))
    w.remit(many(100, 12, *FULL) + [claim(k, owed + owed, "500.00", "0.00", dos=day) for k in (200, 201)], MARCH, *ANTHEM)
    w.remit([claim(200, owed + refused, "500.00", "0.00", dos=day), claim(201, owed + owed, "500.00", "0.00", dos=day)], APRIL, *ANTHEM)
    run(w)
    of = w.store.conn.execute("""SELECT l.patient_control_number, m.beside FROM imap_lines m JOIN lines l USING (line_key)
                                 WHERE l.procedure_code = '11402' ORDER BY l.line_key""").fetchall()
    assert [tuple(r) for r in of] == [(pcn(200), 0), (pcn(201), 1), (pcn(201), 1)]


def test_visits_listed_again_on_claims_read_before_the_store_kept_what_they_took_off(w):
    """The store fills claim_paid_minus_lines_cents for the claims it reads since it has that column. 12 visits paid $72.00 and listed again
    on claims read before: what a claim took off is what it paid less than its lines, so they are 12 visits all the same."""
    staff(w)
    w.remit(many(100, 12, *FULL, dos="20260301"), MARCH, *ANTHEM)
    w.remit([again(100 + k) for k in range(12)], APRIL, *ANTHEM)
    w.store.conn.execute("UPDATE claims SET claim_paid_minus_lines_cents = NULL")
    run(w)
    assert uses(w, plan(w, "Anthem commercial PPO")["plan_id"]) == {"replaced": 12, "full": 12}
    assert (cell(w, "Anthem commercial PPO")["year_units"], cell(w, "Anthem commercial PPO")["price_lines"]) == (12, 12)


def test_money_paid_or_taken_at_the_claim_itself_is_beside_the_lines(w):
    """What a claim pays and its lines do not: three visits listed again and taken off at the claim, one paid 50 cents of interest and one
    paid without a line. Lines and claims together are what the remittances paid; a remittance sent twice counts once."""
    w.remit(many(100, 12, *FULL), "20260310", *ANTHEM)
    w.remit([again(100 + k) for k in range(3)] + [at_claim(visit(200, *FULL), "72.50"), claim(201, "", "160.00", "40.00")], PAID, *ANTHEM)
    twice = w.tmp / "twice.RMT"
    twice.write_bytes((w.tmp / "r0002.RMT").read_bytes().replace(b"MAIN ST", b"MAIN STREET"))
    w.store.ingest_835_paths([str(twice)])
    w.store.mark_superseded()
    # (a claim stored before the store kept this figure)
    w.store.conn.execute("UPDATE claims SET claim_paid_minus_lines_cents = NULL WHERE patient_control_number = ?", (pcn(200),))
    run(w)
    info, a = im.info(w.store.conn), read.list_answer(w.store.conn)["accounting"]
    assert (info["claims_beyond_cents"], info["claims_beyond_n"]) == (a["claims_beyond_cents"], a["claims_beyond_n"]) == (-3 * 7200 + 50 + 4000, 5)
    assert (info["paid_cents"], info["paid_cents"] + info["claims_beyond_cents"]) == (16 * 7200, 12 * 7200 + 7250 + 4000)


def test_the_years_money_of_each_use(w):
    """What the 12 months charged, allowed, paid and left to the patient, a use at a time; a line whose remittance is missing
    by the payment date it carries itself."""
    every_use(w)
    w.remit([visit(400, *FULL, dos="20250301")], "20250401", *ANTHEM)          # paid a month before the year begins
    run(w)
    year = {r["use"]: tuple(r.values())[4:] for r in got(w.store.conn, "imap_uses", "plan_id = ?", plan(w, "Anthem commercial PPO")["plan_id"])}
    assert year["full"] == (12, 12 * 16000, 12 * 7200, 12 * 7200, 0)
    assert year["patient"] == (1, 16000, 7200, 0, 7200)
    assert year["special"] == (1, 18000, 5000, 5000, 0)
    assert uses(w, plan(w, "Anthem commercial PPO")["plan_id"])["full"] == 13
    orphans = got(w.store.conn, "imap_uses", "use = 'orphan'")
    assert [tuple(r.values()) for r in orphans] == [("", "orphan", 2, 14400, 2, 32000, 14400, 14400, 0)]
    # the rows of the page add up to the uses that make the year
    rows = cells(w, "Anthem commercial PPO")
    assert [sum(r[f"year_{k}_cents"] for r in rows) for k in ("charge", "allowed", "paid", "patient")] == \
        [12 * 16000 + 16000 + 18000, 12 * 7200 + 7200 + 5000, 12 * 7200 + 5000, 7200]


@pytest.mark.parametrize("loses", ["a line", "a cent", "a price", "a line of a row", "a claim's cent"])
def test_a_build_that_loses_anything_saves_nothing_and_keeps_the_last_map(w, monkeypatch, loses):
    w.remit(many(100, 12, *FULL), PAID, *ANTHEM)
    run(w)
    before = tables(w.store.conn, mine=True)
    det = w.run(today=TODAY)
    with monkeypatch.context() as m:
        if loses == "a line":
            det.lines.pop()
        elif loses == "a cent":
            det.lines[0].paid_cents += 1
        elif loses == "a price":
            det.rate_lines = tuple(of[:-1] for of in det._rate_lines())
        elif loses == "a claim's cent":
            w.store.conn.execute("UPDATE claims SET paid_cents = paid_cents + 1 WHERE patient_control_number = ?", (pcn(100),))
        else:
            m.setattr(im._Build, "_kept", lambda _self, l: l is not det.lines[3])
        im.refresh(det)
    error = im.last_error(w.store.conn)
    assert (error["type"], error["version"], set(error)) == ("WrongTotal", im.VERSION, {"type", "version", "at"})
    assert tables(w.store.conn, mine=True) == before
    w.store.conn.execute("UPDATE claims SET paid_cents = 7200")
    build(w.run(today=TODAY))           # and the next good build clears the error


def test_a_price_read_on_other_lines_than_detections_is_counted_and_saved(w):
    """The build's second check: the lines behind each price are the ones detection read it on. It says how many are not, and
    does not hold back the map."""
    w.remit(many(100, 24, *FULL), PAID, *ANTHEM)
    close(w)
    det = w.run(today=TODAY)
    det.yard_obs["Anthem / BCBS", "2026", "99213", "office", ""][7200] -= 3
    im.refresh(det)
    assert im.last_error(w.store.conn) == {} and im.info(w.store.conn)["cells"] == 1
    assert {c["name"]: c["missed"] for c in im.info(w.store.conn)["checks"]} == \
        {"lines and cents": 0, "lines behind prices": 3, "rows and plans": 0, "items on a plan": 0}


# ============================================================================================================== it only reads
def test_the_build_writes_its_own_tables_and_nothing_else(w):
    every_use(w)
    close(w)
    det = w.run(today=TODAY)
    before = tables(w.store.conn, mine=False)
    build(det)
    after = tables(w.store.conn, mine=False)
    assert [t for t in {**before, **after} if before.get(t) != after.get(t)] == []
    assert not w.store.conn.in_transaction


@pytest.fixture
def on_server(tmp_path, monkeypatch) -> str:
    """The shared practice in a server's store, on its own day. The path of the store."""
    monkeypatch.setattr(runtime, "practice_today", lambda *_a: world.TODAY)
    path = str(tmp_path / "s.sqlite")
    st = Store(path)
    world.load(st)
    ema_reports.key_salt(st.conn)
    st.conn.commit()
    st.close()
    return path


def test_an_analysis_finds_the_same_with_and_without_the_map(on_server, monkeypatch):
    """Findings, rates, exposure and everything else detection saves: the same rows whether the map is made or not."""
    other = on_server + ".without"
    shutil.copy(on_server, other)
    detect.run_detection(on_server, "run-1")
    monkeypatch.setattr(im, "refresh", lambda _det: None)
    detect.run_detection(other, "run-1")
    clock = re.compile(r"\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d[^']*|(?<=\"seconds\": )[\d.]+")
    saved = []
    for path in (on_server, other):
        conn = sqlite3.connect(path)
        saved.append({t: sorted(clock.sub("", r) for r in rows) for t, rows in tables(conn, mine=False).items()})
        assert bool(im.info(conn)) == (path == on_server)
        conn.close()
    assert len(saved[0]["findings"]) and [t for t in {**saved[0], **saved[1]} if saved[0].get(t) != saved[1].get(t)] == []


def _full_disk(monkeypatch) -> None:
    """The store may not grow by a page once the build has begun to write."""
    real = im.ensure_schema

    def no_room(conn):
        real(conn)
        conn.execute("CREATE TABLE imap_padding AS SELECT * FROM lines")
        # (the pages the last map's rows and the run's earlier steps gave back are room too: each row written takes more than they hold)
        conn.execute("CREATE TEMP TRIGGER imap_pad AFTER INSERT ON main.imap_lines BEGIN INSERT INTO imap_padding SELECT * FROM lines; END")
        conn.execute(f"PRAGMA max_page_count = {conn.execute('PRAGMA page_count').fetchone()[0]}")
    monkeypatch.setattr(im, "ensure_schema", no_room)


@pytest.mark.parametrize("fault,said", [("bug", "KeyError"), ("half written", "ZeroDivisionError"), ("disk", "OperationalError"), ("clock", "TooSlow"),
                                        ("held", "OperationalError")])
def test_whatever_goes_wrong_the_run_is_finished_and_the_last_map_stays(on_server, monkeypatch, fault, said):
    detect.run_detection(on_server, "run-1")
    conn = sqlite3.connect(on_server)
    before = tables(conn, mine=True)
    findings = conn.execute("SELECT COUNT(*) FROM findings").fetchone()[0]
    caught = []
    real = runlog.caught
    monkeypatch.setattr(im.runlog, "caught", lambda exc, step, **kw: caught.append((type(exc).__name__, step)) or real(exc, step, **kw))
    with monkeypatch.context() as m:
        if fault == "bug":
            m.setattr(im._Build, "_price", lambda *_a: {}["CB0000001C017"])
        elif fault == "half written":
            wide = len(conn.execute("SELECT * FROM imap_lines LIMIT 0").description)
            m.setattr(im._Build, "_line_rows", lambda _self: ((1 / n,) * wide for n in (1, 0)))
        elif fault == "disk":
            _full_disk(m)
        elif fault == "clock":
            m.setattr(im, "STEP_SECONDS", -1)
        else:           # another program holds the store when the build wants to write
            check = im._Build._check
            other = sqlite3.connect(on_server, isolation_level=None)

            def held(self):
                check(self)
                self.conn.execute("PRAGMA busy_timeout = 1")
                other.execute("BEGIN IMMEDIATE")
            m.setattr(im._Build, "_check", held)
        summary = detect.run_detection(on_server, "run-2")
        if fault == "held":
            other.close()
    assert sum(summary.values()) and conn.execute("SELECT COUNT(*) FROM findings").fetchone()[0] == findings
    assert [r[0] for r in conn.execute("SELECT run_id FROM detection_runs ORDER BY rowid")] == ["run-1", "run-2"]
    assert tables(conn, mine=True) == before and im.info(conn)["run_id"] == "run-1"
    assert caught[0] == (said, "insurer_map")
    # (a store held by another program cannot be told what went wrong: the run's log has it, and the build's own note stays)
    assert im.last_error(conn)["type"] == (im.CUT_OFF if fault == "held" else said) and "CB0000001" not in json.dumps(im.last_error(conn))
    detect.run_detection(on_server, "run-3")
    assert im.info(conn)["run_id"] == "run-3" and im.last_error(conn) == {}
    conn.close()


def test_the_step_is_in_the_runs_log_with_counts_only(on_server):
    st = Store(on_server)
    rl = runlog.start_run("cycle", trigger="manual", db_path=on_server, conn=st.conn, host="server")
    try:
        detect.run_detection(on_server, rl.run_id)
        step = next(s for s in rl.manifest["steps"] if s["step"] == im.STEP)
    finally:
        rl.finish()
        st.close()
    assert step["counts"]["plans"] == 17 and step["counts"]["missed_lines_and_cents"] == 0
    assert all(type(n) is int for n in step["counts"].values())


# ================================================================================================================ the prices
def test_a_price_list_is_detections_own_record_of_it(w):
    """Every row of imap_list_prices is Detector.yard's, and what it pays a PA or NP is Detector._np_rate's answer: here read
    on their own lines for a visit, and for a destruction the 85 percent this payer pays them on the visit."""
    staff(w)
    w.remit(many(100, 30, *FULL) + many(130, 24, "99213", "160.00", "61.20", npi=NP, prov=NR)
            + many(160, 24, "17110", "180.00", "100.00") + many(190, 24, "11102", "150.00", "90.00")
            + many(220, 24, "11102", "150.00", "76.50", npi=NP, prov=NR), PAID, *ANTHEM)
    det = run(w)
    conn = w.store.conn
    lists = {im.list_id(im.map_key(conn), group): group for group, *_ in det.yard}
    rows = got(conn, "imap_list_prices")
    assert len(rows) >= 4
    for r in rows:
        group = lists[r["list_id"]]
        record = det.yard[group, r["year"], r["code"], r["place"], r["part"]]
        assert (r["price_cents"], r["lines"], r["share"], r["lines_all"], r["middle_cents"]) == \
            (record["mode"], record["n"], round(record["share"], 4), record["n_all"], record["mid"])
        assert (r["pa_np_cents"], r["pa_np_how"]) == det._np_rate(record, group, r["year"], det.kind_of_group[group], r["code"])
    anthem = {r["code"]: (r["price_cents"], r["pa_np_cents"]) for r in rows if lists[r["list_id"]] == "Anthem / BCBS"}
    assert anthem == {"99213": (7200, 6120), "17110": (10000, 8500), "11102": (9000, 7650)}
    # the plan's own rows: its own payments for the visit, and the list's 85 percent for a PA's destruction nobody has been paid yet
    assert {r["clinician"]: (r["price_cents"], r["price_from"], r["price_lines"]) for r in cells(w, "Anthem commercial PPO", code="99213")} == \
        {"physician": (7200, "plan", 30), "pa_np": (6120, "plan", 24)}


def test_a_payer_that_pays_a_pa_in_full_has_the_full_price_for_them(w):
    staff(w)
    w.remit(many(100, 30, *FULL) + many(130, 24, *FULL, npi=NP, prov=NR) + many(160, 24, "11102", "150.00", "90.00")
            + many(190, 24, "11102", "150.00", "90.00", npi=NP, prov=NR), PAID, *ANTHEM)
    run(w)
    assert [r["pa_np_cents"] for r in got(w.store.conn, "imap_list_prices", "code = '99213' AND price_cents = 7200")] == [7200]
    assert cell(w, "Anthem commercial PPO", code="99213", clinician="pa_np")["list_cents"] == 7200


def test_a_payer_that_pays_pas_by_the_offices_state_has_no_one_price_for_them(w):
    """NPs in full at Kentucky's offices, 85 percent at Indiana's (tests/test_plan_rates.py reads the rule itself): whichever
    of the two most of their visits show, it is not what the list pays a PA."""
    ky, ind = ([f"2026{month}{day:02d}" for day in range(1, 21)] for month in ("02", "03"))
    np = {"npi": NP, "prov": NR}
    w.remit(many(1, 25, "99214", "223.65", "127.80", cfi="MB") + [visit(40 + k, "99214", "223.65", "108.63", cfi="MB", dos=d, **np) for k, d in enumerate(ky)],
            PAID, "KY MEDICARE", "15102")
    w.remit([visit(70 + k, "99214", "223.65", "108.63", cfi="MB", dos=d, **np) for k, d in enumerate(ind)], PAID, "IN MEDICARE", "08102")
    w.remit(many(100, 20, "99214", "223.65", "110.43") + [visit(200 + k, "99214", "223.65", "110.43", dos=d, **np) for k, d in enumerate(ky[:12])]
            + [visit(300 + k, "99214", "223.65", "93.87", dos=d, **np) for k, d in enumerate(ind[:16])], PAID, *UNITED)
    det = run(w)
    assert det._np_state_of("UnitedHealthcare", "UnitedHealthcare", "2026")
    assert [(r["price_cents"], r["pa_np_cents"], r["pa_np_how"]) for r in got(w.store.conn, "imap_list_prices", "price_cents = 11043")] == [(11043, None, "")]


# A plan's own lines (allowed, how many) beside a list that pays $72.00 -> (where its price is from, the price, the lines and
# their share). 'list' rests on the list's own lines: LIST of LIST_ALL
STEPS = {
    "ALDER PPO": ([("69.12", 24)], ("plan", 6912, 24, 1.0)),                # 4 percent under its list: its own
    "ASPEN PPO": ([("72.00", 12)], ("list", 7200, "list", "list")),         # too few of its own, and they agree
    "BEECH PPO": ([("60.00", 12)], ("few", 6000, 12, 1.0)),                 # too few, and they say otherwise: never the list's
    "BIRCH PPO": ([("72.00", 6), ("60.00", 6)], ("list", 7200, "list", "list")),        # half of them agree
    "CEDAR PPO": ([("72.00", 5), ("60.00", 7)], ("few", 6000, 12, 0.5833)),             # less than half
    "ELDER PPO": ([("70.00", 12), ("76.00", 12)], ("differ", None, 24, None)),          # two amounts, side by side
    "HAZEL PPO": ([("60.00", 4)], ("none", None, 4, None)),                 # too few even for "few"
    "LILAC PPO": ([("60.00", 5)], ("few", 6000, 5, 1.0)),
    "MAPLE PPO": ([("72.00", 300)], ("plan", 7200, 300, 1.0)),
    "OLIVE PPO": ([], ("list", 7200, "list", "list")),                      # nothing of its own at a full price
    "PEACH PPO": ([("65.00", 12), ("58.00", 8)], ("plan", 6500, 20, 0.6)),              # just enough lines, and just enough agree
    "ROWAN PPO": ([("65.00", 11), ("58.00", 9)], ("differ", None, 20, None)),           # one too few agree
    "SUMAC PPO": ([("65.00", 19)], ("few", 6500, 19, 1.0)),                 # one line too few
}


def test_each_step_of_a_plans_price(w):
    staff(w)
    n = 1000
    for name, (paid, _want) in STEPS.items():
        claims = []
        for allowed, k in paid:         # (each amount on both days: one after the other they are a price that moved, tests/test_insurer_moves.py)
            claims += [visit(n + i, "99213", "160.00", allowed, cls=name, dos=("20260310", "20260110")[i % 2]) for i in range(k)]
            n += k
        # a visit with the second visit's cut (a line with no price to read) and patients enough for a row of its own
        cut = sv("99213", "160.00", "36.00", "36.00", "1", "CAS*CO*45*88.00~CAS*CO*59*36.00~")
        claims += [claim(n, cut, "160.00", "36.00", cls=name)] + many(n + 1, 11, "17110", "180.00", "100.00", cls=name)
        n += 12
        w.remit(claims, PAID, *ANTHEM)
    run(w)
    record = got(w.store.conn, "imap_list_prices", "code = '99213'")
    assert len(record) == 1 and record[0]["price_cents"] == 7200 and record[0]["share"] > 0.6
    on_list = {"list": record[0]["lines"]}, {"list": record[0]["share"]}
    for name, (_paid, (source, cents, lines, share)) in STEPS.items():
        r = cell(w, f"Anthem commercial PPO ({name})", code="99213")
        assert (r["price_from"], r["price_cents"], r["price_lines"], r["price_share"]) == \
            (source, cents, on_list[0].get(lines, lines), on_list[1].get(share, share)), name
        assert r["list_cents"] == (7200 if source != "none" else None), name


def test_a_list_too_few_payments_say_or_too_few_agree_on_prices_nothing(w):
    """19 lines behind a list, and 24 of which 14 agree (58 percent): no plan gets a price from either."""
    staff(w)
    for code, amounts in (("99213", [("72.00", 19)]), ("11102", [("90.00", 14), ("80.00", 5), ("70.00", 5)])):
        for at, (allowed, k) in enumerate(amounts):
            w.remit(many(100 + 50 * at, k, code, "160.00", allowed, cls="MAPLE PPO"), PAID, *ANTHEM)
    w.remit([visit(300 + k, code, "160.00", "72.00" if code == "99213" else "90.00", cls="ASPEN PPO", pat=300 + k)
             for k, code in enumerate(["17110"] * 11)], PAID, *ANTHEM)
    cut = "CAS*CO*45*88.00~CAS*CO*59*36.00~"
    w.remit([claim(400 + k, sv(code, "160.00", "36.00", "36.00", "1", cut), "160.00", "36.00", cls="ASPEN PPO")
             for k, code in enumerate(("99213", "11102"))], PAID, *ANTHEM)
    run(w)
    for code in ("99213", "11102"):
        r = cell(w, "Anthem commercial PPO (ASPEN PPO)", code=code)
        assert (r["price_from"], r["price_cents"], r["list_cents"], r["price_year"]) == ("none", None, None, None), code


def test_the_newest_year_or_the_one_before_it(w):
    """A code with 24 payments of 2025 and 6 of 2026 keeps last year's price; one with 24 of each has this year's, and last
    year's beside it; and last year's list price is never put beside a price of the plan's own."""
    staff(w)
    w.remit(many(100, 24, *FULL, dos="20251001") + many(130, 24, "11102", "150.00", "88.00", dos="20251001"), "20251015", *ANTHEM)
    w.remit(many(160, 6, "99213", "160.00", "75.00") + many(170, 24, "11102", "150.00", "90.00"), PAID, *ANTHEM)
    run(w)
    r = {r["code"]: r for r in cells(w, "Anthem commercial PPO")}
    assert (r["99213"]["price_year"], r["99213"]["price_cents"], r["99213"]["last_cents"]) == ("2025", 7200, None)
    assert (r["11102"]["price_year"], r["11102"]["price_cents"], r["11102"]["last_cents"], r["11102"]["last_list_cents"]) == ("2026", 9000, 8800, 8800)


def test_a_few_payments_that_agree_say_more_than_last_years_that_do_not(w):
    """In January: 24 payments of last year at two amounts and 6 of the new year at one. The new year's price is shown, as one on
    few payments. Where the new year's 24 agree on none, that is what is shown, whatever last year's price was."""
    staff(w)
    w.remit(many(100, 12, *FULL, dos="20251001") + many(120, 12, "99213", "160.00", "61.00", dos="20251001")
            + many(140, 24, "11102", "150.00", "88.00", dos="20251001"), "20251015", *ANTHEM)
    w.remit(many(170, 6, "99213", "160.00", "75.00") + many(180, 12, "11102", "150.00", "90.00") + many(200, 12, "11102", "150.00", "70.00"),
            PAID, *ANTHEM)
    run(w)
    r = {r["code"]: (r["price_from"], r["price_cents"], r["price_year"], r["price_lines"], r["last_cents"]) for r in cells(w, "Anthem commercial PPO")}
    assert r == {"99213": ("few", 7500, "2026", 6, None), "11102": ("differ", None, "2026", 24, None)}


# What a plan's own 99213s were allowed (year, amount, how many), beside a list that paid $70.00 in 2024, $71.00 in 2025 and $75.60 in 2026
# -> what the page shows: where the price is from, the price, its year, and the one of the year before
JANUARY = {
    "ALDER PPO": ([("2025", "50.40", 40)], ("plan", 5040, "2025", None)),                 # paid less than the list: its own, with its year
    "ASPEN PPO": ([("2025", "71.00", 40)], ("list", 7560, "2026", 7100)),                 # paid what the list paid
    "BEECH PPO": ([("2025", "71.00", 3)], ("list", 7560, "2026", 7100)),                  # the same, on few payments
    "BIRCH PPO": ([], ("list", 7560, "2026", 7100)),                                      # never paid at full price: nothing says otherwise
    "CEDAR PPO": ([("2025", "50.40", 20), ("2025", "60.00", 20)], ("differ", None, "2025", None)),      # no one price
    "ELDER PPO": ([("2025", "50.40", 8)], ("few", 5040, "2025", None)),                   # few payments, and they say otherwise
    "HAZEL PPO": ([("2025", "50.40", 3)], ("none", None, None, None)),                    # too few to show, and they say otherwise too
    "LILAC PPO": ([("2024", "50.40", 40)], ("none", None, None, None)),                   # paid less the year before that, and nothing since
    "MAPLE PPO": ([("2024", "70.00", 40)], ("list", 7560, "2026", 7100)),                 # the same, but paid what the list paid
    "OAK PPO": ([("2025", "50.40", 40), ("2026", "75.60", 1)], ("list", 7560, "2026", None)),   # its first payment this year is the list's:
    #                                                                                       the list's price of last year was not what it paid
    "ROWAN PPO": ([("2025", "50.40", 40), ("2026", "52.92", 1)], ("plan", 5040, "2025", None)),         # its first payment is not
}


def test_a_new_year_shows_the_lists_price_only_to_a_plan_that_was_paid_it(w):
    """In January a plan has no payment of the new year yet, and its price list has enough, by another plan that uses it more. The list's
    price is the plan's only where its own payments said so the last time they said anything."""
    staff(w)
    for at, (year, amount) in enumerate((("2024", "70.00"), ("2025", "71.00"), ("2026", "75.60"))):
        w.remit(many(20000 + 1000 * at, 300, "99213", "160.00", amount, cls="TULIP PPO", dos=f"{year}0110"), f"{year}0120", *ANTHEM)
    n = 2000
    for name, (paid, _want) in JANUARY.items():
        w.remit(many(n, 11, "17110", "180.00", "100.00", cls=name, dos="20260110") + [on_patient(n + 20, "75.60", cls=name, dos="20260112")], "20260120", *ANTHEM)
        for at, (year, amount, k) in enumerate(paid):
            w.remit(many(n + 100 + 50 * at, k, "99213", "160.00", amount, cls=name, dos=f"{year}0110"), f"{year}0120", *ANTHEM)
        n += 1000
    run(w)
    said = {name: next((r["price_from"], r["price_cents"], r["price_year"], r["last_cents"]) for r in cells(w, f"Anthem commercial PPO ({name})", code="99213"))
            for name in JANUARY}
    assert said == {name: want for name, (_paid, want) in JANUARY.items()}


def test_the_money_allowed_at_an_earlier_years_price_is_counted_apart(w):
    """An insurer cut a visit from $100.00 to $70.00 with the new year. Of the $6,800.00 the 12 months allowed on 40 visits of October and 40 of
    March, $4,000.00 was allowed at the old price: today's ratio on all of it would ask for too much. Nothing is older than a price of last
    year, or than no price."""
    staff(w)
    before = dict(dos="20251006")
    w.remit(many(100, 40, "99213", "160.00", "100.00", **before) + many(150, 40, "99213", "160.00", "70.00")
            + many(200, 40, "99213", "160.00", "85.00", npi=NP, prov=NR, **before) + many(250, 40, "99213", "160.00", "59.50", npi=NP, prov=NR)
            + [nobody(300, "45.00", **before), nobody(301, "50.00")], PAID, *ANTHEM)
    w.remit(many(400, 40, "99213", "160.00", "100.00", **before) + [visit(450, "99213", "160.00", "55.00"), visit(451, "99213", "160.00", "60.00")], PAID, *UNITED)
    run(w)
    said = {(r["clinician"], r["price_year"], r["price_cents"]): (r["year_allowed_cents"], r["year_older_cents"]) for r in cells(w, "Anthem commercial PPO")}
    assert said == {("physician", "2026", 7000): (680000, 400000), ("pa_np", "2026", 5950): (40 * 8500 + 40 * 5950, 40 * 8500), ("unnamed", None, None): (9500, 0)}
    last = cell(w, "UnitedHealth commercial PPO")
    assert (last["price_year"], last["price_cents"], last["year_allowed_cents"], last["year_older_cents"]) == ("2025", 10000, 411500, 0)


def nobody(i: int, allowed: str, **kw) -> str:
    """A visit that names no clinician."""
    return visit(i, "99213", "160.00", allowed, **kw).replace(f"NM1*82*{DR}****XX*{DOC}~", "")


def test_a_clinician_not_named_joins_the_price_they_were_paid(w):
    """Visits that name no clinician: paid the physicians' price or within 1 percent of it, the PAs', and neither."""
    staff(w)
    w.remit(many(100, 24, *FULL) + many(130, 24, "99213", "160.00", "61.20", npi=NP, prov=NR)
            + [nobody(200, "72.00"), nobody(201, "72.72"), nobody(202, "71.28"), nobody(203, "61.20"), nobody(204, "72.73"), nobody(205, "50.00")],
            PAID, *ANTHEM)
    run(w)
    rows = {r["clinician"]: (r["year_lines"], r["price_cents"], r["price_from"], r["price_lines"]) for r in cells(w, "Anthem commercial PPO")}
    # (a price is read on every line not known to be a PA's: the six are among the physicians' 30)
    assert rows == {"physician": (27, 7200, "plan", 30), "pa_np": (25, 6120, "plan", 24), "unnamed": (2, None, "none", 2)}
    alone = cell(w, "Anthem commercial PPO", clinician="unnamed")
    assert alone["price_year"] is None and alone["medicare_cents"] is None and alone["few_patients"] == 1


def test_visits_that_name_nobody_do_not_outvote_the_physicians(w):
    """25 visits of a known physician at $72.00 and 25 of an NP's at $61.20; of 65 that name nobody, 10 at $72.00 and 55 at $61.20. Together
    the ones not known to be an NP's say $61.20, but those 55 are an NP's by their price: a physician is paid $72.00, 80.43 percent of
    Medicare's fee, by the plan and by its price list. A plan on that list with nothing of its own at full price has $72.00 too."""
    staff(w)
    w.remit(many(100, 25, *FULL) + many(130, 25, "99213", "160.00", "61.20", npi=NP, prov=NR) + [nobody(200 + k, "72.00") for k in range(10)]
            + [nobody(220 + k, "61.20") for k in range(55)] + [on_patient(300 + k, cls="MAPLE PPO") for k in range(12)], PAID, *ANTHEM)
    run(w)
    said = {r["clinician"]: (r["price_from"], r["price_cents"], r["price_lines"], r["list_cents"], r["year_lines"]) for r in cells(w, "Anthem commercial PPO")}
    assert said == {"physician": ("plan", 7200, 25, 7200, 35), "pa_np": ("plan", 6120, 25, 6120, 80)}
    top = next(r for r in read.plan_answer(w.store.conn, plan(w, "Anthem commercial PPO")["plan_id"])["rows"] if r["clinician"] == "physician")
    assert (top["pct"], top["gain_cents"]) == (0.8043, 35 * (8952 - 7200))
    assert [(r["price_from"], r["price_cents"], r["price_lines"]) for r in cells(w, "Anthem commercial PPO (MAPLE PPO)")] == [("list", 7200, 25)]
    assert [(r["price_cents"], r["pa_np_cents"], r["lines"], r["lines_all"]) for r in got(w.store.conn, "imap_list_prices", "code = '99213' AND price_cents < 8000")] == \
        [(7200, 6120, 25, 115)]


# Known physicians' visits (allowed, how many), beside 30 at $61.20 that name nobody -> the physicians' price of the plan
KNOWN = {
    "ELDER PPO": ([("72.00", 8)], ("few", 7200, 8)),                        # too few for a price that is printed, and they say it alone
    "MAPLE PPO": ([("72.00", 4)], ("plan", 6120, 34)),                      # too few to say anything
    "OAK PPO": ([("72.00", 5), ("65.00", 4)], ("plan", 6120, 39)),          # they do not agree (56 percent)
    "ROWAN PPO": ([("61.80", 16)], ("plan", 6120, 46)),                     # within 1 percent: one price, on all of them
    "CEDAR PPO": ([("72.00", 6), ("65.00", 4)], ("few", 7200, 10)),         # just enough agree (60 percent)
}


def test_how_many_known_physicians_say_a_price_alone(w):
    staff(w)
    for n, (name, (paid, _want)) in enumerate(KNOWN.items()):
        at = 1000 * (n + 1)
        w.remit([nobody(at + k, "61.20", cls=name) for k in range(30)], PAID, "PAYER " + name.split()[0], "PAYR" + str(n))
        for allowed, k in paid:
            w.remit(many(at + 100 + int(float(allowed)), k, "99213", "160.00", allowed, cls=name), PAID, "PAYER " + name.split()[0], "PAYR" + str(n))
    run(w)
    said = {}
    for r in got(w.store.conn, "imap_plans"):
        for c in got(w.store.conn, "imap_cells", "plan_id = ? AND clinician = 'physician'", r["plan_id"]):
            said[r["name"]] = c["price_from"], c["price_cents"], c["price_lines"]
    assert {name: next((v for k, v in said.items() if name in k), None) for name in KNOWN} == {name: want for name, (_paid, want) in KNOWN.items()}


def test_a_physicians_price_said_alone_stands_on_those_patients_alone(w):
    """The 25 visits that say it are one person's: the 40 people of the visits that name nobody are not behind it, on the plan or on its list."""
    staff(w)
    w.remit(often(100, 25) + [nobody(200 + k, "61.20") for k in range(40)] + [on_patient(300 + k) for k in range(12)]
            + [on_patient(320 + k, cls="MAPLE PPO") for k in range(12)], PAID, *ANTHEM)
    run(w)
    for name, source in (("Anthem commercial PPO", "plan"), ("Anthem commercial PPO (MAPLE PPO)", "list")):
        r = cell(w, name, clinician="physician")
        assert (r["price_from"], r["price_cents"], r["price_lines"], r["few_patients"]) == (source, 7200, 25, 1), name


def test_a_clinician_not_named_is_measured_by_the_price_of_their_own_year(w):
    """Two visits of 2025 that name nobody: one paid 2025's price joins the physicians' row, one paid 2026's does not."""
    staff(w)
    w.remit(many(100, 24, "99213", "160.00", "68.00", dos="20251001") + [nobody(200, "68.00", dos="20251001"), nobody(201, "72.00", dos="20251001")],
            "20251015", *ANTHEM)
    w.remit(many(130, 24, *FULL), PAID, *ANTHEM)
    run(w)
    assert {r["clinician"]: r["year_lines"] for r in cells(w, "Anthem commercial PPO")} == {"physician": 49, "unnamed": 1}
    alone = cell(w, "Anthem commercial PPO", clinician="unnamed")["cell_id"]
    assert [(r["year"], r["per_cents"]) for r in got(w.store.conn, "imap_lines", "cell_id = ?", alone)] == [("2025", 7200)]


# Visits that name nobody (allowed, how many), and an NP's -> the rows they are in, on a plan with no price list
NAMELESS = {
    "ELDER PPO": ([("72.00", 15)], 0, {"physician": 15}),                       # they tell one price between them
    "MAPLE PPO": ([("72.00", 6), ("65.00", 4)], 0, {"physician": 6, "unnamed": 4}),     # just enough agree (60 percent)
    "OAK PPO": ([("72.00", 5), ("65.00", 4)], 0, {"unnamed": 9}),                       # they do not
    "ROWAN PPO": ([("72.00", 4)], 0, {"unnamed": 4}),                           # too few to say anything
    "CEDAR PPO": ([("61.20", 3)], 8, {"pa_np": 11}),                            # an NP's few say theirs
}


def test_fifteen_visits_that_name_nobody_have_a_percent_and_a_gain(w):
    """5 to 19 payments of which 60 percent agree tell a price the page compares: visits that name nobody tell it as any others do."""
    staff(w)
    w.remit([nobody(100 + k, "72.00") for k in range(15)], PAID, *ANTHEM)
    run(w)
    [row] = read.plan_answer(w.store.conn, plan(w, "Anthem commercial PPO")["plan_id"])["rows"]
    assert (row["clinician"], row["price_from"], row["price_cents"], row["price_lines"], row["pct"], row["gain_cents"]) == \
        ("physician", "few", 7200, 15, 0.8043, 15 * (8952 - 7200))


def test_a_clinician_not_named_joins_a_price_that_few_payments_tell(w):
    """...and a visit that names nobody joins such a price as it joins one that many payments back."""
    staff(w)
    for n, (name, (paid, by_np, _rows)) in enumerate(NAMELESS.items()):
        at = 1000 * (n + 1)
        texts = many(at, 11, "17110", "180.00", "100.00", cls=name) + many(at + 50, by_np, "99213", "160.00", "61.20", cls=name, npi=NP, prov=NR)
        for allowed, k in paid:
            texts += [nobody(at + 100 + int(float(allowed)) + i, allowed, cls=name) for i in range(k)]
        w.remit(texts, PAID, "PAYER " + name.split()[0], "PAYR" + str(n))
    run(w)
    said = {name: next(p for p in got(w.store.conn, "imap_plans") if name in p["name"]) for name in NAMELESS}
    assert {name: {r["clinician"]: r["year_lines"] for r in cells(w, p["name"], code="99213")} for name, p in said.items()} == \
        {name: rows for name, (_paid, _np, rows) in NAMELESS.items()}


def test_a_list_read_on_pas_alone_is_no_physicians_price(w):
    """Every full payment for a destruction is a PA's: a physician's one, cut as the second of the day, has no list to go by."""
    staff(w)
    cut = sv("17000", "60.00", "30.00", "30.00", "1", "CAS*CO*45*10.00~CAS*CO*59*20.00~")
    w.remit(many(100, 24, "17000", "60.00", "50.00", npi=NP, prov=NR) + [claim(200, cut, "60.00", "30.00")], PAID, *ANTHEM)
    run(w)
    rows = {r["clinician"]: (r["price_from"], r["price_cents"], r["list_cents"]) for r in cells(w, "Anthem commercial PPO")}
    assert rows["physician"] == ("none", None, None) and rows["pa_np"][:2] == ("plan", 5000)


def sent(w: World, i: int, npi: str | None, line_npi: str | None = None, freq: str = "1", made: str = "20260302") -> None:
    """The 837 of visit `i` as the practice sent it: the clinician it names, and the one its line names."""
    x12_837.ensure_schema(w.store.conn)
    key = f"s{i}-{freq}-{made}"
    w.store.conn.execute("INSERT INTO claims_837 (claim_837_key, patient_control_number, frequency_code, bht_created, rendering_npi) VALUES (?, ?, ?, ?, ?)",
                         (key, pcn(i), freq, made, npi))
    w.store.conn.execute("INSERT INTO lines_837 (line_837_key, claim_837_key, procedure_code, service_date, rendering_npi) VALUES (?, ?, '99213', '2026-04-01', ?)",
                         (key + "-1", key, line_npi))


@pytest.mark.parametrize("prov, npi", [("", ""), ("2*TEST DERMATOLOGY*", "1777777772"), (None, "1777777772")],
                         ids=["nobody", "the group", "the group's number beside each one's name"])
def test_a_clinician_only_the_837_names(w, prov, npi):
    """48 visits whose remittance names nobody, or gives the practice's own number for the clinician: the claims as sent name a
    physician and an NP. Each has the price, the row and the name on the lines of the clinician the claim names, though one was paid
    a price no other line shows."""
    staff(w)
    paid = [(200 + k, "72.00", DOC) for k in range(24)] + [(230 + k, "61.20", NP) for k in range(24)] + [(260, "50.00", DOC)]
    w.remit([visit(i, "99213", "160.00", per, npi=npi, prov={DOC: DR, NP: NR}[who] if prov is None else prov) if npi else nobody(i, per)
             for i, per, who in paid], PAID, *ANTHEM)
    for i, _per, who in paid:
        sent(w, i, who)
    det = run(w)
    rows = {r["clinician"]: r for r in cells(w, "Anthem commercial PPO")}
    assert {k: (r["year_lines"], r["price_cents"], r["price_from"], r["price_lines"]) for k, r in rows.items()} == \
        {"physician": (25, 7200, "plan", 25), "pa_np": (24, 6120, "plan", 24)}
    assert {k: Counter(x["npi"] for x in got(w.store.conn, "imap_lines", "cell_id = ?", r["cell_id"])) for k, r in rows.items()} == \
        {"physician": {DOC: 25}, "pa_np": {NP: 24}}
    # what detection reads of the 837s is as before: the PAs' and NPs' lines, and only where the remittance names nobody
    assert set(det._np_by_837.values()) <= {"nonphysician"} and len(det._np_by_837) == (0 if npi else 24)


def test_a_price_list_knows_the_clinicians_the_837s_name(w):
    """An insurer that never names the clinician, with four plans on one price list: 12 visits of each at the physicians' $72.00 and 12
    at the NPs' $61.20. By the remittances alone the list's price has half the payments; by the claims as sent it has all of them, and
    every plan has both prices. A year the archive took bills of keeps detection's record."""
    staff(w)
    names = ("ASPEN PPO", "BIRCH PPO", "MAPLE PPO", "OLIVE PPO")
    for at, name in enumerate(names):
        for k in range(24):
            w.remit([nobody(100 + 30 * at + k, "72.00" if k % 2 else "61.20", cls=name)], PAID, *ANTHEM)
            sent(w, 100 + 30 * at + k, DOC if k % 2 else NP)
    close(w)
    det = w.run(today=TODAY)
    build(det)
    record = det.yard["Anthem / BCBS", "2026", "99213", "office", ""]
    assert (record["mode"], record["n"], record["share"]) == (7200, 96, 0.5)
    said = got(w.store.conn, "imap_list_prices", "code = '99213' AND price_cents = 7200")
    assert [(r["lines"], r["share"], r["lines_all"], r["pa_np_cents"]) for r in said] == [(48, 1, 96, 6120)]
    for name in names:
        assert {r["clinician"]: (r["year_lines"], r["price_cents"], r["price_from"], r["list_cents"]) for r in cells(w, f"Anthem commercial PPO ({name})")} == \
            {"physician": (12, 7200, "list", 7200), "pa_np": (12, 6120, "list", 6120)}
    w.store.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (archive.META_LOCKED, json.dumps(["2026"])))
    build(det)
    said = got(w.store.conn, "imap_list_prices", "code = '99213' AND price_cents = 7200")
    assert [(r["lines"], r["share"], r["lines_all"], r["pa_np_cents"]) for r in said] == [(96, 0.5, 96, det._np_rate(record, "Anthem / BCBS", "2026", "commercial", "99213")[0])]


def test_whom_the_837s_name_for_a_line(w):
    """The claim's latest 837 (a replacement before a later original, never a void), its line's own clinician first. A clinician of no
    known type says nothing, and a person the remittance names is never another's."""
    staff(w)
    other = "1999999999"
    w.remit(many(100, 24, *FULL) + [nobody(200 + k, "50.00") for k in range(5)]
            + [visit(205, "99213", "160.00", "50.00", npi=other, prov="1*UNTYPED*PAT")], PAID, *ANTHEM)
    sent(w, 200, DOC), sent(w, 200, NP, freq="7", made="20260303"), sent(w, 200, DOC, made="20260304")
    sent(w, 201, NP), sent(w, 201, DOC, freq="8", made="20260309")
    sent(w, 202, DOC, line_npi=NP)
    sent(w, 203, other)
    sent(w, 205, NP)
    run(w)
    ids = {r["cell_id"]: r["clinician"] for r in cells(w, "Anthem commercial PPO")}
    keys = dict(w.store.conn.execute("SELECT line_key, patient_control_number FROM lines"))
    at = {keys[x["line_key"]]: (ids[x["cell_id"]], x["npi"]) for x in got(w.store.conn, "imap_lines") if x["cell_id"] in ids}
    assert [at[pcn(i)] for i in range(200, 206)] == [("pa_np", NP), ("pa_np", NP), ("pa_np", NP), ("unnamed", None), ("unnamed", None), ("unnamed", other)]


def test_a_claim_that_names_the_practice_names_no_clinician(w):
    """Claims sent under the practice's own number: whoever saw those patients is not known, though detection has a type for the number
    (it takes it for a clinician, by what Medicare pays under it)."""
    own = "1777777772"
    staff(w)
    types(w, (own, "127.80", "2*TEST DERMATOLOGY*", 400))
    w.remit([nobody(600 + k, "72.00") for k in range(24)], PAID, *ANTHEM)
    for k in range(24):
        sent(w, 600 + k, DOC if k < 12 else own)
    det = run(w)
    assert det.provider_tier[own] == "physician"
    row = cell(w, "Anthem commercial PPO")
    assert (row["clinician"], row["price_cents"], row["price_lines"]) == ("physician", 7200, 24)
    assert Counter(x["npi"] for x in got(w.store.conn, "imap_lines", "cell_id = ?", row["cell_id"])) == {DOC: 12, None: 12}


def test_the_number_of_a_group_is_no_clinicians(w):
    """The lines name the clinician where the remittance gives a person; the practice's own number (NM1*82*2) is nobody's."""
    staff(w)
    w.remit(many(100, 12, *FULL) + many(120, 12, *FULL, npi="1777777772", prov="2*TEST DERMATOLOGY*"), PAID, *ANTHEM)
    run(w)
    ids = tuple(r["cell_id"] for r in cells(w, "Anthem commercial PPO"))
    assert Counter(r["npi"] for r in got(w.store.conn, "imap_lines") if r["cell_id"] in ids) == {DOC: 12, None: 12}
    assert w.store.conn.execute("SELECT COUNT(*) FROM lines WHERE rendering_provider_npi = '1777777772'").fetchone()[0] == 12


def test_the_reading_and_the_technical_part_are_rows_of_their_own(w):
    """88305 whole, read only (26) and prepared only (TC). Medicare publishes no fee of a part here: what it paid the practice
    for the reading stands in, and for the technical part there is nothing to compare with."""
    parts = {"": "66.00", "26": "36.00", "TC": "30.00"}
    for at, (mods, allowed) in enumerate(parts.items()):
        w.remit(many(100 + 30 * at, 24, "88305", "110.00", allowed, mods=mods), PAID, *ANTHEM)
    w.remit(many(300, 24, "88305", "110.00", "34.10", mods="26", cfi="MB"), PAID, "KY MEDICARE", "15102")
    run(w)
    rows = {r["part"]: r for r in cells(w, "Anthem commercial PPO", code="88305")}
    assert {part: (r["clinician"], r["price_cents"], r["year_lines"]) for part, r in rows.items()} == \
        {"": ("any", 6600, 24), "26": ("any", 3600, 24), "TC": ("any", 3000, 24)}
    assert (rows["26"]["medicare_cents"], rows["26"]["medicare_from"], rows["26"]["medicare_next_cents"]) == (3410, "paid", None)
    assert (rows["TC"]["medicare_cents"], rows["TC"]["medicare_from"]) == (None, None)
    assert rows[""]["medicare_from"] == "published"


def center(text: str) -> str:
    """A claim as the surgery center bills it: its own claim id."""
    return text.replace("CLP*CB", "CLP*FCB")


def test_the_surgery_centers_own_fee_is_a_row_of_its_own_and_in_no_price_list(w):
    """24 repairs by clinicians at the facility at $600.00 and 30 of the center's own claims at $900.00: the center's row is
    never compared, and neither the plan's price nor its list's is read on the center's lines."""
    staff(w)
    w.remit(many(100, 24, "17311", "1500.00", "600.00", pos="24")
            + [center(t) for t in many(200, 30, "17311", "2500.00", "900.00", pos="24")], PAID, *ANTHEM)
    det = run(w)
    rows = {r["place"]: r for r in cells(w, "Anthem commercial PPO")}
    assert (rows["facility"]["price_cents"], rows["facility"]["price_lines"], rows["facility"]["list_cents"]) == (60000, 24, 60000)
    assert (rows["center"]["price_cents"], rows["center"]["clinician"], rows["center"]["year_lines"]) == (90000, "any", 30)
    assert [rows["center"][k] for k in ("list_cents", "last_cents", "medicare_cents", "medicare_from")] == [None] * 4
    listed = got(w.store.conn, "imap_list_prices", "code = '17311'")
    assert [(r["price_cents"], r["lines"], r["place"]) for r in listed] == [(60000, 24, "facility")]
    # detection's own record is left as it is: it reads all 54. So is a list's of a year the archive took bills of, since the
    # lines here are then not all it was read on
    whole = det.yard["Anthem / BCBS", "2026", "17311", "facility", ""]
    assert whole["n_all"] == 54 and rows["facility"]["medicare_cents"] == medicare_amount("2026", "KY", "17311", facility=True)
    archive.ensure_schema(w.store.conn)
    archive._meta_put(w.store.conn, archive.META_LOCKED, ["2026"])
    build(det)
    assert [(r["price_cents"], r["lines_all"]) for r in got(w.store.conn, "imap_list_prices", "code = '17311'")] == [(whole["mode"], 54)]


def test_units_of_a_dose_a_visit_and_a_misread_count(w):
    """A drug of 4 doses and a skin substitute of 16 count as many units and have no price for one, and so does a drug of 40 whose insurer
    sends the modifier in the code's own field; a drug of one dose is a price like any other; 999 units of a visit are a misread count, and
    count once, as two and a half biopsies do."""
    lines = [("J3301", "40.00", "8.00", "4"), ("Q4186", "3000.00", "1600.00", "16"), ("J3301", "10.00", "2.00", "1"), ("99213", "160.00", "72.00", "999"),
             ("17003", "60.00", "21.00", "3"), ("11102", "150.00", "90.00", "2.5"), ("J3301 JZ", "400.00", "80.00", "40")]
    w.remit([claim(100 + k, "".join(sv(code, charge, allowed, allowed, units, f"CAS*CO*45*{float(charge) - float(allowed):.2f}~")
                                    for code, charge, allowed, units in lines), "3820.00", "1873.00") for k in range(12)], PAID, *ANTHEM)
    run(w)
    row = plan(w, "Anthem commercial PPO")
    assert uses(w, row["plan_id"]) == {"special": 60, "full": 24}
    assert {r["code"]: (r["year_units"], r["group_name"], r["clinician"]) for r in cells(w, "Anthem commercial PPO")} == {
        "J3301": (12 * 5, "drugs", "any"), "J3301 JZ": (12 * 40, "drugs", "any"), "Q4186": (12 * 16, "skin", "any"), "99213": (12, "services", "unnamed"),
        "17003": (36, "services", "physician"), "11102": (12, "services", "unnamed")}
    amounts = {(code, per, priced) for code, per, priced in w.store.conn.execute(
        "SELECT c.code, l.per_cents, l.priced FROM imap_lines l JOIN imap_cells c ON c.cell_id = l.cell_id WHERE c.plan_id = ?", (row["plan_id"],))}
    assert amounts == {("J3301", 200, 0), ("J3301", 200, 1), ("J3301 JZ", 200, 0), ("Q4186", 10000, 0), ("99213", 7200, 0), ("17003", 700, 1), ("11102", 9000, 0)}


# ============================================================================================ money answered more than once
def at_claim(text: str, paid: str, *adjustments: str) -> str:
    """A claim that takes money off beside its lines, at the claim itself (a CAS of its own), and pays `paid`."""
    head, _, rest = text.partition("~")
    said = head.split("*")
    said[4] = paid
    return "~".join(["*".join(said), *(f"CAS*{a}" for a in adjustments), rest])


def again(i: int, dos: str = "20260301", paid: str = "0.00", taken: str = "CO*B13*72.00", **kw) -> str:
    """The insurer answers the visit once more: its $72.00 on the line as before, and what it paid by then taken off at the claim."""
    return at_claim(visit(i, *FULL, dos=dos, **kw), paid, taken)


def two_specimens(i: int, dos: str) -> str:
    return claim(i, sv("88305", "110.00", "66.00", "66.00", "1", "CAS*CO*45*44.00~", dos) * 2, "220.00", "132.00", dos=dos)


def after_another(i: int, dos: str = "20260301", at: str = "OA*23", **kw) -> str:
    """A second insurer's $17.90 beside what the first one paid, sent as a first insurer's payment (claim status 1): only the reason
    on the line tells the two apart."""
    return claim(i, sv("99213", "160.00", "17.90", "17.90", "1", f"CAS*{at}*142.10~", dos), "160.00", "17.90", dos=dos, **kw)


# What came of one visit, a remittance at a time (its payment day, what it says) -> the uses of those lines
MARCH, APRIL, LATE = "20260310", "20260402", "20260420"
ANSWERS = {
    "paid, taken back, paid again": ([(MARCH, visit), (APRIL, "back"), (LATE, visit)], {"replaced": 1, "reversal": 1, "full": 1}),
    "paid and taken back": ([(MARCH, visit), (APRIL, "back")], {"replaced": 1, "reversal": 1}),
    "taken back in part": ([(MARCH, visit), (APRIL, "part")], {"full": 1, "reversal": 1}),
    "on the patient, then paid": ([(MARCH, on_patient), (APRIL, visit)], {"replaced": 1, "full": 1}),
    "on the patient twice": ([(MARCH, on_patient), (APRIL, on_patient)], {"replaced": 1, "patient": 1}),
    "on the patient, taken back": ([(MARCH, on_patient), (APRIL, taken_off_patient)], {"replaced": 1, "reversal": 1}),
    "on the patient, taken back, on the patient again": ([(MARCH, on_patient), (APRIL, taken_off_patient), (APRIL, on_patient)],
                                                         {"replaced": 1, "reversal": 1, "patient": 1}),
    "on the patient, then denied": ([(MARCH, on_patient), (APRIL, denied)], {"patient": 1, "nothing": 1}),
    "on the patient, then a second insurer": ([(MARCH, on_patient), (APRIL, "second")], {"patient": 1, "second": 1}),
    "on the patient, then a second insurer with a first one's claim status": ([(MARCH, on_patient), (APRIL, after_another)], {"patient": 1, "second": 1}),
    "paid, corrected to the patient's, and the payment taken back later": (
        [("20260305", lambda i, dos: visit(i, "99213", "160.00", "57.60", dos=dos)), (MARCH, on_patient),
         (APRIL, lambda i, dos: reversal(i, "99213", "160.00", "57.60", dos=dos))], {"replaced": 1, "reversal": 1, "patient": 1}),
    "on the patient, and twice on one day": ([(MARCH, on_patient), (MARCH, on_patient)], {"patient": 2}),
    "the reading on the patient, the technical part paid later": (
        [(MARCH, lambda i, dos: on_patient(i, "36.00", code="88305", charge="110.00", mods="26", dos=dos)),
         (APRIL, lambda i, dos: visit(i, "88305", "110.00", "30.00", mods="TC", dos=dos))], {"patient": 1, "full": 1}),
    "on the patient, then paid by another insurer": ([(MARCH, on_patient), (APRIL, visit, UNITED)], {"patient": 1}),
    # the insurer lists on the line what it paid before and takes it off at the claim: the newest answer counts, once
    "listed again, and nothing more paid": ([(MARCH, visit), (APRIL, again)], {"replaced": 1, "full": 1}),
    "listed again twice": ([(MARCH, visit), (APRIL, again), (LATE, again)], {"replaced": 2, "full": 1}),
    "listed again on the day it was paid": ([(APRIL, again), (APRIL, visit)], {"replaced": 1, "full": 1}),
    "listed again with interest": ([(MARCH, visit), (APRIL, lambda i, dos: again(i, dos, "0.35"))], {"replaced": 1, "full": 1}),
    "paid $64.80, topped up by $7.20": ([(MARCH, lambda i, dos: visit(i, "99213", "160.00", "64.80", dos=dos)),
                                         (APRIL, lambda i, dos: again(i, dos, "7.20", "OA*23*64.80"))], {"replaced": 1, "full": 1}),
    "two lines of a code and a day, listed again": (
        [(MARCH, two_specimens), (APRIL, lambda i, dos: at_claim(two_specimens(i, dos), "0.00", "CO*B13*132.00"))], {"replaced": 2, "full": 2}),
    "two lines of a code and a day, one of them paid before": (
        [(MARCH, lambda i, dos: visit(i, "88305", "110.00", "66.00", dos=dos)),
         (APRIL, lambda i, dos: at_claim(two_specimens(i, dos), "66.00", "CO*B13*66.00"))], {"replaced": 1, "full": 2}),
    "taken off at the claim, and denied": ([(MARCH, visit), (APRIL, lambda i, dos: at_claim(denied(i, dos), "-72.00", "CO*B13*72.00"))],
                                           {"replaced": 1, "nothing": 1}),
    "listed again, and that taken back": ([(MARCH, visit), (APRIL, again), (LATE, "back")], {"full": 1, "replaced": 1, "reversal": 1}),
    # and what is no repeat: nothing paid before, another insurer's payment, a cut of the whole claim, a second insurer's answer
    "less than its lines, and nothing before it": ([(APRIL, again)], {"full": 1}),
    "less than its lines, after another insurer's payment": ([(MARCH, visit, UNITED), (APRIL, again)], {"full": 1}),
    "two visits of a day, the later one's claim cut by 2 percent": (
        [(MARCH, visit), (APRIL, lambda i, dos: again(i, dos, "70.56", "CO*253*1.44"))], {"full": 2}),
    "listed again by a second insurer's answer": ([(MARCH, visit), (APRIL, lambda i, dos: again(i, dos, status="2"))], {"full": 1, "second": 1}),
    # a second insurer's answer with a first one's claim status: the reason says it, at the claim too, unless it is the insurer's own payment
    "another insurer's payment taken off at the claim": ([(MARCH, visit, UNITED), (APRIL, lambda i, dos: again(i, dos, "14.40", "OA*23*57.60"))],
                                                         {"second": 1}),
    "that answer listed again": ([(MARCH, lambda i, dos: again(i, dos, "14.40", "OA*23*57.60")), (APRIL, lambda i, dos: again(i, dos, "0.00", "OA*23*72.00"))],
                                 {"second": 2}),
    "topped up twice, by OA-23": ([(MARCH, visit), (APRIL, lambda i, dos: again(i, dos, taken="OA*23*72.00")),
                                   (LATE, lambda i, dos: again(i, dos, taken="OA*23*72.00"))], {"replaced": 2, "full": 1}),
    "after another insurer, and taken back": ([(MARCH, after_another), (APRIL, lambda i, dos: reversal(i, "99213", "160.00", "17.90", dos=dos))],
                                              {"second": 1, "reversal": 1}),
}


def test_money_answered_twice_is_counted_once(w):
    staff(w)
    trees = [f"TREE{chr(65 + n // 26)}{chr(65 + n % 26)} PPO" for n in range(len(ANSWERS))]
    for n, (cls, (answers, _want)) in enumerate(zip(trees, ANSWERS.values())):
        i = 1000 + 100 * n
        w.remit([visit(i + k, *FULL, cls=cls) for k in range(20, 32)], PAID, *ANTHEM)
        for day, said, *payer in answers:
            if said == "back":
                text = reversal(i, *FULL, dos="20260301")
            elif said == "part":
                text = reversal(i, "99213", "160.00", "20.00", dos="20260301")
            elif said == "second":
                text = visit(i, "99213", "160.00", "20.00", dos="20260301", status="2")
            else:
                text = said(i, *(FULL if said is visit else ()), **({} if said is taken_off_patient else {"dos": "20260301"}))
            w.remit([text.replace("NM1*82*", f"REF*CE*{cls}~NM1*82*", 1)], day, *(payer[0] if payer else ANTHEM))
    w.store.mark_superseded()
    run(w)
    for cls, (name, (_answers, want)) in zip(trees, ANSWERS.items()):
        row = plan(w, f"Anthem commercial PPO ({cls})")
        assert Counter(uses(w, row["plan_id"])) == Counter(want) + Counter(full=12), name
        # the visit itself once, for what the newest answer allowed
        assert sum(r["year_lines"] for r in cells(w, row["name"])) == 12 + sum(k for use, k in want.items() if use in im.YEAR_USES), name


def test_a_second_insurers_payments_are_no_price_whatever_their_status(w):
    """40 payments of $17.90 beside another insurer's, sent as a first insurer's: by reason 23 or 22 on the line, or 23 at the claim. They
    make no row, no price of the plan's and none of its price list's, which detection reads on all 64. (The patient's own reason 23 says
    nothing of another insurer: those five are payments like any other.)"""
    staff(w)
    maple = {"cls": "MAPLE PPO"}
    w.remit(many(100, 24, *FULL) + many(150, 12, "17110", "180.00", "100.00", **maple) + [after_another(200 + k, **maple) for k in range(20)]
            + [after_another(220 + k, at="CO*22", **maple) for k in range(10)]
            + [at_claim(visit(230 + k, "99213", "160.00", "17.90", dos="20260301", **maple), "17.90", "OA*23*0.01") for k in range(10)]
            + [after_another(240 + k, at="PR*23", cls="OAK PPO") for k in range(5)] + many(250, 11, "17110", "180.00", "100.00", cls="OAK PPO"),
            PAID, *ANTHEM)
    close(w)
    det = w.run(today=TODAY)
    det.rate_lines = det._rate_lines()          # (as the run keeps them for the step)
    before = det.rate_lines[0][:]
    build(det)
    assert uses(w, plan(w, "Anthem commercial PPO (MAPLE PPO)")["plan_id"]) == {"second": 40, "full": 12}
    assert [r["code"] for r in cells(w, "Anthem commercial PPO (MAPLE PPO)")] == ["17110"]
    assert uses(w, plan(w, "Anthem commercial PPO (OAK PPO)")["plan_id"]) == {"full": 16}
    assert det.yard["Anthem / BCBS", "2026", "99213", "office", ""]["mode"] == 1790
    r = cell(w, "Anthem commercial PPO")
    assert (r["price_from"], r["price_cents"], r["price_lines"], r["list_cents"]) == ("plan", 7200, 24, 7200)
    assert [(r["price_cents"], r["lines"], r["lines_all"]) for r in got(w.store.conn, "imap_list_prices", "code = '99213' AND year = '2026'")] == [(7200, 29, 29)]
    assert det.rate_lines[0] == before, "the step changes nothing of the run it reads"


def test_a_payment_taken_back_is_no_price(w):
    """60 visits paid $64.80, all of it taken back, and 30 of them paid again at $72.00 so far: the price is $72.00, on those 30, for the
    plan and for its price list. A plan whose payments were all taken back has no price, and none of its patients stands behind one."""
    staff(w)
    low = ("99213", "160.00", "64.80")
    w.remit(many(100, 60, *low, dos="20260301") + many(200, 25, *low, cls="OAK PPO", dos="20260301") + many(300, 12, "17110", "180.00", "100.00", cls="OAK PPO")
            + [on_patient(320 + k, cls="MAPLE PPO") for k in range(12)], MARCH, *ANTHEM)
    w.remit([reversal(100 + k, *low, dos="20260301") for k in range(60)] + [reversal(200 + k, *low, cls="OAK PPO", dos="20260301") for k in range(25)],
            APRIL, *ANTHEM)
    w.remit(many(100, 30, *FULL, dos="20260301"), PAID, *ANTHEM)
    run(w)
    assert uses(w, plan(w, "Anthem commercial PPO")["plan_id"]) == {"replaced": 60, "reversal": 60, "full": 30}
    r, on_list = cell(w, "Anthem commercial PPO"), cell(w, "Anthem commercial PPO (MAPLE PPO)")
    assert (r["price_from"], r["price_cents"], r["price_lines"], r["price_share"], r["few_patients"]) == ("plan", 7200, 30, 1.0, 0)
    assert (on_list["price_from"], on_list["price_cents"], on_list["price_lines"], on_list["few_patients"]) == ("list", 7200, 30, 0)
    assert [r["code"] for r in cells(w, "Anthem commercial PPO (OAK PPO)")] == ["17110"]
    assert [(r["price_cents"], r["lines"], r["lines_all"]) for r in got(w.store.conn, "imap_list_prices", "code = '99213' AND year = '2026'")] == [(7200, 30, 30)]
    behind = got(w.store.conn, "imap_lines", "cell_id = ?", r["cell_id"])
    assert [(x["per_cents"], x["priced"]) for x in behind] == [(7200, 1)] * 30


def test_a_year_of_visits_listed_again_is_that_many_visits(w):
    """30 visits paid $72.00 and each answered once more, the $72.00 on its line again and taken off at the claim: 30 visits of $2,160.00,
    and what Medicare's $89.52 would add is $525.60, not twice that. 24 more were paid $64.80 and topped up to $72.00."""
    staff(w)
    w.remit(many(100, 30, *FULL, dos="20260301") + many(200, 24, "99213", "160.00", "64.80", cls="MAPLE PPO", dos="20260301"), MARCH, *ANTHEM)
    w.remit([again(100 + k) for k in range(30)] + [again(200 + k, paid="7.20", taken="OA*23*64.80", cls="MAPLE PPO") for k in range(24)], APRIL, *ANTHEM)
    run(w)
    for name, n in (("Anthem commercial PPO", 30), ("Anthem commercial PPO (MAPLE PPO)", 24)):
        row, r = plan(w, name), cell(w, name)
        assert uses(w, row["plan_id"]) == {"replaced": n, "full": n}
        assert (r["clinician"], r["year_units"], r["year_allowed_cents"], r["year_paid_cents"]) == ("physician", n, n * 7200, n * 7200)
        assert (r["price_cents"], r["price_lines"], r["price_share"]) == (7200, n, 1.0)
        assert read.plan_answer(w.store.conn, row["plan_id"])["rows"][0]["gain_cents"] == n * (8952 - 7200)


def test_each_short_payment_is_on_one_plan_and_each_question_on_its_price_list(w):
    """A review of several claims goes with most of its lines. An item none of whose lines is on file is counted while it asks
    for work; a question about a payer that no price list here is named for, in the run's log."""
    w.remit([visit(100 + k, *FULL, cls="MAPLE PPO") for k in range(12)] + [visit(200 + k, *FULL, cls="OAK PPO") for k in range(12)], PAID, *ANTHEM)
    w.remit(many(300, 2, *FULL), PAID, *UNITED)
    close(w)
    det = w.run(today=TODAY)
    key = {l.patient_control_number: l.line_key for l in det.lines}
    review = lambda maple, oak: json.dumps({"line_keys": [key[pcn(100 + k)] for k in range(maple)] + [key[pcn(200 + k)] for k in range(oak)] + ["gone"]})      # noqa: E731
    w.store.conn.executemany("""INSERT INTO findings (finding_id, signal, payer_group, procedure_code, line_key, evidence, work_state, stale)
                                VALUES (?,?,?,?,?,?,?,?)""", [
        ("a-line", "UNDERPAID_VS_OWN_RATE", "Anthem / BCBS", "99213", key[pcn(100)], None, "work_now", 0),
        ("b-review", "SECOND_RATE", "Anthem / BCBS", "99213", None, review(5, 7), "waiting", 0),
        ("b-review the other way", "SECOND_RATE", "Anthem / BCBS", "99213", None, review(7, 5), "waiting", 0),
        ("b-review of as many", "SECOND_RATE", "Anthem / BCBS", "99213", None, review(6, 6), "waiting", 0),
        ("c-small", "UNDERPAID_VS_OWN_RATE", "UnitedHealthcare", "99213", key[pcn(300)], None, "work_now", 0),
        ("d-gone", "UNDERPAID_VS_OWN_RATE", "Anthem / BCBS", "99213", "gone", None, "work_now", 0),
        ("e-gone and done", "SECOND_RATE", "Anthem / BCBS", "99213", None, "{}", "done", 0),
        ("f-stale", "UNDERPAID_VS_OWN_RATE", "Anthem / BCBS", "99213", key[pcn(100)], None, "work_now", 1),
        ("g-question", "CONTRACT_RATE_GAP", "Anthem / BCBS", "99213", None, None, "work_now", 0),
        ("h-question", "MA_BELOW_MEDICARE", "UnitedHealthcare", "99213", None, None, "work_now", 0),
        ("i-denial", "LINE_DENIED", "Anthem / BCBS", "99213", key[pcn(100)], None, "work_now", 0)])
    w.store.conn.commit()
    made = im._Build(det)
    counts = made.run()
    maple, oak = plan(w, "Anthem commercial PPO (MAPLE PPO)"), plan(w, "Anthem commercial PPO (OAK PPO)")
    assert {r["finding_id"]: (r["plan_id"], r["list_id"], r["signal"]) for r in got(w.store.conn, "imap_items")} == {
        "a-line": (maple["plan_id"], maple["list_id"], "UNDERPAID_VS_OWN_RATE"), "b-review": (oak["plan_id"], oak["list_id"], "SECOND_RATE"),
        "b-review the other way": (maple["plan_id"], oak["list_id"], "SECOND_RATE"),
        "b-review of as many": (min(maple["plan_id"], oak["plan_id"]), oak["list_id"], "SECOND_RATE"),
        "c-small": (im.NO_PLAN, None, "UNDERPAID_VS_OWN_RATE"), "g-question": (None, maple["list_id"], "CONTRACT_RATE_GAP")}
    assert (counts["missed_items_on_a_plan"], counts["questions_without_a_list"]) == (1, 1)


# ============================================================================================================ Medicare's fee
def by_state(w: World) -> None:
    """DOC sees Medicare's patients in Kentucky on April 1, DOC2 in Indiana: their other visits of that day were there too. Who
    saw anyone on April 7, and where, nobody can tell."""
    w.remit(many(1, 24, "99214", "230.00", "127.80", cfi="MB"), "20260410", "KY MEDICARE", "15102")
    w.remit(many(40, 24, "99214", "230.00", "125.10", cfi="MB", npi=DOC2, prov="1*DOCTOR*TWO"), "20260410", "IN MEDICARE", "08102")


def test_medicares_fee_is_each_states_own_by_where_the_visits_were(w, monkeypatch):
    by_state(w)
    ky, ind = (medicare_amount("2026", st, "99213") for st in ("KY", "IN"))
    two = {"npi": DOC2, "prov": "1*DOCTOR*TWO"}
    for n, (cls, there) in enumerate({"KENTUCKY PPO": [({}, 22)], "INDIANA PPO": [(two, 22)], "BOTH PPO": [({}, 15), (two, 7)],
                                      "NOWHERE PPO": [({"dos": "20260407"}, 22)], "MOSTLY PPO": [({}, 11), ({"dos": "20260407"}, 11)]}.items()):
        k = 100 + 100 * n
        for kw, many_of in there:
            w.remit(many(k, many_of, *FULL, cls=cls, **kw), PAID, *ANTHEM)
            k += many_of
    w.remit(many(900, 12, "17000", "160.00", "72.00", cls="KENTUCKY PPO", dos="20260407"), PAID, *ANTHEM)
    det = run(w)
    fee = {cls: cell(w, f"Anthem commercial PPO ({cls})", code="99213")["medicare_cents"] for cls in ("KENTUCKY PPO", "INDIANA PPO", "BOTH PPO", "NOWHERE PPO", "MOSTLY PPO")}
    assert ky != ind
    # a plan nobody can place takes the practice's own mix: the lines seen in each state, Medicare's 24 each among them
    here, there = 22 + 15 + 11 + 24, 22 + 7 + 24
    assert fee == {"KENTUCKY PPO": ky, "INDIANA PPO": ind, "BOTH PPO": round((15 * ky + 7 * ind) / 22), "MOSTLY PPO": ky,
                   "NOWHERE PPO": round((here * ky + there * ind) / (here + there))}
    # (a code nobody can place at a plan whose other visits were all in Kentucky)
    assert cell(w, "Anthem commercial PPO (KENTUCKY PPO)", code="17000")["medicare_cents"] == medicare_amount("2026", "KY", "17000")
    # a fee only one of the two states publishes is no fee for a plan seen in both
    real = im.mpfs.medicare_amount
    monkeypatch.setattr(im.mpfs, "medicare_amount", lambda y, st, code, facility=False: real(y, st, code, facility=facility) if st == "KY" else None)
    build(det)
    assert [cell(w, f"Anthem commercial PPO ({cls})", code="99213")["medicare_cents"] for cls in ("KENTUCKY PPO", "BOTH PPO")] == [ky, None]


def test_medicares_fee_by_place_year_and_clinician(w):
    """The facility's fee at a facility, last year's and next year's beside this year's, 85 percent rounded to the cent for a
    PA, and Medicare's own rows at 100 percent of it. A price five times the fee is kept beside it as it is: that it is another
    thing and not compared (MEDICARE_BAND) is for the pages to say."""
    fees = {y: medicare_amount(y, "KY", "17110") for y in ("2025", "2026", "2027")}
    at_facility = medicare_amount("2026", "KY", "17110", facility=True)
    staff(w)
    for start, cents, kw in ((100, fees["2026"], {}), (130, at_facility, {"pos": "24"})):
        w.remit(many(start, 24, "17110", "180.00", f"{cents / 100:.2f}", cfi="MB", **kw), PAID, "KY MEDICARE", "15102")
    w.remit(many(160, 24, "17110", "180.00", "100.00", npi=NP, prov=NR), PAID, *ANTHEM)
    fee = medicare_amount("2026", "KY", "17000")
    w.remit(many(190, 24, "17000", "900.00", f"{5 * fee / 100:.2f}"), PAID, *ANTHEM)
    run(w)
    own = {r["place"]: r for r in cells(w, "Medicare KY (CGS J15) Part B", code="17110")}
    assert at_facility != fees["2026"] and {place: r["medicare_cents"] for place, r in own.items()} == {"office": fees["2026"], "facility": at_facility}
    assert all(r["price_cents"] == r["medicare_cents"] for r in own.values())
    pa = cell(w, "Anthem commercial PPO", code="17110")
    assert pa["clinician"] == "pa_np" and pa["medicare_from"] == "published"
    assert [pa[k] for k in ("medicare_last_cents", "medicare_cents", "medicare_next_cents")] == \
        [int(fees[y] * 0.85 + 0.5 + 1e-9) for y in ("2025", "2026", "2027")]
    far = cell(w, "Anthem commercial PPO", code="17000")
    assert (far["price_cents"], far["price_from"], far["medicare_cents"]) == (5 * fee, "plan", fee)


def test_a_year_or_a_code_without_a_published_fee_takes_what_medicare_paid(w):
    """2024 is before the table begins, and a drug is in no fee schedule: what Medicare paid the practice stands in, where it
    paid for the code often enough."""
    for payer, cfi, visits, drug in ((("KY MEDICARE", "15102"), "MB", "88.50", "1.90"), (ANTHEM, "12", "72.00", "2.00")):
        start = 100 if cfi == "12" else 200
        w.remit(many(start, 24, "99213", "160.00", visits, cfi=cfi, dos="20241001") + many(start + 30, 24, "J3301", "10.00", drug, cfi=cfi, dos="20241001")
                + many(start + 60, 24, "J1100", "10.00", drug, cfi="12", dos="20241001")[:24 if cfi == "12" else 0], "20241015", *payer)
    w.remit([visit(900, *FULL, dos="20241102", cfi="CH")], "20241105", "TRICARE", "TRICR")
    build(w.run(today="2024-11-20"))
    rows = {r["code"]: (r["price_year"], r["price_cents"], r["medicare_cents"], r["medicare_last_cents"], r["medicare_next_cents"], r["medicare_from"])
            for r in cells(w, "Anthem commercial PPO")}
    assert rows == {"99213": ("2024", 7200, 8850, None, None, "paid"), "J3301": ("2024", 200, 190, None, None, "paid"),
                    "J1100": ("2024", 200, None, None, None, None)}


# ================================================================================================================ odd dates
@pytest.mark.parametrize("visits,today,months,year", [
    # (dates of service and of payment)
    pytest.param([("20260110", "20260120"), ("20261220", "20270104")], "2027-01-05", ("2026-01", "2026-12", 12), "2026", id="the first week of January"),
    pytest.param([("20251001", "20251020"), ("20251220", "20260110"), ("20260105", "20260203")], "2026-02-10", ("2025-10", "2026-01", 4), "2026",
                 id="fewer than 12 months"),
    pytest.param([("20250601", "20250610"), ("20260701", "20260720")], "2026-12-12", ("2025-07", "2026-06", 12), "2026", id="a feed that stopped in summer"),
    pytest.param([("20260301", "20260310"), ("20990101", "20260410"), ("20260401", "20990401")], "2026-05-12", ("2026-03", "2026-04", 2), "2026",
                 id="dated 2099"),
    pytest.param([("20240229", "20240310"), ("20230301", "20240410")], "2024-05-12", ("2024-03", "2024-03", 1), "2024", id="a February 29"),
    pytest.param([("20260301", "20261310"), ("20260301", "20260310"), ("20260301", "20260410")], "2026-05-12", ("2026-03", "2026-03", 1), "2026",
                 id="a month no calendar has"),
    pytest.param([("20260401", "20260410")], "2026-04-20", None, "2026", id="no full month yet"),
])
def test_the_year_and_the_price_year_of_odd_dates(w, visits, today, months, year):
    for n, (dos, paid_on) in enumerate(visits):
        w.remit(many(100 + 20 * n, 12, *FULL, dos=dos), paid_on, *ANTHEM)
    build(w.run(today=today))
    info = im.info(w.store.conn)
    assert info["months"] == (dict(zip(("from", "to", "n"), months)) if months else None)
    assert info["price_year"] == year
    row = plan(w, "Anthem commercial PPO")
    real = sorted(f"{d[:4]}-{d[4:6]}" for _dos, d in visits if d[:6] <= today.replace("-", "")[:6] and d[4:6] <= "12")
    assert (row["first_month"], row["last_month"], row["patients"] >= 11) == (real[0], real[-1], True)
    inside = sum(12 for _dos, d in visits if months and months[0] <= f"{d[:4]}-{d[4:6]}" <= months[1])
    assert sum(r["year_lines"] for r in cells(w, "Anthem commercial PPO")) == inside


@pytest.mark.parametrize("day,year", [("2027-02-29", "2026"), ("2028-02-29", "2026"), ("2026-99-99", "2026"), ("0000-00-00", "2026"), ("", "2026"), (None, "2026")])
def test_a_day_of_service_no_calendar_has_is_no_years_price(w, day, year):
    """A February 29 of 2027 paid in March, or one after today: the newest year of service stays the one a real visit was in,
    and the lines are counted all the same. (The dates are put on the run's own lines.)"""
    w.remit(many(100, 24, *FULL), PAID, *ANTHEM)
    close(w)
    det = w.run(today="2027-05-12")
    for l in det.lines[:4]:
        l.service_date, l.year, l.payment_date, l.month = day, (day or l.payment_date)[:4], "2027-03-10", "2027-03"
    im.refresh(det)
    assert im.last_error(w.store.conn) == {} and im.info(w.store.conn)["price_year"] == year
    assert uses(w, plan(w, "Anthem commercial PPO")["plan_id"]) == {"full": 24}


def test_a_december_visit_paid_in_january_counts_in_the_year_it_was_paid_at_the_price_of_the_year_it_was_done(w):
    staff(w)
    w.remit(many(100, 24, "99213", "160.00", "70.00", dos="20251220"), "20260110", *ANTHEM)
    w.remit(many(130, 24, *FULL, dos="20260310"), PAID, *ANTHEM)
    run(w)
    r = cell(w, "Anthem commercial PPO")
    assert (r["year_lines"], r["price_year"], r["price_cents"], r["price_lines"], r["last_cents"]) == (48, "2026", 7200, 24, 7000)
    assert {(y, per) for y, per in w.store.conn.execute("SELECT DISTINCT year, per_cents FROM imap_lines WHERE cell_id = ?", (r["cell_id"],))} == \
        {("2025", 7000), ("2026", 7200)}


def test_the_lines_kept_are_those_of_the_two_years_and_the_last_24_months(w):
    """A line paid in the 24 months that end with the year is listed whatever its date of service, and so is one of last year;
    a line paid the month before those is counted and not listed."""
    for n, (dos, paid_on) in enumerate([("20230301", "20240430"), ("20230301", "20240501"), ("20250110", "20250120"), ("20260301", "20260401")]):
        w.remit(many(100 + 20 * n, 12, *FULL, dos=dos), paid_on, *ANTHEM)
    det = run(w)
    assert uses(w, plan(w, "Anthem commercial PPO")["plan_id"]) == {"full": 48}
    assert Counter(r["year"] for r in got(w.store.conn, "imap_lines")) == {"2023": 12, "2025": 12, "2026": 12}
    # a price of this year is read on a line without a payment date too: it is in no year's money, and behind the price
    for l in det.lines:
        if l.year == "2026" or l.payment_date == "2024-05-01":
            l.payment_date, l.txn_payment_date, l.month = None, None, ""
    build(det)
    assert Counter(r["year"] for r in got(w.store.conn, "imap_lines")) == {"2025": 12, "2026": 12}


# ================================================================================================================== privacy
def test_a_plan_under_11_patients_is_folded_step_by_step(w):
    """Ten patients have no row of their own, eleven have. The small ones are put together on their price list, then across
    the lists of a line of business, then across an insurer, then with the other small insurers, until they are 11."""
    n = 1000
    for payer, cfi, cls, patients in (
            (ANTHEM, "12", "OAK PPO", 11), (ANTHEM, "12", "ASH PPO", 10), (ANTHEM, "12", "FIR PPO", 1),              # one list
            (UNITED, "12", None, 6), (UMR, "12", None, 6),                                                      # one line of business
            (("HUMANA", "HUMAN"), "12", None, 6), (("HUMANA", "HUMAN"), "16", None, 7),                              # one insurer
            (("WELLCARE", "WELLC"), "MC", None, 5), (("AETNA", "AETNA"), "12", None, 5), (("TRICARE", "TRICR"), "CH", None, 3)):       # the rest
        w.remit(many(n, patients, "99213", "160.00", "90.00" if payer[0] == "WELLCARE" else "72.00", cfi=cfi, cls=cls), PAID, *payer)
        n += patients
    det = run(w)
    rows = {r["name"]: r for r in got(w.store.conn, "imap_plans")}
    assert {name: (r["insurer"], r["lob"], r["fold"], r["folded"], r["patients"]) for name, r in rows.items()} == {
        "Anthem commercial PPO (OAK PPO)": ("Anthem", "commercial", "", 0, 11),
        "Small plans of Anthem, commercial": ("Anthem", "commercial", "list", 2, 11),
        "Small plans of UnitedHealth, commercial": ("UnitedHealth", "commercial", "lob", 2, 12),
        "Small plans of Humana": ("Humana", None, "insurer", 2, 13),
        "Small insurers": ("Small insurers", None, "all", 3, 13)}
    # only the fold on a list that a named plan uses shows prices, and a payer's name is on no fold
    assert {name for name, r in rows.items() if r["list_id"]} == {"Anthem commercial PPO (OAK PPO)", "Small plans of Anthem, commercial"}
    assert all(r["payer_names"] == "[]" for r in rows.values() if r["fold"])
    assert {r["price_from"] for name in ("Small plans of Humana", "Small insurers") for r in cells(w, name)} == {"none"}
    # (Aetna's 5 visits at $72.00 can be negotiated, Tricare's 3 cannot, Medicaid's 5 at $90.00 rarely: most of its money decides)
    assert rows["Small insurers"]["insurer_id"] is None and rows["Small insurers"]["negotiable"] == "rarely"
    # an insurer's total is the sum of its rows: nothing is left out between them
    by_insurer: Counter = Counter()
    for l in det.lines:
        by_insurer[det.products[l.iprod].family] += l.paid_cents
    for insurer in ("Anthem", "UnitedHealth", "Humana"):
        ids = [r["plan_id"] for r in rows.values() if r["insurer"] == insurer]
        assert sum(r["paid_cents"] for r in got(w.store.conn, "imap_uses") if r["plan_id"] in ids) == by_insurer[insurer]


RUNS = ("20251112", "20251210", "20260114", "20260211", "20260311", "20260415")        # six days a payer paid on
NUMBER = "7" * 8                                                                       # what a payer's own number looks like


def test_the_number_of_a_payment_run_is_no_plan(w):
    """Where most payers name the plan (REF*CE), some put the number of the payment run. Each run was a plan of its own on the page, with one
    month of payments, and a new plan every few weeks. They are one plan: the prices, the money and the patients are together."""
    staff(w)
    for k, day in enumerate(RUNS):
        w.remit(many(1000 + 20 * k, 12, *FULL, dos="20251105", cfi="15", cls=f"{40 + k}{NUMBER}-2026"), day, "OAK MINERS FUND", "OAKMF")
        w.remit(many(2000 + 20 * k, 12, *FULL, dos="20251105", cfi="15", cls=f"{40 + k % 2}{NUMBER}-2026"), day, "ASH FUND", "ASHFD")
    det = run(w)
    rows = [r for r in got(w.store.conn, "imap_plans") if r["insurer"] == "Oak Miners Fund"]
    assert [(r["name"], r["patients"], r["fold"], r["first_month"], r["last_month"]) for r in rows] == \
        [("Oak Miners Fund indemnity", 72, "", "2025-11", "2026-04")]
    assert {(r["price_cents"], r["price_lines"], r["few_patients"]) for r in cells(w, rows[0]["name"], code="99213")} == {(7200, 72, 0)}
    assert got(w.store.conn, "imap_new_plans") == []
    # (another payer's numbers are its plans', and what detection reads a line by is left as it was)
    assert [r["patients"] for r in got(w.store.conn, "imap_plans") if r["insurer"] == "Ash Fund"] == [36, 36]
    assert len({p.cc_label for p in det.products if p.family == "Oak Miners Fund"}) == 6
    assert NUMBER not in json.dumps(tables(w.store.conn, mine=True))


def test_a_plans_own_number_stays_a_plan(w):
    """A plan can be named by a number too. The same number comes on one payment after another, so each stays a plan of its own; so does the
    first payment of a plan that is new, and a class in words beside such numbers."""
    staff(w)
    n = 1000
    for k in range(6):
        for day in RUNS[k // 2:]:
            w.remit(many(n, 12, *FULL, dos="20251105", cfi="15", cls=f"{40 + k}{NUMBER}"), day, "OAK MINERS FUND", "OAKMF")
            n += 20
    w.remit(many(n, 12, *FULL, cfi="15", cls=f"99{NUMBER}"), PAID, "OAK MINERS FUND", "OAKMF")
    run(w)
    assert len([r for r in got(w.store.conn, "imap_plans") if r["insurer"] == "Oak Miners Fund" and not r["fold"]]) == 7


def test_a_class_in_words_stays_beside_the_numbers_of_payments(w):
    staff(w)
    for k, day in enumerate(RUNS):
        w.remit(many(1000 + 20 * k, 12, *FULL, dos="20251105", cfi="15", cls=f"{40 + k}{NUMBER}"), day, "OAK MINERS FUND", "OAKMF")
    w.remit(many(2000, 12, *FULL, cfi="15", cls="RETIREE PLAN"), PAID, "OAK MINERS FUND", "OAKMF")
    run(w)
    assert {(r["name"], r["patients"]) for r in got(w.store.conn, "imap_plans") if r["insurer"] == "Oak Miners Fund"} == {
        ("Oak Miners Fund indemnity", 72), ("Oak Miners Fund indemnity (RETIREE PLAN)", 12)}


def test_an_insurers_small_plans_of_one_kind_are_of_that_kind(w):
    """BlueCard and the Federal Employee Program are lines of business of their own, and both are commercial plans. "Raise the rates"
    adds up an insurer's commercial plans, so it leaves out no money that the Insurers page counts. Of two kinds, a fold is of none."""
    staff(w)
    for at, patients, cls in ((100, 30, "OAK PPO"), (200, 7, "ITS HOST ASH PPO"), (300, 7, "FEDERAL EMPLOYEE PROGRAM")):
        w.remit(many(at, patients, *FULL, cls=cls), PAID, *ANTHEM)
    for at, cfi in ((400, "12"), (500, "16")):
        w.remit(many(at, 7, *FULL, cfi=cfi), PAID, "HUMANA", "HUMAN")
    run(w)
    small, mixed = plan(w, "Small plans of Anthem"), plan(w, "Small plans of Humana")
    assert (small["fold"], small["folded"], small["lob"], small["kind"]) == ("insurer", 2, None, "commercial")
    assert (mixed["fold"], mixed["folded"], mixed["lob"], mixed["kind"]) == ("insurer", 2, None, None)
    page = next(i for i in read.list_answer(w.store.conn)["insurers"] if i["name"] == "Anthem")
    [rates] = [p for p in read.levers(w.store.conn)["payers"] if p["payer_group"] == "Anthem"]
    assert len(page["plans"]) == 2 and all(p["gain_cents"] > 0 for p in page["plans"])
    assert rates["gap_cents"] == page["gain_cents"] == sum(p["gain_cents"] for p in page["plans"])


def test_a_fold_shows_the_prices_of_one_list_that_a_named_plan_uses(w):
    """Cigna's two small plans are paid by the list its PPO uses, so their fold may show it. Humana's two are the only ones on
    theirs: its prices would be a few people's own."""
    for payer, plans in ((("CIGNA", "CIGNA"), (("12", 30), ("HM", 8), ("14", 8))), (("HUMANA", "HUMAN"), (("12", 10), ("HM", 10)))):
        for n, (cfi, patients) in enumerate(plans):
            w.remit(many(100 + 50 * n + (500 if payer[0] == "HUMANA" else 0), patients, *FULL, cfi=cfi), PAID, *payer)
    run(w)
    cigna, humana = plan(w, "Small plans of Cigna, commercial"), plan(w, "Small plans of Humana, commercial")
    assert cigna["list_id"] == plan(w, "Cigna commercial PPO")["list_id"] and humana["list_id"] is None
    assert [(r["price_from"], r["price_cents"]) for name in (cigna["name"], humana["name"]) for r in cells(w, name)] == [("list", 7200), ("none", None)]
    assert {r["name"] for r in got(w.store.conn, "imap_lists")} == {"Cigna"}
    priced = Counter((r["plan_id"], l["priced"]) for r in got(w.store.conn, "imap_cells") for l in got(w.store.conn, "imap_lines", "cell_id = ?", r["cell_id"]))
    assert (priced[cigna["plan_id"], 1], priced[humana["plan_id"], 0], priced[humana["plan_id"], 1]) == (16, 20, 0)


def test_companies_of_one_payer_group_have_no_price_list_together(w):
    """Detection reads the self-funded plans' administrators as one payer group, so it has one price for all of them. On the map each
    is an insurer of its own. One whose patients owed all of its visits has no price, not the one another company pays, and so has a
    plan they file as Medicare Advantage; small ones put together show no price either, and a question about the whole group's contract
    is no single company's."""
    staff(w)
    oakfield, birchwood = ("OAKFIELD BENEFIT ADMINISTRATORS", "OAKFI"), ("BIRCHWOOD BENEFIT PLANS", "BIRCH")
    for at, (cfi, pays, allows) in enumerate((("12", "81.00", "75.00"), ("16", "90.00", "70.00"))):
        w.remit(many(100 + 300 * at, 25, "99213", "160.00", pays, cfi=cfi), PAID, *oakfield)
        w.remit([on_patient(200 + 300 * at + k, allows, cfi=cfi) for k in range(12)], PAID, *birchwood)
    for at, name in enumerate(("CEDARWOOD BENEFIT TRUST", "ELMWOOD BENEFIT FUND")):
        w.remit(many(800 + 20 * at, 6, "99213", "160.00", "81.00"), PAID, name, name[:5])
    w.remit(many(900, 25, *FULL), PAID, *ANTHEM)
    close(w)
    det = w.run(today=TODAY)
    conn, group = w.store.conn, "Self-funded plan TPAs"
    assert {det._rate_group(l) for l in det.lines if "BENEFIT" in l.payer_name} == {group, f"{group} Medicare Advantage"}
    conn.execute("""INSERT INTO findings (finding_id, signal, payer_group, procedure_code, work_state, stale)
                    VALUES ('a-question', 'CONTRACT_RATE_GAP', ?, '99213', 'work_now', 0)""", (group,))
    conn.commit()
    asked = conn.execute("SELECT COUNT(*) FROM findings WHERE payer_group = ? AND signal IN (?, ?)", (group, *im.CONTRACT_SIGNALS)).fetchone()[0]
    counts = im._Build(det).run()
    assert [c for c in im.info(conn)["checks"] if c["missed"]] == []
    oak, birch = (f"{name.title()} " for name, _id in (oakfield, birchwood))
    names = {of + kind for of in (oak, birch) for kind in ("commercial PPO", "Medicare Advantage")} | {"Small insurers"}
    rows = {r["name"]: r for r in got(conn, "imap_plans") if r["insurer"] not in ("Anthem", "Medicare")}
    assert set(rows) == names and {r["list_id"] for r in rows.values()} == {None}
    assert {name: [(r["price_from"], r["price_cents"], r["list_cents"], r["price_lines"]) for r in cells(w, name)] for name in names} == {
        oak + "commercial PPO": [("plan", 8100, None, 25)], oak + "Medicare Advantage": [("plan", 9000, None, 25)],
        birch + "commercial PPO": [("none", None, None, 0)], birch + "Medicare Advantage": [("none", None, None, 0)],
        "Small insurers": [("none", None, None, 0)]}
    assert {r["name"] for r in got(conn, "imap_lists")} == {"Anthem / BCBS", "Medicare KY (CGS J15)"}
    assert {r["list_id"] for r in got(conn, "imap_list_prices")} == {r["list_id"] for r in got(conn, "imap_lists")}
    assert got(conn, "imap_items", "signal IN (?, ?)", *im.CONTRACT_SIGNALS) == [] and counts["questions_without_a_list"] == asked >= 1
    # and what the page, the sheet and Ask read of it: a row for each company, no plan beside it, no price on the other's sheet
    said = {r["name"]: r for r in read.code_answer(conn, "99213")["rows"]}
    assert {name: [p["name"] for p in r["plans"]] for name, r in said.items()} == {
        "Anthem / BCBS": ["Anthem commercial PPO"], **{name: [name] for name in names}}
    for name in names:
        whole = read.plan_answer(conn, rows[name]["plan_id"])
        assert (whole["shares_with"], whole["questions"], whole["cut"]) == ([], [], None)
        assert len(read.sheet_answer(conn, plan=rows[name]["plan_id"])["parts"]) == (name.startswith(oak))


def test_an_employers_plan_with_such_a_company_keeps_its_name(w):
    """An employer that pays an administrator's plan prices of its own is a plan of its own, and is told from the company's other one
    by its number's label, though neither is on a price list."""
    ema_reports.key_salt(w.store.conn)
    codes_paid = (("99213", "160.00", "81.00", "95.00"), ("11102", "150.00", "90.00", "120.00"), ("17110", "180.00", "100.00", "140.00"))
    for at, (code, charge, usual, own) in enumerate(codes_paid):
        w.remit(many(100 + 100 * at, 40, code, charge, usual) + many(150 + 100 * at, 30, code, charge, own, group="GRP8888802"),
                PAID, "OAKFIELD BENEFIT ADMINISTRATORS", "OAKFI")
    det = run(w)
    assert det.splits, "the employer's plan has a price list of its own"
    rows = {r["name"].partition("#")[0]: r for r in got(w.store.conn, "imap_plans")}
    usual = "Oakfield Benefit Administrators commercial PPO"
    assert set(rows) == {usual, f"{usual}, group "} and {r["list_id"] for r in rows.values()} == {None}
    assert {name: [r["price_cents"] for r in cells(w, rows[name]["name"], code="99213")] for name in rows} == {usual: [8100], f"{usual}, group ": [9500]}


def test_patients_are_counted_in_the_year(w):
    """Twelve patients on file and five of them in the year: folded. With none in the year, those on file count."""
    w.remit(many(100, 7, *FULL, dos="20240301") + many(200, 12, "99213", "160.00", "72.00", dos="20240301", cls="QUIET PPO"), "20240401", *ANTHEM)
    w.remit(many(107, 5, *FULL), PAID, *ANTHEM)
    run(w)
    assert [(r["name"], r["patients"], r["last_month"]) for r in got(w.store.conn, "imap_plans")] == [("Anthem commercial PPO (QUIET PPO)", 12, "2024-04")]


def test_the_patients_of_a_code_are_those_of_the_year(w):
    """Three people had 99214 in the year and twenty had it the spring before: its price is still those twenty's, and its row says how few
    the money beside it is of."""
    staff(w)
    w.remit(many(100, 20, "99214", "220.00", "110.00", dos="20250301"), "20250401", *ANTHEM)
    w.remit(many(100, 3, "99214", "220.00", "110.00") + many(200, 20, *FULL), PAID, *ANTHEM)
    run(w)
    rows = {r["code"]: (r["year_lines"], r["price_year"], r["price_lines"], r["few_patients"]) for r in cells(w, "Anthem commercial PPO")}
    assert rows == {"99213": (20, "2026", 20, 0), "99214": (3, "2025", 20, 1)}
    # with nothing paid in the year, those of all the lines on file count
    w.remit(many(300, 20, "11102", "200.00", "95.00", dos="20250301"), "20250401", *ANTHEM)
    run(w)
    assert (cell(w, "Anthem commercial PPO", code="11102")["year_lines"], cell(w, "Anthem commercial PPO", code="11102")["few_patients"]) == (0, 0)


def test_what_cannot_be_folded_is_counted_and_never_named(w):
    """Ten patients of one small insurer, one of them a patient of the other as well: ten people in all, so no row is left."""
    w.remit(many(100, 12, *FULL), PAID, *ANTHEM)
    w.remit(many(200, 10, *FULL, cfi="16"), PAID, "HUMANA", "HUMAN")
    w.remit([visit(300, *FULL, cfi="CH", pat=200)], PAID, "TRICARE", "TRICR")
    run(w)
    assert [r["name"] for r in got(w.store.conn, "imap_plans")] == ["Anthem commercial PPO"]
    assert uses(w, im.NO_PLAN) == {"full": 11}
    said = json.dumps(tables(w.store.conn, mine=True)).upper()
    assert "HUMANA" not in said and "TRICARE" not in said


def named(i: int, last: str, first: str, member: str = "") -> str:
    """Visit `i` of the patient the remittance names so, with the member number it gives, if any."""
    said = "*".join((last, first, "", "", "", "MI", member)) if member else f"{last}*{first}"
    return visit(i, *FULL).replace(f"PATIENT*P{i:05d}****MI*M{i:08d}~", f"{said}~")


def test_one_person_is_one_patient_however_the_remittance_names_them(w):
    """Ten people. The first is on a claim without a member number too, on one with a middle initial, on one with a new number and on one
    with that number under a new last name; and one more claim names nobody: still ten, so the plan has no name."""
    w.remit(many(100, 10, *FULL), PAID, *ANTHEM)
    w.remit([named(110, "PATIENT", "P00100"), named(111, "PATIENT", "P00100 M", "M00000100"), named(112, "PATIENT", "P00100", "M00000777"),
             named(113, "NEWNAME", "P00100", "M00000777"), visit(114, *FULL).replace("NM1*QC*1*PATIENT*P00114****MI*M00000114~", "")], PAID, *ANTHEM)
    w.remit(many(200, 12, *FULL), PAID, *UNITED)
    run(w)
    assert [r["name"] for r in got(w.store.conn, "imap_plans")] == ["UnitedHealth commercial PPO"]


ONE, TWO = "M00000801", "M00000802"         # member numbers
PEOPLE = {      # what claims say of whom they are: (last name, first name, member number) -> how many people that is
    "a middle initial": ([("SAMPLE", "ANNA", ONE), ("SAMPLE", "ANNA M", ONE)], 1),
    "a middle name and a new number": ([("SAMPLE", "ANNA", ONE), ("SAMPLE", "ANNA ZED", TWO)], 1),
    "a new last name": ([("SAMPLE", "ANNA", ONE), ("EXAMPLE", "ANNA", ONE)], 1),
    "a short first name": ([("SAMPLE", "ANNA", ONE), ("SAMPLE", "ANN", ONE)], 1),
    "the payer's prefix": ([("SAMPLE", "ANNA", ONE), ("EXAMPLE", "ANNA", "XQZ" + ONE)], 1),
    "a claim that ties two others": ([("SAMPLE", "ANNA", ONE), ("EXAMPLE", "ANNA", TWO), ("SAMPLE", "ANNA", TWO)], 1),
    "a chain of three": ([("SAMPLE", "ANNA", ""), ("TESTER", "ANNA", TWO), ("SAMPLE", "ANNA", ONE), ("EXAMPLE", "ANNA", ONE), ("EXAMPLE", "ANNA", TWO)], 1),
    "a family on one number": ([("SAMPLE", name, ONE) for name in ("ANNA", "BRAM", "CLEM", "DORA")], 4),
    "a family with new numbers": ([("SAMPLE", name, number) for number in (ONE, TWO) for name in ("ANNA", "BRAM", "CLEM", "DORA")], 4),
    "no number, other first names": ([("SAMPLE", "ANNA", ""), ("SAMPLE", "ALMA", "")], 2),
    "no number, other last names": ([("SAMPLE", "ANNA", ""), ("EXAMPLE", "ANNA", "")], 2),
    "a number and no name": ([("", "", ONE), ("SAMPLE", "ANNA", ONE)], 1),
}


@pytest.mark.parametrize("said, people", PEOPLE.values(), ids=PEOPLE)
def test_how_many_people_the_claims_are_of(w, said, people):
    """Two claims are one person's when they have the member number and the first letter of the first name in common, or the last name
    and the first word of the first name: beside eleven others, whatever the order the claims came in."""
    for of, start in ((said, 200), (said[::-1], 300)):
        w.remit(many(start - 100, 11, *FULL) + [named(start + k, *who) for k, who in enumerate(of)], PAID, *(ANTHEM if of is said else UNITED))
    run(w)
    assert {r["name"]: r["patients"] for r in got(w.store.conn, "imap_plans")} == {
        "Anthem commercial PPO": 11 + people, "UnitedHealth commercial PPO": 11 + people}


DAYS = [f"2026{month}{day:02d}" for month in ("02", "03") for day in range(1, 29)]


def often(start: int, n: int, people: int = 1, allowed: str = "72.00", **kw) -> list[str]:
    """`n` visits on as many days, of so many people in turn: those of the claims `start` and after."""
    return [visit(start + k, "99213", "160.00", allowed, pat=start + k % people, dos=DAYS[k], **kw) for k in range(n)]


def of_nobody(i: int, **kw) -> str:
    """A visit paid in full whose remittance does not say whose it was."""
    return visit(i, *FULL, **kw).replace(f"NM1*QC*1*PATIENT*P{i:05d}****MI*M{i:08d}~", "")


def test_a_price_read_on_few_peoples_payments_stays_on_the_screen(w):
    """One person came 25 times at the full price, and eleven others once each, all of it on their deductible: twelve people are behind the
    row, but its price is what one person's payments say. Ten people behind the 25 payments are too few as well; eleven are not. A payment
    that does not say whose it was is nobody's."""
    staff(w)
    for at, (payer, people) in enumerate(((ANTHEM, 1), (UNITED, 10), (("CIGNA", "CIGNA"), 11))):
        w.remit(often(100 + 100 * at, 25, people) + [of_nobody(150 + 100 * at)] + [on_patient(160 + 100 * at + k) for k in range(11)], PAID, *payer)
    run(w)
    rows = {name: cell(w, f"{name} commercial PPO") for name in ("Anthem", "UnitedHealth", "Cigna")}
    assert {(r["price_from"], r["price_cents"], r["price_lines"]) for r in rows.values()} == {("plan", 7200, 26)}
    assert {name: r["few_patients"] for name, r in rows.items()} == {"Anthem": 1, "UnitedHealth": 1, "Cigna": 0}


@pytest.mark.parametrize("more, few", [(0, 1), (9, 1), (10, 0)])
def test_a_price_lists_price_read_on_few_peoples_payments_stays_on_the_screen(w, more, few):
    """Two plans on one price list. On the first are 25 payments of one person; on the second twelve people, all on their deductible, so its
    price is the list's: what that one person's payments say. It may leave the screen once eleven people are behind the list, though the
    other ten are on a plan too small to name."""
    staff(w)
    w.remit(often(100, 25, cls="ELDER PPO") + many(200, 11, "17110", "180.00", "100.00", cls="ELDER PPO")
            + [on_patient(300 + k, cls="MAPLE PPO") for k in range(12)] + many(400, more, *FULL, cls="OAK PPO")
            + [of_nobody(450, cls="OAK PPO")], PAID, *ANTHEM)
    run(w)
    elder, maple = (cell(w, f"Anthem commercial PPO ({name} PPO)", code="99213") for name in ("ELDER", "MAPLE"))
    assert (elder["price_from"], elder["price_cents"], elder["few_patients"]) == ("plan", 7200, 1)
    assert (maple["price_from"], maple["price_cents"], maple["price_lines"], maple["few_patients"]) == ("list", 7200, 26 + more, few)


def test_a_price_known_physicians_say_alone_rests_on_their_patients_alone(w):
    """20 payments of one person's visits to a known physician at $72.00, and 20 of as many others that name nobody, each at another amount:
    together they agree on no price, so it is read on the physician's 20 alone. The plan's row has twelve people, but one person's payments
    say its price; so they do on the other plan of that list, whose twelve owed all of their visits."""
    staff(w)
    w.remit(often(100, 20) + [nobody(200 + k, f"{40 + k}.00") for k in range(20)] + [on_patient(230 + k) for k in range(11)]
            + [on_patient(300 + k, cls="MAPLE PPO") for k in range(12)], PAID, *ANTHEM)
    run(w)
    rows = {name: cell(w, name, clinician="physician") for name in ("Anthem commercial PPO", "Anthem commercial PPO (MAPLE PPO)")}
    assert [(r["price_from"], r["price_cents"], r["price_lines"], r["year_lines"], r["few_patients"]) for r in rows.values()] == \
        [("plan", 7200, 20, 31, 1), ("list", 7200, 20, 12, 1)]


def test_a_price_all_the_payments_say_rests_on_everybodys(w):
    """Anthem's 20 payments of one person's visits to a known physician at $72.00, and twelve others' that name nobody at the same: 13 people
    say it, however many an NP was paid 85 percent for; so they do for the plan of that list whose twelve owed all of their visits. United's 3
    payments to a known physician and 13 that name nobody, each at another amount: too few of the physician's to be read alone."""
    staff(w)
    w.remit(often(100, 20) + [nobody(200 + k, "72.00") for k in range(12)] + many(240, 30, "99213", "160.00", "61.20", npi=NP, prov=NR)
            + [on_patient(300 + k, cls="MAPLE PPO") for k in range(12)], PAID, *ANTHEM)
    w.remit(many(400, 3, *FULL) + [nobody(410 + k, f"{40 + k}.00") for k in range(13)] + [on_patient(430 + k) for k in range(11)], PAID, *UNITED)
    run(w)
    rows = [cell(w, name, clinician="physician") for name in ("Anthem commercial PPO", "Anthem commercial PPO (MAPLE PPO)", "UnitedHealth commercial PPO")]
    assert [(r["price_from"], r["price_cents"], r["price_lines"], r["year_lines"], r["few_patients"]) for r in rows] == \
        [("plan", 7200, 32, 32, 0), ("list", 7200, 32, 12, 0), ("few", 7200, 16, 14, 0)]


def test_the_people_behind_a_price_are_those_of_its_clinicians_and_its_year(w):
    """A physician's price and a PA's rest each on their own patients (a visit that names nobody is a physician's, as detection reads it),
    and this year's price on this year's. A code whose price is not the clinician's rests on everybody's."""
    staff(w)
    pa = {"npi": NP, "prov": NR}
    w.remit(often(100, 25, cls="ELDER PPO") + [nobody(130 + k, "72.00", cls="ELDER PPO") for k in range(10)]            # eleven people
            + often(200, 24, 10, "61.20", cls="ELDER PPO", **pa)                                                        # ten
            + [on_patient(300 + k, cls="MAPLE PPO", **(pa if k % 2 else {})) for k in range(24)], PAID, *ANTHEM)
    w.remit([visit(400 + k, "88305", "110.00", "66.00", pat=400 + k % 6, dos=DAYS[k], cls="ELDER PPO", **(pa if k % 6 > 4 else {})) for k in range(24)]
            + [visit(430 + k, "88305", "110.00", "66.00", cls="ELDER PPO", **pa) for k in range(5)], PAID, *ANTHEM)                 # 6 and 5
    w.remit(many(500, 24, *FULL, dos="20251001"), "20251015", *UNITED)
    w.remit(often(530, 25), PAID, *UNITED)
    w.remit(many(600, 24, *FULL, dos="20251001"), "20251015", "CIGNA", "CIGNA")
    w.remit(often(630, 6, allowed="75.00"), PAID, "CIGNA", "CIGNA")
    run(w)
    of = lambda name: {(r["code"], r["clinician"]): (r["price_from"], r["price_year"], r["few_patients"]) for r in cells(w, name)}      # noqa: E731
    assert of("Anthem commercial PPO (MAPLE PPO)") == {("99213", "physician"): ("list", "2026", 0), ("99213", "pa_np"): ("list", "2026", 1)}
    assert of("Anthem commercial PPO (ELDER PPO)")["88305", "any"] == ("plan", "2026", 0)
    assert of("UnitedHealth commercial PPO") == {("99213", "physician"): ("plan", "2026", 1)}
    assert of("Cigna commercial PPO") == {("99213", "physician"): ("plan", "2025", 0)}


def test_a_payers_name_only_a_few_patients_carry_is_not_stored(w, monkeypatch):
    w.remit(many(100, 40, *FULL), PAID, *ANTHEM)
    w.remit(many(200, 11, *FULL), PAID, "ANTHEM BLUE CROSS", "ANTHM")
    w.remit(many(300, 10, *FULL), PAID, "ANTHEM FOR THE SMITHVILLE MILL", "ANTHM")
    det = run(w)
    assert json.loads(plan(w, "Anthem commercial PPO")["payer_names"]) == ["ANTHEM", "ANTHEM BLUE CROSS"]
    monkeypatch.setattr(im, "PAYER_NAMES_MAX", 1)
    build(det)
    assert json.loads(plan(w, "Anthem commercial PPO")["payer_names"]) == ["ANTHEM"]


def test_no_number_code_or_name_from_a_claim_is_in_any_table(w):
    """Group numbers, coded contract classes, patients, claim ids, check numbers, and detection's own labels of the first two,
    which have no key and could be tested against a guess: none is in an imap_ table. With the store's salt the plan of a
    code is named by its keyed '#' label."""
    ema_reports.key_salt(w.store.conn)
    w.remit(many(100, 24, *FULL, cls="R0123456", group="GRP7777701") + many(130, 24, "11102", "150.00", "90.00", cls="R0123456", group="GRP7777701"), PAID, *ANTHEM)
    w.remit(many(200, 30, "99213", "160.00", "90.00", group="GRP8888802") + many(240, 30, "11102", "150.00", "120.00", group="GRP8888802")
            + many(280, 30, "17110", "180.00", "140.00", group="GRP8888802"), PAID, *ANTHEM)
    w.remit(many(400, 40, *FULL) + many(450, 40, "11102", "150.00", "90.00") + many(500, 40, "17110", "180.00", "100.00"), PAID, *ANTHEM)
    det = run(w)
    said = json.dumps(tables(w.store.conn, mine=True), ensure_ascii=False)
    labels = {x for l in det.lines for p in [det.products[l.iprod]] for x in (p.cc_label if p.named_kind == "coded" else None, p.employer_label) if x}
    assert len(labels) >= 3 and det.splits, "a coded class, two groups, and one group with a price list of its own"
    for planted in ("R0123456", "7777701", "8888802", "PATIENT", "P00100", "M00000", "CB0000", "TRACE", "PC0000", *labels):
        assert planted not in said, planted
    named = [r["name"] for r in got(w.store.conn, "imap_plans")]
    assert sum("(plan #" in name for name in named) == 1 and sum(", group #" in name for name in named) == 1, named
    # the group's own price list is named as its plan is, and the payer's by the payer
    lists = {r["name"].partition("#")[0]: (r["base"], r["apart"], r["plans"]) for r in got(w.store.conn, "imap_lists")}
    assert lists == {"Anthem / BCBS": ("Anthem / BCBS", 0, 2), "Anthem commercial, group ": ("Anthem / BCBS", 1, 1)}


def test_an_offices_state_is_never_the_one_an_837_names(w):
    """Office A is in Kentucky by the Medicare patients seen there. Nothing but the 837 says where Office B is: its state stays
    unknown, though the fee its visits are compared with is that state's."""
    staff(w)
    w.remit(many(100, 24, *FULL), PAID, *ANTHEM)
    w.remit(many(200, 24, *FULL, dos="20260407"), PAID, *UNITED)
    w.store.conn.executemany("INSERT INTO ema_rows (row_fingerprint, family, claim_id, location) VALUES (?, 'charge_lines', ?, ?)",
                             [(f"x{i}", pcn(i), "Office A" if i < 200 else "Office B") for i in (*range(1, 26), *range(100, 124), *range(200, 224))])
    w.store.conn.commit()
    close(w)
    det = w.run(today=TODAY)
    for l in det.lines:
        if l.service_date == "2026-04-07":
            l.office_837 = "IN"
    build(det)
    assert {r["name"]: r["state"] for r in got(w.store.conn, "imap_offices")} == {"Office A": "KY", "Office B": None}
    assert cell(w, "UnitedHealth commercial PPO")["medicare_cents"] == medicare_amount("2026", "IN", "99213")


def test_the_ids_stay_from_build_to_build_and_change_with_the_key(w):
    w.remit(many(100, 24, *FULL), PAID, *ANTHEM)
    det = run(w)
    ids = [{r[k] for r in got(w.store.conn, "imap_plans")} for k in ("plan_id", "insurer_id", "list_id")]
    build(det)
    assert [{r[k] for r in got(w.store.conn, "imap_plans")} for k in ("plan_id", "insurer_id", "list_id")] == ids
    w.store.conn.execute("DELETE FROM meta WHERE key = ?", (im.KEY_KEY,))
    build(det)
    assert all(not {r[k] for r in got(w.store.conn, "imap_plans")} & old for k, old in zip(("plan_id", "insurer_id", "list_id"), ids))


# ================================================================================================================ odd files
def test_an_empty_store_and_a_store_of_one_line(w):
    build(w.run(today=TODAY))
    info = im.info(w.store.conn)
    assert (info["lines"], info["paid_cents"], info["months"], info["price_year"], info["plans"], info["cells"]) == (0, 0, None, None, 0, 0)
    w.remit([visit(1, *FULL)], PAID, *ANTHEM)
    build(w.run(today=TODAY))
    info = im.info(w.store.conn)
    assert (info["lines"], info["plans"], info["price_year"]) == (1, 0, "2026")
    assert uses(w, im.NO_PLAN) == {"full": 1}


def test_odd_names_and_amounts_go_through(w):
    """A payer without a name, one in another alphabet, a line charged and paid nothing, one paid below zero under a first
    answer, and a line of no charge at all."""
    w.remit(many(100, 12, *FULL), PAID, "", "NONAME")
    w.remit(many(200, 12, *FULL), PAID, "ЗДОРОВЬЕ", "ZDOR")
    w.remit([claim(300 + k, sv("99213", charge, paid, allowed, "1", ""), charge, paid) for k, (charge, paid, allowed) in enumerate(
        [("0.00", "0.00", None), ("0.00", "0.00", "0.00"), ("160.00", "-5.00", "-5.00"), ("-160.00", "0.00", None)] * 3)], PAID, *ANTHEM)
    run(w)
    rows = {r["name"]: r for r in got(w.store.conn, "imap_plans")}
    assert set(rows) == {"Unknown PPO", "Здоровье PPO", "Anthem commercial PPO"}
    assert json.loads(rows["Unknown PPO"]["payer_names"]) == [] and json.loads(rows["Здоровье PPO"]["payer_names"]) == ["ЗДОРОВЬЕ"]
    assert uses(w, rows["Anthem commercial PPO"]["plan_id"]) == {"nothing": 9, "reversal": 3}
    assert cells(w, "Anthem commercial PPO") == []


# =============================================================================================== when the map asks to be made
def cycle(path: str, **kw) -> dict:
    return pipeline.run_cycle(path, sync=False, local=None, email=False, report=False, log=lambda *_a: None, **kw)


@pytest.fixture
def alone(on_server, monkeypatch, tmp_path) -> str:
    """The shared practice's store where a cycle reads nothing from outside."""
    for key in [k for k in os.environ if k.startswith(("DROPBOX_", "TRIZETTO_", "SMTP_", "SRFAX_", "MODMED_"))] + ["REMITWATCH_TRIGGER"]:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("REMITWATCH_DATA_DIR", str(tmp_path / "none"))
    return on_server


class Killed(BaseException):
    """The process ends here (no memory left, the container stopped): nothing after it runs."""


def _kill(monkeypatch, thing, name: str, first=lambda: None) -> None:
    def end(*_a, **_k):
        first()
        raise Killed
    monkeypatch.setattr(thing, name, end)


@pytest.mark.parametrize("at", ["__init__", "_price"])
def test_a_build_that_is_killed_has_left_its_note(alone, monkeypatch, at):
    """A killed process can write nothing any more. With no word of the try, every cycle would analyse everything again, and the
    page would say that the next analysis makes the map."""
    assert "detect" in cycle(alone)
    conn = sqlite3.connect(alone)
    monkeypatch.setattr(im, "VERSION", im.VERSION + "x")        # a release that changed the map: there is none of its own yet
    with monkeypatch.context() as m:
        left = []       # (what another reader of the store finds at that moment: all that a killed process leaves)
        _kill(m, im._Build, at, first=lambda: left.append(im.last_error(conn)))
        with pytest.raises(Killed):
            detect.run_detection(alone, "run-2")
    assert left == [im.last_error(conn)]
    assert conn.execute("SELECT run_id FROM detection_runs ORDER BY rowid DESC").fetchone()[0] == "run-2"       # (the analysis is saved)
    note = im.last_error(conn)
    assert (note["version"], note["type"], im.info(conn)) == (im.VERSION, im.CUT_OFF, {}) and note["at"]
    assert not im.stale(conn) and "detect" not in cycle(alone)
    # the page says to press Sync and analyse now: that press makes the map, whatever the last try came to
    assert im.stale(conn, pressed=True) and not im.stale(conn, skip=["activity"], pressed=True)
    monkeypatch.setenv("REMITWATCH_TRIGGER", "button")
    assert "detect" in cycle(alone)
    assert im.last_error(conn) == {} and im.info(conn)["run_id"] == conn.execute("SELECT run_id FROM detection_runs ORDER BY rowid DESC").fetchone()[0]
    assert "detect" not in cycle(alone)         # with a map there, a press with nothing new analyses nothing
    conn.close()


@pytest.mark.parametrize("thing, name", [(im._Build, "_price"), (activity, "refresh")], ids=["map", "provider tables"])
def test_a_cycle_killed_after_its_analysis_was_saved_owes_no_second_one(alone, monkeypatch, thing, name):
    """What the cycle read has been analysed by then. Did the store still say that an analysis is owed, the next cycle would do all of
    it again and be killed again, and so would every one after it: no mail, no backup and no fax would ever go out."""
    conn = sqlite3.connect(alone)
    owed = []           # (as another reader of the store finds it at that moment: a killed process can write nothing any more)
    with monkeypatch.context() as m:
        _kill(m, thing, name, first=lambda: owed.append(pipeline.analysis_owed(conn)))
        with pytest.raises(Killed):
            cycle(alone)
    assert owed == [False] and conn.execute("SELECT COUNT(*) FROM detection_runs").fetchone()[0] == 1
    out = cycle(alone)
    assert "detect" not in out and "activity" in out and not pipeline.analysis_owed(conn)       # (the provider tables are made up for)
    conn.close()


@pytest.mark.parametrize("name, step", [("map", "insurer_map"), ("provider tables", "activity")])
def test_a_run_that_is_killed_names_the_step_it_was_in(on_server, monkeypatch, name, step):
    """The provider tables come after the map, which is saved by then: a run killed there is not the map's to answer for."""
    st = Store(on_server)
    rl = runlog.start_run("cycle", trigger="manual", db_path=on_server, conn=st.conn, host="server")
    begun, at = [], []          # (the marker a killed run leaves names the step begun last)
    try:
        with monkeypatch.context() as m:
            m.setattr(type(rl), "checkpoint", lambda _self, step, **_kw: begun.append(step))
            _kill(m, *((im._Build, "_price") if name == "map" else (activity, "refresh")), first=lambda: at.append(begun[-1]))
            with pytest.raises(Killed), rl.step("detect"):
                detect.run_detection(on_server, rl.run_id)
        assert at == [step] and bool(im.info(st.conn)) == (name != "map")
    finally:
        rl.finish()
        st.close()


def test_a_map_that_was_put_off_stays_owed_until_an_analysis_makes_it(alone, monkeypatch):
    """No optional step waits longer than a week. A cycle that analyses nothing makes the provider tables, never the map: were the step
    ended there, the week would start again and the map never be made."""
    real, last_ran = selfcheck.plan_next, lambda: (selfcheck.meta_get(conn, selfcheck.K_REGULATE, {}).get("last_ran") or {}).get("activity")
    conn = sqlite3.connect(alone)
    with monkeypatch.context() as m:
        m.setattr(selfcheck, "plan_next", lambda *a, **kw: (p := real(*a, **kw)) | {"skip": [*p["skip"], "activity"]})
        assert "detect" in cycle(alone) and im.info(conn) == {} and im.put_off(conn)
    monkeypatch.setattr(im, "stale", lambda *_a, **_k: False)       # (else the map itself asks for the analysis)
    out = cycle(alone)
    assert "detect" not in out and "activity" in out and im.put_off(conn) and last_ran() is None
    assert "detect" in cycle(alone, force_detect=True) and not im.put_off(conn) and last_ran()
    # a build that failed was made in its turn: its cycle owes nothing
    with monkeypatch.context() as m:
        m.setattr(im._Build, "_check", lambda _self: 1 / 0)
        assert "detect" in cycle(alone, force_detect=True) and not im.put_off(conn)
    conn.close()


def test_a_new_way_of_making_the_map_asks_for_one_analysis_and_a_failing_one_for_no_second(alone, monkeypatch):
    on_server = alone
    assert "detect" in cycle(on_server) and "detect" not in cycle(on_server)
    conn = sqlite3.connect(on_server)
    monkeypatch.setattr(im, "VERSION", im.VERSION + "x")        # a release that changed the map only
    assert im.stale(conn) and not im.stale(conn, skip=["activity"])
    with monkeypatch.context() as m:
        m.setattr(im._Build, "_check", lambda _self: 1 / 0)
        assert "detect" in cycle(on_server)
        assert im.last_error(conn)["type"] == "ZeroDivisionError"
        assert not im.stale(conn) and "detect" not in cycle(on_server)
    monkeypatch.setattr(im, "VERSION", im.VERSION + "x")        # the release that mends it
    real = selfcheck.plan_next
    with monkeypatch.context() as m:            # not in a cycle that puts off its optional steps
        m.setattr(selfcheck, "plan_next", lambda *a, **kw: (p := real(*a, **kw)) | {"skip": [*p["skip"], "activity"]})
        assert "detect" not in cycle(on_server)
    assert "detect" in cycle(on_server) and "detect" not in cycle(on_server)
    assert im.info(conn)["version"] == im.VERSION and im.last_error(conn) == {}
    conn.close()


def test_a_cycle_that_puts_off_its_optional_steps_makes_no_map(on_server):
    detect.run_detection(on_server, "run-1", skip_activity=True)
    conn = sqlite3.connect(on_server)
    assert im.info(conn) == {} and im.last_error(conn) == {} and not [t for t in tables(conn, mine=True) if t != "meta"]
    assert im.stale(conn) and not im.stale(conn, skip=["activity"])
    conn.close()


def test_the_serverless_site_makes_no_map(w, monkeypatch):
    w.remit(many(100, 12, *FULL), PAID, *ANTHEM)
    det = w.run(today=TODAY)
    monkeypatch.setattr(im.runtime, "serverless", lambda: True)
    im.refresh(det)
    assert not im.stale(w.store.conn) and not [t for t in tables(w.store.conn, mine=True) if t != "meta"]
    assert w.store.conn.execute("SELECT key FROM meta WHERE key LIKE 'imap:%'").fetchall() == []         # no error of a try either


@pytest.mark.parametrize("kind", KINDS)
def test_the_maps_key_never_leaves_with_a_copy_of_one_claim(kind, tmp_path):
    """archive.claim_db puts the store's settings beside the rows of one archived bill: neither key goes with them."""
    from tests import test_archive as old
    store = old.world(tmp_path, kind)
    old.detect(store)
    im.map_key(store.conn)
    ema_reports.key_salt(store.conn)
    store.conn.execute("INSERT INTO meta (key, value) VALUES ('a:setting', '1')")
    store.conn.commit()
    sink = old.sink_of(tmp_path, kind)
    archive.run(store.conn, sink=sink, today=old.TODAY, run_id="a1")
    # (and the year the bill left has a price record of more lines than are here now: no check counts it as missed)
    det = detect.Detector(store, "r2", today=old.TODAY)
    det.run()
    build(det)
    db = archive.claim_db(store.conn, "CB0000050", sink=sink)
    keys = {r[0] for r in db.execute("SELECT key FROM meta")}
    assert "a:setting" in keys and not keys & {im.KEY_KEY, "ema:key_salt"}
    db.close()
    store.close()
