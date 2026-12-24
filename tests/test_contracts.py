"""The practice's contracts with insurers (remitwatch/contracts.py): how a file of fees is read, whom a contract holds and when, and each
payment of the invented practice (tests/imap_world.py) checked against it. What the check must say is worked out here a second time, line
by line, by plain rules that read none of the code they hold. Everything is invented."""
from __future__ import annotations

import datetime as dt
import html
import io
import json
import logging
import os
import random
import re
import sys
import time
import warnings
import zipfile
from collections import Counter
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from remitwatch import actions, contracts, insurer_map as im, insurer_map_read as read, runtime  # noqa: E402
from remitwatch.insurer_names import CannotSave  # noqa: E402
from remitwatch.mpfs import MPFS_YEARS, medicare_amount  # noqa: E402
from remitwatch.store import Store  # noqa: E402
from tests import imap_world as world  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
AETNA, CIGNA = ("maple", "birch", "cedar"), ("cigna", "cigna_epo", "cigna_pos", "cigna_hmo")      # (the last two are one row of the map: a fold)
CEDAR, MAPLE = world.plan_id("cedar"), world.MAPLE


@pytest.fixture(params=["file", "compact"])
def conn(request, tmp_path, monkeypatch):
    monkeypatch.setattr(runtime, "_utc_now", lambda: dt.datetime.fromisoformat(world.TODAY + "T18:00:00+00:00"))
    st = Store(str(tmp_path / "s.sqlite")) if request.param == "file" else Store(":memory:", compact=True)
    world.write_rows(st.conn)
    yield st.conn
    st.close()


def whom(plan: str, scope: str = "insurer") -> dict:
    p = world.PLANS[plan]
    return {"insurer_id": world.insurer_id(plan), "lob": p.lob, **({"plan_id": world.plan_id(plan)} if scope == "plan" else {"list_id": p.list_id} if scope == "list" else {})}


def fees_of(fees: dict) -> contracts.Reading:
    """A list of fees as a file gives it: {code, or (code, part, place): cents}."""
    fees = {(k, "", "") if isinstance(k, str) else k: cents for k, cents in fees.items()}
    return contracts.Reading("fees.csv", (), None, [], len(fees), len(fees), fees, [])


def give(conn, to: dict, fees: dict | None = None, use: bool = True, **about) -> str:
    """A contract, saved and used as a person does it."""
    about = {"target": to, "kind": "percent" if fees is None else "fees", "name": "A contract", "starts": "2026-01-01"} | about
    one = contracts.save(conn, about, None if fees is None else fees_of(fees), "oda")["contract_id"]
    return contracts.confirm(conn, one, "oda")["contract_id"] if use else one


def one(conn, contract: str) -> dict:
    got = contracts.contract_answer(conn, contract)
    assert world.misfits(got, "ContractAnswer", of=contracts) == []
    return got


def page(conn, plan: str, against: str = "contract") -> dict:
    got = read.plan_answer(conn, world.plan_id(plan), against=against)
    assert world.misfits(got, "PlanAnswer") == []
    return got


def the_list(conn, against: str = "contract") -> dict:
    got = read.list_answer(conn, against=against, show="all")
    assert world.misfits(got, "ListAnswer") == []
    return got


def paid(conn, plan: str, code: str, per: int, day: str, n: int = 1, units: int = 1, charge: int = 90000, part: str = "", place: str = "office",
         clinician: str = "physician", medicare: dict | None = None, office: int | None = None, group: str = "services") -> None:
    """More payments of one way of billing, as the build keeps them: `per` allowed for one unit."""
    way = {"plan_id": world.plan_id(plan), "code": code, "part": part, "place": place, "clinician": clinician}
    got = conn.execute(f"SELECT cell_id FROM imap_cells WHERE {' AND '.join(f'{k} = ?' for k in way)}", list(way.values())).fetchone()
    cell = got[0] if got else conn.execute("SELECT MAX(cell_id) + 1 FROM imap_cells").fetchone()[0]
    if not got:
        world._insert(conn, "imap_cells", [dict.fromkeys(world.tables()["imap_cells"][0]) | way | {
            "cell_id": cell, "group_name": group, "year_lines": n, "year_units": n * units, "year_charge_cents": n * charge, "few_patients": 0,
            "year_allowed_cents": n * units * per, "year_older_cents": 0, "year_paid_cents": n * units * per, "year_patient_cents": 0,
            "price_from": "few" if medicare else "none", "price_lines": 0, "medicare_years": json.dumps(medicare or {}), "price_year": "2026" if medicare else None}])
    at = conn.execute("SELECT COUNT(*) FROM imap_lines").fetchone()[0]
    world._insert(conn, "imap_lines", [{"cell_id": cell, "year": day[:4], "per_cents": per, "line_key": f"more-{at + i}", "priced": 1, "npi": None,
                                        "office_id": office, "day": day, "units": units, "charge_cents": charge} for i in range(n)])


# ============================================================================================= the check, worked out a second time
def row_of(l: world.Line) -> str:
    """The clinician's type of the row a payment is on: one nobody names is on the row of the price it was paid, where it was paid one of two."""
    return {7200: "physician", 6120: "pa_np"}.get(l.allowed, "unnamed") if l.clinician == "unnamed" else l.clinician


def worked_out(*given) -> list[Counter]:
    """What each contract's payments come to. `given`, the one whose word counts first first: (its plans, its first day, its last or '',
    {(code, clinician's type): fee, or (the lower, the higher)})."""
    out = [Counter() for _ in given]
    for l in world.lines():
        if not l.priced or l.plan == "tiny":
            continue
        for says, (plans, starts, ends, fees) in zip(out, given):
            if l.plan not in plans or l.served < starts or ends and l.served > ends:
                continue
            fee = fees.get((l.code, row_of(l)))
            if fee is None:
                says["without_cents"] += l.allowed
                continue
            low, high = (min(f, l.charge) for f in (fee if isinstance(fee, tuple) else (fee, fee)))
            as_agreed = low * 99 <= 100 * l.allowed <= high * 101       # (within 1 percent, or between the two)
            says["lines"] += 1
            says["at_n"] += as_agreed
            says["under_n"] += not as_agreed and l.allowed < low
            says["over_n"] += not as_agreed and l.allowed > high
            says["short_cents"] += 0 if as_agreed else max(0, low - l.allowed)
            says["over_cents"] += 0 if as_agreed else max(0, l.allowed - high)
            says["allowed"] += l.allowed
            says["expected"] += min((low, high, l.allowed), key=lambda f: (f == l.allowed and not low < f < high, abs(f - l.allowed))) if as_agreed \
                else low if l.allowed < low else high
            break
    return out


FIGURES = ("lines", "at_n", "under_n", "over_n", "short_cents", "over_cents", "without_cents")


def says(check: dict | None) -> dict:
    return {k: check[k] for k in FIGURES}


def holds(conn, contract: str, want: Counter) -> dict:
    """The contract's own page says what was worked out, and its rows add up to it."""
    got = one(conn, contract)
    assert says(got["contract"]["check"]) == {k: want[k] for k in FIGURES}
    assert {k: sum(r[k] for r in got["rows"]) for k in FIGURES[:-1]} == {k: want[k] for k in FIGURES[:-1]}
    assert sum(r["allowed_cents"] for r in got["without"]) == want["without_cents"]
    listed = {c["contract_id"]: c for c in contracts.contracts_answer(conn)["contracts"]}
    assert listed[contract]["check"] == got["contract"]["check"]
    return got


# maple's list says 99213 at 75.00 (short), 99214 at 95.00 (over), 17000 at 70.00 (more than the charge of 60.00), 88305 as it is paid
AGREED = {"99213": 7500, "99214": 9500, "17000": 7000, "88305": 5200}
AGREED_ROWS = {("99213", "physician"): 7500, ("99213", "pa_np"): 6375, ("99213", "unnamed"): (6375, 7500), ("99214", "physician"): 9500,
               ("17000", "physician"): 7000, ("88305", "any"): 5200}


def test_an_insurers_contract_checks_every_payment_of_its_line_of_business(conn):
    this = give(conn, whom("maple"), AGREED, name="Aetna 2026")
    want = worked_out((AETNA, "2026-01-01", "", AGREED_ROWS))[0]
    got = holds(conn, this, want)
    assert want["under_n"] and want["over_n"] and want["at_n"] and want["without_cents"], "each case is there"
    c = got["contract"]
    assert (c["scope"], c["scope_words"], c["plans_n"], c["contract_state"], c["prices_words"], c["fees_n"]) == \
        ("insurer", "every Aetna commercial plan", 3, "now", "4 fees", 4)
    rows = {(r["code"], r["clinician"]): r for r in got["rows"]}
    assert (rows["17000", "physician"]["fee_cents"], rows["17000", "physician"]["short_cents"]) == (7000, 25 * 1500), "held to the charge of 60.00"
    assert rows["99213", "unnamed"]["fee_cents"] == 6375 and rows["99213", "unnamed"]["at_n"] == 2, "66.00 is between the two fees"
    assert rows["99213", "pa_np"]["short_cents"] == 23 * (6375 - 6120), "85 percent of the fee is a PA's"
    assert [r["short_cents"] for r in got["rows"]] == sorted((r["short_cents"] for r in got["rows"]), reverse=True)
    assert [p["plan_id"] for p in rows["99213", "physician"]["plans"]] == [MAPLE, CEDAR, world.plan_id("birch")], "the most payments first"
    assert rows["99213", "physician"]["usual_cents"] == 7200
    assert (got["without_n"], [r["code"] for r in got["without"]]) == (3, ["17110", "11305", "11200"]), "the most allowed first; doses have no price"
    assert (c["check"]["codes"], c["check"]["without_codes"], c["check"]["from"], c["check"]["to"]) == (
        4, 3, *(f(l.served for l in world.lines() if l.priced and l.plan in AETNA and l.code in AGREED and l.served >= "2026") for f in (min, max)))


def test_a_price_lists_contract_holds_the_fold_of_small_plans_too(conn):
    this = give(conn, whom("cigna", "list"), {"99213": 8200, "99214": 11200})
    got = holds(conn, this, worked_out((CIGNA, "2026-01-01", "", {("99213", "physician"): 8200, ("99213", "pa_np"): 6970, ("99214", "physician"): 11200}))[0])
    assert got["contract"]["plans_n"] == 3 and got["contract"]["list_id"] == world.PLANS["cigna"].list_id and got["contract"]["plan_id"] is None
    assert got["contract"]["scope_words"] == "Cigna" and page(conn, "cigna_pos")["contracts"][0]["check"]["lines"] == 13


def test_a_plans_contract_holds_that_plan_alone(conn):
    this = give(conn, whom("cedar", "plan"), {"99213": 7200})
    got = holds(conn, this, worked_out((("cedar",), "2026-01-01", "", {("99213", "physician"): 7200}))[0])
    assert (got["contract"]["plan_id"], got["contract"]["list_id"], got["contract"]["plans_n"]) == (CEDAR, None, 1)
    assert got["contract"]["check"]["under_n"] == 22 and page(conn, "maple")["contracts"] == [], "4 percent under its fee is short"


def test_the_most_particular_contract_counts_and_a_code_it_has_no_fee_for_falls_to_the_next(conn):
    """A plan's own contract from March to August for one code; its price list's for another; the insurer's for all: each payment is held
    to one of the three, the most particular that holds its day and has a fee for its code."""
    whole = give(conn, whom("maple"), {"99213": 7000, "99214": 10000, "17000": 4500})
    listed = give(conn, whom("maple", "list"), {"99214": 10400}, starts="2026-02-01")
    own = give(conn, whom("cedar", "plan"), {"99213": 6912}, starts="2026-03-01", ends="2026-08-31")
    a, b, c = worked_out((("cedar",), "2026-03-01", "2026-08-31", {("99213", "physician"): 6912}),
                         (AETNA, "2026-02-01", "", {("99214", "physician"): 10400}),
                         (AETNA, "2026-01-01", "", {("99213", "physician"): 7000, ("99213", "pa_np"): 5950, ("99213", "unnamed"): (5950, 7000),
                                                    ("99214", "physician"): 10000, ("17000", "physician"): 4500}))
    got = [says(one(conn, i)["contract"]["check"]) for i in (own, listed, whole)]
    # (what a contract has no fee for is said of each by itself, whichever other one has it)
    assert [{k: g[k] for k in FIGURES[:-1]} for g in got] == [{k: w[k] for k in FIGURES[:-1]} for w in (a, b, c)]
    assert got[0]["lines"] == 12 and got[0]["under_n"] == 0, "two a month in six months, at its own fee"
    assert [(x["contract_id"], x["first"]) for x in one(conn, listed)["others"]] == [(own, True), (whole, False)]
    assert [x["contract_id"] for x in page(conn, "cedar")["contracts"]] == [own, listed, whole], "in the order their word counts"
    # a plan's page: the three together, each payment once
    row = next(r for r in page(conn, "cedar")["rows"] if r["code"] == "99213")
    assert (row["contract_lines"], row["contract_under_n"], row["contract_short_cents"]) == (22, 10, 10 * 88), "ten outside those months, at the insurer's fee"
    assert row["contract_cents"] == 7000, "by the newest payment, of November: the insurer's contract"


def test_a_contract_that_begins_and_ends_in_the_middle_of_a_year(conn):
    """Services of its own days alone, the first and the last among them; the map's payments reach back into the year before."""
    days = sorted(l.served for l in world.lines() if l.priced and l.plan == "maple" and l.code == "99213")
    first, last = days[25], days[80]
    this = give(conn, whom("maple", "plan"), {"99213": 7200}, starts=first, ends=last)
    got = holds(conn, this, worked_out((("maple",), first, last, {("99213", "physician"): 7200, ("99213", "pa_np"): 6120, ("99213", "unnamed"): (6120, 7200)}))[0])
    check = got["contract"]["check"]
    assert (check["from"], check["to"]) == (first, last) and got["contract"]["contract_state"] == "past"
    eve = (dt.date.fromisoformat(first) - dt.timedelta(1)).isoformat()
    before = give(conn, whom("maple", "plan"), {"99213": 7200}, starts="2025-03-01", ends=eve)
    got = holds(conn, before, worked_out((("maple",), "2025-03-01", eve, {("99213", "physician"): 7200, ("99213", "pa_np"): 6120, ("99213", "unnamed"): (6120, 7200)}))[0])
    assert got["contract"]["check"]["from"] < "2026", "a year ago"


def test_a_leap_day_is_held_by_the_contract_that_ends_on_it(conn):
    for day in ("2024-02-28", "2024-02-29", "2024-03-01"):
        paid(conn, "cedar", "99213", 6000, day)
    old = give(conn, whom("cedar", "plan"), {"99213": 6000}, starts="2023-03-01", ends="2024-02-29")
    new = give(conn, whom("cedar", "plan"), {"99213": 7000}, starts="2024-03-01", ends="2024-12-31")
    a, b = (one(conn, i)["contract"]["check"] for i in (old, new))
    assert (a["lines"], a["at_n"], a["to"]) == (2, 2, "2024-02-29") and (b["lines"], b["under_n"], b["from"]) == (1, 1, "2024-03-01")
    with pytest.raises(CannotSave) as said:
        give(conn, whom("cedar", "plan"), {"99213": 1}, starts="2023-02-29")
    assert str(said.value) == contracts.STARTS_SAYS, "no such day"


@pytest.mark.parametrize("per, fee, charge, units, want", [
    (9900, 10000, None, 1, ("at_n", 10000)), (9899, 10000, None, 1, ("under_n", 10000)), (10100, 10000, None, 1, ("at_n", 10000)),
    (10101, 10000, None, 1, ("over_n", 10000)), (10000, 10000, 5000, 1, ("over_n", 5000)), (5000, 10000, 5000, 1, ("at_n", 5000)),
    (4000, 10000, 5000, 1, ("under_n", 5000)), (4000, 10000, 20000, 4, ("under_n", 5000)), (4000, 10000, 10001, 3, ("over_n", 3334)),
    (9000, 10000, 0, 1, ("under_n", 10000)), (9000, 10000, -5000, 1, ("under_n", 10000)), (0, 10000, None, 1, ("under_n", 10000)),
    # a clinician nobody names: 85.00 a PA's, 100.00 a physician's
    (9200, (8500, 10000), None, 1, ("at_n", 9200)), (8415, (8500, 10000), None, 1, ("at_n", 8500)), (8414, (8500, 10000), None, 1, ("under_n", 8500)),
    (10050, (8500, 10000), None, 1, ("at_n", 10000)), (10101, (8500, 10000), None, 1, ("over_n", 10000)), (8000, (8500, 10000), 8000, 1, ("at_n", 8000)),
    # a drug at $0.144: four units are $0.58, which is 15 cents each, a hundred are $14.40; an insurer may round the fee of one unit too
    (15, 14.4, None, 4, ("at_n", 15)), (14, 14.4, None, 4, ("at_n", 14)), (13, 14.4, None, 4, ("under_n", 15)), (16, 14.4, None, 4, ("over_n", 15)),
    (14, 14.4, None, 100, ("at_n", 14)), (15, 14.4, None, 100, ("over_n", 14)), (14, 14.4, None, 1, ("at_n", 14)), (10, 14.4, 40, 4, ("at_n", 10)), (14, 14.4, 40, 4, ("over_n", 10)),
    (13, (12.24, 14.4), None, 4, ("at_n", 13)), (12, (12.24, 14.4), None, 4, ("at_n", 12)), (11, (12.24, 14.4), None, 4, ("under_n", 12)),
])
def test_one_payment_beside_a_fee(per, fee, charge, units, want):
    assert contracts.judge(per, fee if isinstance(fee, tuple) else (fee, fee), charge, units) == want


