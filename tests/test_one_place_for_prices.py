"""One place for prices: the Insurers page holds every plan's price behind the owner's password, and the rate book (the averages under a payer's
name, which had a page of its own, Rates) is one of its pages, open to everyone signed in. The page in a browser is tests/rate_book_page.js."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess

import pytest

from remitwatch import ratebook
from remitwatch.store import Store

HERE = os.path.dirname(os.path.abspath(__file__))
STATIC = os.path.join(os.path.dirname(HERE), "remitwatch", "static")
NODE = shutil.which("node")
BROWSER = bool(NODE) and subprocess.run([NODE, "-e", "require('playwright')"], capture_output=True).returncode == 0


def read(name: str) -> str:
    with open(os.path.join(STATIC, name), encoding="utf-8") as f:
        return f.read()


def book(columns: list[str]) -> dict:
    """An invented rate book in the shape the page is sent: one row for each thing its last column can say."""
    def row(code, payer, plan, lines, collected, allowed, paid, patient, year, **more):
        of = {"code": code, "payer": payer, "plan": plan, "lines": lines, "allowed_avg_cents": allowed, "allowed_median_cents": allowed,
              "collected_avg_cents": collected, "paid_avg_cents": paid, "patient_avg_cents": patient, "year_lines": lines if year else 0,
              "year_allowed_median_cents": year, "law_gap_cents": 0, "named_gap_cents": 0, "unexplained_lines": 0, "unexplained_cents": 0,
              "year_full_median_cents": year, **more}
        assert set(of) == set(columns)
        return [of[c] for c in columns]
    return {"ready": True, "error": None, "columns": columns, "medicare": {"99213": 10000, "11102": 9000},
            "info": {"year": "2026", "last_payment": "2026-11-30", "lines": 1500, "paid_cents": 12_000_000, "copies_lines": 1, "copies_paid_cents": 6400},
            "recon": [["In the table", 1295, 11_000_000], ["Paid as second payer, reversed, or denied", 205, 1_000_000]],
            "rows": [row("11102", "Blue Cross Test", "PPO", 40, 7900, 8000, 6000, 1900, 8000, named_gap_cents=1000, unexplained_lines=2, unexplained_cents=2000),
                     row("99213", "Medicare Test", "Medicare Part B", 1200, 9800, 10000, 7840, 1960, 10000, law_gap_cents=240_000),
                     row("99213", "Harbor Test", "HMO", 30, 11500, 11500, 9500, 2000, 11500),
                     row("99213", "Quality Test", "Medicare Part B", 25, 10100, 10000, 8250, 1850, None, law_gap_cents=-2500)]}


@pytest.fixture
def answers(tmp_path):
    """The rate book's answers the page is drawn from, in the shape of ratebook.read: full, too long for one table, not made yet, failed."""
    st = Store(str(tmp_path / "empty.sqlite"))
    waiting = ratebook.read(st.conn)
    st.close()
    full = book(waiting["columns"])
    assert set(full) == set(waiting) and not waiting["ready"]
    first = full["rows"][0]
    path = tmp_path / "ratebook.json"
    path.write_text(json.dumps({"full": full, "waiting": waiting, "failed": {**waiting, "error": "ValueError"},
                                "long": {**full, "rows": [[f"{n:05d}", *first[1:]] for n in range(1600)]}}), encoding="utf-8")
    return path


@pytest.mark.skipif(not BROWSER, reason="needs node and Playwright for node")
def test_the_averages_are_a_page_of_insurers_and_stay_open_to_everyone_signed_in(answers):
    r = subprocess.run([NODE, os.path.join(HERE, "rate_book_page.js"), STATIC, str(answers), *filter(None, [os.environ.get("RB_SHOTS")])],
                       capture_output=True, text=True, timeout=400)
    assert r.stdout.strip(), r.stderr[-2000:]
    got = json.loads(r.stdout.strip().splitlines()[-1])
    assert got["wrong"] == {} and r.returncode == 0, json.dumps(got["wrong"], indent=1)
    assert got["checks"] > 60


def test_each_page_has_one_name_wherever_it_is_named():
    """#payers shows findings, and no price: the sidebar's table of names, the routes and the Analysis page name it so. No page is called Rates."""
    names = dict(re.findall(r"(\w+): '([^']*)'", read("shell.js").split("const NAMES = {", 1)[1].split("};", 1)[0]))
    classic = dict(re.findall(r"\['(\w+)','([^']*)'\]", read("index.html").split("const CLASSIC = ", 1)[1].split(";", 1)[0]))
    more = {k: title for k, title in re.findall(r"\['(\w+)','((?:[^'\\]|\\.)*)'", read("today.js").split("const MORE_PAGES = [", 1)[1].split("\n];", 1)[0])}
    assert names["payers"] == classic["payers"] == more["payers"] == "Findings by payer and clinician"
    assert names["rates"] == re.search(r"const RB_NAME = '([^']*)'", read("rates.js")).group(1)
    assert "Rates" not in [*names.values(), *classic.values(), *more.values()]
    for f in ("index.html", "shell.js", "today.js", "features.js", "rates.js", "insurers.js", "providers.js"):
        assert "Payers & rates" not in read(f) and "Payers and rates" not in read(f), f
    assert "\u2014" not in read("rates.js")


def test_every_old_address_still_opens_a_page():
    """#rates and #payers, in a bookmark or a mail: the first opens Insurers at the averages, before the address is written anew."""
    index = read("index.html")
    aliases = dict(re.findall(r"(\w+):'(\w+)'", index.split("const ALIASES = {", 1)[1].split("}", 1)[0]))
    assert aliases == {"appeals": "worklist", "rates": "insurers"}
    render = index.split("async function render(){", 1)[1].split("\n}", 1)[0]
    assert render.index("if(typeof rbTyped === 'function' && rbTyped()) return; state.imAt = {view: 'book'};") < render.index("if(own(ALIASES, state.tab))")
    assert index.index("/static/insurers.js") < index.index("/static/rates.js") < index.index("/static/chat.js")      # it adds itself to that page's tables
