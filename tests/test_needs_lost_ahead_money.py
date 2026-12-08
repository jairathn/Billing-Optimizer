"""
Review of 9ab2ebc (a loss is never dated in a week still to come), lens: money and weeks. Each test shows one way the fix
counts a loss twice, drops one, or moves it between weeks from one read to the next. In each, the first assertion that
fails on 9ab2ebc passes on its parent 787cae3 unless the test says otherwise.

Every patient, claim, payer and amount is invented (the builders of tests/test_results.py, tests/test_states.py and
tests/test_scoreboard_year.py; their store fixture runs each test on the file store and the compact in-memory image).
"""
from __future__ import annotations

import pytest

from remitwatch import results
from tests.test_results import _env, dash, denial, run  # noqa: F401  (_env: the practice in US Eastern time)
from tests.test_scoreboard_year import store, weeks_of  # noqa: F401  (store: the file store and the compact image)
from tests.test_states import event

TODAY = "2026-06-30"            # a Tuesday: this week is the week of Monday Jun 29


def lost_of(s, today=TODAY) -> dict:
    return {f: c for f, c in results.list_entries(s.conn, "lost:since", today)}


def lost_weeks(sb: dict) -> dict:
    """Each week row's lost dollars as the page shows them (a frozen week: what it froze)."""
    return {w["week"]: w["lost_cents"] for w in sb["weeks"] if w.get("lost_cents")}


def weeks_listing(s, fid: str, sb: dict, today: str) -> list:
    """The week rows whose list (lost:week:<monday>, what the row opens) names this item."""
    return sorted(w["week"] for w in sb["weeks"]
                  if fid in {f for f, _c in results.list_entries(s.conn, f"lost:week:{w['week']}", today)})


def old_build(m) -> None:
    """The rules of the build before 9ab2ebc: a loss dated by the item's own last day, read as stored."""
    m.setattr(results, "_lost_day", lambda f, t: results._deadline_of(f) or t, raising=False)
    m.setattr(results, "_registry_lost_on", lambda r: r.get("lost_on") or r.get("expired_on"), raising=False)


# ------------------------------------------------------------------------------------------------ rv-money-1
@pytest.mark.parametrize("first_seen", ["2025-11-03T08:00:00+00:00",      # flagged in November 2025
                                        "2026-01-01T03:30:00+00:00"],     # Dec 31, 2025 at 10:30 PM Eastern, UTC's Jan 1
                         ids=["nov_2025", "utc_new_years_eve"])
def test_rv1_an_item_first_flagged_before_jan_1_and_closed_early_keeps_one_since_total_between_reads(store, first_seen):
    """First flagged before the scoreboard starts (on the practice's calendar); the rules closed it early (C60) and the run
    of Jun 30 sees it closed, its own last day (Jul 20) three weeks ahead. Nothing changes in the store after that run.
    The fix dates it by its first flag, a day before Jan 1, 2026 that counts in no week, but only while Jul 20 is ahead:
    the Since line and the tile say $0 on Jun 30 and $90 on Jul 21. 'Totals do not change' (the commit) does not hold; one
    of the two readings is wrong. The parent says $90 on both days (in the week of Jul 20, ahead)."""
    denial(store, 1, work_state="expired", appeal_deadline="2026-07-20", closes_on="2026-07-20")
    store.conn.execute("UPDATE findings SET first_seen=? WHERE finding_id='F1'", (first_seen,))
    store.conn.commit()
    run(store, today=TODAY)
    now, later = results.scoreboard(store.conn, TODAY), results.scoreboard(store.conn, "2026-07-21")
    assert (now["since"]["lost_cents"], now["lost_cents"]) == (later["since"]["lost_cents"], later["lost_cents"]), \
        ("the Since line moves between two reads", now["since"]["lost_cents"], later["since"]["lost_cents"])
    assert {w: c for w, c in lost_weeks(now).items() if w > "2026-06-29"} == {}          # (fails on the parent: ahead)


