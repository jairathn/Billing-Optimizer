"""
A visit refused as part of a surgery: whether that surgery's own payment holds it, read from the diagnoses the practice billed
(the read of the billers' list against its raw rows, 24 Dec 2026).

- Every diagnosis of the visit is one the surgery treated, or names no problem (history, screening, aftercare): done, with the
  surgery's line, what planned it and the diagnoses as its proof, and how a person puts it back.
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
def test_a_visit_with_57_on_a_flap_planned_at_a_biopsy_is_done(tmp_path, kind, plan, dx):
    """The read's rows: the biopsy three weeks before planned the flap, and the visit names nothing but the cancer."""
    w = world(tmp_path, kind, plan, "99204", "14040")
    biopsied(w, plan, MONTH_AGO)
    w.remit([answer(plan, CLAIM, line("99204", "57", "CO*97", "N19"), line("14040"))], "20260421", **PLAN[plan])
    billed(w, (CLAIM, "99204", DAY, dx), (CLAIM, "14040", DAY, NOSE), (BIOPSY, "11102", MONTH_AGO, "D48.5"))
    run(w)
    done(w, "99204", "pre-op visit of the 90-day 14040 of that day", "biopsy of Mar 2, 2026")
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
        done(w, "99213", "pre-op visit of the 90-day 14040 of that day")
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
        assert (r["work_state"], r["state_rule"]) == ("done", states.PREOP_RULE), (r["work_state"], r["state_rule"], r["state_basis"])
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
        assert (r["work_state"], r["state_rule"]) == ("done", states.PREOP_RULE), (r["work_state"], r["state_rule"], r["state_basis"])
        assert "17311" in r["title"] and ev(r)["preop"]["closes"] is True, (r["title"], ev(r))
        rows = states.state_of(w.store.conn, r, today=TODAY)["evidence"]
        assert any("the graft closes the wound of it" in str(x) for x in rows), rows
    else:
        assert r["work_state"] == "work_now" and "preop" not in ev(r), (r["state_rule"], ev(r))
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("marks, whose, held", [("58", NPI, 1), ("", NPI, 0), ("58", OTHERS, 0)],
                         ids=["the same clinician's planned stage", "no 58", "a colleague's graft"])
def test_the_weekly_check_reads_58_as_the_same_clinicians_plan(tmp_path, kind, marks, whose, held):
    """The excision of six days before was for a cyst, the graft for a cancer of the nose: only the graft's own 58 says it was planned there, and
    only where the clinician of the visit billed it. With the item gone, the weekly check says the same by its own reading."""
    w = world(tmp_path, kind, "humana", "99213", "14040", "11421")
    w.remit([answer("humana", OTHER, line("11421", dos=SIX_AGO), dos=SIX_AGO)], "20260410", **HUMANA)
    w.remit([answer("humana", CLAIM, line("99213", "57", "CO*97", "N19"))], "20260421", **HUMANA)
    w.remit([answer("humana", THIRD, line("14040", marks)).replace(NPI, whose)], "20260422", **HUMANA)
    billed(w, (OTHER, "11421", SIX_AGO, CYST), (THIRD, "14040", DAY, NOSE), (CLAIM, "99213", DAY, NOSE))
    run(w)
    w.store.conn.execute("DELETE FROM findings")
    w.store.conn.commit()
    got = audit(w)["rows"]["denials"]
    assert (got.get("in_surgery_n") or 0, got.get("gap_n") or 0) == (held, 1 - held), got
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("dx, held", [("C44.91", True), ("C44.92", False), ("C44.90", True), ("D04.9", False)],
                         ids=["the same kind, no site", "another kind", "no kind and no site", "a cancer in situ"])
def test_a_skin_cancer_with_no_site_is_the_surgerys_own_cancer_of_the_same_kind(tmp_path, kind, dx, held):
    """The visit is billed for a basal cell cancer of no named site, the flap for one on the nose: that names no other problem."""
    assert NOSE == "C44.311"
    w = world(tmp_path, kind, "humana", "99204", "14040")
    biopsied(w, "humana", MONTH_AGO)
    w.remit([answer("humana", CLAIM, line("99204", "57", "CO*97", "N19"), line("14040"))], "20260421", **HUMANA)
    billed(w, (CLAIM, "99204", DAY, dx), (CLAIM, "14040", DAY, NOSE))
    run(w)
    if held:
        done(w, "99204", "pre-op visit of the 90-day 14040 of that day")
    else:
        stays(w, "99204", 16000, dx)
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_visit_the_day_before_a_planned_flap_is_done_and_not_before_the_flap_is_paid(tmp_path, kind):
    """The flap is on another bill, the next day. While no payer has allowed it, its payment holds nothing: the item stays."""
    w = world(tmp_path, kind, "humana", "99204", "15576")
    biopsied(w, "humana", MONTH_AGO)
    w.remit([answer("humana", CLAIM, line("99204", "57", "CO*97", "N525"))], "20260421", **HUMANA)
    sent(w, tmp_path, "humana", OTHER, ("15576", ""), dos=NEXT)
    billed(w, (CLAIM, "99204", DAY, NOSE), (OTHER, "15576", NEXT, NOSE))
    run(w)
    assert item(w, "99204")["state_rule"] == "preop_visit"
    w.remit([answer("humana", OTHER, line("15576", dos=NEXT), dos=NEXT)], "20260423", **HUMANA)
    run(w)
    done(w, "99204", "15576 of Apr 2, 2026")
    w.store.close()


# ================================================================================= inside a surgery's follow-up period
@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("marks", ["", "24", "25"])
@pytest.mark.parametrize("dx, own", [(NOSE, True), ("Z48.817", True), (f"{NOSE}, {KERATOSIS}", False)],
                         ids=["the cancer", "aftercare", "another problem too"])
