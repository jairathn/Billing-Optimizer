"""Medicare allowed one of eleven units of 17003 and put its $5.00 on the deductible; the patient's supplement then paid that $5.00 (claim
status 2, with what Medicare took off as OA-23). The item asks Medicare for the ten units it left out. Its own answer is on file: it is the
item's own line. Invented data, on the file store and the compact image."""
from __future__ import annotations

import pytest

from remitwatch import story
from tests.test_plan_rates import DR, claim, types
from tests.test_short_payments_of_several_units import SHORT, on_patient, several
from tests.test_sizes_and_rates import DOC, World, clean, sv

TODAY = "2026-06-15"
MEDICARE = dict(payer="CGS - MEDICARE KY", payer_id="15102")
SUPPLEMENT = dict(payer="AARP SUPPLEMENTAL", payer_id="AARPX")


@pytest.fixture(params=["file", "compact"])
def m(request, tmp_path):
    """Medicare's usual 17003: $5.00 a unit on 24 lines, and ten units paid in full on two visits. Then one of eleven, on the deductible."""
    w = World(tmp_path, request.param)
    types(w, (DOC, "100.00", DR, 1))
    w.remit(clean(100, 24, "17003", "12.00", "5.00", cfi="MB") + [several(130, 10, "50.00", cfi="MB"), several(131, 10, "50.00", cfi="MB")],
            "20260420", **MEDICARE)
    w.remit([on_patient(900, 11, "5.00", cfi="MB", status="19")], "20260520", **MEDICARE)
    yield w
    w.store.close()


@pytest.mark.parametrize("paid, left", [("", ""), ("5.00", ""), ("4.00", "CAS*PR*1*1.00~")],
                         ids=["no second payer", "the supplement paid it", "the supplement paid part"])
def test_the_step_still_asks_medicare_for_the_units_it_left_out(m, paid, left):
    if paid:
        m.remit([claim(900, sv("17003", "132.00", paid, "5.00", "11", "CAS*OA*23*127.00~" + left), "132.00", paid, status="2")], "20260605", **SUPPLEMENT)
    m.run(today=TODAY)
    row = m.one(SHORT)
    n = story.next_step(m.store.conn, row["finding_id"], today=TODAY)
    said = " ".join([str(row["state_basis"]), n["action"], *n["steps"]])
    assert "the primary's payment not on file" not in said and "look up the primary payer's payment" not in said, (row["state_rule"], said)
    assert "allow the 10 units" in n["action"], n["action"]
