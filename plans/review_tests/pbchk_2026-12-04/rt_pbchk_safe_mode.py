"""Safe mode must keep what a put-back saved while the held run ran: the report's day it took away stays away.

A run takes its copy of the findings before it saves (selfcheck.begin_detection: temp.sc_before). A person puts an item
back on the list while that run is going: the put-back takes back the report's Sent and the day a run had read from it
(mistakes._take_back). The run's self-checks then hold it: safe mode puts every item back as the copy had it (selfcheck._hold
restores every column, the days of work too) and then every change a person made since (selfcheck._reapply_person_changes:
for a put-back, the status and state its Undo line keeps). The days of work are not among those, so the report's day comes
back, and no later run takes it away again (detect.merge_work_days keeps every day): the scoreboard counts the item worked
that week for good, on a day nobody worked it.

Every patient, claim, payer, person and amount is invented (the builders of tests/test_ema_wiring.py and
tests/ema_fixtures.py, the helpers of tests/test_putback_keeps_work_days.py). Both store kinds.
"""
from __future__ import annotations

import pytest

from remitwatch import mistakes, selfcheck
from tests.test_putback_keeps_work_days import BACK_AT, REPORT_DAY, _ar_item, _days, _next_ar, _report_waiting
from tests.test_results import _env  # noqa: F401  (the practice in US Eastern time)
from tests.test_rv_e4_undo_work import ONE


@pytest.mark.parametrize("kind", ["file", "compact"])
def test_safe_mode_keeps_the_day_a_put_back_took_away_while_the_held_run_ran(tmp_path, monkeypatch, kind):
    s, lg, fid = _ar_item(tmp_path, monkeypatch, kind)
    try:
        c = s.conn
        _report_waiting(c, fid)
        _next_ar(s, lg, tmp_path, "05/08 left a voicemail for the payer")     # a run reads the report's Sent: May 11 kept
        assert REPORT_DAY in _days(c, fid)
        # the next run takes its copy of the findings before it saves (selfcheck.begin_detection's statement)
        c.execute(f"CREATE TEMP TABLE {selfcheck.SNAPSHOT} AS SELECT * FROM main.findings")
        since = c.execute("SELECT MAX(id) FROM finding_events").fetchone()[0]
        # while it runs, Biller One puts the item back on the list
        assert mistakes.apply_undo(c, {"finding_id": fid, "actor": ONE, "at": BACK_AT})
        c.commit()
        assert REPORT_DAY not in _days(c, fid)
        status = c.execute("SELECT status FROM findings WHERE finding_id=?", (fid,)).fetchone()[0]
        # the self-checks hold the run: safe mode puts the items back as its copy had them (selfcheck._hold's statements),
        # then every person's change since
        cols = [r[1] for r in c.execute("PRAGMA table_info(findings)")]
        bcols = {r[1] for r in c.execute(f"PRAGMA temp.table_info({selfcheck.SNAPSHOT})")}
        use = [x for x in cols if x in bcols]
        c.execute("DELETE FROM findings")
        c.execute(f"INSERT INTO findings ({', '.join(use)}) SELECT {', '.join(use)} FROM temp.{selfcheck.SNAPSHOT}")
        assert selfcheck._reapply_person_changes(c, since) >= 1
        c.commit()
        assert c.execute("SELECT status FROM findings WHERE finding_id=?", (fid,)).fetchone()[0] == status
        assert REPORT_DAY not in _days(c, fid), ("safe mode brought back the day the put-back took away", _days(c, fid))
    finally:
        lg.close()
        s.close()
