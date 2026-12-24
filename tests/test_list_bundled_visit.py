"""
Work now items about a visit bundled into a surgery that needed no appeal (the judges' read of 11 Dec 2026: 162 sampled
Work now items read against every raw row, 56 wrong; this is the visit with modifier 57's).

  P1  A visit billed with 57 beside a 90-day surgery and denied as bundled, when the same clinician had biopsied the
      patient six weeks before (and done Mohs since): the decision for surgery was made at the biopsy visit, so the visit
      is the surgery's pre-op care inside its global package and the payer owes nothing for it. It was listed as an
      appeal for the visit's whole rate. The rules cannot read the note, so it is a check of the note at $0: let it go
      unless the note shows a separate new problem (then a corrected claim with 25, never an appeal with 57).

Every patient, claim, payer, clinician, code and amount is invented (tests/ema_fixtures.py and the builders of
tests/test_sweep_fix3.py); each test runs detection on the server's file store and on the compact in-memory image the
serverless site builds.
"""
from __future__ import annotations

import datetime as dt
import json

import pytest

from remitwatch import actions, insights, stakes, states, story
from tests import ema_fixtures as F
from tests.test_sweep_fix3 import _env, brief, items, kind, ln, remit, run, state_now, world  # noqa: F401

D = dt.date
NPI_A, NPI_B = "1999999991", "1999999992"      # two invented clinicians of the practice
SURGERY = D(2026, 6, 15)
TODAY = "2026-08-03"


def p1_world(store, *, n: int, before: int | None = 40, before_npi: str = NPI_A, before_code: str = "11104",
             mods: tuple = ("57",), visit_npi: str = NPI_A, more: tuple = ()) -> str:
    """Claim n: the surgery day. 99215 with `mods` denied as bundled (CO-97, $0 paid) beside 14020-79 (a 90-day repair, paid)
    and 17313-79 (paid), all by `visit_npi`, answered July 10. When `before` is given, the same patient's earlier claim:
    `before` days before the surgery, a new-patient visit 99204-25 and `before_code` by `before_npi`, both paid. `more`: the
    patient's other earlier claims, (days before the surgery, clinician, code), each that code alone, paid. Returns the
    surgery claim's id. The payer's usual rate for 99215 ($110.00) comes from 25 other visits it paid in May."""
    s = SURGERY.isoformat()
    remit(store, trace=f"77{n:02d}0009", paid_on="2026-05-29", payer="TESTCARE HEALTH",
          claims=[{"pcn": F.claim_id(n + 100 + i), "npi": NPI_B,
                   "lines": [ln("99215", 220, 110.00, [("CO", "45", 110.00)], svc="2026-05-04", allowed=110.00)]} for i in range(25)])
    if before is not None:
        b = (SURGERY - dt.timedelta(days=before)).isoformat()
        remit(store, trace=f"77{n:02d}0001", paid_on=(SURGERY - dt.timedelta(days=before - 20)).isoformat(), payer="TESTCARE HEALTH",
              claims=[{"pcn": F.claim_id(n + 50), "npi": before_npi,
                       "lines": [ln("99204", 180, 95.00, [("CO", "45", 85.00)], svc=b, allowed=95.00, mods='["25"]'),
                                 ln(before_code, 160, 70.00, [("CO", "45", 90.00)], svc=b, allowed=70.00)]}])
    for i, (days, npi, code) in enumerate(more):
        b = (SURGERY - dt.timedelta(days=days)).isoformat()
        remit(store, trace=f"77{n:02d}00{3 + i}", paid_on=(SURGERY - dt.timedelta(days=days - 15)).isoformat(), payer="TESTCARE HEALTH",
              claims=[{"pcn": F.claim_id(n + 60 + i), "npi": npi,
                       "lines": [ln(code, 300, 150.00, [("CO", "45", 150.00)], svc=b, allowed=150.00)]}])
    remit(store, trace=f"77{n:02d}0002", paid_on="2026-07-10", payer="TESTCARE HEALTH", claims=[
        {"pcn": F.claim_id(n), "npi": visit_npi,
         "lines": [ln("99215", 220, 0.00, [("CO", "97", 220.00)], svc=s, mods=json.dumps(list(mods))),
                   ln("14020", 1200, 610.00, [("CO", "45", 590.00)], svc=s, allowed=610.00, mods='["79"]'),
                   ln("17313", 900, 440.00, [("CO", "45", 460.00)], svc=s, allowed=440.00, mods='["79"]')]}])
    return F.claim_id(n)


