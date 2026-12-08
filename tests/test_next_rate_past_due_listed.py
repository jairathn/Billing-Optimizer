"""The Data tab's count of rate items made too late to list (detect.RATE_PAST_DUE_META) never counts a line that is on a list
through another answer: a payer that answered a visit again (a top-up that still left it short) has the newer answer's item
made and listed, and the older answer's item is the late one. One billed line is told from another line of the same code by
the code billed once that day, or by its line control number; without either it stays counted (a dollar on no list is never
hidden). Invented data only, both store kinds."""
from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch.detect import RATE_PAST_DUE_META, Detector  # noqa: E402
from tests.test_837_sends import KINDS, _remits, _store  # noqa: E402
from tests.test_features import NPI, claim, clean_visits, svc  # noqa: E402

FEP = "FEDERAL EMPLOYEE PROGRAM"
PCN = "CB0000200C017"


def _run(s, today: str) -> None:
    Detector(s, run_id=f"run-{today}", today=today).run()


def _counted(s) -> dict:
    row = s.conn.execute("SELECT value FROM meta WHERE key=?", (RATE_PAST_DUE_META,)).fetchone()
    return json.loads(row[0]) if row else {}


def _on_file(s, code: str) -> list[tuple]:
    return [tuple(r) for r in s.conn.execute(
        "SELECT signal, work_state FROM findings WHERE COALESCE(stale, 0) = 0 AND procedure_code = ? "
        "AND signal = 'UNDERPAID_VS_OWN_RATE'", (code,))]


def _clp(status: str, charge: str, paid: str, lines: list[str]) -> str:
    return (f"CLP*{PCN}*{status}*{charge}*{paid}*0.00*12*PCX{PCN[-4:]}*11~NM1*QC*1*SAMPLE*PAT****MI*M00000200~"
            f"NM1*82*2*TEST PROVIDER*****XX*{NPI}~REF*CE*{FEP}~DTM*232*20260401~" + "".join(lines))


def _svc(code: str, charge: str, paid: str, allowed: str, cas: str, lcn: str | None = None) -> str:
    return (f"SVC*HC:{code}*{charge}*{paid}**1~DTM*472*20260401~{cas}" + (f"REF*6R*{lcn}~" if lcn else "")
            + f"AMT*B6*{allowed}~")


@pytest.mark.parametrize("kind", KINDS)
def test_a_top_up_that_still_leaves_the_visit_short_is_on_a_list_not_counted_as_on_no_list(tmp_path, kind):
    """The visit was paid $90.00 on 15 April where the plan pays $117.60; on 20 May the payer paid $10.00 more (allowed
    $100.00), still $17.60 short. On 2 November the 20 May answer's item is in Work now; the 15 April answer's item is past
    our target date and not made. Its line is on a list through the newer answer, so the Data tab counts nothing."""
    s = _store(tmp_path, kind)
    claims = clean_visits(1, 25, "99214", "223.65", "117.60", plan=FEP)
    claims.append(claim(200, svc("99214", "223.65", "90.00", "90.00", "CAS*CO*45*133.65~"), plan=FEP))
    _remits(s, tmp_path, claims, "20260415")
    _remits(s, tmp_path, [_clp("1", "223.65", "10.00", [_svc("99214", "223.65", "10.00", "100.00",
                                                             "CAS*CO*45*123.65~CAS*OA*94*90.00~")])], "20260520")
    _run(s, "2026-11-02")
    assert _on_file(s, "99214") == [("UNDERPAID_VS_OWN_RATE", "work_now")]
    assert _counted(s) == {}
    s.close()


