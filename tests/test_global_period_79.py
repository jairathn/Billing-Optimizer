"""
A procedure denied as inside another surgery's global period, billed without the modifier 79 that a paid line of the same
claim carries (the judge read of 11 Dec 2026). A graft and its site preparation done eight days after an earlier graft:
the graft billed with 79 (unrelated to the earlier surgery) was paid, and the site preparation, billed with no modifier,
was denied CO-97 with M144 (pre- and post-operative care is in the surgery's payment). RemitWatch called it a procedure
bundled into another one, argued that the codes are separately reportable under NCCI, cited the earlier surgery's own
payment of the same code as the payer paying it "with nothing different" (the very payment whose global period the line
fell into), and let a bulk appeal take it. The fix is the 79 left off one line: a corrected claim adding it, and for
Medicare Part B a reopening of a clerical error, within a year of the remittance.

Now detection gives such a line its own reading: CO-97 with M144 or N525 (the payer's words for another surgery's global
period), no 79 of its own, and a paid line of the same claim and day billed with 79. It is a modifier denial
(DENIED_MISSING_MODIFIER, the id the line had as a bundled procedure kept, evidence 'global_79'): its step adds 79 to the
line, naming the paid line that carries it, by a reopening for Medicare (a redetermination with the operative note if the
reopening is refused), by a corrected claim for other payers; its kind is "Fix and resubmit"; no bulk appeal takes it.
A global-period denial with no such line keeps its appeal, which argues modifier 79, never NCCI, and the payer's earlier
payment of the same code on a surgery day whose global period covers this date is never cited as evidence.

Every claim, patient, payer and amount here is invented (tests/review3/r3helpers, tests/test_expected_amounts). Each test
runs detection on the server's store file and on the compact in-memory store the serverless cycle builds.
"""
from __future__ import annotations

import json
import re

import pytest

from remitwatch import insights, story
from remitwatch.detect import _fid
from tests.review3.r3helpers import clm, sv
from tests.test_expected_amounts import World, usual, who

KINDS = ["file", "compact"]
MEDICARE = {"payer": "KY MEDICARE", "payer_id": "MCRKY"}
PLAN = {"payer": "UHC MEDICARE SOLUTIONS TEST", "payer_id": "UHCMS"}
FIRST, DAY = "CB0000950C017", "CB0000951C017"
FIRST_DOS, DOS = "20260302", "20260310"
TODAY = "2026-05-01"


def _graft_days(w: World, payer: dict = MEDICARE, *, graft_mods: str = "79", graft_paid: bool = True, line_mods: str = "",
                remark: str = "M144", graft_remark: str = "") -> None:
    """The payer's usual rates; a graft (90-day global) with its site preparation on Mar 2, both paid; then on Mar 10 the
    same patient's second graft billed with `graft_mods`, paid unless `graft_paid` is False (with `graft_remark` on it), and
    its site preparation billed with `line_mods`, denied CO-97 with `remark`, answered Apr 14."""
    w.remit(usual("15220", "800.00", "600.00", 100, dos="20260202") + usual("15002", "400.00", "300.00", 200, dos="20260202"),
            "20260216", **payer)
    first = (sv("15220", "800.00", "480.00", 1, "CAS*CO*45*200.00~CAS*PR*2*120.00~", FIRST_DOS, allowed="600.00")
             + sv("15002", "400.00", "240.00", 1, "CAS*CO*45*100.00~CAS*PR*2*60.00~", FIRST_DOS, allowed="300.00", mods="51"))
    w.remit([clm(FIRST, "1", "1200.00", "720.00", first, who=who(950), payer_ctl="MC950A", dos=FIRST_DOS)], "20260320", **payer)
    graft = (sv("15220", "800.00", "480.00", 1, "CAS*CO*45*200.00~CAS*PR*2*120.00~" + (f"LQ*HE*{graft_remark}~" if graft_remark else ""),
                DOS, allowed="600.00", mods=graft_mods)
             if graft_paid else sv("15220", "800.00", "0.00", 1, "CAS*CO*97*800.00~LQ*HE*M144~", DOS, mods=graft_mods))
    rmk = f"LQ*HE*{remark}~" if remark else ""
    prep = sv("15002", "400.00", "0.00", 1, f"CAS*CO*97*400.00~{rmk}", DOS, mods=line_mods)
    paid = "480.00" if graft_paid else "0.00"
    w.remit([clm(DAY, "1", "1200.00", paid, graft + prep, who=who(950), payer_ctl="MC951A", dos=DOS)], "20260414", **payer)


def _item(w: World) -> dict:
    got = [r for r in w.rows("patient_control_number=? AND procedure_code='15002'", DAY) if r["category"] in ("denial", "bundling")]
    assert len(got) == 1, [(r["signal"], r["procedure_code"]) for r in w.rows("patient_control_number=?", DAY)]
    return got[0]


def _kind(f: dict) -> str:
    return insights.work_type(f["signal"], f["actionable"], f["carc"], f["state_rule"], f["late_kind"])


def _words(nxt: dict) -> str:
    return " ".join([nxt["action"]] + list(nxt["steps"]) + list(nxt["needs"]))


