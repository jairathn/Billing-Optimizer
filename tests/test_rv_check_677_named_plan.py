"""Release check of wip/rv-fix (4 Dec 2026), check 4 (F7 and F7b): #677 (2ca405d, 683befd), a Medicare answer that
sends the claim on to another payer, and a denial of the practice's own beside a credit the patient settled.

What the code does: states.credit_off_claim closes a self-pay credit as settled by the patient ('no refund is due') when
every standing 835 answer to the service, from every payer on the bill, paid nothing and gave only reasons of
NOT_OURS_OR_NOT_COVERED (WRONG_PAYER_CARCS, which holds 109 and 24, plus 96, 204, 49), under the owner's switch and never
for a Medicaid plan or member. When one of those answers names another payer to bill (NM1*PR, the corrected priority
payer: its name, its id, or both) and that payer has not answered the claim, the credit is not closed
(states._named_payer_waits, switched off by states.NAMED_PAYER_HOLDS): the service is listed as it was before #677, the
credit in Work now (refund the patient's $125.00) and Medicare's denial waiting under that listed credit. The named payer
has answered when a standing answer of the bill (any submission, paid or denied) comes from that payer's own id or own
name, or from the same kind of plan of its company where the payer name rules know both names (settled.same_company and
the kind of plan: a company's commercial plan is not its Medicare Advantage or Medicaid plan); an answer that names a
Medicaid plan to bill never closes the credit (its patient is that plan's member). A name the rules do not know is
matched by its own words only (as detect._one_payer joins two sends), never by a first word it shares; an id is matched
by an answer that carries the same payer id (round 2 of the release check). Then (683befd, once.listed_once) a denial of
a service whose credit the patient settled waits under that credit only when every reason it carries is one of
NOT_OURS_OR_NOT_COVERED (F7b): its own reason, its own 835 answers' and, for a denial EMA alone shows, each of its
lines'. Any other reason (a CO-16 to correct and send again, on the 835 or only in EMA), or a line with no reason on
file, is work of its own and stays in Work now. An item that is no denial, decided as the credit on its line, waits
under the settled credit as 683befd had it.

Here traditional Medicare answers a visit CO-109 ("send the claim to the right contractor or plan"), or CO-24 (covered
under a managed care plan), and its 835 names a Medicare Advantage plan as the payer to bill. That plan never answered.
The patient paid $125.00 of the $223.65 charge and $98.65 was taken off their balance. The plan may still owe the service,
and the patient's payment may then be owed back. Every patient, claim, payer and amount is invented. Both store kinds.

The owner decided on 4 Dec 2026 that #677 closes these credits too, as a denial the patient paid in full is closed: the
hold is switched off (states.NAMED_PAYER_HOLDS is False) and tests/test_owner_677_named_plan.py holds the rule in force.
The tests here switch the hold on (the fixture _hold_on) and hold its rules for the day the owner switches it on."""
from __future__ import annotations

import datetime as dt
import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from remitwatch import once, states  # noqa: E402
from tests import ema_fixtures as F  # noqa: E402
from tests.test_sweep_fix3 import (MCR_835, P, _env, brief, items, kind, ln, load, later, pay, remit, run,  # noqa: E402,F401
                                   world)

SVC = dt.date(2024, 2, 29)              # a leap day
DAY = SVC.isoformat()
TODAY = "2024-06-03"
MA_PLAN = "TESTCARE MEDICARE ADVANTAGE"
BC_835 = "BLUE CROSS TEST"
BC_PLAN = "BLUE CROSS TEST MEDICARE ADVANTAGE"      # the same company's own Medicare Advantage plan


@pytest.fixture(autouse=True)
def _hold_on(monkeypatch):
    """The hold is built and switched off by the owner's decision of 4 Dec 2026; these tests hold its rules switched on.
    A test of the hold switched off sets it off again itself."""
    monkeypatch.setattr(states, "NAMED_PAYER_HOLDS", True)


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
    """NAMED_PAYER_HOLDS off (the owner's decision of 4 Dec 2026): the credit closes as #677 has it, the named plan or not."""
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
    """NM1*PR with the payer's id and no name: no answer carries that id, so the plan has not answered."""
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


def test_a_plan_of_the_answering_payers_own_company_is_another_payer(world, tmp_path):
    """The Blue Cross test payer answers CO-109 on its commercial plan and names its own company's Medicare Advantage plan
    (Anthem / BCBS and Anthem Medicare Advantage). That plan is another payer, and it has not answered: the service is
    listed as it was before #677 (round 2 of the release check: tests/test_rv_check_r2_same_company_plan.py)."""
    store, lg = world
    trace = _answer(store, n=86, payer=BC_835, cfi="12", names=BC_PLAN)
    link = _ema(store, lg, tmp_path, n=86, trace=trace, payer=P["bcbs"])
    run(store, TODAY)
    _as_before_677(store, link)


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