# ------------------------------------------------------------------------------------------------ rv-money-2
def test_rv2_a_loss_frozen_in_the_week_of_its_first_flag_is_counted_again_once_its_own_last_day_passes(store):
    """Flagged Jun 1 and already closed early when the first run (Jun 3) saw it; own last day Jul 20. The run of Jun 22
    freezes the week of Jun 1 with its $90 lost (the fix dates it by its first flag while Jul 20 is ahead). Once Jul 20
    has passed the same reading dates it Jul 20, and the run of Aug 10 freezes the week of Jul 20 with it too: two frozen
    weeks hold one $90, the week rows add up to $180 against a Since line of $90, two weeks' lists name the one item."""
    denial(store, 1, flagged="2026-06-01", work_state="expired", appeal_deadline="2026-07-20", closes_on="2026-07-20")
    run(store, today="2026-06-03")          # the first run: the item was already closed early
    run(store, today="2026-06-22")          # the week of Jun 1 ended Jun 7 and settled 14 days later: frozen
    run(store, today="2026-07-27")
    day = "2026-08-10"
    run(store, today=day)                   # the week of Jul 20 ended Jul 26 and settled: frozen
    sb = results.scoreboard(store.conn, day)
    frozen = {s["week"]: s["lists"]["year"]["lost"] for s in results.snapshots(store.conn, lists=True)
              if s.get("final") and (s.get("lists") or {}).get("year", {}).get("lost")}
    assert sb["since"]["lost_cents"] == 9000
    assert len(weeks_listing(store, "F1", sb, day)) == 1, ("one loss, listed in two weeks", weeks_listing(store, "F1", sb, day))
    assert len(frozen) == 1, ("one loss frozen in two weeks", frozen)
    assert sum(lost_weeks(sb).values()) == sb["since"]["lost_cents"], lost_weeks(sb)


def test_rv2b_an_item_whose_own_last_day_is_today_stays_in_one_week_from_one_day_to_the_next(store):
    """Flagged Jun 1, already closed early when the run of Jun 17 saw it; its own last day is Jun 30, today. The fix's
    second path compares the own last day with the reading's day (>=): on Jun 30 the loss is in the week of Jun 1 (its
    first flag), on Jul 1 in the week of Jun 29 (its own last day), with nothing new in the store. _lost_day (the
    registry's rule) uses < and would date the same item Jun 30 at a run that day. The parent says the week of Jun 29 on
    both days."""
    denial(store, 1, flagged="2026-06-01", work_state="expired", appeal_deadline="2026-06-30", closes_on="2026-06-30")
    run(store, today="2026-06-17")
    a = lost_weeks(results.scoreboard(store.conn, TODAY))
    b = lost_weeks(results.scoreboard(store.conn, "2026-07-01"))
    assert a == b, (a, b)


# ------------------------------------------------------------------------------------------------ rv-money-3
def test_rv3_an_item_seen_waiting_then_closed_early_is_never_put_in_a_week_frozen_without_it(store):
    """Flagged May 4 and Waiting at the runs of May 6 and May 25 (the week of May 4 froze then with nothing lost); the
    rules close it early before the run of Jun 17 (C60 is a Waiting item's rule: states._follow). YEAR_BASIS says such an
    item "counts in the week RemitWatch first saw it closed", the week of Jun 15. The fix puts it in the week of May 4, a
    week RemitWatch saw it open in and froze without it: no week row shows it (only a 'now' note beside the frozen week),
    and the rows add up to $0 against a Since line of $90."""
    denial(store, 1, flagged="2026-05-04", work_state="waiting", appeal_deadline="2026-07-20", closes_on="2026-07-20")
    run(store, today="2026-05-06")
    run(store, today="2026-05-25")
    assert {s["week"]: s for s in results.snapshots(store.conn)}["2026-05-04"]["year"]["lost_cents"] == 0
    store.conn.execute("UPDATE findings SET work_state='expired' WHERE finding_id='F1'")
    store.conn.commit()
    run(store, today="2026-06-17")
    sb = results.scoreboard(store.conn, "2026-06-17")
    assert sb["since"]["lost_cents"] == 9000
    assert sum(lost_weeks(sb).values()) == sb["since"]["lost_cents"], (lost_weeks(sb), weeks_of(sb)["2026-05-04"].get("now"))
    # the week RemitWatch first saw it closed (fails on the parent too: it dates it Jul 20, ahead)
    assert results.list_entries(store.conn, "lost:week_now:2026-06-15", "2026-06-17") == [["F1", 9000]]