def test_units_above_one_count_each(conn):
    """Four doses a line: what is short of one is short four times, and the charge that caps a fee is that of one dose."""
    paid(conn, "maple", "J1100", 700, "2026-05-05", n=3, units=4, charge=4 * 1000, clinician="any", group="drugs")
    paid(conn, "maple", "J1100", 950, "2026-05-06", n=1, units=2, charge=2 * 1000, clinician="any")
    paid(conn, "maple", "J1100", 1300, "2026-05-07", n=2, units=5, charge=5 * 2000, clinician="any")
    got = one(conn, give(conn, whom("maple", "plan"), {"J1100": 1200}))
    assert (got["contract"]["check"]["lines"], got["contract"]["check"]["short_cents"], got["contract"]["check"]["over_cents"]) == (6, 3 * 4 * 300 + 2 * 50, 2 * 5 * 100)
    assert got["rows"][0]["usual_cents"] == 700 and page(conn, "maple")["plan"]["pct"] == round((12 * 700 + 2 * 950 + 10 * 1300) / (12 * 1000 + 2 * 1000 + 10 * 1200), 4)


def test_a_drug_paid_to_the_cent_as_agreed_is_as_agreed(conn):
    """Kept as $0.14, a fee of $0.144 called every payment of four units ($0.58) over the contract."""
    paid(conn, "maple", "J1100", 15, "2026-05-05", n=3, units=4, clinician="any", group="drugs")
    paid(conn, "maple", "J1100", 14, "2026-05-06", n=2, units=100, clinician="any")
    paid(conn, "maple", "J1100", 12, "2026-05-07", n=1, units=4, clinician="any")
    for fees in ("99213, 72.00\nJ1100, 0.144\n", workbook({"Fees": [["CPT", "Fee"], ["99213", 72], ["J1100", 0.144]]})):
        got = contracts.read_fees(None, fees, None, {}) if isinstance(fees, str) else contracts.read_fees(fees, "", "fees.xlsx", {})
        assert got.fees == {("99213", "", ""): 7200, ("J1100", "", ""): 14.4} and got.left == []
        about = {"kind": "fees", "target": whom("maple", "plan"), "name": "Drugs", "starts": "2026-01-01"}
        assert world.misfits(contracts.read_answer(conn, about, got), "ReadAnswer", of=contracts) == []
        this = contracts.save(conn, about, got, "ada")["contract_id"]
        assert contracts.save(conn, about, got, "ada")["contract_id"] == this, "the very same fees once more, with their parts of a cent"
        row = next(r for r in one(conn, this)["rows"] if r["code"] == "J1100")
        assert {k: row[k] for k in ("fee_cents", "lines", "at_n", "under_n", "over_n", "short_cents")} == {"fee_cents": 14, "lines": 6, "at_n": 5, "under_n": 1, "over_n": 0, "short_cents": 4 * 3}
    contracts.confirm(conn, this, "ada")
    assert next(r for r in page(conn, "maple")["apart"] if r["code"] == "J1100")["contract_cents"] == 14, "in whole cents on the map's pages too"
    c = contracts.Contract({"contract_id": "", "scope": "plan", "kind": "fees", "starts": "2026-01-01", "ends": "", "terms": json.dumps({"pa_np_pct": 85})})
    c.fees = got.fees
    fees = [c.fee({"code": code, "part": "", "place": "office", "clinician": "unnamed"}, "2026", {}) for code in ("J1100", "99213")]
    assert fees == [(12.24, 14.4), (6120, 7200)] and [type(x) for x in fees[1]] == [int, int]


def test_money_over_never_makes_up_for_money_short(conn):
    this = give(conn, whom("maple", "plan"), {"99213": 7300, "99214": 9000})
    check = one(conn, this)["contract"]["check"]
    assert check["over_cents"] == 33 * 1000 and check["short_cents"] and check["short_cents"] != check["over_cents"]
    plan = page(conn, "maple")["plan"]
    assert (plan["gain_cents"], plan["below_cents"], plan["above_cents"]) == (check["short_cents"], check["short_cents"], -check["over_cents"])


# ================================================================================================================ the fee for a row
def test_a_fee_stands_for_its_own_part_and_place_alone(conn):
    """A fee for the whole service is none for its reading, nor the other way; a fee for an office is none for a facility; the fee for every place
    is each place's, unless that place has its own; a surgery center's own claim is held to none."""
    for part, place in (("", "office"), ("26", "office"), ("TC", "office"), ("26", "facility"), ("", "facility"), ("", "center")):
        paid(conn, "humana", "88304", 3000, "2026-05-05", part=part, place=place, clinician="any")

    def rows(fees: dict) -> dict:
        this = give(conn, whom("humana", "plan"), fees)
        got = one(conn, this)
        contracts.remove(conn, this, "oda")
        lacks = {(r["part"], r["place"]) for r in got["without"] if r["code"] == "88304"}
        has = {(r["part"], r["place"]): r["fee_cents"] for r in got["rows"]}
        assert not lacks & set(has) and len(lacks) + len(has) == 6
        return has
    assert rows({"88304": 3000}) == {("", "office"): 3000, ("", "facility"): 3000}
    assert rows({("88304", "26", ""): 2000}) == {("26", "office"): 2000, ("26", "facility"): 2000}
    assert rows({("88304", "TC", ""): 2000}) == {("TC", "office"): 2000}
    assert rows({("88304", "", "office"): 3100}) == {("", "office"): 3100}
    assert rows({("88304", "", "facility"): 2900, ("88304", "", ""): 3100}) == {("", "office"): 3100, ("", "facility"): 2900}


def medicare(year: str, code: str = "99213", state: str = "KY") -> int:
    return medicare_amount(year, state, code)


def half_up(n: int, d: int) -> int:
    return (2 * n + d) // (2 * d)


def test_a_percent_is_of_medicares_fee_of_the_year_of_service_or_of_one_year(conn):
    """90 percent of it, a PA's 85 percent of that; the year before is held to the fee of the year before."""
    own = {y: {("99213", "physician"): half_up(medicare(y) * 90, 100), ("99213", "pa_np"): half_up(medicare(y) * 90 * 85, 10 ** 4),
               **{(c, "physician"): half_up(medicare(y, c) * 90, 100) for c in ("99214", "17000", "17110")}, ("88305", "any"): half_up(medicare(y, "88305") * 90, 100)}
           for y in ("2025", "2026")}
    this = give(conn, whom("uhc", "plan"), pct=90)
    got = holds(conn, this, worked_out((("uhc",), "2026-01-01", "", own["2026"]))[0])
    assert got["contract"]["prices_words"] == "90% of Medicare's fee of the year of service" and got["contract"]["medicare_year"] is None
    contracts.remove(conn, this, "oda")
    this = give(conn, whom("uhc", "plan"), pct="90%", medicare_year="2025", pa_np_pct=100)
    got = holds(conn, this, worked_out((("uhc",), "2026-01-01", "", own["2025"] | {("99213", "pa_np"): own["2025"]["99213", "physician"]}))[0])
    assert got["contract"]["prices_words"] == "90% of Medicare's 2025 fee" and got["contract"]["medicare_year"] == "2025" and got["contract"]["fees_n"] == 0
    # payments of two years, each by its own year's fee
    paid(conn, "quiet", "99213", own["2026"]["99213", "physician"], "2026-05-05")
    paid(conn, "quiet", "99213", own["2025"]["99213", "physician"], "2025-05-05")
    both = {r["code"]: r for r in one(conn, give(conn, whom("quiet"), pct=90, starts="2025-01-01"))["rows"]}["99213"]
    assert (both["at_n"], both["lines"]) == (2, 13) and own["2025"] != own["2026"]
    assert both["fee_cents"] == own["2026"]["99213", "physician"], "the newest service's"


def test_an_exception_is_paid_its_own_percent_and_the_first_that_holds_the_code_counts(conn):
    given = [{"codes": "99211 - 99213, 88305", "pct": 80}, {"codes": "99213-99214", "pct": 95.5}]
    this = give(conn, whom("uhc", "plan"), pct=110, **{"except": given})
    fees = {("99213", "physician"): (80, "99213"), ("99214", "physician"): (95.5, "99214"), ("17000", "physician"): (110, "17000"),
            ("17110", "physician"): (110, "17110"), ("88305", "any"): (80, "88305")}
    fees = {way: half_up(medicare("2026", code) * int(10 * pct), 1000) for way, (pct, code) in fees.items()}
    fees["99213", "pa_np"] = half_up(medicare("2026") * 80 * 85, 10 ** 4)
    got = holds(conn, this, worked_out((("uhc",), "2026-01-01", "", fees))[0])
    assert got["contract"]["except"] == given, "as they were typed"


def test_a_range_of_an_exception_holds_codes_of_its_own_kind_alone():
    c = contracts.Contract({"contract_id": "", "scope": "plan", "starts": "2026-01-01", "ends": "", "terms": json.dumps(
        {"pct": 100, "except": [{"codes": "0400T-0500T", "pct": 50}, {"codes": "J1000-J2000", "pct": 60}, {"codes": "04000-05000", "pct": 70}]})})
    assert [c.pct(code) for code in ("0446T", "0600T", "04460", "J1100", "K1100", "J2000", "J2001", "0400T")] == [50, 100, 70, 60, 100, 60, 100, 50]


def test_a_clinician_nobody_names_and_a_row_of_few_payments_have_medicares_fee_too(conn):
    """The build keeps Medicare's fees on a row it reads a price on. Of a row without one they are worked out by its own rule: the states its
    services were seen in, each by how many."""
    states = Counter(world.OFFICES[l.office][1] for l in world.lines() if l.priced and l.plan == "maple" and row_of(l) == "unnamed" and l.office)
    assert conn.execute("SELECT medicare_years FROM imap_cells WHERE plan_id = ? AND clinician = 'unnamed'", (MAPLE,)).fetchone()[0] == "{}"
    this = give(conn, whom("maple", "plan"), pct=80)
    row = next(r for r in one(conn, this)["rows"] if r["clinician"] == "unnamed")
    physician = half_up(sum(n * medicare("2026", state=s) for s, n in states.items()) * 80, sum(states.values()) * 100)
    assert (row["fee_cents"], row["lines"], row["at_n"]) == (half_up(medicare("2026") * 80 * 85, 10 ** 4), 2, 2) and physician == half_up(medicare("2026") * 80, 100)
    # two offices in two states, one payment and two: the mean of the three
    office = {name: i for i, name in conn.execute("SELECT office_id, state FROM imap_offices")}
    paid(conn, "humana", "11104", 5000, "2026-05-05", office=office["KY"])
    paid(conn, "humana", "11104", 5000, "2026-05-06", n=2, office=office["IN"])
    mean = half_up(medicare("2026", "11104") + 2 * medicare("2026", "11104", "IN"), 3)
    got = next(r for r in one(conn, give(conn, whom("humana", "plan"), pct=100))["rows"] if r["code"] == "11104")
    assert got["fee_cents"] == mean and medicare("2026", "11104") != medicare("2026", "11104", "IN")


def test_a_percent_has_no_fee_where_medicare_publishes_none(conn):
    """A drug, a surgery center's own claim and a code of no fee are named as such; a year before Medicare's fees on file is not: the check says
    from which day it reads."""
    paid(conn, "humana", "J1100", 100, "2026-05-05", clinician="any")
    paid(conn, "humana", "99213", 8800, "2026-05-05", place="center", medicare={"2026": 9000})
    paid(conn, "humana", "99213", 8800, "2020-05-05")
    got = one(conn, give(conn, whom("humana", "plan"), pct=100, starts="2020-01-01"))
    assert {(r["code"], r["place"]) for r in got["without"]} == {("J1100", "office"), ("99213", "center")}
    seen = sum(l.plan == "humana" and l.priced and str(l.served)[:4] >= "2026" for l in world.lines())
    assert got["contract"]["check"]["from"] >= "2026" and got["contract"]["check"]["lines"] == seen > 0
    this = give(conn, whom("anthem", "plan"), pct=100, medicare_year="2026", starts="2020-01-01")
    paid(conn, "anthem", "99213", 8800, "2020-05-05")
    assert one(conn, this)["contract"]["check"]["from"] == "2020-05-05", "at one year's fee every year has one"


# =========================================================================================================== on the map's own pages
def test_compared_with_the_contract_the_list_and_a_plan_say_what_was_short(conn):
    give(conn, whom("maple"), AGREED)
    give(conn, whom("cigna", "list"), {"99213": 8200})
    got = the_list(conn)
    assert (got["against"]["kind"], got["against"]["words"], got["against"]["pct"]) == ("contract", "your contract", None)
    rows = {p["plan_id"]: p for i in got["insurers"] for p in i["plans"]}
    for plan in AETNA:
        want = worked_out(((plan,), "2026-01-01", "", AGREED_ROWS))[0]
        r = rows[world.plan_id(plan)]
        assert (r["pct"], r["gain_cents"], r["below_cents"], r["above_cents"], r["compared_lines"], r["note"]) == (
            round(want["allowed"] / want["expected"], 4), want["short_cents"], want["short_cents"], -want["over_cents"], want["lines"], None), plan
        assert r["compared_codes"] == len({l.code for l in world.lines() if l.plan == plan and l.priced and l.code in AGREED}), plan
    aetna = next(i for i in got["insurers"] if i["insurer_id"] == world.insurer_id("maple"))
    want = worked_out((AETNA, "2026-01-01", "", AGREED_ROWS))[0]
    assert (aetna["pct"], aetna["gain_cents"], aetna["above_cents"]) == (round(want["allowed"] / want["expected"], 4), want["short_cents"], -want["over_cents"])
    assert rows[world.plan_id("cigna_pos")]["gain_cents"] == 13 * 200, "the fold is on the price list"
    bare = rows[world.plan_id("uhc")]
    assert (bare["pct"], bare["gain_cents"], bare["compared_codes"], bare["note"]) == (None, None, 0, im.NOTES["no_contract"])
    assert rows[world.plan_id("unread")]["note"] == im.NOTES["no_allowed"], "what stops every comparison is said first"
    assert got["together"]["gain_cents"] == sum(i["gain_cents"] or 0 for i in got["insurers"])
    assert got["lead"]["insurer_id"] == world.insurer_id("maple") and got["lead"]["gain_cents"] == want["short_cents"]


def test_what_is_short_is_owed_whatever_the_practice_can_ask_for_and_however_little_is_compared(conn):
    """The Medicaid plan's prices are its state's, and a contract for one small code is no half of what a plan was allowed: both keep a percent out
    of the other comparisons, and neither does here, where each payment is checked for itself."""
    give(conn, whom("medicaid"), {"99213": 5000})
    got = page(conn, "medicaid")
    row = got["plan"]
    assert (row["negotiable"], row["gain_cents"], row["pct"], row["note"], got["rows"][0]["gain_cents"]) == ("rarely", 22 * 500, 0.9, None, 22 * 500)
    give(conn, whom("maple", "plan"), {"11200": 8000})
    row = page(conn, "maple")["plan"]
    assert (row["gain_cents"], row["pct"], row["compared_lines"], row["compared_code"]) == (6 * 500, round(75 / 80, 4), 6, "11200")
    assert row["compared_share"] < 0.1 and row["insurer_part_cents"] == half_up(3000 * 6 * 6000, 6 * 7500), "by what the insurer paid of what those were allowed"
    got = the_list(conn)
    assert (got["lead"]["plan_id"], got["lead"]["gain_cents"]) == (world.plan_id("medicaid"), 11000), "owed by any plan, the most first"
    aetna = next(i for i in got["insurers"] if i["insurer_id"] == world.insurer_id("maple"))
    assert (aetna["pct"], aetna["gain_cents"], aetna["compared_lines"]) == (round(75 / 80, 4), 6 * 500, 6)


def test_a_code_the_owner_never_pursues_is_checked_all_the_same(conn):
    """The other comparisons leave it out and say so. A payment under the contract is a fact of its own: what to do about it is the owner's."""
    actions.apply(conn, {"kind": "hide_rule", "op": "add", "payer_group": "*", "signal": "*", "code": "99213", "modifier": "*", "reason": "*", "actor": "owner",
                         "note": "not worth it", "at": "2026-12-01T10:00:00+00:00"})
    give(conn, whom("medicaid"), {"99213": 5000})
    row = page(conn, "medicaid", "medicare")["rows"][0]
    assert (row["note"], row["pct"], row["contract_short_cents"]) == (im.NOTES["never"], None, 22 * 500)
    row = page(conn, "medicaid")["rows"][0]
    assert (row["note"], row["pct"], row["gain_cents"]) == (None, 0.9, 22 * 500)


