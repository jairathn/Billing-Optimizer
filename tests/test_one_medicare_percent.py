"""One insurer, one percent of Medicare: "Raise the rates" (Bigger wins), "Every payer against Medicare" (Contracts), Today's line and
Ask say of an insurer what the Insurers list says, over the same months. Where there is no map they work as they did, and say the year.

The map is the invented practice's (tests/imap_world.py)."""
from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import subprocess
import sys
from collections import defaultdict

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import activity, ask_rates, detect, insights, insurer_map_read as read, runtime  # noqa: E402
from remitwatch.store import Store  # noqa: E402
from tests import imap_world as world  # noqa: E402
from tests.test_insurer_map_read import Map  # noqa: E402

DAY = "2026-12-01"
MONTHS = {"from": "2025-12", "to": "2026-11", "n": 12}


@pytest.fixture(params=["file", "compact"])
def conn(request, tmp_path, monkeypatch):
    monkeypatch.setattr(runtime, "_utc_now", lambda: dt.datetime.fromisoformat(world.TODAY + "T18:00:00+00:00"))
    st = Store(str(tmp_path / "s.sqlite")) if request.param == "file" else Store(":memory:", compact=True)
    detect.ensure_schema(st.conn)
    activity.ensure_schema(st.conn)
    yield st.conn
    st.close()


def _last_years_rates(conn, code: str = "99214") -> None:
    """What the pages compared before there was a map: 300 lines of 2025 at 90.00, where Medicare paid 100.00."""
    conn.execute("""INSERT INTO payer_rates (payer_group, payer_kind, year, code, tier, mode_cents, n, medicare_cents, pos_class)
                    VALUES ('Aetna', 'commercial', '2025', ?, 'physician', 9000, 50, 10000, 'office')""", (code,))
    conn.execute("""INSERT INTO exposure (month, payer_group, payer_kind, npi, tier, code, pos_class, plan, lines)
                    VALUES ('2025-06', 'Aetna', 'commercial', '1', 'physician', ?, 'office', '', 300)""", (code,))
    conn.commit()


def _by_the_list(conn) -> dict:
    """{(insurer, kind): (percent, dollars)}, added up by hand from the plans the Insurers list shows: the percent is of what the
    services come to at the prices now."""
    plans, now = defaultdict(list), defaultdict(int)
    for c in world.tables()["imap_cells"]:
        if c["group_name"] == "services" and world._gain(c, ("medicare", 100, None)) is not None:
            now[c["plan_id"]] += world._today(c)
    for insurer in read.list_answer(conn)["insurers"]:
        for p in insurer["plans"]:
            if p["pct"] is not None:
                plans[insurer["name"], p["kind"]].append((now[p["plan_id"]], p["gain_cents"]))
    out = {}
    for key, got in plans.items():
        allowed, gain = sum(a for a, _g in got), sum(g for _a, g in got)
        out[key] = (round(allowed / (allowed + gain), 4), gain)
    return out


def test_an_insurers_percent_and_dollars_are_the_insurers_lists(conn):
    _last_years_rates(conn)
    world.write_rows(conn)
    got = insights.contract_levers(conn, DAY)
    want = _by_the_list(conn)
    assert {(p["payer_group"], p["payer_kind"]): (p["pct_of_medicare"], p["gap_cents"]) for p in got["payers"]} == want
    assert len(want) >= 5 and ("Humana", "medicare_advantage") in want and ("Humana", "commercial") in want
    assert [p["gap_cents"] for p in got["payers"]] == sorted((g for _p, g in want.values()), reverse=True)      # the most to gain first
    assert (got["months"], got["when"]) == (MONTHS, "Dec 2025 to Nov 2026")
    assert got["year"] == "2025"                # (the table by code beside it reads a calendar year, and asks for this one)
    # the insurer whose plans are all of one kind has the list's own row, to the cent
    cigna = next(i for i in read.list_answer(conn)["insurers"] if i["name"] == "Cigna")
    assert want["Cigna", "commercial"] == (cigna["pct"], cigna["gain_cents"])


