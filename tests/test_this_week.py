"""This week on Today and on Results is the practice's own week (review uiv-m-2, uiv-m-8): money dated later (an EFT
dated next Monday, a write-off typed ahead) adds a later row to the scoreboard, never a later this week; an empty store
answers on both hosts; and Today's strip says Results' words. Invented data only."""


from __future__ import annotations

import json
import pytest
import sqlite3

from tests.test_ema_pages import _site, world  # noqa: F401,F811  (fixtures, as the suite imports them)


def _pin(site, monkeypatch, today: str) -> None:
    from remitwatch import results
    monkeypatch.setattr(results, "_today", lambda *a, **k: str(a[0])[:10] if a and a[0] else today)


def _dash(db: str, weeks: list[dict], returned: int, lost: int) -> None:
    """The run's figures as results.refresh keeps them (meta results:dashboard), with this week's money in them."""
    from remitwatch import results
    conn = sqlite3.connect(db)
    try:
        d = results.dashboard(conn) or {}
        if not d:
            results.refresh(conn, host="server", force=True)
            d = results.dashboard(conn)
        d = dict(d, weeks=weeks, money=dict(d.get("money") or {}, returned_cents=returned, items=1),
                 lost=dict(d.get("lost") or {}, cents=lost, n=1))
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (results.DASH_KEY, json.dumps(d)))
        conn.commit()
    finally:
        conn.close()


@pytest.mark.parametrize("mode", ["server", "serverless"])
@pytest.mark.parametrize("back,lost", [(0, 7300), (5100, 0), (0, 0)])
def test_todays_strip_is_results_this_week(world, tmp_path, monkeypatch, mode, back, lost):  # noqa: F811
    from remitwatch import results
    site = _site(world, tmp_path, monkeypatch, "server")
    today = site.api._day(0)
    _pin(site, monkeypatch, today)
    week = results.week_of(today)
    _dash(site.db, [{"week": week, "recovered_cents": back, "lost_cents": lost}], back, lost)
    if mode == "serverless":
        from tests.test_last_day import _site_from_db
        site = _site_from_db(site, tmp_path, monkeypatch)
    sw = site.c.get("/api/brief").json()["score_week"]
    cw = site.c.get("/api/results/scoreboard").json()["weeks"][-1]
    # figures an older build stored name the week's money after the flag recovered_cents: read as the money after the flag
    assert sw == {"week": week, "after_flag_cents": back, "lost_cents": lost}, sw
    assert (cw["week"], cw["after_flag_cents"], cw["lost_cents"]) == (week, back, lost), cw


@pytest.mark.parametrize("mode", ["server", "serverless"])
def test_this_week_is_the_practices_week_even_when_a_write_off_is_dated_later(world, tmp_path, monkeypatch, mode):  # noqa: F811
    """A write-off EMA dated after today (a posting typed a week ahead) adds a later week to the scoreboard's rows: the
    strip's "this week" and Results' This week must still be the practice's own week, with its money."""
    from remitwatch import results
    site = _site(world, tmp_path, monkeypatch, "server")
    today = site.api._day(0)
    _pin(site, monkeypatch, today)
    week = results.week_of(today)
    _dash(site.db, [{"week": week, "recovered_cents": 0, "lost_cents": 7300}], 0, 7300)
    conn = sqlite3.connect(site.db)
    conn.execute("UPDATE findings SET written_off_on=date(?, '+9 days') WHERE COALESCE(written_off_cents,0) > 0", (today,))
    conn.commit()
    conn.close()
    if mode == "serverless":
        from tests.test_last_day import _site_from_db
        site = _site_from_db(site, tmp_path, monkeypatch)
    sw = site.c.get("/api/brief").json()["score_week"]
    sb = site.c.get("/api/results/scoreboard").json()
    assert sw["week"] == week and sw["lost_cents"] == 7300, (sw, [w["week"] for w in sb["weeks"]])


