"""
The words of claims nobody answered, of refusals over enrollment, coverage and the patient, and of late filing (the comparison
of 24 Dec 2026): every item on the billers' list was read by hand, and the step that read wrote was set beside the step the page
says. Where the page was wrong or left out what a biller needs, the pattern is one rule here, each with an invented item of its
kind, on the server's file store and on the compact image, and on the dashboard's copy where the step reads other rows.
Invented data only.
"""
from __future__ import annotations

import datetime as dt
import json

import pytest

from remitwatch import states, story, unanswered
from tests import ema_fixtures as F
from tests.test_guard_a import send_837
from tests.test_never_answered_says_where_it_is import (BCP, KINDS, _name, _sent_beside_ema, _who, _world, chases, charge as ema_charge, drawer,  # noqa: F401
                                                        pay as ema_pay, run)
from tests.test_guard_a_settled import later, load, patient_pay, st as state_of
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_states import item, ln, remit
from tests.test_step_by_answer import ANT, HOSTS, HUM, KYM, dd, refused, row_words, told, words
from tests.test_step_of_every_refusal import ONE_CLAIM, answers, on_line, other_day, posted, step, whole
from tests.test_story import _env, ledger  # noqa: F401  (fixtures, as the suite imports them)

D = dt.date
CIG = dict(payer_name="CIGNA TEST", payer_group="Cigna", payer_kind="commercial")
INM = dict(payer_name="INDIANA HEALTH PLAN TEST", payer_group="Medicaid IN", payer_kind="medicaid")
ANT_MA = dict(payer_name="BLUE CROSS ADVANTAGE TEST", payer_group="Anthem / BCBS Medicare Advantage", payer_kind="medicare_advantage")


def day(n: int) -> str:
    from remitwatch.states import day as said
    return said(dd(n))


# ------------------------------------------------------------------------------------------- refused over enrollment
@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("remarks,asks,after", [
    ("N198,N570", None, "Then send the claim again before "),
    ("N198,N288,N570", "the claim lacks the clinician's specialty code (taxonomy)", "Then send the claim again with that specialty code on it, before "),
    ("N198,N255,N288,N570", "the claim lacks the practice's and the clinician's specialty code (taxonomy)",
     "Then send the claim again with both specialty codes on it, before ")])
def test_an_enrollment_refusal_names_the_specialty_code_the_answer_asks_for(store, ledger, tmp_path, host, remarks, asks, after):
    """Nine rows said "nothing else on it is wrong" beside the remarks that ask for the taxonomy codes."""
    refused(store, "99213", "96", remarks, payer=KYM, signal="DENIED_ENROLLMENT")
    action, all_ = step(store, ledger, tmp_path, host)
    assert "were enrolled with Medicaid KY on" in action and "linked to each other" in action, action
    assert after in action, action
    if asks:
        assert asks in action and "nothing else on it is wrong" not in all_, all_
        assert "with the specialty codes on it" in row_words(store), row_words(store)
    else:
        assert "and nothing else on it is wrong" in action and "taxonomy" not in all_, all_


@pytest.mark.parametrize("host", HOSTS)
def test_a_second_payers_refusal_goes_back_with_the_first_payers_answer_even_when_it_paid_nothing(store, ledger, tmp_path, host):
    """The plan put the whole price on the deductible: it paid nothing, and its answer is still what the second payer needs."""
    remit(store, trace=F.check_no(8), paid_on=dd(8), payer="HUMANA TEST", claims=[{"pcn": F.claim_id(1), "status": "1", "cfi": "16", "received": dd(3), "lines": [
        ln("99213", 210, 0, [("PR", "1", 170), ("CO", "45", 40)], svc=dd(0), lcn="1", allowed=170)]}])
    refused(store, "99213", "96", "N198,N570", payer=KYM, signal="DENIED_ENROLLMENT")
    action, all_ = step(store, ledger, tmp_path, host)
    assert f"Then send the claim again with Humana Medicare Advantage's answer of {day(8)}, before " in action, action
    assert f"with Humana Medicare Advantage's answer of {day(8)}, which came first, and ask for every other claim" in all_, all_


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("carc,remark", [("96", "N198"), ("96", "N570"), ("16", "N767")])
def test_a_remark_about_the_clinicians_link_is_never_read_as_the_patients_benefits(store, ledger, tmp_path, host, carc, remark):
    """CO-96 with N198 (the clinician must belong to the practice that is paid) under another signal said "Check benefits"."""
    refused(store, "99213", carc, remark, payer=KYM, signal="DENIED_NONCOVERED")
    action, all_ = step(store, ledger, tmp_path, host)
    assert action.startswith("Have credentialing confirm that the clinician and the practice were enrolled with Medicaid KY"), action
    assert "Check benefits" not in all_ and "benefit" not in row_words(store).lower(), (all_, row_words(store))


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("carc,remarks,first", [
    ("208", "", "Have credentialing confirm that the clinician and the practice were enrolled with Medicaid IN on"),
    ("B7", "N570", "Have credentialing confirm that the clinician and the practice were enrolled with Medicaid IN on"),
    ("208", "N286", "Correct the referring clinician's NPI on the claim, or take it off where the service needs no referral")])
