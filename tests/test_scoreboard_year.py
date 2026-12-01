"""
The scoreboard from January 1, 2026 (the owner's request of 29 Nov 2026: "Make sure the scoreboard already accounts for what
was worked and what was given up this year. Starting Jan 1. Then it should continue from there."): every week from the
week holding Jan 1, 2026 on, with no cap and no reset at a new year; each week's items worked, money back (with its part
after RemitWatch flagged it), lost to deadlines, at risk and given up without a decision; the "Since Jan 1, 2026" line
with each column's total and the list behind it; every dollar once; frozen weeks unchanged; both store kinds where the
states run and both hosts.

Every patient, claim, check, payer and amount is invented (tests/ema_fixtures.py and the builders of tests/test_states.py
and tests/test_results.py).
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess

import pytest

from remitwatch import detect, results, states
from tests import ema_fixtures as F
from tests.test_results import compact_store, dash, denial, paid, run
from tests.test_results import _env  # noqa: F401  (the same environment as test_results: the practice in US Eastern time)
from tests.test_states import SVC, D, charge, denied, event, item, later, line_key, ln, load, new_store, pay, remit, state
from tests.test_states import ledger  # noqa: F401  (EMA's posting ledger, a fixture)

TODAY = "2026-06-30"
STATIC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "remitwatch", "static")


@pytest.fixture(params=["file", "compact"])
def store(request, tmp_path):
    from remitwatch import actions
    s = new_store(str(tmp_path / "store.sqlite")) if request.param == "file" else compact_store()
    actions.ensure_fax_tables(s.conn)
    yield s
    s.close()


def weeks_of(sb: dict) -> dict:
    return {w["week"]: w for w in sb["weeks"]}


def fax_sent(s, fid, day, status="sent"):
    from remitwatch import actions
    actions.upsert_fax(s.conn, {"fax_key": f"{fid}-{day}", "direction": "out", "finding_id": fid, "status": status,
                                "sent_at": f"{day}T15:00:00+00:00", "created_at": f"{day}T14:00:00+00:00",
                                "updated_at": f"{day}T15:00:00+00:00", "pages": 2, "doc": {"actor": "Biller One"},
                                "payer_group": "Anthem / BCBS", "purpose": "appeal", "level": 1})
    s.conn.commit()


# ------------------------------------------------------------------------------------------------------- the world
def year_world(s):
    """Each column from its own source, and the cases that could count one dollar twice."""
    # money back after RemitWatch flagged it (the attribution): F1 denied, flagged Apr 1, paid Apr 20
    denial(s, 1)
    paid(s, 1, on="2026-04-20")
    # paid before RemitWatch flagged it: the payment that closed the item on Feb 10, flagged on May 1
    denial(s, 2, flagged="2026-05-01", status="resolved", work_state="done", recovered_cents=5000, recovered_date="2026-02-10")
    # a window that closed with nobody's decision (never seen in Work now by a run): lost the day its last window closed
    denial(s, 3, work_state="expired", appeal_deadline="2026-03-05", closes_on="2026-03-12")
    # one a person let go before its window closed, and one an owner-approved policy accepts: never lost
    denial(s, 4, work_state="accepted", status="dismissed", appeal_deadline="2026-03-05", closes_on="2026-03-12")
    event(s, "F4", "manual", at="2026-02-20T15:00:00+00:00", frm="open", to="dismissed", actor="Biller One", note="Not worth it")
    denial(s, 12, work_state="accepted", state_rule="owner_policy", appeal_deadline="2026-03-05", closes_on="2026-03-12")
    # written off at posting with nobody's decision: given up the week EMA wrote it off
    denial(s, 5, written_off_cents=4000, written_off_on="2026-03-03", written_off_when="at_posting", service_date="2026-02-02")
    # written off, but a person worked it: never given up
    denial(s, 6, written_off_cents=3000, written_off_on="2026-03-04", written_off_when="at_posting", service_date="2026-02-02")
    event(s, "F6", "manual", at="2026-03-10T15:00:00+00:00", frm="open", to="in_progress", actor="Biller Two")
    # written off (given up) and then its last window closed: what EMA wrote off is given up, only the rest is lost
    denial(s, 7, work_state="expired", appeal_deadline="2026-05-01", closes_on="2026-05-06", written_off_cents=6000,
           written_off_on="2026-03-03", written_off_when="at_posting", service_date="2026-02-02")
    # worked: two days the states read in one week, a status the same week and a fax: one item that week
    denial(s, 8, work_days=json.dumps(["2026-01-02", "2026-01-03"]))
    event(s, "F8", "manual", at="2026-01-02T15:00:00+00:00", frm="open", to="in_progress", actor="Biller One")
    event(s, "F8", "manual", at="2026-01-02T15:00:30+00:00", frm="in_progress", to="appealed", actor="Biller Two")    # two at once
    fax_sent(s, "F8", "2026-01-03")
    # a call a person logged (a work line of the item's buttons): worked that week; a system line is no work
    denial(s, 9)
    event(s, "F9", "call", at="2026-01-06T15:00:00+00:00", actor="Biller One")
    event(s, "F9", "packet", at="2026-01-07T15:00:00+00:00", actor="packets")
    # one payment, two items on its line: the attribution counts it on the earlier-flagged F10; F11, flagged after the
    # payment, carries the same payment as its closing one: never counted again
    _f, tk = denial(s, 10)
    paid(s, 10, on="2026-05-04")
    item(s, finding_id="F11", signal="DENIED_MEDICAL_NECESSITY", line_key=f"{tk}-0-0", claim_key=f"{tk}-0", transaction_key=tk,
         patient_control_number=F.claim_id(10), first_seen="2026-06-01T08:00:00+00:00", status="resolved", work_state="done",
         recovered_cents=9000, recovered_date="2026-05-04")
    return s


# --------------------------------------------------------------------------------------------------- the weeks
def test_the_weeks_start_with_the_week_holding_jan_1_2026_and_go_on_without_a_cap_or_a_reset():
    assert results.SCOREBOARD_FROM == "2026-01-01" and results.SINCE_LABEL == "Since Jan 1, 2026"
    # Jan 1, 2026 is a Thursday: its week is the practice's week from Monday Dec 29, 2025
    assert results.scoreboard_weeks("2026-01-01") == ["2025-12-29"]
    assert results.scoreboard_weeks("2026-01-05") == ["2025-12-29", "2026-01-05"]          # a Monday starts its own week
    weeks = results.scoreboard_weeks("2027-03-10")                                       # a day in 2027
    assert weeks[0] == "2025-12-29" and weeks[-1] == "2027-03-08" and len(weeks) == 63
    assert "2026-12-28" in weeks and "2027-01-04" in weeks                               # the new year resets nothing
    assert all(results._days(a, b) == 7 for a, b in zip(weeks, weeks[1:]))              # never a week dropped
    # a leap day sits in its own Monday's week (Feb 28, 2028), and a day before the start still shows the first week
    assert results.week_of("2028-02-29") == "2028-02-28" and "2028-02-28" in results.scoreboard_weeks("2028-03-01")
    assert results.scoreboard_weeks("2025-12-15") == ["2025-12-15"]


@pytest.mark.parametrize("zone", ["America/New_York", "America/Los_Angeles", "Pacific/Honolulu", "Asia/Kolkata", "Asia/Kathmandu"])
def test_the_fast_day_of_a_moment_is_exactly_the_practices_day(monkeypatch, zone):
    """results._Days (the scoreboard reads every status and fax of the year on each page) gives each stored moment the very
    day _from_start gives it: around midnight, across both clock changes, at the year's end, with a fraction of a second,
    'Z' or another offset, a plain date, and nothing for a day before Jan 1, 2026 or a value that is no day."""
    import datetime as dtm
    import random
    monkeypatch.setenv("REMITWATCH_TZ", zone)
    rnd = random.Random(29)
    days = results._Days("2027-01-10")
    base = dtm.datetime(2025, 12, 30, tzinfo=dtm.timezone.utc)
    moments = []
    for d in ("2025-12-31", "2026-01-01", "2026-03-08", "2026-03-09", "2026-11-01", "2026-11-02", "2026-12-31", "2027-01-01"):
        for h in range(24):
            for m in (0, 14, 29, 30, 44, 45, 59):
                moments.append(f"{d}T{h:02d}:{m:02d}:00+00:00")
    for _ in range(3000):
        t = base + dtm.timedelta(seconds=rnd.randint(0, 400 * 86400))
        moments += [t.isoformat(timespec="seconds"), t.isoformat(timespec="microseconds"),
                    t.strftime("%Y-%m-%dT%H:%M:%SZ"), t.astimezone(dtm.timezone(dtm.timedelta(hours=-5))).isoformat()]
    moments += ["2026-03-03", "2025-12-31", "2026-02-30", "not a day", "", "2031-06-01T12:00:00+00:00", None]
    for m in moments:
        assert days(m) == results._from_start(m), (zone, m)
    assert days.week("2026-03-04") == "2026-03-02" and days.week("2026-01-01") == "2025-12-29"


def test_the_first_week_counts_from_jan_1_on_only(store):
    """The week of Monday Dec 29, 2025 holds Jan 1 to Jan 4: a day of work, a write-off or a payment on Dec 29 to 31 is
    before the start and counts nowhere, on the practice's own calendar (a status set at 10 PM Eastern on Dec 31 is Dec 31)."""
    denial(store, 1, work_days=json.dumps(["2025-12-30"]), written_off_cents=1000, written_off_on="2025-12-30",
           written_off_when="at_posting", service_date="2025-11-03")
    denial(store, 2, work_days=json.dumps(["2026-01-02"]), written_off_cents=2000, written_off_on="2026-01-02",
           written_off_when="at_posting", service_date="2025-11-03")
    denial(store, 3, flagged="2026-03-01", status="resolved", work_state="done", recovered_cents=3000, recovered_date="2025-12-31")
    denial(store, 4, flagged="2026-03-01", status="resolved", work_state="done", recovered_cents=4000, recovered_date="2026-01-01")
    event(store, "F3", "call", at="2026-01-01T03:00:00+00:00", actor="Biller One")        # Dec 31, 10 PM in the practice
    event(store, "F4", "call", at="2026-01-01T15:00:00+00:00", actor="Biller One")
    sb = results.scoreboard(store.conn, TODAY)
    first = sb["weeks"][0]
    assert first["week"] == "2025-12-29" and first["from_files"]
    assert (first["worked_n"], first["given_up_cents"], first["back_cents"]) == (2, 2000, 4000)
    assert results.list_entries(store.conn, "worked:week:2025-12-29", TODAY) == [["F2", 0], ["F4", 0]]
    assert results.list_entries(store.conn, "given_up:since", TODAY) == [["F2", 2000]]
    assert results.list_entries(store.conn, "back:since", TODAY) == [["F4", 4000]]
    s = sb["since"]
    assert (s["worked_n"], s["given_up_cents"], s["back_cents"], s["returned_cents"]) == (2, 2000, 4000, None)


