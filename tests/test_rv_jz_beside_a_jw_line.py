"""Review: the step on a drug's line never looks at the claim's other line of the same drug. (a) A claim with J3245-JZ for the units given and
J3245-JW for the rest thrown away is refused because "the modifiers do not go together" (N519). JZ says that nothing was thrown away, so it has
to come off. The step says only "never both on one line", which this claim did not do. (b) The first line went out with no modifier, beside the
J3245-JW line. The step says to add JZ, or to bill the thrown away part on a line of its own: it is there already, and would be billed twice.

docs/OPERATIONS.md: the step "names the modifier where the claim's own facts or the code show which one it is"; answer_steps itself: "With a JW
line, the first line carries only the units given, with no JZ"."""
from __future__ import annotations

import re

import pytest

from remitwatch import appeals, story
from tests.review3.r3helpers import clm, sv
from tests.test_expected_amounts import World, who

DRUG, CLAIM, TODAY = "J3245", "CB0000931C017", "2026-06-01"         # a single-dose syringe counted in units of 1 mg: 90 given, 10 thrown away
GIVEN, WASTED = ("900.00", 90), ("100.00", 10)


def _page(tmp_path, kind, first_mods: str, carc: str, remark: str) -> str:
    """What the item of the first line tells the biller: its row and its page."""
    w = World(tmp_path, kind)
    lines = "".join(sv(DRUG, usd, "0.00", n, f"CAS*CO*{carc}*{usd}~LQ*HE*{remark}~", "20260302", mods=m)
                    for (usd, n), m in ((GIVEN, first_mods), (WASTED, "JW")))
    one = clm(CLAIM, "1", "1000.00", "0.00", lines, who=who(931), payer_ctl="MC931A", dos="20260302").replace("*0.00*12*", "*0.00*MB*", 1)
    w.remit([one.replace("~DTM*232*", "~MOA***MA130~DTM*232*", 1)], "20260325", payer="KY MEDICARE", payer_id="MCRKY")
    w.run(today=TODAY)
    f, = [dict(f) for f in w.rows("patient_control_number=?", CLAIM) if (f["modifiers"] or "") == first_mods]
    page = story.next_step(w.store.conn, f["finding_id"], today=TODAY)
    return " ".join([appeals.next_step(f), page["action"], *page["steps"]])


@pytest.mark.parametrize("kind", ["file", "compact"])
def test_jz_comes_off_the_first_line_when_the_claim_bills_the_waste(tmp_path, kind):
    said = _page(tmp_path, kind, "JZ", "4", "N519")
    assert re.search(r"(take|remove)[^.;]*JZ|(no|without) JZ", said), said


@pytest.mark.parametrize("kind", ["file", "compact"])
def test_the_waste_is_not_billed_a_second_time(tmp_path, kind):
    said = _page(tmp_path, kind, "", "16", "N822")
    assert "bill the part thrown away on a line of its own" not in said and "add JZ to" not in said.replace("Add", "add"), said


@pytest.mark.parametrize("kind", ["file", "compact"])
@pytest.mark.parametrize("code, dos", [("J3245", "20260303"), ("J1234", "20260302")], ids=["another day", "another drug"])
def test_a_jw_line_of_something_else_is_no_waste_of_this_dose(tmp_path, kind, code, dos):
    """The JW line beside it is for another day, or for another drug: nothing on the claim bills this dose's waste, so the step names JZ or JW."""
    w = World(tmp_path, kind)
    lines = sv(DRUG, "900.00", "0.00", 90, "CAS*CO*16*900.00~LQ*HE*N822~", "20260302") + sv(code, "100.00", "100.00", 10, "", dos, mods="JW")
    one = clm(CLAIM, "1", "1000.00", "100.00", lines, who=who(931), payer_ctl="MC931A", dos="20260302").replace("*100.00*12*", "*100.00*MB*", 1)
    w.remit([one], "20260325", payer="KY MEDICARE", payer_id="MCRKY")
    w.run(today=TODAY)
    f, = [dict(f) for f in w.rows("patient_control_number=?", CLAIM) if not f["modifiers"]]
    page = story.next_step(w.store.conn, f["finding_id"], today=TODAY)
    said = " ".join([appeals.next_step(f), page["action"], *page["steps"]])
    assert "waste_line" not in f["evidence"] and re.search(r"[Aa]dd JZ to J3245", said), said
