"""
A claim sent again to Medicare holds no window open, so waiting for its answer never outlasts the refusal's own last day.

29 Dec 2026: a service Medicare refused as not medically necessary had been sent again; the item waited 30 days for the answer, until the day
after its appeal window closed, and would have gone from Waiting to Expired with nobody asked. Two services Medicare had returned as
unprocessable waited until the very last day a new claim could arrive. In the whole archive 36 items were lost while they waited.

Now (states._follow): where original Medicare refused the claim, the wait for a claim sent again ends two weeks before the item's last day, never
before the day it was sent, and the step names what still has to go by that day. Once that day has passed the item waits for its answer as before.
A commercial plan's corrected claim is itself the request that had to go in time: it waits as before.
Invented data only, on the file store and the compact image.
"""
from __future__ import annotations

import datetime as dt

import pytest

from remitwatch import actions, states, story
from tests import ema_fixtures as F
from tests.limits import every_limit_confirmed
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_sent_again_without_a_fix import DAY, _send, dd
from tests.test_states import D, charge, item, later, ledger, line_key, ln, load, pay, remit  # noqa: F401
from tests.test_story import _env  # noqa: F401  (fixture, as the suite imports it)

CGS = {"payer_name": "KY MEDICARE TEST", "payer_group": "Medicare KY (CGS J15)", "payer_kind": "medicare"}
PLAN = {"payer_name": "BIGCO HEALTH", "payer_group": "Bigco Health", "payer_kind": "commercial"}
APPEAL = "Medicare Part B: redetermination within 120 days of receipt of the remittance (42 CFR 405.942)"
NEW_CLAIM = "Medicare Part B: a claim returned as unprocessable (MA130) is fixed by sending a new claim within 1 calendar year of the date of service"


@pytest.fixture(autouse=True)
def _each_limit_is_the_payers_own(monkeypatch):
    """The plan's 180 days are its own here. What a limit nobody confirmed does: tests/test_a_limit_nobody_confirmed_closes_nothing.py."""
    every_limit_confirmed(monkeypatch)


def _world(s, ledger, tmp_path, *, payer: dict = CGS, again: int | None = 120, last: int = 145, basis: str = APPEAL, signal: str = "DENIED_MEDICAL_NECESSITY",
           carc: str = "50", rarc: str = "M25,N115", actionable: str = "appeal", freq: str = "1", action: str | None = None) -> None:
    """The claim went on day 8, the payer refused 88305 on day 20, and it went again on day `again` (None: never); the item's last day is day `last`.
    `action`: what EMA's report says was done on the claim."""
    line, plan = (("88305", "", 1),), payer["payer_name"].title()
    for day, f in ((dd(8), "1"), *(((dd(again), freq),) if again else ())):
        _send(s, day, freq=f, lines=line, payer=payer["payer_name"], pid="TST01")
    tk = remit(s, trace=F.check_no(1), paid_on=dd(20), payer=payer["payer_name"], claims=[{
        "pcn": F.claim_id(1), "cfi": "MB" if payer is CGS else "12", "received": dd(8), "lines": [ln("88305", 120, 0, [("CO", carc, 120)], svc=DAY.isoformat(), lcn="1", rmk=rarc.split(","))]}])
    item(s, signal=signal, category="denial", carc=carc, rarc=rarc, actionable=actionable, procedure_code="88305", billed_code="88305",
         charge_cents=12000, expected_cents=6100, shortfall_cents=6100, payment_date=dd(20), service_date=DAY.isoformat(), appeal_deadline=dd(last),
         deadline_basis=basis, evidence={"carc_group": "CO"}, line_key=line_key(s, tk), claim_key=f"{tk}-0", transaction_key=tk, **payer)
    load(s, ledger, tmp_path, [charge(F.link_no(1), cpt="88305", amount=120, svc=DAY, status="Denied", primary=plan, payer=plan, action=action),
                               pay(F.link_no(1), F.check_no(1), 0, cpt="88305", svc=DAY, posted=D(2026, 3, 3), primary=plan, payer=plan, reason=f"CO-{carc}"),
                               later(posted=D(2026, 3, 20))])


