"""
The second review of the Medicare rule (wip/medicare-window, lens: what is saved and counted), its findings as tests that
fail on 46e60b2. tests/test_medicare_window.py holds the rule and tests/test_medicare_window_review.py the first review.

- A hold already on a traditional Medicare item (a decision not to appeal recorded in EMA, the archive's "likely paid",
  Medicare's own reversal of the denial) is wiped when the other payer answers: the rule saves no appeal block, so the item
  goes on "Appeal everything appealable" and its next step offers the appeal.
- A block the newest data shows (EMA's note of a decision not to appeal) no longer stops the bulk send's own check while
  the stored state is the same Work now under another rule (the first review's person-6 change to story._state_of).
- After Medicare's window has closed the item is still worked until the other payer's window closes (design step 3), but
  the last day detection saves (closes_on) stays Medicare's: Results never counts it at risk and the weekly self-audit
  lists the Work now item as possible wasted work, expired (behaviour the old C60 path had too).
- Medicare's own crossover is saved as a day someone worked the item (findings.work_days), so the scoreboard's Worked
  column counts it, although the rule calls the crossover nobody's work.

Every patient, claim, payer and amount is invented (the builders of tests/test_states.py, tests/test_medicare_window.py and
tests/test_medicare_window_review.py). Each test runs on the server's file store and on the compact in-memory image.
"""
from __future__ import annotations

import datetime as dt
import json

import pytest

from remitwatch import results, story
from remitwatch.detect import Detector
from tests import ema_fixtures as F
from tests.test_medicare_window import MEDICARE, medicaid_answer, medicare_denial, state
from tests.test_medicare_window_review import ar_note, on_bulk_list
from tests.test_scoreboard_year import store  # noqa: F401  (the file store and the compact image)
from tests.test_states import _env, ledger, ln, remit  # noqa: F401  (_env: the readers' settings; ledger: EMA's postings)

D = dt.date
TODAY = "2026-06-15"            # Medicare's redetermination is open until Jul 31, 2026 (tests/test_medicare_window.OWN)

# the archive rules' "likely paid" on the item (archive_rules, a 'likely' done: check first, never in a bulk appeal)
LIKELY = {"rule": "same_payer_paid_before", "reclass": "paid_before", "label": "Already paid by this payer, denied again",
          "hint": "Already paid by the payer on 2026-03-10 ($72.00); this is a later denial of the same line.", "state_hint": "done",
          "strength": "likely", "proof": [{"date": "2026-03-10", "source": "835", "kind": "payment", "text": "paid $72.00",
                                           "decisive": True}]}


def _rebilled_to_medicaid(s) -> None:
    """The practice billed Medicaid as the payer that pays first (a later submission); Medicaid denied it CO-16."""
    medicaid_answer(s, pcn=F.claim_id(1, sub=2), status="1", received="2026-04-20", paid_on="2026-04-24", reason=("CO", "16"))


