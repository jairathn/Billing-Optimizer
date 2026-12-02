"""
Verification of the second review of the Medicare rule (wip/medicare-window at 46e60b2, lens: what is saved and
counted), with my own cases. Each test states what the rules must do and fails on 46e60b2 where the finding holds.

- mwr2-saved-1: a hold the item had before another payer answered (a decision not to appeal recorded in EMA, the
  archive's likely payment, Medicare's own reversal) must still keep it off "Appeal everything appealable".
- mwr2-saved-2: a block the newest data shows (before the next analysis stores it) must still stop the bulk send's
  per-item check when the stored state is the same work state under another rule.
- mwr2-saved-3: an item kept in Work now by the other payer's answer window after Medicare's last window closed must be
  saved with that later day as its last day (closes_on), so the figures that read it count it open.
- mwr2-saved-4: Medicare's own crossover is nobody's work: never a day in findings.work_days nor the Worked column.

Every patient, claim, payer and amount is invented (the builders of tests/test_states.py, tests/test_medicare_window.py
and tests/test_medicare_window_review.py). Each test runs on the server's file store and on the compact in-memory image.
"""
from __future__ import annotations

import datetime as dt
import json

import pytest

from remitwatch import insights, results, selfcheck, states, story
from remitwatch.detect import Detector
from tests import ema_fixtures as F
from tests.test_medicare_window import MEDICARE, PAY, medicaid_answer, medicare_denial, state
from tests.test_medicare_window_review import _save_states, ar_note
from tests.test_scoreboard_year import store  # noqa: F401  (the file store and the compact image)
from tests.test_states import _env, charge, item, later, ledger, line_key, ln, load, remit  # noqa: F401

D = dt.date


def _bulk_listed(s, today: str) -> bool:
    """The stored row passes the bulk list's own SQL (api.BULK_RULE), the first gate of a bulk send."""
    from remitwatch import api
    return s.conn.execute(f"SELECT 1 FROM findings WHERE finding_id='F1' AND {api.BULK_RULE}", (today,)).fetchone() is not None


def _stored(s) -> tuple:
    return tuple(s.conn.execute("SELECT work_state, state_rule, appeal_block, closes_on FROM findings WHERE finding_id='F1'").fetchone())


# =========================================================================================== mwr2-saved-1
def test_v1a_a_decision_not_to_appeal_medicare_stays_a_hold_after_the_practice_bills_medicaid(store, ledger, tmp_path, monkeypatch):
    """EMA's A/R note of Mar 31: the provider will not appeal Medicare; the claim goes to Medicaid instead. Medicaid
    received it as a new submission Apr 9 and denied it CO-96 Apr 14. The practice decided against Medicare's appeal,
    so no automatic rule may put that appeal on the bulk list."""
    monkeypatch.setenv("REMITWATCH_ALLOW_OPEN", "1")
    medicare_denial(store, reason=("CO", "50"), signal="DENIED_MEDICAL_NECESSITY", crossover=None, rmk=())
    ar_note(store, ledger, tmp_path, "03/31 per provider will not appeal Medicare, sent to Medicaid instead", D(2026, 4, 20))
    early = state(store, "2026-04-06")
    # the decision is the person's (P2 of the sweep, Dec 2, 2026): accepted, off Work now, its block kept
    assert (early["work_state"], early["rule"], early["appeal_block"]) == ("accepted", "decided_no_appeal", "decided"), early
    medicaid_answer(store, pcn=F.claim_id(1, sub=2), status="1", received="2026-04-09", paid_on="2026-04-14", reason=("CO", "96"))
    today = "2026-06-20"
    _save_states(store, today)
    st = state(store, today)
    nxt = story.next_step(store.conn, "F1", ledger=None, today=today)
    diag = (st["rule"], st["appeal_block"], st["route"], nxt["appeal_ok"], nxt["buttons"], _stored(store), st["state_basis"])
    assert (nxt["appeal_ok"], _bulk_listed(store, today)) == (False, False), diag


