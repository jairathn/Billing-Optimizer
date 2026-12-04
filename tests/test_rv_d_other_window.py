"""Review D: another payer's answer window is counted without that payer's own facts (invented data only)."""
from __future__ import annotations

from remitwatch import codes, states
from tests import ema_fixtures as F
from tests.test_states import _env, item, line_key, ln, remit  # noqa: F401
from tests.test_scoreboard_year import store  # noqa: F401

KYMCD, KYMCD_G = "KY MEDICAID TEST", "Medicaid KY"
ANTHEM_KY_MCD = "ANTHEM KENTUCKY MEDICAID TEST"        # Anthem's Kentucky Medicaid plan (the name says Kentucky)


def _state(s, today):
    f = dict(s.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    return states.state_of(s.conn, f, today=today)


def test_a_rebilled_claims_kentucky_medicaid_plan_answer_keeps_its_own_window(store):
    """Kentucky Medicaid (fee-for-service) denied the line on Mar 28, 2026 because the member is in a managed care plan
    (CO-24); the practice sent the claim to that plan, Anthem's Kentucky Medicaid plan, which received it May 20 and denied it
    Jun 1 (CO-96). Anthem's Kentucky Medicaid manual gives 90 days from the remittance (Aug 30), and KRS 205.534 120 days
    from receipt (Oct 4, 2026). On Aug 15 that answer can still be disputed: the item must stay in Work now. The rule C60
    closes it once the other payer's window has closed, and states._follow counts that window with no facts of that payer
    (facts = {} for another payer), so codes.appeal_rule reads 'Anthem / BCBS Medicaid' with no state: Indiana's 60 days
    (Jul 31). The item expires on Aug 1, two months before Kentucky's window closes."""
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-28", payer=KYMCD, claims=[
        {"pcn": F.claim_id(1), "cfi": "MC", "received": "2026-03-05",
         "lines": [ln("99213", 150, 0, [("CO", "24", 150)], lcn="1")]}])
    item(store, signal="DENIED_OTHER", carc="24", payer_name=KYMCD, payer_group=KYMCD_G, payer_kind="medicaid",
         payment_date="2026-03-28", appeal_deadline="2027-03-02", deadline_basis="12 months from the date of service",
         line_key=line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk)
    remit(store, trace="T2", paid_on="2026-06-01", payer=ANTHEM_KY_MCD, claims=[
        {"pcn": F.claim_id(1, sub=2), "status": "4", "cfi": "MC", "received": "2026-05-20",
         "lines": [ln("99213", 150, 0, [("CO", "96", 150)], lcn="1")]}])
    # what the plan's own rule says, read with the plan's name (as every other call site reads it)
    r = codes.appeal_rule("Anthem / BCBS Medicaid", "medicaid", payer_name=ANTHEM_KY_MCD)
    assert codes.window_end("2026-06-01", r) == "2026-08-30" and codes.legal_deadline("2026-06-01", r) == "2026-10-04"
    st = _state(store, "2026-08-15")
    assert st["work_state"] == "work_now", (st["work_state"], st.get("closed_on"), st["state_basis"])
    assert (st.get("answer_window") or {}).get("date") == "2026-10-04", st.get("answer_window")


def test_a_rebilled_claims_kentucky_managed_care_answer_keeps_the_statutes_120_days(store):
    """The same with another Kentucky managed care plan (its name says Kentucky): KRS 205.534(1)(d)1 gives 120 days from
    receipt of the denial, Oct 4, 2026 for a Jun 1 answer (codes.APPEAL_RULES, the Kentucky managed care row). Read with no
    facts, the plan's group falls to the 90-day Medicaid default (Aug 30) with no last day of its own: on Sep 10 the item
    is expired while the statute's window is open."""
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-28", payer=KYMCD, claims=[
        {"pcn": F.claim_id(1), "cfi": "MC", "received": "2026-03-05",
         "lines": [ln("99213", 150, 0, [("CO", "24", 150)], lcn="1")]}])
    item(store, signal="DENIED_OTHER", carc="24", payer_name=KYMCD, payer_group=KYMCD_G, payer_kind="medicaid",
         payment_date="2026-03-28", appeal_deadline="2027-03-02", deadline_basis="12 months from the date of service",
         line_key=line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk)
    mco = "MOLINA HEALTHCARE OF KENTUCKY"
    remit(store, trace="T2", paid_on="2026-06-01", payer=mco, claims=[
        {"pcn": F.claim_id(1, sub=2), "status": "4", "cfi": "MC", "received": "2026-05-20",
         "lines": [ln("99213", 150, 0, [("CO", "96", 150)], lcn="1")]}])
    g, k = codes.payer_group_kind(mco, "MC")
    r = codes.appeal_rule(g, k, payer_name=mco)
    assert codes.legal_deadline("2026-06-01", r) == "2026-10-04", (g, k, r["label"][:80])
    st = _state(store, "2026-09-10")
    assert st["work_state"] == "work_now", (st["work_state"], st.get("closed_on"), st["state_basis"])


def test_what_a_kentucky_medicaid_plan_still_owes_as_secondary_keeps_its_own_window(store):
    """The owner's decision 3 (states._second_role_short): Anthem's Kentucky Medicaid plan denied the line as primary, then
    paid it as the second payer on Jun 1, 2026, $50.00 less than it owes in that role. The rest is worked until the window
    to dispute that answer closes: Kentucky's 90 days (Aug 30) and KRS 205.534's 120 days from receipt (Oct 4). The code
    reads the item's payer rule with no facts (appeal_rule(group, kind)): Indiana's 60 days, so it expires on Aug 1."""
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-28", payer=ANTHEM_KY_MCD, claims=[
        {"pcn": F.claim_id(1), "cfi": "MC", "received": "2026-03-05",
         "lines": [ln("99213", 150, 0, [("CO", "96", 150)], lcn="1")]}])
    item(store, signal="DENIED_NONCOVERED", carc="96", payer_name=ANTHEM_KY_MCD, payer_group="Anthem / BCBS Medicaid",
         payer_kind="medicaid", payment_date="2026-03-28", appeal_deadline="2026-06-26", deadline_basis="90 days",
         legal_deadline="2026-07-31", line_key=line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk,
         evidence={"second_role": {"left_cents": 5000, "date": "2026-06-01",
                                   "text": "Paid as the second payer on Jun 1, 2026, $50.00 less than it owes in that role"}})
    st = _state(store, "2026-08-15")
    assert (st["work_state"], st["rule"]) == ("work_now", "second_role_short"), (st["work_state"], st.get("closed_on"), st["state_basis"])
