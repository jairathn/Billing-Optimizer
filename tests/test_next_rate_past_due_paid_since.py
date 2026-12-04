"""The Data tab's count of rate items made too late to list (detect.RATE_PAST_DUE_META, insights.data_health
'rate_past_due') leaves out a short payment the payer has paid since. Invented data only, both store kinds."""
from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch.detect import RATE_PAST_DUE_META, Detector  # noqa: E402
from remitwatch.insights import data_health  # noqa: E402
from tests.test_837_sends import KINDS, _remits, _store  # noqa: E402
from tests.test_features import NPI, claim, clean_visits, svc  # noqa: E402

FEP = "FEDERAL EMPLOYEE PROGRAM"
PAID = "20260415"
SHORT = 2760


def _world(tmp_path, kind):
    s = _store(tmp_path, kind)
    claims = clean_visits(1, 25, "99214", "223.65", "117.60", plan=FEP)
    claims.append(claim(200, svc("99214", "223.65", "90.00", "90.00", "CAS*CO*45*133.65~"), plan=FEP))
    _remits(s, tmp_path, claims, PAID)
    return s


def _run(s, today: str) -> Detector:
    d = Detector(s, run_id=f"run-{today}", today=today)
    d.run()
    return d


def _counted(s) -> dict:
    row = s.conn.execute("SELECT value FROM meta WHERE key=?", (RATE_PAST_DUE_META,)).fetchone()
    return json.loads(row[0]) if row else {}


def _rate_rows(s) -> list[dict]:
    return [dict(r) for r in s.query("SELECT finding_id, signal, status, notes, stale, shortfall_cents, recovered_cents, "
                                      "work_state FROM findings WHERE signal='UNDERPAID_VS_OWN_RATE'")]


def _clp(pcn: str, status: str, paid: str, allowed: str, cas: str, plan: str = FEP) -> str:
    """A claim of patient 200 (member M00000200), 99214 on 1 April, under the claim id `pcn`."""
    return (f"CLP*{pcn}*{status}*223.65*{paid}*0.00*12*PCX{pcn[-4:]}*11~NM1*QC*1*SAMPLE*PAT****MI*M00000200~"
            f"NM1*82*2*TEST PROVIDER*****XX*{NPI}~REF*CE*{plan}~DTM*232*20260401~"
            f"SVC*HC:99214*223.65*{paid}**1~DTM*472*20260401~{cas}" + (f"AMT*B6*{allowed}~" if allowed else ""))


# the payer paid the rest since (20 May), each way a payer does it
LATER = {
    # an added payment of the $27.60 rest on the same claim id
    "topped_up": [_clp("CB0000200C017", "1", "27.60", "117.60", "CAS*CO*45*106.05~CAS*OA*94*90.00~")],
    # the first payment reversed and the claim paid again in full
    "reversed_and_repaid": [_clp("CB0000200C017", "22", "-90.00", None, "CAS*CO*45*-133.65~"),
                            _clp("CB0000200C017", "1", "117.60", "117.60", "CAS*CO*45*106.05~")],
}


@pytest.mark.parametrize("how", sorted(LATER))
@pytest.mark.parametrize("kind", KINDS)
def test_a_short_payment_the_payer_paid_since_is_not_counted_as_dollars_on_no_list(tmp_path, kind, how):
    """The visit was paid $90.00 on 15 April where the plan pays $117.60 (FEP: our target date 12 October, its own last day
    15 April 2028); on 20 May the payer paid the rest. Analysed on 2 November, past our target date: nothing is owed, so the
    Data tab must not count $27.60 below the payer's rate as on no list and ask the owner to decide about it. (Found in time,
    the same item is closed as paid, or done by the later payment: the control below.)"""
    s = _world(tmp_path, kind)
    _remits(s, tmp_path, LATER[how], "20260520")
    _run(s, "2026-11-02")
    got = _counted(s)
    check = {h["key"]: h for h in data_health(s.conn, "2026-05-20", "2026-11-02")}.get("rate_past_due")
    assert got == {} and check is None, ("counted as short and on no list though the payer paid it since",
                                         {k: got.get(k) for k in ("items", "cents", "open_items", "open_cents")},
                                         (check or {}).get("title"))
    s.close()


@pytest.mark.parametrize("how", sorted(LATER))
@pytest.mark.parametrize("kind", KINDS)
def test_control_found_in_time_the_same_short_payment_is_done(tmp_path, kind, how):
    """Control: the same world analysed on 1 June (inside our target date): the item is made and is done (closed by the
    later payment, or its state done), so nothing is owed."""
    s = _world(tmp_path, kind)
    _remits(s, tmp_path, LATER[how], "20260520")
    _run(s, "2026-06-01")
    rows = _rate_rows(s)
    assert rows and all(r["work_state"] == "done" for r in rows), rows
    s.close()
