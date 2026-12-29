"""
The second review of the Medicare rule, the fixes break-and-restore and the private copy found untested or wrong, each
with its own test (the reviewers' tests are tests/test_medicare_window_r2_*.py and r2v_*.py).

- While traditional Medicare's own window is the one to act by (medicare_open), it is the item's saved last day, even when
  the other payer's window runs years later: the Work page's due date, at risk and the deadline alerts show Medicare's day.
- Medicare's crossover is nobody's work: a decision not to appeal made before it stands; the owner's skin substitute policy
  still takes a crossover item; the days an earlier run kept for a crossover are taken out; no "upheld after an appeal".
- The archive's likely payment keeps the old rule when the practice billed the other payer itself.
- A commercial denial billed to Kentucky Medicaid, which takes no appeal: its expired words name the corrected claim's window.

Every patient, claim, payer and amount is invented (the builders of tests/test_states.py, tests/test_medicare_window.py,
tests/test_medicare_window_review.py and tests/test_skin_subs.py).
"""
from __future__ import annotations

import datetime as dt
import json

from remitwatch import results, states, story
from remitwatch.detect import Detector, merge_work_days
from tests import ema_fixtures as F
from tests.test_medicare_window import (MBASIS, MCARE, MEDICAID, MEDICARE, OWN, PAY, REOPEN, medicaid_answer, medicare_denial,
                                        state)
from tests.test_medicare_window_review import ar_note, explain, on_bulk_list
from tests.test_scoreboard_year import store  # noqa: F401  (the file store and the compact image)
from tests.test_states import _env, denied, item, ledger, line_key, ln, remit  # noqa: F401

D = dt.date
LIKELY = {"rule": "same_payer_paid_before", "reclass": "paid_before", "label": "Already paid by this payer, denied again",
          "hint": "Already paid by the payer on 2026-03-10 ($72.00); this is a later denial of the same line.", "state_hint": "done",
          "strength": "likely", "proof": [{"date": "2026-03-10", "source": "835", "kind": "payment", "text": "paid $72.00",
                                           "decisive": True}]}


def _detect(s, today, run_id):
    Detector(s, run_id=run_id, today=today).run()
    return store_row(s)


def store_row(s):
    return s.conn.execute("SELECT finding_id, work_state, state_rule, closes_on, work_days FROM findings "
                          "WHERE payer_kind='medicare' AND category='denial'").fetchone()


# ----------------------------------------------------------------------------- Medicare's own day is the last day while open
def test_while_medicares_window_is_open_its_day_is_the_saved_last_day_never_the_other_payers_later_one(store, monkeypatch, tmp_path):
    """The private copy's class: CO-50 crossed over to a supplement (MA18 and the carrier) that answered OA-23 Apr 3, 2026,
    its window two years on. Mar 20, 2027: only Medicare's reopening is left, to Mar 28 (8 days). The item is medicare_open
    and the day detection saves is Mar 28, 2027, so Results counts it at risk now, not in 2028."""
    monkeypatch.setenv("REMITWATCH_TZ", "America/New_York")
    monkeypatch.setenv("REMITWATCH_TMP", str(tmp_path))
    for i in range(25):     # Medicare's usual rate for 99213, so the item carries its dollars
        remit(store, trace=f"P{i:03d}", paid_on="2026-03-20", payer=MEDICARE, claims=[
            {"pcn": F.claim_id(100 + i), "cfi": "MB", "received": "2026-03-01",
             "lines": [ln("99213", 150, 72, [("CO", "45", 60), ("PR", "2", 18)], lcn="1", allowed=90)]}])
    medicare_denial(store, reason=("CO", "50"), signal="DENIED_MEDICAL_NECESSITY", crossover="BLUE CROSS TEST", rmk=("MA18",))
    medicaid_answer(store, payer="BLUE CROSS TEST", cfi="12", reason=("OA", "23"), status="4")
    store.conn.execute("DELETE FROM findings")
    store.conn.commit()
    today = "2027-03-20"
    fid, ws, rule, closes, _wd = _detect(store, today, "m1")
    f = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id=?", (fid,)).fetchone())
    live = states.state_of(store.conn, f, today=today)
    assert (ws, rule) == ("work_now", "medicare_open"), (ws, rule)
    assert (live.get("answer_window") or {}).get("date", "") > REOPEN, live.get("answer_window")    # the supplement's runs later
    assert closes == REOPEN, closes
    assert fid in dict(results.list_entries(store.conn, "at_risk", today)), closes


