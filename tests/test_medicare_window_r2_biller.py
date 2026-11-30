"""
The second review of the Medicare rule, lens "the biller's drawer": what story.explain (the verdict and the next step) and
routes.card say for a traditional Medicare item the rule now keeps open, and whether each sentence leads a biller to the
right action. Each test fails on 46e60b2 for the reason its docstring gives.

Every patient, claim, payer and amount is invented (the builders of tests/test_states.py, tests/test_medicare_window.py and
tests/test_medicare_window_review.py).
"""
from __future__ import annotations

import pytest

from remitwatch import story
from tests import ema_fixtures as F
from tests.test_medicare_window import MEDICARE, medicaid_answer, medicare_denial
from tests.test_medicare_window_review import _save_states, explain
from tests.test_scoreboard_year import store  # noqa: F401  (the file store and the compact image)
from tests.test_states import _env, ln, remit  # noqa: F401  (_env: the readers' settings for every test)

KY_MEDICAID = "KENTUCKY MEDICAID TEST"      # Medicaid KY (fee-for-service): no appeal of an ordinary claim denial (907 KAR 1:671)


# ----------------------------------------------------------------------- the other payer's window, by what it is for
@pytest.mark.parametrize("phase", ["redetermination", "reopening"])
def test_kentucky_medicaids_window_is_never_called_a_window_to_dispute(store, phase):
    """Medicare KY denied the line and sent the claim on to Kentucky Medicaid itself (MA07, the carrier named on its
    remittance); Kentucky Medicaid denied the crossover CO-208 on Apr 3, 2026. Kentucky Medicaid takes no appeal of an
    ordinary claim denial: its window (to Mar 2, 2027, 12 months from the date of service, 907 KAR 1:673) is for a
    corrected or new claim, as the state's own answer_window says ('the window to send Medicaid KY a corrected claim').
    The drawer must never send the biller to dispute it: on Apr 20 (CO-96, Medicare's redetermination open) the verdict
    says "Medicaid KY's answer can be disputed until Mar 2, 2027"; on Aug 5 (CO-50, only Medicare's reopening left) the
    next step says "work Medicaid KY's answer ...: its window to dispute it is open until Mar 2, 2027", under a deadline
    whose basis says a corrected or new claim."""
    if phase == "redetermination":
        medicare_denial(store, crossover="KENTUCKY MEDICAID")
        today = "2026-04-20"
    else:
        medicare_denial(store, reason=("CO", "50"), signal="DENIED_MEDICAL_NECESSITY", crossover="KENTUCKY MEDICAID")
        today = "2026-08-05"
    medicaid_answer(store, payer=KY_MEDICAID, reason=("CO", "208"))
    out = explain(store, today)
    st = out["state"]
    assert st["rule"] == "medicare_open", st["state_basis"]
    aw = st["answer_window"]
    assert aw["date"] == "2027-03-02" and "corrected claim" in aw["what"], aw
    said = out["verdict"]["sentence"] if phase == "redetermination" else out["next_step"]["action"]
    assert "Medicaid KY" in said and "Mar 2, 2027" in said, said         # Kentucky Medicaid's window is named ...
    assert "disput" not in said, said                                     # ... as what it is: never a dispute


# ----------------------------------------------------------------------- the other payer's open window, named
def test_the_other_payers_open_window_is_named_while_a_reopening_follows(store):
    """CO-50 (Medicare's reopening follows its redetermination); Medicare's crossover reached Indiana Medicaid, which denied it
    CO-208 on Apr 3, 2026: its window to dispute that answer runs to Jun 2. On Apr 20 both windows are open. The design (rule
    point 2) and docs/OPERATIONS.md name the other payer's window while it is open, as a CO-96 item's words do; a CO-50
    item's words drop it (states._fit keeps the crossover's words and cuts the other payer's window first), and nothing else
    in the drawer names Jun 2 (the next step is Medicare's appeal, dated Jul 31), so Medicaid's 60 days pass unseen."""
    medicare_denial(store, reason=("CO", "50"), signal="DENIED_MEDICAL_NECESSITY")
    medicaid_answer(store)
    out = explain(store, "2026-04-20")
    st = out["state"]
    assert st["rule"] == "medicare_open" and st["answer_window"]["date"] == "2026-06-02", st["state_basis"]
    assert "Jun 2, 2026" in st["state_basis"], st["state_basis"]
    assert "Jun 2, 2026" in out["verdict"]["sentence"], out["verdict"]["sentence"]


