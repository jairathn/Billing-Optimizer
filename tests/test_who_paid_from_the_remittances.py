"""
Who paid a line EMA shows settled is read from the remittances on file, and asked of a person only when they cannot say.

The read of the billers' list, 24 Dec 2026: 33 items told a biller to "find which payer paid and whether it settles this
service". Every payment on 30 of them was on a remittance RemitWatch holds: it had paid the claim's other line of the same
code, or the payer had taken it back since, or it was the other insurer's part, or EMA held it on the wrong line. So
states.ema_money reads each payment EMA posted against the remittances and says what it is for the item's denial:

- the code's other line's, on the wrong line, taken back, another payer's part: the denial is worked, with those words;
- the item's own payer's payment with the patient's reaching the usual price, or a payment sent to the patient who then paid
  the practice: settled;
- money no remittance on file explains: the question stays, and names the payment, its payer, its day and its check's end.

Invented patients, claims, checks and amounts only, on the file store and on the compact image.
"""
from __future__ import annotations

import pytest

from remitwatch import hindsight, states, story
from tests import ema_fixtures as F
from tests.test_scoreboard_year import store  # noqa: F401  (store: the file store and the compact image)
from tests.test_states import (SVC, D, P, _env, adj, charge, item, later, ledger, line_key, ln, load, patient_pay,  # noqa: F401
                               pay, remit, state)

LINK = F.link_no(1)
CODE = "11402"
MEDICARE, KY = "KY MEDICARE TEST", "Medicare KY (CGS J15)"
QUESTION = "no remittance on file says what it paid"


def _denied_item(store, tk, i=0, j=0, **kw) -> None:
    f = {"signal": "DENIED_MISSING_INFO", "carc": "16", "actionable": "correct_and_resubmit", "title": "Denied: missing information",
         "procedure_code": CODE, "billed_code": CODE, "charge_cents": 20000, "expected_cents": 9000, "shortfall_cents": 9000,
         "line_key": line_key(store, tk, i, j), "claim_key": f"{tk}-{i}", "transaction_key": tk}
    item(store, **{**f, **kw})


def _says(store) -> str:
    x = story.explain(store.conn, "F1", today="2026-05-03")
    return f"{x['verdict']['sentence']} | {x['next_step']['action']}"


def _two_lesions(store, *, second_paid=80) -> str:
    """One claim, the code on it twice: the first line refused, the second paid."""
    return remit(store, trace=F.check_no(1), paid_on="2026-03-28", claims=[{"pcn": F.claim_id(1), "pccn": "PCN-A", "received": "2026-03-05",
        "lines": [ln(CODE, 200, 0, [("CO", "16", 200)], lcn="1"), ln(CODE, 200, second_paid, [("CO", "45", 200 - second_paid)], lcn="2")]}])


def test_the_claims_other_line_of_the_code_paid_so_the_refused_one_is_worked(store, ledger, tmp_path):
    """EMA keeps one line for a claim's code and day: the refused lesion and the paid one show there as one settled line."""
    tk = _two_lesions(store)
    _denied_item(store, tk)
    load(store, ledger, tmp_path, [charge(LINK, cpt=CODE, amount=400), pay(LINK, F.check_no(1), 80, cpt=CODE),
                                   adj(LINK, "CO-45", 120, cpt=CODE, contractual=True), adj(LINK, "CO-16", 200, cpt=CODE), later()])
    st = state(store)
    assert (st["work_state"], st["rule"]) == ("work_now", "open"), (st["rule"], st["state_basis"])
    assert "$80.00" in st["state_basis"] and "other" in st["state_basis"], st["state_basis"]
    assert "which payer paid" not in _says(store) and "Mar 31, 2026" not in _says(store), _says(store)