def test_a_late_enrollment_refusal_keeps_its_own_fix_while_a_corrected_claim_can_go(store, ledger, tmp_path, host, carc, remarks, first):
    """Open only for a corrected claim: five rows said "correct the claim as the codes say" where the enrollment is what is wrong."""
    refused(store, "99213", carc, remarks, payer=INM, signal="DENIED_ENROLLMENT", actionable="correct_and_resubmit", deadline=dd(81))
    out = told(store, ledger, tmp_path, host, dd(120))
    action = out["next_step"]["action"]
    assert action.startswith(first) and f"before {day(180)}" in action, action
    assert "as the reason and remark codes say" not in words(out), words(out)
    assert out["next_step"]["steps"][0].startswith(f"Its own deadline passed on {day(81)}; the corrected-claim limit is open until {day(180)}"), out["next_step"]
    assert out["next_step"]["deadline"] == dd(180), out["next_step"]["deadline"]


# ------------------------------------------------------------------------------------------- the plan waits for the patient
@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("group", ["PR", "CO"])
def test_a_plan_that_waits_for_the_patients_answer_never_bills_the_patient_first(store, ledger, tmp_path, host, group):
    """227 on a whole claim with no remark: the page billed the patient at once, and the plan pays once they answer it."""
    whole(store, [("17000", None, "227", [], 210), ("17003", "59", "227", [], 90)], "227", payer=ANT, group=group)
    action, all_ = step(store, ledger, tmp_path, host)
    assert action.startswith("Call the patient: Anthem / BCBS will not pay until they answer it"), action
    assert f"it asked the patient for information and is waiting for it ({group}-227)" in action and "ill the patient" not in action, action
    assert "ask Anthem / BCBS to work the whole claim again" in all_ and "Ask Anthem / BCBS what it asked the patient for" in all_, all_
    assert ("They do not answer: bill the patient" in all_) is (group == "PR"), all_
    assert "a reason of its own" not in all_, all_          # the second line was refused for the same reason


@pytest.mark.parametrize("host", HOSTS)
def test_other_insurance_the_plan_asked_the_patient_about_is_theirs_to_answer(store, ledger, tmp_path, host):
    """MA92 beside N179 and N197: the page put another plan on the claim, and it is the patient who has to tell the plan."""
    asks = ["MA92", "N179", "N197"]
    whole(store, [("17000", None, "227", asks, 210), ("17003", "59", "227", asks, 90)], "227", "MA92,N179,N197", payer=ANT, group="PR")
    action, all_ = step(store, ledger, tmp_path, host)
    assert action.startswith("Call the patient: Anthem / BCBS will not pay until they answer it"), action
    assert "the details of the patient's other insurance are missing or not valid (MA92)" in action, action
    assert "on the claim" not in action and "corrected claim" not in all_, all_
    assert "They do not answer: bill the patient" in all_, all_


@pytest.mark.parametrize("paid,state", [(300, ("done", "moved_to_patient")), (90, ("work_now", "open"))])
def test_a_claim_waiting_for_the_patients_answer_closes_only_when_they_paid_all_of_it(store, ledger, tmp_path, paid, state):
    """The patient paid the whole share in EMA: nothing is left to ask. Part of it: the plan still waits for their answer."""
    whole(store, [("17000", None, "227", [], 210), ("17003", "59", "227", [], 90)], "227", payer=ANT, group="PR")
    seen = [ema_charge(F.link_no(1), cpt="17000", amount=210), ema_charge(F.link_no(1), cpt="17003", amount=90)]
    seen += [patient_pay(min(paid, 210), cpt="17000", posted=D(2026, 4, 20))] + ([patient_pay(paid - 210, cpt="17003", posted=D(2026, 4, 20))] if paid > 210 else [])
    load(store, ledger, tmp_path, [*seen, later()])
    x = state_of(store, "2026-05-10")
    assert (x["work_state"], x["rule"]) == state, x["state_basis"]


# --------------------------------------------------------------------- the clinician's contract rate is not on the payer's file
@pytest.mark.parametrize("host", HOSTS)
def test_a_rate_that_is_not_loaded_is_asked_for_never_an_enrollment(store, ledger, tmp_path, host):
    """CO-147 with M16 on the visit and the biopsy of one claim: the clinician is enrolled and the price is what is missing."""
    beside = (ln("11102", 190, 0, [("CO", "147", 190)], svc=dd(0), lcn="2", rmk=["M16"]),)
    refused(store, "99213", "147", "M16", payer=CIG, signal="DENIED_ENROLLMENT", beside=beside)
    action, all_ = step(store, ledger, tmp_path, host)
    assert action.startswith(f"Ask Cigna to load the clinician's contract rate and to process 99213 and 11102 of {day(0)} again at it"), action
    assert "allowed nothing for 99213" in action and "(CO-147 with M16)" in action, action
    assert "Fix the clinician's enrollment" not in all_ and "dispute the denial by" in all_, all_
    assert "contract rate is not on the payer's file" in row_words(store), row_words(store)


