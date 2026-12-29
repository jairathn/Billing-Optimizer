"""
A strapping code denied as not meeting the criteria of the category billed, beside a surgery the payer paid the same day
(the judge read of 11 Dec 2026). A compression wrap applied after a repair, on the same claim and day: the payer paid the
repair and denied the wrap CO-96 with N180. RemitWatch read CO-96 as a benefit the plan excludes and told the biller to
check benefits, send it to the right payer, bill the patient where allowed or let it go. It is the payer's coding rule for a
strap applied with a surgery, not a benefit question, and the practice's own liability (group CO): the work is the one a
procedure bundled into a same-day surgery takes, a dispute with the operative note showing a separate service, or a
corrected claim with XS (or 59) where the note shows a distinct site, and never a bill to the patient.

Now detection reads it so: a cast or strapping code (CPT 29000 to 29799) denied CO-96 with N180, on a claim whose same-day
surgery (a procedure with a global period) the payer paid, is a bundled procedure (PROCEDURE_BUNDLED, the id the line had
kept, evidence 'strap_with'): its kind is "Appeal on the coding rules", its step disputes it with the operative note, names
the corrected claim with XS (or 59) only where the note shows a distinct site, says not to bill the patient, and the
visit's other open items are worked with it. A wrap with no paid surgery that day, a CO-96 with another remark, and a code
that is no strap keep the benefits check, as before.

Every claim, patient, payer and amount here is invented (tests/review3/r3helpers, tests/test_expected_amounts). Each test
runs detection on the server's store file and on the compact in-memory store the serverless cycle builds.
"""
from __future__ import annotations

import json

import pytest

from remitwatch import insights, story
from remitwatch.detect import _fid
from tests.review3.r3helpers import clm, sv
from tests.test_expected_amounts import World, usual, who

KINDS = ["file", "compact"]
PLAN = {"payer": "UHC MEDICARE SOLUTIONS TEST", "payer_id": "UHCMS"}
DAY, DOS = "CB0000970C017", "20260302"
TODAY = "2026-05-01"


def _repair_day(w: World, *, code: str = "29581", remark: str = "N180", surgery: bool = True, surgery_paid: bool = True,
                visit: bool = True) -> None:
    """The plan's usual rates; one claim: an intermediate repair (10-day global) paid unless `surgery_paid` is False (left
    off with `surgery` False), `code` denied CO-96 with `remark`, and a visit billed with modifier 25 denied CO-16 with N823
    (a modifier to correct: another open item of the same visit), answered Apr 6."""
    w.remit(usual("12034", "500.00", "350.00", 100, dos="20260202") + usual(code, "120.00", "60.00", 200, dos="20260202")
            + usual("99213", "150.00", "95.00", 300, dos="20260202"), "20260216", **PLAN)
    lines = ""
    if surgery:
        lines += (sv("12034", "500.00", "350.00", 1, "CAS*CO*45*150.00~", DOS, allowed="350.00", mods="RT") if surgery_paid else
                  sv("12034", "500.00", "0.00", 1, "CAS*CO*197*500.00~", DOS, mods="RT"))
    lines += sv(code, "120.00", "0.00", 1, f"CAS*CO*96*120.00~{f'LQ*HE*{remark}~' if remark else ''}", DOS, mods="RT")
    if visit:
        lines += sv("99213", "150.00", "0.00", 1, "CAS*CO*16*150.00~LQ*HE*N823~", DOS, mods="25")
    w.remit([clm(DAY, "1", "770.00", "350.00" if surgery and surgery_paid else "0.00", lines, who=who(970), payer_ctl="UH970A",
                 dos=DOS)], "20260406", **PLAN)


def _item(w: World, code: str = "29581") -> dict:
    got = [r for r in w.rows("patient_control_number=? AND procedure_code=?", DAY, code) if r["category"] in ("denial", "bundling")]
    assert len(got) == 1, [(r["signal"], r["procedure_code"]) for r in w.rows("patient_control_number=?", DAY)]
    return got[0]


def _kind(f: dict) -> str:
    return insights.work_type(f["signal"], f["actionable"], f["carc"], f["state_rule"], f["late_kind"])


def _words(nxt: dict) -> str:
    return " ".join([nxt["action"]] + list(nxt["steps"]) + list(nxt["needs"]))