@pytest.mark.parametrize("kind", KINDS)
def test_medicare_reopens_to_add_the_79_its_paid_twin_line_carries(tmp_path, kind):
    """The judge's shape at Medicare Part B: the step asks for a reopening (a clerical error) to add 79 to the site
    preparation, naming the graft billed with 79 on the same claim, which Medicare paid, and a redetermination with the
    operative note if the reopening is refused. No NCCI argument, no citing the earlier surgery's payment, no bulk appeal.
    The item keeps the id it had and its amount."""
    w = World(tmp_path, kind)
    _graft_days(w)
    w.run(today=TODAY)
    f = _item(w)
    ev = json.loads(f["evidence"])
    assert f["signal"] == "DENIED_MISSING_MODIFIER" and f["finding_id"] == _fid("PROCEDURE_BUNDLED", f["line_key"]), f["signal"]
    assert (f["actionable"], ev["global_79"]["code"]) == ("correct_and_resubmit", "15220"), ev
    # (due by the end of the appeal, which a reopening does not hold; the reopening's own year stays the payer's limit: 25 Dec 2026)
    assert (f["appeal_deadline"], f["legal_deadline"]) == ("2026-08-17", "2027-04-14"), (f["appeal_deadline"], f["deadline_basis"])
    assert _kind(f) == "fix"
    nxt = story.next_step(w.store.conn, f["finding_id"], today=TODAY)
    words = _words(nxt)
    assert nxt["route"] == "corrected" and not nxt["appeal_ok"], (nxt["route"], nxt["appeal_ok"])
    assert nxt["action"].startswith("Ask Medicare KY (CGS J15) for a reopening to add modifier 79 to 15002"), nxt["action"]
    assert "15220-79 on the same claim, which it paid" in nxt["action"], nxt["action"]
    assert any(s.startswith("If Medicare KY (CGS J15) refuses the reopening, file a redetermination by Aug 17, 2026 with the operative "
                            "note") for s in nxt["steps"]), nxt["steps"]
    assert "NCCI" not in words and "with nothing different" not in words and "Mar 2, 2026" not in words, words
    assert "build_packet" not in nxt["buttons"] and nxt["expected_cents"] == f["shortfall_cents"], nxt["buttons"]
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_another_payer_takes_a_corrected_claim_adding_the_79(tmp_path, kind):
    """The same shape at a Medicare Advantage plan: a corrected claim adding 79 to the line, naming the paid line that carries
    it; let it go if the note shows the line was part of the earlier surgery's own care."""
    w = World(tmp_path, kind)
    _graft_days(w, PLAN)
    w.run(today=TODAY)
    f = _item(w)
    assert f["signal"] == "DENIED_MISSING_MODIFIER" and json.loads(f["evidence"])["global_79"]["code"] == "15220"
    nxt = story.next_step(w.store.conn, f["finding_id"], today=TODAY)
    assert nxt["route"] == "corrected", nxt["route"]
    assert nxt["action"].startswith("Add modifier 79 to 15002, as 15220-79 on the same claim, which UHC Medicare Advantage paid"), nxt["action"]
    assert "frequency 7" in nxt["action"] and "part of that surgery's own care, let it go" in nxt["action"], nxt["action"]
    assert "NCCI" not in _words(nxt)
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("case", ["twin_without_79", "twin_denied", "no_global_remark", "line_has_79", "line_has_58", "line_has_78"])
def test_without_a_paid_twin_line_carrying_79_it_stays_a_bundled_procedure(tmp_path, kind, case):
    """The real cases the rule leaves alone: the same-claim graft billed without 79, a graft with 79 that was denied too, a
    CO-97 with no global-period remark (a same-day bundle question), a line that carries 79 itself, and a line billed 58 or
    78, which says itself how it relates to the earlier surgery (review 3 of 13 Dec 2026): a bundled procedure, as before."""
    w = World(tmp_path, kind)
    _graft_days(w, **{"twin_without_79": {"graft_mods": ""}, "twin_denied": {"graft_paid": False},
                      "no_global_remark": {"remark": ""}, "line_has_79": {"line_mods": "79"}, "line_has_58": {"line_mods": "58"},
                      "line_has_78": {"line_mods": "78"}}[case])
    w.run(today=TODAY)
    f = _item(w)
    assert f["signal"] == "PROCEDURE_BUNDLED" and "global_79" not in json.loads(f["evidence"]), (case, f["signal"])
    # whatever its argument, the earlier surgery's own payment of the code (Mar 2, inside whose global period this day
    # falls) is never cited as the payer paying it: that day is named only as the surgery whose period this is (surgery_days)
    words = _words(story.next_step(w.store.conn, f["finding_id"], today=TODAY))
    assert "with nothing different" not in words and not re.search(r"paid \S+ (?:for|on|of)[^.:;]*Mar 2, 2026", words), (case, words)
    assert words.count("Mar 2, 2026") == words.count("15220 of Mar 2, 2026"), (case, words)
    w.store.close()


def test_the_dashboards_copy_gives_the_same_reopening_step(tmp_path):
    """The serverless dashboard's copy keeps the item's evidence and its stored state: the same reopening step."""
    from tests.test_story import dashboard_copy
    w = World(tmp_path, "file")
    _graft_days(w)
    w.run(today=TODAY)
    f = _item(w)
    server = story.next_step(w.store.conn, f["finding_id"], today=TODAY)
    copy = dashboard_copy(w.store, tmp_path)
    there = story.next_step(copy.conn, f["finding_id"], today=TODAY)
    assert (there["route"], there["action"], there["steps"]) == (server["route"], server["action"], server["steps"]), there["action"]
    copy.close()
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("payer, how", [(MEDICARE, "file a redetermination with both notes by Aug 17, 2026"),
                                        (PLAN, "send a corrected claim with 79; only if it is refused, appeal with the operative note")])