def visit_item(store, pcn):
    got = [r for r in items(store) if r["patient_control_number"] == pcn and r["procedure_code"] == "99215"]
    assert len(got) == 1, brief(items(store))
    return got[0]


def started(store, pcn, day=TODAY):
    """Biller One presses Started on the closed visit: it is on the list again after the next run, as a check of the note."""
    r = visit_item(store, pcn)
    assert (r["work_state"], r["state_rule"], r["shortfall_cents"]) == ("done", "preop_visit", 0), brief([r])
    assert actions.apply_status(store.conn, r["finding_id"], "in_progress", "reading the note", None, "Biller One", at=f"{day}T14:00:00+00:00")
    store.conn.commit()
    run(store, day)
    r = visit_item(store, pcn)
    assert (r["status"], r["work_state"], r["state_rule"], r["shortfall_cents"]) == ("in_progress", "work_now", "preop_visit", 0), brief([r])
    return r


def test_p1_a_visit_with_57_on_a_surgery_the_same_clinician_planned_at_a_biopsy_is_closed_at_nothing(world):
    """The judges' case: the same clinician's new-patient visit with a biopsy about six weeks (40 days) before the surgery day,
    and the 99215 billed with 57 beside the 90-day repair denied as bundled. Listed once as an appeal of the visit's rate, then in
    Work now at $0 as "Check the note first"; read by hand on 24 Dec 2026, each of the 74 such rows on the billers' list was not
    owed, so it is done: $0 in the list and the drawer alike, its proof the biopsy, and Started puts it back as the check of the
    note, whose step is "let it go unless the note shows a separate new problem (then 25)". Never in a bulk appeal, never a packet."""
    store, _lg = world
    pcn = p1_world(store, n=21)
    run(store, TODAY)
    r = visit_item(store, pcn)
    assert r["signal"] == "EM_BUNDLED_MOD57_MAJOR", brief([r])
    ev = json.loads(r["evidence"])
    assert ev["preop"]["kind"] == "biopsy" and ev["preop"]["codes"] == ["11104"], ev.get("preop")
    assert ev["preop"]["date"] == (SURGERY - dt.timedelta(days=40)).isoformat() and ev["preop"]["days_before"] == 40, ev["preop"]
    assert "planned at the biopsy" in r["title"], r["title"]
    assert (r["work_state"], r["state_rule"], r["shortfall_cents"]) == ("done", "preop_visit", 0), brief([r])
    assert r["expected_cents"] == 11000, r["expected_cents"]     # the visit's rate stays its expected amount
    assert r["appeal_block"] is not None, r["appeal_block"]
    assert "pre-op care" in r["state_basis"] and "press Started" in r["state_basis"] and len(r["state_basis"]) <= 300, r["state_basis"]
    proof = states.state_of(store.conn, r, today=TODAY)["evidence"]
    assert any(x["kind"] == "proof" and "11104" in x["text"] and "40 days before" in x["text"] for x in proof), proof
    store.conn.row_factory = None
    closed = story.explain(store.conn, r["finding_id"], today=TODAY)["next_step"]
    assert closed["action"].startswith("Nothing to do") and "build_packet" not in closed["buttons"], closed
    r = started(store, pcn)
    assert "Check the note first" in r["state_basis"] and "pre-op care" in r["state_basis"], r["state_basis"]
    store.conn.row_factory = None
    out = story.explain(store.conn, r["finding_id"], today=TODAY)
    nxt = out["next_step"]
    assert nxt["route"] == "decide" and nxt["action"].startswith("Check the note first"), nxt["action"]
    assert nxt["expected_cents"] == r["shortfall_cents"] == 0, (nxt["expected_cents"], nxt["expected_basis"])
    assert nxt["expected_basis"].startswith("nothing: pre-op care"), nxt["expected_basis"]
    assert "let_go" in nxt["buttons"] and "build_packet" not in nxt["buttons"] and not nxt["appeal_ok"], nxt["buttons"]
    assert any("25" in s and "corrected claim" in s for s in nxt["steps"]), nxt["steps"]
    assert states.WORK_AGAIN.get(r["state_rule"]) == "check", states.WORK_AGAIN.get(r["state_rule"])
    assert insights.work_type(r["signal"], r["actionable"], r["carc"]) == "note"


