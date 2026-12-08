"""
The weekly email and the AUDIT_GAPS alert follow the self-audit's ISO week on both hosts: the cadence defects the second
review of the fix round found.

1. The weekly email is due once per ISO week of the practice's day (report.report_due), the week the self-audit counts:
   the first run of each week that may send it does, after that week's audit, however early in the week it comes. Before,
   a 7-day clock from the last email could skip a whole audited week.
2. A new line a by-hand or on-demand audit finds mid-week is mailed: the week's alert is mailed again when it names lines
   its mail did not (alerts.AlertEngine.run, the summary's 'mail' figure), and is never left unmailed for good. That holds
   for a second run of the same audit the same day (the same id: its token still changes, selfcheck._next_token) and on
   the serverless host, whose record of what was mailed keeps each alert's 'mail' figure, so putting the record back never
   marks as mailed an alert that names more.
3. A run reads the practice's day once, when it starts: the audit's check, the email's "this week" and the chain's tidy run
   read the same week, so a run that crosses Sunday midnight never checks one week and says another.

Invented data only (tests/test_money_table.py's builders, tests/test_hooks.py's feed, tests/test_cloud.py's remittances).
"""
from __future__ import annotations

import datetime as dt
import os
import sqlite3
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import selfcheck as sc  # noqa: E402
from tests.test_money_table import REAL_AUDIT_DUE, _box, _env, audit, denial, kind, usual  # noqa: E402,F401


def _pin(monkeypatch, day: str, hour: str = "17:00:00") -> None:
    """The practice's day every run counts from (runtime._utc_now; the logs keep their own clock)."""
    from remitwatch import runtime
    monkeypatch.setattr(runtime, "_utc_now", lambda: dt.datetime.fromisoformat(f"{day}T{hour}+00:00"))


def _section(text: str) -> str:
    return text.split("## Money on the table", 1)[1].split("##", 1)[0]


def _reports(state) -> list[str]:
    return sorted(m["name"] for m in state.list("reports"))


# ============================================================================== 1. the rule: once per ISO week
@pytest.mark.parametrize("last_at, last_day, today, due", [
    (None, None, "2026-12-07", True),                                           # never sent
    ("2026-12-07T22:00:00+00:00", "2026-12-07", "2026-12-13", False),          # sent this week (Mon), read Sunday
    ("2026-12-07T22:00:00+00:00", "2026-12-07", "2026-12-14", True),           # the next Monday, however early
    ("2026-12-13T22:00:00+00:00", "2026-12-13", "2026-12-14", True),           # sent Sunday night, read Monday
    ("2026-12-14T05:01:00+00:00", "2026-12-13", "2026-12-14", True),           # sent after midnight by Sunday's run
    ("2026-12-28T18:00:00+00:00", "2026-12-28", "2027-01-03", False),          # 2026-W53 across the new year
    ("2026-12-28T18:00:00+00:00", "2026-12-28", "2027-01-04", True),           # 2027-W01
    ("2026-12-07T22:00:00+00:00", None, "2026-12-13", False),                  # a mark from before the day was kept
    ("2026-12-07T22:00:00+00:00", None, "2026-12-14", True),
])
def test_the_weekly_email_is_due_once_per_iso_week_of_the_practices_day(monkeypatch, last_at, last_day, today, due):
    from remitwatch import report
    monkeypatch.delenv("REMITWATCH_REPORT_EVERY_DAYS", raising=False)
    assert report.report_due(last_at, last_day, today) is due
    monkeypatch.setenv("REMITWATCH_REPORT_EVERY_DAYS", "7")            # .env.example's value: the same weekly rule
    assert report.report_due(last_at, last_day, today) is due


