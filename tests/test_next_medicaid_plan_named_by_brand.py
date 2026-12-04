"""Release check of wip/rv-fix, round 2 (F7, ea77a20): round 1's f7-same-company-medicaid-plan-closes-credit is fixed only
for a Medicaid plan whose name carries the word MEDICAID; a company's Medicaid plan named by its brand still closes the
patient's credit on the commercial plan's own answer.

ea77a20 counts an answer as the named plan's (states._payer_answered) by its own name or id, or by its company AND kind of
plan, where the named plan's kind is codes.normalize_payer of its name alone. The payer name rules read the Medicaid brands
of the large companies as the company's commercial plan: AETNA BETTER HEALTH OF ..., UNITEDHEALTHCARE COMMUNITY PLAN OF
..., HUMANA HEALTHY HORIZONS IN ... all give (company, 'commercial'). So when the company's commercial plan (filing
indicator CI) answers a visit CO-109 and its 835 names the company's Medicaid plan by its brand as the payer to bill:
  - _names_medicaid does not see a Medicaid plan (the kind is 'commercial'), and
  - _named_payer_waits finds the named plan "answered" by the very answer that names it (same company, same kind),
and #677 (4 Dec 2026) closes the patient's $125.00 self-pay credit as settled by the patient ("no refund is due") although
the Medicaid plan never answered and what a Medicaid plan's member paid is a refund question (states._names_medicaid's own
docstring). This was so before the round as well (1cee43a, c92b11c matched by company alone); the round's fix answers the
round-1 test's spelling only.

Control: the same answer naming the plan with the word MEDICAID holds the credit (round 1's case, fixed).
Every patient, claim, payer and amount is invented. Both store kinds (tests/test_sweep_fix3.py's world fixture).

The fix: codes.names_medicaid_plan reads a Medicaid brand (codes.MEDICAID_BRANDS) as a Medicaid plan by its name alone;
states._names_medicaid and states.medicaid_member use it."""
from __future__ import annotations

import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from tests.test_rv_check_677_named_plan import TODAY, P, _answer, _as_before_677, _credit, _denials, _ema, _why  # noqa: E402
from tests.test_sweep_fix3 import _env, kind, run, world  # noqa: E402,F401

CASES = [
    # (the company's commercial plan that answers CO-109, the company's Medicaid plan it names by brand)
    ("AETNA TEST", "AETNA BETTER HEALTH OF TEST"),
    ("UNITEDHEALTHCARE TEST", "UNITEDHEALTHCARE COMMUNITY PLAN OF TEST"),
    ("HUMANA TEST", "HUMANA HEALTHY HORIZONS IN TEST"),
]


def _world(store, lg, tmp_path, *, n, answering, named):
    trace = _answer(store, n=n, payer=answering, cfi="CI", names=named, reason=("CO", "109"))
    return _ema(store, lg, tmp_path, n=n, trace=trace, payer=P["commercial"])


@pytest.mark.parametrize("answering, named", CASES, ids=["aetna", "uhc", "humana"])
def test_a_credit_stays_listed_while_the_medicaid_plan_named_by_its_brand_has_not_answered(world, tmp_path, answering, named):
    store, lg = world
    n = {"AETNA TEST": 71, "UNITEDHEALTHCARE TEST": 72, "HUMANA TEST": 73}[answering]
    link = _world(store, lg, tmp_path, n=n, answering=answering, named=named)
    run(store, TODAY)
    got = _credit(store, link)
    assert not [r for r in got if r["state_rule"] == "credit_settled_by_patient"], (
        f"closed as settled by the patient on {answering}'s own CO-109, which names the company's Medicaid plan {named}; "
        "that plan never answered", _why(got), _why(_denials(store)))
    _as_before_677(store, link)


def test_control_the_same_answer_naming_the_plan_with_the_word_medicaid_holds_the_credit(world, tmp_path):
    store, lg = world
    link = _world(store, lg, tmp_path, n=74, answering="AETNA TEST", named="AETNA TEST MEDICAID")
    run(store, TODAY)
    _as_before_677(store, link)


@pytest.mark.parametrize("name, medicaid", [
    ("AETNA BETTER HEALTH OF TEST", True), ("UNITEDHEALTHCARE COMMUNITY PLAN OF TEST", True), ("UHC COMMUNITY PLAN", True),
    ("HUMANA HEALTHY HORIZONS IN TEST", True), ("TEST HEALTHKEEPERS PLUS", True), ("TEST MEDI-CAL PLAN", True),
    ("TEST MEDICAID", True),
    # the word MEDICAL in a commercial plan's name is never Medi-Cal (a first draft of the list read it so)
    ("TEST TPA MEDICAL", False), ("NORTHWIND MEDICAL BENEFITS", False),
    # a company's name alone, its marketplace plan and its commercial HMO are not its Medicaid plan
    ("AETNA TEST", False), ("AMBETTER FROM TEST", False), ("TEST HEALTHKEEPERS", False),
    ("", False), ("   ", False), (None, False)])
def test_which_payer_names_name_a_medicaid_plan(name, medicaid):
    from remitwatch.codes import names_medicaid_plan
    assert names_medicaid_plan(name) is medicaid