def test_the_office_visits_are_the_visit_codes_alone(conn):
    world.write_rows(conn)
    by = {(p["payer_group"], p["payer_kind"]): p for p in insights.contract_levers(conn, DAY)["payers"]}
    seen = 0
    for (name, kind), p in by.items():
        cells = [c for c in world.tables()["imap_cells"] if c["group_name"] == "services" and c["code"] in activity.EM_ALL
                 and world._told(c) and c["medicare_cents"] and c["plan_id"] in {
                     q["plan_id"] for i in read.list_answer(conn)["insurers"] if i["name"] == name for q in i["plans"]
                     if q["kind"] == kind and q["pct"] is not None}]
        allowed = sum(world._today(c) for c in cells)
        at_medicare = allowed + sum(world._gain(c, ("medicare", 100, None)) or 0 for c in cells)
        assert p["visit_pct_of_medicare"] == (round(allowed / at_medicare, 4) if allowed else None), (name, kind)
        seen += bool(allowed)
    assert seen >= 4


def test_with_no_map_it_works_as_it_did_and_says_which_year(conn):
    _last_years_rates(conn)
    got = insights.contract_levers(conn, DAY)
    assert (got["year"], "when" in got, "months" in got) == ("2025", False, False)
    assert [(p["payer_group"], p["lines"], p["pct_of_medicare"], p["gap_cents"]) for p in got["payers"]] == [("Aetna", 300, 0.9, 300 * 1000)]


def test_the_serverless_site_has_no_map_and_works_as_it_did(conn, monkeypatch):
    _last_years_rates(conn)
    world.write_rows(conn)
    monkeypatch.setenv("REMITWATCH_MODE", "serverless")
    got = insights.contract_levers(conn, DAY)
    assert ("months" in got, [p["gap_cents"] for p in got["payers"]]) == (False, [300 * 1000])


def test_a_map_with_nothing_to_compare_yet_says_so_and_not_last_years_figures(conn):
    """An empty list under the map's months: last year's percent beside an Insurers page with none would be the second answer again."""
    _last_years_rates(conn)
    world.write_rows(conn)
    conn.execute("DELETE FROM imap_cells")
    got = insights.contract_levers(conn, DAY)
    assert (got["payers"], got["months"]) == ([], MONTHS)


def test_in_a_practices_first_month_of_payments_the_pages_still_open(conn):
    """A map with no full month of payments has no figures of its own: the pages that name insurers work as with no map. (They
    stopped: Today, every list and Bigger wins ask for these figures.)"""
    _last_years_rates(conn)
    Map(conn, months=None, price_year=None)
    assert read.levers(conn) is None
    got = insights.contract_levers(conn, DAY)
    assert (got["year"], "months" in got, [p["gap_cents"] for p in got["payers"]]) == ("2025", False, [300 * 1000])


def test_the_figures_are_of_one_state_of_the_store(conn):
    """A map saved between two of the reads would mix two maps (a plan of the new one is not in the old: the home screen stopped).
    A transaction somebody has open is theirs to end."""
    world.write_rows(conn)
    conn.commit()
    seen, head = [], read.head
    with pytest.MonkeyPatch.context() as m:
        m.setattr(read, "head", lambda c: (seen.append(c.in_transaction), head(c))[1])
        assert read.levers(conn)["payers"]
        assert (seen, conn.in_transaction) == ([True], False)
        conn.execute("INSERT INTO meta (key, value) VALUES ('theirs', '1')")
        assert read.levers(conn)["payers"] and conn.in_transaction
    assert conn.execute("SELECT value FROM meta WHERE key = 'theirs'").fetchone()[0] == "1"


def test_the_lines_and_the_visits_are_of_the_plans_that_make_the_figure(conn):
    """The lines are the year's, not every one on file; and a plan with no percent of its own is not in the visits' percent either."""
    m = Map(conn)
    shown, not_told = m.plan("One", "Aetna"), m.plan("Two", "Aetna")
    m.cell(shown, "99213", 8000, 10000)
    for use in ("second", "special"):           # (another insurer's rest, and second procedures of the years before)
        m.put("imap_uses", plan_id=shown, use=use, lines=1000, year_lines=0, paid_cents=0, year_charge_cents=0, year_allowed_cents=0,
              year_paid_cents=0, year_patient_cents=0)
    m.cell(not_told, "99213", 5000, 10000, 20000)
    m.cell(not_told, "11102", None, 10000, 60000, price_from="none", list_cents=None)
    aetna, = insights.contract_levers(conn, DAY)["payers"]
    assert (aetna["visit_pct_of_medicare"], aetna["pct_of_medicare"], aetna["lines"]) == (0.8, 0.8, 60)


