"""A drug line answered under its NDC (detect.NDC_ANSWER) is read exactly as the same answer under the J-code, its units
too: SVC05 the units paid and SVC07, where the payer sends it, the units billed. The practice's payers put the J-code's units
in SVC05 under an NDC (tests/test_next_ndc_units.py), so an answer naming fewer units paid than billed means what it means
under the J-code. Invented data only, both store kinds."""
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
COLS = ("patient_control_number", "signal", "procedure_code", "expected_cents", "shortfall_cents", "work_state")


def _world(tmp_path, kind: str, how: str) -> list[tuple]:
    """25 doses of J3301 billed 4 units ($40.00) and answered with SVC05 1 and SVC07 4, allowed and paid $20.00, under the
    NDC ('ndc') or under the J-code ('hc'); and one dose of 1 unit answered under the J-code at $5.00."""
    tmp_path.mkdir()
    s = _store(tmp_path, kind)
    head = f"N4:{NDC}*40.00*20.00**1*HC:J3301*4" if how == "ndc" else "HC:J3301*40.00*20.00**1**4"
    doses = [claim(1 + i, f"SVC*{head}~DTM*472*{DOS}~CAS*CO*45*20.00~AMT*B6*20.00~", dos=DOS) for i in range(25)]
    one = claim(100, f"SVC*HC:J3301*10.00*5.00**1~DTM*472*{DOS}~CAS*CO*45*5.00~AMT*B6*5.00~", dos=DOS)
    _remits(s, tmp_path, clean_visits(500, 25, "99214", "223.65", "117.60", dos=DOS) + doses + [one], "20260915")
    Detector(s, run_id="t", today=TODAY).run()
    got = sorted(tuple(r[c] for c in COLS) for r in s.query(
        f"SELECT {', '.join(COLS)} FROM findings WHERE procedure_code='J3301' AND COALESCE(stale,0)=0"))
    s.close()
    return got


@pytest.mark.parametrize("kind", KINDS)
def test_an_ndc_answer_naming_its_units_billed_is_read_as_the_same_answer_under_the_j_code(tmp_path, kind):
    under_ndc, under_hc = _world(tmp_path / "ndc", kind, "ndc"), _world(tmp_path / "hc", kind, "hc")
    assert under_ndc == under_hc, (under_ndc, under_hc)
