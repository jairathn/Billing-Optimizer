"""
Work already done, the patient's side, and Medicare's reopening (the item-by-item review of 1 Dec 2026, clusters K6, K7
and K11): the billers must never open an item a person already worked, a payer already settled or the patient owes.

K6. A Medicare medical-necessity denial gets the one-year reopening of a clerical error (42 CFR 405.980) only when its
    reason can be clerical. Never when a remark says the records were reviewed or missing (M25, M127 and the like), nor
    when the denial is Medicare's own re-adjudication after it paid the line (a post-payment review). A supplement that
    only followed Medicare's answer (OA-23) has nothing of its own to dispute once Medicare's windows close.
K7. A person's work on file makes the item wait for the payer's answer to that work; a person's later follow-up date in
    EMA holds it; a rebill's answer is found whatever payer group or claim id it came under.
K11. A whole claim the payer put on the patient goes to the patient's side; a processing that applied the allowed amount
    to the patient's deductible, coinsurance or copay settles the claim; a paper answer EMA posted answers a claim.

Every patient, claim, payer and amount is invented (the builders of tests/test_states.py). Each test runs on the server's
file store and on the compact in-memory image the serverless site builds (the store fixture of test_scoreboard_year).
"""
from __future__ import annotations

import datetime as dt

from remitwatch import codes, states, story
from tests import ema_fixtures as F
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_states import SVC, S, _env, item, line_key, ln, remit  # noqa: F401  (_env: the readers' settings)
from tests.test_story import plain

MEDICARE, MCARE = "KY MEDICARE TEST", "Medicare KY (CGS J15)"
SUPPLEMENT = "BLUE CROSS TEST"          # Anthem / BCBS, here as Medicare's supplement (a crossover)
MBASIS = codes.APPEAL_DEFAULTS["medicare"][1]


def d(n: int) -> str:
    """The day n days after the date of service (S, Mar 2, 2026)."""
    return (SVC + dt.timedelta(days=n)).isoformat()


def state(s, today: str, fid: str = "F1") -> dict:
    f = dict(s.conn.execute("SELECT * FROM findings WHERE finding_id=?", (fid,)).fetchone())
    return states.state_of(s.conn, f, today=today)


def medicare_item(s, tk: str, *, rarc: str | None, pay: str, i: int = 0, code: str = "Q4205", charge: int = 1000) -> dict:
    """The item: Medicare's CO-50 answer of the line (claim i of the remittance tk), its deadline 120 days after it."""
    return item(s, signal="DENIED_MEDICAL_NECESSITY", carc="50", rarc=rarc, procedure_code=code, billed_code=code,
                charge_cents=charge * 100, expected_cents=charge * 100, shortfall_cents=charge * 100, payer_name=MEDICARE,
                payer_group=MCARE, payer_kind="medicare", payment_date=pay,
                appeal_deadline=(dt.date.fromisoformat(pay) + dt.timedelta(days=120)).isoformat(), deadline_basis=MBASIS,
                line_key=line_key(s, tk, i=i), claim_key=f"{tk}-{i}", transaction_key=tk)


def paid_then_reviewed(s, *, rmk=("M25",), crmk=(), crossover=None, code="Q4205", charge=1000, paid=784) -> str:
    """Medicare paid the line on day 30, reversed that payment on day 300 after a review of the records and answered it
    again CO-50, then recouped the money (PLB FB the same day, WO on day 320). Returns the day-300 remittance's key."""
    pcn = F.claim_id(1)
    share = charge - paid - 16
    remit(s, trace=F.check_no(1), paid_on=d(30), payer=MEDICARE, claims=[
        {"pcn": pcn, "cfi": "MB", "received": d(5), "crossover": crossover,
         "lines": [ln(code, charge, paid, [("PR", "2", share), ("CO", "253", 16)], allowed=charge, lcn="1")]}])
    tk = remit(s, trace=F.check_no(2), paid_on=d(300), payer=MEDICARE, plb=[("FB", pcn, -paid)], claims=[
        {"pcn": pcn, "status": "22", "cfi": "MB", "received": d(5),
         "lines": [ln(code, -charge, -paid, [("PR", "2", -share), ("CO", "253", -16)], allowed=-charge, lcn="1")]},
        {"pcn": pcn, "cfi": "MB", "received": d(275), "crossover": crossover,
         "lines": [ln(code, charge, 0, [("CO", "50", charge)], lcn="1", rmk=rmk)]}])
    remit(s, trace=F.check_no(3), paid_on=d(320), payer=MEDICARE, plb=[("WO", pcn, paid)], claims=[])
    return tk


