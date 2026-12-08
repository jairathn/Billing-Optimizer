"""An answer names a Medicaid plan by its brand (codes.names_medicaid_plan, codes.MEDICAID_BRANDS) whatever the spacing
between the brand's words, and a Blue plan's commercial product named with Healthy Blue is no Medicaid plan. Invented
names only."""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch.codes import names_medicaid_plan  # noqa: E402


@pytest.mark.parametrize("name", ["NORTHWIND HEALTHY BLUE LIVING HMO", "NORTHWIND BLUE HEALTHY BLUE OUTCOMES PPO"])
def test_a_blue_plans_commercial_product_named_healthy_blue_is_not_a_medicaid_plan(name):
    """'Healthy Blue' is a Blue plan's Medicaid brand in some states, and in others the name of a Blue plan's commercial HMO
    or PPO products ('Healthy Blue Living', 'Healthy Blue Outcomes'). The brand list matches the two words anywhere, so a
    commercial member named on the 835 under such a product reads as a Medicaid member (the credit kept listed as a refund
    question, a PR-288 never billed)."""
    assert names_medicaid_plan(name) is False


@pytest.mark.parametrize("name", ["AETNA BETTER  HEALTH OF TEST", "UNITEDHEALTHCARE COMMUNITY  PLAN OF TEST",
                                  "HUMANA HEALTHY\tHORIZONS IN TEST"])
def test_a_medicaid_brand_with_a_second_space_between_its_words_is_still_a_medicaid_plan(name):
    """A payer name with two spaces (or a tab) between the brand's words is the same brand: the payer name rules read
    names by their words (states._own_words), and 'matched as whole words' should not depend on the spacing."""
    assert names_medicaid_plan(name) is True
