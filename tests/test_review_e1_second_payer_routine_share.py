"""Review E-1: a second payer's routine share, paid after RemitWatch flagged the primary's underpayment, is counted as
"Recovered through RemitWatch" when a person worked the primary's item first (decision 1: only money the work brought).

Invented data only (tests/test_states.py builders); both store kinds (tests/test_results.py's fixture)."""
from __future__ import annotations

from remitwatch import results
from tests import ema_fixtures as F
from tests.test_results import FLAG, TODAY, _env, compact_store, dash, money_of, run, store  # noqa: F401
from tests.test_states import event, item, ln, remit


def _primary_underpaid(s):
    """The primary pays 99213 short on 2026-03-28: allowed $70, paid $50, coinsurance $20 left to the second payer.
    RemitWatch flags the underpayment (usual rate $90) on 2026-04-01."""
    tk = remit(s, trace=F.check_no(1), paid_on="2026-03-28",
               claims=[{"pcn": F.claim_id(1), "status": "1", "received": "2026-03-05",
                        "lines": [ln("99213", 150, 50, [("CO", "45", 80), ("PR", "2", 20)], allowed=70)]}])
    item(s, finding_id="U1", signal="UNDERPAID_VS_OWN_RATE", category="underpayment", line_key=f"{tk}-0-0",
         claim_key=f"{tk}-0", transaction_key=tk, patient_control_number=F.claim_id(1), paid_cents=5000,
         expected_cents=9000, shortfall_cents=4000, carc="45", first_seen=f"{FLAG}T08:00:00+00:00", work_state="work_now",
         appeal_deadline="2026-12-31")
    return tk


def _second_payer_routine_share(s, on="2026-04-20"):
    """The supplement pays the $20 coinsurance the primary left (claim status 2, the primary's $50 applied): the routine
    crossover payment, the same whether or not anyone appealed the primary's rate."""
    return remit(s, trace=F.check_no(2), paid_on=on, payer="MEDICARE SUPPLEMENT TEST",
                 claims=[{"pcn": F.claim_id(1), "status": "2", "received": "2026-04-10",
                          "lines": [ln("99213", 150, 20, [("OA", "23", 50), ("CO", "45", 80)])]}])


def test_a_second_payers_routine_share_after_the_primarys_appeal_is_not_recovered_through_remitwatch(store):
    _primary_underpaid(store)
    # a biller appeals the primary's rate through RemitWatch (marks the appeal Sent) two days after the flag
    event(store, "U1", "manual", at="2026-04-03T14:00:00+00:00", frm="open", to="appealed", actor="Biller One",
          note="Appeal sent to the primary")
    _second_payer_routine_share(store)
    # the primary never pays more: nothing the appeal asked for came back
    run(store)
    m = dash(store)["money"]
    sb = results.scoreboard(store.conn, TODAY)
    # the supplement's routine $20 is not money the appeal brought: RemitWatch's Recovered must stay $0
    assert (m["a_cents"], sb["recovered_cents"]) == (0, 0), (m["a_cents"], money_of(store, "U1"))


def test_control_the_primary_paying_more_after_the_appeal_is_recovered_through_remitwatch(store):
    tk = _primary_underpaid(store)
    event(store, "U1", "manual", at="2026-04-03T14:00:00+00:00", frm="open", to="appealed", actor="Biller One",
          note="Appeal sent to the primary")
    # the primary reprocesses after the appeal and pays $40 more (a new submission of the same service)
    remit(store, trace=F.check_no(3), paid_on="2026-04-25",
          claims=[{"pcn": F.claim_id(1, sub=2), "status": "1", "received": "2026-04-04",
                   "lines": [ln("99213", 150, 40, [("CO", "45", 110)])]}])
    run(store)
    assert dash(store)["money"]["a_cents"] == 4000


def test_the_first_payers_own_reprocessing_after_a_second_payer_was_billed_is_not_recovered_through_remitwatch(store):
    """The mirror case: a second payer nobody billed (SECONDARY_NOT_BILLED, flagged on the first payer's answer). The biller
    bills the second payer through RemitWatch (Mark billed). The first payer then reprocesses on its own and pays $30
    more: the work went to the other payer and did not bring this money, yet it is counted as RemitWatch's."""
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-28",
               claims=[{"pcn": F.claim_id(1), "status": "1", "received": "2026-03-05",
                        "lines": [ln("99213", 150, 50, [("CO", "45", 80), ("PR", "2", 20)], allowed=70)]}])
    item(store, finding_id="S1", signal="SECONDARY_NOT_BILLED", category="denial", line_key=f"{tk}-0-0", claim_key=f"{tk}-0",
         transaction_key=tk, patient_control_number=F.claim_id(1), shortfall_cents=2000, expected_cents=2000,
         first_seen=f"{FLAG}T08:00:00+00:00", work_state="work_now", appeal_deadline="2026-12-31")
    event(store, "S1", "billed", at="2026-04-03T14:00:00+00:00", actor="Biller One", note="Billed: the supplement")
    event(store, "S1", "manual", at="2026-04-03T14:00:01+00:00", frm="open", to="appealed", actor="Biller One",
          note="Billed: the supplement")
    # the first payer (Blue Cross) reprocesses on its own: $30 more on a new submission of the same service
    remit(store, trace=F.check_no(3), paid_on="2026-04-25",
          claims=[{"pcn": F.claim_id(1, sub=2), "status": "1", "received": "2026-04-10",
                   "lines": [ln("99213", 150, 30, [("CO", "45", 120)])]}])
    run(store)
    assert dash(store)["money"]["a_cents"] == 0, money_of(store, "S1")


