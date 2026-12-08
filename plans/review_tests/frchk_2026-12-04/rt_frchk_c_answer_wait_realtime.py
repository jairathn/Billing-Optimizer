"""Lens C (1): a payer that answers a bill the day it is sent (real-time answers).

detect._answer_days_837 (7324fe5) measures an answer from the latest send of its claim id strictly before it, and takes a
send dated the day of the answer only when no send came before it. A payer that answers the day a bill is sent is then
measured from any earlier send of the same claim id that it never answered (a bill that was turned away before it reached
the payer, a bill sent first to the wrong payer, the claim id's earlier use), however long before: a handful of those
claims make its 95th percentile read months, and every bill sent again to that payer waits that long before its follow-up
comes back to Work now (states._answer_wait, the resend's wait_days).

Every claim, payer and amount here is invented. Both store kinds."""
from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch.detect import ANSWER_DAYS_META, Detector  # noqa: E402
from tests.test_837_sends import KINDS, _remits, _store, _visits, answer, clm837, send  # noqa: E402

LINE = [("99214", "223.65", "20260820")]
IDS = [f"CB0000R{i:02d}C017" for i in range(1, 26)]


def _measured(s) -> dict:
    Detector(s, run_id="r1", today="2026-11-10")._answer_days_837("2026-11-10")
    got = json.loads(s.conn.execute("SELECT value FROM meta WHERE key=?", (ANSWER_DAYS_META,)).fetchone()[0])
    return next(v for k, v in got["groups"].items() if k.startswith("Anthem"))


def _real_time(s, tmp_path, earlier: int) -> None:
    """25 bills sent to Anthem on September 1 and paid by Anthem with a payment date of September 1 (Anthem answers the
    day a bill is sent). The first `earlier` of them went out once before, on July 1, and no remittance answered that
    send (turned away before it reached the payer)."""
    if earlier:
        send(s, tmp_path, [clm837(c, LINE) for c in IDS[:earlier]], "20260701")
    send(s, tmp_path, [clm837(c, LINE) for c in IDS], "20260901")
    _remits(s, tmp_path, [answer(c, dos="20260820") for c in IDS], "20260901")


@pytest.mark.parametrize("kind", KINDS)
def test_a_payer_that_answers_the_day_a_bill_is_sent_reads_the_floor(tmp_path, kind):
    """The control: every bill sent once and answered the day it was sent. Anthem's answer time is the floor, 30 days."""
    s = _store(tmp_path, kind)
    _real_time(s, tmp_path, 0)
    assert _measured(s)["p95"] == 30
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_an_unanswered_earlier_send_does_not_make_a_real_time_payer_read_two_months(tmp_path, kind):
    """The same 25 answers, each the day its bill went out; three of the 25 claim ids also went out on July 1 and nobody
    answered that send. Each answer is still the September 1 send's (it is the only send the payer answered, and it
    answered it that day): Anthem's answer time stays the floor. Measured from the July send, three answers read 62 days
    and Anthem's 95th percentile reads 62."""
    s = _store(tmp_path, kind)
    _real_time(s, tmp_path, 3)
    got = _measured(s)
    assert got["p95"] == 30, got
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_denial_sent_again_to_a_real_time_payer_comes_back_to_work_now_after_the_floor(tmp_path, kind):
    """The chase that reads the answer time. Anthem answers the day a bill is sent (above, three bills with an unanswered
    July send). It denied visit D01 on September 15 (CO-16), and the biller sent a replacement claim on September 20.
    The replacement waits Anthem's answer time, 30 days: its follow-up is due October 20, and on October 25 with no
    answer the denial is back in Work now. Read as 62 days, the follow-up moves to November 21 and the denial waits a
    month longer than Anthem ever takes."""
    s = _store(tmp_path, kind)
    _real_time(s, tmp_path, 3)
    v = [("99214", "223.65", "20260814")]
    _remits(s, tmp_path, [answer("CB0000D01C017", paid="0.00", dos="20260814", cas="CAS*CO*16*223.65~")], "20260915")
    send(s, tmp_path, [clm837("CB0000D01C024", v, freq="7")], "20260920")
    _remits(s, tmp_path, _visits(), "20261023")
    Detector(s, run_id="t1", today="2026-10-25").run()
    rows = [dict(r) for r in s.query("""SELECT signal, work_state, follow_up_on, state_basis FROM findings
                                        WHERE patient_control_number='CB0000D01C017' AND COALESCE(stale,0)=0""")]
    assert rows, "the denial of D01 is listed"
    assert [(r["work_state"], r["follow_up_on"]) for r in rows] == [("work_now", None)] or all(
        r["work_state"] == "work_now" for r in rows), rows
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_the_resend_on_the_denials_day_across_year_end_and_a_leap_day_is_measured_as_the_commit_says(tmp_path, kind):
    """A check that passes on 7324fe5 (and reads the floor on 074f161): 25 claims sent December 1, 2023, denied with a
    payment date of December 31, 2023 (30 days), sent again that same day, and paid February 29, 2024 (60 days after the
    second send, across year end and a leap day). The denial is the December 1 send's answer, the payment the December 31
    send's: Anthem's 95th percentile is 60."""
    s = _store(tmp_path, kind)
    ids = [f"CB0000Y{i:02d}C017" for i in range(1, 26)]
    line = [("99214", "223.65", "20231120")]
    send(s, tmp_path, [clm837(c, line) for c in ids], "20231201")
    _remits(s, tmp_path, [answer(c, status="4", paid="0.00", dos="20231120") for c in ids], "20231231")
    send(s, tmp_path, [clm837(c, line) for c in ids], "20231231")
    _remits(s, tmp_path, [answer(c, dos="20231120") for c in ids], "20240229")
    Detector(s, run_id="r1", today="2024-06-01")._answer_days_837("2024-06-01")
    got = json.loads(s.conn.execute("SELECT value FROM meta WHERE key=?", (ANSWER_DAYS_META,)).fetchone()[0])
    anthem = next(v for k, v in got["groups"].items() if k.startswith("Anthem"))
    assert (anthem["p95"], anthem["n"]) == (60, 50), got
    s.close()
