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

The review of 7 Dec 2026 (C1-1, C1-2, C1-3). A whole claim's 'unpaid' list names no charge, and archive_rules.NO_CODE
counts every G2211 as never pursued. Detect's whole-claim pass now names, in the item's evidence ('not_pursued_alone'),
the services it lists that the rules never pursue on their own: a post-op visit, a G2211 the line rule would not list
(detect._g2211_correctable), a line charged $1 or less. once._services reads that list in place of NO_CODE and the
amount; an item saved before it keeps the old reading. So a quality code billed at $0.00 beside the visit waits under the
visit's credit again (C1-1), and a G2211 the payer would pay once corrected keeps the claim on Work now (C1-3). An item
kept listed because the credit holds only some of its services is sized at the services outside the credit, named in its
basis (C1-2): the claim's Work now dollars are the same whether the payer processed it or denied it whole.

Every patient, claim, payer and amount here is invented. The world tests run on both store kinds (tests/test_sweep_fix3.py's
world fixture); the others call listed_once on its own."""
from __future__ import annotations

import datetime as dt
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
# detect's whole-claim pass: the services a whole claim's denial lists unpaid that the rules never pursue on their own
ALONE = "not_pursued_alone"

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
    # a whole claim's denial of the visit and a G2211 the line rule would not list (detect._g2211_correctable: say the payer
    # does not pay G2211), which the whole-claim pass names as not pursued on its own
    "g2211": ("CLAIM_DENIED_UNPAID", {"codes": ["99214", "G2211"], "unpaid": [["99214", DAY], ["G2211", DAY]],
                                      ALONE: [["G2211", DAY]]}, True),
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


# =================================================================== the review of 7 Dec 2026: C1-1, C1-2 and C1-3
MARKS = {
    # the pass named the quality code billed at $0.00 (among entries that are no service: skipped): the visit's credit holds
    # all of the money
    "quality_code_named": ([["99214", DAY], ["G8427", DAY]], [None, ["G8427"], [None, DAY], ["G8427", DAY]], True),
    # a G2211 the payer would pay once corrected (detect._g2211_correctable): named nowhere, it needs the credit too
    "g2211_correctable": ([["99214", DAY], ["G2211", DAY]], [], False),
    # the pass named a G2211 of another day (a day after the leap day): the leap day's G2211 is still money of its own
    "g2211_named_on_another_day": ([["99214", DAY], ["G2211", DAY]], [["G2211", "2024-03-01"]], False),
    # an item saved before the pass named them (no such list, or one that is no list): the reading before, a G2211 needs no
    # credit of its own (archive_rules.NO_CODE) and a quality code with no charge on its entry does
    "saved_before_g2211": ([["99214", DAY], ["G2211", DAY]], None, True),
    "saved_before_quality_code": ([["99214", DAY], ["G8427", DAY]], None, False),
    "named_list_not_a_list": ([["99214", DAY], ["G8427", DAY]], "G8427", False),
}


@pytest.mark.parametrize("case", list(MARKS))
def test_the_whole_claim_pass_names_what_needs_no_credit_of_its_own(case):
    """C1-1 and C1-3: a whole claim's denial of the visit and one more service, decided as the credit on its line, where the
    patient's credit holds the visit. The services detect's whole-claim pass names as never pursued on their own
    ('not_pursued_alone') need no credit of their own, in place of archive_rules.NO_CODE and the amount."""
    unpaid, named, waits = MARKS[case]
    bill = F.claim_id(93)
    credit = _credit(bill, [["99214", DAY, -12500, 0]])
    evidence = {"codes": sorted({p[0] for p in unpaid}), "unpaid": unpaid}
    if named is not None:
        evidence[ALONE] = named
    denial = {"finding_id": "5" * 24, "signal": "CLAIM_DENIED_UNPAID", "category": "denial", "status": "open", "stale": 0,
              "patient_control_number": bill, "service_date": DAY, "procedure_code": None, "line_key": None,
              "shortfall_cents": 11760, "carc": "50", "evidence": json.dumps(evidence)}
    n, st = _listed(credit, denial)
    if waits:
        assert n == 1 and st["work_state"] == "waiting" and st["listed_under"] == credit["finding_id"], st
    else:
        assert n == 0 and st["work_state"] == "work_now" and "listed_under" not in st, st


def _rated_world(store, lg, tmp_path, *, n, status, lines, rated, **claim_extra):
    """Medicare pays each of `rated` ((code, charge, paid) in dollars) on 12 other visits of January 2024, so it has a rate of
    its own for each; then it answers the claim's `lines` (ln(...)) on the leap day, processed (CLP02 1) or denied whole
    (CLP02 4), with `claim_extra` on the claim (its claim-level reasons and remarks). EMA: Medicare's $0 on each line, and the
    patient's charge, payment ($125.00) and write-off of the visit. The visit's denial puts it on the practice, so what the
    patient paid may be owed back: the credit stays listed with every switch as shipped."""
    others = []
    for i in range(12):
        d = dt.date(2024, 1, 2 + i).isoformat()
        others.append({"pcn": F.claim_id(20 * n + i), "icn": f"MCRK{n:02d}{i:02d}", "received": "2024-01-20", "cfi": "MB",
                       "status": "1", "lines": [ln(c, charge, paid, [("CO", "45", round(charge - paid, 2))], svc=d, allowed=paid)
                                                for c, charge, paid in rated]})
    remit(store, trace=f"8896{n:02d}001", paid_on="2024-01-30", payer=MCR_835, claims=others)
    trace = f"8896{n:02d}101"
    claim = {"pcn": F.claim_id(n), "icn": f"MCRK{n:03d}", "received": after(5).isoformat(), "cfi": "MB", "status": status,
             "lines": lines, **claim_extra}
    remit(store, trace=trace, paid_on=after(20).isoformat(), payer=MCR_835, claims=[claim])
    link = F.link_no(n)
    rows = [pay(link, trace, 0, x["code"], svc=SVC, posted=after(22), payer=P["medicare"]) for x in lines]
    rows += [later(SVC, after(60))]
    rows += [F.production_row(payer="Patient", link=None, cpt="99214", svc=SVC, posted=after(1), charges=223.65),
             F.production_row(payer="Patient", link=None, cpt="99214", svc=SVC, posted=after(30), pat_paid=125.00),
             F.production_row(payer="Patient", link=None, cpt="99214", svc=SVC, posted=after(31), pat_adj=98.65)]
    load(store, lg, tmp_path, rows, [F.ar_row(claim=F.claim_id(n), link=link, svc=SVC, current=0, aging=after(50), cpt="99214")])


def _mine(store, n):
    bill = F.claim_id(n)[:-4]
    return [r for r in items(store) if str(r["patient_control_number"] or "").startswith(bill)]


def _work_now_dollars(rows):
    """The claim's Work now dollars beside the visit's credit: every other item of the claim in Work now, at its size."""
    return sum(int(r["shortfall_cents"] or 0) for r in rows if r["signal"] != "CREDIT_BALANCE" and r["work_state"] == "work_now")


def _the_credit(rows):
    credit = [r for r in rows if r["signal"] == "CREDIT_BALANCE"]
    # the precondition: the visit's credit stays listed, a refund to decide
    assert [(r["work_state"], r["state_rule"]) for r in credit] == [("work_now", "credit_refund")], brief(rows)
    assert {x[0] for x in json.loads(credit[0]["evidence"])["lines"]} == {"99214"}, credit[0]["evidence"]
    return credit[0]


VISIT_RATE = ("99214", 223.65, 117.60)        # Medicare pays the visit $117.60 on other days


@pytest.mark.parametrize("charge", [0.00, 0.01], ids=["zero", "penny"])
@pytest.mark.parametrize("status", ["1", "4"], ids=["processed", "denied_whole"])
def test_a_quality_code_at_nothing_beside_the_visit_waits_under_the_visits_credit(world, tmp_path, status, charge):
    """C1-1: Medicare denies the visit CO-50 and a quality code (G8427) billed at $0.00 or $0.01 with CO-246, and the
    patient's credit on the visit stays listed. The quality code holds none of the money, so the credit is the one piece of
    work. Processed, the visit's denial waits under it and the quality code makes no item. Denied whole, the claim's item
    waits under it too, as on 0acc5ab (on 5ba9387 it was listed beside the credit: the visit's work twice)."""
    store, lg = world
    _rated_world(store, lg, tmp_path, n=81, status=status, rated=[VISIT_RATE],
                 lines=[ln("99214", 223.65, 0, [("CO", "50", 223.65)], svc=DAY),
                        ln("G8427", charge, 0, [("CO", "246", charge)], svc=DAY)])
    run(store, TODAY)
    rows = _mine(store, 81)
    credit = _the_credit(rows)
    others = [r for r in rows if r["signal"] != "CREDIT_BALANCE"]
    assert others, brief(rows)
    for r in others:
        assert (r["work_state"], r["state_rule"]) == ("waiting", "listed_under"), (
            "the visit's credit is listed twice: an item beside it is in Work now", brief(rows),
            [x["state_basis"] for x in others])
        assert f"({credit['finding_id']})" in r["state_basis"], r["state_basis"]
    if status == "4":
        (claim,) = [r for r in others if r["signal"] == "CLAIM_DENIED_UNPAID"]
        ev = json.loads(claim["evidence"])
        assert ["G8427", DAY] in ev["unpaid"] and ev[ALONE] == [["G8427", DAY]], ev


@pytest.mark.parametrize("status", ["1", "4"], ids=["processed", "denied_whole"])
def test_a_g2211_the_payer_would_pay_once_corrected_keeps_the_claim_on_work_now(world, tmp_path, status):
    """C1-3: Medicare paid G2211 on 12 other visits of 2024, so a G2211 it denies for information (CO-16 MA63) is a claim to
    correct and send again (detect._g2211_correctable). Beside the visit (CO-50), whose credit stays listed: processed, the
    G2211's own item is in Work now; denied whole, the claim's item stays in Work now for the G2211 (the visit's credit holds
    the visit only), at the G2211's dollars, as processed (C1-2). On 5ba9387 it waited under the visit's credit."""
    store, lg = world
    _rated_world(store, lg, tmp_path, n=82, status=status, rated=[VISIT_RATE, ("G2211", 16.68, 16.05)],
                 lines=[ln("99214", 223.65, 0, [("CO", "50", 223.65)], svc=DAY),
                        ln("G2211", 16.68, 0, [("CO", "16", 16.68)], svc=DAY, rmk=("MA63",))])
    run(store, TODAY)
    rows = _mine(store, 82)
    _the_credit(rows)
    g2211 = [r for r in rows if r["signal"] != "CREDIT_BALANCE" and (
        r["procedure_code"] == "G2211" or ["G2211", DAY] in (json.loads(r["evidence"] or "{}").get("unpaid") or []))]
    assert g2211 and [r["work_state"] for r in g2211] == ["work_now"], (
        "the G2211's CO-16 (a claim to correct and send again at a payer that pays G2211) is on no list", brief(rows),
        [(r["signal"], r["state_rule"], r["state_basis"]) for r in g2211])
    assert _work_now_dollars(rows) == 1605, brief(rows)
    if status == "4":
        assert json.loads(g2211[0]["evidence"])[ALONE] == [], g2211[0]["evidence"]


@pytest.mark.parametrize("status", ["1", "4"], ids=["processed", "denied_whole"])
def test_control_a_g2211_the_payer_does_not_pay_waits_under_the_visits_credit(world, tmp_path, status):
    """C1-3's control: Medicare has no G2211 answers of its own on file (fewer than 10), so a G2211 it denies is no claim to
    correct (detect._g2211_correctable). Processed, it makes no item; denied whole, the whole-claim pass names it as never
    pursued on its own and the claim's item waits under the visit's credit, the one piece of work (as on 5ba9387)."""
    store, lg = world
    _rated_world(store, lg, tmp_path, n=83, status=status, rated=[VISIT_RATE],
                 lines=[ln("99214", 223.65, 0, [("CO", "50", 223.65)], svc=DAY),
                        ln("G2211", 16.68, 0, [("CO", "16", 16.68)], svc=DAY, rmk=("MA63",))])
    run(store, TODAY)
    rows = _mine(store, 83)
    credit = _the_credit(rows)
    others = [r for r in rows if r["signal"] != "CREDIT_BALANCE"]
    assert others and all((r["work_state"], r["state_rule"]) == ("waiting", "listed_under") for r in others), brief(rows)
    assert all(f"({credit['finding_id']})" in r["state_basis"] for r in others), [r["state_basis"] for r in others]
    if status == "4":
        (claim,) = others
        assert json.loads(claim["evidence"])[ALONE] == [["G2211", DAY]], claim["evidence"]


def test_a_g2211_with_no_reason_of_its_own_takes_the_claims_reason(world, tmp_path):
    """C1-3: Medicare denies the whole claim with its reason on the claim alone (CO-16 MA63 at the claim level, no reason on
    any line). A G2211 with no reason of its own takes the claim's: at a payer that pays G2211 it is a claim to correct and
    send again, so the claim's item stays in Work now for it beside the visit's credit, at the G2211's dollars."""
    store, lg = world
    _rated_world(store, lg, tmp_path, n=89, status="4", rated=[VISIT_RATE, ("G2211", 16.68, 16.05)],
                 lines=[ln("99214", 223.65, 0, svc=DAY), ln("G2211", 16.68, 0, svc=DAY)],
                 claim_adj=[("CO", "16", 240.33)], crmk=("MA63",))
    run(store, TODAY)
    rows = _mine(store, 89)
    _the_credit(rows)
    (claim,) = [r for r in rows if r["signal"] == "CLAIM_DENIED_UNPAID"]
    # (the patient paid nothing for the G2211: it is the payer's to pay, never on the refunds list with the visit's money)
    assert (claim["work_state"], claim["state_rule"]) == ("work_now", "open"), brief(rows)
    assert json.loads(claim["evidence"])[ALONE] == [] and _work_now_dollars(rows) == 1605, (claim["evidence"], brief(rows))


@pytest.mark.parametrize("status", ["1", "4"], ids=["processed", "denied_whole"])
def test_the_claims_work_now_dollars_beside_the_visits_credit_are_the_biopsys(world, tmp_path, status):
    """C1-2: Medicare pays the visit ($117.60) and the biopsy ($100.00) on 12 other visits. On the leap day it denies the visit
    CO-50 and the biopsy CO-16 M51, and the patient's credit on the visit stays listed. Processed, the biopsy's item is in
    Work now at $100.00 and the visit's denial waits under the credit. Denied whole, the claim's item stays in Work now for the
    biopsy, sized at the biopsy's $100.00 (the visit's money is the credit's), its basis naming that part: the same dollars
    either way (on 5ba9387, $217.60). The money checks still reconcile."""
    from remitwatch import selfcheck
    store, lg = world
    _rated_world(store, lg, tmp_path, n=84, status=status, rated=[VISIT_RATE, ("11102", BIOPSY, 100.00)],
                 lines=[ln("99214", 223.65, 0, [("CO", "50", 223.65)], svc=DAY),
                        ln("11102", BIOPSY, 0, [("CO", "16", BIOPSY)], svc=DAY, rmk=("M51",))])
    run(store, TODAY)
    rows = _mine(store, 84)
    credit = _the_credit(rows)
    listed = [r for r in rows if r["signal"] != "CREDIT_BALANCE" and r["work_state"] == "work_now"]
    assert listed, ("the biopsy's CO-16 is on no list", brief(rows))
    assert _work_now_dollars(rows) == 10000, ("the item listed beside the visit's credit counts the visit's dollars too",
                                              brief(rows), [(r["signal"], r["state_basis"]) for r in listed])
    if status == "4":
        (claim,) = listed
        assert (claim["signal"], claim["state_rule"]) == ("CLAIM_DENIED_UNPAID", "open"), brief(rows)
        assert claim["expected_cents"] == 10000, claim["expected_cents"]
        basis = claim["state_basis"]
        assert basis.startswith("Counted here for 11102 only ($100.00)"), basis
        assert f"The credit balance item ({credit['finding_id']}) carries 99214." in basis, basis
    # the money checks: every dollar EMA posted lands in one piece, and the store's EMA money equals the ledger's
    out = selfcheck.check_ledger(store.conn, lg, today=TODAY)
    got = {c["id"]: c["status"] for c in out["checks"]}
    assert got["money_conservation"] == "ok" and got["ledger_store"] == "ok", (got, out.get("gaps"))


# a part of a claim the credit does not hold: what each service is worth on its own, from the item's own evidence
POSTED = after(22).isoformat()
TWO = {"codes": ["11102", "99214"], "unpaid": [["11102", DAY], ["99214", DAY]], ALONE: []}
PARTS = {
    # a whole claim's denial: each service at the payer's own rate ('rate_expected')
    "whole_claim": ("CLAIM_DENIED_UNPAID", dict(TWO, rate_expected={f"11102 {DAY}": 10000, f"99214 {DAY}": 11760}), 10000),
    # a denial EMA alone shows: each line's expected amount ('line_expected', in the lines' order)
    "ema_denial": ("EMA_DENIED", {"lines": [["99214", DAY, 22365, "CO-50", POSTED, 0], ["11102", DAY, 15000, "CO-16", POSTED, 0]],
                                  "line_expected": [11760, 10000]}, 10000),
    # a claim nobody answered: each line's price (its fourth entry)
    "no_answer": ("NO_ANSWER", {"codes": ["11102", "99214"],
                                "lines": [["99214", DAY, 22365, 11760], ["11102", DAY, 15000, 10000]]}, 10000),
    # the biopsy has no rate of the payer's own (an estimate priced it), the visit has: the claim's dollars less the visit's
    "outside_not_rated": ("CLAIM_DENIED_UNPAID", dict(TWO, rate_expected={f"99214 {DAY}": 11760}), 10000),
    # a service partly paid ('units_unpaid'): its rate is for every unit billed, so it prices nothing here
    "outside_partly_paid": ("CLAIM_DENIED_UNPAID", dict(TWO, rate_expected={f"11102 {DAY}": 20000, f"99214 {DAY}": 11760},
                                                        units_unpaid={"11102": 1}), 10000),
    # no rate on file for either: the item keeps its dollars, and its basis says why
    "nothing_rated": ("CLAIM_DENIED_UNPAID", dict(TWO, rate_expected={}), None),
}


@pytest.mark.parametrize("case", list(PARTS))
def test_an_item_kept_beside_a_credit_that_holds_part_of_it_is_sized_at_the_rest(case):
    """C1-2: an item decided as the credit on its line (patient_paid_co), kept listed because the visit's credit holds the
    visit and not the biopsy, is worth the biopsy alone: its size (states' size_cents, which detect's save stores as its
    dollars) and its basis name that part and the credit that carries the rest."""
    signal, evidence, size = PARTS[case]
    bill = F.claim_id(92)
    credit = _credit(bill, [["99214", DAY, -12500, 0]])
    item = {"finding_id": "6" * 24, "signal": signal, "category": "denial", "status": "open", "stale": 0,
            "patient_control_number": bill, "service_date": DAY, "line_key": None, "shortfall_cents": 21760, "carc": "50",
            "procedure_code": None if signal == "CLAIM_DENIED_UNPAID" else "99214", "evidence": json.dumps(evidence)}
    got = {credit["finding_id"]: {"work_state": "work_now", "rule": "credit_refund"},
           item["finding_id"]: {"work_state": "work_now", "rule": "patient_paid_co",
                                "state_basis": "The payer's denial is on the practice"}}
    assert once.listed_once([credit, item], got, today=TODAY) == 0
    st = got[item["finding_id"]]
    assert st["work_state"] == "work_now" and "listed_under" not in st, st
    if size is None:
        assert "size_cents" not in st, st
        assert st["state_basis"].startswith(f"Listed here for 11102. The credit balance item ({credit['finding_id']}) carries "
                                            "99214, but no rate on file splits the claim's dollars"), st["state_basis"]
    else:
        assert (st["size_cents"], st["size_by"]) == (size, "credit_part"), st
        assert st["state_basis"] == (f"Counted here for 11102 only ($100.00). The credit balance item ({credit['finding_id']}) "
                                     "carries 99214. The payer's denial is on the practice"), st["state_basis"]


@pytest.mark.parametrize("case", ["credit_holds_all", "credit_holds_none", "state_sized_it", "recoded_part",
                                  "recoded_part_biopsy_not_rated"])
def test_controls_of_the_part_a_credit_does_not_hold(case):
    """C1-2's controls. A credit that holds every service carries the item (it waits, unsized). A credit on a service the
    rules never pursue alone (a post-op visit) holds none of the item's money: listed whole, its words as they were. A size
    a state set (a share) is that rule's own, and stays. A service billed again under another code and paid (states'
    recoded_part) is left out of the part, and the save takes nothing more off for it: summed from the services outside the
    credit, or (the biopsy with no rate of its own) the claim's dollars less the credit's part and the recoded one."""
    bill = F.claim_id(91)
    lines = {"credit_holds_all": [["99214", DAY, -12500, 0], ["11102", DAY, -5000, 0]],
             "credit_holds_none": [["99024", DAY, -100, 0]]}.get(case, [["99214", DAY, -12500, 0]])
    credit = _credit(bill, lines)
    recoded = case.startswith("recoded_part")
    unpaid = [["11102", DAY], ["11104", DAY], ["99214", DAY]] if recoded else [["11102", DAY], ["99214", DAY]]
    if case == "credit_holds_none":
        unpaid = [["11102", DAY], ["99024", DAY]]
    rates = {f"11102 {DAY}": 10000, f"11104 {DAY}": 4000, f"99214 {DAY}": 11760, f"99024 {DAY}": 0}
    if case == "recoded_part_biopsy_not_rated":
        rates.pop(f"11102 {DAY}")
    named = [["99024", DAY]] if case == "credit_holds_none" else []
    evidence = {"codes": sorted({p[0] for p in unpaid}), "unpaid": unpaid, ALONE: named, "rate_expected": rates}
    item = {"finding_id": "4" * 24, "signal": "CLAIM_DENIED_UNPAID", "category": "denial", "status": "open", "stale": 0,
            "patient_control_number": bill, "service_date": DAY, "line_key": None, "shortfall_cents": 25760, "carc": "50",
            "procedure_code": None, "evidence": json.dumps(evidence)}
    mine = {"work_state": "work_now", "rule": "patient_paid_co", "state_basis": "The payer's denial is on the practice"}
    if case == "state_sized_it":
        mine.update(size_cents=4321, size_by="second_payer_share")
    if recoded:
        mine["recoded_part"] = {"cents": 4000, "codes": ["11104"]}
    got = {credit["finding_id"]: {"work_state": "work_now", "rule": "credit_refund"}, item["finding_id"]: mine}
    once.listed_once([credit, item], got, today=TODAY)
    st = got[item["finding_id"]]
    if case == "credit_holds_all":
        assert st["work_state"] == "waiting" and st["listed_under"] == credit["finding_id"] and "size_cents" not in st, st
        return
    assert st["work_state"] == "work_now" and "listed_under" not in st, st
    if case == "credit_holds_none":
        assert "size_cents" not in st and st["state_basis"] == "The payer's denial is on the practice", st
    elif case == "state_sized_it":
        assert (st["size_cents"], st["size_by"]) == (4321, "second_payer_share"), st
        assert st["state_basis"] == "The payer's denial is on the practice", st
    else:
        assert (st["size_cents"], st["size_by"]) == (10000, "credit_part"), st
        assert st["recoded_part"] == {"cents": 4000, "codes": ["11104"], "in_size": True}, st
        assert st["state_basis"].startswith("Counted here for 11102 only ($100.00)."), st["state_basis"]