@pytest.mark.parametrize("kind", KINDS)
def test_a_strap_denied_beside_a_paid_surgery_is_a_coding_question_never_a_benefits_check(tmp_path, kind):
    """The judge's shape: the wrap is disputed with the operative note as a service separate from the repair, a corrected
    claim with XS (or 59) only where the note shows a distinct site, never billed to the patient, and worked together with
    the visit's other open item. The item keeps the id it had and its amount."""
    w = World(tmp_path, kind)
    _repair_day(w)
    w.run(today=TODAY)
    f = _item(w)
    ev = json.loads(f["evidence"])
    assert f["signal"] == "PROCEDURE_BUNDLED" and f["finding_id"] == _fid("DENIED_NONCOVERED", f["line_key"]), f["signal"]
    assert (f["category"], f["actionable"], f["carc"], ev["strap_with"]) == ("bundling", "appeal", "96", "12034"), ev
    assert _kind(f) == "rule"
    nxt = story.next_step(w.store.conn, f["finding_id"], today=TODAY)
    words = _words(nxt)
    assert nxt["route"] == "appeal", nxt["route"]
    assert nxt["action"].startswith("Have a coder read the operative note of Mar 2, 2026 first. It shows 29581 as a service separate from the "
                                    "same-day 12034 (its own site or problem): appeal to UHC Medicare Advantage."), nxt["action"]
    assert "not a benefit the plan excludes" in words and "Do not bill the patient" in words, words
    assert "XS (or 59) on 29581 only where the note shows a distinct site" in words, words
    assert "Also open on this visit: 99213" in words and "Work them together" in words, words
    assert "Check benefits" not in words and "bill the patient only where allowed" not in words, words
    assert any("the operative note" in n for n in nxt["needs"]), nxt["needs"]
    assert nxt["expected_cents"] == f["shortfall_cents"]
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("case", ["no_surgery", "surgery_denied", "benefit_remark", "no_remark", "not_a_strap"])
def test_without_a_paid_surgery_and_the_criteria_remark_it_stays_a_benefits_check(tmp_path, kind, case):
    """The real cases the rule leaves alone: a wrap with no surgery that day, or with the surgery denied too; a CO-96 with
    a benefits remark (N130) or none; and a code that is no strap (a skin tag removal): not covered, check benefits, as
    before."""
    w = World(tmp_path, kind)
    args = {"no_surgery": {"surgery": False}, "surgery_denied": {"surgery_paid": False}, "benefit_remark": {"remark": "N130"},
            "no_remark": {"remark": ""}, "not_a_strap": {"code": "11200"}}[case]
    _repair_day(w, **args)
    w.run(today=TODAY)
    f = _item(w, args.get("code", "29581"))
    assert f["signal"] == "DENIED_NONCOVERED" and "strap_with" not in json.loads(f["evidence"]), (case, f["signal"])
    nxt = story.next_step(w.store.conn, f["finding_id"], today=TODAY)
    assert nxt["action"].startswith("Check benefits"), nxt["action"]
    w.store.close()


def test_the_dashboards_copy_gives_the_same_dispute(tmp_path):
    """The serverless dashboard's copy keeps the item's evidence and its stored state: the same dispute."""
    from tests.test_story import dashboard_copy
    w = World(tmp_path, "file")
    _repair_day(w)
    w.run(today=TODAY)
    f = _item(w)
    server = story.next_step(w.store.conn, f["finding_id"], today=TODAY)
    copy = dashboard_copy(w.store, tmp_path)
    there = story.next_step(copy.conn, f["finding_id"], today=TODAY)
    assert (there["route"], there["action"]) == (server["route"], server["action"]), there["action"]
    # the copy's own step, not only its agreement with the server's: the coding dispute, never the benefits check
    assert there["route"] == "appeal" and there["action"].startswith("Have a coder read the operative note of Mar 2, 2026 first. It shows 29581 as a "
                                                                     "service separate from the same-day 12034"), there["action"]
    copy.close()
    w.store.close()


def test_the_packet_disputes_the_coding_rule_never_a_benefit(tmp_path):
    """The appeal packet names the denial as the plan's coding rule for a strap applied with a surgery it paid, not a
    benefit exclusion, and asks for the strap as a separate service, with the operative note."""
    from remitwatch import appeals
    w = World(tmp_path, "file")
    _repair_day(w)
    w.run(today=TODAY)
    f = _item(w)
    p = appeals.build_packet({"finding": dict(f, evidence=json.loads(f["evidence"])), "remit": {}, "claim": {}, "lines": []})
    assert p["subject"].startswith("Request for reconsideration: 29581 denied beside 12034"), p["subject"]
    assert "beside CPT 12034 on the same claim, which the plan paid" in p["letter"], p["letter"]
    assert "not a benefit the plan excludes" in p["letter"] and "Mohs" not in p["letter"], p["letter"]
    assert "Operative note for the date of service" in p["attachments"] and p["corrected_claim_instructions"] is None
    w.store.close()