def test_an_insurer_has_a_percent_where_half_of_its_money_has_one(conn):
    """As on the Insurers list: 1,000 dollars at 80 percent beside 5,000 with too few payments to tell a price say nothing of the
    insurer. The visits alone go by the same rule."""
    m = Map(conn)
    shown, hidden, visits = m.plan("One", "Aetna"), m.plan("Two", "Aetna"), m.plan("Three", "Cigna")
    m.cell(shown, "11102", 8000, 10000)
    m.cell(hidden, "11102", None, 10000, 500000, price_from="none", list_cents=None)
    m.cell(visits, "11102", 9000, 10000, 900000)
    m.cell(visits, "99213", 5000, 10000, 100000)
    m.cell(visits, "99214", None, 13000, 200000, price_from="none", list_cents=None)
    got = insights.contract_levers(conn, DAY)["payers"]
    # 900,000 at nine tenths and 100,000 at half: 1,000,000 of 1,200,000
    assert [(p["payer_group"], p["pct_of_medicare"], p["gap_cents"], p["visit_pct_of_medicare"]) for p in got] == [("Cigna", 0.8333, 200000, None)]
    conn.execute("DELETE FROM imap_cells WHERE code = '99214'")
    assert [p["visit_pct_of_medicare"] for p in insights.contract_levers(conn, DAY)["payers"]] == [0.5]


@pytest.mark.parametrize("months, words", [(("2025-12", "2026-11"), "Dec 2025 to Nov 2026"), (("2026-06", "2026-11"), "Jun to Nov 2026"),
                                           (("2026-11", "2026-11"), "Nov 2026"), (("2026-01", "2026-12"), "Jan to Dec 2026")])
def test_the_months_are_said_as_the_insurers_page_says_them(months, words):
    assert read.span(dict(zip(("from", "to"), months))) == words