B13 = ("Medicare KY (CGS J15) says it already paid this line $58.40 (B13 on 2026-03-21); that payment's remittance is not on "
       "file. Nothing is owed unless the payer takes the payment back.")
LIKELY_B13 = {"rule": "same_payer_paid_before", "action": "reclassify", "reclass": "paid_before",
              "label": "Already paid by this payer (restated)", "state_hint": "done", "strength": "likely", "hint": B13,
              "proof": [{"date": "2026-03-21", "source": "835", "kind": "denial", "text": "restated $58.40 as paid before (B13)",
                         "decisive": True}]}


def test_v1b_a_likely_payment_the_archive_found_is_never_appealed_in_bulk_after_medicaid_answers_the_crossover(store, monkeypatch):
    """The archive rules' likely reading (a restatement whose payment is not on file) keeps the item a check first. Then
    Medicare's crossover reaches Medicaid Apr 1 and Medicaid denies it CO-208 Apr 6. Orchestrator decision 4: a likely
    payment is never appealed in bulk."""
    monkeypatch.setenv("REMITWATCH_ALLOW_OPEN", "1")
    medicare_denial(store, reason=("CO", "50"), signal="DENIED_MEDICAL_NECESSITY")      # MA07 and the carrier: a crossover
    store.conn.execute("UPDATE findings SET evidence=?, hint=? WHERE finding_id='F1'", (json.dumps({"archive_rule": LIKELY_B13}), B13))
    store.conn.commit()
    early = state(store, "2026-03-29")
    assert (early["rule"], early["appeal_block"]) == ("check_first", "likely_paid"), early
    medicaid_answer(store, received="2026-04-01", paid_on="2026-04-06")
    today = "2026-06-20"
    _save_states(store, today)
    st = state(store, today)
    nxt = story.next_step(store.conn, "F1", ledger=None, today=today)
    diag = (st["rule"], st["appeal_block"], st["route"], nxt["appeal_ok"], nxt["buttons"], _stored(store), st["state_basis"])
    assert (nxt["appeal_ok"], _bulk_listed(store, today)) == (False, False), diag


def test_v1c_a_denial_medicare_reversed_never_stands_nor_goes_in_bulk_after_a_rebill(store, monkeypatch):
    """Medicare reversed its denial Apr 7 (claim status 22) with no new answer yet: the payer is reprocessing the line.
    The practice then billed Medicaid (received Apr 15, denied CO-96 Apr 21). Amendment 14: a line the payer reprocessed
    is never appealed; and the denial no longer stands."""
    monkeypatch.setenv("REMITWATCH_ALLOW_OPEN", "1")
    medicare_denial(store, reason=("CO", "50"), signal="DENIED_MEDICAL_NECESSITY", crossover=None, rmk=())
    remit(store, trace="T7", paid_on="2026-04-07", payer=MEDICARE, claims=[
        {"pcn": F.claim_id(1), "status": "22", "cfi": "MB", "received": "2026-03-05",
         "lines": [ln("99213", -150, 0, [("CO", "50", -150)], lcn="1")]}])
    early = state(store, "2026-04-08")
    assert early["appeal_block"] == "reprocessed", (early["rule"], early["appeal_block"], early["state_basis"])
    medicaid_answer(store, pcn=F.claim_id(1, sub=2), status="1", received="2026-04-15", paid_on="2026-04-21", reason=("CO", "96"))
    today = "2026-06-20"
    _save_states(store, today)
    st = state(store, today)
    nxt = story.next_step(store.conn, "F1", ledger=None, today=today)
    diag = (st["rule"], st["appeal_block"], st["route"], nxt["appeal_ok"], _stored(store), st["state_basis"])
    assert (nxt["appeal_ok"], _bulk_listed(store, today)) == (False, False), diag
    assert "Medicare's denial still stands" not in st["state_basis"], diag


