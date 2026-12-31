"""
A visit refused as part of a surgery, read against everything the practice already sent for it and every wound of the patient (the
read of every row the diagnoses changed, 31 Dec 2026).

- A claim sent again with the modifier is never told to add it: what is left is the dispute, with the note. The same where the claim
  file shows a modifier the payer's remittance leaves out.
- A follow-up visit that names only a surgery's care says nothing of whose care it was: with a wound of the last 30 days that no
  follow-up period covers (a biopsy has none), the note decides, and the page names that wound.
- Past the payer's window to dispute, a corrected claim is worth sending only for what it can still change: a problem the claim does
  not name. Where the claim names one already and carries its modifier, nothing is left to send, and the item ends with the dispute.
- Medicare's reopening does not stop the appeal's clock: the step names both days.
- A visit that names several other problems is owed for any one of them, and the letter names only what the note shows.

The weekly self-audit reads the same lines with rules of its own and agrees. Every claim, member number, name, amount and date here is
invented; each test runs on the server's store file and on the compact in-memory store.
"""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import appeals, states, surgery_package  # noqa: E402
from tests.review3.r3helpers import NPI, clm, sv  # noqa: E402
from tests.test_837_sends import clm837, send  # noqa: E402
from tests.test_expected_amounts import KINDS, KY, _with_clinician, ev  # noqa: E402
from tests.test_expected_amounts import usual  # noqa: E402
from tests.test_followup import CLAIM, DAY, HUMANA, MEMBER, OTHER, PLANS, PRICE, TODAY, WHO, answer, item, line, packet, run, step, world  # noqa: E402
from tests.test_surgery_package import (BENIGN, BIOPSY, KERATOSIS, LIP, MONTH_AGO, NOSE, PLAN, SIX_AGO, THIRD, UNCERTAIN, WEEK_AGO,  # noqa: E402
                                        agrees, audit, billed, done, missed)

ANTHEM_MA = {"payer": "ANTHEM", "payer_id": "ANTHM"}
PLAN.setdefault("anthem ma", ANTHEM_MA)
PLANS.setdefault("anthem ma", (ANTHEM_MA, "16", ("ANTHEM", "ANTHM")))
TWO_WEEKS_AGO, FIVE_WEEKS_AGO = "20260318", "20260225"
AFTERCARE, TROUBLE = "Z48.817", "T81.49XA"
LATE = "2026-10-01"                 # past the 120 days Anthem's Medicare Advantage plan gives to dispute, inside its year for a corrected claim


def goes(w, tmp_path, plan: str, claim: str, on: str, *codes: tuple, dos: str = DAY) -> None:
    """A claim file made on `on`: (code, modifiers) of each line."""
    rows = [(c, f"{PRICE[c] * 2:.2f}", dos, m) for c, m in codes]
    send(w.store, tmp_path, [_with_clinician(clm837(claim, rows, payer=PLANS[plan][2], member=MEMBER, who=WHO, freq="1"), NPI)], on)


def nothing_for_it(plan: str, claim: str) -> str:
    """The payer's answer to a claim sent again: processed, nothing paid, and no word on any line."""
    return clm(claim, "1", "180.00", "0.00", "", who=f"{WHO[0]}*{WHO[1]}****MI*{MEMBER}", payer_ctl="PC2" + claim[4:9], dos=DAY).replace(
        "*0.00*12*", f"*0.00*{PLANS[plan][1]}*", 1)


def said(w, r: dict, today: str = TODAY) -> tuple[str, str]:
    """(the drawer's words, the list's)."""
    return step(w, r, today)[0], appeals.next_step(dict(r))