def test_rv3b_a_row_an_older_build_stored_ahead_is_never_put_in_a_week_frozen_without_it(store, monkeypatch):
    """The registry's side of rv3. The build before the fix recorded F1's loss (expired May 13 while in Work now) on its own
    last day, Jul 20, and froze the week of May 11 without it on Jun 1. After the fix _registry_lost_on reads it on
    May 13: a week already frozen without it. No week row shows the $90 (only a 'now' note) and the rows add up to $0
    against a Since line of $90; the parent showed it in the week of Jul 20."""
    denial(store, 1, flagged="2026-05-04", appeal_deadline="2026-07-20", closes_on="2026-07-20")
    with monkeypatch.context() as m:
        old_build(m)
        run(store, today="2026-05-06")
        store.conn.execute("UPDATE findings SET work_state='expired' WHERE finding_id='F1'")
        store.conn.commit()
        run(store, today="2026-05-13")
        run(store, today="2026-06-01")      # the week of May 11 settles and freezes (the loss is in the week of Jul 20)
    assert tuple(store.conn.execute("SELECT expired_on, lost_on FROM results_items").fetchone()) == ("2026-05-13", "2026-07-20")
    run(store, today="2026-06-17")          # the first run of the fixed build
    sb = results.scoreboard(store.conn, "2026-06-17")
    assert sb["since"]["lost_cents"] == 9000
    assert sum(lost_weeks(sb).values()) == sb["since"]["lost_cents"], (lost_weeks(sb), weeks_of(sb)["2026-05-11"].get("now"))


# ------------------------------------------------------------------------------------------------ rv-money-4
def test_rv4_an_item_that_came_back_to_work_now_and_then_closed_at_its_own_last_day_is_lost_that_week(store):
    """In Work now on Jun 10; the rules close it early on Jun 17 (the registry records the loss, dated Jun 17 by
    _lost_day); a new answer brings it back to Work now on Jun 24 (it was not lost: it is at risk in the 14 days before
    Jul 20); nobody works it and its own last day, Jul 20, passes. Its last window closed on Jul 20: the week of Jul 20.
    The fix keeps it in the week of Jun 15, before it came back; the parent dated it Jul 20."""
    denial(store, 1, flagged="2026-05-04", appeal_deadline="2026-07-20", closes_on="2026-07-20")
    run(store, today="2026-06-10")
    store.conn.execute("UPDATE findings SET work_state='expired' WHERE finding_id='F1'")
    store.conn.commit()
    run(store, today="2026-06-17")
    store.conn.execute("UPDATE findings SET work_state='work_now' WHERE finding_id='F1'")
    store.conn.commit()
    run(store, today="2026-06-24")
    assert results.live_figures(store.conn, "2026-07-10")["at_risk"]["cents"] == 9000      # at risk, back in Work now
    store.conn.execute("UPDATE findings SET work_state='expired' WHERE finding_id='F1'")
    store.conn.commit()
    day = "2026-07-27"
    run(store, today=day)
    sb = results.scoreboard(store.conn, day)
    assert sb["since"]["lost_cents"] == 9000
    assert lost_weeks(sb) == {"2026-07-20": 9000}, lost_weeks(sb)
    assert [w["week"] for w in dash(store)["lost"]["weeks"]] == ["2026-07-20"]


