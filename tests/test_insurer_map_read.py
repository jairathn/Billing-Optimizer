"""The readers of the insurer map (remitwatch/insurer_map_read.py): every figure of the Insurers page, its meeting sheet and Ask.

First the invented practice of tests/imap_world.py: every request there is, on both kinds of store, against answers worked out by
plain counting. Then small maps written by hand, for what that practice does not hold."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import sqlite3
import sys
from urllib.parse import parse_qsl, urlencode

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import actions, activity, appeals, cloud, detect, insurer_map as im, insurer_map_read as read, runtime  # noqa: E402
from remitwatch.store import Store  # noqa: E402
from tests import imap_world as world  # noqa: E402

READ = {"/api/insurers": read.list_answer, "/api/insurers/plan": read.plan_answer, "/api/insurers/code": read.code_answer,
        "/api/insurers/who": read.who_answer, "/api/insurers/lines": read.lines_answer, "/api/insurers/sheet": read.sheet_answer}
PLANS = [p["plan_id"] for p in world.tables()["imap_plans"]]
OTHER = {"&against=others": "others", f"&against=plan&with={world.MAPLE}": "a plan"}
BASES = ("", "&pct=110", *OTHER)


@pytest.fixture(params=["file", "compact"])
def store(request, tmp_path, monkeypatch):
    monkeypatch.setattr(runtime, "_utc_now", lambda: dt.datetime.fromisoformat(world.TODAY + "T18:00:00+00:00"))
    st = Store(str(tmp_path / "s.sqlite")) if request.param == "file" else Store(":memory:", compact=True)
    yield st
    st.close()


def ask(conn, address: str) -> dict:
    """What the reader answers to a request, as the endpoint asks it (tests/test_insurers_api.py checks the addresses)."""
    path, _q, query = address.partition("?")
    choices = {"other" if k == "with" else k: int(v) if k in ("pct", "amount", "page") else v
               for k, v in parse_qsl(query, keep_blank_values=True)}
    body = READ[path](conn, **choices)
    assert world.misfits(body, im.ANSWERS[path]) == [], address
    return body


# ==================================================================================== the invented practice, every request there is
def _lists():
    return [f"/api/insurers?show={show}{base}" for show in im.SHOW for base in BASES]


def _plans():
    return [f"/api/insurers/plan?plan={plan}{base}" for plan in PLANS for base in BASES]


def _codes():
    """(Medicare's fee for a facility is a test of its own: the practice's answers give none.)"""
    ways = ("", "&part=26", "&place=center", "&place=office&part=", *(f"&clinician={c}" for c in im.CLINICIANS))
    return [f"/api/insurers/code?code={code}{way}" for code in (*world.CODES, *world.NEVER_BILLED) for way in ways]


def _who():
    return [f"/api/insurers/who?plan={plan}&code={code}{more}" for plan in PLANS for code in world.CODES
            for more in ("", "&year=2025", "&year=2026", "&place=facility", "&part=TC")]


def _lines():
    """Every figure of the clinicians' table is a link to its lines."""
    out = []
    for address in _who():
        got = world.answer(address)[1]
        way = address.partition("?")[2]
        out += [f"/api/insurers/lines?{way}{more}" for more in ("", "&page=2", "&clinician=physician", "&clinician=unnamed")]
        out += [f"/api/insurers/lines?{way}&" + urlencode({"who": row["who"], "office": office, "amount": cell["per_cents"]})
                for row in got["rows"] for office, cell in zip(got["offices"], row["cells"]) if cell]
    return out


def _sheets():
    insurers = dict.fromkeys(p["insurer_id"] for p in world.tables()["imap_plans"])
    return [f"/api/insurers/sheet?{k}={v}" for k, of in (("plan", PLANS), ("insurer", insurers)) for v in of]


@pytest.mark.parametrize("requests", [_lists, _plans, _codes, _who, _lines, _sheets], ids=lambda f: f.__name__[1:])
def test_every_request_is_answered_as_counting_by_hand_says(store, requests):
    world.write_rows(store.conn)
    asked = requests()
    assert len(asked) >= 12
    for address in asked:
        status, want = world.answer(address)
        assert (status, world.differences(ask(store.conn, address), want)) == (200, []), address


@pytest.mark.parametrize("state", ["behind", "not_ready", "serverless"])
def test_an_answer_says_when_its_figures_are_behind_or_not_there(store, monkeypatch, state):
    if state != "not_ready":
        world.write_rows(store.conn, "behind" if state == "behind" else "built")
    if state == "serverless":           # (even over a store that has the tables)
        monkeypatch.setenv("REMITWATCH_MODE", "serverless")
    address, how = world.CASES[state]
    assert world.differences(ask(store.conn, address), world.answer(address, how)[1]) == []


def test_the_serverless_sites_copy_has_nothing_of_the_map(store, tmp_path):
    """That site has no map: its copy of the store carries neither the tables, nor the record that says there is one, nor the key
    the addresses are made with. A page over the copy then works as it does without a map."""
    store.conn.execute("INSERT INTO meta (key, value) VALUES (?, 'ab')", (im.KEY_KEY,))
    world.write_rows(store.conn)
    path = str(tmp_path / "serving.sqlite")
    cloud.build_serving(store.conn, path)
    copy = sqlite3.connect(path)
    assert [k for (k,) in copy.execute("SELECT key FROM meta") if k.startswith("imap:")] == []
    assert copy.execute("SELECT COUNT(*) FROM sqlite_master WHERE name LIKE 'imap%'").fetchone()[0] == 0
    assert (read.head(copy)["ready"], read.levers(copy)) == (False, None)
    copy.close()


# ================================================================================================================ maps written by hand
RAN = "2026-12-11T14:00:00+00:00"


def ident(*parts: str) -> str:
    return hashlib.sha256("|".join(parts).encode()).hexdigest()[:12]


