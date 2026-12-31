"""
The weekly check's takeback rule (selfcheck._cov_takebacks), read against the answers behind all 14 takebacks it still named on 31 Dec 2026: none
was owed. Twelve of them had one of six shapes, each a rule here, with the story beside it that must stay counted:

- the payer took back what the patient's spending account had paid through it, and left the same amount to the patient (PR-187);
- it answered again with the cut of a second procedure, and refused copies of the claim after that (CO-B13);
- it holds both of the patient's plans, took back what it had paid as the second, and answered as the second again;
- it paid a second procedure of the day again at half, the rest counted in the dearer one (CO-97);
- it went back to its usual price, the patient's copay in it;
- the patient has paid the practice what the payer took back.

Every claim, name, amount and date here is invented. Every story runs on the server's file store, the compact store and that store's image.
"""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.test_audit_money_rules import _env, audit, gaps, kind, usual  # noqa: E402,F401  (fixtures by name)
from tests.test_audit_more_takebacks import add_claim, tk_of  # noqa: E402
from tests.test_selfcheck import ema_line, remit  # noqa: E402

SVC, PAID_ON, TAKEN_ON, LATER, ON = "2026-03-02", "2026-03-10", "2026-05-01", "2026-05-20", "2026-06-01"
CLAIM = "ZZ00T0021C001"


def turned(line: tuple) -> tuple:
    """The reversal of a line: every amount the other way."""
    code, charge, paid, adj, day = line
    return (code, -charge, -paid, [(g, r, -a) for g, r, a in adj], day)


def answers(c, first: tuple, *then: tuple, status: str = "1", again: str | None = None, **payer) -> None:
    """The payer answers `first`, and on TAKEN_ON turns it round; `then`: the lines it answers with that day."""
    remit(c, PAID_ON, CLAIM, [first], status=status, **payer)
    taken = remit(c, TAKEN_ON, CLAIM, [turned(first)], status="22", **payer)
    for x in then:
        add_claim(c, tk_of(c, taken[0]), CLAIM, [x], status=again or status, **payer)


def told(kind) -> tuple:
    """(the takebacks the check says no list holds, how many it counts as the patient's, how many as answered at another price)."""
    kind.reopen()
    c = kind.conn
    row = audit(c, ON)["rows"]["takebacks"]
    return [g["cents"] for g in gaps(c, "takebacks")], int(row.get("to_patient_n") or 0), int(row.get("repriced_n") or 0)


# ================================================================================================ 1. the patient's spending account
def test_what_a_spending_account_paid_and_the_payer_took_back_is_the_patients_to_pay(kind):
    """The payer put $90.00 on the deductible and paid it from the patient's spending account; it takes that back and leaves the $90.00 to the patient."""
    c = kind.conn
    share = ("17110", 150, 90, [("CO", "45", 60), ("PR", "1", 90), ("PR", "187", -90)], SVC)
    answers(c, share, ("17110", 150, 0, [("CO", "45", 60), ("PR", "1", 90)], SVC))
    assert told(kind) == ([], 1, 0)


def test_a_spending_accounts_payment_taken_back_with_no_new_answer_stays_counted(kind):
    c = kind.conn
    answers(c, ("17110", 150, 90, [("CO", "45", 60), ("PR", "1", 90), ("PR", "187", -90)], SVC))
    assert told(kind) == ([9000], 0, 0)


# ================================================================================================ 2. a copy refused after the real answer
@pytest.mark.parametrize("copy", ["18", "B13"])
def test_a_copy_refused_after_the_payer_answered_again_is_no_newer_answer(kind, copy):
    """Paid $90.00, taken back, paid again at $44.00 with a second procedure's cut; the copy it refuses later only restates that."""
    c = kind.conn
    answers(c, ("12032", 150, 90, [("CO", "45", 60)], SVC), ("12032", 150, 44, [("CO", "45", 61), ("CO", "59", 45)], SVC))
    remit(c, LATER, CLAIM, [("12032", 150, 0, [("CO", copy, 150)], SVC)])
    assert told(kind) == ([], 0, 1)


