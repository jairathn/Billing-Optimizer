"""A plan with a lower price of its own (rule 2: "when a plan with a lower price of its own paid less than that price, the item, the letter
and the form name the plan's own price"). Cigna pays 17003 at $4.87 a unit, its traditional plan at $4.14 (15% less). A line of that plan is
measured against $4.14. Invented data, on the file store and the compact image."""
from __future__ import annotations

import json

import pytest

from tests.test_plan_rates import DR, many, types
from tests.test_short_payments_of_several_units import SHORT, several
from tests.test_sizes_and_rates import DOC, World
from tests.test_units_left_out_on_the_patient import CIGNA, OWN, TODAY, drawer, plan_paid

NETWORK, ITS_OWN = "4.87", "4.14"


@pytest.fixture(params=["file", "compact"])
def d(request, tmp_path):
    """Cigna's usual 17003 $4.87 a unit (25 lines of one unit, two of ten), and four claims of its traditional plan at $4.14 a unit."""
    world = World(tmp_path, request.param)
    types(world, (DOC, "100.00", DR, 1))
    world.remit(many(100, 25, "17003", "12.00", NETWORK, dos="20260110")
                + [several(130, 10, "48.70", dos="20260112"), several(131, 10, "48.70", dos="20260113")]
                + many(140, 4, "17003", "12.00", ITS_OWN, dos="20260301", **OWN), "20260420", **CIGNA)
    yield world
    world.store.close()


def _price(units: int, each: str = ITS_OWN) -> str:
    cents = units * int(each.replace(".", ""))
    return f"{cents // 100}.{cents % 100:02d}"


@pytest.mark.parametrize("units", [2, 5, 7, 10, 12, 13])
def test_a_line_paid_in_full_at_the_plans_own_price_is_not_listed(d, units):
    """Every unit billed was paid, at the price this plan pays for one unit: nothing is short."""
    d.remit([plan_paid(900, units, _price(units))], "20260601", **CIGNA)
    d.run(today=TODAY)
    assert not d.rows(SHORT), [(r["title"], r["shortfall_cents"]) for r in d.rows(SHORT)]


def test_units_left_out_are_asked_for_at_the_plans_own_price(d):
    """Seven of thirteen units paid at the plan's own $4.14: six are left out, $24.84."""
    d.remit([plan_paid(900, 13, _price(7))], "20260601", **CIGNA)
    d.run(today=TODAY)
    row = d.one(SHORT)
    ev = json.loads(row["evidence"])
    assert (ev.get("units_allowed"), row["shortfall_cents"]) == (7, 6 * 414), (row["title"], row["shortfall_cents"], drawer(d, row)[1])
