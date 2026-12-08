"""Lens B (NDC answers), independent check of 7324fe5. A drug line the payer answers under its NDC with no SVC07 is read
at the bill's units (837 or EMA) where the line is answered in full (the commit's own words). A bill of one unit is a
bill too: the line is then one unit, its short payment is listed, and it is a one-unit price of the payer's rate.
detect.load keeps only bill lines of more than one unit (WHERE units > 1), so _units_from_bill never returns 1, and the
one-off underpayment rule still reads the raw paid_units (now 0 for such a line). Invented data only, both store kinds."""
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
    return [(r["signal"], r["procedure_code"], r["expected_cents"], r["shortfall_cents"]) for r in s.query(
        "SELECT signal, procedure_code, expected_cents, shortfall_cents FROM findings WHERE patient_control_number=? "
        "AND COALESCE(stale,0)=0", (pcn(i),))]


def hc(i: int, charge: str, paid: str) -> str:
    """J3301 answered under the J-code, one unit, paid in full of what the payer allowed."""
    return claim(i, f"SVC*HC:J3301*{charge}*{paid}**1~DTM*472*{DOS}~CAS*CO*45*{float(charge) - float(paid):.2f}~AMT*B6*{paid}~",
                 dos=DOS)


def ndc(i: int, charge: str, paid: str) -> str:
    """J3301 answered under its NDC: SVC05 1 (the drug's own quantity), SVC06 the billed J-code, no SVC07 (how the
    practice's payers answer drugs under an NDC)."""
    return claim(i, f"SVC*N4:{NDC}*{charge}*{paid}**1*HC:J3301~DTM*472*{DOS}~CAS*CO*45*{float(charge) - float(paid):.2f}~"
                    f"AMT*B6*{paid}~", dos=DOS)


@pytest.mark.parametrize("kind", KINDS)
def test_ndc_answer_with_no_svc07_and_a_one_unit_bill_paid_short_is_listed(tmp_path, kind):
    """The payer pays J3301 $50.00 a unit on 25 one-unit lines. The practice's 837 bills claim 100 one unit of J3301
    ($100.00); the payer answers it under the NDC with no SVC07 and pays $30.00, its adjustments accounting for the whole
    charge. The bill gives the line's units (one), so the line is $20.00 short, as the same line answered under the J-code
    (claim 101) is. On 074f161 both were listed; on 7324fe5 the NDC answer is on no list."""
    s = _store(tmp_path, kind)
    claims = clean_visits(500, 25, "99214", "223.65", "117.60", dos=DOS) + [hc(1 + k, "100.00", "50.00") for k in range(25)]
    _remits(s, tmp_path, claims + [ndc(100, "100.00", "30.00"), hc(101, "100.00", "30.00")], "20260915")
    send(s, tmp_path, [clm837(pcn(100), [("J3301", "100.00", DOS, "", 1)]), clm837(pcn(101), [("J3301", "100.00", DOS, "", 1)])],
         "20260902")
    Detector(s, run_id="t", today=TODAY).run()
    assert items(s, 101) == [("UNDERPAID_VS_OWN_RATE", "J3301", 5000, 2000)]       # the same line under the J-code
    assert items(s, 100) == [("UNDERPAID_VS_OWN_RATE", "J3301", 5000, 2000)], items(s, 100)
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_ndc_answers_with_one_unit_bills_make_the_payers_rate(tmp_path, kind):
    """The payer answers 25 one-unit doses of J3301 under the NDC with no SVC07, $50.00 each, and the 837 of each bills one
    unit: the payer's rate for J3301 is $50.00 a unit (the bill gives the units). A one-unit dose answered under the J-code
    and paid $30.00 is $20.00 short. On 074f161 it was listed; on 7324fe5 no rate is read from the NDC answers and the
    short payment is on no list."""
    s = _store(tmp_path, kind)
    claims = clean_visits(500, 25, "99214", "223.65", "117.60", dos=DOS) + [ndc(1 + k, "100.00", "50.00") for k in range(25)]
    _remits(s, tmp_path, claims + [hc(100, "100.00", "30.00")], "20260915")
    send(s, tmp_path, [clm837(pcn(1 + k), [("J3301", "100.00", DOS, "", 1)]) for k in range(25)], "20260902")
    Detector(s, run_id="t", today=TODAY).run()
    assert items(s, 100) == [("UNDERPAID_VS_OWN_RATE", "J3301", 5000, 2000)], items(s, 100)
    s.close()
