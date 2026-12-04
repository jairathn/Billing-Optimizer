"""Review E-3: the weekly email (report.build_report) counts what is due and what is "still appealable" by status alone:
an item the rules put in Waiting or Done (or Expired, Accepted, Can't be checked) while its status is still To do is
counted as due and appealable, while Work now (the list the email sends the biller to) and Today's step 1 (api._todo_soon
recounts insights' figures by state) leave it out. rv-readers-6 found the expired case; this is the same reader for every
closed state. The DEADLINE alert (alerts.deadline_rule) has the same condition.

Invented data only (tests/test_states.py builders), on the server's file store."""
from __future__ import annotations

import datetime as dt

from remitwatch import report, runtime
from tests.test_results import _env  # noqa: F401  (the practice in US Eastern time)
from tests.test_states import item, new_store

TODAY = "2026-11-30"


def _today(monkeypatch):
    monkeypatch.setattr(runtime, "practice_today",
                        lambda offset=0: (dt.date.fromisoformat(TODAY) + dt.timedelta(days=offset)).isoformat())


def test_the_weekly_emails_due_count_counts_only_work_now(tmp_path, monkeypatch):
    _today(monkeypatch)
    s = new_store(str(tmp_path / "s.sqlite"))
    try:
        # three denials, each still To do, each closing on Dec 4: only W1 is Work now
        for fid, ws in (("W1", "work_now"), ("W2", "waiting"), ("W3", "done")):
            item(s, finding_id=fid, work_state=ws, appeal_deadline="2026-12-04", shortfall_cents=9000)
        text = report.build_report(s)
        due = text.split("## Appeals due in the next 45 days", 1)[1].split("##", 1)[0]
        assert "1 item is due" in due, due
        appealable = text.split("## Open, still appealable, by payer", 1)[1].split("##", 1)[0]
        assert "| 1 | $90 |" in appealable, appealable
    finally:
        s.close()
