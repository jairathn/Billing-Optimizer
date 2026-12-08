"""A put-back of a report an older release made must not take away a day the item's evidence on file still gives.

The older report has no record of the item's days before it (work_days_before is NULL), so the put-back cannot tell a day
the item had before from a day the report's Sent gave. The evidence on file needs no record: once the report's lines are
taken back, a biller's EMA note of the report's day that the A/R still shows is real work on that day
(states.work_days_on_file). The put-back takes that day away anyway, and the scoreboard counts the week short until a
later run that decides the item again (on Vercel, the next press of "Run the analysis now").

Every patient, claim, payer, person and amount is invented (the builders of tests/test_ema_wiring.py and
tests/ema_fixtures.py, the helpers of tests/test_putback_keeps_work_days.py). Both store kinds.
"""
from __future__ import annotations

import pytest

from remitwatch import detect, mistakes, results, states
from tests.test_putback_keeps_work_days import BACK_AT, REPORT_DAY, _ar_item, _days, _next_ar, _record, _report_waiting
from tests.test_results import _env  # noqa: F401  (the practice in US Eastern time)


@pytest.mark.parametrize("kind", ["file", "compact"])
def test_a_put_back_of_an_older_report_keeps_a_day_the_evidence_on_file_gives(tmp_path, monkeypatch, kind):
    from tests.test_scoreboard_year import weeks_of
    s, lg, fid = _ar_item(tmp_path, monkeypatch, kind)
    try:
        c = s.conn
        _report_waiting(c, fid)
        c.execute("ALTER TABLE item_reports DROP COLUMN work_days_before")     # the table as an older release made it
        c.commit()
        detect.ensure_schema(c)
        assert _record(c, fid) == [None]
        _next_ar(s, lg, tmp_path, "05/11 called the payer, sent a corrected claim")
        assert REPORT_DAY in _days(c, fid)
        assert weeks_of(results.scoreboard(c, "2026-05-15"))["2026-05-11"]["worked_n"] == 1
        assert mistakes.apply_undo(c, {"finding_id": fid, "actor": "Biller One", "at": BACK_AT})
        c.commit()
        cur = c.execute("SELECT * FROM findings WHERE finding_id=?", (fid,))
        item = dict(zip([d[0] for d in cur.description], cur.fetchone()))
        on_file = states.work_days_on_file(c, item)
        assert REPORT_DAY in (on_file or []), on_file                   # the note the A/R still shows: real work that day
        assert REPORT_DAY in _days(c, fid), ("the put-back took away a day the evidence on file gives", on_file, _days(c, fid),
                                             weeks_of(results.scoreboard(c, "2026-05-15"))["2026-05-11"]["worked_n"])
    finally:
        lg.close()
        s.close()