@pytest.mark.parametrize("host", HOSTS)
def test_a_visit_allowed_at_a_cut_price_beside_that_reason_names_the_cut(store, ledger, tmp_path, host):
    """The payer allowed part of the visit under the same reason: the step says how much, and asks why it was cut."""
    refused(store, "99213", "147", "M16", payer=CIG, signal="DENIED_ENROLLMENT", claims=[
        {"pcn": F.claim_id(1), "status": "1", "cfi": "12", "received": dd(8), "pccn": "PCN-0", "lines": [
            ln("99213", 210, 0, [("PR", "1", 60), ("CO", "147", 150)], svc=dd(0), lcn="1", rmk=["M16"], allowed=60)]}])
    action, all_ = step(store, ledger, tmp_path, host)
    assert "allowed $60.00 for 99213, where it usually allows about $99.00" in action, action
    assert "Ask too why 99213 was cut to $60.00" in all_, all_


def test_the_same_reason_with_an_enrollment_remark_stays_an_enrollment(store, ledger, tmp_path):
    refused(store, "99213", "147", "N570", payer=CIG, signal="DENIED_ENROLLMENT")
    action, _all = step(store, ledger, tmp_path)
    assert action.startswith("Have credentialing confirm that the clinician and the practice were enrolled with Cigna"), action


# ------------------------------------------------------------------------------- what a corrected claim or a dispute carries
@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("code,carc,remark,mods", [("88305", "5", "M77", None), ("J9190", "16", "N816", None)])
def test_a_fix_on_the_claim_is_a_corrected_claim_first_where_only_the_agreement_gives_the_limit(store, ledger, tmp_path, host, code, carc, remark, mods):
    """Past the usual 90 days at a payer whose own limit is not on file, the page said only "dispute the denial with it"."""
    refused(store, code, carc, remark, payer=ANT, signal="DENIED_CODING", actionable="correct_and_resubmit", mods=mods, deadline="2028-03-22")
    action, all_ = step(store, ledger, tmp_path, host, today=200)
    assert f"send a corrected claim, or dispute the denial with it by Mar 22, 2028 if Anthem / BCBS no longer takes one" in action, action
    assert "Ask first whether Anthem / BCBS still takes a corrected claim" in all_ and "frequency 7" in all_, all_


@pytest.mark.parametrize("host", HOSTS)
def test_an_authorization_goes_on_a_corrected_claim_once_the_dispute_has_closed(store, ledger, tmp_path, host):
    """The dispute window closed and the corrected claim's year runs on: the page asked for a dispute with no day, in one letter."""
    other_day(store, 2, -5, "77437", payer=ANT_MA, paid=300)
    other_day(store, 3, 3, "77437", payer=ANT_MA)
    refused(store, "77437", "197", payer=ANT_MA, signal="DENIED_AUTH", actionable="appeal", deadline=dd(155))
    action, all_ = step(store, ledger, tmp_path, host, today=360)
    assert f"send a corrected claim with its number by {day(365)}, 5 days from now" in action, action
    assert "though it paid 77437 of" in action and "one letter" not in all_ and "ispute the denial by" not in all_, all_
    assert "The window to dispute the denial has closed" in all_ and "each claim takes a corrected claim of its own" in all_, all_
    # while the dispute is open it is the way, for the whole course at once
    store.conn.execute("UPDATE findings SET appeal_deadline=?", (dd(380),))
    action, all_ = step(store, ledger, tmp_path, host, today=360)
    assert "in one letter for the 2 lines of the course" in action and "The window to dispute" not in all_, all_


# --------------------------------------------------------------------------------------------------- filed too late
@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("received,inside", [(93, False), (88, True)])
def test_a_claim_received_after_the_limit_is_never_called_inside_it(store, ledger, tmp_path, host, received, inside):
    """Sent on the limit's last day and received three days later: the day it was sent proves nothing by itself."""
    refused(store, "11402", "29", payer=ANT, signal="DENIED_TIMELY_FILING", answers=(received + 12,), deadline=dd(800))
    send_837(store, day=dd(90 if not inside else 85), payer="BLUE CROSS TEST", payer_id="PAYER1", code="11402", svc=dd(0))
    action, all_ = step(store, ledger, tmp_path, host, today=200)
    if inside:
        assert "inside the limit" in all_ and "after the limit" not in all_, all_
        return
    assert f"only with a clearinghouse acceptance report (277CA) dated {day(90)} or before" in action, action
    assert f"first sent on {day(90)}, but Anthem / BCBS first received it on {day(93)}, after the limit" in action, action
    assert "inside the limit" not in all_ and "No report shows it: let go" in all_, all_