# ============================================================================ 1. what the claim went out with, not the first answer alone
@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("plan, way", [("humana", "dispute the refusal with the note"), ("medicare", "ask the Medicare contractor for a redetermination, with the note")])
@pytest.mark.parametrize("dx", [NOSE, f"{NOSE}, {LIP}"], ids=["the surgery's own", "another problem too"])
def test_a_claim_sent_again_with_24_is_not_told_to_add_it(tmp_path, kind, plan, way, dx):
    """The visit a week after a flap was refused without 24. The practice sent it again with 24, and the payer answered with nothing for
    it: the page said to put 24 on it, which it carried already. The note goes with the dispute."""
    w = world(tmp_path, kind, plan, "99213", "14040")
    w.remit([answer(plan, OTHER, line("14040", dos=WEEK_AGO), dos=WEEK_AGO)], "20260410", **PLAN[plan])
    w.remit([answer(plan, CLAIM, line("99213", "", "CO*97", "M144"))], "20260421", **PLAN[plan])
    billed(w, (OTHER, "14040", WEEK_AGO, NOSE), (CLAIM, "99213", DAY, dx))
    goes(w, tmp_path, plan, CLAIM, "20260425", ("99213", "24"))
    w.remit([nothing_for_it(plan, CLAIM)], "20260506", **PLAN[plan])
    run(w)
    r = item(w, "99213")
    assert (r["work_state"], r["actionable"], r["expected_cents"]) == ("work_now", "appeal", 9000), (r["state_rule"], r["actionable"], r["state_basis"])
    assert ev(r)[surgery_package.KEY]["needs"] == ["24"] and ev(r)[surgery_package.KEY]["billed"] == ["24"], ev(r)[surgery_package.KEY]
    page, box = said(w, r)
    for text in (page, box):
        assert "put modifier 24" not in text and "puts modifier 24" not in text and "corrected claim with modifier 24" not in text, text
    assert f"{way}: the visit already went out with modifier 24" in box, box
    letter = packet(r)["letter"]
    assert "went out without" not in letter and "reprocess line 99213 with modifier 24, which the visit already went out with, and pay" in letter, letter
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("carried, asks", [("24", None), ("", "24"), ("25", "24")])
def test_a_modifier_the_remittance_leaves_out_was_on_the_claim(tmp_path, kind, carried, asks):
    """Some payers repeat none of a line's modifiers. The claim file says what the visit went out with."""
    w = world(tmp_path, kind, "humana", "99213", "14040")
    goes(w, tmp_path, "humana", CLAIM, "20260403", ("99213", carried))
    w.remit([answer("humana", OTHER, line("14040", dos=WEEK_AGO), dos=WEEK_AGO)], "20260410", **HUMANA)
    w.remit([answer("humana", CLAIM, line("99213", "", "CO*97", "M144"))], "20260421", **HUMANA)
    billed(w, (OTHER, "14040", WEEK_AGO, NOSE), (CLAIM, "99213", DAY, NOSE))
    run(w)
    r = item(w, "99213")
    page, box = said(w, r)
    assert r["actionable"] == ("correct_and_resubmit" if asks else "appeal"), r["actionable"]
    if asks:
        assert "with modifier 24 on 99213" in box, box
    else:
        assert "the visit already went out with modifier 24" in box and "corrected claim with" not in box, box
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_the_modifier_of_another_line_is_not_the_visits(tmp_path, kind):
    """24 stood on the wart's line of the same claim: the visit never went out with it."""
    w = world(tmp_path, kind, "humana", "99213", "14040", "17110")
    w.remit([answer("humana", OTHER, line("14040", dos=WEEK_AGO), dos=WEEK_AGO)], "20260410", **HUMANA)
    w.remit([answer("humana", CLAIM, line("99213", "25", "CO*97", "M144"), line("17110", "24"))], "20260421", **HUMANA)
    billed(w, (OTHER, "14040", WEEK_AGO, NOSE), (CLAIM, "99213", DAY, NOSE), (CLAIM, "17110", DAY, "B07.9"))
    run(w)
    r = item(w, "99213")
    assert r["actionable"] == "correct_and_resubmit" and "with modifier 24 on 99213" in said(w, r)[1], (r["actionable"], said(w, r)[1])
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("first, then, own, how", [("", "24", "24", "with the note, as billed"),
                                                   ("24", "", "", "with the note: the visit already went out with modifier 24")],
                         ids=["the second one carried it", "the first one carried it"])
