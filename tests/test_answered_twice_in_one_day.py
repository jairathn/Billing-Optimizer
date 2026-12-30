"""An insurer that answers a claim, turns that answer round and answers it again on ONE day (30 Dec 2026, invented data): the first
answer of the day is undone. The takeback ledger paired a reversal with a payment of an earlier day only, so the undone payment stood
beside the last one: a claim paid $45.00 and then $30.00 instead counted $75.00, and a claim the insurer had paid, taken back and then
refused read as paid, so its refusal was on no list. Where the claim's first answer is not on file (the archive starts in 2024) and the
day's answers do not add up to one that stands, a payment beside a reversal stays the repayment it was read as. Both kinds of store."""
from __future__ import annotations

import itertools

import pytest

from remitwatch import codes
from tests.m1_ledger_helpers import World, brief, left_on
from tests.review3.r3helpers import clm, sv
from tests.test_expected_amounts import usual

PCN, NEW = "CB0000300C017", "CB0000300C024"
CODE, CHARGE = "17110", "180.00"
D1, D2, D3 = "20260420", "20260601", "20260701"


@pytest.fixture(params=["file", "compact"])
def w(request, tmp_path):
    return World(tmp_path, request.param)


def paid(amount: str, *, back: bool = False, pcn: str = PCN, status: str = "1", lines: int = 1, code: str = CODE, charge: str = CHARGE) -> str:
    """An answer that pays each line `amount`, or (back) the reversal of one."""
    s, st = ("-", "22") if back else ("", status)
    rest = f"{float(charge) - float(amount):.2f}"
    return clm(pcn, st, f"{s}{float(charge) * lines:.2f}", f"{s}{float(amount) * lines:.2f}",
               sv(code, s + charge, s + amount, -1 if back else 1, f"CAS*CO*45*{s}{rest}~", allowed=s + amount) * lines, payer_ctl="PC300")


def refused(*, back: bool = False, status: str = "1", reason: str = "50", pcn: str = PCN) -> str:
    s, st = ("-", "22") if back else ("", status)
    return clm(pcn, st, s + CHARGE, "0.00", sv(CODE, s + CHARGE, "0.00", -1 if back else 1, f"CAS*CO*{reason}*{s}{CHARGE}~"), payer_ctl="PC300")


def take(amount: str, **kw) -> str:
    return paid(amount, back=True, **kw)


# what the insurer sent, day by day -> what is left of its payments
DAYS = {
    "paid; then taken back, paid less, taken back and paid less still": ({D1: [paid("60.00")], D2: [take("60.00"), paid("45.00"), take("45.00"), paid("30.00")]}, 3000),
    "paid; then taken back, paid less, taken back and refused": ({D1: [paid("60.00")], D2: [take("60.00"), paid("45.00"), take("45.00"), refused()]}, 0),
    "refused; then paid, taken back and paid the same again": ({D1: [refused()], D2: [paid("60.00"), take("60.00"), paid("60.00")]}, 6000),
    "refused; then paid, taken back and refused as a whole claim": ({D1: [refused()], D2: [refused(back=True), paid("60.00"), take("60.00"), refused(status="4")]}, 0),
    "paid; then taken back twice and paid twice, always the same": ({D1: [paid("60.00")], D2: [take("60.00"), paid("60.00"), take("60.00"), paid("60.00")]}, 6000),
    "all of it on one day": ({D2: [paid("60.00"), take("60.00"), paid("45.00")]}, 4500),
    "three answers on one day": ({D2: [paid("60.00"), take("60.00"), paid("45.00"), take("45.00"), paid("30.00")]}, 3000),
    "two lines, both undone": ({D1: [paid("60.00", lines=2)], D2: [take("60.00", lines=2), paid("45.00", lines=2), take("45.00", lines=2), paid("30.00", lines=2)]}, 6000),
    "undone, and the last answer taken back later": ({D1: [paid("60.00")], D2: [take("60.00"), paid("45.00"), take("45.00"), paid("30.00")], D3: [take("30.00"), refused()]}, 0),
}
# the claim's first answer is not on file: a payment beside a reversal of its amount is the repayment of it
FIRST_NOT_ON_FILE = {
    "taken back and paid again": ({D2: [take("60.00"), paid("60.00")]}, 6000),
    "two lines taken back and paid again": ({D2: [take("60.00", lines=2), paid("60.00", lines=2)]}, 12000),
    "taken back, refused, and one more answer turned round": ({D2: [take("60.00"), refused(back=True), paid("60.00"), refused(status="4")]}, 6000),
    "taken back under one number and paid under another": ({D2: [take("60.00"), paid("60.00", pcn=NEW), paid("45.00", pcn=NEW)]}, 10500),
}


