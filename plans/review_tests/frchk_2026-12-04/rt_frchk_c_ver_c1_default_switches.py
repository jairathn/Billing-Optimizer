"""Verifier's extra case for finding C-1, with every owner's switch as shipped (patient_paid_settles on).

Medicare denies the claim whole (CLP02 4): the visit CO-50 (not reasonable and necessary: the practice's liability, so
what the patient paid for it is a refund question, never settled by #677) and the biopsy CO-16 with M51 (correct it and
send it again). The patient paid $125.00 for the visit. The visit's credit stays listed as a refund (credit_refund). The
biopsy's CO-16 is the practice's own work: it must be in Work now, as it is when the claim was processed (CLP02 1).

The world is tests/test_next_status4_credit_denial.py's, with the visit's reason changed. Every patient, claim, payer and
amount is invented. Both store kinds."""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests import ema_fixtures as F  # noqa: E402
from tests.test_next_status4_credit_denial import BIOPSY, DAY, SVC, TODAY, _biopsy, after  # noqa: E402
from tests.test_sweep_fix3 import MCR_835, P, _env, brief, items, kind, ln, load, later, pay, remit, run, world  # noqa: E402,F401


def _world(store, lg, tmp_path, *, n, status, visit_reason):
    trace = f"8895{n:02d}101"
    claim = {"pcn": F.claim_id(n), "icn": f"MCRW{n:03d}", "received": after(5).isoformat(), "cfi": "MB", "status": status,
             "lines": [ln("99214", 223.65, 0, [("CO", visit_reason, 223.65)], svc=DAY),
                       ln("11102", BIOPSY, 0, [("CO", "16", BIOPSY)], svc=DAY, rmk=("M51",))]}
    remit(store, trace=trace, paid_on=after(20).isoformat(), payer=MCR_835, claims=[claim])
    link = F.link_no(n)
    rows = [pay(link, trace, 0, c, svc=SVC, posted=after(22), payer=P["medicare"]) for c in ("99214", "11102")]
    rows += [later(SVC, after(60))]
    rows += [F.production_row(payer="Patient", link=None, cpt="99214", svc=SVC, posted=after(1), charges=223.65),
             F.production_row(payer="Patient", link=None, cpt="99214", svc=SVC, posted=after(30), pat_paid=125.00),
             F.production_row(payer="Patient", link=None, cpt="99214", svc=SVC, posted=after(31), pat_adj=98.65)]
    load(store, lg, tmp_path, rows, [F.ar_row(claim=F.claim_id(n), link=link, svc=SVC, current=0, aging=after(50), cpt="99214")])


@pytest.mark.parametrize("status", ["1", "4"], ids=["processed", "denied_whole"])
def test_the_biopsys_co16_is_in_work_now_beside_a_visit_refund_with_switches_as_shipped(world, tmp_path, status):
    store, lg = world
    _world(store, lg, tmp_path, n=71, status=status, visit_reason="50")
    run(store, TODAY)
    rows = items(store)
    credit = [(r["work_state"], r["state_rule"]) for r in rows if r["signal"] == "CREDIT_BALANCE"]
    got = _biopsy(store)
    print("\n", status, brief(rows), credit, [(r["signal"], r["state_basis"]) for r in got])
    assert got and [r["work_state"] for r in got] == ["work_now"], (credit, brief(got), [r["state_basis"] for r in got])
