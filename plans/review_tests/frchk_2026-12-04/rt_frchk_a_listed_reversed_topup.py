"""Independent check of 7324fe5, lens A: the Data tab's count of rate items made too late to list (detect.RATE_PAST_DUE_META).

A late answer's line counts as listed when a newer answer of the payer to the same billed line has an item on file
(Detector._late_listed_elsewhere). The newer answer's item lists only what it reads as short; when that is less than what
the late answer still leaves short, the difference is on no list and must be counted (owner's rule 1: a dollar on no list is
never hidden). Invented data only, both store kinds."""
from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch.detect import RATE_PAST_DUE_META, RATE_SIGNALS, Detector  # noqa: E402
from tests.test_837_sends import KINDS, _store  # noqa: E402
from tests.test_features import NPI, claim, clean_visits, svc  # noqa: E402
from tests.test_remitwatch import remit  # noqa: E402

FEP = "FEDERAL EMPLOYEE PROGRAM"
PCN = "CB0000200C017"
RATE = 11760          # what the plan pays for the visit (25 clean visits at $117.60)
FIRST_PAID = 9000     # 15 April
OWED = RATE - FIRST_PAID


def _clp(status: str, paid: str, allowed: str | None, cas: str, charge: str = "223.65", units: str = "1") -> str:
    return (f"CLP*{PCN}*{status}*{charge}*{paid}*0.00*12*PCX{PCN[-4:]}*11~NM1*QC*1*SAMPLE*PAT****MI*M00000200~"
            f"NM1*82*2*TEST PROVIDER*****XX*{NPI}~REF*CE*{FEP}~DTM*232*20260401~"
            f"SVC*HC:99214*{charge}*{paid}**{units}~DTM*472*20260401~{cas}" + (f"AMT*B6*{allowed}~" if allowed else ""))


def _put(s, tmp_path, claims: list[str], day: str, plb: str = "") -> None:
    """One remittance per 20 claims, read the way the feeds read them (tests.test_837_sends._remits, with a PLB)."""
    for i in range(0, len(claims), 20):
        n = len(list(tmp_path.glob("*.RMT")))
        p = tmp_path / f"r{n:04d}.RMT"
        p.write_bytes(remit("".join(claims[i:i + 20]), "100.00", payer="ANTHEM", payer_id="ANTHM", seg_count=99,
                            isa_ctrl=f"{n + 1:09d}", pay_date=day, plb=plb))
        s.ingest_835_paths([str(p)])


# 20 May: the payer paid $10.00 more on the visit (allowed $100.00), still $17.60 short of the plan's $117.60
TOP_UP = _clp("1", "10.00", "100.00", "CAS*CO*45*123.65~CAS*OA*94*90.00~")
# 15 June: the payer's reversal of the 20 May answer, as an 835 carries it (CLP02 22, every amount and the units negated)
TOP_UP_REVERSED = _clp("22", "-10.00", None, "CAS*CO*45*-123.65~CAS*OA*94*-90.00~", charge="-223.65", units="-1")


def _world(s, tmp_path) -> None:
    """25 visits paid the plan's $117.60 and one (claim 200) paid $90.00 on 15 April, then the 20 May top-up."""
    claims = clean_visits(1, 25, "99214", "223.65", "117.60", plan=FEP)
    claims.append(claim(200, svc("99214", "223.65", "90.00", "90.00", "CAS*CO*45*133.65~"), plan=FEP))
    _put(s, tmp_path, claims, "20260415")
    _put(s, tmp_path, [TOP_UP], "20260520")


def _other_visit() -> str:
    return claim(300, svc("99214", "223.65", "117.60", "117.60", "CAS*CO*45*106.05~"), plan=FEP)


def _counted(s) -> dict:
    row = s.conn.execute("SELECT value FROM meta WHERE key=?", (RATE_PAST_DUE_META,)).fetchone()
    return json.loads(row[0]) if row else {}


def _listed(s) -> list[tuple]:
    marks = ",".join("?" * len(RATE_SIGNALS))
    return [tuple(r) for r in s.conn.execute(
        f"SELECT signal, work_state, shortfall_cents FROM findings WHERE COALESCE(stale, 0) = 0 "
        f"AND patient_control_number = ? AND signal IN ({marks})", (PCN, *RATE_SIGNALS))]


def _open_listed(s) -> int:
    return sum(c or 0 for _, st, c in _listed(s) if st not in ("done", "accepted"))