def _state(s, today: int) -> dict:
    f = dict(s.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    return states.state_of(s.conn, f, today=dd(today))


def _page(s, today: int) -> dict:
    return story.explain(s.conn, "F1", today=dd(today))


@pytest.mark.parametrize("again,today,state,until", [
    # it waits until two weeks before the last day (day 145), then stands on the list while the appeal can still go
    (120, 121, "waiting", 131), (120, 131, "waiting", 131), (120, 132, "work_now", 131), (120, 145, "work_now", 131),
    # sent again inside those two weeks: it is on the list the day after
    (138, 138, "waiting", 138), (138, 139, "work_now", 138),
    # the last day has passed: nothing can go in time any more, so it waits for the answer as before
    (120, 146, "waiting", None),
    # sent again so early that its answer is due long before
    (40, 60, "waiting", None)])
def test_the_wait_ends_while_the_appeal_can_still_go(store, ledger, tmp_path, again, today, state, until):
    _world(store, ledger, tmp_path, again=again)
    x = _state(store, today)
    assert (x["work_state"], x["rule"]) == (state, "work_waiting" if state == "waiting" else "follow_up_due"), x["state_basis"]
    if until:
        assert x["follow_up_on"] == dd(until), x["follow_up_on"]
    elif today == 146:
        assert x["follow_up_on"] > dd(145), x["follow_up_on"]
    else:
        assert dd(today) < x["follow_up_on"] < dd(131), x["follow_up_on"]


def test_an_appeal_faxed_in_time_waits_its_whole_time(store, ledger, tmp_path):
    _world(store, ledger, tmp_path, again=None)
    store.conn.execute("""INSERT INTO faxes (fax_key, direction, finding_id, payer_group, number, purpose, level, status, created_at, sent_at)
                          VALUES ('fx-1', 'out', 'F1', ?, '+15555550100', 'appeal', 1, 'sent', ?, ?)""",
                       (CGS["payer_group"], f"{dd(120)}T15:00:00+00:00", f"{dd(120)}T15:00:00+00:00"))
    store.conn.commit()
    x = _state(store, 140)
    assert (x["work_state"], x["rule"], x["work"]["kind"]) == ("waiting", "work_waiting", "fax") and x["follow_up_on"] > dd(145), x["state_basis"]


@pytest.mark.parametrize("freq", ["7", "1"])
def test_a_commercial_plans_claim_waits_its_whole_time(store, ledger, tmp_path, freq):
    """The claim itself went in time there (day 170; the plan's window closes on day 200), and the plan's new answer opens a window of its own."""
    _world(store, ledger, tmp_path, payer=PLAN, basis="Commercial plans: 180 days is the common default", again=170, last=200, freq=freq,
           signal="DENIED_MISSING_INFO", carc="16", rarc="M76", actionable="correct_and_resubmit")
    x = _state(store, 190)
    assert (x["work_state"], x["rule"]) == ("waiting", "work_waiting") and x["last_window"]["date"] == dd(200) < x["follow_up_on"], (x["follow_up_on"], x["state_basis"])


def test_the_follow_up_with_a_commercial_plan_says_nothing_of_medicares_rule(store, ledger, tmp_path):
    _world(store, ledger, tmp_path, payer=PLAN, basis="Commercial plans: 180 days is the common default", again=100, last=200)
    x = _state(store, 190)
    assert (x["work_state"], x["rule"], x["work"]["kind"]) == ("work_now", "follow_up_due", "resubmitted"), x["state_basis"]
    said = _page(store, 190)["next_step"]["action"]
    assert said.startswith("Follow up with Bigco Health on the resubmitted claim") and "holds no window open" not in said, said


def test_a_corrected_claim_only_emas_report_names_holds_no_window_open_either(store, ledger, tmp_path):
    _world(store, ledger, tmp_path, again=None, action="Submitted Corrected Claim Portal")
    x = _state(store, 135)          # (two weeks before its last day a claim EMA's reports cannot follow any more is on the list all the same)
    assert (x["work_state"], x["rule"], x["work"]["kind"]) == ("work_now", "follow_up_due", "corrected"), (x["work_state"], x["rule"], x["state_basis"])
    said = _page(store, 135)["next_step"]["action"]
    assert "A claim sent again holds no window open: if Medicare KY (CGS J15) has not paid it, send the appeal by Jul 4, 2026." in said, said


@pytest.mark.parametrize("today", [132, 145])
def test_the_step_names_the_appeal_and_its_last_day(store, ledger, tmp_path, today):
    _world(store, ledger, tmp_path)
    nxt = _page(store, today)["next_step"]
    said = nxt["action"]
    assert "A claim sent again holds no window open: if Medicare KY (CGS J15) has not paid it, send the appeal by Jul 4, 2026." in said, said
    assert "Not on file: send it again now" not in " ".join(nxt["steps"]), nxt["steps"]


def test_a_claim_returned_as_unprocessable_names_the_new_claims_last_day(store, ledger, tmp_path):
    """Medicare holds no answer to appeal there: only a new claim within a year of the visit."""
    _world(store, ledger, tmp_path, again=340, last=365, basis=NEW_CLAIM, signal="DENIED_MISSING_INFO", carc="16", rarc="MA130,N286",
           actionable="correct_and_resubmit")
    assert _state(store, 350)["work_state"] == "waiting"
    x = _state(store, 352)
    assert (x["work_state"], x["rule"], x["follow_up_on"]) == ("work_now", "follow_up_due", dd(351)), x["state_basis"]
    nxt = _page(store, 352)["next_step"]
    said = nxt["action"]
    assert said.startswith("Look up the claim sent again on Jan 15, 2027 first: Medicare KY (CGS J15) may have paid it, or still be working on it. If it came "
                           "back again, or is not on file: put the referring provider's full name"), said
    assert "send Medicare KY (CGS J15) a new claim by Feb 9, 2027" in said and "appeal" not in said, said


def test_a_refusal_a_reopening_can_still_fix_waits_until_two_weeks_before_that(store, ledger, tmp_path):
    """Without a remark that Medicare read the record, a wrong diagnosis is a clerical error: a reopening goes for a year from the answer (day 385)."""
    _world(store, ledger, tmp_path, rarc="N115", again=360)
    assert _state(store, 371)["work_state"] == "waiting"
    x = _state(store, 372)
    assert (x["work_state"], x["rule"], x["follow_up_on"]) == ("work_now", "follow_up_due", dd(371)), x["state_basis"]
    said = _page(store, 372)["next_step"]["action"]
    assert "A claim sent again holds no window open: if Medicare KY (CGS J15) has not paid it, ask for the reopening by Mar 1, 2027." in said, said


def test_a_refusal_with_a_reopening_open_waits_past_its_appeal(store, ledger, tmp_path):
    _world(store, ledger, tmp_path, rarc="N115")
    x = _state(store, 140)
    assert x["work_state"] == "waiting" and x["follow_up_on"] > dd(145), (x["follow_up_on"], x["state_basis"])


def test_a_wait_never_asks_for_a_claim_by_a_day_gone_by(store, ledger, tmp_path):
    """"On Jul 31 check the portal. If the payer has no record of it then, send it again in writing before Jul 4."""
    _world(store, ledger, tmp_path, again=140)
    steps = " ".join(_page(store, 146)["next_step"]["steps"])
    assert "send it again in writing before" not in steps, steps


# ---------------------------------------------------------------- work that itself had to go by the last day, recorded near it
# (what EMA's report says was done: ModMed's own words)
ACTIONS = {"appeal": "Submitted Initial Appeal Portal", "records": "Medical Records Sent Paper", "corrected": "Submitted Corrected Claim Portal",
           "reprocess": "Adjustment Request",
           "secondary": "Claim Billed To Secondary Tertiary Insurance"}


def _worked(s, ledger, tmp_path, action: str, on: int, *, payer: dict = PLAN, last: int = 200, note: str | None = None) -> None:
    """The refusal is worked in EMA: the report of day `on` is the first that shows the action. The last day to ask the payer is day `last`."""
    _world(s, ledger, tmp_path, payer=payer, again=None, last=last, basis="Commercial plans: 180 days is the common default" if payer is PLAN else APPEAL)
    plan = payer["payer_name"].title()
    load(s, ledger, tmp_path, [charge(F.link_no(1), cpt="88305", amount=120, svc=DAY, status="Denied", primary=plan, payer=plan, action=action),
                               pay(F.link_no(1), F.check_no(1), 0, cpt="88305", svc=DAY, posted=D(2026, 3, 3), primary=plan, payer=plan, reason="CO-50"),
                               later(posted=dt.date.fromisoformat(dd(on)))])


@pytest.mark.parametrize("kind", list(ACTIONS))
@pytest.mark.parametrize("on,until", [
    (130, 200),         # its usual time is over long before the last day: that decides, as before
    (175, 186),         # two weeks before the last day at the latest, as before
    (183, 190),         # less than a week before that: a week after the work was first seen
    (192, 199),         # the day before the last day at the latest
    (193, None),        # no week is left: what had to go in time went, so its answer gets its usual time
    (200, None), (206, None)])      # (first seen on the last day, or on the first report after it: reports come once a week)
def test_work_recorded_near_the_last_day_gets_time_for_its_answer(store, ledger, tmp_path, kind, on, until):
    """Billers work what closes soonest first, and each of those claims came back the day after its appeal was recorded in EMA: "no answer from
    the payer by" the very day the report first showed it (29 Dec 2026, 126 listed claims played through before the new reports came)."""
    _worked(store, ledger, tmp_path, ACTIONS[kind], on)
    usual = states.response_days(store.conn, PLAN["payer_group"], kind, "commercial")
    x = _state(store, on)
    due = until if until is not None else on + usual
    due = min(due, on + usual)
    assert (x["work_state"], x["rule"], x["work"]["kind"], x["follow_up_on"]) == ("waiting", "work_waiting", kind, dd(due)), (x["follow_up_on"], x["state_basis"])
    assert _state(store, due)["work_state"] == "waiting"
    if 186 <= due < 200:        # (a claim whose last day is further off waits for a report that reaches its day: remitwatch.silence)
        y = _state(store, due + 1)
        assert (y["work_state"], y["rule"]) == ("work_now", "follow_up_due"), y["state_basis"]


def test_a_call_near_the_last_day_holds_nothing(store, ledger, tmp_path):
    """A call asks the payer for nothing that counts: the appeal still has to go, so the claim is on the list the day after."""
    _worked(store, ledger, tmp_path, "Claim In Process", 190)
    x = _state(store, 191)
    assert (x["work_state"], x["rule"], x["work"]["kind"]) == ("work_now", "follow_up_due", "call"), x["state_basis"]


@pytest.mark.parametrize("action,holds", [("Submitted Initial Appeal Portal", True), ("Submitted Corrected Claim Portal", False)])
def test_medicares_appeal_is_the_request_and_a_corrected_claim_is_none(store, ledger, tmp_path, action, holds):
    _worked(store, ledger, tmp_path, action, 140, payer=CGS, last=145)
    x = _state(store, 141)
    assert x["work_state"] == ("waiting" if holds else "work_now"), (x["follow_up_on"], x["state_basis"])


def test_the_billers_own_follow_up_day_still_decides(store, ledger, tmp_path):
    near = dict(filed=True, dated=True)
    assert states.margin_cap(dd(230), dd(190), dd(200), dd(193), **near) == dd(193)
    assert states.margin_cap(dd(230), dd(190), dd(200), None, **near) == dd(197)
    assert states.margin_cap(dd(193), dd(190), dd(200), None, **near) == dd(193)        # (never later than the payer's usual time)


def test_work_of_unknown_age_is_looked_at_at_once(store, ledger, tmp_path):
    """The first report on file shows work of any age: an appeal it holds may be months old, so nothing waits a week more."""
    assert states.margin_cap(dd(230), dd(190), dd(200), None, filed=True) == dd(190)
    assert states.margin_cap(dd(230), dd(206), dd(200), None, filed=True) == dd(206)


def test_a_call_made_after_the_last_day_waits_its_usual_time(store, ledger, tmp_path):
    """There is no window left to keep open, so nothing makes the follow-up due the very day the call was first seen."""
    _worked(store, ledger, tmp_path, "Claim In Process", 206)
    usual = states.response_days(store.conn, PLAN["payer_group"], "call", "commercial")
    x = _state(store, 207)
    assert (x["work_state"], x["rule"], x["follow_up_on"]) == ("waiting", "work_waiting", dd(206 + usual)), (x["follow_up_on"], x["state_basis"])


@pytest.mark.parametrize("before,state", [*((a, ("work_now", "follow_up_due")) for a in ACTIONS.values()), (None, ("expired", "work_unanswered_expired"))])
def test_a_call_about_an_appeal_that_went_in_time_does_not_close_it(store, ledger, tmp_path, before, state):
    """An appeal waits for its answer whatever the windows say. A call about it was then the newest work, and the claim was lost to the
    deadline of an appeal that had gone in time."""
    if before:
        _worked(store, ledger, tmp_path, before, 170)
        load(store, ledger, tmp_path, [charge(F.link_no(1), cpt="88305", amount=120, svc=DAY, status="Denied", primary="Bigco Health", payer="Bigco Health",
                                              action="Claim In Process"),
                                       pay(F.link_no(1), F.check_no(1), 0, cpt="88305", svc=DAY, posted=D(2026, 3, 3), primary="Bigco Health", payer="Bigco Health",
                                           reason="CO-50"),
                                       later(posted=dt.date.fromisoformat(dd(230)))])
    else:
        _worked(store, ledger, tmp_path, "Claim In Process", 230)
    x = _state(store, 231)
    assert (x["work_state"], x["work"]["kind"]) == ("waiting", "call"), x["state_basis"]
    load(store, ledger, tmp_path, [later(posted=dt.date.fromisoformat(dd(290)))])
    y = _state(store, 291)
    assert (y["work_state"], y["rule"]) == state, y["state_basis"]


@pytest.mark.parametrize("payer,again,last,state", [(PLAN, 170, 200, ("work_now", "follow_up_due")), (CGS, 120, 145, ("expired", "work_unanswered_expired"))])
def test_a_call_about_a_claim_sent_again_in_time_does_not_close_it(store, ledger, tmp_path, payer, again, last, state):
    """A claim sent again is the plan's to answer as an appeal is. Original Medicare takes none in place of the appeal, which had to go."""
    plan = payer["payer_name"].title()
    _world(store, ledger, tmp_path, payer=payer, again=again, last=last, basis="Commercial plans: 180 days is the common default" if payer is PLAN else APPEAL)
    rows = [charge(F.link_no(1), cpt="88305", amount=120, svc=DAY, status="Denied", primary=plan, payer=plan, action="Claim In Process"),
            pay(F.link_no(1), F.check_no(1), 0, cpt="88305", svc=DAY, posted=D(2026, 3, 3), primary=plan, payer=plan, reason="CO-50")]
    load(store, ledger, tmp_path, [*rows, later(posted=dt.date.fromisoformat(dd(230)))])
    x = _state(store, 231)
    assert (x["work_state"], x["work"]["kind"]) == ("waiting", "call"), x["state_basis"]
    load(store, ledger, tmp_path, [later(posted=dt.date.fromisoformat(dd(300)))])
    y = _state(store, 301)
    assert (y["work_state"], y["rule"]) == state, y["state_basis"]


@pytest.mark.parametrize("answered,state", [(60, ("expired", "work_unanswered_expired")), (None, ("work_now", "follow_up_due"))])
def test_a_call_after_the_payer_answered_the_appeal_keeps_nothing_open(store, ledger, tmp_path, answered, state):
    """The appeal went in time and the payer refused it again. A call about that months later asks about no request the payer still owes an
    answer to: once every window has closed and the call brought nothing, the claim is lost, not a follow-up for good."""
    _worked(store, ledger, tmp_path, ACTIONS["appeal"], 42)
    if answered:
        remit(store, trace=F.check_no(2), paid_on=dd(answered), payer=PLAN["payer_name"], claims=[{
            "pcn": F.claim_id(1), "cfi": "12", "received": dd(8), "lines": [ln("88305", 120, 0, [("CO", "50", 120)], svc=DAY.isoformat(), lcn="1")]}])
    rows = [charge(F.link_no(1), cpt="88305", amount=120, svc=DAY, status="Denied", primary="Bigco Health", payer="Bigco Health", action="Claim In Process"),
            pay(F.link_no(1), F.check_no(1), 0, cpt="88305", svc=DAY, posted=D(2026, 3, 3), primary="Bigco Health", payer="Bigco Health", reason="CO-50")]
    load(store, ledger, tmp_path, [*rows, later(posted=dt.date.fromisoformat(dd(250)))])
    load(store, ledger, tmp_path, [later(posted=dt.date.fromisoformat(dd(310)))])
    x = _state(store, 311)
    assert (x["work_state"], x["rule"]) == state and x["work"]["kind"] == "call", (x["work_state"], x["rule"], x["state_basis"])


@pytest.mark.parametrize("how,state", [("fax", ("work_now", "follow_up_due")), ("a failed fax", ("expired", "work_unanswered_expired"))])
def test_a_fax_that_went_in_time_stands_beside_a_call_too(store, ledger, tmp_path, how, state):
    """RemitWatch's own record of the appeal: a fax the line delivered on day 100."""
    _worked(store, ledger, tmp_path, "Claim In Process", 230)
    load(store, ledger, tmp_path, [later(posted=dt.date.fromisoformat(dd(290)))])
    f = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    fx = states.facts_of(store.conn, [f], today=dd(291))["F1"]
    fx["rw"]["faxes"].append({"direction": "out", "status": "failed" if "failed" in how else "sent", "created_at": f"{dd(100)}T15:00:00+00:00",
                              "sent_at": f"{dd(100)}T15:01:00+00:00", "purpose": "appeal", "level": 1, "payer_group": f["payer_group"]})
    y = states.decide(fx, dd(291), store.conn)
    assert (y["work_state"], y["rule"]) == state, y["state_basis"]


def test_an_appeal_a_person_took_back_is_no_request(store, ledger, tmp_path):
    """Marked Sent here, then set back to To do: no appeal stands behind the call."""
    _worked(store, ledger, tmp_path, "Claim In Process", 230)
    for status, at in (("appealed", dd(100)), ("open", dd(110))):
        actions.apply_status(store.conn, "F1", status, None, actor="Biller One", at=f"{at}T15:00:00+00:00")
    store.conn.commit()
    load(store, ledger, tmp_path, [later(posted=dt.date.fromisoformat(dd(290)))])
    y = _state(store, 291)
    assert (y["work_state"], y["rule"]) == ("expired", "work_unanswered_expired"), y["state_basis"]


# ---------------------------------------------------------------- what the page of a worked claim says
def _said(s, today: int) -> tuple[str, str, str]:
    """(the state's sentence, what to do, the steps in one line)"""
    nxt = _page(s, today)["next_step"]
    return _state(s, today)["state_basis"], nxt["action"], " ".join(nxt["steps"])


@pytest.mark.parametrize("kind,named", [("appeal", "the appeal"), ("records", "the records sent"), ("corrected", "the corrected claim"), ("reprocess", "the reprocessing request")])
def test_a_check_before_the_last_day_says_why_it_is_back_so_soon(store, ledger, tmp_path, kind, named):
    """The payer is not late yet: what counts is whether it has the request while a new one can still go."""
    _worked(store, ledger, tmp_path, ACTIONS[kind], 183)
    _basis, do, steps = _said(store, 191)
    assert do == (f"Check that Bigco Health has {named} (first on EMA's report of Aug 11, 2026): no answer is on file, and nothing new can go after "
                  "Aug 28, 2026."), do
    assert "It is there: Log what happened > In process" in steps and "Nothing there: send it again by Aug 28, 2026" in steps, steps
    assert "whether it received" not in steps, steps


def test_an_answer_that_is_late_is_asked_for_with_the_last_day(store, ledger, tmp_path):
    _worked(store, ledger, tmp_path, ACTIONS["appeal"], 140)
    _basis, do, _steps = _said(store, 190)
    assert do == ("Follow up with Bigco Health on the appeal (first on EMA's report of Jun 29, 2026): no answer by Aug 13, 2026. Nothing new can go after "
                  "Aug 28, 2026."), do


def test_once_the_last_day_has_passed_the_page_no_longer_names_it(store, ledger, tmp_path):
    """The appeal went in time, and its answer is late: that stays the thing to ask for. Nothing asks for a new one by a day gone by."""
    _worked(store, ledger, tmp_path, ACTIONS["appeal"], 183)
    _basis, do, steps = _said(store, 240)
    assert do == "Follow up with Bigco Health on the appeal (first on EMA's report of Aug 11, 2026): no answer by Aug 18, 2026.", do
    assert "send it again" not in steps and "Nothing on file: every window for a new request has closed (the last on Aug 28, 2026)." in steps, steps


@pytest.mark.parametrize("on,today", [(190, 191), (150, 187)])
def test_beside_a_call_the_page_names_the_request_that_still_has_to_go(store, ledger, tmp_path, on, today):
    _worked(store, ledger, tmp_path, "Claim In Process", on)
    basis, do, steps = _said(store, today)
    late = on == 150
    assert do.startswith("Ask Bigco Health what came of the call or portal check (first on EMA's report of " + ("Jul 9, 2026): no answer by Aug 14, 2026. A call holds"
                                                                                                           if late else "Aug 18, 2026). A call holds")), do
    assert "dispute the denial with the note by Aug 28, 2026" in do and "send it again" not in f"{do} {steps}", (do, steps)
    assert ("no answer from the payer by Aug 14, 2026: follow up" if late else "; it holds no window open, so act by Aug 28, 2026") in basis, basis


def test_while_a_call_waits_the_page_names_the_day_the_request_has_to_go(store, ledger, tmp_path):
    """"If the payer has no record of it then, send it again in writing": of a call."""
    _worked(store, ledger, tmp_path, "Claim In Process", 150)
    _basis, do, steps = _said(store, 160)
    assert do.startswith("Wait for what Bigco Health does after the call or portal check (first on EMA's report of Jul 9, 2026); look again on Aug 14, 2026"), do
    assert "A call holds no window open: not paid or reprocessed by then, " in steps and "by Aug 28, 2026" in steps and "send it again" not in steps, steps


def test_a_call_after_the_last_day_asks_for_nothing_that_can_no_longer_go(store, ledger, tmp_path):
    _worked(store, ledger, tmp_path, "Claim In Process", 206)
    _basis, do, steps = _said(store, 207)
    assert do.startswith("Wait for what Bigco Health does") and "holds no window open" not in steps and "Aug 28, 2026" not in f"{do} {steps}", (do, steps)


def test_a_claim_sent_to_another_insurer_is_not_one_sent_again_to_medicare():
    """What Medicare may still answer, and what still has to go to it, is said only of a claim sent again to Medicare."""
    refused = dict(CGS, deadline_basis=APPEAL)
    for kind in ("resubmitted", "corrected"):
        assert story._sent_again(refused, {"work": {"kind": kind}})
        assert not story._sent_again(refused, {"work": {"kind": kind, "other_payer": True, "payer": "Bigco Health"}})
        assert not story._sent_again(dict(PLAN, deadline_basis=APPEAL), {"work": {"kind": kind}})
    assert not story._sent_again(refused, {"work": {"kind": "appeal"}}) and not story._sent_again(refused, {})


@pytest.mark.parametrize("work,said", [
    (dict(kind="appeal", date="2026-04-01", dated_by="event"), "sent Apr 1, 2026"),
    (dict(kind="call", date="2026-04-01", dated_by="note_date", source="ar"), "made Apr 1, 2026"),
    (dict(kind="appeal", date="2026-04-01", dated_by="first_seen", source="production"), "first on EMA's report of Apr 1, 2026"),
    (dict(kind="call", date="2026-04-01", dated_by="first_seen", source="ar"), "first on EMA's A/R of Apr 1, 2026"),
    (dict(kind="call", date="2026-04-01", dated_by="first_report"), "made on a date nobody recorded"), (dict(kind="appeal"), "sent on a date nobody recorded")])
def test_a_report_day_is_never_told_as_the_day_a_person_sent_something(work, said):
    assert story._work_dated(work) == said