class Map:
    """A small map: every row says what its test is about, and takes the plain case for the rest. A plan is alone on a price list, and
    a code row is a physician's visits in the office at the plan's own price, 1,000 dollars of them, with a charge above any price."""

    def __init__(self, conn, **info):
        for part in (detect, activity, im):
            part.ensure_schema(conn)
        self.conn, self.of = conn, {}
        self.put("detection_runs", run_id="run-1", started_at=RAN, finished_at=RAN)
        self.put("meta", key=im.INFO_KEY, value=json.dumps(world.info() | info))

    def put(self, table: str, **row) -> None:
        self.conn.execute(f"INSERT INTO {table} ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", list(row.values()))

    def plan(self, name: str, insurer: str = "Aetna", on: str = "", **row) -> str:
        plan, price_list = ident("plan", name), ident("list", on or name)
        self.of[plan] = row = {
            "plan_id": plan, "insurer_id": ident("insurer", insurer), "insurer": insurer, "lob": "commercial", "kind": "commercial",
            "negotiable": "yes", "ptype": "PPO", "name": name, "short_name": name, "payer_names": "[]", "list_id": price_list,
            "fold": "", "folded": 0, "patients": 40, "first_month": "2025-12", "last_month": "2026-11"} | row
        self.put("imap_plans", **row)
        if row["list_id"]:
            self.conn.execute("INSERT OR IGNORE INTO imap_lists VALUES (?, ?, ?, 0, 1)", (row["list_id"], insurer, on or name))
        return plan

    def use(self, plan: str, use: str, lines: int = 20, allowed: int = 0, paid: int = 0, patient: int = 0, charge: int = 0) -> None:
        row = (lines, paid, lines, charge, allowed, paid, patient)
        kept = self.conn.execute("SELECT * FROM imap_uses WHERE plan_id = ? AND use = ?", (plan, use)).fetchone()
        self.conn.execute("INSERT OR REPLACE INTO imap_uses VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                          (plan, use, *(a + b for a, b in zip(row, tuple(kept)[2:] if kept else (0,) * len(row)))))

    def cell(self, plan: str, code: str = "99213", price: int | None = 8000, fee: int | None = 10000, allowed: int = 100000,
             units: int = 20, **row) -> int:
        paid = allowed * 8 // 10
        row = {"plan_id": plan, "code": code, "part": "", "place": "office", "clinician": "physician", "group_name": "services",
               "year_lines": units, "year_units": units, "year_charge_cents": units * 90000, "year_allowed_cents": allowed,
               "year_paid_cents": paid, "year_patient_cents": allowed - paid, "price_year": "2026", "price_cents": price, "price_from": "plan",
               "price_lines": 20, "price_share": 1.0, "list_cents": price, "medicare_cents": fee,
               "medicare_from": "published" if fee else None, "few_patients": 0} | row
        self.put("imap_cells", **row)
        self.use(plan, "full", units, allowed, paid, allowed - paid, row["year_charge_cents"])
        return self.conn.execute("SELECT MAX(cell_id) FROM imap_cells").fetchone()[0]

    def list_price(self, plan: str, price: int, code: str = "99213", year: str = "2026", lines: int = 30, **row) -> None:
        self.put("imap_list_prices", **{"list_id": self.of[plan]["list_id"], "year": year, "code": code, "part": "", "place": "office",
                                        "price_cents": price, "lines": lines, "share": 0.9, "lines_all": lines, "middle_cents": price} | row)

    def line(self, cell: int, key: str, per: int, served: str | None = "2026-03-04", npi: str | None = None, office: int | None = None,
             here: bool = True, year: str = "2026", **row) -> None:
        """A line behind a code row, with the store's own row of it (`here`), one unit paid 80 percent unless a test says otherwise."""
        self.put("imap_lines", cell_id=cell, year=year, per_cents=per, line_key=key, priced=1, npi=npi, office_id=office)
        if here:
            self.put("lines", **{"line_key": key, "patient_control_number": f"AB12{key:>05}C017", "service_date": served,
                                 "procedure_code": "99213", "paid_units": 1, "charge_cents": 16000, "allowed_cents": per,
                                 "paid_cents": per * 8 // 10} | row)

    def item(self, plan: str | None, short: int, key: str = "", signal: str = "UNDERPAID_VS_OWN_RATE", on: str | None = None, **row) -> str:
        finding = hashlib.sha256(f"{plan} {short} {key}".encode()).hexdigest()[:24]
        self.put("findings", **{"finding_id": finding, "signal": signal, "title": f"Short {short}", "procedure_code": "99213",
                                "shortfall_cents": short, "appeal_deadline": "2027-05-09", "status": "open", "work_state": "work_now",
                                "stale": 0, "line_key": key or None} | row)
        self.put("imap_items", finding_id=finding, plan_id=plan, list_id=on or self.of[plan]["list_id"], code="99213", signal=signal)
        return finding


def rows_of(body: dict, code: str = "99213") -> dict:
    return next(r for r in body["rows"] if r["code"] == code)


def fits(body: dict, shape: str) -> dict:
    assert world.misfits(body, shape) == []
    return body


def plan_of(conn, plan: str, **base) -> dict:
    return fits(read.plan_answer(conn, plan, **base), "PlanAnswer")


# ------------------------------------------------------------------------------------------------ the percent, the gain and the change
EXAMPLE = [         # the design's 3.8: code, clinician, units, price, Medicare's fee in 2026, and the difference over the year
    ("99213", "physician", 640, 7020, 8952, 1236480), ("99214", "physician", 412, 9812, 12780, 1222816),
    ("17000", "physician", 380, 4710, 6133, 540740), ("99213", "pa_np", 300, 5967, 7609, 492600), ("88305", "any", 260, 5200, 6508, 340080),
    ("11102", "physician", 210, 7410, 8735, 278250), ("17110", "physician", 95, 11200, 10146, -100130)]


def test_the_designs_own_plan_to_the_cent(store):
    m = Map(store.conn)
    plan = m.plan("Aetna commercial PPO")
    for code, clinician, units, price, fee, _gain in EXAMPLE:
        m.cell(plan, code, price, fee, units * price, units, clinician=clinician)
    # kept apart, in Allowed and in nothing else, though Medicare publishes a fee for one
    m.cell(plan, "77401", 2000, 3000, 1000000, group_name="radiation", clinician="any")
    m.cell(plan, "J3301", 800, None, 820400, group_name="drugs", clinician="any")
    body = plan_of(store.conn, plan)
    row = body["plan"]
    assert [(r["code"], r["clinician"], r["gain_cents"]) for r in body["rows"]] == [(code, who, gain) for code, who, *_x, gain in EXAMPLE]
    assert (row["gain_cents"], row["below_cents"], row["above_cents"]) == (4010836, 4110966, -100130)
    assert (row["compared_cents"], row["compared_share"], row["pct"]) == (16087344, 1.0, 0.8004)
    assert row["year_allowed_cents"] == 16087344 + 1820400
    assert row["year_paid_cents"] == sum(units * price * 8 // 10 for _code, _who, units, price, *_x in EXAMPLE) + 1456320
    assert row["insurer_part_cents"] == round(4010836 * row["year_paid_cents"] / row["year_allowed_cents"]) == 3208669
    assert [r["code"] for r in body["rows"] if not r["most_money"]] == ["17110"]          # the other six make 93 percent of it
    assert [(r["code"], r["against_cents"], r["pct"], r["gain_cents"], r["note"]) for r in body["apart"]] == [("77401", None, None, None, None),
                                                                                                           ("J3301", None, None, None, None)]
    assert [r["pct"] for r in read.code_answer(store.conn, "77401")["rows"]] == [None]
    sheet = fits(read.sheet_answer(store.conn, plan=plan), "SheetAnswer")["parts"][0]
    assert (sheet["hand"]["allowed_cents"], sheet["hand"]["pct"]) == (16087344, 0.8004)
    assert [(a["pct"], a["gain_cents"]) for a in sheet["own"]["at"]] == [(1.0, 4010836), (1.1, 6020637), (1.2, 8030513)]
    assert [r["code"] for r in sheet["own"]["above"]] == ["17110"] and len(sheet["own"]["top"]) == 6


def test_the_middle_of_the_other_insurers(store):
    """Three or more; each insurer once, at the plan it allowed the most on; never the plan's own insurer, nor another kind."""
    m = Map(store.conn)
    mine = m.plan("mine")
    m.cell(mine)
    m.cell(m.plan("mine too"), price=1)
    m.cell(m.plan("other kind", "Humana", lob="medicare_advantage", kind="medicare_advantage"), price=9100)

    def middle() -> tuple:
        row = rows_of(plan_of(store.conn, mine, against="others"))
        return row["others_cents"], row["others_n"], row["against_cents"], row["pct"]
    for insurer, price, want in (("Cigna", 9000, (None, 1, None, None)), ("UnitedHealth", 8000, (None, 2, None, None)),
                                 ("Humana", 8500, (8500, 3, 8500, 0.9412)),
                                 ("Anthem", 9500, (8500, 4, 8500, 0.9412))):        # of four, the lower of the middle two
        m.cell(m.plan(f"{insurer} one", insurer), price=price)
        assert middle() == want, insurer
    m.cell(m.plan("Cigna two", "Cigna"), price=7500, allowed=100000 + 1)    # its largest plan now: 7500, 8000, 8500, 9500
    assert middle() == (8000, 4, 8000, 1.0)
    m.cell(m.plan("Cigna three", "Cigna"), price=7000, allowed=100000 - 1)
    assert middle() == (8000, 4, 8000, 1.0)
    row = plan_of(store.conn, mine)["plan"]
    assert (row["others_pct"], row["others_n"]) == (1.0, 4)


def test_no_price_brings_more_than_the_practices_own_charge(store):
    m = Map(store.conn)
    plan = m.plan("mine")
    m.cell(plan, year_charge_cents=20 * 9000)
    body = plan_of(store.conn, plan)
    row = rows_of(body)
    assert (row["against_cents"], row["at_charge"], row["pct"], row["gain_cents"], row["note"]) == (9000, True, 0.8889, 12500, im.NOTES["charge"])
    at_120 = rows_of(plan_of(store.conn, plan, pct=120))
    assert (at_120["against_cents"], at_120["gain_cents"]) == (9000, 12500)
    m.cell(plan, "99214", units=0, year_charge_cents=0)         # no units on file, so no charge to hold it to
    row = rows_of(plan_of(store.conn, plan), "99214")
    assert (row["against_cents"], row["at_charge"], row["note"]) == (10000, False, None)


@pytest.mark.parametrize("share, told", [(0.6, True), (0.59, False)])
def test_few_payments_tell_a_price_where_most_of_them_agree(store, share, told):
    """A payer pays one fee for a code, to the cent, so five payments that agree tell it as well as twenty do: the row counts in the
    plan's percent and gain, stands in the middle of the other insurers, and can be the plan compared with. The page says how few they
    are. Where they do not agree there is no price. What leaves the screen asks for twenty."""
    m = Map(store.conn)
    few = {"price_from": "few", "price_lines": 5, "price_share": share, "list_cents": None}
    plan = m.plan("mine")
    m.cell(plan, **few)
    others = [m.plan(f"{insurer} one", insurer) for insurer in ("Cigna", "UnitedHealth", "Humana")]
    for other, price in zip(others, (9000, 8500, 9500)):
        m.cell(other, price=price, **few)
    body = plan_of(store.conn, plan)
    row, p = rows_of(body), body["plan"]
    assert (row["price_cents"], row["price_from"], row["price_lines"], row["others_n"]) == (8000, "few", 5, 3 if told else 0)
    if told:
        assert (row["against_cents"], row["pct"], row["gain_cents"], row["others_cents"], row["note"]) == (10000, 0.8, 25000, 9000, None)
        assert (p["pct"], p["gain_cents"], p["compared_cents"], p["others_pct"], p["others_n"], p["note"]) == (0.8, 25000, 100000, 0.8889, 3, None)
    else:
        assert (row["against_cents"], row["pct"], row["gain_cents"], row["others_cents"], row["note"]) == (None,) * 5
        assert (p["pct"], p["gain_cents"], p["compared_cents"], p["others_pct"], p["note"]) == (None, None, 0, None, im.NOTES["few"])
    assert rows_of(plan_of(store.conn, plan, against="plan", other=others[0]))["against_cents"] == (9000 if told else None)
    assert {r["name"]: r["pct"] for r in fits(read.code_answer(store.conn, "99213"), "CodeAnswer")["rows"]}["mine"] == (0.8 if told else None)
    assert read.sheet_answer(store.conn, plan=plan)["parts"] == []


def test_a_price_that_few_payments_do_not_agree_on_is_nobodys_lowest(store):
    """Four of eight payments at 30.00 are no price: at one code the plan stands after those that have one, with those that have none."""
    m = Map(store.conn)
    m.cell(m.plan("split"), price=3000, price_from="few", price_lines=8, price_share=0.5, list_cents=None)
    m.cell(m.plan("none", "Cigna"), price=None, price_from="none", price_lines=2, price_share=None, list_cents=None, allowed=200000)
    m.cell(m.plan("agreed", "Humana"), price=9000, price_from="few", price_lines=5, price_share=0.6, list_cents=None)
    m.cell(m.plan("plain", "Anthem"), price=9500)
    assert [r["name"] for r in fits(read.code_answer(store.conn, "99213"), "CodeAnswer")["rows"]] == ["agreed", "plain", "none", "split"]


def test_the_own_charge_never_reads_as_less_than_the_plan_already_pays(store):
    """The average charge is of a year's bills, some of them from before the practice raised its fees, so it can lie under today's
    price. A plan that pays the comparison price, or more, is compared with that price; one that pays under it gains nothing at a
    charge under its own price."""
    m = Map(store.conn)
    plan = m.plan("mine")
    m.cell(plan, price=10000, year_charge_cents=20 * 9500)              # pays Medicare's fee
    m.cell(plan, "99214", price=11000, year_charge_cents=20 * 9500)     # pays more than it
    m.cell(plan, "17000", price=9800, year_charge_cents=20 * 9500)      # pays a little less, and more than the average charge
    body = plan_of(store.conn, plan)
    got = {code: [rows_of(body, code)[k] for k in ("against_cents", "at_charge", "pct", "gain_cents", "note")] for code in ("99213", "99214", "17000")}
    assert got == {"99213": [10000, False, 1.0, 0, None], "99214": [10000, False, 1.1, -9091, None], "17000": [9800, True, 1.0, 0, im.NOTES["charge"]]}
    assert (body["plan"]["below_cents"], body["plan"]["above_cents"]) == (0, -9091)


def test_a_code_the_owner_never_pursues_is_not_compared(store):
    m = Map(store.conn)
    plan = m.plan("mine")
    m.cell(plan)
    m.cell(plan, "11305", price=2600, allowed=50000)
    before = plan_of(store.conn, plan)["plan"]
    actions.apply(store.conn, {"kind": "hide_rule", "op": "add", "payer_group": "*", "signal": "*", "code": "11305", "modifier": "*", "reason": "*",
                               "actor": "owner", "note": "not worth it", "at": "2026-12-01T10:00:00+00:00"})
    body = plan_of(store.conn, plan)
    row = rows_of(body, "11305")
    assert (row["against_cents"], row["pct"], row["gain_cents"], row["note"]) == (None, None, None, im.NOTES["never"])
    assert (before["gain_cents"], body["plan"]["gain_cents"], body["plan"]["compared_cents"]) == (25000 + 142308, 25000, 100000)
    assert body["spread"] == {"codes": 1, "flat": None, "low": 0.8, "high": 0.8, "year": "2026"}
    assert [r["pct"] for r in fits(read.code_answer(store.conn, "11305"), "CodeAnswer")["rows"]] == [None]
    part, = read.sheet_answer(store.conn, plan=plan)["parts"]
    assert [r["code"] for r in part["own"]["top"]] == ["99213"]
    assert [(r["code"], r["pct"]) for r in part["hand"]["rows"]] == [("99213", 0.8), ("11305", None)] and part["hand"]["pct"] == 0.8


def test_a_price_far_from_medicares_fee_is_another_thing(store):
    """Under a quarter of the fee, or over four times: a facility's own fee, or a count of units. Neither compared, nor in the middle
    of the other insurers, nor the price of the plan compared with."""
    m = Map(store.conn)
    plan, odd = m.plan("mine"), m.plan("odd", "Cigna")
    m.cell(plan)
    m.cell(odd, price=40001)
    m.cell(odd, "99214", price=40000)
    m.cell(odd, "17000", price=2500)
    m.cell(odd, "17110", price=2499)
    for insurer in ("UnitedHealth", "Humana"):
        m.cell(m.plan(insurer, insurer), price=9000)
    row = rows_of(plan_of(store.conn, plan, against="others"))
    assert (row["others_cents"], row["others_n"]) == (None, 2)
    assert rows_of(plan_of(store.conn, plan, against="plan", other=odd))["against_cents"] is None
    body = plan_of(store.conn, odd)
    for code, against, note in (("99213", None, im.NOTES["band"]), ("99214", 10000, None), ("17000", 10000, None), ("17110", None, im.NOTES["band"])):
        row = rows_of(body, code)
        assert (row["against_cents"], row["gain_cents"] is None, row["note"]) == (against, against is None, note), code
    assert body["spread"]["codes"] == 2
    prices = {r["name"]: r["pct"] for r in fits(read.code_answer(store.conn, "99213"), "CodeAnswer")["rows"]}
    assert prices == {"mine": 0.8, "UnitedHealth": 0.9, "Humana": 0.9, "odd": None}


def test_a_price_read_another_way_last_year_is_no_change(store):
    """The plan's own price this year against its list's last year would show a cut nobody made."""
    m = Map(store.conn)
    plan = m.plan("mine")
    m.cell(plan, last_cents=None, last_list_cents=9000, medicare_last_cents=9000)
    body = plan_of(store.conn, plan)
    assert (rows_of(body)["change"], body["plan"]["change"], body["plan"]["medicare_change"], body["changes"]) == (None, None, None, [])
    m.cell(plan, "99214", price=9900, last_cents=10000, medicare_last_cents=9000)       # 1 percent of last year's price, which is listed...
    m.cell(plan, "17000", price=9901, last_cents=10000, medicare_last_cents=None)       # ...and a cent less, which is not
    m.cell(plan, "17110", price=9000, price_year="2025", last_cents=12000, allowed=0, units=0)      # read before this year: the row says of which
    body = plan_of(store.conn, plan)
    assert [(c["code"], c["price_year"], c["change"], c["medicare_change"]) for c in body["changes"]] == [
        ("99214", "2026", -0.01, 0.1111), ("17110", "2025", -0.25, None)]
    # 200,000 allowed, which last year's prices would have made 101,010 and 101,000
    assert (body["plan"]["change"], body["plan"]["medicare_change"]) == (-0.01, 0.1111)


def test_a_plan_has_a_percent_from_half_of_its_services(store):
    m = Map(store.conn)
    for name, rest in (("half", 100000), ("a cent less", 100000 + 1)):
        plan = m.plan(name)
        m.cell(plan)
        m.cell(plan, "99214", price=None, price_from="none", allowed=rest)
    rows = {p["name"]: p for p in fits(read.list_answer(store.conn), "ListAnswer")["insurers"][0]["plans"]}
    assert (rows["half"]["pct"], rows["half"]["gain_cents"], rows["half"]["note"]) == (0.8, 25000, None)
    assert (rows["a cent less"]["pct"], rows["a cent less"]["gain_cents"], rows["a cent less"]["note"]) == (None, None, im.NOTES["few"])


def test_why_a_plan_has_no_percent(store):
    """Too few payments, where those make half and more of the money that could not be compared; else other reasons (no one price)."""
    m = Map(store.conn)
    for name, few in (("few", 60000), ("half", 59999)):
        plan = m.plan(name)
        m.cell(plan, allowed=50000)
        m.cell(plan, "99214", price=None, price_from="none", price_share=None, allowed=few)
        m.cell(plan, "17000", price=None, price_from="differ", price_share=None, allowed=120000 - few)
    rows = {p["name"]: p for p in fits(read.list_answer(store.conn), "ListAnswer")["insurers"][0]["plans"]}
    assert {name: (r["pct"], r["note"]) for name, r in rows.items()} == {n: (None, im.NOTES[n]) for n in ("few", "half")}


def test_a_flat_share_of_medicare_is_told_from_five_codes_near_each_other(store):
    m = Map(store.conn)
    plan = m.plan("mine")
    for i, code in enumerate(("99213", "99214", "17000", "17110")):
        m.cell(plan, code, price=8000 + 100 * i)
    m.cell(plan, price=5000, allowed=100000 - 1, clinician="pa_np")                      # the code's smaller row
    m.cell(plan, "11305", price=3000, medicare_from="paid")                         # not a fee Medicare publishes
    assert plan_of(store.conn, plan)["spread"] == {"codes": 4, "flat": None, "low": 0.8, "high": 0.83, "year": "2026"}
    m.cell(plan, "11200", price=9900)           # one in five may stand apart
    assert plan_of(store.conn, plan)["spread"] == {"codes": 5, "flat": 0.82, "low": 0.8, "high": 0.99, "year": "2026"}
    m.conn.execute("UPDATE imap_cells SET price_year = '2025' WHERE code = '99214'")      # its price of another year, against that year's fee
    assert plan_of(store.conn, plan)["spread"]["year"] is None
    m.conn.execute("UPDATE imap_cells SET price_year = '2025'")
    assert plan_of(store.conn, plan)["spread"]["year"] == "2025"
    m.conn.execute("UPDATE imap_cells SET price_cents = 8401 WHERE code = '17110'")
    assert plan_of(store.conn, plan)["spread"]["flat"] is None


def test_the_change_of_a_plan_is_of_prices_that_can_be_told(store):
    m = Map(store.conn)
    plan = m.plan("mine")
    m.cell(plan, last_cents=7500)
    m.cell(plan, "99214", last_cents=4000, price_from="few", list_cents=None)
    body = plan_of(store.conn, plan)
    assert body["plan"]["change"] == 0.0667 and rows_of(body, "99214")["change"] == 1.0


def test_the_middle_half_of_the_amounts_leaves_a_quarter_out_at_each_end(store):
    m = Map(store.conn)
    plan = m.plan("mine")
    for code, lines, middle in (("99213", 8, (7300, 7600)), ("99214", 7, (7200, 7600)), ("17000", 1, (7100, 7100))):
        cell = m.cell(plan, code, price=None, price_from="differ", price_share=None)
        for i in range(lines):
            m.line(cell, f"{code[-3:]}{i}", 7100 + 100 * i)
        got = rows_of(plan_of(store.conn, plan), code)["amounts"]
        assert (got["middle_from_cents"], got["middle_to_cents"], got["n"]) == (*middle, lines)


def test_the_amounts_of_a_price_that_is_not_one_are_those_it_was_read_on(store):
    """A physicians' price is read with the lines that name no clinician, which are listed under a row of their own: it can have no
    line under its own row at all. (The plan's page and the code's stopped there.) With none of either on file there is none to show."""
    m = Map(store.conn)
    plan = m.plan("mine")
    of = {who: m.cell(plan, price=None, price_from="differ", price_share=None, list_cents=None, clinician=who) for who in ("physician", "pa_np", "unnamed")}
    for i, per in enumerate((7000,) * 5 + (8000,) * 3):
        m.line(of["unnamed"], f"1{i}", per)
    m.line(of["unnamed"], "19", 9900, year="2025")                              # the amounts are those of the price's own year

    def amounts() -> dict:
        rows = {r["clinician"]: r["amounts"] for r in plan_of(store.conn, plan)["rows"]}
        for who in ("physician", "pa_np"):
            at, = fits(read.code_answer(store.conn, "99213", clinician=who), "CodeAnswer")["rows"]
            assert at["amounts"] == rows[who]
        return {who: got and [(r["per_cents"], r["lines"]) for r in got["rows"]] for who, got in rows.items()}
    assert amounts() == {"physician": [(7000, 5), (8000, 3)], "pa_np": None, "unnamed": [(7000, 5), (8000, 3)]}
    m.line(of["physician"], "20", 7500)
    m.line(of["pa_np"], "21", 6000)
    assert amounts() == {"physician": [(7000, 5), (8000, 3), (7500, 1)], "pa_np": [(6000, 1)], "unnamed": [(7000, 5), (8000, 3)]}


def test_the_amounts_of_a_code_last_paid_the_year_before_are_of_that_year(store):
    """In January most plans have nothing of the new year yet. (The plan's page stopped there.)"""
    m = Map(store.conn)
    plan = m.plan("mine")
    cell = m.cell(plan, price=None, price_from="differ", price_share=None, list_cents=None, price_year="2025")
    for i, per in enumerate((7000, 7000, 8000)):
        m.line(cell, f"3{i}", per, year="2025")
    at, = fits(read.code_answer(store.conn, "99213"), "CodeAnswer")["rows"]
    assert at["amounts"] == rows_of(plan_of(store.conn, plan))["amounts"]
    assert [(r["per_cents"], r["lines"]) for r in at["amounts"]["rows"]] == [(7000, 2), (8000, 1)]


def test_the_insurers_part_of_a_gain_is_its_part_of_the_services_compared(store):
    """What it paid of a code whose price cannot be told, or of a drug, says nothing of who would pay more for the others."""
    m = Map(store.conn)
    plan = m.plan("mine")
    m.cell(plan, year_paid_cents=60000, year_patient_cents=40000)               # 25,000 more at the fee, of which it pays 60 percent
    m.cell(plan, "99214", price=None, price_from="none", allowed=50000, year_paid_cents=50000, year_patient_cents=0)
    m.cell(plan, "J3301", group_name="drugs", allowed=900000, year_paid_cents=900000, year_patient_cents=0)
    assert [plan_of(store.conn, plan)["plan"][k] for k in ("gain_cents", "insurer_part_cents")] == [25000, 15000]
    lead = read.list_answer(store.conn)["lead"]
    assert (lead["insurer_part_cents"], lead["patient_part_cents"]) == (15000, 10000)


@pytest.mark.parametrize("now,last,allowed,older,today,gain", [
    (7000, 10000, 680000, 400000, 560000, 462400),      # 40 visits at $100.00 before the cut and 40 at $70.00 since
    (10000, 7000, 680000, 280000, 800000, 222400),      # the same the other way round
    (7000, None, 680000, 400000, 680000, 561486),       # last year's price is not known: the money as it was allowed
    (7000, 10000, 280000, 0, 280000, 231200)], ids=["cut", "raise", "not known", "none older"])
def test_the_gain_of_a_price_that_changed_is_of_the_price_now(store, now, last, allowed, older, today, gain):
    """Services of the months that were still allowed last year's price count at this year's: else a cut in January would show as a gain
    that is partly the cut itself, and a raise as a smaller one."""
    m = Map(store.conn)
    plan = m.plan("Aetna PPO")
    m.cell(plan, price=now, last_cents=last, allowed=allowed, year_older_cents=older, units=80, fee=12780)
    for n, price in enumerate((9000, 10000, 11000)):
        m.cell(m.plan(f"Other {n}", f"Other {n}"), price=price, fee=12780)
    body = plan_of(store.conn, plan)
    row, pct, by_others = body["plan"], round(today / (today + gain), 4), im.rounded(today * (10000 - now), now)
    assert pct == round(now / 12780, 4) and body["rows"][0]["gain_cents"] == gain
    assert (row["year_allowed_cents"], row["compared_cents"], row["compared_share"], row["pct"], row["gain_cents"]) == (allowed, allowed, 1.0, pct, gain)
    assert row["insurer_part_cents"] == im.rounded(gain * 8, 10) and row["others_pct"] == round(today / (today + by_others), 4)
    firm = next(i for i in ask(store.conn, "/api/insurers")["insurers"] if i["name"] == "Aetna")
    assert (firm["pct"], firm["gain_cents"], firm["others_pct"]) == (pct, gain, row["others_pct"])
    raised = next(p for p in read.levers(store.conn)["payers"] if p["payer_group"] == "Aetna")
    assert (raised["pct_of_medicare"], raised["visit_pct_of_medicare"], raised["gap_cents"]) == (pct, pct, gain)
    (part,) = ask(store.conn, f"/api/insurers/sheet?plan={plan}")["parts"]
    assert (part["hand"]["allowed_cents"], part["hand"]["pct"], part["own"]["at"][0]["gain_cents"]) == (allowed, pct, gain)


def test_a_sheets_percent_weighs_its_codes_at_the_prices_now(store):
    """Two codes, one cut in half in January: what it allowed before counts half, as its visits do."""
    m = Map(store.conn)
    plan = m.plan("Aetna PPO")
    m.cell(plan, price=5000, last_cents=10000, allowed=300000, year_older_cents=200000, units=40, fee=10000)
    m.cell(plan, "99214", price=15000, allowed=300000, units=20, fee=15000)
    (part,) = ask(store.conn, f"/api/insurers/sheet?plan={plan}")["parts"]
    assert part["hand"]["pct"] == round((200000 + 300000) / (400000 + 300000), 4) == plan_of(store.conn, plan)["plan"]["pct"]


def test_a_change_since_last_year_is_said_where_half_of_the_money_has_one(store):
    """One code's cut is not its plan's; an insurer's is of all of its plans."""
    m = Map(store.conn)
    one, two = m.plan("one"), m.plan("two")
    m.cell(one, last_cents=10000)                                               # paid 20 percent less than last year
    m.cell(one, "99214", allowed=100000)
    m.cell(two, last_cents=8000, allowed=300000)                                # the same as last year

    def changes() -> list:
        row, = read.list_answer(store.conn)["insurers"]
        return [row["change"], {p["name"]: p["change"] for p in row["plans"]}]
    assert changes() == [-0.0588, {"one": -0.2, "two": 0.0}]                      # 400,000 of 425,000
    m.conn.execute("UPDATE imap_cells SET year_allowed_cents = ? WHERE code = '99214'", (100000 + 1,))
    assert changes() == [-0.0588, {"one": None, "two": 0.0}]
    m.conn.execute("UPDATE imap_cells SET year_allowed_cents = 500000 WHERE code = '99214'")
    assert changes() == [None, {"one": None, "two": 0.0}]


def test_a_plan_with_no_percent_has_its_part_in_its_insurers_change(store):
    """Nobody publishes a fee for what the second plan pays, so it has no percent of Medicare; that it pays a fifth less than last year
    is known all the same, and the insurer's change counts it."""
    m = Map(store.conn)
    m.cell(m.plan("one"), last_cents=8000)
    m.cell(m.plan("two"), "99214", fee=None, last_cents=10000)
    row, = fits(read.list_answer(store.conn), "ListAnswer")["insurers"]
    assert {p["name"]: (p["pct"], p["change"]) for p in row["plans"]} == {"one": (0.8, 0.0), "two": (None, -0.2)}
    assert row["change"] == -0.1111                                             # 200,000 of 225,000


def test_an_insurers_percent_is_of_its_plans_that_have_one(store):
    m = Map(store.conn)
    one, two = m.plan("one"), m.plan("two")
    m.cell(one)
    m.cell(two, "99214", price=5000, allowed=20000)
    m.cell(two, "17000", price=None, price_from="none", allowed=40000)
    row, = fits(read.list_answer(store.conn), "ListAnswer")["insurers"]
    assert [(p["name"], p["pct"], p["note"]) for p in row["plans"]] == [("one", 0.8, None), ("two", None, im.NOTES["few"])]
    assert (row["pct"], row["compared_cents"], row["compared_share"], row["gain_cents"], row["note"]) == (0.8, 100000, 0.625, 25000, None)
    m.conn.execute("UPDATE imap_plans SET negotiable = 'rarely'")
    m.conn.execute("DELETE FROM imap_cells WHERE code = '17000'")       # now both plans have a percent, no gain, and one reason for it
    row, = read.list_answer(store.conn, show="government")["insurers"]
    assert (row["pct"], row["gain_cents"], row["note"]) == (round(120000 / 165000, 4), None, im.NOTES["rarely"])


@pytest.mark.parametrize("second, notes, note", [("none", {"few"}, "few"), ("differ", {"few", "half"}, None)])
def test_an_insurer_has_the_note_that_all_its_plans_have(store, second, notes, note):
    m = Map(store.conn)
    for name, price_from in (("one", "none"), ("two", second)):
        m.cell(m.plan(name), price=None, price_from=price_from, price_share=None)
    row, = fits(read.list_answer(store.conn), "ListAnswer")["insurers"]
    assert ({p["note"] for p in row["plans"]}, row["note"]) == ({im.NOTES[n] for n in notes}, im.NOTES.get(note))


def test_a_plan_whose_remittances_give_no_allowed_amount(store):
    """It has a note only where none of them does; what those lines paid is a figure of its own."""
    m = Map(store.conn)
    some, none = m.plan("some"), m.plan("none")
    m.cell(some)
    for plan in (some, none):
        m.use(plan, "no_allowed", paid=700)
    rows = {p["name"]: p for i in fits(read.list_answer(store.conn), "ListAnswer")["insurers"] for p in i["plans"]}
    assert [(n, r["no_allowed_cents"], r["year_paid_cents"], r["note"]) for n, r in rows.items()] == [
        ("some", 700, 80000, None), ("none", 700, 0, im.NOTES["no_allowed"])]


def test_an_insurer_and_the_whole_are_the_sums_of_their_plans(store):
    """Odd cents, a plan that cannot be compared and one that is not to negotiate: a total never adds what a row does not show."""
    m = Map(store.conn)
    for i, (insurer, price) in enumerate((("Aetna", 7013), ("Aetna", 6977), ("Cigna", 12011), ("Cigna", 3001))):
        m.cell(m.plan(f"plan {i}", insurer), price=price, fee=8953, allowed=33331 * (i + 1))
    m.cell(m.plan("unread", "Cigna"), price=None, price_from="none", allowed=777777)
    m.cell(m.plan("state", "Centene", negotiable="rarely", lob="medicaid_mco", kind="medicaid"), price=4000)
    body = fits(read.list_answer(store.conn, show="all"), "ListAnswer")
    money = ("year_allowed_cents", "year_paid_cents", "gain_cents", "below_cents", "above_cents", "insurer_part_cents")
    by_name = {i["name"]: i for i in body["insurers"]}
    for i in body["insurers"]:
        assert all((i[k] or 0) == sum(p[k] or 0 for p in i["plans"]) for k in money), i["name"]
    for k in ("year_allowed_cents", "gain_cents", "insurer_part_cents"):
        assert body["together"][k] == sum(i[k] or 0 for i in body["insurers"])
    assert by_name["Cigna"]["pct"] is None and by_name["Cigna"]["gain_cents"] is not None       # under half of its services compared
    assert (by_name["Centene"]["gain_cents"], by_name["Centene"]["pct"], by_name["Centene"]["note"]) == (None, 0.4, im.NOTES["rarely"])
    assert body["together"]["share"] == 1.0 and round(sum(i["share"] for i in body["insurers"]), 3) == 1.0
    # 133,324 allowed at 3,001 a unit, held to 8,953: 133,324 x 5,952 / 3,001, of which the insurer paid 106,659 in 133,324
    # (Cigna's plans have no percent together, so its plan is named alone)
    assert body["lead"] == {"kind": "below", "insurer": "Cigna", "payer_kind": "commercial", "plans_n": 1, "pct": 0.3352, "gain_cents": 264427,
                            "insurer_part_cents": 211541, "at_charge_n": 0, "unread_n": 1, "patient_part_cents": 52886, "insurer_id": ident("insurer", "Cigna"),
                            "plan_id": ident("plan", "plan 3"), "name": "plan 3", "plan_gain_cents": 264427}


def test_every_total_of_a_plan_is_the_sum_of_its_rows(store):
    world.write_rows(store.conn)
    for plan in PLANS:
        body, sheet = plan_of(store.conn, plan), read.sheet_answer(store.conn, plan=plan)
        row, gains = body["plan"], [r["gain_cents"] or 0 for r in body["rows"]]
        for total, parts in (("gain_cents", gains), ("below_cents", [g for g in gains if g > 0]), ("above_cents", [g for g in gains if g < 0])):
            assert row[total] is None or row[total] == sum(parts), total
        assert row["year_allowed_cents"] == sum(r["allowed_cents"] for r in body["rows"] + body["apart"])
        assert row["compared_cents"] == sum(r["allowed_cents"] for r in body["rows"] if r["against_cents"])
        assert (row["open_n"], row["open_cents"], row["waiting_n"]) == (
            sum(i["state"] == "work_now" for i in body["items"]), sum(i["cents"] for i in body["items"] if i["state"] == "work_now"),
            sum(i["state"] == "waiting" for i in body["items"]))
        printed = [r for r in body["rows"] if r["price_from"] in im.COMPARED_FROM and not r["few_patients"]]
        assert [len(part["hand"]["rows"]) for part in sheet["parts"]] == [len(printed)] * bool(printed)
        for part in sheet["parts"]:
            assert part["hand"]["allowed_cents"] == sum(r["allowed_cents"] for r in printed)
            asked = row["negotiable"] == "yes"
            assert part["own"]["at"][0] == {"pct": 1.0, "gain_cents": sum(r["gain_cents"] or 0 for r in printed) if asked else None,
                                            "at_charge_n": sum(r["at_charge"] for r in printed) if asked else 0}


def test_the_lead_is_the_insurer_with_the_most_to_gain(store):
    """A contract is with an insurer: its commercial plans together, and its Medicare Advantage ones apart, small plans among them.
    The same percent and dollars as Raise the rates has for it, and the plan with the largest part of them to open."""
    m = Map(store.conn)
    m.cell(m.plan("largest alone", "Cigna"), allowed=300000)                    # 75,000 more at the fee: no plan has more alone
    m.cell(m.plan("one"), allowed=160000)                                       # 40,000
    m.cell(m.plan("two"), price=5000, allowed=45000)                            # 45,000
    m.cell(m.plan("small", fold="list", folded=3), price=5000, allowed=50000)   # 50,000, the most of the three
    m.cell(m.plan("quiet"), allowed=0)                                          # paid nothing in the months: not counted
    m.cell(m.plan("advantage", lob="medicare_advantage", kind="medicare_advantage"), allowed=250000)     # 62,500
    lead, by_name = fits(read.list_answer(store.conn), "ListAnswer")["lead"], {(p["payer_group"], p["payer_kind"]): p for p in read.levers(store.conn)["payers"]}
    assert (lead["kind"], lead["insurer"], lead["payer_kind"], lead["plans_n"], lead["name"]) == ("below", "Aetna", "commercial", 3, "two")
    assert (lead["pct"], lead["gain_cents"], lead["insurer_part_cents"], lead["patient_part_cents"]) == (0.6538, 135000, 108000, 27000)
    assert (lead["plan_id"], lead["plan_gain_cents"], lead["insurer_id"]) == (ident("plan", "two"), 45000, ident("insurer", "Aetna"))
    raised = by_name["Aetna", "commercial"]
    assert (raised["pct_of_medicare"], raised["gap_cents"]) == (lead["pct"], lead["gain_cents"])
    assert [(k, p["gap_cents"]) for k, p in by_name.items()] == [
        (("Aetna", "commercial"), 135000), (("Cigna", "commercial"), 75000), (("Aetna", "medicare_advantage"), 62500)]
    # whatever is shown: the government's prices have no gain to begin with
    assert read.list_answer(store.conn, show="government")["lead"] == lead


def test_small_plans_lead_only_where_an_insurer_has_no_other(store):
    m = Map(store.conn)
    m.cell(m.plan("a fold", "Humana", fold="list", folded=3), price=5000)
    lead = read.list_answer(store.conn)["lead"]
    assert (lead["name"], lead["plans_n"], lead["gain_cents"]) == ("a fold", 1, 100000)


def test_the_lead_where_nobody_pays_under_the_comparison(store):
    m = Map(store.conn)
    m.cell(m.plan("high"), price=12000)
    m.cell(m.plan("least above", "Cigna"), price=10400, allowed=1000000)
    m.cell(m.plan("above", "Cigna"), price=10500)
    lead = fits(read.list_answer(store.conn), "ListAnswer")["lead"]
    assert (lead["kind"], lead["insurer"], lead["plans_n"], lead["name"], lead["pct"], lead["gain_cents"], lead["plan_gain_cents"]) == (
        "none", "Cigna", 2, "least above", 1.0409, -43224, -38462)


def test_the_lead_says_how_many_insurers_it_can_say_nothing_of(store):
    """"No insurer pays under Medicare's fee" is untrue beside one that nobody can tell: it says how many there are."""
    m = Map(store.conn)
    unread = {"price": None, "price_from": "none", "price_share": None}
    m.cell(m.plan("high"), price=10400)
    m.cell(m.plan("no price", "Cigna"), **unread)
    m.cell(m.plan("no price either", "Cigna"), **unread)
    m.cell(m.plan("no price in advantage", lob="medicare_advantage", kind="medicare_advantage"), **unread)
    m.cell(m.plan("the state's", "Centene", negotiable="rarely", lob="medicaid_mco", kind="medicaid"), **unread)
    m.item(m.plan("paid nothing, with a short payment open", "Humana"), 900)
    lead = fits(read.list_answer(store.conn), "ListAnswer")["lead"]
    assert (lead["kind"], lead["name"], lead["unread_n"]) == ("none", "high", 2)
    # small plans of several lines of business have no contract of their own: the pages that name insurers leave them out too
    m.cell(m.plan("small of every kind", "Molina", fold="insurer", folded=4, lob=None, kind=None), price=5000)
    assert read.list_answer(store.conn)["lead"] == lead and [p["payer_group"] for p in read.levers(store.conn)["payers"]] == ["Aetna"]


def test_every_figure_says_how_many_prices_are_held_to_the_practices_own_charge(store):
    m = Map(store.conn)
    plan = m.plan("mine")
    m.cell(plan, price=5000, year_charge_cents=20 * 7000)                       # held to 70.00: 40,000 more
    m.cell(plan, "99214", price=8000)                                           # charged more than Medicare's fee: 25,000 more
    m.cell(plan, "17000", price=9500, year_charge_cents=20 * 10500)             # 5,263 more; at 110 percent held to 105.00
    unread = m.plan("unread")       # one price of it is held too, and no figure of it is shown: most of its money has no price
    m.cell(unread, "17110", price=5000, year_charge_cents=20 * 7000)
    m.cell(unread, "17111", price=5000, price_share=0.5, price_from="few", allowed=400000)
    body = fits(read.list_answer(store.conn), "ListAnswer")
    row, = body["insurers"]
    assert {p["name"]: (p["pct"] is None, p["at_charge_n"]) for p in row["plans"]} == {"mine": (False, 1), "unread": (True, 0)}
    assert (row["at_charge_n"], body["together"]["at_charge_n"], body["lead"]["at_charge_n"]) == (1, 1, 1)
    at_110 = read.list_answer(store.conn, pct=110)
    assert (at_110["together"]["at_charge_n"], at_110["lead"]["gain_cents"]) == (2, 40000 + 37500 + 10526)
    part, = fits(read.sheet_answer(store.conn, plan=plan), "SheetAnswer")["parts"]
    assert part["own"]["at"] == [{"pct": 1.0, "gain_cents": 70263, "at_charge_n": 1}, {"pct": 1.1, "gain_cents": 88026, "at_charge_n": 2},
                                 {"pct": 1.2, "gain_cents": 100526, "at_charge_n": 2}]


@pytest.mark.parametrize("against", ["others", "plan"])
def test_the_own_charge_holds_every_comparison(store, against):
    """Against the other insurers' middle, or one plan's price, as against Medicare's fee: nobody pays more than it is charged."""
    m = Map(store.conn)
    plan = m.plan("mine")
    m.cell(plan, price=5000, year_charge_cents=20 * 7000)
    for insurer in ("Cigna", "Humana", "Molina"):
        m.cell(m.plan(insurer, insurer), price=9000)
    base = {"against": against} | ({"other": ident("plan", "Cigna")} if against == "plan" else {})
    body = plan_of(store.conn, plan, **base)
    assert [body["rows"][0][k] for k in ("against_cents", "at_charge", "gain_cents")] == [7000, True, 40000]
    assert (body["plan"]["pct"], body["plan"]["at_charge_n"]) == (round(5 / 7, 4), 1)


def test_a_plan_that_pays_less_leads_where_its_insurers_other_plans_hide_it(store):
    """Each insurer's plans together pay more than Medicare's fee, and one plan alone pays less. That plan is where to start: "nobody
    pays under it" would stand right above that plan's own row. A plan with a name comes before a fold of small ones."""
    m = Map(store.conn)
    m.cell(m.plan("high"), price=12000, allowed=900000)
    m.cell(m.plan("low"), price=8000)                                           # 25,000 more at the fee
    m.cell(m.plan("small", fold="list", folded=3), price=5000, allowed=50000)   # 50,000
    m.cell(m.plan("above", "Cigna"), price=10500)
    body = fits(read.list_answer(store.conn), "ListAnswer")
    lead = body["lead"]
    assert [i["gain_cents"] for i in body["insurers"]] == [-75000, -4762]
    assert (lead["kind"], lead["name"], lead["plans_n"], lead["pct"], lead["gain_cents"], lead["insurer_part_cents"], lead["plan_gain_cents"]) == (
        "below", "low", 1, 0.8, 25000, 20000, 25000)
    # of two such plans, the one where the most money is
    m.cell(m.plan("lower", "Cigna"), price=9900, allowed=297000)                # 3,000 more at the fee
    assert read.list_answer(store.conn)["lead"]["name"] == "low"
    # with no plan that has a name under it, the small ones are what is left to say
    store.conn.execute("DELETE FROM imap_cells WHERE plan_id IN (?, ?)", (ident("plan", "low"), ident("plan", "lower")))
    assert read.list_answer(store.conn)["lead"]["name"] == "small"


def test_a_store_with_nothing_in_the_months(store):
    m = Map(store.conn, months=None, price_year=None)
    body = fits(read.list_answer(store.conn), "ListAnswer")
    assert (body["lead"], body["insurers"], body["months"]) == (None, [], None)
    assert (body["together"]["year_allowed_cents"], body["together"]["share"], body["together"]["gain_cents"]) == (0, 0.0, None)
    plan = m.plan("quiet")
    row = plan_of(store.conn, plan)["plan"]
    assert (row["share"], row["pct"], row["compared_share"], row["note"]) == (0.0, None, None, None)
    assert [q["name"] for q in read.list_answer(store.conn)["quiet"]] == ["quiet"]
    assert fits(read.who_answer(store.conn, plan, "99213"), "WhoAnswer")["year"] == "2026"
    assert fits(read.code_answer(store.conn, "99213"), "CodeAnswer")["rows"] == []


@pytest.mark.parametrize("state, open_n, open_cents, waiting_n", [("work_now", 1, 900, 0), ("waiting", 0, 0, 1), ("done", 0, 0, 0)])
def test_a_short_payment_on_a_plan_with_no_money_in_the_months_is_counted(store, state, open_n, open_cents, waiting_n):
    """All plans together are the Worklist's count, so a plan stands with its insurer while something is open on it, whatever it paid
    in the months: among the quiet plans, which have no counts, its short payment would be in no figure of the page."""
    m = Map(store.conn)
    m.cell(m.plan("paid"), price=None, price_from="none")
    m.item(m.plan("quiet", last_month="2025-03"), 900, work_state=state)
    body = fits(read.list_answer(store.conn), "ListAnswer")
    row, = body["insurers"]
    assert [body["together"][k] for k in ("open_n", "open_cents", "waiting_n")] == [open_n, open_cents, waiting_n]
    listed, quiet = [p["name"] for p in row["plans"]], [q["name"] for q in body["quiet"]]
    assert (listed, quiet) == ((["paid"], ["quiet"]) if state == "done" else (["paid", "quiet"], []))
    assert row["note"] == im.NOTES["few"]       # (the reason is the paying plans': the other one has no money to give one for)


def test_lines_whose_remittance_is_missing_are_in_no_plan_too_small_to_name(store):
    m = Map(store.conn)
    m.use(im.NO_PLAN, "orphan", lines=7, paid=700)
    m.use(im.NO_PLAN, "full", lines=3, allowed=500, paid=400)
    got = fits(read.list_answer(store.conn), "ListAnswer")["accounting"]
    assert (got["lines"], got["paid_cents"], got["small_lines"], got["small_paid_cents"]) == (10, 1100, 3, 400)


# ------------------------------------------------------------------------------------------------------------------ folds and price lists
def test_a_fold_across_lines_of_business_has_no_other_insurers_and_is_none(store):
    """Its kind is null, and two nulls are not one kind."""
    m = Map(store.conn)
    for i, insurer in enumerate(("Aetna", "Cigna", "Humana", "Anthem")):
        m.cell(m.plan(f"Small plans of {insurer}", insurer, fold="insurer", folded=2, lob=None, kind=None, list_id=None), price=8000 + i)
    for p in list(m.of):
        row = rows_of(plan_of(store.conn, p, against="others"))
        assert (row["others_cents"], row["others_n"], row["against_cents"]) == (None, 0, None)


def test_a_fold_across_price_lists_has_a_row_of_its_own(store):
    m = Map(store.conn)
    for name in ("Small insurers", "Small plans of Cigna"):
        m.cell(m.plan(name, name, fold="insurer", folded=2, lob=None, kind=None, list_id=None), price_from="few", list_cents=None)
    rows = fits(read.code_answer(store.conn, "99213"), "CodeAnswer")["rows"]
    assert [(r["name"], r["list_id"], r["units"], len(r["plans"])) for r in rows] == [("Small insurers", None, 20, 1),
                                                                                    ("Small plans of Cigna", None, 20, 1)]
    body = plan_of(store.conn, ident("plan", "Small insurers"))
    assert (body["shares_with"], body["questions"], body["cut"], body["plan"]["list_name"]) == ([], [], None, None)


def test_plans_on_one_list_take_the_lists_price_for_their_type_of_clinician(store):
    """The list's record holds the physicians' price, with the PAs' beside it; and one record a part and place."""
    m = Map(store.conn)
    one, two = m.plan("one", on="Aetna"), m.plan("two", on="Aetna")
    for plan, price in ((one, 6700), (two, 6900)):
        m.cell(plan, price=price, price_from="few", price_lines=6, list_cents=None, clinician="pa_np", part="TC")
        m.cell(plan, "99214", price=None, price_from="none", price_lines=2, price_year=None, price_share=None, list_cents=None, fee=None)
    for other in ({"year": "2025"}, {"code": "99212"}, {"part": ""}, {"place": "center"}):
        m.list_price(one, 5000, **{"part": "TC", "pa_np_cents": 5000} | other)
    m.list_price(one, 8000, pa_np_cents=6800, lines=12, share=0.5, part="TC")
    row, = fits(read.code_answer(store.conn, "99213"), "CodeAnswer")["rows"]
    assert [row[k] for k in ("name", "price_cents", "price_from", "price_lines", "price_share", "units")] == ["Aetna", 6800, "few", 12, 0.5, 40]
    row, = fits(read.code_answer(store.conn, "99214"), "CodeAnswer")["rows"]
    assert (row["price_from"], row["price_lines"], [p["name"] for p in row["plans"]]) == ("none", 4, ["one", "two"])
    store.conn.execute("UPDATE imap_list_prices SET pa_np_cents = NULL")         # no price of the list's for a PA: the larger plan's own
    row, = fits(read.code_answer(store.conn, "99213"), "CodeAnswer")["rows"]
    assert (row["price_cents"], row["price_lines"], row["units"], row["allowed_cents"]) == (6700, 6, 40, 200000)


def test_plans_at_their_lists_price_changed_as_the_list_did(store):
    """Each plan's own price is within 1 percent of the list's, so they are one row, at the list's prices of both years."""
    m = Map(store.conn)
    for name, price, last in (("one", 8000, 7000), ("two", 8080, 7100)):
        m.cell(m.plan(name, on="Aetna"), price=price, list_cents=8000, last_cents=last, last_list_cents=7500)
    m.cell(m.plan("three", on="Aetna"), price=8081, list_cents=8000, last_cents=7000, last_list_cents=7500)      # a cent more: its own
    m.list_price(ident("plan", "one"), 8000)
    rows = fits(read.code_answer(store.conn, "99213"), "CodeAnswer")["rows"]
    assert [(r["name"], len(r["plans"]), r["price_cents"], r["price_from"], r["last_cents"], r["change"]) for r in rows] == [
        ("Aetna", 2, 8000, "list", 7500, 0.0667), ("three", 1, 8081, "plan", 7000, 0.1544)]


def test_medicares_fee_for_a_code_is_the_places_own(store):
    m = Map(store.conn)
    for i, state in enumerate(("KY", "IN", "KY", None)):
        m.put("imap_offices", office_id=i, name=f"Office {i}", state=state)
    fees = {place: {f["state"]: f["cents"] for f in fits(read.code_answer(store.conn, "17110", place=place), "CodeAnswer")["medicare"]}
            for place in im.PLACES}
    assert list(fees["office"]) == list(fees["facility"]) == ["IN", "KY"] and fees["center"] == {}
    assert all(fees["facility"][s] == world.medicare_amount("2026", s, "17110", facility=True) < fees["office"][s] for s in ("IN", "KY"))
    pa = {f["state"]: f["cents"] for f in read.code_answer(store.conn, "17110", clinician="pa_np")["medicare"]}
    assert pa == {s: im.rounded(85 * cents, 100) for s, cents in fees["office"].items()}


# ----------------------------------------------------------------------------------------------- the short payments, live from findings
def _open(conn, plan: str) -> tuple:
    row = plan_of(conn, plan)["plan"]
    return row["open_n"], row["open_cents"], row["waiting_n"]


def test_a_fee_that_wants_an_offices_state_is_told_from_one_nobody_publishes(store):
    """Medicare's fee is a state's, which only Medicare's own payments show here. The one beside a code is of the year of the prices."""
    m = Map(store.conn)
    got = fits(read.code_answer(store.conn, "99213"), "CodeAnswer")
    assert (got["medicare"], got["no_state"]) == ([], True)
    m.put("imap_offices", office_id=1, name="Elm Street", state=None)
    assert read.code_answer(store.conn, "99213")["no_state"]
    m.put("imap_offices", office_id=2, name="Oak Street", state="KY")
    got = read.code_answer(store.conn, "99213")
    assert (got["medicare"], got["no_state"]) == ([{"state": "KY", "cents": 8952}], False)
    assert [read.code_answer(store.conn, "ZZZ99")[k] for k in ("medicare", "no_state")] == [[], False]
    _meta(store.conn, im.INFO_KEY, world.info() | {"price_year": "2025"})
    assert read.code_answer(store.conn, "99213")["medicare"] == [{"state": "KY", "cents": 8330}]


def test_a_plan_whose_only_payment_is_dated_ahead_is_quiet_and_first(store):
    """A remittance dated next month: the plan has paid nothing yet, and no month to say. (The whole page stopped there.)"""
    m = Map(store.conn)
    for name, last in (("a", "2025-06"), ("b", None), ("c", "2025-09")):
        m.plan(name, last_month=last)
    assert [(q["name"], q["last_month"]) for q in fits(read.list_answer(store.conn), "ListAnswer")["quiet"]] == [
        ("b", None), ("c", "2025-09"), ("a", "2025-06")]


def test_a_short_payment_is_counted_as_the_lists_count_it_now(store):
    """A person's press counts at once: their status, or their report that it was listed by mistake. (tests/test_insurers_api.py holds
    the counts to the Worklist's own.)"""
    m = Map(store.conn)
    plan, other = m.plan("mine"), m.plan("other", "Cigna")
    ids = [m.item(plan, short) for short in (500, 400, 300, 200)]
    m.item(other, 900)
    m.item(None, 7000, signal="CONTRACT_RATE_GAP", on=m.of[plan]["list_id"])
    store.conn.commit()
    assert (_open(store.conn, plan), _open(store.conn, other)) == ((4, 1400, 0), (1, 900, 0))
    body = plan_of(store.conn, plan)
    assert [i["cents"] for i in body["items"]] == [500, 400, 300, 200] and [i["cents"] for i in body["questions"]] == [7000]
    for finding, status, want in ((ids[0], "appealed", (3, 900, 1)), (ids[1], "dismissed", (2, 500, 1)), (ids[2], "resolved", (1, 200, 1))):
        actions.apply(store.conn, {"kind": "status", "finding_id": finding, "status": status, "actor": "biller", "at": "2026-12-11T16:00:00+00:00"})
        assert _open(store.conn, plan) == want, status
    assert [i["state"] for i in plan_of(store.conn, plan)["items"]] == ["work_now", "waiting"]
    # a report says itself what the item is, whatever its status would (a resolved item is done)
    m.put("item_reports", report_id="r1", finding_id=ids[0], reported_at="2026-12-11T17:00:00+00:00", reason="paid", state="waiting",
          follow_up_on="2027-01-10")
    store.conn.execute("UPDATE findings SET status = 'resolved', status_changed_at = '2026-12-11T17:00:00+00:00' WHERE finding_id = ?", (ids[0],))
    assert _open(store.conn, plan) == (1, 200, 1)
    store.conn.execute("UPDATE item_reports SET follow_up_on = ?", (world.TODAY,))       # its day to follow up has come
    assert _open(store.conn, plan) == (2, 700, 0)
    # the next run decides again, and what it stored is what counts; an item its rules no longer find is on no list
    store.conn.execute("UPDATE detection_runs SET started_at = '2026-12-11T18:00:00+00:00'")
    assert _open(store.conn, plan) == (4, 1400, 0)
    store.conn.execute("UPDATE findings SET stale = 1 WHERE finding_id = ?", (ids[3],))
    store.conn.execute("UPDATE findings SET work_state = 'expired' WHERE finding_id = ?", (ids[2],))
    store.conn.execute("UPDATE findings SET work_state = NULL, status = 'appealed' WHERE finding_id = ?", (ids[1],))     # (saved before states)
    assert _open(store.conn, plan) == (1, 500, 1)


def test_an_item_is_due_on_the_day_the_worklist_says(store):
    m = Map(store.conn)
    plan = m.plan("mine")
    m.item(plan, 500, appeal_deadline="2026-12-01", legal_deadline="2026-12-20")       # past our own date, inside the payer's
    m.item(plan, 400, appeal_deadline="2026-12-01", closes_on="2026-12-15")
    m.item(plan, 300, appeal_deadline="2026-12-01")
    m.item(plan, 200, appeal_deadline=None)
    assert [(i["due"], i["days_left"]) for i in plan_of(store.conn, plan)["items"]] == [("2026-12-20", 8), ("2026-12-15", 3), ("2026-12-01", -11),
                                                                                       (None, None)]


def test_an_item_open_only_past_a_guessed_limit_names_no_day(store):
    """The year such an item stays open is ours, not the payer's (remitwatch.usual_limit): the map says now, as the Worklist does. One under
    a later window of the payer's own keeps that window's day."""
    m = Map(store.conn)
    plan = m.plan("mine")
    m.item(plan, 500, appeal_deadline="2026-12-01", closes_on="2027-06-01", late_kind="appeal")
    m.item(plan, 400, appeal_deadline="2026-12-01", closes_on="2026-12-15", late_kind="corrected", late_until="2026-12-15")
    m.item(plan, 300, appeal_deadline="2026-12-20")
    assert [(i["due"], i["days_left"], i["past_usual"]) for i in plan_of(store.conn, plan)["items"]] == [
        (None, None, True), ("2026-12-15", 3, False), ("2026-12-20", 8, False)]


def test_an_open_rate_cut_alert_is_shown_with_its_payers_plans(store):
    from remitwatch import alerts
    m = Map(store.conn)
    plan, other = m.plan("mine"), m.plan("other", "Cigna")
    assert plan_of(store.conn, plan)["cut"] is None            # (no alert was ever raised: there is no table)
    store.conn.executescript(alerts.ALERTS_DDL)
    for alert, status, kind, seen in (("a1", "cleared", "RATE_CUT", "2026-12-11"), ("a2", "acknowledged", "RATE_CUT", "2026-12-09"),
                                      ("a3", "new", "RAMP", "2026-12-11"), ("a4", "new", "RATE_CUT", "2026-12-08")):
        m.put("alerts", alert_id=alert, kind=kind, title=f"Alert {alert}", status=status, payer_group="Aetna", last_seen=seen)
    assert plan_of(store.conn, plan)["cut"] == {"alert_id": "a2", "title": "Alert a2"} and plan_of(store.conn, other)["cut"] is None


# --------------------------------------------------------------------------------------------------- the clinicians, and the lines
def test_why_a_payment_under_the_price_is_no_item(store):
    """The item open for one of the lines, its own or a review's that lists them; else what closed the items of every one of them."""
    m = Map(store.conn)
    plan = m.plan("mine")
    cell = m.cell(plan)
    paid = {"a": (6000, 6000, 8000), "b": (6000, 6000), "c": (6000, 6000), "d": (6000, 6000), "e": (6000, 6000, 5000), "f": (7000, 6000),
            "g": (8000, 8000, 6000), "h": (7950, 7950), "i": (8000, 8000)}
    for who, amounts in paid.items():
        for n, cents in enumerate(amounts):
            m.line(cell, f"{who}{n}", cents, npi=who)
    review = m.item(plan, 4000, signal="PROVIDER_RATE_GAP", evidence=json.dumps({"line_keys": ["a0", "a1"]}))
    other, third = m.item(plan, 3000, "e2"), m.item(plan, 2000, "g2")
    for key in ("b0", "b1", "c0", "d0", "e0", "e1", "h0", "h1", "i0", "i1"):
        m.item(plan, 1000, key, work_state="expired", state_basis="The last window closed" if key != "d0" else "Another reason")
    m.item(plan, 999, "d1", status="dismissed", work_state="accepted", state_basis="A person let it go")
    cells = {r["who"]: r["cells"][0] for r in fits(read.who_answer(store.conn, plan, "99213"), "WhoAnswer")["rows"]}
    # (nothing tells what type of clinician these are, so no price is theirs and nothing is under it)
    assert {c["under_cents"] for c in cells.values()} == {None} and cells["a"]["finding_id"] == review
    for who in cells:
        m.put("provider_roster", provider_id=who, name=who, kind="person", tier="physician")
    cells = {r["who"]: r["cells"][0] for r in fits(read.who_answer(store.conn, plan, "99213"), "WhoAnswer")["rows"]}
    assert {who: (c["per_cents"], c["under_cents"], c["finding_id"], c["why"]) for who, c in cells.items()} == {
        "a": (6000, 2000, review, None), "b": (6000, 2000, None, "The last window closed"),
        "c": (6000, 2000, None, None),          # one of its two lines never had an item: detection says nothing of it
        "d": (6000, 2000, None, None),          # closed for two reasons
        "e": (6000, 2000, other, None),         # an item is open for another of its lines
        "f": (7000, 1000, None, None),          # of two amounts as common, the higher
        "g": (8000, None, third, None),         # paid the price, but for one line with an item
        "h": (7950, None, None, None),          # 50 cents is no short payment
        "i": (8000, None, None, None)}          # paid the price: there is nothing to say why


def test_a_clinicians_lines_are_held_to_the_price_of_their_own_days(store):
    """$70.00 until March, $75.00 until June, $80.00 since. Each clinician is shown the payments since the last change he has any after, held to
    what was paid then."""
    m = Map(store.conn)
    plan = m.plan("mine")
    cell = m.cell(plan, moved_month="2026-07", moved_from_cents=7500)
    for month, before, now in (("2026-07", 7500, 8000), ("2026-04", 7000, 7500)):           # (in no order of their own)
        m.put("imap_moves", cell_id=cell, month=month, inside=1, day=month + "-06", before_cents=before, now_cents=now, lines_before=9, lines_now=9, year_cents=0)
    paid = {"a": [("02-03", 7000), ("04-06", 7500), ("07-06", 8000)],           # paid the price all the way
            "b": [("02-03", 7000), ("04-05", 7000)],                            # last seen on the day before it first moved
            "c": [("02-03", 7000), ("04-06", 7500), ("07-05", 7500)],
            "d": [("02-03", 7000), ("06-30", 7000)],                            # paid the first price when it was $75.00
            "e": [("02-03", 6000), ("03-03", 6000)],                            # and under each price there was
            "f": [("06-30", 7500), ("08-03", 7500)]}
    for who, lines in paid.items():
        m.put("provider_roster", provider_id=who, name=who, kind="person", tier="physician")
        for n, (day, cents) in enumerate(lines):
            m.line(cell, f"{who}{n}", cents, npi=who, served="2026-" + day)
    store.conn.execute("UPDATE imap_lines SET day = (SELECT service_date FROM lines WHERE lines.line_key = imap_lines.line_key)")
    d = fits(read.who_answer(store.conn, plan, "99213"), "WhoAnswer")
    assert d["moved_month"] == "2026-07" and {r["who"]: tuple(r["cells"][0][k] for k in ("per_cents", "lines", "all_lines", "price_cents", "until", "under_cents"))
                                              for r in d["rows"]} == {
        "a": (8000, 1, 3, 8000, None, None), "b": (7000, 2, 2, 7000, "2026-04", None), "c": (7500, 2, 3, 7500, "2026-07", None),
        "d": (7000, 1, 2, 7500, "2026-07", 500), "e": (6000, 2, 2, 7000, "2026-04", 1000), "f": (7500, 1, 2, 8000, None, 500)}


def test_a_second_procedure_at_half_is_not_what_a_clinician_is_paid(store):
    """A biopsy at $100.00. Done beside another procedure of the day, insurers pay about half of it: that is not under the price, and says nothing
    of what a clinician is paid where he did others. Half of it on a day he did nothing else is."""
    m = Map(store.conn)
    plan = m.plan("mine")
    cell = m.cell(plan, "11102", price=10000)
    paid = {"a": [(10000, 0), (5000, 1), (5000, 1), (4500, 1)], "b": [(5000, 1), (5000, 1), (4500, 1)], "c": [(4500, 0), (4500, 0), (10000, 1)],
            "d": [(7000, 1), (7000, 1), (5000, 1)]}
    for who, lines in paid.items():
        m.put("provider_roster", provider_id=who, name=who, kind="person", tier="physician")
        for n, (cents, beside) in enumerate(lines):
            m.line(cell, f"{who}{n}", cents, npi=who)
            store.conn.execute("UPDATE imap_lines SET beside = ? WHERE line_key = ?", (beside, f"{who}{n}"))

    def cells(code: str) -> dict:
        rows = fits(read.who_answer(store.conn, plan, code), "WhoAnswer")["rows"]
        return {r["who"]: tuple(r["cells"][0][k] for k in ("per_cents", "lines", "all_lines", "price_cents", "under_cents")) for r in rows}
    assert cells("11102") == {"a": (10000, 1, 4, 10000, None), "b": (5000, 2, 3, 10000, None), "c": (4500, 2, 3, 10000, 5500), "d": (7000, 2, 3, 10000, 3000)}
    # a visit is never cut so: half of its price is what it is
    store.conn.execute("UPDATE imap_cells SET code = '99213'")
    assert cells("99213")["a"] == (5000, 2, 4, 10000, 5000)


def test_each_type_of_clinician_has_the_price_of_the_year_asked(store):
    m = Map(store.conn)
    plan = m.plan("mine")
    doctor, assistant = m.cell(plan, last_cents=7700), m.cell(plan, price=6500, price_year="2025", last_cents=6400, clinician="pa_np")
    for year in ("2025", "2026"):
        m.line(doctor, f"d{year}", 8000, year=year)
        m.line(assistant, f"a{year}", 6500, year=year)
    asked = {year: fits(read.who_answer(store.conn, plan, "99213", year=year), "WhoAnswer") for year in (None, "2026", "2025", "2024", "2020")}
    assert asked[None] == asked["2026"] and asked[None]["years"] == ["2026", "2025"]
    assert {y: (a["prices"]["physician"], a["prices"]["pa_np"]) for y, a in asked.items()} == {
        None: (8000, None), "2026": (8000, None), "2025": (7700, 6500), "2024": (None, 6400), "2020": (None, None)}


def test_the_lines_behind_a_price_as_the_remittance_has_them(store):
    m = Map(store.conn)
    plan = m.plan("mine")
    cell = m.cell(plan)
    m.put("imap_offices", office_id=1, name="Office A", state="KY")
    m.put("imap_offices", office_id=2, name="Office A", state="IN")          # one name, two numbers: one office to the page
    m.line(cell, "1", 8000, "2026-03-04", office=1)
    m.line(cell, "2", 8000, "2026-03-05", office=2, paid_units=None)          # the units left empty: one, as detection counts them
    m.line(cell, "3", 7500, "2026-03-06", paid_units=2, allowed_cents=15001, charge_cents=32000)
    m.line(cell, "4", 8000, None)                                             # the claim's day, not the line's: no date to show
    m.line(cell, "5", 8000, "2026-03-07", allowed_cents=6400, paid_cents=6400)         # the payer gives what it paid as allowed
    m.line(cell, "6", 8000, here=False)                                       # moved out by the archive
    m.line(cell, "7", 8000, "2026-03-08", paid_units=None, allowed_cents=16000)         # billed as two, and paid as two
    for group, cents in (("CO", 8000), ("PR", 1000), ("PR", 600)):
        m.put("adjustments", line_key="5", group_code=group, amount_cents=cents)
    body = fits(read.lines_answer(store.conn, plan, "99213"), "LinesAnswer")
    assert (body["lines"], body["archived"], body["pages"]) == (7, 1, 1)
    assert [(r["service_date"], r["units"], r["allowed_cents"], r["patient_cents"], r["per_cents"]) for r in body["rows"]] == [
        ("2026-03-08", 2, 16000, 0, 8000), ("2026-03-07", 1, 8000, 1600, 8000), ("2026-03-06", 2, 15001, 0, 7500), ("2026-03-05", 1, 8000, 0, 8000),
        ("2026-03-04", 1, 8000, 0, 8000), (None, 1, 8000, 0, 8000)]
    assert body["rows"][4]["bill"] == "AB1200001"
    who = fits(read.who_answer(store.conn, plan, "99213"), "WhoAnswer")
    assert (who["offices"], [c["all_lines"] for c in who["rows"][0]["cells"]]) == (["Office A", ""], [2, 5])
    assert read.lines_answer(store.conn, plan, "99213", office="Office A")["lines"] == 2
    assert read.lines_answer(store.conn, plan, "99213", office="")["lines"] == 5


def test_the_archive_can_hold_every_line_of_an_amount(store):
    m = Map(store.conn)
    plan = m.plan("mine")
    cell = m.cell(plan, price=None, price_from="differ", price_share=None)
    for i in range(130):
        m.line(cell, str(i), 8000 + 100 * (i % 10), here=False)
    row = rows_of(plan_of(store.conn, plan))
    assert (row["amounts"]["n"], len(row["amounts"]["rows"])) == (10, im.AMOUNTS_MAX)
    assert row["amounts"]["rows"][0] == {"per_cents": 8900, "lines": 13, "from": "2026-01", "to": "2026-12"}
    body = fits(read.lines_answer(store.conn, plan, "99213"), "LinesAnswer")
    assert (body["lines"], body["archived"], body["pages"], body["rows"]) == (130, 130, 1, [])


def test_a_page_of_lines_never_shows_one_twice(store):
    m = Map(store.conn)
    plan = m.plan("mine")
    cell = m.cell(plan)
    for i in range(205):            # one day, and one bill for every five lines
        m.line(cell, f"{i:03d}", 8000, patient_control_number=f"AB12{i // 5:05d}C017")
    pages = [fits(read.lines_answer(store.conn, plan, "99213", page=n), "LinesAnswer") for n in (1, 2, 3, 4)]
    assert [(p["pages"], len(p["rows"])) for p in pages] == [(3, 100), (3, 100), (3, 5), (3, 0)]
    bills = [r["bill"] for p in pages for r in p["rows"]]
    assert bills == sorted(bills) and len(set(bills)) == 41


@pytest.mark.parametrize("wrong", [{"who": "1999999999"}, {"office": "Office Z"}, {"who": ""}])
def test_a_clinician_or_office_the_practice_has_not_is_no_choice(store, wrong):
    world.write_rows(store.conn)
    with pytest.raises(read.NoChoice) as raised:
        read.lines_answer(store.conn, world.MAPLE, "99213", **wrong)
    assert str(raised.value) == ""          # never what was asked: an exception's words reach a log
    # one the practice has, with no line here, is an empty list
    assert read.lines_answer(store.conn, world.plan_id("ky"), "99214", who="1000000011", office="Office B")["rows"] == []


def test_a_plan_that_is_not_there_is_said_without_its_id(store):
    world.write_rows(store.conn)
    for call in (lambda: read.plan_answer(store.conn, "0" * 12), lambda: read.list_answer(store.conn, against="plan", other="0" * 12),
                 lambda: read.who_answer(store.conn, "0" * 12, "99213"), lambda: read.lines_answer(store.conn, "0" * 12, "99213"),
                 lambda: read.sheet_answer(store.conn, plan="0" * 12), lambda: read.sheet_answer(store.conn, insurer="0" * 12),
                 lambda: read.sheet_answer(store.conn, plan=world.MAPLE, insurer=world.insurer_id("cigna"))):
        with pytest.raises(read.NotOnFile) as raised:
            call()
        assert str(raised.value) == ""


# --------------------------------------------------------------------------------------------------------------- the meeting sheet
def test_the_sheet_names_no_other_insurer_no_clinician_and_no_label(store, monkeypatch):
    m = Map(store.conn)
    plain = m.plan("Aetna commercial PPO", on="Aetna, group #a1b2c3")
    coded = m.plan("Aetna commercial PPO (plan #d4e5f6)", on="Aetna, group #a1b2c3", short_name="Aetna commercial")
    m.conn.execute("UPDATE imap_lists SET base = 'Aetna'")
    m.cell(plain, list_cents=8000)
    m.cell(coded, price=7000, list_cents=8000, allowed=70000)            # its own payments say another price than the list's
    m.cell(coded, "99214", price=6100, few_patients=1)
    m.cell(coded, "17000", price=6200, price_from="few")
    for insurer, price in (("Cigna", 9111), ("Humana", 9222), ("Anthem", 9333)):
        m.cell(m.plan(insurer, insurer), price=price)
    m.line(1, "1", 8000, npi="1000000011")
    m.put("provider_roster", provider_id="1000000011", name="Someone, Doctor", kind="person", tier="physician")
    monkeypatch.setitem(appeals.PRACTICE, "name", "Invented Skin Clinic")
    body = fits(read.sheet_answer(store.conn, insurer=ident("insurer", "Aetna")), "SheetAnswer")
    part, = body["parts"]
    assert (body["title"], body["practice"], body["patients"], part["list_name"], part["plans"]) == (
        "Aetna", "Invented Skin Clinic", None, "Aetna", ["Aetna commercial", "Aetna commercial PPO"])      # (a person can be on both)
    assert [(r["code"], r["plan"], r["price_cents"]) for r in part["hand"]["rows"]] == [("99213", None, 8000), ("99213", "Aetna commercial", 7000)]
    text = json.dumps(body)
    assert not [w for w in ("#", "Someone", "1000000011", "Cigna", "Humana", "Anthem", "9111", "9333", "6100", "6200") if w in text]
    assert "9222" not in json.dumps(part["hand"]) and part["own"]["top"][0]["others_cents"] == 9222     # the middle one, on the practice's half
    alone = fits(read.sheet_answer(store.conn, plan=coded), "SheetAnswer")
    assert (alone["title"], alone["parts"][0]["hand"]["rows"][0]["plan"]) == ("Aetna commercial", None) and "#" not in json.dumps(alone)
    assert alone["patients"] == 40


def test_the_sheet_says_whose_figure_medicares_is(store):
    """Where no published fee is on file (the reading part of a slide), what Medicare paid the practice stands in its place. The insurer
    can look a published fee up, so the paper has to say which of the two each row has."""
    m = Map(store.conn)
    plan = m.plan("mine")
    m.cell(plan)
    m.cell(plan, "88305", part="26", clinician="any", price=3000, fee=3600, allowed=50000, medicare_from="paid")
    part, = fits(read.sheet_answer(store.conn, plan=plan), "SheetAnswer")["parts"]
    assert [(r["code"], r["medicare_cents"], r["medicare_from"]) for r in part["hand"]["rows"]] == [("99213", 10000, "published"), ("88305", 3600, "paid")]


def test_the_sheet_starts_with_the_ten_rows_worth_the_most(store):
    m = Map(store.conn)
    plan, codes = m.plan("mine"), [f"110{i}" for i in range(42, 54)]
    for i, code in enumerate(codes):
        m.cell(plan, code, price=8000 - 100 * i)
    part, = fits(read.sheet_answer(store.conn, plan=plan), "SheetAnswer")["parts"]
    assert [r["code"] for r in part["own"]["top"]] == codes[:1:-1] and len(part["hand"]["rows"]) == 12


def test_the_sheets_three_figures_are_of_the_codes_it_lists(store):
    """Also of a plan with no percent of its own, since under half of its money can be compared; and never of a price left off it."""
    m = Map(store.conn)
    plan = m.plan("mine")
    m.cell(plan)                                                                # 25,000 more at the fee
    m.cell(plan, "99214", price=5000, few_patients=1)                           # not to be printed
    m.cell(plan, "17000", price=None, price_from="none", allowed=900000)
    assert plan_of(store.conn, plan)["plan"]["pct"] is None
    part, = fits(read.sheet_answer(store.conn, plan=plan), "SheetAnswer")["parts"]
    assert [r["gain_cents"] for r in part["own"]["top"]] == [25000]
    assert [a["gain_cents"] for a in part["own"]["at"]] == [25000, 37500, 50000]


def test_a_sheet_of_a_price_the_practice_cannot_ask_for_has_no_gain(store):
    m = Map(store.conn)
    plan = m.plan("Medicare", "Medicare", negotiable="no", lob="medicare", kind="medicare")
    m.cell(plan, price=9000)
    own = fits(read.sheet_answer(store.conn, plan=plan), "SheetAnswer")["parts"][0]["own"]
    assert (own["top"], own["above"], [a["gain_cents"] for a in own["at"]]) == ([], [], [None, None, None])


# ------------------------------------------------------------------------------------------------------ whether the map is there
def _run(conn, at: str, name: str = "run-2") -> None:
    conn.execute("INSERT INTO detection_runs (run_id, started_at, finished_at) VALUES (?, ?, ?)", (name, at, at))


def _meta(conn, key: str, value: dict) -> None:
    conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (key, json.dumps(value)))


PUT_OFF = "that run made no map, as a run short of time or memory does."


def test_why_the_newer_analysis_is_not_in_the_map(store, monkeypatch):
    """It stopped, it put the map off, or it is not finished yet: the map is the last step of a run that saved its findings before."""
    from remitwatch.pipeline import LOCK_KEY
    Map(store.conn)
    at = "2026-12-12T15:00:00+00:00"
    _run(store.conn, at)

    def why() -> str:
        return read.head(store.conn)["message"].partition("is not in them: ")[2]
    assert why() == PUT_OFF
    _meta(store.conn, LOCK_KEY, {"started": "2026-12-12T14:50:00+00:00"})
    assert why() == "that run is not finished yet."
    _meta(store.conn, LOCK_KEY, {"started": "2026-12-12T16:00:00+00:00"})       # another cycle, an hour later
    assert why() == PUT_OFF
    logged = []
    monkeypatch.setattr(read.runlog, "caught", lambda exc, step, **how: logged.append((type(exc).__name__, step)))
    store.conn.execute("UPDATE meta SET value = 'cut sho' WHERE key = ?", (LOCK_KEY,))
    assert why() == PUT_OFF and logged == [("JSONDecodeError", "insurer_map.lock")]
    store.conn.execute("DELETE FROM meta WHERE key = ?", (LOCK_KEY,))
    _meta(store.conn, im.ERROR_KEY, {"version": im.VERSION, "type": "ValueError", "at": "2026-12-12T15:01:00+00:00"})
    assert why() == "the last build stopped (ValueError)."
    _run(store.conn, "2026-12-13T15:00:00+00:00", "run-3")                      # an older build's error says nothing of this run
    assert why() == PUT_OFF


def test_a_first_build_that_stopped_is_said(store):
    im.ensure_schema(store.conn)
    assert read.head(store.conn)["message"] == im.NOT_BUILT         # (nor is there a table of analyses before the first one)
    detect.ensure_schema(store.conn)
    assert read.head(store.conn)["message"] == im.NOT_BUILT
    _meta(store.conn, im.ERROR_KEY, {"version": im.VERSION, "type": "MemoryError", "at": RAN})
    body = fits(read.list_answer(store.conn), "ListAnswer")
    assert body["message"] == im.NOT_BUILT + " The last build stopped (MemoryError)." and body["ready"] is False


def test_a_build_that_works_and_one_that_was_killed(store):
    """The note a build makes when it begins is all a killed one leaves. While the cycle that made the analysis runs, it is at work."""
    from remitwatch.pipeline import LOCK_KEY
    detect.ensure_schema(store.conn)
    im.ensure_schema(store.conn)
    at = "2026-12-12T15:00:00+00:00"
    _run(store.conn, at)
    _meta(store.conn, im.ERROR_KEY, {"version": im.VERSION, "type": im.CUT_OFF, "at": "2026-12-12T15:00:01+00:00"})
    killed = im.NOT_BUILT + " The last build stopped (cut off before its end)."
    assert read.head(store.conn)["message"] == killed
    _meta(store.conn, LOCK_KEY, {"started": "2026-12-12T14:50:00+00:00"})
    assert (read.head(store.conn)["message"], read.head(store.conn)["ready"]) == (im.MAKING, False)
    _meta(store.conn, LOCK_KEY, {"started": "2026-12-12T16:00:00+00:00"})       # the next cycle, which has not analysed yet
    assert read.head(store.conn)["message"] == killed
    # the same over the figures of an earlier map
    _meta(store.conn, im.INFO_KEY, world.info())

    def why() -> str:
        return read.head(store.conn)["message"].partition("is not in them: ")[2]
    assert why() == "the last build stopped (cut off before its end)."
    _meta(store.conn, LOCK_KEY, {"started": "2026-12-12T14:50:00+00:00"})
    assert why() == "that run is not finished yet."


def test_the_serverless_site_names_the_servers(monkeypatch):
    monkeypatch.setenv("REMITWATCH_MODE", "serverless")
    monkeypatch.setenv("REMITWATCH_SERVER_SITE", "https://remit.example")
    assert read.head(None)["message"] == "The insurer map is on the practice's server site (https://remit.example)."
