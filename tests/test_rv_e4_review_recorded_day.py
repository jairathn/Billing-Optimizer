"""Review rvE4-1: a loss's day recorded once was used again after its week froze WITHOUT the loss.

update_registry records an item's closing day once (flag_info 'closed_on', or the registry's lost_on) on the first run
that sees it closed, whether or not it is a loss then. When the item was no loss at the moment its week froze (a payment
closed it, or a person had sent it in time) and became a loss again later (the payer took the payment back; the appeal
was denied and the biller marked it Started), year_figures and results._lost dated the loss on the recorded day: in a
week that froze without it. A frozen week shows what it froze, so no week row counted the loss while the Since line did:
the week rows no longer added up to the Since line and no week's list named the item. The parent d732590 dated the first
two by the item's own last day (a week still to come, then that week); the third (a loss a run saw leave Work now, kept on
lost_on) was wrong there too.

Now year_figures reads every loss by one frozen rule (results._frozen_rule): a loss a frozen week holds counts in that
week; one whose day falls in a week frozen without it counts on the day of the run that first counted it after, which
that run's Results step records (flag_info 'lost_moved'), so the day never moves again. An item back in Work now has its
loss taken back unless a frozen week holds it. A week frozen before the scoreboard kept its own columns is read as before.

Every patient, claim, payer, person and amount is invented (the builders of tests/test_results.py and tests/test_states.py);
the store fixture of tests/test_scoreboard_year.py runs each test on the file store and the compact in-memory image, and
the last test reads the scoreboard through the pages on a server and on Vercel.
"""
from __future__ import annotations

import sqlite3

import pytest

from remitwatch import results
from tests.test_needs_lost_ahead_money import lost_weeks, weeks_listing
from tests.test_results import _env, denial, run  # noqa: F401  (_env: the practice in US Eastern time)
from tests.test_scoreboard_year import store  # noqa: F401  (the file store and the compact image)
from tests.test_states import event


def _set(s, fid: str, **cols) -> None:
    s.conn.execute(f"UPDATE findings SET {', '.join(f'{k}=?' for k in cols)} WHERE finding_id=?", (*cols.values(), fid))
    s.conn.commit()


def _frozen(s) -> set:
    return {x["week"] for x in results.snapshots(s.conn) if x.get("final")}


def _check_one_week(s, day: str) -> None:
    sb = results.scoreboard(s.conn, day)
    rows = lost_weeks(sb)
    listing = weeks_listing(s, "F1", sb, day)
    assert sb["since"]["lost_cents"] == 9000, sb["since"]["lost_cents"]
    # every dollar the Since line counts is in one week row, and one week's list names the item
    assert sum(rows.values()) == sb["since"]["lost_cents"], ("Since counts the loss, no week row does", rows)
    # a frozen week shows what it froze: its reading of today never gains a loss after it froze
    moved = {w["week"]: w["now"]["lost_cents"] for w in sb["weeks"] if w.get("frozen") and "lost_cents" in (w.get("now") or {})}
    assert moved == {}, ("a frozen week's loss moved after it froze", moved)
    assert len(listing) == 1, ("no week lists the loss", listing)


def _paid_then_taken_back(s) -> None:
    _set(s, "F1", work_state="done", status="resolved", recovered_cents=9000, recovered_date="2026-05-15",
         auto_note="Paid by the payer", state_rule="paid_after_flag")
    run(s, today="2026-05-18")                       # not lost: the payment closed it
    run(s, today="2026-06-01")                       # the week of May 11 freezes, without a loss in it
    assert "2026-05-11" in _frozen(s)
    assert lost_weeks(results.scoreboard(s.conn, "2026-06-01")) == {}
    # the payer takes the payment back; the window had closed: Expired, To do, with nobody's decision
    _set(s, "F1", work_state="expired", status="open", recovered_cents=None, recovered_date=None, auto_note=None,
         state_rule="window_closed")
    run(s, today="2026-06-03")


def test_a_payment_taken_back_after_the_week_of_the_recorded_closing_day_froze(store):
    """F1 waited on the other payer; the rules closed it early on May 13 (own last day Jul 20): its closing day is recorded
    (closed_on May 13). A payment came on May 15 (no loss), the week of May 11 froze on Jun 1 without a loss, and on Jun 2
    the payer took the payment back: F1 is lost now. It is dated May 13, in the frozen week that does not hold it."""
    denial(store, 1, flagged="2026-05-04", work_state="waiting", appeal_deadline="2026-07-20", closes_on="2026-07-20")
    run(store, today="2026-05-06")
    _set(store, "F1", work_state="expired")
    run(store, today="2026-05-13")
    _paid_then_taken_back(store)
    _check_one_week(store, "2026-06-03")


