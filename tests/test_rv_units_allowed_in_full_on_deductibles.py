"""An insurer that allowed 6 to 11 units of 17003 in full on six claims, each on the patient's deductible (early in the year most claims
are). It then allowed one of eleven units. The rule sets the item aside because "the payer has not paid several units of the code in full on
any line on file" (several_units_never_paid), though it allowed them in full six times: whose pocket the money came from says nothing of
how many units the insurer allows. Invented data, on the file store and the compact image."""
from __future__ import annotations

import pytest

from tests.test_plan_rates import DR, types
from tests.test_short_payments_of_several_units import SHORT, on_patient, several
from tests.test_sizes_and_rates import DOC, World, clean

TODAY = "2026-06-15"


@pytest.mark.parametrize("kind", ["file", "compact"])
@pytest.mark.parametrize("how", ["paid", "on the deductible"])
def test_an_insurer_that_allowed_several_units_in_full_left_ten_out(tmp_path, kind, how):
    w = World(tmp_path, kind)
    types(w, (DOC, "100.00", DR, 1))
    full = several if how == "paid" else on_patient
    w.remit(clean(100, 24, "17003", "12.00", "5.00") + [full(130 + k, 6 + k, f"{5 * (6 + k)}.00") for k in range(6)], "20260420")
    w.remit([on_patient(900, 11, "5.00")], "20260520")
    det = w.run(today=TODAY)
    got = [(r["work_state"], r["shortfall_cents"]) for r in w.rows(SHORT)]
    counts = {k: v for k, v in det.ema_counts.items() if v and "several_units" in k}
    w.store.close()
    assert got == [("work_now", 5000)], (got, counts)