# ------------------------------------------------------------------------------- 1. a hold survives the other payer's answer
@pytest.mark.parametrize("hold", ["decided_not_to_appeal", "likely_paid", "medicare_reversed"])
def test_a_hold_on_a_medicare_item_survives_the_other_payers_answer_and_keeps_it_off_the_bulk_appeal(store, ledger, tmp_path, hold):
    """Medicare denied the line CO-50 (its redetermination is open until Jul 31). Before the other payer answered, a hold
    kept the item out of any bulk appeal:
    - decided_not_to_appeal: EMA's A/R note of Apr 1 records the practice's decision not to appeal Medicare (it billed
      Medicaid instead, which received the claim Apr 20 and denied it CO-16 on Apr 24);
    - likely_paid: the 835 archive's rules say the line was likely paid already (a check first, never in a bulk appeal);
      Medicare crossed the claim over to Medicaid, which denied it CO-208;
    - medicare_reversed: Medicare reversed its denial on Apr 10 (the payer reprocessed the line) and then the practice
      billed Medicaid, which denied it.
    On Jun 15 the item stays open while Medicare's window is open (the owner's decision), but the hold stands: no appeal
    block is lost, it is not on Appeal everything appealable (api.BULK_RULE) and its next step offers no appeal
    (api._appeal_ok_now reads it before a bulk fax)."""
    if hold == "likely_paid":
        medicare_denial(store, reason=("CO", "50"), signal="DENIED_MEDICAL_NECESSITY")
        store.conn.execute("UPDATE findings SET evidence=?, hint=? WHERE finding_id='F1'", (json.dumps({"archive_rule": LIKELY}),
                                                                                          LIKELY["hint"]))
        store.conn.commit()
        before = state(store, "2026-03-30")
        assert (before["rule"], before["appeal_block"]) == ("check_first", "likely_paid")
        medicaid_answer(store)
    elif hold == "decided_not_to_appeal":
        medicare_denial(store, reason=("CO", "50"), signal="DENIED_MEDICAL_NECESSITY", crossover=None, rmk=())
        ar_note(store, ledger, tmp_path, "04/01 reviewed, decided not to appeal Medicare; billed Medicaid", D(2026, 4, 28))
        before = state(store, "2026-04-15")
        assert (before["rule"], before["appeal_block"]) == ("decided_no_appeal", "decided")
        _rebilled_to_medicaid(store)
    else:
        medicare_denial(store, reason=("CO", "50"), signal="DENIED_MEDICAL_NECESSITY", crossover=None, rmk=())
        remit(store, trace="T9", paid_on="2026-04-10", payer=MEDICARE, claims=[
            {"pcn": F.claim_id(1), "status": "22", "cfi": "MB", "received": "2026-03-05",
             "lines": [ln("99213", -150, 0, [("CO", "50", -150)], lcn="1")]}])
        _rebilled_to_medicaid(store)
    st = state(store, TODAY)
    nxt = story.next_step(store.conn, "F1", ledger=None, today=TODAY)
    assert not nxt["appeal_ok"], (hold, st["rule"], st["appeal_block"], nxt["route"], nxt["action"])
    assert not on_bulk_list(store, st, TODAY), (hold, st["rule"], st["appeal_block"])
    if st["work_state"] == "work_now":
        assert st["appeal_block"], (hold, st["rule"], st["state_basis"])


# ------------------------------------------------------------------------------- 2. the newest data's block, before the next run
def test_a_block_the_newest_data_shows_still_stops_the_bulk_send_before_the_next_analysis_stores_it(store, ledger, tmp_path):
    """The last analysis stored the Medicare CO-50 item as Work now, nobody has worked it, nothing blocking an appeal
    (state_rule open). EMA's A/R read since (no analysis yet: the cycle between reading it and saving, a run held in safe
    mode, a run that failed) records the practice's decision not to appeal. The stored row still passes the bulk list's SQL
    (api.BULK_RULE), so the item's own next step is the only check before a bulk fax (api._appeal_ok_now): it must say no
    appeal, as it did before the first review's change to story._state_of (same work state, live rule's block)."""
    medicare_denial(store, reason=("CO", "50"), signal="DENIED_MEDICAL_NECESSITY", crossover=None, rmk=())
    ar_note(store, ledger, tmp_path, "05/20 reviewed, decided not to appeal", D(2026, 5, 28))
    store.conn.execute("UPDATE findings SET work_state='work_now', state_rule='open', appeal_block=NULL, follow_up_on=NULL, "
                       "state_basis='Not paid and nobody has worked it; act by Jul 31, 2026' WHERE finding_id='F1'")
    store.conn.commit()
    live = state(store, TODAY)
    # the decision is the person's (P2 of the sweep, Dec 2, 2026): accepted, off Work now, its block kept
    assert (live["work_state"], live["rule"], live["appeal_block"]) == ("accepted", "decided_no_appeal", "decided")
    from remitwatch import api
    assert store.conn.execute(f"SELECT 1 FROM findings WHERE finding_id='F1' AND {api.BULK_RULE}", (TODAY,)).fetchone()
    nxt = story.next_step(store.conn, "F1", ledger=None, today=TODAY)
    assert not nxt["appeal_ok"], (nxt["route"], nxt["action"])