def test_two_refusals_of_a_visit_are_read_together(tmp_path, kind, first, then, own, how):
    """Refused without 24, sent again with it and refused again by name: the newest refusal is the item, and carries it itself. The other way
    round the newest one lacks it, but the visit was refused with it already: a corrected claim with 24 is no news to the payer."""
    w = world(tmp_path, kind, "humana", "99213", "14040")
    w.remit([answer("humana", OTHER, line("14040", dos=WEEK_AGO), dos=WEEK_AGO)], "20260410", **HUMANA)
    w.remit([answer("humana", CLAIM, line("99213", first, "CO*97", "M144"))], "20260421", **HUMANA)
    w.remit([answer("humana", CLAIM, line("99213", then, "CO*97", "M144"))], "20260506", **HUMANA)
    billed(w, (OTHER, "14040", WEEK_AGO, NOSE), (CLAIM, "99213", DAY, NOSE))
    run(w)
    r = item(w, "99213")
    assert (r["modifiers"] or "", r["actionable"], ev(r)[surgery_package.KEY].get("billed")) == (own, "appeal", ["24"] if not own else None), (
        r["modifiers"], ev(r)[surgery_package.KEY])
    assert how in said(w, r)[1], said(w, r)[1]
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("again, over", [("57", True), ("25", False)])
def test_a_visit_sent_again_with_25_says_more_than_the_decision(tmp_path, kind, again, over):
    """57 beside a small procedure is its decision, in its payment. A practice that sent the visit again with 25 says there was more: the note
    decides, and no page asks for the 25 it has."""
    w = world(tmp_path, kind, "humana", "99213", "17000")
    w.remit([answer("humana", CLAIM, line("99213", "57", "CO*97", "N19"), line("17000"))], "20260421", **HUMANA)
    billed(w, (CLAIM, "17000", DAY, KERATOSIS), (CLAIM, "99213", DAY, KERATOSIS))
    goes(w, tmp_path, "humana", CLAIM, "20260425", ("99213", again))
    w.remit([nothing_for_it("humana", CLAIM)], "20260506", **HUMANA)
    run(w)
    r = item(w, "99213")
    box = said(w, r)[1]
    assert (r["work_state"], r["state_rule"]) == ("work_now", "work_answered"), (r["work_state"], r["state_basis"])       # (somebody worked it)
    if over:
        assert ev(r)[surgery_package.KEY]["closes"] == "decision" and "so nothing is owed on what the claim says" in box, box
    else:
        assert r["actionable"] == "appeal" and "closes" not in ev(r)[surgery_package.KEY], ev(r)[surgery_package.KEY]
        assert "If it shows more than the decision to do the 17000, dispute the refusal with the note: the visit already went out with modifier 25" in box, box
    w.store.close()


# ============================================================================ 2. whose care a follow-up visit was
def _after(tmp_path, kind, dx: str, wound: tuple, plan: str = "humana", marks: str = "24", cover: tuple = ("17000", SIX_AGO, KERATOSIS)):
    """A visit inside the follow-up period of `cover` (code, day, diagnosis) naming only `dx`, and another wound of the patient."""
    w = world(tmp_path, kind, plan, "99213", "17000", "14040", "12031", "11421", "29580")
    code, dos, of = wound
    cut, on, treated = cover
    if dos == on:
        w.remit([answer(plan, OTHER, line(cut, dos=on), _priced(code, dos), dos=on)], "20260410", **PLAN[plan])
    else:
        w.remit([answer(plan, OTHER, line(cut, dos=on), dos=on)], "20260410", **PLAN[plan])
        w.remit([answer(plan, THIRD, _priced(code, dos), dos=dos)], "20260409", **PLAN[plan])
    w.remit([answer(plan, CLAIM, line("99213", marks, "CO*97", "M144"))], "20260421", **PLAN[plan])
    billed(w, (OTHER, cut, on, treated), (OTHER if dos == on else THIRD, code, dos, of), (CLAIM, "99213", DAY, dx))
    run(w)
    return w


def _priced(code: str, dos: str) -> str:
    """A paid line of a code with no price in the builders, written as a priced one's."""
    return line(code, dos=dos) if code in PRICE else line("99213", dos=dos).replace("HC:99213", f"HC:{code}")


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("dx", [AFTERCARE, TROUBLE], ids=["aftercare", "a wound's infection"])
@pytest.mark.parametrize("wound, cover", [
    (("11102", SIX_AGO, UNCERTAIN), ("17000", SIX_AGO, KERATOSIS)), (("12031", TWO_WEEKS_AGO, LIP), ("14040", WEEK_AGO, NOSE)),
    (("12031", TWO_WEEKS_AGO, f"{NOSE}, {LIP}"), ("14040", WEEK_AGO, NOSE)), (("11102", SIX_AGO, UNCERTAIN), ("14040", TWO_WEEKS_AGO, NOSE)),
    (("11102", TWO_WEEKS_AGO, UNCERTAIN), ("17000", SIX_AGO, KERATOSIS)), (("11102", TWO_WEEKS_AGO, "L30.9"), ("14040", WEEK_AGO, NOSE)),
], ids=["a biopsy of that day, which has no period", "a repair whose ten days had ended", "a repair of two places", "a biopsy after the flap",
        "a biopsy before a spot was frozen", "a biopsy of a rash before the flap"])