# ----------------------------------------------------------------------- answered in EMA, with the first-filing limit beside it
@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("today,said", [
    ("2026-05-12", "If Anthem / BCBS has no record of the claim, send it again as a new claim: it must reach Anthem / BCBS by May 31, 2026, its first-filing limit."),
    ("2026-06-10", "If Anthem / BCBS has no record of the claim, send it again as a new claim with proof it was first sent on time (the clearinghouse "
                   "acceptance report or EMA's submission date): its first-filing limit passed on May 31, 2026.")])
def test_an_answer_posted_in_ema_keeps_the_first_filing_limit_beside_it(tmp_path, kind, monkeypatch, today, said):
    """EMA posted $0 for the claim with no reason: its answer is read first, and the limit runs on for a payer with no record of it."""
    from tests.test_837_sends import clm837
    s, lg = _world(tmp_path, kind, monkeypatch)
    svc = D(2026, 3, 2)
    rows = [ema_charge(F.link_no(551), cpt="99214", amount=223.65, patient=_name(551), svc=svc, posted=D(2026, 3, 4), status="Payment Pending", payer=BCP,
                       primary=BCP),
            ema_pay(F.link_no(551), "BATCH551", 0, cpt="99214", patient=_name(551), svc=svc, posted=D(2026, 4, 14), payer=BCP, primary=BCP)]
    ar = [F.ar_row(claim=F.claim_id(551), link=F.link_no(551), status="Payment Pending", current=223.65, aging=D(2026, 6, 1), svc=svc, patient=_name(551),
                   cpt="99214", primary=BCP)]
    _sent_beside_ema(s, lg, tmp_path, [clm837(F.claim_id(551), [("99214", "223.65", "20260302")], payer=("BLUE CROSS TEST", "BCT01"), who=_who(551))], rows, ar)
    run(s, lg)
    f = chases(s)[F.claim_id(551)]
    act = drawer(s, f, today)["action"]
    assert act.startswith("Open EMA's posting on this claim: it is answered in EMA, and the remittance is not on file here."), act
    assert act.endswith(said + USUAL), act
    assert unanswered.says(f, f["appeal_deadline"], today) == act
    lg.close()
    s.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("bare", [True, False])
def test_a_later_posting_with_no_amount_is_opened_before_the_claim_is_looked_up(tmp_path, kind, monkeypatch, bare):
    """EMA holds a posting of six weeks after the charge with no amount, no check number and no reason (four claims, $531, 29 Dec 2026):
    the insurer's answer may stand on it, so it is the first thing to open. A claim with its charge alone keeps its steps."""
    from tests.test_837_sends import clm837
    s, lg = _world(tmp_path, kind, monkeypatch)
    svc, plain = D(2026, 3, 2), dict(cpt="99214", patient=_name(551), svc=D(2026, 3, 2), payer=BCP, primary=BCP, status="Payment Pending")
    rows = [ema_charge(F.link_no(551), amount=223.65, posted=D(2026, 3, 4), **plain)]
    if bare:
        rows.append(F.production_row(link=F.link_no(551), charges=0, ins_paid=0, check=None, posted=D(2026, 4, 14), **plain))
    ar = [F.ar_row(claim=F.claim_id(551), link=F.link_no(551), status="Payment Pending", current=223.65, aging=D(2026, 6, 1), svc=svc, patient=_name(551),
                   cpt="99214", primary=BCP)]
    _sent_beside_ema(s, lg, tmp_path, [clm837(F.claim_id(551), [("99214", "223.65", "20260302")], payer=("BLUE CROSS TEST", "BCT01"), who=_who(551))], rows, ar)
    run(s, lg)
    f = chases(s)[F.claim_id(551)]
    steps = drawer(s, f)["steps"]
    said = "Open the posting of Apr 14, 2026 on this claim in EMA first: it has no amount, no check number and no reason, so the insurer's answer may stand on it."
    assert (steps[0] == said) is bare and any("Have ready" in x for x in steps), steps
    lg.close()
    s.close()


# ------------------------------------------------------------------------------- the day a claim sent again must reach the payer by
def never_answered(store, payer: dict, *, until: int, evidence: dict | None = None, **kw) -> None:
    """A claim EMA's books show charged on time that nobody answered: dated by the window to dispute a late-filing refusal."""
    item(store, signal="NO_ANSWER", category="denial", carc=None, carc_group=None, rarc=None, actionable="review", title="No answer", procedure_code="99213",
         billed_code="99213", modifiers=None, charge_cents=21000, expected_cents=9900, shortfall_cents=9900, payment_date=None, service_date=dd(0),
         appeal_deadline=dd(until), deadline_basis="the window past the first-filing limit", line_key=None, claim_key=None, transaction_key=None,
         evidence={"codes": ["99213"], "lines": [["99213", dd(0), 21000]], "charged": dd(9), "source": "production", **(evidence or {})}, **payer, **kw)


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("today,says", [
    (40, "If not, send it again now as a new claim: it must reach Anthem / BCBS by May 31, 2026, its first-filing limit."),
    (85, "Look it up today: its first-filing limit is May 31, 2026."),
    (120, "Look it up today: its first-filing limit passed on May 31, 2026.")])
