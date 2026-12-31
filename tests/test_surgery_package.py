"""
A visit refused as part of a surgery: whether that surgery's own payment holds it, read from the diagnoses the practice billed
(the read of the billers' list against its raw rows, 24 Dec 2026).

- The claim itself says the visit was the surgery's own (an aftercare code or, under Medicare's rules, its wound's trouble, inside the
  follow-up period; or 57, the decision, beside a small procedure for the same problem): done, with the surgery's line and the
  diagnoses as its proof, and how a person puts it back.
- Every diagnosis is one the surgery treated, and nothing more: that proves nothing. A visit and a procedure need no different
  diagnoses (NCCI Policy Manual), and insurers paid 277 of 709 such visits later, most without a new claim (the archive, 30 Dec
  2026). Work now at its real price, and the step says what the note has to show.
- One diagnosis no surgery treated: Work now at its real price, and the step names that diagnosis and the modifier the day asks for.
- No diagnosis on file: the item stays as it was, counted apart.

The weekly self-audit reads the same lines with rules of its own and agrees. Every claim, member number, name, amount and date here
is invented; each test runs on the server's store file and on the compact in-memory store.
"""
from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import actions, appeals, selfcheck, states, surgery_package  # noqa: E402
from tests.review3.r3helpers import NPI, clm, sv  # noqa: E402,F401
from tests.test_expected_amounts import KINDS, KY, ev  # noqa: E402
from tests.test_followup import (CLAIM, DAY, HUMANA, NEXT, OTHER, PLANS, TODAY, answer, item, line, packet, run, sent, step,  # noqa: E402
                                 world)

BIOPSY = "CB0000963C017"
THIRD = "CB0000964C017"
WEEK_AGO, SIX_AGO, NINE_AGO, MONTH_AGO = "20260325", "20260326", "20260323", "20260302"
NOSE, LIP, WART, KERATOSIS, CYST, BENIGN, SUN = "C44.311", "C44.02", "B07.9", "L57.0", "L72.0", "L82.1", "L57.8"
UNCERTAIN, MOLE, RASH = "D48.5", "D22.71", "L30.9"
OTHERS = "1999999999"               # a colleague's number
PLAN = {"humana": HUMANA, "medicare": KY, "anthem": {"payer": "ANTHEM", "payer_id": "ANTHM"}}
PLANS.setdefault("anthem", (PLAN["anthem"], "12", ("ANTHEM", "ANTHM")))


def iso(day: str) -> str:
    return f"{day[:4]}-{day[4:6]}-{day[6:]}"


def billed(w, *rows: tuple) -> None:
    """EMA's weekly export: the diagnoses of each charge, (claim, code, day, 'C44.311, L57.0')."""
    c = w.store.conn
    n = c.execute("SELECT COUNT(*) FROM ema_rows").fetchone()[0]
    for i, (claim, code, day, dx) in enumerate(rows, n):
        c.execute("INSERT INTO ema_rows (row_fingerprint, family, row_index, claim_id, cpt, service_date, icd10, activity_type) "
                  "VALUES (?, 'charge_lines', ?, ?, ?, ?, ?, 'Charge')", (f"{i:064x}", i, claim, code, iso(day), dx))
    c.commit()


def biopsied(w, plan: str, dos: str, npi: str = NPI, code: str = "99213") -> None:
    """An earlier day of the patient: a biopsy (11102 has no price here, so it is written as the code of a priced line)."""
    w.remit([answer(plan, BIOPSY, line(code, dos=dos).replace("HC:" + code, "HC:11102"), dos=dos).replace(NPI, npi)], "20260410", **PLAN[plan])


def audit(w, today: str = TODAY) -> dict:
    return selfcheck.self_audit(w.store.conn, today=today, force=True)


def agrees(w, r: dict, today: str = TODAY) -> None:
    """The weekly self-audit finds no money missed on the visit, and counts it apart where the item is done."""
    a = audit(w, today)
    gaps = [g for g in a.get("gaps") or [] if r["patient_control_number"][:9] in json.dumps(g)]
    assert not gaps and not a["rows"]["denials"].get("gap_n"), (gaps, a["rows"]["denials"])
    assert (a["rows"]["denials"].get("in_surgery_n") or 0) == (1 if r["work_state"] == "done" else 0), a["rows"]["denials"]


def missed(w, r: dict, today: str = TODAY) -> None:
    """Were the visit on no list, the audit would call it money missed: by its own reading no surgery's payment holds it."""
    w.store.conn.execute("DELETE FROM findings WHERE finding_id = ?", (r["finding_id"],))
    w.store.conn.commit()
    got = audit(w, today)["rows"]["denials"]
    assert got.get("gap_n") == 1 and not got.get("in_surgery_n"), got


def done(w, code: str, *said: str) -> dict:
    """The visit is closed as the surgery's own: its proof rows, its words, nothing to send, and how it goes back on the list."""
    r = item(w, code)
    assert (r["work_state"], r["state_rule"]) == ("done", surgery_package.RULE), (r["signal"], r["work_state"], r["state_rule"], r["state_basis"])
    assert "Nothing is owed" in r["state_basis"] and "press Started" in r["state_basis"] and len(r["state_basis"]) <= 300, r["state_basis"]
    assert not [x for x in said if x not in r["state_basis"]], r["state_basis"]
    rows = states.state_of(w.store.conn, r, today=TODAY)["evidence"]
    assert any(x["source"] == "835" and x["kind"] == "proof" for x in rows) and any(x["kind"] == "diagnosis" for x in rows), rows
    words, _nxt = step(w, r)
    assert words.startswith("Nothing to do") and "do not bill the patient" in words, words
    agrees(w, r)
    return r


def asks(w, code: str, cents: int, named: str, shows: str, *said: str, letter: str = "Modifier 25 identifies", argued: str = "") -> dict:
    """The visit names only what the surgery treated: it stays in Work now at its real price, and the list, the drawer and the packet say
    what the claim names (`named`), what the note has to show (`shows`) and to let it go where it does not. Nothing says that nothing is
    owed, and on no list the weekly check would call it missed."""
    r = item(w, code)
    assert (r["work_state"], r["expected_cents"], r["shortfall_cents"]) == ("work_now", cents, cents), (r["signal"], r["work_state"], r["state_rule"], r["state_basis"])
    assert not ev(r)[surgery_package.KEY].get("closes") and ev(r)[surgery_package.KEY]["own"], ev(r)[surgery_package.KEY]
    assert ("the claim names only what" in r["title"] or "the claim names no problem of its own" in r["title"]) and named in r["title"], r["title"]
    words, nxt = step(w, r)
    box = appeals.next_step(dict(r))
    assert nxt["expected_cents"] == cents, nxt
    for text in (words, box):
        assert "note" in text and named in text and shows in text and "let it go" in text.lower(), text
        assert not [x for x in ("nothing is owed", "owes nothing", "pre-op") if x in text.lower()], text
    assert not [x for x in said if x not in box], box
    paper = packet(r)["letter"]
    assert letter in paper and argued in paper and "[State the basis" not in paper, paper
    agrees(w, r)
    missed(w, r)
    return r


def stays(w, code: str, cents: int, named: str, *said: str) -> dict:
    """The visit stays in Work now at its real price; the list, the drawer and the packet name the diagnosis to read the note for."""
    r = item(w, code)
    assert (r["work_state"], r["expected_cents"]) == ("work_now", cents), (r["signal"], r["work_state"], r["state_rule"], r["state_basis"])
    assert named in r["title"], r["title"]
    words, nxt = step(w, r)
    box = appeals.next_step(dict(r))
    assert nxt["expected_cents"] == cents, nxt
    for text in (words, box):
        assert named in text and "note" in text and "let it go" in text.lower() and "57 is right" not in text, text
    assert not [x for x in said if x not in box], box
    letter = packet(r)["letter"]
    assert named in letter and "Modifier 57 identifies" not in letter and "[State the basis" not in letter, letter
    agrees(w, r)
    missed(w, r)
    return r


