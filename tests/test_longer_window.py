"""An expired item a longer window of its payer's may still cover (codes.LONGER_WINDOWS, states.longer_mark).

Some payers have two windows and the remittance does not say which one covers an item: Aetna gives most plans 180 days and a fully
insured plan in Kentucky or Indiana 2 years. The rules date the item by the shorter one, so nothing is planned too late, and an
item past it is filed as expired. Its row, its drawer, the lists' filter and count, the export and Ask then say that the longer
window may still be open, until when, and what to check; a person who checks it can start it, build its letter and record it
sent. The state stays expired, the mark is only on items nobody worked or closed, and no date the rules use changes.

Everything here is invented: names, claim ids, member numbers, traces and amounts. The tests that save items run on both kinds of
store: the server's file and the serverless image held in memory."""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import actions, appeals, codes, detect, states, story, x12_837  # noqa: E402
from tests import ema_fixtures as F  # noqa: E402
from tests import test_states as T  # noqa: E402
from tests.limits import every_limit_confirmed  # noqa: E402
from tests.test_scoreboard_year import store  # noqa: E402,F401  (a fixture: the file store and the compact image)
from tests.test_sizes_and_rates import World, clean, clm, denied, kind, paid, sv  # noqa: E402,F401  (kind: a fixture)
from tests.test_states import ledger  # noqa: E402,F401  (a fixture)
from tests.test_sweep_fix2 import _send837, _tables_837  # noqa: E402

AETNA, ANTHEM_MCD, HUMANA_MCD = "Aetna", "Anthem / BCBS Medicaid", "Humana Medicaid"


@pytest.fixture(autouse=True)
def _limits(monkeypatch):
    """A longer window marks an item that closed, so every payer's own limit is a confirmed one here. Past one nobody confirmed the item stays in
    Work now, and its step names the longer window (tests/test_a_limit_nobody_confirmed_closes_nothing.py)."""
    every_limit_confirmed(monkeypatch)


WELLCARE_MCD, INDIANA = "WellCare / Ambetter (Centene) Medicaid", "Medicaid IN"
KY = {"state": "KY"}


# ---------------------------------------------------------------------------------------------------- the table and its rules
def rule_for(process: str, grp: str, kd: str, **facts) -> dict:
    return {"appeal": codes.appeal_rule, "corrected": codes.corrected_rule, "first_filing": codes.filing_rule}[process](grp, kd, **facts)


def longer(process: str, grp: str, kd: str, start, *, signal="DENIED_MISSING_INFO", category="denial", service=None, **facts):
    got = codes.longer_window(rule_for(process, grp, kd, **facts), start, grp, kd, signal=signal, category=category,
                              service_date=service, **facts)
    return (got["key"], got["date"], got["process"]) if got else None


# (the rule asked, the payer, its kind of plan, the day the window opened, other facts) -> the longer window and its last day
WINDOWS = [
    # Aetna: 2 years for a fully insured plan in Kentucky or Indiana, or where the remittance names no state
    (("appeal", AETNA, "commercial", "2026-02-10"), {}, ("aetna_insured", "2028-02-10", "appeal")),
    (("appeal", AETNA, "commercial", "2026-02-10"), KY, ("aetna_insured", "2028-02-10", "appeal")),
    (("appeal", AETNA, "commercial", "2026-02-10"), {"state": "IN"}, ("aetna_insured", "2028-02-10", "appeal")),
    (("appeal", AETNA, "commercial", "2026-02-10"), {"payer_name": "AETNA HEALTH OF KENTUCKY"}, ("aetna_insured", "2028-02-10", "appeal")),
    # a leap day: 2 years from February 29 end on February 28; from February 28 to a leap year they end on the 28th
    (("appeal", AETNA, "commercial", "2028-02-29"), {}, ("aetna_insured", "2030-02-28", "appeal")),
    (("appeal", AETNA, "commercial", "2026-02-28"), {}, ("aetna_insured", "2028-02-28", "appeal")),
    (("appeal", AETNA, "commercial", "2026-02-10"), {"state": "OH"}, None),
    (("appeal", AETNA, "commercial", "2026-02-10"), {"payer_name": "AETNA HEALTH OF OHIO"}, None),
    (("appeal", "Aetna Medicare Advantage", "medicare_advantage", "2026-02-10"), {}, None),
    # Humana Medicaid: 24 months in Kentucky, for a payment below the contracted rate and not for a denial
    (("appeal", HUMANA_MCD, "medicaid", "2026-02-10"), {"signal": "UNDERPAID_VS_OWN_RATE", "category": "underpayment"},
     ("humana_ky_rate", "2028-02-10", "appeal")),
    (("appeal", HUMANA_MCD, "medicaid", "2026-02-10"), {"signal": "UNDERPAID_VS_OWN_RATE", "category": "underpayment", **KY},
     ("humana_ky_rate", "2028-02-10", "appeal")),
    (("appeal", HUMANA_MCD, "medicaid", "2026-02-10"), {"signal": "UNDERPAID_VS_OWN_RATE", "category": "underpayment", "state": "IN"}, None),
    (("appeal", HUMANA_MCD, "medicaid", "2026-02-10"), {}, None),
    (("appeal", "Humana", "commercial", "2026-02-10"), {"signal": "UNDERPAID_VS_OWN_RATE", "category": "underpayment"}, None),
    # WellCare of Kentucky: 24 months for some reasons; where the reason is known the rule itself knows which window it is
    (("appeal", WELLCARE_MCD, "medicaid", "2026-02-10"), KY, ("wellcare_ky_payment", "2028-02-10", "appeal")),
    (("appeal", WELLCARE_MCD, "medicaid", "2026-05-01"), {**KY, "carc": "A1"}, ("wellcare_ky_payment", "2028-05-01", "appeal")),
    (("appeal", WELLCARE_MCD, "medicaid", "2026-05-01"), {**KY, "signal": "EMA_DENIED", "category": "other"},
     ("wellcare_ky_payment", "2028-05-01", "appeal")),
    (("appeal", WELLCARE_MCD, "medicaid", "2026-05-01"), {**KY, "carc": "50"}, None),
    (("appeal", WELLCARE_MCD, "medicaid", "2026-05-01"), {**KY, "carc": "A1", "carcs": ("CO-50",)}, None),
    (("appeal", WELLCARE_MCD, "medicaid", "2026-05-01"), {**KY, "signal": "UNDERPAID_VS_OWN_RATE", "category": "underpayment"}, None),
    (("appeal", WELLCARE_MCD, "medicaid", "2026-05-01"), {"state": "IN"}, None),
    # Anthem Medicaid: Kentucky's window where the remittance names neither plan (90 days, and 120 from receipt since April 14, 2026)
    (("appeal", ANTHEM_MCD, "medicaid", "2026-02-10"), {}, ("anthem_ky", "2026-05-11", "appeal")),
    (("appeal", ANTHEM_MCD, "medicaid", "2026-05-01"), {}, ("anthem_ky", "2026-09-03", "appeal")),
    (("appeal", ANTHEM_MCD, "medicaid", "2026-02-10"), KY, None),
    (("appeal", ANTHEM_MCD, "medicaid", "2026-02-10"), {"state": "IN"}, None),
    (("appeal", ANTHEM_MCD, "medicaid", "2026-02-10"), {"state": "OH"}, None),
    (("first_filing", ANTHEM_MCD, "medicaid", "2026-02-10"), {}, ("anthem_ky_claim", "2027-02-10", "first_filing")),
    (("first_filing", ANTHEM_MCD, "medicaid", "2026-02-10"), KY, None),
    # Indiana Medicaid: a claim it paid nothing on goes again for 180 days from the service, where the remittance does not say it did
    (("corrected", INDIANA, "medicaid", "2026-02-10"), {"service": "2026-02-01"}, ("indiana_denied", "2026-07-31", "corrected")),
    (("corrected", INDIANA, "medicaid", "2026-02-10"), {"service": "2026-02-01", "paid": True}, None),
    (("corrected", INDIANA, "medicaid", "2026-02-10"), {}, None),              # (no date of service: no day to count from)
    # a payer with one window names no longer one
    (("appeal", "UnitedHealthcare", "commercial", "2026-02-10"), {}, None),
]