def test_a_check_that_paid_nothing_on_this_service_is_on_the_wrong_line_in_ema(store, ledger, tmp_path):
    """The remittance of the check EMA posted on the line is on file, and it paid another service: EMA holds it on the wrong line."""
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-28", claims=[{"pcn": F.claim_id(1), "pccn": "PCN-A", "received": "2026-03-05",
        "lines": [ln(CODE, 200, 0, [("CO", "16", 200)], lcn="1"), ln("88305", 150, 60, [("CO", "45", 90)], lcn="2")]}])
    _denied_item(store, tk)
    load(store, ledger, tmp_path, [charge(LINK, cpt=CODE, amount=200), pay(LINK, F.check_no(1), 60, cpt=CODE),
                                   adj(LINK, "CO-45", 140, cpt=CODE, contractual=True), later()])
    st = state(store)
    assert (st["work_state"], st["rule"]) == ("work_now", "open"), (st["rule"], st["state_basis"])
    assert "move it to its own line in EMA" in st["state_basis"], st["state_basis"]


@pytest.mark.parametrize("withheld", [0, 60])
def test_a_check_that_brought_less_than_the_money_is_not_where_it_came_from(store, ledger, tmp_path, withheld):
    """EMA shows $60 of another insurer on the refused line, under the number of the payer's own $0 remittance. A check that paid
    nothing cannot have brought $60, so nobody here knows who paid it: the question stays and names the payment as EMA does
    (before: "from Aetna's check, move it to its own line"). A check that paid $60 on another service and was held back to $0
    for an old debt did bring it: that money is on the wrong line."""
    lines = [ln(CODE, 200, 0, [("CO", "16", 200)], lcn="1")] + ([ln("88305", 150, withheld, [("CO", "45", 150 - withheld)], lcn="2")] if withheld else [])
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-28", payer="AETNA", plb=[("WO", "OLD DEBT", withheld)] if withheld else (),
               claims=[{"pcn": F.claim_id(1), "pccn": "PCN-A", "received": "2026-03-05", "lines": lines}])
    store.conn.execute("UPDATE transactions SET payment_amount_cents=0 WHERE transaction_key=?", (tk,))
    store.conn.commit()
    _denied_item(store, tk, payer_name="AETNA", payer_group="Aetna", payer_kind="commercial")
    load(store, ledger, tmp_path, [charge(LINK, cpt=CODE, amount=200), pay(LINK, F.check_no(1), 60, cpt=CODE),
                                   adj(LINK, "CO-45", 140, cpt=CODE, contractual=True), later()])
    st = state(store)
    if withheld:
        assert st["rule"] == "open" and "Aetna's check on Mar 28, 2026, which paid nothing on this service" in st["state_basis"], st["state_basis"]
    else:
        assert st["rule"] == "settled_in_ema" and QUESTION in st["state_basis"] and "$60.00 from Blue Cross Test Plan" in st["state_basis"], (
            st["rule"], st["state_basis"])


def _paid_then(store, *, took: str) -> str:
    """The payer paid the service, then took the payment back: by reversing its answer, or on a later check for the claim."""
    remit(store, trace=F.check_no(1), paid_on="2026-03-12", claims=[{"pcn": F.claim_id(1), "pccn": "PCN-A", "received": "2026-03-05",
          "lines": [ln(CODE, 200, 90, [("CO", "45", 110)], lcn="1")]}])
    back = [{"pcn": F.claim_id(1), "status": "22", "pccn": "PCN-A", "received": "2026-03-05",
             "lines": [ln(CODE, -200, -90, [("CO", "45", -110)], lcn="1")]}] if took == "reversed" else []
    return remit(store, trace=F.check_no(2), paid_on="2026-04-10", claims=[*back, {
        "pcn": F.claim_id(1), "pccn": "PCN-B", "received": "2026-03-05", "lines": [ln(CODE, 200, 0, [("CO", "16", 200)], lcn="1")]}])


def test_money_the_payer_took_back_settles_nothing(store, ledger, tmp_path):
    tk = _paid_then(store, took="reversed")
    _denied_item(store, tk, i=1, payment_date="2026-04-10")
    load(store, ledger, tmp_path, [charge(LINK, cpt=CODE, amount=200), pay(LINK, F.check_no(1), 90, cpt=CODE, posted=D(2026, 3, 14)),
                                   adj(LINK, "CO-45", 110, cpt=CODE, contractual=True, posted=D(2026, 3, 14)), later()])
    st = state(store)
    assert (st["work_state"], st["rule"]) == ("work_now", "open"), (st["rule"], st["state_basis"])
    assert "took it back on Apr 10, 2026" in st["state_basis"], st["state_basis"]