def test_payments_older_than_the_months_are_checked_too(conn):
    """A plan that paid nothing in the map's twelve months, a year ago ten percent under its contract: what is short is owed all the same. The
    insurer's part of it is by what every plan paid of its year, since this one has none."""
    give(conn, whom("quiet"), {"99213": 5556}, starts="2025-01-01")
    row, year = page(conn, "quiet")["plan"], [sum(u[k] for u in world.tables()["imap_uses"] if u["use"] in im.YEAR_USES) for k in ("year_paid_cents", "year_allowed_cents")]
    assert (row["year_allowed_cents"], row["compared_cents"], row["compared_lines"], row["pct"], row["gain_cents"]) == (0, 0, 11, 0.8999, 11 * 556)
    assert row["insurer_part_cents"] == half_up(11 * 556 * year[0], year[1]) and row["note"] is None
    got = the_list(conn)
    assert got["together"]["gain_cents"] == 11 * 556 and got["together"]["insurer_part_cents"] == row["insurer_part_cents"], "on the list, though it is quiet"
    assert (got["lead"]["plan_id"], got["lead"]["insurer_part_cents"] + got["lead"]["patient_part_cents"]) == (world.plan_id("quiet"), 11 * 556)
    assert world.plan_id("quiet") not in {q["plan_id"] for q in got["quiet"]} and world.plan_id("quiet") in {q["plan_id"] for q in the_list(conn, "medicare")["quiet"]}


def test_a_code_row_says_its_contract_whatever_the_page_compares_with(conn):
    give(conn, whom("maple"), AGREED)
    for against in ("medicare", "others", "contract"):
        rows = {(r["code"], r["clinician"]): r for r in page(conn, "maple", against)["rows"] + page(conn, "maple", against)["apart"]}
        said = {k: tuple(r[f"contract_{f}"] for f in ("cents", "lines", "under_n", "short_cents")) for k, r in rows.items()}
        assert said["99213", "physician"] == (7500, 41, 41, 38 * 300 + 3 * 1740) and said["99213", "pa_np"] == (6375, 23, 23, 23 * 255), against
        assert said["17110", "physician"] == (None, 0, 0, 0) and said["J3301", "any"] == (None, 0, 0, 0), against
    r = rows["17000", "physician"]
    assert (r["against_cents"], r["at_charge"], r["contract_cents"], r["pct"], r["gain_cents"]) == (6000, True, 7000, 0.75, 22 * 1500), "a fee held to the charge"
    assert r["note"] == im.NOTES["charge"] and rows["17110", "physician"]["note"] is None and rows["17110", "physician"]["against_cents"] is None
    assert rows["99214", "physician"]["pct"] == round(100 / 95, 4) and rows["99214", "physician"]["gain_cents"] == 0, "over its fee: no gain, and none taken off"
    assert rows["99213", "unnamed"]["contract_cents"] == 6375 and rows["99213", "unnamed"]["against_cents"] == 6375


def test_a_plan_whose_contract_has_no_payment_to_check_says_so(conn):
    this = give(conn, whom("cedar", "plan"), {"17110": 9000}, name="Cedar")
    got = page(conn, "cedar")
    assert got["plan"]["note"] == im.NOTES["no_payment"] and got["plan"]["pct"] is None and got["contracts"][0]["check"] is None
    assert (got["contracts"][0]["contract_id"], got["contracts"][0]["name"], got["contracts"][0]["contract_state"]) == (this, "Cedar", "now")
    ahead = give(conn, whom("maple", "plan"), {"99213": 9000}, starts="2027-01-01")
    got = page(conn, "maple")
    assert got["contracts"][0]["contract_state"] == "ahead" and got["plan"]["note"] == im.NOTES["no_payment"]
    assert {r["contract_cents"] for r in got["rows"]} == {None}, "not today's fee"
    contracts.end(conn, ahead, "2027-12-31")
    # in use now, and nothing paid since: today's fee stands on the row
    give(conn, whom("anthem", "plan"), {"99213": 9000}, starts="2026-12-01")
    row = next(r for r in page(conn, "anthem")["rows"] if (r["code"], r["clinician"]) == ("99213", "pa_np"))
    assert (row["contract_cents"], row["contract_lines"], row["pct"], row["gain_cents"]) == (7650, 0, None, None)


def test_without_a_contract_the_pages_ask_once_and_read_nothing(conn):
    asked = []
    conn.set_trace_callback(asked.append)
    for answer in (lambda: read.plan_answer(conn, MAPLE), lambda: read.list_answer(conn), lambda: read.code_answer(conn, "99213")):
        asked.clear()
        answer()
        assert sum("contract" in q for q in asked) <= 1 and not any("contract_fees" in q or "imap_lines i ON" in q for q in asked)
    contracts.ensure_schema(conn)
    give(conn, whom("maple"), AGREED, use=False)
    asked.clear()
    assert read.plan_answer(conn, MAPLE)["contracts"] == [] and page(conn, "maple")["plan"]["note"] == im.NOTES["no_contract"], "a draft is compared with nowhere"
    assert not any("contract_fees" in q for q in asked)
    conn.set_trace_callback(None)


def test_an_insurers_sheet_never_names_a_contract(conn):
    before = read.sheet_answer(conn, insurer=world.insurer_id("maple"))
    give(conn, whom("maple"), AGREED, name="Aetna 2026")
    assert read.sheet_answer(conn, insurer=world.insurer_id("maple")) == before


# ========================================================================================== the contracts on file, and what a person changes
def test_the_page_of_the_contracts(conn):
    empty = contracts.contracts_answer(conn)
    assert (empty["contracts"], empty["removed_n"], empty["medicare_years"]) == ([], 0, list(MPFS_YEARS))
    past = give(conn, whom("maple"), AGREED, name="B past", starts="2025-01-01", ends="2025-12-31")
    now = give(conn, whom("maple"), AGREED, name="C now", note="  Two\r\nlines ")
    ahead = give(conn, whom("cigna"), AGREED, name="D ahead", starts="2027-01-01")
    draft = give(conn, whom("maple"), AGREED, name="A draft", use=False)
    contracts.remove(conn, give(conn, whom("maple"), AGREED, name="E gone", use=False), "oda")
    got = contracts.contracts_answer(conn)
    assert [c["contract_id"] for c in page(conn, "maple")["contracts"]] == [now, past], "the newest first"
    assert one(conn, now)["others"] == one(conn, past)["others"] == [], "their days do not meet"
    assert world.misfits(got, "ContractsAnswer", of=contracts) == []
    assert [(c["contract_id"], c["contract_state"]) for c in got["contracts"]] == [(now, "now"), (ahead, "ahead"), (draft, "draft"), (past, "past")]
    assert got["removed_n"] == 1 and got["contracts"][0]["note"] == "Two\nlines" and got["contracts"][1]["check"] is None
    assert got["contracts"][2]["check"] == got["contracts"][0]["check"], "a draft is judged as if it were the only one"
    assert (got["contracts"][0]["source"], got["contracts"][0]["saved_by"], got["contracts"][0]["used_by"], got["contracts"][2]["used_by"]) == ("fees.csv", "oda", "oda", None)
    t = {t["name"]: t for t in got["targets"]}
    assert list(t)[0] == "Aetna commercial" and "Aetna Medicare Advantage" in t and "Centene Medicaid managed care" in t, list(t)
    assert t["Cigna commercial"]["lists"] == [{"list_id": world.PLANS["cigna"].list_id, "name": "Cigna", "plans_n": 3}]
    assert [p["plan_id"] for p in t["Cigna commercial"]["plans"]] == [world.plan_id("cigna"), world.plan_id("cigna_epo")], "a fold is no one plan"


def test_two_contracts_for_the_same_plans_never_hold_one_day(conn):
    """Confirm names the one in the way; the day after its last is free; another scope never is; the last day of one may not grow into the next."""
    first = give(conn, whom("maple"), AGREED, name="The first", ends="2026-06-30")
    second = give(conn, whom("maple"), AGREED, name="The second", starts="2026-06-30", use=False)
    with pytest.raises(CannotSave) as said:
        contracts.confirm(conn, second, "oda")
    assert str(said.value) == contracts.IN_USE.format(name="The first", dates="Jan 1, 2026 to Jun 30, 2026")
    assert one(conn, second)["contract"]["contract_state"] == "draft"
    for plan, scope in (("maple", "list"), ("maple", "plan"), ("cedar", "plan"), ("aetna_ma", "insurer"), ("cigna", "insurer")):
        give(conn, whom(plan, scope), AGREED)
    third = give(conn, whom("maple"), AGREED, name="The third", starts="2026-07-01")
    for day in ("2026-07-01", "2027-12-31"):
        with pytest.raises(CannotSave) as said:
            contracts.end(conn, first, day)
        assert str(said.value) == contracts.IN_USE.format(name="The third", dates="from Jul 1, 2026 on")
    contracts.end(conn, second, "2027-01-01")       # (a draft may have any)
    contracts.end(conn, first, "2026-05-31")
    assert one(conn, first)["contract"]["ends"] == "2026-05-31"
    contracts.remove(conn, third, "oda")
    contracts.end(conn, first, "2026-08-31")
    contracts.end(conn, second, "2026-12-31")
    with pytest.raises(CannotSave):
        contracts.confirm(conn, second, "oda")
    contracts.remove(conn, first, "oda")
    assert contracts.confirm(conn, second, "oda") == {"contract_id": second}


def test_a_last_day_is_never_before_the_first(conn):
    this = give(conn, whom("maple"), AGREED)
    for day, sentence in (("2025-12-31", contracts.ORDER_SAYS), ("", contracts.ENDS_SAYS), (None, contracts.ENDS_SAYS), ("2026-02-30", contracts.ENDS_SAYS),
                          ("2101-01-01", contracts.ENDS_SAYS), (2026, contracts.ENDS_SAYS)):
        with pytest.raises(CannotSave) as said:
            contracts.end(conn, this, day)
        assert str(said.value) == sentence
    assert contracts.end(conn, this, "2026-01-01") and one(conn, this)["contract"]["contract_state"] == "past", "a contract of one day"


def test_used_twice_it_is_used_once_and_taken_away_it_is_gone_but_kept(conn):
    this = give(conn, whom("maple"), AGREED, name="Aetna 2026")
    contracts.confirm(conn, this, "another")
    assert one(conn, this)["contract"]["used_by"] == "oda"
    assert contracts.remove(conn, this, "oda") == {"contract_id": this}
    for change in (lambda: contracts.contract_answer(conn, this), lambda: contracts.confirm(conn, this, "oda"), lambda: contracts.end(conn, this, "2026-12-31"),
                   lambda: contracts.remove(conn, this, "oda"), lambda: contracts.contract_answer(conn, "f" * 12), lambda: contracts.remove(conn, None, "oda"),
                   lambda: contracts.end(conn, ["x"], "2026-12-31")):
        with pytest.raises(LookupError):
            change()
    assert tuple(conn.execute("SELECT removed_by, (SELECT COUNT(*) FROM contract_fees) FROM contract_schedules").fetchone()) == ("oda", len(AGREED))
    assert page(conn, "maple")["contracts"] == [] and page(conn, "maple")["plan"]["note"] == im.NOTES["no_contract"]


def test_a_contract_with_no_fee_is_kept_but_never_used(conn):
    this = give(conn, whom("maple"), {}, use=False)
    with pytest.raises(CannotSave) as said:
        contracts.confirm(conn, this, "oda")
    assert str(said.value) == contracts.NO_FEES and one(conn, this)["contract"]["prices_words"] == "0 fees"


def test_a_new_build_leaves_the_contracts_and_a_plan_that_is_gone_is_said(conn):
    """A contract is a person's: a build of the map, of the same version or another, leaves it. Of a plan that is on file no more its contract
    stays with the name it had, and compares nothing."""
    own, listed = give(conn, whom("cedar", "plan"), {"99213": 7200}), give(conn, whom("maple", "list"), {"99214": 10400})
    whole = give(conn, whom("cigna"), {"99213": 8200})
    assert not set(contracts.TABLES) & {*im.TABLES, *(t for part in im.beside().values() for t in part.TABLES)}
    world._meta(conn, im.INFO_KEY, {"version": "0"})
    im.ensure_schema(conn)      # (tables of another version are dropped)
    world._meta(conn, im.INFO_KEY, world.info())
    kept = [p for p in world.tables()["imap_plans"] if p["plan_id"] != CEDAR]
    for table, rows in world.tables().items():
        world._insert(conn, table, kept if table == "imap_plans" else rows)
    got = {c["contract_id"]: c for c in contracts.contracts_answer(conn)["contracts"]}
    gone = got[own]
    assert (gone["plans_n"], gone["plan_id"], gone["check"], gone["scope_words"]) == (0, None, None, world.PLANS["cedar"].name)
    assert one(conn, own)["contract"] == gone and one(conn, own)["others"] == []
    assert got[listed]["plans_n"] == 2 and got[listed]["check"]["lines"] == 44 and got[whole]["check"]["lines"] == 46 + 22
    conn.execute("DELETE FROM imap_plans WHERE insurer = 'Cigna'")
    assert one(conn, whole)["contract"]["plans_n"] == 0 and one(conn, whole)["contract"]["scope_words"] == "every Cigna commercial plan"


def test_whom_a_contract_can_be_for(conn):
    def save(target):
        return contracts.save(conn, {"target": target, "kind": "percent", "name": "x", "starts": "2026-01-01", "pct": 100}, None, "oda")
    for target in (None, "cedar", [], whom("cedar", "plan") | {"list_id": world.PLANS["cedar"].list_id}):
        with pytest.raises(CannotSave) as said:
            save(target)
        assert str(said.value) == contracts.WHOM_SAYS
    with pytest.raises(CannotSave) as said:
        save(whom("cigna_pos", "plan"))
    assert str(said.value) == contracts.NOT_ONE_PLAN
    for target in ({}, {"insurer_id": world.insurer_id("maple")}, whom("maple") | {"plan_id": world.plan_id("cigna")}, whom("maple") | {"lob": "medicaid"},
                   whom("maple") | {"list_id": world.PLANS["cigna"].list_id}, whom("maple") | {"plan_id": "f" * 12}, {"insurer_id": [], "lob": {}}):
        with pytest.raises(LookupError):
            save(target)
    assert contracts.contracts_answer(conn)["contracts"] == []


def test_what_a_person_types_is_checked(conn):
    ok = {"target": whom("maple"), "kind": "percent", "name": "x", "starts": "2026-01-01", "pct": 100}
    wrong = [({"name": v}, contracts.NAME_SAYS) for v in ("", "  ", None, "x" * 81, "a\u0000b", "a\u202eb", 12, ["x"], "a\nb\u0007")]
    wrong += [({"note": v}, contracts.NOTE_SAYS) for v in ("x" * 501, 12, "a\u0000")]
    wrong += [({"starts": v}, contracts.STARTS_SAYS) for v in (None, "", "2026-13-01", "1999-12-31", "2101-01-01", "01/02/2026", "2026-1-1", 2026, "2026-01-01T00:00")]
    wrong += [({"ends": "2025-12-31"}, contracts.ORDER_SAYS), ({"ends": "soon"}, contracts.ENDS_SAYS), ({"kind": "guess"}, contracts.KIND_SAYS), ({"kind": None}, contracts.KIND_SAYS)]
    wrong += [({"pct": v}, contracts.PCT_SAYS) for v in (None, "", 0, 0.99, 1000.01, 1001, "110.123", "1e2", "NaN", True, -5, [], "abc", float("inf"))]
    wrong += [({"pa_np_pct": v}, contracts.PA_NP_SAYS) for v in (49, 100.5, "x", 0, True)]
    wrong += [({"medicare_year": v}, contracts.YEAR_SAYS) for v in ("2019", "2099", "x")]
    wrong += [({"except": v}, contracts.EXCEPT_SAYS) for v in ("88305", {}, [1], [{}], [{"codes": "", "pct": 5}], [{"codes": "8830", "pct": 5}], [{"codes": "11107-11102", "pct": 5}],
                                                               [{"codes": "11102-J1000", "pct": 5}], [{"codes": "88305 and more", "pct": 5}], [{"codes": "88305", "pct": 80}] * 21,
                                                               [{"codes": ", ".join(["88305"] * 40), "pct": 5}])]
    wrong += [({"except": [{"codes": "88305"}]}, contracts.PCT_SAYS), ({"except": [{"codes": "88305", "pct": 2000}]}, contracts.PCT_SAYS)]
    for given, sentence in wrong:
        with pytest.raises(CannotSave) as said:
            contracts.save(conn, ok | given, None, "oda")
        assert str(said.value) == sentence, given
    with pytest.raises(CannotSave) as said:
        contracts.save(conn, ok | {"kind": "fees"}, None, "oda")
    assert str(said.value) == contracts.NO_PRICES
    assert contracts.contracts_answer(conn)["contracts"] == [], "nothing of any of them was saved"
    this = contracts.save(conn, ok | {"name": "  Caf\u0065\u0301   x ", "pct": "112.50 %", "pa_np_pct": "", "ends": "", "note": None, "medicare_year": None,
                                      "except": [{"codes": "j1000 \u2013 j2000; 0446t", "pct": 1000}]}, None, "oda")["contract_id"]
    got = one(conn, this)["contract"]
    assert (got["name"], got["pct"], got["pa_np_pct"], got["ends"], got["note"], got["prices_words"]) == (
        "Caf\u00e9 x", 112.5, 85, None, None, "112.5% of Medicare's fee of the year of service")
    assert contracts._ranges(got["except"][0]["codes"]) == [("J1000", "J2000"), ("0446T", "0446T")]


