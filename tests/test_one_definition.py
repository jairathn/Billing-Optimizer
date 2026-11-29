"""
One definition of each scoreboard figure on every page that shows it (brief rule 3, review d-2). Today's strip showed
"Lost to deadlines, last 30 days" from insights.missed (open items whose window closed) and "paid back in <year>" from
the Paid marks, while Results' scoreboard counts items that expired while in Work now and money that came back after
flagging: numbers that could not both be right. Today now shows this week's lost to deadlines and money back from the
scoreboard itself (/api/brief's score_week is results.scoreboard's current week), with the scoreboard's words. Both
hosts, invented data (the tests/test_ema_pages world).
"""
from __future__ import annotations

import pathlib

import pytest

from tests.conftest import _own_scratch_folder  # noqa: F401
from tests.test_ema_pages import _site, world  # noqa: F401

STATIC = pathlib.Path(__file__).resolve().parent.parent / "remitwatch" / "static"


@pytest.mark.parametrize("mode", ["server", "serverless"])
def test_todays_money_back_and_lost_are_the_scoreboards_own_figures(world, tmp_path, monkeypatch, mode):  # noqa: F811
    site = _site(world, tmp_path, monkeypatch, mode)
    b = site.c.get("/api/brief").json()
    sb = site.c.get("/api/results/scoreboard").json()
    assert sb["weeks"], sb
    cw = sb["weeks"][-1]
    assert b["score_week"] == {"week": cw["week"], "after_flag_cents": cw["after_flag_cents"], "lost_cents": cw["lost_cents"]}


def test_todays_strip_reads_no_second_count_of_lost_or_money_back():
    js = (STATIC / "today.js").read_text(encoding="utf-8")
    strip = js[js.index("function tdStripHtml("):js.index("function tdBindStrip(")]
    assert "b.missed" not in strip and "b.recovered" not in strip and "score_week" in strip
    assert "windows closed, unworked" in strip
    # Results says the same words under the same figure
    assert "'windows closed, unworked'" in (STATIC / "results.js").read_text(encoding="utf-8")


@pytest.mark.parametrize("mode", ["server", "serverless"])
def test_results_tiles_lost_to_deadlines_and_given_up_are_the_scoreboards_since_jan_1(world, tmp_path, monkeypatch, mode):  # noqa: F811
    """Review y-6: Results showed two "Lost to deadlines" (the registry since the first run on the tiles, every window
    closed since Jan 1, 2026 on the Since line) and two "Given up". One figure each, on both hosts: the tiles' totals are
    the Since line's, and open the same lists, whose items add up to them."""
    site = _site(world, tmp_path, monkeypatch, mode)
    sb = site.c.get("/api/results/scoreboard").json()
    s = sb["since"]
    assert (sb["lost_cents"], sb["counts"]["lost"]) == (s["lost_cents"], s["lost_n"])
    assert (sb["given_up_cents"], sb["counts"]["given_up"]) == (s["given_up_cents"], s["given_up_n"])
    assert {k: sb["keys"][k] for k in ("lost", "given_up")} == {"lost": s["keys"]["lost"], "given_up": s["keys"]["given_up"]} \
        == {"lost": "lost:since", "given_up": "given_up:since"}
    assert sb["keys"]["recovered"] == "returned:a"        # Recovered opens the money after work in RemitWatch (29 Nov 2026)
    for col in ("lost", "given_up"):
        got = site.c.get("/api/results/list", params={"key": sb["keys"][col], "per": 500}).json()
        assert got["total"] == sb["counts"][col] and sum(r["cents"] for r in got["items"]) == sb[f"{col}_cents"], col
    # the weeks add up to the Since line
    assert sum(w["lost_cents"] for w in sb["weeks"]) == s["lost_cents"]
    assert sum(w["given_up_cents"] for w in sb["weeks"]) == s["given_up_cents"]


def test_the_pages_open_the_scoreboards_own_lost_and_given_up_lists():
    js = (STATIC / "results.js").read_text(encoding="utf-8")
    assert "lost: 'lost:since'" in js and "given_up: 'given_up:since'" in js
    tiles = js[js.index("function rsScoreHtml("):js.index("function rsLiftHtml(")]
    assert "'lost', ''" not in tiles and "'given_up', ''" not in tiles and "expired in Work now" not in tiles