def test_a_recoupment_named_for_the_claim_takes_back_a_payment_on_no_remittance(store, ledger, tmp_path):
    """EMA posted a payment from a check no remittance on file carries, the payer refused the claim, and a later remittance recoups it."""
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-28", claims=[{"pcn": F.claim_id(1), "pccn": "PCN-A", "received": "2026-03-05",
        "lines": [ln(CODE, 200, 0, [("CO", "16", 200)], lcn="1")]}])
    remit(store, trace=F.check_no(3), paid_on="2026-04-22", plb=[("WO", f"PCN-A {F.claim_id(1)}", 90)], claims=[
        {"pcn": F.claim_id(5), "pccn": "PCN-Z", "received": "2026-03-20", "lines": [ln("99213", 150, 100, [("CO", "45", 50)], lcn="1")]}])
    _denied_item(store, tk)
    load(store, ledger, tmp_path, [charge(LINK, cpt=CODE, amount=200), pay(LINK, "NOERA07", 90, cpt=CODE, posted=D(2026, 3, 20)),
                                   adj(LINK, "CO-45", 110, cpt=CODE, contractual=True, posted=D(2026, 3, 20)),
                                   pay(LINK, F.check_no(1), 0, cpt=CODE, posted=D(2026, 3, 31)), later()])
    st = state(store)
    assert (st["work_state"], st["rule"]) == ("work_now", "open"), (st["rule"], st["state_basis"])
    assert "took it back on Apr 22, 2026" in st["state_basis"], st["state_basis"]


def test_the_second_payers_part_never_answers_the_first_payers_refusal(store, ledger, tmp_path):
    """Medicare paid, the second payer paid its share, and then Medicare took its answer back and refused the service."""
    remit(store, trace=F.check_no(1), paid_on="2026-03-12", payer=MEDICARE, claims=[{"pcn": F.claim_id(1), "cfi": "MB", "pccn": "PCN-A",
          "received": "2026-03-05", "status": "19", "lines": [ln(CODE, 200, 72, [("CO", "45", 110), ("PR", "2", 18)], lcn="1")]}])
    remit(store, trace=F.check_no(2), paid_on="2026-03-20", claims=[{"pcn": F.claim_id(1), "status": "2", "pccn": "PCN-B", "received": "2026-03-14",
        "lines": [ln(CODE, 200, 18, [("OA", "23", 182)], lcn=None)]}])
    tk = remit(store, trace=F.check_no(3), paid_on="2026-04-10", payer=MEDICARE, claims=[
        {"pcn": F.claim_id(1), "cfi": "MB", "status": "22", "pccn": "PCN-A", "received": "2026-03-05",
         "lines": [ln(CODE, -200, -72, [("CO", "45", -110), ("PR", "2", -18)], lcn="1")]},
        {"pcn": F.claim_id(1), "cfi": "MB", "status": "1", "pccn": "PCN-C", "received": "2026-04-02",
         "lines": [ln(CODE, 200, 0, [("CO", "B15", 200)], lcn="1")]}])
    _denied_item(store, tk, i=1, signal="DENIED_MISSING_PRIMARY", carc="B15", payment_date="2026-04-10", payer_name=MEDICARE, payer_group=KY,
                 payer_kind="medicare")
    both = {"primary": P["medicare"], "secondary": P["bcbs"]}
    load(store, ledger, tmp_path, [charge(LINK, cpt=CODE, amount=200, payer=P["medicare"], **both),
                                   pay(LINK, F.check_no(1), 72, cpt=CODE, posted=D(2026, 3, 14), payer=P["medicare"], **both),
                                   adj(LINK, "CO-45", 110, cpt=CODE, contractual=True, posted=D(2026, 3, 14), payer=P["medicare"], **both),
                                   pay(LINK, F.check_no(2), 18, cpt=CODE, posted=D(2026, 3, 22), **both), later()])
    st = state(store)
    assert (st["work_state"], st["rule"]) == ("work_now", "open"), (st["rule"], st["state_basis"])
    assert "$72.00 on Mar 12, 2026 and took it back on Apr 10, 2026" in st["state_basis"], st["state_basis"]
    assert "part as second payer" in st["state_basis"], st["state_basis"]