def test_a_claim_sent_again_must_reach_the_payer_by_its_first_filing_limit(store, ledger, tmp_path, host, today, says):
    """Two rows gave the last day of a dispute, months later, as the day a first claim still had to reach the payer by."""
    never_answered(store, ANT, until=820)
    load(store, ledger, tmp_path, [ema_charge(F.link_no(1), cpt="99213", amount=210), later(posted=D.fromisoformat(dd(today)))])
    out = told(store, ledger, tmp_path, host, dd(today))
    action = out["next_step"]["action"]
    # (past the limit, the last day it is still taken with the proof stands apart: never as the day a first claim has to arrive by)
    assert says in action and (f"It can go that way until {day(820)}." in action) is (today == 120), action
    assert action.count(day(820)) == int(today == 120), action
    assert ("send it again at once as a new claim, with proof it was first sent on time" in action) is (today > 40), action
    f = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone(), work_state="work_now", state_rule="open")
    assert today == 40 or says in (story.short_step(f, dd(today)) or ""), story.short_step(f, dd(today))


USUAL = " (That limit is not confirmed for Anthem / BCBS: check it with them.)"


@pytest.mark.parametrize("said,ends", [
    ("Ask Testcare Health whether it has the claim. Send it by May 1, 2026, its first-filing limit.", "check it with them.)"),
    ("Send the claim by May 1, 2026, its first-filing limit.", "check it with them.)"),
    ("Look at the task in EMA first, then send it by May 1, 2026, its first-filing limit.", "check it with them.)"),
    ("Ask Testcare Health for its answer.", None), ("", None), (None, None)])
def test_only_a_step_that_names_a_filing_limit_says_it_is_not_confirmed(said, ends):
    f = {"payer_group": "Testcare Health", "payer_name": "TESTCARE HEALTH", "payer_kind": "commercial", "signal": "NO_ANSWER"}
    got = unanswered.usual_limit(f, said)
    assert got == (f"{said} (That limit is not confirmed for Testcare Health: {ends}" if ends else said)
    assert unanswered.usual_limit(f, got) == got            # (said once)
    if ends:
        # as the end of another sentence it keeps one full stop
        assert story._otherwise(got, f) + "." == f"{said[0].lower()}{said[1:]} (That limit is not confirmed for Testcare Health: check it with them)."


HUMANA_MA = {"payer_group": "Humana Medicare Advantage", "payer_kind": "medicare_advantage", "payer_name": "HUMANA TEST MEDICARE ADVANTAGE"}


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("payer,until,today,evidence,says", [
    # a common limit used where the plan's own is not on file: ahead, near, passed
    (ANT, 820, 40, {}, True), (ANT, 820, 85, {}, True), (ANT, 820, 120, {}, True),
    # sent twice, and with an answer posted in EMA that nobody can read
    (ANT, 820, 60, {"sends": [dd(5), dd(40)]}, True),
    # a limit Humana's own manual gives
    (HUMANA_MA, 700, 40, {}, False), (HUMANA_MA, 700, 360, {}, False), (HUMANA_MA, 700, 380, {}, False)])
def test_a_filing_limit_nobody_confirmed_is_said_to_be_one(store, ledger, tmp_path, host, payer, until, today, evidence, says):
    """29 Dec 2026: 137 claims named "its first-filing limit" as the insurer's own where only the usual one is known."""
    never_answered(store, payer, until=until, evidence=evidence)
    load(store, ledger, tmp_path, [ema_charge(F.link_no(1), cpt="99213", amount=210), later(posted=D.fromisoformat(dd(min(today, 60))))])
    action = told(store, ledger, tmp_path, host, dd(today))["next_step"]["action"]
    assert "first-filing limit" in action, action
    assert action.count(USUAL) == int(says) and action.count("not confirmed") == int(says), action
    f = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone(), work_state="work_now", state_rule="open")
    row = story.short_step(f, dd(today)) or ""
    assert ("first-filing limit" in row) is (USUAL in row) or not says, row