@pytest.mark.parametrize("case", ["mohs_series", "with_24", "other_clinician_before_the_series"])
def test_p1_a_mohs_session_of_the_same_series_or_a_visit_with_24_and_57_too(world, case):
    """The same clinician biopsied the patient 47 days before and did a Mohs session 19 days before (17313, the same series):
    the session planned it as well. The judges' visit was billed 24,57 (inside the earlier surgery's global period, and the
    decision modifier). Another clinician's biopsy 52 days before, before the same clinician's own biopsy 31 days before,
    leaves that biopsy the decision. Each is closed at $0."""
    store, _lg = world
    pcn = {"mohs_series": lambda: p1_world(store, n=22, before=19, before_code="17313", more=((47, NPI_A, "11104"),)),
           "with_24": lambda: p1_world(store, n=22, mods=("24", "57")),
           "other_clinician_before_the_series": lambda: p1_world(store, n=22, before=31, more=((52, NPI_B, "11106"),))}[case]()
    run(store, TODAY)
    r = visit_item(store, pcn)
    assert (r["signal"], r["work_state"], r["state_rule"], r["shortfall_cents"]) == ("EM_BUNDLED_MOD57_MAJOR", "done", "preop_visit", 0), brief([r])
    pre = json.loads(r["evidence"])["preop"]
    assert pre["kind"] == ("mohs" if case == "mohs_series" else "biopsy"), pre
    assert pre["days_before"] == {"mohs_series": 19, "with_24": 40, "other_clinician_before_the_series": 31}[case], pre


@pytest.mark.parametrize("case", ["referral_after_an_earlier_mohs", "mohs_with_no_biopsy", "referral_after_the_biopsy",
                                  "referral_the_same_day"])
def test_p1_a_surgery_the_visit_may_have_decided_stays_an_appeal_at_its_rate(world, case):
    """The review of 11 Dec 2026 (F3): the same clinician's earlier procedure plans this surgery only when it is of the same
    series. The same clinician's Mohs surgery 38 days before (another lesion, no biopsy of theirs before it) and another
    clinician's biopsy 9 days before (a new lesion, referred): the decision for this surgery can only have been made at this
    visit, so the item stays the appeal at the visit's $110.00, as the other_clinician control does. So does a Mohs session
    with no biopsy by the same clinician before it in the 60 days (it may be another lesion's), and another clinician's
    biopsy after (or on the day of) the same clinician's own biopsy."""
    store, _lg = world
    pcn = {"referral_after_an_earlier_mohs": lambda: p1_world(store, n=25, before=38, before_code="17313", more=((9, NPI_B, "11106"),)),
           "mohs_with_no_biopsy": lambda: p1_world(store, n=25, before=26, before_code="17313"),
           "referral_after_the_biopsy": lambda: p1_world(store, n=25, before=44, more=((11, NPI_B, "11106"),)),
           "referral_the_same_day": lambda: p1_world(store, n=25, before=33, more=((33, NPI_B, "11106"),))}[case]()
    run(store, TODAY)
    r = visit_item(store, pcn)
    assert r["signal"] == "EM_BUNDLED_MOD57_MAJOR" and "preop" not in json.loads(r["evidence"]), (case, r["title"])
    assert r["state_rule"] != "preop_visit" and r["shortfall_cents"] == 11000, (case, brief([r]))
    store.conn.row_factory = None
    nxt = story.explain(store.conn, r["finding_id"], today=TODAY)["next_step"]
    assert nxt["expected_cents"] == 11000 and "pre-op care" not in nxt["action"], (case, nxt["action"])


