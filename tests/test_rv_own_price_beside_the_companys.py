"""Rule 2: "when a plan with a lower price of its own paid less than that price, the item, the letter and the form name the plan's own price".
Cigna's network pays $100.00 for a code, its traditional plan $80.00 on four other claims; a claim of that plan was paid less than its $80.00.
Two amounts say on their own what went wrong (a round share of the charge, a facility's price), and there the item's title and the letter name
the network's $100.00 as "its fee" or "the plan's price" beside the plan's own $80.00. A biopsy paid $50.00, half of the network's price, is
measured against the $100.00 altogether. Invented data, on the file store and the compact image."""
from __future__ import annotations

import pytest

from tests.test_plan_rates import DR, claim, many, types
from tests.test_short_payments_of_several_units import SHORT, letter
from tests.test_sizes_and_rates import DOC, World, sv
from tests.test_units_left_out_on_the_patient import CIGNA, OWN, TODAY, drawer, form


@pytest.fixture(params=["file", "compact"])
def world(request, tmp_path):
    w = World(tmp_path, request.param)
    types(w, (DOC, "100.00", DR, 1))
    yield w
    w.store.close()


def _short(w, code: str, charge: str, allowed: str) -> dict:
    w.remit(many(100, 25, code, charge, "100.00", dos="20260110") + many(140, 4, code, charge, "80.00", dos="20260301", **OWN), "20260420", **CIGNA)
    line = sv(code, charge, allowed, allowed, "1", f"CAS*CO*45*{float(charge) - float(allowed):.2f}~", "20260512")
    w.remit([claim(900, line, charge, allowed, dos="20260512", **OWN)], "20260601", **CIGNA)
    w.run(today=TODAY)
    return w.one(SHORT)


@pytest.mark.parametrize("code, charge, why", [("11102", "150.00", "40% of the billed charge"), ("99213", "220.00", "the plan's price for a facility")],
                         ids=["a round share of the charge", "a facility's price"])
def test_one_price_of_the_plan_is_named(world, code, charge, why):
    row = _short(world, code, charge, "60.00")
    written = " ".join(letter(row).split())
    assert row["shortfall_cents"] == 2000 and "own price for this code, as its other payments show, is $80.00" in written and "$80.00" in form(world, row)
    assert why in written, "the case is the one meant"
    named = [x for x in (row["title"], drawer(world, row)[0], written) if "$100.00" in x]
    assert not named, "\n".join(x[:900] for x in named)


@pytest.mark.parametrize("allowed", ["60.00", "50.00"], ids=["$60.00", "$50.00, half of the network's price"])
def test_the_gap_is_to_the_plans_own_price(world, allowed):
    row = _short(world, "11102", "220.00", allowed)
    assert row["shortfall_cents"] == 8000 - int(float(allowed) * 100), (row["title"], row["shortfall_cents"], form(world, row))