def test_before_the_map_is_built_there_is_nothing_to_agree_with(tmp_path):
    st = Store(str(tmp_path / "new.sqlite"))
    assert contracts.contracts_answer(st.conn)["ready"] is False
    with pytest.raises(LookupError):
        contracts.save(st.conn, {"target": whom("maple"), "kind": "percent", "name": "x", "starts": "2026-01-01", "pct": 100}, None, "oda")
    st.close()


def test_an_answer_on_a_hundred_thousand_payments_takes_under_a_second(conn):
    """Twelve contracts, and 100,000 payments behind them, eight in ten of a row at one amount as insurers pay: the contracts, one of them, the
    list and a plan's page, each on its own. (A third of a second here, and 0.6 on the slowest of GitHub's machines with the oldest Python.)"""
    rng, cells = random.Random(5), [r[0] for r in conn.execute("SELECT cell_id FROM imap_cells WHERE place != 'center'")]
    lines = conn.execute("SELECT COUNT(*) FROM imap_lines").fetchone()[0]
    first = dt.date(2025, 1, 1).toordinal()
    rows = []
    for i in range(100_000 - lines):
        day = dt.date.fromordinal(first + rng.randrange(690)).isoformat()
        cell = cells[min(int(rng.expovariate(0.09)), len(cells) - 1)]
        per = 5000 + 100 * cell + rng.choice([0] * 8 + [-500, 100 * rng.randrange(1, 60)])
        rows.append((cell, day[:4], per, f"many-{i:06d}", 1, None, None, day, 1, rng.choice((15000, 16000))))
    conn.executemany("INSERT INTO imap_lines (cell_id, year, per_cents, line_key, priced, npi, office_id, day, units, charge_cents) VALUES (?,?,?,?,?,?,?,?,?,?)", rows)
    conn.commit()
    this = give(conn, whom("maple"), AGREED, starts="2025-01-01")
    for i, plan in enumerate(("maple", "cigna", "uhc", "anthem", "humana", "aetna_ma", "medicaid", "humana_ma", "cedar", "birch", "cigna_epo")):
        give(conn, whom(plan, "list" if i in (0, 3, 6) else "plan"), **({"pct": 100 + i} if i % 2 else {"fees": AGREED}), starts=f"2025-{i + 1:02d}-15")
    took = {}
    for name, answer in (("the contracts", lambda: contracts.contracts_answer(conn)), ("a contract", lambda: contracts.contract_answer(conn, this)),
                         ("the list", lambda: read.list_answer(conn, against="contract")), ("a plan", lambda: read.plan_answer(conn, MAPLE, against="contract"))):
        times = []
        for _ in range(3):
            start = time.process_time()
            answer()
            times.append(time.process_time() - start)
        took[name] = round(min(times), 3)
    assert max(took.values()) < 1, took


# ==================================================================================================================== reading a file
def as_shown(data: bytes | None, text: str, name: str | None, about: dict) -> contracts.Reading:
    """A reading, and the same once more as the page sends it to be saved, with every column as it stands there: what is saved is what was seen."""
    got = contracts.read_fees(data, text, name, about)
    if "columns" not in about and (shown := {c["column"]: c["n"] for c in got.columns if c["column"] != "none"}):
        assert contracts.read_fees(data, text, name, about | {"columns": shown, "sheet": got.sheet}) == got
    return got


def read_text(text: str, **about) -> contracts.Reading:
    return as_shown(None, text, None, about)


def read_file(data: bytes, name: str = "fees.csv", **about) -> contracts.Reading:
    return as_shown(data, "", name, about)


def left(got: contracts.Reading) -> dict:
    assert got.rows_n == got.fees_rows + sum(r["n"] for r in got.left), "every row is a fee or is counted"
    return {r["why"]: r["n"] for r in got.left}


def a_fee(said: str) -> dict:
    """The fees of a reading, written short: "99213:72 88305-26:20.50 99213@office:70"."""
    ways = [re.fullmatch(r"(\w{5})(?:-(\w\w))?(?:@(\w+))?:([0-9.]+)", one).groups("") for one in said.split()]
    return {(code, part, place): round(float(amount) * 100) for code, part, place, amount in ways}


SMALL = {("99213", "", ""): 7250, ("88305", "26", ""): 123450, ("J3301", "", ""): 850}
ROWS = [["CPT", "Mod", "Description", "Fee"], ["99213", "", "Office visit", "$72.50"], ["88305", "26", "Caf\u00e9, read", "$1,234.50"], ["J3301", "", "Dose", "8.5"]]


def as_csv(rows: list[list], sign: str = ",") -> str:
    import csv
    out = io.StringIO()
    csv.writer(out, delimiter=sign).writerows(rows)
    return out.getvalue()


@pytest.mark.parametrize("sign", [",", ";", "\t"])
@pytest.mark.parametrize("how", ["utf-8", "utf-8-sig", "utf-16", "utf-16-le", "utf-16-be", "cp1252"])
def test_a_csv_of_each_sign_and_each_way_of_writing(sign, how):
    got = read_file(as_csv(ROWS, sign).encode(how))
    assert got.fees == SMALL and left(got) == {} and (got.rows_n, got.fees_rows, got.source, got.sheets, got.sheet) == (3, 3, "fees.csv", (), None)
    assert [(c["head"], c["column"]) for c in got.columns] == [("CPT", "code"), ("Mod", "modifier"), ("Description", "none"), ("Fee", "every")]
    assert got.columns[2]["samples"] == ["Office visit", "Caf\u00e9, read", "Dose"]
    assert read_file(f"99213{sign}72\n17000{sign}45\n".encode(how)).fees == {("99213", "", ""): 7200, ("17000", "", ""): 4500}, "no mark sticks to the first code"


def test_pasted_text_reads_as_a_file_does():
    assert read_text(as_csv(ROWS, "\t")).fees == SMALL and read_text(as_csv(ROWS)).source is None


def test_the_fees_as_the_page_and_the_guide_show_them_read_right():
    """The box's own example, typed as it stands there, gave no fee at all: its lines have two amounts of cells, so 26 stood in the column of the fees."""
    box = re.search(r'<textarea <!>[^>]* placeholder="([^"]+)"', (ROOT / "remitwatch" / "static" / "contracts.js").read_text(encoding="utf-8"))
    got = read_text(html.unescape(box[1]))
    assert got.fees == {("99213", "", ""): 11200, ("11102", "26", ""): 4550} and left(got) == {} and [c["column"] for c in got.columns] == ["code", "modifier", "every"]
    guide = (ROOT / "docs" / "OPERATIONS.md").read_text(encoding="utf-8")
    lines = re.search(r"one fee a line, the code first, as in `([^`]+)` or `([^`]+)`", " ".join(guide.split()))
    got = read_text("\n".join(lines.groups()))
    assert got.fees == {("99213", "", ""): 10000, ("88305", "26", ""): 4000} and left(got) == {}
    # and the guide's table of what a file has to look like
    table = re.search(r"This example is invented:\n\n((?:\|.*\n)+)", guide)[1].splitlines()
    rows = [[cell.strip() for cell in line.strip("|").split("|")] for line in table if not line.startswith("|---")]
    got = read_text(as_csv(rows))
    assert got.fees == {("99213", "", "office"): 10000, ("99213", "", "facility"): 7500, ("88305", "26", "office"): 4000, ("88305", "26", "facility"): 4000,
                        ("88305", "TC", "office"): 3000} and left(got) == {}


@pytest.mark.parametrize("sign", [", ", ",", "; ", "\t"])
@pytest.mark.parametrize("above", [[], [["Code", "Fee"]], [["CPT", "Facility fee"]], [["Invented Plan", "2026"]], [["Code", "Mod", "Fee"]], [["Invented Plan", "Region 4", "2026"]]])
def test_a_list_with_26_or_tc_on_some_of_its_lines(sign, above):
    lines = [["99213", "112.00"], ["99214", "$150"], ["88305", "26", "40.00"], ["88305", "tc", "30.5"], ["88305", "70.50"], ["J3301", "8.50"]]
    got = read_text("\n".join(sign.join(row) for row in [*above, *lines]))
    place = "facility" if above and "Facility fee" in above[0] else ""
    assert got.fees == {(code, part, place): cents for code, part, cents in (("99213", "", 11200), ("99214", "", 15000), ("88305", "26", 4000), ("88305", "TC", 3050),
                                                                           ("88305", "", 7050), ("J3301", "", 850))}
    assert left(got) == {} and got.rows_n == 6 and [c["column"] for c in got.columns] == ["code", "modifier", place or "every"]


def test_a_line_of_such_a_list_that_gives_no_fee_is_left_out_alone():
    got = read_text("99213, 112.00\n11102, 26, 45.50\n17000, 59, 45.00\n88305, TC\n99211, 26\n17110, N/A\n99215\nPage 1\nPage 2, of 3\n99212, 50\n")
    assert got.fees == {("99213", "", ""): 11200, ("11102", "26", ""): 4550, ("99212", "", ""): 5000}
    assert left(got) == {contracts.OTHER_MODIFIER: 1, contracts.NO_AMOUNT: 3, contracts.NOT_A_NUMBER: 1, contracts.NO_CODE: 2}
    # under a heading with a column for the modifier, 50 with nothing after it is a modifier with no fee
    got = read_text("CPT, Mod, Fee\n99213, 72.00\n88305, 26, 20.00\n99212, 50\n")
    assert got.fees == {("99213", "", ""): 7200, ("88305", "26", ""): 2000} and left(got) == {contracts.OTHER_MODIFIER: 1}


def test_a_fee_over_a_thousand_in_a_list_of_fees():
    """"1,050.00" on a line of its own list is one amount: its comma cut it in two, and no line of the list was read."""
    got = read_text("99213, 112.00\n17311, 1,050.00\n88305, TC, 1,030.00\n15271, $2,345.60\n11102, 26, 145.50\n17312, $1,234\n")
    assert left(got) == {} and got.fees == {("99213", "", ""): 11200, ("17311", "", ""): 105000, ("88305", "TC", ""): 103000, ("15271", "", ""): 234560,
                                            ("11102", "26", ""): 14550, ("17312", "", ""): 123400}
    assert read_text("99213, 112.00\n17311, 1,050.00\n").fees == {("99213", "", ""): 11200, ("17311", "", ""): 105000}, "and where no line has a modifier"
    # 26 at $234.50, or $26,234.50? Nobody can tell, so the line gives neither. With a blank after each comma, or after none, it is the modifier
    got = read_text("99213, 112.00\n11102, 26, 45.50\n17311, 26,234.50\n")
    assert got.fees == {("99213", "", ""): 11200, ("11102", "26", ""): 4550} and left(got) == {contracts.OTHER_COUNT: 1}
    assert read_text("99213,112.00\n17311,26,234.50\n").fees == {("99213", "", ""): 11200, ("17311", "26", ""): 23450}
    # with no blanks "1,234.50" can be one unit at $234.50 as well: such a line is left out, and a table of nothing else is asked about
    for text, want in (("99213,112.00\nJ3301,1,234.50\n", {("99213", "", ""): 11200}), ("88305,26,40.00\nJ3301,1,234.50\n", {("88305", "26", ""): 4000})):
        got = read_text(text)
        assert got.fees == want and left(got) == {contracts.OTHER_COUNT: 1}, text
    assert read_text("J3301, 1,234.50\n15271, 2,112.00\n").fees == {("J3301", "", ""): 123450, ("15271", "", ""): 211200}, "every fee of a list over a thousand"
    got = read_text("99213; 112.00\n17311; 1;234.50\n")
    assert got.fees == {("99213", "", ""): 11200} and left(got) == {contracts.OTHER_COUNT: 1}, "a semicolon cuts no amount"


def test_amounts_under_a_heading_of_words_say_that_the_cells_have_moved():
    """Rows with no cell for their description under a heading that has one: the amount below Fee is the charge."""
    for heads in (["CPT", "Description", "Fee", "Charge"], ["CPT", "Effective Date", "Fee", "Charge"], ["CPT", "Status", "Fee", "Charge"]):
        rows = [heads, ["99213", "72.00", "150.00"], ["17000", "60.00", "120.00"], ["17110", "90.00", "180.00"]]
        for got in both_ways(rows):
            assert got.fees == {} and left(got) == {contracts.NOT_SURE: 3}, heads
        assert read_text(as_csv(rows), columns={"code": 0, "every": 1}).fees == a_fee("99213:72 17000:60 17110:90")


def test_a_table_with_columns_of_its_own_is_never_taken_for_such_a_list():
    """26 can be a fee as well: under a heading that says so, or beside other fees in whole dollars, no cell is put in."""
    got = read_text("CPT,Office fee,Facility fee\n99211,26,20\n17110,112\n")
    assert got.fees == {("99211", "", "office"): 2600, ("99211", "", "facility"): 2000, ("17110", "", "office"): 11200}
    for text in ("99211,26,20\n99212,50,40\n17110,112\n", "99211,26,20\n99213,72,55\n17110,112\n", "99213,72.00,50.00\n88305,26,20.00\n17110,112.00\n"):
        assert read_text(text).fees == {}, "two columns of amounts: the person is asked"
    units = "J3301,1,234.50\n99213,2,112.00\n"
    assert read_text(units).fees == {} and read_text(units, columns={"code": 0, "every": 2}).fees == {("J3301", "", ""): 23450, ("99213", "", ""): 11200}


@pytest.mark.parametrize("heads, want", [
    (["CPT Code", "Modifier", "Non-Facility", "Facility"], ["code", "modifier", "office", "facility"]),
    (["HCPCS", "MOD", "NF Fee", "Fac Fee"], ["code", "modifier", "office", "facility"]),
    (["Procedure", "Mods", "Office Rate", "Facility Rate"], ["code", "modifier", "office", "facility"]),
    (["Code", "Description", "Allowed Amount", "Effective Date"], ["code", "none", "every", "none"]),
    (["Code", "Units", "Rate", "% of Medicare"], ["code", "none", "every", "none"]),
    (["CPT/Mod", "Mod", "Fee", "Billed Charge"], ["code", "modifier", "every", "none"]),
    (["Code Description", "Procedure Code", "Fee", "Charge"], ["none", "code", "every", "none"]),
    (["CPT", "Fee", "Medicare Fee", "Prior Fee"], ["code", "every", "none", "none"]),
])
def test_what_a_heading_says_a_column_is(heads, want):
    values = {"code": "99213", "modifier": "", "office": "72.00", "facility": "50.00", "every": "72.00", "none": "60.00"}
    words = {"Description": "Visit", "Code Description": "Visit", "Effective Date": "1/1/2026"}
    got = read_text(as_csv([heads, *([{**values, "code": code, **words}[h if h in words else w] for h, w in zip(heads, want)] for code in ("99213", "99214"))]))
    assert [c["column"] for c in got.columns] == want
    assert got.fees == {(code, "", place): cents for code in ("99213", "99214") for place, cents in (
        [("office", 7200), ("facility", 5000)] if "office" in want else [("", 7200)])}


def headed(got: contracts.Reading) -> list[tuple[str, str]]:
    return [(c["head"], c["column"]) for c in got.columns]


@pytest.mark.parametrize("make", [lambda rows: as_csv(rows).encode(), lambda rows: workbook({"Fees": rows})], ids=["CSV", "Excel"])
def test_columns_of_modifiers_are_read_as_one(make):
    """Whichever of them says 26, the fee is the reading's and never the whole service's; one with 26 and another beside it is neither."""
    rows = [["99213", "", "", "72.00"], ["88305", "26", "", "20.00"], ["88312", "", "TC", "60.00"], ["17000", "50", "", "90.00"], ["88304", "26", "59", "15.00"]]
    want = {("99213", "", ""): 7200, ("88305", "26", ""): 2000, ("88312", "TC", ""): 6000}
    # (the first of them can stand below more rows than are looked at)
    many = [[f"{11000 + k}", "", "", f"{50 + k / 4:.2f}"] for k in range(contracts.SEEN + 10)]
    got = read_file(make([["CPT", "MOD1", "MOD2", "Fee"], *many, *rows]), "fees")
    assert {key: fee for key, fee in got.fees.items() if key[0] in "99213 88305 88312"} == want and left(got) == {contracts.OTHER_MODIFIER: 2}
    for heads in (["CPT", "Modifier 1", "Modifier 2", "Fee"], ["CPT", "Mod 1", "Mod 2", "Fee"], ["CPT", "MOD1", "MOD2", "Fee"], ["CPT", "Modifier1", "Modifier2", "Fee"]):
        got = read_file(make([heads, *rows]), "fees")
        assert got.fees == want and left(got) == {contracts.OTHER_MODIFIER: 2} and got.left[0]["rows"] == [5, 6]
        assert headed(got) == [("CPT", "code"), (f"{heads[1]}, {heads[2]}", "modifier"), ("Fee", "every")] and got.columns[1]["samples"] == ["26", "TC", "50"]
    # a column that says a modifier in words is another thing
    got = read_file(make([["CPT", "Modifier", "Modifier Description", "Fee"], ["99213", "", "", "72.00"], ["88305", "26", "Professional component", "20.00"]]), "fees")
    assert got.fees == {("99213", "", ""): 7200, ("88305", "26", ""): 2000} and headed(got)[1:3] == [("Modifier", "modifier"), ("Modifier Description", "none")]


