"""
The step an item shows is the one its payer's own answer asks for (remitwatch/answer_steps.py).

The read of 24 Dec 2026, the first 200 items of the billers' list each against its own rows, found items that did need work
under a step that was wrong for the answer: a refusal under a coverage policy told to check benefits and bill the patient, a
claim Medicare returned told to send a corrected claim, a claim sent to the wrong payer dated by that payer's appeal day, a
remark a biller has to look up. Each answer below is an invented item of its kind, told on the server's store and on the
dashboard's copy: the words it must say, and the ones it must not. Invented data only.
"""
from __future__ import annotations

import datetime as dt
import os
import shutil
import subprocess

import pytest

from remitwatch import answer_steps, appeals, insights, states, story
from tests import ema_fixtures as F
from tests.test_follow_up_nothing_sent import MA130
from tests.test_guard_a import send_837
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_states import P, charge, item, later, line_key, ln, load, pay, remit
from tests.test_story import _env, dashboard_copy, ledger  # noqa: F401  (fixtures, as the suite imports them)

D = dt.date
SERVICE = D(2026, 3, 2)
MED = dict(payer_name="KY MEDICARE TEST", payer_group="Medicare KY (CGS J15)", payer_kind="medicare")
INDIANA = dict(payer_name="IN MEDICARE TEST", payer_group="Medicare IN (WPS J8)", payer_kind="medicare")
RAILROAD = dict(payer_name="RAILROAD MEDICARE TEST", payer_group="Railroad Medicare", payer_kind="medicare")
HUM = dict(payer_name="HUMANA TEST", payer_group="Humana", payer_kind="medicare_advantage")
ANT = dict(payer_name="BLUE CROSS TEST", payer_group="Anthem / BCBS", payer_kind="commercial")
KYM = dict(payer_name="MEDICAID TEST", payer_group="Medicaid KY", payer_kind="medicaid")
REDETERMINATION = ("Medicare Part B: redetermination within 120 days of receipt of the remittance (42 CFR 405.942), which is presumed "
                   "received 5 days after its date (405.942(a)(1)), so the date shown is 125 days after the remittance")
HOSTS = ["server", "dashboard copy"]


def dd(n: int) -> str:
    return (SERVICE + dt.timedelta(days=n)).isoformat()


def refused(store, code: str, carc: str, rarc: str = "", *, payer: dict = HUM, signal: str, actionable: str = "review", mods: str | None = None,
            group: str = "CO", answers: tuple = (20,), claims=None, category: str = "denial", beside: tuple = (), deadline: str | None = None,
            basis: str = "the plan's window to dispute", freq: tuple = (), units: int = 1, **kw) -> str:
    """An item whose service the payer refused on each day of `answers` (days after the service), resting on the newest. beside:
    the claim's other lines. Returns the newest remittance's key."""
    rmk = [x for x in rarc.split(",") if x]
    cfi = {"medicare": "MB", "medicare_advantage": "16", "medicaid": "MC"}.get(payer["payer_kind"], "12")
    tk = None
    for i, n in enumerate(answers):
        line = ln(code, 210, 0, [(group, carc, 210)], svc=dd(0), lcn="1", rmk=rmk, mods=mods, units=units)
        tk = remit(store, trace=F.check_no(i + 1), paid_on=dd(n), payer=payer["payer_name"], claims=claims or [
            {"pcn": F.claim_id(1, sub=i), "status": "1", "cfi": cfi, "received": dd(n - 12), "pccn": f"PCN-{i}",
             "freq": (freq[i] if i < len(freq) else None), "lines": [line, *beside]}])
    if payer["payer_kind"] == "medicare" and basis == "the plan's window to dispute":
        basis = MA130 if "MA130" in rmk else REDETERMINATION
        deadline = deadline or (dd(365) if "MA130" in rmk else dd(answers[-1] + 125))
    item(store, signal=signal, category=category, carc=carc, carc_group=group, rarc=rarc or None, actionable=actionable, title="Denied",
         procedure_code=code, billed_code=code, modifiers=mods, charge_cents=21000, expected_cents=9900, shortfall_cents=9900,
         payment_date=dd(answers[-1]), service_date=dd(0), appeal_deadline=deadline or dd(answers[-1] + 180), deadline_basis=basis,
         line_key=line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk, **payer, **kw)
    return tk


def told(store, ledger, tmp_path, host: str, today: str) -> dict:
    """The item as its drawer tells it, on the server's store or on the dashboard's copy of it."""
    f = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    if host == "server":
        return story.explain(store.conn, "F1", ledger=ledger, today=today)
    st = states.states_of(store.conn, [f], today=today)["F1"]
    late = st.get("late_window") or {}
    store.conn.execute("UPDATE findings SET work_state=?, state_basis=?, state_rule=?, appeal_block=?, closes_on=?, late_kind=?, late_until=? "
                       "WHERE finding_id='F1'", (st["work_state"], st["state_basis"], st["rule"], st["appeal_block"],
                                                 (st.get("last_window") or {}).get("date"), late.get("process"), late.get("date")))
    store.conn.commit()
    mem = dashboard_copy(store, tmp_path)
    try:
        return story.explain(mem.conn, "F1", today=today)
    finally:
        mem.close()


def words(out: dict) -> str:
    """Everything the item's page tells a biller to do, with the sentence above it."""
    nx = out["next_step"]
    return " ".join([out["verdict"]["sentence"], nx["action"], *nx["steps"], *nx["needs"]])


def row_words(store) -> str:
    """What the item's row on the lists, the export and Ask say of it: its label, then what to do."""
    f = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    return f"{insights.what_happened(f)} | {appeals.next_step(f) or insights.SIGNAL_LABELS[f['signal']][1]}"


