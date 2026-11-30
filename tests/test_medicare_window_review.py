"""
The independent review of the Medicare rule (wf_d990aa15-62d: the rules, the words and the money, each finding checked by
a second reviewer with its own test), its findings as tests: what the item must say and do. tests/test_medicare_window.py
holds the rule itself.

- A crossover is Medicare's own act, never the item's work: a redetermination recorded in EMA is the newest work on
  Medicare's denial and is waited on, never offered again (rv sr-2, person-2).
- Medicare's own newer answer (a reversal, a reprocessing) is the answer that stands, never the other payer's (sr-3).
- A payment Medicare made short is never called a denial (sr-4).
- The words name the window to act by first, by what it is for (an appeal, a reopening of a clerical error, a new claim),
  and the reopening after it (sr-5, person-4); the verdict cites Medicare's own remittance (person-7).
- A claim the practice sent again (a later submission) is a rebill, and claim status 19 counts only for the carrier
  Medicare named (sr-6); a bill sent through the 837s to that payer is a rebill too.
- While the other payer's window is open the step never says "window closed", and its date is the nearer one (person-1).
- The expired words keep Medicare's day whole inside the state's 300 characters (person-3).
- The step that works the other payer's answer names that payer (person-5); a state stored by the old rule is never shown
  over the new rule's step (person-6).
- The weekly self-audit never calls an item a later window keeps open "expired" (money-3).

Every patient, claim, payer and amount is invented (the builders of tests/test_states.py and tests/test_medicare_window.py).
"""
from __future__ import annotations

import datetime as dt
import os

import pytest

from remitwatch import codes, routes, selfcheck, states, story
from tests import ema_fixtures as F
from tests.test_medicare_window import (MBASIS, MCARE, MEDICAID, MEDICAID_CLOSES, MEDICARE, OWN, PAY, REOPEN, medicaid_answer,
                                        medicare_denial, state)
from tests.test_scoreboard_year import store  # noqa: F401  (the file store and the compact image)
from tests.test_states import _env, charge, event, item, later, ledger, line_key, ln, load, pay, remit  # noqa: F401
from tests.test_states import store as file_store  # noqa: F401  (the file store alone, for the EMA reports' readers)

D = dt.date


def explain(s, today):
    return story.explain(s.conn, "F1", ledger=None, today=today)


def on_bulk_list(s, st, today) -> bool:
    """Whether the state, saved as the run saves it, puts the item on Appeal everything appealable (api.BULK_RULE)."""
    os.environ.setdefault("REMITWATCH_ALLOW_OPEN", "1")
    from remitwatch import api
    s.conn.execute("UPDATE findings SET work_state=?, appeal_block=?, state_rule=? WHERE finding_id='F1'",
                   (st["work_state"], st["appeal_block"], st["rule"]))
    s.conn.commit()
    return s.conn.execute(f"SELECT 1 FROM findings WHERE finding_id='F1' AND {api.BULK_RULE}", (today,)).fetchone() is not None


def ar_note(s, ledger, tmp_path, note, aging):
    ar = [F.ar_row(claim=F.claim_id(1), link=F.link_no(1), svc=D(2026, 3, 2), cpt="99213", current=150, denial=150, status="Denied",
                   primary=F.PAYERS["medicare"], note=note, aging=aging)]
    load(s, ledger, tmp_path, [charge(F.link_no(1), status="Denied"), later(posted=aging)], ar_rows=ar)


def send_837(s, *, day: str, payer: str, payer_id: str, claim_id: str | None = None, freq: str = "1") -> None:
    """One 837 claim the practice sent, as x12_837 keeps it (claims_837 and its line)."""
    from remitwatch import x12_837
    x12_837.ensure_schema(s.conn)
    cid = claim_id or F.claim_id(1)
    key = f"K837-{day}-{payer_id}-{freq}"
    s.conn.execute("INSERT INTO claims_837 (claim_837_key, patient_control_number, bht_created, frequency_code, payer_name, payer_id) "
                   "VALUES (?,?,?,?,?,?)", (key, cid, day, freq, payer, payer_id))
    s.conn.execute("INSERT INTO lines_837 (line_837_key, claim_837_key, patient_control_number, line_seq, procedure_code, service_date) "
                   "VALUES (?,?,?,?,?,?)", (key + "-1", key, cid, 1, "99213", "2026-03-02"))
    s.conn.commit()


