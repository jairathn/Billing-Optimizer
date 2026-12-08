"""Lens B (NDC answers), independent check of 7324fe5. A drug denial answered under the NDC with no SVC07 is valued by
archive rule 10 (archive_rules.drug_expected) at the payer's own price per unit times Ans.billed_units, which is
abs(SVC07 or SVC05 or 1): SVC05, the drug's own quantity under an NDC (a vial, a milliliter), not the billed code's units.
The commit says SVC05 is never read as the billed code's units. Invented data only, both store kinds."""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch.detect import Detector  # noqa: E402
from tests.test_837_sends import KINDS, _remits, _store, clm837, send  # noqa: E402
from tests.test_features import claim, clean_visits  # noqa: E402

NDC = "99999000002"         # an invented 11-digit drug code
DOS = "20260901"
TODAY = "2026-10-01"


def pcn(i: int) -> str:
    return f"CB{i:07d}C017"


def items(s, i: int) -> list[tuple]:
    return [(r["signal"], r["expected_cents"], r["shortfall_cents"]) for r in s.query(
        "SELECT signal, expected_cents, shortfall_cents FROM findings WHERE patient_control_number=? AND COALESCE(stale,0)=0",
        (pcn(i),))]


def hc4(i: int, paid: str, cas: str) -> str:
    """Four units of J3301 ($40.00) answered under the J-code."""
    amt = f"AMT*B6*{paid}~" if float(paid) > 0 else ""
    return claim(i, f"SVC*HC:J3301*40.00*{paid}**4~DTM*472*{DOS}~{cas}{amt}", dos=DOS)


def ndc_denied(i: int, svc05: str) -> str:
    """Four units of J3301 ($40.00) denied for missing information (CO-16), answered under the NDC with SVC05 the drug's
    own quantity and no SVC07."""
    return claim(i, f"SVC*N4:{NDC}*40.00*0.00**{svc05}*HC:J3301~DTM*472*{DOS}~CAS*CO*16*40.00~", dos=DOS)


@pytest.mark.parametrize("kind", KINDS)
def test_ndc_drug_denial_with_no_svc07_is_valued_at_the_bills_units(tmp_path, kind):
    """The payer pays J3301 $5.00 a unit (five 4-unit lines paid $20.00). The 837s bill claims 100, 101 and 102 four units of
    J3301 each ($40.00). Claim 101 is denied CO-16 under the J-code: $20.00 to recover. Claims 100 and 102 are the same
    denial answered under the NDC with no SVC07, SVC05 1 (one 1 mL vial) and SVC05 10 (ten 0.1 mL): the billed units are
    the bill's 4, worth $20.00 each. 7324fe5 lists claim 100 at $5.00 (1 unit) and claim 102 at $40.00 (10 units, capped
    at the charge)."""
    s = _store(tmp_path, kind)
    claims = clean_visits(500, 25, "99214", "223.65", "117.60", dos=DOS) + [hc4(1 + k, "20.00", "CAS*CO*45*20.00~") for k in range(5)]
    _remits(s, tmp_path, claims + [ndc_denied(100, "1"), hc4(101, "0.00", "CAS*CO*16*40.00~"), ndc_denied(102, "10")], "20260915")
    send(s, tmp_path, [clm837(pcn(i), [("J3301", "40.00", DOS, "", 4)]) for i in (100, 101, 102)], "20260902")
    Detector(s, run_id="t", today=TODAY).run()
    assert items(s, 101) == [("DENIED_MISSING_INFO", 2000, 2000)]                  # the same denial under the J-code
    assert {i: items(s, i) for i in (100, 102)} == {100: [("DENIED_MISSING_INFO", 2000, 2000)],
                                                     102: [("DENIED_MISSING_INFO", 2000, 2000)]}
    s.close()
