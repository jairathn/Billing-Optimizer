"""Review E-2: money the payer recoups by a PLB withhold (WO naming the claim, on a later remittance) stays counted as
"Recovered through RemitWatch": results reads only 835 status-22 reversals and EMA's negative postings, never the PLB
recoupments detection's ledger applies (ledger_taken), so a payment taken back this way is never taken back here.

Invented data only (tests/test_states.py builders); both store kinds (tests/test_results.py's fixture)."""
from __future__ import annotations

from remitwatch import results
from tests import ema_fixtures as F
from tests.test_results import TODAY, _env, dash, denial, fax, money_of, paid, run, store  # noqa: F401
from tests.test_states import item, ln, remit


def _recoup_by_plb(s, paid_tk, on="2026-06-01", dollars=90):
    """A later Blue Cross 835 for another patient withholds the money naming the paid claim (PLB WO), and the ledger of
    the detection run records that the recoupment took the payment's line (ledger_taken, as detect._save_taken writes it)."""
    remit(s, trace=F.check_no(777), paid_on=on,
          claims=[{"pcn": F.claim_id(9), "lines": [ln("99212", 100, 50, [("CO", "45", 50)])]}],
          plb=[("WO", f"WO:7777 {F.claim_id(1, sub=2)}", dollars)])
    s.conn.execute("CREATE TABLE IF NOT EXISTS ledger_taken (line_key TEXT PRIMARY KEY, taken_cents INTEGER, taken_on TEXT, "
                   "standing_cents INTEGER, listed INTEGER NOT NULL DEFAULT 0)")
    s.conn.execute("INSERT OR REPLACE INTO ledger_taken VALUES (?,?,?,?,0)", (f"{paid_tk}-0-0", dollars * 100, on, 0))
    s.conn.commit()


def test_a_payment_after_the_work_that_the_payer_recouped_by_plb_is_not_recovered(store):
    fid, _tk = denial(store)
    fax(store, fid, "2026-04-05")                    # the appeal goes out through RemitWatch
    tk = paid(store, on="2026-04-20")                # the payer pays $90 on the corrected claim: Recovered $90
    run(store, today="2026-05-01")
    assert dash(store)["money"]["a_cents"] == 9000
    _recoup_by_plb(store, tk)                        # six weeks later the payer withholds the $90 again (WO naming it)
    run(store)
    m = dash(store)["money"]
    # nothing the work brought is still standing: Recovered through RemitWatch must not keep the $90
    assert m["a_cents"] == 0, (m["a_cents"], m["taken_back_cents"], money_of(store, fid))


def test_control_a_recoupment_of_part_of_the_payment_takes_back_only_that_part(store):
    fid, _tk = denial(store)
    fax(store, fid, "2026-04-05")
    tk = paid(store, on="2026-04-20")                # $90 after the appeal
    _recoup_by_plb(store, tk, dollars=30)            # the payer withholds $30 of it
    run(store)
    m = dash(store)["money"]
    assert (m["a_cents"], m["returned_cents"]) == (6000, 6000), money_of(store, fid)


def _ledger(s, line_key, cents, on):
    s.conn.execute("CREATE TABLE IF NOT EXISTS ledger_taken (line_key TEXT PRIMARY KEY, taken_cents INTEGER, taken_on TEXT, "
                   "standing_cents INTEGER, listed INTEGER NOT NULL DEFAULT 0)")
    s.conn.execute("INSERT OR REPLACE INTO ledger_taken VALUES (?,?,?,0,0)", (line_key, cents, on))
    s.conn.commit()


def test_control_money_paid_before_the_flag_and_recouped_after_it_is_paid_back_first_by_a_later_payment(store):
    """Control, as for a reversal (review rv2-5): the payer recoups after the flag the $50 it paid before it (the
    remittance the item was raised from), then pays $90 after the appeal: $50 of it only pays back what was recouped, so
    $40 is recovered. Recouped before the flag, nothing was ever counted to take back: the $90 is recovered whole."""
    for n, took_on in ((1, "2026-05-01"), (2, "2026-03-30")):
        tk = remit(store, trace=F.check_no(n * 10), paid_on="2026-03-28",
                   claims=[{"pcn": F.claim_id(n), "received": "2026-03-05", "lines": [ln("99213", 150, 50, [("CO", "45", 100)])]}])
        item(store, finding_id=f"U{n}", signal="UNDERPAID_VS_OWN_RATE", category="underpayment", line_key=f"{tk}-0-0",
             claim_key=f"{tk}-0", transaction_key=tk, patient_control_number=F.claim_id(n), paid_cents=5000, shortfall_cents=4000,
             expected_cents=9000, carc="45", first_seen="2026-04-01T08:00:00+00:00", work_state="work_now", appeal_deadline="2026-12-31")
        fax(store, f"U{n}", "2026-04-03")
        _ledger(store, f"{tk}-0-0", 5000, took_on)
        paid(store, n, on="2026-05-10")
    run(store)
    assert (money_of(store, "U1")["a"], money_of(store, "U2")["a"]) == (4000, 9000), (money_of(store, "U1"), money_of(store, "U2"))