# ------------------------------------------------------------------------------------------------ rv-money-5
def test_rv5_a_let_go_after_the_rules_closed_it_early_keeps_the_loss_whichever_run_saw_it(store):
    """Both closed early by the rules with their own last day (Jul 20) ahead: F1 seen in Work now first (the registry's
    loss), F2 already closed when first seen (the second path: the fix puts it in the week of its first flag, May 4,
    which freezes with it on May 25). A person lets both go on Jun 24, after the rules closed them ("a decision made after
    the window closed does not take the loss back"). F1 stays lost; F2 leaves the live column while the frozen week keeps
    it: the week rows add up to $180 against a Since line of $90 (the parent's rows and Since line agree). F2 leaving the
    column at all is older than the fix (the parent drops it too: the let go is judged against its own last day)."""
    denial(store, 1, flagged="2026-05-04", appeal_deadline="2026-07-20", closes_on="2026-07-20")
    denial(store, 2, flagged="2026-05-04", work_state="expired", appeal_deadline="2026-07-20", closes_on="2026-07-20")
    run(store, today="2026-05-06")          # the first run: F2 already closed early
    run(store, today="2026-05-25")          # the week of May 4 settles and freezes
    store.conn.execute("UPDATE findings SET work_state='expired' WHERE finding_id='F1'")
    store.conn.commit()
    run(store, today="2026-06-17")
    assert lost_of(store, "2026-06-17") == {"F1": 9000, "F2": 9000}
    for fid in ("F1", "F2"):
        store.conn.execute("UPDATE findings SET status='dismissed', work_state='accepted' WHERE finding_id=?", (fid,))
        event(store, fid, "manual", at="2026-06-24T15:00:00+00:00", frm="open", to="dismissed", actor="Biller One", note="Gone")
    run(store, today=TODAY)
    sb = results.scoreboard(store.conn, TODAY)
    assert sum(lost_weeks(sb).values()) == sb["since"]["lost_cents"], (lost_weeks(sb), sb["since"]["lost_cents"])
    assert lost_of(store) == {"F1": 9000, "F2": 9000}         # (fails on the parent too)


# ------------------------------------------------------------------------------------------------ rv-money-6
def test_rv6_an_item_with_no_first_flag_day_never_moves_from_week_to_week_between_reads(store):
    """Closed early with its own last day ahead and no first_seen (the fix's fallback is the reading's own day): each
    week's reading puts the same $90 in that week, so 'This week' shows it lost every week until Jul 20. The parent kept it
    in one week (Jul 20)."""
    denial(store, 1, flagged="2026-05-04", work_state="expired", appeal_deadline="2026-07-20", closes_on="2026-07-20")
    store.conn.execute("UPDATE findings SET first_seen=NULL WHERE finding_id='F1'")
    store.conn.commit()
    run(store, today="2026-06-17")
    a = lost_weeks(results.scoreboard(store.conn, "2026-06-17"))
    b = lost_weeks(results.scoreboard(store.conn, "2026-06-24"))
    c = lost_weeks(results.scoreboard(store.conn, TODAY))
    assert a == b == c, (a, b, c)


# ------------------------------------------------------------------------------------------------ rv-money-7
def test_rv7_figures_the_build_before_the_fix_stored_never_show_a_loss_ahead(store, monkeypatch):
    """The last run was the build before the fix (the serverless site keeps its figures until someone presses Run the
    analysis now; a server until its next working out). Its registry loss (Jun 17, in Work now before) was stored in the
    week of Jul 20. The fixed build reads those figures as they are: a week still to come shows money lost on every page
    until the next run, though _registry_lost_on exists to read such a row on the day the run saw it."""
    denial(store, 1, flagged="2026-05-04", appeal_deadline="2026-07-20", closes_on="2026-07-20")
    with monkeypatch.context() as m:
        old_build(m)
        run(store, today="2026-06-10")
        store.conn.execute("UPDATE findings SET work_state='expired' WHERE finding_id='F1'")
        store.conn.commit()
        run(store, today="2026-06-17")
    sb = results.scoreboard(store.conn, TODAY)
    assert sb["since"]["lost_cents"] == 9000
    assert {w: c for w, c in lost_weeks(sb).items() if w > "2026-06-29"} == {}, lost_weeks(sb)
    assert results.list_entries(store.conn, "lost:week:2026-07-20", TODAY) == []
