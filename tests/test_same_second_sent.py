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

import datetime as dt

import pytest

from remitwatch import actions, story
from tests.test_list_paid_by_patient import TODAY_N1, n1_item, n1_world
from tests.test_sweep_fix3 import _env, brief, kind, run, world  # noqa: F401


@pytest.mark.parametrize("first", ["the to do", "the sent"])
def test_a_sent_in_the_same_second_as_the_to_do_and_after_it_ends_the_check(world, tmp_path, first):   # noqa: F811
    """Biller One marked the patient's credit (a check at $0 from the payer) Sent by mistake, and the day after it was set back to To do
    and marked Sent again in the same second (two presses at once), the Sent recorded second. Their Started a day later works what
    was sent, as a Sent an hour after the To do does: the payer's $105.00, never the check at $0. A Sent recorded before the To
    do in that second is set aside with it (the To do is then the newest), and the Started keeps the check."""
    store, lg = world
    cid = n1_world(store, lg, tmp_path, n=51, paid=(120.00, 110.00))
    run(store, TODAY_N1)
    r = n1_item(store, cid)
    assert (r["state_rule"], r["shortfall_cents"]) == ("patient_side_credit", 0), brief([r])
    fid = r["finding_id"]
    assert actions.apply_status(store.conn, fid, "appealed", "sent by mistake", None, "Biller One", at=f"{TODAY_N1}T15:00:00+00:00")
    store.conn.commit()
    run(store, TODAY_N1)
    day1, day2 = ((dt.date.fromisoformat(TODAY_N1) + dt.timedelta(days=k)).isoformat() for k in (1, 2))
    presses = [("open", "not sent after all", "Biller One"), ("appealed", "sent the claim again", "Biller Two")]
    for status, note, who in presses if first == "the to do" else presses[::-1]:
        assert actions.apply_status(store.conn, fid, status, note, None, who, at=f"{day1}T14:00:00+00:00")
    store.conn.commit()
    run(store, day1)
    r = n1_item(store, cid)
    assert (r["status"], r["work_state"], r["shortfall_cents"]) == (("appealed", "waiting", 10500) if first == "the to do" else ("open", "work_now", 0)), brief([r])
    assert actions.apply_status(store.conn, fid, "in_progress", "working it", None, "Biller One", at=f"{day2}T15:00:00+00:00")
    store.conn.commit()
    run(store, day2)
    r = n1_item(store, cid)
    rule, cents = ("person_started", 10500) if first == "the to do" else ("patient_side_credit", 0)
    assert (r["status"], r["work_state"], r["state_rule"], r["shortfall_cents"]) == ("in_progress", "work_now", rule, cents), \
        (r["state_rule"], r["shortfall_cents"], r["state_basis"])
    store.conn.row_factory = None
    nxt = story.explain(store.conn, fid, today=day2)["next_step"]
    assert (nxt["route"] == "decide", nxt["expected_cents"]) == (first == "the sent", cents), (nxt["route"], nxt["action"])
