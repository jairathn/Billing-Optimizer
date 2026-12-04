"""Review E-5: "I asked the payer" (the route card's claim status request, a line kind 'asked' in the item's history since
the routes fix r1-2) is work a person did through RemitWatch, yet Results never counts it: a payment that follows it is
"Flagged, not worked in time" (never Recovered through RemitWatch), and the scoreboard's Items worked leaves the item out.

Invented data only (tests/test_results.py builders); both store kinds."""
from __future__ import annotations

from remitwatch import results
from tests.test_results import TODAY, _env, dash, denial, money_of, paid, run, store  # noqa: F401
from tests.test_states import event


def test_a_payment_after_i_asked_the_payer_is_recovered_through_remitwatch(store):
    fid, _tk = denial(store, signal="NO_ANSWER")
    # the biller asks the payer about the claim from the route card (api.finding_event: event 'asked')
    event(store, fid, "asked", at="2026-04-03T14:00:00+00:00", actor="Biller One", note="Asked the payer: Portal: Example. Reference 12")
    paid(store, on="2026-04-20")               # the payer answers and pays 17 days later
    run(store)
    assert money_of(store, fid)["events"][0]["bucket"] == "a", money_of(store, fid)["events"][0]["rule"]


def test_i_asked_the_payer_counts_as_a_week_worked(store):
    fid, _tk = denial(store, signal="NO_ANSWER")
    event(store, fid, "asked", at="2026-04-03T14:00:00+00:00", actor="Biller One", note="Asked the payer: Portal: Example")
    run(store)
    yr = results.year_figures(store.conn, TODAY)
    assert fid in (yr["weeks"].get("2026-03-30") or {}).get("worked", {}), "the week of Mar 30 shows no item worked"