@pytest.mark.parametrize("head", ["Facility ID", "Facility No.", "Office Number", "Facility Indicator", "Non-Facility Flag", "Office Phone", "Facility NPI", "Fee Schedule ID"])
def test_a_heading_that_names_a_number_of_a_place_is_no_fee(head):
    for heads in (["CPT", head, "Rate"], ["CPT", "Rate", head]):
        got = read_text(as_csv([heads] + [[code if h == "CPT" else "1234" if h == head else fee for h in heads] for code, fee in (("99213", "72.00"), ("17000", "60.00"))]))
        assert got.fees == {("99213", "", ""): 7200, ("17000", "", ""): 6000} and (head, "none") in headed(got)
    assert read_text(as_csv([["Procedure No.", "Fee"], ["99213", "72.00"]])).columns[0]["column"] == "code", "the number of a procedure is its code"


def test_without_headings_the_values_say_which_column_is_which():
    got = read_text("Office visit,99213,72.00\nDestruction,17000,45\nReading,88305-26,20.00\n")
    assert got.fees == {("99213", "", ""): 7200, ("17000", "", ""): 4500, ("88305", "26", ""): 2000}
    assert [(c["head"], c["column"]) for c in got.columns] == [("Column 1", "none"), ("Column 2", "code"), ("Column 3", "every")]
    # of two columns of amounts nobody can say which is the fee: the person is asked
    text = "99213,72.00,50.00\n17000,45.00,40.00\n"
    got = read_text(text)
    assert got.fees == {} and [c["column"] for c in got.columns] == ["code", "none", "none"] and left(got) == {contracts.NOT_SURE: 2}
    assert read_text(text, columns={"code": 0, "facility": 2}).fees == {("99213", "", "facility"): 5000, ("17000", "", "facility"): 4000}
    assert read_text(text, columns={"code": 0, "office": "1", "facility": 2, "modifier": None}).fees_rows == 2


@pytest.mark.parametrize("heads, rows", [
    (["CPT", "Current", "Rate Effective 1/1/2026"], [[70, 72], [58, 60]]),
    (["CPT", "2025 Rate", "New for 2026"], [[70, 72], [58, 60]]),
    (["CPT", "Commercial Rate", "Medicare Advantage Rate"], [[90, 72], [80, 60]]),
    (["CPT", "Commercial Rate", "Medicare Rate"], [[90, 72], [80, 60]]),
    (["CPT", "Commercial", "Medicare"], [[90, 72], [80, 60]]),
    (["CPT", "Global Fee", "Professional Fee"], [[72, 38.5], [60, 30]]),
    (["CPT", "Physician", "PA Rate"], [[72, 61.2], [60, 51]]),
    (["CPT", "Rate", "ASC Rate"], [[72, 50], [60, 40]]),
    (["CPT", "Fee", "Paid"], [[72, 57.6], [60, 48]]),
    (["CPT", "Tier 1", "Tier 2"], [[72, 70], [60, 58]]),
    (["CPT", "Fee", "Non-Facility", "Facility"], [[70, 72, 50], [58, 60, 40]]),
    (["CPT", dt.datetime(2025, 1, 1), dt.datetime(2026, 1, 1)], [[70, 72], [58, 60]]),
    (["CPT", "Base Rate", "Adjusted Rate"], [[90, 99], [60, 66]]),
    (["CPT", "Fee", "Fee after Withhold"], [[100, 98], [80, 78.4]]),
    (["CPT", "Base Rate", "Rate Year 2"], [[100, 103], [80, 82.4]]),
    (["CPT", "Rate - PCP", "Rate - Specialist"], [[80, 72], [66, 60]]),
    (["CPT", "Commercial PPO Rate", "Medicare HMO Rate"], [[90, 72], [80, 60]]),
    (["CPT", "RBRVS Allowable", "Contract Rate (110%)"], [[90, 99], [60, 66]]),
    (["CPT", "Locality Fee", "115%"], [[90, 103.5], [60, 69]]),
    (["CPT", "Plan Pays", "Total Allowed (Plan + Patient)"], [[72, 90], [48, 60]]),
    (["CPT", "Insurance Rate", "Allowed incl. Member Share"], [[72, 90], [48, 60]]),
])
def test_two_columns_of_amounts_are_asked_about_unless_one_is_plainly_the_fee(heads, rows):
    """The old rate, a PA's or one part's fee was saved for every payment, and all that said so was "Not used" beside the other column."""
    rows = [[code, *amounts] for code, amounts in zip(("99213", "17000"), rows)]
    book = [workbook({"Fees": [heads, *rows]})] + ([as_csv([heads, *rows]).encode()] if isinstance(heads[1], str) else [])
    for data in book:
        got = read_file(data, "fees")
        assert got.fees == {} and left(got) == {contracts.NOT_SURE: 2} and headed(got)[0][1] == "code" and {c["column"] for c in got.columns[1:]} == {"none"}
        # and the person's word is taken for each of them
        for n in range(1, len(heads)):
            assert [*read_file(data, "fees", columns={"code": 0, "every": n}).fees.values()] == [round(r[n] * 100) for r in rows]


def test_the_fee_at_a_percent_is_never_taken_for_the_one_it_is_a_percent_of():
    """The adjusted fees stand under two lines of headings, and a new fee on some of the later rows alone: the ones beside them were taken."""
    for got in both_ways([["", "Fee Schedule", "", "Locality Adjusted", ""], ["CPT", "Non-Facility", "Facility", "Non-Facility", "Facility"], ["99213", 90, 65, 86, 62], ["17000", 60, 45, 57, 43]]):
        assert got.fees == {} and left(got) == {contracts.NOT_SURE: 2}
    many = [[f"{11000 + k}", 50 + k / 4, ""] for k in range(contracts.SEEN + 10)]
    for got in both_ways([["CPT", "Current Fee", "New Fee"], *many, ["99213", 70, 72]]):
        assert got.fees == {} and left(got) == {contracts.NOT_SURE: len(many) + 1}
    for got in both_ways([["CPT", "Current Fee", "New Fee"], *many, ["99213", 70, ""]]):
        assert len(got.fees) == len(many) + 1 and left(got) == {}, "a column with nothing in it is no fee"
    for got in both_ways([["CPT", "Fee", "Non-Office Fee"], ["99213", 90, 62.7], ["17000", 60, 41.8]]):
        assert got.fees == a_fee("99213:90 17000:60 99213@facility:62.7 17000@facility:41.8"), "what is no office is a facility"


@pytest.mark.parametrize("heads, row, fee", [
    (["CPT", "Charge", "Allowed"], [168, 72], 2), (["CPT", "Medicare", "Contract Rate"], [68, 72], 2), (["CPT", "Fee Schedule Amount", "Billed Charges"], [72, 168], 1),
    (["CPT", "Old Fee", "New Fee"], [70, 72], 2), (["CPT", "Medicare Fee", "% of Medicare", "Contract Rate"], [68, 110, 74.8], 3), (["CPT", "Work RVU", "Total RVU", "Fee"], [1.3, 2.61, 72], 3),
    (["CPT", "Units", "Global Days", "MUE", "Fee", "Copay"], [1, 10, 2, 72, 20], 4), (["CPT", "Rate", "Limiting Charge", "Patient's Share"], [72, 78.6, 14.4], 1),
    (["CPT", "Rate", "Rev Code", "Effective Date"], [72, 510, "1/1/2026"], 1), (["CPT", "Base Units", "Conversion Factor", "Fee"], [5, 38.5, 192.5], 3),
])
def test_a_column_known_to_be_another_thing_is_not_asked_about(heads, row, fee):
    got = read_text(as_csv([heads, ["99213", *row], ["17000", *row]]))
    assert got.fees == {(code, "", ""): round(row[fee - 1] * 100) for code in ("99213", "17000")} and left(got) == {}


def test_a_persons_word_on_the_columns_comes_before_the_headings():
    got = read_text("CPT,Fee,Old\n99213,72.00,60.00\n", columns={"code": 0, "every": 2})
    assert got.fees == {("99213", "", ""): 6000} and [c["column"] for c in got.columns] == ["code", "none", "every"]
    for wrong in ({"code": 0, "every": 0}, {"code": "x"}, {"guess": 1}, {"code": -1}, {"code": 60}, {"code": True}, ["code"], {"code": 1.5}):
        with pytest.raises(CannotSave) as said:
            read_text("99213,72.00", columns=wrong)
        assert str(said.value) == contracts.COLUMNS_SAY, wrong


def test_the_heading_is_found_under_a_title_and_the_title_is_counted():
    got = read_text("Invented Plan fee schedule\nEffective 2026-01-01,Region 4\n\nCPT,Description,Rate\n99213,Visit,72.00\n")
    assert got.fees == {("99213", "", ""): 7200} and left(got) == {contracts.NO_CODE: 2} and got.left[0]["rows"] == [1, 2]
    assert [c["head"] for c in got.columns] == ["CPT", "Description", "Rate"]


@pytest.mark.parametrize("cell, code, part", [
    ("99213", "99213", ""), (99213, "99213", ""), (99213.0, "99213", ""), ("99213.0", "99213", ""), (" j3301 ", "J3301", ""), ("0446T", "0446T", ""), ("0446t", "0446T", ""),
    ("11102-26", "11102", "26"), ("88305 TC", "88305", "TC"), ("88305 - tc", "88305", "TC"), ("88305/26", "88305", "26"), ("V2020", "V2020", ""),
])
def test_a_code_as_it_can_be_written(cell, code, part):
    assert contracts._code(cell) == (code, [part] if part else [])


@pytest.mark.parametrize("cell", ["", None, True, "9921", "992133", "W1234", "Z1234", "99213A", "ABCDE", "992 13", "99213.5", 9921.0, "J33O1", "99213 office"])
def test_what_is_no_code(cell):
    assert contracts._code(cell) is None


@pytest.mark.parametrize("cell, want", [
    ("$1,234.50", 123450), ("1234.5", 123450), (1234.5, 123450), ("$ 72", 7200), ("72.", 7200), (".5", 50), (72, 7200), ("72.005", 7201), (0.07, 7), (1e-7, contracts.ZERO), ("100,000", 10_000_000),
    ("0.144", 14.4), (0.144, 14.4), ("$.0125", 1.25), (0.1 + 0.2, 30), ("0.14404", 14.4), ("0.005", 0.5), ("0.0049", contracts.ZERO), ("0.999", 99.9), ("1.005", 101), (-0.144, contracts.BELOW_ZERO),
    ("0", contracts.ZERO), ("0.00", contracts.ZERO), (0, contracts.ZERO), ("0.001", contracts.ZERO), ("-5", contracts.BELOW_ZERO), ("($5.00)", contracts.BELOW_ZERO), ("$-5", contracts.BELOW_ZERO), (-5.5, contracts.BELOW_ZERO),
    ("N/A", contracts.NOT_A_NUMBER), ("BR", contracts.NOT_A_NUMBER), ("1,23", contracts.NOT_A_NUMBER), ("12.3.4", contracts.NOT_A_NUMBER), ("5%", contracts.NOT_A_NUMBER), ("(5", contracts.NOT_A_NUMBER), (True, contracts.NOT_A_NUMBER),
    ("1e5", contracts.NOT_A_NUMBER), (float("nan"), contracts.NOT_A_NUMBER), (float("inf"), contracts.NOT_A_NUMBER), ("\u0661\u0662", contracts.NOT_A_NUMBER), (dt.datetime(2026, 1, 1), contracts.NOT_A_NUMBER), ("=1+1", contracts.NOT_A_NUMBER),
    ("100000.01", contracts.TOO_MUCH), (10 ** 9, contracts.TOO_MUCH), ("9" * 5000, contracts.TOO_MUCH), (1e300, contracts.TOO_MUCH), ("", contracts.NO_AMOUNT), (None, contracts.NO_AMOUNT), ("-", contracts.NO_AMOUNT), (" \u2013 ", contracts.NO_AMOUNT),
])
def test_an_amount_as_it_can_be_written(cell, want):
    assert contracts._cents(cell) == want


def test_every_row_left_out_is_counted_with_its_own_reason():
    rows = [["CPT", "Mod", "Fee"], ["99213", "", "72"], ["99213", "50", "72"], ["99213", "26 TC", "72"], ["88305", "26", "20"], ["88305-26", "TC", "20"], ["88305", "TC", "30"], ["99214", "", "0"],
            ["99215", "", "-4"], ["17000", "", "N/A"], ["17003", "", ""], ["17004", "", "200000"], ["Page 2", "", "5"], ["", "", "72"], ["99213", "none", "72.00"]]
    got = read_text(as_csv(rows))
    assert left(got) == {contracts.OTHER_MODIFIER: 3, contracts.NO_CODE: 2, contracts.ZERO: 1, contracts.BELOW_ZERO: 1, contracts.NOT_A_NUMBER: 1, contracts.NO_AMOUNT: 1, contracts.TOO_MUCH: 1}
    assert got.fees == {("99213", "", ""): 7200, ("88305", "26", ""): 2000, ("88305", "TC", ""): 3000} and (got.rows_n, got.fees_rows) == (14, 4)
    assert got.left[0] == {"why": contracts.OTHER_MODIFIER, "n": 3, "rows": [3, 4, 6]}, "the most first, by the file's own row numbers"


def test_a_code_with_two_fees_has_none():
    got = read_text("CPT,Mod,Fee\n99213,,72\n99213,,72.00\n99214,,100\n99214,,105\n99214,26,40\n99214,,100\n")
    assert got.fees == {("99213", "", ""): 7200, ("99214", "26", ""): 4000} and left(got) == {contracts.TWO_FEES: 3} and got.left[0]["rows"] == [4, 5, 7]
    got = read_text("CPT,Office fee,Facility fee\n99213,72,50\n99213,72,55\n99214,100,\n99214,,60\n")
    assert got.fees == {("99214", "", "office"): 10000, ("99214", "", "facility"): 6000}, "neither place of a code of two facility fees; two rows that each give one"


def test_a_row_cut_at_the_comma_of_its_amount_is_left_out_not_read_short():
    """99213,Visit,1,234.50 without its quotes has five cells where the others have three: one dollar would be a fee nobody agreed."""
    got = read_text("CPT,Description,Fee\n99213,Visit,72.00\n17000,Destruction,45.00\n99214,Visit,1,234.50\n88305,Path,TC,30.00\n")
    assert got.fees == {("99213", "", ""): 7200, ("17000", "", ""): 4500} and left(got) == {contracts.OTHER_COUNT: 2}


@pytest.mark.parametrize("text, fees, out", [
    # nothing right of the fees but a note now and then: 1,234.50 has as many cells as the heading, or one more that is empty
    ("CPT,Fee,Notes\n99213,72.00,\n17000,60.00,\n17311,1,234.50,\n14040,1,100.00\n", {"99213": 7200, "17000": 6000}, 2),
    ("Code,Fee,Per\n99213,72.00,visit\n17311,1,234.50\n", {"99213": 7200}, 1),
    ("CPT,Fee,Notes\n17311,1,234.50\n17312,2,100\n14040,1,100.00\n", {}, 3),
    ("CPT,Fee,Effective Date\n99213,72,1/1/2026\n17311,1,234\n", {"99213": 7200}, 1),
    # the next column is in use, or holds such numbers by its heading: 72 is a fee, and only a cell too many says that it was cut
    ("CPT,Fee,Rev Code\n99213,72,510\n17000,60,361\n17311,1,234,361\n", {"99213": 7200, "17000": 6000}, 1),
    ("CPT,Fee,Medicare\n99213,72,101.50\n17311,1,234.50,\n", {"99213": 7200}, 1),
])
def test_an_amount_cut_at_its_comma_is_left_out_whatever_stands_right_of_it(text, fees, out):
    got = read_text(text)
    assert got.fees == {(code, "", ""): cents for code, cents in fees.items()} and left(got) == {contracts.OTHER_COUNT: out}


def test_an_amount_cut_at_its_comma_beside_another_fee():
    got = read_text("CPT,Modifier,Fee,Notes\n99213,,72.00,\n88305,26,1,234.50,\n")
    assert got.fees == {("99213", "", ""): 7200} and left(got) == {contracts.OTHER_COUNT: 1}
    got = read_text("CPT,Non-Facility,Facility\n99213,72,150\n17000,60.00,45.00\n14040,1,100.00,\n14041,900.00,1,050.00\n")
    assert got.fees == {("99213", "", "office"): 7200, ("99213", "", "facility"): 15000, ("17000", "", "office"): 6000, ("17000", "", "facility"): 4500}
    assert left(got) == {contracts.OTHER_COUNT: 2}


# --------------------------------------------------------------------------------------------------------------- several tables in one file
PLACED = [["CPT", "Non-Facility", "Facility"], ["99213", 72, 50], ["17000", 60, 40]]
DRUGS = [["HCPCS", "Description", "Rate"], ["J3301", "Dose", 8.5], ["J1100", "Dose", 0.5]]
IN_PLACES, OF_DRUGS = "99213@office:72 99213@facility:50 17000@office:60 17000@facility:40", "J3301:8.5 J1100:0.5"