def test_another_number_of_days_spaces_the_email_that_many_days_and_0_sends_it_every_run(monkeypatch):
    from remitwatch import report
    now = dt.datetime(2026, 12, 14, 12, 0, tzinfo=dt.timezone.utc)
    monkeypatch.setenv("REMITWATCH_REPORT_EVERY_DAYS", "3")
    assert report.report_due("2026-12-11T13:00:00+00:00", "2026-12-11", "2026-12-14", now=now) is False   # 2 days 23 hours
    assert report.report_due("2026-12-11T11:00:00+00:00", "2026-12-11", "2026-12-14", now=now) is True
    monkeypatch.setenv("REMITWATCH_REPORT_EVERY_DAYS", "0")
    assert report.report_due("2026-12-14T11:59:00+00:00", "2026-12-14", "2026-12-14", now=now) is True


def test_on_vercel_the_first_press_of_a_week_earlier_than_last_weeks_email_sends_that_weeks_email(tmp_path, monkeypatch):
    """The practice presses Run the analysis now once a week, as docs/VERCEL_SETUP.md asks. Week 2026-W50's press (Monday
    Dec 7) has its email wait for the tidy run's audit and go out with the week's figure. Week 2026-W51's only press comes
    earlier in its week than last week's email went out (by the clock, 6 days and 23 hours later): the tidy run audits W51,
    and its email goes out with W51's figure. A 7-day clock sent none that week, and the next email two weeks after the
    last."""
    from remitwatch import cloud
    from tests.test_cloud import DATA, visits_with_downcodes, write_remits
    from tests.test_hook_review import _chain
    root, client, state = _box(tmp_path, monkeypatch)
    monkeypatch.setenv("REMITWATCH_MODE", "serverless")
    monkeypatch.delenv("REMITWATCH_REPORT_EVERY_DAYS", raising=False)
    assert sc.audit_due is REAL_AUDIT_DUE
    write_remits(root / DATA, visits_with_downcodes())
    _pin(monkeypatch, "2026-12-07")
    runs = _chain(state, client)
    assert "self_audit" in runs[-1] and "report_emailed" in runs[-1], [(r.get("trigger"), r.get("report_waits")) for r in runs]
    names = _reports(state)
    assert len(names) == 1 and "Dec 7, 2026" in _section(state.get(names[0]).decode())
    state.delete_many(names)
    # last week's email went out later in its week than this week's press comes (the clock is the wall clock: the mark
    # is moved back instead)
    marks = cloud._read_json(state, cloud.MARKS)
    marks["last_report"] = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=7) + dt.timedelta(minutes=30)).isoformat(
        timespec="seconds")
    cloud._write_json(state, cloud.MARKS, marks)
    _pin(monkeypatch, "2026-12-14")
    runs = _chain(state, client)
    assert [r.get("trigger") for r in runs if "self_audit" in r] == ["tidy"]       # W51 is audited by the press's tidy run
    names = _reports(state)
    assert len(names) == 1, [(r.get("trigger"), r.get("report_waits"), "report_emailed" in r) for r in runs]
    said = _section(state.get(names[0]).decode())
    assert "Not measured" not in said and "Dec 14, 2026" in said, said
    assert cloud._read_json(state, cloud.MARKS)["last_report_day"] == "2026-12-14"
    # a later press that week sends none again
    state.delete_many(names)
    _pin(monkeypatch, "2026-12-17")
    _chain(state, client)
    assert _reports(state) == []


