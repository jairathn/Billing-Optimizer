"""Release check of wip/rv-fix, round 2 (F7, states._payer_answered): one Blue plan's CO-109 that names another Blue plan
to bill counts as that other plan's answer, and the patient's credit closes although the named plan never answered.

The payer name rules put every Blue Cross Blue Shield plan in one group, 'Anthem / BCBS' (codes.normalize_payer: ANTHEM
TEST and BLUE CROSS BLUE SHIELD OF TEST both give ('Anthem / BCBS', 'commercial')), and that group is not one of
detect.MANY_PAYER_GROUPS. The Blue plans are separate companies, and the rule as docs/OPERATIONS.md (#677) and the
docstring of _payer_answered state it is: the named payer has answered when an answer came from it (its name or id) or
"from the same kind of plan of its own company"; "a name ... only a group of many payers holds is matched by its own words
only". Here ANTHEM TEST (commercial, filing indicator 12) answers a visit CO-109 and its 835 names BLUE CROSS BLUE SHIELD
OF TEST as the payer to bill. That plan never answered. Same group, same kind: _payer_answered returns True on ANTHEM
TEST's own answer, the hold never starts, and #677 (4 Dec 2026) closes the patient's $125.00 self-pay credit as settled
by the patient. Before the round (1cee43a, c92b11c) the same was so (company alone); ea77a20's kind check leaves it.

Control: the same answer naming a plan the rules do not group (matched by its own words) holds the credit.
Every patient, claim, payer and amount is invented. Both store kinds (tests/test_sweep_fix3.py's world fixture)."""
from __future__ import annotations

import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, ROOT)

from tests.test_rv_check_677_named_plan import TODAY, P, _answer, _as_before_677, _credit, _denials, _ema, _why  # noqa: E402
from tests.test_sweep_fix3 import _env, kind, run, world  # noqa: E402,F401


from remitwatch import states  # noqa: E402


@pytest.fixture(autouse=True)
def _hold_on(monkeypatch):
    """Written on 054c869, where the named-payer hold was always on. The owner switched it off on 4 Dec 2026
    (states.NAMED_PAYER_HOLDS); this case matters only once it is switched on again."""
    monkeypatch.setattr(states, "NAMED_PAYER_HOLDS", True)

ANSWERING = "ANTHEM TEST"


@pytest.mark.parametrize("named", ["BLUE CROSS BLUE SHIELD OF TEST", "HIGHMARK TEST"], ids=["other_blue_plan", "control_ungrouped"])
def test_a_credit_stays_listed_while_the_other_blue_plan_named_has_not_answered(world, tmp_path, named):
    store, lg = world
    n = 75 if named.startswith("BLUE") else 76
    trace = _answer(store, n=n, payer=ANSWERING, cfi="12", names=named, reason=("CO", "109"))
    link = _ema(store, lg, tmp_path, n=n, trace=trace, payer=P["bcbs"])
    run(store, TODAY)
    got = _credit(store, link)
    assert not [r for r in got if r["state_rule"] == "credit_settled_by_patient"], (
        f"closed as settled by the patient on {ANSWERING}'s own CO-109, which names {named} to bill; that plan never answered",
        _why(got), _why(_denials(store)))
    _as_before_677(store, link)