def test_v1c_contrast_medicares_reversal_after_the_crossover_is_read_by_the_first_reviews_fix(store, monkeypatch):
    """Contrast (expected to pass): the reversal comes after Medicaid received the crossover, so sr-3 reads it."""
    monkeypatch.setenv("REMITWATCH_ALLOW_OPEN", "1")
    medicare_denial(store, reason=("CO", "50"), signal="DENIED_MEDICAL_NECESSITY")
    medicaid_answer(store, received="2026-03-31", paid_on="2026-04-03")
    remit(store, trace="T7", paid_on="2026-04-07", payer=MEDICARE, claims=[
        {"pcn": F.claim_id(1), "status": "22", "cfi": "MB", "received": "2026-03-05",
         "lines": [ln("99213", -150, 0, [("CO", "50", -150)], lcn="1")]}])
    today = "2026-06-20"
    _save_states(store, today)
    st = state(store, today)
    assert "Medicare's denial still stands" not in st["state_basis"] and st["appeal_block"], (st["rule"], st["state_basis"])


# =========================================================================================== mwr2-saved-2
def _ar_note_payer(s, ledger, tmp_path, note, aging, payer):
    ar = [F.ar_row(claim=F.claim_id(1), link=F.link_no(1), svc=D(2026, 3, 2), cpt="99213", current=150, denial=150, status="Denied",
                   primary=payer, note=note, aging=aging)]
    load(s, ledger, tmp_path, [charge(F.link_no(1), status="Denied"), later(posted=aging)], ar_rows=ar)


@pytest.mark.parametrize("case", ["commercial_open", "medicare_open"])
def test_v2_a_newer_block_in_the_data_still_stops_the_bulk_check_before_the_next_analysis(store, ledger, tmp_path, monkeypatch, case):
    """The last analysis stored the item as Work now with nothing blocking an appeal. EMA's A/R read since records the
    practice's decision not to appeal (no analysis has stored it yet). The bulk send's last per-item check is the item's
    next step (api._appeal_ok_now): it must not offer the appeal.
    commercial_open: a Blue Cross medical-necessity denial nobody worked (stored rule 'open').
    medicare_open: the Medicare CO-50 denial Medicaid answered (stored rule 'medicare_open'), then the decision."""
    monkeypatch.setenv("REMITWATCH_ALLOW_OPEN", "1")
    if case == "commercial_open":
        tk = remit(store, trace=F.check_no(1), paid_on=PAY, claims=[
            {"pcn": F.claim_id(1), "cfi": "12", "received": "2026-03-05", "lines": [ln("99213", 150, 0, [("CO", "50", 150)], lcn="1")]}])
        item(store, signal="DENIED_MEDICAL_NECESSITY", carc="50", payment_date=PAY, appeal_deadline="2026-09-24",
             deadline_basis="the payer's window (invented)", line_key=line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk)
        stored_day, today, payer = "2026-05-01", "2026-06-10", F.PAYERS["bcbs"]
    else:
        medicare_denial(store, reason=("CO", "50"), signal="DENIED_MEDICAL_NECESSITY", crossover=None, rmk=())
        medicaid_answer(store, pcn=F.claim_id(1, sub=2), status="1", received="2026-04-09", paid_on="2026-04-14", reason=("CO", "96"))
        stored_day, today, payer = "2026-05-01", "2026-06-10", F.PAYERS["medicare"]
    _save_states(store, stored_day)
    ws, rule, block, _c = _stored(store)
    assert (ws, block) == ("work_now", None) and rule == ("open" if case == "commercial_open" else "medicare_open"), _stored(store)
    # EMA's A/R read since the last analysis: the decision not to appeal (dated after every other piece of work)
    _ar_note_payer(store, ledger, tmp_path, "05/20 reviewed with the provider, will not appeal", D(2026, 5, 28), payer)
    live = state(store, today)
    # the decision is the person's (P2 of the sweep, Dec 2, 2026): accepted, off Work now, its block kept
    assert (live["work_state"], live["rule"], live["appeal_block"]) == ("accepted", "decided_no_appeal", "decided"), live
    assert _bulk_listed(store, today)                                  # the stored row still passes the bulk SQL
    nxt = story.next_step(store.conn, "F1", ledger=None, today=today)
    assert not nxt["appeal_ok"], (nxt["route"], nxt["appeal_block"], nxt["buttons"], nxt["action"][:160])


