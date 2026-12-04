"""Release check of wip/rv-fix, round 2 (F7 after 784739f): a plan an 835 names to bill by its payer id is seen to answer
when it answers the claim under that id, so #677 closes the patient's credit once that plan has denied the claim too.

The integrator's rule: the named payer is the NM1*PR corrected payer, by name or id, different from the payer that
answered; while it has not answered the claim, #677 does not close the credit (states._named_payer_waits). The review found
that an id with no name matched no answer ("An id with no name matches no answer"): traditional Medicare answers a visit
CO-109 and its 835 names the payer to bill by id only (TESTMAPLAN); the plan with that payer id (its 835's payer id
TESTMAPLAN) then answers the claim and denies it too (CO-96), and the credit stayed in Work now, "refund the patient's
$125.00", for good. Named by name, the fixer's own test (test_the_named_plan_denied_it_too_and_the_credit_closes_as_now)
closes it as #677 has it.

Now each 835 row carries the answering payer's own id (states._r835: the claim's or its payment's payer id), and
states._payer_answered counts an answer from the named id as the named payer's, as it counts one from its name: named by
id only, or by name and id with the plan answering under another spelling of its name, the credit closes as #677 has it
once the plan has denied the claim too. A plan named by an id no answer carries is still waited for (control below, and
the fixer's test_a_plan_named_by_its_id_alone_holds_the_credit). Every patient, claim, payer and amount is invented. Both
store kinds.

The owner switched the named-payer hold off on 4 Dec 2026 (states.NAMED_PAYER_HOLDS; tests/test_owner_677_named_plan.py).
The tests here switch it on (the fixture _hold_on) and hold its rules for the day it is switched on."""
from __future__ import annotations

import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from remitwatch import states  # noqa: E402
from tests import ema_fixtures as F  # noqa: E402
from tests.test_rv_check_677_named_plan import (MA_PLAN, TODAY, _answer, _as_before_677, _closed_as_677, _credit,  # noqa: E402
                                                _denials, _ema, _lines, _why, after)
from tests.test_sweep_fix3 import _env, kind, remit, run, world  # noqa: E402,F401

PLAN_ID = "TESTMAPLAN"


@pytest.fixture(autouse=True)
def _hold_on(monkeypatch):
    monkeypatch.setattr(states, "NAMED_PAYER_HOLDS", True)


@pytest.mark.parametrize("named", ["id_only", "name_and_id_other_spelling"])
def test_a_plan_named_by_its_id_that_denied_the_claim_too_lets_the_credit_close_as_677(world, tmp_path, named):
    store, lg = world
    n = 72 if named == "id_only" else 73
    trace = _answer(store, n=n, names=None if named == "id_only" else MA_PLAN)
    store.conn.execute("UPDATE claims SET corrected_payer_id = ? WHERE trace_number = ?", (PLAN_ID, trace))
    store.conn.commit()
    # the plan with that payer id answers the claim (its own submission) and pays nothing either (CO-96)
    answered_as = MA_PLAN if named == "id_only" else "TESTCARE MA PLAN"
    claim = {"pcn": F.claim_id(n, 2), "icn": f"MAPX{n:03d}2", "received": after(35).isoformat(), "cfi": "16",
             "lines": _lines(("CO", "96"))}
    remit(store, trace=f"8894{n:02d}211", paid_on=after(50).isoformat(), payer=answered_as, payer_id=PLAN_ID, claims=[claim])
    link = _ema(store, lg, tmp_path, n=n, trace=trace)
    run(store, TODAY)
    got = _credit(store, link)
    assert [(r["work_state"], r["state_rule"]) for r in got] == [("done", "credit_settled_by_patient")], (
        "the plan the 835 named by its payer id answered and denied the claim, and the credit is still held for a refund",
        _why(got), _why(_denials(store)))
    _closed_as_677(store, link)


def test_control_a_plan_named_by_an_id_no_answer_carries_holds_the_credit(world, tmp_path):
    """Medicare names TESTMAPLAN by id; another plan (its own id and name) answers the claim CO-96. No answer comes from
    the named id or a name of it: the named plan has not answered, and the service is listed as it was before #677."""
    store, lg = world
    trace = _answer(store, n=74)
    store.conn.execute("UPDATE claims SET corrected_payer_id = ? WHERE trace_number = ?", (PLAN_ID, trace))
    store.conn.commit()
    claim = {"pcn": F.claim_id(74, 2), "icn": "MAPX0742", "received": after(35).isoformat(), "cfi": "16",
             "lines": _lines(("CO", "96"))}
    remit(store, trace="889474211", paid_on=after(50).isoformat(), payer="OTHERTEST MEDICARE ADVANTAGE", payer_id="OTHERPLAN",
          claims=[claim])
    link = _ema(store, lg, tmp_path, n=74, trace=trace)
    run(store, TODAY)
    _as_before_677(store, link)
