"""C-1 (the fix round check of 4 Dec 2026, #702): an item waits under a listed credit only when the credit holds all of its
money.

Medicare denies a claim whole (CLP02 4): the visit (99214) and a biopsy (11102) CO-16 with M51 (correct it and send it
again). The patient paid $125.00 for the visit, so EMA shows a credit on the visit's line. Where that credit stays listed (a
refund to decide), the whole claim's item was decided as the credit on its line (patient_paid_co) and waited under the
credit item in once.listed_once's F pass, although the credit holds only the visit's money. The biopsy's CO-16 ($150.00)
was then on no list. When the payer processed the claim (CLP02 1) the biopsy's own item is in Work now.

The credit stays listed when the answer names a Medicaid plan to bill, when the owner's switch patient_paid_settles is off,
when the claim is a Medicaid plan's own, and, with every switch as shipped, when the visit's denial puts it on the practice
(CO-50: what the patient paid for it may be owed back). The check's tests are kept in plans/review_tests/frchk_2026-12-04/
(rt_frchk_c_status4_credit_kept.py, rt_frchk_c_ver_c1_default_switches.py); these are theirs, together.

Now an item waits under a listed credit only when every service it is about is one of the credit's lines: each service a
whole claim's denial lists unpaid (on its own date), each line of a denial EMA alone shows, and one line's service (under
the code it was billed as too). A line the rules never pursue on its own (a post-op visit, G2211, a line billed or left open
under $1) needs no credit of its own; a line whose charge is not known does. Controls: the patient paid for the biopsy as
well, so the credit holds both lines, and the claim's item (or each line's) still waits under it, as before.

Every patient, claim, payer and amount here is invented. The world tests run on both store kinds (tests/test_sweep_fix3.py's
world fixture); the others call listed_once on its own."""
from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import once, settled  # noqa: E402
from tests import ema_fixtures as F  # noqa: E402
from tests.test_next_status4_credit_denial import BIOPSY, DAY, SVC, TODAY, _biopsy, after  # noqa: E402
from tests.test_sweep_fix3 import MCR_835, P, _env, brief, items, kind, ln, load, later, pay, remit, run, world  # noqa: E402,F401

MEDICAID_835 = "TEST STATE MEDICAID"        # a Medicaid plan's own 835 (filing indicator MC)
MEDICAID_EMA = "Test State Medicaid"

# the ways the visit's credit stays listed (never settled by the patient: #677 leaves each a refund question)
WAYS = {
    # Medicare's answer names a Medicaid plan as the payer to bill (states._names_medicaid)
    "medicaid_named": dict(names="HUMANA HEALTHY HORIZONS IN TEST"),
    # the owner's switch off: no patient's payment settles anything (settled.SWITCHES)
    "switch_off": dict(),
    # the Medicaid plan's own answer: its member's payment is a refund question (states._patient_paid_may_settle)
    "medicaid_own": dict(payer=MEDICAID_835, cfi="MC", ema_payer=MEDICAID_EMA),
    # every switch as shipped: the visit CO-50 (not reasonable and necessary) puts it on the practice
    "visit_co50": dict(visit_reason="50"),
}
NUMBER = {"medicaid_named": 61, "switch_off": 62, "medicaid_own": 63, "visit_co50": 71}


def _world(store, lg, tmp_path, *, n, status, visit_reason="109", payer=MCR_835, cfi="MB", ema_payer=P["medicare"],
           names=None, biopsy_paid=False, biopsy_reason="16"):
    """test_next_status4_credit_denial's world: the payer's one answer to the claim (`status`), the visit `visit_reason`, the
    biopsy CO-`biopsy_reason` (a CO-16 with M51), naming `names` as the payer to bill when given. EMA: the payer's $0 on
    both lines and the patient's charge, payment ($125.00) and write-off of the visit; with `biopsy_paid`, of the biopsy
    too ($100.00 paid, $50.00 written off), so the credit holds both lines."""
    trace = f"8898{n:02d}101"
    claim = {"pcn": F.claim_id(n), "icn": f"MCRT{n:03d}", "received": after(5).isoformat(), "cfi": cfi, "status": status,
             "lines": [ln("99214", 223.65, 0, [("CO", visit_reason, 223.65)], svc=DAY),
                       ln("11102", BIOPSY, 0, [("CO", biopsy_reason, BIOPSY)], svc=DAY,
                          rmk=("M51",) if biopsy_reason == "16" else ())]}
    if names:
        claim["corrected_payer"] = names
    remit(store, trace=trace, paid_on=after(20).isoformat(), payer=payer, claims=[claim])
    link = F.link_no(n)
    rows = [pay(link, trace, 0, c, svc=SVC, posted=after(22), payer=ema_payer) for c in ("99214", "11102")]
    rows += [later(SVC, after(60))]
    rows += [F.production_row(payer="Patient", link=None, cpt="99214", svc=SVC, posted=after(1), charges=223.65),
             F.production_row(payer="Patient", link=None, cpt="99214", svc=SVC, posted=after(30), pat_paid=125.00),
             F.production_row(payer="Patient", link=None, cpt="99214", svc=SVC, posted=after(31), pat_adj=98.65)]
    if biopsy_paid:
        rows += [F.production_row(payer="Patient", link=None, cpt="11102", svc=SVC, posted=after(1), charges=BIOPSY),
                 F.production_row(payer="Patient", link=None, cpt="11102", svc=SVC, posted=after(30), pat_paid=100.00),
                 F.production_row(payer="Patient", link=None, cpt="11102", svc=SVC, posted=after(31), pat_adj=50.00)]
    load(store, lg, tmp_path, rows, [F.ar_row(claim=F.claim_id(n), link=link, svc=SVC, current=0, aging=after(50), cpt="99214")])
    return link


