"""
EMA's posting of a payer's answer is that answer, also where it carries no check number.

The read of 29 Dec 2026: a visit was refused inside the day's surgery (CO-45 $88.91 and OA-97 $134.74 on the remittance), and EMA got both
reductions to the cent a week later, on a line with no check number. Its page said a person had written the visit off, and that the same
remittance still had to be posted first. A person's own write-off is one amount on a day of its own; all of an answer's reductions on one
day, to the cent, are the answer.

Invented patients, claims, checks and amounts only, on the file store and on the compact image.
"""
from __future__ import annotations

import pytest

from remitwatch import story
from tests import ema_fixtures as F
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_states import (D, _env, adj, charge, item, later, ledger, line_key, ln, load, pay, remit)  # noqa: F401

LINK, CODE, TODAY = F.link_no(1), "99214", "2026-05-03"
PLAN = dict(payer_group="Testcare Health Plan", payer_kind="commercial", payer_name="TESTCARE HEALTH PLAN")
POSTED = D(2026, 4, 6)


def _refused(store, *reasons) -> None:
    """The plan's refusal of a $200.00 visit on Mar 28, with these reductions."""
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-28", payer=PLAN["payer_name"], claims=[{"pcn": F.claim_id(1), "cfi": "12", "pccn": "PCN-A",
        "received": "2026-03-05", "lines": [ln(CODE, 200, 0, list(reasons), lcn="1")]}])
    item(store, signal="EM_BUNDLED_MOD25", category="bundling", carc="97", actionable="appeal", title="Visit refused inside a procedure",
         procedure_code=CODE, billed_code=CODE, charge_cents=20000, expected_cents=12000, shortfall_cents=12000, line_key=line_key(store, tk),
         claim_key=f"{tk}-0", transaction_key=tk, payment_date="2026-03-28", appeal_deadline="2026-09-24", **PLAN)


def _page(store, ledger) -> tuple[str, str, dict]:
    x = story.explain(store.conn, "F1", ledger=ledger, today=TODAY)
    x = x.get("explain") or x
    return x["verdict"]["sentence"], " ".join([x["next_step"]["action"], *x["next_step"]["steps"]]), x


BOTH = (("CO", "45", 80), ("OA", "97", 120))


def test_all_of_an_answers_reductions_on_one_day_are_the_answer_posted(store, ledger, tmp_path):  # noqa: F811
    _refused(store, *BOTH)
    load(store, ledger, tmp_path, [charge(LINK, cpt=CODE, amount=200), adj(LINK, "CO-45", 80, cpt=CODE, contractual=True, posted=POSTED),
                                   adj(LINK, "CO-97", 120, cpt=CODE, contractual=True, posted=POSTED), later()])
    verdict, steps, x = _page(store, ledger)
    assert "A person wrote this off" not in verdict and "no remittance posted" not in verdict, verdict
    assert "First post" not in steps and "mark_posted" not in x["next_step"]["buttons"], steps
    assert x["state"]["work_state"] == "work_now", x["state"]


OWN = {"the refused amount alone, on another day": [("CO-45", 80, D(2026, 3, 31)), ("CO-97", 120, POSTED)],
       "another amount": [("CO-45", 80, POSTED), ("CO-97", 110, POSTED)],
       "a reason the payer never gave": [("CO-45", 80, POSTED), ("CO-22", 120, POSTED)]}


@pytest.mark.parametrize("posted", list(OWN.values()), ids=list(OWN))
def test_a_write_off_of_a_persons_own_is_still_theirs(store, ledger, tmp_path, posted):  # noqa: F811
    _refused(store, *BOTH)
    load(store, ledger, tmp_path, [charge(LINK, cpt=CODE, amount=200),
                                   *(adj(LINK, r, a, cpt=CODE, contractual=True, posted=on) for r, a, on in posted), later()])
    f = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    from remitwatch import ema_checks as ec
    o = ec.line_outcomes(store.conn, [f], code_once=lambda _f: True, today=TODAY)["F1"]
    assert o["written_off_when"] == "later" and o["anchor_basis"] == "remit_plus_lag", o


def test_one_reduction_alone_says_nothing_of_who_made_it(store, ledger, tmp_path):  # noqa: F811
    """The whole charge refused under one reason, and the same amount under the same reason a week later: it may be the answer or a person's
    write-off of it, so it is read by its day as before."""
    _refused(store, ("CO", "97", 200))
    load(store, ledger, tmp_path, [charge(LINK, cpt=CODE, amount=200), adj(LINK, "CO-97", 200, cpt=CODE, contractual=True, posted=POSTED), later()])
    from remitwatch import ema_checks as ec
    f = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    assert ec.line_outcomes(store.conn, [f], code_once=lambda _f: True, today=TODAY)["F1"]["anchor_basis"] == "remit_plus_lag"


def test_the_answers_own_check_on_the_line_dates_it_as_before(store, ledger, tmp_path):  # noqa: F811
    _refused(store, *BOTH)
    load(store, ledger, tmp_path, [charge(LINK, cpt=CODE, amount=200), pay(LINK, F.check_no(1), 0, cpt=CODE, posted=D(2026, 3, 31)),
                                   adj(LINK, "CO-45", 80, cpt=CODE, contractual=True, posted=POSTED),
                                   adj(LINK, "CO-97", 120, cpt=CODE, contractual=True, posted=POSTED), later()])
    from remitwatch import ema_checks as ec
    f = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    o = ec.line_outcomes(store.conn, [f], code_once=lambda _f: True, today=TODAY)["F1"]
    assert (o["anchor"], o["anchor_basis"], o["written_off_when"]) == ("2026-03-31", "own_posting", "later"), o


@pytest.mark.parametrize("on,who,asked", [(D(2026, 4, 25), PLAN["payer_name"], False), (D(2026, 4, 1), PLAN["payer_name"], True),
                                          (D(2026, 4, 25), "Holloway Mutual", True)],
                         ids=["its newer answer", "days later: maybe an earlier one", "another payer's"])
def test_a_remittance_an_answer_followed_is_not_asked_to_be_posted_first(store, ledger, tmp_path, on, who, asked):  # noqa: F811
    """EMA never got the refusal of Mar 28, but it holds the same payer's answer of four weeks later: that one is the claim's now, and
    posting the older one first is work nobody needs (the read of 29 Dec 2026)."""
    _refused(store, *BOTH)
    load(store, ledger, tmp_path, [charge(LINK, cpt=CODE, amount=200), pay(LINK, "PAPER-9", 0, cpt=CODE, posted=on, payer=who), later()])
    _verdict, steps, x = _page(store, ledger)
    assert ("First post" in steps) == asked == ("mark_posted" in x["next_step"]["buttons"]), (steps, x["next_step"]["buttons"])
