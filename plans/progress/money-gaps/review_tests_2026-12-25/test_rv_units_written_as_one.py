"""Eleven units of 17003 were billed for $132.00 (the claim as sent is on file: 11 units); the insurer allowed one at its usual $5.00 and put it
on the patient's deductible. Its remittance gives the units it allowed (SVC05 1) and not those billed (SVC07 left out), as many do, or leaves both
out. The claim as sent and the line's charge both say eleven. Invented data, on the file store and the compact image."""
from __future__ import annotations

import pytest

from tests.test_plan_rates import claim, pcn
from tests.test_short_payments_of_several_units import DDL_837, SHORT
from tests.test_sizes_and_rates import sv
from tests.test_units_left_out_on_the_patient import kind, w  # noqa: F401  (w: Anthem's usual $5.00 a unit of 17003, charged at $12.00)

TODAY = "2026-06-15"


@pytest.mark.parametrize("paid", ["0.00", "5.00"], ids=["on the deductible", "paid"])
@pytest.mark.parametrize("units", ["", "1"], ids=["units left out", "written as 1"])
def test_ten_units_left_out_are_seen_where_the_claim_as_sent_says_eleven(w, units, paid):
    w.store.conn.executescript(DDL_837)
    w.store.conn.execute("""INSERT INTO lines_837 (line_837_key, claim_837_key, patient_control_number, line_seq, procedure_code,
                            charge_cents, units, service_date) VALUES ('L1', 'C1', ?, 1, '17003', 13200, 11, '2026-04-15')""", (pcn(900),))
    w.store.conn.commit()
    share = "CAS*PR*1*5.00~" if paid == "0.00" else ""
    w.remit([claim(900, sv("17003", "132.00", paid, "5.00", units, f"{share}CAS*CO*45*127.00~", "20260415"), "132.00", paid, dos="20260415")], "20260520")
    det = w.run(today=TODAY)
    got = [(r["ev"].get("units_billed"), r["shortfall_cents"], r["work_state"]) for r in w.rows(SHORT)]
    counted = {k: v for k, v in det.ema_counts.items() if v and ("patient" in k or "units" in k)}
    assert got == [(11, 5000, "work_now")], (got, counted)