NOT_COVERED = ("Check benefits", "Not covered by this plan", "right payer")
KEEPS_79 = ["keeps 79", "takes 58", "repair or closure", "Check who did", "none is on file here"]
# name: (how the payer refused it, what the action has to say, what the whole page has to say, what it must not say)
ANSWERS = {
    # 0. no decision at all: the service was still under review, so there is nothing to correct or dispute yet (the reading of 29 Dec 2026)
    "a line still under review": (
        dict(code="99214", carc="133", group="OA", payer=ANT, signal="DENIED_OTHER"),
        ["Ask Anthem / BCBS for its decision on 99214", "it still had the service under review", "(OA-133)", "no answer since is on file"],
        ["the claim number it gave", "Do not send the claim again while it is under review"],
        ["refused", "send a corrected claim,", "missing or wrong", "not covered", "denied"]),
    "a claim still under review": (
        dict(code="99214", carc="133", group="OA", payer=ANT, signal="CLAIM_DENIED_UNPAID"),
        ["Ask Anthem / BCBS for its decision on 99214", "it still had the service under review", "(OA-133)", "no answer since is on file"],
        ["the claim number it gave", "Do not send the claim again while it is under review"],
        ["send a corrected claim,", "missing or wrong", "not covered"]),
    # 1. a decision under a coverage policy: the diagnosis against the policy, then a corrected claim or a dispute
    "a coverage policy at a Medicare Advantage plan": (
        dict(code="17000", carc="96", rarc="N115,N386", signal="DENIED_NONCOVERED"),
        ["Compare the diagnosis billed for 17000 with the coverage policy", "(CO-96 with N115 and N386)", "send a corrected claim", "dispute the denial"],
        ["L57.0", "let it go", "Do not bill the patient"], [*NOT_COVERED, "benign"]),
    "a coverage policy at Original Medicare": (
        dict(code="93970", carc="50", rarc="N115,N386", payer=MED, signal="DENIED_MEDICAL_NECESSITY", actionable="appeal"),
        ["coverage policy", "ask for a reopening", "file a redetermination"], ["swelling", "Medicare takes no corrected claims"],
        [*NOT_COVERED, "pathology report", "send a corrected claim"]),
    "a coverage policy on allergy tests": (
        dict(code="95044", carc="96", rarc="N115,N386", signal="DENIED_NONCOVERED"),
        ["Compare the diagnosis and the units billed for 95044"], ["how many units", "the test record"], NOT_COVERED),
    "routine foot care": (
        dict(code="11055", carc="96", rarc="N115,N386", signal="DENIED_NONCOVERED"),
        ["coverage policy"], ["Q7, Q8 or Q9", "a disease that makes it risky", "this one carries none"], NOT_COVERED),
    "wound preparation": (
        dict(code="15004", carc="96", rarc="N115,N386", signal="DENIED_NONCOVERED"),
        ["coverage policy"], ["the operative note", "the wound bed that was prepared"], NOT_COVERED),
    "a coverage policy at a payer that takes no appeal": (
        dict(code="17000", carc="96", rarc="N115", payer=KYM, signal="DENIED_NONCOVERED"),
        ["coverage policy", "send a corrected claim"], ["takes no appeal"], [*NOT_COVERED, "dispute the denial"]),
    # 2. a diagnosis remark decides, whatever reason stands beside it
    "a diagnosis remark beside 'not covered'": (
        dict(code="96405", carc="96", rarc="M76", signal="DENIED_NONCOVERED"),
        ["Correct the diagnosis for 96405 and send a corrected claim", "missing, incomplete or not valid"], ["If the diagnosis on the claim was already right"],
        NOT_COVERED),
    "a diagnosis not specific enough": (
        dict(code="99213", carc="16", rarc="M81", signal="DENIED_MISSING_INFO", actionable="correct_and_resubmit"),
        ["Correct the diagnosis for 99213", "not specific enough"], ["in full detail"], ["Supply what the remark asks for"]),
    "a further diagnosis not valid": (
        dict(code="17110", carc="16", rarc="M64", signal="DENIED_MISSING_INFO", actionable="correct_and_resubmit"),
        ["Correct the diagnosis for 17110", "one of the further diagnoses"], [], ["listed first", "Supply what the remark asks for"]),
    "a diagnosis Medicare did process": (
        dict(code="17110", carc="16", rarc="MA63", payer=MED, signal="DENIED_MISSING_INFO", actionable="correct_and_resubmit", deadline=dd(385),
             basis="Medicare Part B: clerical error reopening within 1 year of the remittance (42 CFR 405.980)"),
        ["Correct the diagnosis for 17110", "for a reopening"], ["listed first"], ["send a corrected claim", "You can still send a corrected claim"]),
    "a code that does not fit the diagnosis": (
        dict(code="17110", carc="11", rarc="N657", signal="DENIED_CODING", actionable="correct_and_resubmit"),
        ["Correct the diagnosis for 17110 (or the code itself)", "does not go with the procedure"], ["the code that fits the service"], []),
    # 3. what a remark asks for, in plain words
    "a drug's unit": (
        dict(code="J9190", carc="16", rarc="N816", signal="DENIED_MISSING_INFO", actionable="correct_and_resubmit"),
        ["Put the drug's NDC on the line of J9190", "the unit of measure of the drug's NDC is missing"], ["ML for a liquid"], ["Supply what the remark asks for"]),
    "a referring provider": (
        dict(code="97597", carc="16", rarc="N285,N286", signal="DENIED_MISSING_INFO", actionable="correct_and_resubmit"),
        ["Put the referring provider's full name and own NPI on the claim", "are missing or not valid (N285, N286)"], [], ["ordering"]),
    "a member ID": (
        dict(code="99213", carc="16", rarc="N382", signal="DENIED_MISSING_INFO", actionable="correct_and_resubmit"),
        ["Put the patient's current member ID on the claim"], ["eligibility check"], ["Supply what the remark asks for"]),
    "the clinician's NPI": (
        dict(code="99213", carc="16", rarc="N290", signal="DENIED_MISSING_INFO", actionable="correct_and_resubmit"),
        ["Put the name and own NPI of the clinician who did 99213 on the claim"], [], ["Supply what the remark asks for"]),
    "a drug's modifier": (
        dict(code="J3301", carc="16", rarc="N822", signal="DENIED_MISSING_MODIFIER", actionable="correct_and_resubmit"),
        ["Add JZ to J3301", "single-dose vial", "a modifier is missing (N822)"], ["J3301-JW"], ["that the remark names"]),
    "a visit's modifier nobody can name": (
        dict(code="99213", carc="16", rarc="N822", signal="DENIED_MISSING_MODIFIER", actionable="correct_and_resubmit"),
        ["Add or correct the modifier on 99213", "a modifier is missing (N822)"], ["does not say which", "25 for a visit on the day of a procedure"],
        ["that the remark names"]),
    "too many units": (
        dict(code="95044", carc="151", rarc="N362", signal="DENIED_FREQUENCY", actionable="appeal", units=80),
        ["Compare the units billed for 95044", "more than it accepts for one day"], ["the test record"], []),
    # 4. Medicare returned the claim: a new claim within the year, the missing item named
    "a claim returned for the other insurance": (
        dict(code="99213", carc="16", rarc="MA130,N245", payer=MED, signal="DENIED_MISSING_INFO", actionable="correct_and_resubmit"),
        ["Put the other plan's name", "send Medicare KY (CGS J15) a new claim by Mar 2, 2027", "without a decision (MA130)"],
        ["frequency 1", "A new claim can reach Medicare until Mar 2, 2027"], ["frequency 7", "still send a corrected claim", "for a reopening", "redetermination"]),
    "a claim returned for the patient's Medicare ID": (
        dict(code="99213", carc="16", rarc="MA130,N382", payer=MED, signal="DENIED_MISSING_INFO", actionable="correct_and_resubmit"),
        ["Put the patient's current Medicare ID on the claim", "a new claim by Mar 2, 2027"], [], ["frequency 7", "still send a corrected claim"]),
    "a claim returned for its procedure code, once refused for hospice": (
        dict(code="88305", carc="16", rarc="MA130,M20", payer=INDIANA, signal="DENIED_MISSING_INFO", actionable="correct_and_resubmit", mods="26,GW"),
        ["Check how 88305 was entered", "a new claim by Mar 2, 2027", "(M20)"], [], ["redetermination", "for a reopening", "frequency 7"]),
    # 6. a corrected claim's last day is never the dispute's
    "a corrected claim whose limit only the agreement gives": (
        dict(code="J9190", carc="16", rarc="N816", payer=ANT, signal="DENIED_MISSING_INFO", actionable="correct_and_resubmit", deadline=dd(20 + 730),
             basis="Anthem commercial: Claim Payment Reconsideration within two years of the EOP issue date"),
        ["Put the drug's NDC on the line of J9190", "then send a corrected claim"],
        ["is in the participation agreement and is not on file here", "the usual 90 days from the visit end on May 31, 2026"],
        ["corrected claim until Mar 21, 2028", "corrected claim until Mar 20, 2028"]),
    # 7. the wrong payer, and coverage that was not in effect
    "a plan that had ended": (
        dict(code="99213", carc="27", payer=ANT, group="PR", signal="DENIED_NONCOVERED"),
        ["Find the plan that covered the patient on Mar 2, 2026 and bill it", "its coverage had ended that day (PR-27)"],
        ["Original Medicare takes a claim until Mar 2, 2027", "No plan covered that day: bill the patient", "do not send it to the same plan again"],
        [*NOT_COVERED, "not the primary payer", "pays first"]),
    "a claim sent to the wrong payer": (
        dict(code="99213", carc="109", rarc="N418", payer=RAILROAD, signal="DENIED_NONCOVERED"),
        ["send it the claim", "covers only railroad retirees", "(CO-109 with N418)"],
        ["Nothing to appeal with Railroad Medicare", "Original Medicare takes a claim until Mar 2, 2027"],
        [*NOT_COVERED, "not the primary payer", "redetermination", "Jul 25, 2026"]),
    "a member the payer does not find": (
        dict(code="99213", carc="31", payer=ANT, signal="DENIED_NONCOVERED"),
        ["does not find them as its member (CO-31)"], ["name, birth date and member ID"], NOT_COVERED),
    # 8. hospice: Medicare itself, and a Medicare Advantage plan
    "hospice, refused by Medicare itself": (
        dict(code="99214", carc="B9", rarc="N90", payer=MED, signal="DENIED_NONCOVERED", mods="25"),
        ["if the visit had nothing to do with the terminal illness", "for a reopening to add modifier GW to 99214, by Jul 25, 2026"],
        ["the hospice pays for it", "Medicare takes one until Mar 22, 2027, but if it refuses, the appeal has to go in by Jul 25, 2026."],
        [*NOT_COVERED, "Bill Original Medicare"]),
    "hospice, refused by a Medicare Advantage plan": (
        dict(code="99214", carc="B9", signal="DENIED_NONCOVERED"),
        ["Bill Original Medicare by Mar 2, 2027", "modifier GW"], ["the hospice pays for it"], [*NOT_COVERED, "reopening"]),
    # 9. a document asked for: one wording in the verdict and in the step
    "a payer that asked for the medical record": (
        dict(code="36478", carc="252", rarc="M127", payer=ANT, group="PI", signal="DENIED_MISSING_INFO", actionable="correct_and_resubmit"),
        ["Send Anthem / BCBS the procedure note", "the ultrasound report", "conservative treatment", "it asked for the medical record", "(PI-252 with M127)"],
        ["The document can still go until", "It is not a corrected claim"], ["still send a corrected claim"]),
    "a payer that asked for the other insurer's answer": (
        dict(code="99213", carc="16", rarc="N4", signal="DENIED_MISSING_INFO", actionable="correct_and_resubmit"),
        ["Find out which plan Humana holds as the one that pays first, then send Humana that plan's EOB"], ["It is not a corrected claim"],
        ["Supply what the remark asks for", "still send a corrected claim"]),
    # 10. the payer pays the facility
    "a slide paid to the facility": (
        dict(code="88305", carc="97", rarc="M97", payer=MED, signal="PROCEDURE_BUNDLED", category="bundling", actionable="appeal"),
        ["whether the patient was staying in a hospital or nursing facility on Mar 2, 2026"], ["88305-26", "technical part", "a reopening"],
        ["distinct lesion", "Mohs", "NCCI"]),
    # 11. 79 on a code that repairs or closes nothing
    "79 refused on a biopsy": (
        dict(code="11102", carc="4", signal="DENIED_CODING", actionable="correct_and_resubmit", mods="79"),
        # (no surgery on file whose follow-up period covers the day: 79 answers nothing until one is found; the read of 24 Dec 2026)
        ["Look in the chart for an earlier surgery whose follow-up period", "none is on file here", "There is none: send 11102 without 79"],
        ["79 is right for a new lesion"], ["repair or closure", "still send a corrected claim", "Modifier 79 is right for a new lesion"]),
    # 12. a modifier of a surgery's follow-up period (58, 78, 79) on a service no such period covers: it comes off. Medicare returned every slide,
    # injection, planning code, vessel study and drug billed with 79, and paid each one sent again without it (the read of 29 Dec 2026)
    "79 refused on a frozen section": (
        dict(code="88331", carc="4", rarc="MA130", payer=MED, signal="DENIED_CODING", actionable="correct_and_resubmit", mods="79,59"),
        ["Take modifier 79 off 88331", "79 is for a procedure in a surgery's follow-up period", "a pathology or laboratory service is never in one", "a new claim by"],
        ["Leave 59 as it is"], [*KEEPS_79, "59 off"]),
    "79 on a frozen section, called a code that is not valid": (
        dict(code="88332", carc="16", rarc="M20", payer=MED, signal="DENIED_CODING", actionable="correct_and_resubmit", mods="79"),
        ["Take modifier 79 off 88332"], ["a pathology or laboratory service"], [*KEEPS_79, "Leave "]),
    "79 refused on treatment planning": (
        dict(code="77290", carc="4", signal="DENIED_CODING", actionable="correct_and_resubmit", mods="79"),
        ["Take modifier 79 off 77290", "an x-ray or radiation service is never in one"], ["a corrected claim"], KEEPS_79),
    "79 refused on an injection": (
        dict(code="96372", carc="4", rarc="MA130", payer=MED, signal="DENIED_CODING", actionable="correct_and_resubmit", mods="79,59"),
        ["Take modifier 79 off 96372", "the giving of a drug is never in one"], ["Leave 59 as it is"], KEEPS_79),
    "79 refused on a drug": (
        dict(code="J7345", carc="4", signal="DENIED_CODING", actionable="correct_and_resubmit", mods="79"),
        ["Take modifier 79 off J7345", "a drug or a supply is never in one"], ["JZ"], KEEPS_79),
    "58 refused on a slide": (
        dict(code="88305", carc="4", signal="DENIED_CODING", actionable="correct_and_resubmit", mods="58,26"),
        ["Take modifier 58 off 88305"], ["Leave 26 as it is"], KEEPS_79),
}


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("name", ANSWERS)
def test_the_step_is_the_one_the_answer_asks_for(store, ledger, tmp_path, name, host):
    kw, action, page, never = ANSWERS[name]
    refused(store, **kw)
    out = told(store, ledger, tmp_path, host, dd(60))
    assert out["state"]["work_state"] == "work_now", out["state"]
    act, all_ = out["next_step"]["action"], words(out)
    for w in action:
        assert w in act, (w, act)
    for w in page:
        assert w in all_, (w, all_)
    for w in never:
        assert w not in all_ and w not in row_words(store), (w, all_, row_words(store))
    # house style: no em dash, no date the way the store keeps it, no sentence ended twice
    assert not [x for x in ("\u2014", "2026-0", "2027-0", "..", " ,", " .") if x in all_], all_


