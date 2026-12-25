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
    assert (ev, rate) == (0, 0.0) and basis == "A posting in EMA, not money to recover", (ev, rate, basis)
    # control: the same denial with its ordinary state keeps its dollars times the rate
    store.conn.execute("UPDATE findings SET state_rule='open' WHERE finding_id='F1'")
    store.conn.commit()
    selfcheck.apply_expected_values(store.conn, rates)
    assert store.conn.execute("SELECT expected_value_cents FROM findings WHERE finding_id='F1'").fetchone()[0] == round(6764746 * 0.0469)


# ------------------------------------------------------------------- a claim EMA files under its plan's own product name
def test_unitedhealthcares_dual_complete_plan_is_its_medicare_advantage():
    """UnitedHealthcare's Dual Complete plans are its Medicare Advantage plans for people with Medicare and Medicaid (D-SNP):
    EMA names the payer so, and the remittances' group for the plan is UHC Medicare Advantage."""
    from remitwatch import codes
    assert codes.normalize_payer("United Healthcare Dual Complete") == ("UHC Medicare Advantage", "medicare_advantage")
    assert codes.normalize_payer("UHC DUAL COMPLETE") == ("UHC Medicare Advantage", "medicare_advantage")
    assert codes.normalize_payer("UnitedHealthcare") == ("UnitedHealthcare", "commercial")          # unchanged


def test_a_claim_no_payer_answered_is_answered_by_its_one_ema_claim_filed_under_the_plans_product_name(world, tmp_path):
    """K9 of the review of 2026-12-01. An 837 sent to UnitedHealthcare's Medicare Advantage plan; no 835 for the bill. EMA has
    exactly one claim of the same day, codes and charges, under no claim id the A/R or the map ties: filed under the
    plan's product name ('United Healthcare Dual Complete'), Resolved/Paid, the plan's payment posted after the send. The
    content bridge refused it as another payer's, so the claim was chased as never answered for over a year."""
    from remitwatch import ema_checks as ec
    store, lg = world
    plan = "United Healthcare Dual Complete"
    rows = [TS.charge(F.link_no(1), cpt="11102", amount=86.66, status="Resolved/Paid", primary=plan),
            TS.charge(F.link_no(1), cpt="17000", amount=60.64, status="Resolved/Paid", primary=plan),
            TS.charge(F.link_no(1), cpt="99213", amount=83.30, status="Resolved/Paid", primary=plan),
            TS.pay(F.link_no(1), "UHCPAPER1", 62.50, cpt="11102", payer=plan, primary=plan, posted=D(2026, 4, 1), status="Resolved/Paid"),
            TS.pay(F.link_no(1), "UHCPAPER1", 21.87, cpt="17000", payer=plan, primary=plan, posted=D(2026, 4, 1), status="Resolved/Paid"),
            TS.pay(F.link_no(1), "UHCPAPER1", 54.63, cpt="99213", payer=plan, primary=plan, posted=D(2026, 4, 1), status="Resolved/Paid"),
            TS.later()]
    TS.load(store, lg, tmp_path, rows)
    claim = {"claim_id": F.claim_id(1), "sent": "2026-03-12", "payer_group": "UnitedHealthcare Medicare Advantage",
             "lines": [(TS.S, "11102", 8666), (TS.S, "17000", 6064), (TS.S, "99213", 8330)]}
    got = ec.claim_answers(store.conn, [claim])[F.claim_id(1)]
    assert (got["link"], got["bridge"], got["answered"], got["how"]) == (F.link_no(1), "content", True, "paid"), got
    # another company's plan: still no bridge
    assert ec.claim_answers(store.conn, [dict(claim, payer_group="Humana Medicare Advantage")])[F.claim_id(1)]["link"] is None


# ---------------------------------------------------------- a denied line its payer paid in EMA, at the line's rank share
def _remit(store, **kw):
    from tests.test_guard_unposted_claims import remit
    return remit(store, **kw)


