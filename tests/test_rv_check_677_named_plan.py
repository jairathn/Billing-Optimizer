"""Release check of wip/rv-fix (4 Dec 2026), check 4 (F7): #677 (2ca405d, 683befd), a Medicare answer that sends the
claim on to another payer.

What the code does: states.credit_off_claim closes a self-pay credit as settled by the patient ('no refund is due') when
every standing 835 answer to the service, from every payer on the bill, paid nothing and gave only reasons of
NOT_OURS_OR_NOT_COVERED (WRONG_PAYER_CARCS, which holds 109 and 24, plus 96, 204, 49), under the owner's switch and never
for a Medicaid plan or member. When one of those answers names another payer to bill (NM1*PR, the corrected priority
payer: its name, or only its id) and that payer has not answered the claim, the credit is not closed
(states._named_payer_waits, switched off by states.NAMED_PAYER_HOLDS): the service is listed as it was before #677, the
credit in Work now (refund the patient's $125.00) and Medicare's denial waiting under that listed credit. The named payer
has answered when a standing answer of the bill (any submission, paid or denied) comes from that payer's own name, or from
its company or group where the payer name rules know both names (settled.same_company); so an answer that names a plan of
the answering payer's own company names no other payer, and the credit closes as before. A name the rules do not know is
matched by its own words only (as detect._one_payer joins two sends), never by a first word it shares; an id with no
name matches nothing.

Here traditional Medicare answers a visit CO-109 ("send the claim to the right contractor or plan"), or CO-24 (covered
under a managed care plan), and its 835 names a Medicare Advantage plan as the payer to bill. That plan never answered.
The patient paid $125.00 of the $223.65 charge and $98.65 was taken off their balance. The plan may still owe the service,
and the patient's payment may then be owed back. Every patient, claim, payer and amount is invented. Both store kinds."""
from __future__ import annotations

import datetime as dt
import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from remitwatch import states  # noqa: E402
from tests import ema_fixtures as F  # noqa: E402
from tests.test_sweep_fix3 import (MCR_835, P, _env, brief, items, kind, ln, load, later, pay, remit, run,  # noqa: E402,F401
                                   world)

SVC = dt.date(2024, 2, 29)              # a leap day
DAY = SVC.isoformat()
TODAY = "2024-06-03"
MA_PLAN = "TESTCARE MEDICARE ADVANTAGE"
BC_835 = "BLUE CROSS TEST"
BC_PLAN = "BLUE CROSS TEST MEDICARE ADVANTAGE"      # the same company's own Medicare Advantage plan


def after(d: int) -> dt.date:
    return SVC + dt.timedelta(days=d)


def _lines(reason, more=()):
    return [ln("99214", 223.65, 0, [reason + (223.65,)], svc=DAY), ln("G2211", 29.19, 0, [reason + (29.19,)], svc=DAY), *more]


def _answer(store, *, n, sub=1, tag=1, payer=MCR_835, cfi="MB", names=None, days=20, reason=("CO", "109"), lines=None):
    """One 835 answer to the visit's claim (`sub`: its submission), naming `names` as the payer to bill when given. The first
    (sub 1, tag 1) is the release check's own answer. Returns its trace."""
    first = (sub, tag) == (1, 1)
    claim = {"pcn": F.claim_id(n, sub), "icn": f"MCRX{n:03d}" if first else f"MCRX{n:03d}{sub}{tag}",
             "received": after(days - 15).isoformat(), "cfi": cfi, "lines": lines or _lines(reason)}
    if names:
        claim["corrected_payer"] = names
    trace = f"8891{n:02d}101" if first else f"8892{n:02d}{sub}{tag}1"
    remit(store, trace=trace, paid_on=after(days).isoformat(), payer=payer, claims=[claim])
    return trace


def _ema(store, lg, tmp_path, *, n, trace, payer=P["medicare"], patient_paid=True, codes=("99214", "G2211"), more=()):
    """EMA's postings: the payer's $0 on the claim's link, and the patient's charge, payment and adjustments posted without
    it (the release check's world), then the A/R."""
    link = F.link_no(n)
    rows = [pay(link, trace, 0, c, svc=SVC, posted=after(22), payer=payer) for c in codes] + [later(SVC, after(60))]
    if patient_paid:
        rows += [F.production_row(payer="Patient", link=None, cpt="99214", svc=SVC, posted=after(1), charges=223.65),
                 F.production_row(payer="Patient", link=None, cpt="99214", svc=SVC, posted=after(30), pat_paid=125.00),
                 F.production_row(payer="Patient", link=None, cpt="99214", svc=SVC, posted=after(31), pat_adj=98.65),
                 F.production_row(payer="Patient", link=None, cpt="G2211", svc=SVC, posted=after(1), charges=29.19),
                 F.production_row(payer="Patient", link=None, cpt="G2211", svc=SVC, posted=after(31), pat_adj=29.19)]
    rows += list(more)
    load(store, lg, tmp_path, rows, [F.ar_row(claim=F.claim_id(n), link=link, svc=SVC, current=0, aging=after(50), cpt="99214")])
    return link