def test_an_item_sent_in_time_then_marked_started_after_the_week_of_its_closing_day_froze(store):
    """F1 was sent on May 5, before the rules closed it early on May 13 (decided in time: no loss; closed_on May 13 is
    recorded all the same). The week of May 11 froze on Jun 1 without it. The payer denies the appeal and the biller marks
    it Started on Jun 2 (a Started is no decision): it is lost now, dated May 13, in the frozen week that does not hold it."""
    denial(store, 1, flagged="2026-05-04", work_state="waiting", status="appealed", appeal_deadline="2026-07-20",
           closes_on="2026-07-20")
    event(store, "F1", "manual", at="2026-05-05T15:00:00+00:00", frm="open", to="appealed", actor="Biller One", note="Appeal sent")
    run(store, today="2026-05-06")
    _set(store, "F1", work_state="expired")
    run(store, today="2026-05-13")
    run(store, today="2026-06-01")
    assert "2026-05-11" in _frozen(store)
    assert lost_weeks(results.scoreboard(store.conn, "2026-06-01")) == {}
    _set(store, "F1", status="in_progress")
    event(store, "F1", "manual", at="2026-06-02T15:00:00+00:00", frm="appealed", to="in_progress", actor="Biller One",
          note="Appeal denied")
    run(store, today="2026-06-03")
    _check_one_week(store, "2026-06-03")


def test_a_registry_loss_settled_by_a_payment_then_taken_back_after_its_week_froze(store):
    """The registry's path (pre-existing, the same rule): F1 expired unworked in Work now (lost_on May 12, week of May 11).
    A payment closed it on May 15 (settled after the loss: left out), the week of May 11 froze without it, and the payer
    took the payment back on Jun 2: the loss counts again on May 12, in the frozen week that does not hold it."""
    denial(store, 1, flagged="2026-05-04", appeal_deadline="2026-05-12", closes_on="2026-05-12")
    run(store, today="2026-05-06")
    _set(store, "F1", work_state="expired")
    run(store, today="2026-05-13")
    _paid_then_taken_back(store)
    _check_one_week(store, "2026-06-03")


# --------------------------------------------------------------------------------- the rule that dates these losses
@pytest.mark.parametrize("path", ["closed_on", "registry"])
def test_a_loss_dated_on_the_run_that_counted_it_keeps_that_day_on_every_later_run(store, path):
    """The losses above, dated Jun 3 by the run that counted them after the week of their closing day froze without them
    (flag_info 'lost_moved'): no later run moves them again. The run of Jun 10 (a later week) and the run of Jun 22 (the
    week of Jun 1 freezes with the loss) keep each in the week of Jun 1, and from then on that frozen week holds it."""
    if path == "closed_on":
        denial(store, 1, flagged="2026-05-04", work_state="waiting", appeal_deadline="2026-07-20", closes_on="2026-07-20")
    else:
        denial(store, 1, flagged="2026-05-04", appeal_deadline="2026-05-12", closes_on="2026-05-12")
    run(store, today="2026-05-06")
    _set(store, "F1", work_state="expired")
    run(store, today="2026-05-13")
    _paid_then_taken_back(store)
    _check_one_week(store, "2026-06-03")
    for day in ("2026-06-10", "2026-06-22"):
        run(store, today=day)
        sb = results.scoreboard(store.conn, day)
        assert lost_weeks(sb) == {"2026-06-01": 9000}, (day, lost_weeks(sb))
        _check_one_week(store, day)
    assert "2026-06-01" in _frozen(store)


def test_a_loss_no_frozen_week_holds_comes_back_to_work_now_and_is_lost_on_its_new_last_day(store):
    """F1 expired unworked (lost May 12); a payment settled it on May 15 and the week of May 11 froze on Jun 1 without it.
    On Jun 2 the payer takes the payment back and the rules find a window open until Jun 12: F1 is back in Work now and no
    loss (no frozen week holds it, so nothing keeps it). Nobody works it; the run of Jun 15 sees it expire: it is lost on
    Jun 12, its new last day, in the week of Jun 8 (not on May 12, a day in a week that froze without it)."""
    denial(store, 1, flagged="2026-05-04", appeal_deadline="2026-05-12", closes_on="2026-05-12")
    run(store, today="2026-05-06")
    _set(store, "F1", work_state="expired")
    run(store, today="2026-05-13")
    _set(store, "F1", work_state="done", status="resolved", recovered_cents=9000, recovered_date="2026-05-15",
         auto_note="Paid by the payer", state_rule="paid_after_flag")
    run(store, today="2026-05-18")
    run(store, today="2026-06-01")
    assert "2026-05-11" in _frozen(store)
    assert lost_weeks(results.scoreboard(store.conn, "2026-06-01")) == {}
    _set(store, "F1", work_state="work_now", status="open", recovered_cents=None, recovered_date=None, auto_note=None,
         state_rule="window_open", appeal_deadline="2026-06-12", closes_on="2026-06-12")
    run(store, today="2026-06-03")
    sb = results.scoreboard(store.conn, "2026-06-03")
    assert (sb["since"]["lost_cents"], lost_weeks(sb)) == (0, {}), (sb["since"]["lost_cents"], lost_weeks(sb))
    _set(store, "F1", work_state="expired", state_rule="window_closed")
    run(store, today="2026-06-15")
    sb = results.scoreboard(store.conn, "2026-06-15")
    assert lost_weeks(sb) == {"2026-06-08": 9000}, lost_weeks(sb)
    _check_one_week(store, "2026-06-15")