def test_on_a_server_the_first_cycle_of_a_week_earlier_than_last_weeks_email_sends_that_weeks_email(tmp_path, monkeypatch):
    """The same on a server, whose cycles send the email when it is due (report=None): Monday Dec 7's cycle audits and
    emails; the next Monday's first cycle comes earlier in the day than last week's email went out, audits W51 and emails
    its figure."""
    from remitwatch import pipeline
    from tests.test_hooks import _db, _feed
    monkeypatch.delenv("REMITWATCH_REPORT_EVERY_DAYS", raising=False)
    db = _db(tmp_path)
    _pin(monkeypatch, "2026-12-07")
    out = pipeline.run_cycle(db, sync=False, local=_feed(tmp_path), email=False, report=None, report_dir=str(tmp_path / "r1"),
                             log=lambda *a: None)
    assert "self_audit" in out and out.get("report"), sorted(out)
    conn = sqlite3.connect(db)
    try:
        moved = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=7) + dt.timedelta(minutes=30)).isoformat(timespec="seconds")
        conn.execute("UPDATE meta SET value = ? WHERE key = 'pipeline:last_report'", (moved,))
        conn.commit()
    finally:
        conn.close()
    _pin(monkeypatch, "2026-12-14")
    out = pipeline.run_cycle(db, sync=False, email=False, report=None, report_dir=str(tmp_path / "r2"), log=lambda *a: None)
    assert "self_audit" in out and out.get("report"), sorted(out)
    said = _section(open(out["report"], encoding="utf-8").read())
    assert "Not measured" not in said and "Dec 14, 2026" in said, said
    _pin(monkeypatch, "2026-12-15")
    out = pipeline.run_cycle(db, sync=False, email=False, report=None, report_dir=str(tmp_path / "r3"), log=lambda *a: None)
    assert "self_audit" not in out and not out.get("report"), sorted(out)        # the week has its audit and its email


# ============================================================================== 2. a new line found mid-week is mailed
def _alerts_now(c, day: str, monkeypatch, sent: list) -> list:
    """The alert engine's run on `day`, then the alert mail (a stand-in for the mail server): what it mailed."""
    from remitwatch import alerts as al
    from remitwatch import report
    al.run_alerts(c, run_id=f"run-{day}", today=day)
    before = len(sent)
    monkeypatch.setattr(report, "email_report", lambda text, subject=None: sent.append((day, subject, text)) or True)
    al.notify(c, log=lambda *a: None)
    c.row_factory = sqlite3.Row
    return sent[before:]


def test_a_new_line_a_by_hand_audit_finds_mid_week_is_mailed_and_a_rerun_finding_nothing_new_is_not(kind, monkeypatch):
    """Decision 9: every new gap raises AUDIT_GAPS. W49 audits with one gap; W50's weekly audit (Monday Dec 7) finds a new
    gap and its alert (keyed by the week) is mailed, then acknowledged. On Wednesday a new denial arrives and the Data tab's
    Run the self-audit now finds it: the week's alert names a line its mail did not, so it is new again and mailed. A
    rerun on Thursday finding nothing new leaves it as mailed."""
    c = kind.conn
    usual(c)
    denial(c, 9, svc="2026-09-10")                      # W49's gap
    audit(c, "2026-11-30")
    denial(c, 1)                                        # new in W50
    kind.reopen()
    c = kind.conn
    a = audit(c, "2026-12-07")
    assert a["new_gaps_n"] == 1 and a["alert"]
    sent: list = []
    assert any("self-audit" in (m[2] or "") for m in _alerts_now(c, "2026-12-07", monkeypatch, sent))
    c.execute("UPDATE alerts SET status = 'acknowledged', acknowledged_at = '2026-12-07T18:00:00+00:00' WHERE kind = 'AUDIT_GAPS'")
    c.commit()
    denial(c, 2)                                        # arrives mid-week
    kind.reopen()
    c = kind.conn
    b = audit(c, "2026-12-09", why="on demand")
    assert b["new_gaps_n"] == 2 and b["alert"]
    mailed = _alerts_now(c, "2026-12-09", monkeypatch, sent)
    assert len(mailed) == 1 and "found 2 new lines" in mailed[0][2], mailed
    st = c.execute("SELECT status, notified_at IS NOT NULL FROM alerts WHERE kind = 'AUDIT_GAPS'").fetchall()
    assert [tuple(r) for r in st] == [("new", 1)], [tuple(r) for r in st]
    audit(c, "2026-12-10", why="by hand")               # nothing new since Wednesday's
    assert _alerts_now(c, "2026-12-10", monkeypatch, sent) == []
    nxt = audit(c, "2026-12-14")                        # W51: counted against the newest audit of W50
    assert nxt["new_gaps_n"] == 0


