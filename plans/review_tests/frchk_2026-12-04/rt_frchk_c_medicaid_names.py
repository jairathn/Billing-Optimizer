"""Lens C (2): what codes.names_medicaid_plan reads in a plan's name, and what each read decides for the patient's credit.

7324fe5 collapses the spacing between a brand's words (two spaces, a tab, a no-break space) and reads Healthy Blue Living and
Healthy Blue Outcomes (a Blue plan's commercial HMO and PPO products) as no Medicaid plan. Punctuation is not collapsed:
  - 'HEALTHY BLUE-LIVING', 'HEALTHY BLUE/LIVING' (the commercial product with a hyphen or a slash) still read as Medicaid;
  - 'AETNA BETTER-HEALTH', 'HUMANA HEALTHY-HORIZONS' (the Medicaid brand with a hyphen) are not read as Medicaid;
and the Kentucky Medicaid plan the list names as PASSPORT HEALTH PLAN is read only under that name, not as 'Passport by
Molina Healthcare' (the name it has carried since Molina took it over, as far as this check knows; not verified here).

What each read decides, with states.NAMED_PAYER_HOLDS off (the owner's decision of 4 Dec 2026): a commercial plan answers
the visit CO-109 (not our member) naming the plan to bill, and the patient paid $125.00 of the visit. A plan read as
Medicaid keeps the patient's credit listed (what a Medicaid member paid is a refund question); a plan read as not Medicaid
closes the credit as settled by the patient ('no refund is due').

Every patient, claim, payer and amount here is invented. Both store kinds (tests/test_sweep_fix3.py's world fixture)."""
from __future__ import annotations

import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from remitwatch.codes import names_medicaid_plan  # noqa: E402
from tests.test_next_medicaid_plan_named_by_brand import _world  # noqa: E402
from tests.test_rv_check_677_named_plan import TODAY, _credit, _denials, _why  # noqa: E402
from tests.test_sweep_fix3 import _env, kind, run, world  # noqa: E402,F401

COMMERCIAL = [   # a Blue plan's commercial product: no Medicaid plan
    "NORTHWIND HEALTHY BLUE LIVING HMO", "NORTHWIND HEALTHY BLUE-LIVING HMO", "NORTHWIND HEALTHY BLUE/LIVING HMO",
    "NORTHWIND HEALTHY BLUE - OUTCOMES PPO",
]
MEDICAID = [     # a Medicaid plan named by its brand
    "AETNA BETTER HEALTH OF TEST", "AETNA BETTER-HEALTH OF TEST", "HUMANA HEALTHY-HORIZONS IN TEST",
    "UNITEDHEALTHCARE COMMUNITY-PLAN OF TEST", "PASSPORT BY MOLINA HEALTHCARE OF TEST",
]


@pytest.mark.parametrize("name", COMMERCIAL)
def test_a_blue_plans_commercial_product_is_no_medicaid_plan_whatever_its_punctuation(name):
    assert names_medicaid_plan(name) is False


@pytest.mark.parametrize("name", MEDICAID)
def test_a_medicaid_brand_is_a_medicaid_plan_whatever_its_punctuation(name):
    assert names_medicaid_plan(name) is True


@pytest.mark.parametrize("named", COMMERCIAL + MEDICAID)
def test_what_the_read_decides_for_the_patients_credit(world, tmp_path, named):
    """AETNA TEST (a commercial plan, filing indicator CI) answers the visit CO-109 and names `named` as the payer to bill;
    the patient paid $125.00. A commercial plan named: the credit closes as settled by the patient (#677). A Medicaid plan
    named: the credit stays listed as a refund question."""
    store, lg = world
    n = 40 + (COMMERCIAL + MEDICAID).index(named)
    link = _world(store, lg, tmp_path, n=n, answering="AETNA TEST", named=named)
    run(store, TODAY)
    got = _credit(store, link)
    rules = [r["state_rule"] for r in got]
    assert got, ("no credit item", _why(_denials(store)))
    if named in COMMERCIAL:
        assert rules == ["credit_settled_by_patient"], (
            f"{named} is a commercial product: the patient's payment settles the visit (#677), yet the credit is kept "
            "listed as a Medicaid member's refund question", _why(got))
    else:
        assert "credit_settled_by_patient" not in rules, (
            f"{named} is a Medicaid plan: what its member paid is a refund question, yet the credit closed as settled by "
            "the patient ('no refund is due')", _why(got))
