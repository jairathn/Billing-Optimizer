"""
Money on the table, the review's finding 4: the weekly self-audit's cadence is the ISO week (selfcheck.audit_due), the week
every page and the weekly email read (money_table's this_week). A server audits in the first cycle of each ISO week; on
Vercel the first press of a week has its weekly email wait for the chain's tidy run, which audits, and a later press that
week sends it at once. "Not measured this week" is said only when no audit of the week exists, across a year's end (ISO
weeks 52, 53 and 1) and on a leap day.

Invented data only (tests/test_selfcheck.py's builders, tests/test_runlog.py's feed, tests/test_cloud.py's remittances).
"""
from __future__ import annotations

import datetime as dt
import os
import sqlite3
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import selfcheck as sc  # noqa: E402
from tests.test_money_table import REAL_AUDIT_DUE, _box, _env, kind  # noqa: E402,F401


def _pin(monkeypatch, day: str) -> None:
    """The practice's day every run counts from (runtime._utc_now)."""
    from remitwatch import runtime
    monkeypatch.setattr(runtime, "_utc_now", lambda: dt.datetime.fromisoformat(day + "T17:00:00+00:00"))


def _section(text: str) -> str:
    return text.split("## Money on the table", 1)[1].split("##", 1)[0]


# ============================================================================== the rule: one audit per ISO week
STEPS = [
    # (the audit's day, why, {a day: the audit due on it?}): a Wednesday of 2026-W49 and the Monday after it
    ("2026-12-02", "weekly", {"2026-12-02": False, "2026-12-06": False, "2026-12-07": True}),
    # a run by hand on the Friday of 2026-W50 counts for its week, the days before it in the week too
    ("2026-12-11", "by hand", {"2026-12-07": False, "2026-12-13": False, "2026-12-14": True}),
    # 2026 has 53 ISO weeks: Mon Dec 28, 2026 to Sun Jan 3, 2027 is 2026-W53; Mon Jan 4, 2027 starts 2027-W01
    ("2026-12-28", "weekly", {"2027-01-01": False, "2027-01-03": False, "2027-01-04": True}),
    # 2027 has 52: Mon Dec 27, 2027 to Sun Jan 2, 2028 is 2027-W52; Mon Jan 3, 2028 starts 2028-W01
    ("2027-12-31", "weekly", {"2027-12-27": False, "2028-01-02": False, "2028-01-03": True}),
    # a leap day: Tue Feb 29, 2028 is in 2028-W09 (Mon Feb 28 to Sun Mar 5)
    ("2028-02-29", "on demand", {"2028-02-28": False, "2028-03-05": False, "2028-03-06": True}),
]


def test_the_weekly_audit_is_due_once_per_iso_week_and_the_pages_read_the_same_week(kind):
    c = kind.conn
    assert sc.audit_due(c, "2026-12-02")                        # no audit yet
    for day, why, checks in STEPS:
        sc.self_audit(c, today=day, force=True, why=why)
        for d, due in checks.items():
            assert sc.audit_due(c, d) is due, (day, d)
            t = sc.money_table(c, d)
            # the schedule and the words never disagree: "Not measured this week" only when no audit of the week exists
            assert t["this_week"] is (not due), (day, d)
            assert t["words"]["head"].startswith("Not measured this week") is due, (day, d, t["words"]["head"])
            assert t["words"]["today"].startswith("Money on the table: not measured this week") is due, (day, d)
    assert sc.self_audit(c, today="2028-03-02")["skipped"] == "done this week"
    assert sc.self_audit(c, today="2028-03-06").get("skipped") is None
    assert sc._week_of("2027-01-03") == "2026-W53" and sc._week_of("2028-01-02") == "2027-W52"


# ============================================================================== the server: the first cycle of each week
@pytest.mark.parametrize("first, same_week, next_week", [
    ("2026-12-02", "2026-12-06", "2026-12-07"),         # Wednesday, Sunday, Monday
    ("2026-12-31", "2027-01-03", "2027-01-04"),         # 2026-W53 across the new year, then 2027-W01
    ("2027-12-29", "2028-01-02", "2028-01-03"),         # 2027-W52, then 2028-W01
    ("2028-02-28", "2028-02-29", "2028-03-06"),         # a leap day in 2028-W09
])
def test_the_server_audits_in_the_first_cycle_of_each_iso_week_and_its_email_carries_that_weeks_figure(
        tmp_path, monkeypatch, first, same_week, next_week):
    """The review's case among them: the audit ran on Wednesday Dec 2 (2026-W49); the report goes on Monday Dec 7
    (2026-W50). The first cycle of the week audits, so the email carries this week's figure, never "Not measured this
    week" while the audit is on its schedule."""
    from remitwatch import pipeline
    from tests.test_hooks import _db, _feed
    db = _db(tmp_path)
    _pin(monkeypatch, first)
    out = pipeline.run_cycle(db, sync=False, local=_feed(tmp_path), email=False, report=False, log=lambda *a: None)
    assert "self_audit" in out
    _pin(monkeypatch, same_week)
    out = pipeline.run_cycle(db, sync=False, email=False, report=True, report_dir=str(tmp_path / "r1"), log=lambda *a: None)
    assert "self_audit" not in out                              # once per ISO week
    said = _section(open(out["report"], encoding="utf-8").read())
    assert "Not measured this week" not in said and sc._day_long(first) in said, said
    _pin(monkeypatch, next_week)
    out = pipeline.run_cycle(db, sync=False, email=False, report=True, report_dir=str(tmp_path / "r2"), log=lambda *a: None)
    assert "self_audit" in out                                  # the first cycle of the next ISO week
    said = _section(open(out["report"], encoding="utf-8").read())
    assert "Not measured this week" not in said and sc._day_long(next_week) in said, said
    conn = sqlite3.connect(db)
    try:
        assert not sc.audit_due(conn, next_week) and sc.money_table(conn, next_week)["this_week"] is True
        assert [r[0] for r in conn.execute("SELECT today FROM selfcheck_audits ORDER BY today")] == [first, next_week]
    finally:
        conn.close()


