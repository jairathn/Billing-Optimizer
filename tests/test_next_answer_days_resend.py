"""The answer time after a send (detect.ANSWER_DAYS_META; states._answer_wait reads it: how long a bill sent again waits for
its answer) is measured from each answer back to the latest send of that claim id on or before it.

Before, each send was paired with the first answer on or after it, so a send nobody answered, followed by a second send of
the same claim id that was answered, counted the whole time from the first send to the answer to the second. On the private
copy one payer group measured 189 days that way while every other group measured 30 to 68, and items sent again to that
group came back months late. A claim sent once and answered late still counts its whole wait.

Every claim, payer, amount and date here is invented. Both store kinds."""
from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch.detect import ANSWER_DAYS_META, NO_ANSWER_DAYS, Detector  # noqa: E402
from tests.test_837_sends import HUMANA, KINDS, _remits, _store, answer, clm837, send  # noqa: E402

LINE = [("99214", "223.65", "20260520")]


def _measured(s) -> dict:
    Detector(s, run_id="r1", today="2026-11-10")._answer_days_837("2026-11-10")
    return json.loads(s.conn.execute("SELECT value FROM meta WHERE key=?", (ANSWER_DAYS_META,)).fetchone()[0])


@pytest.mark.parametrize("kind", KINDS)
def test_an_answer_is_measured_from_the_latest_send_of_its_claim_before_it(tmp_path, kind):
    """25 claims sent to Anthem on June 1, sent again under the same claim ids on September 15, and answered October 5: 20
    days each (the June sends had no answer). 25 claims sent to Humana once on June 1 and answered August 20: 80 days
    each. Anthem's 95th percentile is the floor (NO_ANSWER_DAYS), not 126 days; Humana's stays 80. (A time over 90 days is not
    waited for, whoever measured it: tests/test_how_long_a_claim_waits.py, 1 Jan 2027.)"""
    s = _store(tmp_path, kind)
    resent = [f"CB0000R{i:02d}C017" for i in range(1, 26)]
    once = [f"CB0000S{i:02d}C017" for i in range(1, 26)]
    send(s, tmp_path, [clm837(c, LINE) for c in resent] + [clm837(c, LINE, payer=HUMANA) for c in once], "20260601")
    send(s, tmp_path, [clm837(c, LINE) for c in resent], "20260915")
    _remits(s, tmp_path, [answer(c, dos="20260520") for c in once], "20260820", payer="HUMANA", payer_id="HUMNA")
    _remits(s, tmp_path, [answer(c, dos="20260520") for c in resent], "20261005")
    got = _measured(s)
    groups = got["groups"]
    anthem = next(v for k, v in groups.items() if k.startswith("Anthem"))
    humana = next(v for k, v in groups.items() if k.startswith("Humana"))
    assert anthem == {"p95": max(NO_ANSWER_DAYS, 20), "n": 25}, groups
    assert humana == {"p95": 80, "n": 25}, groups
    assert got["all"]["n"] == 50, got["all"]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_claim_denied_then_sent_again_counts_each_answer_from_its_own_send(tmp_path, kind):
    """25 claims sent to Anthem on June 1 and denied June 21 (20 days), then sent again July 1 and paid August 10 (40 days):
    both answers count, each from its own send."""
    s = _store(tmp_path, kind)
    ids = [f"CB0000D{i:02d}C017" for i in range(1, 26)]
    send(s, tmp_path, [clm837(c, LINE) for c in ids], "20260601")
    _remits(s, tmp_path, [answer(c, status="4", paid="0.00", dos="20260520") for c in ids], "20260621")
    send(s, tmp_path, [clm837(c, LINE) for c in ids], "20260701")
    _remits(s, tmp_path, [answer(c, dos="20260520") for c in ids], "20260810")
    got = _measured(s)
    anthem = next(v for k, v in got["groups"].items() if k.startswith("Anthem"))
    assert anthem == {"p95": max(NO_ANSWER_DAYS, 40), "n": 50}, got["groups"]
    s.close()
