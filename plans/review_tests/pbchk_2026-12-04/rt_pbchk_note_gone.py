"""A put-back must never take away a day of real work: a note of the report's day that a run read after the report, and
that the A/R no longer holds when the item is put back.

The A/R keeps only a line's newest note (ema_ar holds the newest snapshot only). A biller calls the payer on Monday, writes
the note in EMA and reports the item "Already worked, waiting on the payer" the same Monday. The next A/R shows that note
and a run keeps Monday among the item's days of work (detect.merge_work_days). A week later the next A/R holds a newer
note for the line, so the Monday note is gone from every file. Put back after that, the item must keep Monday: a run read
real work on it. The report's record (days before the report) does not have it, and the evidence on file no longer gives
it, so a rule built only from those two takes it away for good (no later run can give it back).

Every patient, claim, payer, person and amount is invented (the builders of tests/test_ema_wiring.py and
tests/ema_fixtures.py, the helpers of tests/test_putback_keeps_work_days.py). Both store kinds.
"""
from __future__ import annotations

import pytest

from remitwatch import mistakes, results
from tests.test_putback_keeps_work_days import REPORT_DAY, _ar_item, _days, _report_waiting
from tests.test_results import _env  # noqa: F401  (the practice in US Eastern time)
from tests.test_rv_e4_undo_work import ONE


def _ar_pull(s, lg, tmp_path, note: str, aging, today: str, link: int, posted) -> None:
    """An A/R pull (aging `aging`) that holds only the line's newest note, read by the run of `today`."""
    from tests import ema_fixtures as F
    from tests import test_ema_wiring as W
    ar = [F.ar_row(claim=F.claim_id(1), link=F.link_no(1), status="Denied", denial=150, current=150, aging=aging,
                   svc=W.SVC, note=note)]
    W.load(s, lg, tmp_path, [W.charge(F.link_no(link), cpt="99212", patient=3, svc=W.D(2026, 3, 21), posted=posted,
                                      status="Payment Pending")], ar)
    W.run(s, today=today)


@pytest.mark.parametrize("kind", ["file", "compact"])
def test_a_put_back_keeps_the_day_of_a_note_read_after_the_report_once_the_ar_moved_on(tmp_path, monkeypatch, kind):
    """Monday May 11: Biller One calls the payer, notes it in EMA ("05/11 ...") and reports the denial "Already worked,
    waiting on the payer". The run of May 15 reads the A/R that holds the May 11 note: May 11 is a day of work (the note,
    not only the report's Sent). The run of May 20 reads the next A/R, which holds only the line's newer note (May 18).
    Put back on May 20, the item keeps May 11, and the scoreboard still counts it worked that week."""
    from tests.test_states import D
    from tests.test_scoreboard_year import weeks_of
    s, lg, fid = _ar_item(tmp_path, monkeypatch, kind)
    try:
        c = s.conn
        _report_waiting(c, fid)
        _ar_pull(s, lg, tmp_path, "05/11 called the payer, sent a corrected claim", D(2026, 5, 12), "2026-05-15", 98, D(2026, 5, 12))
        assert REPORT_DAY in _days(c, fid), _days(c, fid)
        _ar_pull(s, lg, tmp_path, "05/18 called the payer again, reprocessing, allow 30 days", D(2026, 5, 19), "2026-05-20", 97,
                 D(2026, 5, 19))
        before = _days(c, fid)
        assert {"2026-04-20", REPORT_DAY, "2026-05-18"} <= set(before), before
        assert weeks_of(results.scoreboard(c, "2026-05-20"))["2026-05-11"]["worked_n"] == 1
        assert mistakes.apply_undo(c, {"finding_id": fid, "actor": ONE, "at": "2026-05-20T16:00:00+00:00"})
        c.commit()
        assert c.execute("SELECT status FROM findings WHERE finding_id=?", (fid,)).fetchone()[0] == "open"
        assert REPORT_DAY in _days(c, fid), ("the put-back took away the day of a note a run read after the report", before,
                                             _days(c, fid), weeks_of(results.scoreboard(c, "2026-05-20"))["2026-05-11"]["worked_n"])
        assert weeks_of(results.scoreboard(c, "2026-05-20"))["2026-05-11"]["worked_n"] == 1
    finally:
        lg.close()
        s.close()