def test_a_global_period_denial_with_no_twin_argues_79_and_never_cites_the_earlier_surgerys_payment(tmp_path, kind, payer, how):
    """With no paid line carrying 79, the item stays an appeal of a bundled procedure. M144, like N525, puts the line
    inside another surgery's global period: the argument is modifier 79, never NCCI, and the earlier surgery's payment of
    the same code (the day whose global period covers this one) is no evidence that the payer pays this line. The step names that
    surgery and leads with the change of the modifier; the appeal comes only where that is refused (the read of 24 Dec 2026)."""
    w = World(tmp_path, kind)
    _graft_days(w, payer, graft_mods="")
    w.run(today=TODAY)
    f = _item(w)
    assert f["signal"] == "PROCEDURE_BUNDLED", f["signal"]
    nxt = story.next_step(w.store.conn, f["finding_id"], today=TODAY)
    words = _words(nxt)
    assert nxt["route"] == "appeal", nxt["route"]
    if payer is MEDICARE:
        # the surgery whose period it is, by its code and day, and the modifier by what the two notes show (surgery_days)
        assert "Compare the note of Mar 10, 2026 with the note of the 15220 of Mar 2, 2026" in nxt["action"], nxt["action"]
        assert "adds 79 to 15002 if it had nothing to do with that surgery" in nxt["action"] and "CO-97 with M144" in nxt["action"], nxt["action"]
        assert words.count("Mar 2, 2026") == words.count("15220 of Mar 2, 2026"), words
    else:
        assert "CO-97 with M144 puts 15002 inside another surgery's global period" in nxt["action"], nxt["action"]
        assert "the right modifier is 79" in words and "appeal only if it is refused" in nxt["action"], nxt["action"]
        assert "the 15220 of Mar 2, 2026 (90-day follow-up period" in nxt["action"], nxt["action"]
    assert how in words and "NCCI" not in words and "with nothing different" not in words, words
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_payment_of_the_code_on_a_day_no_global_period_covers_is_still_cited(tmp_path, kind):
    """The real case the payer's earlier payment proves: the same code paid for the same patient on another date whose day
    held no surgery with a global period over this date (here 40 days before, the site preparation alone) is still named
    as the payer paying the code with nothing different."""
    w = World(tmp_path, kind)
    w.remit(usual("15002", "400.00", "300.00", 200, dos="20260202"), "20260216", **PLAN)
    alone = sv("15002", "400.00", "300.00", 1, "CAS*CO*45*100.00~", "20260129", allowed="300.00")
    w.remit([clm(FIRST, "1", "400.00", "300.00", alone, who=who(950), payer_ctl="UH950A", dos="20260129")], "20260210", **PLAN)
    prep = sv("15002", "400.00", "0.00", 1, "CAS*CO*97*400.00~", DOS)
    w.remit([clm(DAY, "1", "400.00", "0.00", prep, who=who(950), payer_ctl="UH951A", dos=DOS)], "20260414", **PLAN)
    w.run(today=TODAY)
    f = _item(w)
    assert f["signal"] == "PROCEDURE_BUNDLED", f["signal"]
    nxt = story.next_step(w.store.conn, f["finding_id"], today=TODAY)
    assert "paid 15002 for this patient on 1 other date (Jan 29, 2026) with nothing different" in _words(nxt), _words(nxt)
    w.store.close()


@pytest.mark.parametrize("payer, words", [(MEDICARE, "Add modifier 79 to 15002, as 15220-79 on the same claim, which Medicare paid. Medicare "
                                                     "Part B does not take corrected claims"),
                                          (PLAN, "Add modifier 79 to 15002 (unrelated to the earlier surgery whose global period the line "
                                                 "fell in, as 15220-79 on the same claim, which the plan paid) and submit a corrected claim")])
def test_the_packets_correction_adds_the_79(tmp_path, payer, words):
    """The packet's correction instructions say what to add and why: a reopening for Medicare, a corrected claim for
    another payer."""
    from remitwatch import appeals
    w = World(tmp_path, "file")
    _graft_days(w, payer)
    w.run(today=TODAY)
    f = _item(w)
    p = appeals.build_packet({"finding": dict(f, evidence=json.loads(f["evidence"])), "remit": {}, "claim": {}, "lines": []})
    assert words in (p["corrected_claim_instructions"] or ""), p["corrected_claim_instructions"]
    # the item box's and the export's "What to do": Medicare's reopening, or the corrected claim adding 79
    for row in (dict(f, evidence=json.loads(f["evidence"])), f):          # parsed, or as the store row keeps it (the export)
        todo = appeals.next_step(row)
        assert todo == (appeals.MEDICARE_NEXT["reopening"] if payer is MEDICARE else appeals.GLOBAL_79_NEXT), todo
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("payer", [MEDICARE, PLAN], ids=["medicare", "plan"])
@pytest.mark.parametrize("today", [TODAY, "2026-07-15"], ids=["inside", "past_the_limit"])
def test_the_79_a_paid_line_carries_is_not_the_only_modifier_the_step_names(tmp_path, kind, payer, today):
    """The line lacking the 79 its paid twin carries may have been a re-excision of the earlier surgery's own site for
    margins, or staged at it: 58 is its modifier then, and a return to the operating or procedure room for a complication of
    that surgery takes 78 where the payer pays that. The step (Medicare's reopening, the plan's corrected claim, the dispute
    past the plan's corrected-claim limit) and the item box's "What to do" name them beside 79."""
    from remitwatch import appeals
    w = World(tmp_path, kind)
    _graft_days(w, payer)
    w.run(today=today)
    f = _item(w)
    assert f["signal"] == "DENIED_MISSING_MODIFIER", f["signal"]
    nxt = story.next_step(w.store.conn, f["finding_id"], today=today)
    words = _words(nxt)
    staged, wider = "staged or planned at", "more extensive than it (a wider re-excision for margins)"
    ret = "78 for a return to the operating or procedure room for a complication of"
    assert "modifier 79" in words and "58" in words and staged in words and wider in words and ret in words, words
    box = appeals.next_step(f)
    if payer is PLAN:           # Medicare's box is its reopening route's (MEDICARE_NEXT), whatever the line
        assert "58" in box and staged in box and ret in box, box
    w.store.close()


LATE = "2026-07-15"           # past the plan's corrected-claim limit (Jun 8, 2026), inside its 12 months to dispute (Apr 14, 2027)


@pytest.mark.parametrize("kind", KINDS)
def test_past_the_corrected_claim_limit_the_dispute_asks_for_the_79_never_the_line_as_billed(tmp_path, kind):
    """At a plan whose window to dispute outlasts its corrected-claim limit, once that limit passed the line lacking the 79
    is disputed: the dispute asks the plan to reprocess the line with 79 added, as the paid line carries it, with the
    operative note. Never "as billed": as billed, without 79, is what the plan denied."""
    w = World(tmp_path, kind)
    _graft_days(w, PLAN)
    w.run(today=LATE)
    f = _item(w)
    assert (f["signal"], f["state_rule"], f["late_kind"]) == ("DENIED_MISSING_MODIFIER", "open_late", "appeal"), f["state_basis"]
    nxt = story.next_step(w.store.conn, f["finding_id"], today=LATE)
    words = _words(nxt)
    assert nxt["route"] == "appeal", nxt["route"]
    assert nxt["action"].startswith("Do not send a corrected claim: UHC Medicare Advantage's limit for one passed on Jun 8, 2026"), nxt["action"]
    assert ("Dispute it with UHC Medicare Advantage: ask UHC Medicare Advantage to reprocess 15002 with modifier 79 added, as "
            "15220-79 on the same claim, which it paid") in nxt["action"], nxt["action"]
    assert "as billed" not in words and "the modifier the remark names" not in words, words
    assert "part of that surgery's own care" in words and "let it go" in words, words
    assert nxt["needs"] == ["the operative note showing 15002 was unrelated to the earlier surgery"], nxt["needs"]
    assert nxt["expected_cents"] == f["shortfall_cents"]
    w.store.close()