# ============================================================================================================ K6
def test_k6_a_records_review_after_payment_expires_when_the_redetermination_window_closes(store):
    """The review's case (8 items, $29,699 of skin substitutes): Medicare paid, reversed the payment after reviewing the
    records and answered CO-50 with M25, then recouped. The redetermination window (120 days, its own limit 125) closed on
    day 425. A reopening fixes a clerical error only, so on day 430 nothing is left: expired, never 'open late'."""
    tk = paid_then_reviewed(store)
    medicare_item(store, tk, rarc="M25", pay=d(300), i=1)
    inside = state(store, d(410))
    assert (inside["work_state"], inside["rule"]) == ("work_now", "open"), inside["state_basis"]
    st = state(store, d(430))
    assert (st["work_state"], st["rule"]) == ("expired", "expired"), st["state_basis"]
    assert st["closed_on"] < d(430) and "reopening" not in st["state_basis"]
    assert not [w for w in states.windows(dict(store.conn.execute("SELECT * FROM findings").fetchone()))
                if w["process"] == "reopening"]


def test_k6_a_missing_records_m127_get_no_reopening_without_any_payment_before(store):
    """M127 (the records Medicare asked for never came): a redetermination with the records is the only route; once its
    window closed the item is expired, whatever a reopening's year would say."""
    tk = remit(store, trace=F.check_no(1), paid_on=d(30), payer=MEDICARE, claims=[
        {"pcn": F.claim_id(1), "cfi": "MB", "received": d(5), "lines": [ln("Q4205", 1000, 0, [("CO", "50", 1000)], lcn="1",
                                                                            rmk=("M127",))]}])
    medicare_item(store, tk, rarc="M127", pay=d(30))
    st = state(store, d(160))
    assert (st["work_state"], st["rule"]) == ("expired", "expired"), st["state_basis"]


def test_k6_a_a_post_payment_re_adjudication_gets_no_reopening_even_with_no_records_remark(store):
    """Medicare reversed its own payment and denied the line again (MA01 alone, no M25): its review of the paid claim is
    no clerical error either."""
    tk = paid_then_reviewed(store, rmk=("MA01",))
    medicare_item(store, tk, rarc="MA01", pay=d(300), i=1)
    st = state(store, d(430))
    assert (st["work_state"], st["rule"]) == ("expired", "expired"), st["state_basis"]


def test_k6_a_a_diagnosis_remark_keeps_the_reopening(store):
    """M76 (a missing or invalid diagnosis): a corrected diagnosis is a clerical fix, so the reopening's year stands
    (C24), and so it does for a CO-50 with no remark at all (the 29 Nov Medicare rule's own tests)."""
    for rmk in (("M76",), ()):
        tk = remit(store, trace=F.check_no(1), paid_on=d(30), payer=MEDICARE, claims=[
            {"pcn": F.claim_id(1), "cfi": "MB", "received": d(5),
             "lines": [ln("Q4205", 1000, 0, [("CO", "50", 1000)], lcn="1", rmk=rmk)]}])
        medicare_item(store, tk, rarc=",".join(rmk) or None, pay=d(30))
        st = state(store, d(160))
        assert (st["work_state"], st["rule"]) == ("work_now", "open_late"), (rmk, st["state_basis"])
        assert st["late_window"]["process"] == "reopening"
        store.conn.execute("DELETE FROM findings")
        for t in ("transactions", "claims", "lines", "adjustments", "remarks", "plb"):
            store.conn.execute(f"DELETE FROM {t}")
        store.conn.commit()


