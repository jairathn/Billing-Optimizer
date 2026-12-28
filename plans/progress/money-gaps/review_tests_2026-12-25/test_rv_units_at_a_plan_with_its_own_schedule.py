"""Cigna's traditional plan has a price list of its own over four codes (four fifths of the network's), so the analysis reads its lines apart
from the network's. It has paid 17003 at $4.00 on 6 or 12 claims, every one at that price. It then allows one of the eleven units of a line,
$4.00: the ten it left out are worth $40.00 at the plan's own price. The same line is listed where the plan has 20 claims of the code, and
where the plan has four claims of 17003 and no other code on file; with 6 or 12 it is on no list and in no count. Invented data, on the file
store and the compact image."""
from __future__ import annotations

import pytest

from tests.test_plan_rates import DR, claim, many, types
from tests.test_short_payments_of_several_units import SHORT, several
from tests.test_sizes_and_rates import DOC, World, sv

CIGNA = dict(payer="CIGNA HEALTHCARE", payer_id="CIGTEST")
OWN = dict(cls="TRADITIONAL INDEMNITY")
CODES = (("99213", "180.00", 100.0), ("17000", "150.00", 80.0), ("17003", "12.00", 5.0), ("11102", "220.00", 110.0))


@pytest.fixture(params=["file", "compact"])
def kind(request):
    return request.param


def _one_of_eleven(on_patient: bool) -> str:
    paid = "0.00" if on_patient else "4.00"
    cas = ("CAS*PR*1*4.00~" if on_patient else "") + "CAS*CO*45*128.00~"
    return claim(900, sv("17003", "132.00", paid, "4.00", "11", cas), "132.00", paid, **OWN)


@pytest.mark.parametrize("n", [6, 12, 20], ids=["six claims of the plan", "twelve", "twenty"])
@pytest.mark.parametrize("on_patient", [True, False], ids=["on the deductible", "paid"])
def test_units_left_out_by_a_plan_with_a_price_list_of_its_own_are_asked_for(tmp_path, kind, n, on_patient):
    w = World(tmp_path, kind)
    types(w, (DOC, "100.00", DR, 1))
    claims, i = [], 100
    for code, charge, usual in CODES:
        claims += many(i, 25, code, charge, f"{usual:.2f}", dos="20260110") + many(i + 30, n, code, charge, f"{usual * .8:.2f}", dos="20260301", **OWN)
        i += 60
    w.remit(claims + [several(480, 10, "50.00", dos="20260112"), several(481, 10, "50.00", dos="20260113")], "20260420", **CIGNA)
    before = {k: v for k, v in w.run(today="2026-05-01").ema_counts.items() if v}
    w.remit([_one_of_eleven(on_patient)], "20260520", **CIGNA)
    det = w.run(today="2026-06-15")
    got = [(r["ev"].get("units_allowed"), r["shortfall_cents"], r["work_state"]) for r in w.rows(SHORT)]
    counts = {k: v for k, v in det.ema_counts.items() if v and before.get(k) != v and not k.startswith("state_")}
    w.store.close()
    assert got == [(1, 4000, "work_now")], (got, "counted:", counts)