# ========================================================================================== a 90-day surgery planned before
@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("plan", ["humana", "medicare"])
@pytest.mark.parametrize("dx", [NOSE, f"{NOSE}, Z85.828, Z12.83"], ids=["the cancer alone", "with history and screening codes"])
def test_a_visit_with_57_on_a_flap_after_the_same_clinicians_biopsy_asks_when_it_was_decided(tmp_path, kind, plan, dx):
    """The biopsy came a month before the flap, and the visit names nothing but the cancer. It was closed as pre-op care, nothing owed; the
    archive says insurers paid 176 of the 243 such visits they answered again (30 Dec 2026). The note says when the flap was decided."""
    w = world(tmp_path, kind, plan, "99204", "14040")
    biopsied(w, plan, MONTH_AGO)
    w.remit([answer(plan, CLAIM, line("99204", "57", "CO*97", "N19"), line("14040"))], "20260421", **PLAN[plan])
    billed(w, (CLAIM, "99204", DAY, dx), (CLAIM, "14040", DAY, NOSE), (BIOPSY, "11102", MONTH_AGO, "D48.5"))
    run(w)
    way = "redetermination, with the note" if plan == "medicare" else "dispute the refusal with the note, as billed"
    instead = "a reopening" if plan == "medicare" else "on a corrected claim, or in the dispute where its limit has passed"
    r = asks(w, "99204", 16000, NOSE, "that the surgery was decided at this visit", "biopsy of Mar 2, 2026 (11102) came 30 days before", way,
             f"If it shows a separate problem instead, ask for modifier 25 in place of 57 ({instead}). If neither, let it go.",
             letter="Modifier 57 identifies", argued="The decision for it was made at this visit")
    assert (r["signal"], r["actionable"], r["state_rule"]) == ("EM_BUNDLED_MOD57_MAJOR", "appeal", "open"), r
    assert "Modifier 25" not in packet(r)["letter"] and "separate problem" not in packet(r)["letter"], packet(r)["letter"]
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("plan, way", [("humana", "send a corrected claim with modifier 25 on 99204, in place of 57"),
                                       ("medicare", "reopening that puts modifier 25 on 99204, in place of 57")])
def test_the_same_visit_with_another_problem_stays_at_its_price_with_one_step(tmp_path, kind, plan, way):
    """A second cancer, on the lip, is not what the flap on the nose treated: the visit is owed if the note shows it, with 25."""
    w = world(tmp_path, kind, plan, "99204", "14040")
    biopsied(w, plan, MONTH_AGO)
    w.remit([answer(plan, CLAIM, line("99204", "57", "CO*97", "N19"), line("14040"))], "20260421", **PLAN[plan])
    billed(w, (CLAIM, "99204", DAY, f"{NOSE}, {LIP}"), (CLAIM, "14040", DAY, NOSE))
    run(w)
    r = stays(w, "99204", 16000, LIP, way, "14040")
    assert (r["signal"], r["actionable"], r["state_rule"]) == ("EM_BUNDLED_MOD57_MAJOR", "correct_and_resubmit", "open"), r
    assert "modifier 25 on 99204" in packet(r)["corrected_claim_instructions"], packet(r)["corrected_claim_instructions"]
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("earlier, whose", [("99213", OTHERS), ("17313", OTHERS), ("11102", OTHERS), ("99213", NPI), ("17313", NPI)],
                         ids=["another's visit", "another's Mohs stage", "another's biopsy", "a visit of theirs", "a first Mohs stage of theirs"])
def test_what_does_not_show_the_same_clinician_planned_this_surgery_leaves_the_visit_its_decision(tmp_path, kind, earlier, whose):
    """The read of every claim (24 Dec 2026): a patient sent by a colleague who had seen or biopsied the same cancer meets the surgeon
    that day; a visit of the surgeon's own, or a stage with no biopsy of theirs before it, may have been another lesion's. The visit
    stays on the list as the decision (57)."""
    w = world(tmp_path, kind, "humana", "99213", "14040", "17313")
    before = line("99213", dos=SIX_AGO).replace("HC:99213", f"HC:{earlier}") if earlier == "11102" else line(earlier, dos=SIX_AGO)
    w.remit([answer("humana", OTHER, before, dos=SIX_AGO).replace(NPI, whose)], "20260410", **HUMANA)
    w.remit([answer("humana", CLAIM, line("99213", "57", "CO*97", "N19"), line("14040"))], "20260421", **HUMANA)
    billed(w, (OTHER, earlier, SIX_AGO, NOSE), (CLAIM, "99213", DAY, NOSE), (CLAIM, "14040", DAY, NOSE))
    run(w)
    r = item(w, "99213")
    assert (r["work_state"], r["expected_cents"], r["actionable"]) == ("work_now", 9000, "appeal") and "57" in r["title"], r
    assert surgery_package.KEY not in ev(r), ev(r)
    agrees(w, r)
    missed(w, r)
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("marks, whose, dx, planned", [("", NPI, NOSE, True), ("79", NPI, NOSE, False), ("", OTHERS, NOSE, False),
                                                      ("", NPI, KERATOSIS, False)],
                         ids=["the same cancer", "billed as unrelated (79)", "a colleague's excision", "an excision of something else"])
def test_a_flap_inside_the_follow_up_of_the_same_clinicians_excision_was_planned(tmp_path, kind, marks, whose, dx, planned):
    """The flap's diagnosis is the excision's of nine days before: it was planned there. 79 says the practice billed it as unrelated,
    and another clinician's surgery, or one for something else, planned nothing: the visit stays on the list."""
    w = world(tmp_path, kind, "humana", "99213", "11421", "14040")
    w.remit([answer("humana", OTHER, line("11421", dos=NINE_AGO), dos=NINE_AGO).replace(NPI, whose)], "20260410", **HUMANA)
    w.remit([answer("humana", CLAIM, line("99213", "57", "CO*97", "N19"), line("14040", marks))], "20260421", **HUMANA)
    billed(w, (OTHER, "11421", NINE_AGO, dx), (CLAIM, "14040", DAY, NOSE), (CLAIM, "99213", DAY, NOSE))
    run(w)
    if planned:
        asks(w, "99213", 9000, NOSE, "that the surgery was decided at this visit", "surgery of Mar 23, 2026 (11421) came 9 days before",
             letter="Modifier 57 identifies")
    else:
        r = item(w, "99213")
        assert (r["work_state"], r["expected_cents"]) == ("work_now", 9000) and surgery_package.KEY not in ev(r), (r["state_rule"], ev(r))
        agrees(w, r)
        missed(w, r)
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("place", ["24", "11"])
def test_a_visit_billed_from_the_surgery_center_is_no_sign_of_a_plan(tmp_path, kind, place):
    """A practice sees its patients where it operates too: 78 of 84 refused visits billed from the surgery center on the surgery's day
    were right to be worked (the read of every claim, 24 Dec 2026). The place says nothing about when the flap was decided."""
    w = world(tmp_path, kind, "humana", "99213", "14040")
    claim = answer("humana", CLAIM, line("99213", "57", "CO*97", "N19"), line("14040")).replace("*11~NM1*QC", f"*{place}~NM1*QC", 1)
    assert f"*{place}~NM1*QC" in claim
    w.remit([claim], "20260421", **HUMANA)
    billed(w, (CLAIM, "99213", DAY, NOSE), (CLAIM, "14040", DAY, NOSE))
    run(w)
    r = item(w, "99213")
    assert r["work_state"] == "work_now" and r["expected_cents"] > 0 and surgery_package.KEY not in ev(r), r
    agrees(w, r)
    missed(w, r)
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("marks, whose, ago, planned", [("58", NPI, SIX_AGO, True), ("79", NPI, SIX_AGO, False), ("58", OTHERS, SIX_AGO, False),
                                                       ("58", NPI, MONTH_AGO, False)],
                         ids=["a planned stage", "an unrelated surgery", "another's excision", "past the excision's ten days"])