# ------------------------------------------------------------------------------- 3. after Medicare's window: the later day is saved
def _medicare_rates(s) -> None:
    """Medicare's usual rate for 99213 from other claims (25 paid $72 of an allowed $90), so the item carries its dollars."""
    for i in range(25):
        remit(s, trace=f"P{i:03d}", paid_on="2026-03-20", payer=MEDICARE, claims=[
            {"pcn": F.claim_id(100 + i), "cfi": "MB", "received": "2026-03-01",
             "lines": [ln("99213", 150, 72, [("CO", "45", 60), ("PR", "2", 18)], lcn="1", allowed=90)]}])


def test_after_medicares_window_the_item_still_worked_is_never_counted_closed_on_medicares_day(store, monkeypatch, tmp_path):
    """Design step 3 (tests/test_medicare_window: the later one closes it): Medicare denied the line CO-96 (its window
    closes Jul 31, no reopening); the claim reached Medicaid Jul 15, which denied it Jul 20 (its window to Sep 18). On
    Sep 10 detection keeps the item in Work now (work_answered) until Sep 18 and expires it on Sep 19, closed on Sep 18.
    What detection saves as the item's last day (closes_on, every figure's states.last_day) is still Jul 31, so on Sep 10
    the Work now item is not at risk in the next 14 days (Results) and the weekly self-audit lists it as possible wasted
    work, expired (the first review's money-3 claim: an item a later window keeps open is never listed so)."""
    monkeypatch.setenv("REMITWATCH_TZ", "America/New_York")
    monkeypatch.setenv("REMITWATCH_TMP", str(tmp_path))
    from remitwatch import selfcheck
    _medicare_rates(store)
    medicare_denial(store, crossover=None, rmk=())
    medicaid_answer(store, pcn=F.claim_id(1, sub=2), status="1", received="2026-07-15", paid_on="2026-07-20")
    store.conn.execute("DELETE FROM findings")
    store.conn.commit()
    today = "2026-09-10"
    Detector(store, run_id="r1", today=today).run()
    fid, ws, rule, closes, cents = store.conn.execute(
        "SELECT finding_id, work_state, state_rule, closes_on, shortfall_cents FROM findings "
        "WHERE payer_kind='medicare' AND category='denial'").fetchone()
    assert (ws, rule) == ("work_now", "work_answered") and cents == 9000, (ws, rule, cents)
    at_risk = dict(results.list_entries(store.conn, "at_risk", today))          # the list Results' at-risk figure opens
    wasted = {w["finding_id"]: w["reason"] for w in selfcheck._precision(store.conn, today)}
    assert at_risk.get(fid) == 9000, (at_risk, closes)
    assert wasted.get(fid) != "expired", (wasted, closes)


# ------------------------------------------------------------------------------- 4. the crossover is nobody's work
def test_medicares_own_crossover_is_never_saved_or_counted_as_a_day_the_item_was_worked(store):
    """Medicare denied the line and sent the claim on to Indiana Medicaid itself (MA07 and the crossover carrier); Medicaid
    received it Mar 31 and denied it Apr 3. Nobody did anything. The rule says a crossover is Medicare's own act, never the
    item's work (states._decide's choice of work, the evidence's words), yet detection saves Mar 31 in findings.work_days
    and the scoreboard's Worked column counts the item worked in the week of Mar 31."""
    medicare_denial(store)
    medicaid_answer(store)
    store.conn.execute("DELETE FROM findings")
    store.conn.commit()
    Detector(store, run_id="r1", today=TODAY).run()
    fid, raw = store.conn.execute("SELECT finding_id, work_days FROM findings WHERE payer_kind='medicare' AND category='denial'").fetchone()
    assert "2026-03-31" not in json.loads(raw or "[]"), raw
    worked = {w for w, v in results.year_figures(store.conn, TODAY)["weeks"].items() if fid in v["worked"]}
    assert not worked, worked


# ------------------------------------------------------------------------------- 5. the docs say it
def test_the_docs_say_what_keeps_the_old_rule_and_which_day_is_the_last():
    import os
    ops = open(os.path.join(os.getcwd(), "docs", "OPERATIONS.md"), encoding="utf-8").read()
    assert "never counted as a day someone worked the item" in ops
    assert "a decision not to appeal on file" in ops and "Medicare's own reversal of the line" in ops and "the archive's likely payment" in ops
    assert "never a dispute" in ops and "that later day is the item's last day in every figure" in ops
