"""
A person's write-off stands though another insurer answered later and said nothing new.

The read of the billers' list, 24 Dec 2026: Medicare refused a visit as bundled, a person wrote the whole charge off in EMA
three months later, and weeks after that the supplement answered the forwarded claim with $0 and "what the payer before me
did" (OA-23). The item stayed on Work now, because the write-off counted only when it came after the last answer of any
payer. Another payer's answer that paid nothing and refused nothing for a reason of its own changes nothing about the
refusal the person decided, so the write-off is read against the answers that do: the item's own payer's, and another
payer's that paid the line. (The whole charge written off is the line given up: another payer that refuses it after that
brings no work back either, tests/test_a_line_a_person_closed.py.)

The same read: the last few dollars of a surgery two insurers had paid, written off with a payer's reason on a day no
remittance was posted. Under the small-balance limit no write-off counted as a person's. One that is the item's own amount
to the cent, with a payer's reason on it, now does; EMA's own small-balance adjustment still does not.

Invented patients, claims, checks and amounts only, on the file store and on the compact image.
"""
from __future__ import annotations

import datetime as dt

import pytest

from remitwatch import states
from tests import ema_fixtures as F
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_states import D, P, _env, adj, charge, item, later, ledger, line_key, ln, load, pay, remit  # noqa: F401

MEDICARE, MCARE = "KY MEDICARE TEST", "Medicare KY (CGS J15)"
SUPP, SUPP_EMA = "CIGNA MEDICARE SUPPLEMENT TEST", "Cigna Medicare Supplement Test"
VISIT = D(2025, 2, 10)
LINK = F.link_no(1)


def day(n: int) -> D:
    return VISIT + dt.timedelta(days=n)


def dd(n: int) -> str:
    return day(n).isoformat()


def _refused(s, **kw) -> None:
    """Medicare's $0 answer of a $128 visit, 32 days after it: bundled (CO-97, M80)."""
    tk = remit(s, trace=F.check_no(1), paid_on=dd(32), payer=MEDICARE,
               claims=[{"pcn": F.claim_id(1), "cfi": "MB", "received": dd(4), "status": "19",
                        "lines": [ln("99212", 128, 0, [("CO", "97", 128)], svc=VISIT.isoformat(), lcn="1", rmk=["M80"], mods="25")]}])
    f = {"signal": "EM_BUNDLED_MOD25", "category": "bundling", "carc": "97", "rarc": "M80", "actionable": "appeal",
         "procedure_code": "99212", "billed_code": "99212", "modifiers": "25", "charge_cents": 12800, "expected_cents": 5200,
         "shortfall_cents": 5200, "payment_date": dd(32), "service_date": VISIT.isoformat(), "payer_name": MEDICARE,
         "payer_group": MCARE, "payer_kind": "medicare", "appeal_deadline": dd(157),
         "deadline_basis": "Medicare redetermination: 120 days from the initial determination", "line_key": line_key(s, tk),
         "claim_key": f"{tk}-0", "transaction_key": tk}
    item(s, **{**f, **kw})


def _second(s, n: int, paid_on: int, adjs, paid=0, payer=SUPP, code="99212", status="2", cfi="MC") -> None:
    remit(s, trace=F.check_no(n), paid_on=dd(paid_on), payer=payer,
          claims=[{"pcn": F.claim_id(1), "cfi": cfi, "received": dd(36), "status": status,
                   "lines": [ln(code, 128, paid, adjs, svc=VISIT.isoformat(), lcn="1", mods="25")]}])


def _ema(s, ledger, tmp_path, *more, wo=134, reason="CO-97", amount=128, contractual=True) -> None:
    """EMA: the charge, Medicare's $0 posted the day after its answer, the write-off, and what else is given."""
    who = dict(cpt="99212", svc=VISIT)
    load(s, ledger, tmp_path, [
        charge(LINK, amount=128, primary=P["medicare"], payer=P["medicare"], **who),
        pay(LINK, F.check_no(1), 0, posted=day(33), payer=P["medicare"], **who),
        adj(LINK, reason, amount, posted=day(wo), payer=P["medicare"], contractual=contractual, status="Resolved/Other", **who),
        *more, later(posted=day(330))])


def _zero(n: int, posted: int, amount=0, payer=SUPP_EMA, **kw):
    return pay(LINK, F.check_no(n), amount, posted=day(posted), payer=payer, cpt="99212", svc=VISIT, **kw)


