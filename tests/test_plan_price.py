"""A payment at the plan's own price is no short payment (remitwatch/plan_price.py).

The rules for short payments hold a line to what the company behind the plan usually allows. A plan with a price list of its own,
a plan that pays its PAs and NPs 85 percent, a plan whose price moved, a visit billed from a surgery center, a limit on units a
day: each paid the line right. Each leaves the list with the money it would have asked for counted by its reason, and a line paid
under a lower price of its own plan is asked for up to that price.

Everything here is invented: names, member numbers, provider ids, claim ids, contract classes, payer claim numbers, traces and
amounts. Each test runs on both kinds of store: the server's file and the serverless image held in memory."""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import plan_price  # noqa: E402
from remitwatch.plan_price import Point, class_sits, judge, limit_of  # noqa: E402
from remitwatch.x12_837 import DDL as DDL_837  # noqa: E402
from tests.test_plan_rates import DR, NP2, NR, NR2, claim, many, pcn, types, visit  # noqa: E402
from tests.test_sizes_and_rates import DOC, NP, World, sv  # noqa: E402

CIGNA = dict(payer="CIGNA HEALTHCARE", payer_id="CIGTEST")
HUMANA = dict(payer="HUMANA", payer_id="HUMTEST")
ANTHEM = dict(payer="ANTHEM", payer_id="ANTTEST")
TPA = dict(payer="ALLIED BENEFIT SYSTEMS", payer_id="TPATEST")
SHORT = "signal='UNDERPAID_VS_OWN_RATE'"
TODAY = "2026-08-15"


@pytest.fixture(params=["file", "compact"])
def kind(request):
    return request.param


@pytest.fixture
def w(tmp_path, kind):
    world = World(tmp_path, kind)
    types(world, (DOC, "127.80", DR, 1), (NP, "108.63", NR, 40), (NP2, "108.63", NR2, 70))
    yield world
    world.store.close()


def counted(det, name: str) -> tuple[int, int]:
    return det.ema_counts.get(name, 0), det.ema_counts.get(f"{name}_cents", 0)


def leftover(det) -> dict:
    return {k: v for k, v in det.ema_counts.items() if k.startswith("short_") and v}


def np_visits(start: int, n: int, code: str, charge: str, allowed: str, day: str, npi=NP, prov=NR, **kw) -> list[str]:
    """`n` claims of an invented nurse practitioner, one a day from `day` (YYYYMMDD)."""
    return [visit(start + k, code, charge, allowed, npi=npi, prov=prov, dos=str(int(day) + k), **kw) for k in range(n)]


# ======================================================================================= PAs and NPs at 85 percent
@pytest.mark.parametrize("payer,cfi", [(CIGNA, "12"), (HUMANA, "16")], ids=["commercial", "medicare advantage"])
@pytest.mark.parametrize("code,charge,full,np_price", [("99203", "250.00", "100.00", "85.00"), ("17000", "120.00", "70.00", "59.50"),
                                                       ("17110", "150.00", "90.00", "76.50"), ("G2211", "40.00", "16.00", "13.60")])
def test_a_plan_that_began_to_pay_its_pas_and_nps_85_percent_paid_this_one_right(w, payer, cfi, code, charge, full, np_price):
    """The plan paid PAs and NPs the physician price in the winter and 85 percent of it since April. An NP's line in May at 85
    percent is the plan's price now, whatever the year's usual amount is: another NP's visits show it, on other codes."""
    w.remit(many(100, 25, code, charge, full, cfi=cfi, dos="20260110") + np_visits(200, 12, code, charge, full, "20260205", cfi=cfi)
            + many(300, 12, "99213", "156.66", "76.00", cfi=cfi, dos="20260112") + np_visits(400, 12, "99213", "156.66", "76.00", "20260206", cfi=cfi)
            + np_visits(420, 5, "99213", "156.66", "64.60", "20260406", npi=NP2, prov=NR2, cfi=cfi), "20260430", **payer)
    w.remit([visit(900, code, charge, np_price, npi=NP, prov=NR, cfi=cfi, dos="20260512")], "20260601", **payer)
    det = w.run(today=TODAY)
    assert not w.rows(SHORT), [(r["title"], r["shortfall_cents"]) for r in w.rows(SHORT)]
    n, cents = counted(det, plan_price.CLASS_PRICE)
    assert (n, cents) == (1, round(float(full) * 100) - round(float(np_price) * 100)), leftover(det)