# ----------------------------------------------------------------------- the words of the phase the item is in
@pytest.mark.parametrize("where", ["store", "dashboard_copy"])
def test_the_verdict_never_says_medicares_appeal_window_is_open_after_it_closed(store, tmp_path, where):
    """The last analysis ran on May 20, 2026: CO-50 crossed over to Indiana Medicaid, Medicare's redetermination open until
    Jul 31, then its reopening until Mar 28, 2027. The run stored that phase's words. On Aug 5, with no analysis since (on
    Vercel a run starts only on a press; on a server only when data changed), the live rule is still medicare_open, so the
    drawer shows the stored words as current: "Medicare's denial still stands: its window to appeal is open until Jul 31,
    2026", right above a next step that says "Its own deadline passed on Jul 31, 2026"."""
    medicare_denial(store, reason=("CO", "50"), signal="DENIED_MEDICAL_NECESSITY")
    medicaid_answer(store)
    _save_states(store, "2026-05-20")
    conn, copy = store.conn, None
    if where == "dashboard_copy":
        from tests.test_story import dashboard_copy
        copy = dashboard_copy(store, tmp_path)
        conn = copy.conn
    try:
        out = story.explain(conn, "F1", ledger=None, today="2026-08-05")
        assert out["state"]["rule"] == "medicare_open", out["state"]["state_basis"]
        assert "Its own deadline passed on Jul 31, 2026" in out["next_step"]["action"], out["next_step"]["action"]
        assert "open until Jul 31, 2026" not in out["verdict"]["sentence"], out["verdict"]["sentence"]
    finally:
        if copy is not None:
            copy.close()


# ----------------------------------------------------------------------- whose claim Medicare's own answer answered
@pytest.mark.parametrize("case", ["reversed_before", "denied_again_after"])
def test_medicares_own_answer_is_never_said_to_answer_its_crossover(store, case):
    """Medicare's crossover (MA07) reached Indiana Medicaid, which denied it CO-208 on Apr 3. Then Medicare answered the claim
    itself: it reversed its denial on Apr 1 (the first review's sr-3 case), or denied it again on May 1. The step works
    Medicare's own answer (sr-3), yet calls it Medicare's answer to "the claim Medicare sent on (a crossover)", a claim only
    Medicaid received, and goes on "Upheld after an appeal: take it to the next level": nobody appealed, and Medicare's May
    1 answer takes a redetermination by Sep 3 (the date the step shows), not a second level."""
    medicare_denial(store, reason=("CO", "50"), signal="DENIED_MEDICAL_NECESSITY")
    if case == "reversed_before":
        remit(store, trace="T9", paid_on="2026-04-01", payer=MEDICARE, claims=[
            {"pcn": F.claim_id(1), "status": "22", "cfi": "MB", "received": "2026-03-05",
             "lines": [ln("99213", -150, 0, [("CO", "50", -150)], lcn="1")]}])
        medicaid_answer(store)
    else:
        medicaid_answer(store)
        remit(store, trace="T9", paid_on="2026-05-01", payer=MEDICARE, claims=[
            {"pcn": F.claim_id(1), "status": "1", "cfi": "MB", "received": "2026-03-05",
             "lines": [ln("99213", 150, 0, [("CO", "50", 150)], lcn="1")]}])
    out = explain(store, "2026-06-15")
    st, ns = out["state"], out["next_step"]
    assert st["rule"] == "work_answered" and st["answered"]["group"] == "Medicare KY (CGS J15)", st["state_basis"]
    assert ns["action"].startswith("Medicare KY (CGS J15)"), ns["action"]
    assert "the claim Medicare sent on" not in ns["action"], ns["action"]