@pytest.mark.parametrize("asked,facts,want", WINDOWS)
def test_each_payers_longer_window_and_what_it_is_for(asked, facts, want):
    process, grp, kd, start = asked
    assert longer(process, grp, kd, start, **facts) == want
    # no day the window opened, or one that does not read: no longer window is made up, not even one that runs from the service
    assert longer(process, grp, kd, None, **facts) is None and longer(process, grp, kd, "soon", **facts) is None


def test_the_days_the_rules_use_are_the_shorter_ones():
    """The longer window moves no date: each rule that names one still dates its items by its own days."""
    for process, grp, kd, start, day, facts in (
            ("appeal", AETNA, "commercial", "2026-02-10", "2026-08-09", {}), ("appeal", HUMANA_MCD, "medicaid", "2026-02-10", "2026-06-10", {}),
            ("appeal", WELLCARE_MCD, "medicaid", "2026-02-10", "2026-04-11", KY), ("appeal", ANTHEM_MCD, "medicaid", "2026-02-10", "2026-04-11", {}),
            ("first_filing", ANTHEM_MCD, "medicaid", "2026-02-10", "2026-05-11", {})):
        rule = rule_for(process, grp, kd, **facts)
        assert codes.window_end(start, rule) == day and rule["longer"]
        got = longer(process, grp, kd, start, signal="UNDERPAID_VS_OWN_RATE" if grp == HUMANA_MCD else "DENIED_MISSING_INFO", **facts)
        assert got[1] > day


def test_a_denial_with_a_known_reason_beside_an_unknown_one_has_no_longer_window():
    """WellCare of Kentucky's 24 months are for some reasons only: one reason that is known says which window it is (late filing has the
    24 months in the rules already, and the item's last day is the later of the two)."""
    for other in ("CO-50", "CO-29", "CO-16"):
        facts = dict(KY, carcs=("CO-A1", other))
        rule = codes.appeal_rule(WELLCARE_MCD, "medicaid", **facts)
        assert codes.longer_window(rule, "2026-05-01", WELLCARE_MCD, "medicaid", signal="DENIED_OTHER", category="denial", **facts) is None, other
    late = codes.appeal_rule(WELLCARE_MCD, "medicaid", carcs=("CO-A1", "CO-29"), **KY)
    assert late["members"] and codes.legal_deadline("2026-05-01", late) == "2028-05-01"


def test_every_rule_that_says_a_longer_window_exists_names_it_and_every_name_is_whole():
    """The words beside the rules and the table stay together: a rule whose label says it uses the shorter window because the
    remittance does not tell either keeps the longer one as the last day it works the item by ('legal'), or names it ('longer')."""
    named, told = set(), []
    for rules in (codes.APPEAL_RULES, codes.CORRECTED_RULES, codes.FILING_RULES):
        for r in rules:
            for x in (r, r.get("before") or {}):
                named |= set(x.get("longer") or ())
                if re.search(r"does not say", str(x.get("label") or "")) and not x.get("legal") and not x.get("longer"):
                    told.append(x["label"][:60])
    assert named == set(codes.LONGER_WINDOWS)
    # the one left out: it uses the longer limit already, and the other plan's is not known
    assert told == ["Humana Medicaid: corrected claim within 365 days of the date"], told
    for key, w in codes.LONGER_WINDOWS.items():
        assert set(w) <= {"name", "window", "kinds", "states", "about", "process", "past", "if", "gives", "check", "how", "letter", "insured"}, key
        # (insured: where the letter says that the plan is fully insured, it asks for nothing as for a self-funded one)
        assert bool(w.get("insured")) == ("fully insured" in (w.get("letter") or "")), key
        assert bool(w.get("letter")) == (w["process"] == "appeal"), key         # a claim sent again carries no letter
        assert w["process"] in ("appeal", "corrected", "first_filing") and w["how"].endswith((".", "?")), key
        words = states.longer_words(key, "2027-03-03") + " " + w["how"]
        assert "\N{EM DASH}" not in words and words.startswith("Past the ") and "until Mar 3, 2027. Check the " in words, words


def test_the_words_are_the_ones_every_page_shows():
    assert states.longer_words("aetna_insured", "2027-03-03") == (
        "Past the 180 days Aetna gives most plans. If this plan is fully insured, Aetna gives 2 years: until Mar 3, 2027. "
        "Check the plan first.")
    row = {"work_state": "expired", "longer_until": "2027-03-03", "longer_kind": "aetna_insured"}
    got = states.longer_mark(row, "2027-03-03")             # its last day
    assert got["until"] == "2027-03-03" and got["process"] == "appeal" and "administered by Aetna" in got["how"]
    assert got["words"] == states.longer_words("aetna_insured", "2027-03-03")
    assert states.longer_mark(row, "2027-03-02") and states.longer_mark(row, "2027-03-04") is None
    for other in ({"work_state": "work_now"}, {"work_state": "accepted"}, {"work_state": None}, {"longer_until": None}, {"longer_kind": None},
                  {"longer_kind": "a window a later version may add"}):
        assert states.longer_mark(dict(row, **other), "2026-11-24") is None, other
    # on an item that is not expired the window is still known to the letter's own check, whose reading asks for no state
    assert states.longer_open(dict(row, work_state="work_now"), "2026-11-24")["until"] == "2027-03-03"


# --------------------------------------------------------------------------------------------- what the analysis saves
TODAY = "2026-11-24"
SAVED = ("work_state", "state_rule", "appeal_deadline", "legal_deadline", "closes_on", "late_until", "late_kind")


