"""One definition of the last day is the day states closes an item (review uiv-m-1, uiv-m-6). states.state_of keeps an
item in Work now until the last of its windows closes (states.last_window: the item's own date, the payer's own limit,
the payer's dispute window from the remittance, a corrected-claim limit, a Medicare reopening, the first-filing limit)
and closes it on that day; detection keeps that day with the item (findings.closes_on), and states.last_day and
last_day_sql date the item by it once our target has passed: Results' at risk and given up, Work's soon and closed
ranges and Today's counts, on the server's file store and on the dashboard's copy Vercel serves. Invented data only:
the tests/test_ema_pages world."""


from __future__ import annotations

import datetime as dt
import pytest
import sqlite3

from tests.limits import every_limit_confirmed
from tests.test_ema_pages import _items, _site, CATS, world  # noqa: F401,F811  (fixtures, as the suite imports them)


def _day(base: str, n: int) -> str:
    return (dt.date.fromisoformat(base) + dt.timedelta(days=n)).isoformat()


def _on(site, monkeypatch, today: str) -> None:
    """Every page of the site counts from `today` (the practice's day)."""
    from remitwatch import insights, results
    monkeypatch.setattr(site.api, "_day", lambda off: _day(today, off))
    monkeypatch.setattr(results, "_today", lambda *a, **k: str(a[0])[:10] if a and a[0] else today)
    monkeypatch.setattr(insights, "utc_today", lambda *a, **k: today)


def _ids(site, **params) -> list[str]:
    return [i["finding_id"] for i in _items(site, category=CATS, limit=500, **params)["items"]]


def _results(site, key: str) -> list[str]:
    got = site.c.get("/api/results/list", params={"key": key}).json()
    return [r.get("finding_id") for r in (got.get("items") or got.get("rows") or [])]


def _state(db: str, fid: str, today: str) -> dict:
    from remitwatch import states
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    try:
        item = dict(conn.execute("SELECT * FROM findings WHERE finding_id=?", (fid,)).fetchone())
        return states.state_of(conn, item, today=today)
    finally:
        conn.close()


@pytest.mark.parametrize("mode", ["server", "serverless"])
def test_an_item_states_keeps_in_work_now_by_a_later_window_is_at_risk_not_closed(world, tmp_path, monkeypatch, mode):  # noqa: F811
    """The world's EMA_DENIED item, as detection saved it (no date edited): its own date is 2026-09-29, and the payer's
    dispute window from its remittance runs to 2026-10-07. On 2026-10-01 states keeps it in Work now (open_late) and
    closes it on 2026-10-07: six days left. Every place that dates it by states.last_day calls it closed on 2026-09-29."""
    site = _site(world, tmp_path, monkeypatch, mode)
    conn = sqlite3.connect(site.db)
    fid = conn.execute("SELECT finding_id FROM findings WHERE signal='EMA_DENIED'").fetchone()[0]
    conn.close()
    today = "2026-10-01"
    st = _state(site.db, fid, today)
    assert st["work_state"] == "work_now" and st["last_window"]["date"] == "2026-10-07", (st["work_state"], st["last_window"])
    _on(site, monkeypatch, today)
    problems = []
    if fid not in _results(site, "at_risk"):
        problems.append("Results' at risk in the next 14 days leaves it out")
    if fid not in _ids(site, status="open,in_progress", deadline="week"):
        problems.append("Work's Closes in 7 days leaves it out")
    if fid in _ids(site, status="open", deadline="missed"):
        problems.append("Work's Window closed in the last 30 days lists it")
    if fid in _results(site, "given_up:past") or fid not in _results(site, "given_up:recoverable"):
        problems.append("Results' given up counts it past its window")
    assert not problems, problems


@pytest.mark.parametrize("mode", ["server", "serverless"])
def test_an_item_whose_payer_limit_closed_ten_days_ago_is_among_the_windows_closed_in_30_days(world, tmp_path, monkeypatch, mode):  # noqa: F811
    """Our target 40 days ago, the payer's own limit 10 days ago, every other window long closed: states closes it on the
    limit (10 days ago); Work's closed-in-30-days list and the brief's count date it by the target (40 days ago)."""
    every_limit_confirmed(monkeypatch)
    site = _site(world, tmp_path, monkeypatch, "server")
    today = "2026-07-15"
    conn = sqlite3.connect(site.db)
    fid = conn.execute("SELECT finding_id FROM findings WHERE signal='NOT_SENT'").fetchone()[0]
    conn.execute("UPDATE findings SET appeal_deadline=?, legal_deadline=? WHERE finding_id=?", (_day(today, -40), _day(today, -10), fid))
    conn.commit()
    conn.close()
    st = _state(site.db, fid, today)
    assert st["work_state"] == "expired" and st["closed_on"] == _day(today, -10), (st["work_state"], st["closed_on"])
    if mode == "serverless":
        from tests.test_last_day import _site_from_db
        site = _site_from_db(site, tmp_path, monkeypatch)
    _on(site, monkeypatch, today)
    missed = _items(site, category=CATS, status="open", deadline="missed", limit=500)
    brief = site.c.get("/api/brief").json()
    assert brief["missed"]["n"] == missed["total"]                     # the count is its list (held)
    assert fid in [i["finding_id"] for i in missed["items"]], "closed 10 days ago by states, left out of the 30-day list"