def _switch_off(store):
    settled.record_switch(store.conn, {"name": "patient_paid_settles", "on": False, "actor": "Owner Test",
                                       "at": "2024-05-01T00:00:00+00:00"})
    store.conn.commit()


def _run_way(store, lg, tmp_path, way, status, **kw):
    if way == "switch_off":
        _switch_off(store)
    _world(store, lg, tmp_path, n=NUMBER[way], status=status, **WAYS[way], **kw)
    run(store, TODAY)
    rows = items(store)
    credit = [r for r in rows if r["signal"] == "CREDIT_BALANCE"]
    # the precondition: the credit is NOT settled by the patient; it stays listed, a refund to decide
    assert [(r["work_state"], r["state_rule"]) for r in credit] == [("work_now", "credit_refund")], brief(rows)
    return rows, credit[0]


@pytest.mark.parametrize("way", list(WAYS))
@pytest.mark.parametrize("status", ["1", "4"], ids=["processed", "denied_whole"])
def test_the_biopsys_co16_is_in_work_now_beside_a_credit_that_stays_listed(world, tmp_path, status, way):
    store, lg = world
    rows, credit = _run_way(store, lg, tmp_path, way, status)
    got = _biopsy(store)
    assert got and [(r["work_state"], r["state_rule"] == "listed_under") for r in got] == [("work_now", False)], (
        "the biopsy's CO-16 ($150.00, correct and send again) is on no list: the item that carries it waits under the "
        "visit's credit, which holds the visit's money only", brief(got), [r["state_basis"] for r in got])
    # the credit holds the visit's line alone, and stays listed beside it: each dollar on a list
    assert {x[0] for x in json.loads(credit["evidence"])["lines"]} == {"99214"}, credit["evidence"]


@pytest.mark.parametrize("way", list(WAYS))
@pytest.mark.parametrize("status", ["1", "4"], ids=["processed", "denied_whole"])
def test_control_a_credit_that_holds_both_lines_still_carries_the_claims_denials(world, tmp_path, status, way):
    """As before the fix: the patient paid for the biopsy too, so the credit holds both lines. The whole claim's denial
    (denied whole), or each line's (processed), waits under the credit item: one piece of work, counted there once."""
    store, lg = world
    rows, credit = _run_way(store, lg, tmp_path, way, status, biopsy_paid=True)
    assert {x[0] for x in json.loads(credit["evidence"])["lines"]} == {"99214", "11102"}, credit["evidence"]
    others = [r for r in rows if r["signal"] != "CREDIT_BALANCE"]
    want = ["CLAIM_DENIED_UNPAID"] if status == "4" else ["11102", "99214"]
    assert sorted(r["signal"] if status == "4" else r["procedure_code"] for r in others) == want, brief(rows)
    for r in others:
        assert (r["work_state"], r["state_rule"]) == ("waiting", "listed_under"), brief(rows)
        assert f"({credit['finding_id']})" in r["state_basis"], r["state_basis"]


# ------------------------------------------------------------------------------------- listed_once on its own (no store)
def _credit(bill, lines, fid="c" * 24, day=DAY):
    return {"finding_id": fid, "signal": "CREDIT_BALANCE", "category": "refund", "status": "open", "stale": 0,
            "patient_control_number": bill, "service_date": day, "procedure_code": lines[0][0], "line_key": None,
            "shortfall_cents": -sum(x[2] for x in lines), "evidence": json.dumps({"lines": lines})}


def _listed(credit, denial, rule="patient_paid_co"):
    got = {credit["finding_id"]: {"work_state": "work_now", "rule": "credit_refund"},
           denial["finding_id"]: {"work_state": "work_now", "rule": rule}}
    n = once.listed_once([credit, denial], got, today=TODAY)
    return n, got[denial["finding_id"]]


