"""Found while fixing C-1 (#702), not fixed there: C-1's case under a credit the patient settled (#677).

The C-1 fix (tests/test_c1_credit_holds_all.py) lets an item wait under a LISTED credit only when the credit holds all of its
money. The F pass's other branch is left as it was: a denial whose every reason is one of NOT_OURS_OR_NOT_COVERED waits
under a credit the patient settled (credit_settled_by_patient) on any one of its services.

Medicare denies the claim whole (CLP02 4): the visit CO-109 (another payer covers it) and a biopsy CO-109 or CO-96 (not
covered). The patient paid $125.00 for the visit, so #677 settles the visit's credit as the patient's (switches as
shipped). The whole claim's item then waits under that settled credit, although the credit holds the visit's line only.
The biopsy ($150.00, never paid by anyone) is on no list. When the payer processed the claim (CLP02 1) the biopsy's own
item is in Work now ("Not paid and nobody has worked it").

The owner's #677 words are "a denial on that service waits under the credit". Two listed_once tests hold the branch as it is
(tests/test_rv_check_677_named_plan.py: own_co109 and co109_beside list a biopsy beside a visit-only settled credit and
expect the denial to wait), so changing it is a decision for the owner, not part of C-1.

On wip/fix-c1: 4 fail (denied whole) and 4 pass (processed). Every patient, claim, payer and amount here is invented. Both
store kinds."""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))

from tests.test_c1_credit_holds_all import _world  # noqa: E402
from tests.test_next_status4_credit_denial import TODAY, _biopsy  # noqa: E402
from tests.test_sweep_fix3 import _env, brief, items, kind, run, world  # noqa: E402,F401


@pytest.mark.parametrize("reason", ["109", "96"], ids=["biopsy_co109", "biopsy_co96"])
@pytest.mark.parametrize("status", ["1", "4"], ids=["processed", "denied_whole"])
def test_the_biopsys_denial_is_in_work_now_beside_the_visits_settled_credit(world, tmp_path, status, reason):
    store, lg = world
    _world(store, lg, tmp_path, n=64, status=status, visit_reason="109", biopsy_reason=reason)
    run(store, TODAY)
    rows = items(store)
    credit = [(r["work_state"], r["state_rule"]) for r in rows if r["signal"] == "CREDIT_BALANCE"]
    assert credit == [("done", "credit_settled_by_patient")], brief(rows)
    got = _biopsy(store)
    assert got and [r["work_state"] for r in got] == ["work_now"], (
        "the biopsy's denial ($150.00) is on no list: the item that carries it waits under the visit's settled credit",
        brief(got), [r["state_basis"] for r in got])
