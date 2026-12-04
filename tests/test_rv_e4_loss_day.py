"""One day for a loss, recorded once, and an item back in Work now is no longer lost (the release brief of 4 Dec 2026: E-4
and the lost-ahead follow-ups of 9ab2ebc). Each test holds one rule of results.update_registry, year_figures or the
figures every page reads that no earlier test held: break the rule and its test fails.

Every patient, claim, payer, person and amount is invented (the builders of tests/test_results.py and tests/test_states.py).
The store fixture of tests/test_scoreboard_year.py runs each test on the server's file store and on the compact in-memory
image a serverless run holds.
"""
from __future__ import annotations

import json

import pytest

from remitwatch import results
from tests.test_needs_lost_ahead_money import lost_weeks, weeks_listing
from tests.test_results import _env, denial, run  # noqa: F401  (_env: the practice in US Eastern time)
from tests.test_scoreboard_year import store, weeks_of  # noqa: F401  (store: the file store and the compact image)
from tests.test_states import event

TODAY = "2026-06-30"            # a Tuesday: this week is the week of Monday Jun 29


def _set(s, fid: str, **cols) -> None:
    s.conn.execute(f"UPDATE findings SET {', '.join(f'{k}=?' for k in cols)} WHERE finding_id=?", (*cols.values(), fid))
    s.conn.commit()


def _since(s, day: str) -> dict:
    return {f: c for f, c in results.list_entries(s.conn, "lost:since", day)}


def _registry(s, fid: str) -> dict:
    return results.load_registry(s.conn)[fid]


def _frozen_weeks(s) -> set:
    return {x["week"] for x in results.snapshots(s.conn) if x.get("final")}


# ------------------------------------------------------------------------------------- the day, given once
def test_a_loss_found_after_its_week_froze_counts_in_the_week_of_the_run_that_found_it(store):
    """F1 is first flagged on Jun 22, already closed: its last window closed on May 13, in a week the run of Jun 1 froze
    without it. A frozen week never changes, so the loss counts in the week of the run that found it: the week rows add up
    to the Since line, and that week's list names it. F3 was lost on its own last day (May 20), in a week not yet frozen:
    the figures carry no day for it, since Today and the Work list read the days other than an item's own (closed_days)
    on every page."""
    denial(store, 3, appeal_deadline="2026-05-20", closes_on="2026-05-20")
    run(store, today="2026-05-06")                  # the first run: F3 in Work now
    _set(store, "F3", work_state="expired")
    run(store, today="2026-06-01")                  # F3 lost on May 20; the weeks of May 4 and May 11 settle and freeze
    assert "2026-05-11" in _frozen_weeks(store)
    denial(store, 1, flagged="2026-06-22", work_state="expired", appeal_deadline="2026-05-13", closes_on="2026-05-13")
    day = "2026-06-22"                              # a Monday
    run(store, today=day)
    sb = results.scoreboard(store.conn, day)
    assert _since(store, day) == {"F1": 9000, "F3": 9000}
    assert sum(lost_weeks(sb).values()) == sb["since"]["lost_cents"] == 18000, (lost_weeks(sb), sb["since"]["lost_cents"])
    assert results.list_entries(store.conn, f"lost:week_now:{day}", day) == [["F1", 9000]]
    assert weeks_listing(store, "F1", sb, day) == [day]
    assert results.closed_days(store.conn) == {"F1": day}


def test_a_loss_a_frozen_week_already_holds_keeps_that_week_when_this_build_first_records_its_day(store):
    """F1 waited on the payer until its window closed on May 13. The build before this one counted it lost on that day, in
    the week of May 11, and froze that week with it on Jun 1, with no day of its own on the registry row (flag_info had no
    'closed_on' then). This build's first run records the day in the week that holds it (a loss is never moved out of a
    frozen week), never in a second week: the rows add up to the Since line and one week names it."""
    denial(store, 1, flagged="2026-05-04", work_state="waiting", appeal_deadline="2026-05-13", closes_on="2026-05-13")
    run(store, today="2026-05-06")
    _set(store, "F1", work_state="expired")
    run(store, today="2026-05-20")
    run(store, today="2026-06-01")                  # the week of May 11 freezes with F1's $90
    assert weeks_of(results.scoreboard(store.conn, "2026-06-01"))["2026-05-11"]["lost_cents"] == 9000
    # the registry row as the build before kept it: no day of its own
    info = json.loads(store.conn.execute("SELECT flag_info FROM results_items WHERE finding_id='F1'").fetchone()[0])
    assert info.pop("closed_on") == "2026-05-13"
    store.conn.execute("UPDATE results_items SET flag_info=? WHERE finding_id='F1'", (json.dumps(info),))
    store.conn.commit()
    day = "2026-06-17"
    run(store, today=day)
    sb = results.scoreboard(store.conn, day)
    assert sb["since"]["lost_cents"] == 9000
    assert sum(lost_weeks(sb).values()) == 9000, lost_weeks(sb)
    assert weeks_listing(store, "F1", sb, day) == ["2026-05-11"]