def _world(store, lg, tmp_path, *, n, reason, names_plan, patient_paid=True):
    trace = _answer(store, n=n, names=MA_PLAN if names_plan else None, reason=reason)
    return _ema(store, lg, tmp_path, n=n, trace=trace, patient_paid=patient_paid)


def _credit(store, link):
    return [r for r in items(store, "CREDIT_BALANCE") if json.loads(r["evidence"]).get("ema_link") == link]


def _denials(store, code="99214"):
    return [r for r in items(store) if r["signal"] != "CREDIT_BALANCE" and r["procedure_code"] == code]


def _why(rows):
    return brief(rows), [r["state_basis"] for r in rows]


def _as_before_677(store, link):
    """The service listed as it was before #677: the credit in Work now (refund the patient), and Medicare's denial waiting
    under that listed credit, never 'settled there'."""
    got, den = _credit(store, link), _denials(store)
    assert [(r["work_state"], r["state_rule"]) for r in got] == [("work_now", "credit_refund")], (_why(got), _why(den))
    assert "refund" in got[0]["state_basis"] and "no refund is due" not in got[0]["state_basis"], _why(got)
    assert [(r["work_state"], r["state_rule"]) for r in den] == [("waiting", "listed_under")], (_why(den), _why(got))
    basis = den[0]["state_basis"]
    assert f"({got[0]['finding_id']})" in basis and "settled there" not in basis and "no refund is due" not in basis, _why(den)


def _closed_as_677(store, link):
    """#677 as the owner decided it: the credit settled by the patient, the denial waiting under that verdict."""
    got, den = _credit(store, link), _denials(store)
    assert [(r["work_state"], r["state_rule"]) for r in got] == [("done", "credit_settled_by_patient")], (_why(got), _why(den))
    assert [(r["work_state"], r["state_rule"]) for r in den] == [("waiting", "listed_under")], (_why(den), _why(got))
    assert f"({got[0]['finding_id']}), settled there" in den[0]["state_basis"], _why(den)


# ------------------------------------------------------------------------------------------- the release check's case
@pytest.mark.parametrize("reason", [("CO", "109"), ("CO", "24")], ids=lambda r: "-".join(r))
def test_a_credit_stays_listed_while_the_plan_medicares_answer_names_has_not_answered(world, tmp_path, reason):
    store, lg = world
    link = _world(store, lg, tmp_path, n=81, reason=reason, names_plan=True)
    run(store, TODAY)
    got = _credit(store, link)
    rows = store.conn.execute("SELECT corrected_payer_name FROM claims WHERE corrected_payer_name IS NOT NULL").fetchall()
    assert rows and rows[0][0] == MA_PLAN, rows          # the 835 names the plan to bill
    den = [r for r in items(store) if r["signal"] != "CREDIT_BALANCE" and r["procedure_code"] == "99214"]
    assert not [r for r in got if r["state_rule"] == "credit_settled_by_patient"], (
        "closed as settled by the patient although Medicare's answer names a plan that has not answered",
        brief(got), [r["state_basis"] for r in got], brief(den), [r["state_basis"] for r in den])


@pytest.mark.parametrize("reason", [("CO", "109"), ("CO", "24")], ids=lambda r: "-".join(r))
def test_control_without_the_patients_money_medicares_denial_is_in_work_now(world, tmp_path, reason):
    """The same answer with no self-pay money keeps Medicare's denial in Work now."""
    store, lg = world
    _world(store, lg, tmp_path, n=81, reason=reason, names_plan=True, patient_paid=False)
    run(store, TODAY)
    den = [r for r in items(store) if r["signal"] != "CREDIT_BALANCE" and r["procedure_code"] == "99214"]
    assert [r["work_state"] for r in den] == ["work_now"], (brief(den), [r["state_basis"] for r in den])


@pytest.mark.parametrize("reason", [("CO", "109"), ("CO", "24")], ids=lambda r: "-".join(r))
def test_the_service_is_listed_as_it_was_before_677(world, tmp_path, reason):
    store, lg = world
    link = _world(store, lg, tmp_path, n=81, reason=reason, names_plan=True)
    run(store, TODAY)
    _as_before_677(store, link)


def test_the_hold_switches_off_in_one_place(world, tmp_path, monkeypatch):
    """NAMED_PAYER_HOLDS off: the credit closes as #677 had it, the named plan or not (the owner will be asked)."""
    monkeypatch.setattr(states, "NAMED_PAYER_HOLDS", False)
    store, lg = world
    link = _world(store, lg, tmp_path, n=81, reason=("CO", "109"), names_plan=True)
    run(store, TODAY)
    _closed_as_677(store, link)