def test_a_graft_billed_with_58_was_planned_at_the_excision(tmp_path, kind, marks, whose, ago, planned):
    """The practice's own 58 calls the graft a planned stage of the excision the same clinician did days before: the visit of that day
    decided nothing. 79 says it is unrelated, and an excision whose ten days are over, or a colleague's, leaves 58 with nothing to be
    a stage of. No diagnosis is on file: the claims alone say so."""
    w = world(tmp_path, kind, "humana", "99213", "14040", "11421")
    w.remit([answer("humana", OTHER, line("11421", dos=ago), dos=ago).replace(NPI, whose)], "20260410", **HUMANA)
    w.remit([answer("humana", CLAIM, line("99213", "57", "CO*97", "N19"), line("14040", marks))], "20260421", **HUMANA)
    run(w)
    r = item(w, "99213")
    if planned:
        assert (r["work_state"], r["state_rule"], r["shortfall_cents"]) == ("work_now", "open", 9000), (r["work_state"], r["state_rule"], r["state_basis"])
        assert "11421" in r["title"] and ev(r)["preop"]["staged"] is True, (r["title"], ev(r))
    else:
        assert r["work_state"] == "work_now" and "preop" not in ev(r), (r["state_rule"], ev(r))
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("ago, whose, beside, closes", [
    (SIX_AGO, NPI, "", True), (MONTH_AGO, NPI, "", False), (SIX_AGO, OTHERS, "", False), (SIX_AGO, NPI, "17311", False), (SIX_AGO, NPI, "11421", False), (SIX_AGO, NPI, "14040", False)],
    ids=["six days after their Mohs", "a month after it", "a colleague's Mohs", "another Mohs that day", "an excision that day", "a flap that day too"])
def test_a_graft_that_closes_the_same_clinicians_mohs_wound_was_planned_there(tmp_path, kind, ago, whose, beside, closes):
    """Mohs has no follow-up period, so no modifier says the graft of the next week is its second half. With nothing cut out that day the
    graft closes the wound that is there: the visit billed with 57 decided nothing. A month later, after a colleague's Mohs, or beside
    another lesion cut out that day, the visit may be the decision, and stays on the list."""
    w = world(tmp_path, kind, "humana", "99213", "15260", "17311", "14040", "11421")
    w.remit([answer("humana", OTHER, line("17311", dos=ago), dos=ago).replace(NPI, whose)], "20260410", **HUMANA)
    more = [line(beside, "59" if beside == "17311" else "")] if beside else []
    w.remit([answer("humana", CLAIM, line("99213", "57", "CO*97", "N19"), line("15260"), *more)], "20260421", **HUMANA)
    run(w)
    r = item(w, "99213")
    if closes:
        assert (r["work_state"], r["state_rule"], r["shortfall_cents"]) == ("work_now", "open", 9000), (r["work_state"], r["state_rule"], r["state_basis"])
        assert "17311" in r["title"] and ev(r)["preop"]["closes"] is True, (r["title"], ev(r))
    else:
        assert r["work_state"] == "work_now" and "preop" not in ev(r), (r["state_rule"], ev(r))
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("dx, held", [("C44.91", True), ("C44.92", False), ("C44.90", True), ("D04.9", False)],
                         ids=["the same kind, no site", "another kind", "no kind and no site", "a cancer in situ"])
def test_a_skin_cancer_with_no_site_is_the_surgerys_own_cancer_of_the_same_kind(tmp_path, kind, dx, held):
    """The visit is billed for a basal cell cancer of no named site, the flap for one on the nose: that names no other problem, so the page
    asks when the flap was decided. Another kind of cancer is another problem, and the page names it."""
    assert NOSE == "C44.311"
    w = world(tmp_path, kind, "humana", "99204", "14040")
    biopsied(w, "humana", MONTH_AGO)
    w.remit([answer("humana", CLAIM, line("99204", "57", "CO*97", "N19"), line("14040"))], "20260421", **HUMANA)
    billed(w, (CLAIM, "99204", DAY, dx), (CLAIM, "14040", DAY, NOSE))
    run(w)
    if held:
        asks(w, "99204", 16000, dx, "that the surgery was decided at this visit", letter="Modifier 57 identifies")
    else:
        stays(w, "99204", 16000, dx)
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_visit_the_day_before_a_planned_flap_reads_its_diagnoses_once_the_flap_is_paid(tmp_path, kind):
    """The flap is on another bill, the next day. While no payer has allowed it, the biopsy alone is named; then the diagnoses are too."""
    w = world(tmp_path, kind, "humana", "99204", "15576")
    biopsied(w, "humana", MONTH_AGO)
    w.remit([answer("humana", CLAIM, line("99204", "57", "CO*97", "N525"))], "20260421", **HUMANA)
    sent(w, tmp_path, "humana", OTHER, ("15576", ""), dos=NEXT)
    billed(w, (CLAIM, "99204", DAY, NOSE), (OTHER, "15576", NEXT, NOSE))
    run(w)
    r = item(w, "99204")
    assert (r["work_state"], r["state_rule"], r["shortfall_cents"]) == ("work_now", "open", 16000) and surgery_package.KEY not in ev(r), r
    assert "biopsy of Mar 2, 2026" in r["title"], r["title"]
    assert "If the same clinician's biopsy of Mar 2, 2026 (11102) made the decision, let it go." in step(w, r)[0], step(w, r)[0]
    w.remit([answer("humana", OTHER, line("15576", dos=NEXT), dos=NEXT)], "20260423", **HUMANA)
    run(w)
    asks(w, "99204", 16000, NOSE, "that the surgery was decided at this visit", "15576 of Apr 2, 2026", letter="Modifier 57 identifies")
    w.store.close()


# ================================================================================= inside a surgery's follow-up period
@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("marks", ["", "24", "25"])
@pytest.mark.parametrize("dx, own", [(NOSE, "note"), ("Z48.817", "aftercare"), (f"{NOSE}, Z48.817", "aftercare"), ("Z85.828", "note"),
                                     (f"{NOSE}, {KERATOSIS}", None)],
                         ids=["the cancer", "aftercare", "aftercare of the cancer", "a history of cancer", "another problem too"])
def test_a_visit_a_week_after_a_flap(tmp_path, kind, marks, dx, own):
    """Seven days after the flap by the same clinician. Billed as aftercare it is follow-up care, by the claim's own word. The cancer's code
    may be another cancer of the same site, so the note decides; and a problem the flap did not treat is named."""
    w = world(tmp_path, kind, "humana", "99213", "14040")
    w.remit([answer("humana", OTHER, line("14040", dos=WEEK_AGO), dos=WEEK_AGO)], "20260410", **HUMANA)
    w.remit([answer("humana", CLAIM, line("99213", marks, "CO*97", "M144"))], "20260421", **HUMANA)
    billed(w, (OTHER, "14040", WEEK_AGO, NOSE), (CLAIM, "99213", DAY, dx))
    run(w)
    if own == "aftercare":
        done(w, "99213", "follow-up care of the 14040 of Mar 25, 2026", "90-day period")
    elif own:
        r = asks(w, "99213", 9000, dx, "a problem or spot that surgery did not treat", "14040 of Mar 25, 2026", "90-day follow-up period",
                 "If not, let it go: follow-up care is in that surgery's payment.",
                 *(["dispute the refusal"] if marks == "24" else ["modifier 24 on 99213"]), letter="Modifier 24 identifies",
                 argued="[describe the separate problem], a problem apart from CPT 14040 of 2026-03-25, which modifier 24 says." + (
                     "" if marks == "24" else " The claim went out without modifier 24: we ask that the visit be reprocessed with it."))
        assert "modifier 25" not in appeals.next_step(dict(r)), appeals.next_step(dict(r))
    else:
        r = stays(w, "99213", 9000, KERATOSIS, "14040 of Mar 25, 2026", *(["dispute the refusal"] if marks == "24" else ["modifier 24 on 99213"]))
        assert not [x for x in ("modifier 25",) if x in appeals.next_step(dict(r))]
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("dx, own", [(NOSE, True), (f"{NOSE}, {KERATOSIS}", False)], ids=["the cancer", "another problem too"])
def test_a_visit_between_an_excision_and_its_flap(tmp_path, kind, dx, own):
    """The read's visit nine days after the same clinician's excision, on the day of the flap that closes it (one diagnosis): the note says
    whether the flap was decided there. Another problem needs 24 for the excision's follow-up period and 25 for the flap's day."""
    w = world(tmp_path, kind, "humana", "99213", "11421", "14040")
    w.remit([answer("humana", OTHER, line("11421", dos=NINE_AGO), dos=NINE_AGO)], "20260410", **HUMANA)
    w.remit([answer("humana", CLAIM, line("99213", "57", "CO*97", "N19"), line("14040"))], "20260421", **HUMANA)
    billed(w, (OTHER, "11421", NINE_AGO, NOSE), (CLAIM, "14040", DAY, NOSE), (CLAIM, "99213", DAY, dx))
    run(w)
    if own:
        asks(w, "99213", 9000, NOSE, "that the surgery was decided at this visit", "surgery of Mar 23, 2026 (11421)", letter="Modifier 57 identifies")
    else:
        stays(w, "99213", 9000, KERATOSIS, "send a corrected claim with modifiers 24 and 25 on 99213, in place of 57")
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("dos, dx, own", [(NINE_AGO, CYST, True), (NINE_AGO, f"{CYST}, L02.91", False), ("20260320", CYST, None)],
                         ids=["inside its 10 days", "an abscess elsewhere", "two days after they ended"])
