"""Units left out of a line on the patient, and a claim of ONE more lesion billed for the same visit a week later (a missed charge, 17003 with
modifier 76 or 59, on the bill's second claim). The payer's answer to that claim says nothing of the ten units it left out of the first: the
item stays. Invented data, on the file store and the compact image."""
from __future__ import annotations

import pytest

from tests.test_plan_rates import claim
from tests.test_short_payments_of_several_units import SHORT, on_patient
from tests.test_sizes_and_rates import sv
from tests.test_units_left_out_on_the_patient import kind, w  # noqa: F401  (w: Anthem's usual $5.00 a unit of 17003)

TODAY = "2026-06-15"


def _one_more(mods: str, paid: bool, i: int = 900) -> str:
    """The bill's second claim (C018 beside C017): one more lesion, allowed at $5.00, paid or on the deductible."""
    how = "" if paid else "CAS*PR*1*5.00~"
    got = "5.00" if paid else "0.00"
    line = sv("17003", "12.00", got, "5.00", "1", how + "CAS*CO*45*7.00~", mods=mods)
    return claim(i, line, "12.00", got).replace("C017", "C018")


@pytest.mark.parametrize("then", ["nothing more", "one more on the deductible (76)", "one more on the deductible (59)", "one more paid (59)"])
def test_the_units_left_out_stay_listed_when_one_more_lesion_is_billed(w, then):
    w.remit([on_patient(900, 11, "5.00")], "20260515")
    if then != "nothing more":
        w.remit([_one_more("76" if "76" in then else "59", "paid" in then)], "20260522")
    det = w.run(today=TODAY)
    got = [(r["work_state"], r["shortfall_cents"]) for r in w.rows(SHORT)]
    assert got == [("work_now", 5000)], (got, {k: v for k, v in det.ema_counts.items() if v and "on_patient" in k})