def test_a_wound_no_period_covers_leaves_the_care_to_the_note(tmp_path, kind, dx, wound, cover):
    """The claim says the visit was a surgery's care, not which one's: closed as the frozen spot's or the flap's, it said that nothing
    was owed for what may have been the biopsy's or the repair's, which no follow-up period covered any more."""
    w = _after(tmp_path, kind, dx, wound, cover=cover)
    r = item(w, "99213")
    assert (r["work_state"], r["expected_cents"], r["shortfall_cents"]) == ("work_now", 9000, 9000), (r["state_rule"], r["state_basis"])
    page, box = said(w, r)
    code, day = wound[0], {SIX_AGO: "Mar 26, 2026", TWO_WEEKS_AGO: "Mar 18, 2026"}[wound[1]]
    for text in (page, box):
        assert f"such as the wound of the {code} of {day}, which no follow-up period covers" in text and "let it go" in text.lower(), text
        assert "nothing is owed" not in text.lower(), text
    if dx == TROUBLE:
        assert f"names only a wound's trouble ({TROUBLE})" in box and f"names only a wound's trouble ({TROUBLE})" in r["title"], (r["title"], box)
    agrees(w, r)
    missed(w, r)
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("wound, cover", [
    (("11102", SIX_AGO, KERATOSIS), ("17000", SIX_AGO, KERATOSIS)),             # the spot frozen was the spot biopsied
    (("17313", WEEK_AGO, "C44.91"), ("14040", WEEK_AGO, NOSE)),                 # the Mohs stage whose wound the flap closed
    (("11102", FIVE_WEEKS_AGO, UNCERTAIN), ("17000", SIX_AGO, KERATOSIS)),      # healed long ago
    (("29580", SIX_AGO, "I87.2"), ("17000", SIX_AGO, KERATOSIS)),               # a strap leaves no wound
    (("11900", SIX_AGO, "L91.0"), ("17000", SIX_AGO, KERATOSIS)),               # nor does an injection
    (("17000", "20260310", KERATOSIS), ("14040", WEEK_AGO, NOSE)),              # nor a spot frozen three weeks ago
    (("88305", SIX_AGO, LIP), ("17000", SIX_AGO, KERATOSIS)),                   # nor the reading of a specimen
    (("99213", SIX_AGO, LIP), ("17000", SIX_AGO, KERATOSIS)),                   # nor a visit
    (("11102", TWO_WEEKS_AGO, UNCERTAIN), ("14040", WEEK_AGO, NOSE)),           # the piece taken of what the flap's surgery removed
    (("17313", WEEK_AGO, NOSE), ("14040", WEEK_AGO, "C44.91")),                 # the same cancer, the flap's billed with no site
    (("12031", DAY, LIP), ("14040", WEEK_AGO, NOSE)),                           # made that very day: no aftercare yet
    (("12031", TWO_WEEKS_AGO, f"{NOSE}, Z85.828"), ("14040", WEEK_AGO, NOSE)),  # the same problem, with a history code
], ids=["the same spot's biopsy", "the flap's own Mohs stage", "five weeks before", "a strap", "an injection", "a frozen spot", "a pathology reading",
        "a visit", "the biopsy of what was removed", "the flap of no named site", "a wound of that day",
        "with a history code"])
def test_care_that_can_only_be_the_covered_surgerys_stays_closed(tmp_path, kind, wound, cover):
    w = _after(tmp_path, kind, AFTERCARE, wound, cover=cover)
    done(w, "99213", "follow-up care of the " + cover[0])
    w.store.close()


def test_the_procedures_that_leave_a_wound_and_those_that_leave_none():
    """Nails, corns, tags, frozen spots, injections, straps, veins, light and radiation leave nothing a visit would look after."""
    none = "11055 11057 11200 11719 11720 11721 11900 11901 11920 11922 11950 17000 17003 17004 17110 17111 17340 20550 20610 29580 36415 64612 77280 96910"
    some = "10060 11042 11102 11104 11106 11400 11602 11750 12002 12031 13101 14040 15100 15260 17260 17281 17311 40490 67840"
    assert [c for c in none.split() if not surgery_package.NO_WOUND.match(c)] == []
    assert [c for c in some.split() if surgery_package.NO_WOUND.match(c)] == []