@pytest.mark.parametrize("name", ANSWERS)
def test_the_row_says_the_same_in_a_sentence(store, name):
    """The row, the export and Ask say what the page says, from the item alone: never the signal's old general words."""
    kw, *_rest = ANSWERS[name]
    refused(store, **kw)
    f = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    line = answer_steps.one_line(f, dd(60))
    assert line and line.endswith(".") and len(line) < 330, line
    assert appeals.next_step(f) == answer_steps.one_line(f), appeals.next_step(f)
    assert line != insights.SIGNAL_LABELS[f["signal"]][1], line


def test_another_refusal_keeps_its_own_step(store, ledger, tmp_path):
    """A refusal none of these kinds covers keeps the step of its signal: a missing authorization, a visit bundled with 25."""
    refused(store, "17110", "197", signal="DENIED_AUTH", actionable="appeal")
    f = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    assert answer_steps.kind(f) is None and answer_steps.own(f) is None and answer_steps.label(f) is None
    assert "authorization" in told(store, ledger, tmp_path, "server", dd(60))["next_step"]["action"]


@pytest.mark.parametrize("host", HOSTS)
def test_past_the_agreements_usual_limit_the_dispute_carries_the_correction(store, ledger, tmp_path, host):
    """Rows 23 and 24: a drug's NDC unit missing at a payer whose corrected-claim limit only the agreement gives. The two-year
    day the page showed as that limit is the dispute's own. What changes on the claim goes on a corrected claim where the payer
    still takes one, and with the dispute where it does not (the comparison of 24 Dec 2026: the step said the dispute alone)."""
    refused(store, "J9190", "16", "N816", payer=ANT, signal="DENIED_MISSING_INFO", actionable="correct_and_resubmit", deadline=dd(20 + 730),
            basis="Anthem commercial: Claim Payment Reconsideration within two years of the EOP issue date")
    out = told(store, ledger, tmp_path, host, dd(200))
    act = out["next_step"]["action"]
    assert "Put the drug's NDC on the line of J9190" in act and "then send a corrected claim, or dispute the denial with it by Mar 2" in act, act
    assert "if Anthem / BCBS no longer takes one" in act and "corrected claim until" not in out["verdict"]["sentence"], out["verdict"]["sentence"]
    assert any("Ask first whether Anthem / BCBS still takes a corrected claim" in s for s in out["next_step"]["steps"]), out["next_step"]["steps"]


