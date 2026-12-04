"""Release check of wip/rv-fix, round 2 (F7, ea77a20): the named plan's own answer no longer lifts the hold when the 835
names that plan by its company name only.

ea77a20 counts an answer as the named plan's (states._payer_answered) by its own name or id, or by its company AND kind of
plan: `rk == kind`, where `kind` is codes.normalize_payer(name) of the NAMED plan (its name alone: no claim filing
indicator comes with an NM1*PR name) and `rk` is states.row_group of the ANSWER (codes.payer_group_kind: its name refined
by its claim filing indicator, CLP06). Traditional Medicare's CO-109 ("send it to the right plan") names the plan to bill
the way the plan is enrolled, often by its company name with no product word ("ANTHEM TEST", "HUMANA TEST"): the name
rules read that as the company's commercial plan. The plan then answers the claim under another spelling of its company
name and its Medicare Advantage filing indicator (16), and denies it too (CO-96). Its answer's kind is
medicare_advantage, the name's guessed kind is commercial, so the answer never counts: the hold never lifts, and the
patient's $125.00 self-pay credit stays in Work now for good as "refund the patient", the refund the owner's #677 rule
(4 Dec 2026) says is not due once every payer answered "not ours / not covered". Before ea77a20 (c92b11c) the same case
closed as #677 has it (the fixer's own twin, named by a name the rules read as Medicare Advantage, closes:
test_the_named_ma_plan_answering_under_the_companys_name_lets_the_credit_close_as_677).

Control: the plan answering under exactly the name Medicare gave closes the credit on both commits.
Every patient, claim, payer and amount is invented. Both store kinds (tests/test_sweep_fix3.py's world fixture)."""
from __future__ import annotations

import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, ROOT)

from tests.test_rv_check_677_named_plan import TODAY, _answer, _closed_as_677, _credit, _denials, _ema, _why  # noqa: E402
from tests.test_sweep_fix3 import _env, kind, run, world  # noqa: E402,F401


from remitwatch import states  # noqa: E402


@pytest.fixture(autouse=True)
def _hold_on(monkeypatch):
    """Written on 054c869, where the named-payer hold was always on. The owner switched it off on 4 Dec 2026
    (states.NAMED_PAYER_HOLDS); this case matters only once it is switched on again."""
    monkeypatch.setattr(states, "NAMED_PAYER_HOLDS", True)

CASES = [
    # (the plan as Medicare names it, the plan's own 835 name): the name rules read both as the company's commercial name;
    # the plan's answer carries the Medicare Advantage filing indicator (16)
    ("ANTHEM TEST", "ANTHEM TEST HEALTH PLANS"),
    ("HUMANA TEST", "HUMANA TEST CLAIMS"),
]


@pytest.mark.parametrize("named, answered_as", CASES, ids=["anthem", "humana"])
def test_the_named_plan_denied_it_too_under_another_spelling_and_the_credit_closes_as_677(world, tmp_path, named, answered_as):
    store, lg = world
    n = 41 if named.startswith("ANTHEM") else 42
    trace = _answer(store, n=n, names=named)                                   # Medicare: CO-109, bill the named plan
    _answer(store, n=n, sub=2, payer=answered_as, cfi="16", days=50, reason=("CO", "96"))   # the plan: not covered either
    link = _ema(store, lg, tmp_path, n=n, trace=trace)
    run(store, TODAY)
    got = _credit(store, link)
    assert [(r["work_state"], r["state_rule"]) for r in got] == [("done", "credit_settled_by_patient")], (
        f"the plan Medicare named ({named}) answered the claim as {answered_as} (Medicare Advantage, 16) and denied it too; "
        "the credit is still held for a refund the patient is not owed", _why(got), _why(_denials(store)))
    _closed_as_677(store, link)


@pytest.mark.parametrize("named", ["ANTHEM TEST", "HUMANA TEST"], ids=["anthem", "humana"])
def test_control_the_named_plan_answering_under_the_very_name_medicare_gave_closes_the_credit(world, tmp_path, named):
    store, lg = world
    n = 43 if named.startswith("ANTHEM") else 44
    trace = _answer(store, n=n, names=named)
    _answer(store, n=n, sub=2, payer=named, cfi="16", days=50, reason=("CO", "96"))
    link = _ema(store, lg, tmp_path, n=n, trace=trace)
    run(store, TODAY)
    _closed_as_677(store, link)