@pytest.mark.parametrize("case", ["other_clinician", "too_long_before", "nothing_before", "same_day_only"])
def test_p1_controls_a_visit_that_may_be_the_decision_stays_an_appeal_at_its_rate(world, case):
    """Controls that stay listed as before (an appeal of the visit with 57 at its rate): another clinician biopsied the patient
    (a referral: the surgeon's own first visit can be the decision); the biopsy was 75 days before (over 60); nothing before;
    a biopsy only on the surgery day itself (that day's own services decide nothing about an earlier decision)."""
    store, _lg = world
    pcn = {"other_clinician": lambda: p1_world(store, n=23, before_npi=NPI_B),
           "too_long_before": lambda: p1_world(store, n=23, before=75),
           "nothing_before": lambda: p1_world(store, n=23, before=None),
           "same_day_only": lambda: p1_world(store, n=23, before=0)}[case]()
    run(store, TODAY)
    r = visit_item(store, pcn)
    assert r["signal"] == "EM_BUNDLED_MOD57_MAJOR" and "preop" not in json.loads(r["evidence"]), (case, r["title"])
    assert r["state_rule"] != "preop_visit" and (r["shortfall_cents"] or 0) > 0, (case, brief([r]))


def test_p1_a_persons_work_decides_before_the_check_of_the_note(world):
    """A person who appealed it anyway (Sent) is followed up as any appeal: the person's status decides, never this rule,
    and the item is sized at its rate again while that work waits."""
    store, _lg = world
    pcn = p1_world(store, n=24)
    run(store, TODAY)
    r = visit_item(store, pcn)
    assert r["state_rule"] == "preop_visit"
    assert actions.apply_status(store.conn, r["finding_id"], "appealed", "Appeal faxed with the note", None, "Biller One",
                                at=f"{TODAY}T15:00:00+00:00")
    store.conn.commit()
    run(store, TODAY)
    r = visit_item(store, pcn)
    assert r["state_rule"] != "preop_visit" and r["work_state"] == "waiting", brief([r])
    assert (r["shortfall_cents"] or 0) > 0, brief([r])


def test_p1_the_check_of_the_note_is_worth_nothing_in_the_ranking_never_the_visits_rate(world, monkeypatch):
    """The release review's critic-1: the check of the note is sized $0 and keeps the visit's rate ($110.00) as its expected
    amount, yet the ranking fell back to that rate (expected less paid) for an item with nothing at stake, so a $0 check
    sat above real money on the Worklist ('Worth about $110.00 of $0.00'), and Ask's likely worth said $110. The ranking
    now gives it $0 and says why, so the lists, Ask and the drawer rank it as the check it is, below a denial with money."""
    from remitwatch import ask_items, selfcheck
    store, _lg = world
    pcn = p1_world(store, n=21)
    run(store, TODAY)
    r = started(store, pcn)
    assert (r["state_rule"], r["shortfall_cents"], r["expected_cents"]) == ("preop_visit", 0, 11000), brief([r])
    assert (r["expected_value_cents"], r["recovery_rate"]) == (0, None), (r["expected_value_cents"], r["recovery_basis"])
    assert r["recovery_basis"].startswith("A check at $0"), r["recovery_basis"]
    # Ask's likely worth reads the same figure (its words pass Ask's check for names, which needs a live store: not here)
    monkeypatch.setattr(ask_items, "_said", lambda text, secrets=(), cap=0: text)
    assert ask_items._ranked(r, {}, ())["likely_worth"] == 0, ask_items._ranked(r, {}, ())
    assert selfcheck.ZERO_CHECK_RULES == {states.PREOP_RULE, states.PATIENT_SIDE_CREDIT_RULE}       # selfcheck's copy of the rules
    # the Worklist's order (api._value_sql): the same denial with money ranks above the check at $0
    money = dict(r, state_rule="open", shortfall_cents=11000)
    assert selfcheck.expected_value_cases(money, {})[0] > 0
    store.conn.row_factory = None
    nxt = story.explain(store.conn, r["finding_id"], today=TODAY)["next_step"]
    assert nxt["expected_cents"] == 0 and not nxt["ranked_cents"], (nxt["expected_cents"], nxt["ranked_cents"])