@pytest.mark.parametrize("host", HOSTS)
def test_past_medicares_year_for_a_wrong_payer_no_passed_day_is_shown(store, ledger, tmp_path, host):
    """Rows 190 and 194: the last day on the page had passed already."""
    refused(store, "99213", "27", payer=ANT, group="PR", signal="DENIED_NONCOVERED", answers=(340,), deadline=dd(700))
    out = told(store, ledger, tmp_path, host, dd(400))
    assert out["next_step"]["deadline"] is None, out["next_step"]["deadline"]
    assert "the year Original Medicare gives, the longest one, ended on Mar 2, 2027. Send it now, ask for an exception" in words(out), words(out)


@pytest.mark.parametrize("host", HOSTS)
def test_a_claim_returned_by_one_contractor_goes_to_the_one_ema_bills_now(store, ledger, tmp_path, host):
    """Row 97: Medicare in one state returned the slide's claim (MA114), and EMA's first payer is now the other state's."""
    refused(store, "88305", "16", "MA114,MA130", payer=INDIANA, signal="DENIED_MISSING_INFO", actionable="correct_and_resubmit")
    load(store, ledger, tmp_path, [charge(F.link_no(1), cpt="88305", amount=210, primary="KY MEDICARE TEST", payer="KY MEDICARE TEST",
                                          status="Denied"), later()])
    out = told(store, ledger, tmp_path, host, dd(60))
    act = out["next_step"]["action"]
    assert "send Medicare KY (CGS J15) a new claim by Mar 2, 2027" in act and "where the service was done" in act, act
    assert any("never to Medicare IN (WPS J8) again" in s and "none answered is on file here" in s for s in out["next_step"]["steps"]), out["next_step"]


@pytest.mark.parametrize("host", HOSTS)
def test_an_add_on_left_without_the_modifier_its_main_code_carries(store, ledger, tmp_path, host):
    """Row 67: Medicare paid 17000-59 and the day's biopsies, and refused 17003, billed without 59."""
    beside = (ln("17000", 180, 60, [("CO", "45", 120)], svc=dd(0), lcn="2", mods="59"),
              ln("11102", 190, 70, [("CO", "45", 120)], svc=dd(0), lcn="3", mods="59"))
    refused(store, "17003", "236", payer=MED, signal="ADDON_BUNDLED", category="bundling", actionable="appeal", beside=beside)
    out = told(store, ledger, tmp_path, host, dd(60))
    act = out["next_step"]["action"]
    assert "for a reopening to add modifier 59 to 17003" in act and "17000, the code it adds to, went out with 59 on the same claim" in act, act
    assert not [w for w in ("Mohs", "repairs", "distinct lesion") if w in words(out)], words(out)
    assert any("Appeal only if that is refused" in s for s in out["next_step"]["steps"]), out["next_step"]["steps"]


@pytest.mark.parametrize("host", HOSTS)
def test_a_plans_add_on_left_without_the_modifier_takes_a_corrected_claim(store, ledger, tmp_path, host):
    """Row 162: a commercial plan paid 17000-59 and refused 17003 beside 17110."""
    beside = (ln("17000", 180, 60, [("CO", "45", 120)], svc=dd(0), lcn="2", mods="59"), ln("17110", 190, 70, [("CO", "45", 120)], svc=dd(0), lcn="3"))
    refused(store, "17003", "97", "N19", signal="ADDON_BUNDLED", category="bundling", actionable="appeal", beside=beside)
    act = told(store, ledger, tmp_path, host, dd(60))["next_step"]["action"]
    assert act.startswith("Add modifier 59 to 17003 and send a corrected claim"), act


@pytest.mark.parametrize("host", HOSTS)
def test_a_slide_medicare_bundled_with_no_modifier_on_it_is_reopened_first(store, ledger, tmp_path, host):
    """Rows 30 and 31: two slides sent with no modifier beside biopsies that carried 59."""
    beside = (ln("11102", 190, 70, [("CO", "45", 120)], svc=dd(0), lcn="2", mods="59"),)
    refused(store, "88305", "236", payer=MED, signal="PROCEDURE_BUNDLED", category="bundling", actionable="appeal", beside=beside)
    out = told(store, ledger, tmp_path, host, dd(60))
    act = out["next_step"]["action"]
    assert "for a reopening to add modifier 59 or XS to 88305 if the note shows another lesion, site or specimen" in act, act
    assert any("Services on file that day besides it: 11102" in s for s in out["next_step"]["steps"]), out["next_step"]["steps"]


@pytest.mark.parametrize("host", HOSTS)
def test_a_slide_with_its_modifier_on_is_argued_by_its_specimen(store, ledger, tmp_path, host):
    """Point 11: the argument fits the code. A slide billed with 59 is a specimen of its own, never a lesion, a Mohs stage or
    a repair; a repair after Mohs keeps the words about Mohs."""
    beside = (ln("11102", 190, 70, [("CO", "45", 120)], svc=dd(0), lcn="2", mods="59"),)
    refused(store, "88305", "236", payer=MED, signal="PROCEDURE_BUNDLED", category="bundling", actionable="appeal", mods="59", beside=beside)
    all_ = words(told(store, ledger, tmp_path, host, dd(60)))
    assert "a specimen of its own" in all_ and "Mohs" not in all_ and "repairs" not in all_, all_


def test_the_words_about_mohs_stand_only_on_a_claim_with_mohs():
    f = dict(procedure_code="13132", signal="PROCEDURE_BUNDLED", evidence={"same_day_codes": ["17311"]})
    assert "Mohs stages" in answer_steps.separate_words(f, None)
    assert "Mohs" not in answer_steps.separate_words(dict(f, evidence={"same_day_codes": ["11102"]}), None)
    assert "Mohs" not in answer_steps.separate_words(dict(f, procedure_code="17000"), None)


@pytest.mark.parametrize("host", HOSTS)
def test_a_payment_the_payer_took_back_is_named_and_disputed(store, ledger, tmp_path, host):
    """Rows 60, 61, 129, 143 and 189: the payer paid the service, took the payment back and refused it. The page said it "was
    paid before this denial, which may be a duplicate or a second payer's answer"."""
    cl = {"pcn": F.claim_id(1), "cfi": "MB", "pccn": "PCN-A", "received": dd(5)}
    remit(store, trace=F.check_no(7), paid_on=dd(20), payer=MED["payer_name"], claims=[
        dict(cl, status="1", lines=[ln("11606", 410, 160, [("CO", "45", 250)], svc=dd(0), lcn="1")])])
    remit(store, trace=F.check_no(8), paid_on=dd(120), payer=MED["payer_name"], claims=[
        dict(cl, status="22", lines=[ln("11606", -410, -160, [("CO", "45", -250)], svc=dd(0), lcn="1")])])
    refused(store, "11606", "B15", payer=MED, signal="DENIED_OTHER", actionable="appeal", answers=(120,), claims=[
        dict(cl, status="1", lines=[ln("11606", 410, 0, [("CO", "B15", 410)], svc=dd(0), lcn="1")])])
    out = told(store, ledger, tmp_path, host, dd(150))
    says, act = out["verdict"]["sentence"], out["next_step"]["action"]
    for w in ("paid 11606 $160.00 on Mar 22, 2026", "took", "back on Jun 30, 2026"):
        assert w in says and w in act, (w, says, act)
    assert act.startswith("Ask Medicare KY (CGS J15) why it took its payment back, then file a redetermination by"), act
    assert not [w for w in ("duplicate", "second payer", "nobody has worked it", "never paid") if w in words(out)], words(out)