def test_a_visit_after_a_cyst_was_drained(tmp_path, kind, dos, dx, own):
    """Nine days after, inside the 10-day period, a visit billed for a cyst may be about that one or another: the note decides. Twelve days
    after, no period covers it."""
    w = world(tmp_path, kind, "humana", "99213", "17110")
    w.remit([answer("humana", OTHER, line("17110", dos=dos).replace("HC:17110", "HC:10060"), dos=dos)], "20260410", **HUMANA)
    w.remit([answer("humana", CLAIM, line("99213", "", "CO*97", "N525"))], "20260421", **HUMANA)
    billed(w, (OTHER, "10060", dos, CYST), (CLAIM, "99213", DAY, dx))
    run(w)
    if own:
        asks(w, "99213", 9000, CYST, "a problem or spot that surgery did not treat", "10060 of Mar 23, 2026", "10-day follow-up period",
             "modifier 24 on 99213", letter="Modifier 24 identifies")
    elif own is False:
        stays(w, "99213", 9000, "L02.91", "modifier 24 on 99213")
    else:
        assert item(w, "99213")["work_state"] == "work_now" and surgery_package.KEY not in ev(item(w, "99213"))
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("plan, own", [("medicare", True), ("humana", True), ("anthem", False)])
def test_a_wounds_infection_is_the_surgerys_own_under_medicares_rules(tmp_path, kind, plan, own):
    """Medicare's surgery payment, and a Medicare Advantage plan's, holds the care of its complications; a commercial plan's may not,
    so a person reads the note."""
    w = world(tmp_path, kind, plan, "99213", "14040")
    w.remit([answer(plan, OTHER, line("14040", dos=WEEK_AGO), dos=WEEK_AGO)], "20260410", **PLAN[plan])
    w.remit([answer(plan, CLAIM, line("99213", "24", "CO*97", "M144"))], "20260421", **PLAN[plan])
    billed(w, (OTHER, "14040", WEEK_AGO, NOSE), (CLAIM, "99213", DAY, "T81.41XA"))
    run(w)
    if own:
        done(w, "99213")
    else:
        stays(w, "99213", 9000, "T81.41XA")
    w.store.close()


# ======================================================================================== beside a small procedure alone
@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("marks", ["25", "57", ""])
@pytest.mark.parametrize("code, treated, dx, own", [
    ("17110", WART, WART, WART), ("17000", KERATOSIS, KERATOSIS, KERATOSIS), ("17000", KERATOSIS, f"{KERATOSIS}, Z79.899", KERATOSIS),
    ("17110", WART, f"{WART}, {BENIGN}", False), ("17000", KERATOSIS, f"{KERATOSIS}, Z85.828", False), ("17110", WART, "Z79.899", False)],
    ids=["a wart", "one destruction", "and a long-term medicine", "another problem", "a skin exam after cancer", "a medicine alone"])
def test_a_visit_beside_a_small_procedure(tmp_path, kind, marks, code, treated, dx, own):
    """The decision to treat a wart is in the wart's payment. A visit the practice billed as that decision (57) is in it by its own word. One
    billed for the wart with 25, or with nothing, may have been more: other warts, a treatment of its own. The note decides, and insurers
    paid 84 of the 91 they answered again (the archive, 30 Dec 2026). Another diagnosis, or the history a full skin exam is billed for,
    is a reason for a visit of its own, with 25; so is a visit that shares no diagnosis with the procedure."""
    w = world(tmp_path, kind, "humana", "99213", code)
    w.remit([answer("humana", CLAIM, line("99213", marks, "CO*97", "N19"), line(code))], "20260421", **HUMANA)
    billed(w, (CLAIM, "99213", DAY, dx), (CLAIM, code, DAY, treated))
    run(w)
    if own and marks == "57":
        done(w, "99213", f"what the {code} of that day treated", "the decision to do it")
    elif own:
        r = asks(w, "99213", 9000, own, f"more than the decision to do the {code}", f"names only what the {code} of that day treated ({own})",
                 "If not, let it go: that decision is in the procedure's payment.", "dispute the refusal with the note, as billed" if marks == "25" else
                 "send a corrected claim with modifier 25 on 99213",
                 argued=f"The visit was more than the decision to perform CPT {code} of 2026-04-01: [describe the evaluation beyond that decision]")
        assert "Z79.899" not in r["title"] + appeals.next_step(dict(r)), r["title"]        # (a medicine they take is no problem of the visit)
    else:
        stays(w, "99213", 9000, dx.split(", ")[-1], "dispute the refusal with the note, as billed" if marks == "25" else
              "send a corrected claim with modifier 25 on 99213" + (", in place of 57" if marks == "57" else ""))
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("removed, dx, other", [(UNCERTAIN, MOLE, None), ("D49.2", f"{MOLE}, Z85.828", None), (UNCERTAIN, "C44.712", None),
                                                (UNCERTAIN, f"{MOLE}, {RASH}", RASH), (UNCERTAIN, RASH, RASH), (BENIGN, MOLE, MOLE)],
                         ids=["a mole", "unspecified, and history", "a cancer", "a rash too", "a rash alone", "a named lesion removed"])