def test_p1_a_persons_started_keeps_the_check_of_the_note(world):
    """The release review's critic-3. A person presses Started on the closed visit (starting to read its note). The next run
    kept the Started but dropped the check: the visit's $110.00 at stake again, "Appeal to ...: Modifier 57: the decision
    ... was made at this visit", the packet and Mark sent, which is what the check found unlikely. A person's Started
    keeps the check: $0 in the list and the drawer, its words and its choices (Let go, or a corrected claim with 25, or the
    appeal with the note), the Started named on top. A person's Sent still decides (the test above)."""
    store, _lg = world
    pcn = p1_world(store, n=25)
    run(store, TODAY)
    r = visit_item(store, pcn)
    assert (r["work_state"], r["state_rule"]) == ("done", "preop_visit"), brief([r])
    assert actions.apply_status(store.conn, r["finding_id"], "in_progress", "reading the note", None, "Biller One",
                                at=dt.datetime.now(dt.timezone.utc).isoformat())
    store.conn.commit()
    # at once, before the next run, the drawer has the check
    store.conn.row_factory = None
    before = story.explain(store.conn, r["finding_id"], today=TODAY)["next_step"]
    assert (before["route"], before["expected_cents"]) == ("decide", 0) and before["action"].startswith("Check the note first"), before["action"]
    nxt_day = (dt.date.fromisoformat(TODAY) + dt.timedelta(days=1)).isoformat()
    run(store, nxt_day)
    r = visit_item(store, pcn)
    assert (r["status"], r["work_state"], r["state_rule"], r["shortfall_cents"]) == ("in_progress", "work_now", "preop_visit", 0), brief([r])
    # the person and the day do not fit on top of this check's words whole (N2 below): the person does
    assert r["state_basis"].startswith("Started by Biller One. Check the note first"), r["state_basis"]
    assert r["state_basis"].endswith("unless the note shows a separate new problem"), r["state_basis"]
    assert insights.work_type(r["signal"], r["actionable"], r["carc"], r["state_rule"]) == "check"
    store.conn.row_factory = None
    nxt = story.explain(store.conn, r["finding_id"], today=nxt_day)["next_step"]
    assert (nxt["route"], nxt["expected_cents"]) == ("decide", 0), (nxt["route"], nxt["action"])
    assert (nxt["action"], nxt["steps"], nxt["buttons"]) == (before["action"], before["steps"], before["buttons"]), nxt["action"]
    assert "build_packet" not in nxt["buttons"] and not nxt["appeal_ok"], nxt["buttons"]


