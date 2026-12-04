"""Release check of wip/rv-fix, round 2 (F7 after 784739f): a commercial answer that names its own company's Medicaid or
Medicare Advantage plan to bill is no answer of that plan, so #677 does not close the patient's credit while that plan
has not answered.

The review found that states._payer_answered treated the named payer as answered when any standing answer of the bill
came from the same company (settled.same_company: detect.payer_company keys a group by its first word, so 'Anthem / BCBS
Medicaid' and 'Anthem / BCBS' are one company). The commercial plan (ANTHEM TEST, group Anthem / BCBS) answers a visit
CO-109 and its 835 names ANTHEM TEST MEDICAID (group Anthem / BCBS Medicaid, kind medicaid) as the payer to bill; that
Medicaid plan never answered, the patient paid $125.00 out of pocket, and the credit was closed as settled by the patient
("no refund is due"). The 835 says the patient's coverage is a Medicaid plan: what a Medicaid plan's member paid is a
refund question (the integrator's rule and states._patient_paid_may_settle's), and the plan may still owe the service.
The same closure came for the company's Medicare Advantage plan, which the fixer had pinned as intended.

Now a company's other plan is another payer: an answer counts as the named plan's when it comes from that plan's own
name or id, or from the same company and the same kind of plan (commercial, Medicare Advantage, Medicaid: the kind
codes.payer_group_kind gives, the claim filing indicator included). And an answer that names a Medicaid plan to bill
never closes the credit (states._names_medicaid), even with the named-payer hold switched off. So both credits stay
listed as before #677 (the credit in Work now for a refund, the denial waiting under it); once the named Medicare
Advantage plan answers under the company's name with its Medicare Advantage filing indicator and denies the claim too,
the credit closes as #677 has it. Every patient, claim, payer and amount is invented. Both store kinds.

The owner switched the named-payer hold off on 4 Dec 2026 (states.NAMED_PAYER_HOLDS; tests/test_owner_677_named_plan.py).
The tests here switch it on (the fixture _hold_on) and hold its rules for the day it is switched on. The Medicaid test
below switches it off again: a named Medicaid plan keeps the credit listed either way."""
from __future__ import annotations

import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from remitwatch import states  # noqa: E402
from tests.test_rv_check_677_named_plan import (TODAY, P, _answer, _as_before_677, _closed_as_677, _credit,  # noqa: E402
                                                _denials, _ema, _why)
from tests.test_sweep_fix3 import _env, kind, run, world  # noqa: E402,F401

ANSWERING = "ANTHEM TEST"                       # Anthem / BCBS, commercial
MEDICAID_PLAN = "ANTHEM TEST MEDICAID"          # Anthem / BCBS Medicaid, kind medicaid: the same company by its first word
MA_PLAN = "ANTHEM TEST MEDICARE ADVANTAGE"      # Anthem Medicare Advantage


@pytest.fixture(autouse=True)
def _hold_on(monkeypatch):
    monkeypatch.setattr(states, "NAMED_PAYER_HOLDS", True)


def _same_company_world(store, lg, tmp_path, *, n, named):
    trace = _answer(store, n=n, payer=ANSWERING, cfi="12", names=named, reason=("CO", "109"))
    return _ema(store, lg, tmp_path, n=n, trace=trace, payer=P["bcbs"])


def test_a_credit_stays_listed_while_the_medicaid_plan_a_commercial_answer_names_has_not_answered(world, tmp_path):
    store, lg = world
    link = _same_company_world(store, lg, tmp_path, n=61, named=MEDICAID_PLAN)
    run(store, TODAY)
    got = _credit(store, link)
    assert not [r for r in got if r["state_rule"] == "credit_settled_by_patient"], (
        "closed as settled by the patient although the 835 names a Medicaid plan to bill that never answered",
        _why(got), _why(_denials(store)))
    _as_before_677(store, link)


def test_a_credit_stays_listed_while_the_ma_plan_a_commercial_answer_names_has_not_answered(world, tmp_path):
    store, lg = world
    link = _same_company_world(store, lg, tmp_path, n=62, named=MA_PLAN)
    run(store, TODAY)
    got = _credit(store, link)
    assert not [r for r in got if r["state_rule"] == "credit_settled_by_patient"], (
        "closed as settled by the patient although the 835 names the company's Medicare Advantage plan, which never answered",
        _why(got), _why(_denials(store)))
    _as_before_677(store, link)


def test_a_named_medicaid_plan_keeps_the_credit_listed_with_the_hold_switched_off(world, tmp_path, monkeypatch):
    """NAMED_PAYER_HOLDS off (the owner's decision of 4 Dec 2026): a credit closes on the payers' answers whatever payer they name, but
    never when they name a Medicaid plan: the patient is that plan's member, and what such a member paid is a refund
    question."""
    monkeypatch.setattr(states, "NAMED_PAYER_HOLDS", False)
    store, lg = world
    link = _same_company_world(store, lg, tmp_path, n=63, named=MEDICAID_PLAN)
    run(store, TODAY)
    _as_before_677(store, link)


def test_the_named_ma_plan_answering_under_the_companys_name_lets_the_credit_close_as_677(world, tmp_path):
    """Control: the company's Medicare Advantage plan answers the claim (its own submission) under the company's name with
    the Medicare Advantage filing indicator (16) and pays nothing either (CO-96). That is the named plan's answer, by its
    company and kind of plan: nothing is left for anyone to bill, and the credit closes as #677 has it."""
    store, lg = world
    trace = _answer(store, n=64, payer=ANSWERING, cfi="12", names=MA_PLAN, reason=("CO", "109"))
    _answer(store, n=64, sub=2, payer=ANSWERING, cfi="16", days=50, reason=("CO", "96"))
    link = _ema(store, lg, tmp_path, n=64, trace=trace, payer=P["bcbs"])
    run(store, TODAY)
    _closed_as_677(store, link)