def test_past_the_corrected_claim_limit_the_packet_and_the_drawers_step_ask_for_the_79(tmp_path):
    """The dispute's packet asks for the line with 79 and names the paid line that carries it; it never says the claim was
    billed correctly. The drawer's and the export's "What to do" say the same."""
    from remitwatch import appeals
    w = World(tmp_path, "file")
    _graft_days(w, PLAN)
    w.run(today=LATE)
    f = dict(_item(w))
    f["evidence"] = json.loads(f["evidence"])
    p = appeals.build_packet({"finding": f, "remit": {}, "claim": {}, "lines": []})
    assert p["corrected_claim_instructions"] is None, p["corrected_claim_instructions"]
    assert "billed correctly" not in p["letter"] and "reprocessed as billed" not in p["letter"], p["letter"]
    assert "CPT 15220-79 on the same claim" in p["letter"] and "reprocess CPT 15002 with modifier 79" in p["letter"], p["letter"]
    # (the plan's corrected-claim limit is not confirmed for this practice, and the words say so)
    assert appeals.next_step(f) == appeals.LATE_79_NEXT + " " + appeals.UNCONFIRMED_LIMIT_NEXT, appeals.next_step(f)
    w.store.close()


def test_the_dashboards_copy_gives_the_same_dispute_for_the_79(tmp_path):
    """The serverless dashboard's copy keeps the item's evidence and its stored state: the same dispute asking for the 79."""
    from tests.test_story import dashboard_copy
    w = World(tmp_path, "file")
    _graft_days(w, PLAN)
    w.run(today=LATE)
    f = _item(w)
    server = story.next_step(w.store.conn, f["finding_id"], today=LATE)
    copy = dashboard_copy(w.store, tmp_path)
    there = story.next_step(copy.conn, f["finding_id"], today=LATE)
    assert (there["route"], there["action"]) == (server["route"], server["action"]), there["action"]
    assert "reprocess 15002 with modifier 79 added" in there["action"] and "as billed" not in there["action"], there["action"]
    copy.close()
    w.store.close()


SAME_DAY = "CB0000955C017"


def _same_day_bundle(w: World, remark: str) -> None:
    """The plan's usual rates; one claim and no earlier surgery on file: a Mohs stage paid, and a shave removal billed with
    59 denied CO-97 with `remark`, answered Apr 14."""
    w.remit(usual("17313", "700.00", "520.00", 100, dos="20260202") + usual("11305", "180.00", "90.00", 200, dos="20260202"),
            "20260216", **PLAN)
    lines = (sv("17313", "700.00", "520.00", 1, "CAS*CO*45*180.00~", DOS, allowed="520.00")
             + sv("11305", "180.00", "0.00", 1, f"CAS*CO*97*180.00~LQ*HE*{remark}~", DOS, mods="59"))
    w.remit([clm(SAME_DAY, "1", "880.00", "520.00", lines, who=who(955), payer_ctl="UH955A", dos=DOS)], "20260414", **PLAN)


def _bundle_step(w: World) -> dict:
    got = [r for r in w.rows("patient_control_number=? AND procedure_code='11305'", SAME_DAY) if r["category"] in ("denial", "bundling")]
    assert len(got) == 1 and got[0]["signal"] == "PROCEDURE_BUNDLED", [(r["signal"], r["procedure_code"]) for r in got]
    return story.next_step(w.store.conn, got[0]["finding_id"], today=TODAY)


@pytest.mark.parametrize("kind", KINDS)
def test_a_same_day_bundle_denied_with_m144_and_no_earlier_surgery_is_a_separate_lesion_question(tmp_path, kind):
    """M144 says the line was counted as a surgery's own pre- or post-operative care. A payer also uses it for a procedure
    bundled into a surgery of the same day. With no earlier surgery on file whose global period covers the date, modifier 79
    (an unrelated procedure in an earlier surgery's postoperative period) is no argument: the appeal is the separate
    lesion or site, as before, and the step says 79 is right only if such an earlier surgery exists."""
    w = World(tmp_path, kind)
    _same_day_bundle(w, "M144")
    w.run(today=TODAY)
    nxt = _bundle_step(w)
    words = _words(nxt)
    assert nxt["route"] == "appeal", nxt["route"]
    assert nxt["action"].startswith("Have a coder read the procedure note of Mar 10, 2026 first. It shows a distinct lesion, site or session for "
                                    "11305: appeal to UHC Medicare Advantage."), nxt["action"]
    assert "the right modifier is 79 (not 59 or XS)" not in words and "inside another surgery's global period" not in words, words
    assert "no earlier surgery on file whose global period covers this date" in words and "79 instead" in words, words
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_same_day_bundle_denied_with_n525_keeps_the_79_argument(tmp_path, kind):
    """N525 names the global period of another service itself: the argument stays modifier 79, as before, whether or not the
    earlier surgery is on file."""
    w = World(tmp_path, kind)
    _same_day_bundle(w, "N525")
    w.run(today=TODAY)
    words = _words(_bundle_step(w))
    assert "CO-97 with N525 puts 11305 inside another surgery's global period" in words and "the right modifier is 79" in words, words
    w.store.close()