@pytest.mark.parametrize("given, backs, again", [
    ([D2, D2], [D2], True), ([D1, D2, D2], [D2, D2], True), ([D2, D2, D2], [D2, D2], True),
    ([D1, D2], [D2], False),                    # one answer that day: what it turned round is an earlier one, on file or not
    ([D2, D2], [D2, D2], False),                # as many reversals as answers: the first answer is not on file
    ([D2, D2, D3], [D2, D2], False),            # what comes later says nothing of that day
    ([D2, D2], [D2, D3, D3], True), ([D1, D1], [D1], False), ([], [], False)])
def test_when_a_reversal_can_be_of_its_own_day(given, backs, again):
    """Read of the day D2."""
    assert codes.answered_again_that_day(given, backs, D2) is again
    assert codes.answered_again_that_day(iter(given[::-1]), iter(backs[::-1]), D2) is again


def _sent(w: World, days: dict, order: tuple = (), one_file: bool = True, **kw) -> None:
    """Each day's answers in one file, or one file each; `order` puts the answers of the busiest day in another order."""
    for day, answers in days.items():
        got = [answers[i] for i in order] if order and len(answers) == len(order) else list(answers)
        for part in ([got] if one_file else [[a] for a in got]):
            w.remit(part, day, **kw)


@pytest.mark.parametrize("name", DAYS)
@pytest.mark.parametrize("one_file", [True, False], ids=["one_file", "a_file_each"])
def test_only_the_answer_that_was_not_turned_round_stands(w, name, one_file):
    days, stands = DAYS[name]
    _sent(w, days, one_file=one_file)
    assert left_on(w.run("r1", today="2026-09-20"), PCN) == stands, name


@pytest.mark.parametrize("order", list(itertools.permutations(range(4)))[1::3])
def test_whatever_order_the_file_names_them_in(w, order):
    days, stands = DAYS["paid; then taken back, paid less, taken back and paid less still"]
    _sent(w, days, order)
    assert left_on(w.run("r1", today="2026-09-20"), PCN) == stands


@pytest.mark.parametrize("name", FIRST_NOT_ON_FILE)
@pytest.mark.parametrize("one_file", [True, False], ids=["one_file", "a_file_each"])
def test_a_payment_beside_the_reversal_of_one_not_on_file_stands(w, name, one_file):
    days, stands = FIRST_NOT_ON_FILE[name]
    _sent(w, days, one_file=one_file)
    det = w.run("r1", today="2026-09-20")
    assert left_on(det, PCN) + left_on(det, NEW) == stands, name


def test_another_insurers_answer_that_day_is_not_one_of_them(w):
    """The first insurer takes back a payment that is not on file and pays it again; the second insurer pays its share the same day."""
    _sent(w, {D2: [take("60.00"), paid("60.00")]})
    w.remit([paid("45.00", status="2")], D2, payer="TESTCARE LIFE", payer_id="TLIFE")
    assert left_on(w.run("r1", today="2026-09-20"), PCN) == 10500


def test_the_refusal_that_came_last_that_day_is_on_the_list(w):
    """Paid $60.00; later taken back, paid $45.00, taken back again and refused as not medically necessary, all on one day: the refusal is
    the item, worth the insurer's price, and nothing is left of what it had paid."""
    w.remit(usual(CODE, CHARGE, "60.00", 100), "20260320")
    _sent(w, DAYS["paid; then taken back, paid less, taken back and refused"][0])
    w.run("r1", today="2026-07-20")
    mine = [r for r in w.rows("COALESCE(stale, 0) = 0") if r["patient_control_number"] == PCN]
    assert [(r["signal"], r["work_state"], r["shortfall_cents"]) for r in mine] == [("DENIED_MEDICAL_NECESSITY", "work_now", 6000)], brief(mine)


def test_a_price_the_insurer_only_ever_undid_is_still_its_price(w):
    """Refused; later, on one day, paid $45.00, taken back and refused again. No other payment says what the insurer pays this claim."""
    w.remit(usual(CODE, CHARGE, "60.00", 100), "20260320")
    _sent(w, {D1: [refused()], D2: [refused(back=True), paid("45.00"), take("45.00"), refused()]})
    w.run("r1", today="2026-07-20")
    mine = [r for r in w.rows("COALESCE(stale, 0) = 0 AND work_state = 'work_now'") if r["patient_control_number"] == PCN]
    assert [(r["signal"], r["shortfall_cents"]) for r in mine] == [("DENIED_MEDICAL_NECESSITY", 4500)], brief(mine)