@pytest.mark.parametrize("kind", KINDS)
def test_a_surgery_its_payer_refused_holds_no_care_and_its_wound_is_the_one_to_ask_for(tmp_path, kind):
    """An excision of six days ago the payer refused: no payment of it holds the visit, and the flap's care may have been that wound's."""
    w = world(tmp_path, kind, "humana", "99213", "14040", "11421")
    w.remit([answer("humana", OTHER, line("14040", dos=WEEK_AGO), dos=WEEK_AGO)], "20260410", **HUMANA)
    w.remit([answer("humana", THIRD, line("11421", "", "CO*50", "", dos=SIX_AGO), dos=SIX_AGO)], "20260411", **HUMANA)
    w.remit([answer("humana", CLAIM, line("99213", "24", "CO*97", "M144"))], "20260421", **HUMANA)
    billed(w, (OTHER, "14040", WEEK_AGO, NOSE), (THIRD, "11421", SIX_AGO, "L72.0"), (CLAIM, "99213", DAY, AFTERCARE))
    run(w)
    r = item(w, "99213")
    assert r["work_state"] == "work_now" and "such as the wound of the 11421 of Mar 26, 2026" in said(w, r)[1], (r["state_basis"], said(w, r)[1])
    agrees(w, r)
    missed(w, r)
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_of_two_wounds_the_newest_is_named(tmp_path, kind):
    w = world(tmp_path, kind, "humana", "99213", "14040", "12031")
    w.remit([answer("humana", OTHER, line("14040", dos=WEEK_AGO), _priced("11102", WEEK_AGO), dos=WEEK_AGO)], "20260410", **HUMANA)
    w.remit([answer("humana", THIRD, line("12031", dos=TWO_WEEKS_AGO), dos=TWO_WEEKS_AGO)], "20260409", **HUMANA)
    w.remit([answer("humana", CLAIM, line("99213", "24", "CO*97", "M144"))], "20260421", **HUMANA)
    billed(w, (OTHER, "14040", WEEK_AGO, NOSE), (OTHER, "11102", WEEK_AGO, "L30.9"), (THIRD, "12031", TWO_WEEKS_AGO, LIP), (CLAIM, "99213", DAY, AFTERCARE))
    run(w)
    box = said(w, item(w, "99213"))[1]
    assert "such as the wound of the 11102 of Mar 25, 2026, which" in box and "12031" not in box, box
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_wound_of_unknown_reason_leaves_the_care_to_the_note(tmp_path, kind):
    """The other procedure's diagnoses are not on file: nothing says that it treated what the covered surgery did."""
    w = world(tmp_path, kind, "humana", "99213", "17000")
    w.remit([answer("humana", OTHER, line("17000", dos=SIX_AGO), _priced("11102", SIX_AGO), dos=SIX_AGO)], "20260410", **HUMANA)
    w.remit([answer("humana", CLAIM, line("99213", "24", "CO*97", "M144"))], "20260421", **HUMANA)
    billed(w, (OTHER, "17000", SIX_AGO, KERATOSIS), (CLAIM, "99213", DAY, AFTERCARE))
    run(w)
    r = item(w, "99213")
    assert r["work_state"] == "work_now" and "such as the wound of the 11102 of Mar 26, 2026" in said(w, r)[1], (r["state_basis"], said(w, r)[1])
    agrees(w, r)
    missed(w, r)
    w.store.close()