def test_p1_a_persons_started_after_their_sent_works_the_appeal_they_sent(world):
    """The review of 14 Dec 2026 (N1). Biller One read the note, found a separate new problem, appealed on the payer's portal
    and marked it Sent: the next run waits on that appeal at the visit's $110.00. Weeks later she presses Started to work
    the payer's answer or the next level. The next run threw her appeal away: the check of the note again at $0, "Let it go
    with that reason unless the note shows a separate new problem", which her Sent had already answered. A person's Sent
    ends the check: her Started works the appeal she sent, at the visit's rate, in the list and the drawer alike."""
    store, _lg = world
    pcn = p1_world(store, n=26)
    run(store, TODAY)
    r = visit_item(store, pcn)
    assert r["state_rule"] == "preop_visit", brief([r])
    assert actions.apply_status(store.conn, r["finding_id"], "appealed", "Appealed on the portal with the note", None, "Biller One",
                                at=f"{TODAY}T15:00:00+00:00")
    store.conn.commit()
    run(store, TODAY)
    r = visit_item(store, pcn)
    assert (r["status"], r["work_state"], r["shortfall_cents"]) == ("appealed", "waiting", 11000), brief([r])
    later = "2026-09-12"
    assert actions.apply_status(store.conn, r["finding_id"], "in_progress", "working the answer", None, "Biller One",
                                at=f"{later}T15:00:00+00:00")
    store.conn.commit()
    run(store, later)
    r = visit_item(store, pcn)
    assert (r["status"], r["work_state"], r["state_rule"], r["shortfall_cents"]) == ("in_progress", "work_now", "person_started", 11000), \
        (r["state_rule"], r["shortfall_cents"], r["state_basis"])
    assert r["state_basis"] == "Started by Biller One on Sep 12, 2026", r["state_basis"]
    assert "Check the note first" not in r["state_basis"] and "Let it go" not in r["state_basis"], r["state_basis"]
    store.conn.row_factory = None
    nxt = story.explain(store.conn, r["finding_id"], today=later)["next_step"]
    assert (nxt["route"], nxt["expected_cents"]) == ("appeal", r["shortfall_cents"]), (nxt["route"], nxt["action"])
    assert not nxt["action"].startswith("Check the note first"), nxt["action"]


