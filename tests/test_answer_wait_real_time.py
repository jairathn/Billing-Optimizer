"""A payer that answers a bill the day it is sent (C-2 of the fix round check of 4 Dec 2026; its tests were kept in
plans/review_tests/frchk_2026-12-04/rt_frchk_c_answer_wait_realtime.py).

detect._answer_days_837 measures how long each payer group takes to answer a bill (its 95th percentile); a bill sent
again to that payer waits that long before its follow-up comes back to Work now (states._answer_wait, the resend's
wait_days). Each answer is measured from the send it answers. A send dated the day of an answer is either the send
that answer answers (a payer that answers the day a bill is sent) or a bill sent again because of that answer (a
biller who sends a denied claim again the day the denial is dated). Before this fix the second reading won whenever
the claim id had any earlier send, so a payer that answers the day a bill is sent was measured from an earlier send
that nothing answered (a bill turned away before it reached the payer, a bill sent first to the wrong payer),
however long before: a few such claims made its 95th percentile read months, and every bill sent again to it waited
that long. Now a same-day answer is paired with the earlier send only when the same-day send has a later answer of
its own; otherwise it is the same-day send's answer, and a send nothing answered is never measured.

Every claim, payer, amount and date here is invented. Both store kinds."""
from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch.detect import ANSWER_DAYS_META, NO_ANSWER_DAYS, Detector  # noqa: E402
from tests.test_837_sends import KINDS, _remits, _store, _visits, answer, clm837, send  # noqa: E402

LINE = [("99214", "223.65", "20260820")]
IDS = [f"CB0000R{i:02d}C017" for i in range(1, 26)]


def _measured(s, today: str = "2026-11-10") -> dict:
    Detector(s, run_id="r1", today=today)._answer_days_837(today)
    return json.loads(s.conn.execute("SELECT value FROM meta WHERE key=?", (ANSWER_DAYS_META,)).fetchone()[0])


def _anthem(got: dict) -> dict:
    return next(v for k, v in got["groups"].items() if k.startswith("Anthem"))


def _real_time(s, tmp_path, earlier: int) -> None:
    """25 bills sent to Anthem on September 1 and paid by Anthem with a payment date of September 1 (Anthem answers the
    day a bill is sent). The first `earlier` of them went out once before, on July 1, and no remittance answered that
    send (turned away before it reached the payer)."""
    if earlier:
        send(s, tmp_path, [clm837(c, LINE) for c in IDS[:earlier]], "20260701")
    send(s, tmp_path, [clm837(c, LINE) for c in IDS], "20260901")
    _remits(s, tmp_path, [answer(c, dos="20260820") for c in IDS], "20260901")


# ------------------------------------------------------------------------------ the check's cases (C-2), moved here

@pytest.mark.parametrize("kind", KINDS)
def test_a_payer_that_answers_the_day_a_bill_is_sent_reads_the_floor(tmp_path, kind):
    """The control: every bill sent once and answered the day it was sent. Anthem's answer time is the floor
    (NO_ANSWER_DAYS, 30 days), from 25 answers."""
    s = _store(tmp_path, kind)
    _real_time(s, tmp_path, 0)
    assert _anthem(_measured(s)) == {"p95": NO_ANSWER_DAYS, "n": 25}
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_an_unanswered_earlier_send_does_not_make_a_real_time_payer_read_two_months(tmp_path, kind):
    """The same 25 answers, each the day its bill went out; three of the 25 claim ids also went out on July 1 and nobody
    answered that send. Each answer is the September 1 send's (the payer answered that send that day, and that send has
    no later answer of its own): Anthem's answer time stays the floor, from the same 25 answers, and the July sends are
    not measured. Measured from the July send, three answers read 62 days and Anthem's 95th percentile read 62."""
    s = _store(tmp_path, kind)
    _real_time(s, tmp_path, 3)
    got = _measured(s)
    assert _anthem(got) == {"p95": NO_ANSWER_DAYS, "n": 25}, got
    assert got["all"] == {"p95": NO_ANSWER_DAYS, "n": 25}, got
    s.close()


