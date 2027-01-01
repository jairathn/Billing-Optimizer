"""
A service an insurer allowed, less an amount it took off for a reason of its own (1 Jan 2027).

Anthem took 30 percent off a radiation code on every line of a course because the authorization came late (CO-210). Seven lines at one lower amount read as
a second price, so the owner was asked a contract question, and no biller was told of the penalty. The remittance says why each line was cut: each is a
refusal to answer, with its own step. An amount with no reason but price stays a question of price.

Invented patients, claims and amounts only. Each test runs on both kinds of store.
"""
from __future__ import annotations

import json

import pytest

from remitwatch import appeals, part_cut, story
from tests.test_plan_rates import claim, many
from tests.test_sizes_and_rates import World, sv

CODE, CHARGE, USUAL = "G6001", "200.00", "50.00"


@pytest.fixture(params=["file", "compact"])
def w(request, tmp_path):
    return World(tmp_path, request.param)


def cut(i, reason, off, *, group="CO", dos="20260505", allowed=None):
    """A line allowed below the insurer's usual $50.00, with what its remittance says of the difference."""
    allowed = allowed if allowed is not None else float(USUAL) - off
    price = float(CHARGE) - allowed - (off if reason else 0)
    cas = f"CAS*CO*45*{price:.2f}~" + (f"CAS*{group}*{reason}*{off:.2f}~" if reason else "")
    return claim(i, sv(CODE, CHARGE, f"{allowed:.2f}", f"{allowed:.2f}", "1", cas, dos), CHARGE, f"{allowed:.2f}", dos=dos)


def told(w, *claims, today="2026-07-01"):
    w.remit(many(1, 40, CODE, CHARGE, USUAL), "20260420")
    w.remit(list(claims), "20260601")
    w.run(today=today)
    return [r for r in w.rows("stale = 0") if r["procedure_code"] == CODE]


@pytest.mark.parametrize("lines", [1, 7])
@pytest.mark.parametrize("group, reason", [("CO", "210"), ("PI", "192"), ("OA", "16")])
def test_each_line_is_a_row_of_its_own_with_the_insurers_reason(w, lines, group, reason):
    got = told(w, *(cut(100 + k, reason, 15.0, group=group) for k in range(lines)))
    assert [(r["signal"], r["category"], r["work_state"], r["shortfall_cents"], r["carc"]) for r in got] == [
        ("UNDERPAID_VS_OWN_RATE", "underpayment", "work_now", 1500, reason)] * lines
    assert all(json.loads(r["evidence"])[part_cut.SAID_WHY] == {"group": group, "reason": reason, "cents": 1500} for r in got)


@pytest.mark.parametrize("reason, off, allowed", [(None, 15.0, None), ("172", 15.0, None), ("45", 15.0, None), ("210", 4.0, 35.0), ("97", 15.0, None)],
                         ids=["no reason", "a specialty's price", "a price", "a part of the difference", "bundled"])
def test_a_lower_amount_with_no_such_reason_is_read_as_before(w, reason, off, allowed):
    got = told(w, *(cut(100 + k, reason, off, allowed=allowed) for k in range(7)))
    assert got and not any(part_cut.SAID_WHY in (r["evidence"] or "") for r in got), got
    if reason != "97":
        assert {r["signal"] for r in got} == {"SECOND_RATE"}


def page(w, f, today="2026-07-01"):
    return story.explain(w.store.conn, f["finding_id"], today=today)


def test_the_page_and_the_letter_say_why_and_ask_for_that(w):
    (f,) = told(w, cut(100, "210", 15.0))
    p = page(w, f)
    step = p["next_step"]
    assert "$15.00 less. That is the amount it took off for a reason of its own, not as a price (CO-210, prior authorization not received in time)." in p["verdict"]["sentence"]
    assert step["action"] == ("Look up when the authorization for G6001 was asked for. In time: send Anthem / BCBS the proof and ask it to pay the $15.00 it took off "
                              "(CO-210, prior authorization not received in time). Late: let it go with that reason.")
    words = " ".join([step["action"], *step["steps"]])
    assert "fee schedule" not in words and "facility rate" not in words and step["route"] == "rate", words


def test_another_reasons_page_asks_what_it_wants(w):
    (f,) = told(w, cut(100, "16", 15.0, group="OA"))
    step = page(w, f)["next_step"]
    assert step["action"] == ("Ask Anthem / BCBS why it took $15.00 off G6001 (OA-16, claim lacks information or has billing error). Send what it asks for, and ask it to "
                              "pay the $15.00."), step["action"]


@pytest.mark.parametrize("reason, prompt", [("210", "[State the day the authorization was requested and its number, and attach the proof.]"),
                                            ("16", "[State here why this reason does not apply.]")])
def test_the_letter_names_the_reason_and_leaves_the_proof_to_a_person(w, reason, prompt):
    """The letter of a price request said that no reason on the remittance explains the lower amount."""
    (f,) = told(w, cut(100, reason, 15.0))
    letter = appeals.build_packet({"finding": dict(f, evidence=json.loads(f["evidence"])), "remit": {}, "claim": {}, "lines": []})["letter"]
    assert f"The remittance takes $15.00 off this line under reason code {reason}" in letter and prompt in letter and "No multiple-procedure" not in letter, letter
    assert "Please reverse that reduction and pay the difference" in letter and "fee schedule" not in letter and "contracted rate" not in letter, letter
