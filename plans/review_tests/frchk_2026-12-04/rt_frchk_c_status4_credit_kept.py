"""Lens C (3), the status-4 tests' world when the visit's credit is NOT settled by the patient.

tests/test_next_status4_credit_denial.py holds that a biopsy's CO-16 (correct it and send it again) stays in Work now
beside the visit's credit when the patient's payment settled that credit (#677). Breaking the settled-credit rule on
purpose (states.credit_off_claim never settling) made its denied-whole case fail: the whole claim's item
(CLAIM_DENIED_UNPAID, which carries the biopsy) then waits under the visit's credit item through once.listed_once's
YIELD_RULES path ('the same money on this service, worked there and counted once'), although the credit item is the
patient's $125.00 on the visit and never the biopsy's $150.00.

The credit stays listed (not settled by the patient) in the product as it stands whenever the owner's rules say so:
  - the answer names a Medicaid plan to bill (states._names_medicaid: what a Medicaid plan's member paid is a refund
    question, so the credit is kept listed),
  - the owner's switch patient_paid_settles is off (settled.SWITCHES),
  - the answer is the Medicaid plan's own (a Medicaid member: states._patient_paid_may_settle).
In each, the biopsy's CO-16 is payable work of the practice's own (the owner's rule 2: a payable denial is listed).

Every patient, claim, payer and amount here is invented. Both store kinds (tests/test_sweep_fix3.py's world fixture)."""
from __future__ import annotations

import datetime as dt
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from remitwatch import settled  # noqa: E402
from tests import ema_fixtures as F  # noqa: E402
from tests.test_next_status4_credit_denial import BIOPSY, DAY, SVC, TODAY, _biopsy, after  # noqa: E402
from tests.test_sweep_fix3 import MCR_835, P, _env, brief, items, kind, ln, load, later, pay, remit, run, world  # noqa: E402,F401

MEDICAID_835 = "TEST STATE MEDICAID"        # a Medicaid plan's own 835 (filing indicator MC)
MEDICAID_EMA = "Test State Medicaid"


def _world(store, lg, tmp_path, *, n, status, payer=MCR_835, cfi="MB", ema_payer=P["medicare"], names=None):
    """test_next_status4_credit_denial's world: one answer to the claim, the visit CO-109, the biopsy CO-16, the claim
    answered `status`, naming `names` as the payer to bill when given; EMA: the payer's $0 on both, the patient's charge,
    payment ($125.00) and write-off of the visit."""
    trace = f"8894{n:02d}101"
    claim = {"pcn": F.claim_id(n), "icn": f"MCRZ{n:03d}", "received": after(5).isoformat(), "cfi": cfi, "status": status,
             "lines": [ln("99214", 223.65, 0, [("CO", "109", 223.65)], svc=DAY),
                       ln("11102", BIOPSY, 0, [("CO", "16", BIOPSY)], svc=DAY, rmk=("M51",))]}
    if names:
        claim["corrected_payer"] = names
    remit(store, trace=trace, paid_on=after(20).isoformat(), payer=payer, claims=[claim])
    link = F.link_no(n)
    rows = [pay(link, trace, 0, c, svc=SVC, posted=after(22), payer=ema_payer) for c in ("99214", "11102")]
    rows += [later(SVC, after(60))]
    rows += [F.production_row(payer="Patient", link=None, cpt="99214", svc=SVC, posted=after(1), charges=223.65),
             F.production_row(payer="Patient", link=None, cpt="99214", svc=SVC, posted=after(30), pat_paid=125.00),
             F.production_row(payer="Patient", link=None, cpt="99214", svc=SVC, posted=after(31), pat_adj=98.65)]
    load(store, lg, tmp_path, rows, [F.ar_row(claim=F.claim_id(n), link=link, svc=SVC, current=0, aging=after(50), cpt="99214")])
    return link


def _switch_off(store):
    settled.record_switch(store.conn, {"name": "patient_paid_settles", "on": False, "actor": "Owner Test",
                                       "at": "2024-05-01T00:00:00+00:00"})
    store.conn.commit()


WAYS = {
    # Medicare's answer names a Medicaid plan as the payer to bill: the credit is kept listed (refund question)
    "medicaid_named": dict(names="HUMANA HEALTHY HORIZONS IN TEST"),
    # the owner's switch off: no patient's payment settles anything
    "switch_off": dict(),
    # the Medicaid plan's own answer: its member's payment is a refund question
    "medicaid_own": dict(payer=MEDICAID_835, cfi="MC", ema_payer=MEDICAID_EMA),
}


@pytest.mark.parametrize("way", list(WAYS))
@pytest.mark.parametrize("status", ["1", "4"], ids=["processed", "denied_whole"])
def test_the_biopsys_co16_is_in_work_now_beside_a_credit_that_stays_listed(world, tmp_path, status, way):
    store, lg = world
    n = {"medicaid_named": 61, "switch_off": 62, "medicaid_own": 63}[way]
    if way == "switch_off":
        _switch_off(store)
    _world(store, lg, tmp_path, n=n, status=status, **WAYS[way])
    run(store, TODAY)
    rows = items(store)
    credit = [(r["work_state"], r["state_rule"]) for r in rows if r["signal"] == "CREDIT_BALANCE"]
    # the precondition of this test: the credit is NOT settled by the patient (it stays listed as a refund question)
    assert credit and all(rule != "credit_settled_by_patient" for _ws, rule in credit), (credit, brief(rows))
    got = _biopsy(store)
    assert got and [r["work_state"] for r in got] == ["work_now"], (
        "the biopsy's CO-16 ($150.00, correct and send again) is on no list: the item that carries it waits under the "
        "visit's $125.00 credit", credit, brief(got), [r["state_basis"] for r in got])
