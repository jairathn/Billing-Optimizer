"""Review E-7: an 835 payment EMA had not posted (REMIT_NOT_POSTED) was paid before RemitWatch flagged it; EMA posting it
later is bookkeeping. Yet when a person logged any work on the item first (Log what happened, in process: a Sent), the
posting is counted as "Recovered through RemitWatch" (results._bucket never asks whether the money was paid before the
flag for a 'posting' event).

Invented data only (tests/test_results.py builders); both store kinds."""
from __future__ import annotations

from tests import ema_fixtures as F
from tests.test_results import _env, dash, money_of, run, store  # noqa: F401
from tests.test_states import event, item, ln, remit


def test_an_unposted_payment_posted_after_a_logged_call_is_not_recovered_through_remitwatch(store):
    tk = remit(store, trace=F.check_no(7), paid_on="2026-03-20",
               claims=[{"pcn": F.claim_id(1), "lines": [ln("99213", 150, 120, [("CO", "45", 30)])]}])
    item(store, finding_id="P1", signal="REMIT_NOT_POSTED", category="fees", transaction_key=tk, patient_control_number=None,
         line_key=None, claim_key=None, first_seen="2026-04-01T08:00:00+00:00", work_state="work_now", shortfall_cents=12000,
         evidence={"ema_posted_cents": 0, "claim_paid_cents": 12000})
    run(store, today="2026-04-02")
    # a biller logs a call on it (Log what happened: in process, which the app saves as a Sent)
    event(store, "P1", "manual", at="2026-04-05T14:00:00+00:00", frm="open", to="appealed", actor="Biller One",
          note="Call or portal check: in process. Reference 4")
    # EMA posts the 835's check on Apr 20: the money had come on Mar 20, before the flag
    store.conn.execute("""INSERT INTO ema_checks (check_no, payer, ins_paid, trace_key, first_posted, last_posted)
                          VALUES (?, 'Anthem', 12000, ?, '2026-04-20', '2026-04-20')""", (F.check_no(7), tk))
    store.conn.commit()
    run(store)
    m = dash(store)["money"]
    assert m["a_cents"] == 0, money_of(store, "P1")
