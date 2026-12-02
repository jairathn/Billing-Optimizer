"""
Catch-up review A-8: a void the practice sent for an older submission of a bill, days after the newer submission went
out, must not end the whole bill. A void (837 frequency 8) withdraws the submission its CLM01 names. The newer
submission is live and still owed an answer: it is chased like any claim no payer answered.

The three places that read the 837s' voids by bill are tested here: the 837 pass (_run_837), the weekly exports' pass
(run_ema_open_claims) and the resend scan of a bill a payer already answered (_837_resends). Each has a control where the
void withdraws the newest submission itself, which ends the bill as before.

Every claim id, member, name, amount and date here is invented (tests/test_837_sends, tests/test_fx_837,
tests/test_workable). Each test runs on the server's store file and on the compact in-memory store the serverless cycle
builds.
"""
from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch.detect import Detector  # noqa: E402
from tests.test_837_sends import KINDS, V, _chased, _remits, _store, _visits, answer, send  # noqa: E402
from tests.test_features import svc  # noqa: E402
from tests.test_fx_837 import clm837  # noqa: E402


# ================================================================ the 837 pass (the reviewer's test and control)
@pytest.mark.parametrize("kind", KINDS)
def test_a_live_submission_is_chased_when_the_older_submission_it_replaced_is_voided_days_later(tmp_path, kind):
    """Bill CB0000V71: C017 went to Anthem September 15; the practice sent the bill again as C018 (an original, frequency 1)
    September 20 and voided C017 (frequency 8, CLM01 C017: the submission it withdraws) September 22. No payer answered
    either; the remittances reach November 10. C018 is live and was never answered: it must be chased. Before the fix the
    837 pass kept one void day per bill and dropped the whole bill because that day was after the bill's newest live
    send, whichever submission the void withdrew: C018 was on no list and in no count."""
    s = _store(tmp_path, kind)
    send(s, tmp_path, [clm837("CB0000V71C017", V)], "20260915")
    send(s, tmp_path, [clm837("CB0000V71C018", V)], "20260920")
    send(s, tmp_path, [clm837("CB0000V71C017", V, freq="8")], "20260922")
    _remits(s, tmp_path, _visits(), "20261110")
    found = _chased(s, "t1")
    print("listed:", sorted(found))
    assert "CB0000V71C018" in found, f"listed {sorted(found)}: C018 was sent, never voided and never answered"
    assert "CB0000V71C017" not in found, "C017 was withdrawn by its void and replaced by C018"
    assert found["CB0000V71C018"]["signal"] == "NO_ANSWER"
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_control_a_void_of_the_newest_submission_ends_the_bill(tmp_path, kind):
    """Control: the practice voided C018 itself (CLM01 C018, September 22): nothing on the bill is chased."""
    s = _store(tmp_path, kind)
    send(s, tmp_path, [clm837("CB0000V72C017", V)], "20260915")
    send(s, tmp_path, [clm837("CB0000V72C018", V)], "20260920")
    send(s, tmp_path, [clm837("CB0000V72C018", V, freq="8")], "20260922")
    _remits(s, tmp_path, _visits(), "20261110")
    found = _chased(s, "t1")
    assert not [p for p in found if p.startswith("CB0000V72")], sorted(found)
    s.close()


# ================================================================ the weekly exports' pass (the same rule, sibling)
def _exports_bill(s, bill: str) -> None:
    """EMA's weekly exports list both submissions of the bill: C017 Submitted September 15, C018 Submitted September 20."""
    from tests.test_workable import ema
    for cid, day in ((f"{bill}C017", "2026-09-15"), (f"{bill}C018", "2026-09-20")):
        ema(s.conn, cid, bill_created="2026-09-15")
        ema(s.conn, cid, family="claim_status", claim_status="Submitted", claim_submission_date=day)
    s.conn.commit()


