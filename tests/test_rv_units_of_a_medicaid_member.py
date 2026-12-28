"""Medicare allowed one of eleven units of 17003 and put its $5.00 on the deductible; Kentucky Medicaid answered as the second payer and paid
nothing more (CO-45). The patient is a Medicaid member, who is never billed for what Medicare leaves (RemitWatch's own rule:
states.medicaid_member, settled.share_to_bill). The step for the units left out says the rest "is owed by the patient" and that EMA bills the
patient's part. Invented data, on the file store and the compact image."""
from __future__ import annotations

import pytest

from remitwatch import story
from tests.test_plan_rates import claim
from tests.test_rv_units_a_supplement_paid_the_deductible import SHORT, m, sv  # noqa: F401  (m: Medicare's usual, and one of eleven units allowed)

TODAY = "2026-06-15"


@pytest.mark.parametrize("cas", ["CAS*OA*23*127.00~CAS*CO*45*5.00~", "CAS*OA*23*132.00~"], ids=["CO-45", "OA-23 for all of it"])
def test_a_medicaid_member_is_not_said_to_owe_the_units_left_out(m, cas):
    m.remit([claim(900, sv("17003", "132.00", "0.00", "0.00", "11", cas), "132.00", "0.00", status="2", cfi="MC")], "20260605",
            payer="KENTUCKY MEDICAID", payer_id="KYMED")
    m.run(today=TODAY)
    n = story.next_step(m.store.conn, m.one(SHORT)["finding_id"], today=TODAY)
    said = " ".join([n["action"], *n["steps"]])
    assert "allow the 10 units" in n["action"], n["action"]
    assert "owed by the patient" not in said and "bills the patient" not in said, said[:420]