# ------------------------------------------------------------------------------------- the item's own work comes first
def test_a_redetermination_filed_before_the_crossover_reached_medicaid_is_waited_on_never_asked_again(store, ledger, tmp_path):
    """sr-2: EMA's note dates a redetermination Mar 30; Medicare's crossover reached Medicaid Apr 2, which denied it Apr 6.
    Medicare has not answered the redetermination: the item waits on it, off the bulk list, never a second appeal."""
    medicare_denial(store, reason=("CO", "50"), signal="DENIED_MEDICAL_NECESSITY")
    ar_note(store, ledger, tmp_path, "03/30 redetermination filed on the contractor's portal", D(2026, 4, 28))
    medicaid_answer(store, received="2026-04-02", paid_on="2026-04-06")
    st = state(store, "2026-04-20")
    assert not (st["route"] == "appeal" and st["appeal_block"] is None), (st["rule"], st["state_basis"])
    assert not on_bulk_list(store, st, "2026-04-20")


def test_an_undated_redetermination_note_on_the_first_ar_is_waited_on_never_asked_again(store, ledger, tmp_path):
    medicare_denial(store, reason=("CO", "50"), signal="DENIED_MEDICAL_NECESSITY")
    medicaid_answer(store)
    ar_note(store, ledger, tmp_path, "Redetermination filed with the contractor, awaiting its decision", D(2026, 5, 10))
    st = state(store, "2026-05-20")
    assert not (st["route"] == "appeal" and st["appeal_block"] is None), (st["rule"], st["state_basis"])


def test_a_redetermination_filed_after_the_crossover_answer_waits_as_before(store, ledger, tmp_path):
    medicare_denial(store, reason=("CO", "50"), signal="DENIED_MEDICAL_NECESSITY")
    medicaid_answer(store)
    ar_note(store, ledger, tmp_path, "04/20 redetermination filed on the contractor's portal", D(2026, 4, 28))
    assert state(store, "2026-05-01")["work_state"] == "waiting"


@pytest.mark.parametrize("answered", [True, False])
def test_a_redetermination_emas_note_says_was_sent_is_never_offered_again(file_store, ledger, tmp_path, answered):
    """person-2: the first A/R's billing note says the redetermination went out (no date of its own). With or without
    Medicaid's answer to the crossover, the step never offers a first-level appeal again."""
    s = file_store
    medicare_denial(s, reason=("CO", "50"), signal="DENIED_MEDICAL_NECESSITY")
    if answered:
        medicaid_answer(s)
    ar = [F.ar_row(claim=F.claim_id(1), link=F.link_no(1), svc=D(2026, 3, 2), cpt="99213", current=150, denial=150, status="Denied",
                   primary=F.PAYERS["medicare"], note="Redetermination sent to Medicare on the portal", aging=D(2026, 5, 1))]
    load(s, ledger, tmp_path, [charge(F.link_no(1), status="Denied", payer=F.PAYERS["medicare"]),
                               pay(F.link_no(1), F.check_no(1), 0, payer=F.PAYERS["medicare"]), later()], ar_rows=ar)
    ns = explain(s, "2026-06-15")["next_step"]
    assert not ns["appeal_ok"] and ns["route"] != "appeal", ns["action"]


# ------------------------------------------------------------------------------------- Medicare's own newer answer
def _reversed(s, *, paid_again: bool):
    claims = [{"pcn": F.claim_id(1), "status": "22", "cfi": "MB", "received": "2026-03-05",
               "lines": [ln("99213", -150, 0, [("CO", "50", -150)], lcn="1")]}]
    if paid_again:
        claims.append({"pcn": F.claim_id(1), "status": "1", "cfi": "MB", "received": "2026-03-05",
                       "lines": [ln("99213", 150, 40, [("CO", "45", 100), ("PR", "2", 10)], lcn="1", allowed=50)]})
    remit(s, trace="T9", paid_on="2026-04-01", payer=MEDICARE, claims=claims)