def test_an_np_paid_85_percent_before_the_plan_began_to_is_still_short(w):
    """In February the plan paid its PAs and NPs in full: a line at 85 percent then is short."""
    w.remit(many(100, 25, "17000", "120.00", "70.00", dos="20260110") + np_visits(200, 12, "17000", "120.00", "70.00", "20260205")
            + np_visits(420, 5, "99213", "156.66", "64.60", "20260406") + many(300, 12, "99213", "156.66", "76.00", dos="20260112")
            + np_visits(400, 12, "99213", "156.66", "76.00", "20260206"), "20260430", **CIGNA)
    w.remit([visit(900, "17000", "120.00", "59.50", npi=NP, prov=NR, dos="20260215")], "20260601", **CIGNA)
    det = w.run(today=TODAY)
    row = w.one(SHORT)
    assert (row["patient_control_number"], row["expected_cents"], row["shortfall_cents"]) == (pcn(900), 7000, 1050)
    assert not counted(det, plan_price.CLASS_PRICE)[0], leftover(det)


def test_a_physician_at_85_percent_is_short_where_the_plan_pays_nps_so(w):
    """The rule is for PAs and NPs: a physician paid 85 percent of the physician price is short."""
    w.remit(many(100, 25, "17000", "120.00", "70.00", dos="20260110") + np_visits(200, 12, "99213", "156.66", "64.60", "20260406")
            + many(300, 12, "99213", "156.66", "76.00", dos="20260112"), "20260430", **CIGNA)
    w.remit([visit(900, "17000", "120.00", "59.50", dos="20260512")], "20260601", **CIGNA)
    w.run(today=TODAY)
    assert w.one(SHORT)["shortfall_cents"] == 1050


# ======================================================================================= the plan's price moved
def test_a_plan_whose_newest_payments_all_sit_at_the_amount_paid_it(w):
    """The plan paid 99202 $70.00 to April, and $65.00 on every claim since: $65.00 is its price now, one question for the plan
    about the change, never an item a claim."""
    w.remit(many(100, 25, "99202", "180.00", "70.00", cfi="16", dos="20260201")
            + [visit(200 + k, "99202", "180.00", "65.00", cfi="16", dos=f"202605{k + 1:02d}") for k in range(3)], "20260520", **HUMANA)
    w.remit([visit(900, "99202", "180.00", "65.00", cfi="16", dos="20260505")], "20260601", **HUMANA)
    det = w.run(today=TODAY)
    assert not w.rows(SHORT) and counted(det, plan_price.NEW_PRICE) == (4, 2000), (leftover(det), w.rows(SHORT))


def test_a_plan_that_paid_the_usual_price_since_leaves_the_line_short(w):
    """A line at $65.00 the plan paid $70.00 on again since is short."""
    w.remit(many(100, 25, "99202", "180.00", "70.00", cfi="16", dos="20260201")
            + [visit(200 + k, "99202", "180.00", "65.00", cfi="16", dos=f"202605{k + 1:02d}") for k in range(3)]
            + [visit(210, "99202", "180.00", "70.00", cfi="16", dos="20260520")], "20260530", **HUMANA)
    w.run(today=TODAY)
    assert len(w.rows(SHORT)) == 3 and {r["shortfall_cents"] for r in w.rows(SHORT)} == {500}


# ======================================================================================= the plan's own price list
def network(code: str, charge: str, allowed: str, start: int = 100) -> list[str]:
    """The company's own network: 25 claims at its usual price."""
    return many(start, 25, code, charge, allowed, dos="20260110")


def test_a_federal_plan_is_held_to_its_own_prices(w):
    """The Federal Employee Program pays from a list of its own: its other payments of the code agree on it."""
    fep = dict(cls="FEDERAL EMPLOYEE PROGRAM")
    w.remit(network("17311", "1500.00", "660.00") + [visit(300 + k, "17311", "1500.00", "610.00", dos=f"202602{k + 1:02d}", **fep) for k in range(3)],
            "20260301", **ANTHEM)
    w.remit([visit(900, "17311", "1500.00", "610.00", dos="20260512", **fep), visit(901, "17311", "1500.00", "560.00", dos="20260513", **fep)],
            "20260601", **ANTHEM)
    det = w.run(today=TODAY)
    row = w.one(SHORT)
    assert (row["patient_control_number"], row["expected_cents"], row["shortfall_cents"]) == (pcn(901), 61000, 5000), row["title"]
    assert "its plan's own price $610.00" in row["title"] and "plan's own price" in row["ev"]["basis"], (row["title"], row["ev"]["basis"])
    assert counted(det, plan_price.PLAN_PRICE) == (4, 20000), leftover(det)


