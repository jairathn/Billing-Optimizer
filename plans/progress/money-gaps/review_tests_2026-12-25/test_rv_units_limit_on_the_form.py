"""An insurer whose payments show it allows ten units of 17003 a day at most. The item, its step and the letter ask for those ten; the form's
reason, for the same item, asks for "the units billed" (twelve) at an amount that is ten units'. Invented data, on both kinds of store."""
from __future__ import annotations

import pytest

from tests.test_plan_rates import DR, many, types
from tests.test_short_payments_of_several_units import SHORT, letter, on_patient, several
from tests.test_sizes_and_rates import DOC, World
from tests.test_units_left_out_on_the_patient import CIGNA, OWN, TODAY, form


@pytest.fixture(params=["file", "compact"])
def ten_a_day(request, tmp_path):
    """Cigna's usual 17003 is $5.00 a unit, and six lines of 11 to 13 units were each allowed ten ($50.00): its limit a day. Its traditional
    plan pays $4.00 a unit."""
    world = World(tmp_path, request.param)
    types(world, (DOC, "100.00", DR, 1))
    world.remit(many(100, 25, "17003", "12.00", "5.00", dos="20260110")
                + [several(130 + k, 11 + k % 3, "50.00", dos=f"202601{12 + k}") for k in range(6)]
                + many(140, 4, "17003", "12.00", "4.00", dos="20260301", **OWN), "20260420", **CIGNA)
    yield world
    world.store.close()


@pytest.mark.parametrize("claim_, asked", [
    (on_patient(900, 12, "4.00", dos="20260512", **OWN), "$40.00"), (several(900, 12, "5.00", dos="20260512"), "$50.00")],
    ids=["on the patient, at the plan's own price", "paid, at the usual price"])
def test_the_form_asks_for_the_units_the_letter_asks_for(ten_a_day, claim_, asked):
    w = ten_a_day
    w.remit([claim_], "20260601", **CIGNA)
    w.run(today=TODAY)
    row = w.one(SHORT)
    said, written = form(w, row), " ".join(letter(row).split())
    assert "10 units the plan allows in a day" in written and "Please allow those units" in written and asked in written, written      # the letter: ten
    assert asked in said and "the units billed" not in said and "10" in said, said
