"""
Review of 9ab2ebc (a loss is never dated in a week still to come), lens: every other reader of a loss's day. Each test is a
problem the fix leaves or makes; every patient, claim, check, payer and amount is invented (the builders of
tests/test_results.py and tests/test_states.py), and each runs on the file store and the compact in-memory image (rv1c on
both hosts through the API).

The item in each test stands for the case states C60 makes: the claim was rebilled to another payer, which answered, and
that payer's window to dispute the answer closed, so the rules call the item expired while its own last day is still ahead.
"""
from __future__ import annotations

import sqlite3

import pytest

from remitwatch import results
from tests.test_results import _env, dash, denial, run  # noqa: F401  (_env: the practice in US Eastern time)
from tests.test_scoreboard_year import store, weeks_of  # noqa: F401  (store: the file store and the compact image)


def shown_lost(sb: dict) -> int:
    """What the scoreboard's week rows show as lost, added up (a frozen week shows what it froze)."""
    return sum(int(w.get("lost_cents") or 0) for w in sb["weeks"])


def weeks_opening(conn, fid: str, sb: dict, today: str) -> list[str]:
    """The weeks whose 'lost' list (as the page opens it: a frozen week opens what it froze) holds the item."""
    return [w["week"] for w in sb["weeks"]
            if fid in {f for f, _c in results.list_entries(conn, f"lost:week:{w['week']}", today)}]


# ------------------------------------------------------------------------------- rv1: one loss, two frozen weeks
def test_rv1_one_loss_is_never_in_two_weeks_once_its_own_last_day_passes(store):
    """Expired by the rules at its first flag (May 4), its own last day Jul 20. year_figures' second path dates it by its
    first flag while Jul 20 is ahead, then by Jul 20 once that day passes: the week of May 4 froze with it on May 25, and
    the week of Jul 20 freezes with it again on Aug 9. Two frozen weeks hold the same $90 and both open it."""
    denial(store, 1, flagged="2026-05-04", work_state="expired", appeal_deadline="2026-07-20", closes_on="2026-07-20")
    run(store, today="2026-05-05")              # the first run: the week of May 4 is measured from here on
    run(store, today="2026-05-25")              # the week of May 4 ended May 10 and settled 14 days later: frozen
    run(store, today="2026-08-10")              # Jul 20 has passed; the week of Jul 20 settled on Aug 9: frozen
    sb = results.scoreboard(store.conn, "2026-08-10")
    assert sb["since"]["lost_cents"] == 9000
    assert shown_lost(sb) == sb["since"]["lost_cents"], {w["week"]: w["lost_cents"] for w in sb["weeks"] if w["lost_cents"]}
    assert len(weeks_opening(store.conn, "F1", sb, "2026-08-10")) == 1


def test_rv1b_todays_lost_this_week_never_reports_one_loss_in_two_weeks(store):
    """Today's 'Lost to deadlines, this week' (the brief's score_week, the scoreboard's current row) says $90 in the week
    of May 4 and $90 again in the week of Jul 20 for the same item."""
    denial(store, 1, flagged="2026-05-04", work_state="expired", appeal_deadline="2026-07-20", closes_on="2026-07-20")
    run(store, today="2026-05-06")
    said = []
    for day in ("2026-05-06", "2026-07-22"):
        sb = results.scoreboard(store.conn, day)
        row = next(w for w in sb["weeks"] if w["week"] == sb["this_week"])
        said.append(row["lost_cents"])
    assert said.count(9000) == 1, said


@pytest.mark.parametrize("mode", ["server", "serverless"])
def test_rv1c_both_hosts_show_the_same_loss_in_two_frozen_weeks(tmp_path, monkeypatch, mode):
    """rv1 through the scoreboard's own route on each host: the server's store and the dashboard's copy a run made from it
    both show week rows adding up to $180 for one $90 loss, and both weeks open the item."""
    from fastapi.testclient import TestClient

    import remitwatch.api as api
    from remitwatch import actions, cloud
    from remitwatch.state import LocalState
    from tests.test_states import new_store
    db = str(tmp_path / "store.sqlite")
    s = new_store(db)
    actions.ensure_fax_tables(s.conn)
    denial(s, 1, flagged="2026-05-04", work_state="expired", appeal_deadline="2026-07-20", closes_on="2026-07-20")
    for day in ("2026-05-05", "2026-05-25", "2026-08-10"):
        run(s, today=day)
    s.close()
    monkeypatch.setattr(results, "_today", lambda *a, **k: str(a[0])[:10] if a and a[0] else "2026-08-10")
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
    opening = [w["week"] for w in sb["weeks"] if w.get("lost_cents") and any(
        x["finding_id"] == "F1" for x in c.get("/api/results/list", params={"key": f"lost:week:{w['week']}", "per": 500}).json()["items"])]
    assert shown_lost(sb) == 9000 and len(opening) == 1, (shown_lost(sb), opening)


