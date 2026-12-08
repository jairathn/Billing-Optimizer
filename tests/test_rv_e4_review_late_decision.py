"""Review rvE4-2: a loss decided late was dated in a week that froze without it.

year_figures' second path counts an item a person decided only after its last window closed (let go, marked Lost, Sent)
as lost on the day its window closed: flag_info 'closed_on' when a run recorded one, else the item's own last day. A run
records 'closed_on' only for an item it sees Expired. An item no run saw expire (no analysis ran between its last day and
the decision, while the Results step did, as a server runs it every cycle) had no recorded day, so its loss was dated on
its own last day, in a week the Results step may already have frozen without it: no week row counted the loss while the
Since line did, and no week's list named the item. The parent d732590 did the same.

Now the frozen rule (results._frozen_rule) dates such a loss on the day of the run that first counted it after its week
froze, and keeps it there. The decision is still weighed against the day the window closed (year_parts 'window_days'), so
a decision made after it never takes the loss back, whatever week the loss counts in. The same holds for an item first
registered already closed (an heir carries its predecessor's late Sent), and a moved loss whose item comes back to Work
now is taken back whole, the day it was moved to with it.

Every patient, claim, payer, person and amount is invented (the builders of tests/test_results.py and tests/test_states.py);
the store fixture of tests/test_scoreboard_year.py runs each test on the file store and the compact in-memory image.
"""
from __future__ import annotations

import pytest

from remitwatch import insights, results
from remitwatch.detect import carry_to_heirs
from tests.test_needs_lost_ahead_money import lost_weeks, weeks_listing
from tests.test_results import _env, denial, run  # noqa: F401  (_env: the practice in US Eastern time)
from tests.test_scoreboard_year import store  # noqa: F401  (the file store and the compact image)
from tests.test_states import event


def _set(s, fid: str, **cols) -> None:
    s.conn.execute(f"UPDATE findings SET {', '.join(f'{k}=?' for k in cols)} WHERE finding_id=?", (*cols.values(), fid))
    s.conn.commit()


def _frozen(s) -> set:
    return {x["week"] for x in results.snapshots(s.conn) if x.get("final")}


@pytest.mark.parametrize("decision", [("dismissed", "accepted", "Too late"), ("lost", "accepted", "Window closed")],
                         ids=["let_go", "marked_lost"])
def test_a_decision_made_after_the_window_closed_and_after_its_week_froze(store, decision):
    """F1 is in Work now; its last window closes on May 13. No analysis runs from then to June, the Results step does: the
    run of Jun 1 freezes the week of May 11 with nothing lost in it (no run saw F1 expire). On Jun 2 Biller One lets F1 go
    (or marks it Lost), after its window closed: F1 is lost. Its loss is dated May 13, in the frozen week that does not
    hold it."""
    status, state, note = decision
    denial(store, 1, flagged="2026-05-04", appeal_deadline="2026-05-13", closes_on="2026-05-13")
    run(store, today="2026-05-06")
    run(store, today="2026-06-01")                      # the week of May 11 settles and freezes, nothing lost in it
    assert "2026-05-11" in _frozen(store)
    assert lost_weeks(results.scoreboard(store.conn, "2026-06-01")) == {}
    _set(store, "F1", status=status, work_state=state)
    event(store, "F1", "manual", at="2026-06-02T15:00:00+00:00", frm="open", to=status, actor="Biller One", note=note)
    day = "2026-06-03"
    run(store, today=day)
    sb = results.scoreboard(store.conn, day)
    rows = lost_weeks(sb)
    assert sb["since"]["lost_cents"] == 9000, sb["since"]["lost_cents"]
    # every dollar the Since line counts is in one week row, and one week's list names the item
    assert sum(rows.values()) == sb["since"]["lost_cents"], ("Since counts the loss, no week row does", rows)
    # a frozen week shows what it froze: its reading of today never gains a loss after it froze
    moved = {w["week"]: w["now"]["lost_cents"] for w in sb["weeks"] if w.get("frozen") and "lost_cents" in (w.get("now") or {})}
    assert moved == {}, ("a frozen week's loss moved after it froze", moved)
    assert len(weeks_listing(store, "F1", sb, day)) == 1, weeks_listing(store, "F1", sb, day)


