"""Review: a visit refused for a missing modifier (N822) while the plan also waits for the patient's own answer (N179) or their insurance details
(N197). The page says both. The list's row, the export, Ask and the packet say the modifier alone ("Add 25 ..., then send a corrected claim"), so
the claim goes again before the patient has answered and is refused again.

docs/OPERATIONS.md, "A line refused because a modifier is missing": "No remark drops out because another one stands beside it ... and the list, its
export, the packet, the card on how to send it and Ask say the same"."""
from __future__ import annotations

import json

import pytest

from remitwatch import appeals, story
from tests.review3.r3helpers import clm, sv
from tests.test_expected_amounts import World, who

CLAIM, TODAY = "CB0000931C017", "2026-06-01"


@pytest.mark.parametrize("kind", ["file", "compact"])
@pytest.mark.parametrize("remark", ["N179", "N197"])
def test_the_row_and_the_packet_say_that_the_plan_waits_for_the_patient(tmp_path, kind, remark):
    w = World(tmp_path, kind)
    visit = sv("99213", "210.00", "0.00", 1, f"CAS*CO*16*210.00~LQ*HE*N822~LQ*HE*{remark}~", "20260302")
    w.remit([clm(CLAIM, "1", "210.00", "0.00", visit, who=who(931), payer_ctl="MC931A", dos="20260302").replace("*0.00*12*", "*0.00*16*", 1)],
            "20260325", payer="HUMANA", payer_id="61101")
    w.run(today=TODAY)
    f, = [dict(f) for f in w.rows("patient_control_number=?", CLAIM)]
    n = story.next_step(w.store.conn, f["finding_id"], today=TODAY)
    page = n["action"]
    assert "a modifier is missing (N822)" in page and "patient" in page, page           # (the page has both)
    assert any(x.startswith("Call the patient: Humana Medicare Advantage will not pay until they answer it") for x in n["steps"]), n["steps"]
    row = appeals.next_step(f)
    packet = appeals.build_packet({"finding": dict(f, evidence=json.loads(f["evidence"] or "{}")), "lines": [], "adjustments": [], "remarks": []})
    assert "patient" in row and "patient" in packet["corrected_claim_instructions"], (row, packet["corrected_claim_instructions"])


@pytest.mark.parametrize("kind", ["file", "compact"])
def test_a_claim_that_waits_for_the_patient_alone_says_so_once(tmp_path, kind):
    w = World(tmp_path, kind)
    visit = sv("99213", "210.00", "0.00", 1, "CAS*CO*16*210.00~LQ*HE*N179~", "20260302")
    w.remit([clm(CLAIM, "1", "210.00", "0.00", visit, who=who(931), payer_ctl="MC931A", dos="20260302").replace("*0.00*12*", "*0.00*16*", 1)],
            "20260325", payer="HUMANA", payer_id="61101")
    w.run(today=TODAY)
    f, = [dict(f) for f in w.rows("patient_control_number=?", CLAIM)]
    row = appeals.next_step(f)
    assert row.lower().count("call the patient") == 1, row
