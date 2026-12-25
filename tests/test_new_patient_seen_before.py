"""
A new-patient visit (99202 to 99205) its payer lowered, billed for a patient the practice had seen within three years (the read
of the list against its raw rows, 24 Dec 2026): the higher new-patient level was never owed.

- Nothing is listed where the payer allowed at least what it pays for the established visit of the same work: the payment is
  right. The run counts the item it no longer raises, with its dollars.
- Where the established visit pays more than the payer allowed, only that difference is listed, and the step is a coder's check
  of the code, never an appeal for the new-patient level.
- With no visit or procedure of the patient in those three years on any bill, the item stays as it was: a lowered visit.

Every claim, member number, name, amount and date here is invented; each test runs on the server's store file and on the compact
in-memory store.
"""
from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import appeals, routes, stakes, story  # noqa: E402
from remitwatch.detect import _fid  # noqa: E402
from tests.test_expected_amounts import KINDS, World, ev, usual  # noqa: E402
from tests.test_followup import BEFORE, CLAIM, DAY, HUMANA, KY, OTHER, PLANS, TODAY, answer, sent  # noqa: E402
from tests.review3.r3helpers import sv  # noqa: E402

PRICE = {"99202": 80.0, "99203": 120.0, "99204": 180.0, "99205": 230.0, "99212": 60.0, "99213": 95.0, "99214": 140.0, "99215": 190.0,
         "17110": 110.0, "88305": 70.0, "14040": 750.0}
BIG = "99214"           # the established level of 99204's work


def usual_day(plan: str, *codes: str, prices: dict | None = None) -> list[str]:
    out = []
    for i, code in enumerate(codes):
        p = dict(PRICE, **(prices or {}))[code]
        out += usual(code, f"{PRICE[code] * 2:.2f}", f"{p:.2f}", 100 + 30 * i, payer_cfi=PLANS[plan][1])
    return out


def visit(billed: str, allowed: float, paid_as: str = "", co: str = "45", dos: str = DAY, mods: str = "") -> str:
    """One visit charged twice its billed level's price. `paid_as`: the code the payer answered it as (SVC06 holds the billed one)."""
    charge = PRICE[billed] * 2
    cut = charge - allowed
    cas = f"CAS*CO*{co}*{cut:.2f}~" if co == "45" else f"CAS*CO*45*{charge - PRICE[billed]:.2f}*1*{co}*{PRICE[billed] - allowed:.2f}~"
    s = sv(paid_as or billed, f"{charge:.2f}", f"{allowed * 0.8:.2f}", 1, cas + f"CAS*PR*2*{allowed * 0.2:.2f}~", dos, allowed=f"{allowed:.2f}",
           mods=mods)
    if paid_as:
        head, rest = s.split("~", 1)
        s = head + f"*HC:{billed}~" + rest
    return s


def paid(code: str, dos: str, mods: str = "") -> str:
    return visit(code, PRICE[code], dos=dos, mods=mods)


def world(tmp_path, kind: str, plan: str = "humana", prices: dict | None = None) -> World:
    w = World(tmp_path, kind)
    w.remit(usual_day(plan, "99203", "99204", "99205", "99213", "99214", "99215", prices=prices), "20260320", **PLANS[plan][0])
    return w


def items(w: World, claim: str = CLAIM) -> list[dict]:
    return w.rows("patient_control_number=? AND status='open'", claim)


def request(w: World, r: dict, nxt: dict) -> str | None:
    st = {"work_state": r["work_state"], "rule": r["state_rule"], "deadline": r["appeal_deadline"], "deadline_basis": r["deadline_basis"]}
    return routes.request_for(w.store.conn, dict(r, evidence=ev(r)), st, nxt, TODAY)[0]


def step(w: World, r: dict) -> tuple[str, dict]:
    nxt = story.explain(w.store.conn, r["finding_id"], today=TODAY)["next_step"]
    return " ".join([nxt["action"]] + list(nxt["steps"]) + list(nxt.get("needs") or [])), nxt