def test_a_product_with_no_payment_of_the_code_is_never_called_short(w):
    """A high-performance network with no other payment of the code: nothing on file says what it pays."""
    w.remit(network("88305", "190.00", "98.00"), "20260301", **CIGNA)
    w.remit([visit(900, "88305", "190.00", "82.00", dos="20260512", cls="PERFORMANCE NETWORK")], "20260601", **CIGNA)
    det = w.run(today=TODAY)
    assert not w.rows(SHORT) and counted(det, plan_price.NO_PRICE) == (1, 1600), (leftover(det), w.rows(SHORT))


def test_a_product_that_pays_the_companys_price_is_still_short(w):
    """The same network paid the code at the company's price twice: the third payment under it is short."""
    w.remit(network("88305", "190.00", "98.00") + many(300, 2, "88305", "190.00", "98.00", dos="20260202", cls="PERFORMANCE NETWORK"),
            "20260301", **CIGNA)
    w.remit([visit(900, "88305", "190.00", "82.00", dos="20260512", cls="PERFORMANCE NETWORK")], "20260601", **CIGNA)
    w.run(today=TODAY)
    assert w.one(SHORT)["shortfall_cents"] == 1600


def test_an_employer_behind_an_administrator_has_its_own_price(w):
    """An administrator runs many employers' plans, each with a list of its own: an employer it never paid the code for has no
    price known; one it paid the administrator's usual price twice is short."""
    w.remit([visit(100 + k, "17110", "150.00", "90.00", dos="20260110", group=f"EMP{k % 5}00") for k in range(25)], "20260301", **TPA)
    w.remit([visit(900, "17110", "150.00", "65.00", dos="20260512", group="EMPNEW"),
             visit(901, "17110", "150.00", "65.00", dos="20260513", group="EMP100")], "20260601", **TPA)
    det = w.run(today=TODAY)
    assert w.one(SHORT)["patient_control_number"] == pcn(901), [r["title"] for r in w.rows(SHORT)]
    assert counted(det, plan_price.NO_PRICE) == (1, 2500), leftover(det)


def test_a_plan_that_pays_its_other_codes_the_companys_prices_is_held_to_them(w):
    """A network with no other payment of the code, whose claims of five other codes were all paid the company's prices: it has no
    list of its own, so its first 88305 under the price is short. A network that pays the others otherwise has one."""
    codes = [("99213", "156.66", "76.00"), ("99214", "200.00", "110.00"), ("17110", "150.00", "90.00"), ("11102", "220.00", "100.00"),
             ("17000", "150.00", "70.00")]
    out = network("88305", "190.00", "98.00")
    for i, (code, charge, price) in enumerate(codes):
        out += many(200 + 30 * i, 25, code, charge, price, dos="20260110")
        out += many(500 + 10 * i, 3, code, charge, price, dos="20260202", cls="PERFORMANCE NETWORK")
        out += many(600 + 10 * i, 3, code, charge, f"{float(price) * 0.9:.2f}", dos="20260202", cls="HMO SELECT")
    w.remit(out, "20260301", **CIGNA)
    w.remit([visit(900, "88305", "190.00", "82.00", dos="20260512", cls="PERFORMANCE NETWORK"),
             visit(901, "88305", "190.00", "82.00", dos="20260513", cls="HMO SELECT")], "20260601", **CIGNA)
    det = w.run(today=TODAY)
    short = [r["patient_control_number"] for r in w.rows(SHORT) if r["procedure_code"] == "88305"]
    assert short == [pcn(900)], ([r["title"] for r in w.rows(SHORT)], leftover(det))
    assert counted(det, "plan_price_unknown")[0] and not counted(det, plan_price.NO_PRICE)[0], dict(det.ema_counts)     # (a list of its own)


def test_a_claim_priced_from_another_list_line_by_line_is_known_by_its_other_lines(w):
    """A plan with no payment of either code: both lines of the claim were allowed the same tenth less than the company's price. The
    claim was priced from another list; neither line is a mistake of its own."""
    w.remit(network("11102", "220.00", "100.00") + many(200, 25, "17110", "150.00", "90.00", dos="20260110"), "20260301", **CIGNA)
    body = "".join(sv(c, ch, a, a, "1", f"CAS*CO*45*{float(ch) - float(a):.2f}~", "20260512") for c, ch, a in
                   (("99213", "156.66", "76.00"), ("17110", "150.00", "81.00")))
    w.remit(many(300, 25, "99213", "156.66", "84.44", dos="20260110"), "20260302", **CIGNA)
    w.remit([claim(900, body, "306.66", "157.00", dos="20260512", cls="PERFORMANCE NETWORK")], "20260601", **CIGNA)
    det = w.run(today=TODAY)
    assert not w.rows(SHORT) and counted(det, plan_price.PLAN_PRICE) == (2, 844 + 900), (leftover(det), [r["title"] for r in w.rows(SHORT)])