# ============================================================================== Vercel: the first press of a week waits
@pytest.mark.parametrize("before, first, later", [
    ("2026-12-02", "2026-12-07", "2026-12-10"),         # the review's case: Wednesday of 2026-W49, then W50's Monday and Thursday
    ("2026-12-30", "2027-01-04", "2027-01-07"),         # 2026-W53, then 2027-W01 across the new year
])
def test_on_vercel_the_first_press_of_a_week_waits_for_its_audit_and_a_later_press_that_week_does_not(
        tmp_path, monkeypatch, before, first, later):
    """The last audit was the tidy run of a Wednesday press. The first press of the next ISO week (five days later) has
    its weekly email wait for the chain's tidy run, which audits, so the email carries this week's figure, never "Not
    measured this week" while the audit is on its schedule. A later press of the same week (the email due again) finds the
    week audited: the email goes with that press, at once, with the week's figure."""
    from tests.test_cloud import DATA, raw_conn, visits_with_downcodes, write_remits
    from tests.test_hook_review import _chain
    root, client, state = _box(tmp_path, monkeypatch)
    assert sc.audit_due is REAL_AUDIT_DUE
    write_remits(root / DATA, visits_with_downcodes())

    def press(day: str) -> tuple[list[dict], str]:
        """A press on `day` and its chain; the money section of the weekly report it sent (the reports are cleared after)."""
        _pin(monkeypatch, day)
        runs = _chain(state, client)
        names = [m["name"] for m in state.list("reports")]
        assert len(names) == 1, (day, names)
        said = _section(state.get(names[0]).decode())
        state.delete_many(names)
        return runs, said

    runs, said = press(before)
    assert "self_audit" in runs[-1] and "Not measured" not in said
    monkeypatch.setenv("REMITWATCH_REPORT_EVERY_DAYS", "0")      # the weekly email is due at every press from here
    runs, said = press(first)
    assert runs[0].get("report_waits") == "audit" and "report_emailed" not in runs[0], runs[0].get("report_waits")
    assert runs[-1]["trigger"] == "tidy" and "self_audit" in runs[-1] and "report_emailed" in runs[-1]
    assert "Not measured this week" not in said and sc._day_long(first) in said, said
    runs, said = press(later)
    assert "report_waits" not in runs[0] and "report_emailed" in runs[0], runs[0].get("report_waits")
    assert not any("self_audit" in r for r in runs)              # the week is audited: no second audit
    assert "Not measured this week" not in said and sc._day_long(first) in said, said
    conn = raw_conn(state)
    try:
        assert [r[0] for r in conn.execute("SELECT today FROM selfcheck_audits ORDER BY today")] == [before, first]
        assert not sc.audit_due(conn, later) and sc.money_table(conn, later)["this_week"] is True
    finally:
        conn.close()


def test_on_vercel_the_words_say_not_measured_only_when_the_week_has_no_audit(kind, monkeypatch):
    """The review's Vercel case: the last audit was the tidy run of Wednesday Dec 2. On Monday Dec 7 the audit is due (this
    ISO week has none), so the press's email waits for it; the words that day say the week is not measured yet. Once the
    tidy run has audited, every page and the email say the figure."""
    from remitwatch import report
    from tests.test_money_table import audit, world
    monkeypatch.setenv("REMITWATCH_MODE", "serverless")
    world(kind.conn)
    audit(kind.conn, "2026-12-02")
    assert sc.audit_due(kind.conn, "2026-12-07")
    assert report.table_section(kind.store, "2026-12-07")[1].startswith("Not measured this week")
    audit(kind.conn, "2026-12-07")
    lines = report.table_section(kind.store, "2026-12-10")
    assert not sc.audit_due(kind.conn, "2026-12-10") and not any(x.startswith("Not measured") for x in lines), lines[:2]
    assert "Dec 7, 2026" in lines[1]