# ---------------------------------------------------------------------------------------------------------------- the pages and Ask
def _pages(contracts: dict) -> dict:
    here = os.path.dirname(os.path.abspath(__file__))
    r = subprocess.run(["node", os.path.join(here, "medicare_percent_check.js"), os.path.join(os.path.dirname(here), "remitwatch", "static")],
                       input=json.dumps(contracts), capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr[-2000:]
    return json.loads(r.stdout)


def _half_up(x: float) -> int:
    return int(x + 0.5)


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_the_four_places_say_the_same_of_the_same_months(conn):
    world.write_rows(conn)
    contracts = insights.contract_levers(conn, DAY)
    page = _pages(contracts)
    first = contracts["payers"][0]
    pct, dollars = f"{_half_up(100 * first['pct_of_medicare'])}%", f"${_half_up(first['gap_cents'] / 100):,}"
    for place in ("wins", "contracts", "box", "today"):
        assert "Dec 2025 to Nov 2026" in page[place] and pct in page[place] and dollars in page[place], (place, page[place][:600])
        assert "office services" not in page[place], (place, page[place][:600])
    # which of the insurer's contracts it is, in Today's line and the box as in the first box of the Insurers page; and how many other
    # insurers, each once, though one can have two rows
    named = f"{first['payer_group']}'s {first['payer_kind'].replace('medicare_advantage', 'Medicare Advantage')} plans"
    others = {p["payer_group"] for p in contracts["payers"] if p["gap_cents"] > 0} - {first["payer_group"]}
    assert f"{named} paid about {pct} of Medicare from Dec 2025 to Nov 2026, {dollars} a year below Medicare, and {len(others)} more insurers." in page["today"]
    assert f"{named} | {pct} | {dollars}/yr" in page["box"]
    assert "Every insurer against Medicare, Dec 2025 to Nov 2026" in page["contracts"]
    assert "Allowed as a share of Medicare, 2025" in page["contracts"]             # the table by code beside it: a calendar year, and it says so
    for p in contracts["payers"]:
        row = f"{p['payer_group']}{' Medicare Advantage' if p['payer_kind'] == 'medicare_advantage' else ''} | {_half_up(100 * p['pct_of_medicare'])}% |"
        assert row in page["contracts"], (row, page["contracts"][-900:])
    assert min(page["links"]) >= 1                          # each leads to the plans behind it


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_fewer_than_twelve_months_are_not_called_a_year(conn):
    world.write_rows(conn)
    contracts = insights.contract_levers(conn, DAY)
    page = _pages(contracts | {"months": {"from": "2026-06", "to": "2026-11", "n": 6}, "when": "Jun to Nov 2026"})
    assert not [k for k in ("wins", "contracts", "box") if "A year below Medicare" in page[k] or "/yr" in page[k]]
    assert "Below Medicare in these months" in page["wins"] and " a year below Medicare" not in page["today"]


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_with_no_map_the_pages_say_what_they_said(conn):
    _last_years_rates(conn)
    page = _pages(insights.contract_levers(conn, DAY))
    assert "Aetna paid about 90% of Medicare in 2025, $3,000 a year below Medicare." in page["today"]
    assert "Every payer against Medicare, 2025" in page["contracts"] and "Rates below Medicare, 2025" in page["box"]
    assert "All office services" in page["wins"] and "allowed for office services in 2025" in page["wins"] and page["links"] == [0, 0]


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_one_insurers_two_rows_are_no_other_insurer(conn):
    """Its commercial plans and its Medicare Advantage ones are two contracts of one insurer: "and 1 more insurer" would be itself."""
    m = Map(conn)
    m.cell(m.plan("One", "Humana"), allowed=200000)
    m.cell(m.plan("Two", "Humana", lob="medicare_advantage", kind="medicare_advantage"))
    page = _pages(insights.contract_levers(conn, DAY))
    assert "Humana's commercial plans paid about 80% of Medicare from Dec 2025 to Nov 2026, $500 a year below Medicare." in page["today"]
    m.cell(m.plan("Three", "Cigna"), allowed=50000)
    assert "$500 a year below Medicare, and 1 more insurer." in _pages(insights.contract_levers(conn, DAY))["today"]


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_the_pages_say_that_the_figures_are_behind(conn):
    """The Insurers page says that a newer analysis is not in its figures, so the pages that show the same figures do too."""
    world.write_rows(conn)
    conn.execute("INSERT INTO detection_runs (run_id, started_at, finished_at) VALUES ('later', '2026-12-12T15:00:00+00:00', '2026-12-12T15:00:00+00:00')")
    contracts = insights.contract_levers(conn, DAY)
    assert contracts["message"] == read.head(conn)["message"] and "is not in them: " in contracts["message"]
    page = _pages(contracts)
    assert [k for k in ("wins", "contracts") if contracts["message"] in page[k]] == ["wins", "contracts"]


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_a_map_with_nothing_to_compare_yet_says_what_is_missing(conn):
    """Not a full year of remittances: that was the rule before there was a map."""
    world.write_rows(conn)
    conn.execute("DELETE FROM imap_cells")
    page = _pages(insights.contract_levers(conn, DAY))
    assert "No insurer can be compared yet." in page["wins"] and "full year of remittances" not in page["wins"]
    conn.execute("DELETE FROM meta")
    assert "full year of remittances" in _pages(insights.contract_levers(conn, DAY))["wins"]


def test_ask_gives_the_pages_figures_and_names_their_months(conn, monkeypatch):
    world.write_rows(conn)
    contracts = insights.contract_levers(conn, DAY)
    monkeypatch.setattr(ask_rates, "_wins", lambda *names: {"ready": True, "contract_levers": contracts})
    got = ask_rates._vs_medicare({}, {})
    assert got["months"] == "Dec 2025 to Nov 2026" and "year" not in got and got["months"] in got["basis"]
    assert [(p["payer"], p["kind"], p["all_services_pct_of_medicare"], p["below_medicare_in_these_months"]) for p in got["payers"]] == \
        [(p["payer_group"], p["payer_kind"].replace("_", " ").replace("medicare advantage", "Medicare Advantage"), _half_up(100 * p["pct_of_medicare"]),
          round(p["gap_cents"] / 100, 2)) for p in contracts["payers"]]
    static = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "remitwatch", "static", "today.js")
    with open(static, encoding="utf-8") as f:       # (in the page's own words)
        page = f.read()
    assert ask_rates.LEVERS_MAP_BASIS in page and ask_rates.LEVERS_UNREAD in page and "message" not in got