def test_a_traditional_plans_own_price_and_85_percent_of_it(w):
    """A traditional plan pays physicians $80.00 where the company's network pays $70.00, and its PAs and NPs 85 percent of its own
    price, as the company does its own: $68.00 is right for an NP there, and $59.50 is not (85 percent of the network's price)."""
    own = dict(cls="TRADITIONAL INDEMNITY")
    w.remit(many(100, 25, "17000", "120.00", "70.00", dos="20260110") + many(300, 12, "99213", "156.66", "76.00", dos="20260112")
            + np_visits(420, 5, "99213", "156.66", "64.60", "20260406", npi=NP2, prov=NR2)
            + many(500, 3, "17000", "120.00", "80.00", dos="20260301", **own), "20260430", **CIGNA)
    w.remit([visit(900, "17000", "120.00", "68.00", npi=NP, prov=NR, dos="20260412", **own)], "20260601", **CIGNA)
    det = w.run(today=TODAY)
    assert not w.rows(SHORT), ([(r["title"], r["shortfall_cents"]) for r in w.rows(SHORT)], leftover(det))


def test_the_networks_new_price_is_read_on_its_own_claims_not_on_another_plans(w):
    """The company's network moved 99202 to $65.00; its federal plan, with a list of its own, still pays $72.00 after it. The network's
    newest payments all sit at the new price, whatever another plan pays since."""
    w.remit(many(100, 25, "99202", "180.00", "70.00", dos="20260201")
            + [visit(200 + k, "99202", "180.00", "65.00", dos=f"202605{k + 1:02d}") for k in range(3)]
            + [visit(300, "99202", "180.00", "72.00", dos="20260520", cls="FEDERAL EMPLOYEE PROGRAM")], "20260530", **ANTHEM)
    w.remit([visit(900, "99202", "180.00", "65.00", dos="20260505")], "20260601", **ANTHEM)
    det = w.run(today=TODAY)
    assert not w.rows(SHORT) and counted(det, plan_price.NEW_PRICE) == (4, 2000), (leftover(det), [r["title"] for r in w.rows(SHORT)])


# ======================================================================================= a visit billed from a surgery center
def _site(w: World, claims: list[int]) -> None:
    w.store.conn.executescript(DDL_837)
    w.store.conn.executemany("INSERT INTO claims_837 (claim_837_key, patient_control_number, place_of_service, service_date) "
                             "VALUES (?, ?, '24', '2026-05-12')", [(f"k837-{i}", pcn(i)) for i in claims])
    w.store.conn.commit()


@pytest.mark.parametrize("known", [True, False], ids=["its facility price is known", "no facility price"])
def test_a_visit_billed_from_a_surgery_center_is_never_held_to_the_office_price(w, known):
    """The claim was billed from a surgery center, and its remittance names an office: the plan pays its lower price for that
    place there."""
    w.remit(many(100, 25, "99213", "156.66", "98.00", cfi="16", dos="20260110")
            + (many(300, 3, "99213", "156.66", "71.00", cfi="16", dos="20260112", pos="24") if known else []), "20260301", **HUMANA)
    w.remit([visit(900, "99213", "156.66", "71.00", cfi="16", dos="20260512")], "20260601", **HUMANA)
    _site(w, [900])
    det = w.run(today=TODAY)
    name = plan_price.FACILITY_PRICE if known else plan_price.NO_FACILITY
    assert not w.rows(SHORT) and counted(det, name) == (1, 2700), (leftover(det), w.rows(SHORT))


# ======================================================================================= a limit on units a day
def units(i: int, n: int, allowed: str, dos: str = "20260512") -> str:
    charge = f"{n * 12:.2f}"
    return claim(i, sv("17003", charge, allowed, allowed, str(n), f"CAS*CO*45*{float(charge) - float(allowed):.2f}~", dos), charge, allowed, dos=dos)