@pytest.mark.parametrize("paid_again", [False, True])
def test_a_denial_medicare_reversed_or_reprocessed_before_the_other_payer_answered_never_still_stands(store, paid_again):
    """sr-3: Medicare reversed its denial (and paid $40 on a reprocessing) on Apr 1; Medicaid answered the crossover on
    Apr 3. Medicare's newest answer is what stands: never "still stands", never on the bulk list."""
    medicare_denial(store, reason=("CO", "50"), signal="DENIED_MEDICAL_NECESSITY")
    _reversed(store, paid_again=paid_again)
    medicaid_answer(store)
    st = state(store, "2026-04-20")
    assert "Medicare's denial still stands" not in st["state_basis"] and st["appeal_block"] is not None, st["state_basis"]
    assert not on_bulk_list(store, st, "2026-04-20")


# ------------------------------------------------------------------------------------- the words
def test_a_payment_medicare_made_short_is_never_called_a_denial(store):
    """sr-4: Medicare paid $40 on a 99214 expected at $90, crossed over (MA07); Medicaid denied the crossover CO-208."""
    tk = remit(store, trace=F.check_no(1), paid_on=PAY, payer=MEDICARE, claims=[
        {"pcn": F.claim_id(1), "cfi": "MB", "received": "2026-03-05", "crossover": "INDIANA MEDICAID",
         "lines": [ln("99214", 200, 40, [("CO", "45", 150), ("PR", "2", 10)], lcn="1", rmk=("MA07",), allowed=50)]}])
    item(store, signal="UNDERPAID_VS_OWN_RATE", category="underpayment", carc=None, procedure_code="99214", billed_code="99214",
         paid_cents=4000, allowed_cents=5000, expected_cents=9000, shortfall_cents=5000, payer_name=MEDICARE, payer_group=MCARE,
         payer_kind="medicare", payment_date=PAY, appeal_deadline=OWN, deadline_basis=MBASIS, line_key=line_key(store, tk),
         claim_key=f"{tk}-0", transaction_key=tk)
    remit(store, trace="T2", paid_on="2026-04-03", payer=MEDICAID, claims=[
        {"pcn": F.claim_id(1), "status": "4", "cfi": "MC", "received": "2026-03-31", "lines": [ln("99214", 200, 0, [("CO", "208", 200)], lcn="1")]}])
    st = state(store, "2026-06-15")
    assert st["rule"] == "medicare_open"
    assert "denial" not in st["state_basis"] and "Medicare's payment of $40.00 still stands" in st["state_basis"], st["state_basis"]


def test_while_the_redetermination_is_open_the_words_name_its_date_then_the_reopening(store):
    """sr-5a, person-4: CO-50 crossed over and denied by Medicaid. Jun 15: the step is Medicare's redetermination, due
    Jul 31. The verdict names Jul 31 (and the reopening after it), never only the reopening's March."""
    medicare_denial(store, reason=("CO", "50"), signal="DENIED_MEDICAL_NECESSITY")
    medicaid_answer(store)
    out = explain(store, "2026-06-15")
    ns, said = out["next_step"], out["verdict"]["sentence"]
    assert ns["route"] == "appeal" and ns["deadline"] == OWN
    assert "its window to appeal is open until Jul 31, 2026" in said and "a reopening of a clerical error until Mar 28, 2027" in said, said