@pytest.mark.parametrize("held, waits", [("both", True), ("first_day_only", False)])
def test_a_whole_claims_denial_on_two_days_waits_only_under_a_credit_that_holds_each_day(held, waits):
    """A whole claim's denial of a visit on 31 Dec and a biopsy on 1 Jan (the claim's lines on two days, across a year end),
    decided as the credit on its line. Its services are those it lists unpaid, each on its own day: a credit holding both
    carries it; a credit holding only the visit's day does not, and the claim stays listed for the biopsy."""
    bill, d1, d2 = F.claim_id(94), "2025-12-31", "2026-01-01"
    lines = [["99214", d1, -22365, 0], ["11102", d2, -15000, 0]] if held == "both" else [["99214", d1, -22365, 0]]
    credit = _credit(bill, lines, day=d1)
    denial = {"finding_id": "d" * 24, "signal": "CLAIM_DENIED_UNPAID", "category": "denial", "status": "open", "stale": 0,
              "patient_control_number": bill, "service_date": d1, "procedure_code": None, "line_key": None,
              "shortfall_cents": None, "carc": "16",
              "evidence": json.dumps({"codes": ["99214", "11102"], "unpaid": [["11102", d2], ["99214", d1]]})}
    n, st = _listed(credit, denial)
    if waits:
        assert n == 1 and st["work_state"] == "waiting" and st["listed_under"] == credit["finding_id"], st
    else:
        assert n == 0 and st["work_state"] == "work_now" and "listed_under" not in st, st


@pytest.mark.parametrize("held, waits", [("both", True), ("visit_only", False)])
def test_a_denial_only_ema_shows_waits_only_under_a_credit_that_holds_each_of_its_lines(held, waits):
    """A denial EMA alone shows on the visit (CO-50) and a biopsy (CO-16) of one day, decided as the credit on its line. Its
    lines are its services: a credit holding only the visit leaves the biopsy's denial in Work now."""
    bill = F.claim_id(95)
    posted = after(22).isoformat()
    lines = [["11102", DAY, -15000, 0], ["99214", DAY, -22365, 0]] if held == "both" else [["99214", DAY, -22365, 0]]
    credit = _credit(bill, lines)
    denial = {"finding_id": "e" * 24, "signal": "EMA_DENIED", "category": "denial", "status": "open", "stale": 0,
              "patient_control_number": bill, "service_date": DAY, "procedure_code": "99214", "line_key": None,
              "shortfall_cents": 37365, "carc": "50",
              "evidence": json.dumps({"lines": [["99214", DAY, 22365, "CO-50", posted, 0],
                                                ["11102", DAY, 15000, "CO-16", posted, 0]]})}
    n, st = _listed(credit, denial)
    if waits:
        assert n == 1 and st["work_state"] == "waiting" and st["listed_under"] == credit["finding_id"], st
    else:
        assert n == 0 and st["work_state"] == "work_now" and "listed_under" not in st, st


def test_control_one_lines_denial_answered_under_another_code_still_waits_under_its_lines_credit():
    """As before the fix: one line's denial, which the payer answered as 11103 for the 11102 billed, decided as the credit on
    its line. Its one service is known by both codes, and the credit holds the line billed: it waits under the credit."""
    bill = F.claim_id(96)
    credit = _credit(bill, [["11102", DAY, -15000, 0]])
    denial = {"finding_id": "f" * 24, "signal": "DENIED_CODING", "category": "denial", "status": "open", "stale": 0,
              "patient_control_number": bill, "service_date": DAY, "procedure_code": "11103",
              "original_procedure_code": "11102", "line_key": "L-" + "f" * 22, "shortfall_cents": 15000, "carc": "16",
              "evidence": json.dumps({})}
    n, st = _listed(credit, denial, rule="credit_refund")
    assert n == 1 and st["work_state"] == "waiting" and st["listed_under"] == credit["finding_id"], st


@pytest.mark.parametrize("evidence, waits", [
    # malformed pairs are skipped: its codes decide, and the biopsy is not on the credit
    ({"codes": ["99214", "11102"], "unpaid": [None, "11102", ["99214"], []]}, False),
    # a list of pairs that is no list at all is skipped the same way
    ({"codes": ["99214", "11102"], "unpaid": 7, "lines": "11102"}, False),
    # no list of its services at all: its own code is its one service, held by the credit (as before)
    ({}, True),
], ids=["malformed_pairs", "pairs_not_a_list", "nothing_listed"])
def test_a_whole_claims_denial_with_evidence_that_lists_its_services_badly(evidence, waits):
    bill = F.claim_id(97)
    credit = _credit(bill, [["99214", DAY, -22365, 0]])
    denial = {"finding_id": "9" * 24, "signal": "CLAIM_DENIED_UNPAID", "category": "denial", "status": "open", "stale": 0,
              "patient_control_number": bill, "service_date": DAY, "procedure_code": "99214", "line_key": None,
              "shortfall_cents": 0, "carc": "16", "evidence": json.dumps(evidence)}
    n, st = _listed(credit, denial)
    if waits:
        assert n == 1 and st["work_state"] == "waiting" and st["listed_under"] == credit["finding_id"], st
    else:
        assert n == 0 and st["work_state"] == "work_now" and "listed_under" not in st, st


