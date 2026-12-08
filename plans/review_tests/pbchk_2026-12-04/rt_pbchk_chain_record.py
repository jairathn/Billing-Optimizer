"""A put-back must never take away a day of real work that stood among the item's days just before the report it puts
back, when that report stood on an earlier one.

Biller One reports a denial "Already worked, waiting on the payer" on Monday May 11. On Friday May 15 Biller Two calls the
payer and notes it in EMA ("05/15 ..."); the A/R exported that day holds the note and the run of May 15 keeps May 15 among
the item's days of work. That afternoon Biller Two reports the item "Already worked, waiting on the payer" again: the item
was in Waiting on Biller One's report, so the new report stands on it (mistakes.apply_report) and its record of the days
just before it holds May 15. The next A/R holds only the line's newer note. Put back after that, the item must keep May 15:
it was a day of work before the report that is put back (the report took nothing from it), and no rule can give it back
later (the A/R no longer shows the note).

Every patient, claim, payer, person and amount is invented (the builders of tests/test_ema_wiring.py and
tests/ema_fixtures.py, the helpers of tests/test_putback_keeps_work_days.py). Both store kinds.
"""
from __future__ import annotations

import json

import pytest

from remitwatch import mistakes
import os  # noqa: E402
import sys  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # the check's sibling file
from rt_pbchk_note_gone import _ar_pull  # noqa: E402
from tests.test_putback_keeps_work_days import REPORT_DAY, _ar_item, _days, _record, _report_waiting
from tests.test_results import _env  # noqa: F401  (the practice in US Eastern time)
from tests.test_rv_e4_undo_work import TWO


@pytest.mark.parametrize("kind", ["file", "compact"])
def test_a_put_back_keeps_a_day_in_its_own_reports_record_when_it_stood_on_an_earlier_report(tmp_path, monkeypatch, kind):
    from tests.test_states import D
    s, lg, fid = _ar_item(tmp_path, monkeypatch, kind)
    try:
        c = s.conn
        _report_waiting(c, fid)                                     # Biller One, May 11
        _ar_pull(s, lg, tmp_path, "05/15 called the payer, claim reprocessing, allow 30 days", D(2026, 5, 15), "2026-05-15", 98,
                 D(2026, 5, 15))
        assert "2026-05-15" in _days(c, fid), _days(c, fid)
        seen = c.execute("SELECT status FROM findings WHERE finding_id=?", (fid,)).fetchone()[0]
        assert mistakes.apply_report(c, {"finding_id": fid, "reason": "worked_waiting", "note": "Invented note", "actor": TWO,
                                         "at": "2026-05-15T20:00:00+00:00", "seen": seen})
        c.commit()
        first, second = _record(c, fid)
        assert "2026-05-15" in json.loads(second), (first, second)   # a day of work just before Biller Two's report
        _ar_pull(s, lg, tmp_path, "05/19 called the payer again, still reprocessing", D(2026, 5, 19), "2026-05-20", 97,
                 D(2026, 5, 19))
        before = _days(c, fid)
        assert "2026-05-15" in before, before
        assert mistakes.apply_undo(c, {"finding_id": fid, "actor": TWO, "at": "2026-05-20T16:00:00+00:00"})
        c.commit()
        assert c.execute("SELECT status FROM findings WHERE finding_id=?", (fid,)).fetchone()[0] == "open"
        after = _days(c, fid)
        assert REPORT_DAY not in after, after                       # Biller One's Sent alone gave May 11: it goes
        assert "2026-05-15" in after, ("the put-back took away a day of work its own report's record kept", before, after)
    finally:
        lg.close()
        s.close()
