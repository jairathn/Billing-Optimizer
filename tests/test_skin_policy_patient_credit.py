"""
A patient's credit on a skin substitute claim under the owner's skin substitute policy (the release review's critic-4).

The owner's policy accepts a covered item whose work is getting money back ("Not pursued"), and never one whose next step is
a refund or a posting (states.SKIN_OWE_RULES): what the practice may owe back is never the owner's to let go. A claim no
payer answered that EMA holds on the patient's side only, where the patient paid more than the charge, is a check of the
patient's account (states.PATIENT_SIDE_CREDIT_RULE: refund the credit or apply it), at $0 from the payer. That rule was not
among the owed-back rules, so with the policy on the claim for a skin substitute product was accepted as not pursued, its
label told the practice to let it go, and the patient's credit was never refunded or applied.

Every patient, claim, payer, code and amount is invented (tests/ema_fixtures.py and the builders of tests/test_sweep_fix3.py
and tests/test_list_paid_by_patient.py); each test runs detection on the server's file store and on the compact in-memory
image the serverless site builds.
"""
from __future__ import annotations

import datetime as dt

import pytest

from remitwatch import actions, flags, states, story
from tests import ema_fixtures as F
from tests.test_837_sends import send
from tests.test_fx_837 import clm837
from tests.test_sweep_fix3 import _env, brief, items, kind, later, ln, load, remit, run, world  # noqa: F401

D = dt.date
SVC = D(2026, 3, 2)                     # the visit, before the owner's decision; the run after it
TODAY = "2026-12-10"
PRODUCT = "Q4186"                       # a skin substitute product (HCPCS Q4100 to Q4999)


def credit_world(store, lg, tmp_path, *, n: int, code: str, paid=(120.00, 110.00), charge_=212.40, adj=4.40) -> str:
    """The practice sent claim n (one `code` line of `charge_`) to Blue Cross five days after the visit; no payer answered
    it, and the payer's remittances of other claims reach well past its due day. EMA holds no claim for the visit: its
    Production postings carry the service on the patient's side only, with no claim link: the charge, the patient's
    payments `paid` and `adj` taken off their balance. With the defaults the patient paid $230.00 and had $4.40 taken off
    against $212.40: a credit of $22.00 the patient may be owed back. Returns the claim id."""
    cid = F.claim_id(n)
    last, first = F.x12_name(0)
    send(store, tmp_path, [clm837(cid, [(code, f"{charge_:.2f}", SVC.strftime("%Y%m%d"))], payer=("BLUE CROSS TEST", "BCBS1"),
                                  subscriber=(last, first, F.PATIENTS[0][1].strftime("%Y%m%d")))],
         (SVC + dt.timedelta(days=5)).strftime("%Y%m%d"))
    for k, d in enumerate((45, 130, 230)):
        remit(store, trace=f"7743{n:02d}{k}", paid_on=(SVC + dt.timedelta(days=d)).isoformat(), claims=[
            {"pcn": F.claim_id(n * 100 + k * 10 + i),
             "lines": [ln("99214", 212.40, 105.00, [("CO", "45", 107.40)], svc=(SVC + dt.timedelta(days=d - 20)).isoformat(),
                          allowed=105.00)]}
            for i in range(5)])
    after = lambda d: SVC + dt.timedelta(days=d)      # noqa: E731
    rows = [F.production_row(payer="Patient", link=None, cpt=code, svc=SVC, posted=after(4), charges=charge_)]
    for d, cents in zip((60, 150), paid):
        rows.append(F.production_row(payer="Patient", link=None, cpt=code, svc=SVC, posted=after(d), pat_paid=cents))
    if adj:
        rows.append(F.production_row(payer="Patient", link=None, cpt=code, svc=SVC, posted=after(60), pat_adj=adj))
    rows.append(later(SVC, after(240)))
    load(store, lg, tmp_path, rows)
    return cid


def the_item(store, cid):
    got = [r for r in items(store, "NO_ANSWER") if r["patient_control_number"] == cid]
    assert len(got) == 1, brief(items(store))
    return got[0]


def owner_turns_it_on(conn) -> None:
    assert actions.apply(conn, {"kind": "skin_policy", "on": True, "actor": states.SKIN_BY, "at": "2026-11-28T15:00:00+00:00"}) is True
    conn.commit()


@pytest.mark.parametrize("code", [PRODUCT, "99214"], ids=["skin_product", "visit"])
def test_a_patients_credit_on_a_skin_substitute_claim_stays_a_refund_to_check_under_the_policy(world, tmp_path, code):
    """With the owner's policy on, the claim for a skin substitute product held on the patient's side with a $22.00 credit
    stays in Work now as the check of the patient's account (refund it or apply it), as the same claim for a visit does: its
    label says to work it as usual (owed back), never to let it go, and the drawer gives the refund step, not Not pursued."""
    store, lg = world
    owner_turns_it_on(store.conn)
    cid = credit_world(store, lg, tmp_path, n=47 if code == PRODUCT else 48, code=code)
    run(store, TODAY)
    r = the_item(store, cid)
    assert (r["work_state"], r["state_rule"], r["shortfall_cents"]) == ("work_now", "patient_side_credit", 0), \
        (r["work_state"], r["state_rule"], r["state_basis"])
    assert r["state_basis"].startswith("A credit of $22.00 on the patient's side"), r["state_basis"]
    assert bool(states.skin_kind(r)) == (code == PRODUCT), states.skin_kind(r)
    if code == PRODUCT:
        assert states.skin_owed(r) and flags._owed(r), r["state_rule"]  # the label's words and its flag: work it as usual
    store.conn.row_factory = None
    nxt = story.explain(store.conn, r["finding_id"], today=TODAY)["next_step"]
    assert nxt["route"] == "decide" and nxt["action"].startswith("Refund or apply the patient's credit of $22.00"), nxt["action"]