def test_a_payment_again_that_refuses_a_second_unit_as_a_copy_is_still_the_answer(kind):
    """Two units paid $180.00; paid again at $44.00 with the second procedure's cut, the other unit refused as a copy on the same line."""
    c = kind.conn
    answers(c, ("12032", 300, 180, [("CO", "45", 120)], SVC), ("12032", 300, 44, [("CO", "45", 61), ("CO", "59", 45), ("CO", "18", 150)], SVC))
    assert told(kind) == ([], 0, 1)


def test_a_refusal_after_the_payer_answered_again_is_its_newest_word(kind):
    """The same with a real refusal (CO-151): the denial's own line holds the money, and the takeback is not called settled at the cut price."""
    c = kind.conn
    usual(c, code="12032", paid=90)
    answers(c, ("12032", 150, 90, [("CO", "45", 60)], SVC), ("12032", 150, 44, [("CO", "45", 61), ("CO", "59", 45)], SVC))
    remit(c, LATER, CLAIM, [("12032", 150, 0, [("CO", "151", 150)], SVC)])
    _gone, _patient, repriced = told(kind)
    assert repriced == 0


def test_a_copy_alone_is_no_answer_to_the_takeback(kind):
    """Taken back, and nothing since but a copy refused: the payer still holds the money."""
    c = kind.conn
    answers(c, ("12032", 150, 90, [("CO", "45", 60)], SVC))
    remit(c, LATER, CLAIM, [("12032", 150, 0, [("CO", "B13", 150)], SVC)])
    assert told(kind) == ([9000], 0, 0)


# ================================================================================================ 3. one insurer, both plans
def both_plans(c, *then: tuple) -> None:
    """The insurer paid $10.00 as the first plan and $45.00 as the second, and takes the second back."""
    remit(c, PAID_ON, CLAIM, [("99213", 150, 10, [("CO", "45", 90), ("PR", "3", 50)], SVC)])
    second = ("99213", 150, 45, [("CO", "45", 90), ("OA", "23", 10), ("PR", "3", 5)], SVC)
    remit(c, "2026-04-01", CLAIM, [second], status="2")
    taken = remit(c, TAKEN_ON, CLAIM, [turned(second)], status="22")
    for x in then:
        add_claim(c, tk_of(c, taken[0]), CLAIM, [x], status="2")


def test_the_second_plan_of_one_insurer_answers_its_own_share_again(kind):
    """Its second plan now says the $50.00 is the patient's (PR-96)."""
    c = kind.conn
    both_plans(c, ("99213", 150, 0, [("CO", "45", 90), ("OA", "23", 10), ("PR", "96", 50)], SVC))
    assert told(kind) == ([], 1, 0)


def test_a_second_plans_share_taken_back_with_no_new_answer_stays_counted(kind):
    """(The check takes off the $10.00 the first plan paid: it reads the insurer's money for the service as one.)"""
    c = kind.conn
    both_plans(c)
    assert told(kind) == ([3500], 0, 0)


def test_the_first_plans_payment_taken_back_is_not_settled_by_the_second_plans_words(kind):
    """The insurer takes back what it paid as the first plan too: what the second plan says of the share is no answer to that."""
    c = kind.conn
    first = ("99213", 150, 60, [("CO", "45", 60), ("PR", "3", 30)], SVC)
    second = ("99213", 150, 30, [("CO", "45", 60), ("OA", "23", 60)], SVC)
    remit(c, PAID_ON, CLAIM, [first])
    remit(c, "2026-04-01", CLAIM, [second], status="2")
    taken = remit(c, TAKEN_ON, CLAIM, [turned(first)], status="22")
    add_claim(c, tk_of(c, taken[0]), CLAIM, [turned(second)], status="22")
    add_claim(c, tk_of(c, taken[0]), CLAIM, [("99213", 150, 0, [("CO", "45", 60), ("OA", "23", 60), ("PR", "96", 30)], SVC)], status="2")
    got, patient, repriced = told(kind)
    assert got and (patient, repriced) == (0, 0), (got, patient, repriced)