def test_a_second_on_demand_audit_the_same_day_mails_the_line_only_it_found(kind, monkeypatch):
    """W49 audits; Monday's weekly audit finds a new gap, mailed. Wednesday's Run the self-audit now finds a second, mailed
    again. Later that Wednesday another denial arrives and the owner presses Run the self-audit now again: the same day and
    the same reason, so the same audit id. Its third new line is mailed; a third press finding nothing new mails nothing."""
    c = kind.conn
    usual(c)
    denial(c, 9, svc="2026-09-10")
    audit(c, "2026-11-30")
    denial(c, 1)
    kind.reopen()
    c = kind.conn
    audit(c, "2026-12-07")
    sent: list = []
    assert len(_alerts_now(c, "2026-12-07", monkeypatch, sent)) == 1
    denial(c, 2)
    kind.reopen()
    c = kind.conn
    b = audit(c, "2026-12-09", why="on demand")
    assert b["new_gaps_n"] == 2
    got = _alerts_now(c, "2026-12-09", monkeypatch, sent)
    assert len(got) == 1 and "found 2 new lines" in got[0][2], got
    denial(c, 3)
    kind.reopen()
    c = kind.conn
    b2 = audit(c, "2026-12-09", why="on demand")
    assert b2["new_gaps_n"] == 3 and b2["audit_id"] == b["audit_id"] and b2["mail_gaps"] != b["mail_gaps"]
    got = _alerts_now(c, "2026-12-09", monkeypatch, sent)
    assert len(got) == 1 and "found 3 new lines" in got[0][2], got
    b3 = audit(c, "2026-12-09", why="on demand")      # nothing new since the press before
    assert b3["mail_gaps"] == b2["mail_gaps"]
    assert _alerts_now(c, "2026-12-09", monkeypatch, sent) == []


def _edit(state, fn) -> None:
    """Change the site's store image between runs, as a new remittance would (the test's own rows)."""
    from remitwatch import cloud
    from remitwatch.detect import ensure_schema
    store, _existed = cloud.load_raw(state)
    ensure_schema(store.conn)
    fn(store.conn)
    cloud.save_raw(state, store, lambda *a: None)
    store.close()