# ---------------------------------------------------------------- back in Work now, then closed again (E-4)
def test_a_loss_recorded_while_waiting_keeps_its_day_when_the_item_comes_back_and_closes_again(store):
    """F1 waited on the other payer; the rules closed it early on May 13 (its own last day, Jul 20, still ahead): lost that
    day, in the week of May 11, which froze with it on Jun 1. A new answer brings it back to Work now on Jun 3 (no longer
    lost; the frozen week keeps it), and it closes again unworked on Jun 10. Its loss keeps the day recorded first: a
    recorded loss day never moves, and Today and the Work list date the closing on it."""
    denial(store, 1, flagged="2026-05-04", work_state="waiting", appeal_deadline="2026-07-20", closes_on="2026-07-20")
    run(store, today="2026-05-06")
    _set(store, "F1", work_state="expired")
    run(store, today="2026-05-13")
    run(store, today="2026-06-01")                  # the week of May 11 freezes with F1's $90
    _set(store, "F1", work_state="work_now")
    run(store, today="2026-06-03")
    assert "F1" not in _since(store, "2026-06-03")
    _set(store, "F1", work_state="expired")
    day = "2026-06-10"
    run(store, today=day)
    reg = _registry(store, "F1")
    assert (reg["lost_on"], reg["lost_cents"]) == ("2026-05-13", 9000), (reg["lost_on"], reg["lost_cents"])
    assert results.closed_days(store.conn) == {"F1": "2026-05-13"}
    sb = results.scoreboard(store.conn, day)
    assert sb["since"]["lost_cents"] == sum(lost_weeks(sb).values()) == 9000, (sb["since"]["lost_cents"], lost_weeks(sb))
    assert weeks_listing(store, "F1", sb, day) == ["2026-05-11"]


def _back_in_work_now(s, whole_claim: bool = False) -> None:
    """F1 expired unworked in Work now on May 13 (the registry's loss, in the week of May 11, frozen with it on Jun 1); on
    Jun 3 the rules find a window still open and put it back in Work now, its last day now Jun 12. whole_claim: an item of
    a whole claim, with no line of its own."""
    denial(s, 1, flagged="2026-05-04", appeal_deadline="2026-05-13", closes_on="2026-05-13")
    if whole_claim:
        _set(s, "F1", line_key=None)
    run(s, today="2026-05-06")
    _set(s, "F1", work_state="expired")
    run(s, today="2026-05-13")
    run(s, today="2026-06-01")
    assert "2026-05-11" in _frozen_weeks(s)
    _set(s, "F1", work_state="work_now", appeal_deadline="2026-06-12", closes_on="2026-06-12")
    run(s, today="2026-06-03")


def test_an_item_back_in_work_now_while_its_frozen_week_keeps_the_loss_counts_again_on_its_day_once_it_closes(store):
    """Back in Work now, F1 is no longer lost: the Since line leaves it out (the frozen week keeps its $90) and it is never
    lost and at risk at once. Nobody works it and Jun 12 passes: it is lost again, on the day recorded first (May 13), in
    the week that holds it, counted once."""
    _back_in_work_now(store)
    back = "2026-06-03"
    at_risk = {f for f, _c in results.list_entries(store.conn, "at_risk", back)}
    assert "F1" in at_risk and "F1" not in _since(store, back), (_since(store, back), at_risk)
    sb = results.scoreboard(store.conn, back)
    assert (sb["since"]["lost_cents"], weeks_of(sb)["2026-05-11"]["lost_cents"]) == (0, 9000)
    _set(store, "F1", work_state="expired")
    day = "2026-06-15"
    run(store, today=day)
    reg = _registry(store, "F1")
    assert (reg["lost_on"], reg["expired_on"]) == ("2026-05-13", "2026-05-13"), (reg["lost_on"], reg["expired_on"])
    assert _since(store, day) == {"F1": 9000}
    sb = results.scoreboard(store.conn, day)
    assert sb["since"]["lost_cents"] == sum(lost_weeks(sb).values()) == 9000, (sb["since"]["lost_cents"], lost_weeks(sb))
    assert weeks_listing(store, "F1", sb, day) == ["2026-05-11"]