def old_denials(w: World, *claims, payer="AETNA", payer_id="60054", cfi="12", on="20260310", first=50) -> None:
    """The payer's usual payment for the service, and denials of it (patients `first` and on), all on one remittance day."""
    w.remit(clean(first - 49, 12, "11102", "300.00", "120.00", cfi=cfi), on, payer=payer, payer_id=payer_id)
    w.remit([denied(first + i, "11102", "300.00", carc=c, cfi=cfi) for i, c in enumerate(claims)], on, payer=payer, payer_id=payer_id)


def test_an_expired_item_is_saved_with_the_longer_window_and_nothing_else_about_it_changes(tmp_path, kind, monkeypatch):
    w = World(tmp_path, kind)
    old_denials(w, "50", "16")
    det = w.run(TODAY)
    got = {r["carc"]: r for r in w.rows("signal LIKE 'DENIED%'")}
    assert set(got) == {"50", "16"}
    for r in got.values():
        assert (r["work_state"], r["state_rule"], r["status"]) == ("expired", "expired", "open")
        assert (r["longer_until"], r["longer_kind"]) == ("2028-03-10", "aetna_insured")
        assert r["appeal_deadline"] == r["closes_on"] == "2026-09-06" and not r["late_until"] and not r["legal_deadline"]
        assert states.longer_mark(r, TODAY)["words"].startswith("Past the 180 days Aetna gives most plans.")
    # counted with their dollars, in all and by window
    assert det.ema_counts["expired_longer"] == det.ema_counts["expired_longer_aetna_insured"] == 2
    assert det.ema_counts["expired_longer_cents"] == det.ema_counts["expired_longer_aetna_insured_cents"] == 24000
    # the same analysis without the table gives the same states and dates
    before = {k: {c: r[c] for c in SAVED} for k, r in got.items()}
    monkeypatch.setattr(codes, "longer_window", lambda *a, **k: None)
    det = w.run(TODAY)
    after = {r["carc"]: r for r in w.rows("signal LIKE 'DENIED%'")}
    assert {k: {c: r[c] for c in SAVED} for k, r in after.items()} == before
    assert all(r["longer_until"] is None and r["longer_kind"] is None for r in after.values()) and not det.ema_counts["expired_longer"]


@pytest.mark.parametrize("payer,payer_id,cfi,carc,want", [
    ("WELLCARE OF KENTUCKY", "14163", "MC", "A1", "wellcare_ky_payment"),
    ("WELLCARE OF KENTUCKY", "14163", "MC", "50", None),            # its reason is known: the rule's own window
    ("HUMANA", "61101", "MC", "50", None),                          # Kentucky's 24 months are not for a denial
    ("AETNA HEALTH OF OHIO", "60054", "12", "50", None),            # the plan names another state
    ("AETNA", "60054", "16", "50", None),                           # a Medicare Advantage plan
    ("CIGNA", "62308", "12", "50", None),                           # one window only
])
def test_only_the_items_a_longer_window_is_for_are_marked(tmp_path, kind, payer, payer_id, cfi, carc, want):
    w = World(tmp_path, kind)
    old_denials(w, carc, payer=payer, payer_id=payer_id, cfi=cfi)
    w.run(TODAY)
    r = w.one("signal LIKE 'DENIED%'")
    assert r["work_state"] == "expired" and r["longer_kind"] == want
    assert bool(r["longer_until"]) == bool(want)


def test_the_day_before_and_the_day_after_the_longer_window_ends(tmp_path, kind):
    """Anthem Medicaid with no state named, answered May 1, 2026: Indiana's 60 days end on June 30 and Kentucky's window on
    September 3."""
    w = World(tmp_path, kind)
    old_denials(w, "50", payer="ANTHEM MEDICAID", payer_id="ANTHM", cfi="MC", on="20260501")

    def on(day):
        det = w.run(day)
        r = w.one("signal LIKE 'DENIED%'")
        return r["work_state"], r["longer_until"], bool(states.longer_mark(r, day)), det.ema_counts["expired_longer"]
    assert on("2026-06-30") == ("work_now", None, False, 0)                     # the shorter window's last day: worked as it is
    assert on("2026-07-01") == ("expired", "2026-09-03", True, 1)
    assert on("2026-09-02") == ("expired", "2026-09-03", True, 1)
    assert on("2026-09-03") == ("expired", "2026-09-03", True, 1)               # its last day
    assert on("2026-09-04") == ("expired", None, False, 0)
    # no analysis between the last day and the page: the day itself ends the mark
    w.run("2026-09-02")
    r = w.one("signal LIKE 'DENIED%'")
    assert states.longer_mark(r, "2026-09-03") and states.longer_mark(r, "2026-09-04") is None


def test_an_item_a_person_closed_let_go_or_worked_is_never_marked(tmp_path, kind):
    w = World(tmp_path, kind)
    old_denials(w, "50", "50", "50", "50", "50", "50")
    w.run(TODAY)
    ids = [r["finding_id"] for r in w.rows("signal LIKE 'DENIED%'")]
    assert len(ids) == 6 and all(r["longer_until"] for r in w.rows("signal LIKE 'DENIED%'"))
    conn = w.store.conn
    at = "2026-11-24T15:00:00+00:00"
    for fid, to in zip(ids, ("resolved", "lost", "dismissed", "in_progress", "appealed", None)):
        if to:
            assert actions.apply(conn, {"kind": "status", "finding_id": fid, "status": to, "actor": "Biller Test", "at": at}) is True
    conn.commit()
    w.run("2026-11-25")
    got = {r["finding_id"]: r for r in w.rows("1=1") if r["finding_id"] in ids}
    marked = [bool(states.longer_mark(got[i], "2026-11-25")) for i in ids]
    assert marked == [False] * 5 + [True], [(got[i]["work_state"], got[i]["state_rule"]) for i in ids]
    # started and sent past the shorter window: a person checked the plan, so the longer window is the item's own later one
    for i in ids[3:5]:
        assert (got[i]["late_until"], got[i]["late_kind"], got[i]["closes_on"]) == ("2028-03-10", "appeal", "2028-03-10"), got[i]["state_rule"]
        # its letter reads which window that is; a mark it is not, for it is not expired
        assert got[i]["longer_until"] == "2028-03-10" and states.longer_worked(got[i])["name"] == "Aetna's 2 years for a fully insured plan"
    # let go, lost and resolved keep nothing of it
    for i in ids[:3]:
        assert got[i]["longer_until"] is None and got[i]["late_until"] is None and got[i]["closes_on"] == "2026-09-06"