# ------------------------------------------------------------------------------------------- F7b: the denial's own reasons
def test_a_denial_for_a_reason_of_the_practices_own_stays_in_work_now(world, tmp_path):
    """No payer is named. Medicare denied the visit CO-109 and a biopsy (11102) CO-16 (information to correct and send again).
    The patient paid for the visit; EMA took the biopsy's charge off their balance. The credit closes as #677 has it and the
    visit's denial waits under it, but the biopsy's CO-16 is the practice's to correct and send again: it stays in Work now."""
    store, lg = world
    trace = _answer(store, n=88, lines=_lines(("CO", "109"), [ln("11102", 129.19, 0, [("CO", "16", 129.19)], svc=DAY)]))
    more = [F.production_row(payer="Patient", link=None, cpt="11102", svc=SVC, posted=after(1), charges=129.19),
            F.production_row(payer="Patient", link=None, cpt="11102", svc=SVC, posted=after(31), pat_adj=129.19)]
    link = _ema(store, lg, tmp_path, n=88, trace=trace, codes=("99214", "G2211", "11102"), more=more)
    run(store, TODAY)
    _closed_as_677(store, link)
    bx = _denials(store, "11102")
    assert [(r["work_state"], r["carc"]) for r in bx] == [("work_now", "16")], (_why(bx), _why(_credit(store, link)))
    # the reasons of each denial's own standing answers, as states_of hands them to listed_once (a whole claim's denial
    # lists every code it holds, so a CO-16 on another of its lines is among them); a credit carries none
    got = states.states_of(store.conn, [*_denials(store), *bx, *_credit(store, link)], today=TODAY)
    assert [got[r["finding_id"]].get("own_reasons") for r in (*_denials(store), *bx, *_credit(store, link))] == [["109"], ["16"], None], got


@pytest.mark.parametrize("own, waits", [(["109"], True), (["109", "16"], False)], ids=["own_co109", "own_co16_too"])
def test_a_denial_whose_own_answers_give_another_reason_stays_in_work_now(own, waits):
    """listed_once on its own (no store): a denial of the payer's whose reason with the most money is CO-109, on the visit of
    a credit the patient settled. The reasons of its own standing answers (states_of's 'own_reasons': for a whole claim's
    denial, those of every line it holds) decide with it: a CO-16 among them keeps it in Work now."""
    bill = F.claim_id(93)
    credit = {"finding_id": "c" * 24, "signal": "CREDIT_BALANCE", "category": "refund", "status": "open", "stale": 0,
              "patient_control_number": bill, "service_date": DAY, "procedure_code": "99214", "shortfall_cents": 12500,
              "evidence": json.dumps({"lines": [["99214", DAY, 22365, 0]]})}
    denial = {"finding_id": "d" * 24, "signal": "CLAIM_DENIED_UNPAID", "category": "denial", "status": "open", "stale": 0,
              "patient_control_number": bill, "service_date": DAY, "procedure_code": "99214", "line_key": None,
              "shortfall_cents": 35284, "carc": "109", "evidence": json.dumps({"codes": ["99214", "11102"]})}
    got = {credit["finding_id"]: {"work_state": "done", "rule": once.SETTLED_CREDIT_RULE},
           denial["finding_id"]: {"work_state": "work_now", "rule": "open", "own_reasons": own}}
    n = once.listed_once([credit, denial], got, today=TODAY)
    st = got[denial["finding_id"]]
    if waits:
        assert n == 1 and st["work_state"] == "waiting" and st["listed_under"] == credit["finding_id"], st
    else:
        assert n == 0 and st["work_state"] == "work_now" and "listed_under" not in st, st


