"""A claim the payer refused as a whole, sent back by a biller, and answered line by line: one service paid, another refused again.

The claim's item keeps the biller's work and shows the new answer. The service refused again also got a new item of its own, so its money was
on the list twice. It waits under the claim's item now, while a person works that one or once they decided about it. A service whose payment
Medicare approved and holds back (J1) is followed on its own item, and the claim's keeps the rest.

Every name, claim id, insurer's number and amount here is invented. Each test runs on both kinds of store."""
from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import actions, detect, once, states  # noqa: E402
from tests.review3.r3helpers import WHO, clm, sv  # noqa: E402
from tests.test_medicare_gives_money_back import (C, FULL, World, biopsy_alone, both_services, every_page_agrees, kind, names,  # noqa: E402,F401
                                                  number, usual)

BIOPSY = 8202                   # what the biopsy is worth by Medicare's own fee; the visit is worth 12000


def refused(tmp_path, kind) -> tuple[World, dict]:
    """The claim refused as a whole on April 1, and its item."""
    w = World(tmp_path, kind)
    usual(w)
    w.remit([both_services("4", "0.00", "0.00", 1)], "20260401", amount="0.00")
    w.run("r0", today="2026-04-20")
    item = w.one(f"patient_control_number = '{C}'")
    assert (item["signal"], item["shortfall_cents"]) == ("CLAIM_DENIED_UNPAID", 12000 + BIOPSY)
    return w, item


def says(w: World, item: dict, status: str, day: str) -> None:
    actions.apply_status(w.store.conn, item["finding_id"], status, "", actor="Biller One", at=f"{day}T15:00:00+00:00")
    w.store.conn.commit()


def answered(w: World, held: bool = False, visit: str = FULL, biopsy: str = "0.00") -> None:
    """May 1: the first answer is reversed and the claim answered line by line, its payment sent, or approved and held back."""
    paid = float(visit) + float(biopsy)
    w.remit([both_services("22", "0.00", "0.00", 1), both_services("1", visit, biopsy, 2)], "20260501", [("J1", names(1), paid)] if held else (),
            amount="0.00" if held else f"{paid:.2f}")


def on_the_list(w: World) -> list[tuple]:
    return sorted((f["signal"], f["procedure_code"], f["state_rule"], f["shortfall_cents"])
                  for f in w.rows(f"patient_control_number = '{C}' AND work_state = 'work_now'"))


@pytest.mark.parametrize("held", [False, True], ids=["paid_by_check", "approved_and_held_back"])
@pytest.mark.parametrize("mark", ["appealed", "in_progress"])
def test_a_service_refused_again_is_listed_once_while_the_claim_is_worked(tmp_path, kind, held, mark):  # noqa: F811
    w, claim = refused(tmp_path, kind)
    says(w, claim, mark, "2026-04-25")
    answered(w, held)
    for run, today in (("r1", "2026-05-10"), ("r2", "2026-05-11")):
        w.run(run, today=today)
        (signal, _code, _rule, cents), = on_the_list(w)
        assert (signal, cents) == ("CLAIM_DENIED_UNPAID", BIOPSY)
        again = w.one(f"patient_control_number = '{C}' AND procedure_code = '11102'")
        assert (again["work_state"], again["state_rule"]) == ("waiting", once.UNDER_RULE)
        assert claim["finding_id"] in again["state_basis"] and "a person is working" in again["state_basis"]
        now = w.one(f"patient_control_number = '{C}' AND signal = 'CLAIM_DENIED_UNPAID'")
        assert now["hint"].startswith(f"Denied again as a line on claim {C}")
        settled = json.loads(now["evidence"])
        assert (settled.get("settled_elsewhere"), settled.get("codes_paid_on_the_bill")) == (
            ({"99214": f"{detect.APPROVED_AGAIN} (claim {C})"}, None) if held else (None, ["99214"]))
        waits = w.rows(f"patient_control_number = '{C}' AND signal = 'TAKEBACK'")
        assert [(f["procedure_code"], f["work_state"], f["shortfall_cents"]) for f in waits] == ([("99214", "waiting", 12000)] if held else [])


def test_both_services_refused_again_wait_under_the_claim(tmp_path, kind):  # noqa: F811
    w, claim = refused(tmp_path, kind)
    says(w, claim, "appealed", "2026-04-25")
    answered(w, visit="0.00")
    w.run("r1", today="2026-05-10")
    assert on_the_list(w) == [("CLAIM_DENIED_UNPAID", None, "work_answered", 12000 + BIOPSY)]
    lines = w.rows(f"patient_control_number = '{C}' AND line_key IS NOT NULL")
    assert [(f["work_state"], f["state_rule"]) for f in lines] == [("waiting", once.UNDER_RULE)] * 2