def test_a_late_sent_on_an_item_no_run_saw_expire_is_lost_in_the_week_of_the_run_that_saw_it(store):
    """F1 waits on the payer; its last window closes on May 13 and no analysis runs from then to June: the run of Jun 1
    freezes the week of May 11 with nothing lost in it. On Jun 2 Biller One marks F1 Sent, after its window closed (a
    decision made after the window closed does not take the loss back), and the run of Jun 3 sees it Expired. The loss is
    counted once, in the week of that run: the window's own day decides that the Sent came late, the frozen week keeps
    what it froze."""
    denial(store, 1, flagged="2026-05-04", work_state="waiting", appeal_deadline="2026-05-13", closes_on="2026-05-13")
    run(store, today="2026-05-06")
    run(store, today="2026-06-01")                      # the week of May 11 settles and freezes, nothing lost in it
    assert "2026-05-11" in _frozen(store)
    assert lost_weeks(results.scoreboard(store.conn, "2026-06-01")) == {}
    _set(store, "F1", status="appealed", work_state="expired")
    event(store, "F1", "manual", at="2026-06-02T15:00:00+00:00", frm="open", to="appealed", actor="Biller One", note="Appeal sent")
    day = "2026-06-03"
    run(store, today=day)
    sb = results.scoreboard(store.conn, day)
    rows = lost_weeks(sb)
    assert sb["since"]["lost_cents"] == 9000, ("a Sent after the window closed takes no loss back", sb["since"]["lost_cents"])
    assert rows == {"2026-06-01": 9000}, rows
    moved = {w["week"]: w["now"]["lost_cents"] for w in sb["weeks"] if w.get("frozen") and "lost_cents" in (w.get("now") or {})}
    assert moved == {}, ("a frozen week's loss moved after it froze", moved)
    assert weeks_listing(store, "F1", sb, day) == ["2026-06-01"], weeks_listing(store, "F1", sb, day)


def test_a_page_read_between_runs_after_a_week_froze_keeps_that_week_as_it_froze(store):
    """The run of Jun 1 freezes the week of May 11 with nothing lost in it. On Jun 2 Biller One lets F1 go, after its window
    closed on May 13, and the page is read before any run: the frozen week shows what it froze, and the loss counts in the
    week of the run whose figures the page reads (the figures carry the weeks that run froze). The next run, on Jun 3,
    records its own day for the loss: the same week here (a run in a later week would date it in that week)."""
    denial(store, 1, flagged="2026-05-04", appeal_deadline="2026-05-13", closes_on="2026-05-13")
    run(store, today="2026-05-06")
    run(store, today="2026-06-01")
    assert "2026-05-11" in _frozen(store)
    _set(store, "F1", status="dismissed", work_state="accepted")
    event(store, "F1", "manual", at="2026-06-02T15:00:00+00:00", frm="open", to="dismissed", actor="Biller One", note="Too late")
    for day, ran in (("2026-06-02", False), ("2026-06-03", True)):
        if ran:
            run(store, today=day)
        sb = results.scoreboard(store.conn, day)
        assert sb["since"]["lost_cents"] == 9000, (day, sb["since"]["lost_cents"])
        assert lost_weeks(sb) == {"2026-06-01": 9000}, (day, lost_weeks(sb))
        moved = {w["week"]: w["now"]["lost_cents"] for w in sb["weeks"] if w.get("frozen") and "lost_cents" in (w.get("now") or {})}
        assert moved == {}, (day, "a frozen week's loss moved after it froze", moved)
        assert weeks_listing(store, "F1", sb, day) == ["2026-06-01"], (day, weeks_listing(store, "F1", sb, day))


def test_a_loss_the_pages_read_between_runs_counts_in_the_week_of_the_next_run_when_it_comes_weeks_later(store):
    """As above, but no run comes until Jun 23, three weeks later. Until then the pages count the loss in the week of the
    run of Jun 1, whose figures they read. The run of Jun 23 records its own day for the loss, in the week of Jun 22, and
    freezes the week of Jun 1 without it: that week had not frozen while the pages showed the loss in it, so no frozen
    week gains or loses it. The run of Jul 20 freezes the week of Jun 22 with the loss in it and moves nothing."""
    denial(store, 1, flagged="2026-05-04", appeal_deadline="2026-05-13", closes_on="2026-05-13")
    run(store, today="2026-05-06")
    run(store, today="2026-06-01")
    _set(store, "F1", status="dismissed", work_state="accepted")
    event(store, "F1", "manual", at="2026-06-02T15:00:00+00:00", frm="open", to="dismissed", actor="Biller One", note="Too late")
    day = "2026-06-05"
    sb = results.scoreboard(store.conn, day)
    assert (sb["since"]["lost_cents"], lost_weeks(sb)) == (9000, {"2026-06-01": 9000}), (sb["since"]["lost_cents"], lost_weeks(sb))
    assert weeks_listing(store, "F1", sb, day) == ["2026-06-01"], weeks_listing(store, "F1", sb, day)
    for day, froze in (("2026-06-23", "2026-06-01"), ("2026-07-20", "2026-06-22")):
        run(store, today=day)
        assert froze in _frozen(store), (day, sorted(_frozen(store)))
        sb = results.scoreboard(store.conn, day)
        assert (sb["since"]["lost_cents"], lost_weeks(sb)) == (9000, {"2026-06-22": 9000}), (day, sb["since"]["lost_cents"], lost_weeks(sb))
        moved = {w["week"]: w["now"]["lost_cents"] for w in sb["weeks"] if w.get("frozen") and "lost_cents" in (w.get("now") or {})}
        assert moved == {}, (day, "a frozen week's loss moved after it froze", moved)
        assert weeks_listing(store, "F1", sb, day) == ["2026-06-22"], (day, weeks_listing(store, "F1", sb, day))


