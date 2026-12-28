"""Review: one id per drug and payer, so a press on last year's question answers for every dose to come. Only Let go is meant to
(docs/OPERATIONS.md: "press Let go ... not asked about at that payer again, whatever goes out later"). A question marked Paid, because the
claims it listed were corrected and paid, hides the doses that go out at the token charge months later; one marked Sent tells the staff to
follow up on them, as if they had been sent.

SECOND_RATE and OLD_FEE_SCHEDULE have the same shape and give lines that came after a worked item a finding of their own (detect.py)."""
from __future__ import annotations

import pytest

from tests.test_a_drug_at_a_token_charge_and_at_its_price import (  # noqa: F401
    KINDS, PRICE, TODAY, TOKEN, _no_step_fails_quietly, _store, answer, ev, prices, questions, run)


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("press", ["resolved", "appealed"], ids=["Paid", "Sent"])
def test_new_doses_are_asked_about_after_the_last_ones_were_corrected_and_paid(tmp_path, kind, press):
    s = _store(tmp_path, kind)
    prices(s, tmp_path)
    answer(s, tmp_path, 5, TOKEN, 80, "2026-09-28", dos="2026-09-10")
    f, = questions(run(s, today=TODAY))
    fid = f["finding_id"]
    # the practice did buy it: Medicare reopened the claim, and a person marked the question
    s.conn.execute("UPDATE findings SET status=?, status_changed_at='2026-12-01T15:00:00+00:00', appealed_at=? WHERE finding_id=?",
                   (press, "2026-12-01" if press == "appealed" else None, fid))
    s.conn.commit()
    answer(s, tmp_path, 5, PRICE, 960_000, "2026-12-20", dos="2026-09-10", claim="C024", left=240_000)
    assert not questions(run(s, "r2", today="2027-01-05")), "the one claim it listed is paid at its price"
    # in April two more doses go out at the token charge: nobody has corrected or sent them
    for n, dos in ((27, "2027-04-02"), (28, "2027-04-05")):
        answer(s, tmp_path, n, TOKEN, 80, "2027-04-20", dos=dos)
    f, = questions(run(s, "r3", today="2027-04-21"))
    assert [c[1] for c in ev(f)["claims"]] == ["2027-04-02", "2027-04-05"]
    assert (f["work_state"], "Marked" in (f["state_basis"] or "")) == ("work_now", False), (f["work_state"], f["shortfall_cents"], f["state_basis"])
