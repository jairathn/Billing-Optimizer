"""Review: a dose entered again on a new bill, still at the token charge, is counted as two doses: twice the money, and two claims to correct for
one syringe. _corrected already reads another bill of the same patient, day and drug as the same dose when that bill shows the price."""
from __future__ import annotations

import pytest

from remitwatch import token_drug
from tests.test_a_drug_at_a_token_charge_and_at_its_price import (  # noqa: F401
    HUM, KINDS, MEDICARE, TODAY, TOKEN, _no_step_fails_quietly, _store, answer, ev, pcn, prices, questions, run)


@pytest.mark.parametrize("kind", KINDS)
def test_a_dose_medicare_returned_and_paid_on_a_new_bill_is_one_dose(tmp_path, kind):
    """Medicare returned the first claim (MA130). The practice entered it again on a new bill, at the same dollar, and Medicare paid 80 cents."""
    s = _store(tmp_path, kind)
    prices(s, tmp_path)
    answer(s, tmp_path, 5, TOKEN, 0, "2026-09-28", dos="2026-09-10", remark="N822,MA130")
    answer(s, tmp_path, 105, TOKEN, 80, "2026-10-28", dos="2026-09-10", member="W0000500")          # the same member, name, day and drug
    f, = questions(run(s, today=TODAY))
    e = ev(f)
    assert (e["doses"], [c[0] for c in e["claims"]], f["shortfall_cents"]) == (1, [pcn(105)], 1_199_920), token_drug.step(f, TODAY)["steps"][1]


@pytest.mark.parametrize("kind", KINDS)
def test_a_dose_the_wrong_payer_took_back_is_asked_of_the_right_one_alone(tmp_path, kind):
    """Humana paid it, found that the patient was not its member and took the 80 cents back. The new bill went to Medicare."""
    s = _store(tmp_path, kind)
    prices(s, tmp_path)
    answer(s, tmp_path, 5, TOKEN, 80, "2026-09-28", dos="2026-09-10", who=HUM, cfi="16")
    answer(s, tmp_path, 5, -TOKEN, -80, "2026-10-20", dos="2026-09-10", who=HUM, cfi="16", status="22")
    answer(s, tmp_path, 105, TOKEN, 80, "2026-10-28", dos="2026-09-10", member="W0000500")
    rows = questions(run(s, today=TODAY))
    assert [(f["payer_group"], f["shortfall_cents"]) for f in rows] == [(MEDICARE, 1_199_920)], [(f["payer_group"], f["shortfall_cents"]) for f in rows]