def test_a_visit_a_week_after_a_flap(tmp_path, kind, marks, dx, own):
    """Seven days after the flap by the same clinician: follow-up care, unless the visit names a problem the flap did not treat."""
    w = world(tmp_path, kind, "humana", "99213", "14040")
    w.remit([answer("humana", OTHER, line("14040", dos=WEEK_AGO), dos=WEEK_AGO)], "20260410", **HUMANA)
    w.remit([answer("humana", CLAIM, line("99213", marks, "CO*97", "M144"))], "20260421", **HUMANA)
    billed(w, (OTHER, "14040", WEEK_AGO, NOSE), (CLAIM, "99213", DAY, dx))
    run(w)
    if own:
        done(w, "99213", "follow-up care of the 14040 of Mar 25, 2026", "90-day period")
    else:
        r = stays(w, "99213", 9000, KERATOSIS, "14040 of Mar 25, 2026", *(["dispute the refusal"] if marks == "24" else ["modifier 24 on 99213"]))
        assert not [x for x in ("modifier 25",) if x in appeals.next_step(dict(r))]
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("dx, own", [(NOSE, True), (f"{NOSE}, {KERATOSIS}", False)], ids=["the cancer", "another problem too"])
def test_a_visit_between_an_excision_and_its_flap(tmp_path, kind, dx, own):
    """The read's visit nine days after the same clinician's excision, on the day of the flap that closes it (one diagnosis): both
    surgeries hold it. Another problem needs 24 for the excision's follow-up period and 25 for the flap's day."""
    w = world(tmp_path, kind, "humana", "99213", "11421", "14040")
    w.remit([answer("humana", OTHER, line("11421", dos=NINE_AGO), dos=NINE_AGO)], "20260410", **HUMANA)
    w.remit([answer("humana", CLAIM, line("99213", "57", "CO*97", "N19"), line("14040"))], "20260421", **HUMANA)
    billed(w, (OTHER, "11421", NINE_AGO, NOSE), (CLAIM, "14040", DAY, NOSE), (CLAIM, "99213", DAY, dx))
    run(w)
    if own:
        done(w, "99213", "pre-op visit of the 90-day 14040 of that day")
    else:
        stays(w, "99213", 9000, KERATOSIS, "send a corrected claim with modifier 24 and 25 on 99213, in place of 57")
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("dos, dx, own", [(NINE_AGO, CYST, True), (NINE_AGO, f"{CYST}, L02.91", False), ("20260320", CYST, None)],
                         ids=["inside its 10 days", "an abscess elsewhere", "two days after they ended"])
def test_a_visit_after_a_cyst_was_drained(tmp_path, kind, dos, dx, own):
    """A 10-day period holds the visit for the same cyst nine days after, and none twelve days after."""
    w = world(tmp_path, kind, "humana", "99213", "17110")
    w.remit([answer("humana", OTHER, line("17110", dos=dos).replace("HC:17110", "HC:10060"), dos=dos)], "20260410", **HUMANA)
    w.remit([answer("humana", CLAIM, line("99213", "", "CO*97", "N525"))], "20260421", **HUMANA)
    billed(w, (OTHER, "10060", dos, CYST), (CLAIM, "99213", DAY, dx))
    run(w)
    if own:
        done(w, "99213", "10060 of Mar 23, 2026", "10-day period")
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
    ("17110", WART, WART, True), ("17000", KERATOSIS, KERATOSIS, True), ("17000", KERATOSIS, f"{KERATOSIS}, Z79.899", True),
    ("17110", WART, f"{WART}, {BENIGN}", False), ("17000", KERATOSIS, f"{KERATOSIS}, Z85.828", False), ("17110", WART, "Z79.899", False)],
    ids=["a wart", "one destruction", "and a long-term medicine", "another problem", "a skin exam after cancer", "a medicine alone"])
def test_a_visit_beside_a_small_procedure(tmp_path, kind, marks, code, treated, dx, own):
    """The decision to treat a wart is in the wart's payment. Another diagnosis, or the history a full skin exam is billed for, is a
    reason for a visit of its own, with 25; so is a visit that shares no diagnosis with the procedure."""
    w = world(tmp_path, kind, "humana", "99213", code)
    w.remit([answer("humana", CLAIM, line("99213", marks, "CO*97", "N19"), line(code))], "20260421", **HUMANA)
    billed(w, (CLAIM, "99213", DAY, dx), (CLAIM, code, DAY, treated))
    run(w)
    if own:
        done(w, "99213", f"what the {code} of that day treated")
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


# =================================================================================== what is not on file, and what a person does
@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("missing", ["the visit's", "the surgery's", "both"])
def test_with_no_diagnosis_on_file_the_biopsy_alone_decides_as_before(tmp_path, kind, missing):
    """No export row for the visit, or none for the surgery while the visit names a problem: the diagnoses say nothing, the run counts
    such visits apart, and the same clinician's biopsy decides (states.PREOP_RULE), at $0."""
    w = world(tmp_path, kind, "humana", "99204", "14040")
    biopsied(w, "humana", MONTH_AGO)
    w.remit([answer("humana", CLAIM, line("99204", "57", "CO*97", "N19"), line("14040"))], "20260421", **HUMANA)
    billed(w, *([(CLAIM, "99204", DAY, NOSE)] if missing == "the surgery's" else []), *([(CLAIM, "14040", DAY, NOSE)] if missing == "the visit's" else []))
    run(w)
    r = item(w, "99204")
    assert (r["work_state"], r["state_rule"], r["shortfall_cents"]) == ("done", states.PREOP_RULE, 0), r
    assert "biopsy" in r["state_basis"] and "press Started" in r["state_basis"], r["state_basis"]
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