@pytest.mark.parametrize("host", HOSTS)
def test_a_claim_dated_by_its_filing_limit_says_to_send_it_again(store, ledger, tmp_path, host):
    """Sent past the usual 90 days to an insurer whose limit nobody knows, a claim is dated by the longest one. "If not, it must reach the
    payer by Mar 2, 2027" left out what to do."""
    never_answered(store, {"payer_group": "Testcare Health", "payer_kind": "other", "payer_name": "TESTCARE HEALTH"}, until=365,
                   evidence={"sent": dd(160), "days_waiting": 104, "answer_due": dd(190)})
    load(store, ledger, tmp_path, [ema_charge(F.link_no(1), cpt="99213", amount=210), later(posted=D.fromisoformat(dd(60)))])
    action = told(store, ledger, tmp_path, host, dd(264))["next_step"]["action"]
    assert (f", send it again now as a new claim: it must reach Testcare Health by {day(365)}, its first-filing limit. (That limit is not "
            "confirmed for Testcare Health: check it with them.)") in action, action


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("evidence,says", [
    # sent on day 20, waited for 36 days, an answer due 30 days after the send
    ({"sent": dd(20), "answer_due": dd(50), "days_waiting": 36}, "in 36 days; insurers usually answer claims within 30 days after they are sent"),
    # not due yet by that count: it is not told by it
    ({"sent": dd(20), "answer_due": dd(50), "days_waiting": 20}, "in 20 days; insurers usually answer claims within 45 days"),
    # nothing says when it was due: the usual time from the visit
    ({"sent": dd(20), "days_waiting": 36}, "in 36 days; insurers usually answer claims within 45 days"),
    # EMA's own measure stays as it is
    ({"sent": dd(20), "answer_due": dd(50), "days_waiting": 36, "turnaround_days": 28}, "in 36 days; Anthem / BCBS answers 95% of claims within 28 days")])
def test_a_claim_is_overdue_by_the_time_its_wait_is_counted_from(store, ledger, tmp_path, host, evidence, says):
    """"No answer in 36 days; answers 95% of claims within 45 days" read as too early to chase: the 45 days are counted from the visit. Nobody has
    measured Anthem's time here, so the sentence names no payer (1 Jan 2027: tests/test_how_long_a_claim_waits.py)."""
    never_answered(store, ANT, until=820, evidence=evidence)
    load(store, ledger, tmp_path, [ema_charge(F.link_no(1), cpt="99213", amount=210), later(posted=D.fromisoformat(dd(60)))])
    said = told(store, ledger, tmp_path, host, dd(60))["verdict"]["sentence"]
    assert says in said and (" after they are sent" in says or "after they are sent" not in said), said


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("today,says", [
    (40, "If it is not on file, send it again now as a new claim: it must reach Anthem / BCBS by May 31, 2026, its first-filing limit."),
    (120, "If it is not on file, its first-filing limit passed on May 31, 2026: send it again now as a new claim with proof it was first sent on time")])
def test_a_claim_no_report_covers_names_its_first_filing_limit_too(store, ledger, tmp_path, host, today, says):
    never_answered(store, ANT, until=820)
    action = told(store, ledger, tmp_path, host, dd(today))["next_step"]["action"]
    assert says in action, action


@pytest.mark.parametrize("today,says", [
    (40, "otherwise look the claim up on Anthem / BCBS's portal or call: is it on file? If not, send it again now as a new claim: it must reach "
         "Anthem / BCBS by May 31, 2026, its first-filing limit."),
    (120, "otherwise look it up today: its first-filing limit passed on May 31, 2026.")])
def test_a_note_nobody_read_leaves_the_whole_step_for_when_it_says_nothing(store, ledger, tmp_path, today, says):
    """Three rows ended with "otherwise ask the payer where it stands", and nothing said to send the claim again, or by when."""
    never_answered(store, ANT, until=820)
    load(store, ledger, tmp_path, [ema_charge(F.link_no(1), cpt="99213", amount=210), later(posted=D.fromisoformat(dd(today)))])
    f = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    fx = states.facts_of(store.conn, [f], today=dd(today))["F1"]
    st = {"work_state": "work_now", "rule": "note_unread", "state_basis": "EMA has a billing note on this line", "deadline": dd(820)}
    action = story._decide_choices(store.conn, f, fx, st, dd(today))[0]
    assert says.rstrip(".") in action, action


# --------------------------------------------------------------------------------------------- several reasons in one cell of an export
@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("cell,says,never", [
    ("CO-97 | CO-45 | PR-3 | CO-253", "CO-97", "CO-253"),
    ("CO-16 | CO-45 | PR-3 | CO-253 | CO-45 | CO-253", "CO-16", "PR-3")])
