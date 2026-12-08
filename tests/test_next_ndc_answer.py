"""A drug line the payer answers under its NDC (SVC01 N4 and the 11-digit drug code) with the billed J-code beside it
(SVC06 HC:J7345) is an answer to the J-code, not a change of code.

Before, detection read every such line as "the payer changed the code" and left it on the code-change branch: with no rate
on file for the J-code no item was made there, and the denial rules never ran on it. A drug denied for missing information
(CO-16) or as not covered (CO-96) was on no list, while the same denial answered under the J-code was. On the private copy
101 drug lines answered this way were paid nothing (#692). The rule now: an NDC answer is read as the billed J-code with its
modifiers, exactly as the same answer under the J-code, on both store kinds.

Every claim, payer, drug code, amount and date here is invented."""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch.detect import Detector  # noqa: E402
from tests.test_837_sends import KINDS, _remits, _store  # noqa: E402
from tests.test_features import claim, clean_visits  # noqa: E402

NDC = "99999000001"         # an invented 11-digit drug code
DOS = "20260901"
TODAY = "2026-10-01"        # inside every window of a September answer
KEEP = ("signal", "procedure_code", "modifiers", "original_procedure_code", "shortfall_cents", "expected_cents", "carc",
        "work_state", "appeal_deadline")


def drug(i: int, how: str, cas: str, paid: str = "0.00", charge: str = "370.00", mods: str = "") -> str:
    """One claim of one J7345 line answered `how`: 'ndc' (SVC01 the NDC, SVC06 the billed J-code and its modifiers) or
    'hc' (SVC01 the J-code and its modifiers, no SVC06)."""
    m = f":{mods}" if mods else ""
    sv = (f"SVC*N4:{NDC}*{charge}*{paid}**1*HC:J7345{m}~" if how == "ndc" else f"SVC*HC:J7345{m}*{charge}*{paid}**1~")
    allowed = f"AMT*B6*{paid}~" if float(paid) > 0 else ""
    return claim(i, f"{sv}DTM*472*{DOS}~{cas}{allowed}", dos=DOS)


def _items(s, pcn: str) -> list[dict]:
    return [{k: dict(r)[k] for k in KEEP} for r in s.query(
        "SELECT * FROM findings WHERE patient_control_number=? AND COALESCE(stale,0)=0 ORDER BY signal", (pcn,))]


def _world(tmp_path, kind):
    s = _store(tmp_path, kind)
    claims = clean_visits(500, 25, "99214", "223.65", "117.60", dos=DOS)        # remittances that reach the day they are dated
    claims += [drug(1, "ndc", "CAS*CO*16*370.00~"), drug(2, "hc", "CAS*CO*16*370.00~"),
               drug(3, "ndc", "CAS*CO*96*370.00~", mods="JZ"), drug(4, "hc", "CAS*CO*96*370.00~", mods="JZ"),
               drug(5, "ndc", "CAS*CO*45*70.00~", paid="300.00"), drug(6, "hc", "CAS*CO*45*70.00~", paid="300.00")]
    _remits(s, tmp_path, claims, "20260915")
    Detector(s, run_id="t", today=TODAY).run()
    return s


@pytest.mark.parametrize("kind", KINDS)
def test_a_drug_denied_under_its_ndc_is_listed_as_the_same_denial_under_its_j_code(tmp_path, kind):
    s = _world(tmp_path, kind)
    ndc16, hc16 = _items(s, "CB0000001C017"), _items(s, "CB0000002C017")
    assert hc16 and hc16[0]["signal"] == "DENIED_MISSING_INFO" and hc16[0]["procedure_code"] == "J7345", hc16
    assert ndc16 == hc16, (ndc16, hc16)
    ndc96, hc96 = _items(s, "CB0000003C017"), _items(s, "CB0000004C017")
    assert hc96 and hc96[0]["signal"] == "DENIED_NONCOVERED" and hc96[0]["procedure_code"] == "J7345", hc96
    assert "JZ" in (hc96[0]["modifiers"] or ""), hc96
    assert ndc96 == hc96, (ndc96, hc96)
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_drug_paid_under_its_ndc_is_no_item_and_no_change_of_code(tmp_path, kind):
    """The control: a drug paid as billed under its NDC is no item, as under its J-code, and never a change of code."""
    s = _world(tmp_path, kind)
    assert _items(s, "CB0000005C017") == _items(s, "CB0000006C017") == []
    assert not s.query("SELECT 1 FROM findings WHERE signal IN ('CODE_CHANGED', 'DOWNCODE_SVC06') OR procedure_code=?", (NDC,))
    s.close()