# =========================================================================================== mwr2-saved-3
def test_v3_after_medicares_reopening_the_supplements_open_window_is_the_saved_last_day(store, monkeypatch, tmp_path):
    """The private copy's class (first review person-1): Medicare's CO-50 denial crossed over to a supplement (MA18 and the
    carrier), which answered OA-23 Apr 3, 2026 (its window to Apr 3, 2028). Medicare's reopening closed Mar 28, 2027, so
    from Mar 29, 2027 the item is worked under the supplement's answer (work_answered) until that window closes. What a
    full detection run saves as its last day must be the day that keeps it open: never a day already past."""
    monkeypatch.setenv("REMITWATCH_TZ", "America/New_York")
    monkeypatch.setenv("REMITWATCH_TMP", str(tmp_path))
    medicare_denial(store, reason=("CO", "50"), signal="DENIED_MEDICAL_NECESSITY", crossover="BLUE CROSS TEST", rmk=("MA18",))
    medicaid_answer(store, payer="BLUE CROSS TEST", cfi="12", reason=("OA", "23"), status="4")
    store.conn.execute("DELETE FROM findings")
    store.conn.commit()
    today = "2027-04-15"
    Detector(store, run_id="v3", today=today).run()
    row = store.conn.execute("SELECT finding_id, work_state, state_rule, closes_on, appeal_deadline, legal_deadline FROM findings "
                             "WHERE payer_kind='medicare' AND category='denial'").fetchone()
    assert row, [tuple(r) for r in store.conn.execute("SELECT finding_id, signal, category, payer_kind FROM findings")]
    fid, ws, rule, closes, appeal, legal = tuple(row)
    f = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id=?", (fid,)).fetchone())
    live = states.state_of(store.conn, f, today=today)
    aw = (live.get("answer_window") or {}).get("date")
    diag = (ws, rule, closes, appeal, legal, aw)
    assert (ws, rule) == ("work_now", "work_answered"), diag
    assert aw and aw > today, diag
    # the last day every figure reads (states.last_day) is still ahead while the item is worked; the weekly self-audit
    # never calls it expired; ten days before the supplement's window closes it is at risk on Results
    last = states.last_day(appeal, legal, today, closes)
    wasted = {w["finding_id"]: w["reason"] for w in selfcheck._precision(store.conn, today)}
    near = states._add(aw, -10)
    Detector(store, run_id="v3n", today=near).run()                   # the run of that day saves the item again
    again = tuple(store.conn.execute("SELECT work_state, state_rule, closes_on FROM findings WHERE finding_id=?", (fid,)).fetchone())
    at_risk = dict(results.list_entries(store.conn, "at_risk", near))
    got = (bool(last and last >= today), wasted.get(fid), fid in at_risk)
    assert got == (True, None, True), (got, last, diag, near, again)


def test_v3c_the_loss_is_dated_the_day_the_later_window_closed(store, monkeypatch, tmp_path):
    """The same CO-96 rebill to Medicaid: Work now on Medicaid's answer after Jul 31, then expired the day after Medicaid's
    window, closed on that day. Results' registry must date the loss on the day the state says it closed."""
    monkeypatch.setenv("REMITWATCH_TZ", "America/New_York")
    monkeypatch.setenv("REMITWATCH_TMP", str(tmp_path))
    medicare_denial(store, crossover=None, rmk=())
    medicaid_answer(store, pcn=F.claim_id(1, sub=2), status="1", received="2026-07-16", paid_on="2026-07-21")
    store.conn.execute("DELETE FROM findings")
    store.conn.commit()
    d1 = "2026-08-20"
    Detector(store, run_id="v3c1", today=d1).run()
    results.update_registry(store.conn, d1)
    fid, ws1 = store.conn.execute("SELECT finding_id, work_state FROM findings WHERE payer_kind='medicare' AND category='denial'").fetchone()
    f = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id=?", (fid,)).fetchone())
    aw = states.state_of(store.conn, f, today=d1)["answer_window"]["date"]
    d2 = states._add(aw, 1)
    Detector(store, run_id="v3c2", today=d2).run()
    results.update_registry(store.conn, d2)
    f2 = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id=?", (fid,)).fetchone())
    st2 = states.state_of(store.conn, f2, today=d2)
    reg = store.conn.execute("SELECT expired_on, lost_on FROM results_items WHERE finding_id=?", (fid,)).fetchone()
    diag = (ws1, f2["work_state"], st2["closed_on"], f2["closes_on"], tuple(reg) if reg else None, aw)
    assert ws1 == "work_now" and f2["work_state"] == "expired" and st2["closed_on"] == aw, diag
    assert reg and reg[1] == aw, diag