@pytest.mark.parametrize("host", HOSTS)
def test_a_payment_made_under_the_payers_other_name_is_still_the_one_it_took_back(store, ledger, tmp_path, host):
    """A row of the hand read of 29 Dec 2026: the plan's administrator paid the biopsy on a remittance under one of its names, then took that
    payment back and refused the line under the other. The page said "Check benefits: send it to the right payer". It paid this line, so the
    step asks it to restore the payment, and names the remittance to look for."""
    umr = dict(payer_name="UMR TEST", payer_group="UMR", payer_kind="commercial")
    cl = {"pcn": F.claim_id(1), "cfi": "12", "pccn": "PCN-A", "received": dd(5)}
    remit(store, trace=F.check_no(7), paid_on=dd(35), payer="WAUSAU TEST", claims=[
        dict(cl, status="1", lines=[ln("69100", 140, 37, [("CO", "45", 103)], svc=dd(0), lcn="1")])])
    refused(store, "69100", "96", "N130", payer=umr, signal="DENIED_NONCOVERED", group="PI", answers=(120,), claims=[
        dict(cl, status="1", lines=[ln("69100", 140, 0, [("PI", "96", 140)], svc=dd(0), lcn="1", rmk=["N130"])]),
        dict(cl, status="22", lines=[ln("69100", -140, -37, [("CO", "45", -103)], svc=dd(0), lcn="1")])])
    out = told(store, ledger, tmp_path, host, dd(150))
    says, act, all_ = out["verdict"]["sentence"], out["next_step"]["action"], words(out)
    assert act.startswith("Ask UMR why it took its payment back, then dispute the takeback by"), act
    for w in ("paid 69100 $37.00 on Apr 6, 2026 under the name UHC Integrated Services (Wausau)", "took the payment back on Jun 30, 2026 and refused it",
              "(PI-96)"):
        assert w in act and w in says, (w, act, says)
    assert "UHC Integrated Services (Wausau)'s remittance of Apr 6, 2026 that paid the line" in all_, all_
    assert not [w for w in (*NOT_COVERED, "bill the patient") if w in all_], all_


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("parts", [False, True], ids=["at once", "in parts"])
def test_a_refusal_paid_later_and_then_taken_back_is_no_longer_argued_as_the_old_refusal(store, ledger, tmp_path, host, parts):
    """Row 143: refused, paid on a later remittance, then taken back (at once, or in parts). The page argued the first refusal."""
    cl = {"pcn": F.claim_id(1), "cfi": "MB", "pccn": "PCN-A", "received": dd(5)}
    line = lambda paid, adj, sign=1: [ln("11606", 410 * sign, paid, adj, svc=dd(0), lcn="1")]  # noqa: E731
    refused(store, "11606", "97", payer=MED, signal="PROCEDURE_BUNDLED", actionable="appeal", group="CO", answers=(20,), claims=[
        dict(cl, status="1", lines=line(0, [("CO", "97", 410)]))])
    paid, gone = dict(cl, status="1", lines=line(160, [("CO", "45", 250)])), dict(cl, status="22", lines=line(-160, [("CO", "45", -250)], -1))
    remit(store, trace=F.check_no(7), paid_on=dd(60), payer=MED["payer_name"], claims=[
        dict(cl, status="22", lines=line(0, [("CO", "97", -410)], -1)), paid])
    if parts:
        remit(store, trace=F.check_no(8), paid_on=dd(110), payer=MED["payer_name"], claims=[gone, dict(cl, status="1", lines=line(60, [("CO", "45", 350)]))])
        remit(store, trace=F.check_no(9), paid_on=dd(120), payer=MED["payer_name"], claims=[
            dict(cl, status="22", lines=line(-60, [("CO", "45", -350)], -1)), dict(cl, status="1", lines=line(0, [("CO", "97", 410)]))])
    else:
        remit(store, trace=F.check_no(8), paid_on=dd(120), payer=MED["payer_name"], claims=[gone, dict(cl, status="1", lines=line(0, [("CO", "97", 410)]))])
    out = told(store, ledger, tmp_path, host, dd(130))
    says, act, why = out["verdict"]["sentence"], out["next_step"]["action"], out["state"]["state_basis"]
    for w in ("$160.00 on May 1, 2026", "in parts, the last of it on Jun 30, 2026" if parts else "back on Jun 30, 2026"):
        assert w in says and w in act and w in why, (w, says, act, why)
    assert act.startswith("Ask Medicare KY (CGS J15) why it took its payment back"), act
    # one last day on the whole page: the item's own, while it is ahead
    assert "by Jul 25, 2026" in act and "by Jul 25, 2026" in why, (act, why)
    assert "nobody has worked it" not in words(out) + why, words(out)


# the payer's own answers of one line, on the days after the visit: what it paid then (0: refused, below zero: the payment it took back)
PAID_AND_BACK = {
    "it paid more in between": ({20: [60], 60: [-60, 160], 120: [-160, 0]}, "paid 11606 $160.00 on May 1, 2026", "took the payment back on Jun 30, 2026 and refused it"),
    "it paid less, and undid that on the same day": ({20: [160], 120: [-160, 60, -60, 0]}, "paid 11606 $160.00 on Mar 22, 2026", "took the payment back on Jun 30, 2026 and refused it"),
    "it paid the same twice": ({20: [160], 60: [-160, 160], 120: [-160, 0]}, "paid 11606 $160.00 on Mar 22, 2026", "took the payment back on Jun 30, 2026 and refused it"),
    "it took it back in two steps": ({20: [160], 60: [-160, 60], 120: [-60, 0]}, "paid 11606 $160.00 on Mar 22, 2026",
                                     "took the payment back in parts, the last of it on Jun 30, 2026, and refused it"),
}


def answers_of_one_line(store, days: dict) -> None:
    """Medicare's answers of 11606 (charge $410.00), a remittance a day; the item rests on the newest, a refusal with CO-B15."""
    cl = {"pcn": F.claim_id(1), "cfi": "MB", "pccn": "PCN-A", "received": dd(5)}

    def one(cents: int, first: bool) -> dict:
        back = cents < 0 or first       # (a refusal it turned round before it paid)
        adj = [("CO", "45", 410 - abs(cents))] if cents else [("CO", "B15", 410)]
        return dict(cl, status="22" if back else "1", lines=[ln("11606", -410 if back else 410, cents, [(g, c, -a if back else a) for g, c, a in adj],
                                                                 svc=dd(0), lcn="1")])
    for i, (n, paid) in enumerate(days.items()):
        claims = [one(c, first=not c and k + 1 < len(paid)) for k, c in enumerate(paid)]
        if n < max(days):
            remit(store, trace=F.check_no(i + 3), paid_on=dd(n), payer=MED["payer_name"], claims=claims)
        else:
            refused(store, "11606", "B15", payer=MED, signal="DENIED_OTHER", actionable="appeal", answers=(n,), claims=[claims[-1], *claims[:-1]])


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("story_", PAID_AND_BACK)
def test_the_payment_taken_back_is_named_with_its_own_day(store, ledger, tmp_path, host, story_):
    """The page named the most the payer had paid with the day of its first payment, and called every line it paid two amounts for "taken back in
    parts", an answer it undid the day it gave it included (30 Dec 2026)."""
    days, paid, back = PAID_AND_BACK[story_]
    answers_of_one_line(store, days)
    out = told(store, ledger, tmp_path, host, dd(130))
    says, act = out["verdict"]["sentence"], out["next_step"]["action"]
    for w in (paid, back):
        assert w in says and w in act, (w, says, act)


@pytest.mark.parametrize("host", HOSTS)
def test_a_payment_undone_the_day_it_was_made_was_never_one(store, ledger, tmp_path, host):
    """Refused; later, on one day, paid, turned round and refused again. No money came, so nothing was taken back and nothing is to post."""
    answers_of_one_line(store, {20: [0], 120: [0, 160, -160, 0]})
    out = told(store, ledger, tmp_path, host, dd(130))
    assert not [w for w in ("taken back", "took the payment back", "takeback") if w in words(out)], words(out)