# ----------------------------------------------------------------------------- a decision before the crossover stands
def test_a_decision_not_to_appeal_before_medicares_crossover_reached_medicaid_stands(store, ledger, tmp_path):
    """EMA's billing note of Mar 29 records the decision not to appeal; Medicare's crossover reached Medicaid Mar 31 and
    Medicaid denied it Apr 3. The crossover is nobody's work, so it never reopens the decision."""
    medicare_denial(store)
    ar_note(store, ledger, tmp_path, "03/29 reviewed with the provider, decided not to appeal", D(2026, 4, 28))
    medicaid_answer(store)
    st = state(store, "2026-06-15")
    assert (st["rule"], st["appeal_block"]) == ("decided_no_appeal", "decided"), (st["rule"], st["state_basis"])


# ----------------------------------------------------------------------------- the skin policy and the crossover
def test_the_owners_skin_substitute_policy_still_takes_an_item_only_medicares_crossover_touched(store):
    """The owner's skin substitute policy (on since Mar 1 here) takes a skin substitute line nobody worked. Medicare's
    crossover of it to Medicaid is Medicare's own act, nobody's work: the policy still takes it."""
    from remitwatch import actions
    assert actions.apply(store.conn, {"kind": "skin_policy", "on": True, "actor": states.SKIN_BY, "at": "2026-03-01T15:00:00+00:00"})
    store.conn.commit()
    tk = remit(store, trace=F.check_no(1), paid_on=PAY, payer=MEDICARE, claims=[
        {"pcn": F.claim_id(1), "cfi": "MB", "received": "2026-03-05", "crossover": "INDIANA MEDICAID",
         "lines": [ln("Q4186", 3000, 0, [("CO", "50", 3000)], lcn="1", rmk=("MA07",))]}])
    item(store, signal="DENIED_MEDICAL_NECESSITY", carc="50", rarc="MA07", procedure_code="Q4186", billed_code="Q4186",
         charge_cents=300000, shortfall_cents=300000, expected_cents=300000, payer_name=MEDICARE, payer_group=MCARE,
         payer_kind="medicare", payment_date=PAY, appeal_deadline=OWN, deadline_basis=MBASIS, line_key=line_key(store, tk),
         claim_key=f"{tk}-0", transaction_key=tk)
    remit(store, trace="T2", paid_on="2026-04-03", payer=MEDICAID, claims=[
        {"pcn": F.claim_id(1), "status": "4", "cfi": "MC", "received": "2026-03-31",
         "lines": [ln("Q4186", 3000, 0, [("CO", "208", 3000)], lcn="1")]}])
    st = state(store, "2026-06-15")
    assert st["rule"] == states.SKIN_RULE, (st["rule"], st["state_basis"])