@pytest.mark.parametrize("whole_claim", [False, True], ids=["line", "whole_claim"])
def test_a_late_decision_on_an_item_back_in_work_now_never_puts_its_loss_in_a_second_week(store, whole_claim):
    """Back in Work now while the frozen week of May 11 keeps its loss, F1 is let go on Jun 15, after its new last day
    (Jun 12) passed, with no run in between that saw it close. The frozen week still holds its $90 and no second week
    counts it: one loss is never in two weeks, for an item of one line or of a whole claim (no line of its own to tell it
    by). Whether the Since line counts it again after a decision made that late is not settled here (the owner's rule for
    it is open); this test holds only that no week counts it twice."""
    _back_in_work_now(store, whole_claim)
    _set(store, "F1", status="dismissed", work_state="accepted")
    event(store, "F1", "manual", at="2026-06-15T15:00:00+00:00", frm="open", to="dismissed", actor="Biller One", note="Too late")
    day = "2026-06-17"
    run(store, today=day)
    sb = results.scoreboard(store.conn, day)
    assert weeks_listing(store, "F1", sb, day) == ["2026-05-11"], weeks_listing(store, "F1", sb, day)
    assert lost_weeks(sb) == {"2026-05-11": 9000}, lost_weeks(sb)
    assert sb["since"]["lost_cents"] <= 9000


def test_an_item_back_to_waiting_with_nobodys_decision_is_lost_again_only_when_its_window_closes(store):
    """The rules closed F1 early on May 13 while it waited on the other payer (its own last day Jul 20); on May 20 a new
    answer puts it back to Waiting, with nobody's decision: no longer lost, before the week of May 11 froze (Jun 1,
    without it). Its window closes on Jul 20 unworked: it is lost in the week of Jul 20, never in the week it left."""
    denial(store, 1, flagged="2026-05-04", work_state="waiting", appeal_deadline="2026-07-20", closes_on="2026-07-20")
    run(store, today="2026-05-06")
    _set(store, "F1", work_state="expired")
    run(store, today="2026-05-13")
    assert _since(store, "2026-05-13") == {"F1": 9000}
    _set(store, "F1", work_state="waiting")
    run(store, today="2026-05-20")
    assert _since(store, "2026-05-20") == {}
    run(store, today="2026-06-01")                  # the week of May 11 freezes, nothing lost in it
    _set(store, "F1", work_state="expired")
    day = "2026-07-22"
    run(store, today=day)
    sb = results.scoreboard(store.conn, day)
    assert lost_weeks(sb) == {"2026-07-20": 9000}, lost_weeks(sb)
    assert sb["since"]["lost_cents"] == 9000


# ------------------------------------------------------------- figures an older build stored, read as they are
def test_figures_stored_without_closing_days_never_show_a_loss_in_a_week_still_to_come(store):
    """F1 was already closed when first flagged (Jun 1), its own last day Jul 20 ahead. The figures a build before this
    one stored carry no closing days (year_parts 'closed_days'), and no run has worked them out again: every page reads
    them as they are. The loss is dated no later than the day of the run that stored them, never in a week still to come."""
    denial(store, 1, flagged="2026-06-01", work_state="expired", appeal_deadline="2026-07-20", closes_on="2026-07-20")
    run(store, today="2026-06-03")
    d = results._meta(store.conn, results.DASH_KEY, None)
    assert d["year_parts"].pop("closed_days") == {"F1": "2026-06-01"}
    results._set_meta(store.conn, results.DASH_KEY, d)
    store.conn.commit()
    sb = results.scoreboard(store.conn, TODAY)
    assert sb["since"]["lost_cents"] == 9000
    assert {w: c for w, c in lost_weeks(sb).items() if w > "2026-06-29"} == {}, lost_weeks(sb)


# ----------------------------------------------------------------------- given up, for good once closed
def test_a_write_off_on_an_item_the_rules_closed_early_is_given_up_for_good(store):
    """EMA wrote off $60 of F1 at posting; the rules closed it early (its own last day Jul 20 still ahead). The $60 can no
    longer be appealed: it is given up for good, never 'still inside a window', and the two parts add up to the whole."""
    denial(store, 1, flagged="2026-05-04", work_state="expired", appeal_deadline="2026-07-20", closes_on="2026-07-20",
           written_off_cents=6000, written_off_on="2026-03-03", written_off_when="at_posting", service_date="2026-02-02")
    run(store, today=TODAY)
    live = results.live_figures(store.conn, TODAY)
    parts = (live["given_up_recoverable"]["cents"], live["given_up_past"]["cents"])
    assert parts == (0, 6000) and sum(parts) == live["given_up"]["cents"], (parts, live["given_up"])
    assert results.list_entries(store.conn, "given_up:past", TODAY) == [["F1", 6000]]


# ------------------------------------------------------------------------------------- the version marker
def test_figures_the_build_before_stored_are_worked_out_again(store, monkeypatch):
    """This build dates each loss on one day, recorded once (results.VERSION 5). Figures the build before stored
    (VERSION 4) dated some losses on another day: the first read after the deploy works them out again."""
    denial(store, 1)
    with monkeypatch.context() as m:
        m.setattr(results, "VERSION", "4")
        run(store, today=TODAY)
        assert not results.needs_compute(store.conn)
    assert results.needs_compute(store.conn)
    run(store, today=TODAY)
    assert not results.needs_compute(store.conn)