def test_a_company_that_never_pays_more_than_ten_units_a_day_paid_twelve_right(w):
    """Every claim of 11, 12 or 13 units was allowed the money of ten: the company pays ten a day, on every plan of it."""
    w.remit(many(100, 25, "17003", "12.00", "5.00", dos="20260110") + [units(300 + k, n, "50.00", f"202602{k + 1:02d}") for k, n in enumerate((11, 12, 13))]
            + [units(320, 10, "50.00", "20260210")], "20260301", **ANTHEM)
    w.remit([units(900, 12, "50.00"), units(901, 12, "5.00", "20260513")], "20260601", **ANTHEM)
    det = w.run(today=TODAY)
    row = w.one(SHORT)
    assert (row["patient_control_number"], row["expected_cents"], row["shortfall_cents"]) == (pcn(901), 5000, 4500), row["title"]
    assert "10 units Anthem / BCBS pays in a day" in row["title"] and row["ev"]["unit_limit"] == 10, row["title"]
    assert counted(det, plan_price.UNIT_LIMIT)[0] >= 4, leftover(det)


def test_the_units_a_company_pays_in_a_day_are_worth_the_charge_where_it_is_less(w):
    """Twelve units charged $4.00 each, below the company's $5.00, and one of them allowed: the ten it pays in a day are worth $40.00, not the $48.00 charged."""
    w.remit(many(100, 25, "17003", "12.00", "5.00", dos="20260110") + [units(300 + k, n, "50.00", f"202602{k + 1:02d}") for k, n in enumerate((11, 12, 13))]
            + [units(320, 10, "50.00", "20260210")], "20260301", **ANTHEM)
    w.remit([claim(901, sv("17003", "48.00", "4.00", "4.00", "12", "CAS*CO*45*44.00~", "20260513"), "48.00", "4.00", dos="20260513")], "20260601", **ANTHEM)
    w.run(today=TODAY)
    row = w.one(SHORT)
    assert (row["expected_cents"], row["shortfall_cents"], row["ev"]["unit_limit"]) == (4000, 3600, 10), row["title"]


def test_a_company_that_paid_twelve_units_has_no_limit_of_ten(w):
    """One claim of twelve units paid in full: no limit of ten, and the twelve allowed ten are short."""
    w.remit(many(100, 25, "17003", "12.00", "5.00", dos="20260110") + [units(300 + k, 11, "50.00", f"202602{k + 1:02d}") for k in range(3)]
            + [units(320, 12, "60.00", "20260210")], "20260301", **ANTHEM)
    w.remit([units(900, 12, "50.00")], "20260601", **ANTHEM)
    w.run(today=TODAY)
    assert w.one(f"{SHORT} AND patient_control_number='{pcn(900)}'")["shortfall_cents"] == 1000


def test_a_refused_line_of_twelve_units_is_worth_the_ten_the_company_pays(w):
    """The company pays ten units a day: a refused line of twelve is worth ten, and its basis says why."""
    w.remit(many(100, 25, "17003", "12.00", "5.00", dos="20260110") + [units(300 + k, n, "50.00", f"202602{k + 1:02d}") for k, n in enumerate((11, 12, 13))],
            "20260301", **ANTHEM)
    refused = sv("17003", "144.00", "0", None, "12", "CAS*CO*16*144.00~", "20260513") + sv("99213", "156.66", "76.00", "76.00", "1", "CAS*CO*45*80.66~", "20260513")
    w.remit([claim(901, refused, "300.66", "76.00", dos="20260513")], "20260601", **ANTHEM)
    w.run(today=TODAY)
    row = w.one("procedure_code='17003' AND category='denial'")
    assert row["shortfall_cents"] == 5000 and "10 units, the most it pays in a day (12 billed)" in row["ev"]["basis"], (row["shortfall_cents"], row["ev"])


# ======================================================================================= the pieces, each on its own
def P(day, per, claim_="x", share=None, np=False):
    return Point(day, per, claim_, share, np)


def test_the_newest_payments_must_all_sit_at_the_new_price_on_two_days():
    old = [P("2026-02-01", 7000, f"o{k}", 1.0) for k in range(5)]
    new = [P(f"2026-05-0{k + 1}", 6500, f"n{k}", 0.93) for k in range(3)]
    assert judge(old + new, "2026-05-02", 6500, 7000, "me", False) == ("new", None)
    one_day = [P("2026-05-02", 6500, f"n{k}", 0.93) for k in range(3)]
    assert judge(old + one_day, "2026-05-02", 6500, 7000, "me", False)[0] == "known"
    back = new + [P("2026-06-01", 7000, "b", 1.0)]
    assert judge(old + back, "2026-05-02", 6500, 7000, "me", False)[0] == "known"