def test_without_a_named_payer_the_credit_closes_as_now(world, tmp_path):
    store, lg = world
    link = _world(store, lg, tmp_path, n=81, reason=("CO", "109"), names_plan=False)
    run(store, TODAY)
    _closed_as_677(store, link)


# ------------------------------------------------------------------------------------------- the named plan answered
def test_the_named_plan_denied_it_too_and_the_credit_closes_as_now(world, tmp_path):
    """The plan Medicare named answered the claim (its own submission) and paid nothing either (CO-96): nothing is left for
    anyone to bill, and the patient's payment settles the service as #677 has it."""
    store, lg = world
    trace = _answer(store, n=82, names=MA_PLAN)
    _answer(store, n=82, sub=2, payer=MA_PLAN, cfi="16", days=50, reason=("CO", "96"))
    link = _ema(store, lg, tmp_path, n=82, trace=trace)
    run(store, TODAY)
    _closed_as_677(store, link)
    assert "CO-109, CO-96" in _credit(store, link)[0]["state_basis"]


def test_the_named_plan_paid_and_put_the_rest_on_the_patient_and_the_credit_closes_as_now(world, tmp_path):
    """The plan paid $98.65 and put the patient's $125.00 on them (PR-2): EMA holds no credit, as the rules said before."""
    store, lg = world
    trace = _answer(store, n=83, names=MA_PLAN)
    _answer(store, n=83, sub=2, payer=MA_PLAN, cfi="16", days=50, lines=[
        ln("99214", 223.65, 98.65, [("PR", "2", 125.00)], svc=DAY, allowed=223.65), ln("G2211", 29.19, 29.19, [], svc=DAY, allowed=29.19)])
    link = _ema(store, lg, tmp_path, n=83, trace=trace)
    run(store, TODAY)
    got = _credit(store, link)
    assert [(r["work_state"], r["state_rule"]) for r in got] == [("done", "credit_settled_off_claim")], _why(got)


# ------------------------------------------------------------------------------------------- who the named payer is
def test_a_plan_named_by_its_id_alone_holds_the_credit(world, tmp_path):
    """NM1*PR with the payer's id and no name: no answer can be matched to it, so the plan has not answered."""
    store, lg = world
    trace = _answer(store, n=84)
    store.conn.execute("UPDATE claims SET corrected_payer_id = 'TESTMAPLAN', corrected_payer_name = NULL WHERE trace_number = ?",
                       (trace,))
    store.conn.commit()
    link = _ema(store, lg, tmp_path, n=84, trace=trace)
    run(store, TODAY)
    _as_before_677(store, link)


@pytest.mark.parametrize("which", ["first", "second"])
def test_two_answers_where_only_one_names_the_plan_hold_the_credit(world, tmp_path, which):
    """Medicare answered the claim twice (the practice sent it again), CO-109 both times, and only one answer names the
    plan to bill: that plan has still not answered."""
    store, lg = world
    trace = _answer(store, n=85, names=MA_PLAN if which == "first" else None)
    _answer(store, n=85, sub=2, days=45, names=MA_PLAN if which == "second" else None)
    link = _ema(store, lg, tmp_path, n=85, trace=trace)
    run(store, TODAY)
    _as_before_677(store, link)


def test_a_plan_of_the_answering_payers_own_company_is_no_other_payer(world, tmp_path):
    """The Blue Cross test payer answers CO-109 and names its own Medicare Advantage plan: the same company (Anthem / BCBS
    and Anthem Medicare Advantage), not another payer, so the credit closes as #677 has it."""
    store, lg = world
    trace = _answer(store, n=86, payer=BC_835, cfi="12", names=BC_PLAN)
    link = _ema(store, lg, tmp_path, n=86, trace=trace, payer=P["bcbs"])
    run(store, TODAY)
    _closed_as_677(store, link)


def test_a_payer_that_shares_only_a_first_word_with_the_plan_is_no_answer_of_it(world, tmp_path):
    """Medicare names TESTCARE MEDICARE ADVANTAGE; TESTCARE HEALTH answered (CO-96). The payer name rules know neither name,
    so only the plan's own name would be an answer of it: the plan has not answered and the credit stays listed."""
    store, lg = world
    trace = _answer(store, n=87, names=MA_PLAN)
    _answer(store, n=87, sub=2, payer="TESTCARE HEALTH", cfi="16", days=50, reason=("CO", "96"))
    link = _ema(store, lg, tmp_path, n=87, trace=trace)
    run(store, TODAY)
    got = _credit(store, link)
    assert [(r["work_state"], r["state_rule"]) for r in got] == [("work_now", "credit_refund")], _why(got)
