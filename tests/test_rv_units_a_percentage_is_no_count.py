"""A line of several units, all of it on the patient, that the payer priced by a percentage of its usual price: every unit was allowed, at a
lower price. By chance the amount makes fewer units at the usual price. The rule holds such a line back where nothing on file shows the
plan's price (plan_price.settle: "so does a count that may be a price as well"), but it knows such a price only by a whole number of cents a
unit. Invented data, on the file store and the compact image."""
from __future__ import annotations

import pytest

from tests.test_plan_rates import DR, claim, many, types
from tests.test_short_payments_of_several_units import SHORT, on_patient, several
from tests.test_sizes_and_rates import DOC, World
from tests.test_units_left_out_on_the_patient import CIGNA, TODAY


def _world(tmp_path, kind: str, price: str, ten: str) -> World:
    """Cigna's usual price of 17003: `price` a unit on 25 lines, and ten units paid in full (`ten`) on two visits."""
    w = World(tmp_path, kind)
    types(w, (DOC, "100.00", DR, 1))
    w.remit(many(100, 25, "17003", "12.00", price, dos="20260110")
            + [several(130, 10, ten, dos="20260112"), several(131, 10, ten, dos="20260113")], "20260420", **CIGNA)
    return w


@pytest.mark.parametrize("kind", ["file", "compact"])
@pytest.mark.parametrize("price, ten, units, allowed", [
    ("5.00", "50.00", 10, "40.00"),                                             # the control: $4.00 a unit, held back
    ("4.87", "48.70", 10, "38.96"), ("4.87", "48.70", 5, "19.48"), ("4.87", "48.70", 12, "43.83")],
    ids=["80% of ten at $5.00", "80% of ten at $4.87", "80% of five at $4.87", "75% of twelve at $4.87"])
def test_a_plan_never_seen_that_pays_a_percentage_left_no_unit_out(tmp_path, kind, price, ten, units, allowed):
    w = _world(tmp_path, kind, price, ten)
    w.remit([on_patient(900, units, allowed, dos="20260512", cls="PERFORMANCE NETWORK")], "20260601", **CIGNA)
    w.run(today=TODAY)
    got = [(r["title"], r["shortfall_cents"]) for r in w.rows(SHORT)]
    w.store.close()
    assert not got, got


@pytest.mark.parametrize("kind", ["file", "compact"])
@pytest.mark.parametrize("units, allowed", [(5, "20.70"), (6, "24.84"), (7, "28.98"), (13, "53.81")])
def test_the_lower_price_for_a_pa_or_np_nobody_named_left_no_unit_out(tmp_path, kind, units, allowed):
    """85% of $4.87 a unit, the usual price for a PA or NP, on a remittance that names no clinician. 5 and 6 units are rightly not listed; 13
    units come within 24 cents of eleven at the usual price, and 7 units within 24 cents of six."""
    w = _world(tmp_path, kind, "4.87", "48.70")
    w.remit([on_patient(900, units, allowed, dos="20260512", npi="", prov="")], "20260601", **CIGNA)
    w.run(today=TODAY)
    got = [(r["title"], r["shortfall_cents"]) for r in w.rows(SHORT)]
    w.store.close()
    assert not got, got
