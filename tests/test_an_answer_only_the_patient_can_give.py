"""
Refusals that wait for the patient: a question the plan sent them (227), the form for a dependent (32 with N375), and a visit the plan takes for an
injury another kind of insurance pays for (19 at work, 20 by somebody's liability, 21 in a car).

30 Dec 2026: an insurer had paid two visits, took the money back and refused them as a work injury, and another took back a visit because the member's
form for a dependent was missing. Both put the whole charge on the patient, so no list showed them. Where a list did show such an answer after a
takeback, its page said "ask why, then dispute the takeback", though the answer itself says who has to act: the patient.

Invented patients, claims and amounts only. Each case runs on the server's store and on the compact one.
"""
from __future__ import annotations

import pytest

from remitwatch import answer_steps, insights, story
from tests.review3.r3helpers import clm, sv
from tests.test_837_sends import send
from tests.test_expected_amounts import World, usual, who
from tests.test_fx_837 import clm837

PCN = "CB0000900C017"
TODAY = "2026-05-20"


@pytest.fixture(params=["file", "compact"])
def w(tmp_path, request):
    x = World(tmp_path, request.param)
    x.remit(usual("99214", "210.00", "130.00", 1), "20260301")
    yield x
    x.store.close()


def _visit(why: str, remark: str = "", *, status: str = "1", ctl: str = "PW1") -> list[str]:
    body = sv("99214", "210.00", "0.00", 1, f"CAS*{why}*210.00~", "20260310") + (f"LQ*HE*{remark}~" if remark else "")
    return [clm(PCN, status, "210.00", "0.00", body, who=who(900), payer_ctl=ctl, dos="20260310")]


def _paid_then_taken_back(w) -> list[str]:
    """Anthem pays the visit on Mar 20 and reverses that payment; the reversal, to stand beside its new answer."""
    w.remit([clm(PCN, "1", "210.00", "130.00", sv("99214", "210.00", "130.00", 1, "CAS*CO*45*80.00~", "20260310", allowed="130.00"), who=who(900), payer_ctl="PW0", dos="20260310")], "20260320")
    return [clm(PCN, "22", "-210.00", "-130.00", sv("99214", "-210.00", "-130.00", 1, "", "20260310"), who=who(900), payer_ctl="PW0", dos="20260310")]


def _page(w, today: str = TODAY) -> tuple[dict, dict]:
    w.run(today=today)
    rows = w.rows("patient_control_number=?", PCN)
    assert len(rows) == 1, [(r["signal"], r["state_rule"]) for r in rows]
    page = story.explain(w.store.conn, rows[0]["finding_id"], today=today)
    return rows[0], page.get("explain", page)


INJURIES = [("19", "for a work injury", "workers' compensation"), ("20", "for an injury somebody else answers for", "that person's or business's liability insurance"),
            ("21", "for a car accident", "the car's no-fault insurance")]


@pytest.mark.parametrize("group", ["PR", "OA"])
@pytest.mark.parametrize("carc,was,pays", INJURIES, ids=["at_work", "liability", "car"])
def test_a_visit_taken_for_an_injury_asks_the_patient_first(w, group, carc, was, pays):
    w.remit(_visit(f"{group}*{carc}", "N668" if carc == "19" else ""), "20260405")
    r, page = _page(w)
    n = page["next_step"]
    assert (r["signal"], r["work_state"], r["shortfall_cents"]) == ("DENIED_OTHER", "work_now", 13000)
    assert r["title"] == f"99214 refused: the payer says work or accident insurance pays ({carc})", r["title"]
    assert n["action"] == f"Ask the patient whether the visit of Mar 10, 2026 was {was}. Anthem / BCBS says {pays} pays for it ({group}-{carc})."
    no, yes, still, silent = n["steps"][:4]
    assert no.startswith("It was not: the patient has to tell Anthem / BCBS so") and "ask Anthem / BCBS to work the whole claim again" in no
    assert yes.startswith("It was: get that insurance's name") and ("their employer" in yes) == (carc == "19")
    assert still.startswith("Anthem / BCBS has the patient's answer and still refuses: dispute the denial with that answer")
    assert silent == "They do not answer: " + ("bill the patient, the remittance puts the amount on them (PR)." if group == "PR" else
                                               "bill them only where the remittance puts the amount on the patient.")
    assert n["who"] == "Front desk, then the biller" and not any("appeal" in x.lower() for x in [n["action"], *n["steps"]])
    assert (answer_steps.label(r), answer_steps.short_label(r)) == ("The payer says work or accident insurance pays", "Work or accident insurance")
    assert insights.what_happened(r) == "The payer says work or accident insurance pays"


