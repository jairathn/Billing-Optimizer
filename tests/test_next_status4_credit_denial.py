"""A claim the payer denied whole (CLP02 4) where the patient paid for one of its services: the other services' denials are
still listed.

The #677 fixer's case (plans/HANDOFF.md, the next release's item 5): traditional Medicare denies the whole claim, the visit
CO-109 (another payer covers it) and a biopsy CO-16 (information missing: correct it and send it again). The patient paid
$125.00 for the visit, so EMA holds a credit and #677 settles that credit as the patient's. The biopsy's CO-16 is the
practice's own work, whatever happens to the visit's credit. The fixer found it on no list when the claim was answered as
denied whole; since 9600869 (a denial with a reason of its own stays in Work now beside a credit the patient settled) it is
listed either way: as its own item when the claim was processed (CLP02 1), inside the whole claim's item when it was
denied whole (CLP02 4). These tests hold that. What the whole claim's item then says to do is in plans/HANDOFF.md (the
owner's #677 decision settles the visit, while the claim's item still reads the visit's payment).

Every patient, claim, payer and amount here is invented. Both store kinds."""
from __future__ import annotations

import datetime as dt
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from tests import ema_fixtures as F  # noqa: E402
from tests.test_sweep_fix3 import MCR_835, P, _env, brief, items, kind, ln, load, later, pay, remit, run, world  # noqa: E402,F401

SVC = dt.date(2024, 2, 29)              # a leap day
DAY = SVC.isoformat()
TODAY = "2024-06-03"
BIOPSY = 150.00


def after(d: int) -> dt.date:
    return SVC + dt.timedelta(days=d)


def _world(store, lg, tmp_path, *, n, status, patient_paid=True):
    """Medicare's one answer to the claim: the visit CO-109, the biopsy CO-16 (with a remark, as Medicare sends it), the
    claim answered `status`. Then EMA: Medicare's $0 on both, and the patient's charge, payment and write-off of the visit."""
    trace = f"8893{n:02d}101"
    claim = {"pcn": F.claim_id(n), "icn": f"MCRY{n:03d}", "received": after(5).isoformat(), "cfi": "MB", "status": status,
             "lines": [ln("99214", 223.65, 0, [("CO", "109", 223.65)], svc=DAY),
                       ln("11102", BIOPSY, 0, [("CO", "16", BIOPSY)], svc=DAY, rmk=("M51",))]}
    remit(store, trace=trace, paid_on=after(20).isoformat(), payer=MCR_835, claims=[claim])
    link = F.link_no(n)
    rows = [pay(link, trace, 0, c, svc=SVC, posted=after(22), payer=P["medicare"]) for c in ("99214", "11102")]
    rows += [later(SVC, after(60))]
    if patient_paid:
        rows += [F.production_row(payer="Patient", link=None, cpt="99214", svc=SVC, posted=after(1), charges=223.65),
                 F.production_row(payer="Patient", link=None, cpt="99214", svc=SVC, posted=after(30), pat_paid=125.00),
                 F.production_row(payer="Patient", link=None, cpt="99214", svc=SVC, posted=after(31), pat_adj=98.65)]
    load(store, lg, tmp_path, rows, [F.ar_row(claim=F.claim_id(n), link=link, svc=SVC, current=0, aging=after(50), cpt="99214")])
    return link


def _biopsy(store):
    """Every item that names the biopsy: its own line's item, or the whole claim's item listing it."""
    out = []
    for r in items(store):
        if r["signal"] == "CREDIT_BALANCE":
            continue
        if r["procedure_code"] == "11102" or "11102" in (r["title"] or ""):
            out.append(r)
    return out


@pytest.mark.parametrize("status", ["1", "4"], ids=["processed", "denied_whole"])
def test_the_biopsys_denial_is_listed_beside_the_visits_settled_credit(world, tmp_path, status):
    store, lg = world
    _world(store, lg, tmp_path, n=91, status=status)
    run(store, TODAY)
    got = _biopsy(store)
    assert got, ("the biopsy's CO-16 is on no list", brief(items(store)), [r["state_basis"] for r in items(store)])
    assert [r["work_state"] for r in got] == ["work_now"], (brief(got), [r["state_basis"] for r in got])


@pytest.mark.parametrize("status", ["1", "4"], ids=["processed", "denied_whole"])
def test_control_without_the_patients_money_the_biopsy_is_listed(world, tmp_path, status):
    store, lg = world
    _world(store, lg, tmp_path, n=92, status=status, patient_paid=False)
    run(store, TODAY)
    got = _biopsy(store)
    assert got and [r["work_state"] for r in got] == ["work_now"], (brief(items(store)), [r["state_basis"] for r in items(store)])