@pytest.mark.parametrize("more", [False, True], ids=["says no more", "answers once more"])
def test_a_payment_older_than_the_files_taken_back_and_paid_again_at_less_stays_counted(kind, more):
    """The payment taken back is on no file. The insurer, the patient's first plan, pays $30.00 of its $90.00 again later: $60.00 is missing. A last
    answer of $0.00 because of what was paid before (OA-23) is no second payer's word on a share: the insurer paid as the first."""
    c = kind.conn
    remit(c, TAKEN_ON, CLAIM, [turned(("12032", 150, 90, [("CO", "45", 60)], SVC))], status="22")
    remit(c, LATER, CLAIM, [("12032", 150, 30, [("CO", "45", 120)], SVC)])
    if more:
        remit(c, "2026-05-28", CLAIM, [("12032", 150, 0, [("OA", "23", 150)], SVC)])
    assert told(kind) == ([6000], 0, 0)


# ================================================================================================ 4. a second procedure paid at half
def test_a_second_procedure_paid_again_at_half_is_answered_at_that_price(kind):
    """Paid $560.00; taken back and paid again at $255.00, the rest counted in the day's dearer procedure (CO-97)."""
    c = kind.conn
    answers(c, ("17313", 600, 560, [("CO", "253", 10), ("PR", "3", 30)], SVC),
            ("17313", 600, 255, [("CO", "97", 310), ("CO", "253", 5), ("PR", "3", 30)], SVC))
    assert told(kind) == ([], 0, 1)


def test_a_service_counted_wholly_in_another_is_the_denials_line(kind):
    """Paid nothing again, all of it counted in another service: a refusal, never a new price."""
    c = kind.conn
    usual(c, code="17313", paid=560, charge=600)
    answers(c, ("17313", 600, 560, [("CO", "253", 10), ("PR", "3", 30)], SVC), ("17313", 600, 0, [("CO", "97", 600)], SVC))
    kind.reopen()
    c = kind.conn
    row = audit(c, ON)["rows"]
    assert not row["takebacks"].get("repriced_n") and [g["cents"] for g in gaps(c, "denials")] == [56000], (row["takebacks"], row["denials"])


def test_a_payment_again_at_under_half_that_says_no_such_thing_stays_counted(kind):
    c = kind.conn
    answers(c, ("17313", 600, 560, [("CO", "253", 10), ("PR", "3", 30)], SVC),
            ("17313", 600, 255, [("CO", "45", 310), ("CO", "253", 5), ("PR", "3", 30)], SVC))
    assert told(kind)[1:] == (0, 0) and gaps(kind.conn, "takebacks")


# ================================================================================================ 5. back to the usual price, the copay in it
def test_the_patients_copay_is_part_of_the_usual_price_the_payer_went_back_to(kind):
    """The payer allows $64.00 for the visit, $40.00 of it the copay. It paid $24.00, then by mistake $184.00, and goes back to $24.00."""
    c = kind.conn
    usual(c, code="99214", paid=64, charge=224)
    price = ("99214", 224, 24, [("CO", "45", 160), ("PR", "3", 40)], SVC)
    mistake = ("99214", 224, 184, [("PR", "3", 40)], SVC)
    remit(c, PAID_ON, CLAIM, [price])
    taken = remit(c, "2026-04-01", CLAIM, [turned(price)], status="22")
    add_claim(c, tk_of(c, taken[0]), CLAIM, [mistake])
    taken = remit(c, TAKEN_ON, CLAIM, [turned(mistake)], status="22")
    add_claim(c, tk_of(c, taken[0]), CLAIM, [price])
    assert told(kind) == ([], 1, 0)


def test_a_payment_again_far_under_the_usual_price_with_its_copay_stays_counted(kind):
    """The same visit paid again at $4.00 beside a $20.00 copay: $40.00 of the $64.00 never came."""
    c = kind.conn
    usual(c, code="99214", paid=64, charge=224)
    first = ("99214", 224, 184, [("PR", "3", 40)], SVC)
    answers(c, first, ("99214", 224, 4, [("CO", "45", 200), ("PR", "3", 20)], SVC))
    assert told(kind) == ([4000], 0, 0)