@pytest.mark.parametrize("kind", KINDS)
def test_a_top_up_the_payer_took_back_leaves_the_late_answers_dollars_on_a_list_or_counted(tmp_path, kind):
    """15 April: $90.00 on a visit the plan pays $117.60 ($27.60 short). 20 May: a top-up of $10.00 (allowed $100.00).
    15 June: the payer took the $10.00 back with a provider-level adjustment (PLB WO naming the claim) on a remittance that
    pays another visit. The payer has paid $90.00 net, so $27.60 is still owed. On 2 November the 15 April answer's item is
    past our target date (12 October) and not made; the 20 May answer's item is in Work now. What Work now lists for the
    visit plus what the Data tab counts as on no list must hold the $27.60.
    On 7324fe5 Work now lists $17.60 (the 20 May item does not net the takeback) and the count is empty, because the late
    item ($27.60) is taken as listed through the 20 May item: $10.00 is on no list and on no count. On 074f161 the late
    answer was counted ($27.60)."""
    s = _store(tmp_path, kind)
    _world(s, tmp_path)
    _put(s, tmp_path, [_other_visit()], "20260615", plb=f"PLB*1777777772*20261231*WO:{PCN}*10.00~")
    Detector(s, run_id="run-2026-11-02", today="2026-11-02").run()
    listed, counted = _listed(s), _counted(s)
    shown = _open_listed(s) + int(counted.get("open_cents") or 0)
    assert shown >= OWED, (f"listed {listed}, counted {counted}: ${(OWED - shown) / 100:,.2f} of the ${OWED / 100:,.2f} "
                           f"still owed is on no list and on no count")
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_line_whose_newer_answer_lists_nothing_keeps_its_late_dollars_counted(tmp_path, kind):
    """The fix round's own two-line world (tests/test_next_rate_past_due_listed._two_lines, line control numbers L0001 and
    L0002): two 88305 lines paid $50.00 each on 15 April where the plan pays $70.00; on 20 May the payer answered line 1
    again with $5.00 more (allowed $55.00). Line 1 still owes $15.00, line 2 $20.00: $35.00.
    The 20 May item is in Work now at $0.00 (archive rule same_payer_paid_before adds both lines' 15 April payments: the
    known item of $0.00) and the 15 April answer of line 1 ($15.00, past our target date) is taken as listed through it, so
    the count holds line 2 alone: $15.00 is on no list's dollars and on no count. On 074f161 the count held both ($35.00).
    The fix round's test test_two_lines_of_one_code_count_only_the_line_no_answer_lists asserts this (1 item, $20.00)."""
    from tests.test_next_rate_past_due_listed import _two_lines
    s = _store(tmp_path, kind)
    _two_lines(s, tmp_path, ("L0001", "L0002"))
    Detector(s, run_id="run-2026-11-02", today="2026-11-02").run()
    marks = ",".join("?" * len(RATE_SIGNALS))
    listed = [tuple(r) for r in s.conn.execute(
        f"SELECT signal, work_state, shortfall_cents FROM findings WHERE COALESCE(stale, 0) = 0 "
        f"AND patient_control_number = ? AND procedure_code = '88305' AND signal IN ({marks})", (PCN, *RATE_SIGNALS))]
    counted = _counted(s)
    owed = 1500 + 2000
    shown = sum(c or 0 for _, st, c in listed if st not in ("done", "accepted")) + int(counted.get("open_cents") or 0)
    assert shown >= owed, (f"listed {listed}, counted {counted}: ${(owed - shown) / 100:,.2f} of the ${owed / 100:,.2f} "
                           f"still owed is on no list's dollars and on no count")
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_reversed_top_up_lists_what_the_payer_still_owes_not_the_whole_rate(tmp_path, kind):
    """Found on the way, outside lens A and the same on 074f161: 15 April $90.00, 20 May a $10.00 top-up, 15 June the
    payer reversed the 20 May answer (CLP02 22, amounts negated) and sent no new answer. The payer has paid $90.00 net and
    owes $27.60. The 20 May item is resized by archive rule same_day_answers ('reversed_no_answer': 'the whole line is
    unpaid now') to the whole rate, $117.60: Work now lists $90.00 the payer paid on 15 April as still owed."""
    s = _store(tmp_path, kind)
    _world(s, tmp_path)
    _put(s, tmp_path, [TOP_UP_REVERSED], "20260615")
    Detector(s, run_id="run-2026-11-02", today="2026-11-02").run()
    assert _open_listed(s) == OWED, f"listed {_listed(s)}, counted {_counted(s)}"
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_top_up_that_stands_keeps_the_late_answer_off_the_count(tmp_path, kind):
    """The guard the fix round meant, which holds: the top-up stands, Work now lists the $17.60 still short and the count
    is empty."""
    s = _store(tmp_path, kind)
    _world(s, tmp_path)
    Detector(s, run_id="run-2026-11-02", today="2026-11-02").run()
    assert _listed(s) == [("UNDERPAID_VS_OWN_RATE", "work_now", 1760)]
    assert _counted(s) == {}
    s.close()