def both_ways(rows: list[list], **about):
    """The rows as a CSV and as a workbook."""
    for data in (as_csv(rows).encode(), workbook({"Fees": rows})):
        yield read_file(data, "fees", **about)


def test_each_table_of_a_file_is_read_by_its_own_heading():
    """A drug's fee was a facility's alone, because the table above it had its facility fees in that column."""
    for rows, words in ((PLACED + [["", ""]] + DRUGS, 2), (DRUGS + PLACED, 3), (PLACED + [["Drugs, per dose"], ["Drug", "Unit", "Rate"]] + DRUGS[1:], 2)):
        for got in both_ways(rows):
            assert got.fees == a_fee(f"{IN_PLACES} {OF_DRUGS}") and set(left(got)) == {contracts.NO_CODE}, "the headings and titles among the fees are counted"
    # a heading once more, as on each new page, goes on with its table
    for got in both_ways([*PLACED, ["Page 2"], PLACED[0], ["17110", 90, 70]]):
        assert got.fees == a_fee(IN_PLACES + " 17110@office:90 17110@facility:70") and left(got) == {contracts.NO_CODE: 2} and len(got.columns) == 3
    # a table that cannot be read is left out, and what a person says is for the one the page shows
    for got in both_ways([*PLACED, ["CPT", "Current", "New"], ["17110", 85, 90]]):
        assert got.fees == a_fee(IN_PLACES) and left(got) == {contracts.NO_CODE: 1, contracts.OTHER_TABLE: 1}
    for got in both_ways([*PLACED, *DRUGS], columns={"code": 0, "facility": 1}):
        assert got.fees == a_fee("99213@facility:72 17000@facility:60 " + OF_DRUGS)
    for got in both_ways([["99211", 25], *PLACED]):
        assert got.fees == a_fee(IN_PLACES) and left(got) == {contracts.ABOVE: 1}


def test_a_heading_is_found_below_a_long_title_and_above_a_long_note():
    """The heading of this one names no column of codes, so it is looked for: among the fifty rows above the first fee."""
    title, note = [[f"Line {n} of the letter"] for n in range(30)], [[f"Note {n}"] for n in range(12)]
    for heads in (["CPT", "Non-Facility", "Facility"], ["Service", "Non-Facility", "Facility"]):
        for got in both_ways([*title, heads, *note, *PLACED[1:]]):
            assert got.fees == a_fee(IN_PLACES) and left(got) == {contracts.NO_CODE: 42} and headed(got)[1:] == [("Non-Facility", "office"), ("Facility", "facility")]


def test_a_column_is_what_at_least_half_of_its_values_are():
    for got in both_ways([["99213", 72], ["99214", "BR"]]):
        assert got.fees == a_fee("99213:72") and left(got) == {contracts.NOT_A_NUMBER: 1}
    for got in both_ways([["99213", 72], ["99214", "BR"], ["99215", "BR"]]):
        assert got.fees == {} and headed(got) == [("Column 1", "code"), ("Column 2", "none")]
    seen = contracts._Seen(contracts._Part([(1, ["99213", 72]), (2, ["Local", 60, "17000"])]))
    assert (seen.codes(0), seen.money(1)) == (1, 2)


def test_a_title_says_where_the_fees_below_it_hold_and_for_which_plans():
    one, two = [["CPT", "Fee"], ["99213", 72], ["17000", 60]], [["99213", 50], ["17110", 70]]
    want = a_fee("99213@office:72 17000@office:60 99213@facility:50 17110@facility:70")
    for rows in ([["Non-Facility Fee Schedule"], *one, ["Facility Fee Schedule"], one[0], *two], [one[0], ["Non-Facility"], *one[1:], ["Facility"], *two]):
        for got in both_ways(rows):
            assert got.fees == want and set(left(got)) == {contracts.NO_CODE}
    # one title alone: is there another file for the other place?
    for got in both_ways([["Non-Facility Fee Schedule"], *one]):
        assert got.fees == {} and left(got) == {contracts.ONE_PLACE: 2, contracts.NO_CODE: 1}
    for got in both_ways([["Non-Facility Fee Schedule"], *one], columns={"code": 0, "office": 1}):
        assert got.fees == a_fee("99213@office:72 17000@office:60")
    # a contract is for one of them: which, no file says
    plans = [["Commercial PPO"], *one, ["Medicare Advantage"], one[0], ["17110", 65]]
    for got in both_ways(plans):
        assert got.fees == {} and left(got) == {contracts.NO_CODE: 3, contracts.WHOSE_FEES: 2, contracts.OTHER_PLANS: 1} and headed(got) == [("CPT", "code"), ("Fee", "none")]
    for got in both_ways(plans, columns={"code": 0, "every": 1}):
        assert got.fees == a_fee("99213:72 17000:60") and left(got) == {contracts.NO_CODE: 3, contracts.OTHER_PLANS: 1}
    for titles in (["Commercial PPO, HMO", "Commercial"], ["100 Commercial Street", "Medicaid members need a referral"], ["PPO", "PPO, page 2"]):
        for got in both_ways([titles[:1], *one, titles[1:], ["17110", 65]]):
            assert got.fees == a_fee("99213:72 17000:60 17110:65") and left(got) == {contracts.NO_CODE: 2}


def test_tables_that_stand_side_by_side_are_each_read():
    for heads in (["CPT", "Fee", "CPT", "Fee"], ["CPT", "Fee", "", "CPT", "Fee"], []):
        gap = [""] * (len(heads) == 5)
        for got in both_ways([*[heads][:len(heads)], ["99213", 72, *gap, "17000", 60], ["99214", 100, *gap, "17110", 90], ["99215", 150]]):
            assert got.fees == a_fee("99213:72 17000:60 99214:100 17110:90 99215:150") and left(got) == {} and got.rows_n == 5, "a pair is a row"
    for got in both_ways([[*a, *b] for a, b in zip(PLACED, DRUGS)]):
        assert got.fees == a_fee(f"{IN_PLACES} {OF_DRUGS}") and left(got) == {}
    one = [["CPT", "Fee"], ["99213", 72], ["99214", 100, "17110", 90], ["17000", 60]]
    assert read_file(workbook({"Fees": one}), "fees").fees == a_fee("99213:72 99214:100 17110:90 17000:60")
    got = read_text(as_csv(one))
    assert got.fees == a_fee("99213:72 17000:60") and left(got) == {contracts.OTHER_COUNT: 2}, "in text a line longer than the others can be one whose amounts were cut"


@pytest.mark.parametrize("rows, fees, out", [
    ([["CPT", "Fee"], ["99202-99205", 80], ["99211 - 99212", 40], ["99202-05", 80], ["99213, 99214", 72], ["99213\n99214", 72], ["17000", 60]], "17000:60", 5),
    ([["99211 - 99215", 70], ["17000", 60], ["17110", 90]], "17000:60 17110:90", 1), ([["99211 to 99215", "BR"], ["17000", 60], ["17110", 90]], "17000:60 17110:90", 1),
    ([["CPT From", "CPT To", "Rate"], ["99202", "99205", 80], ["17000", "17000", 60]], "17000:60", 1),
])
def test_a_row_for_several_codes_is_left_out_and_counted(rows, fees, out):
    """Of 99202 to 99205 the first alone had a fee, and nothing said that the others were gone; a first line that is a range was taken for the heading."""
    for got in both_ways(rows):
        assert got.fees == a_fee(fees) and left(got) == {contracts.SEVERAL: out} and got.rows_n == len(rows) - (rows[0][0][:3] == "CPT")


def test_a_row_that_says_its_own_place():
    rows = [["99213", 11, 72], ["99213", 22, 50], ["17000", 11, 60], ["17110", 24, 70], ["11102", "11, 22", 45], ["11103", None, 30]]
    want = a_fee("99213@office:72 99213@facility:50 17000@office:60 17110@facility:70 11102:45 11103:30")
    for got in both_ways([["CPT", "POS", "Fee"], *rows]):
        assert got.fees == want and left(got) == {} and headed(got) == [("CPT", "code"), ("POS", "none"), ("Fee", "every")]
    words = [["99213", "Office", 72], ["99213", "Facility", 50], ["17000", "Non-Facility", 60], ["17110", "Outpatient hospital", 70], ["11102", "Both", 45], ["11103", "", 30]]
    for heads in (["CPT", "Place of Service", "Fee"], ["CPT", "Setting", "Fee"]):
        for got in both_ways([heads, *words]):
            assert got.fees == want and left(got) == {}
    for got in both_ways([["CPT", "F/NF", "Fee"], ["99213", "NF", 72], ["99213", "F", 50]]):
        assert got.fees == a_fee("99213@office:72 99213@facility:50")
    for got in both_ways([["CPT", "Place", "Fee"], ["99213", "Office", 72], ["17000", "Telehealth", 60]]):
        assert got.fees == a_fee("99213@office:72") and left(got) == {contracts.OTHER_PLACE: 1}


@pytest.mark.parametrize("heads, rows, fees, out", [
    (["CPT", "Specialty", "Fee"], [["99213", "Dermatology", 72], ["99213", "Internal Medicine", 80], ["99204", "Internal Medicine", 150], ["17000", "Dermatology", 60], ["17110", "", 90]],
     "99213:72 17000:60 17110:90", {"FOR_SOME": 2}),
    (["CPT", "Provider Type", "Fee"], [["99213", "MD", 72], ["99213", "NP/PA", 61.2], ["17000", "Physician", 60], ["11102", "PA", 38]], "99213:72 17000:60", {"FOR_SOME": 2}),
    (["CPT", "Provider Type", "Fee"], [["99213", "", 72], ["11102", "Physician Assistant", 38], ["17000", "MD/DO/NP/PA", 60], ["17110", "All providers", 90]],
     "99213:72 17000:60 17110:90", {"FOR_SOME": 1}),
    (["CPT", "Provider Type", "Fee"], [["99213", "PA", 61.2], ["17000", "PA", 51]], "", {"FOR_SOME": 2}),
    # (PA is a state too; a code with one fee in each of them has it everywhere)
    (["CPT", "State", "Fee"], [["99213", "KY", 72], ["17000", "PA", 60], ["11102", "KY", 45], ["11102", "PA", 45]], "11102:45", {"FOR_SOME": 2}),
    (["CPT", "State", "Fee"], [["99213", "KY", 72], ["17000", "KY", 60]], "99213:72 17000:60", {}),
    (["CPT", "Locality", "Fee"], [["99213", 0, 72], ["17000", 5, 60]], "", {"FOR_SOME": 2}),
    (["CPT", "Product", "Fee"], [["99213", "Commercial", 90], ["17000", "Commercial", 70], ["11102", "Medicare Advantage", 38]], "", {"FOR_SOME": 3}),
    (["CPT", "Plan ID", "Fee"], [["99213", "P-1", 90], ["17000", "P-2", 70]], "", {"FOR_SOME": 2}),
    (["CPT", "Product", "Fee"], [["99213", "", 90], ["99213", "Medicare Advantage", 72], ["17000", "", 70]], "17000:70", {"TWO_FEES": 2}),
    (["CPT", "Effective", "Expires", "Fee"], [["99213", "1/1/2026", "", 72], ["17000", "1/1/2025", "12/31/2025", 58]], "99213:72", {"FOR_SOME": 1}),
    (["CPT", "Term Date", "Fee"], [["99213", "12/31/9999", 72], ["17000", "2025-12-31", 58], ["17110", 20251231, 88], ["11102", int("9999" + "1231"), 45]], "99213:72 11102:45", {"FOR_SOME": 2}),
    (["CPT", "End Date", "Fee"], [["99213", "12/31/2026", 72], ["17000", "12/31/2026", 58]], "99213:72 17000:58", {}),
    # (what tells no two rows apart, and what is another number, says nothing)
    (["CPT", "Physician RVU", "Provider Charge", "Fee"], [["99213", 1.3, 160, 72], ["17000", 0.61, 120, 60]], "99213:72 17000:60", {}),
    (["HCPCS", "Product NDC", "Product Name", "Fee"], [["J3301", "ABC-12", "Kenalog", 1.9], ["J1100", "DEF-34", "Dexamethasone", 0.15]], "J3301:1.9 J1100:0.15", {}),
    (["HCPCS", "Specialty Drug", "Special Notes", "Fee"], [["J3301", "N", "Per dose", 1.9], ["J1100", "Y", "", 0.15]], "J3301:1.9 J1100:0.15", {}),
])
def test_a_fee_for_some_only_is_not_the_contracts(heads, rows, fees, out):
    """A PA's fee, another specialty's, another state's, or last year's: where the code had no other row, it was held against every payment."""
    for got in both_ways([heads, *rows]):
        assert got.fees == a_fee(fees) and left(got) == {getattr(contracts, why): n for why, n in out.items()}


def test_a_day_of_a_workbook_ends_a_fee_too():
    got = read_file(workbook({"Fees": [["CPT", "End Date", "Fee"], ["99213", dt.datetime(2026, 12, 31), 72], ["17000", dt.datetime(2025, 12, 31), 58]]}), "fees.xlsx")
    assert got.fees == a_fee("99213:72") and left(got) == {contracts.FOR_SOME: 1}


def test_what_another_cell_says_of_the_fee():
    """The fee of one part is never the whole service's, and 45 percent of a charge is no 45 dollars."""
    for heads in (["CPT", "Component", "Fee"], ["CPT", "Type", "Fee"], ["CPT", "Billing", "Fee"]):
        for got in both_ways([heads, ["88305", "Global", 72], ["88312", "Prof", 27]]):
            assert got.fees == a_fee("88305:72 88312-26:27") and left(got) == {}
    for got in both_ways([["CPT", "Billing", "Fee"], ["88305", "G", 72], ["88312", "P", 27], ["88304", "T", 20]]):
        assert got.fees == a_fee("88305:72") and left(got) == {contracts.A_PART: 2}
    for got in both_ways([["CPT", "Mod", "Billing", "Fee"], ["88305", "", "G", 72], ["88312", "26", "P", 27], ["88304", "", "T", 20]]):
        assert got.fees == a_fee("88305:72 88312-26:27") and left(got) == {contracts.A_PART: 1}, "the modifier says it as well"
    for how in ("Percent", "PCT", "%", "POC", "percentage"):
        for got in both_ways([["CPT", "Rate", "Rate Type"], ["99213", 72, "Flat"], ["J3301", 45, how]]):
            assert got.fees == a_fee("99213:72") and left(got) == {contracts.A_PERCENT: 1}
    for got in both_ways([["HCPCS", "Billing Units", "Fee"], ["J3301", 1, 1.9], ["J1100", 10, 1.5]]):
        assert got.fees == a_fee("J3301:1.9") and left(got) == {contracts.SEVERAL_UNITS: 1}
    for got in both_ways([["CPT", "Component", "Fee"], ["88305", "Global", 72], ["88305", "Professional", 38.5], ["88305", "Technical", 33.5], ["88312", "Professional", 25]]):
        assert got.fees == a_fee("88305:72 88305-26:38.5 88305-TC:33.5 88312-26:25") and left(got) == {}
    for got in both_ways([["CPT", "Description", "Fee"], ["88305", "Tissue exam, professional component", 38.5], ["88312", "Special stains (TC)", 33.5], ["99213", "Office visit", 72]]):
        assert got.fees == a_fee("99213:72") and left(got) == {contracts.A_PART: 2}
    for got in both_ways([["CPT", "Rate Type", "Rate"], ["99213", "Fee schedule", 72], ["J3301", "% of Charges", 45], ["J1100", "ASP + 6%", 1], ["J7999", "Cream 1% of 30 g", 40]]):
        assert got.fees == a_fee("99213:72 J7999:40") and left(got) == {contracts.A_PERCENT: 2}
    for got in both_ways([["Service", "Fee"], ["99213 Office visit", 72], ["17000 Destruction", 60]]):
        assert got.fees == {} and left(got) == {contracts.IN_WORDS: 2, contracts.NO_CODE: 1}


# ------------------------------------------------------------------------------------------------------------------------- lines of text
def lines_read(*lines: str, **about):
    """The lines pasted, and as a PDF."""
    for got in (read_text("\n".join(lines), **about), read_file(pdf(list(lines)), "fees.pdf", **about)):
        yield got


@pytest.mark.parametrize("above", [
    ["Conversion factor: 38.50", "Code Description Fee"], ["Office visits and more"], ["Facility: Invented Dermatology"], ["Telephone and facsimile", "Code Fee"],
    ["Fees hold in the office and in a facility.", "CPT Description Rate"], ["Our office manager", "CPT Rate"], ["Professional Fee Schedule", "CPT Description Rate"],
])
def test_a_sentence_above_the_fees_says_no_place(above):
    """"Conversion factor" holds the letters "fac": every fee of such a file was a facility's alone, and no payment of an office had one."""
    for got in lines_read(*above, "99213 Established patient $72.00", "Office visits", "Technical component charges", "17000 Destruction $60.00", "Facility services 2 of 3"):
        assert got.fees == a_fee("99213:72 17000:60") and set(left(got)) == {contracts.NO_CODE}


