"""The older C-3 and P1 findings of the independent check of 5 Dec 2026 (invented data only): states._resends_837,
states.correction_lost and states.answered_received.

[4] A send of the claim id to another company (the patient's other plan) never gives the payer ids the answering payer
is known by: a later bill to that plan is no resend to the payer that denied, and P1 never takes it for a corrected claim
to the payer. [7] One payer can answer two submissions of a claim id on one day (the original and its replacement, each
with its own received date): each answer is read by itself, and every claim the payer had received by the later date
was answered then.

C-3 cases run the whole detection on both store kinds (tests/test_837_sends.KINDS); the P1 cases decide the state with
states.state_of on both store kinds (the `store` fixture of tests/test_scoreboard_year).
"""
from __future__ import annotations

import pytest

from tests import ema_fixtures as F
from tests.test_837_sends import HUMANA, KINDS, _remits, _store, _visits, clm837, send
from tests.test_837_sends_check import _answered, _states
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_states import ledger, ln, remit  # noqa: F401
from tests.test_sweep_fix import MCARE, MEDICARE, S1, b, p1_sends, p1_world, rows_of, st
from tests.test_sweep_fix import send as send_837

V814 = [("99214", "223.65", "20260814")]


@pytest.mark.parametrize("later_to, state", [("humana", "work_now"), ("anthem", "waiting")],
                         ids=["later_bill_to_the_other_plan", "later_bill_to_the_payer_that_denied"])
@pytest.mark.parametrize("kind", KINDS)
def test_a_later_bill_to_the_other_plan_is_not_a_resend_to_the_payer_that_denied(tmp_path, kind, later_to, state):
    """Anthem's own claim is on file (Aug 20); Anthem received it Sep 13 and denied it CO-16 (payment date Sep 15). The same
    claim id went to Humana, the patient's other plan, on Sep 14, and went again on Sep 19. Humana's payer id is no id
    Anthem is known by, though its first send is dated before Anthem's payment date: a Sep 19 bill to Humana is no resend
    to Anthem, and nobody worked the denial (Work now). Control: a Sep 19 bill to Anthem is the resend, and the denial waits
    for its answer."""
    s = _store(tmp_path, kind)
    send(s, tmp_path, [clm837("CB0000D01C017", V814)], "20260820")
    _remits(s, tmp_path, [_answered("CB0000D01C017", "20260913")], "20260915")
    send(s, tmp_path, [clm837("CB0000D01C017", V814, payer=HUMANA)], "20260914")
    if later_to == "humana":
        send(s, tmp_path, [clm837("CB0000D01C017", V814, payer=HUMANA)], "20260919")
    else:
        send(s, tmp_path, [clm837("CB0000D01C017", V814)], "20260919")
    _remits(s, tmp_path, _visits(), "20260918")
    rows = _states(s)
    assert rows and all(r["work_state"] == state for r in rows), rows
    if state == "waiting":
        assert all("Sent again electronically to Anthem / BCBS on Sep 19, 2026" in r["state_basis"] for r in rows), rows
    else:
        assert all("Sent again" not in (r["state_basis"] or "") for r in rows), rows
    s.close()


@pytest.mark.parametrize("third, state, rule", [
    ((200, "1", "61101", "HUMANA"), "expired", "work_unanswered_expired"),
    ((200, "7", "MCR15", MEDICARE), "work_now", "follow_up_due"),
], ids=["bill_to_the_other_plan_after_the_answer", "corrected_claim_to_medicare_after_the_answer"])
def test_p1_a_bill_to_the_other_plan_is_never_the_corrected_claim_to_the_payer(store, ledger, tmp_path, third, state, rule):  # noqa: F811
    """P1 with a bill to the patient's other plan: Medicare's own claim went on day 22 (received day 24, denied CO-16 on day
    29), the same claim id went to Humana on day 25, before Medicare's answer, and to Humana again on day 200. EMA's claim
    action says a corrected claim was sent; none went to Medicare after its answer, and every window has closed: lost to
    the deadline, the proof naming only Medicare's sends. Humana's payer id is no id Medicare is known by, so the day-200
    bill is no corrected claim at Medicare. Control: a corrected claim to Medicare on day 200 that Medicare never answered
    may still be at the payer: a follow-up."""
    p1_sends(store, ledger, tmp_path, received=24, sends=((22, "1", "MCR15", MEDICARE), (25, "1", "61101", "HUMANA"), third))
    x = st(store, b(520))
    assert (x["work_state"], x["rule"]) == (state, rule), (x["rule"], x["state_basis"])
    if state == "expired":
        text = [r["text"] for r in rows_of(x, "837") if r.get("kind") == "sends"]
        assert text and text[0].startswith(f"837 claim files of this bill to {MCARE}: sent on Jan 28, 2025; none after the answer "
                                           "of Feb 4, 2025"), text


