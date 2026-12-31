"""
Work now items about a visit bundled into a surgery that needed no appeal (the judges' read of 11 Dec 2026: 162 sampled
Work now items read against every raw row, 56 wrong; this is the visit with modifier 57's).

  P1  A visit billed with 57 beside a 90-day surgery and denied as bundled, when the same clinician had biopsied the
      patient six weeks before (and done Mohs since). That read took the surgery to be decided at the biopsy visit and the
      visit to be its pre-op care, and such visits were closed at $0. The remittances say otherwise (the count of 30 Dec
      2026: insurers paid about half of the ones refused on the day of a surgery planned before, once they were asked
      again), and a biopsy proves no decision: the pathology and the visit after it can. So the visit stays on the list at
      its price, the page says the biopsy came first and that the note has to show this visit decided the surgery, and
      says when to let it go.

Every patient, claim, payer, clinician, code and amount is invented (tests/ema_fixtures.py and the builders of
tests/test_sweep_fix3.py); each test runs detection on the server's file store and on the compact in-memory image the
serverless site builds.
"""
from __future__ import annotations

import datetime as dt
import json

import pytest

from remitwatch import appeals, insights, story
from tests import ema_fixtures as F
from tests.test_sweep_fix3 import _env, brief, items, kind, ln, remit, run, world  # noqa: F401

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


@pytest.mark.parametrize("case", ["biopsy", "mohs_series", "with_24", "other_clinician_before_the_series"])
def test_p1_a_visit_with_57_after_the_same_clinicians_biopsy_stays_on_the_list_at_its_price(world, case):
    """The same clinician's new-patient visit with a biopsy 40 days before the surgery day, and the 99215 billed with 57 beside the
    90-day repair denied as bundled. Also: their biopsy 47 days before and their Mohs session 19 days before (17313, the same
    series); the visit billed 24,57; and another clinician's biopsy 52 days before their own of 31 days before. What came first is
    named and asked about, and closes nothing: the visit's $110.00 stay at stake, in the list and the drawer alike."""
    store, _lg = world
    pcn = {"biopsy": lambda: p1_world(store, n=21),
           "mohs_series": lambda: p1_world(store, n=22, before=19, before_code="17313", more=((47, NPI_A, "11104"),)),
           "with_24": lambda: p1_world(store, n=22, mods=("24", "57")),
           "other_clinician_before_the_series": lambda: p1_world(store, n=22, before=31, more=((52, NPI_B, "11106"),))}[case]()
    run(store, TODAY)
    r = visit_item(store, pcn)
    assert (r["signal"], r["work_state"], r["state_rule"], r["shortfall_cents"], r["expected_cents"]) == \
        ("EM_BUNDLED_MOD57_MAJOR", "work_now", "open", 11000, 11000), brief([r])
    pre = json.loads(r["evidence"])["preop"]
    days = {"biopsy": 40, "mohs_series": 19, "with_24": 40, "other_clinician_before_the_series": 31}[case]
    on = SURGERY - dt.timedelta(days=days)
    assert (pre["kind"], pre["date"], pre["days_before"]) == ("mohs" if case == "mohs_series" else "biopsy", on.isoformat(), days), pre
    what = f"{'Mohs surgery' if case == 'mohs_series' else 'biopsy'} of {on:%b} {on.day}, {on.year}"
    assert f"the same clinician's {what} (" in r["title"] and r["title"].endswith("so the note has to show this visit decided the surgery"), r["title"]
    assert "nothing is owed" not in r["state_basis"].lower() and "press Started" not in r["state_basis"], r["state_basis"]
    assert insights.work_type(r["signal"], r["actionable"], r["carc"], r["state_rule"]) == "note"
    box = appeals.next_step(dict(r, evidence=json.loads(r["evidence"])))
    store.conn.row_factory = None
    nxt = story.explain(store.conn, r["finding_id"], today=TODAY)["next_step"]
    assert (nxt["route"], nxt["expected_cents"]) == ("appeal", 11000), (nxt["route"], nxt["action"])
    already = f"was made at this visit, not already on {on:%b} {on.day}, {on.year}"
    assert already in nxt["action"] and already in box, (nxt["action"], box)
    assert "let_go" in nxt["buttons"] and "mark_sent" in nxt["buttons"], nxt["buttons"]
    assert "Check the note first" not in nxt["action"] and any("let it go" in s_ and f"already planned on {on:%b} {on.day}" in s_ for s_ in nxt["steps"]), nxt["steps"]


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
    assert (r["work_state"], r["state_rule"], r["shortfall_cents"]) == ("work_now", "open", 11000), (case, brief([r]))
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
    assert (r["work_state"], r["state_rule"], r["shortfall_cents"]) == ("work_now", "open", 11000), (case, brief([r]))