def test_only_the_last_price_of_the_day_is_judged(w):
    """Paid $60.00, its usual price; later, on one day, taken back, paid $45.00, taken back and paid $30.00: one short payment, $30.00 of it missing."""
    w.remit(usual(CODE, CHARGE, "60.00", 100), "20260320")
    _sent(w, DAYS["paid; then taken back, paid less, taken back and paid less still"][0])
    w.run("r1", today="2026-07-20")
    mine = [r for r in w.rows("COALESCE(stale, 0) = 0") if r["patient_control_number"] == PCN]
    assert [(r["signal"], r["work_state"], r["allowed_cents"], r["shortfall_cents"]) for r in mine] == [("UNDERPAID_VS_OWN_RATE", "work_now", 3000, 3000)], brief(mine)


def test_the_whole_charge_written_down_after_a_payment_undone_that_day(w):
    """Paid $60.00; later taken back, paid $45.00, taken back again and paid the $60.00 it always pays; then all of it taken back and the
    whole charge called above the price (CO-45). Nothing is left of any payment, so this is the insurer's refusal of the service."""
    w.remit(usual(CODE, CHARGE, "60.00", 100), "20260320")
    days = dict(DAYS["paid; then taken back, paid less, taken back and paid less still"][0])
    days[D3] = [take("30.00"), clm(PCN, "1", CHARGE, "0.00", sv(CODE, CHARGE, "0.00", 1, f"CAS*CO*45*{CHARGE}~"), payer_ctl="PC300")]
    _sent(w, days)
    w.run("r1", today="2026-07-20")
    mine = [r for r in w.rows("COALESCE(stale, 0) = 0") if r["patient_control_number"] == PCN]
    assert [(r["signal"], r["work_state"], r["shortfall_cents"]) for r in mine] == [("DENIED_OTHER", "work_now", 6000)], brief(mine)


def left_to_the_patient(share: str = "60.00", *, back: bool = False) -> str:
    """An answer that puts the price on the patient's deductible and pays nothing, or (back) the reversal of it."""
    s, st = ("-", "22") if back else ("", "1")
    return clm(PCN, st, s + CHARGE, "0.00", sv(CODE, s + CHARGE, "0.00", -1 if back else 1, f"CAS*PR*1*{s}{share}~CAS*CO*45*{s}{float(CHARGE) - float(share):.2f}~",
                                               allowed=s + share), payer_ctl="PC300")


@pytest.mark.parametrize("one_file", [True, False], ids=["one_file", "a_file_each"])
@pytest.mark.parametrize("status", ["1", "4"], ids=["a line", "the whole claim"])
@pytest.mark.parametrize("order", list(itertools.permutations(range(3)))[::2], ids=str)
def test_a_visit_left_to_the_patient_undone_and_refused_that_day_is_refused(w, status, one_file, order):
    """30 Dec 2026: a visit put on the patient's deductible, turned round and refused, all on one remittance, was on no list: the answer turned round
    still counted as the insurer's last word."""
    w.remit(usual(CODE, CHARGE, "60.00", 100), "20260320")
    _sent(w, {D2: [left_to_the_patient(), left_to_the_patient(back=True), refused(status=status)]}, order, one_file)
    w.run("r1", today="2026-07-20")
    mine = [r for r in w.rows("COALESCE(stale, 0) = 0") if r["patient_control_number"] == PCN]
    assert [(r["work_state"], r["shortfall_cents"]) for r in mine] == [("work_now", 6000)], brief(mine)


@pytest.mark.parametrize("one_file", [True, False], ids=["one_file", "a_file_each"])
def test_the_note_that_a_correction_was_processed_refuses_nothing(w, one_file):
    """The practice corrected the claim: the insurer turns its first answer round and says so (CO-129, N770). The corrected claim's answer is still to come."""
    w.remit(usual(CODE, CHARGE, "60.00", 100), "20260320")
    note = clm(PCN, "4", CHARGE, "0.00", sv(CODE, CHARGE, "0.00", 1, f"CAS*CO*129*{CHARGE}~LQ*HE*N770~"), payer_ctl="PC300")
    _sent(w, {D2: [left_to_the_patient(), left_to_the_patient(back=True), note]}, one_file=one_file)
    w.run("r1", today="2026-07-20")
    mine = [r for r in w.rows("COALESCE(stale, 0) = 0 AND work_state = 'work_now'") if r["patient_control_number"] == PCN]
    assert mine == [], brief(mine)


@pytest.mark.parametrize("one_file", [True, False], ids=["one_file", "a_file_each"])
@pytest.mark.parametrize("days", [
    {D1: [left_to_the_patient()], D2: [left_to_the_patient(back=True), left_to_the_patient(), refused(status="4")]},
    {D1: [left_to_the_patient("50.00")], D2: [left_to_the_patient("50.00", back=True), left_to_the_patient(), refused(status="4")]},
    {D2: [left_to_the_patient(), refused(status="4")]}], ids=["the same again", "another price", "nothing undone"])