def _denied(s, n, carc):
    """Blue Cross denies 99213 on claim n as the payer that pays first, for reason `carc` (another payer covers it)."""
    tk = remit(s, trace=F.check_no(n * 10), paid_on="2026-03-28",
               claims=[{"pcn": F.claim_id(n), "received": "2026-03-05", "lines": [ln("99213", 150, 0, [("CO", carc, 150)])]}])
    fid = f"C{n}"
    item(s, finding_id=fid, signal="DENIED_OTHER", line_key=f"{tk}-0-0", claim_key=f"{tk}-0", transaction_key=tk,
         patient_control_number=F.claim_id(n), carc=carc, shortfall_cents=9000, expected_cents=9000,
         first_seen=f"{FLAG}T08:00:00+00:00", work_state="work_now", appeal_deadline="2026-12-31")
    event(s, fid, "billed", at="2026-04-03T14:00:00+00:00", actor="Biller One", note="Billed: the other plan")
    return fid


def test_control_the_payer_that_denied_as_primary_paying_as_second_payer_after_the_bill_is_recovered(store):
    """Control, the owner's decision 3: the payer that denied the service as primary (another plan covers it first) pays
    it as the second payer after a person billed it through RemitWatch: what arrived is the recovery."""
    fid = _denied(store, 4, "22")
    remit(store, trace=F.check_no(42), paid_on="2026-04-25",
          claims=[{"pcn": F.claim_id(4, sub=2), "status": "2", "received": "2026-04-10",
                   "lines": [ln("99213", 150, 20, [("OA", "23", 80), ("CO", "45", 50)])]}])
    run(store)
    assert dash(store)["money"]["a_cents"] == 2000, money_of(store, fid)


def test_control_the_payer_that_pays_first_billed_after_a_wrong_payer_denial_is_recovered(store):
    """Control: the claim a person billed to the payer that pays first, after the item's payer said it was not its to pay,
    is paid by that payer: the bill brought it."""
    fid = _denied(store, 5, "109")
    remit(store, trace=F.check_no(52), paid_on="2026-04-25", payer="AETNA TEST",
          claims=[{"pcn": F.claim_id(5, sub=2), "status": "1", "received": "2026-04-10",
                   "lines": [ln("99213", 150, 70, [("CO", "45", 80)])]}])
    run(store)
    assert dash(store)["money"]["a_cents"] == 7000, money_of(store, fid)


def test_control_a_call_on_a_second_payer_nobody_billed_is_work_toward_that_payer(store):
    """Control: every piece of work on a second payer nobody billed goes to that payer (routes.OTHER_PAYER), a logged call
    too: the second payer's payment after it is RemitWatch's."""
    tk = remit(store, trace=F.check_no(60), paid_on="2026-03-28",
               claims=[{"pcn": F.claim_id(6), "lines": [ln("99213", 150, 80, [("PR", "2", 20), ("CO", "45", 50)])]}])
    item(store, finding_id="S6", signal="SECONDARY_NOT_BILLED", category="denial", line_key=f"{tk}-0-0", claim_key=f"{tk}-0",
         transaction_key=tk, patient_control_number=F.claim_id(6), shortfall_cents=2000, expected_cents=2000,
         first_seen=f"{FLAG}T08:00:00+00:00", work_state="work_now", appeal_deadline="2026-12-31")
    event(store, "S6", "call", at="2026-04-10T14:00:00+00:00", actor="Biller One", note="Called the supplement")
    remit(store, trace=F.check_no(62), paid_on="2026-05-02", payer="MEDICARE SUPPLEMENT TEST",
          claims=[{"pcn": F.claim_id(6, sub=2), "status": "2", "lines": [ln("99213", 150, 20, [("CO", "45", 130)])]}])
    run(store)
    assert dash(store)["money"]["a_cents"] == 2000, money_of(store, "S6")
