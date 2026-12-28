"""Review: UnitedHealthcare's limit for a corrected claim is in the practice's agreement and is not on file (codes.CORRECTED_RULES says so:
'agreement': True, "the date shown uses the guide's own example, 90 days"). The question takes the example for the limit. A dose whose question
would start after those 90 days is never asked about, and one on file reads Expired, with $0 and "nothing to correct any more".

For the same claim every other page says "Ask first whether UnitedHealthcare still takes a corrected claim: its last day ... is in the
participation agreement and is not on file here" (answer_steps.corrected_limit, 'common_passed'). token_drug itself: "Where only the contract
gives one, there is no day, and the claim counts as open for a year from the service", which is what it does for Aetna."""
from __future__ import annotations

import pytest

from remitwatch import answer_steps, detect, token_drug
from tests.test_a_drug_at_a_token_charge_and_at_its_price import (  # noqa: F401
    DRUG, KINDS, TOKEN, _no_step_fails_quietly, _store, answer, prices, questions, run)

UHC, AETNA = dict(payer="UNITED HEALTHCARE", payer_id="87726"), dict(payer="AETNA", payer_id="60054")


@pytest.mark.parametrize("kind", KINDS)
def test_a_dose_past_the_guides_example_of_90_days_is_still_asked_about(tmp_path, kind):
    s = _store(tmp_path, kind)
    prices(s, tmp_path)
    for n, who in ((5, UHC), (6, AETNA)):
        answer(s, tmp_path, n, TOKEN, 80, "2026-08-28", dos="2026-08-10", who=who, cfi="12")
    day = "2026-12-01"                                                                          # 113 days after the service
    lim = answer_steps.corrected_limit({"payer_group": "UnitedHealthcare", "payer_kind": "commercial", "signal": "DENIED_MISSING_MODIFIER", "procedure_code": DRUG,
                                        "service_date": "2026-08-10", "payment_date": "2026-08-28", "evidence": "{}"}, day)
    assert lim["state"] == "common_passed", "the rest of the program: the agreement may give more"
    det = detect.Detector(s, run_id="r1", today=day)
    det.run()
    rows = {r["finding_id"]: dict(r) for r in s.query("SELECT * FROM findings")}
    assert sorted(f["payer_group"] for f in questions(rows)) == ["Aetna", "UnitedHealthcare"], \
        f"asked of {[f['payer_group'] for f in questions(rows)]}; counted as past the last day: {det.ema_counts.get('drug_token_past')}"


@pytest.mark.parametrize("kind", KINDS)
def test_a_question_on_file_does_not_expire_on_the_guides_example(tmp_path, kind):
    s = _store(tmp_path, kind)
    prices(s, tmp_path)
    answer(s, tmp_path, 5, TOKEN, 80, "2026-09-28", dos="2026-09-10", who=UHC, cfi="12")
    assert questions(run(s, today="2026-12-01"))[0]["shortfall_cents"] == 1_199_920
    f, = questions(run(s, "r2", today="2026-12-10"))                                            # the 91st day
    assert (f["work_state"], f["shortfall_cents"]) == ("work_now", 1_199_920), (f["work_state"], f["shortfall_cents"], token_drug.step(f, "2026-12-10")["do"])