def test_an_unprocessable_claim_is_never_said_to_have_a_window_to_appeal(store):
    """sr-5b: Medicare returned the claim as unprocessable (CO-16, MA130): a new claim within a year of the date of
    service is the fix, never an appeal."""
    tk = remit(store, trace=F.check_no(1), paid_on=PAY, payer=MEDICARE, claims=[
        {"pcn": F.claim_id(1), "cfi": "MB", "received": "2026-03-05", "lines": [ln("99213", 150, 0, [("CO", "16", 150)], lcn="1", rmk=("MA130",))]}])
    item(store, signal="DENIED_MISSING_INFO", carc="16", rarc="MA130", actionable="correct_and_resubmit", payer_name=MEDICARE,
         payer_group=MCARE, payer_kind="medicare", payment_date=PAY, appeal_deadline="2027-03-02",
         deadline_basis="Medicare Part B: a claim returned as unprocessable (MA130) is fixed by sending a new claim within 1 "
                        "calendar year of the date of service (42 CFR 424.44)",
         line_key=line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk)
    medicaid_answer(store, pcn=F.claim_id(1, sub=2), status="1", received="2026-04-20", paid_on="2026-04-24")
    st = state(store, "2026-06-15")
    assert st["rule"] == "medicare_open"
    assert "window to appeal" not in st["state_basis"] and "a new claim can be sent until Mar 2, 2027" in st["state_basis"], st["state_basis"]


def test_the_verdict_cites_medicares_own_denial_row(store):
    """person-7: the row that proves "Medicare's denial still stands" is Medicare's own remittance."""
    medicare_denial(store, reason=("CO", "50"), signal="DENIED_MEDICAL_NECESSITY")
    medicaid_answer(store)
    out = explain(store, "2026-06-15")
    own = [r["n"] for r in out["story"]["rows"] if "own_remit" in (r.get("tags") or [])]
    assert own and set(own) <= set(out["verdict"].get("rows") or []), (own, out["verdict"].get("rows"))


@pytest.mark.parametrize("payer,cfi,reason", [(MEDICAID, "MC", ("CO", "208")), ("WELLCARE OF KENTUCKY", "MC", ("OA", "23"))])
def test_the_expired_words_keep_medicares_day_whole(store, payer, cfi, reason):
    """person-3: a crossover answered by a Medicaid plan (a long group name too); Medicare's window closed Jul 31. Sep 1:
    the words keep the day Medicare's window closed, whole, inside the state's 300 characters."""
    medicare_denial(store)
    medicaid_answer(store, payer=payer, cfi=cfi, reason=reason)
    st = state(store, "2026-09-01")
    assert st["work_state"] == "expired"
    assert "Medicare's last window closed on Jul 31, 2026" in st["state_basis"], st["state_basis"]
    assert st["state_basis"].endswith("with no work pending") and len(st["state_basis"]) <= 300, st["state_basis"]


# ------------------------------------------------------------------------------------- the crossover, named only when it is one
def test_the_practices_own_new_claim_after_the_crossover_is_a_rebill(store):
    """sr-6a: Medicare's crossover reached Medicaid and Medicaid denied it; then the practice sent Medicaid its own new
    claim (submission 2, through the portal: no 837 on file). That is a rebill."""
    medicare_denial(store)
    medicaid_answer(store)
    remit(store, trace="T3", paid_on="2026-05-08", payer=MEDICAID, claims=[
        {"pcn": F.claim_id(1, sub=2), "status": "1", "cfi": "MC", "received": "2026-05-05", "lines": [ln("99213", 150, 0, [("CO", "16", 150)], lcn="1")]}])
    f = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    rows = [e for e in states.work_evidence(store.conn, f, today="2026-06-15") if e.get("kind") == "resubmitted"]
    rebill = next(e for e in rows if e["date"] == "2026-05-05")
    assert rebill["text"].startswith("Rebilled to Medicaid IN") and not rebill.get("crossover"), rebill["text"]


def test_claim_status_19_naming_a_supplement_is_no_crossover_to_medicaid(store):
    """sr-6b: Medicare forwarded the claim to the patient's supplement (status 19, the carrier named, MA18); the practice
    billed Medicaid itself on a new claim."""
    tk = remit(store, trace=F.check_no(1), paid_on=PAY, payer=MEDICARE, claims=[
        {"pcn": F.claim_id(1), "cfi": "MB", "received": "2026-03-05", "status": "19", "crossover": "AARP MEDICARE SUPPLEMENT",
         "lines": [ln("99213", 150, 0, [("CO", "96", 150)], lcn="1", rmk=("MA18",))]}])
    item(store, signal="DENIED_NONCOVERED", carc="96", rarc="MA18", payer_name=MEDICARE, payer_group=MCARE, payer_kind="medicare",
         payment_date=PAY, appeal_deadline=OWN, deadline_basis=MBASIS, line_key=line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk)
    medicaid_answer(store, pcn=F.claim_id(1, sub=2), status="1", received="2026-04-20", paid_on="2026-04-24")
    assert "(a crossover)" not in state(store, "2026-06-15")["state_basis"]


