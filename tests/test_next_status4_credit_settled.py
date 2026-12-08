"""#677 settles the visit's credit as the patient's whether the payer processed the claim (CLP02 1) or denied it whole
(CLP02 4), in tests/test_next_status4_credit_denial.py's world. Invented data only, both store kinds."""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.test_next_status4_credit_denial import TODAY, _biopsy, _world  # noqa: E402
from tests.test_sweep_fix3 import _env, items, kind, run, world  # noqa: E402,F401


@pytest.mark.parametrize("status", ["1", "4"], ids=["processed", "denied_whole"])
def test_the_visits_credit_is_settled_by_the_patient(world, tmp_path, status):
    store, lg = world
    _world(store, lg, tmp_path, n=91, status=status)
    run(store, TODAY)
    rows = items(store)
    assert [r["state_rule"] for r in rows if r["signal"] == "CREDIT_BALANCE"] == ["credit_settled_by_patient"], \
        [(r["signal"], r["state_rule"]) for r in rows]
