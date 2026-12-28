"""Eleven units of 17003 billed, one allowed at the insurer's usual $5.00 and put on the patient's deductible; the insurer names why the ten
others were left out, on the same line, with their number (CAS*CO*151*120.00*10, 222 or 119, remark N362: more units than it accepts). That is
the usual way to leave units out of a line. The same answer that pays the $5.00 is listed for the ten units. Invented data, on the file store
and the compact image."""
from __future__ import annotations

import pytest

from tests.test_plan_rates import claim
from tests.test_short_payments_of_several_units import SHORT
from tests.test_sizes_and_rates import sv
from tests.test_units_left_out_on_the_patient import kind, w  # noqa: F401  (w: Anthem's usual $5.00 a unit of 17003, charged at $12.00)

TODAY = "2026-06-15"


@pytest.mark.parametrize("paid", ["5.00", "0.00"], ids=["paid", "on the deductible"])
@pytest.mark.parametrize("carc", ["151", "222", "119", "273"])
def test_ten_units_left_out_under_a_reason_of_their_own_are_asked_for(w, carc, paid):
    share = "" if paid == "5.00" else "CAS*PR*1*5.00~"
    line = sv("17003", "132.00", paid, "5.00", "1", f"{share}CAS*CO*45*7.00**{carc}*120.00*10~", "20260415", billed_units="11") + "LQ*HE*N362~"
    w.remit([claim(900, line, "132.00", paid, dos="20260415")], "20260520")
    det = w.run(today=TODAY)
    got = [(r["signal"], r["shortfall_cents"], r["work_state"]) for r in w.rows("status='open'")]
    counted = {k: v for k, v in det.ema_counts.items() if v and ("patient" in k or "several_units" in k)}
    assert got == [("UNDERPAID_VS_OWN_RATE", 5000, "work_now")], (got, counted)