# ----------------------------------------------------------------------------- the archive's likely payment and a rebill
def test_the_archives_likely_payment_keeps_the_old_rule_when_the_practice_billed_medicaid_itself(store):
    """The archive found a payment the line probably had; the practice then billed Medicaid (a later submission), which
    denied it. The likely payment is checked, never appealed: the Medicare rule never reopens it for an appeal."""
    medicare_denial(store, reason=("CO", "50"), signal="DENIED_MEDICAL_NECESSITY", crossover=None, rmk=())
    store.conn.execute("UPDATE findings SET evidence=?, hint=? WHERE finding_id='F1'", (json.dumps({"archive_rule": LIKELY}), LIKELY["hint"]))
    store.conn.commit()
    medicaid_answer(store, pcn=F.claim_id(1, sub=2), status="1", received="2026-04-20", paid_on="2026-04-24", reason=("CO", "16"))
    today = "2026-06-15"
    st = state(store, today)
    nxt = story.next_step(store.conn, "F1", ledger=None, today=today)
    assert st["rule"] != "medicare_open", st["state_basis"]
    assert not nxt["appeal_ok"] and not on_bulk_list(store, st, today), (st["rule"], st["appeal_block"])


# ----------------------------------------------------------------------------- Kentucky Medicaid's window, in C60's words
def test_a_rebill_kentucky_medicaid_answered_closes_on_its_corrected_claim_window_never_a_dispute(store):
    """Not Medicare: Blue Cross denied CO-27 (coverage ended); the practice billed Kentucky Medicaid, which takes no appeal of
    a claim denial and answered CO-16. Once its corrected claim's window (12 months from the date of service) has closed,
    the item expires with words that name that window, never a window to dispute."""
    tk = denied(store, reason=("CO", "27"), paid_on="2026-03-28", received="2026-03-05")
    item(store, signal="DENIED_OTHER", carc="27", payment_date="2026-03-28", appeal_deadline="2026-09-24",
         deadline_basis="the payer's window", line_key=line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk)
    remit(store, trace="T2", paid_on="2026-04-15", payer="KENTUCKY MEDICAID TEST", claims=[
        {"pcn": F.claim_id(1, sub=2), "status": "1", "cfi": "MC", "received": "2026-04-10",
         "lines": [ln("99213", 150, 0, [("CO", "16", 150)], lcn="1")]}])
    f = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    mid = states.state_of(store.conn, f, today="2026-05-01")
    closes = (mid.get("answer_window") or {}).get("date")
    assert mid["rule"] == "work_answered" and "corrected claim" in (mid.get("answer_window") or {}).get("what", ""), mid.get("answer_window")
    late = states.state_of(store.conn, f, today=states._add(closes, 5))
    assert late["work_state"] == "expired", late["state_basis"]
    assert "corrected claim" in late["state_basis"] and "disput" not in late["state_basis"], late["state_basis"]


# ----------------------------------------------------------------------------- the crossover's days are taken out
def test_a_day_an_earlier_run_kept_for_a_crossover_is_taken_out_and_real_work_is_kept():
    kept = '["2026-03-31","2026-05-01"]'
    assert merge_work_days(kept, ["2026-05-01"], ["2026-03-31"]) == '["2026-05-01"]'
    assert merge_work_days('["2026-03-31"]', ["2026-03-31"], ["2026-03-31"]) == '["2026-03-31"]'     # this run's own work stays
    assert merge_work_days(kept, [], None) == kept


def test_the_next_run_takes_a_crossover_day_out_of_the_days_an_earlier_run_kept(store):
    """An earlier release read Medicare's crossover (received Mar 31) as a bill sent again and kept Mar 31 as a worked day.
    The next run takes it out: the scoreboard's Worked column never counts a crossover."""
    medicare_denial(store)
    medicaid_answer(store)
    store.conn.execute("DELETE FROM findings")
    store.conn.commit()
    fid = _detect(store, "2026-06-15", "x1")[0]
    store.conn.execute("UPDATE findings SET work_days='[\"2026-03-31\"]' WHERE finding_id=?", (fid,))
    store.conn.commit()
    raw = _detect(store, "2026-06-16", "x2")[4]
    assert "2026-03-31" not in json.loads(raw or "[]"), raw


