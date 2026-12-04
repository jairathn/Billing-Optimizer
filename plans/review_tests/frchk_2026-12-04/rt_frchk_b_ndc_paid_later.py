"""Lens B (NDC answers), independent check of 7324fe5. The commonest NDC story (#692): a drug denied under its J-code for
missing information (CO-16, no NDC on the claim), billed again with the NDC on a new submission of the same bill, and paid
in full under the NDC with no SVC07. The payment answers the whole line (paid plus adjustments come to the charge), as the
same payment under the J-code does. 7324fe5 reads the NDC answer's unknown units as 1 (paid_units_of's fallback) and
holds the denial open as 'partly paid 1 of 4 units' in Work now, valued from the NDC payment read at SVC05 as $20.00 a
unit times 4 units ($40.00, the whole charge), unless the claim file of the new submission is on file. Invented data only,
both store kinds."""
from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch.detect import Detector  # noqa: E402
from tests.test_837_sends import KINDS, _remits, _store, clm837, send  # noqa: E402
from tests.test_features import claim, clean_visits  # noqa: E402

NDC = "99999000002"         # an invented 11-digit drug code
DOS = "20260901"


def pcn(i: int, sub: str = "C017") -> str:
    return f"CB{i:07d}{sub}"


def denial(s, i: int) -> dict:
    rows = [dict(r) for r in s.query(
        "SELECT signal, expected_cents, shortfall_cents, work_state, status, evidence FROM findings "
        "WHERE patient_control_number=? AND COALESCE(stale,0)=0", (pcn(i),))]
    assert len(rows) == 1, rows
    r = rows[0]
    return {"signal": r["signal"], "work_state": r["work_state"], "status": r["status"],
            "partly_paid": "partly_paid" in json.loads(r["evidence"] or "{}"), "shortfall_cents": r["shortfall_cents"]}


def hc4(i: int, paid: str, cas: str, sub: str = "C017") -> str:
    """Four units of J3301 ($40.00) answered under the J-code on submission `sub` of bill i."""
    amt = f"AMT*B6*{paid}~" if float(paid) > 0 else ""
    return claim(i, f"SVC*HC:J3301*40.00*{paid}**4~DTM*472*{DOS}~{cas}{amt}", dos=DOS).replace("C017*", f"{sub}*", 1)


def ndc_paid(i: int, sub: str) -> str:
    """The same four units paid $20.00 in full under the NDC (SVC05 1, one vial; no SVC07) on submission `sub`."""
    return claim(i, f"SVC*N4:{NDC}*40.00*20.00**1*HC:J3301~DTM*472*{DOS}~CAS*CO*45*20.00~AMT*B6*20.00~",
                 dos=DOS).replace("C017*", f"{sub}*", 1)


@pytest.mark.parametrize("kind", KINDS)
def test_drug_denial_paid_in_full_under_its_ndc_on_the_bills_next_submission_is_not_work_now(tmp_path, kind):
    """The payer pays J3301 $5.00 a unit (five 4-unit lines, $20.00). Bills 101, 102 and 103 each bill four units of J3301
    ($40.00) on C017, denied CO-16 under the J-code, and again on C024, paid $20.00 in full. Bill 103's C024 answer is under
    the J-code: the denial is done. Bills 101 and 102 are answered under the NDC (no SVC07); bill 102's C017 claim file is
    on file (4 units), neither bill's C024 claim file is. Their denials are paid as fully as bill 103's: not Work now."""
    s = _store(tmp_path, kind)
    claims = clean_visits(500, 25, "99214", "223.65", "117.60", dos=DOS) + [hc4(1 + k, "20.00", "CAS*CO*45*20.00~") for k in range(5)]
    _remits(s, tmp_path, claims + [hc4(i, "0.00", "CAS*CO*16*40.00~") for i in (101, 102, 103)], "20260915")
    _remits(s, tmp_path, [ndc_paid(101, "C024"), ndc_paid(102, "C024"), hc4(103, "20.00", "CAS*CO*45*20.00~", sub="C024")],
            "20261010")
    send(s, tmp_path, [clm837(pcn(102), [("J3301", "40.00", DOS, "", 4)])], "20260902")
    Detector(s, run_id="t", today="2026-10-20").run()
    done = denial(s, 103)
    assert (done["work_state"], done["status"], done["partly_paid"]) == ("done", "resolved", False), done
    got = {i: denial(s, i) for i in (101, 102)}
    assert {i: (g["work_state"], g["status"], g["partly_paid"]) for i, g in got.items()} == {
        101: ("done", "resolved", False), 102: ("done", "resolved", False)}, got
    s.close()