def _asked(monkeypatch, conn, **args) -> dict:
    contracts = insights.contract_levers(conn, DAY)
    monkeypatch.setattr(ask_rates, "_wins", lambda *names: {"ready": True, "contract_levers": contracts})
    return ask_rates._vs_medicare(args, {})


@pytest.mark.parametrize("typed, rows", [
    ("Humana", ["Humana: Medicare Advantage", "Humana: commercial"]), ("humana medicare advantage", ["Humana: Medicare Advantage"]),
    ("Humana MA", ["Humana: Medicare Advantage"]), ("Humana commercial", ["Humana: commercial"]), ("UnitedHealthcare", ["UnitedHealth: commercial"]),
    ("UHC", ["UnitedHealth: commercial"]), ("United", ["UnitedHealth: commercial"]), ("BCBS", ["Anthem: commercial"]),
    ("Anthem / BCBS", ["Anthem: commercial"]), ("Anthem BCBS commercial", ["Anthem: commercial"]),
    ("Medicare Advantage", ["Aetna: Medicare Advantage", "Humana: Medicare Advantage"]),
    ("Aetna Medicare Advantage", ["Aetna: Medicare Advantage"]), ("Cigna Medicare Advantage", []), ("Nobody Mutual", [])])
def test_ask_knows_an_insurer_by_the_names_people_use(conn, monkeypatch, typed, rows):
    """With a map a row is an insurer's, not a payer group's: "Humana Medicare Advantage" and "UnitedHealthcare" found nothing."""
    world.write_rows(conn)
    got = _asked(monkeypatch, conn, payer=typed)
    assert sorted(f"{p['payer']}: {p['kind']}" for p in got["payers"]) == rows
    named = "No insurer of that name can be compared here. Those that can: "
    assert got.get("message", "").startswith(named) is (not rows)
    if not rows:
        assert set(got["message"][len(named):-1].split("; ")) == {p["payer_group"] for p in insights.contract_levers(conn, DAY)["payers"]}


def test_ask_matches_a_payer_groups_own_name_where_there_is_no_map(conn, monkeypatch):
    _last_years_rates(conn)
    conn.execute("UPDATE payer_rates SET payer_group = 'Humana Medicare Advantage', payer_kind = 'medicare_advantage'")
    conn.execute("UPDATE exposure SET payer_group = 'Humana Medicare Advantage', payer_kind = 'medicare_advantage'")
    assert [p["payer"] for p in _asked(monkeypatch, conn, payer="humana medicare advantage")["payers"]] == ["Humana Medicare Advantage"]
    assert _asked(monkeypatch, conn, payer="UnitedHealthcare")["payers"] == []


def test_ask_says_what_the_pages_say_of_a_map_that_is_behind_or_empty(conn, monkeypatch):
    world.write_rows(conn)
    conn.execute("INSERT INTO detection_runs (run_id, started_at, finished_at) VALUES ('later', '2026-12-12T15:00:00+00:00', '2026-12-12T15:00:00+00:00')")
    behind = read.head(conn)["message"]
    assert behind and _asked(monkeypatch, conn)["message"] == behind
    assert _asked(monkeypatch, conn, payer="Nobody Mutual")["message"].startswith(behind + " No insurer of that name")
    conn.execute("DELETE FROM imap_cells")
    assert _asked(monkeypatch, conn)["message"] == f"{behind} {ask_rates.LEVERS_UNREAD}"
    conn.execute("DELETE FROM meta")
    assert _asked(monkeypatch, conn)["message"] == ask_rates.LEVERS_NONE