# ============================================================================ 3. past the window to dispute, what a corrected claim can still change
def _late(tmp_path, kind, marks: str, dx: str, cut: str, dos: str, before: bool = False):
    w = world(tmp_path, kind, "anthem ma", "99213", "14040", "17000", "11421")
    if before:
        w.remit([answer("anthem ma", BIOPSY, line("99213", dos=MONTH_AGO).replace("HC:99213", "HC:11102"), dos=MONTH_AGO)], "20260410", **ANTHEM_MA)
    here = [line("99213", marks, "CO*97", "M144")] + ([line(cut)] if dos == DAY else [])
    if dos != DAY:
        w.remit([answer("anthem ma", OTHER, line(cut, dos=dos), dos=dos)], "20260410", **ANTHEM_MA)
    w.remit([answer("anthem ma", CLAIM, *here)], "20260421", **ANTHEM_MA)
    billed(w, (CLAIM if dos == DAY else OTHER, cut, dos, NOSE if cut == "14040" else KERATOSIS), (CLAIM, "99213", DAY, dx))
    return w


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("marks, dx, cut, dos, before, change", [
    ("24", NOSE, "14040", WEEK_AGO, False, "put that problem's diagnosis on the claim and point it to 99213"),
    ("25", KERATOSIS, "17000", DAY, False, "put that problem's diagnosis on the claim and point it to 99213"),
    ("57", NOSE, "14040", DAY, True, "put that problem's diagnosis on the claim, point it to 99213 and put modifier 25 in place of 57"),
    ("25,57", NOSE, "14040", DAY, True, "put that problem's diagnosis on the claim and point it to 99213"),
], ids=["a follow-up visit", "beside a small procedure", "a planned flap's day", "a planned flap's day with 25"])
def test_past_the_dispute_a_corrected_claim_names_the_problem_the_note_shows(tmp_path, kind, marks, dx, cut, dos, before, change):
    """The page asked whether the claim had pointed that problem's diagnosis to the visit, which the claim itself says: it names only what
    the surgery treated. The list said "only with what the claim can change"."""
    w = _late(tmp_path, kind, marks, dx, cut, dos, before)
    run(w, LATE)
    r = item(w, "99213")
    assert (r["work_state"], r["state_rule"], r["late_kind"]) == ("work_now", "open_late", "corrected"), (r["state_rule"], r["late_kind"], r["state_basis"])
    page, box = said(w, r, LATE)
    for text in (page, box):
        assert f"The claim names only what the {'90-day ' if before else ''}{cut} of " in text, text
        assert "shows a separate problem evaluated and managed that day" in text and change in text, text
        assert "a corrected claim changes nothing: let it go" in text, text
        assert "if the claim already did" not in text and "did not point" not in text and "the item says what" not in text, text
    assert page.startswith("Do not appeal: ") and box.startswith("Do not appeal: the payer's window to appeal has passed. "), (page, box)
    assert "frequency 7" in page, page
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("marks, dx, cut, dos", [("24", f"{NOSE}, {LIP}", "14040", WEEK_AGO), ("25", f"{KERATOSIS}, {LIP}", "17000", DAY)],
                         ids=["a follow-up visit", "beside a small procedure"])
def test_past_the_dispute_a_claim_that_names_another_problem_already_is_over(tmp_path, kind, marks, dx, cut, dos):
    """The claim named the lip and carried the modifier for it, so a corrected claim has nothing to change: the item ends with the window
    to dispute, on the page, in the list and in the weekly check alike."""
    w = _late(tmp_path, kind, marks, dx, cut, dos)
    run(w)
    r = item(w, "99213")
    assert (r["work_state"], r["actionable"]) == ("work_now", "appeal") and not r["legal_deadline"] and "legal_route" not in ev(r), (r["state_rule"], ev(r))
    assert "corrected claim" not in said(w, r)[1], said(w, r)[1]
    run(w, LATE)
    r = w.rows("patient_control_number=? AND procedure_code='99213'", CLAIM)[0]
    assert (r["work_state"], r["state_rule"]) == ("expired", "expired"), (r["work_state"], r["state_rule"], r["state_basis"])
    got = audit(w, LATE)["rows"]["denials"]
    assert not got.get("gap_n"), got
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_past_the_dispute_a_claim_sent_again_with_what_it_lacked_is_over_too(tmp_path, kind):
    """Refused with no modifier at all, sent again with 25 and answered with nothing: a third claim would say nothing new either."""
    w = _late(tmp_path, kind, "", f"{KERATOSIS}, {LIP}", "17000", DAY)
    goes(w, tmp_path, "anthem ma", CLAIM, "20260425", ("99213", "25"))
    w.remit([nothing_for_it("anthem ma", CLAIM)], "20260506", **ANTHEM_MA)
    run(w)
    r = item(w, "99213")
    assert (r["work_state"], r["signal"]) == ("work_now", "EM_BUNDLED_NO_MODIFIER") and "already went out with modifier 25" in said(w, r)[1], (
        r["signal"], r["state_rule"], said(w, r)[1])
    run(w, LATE)
    r = w.rows("patient_control_number=? AND procedure_code='99213'", CLAIM)[0]
    assert (r["work_state"], r["state_rule"]) == ("expired", "expired"), (r["work_state"], r["state_rule"], r["state_basis"])
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("again", [False, True], ids=["billed with 25", "sent again with 25"])
@pytest.mark.parametrize("payer, pid", [("INDIANA MEDICAID", "IMC01"), ("KENTUCKY MEDICAID", "KYMCD")])
def test_a_program_that_wants_the_claim_again_before_any_review_keeps_that_window(tmp_path, kind, payer, pid, again):
    """Indiana Medicaid wants a denial sent again before a review, and Kentucky Medicaid takes no appeal of one: their window for the claim is
    the way to be paid, whatever the claim already names."""
    PLAN["medicaid"], PLANS["medicaid"] = {"payer": payer, "payer_id": pid}, ({"payer": payer, "payer_id": pid}, "MC", (payer, pid))
    w = world(tmp_path, kind, "medicaid", "99213", "17000")
    w.remit([answer("medicaid", CLAIM, line("99213", "" if again else "25", "CO*97", "N19"), line("17000"))], "20260421", **PLAN["medicaid"])
    billed(w, (CLAIM, "17000", DAY, KERATOSIS), (CLAIM, "99213", DAY, f"{KERATOSIS}, {LIP}"))
    if again:
        goes(w, tmp_path, "medicaid", CLAIM, "20260425", ("99213", "25"))
        w.remit([nothing_for_it("medicaid", CLAIM)], "20260506", **PLAN["medicaid"])
    run(w)
    r = item(w, "99213")
    assert surgery_package.nothing_to_correct(r) and r["payer_kind"] == "medicaid", (r["payer_kind"], ev(r))
    ways = {x["process"]: x["date"] for x in states.windows(r, fx=states.facts_of(w.store.conn, [r], today=TODAY)[r["finding_id"]]) if not x["own"]}
    assert ways.get("corrected"), ways
    assert again or (r["legal_deadline"] or r["appeal_deadline"]) >= ways["corrected"], (r["appeal_deadline"], r["legal_deadline"], ways)
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_past_the_dispute_a_visit_that_lacks_its_modifier_can_still_be_corrected(tmp_path, kind):
    """The other problem is named and 24 is not on the claim: the corrected claim still has that to add."""
    w = _late(tmp_path, kind, "25", f"{NOSE}, {LIP}", "14040", WEEK_AGO)
    run(w, LATE)
    r = item(w, "99213")
    assert r["work_state"] == "work_now" and "put modifier 24 on 99213" in said(w, r, LATE)[0].lower(), (r["state_rule"], said(w, r, LATE)[0])
    w.store.close()