# ----------------------------------------------------------------------------------- the two forms of the definition
CASES = [
    # (appeal, legal, today)
    ("2026-05-06", "2026-06-01", "2026-05-03"), ("2026-05-02", "2026-05-06", "2026-05-03"), ("2026-05-02", "2026-05-03", "2026-05-03"),
    ("2026-05-03", "2026-05-09", "2026-05-03"), ("2026-05-03", "2026-05-03", "2026-05-03"), ("2026-05-01", "2026-05-02", "2026-05-03"),
    ("2026-05-02", None, "2026-05-03"), ("2026-05-02", "", "2026-05-03"), (None, "2026-06-01", "2026-05-03"),
    ("2026-12-30", "2027-01-02", "2026-12-31"), ("2026-12-31", "2027-01-02", "2027-01-01"), ("2028-02-28", "2028-02-29", "2028-02-29"),
    ("2028-02-29", "2028-03-01", "2028-03-01"), ("2026-05-02", "2026-05-01", "2026-05-03"),
]


@pytest.mark.parametrize("appeal,legal,today", CASES)
def test_the_python_and_the_sql_forms_agree(appeal, legal, today):
    from remitwatch.states import last_day, last_day_sql
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE findings (appeal_deadline TEXT, legal_deadline TEXT)")
    conn.execute("INSERT INTO findings VALUES (?, ?)", (appeal, legal))
    got = conn.execute(f"SELECT {last_day_sql(today, 'f')} FROM findings f").fetchone()[0]
    assert got == last_day(appeal, legal, today), (appeal, legal, today, got)
    conn.execute("CREATE TABLE old (appeal_deadline TEXT)")       # a store without the column (has_legal false)
    conn.execute("INSERT INTO old VALUES (?)", (appeal,))
    assert conn.execute(f"SELECT {last_day_sql(today, has_legal=False)} FROM old").fetchone()[0] == appeal


CLOSES = [None, "", "2026-04-30", "2026-05-03", "2026-05-09", "2027-01-05", "2028-03-02"]


@pytest.mark.parametrize("appeal,legal,today", CASES)
@pytest.mark.parametrize("closes", CLOSES)
def test_the_python_and_the_sql_forms_agree_with_the_last_window(appeal, legal, today, closes):
    """The same with the run's last window (closes_on): none, empty, before our target, today, after it, a year end and a
    leap day; and on a store that has closes_on but not legal_deadline."""
    from remitwatch.states import last_day, last_day_sql
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE findings (appeal_deadline TEXT, legal_deadline TEXT, closes_on TEXT)")
    conn.execute("INSERT INTO findings VALUES (?, ?, ?)", (appeal, legal, closes))
    got = conn.execute(f"SELECT {last_day_sql(today, 'f', has_closes=True)} FROM findings f").fetchone()[0]
    assert got == last_day(appeal, legal, today, closes), (appeal, legal, today, closes, got)
    conn.execute("CREATE TABLE nolegal (appeal_deadline TEXT, closes_on TEXT)")
    conn.execute("INSERT INTO nolegal VALUES (?, ?)", (appeal, closes))
    got = conn.execute(f"SELECT {last_day_sql(today, has_legal=False, has_closes=True)} FROM nolegal").fetchone()[0]
    assert got == last_day(appeal, None, today, closes), (appeal, today, closes, got)


def test_an_empty_target_is_read_alike_by_both_forms():
    """An appeal_deadline of '' (no row is written so by detection today): Python reads no date, SQL reads ''."""
    from remitwatch.states import last_day, last_day_sql
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE findings (appeal_deadline TEXT, legal_deadline TEXT)")
    conn.execute("INSERT INTO findings VALUES ('', '2026-06-01')")
    got = conn.execute(f"SELECT {last_day_sql('2026-05-03', 'f')} FROM findings f").fetchone()[0]
    assert got == last_day("", "2026-06-01", "2026-05-03"), got


# ------------------------------------------------------------------------- a store without the payer's limit (uiv-m-6)

def _store():
    conn = sqlite3.connect(":memory:")
    conn.execute("""CREATE TABLE findings (finding_id TEXT, signal TEXT, category TEXT, status TEXT, stale INTEGER, first_seen TEXT,
                    payer_group TEXT, payer_kind TEXT, procedure_code TEXT, shortfall_cents INTEGER, evidence TEXT, work_state TEXT,
                    state_basis TEXT, appeal_deadline TEXT, auto_note TEXT, recovered_cents INTEGER, recovered_date TEXT,
                    status_changed_at TEXT, written_off_cents INTEGER, written_off_on TEXT, service_date TEXT)""")
    conn.execute("CREATE TABLE finding_events (id INTEGER PRIMARY KEY, finding_id TEXT, kind TEXT)")
    conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
    conn.execute("""INSERT INTO findings VALUES ('f1','DENIED_X','denial','open',0,'2026-04-01','Invented Payer','commercial','99213',
                    10000,NULL,'work_now','','2026-05-06',NULL,NULL,NULL,NULL,2500,'2026-04-01','2026-03-02')""")
    return conn


def test_results_live_figures_read_a_store_without_the_payers_limit():
    from remitwatch import results
    out = results.live_figures(_store(), "2026-05-03")
    assert out["at_risk"]["n"] == 1 and out["at_risk"]["cents"] == 10000, out


def test_results_lists_read_a_store_without_the_payers_limit():
    from remitwatch import results
    assert results.list_entries(_store(), "at_risk", "2026-05-03") == [["f1", 10000]]