@pytest.mark.parametrize("second_clp09, state", [("7", "work_now"), ("1", "waiting")],
                         ids=["original_and_replacement_answered", "the_original_answered_twice"])
@pytest.mark.parametrize("kind", KINDS)
def test_two_answers_on_one_day_the_replacement_answered_is_not_its_own_resend(tmp_path, kind, second_clp09, state):
    """One 835 (Sep 15) answers the claim id twice, both CO-16: the original, received Sep 10 (its 837 dated Sep 11), and a
    second claim received Sep 13 (its 835's CLP09 says which). The replacement's 837 is dated Sep 14, the day after the
    second receipt. Where the second answer is of a replacement, the Sep 14 file is the claim it answered: both submissions
    were answered and nothing went after, so nobody worked the denials (Work now). Control: where the second answer is of
    an original again, the Sep 14 replacement is no claim the payer answered: a corrected claim sent after the answers,
    and the denials wait for its answer."""
    s = _store(tmp_path, kind)
    send(s, tmp_path, [clm837("CB0000D01C017", V814)], "20260911")
    send(s, tmp_path, [clm837("CB0000D01C017", V814, freq="7")], "20260914")
    _remits(s, tmp_path, [_answered("CB0000D01C017", "20260910"), _answered("CB0000D01C017", "20260913", clp09=second_clp09)],
            "20260915")
    _remits(s, tmp_path, _visits(), "20260918")
    rows = _states(s)
    assert len(rows) >= 2 and all(r["work_state"] == state for r in rows), rows
    if state == "waiting":
        assert all("Sent again electronically to Anthem / BCBS on Sep 14, 2026" in r["state_basis"] for r in rows), rows
    else:
        assert all("Sent again" not in (r["state_basis"] or "") for r in rows), rows
    s.close()


@pytest.mark.parametrize("earlier, state", [("20260820", "work_now"), ("20260908", "waiting")],
                         ids=["older_send_never_answered", "send_within_a_week_of_the_receipt"])
@pytest.mark.parametrize("kind", KINDS)
def test_an_older_send_of_the_claim_id_does_not_make_the_day_after_file_a_resend(tmp_path, kind, earlier, state):
    """[6]: the claim id went to Anthem on `earlier` and was never answered; Anthem received a claim on Sep 13 and denied it
    CO-16 (payment date Sep 15); the claim id went to Anthem again in a file dated Sep 14, the day after that receipt, and
    Anthem gave that file no answer of its own. An Aug 20 send is no likely claim received on Sep 13 (95% of claims on
    file are received within a week of their file): the Sep 14 file is the claim Anthem answered, and nobody worked the
    denial (Work now). Control: a send on Sep 8, within a week of the receipt, may be the claim received on Sep 13, so the
    Sep 14 file reads as sent again and the denial waits for its answer."""
    s = _store(tmp_path, kind)
    send(s, tmp_path, [clm837("CB0000D01C017", V814)], earlier)
    _remits(s, tmp_path, [_answered("CB0000D01C017", "20260913")], "20260915")
    send(s, tmp_path, [clm837("CB0000D01C017", V814)], "20260914")
    _remits(s, tmp_path, _visits(), "20260918")
    rows = _states(s)
    assert rows and all(r["work_state"] == state for r in rows), rows
    if state == "waiting":
        assert all("Sent again electronically to Anthem / BCBS on Sep 14, 2026" in r["state_basis"] for r in rows), rows
    else:
        assert all("Sent again" not in (r["state_basis"] or "") for r in rows), rows
    s.close()