def test_a_late_sent_carried_to_the_items_new_id_is_lost_in_the_week_of_the_run_that_registered_it(store):
    """As above, but before any run sees F1 expire, new information gives its money a new id, F2, which takes F1's status
    and its history with their own times (detect.carry_to_heirs). The run of Jun 3 registers F2 for the first time, already
    closed: the day its window closed (May 13) is recorded, not the run's, so the Sent of Jun 2 is weighed against it and
    the loss stands, counted in the week of that run. Weighed against the run's day, the Sent would have taken the loss
    back, and the $90 would be on no line at all."""
    denial(store, 1, flagged="2026-05-04", work_state="waiting", appeal_deadline="2026-05-13", closes_on="2026-05-13")
    run(store, today="2026-05-06")
    run(store, today="2026-06-01")                      # the week of May 11 settles and freezes, nothing lost in it
    assert "2026-05-11" in _frozen(store)
    _set(store, "F1", status="appealed", work_state="expired")
    event(store, "F1", "manual", at="2026-06-02T15:00:00+00:00", frm="open", to="appealed", actor="Biller One", note="Appeal sent")
    # the analysis of Jun 3 gives the line's money a new id: the heir holds F1's status, and F1's history moves to it
    store.conn.execute("UPDATE findings SET finding_id='F2' WHERE finding_id='F1'")
    carry_to_heirs(store.conn, [("F1", "F2")], "2026-06-03T10:00:00+00:00", "run-jun-3")
    store.conn.commit()
    day = "2026-06-03"
    run(store, today=day)
    sb = results.scoreboard(store.conn, day)
    assert sb["since"]["lost_cents"] == 9000, ("a Sent after the window closed takes no loss back", sb["since"]["lost_cents"])
    assert lost_weeks(sb) == {"2026-06-01": 9000}, lost_weeks(sb)
    moved = {w["week"]: w["now"]["lost_cents"] for w in sb["weeks"] if w.get("frozen") and "lost_cents" in (w.get("now") or {})}
    assert moved == {}, ("a frozen week's loss moved after it froze", moved)
    assert weeks_listing(store, "F2", sb, day) == ["2026-06-01"], weeks_listing(store, "F2", sb, day)


def test_a_moved_loss_that_comes_back_to_work_now_is_taken_back_and_closes_again_on_its_new_last_day(store):
    """F1 is let go on Jun 2, after its window closed on May 13 in a week that froze without it: its loss counts on the day
    of the run of Jun 3, which records that day (flag_info 'lost_moved'). On Jun 4 Biller One puts it back on the list and
    the payer's new answer opens a window until Jun 16: F1 is back in Work now, no longer lost, and Today counts no window
    of its closed. Nobody works it; the run of Jun 18 sees it expire: it is lost on Jun 16, its new last day, in the week of
    Jun 15, never on the day its earlier loss was moved to."""
    denial(store, 1, flagged="2026-05-04", appeal_deadline="2026-05-13", closes_on="2026-05-13")
    run(store, today="2026-05-06")
    run(store, today="2026-06-01")
    assert "2026-05-11" in _frozen(store)
    _set(store, "F1", status="dismissed", work_state="accepted")
    event(store, "F1", "manual", at="2026-06-02T15:00:00+00:00", frm="open", to="dismissed", actor="Biller One", note="Too late")
    run(store, today="2026-06-03")
    assert lost_weeks(results.scoreboard(store.conn, "2026-06-03")) == {"2026-06-01": 9000}
    _set(store, "F1", status="open", work_state="work_now", state_rule="window_open", appeal_deadline="2026-06-16",
         closes_on="2026-06-16")
    event(store, "F1", "manual", at="2026-06-04T15:00:00+00:00", frm="dismissed", to="open", actor="Biller One",
          note="The payer answered again")
    day = "2026-06-04"
    run(store, today=day)
    sb = results.scoreboard(store.conn, day)
    assert (sb["since"]["lost_cents"], lost_weeks(sb)) == (0, {}), (sb["since"]["lost_cents"], lost_weeks(sb))
    info = store.conn.execute("SELECT flag_info FROM results_items WHERE finding_id='F1'").fetchone()[0] or ""
    assert "lost_moved" not in info, ("the moved loss stayed on an item back in Work now", info)
    assert "F1" not in results.closed_days(store.conn), results.closed_days(store.conn)
    assert insights.missed(store.conn, day)["n"] == 0, ("a window still open counted as closed", insights.missed(store.conn, day))
    _set(store, "F1", work_state="expired", state_rule="window_closed")
    day = "2026-06-18"
    run(store, today=day)
    sb = results.scoreboard(store.conn, day)
    assert lost_weeks(sb) == {"2026-06-15": 9000}, lost_weeks(sb)
    assert weeks_listing(store, "F1", sb, day) == ["2026-06-15"], weeks_listing(store, "F1", sb, day)