def test_the_late_words_are_a_visits_alone_and_never_leave_out_a_modifier():
    """A strap has no problem of its own to name, and a visit that lacks a modifier is told which one, not only which diagnosis."""
    of = [{"code": "14040", "date": "2026-03-25", "global_days": 90, "claim": CLAIM, "dx": [NOSE]}]
    f = {"signal": "EM_BUNDLED_MOD24", "procedure_code": "99213", "modifiers": "24", "service_date": "2026-04-01", "actionable": "appeal",
         "evidence": {surgery_package.KEY: {"why": "after", "own": True, "visit": [NOSE], "other": [], "needs": ["24"], "of": of}}}
    assert "put that problem's diagnosis on the claim and point it to 99213" in surgery_package.late_change(f)
    other = dict(f, evidence={surgery_package.KEY: dict(f["evidence"][surgery_package.KEY], own=False, other=[LIP])})
    assert [surgery_package.nothing_to_correct(x) for x in (f, other, dict(other, modifiers="25"), {}, None)] == [False, True, False, False, False]
    assert surgery_package.late_change(dict(f, modifiers="25")) == ""
    strap = dict(f, procedure_code="29580", modifiers="XS", signal="PROCEDURE_BUNDLED")
    strap["evidence"] = {surgery_package.KEY: dict(f["evidence"][surgery_package.KEY], strap=True, closes="dressing", needs=["XS"])}
    assert surgery_package.of(strap) and surgery_package.late_change(strap) == ""


# ============================================================================ 4. Medicare's reopening beside the appeal's own clock
@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("dx", [NOSE, f"{NOSE}, {LIP}"], ids=["the surgery's own", "another problem too"])
def test_the_step_of_a_reopening_names_the_appeals_last_day_too(tmp_path, kind, dx):
    """A reopening can be asked for within a year and does not stop the 120 days to appeal, and a refusal to reopen cannot be appealed:
    the step said only how to ask for it."""
    w = world(tmp_path, kind, "medicare", "99213", "14040")
    w.remit([answer("medicare", OTHER, line("14040", dos=WEEK_AGO), dos=WEEK_AGO)], "20260410", **KY)
    w.remit([answer("medicare", CLAIM, line("99213", "", "CO*97", "M144"))], "20260421", **KY)
    billed(w, (OTHER, "14040", WEEK_AGO, NOSE), (CLAIM, "99213", DAY, dx))
    run(w)
    r = item(w, "99213")
    page = said(w, r)[0]
    assert "reopening that puts modifier 24 on 99213" in page or "for a reopening" in page, page
    assert ("Do not wait: Medicare takes one until Apr 21, 2027, but if it refuses, the appeal has to go in by Aug 24, 2026." in page), page
    w.store.close()