def _state(s, today: int = 335) -> dict:
    f = dict(s.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    return states.state_of(s.conn, f, today=dd(today))


def _is_theirs(x: dict) -> None:
    assert (x["work_state"], x["rule"]) == ("accepted", "staff_writeoff"), (x["rule"], x["state_basis"])
    assert "Jun 24, 2025" in x["state_basis"], x["state_basis"]
    assert next(r for r in x["evidence"] if r["kind"] == "write_off")["date"] == dd(134)
    assert any(r["kind"] == "answer" and r["date"] in (dd(32), dd(33)) for r in x["evidence"]), x["evidence"]


def test_a_supplements_later_empty_answer_leaves_the_write_off_the_persons(store, ledger, tmp_path):
    """The supplement answered 160 days after the visit: $0, all of it "what the payer before me did" (OA-23)."""
    _refused(store)
    _second(store, 2, 160, [("OA", "23", 128)])
    _ema(store, ledger, tmp_path, _zero(2, 163))
    x = _state(store)
    _is_theirs(x)
    said = [r["text"] for r in x["evidence"] if r["kind"] == "answer" and r["date"] == dd(160)]
    assert said and "paid nothing" in said[0], x["evidence"]


def test_a_payment_of_nothing_ema_alone_shows_from_another_payer_changes_nothing(store, ledger, tmp_path):
    """The supplement's answer came before the write-off; months later EMA posted another check of its with $0 on the line,
    and no remittance on file has this service on that check."""
    _refused(store)
    _second(store, 2, 56, [("OA", "23", 128)])
    _ema(store, ledger, tmp_path, _zero(2, 60), _zero(3, 194))
    _is_theirs(_state(store))


@pytest.mark.parametrize("adjs", [[("OA", "23", 100), ("CO", "45", 28)], [("OA", "23", 76), ("PR", "2", 52)]],
                         ids=["contractual_beside_it", "the_rest_the_patients"])
def test_the_routine_reasons_beside_it_refuse_nothing(store, ledger, tmp_path, adjs):
    _refused(store)
    _second(store, 2, 160, adjs)
    _ema(store, ledger, tmp_path, _zero(2, 163))
    _is_theirs(_state(store))


def test_the_other_payers_own_refusal_after_the_whole_charge_was_written_off_brings_no_work_back(store, ledger, tmp_path):
    """The supplement refused the visit too, for a reason of its own (no authorization), after a person had written the whole
    charge off. The hand read of the whole list (24 Dec 2026) closed such lines: the line was given up, and the next insurer
    paid nothing for it either (tests/test_a_line_a_person_closed.py has the cases where it does come back)."""
    _refused(store)
    _second(store, 2, 160, [("CO", "197", 128)])
    _ema(store, ledger, tmp_path, _zero(2, 163))
    x = _state(store)
    assert (x["work_state"], x["rule"]) == ("accepted", "staff_writeoff"), (x["rule"], x["state_basis"])


def test_the_other_payers_refusal_ema_alone_shows_brings_no_work_back_either(store, ledger, tmp_path):
    """No remittance on file, but EMA posted the supplement's $0 with a refusal of its own that day."""
    _refused(store)
    _ema(store, ledger, tmp_path, _zero(3, 194, reason="CO-197"),
         adj(LINK, "CO-197", 1, posted=day(194), payer=SUPP_EMA, check=F.check_no(3), cpt="99212", svc=VISIT))
    x = _state(store)
    assert (x["work_state"], x["rule"]) == ("accepted", "staff_writeoff"), (x["rule"], x["state_basis"])


def test_the_other_payers_payment_after_the_write_off_is_not_decided_by_it(store, ledger, tmp_path):
    _refused(store)
    _second(store, 2, 160, [("OA", "23", 118)], paid=10)
    _ema(store, ledger, tmp_path, _zero(2, 163, amount=10))
    assert _state(store)["rule"] != "staff_writeoff"


def test_the_items_own_payers_later_answer_still_comes_after_the_write_off(store, ledger, tmp_path):
    """Medicare refused the visit again after the write-off, as bundled and with nothing but routine reasons: its own answer
    is news whatever it says."""
    _refused(store)
    remit(store, trace=F.check_no(4), paid_on=dd(200), payer=MEDICARE,
          claims=[{"pcn": F.claim_id(1), "cfi": "MB", "received": dd(190), "status": "1",
                   "lines": [ln("99212", 128, 0, [("CO", "45", 128)], svc=VISIT.isoformat(), lcn="1", mods="25")]}])
    _ema(store, ledger, tmp_path, pay(LINK, F.check_no(4), 0, posted=day(202), payer=P["medicare"], cpt="99212", svc=VISIT))
    assert _state(store)["rule"] != "staff_writeoff"


def test_a_write_off_on_the_day_the_other_payers_answer_was_posted_is_emas_posting(store, ledger, tmp_path):
    """The empty answer is set aside as news, never as a posting: money written off on its posting day is EMA's rule."""
    _refused(store)
    _second(store, 2, 160, [("OA", "23", 128)])
    _ema(store, ledger, tmp_path, _zero(2, 163), wo=163)
    assert _state(store)["rule"] != "staff_writeoff"


@pytest.mark.parametrize("split,theirs", [((52, 76), False), ((128,), True)], ids=["the_answers_own_split", "one_reason_later"])
def test_the_answers_own_split_posted_with_no_row_of_its_check_is_emas_posting(store, ledger, tmp_path, split, theirs):
    """EMA posted Medicare's $0 answer a week later with both its reasons to the cent (CO-45 $76, CO-97 $52) and kept no
    row of its check: that is the posting of the answer, never a person's write-off. The whole charge under one reason is a
    person's, as it always was."""
    adjs = [("CO", "97", split[0])] + ([("CO", "45", split[1])] if len(split) > 1 else [])
    tk = remit(store, trace=F.check_no(1), paid_on=dd(32), payer=MEDICARE,
               claims=[{"pcn": F.claim_id(1), "cfi": "MB", "received": dd(4), "status": "1",
                        "lines": [ln("99212", 128, 0, adjs, svc=VISIT.isoformat(), lcn="1", rmk=["M80"], mods="25")]}])
    item(store, signal="EM_BUNDLED_MOD25", category="bundling", carc="97", rarc="M80", actionable="appeal", procedure_code="99212",
         billed_code="99212", modifiers="25", charge_cents=12800, expected_cents=5200, shortfall_cents=5200, payment_date=dd(32),
         service_date=VISIT.isoformat(), payer_name=MEDICARE, payer_group=MCARE, payer_kind="medicare", appeal_deadline=dd(400),
         line_key=line_key(store, tk), claim_key=f"{tk}-0", transaction_key=tk)
    _second(store, 2, 160, [("OA", "23", 128)])
    who = dict(cpt="99212", svc=VISIT, posted=day(39), payer=P["medicare"], contractual=True)
    load(store, ledger, tmp_path, [
        charge(LINK, amount=128, cpt="99212", svc=VISIT, primary=P["medicare"], payer=P["medicare"]),
        *(adj(LINK, f"{g}-{c}", a, **who) for g, c, a in adjs), _zero(2, 163), later(posted=day(330))])
    x = _state(store)
    assert (x["rule"] == "staff_writeoff") is theirs, (x["rule"], x["state_basis"])


@pytest.mark.parametrize("adjs,theirs", [([("OA", "23", 128)], True), ([("OA", "23", 76), ("PR", "2", 52)], False)],
                         ids=["it_gave_nothing", "it_left_a_share_on_the_patient"])
def test_nothing_on_file_is_the_items_own_payers_so_every_answer_counts(store, ledger, tmp_path, adjs, theirs):
    """An item whose payer has no answer and no posting on file under its own name: nobody can say which answer is news, so
    each one counts. An answer after the write-off that gave nothing leaves the whole charge given up; one that put a share
    on the patient is news, and the write-off has to come after it."""
    _refused(store, payer_group="Testcare Health", payer_name="TESTCARE HEALTH")
    _second(store, 2, 160, adjs)
    _ema(store, ledger, tmp_path, _zero(2, 163))
    x = _state(store)
    assert (x["rule"] == "staff_writeoff") is theirs, (x["rule"], x["state_basis"])


# ------------------------------------------------------------------------------------------------- the last few dollars
def _surgery(s, ledger, tmp_path, *, left_cents=475, wo_reason="OA-274", wo=77, wo_amount=None) -> None:
    """A $950 surgery the first payer paid $744 on and the second $186: the last few dollars written off weeks later."""
    who = dict(cpt="14041", svc=VISIT)
    left = left_cents / 100
    amount = left if wo_amount is None else wo_amount
    item(s, signal="EMA_DENIED", category="denial", carc="OA-274", rarc=None, actionable="review", procedure_code="14041",
         billed_code="14041", charge_cents=95000, expected_cents=left_cents, shortfall_cents=left_cents, payment_date=None,
         service_date=VISIT.isoformat(), payer_name=P["bcbs"], payer_group="Anthem / BCBS", payer_kind="commercial",
         appeal_deadline=dd(800), deadline_basis="the payer's window", evidence={"ema_link": LINK})
    load(s, ledger, tmp_path, [
        charge(LINK, amount=950, primary=P["medicare"], secondary=P["bcbs"], payer=P["medicare"], **who),
        pay(LINK, F.check_no(1), 744, posted=day(25), payer=P["medicare"], **who),
        adj(LINK, "CO-253", 20 - left, posted=day(25), payer=P["medicare"], contractual=True, check=F.check_no(1), **who),
        pay(LINK, F.check_no(2), 186, posted=day(42), payer=P["bcbs"], **who),
        adj(LINK, wo_reason, amount, posted=day(wo), payer=P["bcbs"], status="Resolved/Other", **who),
        later(posted=day(330))])


def test_the_items_whole_small_amount_written_off_with_a_payers_reason_is_the_persons(store, ledger, tmp_path):
    _surgery(store, ledger, tmp_path)
    x = _state(store)
    assert (x["work_state"], x["rule"]) == ("accepted", "staff_writeoff"), (x["rule"], x["state_basis"])
    assert "$4.75" in x["state_basis"], x["state_basis"]


def test_emas_own_small_balance_adjustment_of_the_same_amount_is_nobodys_decision(store, ledger, tmp_path):
    _surgery(store, ledger, tmp_path, wo_reason="Adjustment - Small Balance")
    assert _state(store)["rule"] != "staff_writeoff"


def test_a_small_contractual_clean_up_of_the_same_amount_is_nobodys_decision(store, ledger, tmp_path):
    """CO-45 is the payer's price, never a refusal somebody decided about."""
    _surgery(store, ledger, tmp_path, wo_reason="CO-45")
    assert _state(store)["rule"] != "staff_writeoff"