def _share_refused(store, ledger, tmp_path, *, named: str, posted=D(2026, 3, 12)) -> dict:
    """Medicare paid $140.00 of $200.00 and left $40.00; the second payer refused it, and only EMA says so (no remittance of either is
    on file). `named`: the payer EMA names first on the line."""
    item(store, signal="DENIED_ENROLLMENT", carc="208", actionable="appeal", title="Denied: provider not enrolled", procedure_code=CODE,
         billed_code=CODE, charge_cents=20000, expected_cents=4000, shortfall_cents=4000, payment_date="2026-03-19",
         ema_link=LINK, evidence={"lines": [[CODE, SVC.isoformat()]], "ema_link": LINK, "source": "production"})
    both = {"primary": named, "secondary": "Blue Cross Medicaid Test"}
    load(store, ledger, tmp_path, [charge(LINK, cpt=CODE, amount=200, payer=P["medicare"], **both),
                                   pay(LINK, "MCR0001", 140, cpt=CODE, posted=posted, payer=P["medicare"], **both),
                                   adj(LINK, "CO-253", 20, cpt=CODE, contractual=True, posted=posted, payer=P["medicare"], **both),
                                   pay(LINK, "BCT0001", 0, cpt=CODE, posted=D(2026, 3, 19), **both),
                                   adj(LINK, "CO-208", 40, cpt=CODE, posted=D(2026, 3, 19), **both), later()])
    return state(store)


def test_the_first_payers_payment_is_no_question_beside_a_later_payers_refusal(store, ledger, tmp_path):
    """EMA's line is closed (the refused share is written off on it), and nobody asks who paid: the payer EMA names first did, a week
    before the other one refused what it left. EMA calls the refusing payer by another of its names."""
    st = _share_refused(store, ledger, tmp_path, named=P["medicare"])
    assert (st["work_state"], st["rule"]) == ("work_now", "open"), (st["rule"], st["state_basis"])
    assert "$140.00 as first payer, and this is the part it left" in st["state_basis"], st["state_basis"]


def test_a_payment_by_a_payer_ema_does_not_name_first_is_still_asked(store, ledger, tmp_path):
    st = _share_refused(store, ledger, tmp_path, named=P["commercial"])
    assert st["rule"] == "settled_in_ema" and "$140.00" in st["state_basis"], (st["rule"], st["state_basis"])


@pytest.mark.parametrize("patient,rule", [(90, "moved_to_patient"), (0, "bill_patient")], ids=["the_patient_paid", "the_patient_has_not"])
def test_a_payment_the_payer_sent_to_the_patient(store, ledger, tmp_path, patient, rule):
    """Reason 100: the payer allowed the service and sent its money to the patient. Where the patient paid the practice it is
    settled; where they have not, the patient is billed. It is never a denial to appeal."""
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-28", claims=[{"pcn": F.claim_id(1), "pccn": "PCN-A", "received": "2026-03-05",
        "lines": [ln(CODE, 200, 0, [("CO", "16", 200)], lcn="1")]}])
    remit(store, trace=F.check_no(2), paid_on="2026-04-10", claims=[{"pcn": F.claim_id(1), "pccn": "PCN-B", "received": "2026-04-01",
        "lines": [ln(CODE, 200, 0, [("CO", "45", 110), ("PI", "100", 90)], lcn="1")]}])
    _denied_item(store, tk)
    load(store, ledger, tmp_path, [charge(LINK, cpt=CODE, amount=200), pay(LINK, F.check_no(2), 0, cpt=CODE, posted=D(2026, 4, 12)),
                                   adj(LINK, "CO-45", 110, cpt=CODE, contractual=True, posted=D(2026, 4, 12)),
                                   *([patient_pay(patient, cpt=CODE, posted=D(2026, 4, 20))] if patient else []), later()])
    st = state(store)
    assert st["rule"] == rule, (st["rule"], st["state_basis"])
    assert st["work_state"] == ("done" if patient else "work_now") and "to the patient" in st["state_basis"], st["state_basis"]