@pytest.mark.parametrize("heading, want", [
    (["CPT Description Non-Facility Facility"], ("office", "facility")), (["CPT Facility Non-Facility"], ("facility", "office")), (["Non-Facility Facility", "CPT Description Fee Fee"], ("office", "facility")),
    (["CPT Description POS 11 POS 22"], ("office", "facility")), (["Code Office Fee Fac. Fee"], ("office", "facility")),
    # which of the two is which is nowhere said, or not in the order of the amounts
    (["Fees hold in the office and in a facility.", "Code Description 2025 2026"], None), (["CPT Description Medicare Fee Plan Fee"], None), (["CPT Description Global Professional"], None),
    (["CPT Description Charge Allowed"], None), (["Facility", "CPT Description Non-Facility Fee Fee"], None), (["CPT Description Non- Facility", "Facility Fee Fee"], None), ([], None),
])
def test_two_amounts_a_line_go_by_one_line_of_the_heading(heading, want):
    for got in lines_read("Invented Plan", *heading, "99213 Visit $72.00 $50.00", "17000 Destruction $60.00 $40.00"):
        assert [c["column"] for c in got.columns] == ["code", "modifier", *(want or ("none", "none"))]
        assert got.fees == (a_fee(" ".join(f"{code}@{place}:{fee}" for code, two in (("99213", (72, 50)), ("17000", (60, 40))) for place, fee in zip(want, two))) if want else {})
        assert want or left(got)[contracts.NOT_SURE] == 2


def test_tables_of_lines_are_told_apart_as_those_of_a_sheet_are():
    for got in lines_read("CPT Non-Facility Facility", "99213 72.00 50.00", "17000 60.00 40.00", "HCPCS Description Rate", "J3301 Dose 8.50", "J1100 Dose 0.50"):
        assert got.fees == a_fee(f"{IN_PLACES} {OF_DRUGS}") and set(left(got)) == {contracts.NO_CODE}
    for got in lines_read("Code Description Fee", "Non-Facility", "99213 Visit 72.00", "17000 Destruction 60.00", "Facility", "99213 Visit 50.00", "17000 Destruction 40.00"):
        assert got.fees == a_fee(IN_PLACES)
    for got in lines_read("Facility fee schedule", "CPT Description Rate", "99213 Visit 50.00"):
        assert got.fees == {} and left(got) == {contracts.NO_CODE: 2, contracts.ONE_PLACE: 1}
    for got in lines_read("CPT Fee CPT Fee", "99213 $72.00 17000 $60.00", "99214 $100.00 17110 $90.00", "99215 $150.00"):
        assert got.fees == a_fee("99213:72 17000:60 99214:100 17110:90 99215:150") and left(got) == {contracts.NO_CODE: 1}
    plans = ["Commercial", "CPT Rate", "99213 72.00", "17000 60.00", "Medicare Advantage", "CPT Rate", "17110 65.00"]
    for got in lines_read(*plans):
        assert got.fees == {} and left(got) == {contracts.NO_CODE: 4, contracts.WHOSE_FEES: 2, contracts.OTHER_PLANS: 1}
    for got in lines_read(*plans, columns={"code": 0, "modifier": 1, "every": 2}):
        assert got.fees == a_fee("99213:72 17000:60") and left(got) == {contracts.NO_CODE: 4, contracts.OTHER_PLANS: 1}


def test_a_modifier_behind_the_words_of_a_line_is_its_own():
    """Code, Description, Mod, Fee: the reading's $38.50 was the fee of the whole exam."""
    lines = ["88305 Tissue exam 26 $38.50", "88312 Special stains TC $60.00", "99213 Office visit level 3 $72.00", "11200 Removal of up to 15 tags $80.00", "88304 Tissue exam (26) $20.00"]
    for heading in ([], ["Code Description Mod Fee"], ["Code Description Fee"]):
        for got in lines_read(*heading, *lines):
            assert got.fees == a_fee("88305-26:38.5 88312-TC:60 99213:72 11200:80 88304-26:20") and set(left(got)) <= {contracts.NO_CODE}
    # another modifier counts there where the heading names a column of them; one part in words is no whole service
    for got in lines_read("Code Description Mod Fee", "17000 Destruction 59 $60.00", "99213 Office visit $72.00", "88305 Tissue exam, professional component $38.50"):
        assert got.fees == a_fee("99213:72") and left(got) == {contracts.NO_CODE: 1, contracts.OTHER_MODIFIER: 1, contracts.A_PART: 1}
    for got in lines_read("Description CPT Fee", "Office visit, established 99213 $72.00", "Tissue exam 88305 26 $38.50", "The fee for 17000 is $60.00 from May 1"):
        assert got.fees == a_fee("99213:72 88305-26:38.5") and left(got) == {contracts.NO_CODE: 1, contracts.IN_WORDS: 1}


def test_no_line_with_several_codes_or_a_second_fee_is_read_for_one():
    for got in lines_read("99202 - 99205 New patient visits $80.00", "99211 99212 $40.00", "Visits 99213-99215 $90.00", "17000 First lesion 60.00, each additional 5.00", "17110 Destruction $90.00",
                          "11102 Biopsy $45.00"):
        assert got.fees == a_fee("17110:90 11102:45") and left(got) == {contracts.SEVERAL: 3, contracts.OTHER_COUNT: 1}
    for got in lines_read("CPT Non-Facility Facility", "99213 72.00 50.00", "17000 60.00 40.00", "17003 5.00 each, up to 14 3.00", "11102 45.00 30.00 less half for the second"):
        assert got.fees == a_fee(IN_PLACES) and left(got) == {contracts.NO_CODE: 1, contracts.OTHER_COUNT: 2}


def test_whole_dollars_and_decimal_commas():
    """"99213 112" was refused as a row with no amount, and 72,50 was read as a fee of fifty dollars for a modifier 72."""
    for lines, fees in (("99213 112\n99214 150", "99213:112 99214:150"), ("99213 Office visit level 3 112\n17000 Destruction 60\n17110 90", "99213:112 17000:60 17110:90"), ("99213 - 72\n17000 - 60", "99213:72 17000:60"),
                        ("CPT Description Non-Facility Facility\n99213 Visit 72 50\n17000 Destruction 60 40", IN_PLACES)):
        for got in lines_read(*lines.splitlines()):
            assert got.fees == a_fee(fees) and set(left(got)) <= {contracts.NO_CODE}, lines
    # among amounts with cents a number at the end can be the last of the words
    for got in lines_read("99213 Office visit 72.00", "17000 Destruction 60", "99214 Office visit level 4", "17110 Destruction 72.5", "11102 Biopsy 45.00"):
        assert got.fees == a_fee("99213:72 11102:45") and left(got) == {contracts.NO_CENTS: 2, contracts.NO_AMOUNT: 1}
    for got in lines_read("99213 72.00", "17000 Destruction 60", "17110 88"):
        assert got.fees == a_fee("99213:72 17110:88") and left(got) == {contracts.NO_CENTS: 1}
    for text in ("Code;Fee\n99213;72,50\n99214;26,50\n", "99213\t72,50\n99214\t1.026,50\n", "99213 72,50\n99214 26,50", 'CPT,Fee\n99213,"72,50"\n99214,"$26,50"\n'):
        with pytest.raises(CannotSave) as said:
            read_text(text)
        assert str(said.value) == contracts.COMMAS, text
    with pytest.raises(CannotSave) as said:
        read_file(workbook({"Fees": [["CPT", "Fee"], ["99213", "72,50"]]}), "fees.xlsx")
    assert str(said.value) == contracts.COMMAS
    assert read_text("CPT;Fee\n99213;150,110\n99214;1,110\n17000;60\n").fees == a_fee("99214:1110 17000:60"), "a comma before three digits is none of these"


def test_lines_of_text_give_the_code_that_begins_them_and_the_amounts():
    got = read_text("Fee schedule 2026\nCode Description Fee\n99213 Office visit, est 20-29 min $72.00\n11102-26 Biopsy 1.25 cm 45.10\n88305 TC Tissue exam 1,030.00\nJ3301 Dose per 10 mg $8.50\n"
                    "99214 Office visit BR\nPage 1 of 2\n17000 Destruction $ 45.00\n")
    assert got.fees == {("99213", "", ""): 7200, ("11102", "26", ""): 4510, ("88305", "TC", ""): 103000, ("J3301", "", ""): 850, ("17000", "", ""): 4500}
    assert left(got) == {contracts.NO_CODE: 3, contracts.NO_AMOUNT: 1} and [c["column"] for c in got.columns] == ["code", "modifier", "every"]


def test_a_number_in_whole_dollars_beside_the_amounts_is_another_fee():
    """Two years of which one is in whole dollars: the other one was read as the fee, whichever year it was."""
    for lines in (["CPT Description 2025 2026", "99213 Office visit 70 72.25", "99214 Office visit 100 104.25", "17000 Destruction 58.5 60.25", "17110 Destruction 85 88.75"],
                  ["CPT Description PPO Exchange", "99213 Office visit 72.25 57", "17000 Destruction 60.25 48", "17110 Destruction 90.50 72"]):
        for got in lines_read(*lines):
            assert got.fees == {} and set(left(got)) <= {contracts.NOT_SURE, contracts.NO_CODE, contracts.OTHER_COUNT}
    for got in lines_read("HCPCS Description Rate", "J3301 Triamcinolone 1.90 10 mg", "J1100 Dexamethasone 0.15 1 mg", "J0585 Botulinum toxin 6.15 1 unit"):
        assert contracts.NOT_SURE not in left(got) and got.fees.get(("J3301", "", "")) in (None, 190), "a strength behind the amount is no fee"
    for got in lines_read("HCPCS Description Units Rate", "J3301 Triamcinolone 10 mg 1 1.90", "J1100 Dexamethasone 1 mg 1 0.15", "17004 Destruction 15 or more lesions 160.00"):
        assert got.fees == a_fee("J3301:1.9 J1100:0.15 17004:160"), "a count, and a number of the words"


@pytest.mark.parametrize("heading, lines", [
    ("CPT Description RVU Fee", ["99213 Office visit 2.61 72", "17000 Destruction 1.53 60", "17110 Destruction 3.10 90"]),
    ("CPT Total RVU", ["99213 2.61", "17000 1.53"]), ("CPT GPCI Fee", ["99213 0.98 72", "17000 0.98 60"]), ("CPT Conversion Factor", ["99213 36.50", "17000 36.50"]),
    ("CPT Pct Fee", ["99213 1.10 72", "17000 1.10 60"]), ("CPT Description Copay", ["99213 Office visit 20.00", "17000 Destruction 20.00"]),
])
def test_a_number_that_looks_like_an_amount_is_no_fee(heading, lines):
    """99213 was held to its $2.61: the relative value units stood before a fee in whole dollars. The person is asked."""
    for got in lines_read(heading, *lines):
        assert got.fees == {} and left(got) == {contracts.NOT_SURE: len(lines), contracts.NO_CODE: 1}


def test_a_count_alone_behind_a_code_is_no_fee():
    for got in lines_read("CPT Fee Units", "99213 72.00 1", "17000 60.00 1", "99214 1", "17110 90.00 1"):
        assert got.fees == a_fee("99213:72 17000:60 17110:90") and left(got) == {contracts.NO_CENTS: 1, contracts.NO_CODE: 1}


def test_words_beside_the_amount_of_a_line():
    """Behind the amount on half of the lines or fewer they say that it is another thing there; a part's name right before it is no whole fee."""
    for got in lines_read("CPT Description Fee", "99213 Visit 72.00", "17000 Destruction 60.00", "17110 Destruction 90.00 per visit", "11102 Biopsy 45.00 each"):
        assert got.fees == a_fee("99213:72 17000:60") and left(got)[contracts.OTHER_COUNT] == 2
    for got in lines_read("CPT Description Fee", "88312 Special stains Professional 27.00", "88304 Tissue exam Tech 20.00", "G2012 Call by a qualified health care professional 14.50",
                          "98970 Online service by a qualified professional 12.50", "98971 Service by another medical professional 24.50"):
        assert got.fees == a_fee("G2012:14.5 98970:12.5 98971:24.5") and left(got)[contracts.A_PART] == 2


def test_a_row_or_two_above_the_first_heading_are_no_fees():
    for got in both_ways([["Example: 99213", 70], ["99214", 100], ["CPT", "Fee"], ["99213", 72], ["17000", 60]]):
        assert got.fees == a_fee("99213:72 17000:60") and contracts.ABOVE in left(got)


def test_a_comma_after_the_modifier_does_not_make_a_line_the_whole_services():
    """A PDF of a list written as the page asks for it: "11102, 26, 45.50" was read as the fee of the whole biopsy."""
    got = contracts._reading(contracts._lines_table(["99213, 112.00", "11102, 26, 45.50", "88305 TC; 30.00", "17311, 1,050.00"]), None)
    assert got.fees == {("99213", "", ""): 11200, ("11102", "26", ""): 4550, ("88305", "TC", ""): 3000, ("17311", "", ""): 105000} and got.left == []


def test_two_amounts_a_line_are_told_apart_by_the_words_above_them():
    got = read_text("Code   Non-Facility   Facility\n99213 Visit 72.00 50.00\n99214 Visit 100.00 80.00\n99215 Visit 150.00\n17000 Destruction N/A 40.00\n")
    assert got.fees == {("99213", "", "office"): 7200, ("99213", "", "facility"): 5000, ("99214", "", "office"): 10000, ("99214", "", "facility"): 8000, ("17000", "", "facility"): 4000}
    assert left(got) == {contracts.NO_CODE: 1, contracts.OTHER_COUNT: 1}, "one amount alone: which of the two is it?"
    got = read_text("Code   Facility   Non-Facility\n99213 Visit 50.00 72.00\n")
    assert got.fees == {("99213", "", "facility"): 5000, ("99213", "", "office"): 7200}
    got = read_text("99213 Visit 72.00 50.00\n99214 Visit 100.00 80.00\n")
    assert got.fees == {} and [(c["head"], c["column"]) for c in got.columns] == [("Code", "code"), ("Modifier", "modifier"), ("Amount 1", "none"), ("Amount 2", "none")]
    assert read_text("99213 Visit 72.00 50.00\n99214 Visit 100.00 80.00\n", columns={"code": 0, "modifier": 1, "facility": 3}).fees == {("99213", "", "facility"): 5000, ("99214", "", "facility"): 8000}


def pdf(lines: list[str], password: str | None = None, pictures: bool = False, pages: int = 1) -> bytes:
    from reportlab.lib import pdfencrypt
    from reportlab.pdfgen import canvas
    out = io.BytesIO()
    c = canvas.Canvas(out, encrypt=None if password is None else pdfencrypt.StandardEncryption(password, "the insurer's own", strength=128))
    for _ in range(pages):
        for i, line in enumerate(lines):
            c.drawString(40, 800 - 14 * i, line)
        if pictures:
            c.rect(40, 40, 200, 200, fill=1)
        c.showPage()
    c.save()
    return out.getvalue()


def test_a_pdf_whose_text_can_be_read():
    got = read_file(pdf(["Invented fee schedule", "99213 Office visit $72.00", "99214 Office visit $100.00", "88305 26 Reading $20.00"]), "fees.pdf")
    assert got.fees == {("99213", "", ""): 7200, ("99214", "", ""): 10000, ("88305", "26", ""): 2000} and got.source == "fees.pdf" and left(got) == {contracts.NO_CODE: 1}
    assert read_file(pdf(["99213 Office visit $72.00"], password=""), "fees.pdf").fees == {("99213", "", ""): 7200}, "locked against changes only: it opens"


def test_a_file_that_takes_too_long_is_refused_not_cut_short(monkeypatch):
    monkeypatch.setattr(contracts, "MAX_PAGES", 2)
    assert read_file(pdf(["99213 $72.00"], pages=2)).fees_rows == 2
    book = workbook({"Fees": [["CPT", "Fee"]] + [[10000 + i, 72] for i in range(1200)]})
    assert read_file(book).fees_rows == 1200
    for data, seconds in ((pdf(["99213 $72.00"], pages=3), 40), (pdf(["99213 $72.00"]), -1), (book, -1)):
        monkeypatch.setattr(contracts, "READ_SECONDS", seconds)
        with pytest.raises(CannotSave) as said:
            read_file(data)
        assert str(said.value) == contracts.TOO_LONG


def test_no_piece_of_a_file_is_in_the_servers_log(caplog):
    """The PDF reader's warnings hold the file's first bytes, the workbook reader's the value of a cell: a wrong file may be a patient's."""
    import openpyxl
    wb = openpyxl.Workbook()
    wb.active["A1"], wb.active["A2"] = "CPT", 3000 * 10_000      # (as a date it is after the last one Excel has)
    wb.active["A2"].number_format = "yyyy-mm-dd"
    out = io.BytesIO()
    wb.save(out)
    with warnings.catch_warnings(record=True) as heard:
        warnings.simplefilter("always")
        for data in (b"Zebulon " + pdf(["99213 $72.00"]), pdf(["99213 $72.00"]).replace(b"startxref", b"Zebulon#"), out.getvalue()):
            try:
                read_file(data)
            except CannotSave:
                pass
    assert caplog.records == [] and [str(w.message) for w in heard] == [] and logging.getLogger("pypdf").level == logging.NOTSET