def test_v3b_the_rebilled_medicaid_window_after_medicares_window_counts_on_today(store, monkeypatch, tmp_path):
    """CO-96 (Medicare's last window Jul 31, no reopening); the practice billed Medicaid late (received Jul 16, denied
    Jul 21: its window about 60 days on). Aug 20: Work now on Medicaid's answer, so Today must not count it lost."""
    monkeypatch.setenv("REMITWATCH_TZ", "America/New_York")
    monkeypatch.setenv("REMITWATCH_TMP", str(tmp_path))
    medicare_denial(store, crossover=None, rmk=())
    medicaid_answer(store, pcn=F.claim_id(1, sub=2), status="1", received="2026-07-16", paid_on="2026-07-21")
    store.conn.execute("DELETE FROM findings")
    store.conn.commit()
    today = "2026-08-20"
    Detector(store, run_id="v3b", today=today).run()
    fid, ws, rule, closes = store.conn.execute("SELECT finding_id, work_state, state_rule, closes_on FROM findings "
                                               "WHERE payer_kind='medicare' AND category='denial'").fetchone()
    assert (ws, rule) == ("work_now", "work_answered"), (ws, rule, closes)
    w = insights.work(store.conn, today)
    assert w["expired_n"] == 0, (w["expired_n"], w["expired_cents"], closes)


# =========================================================================================== mwr2-saved-4
def test_v4_medicares_crossover_is_no_day_anybody_worked_the_item(store):
    """Medicare's remittance shows claim status 19 and names Indiana Medicaid as the crossover carrier (no remark);
    Medicaid received the claim Apr 2 and denied it Apr 7. Nobody did anything: no worked day is saved, and the
    scoreboard's Worked column never counts the item."""
    tk = remit(store, trace=F.check_no(1), paid_on=PAY, payer=MEDICARE, claims=[
        {"pcn": F.claim_id(1), "cfi": "MB", "received": "2026-03-05", "status": "19", "crossover": "INDIANA MEDICAID",
         "lines": [ln("99213", 150, 0, [("CO", "96", 150)], lcn="1")]}])
    assert tk
    medicaid_answer(store, received="2026-04-02", paid_on="2026-04-07")
    today = "2026-06-20"
    Detector(store, run_id="v4", today=today).run()
    row = store.conn.execute("SELECT finding_id, work_days, evidence FROM findings WHERE payer_kind='medicare' AND category='denial'").fetchone()
    assert row, [tuple(r) for r in store.conn.execute("SELECT finding_id, signal, category, payer_kind FROM findings")]
    fid, raw = row[0], row[1]
    f = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id=?", (fid,)).fetchone())
    ev = states.work_evidence(store.conn, f, today=today)
    xo = [e for e in ev if e.get("crossover")]
    assert xo and xo[0]["date"] == "2026-04-02", ev                    # the row is the crossover, so marked
    worked = sorted(w for w, v in results.year_figures(store.conn, today)["weeks"].items() if fid in v["worked"])
    assert ("2026-04-02" in json.loads(raw or "[]"), worked) == (False, []), (raw, worked)
