"""The independent check of 4 Dec 2026 on the fourth release (invented data only): states._resends_837's window before a denial's payment date (C-3)."""
from __future__ import annotations

import pytest

from remitwatch.detect import Detector
from tests.test_837_sends import HUMANA, KINDS, _remits, _store, _visits, answer, clm837, send

V814 = [("99214", "223.65", "20260814")]


def _denied(claim_id: str, received: str | None = None) -> str:
    a = answer(claim_id, paid="0.00", dos="20260814", cas="CAS*CO*16*223.65~")
    return a.replace("DTM*232*20260814~", f"DTM*232*20260814~DTM*050*{received}~") if received else a


def _denials(s, today="2026-09-20") -> list[dict]:
    Detector(s, run_id="t1", today=today).run()
    return [dict(r) for r in s.query("""SELECT patient_control_number, signal, work_state, state_rule FROM findings
                                        WHERE patient_control_number LIKE 'CB0000D01%' AND COALESCE(stale,0)=0
                                        AND signal NOT IN ('NO_ANSWER', 'REJECTED_PRE_PAYER')""")]


@pytest.mark.parametrize("kind", KINDS)
def test_the_same_claim_billed_to_another_payer_before_the_payment_date_is_not_the_denials_work(tmp_path, kind):
    """Anthem denied D01's visit CO-16 (received Sep 13, payment date Sep 15). On Sep 14 the same claim id went to Humana,
    the patient's other plan. CO-16 is no reason that says the claim is another payer's: nobody worked Anthem's denial,
    and the Humana bill must not read as 'sent again to Anthem'."""
    s = _store(tmp_path, kind)
    send(s, tmp_path, [clm837("CB0000D01C017", V814)], "20260820")
    _remits(s, tmp_path, [_denied("CB0000D01C017", received="20260913")], "20260915")
    send(s, tmp_path, [clm837("CB0000D01C017", V814, payer=HUMANA)], "20260914")
    _remits(s, tmp_path, _visits(), "20260918")
    rows = _denials(s)
    assert rows and all(r["work_state"] == "work_now" for r in rows), rows
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_the_replacement_claim_a_denial_answers_is_not_that_denials_work(tmp_path, kind):
    """Anthem denied the visit CO-16 (payment date Sep 1); the practice sent a replacement claim (frequency 7, C024) on
    Sep 12, and Anthem denied that replacement CO-16 again, payment date Sep 15, no received date on file (a payer that
    answers within days, as the commit's own test allows for an original). The Sep 12 replacement is the claim the Sep 15
    denial answers: nobody has worked that denial, so it is in Work now, not waiting for another answer."""
    s = _store(tmp_path, kind)
    send(s, tmp_path, [clm837("CB0000D01C017", V814)], "20260820")
    _remits(s, tmp_path, [_denied("CB0000D01C017")], "20260901")
    send(s, tmp_path, [clm837("CB0000D01C024", V814, freq="7")], "20260912")
    _remits(s, tmp_path, [_denied("CB0000D01C024")], "20260915")
    _remits(s, tmp_path, _visits(), "20260918")
    rows = _denials(s)
    assert rows and all(r["work_state"] == "work_now" for r in rows), rows
    s.close()


@pytest.mark.parametrize("received, sent_on, state", [("20260913", "20260914", "work_now"), ("20260915", "20260916", "work_now"),
                                                      ("20260912", "20260914", "waiting")],
                         ids=["day_after_receipt", "day_after_an_answer_that_day", "two_days_after_receipt"])
