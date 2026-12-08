"""Review E-4: an item the registry recorded as lost to its deadline stays counted in "Lost to deadlines" after the rules
put it back in Work now (the Medicare rule of 30 Nov reopened expired crossovers this way), so the same dollars are lost
and at risk on the same scoreboard, and lost while a biller is asked to work them.

Invented data only (tests/test_results.py builders); both store kinds (tests/test_scoreboard_year.py's fixture)."""
from __future__ import annotations

from remitwatch import results
from tests.test_results import _env, denial, run  # noqa: F401
from tests.test_scoreboard_year import store  # noqa: F401  (the file store and the compact image)


def _state(s, ws, appeal, closes):
    s.conn.execute("UPDATE findings SET work_state=?, appeal_deadline=?, closes_on=? WHERE finding_id='F1'", (ws, appeal, closes))
    s.conn.commit()


def test_an_item_reopened_to_work_now_is_not_counted_lost(store):
    denial(store, 1, appeal_deadline="2026-06-10", closes_on="2026-06-10")
    run(store, today="2026-06-05")                       # Work now: the registry sees it open
    _state(store, "expired", "2026-06-10", "2026-06-10")
    run(store, today="2026-06-12")                       # the window closed unworked: recorded lost ($90, week of Jun 8)
    assert results.scoreboard(store.conn, "2026-06-12")["lost_cents"] == 9000
    # a later analysis finds a window still open (the payer's own appeal, as the Medicare rule found for crossovers) and
    # puts the item back in Work now, its last day Jun 20
    _state(store, "work_now", "2026-06-20", "2026-06-20")
    run(store, today="2026-06-15")
    sb = results.scoreboard(store.conn, "2026-06-15")
    lost_ids = {f for f, _c in results.list_entries(store.conn, "lost:since", "2026-06-15")}
    at_risk_ids = {f for f, _c in results.list_entries(store.conn, "at_risk", "2026-06-15")}
    # the same $90 is both lost and at risk in the next 14 days
    assert not (lost_ids & at_risk_ids), (sb["lost_cents"], sb["at_risk_cents"], lost_ids, at_risk_ids)