def _ln(code, charge, paid, adj=()):
    from tests.test_guard_unposted_claims import ln
    return ln(code, charge, paid, adj)


def test_a_denied_line_ema_shows_paid_at_the_payers_own_share_for_it_is_paid(world):
    """K9 (a Medicare line paid at its second-procedure share): Medicare paid 17313-51 $227.78, reversed the claim and
    answered it again denying the line (B15). EMA shows Medicare's later payment of $227.78 under a check no 835 carries:
    what its own 835 paid for the line before, so the denial is paid, though that is under half of the line's $577.31
    charge. A payment under that share, or another payer's, is not."""
    from remitwatch import ema_checks as ec
    store, _lg = world
    pcn = F.claim_id(1)
    _remit(store, trace="MCR0001", paid_on="2026-03-21", payer="KY MEDICARE",
           claims=[{"pcn": pcn, "status": "19", "cfi": "MB", "lines": [_ln("17313", 577.31, 227.78, [("CO", "59", 288.65)])]}])
    _remit(store, trace="MCR0002", paid_on="2026-03-31", payer="KY MEDICARE",
           claims=[{"pcn": pcn, "status": "22", "cfi": "MB", "lines": [_ln("17313", -577.31, -227.78, [("CO", "59", -288.65)])]},
                   {"pcn": pcn, "status": "19", "cfi": "MB", "lines": [_ln("17313", 577.31, 0, [("CO", "B15", 577.31)])]}])
    f = {"category": "denial", "paid_cents": 0, "patient_control_number": pcn, "procedure_code": "17313", "service_date": TS.S,
         "payer_group": "Medicare KY (CGS J15)", "claim_key": "x", "expected_cents": 57731}
    assert "what its own 835 paid" in (ec._paid_at_rank(store.conn, f, {"balance": 5773}, 22778) or "")
    assert ec._paid_at_rank(store.conn, f, {"balance": 0}, 15000) is None                  # under the payer's share
    assert ec._paid_at_rank(store.conn, dict(f, payer_group="Humana Medicare Advantage"), {"balance": 0}, 22778) is None
    assert ec._paid_at_rank(store.conn, dict(f, category="underpayment"), {"balance": 0}, 22778) is None


def test_a_denied_line_ranked_below_a_procedure_the_payer_paid_is_paid_at_its_rank_share(world):
    """K9 (a Medicare Advantage line paid in EMA at half its fee): the plan paid 13121 in full and denied 17313 (CO-96); EMA
    later shows the plan's payment of $257.98 on 17313, a check no 835 carries, the line closed. Ranked below the procedure
    the plan paid that day, the line's share is under half of its $548.44 expected: paid. With money still open on the line,
    or a token payment, it is not."""
    from remitwatch import ema_checks as ec
    store, _lg = world
    pcn = F.claim_id(2)
    tk = _remit(store, trace="HUM0001", paid_on="2026-03-17", payer="HUMANA",
                claims=[{"pcn": pcn, "cfi": "16", "lines": [_ln("13121", 386.31, 345.26, [("CO", "45", 19.32), ("PR", "2", 14.68)]),
                                                             _ln("17313", 577.01, 0, [("CO", "96", 577.01)])]}])
    ck = store.conn.execute("SELECT claim_key FROM claims WHERE transaction_key = ?", (tk,)).fetchone()[0]
    f = {"category": "denial", "paid_cents": 0, "patient_control_number": pcn, "procedure_code": "17313", "service_date": TS.S,
         "payer_group": "Humana Medicare Advantage", "claim_key": ck, "expected_cents": 54844}
    assert "ranked below another it paid" in (ec._paid_at_rank(store.conn, f, {"balance": 0}, 25798) or "")
    assert ec._paid_at_rank(store.conn, f, {"balance": 2000}, 25798) is None               # the line is still open
    assert ec._paid_at_rank(store.conn, f, {"balance": 0}, 2500) is None                   # a token payment
    assert ec._paid_at_rank(store.conn, dict(f, claim_key="another"), {"balance": 0}, 25798) is None   # nothing ranked it