def test_a_lesion_named_after_one_was_removed_as_uncertain_may_be_that_one(tmp_path, kind, removed, dx, other):
    """An excision goes out before the pathology report, as a growth of uncertain behaviour (D48.5). The visit six days later names a
    mole: the one removed, by the report's name, or another. No claim can tell, so the page must not say that the surgery did not treat
    it (the read of 29 Dec 2026): the note decides. A rash is another problem, and so is a mole where what was removed had its name."""
    w = world(tmp_path, kind, "humana", "99213", "11421")
    w.remit([answer("humana", OTHER, line("11421", dos=SIX_AGO), dos=SIX_AGO)], "20260410", **HUMANA)
    w.remit([answer("humana", CLAIM, line("99213", "24", "CO*97", "N525"))], "20260421", **HUMANA)
    billed(w, (OTHER, "11421", SIX_AGO, removed), (CLAIM, "99213", DAY, dx))
    run(w)
    r = item(w, "99213")
    if other:
        assert ev(r)[surgery_package.KEY]["other"] == [other], ev(r)[surgery_package.KEY]
        stays(w, "99213", 9000, other, "which the 11421 of Mar 26, 2026 did not treat")
    else:
        assert (r["work_state"], r["expected_cents"], ev(r)[surgery_package.KEY].get("unknown")) == ("work_now", 9000, "report"), ev(r)
        assert not surgery_package.of(r)
        words, _nxt = step(w, r)
        for text in (words, appeals.next_step(dict(r)) or "", r["title"]):
            assert "did not treat" not in text, text
        assert "note" in words and "let it go" in words.lower(), words
        agrees(w, r)
        missed(w, r)
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_visit_for_what_the_small_procedure_names_second_is_left_to_the_note(tmp_path, kind):
    """The keratosis destroyed is the 17000's first diagnosis, sun damage its second; the visit is billed for the sun damage alone. The
    read of every claim (24 Dec 2026): a coder reads the note first. The item stays on the list, with the words it had."""
    w = world(tmp_path, kind, "humana", "99212", "17000")
    w.remit([answer("humana", CLAIM, line("99212", "25", "CO*97", "N19"), line("17000"))], "20260421", **HUMANA)
    billed(w, (CLAIM, "99212", DAY, SUN), (CLAIM, "17000", DAY, f"{KERATOSIS}, {SUN}"))
    run(w)
    r = item(w, "99212")
    assert (r["work_state"], ev(r)[surgery_package.KEY].get("unknown")) == ("work_now", "second"), (r["state_rule"], ev(r))
    assert not surgery_package.of(r)
    words, _nxt = step(w, r)
    assert "note" in words, words
    agrees(w, r)
    missed(w, r)
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("marks", ["24,57", "25,57"])
def test_the_decision_for_a_small_procedure_beside_another_modifier(tmp_path, kind, marks):
    """24 (an unrelated problem) beside 57 names no problem the claim holds; 25 says the visit was more than that decision: the note decides."""
    w = world(tmp_path, kind, "humana", "99213", "17110")
    w.remit([answer("humana", CLAIM, line("99213", marks.replace(",", ":"), "CO*97", "N19"), line("17110"))], "20260421", **HUMANA)
    billed(w, (CLAIM, "99213", DAY, WART), (CLAIM, "17110", DAY, WART))
    run(w)
    r = item(w, "99213")
    assert (r["work_state"], bool(ev(r)[surgery_package.KEY].get("closes"))) == (("done", True) if "25" not in marks else ("work_now", False)), (r["signal"], r["state_basis"])
    agrees(w, r)
    if "25" in marks:
        missed(w, r)
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_57_beside_a_wart_the_day_before_a_flap_is_the_flaps_decision(tmp_path, kind):
    """The visit names only the wart destroyed that day, but a flap was done the next day: its 57 may be the decision for the flap, so no
    list closes it by its own word, and the weekly check would miss it."""
    w = world(tmp_path, kind, "humana", "99213", "14040", "17110")
    w.remit([answer("humana", CLAIM, line("99213", "57", "CO*97", "N19"), line("17110")), answer("humana", OTHER, line("14040", dos=NEXT), dos=NEXT)],
            "20260421", **HUMANA)
    billed(w, (CLAIM, "99213", DAY, WART), (CLAIM, "17110", DAY, WART), (OTHER, "14040", NEXT, NOSE))
    run(w)
    r = item(w, "99213")
    assert r["work_state"] == "work_now" and not (ev(r).get(surgery_package.KEY) or {}).get("closes"), (r["state_rule"], ev(r).get(surgery_package.KEY))
    agrees(w, r)
    missed(w, r)
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_57_beside_a_wart_no_payer_allowed_is_in_no_payment(tmp_path, kind):
    """The payer refused the wart's removal too: there is no payment for the visit to be part of."""
    w = world(tmp_path, kind, "humana", "99213", "17110")
    w.remit([answer("humana", CLAIM, line("99213", "57", "CO*97", "N19"), line("17110", "", "CO*197"))], "20260421", **HUMANA)
    billed(w, (CLAIM, "99213", DAY, WART), (CLAIM, "17110", DAY, WART))
    run(w)
    r = item(w, "99213")
    assert r["work_state"] == "work_now" and surgery_package.KEY not in ev(r), (r["state_rule"], ev(r).get(surgery_package.KEY))
    agrees(w, r)
    missed(w, r)
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_the_cancer_treated_that_day_is_no_reason_for_57(tmp_path, kind):
    """57 on the day of a Mohs stage alone (no 90-day period), the visit names only that cancer: the stage's own decision."""
    w = world(tmp_path, kind, "humana", "99204", "17313")
    w.remit([answer("humana", CLAIM, line("99204", "57", "CO*97", "N19"), line("17313"))], "20260421", **HUMANA)
    billed(w, (CLAIM, "99204", DAY, NOSE), (CLAIM, "17313", DAY, NOSE))
    run(w)
    assert item(w, "99204")["signal"] == "EM_BUNDLED_MOD57_MINOR"
    done(w, "99204")
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_flap_decided_that_day_keeps_the_visit_whatever_else_was_done(tmp_path, kind):
    """A Mohs stage and the flap the same day, planned by nothing before: the visit is the decision for the flap (57)."""
    w = world(tmp_path, kind, "humana", "99204", "17313", "14040")
    w.remit([answer("humana", CLAIM, line("99204", "57", "CO*97", "N19"), line("17313"), line("14040"))], "20260421", **HUMANA)
    billed(w, *((CLAIM, c, DAY, NOSE) for c in ("99204", "17313", "14040")))
    run(w)
    r = item(w, "99204")
    assert (r["work_state"], r["expected_cents"], r["signal"]) == ("work_now", 16000, "EM_BUNDLED_MOD57_MAJOR"), r
    assert surgery_package.KEY not in ev(r)
    agrees(w, r)
    missed(w, r)
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_flap_no_payer_allowed_yet_keeps_the_visit_beside_a_paid_wart(tmp_path, kind):
    """The visit may be the decision for the flap, which the payer refused too: the paid wart of that day settles nothing."""
    w = world(tmp_path, kind, "humana", "99213", "14040", "17110")
    w.remit([answer("humana", CLAIM, line("99213", "57", "CO*97", "N19"), line("14040", "", "CO*197"), line("17110"))], "20260421", **HUMANA)
    billed(w, (CLAIM, "99213", DAY, WART), (CLAIM, "17110", DAY, WART), (CLAIM, "14040", DAY, NOSE))
    run(w)
    r = item(w, "99213")
    assert r["work_state"] == "work_now" and surgery_package.KEY not in ev(r), (r["state_rule"], ev(r).get(surgery_package.KEY))
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("refused, remark", [("CO*97", "N19"), ("CO*96", "N180")])
@pytest.mark.parametrize("dx, side, own", [(NOSE, "", True), (NOSE, "LT", True), (NOSE, "RT", False), (f"{NOSE}, I87.2", "", False),
                                           (None, "", False)],
                         ids=["the wound", "on the same side", "on the other side", "a vein problem", "not on file"])
def test_a_strap_put_on_the_wound_of_the_days_surgery_is_in_its_payment(tmp_path, kind, refused, remark, dx, side, own):
    """The read's strapping rows (29580): the strap dresses the surgery's own wound. For another diagnosis, on the other side of the
    body, or with no diagnosis on file, the item keeps the words it had."""
    w = world(tmp_path, kind, "humana", "29580", "14040")
    w.remit([answer("humana", CLAIM, line("29580", "LT", refused, remark), line("14040", side))], "20260421", **HUMANA)
    billed(w, (CLAIM, "14040", DAY, NOSE), *([(CLAIM, "29580", DAY, dx)] if dx else []))
    run(w)
    if own:
        r = done(w, "29580", "dresses the wound of the 14040 of that day", "another site")
        assert r["signal"] == "PROCEDURE_BUNDLED", r["signal"]
    else:
        r = item(w, "29580")
        assert (r["signal"], r["work_state"], r["expected_cents"]) == ("PROCEDURE_BUNDLED", "work_now", r["expected_cents"]) and r["expected_cents"], r
        assert surgery_package.KEY not in ev(r) or ev(r)[surgery_package.KEY].get("unknown"), ev(r)
        agrees(w, r)
        missed(w, r)
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_strap_on_the_days_wound_inside_an_earlier_surgerys_period(tmp_path, kind):
    """The strap dresses the wound of the flap done that day, on the nose; the excision of six days before was on the lip."""
    w = world(tmp_path, kind, "humana", "29580", "14040", "11421")
    w.remit([answer("humana", THIRD, line("11421", dos=SIX_AGO), dos=SIX_AGO)], "20260412", **HUMANA)
    w.remit([answer("humana", CLAIM, line("29580", "", "CO*97", "N19"), line("14040"))], "20260421", **HUMANA)
    billed(w, (CLAIM, "29580", DAY, NOSE), (CLAIM, "14040", DAY, NOSE), (THIRD, "11421", SIX_AGO, LIP))
    run(w)
    done(w, "29580", "dresses the wound of the 14040 of that day")
    w.store.close()


