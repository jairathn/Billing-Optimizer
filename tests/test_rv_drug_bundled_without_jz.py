"""Review: a drug refused as part of another service (CO-97) whose remark says that a modifier is missing (N822). The step tells the biller to
add 59 or XS "if the note shows another lesion, site or specimen": a drug has none, and JZ or JW, the modifiers a drug's line lacks, are never
named. At a plan the change makes this step itself (before it, the page appealed with the note).

docs/OPERATIONS.md: "A drug (a J or Q code) that went out with neither JZ nor JW gets both cases"."""
from __future__ import annotations

import pytest

from remitwatch import appeals, story
from tests.review3.r3helpers import clm, sv
from tests.test_expected_amounts import World, who

DRUG, CLAIM, TODAY = "J3245", "CB0000931C017", "2026-06-01"


@pytest.mark.parametrize("kind", ["file", "compact"])
@pytest.mark.parametrize("payer, payer_id, cfi", [("KY MEDICARE", "MCRKY", "MB"), ("HUMANA", "61101", "16")], ids=["Medicare", "Humana MA"])
def test_a_drug_that_lacks_a_modifier_is_told_jz_or_jw(tmp_path, kind, payer, payer_id, cfi):
    w = World(tmp_path, kind)
    given = sv("96372", "40.00", "15.00", 1, "CAS*CO*45*25.00~", "20260302", allowed="15.00")               # its injection, paid
    drug = sv(DRUG, "960.00", "0.00", 100, "CAS*CO*97*960.00~LQ*HE*N822~", "20260302")
    one = clm(CLAIM, "1", "1000.00", "15.00", given + drug, who=who(931), payer_ctl="MC931A", dos="20260302").replace("*0.00*12*", f"*0.00*{cfi}*", 1)
    w.remit([one], "20260325", payer=payer, payer_id=payer_id)
    w.run(today=TODAY)
    f, = [dict(f) for f in w.rows("patient_control_number=?", CLAIM) if f["procedure_code"] == DRUG]
    page = story.next_step(w.store.conn, f["finding_id"], today=TODAY)
    said = " ".join([appeals.next_step(f) or "", page["action"], *page["steps"]])
    assert "JZ" in said and "59 or XS" not in said, said


@pytest.mark.parametrize("kind", ["file", "compact"])
@pytest.mark.parametrize("code, beside, wants", [("25075", "99213", "add RT or LT"), ("11056", "11720", "add Q7, Q8 or Q9")], ids=["an arm's excision", "foot care"])
def test_the_modifier_the_code_itself_asks_for_is_named_there_too(tmp_path, kind, code, beside, wants):
    """The same answer under CO-16 names the side (25075) or the class findings (11056): answer_steps.likely_modifier. Under CO-97 it is 59 or XS."""
    w = World(tmp_path, kind)
    other = sv(beside, "140.00", "75.00", 1, "CAS*CO*45*65.00~", "20260302", allowed="75.00")
    refused = sv(code, "860.00", "0.00", 1, "CAS*CO*97*860.00~LQ*HE*N822~", "20260302")
    one = clm(CLAIM, "1", "1000.00", "75.00", other + refused, who=who(931), payer_ctl="MC931A", dos="20260302").replace("*0.00*12*", "*0.00*16*", 1)
    w.remit([one], "20260325", payer="HUMANA", payer_id="61101")
    w.run(today=TODAY)
    f, = [dict(f) for f in w.rows("patient_control_number=?", CLAIM) if f["procedure_code"] == code]
    page = story.next_step(w.store.conn, f["finding_id"], today=TODAY)
    said = " ".join([appeals.next_step(f) or "", page["action"], *page["steps"]])
    assert wants in said.replace("Add", "add"), said