@pytest.mark.parametrize("supplement,asks,says", [(18, "$72.00", "has paid it"), (10, "$80.00", "has paid $10.00 of it"), (0, "$90.00", None)],
                         ids=["the_whole_share", "part_of_it", "nothing"])
def test_the_share_the_next_payer_paid_is_not_billed_to_the_patient_too(store, ledger, tmp_path, supplement, asks, says):
    """Reason 100 beside coinsurance: the payer sent its $72.00 to the patient and left $18.00, which the supplement paid the practice."""
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-28", payer=MEDICARE, claims=[{"pcn": F.claim_id(1), "cfi": "MB", "pccn": "PCN-A",
        "received": "2026-03-05", "lines": [ln(CODE, 200, 0, [("CO", "16", 200)], lcn="1")]}])
    remit(store, trace=F.check_no(2), paid_on="2026-04-10", payer=MEDICARE, claims=[{"pcn": F.claim_id(1), "cfi": "MB", "pccn": "PCN-B",
        "received": "2026-04-01", "lines": [ln(CODE, 200, 0, [("CO", "45", 110), ("OA", "100", 72), ("PR", "2", 18)], lcn="1")]}])
    remit(store, trace=F.check_no(3), paid_on="2026-04-20", payer="TEST MEDIGAP LIFE", claims=[{"pcn": F.claim_id(1), "status": "2", "pccn": "SUP-A",
        "received": "2026-04-12", "lines": [ln(CODE, 200, supplement, [("OA", "23", 182), *([("PR", "2", 18 - supplement)] if supplement < 18 else [])], lcn="1")]}])
    _denied_item(store, tk, payer_group="Medicare KY (CGS J15)", payer_kind="medicare")
    st = state(store)
    # (no EMA report covers the visit, so nobody can see here whether the patient paid the practice; tests/test_payment_sent_to_the_patient.py)
    assert st["rule"] == "cant_check_patient" and states.usd(st["size_cents"]) == asks, (st["rule"], st["size_cents"], st["state_basis"])
    assert (says in st["state_basis"]) if says else ("has paid" not in st["state_basis"]), st["state_basis"]


@pytest.mark.parametrize("who,on,paid,asks,says", [
    ("TEST MEDIGAP LIFE", "2026-04-20", 25, "$72.00", "has paid it"), ("TEST MEDIGAP LIFE", "2026-04-02", 18, "$90.00", None), (MEDICARE, "2026-04-20", 6, "$90.00", None)],
    ids=["more_than_the_share", "before_that_answer", "the_same_payer"])
def test_only_what_the_next_payer_paid_of_the_share_since_comes_off_it(store, ledger, tmp_path, who, on, paid, asks, says):
    """More than the share takes off the share alone (the payer's $72.00 is still with the patient); a payment from before that answer
    was for an earlier one, and the same payer's own small payment is not the next payer's."""
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-28", payer=MEDICARE, claims=[{"pcn": F.claim_id(1), "cfi": "MB", "pccn": "PCN-A",
        "received": "2026-03-05", "lines": [ln(CODE, 200, 0, [("CO", "16", 200)], lcn="1")]}])
    remit(store, trace=F.check_no(2), paid_on="2026-04-10", payer=MEDICARE, claims=[{"pcn": F.claim_id(1), "cfi": "MB", "pccn": "PCN-B",
        "received": "2026-04-01", "lines": [ln(CODE, 200, 0, [("CO", "45", 110), ("OA", "100", 72), ("PR", "2", 18)], lcn="1")]}])
    remit(store, trace=F.check_no(3), paid_on=on, payer=who, claims=[{"pcn": F.claim_id(1), "status": "1" if who == MEDICARE else "2", "pccn": "SUP-A",
        "received": on, "lines": [ln(CODE, 200, paid, [("OA", "23", 200 - paid)], lcn="1")]}])
    _denied_item(store, tk, payer_group="Medicare KY (CGS J15)", payer_kind="medicare")
    st = state(store)
    # (no EMA report covers the visit, so nobody can see here whether the patient paid the practice; tests/test_payment_sent_to_the_patient.py)
    assert st["rule"] == "cant_check_patient" and states.usd(st["size_cents"]) == asks, (st["rule"], st["size_cents"], st["state_basis"])
    assert (says in st["state_basis"]) if says else ("has paid" not in st["state_basis"]), st["state_basis"]