def test_a_today_in_2027_still_shows_every_week_since_jan_1_2026_and_the_totals_since_then(store):
    year_world(store)
    run(store)
    sb = results.scoreboard(store.conn, "2027-03-10")
    got = [w["week"] for w in sb["weeks"]]
    assert got == results.scoreboard_weeks("2027-03-10") and sb["this_week"] == "2027-03-08"
    assert sb["since"]["label"] == "Since Jan 1, 2026" and sb["since"]["start"] == "2026-01-01"
    assert sb["since"]["back_cents"] == 23000 and sb["since"]["given_up_cents"] == 10000 and sb["since"]["lost_cents"] == 12000
    # the totals are the weeks added up
    assert sb["since"]["back_cents"] == sum(w["back_cents"] for w in sb["weeks"])
    assert sb["since"]["lost_cents"] == sum(w["lost_cents"] for w in sb["weeks"])
    assert sb["since"]["given_up_cents"] == sum(w["given_up_cents"] for w in sb["weeks"])


# ------------------------------------------------------------------------------------------- each column's source
def test_each_column_comes_from_its_own_source_week_by_week(store):
    year_world(store)
    run(store)
    sb = results.scoreboard(store.conn, TODAY)
    w = weeks_of(sb)
    assert w["2026-01-05"]["week"] == "2026-01-05" and sb["weeks"][0]["week"] == "2025-12-29" and sb["this_week"] == "2026-06-29"
    # money back after the flag (the part) and before it (the payment that closed the item before RemitWatch flagged it)
    assert (w["2026-04-20"]["back_cents"], w["2026-04-20"]["after_flag_cents"]) == (9000, 9000)
    assert (w["2026-02-09"]["back_cents"], w["2026-02-09"]["after_flag_cents"]) == (5000, 0)
    # one payment, one week, once: F10's 9000 on May 4 (F11's closing payment is the same one)
    assert (w["2026-05-04"]["back_cents"], w["2026-05-04"]["back_n"], w["2026-05-04"]["after_flag_cents"]) == (9000, 1, 9000)
    # lost the week the last window closed (F3 on Mar 12); F7 loses only what EMA had not written off; F4 (let go) never
    assert (w["2026-03-09"]["lost_cents"], w["2026-03-09"]["lost_n"]) == (9000, 1)
    assert (w["2026-05-04"]["lost_cents"], w["2026-05-04"]["lost_n"]) == (3000, 1)
    # given up the week EMA wrote it off (F5 and F7 on Mar 3); F6, worked by a person, never
    assert (w["2026-03-02"]["given_up_cents"], w["2026-03-02"]["given_up_n"]) == (10000, 2)
    # worked: F8 once in the week of Dec 29 (two days, a status and a fax), F9's call (never its system line), F4's let go,
    # F6's status
    assert w["2025-12-29"]["worked_n"] == 1 and w["2026-01-05"]["worked_n"] == 1
    assert w["2026-02-16"]["worked_n"] == 1 and w["2026-03-09"]["worked_n"] == 1
    s = sb["since"]
    assert (s["worked_n"], s["back_cents"], s["back_n"], s["returned_cents"]) == (4, 23000, 3, 18000)
    assert (s["lost_cents"], s["lost_n"], s["given_up_cents"], s["given_up_n"]) == (12000, 2, 10000, 2)
    assert set(s["basis"]) >= {"worked", "back", "returned", "lost", "given_up", "at_risk"}
    assert "newest note" in s["basis"]["worked"] and "after RemitWatch flagged" in s["basis"]["back"]
    # the part never inflates the attribution's own figure (the Results top line and the ROI keep their definition)
    assert dash(store)["money"]["returned_cents"] == s["returned_cents"] == 18000


def test_every_list_agrees_with_its_figure_and_every_dollar_counts_once(store):
    year_world(store)
    run(store)
    sb = results.scoreboard(store.conn, TODAY)
    for w in sb["weeks"]:
        for col, cents, n in (("back", "back_cents", "back_n"), ("lost", "lost_cents", "lost_n"), ("given_up", "given_up_cents", "given_up_n")):
            got = results.list_entries(store.conn, f"{col}:week:{w['week']}", TODAY)
            assert (sum(c for _f, c in got), len(got)) == (w[cents], w[n]), (col, w)
        assert len(results.list_entries(store.conn, f"worked:week:{w['week']}", TODAY)) == w["worked_n"]
    s = sb["since"]
    for col in ("back", "lost", "given_up", "returned"):
        got = results.list_entries(store.conn, f"{col}:since", TODAY)
        assert sum(c for _f, c in got) == s[f"{col}_cents"], col
    assert len(results.list_entries(store.conn, "worked:since", TODAY)) == s["worked_n"]
    # one item, one dollar once: what came back, what was lost and what was given up on an item never add up to more than
    # its dollars (the most of what it was short and what EMA wrote off)
    per: dict = {}
    for col in ("back", "lost", "given_up"):
        for fid, cents in results.list_entries(store.conn, f"{col}:since", TODAY):
            per.setdefault(fid, {})[col] = cents
    for fid, cols in per.items():
        f = dict(zip(("short", "wo"), store.conn.execute("SELECT shortfall_cents, written_off_cents FROM findings WHERE finding_id=?",
                                                          (fid,)).fetchone()))
        assert sum(cols.values()) <= max(f["short"] or 0, f["wo"] or 0), (fid, cols, f)
    assert per["F7"] == {"lost": 3000, "given_up": 6000}
    assert "F4" not in per and "F6" not in per and "F11" not in per and "F12" not in per
    # the lists open on the page (list_rows) as the figures say
    rows = results.list_rows(store.conn, "lost:since", today=TODAY, per=500)
    assert rows["total"] == 2 and {r["finding_id"] for r in rows["items"]} == {"F3", "F7"}


