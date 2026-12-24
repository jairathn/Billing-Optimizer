"""The day a biller set in EMA to come back to a claim is theirs, also when the deadline is near.

The read of every listed claim, 24 Dec 2026: a visit refused as part of a surgery, with a billing note about its appeal
whose own date nobody knows and a follow-up date six weeks ahead in EMA. The wait after work of unknown date is cut to two
weeks before the deadline, so the page called the item overdue on the day it was first seen, before the biller's own day.
"""
from __future__ import annotations

import pytest

from remitwatch import states


@pytest.mark.parametrize("follow,ema,want", [
    ("2026-06-30", "2026-06-10", "2026-06-10"),       # the biller's own day, after the cut and before the wait's end: theirs
    ("2026-06-30", "2026-06-30", "2026-06-30"),       # the wait runs to it: as before
    ("2026-06-30", "2026-04-20", "2026-05-06"),       # their day came before the cut: the cut decides, as before
    ("2026-06-30", None, "2026-05-06"),
    ("2026-04-30", "2026-04-20", "2026-04-30")])      # nothing to cut
def test_a_wait_is_cut_before_the_deadline_but_never_before_the_billers_own_day(follow, ema, want):
    assert states.margin_cap(follow, "2026-04-01", "2026-05-20", ema) == want


def test_the_work_of_unknown_date_keeps_the_billers_day_however_near_the_deadline():
    assert states.margin_cap("2026-07-30", "2026-05-15", "2026-05-20", "2026-07-10") == "2026-07-10"
    assert states.margin_cap("2026-07-30", "2026-05-15", "2026-05-20", None) == "2026-05-15"