@pytest.mark.parametrize("held, waits", [("biopsy", True), ("post_op_only", False)])
def test_a_post_op_visit_on_a_whole_claims_denial_needs_no_credit_of_its_own(held, waits):
    """A whole claim's denial of a biopsy and the post-op visit (99024, billed for the record and never paid), decided as the
    credit on its line. The post-op visit carries none of its money, so a credit holding the biopsy holds all of it and the
    claim waits under it, as before the fix. A credit on the post-op visit alone holds none of it: the claim stays listed."""
    bill = F.claim_id(98)
    lines = [["11102", DAY, -15000, 0]] if held == "biopsy" else [["99024", DAY, -100, 0]]
    credit = _credit(bill, lines)
    denial = {"finding_id": "8" * 24, "signal": "CLAIM_DENIED_UNPAID", "category": "denial", "status": "open", "stale": 0,
              "patient_control_number": bill, "service_date": DAY, "procedure_code": None, "line_key": None,
              "shortfall_cents": None, "carc": "16",
              "evidence": json.dumps({"codes": ["11102", "99024"], "unpaid": [["11102", DAY], ["99024", DAY]]})}
    n, st = _listed(credit, denial)
    if waits:
        assert n == 1 and st["work_state"] == "waiting" and st["listed_under"] == credit["finding_id"], st
    else:
        assert n == 0 and st["work_state"] == "work_now" and "listed_under" not in st, st


NOT_PURSUED = {
    # a whole claim's denial of the visit and its G2211, which the rules never appeal on its own (archive_rules.NO_CODE)
    "g2211": ("CLAIM_DENIED_UNPAID", {"codes": ["99214", "G2211"], "unpaid": [["99214", DAY], ["G2211", DAY]]}, True),
    # a claim nobody answered: the visit and a quality code billed at $0.00, on which nothing is owed
    "quality_code_at_nothing": ("NO_ANSWER", {"codes": ["1036F", "99214"],
                                              "lines": [["99214", DAY, 22365, 11000], ["1036F", DAY, 0, 0]]}, True),
    # a claim never sent: the visit and a line whose open balance is a penny
    "penny_balance": ("NOT_SENT", {"codes": ["99214", "G8427"], "lines": [["99214", DAY, 22365], ["G8427", DAY, 1]]}, True),
    # controls: a line whose charge is not known is money, and so is a biopsy's charge; the visit's credit holds neither
    "charge_not_known": ("NO_ANSWER", {"codes": ["11102", "99214"],
                                       "lines": [["99214", DAY, 22365, 11000], ["11102", DAY, None, None]]}, False),
    "biopsy_charged": ("NOT_SENT", {"codes": ["11102", "99214"], "lines": [["99214", DAY, 22365], ["11102", DAY, 15000]]}, False),
}


@pytest.mark.parametrize("case", list(NOT_PURSUED))
def test_a_line_the_rules_never_pursue_on_its_own_needs_no_credit_of_its_own(case):
    """An item about a claim's lines, decided as the credit on its line, where the patient's credit holds the visit. A line
    the rules never pursue on its own (G2211, a line billed or left open under $1) holds none of the item's money: the item
    waits under the visit's credit, as before the fix. A line with money, or whose charge is not known, keeps it listed."""
    signal, evidence, waits = NOT_PURSUED[case]
    bill = F.claim_id(99)
    credit = _credit(bill, [["99214", DAY, -12500, 0]])
    item = {"finding_id": "7" * 24, "signal": signal, "category": "denial", "status": "open", "stale": 0,
            "patient_control_number": bill, "service_date": DAY, "procedure_code": "99214", "line_key": None,
            "shortfall_cents": 11000, "carc": "16" if signal == "CLAIM_DENIED_UNPAID" else None,
            "evidence": json.dumps(evidence)}
    n, st = _listed(credit, item)
    if waits:
        assert n == 1 and st["work_state"] == "waiting" and st["listed_under"] == credit["finding_id"], st
    else:
        assert n == 0 and st["work_state"] == "work_now" and "listed_under" not in st, st