def _follow_up(s, today: str) -> list[tuple]:
    Detector(s, run_id=f"t{today}", today=today).run()
    return [(r["work_state"], r["follow_up_on"]) for r in s.query(
        """SELECT work_state, follow_up_on FROM findings WHERE patient_control_number='CB0000D01C017' AND COALESCE(stale,0)=0""")]


@pytest.mark.parametrize("kind", KINDS)
def test_a_denial_sent_again_to_a_real_time_payer_comes_back_to_work_now_after_the_floor(tmp_path, kind):
    """The chase that reads the answer time. Anthem answers the day a bill is sent (above, three bills with an
    unanswered July send). It denied visit D01 on September 15 (CO-16), and the biller sent a replacement claim on
    September 20. The replacement waits Anthem's answer time, 30 days: on October 15 the denial waits with its
    follow-up due October 20, and on October 25 with no answer it is back in Work now, a follow-up due since October
    20. Read as 62 days, the follow-up moved to November 21 and the denial waited a month longer than Anthem ever
    takes."""
    s = _store(tmp_path, kind)
    _real_time(s, tmp_path, 3)
    v = [("99214", "223.65", "20260814")]
    _remits(s, tmp_path, [answer("CB0000D01C017", paid="0.00", dos="20260814", cas="CAS*CO*16*223.65~")], "20260915")
    send(s, tmp_path, [clm837("CB0000D01C024", v, freq="7")], "20260920")
    _remits(s, tmp_path, _visits(), "20261013")
    assert _follow_up(s, "2026-10-15") == [("waiting", "2026-10-20")]
    _remits(s, tmp_path, _visits(start=26), "20261023")
    # back in Work now as a follow-up due since October 20 (states: follow_up_due keeps the day it fell due)
    assert _follow_up(s, "2026-10-25") == [("work_now", "2026-10-20")]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_the_resend_on_the_denials_day_across_year_end_and_a_leap_day_is_measured_from_each_answers_own_send(tmp_path, kind):
    """The control for the reading this fix keeps (7324fe5): 25 claims sent December 1, 2023, denied with a payment date
    of December 31, 2023 (30 days), sent again that same day, and paid February 29, 2024 (60 days after the second
    send, across year end and a leap day). The December 31 send has a later answer of its own, so the denial is the
    December 1 send's answer and the payment the December 31 send's: Anthem's 95th percentile is 60, from 50 answers."""
    s = _store(tmp_path, kind)
    ids = [f"CB0000Y{i:02d}C017" for i in range(1, 26)]
    line = [("99214", "223.65", "20231120")]
    send(s, tmp_path, [clm837(c, line) for c in ids], "20231201")
    _remits(s, tmp_path, [answer(c, status="4", paid="0.00", dos="20231120") for c in ids], "20231231")
    send(s, tmp_path, [clm837(c, line) for c in ids], "20231231")
    _remits(s, tmp_path, [answer(c, dos="20231120") for c in ids], "20240229")
    got = _measured(s, "2024-06-01")
    assert _anthem(got) == {"p95": 60, "n": 50}, got
    s.close()


# ------------------------------------------------------------------------------------------------- edge cases