def test_zero_and_negative_amounts_count_nowhere(store):
    """An item expired with nothing short, a closing payment that is a takeback, a write-off EMA reversed: no dollar and no
    item in any column, and the lists open nothing."""
    denial(store, 1, work_state="expired", appeal_deadline="2026-03-05", closes_on="2026-03-12", shortfall_cents=0)
    denial(store, 2, flagged="2026-05-01", status="resolved", work_state="done", recovered_cents=-500, recovered_date="2026-02-10")
    denial(store, 3, written_off_cents=-700, written_off_on="2026-03-03", written_off_when="at_posting", service_date="2026-02-02")
    s = results.scoreboard(store.conn, TODAY)["since"]
    assert (s["lost_cents"], s["lost_n"], s["back_cents"], s["back_n"], s["given_up_cents"], s["given_up_n"]) == (0, 0, 0, 0, 0, 0)
    assert all(results.list_entries(store.conn, f"{c}:since", TODAY) == [] for c in ("lost", "back", "given_up", "worked"))


def test_a_window_a_person_let_go_after_it_closed_stays_lost_and_one_let_go_before_it_closed_never_is(store):
    """Review y-1: the loss came at the deadline. A let go made after the last window closed never takes the loss back out
    of its week (results._lost keeps it so for an item a run saw expire in Work now); one made before it closed is the
    person's decision, never lost (year_world's F4); an owner-approved policy's item (F12) never either."""
    year_world(store)
    run(store)
    lost = lambda: {f: c for f, c in results.list_entries(store.conn, "lost:since", TODAY)}      # noqa: E731
    assert lost()["F3"] == 9000 and "F4" not in lost() and "F12" not in lost()
    # a person lets F3 go on Jun 1, long after its last window closed on Mar 12: still lost, in the week of Mar 9
    store.conn.execute("UPDATE findings SET status='dismissed', work_state='accepted' WHERE finding_id='F3'")
    event(store, "F3", "manual", at="2026-06-01T15:00:00+00:00", frm="open", to="dismissed", actor="Biller One", note="Too old")
    store.conn.commit()
    assert lost()["F3"] == 9000
    assert weeks_of(results.scoreboard(store.conn, TODAY))["2026-03-09"]["lost_cents"] == 9000
    # the skin substitute policy's money is never lost to deadlines (skin_policy_figure counts it)
    store.conn.execute("UPDATE findings SET status='open', work_state='expired', owner_policy=? WHERE finding_id='F3'", (states.SKIN_POLICY,))
    store.conn.commit()
    assert "F3" not in {f for f, _c in results.list_entries(store.conn, "lost:since", TODAY)}


def test_a_loss_the_registry_counted_is_counted_once_with_its_own_day(store):
    """Items that expired while they were in Work now: the registry's loss (dated by the last window, each line once) is the
    one counted, never a second time as an expired item (W2 has no line of its own: only its own loss names it), and
    another item on a line the registry counted adds nothing (F3, raised on F1's line after its window closed)."""
    _f, tk = denial(store, 1, appeal_deadline="2026-05-01", closes_on="2026-05-06")
    tk2 = remit(store, trace=F.check_no(200), paid_on="2026-03-28",
                claims=[{"pcn": F.claim_id(2), "received": "2026-03-05", "lines": [ln("99213", 150, 0, [("CO", "197", 150)])]}])
    item(store, finding_id="W2", line_key=None, claim_key=f"{tk2}-0", transaction_key=tk2, patient_control_number=F.claim_id(2),
         first_seen="2026-04-01T08:00:00+00:00", work_state="work_now", appeal_deadline="2026-05-01", closes_on="2026-05-06")
    run(store, today="2026-04-20")
    store.conn.execute("UPDATE findings SET work_state='expired' WHERE finding_id IN ('F1', 'W2')")
    item(store, finding_id="F3", signal="DENIED_MEDICAL_NECESSITY", line_key=f"{tk}-0-0", claim_key=f"{tk}-0", transaction_key=tk,
         patient_control_number=F.claim_id(1), first_seen="2026-05-20T08:00:00+00:00", work_state="expired",
         appeal_deadline="2026-05-01", closes_on="2026-05-06")
    store.conn.commit()
    run(store, today="2026-06-05")
    assert dash(store)["lost"]["n"] == 2
    sb = results.scoreboard(store.conn, "2026-06-05")
    assert (sb["since"]["lost_cents"], sb["since"]["lost_n"]) == (18000, 2)
    assert weeks_of(sb)["2026-05-04"]["lost_cents"] == 18000
    assert results.list_entries(store.conn, "lost:since", "2026-06-05") == [["F1", 9000], ["W2", 9000]]


# ------------------------------------------------------------------------------------------------------ worked
def test_the_states_read_every_day_a_person_worked_the_item_and_detection_keeps_them(store):
    """states.work_days: a status a person set, a fax that went out, a bill sent again the payer received; never a day the
    files do not give (work already on EMA's first report) nor a fax that did not go out. The detection run keeps the days
    of every run (merge_work_days), so a newer A/R pull that holds only a line's newest note never erases an earlier one."""
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-28",
               claims=[{"pcn": F.claim_id(1), "received": "2026-03-05", "lines": [ln("99213", 150, 0, [("CO", "197", 150)])]}])
    item(store, line_key=f"{tk}-0-0", claim_key=f"{tk}-0", transaction_key=tk, first_seen="2026-04-01T08:00:00+00:00")
    event(store, "F1", "manual", at="2026-04-10T15:00:00+00:00", frm="open", to="in_progress", actor="Biller One")
    fax_sent(store, "F1", "2026-04-14")
    # the corrected claim the payer received on Apr 27 (its answer of May 6)
    remit(store, trace=F.check_no(2), paid_on="2026-05-06",
          claims=[{"pcn": F.claim_id(1, sub=2), "received": "2026-04-27", "lines": [ln("99213", 150, 0, [("CO", "197", 150)])]}])
    f = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    st = states.state_of(store.conn, f, today="2026-05-20")
    assert st["work_days"] == ["2026-04-10", "2026-04-14", "2026-04-27"], st["work_days"]
    ev = [{"kind": "note", "date": "2026-02-02", "dated_by": "first_report"}, {"kind": "fax", "date": "2026-02-03", "confirmed": False},
          {"kind": "appeal", "date": "2026-02-04", "dated_by": "note_date"}, {"kind": "answer", "date": "2026-02-05"},
          {"kind": "no_appeal", "date": "2026-02-06", "dated_by": "first_seen"}, {"kind": "call", "date": "not a day"}]
    assert states.work_days(ev) == ["2026-02-04", "2026-02-06"]
    # the run keeps every day it saw before: never one lost, never one twice
    assert detect.merge_work_days('["2026-04-10"]', ["2026-04-27", "2026-04-10"]) == '["2026-04-10","2026-04-27"]'
    assert detect.merge_work_days(None, []) is None and detect.merge_work_days("not json", ["2026-01-02"]) == '["2026-01-02"]'


