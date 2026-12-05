"""The older C-3 and P1 findings of the independent check of dd5a0bc (5 Dec 2026), not fixed in the fourth 4 Dec release.
Invented data only. Each test states the answer the rules should give; all four fail on the release (8 cases, both store
kinds). README.md beside this file says what each one is and what to measure on a private copy before changing code.

C-3 tests run the whole detection on both store kinds (tests/test_837_sends.KINDS); the P1 test decides the state with
states.state_of on both store kinds (the `store` fixture of tests/test_scoreboard_year).
"""
from __future__ import annotations

import pytest

from remitwatch.detect import Detector
from tests import ema_fixtures as F
from tests.test_837_sends import HUMANA, KINDS, _remits, _store, _visits, answer, clm837, send
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_states import ledger, ln, remit  # noqa: F401
from tests.test_sweep_fix import MEDICARE, S1, b, st
from tests.test_sweep_fix import send as send_837

V814 = [("99214", "223.65", "20260814")]

def _denial(claim_id: str, received: str, clp09: str | None = None, carc: str = "16", dos: str = "20260814") -> str:
    """Anthem's $0 answer of D01's visit with reason CO-`carc`, the day Anthem received the claim (DTM*050) and, when given,
    the frequency of the claim it answered (CLP09: 1 an original, 7 a replacement)."""
    a = answer(claim_id, paid="0.00", dos=dos, cas=f"CAS*CO*{carc}*223.65~")
    if clp09:
        a = a.replace(f"*P{claim_id[4:9]}*11~", f"*P{claim_id[4:9]}*11*{clp09}~")
    return a.replace(f"DTM*232*{dos}~", f"DTM*232*{dos}~DTM*050*{received}~")


def _d01(s, today: str = "2026-09-20") -> list[dict]:
    Detector(s, run_id="t1", today=today).run()
    return [dict(r) for r in s.query("""SELECT signal, work_state, state_rule, state_basis FROM findings
                                        WHERE patient_control_number LIKE 'CB0000D01%' AND COALESCE(stale,0)=0
                                        AND signal NOT IN ('NO_ANSWER', 'REJECTED_PRE_PAYER')""")]



# ================================================================= older: the same area, not fixed (or widened) by dd5a0bc

@pytest.mark.parametrize("kind", KINDS)
def test_older_a_later_bill_to_the_other_plan_is_not_a_resend_to_the_payer_that_denied(tmp_path, kind):
    """Anthem's own claim is on file (Aug 20); Anthem received it Sep 13 and denied it CO-16 (payment date Sep 15). The same
    claim id went to Humana on Sep 14 and again on Sep 19. Nobody worked Anthem's denial, yet both commits read the Sep 19
    Humana bill as 'Sent again electronically to Anthem / BCBS': _resends_837's `answered` takes the payer id of every send
    of the claim id dated on or before the payment date, whatever payer it went to (5885195 demotes such sends only inside
    the window before the payment date; dd5a0bc widens the mix-up, see the C-3 tests above)."""
    s = _store(tmp_path, kind)
    send(s, tmp_path, [clm837("CB0000D01C017", V814)], "20260820")
    _remits(s, tmp_path, [_denial("CB0000D01C017", received="20260913")], "20260915")
    send(s, tmp_path, [clm837("CB0000D01C017", V814, payer=HUMANA)], "20260914")
    send(s, tmp_path, [clm837("CB0000D01C017", V814, payer=HUMANA)], "20260919")
    _remits(s, tmp_path, _visits(), "20260918")
    rows = _d01(s)
    assert rows and all(r["work_state"] == "work_now" and "Sent again" not in (r["state_basis"] or "") for r in rows), rows
    s.close()


def test_older_p1_the_corrected_claims_answer_received_the_day_before_its_837_answers_it(store, ledger, tmp_path):  # noqa: F811
    """test_sweep_fix's P1-b with the day-after quirk on the answer side: the corrected claim's 837 is dated day 200 and
    Medicare's answer of it (CO-16, day 230) says it received the claim on day 199, the day before (an 837 is dated by the
    day its file was made). That answer is the corrected claim's: every window closed, lost to the deadline, as in P1-b.
    Both commits require the answer's received date to be on or after the send (correction_lost.answers_it) and keep it a
    follow-up in Work now."""
    from tests.test_sweep_fix import p1_world
    p1_world(store, ledger, tmp_path)
    send_837(store, day=b(200), payer=MEDICARE, payer_id="MCR15", freq="7", code="88332", svc=S1)
    remit(store, trace=F.check_no(3), paid_on=b(230), payer=MEDICARE, claims=[
        {"pcn": F.claim_id(1), "cfi": "MB", "freq": "7", "received": b(199),
         "lines": [ln("88332", 90.44, 0, [("CO", "16", 90.44)], lcn="1", svc=S1)]}])
    y = st(store, b(520))
    assert (y["work_state"], y["rule"]) == ("expired", "work_unanswered_expired"), (y["rule"], y["state_basis"])
    assert y["state_basis"].startswith("The payer answered the corrected claim"), y["state_basis"]


@pytest.mark.parametrize("kind", KINDS)
def test_older_an_earlier_send_of_the_claim_id_keeps_the_day_after_send_a_resend(tmp_path, kind):
    """A judgment call, stated as one: the claim id went to Anthem on Aug 20 (never answered; the clearinghouse or the
    payer dropped it, or the id was used before), Anthem received a claim on Sep 13 and denied it CO-16 (payment date Sep
    15), and the claim id went to Anthem again on Sep 14, the day after that receipt. The Sep 14 file is the very pattern
    dd5a0bc reads as the claim the payer received (an Aug 20 claim is not received on Sep 13), so nobody worked the
    denial. answered_received reads it so only when no earlier send of the claim id is on file; both commits keep the
    denial waiting on a 'Sent again' that the payer had already answered."""
    s = _store(tmp_path, kind)
    send(s, tmp_path, [clm837("CB0000D01C017", V814)], "20260820")
    _remits(s, tmp_path, [_denial("CB0000D01C017", received="20260913")], "20260915")
    send(s, tmp_path, [clm837("CB0000D01C017", V814)], "20260914")
    _remits(s, tmp_path, _visits(), "20260918")
    rows = _d01(s)
    assert rows and all(r["work_state"] == "work_now" and "Sent again" not in (r["state_basis"] or "") for r in rows), rows
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_older_two_answers_on_one_day_the_replacement_answered_is_not_its_own_resend(tmp_path, kind):
    """One 835 (Sep 15) answers the claim id twice: the original, received Sep 10 (its 837 dated Sep 11), and the
    replacement, received Sep 13 (CLP09 7; its 837 dated Sep 14), both denied CO-16. Both submissions were answered and
    nothing went after: nobody worked the denials. answered_received takes the earliest received date of the day (Sep 10)
    and so never sees that the Sep 14 replacement is the claim the second answer answered; both commits read it as the
    denials' resend and keep them waiting."""
    s = _store(tmp_path, kind)
    send(s, tmp_path, [clm837("CB0000D01C017", V814)], "20260911")
    send(s, tmp_path, [clm837("CB0000D01C017", V814, freq="7")], "20260914")
    _remits(s, tmp_path, [_denial("CB0000D01C017", received="20260910"), _denial("CB0000D01C017", received="20260913", clp09="7")],
            "20260915")
    _remits(s, tmp_path, _visits(), "20260918")
    rows = _d01(s)
    assert rows and all(r["work_state"] == "work_now" and "Sent again" not in (r["state_basis"] or "") for r in rows), rows
    s.close()