def test_the_dashboards_copy_argues_79_for_m144_inside_an_earlier_surgerys_global_period(tmp_path):
    """The earlier surgery is on a bill of its own with no item, so the serverless dashboard's copy, which holds only the
    claims of the bills with items, does not have it: detection keeps it in the item's evidence ('global_of'), and the copy
    argues modifier 79 as the server does."""
    from tests.test_story import dashboard_copy
    w = World(tmp_path, "file")
    _graft_days(w, PLAN, graft_mods="")
    w.run(today=TODAY)
    f = _item(w)
    assert json.loads(f["evidence"])["global_of"] == {"code": "15220", "date": "2026-03-02", "global_days": 90}, f["evidence"]
    server = story.next_step(w.store.conn, f["finding_id"], today=TODAY)
    copy = dashboard_copy(w.store, tmp_path)
    assert not copy.conn.execute("SELECT 1 FROM claims WHERE patient_control_number=?", (FIRST,)).fetchall()
    there = story.next_step(copy.conn, f["finding_id"], today=TODAY)
    assert there["action"] == server["action"], there["action"]
    assert "CO-97 with M144 puts 15002 inside another surgery's global period" in there["action"], there["action"]
    copy.close()
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_the_medicare_reopening_names_where_the_20_percent_goes_once_paid(tmp_path, kind):
    """Once Medicare reopens the line and pays its 80 percent, the 20 percent coinsurance is the secondary payer's, where the
    patient has one, else the patient's: the reopening's steps say so, as the judge's step did. Nothing else changes: the
    route, the amount and the reopening itself."""
    w = World(tmp_path, kind)
    _graft_days(w)
    w.run(today=TODAY)
    f = _item(w)
    nxt = story.next_step(w.store.conn, f["finding_id"], today=TODAY)
    assert nxt["route"] == "corrected" and nxt["expected_cents"] == f["shortfall_cents"], nxt["route"]
    assert any(s.startswith("Once Medicare KY (CGS J15) pays it, bill its 20 percent coinsurance to the patient's secondary payer, if "
                            "the patient has one, or to the patient") for s in nxt["steps"]), nxt["steps"]
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("qmb", ["N781", "N782", "N783"])
def test_a_qualified_medicare_beneficiarys_20_percent_is_never_billed_to_the_patient(tmp_path, kind, qmb):
    """Medicare's remittance marks a Qualified Medicare Beneficiary on the claim's paid line (N781, N782 or N783: no
    deductible, coinsurance or copayment may be collected from the patient). With no crossover and no secondary payer known,
    the reopening's step never says to bill the 20 percent to the patient: it goes to Medicaid, never to the patient. The
    route, the amount and the reopening do not change, and the dashboard's copy says the same."""
    from tests.test_story import dashboard_copy
    w = World(tmp_path, kind)
    _graft_days(w, graft_remark=qmb)
    w.run(today=TODAY)
    f = _item(w)
    nxt = story.next_step(w.store.conn, f["finding_id"], today=TODAY)
    assert nxt["route"] == "corrected" and nxt["expected_cents"] == f["shortfall_cents"], nxt["route"]
    assert nxt["action"].startswith("Ask Medicare KY (CGS J15) for a reopening to add modifier 79 to 15002"), nxt["action"]
    words = _words(nxt)
    assert "or to the patient" not in words, nxt["steps"]
    assert any(s.startswith("Once Medicare KY (CGS J15) pays it, never bill its 20 percent coinsurance to the patient: Medicare's "
                            f"remittance marks the patient as a Qualified Medicare Beneficiary ({qmb})") and "Medicaid" in s
               for s in nxt["steps"]), nxt["steps"]
    if kind == "file":
        copy = dashboard_copy(w.store, tmp_path)
        there = story.next_step(copy.conn, f["finding_id"], today=TODAY)
        assert there["steps"] == nxt["steps"], there["steps"]
        copy.close()
    w.store.close()


# ------------------------------------------------------------- the letter, the note review and "What to do" argue the same
def _packet(f: dict) -> dict:
    from remitwatch import appeals
    return appeals.build_packet({"finding": dict(f, evidence=json.loads(f["evidence"])), "remit": {}, "claim": {}, "lines": []})


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("payer, remark", [(PLAN, "M144"), (PLAN, "N525"), (MEDICARE, "M144")])
def test_the_letter_of_a_global_period_denial_argues_79_never_ncci(tmp_path, kind, payer, remark):
    """A global-period denial with no paid line carrying 79 stays an appeal, and its packet is what "Fax it to the payer" and
    the bulk appeal send. The letter argues what the step argues: the line was unrelated to the earlier surgery whose global
    period covers the date (named where detection found it), so it takes modifier 79, with the operative note. Never that
    no NCCI edit bundles the codes, never a separate lesion, site or session, and the NCCI table is not enclosed. The note
    review is asked the same question, and the item box's and the export's "What to do" say the same."""
    from remitwatch import appeals, notes
    w = World(tmp_path, kind)
    _graft_days(w, payer, graft_mods="", remark=remark)
    w.run(today=TODAY)
    f = _item(w)
    assert (f["signal"], f["actionable"], f["work_state"], f["appeal_block"]) == ("PROCEDURE_BUNDLED", "appeal", "work_now", None)
    p = _packet(f)
    letter = p["letter"]
    word = "redetermination" if payer is MEDICARE else "reconsideration"
    assert p["subject"] == f"Request for {word}: 15002 denied inside another surgery's global period (97 {remark})", p["subject"]
    assert "NCCI" not in letter and "National Correct Coding Initiative" not in letter and "separately reportable" not in letter, letter
    assert "separate lesion" not in letter and not any("NCCI" in a for a in p["attachments"]), (letter, p["attachments"])
    assert "CPT 15002 was unrelated to that surgery" in letter, letter
    assert "Modifier 79, an unrelated procedure by the same physician during the postoperative period, applies to it" in letter, letter
    assert "We ask that CPT 15002 be reprocessed with modifier 79 and paid." in letter, letter
    assert "CPT 15220 on 2026-03-02, whose 90-day global period covers the date of service" in letter, letter     # (N525 too: followup)
    assert "Operative note for the date of service, signed" in p["attachments"], p["attachments"]
    issue = notes.dispute_context({"finding": dict(f, evidence=json.loads(f["evidence"])), "lines": []})["issue"]
    assert "separate lesion" not in issue and "unrelated to that surgery (modifier 79)" in issue, issue
    for row in (dict(f, evidence=json.loads(f["evidence"])), f):          # parsed, or as the store row keeps it (the export)
        said = appeals.next_step(row)
        if payer is MEDICARE:
            # as the step has it (surgery_days): the two notes decide between 79 and 58, asked for as a reopening
            assert said.startswith("Compare the two notes, then ask Medicare KY (CGS J15) for a reopening by ") and "adds 79 to 15002" in said, said
            assert "NCCI" not in said and "59" not in said, said
        else:
            assert said == appeals.GLOBAL_PERIOD_NEXT, said
    w.store.close()


