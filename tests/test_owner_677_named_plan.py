"""The owner's decision of 4 Dec 2026 on #677: a self-pay credit on a service the payers said was another payer's or not
covered closes as settled by the patient also when an answer names another payer to bill (NM1*PR, the corrected priority
payer) that has not answered the claim. A refund takes money from the practice, so the patient's payment is not listed
for a refund while the named plan has not answered.

The hold that would keep such a credit listed is built and switched off (states.NAMED_PAYER_HOLDS);
tests/test_rv_check_677_named_plan.py and the round-2 tests hold its rules switched on. An answer that names a Medicaid
plan still keeps the credit listed (states._names_medicaid): the patient is that plan's member. Every patient, claim, payer
and amount is invented. Both store kinds."""
from __future__ import annotations

import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from remitwatch import states  # noqa: E402
from tests.test_rv_check_677_named_plan import TODAY, _as_before_677, _closed_as_677, _world  # noqa: E402
from tests.test_rv_check_r2_same_company_plan import MEDICAID_PLAN, _same_company_world  # noqa: E402
from tests.test_sweep_fix3 import _env, kind, run, world  # noqa: E402,F401


def test_the_named_payer_hold_is_switched_off():
    assert states.NAMED_PAYER_HOLDS is False


@pytest.mark.parametrize("reason", [("CO", "109"), ("CO", "24")], ids=lambda r: "-".join(r))
def test_a_credit_whose_answer_names_a_plan_that_never_answered_closes_as_677(world, tmp_path, reason):
    """Medicare's answer names a Medicare Advantage plan to bill; that plan never answered; the patient paid $125.00 and
    the rest was taken off their balance. The credit is settled by the patient and Medicare's denial waits under it."""
    store, lg = world
    link = _world(store, lg, tmp_path, n=81, reason=reason, names_plan=True)
    run(store, TODAY)
    rows = store.conn.execute("SELECT corrected_payer_name FROM claims WHERE corrected_payer_name IS NOT NULL").fetchall()
    assert rows, rows                                   # the 835 names a plan to bill
    _closed_as_677(store, link)


def test_a_named_medicaid_plan_still_keeps_the_credit_listed(world, tmp_path):
    """A commercial answer names its own company's Medicaid plan, which never answered: the patient is that plan's member,
    and what a Medicaid member paid stays listed (the owner's Medicaid exclusion)."""
    store, lg = world
    link = _same_company_world(store, lg, tmp_path, n=63, named=MEDICAID_PLAN)
    run(store, TODAY)
    _as_before_677(store, link)
