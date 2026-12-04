"""Release check of wip/rv-fix, round 2 (F7, c92b11c + ea77a20): a company's commercial plan that answers CO-109 and names
its own Medicare Advantage plan by name AND by the payer id both plans share closes the patient's credit at once.

ea77a20's rule (its commit title, and tests/test_rv_check_r2_same_company_plan.py): "A company's Medicaid or Medicare
Advantage plan is another payer for a patient's credit": the commercial plan's answer is no answer of the company's
Medicare Advantage plan. c92b11c added the id: states._payer_answered returns True as soon as any standing answer of the
bill carries the named payer id, before any name or kind is looked at. Many companies send every line of business under
one EDI payer id (the 835's REF*2U / N1*PR04, stored as the claim's and the payment's payer_id), and the NM1*PR of a CO-109
names the plan to bill with that same id. Then the commercial plan's own CO-109 answer carries the named id, so the named
Medicare Advantage plan counts as having answered although it never did: the patient's $125.00 self-pay credit closes
as settled by the patient ("no refund is due") on the commercial plan's answer alone, which is the round-1 finding
f7-same-company-medicaid-plan-closes-credit for the Medicare Advantage plan, through the id.

Control: the very same answer without the id holds the credit (the fixer's own test, kept here beside it).
Every patient, claim, payer, id and amount is invented. Both store kinds (tests/test_sweep_fix3.py's world fixture)."""
from __future__ import annotations

import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, ROOT)

from tests import ema_fixtures as F  # noqa: E402
from tests.test_rv_check_677_named_plan import (TODAY, P, _as_before_677, _credit, _denials, _ema, _lines, _why,  # noqa: E402
                                                after)
from tests.test_sweep_fix3 import _env, kind, remit, run, world  # noqa: E402,F401


from remitwatch import states  # noqa: E402


@pytest.fixture(autouse=True)
def _hold_on(monkeypatch):
    """Written on 054c869, where the named-payer hold was always on. The owner switched it off on 4 Dec 2026
    (states.NAMED_PAYER_HOLDS); this case matters only once it is switched on again."""
    monkeypatch.setattr(states, "NAMED_PAYER_HOLDS", True)

ANSWERING = "ANTHEM TEST"                       # Anthem / BCBS, commercial (claim filing indicator 12)
MA_PLAN = "ANTHEM TEST MEDICARE ADVANTAGE"      # Anthem Medicare Advantage: the same company's other plan
SHARED_ID = "TESTBCID"                          # the one payer id the company uses for both plans


def _commercial_names_its_ma_plan(store, *, n, with_id):
    claim = {"pcn": F.claim_id(n, 1), "icn": f"BCX{n:03d}", "received": after(5).isoformat(), "cfi": "12",
             "lines": _lines(("CO", "109")), "corrected_payer": MA_PLAN}
    trace = f"8893{n:02d}101"
    remit(store, trace=trace, paid_on=after(20).isoformat(), payer=ANSWERING, payer_id=SHARED_ID, claims=[claim])
    if with_id:
        store.conn.execute("UPDATE claims SET corrected_payer_id = ? WHERE trace_number = ?", (SHARED_ID, trace))
        store.conn.commit()
    return trace


@pytest.mark.parametrize("with_id", [True, False], ids=["named_with_shared_id", "control_named_by_name_only"])
def test_the_commercial_plans_own_answer_is_no_answer_of_the_ma_plan_it_names(world, tmp_path, with_id):
    store, lg = world
    n = 46 if with_id else 47
    trace = _commercial_names_its_ma_plan(store, n=n, with_id=with_id)
    link = _ema(store, lg, tmp_path, n=n, trace=trace, payer=P["bcbs"])
    run(store, TODAY)
    got = _credit(store, link)
    assert not [r for r in got if r["state_rule"] == "credit_settled_by_patient"], (
        "closed as settled by the patient on the commercial plan's own CO-109, which names the company's Medicare "
        "Advantage plan by the payer id both plans share; that plan never answered", _why(got), _why(_denials(store)))
    _as_before_677(store, link)
