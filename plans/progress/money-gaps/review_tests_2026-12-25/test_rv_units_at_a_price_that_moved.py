"""The count of units left out of a line on the patient is tried at the insurer's usual price and at a LOWER price of the plan, never at a higher
one, nor at the price the insurer pays now.

1. Anthem paid 17003 at $5.00 a unit in January and pays $6.00 (or $4.00) on every claim since April, twelve of them. In May it allows one, or six,
   of the eleven units of a line, at the new price, on the patient's deductible.
2. Cigna's usual price is $5.00; one plan of it (named on the remittance) pays $6.00 on every claim, twelve of them, and allows one, or six, of eleven.

The units it left out are only counted as a gap in price (on_patient_price_only); the same line paid is listed. Invented data, on the file store
and the compact image."""
from __future__ import annotations

import pytest

from tests.test_plan_rates import DR, claim, many, types
from tests.test_short_payments_of_several_units import SHORT, on_patient, several
from tests.test_sizes_and_rates import DOC, World, sv

CIGNA = dict(payer="CIGNA HEALTHCARE", payer_id="CIGTEST")
PLAN = "PREFERRED PROVIDER PLAN"


@pytest.fixture(params=["file", "compact"])
def w(request, tmp_path):
    got = World(tmp_path, request.param)
    types(got, (DOC, "100.00", DR, 1))
    yield got
    got.store.close()


def _listed(w) -> None:
    det = w.run(today="2026-06-15")
    got = [(r["title"], r["shortfall_cents"], r["work_state"]) for r in w.rows(SHORT)]
    counts = {n: v for n, v in det.ema_counts.items() if v and "patient" in n}
    assert len(got) == 1 and got[0][2] == "work_now", (got, counts)


@pytest.mark.parametrize("line", [on_patient, several], ids=["on the deductible", "paid"])
@pytest.mark.parametrize("new", [6.00, 4.00], ids=["now $6.00", "now $4.00"])
@pytest.mark.parametrize("k", [1, 6], ids=["one of eleven", "six of eleven"])
def test_units_left_out_at_the_new_price_are_asked_for(w, line, new, k):
    w.remit(many(100, 25, "17003", "12.00", "5.00", dos="20260110") + [several(130, 10, "50.00", dos="20260112")], "20260215")
    w.remit(many(140, 12, "17003", "12.00", f"{new:.2f}", dos="20260405"), "20260425")
    w.remit([line(900, 11, f"{k * new:.2f}", dos="20260501")], "20260520")
    _listed(w)


@pytest.mark.parametrize("on_pt", [True, False], ids=["on the deductible", "paid"])
@pytest.mark.parametrize("k", [1, 6], ids=["one of eleven", "six of eleven"])
def test_units_left_out_at_a_plans_own_higher_price_are_asked_for(w, on_pt, k):
    w.remit(many(100, 25, "17003", "12.00", "5.00") + [several(130, 10, "50.00"), several(131, 10, "50.00")], "20260420", **CIGNA)
    w.remit(many(200, 12, "17003", "12.00", "6.00", cls=PLAN), "20260425", **CIGNA)
    paid = "0.00" if on_pt else f"{k * 6:.2f}"
    cas = (f"CAS*PR*1*{k * 6:.2f}~" if on_pt else "") + f"CAS*CO*45*{132 - k * 6:.2f}~"
    w.remit([claim(900, sv("17003", "132.00", paid, f"{k * 6:.2f}", "11", cas), "132.00", paid, cls=PLAN)], "20260520", **CIGNA)
    _listed(w)