@pytest.mark.parametrize("patient,done", [(60, True), (10, False)], ids=["reaches_the_price", "still_short"])
def test_the_same_payers_payment_and_the_patients_reach_the_price(store, ledger, tmp_path, patient, done):
    """Refused, then answered again on a check with no remittance on file: the payer paid $20.00 of the usual $90.00, the patient the
    rest. $20.00 alone proves nothing."""
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-28", claims=[{"pcn": F.claim_id(1), "pccn": "PCN-A", "received": "2026-03-05",
        "lines": [ln(CODE, 200, 0, [("CO", "16", 200)], lcn="1")]}])
    _denied_item(store, tk)
    load(store, ledger, tmp_path, [charge(LINK, cpt=CODE, amount=200), pay(LINK, F.check_no(1), 0, cpt=CODE),
                                   pay(LINK, "NOERA09", 20, cpt=CODE, posted=D(2026, 4, 20)), patient_pay(patient, cpt=CODE, posted=D(2026, 4, 25)),
                                   adj(LINK, "CO-45", 180 - patient, cpt=CODE, contractual=True, posted=D(2026, 4, 20)), later()])
    st = state(store)
    assert (st["rule"] == "paid_later_ema") == done, (st["rule"], st["state_basis"])
    if done:
        assert st["work_state"] == "done" and "$20.00" in st["state_basis"] and "$60.00 by the patient" in st["state_basis"], st["state_basis"]


def test_a_service_sent_twice_and_paid_once_is_paid(store, ledger, tmp_path):
    """The practice did it once (EMA charged it once) and sent it on two claims under two line numbers. One answer refused it, the
    other paid it: it is one service, not 'the other lesion'."""
    tk = remit(store, trace=F.check_no(1), paid_on="2026-03-28", claims=[{"pcn": F.claim_id(1), "pccn": "PCN-A", "received": "2026-03-05",
        "lines": [ln(CODE, 200, 0, [("CO", "16", 200)], lcn="1")]}])
    remit(store, trace=F.check_no(2), paid_on="2026-04-10", claims=[{"pcn": F.claim_id(1, sub=2), "pccn": "PCN-B", "received": "2026-04-01",
        "lines": [ln(CODE, 200, 90, [("CO", "45", 110)], lcn="7")]}])
    _denied_item(store, tk)
    load(store, ledger, tmp_path, [charge(LINK, cpt=CODE, amount=200), pay(LINK, F.check_no(2), 90, cpt=CODE, posted=D(2026, 4, 12)),
                                   adj(LINK, "CO-45", 110, cpt=CODE, contractual=True, posted=D(2026, 4, 12)), later()])
    st = state(store)
    assert st["work_state"] == "done", (st["rule"], st["state_basis"])


