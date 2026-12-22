"""
A person's Sent recorded in the same second as their To do, after it (the review of release 1's states fixes, G1).

The Started on a check of STARTED_KEEPS_CHECK reads the item as the person's newest To do left it (states._started_check):
their work on or before that To do is set aside, and a Sent after it ends the check. Both moments are written to the second
(actions._now, api._now_iso), so two presses in one second (two people acting at once) give a To do and a Sent with the same
moment, the Sent recorded after it. The events are read in the order they were recorded (states._rw: by moment, then by
the row's id), so the Sent is the person's newest work; it was compared by its moment only (strictly later than the To do),
and the Started dropped it and showed the check at $0 again.

Every patient, claim, payer, clinician, code and amount is invented (tests/ema_fixtures.py and the builders of
tests/test_sweep_fix3.py); each test runs on the server's file store and on the compact in-memory image the serverless site
builds (the world fixture).
"""
from __future__ import annotations

from remitwatch import actions, story
from tests.test_list_bundled_visit import TODAY, p1_world, visit_item
from tests.test_sweep_fix3 import _env, brief, kind, run, world  # noqa: F401


def test_a_sent_in_the_same_second_as_the_to_do_and_after_it_ends_the_check(world):
    """Biller One marked the pre-op visit's check Sent by mistake on Aug 3, and on Aug 10 the item was set back to To do and
    marked Sent again in the same second (two presses at once), the Sent recorded second. Her Started on Aug 12 works what
    was sent, as a Sent an hour after the To do does: the visit's $110.00 and the appeal, never the check of the note at $0.
    A Sent recorded before the To do in that second would be set aside with it (the To do is then the newest)."""
    store, _lg = world
    pcn = p1_world(store, n=29)
    run(store, TODAY)
    r = visit_item(store, pcn)
    assert r["state_rule"] == "preop_visit", brief([r])
    fid = r["finding_id"]
    assert actions.apply_status(store.conn, fid, "appealed", "sent by mistake", None, "Biller One", at=f"{TODAY}T15:00:00+00:00")
    store.conn.commit()
    run(store, TODAY)
    todo = "2026-08-10"
    moment = f"{todo}T14:00:00+00:00"
    assert actions.apply_status(store.conn, fid, "open", "not sent after all", None, "Biller One", at=moment)
    assert actions.apply_status(store.conn, fid, "appealed", "appealed with the note", None, "Biller Two", at=moment)
    store.conn.commit()
    run(store, todo)
    r = visit_item(store, pcn)
    assert (r["status"], r["work_state"], r["shortfall_cents"]) == ("appealed", "waiting", 11000), brief([r])
    started = "2026-08-12"
    assert actions.apply_status(store.conn, fid, "in_progress", "working the appeal", None, "Biller One", at=f"{started}T15:00:00+00:00")
    store.conn.commit()
    run(store, started)
    r = visit_item(store, pcn)
    assert (r["status"], r["work_state"], r["state_rule"], r["shortfall_cents"]) == ("in_progress", "work_now", "person_started", 11000), \
        (r["state_rule"], r["shortfall_cents"], r["state_basis"])
    assert "Check the note first" not in r["state_basis"], r["state_basis"]
    store.conn.row_factory = None
    nxt = story.explain(store.conn, fid, today=started)["next_step"]
    assert (nxt["route"], nxt["expected_cents"]) == ("appeal", 11000), (nxt["route"], nxt["action"])
    assert not nxt["action"].startswith("Check the note first"), nxt["action"]