def test_an_ema_note_a_bill_sent_again_and_a_status_in_one_week_are_one_item_worked(store, ledger, tmp_path):
    """EMA's work with its date (an A/R billing note dated Apr 20 about a call and a reprocessing), the corrected claim the
    payer received on Apr 22 and a person's status on Apr 21: three days of work in one week, one item worked that week."""
    tk = denied(store, reason=("CO", "B10"))
    item(store, signal="PROCEDURE_BUNDLED", category="bundling", carc="B10", line_key=line_key(store, tk), claim_key=f"{tk}-0",
         transaction_key=tk)
    ar = [F.ar_row(claim=F.claim_id(1), link=F.link_no(1), svc=SVC, cpt="99213", current=150, denial=150, status="Denied",
                   note="04/20 spoke with rep, reprocessing request, allow 30 days", aging=D(2026, 4, 28))]
    load(store, ledger, tmp_path, [charge(F.link_no(1), status="Denied"), pay(F.link_no(1), F.check_no(1), 0), later()], ar_rows=ar)
    for col, decl in (("note_kind", "TEXT"), ("note_date", "TEXT"), ("note_wait", "INTEGER")):
        if col not in {r[1] for r in store.conn.execute("PRAGMA table_info(ema_ar)")}:
            store.conn.execute(f"ALTER TABLE ema_ar ADD COLUMN {col} {decl}")
    c = states.classify_note("04/20 spoke with rep, reprocessing request, allow 30 days", as_of="2026-04-28")
    store.conn.execute("UPDATE ema_ar SET note_kind=?, note_date=?, note_wait=?", (",".join(c["kinds"]), c["date"], c["wait_days"]))
    remit(store, trace=F.check_no(2), paid_on="2026-05-01",
          claims=[{"pcn": F.claim_id(1, sub=2), "received": "2026-04-22", "lines": [ln("99213", 150, 0, [("CO", "B10", 150)])]}])
    event(store, "F1", "manual", at="2026-04-21T15:00:00+00:00", frm="open", to="in_progress", actor="Biller One")
    st = state(store, today="2026-05-03")
    assert st["work_days"] == ["2026-04-20", "2026-04-21", "2026-04-22"], st["work_days"]
    # what the detection run keeps on the item (detect._set_states): the days of this run and of every earlier one
    store.conn.execute("UPDATE findings SET work_days=? WHERE finding_id='F1'", (detect.merge_work_days(None, st["work_days"]),))
    store.conn.commit()
    sb = results.scoreboard(store.conn, "2026-05-03")
    assert weeks_of(sb)["2026-04-20"]["worked_n"] == 1 and sb["since"]["worked_n"] == 1
    assert results.list_entries(store.conn, "worked:week:2026-04-20", "2026-05-03") == [["F1", 0]]


@pytest.mark.parametrize("kind", ["file", "compact"])
def test_a_later_ar_pull_with_only_the_newest_note_keeps_the_earlier_day_worked(tmp_path, monkeypatch, kind):
    """The whole detection run, twice, on each store kind: the first A/R holds a note dated Apr 20, the next one only the
    line's newest note (May 11). The item keeps both days and the scoreboard counts it worked in both weeks."""
    from remitwatch import ema_ledger as el
    from remitwatch.store import Store
    from tests import test_ema_wiring as W
    monkeypatch.setenv("REMITWATCH_EMA_STRICT", "1")
    if kind == "file":
        s = W._new_store(str(tmp_path / "store.sqlite"))
    else:
        monkeypatch.setenv("REMITWATCH_MODE", "serverless")
        monkeypatch.setenv("REMITWATCH_EMA_REPORTS", "all")
        s = Store(":memory:", compact=True)
        W.er.ensure_schema(s.conn)
        s.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('ema:key_salt', ?)", (W.SALT_HEX,))
        s.conn.commit()
    lg = el.Ledger.open(str(tmp_path / "ema_ledger.sqlite"))
    try:
        W.remit(s, trace=F.check_no(1), paid_on="2026-03-28",
                claims=[{"pcn": F.claim_id(1), "lines": [(W.S, "99213", 150, 0, [("CO", "197", 150)])]}])
        rows = [W.charge(F.link_no(1)), W.pay(F.link_no(1), F.check_no(1), 0),
                W.charge(F.link_no(99), cpt="99212", patient=3, svc=D(2026, 3, 20), posted=D(2026, 5, 1), status="Payment Pending")]
        ar = [F.ar_row(claim=F.claim_id(1), link=F.link_no(1), status="Denied", denial=150, current=150, aging=D(2026, 4, 28),
                       svc=W.SVC, note="04/20 spoke with rep, reprocessing request, allow 30 days")]
        W.load(s, lg, tmp_path, rows, ar)
        W.run(s, today="2026-05-03")
        first = W.one(s, "signal = 'DENIED_AUTH'")
        assert json.loads(first["work_days"]) == ["2026-04-20"], first["work_days"]
        ar = [F.ar_row(claim=F.claim_id(1), link=F.link_no(1), status="Denied", denial=150, current=150, aging=D(2026, 5, 12),
                       svc=W.SVC, note="05/11 called the payer, sent a corrected claim")]
        W.load(s, lg, tmp_path, [W.charge(F.link_no(98), cpt="99212", patient=3, svc=D(2026, 3, 21), posted=D(2026, 5, 12),
                                          status="Payment Pending")], ar)
        W.run(s, today="2026-05-15")
        again = W.one(s, "signal = 'DENIED_AUTH'")
        assert again["finding_id"] == first["finding_id"]
        assert json.loads(again["work_days"]) == ["2026-04-20", "2026-05-11"], again["work_days"]
        w = weeks_of(results.scoreboard(s.conn, "2026-05-15"))
        assert w["2026-04-20"]["worked_n"] == 1 and w["2026-05-11"]["worked_n"] == 1
    finally:
        lg.close()
        s.close()


def test_worked_counts_each_item_once_a_week_from_every_dated_source(store):
    denial(store, 1, work_days=json.dumps(["2026-03-02", "2026-03-04", "2026-03-10"]))
    event(store, "F1", "manual", at="2026-03-03T15:00:00+00:00", frm="open", to="appealed", actor="Biller One")
    fax_sent(store, "F1", "2026-03-05")
    denial(store, 2, work_days=json.dumps(["2025-12-30", "2026-01-01"]))       # Dec 30 is before the start: Jan 1 only
    denial(store, 3)
    event(store, "F3", "paid_on_later_remit", at="2026-03-03T15:00:00+00:00", actor="system")     # the run's own line
    event(store, "F3", "call", at="2026-03-04T15:00:00+00:00", actor="system")                    # no person's call
    fax_sent(store, "F3", "2026-03-05", status="failed")                                           # a fax that did not go out
    denial(store, 4, work_days="not a list")                                        # a damaged value counts nothing
    sb = results.scoreboard(store.conn, TODAY)
    w = weeks_of(sb)
    assert w["2026-03-02"]["worked_n"] == 1 and w["2026-03-09"]["worked_n"] == 1 and w["2025-12-29"]["worked_n"] == 1
    assert sb["since"]["worked_n"] == 2
    assert results.list_entries(store.conn, "worked:week:2026-03-02", TODAY) == [["F1", 0]]
    assert results.list_entries(store.conn, "worked:since", TODAY) == [["F1", 0], ["F2", 0]]


def test_a_detection_run_keeps_the_days_seen_by_an_earlier_run(store):
    """The A/R holds only the newest note of a line: a day an earlier run read stays on the item when a later run no longer
    sees it (detect._set_states merges them)."""
    item(store, work_days=json.dumps(["2026-02-02"]))
    det = detect.Detector.__new__(detect.Detector)
    det.state_rules, det.ema_counts = {}, __import__("collections").Counter()
    rows = [dict(store.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())]
    calls = []

    def step(name, fn, *a, **kw):
        calls.append(name)
        return {"F1": {"work_state": "work_now", "rule": "unworked", "work_days": ["2026-03-09"]}} if name == "states" else None
    det._ema_step = step
    det.ema_on, det.ema_outcomes, det.today, det.conn = False, {}, TODAY, store.conn
    det._never_payable_block = lambda r, st: None
    det._payer_work_size = lambda r, st, s: None
    det._set_states(rows)
    assert json.loads(rows[0]["work_days"]) == ["2026-02-02", "2026-03-09"] and "states" in calls