# =================================================================================== two surgeries at once, and what the pages ask
@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("plan", ["humana", "medicare"])
@pytest.mark.parametrize("marks", ["24,57", "57"])
def test_a_visit_on_the_day_of_a_flap_inside_an_earlier_surgerys_period(tmp_path, kind, plan, marks):
    """The visit may have decided the flap (57), for a problem the lip's excision of the week before did not treat (24): the note has to show
    both, the letter argues both, and where the claim went out with 57 alone the 24 is what is added."""
    w = world(tmp_path, kind, plan, "99204", "14040", "11421")
    biopsied(w, plan, MONTH_AGO)
    w.remit([answer(plan, THIRD, line("11421", dos=SIX_AGO), dos=SIX_AGO)], "20260412", **PLAN[plan])
    w.remit([answer(plan, CLAIM, line("99204", marks.replace(",", ":"), "CO*97", "N19"), line("14040"))], "20260421", **PLAN[plan])
    billed(w, (CLAIM, "99204", DAY, NOSE), (CLAIM, "14040", DAY, NOSE), (THIRD, "11421", SIX_AGO, LIP))
    run(w)
    shows = "that the surgery was decided at this visit, for a problem the 11421 of Mar 26, 2026 did not treat"
    route = {("24,57", "humana"): "dispute the refusal with the note, as billed", ("24,57", "medicare"): "ask the Medicare contractor for a redetermination, with the note",
             ("57", "humana"): "send a corrected claim with modifier 24 on 99204, beside 57",
             ("57", "medicare"): "ask the Medicare contractor for a reopening that puts modifier 24 on 99204, beside 57"}[(marks, plan)]
    said, _nxt = step(w, item(w, "99204"))
    r = asks(w, "99204", 16000, NOSE, shows, route, "ask for modifier 25 in place of 57", letter="Modifier 57 identifies",
             argued="The visit also fell in the 10-day global period of CPT 11421 of 2026-03-26. It treated a problem unrelated to that surgery, which modifier 24 says.")
    assert r["actionable"] == ("appeal" if marks == "24,57" else "correct_and_resubmit"), r["actionable"]
    letter = packet(r)["letter"]
    assert f"99204-{marks} on the date of service above" in " ".join(letter.split()) and ("went out without modifier 24:" in letter) == (marks == "57"), letter
    if marks == "24,57":
        assert f"It shows {shows}: appeal to " in said and "for modifiers 24 and 57. It shows a separate problem instead: ask for modifier 25 in place of 57" in said, said
        assert "It shows neither: let it go with that reason" in said, said
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("plan, dx, closes", [
    ("humana", "Z48.817", True), ("humana", "Z48.817, C44.91", True),               # aftercare, with the surgery's own cancer (no site named)
    ("medicare", "T81.41XA, C44.91", True), ("humana", f"Z48.817, {NOSE}", True),
    ("humana", f"Z48.817, {KERATOSIS}", False), ("medicare", f"T81.41XA, {KERATOSIS}", False),      # and a spot the day's own 17000 treated
    ("humana", KERATOSIS, False)])
def test_aftercare_speaks_for_the_surgery_it_follows_never_for_the_days_small_procedure(tmp_path, kind, plan, dx, closes):
    w = world(tmp_path, kind, plan, "99213", "14040", "17000")
    w.remit([answer(plan, OTHER, line("14040", dos=WEEK_AGO), dos=WEEK_AGO)], "20260410", **PLAN[plan])
    w.remit([answer(plan, CLAIM, line("99213", "24:25", "CO*97", "M144"), line("17000"))], "20260421", **PLAN[plan])
    billed(w, (CLAIM, "99213", DAY, dx), (CLAIM, "17000", DAY, KERATOSIS), (OTHER, "14040", WEEK_AGO, NOSE))
    run(w)
    if closes:
        done(w, "99213", "is follow-up care of the 14040 of Mar 25, 2026")
    else:
        said, _nxt = step(w, item(w, "99213"))
        r = asks(w, "99213", 9000, KERATOSIS, "a problem or spot those surgeries did not treat",
                 "the claim names only what that surgery and the 17000 of that day treated", letter="Modifier 24 identifies")
        assert [(x["code"], bool(x.get("also"))) for x in ev(r)[surgery_package.KEY]["of"]] == [("14040", False), ("17000", True)], ev(r)[surgery_package.KEY]
        assert "for modifiers 24 and 25. It does not: let it go with that reason" in said, said
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("plan, closes", [("medicare", True), ("humana", True), ("anthem", False)])
def test_a_wounds_trouble_the_surgery_itself_was_for(tmp_path, kind, plan, closes):
    """The flap closed an opened wound, and the visit a week later names that wound. Medicare's rules (a Medicare Advantage plan's too) put
    a complication's care in the surgery's payment; under another plan's the diagnosis is only the surgery's own, and the note decides."""
    w = world(tmp_path, kind, plan, "99213", "14040")
    w.remit([answer(plan, OTHER, line("14040", dos=WEEK_AGO), dos=WEEK_AGO)], "20260410", **PLAN[plan])
    w.remit([answer(plan, CLAIM, line("99213", "24", "CO*97", "M144"))], "20260421", **PLAN[plan])
    billed(w, (CLAIM, "99213", DAY, "T81.31XA"), (OTHER, "14040", WEEK_AGO, "T81.31XA"))
    run(w)
    if closes:
        done(w, "99213", "is follow-up care of the 14040 of Mar 25, 2026")
    else:
        asks(w, "99213", 9000, "T81.31XA", "a problem or spot that surgery did not treat", letter="Modifier 24 identifies")
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("beside", [True, False], ids=["the flap on the claim", "the flap on another claim"])
def test_the_days_small_procedure_asks_for_25_only_where_the_claim_lacks_the_flap(tmp_path, kind, beside):
    """57 answers the flap. A payer that reads the claim with the wart's treatment alone asks for 25."""
    w = world(tmp_path, kind, "humana", "99204", "15576", "17110")
    biopsied(w, "humana", MONTH_AGO)
    flap, on = line("15576"), CLAIM if beside else OTHER
    w.remit([answer("humana", CLAIM, line("99204", "57", "CO*97", "N19"), line("17110"), *([flap] if beside else [])),
             *([] if beside else [answer("humana", OTHER, flap)])], "20260421", **HUMANA)
    billed(w, (CLAIM, "99204", DAY, NOSE), (CLAIM, "17110", DAY, WART), (on, "15576", DAY, NOSE))
    run(w)
    r = item(w, "99204")
    decided = "If it shows that the surgery was decided at this visit, "
    want = ((["57"], "appeal", decided + "dispute the refusal with the note, as billed.") if beside else
            (["25", "57"], "correct_and_resubmit", decided + "send a corrected claim with modifier 25 on 99204, beside 57."))
    assert (ev(r)[surgery_package.KEY]["needs"], r["actionable"]) == want[:2], r
    # (the wart's treatment is not named: the visit says nothing of the wart)
    assert want[2] in appeals.next_step(dict(r)) and "17110" not in appeals.next_step(dict(r)) + r["title"], appeals.next_step(dict(r))
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_aftercare_of_four_small_procedures_of_the_week_before(tmp_path, kind):
    """The page names three of them and the fourth beside them; the visit names what each one treated, and that it is aftercare."""
    w = world(tmp_path, kind, "humana", "99213", "11421", "12031", "17110", "17000")
    w.remit([answer("humana", OTHER, line("11421", dos=WEEK_AGO), line("12031", dos=WEEK_AGO), line("17110", dos=WEEK_AGO),
                    line("17000", dos=WEEK_AGO), dos=WEEK_AGO)], "20260410", **HUMANA)
    w.remit([answer("humana", CLAIM, line("99213", "24", "CO*97", "M144"))], "20260421", **HUMANA)
    billed(w, (CLAIM, "99213", DAY, f"Z48.817, {CYST}, {MOLE}, {WART}, {KERATOSIS}"), (OTHER, "11421", WEEK_AGO, CYST), (OTHER, "12031", WEEK_AGO, MOLE),
           (OTHER, "17110", WEEK_AGO, WART), (OTHER, "17000", WEEK_AGO, KERATOSIS))
    run(w)
    done(w, "99213", "is follow-up care of the")
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_aftercare_named_outside_any_surgerys_period_closes_nothing(tmp_path, kind):
    """The visit names aftercare and the wart treated that day, and no surgery on file has a period that covers it: 25 is on the claim, and
    the note says whether the visit was more than the decision to treat the wart."""
    w = world(tmp_path, kind, "humana", "99213", "17110")
    w.remit([answer("humana", CLAIM, line("99213", "25", "CO*97", "N19"), line("17110"))], "20260421", **HUMANA)
    billed(w, (CLAIM, "99213", DAY, f"{WART}, Z48.817"), (CLAIM, "17110", DAY, WART))
    run(w)
    asks(w, "99213", 9000, WART, "more than the decision to do the 17110")
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_of_two_earlier_surgeries_the_newest_is_the_one_the_note_is_read_for(tmp_path, kind):
    """The lip's excision of nine days before and the cyst's of six days before: each period covers the day the flap was decided."""
    w = world(tmp_path, kind, "humana", "99204", "14040", "11421", "17110")
    biopsied(w, "humana", MONTH_AGO)
    w.remit([answer("humana", OTHER, line("17110", dos=NINE_AGO), dos=NINE_AGO)], "20260411", **HUMANA)
    w.remit([answer("humana", THIRD, line("11421", dos=SIX_AGO), dos=SIX_AGO)], "20260412", **HUMANA)
    w.remit([answer("humana", CLAIM, line("99204", "24:57", "CO*97", "N19"), line("14040"))], "20260421", **HUMANA)
    billed(w, (CLAIM, "99204", DAY, NOSE), (CLAIM, "14040", DAY, NOSE), (OTHER, "17110", NINE_AGO, WART), (THIRD, "11421", SIX_AGO, CYST))
    run(w)
    asks(w, "99204", 16000, NOSE, "for a problem the 11421 of Mar 26, 2026 did not treat", letter="Modifier 57 identifies",
         argued="the 10-day global period of CPT 11421 of 2026-03-26")
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("marks, how, fixes", [
    ("57", "as billed (Medicare returned this one unprocessed)", "only if the note shows that the surgery was decided at this visit, bill the visit again as it was"),
    ("", "with modifier 57 on 99204 (Medicare returned this one unprocessed)", "only if the note shows that the surgery was decided at this visit, put modifier 57 on 99204")])