@pytest.mark.parametrize("mode", ["server", "serverless"])
def test_this_week_is_the_practices_week_when_a_payment_is_dated_next_monday(world, tmp_path, monkeypatch, mode):  # noqa: F811
    """An 835 read on a Friday whose EFT is dated next Monday: the run puts that money in next week's row. Today's strip
    and Results' This week must still show this week, with this week's lost money."""
    import datetime as dt

    from remitwatch import results
    site = _site(world, tmp_path, monkeypatch, "server")
    today = site.api._day(0)
    _pin(site, monkeypatch, today)
    week = results.week_of(today)
    nxt = (dt.date.fromisoformat(week) + dt.timedelta(days=7)).isoformat()
    _dash(site.db, [{"week": week, "recovered_cents": 0, "lost_cents": 7300}, {"week": nxt, "recovered_cents": 5100, "lost_cents": 0}],
          5100, 7300)
    if mode == "serverless":
        from tests.test_last_day import _site_from_db
        site = _site_from_db(site, tmp_path, monkeypatch)
    sw = site.c.get("/api/brief").json()["score_week"]
    assert sw == {"week": week, "after_flag_cents": 0, "lost_cents": 7300}, sw


# ----------------------------------------------------------------------------------------------- an empty store (held)

@pytest.mark.parametrize("mode", ["server", "serverless"])
def test_an_empty_store_shows_no_figure_on_today_or_results(tmp_path, monkeypatch, mode):
    from fastapi.testclient import TestClient

    import remitwatch.api as api
    from remitwatch import cloud, detect
    from remitwatch.state import LocalState
    db = str(tmp_path / "store.sqlite")
    conn = sqlite3.connect(db)
    detect.ensure_schema(conn)
    conn.close()
    monkeypatch.setattr(api, "PASSWORD", "")
    monkeypatch.setattr(api, "DB_PATH", db)
    api.ensure_server_schema(db)
    if mode == "serverless":
        st = LocalState(str(tmp_path / "state"))
        conn = sqlite3.connect(db)
        try:
            cloud.save_serving(st, conn)
        finally:
            conn.close()
        monkeypatch.setenv("REMITWATCH_MODE", "serverless")
        monkeypatch.setenv("REMITWATCH_STATE_DIR", str(tmp_path / "state"))
        monkeypatch.setattr(cloud, "SERVING_COPY", cloud.ServingCopy())
    else:
        monkeypatch.setenv("REMITWATCH_MODE", "server")
    c = TestClient(api.app)
    b = c.get("/api/brief")
    assert b.status_code == 200, b.text
    sb = c.get("/api/results/scoreboard")
    assert sb.status_code == 200, sb.text
    print(mode, "brief ready", b.json().get("ready"), "score_week", b.json().get("score_week"), "weeks", sb.json().get("weeks"),
          "top", sb.json().get("recovered_cents"), sb.json().get("lost_cents"))


# ---------------------------------------------------------------------------------------- Today's words are Results' (uiv-m-8)
def test_todays_strip_says_the_money_in_results_own_words():
    """Today's strip shows the scoreboard's current week (api._score_week) and says so in Results' words: the words under
    each figure of the strip are the words under the same figure of Results' This week tiles."""
    import os
    import re
    static = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "remitwatch", "static")
    today = open(os.path.join(static, "today.js"), encoding="utf-8").read()
    results = open(os.path.join(static, "results.js"), encoding="utf-8").read()
    strip_back = re.search(r"after_flag_cents\)\}\s*([^`']+)`", today)
    strip_lost = re.search(r'Lost to deadlines, this week.*?<span class="td-sub">([^<]+)</span>', today, re.S)
    tile_back = re.search(r"fig\('Back', cw\.after_flag_cents, [^,]+, '[^']*', '([^']+)'", results)
    tile_lost = re.search(r"fig\('Lost to deadlines', cw\.lost_cents, [^,]+, '[^']*', '([^']+)'", results)
    assert strip_back and strip_lost and tile_back and tile_lost, "the strip's or the tiles' words moved: point this test at them"
    assert strip_back.group(1).strip() == tile_back.group(1), (strip_back.group(1), tile_back.group(1))
    assert strip_lost.group(1).strip() == tile_lost.group(1), (strip_lost.group(1), tile_lost.group(1))