@pytest.mark.parametrize("host", HOSTS)
def test_a_whole_claim_taken_back_names_what_the_claim_was_paid(store, ledger, tmp_path, host):
    """Three services paid on one day, all taken back on one day and the claim refused: the verdict said the payer "paid the line" the largest of
    the three, and took it back "in parts" (one of two such pages of 30 Dec 2026)."""
    cl, paid = {"pcn": F.claim_id(1), "cfi": "12", "pccn": "PCN-A", "received": dd(5)}, {"99203": 49, "11102": 62, "11103": 67}
    lines = lambda sign, got, why: [ln(c, 210 * sign, sign * a if got else 0, [("CO", why, sign * (210 - (a if got else 0)))], svc=dd(0), lcn=str(i + 1))    # noqa: E731
                                    for i, (c, a) in enumerate(paid.items())]
    remit(store, trace=F.check_no(7), paid_on=dd(20), payer=ANT["payer_name"], claims=[dict(cl, status="1", lines=lines(1, True, "45"))])
    refused(store, "99203", "133", payer=ANT, signal="CLAIM_DENIED_UNPAID", actionable="appeal", answers=(120,),
            evidence={"unpaid": [[c, dd(0)] for c in paid], "codes": list(paid)}, claims=[
                dict(cl, status="4", lines=lines(1, False, "133")), dict(cl, status="22", lines=lines(-1, True, "45"))])
    store.conn.execute("UPDATE findings SET line_key=NULL, procedure_code=NULL, billed_code=NULL, charge_cents=63000 WHERE finding_id='F1'")
    store.conn.commit()
    says = told(store, ledger, tmp_path, host, dd(130))["verdict"]["sentence"]
    assert "paid the claim $178.00 on Mar 22, 2026, took the payment back on Jun 30, 2026 and refused it" in says, says


def kept_back(store, paid: str, paid_cents: int, paid_on: int, *, on: int, cents: int | None = None, payer: dict = MED, k: int = 9) -> dict:
    """A later check of the payer's, cut by a payment it had made on the remittance `paid` (a provider-level WO that names the claim), and what
    a run keeps of it on the item (detect._taken_back_detail). cents: what it kept, all of the payment unless said."""
    kept = paid_cents if cents is None else cents
    remit(store, trace=F.check_no(k), paid_on=dd(on), payer=payer["payer_name"], claims=[
        {"pcn": F.claim_id(9), "cfi": "MB", "lines": [ln("99212", 500, 400, [("CO", "45", 100)], svc=dd(1))]}],
        plb=[("WO", f"Q{F.claim_id(1)}/123456789012345", kept / 100)])
    return {"taken_back": {"date": dd(on), "cents": kept, "payer": payer["payer_name"], "reasons": ["WO"],
                           "paid": {"date": dd(paid_on), "cents": paid_cents, "claim": F.claim_id(1), "trace": F.check_no(7)}},
            "taken_back_lines": [line_key(store, paid)]}


def refused_paid_and_kept_back(store, change: str = "all of it") -> None:
    """Medicare refused 11606 on day 20 and paid it $160.00 on day 40; on day 60 another check of its was cut by that very payment."""
    cl = {"pcn": F.claim_id(1), "cfi": "MB", "pccn": "PCN-A", "received": dd(5)}
    paid = lambda n, k: remit(store, trace=F.check_no(k), paid_on=dd(n), payer=MED["payer_name"], claims=[      # noqa: E731
        dict(cl, status="1", lines=[ln("11606", 410, 160, [("CO", "45", 250)], svc=dd(0), lcn="1")])])
    tk = paid(40, 7)
    if change == "another payment stands":
        paid(45, 8)
    kept = kept_back(store, tk, 16000, 41 if change == "a payment of another day" else 40, on=60, cents=6000 if change == "a part of it" else None)
    refused(store, "11606", "B15", payer=MED, signal="DENIED_OTHER", actionable="appeal", answers=(20,), evidence=kept, claims=[
        dict(cl, status="1", lines=[ln("11606", 410, 0, [("CO", "B15", 410)], svc=dd(0), lcn="1")])])


@pytest.mark.parametrize("host", HOSTS)
def test_a_payment_a_later_check_kept_back_leaves_the_line_refused(store, ledger, tmp_path, host):
    """No answer of its own says that the money went back, and the page argued the line as never paid (four pages of the third comparison with
    the hand read, 25 Dec 2026)."""
    refused_paid_and_kept_back(store)
    out = told(store, ledger, tmp_path, host, dd(70))
    says, act, why = out["verdict"]["sentence"], out["next_step"]["action"], out["state"]["state_basis"]
    for w in ("paid 11606 $160.00 on Apr 11, 2026", "took the payment back on May 1, 2026 and left it refused"):
        assert w in says and w in act, (w, says, act)
    assert says.startswith("Paid, then taken back:") and act.startswith("Ask Medicare KY (CGS J15) why it took its payment back, then file a redetermination by"), act
    assert "took the payment back on May 1, 2026 and left it refused" in why, why
    assert not [w for w in ("nobody has worked it", "never paid", "duplicate") if w in words(out) + why], words(out)


@pytest.mark.parametrize("change", ["all of it", "a part of it", "a payment of another day", "another payment stands"])
def test_a_line_is_called_taken_back_only_where_none_of_its_payment_may_stand(store, change):
    refused_paid_and_kept_back(store, change)
    was, store.conn.row_factory = store.conn.row_factory, __import__("sqlite3").Row
    f = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    store.conn.row_factory = was
    got = answer_steps.taken_back(f, states.facts_of(store.conn, [f], today=dd(70))["F1"])
    assert bool(got) is (change == "all of it"), got
    assert not got or (got["kept"], got["paid"], got["on"], got["back_on"], got["since"]) == (True, 16000, dd(40), dd(60), True), got


@pytest.mark.parametrize("host", HOSTS)
def test_a_claim_sent_again_and_refused_the_same_way_says_so(store, ledger, tmp_path, host):
    """Rows 5, 7, 41, 46 and 139: "nobody has worked it" on a claim the payer had refused three times."""
    refused(store, "99213", "16", "M81", signal="DENIED_MISSING_INFO", actionable="correct_and_resubmit", answers=(20, 60, 100), freq=("1", "7", "7"))
    out = told(store, ledger, tmp_path, host, dd(110))
    assert "Humana has refused it 3 times the same way (Mar 22, 2026, May 1, 2026 and Jun 10, 2026)" in words(out), words(out)
    assert "nobody has worked it" not in words(out) and "nobody has worked it" not in out["state"]["state_basis"], out["state"]


@pytest.mark.parametrize("host", HOSTS)
def test_one_claim_answered_twice_was_not_sent_again(store, ledger, tmp_path, host):
    """The payer's own second answer to one claim (the same received day, the same claim number) is no resend."""
    line = [ln("99213", 210, 0, [("CO", "16", 210)], svc=dd(0), lcn="1", rmk=["M81"])]
    one = {"pcn": F.claim_id(1), "status": "1", "cfi": "16", "received": dd(5), "pccn": "PCN-A", "lines": line}
    refused(store, "99213", "16", "M81", signal="DENIED_MISSING_INFO", actionable="correct_and_resubmit", answers=(20, 60), claims=[one])
    assert "times the same way" not in words(told(store, ledger, tmp_path, host, dd(70)))


@pytest.mark.parametrize("host", HOSTS)
def test_an_answer_with_no_reason_and_no_row_reads_as_a_sentence(store, ledger, tmp_path, host):
    """Rows 42 and 192: "answered the denial , and EMA shows ..."."""
    refused(store, "99213", "16", signal="CLAIM_DENIED_UNPAID", actionable="appeal")
    store.conn.execute("UPDATE findings SET carc=NULL, line_key=NULL, claim_key=NULL, transaction_key=NULL WHERE finding_id='F1'")
    store.conn.commit()
    load(store, ledger, tmp_path, [charge(F.link_no(1)), pay(F.link_no(1), F.check_no(1), 0), later()])
    says = told(store, ledger, tmp_path, host, dd(60))["verdict"]["sentence"]
    assert "answered the denial" not in says and " ," not in says, says