# --------------------------------------------------------------------- rv2, rv3: the first flag is not the closing
def test_rv2_an_item_waiting_until_the_rules_closed_it_is_lost_the_week_remitwatch_saw_it_close(store):
    """First flagged on Feb 2 while it waited on the other payer; the rules closed it on Jun 17 (the run's day here) with
    its own last day Jul 20 still ahead. No run saw it in Work now, so year_figures dates the loss by its first flag: the
    week of Feb 2, when nothing was lost, frozen long before without it. The week it closed shows nothing."""
    denial(store, 1, flagged="2026-02-02", work_state="waiting", appeal_deadline="2026-07-20", closes_on="2026-07-20")
    run(store, today="2026-02-03")              # the first run
    run(store, today="2026-06-10")              # still waiting; the week of Feb 2 froze long ago with nothing lost
    store.conn.execute("UPDATE findings SET work_state='expired' WHERE finding_id='F1'")
    store.conn.commit()
    run(store, today="2026-06-17")              # the run that first saw it closed
    sb = results.scoreboard(store.conn, "2026-06-30")
    assert sb["since"]["lost_cents"] == 9000
    assert shown_lost(sb) == sb["since"]["lost_cents"]
    assert results.list_entries(store.conn, "lost:week:2026-02-02", "2026-06-30") == []
    assert weeks_of(sb)["2026-06-15"]["lost_cents"] == 9000


def test_rv3_a_loss_first_flagged_before_jan_1_that_the_rules_closed_in_2026_still_counts(store):
    """Flagged on Dec 1, 2025 while it waited; the rules closed it on Jun 17, 2026 with its own last day Jul 20 ahead.
    Dated by its first flag, the loss falls before Jan 1, 2026 and the scoreboard drops it: no week, no Since line, no
    list, no email line, until Jul 20 passes and it appears in that week. The build before counted it."""
    denial(store, 1, flagged="2025-12-01", work_state="waiting", appeal_deadline="2026-07-20", closes_on="2026-07-20")
    run(store, today="2026-06-10")
    store.conn.execute("UPDATE findings SET work_state='expired' WHERE finding_id='F1'")
    store.conn.commit()
    run(store, today="2026-06-17")
    sb = results.scoreboard(store.conn, "2026-06-30")
    assert sb["since"]["lost_cents"] == 9000
    assert results.list_entries(store.conn, "lost:since", "2026-06-30") == [["F1", 9000]]
    assert "lost to deadlines: $90.00 on 1 item" in results.year_lines(store.conn, "2026-06-30")[2]


# ------------------------------------------------------------------- rv4: figures the build before stored
def test_rv4_figures_an_older_build_stored_never_show_a_loss_in_a_week_still_to_come(store, monkeypatch):
    """A run of the build before this one stored its figures (the registry's loss on the item's own last day, Jul 20). This
    build is deployed and no newer analysis has run: nothing marks the stored figures for working out again
    (results.needs_compute looks only at the newest analysis), so every page reads the stored parts as they are and the
    week of Jul 20 still shows $90 lost. _registry_lost_on corrects the registry row only when the figures are worked out."""
    denial(store, 1, flagged="2026-05-04", appeal_deadline="2026-07-20", closes_on="2026-07-20")
    run(store, today="2026-06-10")
    store.conn.execute("UPDATE findings SET work_state='expired' WHERE finding_id='F1'")
    store.conn.commit()
    with monkeypatch.context() as m:            # the release before: a loss dated by the item's own last day
        m.setattr(results, "VERSION", "the build before")
        m.setattr(results, "_lost_day", lambda f, t: results._deadline_of(f) or t)
        m.setattr(results, "_registry_lost_on", lambda r: r.get("lost_on") or r.get("expired_on"))
        run(store, today="2026-06-17")
    sb = results.scoreboard(store.conn, "2026-06-30")
    ahead = {w["week"]: w["lost_cents"] for w in sb["weeks"] if w["week"] > sb["this_week"] and w["lost_cents"]}
    # either no loss is read in a week still to come, or the page knows the stored figures must be worked out again
    assert ahead == {} or results.needs_compute(store.conn), ahead


