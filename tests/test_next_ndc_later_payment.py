"""A drug denied under its NDC and paid in full on a later answer recovered the whole later payment, whichever code the
payer answered it under: the units of both answers are SVC05's, the J-code's units as the practice's payers send them
(tests/test_next_ndc_units.py). Read with the denied NDC line's units unknown (taken as 1) and the payment's 200 units, a
$286.40 drug recovered $1.43. Every claim, payer, drug code, amount and date here is invented; both store kinds."""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch.detect import Detector  # noqa: E402
from tests.test_837_sends import KINDS, _remits, _store  # noqa: E402
from tests.test_features import claim, clean_visits  # noqa: E402

NDC = "99999000003"         # an invented 11-digit drug code
DOS = "20260901"
TODAY = "2026-11-02"


def _drug(seq: int, how: str, paid: str, cas: str) -> str:
    """The bill's J7345 line billed $370.00 for 200 units, answered under its NDC ('ndc': SVC01 the NDC, SVC05 200, SVC06
    the billed J-code, no SVC07) or under the J-code ('hc'), on the bill's claim id of submission `seq`."""
    allowed = f"AMT*B6*{paid}~" if float(paid) > 0 else ""
    head = f"N4:{NDC}*370.00*{paid}**200*HC:J7345" if how == "ndc" else f"HC:J7345*370.00*{paid}**200"
    return claim(1, f"SVC*{head}~DTM*472*{DOS}~{cas}{allowed}", dos=DOS).replace("CB0000001C017", f"CB0000001C{seq:03d}", 1)


def _items(tmp_path, kind: str, paid_how: str) -> list[dict]:
    s = _store(tmp_path, kind)
    _remits(s, tmp_path, clean_visits(500, 25, "99214", "223.65", "117.60", dos=DOS), "20260915")
    _remits(s, tmp_path, [_drug(17, "ndc", "0.00", "CAS*CO*16*370.00~")], "20260915")
    # the bill sent again and paid in full on 10 October, under the J-code or under the NDC again
    _remits(s, tmp_path, [_drug(18, paid_how, "286.40", "CAS*CO*45*83.60~")], "20261010")
    _remits(s, tmp_path, clean_visits(600, 3, "99214", "223.65", "117.60", dos="20261020"), "20261030")
    Detector(s, run_id="t", today=TODAY).run()
    got = [dict(r) for r in s.query(
        "SELECT patient_control_number AS pcn, signal, work_state, shortfall_cents, recovered_cents FROM findings "
        "WHERE procedure_code='J7345' AND COALESCE(stale,0)=0 ORDER BY patient_control_number, signal")]
    s.close()
    return got


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("paid_how", ["hc", "ndc"])
def test_a_drug_denied_under_its_ndc_and_paid_in_full_later_recovers_the_whole_payment(tmp_path, kind, paid_how):
    got = _items(tmp_path, kind, paid_how)
    assert got == [{"pcn": "CB0000001C017", "signal": "DENIED_MISSING_INFO", "work_state": "done", "shortfall_cents": 28640,
                    "recovered_cents": 28640}], got