def test_an_answer_that_stands_beside_the_refusal_of_a_copy_settles_it(w, days, one_file):
    """The reversal is of an earlier day's answer: the day's own answer leaves the visit to the patient, and the claim refused beside it is a copy."""
    w.remit(usual(CODE, CHARGE, "60.00", 100), "20260320")
    _sent(w, days, one_file=one_file)
    w.run("r1", today="2026-07-20")
    mine = [r for r in w.rows("COALESCE(stale, 0) = 0 AND work_state = 'work_now'") if r["patient_control_number"] == PCN]
    assert mine == [], brief(mine)


@pytest.mark.parametrize("one_file", [True, False], ids=["one_file", "a_file_each"])
def test_the_same_reason_without_the_note_is_a_refusal(w, one_file):
    """CO-129 with another remark says that an earlier answer was wrong: the visit put on the patient is turned round, and nothing takes its place."""
    w.remit(usual(CODE, CHARGE, "60.00", 100), "20260320")
    gone = clm(PCN, "4", CHARGE, "0.00", sv(CODE, CHARGE, "0.00", 1, f"CAS*CO*129*{CHARGE}~LQ*HE*N702~"), payer_ctl="PC300")
    _sent(w, {D2: [left_to_the_patient(), left_to_the_patient(back=True), gone]}, one_file=one_file)
    w.run("r1", today="2026-07-20")
    mine = [r for r in w.rows("COALESCE(stale, 0) = 0") if r["patient_control_number"] == PCN]
    assert [(r["work_state"], r["shortfall_cents"]) for r in mine] == [("work_now", 6000)], brief(mine)


@pytest.mark.parametrize("one_file", [True, False], ids=["one_file", "a_file_each"])
@pytest.mark.parametrize("again, listed", [([left_to_the_patient()], []), ([], ["CLAIM_DENIED_UNPAID"])], ids=["left to them again", "only undone"])
def test_a_visit_left_to_the_patient_again_the_same_day_is_answered(w, again, listed, one_file):
    """The insurer turns its answer round, gives the very same one again and refuses a copy of the claim, all on one remittance: the reversal is of the first
    answer, so the second one stands and the copy is no work. Where it only turned the answer round, the refusal is all there is."""
    w.remit(usual(CODE, CHARGE, "60.00", 100), "20260320")
    _sent(w, {D1: [left_to_the_patient()], D2: [left_to_the_patient(back=True), *again, refused(status="4")]}, one_file=one_file)
    w.run("r1", today="2026-07-20")
    mine = [r["signal"] for r in w.rows("COALESCE(stale, 0) = 0 AND work_state = 'work_now'") if r["patient_control_number"] == PCN]
    assert mine == listed, mine


@pytest.mark.parametrize("since, open_", [([paid("60.00")], False), ([], True)], ids=["paid again", "not paid again"])
def test_a_reversal_of_a_payment_not_on_file_undoes_no_later_one(w, since, open_):
    """A payment that is not on file is taken back, the claim is paid again weeks later, and one more copy of it is refused as a duplicate: that one is paid."""
    w.remit(usual(CODE, CHARGE, "60.00", 100), "20260320")
    _sent(w, {D1: [take("60.00")], **({D2: since} if since else {}), D3: [refused(reason="18")]})
    w.run("r1", today="2026-07-20")
    mine = [r["work_state"] for r in w.rows("COALESCE(stale, 0) = 0 AND category = 'denial'") if r["patient_control_number"] == PCN]
    assert mine == ["work_now"] if open_ else mine in ([], ["done"]), mine


@pytest.mark.parametrize("reason, signal", [("18", "TAKEBACK"), ("B13", "TAKEBACK"), ("50", "CLAIM_DENIED_UNPAID"), ("16", "CLAIM_DENIED_UNPAID")])
def test_a_claim_refused_beside_a_payment_taken_back_later_is_listed_once(w, reason, signal):
    """The insurer pays the claim and refuses a second one for the service that day; weeks later it takes the payment back. The money is asked for once: as
    the takeback where the second claim was a copy by the insurer's own word, else as the refusal, which nothing settles any more."""
    w.remit(usual(CODE, CHARGE, "60.00", 100), "20260320")
    _sent(w, {D1: [paid("60.00"), refused(status="4", pcn=NEW, reason=reason)]})
    w.run("r1", today="2026-05-20")
    assert [r for r in w.rows("COALESCE(stale, 0) = 0 AND work_state = 'work_now'") if r["patient_control_number"] in (PCN, NEW)] == []
    _sent(w, {D2: [take("60.00")]})
    w.run("r2", today="2026-07-20")
    mine = [r for r in w.rows("COALESCE(stale, 0) = 0 AND work_state = 'work_now'") if r["patient_control_number"] in (PCN, NEW)]
    assert [(r["signal"], r["shortfall_cents"]) for r in mine] == [(signal, 6000)], brief(mine)