def test_the_form_for_a_dependent_is_the_members_to_send(w):
    w.remit(_visit("PR*32", "N375"), "20260405")
    r, page = _page(w)
    n = page["next_step"]
    assert (r["work_state"], r["shortfall_cents"], answer_steps.short_label(r)) == ("work_now", 13000, "Waits for the patient")
    assert n["action"].startswith("Call the patient: Anthem / BCBS will not pay until the member who holds the policy has shown that the patient is an eligible dependent.")
    assert n["steps"][:2] == ["Ask Anthem / BCBS which form it needs and where it goes; the member who holds the policy fills it in.",
                              "When they have answered it, ask Anthem / BCBS to work the whole claim again (its portal or by phone)."]


def test_a_dependent_the_plan_does_not_cover_stays_the_patients(w):
    """With no form asked for, 'not an eligible dependent' is the plan's last word, and under PR the patient's to pay (the owner's decision of 7 Dec 2026
    on days without coverage): its item is done on the day it comes, with that answer as its proof (until 1 Jan 2027 there was none)."""
    w.remit(_visit("PR*32"), "20260405")
    w.run(today=TODAY)
    got = [(r["signal"], r["work_state"], r["state_rule"], r["shortfall_cents"]) for r in w.rows("patient_control_number=?", PCN)]
    assert got == [("DENIED_COVERAGE_DATES", "done", "patient_no_coverage", 21000)], got


@pytest.mark.parametrize("group", ["PR", "CO"])
@pytest.mark.parametrize("carc,remark,asks", [
    ("227", "N179", "Call the patient: Anthem / BCBS will not pay until they answer it"), ("19", "N668", "Ask the patient whether the visit was for a work injury."),
    ("32", "N375", "Call the patient: Anthem / BCBS will not pay until the member who holds the policy has shown"),
], ids=["a_question", "a_work_injury", "the_form_for_a_dependent"])
def test_after_a_takeback_too_the_patient_is_asked_and_nothing_is_disputed_first(w, group, carc, remark, asks):
    back = _paid_then_taken_back(w)
    w.remit(back + _visit(f"{group}*{carc}", remark), "20260405")
    r, page = _page(w)
    n = page["next_step"]
    assert (r["work_state"], r["shortfall_cents"]) == ("work_now", 13000)
    assert n["action"].startswith(asks), n["action"]
    assert n["action"].endswith(f"It paid 99214 $130.00 on Mar 20, 2026, took the payment back on Apr 5, 2026 and refused it ({group}-{carc}).")
    assert "Either way post the takeback in EMA, so the line shows open." in n["steps"]
    assert not any("dispute the takeback" in x for x in [n["action"], page["verdict"]["sentence"], *n["steps"]])
    assert page["verdict"]["sentence"].startswith("Paid, then taken back: Anthem / BCBS paid 99214 $130.00 on Mar 20, 2026")


def test_a_claim_sent_to_the_work_insurer_since_waits_for_it(w):
    """It was a work injury: the claim went to the employer's insurer, so that insurer is the one waited for."""
    w.remit(_visit("PR*19", "N668"), "20260405")
    send(w.store, w.tmp, [clm837("CB0000900C024", [("99214", 210.00, "20260310")], payer=("TESTCARE LIFE", "90211"), member="Z00000900",
                                 subscriber=("TEST", "PATIENT900", "19700101"))], "20260512")
    r, page = _page(w)
    assert (r["work_state"], r["state_rule"]) == ("waiting", "work_waiting"), (r["work_state"], r["state_rule"], r["state_basis"])