def _two_lines(s, tmp_path, lcns: tuple) -> None:
    """Two 88305 lines on one claim, each paid $50.00 where the plan pays $70.00; on 20 May the payer answered line 1 again
    with $5.00 more (allowed $55.00): line 1 is still $15.00 short, so only the line it is (not a payment of it) keeps its
    older answer off the count."""
    _remits(s, tmp_path, clean_visits(1, 25, "88305", "120.00", "70.00", plan=FEP), "20260415")
    first = _clp("1", "240.00", "100.00", [_svc("88305", "120.00", "50.00", "50.00", "CAS*CO*45*70.00~", lcns[0]),
                                           _svc("88305", "120.00", "50.00", "50.00", "CAS*CO*45*70.00~", lcns[1])])
    _remits(s, tmp_path, [first], "20260415")
    again = _clp("1", "120.00", "5.00", [_svc("88305", "120.00", "5.00", "55.00", "CAS*CO*45*65.00~CAS*OA*94*50.00~",
                                               lcns[0])])
    _remits(s, tmp_path, [again], "20260520")


@pytest.mark.parametrize("kind", KINDS)
def test_two_lines_of_one_code_count_only_the_line_no_answer_lists(tmp_path, kind):
    """With line control numbers the two 88305 lines are told apart: line 1 is on a list through its 20 May answer, line 2
    ($20.00 short, answered once on 15 April, past our target date on 2 November) is on no list and is counted, alone."""
    s = _store(tmp_path, kind)
    _two_lines(s, tmp_path, ("L0001", "L0002"))
    _run(s, "2026-11-02")
    got = _counted(s)
    assert (got.get("items"), got.get("cents")) == (1, 2000), got
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_two_lines_of_one_code_with_no_control_numbers_stay_counted(tmp_path, kind):
    """Without line control numbers the two lines cannot be told apart, so neither 15 April answer is taken as listed:
    both are counted (a dollar on no list is never hidden; at worst one line is counted that a list already holds)."""
    s = _store(tmp_path, kind)
    _two_lines(s, tmp_path, (None, None))
    _run(s, "2026-11-02")
    got = _counted(s)
    assert (got.get("items"), got.get("cents")) == (2, 4000), got
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_late_visit_the_payer_paid_twice_is_not_counted_as_short(tmp_path, kind):
    """The visit was paid $90.00 on 15 April, then paid again in full, $117.60, on 20 May (a second payment of the same
    claim id): nothing is short, so on 2 November the Data tab counts nothing, not an item of $0.00 below the rate."""
    s = _store(tmp_path, kind)
    claims = clean_visits(1, 25, "99214", "223.65", "117.60", plan=FEP)
    claims.append(claim(200, svc("99214", "223.65", "90.00", "90.00", "CAS*CO*45*133.65~"), plan=FEP))
    _remits(s, tmp_path, claims, "20260415")
    _remits(s, tmp_path, [_clp("1", "223.65", "117.60", [_svc("99214", "223.65", "117.60", "117.60",
                                                              "CAS*CO*45*106.05~")])], "20260520")
    _run(s, "2026-11-02")
    got = _counted(s)
    assert got == {}, {k: got.get(k) for k in ("items", "cents")}
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_two_lines_of_one_code_told_apart_by_a_modifier_count_only_the_line_no_answer_lists(tmp_path, kind):
    """Two 88305 lines on one claim with no control numbers, the second with modifier 59, each paid $50.00 where the plan
    pays $70.00; on 20 May the payer answered the 59 line again with $5.00 more. The modifier tells the lines apart: the 59
    line is on a list through its newer answer, and only the other line ($20.00 short) is counted."""
    s = _store(tmp_path, kind)
    _remits(s, tmp_path, clean_visits(1, 25, "88305", "120.00", "70.00", plan=FEP), "20260415")
    first = _clp("1", "240.00", "100.00", [_svc("88305", "120.00", "50.00", "50.00", "CAS*CO*45*70.00~"),
                                           _svc("88305:59", "120.00", "50.00", "50.00", "CAS*CO*45*70.00~")])
    _remits(s, tmp_path, [first], "20260415")
    again = _clp("1", "120.00", "5.00", [_svc("88305:59", "120.00", "5.00", "55.00", "CAS*CO*45*65.00~CAS*OA*94*50.00~")])
    _remits(s, tmp_path, [again], "20260520")
    _run(s, "2026-11-02")
    got = _counted(s)
    assert (got.get("items"), got.get("cents")) == (1, 2000), got
    s.close()
