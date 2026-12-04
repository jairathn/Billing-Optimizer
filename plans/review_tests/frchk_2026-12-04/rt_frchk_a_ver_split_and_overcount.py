"""Verification of the independent check of 7324fe5, lens A (the Data tab's count of rate items made too late to list,
detect.RATE_PAST_DUE_META, and the items beside it). Invented data only, both store kinds.

- frchk-a-4: a claim the payer answered in two parts (one 88305 line on each claim answer) has its two lines told apart by
  their line control numbers (or their modifiers), yet Detector._late_listed_elsewhere's first rule (the code billed once
  on each of the two answers) takes the older answer of one line as listed through the newer answer of the other.
- frchk-a-6: two 88305 lines with no control numbers, one topped up by $5.00: the count says more than the claim's lines
  still owe.
- frchk-a-3: a top-up the payer reversed with no new answer, analysed day by day (the daily cycle, not one first analysis):
  the reversed answer's item lists the whole rate though the first payment stands."""
from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch.detect import RATE_PAST_DUE_META, RATE_SIGNALS, Detector  # noqa: E402
from tests.test_837_sends import KINDS, _remits, _store  # noqa: E402
from tests.test_features import NPI, claim, clean_visits, svc  # noqa: E402
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # the check's own world, kept beside this file
from rt_frchk_a_listed_reversed_topup import FEP, OWED, PCN, TOP_UP, TOP_UP_REVERSED, _put  # noqa: E402


def _counted(s) -> dict:
    row = s.conn.execute("SELECT value FROM meta WHERE key=?", (RATE_PAST_DUE_META,)).fetchone()
    return json.loads(row[0]) if row else {}


def _listed(s, code: str) -> list[tuple]:
    marks = ",".join("?" * len(RATE_SIGNALS))
    return [tuple(r) for r in s.conn.execute(
        f"SELECT signal, work_state, shortfall_cents, payment_date FROM findings WHERE COALESCE(stale, 0) = 0 "
        f"AND patient_control_number = ? AND procedure_code = ? AND signal IN ({marks})", (PCN, code, *RATE_SIGNALS))]


def _clp(status: str, charge: str, paid: str, lines: list[str]) -> str:
    return (f"CLP*{PCN}*{status}*{charge}*{paid}*0.00*12*PCX{PCN[-4:]}*11~NM1*QC*1*SAMPLE*PAT****MI*M00000200~"
            f"NM1*82*2*TEST PROVIDER*****XX*{NPI}~REF*CE*{FEP}~DTM*232*20260401~" + "".join(lines))


def _svc(code: str, charge: str, paid: str, allowed: str, cas: str, lcn: str | None = None) -> str:
    return (f"SVC*HC:{code}*{charge}*{paid}**1~DTM*472*20260401~{cas}" + (f"REF*6R*{lcn}~" if lcn else "")
            + f"AMT*B6*{allowed}~")


def _split(s, tmp_path, first: tuple, second: tuple) -> None:
    """A claim with two 88305 lines the payer answered in two parts on 15 April (one claim answer per line, each paid
    $50.00 where the plan pays $70.00), then the second line alone again on 20 May with $5.00 more (allowed $55.00).
    first and second are (code with modifiers, line control number)."""
    _remits(s, tmp_path, clean_visits(1, 25, "88305", "120.00", "70.00", plan=FEP), "20260415")
    _remits(s, tmp_path, [_clp("1", "120.00", "50.00", [_svc(first[0], "120.00", "50.00", "50.00", "CAS*CO*45*70.00~", first[1])]),
                          _clp("1", "120.00", "50.00", [_svc(second[0], "120.00", "50.00", "50.00", "CAS*CO*45*70.00~", second[1])])],
            "20260415")
    _remits(s, tmp_path, [_clp("1", "120.00", "5.00", [_svc(second[0], "120.00", "5.00", "55.00",
                                                            "CAS*CO*45*65.00~CAS*OA*94*50.00~", second[1])])], "20260520")