@pytest.mark.parametrize("mods, asks", [("79", "We ask that CPT 15002-79 be reprocessed as billed and paid."),
                                        ("59", "We ask that CPT 15002 be reprocessed with modifier 79 in place of 59 and paid.")])
def test_the_global_period_letter_reads_the_lines_own_modifier(tmp_path, mods, asks):
    """A line billed with 79 already is asked for as billed, never with 79 added; one billed with 59 is asked for with 79 in
    place of it: 59 says a distinct procedure of the same day, not one in an earlier surgery's postoperative period."""
    from remitwatch import appeals
    w = World(tmp_path, "file")
    _graft_days(w, PLAN, graft_mods="", line_mods=mods)
    w.run(today=TODAY)
    f = _item(w)
    assert f["signal"] == "PROCEDURE_BUNDLED", f["signal"]
    letter = _packet(f)["letter"]
    assert asks in letter and "NCCI" not in letter, letter
    assert ("It was billed with modifier 79" in letter) == (mods == "79"), letter
    assert appeals.next_step(f) == (appeals.GLOBAL_PERIOD_HAS_79_NEXT if mods == "79" else appeals.GLOBAL_PERIOD_NEXT), appeals.next_step(f)
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_same_day_bundles_letter_keeps_the_separate_lesion_argument(tmp_path, kind):
    """The real case the rule leaves alone: M144 with no earlier surgery on file is a bundle of the same day, and its letter,
    its note review and its "What to do" keep the separate lesion or site argument."""
    from remitwatch import appeals, notes
    w = World(tmp_path, kind)
    _same_day_bundle(w, "M144")
    w.run(today=TODAY)
    (f,) = [r for r in w.rows("patient_control_number=? AND procedure_code='11305'", SAME_DAY) if r["category"] in ("denial", "bundling")]
    assert f["signal"] == "PROCEDURE_BUNDLED" and "global_of" not in json.loads(f["evidence"]), f["evidence"]
    p = _packet(f)
    assert "separate lesion, separate site, or separate session" in p["letter"] and "modifier 79" not in p["letter"], p["letter"]
    assert "global period" not in p["subject"], p["subject"]
    issue = notes.dispute_context({"finding": dict(f, evidence=json.loads(f["evidence"])), "lines": []})["issue"]
    assert "a separate lesion, site or session" in issue and "modifier 79" not in issue, issue
    assert appeals.next_step(f) is None
    w.store.close()


@pytest.mark.parametrize("host", ["server", "serverless"])
def test_each_hosts_letter_and_export_argue_79_for_a_global_period_denial(host, tmp_path, monkeypatch):
    """Through the site, on the server's store and on the serverless dashboard's copy (which lacks the earlier surgery's
    bill): the item's letter names the earlier surgery and asks for 79, and the Worklist export's "What to do" says the same."""
    import csv
    import io

    from tests.test_dispute_after_corrected_limit import _page_line, _send_site
    w = World(tmp_path, "file" if host == "server" else "compact")
    _graft_days(w, PLAN, graft_mods="")
    w.run(today=TODAY)
    fid = _item(w)["finding_id"]
    c = _send_site(w, host, tmp_path, monkeypatch, TODAY)
    p = c.get(f"/api/appeal/{fid}").json()
    assert "NCCI" not in p["letter"] and "CPT 15220 on 2026-03-02, whose 90-day global period" in p["letter"], p["letter"]
    assert "We ask that CPT 15002 be reprocessed with modifier 79 and paid." in p["letter"], p["letter"]
    table = list(csv.DictReader(io.StringIO(c.get("/api/findings.csv?view=worklist").text)))
    (row,) = [r for r in table if r["Code"] == "15002"]
    said = row["What to do"]
    assert said == _page_line(c, fid) and "a corrected claim that adds modifier 79 to 15002, and appeal only if it is refused" in said, said
    # only where it had nothing to do with that surgery; 58 or 78 where it had, and nothing where it was that surgery's own care
    assert "When it was unrelated to that surgery, the right modifier is 79 (not 59 or XS)" in said and "the modifier is 58 instead, or 78" in said, said
    assert said.endswith("If it was part of that surgery's own care, let it go."), said


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("payer, graft", [(PLAN, ""), (PLAN, "79"), (MEDICARE, "")])
def test_a_line_billed_with_79_is_never_told_to_add_79(tmp_path, kind, payer, graft):
    """A procedure already billed with 79 and denied inside an earlier surgery's global period: its appeal shows with the
    operative note that it was unrelated to that surgery, as billed. It is never told that the right modifier is 79 or to
    send a corrected claim adding it; a corrected claim (a reopening for Medicare) can change only the diagnosis pointed to
    it. Whether or not a paid line of the same claim also carries 79."""
    w = World(tmp_path, kind)
    _graft_days(w, payer, graft_mods=graft, line_mods="79")
    w.run(today=TODAY)
    f = _item(w)
    assert f["signal"] == "PROCEDURE_BUNDLED", f["signal"]
    nxt = story.next_step(w.store.conn, f["finding_id"], today=TODAY)
    words = _words(nxt)
    assert nxt["route"] == "appeal" and nxt["expected_cents"] == f["shortfall_cents"], nxt["route"]
    assert "15002 was billed with modifier 79, yet CO-97 with M144 puts it inside another surgery's global period" in nxt["action"], nxt["action"]
    assert "the right modifier is 79" not in words and "corrected claim with 79" not in words and "NCCI" not in words, words
    fix = "a reopening" if payer is MEDICARE else "a corrected claim"
    assert f"{fix} pointing it there instead" in words and "part of that surgery's own care, let it go" in words, words
    w.store.close()


