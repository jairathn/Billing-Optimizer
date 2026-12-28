"""The payer split one billed line in parts: each part has its share of the charge (SVC02) and of the units (SVC05) and the units of the whole
line (SVC07). All the units were allowed, on the patient's deductible. A line of two units can only be split in two equal halves, and the rule
that knows a split line (detect._units_owed) knows it by unequal charges alone. Invented data, on the file store and the compact image."""
from __future__ import annotations

import pytest

from tests.test_plan_rates import claim
from tests.test_short_payments_of_several_units import SHORT
from tests.test_sizes_and_rates import sv
from tests.test_units_left_out_on_the_patient import kind, w  # noqa: F401  (w: Anthem's usual $5.00 a unit of 17003, charged at $12.00)

TODAY = "2026-06-15"


def _part(units: int, whole: int) -> str:
    """One part of the line: `units` of the `whole` billed, at $12.00 a unit, allowed at $5.00 a unit, all on the deductible."""
    return sv("17003", f"{12 * units}.00", "0.00", f"{5 * units}.00", str(units), f"CAS*PR*1*{5 * units}.00~CAS*CO*45*{7 * units}.00~", billed_units=str(whole))


@pytest.mark.parametrize("parts", [(1, 10), (1, 1), (5, 5)], ids=["11 units as 1 and 10", "2 units as 1 and 1", "10 units as 5 and 5"])
def test_a_line_split_in_parts_and_allowed_whole_is_not_short(w, parts):
    whole = sum(parts)
    w.remit([claim(900, "".join(_part(n, whole) for n in parts), f"{12 * whole}.00", "0.00")], "20260520")
    w.run(today=TODAY)
    got = [(r["title"], r["shortfall_cents"]) for r in w.rows(SHORT)]
    assert not got, got