def test_a_plan_of_two_payments_at_another_price_shows_no_price():
    pts = [P("2026-02-01", 5000, "a", 0.7), P("2026-03-01", 5000, "b", 0.7)]
    assert judge(pts, "2026-05-02", 5000, 7000, "me", False)[0] == "unknown"
    assert judge(pts + [P("2026-04-01", 5000, "c", 0.7)], "2026-05-02", 4000, 7000, "me", False) == ("short", 5000)
    assert judge([], "2026-05-02", 4000, 7000, "me", False, base=True)[0] == "known"


def test_a_leap_day_and_a_day_that_is_no_day_are_read():
    pts = [("2028-02-29", "a", True), ("2028-03-01", "b", True), ("2028-02-28", "c", True), ("bad", "d", False)]
    assert class_sits(pts, "2028-02-29", "me") and not class_sits(pts, "2028-02-30", "me")
    assert not class_sits([("2028-02-29", "me", True)] * 3 + pts[:2], "2028-02-29", "me")      # (one claim is one voice)


def test_a_limit_needs_two_other_claims_and_no_payment_above_it():
    lines = [("a", 11, 5000), ("b", 12, 5000), ("c", 13, 5000)]
    assert limit_of(lines, [500]) == 10 and limit_of(lines, [500], but="a") == 10
    assert limit_of(lines[:1], [500]) is None and limit_of(lines + [("d", 12, 6000)], [500]) is None
    assert limit_of([("a", 11, 4250), ("b", 12, 4250)], [425, 500]) == 10     # (at the PAs' price a unit)
    assert limit_of(lines, []) is None and limit_of([], [500]) is None


# ======================================================================================= which procedure is the day's dearest
def _day(w: World, *lines: tuple[str, str, str, str], dos: str = "20260512", i: int = 900, status: str = "1") -> str:
    """One claim of these procedures: (code, charge, allowed, group and reason of the rest; '' for the contractual)."""
    body, charge, got = "", 0.0, 0.0
    for code, c, a, why in lines:
        rest = float(c) - float(a)
        body += sv(code, c, a, a if float(a) else None, "1", f"CAS*{why or 'CO*45'}*{rest:.2f}~" if rest else "", dos)
        charge, got = charge + float(c), got + float(a)
    return claim(i, body, f"{charge:.2f}", f"{got:.2f}", dos=dos, status=status)


def _procedures(w: World) -> None:
    """Anthem's usual prices: 17313 $700.00, 17314 $400.00 (an add-on code), 12032 $300.00, 17000 $70.00, 96405 $120.00, 11102 $100.00."""
    out = []
    for start, code, charge, price in ((100, "17313", "1500.00", "700.00"), (130, "17314", "900.00", "400.00"), (160, "12032", "700.00", "300.00"),
                                       (190, "17000", "150.00", "70.00"), (220, "96405", "250.00", "120.00"), (250, "11102", "220.00", "100.00"),
                                       (280, "88305", "150.00", "120.00")):
        out += many(start, 25, code, charge, price, dos="20260110")
    w.remit(out, "20260301", **ANTHEM)


def test_an_add_on_code_is_never_the_days_dearer_procedure(w):
    """17313 cut to half beside its add-on stage 17314, allowed more: 17313 is the day's only procedure the cut can apply to, so its
    half has no reason and the page never tells a biller to let it go."""
    _procedures(w)
    w.remit([_day(w, ("17313", "1500.00", "350.00", ""), ("17314", "900.00", "400.00", ""))], "20260601", **ANTHEM)
    w.run(today=TODAY)
    row = w.one(SHORT)
    assert (row["procedure_code"], row["shortfall_cents"]) == ("17313", 35000), row["title"]
    from remitwatch import story
    step = story.next_step(w.store.conn, row["finding_id"], today=TODAY)
    said = " ".join([step["action"], *step["steps"]])
    assert "let it go" not in said.lower() and "17314" in said and "takes no such reduction" in said, said


def test_a_chemotherapy_injection_of_a_lesion_ranks_as_the_days_dearer_procedure(w):
    """17000 at exactly half beside 96405 allowed in full: 96405 is a procedure Medicare cuts as a second one, and the dearer."""
    _procedures(w)
    w.remit([_day(w, ("17000", "150.00", "35.00", ""), ("96405", "250.00", "120.00", ""))], "20260601", **ANTHEM)
    w.run(today=TODAY)
    assert not w.rows("procedure_code='17000'"), [(r["signal"], r["title"]) for r in w.rows("procedure_code='17000'")]