def test_an_item_started_before_its_window_closed_keeps_the_longer_one_unmarked_and_no_date_of_it(tmp_path, kind):
    """That Started says nothing about the plan: its days stay the shorter window's. The longer one is kept beside it for its letter alone,
    which goes once they have checked the plan."""
    w = World(tmp_path, kind)
    old_denials(w, "50")
    w.run("2026-08-03")
    row = w.rows("signal LIKE 'DENIED%'")[0]
    assert row["work_state"] == "work_now" and row["longer_until"] is None
    assert actions.apply(w.store.conn, {"kind": "status", "finding_id": row["finding_id"], "status": "in_progress", "actor": "Biller Test",
                                        "at": "2026-08-04T15:00:00+00:00"}) is True
    w.store.conn.commit()
    det = w.run(TODAY)
    got = w.rows("signal LIKE 'DENIED%'")[0]
    assert (got["work_state"], got["state_rule"]) == ("work_now", "person_started"), got["state_basis"]
    assert not det.ema_counts["expired_longer"]             # (it is work, not an expired item)
    assert (got["closes_on"], got["late_until"], got["longer_until"]) == ("2026-09-06", None, "2028-03-10")
    assert states.longer_mark(got, TODAY) is None and states.longer_worked(got) is None and states.longer_open(got, TODAY) is not None


def test_a_started_on_an_item_that_carried_no_mark_leaves_the_plan_to_check(tmp_path, kind):
    """Started after its window closed, on a page that said nothing of a longer one (an analysis from before the mark was made, or an item
    somebody had worked): nobody was asked about the plan. The letter would tell the payer that the plan is fully insured, so the item
    keeps its own days and its send asks, now and after every later analysis."""
    w = World(tmp_path, kind)
    old_denials(w, "50", "50")
    w.run("2026-08-03")
    fid, marked = sorted(r["finding_id"] for r in w.rows("signal LIKE 'DENIED%'"))
    conn = w.store.conn
    w.run("2026-10-01")
    conn.execute("UPDATE findings SET longer_until=NULL, longer_kind=NULL WHERE finding_id=?", (fid,))
    for one in (fid, marked):
        assert actions.apply(conn, {"kind": "status", "finding_id": one, "status": "in_progress", "actor": "Biller Test",
                                    "at": "2026-10-05T15:00:00+00:00"}) is True
    conn.commit()
    for today in ("2026-10-06", TODAY, "2026-11-25"):
        w.run(today)
        got = w.one(f"finding_id='{fid}'")
        assert (got["work_state"], got["state_rule"]) == ("work_now", "person_started"), got["state_basis"]
        assert (got["closes_on"], got["late_until"], got["longer_until"]) == ("2026-09-06", None, "2028-03-10"), today
        assert states.longer_worked(got) is None and not states.longer_taken(got) and states.longer_open(got, today), today
        # the one whose page showed the mark is that window's work from the same press on
        got = w.one(f"finding_id='{marked}'")
        assert (got["closes_on"], got["late_until"], got["longer_until"]) == ("2028-03-10",) * 3 and states.longer_worked(got), today
    # back to To do it is filed as expired and marked, and a Started from then on is the answer
    for to, at in (("open", "2026-11-25T15:00:00+00:00"), ("in_progress", "2026-11-27T15:00:00+00:00")):
        assert actions.apply(conn, {"kind": "status", "finding_id": fid, "status": to, "actor": "Biller Test", "at": at}) is True
        conn.commit()
        w.run(at[:8] + ("26" if to == "open" else "28"))
        got = w.one(f"finding_id='{fid}'")
        assert bool(states.longer_mark(got, "2026-11-28")) is (to == "open") and bool(states.longer_worked(got)) is (to != "open"), to


@pytest.mark.parametrize("payer,shut,until,key", [
    ({"payer": "AETNA", "payer_id": "60054"}, "2026-10-17", "2028-04-20", "aetna_insured"),
    ({"payer": "HUMANA", "payer_id": "61101"}, None, None, None)])
def test_a_payment_taken_back_is_marked_by_the_rule_that_dates_it(tmp_path, kind, payer, shut, until, key):
    """Aetna paid, then took the money back and gave no new answer. Its dispute is dated by Aetna's 180 days, whose words name the 2 years
    of a fully insured plan, and the drawer said that nothing could be recovered."""
    w = World(tmp_path, kind)
    w.remit(clean(100, 30, "17110", "250.00", "120.00"), "20260403", **payer)
    w.remit([paid(901, "17110", "250.00", "120.00")], "20260410", **payer)
    w.remit([clm("CB0000901C017", "22", "-250.00", "-120.00", sv("17110", "-250.00", "-120.00", "-120.00", cas="CAS*CO*45*-130.00~"), i=901)],
            "20260420", **payer)
    if shut:
        w.run(shut)
        got = w.one("signal = 'TAKEBACK'")
        assert (got["work_state"], got["closes_on"], got["longer_until"]) == ("work_now", shut, None)       # its last day
    det = w.run(TODAY)
    got = w.one("signal = 'TAKEBACK'")
    assert (got["longer_until"], got["longer_kind"]) == (until, key)
    if not key:
        return
    assert (got["work_state"], got["state_rule"], got["closes_on"]) == ("expired", "expired", shut) and states.longer_mark(got, TODAY)
    assert det.ema_counts["expired_longer_" + key + "_cents"] == got["shortfall_cents"] == 12000
    step = story.explain(w.store.conn, got["finding_id"], today=TODAY)["next_step"]
    assert "Name the longer window in what you send." in step["steps"][1] and "Nothing can be recovered" not in step["action"]
    # its money is at stake while that window may cover it, and it is "not known" (never $0.00) where the item carries none
    assert step["expected_cents"] == 12000
    w.store.conn.execute("SAVEPOINT bare")
    w.store.conn.execute("UPDATE findings SET shortfall_cents=NULL, expected_cents=NULL WHERE finding_id=?", (got["finding_id"],))
    assert story.explain(w.store.conn, got["finding_id"], today=TODAY)["next_step"]["expected_cents"] is None
    w.store.conn.execute("ROLLBACK TO bare")
    w.store.conn.execute("RELEASE bare")
    # taken up by a person, it goes by the longer window
    assert actions.apply(w.store.conn, {"kind": "status", "finding_id": got["finding_id"], "status": "in_progress", "actor": "Biller Test",
                                        "at": f"{TODAY}T15:00:00+00:00"}) is True
    w.store.conn.commit()
    w.run("2026-11-25")
    got = w.one("signal = 'TAKEBACK'")
    assert (got["work_state"], got["closes_on"], got["late_until"]) == ("work_now", until, until) and states.longer_worked(got)
    assert codes.LONGER_WINDOWS[key]["letter"] in appeals._process(got)


def test_an_item_sent_past_the_question_its_send_asks_is_under_the_longer_window(tmp_path, kind):
    """Started while its window was open, sent once it had closed: api.appeals_send asked about the plan first (the longer window is kept
    beside it for that)."""
    w = World(tmp_path, kind)
    old_denials(w, "50")
    w.run("2026-08-03")
    fid = w.one("signal LIKE 'DENIED%'")["finding_id"]
    conn = w.store.conn
    for to, at, today in (("in_progress", "2026-08-04", "2026-11-23"), ("appealed", "2026-11-24", "2026-11-25")):
        assert actions.apply(conn, {"kind": "status", "finding_id": fid, "status": to, "actor": "Biller Test", "at": f"{at}T15:00:00+00:00"}) is True
        conn.commit()
        w.run(today)
        got = w.one(f"finding_id='{fid}'")
        assert (got["closes_on"] == "2028-03-10", bool(states.longer_worked(got))) == ((to == "appealed"),) * 2, (to, got["closes_on"])


