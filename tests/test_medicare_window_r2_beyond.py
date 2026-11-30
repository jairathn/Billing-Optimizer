"""
Second review of the Medicare rule (wip/medicare-window, def6d5f..46e60b2), lens "beyond Medicare": the fix commit changed
code every item runs through (story._state_of, story._call_step, routes.card, states._follow's answers). Each test is one
finding and fails on 46e60b2 for the reason its docstring gives.

Every patient, claim, payer and amount is invented (the builders of tests/test_states.py, tests/test_medicare_window.py and
tests/ema_fixtures.py).
"""
from __future__ import annotations

import datetime as dt

from remitwatch import routes, states, story
from tests import ema_fixtures as F
from tests.test_medicare_window import MEDICARE, OWN, medicaid_answer, medicare_denial
from tests.test_scoreboard_year import store  # noqa: F401  (the file store and the compact image)
from tests.test_states import _env, adj, charge, denied, item, later, line_key, ln, load, pay, remit  # noqa: F401
from tests.test_states import ledger  # noqa: F401  (EMA's posting ledger, a fixture)

D = dt.date


def explain(conn, today):
    return story.explain(conn, "F1", ledger=None, today=today)


def save_states(s, today):
    """What detection's save writes for each item (detect._set_states), as the last analysis left it."""
    for f in [dict(r) for r in s.conn.execute("SELECT * FROM findings")]:
        st = states.state_of(s.conn, f, today=today)
        late = st.get("late_window") or {}
        s.conn.execute("""UPDATE findings SET work_state=?, state_rule=?, state_basis=?, follow_up_on=?, appeal_block=?, closes_on=?,
                          late_until=?, late_kind=? WHERE finding_id=?""",
                       (st["work_state"], st["rule"], (st.get("state_basis") or "")[:300] or None, st.get("follow_up_on"),
                        st.get("appeal_block"), (st.get("last_window") or {}).get("date"), late.get("date"), late.get("process"),
                        f["finding_id"]))
    s.conn.commit()


# ------------------------------------------------------------------------------- 1. story._state_of: a rule that moved with time
def test_an_item_past_its_own_target_is_dated_by_the_window_still_open_until_the_next_analysis(store, tmp_path):
    """A commercial denial (Anthem / BCBS, CO-50, remittance Mar 28): our target May 1, the payer's dispute window open
    until Mar 28, 2028. The last analysis ran Apr 25 and stored Work now, rule "open". On May 10 nobody has run one since
    (Vercel analyses only on a press; the server only when data changed): the live rule is "open_late", same state.
    The panel must date the step by the window still open, and the appeal may go (bulk included). 46e60b2 shows the
    stored rule instead: "By May 1, 2026" (passed), no late words, appeal_ok False, on the store and on the dashboard's copy."""
    from tests.test_story import dashboard_copy
    tk = denied(store, reason=("CO", "50"), paid_on="2026-03-28", received="2026-03-05")
    item(store, signal="DENIED_MEDICAL_NECESSITY", carc="50", payment_date="2026-03-28", appeal_deadline="2026-05-01",
         deadline_basis="our target", line_key=line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk)
    save_states(store, "2026-04-25")
    assert tuple(store.conn.execute("SELECT work_state, state_rule FROM findings").fetchone()) == ("work_now", "open")
    copy = dashboard_copy(store, tmp_path)
    try:
        for host, conn in (("store", store.conn), ("dashboard copy", copy.conn)):
            ns = explain(conn, "2026-05-10")["next_step"]
            assert ns["deadline"] == "2028-03-28" and ns["appeal_ok"], (host, ns["deadline"], ns["appeal_ok"], ns["instructions"])
            assert "dispute window is open until Mar 28, 2028" in ns["action"], (host, ns["action"])
    finally:
        copy.close()


# ------------------------------------------------------------------------------- 2. states._follow: EMA's posting is no new answer
def test_emas_posting_of_medicares_own_denial_is_never_a_newer_medicare_answer(store, ledger, tmp_path):
    """The owner's case: Medicare (CO-50, remittance Mar 28) crossed the claim over to Medicaid, which received it Mar 31
    and denied it CO-208 on Apr 3. EMA posted Medicare's $0 remittance and its CO-50 on Apr 2 (its usual lag), under a
    payer name its rules put in Medicare KY's group. That posting repeats the Mar 28 answer; it is no reprocessing.
    Jun 15: Medicare's denial still stands, the redetermination is due Jul 31 (125 days from Mar 28). 46e60b2 (the sr-3
    substitution) takes EMA's posting as "Medicare's own newest answer": work_answered, "the payer answered on Apr 2",
    a step to take it "to the next level", and a deadline of Aug 5 counted from the posting, five days after the real
    limit. The first build (3d5669a) said medicare_open, Jul 31."""
    medicare_denial(store, reason=("CO", "50"), signal="DENIED_MEDICAL_NECESSITY")
    medicaid_answer(store)
    ema_payer, posted = "KENTUCKY MEDICARE TEST", D(2026, 4, 2)
    load(store, ledger, tmp_path, [charge(F.link_no(1), status="Denied", payer=ema_payer, primary=ema_payer),
                                   pay(F.link_no(1), F.check_no(1), 0, payer=ema_payer, posted=posted, primary=ema_payer),
                                   adj(F.link_no(1), "CO-50", 150, payer=ema_payer, posted=posted, primary=ema_payer), later()])
    out = explain(store.conn, "2026-06-15")
    st, ns = out["state"], out["next_step"]
    assert st["rule"] == "medicare_open" and "Medicare's denial still stands" in st["state_basis"], (st["rule"], st["state_basis"])
    assert ns["deadline"] == OWN, (ns["deadline"], ns["action"])