@pytest.mark.parametrize("received, clp09, later, state, rule", [
    (199, "7", (), "expired", "work_unanswered_expired"),
    (199, "1", (), "work_now", "follow_up_due"),
    (198, "7", (), "work_now", "follow_up_due"),
    (199, "7", (150,), "work_now", "follow_up_due"),
], ids=["received_the_day_before_the_file", "answer_of_an_original", "received_two_days_before", "another_send_before_it"])
def test_p1_an_answer_received_the_day_before_the_corrected_claims_file_answers_it(store, ledger, tmp_path, received, clp09,  # noqa: F811
                                                                                   later, state, rule):
    """[5], test_sweep_fix's P1-b with the day-after quirk on the answer side: the corrected claim (a replacement billing
    the service as 88332) is dated day 200, and Medicare's answer of day 230 (CO-16) says it received the claim on day 199,
    the day before (an 837 is dated by the day its file was made). That answer is the corrected claim's: every window has
    closed, lost to the deadline, its proof the send and that answer. Controls, each still a follow-up (the corrected
    claim may still be at the payer): the answer says it answered an original (CLP09 1), or a claim received two days
    before the file, or another corrected claim went to Medicare on day 150, before the day the answer gives (that answer
    may be the earlier claim's)."""
    p1_world(store, ledger, tmp_path)
    for d in later + (200,):
        send_837(store, day=b(d), payer=MEDICARE, payer_id="MCR15", freq="7", code="88332", svc=S1)
    remit(store, trace=F.check_no(3), paid_on=b(230), payer=MEDICARE, claims=[
        {"pcn": F.claim_id(1), "cfi": "MB", "freq": clp09, "received": b(received),
         "lines": [ln("88332", 90.44, 0, [("CO", "16", 90.44)], lcn="1", svc=S1)]}])
    y = st(store, b(520))
    assert (y["work_state"], y["rule"]) == (state, rule), (y["rule"], y["state_basis"])
    if state == "expired":
        assert y["state_basis"].startswith("The payer answered the corrected claim: EMA's claim action says one was sent, and the "
                                           "payer answered the newest one, sent on "), y["state_basis"]


@pytest.mark.parametrize("earlier, own_answer, expect", [
    ("20260820", False, "2026-09-14"),
    ("20260820", True, "2026-09-13"),
    ("20260908", False, "2026-09-13"),
], ids=["older_send_the_file_never_answered_alone", "older_send_the_file_answered_on_its_own", "send_within_a_week"])
@pytest.mark.parametrize("kind", KINDS)
def test_the_claim_the_payer_received_with_an_older_send_of_the_claim_id_on_file(tmp_path, kind, earlier, own_answer, expect):
    """[6], the day the 837s date the claim Anthem received on Sep 13 (answered Sep 15), with a file of the claim id dated
    Sep 14 and an older one dated `earlier`: the Sep 14 file, the claim received, when the older send is more than a week
    before the receipt and Anthem gave the Sep 14 file no answer of its own; the receipt itself when Anthem answered a claim
    of the id it received on Sep 16, after that file (the file was a claim of its own), or when the older send is within a
    week of the receipt (it may be the claim received)."""
    from remitwatch import states
    s = _store(tmp_path, kind)
    send(s, tmp_path, [clm837("CB0000D01C017", V814)], earlier)
    _remits(s, tmp_path, [_answered("CB0000D01C017", "20260913")], "20260915")
    send(s, tmp_path, [clm837("CB0000D01C017", V814)], "20260914")
    if own_answer:
        _remits(s, tmp_path, [_answered("CB0000D01C017", "20260916", carc="18")], "20260917")
    _remits(s, tmp_path, _visits(), "20260918")
    _states(s)
    (f,) = [dict(r) for r in s.query("""SELECT * FROM findings WHERE patient_control_number LIKE 'CB0000D01%' AND COALESCE(stale,0)=0
                                        AND payment_date = '2026-09-15' AND signal NOT IN ('NO_ANSWER', 'REJECTED_PRE_PAYER')""")]
    fx = states.facts_of(s.conn, [f], today="2026-09-20")[f["finding_id"]]
    assert states.answered_received(fx, "2026-09-15") == expect
    s.close()