def test_a_started_the_run_handed_on_is_no_answer_about_the_plan():
    """The run starts the payer's answer to a claim somebody was chasing as Started. Filed as expired since, it is still marked: its row
    was dated by the longer window all the same, and its fax went out with nobody asked."""
    row = {"status": "in_progress", "state_rule": "expired", "work_state": "expired", "closes_on": "2026-09-06", "longer_until": "2028-03-10",
           "longer_kind": "aetna_insured"}
    assert states.longer_mark(row, TODAY) and not states.longer_taken(row)
    # taken up by a person since that analysis, as the lists read it: Started is Work now, Sent waits
    assert states.longer_taken(dict(row, work_state="work_now")) and states.longer_taken(dict(row, status="appealed", work_state="waiting"))
    assert not states.longer_taken(dict(row, work_state="work_now", longer_until=None))
    assert not states.longer_taken(dict(row, status="open", work_state="work_now"))


# ------------------------------------------------------------------------------- which items take it, one fact at a time
AETNA_ITEM = {"payer_name": "AETNA", "payer_group": AETNA, "payer_kind": "commercial", "signal": "DENIED_MEDICAL_NECESSITY", "carc": "50",
              "payment_date": "2026-03-10", "appeal_deadline": "2026-09-06"}


def judged(s, today=TODAY, **kw) -> tuple:
    """(the state, the longer window kept beside it as key and last day) of one item written as the analysis stores it."""
    T.item(s, **dict(AETNA_ITEM, **kw))
    got = T.state(s, today=today)
    lw = got["longer_window"]
    return got["work_state"], (lw["key"], lw["date"]) if lw else None, got


def test_an_item_with_no_remittance_date_is_never_marked(store):
    """The 2 years run from the remittance: with no day to count from, no day is made up."""
    assert judged(store)[:2] == ("expired", ("aetna_insured", "2028-03-10"))
    assert judged(store, payment_date=None)[:2] == ("expired", None)


def test_a_denial_only_ema_shows_counts_the_longer_window_from_the_day_its_own_window_counts_from(store):
    """EMA posts a denial days after the payer's answer, so its item is dated by EMA's posting less the usual delay (here 11 days). The
    longer window counted from the posting itself would end that many days too late."""
    ema = {"signal": "EMA_DENIED", "category": "other", "payment_date": "2026-04-10"}
    assert judged(store, **ema, appeal_deadline="2026-09-26")[:2] == ("expired", ("aetna_insured", "2028-03-30"))
    assert judged(store, **ema, appeal_deadline="2026-10-07")[:2] == ("expired", ("aetna_insured", "2028-04-10"))      # (no delay taken off)
    # a day of its own later than that window allows moves nothing past the posting
    assert judged(store, **ema, appeal_deadline="2026-11-20")[:2] == ("expired", ("aetna_insured", "2028-04-10"))


@pytest.mark.parametrize("signal,evidence", [
    ("REJECTED_PRE_PAYER", {}), ("NO_ANSWER", {"sent": "2026-03-03", "answer_due": "2026-04-02", "lines": [["99213", "2026-03-02"]]})])
def test_a_claim_not_yet_answered_takes_the_longer_limit_for_a_first_claim(store, signal, evidence):
    """Anthem Medicaid with no state named: Indiana's 90 days from the service, and Kentucky's year. No remittance is needed."""
    claim = {"payer_name": "ANTHEM MEDICAID", "payer_group": ANTHEM_MCD, "payer_kind": "medicaid", "signal": signal, "carc": None,
             "payment_date": None, "service_date": "2026-03-02", "appeal_deadline": "2026-05-31", "evidence": evidence}
    state, longer_, got = judged(store, **claim)
    assert (state, longer_, got["longer_window"]["process"]) == ("expired", ("anthem_ky_claim", "2027-03-02"), "first_filing")
    assert judged(store, today="2027-03-03", **claim)[:2] == ("expired", None)
    state, longer_, _got = judged(store, **dict(claim, payer_name="ANTHEM MEDICAID OF KENTUCKY"))       # its plan is known: that year is its own
    assert state != "expired" and longer_ is None


def test_a_corrected_claim_to_indiana_where_nothing_says_whether_it_paid(store):
    claim = {"payer_name": "INDIANA MEDICAID", "payer_group": INDIANA, "payer_kind": "medicaid", "signal": "DENIED_MISSING_INFO", "carc": "16",
             "payment_date": "2026-06-01", "service_date": "2026-05-30", "appeal_deadline": "2026-07-31", "actionable": "correct_and_resubmit"}
    state, longer_, got = judged(store, **claim, paid_cents=None)
    assert (state, longer_, got["longer_window"]["process"]) == ("expired", ("indiana_denied", "2026-11-26"), "corrected")
    assert judged(store, **claim, paid_cents=100)[:2] == ("expired", None)                  # it paid: only its 60 days
    assert judged(store, **claim, paid_cents=0)[:2] == ("work_now", None)                   # it paid nothing: its 180 days are the item's own
    # a late remittance: the 180 days from the service ended before the 60 days from the remittance, so there is nothing longer in them
    late = dict(claim, service_date="2026-01-05", payment_date="2026-06-20", appeal_deadline="2026-08-19", paid_cents=None)
    assert judged(store, **late)[:2] == ("expired", None)
    assert judged(store, **late, status="appealed", appealed_at="2026-09-01T15:00:00+00:00")[1] is None


def test_a_contract_question_takes_the_longer_window_from_its_remittance(store):
    """A payment below the contracted rate at Humana's Kentucky Medicaid plan, 120 days or 24 months: marked, and never a denial."""
    short = {"payer_name": "HUMANA", "payer_group": HUMANA_MCD, "payer_kind": "medicaid", "signal": "UNDERPAID_VS_OWN_RATE",
             "category": "underpayment", "carc": "45", "actionable": "appeal", "paid_cents": 4000, "appeal_deadline": "2026-07-08"}
    assert judged(store, **short)[:2] == ("expired", ("humana_ky_rate", "2028-03-10"))
    assert judged(store, **dict(short, payment_date=None))[:2] == ("expired", None)
    # a rate no remittance of its own shows, dated by its payer's window
    assert "SECOND_RATE" in states.WINDOWED_CONTRACT and "SECOND_RATE" in codes.RATE_DISPUTES
    assert judged(store, **dict(short, signal="SECOND_RATE", category="contract"))[:2] == ("expired", ("humana_ky_rate", "2028-03-10"))