def test_every_remark_the_step_names_has_its_official_meaning():
    """codes.RARC holds the meaning of every remark these steps speak of (the drawer shows it beside the code)."""
    from remitwatch.codes import RARC
    named = set(answer_steps.POLICY_RARCS) | set(answer_steps.DIAGNOSIS_WORDS) | set(answer_steps.DOCUMENT_WORDS) | set(answer_steps.MODIFIER_WORDS)
    named |= set(answer_steps.WRONG_PAYER_REMARKS) | {"M97", "MA130", "N4", "N362", "N421", "N657"}
    for _key, codes, _says, _fix in answer_steps._ASKS:
        named |= codes
    assert named
    missing = sorted(c for c in named if c not in RARC)
    assert not missing, missing


# ------------------------------------------------------------------------------------- coverage that was not in effect (7)
def _lapsed(store, ledger, tmp_path, *, sent_as: str | None) -> None:
    """The payer answered PR-27 (coverage ended) while EMA holds one other company's plan as the claim's first payer. sent_as:
    the plan's name on the claim file sent before the answer."""
    refused(store, "99214", "27", payer=ANT, signal="DENIED_COVERAGE_DATES", group="PR", evidence={"carc_group": "PR"})
    load(store, ledger, tmp_path, [charge(F.link_no(1), cpt="99214", amount=210), later()])
    store.conn.execute("UPDATE ema_lines SET primary_payer='HUMANA TEST', payer_group='Humana', payer_kind='medicare_advantage' WHERE link=?", (F.link_no(1),))
    if sent_as:
        send_837(store, day=dd(2), payer=sent_as, payer_id="PAYER1", code="99214")
    store.conn.commit()


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("sent_as", [None, "HUMANA TEST"], ids=["no claim file", "sent to the plan EMA holds"])
def test_coverage_not_in_effect_is_never_another_plan_pays_first(store, ledger, tmp_path, host, sent_as):
    """Rows 190 and 194: a plan's processor answered PR-27 to the claim sent to that plan, the only one EMA holds. The page
    called it a coordination of benefits (CO-22) and said to send the claim to the plan it had just gone to."""
    _lapsed(store, ledger, tmp_path, sent_as=sent_as)
    out = told(store, ledger, tmp_path, host, dd(60))
    st, nx, said = out["state"], out["next_step"], words(out)
    assert (st["rule"], nx["route"]) == ("rebill_covering_payer", "cob"), (st["rule"], nx["route"])
    held = "" if sent_as else " (EMA also holds Humana for them)"       # (the plan the claim went to is not named as the next one to try)
    assert nx["action"].startswith(f"Find the plan that covered the patient on Mar 2, 2026 and bill it{held}: Anthem / BCBS says its coverage had ended"), nx
    for wrong in ("pays first", "Coordination of benefits", "second payer", "not covered"):
        assert wrong not in said and wrong not in st["state_basis"], (wrong, said, st["state_basis"])
    assert "No plan covered that day: bill the patient" in said and "Mar 2, 2027" in said, said
    if sent_as:
        assert "send the claim to Humana" not in st["state_basis"] and "find the plan that was active that day" in st["state_basis"], st["state_basis"]
    else:
        assert "send the claim to Humana" in st["state_basis"], st["state_basis"]
    assert "window to dispute" not in out["verdict"]["sentence"] and "Sep 18, 2026" not in said, said        # (the refusing payer's own day)
    if sent_as:
        assert "itself went to Humana on Mar 4, 2026, the only plan EMA holds" in said and "do not send it there again" in said, said
    else:
        assert "EMA lists Humana: check whether it was active, and that this claim has not gone to it already" in said, said


def _not_medicares(store, ledger, tmp_path, second: str, *, first: str = "KY MEDICARE TEST", named: str = ""):
    """Medicare answered OA-109 (another payer's claim). EMA lists `first` before `second` for the visit; `named`: the plan the
    remittance itself gives as the right one."""
    refused(store, "99203", "109", payer=MED, signal="DENIED_NONCOVERED", group="OA", actionable="review", evidence={"carc_group": "OA"})
    load(store, ledger, tmp_path, [charge(F.link_no(1), cpt="99203", amount=210, payer=P["medicare"]), later()])
    store.conn.execute("UPDATE ema_lines SET primary_payer=?, secondary_payer=? WHERE link=?", (first, second, F.link_no(1)))
    if named:
        store.conn.execute("UPDATE claims SET corrected_payer_name=?", (named,))
    store.conn.commit()


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("second,sends", [("HOLLOWAY MUTUAL", False), ("TEST MEDIGAP LIFE", False), ("HUMANA TEST MEDICARE ADVANTAGE", True)],
                         ids=["an insurer behind Medicare", "a supplement", "a Medicare Advantage plan"])
def test_an_insurer_behind_medicare_never_takes_the_claim_medicare_refuses_as_anothers(store, ledger, tmp_path, host, second, sends):
    """The read of 24 Dec 2026: Medicare refused a visit as another payer's (OA-109), and the step sent the claim to the patient's
    Medicare Supplement, the only other insurer EMA lists. A plan that pays what Medicare leaves takes no claim first: the plan that
    stood in for Medicare that day has to be found. A Medicare Advantage plan EMA lists is that plan, whatever its place."""
    _not_medicares(store, ledger, tmp_path, second)
    out = told(store, ledger, tmp_path, host, dd(60))
    nx, said = out["next_step"], words(out)
    if sends:
        assert nx["action"].startswith("Send the claim to Humana Medicare Advantage: ") and "only behind Medicare" not in said, nx["action"]
        return
    name = states.name_words(second)
    assert nx["action"].startswith("Find the plan that covered the patient on Mar 2, 2026 and send it the claim: "), nx["action"]
    assert f"Send the claim to {name}" not in said, said
    assert f"EMA lists {name} only behind Medicare: it pays what Medicare leaves, and takes no claim first." in said, said


@pytest.mark.parametrize("named,plan", [("SOME PLAN UNKN", None), ("UNKNOWN", None), ("HOLLOWAY MUTUAL", "HOLLOWAY MUTUAL")])
def test_a_remittance_that_names_no_real_plan_names_none(store, ledger, tmp_path, named, plan):
    """A remittance's field for the right payer can say only that it does not know it."""
    _not_medicares(store, ledger, tmp_path, "", named=named)
    nx = told(store, ledger, tmp_path, "server", dd(60))["next_step"]
    assert nx["action"].startswith(f"Send the claim to {plan}: " if plan else "Find the plan that covered the patient on "), nx["action"]


