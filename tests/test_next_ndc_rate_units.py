"""A drug line answered under its NDC (detect.NDC_ANSWER) is read at the billed code's units (SVC07), never at SVC05's
NDC quantity: a dose paid its rate per unit is not short beside NDC answers. Invented data only, both store kinds."""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch.detect import Detector  # noqa: E402
from tests.test_837_sends import KINDS, _remits, _store  # noqa: E402
from tests.test_features import claim, clean_visits  # noqa: E402

NDC = "99999000002"         # an invented 11-digit drug code
DOS = "20260901"
TODAY = "2026-10-01"


def ndc_line(i: int) -> str:
    """J3301 billed 4 units (40 mg, $40.00), answered under its NDC: SVC05 1 (the NDC's own quantity, one vial), SVC06 the
    billed J-code, SVC07 the 4 units billed; allowed and paid $20.00 ($5.00 a unit)."""
    return claim(i, f"SVC*N4:{NDC}*40.00*20.00**1*HC:J3301*4~DTM*472*{DOS}~CAS*CO*45*20.00~AMT*B6*20.00~", dos=DOS)


def hc_line(i: int) -> str:
    """J3301 billed 1 unit (10 mg, $10.00), answered under the J-code: allowed and paid $5.00, the same $5.00 a unit."""
    return claim(i, f"SVC*HC:J3301*10.00*5.00**1~DTM*472*{DOS}~CAS*CO*45*5.00~AMT*B6*5.00~", dos=DOS)


@pytest.mark.parametrize("kind", KINDS)
def test_a_drug_paid_its_rate_per_unit_is_not_short_against_ndc_answers_read_as_one_unit(tmp_path, kind):
    """25 doses of 4 units answered under the NDC at $20.00 and one dose of 1 unit answered under the J-code at $5.00: the
    payer pays $5.00 a unit every time. Nothing is short: no rate item for the 1-unit dose (the NDC answers' SVC05 counts
    the NDC's own quantity, not the J-code's units, so they are no 1-unit J-code payments)."""
    s = _store(tmp_path, kind)
    claims = clean_visits(500, 25, "99214", "223.65", "117.60", dos=DOS)
    claims += [ndc_line(1 + i) for i in range(25)] + [hc_line(100)]
    _remits(s, tmp_path, claims, "20260915")
    Detector(s, run_id="t", today=TODAY).run()
    got = [dict(r) for r in s.query(
        "SELECT signal, procedure_code, expected_cents, shortfall_cents FROM findings WHERE patient_control_number=? "
        "AND COALESCE(stale,0)=0", ("CB0000100C017",))]
    assert got == [], got
    s.close()