# ------------------------------------------------------------- a line billed with 58 or 78 is argued as billed
# 58 says the line was staged or planned at the earlier surgery, or more extensive than it (a wider re-excision of its site);
# 78 says it was a return to the operating or procedure room for a complication of that surgery. Neither is unrelated to it,
# so 79 takes their place only where the note shows the line was (review 3 of 13 Dec 2026)
HELD = {"58": ("It was billed with modifier 58, a staged or related procedure by the same physician during the postoperative period",
               "staged or planned at that surgery, or more extensive than it"),
        "78": ("It was billed with modifier 78, an unplanned return to the operating or procedure room by the same physician for a "
               "related procedure during the postoperative period",
               "done on a return to the operating or procedure room for a complication of that surgery")}


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("mods", ["58", "78"])
@pytest.mark.parametrize("payer, remark", [(PLAN, "N525"), (PLAN, "M144"), (MEDICARE, "N525")], ids=["plan-N525", "plan-M144", "medicare"])
def test_a_line_billed_58_or_78_is_appealed_as_billed_never_told_it_was_unrelated(tmp_path, kind, mods, payer, remark):
    """A site preparation billed 58 (staged at the earlier graft, or more extensive than it) or 78 (a return to the operating
    or procedure room for a complication of it), denied inside that graft's global period (N525, or M144 with the graft on
    file), with no paid line of the claim carrying 79: an appeal. Its letter, which "Fax it to the payer" and the bulk appeal
    send, argues the line as billed with the operative note: never that it was unrelated to that surgery, nor that 79 was
    left off the claim, which the claim's own 58 or 78 contradicts. The step, the note review and the item box's and the
    export's "What to do" argue the same; 79 takes the place of 58 or 78 only where the note shows the line was unrelated.
    The amount stays the item's."""
    from remitwatch import appeals, notes
    w = World(tmp_path, kind)
    _graft_days(w, payer, graft_mods="", line_mods=mods, remark=remark)
    w.run(today=TODAY)
    f = _item(w)
    assert (f["signal"], f["actionable"], f["work_state"], f["appeal_block"]) == ("PROCEDURE_BUNDLED", "appeal", "work_now", None)
    said, what = HELD[mods]
    p = _packet(f)
    letter = p["letter"]
    assert f"CPT 15002-{mods} on the date of service above was denied with reason code 97" in letter, letter
    assert f"CPT 15002 was {what}, as the attached operative note documents" in letter, letter
    assert said in letter and f"We ask that CPT 15002-{mods} be reprocessed as billed and paid." in letter, letter
    assert f"Requested action: reprocess CPT 15002-{mods} as billed and pay the allowed amount" in letter, letter
    for wrong in ("unrelated", "left off the claim", "modifier 79", "NCCI", "separate lesion"):
        assert wrong not in letter, (wrong, letter)
    assert "Operative note for the date of service, signed" in p["attachments"], p["attachments"]
    nxt = story.next_step(w.store.conn, f["finding_id"], today=TODAY)
    words = _words(nxt)
    assert nxt["route"] == "appeal" and nxt["expected_cents"] == f["shortfall_cents"], nxt["route"]
    assert (f"15002 was billed with modifier {mods}, yet CO-97 with {remark} puts it inside another surgery's global period: the "
            "operative note has to show") in nxt["action"], nxt["action"]
    assert f"Only if the note shows 15002 was unrelated to that surgery" in words and f"79 in place of {mods}" in words, words
    for wrong in ("the right modifier is 79", "change the letter's 79", "add modifier 79", "add modifier 58", "corrected claim with 79 or appeal"):
        assert wrong not in words, (wrong, words)
    assert nxt["needs"] == [f"the operative note showing 15002 was {what.replace('that surgery', 'the earlier surgery')}"], nxt["needs"]
    issue = notes.dispute_context({"finding": dict(f, evidence=json.loads(f["evidence"])), "lines": []})["issue"]
    assert f"(modifier {mods}, as billed)" in issue and "unrelated to that surgery (modifier 79)" not in issue, issue
    want = (appeals.GLOBAL_PERIOD_AS_BILLED_MEDICARE_NEXT if payer is MEDICARE else appeals.GLOBAL_PERIOD_AS_BILLED_NEXT)[mods]
    for row in (dict(f, evidence=json.loads(f["evidence"])), f):          # parsed, or as the store row keeps it (the export)
        assert appeals.next_step(row) == want, appeals.next_step(row)
    assert f"billed with modifier {mods}" in want and f"79 in place of {mods}" in want and "add 79" not in want, want
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_78_the_payer_does_not_pay_is_let_go(tmp_path, kind):
    """A return for a complication is paid only where the payer pays such a return, and a complication treated without one
    is the surgery's own care: the 78 line's step and "What to do" say to let it go then, and its letter is never sent for
    anything else."""
    from remitwatch import appeals
    w = World(tmp_path, kind)
    _graft_days(w, PLAN, graft_mods="", line_mods="78", remark="N525")
    w.run(today=TODAY)
    f = _item(w)
    words = _words(story.next_step(w.store.conn, f["finding_id"], today=TODAY))
    assert "If UHC Medicare Advantage does not pay such a return" in words and "let it go" in words, words
    assert "does not pay such a return" in appeals.next_step(f) and "let it go" in appeals.next_step(f), appeals.next_step(f)
    w.store.close()