# ------------------------------------------- rv5 to rv8: other readers still judge by the item's own last day
def test_rv5_the_self_checks_given_up_never_calls_money_on_an_item_the_rules_closed_still_appealable(store):
    """EMA wrote off $60 of the item at posting; the rules closed it (its own last day Jul 20 still ahead). The scoreboard
    counts the $60 given up and the other $30 lost to the deadline; the self-check's money figure (and Results' 'given
    up, still inside a window') judge by the item's own last day and say all $60 can still be appealed."""
    from remitwatch import selfcheck
    denial(store, 1, flagged="2026-05-04", work_state="expired", appeal_deadline="2026-07-20", closes_on="2026-07-20",
           written_off_cents=6000, written_off_on="2026-03-03", written_off_when="at_posting", service_date="2026-02-02")
    run(store, today="2026-06-30")
    sb = results.scoreboard(store.conn, "2026-06-30")
    assert (sb["since"]["given_up_cents"], sb["since"]["lost_cents"]) == (6000, 3000)      # the window closed
    gu = selfcheck.given_up(store.conn, today="2026-06-30", save=False)
    assert gu["cents"] == 6000
    assert gu["recoverable_cents"] == 0, "the self-check says the written-off $60 can still be appealed"
    live = results.live_figures(store.conn, "2026-06-30")
    assert live.get("given_up_recoverable", {}).get("cents", 0) == 0


def test_rv6_the_weekly_report_never_lists_as_still_appealable_what_it_counts_lost(store, monkeypatch):
    """The same report counts the item 'lost to deadlines' (the Since line) and lists its $90 under 'Appeals due in the
    next 45 days' and 'Open, still appealable, by payer', by its own last day."""
    from remitwatch import report, runtime
    denial(store, 1, flagged="2026-05-04", work_state="expired", appeal_deadline="2026-07-20", closes_on="2026-07-20")
    run(store, today="2026-06-30")
    monkeypatch.setattr(runtime, "practice_today", lambda days=0, *a, **k: results._add("2026-06-30", days))
    text = report.build_report(store)
    assert "lost to deadlines: $90.00 on 1 item" in text
    due = text.split("## Appeals due in the next 45 days", 1)[1].split("##", 1)[0]
    assert "Nothing due." in due, due
    appealable = text.split("## Open, still appealable, by payer", 1)[1].split("##", 1)[0]
    assert "$90.00" not in appealable, appealable


def test_rv7_todays_window_closed_in_the_last_30_days_agrees_with_the_week_the_scoreboard_lost_it(store):
    """Seen in Work now on Jun 10, closed by the rules on Jun 17 (the registry's loss day, the week of Jun 15). Today's
    'Window closed in the last 30 days' (insights.missed, the brief's 'missed') dates the closing by the item's own last
    day: nothing on Jun 30, thirteen days after the scoreboard's loss, and $90 'closed in the last 30 days' on Aug 5,
    seven weeks after it."""
    from remitwatch import insights
    denial(store, 1, flagged="2026-05-04", appeal_deadline="2026-07-20", closes_on="2026-07-20")
    run(store, today="2026-06-10")
    store.conn.execute("UPDATE findings SET work_state='expired' WHERE finding_id='F1'")
    store.conn.commit()
    run(store, today="2026-06-17")
    assert weeks_of(results.scoreboard(store.conn, "2026-06-30"))["2026-06-15"]["lost_cents"] == 9000
    assert insights.missed(store.conn, "2026-06-30")["cents"] == 9000
    assert insights.missed(store.conn, "2026-08-05")["cents"] == 0


def test_rv8_a_let_go_after_the_rules_closed_the_item_does_not_take_the_loss_back(store):
    """The rules closed the item on Jun 17 (its own last day Jul 20 still ahead): the scoreboard counts $90 lost. A person
    lets it go on Jun 20, after it closed. year_figures judges the decision against the item's own last day (Jul 20),
    finds it 'in time' and takes the loss out: a decision made after the window closed takes the loss back."""
    from tests.test_states import event
    denial(store, 1, flagged="2026-05-04", work_state="waiting", appeal_deadline="2026-07-20", closes_on="2026-07-20")
    run(store, today="2026-06-10")
    store.conn.execute("UPDATE findings SET work_state='expired' WHERE finding_id='F1'")
    store.conn.commit()
    run(store, today="2026-06-17")
    assert results.scoreboard(store.conn, "2026-06-18")["since"]["lost_cents"] == 9000
    store.conn.execute("UPDATE findings SET work_state='accepted', status='dismissed' WHERE finding_id='F1'")
    store.conn.commit()
    event(store, "F1", "manual", at="2026-06-20T15:00:00+00:00", frm="open", to="dismissed", actor="Biller One", note="Too late")
    run(store, today="2026-06-30")
    assert results.scoreboard(store.conn, "2026-06-30")["since"]["lost_cents"] == 9000