# --------------------------------------------------------------------------------- the same words on the lists and the claim
def test_the_pages_name_a_refusal_by_its_payers_own_answer():
    """desk.js's row, Today's row, the claim's page (tests/said_row_check.js): `said` before the signal's label."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    here = os.path.dirname(os.path.abspath(__file__))
    r = subprocess.run([node, os.path.join(here, "said_row_check.js"), os.path.join(os.path.dirname(here), "remitwatch", "static")],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr


def client_of(store, tmp_path, monkeypatch, host: str):
    """The site over this store: the server's file, or the dashboard's copy a serverless host serves."""
    from fastapi.testclient import TestClient

    from remitwatch import api, cloud
    from remitwatch.state import LocalState
    from tests.test_work_again import _pin_day
    if host == "server":
        path = str(tmp_path / "site.sqlite")
        store.conn.execute("VACUUM INTO ?", (path,))
        monkeypatch.setattr(api, "DB_PATH", path)
    else:
        root = tmp_path / "state"
        cloud.save_serving(LocalState(str(root)), store.conn)
        monkeypatch.setenv("REMITWATCH_MODE", "serverless")
        monkeypatch.setenv("REMITWATCH_STATE_DIR", str(root))
        monkeypatch.setattr(cloud, "SERVING_COPY", cloud.ServingCopy())
    _pin_day(monkeypatch)
    monkeypatch.setattr(api, "SHOW_PHI", False)
    return TestClient(api.app)


SAID = {
    "a coverage policy": (dict(code="17000", carc="96", rarc="N115,N386", signal="DENIED_NONCOVERED"), "Refused under a coverage policy", "Coverage policy"),
    "the wrong payer": (dict(code="99213", carc="109", signal="DENIED_NONCOVERED", payer=RAILROAD), "Sent to the wrong payer", "Sent to the wrong payer"),
    "a plain refusal": (dict(code="99213", carc="96", signal="DENIED_NONCOVERED"), None, None),
}


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("name", sorted(SAID))
def test_the_lists_the_panel_and_the_claim_say_what_the_payer_answered(store, ledger, tmp_path, monkeypatch, host, name):
    """The API's rows: the Worklist's, the item's own and the whole claim's carry `said`; a refusal its signal words well has none."""
    kw, label, short = SAID[name]
    refused(store, **kw)
    store.conn.execute("UPDATE findings SET patient_control_number=?, work_state='work_now', state_rule='open' WHERE finding_id='F1'",
                       (F.claim_id(1, sub=0),))
    store.conn.commit()
    client = client_of(store, tmp_path, monkeypatch, host)
    row = next(r for r in client.get("/api/findings?limit=50").json()["items"] if r["finding_id"] == "F1")
    item_ = client.get("/api/findings/F1").json()["finding"]
    on_claim = next(r for r in client.get("/api/claims/view", headers={"X-Claim": F.claim_id(1, sub=0)}).json()["findings"] if r["finding_id"] == "F1")
    for got in (row, item_, on_claim):
        assert got.get("said") == ({"label": label, "short": short} if label else None), got.get("said")
    if label:
        assert "Not covered" not in client.get("/api/findings.csv?view=worklist").text


# ----------------------------------------------------------------------------------------------- the letter of the dispute
@pytest.mark.parametrize("carc, rarc, said", [("96", "N115,N386", "meet the coverage policy the plan cites (N115 and N386)"),
                                              ("50", "N386", "meet the coverage policy the plan cites (N386)"),
                                              ("96", None, "a covered benefit under the member's plan")], ids=["96 policy", "50 policy", "96 alone"])
def test_the_letter_argues_the_policy_the_payer_cites(carc, rarc, said):
    """A refusal under a coverage policy is answered with the policy's own criteria, never with "a covered benefit under the
    member's plan" and an invitation to bill the patient; a plain CO-96 keeps the plan's own exclusion."""
    f = {"finding_id": "F1", "signal": "DENIED_NONCOVERED" if carc == "96" else "DENIED_MEDICAL_NECESSITY", "category": "denial", "carc": carc, "rarc": rarc,
         "actionable": "review", "procedure_code": "17000", "billed_code": "17000", "payer_group": "Humana", "payer_name": "HUMANA TEST",
         "payer_kind": "medicare_advantage", "charge_cents": 21000, "expected_cents": 9900, "shortfall_cents": 9900, "service_date": dd(0),
         "payment_date": dd(20), "patient_control_number": F.claim_id(1), "evidence": {}}
    text = appeals.build_packet({"finding": f, "claim": {}, "lines": []})["letter"]
    assert said in text, text
    if rarc:
        assert "covered benefit" not in text and "may be billed" not in text, text
        with_note = appeals.build_packet({"finding": f, "claim": {}, "lines": []}, clinical=["Three scaly lesions on the scalp"])["letter"]
        assert "Three scaly lesions on the scalp" in with_note and "coverage policy" in with_note, with_note


# ------------------------------------------------------------------------ the other insurer's EOB: whose it is, where the files say it
@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("known", ["its remittance is on file", "EMA lists the plan", "EMA lists the plan, billed", "EMA lists the plan second",
                                   "no other plan is on file", "the refusal names it", "the refusal names it, billed", "the refusal names nobody"])
def test_the_other_insurers_eob_is_named_where_the_files_name_it(store, ledger, tmp_path, host, known):
    """A payer that asks for the other insurer's answer (MA04) as the second payer: the page named "the other insurer" above a step that knew
    Medicare had answered first, and on a claim with no other plan on file it asked for an EOB nobody has (the reading of 29 Dec 2026)."""
    refused(store, "99213", "252", "MA04", payer=ANT, signal="DENIED_MISSING_INFO", actionable="correct_and_resubmit", answers=(40,))
    if known == "its remittance is on file":
        remit(store, trace=F.check_no(8), paid_on=dd(12), payer=MED["payer_name"], claims=[
            {"pcn": F.claim_id(1), "status": "1", "cfi": "MB", "lines": [ln("99213", 180, 72, [("CO", "45", 90), ("PR", "2", 18)], svc=dd(0), lcn="1", allowed=90)]}])
    if known.startswith("the refusal names"):
        store.conn.execute("UPDATE claims SET corrected_payer_name = ?", ("PLAN TO CONFIRM" if known.endswith("nobody") else "AETNA",))
        if known.endswith("billed"):
            send_837(store, day=dd(4), payer="AETNA", payer_id="60054", code="99213", svc=dd(0))
        store.conn.commit()
    elif known != "no other plan is on file":
        one, two = (P["bcbs"], P["medicare"]) if known.endswith("second") else (P["medicare"], P["bcbs"])
        load(store, ledger, tmp_path, [charge(F.link_no(1), cpt="99213", amount=180, svc=SERVICE, primary=one, payer=one, secondary=two),
                                       later(posted=SERVICE + dt.timedelta(days=60))])
        if known.endswith("billed"):
            send_837(store, day=dd(4), payer=P["medicare"].upper(), payer_id="00000", code="99213", svc=dd(0))
        store.conn.execute("UPDATE findings SET ema_link = ?", (F.link_no(1),))
        store.conn.commit()
    out = told(store, ledger, tmp_path, host, dd(60))
    action, all_ = out["next_step"]["action"], words(out)
    if known == "its remittance is on file":
        assert action.startswith(f"Send Anthem / BCBS {MED['payer_group']}'s remittance of {states.day(dd(12))} (its EOB: what it allowed, paid and left)"), action
        assert "The patient has no other insurance" not in all_ and "the other insurer's EOB for this service" not in all_, all_
    elif known in ("EMA lists the plan", "EMA lists the plan, billed"):
        plan = P["medicare"]            # (EMA's own name for it)
        assert action.startswith(f"Send Anthem / BCBS {plan}'s EOB for this service (what it allowed, paid and left)"), action
        assert f"EMA lists {plan} as the plan that pays first" in action and "The patient had no cover with" in all_, all_
        assert (f"A claim file went to {plan} on {states.day(dd(4))} and no answer of it is on file here: ask it for its answer first." if known.endswith("billed") else
                f"No claim to {plan} is on file here: bill it first, and send its EOB when it answers.") in all_, all_
    elif known == "EMA lists the plan second":
        # the payer that refused got the claim first, and wants the EOB of a plan that was to pay after it: which one pays first is the question
        plan = P["medicare"]
        assert action.startswith(f"Settle which plan pays first, Anthem / BCBS or {plan}"), action
        assert f"{plan} pays first: send it the claim as the first payer by {states.day(dd(365))}" in all_ and "Anthem / BCBS pays first: the patient has to tell" in all_, all_
        assert "the other insurer's EOB for this service" not in all_ and "appeal packet" not in all_, all_
    elif known.startswith("the refusal names it"):
        assert action.startswith("Send Anthem / BCBS Aetna's EOB for this service (what it allowed, paid and left)"), action
        assert "its remittance names Aetna as the plan that pays first" in action and "The patient had no cover with Aetna that day" in all_, all_
        assert (f"A claim file went to Aetna on {states.day(dd(4))} and no answer of it is on file here: ask it for its answer first." if known.endswith("billed") else
                "No claim to Aetna is on file here: bill it first, and send its EOB when it answers.") in all_, all_
    else:
        assert action.startswith("Find out which plan Anthem / BCBS holds as the one that pays first, then send Anthem / BCBS that plan's EOB"), action
        assert "no other plan is on file here" in action and "bill that plan now, and send Anthem / BCBS its EOB when it answers" in all_, all_
