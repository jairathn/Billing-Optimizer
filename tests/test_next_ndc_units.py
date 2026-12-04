"""A drug line the payer answers under its NDC is read as the billed J-code (detect.NDC_ANSWER), with the billed code's units:
SVC07 where the payer gives them, never SVC05, which under an NDC counts the drug's own quantity (a vial, a milliliter). With
no SVC07 its units are unknown: no per-unit rate is read from it or held against it. Invented data only, both store kinds."""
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
ONE_UNIT_CLAIM = "CB0000100C017"


def _items(s) -> list[dict]:
    return [dict(r) for r in s.query(
        "SELECT signal, procedure_code, expected_cents, shortfall_cents FROM findings WHERE patient_control_number=? "
        "AND COALESCE(stale,0)=0", (ONE_UNIT_CLAIM,))]


def _run(s, tmp_path, lines: list[str]) -> None:
    claims = clean_visits(500, 25, "99214", "223.65", "117.60", dos=DOS) + lines
    _remits(s, tmp_path, claims, "20260915")
    Detector(s, run_id="t", today=TODAY).run()


def _ndc(i: int, svc: str, money: str) -> str:
    return claim(i, f"SVC*N4:{NDC}*{svc}~DTM*472*{DOS}~{money}~", dos=DOS)


@pytest.mark.parametrize("kind", KINDS)
def test_a_dose_answered_under_its_ndc_with_the_billed_units_is_read_at_those_units(tmp_path, kind):
    """25 doses of J3301, 4 units each ($40.00), answered under the NDC: SVC05 1 (one vial), SVC06 the billed J-code, SVC07
    the 4 units billed; paid $20.00, $5.00 a unit. One dose of 1 unit answered under the J-code at $5.00. The payer pays
    $5.00 a unit every time: nothing is short."""
    s = _store(tmp_path, kind)
    ndc = [_ndc(1 + i, "40.00*20.00**1*HC:J3301*4", "CAS*CO*45*20.00~AMT*B6*20.00") for i in range(25)]
    one = claim(100, f"SVC*HC:J3301*10.00*5.00**1~DTM*472*{DOS}~CAS*CO*45*5.00~AMT*B6*5.00~", dos=DOS)
    _run(s, tmp_path, ndc + [one])
    assert _items(s) == []
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_dose_answered_under_its_ndc_with_no_billed_units_gives_no_rate(tmp_path, kind):
    """The same 25 doses answered under the NDC with SVC05 1 and no SVC07 (how this practice's payers answer drugs under an
    NDC): the units of the billed code are unknown, so no rate is read from them. Read as one unit each, they made the payer's
    rate $20.00 a unit and the one-unit dose paid $5.00 looked $5.00 short (capped at its charge)."""
    s = _store(tmp_path, kind)
    ndc = [_ndc(1 + i, "40.00*20.00**1*HC:J3301", "CAS*CO*45*20.00~AMT*B6*20.00") for i in range(25)]
    one = claim(100, f"SVC*HC:J3301*10.00*5.00**1~DTM*472*{DOS}~CAS*CO*45*5.00~AMT*B6*5.00~", dos=DOS)
    _run(s, tmp_path, ndc + [one])
    assert _items(s) == []
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_one_unit_doses_answered_under_their_ndc_still_make_the_payers_rate(tmp_path, kind):
    """25 one-unit doses answered under the NDC with SVC07 1, paid $50.00 each: the payer's rate for J3301 is $50.00 a unit,
    as if answered under the J-code. A one-unit dose answered under the J-code and paid $30.00 is $20.00 short."""
    s = _store(tmp_path, kind)
    ndc = [_ndc(1 + i, "100.00*50.00**1*HC:J3301*1", "CAS*CO*45*50.00~AMT*B6*50.00") for i in range(25)]
    one = claim(100, f"SVC*HC:J3301*100.00*30.00**1~DTM*472*{DOS}~CAS*CO*45*70.00~AMT*B6*30.00~", dos=DOS)
    _run(s, tmp_path, ndc + [one])
    got = _items(s)
    assert [(r["signal"], r["procedure_code"], r["expected_cents"], r["shortfall_cents"]) for r in got] == [
        ("UNDERPAID_VS_OWN_RATE", "J3301", 5000, 2000)], got
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_doses_answered_under_their_ndc_with_no_billed_units_are_no_amount_a_product_pays(tmp_path, kind):
    """J3301 is paid $50.00 a unit on 25 PPO claims (filing indicator 12) in a Kentucky office. Three HMO doses (HM) answered
    under the NDC with SVC05 1 and no SVC07 were allowed $20.00 each: their units are unknown, so they are no amount the HMO
    product pays for a unit of J3301. An HMO dose of one unit answered under the J-code and allowed $20.00 is $30.00 short,
    never 'paid its own product's amount'."""
    from tests.test_plan_rates import DR, claim as pclaim, many, pcn, types, visit
    from tests.test_sizes_and_rates import DOC, World
    w = World(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1))            # (Medicare's carrier that day: the office is in Kentucky)
    doses = [pclaim(200 + k, f"SVC*N4:{NDC}*40.00*20.00**1*HC:J3301~DTM*472*20260401~CAS*CO*45*20.00~AMT*B6*20.00~",
                    "40.00", "20.00", cfi="HM") for k in range(3)]
    w.remit(many(100, 25, "J3301", "100.00", "50.00") + doses, "20260420")
    w.remit([visit(800, "J3301", "100.00", "20.00", cfi="HM")], "20260425")
    w.run(today="2026-06-15")
    got = {r["patient_control_number"]: r["shortfall_cents"] for r in w.rows("signal='UNDERPAID_VS_OWN_RATE'")}
    assert got == {pcn(800): 3000}, got
    w.store.close()
