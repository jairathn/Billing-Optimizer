"""Lens C (1): a corrected claim sent on the day its denial is dated.

7324fe5's measure (detect._answer_days_837) rests on this: "a biller who sends a denied claim again the day the denial is
dated". The ERA reaches the practice a day or three before the payment date it carries (settled.SEND_LEAD_DAYS; the
mend of 3 Dec 2026 in states.py says a corrected claim can go out on that date or before it). The item's own reader of
the 837s (states._resends_837) counts a send to the denying payer as the denial's work only when it is dated strictly
after the answer's payment date: a replacement claim sent that day (or the day before) is not seen, and the denial stays
in Work now as if nobody had corrected it.

Every claim, payer and amount here is invented. Both store kinds."""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch.detect import Detector  # noqa: E402
from tests.test_837_sends import KINDS, _remits, _store, _visits, answer, clm837, send  # noqa: E402

V = [("99214", "223.65", "20260814")]


@pytest.mark.parametrize("sent_on", ["20260915", "20260914", "20260916"], ids=["answer_day", "day_before", "day_after"])
@pytest.mark.parametrize("kind", KINDS)
def test_a_replacement_claim_sent_on_the_denials_date_is_the_denials_work(tmp_path, kind, sent_on):
    """Visit D01 billed to Anthem on August 20 (837, claim CB0000D01C017). Anthem denies it for missing information
    (CO-16) in a remittance whose payment date is September 15. The biller sends a replacement claim (frequency 7,
    claim CB0000D01C024) to Anthem on `sent_on`. On September 20 the denial was worked: it waits for the replacement's
    answer. day_after is the control (it waits on both commits)."""
    s = _store(tmp_path, kind)
    send(s, tmp_path, [clm837("CB0000D01C017", V)], "20260820")
    _remits(s, tmp_path, [answer("CB0000D01C017", paid="0.00", dos="20260814", cas="CAS*CO*16*223.65~")], "20260915")
    send(s, tmp_path, [clm837("CB0000D01C024", V, freq="7")], sent_on)
    _remits(s, tmp_path, _visits(), "20260918")
    Detector(s, run_id="t1", today="2026-09-20").run()
    rows = [dict(r) for r in s.query("""SELECT signal, work_state, follow_up_on, state_basis FROM findings
                                        WHERE patient_control_number='CB0000D01C017' AND COALESCE(stale,0)=0""")]
    assert rows, "the denial of D01 is listed"
    assert all(r["work_state"] == "waiting" for r in rows), (
        "the replacement claim sent to Anthem on " + sent_on + " is the denial's work, yet the denial is in Work now", rows)
    s.close()