@pytest.mark.parametrize("kind", KINDS)
def test_the_only_send_dated_the_day_after_the_payer_received_the_claim_is_that_claim_not_a_resend(tmp_path, kind, received,
                                                                                                  sent_on, state):
    """An 837 is dated by the day its file was made, and in about one claim in forty on file that day is the day after the
    date the payer says it received the claim, with no earlier send. Anthem denied D01's visit CO-16 (payment date Sep 15)
    on the claim it received on `received`; the claim's only 837 is dated `sent_on`. Dated the day after the receipt, it is
    the claim Anthem answered, even when Anthem answered it that same day: nobody has worked the denial, so it is in Work
    now and its reason never says the bill was sent again. Control: two days after the receipt (a lag the 837s on file never
    show) the send is not that claim, and the denial waits for its answer as before."""
    s = _store(tmp_path, kind)
    send(s, tmp_path, [clm837("CB0000D01C017", V814)], sent_on)
    _remits(s, tmp_path, [_denied("CB0000D01C017", received=received)], "20260915")
    _remits(s, tmp_path, _visits(), "20260918")
    Detector(s, run_id="t1", today="2026-09-20").run()
    rows = [dict(r) for r in s.query("""SELECT work_state, state_rule, state_basis FROM findings
                                        WHERE patient_control_number='CB0000D01C017' AND COALESCE(stale,0)=0""")]
    assert rows and all(r["work_state"] == state for r in rows), rows
    if state == "work_now":
        assert all(r["state_rule"] != "work_answered" and "Sent again" not in (r["state_basis"] or "") for r in rows), rows
    s.close()


# ------------------------------------------------- the independent check of 5 Dec 2026: the day-after reading's payer and frequency
def _answered(claim_id: str, received: str, clp09: str | None = None, carc: str = "16") -> str:
    """Anthem's $0 answer of D01's visit with reason CO-`carc`, on the claim it received on `received` (DTM*050) and, when
    given, the frequency of the claim it says it answered (CLP09: 1 an original, 7 a replacement)."""
    a = answer(claim_id, paid="0.00", dos="20260814", cas=f"CAS*CO*{carc}*223.65~")
    if clp09:
        a = a.replace(f"*P{claim_id[4:9]}*11~", f"*P{claim_id[4:9]}*11*{clp09}~")
    return a.replace("DTM*232*20260814~", f"DTM*232*20260814~DTM*050*{received}~")


def _states(s, today: str = "2026-09-20") -> list[dict]:
    Detector(s, run_id="t1", today=today).run()
    return [dict(r) for r in s.query("""SELECT patient_control_number, signal, work_state, state_rule, state_basis FROM findings
                                        WHERE patient_control_number LIKE 'CB0000D01%' AND COALESCE(stale,0)=0
                                        AND signal NOT IN ('NO_ANSWER', 'REJECTED_PRE_PAYER')""")]


@pytest.mark.parametrize("received, humana_days", [("20260913", ("20260914", "20260915")), ("20260915", ("20260916", "20260918"))],
                         ids=["received_two_days_before_payment", "answered_the_day_it_was_received"])
@pytest.mark.parametrize("kind", KINDS)
def test_a_bill_to_the_patients_other_plan_the_day_after_the_receipt_is_never_the_claim_the_payer_received(tmp_path, kind, received,
                                                                                                           humana_days):
    """Anthem's own claim is not among the 837s (paper, or before the feed). Anthem received it on `received` and denied it
    CO-16 (payment date Sep 15). The same claim id went to Humana, the patient's other plan, the day after Anthem's receipt
    and again a day or two later. The day-after reading (states.answered_received) is only for a send to the payer that
    answered: no Humana bill is the claim Anthem received or names a payer id Anthem is known by, and none reads as 'Sent
    again electronically to Anthem / BCBS'. CO-16 asks for no bill elsewhere: nobody worked Anthem's denial, Work now."""
    s = _store(tmp_path, kind)
    _remits(s, tmp_path, [_answered("CB0000D01C017", received)], "20260915")
    for day_ in humana_days:
        send(s, tmp_path, [clm837("CB0000D01C017", V814, payer=HUMANA)], day_)
    _remits(s, tmp_path, _visits(), "20260918")
    rows = _states(s)
    assert rows and all(r["work_state"] == "work_now" and "Sent again" not in (r["state_basis"] or "") for r in rows), rows
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_cob_denials_bill_to_the_other_payer_the_day_after_a_same_day_answer_is_its_work(tmp_path, kind):
    """Anthem received the claim on Sep 15 and denied it CO-22 (another payer is primary) the same day; its own claim is not
    among the 837s. On Sep 16 the practice billed Humana under the same claim id: the work CO-22 asks for, never the claim
    Anthem received. The denial waits for Humana's answer."""
    s = _store(tmp_path, kind)
    _remits(s, tmp_path, [_answered("CB0000D01C017", "20260915", carc="22")], "20260915")
    send(s, tmp_path, [clm837("CB0000D01C017", V814, payer=HUMANA)], "20260916")
    _remits(s, tmp_path, _visits(), "20260918")
    rows = _states(s)
    assert rows and all(r["work_state"] == "waiting" and "Billed to Humana on Sep 16, 2026" in (r["state_basis"] or "")
                        for r in rows), rows
    s.close()


