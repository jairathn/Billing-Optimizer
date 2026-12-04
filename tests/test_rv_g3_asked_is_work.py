"""G-3 (review of 4a4ea05..1d958e5, area G): the route card's "I asked the payer" (features.js xpRouteBind, a claim status
request: event 'asked', api.EVENT_KINDS, review routes-r1-2) is the call or portal check a person made and logged in
RemitWatch. The owner's decision 1 counts "a call or portal check logged" as work in RemitWatch (results.WORK_KINDS 'call'),
but results.EVENT_WORK has no 'asked' and states._evidence reads no history line but a status: the work is in no count. The
payer's payment that follows the person's call, inside the payer's answer time, is not Recovered through RemitWatch, and the
scoreboard's Worked column does not count the item.

Invented data only (the builders of tests/test_results.py). Both store kinds.
"""
from __future__ import annotations

from remitwatch import actions, results
from tests.test_results import _env, dash, denial, paid, run  # noqa: F401  (_env: the practice's zone, autouse)
from tests.test_scoreboard_year import store  # noqa: F401  (the file store and the compact image)


def _asked(store, fid, at):
    # what POST /api/findings/{id}/event {event: 'asked', note} keeps (api.finding_event -> actions.apply_event)
    assert actions.apply_event(store.conn, {"finding_id": fid, "event": "asked", "actor": "Biller One", "at": at,
                                            "note": "Asked the payer: Portal: Availity. Reference R-7 (invented)"})
    store.conn.commit()


def test_a_call_logged_with_i_asked_the_payer_is_work_in_remitwatch(store):
    fid, _ = denial(store, 1)
    _asked(store, fid, "2026-04-05T12:00:00+00:00")
    assert [w["kind"] for w in results.work_of(store.conn, [fid])[fid]] == ["call"], results.work_of(store.conn, [fid])[fid]


def test_money_after_i_asked_the_payer_is_recovered_through_remitwatch(store):
    fid, _ = denial(store, 1)
    _asked(store, fid, "2026-04-05T12:00:00+00:00")
    paid(store, 1, on="2026-04-20")
    run(store)
    m = dash(store)["money"]
    assert (m["returned_cents"], m["a_cents"]) == (9000, 9000), (m["returned_cents"], m["a_cents"], m["c_cents"])
