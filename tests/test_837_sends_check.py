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
