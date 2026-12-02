"""
Guard JLM's follow-up (the independent checker's findings on the hotfix release of 2 Dec 2026). The owner: no item on the
billers' list may be already worked or settled, and no money owed may be left on the table.

1. The money settled decides first. Guard JLM's state rules (stakes.decide: filed late, nothing at stake, the global
   answered, a post-op visit's resend, EMA's Ready for Posting) ran before the base's later settlement rules in
   states._decide (settled_in_ema with patient_paid_co, and the 835 archive's proven closures), so a line EMA shows
   settled, or a CO denial the patient paid in EMA, could be shown as lost to timely filing, accepted as nothing at stake
   or waiting for a posting. Where the money is settled, the settlement rules decide; JLM's rules decide the rest exactly
   as before (and what the store cannot show is said only after both, by states._cant_check).

Every patient, member number, claim, payer and amount is invented. Each test runs on the server's file store and on the
compact in-memory store the serverless cycle builds.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests import ema_fixtures as F  # noqa: E402
from tests import test_states as TS  # noqa: E402
from tests.test_guard_jlm import _send837, _tables_837, _timely_item  # noqa: E402
from tests.test_scoreboard_year import store  # noqa: E402,F401  (store: the file store and the compact image)
from tests.test_states import _env, ledger  # noqa: E402,F401  (_env: the readers' settings; ledger: EMA's posting ledger)

D = dt.date


# ======================================================================================= 1: the money settled first
def _filed_late(store):
    """UnitedHealthcare's 90 days from the service: the only claim for the 99213 went out on day 92 and the payer said
    CO-29 (guard JLM's filed_late: lost to timely filing). The 837s on file reach back before the service."""
    _tables_837(store)
    _send837(store, "K0", F.claim_id(9), "2026-01-10", [("99212", "", 1, "2026-01-05")], sub="OTHER")
    _timely_item(store, dos=TS.S, paid_on="2026-06-15")
    d92 = (dt.date.fromisoformat(TS.S) + dt.timedelta(days=92)).isoformat()
    _send837(store, "K1", F.claim_id(1), d92, [("99213", "", 1, TS.S)], payer="UNITEDHEALTHCARE", payer_id="87726")


def test_1_a_co_denial_the_patient_paid_in_ema_is_refunded_or_appealed_never_lost_to_timely_filing(store, ledger, tmp_path):
    """Before EMA's report the item is lost to timely filing (filed_late): nothing on file settles it, and guard JLM's rule
    decides as before. EMA's report then shows the patient paid the whole $150.00 and the line closed: the payer's CO-29
    puts the service on the practice, so the practice holds the patient's money for it. That is work (refund the patient,
    or appeal: patient_paid_co), never a loss the scoreboard counts with the patient's money left in the account."""
    _filed_late(store)
    st = TS.state(store, today="2026-07-01")
    assert (st["work_state"], st["rule"]) == ("expired", "filed_late"), st["state_basis"]
    TS.load(store, ledger, tmp_path, [TS.charge(F.link_no(1), status="Resolved/Paid"),
                                      TS.pay(F.link_no(1), F.check_no(1), 0, posted=D(2026, 6, 18), status="Resolved/Paid"),
                                      TS.patient_pay(150, posted=D(2026, 6, 20)), TS.later(posted=D(2026, 6, 25))])
    st = TS.state(store, today="2026-07-01")
    assert (st["work_state"], st["rule"]) == ("work_now", "patient_paid_co"), (st["rule"], st["state_basis"])
    assert "$150.00" in st["state_basis"] and "refund the patient" in st["state_basis"]


def test_1_a_token_charge_the_patient_paid_is_refunded_or_appealed_never_nothing_at_stake(store, ledger, tmp_path):
    """J2327 charged $1.50, denied CO-197, no rate: nothing at stake under the owner's floor (accepted) while nothing else
    is on file. EMA then shows the patient paid the $1.50 and the line closed: a denial the payer put on the practice that
    the patient paid is the patient's money to refund (or the denial to appeal), never accepted as nothing at stake."""
    tk = TS.denied(store, code="J2327", charge_=1.50, reason=("CO", "197"))
    TS.item(store, signal="DENIED_AUTH", procedure_code="J2327", billed_code="J2327", charge_cents=150, expected_cents=None,
            shortfall_cents=0, line_key=TS.line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk)
    st = TS.state(store)
    assert (st["work_state"], st["rule"]) == ("accepted", "nothing_at_stake"), st["state_basis"]
    TS.load(store, ledger, tmp_path, [TS.charge(F.link_no(1), cpt="J2327", amount=1.50, status="Resolved/Paid"),
                                      TS.pay(F.link_no(1), F.check_no(1), 0, cpt="J2327", status="Resolved/Paid"),
                                      TS.patient_pay(1.50, cpt="J2327", posted=D(2026, 4, 10)), TS.later()])
    st = TS.state(store)
    assert (st["work_state"], st["rule"]) == ("work_now", "patient_paid_co"), (st["rule"], st["state_basis"])
    assert "$1.50" in st["state_basis"]


ARCHIVE_DONE = [("answered_same_day", "Answered on another claim the same day", "Paid $90.00 on another claim the same day"),
                ("moved_to_patient", "Moved to the patient by the payer", "The payer's later answer put the $90.00 on the patient"),
                ("settled_by_prior_payer", "Settled by the prior payer", "The first payer's payment left nothing of the share")]


@pytest.mark.parametrize("reclass,label,proof", ARCHIVE_DONE)
def test_1_a_denial_the_835_archive_proves_settled_is_done_never_lost_to_timely_filing(store, reclass, label, proof):
    """The 835 archive's rules prove the denial settled (a proven 'done' reading the earlier closure does not take: a
    payment on another claim the same day, the payer's later answer to the patient, the prior payer's payment): done on
    that proof, with its rows, never expired as lost to timely filing. The same item with a 'likely' reading only is
    still decided by guard JLM's rule (a likely payment proves nothing)."""
    _filed_late(store)
    hint = {"rule": "same_day_answers", "action": "reclassify", "reclass": reclass, "label": label, "hint": f"{label}: {proof}.",
            "state_hint": "done", "strength": "proven",
            "proof": [{"source": "835", "kind": "proof", "date": "2026-04-01", "text": proof, "decisive": True}]}
    store.conn.execute("UPDATE findings SET evidence=?", (json.dumps({"archive_rule": hint}),))
    store.conn.commit()
    st = TS.state(store, today="2026-07-01")
    assert (st["work_state"], st["rule"]) == ("done", "archive_" + reclass), (st["rule"], st["state_basis"])
    assert [e["text"] for e in st["evidence"]] == [proof]
    store.conn.execute("UPDATE findings SET evidence=?", (json.dumps({"archive_rule": dict(hint, strength="likely")}),))
    store.conn.commit()
    st = TS.state(store, today="2026-07-01")
    assert (st["work_state"], st["rule"]) == ("expired", "filed_late"), (st["rule"], st["state_basis"])


def test_1_a_claim_the_patient_paid_in_full_is_settled_before_emas_ready_for_posting(store, ledger, tmp_path):
    """A claim no 835 answered, EMA's status Ready for Posting (guard JLM: waiting for the posting): EMA also shows the
    patient paid the whole $150.00 and the line closed. The patient's payment settles a claim no payer answered (done,
    patient_paid_no_answer, its proof EMA's posting); a payment from the payer now goes back to the patient."""
    TS.item(store, signal="NO_ANSWER", category="denial", actionable="review", carc=None, line_key=None, claim_key=None,
            transaction_key=None, source="ema", ema_link=F.link_no(1), payment_date=None, evidence={"sent": "2026-03-05"})
    TS.load(store, ledger, tmp_path, [TS.charge(F.link_no(1), status="Ready for Posting", posted=D(2026, 3, 30)),
                                      TS.patient_pay(150, posted=D(2026, 3, 30)), TS.later()])
    st = TS.state(store, today="2026-05-02")
    assert (st["work_state"], st["rule"]) == ("done", "patient_paid_no_answer"), (st["rule"], st["state_basis"])
    assert st["proof"]["source"] == "production" and st["evidence"]


def test_1_cant_check_is_said_only_of_money_nothing_settles(store, ledger, tmp_path):
    """C16's shape: EMA posted CO-197 for 96405, no remittance and no authorization number on any claim sent: can't check.
    EMA's report then shows the patient paid the line in full and it closed: the settlement rules decide (never can't
    check, which is listed with the line's dollars as if nothing had come)."""
    _tables_837(store)
    TS.item(store, signal="EMA_DENIED", category="denial", carc="197", procedure_code="96405", billed_code="96405",
            line_key=None, claim_key=None, transaction_key=None, source="ema", payment_date="2026-04-30", ema_link=F.link_no(1))
    _send837(store, "K1", F.claim_id(1), "2026-03-05", [("96405", "", 1, TS.S)], payer="UNITEDHEALTHCARE", payer_id="87726")
    st = TS.state(store, today="2026-05-15")
    assert (st["work_state"], st["rule"]) == ("cant_check", "authorization_not_on_file"), st["state_basis"]
    TS.load(store, ledger, tmp_path, [TS.charge(F.link_no(1), cpt="96405", status="Resolved/Paid"),
                                      TS.patient_pay(150, cpt="96405", posted=D(2026, 4, 20)), TS.later(posted=D(2026, 5, 10))])
    st = TS.state(store, today="2026-05-15")
    assert st["work_state"] != "cant_check" and st["rule"] in ("patient_paid_co", "settled_by_patient"), (st["rule"], st["state_basis"])