def test_a_visit_medicare_returned_goes_as_a_new_claim_whatever_the_note_shows(tmp_path, kind, marks, how, fixes):
    """Remark MA130: Medicare decided nothing, so no reopening and no appeal exists. The claim goes again as a new one, with the modifier the
    note supports."""
    w = world(tmp_path, kind, "medicare", "99204", "14040")
    biopsied(w, "medicare", MONTH_AGO)
    w.remit([answer("medicare", CLAIM, line("99204", marks, "CO*97", "MA130"), line("14040"))], "20260421", **PLAN["medicare"])
    billed(w, (CLAIM, "99204", DAY, NOSE), (CLAIM, "14040", DAY, NOSE))
    run(w)
    r = item(w, "99204")
    words, box = step(w, r)[0], appeals.next_step(dict(r))
    for text in (words, box):
        assert ("If it shows that the surgery was decided at this visit, send a new claim " + how in text
                and f"ask for modifier 25{' in place of 57' if marks else ''} (on a new claim)" in text and "If neither, let it go" in text), text
        assert "redetermination" not in text and "reopening" not in text, text
    assert fixes in words and "changes nothing" not in words, words
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("plan, how, last", [
    ("humana", "put modifier 57 on 99204, in place of 25", "; if it shows a separate problem instead, dispute the refusal as billed; if neither, let it go."),
    ("medicare", "a reopening that puts modifier 57 on 99204, in place of 25", ". If it shows a separate problem instead, dispute the refusal as billed. If neither, let it go.")])
def test_the_step_that_changes_the_claim_ends_with_when_to_let_it_go(tmp_path, kind, plan, how, last):
    """A visit billed with 25 on the day of a flap: the claim is changed only where the note shows the decision, and the drawer's first
    line says what else the note can show, as the list does."""
    w = world(tmp_path, kind, plan, "99204", "14040")
    biopsied(w, plan, MONTH_AGO)
    w.remit([answer(plan, CLAIM, line("99204", "25", "CO*97", "N19"), line("14040"))], "20260421", **PLAN[plan])
    billed(w, (CLAIM, "99204", DAY, NOSE), (CLAIM, "14040", DAY, NOSE))
    run(w)
    said, nxt = step(w, item(w, "99204"))
    assert how in nxt["action"] and nxt["action"].endswith(last), nxt["action"]
    r = asks(w, "99204", 16000, NOSE, "that the surgery was decided at this visit", letter="Modifier 57 identifies")
    assert r["actionable"] == "correct_and_resubmit", r["actionable"]
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("marks, adds, them", [("24", "modifier 25", "it"), ("", "modifiers 24 and 25", "them")])
def test_a_follow_up_visit_with_another_problem_that_lacks_25_has_one_route(tmp_path, kind, marks, adds, them):
    """24 was on the claim, a keratosis was treated that day, and the visit names the lip too: 25 is what the claim lacks, so the list and
    the drawer both say the corrected claim (the drawer said "appeal"). Billed with neither, both are added."""
    w = world(tmp_path, kind, "humana", "99213", "14040", "17000")
    w.remit([answer("humana", OTHER, line("14040", dos=WEEK_AGO), dos=WEEK_AGO)], "20260410", **HUMANA)
    w.remit([answer("humana", CLAIM, line("99213", marks, "CO*97", "M144"), line("17000"))], "20260421", **HUMANA)
    billed(w, (CLAIM, "99213", DAY, f"{NOSE}, {LIP}"), (CLAIM, "17000", DAY, KERATOSIS), (OTHER, "14040", WEEK_AGO, NOSE))
    run(w)
    r = item(w, "99213")
    said, nxt = step(w, r)
    assert r["actionable"] == "correct_and_resubmit" and f"send a corrected claim with {adds} on 99213" in appeals.next_step(dict(r)), r["actionable"]
    assert nxt["action"].startswith(f"Put {adds} on 99213, for {LIP}") and "ppeal to" not in nxt["action"], nxt["action"]
    assert f"evaluated and managed {LIP}, a problem apart from CPT 14040 of 2026-03-25, which modifiers 24 and 25 say. The claim went out without {adds}: " \
           f"we ask that the visit be reprocessed with {them}." in " ".join(packet(r)["letter"].split()), packet(r)["letter"]
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("case, why", [("care", "a surgery's own follow-up care is part of"), ("decision", "the decision to do a small procedure is part of"),
                                       ("dressing", "a strap or cast put on as the dressing of a surgery is part of")])
def test_what_is_closed_says_which_part_of_the_surgerys_payment_holds_it(tmp_path, kind, case, why):
    w = world(tmp_path, kind, "humana", "99213", "14040", "17110", "29580")
    code = "29580" if case == "dressing" else "99213"
    if case == "care":
        w.remit([answer("humana", OTHER, line("14040", dos=WEEK_AGO), dos=WEEK_AGO)], "20260410", **HUMANA)
        w.remit([answer("humana", CLAIM, line("99213", "24", "CO*97", "M144"))], "20260421", **HUMANA)
        billed(w, (CLAIM, "99213", DAY, "Z48.817"), (OTHER, "14040", WEEK_AGO, NOSE))
    elif case == "decision":
        w.remit([answer("humana", CLAIM, line("99213", "57", "CO*97", "N19"), line("17110"))], "20260421", **HUMANA)
        billed(w, (CLAIM, "99213", DAY, WART), (CLAIM, "17110", DAY, WART))
    else:
        w.remit([answer("humana", CLAIM, line("29580", "", "CO*97", "N19"), line("14040"))], "20260421", **HUMANA)
        billed(w, (CLAIM, "29580", DAY, NOSE), (CLAIM, "14040", DAY, NOSE))
    run(w)
    said, nxt = step(w, done(w, code))
    assert why in " ".join(nxt["steps"]), nxt["steps"]
    w.store.close()