def test_a_service_the_new_answer_does_not_name_stays_with_the_claim(tmp_path, kind):  # noqa: F811
    """The biopsy is refused again and nothing is said of the visit: the claim's item still asks for both, and the biopsy's waits under it."""
    w, claim = refused(tmp_path, kind)
    says(w, claim, "appealed", "2026-04-25")
    w.remit([both_services("22", "0.00", "0.00", 1), biopsy_alone("1", "0.00", 2)], "20260501", amount="0.00")
    w.run("r1", today="2026-05-10")
    assert on_the_list(w) == [("CLAIM_DENIED_UNPAID", None, "work_answered", 12000 + BIOPSY)]


def test_a_claim_nobody_works_leaves_the_service_to_its_own_item(tmp_path, kind):  # noqa: F811
    w, _claim = refused(tmp_path, kind)
    answered(w)
    w.run("r1", today="2026-05-10")
    (signal, code, _rule, cents), = on_the_list(w)
    assert (signal != "CLAIM_DENIED_UNPAID", code, cents) == (True, "11102", BIOPSY)


@pytest.mark.parametrize("given_up, listed", [("2026-05-08", 0), ("2026-04-28", 1)], ids=["after_the_new_answer", "before_it_came"])
def test_giving_the_claim_up_covers_only_the_answers_the_person_knew(tmp_path, kind, given_up, listed):  # noqa: F811
    """Lost on May 8, with the answer of May 1 in hand: the biopsy is part of that decision. Lost on April 28: the new refusal is new work."""
    w, claim = refused(tmp_path, kind)
    says(w, claim, "appealed", "2026-04-25")
    if listed:
        says(w, claim, "lost", given_up)
    answered(w)
    w.run("r1", today="2026-05-07")
    if not listed:
        says(w, claim, "lost", given_up)
        w.run("r2", today="2026-05-10")
    again = w.one(f"patient_control_number = '{C}' AND procedure_code = '11102'")
    assert (len(on_the_list(w)), again["work_state"]) == (listed, "work_now" if listed else "waiting")
    assert listed or "marked lost there" in again["state_basis"]


def test_everything_approved_leaves_the_claim_done_and_its_money_waiting(tmp_path, kind):  # noqa: F811
    w, claim = refused(tmp_path, kind)
    says(w, claim, "appealed", "2026-04-25")
    answered(w, held=True, biopsy="82.02")
    w.run("r1", today="2026-05-10")
    rows = w.rows(f"patient_control_number = '{C}'")
    assert {(f["signal"], f["work_state"], f["state_rule"]) for f in rows} == {
        ("CLAIM_DENIED_UNPAID", "done", "approved_on_its_own_item"), ("TAKEBACK", "waiting", "approved_no_payment_yet")}
    assert sum(f["shortfall_cents"] for f in rows if f["work_state"] == "waiting") == 12000 + BIOPSY


def with_an_add_on(status: str, paid: str, n: int) -> str:
    """The visit and a visit after surgery (99024), which nobody pays or pursues."""
    sign = "-" if status == "22" else ""
    cas = f"CAS*CO*45*{240 - float(paid):.2f}~" if float(paid) else f"CAS*CO*97*{sign}240.00~"
    return clm(C, status, f"{sign}241.00", f"{sign}{paid}", sv("99214", f"{sign}240.00", f"{sign}{paid}", cas=cas)
               + sv("99024", f"{sign}1.00", "0.00", cas=f"CAS*CO*97*{sign}1.00~"), who=WHO, payer_ctl=number(n))


def test_what_nobody_pursues_alone_does_not_keep_the_claim_on_the_list(tmp_path, kind):  # noqa: F811
    """The visit is approved and held back; all that is still refused is the visit after surgery. The claim's item is done, never dropped."""
    w = World(tmp_path, kind)
    usual(w)
    w.remit([with_an_add_on("4", "0.00", 1)], "20260401", amount="0.00")
    w.run("r0", today="2026-04-20")
    claim = w.one(f"patient_control_number = '{C}' AND signal = 'CLAIM_DENIED_UNPAID'")
    says(w, claim, "appealed", "2026-04-25")
    w.remit([with_an_add_on("22", "0.00", 1), with_an_add_on("1", FULL, 2)], "20260501", [("J1", names(1), 120.0)], amount="0.00")
    w.run("r1", today="2026-05-10")
    after = w.one(f"finding_id = '{claim['finding_id']}'")
    assert (after["work_state"], after["state_rule"], after["hint"].startswith("Kept by")) == ("done", "approved_on_its_own_item", False)