@pytest.mark.parametrize("host", ["server", "serverless"])
def test_each_hosts_letter_box_and_export_argue_a_58_line_as_billed(host, tmp_path, monkeypatch):
    """Through the site, on the server's store and on the serverless dashboard's copy (which lacks the earlier surgery's
    bill): the 58 line's letter asks for it as billed and names the earlier surgery, and the item box's and the Worklist
    export's "What to do" say the same."""
    import csv
    import io

    from tests.test_dispute_after_corrected_limit import _page_line, _send_site
    w = World(tmp_path, "file" if host == "server" else "compact")
    _graft_days(w, PLAN, graft_mods="", line_mods="58")
    w.run(today=TODAY)
    fid = _item(w)["finding_id"]
    c = _send_site(w, host, tmp_path, monkeypatch, TODAY)
    p = c.get(f"/api/appeal/{fid}").json()
    assert "We ask that CPT 15002-58 be reprocessed as billed and paid." in p["letter"] and "modifier 79" not in p["letter"], p["letter"]
    assert "CPT 15220 on 2026-03-02, whose 90-day global period" in p["letter"], p["letter"]
    table = list(csv.DictReader(io.StringIO(c.get("/api/findings.csv?view=worklist").text)))
    (row,) = [r for r in table if r["Code"] == "15002"]
    said = row["What to do"]
    assert said == c.get(f"/api/findings/{fid}").json()["finding"]["next_step"] == _page_line(c, fid), said
    assert "15002 was billed with modifier 58" in said and "as billed" in said and "with 79 in place of 58 is the fix" in said, said
    assert "add modifier 79" not in said and said.endswith("was part of that surgery's own care, let it go."), said


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("payer", [MEDICARE, PLAN], ids=["medicare", "plan"])
@pytest.mark.parametrize("mods", ["58", "78"])
def test_a_line_billed_58_or_78_beside_a_paid_79_line_is_appealed_as_billed_never_told_to_add_79(tmp_path, kind, payer, mods):
    """The graft billed 79 and paid says the graft was unrelated to the earlier surgery. Its site preparation billed 58 or 78
    says itself how it relates to that surgery, so it does not lack only the 79 (review 3 of 13 Dec 2026): it stays an appeal
    argued as billed, with the operative note, by the appeal's own date (Medicare's redetermination). Never "add modifier 79",
    never a reopening or a corrected claim adding it; 79 takes the place of 58 or 78 only where the note shows the line was
    unrelated. It keeps its id and its amount."""
    from remitwatch import appeals
    w = World(tmp_path, kind)
    _graft_days(w, payer, line_mods=mods)
    w.run(today=TODAY)
    f = _item(w)
    assert f["signal"] == "PROCEDURE_BUNDLED" and "global_79" not in json.loads(f["evidence"]), f["signal"]
    assert f["finding_id"] == _fid("PROCEDURE_BUNDLED", f["line_key"]) and f["actionable"] == "appeal", f["actionable"]
    if payer is MEDICARE:       # dated as the appeal it is: the redetermination's 120 days (and 5), not a clerical reopening's year
        assert f["appeal_deadline"] == "2026-08-17", (f["appeal_deadline"], f["deadline_basis"])
    nxt = story.next_step(w.store.conn, f["finding_id"], today=TODAY)
    words = _words(nxt)
    assert nxt["route"] == "appeal" and nxt["expected_cents"] == f["shortfall_cents"], nxt["route"]
    assert f"15002 was billed with modifier {mods}, yet CO-97 with M144 puts it inside another surgery's global period" in nxt["action"], \
        nxt["action"]
    assert "add modifier 79" not in words and "reopening to add" not in words and f"79 in place of {mods}" in words, words
    want = (appeals.GLOBAL_PERIOD_AS_BILLED_MEDICARE_NEXT if payer is MEDICARE else appeals.GLOBAL_PERIOD_AS_BILLED_NEXT)[mods]
    assert appeals.next_step(f) == want, appeals.next_step(f)
    assert f"We ask that CPT 15002-{mods} be reprocessed as billed and paid." in _packet(f)["letter"]
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("remark", ["N525", "M144"])
def test_a_medicare_line_billed_with_79_reads_file_a_redetermination_in_the_box(tmp_path, kind, remark):
    """A Medicare Part B line billed with 79 and denied inside an earlier surgery's global period is worked by a
    redetermination, as its step says. The item box's and the export's "What to do" say "File a redetermination" too, as every
    other Medicare global-period text does, never a plan's "Appeal" (review 3 of 13 Dec 2026). A plan's line keeps its appeal."""
    from remitwatch import appeals
    w = World(tmp_path, kind)
    _graft_days(w, MEDICARE, graft_mods="", line_mods="79", remark=remark)
    w.run(today=TODAY)
    f = _item(w)
    assert (f["signal"], f["payer_kind"]) == ("PROCEDURE_BUNDLED", "medicare"), f["signal"]
    want = appeals.GLOBAL_PERIOD_HAS_79_MEDICARE_NEXT
    for row in (dict(f, evidence=json.loads(f["evidence"])), f):          # parsed, or as the store row keeps it (the export)
        assert appeals.next_step(row) == want, appeals.next_step(row)
    assert want.startswith("File a redetermination with the operative note: Medicare put the line") and "Appeal" not in want, want
    assert "billed with modifier 79" in want and "58 in place of 79" in want and "corrected claim" not in want, want
    assert appeals.GLOBAL_PERIOD_HAS_79_NEXT.startswith("Appeal with the operative note: the payer put the line")
    w.store.close()


# ------------------------------------------------------------- the box's "You need" names the note the letter attaches
@pytest.mark.parametrize("host", ["server", "serverless"])
def test_each_hosts_box_says_an_appeal_on_the_coding_rules_needs_the_note_its_letter_attaches(host, tmp_path, monkeypatch):
    """An appeal on the coding rules (insights.WORK_TYPES 'rule': a procedure denied inside an earlier surgery's global
    period, or bundled into a same-day procedure) sends a letter that attaches the operative or procedure note. The item box
    and the home screen's kinds of work said "You need: Nothing extra: the letter cites the rule" (review 3 of 13 Dec 2026).
    Now they name the note, on each host, beside letters that list it."""
    from tests.test_dispute_after_corrected_limit import _send_site
    w = World(tmp_path, "file" if host == "server" else "compact")
    _graft_days(w, PLAN, graft_mods="")
    _same_day_bundle(w, "M144")
    w.run(today=TODAY)
    (bundle,) = [r for r in w.rows("patient_control_number=? AND procedure_code='11305'", SAME_DAY) if r["category"] in ("denial", "bundling")]
    items = [_item(w), bundle]
    assert [(f["signal"], _kind(f)) for f in items] == [("PROCEDURE_BUNDLED", "rule")] * 2, [(f["signal"], _kind(f)) for f in items]
    c = _send_site(w, host, tmp_path, monkeypatch, TODAY)
    needs = {k["key"]: k["needs"] for k in c.get("/api/brief").json()["work_types"]}["rule"]
    assert "Nothing extra" not in needs and needs.startswith("The operative or procedure note for the date of service"), needs
    for f in items:
        p = c.get(f"/api/appeal/{f['finding_id']}").json()
        assert [a for a in p["attachments"] if a.startswith(("Operative note", "Operative or procedure note"))], p["attachments"]