@pytest.mark.parametrize("beside", ["an older answer that stands", "a new answer turned round since", "another insurer's share"])
def test_only_what_the_payers_standing_new_answers_leave_to_the_patient_is_part_of_the_price(kind, beside):
    """The visit paid again at $4.00 beside a $20.00 copay, as above. A deductible of an older copy's answer, the copay of a new answer turned round
    since and what a second insurer left to the patient are no part of it: $40.00 is still missing."""
    c = kind.conn
    usual(c, code="99214", paid=64, charge=224)
    first, last = ("99214", 224, 184, [("PR", "3", 40)], SVC), ("99214", 224, 4, [("CO", "45", 200), ("PR", "3", 20)], SVC)
    if beside == "a new answer turned round since":
        between = ("99214", 224, 24, [("CO", "45", 160), ("PR", "3", 40)], SVC)
        remit(c, PAID_ON, CLAIM, [first])
        taken = remit(c, "2026-04-01", CLAIM, [turned(first)], status="22")
        add_claim(c, tk_of(c, taken[0]), CLAIM, [between])
        taken = remit(c, TAKEN_ON, CLAIM, [turned(between)], status="22")
        add_claim(c, tk_of(c, taken[0]), CLAIM, [last])
    else:
        if beside == "an older answer that stands":
            remit(c, "2026-03-05", CLAIM, [("99214", 224, 0, [("CO", "45", 194), ("PR", "1", 30)], SVC)])
        answers(c, first, last)
        if beside == "another insurer's share":
            remit(c, LATER, CLAIM, [("99214", 224, 0, [("OA", "23", 194), ("PR", "1", 30)], SVC)], status="2", payer="HOLLOWAY MUTUAL", payer_id="HOLLO")
    assert told(kind) == ([4000], 0, 0)


# ================================================================================================ 6. the patient paid the practice
def paid_by_patient(c, cents: int, reason: tuple = ("PR", "32"), remark: str | None = None, **payer) -> None:
    """Paid $88.00 beside a $20.00 copay, taken back, and refused: the plan does not cover the patient. ModMed holds what the patient paid."""
    answers(c, ("99204", 292, 88, [("CO", "45", 184), ("PR", "3", 20)], SVC), ("99204", 292, 0, [(*reason, 292)], SVC), **payer)
    ema_line(c, 21, svc=SVC, cpt="99204", bill="ZZ00T0021", charges=29200, ins_charges=29200, balance=0, pat_paid_joined=cents, status_class="paid")
    if remark:
        c.execute("INSERT INTO remarks (transaction_key, claim_key, line_key, code) SELECT transaction_key, claim_key, line_key, ? FROM lines "
                  "WHERE claim_status_code='1' AND paid_cents=0 AND patient_control_number=?", (remark, CLAIM))
    c.commit()


def test_what_the_patient_paid_for_a_visit_taken_back_is_not_missing(kind):
    c = kind.conn
    paid_by_patient(c, 29200, remark="N375")
    assert told(kind) == ([], 1, 0)


def test_what_the_patient_paid_is_counted_only_while_the_payer_can_still_be_asked(kind):
    """The same visit years later: past the payer's window nothing of it is counted, here or among the takebacks past their window."""
    c = kind.conn
    paid_by_patient(c, 29200, remark="N375")
    kind.reopen()
    row = audit(kind.conn, "2031-06-01")["rows"]["takebacks"]
    assert not row.get("to_patient_n") and not gaps(kind.conn, "takebacks"), row


@pytest.mark.parametrize("cents", [0, 2000, 10700], ids=["nothing", "the copay", "a dollar short of it"])
def test_a_patient_who_paid_less_than_was_taken_back_settles_nothing(kind, cents):
    """The copay was theirs all along: with the $20.00 off, $107.00 is a dollar short of the $88.00."""
    c = kind.conn
    paid_by_patient(c, cents, remark="N375")
    got, patient, _r = told(kind)
    assert got == [8800] and patient == 0


def test_money_the_patient_paid_for_a_service_the_practice_must_carry_settles_nothing(kind):
    """Taken back for a missing authorization (CO-197): the patient's payment is theirs to get back, and the money is still the payer's."""
    c = kind.conn
    paid_by_patient(c, 29200, reason=("CO", "197"))
    kind.reopen()
    c = kind.conn
    row = audit(c, ON)["rows"]
    assert not row["takebacks"].get("to_patient_n"), row["takebacks"]