@pytest.mark.parametrize("kind", KINDS)
def test_a_split_claims_other_line_by_control_number_stays_counted(tmp_path, kind):
    """Line 1 (L0001) was answered once, on 15 April, $20.00 short; no item names it (the only item on file is the 20 May
    answer of line 2, L0002). On 2 November its answer is past our target date: its $20.00 must be counted. On 7324fe5
    the first rule of _late_listed_elsewhere (88305 billed once on each claim answer) takes it as listed through line 2's
    item, and the count is empty."""
    s = _store(tmp_path, kind)
    _split(s, tmp_path, ("88305", "L0001"), ("88305", "L0002"))
    Detector(s, run_id="run-2026-11-02", today="2026-11-02").run()
    got = _counted(s)
    assert int(got.get("open_cents") or 0) >= 2000, (
        f"listed {_listed(s, '88305')}, counted {got}: line 1 ($20.00 short, control number L0001) is on no list and not counted")
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_split_claims_other_line_by_modifier_stays_counted(tmp_path, kind):
    """The same with no control numbers: line 1 is 88305, line 2 is 88305-59. Different lines by their modifiers; line 1's
    $20.00 must be counted."""
    s = _store(tmp_path, kind)
    _split(s, tmp_path, ("88305", None), ("88305:59", None))
    Detector(s, run_id="run-2026-11-02", today="2026-11-02").run()
    got = _counted(s)
    assert int(got.get("open_cents") or 0) >= 2000, (
        f"listed {_listed(s, '88305')}, counted {got}: line 1 (88305, no modifier, $20.00 short) is on no list and not counted")
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_two_lines_with_no_control_numbers_never_count_more_than_the_claim_still_owes(tmp_path, kind):
    """frchk-a-6: the fix round's own no-control-number world (tests/test_next_rate_past_due_listed._two_lines): two 88305
    lines paid $50.00 each where the plan pays $70.00, and $5.00 more on 20 May for one of them. The two lines owe $35.00
    in all; the count of dollars on no list says $40.00 (the $5.00 the payer paid is counted as unpaid)."""
    from tests.test_next_rate_past_due_listed import _two_lines
    s = _store(tmp_path, kind)
    _two_lines(s, tmp_path, (None, None))
    Detector(s, run_id="run-2026-11-02", today="2026-11-02").run()
    got = _counted(s)
    assert int(got.get("open_cents") or 0) <= 3500, (
        f"listed {_listed(s, '88305')}, counted {got}: the count says more than the $35.00 the claim's two lines still owe")
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_reversed_top_up_never_lists_the_payment_that_stands_daily_cycle(tmp_path, kind):
    """frchk-a-3 on the daily cycle: analysed after each remittance (20 April, 25 May, 20 June, 2 November). 15 April $90.00
    paid where the plan pays $117.60; 20 May a $10.00 top-up; 15 June the payer reversed the top-up (CLP02 22, amounts
    negated) and sent no new answer. The 15 April payment stands: no item may say more than the $27.60 still owed."""
    s = _store(tmp_path, kind)
    claims = clean_visits(1, 25, "99214", "223.65", "117.60", plan=FEP)
    claims.append(claim(200, svc("99214", "223.65", "90.00", "90.00", "CAS*CO*45*133.65~"), plan=FEP))
    _put(s, tmp_path, claims, "20260415")
    Detector(s, run_id="run-2026-04-20", today="2026-04-20").run()
    _put(s, tmp_path, [TOP_UP], "20260520")
    Detector(s, run_id="run-2026-05-25", today="2026-05-25").run()
    _put(s, tmp_path, [TOP_UP_REVERSED], "20260615")
    Detector(s, run_id="run-2026-06-20", today="2026-06-20").run()
    Detector(s, run_id="run-2026-11-02", today="2026-11-02").run()
    listed = _listed(s, "99214")
    assert listed and max(c or 0 for _, _, c, _ in listed) <= OWED, f"listed {listed}: the line owes ${OWED / 100:,.2f}"
    s.close()