def test_an_item_somebody_worked_or_ema_shows_settled_is_never_marked(store, ledger, tmp_path):
    """Its windows closed on work that came to nothing, or on a line with no money left to ask for: nobody has to check a plan."""
    tk = T.denied(store, reason=("CO", "50"), paid_on="2026-03-10", payer="AETNA")
    own = {"line_key": T.line_key(store, tk), "claim_key": f"{tk}-0", "transaction_key": tk}
    assert judged(store, **own)[1] == ("aetna_insured", "2028-03-10")
    # EMA's claim shows a corrected claim nobody answered, and shows it pending no more
    T.load(store, ledger, tmp_path, [T.charge(F.link_no(1), action="Submitted Corrected Claim Portal", status="Denied"),
                                     T.pay(F.link_no(1), F.check_no(1), 0, posted=T.D(2026, 3, 12)), T.later()])
    store.conn.execute("UPDATE ema_lines SET action='Pending Patient'")
    store.conn.commit()
    state, longer_, got = judged(store, **own)
    assert (state, longer_, got["rule"]) == ("expired", None, "expired") and "Submitted Corrected Claim Portal" in got["state_basis"]


def test_a_contract_question_a_person_decided_not_to_ask_is_never_marked(store, ledger, tmp_path):
    """EMA's A/R note says nobody will dispute it. The question's own window closed, and nothing sends a person to check a plan."""
    short = {"payer_name": "HUMANA", "payer_group": HUMANA_MCD, "payer_kind": "medicaid", "signal": "SECOND_RATE", "category": "contract",
             "carc": "45", "actionable": "appeal", "paid_cents": 4000, "appeal_deadline": "2026-07-08"}
    tk = T.remit(store, trace=F.check_no(1), paid_on="2026-03-10", payer="HUMANA", claims=[
        {"pcn": F.claim_id(1), "cfi": "MC", "received": "2026-03-05", "lines": [T.ln("99213", 150, 40, [("CO", "45", 110)], lcn="1")]}])
    own = dict(short, line_key=T.line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk)
    for rows, on, note, want in (([T.charge(F.link_no(1)), T.later()], T.D(2026, 11, 13), "", ("humana_ky_rate", "2028-03-10")),
                                 ([], T.D(2026, 11, 20), "reviewed, decided not to appeal: correct per contract", None)):
        ar = [F.ar_row(claim=F.claim_id(1), link=F.link_no(1), svc=T.D(2026, 3, 2), cpt="99213", current=110, status="Denied", note=note, aging=on)]
        T.load(store, ledger, tmp_path, rows, ar_rows=ar)
        state, longer_, got = judged(store, **own)
        assert (state, longer_) == ("expired", want), (note, got["rule"], got["state_basis"])


def test_a_denial_for_an_authorization_the_claim_carried_is_marked(store):
    """A corrected claim has nothing new to add to it, so it is filed as expired under words of its own once its appeal's window closes.
    The 2 years may still cover that appeal."""
    _tables_837(store)
    _send837(store, "A0", F.claim_id(9), "2026-01-05", [("99212", "", 1, "2026-01-02")], sub="OTHER")       # (the 837s reach back)
    _send837(store, "A1", F.claim_id(1), "2026-03-04", [("99213", "", 1, "2026-03-02")], payer="AETNA", payer_id="60054", sub="M-AUTH-1",
             prior_auth="A1")
    tk = T.denied(store, reason=("CO", "197"), paid_on="2026-03-10", payer="AETNA")
    state, longer_, got = judged(store, line_key=T.line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk, signal="DENIED_AUTH", carc="197")
    assert (state, longer_, got["rule"]) == ("expired", ("aetna_insured", "2028-03-10"), "auth_on_claim"), got["state_basis"]


def test_a_note_of_the_send_the_payer_already_answered_leaves_the_mark(store, ledger, tmp_path):
    """The A/R's note of a resubmission carries no date, and the 837s show it is the claim this denial answers: nobody worked the denial. A
    claim sent after the answer is work."""
    def sent(key, pcn, on):
        store.conn.execute("INSERT INTO claims_837 (claim_837_key, patient_control_number, bht_created, frequency_code, payer_name, payer_id) "
                           "VALUES (?,?,?,?,?,?)", (key, pcn, on, "1", "AETNA", "60054"))
        store.conn.execute("INSERT INTO lines_837 (line_837_key, claim_837_key, patient_control_number, line_seq, procedure_code, service_date, "
                           "units) VALUES (?,?,?,1,'99213','2026-03-02',1)", (f"{key}-0", key, pcn))
        store.conn.commit()
    x12_837.ensure_schema(store.conn)
    sent("K-1", F.claim_id(1), "2026-03-04")
    sent("K-OTHER", F.claim_id(7), "2026-11-22")
    tk = T.denied(store, reason=("CO", "50"), paid_on="2026-03-10", payer="AETNA")
    own = {"line_key": T.line_key(store, tk), "claim_key": f"{tk}-0", "transaction_key": tk}
    ar = [F.ar_row(claim=F.claim_id(1), link=F.link_no(1), svc=T.D(2026, 3, 2), cpt="99213", current=150, denial=150, status="Denied",
                   note="resubmitted claim", aging=T.D(2026, 11, 20))]
    T.load(store, ledger, tmp_path, [T.charge(F.link_no(1), status="Denied"), T.later()], ar_rows=ar)
    state, longer_, got = judged(store, **own)
    assert (state, longer_) == ("expired", ("aetna_insured", "2028-03-10")) and got["note_answered"], got["state_basis"]
    sent("K-2", F.claim_id(1, sub=2), "2026-04-01")
    state, longer_, got = judged(store, **own)
    assert longer_ is None and "note_answered" not in got, got["state_basis"]


def test_a_line_ema_shows_closed_with_another_insurers_money_is_never_marked(store, ledger, tmp_path):
    tk = T.denied(store, reason=("CO", "50"), paid_on="2026-03-10", payer="AETNA")
    own = {"line_key": T.line_key(store, tk), "claim_key": f"{tk}-0", "transaction_key": tk}
    T.load(store, ledger, tmp_path, [T.charge(F.link_no(1)), T.pay(F.link_no(1), F.check_no(1), 60, posted=T.D(2026, 3, 12)),
                                     T.adj(F.link_no(1), "Contractual", 90, contractual=True, posted=T.D(2026, 3, 12)), T.later()])
    state, longer_, got = judged(store, **own)
    assert (state, longer_, bool(got["settled"])) == ("expired", None, True), got["state_basis"]


def test_a_claim_that_was_another_payers_to_pay_is_never_marked(store, ledger, tmp_path):
    """The plan said the patient was not covered, and the last day to send the claim to the plan that did cover has passed: a longer window of
    the first plan's brings nothing."""
    tk = T.denied(store, reason=("PR", "27"), paid_on="2026-03-28", payer="AETNA")
    own = {"line_key": T.line_key(store, tk), "claim_key": f"{tk}-0", "transaction_key": tk, "signal": "DENIED_COVERAGE_DATES", "carc": "27",
           "payment_date": "2026-03-28", "evidence": {"carc_group": "PR"}}
    T.load(store, ledger, tmp_path, [T.charge(F.link_no(1)), T.later()])
    store.conn.execute("UPDATE ema_lines SET payer_group='Medicare KY (CGS J15)' WHERE link=?", (F.link_no(1),))
    store.conn.commit()
    state, longer_, got = judged(store, today="2027-06-01", **own)
    assert (state, longer_, got["appeal_block"]) == ("expired", None, "cob"), got["state_basis"]