DAY = "2026-04-01"
MCR, OTHER_PAYER = "Medicare KY (CGS J15)", "Humana Medicare Advantage"
CLAIM = {"finding_id": "claim", "signal": "CLAIM_DENIED_UNPAID", "category": "denial", "status": "appealed", "line_key": None, "payer_group": MCR,
         "patient_control_number": C, "service_date": DAY, "payment_date": "2026-04-10", "evidence": json.dumps({"unpaid": [["11102", DAY]]})}
LINE = {"finding_id": "line", "signal": "PROCEDURE_BUNDLED", "category": "bundling", "status": "open", "line_key": "k", "payer_group": MCR,
        "patient_control_number": C, "service_date": DAY, "procedure_code": "11102", "payment_date": "2026-05-01", "evidence": "{}"}


@pytest.mark.parametrize("why, claim, line, waits", [
    ("the same service refused again", {}, {}, True),
    ("refused on a line by the same day's remittance", {}, {"payment_date": "2026-04-10"}, True),
    ("another insurer's refusal", {}, {"payer_group": OTHER_PAYER}, False),
    ("an answer before the claim's", {}, {"payment_date": "2026-04-05"}, False),
    ("another service", {}, {"procedure_code": "17000"}, False),
    ("another day", {}, {"service_date": "2026-04-02"}, False),
    ("another bill", {}, {"patient_control_number": "CB0000700C017"}, False),
    ("a refusal only EMA shows, left to the rules on EMA's lines", {}, {"signal": "EMA_DENIED", "category": "denial", "line_key": None}, False),
    ("a payment that is short, no refusal", {}, {"signal": "UNDERPAID_VS_OWN_RATE", "category": "underpayment"}, False),
    ("a claim nobody works", {"status": "open"}, {}, False),
    ("a claim's item of another kind", {"signal": "NO_ANSWER"}, {}, False),
    ("a claim the software closed", {"status": "resolved", "auto_note": "Paid"}, {}, False),
])
def test_which_refusals_wait_under_the_claim(why, claim, line, waits):
    rows = {"claim": {**CLAIM, **claim}, "line": {**LINE, **line}}
    put: dict[str, str] = {}
    listed = lambda fid: rows[fid]["status"] in once.OPEN_STATUSES      # noqa: E731
    once._newer_answer_once(rows, lambda fid: states._ev(rows[fid]), listed, lambda fid: rows[fid]["status"] == "open",
                            lambda fid, keep, why=None: put.update({fid: keep}), {})
    assert put == ({"line": "claim"} if waits else {}), why


@pytest.mark.parametrize("first, second, keeper", [
    ({"status": "lost", "payment_date": "2026-04-12"}, {}, "second"),       # one given up, one worked: the one worked, whichever is newer
    ({"payment_date": "2026-04-12"}, {}, "first"),                          # both worked: the newer answer's
    ({"status": "resolved", "auto_note": "Paid", "payment_date": "2026-04-12"}, {"status": "lost"}, "second"),     # closed by the software: no one's
])
def test_of_two_refused_claims_of_the_bill_the_one_worked_keeps_the_line(first, second, keeper):
    rows = {"first": {**CLAIM, **first}, "second": {**CLAIM, **second}, "line": dict(LINE)}
    put: dict[str, str] = {}
    once._newer_answer_once(rows, lambda fid: states._ev(rows[fid]), lambda fid: rows[fid]["status"] in once.OPEN_STATUSES,
                            lambda fid: rows[fid]["status"] == "open", lambda fid, keep, why=None: put.update({fid: keep}), {})
    assert put == {"line": keeper}


def test_a_claim_that_waits_under_another_item_keeps_no_line():
    rows = {"claim": dict(CLAIM), "line": dict(LINE)}
    put: dict[str, str] = {}
    once._newer_answer_once(rows, lambda fid: states._ev(rows[fid]), lambda fid: True, lambda fid: fid == "line",
                            lambda fid, keep, why=None: put.update({fid: keep}), {"claim": "a credit"})
    assert put == {}