def test_a_bill_the_practice_sent_to_the_other_payer_is_a_rebill_even_after_medicares_crossover(store):
    medicare_denial(store)                                  # MA07 and the crossover carrier on Medicare's remittance
    send_837(store, day="2026-03-30", payer=MEDICAID, payer_id="IHCP1")
    medicaid_answer(store, received="2026-04-01", paid_on="2026-04-03")
    st = state(store, "2026-06-15")
    assert st["rule"] == "medicare_open"
    assert "Rebilled to Medicaid IN" in st["state_basis"] and "(a crossover)" not in st["state_basis"]


@pytest.mark.parametrize("payer,payer_id,freq", [(MEDICAID, "IHCP1", "8"), ("BLUE CROSS TEST", "00660", "1")])
def test_a_void_or_a_bill_to_a_third_payer_leaves_the_crossover_named(store, payer, payer_id, freq):
    medicare_denial(store)
    send_837(store, day="2026-03-30", payer=payer, payer_id=payer_id, freq=freq)
    medicaid_answer(store, received="2026-04-01", paid_on="2026-04-03")
    assert "(a crossover)" in state(store, "2026-06-15")["state_basis"]


def test_ma07_fits_only_a_medicaid_plans_answer(store):
    medicare_denial(store, crossover=None, rmk=("MA07",))
    medicaid_answer(store, payer="BLUE CROSS TEST", cfi="12", status="1")
    st = state(store, "2026-06-15")
    assert st["rule"] == "medicare_open" and "(a crossover)" not in st["state_basis"]


def test_a_long_payer_name_keeps_the_open_words_whole_inside_300_characters(store):
    medicare_denial(store, crossover=None, rmk=())
    medicaid_answer(store, pcn=F.claim_id(1, sub=2), status="1", received="2026-04-20", paid_on="2026-04-24",
                    payer="UNITED HEALTHCARE COMMUNITY PLAN OF INDIANA HOOSIER HEALTHWISE MEDICAID TEST")
    st = state(store, "2026-05-01")
    b = st["state_basis"]
    assert st["rule"] == "medicare_open" and len(b) <= 300 and "Medicare's denial still stands" in b, b
    assert b.rstrip().endswith("2026") or b.rstrip().endswith("2027"), b


# ------------------------------------------------------------------------------------- the step, with the other payer's window open
def test_in_the_reopening_phase_the_step_never_says_window_closed_while_the_other_payers_window_is_open(store):
    """person-1: CO-50; the claim reached Medicaid late (received Jul 15, denied CO-208 Jul 20: its window to Sep 18).
    Aug 5: Medicare's redetermination has closed, only its reopening (to Mar 28, 2027) is open. The step names Medicaid's
    answer and its date, never "window closed", and is dated by the nearer window."""
    medicare_denial(store, reason=("CO", "50"), signal="DENIED_MEDICAL_NECESSITY", crossover=None, rmk=())
    medicaid_answer(store, pcn=F.claim_id(1, sub=2), status="1", received="2026-07-15", paid_on="2026-07-20")
    out = explain(store, "2026-08-05")
    st, ns = out["state"], out["next_step"]
    aw = st["answer_window"]["date"]
    assert aw == "2026-09-18" and st["rule"] == "medicare_open"
    assert '"window closed"' not in ns["action"] and "Medicaid IN" in ns["action"] and "Sep 18, 2026" in ns["action"], ns["action"]
    assert ns["deadline"] == aw


