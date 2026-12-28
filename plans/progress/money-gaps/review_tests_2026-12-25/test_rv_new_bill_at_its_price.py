"""Review: Medicare returned the token claim (MA130), so the question says "send a new claim". The practice enters the dose again on a new bill
and sends it at its price. The question goes on asking for the same claim until Medicare answers, though its claim file is on hand.

docs/OPERATIONS.md: "No press is needed. A claim leaves the question once a claim file or an answer shows the price"."""
from __future__ import annotations

import pytest

from remitwatch import token_drug
from tests.test_a_drug_at_a_token_charge_and_at_its_price import (  # noqa: F401
    DRUG, KINDS, TODAY, TOKEN, _no_step_fails_quietly, _store, answer, clm837, ev, pcn, prices, questions, run, send)


@pytest.mark.parametrize("kind", KINDS)
def test_a_dose_sent_again_on_a_new_bill_at_its_price_leaves_the_question(tmp_path, kind):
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
    got = questions(run(s, "r2", today="2026-10-20"))
    assert not got, token_drug.step(got[0], "2026-10-20")["line"]