# the ways a payer lowers a visit: the code it answered, the reason, what it allowed, the signal the item had before
LOWERED = {"another new level": ("99203", "45", 120.0, "DOWNCODE_SVC06"), "an established level": ("99213", "45", 95.0, "CODE_CHANGED"),
           "level of care, code unchanged": ("", "186", 120.0, "DOWNCODE_LEVEL_REDUCED")}


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("how", list(LOWERED))
@pytest.mark.parametrize("before", ["a visit another payer answered", "a procedure", "a visit only sent"])
def test_the_new_patient_level_is_not_owed_for_a_patient_seen_before(tmp_path, kind, how, before):
    """99204 lowered; the patient had been seen two years before. The established visit of the same work (99214) pays more than was
    allowed: only that difference is listed, under the id the item had, for a coder to check the code; no letter argues 99204."""
    code, co, allowed, was = LOWERED[how]
    w = world(tmp_path, kind)
    then = "20240412"
    if before == "a visit another payer answered":
        w.remit([answer("medicare", OTHER, paid("99213", then), dos=then)], "20240430", **KY)
    elif before == "a procedure":
        w.remit([answer("humana", OTHER, paid("17110", then), dos=then)], "20240430", **HUMANA)
    else:
        sent(w, tmp_path, "humana", OTHER, ("17110", ""), dos=then)
    w.remit([answer("humana", CLAIM, visit("99204", allowed, code, co))], "20260421", **HUMANA)
    w.run(today=TODAY)
    (r,) = items(w)
    assert (r["signal"], r["category"], r["actionable"]) == ("CODE_CHANGED", "downcoding", "correct_and_resubmit"), (r["signal"], r["title"])
    assert (r["expected_cents"], r["shortfall_cents"]) == (14000, 14000 - round(allowed * 100)), r["title"]
    # the id it had before the rule: a person's work on it stays with it
    assert r["finding_id"] == _fid(stakes.code_change_id("99204", "99213") or was if was == "CODE_CHANGED" else was, r["line_key"]), was
    said, nxt = step(w, r)
    box = appeals.next_step(dict(r))
    for text in (said, box):
        assert "coder" in text and "Apr 12, 2024" in text and "99214" in text and "not owed" in text, text
        assert "appeal" not in text.lower(), text
    assert OTHER in said and ("as it was sent" in said) is (before == "a visit only sent"), said
    assert "corrected claim with 99214 in place of 99204" in said and request(w, r, nxt) == "corrected_claim", said
    packet = appeals.build_packet({"finding": dict(r, evidence=ev(r)), "remit": {}, "claim": {}, "lines": [], "adjustments": []})
    assert "change 99204 (a new patient) to 99214" in packet["corrected_claim_instructions"], packet["corrected_claim_instructions"]
    letter = packet["letter"]
    assert "99214" in letter and "99204 as billed" not in letter and "may not unilaterally recode" not in letter, letter
    w.store.close()


def as_level(w: World, tmp_path, how: str) -> None:
    """99204 answered at 99203's level with no word on the remittance of the code it was billed as: the claim file or the charge
    shows it, or the payer refused 99204 and paid a 99203 line beside it."""
    if how == "the claim file's level":
        sent(w, tmp_path, "humana", CLAIM, ("99204", ""))
    if how == "a lower line in its place":
        lines = (sv("99204", "360.00", "0.00", 1, "CAS*CO*150*360.00~", DAY),
                 sv("99203", "240.00", "96.00", 1, "CAS*CO*45*120.00~CAS*PR*2*24.00~", DAY, allowed="120.00"))
    else:
        lines = (sv("99203", "360.00", "96.00", 1, "CAS*CO*45*240.00~CAS*PR*2*24.00~", DAY, allowed="120.00"),)
    w.remit([answer("humana", CLAIM, *lines)], "20260421", **HUMANA)


AS_LEVEL = {"the claim file's level": "DOWNCODE_VS_BILLED", "the charge's level": "DOWNCODE_CHARGE", "a lower line in its place": "DOWNCODE_LINE_SWAP"}


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("how", list(AS_LEVEL))
@pytest.mark.parametrize("seen", [True, False], ids=["seen before", "new"])
def test_a_level_only_the_claim_or_the_charge_shows_is_read_the_same_way(tmp_path, kind, how, seen):
    """The remittance names 99203 alone, or refuses 99204 beside a paid 99203: seen before, only what 99214 pays above the $120.00
    allowed is listed, for a coder; a patient who is new keeps the lowered visit, its $60.00 and its appeal."""
    w = world(tmp_path, kind)
    if seen:
        w.remit([answer("humana", OTHER, paid("17110", "20240412"), dos="20240412")], "20240430", **HUMANA)
    as_level(w, tmp_path, how)
    w.run(today=TODAY)
    (r,) = items(w)
    assert r["finding_id"] == _fid(AS_LEVEL[how], r["line_key"]), r["signal"]
    said, nxt = step(w, r)
    if seen:
        assert (r["signal"], r["actionable"], r["expected_cents"], r["shortfall_cents"]) == ("CODE_CHANGED", "correct_and_resubmit", 14000, 2000), r["title"]
        assert "coder" in said and "99214 in place of 99204" in said and "not owed" in said, said
    else:
        assert (r["signal"], r["actionable"], r["expected_cents"], r["shortfall_cents"]) == (AS_LEVEL[how], "appeal", 18000, 6000), r["title"]
        assert "99214 in place of 99204" not in said and "not owed" not in said and "99204 as billed" in said, said
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_past_the_plans_limit_for_a_corrected_claim_the_code_goes_in_a_dispute(tmp_path, kind):
    """A year and more after the visit the plan takes no corrected claim and still takes a dispute: the step and the box say so, and
    never ask for the claim it would turn away."""
    late = "2027-05-20"
    w = world(tmp_path, kind)
    w.remit([answer("humana", OTHER, paid("17110", "20240412"), dos="20240412")], "20240430", **HUMANA)
    w.remit([answer("humana", CLAIM, visit("99204", 120.0, "99203"))], "20260421", **HUMANA)
    w.run(today=late)
    (r,) = items(w)
    assert (r["state_rule"], r["late_kind"]) == ("open_late", "appeal"), (r["state_rule"], r["state_basis"])
    nxt = story.explain(w.store.conn, r["finding_id"], today=late)["next_step"]
    said = " ".join([nxt["action"]] + list(nxt["steps"]))
    for text in (said, appeals.next_step(dict(r))):
        assert "99214" in text and "not owed" in text and "send Humana" not in text and "frequency 7" not in text, text
        assert "dispute the answer with the note" in text or "ask Humana Medicare Advantage to reprocess the visit as 99214" in text, text
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("how", list(LOWERED))
def test_nothing_is_owed_where_the_established_level_pays_no_more(tmp_path, kind, how):
    """The payer allows less for 99214 than it allowed on this visit: the lower payment is right, so no item is raised, and the run
    counts the one it no longer raises with its dollars."""
    code, co, allowed, _was = LOWERED[how]
    w = world(tmp_path, kind, prices={"99214": 90.0})
    w.remit([answer("humana", OTHER, paid("99213", "20250110"), dos="20250110")], "20250130", **HUMANA)
    w.remit([answer("humana", CLAIM, visit("99204", allowed, code, co))], "20260421", **HUMANA)
    w.run(today=TODAY)
    assert items(w) == [], [(r["signal"], r["title"]) for r in items(w)]
    counts = json.loads(w.store.conn.execute("SELECT value FROM meta WHERE key='ema:wiring'").fetchone()[0])["counts"]
    assert counts["new_patient_seen_before"] == 1 and counts["new_patient_seen_before_cents"] == 18000 - round(allowed * 100), counts
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("case", ["no other visit", "three years and a day before", "a biopsy read by the laboratory", "a nurse's visit",
                                  "another person of the family", "the same day"])