@pytest.mark.parametrize("first,again,facts,want", [
    # the window runs from each answer: the longer one from the newest
    (("WELLCARE OF KENTUCKY", "MC"), ("WELLCARE OF KENTUCKY", "MC", "2026-03-05"),
     {"payer_group": WELLCARE_MCD, "payer_kind": "medicaid", "signal": "DENIED_OTHER", "carc": "A1", "appeal_deadline": "2026-05-09"},
     ("wellcare_ky_payment", "2028-05-01")),
    # from the first answer, as Aetna's own window runs
    (("AETNA", "12"), ("AETNA", "12", "2026-03-05"), {}, ("aetna_insured", "2028-03-10")),
    # a new claim it received since is somebody's work, denied again
    (("AETNA", "12"), ("AETNA", "12", "2026-04-01"), {}, None),
    # the same payer answered as another of its products: whose rule the item goes by now is that product's, and it has one window
    (("AETNA", "12"), ("AETNA MEDICARE", "16", "2026-03-05"), {}, None)])
def test_a_claim_the_payer_answered_again(store, first, again, facts, want):
    carc = facts.get("carc", "50")
    tk = T.denied(store, reason=("CO", carc), paid_on="2026-03-10", payer=first[0], cfi=first[1])
    T.remit(store, trace=F.check_no(2), paid_on="2026-05-01", payer=again[0], claims=[
        {"pcn": F.claim_id(1), "status": "4", "cfi": again[1], "pccn": "PCN-A", "received": again[2],
         "lines": [T.ln("99213", 150, 0, [("CO", carc, 150)], lcn="1")]}])
    store.conn.execute("UPDATE transactions SET payer_id='60054'")
    store.conn.commit()
    state, longer_, got = judged(store, **dict(facts, payer_name=first[0], line_key=T.line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk))
    assert (state, longer_) == ("expired", want), (got["rule"], got["state_basis"])


# ---------------------------------------------------------------------------- what the drawer says before Started and after it
def analysed(s, today=TODAY) -> dict:
    """The one item's row once an analysis stored its state (the columns detect._set_states writes for it)."""
    def row() -> dict:
        cur = s.conn.execute("SELECT * FROM findings")
        return dict(zip([d[0] for d in cur.description], cur.fetchone()))
    st = states.states_of(s.conn, [row()], outcomes={}, today=today)["F1"]
    late, more = st.get("late_window") or {}, st.get("longer_window") or {}
    s.conn.execute("UPDATE findings SET work_state=?, state_rule=?, state_basis=?, closes_on=?, late_until=?, late_kind=?, longer_until=?, longer_kind=?",
                   (st["work_state"], st["rule"], st["state_basis"], states.saved_last_day(st), late.get("date"), late.get("process"),
                    more.get("date"), more.get("key")))
    s.conn.commit()
    return row()


def press(s, to: str, at: str) -> None:
    assert actions.apply(s.conn, {"kind": "status", "finding_id": "F1", "status": to, "actor": "Biller Test", "at": f"{at}T15:00:00+00:00"}) is True
    s.conn.commit()


def step_of(s, today=TODAY) -> dict:
    return story.explain(s.conn, "F1", today=today)["next_step"]


CLAIM = {"payer_name": "ANTHEM MEDICAID", "payer_group": ANTHEM_MCD, "payer_kind": "medicaid", "signal": "NO_ANSWER", "carc": None,
         "payment_date": None, "service_date": "2026-03-02", "appeal_deadline": "2026-05-31"}
SENT = {"sent": "2026-03-03", "answer_due": "2026-04-02", "lines": [["99213", "2026-03-02"]]}
RATE = {"payer_name": "HUMANA", "payer_group": HUMANA_MCD, "payer_kind": "medicaid", "category": "underpayment", "carc": None, "paid_cents": 4000,
        "appeal_deadline": "2026-07-08"}
# [claim, date of service, allowed, due]; the repricing request's rows name the code and the rate too
REVIEWED = {"claims": [[F.claim_id(i), "2026-02-02", 4000, "2026-07-08"] for i in range(1, 13)]}
REPRICED = {"year": "2026", "previous_year": "2025", "lines": 12, "lines_open": 0, "gap_all_cents": 9000, "gap_live_cents": 0,
            "claims": [[F.claim_id(i), "2026-02-02", "99213", 4000, 4750, "2026-07-08"] for i in range(1, 13)]}


@pytest.mark.parametrize("item,letter", [
    ({}, True),                                                                                              # a denial of its own remittance
    # past the limit for its corrected claim, what is left is a dispute, which a letter carries
    (dict(signal="DENIED_MISSING_INFO", carc="16", actionable="correct_and_resubmit"), True),
    # the send takes no letter of these (api.appeals_send, not_appealable): an authorization to find first, a claim that is another
    # payer's, one refused as late or as a duplicate, a payment taken back
    (dict(signal="DENIED_AUTH", carc="197", claim_key="t1-0"), False), (dict(signal="DENIED_NONCOVERED", carc="109", actionable="review", claim_key="t1-0"), False),
    (dict(signal="DENIED_TIMELY_FILING", carc="29", actionable="review", claim_key="t1-0"), False),
    (dict(signal="DENIED_DUPLICATE_UNPAID", carc="18", actionable="review", claim_key="t1-0"), False),
    (dict(signal="TAKEBACK", category="fees", carc=None, actionable="review", claim_key="t1-0"), False),
    (dict(signal="EMA_DENIED", payment_date="2026-04-10", appeal_deadline="2026-10-07"), False),             # one only EMA's postings show
    (dict(RATE, signal="SECOND_RATE", evidence=REVIEWED), False), (dict(RATE, signal="PROVIDER_RATE_GAP", evidence=REVIEWED), False),
    (dict(RATE, signal="OLD_FEE_SCHEDULE", evidence=REPRICED), False)])
def test_only_an_item_with_a_letter_is_told_to_build_one(store, item, letter):
    """A rate question, a repricing request and a denial no remittance carries have no letter on this site (api.appeal answers that there
    is none), and a letter for a claim that is another payer's is the wrong work: their step says to name the window in what is sent, and
    offers no letter or fax button."""
    T.item(store, **dict(AETNA_ITEM, **dict({"claim_key": "t1-0" if letter else None}, **item)))
    assert states.longer_mark(analysed(store), TODAY)
    step = step_of(store)
    said = " ".join(step["steps"])
    assert ("build_packet" in step["buttons"], "fax_payer" in step["buttons"], "letter" in said) == (letter, letter, letter), (step["buttons"], said)
    assert "press Started" in said and "lost to the deadline" in said
    if not letter:
        assert "Name the longer window in what you send." in said, said