# ----------------------------------------------------------------------------------------------- frozen weeks
def test_a_frozen_week_keeps_its_columns_and_a_week_before_the_first_run_is_worked_out_from_the_files(store):
    denial(store, 1)
    paid(store, 1, on="2026-04-20")
    denial(store, 2, written_off_cents=2500, written_off_on="2026-03-03", written_off_when="at_posting", service_date="2026-02-02")
    run(store, today="2026-04-22")                         # the first run: the week of Apr 20 is measured from here on
    run(store, today="2026-05-11")                         # that week ended Apr 26 and settled 14 days later: frozen
    snap = {s["week"]: s for s in results.snapshots(store.conn)}["2026-04-20"]
    assert snap["final"] and snap["year"]["back_cents"] == 9000 and snap["year"]["given_up_cents"] == 0
    frozen = json.dumps(snap, sort_keys=True)
    # later: a write-off dated in that week and a person's status in it; a later write-off in a week before the first run
    denial(store, 3, written_off_cents=4000, written_off_on="2026-04-21", written_off_when="at_posting", service_date="2026-02-02")
    event(store, "F1", "manual", at="2026-04-22T15:00:00+00:00", frm="open", to="in_progress", actor="Biller One")
    denial(store, 4, written_off_cents=1000, written_off_on="2026-03-04", written_off_when="at_posting", service_date="2026-02-02")
    run(store, today="2026-05-20")
    assert json.dumps({s["week"]: s for s in results.snapshots(store.conn)}["2026-04-20"], sort_keys=True) == frozen
    w = weeks_of(results.scoreboard(store.conn, "2026-05-20"))
    apr = w["2026-04-20"]
    assert apr["frozen"] and (apr["given_up_cents"], apr["worked_n"], apr["back_cents"]) == (0, 0, 9000)
    assert apr["now"] == {"given_up_cents": 4000, "given_up_n": 1, "worked_n": 1}
    assert results.list_entries(store.conn, "given_up:week:2026-04-20", "2026-05-20") == []
    assert results.list_entries(store.conn, "given_up:week_now:2026-04-20", "2026-05-20") == [["F3", 4000]]
    # the week of Mar 2 ended before the first run: worked out from the files each time, so the later write-off shows in it
    mar = w["2026-03-02"]
    assert mar["from_files"] and not mar.get("frozen") and mar["given_up_cents"] == 3500
    assert not w["2026-05-18"]["from_files"] and not w["2026-05-18"].get("frozen")       # a newer week is still moving


# ------------------------------------------------------------------------------------------- older stores, hosts
# the findings' columns newer than the scoreboard (work_days) and than the states (the last window, the payer's own limit, the
# owner's policy...), and a store from before the states and EMA's write-offs
NEWER = ("work_days", "closes_on", "legal_deadline", "owner_policy", "state_rule", "late_until", "late_kind", "skin_kind")
OLDEST = NEWER + ("work_state", "follow_up_on", "state_basis", "written_off_on", "written_off_when", "written_off_kind",
                  "written_off_source", "expected_value_cents", "recovery_rate", "recovery_basis")


def strip_columns(s, drop) -> None:
    """The store (or a dashboard's copy) as an older release left it: the findings table without these columns."""
    keep = [r[1] for r in s.conn.execute("PRAGMA table_info(findings)") if r[1] not in drop]
    s.conn.execute("ALTER TABLE findings RENAME TO findings_all")
    s.conn.execute(f"CREATE TABLE findings AS SELECT {', '.join(keep)} FROM findings_all")
    s.conn.execute("DROP TABLE findings_all")
    s.conn.commit()


@pytest.mark.parametrize("drop", [NEWER, OLDEST], ids=["before_the_scoreboard", "before_the_states"])
def test_a_store_without_the_newer_columns_still_answers(store, drop):
    """Every figure answers from what the store has, never 'no such column', and each list still agrees with its figure."""
    year_world(store)
    strip_columns(store, drop)
    run(store)
    sb = results.scoreboard(store.conn, TODAY)
    s = sb["since"]
    assert [w["week"] for w in sb["weeks"]] == results.scoreboard_weeks(TODAY)
    for col in ("back", "lost", "given_up"):
        assert s[f"{col}_cents"] == sum(w[f"{col}_cents"] for w in sb["weeks"]), col
        got = results.list_entries(store.conn, f"{col}:since", TODAY)
        assert (sum(c for _f, c in got), len(got)) == (s[f"{col}_cents"], s[f"{col}_n"]), col
    assert len(results.list_entries(store.conn, "worked:since", TODAY)) == s["worked_n"]
    if drop == NEWER:
        # worked from the app's own marks and the faxes (F8's days the states read are gone with the column, its status and
        # fax that week stand); a loss dated by the item's own date when the store has no last window: F3 on Mar 5, F7 (less
        # its write-off) on May 1
        w = weeks_of(sb)
        assert s["worked_n"] == 4 and w["2025-12-29"]["worked_n"] == 1
        assert (s["back_cents"], s["returned_cents"], s["lost_cents"], s["given_up_cents"]) == (23000, 18000, 12000, 10000)
        assert w["2026-03-02"]["lost_cents"] == 9000 and w["2026-04-27"]["lost_cents"] == 3000
    else:
        # a store the analysis never brought up to the states: every Results figure is empty there (results._fx), never an
        # error, the year's too
        assert (s["worked_n"], s["back_cents"], s["lost_cents"], s["given_up_cents"]) == (0, 0, 0, 0)
    assert len(results.year_lines(store.conn, TODAY)) == 4


def test_figures_a_run_stored_before_the_scoreboard_still_count_every_dollar_once(store):
    """A run of the release before this one stored its figures without the scoreboard's parts (the serverless copy keeps
    them until the next analysis): the parts are read again from the lists that run stored, so the same payment on two
    items of a line still counts once and a loss the registry counted is never counted again."""
    year_world(store)
    run(store)
    want = results.scoreboard(store.conn, TODAY)
    d = results.dashboard(store.conn)
    d.pop("year_parts")
    results._set_meta(store.conn, results.DASH_KEY, d)
    store.conn.commit()
    got = results.scoreboard(store.conn, TODAY)
    keep = ("worked_n", "back_cents", "back_n", "returned_cents", "lost_cents", "lost_n", "given_up_cents", "given_up_n")
    assert {k: got["since"][k] for k in keep} == {k: want["since"][k] for k in keep}
    assert results.list_entries(store.conn, "back:since", TODAY) == results.year_list(
        results.year_since(results.year_figures(store.conn, TODAY)), "back")
    assert "F11" not in {f for f, _c in results.list_entries(store.conn, "back:since", TODAY)}


def _site_world(path: str) -> None:
    s = new_store(path)
    from remitwatch import actions
    actions.ensure_fax_tables(s.conn)
    year_world(s)
    run(s)
    s.close()