def test_the_half_put_on_the_dearer_procedure_asks_only_for_the_difference_of_the_two_orders(w):
    """11102 ($100.00) cut to half and 17000 ($70.00) paid in full: the right order pays $135.00, the day got $120.00."""
    _procedures(w)
    # (Anthem ranks 11102 first on its other claims of the two)
    w.remit([_day(w, ("11102", "220.00", "100.00", ""), ("17000", "150.00", "35.00", ""), i=700 + k, dos=f"202602{k + 1:02d}") for k in range(6)], "20260301", **ANTHEM)
    w.remit([_day(w, ("11102", "220.00", "50.00", ""), ("17000", "150.00", "70.00", ""))], "20260601", **ANTHEM)
    w.run(today=TODAY)
    row = w.one("procedure_code='11102' AND signal='UNDERPAID_VS_OWN_RATE'")
    assert (row["expected_cents"], row["shortfall_cents"], row["ev"].get("back_cents")) == (10000, 1500, 3500), (row["title"], row["ev"])
    assert "$15.00 net with the other procedure" in row["title"]


def test_a_repair_at_half_beside_a_refused_dearer_mohs_on_the_list_is_paid_right(w):
    """The day's Mohs was refused and is on the list at its full price: once it is paid, the repair's half was right, so only the
    Mohs is asked for in full. A cheaper refused procedure explains nothing."""
    _procedures(w)
    w.remit([_day(w, ("17313", "1500.00", "0.00", "CO*4"), ("12032", "700.00", "150.00", "")),
             _day(w, ("17000", "150.00", "0.00", "CO*4"), ("12032", "700.00", "150.00", ""), i=901)], "20260601", **ANTHEM)
    det = w.run(today=TODAY)
    short = w.rows(SHORT)
    assert [r["patient_control_number"] for r in short] == [pcn(901)], [(r["patient_control_number"], r["title"]) for r in short]
    assert w.rows(f"patient_control_number='{pcn(900)}' AND category='denial'"), "the refused Mohs is on the list"
    assert counted(det, plan_price.REFUSED_FIRST) == (1, 15000), leftover(det)


def test_a_later_procedure_paid_a_quarter_of_its_price_says_so_plainly(w):
    """The remittance itself shows 17000 paid a quarter of its price: as the day's second procedure it is due half."""
    _procedures(w)
    w.remit([_day(w, ("11102", "220.00", "100.00", ""), ("17000", "150.00", "17.50", ""))], "20260601", **ANTHEM)
    w.run(today=TODAY)
    row = w.one("procedure_code='17000'")
    assert row["signal"] == "MPPR_EXCESS", row["title"]
    from remitwatch import story
    step = story.next_step(w.store.conn, row["finding_id"], today=TODAY)
    said = " ".join(step["steps"])
    assert "17000 was paid at 25% of its usual price; as a second procedure it is due 50%" in said and "Check first" not in said, said


@pytest.mark.parametrize("shown", ["its reduction", "its allowed amount"])
def test_a_refused_line_is_worth_the_price_the_payer_put_on_it(w, shown):
    """The remittance prices the refused line above what the payer usually allows, by the reduction it took (CO-45) or by the allowed
    amount it names (AMT*B6): its own word on this very line comes first, on the list and in the drawer."""
    _procedures(w)
    line = {"its reduction": sv("17000", "150.00", "0", None, "1", "CAS*CO*45*60.00**16*90.00~", "20260512"),
            "its allowed amount": sv("17000", "150.00", "0", "90.00", "1", "CAS*CO*16*150.00~", "20260512")}[shown]
    w.remit([claim(900, line + sv("99213", "156.66", "76.00", "76.00", "1", "CAS*CO*45*80.66~", "20260512"), "306.66", "76.00", dos="20260512")],
            "20260601", **ANTHEM)
    w.run(today=TODAY)
    row = w.one("procedure_code='17000'")
    assert (row["category"], row["expected_cents"], row["shortfall_cents"]) == ("denial", 9000, 9000), (row["title"], row["ev"])
    assert "the payer's own price on this answer, $90.00" in row["ev"]["basis"], row["ev"]["basis"]
    from remitwatch import story
    assert story.next_step(w.store.conn, row["finding_id"], today=TODAY)["expected_cents"] == 9000


def test_an_allowed_amount_that_is_the_whole_charge_prices_nothing(w):
    """A refused line whose remittance repeats the charge as its allowed amount: no price of the payer's, so the usual one stands."""
    _procedures(w)
    line = sv("17000", "150.00", "0", "150.00", "1", "CAS*CO*16*150.00~", "20260512")
    w.remit([claim(900, line + sv("99213", "156.66", "76.00", "76.00", "1", "CAS*CO*45*80.66~", "20260512"), "306.66", "76.00", dos="20260512")],
            "20260601", **ANTHEM)
    w.run(today=TODAY)
    assert w.one("procedure_code='17000'")["shortfall_cents"] == 7000