# ----------------------------------------------------------------------------- no "upheld after an appeal" for a crossover
def test_the_step_for_an_answer_to_medicares_crossover_never_speaks_of_an_appeal_nobody_sent(store):
    """After Medicare's windows (CO-96, Jul 31), the item works Medicaid's answer to Medicare's crossover (received Jul 15,
    denied Jul 20). Nobody appealed: the steps never say "Upheld after an appeal"."""
    medicare_denial(store)
    medicaid_answer(store, received="2026-07-15", paid_on="2026-07-20")
    out = explain(store, "2026-08-05")
    assert out["state"]["rule"] == "work_answered", out["state"]["state_basis"]
    steps = " ".join(out["next_step"]["steps"])
    assert "Upheld after an appeal" not in steps and "Nobody appealed or sent this claim" in steps, steps
    # the first line, all that a list shows, names what to do too (29 Dec 2026: it ended "work that answer")
    said = out["next_step"]["action"]
    assert "work that answer" not in said and (" to reconsider it, or send " in said or " a corrected claim with what the answer asks for." in said), said


# ----------------------------------------------------------------------------- the likely payment comes first after a crossover
def test_a_likely_payment_is_checked_first_when_the_only_work_is_medicares_crossover(store):
    """The archive found a payment the line probably had; Medicare then sent the claim on to Medicaid itself, which denied it.
    The crossover is nobody's work, so the item is what it was before it: check first, never an appeal."""
    medicare_denial(store, reason=("CO", "50"), signal="DENIED_MEDICAL_NECESSITY")
    store.conn.execute("UPDATE findings SET evidence=?, hint=? WHERE finding_id='F1'", (json.dumps({"archive_rule": LIKELY}), LIKELY["hint"]))
    store.conn.commit()
    medicaid_answer(store)
    st = state(store, "2026-06-15")
    assert (st["rule"], st["appeal_block"]) == ("check_first", "likely_paid"), (st["rule"], st["state_basis"])


# ----------------------------------------------------------------------------- the other payer's own claim number, named
def test_the_step_for_another_payers_answer_names_that_payers_own_claim_number(store):
    """The step for Testcare Health's answer hands the biller Testcare's own claim number (OTHERCLAIM-9) and its reason."""
    tk = denied(store, reason=("CO", "27"), paid_on="2026-03-28", received="2026-03-05")
    item(store, signal="DENIED_OTHER", carc="27", payment_date="2026-03-28", appeal_deadline="2026-09-24",
         deadline_basis="the payer's window", line_key=line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk)
    remit(store, trace="T2", paid_on="2026-04-15", payer="TESTCARE HEALTH", claims=[
        {"pcn": F.claim_id(1, sub=2), "status": "1", "cfi": "CI", "received": "2026-04-10", "pccn": "OTHERCLAIM-9",
         "lines": [ln("99213", 150, 0, [("CO", "16", 150)], lcn="1")]}])
    out = explain(store, "2026-05-01")
    have = next(s for s in out["next_step"]["steps"] if s.startswith("Have ready"))
    assert "OTHERCLAIM-9" in have and "CO-16" in have, have


# ----------------------------------------------------------------------------- Medicare's reversal after its crossover
def test_medicares_reversal_after_its_crossover_says_it_is_processing_the_claim_again(store):
    """Medicare reversed its denial on Apr 1, after its crossover reached Medicaid, and has not answered again: the step says
    Medicare is processing its claim again, never that it answered without paying."""
    medicare_denial(store, reason=("CO", "50"), signal="DENIED_MEDICAL_NECESSITY")
    remit(store, trace="T7", paid_on="2026-04-01", payer=MEDICARE, claims=[
        {"pcn": F.claim_id(1), "status": "22", "cfi": "MB", "received": "2026-03-05",
         "lines": [ln("99213", -150, 0, [("CO", "50", -150)], lcn="1")]}])
    medicaid_answer(store)
    action = explain(store, "2026-06-15")["next_step"]["action"]
    assert "reversed its own answer on Apr 1, 2026" in action and "without paying" not in action, action
