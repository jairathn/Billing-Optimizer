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

import pytest

from remitwatch import states, story
from tests import ema_fixtures as F
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_sent_again_without_a_fix import DAY, _send, dd
from tests.test_states import D, charge, item, later, ledger, line_key, ln, load, pay, remit  # noqa: F401
from tests.test_story import _env  # noqa: F401  (fixture, as the suite imports it)

CGS = {"payer_name": "KY MEDICARE TEST", "payer_group": "Medicare KY (CGS J15)", "payer_kind": "medicare"}
PLAN = {"payer_name": "BIGCO HEALTH", "payer_group": "Bigco Health", "payer_kind": "commercial"}
APPEAL = "Medicare Part B: redetermination within 120 days of receipt of the remittance (42 CFR 405.942)"
NEW_CLAIM = "Medicare Part B: a claim returned as unprocessable (MA130) is fixed by sending a new claim within 1 calendar year of the date of service"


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