@pytest.mark.parametrize("clp09, freq, claim_id, older, state", [
    ("1", "7", "CB0000D01C017", False, "waiting"),
    ("7", "1", "CB0000D01C017", False, "waiting"),
    ("7", "7", "CB0000D01C017", False, "work_now"),
    ("1", "1", "CB0000D01C017", False, "work_now"),
    ("1", "7", "CB0000D01C024", True, "work_now"),
], ids=["replacement_after_an_original_answered", "original_after_a_replacement_answered", "replacement_answered",
        "original_answered", "replacement_under_a_newer_claim_id"])
@pytest.mark.parametrize("kind", KINDS)
def test_the_day_after_send_is_the_claim_the_payer_answered_only_when_its_frequency_fits(tmp_path, kind, clp09, freq, claim_id,
                                                                                        older, state):
    """The claim's only 837 to Anthem is dated Sep 14, the day after Anthem says it received the claim (Sep 13); Anthem
    denied it CO-16 (payment date Sep 15), and its 835 says which claim it answered (CLP09: 1 an original, 7 a replacement).
    A replacement is not the original Anthem answered (that went on paper): it is a corrected claim sent after the receipt,
    the denial's work, and the denial waits for its answer; nor is an original the replacement Anthem answered. Where the
    frequencies fit, the send is the claim Anthem answered: nobody has worked the denial, Work now. A replacement under a
    newer claim id than another of the bill's on file (C024 after C017) may be taken by the payer for an original: still the
    claim Anthem answered."""
    s = _store(tmp_path, kind)
    if older:
        send(s, tmp_path, [clm837("CB0000D01C017", V814)], "20260720")
        _remits(s, tmp_path, [_answered("CB0000D01C017", "20260722")], "20260801")
    send(s, tmp_path, [clm837(claim_id, V814, freq=freq)], "20260914")
    _remits(s, tmp_path, [_answered(claim_id, "20260913", clp09=clp09)], "20260915")
    _remits(s, tmp_path, _visits(), "20260918")
    rows = [r for r in _states(s) if r["patient_control_number"] == claim_id]
    assert rows and all(r["work_state"] == state for r in rows), rows
    if state == "waiting":
        assert all("Sent again electronically to Anthem / BCBS on Sep 14, 2026" in r["state_basis"] for r in rows), rows
    else:
        assert all("Sent again" not in (r["state_basis"] or "") for r in rows), rows
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_bill_to_the_other_plan_beside_the_claims_own_day_after_file_is_not_a_resend_to_the_payer(tmp_path, kind):
    """Anthem received the claim on Sep 15 and denied it CO-16 that same day; the claim's own 837 to Anthem is dated Sep 16,
    the day after: the claim Anthem answered. The same day the practice also billed Humana, the patient's other plan, under
    the same claim id, and billed Humana again on Sep 18. Only the Anthem file stands for the claim Anthem received: Humana's
    payer id is no id Anthem is known by, so the Sep 18 bill is no resend to Anthem. Nobody worked the denial: Work now."""
    s = _store(tmp_path, kind)
    _remits(s, tmp_path, [_answered("CB0000D01C017", "20260915")], "20260915")
    send(s, tmp_path, [clm837("CB0000D01C017", V814), clm837("CB0000D01C017", V814, payer=HUMANA)], "20260916")
    send(s, tmp_path, [clm837("CB0000D01C017", V814, payer=HUMANA)], "20260918")
    _remits(s, tmp_path, _visits(), "20260918")
    rows = _states(s)
    assert rows and all(r["work_state"] == "work_now" and "Sent again" not in (r["state_basis"] or "") for r in rows), rows
    s.close()