@pytest.mark.parametrize("kind", KINDS)
def test_an_exports_claim_is_chased_when_an_older_submission_of_its_bill_is_voided_after_it_went_out(tmp_path, kind):
    """The weekly exports' side of A-8. EMA's exports list bill CB0000V73's C017 (Submitted September 15) and C018
    (Submitted September 20). The 837s show both sends and a void of C017 on September 22. No payer answered; the
    remittances reach November 10. The exports' pass kept the bill's newest void day and dropped the bill because it is
    after the newest live send: C018, live and never answered, was on no list. Expected: C018 is chased."""
    s = _store(tmp_path, kind)
    _exports_bill(s, "CB0000V73")
    send(s, tmp_path, [clm837("CB0000V73C017", V)], "20260915")
    send(s, tmp_path, [clm837("CB0000V73C018", V)], "20260920")
    send(s, tmp_path, [clm837("CB0000V73C017", V, freq="8")], "20260922")
    _remits(s, tmp_path, _visits(), "20261110")
    found = _chased(s, "t1")
    print("listed:", sorted(found))
    assert "CB0000V73C018" in found, f"listed {sorted(found)}: C018 went out, was never voided and never answered"
    assert "CB0000V73C017" not in found
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_control_an_exports_claim_whose_own_submission_is_voided_is_not_chased(tmp_path, kind):
    """Control: the same bill, but the void withdraws C018 itself (September 22): nothing on the bill is chased."""
    s = _store(tmp_path, kind)
    _exports_bill(s, "CB0000V74")
    send(s, tmp_path, [clm837("CB0000V74C017", V)], "20260915")
    send(s, tmp_path, [clm837("CB0000V74C018", V)], "20260920")
    send(s, tmp_path, [clm837("CB0000V74C018", V, freq="8")], "20260922")
    _remits(s, tmp_path, _visits(), "20261110")
    found = _chased(s, "t1")
    assert not [p for p in found if p.startswith("CB0000V74")], sorted(found)
    s.close()


# ================================================================ a bill sent again after its answer (_837_resends, sibling)
def _resend_world(s, tmp_path, bill: str, void_of: str) -> None:
    """Anthem pays 99214 at $117.60 and 17110 at $80. The bill's C017 (a 99214 of July 30, sent August 1) was paid by Anthem
    as primary on August 20. The practice found a forgotten 17110 of the visit and sent the bill again as C024 (a
    replacement with both lines, September 1); then it sent a void of `void_of` on September 4. Nothing answered C024;
    the remittances reach November 10."""
    from tests.test_features import claim
    rates = [claim(600 + i, svc("17110", "200.00", "80.00", "80.00", "CAS*CO*45*120.00~")) for i in range(25)]
    v1 = [("99214", "223.65", "20260730")]
    v2 = v1 + [("17110", "200.00", "20260730")]
    send(s, tmp_path, [clm837(f"{bill}C017", v1)], "20260801")
    _remits(s, tmp_path, [answer(f"{bill}C017", dos="20260730")], "20260820")
    send(s, tmp_path, [clm837(f"{bill}C024", v2, freq="7")], "20260901")
    send(s, tmp_path, [clm837(f"{bill}{void_of}", v1 if void_of == "C017" else v2, freq="8")], "20260904")
    _remits(s, tmp_path, rates + _visits(), "20261110")


@pytest.mark.parametrize("kind", KINDS)
def test_a_line_added_in_a_resend_is_chased_when_the_paid_submission_is_voided_after_the_resend(tmp_path, kind):
    """The resend scan's side of A-8. The void of September 4 withdraws C017, the submission Anthem already paid, not the
    replacement C024 that went out September 1. The 17110 that only C024 carries was never answered: it is chased.
    The scan kept one void day per bill and dropped the bill because that day was after C024's send."""
    s = _store(tmp_path, kind)
    _resend_world(s, tmp_path, "CB0000V75", "C017")
    Detector(s, run_id="t1").run()
    rows = [dict(r) for r in s.query("SELECT signal, patient_control_number, evidence FROM findings "
                                     "WHERE patient_control_number LIKE 'CB0000V75%' AND COALESCE(stale,0)=0")]
    print("items:", [{k: v for k, v in r.items() if k != "evidence"} for r in rows])
    mine = [r for r in rows if r["patient_control_number"] == "CB0000V75C024" and r["signal"] == "NO_ANSWER"]
    assert len(mine) == 1, f"the 17110 sent on C024 was never answered and no void withdrew C024: {rows}"
    assert json.loads(mine[0]["evidence"])["codes"] == ["17110"]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_control_a_resend_voided_itself_is_not_chased(tmp_path, kind):
    """Control: the void of September 4 withdraws the replacement C024 itself: nothing on the bill is chased."""
    s = _store(tmp_path, kind)
    _resend_world(s, tmp_path, "CB0000V76", "C024")
    Detector(s, run_id="t1").run()
    rows = [dict(r) for r in s.query("SELECT signal, patient_control_number FROM findings "
                                     "WHERE patient_control_number LIKE 'CB0000V76%' AND signal='NO_ANSWER' AND COALESCE(stale,0)=0")]
    assert rows == [], rows
    s.close()