@pytest.mark.parametrize("carc, waits", [("109", True), ("16", False), (None, False)], ids=["co109", "co16", "no_reason"])
def test_a_denial_only_ema_shows_waits_under_the_settled_credit_only_for_a_not_ours_reason(carc, waits):
    """listed_once on its own (no store): a denial EMA alone shows on the service of a credit the patient settled. Its own
    reason decides: CO-109 waits there at $0; CO-16, or no reason on file, stays in Work now."""
    bill = F.claim_id(89)
    credit = {"finding_id": "c" * 24, "signal": "CREDIT_BALANCE", "category": "refund", "status": "open", "stale": 0,
              "patient_control_number": bill, "service_date": DAY, "procedure_code": "99214", "shortfall_cents": 12500,
              "evidence": json.dumps({"lines": [["99214", DAY, 22365, 0]]})}
    denial = {"finding_id": "d" * 24, "signal": "EMA_DENIED", "category": "denial", "status": "open", "stale": 0,
              "patient_control_number": bill, "service_date": DAY, "procedure_code": "99214", "line_key": None,
              "shortfall_cents": 22365, "carc": carc, "evidence": json.dumps({})}
    got = {credit["finding_id"]: {"work_state": "done", "rule": once.SETTLED_CREDIT_RULE},
           denial["finding_id"]: {"work_state": "work_now", "rule": "ema_denied"}}
    n = once.listed_once([credit, denial], got, today=TODAY)
    st = got[denial["finding_id"]]
    if waits:
        assert n == 1 and st["work_state"] == "waiting" and st["listed_under"] == credit["finding_id"], st
    else:
        assert n == 0 and st["work_state"] == "work_now" and "listed_under" not in st, st


def test_an_item_that_is_no_denial_decided_as_the_credit_on_its_line_still_waits_under_the_settled_credit():
    """listed_once on its own (no store): 683befd as it was for an item that is no denial (a short payment) whose state is
    the credit on its line (credit_refund). It waits under the credit the patient settled whatever its reason: F7b reads
    the reasons of denials only."""
    bill = F.claim_id(91)
    credit = {"finding_id": "a" * 24, "signal": "CREDIT_BALANCE", "category": "refund", "status": "open", "stale": 0,
              "patient_control_number": bill, "service_date": DAY, "procedure_code": "99214", "shortfall_cents": 12500,
              "evidence": json.dumps({"lines": [["99214", DAY, 22365, 0]]})}
    short = {"finding_id": "b" * 24, "signal": "UNDERPAID", "category": "underpayment", "status": "open", "stale": 0,
             "patient_control_number": bill, "service_date": DAY, "procedure_code": "99214", "line_key": "k" * 24,
             "shortfall_cents": 4100, "carc": "45", "evidence": json.dumps({})}
    got = {credit["finding_id"]: {"work_state": "done", "rule": once.SETTLED_CREDIT_RULE},
           short["finding_id"]: {"work_state": "work_now", "rule": "credit_refund"}}
    assert once.listed_once([credit, short], got, today=TODAY) == 1
    st = got[short["finding_id"]]
    assert st["work_state"] == "waiting" and st["listed_under"] == credit["finding_id"], st


@pytest.mark.parametrize("second, waits", [("CO-109", True), ("CO-16", False), ("A/R Denied", False)],
                         ids=["co109_beside", "co16_beside", "no_reason_beside"])
def test_every_line_of_a_denial_only_ema_shows_must_give_a_not_ours_reason(second, waits):
    """listed_once on its own (no store): a denial EMA alone shows on the visit of a credit the patient settled, whose reason
    with the most money is CO-109, and a second line of the same visit (a biopsy) with a reason of its own. It waits under
    the settled credit only when that line's reason is one of NOT_OURS_OR_NOT_COVERED too: a CO-16 beside it, or a line with
    no reason on file (EMA's 'A/R Denied'), keeps the whole denial in Work now."""
    bill = F.claim_id(90)
    credit = {"finding_id": "e" * 24, "signal": "CREDIT_BALANCE", "category": "refund", "status": "open", "stale": 0,
              "patient_control_number": bill, "service_date": DAY, "procedure_code": "99214", "shortfall_cents": 12500,
              "evidence": json.dumps({"lines": [["99214", DAY, 22365, 0]]})}
    posted = after(22).isoformat()
    denial = {"finding_id": "f" * 24, "signal": "EMA_DENIED", "category": "denial", "status": "open", "stale": 0,
              "patient_control_number": bill, "service_date": DAY, "procedure_code": "99214", "line_key": None,
              "shortfall_cents": 35284, "carc": "109",
              "evidence": json.dumps({"lines": [["99214", DAY, 22365, "CO-109", posted, 0],
                                                ["11102", DAY, 12919, second, posted, 0]]})}
    got = {credit["finding_id"]: {"work_state": "done", "rule": once.SETTLED_CREDIT_RULE},
           denial["finding_id"]: {"work_state": "work_now", "rule": "ema_denied"}}
    n = once.listed_once([credit, denial], got, today=TODAY)
    st = got[denial["finding_id"]]
    if waits:
        assert n == 1 and st["work_state"] == "waiting" and st["listed_under"] == credit["finding_id"], st
    else:
        assert n == 0 and st["work_state"] == "work_now" and "listed_under" not in st, st
