"""Review: Medicare returned the token claim (MA130), so the question says "send a new claim". The practice enters the dose again on a new bill
and sends it at its price. The question went on asking for the same claim until Medicare answered, though its claim file was on hand. It waits
for the answer now, and asks for no other claim; without an answer by its day it comes back, to ask Medicare where the claim is."""
from __future__ import annotations

import pytest

from remitwatch import token_drug
from tests.test_a_drug_at_a_token_charge_and_at_its_price import (  # noqa: F401
    DRUG, KINDS, PRICE, TOKEN, _no_step_fails_quietly, _store, answer, clm837, ev, pcn, prices, questions, run, send)


@pytest.mark.parametrize("kind", KINDS)
def test_a_dose_sent_again_on_a_new_bill_at_its_price_waits_for_the_answer(tmp_path, kind):
    s = _store(tmp_path, kind)
    prices(s, tmp_path)
    answer(s, tmp_path, 5, TOKEN, 0, "2026-09-28", dos="2026-09-10", remark="N822,MA130")           # returned: a new claim is the only way
    f, = questions(run(s, today="2026-10-01"))
    assert ev(f)["returned"] == 1 and "send a new claim" in token_drug.step(f, "2026-10-01")["steps"][1]
    # the new claim, under a new bill number, for the same member, name, day and drug, at the practice's price
    send(s, tmp_path, [clm837(pcn(105), [(DRUG, "15000.00", "20260910")], freq="1", member="W0000500")], "20261010")
    same = s.query("""SELECT COUNT(*) FROM claims_837 a JOIN claims b ON a.subscriber_id = b.patient_id AND a.patient_last = b.patient_last
                      AND a.patient_first = b.patient_first WHERE b.patient_control_number = ?""", (pcn(5),))[0][0]
    assert same == 1, "the store can tell that both claims are one patient's"
    f, = questions(run(s, "r2", today="2026-10-20"))
    said, due = token_drug.step(f, "2026-10-20"), f["follow_up_on"]
    assert (f["work_state"], f["state_rule"], ev(f)["sent"]) == ("waiting", token_drug.WAITING, [[pcn(5), "2026-09-10", "2026-10-10", due]]), f
    assert said["do"].startswith("Nothing to do until ") and "1 claim of J7777 to Medicare KY (CGS J15) went out again at the price (on Oct 10, 2026)" in said["do"], said
    assert "send a" not in " ".join([said["do"], said["line"], *said["steps"]]), said
    # the day passed, and no remittance on file reaches it: nothing says that the answer is late
    f, = questions(run(s, "r3", today="2027-04-01"))
    assert (f["work_state"], f["follow_up_on"]) == ("waiting", "2027-04-01"), f
    # Medicare's later answers are on file and none of this claim: the question is back, and asks where the claim is, never for another one
    answer(s, tmp_path, 9, PRICE, 960_000, "2027-03-30", dos="2027-03-15", left=240_000)
    f, = questions(run(s, "r4", today="2027-04-01"))
    said = token_drug.step(f, "2027-04-01")
    assert (f["work_state"], f["state_rule"]) == ("work_now", "owner_decision") and "ask Medicare KY (CGS J15) where it is" in said["line"], (f["state_basis"], said)
    assert "send a" not in " ".join([said["do"], said["line"], *said["steps"]]), said
