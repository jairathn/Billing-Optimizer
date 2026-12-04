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
