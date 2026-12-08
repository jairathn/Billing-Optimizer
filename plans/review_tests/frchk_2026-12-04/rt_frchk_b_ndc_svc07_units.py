"""Lens B (NDC answers), independent check of 7324fe5. A drug line answered under its NDC with SVC07 is read at SVC07's
units (the billed code's). A dose of 2 or 4 units paid short per unit against the payer's own one-unit rate is a real
shortfall at the per-unit gap times the units. Invented data only, both store kinds."""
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


def items(s, i: int) -> list[tuple]:
    return [(r["signal"], r["expected_cents"], r["shortfall_cents"]) for r in s.query(
        "SELECT signal, expected_cents, shortfall_cents FROM findings WHERE patient_control_number=? AND COALESCE(stale,0)=0",
        (f"CB{i:07d}C017",))]


def ndc(i: int, charge: str, paid: str, svc07: int) -> str:
    """J3301 answered under the NDC: SVC05 1 (one vial), SVC06 the J-code, SVC07 the billed units."""
    return claim(i, f"SVC*N4:{NDC}*{charge}*{paid}**1*HC:J3301*{svc07}~DTM*472*{DOS}~"
                    f"CAS*CO*45*{float(charge) - float(paid):.2f}~AMT*B6*{paid}~", dos=DOS)


@pytest.mark.parametrize("kind", KINDS)
def test_drug_dose_answered_under_its_ndc_with_svc07_units_paid_short_per_unit_is_listed(tmp_path, kind):
    """The payer pays J3301 $50.00 a unit (25 one-unit lines). Claim 100: 4 units ($400.00) answered under the NDC with
    SVC07 4, paid $120.00 ($30.00 a unit): $80.00 short. Claim 102: 2 units ($200.00), SVC07 2, paid $60.00: $40.00 short.
    Neither is listed on 7324fe5 (nor is the same 4-unit dose answered under the J-code: drug lines of more than one unit
    are never held to the payer's rate)."""
    s = _store(tmp_path, kind)
    rate = [claim(1 + k, f"SVC*HC:J3301*100.00*50.00**1~DTM*472*{DOS}~CAS*CO*45*50.00~AMT*B6*50.00~", dos=DOS) for k in range(25)]
    _remits(s, tmp_path, clean_visits(500, 25, "99214", "223.65", "117.60", dos=DOS) + rate
            + [ndc(100, "400.00", "120.00", 4), ndc(102, "200.00", "60.00", 2)], "20260915")
    Detector(s, run_id="t", today=TODAY).run()
    assert {i: items(s, i) for i in (100, 102)} == {100: [("UNDERPAID_VS_OWN_RATE", 20000, 8000)],
                                                     102: [("UNDERPAID_VS_OWN_RATE", 10000, 4000)]}
    s.close()
