"""An answer's wait (detect._answer_days_837) is measured from the latest send of its claim id before the answer; a send
dated the day of the answer is that answer's send only when no send came before it. Invented data only, both store kinds."""
from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch.detect import ANSWER_DAYS_META, Detector  # noqa: E402
from tests.test_837_sends import KINDS, _remits, _store, answer, clm837, send  # noqa: E402

LINE = [("99214", "223.65", "20260520")]


def _measured(s) -> dict:
    Detector(s, run_id="r1", today="2026-11-10")._answer_days_837("2026-11-10")
    return json.loads(s.conn.execute("SELECT value FROM meta WHERE key=?", (ANSWER_DAYS_META,)).fetchone()[0])


@pytest.mark.parametrize("kind", KINDS)
def test_a_bill_sent_again_on_the_day_its_denial_is_dated_does_not_turn_the_denial_into_a_0_day_answer(tmp_path, kind):
    """25 claims sent to Anthem on June 1 and denied with a payment date of July 11 (40 days). The biller sends each again
    that same day, July 11 (BHT04 = the denial's payment date), and Anthem pays them August 15 (35 days after the second
    send). Anthem answers in 35 to 40 days: its 95th percentile is 40. A send dated the day of an answer cannot be the send
    that answer answers (a payer does not answer a claim the day it is sent): the denial is the June send's answer and the
    payment is the July send's. Measured from the latest send on or before each answer, the denial reads 0 days, the
    payment is never measured (the July send's first answer is the denial), and Anthem reads the floor."""
    s = _store(tmp_path, kind)
    ids = [f"CB0000E{i:02d}C017" for i in range(1, 26)]
    send(s, tmp_path, [clm837(c, LINE) for c in ids], "20260601")
    _remits(s, tmp_path, [answer(c, status="4", paid="0.00", dos="20260520") for c in ids], "20260711")
    send(s, tmp_path, [clm837(c, LINE) for c in ids], "20260711")
    _remits(s, tmp_path, [answer(c, dos="20260520") for c in ids], "20260815")
    got = _measured(s)
    anthem = next(v for k, v in got["groups"].items() if k.startswith("Anthem"))
    assert anthem["p95"] == 40, got["groups"]
    s.close()
