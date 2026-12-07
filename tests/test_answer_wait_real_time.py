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

The review of that fix (#702) found two more ways the same reading goes wrong, and an untested branch:
- C2-1: the same-day send's "later answer" was the payer reprocessing its own answer (a reversal and a new answer) or a
  second payer's crossover answer, so the same-day answer went back to the earlier send nothing answered (62 days).
- C2-2: a bill sent again on its denial's day that never gets an answer of its own took the denial as a 0-day answer,
  for good, and the first send's real wait was never measured.
- C2-3: no test covered a claim id's only send answered the day it went and answered again later.
Where the 835 gives the date the payer received the claim (DTM*050), that date now decides a same-day answer; with no
received date, the reprocessing and the crossover are not the same-day send's own answer. The review's cases run with
and without a received date, on the server's store file, the compact store and the serverless image round trip.

Every claim, payer, amount and date here is invented. The first cases run on both store kinds."""
from __future__ import annotations

import json
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import remitwatch.detect as D  # noqa: E402
from remitwatch.detect import ANSWER_DAYS_META, NO_ANSWER_DAYS, Detector  # noqa: E402
from tests.test_837_sends import HUMANA, KINDS, _remits, _store, _visits, answer, clm837, member_of, send  # noqa: E402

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


# ------------------------------------------------------------------------- the review of #702 (C2-1, C2-2, C2-3)

STORES = KINDS + ["image"]
C = "CB0000Z01C017"


def _store3(tmp_path, kind: str):
    """The server's store file, the compact in-memory store, or the store the serverless cycle analyses after loading its
    image (tests/test_runlog.compact_store: a compact image round-tripped through bytes, as cloud.load_raw makes it)."""
    if kind == "image":
        from tests.test_runlog import compact_store
        return compact_store()
    return _store(tmp_path, kind)


def _as_loaded(s, kind: str):
    """The store as the analysis reads it. For the serverless kind, its image is saved and loaded again (cloud's save,
    then cloud.load_raw), so every date and code the 835s and 837s left in it is read back from bytes."""
    if kind != "image":
        return s
    from remitwatch.store import Store
    loaded = Store.from_bytes(s.to_bytes())
    s.close()
    return loaded


def _received(a: str, on: str | None) -> str:
    """The 835 claim `a` with the date the payer received the claim (DTM*050, CCYYMMDD), when `on` is given."""
    return re.sub(r"(DTM\*232\*\d{8}~)", lambda m: m.group(1) + f"DTM*050*{on}~", a, count=1) if on else a


def _reversal(c: str, paid: str = "117.60", on: str | None = None) -> str:
    """The payer's reversal (CLP02 22) of its answer to claim `c` (a $223.65 charge it paid `paid`), the way a payer takes
    an answer back before it answers again."""
    took = f"-{paid}" if float(paid) else "0.00"
    cas = f"CAS*CO*45*-{223.65 - float(paid):.2f}~" if float(paid) else "CAS*CO*16*-223.65~"
    return _received(f"CLP*{c}*22*-223.65*{took}*0.00*12*P{c[4:9]}*11~NM1*QC*1*SAMPLE*PAT****MI*{member_of(c)}~"
                     f"DTM*232*20260820~SVC*HC:99214*-223.65*{took}**-1~DTM*472*20260820~{cas}", on)


def _later(s, tmp_path, ids: list[str], how: str, day: str, on: str | None = None) -> None:
    """A later answer of each claim id, with no send between, dated `day`:
    - 'reprocessed': Anthem takes its answer back and answers again (a reversal and a new answer, one remittance);
    - 'crossover': Humana answers as the second payer (CLP02 2) the claim Anthem answered as primary;
    - 'added': Anthem pays a little more, with no reversal (an answer of the claim id of its own).
    `on`: the received date the 835s carry (the claim's own: a reprocessing repeats it; the day after it for Humana,
    which received the claim from Anthem)."""
    if how == "reprocessed":
        _remits(s, tmp_path, [_reversal(c, on=on) for c in ids]
                + [_received(answer(c, paid="120.00", dos="20260820"), on) for c in ids], day)
    elif how == "crossover":
        after = on and f"{int(on) + 1}"
        _remits(s, tmp_path, [_received(answer(c, status="2", paid="23.52", dos="20260820"), after) for c in ids], day,
                payer="HUMANA", payer_id="HUMNA")
    else:
        _remits(s, tmp_path, [_received(answer(c, paid="10.00", dos="20260820"), on) for c in ids], day)


def _pairs(s, monkeypatch, today: str = "2026-11-10") -> list[tuple]:
    """The (send, first answer) pairs the answer time is measured on: the days detect._answer_days_837 hands to
    _days_between, one call for each pair."""
    seen: list = []
    real = D._days_between

    def rec(a, b):
        seen.append((a, b))
        return real(a, b)
    monkeypatch.setattr(D, "_days_between", rec)
    try:
        Detector(s, run_id="r1", today=today)._answer_days_837(today)
    finally:
        monkeypatch.setattr(D, "_days_between", real)
    return sorted(seen)


# ---------------------------------------- C2-1: a later answer that is not the same-day send's own

@pytest.mark.parametrize("kind", STORES)
@pytest.mark.parametrize("received", [False, True], ids=["no_received_date", "received_date"])
@pytest.mark.parametrize("later", ["reprocessed", "crossover"])
def test_a_real_time_answer_followed_by_a_reprocessing_or_a_crossover_is_its_own_sends(tmp_path, kind, received, later,
                                                                                         monkeypatch):
    """Anthem answers the day a bill is sent. The claim id went out July 1 (nothing answered it), again September 1, and
    Anthem answered September 1. On September 20, with no send between, Anthem reprocessed that answer (a reversal and a
    new answer), or Humana answered as the second payer. Neither is the September 1 send's own answer, so the September
    1 answer is that send's: one pair, 0 days, and the July send is never measured. With a received date (September 1),
    that date says so too. Before this change the September 20 answer made the September 1 send 'a bill sent
    again', and the September 1 answer was measured from July 1 (62 days)."""
    s = _store3(tmp_path, kind)
    on = "20260901" if received else None
    send(s, tmp_path, [clm837(C, LINE)], "20260701")
    send(s, tmp_path, [clm837(C, LINE)], "20260901")
    _remits(s, tmp_path, [_received(answer(C, dos="20260820"), on)], "20260901")
    _later(s, tmp_path, [C], later, "20260920", on)
    s = _as_loaded(s, kind)
    assert _pairs(s, monkeypatch) == [("2026-09-01", "2026-09-01")]
    s.close()


@pytest.mark.parametrize("kind", STORES)
@pytest.mark.parametrize("received", [False, True], ids=["no_received_date", "received_date"])
@pytest.mark.parametrize("later", ["reprocessed", "crossover"])
def test_a_real_time_payer_whose_answers_are_reprocessed_or_cross_over_reads_the_floor(tmp_path, kind, received, later):
    """The C-2 picture with the review's later answers: 25 bills sent to Anthem September 1 and answered that day; three
    claim ids also went out July 1 and nothing answered that send. On September 20 Anthem reprocessed those three
    answers, or Humana answered them as the second payer. Anthem's answer time stays the floor, from 25 answers. Before,
    it read 62 days (28 answers with the reprocessing, 25 with the crossover)."""
    s = _store3(tmp_path, kind)
    on = "20260901" if received else None
    send(s, tmp_path, [clm837(c, LINE) for c in IDS[:3]], "20260701")
    send(s, tmp_path, [clm837(c, LINE) for c in IDS], "20260901")
    _remits(s, tmp_path, [_received(answer(c, dos="20260820"), on) for c in IDS], "20260901")
    _later(s, tmp_path, IDS[:3], later, "20260920", on)
    s = _as_loaded(s, kind)
    got = _measured(s)
    assert _anthem(got) == {"p95": NO_ANSWER_DAYS, "n": 25}, got
    s.close()


@pytest.mark.parametrize("kind", STORES)
@pytest.mark.parametrize("received", [False, True], ids=["no_received_date", "received_date"])
@pytest.mark.parametrize("how", ["every_claim", "one_of_three", "reversal_only"])
def test_the_refuters_reprocessings_leave_a_real_time_payer_at_the_floor(tmp_path, kind, received, how):
    """The C-2 picture (25 bills answered September 1, three with an unanswered July send), reprocessed by Anthem on
    September 20 in three ways: every claim of the period (a fee change applied again), one of the three claims, or a
    reversal with no new answer. Anthem stays at the floor each time. Before, every claim reprocessed read 62 days; the
    other two read the floor already (one long answer of 26 is under the 5 percent tail; a reversal is no answer)."""
    s = _store3(tmp_path, kind)
    on = "20260901" if received else None
    send(s, tmp_path, [clm837(c, LINE) for c in IDS[:3]], "20260701")
    send(s, tmp_path, [clm837(c, LINE) for c in IDS], "20260901")
    _remits(s, tmp_path, [_received(answer(c, dos="20260820"), on) for c in IDS], "20260901")
    if how == "reversal_only":
        _remits(s, tmp_path, [_reversal(c, on=on) for c in IDS[:3]], "20260920")
    else:
        _later(s, tmp_path, IDS if how == "every_claim" else IDS[:1], "reprocessed", "20260920", on)
    s = _as_loaded(s, kind)
    got = _measured(s)
    assert _anthem(got)["p95"] == NO_ANSWER_DAYS, got
    s.close()


@pytest.mark.parametrize("kind", STORES)
@pytest.mark.parametrize("received", [False, True], ids=["no_received_date", "received_date"])
def test_a_reprocessing_split_over_two_remittances(tmp_path, kind, received):
    """The refuter's split reprocessing: Anthem reversed the three answers September 20 and answered them again October 5,
    each in its own remittance. With the received date (September 1) the September 1 answers are their own send's and
    Anthem reads the floor from 25 answers. With no received date the rule knows a reprocessing only by a reversal the
    day of the new answer, so the October 5 answer counts as the September 1 send's own: the September 1 answers are
    measured from the July send (62 days), as before this change. This is the limit the rule keeps, written down so that a
    change to it is made on purpose."""
    s = _store3(tmp_path, kind)
    on = "20260901" if received else None
    send(s, tmp_path, [clm837(c, LINE) for c in IDS[:3]], "20260701")
    send(s, tmp_path, [clm837(c, LINE) for c in IDS], "20260901")
    _remits(s, tmp_path, [_received(answer(c, dos="20260820"), on) for c in IDS], "20260901")
    _remits(s, tmp_path, [_reversal(c, on=on) for c in IDS[:3]], "20260920")
    _remits(s, tmp_path, [_received(answer(c, paid="120.00", dos="20260820"), on) for c in IDS[:3]], "20261005")
    s = _as_loaded(s, kind)
    got = _measured(s)
    assert _anthem(got) == ({"p95": NO_ANSWER_DAYS, "n": 25} if received else {"p95": 62, "n": 28}), got
    s.close()


@pytest.mark.parametrize("kind", STORES)
@pytest.mark.parametrize("received", [False, True], ids=["no_received_date", "received_date"])
def test_a_denial_sent_again_to_a_real_time_payer_that_reprocessed_comes_back_after_the_floor(tmp_path, kind, received):
    """The chase that reads the answer time (above), with the three C-2 claims reprocessed by Anthem on September 25: the
    replacement sent September 20 still waits Anthem's 30 days, so on October 15 the denial waits with its follow-up due
    October 20, and on October 25 it is back in Work now. Before, the reprocessing made Anthem read 62 days, the
    follow-up moved to November 21 and the denial waited a month longer than Anthem ever takes."""
    s = _store3(tmp_path, kind)
    on = "20260901" if received else None
    send(s, tmp_path, [clm837(c, LINE) for c in IDS[:3]], "20260701")
    send(s, tmp_path, [clm837(c, LINE) for c in IDS], "20260901")
    _remits(s, tmp_path, [_received(answer(c, dos="20260820"), on) for c in IDS], "20260901")
    v = [("99214", "223.65", "20260814")]
    _remits(s, tmp_path, [answer("CB0000D01C017", paid="0.00", dos="20260814", cas="CAS*CO*16*223.65~")], "20260915")
    send(s, tmp_path, [clm837("CB0000D01C024", v, freq="7")], "20260920")
    _later(s, tmp_path, IDS[:3], "reprocessed", "20260925", on)
    _remits(s, tmp_path, _visits(), "20261013")
    s = _as_loaded(s, kind)
    assert _follow_up(s, "2026-10-15") == [("waiting", "2026-10-20")]
    _remits(s, tmp_path, _visits(start=26), "20261023")
    s = _as_loaded(s, kind)
    assert _follow_up(s, "2026-10-25") == [("work_now", "2026-10-20")]
    s.close()


@pytest.mark.parametrize("kind", STORES)
def test_a_reprocessing_after_a_turned_away_resend_on_the_answers_day_measures_no_send(tmp_path, kind, monkeypatch):
    """Sent July 1, received July 2 and denied September 1; sent again September 1 (turned away: no answer of its own);
    on September 20 Anthem reprocessed its denial (a reversal and a new answer, both on the claim received July 2). The
    received date gives the September 1 answer to the July send (62 days), and the reprocessing is no answer of the
    September 1 send, so that send is not measured. Before, the reprocessing was read as the September 1 send's answer
    (19 days)."""
    s = _store3(tmp_path, kind)
    send(s, tmp_path, [clm837(C, LINE)], "20260701")
    _remits(s, tmp_path, [_received(answer(C, status="4", paid="0.00", dos="20260820"), "20260702")], "20260901")
    send(s, tmp_path, [clm837(C, LINE)], "20260901")
    _remits(s, tmp_path, [_reversal(C, paid="0.00", on="20260702"),
                          _received(answer(C, paid="120.00", dos="20260820"), "20260702")], "20260920")
    s = _as_loaded(s, kind)
    assert _pairs(s, monkeypatch) == [("2026-07-01", "2026-09-01")]
    s.close()


@pytest.mark.parametrize("kind", STORES)
def test_a_replacement_sent_on_the_denials_day_keeps_its_answer_that_comes_with_a_reversal(tmp_path, kind, monkeypatch):
    """No received date. Sent June 1 and denied June 21 (20 days); the biller sent a replacement claim (frequency 7) that
    day, and on August 1 Anthem reversed its denial and answered the replacement (a reversal and a new answer: how a
    payer often answers a replacement). That answer is the replacement's own, not Anthem reprocessing by itself, so the
    denial is the June send's answer (20 days) and the payment the replacement's (41 days), as 7324fe5 reads it."""
    s = _store3(tmp_path, kind)
    ln = [("99214", "223.65", "20260520")]
    send(s, tmp_path, [clm837(C, ln)], "20260601")
    _remits(s, tmp_path, [answer(C, status="4", paid="0.00", dos="20260520")], "20260621")
    send(s, tmp_path, [clm837(C, ln, freq="7")], "20260621")
    _remits(s, tmp_path, [_reversal(C, paid="0.00"), answer(C, dos="20260520")], "20260801")
    s = _as_loaded(s, kind)
    assert _pairs(s, monkeypatch) == [("2026-06-01", "2026-06-21"), ("2026-06-21", "2026-08-01")]
    s.close()


@pytest.mark.parametrize("kind", STORES)
def test_a_bill_to_the_second_payer_sent_the_day_the_first_answered_keeps_its_answer(tmp_path, kind, monkeypatch):
    """No received date. Sent to Anthem August 1 and paid by Anthem September 1 (31 days); the biller sent the claim to
    Humana as the second payer that day (SBR01 S), and Humana answered it as secondary September 20 (19 days). Humana's
    answer is that bill's own, not a crossover of Anthem's, so Anthem's answer is the August send's: two pairs, as
    before this change."""
    s = _store3(tmp_path, kind)
    send(s, tmp_path, [clm837(C, LINE)], "20260801")
    _remits(s, tmp_path, [answer(C, dos="20260820")], "20260901")
    send(s, tmp_path, [clm837(C, LINE, payer=HUMANA).replace("SBR*P*", "SBR*S*", 1)], "20260901")
    _remits(s, tmp_path, [answer(C, status="2", paid="23.52", dos="20260820")], "20260920", payer="HUMANA", payer_id="HUMNA")
    s = _as_loaded(s, kind)
    assert _pairs(s, monkeypatch) == [("2026-08-01", "2026-09-01"), ("2026-09-01", "2026-09-20")]
    s.close()


# --------------------------------------------- C2-2: a bill sent again on its denial's day, never answered

@pytest.mark.parametrize("kind", STORES)
@pytest.mark.parametrize("received", [False, True], ids=["no_received_date", "received_date"])
def test_a_resend_on_the_denials_day_that_is_never_answered(tmp_path, kind, received, monkeypatch):
    """Sent June 1, denied June 21; sent again June 21 (the denial's day) and again July 1, and paid August 1: the July
    send took the payment, so the June 21 send never gets an answer of its own. With the received dates (June 2 for the
    denial, July 2 for the payment) the denial is the June 1 send's (20 days), whatever happens to the June 21 send.
    With none, the rule cannot tell this from a payer that answers the day a bill is sent: the denial pairs with the
    June 21 send and reads 0 days for good, and the June 1 send's wait is never measured (the limit the docstring and
    the check's README state)."""
    s = _store3(tmp_path, kind)
    ln = [("99214", "223.65", "20260520")]
    send(s, tmp_path, [clm837(C, ln)], "20260601")
    _remits(s, tmp_path, [_received(answer(C, status="4", paid="0.00", dos="20260520"), received and "20260602")], "20260621")
    send(s, tmp_path, [clm837(C, ln)], "20260621")
    send(s, tmp_path, [clm837(C, ln)], "20260701")
    _remits(s, tmp_path, [_received(answer(C, dos="20260520"), received and "20260702")], "20260801")
    s = _as_loaded(s, kind)
    got = _pairs(s, monkeypatch)
    assert got == [("2026-06-01" if received else "2026-06-21", "2026-06-21"), ("2026-07-01", "2026-08-01")], got
    s.close()


@pytest.mark.parametrize("kind", STORES)
@pytest.mark.parametrize("received", [False, True], ids=["no_received_date", "received_date"])
def test_a_turned_away_resend_on_the_denials_day_and_a_60_day_payer(tmp_path, kind, received):
    """Humana never answers the day a bill is sent. 25 bills sent January 5, 2026 and denied March 6 (60 days); each sent
    again March 6 (turned away: no answer ever comes to it), again March 13, and paid April 12 (30 days). With the
    received dates (January 6, March 14) Humana reads 60 days from 50 answers. With none, each denial pairs with the
    March 6 send (0 days, for good) and Humana reads the floor: the limit the rule keeps without a received date."""
    s = _store3(tmp_path, kind)
    ids = [f"CB0000H{i:02d}C017" for i in range(1, 26)]
    ln = [("99214", "223.65", "20251230")]
    send(s, tmp_path, [clm837(c, ln, payer=HUMANA) for c in ids], "20260105")
    _remits(s, tmp_path, [_received(answer(c, status="4", paid="0.00", dos="20251230"), received and "20260106") for c in ids],
            "20260306", payer="HUMANA", payer_id="HUMNA")
    send(s, tmp_path, [clm837(c, ln, payer=HUMANA) for c in ids], "20260306")
    send(s, tmp_path, [clm837(c, ln, payer=HUMANA) for c in ids], "20260313")
    _remits(s, tmp_path, [_received(answer(c, dos="20251230"), received and "20260314") for c in ids], "20260412",
            payer="HUMANA", payer_id="HUMNA")
    s = _as_loaded(s, kind)
    got = _measured(s)
    humana = next(v for k, v in got["groups"].items() if k.startswith("Humana"))
    assert humana == {"p95": 60 if received else NO_ANSWER_DAYS, "n": 50}, got
    s.close()


# ---------------------------------------------------- the received date decides a same-day answer

@pytest.mark.parametrize("kind", STORES)
@pytest.mark.parametrize("received", [False, True], ids=["no_received_date", "received_date"])
def test_a_same_day_answer_received_that_day_is_its_sends_though_that_send_is_answered_again(tmp_path, kind, received,
                                                                                            monkeypatch):
    """Sent July 1 and again September 1; Anthem answered September 1, and paid a little more September 20 with no
    reversal (an answer of its own). With the received date (September 1) the September 1 answer is that day's send's
    (0 days) and the July send is not measured. With none, the September 1 send has a later answer of its own, so it is
    read as a bill sent again because of the September 1 answer (7324fe5): that answer is the July send's (62 days)
    and the later one the September 1 send's (19 days)."""
    s = _store3(tmp_path, kind)
    on = "20260901" if received else None
    send(s, tmp_path, [clm837(C, LINE)], "20260701")
    send(s, tmp_path, [clm837(C, LINE)], "20260901")
    _remits(s, tmp_path, [_received(answer(C, dos="20260820"), on)], "20260901")
    _later(s, tmp_path, [C], "added", "20260920", on)
    want = ([("2026-09-01", "2026-09-01")] if received else [("2026-07-01", "2026-09-01"), ("2026-09-01", "2026-09-20")])
    s = _as_loaded(s, kind)
    assert _pairs(s, monkeypatch) == want
    s.close()


@pytest.mark.parametrize("kind", STORES)
@pytest.mark.parametrize("earlier", ["20260701", "20260828"])
def test_a_same_day_answer_received_the_day_before_its_837s_date(tmp_path, kind, earlier, monkeypatch):
    """An 837 is dated by the day its file was made, sometimes the day after the payer received it (an evening batch).
    Sent `earlier` and again September 1; Anthem answered September 1 a claim it received August 31. With no send in the
    week up to August 31 (the July send), the September 1 file is the claim Anthem received: 0 days, as C-3's reading
    of the received date has it (states.answered_received). With a send August 28, that send may be the claim received,
    and the answer is its (4 days)."""
    s = _store3(tmp_path, kind)
    send(s, tmp_path, [clm837(C, LINE)], earlier)
    send(s, tmp_path, [clm837(C, LINE)], "20260901")
    _remits(s, tmp_path, [_received(answer(C, dos="20260820"), "20260831")], "20260901")
    first = "2026-09-01" if earlier == "20260701" else "2026-08-28"
    s = _as_loaded(s, kind)
    assert _pairs(s, monkeypatch) == [(first, "2026-09-01")]
    s.close()


@pytest.mark.parametrize("kind", STORES)
def test_a_same_day_answer_received_before_an_earlier_send_is_that_sends(tmp_path, kind, monkeypatch):
    """Sent June 1, August 1 and September 1; Anthem answered September 1 a claim it received July 1. The answer is the
    latest send's on or before that day, June 1 (92 days); the August and September sends are not measured."""
    s = _store3(tmp_path, kind)
    for day in ("20260601", "20260801", "20260901"):
        send(s, tmp_path, [clm837(C, LINE)], day)
    _remits(s, tmp_path, [_received(answer(C, dos="20260820"), "20260701")], "20260901")
    s = _as_loaded(s, kind)
    assert _pairs(s, monkeypatch) == [("2026-06-01", "2026-09-01")]
    s.close()


@pytest.mark.parametrize("kind", STORES)
def test_a_same_day_answer_received_before_every_send_on_file_is_not_measured(tmp_path, kind, monkeypatch):
    """Sent August 20 and September 1; Anthem answered September 1 a claim it received August 10, before either send: the
    claim it answered is not on file, so no send is measured from that answer (it is not the September 1 send's 0 days)."""
    s = _store3(tmp_path, kind)
    send(s, tmp_path, [clm837(C, LINE)], "20260820")
    send(s, tmp_path, [clm837(C, LINE)], "20260901")
    _remits(s, tmp_path, [_received(answer(C, dos="20260820"), "20260810")], "20260901")
    s = _as_loaded(s, kind)
    assert _pairs(s, monkeypatch) == []
    s.close()


# ------------------------------- C2-3: a claim id's only send, answered that day and answered again later

@pytest.mark.parametrize("kind", STORES)
@pytest.mark.parametrize("later", ["added", "reprocessed", "crossover"])
def test_the_only_send_answered_the_day_it_went_and_answered_again_later_reads_0_days(tmp_path, kind, later, monkeypatch):
    """The claim id's only send, September 1, answered by Anthem that day; answered again September 20 with no send
    between (Anthem's added payment, its reprocessing, or Humana's crossover answer). The September 1 answer is that
    send's first answer: one pair, 0 days. With no send before it, a same-day send is its answer's send whatever later
    answers come; dropping that branch measured the send to the September 20 answer (19 days)."""
    s = _store3(tmp_path, kind)
    send(s, tmp_path, [clm837(C, LINE)], "20260901")
    _remits(s, tmp_path, [answer(C, dos="20260820")], "20260901")
    _later(s, tmp_path, [C], later, "20260920")
    s = _as_loaded(s, kind)
    assert _pairs(s, monkeypatch) == [("2026-09-01", "2026-09-01")]
    s.close()


@pytest.mark.parametrize("kind", STORES)
@pytest.mark.parametrize("later", ["added", "reprocessed", "crossover"])
def test_a_real_time_payer_answered_again_later_keeps_the_floor(tmp_path, kind, later):
    """25 bills sent to Anthem September 1 (each claim id's only send) and answered that day; each answered again later
    with no send between (Anthem's added payment or its reprocessing November 1, or Humana's crossover answer October
    15). Each send's first answer is Anthem's of September 1: 25 answers of 0 days, Anthem at the floor, and no answer
    of Humana's measured. Measured to the later answer, Anthem read 61 days (or Humana 44)."""
    s = _store3(tmp_path, kind)
    ids = [f"CB0000K{i:02d}C017" for i in range(1, 26)]
    send(s, tmp_path, [clm837(c, LINE) for c in ids], "20260901")
    _remits(s, tmp_path, [answer(c, dos="20260820") for c in ids], "20260901")
    _later(s, tmp_path, ids, later, "20261015" if later == "crossover" else "20261101")
    s = _as_loaded(s, kind)
    got = _measured(s, "2026-12-01")
    assert {k.split()[0]: v for k, v in got["groups"].items()} == {"Anthem": {"p95": NO_ANSWER_DAYS, "n": 25}}, got
    s.close()