def test_a_week_frozen_before_the_scoreboard_kept_its_columns_keeps_its_losses_read_today(store):
    """A week an older build froze holds the registry's losses alone (no scoreboard columns): the page shows what it froze
    and today's reading beside it, as it did before. A loss read today in such a week stays in it, beside the frozen figure:
    never moved, all at once, into the week of the first run of this build. F1 is let go on Jun 2, after its window closed
    on May 13, in the week of May 11 an older build froze."""
    denial(store, 1, flagged="2026-05-04", appeal_deadline="2026-05-13", closes_on="2026-05-13")
    run(store, today="2026-05-06")
    run(store, today="2026-06-01")
    store.conn.execute("""UPDATE results_snapshots SET data = json_remove(data, '$.year', '$.lists.year')
                          WHERE week='2026-05-11' AND final=1""")       # as a build before the scoreboard's columns froze it
    store.conn.commit()
    _set(store, "F1", status="dismissed", work_state="accepted")
    event(store, "F1", "manual", at="2026-06-02T15:00:00+00:00", frm="open", to="dismissed", actor="Biller One", note="Too late")
    run(store, today="2026-06-03")
    sb = results.scoreboard(store.conn, "2026-06-03")
    week = next(w for w in sb["weeks"] if w["week"] == "2026-05-11")
    assert sb["since"]["lost_cents"] == 9000 and week.get("frozen"), (sb["since"], week)
    assert (week["lost_cents"], (week.get("now") or {}).get("lost_cents")) == (0, 9000), week
    assert lost_weeks(sb) == {}, lost_weeks(sb)                  # nothing in the week of Jun 1
    assert "lost_moved" not in store.conn.execute("SELECT flag_info FROM results_items WHERE finding_id='F1'").fetchone()[0]


@pytest.mark.parametrize("mode", ["server", "serverless"])
def test_both_hosts_show_a_payment_taken_back_after_its_week_froze_in_one_week(tmp_path, monkeypatch, mode):
    """The first test above through the scoreboard's own route on each host, a week after the run that counted the loss:
    the server's store and the dashboard's copy a run made from it show the $90 in the week of Jun 1 alone, the frozen
    week of May 11 shows what it froze, and the week's list opens the item."""
    from fastapi.testclient import TestClient

    import remitwatch.api as api
    from remitwatch import actions, cloud
    from remitwatch.state import LocalState
    from tests.test_states import new_store
    db = str(tmp_path / "store.sqlite")
    s = new_store(db)
    actions.ensure_fax_tables(s.conn)
    denial(s, 1, flagged="2026-05-04", work_state="waiting", appeal_deadline="2026-07-20", closes_on="2026-07-20")
    run(s, today="2026-05-06")
    _set(s, "F1", work_state="expired")
    run(s, today="2026-05-13")
    _paid_then_taken_back(s)
    run(s, today="2026-06-10")
    s.close()
    monkeypatch.setattr(results, "_today", lambda *a, **k: str(a[0])[:10] if a and a[0] else "2026-06-10")
    for k in ("DROPBOX_APP_KEY", "DROPBOX_APP_SECRET", "DROPBOX_REFRESH_TOKEN", "REMITWATCH_STATE_DIR", "VERCEL", "CRON_SECRET"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("REMITWATCH_TMP", str(tmp_path / "scratch"))
    monkeypatch.setattr(api, "PASSWORD", "")
    monkeypatch.setattr(api, "DB_PATH", db)
    api.ensure_server_schema(db)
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
    assert sb["since"]["lost_cents"] == 9000
    assert lost_weeks(sb) == {"2026-06-01": 9000}, lost_weeks(sb)
    may = next(w for w in sb["weeks"] if w["week"] == "2026-05-11")
    assert may.get("frozen") and "lost_cents" not in (may.get("now") or {}), may
    opening = [w["week"] for w in sb["weeks"] if w.get("lost_cents") and any(
        x["finding_id"] == "F1" for x in c.get("/api/results/list", params={"key": f"lost:week:{w['week']}", "per": 500}).json()["items"])]
    assert opening == ["2026-06-01"], opening
