"""
A loss is never dated in a week still to come. The rules can call an item expired before its own last day: the claim was
rebilled to another payer, that payer answered, and its window to dispute the answer closed (states C60), while the first
payer's own date is still ahead. The scoreboard dated such a loss by the item's own last day, so a week that had not
happened yet showed money lost (found on a private copy of the real store on 29 Nov 2026: one item, its own last day 8
days ahead). A loss is now dated once, by the run that first sees the item closed: the item's last day when that day has
passed, else that run's day, or, for an item already closed when RemitWatch first flagged it, the day of that first flag
(results._closing_day). The day never moves afterwards (tests/test_needs_lost_ahead_money.py and
tests/test_needs_lost_ahead_readers.py hold the reviewers' cases).

Every patient, claim, check, payer and amount is invented (the builders of tests/test_results.py and tests/test_states.py).
"""
from __future__ import annotations

from remitwatch import results
from tests.test_results import _env, dash, denial, run  # noqa: F401  (_env: the practice in US Eastern time)
from tests.test_scoreboard_year import store, weeks_of  # noqa: F401  (store: the file store and the compact image)

TODAY = "2026-06-30"            # a Tuesday: this week is the week of Monday Jun 29
THIS_WEEK = "2026-06-29"


def lost_rows_ahead(sb: dict) -> dict:
    return {w["week"]: w["lost_cents"] for w in sb["weeks"] if w["week"] > THIS_WEEK and w.get("lost_cents")}


def test_an_item_the_rules_expired_before_its_own_last_day_is_lost_the_day_it_was_first_flagged(store):
    """Never seen in Work now by a run (it was expired when RemitWatch first flagged it on Monday May 4): lost that week,
    never in the week of its own last day (Jul 20, three weeks ahead)."""
    denial(store, 1, flagged="2026-05-04", work_state="expired", appeal_deadline="2026-07-20", closes_on="2026-07-20")
    run(store, today=TODAY)
    sb = results.scoreboard(store.conn, TODAY)
    assert lost_rows_ahead(sb) == {}
    assert weeks_of(sb)["2026-05-04"]["lost_cents"] == 9000
    assert (sb["since"]["lost_cents"], sb["since"]["lost_n"]) == (9000, 1)
    assert results.list_entries(store.conn, "lost:since", TODAY) == [["F1", 9000]]
    assert results.list_entries(store.conn, "lost:week:2026-05-04", TODAY) == [["F1", 9000]]


def test_a_run_that_sees_it_leave_work_now_before_its_own_last_day_dates_the_loss_that_day(store):
    """Seen in Work now on Jun 10, expired by the rules on Wednesday Jun 17 with its own last day Jul 20: the registry
    records the loss on Jun 17 (the week of Jun 15), and every figure that reads the registry dates it there."""
    denial(store, 1, flagged="2026-05-04", appeal_deadline="2026-07-20", closes_on="2026-07-20")
    run(store, today="2026-06-10")
    store.conn.execute("UPDATE findings SET work_state='expired' WHERE finding_id='F1'")
    store.conn.commit()
    run(store, today="2026-06-17")
    row = store.conn.execute("SELECT expired_on, lost_on, lost_cents FROM results_items WHERE finding_id='F1'").fetchone()
    assert tuple(row) == ("2026-06-17", "2026-06-17", 9000)
    run(store, today=TODAY)
    assert [w["week"] for w in dash(store)["lost"]["weeks"]] == ["2026-06-15"]
    sb = results.scoreboard(store.conn, TODAY)
    assert lost_rows_ahead(sb) == {}
    assert weeks_of(sb)["2026-06-15"]["lost_cents"] == 9000
    assert (sb["since"]["lost_cents"], sb["since"]["lost_n"]) == (9000, 1)


def test_a_loss_an_older_build_stored_ahead_is_read_on_the_day_the_run_saw_it(store):
    """A registry row written before this rule, with the item's own later last day as its loss day: read on the day the
    run saw the item expire, so no week still to come shows it, on any figure."""
    denial(store, 1, flagged="2026-05-04", appeal_deadline="2026-07-20", closes_on="2026-07-20")
    run(store, today="2026-06-10")
    store.conn.execute("UPDATE findings SET work_state='expired' WHERE finding_id='F1'")
    store.conn.commit()
    run(store, today="2026-06-17")
    store.conn.execute("UPDATE results_items SET lost_on='2026-07-20' WHERE finding_id='F1'")
    store.conn.commit()
    run(store, today=TODAY)
    assert [w["week"] for w in dash(store)["lost"]["weeks"]] == ["2026-06-15"]
    sb = results.scoreboard(store.conn, TODAY)
    assert lost_rows_ahead(sb) == {}
    assert weeks_of(sb)["2026-06-15"]["lost_cents"] == 9000


def test_an_item_whose_own_last_day_passed_keeps_that_day(store):
    """The usual case is unchanged: an expired item whose last window closed on Jun 3 is lost that week, whether a run saw
    it in Work now or not. F1 waits on the payer at the run of May 20 (its window still open) and F2 is in Work now; both
    expire once Jun 3 has passed. (As 9ab2ebc wrote it, F1 was already expired at the run of May 20, its window still
    open: that is an item the rules closed early, whose loss is dated once, by its first flag, and never moves when its own
    day passes: tests/test_needs_lost_ahead_money.py rv2 and tests/test_needs_lost_ahead_readers.py rv1.)"""
    denial(store, 1, flagged="2026-05-04", work_state="waiting", appeal_deadline="2026-06-01", closes_on="2026-06-03")
    denial(store, 2, flagged="2026-05-04", appeal_deadline="2026-06-01", closes_on="2026-06-03")
    run(store, today="2026-05-20")
    store.conn.execute("UPDATE findings SET work_state='expired' WHERE finding_id IN ('F1', 'F2')")
    store.conn.commit()
    run(store, today="2026-06-17")
    assert store.conn.execute("SELECT lost_on FROM results_items WHERE finding_id='F2'").fetchone()[0] == "2026-06-03"
    sb = results.scoreboard(store.conn, TODAY)
    assert weeks_of(sb)["2026-06-01"]["lost_cents"] == 18000
    assert lost_rows_ahead(sb) == {}