def test_a_crossover_to_a_supplement_in_the_reopening_phase_never_says_window_closed(store):
    """person-1, the private copy's class: a CO-50 crossover (MA18) to a commercial plan that answered OA-23 on Apr 3
    (its window to Apr 3, 2028). Aug 5: the reopening phase. Once the reopening closes the same item works the plan's
    answer until Apr 3, 2028, so that window is open the whole time."""
    medicare_denial(store, reason=("CO", "50"), signal="DENIED_MEDICAL_NECESSITY", crossover="BLUE CROSS TEST", rmk=("MA18",))
    medicaid_answer(store, payer="BLUE CROSS TEST", cfi="12", reason=("OA", "23"), status="4")
    mid, after = explain(store, "2026-08-05"), explain(store, "2027-03-29")
    assert mid["state"]["rule"] == "medicare_open" and after["state"]["rule"] == "work_answered"
    assert '"window closed"' not in mid["next_step"]["action"], mid["next_step"]["action"]
    assert mid["next_step"]["deadline"] == REOPEN       # the reopening comes before the plan's window


def test_after_medicares_windows_the_step_names_the_payer_that_answered(store):
    """person-5: CO-96 (window Jul 31); Medicaid received the claim Jul 15 and denied it CO-208 on Jul 20 (window Sep 18).
    Aug 5: Medicare's last window has closed, so the item works Medicaid's answer, and the step names Medicaid."""
    medicare_denial(store, crossover=None, rmk=())
    medicaid_answer(store, pcn=F.claim_id(1, sub=2), status="1", received="2026-07-15", paid_on="2026-07-20")
    out = explain(store, "2026-08-05")
    st, ns = out["state"], out["next_step"]
    assert st["rule"] == "work_answered"
    assert "Medicaid IN" in ns["action"] and not ns["action"].startswith("Medicare KY"), ns["action"]


def test_a_state_stored_by_the_old_rule_is_never_shown_over_the_new_rules_step(tmp_path):
    """person-6: the store (and the dashboard's copy) hold the state the last analysis stored by the old rule (Work now,
    work_answered, block 'answered'); the page reads it with the new code until the next analysis."""
    from tests.test_states import new_store
    from tests.test_story import dashboard_copy
    s = new_store(str(tmp_path / "store.sqlite"))
    medicare_denial(s, reason=("CO", "50"), signal="DENIED_MEDICAL_NECESSITY", crossover=None, rmk=())
    medicaid_answer(s, pcn=F.claim_id(1, sub=2), status="1", received="2026-07-15", paid_on="2026-07-20")
    s.conn.execute("UPDATE findings SET work_state='work_now', state_rule='work_answered', appeal_block='answered', state_basis=?",
                   ("Rebilled to Medicaid IN: it received the claim on Jul 15, 2026 (its answer of Jul 20, 2026); the payer answered "
                    "on Jul 20, 2026 (answered CO-208): work its answer",))
    s.conn.commit()
    copy = dashboard_copy(s, tmp_path)
    try:
        for conn in (s.conn, copy.conn):
            out = story.explain(conn, "F1", ledger=None, today="2026-07-25")
            said_answer = "work its answer" in out["verdict"]["sentence"]
            assert not (said_answer and out["next_step"]["route"] == "appeal"), (out["verdict"]["sentence"], out["next_step"]["action"])
    finally:
        copy.close()
        s.close()


# ------------------------------------------------------------------------------------- the weekly self-audit
def _save_states(s, today):
    """What detection's save writes for each item (detect._set_states)."""
    for f in [dict(r) for r in s.conn.execute("SELECT * FROM findings")]:
        st = states.state_of(s.conn, f, today=today)
        late = st.get("late_window") or {}
        s.conn.execute("""UPDATE findings SET work_state=?, state_rule=?, state_basis=?, follow_up_on=?, appeal_block=?, closes_on=?,
                          late_until=?, late_kind=? WHERE finding_id=?""",
                       (st["work_state"], st["rule"], (st.get("state_basis") or "")[:300] or None, st.get("follow_up_on"),
                        st.get("appeal_block"), (st.get("last_window") or {}).get("date"), late.get("date"), late.get("process"),
                        f["finding_id"]))
    s.conn.commit()


