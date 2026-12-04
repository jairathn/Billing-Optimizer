"""Lens B (NDC answers), independent check of 7324fe5. A whole-claim denial lists each code it left unpaid. Archive rule 10
(archive_rules.drug_expected) says a whole-claim denial gets a drug's value for each drug code it lists unpaid, but it only
looks at items with no expected amount at all: a claim that also denied an office visit keeps the visit's value and the
drug's is never added, whether the drug was answered under its J-code or its NDC. Invented data only, both store kinds."""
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
VISIT = f"SVC*HC:99214*223.65*0.00**1~DTM*472*{DOS}~CAS*CO*16*223.65~"


@pytest.mark.parametrize("kind", KINDS)
def test_whole_claim_denial_counts_its_drug_lines_value(tmp_path, kind):
    """The payer allows 99214 $117.60 (25 visits) and J3301 $5.00 a unit (five 4-unit lines, $20.00). Claims 100 and 101
    are denied whole (CO-16) with a 99214 and four units of J3301 ($40.00): 100's drug line under the NDC with SVC07 4, 101's
    under the J-code. Each whole-claim item is worth $117.60 plus $20.00."""
    s = _store(tmp_path, kind)
    paid4 = [claim(1 + k, f"SVC*HC:J3301*40.00*20.00**4~DTM*472*{DOS}~CAS*CO*45*20.00~AMT*B6*20.00~", dos=DOS) for k in range(5)]
    c100 = claim(100, VISIT + f"SVC*N4:{NDC}*40.00*0.00**1*HC:J3301*4~DTM*472*{DOS}~CAS*CO*16*40.00~", status="4", dos=DOS)
    c101 = claim(101, VISIT + f"SVC*HC:J3301*40.00*0.00**4~DTM*472*{DOS}~CAS*CO*16*40.00~", status="4", dos=DOS)
    _remits(s, tmp_path, clean_visits(500, 25, "99214", "223.65", "117.60", dos=DOS) + paid4 + [c100, c101], "20260915")
    Detector(s, run_id="t", today=TODAY).run()
    got = {i: [(r["signal"], r["expected_cents"]) for r in s.query(
        "SELECT signal, expected_cents FROM findings WHERE patient_control_number=? AND COALESCE(stale,0)=0",
        (f"CB{i:07d}C017",))] for i in (100, 101)}
    assert got == {100: [("CLAIM_DENIED_UNPAID", 13760)], 101: [("CLAIM_DENIED_UNPAID", 13760)]}, got
    s.close()