def test_money_no_remittance_explains_is_asked_with_its_payer_day_and_check(store, ledger, tmp_path):
    """The two lines of the code were refused and paid, and EMA holds a third payment no remittance on file carries: only a person can
    tell what it paid. The question names it."""
    tk = _two_lesions(store)
    _denied_item(store, tk)
    load(store, ledger, tmp_path, [charge(LINK, cpt=CODE, amount=400), pay(LINK, F.check_no(1), 80, cpt=CODE),
                                   pay(LINK, "NOERA4417", 88, cpt=CODE, posted=D(2026, 4, 20), payer=P["commercial"]),
                                   adj(LINK, "CO-45", 232, cpt=CODE, contractual=True), later()])
    st = state(store)
    assert (st["work_state"], st["rule"]) == ("work_now", "settled_in_ema"), (st["rule"], st["state_basis"])
    said = _says(store)
    for text in (st["state_basis"], said):
        assert "$88.00" in text and "Apr 20, 2026" in text and "4417" in text and "$80.00" not in text, text
    assert QUESTION in st["state_basis"] and len(st["state_basis"]) <= 300, st["state_basis"]


def test_another_lines_payment_closes_nothing_in_hindsight(store, ledger, tmp_path):
    """An appeal a person sent before the app was told is found by what came in after it: money for the claim's other line is none."""
    tk = _two_lesions(store, second_paid=0)
    _denied_item(store, tk)
    remit(store, trace=F.check_no(2), paid_on="2026-04-10", claims=[{"pcn": F.claim_id(1), "pccn": "PCN-A", "received": "2026-03-05",
          "lines": [ln(CODE, 200, 85, [("CO", "45", 115)], lcn="2")]}])
    load(store, ledger, tmp_path, [charge(LINK, cpt=CODE, amount=400), pay(LINK, F.check_no(2), 85, cpt=CODE, posted=D(2026, 4, 12)),
                                   adj(LINK, "CO-45", 115, cpt=CODE, contractual=True, posted=D(2026, 4, 12)), later()])
    f = dict(store.conn.execute("SELECT * FROM findings WHERE finding_id='F1'").fetchone())
    fx = states.facts_of(store.conn, [f], today="2026-05-03")["F1"]
    assert not [t for t in hindsight.touches(fx) if int(t.get("cents") or 0) > 0], hindsight.touches(fx)


def test_a_takeback_ema_never_posted_comes_before_the_patients_bill(store, ledger, tmp_path):
    """The payer paid $40.00 of a visit, took it back and put the visit on the patient (PR-200, no coverage that day). EMA shows the
    $40.00 and a closed line, so nobody is billed until the takeback is posted: the item says so first."""
    remit(store, trace=F.check_no(1), paid_on="2026-03-12", claims=[{"pcn": F.claim_id(1), "pccn": "PCN-A", "received": "2026-03-05",
          "lines": [ln(CODE, 200, 40, [("CO", "45", 130), ("PR", "3", 30)], lcn="1")]}])
    tk = remit(store, trace=F.check_no(2), paid_on="2026-04-10", claims=[
        {"pcn": F.claim_id(1), "status": "22", "pccn": "PCN-A", "received": "2026-03-05",
         "lines": [ln(CODE, -200, -40, [("CO", "45", -130), ("PR", "3", -30)], lcn="1")]},
        {"pcn": F.claim_id(1), "status": "4", "pccn": "PCN-A", "received": "2026-03-05", "lines": [ln(CODE, 200, 0, [("PR", "200", 200)], lcn="1")]}])
    _denied_item(store, tk, i=1, signal="CLAIM_DENIED_UNPAID", carc="200", actionable="patient", payment_date="2026-04-10")
    load(store, ledger, tmp_path, [charge(LINK, cpt=CODE, amount=200), pay(LINK, F.check_no(1), 40, cpt=CODE, posted=D(2026, 3, 14)),
                                   adj(LINK, "CO-45", 130, cpt=CODE, contractual=True, posted=D(2026, 3, 14)),
                                   patient_pay(30, cpt=CODE, posted=D(2026, 3, 20)), later()])
    st = state(store)
    assert (st["work_state"], st["rule"]) == ("work_now", "bill_patient_denial"), (st["rule"], st["state_basis"])
    assert "$40.00 it took back on Apr 10, 2026: post that first" in st["state_basis"], st["state_basis"]
    act = story.explain(store.conn, "F1", today="2026-05-03")["next_step"]["instructions"]
    assert act.index("takeback of $40.00") < act.index("next statement") and "$170.00" in act, act