# ------------------------------------------------------------------------ a 'previously paid' answer finds the payment
def test_a_previously_paid_answer_closes_on_the_payment_ema_shows():
    """K9 (a claim sent again, answered CO-B13): the payer says it paid this before, and EMA shows its payment of $224.95
    posted two days earlier under a check: that answer and that posting are the proof. With no such posting, or another
    payer's, or an answer that is no B13, nothing is proven."""
    from remitwatch import states
    item = {"payment_date": "2026-11-27", "payer_group": "Medicare IN (WPS J8)"}
    pay = {"cents": 22495, "check": "MCR9", "posted": "2026-12-30", "group": "Medicare IN (WPS J8)", "payer": "Medicare Test Region"}
    ans = {"date": "2027-01-01", "paid": 0, "codes": ["CO-B13"], "group": "Medicare IN (WPS J8)", "source": "835"}   # across the year end
    fx = {"item": item, "ema": {"pays": [pay]}}
    got = states.previously_paid(fx, ans)
    assert got and got["rule"] == "paid_before_b13" and got["cents"] == 22495 and "$224.95" in got["text"]
    assert states.previously_paid(fx, dict(ans, codes=["CO-16"])) is None
    assert states.previously_paid({"item": item, "ema": {"pays": [dict(pay, group="Humana")]}}, ans) is None
    assert states.previously_paid({"item": item, "ema": {"pays": [dict(pay, posted="2026-11-01")]}}, ans) is None   # before the denial
    assert states.previously_paid({"item": item, "ema": {"pays": [dict(pay, posted="2027-01-05")]}}, ans) is None   # well after the answer
    assert states.previously_paid({"item": item, "ema": {"pays": [dict(pay, cents=0)]}}, ans) is None
    assert states.previously_paid({"item": item, "ema": {"pays": []}}, ans) is None
    assert states.previously_paid(fx, None) is None


# ---------------------------------------------------------------- a service another Medicare contractor paid
def test_a_denial_by_one_medicare_contractor_of_a_service_another_paid_is_done():
    """K9 (a skin substitute denied by one Medicare contractor): the other contractor, the one that covers the service, paid
    it as first payer on its own 835: nothing to ask of the one that denied it. Not when the payment was reversed, is a
    small part of the service, or came from a plan that is not a Medicare contractor."""
    from remitwatch import states
    item = {"category": "denial", "paid_cents": 0, "payer_kind": "medicare", "payer_group": "Medicare IN (WPS J8)",
            "procedure_code": "Q4316", "service_date": "2028-02-29", "expected_cents": 6764746}
    paid = {"date": "2028-04-03", "status": "19", "paid": 5303561, "code": "Q4316", "svc": "2028-02-29", "payer": "KY MEDICARE", "cfi": "MB"}   # a leap day
    fx = {"item": item, "r835": {"rows": [paid]}}
    got = states.paid_by_another_contractor(fx)
    assert got and got["rule"] == "paid_other_contractor" and got["cents"] == 5303561 and "another Medicare contractor" in got["text"]
    assert states.paid_by_another_contractor({"item": item, "r835": {"rows": [dict(paid, reversed_by="x")]}}) is None
    assert states.paid_by_another_contractor({"item": item, "r835": {"rows": [dict(paid, paid=100000)]}}) is None
    assert states.paid_by_another_contractor({"item": item, "r835": {"rows": [dict(paid, payer="HUMANA CARE PLAN", cfi="16")]}}) is None
    assert states.paid_by_another_contractor({"item": item, "r835": {"rows": [dict(paid, payer="MEDICARE OF INDIANA")]}}) is None
    assert states.paid_by_another_contractor({"item": dict(item, paid_cents=500), "r835": {"rows": [paid]}}) is None