def test_the_reason_that_says_something_is_read_out_of_several(store, ledger, tmp_path, host, cell, says, never):
    """EMA wrote every adjustment of the line into one cell: the routine ones and the patient's share say nothing about the refusal."""
    from remitwatch import ema_only
    from remitwatch.ema_exports import split_carc
    posted(store, ["99213"], None, payer=HUM)
    grp, code = split_carc(cell)
    store.conn.execute("""INSERT INTO ema_rows (row_fingerprint, family, claim_id, cpt, service_date, posted_date, carc, carc_group, carc_code, payments_cents)
                          VALUES ('R1', 'era_lines', ?, '99213', ?, ?, ?, ?, ?, 0)""", (F.claim_id(1), dd(0), dd(20), cell, grp, code))
    f = dict(store.conn.execute("SELECT * FROM findings").fetchone())
    kept = ema_only.codes(store.conn, [f])["F1"]            # (what a run keeps with the item, for the dashboard's copy)
    assert kept == {"carc": says.split("-")[1], "grp": "CO", "rarc": []}, kept
    store.conn.execute("UPDATE findings SET evidence = json_set(evidence, '$.ema_codes', json(?))", (json.dumps(kept),))
    store.conn.commit()
    action, all_ = step(store, ledger, tmp_path, host)
    assert says in action and not action.startswith("Read the reason"), action
    assert never not in all_ and " | " not in all_, all_


# ------------------------------------------------------------------------------------- a refusal EMA holds no reason for: what to look for
NEAR = {        # the refused code, what it went out with, the bill's other lines, an earlier surgery {code: days before}
    "a visit beside a biopsy": ("99213", "25", ["11102"], {}, "the payment of 11102, done the same day",
                                "if the visit note shows a problem of its own, beside 11102 (on this bill), dispute the denial with it. 25 was on the claim"),
    "a biopsy beside a shave": ("11102", None, ["11312"], {}, "the payment of 11312, done the same day",
                                "if the note shows another lesion, site or specimen than the day's 11312"),
    "inside a flap's period": ("15275", None, [], {"14040": 21}, f"the follow-up period of the 14040 of {day(-21)} (90 days)", "compare the two notes, then"),
    "79 was on it": ("17000", "79", [], {"14040": 15}, f"the follow-up period of the 14040 of {day(-15)} (90 days)", "17000 went out with 79 already. Have the coder check it")}


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("name", list(NEAR))
def test_a_refusal_with_no_reason_names_the_likely_one(store, ledger, tmp_path, host, name):
    """Six rows said "get the EOB" and nothing of what it would say, beside the day's own procedures and surgeries."""
    code, mods, beside, earlier, likely, then = NEAR[name]
    posted(store, [code], None, payer=HUM)
    rows = [ema_charge(F.link_no(1), cpt=c, amount=160) for c in [code, *beside]]
    for c, n in earlier.items():
        rows += [ema_charge(F.link_no(2), cpt=c, amount=900, svc=D.fromisoformat(dd(-n))), ema_pay(F.link_no(2), F.check_no(2), 600, cpt=c, svc=D.fromisoformat(dd(-n)))]
    load(store, ledger, tmp_path, [*rows, later()])
    store.conn.execute("UPDATE findings SET ema_link = ?", (F.link_no(1),))
    send_837(store, day=dd(5), payer="HUMANA TEST", payer_id="PAYER1", code=code, svc=dd(0))
    if mods:
        store.conn.execute("UPDATE lines_837 SET modifiers = ?", (mods,))
        store.conn.commit()
    action, all_ = step(store, ledger, tmp_path, host)
    assert action.startswith("Get the EOB for the reason") and f"The likely one: Humana counted it in {likely}." in action, action
    assert f"The EOB says it is part of another service, or of a surgery's follow-up (97 or a bundling remark): {then}" in all_, all_
    assert (f"dispute the denial with both notes by {day(200)}. It does not: send a corrected claim by about {day(365)}" if mods == "79" else
            f"The last days: a corrected claim by about {day(365)}, a dispute by {day(200)}.") in all_, all_
    assert "It gives another reason: a corrected claim for something missing or wrong" in all_, all_


@pytest.mark.parametrize("host", HOSTS)
def test_a_refusal_with_no_reason_and_nothing_around_it_asks_for_the_eob_alone(store, ledger, tmp_path, host):
    posted(store, ["99213"], None, payer=HUM)
    action, all_ = step(store, ledger, tmp_path, host)
    assert action.startswith("Get the EOB for the reason") and "likely" not in all_ and "Then work the reason and remark codes on it" in all_, all_


# ------------------------------------------------------------- a payment taken back because another plan pays first, or covered the day
@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("carc", ["252", "226"])
def test_a_payment_taken_back_over_another_plan_asks_for_that_plans_answer(store, ledger, tmp_path, host, carc):
    """MA04 names the reason: two takebacks were disputed with the visit note, which answers nothing the payer asked."""
    _paid, _back, last = answers(store, (20, 90, [("CO", "45", 120)], ONE_CLAIM), (60, -90, [("CO", "45", -120)], dict(ONE_CLAIM, status="22")),
                                 (60, 0, [("CO", carc, 210)], dict(ONE_CLAIM, rmk=["MA04"])))
    on_line(store, last, carc, signal="DENIED_MISSING_INFO", day=60, rarc="MA04")
    action, all_ = step(store, ledger, tmp_path, host, today=70)
    assert action.startswith("Find out which plan Humana holds as the one that pays first, then send Humana that plan's answer by"), action
    assert "$90.00" in action and f"bill that plan now, with Humana's takeback of {day(60)} as the reason the claim is late" in all_, all_
    assert "have the patient correct their other insurance with Humana" in all_ and "visit note" not in all_, all_