def test_a_claim_refused_whole_is_worth_the_prices_the_payer_put_on_its_lines(w):
    """The same where the payer refused the whole claim: each line at the price its answer shows, the others at the usual one."""
    _procedures(w)
    body = (sv("17000", "150.00", "0", None, "1", "CAS*CO*45*60.00**16*90.00~", "20260512") + sv("88305", "150.00", "0", None, "1", "CAS*CO*16*150.00~", "20260512"))
    w.remit([claim(900, body, "300.00", "0", dos="20260512", status="4")], "20260601", **ANTHEM)
    w.run(today=TODAY)
    row = w.one("signal='CLAIM_DENIED_UNPAID'")
    assert row["shortfall_cents"] == 9000 + 12000, (row["title"], row["ev"])


def test_a_line_above_the_companys_unit_limit_asks_only_up_to_it(w):
    """Twelve units answered, one allowed, at a company that pays ten a day: the item asks for the nine left of ten."""
    w.remit(many(100, 25, "17003", "12.00", "5.00", dos="20260110") + [units(300 + k, n, "50.00", f"202602{k + 1:02d}") for k, n in enumerate((11, 12, 13))],
            "20260301", **ANTHEM)
    w.remit([units(901, 12, "5.00", "20260513")], "20260601", **ANTHEM)
    w.run(today=TODAY)
    from remitwatch import states, story
    row = w.one(SHORT)
    f = dict(row, evidence=row["evidence"])
    assert states.units_ask(f) == "pay 9 more units of 17003, up to the 10 it allows in a day, at its usual $5.00 a unit ($45.00)", states.units_ask(f)
    said = " ".join(story.next_step(w.store.conn, row["finding_id"], today=TODAY)["steps"])
    assert "at least the 10 units" in said and "12 units billed" not in said, said


def test_a_few_low_payments_of_a_day_the_plan_also_paid_in_full_are_no_new_price(w):
    """On April 1 Cigna paid five visits its usual $94.00 and two $88.00; on May 12 it paid two more $88.00. April 1 read whole is no day
    of a new price, so the newest payments at $88.00 are two on one day: all four are short."""
    w.remit(many(100, 25, "99213", "156.00", "94.00", dos="20260110") + many(200, 5, "99213", "156.00", "94.00", dos="20260401")
            + many(210, 2, "99213", "156.00", "88.00", dos="20260401"), "20260420", **CIGNA)
    w.remit(many(900, 2, "99213", "156.00", "88.00", dos="20260512"), "20260601", **CIGNA)
    det = w.run(today=TODAY)
    assert sorted((r["patient_control_number"], r["shortfall_cents"]) for r in w.rows("signal='UNDERPAID_VS_OWN_RATE'")) == [
        (pcn(i), 600) for i in (210, 211, 900, 901)], dict(det.ema_counts)


@pytest.mark.parametrize("allowed, left, units, each, own, price", [
    (2898, 6, 7, 487, 414, 414),            # seven units at $4.14, and only near six at $4.87
    (5000, 10, 13, 500, 414, None),         # ten at the company's price to the cent, and only near twelve at the plan's
    (2898, 6, 6, 487, 414, None),           # six were billed: seven at the plan's price is no count of them
    (2898, 6, 7, 487, None, None)], ids=["the plan's count", "the company's count", "more than billed", "no price of its own"])
def test_the_units_left_out_are_counted_at_the_price_that_fits(monkeypatch, allowed, left, units, each, own, price):
    """A line allowed for some of its units: the count at the plan's own price stands only where it fits as well as the company's."""
    import types as T
    asked = []
    monkeypatch.setattr(plan_price, "physician_price", lambda *a: each)
    monkeypatch.setattr(plan_price, "clinician", lambda det, l: "np")
    monkeypatch.setattr(plan_price, "_own_price", lambda idx, l, plan, comp, day, usual, np, full: asked.append(np) or own)
    line = {"procedure_code": "17003", "modifiers_list": [], "allowed_cents": allowed, "service_date": "2026-03-02", "pos_class": "office"}
    got = plan_price._counted_again(T.SimpleNamespace(), T.SimpleNamespace(plan_of=lambda l, base: ()), line,
                                    {"unit_price_cents": each, "units_allowed": left}, units)
    assert (got, asked) == (price, [True])          # (a PA's line is read beside what the plan pays PAs)
