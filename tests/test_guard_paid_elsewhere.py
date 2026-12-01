"""
K9 of the review of the top 600 Work now items (2026-12-01): items whose proof of payment sits outside the item's own 835
chain. Every row is invented (tests/ema_fixtures.py); the states run on both store kinds.

  - A claim no payer answered (NO_ANSWER) whose line the patient paid in full in EMA, the line closed: the rule for a
    patient who paid a denial the payer put on the practice ('appeal it, or refund the patient') cited a denial that
    does not exist. With no payer's answer on file the patient's payment settles it (done, with its proof); when the
    patient paid less than the payer's share, the claim is still chased as never answered.
"""
from __future__ import annotations

import datetime as dt

import pytest

from remitwatch import detect as Dt, ema_ledger as el, ema_reports as er
from remitwatch.store import Store
from tests import ema_fixtures as F
from tests import test_states as TS

D = dt.date


@pytest.fixture(params=["file", "compact"])
def kind(request):
    return request.param


@pytest.fixture
def world(tmp_path, kind):
    if kind == "file":
        s = TS.new_store(str(tmp_path / "store.sqlite"))
    else:
        s = Store(":memory:", compact=True)
        er.ensure_schema(s.conn)
        Dt.ensure_schema(s.conn)
        s.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('ema:key_salt', ?)", (TS.SALT_HEX,))
        s.conn.commit()
    lg = el.Ledger.open(str(tmp_path / "ema_ledger.sqlite"))
    yield s, lg
    lg.close()
    s.close()


def no_answer_item(store, **kw):
    """A claim sent on an 837 that no payer answered (no 835 for its bill), tied to its EMA claim."""
    f = dict(signal="NO_ANSWER", category="denial", actionable="review", title="Sent electronically, no answer", carc=None,
             line_key=None, claim_key=None, transaction_key=None, paid_cents=None, source="837", ema_link=F.link_no(1),
             procedure_code="13121", billed_code="13121", charge_cents=92397, expected_cents=55105, shortfall_cents=55105,
             payer_group="UnitedHealthcare", payer_name="UNITEDHEALTHCARE", payment_date=None)
    f.update(kw)
    return TS.item(store, **f)


def test_a_claim_no_payer_answered_that_the_patient_paid_in_full_is_done(world, tmp_path):
    """The patient paid the whole $923.97 charge and EMA closed the line ($0 open). No 835 for the bill: no payer denied
    anything. The practice holds more than the $551.05 the payer would pay; a payer's payment now would go back to the
    patient. Done, on the patient's posting (it used to say 'the payer's denial puts this on the practice: appeal it, or
    refund the patient')."""
    store, lg = world
    no_answer_item(store)
    TS.load(store, lg, tmp_path, [TS.charge(F.link_no(1), cpt="13121", amount=923.97, status="Resolved/Other"),
                                  TS.patient_pay(923.97, cpt="13121", posted=D(2026, 3, 13)), TS.later()])
    st = TS.state(store)
    assert st["work_state"] == "done" and st.get("rule") == "patient_paid_no_answer", (st.get("rule"), st.get("state_basis"))
    assert "no payer answered" in st["state_basis"] and "$923.97" in st["state_basis"]
    assert st["proof"]["source"] == "production" and st["evidence"]


def test_a_claim_no_payer_answered_that_the_patient_paid_in_part_is_still_chased(world, tmp_path):
    """The patient paid $40.00 of the $923.97 and EMA wrote the rest off: the payer's share was never answered. Not done,
    and never 'refund the patient' (no denial exists)."""
    store, lg = world
    no_answer_item(store)
    TS.load(store, lg, tmp_path, [TS.charge(F.link_no(1), cpt="13121", amount=923.97, status="Resolved/Other"),
                                  TS.adj(F.link_no(1), "CO-45", 883.97, cpt="13121", contractual=True, posted=D(2026, 3, 20),
                                         status="Resolved/Other"),
                                  TS.patient_pay(40, cpt="13121", posted=D(2026, 3, 13)), TS.later()])
    st = TS.state(store)
    assert st["work_state"] != "done" and st.get("rule") != "patient_paid_co", (st.get("rule"), st.get("state_basis"))


def test_a_denial_the_patient_paid_is_still_appealed_or_refunded(world, tmp_path):
    """Control: a real CO-50 denial on file, the patient paid it: the payer put it on the practice (patient_paid_co)."""
    store, lg = world
    tk = TS.denied(store, reason=("CO", "50"))
    TS.item(store, signal="DENIED_MEDICAL_NECESSITY", carc="50", line_key=TS.line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk)
    TS.load(store, lg, tmp_path, [TS.charge(F.link_no(1), status="Resolved/Paid"), TS.pay(F.link_no(1), F.check_no(1), 0, status="Resolved/Paid"),
                                  TS.patient_pay(150, posted=D(2026, 4, 10)), TS.later()])
    st = TS.state(store)
    assert (st["work_state"], st.get("rule")) == ("work_now", "patient_paid_co")


# ------------------------------------------------------------------------------------- a takeback to post is ranked $0
def test_a_takeback_ema_never_posted_is_ranked_at_nothing_to_recover(world):
    """Two Medicare contractors paid the same service; one reversed its payment as a duplicate (CO-B12) and recouped it.
    EMA never posted that takeback, so the line shows a credit: the state says 'post the takeback; nothing is owed back'.
    It is a posting task: ranked at $0, never at the denial's dollars times a recovery rate (it used to rank $3,172)."""
    from remitwatch import selfcheck
    store, _lg = world
    TS.item(store, signal="DENIED_MEDICAL_NECESSITY", carc="B12", shortfall_cents=6764746, expected_cents=6764746,
            procedure_code="Q4316", billed_code="Q4316", payer_group="Medicare IN (WPS J8)", payer_kind="medicare")
    store.conn.execute("UPDATE findings SET work_state='work_now', state_rule='credit_unposted_takeback' WHERE finding_id='F1'")
    store.conn.commit()
    rates = {"levels": {"r": {"B12": {"n": 500, "paid_n": 30, "rate": 0.0469}}}, "all": {"n": 500, "paid_n": 30, "rate": 0.0469}}
    selfcheck.apply_expected_values(store.conn, rates)
    ev, rate, basis = store.conn.execute(
        "SELECT expected_value_cents, recovery_rate, recovery_basis FROM findings WHERE finding_id='F1'").fetchone()
    assert (ev, rate) == (0, 0.0) and "nothing is owed back" in basis, (ev, rate, basis)
    # control: the same denial with its ordinary state keeps its dollars times the rate
    store.conn.execute("UPDATE findings SET state_rule='open' WHERE finding_id='F1'")
    store.conn.commit()
    selfcheck.apply_expected_values(store.conn, rates)
    assert store.conn.execute("SELECT expected_value_cents FROM findings WHERE finding_id='F1'").fetchone()[0] == round(6764746 * 0.0469)