def test_a_patient_with_no_visit_in_three_years_keeps_the_lowered_visit(tmp_path, kind, case):
    """Nothing on file says the patient was seen: the lowered new-patient visit stays an appeal for the level billed."""
    w = world(tmp_path, kind)
    if case == "three years and a day before":
        old = "2023" + "0331"
        w.remit([answer("humana", OTHER, paid("99213", old), dos=old)], "2023" + "0420", **HUMANA)
    elif case == "a biopsy read by the laboratory":
        w.remit([answer("humana", OTHER, paid("88305", BEFORE), dos=BEFORE)], "20260410", **HUMANA)
    elif case == "a nurse's visit":
        w.remit([answer("humana", OTHER, paid("99212", BEFORE).replace("HC:99212", "HC:99211"), dos=BEFORE)], "20260410", **HUMANA)
    elif case == "another person of the family":
        w.remit([answer("humana", OTHER, paid("99213", BEFORE), dos=BEFORE, who=("PATIENT961", "OTHER"))], "20260410", **HUMANA)
    elif case == "the same day":
        w.remit([answer("humana", OTHER, paid("17110", DAY))], "20260422", **HUMANA)
    w.remit([answer("humana", CLAIM, visit("99204", 120.0, "99203"))], "20260421", **HUMANA)
    w.run(today=TODAY)
    (r,) = items(w)
    assert (r["signal"], r["actionable"], r["shortfall_cents"]) == ("DOWNCODE_SVC06", "appeal", 6000), r["title"]
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_an_established_visit_lowered_stays_an_appeal(tmp_path, kind):
    """99214 paid as 99213 for a patient seen before: nothing in the rule touches it."""
    w = world(tmp_path, kind)
    w.remit([answer("humana", OTHER, paid("99213", "20250110"), dos="20250110")], "20250130", **HUMANA)
    w.remit([answer("humana", CLAIM, visit("99214", 95.0, "99213"))], "20260421", **HUMANA)
    w.run(today=TODAY)
    (r,) = items(w)
    assert (r["signal"], r["actionable"], r["shortfall_cents"]) == ("DOWNCODE_SVC06", "appeal", 4500), r["title"]
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_visit_only_paid_low_says_nothing_of_the_code(tmp_path, kind):
    """99204 paid at another amount with no code changed and no reason naming its level: a payment question, not this rule's."""
    w = world(tmp_path, kind)
    w.remit([answer("humana", OTHER, paid("99213", "20250110"), dos="20250110")], "20250130", **HUMANA)
    w.remit([answer("humana", CLAIM, visit("99204", 131.0))], "20260421", **HUMANA)
    w.run(today=TODAY)
    (r,) = items(w)
    assert r["signal"] != "CODE_CHANGED" and "new patient" not in r["title"], (r["signal"], r["title"])
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_original_medicare_changes_the_code_by_a_reopening(tmp_path, kind):
    w = world(tmp_path, kind, "medicare")
    w.remit([answer("medicare", OTHER, paid("99213", "20250110"), dos="20250110")], "20250130", **KY)
    w.remit([answer("medicare", CLAIM, visit("99204", 120.0, "99203"))], "20260421", **KY)
    w.run(today=TODAY)
    (r,) = items(w)
    said, nxt = step(w, r)
    assert "reopening that changes 99204 to 99214" in said and "corrected claim" not in said, said
    assert request(w, r, nxt) == "medicare_reopening", nxt["route"]
    w.store.close()
