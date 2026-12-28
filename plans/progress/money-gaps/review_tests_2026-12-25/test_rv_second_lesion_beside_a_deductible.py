"""One claim, one code, two lines: the first lesion (or the first units) allowed on the patient's deductible, the second refused. The refused
one is work of its own: the payer never answered it another way. With the first lesion PAID it is listed as such; with the first one on the
deductible it is closed as "a copy of the claim, so nothing is owed by the payer". Invented data, on the file store and the compact image."""
from __future__ import annotations

import pytest

from tests.test_plan_rates import DR, claim, types
from tests.test_short_payments_of_several_units import several
from tests.test_sizes_and_rates import DOC, World, clean, sv

TODAY = "2026-06-15"


@pytest.fixture(params=["file", "compact"])
def w(request, tmp_path):
    """Anthem's usual price: $150.00 for an excision (11402), $5.00 a unit for 17003."""
    world = World(tmp_path, request.param)
    types(world, (DOC, "100.00", DR, 1))
    world.remit(clean(100, 24, "11402", "300.00", "150.00") + clean(200, 24, "17003", "12.00", "5.00")
                + [several(230, 11, "55.00"), several(231, 11, "55.00")], "20260420")
    yield world
    world.store.close()


def _denial(w) -> dict:
    w.run(today=TODAY)
    got = w.rows("category IN ('denial', 'bundling')")
    assert len(got) == 1, [dict(r) for r in got]
    return dict(got[0])


@pytest.mark.parametrize("first", ["paid", "on the deductible"])
@pytest.mark.parametrize("carc, mods", [("97", "59"), ("151", "76"), ("50", "59")], ids=["bundled", "too many", "not necessary"])
def test_a_second_lesion_refused_beside_the_first_is_worked(w, first, carc, mods):
    """11402 allowed at $150.00 and 11402 with a modifier for the second lesion refused, both on one claim."""
    paid = "150.00" if first == "paid" else "0.00"
    share = "" if first == "paid" else "CAS*PR*1*150.00~"
    one = sv("11402", "300.00", paid, "150.00", "1", share + "CAS*CO*45*150.00~")
    two = sv("11402", "300.00", "0.00", None, "1", f"CAS*CO*{carc}*300.00~", mods=mods)
    w.remit([claim(900, one + two, "600.00", paid)], "20260520")
    row = _denial(w)
    assert row["work_state"] == "work_now", (row["work_state"], row["state_rule"], row["shortfall_cents"], row["state_basis"])


@pytest.mark.parametrize("first", ["paid", "on the deductible"])
def test_the_units_refused_on_a_line_the_payer_split_are_worked(w, first):
    """17003 for eleven spots: the payer split the line, allowed one ($5.00) and refused ten (CO-151, too many)."""
    paid = "5.00" if first == "paid" else "0.00"
    share = "" if first == "paid" else "CAS*PR*1*5.00~"
    one = sv("17003", "12.00", paid, "5.00", "1", share + "CAS*CO*45*7.00~", billed_units="11")
    ten = sv("17003", "120.00", "0.00", None, "10", "CAS*CO*151*120.00~", billed_units="11")
    w.remit([claim(910, one + ten, "132.00", paid)], "20260520")
    row = _denial(w)
    assert row["work_state"] == "work_now", (row["work_state"], row["state_rule"], row["shortfall_cents"], row["state_basis"])