@pytest.mark.parametrize("mode", ["server", "serverless"])
def test_both_hosts_show_the_same_year_and_open_the_same_lists(tmp_path, monkeypatch, mode):
    from fastapi.testclient import TestClient

    import remitwatch.api as api
    from remitwatch import cloud
    from remitwatch.state import LocalState
    db = str(tmp_path / "store.sqlite")
    _site_world(db)
    monkeypatch.setattr(results, "_today", lambda *a, **k: str(a[0])[:10] if a and a[0] else TODAY)
    for k in ("DROPBOX_APP_KEY", "DROPBOX_APP_SECRET", "DROPBOX_REFRESH_TOKEN", "REMITWATCH_STATE_DIR", "VERCEL", "CRON_SECRET"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("REMITWATCH_TMP", str(tmp_path / "scratch"))
    monkeypatch.setattr(api, "PASSWORD", "")
    monkeypatch.setattr(api, "DB_PATH", db)
    api.ensure_server_schema(db)
    want = results.scoreboard(sqlite3.connect(db), TODAY)
    if mode == "serverless":
        st = LocalState(str(tmp_path / "state"))
        conn = sqlite3.connect(db)
        try:
            cloud.save_serving(st, conn)
        finally:
            conn.close()
        monkeypatch.setenv("REMITWATCH_MODE", "serverless")
        monkeypatch.setenv("REMITWATCH_STATE_DIR", str(tmp_path / "state"))
        monkeypatch.setattr(cloud, "SERVING_COPY", cloud.ServingCopy())
    else:
        monkeypatch.setenv("REMITWATCH_MODE", "server")
    c = TestClient(api.app)
    sb = c.get("/api/results/scoreboard").json()
    keep = ("worked_n", "back_cents", "back_n", "returned_cents", "lost_cents", "lost_n", "given_up_cents", "given_up_n")
    assert {k: sb["since"][k] for k in keep} == {k: want["since"][k] for k in keep}
    # the tiles are the Since line's figures on both hosts (review y-6: one definition of each)
    assert (sb["lost_cents"], sb["given_up_cents"]) == (sb["since"]["lost_cents"], sb["since"]["given_up_cents"]) == (12000, 10000)
    assert [(w["week"], w["back_cents"], w["lost_cents"], w["given_up_cents"], w["worked_n"]) for w in sb["weeks"]] == \
        [(w["week"], w["back_cents"], w["lost_cents"], w["given_up_cents"], w["worked_n"]) for w in want["weeks"]]
    for key in ("lost:since", "back:since", "given_up:since", "worked:since", "returned:since", "lost:week:2026-03-09"):
        r = c.get("/api/results/list", params={"key": key, "per": 500})
        assert r.status_code == 200, (key, r.text)
        assert r.json()["total"] == len(results.list_entries(sqlite3.connect(db), key, TODAY)), key
    csv = c.get("/api/results/list.csv", params={"key": "lost:since"})
    assert csv.status_code == 200 and "F3" in csv.text and "F7" in csv.text
    # Today's strip reads the scoreboard's own current week, never a second count
    b = c.get("/api/brief").json()
    cw = next(w for w in sb["weeks"] if w["week"] == sb["this_week"])
    assert b["score_week"] == {"week": cw["week"], "after_flag_cents": cw["after_flag_cents"], "lost_cents": cw["lost_cents"]}


# ---------------------------------------------------------------------------------------------- email and page
def test_the_weekly_email_and_report_say_each_total_in_one_line(store, monkeypatch):
    from remitwatch import report, runtime
    year_world(store)
    run(store)
    lines = results.year_lines(store.conn, TODAY)
    assert len(lines) == 4 and all(x.startswith("Since Jan 1, 2026, ") for x in lines)
    assert "items worked: 4 " in lines[0] and "newest note" in lines[0]
    assert "money back: $230.00 on 3 items, of it $180.00 after RemitWatch flagged it" in lines[1]
    assert "lost to deadlines: $120.00 on 2 items" in lines[2] and "given up without a decision: $100.00 on 2 items" in lines[3]
    assert lines[0] in results.email_lines(store.conn, TODAY)
    monkeypatch.setattr(runtime, "practice_today", lambda *a, **k: TODAY)
    text = report.build_report(store)
    assert all(f"- {x}" in text for x in lines)
    assert "\u2014" not in text and all("\u2014" not in x for x in lines)


# Results' own code (results.js) with index.html's helpers, in node (tests/test_ui_pages.py's way): the scoreboard of the
# invented world above, as the API gives it
NODE_JS = r"""
const fs = require('fs'), path = require('path'), vm = require('vm');
const read = f => fs.readFileSync(path.join(process.argv[2], f), 'utf8');
const html = read('index.html');
const grab = (src, re) => { const m = src.match(re); if (!m) throw new Error('not found: ' + re); return m[0]; };
const helpers = [/const money = [^\n]*\n/, /const money2 = [^\n]*\n/, /const esc = [^\n]*\n/, /function qs\([^\n]*\n/].map(re => grab(html, re)).join('\n');
const ctx = { console, state: {}, $: () => null, document: { querySelector: () => null, querySelectorAll: () => [] } };
vm.createContext(ctx);
vm.runInContext(helpers + read('results.js'), ctx);
const s = JSON.parse(fs.readFileSync(process.argv[3], 'utf8'));
ctx.state.rsScore = s;
const out = { html: ctx.rsScoreHtml(s) };
out.titles = ['worked:since', 'back:week:2026-06-22', 'lost:week_now:2026-04-20', 'given_up:since', 'returned:since',
              'lost:week:2026-03-09'].map(k => ctx.rsTitle(k));
console.log(JSON.stringify(out));
"""


def test_results_shows_every_week_newest_first_and_the_since_line_each_opening_its_list(store, tmp_path):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    year_world(store)
    run(store)
    sb = results.scoreboard(store.conn, TODAY)
    js, data = tmp_path / "page.js", tmp_path / "score.json"
    js.write_text(NODE_JS, encoding="utf-8")
    data.write_text(json.dumps(sb), encoding="utf-8")
    res = subprocess.run([node, str(js), STATIC, str(data)], capture_output=True, text=True, timeout=60)
    assert res.returncode == 0, res.stderr[-2000:]
    got = json.loads(res.stdout)
    html = got["html"]
    # every week from the week of Dec 29, 2025 to this week, newest first, in the box that scrolls
    rows = html.split("<tr><td>")[1:]
    assert 'class="scroll rs-weeks"' in html and len(rows) == len(sb["weeks"]) == 27
    assert "Jun 29, 2026" in rows[0] and "Dec 29, 2025" in rows[-1] and "from Jan 1" in rows[-1]
    # the Since line: each figure opens its list and says what it counts on hover
    for key in ("worked:since", "back:since", "returned:since", "lost:since", "given_up:since"):
        assert f'data-key="{key}"' in html, key
    assert "Since Jan 1, 2026" in html and "after RemitWatch flagged it" in html and "$230" in html and "$120" in html
    # each week's figure opens its own list; a week before the first run says it is worked out from the files
    for key in ("worked:week:2025-12-29", "back:week:2026-02-09", "returned:week:2026-04-20", "lost:week:2026-03-09",
                "given_up:week:2026-03-02"):
        assert f'data-key="{key}"' in html, key
    assert "worked out from the files" in rows[-1] and "still moving" in rows[0] and "worked out from the files" not in rows[0]
    t = got["titles"]
    assert t[0] == "Items worked, since Jan 1, 2026" and t[1].startswith("Money back in the week of Jun 22, 2026")
    assert t[2].endswith(", as read today") and t[3] == "Given up without a decision, since Jan 1, 2026"
    assert t[4] == "Money back after RemitWatch flagged it, since Jan 1, 2026" and t[5].endswith("worked out from the files")
    assert all("_" not in x for x in t)
    assert "\u2014" not in html and 'style="' not in html


def test_the_docs_say_what_each_column_counts_in_the_pages_own_words():
    """README.md and docs/OPERATIONS.md say what each column counts, where it comes from and that items worked is an
    undercount, quoting only words the page shows."""
    root = os.path.dirname(os.path.dirname(STATIC))
    read = lambda name: " ".join(open(os.path.join(root, name), encoding="utf-8").read().split())      # noqa: E731
    page = read("remitwatch/static/results.js")
    ops, readme = read("docs/OPERATIONS.md"), read("README.md")
    for words in ("Week by week", "Since Jan 1, 2026", "worked out from the files", "still moving", "after flag",
                  "after RemitWatch flagged it", "worked out by the first run", "freezes at the next run"):
        assert words in page, words
        assert words in ops, words
    for column in ("**Worked**", "**Money back**", "**Lost to deadlines**", "**At risk**", "**Given up without a decision**"):
        assert column in ops, column
    assert "newest note of a line" in ops and "least that was done" in ops
    assert "the scoreboard since Jan 1, 2026" in readme and "newest note of a line" in readme
    assert results.SCOREBOARD_FROM == "2026-01-01" and "the week of Monday December 29, 2025" in ops


# ------------------------------------------------------------------------------- the review's fixes (y-1 to y-10)
def lost_of(s, today=TODAY) -> dict:
    return {f: c for f, c in results.list_entries(s.conn, "lost:since", today)}


def test_a_loss_stays_a_loss_when_a_person_lets_the_item_go_after_its_window_closed_whichever_run_saw_it(store):
    """y-1: F1's window closed before any run, F2 expired while it was in Work now at a run (the registry's loss). A person
    lets both go on Jun 10, months after both windows closed: the same late decision keeps both losses in the weeks their
    windows closed, whichever run saw the item first."""
    denial(store, 1, work_state="expired", appeal_deadline="2026-03-05", closes_on="2026-03-12")
    denial(store, 2, appeal_deadline="2026-05-01", closes_on="2026-05-06")
    run(store, today="2026-04-20")
    store.conn.execute("UPDATE findings SET work_state='expired' WHERE finding_id='F2'")
    store.conn.commit()
    run(store, today="2026-06-05")
    assert lost_of(store) == {"F1": 9000, "F2": 9000}
    for fid in ("F1", "F2"):
        store.conn.execute("UPDATE findings SET status='dismissed', work_state='accepted' WHERE finding_id=?", (fid,))
        event(store, fid, "manual", at="2026-06-10T15:00:00+00:00", frm="open", to="dismissed", actor="Biller One", note="Too old")
    run(store, today="2026-06-15")
    sb = results.scoreboard(store.conn, TODAY)
    w = weeks_of(sb)
    assert lost_of(store) == {"F1": 9000, "F2": 9000}
    assert w["2026-03-09"]["lost_cents"] == 9000 and w["2026-05-04"]["lost_cents"] == 9000
    assert sb["since"]["lost_cents"] == sb["lost_cents"] == 18000


def test_the_first_decision_a_person_made_decides_whether_a_closed_window_is_lost(store):
    """y-1: Sent before the window closed and let go after it (F1) was decided in time: never lost. Started in time and let
    go after it (F2): a Started is no decision, lost. A hide rule (F3) or a person's Done (F4) after the window closed keep
    the loss; a Done on the window's last day (F5) is in time, and so is a let go of Dec 31, 2025 at 10 PM Eastern (F6, a
    moment stored on UTC's Jan 1)."""
    for n in range(1, 7):
        denial(store, n, appeal_deadline="2026-03-05", closes_on="2026-03-12")
    store.conn.execute("UPDATE findings SET status='dismissed', work_state='accepted' WHERE finding_id IN ('F1','F2','F3','F6')")
    event(store, "F6", "manual", at="2026-01-01T03:00:00+00:00", frm="open", to="dismissed", actor="Biller One")
    store.conn.execute("""UPDATE findings SET status='resolved', work_state='done', state_rule='person_done', recovered_cents=0
                          WHERE finding_id IN ('F4','F5')""")
    event(store, "F1", "manual", at="2026-03-02T15:00:00+00:00", frm="open", to="appealed", actor="Biller One")
    event(store, "F1", "manual", at="2026-06-01T15:00:00+00:00", frm="appealed", to="dismissed", actor="Biller One")
    event(store, "F2", "manual", at="2026-03-02T15:00:00+00:00", frm="open", to="in_progress", actor="Biller One")
    event(store, "F2", "manual", at="2026-06-01T15:00:00+00:00", frm="in_progress", to="dismissed", actor="Biller One")
    event(store, "F3", "hidden", at="2026-06-01T15:00:00+00:00", frm="open", to="dismissed", actor="hide rule")
    event(store, "F4", "manual", at="2026-06-01T15:00:00+00:00", frm="open", to="resolved", actor="Biller Two", note="Done")
    event(store, "F5", "manual", at="2026-03-12T15:00:00+00:00", frm="open", to="resolved", actor="Biller Two", note="Done")
    assert lost_of(store) == {"F2": 9000, "F3": 9000, "F4": 9000}
    assert weeks_of(results.scoreboard(store.conn, TODAY))["2026-03-09"]["lost_n"] == 3


def test_a_remainder_left_after_a_part_payment_is_lost_when_its_window_closes(store):
    """y-2: the payer pays $60 of a $90 denial after RemitWatch flagged it; detection sizes the item at the $30 left (as
    detect._second_role_short does) and its window closes unworked. $60 came back and $30 was lost: every dollar once,
    none dropped, the same figure as the registry's."""
    denial(store, 1, appeal_deadline="2026-05-01", closes_on="2026-05-06")
    paid(store, 1, on="2026-04-20", amount=60)
    store.conn.execute("UPDATE findings SET shortfall_cents=3000, evidence=? WHERE finding_id='F1'",
                       ('{"second_role": {"left_cents": 3000, "size_before_cents": 9000}}',))
    store.conn.commit()
    run(store, today="2026-04-25")
    store.conn.execute("UPDATE findings SET work_state='expired' WHERE finding_id='F1'")
    store.conn.commit()
    run(store, today="2026-06-05")
    assert dash(store)["lost"]["cents"] == 3000
    sb = results.scoreboard(store.conn, "2026-06-05")
    assert (sb["since"]["back_cents"], sb["since"]["lost_cents"], sb["lost_cents"]) == (6000, 3000, 3000)


def test_a_write_off_before_jan_1_is_not_lost_again_when_the_window_closes_in_2026(store):
    """y-2: EMA wrote off $60 of a $90 denial at posting on Dec 15, 2025 (given up before the scoreboard starts); its last
    window closed on Feb 10, 2026 unworked: only the $30 EMA had not written off is lost."""
    denial(store, 1, work_state="expired", appeal_deadline="2026-02-03", closes_on="2026-02-10", written_off_cents=6000,
           written_off_on="2025-12-15", written_off_when="at_posting", service_date="2025-11-03")
    assert lost_of(store) == {"F1": 3000}
    assert results.list_entries(store.conn, "given_up:since", TODAY) == []


def test_a_fee_item_whose_window_closed_is_lost_whichever_run_saw_it(store):
    """y-4: two fee items a biller works (takebacks, the registry's scope: category fees), both expired unworked: one before
    any run, one in Work now at a run (the registry's loss). One scope for the column: both are lost. Two payment vendor's
    fees (FEE_SKIM) the same way: the owner's work (detect.OWNER_WORK_SIGNALS, 1 Dec 2026), both lost on the owner's own
    line (owner_lost) whichever run saw them, never in the billers' lost to deadlines."""
    for n, sig in ((1, "TAKEBACK"), (3, "FEE_SKIM")):
        denial(store, n, signal=sig, category="fees", work_state="expired", appeal_deadline="2026-03-05", closes_on="2026-03-12")
        denial(store, n + 1, signal=sig, category="fees", appeal_deadline="2026-05-01", closes_on="2026-05-06")
    run(store, today="2026-04-20")
    store.conn.execute("UPDATE findings SET work_state='expired' WHERE finding_id IN ('F2','F4')")
    store.conn.commit()
    run(store, today="2026-06-05")
    assert lost_of(store, "2026-06-05") == {"F1": 9000, "F2": 9000}
    owner = {f: c for f, c in results.list_entries(store.conn, "owner_lost:since", "2026-06-05")}
    assert owner == {"F3": 9000, "F4": 9000}, owner
    sb = results.scoreboard(store.conn, "2026-06-05")
    assert sb["lost_cents"] == 18000 and (sb["owner_work"]["lost_cents"], sb["owner_work"]["lost_n"]) == (18000, 2), (sb["lost_cents"], sb["owner_work"])


def test_one_payment_dated_two_ways_counts_once(store):
    """y-5: one $90 payment, the 835 dated Apr 3 (after the flag of Apr 1, the attribution's money) and EMA's posting of
    Mar 31 dating the item's closure: the same payment, in one week only."""
    denial(store, 1)
    paid(store, 1, on="2026-04-03")
    store.conn.execute("""UPDATE findings SET status='resolved', work_state='done', recovered_cents=9000,
                          recovered_date='2026-03-31', auto_note='Paid in EMA: posted 2026-03-31' WHERE finding_id='F1'""")
    store.conn.commit()
    run(store)
    assert dash(store)["money"]["returned_cents"] == 9000
    s = results.scoreboard(store.conn, TODAY)["since"]
    assert (s["back_cents"], s["returned_cents"]) == (9000, 9000)


def test_a_payment_made_before_the_flag_and_posted_after_it_still_counts(store):
    """y-5: the 835 is dated Mar 30 (before the flag of Apr 1: never the attribution's) and EMA posted it Apr 2, the day the
    automatic closure is dated by: the $90 that came back counts, once, on the closure's day."""
    denial(store, 1)
    paid(store, 1, on="2026-03-30")
    store.conn.execute("""UPDATE findings SET status='resolved', work_state='done', recovered_cents=9000,
                          recovered_date='2026-04-02', auto_note='Paid in EMA: posted 2026-04-02' WHERE finding_id='F1'""")
    store.conn.commit()
    run(store)
    s = results.scoreboard(store.conn, TODAY)["since"]
    assert (s["back_cents"], s["returned_cents"]) == (9000, 0)
    assert weeks_of(results.scoreboard(store.conn, TODAY))["2026-03-30"]["back_cents"] == 9000


def test_a_persons_paid_after_the_flag_is_the_attributions_to_count(store):
    """y-5: a person's Paid dated after the flag is the attribution's (its mark rule), never counted a second time here; and
    one on money the payer paid after the flag and took back (the attribution counts nothing, its mark rule lists it apart)
    is never money back here either."""
    from remitwatch import actions
    from tests.test_results import remit as remit835
    denial(store, 1)
    store.conn.execute("""UPDATE findings SET status='resolved', work_state='done', recovered_cents=9000, recovered_date='2026-04-15'
                          WHERE finding_id='F1'""")
    store.conn.commit()
    fid, _ = denial(store, 2)
    paid(store, 2, on="2026-04-20", amount=90)
    actions.apply_status(store.conn, fid, "resolved", actor="Biller One", at="2026-04-22T10:00:00+00:00")
    store.conn.execute("UPDATE findings SET recovered_cents=9000, recovered_date='2026-04-22' WHERE finding_id=?", (fid,))
    store.conn.commit()
    remit835(store, trace=F.check_no(250), paid_on="2026-05-20",
             claims=[{"pcn": F.claim_id(2, sub=2), "status": "22", "received": "2026-04-02", "lines": [ln("99213", -150, -90, [("CO", "45", -60)])]}])
    run(store)
    m = dash(store)["money"]
    assert (m["returned_cents"], m["mark_taken_back_items"]) == (9000, 1)
    s = results.scoreboard(store.conn, TODAY)["since"]
    assert s["back_cents"] == s["returned_cents"] == 9000
    assert {f for f, _c in results.list_entries(store.conn, "back:since", TODAY)} == {"F1"}


def test_results_shows_one_lost_to_deadlines_and_one_given_up(store):
    """y-6: the tiles' Lost to deadlines and Given up are the scoreboard's own, since Jan 1, 2026: the same figures as the
    Since line, opening the same lists (an item that closed in March before the first run, a write-off of Dec 20, 2025 that
    is outside the scoreboard), and the self-check's reading is only a cross-check beside them."""
    denial(store, 1, work_state="expired", appeal_deadline="2026-03-05", closes_on="2026-03-12")
    denial(store, 2, written_off_cents=4000, written_off_on="2025-12-20", written_off_when="at_posting", service_date="2025-11-03")
    denial(store, 3, written_off_cents=2500, written_off_on="2026-05-20", written_off_when="at_posting", service_date="2026-02-02")
    run(store, today="2026-06-05")
    results._set_meta(store.conn, "selfcheck:given_up", {"cents": 6500, "n": 2, "ids": [["F2", 4000], ["F3", 2500]]})
    store.conn.commit()
    sb = results.scoreboard(store.conn, TODAY)
    assert (sb["lost_cents"], sb["counts"]["lost"]) == (sb["since"]["lost_cents"], sb["since"]["lost_n"]) == (9000, 1)
    assert (sb["given_up_cents"], sb["counts"]["given_up"]) == (sb["since"]["given_up_cents"], sb["since"]["given_up_n"]) == (2500, 1)
    assert sb["keys"] == {"recovered": "returned:a", "lost": "lost:since", "given_up": "given_up:since"} and sb["given_up_source"] == "results"
    assert sb["given_up_check"]["cents"] == 6500
    assert sb["basis"]["lost"].startswith("Since Jan 1, 2026.") and sb["basis"]["given_up"].startswith("Since Jan 1, 2026.")
    # the weekly email names each figure once: the year's lines, never the registry's beside them
    lines = results.email_lines(store.conn, TODAY)
    assert sum("lost to deadlines" in x.lower() for x in lines) == 1 and sum("given up" in x.lower() for x in lines) == 1


def test_a_week_given_up_from_the_self_check_opens_a_list_that_adds_up_to_it(store):
    """y-8: when the self-check stores the items it counted (with its own week by week stock), each week's Given up is
    still what EMA wrote off in that week, adding up to the list it opens and to the Since line."""
    denial(store, 1, written_off_cents=4000, written_off_on="2026-03-03", written_off_when="at_posting", service_date="2026-02-02")
    results._set_meta(store.conn, "selfcheck:given_up", {"cents": 4000, "n": 1, "ids": [["F1", 4000]],
                                                         "weeks": [{"week": "2026-03-02", "cents": 4000}, {"week": "2026-03-09", "cents": 4000}]})
    store.conn.commit()
    sb = results.scoreboard(store.conn, TODAY)
    w = weeks_of(sb)
    for wk in ("2026-03-02", "2026-03-09"):
        got = results.list_entries(store.conn, f"given_up:week:{wk}", TODAY)
        assert w[wk]["given_up_cents"] == sum(c for _f, c in got), (wk, w[wk]["given_up_cents"], got)
    assert sum(x["given_up_cents"] for x in sb["weeks"]) == sb["since"]["given_up_cents"] == 4000


def test_a_settled_week_nobody_ran_in_freezes_at_the_next_run_and_never_says_still_moving(store):
    """y-9: on the serverless site a run comes only on a press. A quiet week after the first run (nothing dated in it, no
    run in it) says it freezes at the next run once it should have settled, and the next run freezes it."""
    denial(store, 1)
    run(store, today="2026-04-06")
    w = weeks_of(results.scoreboard(store.conn, TODAY))["2026-04-20"]
    assert w.get("settled") and not w.get("frozen") and not w["from_files"], w
    assert not weeks_of(results.scoreboard(store.conn, TODAY))["2026-06-29"].get("settled")
    run(store, today=TODAY)
    w = weeks_of(results.scoreboard(store.conn, TODAY))["2026-04-20"]
    assert w.get("frozen") and not w.get("settled"), w


def test_the_worked_list_shows_each_items_dollars(store):
    """y-10: the Items worked list (and its CSV) shows each item's dollars short, never $0.00 for every item."""
    denial(store, 1, work_days=json.dumps(["2026-03-02"]))
    rows = results.list_rows(store.conn, "worked:since", today=TODAY, per=50)
    assert rows["total"] == 1 and rows["items"][0]["cents"] == 9000, rows["items"][0].get("cents")
    text = results.list_csv(store.conn, "worked:since", today=TODAY)
    assert ",90.00," in text


@pytest.mark.parametrize("kind", ["file", "compact"])
def test_a_follow_up_date_counts_on_the_day_it_was_set_not_on_every_ar_pull(tmp_path, monkeypatch, kind):
    """y-3: a follow-up date already on the first A/R of all (its own day unknown) adds no day through a second pull with
    nothing changed; the date changed on the third pull counts that pull's day once, and a fourth pull with nothing new
    adds nothing. Worked stays the least that was done, never one day per pull."""
    from remitwatch import ema_ledger as el
    from remitwatch.store import Store
    from tests import test_ema_wiring as W
    monkeypatch.setenv("REMITWATCH_EMA_STRICT", "1")
    if kind == "file":
        s = W._new_store(str(tmp_path / "store.sqlite"))
    else:
        monkeypatch.setenv("REMITWATCH_MODE", "serverless")
        monkeypatch.setenv("REMITWATCH_EMA_REPORTS", "all")
        s = Store(":memory:", compact=True)
        W.er.ensure_schema(s.conn)
        s.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('ema:key_salt', ?)", (W.SALT_HEX,))
        s.conn.commit()
    lg = el.Ledger.open(str(tmp_path / "ema_ledger.sqlite"))

    def ar(on, follow):
        return [F.ar_row(claim=F.claim_id(1), link=F.link_no(1), status="Denied", denial=150, current=150, aging=on, svc=W.SVC,
                         follow=follow)]

    def pull(n, on, follow, today):
        W.load(s, lg, tmp_path, [W.charge(F.link_no(90 + n), cpt="99212", patient=3, svc=D(2026, 3, 20 + n), posted=on,
                                          status="Payment Pending")], ar(on, follow))
        W.run(s, today=today)
        f = W.one(s, "signal = 'DENIED_AUTH'")
        return json.loads(f["work_days"] or "[]")
    try:
        W.remit(s, trace=F.check_no(1), paid_on="2026-03-28",
                claims=[{"pcn": F.claim_id(1), "lines": [(W.S, "99213", 150, 0, [("CO", "197", 150)])]}])
        W.load(s, lg, tmp_path, [W.charge(F.link_no(1)), W.pay(F.link_no(1), F.check_no(1), 0)], ar(D(2026, 4, 28), D(2026, 5, 30)))
        W.run(s, today="2026-05-03")
        assert json.loads(W.one(s, "signal = 'DENIED_AUTH'")["work_days"] or "[]") == []
        assert pull(1, D(2026, 5, 12), D(2026, 5, 30), "2026-05-15") == []
        assert pull(2, D(2026, 5, 26), D(2026, 6, 15), "2026-05-28") == ["2026-05-26"]
        assert pull(3, D(2026, 6, 9), D(2026, 6, 15), "2026-06-10") == ["2026-05-26"]
        w = weeks_of(results.scoreboard(s.conn, "2026-06-10"))
        assert [k for k, v in w.items() if v["worked_n"]] == ["2026-05-25"]
    finally:
        lg.close()
        s.close()