@pytest.mark.parametrize("case", ["sent", "fax", "sent_again"])
def test_p1_a_persons_started_after_their_sent_and_to_do_keeps_the_check_the_to_do_shows(world, case):
    """The second review of 14 Dec 2026 (N3). Biller One marked the check Sent by mistake on Aug 3 (the next run waits at the
    visit's $110.00), set it back to To do on Aug 10 (the check of the note again, at $0: her Sent is set aside once she
    reopened it) and pressed Started on Aug 12 to read the note. The next run dropped the check: the payer's appeal at
    $110.00, "Appeal to ...: Modifier 57", with nothing new since the To do. A Sent before the person's newest To do ends
    nothing: the Started keeps the check the To do showed, at $0, in the list and the drawer alike. "fax": the Sent of Aug
    3 is a fax sent through the app (the fax and the Sent it marks), set aside the same way. "sent_again": she sent it
    once more after the To do, an hour later on the same day, so the Started works what she sent (N1), at $110.00."""
    store, _lg = world
    pcn = p1_world(store, n=28)
    run(store, TODAY)
    r = visit_item(store, pcn)
    assert r["state_rule"] == "preop_visit", brief([r])
    fid = r["finding_id"]
    if case == "fax":
        actions.ensure_fax_tables(store.conn)
        store.conn.execute("""INSERT INTO faxes (fax_key, direction, finding_id, payer_group, number, purpose, level, provider, status,
                              created_at, sent_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                           ("out:fake:p1n3:appeal:1:1", "out", fid, "Testcare Health", "8005550142", "appeal", 1, "fake", "sent",
                            f"{TODAY}T14:00:00+00:00", f"{TODAY}T14:05:00+00:00", f"{TODAY}T14:05:00+00:00"))
    assert actions.apply_status(store.conn, fid, "appealed", "sent by mistake", None, "Biller One", at=f"{TODAY}T15:00:00+00:00")
    store.conn.commit()
    run(store, TODAY)
    r = visit_item(store, pcn)
    assert (r["status"], r["work_state"], r["shortfall_cents"]) == ("appealed", "waiting", 11000), brief([r])
    todo = "2026-08-10"
    assert actions.apply_status(store.conn, fid, "open", "not sent after all", None, "Biller One", at=f"{todo}T15:00:00+00:00")
    store.conn.commit()
    run(store, todo)
    r = visit_item(store, pcn)
    assert (r["status"], r["work_state"], r["state_rule"], r["shortfall_cents"]) == ("open", "work_now", "preop_visit", 0), brief([r])
    store.conn.row_factory = None
    at_todo = story.explain(store.conn, fid, today=todo)["next_step"]
    assert (at_todo["route"], at_todo["expected_cents"]) == ("decide", 0), (at_todo["route"], at_todo["action"])
    if case == "sent_again":
        assert actions.apply_status(store.conn, fid, "appealed", "appealed with the note", None, "Biller One",
                                    at=f"{todo}T16:00:00+00:00")
        store.conn.commit()
    started = "2026-08-12"
    assert actions.apply_status(store.conn, fid, "in_progress", "reading the note", None, "Biller One", at=f"{started}T15:00:00+00:00")
    store.conn.commit()
    run(store, started)
    r = visit_item(store, pcn)
    store.conn.row_factory = None
    nxt = story.explain(store.conn, fid, today=started)["next_step"]
    if case == "sent_again":
        assert (r["status"], r["work_state"], r["state_rule"], r["shortfall_cents"]) == ("in_progress", "work_now", "person_started", 11000), \
            (r["state_rule"], r["shortfall_cents"], r["state_basis"])
        assert (nxt["route"], nxt["expected_cents"]) == ("appeal", 11000), (nxt["route"], nxt["action"])
        return
    assert (r["status"], r["work_state"], r["state_rule"], r["shortfall_cents"]) == ("in_progress", "work_now", "preop_visit", 0), \
        (r["state_rule"], r["shortfall_cents"], r["state_basis"])
    assert r["state_basis"].startswith("Started by Biller One") and "Check the note first" in r["state_basis"], r["state_basis"]
    assert insights.work_type(r["signal"], r["actionable"], r["carc"], r["state_rule"]) == "check"
    assert (nxt["route"], nxt["expected_cents"]) == ("decide", 0), (nxt["route"], nxt["action"])
    assert (nxt["action"], nxt["steps"], nxt["buttons"]) == (at_todo["action"], at_todo["steps"], at_todo["buttons"]), nxt["action"]
    assert "build_packet" not in nxt["buttons"] and not nxt["appeal_ok"], nxt["buttons"]


@pytest.mark.parametrize("who,lead", [("Biller One", "Started by Biller One. "),
                                      ("Biller Two of the Invented Front Desk Team", "Started. ")])
def test_p1_a_persons_started_on_the_check_keeps_its_words_whole(world, who, lead):
    """The review of 14 Dec 2026 (N2). The Started went on top of the check's words, which already filled most of the 300
    characters an item's state keeps, and the whole was cut at 300: the list's hover and the stored state ended "Let it go
    with that reason unless the note shows a separate", the words "new problem" gone. The Started is named on top in as
    few words as leave the check's own words whole: the person and the day, else the person, else the word alone (a long
    invented name). The drawer has the person and the day in the item's history either way."""
    store, _lg = world
    pcn = p1_world(store, n=27)
    run(store, TODAY)
    r = visit_item(store, pcn)
    todo = f"Check the note first: {stakes.preop_step(r)}. Let it go with that reason unless the note shows a separate new problem"
    assert (r["work_state"], r["state_rule"]) == ("done", "preop_visit"), brief([r])
    later = "2026-09-12"
    assert actions.apply_status(store.conn, r["finding_id"], "in_progress", "reading the note", None, who,
                                at=f"{later}T15:00:00+00:00")
    store.conn.commit()
    run(store, later)
    r = visit_item(store, pcn)
    assert (r["status"], r["state_rule"], r["shortfall_cents"]) == ("in_progress", "preop_visit", 0), brief([r])
    assert r["state_basis"] == lead + todo and len(r["state_basis"]) <= 300, (len(r["state_basis"]), r["state_basis"])