@pytest.mark.parametrize("answered", [True, False])
def test_the_self_audit_never_calls_an_item_a_later_window_keeps_open_expired(store, monkeypatch, tmp_path, answered):
    """money-3: a CO-50 Medicare denial on Aug 20, past its redetermination and inside its reopening (to Mar 28, 2027):
    medicare_open when Medicaid answered the crossover, open_late when nobody did. Either is open, never 'expired'."""
    monkeypatch.setenv("REMITWATCH_TZ", "America/New_York")
    monkeypatch.setenv("REMITWATCH_TMP", str(tmp_path))
    medicare_denial(store, reason=("CO", "50"), signal="DENIED_MEDICAL_NECESSITY",
                    **({} if answered else {"crossover": None, "rmk": ()}))
    if answered:
        medicaid_answer(store)
    _save_states(store, "2026-08-20")
    r = store.conn.execute("SELECT work_state, state_rule, closes_on FROM findings WHERE finding_id='F1'").fetchone()
    assert tuple(r) == ("work_now", "medicare_open" if answered else "open_late", REOPEN)
    wasted = {w["finding_id"]: w["reason"] for w in selfcheck._precision(store.conn, "2026-08-20")}
    assert "F1" not in wasted, wasted


# ------------------------------------------------------------------------------------- docs and the second payer's own items
def test_the_docs_say_what_the_next_step_is_and_what_happens_to_the_other_payers_window():
    ops = open(os.path.join(os.getcwd(), "docs", "OPERATIONS.md"), encoding="utf-8").read()
    assert "Medicare's own last window is open" in ops and "Medicare Advantage included" in ops
    assert "the one Medicare's answer takes for its reason" in ops and "short payment Medicare made is kept open" in ops
    assert "the other payer's answer is named beside it" in ops


def test_a_second_payers_own_item_never_takes_the_medicare_rule(store):
    """sr-1 (no live item reaches this: the hardening): a second payer item whose money is the second payer's share keeps
    the second payer's own path, never Medicare's appeal."""
    tk = remit(store, trace=F.check_no(1), paid_on=PAY, payer=MEDICARE, claims=[
        {"pcn": F.claim_id(1), "cfi": "MB", "received": "2026-03-05",
         "lines": [ln("99213", 150, 72, [("CO", "45", 60), ("PR", "2", 18)], lcn="1", allowed=90)]}])
    item(store, signal="SECONDARY_NOT_BILLED", category="denial", actionable="review", carc=None, payer_name=MEDICARE,
         payer_group=MCARE, payer_kind="medicare", paid_cents=7200, allowed_cents=9000, expected_cents=1800, shortfall_cents=1800,
         payment_date=PAY, appeal_deadline="2027-03-02", deadline_basis="the second payer's filing limit (invented)",
         evidence={"first_payer": MCARE, "second_payer": "Testcare Health", "second_payer_kind": "other", "share": "coinsurance",
                   "patient_share_cents": 1800},
         line_key=line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk)
    remit(store, trace="T2", paid_on="2026-04-24", payer="TESTCARE HEALTH", claims=[
        {"pcn": F.claim_id(1), "status": "4", "cfi": "CI", "received": "2026-04-20", "lines": [ln("99213", 150, 0, [("CO", "16", 150)], lcn="1")]}])
    assert state(store, "2026-05-01")["rule"] != "medicare_open"


# ------------------------------------------------------------------------------------- what break-and-restore found untested
def test_a_plan_with_medicares_filing_indicator_that_is_not_medicare_itself_keeps_the_old_rule(store):
    """A plan whose claims carry Medicare's filing indicator (payer kind medicare) but that is no Medicare contractor
    (codes.NOT_MEDICARE_ITSELF): the owner's "Yes" covers traditional Medicare only."""
    medicare_denial(store, payer="WELLCARE MEDICARE TEST", group="WellCare Medicare", crossover=None, rmk=())
    medicaid_answer(store, pcn=F.claim_id(1, sub=2), status="1", received="2026-04-01", paid_on="2026-04-03")
    st = state(store, "2026-06-15")
    assert (st["work_state"], st["closed_on"]) == ("expired", MEDICAID_CLOSES), st["state_basis"]