def test_k6_a_the_argument_offers_no_reopening_for_a_records_review(store):
    """The appeal's words follow the same rule: a records review is answered with the records, never with a reopening."""
    tk = paid_then_reviewed(store)
    medicare_item(store, tk, rarc="M25", pay=d(300), i=1)
    out = story.explain(store.conn, "F1", ledger=None, today=d(310))
    plain(out)
    assert out["next_step"]["route"] == "appeal"
    assert "reopening" not in repr(out["next_step"]).lower(), out["next_step"]


def supplement_followed(s, *, own_reason=("OA", "23")) -> str:
    """Medicare paid on day 16 and crossed the claim to the supplement (MA18), which paid the 20% as second payer; Medicare
    reversed its payment on day 258 after a records review (CO-50, M25) and crossed that over too; the supplement reversed
    its share on day 261 and answered with only `own_reason` for the whole charge. Returns Medicare's day-258 remittance."""
    pcn = F.claim_id(1)
    remit(s, trace=F.check_no(1), paid_on=d(16), payer=MEDICARE, claims=[
        {"pcn": pcn, "cfi": "MB", "received": d(2), "crossover": SUPPLEMENT,
         "lines": [ln("Q4259", 1000, 784, [("PR", "2", 200), ("CO", "253", 16)], allowed=1000, lcn="1", rmk=())]}])
    remit(s, trace=F.check_no(4), paid_on=d(21), payer=SUPPLEMENT, claims=[
        {"pcn": pcn, "status": "2", "cfi": "13", "received": d(17),
         "lines": [ln("Q4259", 1000, 200, [("OA", "23", 800)], allowed=200, lcn="1")]}])
    tk = remit(s, trace=F.check_no(2), paid_on=d(258), payer=MEDICARE, plb=[("FB", pcn, -784)], claims=[
        {"pcn": pcn, "status": "22", "cfi": "MB", "received": d(2),
         "lines": [ln("Q4259", -1000, -784, [("PR", "2", -200), ("CO", "253", -16)], allowed=-1000, lcn="1")]},
        {"pcn": pcn, "cfi": "MB", "received": d(229), "crossover": SUPPLEMENT,
         "lines": [ln("Q4259", 1000, 0, [("CO", "50", 1000)], lcn="1", rmk=("M25", "MA18"))]}])
    remit(s, trace=F.check_no(5), paid_on=d(261), payer=SUPPLEMENT, claims=[
        {"pcn": pcn, "status": "22", "cfi": "13", "received": d(17),
         "lines": [ln("Q4259", -1000, -200, [("OA", "23", -800)], allowed=-200, lcn="1")]},
        {"pcn": pcn, "status": "1", "cfi": "13", "received": d(259),
         "lines": [ln("Q4259", 1000, 0, [(own_reason[0], own_reason[1], 1000)], lcn="1")]}])
    return tk


def test_k6_b_a_supplement_that_only_followed_medicares_answer_leaves_nothing_once_medicares_window_closed(store):
    """The review's two supplement cases: the supplement reversed its 20% and answered OA-23 (the prior payer's
    adjudication) after Medicare's records review. While Medicare's redetermination is open the item is Medicare's own
    denial (the 29 Nov rule); after it closed (day 383) the supplement's answer has nothing of its own to dispute."""
    tk = supplement_followed(store)
    medicare_item(store, tk, rarc="M25", code="Q4259", pay=d(258), i=1)
    early = state(store, d(300))
    assert (early["work_state"], early["rule"]) == ("work_now", "medicare_open"), early["state_basis"]
    st = state(store, d(400))
    assert (st["work_state"], st["rule"]) == ("expired", "expired"), st["state_basis"]
    assert st["closed_on"] <= d(383) and "OA-23" in st["state_basis"]


def test_k6_b_a_supplement_answer_with_a_reason_of_its_own_is_still_worked_after_medicares_window(store):
    """Control: the supplement answered with its own reason (CO-197, no authorization): that answer is worked while its
    own window is open, as the 29 Nov rule says."""
    tk = supplement_followed(store, own_reason=("CO", "197"))
    medicare_item(store, tk, rarc="M25", code="Q4259", pay=d(258), i=1)
    st = state(store, d(400))
    assert (st["work_state"], st["rule"]) == ("work_now", "work_answered"), st["state_basis"]
