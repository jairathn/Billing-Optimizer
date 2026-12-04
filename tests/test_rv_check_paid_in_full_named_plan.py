"""Release check of wip/rv-fix (4 Dec 2026), a report beside F7: the same question for settled.settled_by_patient.

What the code does: settled.settled_by_patient (called from states._decide, rule settled_by_patient, under the owner's
switch patient_paid_settles) closes a payer's denial as done when EMA shows the patient paid the whole charge of the
service on the claim's own line (closed at $0, no insurance money), never for a Medicaid plan or member and never for a
reason that puts the money on the practice. Like #677 before the F7 fix, it never asks whether the payer's answer names
another payer to bill (NM1*PR, the corrected priority payer) that has not answered the claim.

Here traditional Medicare answers a visit CO-109 and names a Medicare Advantage plan to bill. That plan never answered.
The patient paid the whole $223.65 on the claim's line. The denial is closed as "settled by the patient ... leaves nothing
to collect", although the plan may still owe the service and the patient's payment may then be owed back. The owner
decided on 4 Dec 2026 that it stays closed: a refund takes money from the practice, so the patient's payment of the whole
charge settles the denial whether or not the answer names another payer to bill, as #677 closes the patient's credit. The
first test pins that with a named plan that never answered, the second where no payer is named. Every patient, claim,
payer and amount is invented. Both store kinds."""
from __future__ import annotations

import datetime as dt
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from tests import ema_fixtures as F  # noqa: E402
from tests.test_sweep_fix3 import (MCR_835, P, _env, brief, items, kind, ln, load, later, pay, remit, run,  # noqa: E402,F401
                                   world)

SVC = dt.date(2024, 2, 29)              # a leap day
DAY = SVC.isoformat()
TODAY = "2024-06-03"
MA_PLAN = "TESTCARE MEDICARE ADVANTAGE"


def after(d: int) -> dt.date:
    return SVC + dt.timedelta(days=d)


def _world(store, lg, tmp_path, *, n, names_plan):
    """Medicare's CO-109 (naming the plan, or not); EMA's line on the claim's link closed by the patient's whole payment."""
    cid, link = F.claim_id(n), F.link_no(n)
    claim = {"pcn": cid, "icn": f"MCRX{n:03d}", "received": after(5).isoformat(), "cfi": "MB", "lines": [
        ln("99214", 223.65, 0, [("CO", "109", 223.65)], svc=DAY), ln("G2211", 29.19, 0, [("CO", "109", 29.19)], svc=DAY)]}
    if names_plan:
        claim["corrected_payer"] = MA_PLAN
    trace = f"8893{n:02d}101"
    remit(store, trace=trace, paid_on=after(20).isoformat(), payer=MCR_835, claims=[claim])
    rows = [pay(link, trace, 0, "99214", svc=SVC, posted=after(22), payer=P["medicare"]),
            pay(link, trace, 0, "G2211", svc=SVC, posted=after(22), payer=P["medicare"]),
            later(SVC, after(60)),
            F.production_row(payer=P["medicare"], link=link, cpt="99214", svc=SVC, posted=after(1), charges=223.65),
            F.production_row(payer="Patient", link=link, cpt="99214", svc=SVC, posted=after(30), pat_paid=223.65),
            F.production_row(payer=P["medicare"], link=link, cpt="G2211", svc=SVC, posted=after(1), charges=29.19),
            F.production_row(payer="Patient", link=link, cpt="G2211", svc=SVC, posted=after(30), pat_paid=29.19)]
    load(store, lg, tmp_path, rows, [F.ar_row(claim=cid, link=link, svc=SVC, current=0, aging=after(50), cpt="99214")])


def _denial(store):
    return [r for r in items(store) if r["signal"] != "CREDIT_BALANCE" and r["procedure_code"] == "99214"]


def test_a_denial_the_patient_paid_in_full_is_settled_also_while_the_named_plan_has_not_answered(world, tmp_path):
    """The owner's decision of 4 Dec 2026: a named plan that never answered does not hold the closure."""
    store, lg = world
    _world(store, lg, tmp_path, n=91, names_plan=True)
    run(store, TODAY)
    rows = store.conn.execute("SELECT corrected_payer_name FROM claims WHERE corrected_payer_name IS NOT NULL").fetchall()
    assert rows and rows[0][0] == MA_PLAN, rows          # the 835 names the plan to bill
    den = _denial(store)
    assert [(r["work_state"], r["state_rule"]) for r in den] == [("done", "settled_by_patient")], (brief(den), [r["state_basis"] for r in den])


def test_without_a_named_payer_the_patients_whole_payment_settles_the_denial(world, tmp_path):
    """The owner's rule as it stands: no payer named, the patient paid the whole charge, the denial is settled."""
    store, lg = world
    _world(store, lg, tmp_path, n=92, names_plan=False)
    run(store, TODAY)
    den = _denial(store)
    assert [(r["work_state"], r["state_rule"]) for r in den] == [("done", "settled_by_patient")], (brief(den), [r["state_basis"] for r in den])