def test_a_medicare_advantage_plans_forwarding_marks_never_name_a_crossover(store):
    """Only traditional Medicare's own crossover is named one: a Medicare Advantage plan's remittance with a carrier and
    MA18 keeps the old words, and never the Medicare rule."""
    medicare_denial(store, payer="HUMANA TEST", group="Humana Medicare Advantage", kind="medicare_advantage",
                    crossover="AARP MEDICARE SUPPLEMENT", rmk=("MA18",))
    medicaid_answer(store, payer="BLUE CROSS TEST", cfi="12", status="1")
    st = state(store, "2026-06-15")
    assert st["rule"] != "medicare_open" and "(a crossover)" not in st["state_basis"], (st["rule"], st["state_basis"])


def test_claim_status_19_naming_a_supplement_never_names_medicaids_answer_to_the_same_claim(store):
    """sr-6b with the same claim number (no later submission): status 19 with the carrier named counts for that carrier
    only, so Medicaid's answer is not Medicare's crossover."""
    tk = remit(store, trace=F.check_no(1), paid_on=PAY, payer=MEDICARE, claims=[
        {"pcn": F.claim_id(1), "cfi": "MB", "received": "2026-03-05", "status": "19", "crossover": "AARP MEDICARE SUPPLEMENT",
         "lines": [ln("99213", 150, 0, [("CO", "96", 150)], lcn="1", rmk=("MA18",))]}])
    item(store, signal="DENIED_NONCOVERED", carc="96", rarc="MA18", payer_name=MEDICARE, payer_group=MCARE, payer_kind="medicare",
         payment_date=PAY, appeal_deadline=OWN, deadline_basis=MBASIS, line_key=line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk)
    medicaid_answer(store)
    st = state(store, "2026-06-15")
    assert st["rule"] == "medicare_open" and "(a crossover)" not in st["state_basis"], st["state_basis"]


def test_the_route_card_asks_the_payer_that_answered_about_its_own_claim(store):
    """person-5: once Medicare's windows have closed, the item works Medicaid's answer, and the card is Medicaid's, for
    the claim Medicaid answered."""
    medicare_denial(store, crossover=None, rmk=())
    medicaid_answer(store, pcn=F.claim_id(1, sub=2), status="1", received="2026-07-15", paid_on="2026-07-20")
    out = explain(store, "2026-08-05")
    card = routes.card(store.conn, "F1", explain=out, today="2026-08-05")
    assert out["state"]["rule"] == "work_answered" and card, (out["state"]["rule"], out["next_step"]["route"])
    assert card["payer_group"] == "Medicaid IN", card["payer_group"]


def test_the_step_that_works_a_crossovers_answer_says_medicare_sent_the_claim_on(store):
    """person-5: the answer came on Medicare's crossover (MA07 and the carrier), so the step never says somebody sent it."""
    medicare_denial(store)
    medicaid_answer(store, received="2026-07-15", paid_on="2026-07-20")
    out = explain(store, "2026-08-05")
    assert out["state"]["rule"] == "work_answered", out["state"]["state_basis"]
    assert "the claim Medicare sent on (a crossover)" in out["next_step"]["action"], out["next_step"]["action"]


def test_a_cut_basis_keeps_three_dots_where_a_sentence_ends_after_it():
    assert story._clean("Medicare KY denied it on Mar 28, 2026 for a reason cut short.... Work now") == \
        "Medicare KY denied it on Mar 28, 2026 for a reason cut short... Work now"
    assert story._clean("One sentence.. Two") == "One sentence. Two"


def test_words_too_long_in_every_form_are_cut_between_two_words():
    """_fit's last resort, when even the shortest words are longer than the 300 characters the state keeps."""
    full, short = "first " * 70, "Medicare KY (CGS J15) denied it on Mar 28, 2026 " * 8
    got = states._fit(full, short)
    assert len(got) <= 300 and got.startswith("Medicare KY") and short.startswith(got) and short[len(got)] == " ", got
