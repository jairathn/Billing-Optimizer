"""Release check of wip/rv-fix, round 2 (F7, states._payer_answered): Medicare, named to bill by a commercial plan's
CO-109, answers under its contractor's own name and denies the claim too, and the credit is held for good. This was
already so before this round (1cee43a): reported as found while checking the round's F7 edges, not as its regression.

A commercial plan (ANTHEM TEST, filing indicator 12) answers a visit CO-109 and its 835 names MEDICARE as the payer to
bill (NM1*PR). The practice bills Medicare, and Medicare's contractor answers the claim under its own 835 name (the test
suite's MEDICARE TEST, filing indicator MB) and denies it too (CO-96). Every payer has now answered "not ours / not
covered" and the patient paid $125.00 out of pocket: the owner's #677 rule (4 Dec 2026) closes the credit as settled by
the patient. But the payer name rules put both "MEDICARE" and "MEDICARE TEST" in the loose group "Medicare (other)", so
_payer_answered matches them by their own words only ("MEDICARE" is not "MEDICARE TEST"): Medicare never counts as
having answered, and the credit stays in Work now for good as "refund the patient".

Control: Medicare answering under exactly the name the plan gave closes the credit.
Every patient, claim, payer and amount is invented. Both store kinds (tests/test_sweep_fix3.py's world fixture)."""
from __future__ import annotations

import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, ROOT)

from tests.test_rv_check_677_named_plan import TODAY, P, _answer, _closed_as_677, _credit, _denials, _ema, _why  # noqa: E402
from tests.test_sweep_fix3 import MCR_835, _env, kind, run, world  # noqa: E402,F401


from remitwatch import states  # noqa: E402


@pytest.fixture(autouse=True)
def _hold_on(monkeypatch):
    """Written on 054c869, where the named-payer hold was always on. The owner switched it off on 4 Dec 2026
    (states.NAMED_PAYER_HOLDS); this case matters only once it is switched on again."""
    monkeypatch.setattr(states, "NAMED_PAYER_HOLDS", True)

COMMERCIAL = "ANTHEM TEST"


@pytest.mark.parametrize("answered_as", [MCR_835, "MEDICARE"], ids=["contractor_name", "control_same_name"])
def test_medicare_named_by_a_commercial_answer_denied_it_too_and_the_credit_closes_as_677(world, tmp_path, answered_as):
    store, lg = world
    n = 48 if answered_as == MCR_835 else 49
    trace = _answer(store, n=n, payer=COMMERCIAL, cfi="12", names="MEDICARE")               # bill Medicare
    _answer(store, n=n, sub=2, payer=answered_as, cfi="MB", days=50, reason=("CO", "96"))   # Medicare: not covered either
    link = _ema(store, lg, tmp_path, n=n, trace=trace, payer=P["bcbs"])
    run(store, TODAY)
    got = _credit(store, link)
    assert [(r["work_state"], r["state_rule"]) for r in got] == [("done", "credit_settled_by_patient")], (
        f"Medicare, named as MEDICARE, answered as {answered_as} and denied the claim too; the credit is still held",
        _why(got), _why(_denials(store)))
    _closed_as_677(store, link)
