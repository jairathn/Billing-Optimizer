"""
Worked once is never done (the owner, 2 Dec 2026): "If a payer denied something, it got worked, and the payer denied it
again, just because it was worked once doesn't mean it never needs to be worked again." A person's work on file holds an
item only while that work waits for the payer's answer. A payer answer dated after the work brings the item back to Work
now at once, and an item held by work stays on the Waiting list, visible, until its day.

Every patient, claim, payer and amount is invented (the builders of tests/test_states.py and tests/test_guard_a.py). Each
test runs on the server's file store and on the compact in-memory image the serverless site builds.
"""
from __future__ import annotations

from tests import ema_fixtures as F
from tests.test_guard_a import ar_line, send_837, state
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_states import D, denied, item, ledger, line_key, ln, remit  # noqa: F401  (ledger: the posting ledger)

NOT_LISTED = ("done", "accepted", "expired")


def _bundled_item(s, tk, carc, paid_on):
    item(s, signal="PROCEDURE_BUNDLED", category="bundling", carc=carc, payment_date=paid_on, line_key=line_key(s, tk),
         claim_key=f"{tk}-0", transaction_key=tk)


def test_a_corrected_claim_holds_the_item_until_the_payer_answers_it_and_a_new_denial_brings_it_back(store):
    """The payer denied the line on Mar 18. The practice sent a corrected claim on Apr 25: the item waits for its answer,
    on the Waiting list (never gone). The payer denied the corrected claim on May 8: the item is back on Work now at once,
    answering the new denial, never held by the work it already answered."""
    tk = denied(store, reason=("CO", "236"), paid_on="2026-03-18")
    _bundled_item(store, tk, "236", "2026-03-18")
    send_837(store, day="2026-04-25", payer="BLUE CROSS TEST", payer_id="BCBS1", freq="7")
    held = state(store, "2026-05-01")
    assert held["work_state"] == "waiting", (held["rule"], held["state_basis"])
    remit(store, trace=F.check_no(3), paid_on="2026-05-08", claims=[{"pcn": F.claim_id(1), "freq": "7", "received": "2026-04-25",
                                                                    "lines": [ln("99213", 150, 0, [("CO", "236", 150)], lcn="1")]}])
    back = state(store, "2026-05-10")
    assert back["work_state"] == "work_now", (back["rule"], back["state_basis"])


def test_a_call_note_holds_the_item_only_until_a_newer_payer_answer_arrives(store, ledger, tmp_path):
    """A person called the payer about the denial (an A/R note asking to allow 5 days). The item waits from the report that
    showed the note. The payer then answered again with the same denial: the work was answered, so the item comes back to
    Work now at once, before the 5 days the note gave."""
    tk = denied(store, reason=("CO", "B15"))
    _bundled_item(store, tk, "B15", None)
    ar_line(store, ledger, tmp_path, note="spoke with rep, sent for reprocessing, allow 5 days")
    held = state(store, "2026-04-30")
    assert (held["work_state"], held["rule"]) == ("waiting", "work_waiting"), held["state_basis"]
    remit(store, trace=F.check_no(4), paid_on="2026-05-01", claims=[{"pcn": F.claim_id(1), "received": "2026-04-29",
                                                                    "lines": [ln("99213", 150, 0, [("CO", "B15", 150)], lcn="1")]}])
    back = state(store, "2026-05-02")
    assert back["work_state"] == "work_now", (back["rule"], back["state_basis"])
    assert back["work_state"] not in NOT_LISTED


def test_work_with_no_answer_stays_visible_and_returns_on_its_day(store, ledger, tmp_path):
    """Work with no answer yet holds the item on the Waiting list with the day it comes back; on that day it is on Work now
    again (an item a person worked is never dropped because it was worked)."""
    tk = denied(store, reason=("CO", "236"), paid_on="2026-03-18")
    _bundled_item(store, tk, "236", "2026-03-18")
    ar_line(store, ledger, tmp_path, note="called, rep says resubmit, follow up", follow=D(2026, 6, 1), aging=D(2026, 4, 28))
    held = state(store, "2026-05-01")
    # the day it comes back is the later of the person's follow-up and the app's own wait for an answer (guard A's rule)
    assert held["work_state"] == "waiting" and held["follow_up_on"] >= "2026-06-01", (held["rule"], held["state_basis"])
    import datetime as dt
    after = (dt.date.fromisoformat(held["follow_up_on"]) + dt.timedelta(days=1)).isoformat()
    # (nothing came by that day only once EMA's reports run to it: remitwatch.silence, 29 Dec 2026)
    assert state(store, after)["rule"] == "cant_check_files_end"
    ar_line(store, ledger, tmp_path, note="called, rep says resubmit, follow up", follow=D(2026, 6, 1), aging=dt.date.fromisoformat(after))
    back = state(store, after)
    assert back["work_state"] == "work_now", (back["rule"], back["state_basis"])