# ------------------------------------------------------------------------------------------------------------------------------- Excel
def workbook(sheets: dict[str, list[list]]) -> bytes:
    import openpyxl
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        ws = wb.create_sheet(name)
        for row in rows:
            ws.append(row)
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def test_a_workbook_by_the_sheet_named_else_the_first_that_holds_a_fee():
    book = workbook({"Read me": [["These are invented fees"], ["Page", "What"]], "Prices": [["CPT", "Mod", "Fee"], [99213, None, 72.5], [88305.0, 26, "$20.00"], ["J3301", None, 0]],
                     "Facility": [["CPT", "Fac Fee"], [99213, 50]]})
    got = read_file(book, "fees.xlsx")
    assert got.fees == {("99213", "", ""): 7250, ("88305", "26", ""): 2000} and got.sheets == ("Read me", "Prices", "Facility") and got.sheet == "Prices" and left(got) == {contracts.ZERO: 1}
    got = read_file(book, "fees.xlsx", sheet="Facility")
    assert got.fees == {("99213", "", "facility"): 5000} and got.sheet == "Facility"
    assert read_file(book, "fees.xlsx", sheet="Read me").fees == {}, "the person's word, though it holds none"
    with pytest.raises(CannotSave) as said:
        read_file(book, "fees.xlsx", sheet="Gone")
    assert str(said.value) == contracts.NO_SHEET
    empty = read_file(workbook({"One": []}), "fees.xlsx")
    assert (empty.rows_n, empty.fees, empty.columns) == (0, {}, [])


@pytest.mark.parametrize("one, other", [("Office", "Facility"), ("POS 11", "POS 22"), ("Office Rates", "Hospital Rates"), ("Non-Facility", "Facility"), ("Facility", "Office")])
def test_a_sheet_beside_the_other_places_is_for_its_own_place(one, other):
    """The office's fees were held against the visits at the facility too."""
    book = workbook({one: [["CPT", "Fee"], ["99213", 72]], other: [["CPT", "Fee"], ["99213", 50]]})
    got = read_file(book, "fees.xlsx")
    assert got.sheet == one and got.fees == {} and left(got) == {contracts.ONE_PLACE: 1}
    assert read_file(workbook({"Office": [["CPT", "Fee"], ["99213", 72]], "Summary": [["Fees"]]}), "fees.xlsx").fees == a_fee("99213:72"), "the name of an office"


def test_a_hidden_sheet_is_read_only_where_it_is_named():
    """Last year's fees, hidden in front of this year's."""
    import openpyxl
    book = openpyxl.load_workbook(io.BytesIO(workbook({"2025": [["CPT", "Fee"], ["99213", 70]], "2026": [["CPT", "Fee"], ["99213", 72]]})))
    book["2025"].sheet_state = "hidden"
    out = io.BytesIO()
    book.save(out)
    got = read_file(out.getvalue(), "fees.xlsx")
    assert (got.sheet, got.fees, got.sheets) == ("2026", a_fee("99213:72"), ("2025", "2026"))
    assert read_file(out.getvalue(), "fees.xlsx", sheet="2025").fees == a_fee("99213:70")


def test_a_formula_is_never_worked_out():
    """Its last value counts, as Excel saved it; with none saved the row gives no fee."""
    book = workbook({"Fees": [["CPT", "Fee"], [99213, "=36*2"], [99214, 100], [17000, '=HYPERLINK("http://x.invalid")']]})
    assert read_file(book, "f.xlsx").fees == {("99214", "", ""): 10000}
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(book)) as a, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as b:
        for part in a.namelist():
            b.writestr(part, a.read(part).replace(b"<f>36*2</f><v></v>", b"<f>36*2</f><v>72</v>").replace(b"<f>36*2</f><v />", b"<f>36*2</f><v>72</v>"))
    assert read_file(out.getvalue(), "f.xlsx").fees == {("99213", "", ""): 7200, ("99214", "", ""): 10000}


def formatted(rows: list[list], formats: dict[str, str]) -> bytes:
    """A workbook of one sheet, some of its cells ("C2") shown as a format of Excel's says."""
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(workbook({"Fees": rows})))
    for cell, how in formats.items():
        wb.active[cell].number_format = how
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def test_a_percent_of_a_sheet_is_no_fee_in_dollars():
    """106% is kept in its cell as 1.06: a dollar and six cents is a fee nobody agreed."""
    got = read_file(formatted([["CPT", "Rate"], [99213, 72], [99214, 100], ["J3301", 1.06], [17000, 85], [17110, 1.105]], {"B4": "0%", "B5": '0"%"', "B6": "0.0%;[Red]-0.0%"}), "fees.xlsx")
    assert got.fees == {("99213", "", ""): 7200, ("99214", "", ""): 10000} and left(got) == {contracts.NOT_A_NUMBER: 3} and got.left[0]["rows"] == [4, 5, 6]
    got = read_file(formatted([["CPT", "Rate"], [99213, 1.1], [99214, 1.1]], {"B2": "0%", "B3": "0%"}), "fees.xlsx")
    assert got.fees == {} and got.columns[1]["samples"] == ["110%", "110%"], "the page shows what the sheet shows"
    money = {"B2": '"$"#,##0.00', "B3": "0.00", "B4": '_("$"* #,##0.00_)'}
    assert read_file(formatted([["CPT", "Rate"], [99213, 72], [99214, 100.5], [17000, 60]], money)).fees == {("99213", "", ""): 7200, ("99214", "", ""): 10050, ("17000", "", ""): 6000}


# ------------------------------------------------------------------------------------------------------------------------- hostile files
def bomb() -> bytes:
    """A workbook of a few hundred kilobytes that unpacks to 300 MB."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for part in ("[Content_Types].xml", "xl/workbook.xml"):
            z.writestr(part, "<x/>")
        with z.open("xl/worksheets/sheet1.xml", "w") as f:
            for _ in range(300):
                f.write(b"\0" * 1024 ** 2)
    return out.getvalue()


def a_zip(*names: str) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name in names:
            z.writestr(name, "<x/>")
    return out.getvalue()


OLD = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 600


@pytest.mark.parametrize("make, sentence", [
    (bomb, contracts.UNPACKS), (lambda: a_zip("xl/workbook.xml"), contracts.NOT_READ), (lambda: a_zip("word/document.xml"), contracts.OTHER_FILE), (lambda: b"PK\x03\x04 and no more", contracts.NOT_READ),
    (lambda: OLD, contracts.OLD_EXCEL), (lambda: OLD + "EncryptedPackage".encode("utf-16-le"), contracts.LOCKED_EXCEL),
    (lambda: pdf(["99213 72.00"], password="secret"), contracts.LOCKED_PDF), (lambda: pdf([], pictures=True), contracts.PICTURES), (lambda: b"%PDF-1.7 and no more", contracts.NOT_A_PDF),
    (lambda: b"99213,\x00\x00\x0072\x00", contracts.OTHER_FILE), (lambda: b"", contracts.EMPTY), (lambda: b" \r\n ", contracts.EMPTY), (lambda: b"x" * (contracts.MAX_BYTES + 1), contracts.TOO_LARGE),
    (lambda: b"CPT,Fee\n" + b"99213,72\n" * 60_000, contracts.TOO_MANY), (lambda: b"99213 Visit 72.00\n" * 60_000, contracts.TOO_MANY),
    (lambda: workbook({"Fees": [["CPT", "Fee"], [99213, 72]] + [[]] * 1200 + [["x"]]}), contracts.FAR_BELOW),
], ids=["a bomb", "a broken workbook", "a Word file", "a cut zip", "an old Excel", "a locked Excel", "a locked PDF", "pictures", "a cut PDF", "zeros", "nothing", "blanks", "11 MB", "60,000 rows", "60,000 lines", "far below"])
def test_a_file_that_cannot_be_read_says_what_to_do(make, sentence):
    data = make()
    start = time.process_time()
    with pytest.raises(CannotSave) as said:
        read_file(data, "fees")
    assert str(said.value) == sentence and time.process_time() - start < 6


def test_as_many_rows_as_a_file_may_have_are_read_in_a_few_seconds():
    rows = [["CPT", "Fee"]] + [[f"{10000 + i % 60000:05d}", 72] for i in range(contracts.MAX_ROWS)]
    start = time.process_time()
    assert len(read_file(as_csv(rows).encode()).fees) == contracts.MAX_ROWS and time.process_time() - start < 10
    with pytest.raises(CannotSave) as said:
        read_file(workbook({"Fees": rows + [["99998", 1]]}))
    assert str(said.value) == contracts.TOO_MANY


def test_the_last_row_a_file_may_have(monkeypatch):
    """The heading is no row of the fees: with one or without, as many rows as it says are read, and one more is refused."""
    monkeypatch.setattr(contracts, "MAX_ROWS", 3)
    for heading in ([], [["CPT", "Fee"]]):
        rows = heading + [["99213", 72], ["99214", 100], ["17000", 45]]
        more = rows + [["17110", 80]]
        for make in (lambda r: as_csv(r).encode(), lambda r: workbook({"Fees": r}), lambda r: "\n".join(f"{a} {b}.00" for a, b in r[len(heading):]).encode()):
            assert read_file(make(rows)).fees_rows == 3
            with pytest.raises(CannotSave) as said:
                read_file(make(more))
            assert str(said.value) == contracts.TOO_MANY


def test_odd_text_is_read_without_harm():
    """A cell longer than any is, a quote nothing closes, more columns than a list of fees has, signs that turn the words around them."""
    assert read_text('CPT,Fee\n99213,72\n99214,"' + "x" * 200_000).fees_rows <= 1
    start = time.process_time()
    for cell in ("(" + " " * 100_000 + "x", " " * 100_000 + "7", "$" + " " * 100_000 + "x", "99213" + "." * 100_000 + "x", "non " * 20_000, "$ " * 50_000):
        read_text(f"CPT,Visit,Fee\n99213,Visit,72\n99214,Visit,{cell},5\n{cell},1,2\n")
        read_text(f"{cell}\n99213 {cell} 72.00\n")
    assert time.process_time() - start < 5, "a long run of blanks is read once, not in every way there is"
    got = read_text("CPT,Fee," + ",".join("x" * 300) + "\n99213,72\n")
    assert got.fees == {("99213", "", ""): 7200} and len(got.columns) <= contracts.MAX_COLUMNS
    got = read_file("CPT,\u202eDescription,Fee\n99213,\u202eabc\u0007 def,72\n".encode(), "C:\\fees\\\u202exslx.exe\u0007 2026.csv")
    assert got.source == "xslx.exe 2026.csv" and got.columns[1] == {"n": 1, "head": "Description", "samples": ["abc def"], "column": "none"}
    assert len(contracts.file_name("x" * 5000)) == contracts.FILE_NAME_MAX and contracts.file_name(None) is None and contracts.file_name("\u202e") is None
    for text in ("", "   ", "\n"):
        with pytest.raises(CannotSave) as said:
            read_text(text)
        assert str(said.value) == contracts.NO_PRICES


def test_what_a_file_covers_of_what_those_plans_were_paid(conn):
    about = {"target": whom("maple")}
    got = contracts.read_answer(conn, about, read_text("99213 72.00\n99214 100.00\n12345 5.00\n"))
    assert world.misfits(got, "ReadAnswer", of=contracts) == []
    assert got["covers"] == {"codes": 7, "with_fee": 2, "without": ["17110", "11305", "88305", "17000", "11200"]}, "the most allowed first"
    assert (got["fees_n"], got["fees"][0]) == (3, {"code": "99213", "part": "", "place": "", "cents": 7200})
    assert contracts.read_answer(conn, {}, read_text("99213 72.00"))["covers"] is None
    many = contracts.read_answer(conn, {}, read_text("\n".join(f"{99200 + i} {i + 1}.00" for i in range(30))))
    assert len(many["fees"]) == 10 and many["fees_n"] == 30
    assert contracts.read_answer(conn, about, read_text("88305-26 72.00"))["covers"]["with_fee"] == 0, "its reading alone is not the whole"
    with pytest.raises(LookupError):
        contracts.read_answer(conn, {"target": whom("maple") | {"plan_id": "f" * 12}}, read_text("99213 72.00"))


def test_nothing_that_was_given_is_in_a_refusal():
    said = [v for k, v in vars(contracts).items() if k.isupper() and isinstance(v, str) and " " in v and k not in ("_SHAPES",)]
    assert len(said) > 30 and [v for v in said if "{" in v] == [contracts.IN_USE], "fixed sentences, but for the other contract's own name and days"
    assert not any("\u2014" in v or "\u2013" in v for v in said)


# why a row gives no fee, by the words docs/TROUBLESHOOTING.md has for it
IN_THE_GUIDE = {
    "NO_CODE": "it has none", "SEVERAL": "several at once", "IN_WORDS": "its code stands among other words", "OTHER_MODIFIER": "another modifier than 26 or TC",
    "A_PART": "for the reading or the technical part alone", "A_PERCENT": "a percent of another price", "OTHER_PLACE": "not plainly the office or a facility",
    "NOT_SURE": "Two columns could be the fee", "ONE_PLACE": "names one place of service alone", "WHOSE_FEES": "fees for different plans under titles of their own",
    "OTHER_TABLE": "in another table whose columns are not sure", "OTHER_PLANS": "under a title for other plans", "ABOVE": "above the headings of the fees",
    "NO_AMOUNT": "it is missing", "ZERO": "missing, zero", "BELOW_ZERO": "below zero", "NOT_A_NUMBER": "no number", "NO_CENTS": "a number without cents",
    "TOO_MUCH": f"over ${contracts.MAX_CENTS // 100:,}", "TWO_FEES": "with two fees",
    "FOR_SOME": "gives the fee to some only", "SEVERAL_UNITS": "for several units", "OTHER_COUNT": "another number of amounts or columns"}


def test_the_guide_tells_every_reason_a_row_of_a_file_gives_no_fee():
    """The page counts the rows it left out by these sentences. A new one in the reader is one more in the guide."""
    names = list(vars(contracts))
    assert set(names[names.index("NO_CODE"):names.index("OTHER_COUNT") + 1]) == set(IN_THE_GUIDE)
    guide = " ".join((ROOT / "docs" / "TROUBLESHOOTING.md").read_text(encoding="utf-8").split())
    part = guide.split("**A contract's file cannot be read, or its columns were guessed wrong.**")[1].split("**The first run after")[0]
    assert [name for name, words in IN_THE_GUIDE.items() if words not in part] == []


def test_a_drugs_fee_under_a_dollar_is_held_as_the_guide_says():
    """Its own example: "4 units at $0.144 are $0.58". A payment of that much is as agreed, one of $0.52 is short of it, and one of $0.64 is over."""
    guide = " ".join((ROOT / "docs" / "OPERATIONS.md").read_text(encoding="utf-8").split())
    units, fee, line = re.search(r"held to that many fees, rounded to the cent once: (\d+) units at \$(0\.\d{3}) are \$(0\.\d\d)\.", guide).groups()
    assert f"parts of a cent, as {fee}: they are kept" in guide
    (cents,) = contracts.read_fees(None, f"J1100, {fee}", None, {}).fees.values()
    paid = [round(100 * float(x)) for x in (line, "0.52", "0.64")]
    assert paid[0] == im.rounded(round(100 * cents) * int(units), 100), "the guide's own sum"
    assert [contracts.judge(im.rounded(x, int(units)), (cents, cents), None, int(units))[0] for x in paid] == ["at_n", "under_n", "over_n"]


@pytest.mark.parametrize("beside, asks", [
    ("Description", False), ("Billed charge", False), ("Medicare fee", False), ("Units", False), ("Global days", False), ("Limit", False), ("Patient copay", False),
    ("2025 rate", True), ("PA rate", True), ("Professional fee", True), ("X", True)])
def test_what_beside_the_fee_makes_the_page_ask_is_as_the_guides_say(beside, asks):
    """docs/OPERATIONS.md and docs/TROUBLESHOOTING.md say which columns can stay beside the fees, and which make the page ask for the right one."""
    one, two = ("Visit", "Long visit") if beside == "Description" else ("45.00", "60.00")
    got = contracts.read_fees(None, f"Code,2026 rate,{beside}\n99213,100.00,{one}\n99214,140.00,{two}\n", None, {})
    assert (got.fees == {}, [x["why"] for x in got.left]) == ((True, [contracts.NOT_SURE]) if asks else (False, []))


@pytest.mark.parametrize("name", ["docs/OPERATIONS.md", "docs/TROUBLESHOOTING.md", "ARCHITECTURE.md"])
def test_the_guides_say_which_share_of_a_price_is_a_second_procedures(name):
    """About half is detection's own band (HALF_BAND) in the check, and in words the same two numbers wherever the rule is told."""
    low, high = (round(100 * x) for x in contracts.HALF_BAND)
    said = " ".join((ROOT / name).read_text(encoding="utf-8").split())
    assert re.search(rf"\b{low}%? (to|of) {high}(%| percent)", said)
    fee = (80_00, 80_00)
    bare = {"price_year": None, "price_cents": None, "moved_from_cents": None, "last_cents": None}
    assert [pct for pct in range(40, 61) if contracts.second(80 * pct, bare, "2026", fee, None, 1)] == list(range(low, high + 1))