@pytest.mark.parametrize("host", HOSTS)
@pytest.mark.parametrize("kind", ["one line", "the whole claim"])
def test_a_claim_taken_back_for_no_coverage_goes_to_the_plan_that_covered_the_day_first(store, ledger, tmp_path, host, kind):
    """PR-200 months after the payment: the page billed the patient, and a plan that covered the day pays more than they do."""
    if kind == "one line":
        _paid, _back, last = answers(store, (20, 90, [("CO", "45", 120)], ONE_CLAIM), (60, -90, [("CO", "45", -120)], dict(ONE_CLAIM, status="22")),
                                     (60, 0, [("PR", "200", 210)], ONE_CLAIM))
        on_line(store, last, "200", signal="DENIED_NONCOVERED", day=60)
    else:
        for k, n, paid, status in ((8, 20, 90, "1"), (9, 60, -90, "22")):
            sign = 1 if paid > 0 else -1
            remit(store, trace=F.check_no(k), paid_on=dd(n), payer=HUM["payer_name"], claims=[
                {"pcn": F.claim_id(1), "status": status, "cfi": "12", "received": dd(5), "pccn": "PCN-A",
                 "lines": [ln("17000", 210 * sign, paid, [("CO", "45", 120 * sign)], svc=dd(0), lcn="1", allowed=90 if sign > 0 else None)]}])
        whole(store, [("17000", None, "200", [], 210)], "200", payer=HUM, group="PR", answered=60)
        # sent again, and the payer says again that it did not cover the day
        remit(store, trace=F.check_no(6), paid_on=dd(68), payer=HUM["payer_name"], claims=[
            {"pcn": F.claim_id(1), "status": "4", "cfi": "12", "received": dd(64), "pccn": "PCN-B", "lines": [ln("17000", 210, 0, [("PR", "26", 210)], svc=dd(0), lcn="1")]}])
        load(store, ledger, tmp_path, [ema_charge(F.link_no(1), cpt="17000", amount=210), later()])
    out = told(store, ledger, tmp_path, host, dd(70))
    action, all_ = out["next_step"]["action"], words(out)
    assert action.startswith(f"Find the plan that covered the patient on {day(0)} and send it the claim now, with Humana's takeback of {day(60)} as the "
                             "reason it is late"), action
    assert ("No plan covered that day: bill the patient" if kind == "one line" else "Bill the patient $210.00 only if no plan covered that day.") in all_, all_
    if kind != "one line":
        # (29 Dec 2026: the red box and the state's words said to bill the patient, above a page that says to find that plan first)
        st = state_of(store, today=dd(70))
        assert st["rule"] == "bill_patient_denial" and not st["bills_patient"], st
        assert "find the plan that covered" in st["state_basis"] and "bill the patient $210.00 only if none did" in st["state_basis"], st["state_basis"]
        nx = out["next_step"]
        assert [x for x in nx["steps"] if "next statement" in x] == [x for x in nx["steps"] if x.startswith("Only if no plan covered that day: ")] != [], nx["steps"]
        assert nx["buttons"][0] == "mark_sent" and nx["ask_first"] == "plan" and nx["deadline"] is None, (nx["buttons"], nx["deadline"])


@pytest.mark.parametrize("host", HOSTS)
def test_the_bill_to_the_patient_is_the_newest_answers_never_zero(store, ledger, tmp_path, host):
    """The first plan said the claim was not its own (109), the next one put it on the patient (204): "bill the patient $0" named the first."""
    first = answers(store, (12, 0, [("CO", "109", 210)], {"rmk": ["N559"]}))[-1]
    remit(store, trace=F.check_no(7), paid_on=dd(40), payer=ANT["payer_name"], claims=[
        {"pcn": F.claim_id(1), "status": "4", "cfi": "12", "received": dd(25), "pccn": "PCN-B", "lines": [ln("17000", 210, 0, [("PR", "204", 210)], svc=dd(0), lcn="1")]}])
    on_line(store, first, "109", signal="DENIED_NONCOVERED", day=12, rarc="N559")
    load(store, ledger, tmp_path, [ema_charge(F.link_no(1), cpt="17000", amount=210), later()])
    out = told(store, ledger, tmp_path, host, dd(60))
    action, steps = out["next_step"]["action"], " ".join(out["next_step"]["steps"])
    assert action.startswith("Bill the patient $210.00: Anthem / BCBS put this service on the patient (PR-204 $210.00: a service the plan does not cover)"), words(out)
    assert f"Post Anthem / BCBS's answer of {day(40)} in EMA first" in steps and "$0" not in action, steps