# ------------------------------------------------------------------------------- 3. states._follow: a wrong-payer reason keeps C60
def test_a_medicare_denial_naming_another_payer_works_the_right_payers_answer_until_its_window_closes(store):
    """Design point 5 (unchanged: a Medicare denial with a wrong-payer reason). Medicare denied CO-22 (another payer pays
    first) on Mar 28; the practice billed that plan (Testcare Health, received Apr 10), which denied it CO-16 on Apr 15
    (its window to Oct 12). Medicare answered its own claim again on Apr 12 with the same CO-22. The answer to work is
    the plan's, and the item stays open until the plan's window closes. 46e60b2 substitutes Medicare's Apr 12 repeat
    for every traditional Medicare item (no names_other_payer guard): the step works Medicare's CO-22 again, and on
    Aug 20 the item expires (closed Aug 15, Medicare's window from Apr 12) while the plan's denial can still be disputed."""
    medicare_denial(store, reason=("CO", "22"), signal="DENIED_OTHER", crossover=None, rmk=())
    remit(store, trace="T3", paid_on="2026-04-15", payer="TESTCARE HEALTH", claims=[
        {"pcn": F.claim_id(1, sub=2), "status": "1", "cfi": "CI", "received": "2026-04-10",
         "lines": [ln("99213", 150, 0, [("CO", "16", 150)], lcn="1")]}])
    remit(store, trace="T4", paid_on="2026-04-12", payer=MEDICARE, claims=[
        {"pcn": F.claim_id(1), "status": "1", "cfi": "MB", "received": "2026-03-05",
         "lines": [ln("99213", 150, 0, [("CO", "22", 150)], lcn="1")]}])
    f = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    may = states.state_of(store.conn, f, today="2026-05-01")
    assert (may.get("answered") or {}).get("group") == "Testcare Health", (may.get("answered"), may["state_basis"])
    aug = states.state_of(store.conn, f, today="2026-08-20")
    assert (aug["work_state"], aug["rule"]) == ("work_now", "work_answered"), (aug["work_state"], aug.get("closed_on"), aug["state_basis"])


# ------------------------------------------------------------------------------- 4. routes.card and the step: half a switch
def test_the_card_and_the_step_for_another_payers_answer_carry_that_payers_codes_and_claim_number(store):
    """A commercial denial for any payer, not only Medicare: Anthem / BCBS denied CO-27 (coverage ended, its claim number
    PCN-A); the practice billed Testcare Health (its claim OTHERCLAIM-9, received Apr 10), which denied it CO-16 on
    Apr 15. May 1, work_answered on Testcare's answer. 46e60b2 switches the card and the step to Testcare (its name, its
    claim number and remittance date) but keeps Anthem's line: Copy all hands Testcare "Denial codes: CO-27", and the step
    says "Testcare Health answered ... Have ready: ... the payer's claim number PCN-A, the denial codes CO-27"."""
    tk = denied(store, reason=("CO", "27"), paid_on="2026-03-28", received="2026-03-05")
    item(store, signal="DENIED_OTHER", carc="27", payment_date="2026-03-28", appeal_deadline="2026-09-24",
         deadline_basis="the payer's window", line_key=line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk)
    remit(store, trace="T2", paid_on="2026-04-15", payer="TESTCARE HEALTH", claims=[
        {"pcn": F.claim_id(1, sub=2), "status": "1", "cfi": "CI", "received": "2026-04-10", "pccn": "OTHERCLAIM-9",
         "lines": [ln("99213", 150, 0, [("CO", "16", 150)], lcn="1")]}])
    out = explain(store.conn, "2026-05-01")
    assert out["state"]["rule"] == "work_answered" and out["state"]["answered"]["group"] == "Testcare Health"
    card = routes.card(store.conn, "F1", explain=out, today="2026-05-01")
    assert card["payer_group"] == "Testcare Health" and "OTHERCLAIM-9" in card["copy_all"]
    assert "Denial codes: CO-16" in card["copy_all"] and "CO-27" not in card["copy_all"], card["copy_all"]
    ns = out["next_step"]
    have = next(s for s in ns["steps"] if s.startswith("Have ready"))
    assert ns["action"].startswith("Testcare Health") and "PCN-A" not in have and "CO-27" not in have, (ns["action"], have)