# ============================================================================ 5. several other problems: any one of them is enough
@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("marks", ["25", ""])
def test_several_other_problems_ask_the_note_for_one_of_them(tmp_path, kind, marks):
    """The visit named three problems the frozen spot was not done for. The words asked the note for all three, and the letter told the
    payer that all three were evaluated."""
    w = world(tmp_path, kind, "humana", "99213", "17000")
    w.remit([answer("humana", CLAIM, line("99213", marks, "CO*97", "N19"), line("17000"))], "20260421", **HUMANA)
    billed(w, (CLAIM, "17000", DAY, KERATOSIS), (CLAIM, "99213", DAY, f"{KERATOSIS}, {LIP}, {BENIGN}, {UNCERTAIN}"))
    run(w)
    r = item(w, "99213")
    assert f"it also names {LIP}, {BENIGN} and {UNCERTAIN}, which that surgery did not treat" in r["title"], r["title"]
    page, box = said(w, r)
    any_ = f"{LIP}, {BENIGN} or {UNCERTAIN}"
    if marks:
        assert f"it evaluated {any_}, a problem the 17000 of that day did not treat" in page, page
        assert f"the visit note of Apr 1, 2026 showing {any_} evaluated and managed that day" in page, page
    assert any_ in page and f"for {any_}, which the 17000 of that day did not treat. If one of them was evaluated and managed that day" in box, (page, box)
    letter = packet(r)["letter"]
    assert f"The visit evaluated and managed [keep only what the note shows: {LIP}, {BENIGN}, {UNCERTAIN}], apart from CPT 17000" in letter, letter
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_one_other_problem_is_named_plainly(tmp_path, kind):
    w = world(tmp_path, kind, "humana", "99213", "17000")
    w.remit([answer("humana", CLAIM, line("99213", "25", "CO*97", "N19"), line("17000"))], "20260421", **HUMANA)
    billed(w, (CLAIM, "17000", DAY, KERATOSIS), (CLAIM, "99213", DAY, f"{KERATOSIS}, {LIP}"))
    run(w)
    r = item(w, "99213")
    page, box = said(w, r)
    assert f"for {LIP}, which the 17000 of that day did not treat. If it was evaluated and managed that day" in box and "one of them" not in page + box, box
    assert f"The visit evaluated and managed {LIP}, a problem apart from CPT 17000" in packet(r)["letter"], packet(r)["letter"]
    w.store.close()


assert sv and TWO_WEEKS_AGO         # (the builders the stories above share)


# ============================================================================ 6. a second insurer that refuses the same visit for another reason
@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("marks, over", [("57", True), ("25", False)], ids=["the decision for the small procedure", "billed with 25"])
def test_a_second_insurers_own_reason_does_not_bring_back_a_surgerys_own_visit(tmp_path, kind, marks, over):
    """Medicare refused a visit billed as the decision for a small procedure, and the item is done. Kentucky Medicaid then refused the claim over
    the clinician's enrollment: the weekly check called that money missed (31 Dec 2026). A visit no surgery holds stays money, whoever refused
    it last."""
    medicaid = {"payer": "KENTUCKY MEDICAID", "payer_id": "KYMCD"}
    w = world(tmp_path, kind, "medicare", "99213", "17000")
    w.remit(usual("99213", "180.00", "60.00", 400, payer_cfi="MC"), "20260322", **medicaid)
    w.remit([answer("medicare", CLAIM, line("99213", marks, "CO*97", "N19"), line("17000"))], "20260421", **PLAN["medicare"])
    billed(w, (CLAIM, "17000", DAY, KERATOSIS), (CLAIM, "99213", DAY, KERATOSIS))
    whole = answer("medicare", CLAIM, line("99213", marks, "CO*96", "N570")).replace("*MB*", "*MC*", 1).replace(f"CLP*{CLAIM}*1*", f"CLP*{CLAIM}*4*", 1)
    w.remit([whole], "20260505", **medicaid)
    run(w)
    first = w.rows("patient_control_number=? AND procedure_code='99213' AND payer_kind='medicare'", CLAIM)[0]
    assert (first["work_state"] == "done") is over, (first["work_state"], first["state_rule"], first["state_basis"])
    if not over:
        w.store.conn.execute("DELETE FROM findings WHERE procedure_code='99213'")
        w.store.conn.commit()
    got = audit(w)["rows"]["denials"]
    assert (got.get("gap_n") or 0, got.get("in_surgery_n") or 0) == ((0, 1) if over else (1, 0)), got
    w.store.close()