# =================================================================================== what is not on file, and what a person does
@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("missing", ["the visit's", "the surgery's", "both"])
def test_with_no_diagnosis_on_file_the_biopsy_is_named_and_the_note_decides(tmp_path, kind, missing):
    """No export row for the visit, or none for the surgery while the visit names a problem: the diagnoses say nothing, and the run counts
    such visits apart. The title names the same clinician's biopsy, and the note says when the surgery was decided, at the visit's price."""
    w = world(tmp_path, kind, "humana", "99204", "14040")
    biopsied(w, "humana", MONTH_AGO)
    w.remit([answer("humana", CLAIM, line("99204", "57", "CO*97", "N19"), line("14040"))], "20260421", **HUMANA)
    billed(w, *([(CLAIM, "99204", DAY, NOSE)] if missing == "the surgery's" else []), *([(CLAIM, "14040", DAY, NOSE)] if missing == "the visit's" else []))
    run(w)
    r = item(w, "99204")
    assert (r["work_state"], r["state_rule"], r["shortfall_cents"]) == ("work_now", "open", 16000), r
    assert "biopsy of Mar 2, 2026 (11102)" in r["title"], r["title"]
    words, _nxt = step(w, r)
    assert "the decision for the 90-day procedure" in words and "was made at this visit" in words, words
    assert "If the same clinician's biopsy of Mar 2, 2026 (11102) made the decision, let it go." in words, words
    missed(w, r)
    got = json.loads(w.store.conn.execute("SELECT value FROM meta WHERE key = 'ema:wiring'").fetchone()[0])["counts"]
    assert (got.get("package_no_diagnosis"), got.get("package_own") or 0) == (1, 0), {k: v for k, v in got.items() if k.startswith("package")}
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_another_patients_surgery_holds_nothing(tmp_path, kind):
    """The flap a week before is a family member's, under the same member number."""
    w = world(tmp_path, kind, "humana", "99213", "14040")
    w.remit([answer("humana", OTHER, line("14040", dos=WEEK_AGO), dos=WEEK_AGO, who=("PATIENT961", "OTHER"))], "20260410", **HUMANA)
    w.remit([answer("humana", CLAIM, line("99213", "24", "CO*97", "M144"))], "20260421", **HUMANA)
    billed(w, (OTHER, "14040", WEEK_AGO, NOSE), (CLAIM, "99213", DAY, NOSE))
    run(w)
    r = item(w, "99213")
    assert r["work_state"] == "work_now" and surgery_package.KEY not in ev(r), r
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_person_puts_it_back_with_started_and_the_step_says_what_to_send(tmp_path, kind):
    """The note shows a separate problem: Started puts the item back in Work now at its price, and says what would be sent."""
    w = world(tmp_path, kind, "humana", "99213", "17110")
    w.remit([answer("humana", CLAIM, line("99213", "57", "CO*97", "N19"), line("17110"))], "20260421", **HUMANA)
    billed(w, (CLAIM, "99213", DAY, WART), (CLAIM, "17110", DAY, WART))
    run(w)
    r = done(w, "99213")
    assert actions.apply_status(w.store.conn, r["finding_id"], "in_progress", "the note shows a rash too", None, "Biller One",
                                "2099-05-20T15:00:00+00:00")
    w.store.conn.commit()
    at_once = step(w, [x for x in w.rows("finding_id=?", r["finding_id"])][0])[0]
    assert "modifier 25 on 99213, in place of 57" in at_once, at_once         # (the drawer has it before the next analysis)
    run(w)
    r = [x for x in w.rows("finding_id=?", r["finding_id"])][0]
    words, nxt = step(w, r)
    assert (r["work_state"], r["state_rule"], nxt["expected_cents"]) == ("work_now", "person_started", 9000), (r["work_state"], r["state_rule"])
    box = appeals.next_step(dict(r))
    for text in (words, box):
        assert "separate" in text and "modifier 25 on 99213, in place of 57" in text and WART in text, text
    w.store.close()


def test_a_title_names_the_modifiers_in_one_order_whatever_order_they_come_in():
    """The summary's reading hands them over as a set, which has no order of its own: the title stays the same from run to run."""
    marks = ["24", "25", "57", "AI", "GC", "Q6", "SA"]
    rec = {"own": False, "why": "after", "visit": ["L57.0"], "other": ["L57.0"], "needs": ["24"],
           "of": [{"code": "14040", "date": "2026-04-01", "days": 90}]}
    assert surgery_package.title("99213", set(marks), rec) == surgery_package.title("99213", marks, rec)
    assert surgery_package.title("99213", set(marks), rec).startswith("99213-24,25,57,AI,GC,Q6,SA ")


# =================================================================================== the same visit, written off in EMA by itself
def wrote_off(w, code: str, *, status: str = "paid", name: str = "HUMANA MEDICARE ADVANTAGE") -> None:
    """EMA's posting rule wrote the refused charge off on the day it posted the answer (`name`: its name for the plan), and calls the
    claim `status`."""
    from tests.test_audit_more_writeoffs import written_off
    grp, kind = selfcheck._group_kind(name, None)
    written_off(w.store.conn, 961, svc=iso(DAY), code=code, group=grp, kind=kind, payer=name, reasons=(("CO", "97", "other"),),
                charges=32000, written=32000, posted="2026-04-22", bill=CLAIM[:9], status_class=status)


def _after(tmp_path, kind, dx: str):
    """A flap a week before the visit, for the cancer of the nose; the visit billed with `dx`."""
    w = world(tmp_path, kind, "humana", "99204", "14040")
    w.remit([answer("humana", OTHER, line("14040", dos=WEEK_AGO), dos=WEEK_AGO)], "20260410", **HUMANA)
    w.remit([answer("humana", CLAIM, line("99204", "24", "CO*97", "M144"))], "20260421", **HUMANA)
    billed(w, (OTHER, "14040", WEEK_AGO, NOSE), (CLAIM, "99204", DAY, dx))
    run(w)
    return w


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("status", ["paid", "denied"])
@pytest.mark.parametrize("dx, own", [("Z48.817", True), (NOSE, False), (f"Z48.817, {LIP}", False)], ids=["aftercare", "the cancer", "aftercare and the lip"])
def test_a_visit_ema_wrote_off_by_itself_is_counted_apart_once(tmp_path, kind, status, dx, own):
    """EMA calls the claim paid, so the check's denial rule leaves the visit and its write-off rule reads it: 70 of the 110 services that
    rule called missed were visits refused as part of a surgery (30 Dec 2026). One billed as aftercare is set aside, once; any other is money
    missed where no list holds it."""
    w = _after(tmp_path, kind, dx)
    wrote_off(w, "99204", status=status)
    r = item(w, "99204")
    assert (r["work_state"] == "done") is own, r["state_rule"]
    for there in (True, False):                     # as the item stands, and were it on no list
        if not there:
            w.store.conn.execute("DELETE FROM findings WHERE finding_id = ?", (r["finding_id"],))
            w.store.conn.commit()
        got = audit(w)["rows"]["denials"]
        assert (got.get("in_surgery_n") or 0, got.get("gap_n") or 0) == ((1, 0) if own else (0, 0 if there else 1)), (there, got)
        assert (got.get("in_surgery_cents") or 0) == (16000 if own else 0), got
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_visit_both_rules_of_the_check_meet_is_counted_once(tmp_path, kind):
    """EMA files the plan under its company's name, so the write-off rule cannot tell that the denial rule has closed the service."""
    w = _after(tmp_path, kind, "Z48.817")
    wrote_off(w, "99204", status="denied", name="HUMANA")
    got = audit(w)["rows"]["denials"]
    assert (got.get("in_surgery_n"), got.get("in_surgery_cents"), got.get("gap_n") or 0) == (1, 16000, 0), got
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_visit_ema_wrote_off_that_a_person_works_is_on_the_list(tmp_path, kind):
    """A person read the note and put the visit back with Started: the check counts it with the lists' own money, never apart."""
    w = _after(tmp_path, kind, "Z48.817")
    wrote_off(w, "99204")
    r = item(w, "99204")
    assert actions.apply_status(w.store.conn, r["finding_id"], "in_progress", "the note shows a rash too", None, "Biller One", "2099-05-20T15:00:00+00:00")
    w.store.conn.commit()
    run(w)
    r = [x for x in w.rows("finding_id=?", r["finding_id"])][0]
    got = audit(w)["rows"]["denials"]
    assert r["work_state"] == "work_now" and not got.get("in_surgery_n") and not got.get("gap_n") and got.get("listed_n") == 1, (r["state_rule"], got)
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_past_its_window_nothing_is_counted(tmp_path, kind):
    """Nothing was owed then either: neither money missed, nor money past its window."""
    w = _after(tmp_path, kind, "Z48.817")
    wrote_off(w, "99204")
    got = audit(w, "2028-06-01")["rows"]["denials"]
    assert not [k for k in ("in_surgery_n", "gap_n", "past_window_n") if got.get(k)], got
    w.store.close()
