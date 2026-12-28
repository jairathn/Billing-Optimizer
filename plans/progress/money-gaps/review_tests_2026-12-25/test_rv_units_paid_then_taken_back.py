"""Eleven units of 17003, one allowed on the patient's deductible: the item asked for the ten left out ($50.00), and the insurer paid all eleven
($55.00). The biller marked the item Paid. A month later the insurer takes the $55.00 back and allows one unit again, $5.00: the $50.00 is owed
once more. The analysis says that answer is carried by the item a person worked, and that item stays closed as Paid with $50.00 recovered: nothing
is listed. Invented data, on the file store and the compact image."""
from __future__ import annotations

import pytest

from remitwatch.actions import apply_status
from tests.test_plan_rates import claim
from tests.test_short_payments_of_several_units import SHORT, on_patient, several
from tests.test_sizes_and_rates import sv
from tests.test_units_left_out_on_the_patient import kind, w  # noqa: F401  (w: Anthem's usual $5.00 a unit of 17003, charged at $12.00)

BACK_1 = claim(900, sv("17003", "-132.00", "0.00", "-5.00", "-11", "CAS*PR*1*-5.00~CAS*CO*45*-127.00~"), "-132.00", "0.00", status="22")
BACK_11 = claim(900, sv("17003", "-132.00", "-55.00", "-55.00", "-11", "CAS*CO*45*-77.00~"), "-132.00", "-55.00", status="22")


@pytest.mark.parametrize("again", [on_patient(900, 11, "5.00"), several(900, 11, "5.00")], ids=["on the deductible again", "and pays it"])
@pytest.mark.parametrize("marked", [False, True], ids=["nobody marked it Paid", "the biller marked it Paid"])
def test_units_paid_and_then_taken_back_are_asked_for_again(w, marked, again):
    w.remit([on_patient(900, 11, "5.00")], "20260520")
    w.run(today="2026-05-25")
    fid = w.one(SHORT)["finding_id"]
    apply_status(w.store.conn, fid, "appealed", "Appeal sent", actor="Biller One", at="2026-05-26T15:00:00+00:00")
    w.remit([BACK_1, several(900, 11, "55.00")], "20260610")
    if marked:
        apply_status(w.store.conn, fid, "resolved", "Paid on the portal", actor="Biller One", at="2026-06-11T15:00:00+00:00", recovered_cents=5000)
    w.store.conn.commit()
    w.run(today="2026-06-12")
    assert w.one(SHORT)["status"] == "resolved"
    w.remit([BACK_11, again], "20260710")
    det = w.run(today="2026-07-15")
    open_ = [(r["shortfall_cents"], r["work_state"]) for r in w.rows("category IN ('underpayment', 'takeback')") if r["work_state"] == "work_now"]
    said = [(r["status"], r["work_state"], r["state_basis"]) for r in w.rows(SHORT)]
    assert open_ == [(5000, "work_now")], (said, {k: v for k, v in det.ema_counts.items() if v and "patient" in k})