@pytest.mark.parametrize("item,does", [
    ({"claim_key": "t1-0"}, "build the letter, send it and mark it Sent."),
    ({"signal": "EMA_DENIED", "payment_date": "2026-04-10", "appeal_deadline": "2026-10-07"}, "work it with Aetna and mark it Sent.")])
def test_a_started_nobody_pressed_is_never_told_to_press_it(store, item, does):
    """The run hands a Started on from a claim's chase: that item's status menu holds no Started to press."""
    T.item(store, **dict(AETNA_ITEM, status="in_progress", status_changed_at="2026-06-01T10:00:00+00:00", **item))
    row = analysed(store)
    assert row["work_state"] == "expired" and states.longer_mark(row, TODAY)
    said = " ".join(step_of(store)["steps"])
    assert "Started" not in said and f"If the longer window covers this item, {does}" in said, said


def test_a_started_from_before_the_window_closed_is_told_to_check_the_plan(store):
    """Its letter names the longer window and its fax waits for the plan to be checked: a biller who files it on the payer's portal
    was told nothing of either."""
    T.item(store, **dict(AETNA_ITEM, claim_key="t1-0"))
    press(store, "in_progress", "2026-08-04")
    row = analysed(store)
    assert row["work_state"] == "work_now" and row["longer_until"] == "2028-03-10" and not states.longer_worked(row)
    step = step_of(store)
    assert step["route"] == "appeal" and "build_packet" in step["buttons"]
    assert step["steps"][0] == (states.longer_words("aetna_insured", "2028-03-10") + " " + codes.LONGER_WINDOWS["aetna_insured"]["how"]
                                + " The letter names the longer window."), step["steps"]
    assert "Check the plan first." in step["instructions"]           # (what Copy the steps copies)
    # the day before its window closed, and once a person took it up under the longer one, there is nothing to check
    assert "fully insured" not in " ".join(step_of(store, "2026-09-06")["steps"])
    press(store, "open", "2026-11-20")
    analysed(store)
    press(store, "in_progress", "2026-11-23")
    assert "Check the plan first." not in " ".join(step_of(store)["steps"])


@pytest.mark.parametrize("item,until", [
    (dict(CLAIM, evidence=SENT), "2027-03-02"),
    # its evidence names the shorter plan's first-filing limit, and EMA last called it rejected: the words the export and Ask share
    # with the drawer
    (dict(CLAIM, evidence=dict(SENT, file_by="2026-05-31", never_reached=True, ema_status="Rejected", status_as_of="2026-04-01"),
          appeal_deadline="2026-07-30"), "2027-03-02"),
    (dict(CLAIM, signal="REJECTED_PRE_PAYER"), "2027-03-02"), (dict(CLAIM, signal="NOT_SENT"), "2027-03-02"),
    (dict(signal="EMA_DENIED", payment_date="2026-04-10", appeal_deadline="2026-10-07"), "2028-04-10"),
    (dict(RATE, signal="OLD_FEE_SCHEDULE", evidence=REPRICED), "2028-03-10")])
def test_the_step_after_started_gives_no_day_that_has_passed(store, item, until):
    """Its own day passed long ago: the step of an item a person took up under the longer window is dated by that window, at once and
    after the next analysis."""
    T.item(store, **dict(AETNA_ITEM, **item))
    assert states.longer_mark(analysed(store), TODAY)
    press(store, "in_progress", "2026-11-23")
    for when in ("at once", "after the next analysis"):
        step = step_of(store)
        assert step["deadline"] == until, (when, step["deadline"], step["action"])
        gone = [states.day(d) for d in ("2026-05-31", "2026-07-30", "2026-10-07", "2026-07-08")]
        assert not [d for d in gone if d in step["action"] or d in " ".join(step["steps"])], (when, step["action"], step["steps"])
        assert "proof it was first sent on time" not in step["action"], (when, step["action"])
        row = analysed(store)
        if item.get("signal") == "NO_ANSWER":
            assert re.search(rf"t must reach .{{3,40}} by {states.day(until)}", step["action"]), (when, step["action"])
            if row["evidence"] and "never_reached" in row["evidence"]:
                assert story.short_step(row, TODAY) == step["action"]


def test_a_claim_sent_on_time_and_never_answered_needs_no_longer_window(store):
    """Sent on time (its evidence names the shorter plan's first-filing limit, May 31): this case was closed by that plan's 90 and 60
    days and marked "maybe until Mar 2, 2027". The hand read of 24 Dec 2026 says such a claim is still due whichever plan it is: no
    payer answered it, so none of a payer's windows has started. It stays in Work now until a year from the visit and then the plan's
    60 days (codes.unanswered_until), past the longer plan's own limit, so it carries no mark, and a person who starts it has that day."""
    T.remit(store, trace=F.check_no(7), paid_on="2026-11-01", payer="ANTHEM MEDICAID",      # (its remittances reach the store)
            claims=[{"pcn": F.claim_id(7), "cfi": "MC", "lines": [T.ln("99213", 150, 40)]}])
    T.item(store, **{**AETNA_ITEM, **CLAIM, "evidence": dict(SENT, file_by="2026-05-31"), "appeal_deadline": "2026-07-30"})
    row = analysed(store)
    assert (row["work_state"], row["state_rule"], row["closes_on"], row["longer_until"]) == ("work_now", "open_late", "2027-05-01", None), row["state_basis"]
    press(store, "in_progress", "2026-11-23")
    for when in ("at once", "after the next analysis"):
        step = step_of(store)
        assert step["deadline"] == "2027-05-01", (when, step["deadline"], step["action"])
        assert "with proof it was first sent on time" in step["action"] and "Kentucky" not in step["action"], (when, step["action"])
        assert analysed(store)["work_state"] == "work_now", when


@pytest.mark.parametrize("signal,evidence", [("SECOND_RATE", REVIEWED), ("PROVIDER_RATE_GAP", REVIEWED), ("OLD_FEE_SCHEDULE", REPRICED)])
def test_a_rate_question_started_under_the_longer_window_asks_for_every_claim(store, signal, evidence):
    """Each claim's own shorter window closed, so the panel said to raise 0 of its 12 claims, or to have 0 claims worth $0.00 reprocessed."""
    T.item(store, **dict(AETNA_ITEM, **RATE, signal=signal, evidence=evidence))
    analysed(store)
    press(store, "in_progress", "2026-11-23")
    for when in ("at once", "after the next analysis"):
        step = step_of(store)
        said = step["action"] + " " + " ".join(step["steps"])
        assert not re.search(r"\b0 (claims|of)\b|\$0\.00", said), (when, said)
        assert "Mar 10, 2028" in said and "its own remittance" in said, (when, said)
        if signal == "OLD_FEE_SCHEDULE":
            assert "reprocess the 12 claims listed" in said and "$90.00 in all" in said, (when, said)
        analysed(store)