@pytest.mark.parametrize("marks", ["kept", "cleared"])
def test_on_vercel_a_new_line_an_on_demand_audit_finds_mid_week_is_mailed(tmp_path, monkeypatch, marks):
    """W49 audits one gap (Nov 30). W50's first press (Mon Dec 7) audits a new gap; the week's AUDIT_GAPS alert is mailed.
    On Wed Dec 9 a new gap appears and the Data tab's Run the self-audit now is journaled: the press applies it, the audit
    finds a line the Monday mail did not name, and the week's alert is mailed again. The run puts back the record of what
    was mailed (kept outside the store) right after the alert engine runs: it must not mark the alert mailed again
    ('cleared': with no record the alert is mailed, as it always was). The gaps are credits a stand-in rule finds, one more
    each time the test adds one."""
    from remitwatch import cloud, report
    from tests.test_cloud import DATA
    from tests.test_hook_review import _chain
    root, client, state = _box(tmp_path, monkeypatch)
    (root / DATA).mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("REMITWATCH_MODE", "serverless")
    assert sc.audit_due is REAL_AUDIT_DUE
    sent: list = []
    monkeypatch.setattr(report, "email_report", lambda text, subject=None: sent.append((subject, text)) or True)

    def credits(facts, idx):
        r = facts.conn.execute("SELECT value FROM meta WHERE key = 'test:credits'").fetchone()
        return [{"key": f"{sc.CREDIT_KEY}{900 + i}", "category": "credit_owed_back", "reason": "credit_balance",
                 "payer_group": "Testcare Health", "month": "2026-07", "cents": 4500, "deadline": None, "held": None}
                for i in range(int(r[0]) if r else 0)]
    monkeypatch.setattr(sc, "_cov_credits", credits)

    def gaps_now(n: int):
        return lambda c: (c.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('test:credits', ?)", (str(n),)), c.commit())

    def press(day: str) -> dict:
        """One press and its chain (the tidy run audits); the runs' outcomes merged."""
        _pin(monkeypatch, day)
        runs = _chain(state, client, run=lambda **kw: cloud.run_cloud_cycle(state, client, email=True, log=lambda *a: None, **kw))
        merged: dict = {}
        for r in runs:
            merged.update(r)
        return merged

    def audit_mails(since: int = 0) -> list:
        return [x for x in sent[since:] if str(x[0] or "").startswith("RemitWatch alert") and "The weekly self-audit found" in (x[1] or "")]

    _edit(state, lambda c: (usual(c), gaps_now(1)(c)))
    assert "self_audit" in press("2026-11-30")
    _edit(state, gaps_now(2))
    assert "self_audit" in press("2026-12-07")
    assert len(audit_mails()) == 1 and "found 1 credit" in audit_mails()[0][1], [x[1][:400] for x in sent]
    assert len(next(iter(cloud._read_json(state, cloud.MARKS)["alerts"].values()))) == 3     # the alert's 'mail' figure kept
    _edit(state, gaps_now(3))
    cloud.record_action(state, {"kind": "selfcheck_request", "what": "audit", "user": "owner@example.test"})
    if marks == "cleared":
        m = cloud._read_json(state, cloud.MARKS)
        m["alerts"] = {}
        cloud._write_json(state, cloud.MARKS, m)
    before = len(sent)
    wed = press("2026-12-09")
    assert wed.get("actions_folded") == 1, sorted(wed)
    conn = cloud.load_raw(state)[0].conn
    la = sc.meta_get(conn, sc.K_AUDIT)["latest"]
    assert la["why"] == "on demand" and la["new_big_gaps"] == 2, (la["why"], la["new_big_gaps"], la.get("mail_gaps"))
    assert len(audit_mails(before)) == 1 and "found 2 credits" in audit_mails(before)[0][1], [x[1][:300] for x in sent[before:]]
    # a press the next day finding nothing new mails nothing (the record put back holds the alert as mailed)
    before = len(sent)
    press("2026-12-10")
    assert audit_mails(before) == []


# ============================================================================== 3. one day per run, across Sunday midnight
def test_a_server_cycle_that_crosses_sunday_midnight_emails_the_week_it_checked(tmp_path, monkeypatch):
    """A cycle starts at 11:59 PM Eastern on Sunday Dec 13 (2026-W50, audited Monday) and builds its email after midnight.
    It reads its day once: the audit check, the email's "this week" and the figure are W50's, never "Not measured this
    week". The next cycle (Monday, W51) audits W51 and its email carries W51's figure."""
    from remitwatch import pipeline, results, runtime
    from tests.test_hooks import _db, _feed
    monkeypatch.delenv("REMITWATCH_REPORT_EVERY_DAYS", raising=False)
    db = _db(tmp_path)
    _pin(monkeypatch, "2026-12-07")
    pipeline.run_cycle(db, sync=False, local=_feed(tmp_path), email=False, report=False, log=lambda *a: None)
    clock = {"t": dt.datetime.fromisoformat("2026-12-14T04:59:00+00:00")}       # 11:59 PM Eastern, Sunday Dec 13
    monkeypatch.setattr(runtime, "_utc_now", lambda: clock["t"])
    real = results.refresh

    def slow_refresh(*a, **k):                  # the Results figures take a minute on a large store
        out = real(*a, **k)
        clock["t"] = dt.datetime.fromisoformat("2026-12-14T05:00:30+00:00")
        return out
    monkeypatch.setattr(results, "refresh", slow_refresh)
    out = pipeline.run_cycle(db, sync=False, email=False, report=True, report_dir=str(tmp_path / "r1"), log=lambda *a: None)
    monkeypatch.setattr(results, "refresh", real)
    assert "self_audit" not in out
    said = _section(open(out["report"], encoding="utf-8").read()).strip()
    assert not said.startswith("Not measured") and "Dec 7, 2026" in said, said
    nxt = pipeline.run_cycle(db, sync=False, email=False, report=None, report_dir=str(tmp_path / "r2"), log=lambda *a: None)
    assert "self_audit" in nxt and nxt.get("report"), sorted(nxt)
    said = _section(open(nxt["report"], encoding="utf-8").read()).strip()
    assert not said.startswith("Not measured") and "Dec 14, 2026" in said, said


def test_an_audit_the_data_tab_asked_for_counts_for_the_runs_own_day(kind, monkeypatch):
    """Vercel: the Data tab's Run the self-audit now is a journal entry the next run applies. A run that started on Sunday
    Dec 13 (2026-W50) and applies it after midnight makes W50's audit, the week its own check and email read."""
    from remitwatch import cloud
    usual(kind.conn)
    denial(kind.conn, 1)
    _pin(monkeypatch, "2026-12-14", "05:10:00")                   # 12:10 AM Eastern on Monday Dec 14
    done, left, _wrote = cloud.apply_actions(kind.conn, [("actions/20261214T051000Z-a1", {"kind": "selfcheck_request",
                                                                                           "what": "audit"})], today="2026-12-13")
    assert done and not left
    assert [r[0] for r in kind.conn.execute("SELECT today FROM selfcheck_audits")] == ["2026-12-13"]


def test_a_press_whose_saves_cross_sunday_midnight_emails_the_week_it_checked(tmp_path, monkeypatch):
    """Vercel: W50 audited on Monday Dec 7 by a run that sent no email (its weekly email last went out in W49). A press at
    11:58 PM Eastern on Sunday Dec 13 whose saves end after midnight reads its day once: the audit check finds W50 audited,
    and the email it sends carries W50's figure, never "Not measured this week". Every email of the chain carries the
    figure of its own run's week."""
    from remitwatch import cloud, runtime
    from tests.test_cloud import DATA, visits_with_downcodes, write_remits
    from tests.test_hook_review import _chain
    root, client, state = _box(tmp_path, monkeypatch)
    monkeypatch.setenv("REMITWATCH_MODE", "serverless")
    monkeypatch.delenv("REMITWATCH_REPORT_EVERY_DAYS", raising=False)
    write_remits(root / DATA, visits_with_downcodes())
    _pin(monkeypatch, "2026-12-07")
    _chain(state, client)
    state.delete_many(_reports(state))
    marks = cloud._read_json(state, cloud.MARKS)
    marks["last_report"], marks["last_report_day"] = "2026-11-30T22:00:00+00:00", "2026-11-30"
    cloud._write_json(state, cloud.MARKS, marks)
    # 11:58 PM Eastern on Sunday Dec 13 is 04:58 UTC on Dec 14; the saves end at 00:00:30 Eastern on Monday
    clock = {"t": dt.datetime.fromisoformat("2026-12-14T04:58:00+00:00")}
    monkeypatch.setattr(runtime, "_utc_now", lambda: clock["t"])
    real_save = cloud.save_serving

    def slow_save(state_, conn):
        out = real_save(state_, conn)
        if clock["t"] < dt.datetime.fromisoformat("2026-12-14T05:00:30+00:00"):
            clock["t"] = dt.datetime.fromisoformat("2026-12-14T05:00:30+00:00")
        return out
    monkeypatch.setattr(cloud, "save_serving", slow_save)
    runs = _chain(state, client)
    names = _reports(state)
    assert names, [(r.get("trigger"), r.get("report_waits")) for r in runs]
    first = _section(state.get(names[0]).decode()).strip()
    assert not first.startswith("Not measured") and "Dec 7, 2026" in first, first
    for n in names:
        said = _section(state.get(n).decode()).strip()
        assert not said.startswith("Not measured this week"), (n, said)
