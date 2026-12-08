"""
The independent check of the merge of guard JLM's follow-ups onto sweep fix 3's mended tip (dd0700d).

No real problem was found, so this file holds no failing test. It keeps the case built for the merge's open question
(a) as a guard that passes on dd0700d: where the money looks settled (settled_first true), sweep fix 3's P5 still
decides before the base's settlement rule, and it must, because it can still collect what the settlement rule would
close. If someone later gates P5 behind settled_first as JLM's rules are, this test fails and says why.

Every patient, member number, claim, payer and amount is invented. The test runs on the server's file store and on
the compact in-memory store the serverless cycle builds (the `world` fixture of tests/test_sweep_fix3.py).
"""
from __future__ import annotations

import datetime as dt
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import tests.test_sweep_fix3 as SF  # noqa: E402
from remitwatch import states  # noqa: E402
from tests import ema_fixtures as F  # noqa: E402
from tests.test_sweep_fix3 import _env, kind, world  # noqa: E402,F401  (the fixtures: both store kinds)


def _p5_paid_in_part(store, lg, tmp_path, *, n: int, pat: float) -> str:
    """P5's claim (88305, $190.00): the payer's first answer allowed $98.00 and put all of it on the deductible (PR-1,
    CO-45 $92.00); it reversed that answer and denied the claim on the patient (PR-227, the answer that stands). EMA posted
    the denial's $0 and took the rest of the charge off under the denial's check the same day (its posting rule: nobody's
    decision), and the patient paid `pat` dollars: nothing open."""
    cid, link, day = F.claim_id(n), F.link_no(n), SF.SVC_P5.isoformat()
    icn = f"PCNY{n:03d}"
    after = lambda d: (SF.SVC_P5 + dt.timedelta(days=d)).isoformat()      # noqa: E731
    # the payer's usual rate for 88305 on other patients' claims ($150.00)
    SF.remit(store, trace=f"8861{n:02d}100", paid_on=after(10), claims=[
        {"pcn": F.claim_id(n * 100 + i), "lines": [SF.ln("88305", 190, 150, [("CO", "45", 40)], svc=after(-5), allowed=150)]}
        for i in range(25)])
    first = [("PR", "1", 98), ("CO", "45", 92)]
    SF.remit(store, trace=f"8861{n:02d}101", paid_on=after(20), claims=[
        {"pcn": cid, "icn": icn, "received": after(4), "lines": [SF.ln("88305", 190, 0, first, svc=day, allowed=98)]}])
    SF.remit(store, trace=f"8861{n:02d}102", paid_on=after(60), claims=[
        {"pcn": cid, "status": "22", "icn": icn, "received": after(4), "lines": [
            SF.ln("88305", -190, 0, [(g, c, -a) for g, c, a in first], svc=day, allowed=-98)]},
        {"pcn": cid, "status": "4", "icn": icn, "received": after(50), "claim_adj": [("PR", "227", 190)],
         "lines": [SF.ln("88305", 190, 0, [("PR", "227", 190)], svc=day)]}])
    posted = SF.SVC_P5 + dt.timedelta(days=62)
    rows = [SF.charge(link, "88305", 190, svc=SF.SVC_P5, posted=SF.SVC_P5 + dt.timedelta(days=2), payer=F.PAYERS["bcbs"]),
            SF.pay(link, f"8861{n:02d}102", 0, "88305", svc=SF.SVC_P5, posted=posted),
            F.production_row(link=link, cpt="88305", svc=SF.SVC_P5, posted=posted, payer=F.PAYERS["bcbs"], reason="CO-227",
                             noncontractual=190 - pat, check=f"8861{n:02d}102"),
            F.production_row(link=link, cpt="88305", svc=SF.SVC_P5, posted=SF.SVC_P5 + dt.timedelta(days=70), payer="Patient",
                             pat_paid=pat),
            SF.later(SF.SVC_P5, SF.SVC_P5 + dt.timedelta(days=100))]
    SF.load(store, lg, tmp_path, rows, [F.ar_row(claim=cid, link=link, svc=SF.SVC_P5, current=0,
                                                 aging=SF.SVC_P5 + dt.timedelta(days=90), cpt="88305")])
    return cid


def test_q1_p5_still_decides_a_line_ema_shows_settled_and_counts_the_share_its_posting_rule_wrote_off(world, tmp_path, monkeypatch):
    """Guard (passes on dd0700d). EMA shows the line closed and the patient paid $80.00, so the base's settlement rule
    (settled_in_ema, 'patient_pr') would close it as 'Settled by the patient' (done, moved_to_patient), and settled_first
    is true: guard JLM steps aside. P5 decides first and finds the $18.00 of the patient's $98.00 deductible share that
    EMA's posting rule took off with nobody's decision. Gating P5 behind settled_first would close this item and leave that
    write-off with no owner. Until 8 Dec 2026 it was "bill the patient $18.00"; the owner's order of that day
    (tests/test_bill_patient_in_ema.py) takes a share EMA's posting rule wrote off off Work now and counts it with the money
    given up without a decision (the owner's rule 2: the write-off is counted, never dropped), sized at its $18.00."""
    store, lg = world
    seen: list[bool] = []
    real = states.settled_first
    monkeypatch.setattr(states, "settled_first", lambda fx, hint: seen.append(real(fx, hint)) or seen[-1])
    cid = _p5_paid_in_part(store, lg, tmp_path, n=71, pat=80)
    SF.run(store, SF.TODAY_P5)
    r = SF.p5_item(store, cid)
    assert seen and all(seen), seen                       # the money looks settled: guard JLM stepped aside
    assert (r["work_state"], r["state_rule"], r["shortfall_cents"]) == ("done", "share_written_off_in_ema", 1800), (
        r["work_state"], r["state_rule"], r["shortfall_cents"], r["state_basis"])
    assert "$18.00" in r["state_basis"] and "given up without a decision" in r["state_basis"], r["state_basis"]
    assert r["written_off_when"] == "at_posting" and r["written_off_cents"] >= 1800, (r["written_off_cents"], r["written_off_when"])