@pytest.mark.parametrize("kind", KINDS)
def test_a_payer_whose_sends_are_all_answered_measures_as_before(tmp_path, kind):
    """A payer whose every send has an answer of its own, and none answered the day a bill was sent again, reads what it
    read before this fix. Sent June 1, 2026 (35 answers in all):
    - five claims paid June 21 (20 days) and five paid July 16 (45 days);
    - five denied June 21 (20 days), sent again July 1, and paid August 10 (40 days);
    - five denied July 26 (55 days), sent again that same day, and paid August 30 (35 days): the July 26 send has a
      later answer of its own, so the denial is still the June send's;
    - five more sent August 3 and paid that day (0 days: no earlier send).
    Sorted, the 34th of the 35 (the 95th percentile) is 55 days."""
    s = _store(tmp_path, kind)
    paid_20, paid_45, resent_later, resent_same_day, same_day = ([f"CB0000{x}{i:02d}C017" for i in range(1, 6)] for x in "ABCDF")
    line = [("99214", "223.65", "20260520")]
    send(s, tmp_path, [clm837(c, line) for c in paid_20 + paid_45 + resent_later + resent_same_day], "20260601")
    _remits(s, tmp_path, [answer(c, dos="20260520") for c in paid_20]
            + [answer(c, status="4", paid="0.00", dos="20260520") for c in resent_later], "20260621")
    send(s, tmp_path, [clm837(c, line) for c in resent_later], "20260701")
    _remits(s, tmp_path, [answer(c, dos="20260520") for c in paid_45], "20260716")
    _remits(s, tmp_path, [answer(c, status="4", paid="0.00", dos="20260520") for c in resent_same_day], "20260726")
    send(s, tmp_path, [clm837(c, line) for c in resent_same_day], "20260726")
    send(s, tmp_path, [clm837(c, line) for c in same_day], "20260803")
    _remits(s, tmp_path, [answer(c, dos="20260520") for c in same_day], "20260803")
    _remits(s, tmp_path, [answer(c, dos="20260520") for c in resent_later], "20260810")
    _remits(s, tmp_path, [answer(c, dos="20260520") for c in resent_same_day], "20260830")
    got = _measured(s)
    assert _anthem(got) == {"p95": 55, "n": 35}, got
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_real_time_payers_denial_sent_again_and_answered_that_day_is_each_its_own_sends(tmp_path, kind):
    """Anthem answers the day a bill is sent. 22 bills sent and paid September 1. Three more went out on July 1 (nobody
    answered), again on September 1 (denied that day), and again on September 10 (paid that day). The September 10
    answer is the September 10 send's, so the September 1 send has no later answer of its own and the September 1
    denial is its own send's answer too: every answer reads 0 days (28 answers) and the July sends are not measured.
    Deciding whether the September 1 send has a later answer of its own from the September 10 answer's earlier sends
    alone (without asking which send that answer is) measured the July sends at 62 days, and Anthem read 62."""
    s = _store(tmp_path, kind)
    chain = [f"CB0000Q{i:02d}C017" for i in range(1, 4)]
    once = [f"CB0000P{i:02d}C017" for i in range(1, 23)]
    send(s, tmp_path, [clm837(c, LINE) for c in chain], "20260701")
    send(s, tmp_path, [clm837(c, LINE) for c in chain + once], "20260901")
    _remits(s, tmp_path, [answer(c, dos="20260820") for c in once]
            + [answer(c, status="4", paid="0.00", dos="20260820") for c in chain], "20260901")
    send(s, tmp_path, [clm837(c, LINE) for c in chain], "20260910")
    _remits(s, tmp_path, [answer(c, dos="20260820") for c in chain], "20260910")
    got = _measured(s)
    assert _anthem(got) == {"p95": NO_ANSWER_DAYS, "n": 28}, got
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_bill_sent_again_and_answered_the_day_it_went_counts_from_its_own_send(tmp_path, kind):
    """25 bills sent to Anthem on June 1 and denied June 21 (20 days); each sent again July 1 and paid that same day.
    The July 1 send has no later answer, so the July 1 answer is its own (0 days) and the June send keeps its denial:
    50 answers. Before this fix the July 1 answer was paired with the June send, which had already been answered, so
    the July send was never measured (25 answers)."""
    s = _store(tmp_path, kind)
    ids = [f"CB0000G{i:02d}C017" for i in range(1, 26)]
    line = [("99214", "223.65", "20260520")]
    send(s, tmp_path, [clm837(c, line) for c in ids], "20260601")
    _remits(s, tmp_path, [answer(c, status="4", paid="0.00", dos="20260520") for c in ids], "20260621")
    send(s, tmp_path, [clm837(c, line) for c in ids], "20260701")
    _remits(s, tmp_path, [answer(c, dos="20260520") for c in ids], "20260701")
    got = _measured(s)
    assert _anthem(got) == {"p95": NO_ANSWER_DAYS, "n": 50}, got
    s.close()
