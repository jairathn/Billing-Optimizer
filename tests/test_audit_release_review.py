"""
What the review of release 2 proved on the weekly self-audit's money rules (22 Dec 2026), and the answers to it:

- a claim EMA calls paid holds a visit the payer paid beside a biopsy it refused: while EMA holds money open on the refused
  line, the denial is a line like any other (before: every denial on such a claim was left out, in silence);
- the note on shares put wholly on the patient (a deductible) that nobody asked the second payer about reads the answers that
  stand: a copy refused as a duplicate hides none, a denial of the claim since is the line and not the note, two lesions on
  two claims are two shares, and a next payer that answered at any time was asked;
- a next payer's denial of the share is still of the share when the first payer took its own answer back and gave it again
  afterwards: an answer is placed by what stood on the day it was given;
- a share the first payer left in an answer it gave twice is one share, and what the second payer puts on its own deductible
  is none, as the state's rules read them;
- the question whether another payer answered first is asked once for all services, not once a service;
- another lesion, side or part the payer refused on a claim of its own is money whatever it paid for the first one, and none
  once the payer has paid it too;
- a procedure the payer had paid with the multiple-procedure cut, then took back and denied, is worth what it had paid.

Invented data only (the builders of tests/test_selfcheck.py, tests/test_audit_money_rules.py and
tests/test_audit_gaps_with_no_item.py). Every rule test runs on the server's file store, the compact store of the
serverless host and that store's image opened again.
"""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.test_audit_gaps_with_no_item import (FIRST, NEXT, ON_PATIENT, SECOND, SVC, answer, denied, second_row, undo,  # noqa: E402
                                                with_second)
from tests.test_audit_money_rules import TODAY, _env, _sent_837, audit, gaps, kind, usual  # noqa: E402,F401  (fixtures)
from tests.test_selfcheck import add_item, ema_line, payment, remit  # noqa: E402

LISTS = ("gap", "listed", "held", "unseen", "past_window")


def where(kind, n: int, today: str = TODAY) -> list[tuple]:
    """Every line the audit has of bill n: (its list, its category, its code, its cents)."""
    kind.reopen()
    audit(kind.conn, today)
    return sorted((lst, x["category"], x["key"].split("|")[2], x["cents"]) for lst in LISTS for x in gaps(kind.conn, lst=lst)
                  if x["key"].startswith(f"ZZ00T{n:04d}|"))


# ====================================================================================== 1. a claim EMA calls paid
def visit_and_biopsy(c, n: int, status: str, balance: int, carc: str = "197") -> str:
    """One claim: the payer paid the visit $90 and refused the biopsy. EMA gives both lines the claim's one status. Returns the
    biopsy's line."""
    lk = remit(c, "2026-09-28", f"ZZ00T{n:04d}C001", [("99213", 150, 90, [("CO", "45", 60)], SVC), ("11102", 150, 0, [("CO", carc, 150)], SVC)])[1]
    said = dict(bill=f"ZZ00T{n:04d}", status_class=status, ins_answer_rows=1, first_ins_posting="2026-09-29", first_charge_posted=SVC)
    ema_line(c, n, svc=SVC, cpt="99213", ins_paid=9000, contractual=6000, balance=0, **said)
    ema_line(c, n, svc=SVC, cpt="11102", balance=balance, **said)
    return lk


@pytest.mark.parametrize("balance,left", [(15000, True), (101, True), (100, False), (0, False), (-500, False)])
def test_a_denied_line_with_money_open_is_a_line_though_ema_calls_the_claim_paid(kind, balance, left):
    """EMA's status is the whole claim's, and it carries no date: a claim whose visit was paid reads Resolved/Paid while its
    refused biopsy is still open at $150. That biopsy is a denial like any other. With a dollar or less open on the line, EMA
    holds nothing to collect: settled, as before."""
    c = kind.conn
    usual(c, code="11102")
    usual(c, start=410)
    visit_and_biopsy(c, 821, "paid", balance)
    assert where(kind, 821) == ([("gap", "denial_in_window", "11102", 9000)] if left else [])


@pytest.mark.parametrize("status", ["denied", "pending", "answered", "paid"])
def test_the_status_of_the_claim_changes_nothing_while_the_line_is_open(kind, status):
    """The same claim under each of EMA's statuses: one answer, the $90 the payer usually pays for the biopsy."""
    c = kind.conn
    usual(c, code="11102")
    usual(c, start=410)
    visit_and_biopsy(c, 822, status, 15000)
    assert where(kind, 822) == [("gap", "denial_in_window", "11102", 9000)]


@pytest.mark.parametrize("status,work_state,lst", [("open", "work_now", "listed"), ("dismissed", "done", "held")])
def test_the_item_of_that_denial_holds_its_line(kind, status, work_state, lst):
    """Detection lists such a denial today. Its item is the line's, and so is a person's decision on it: read as settled, both
    were left out of the share of recoverable lines the lists hold."""
    c = kind.conn
    usual(c, code="11102")
    usual(c, start=410)
    lk = visit_and_biopsy(c, 823, "paid", 15000)
    add_item(c, "a" * 24, signal="DENIED_AUTH", category="denial", patient_control_number="ZZ00T0823C001", line_key=lk,
             procedure_code="11102", service_date=SVC, payer_group="Testcare Health", status=status, work_state=work_state)
    assert where(kind, 823) == [(lst, "denial_in_window", "11102", 9000)]


@pytest.mark.parametrize("balance,left", [(1800, True), (101, True), (100, False), (0, False), (-500, False)])
def test_a_next_payers_denial_on_a_claim_ema_calls_paid_is_a_line_while_the_share_is_open(kind, balance, left):
    """The first payer paid $72 and left $18; the payer asked next denied it (CO-16) and EMA calls the claim paid, by the first
    payer's payment. The $18 is still that payer's to pay while EMA holds it open."""
    c = kind.conn
    usual(c)
    usual(c, start=420, **NEXT)
    answer(c, 824, "2026-09-25", 72, FIRST)
    denied(c, 824, "2026-10-05", status="2", **NEXT)
    ema_line(c, 824, svc=SVC, bill="ZZ00T0824", ins_paid=7200, contractual=6000, balance=balance, status_class="paid", ins_answer_rows=2,
             first_ins_posting="2026-09-26", first_charge_posted=SVC, primary_payer="TESTCARE HEALTH", secondary_payer="BLUE CROSS TEST")
    assert where(kind, 824) == ([("gap", "second_payer_denied", "99213", 1800)] if left else [])


# ====================================================================================== 2. the note on shares put on the patient
def noted(kind) -> tuple[int, int]:
    r, _said = second_row(kind)
    return r["on_patient_n"], r["on_patient_cents"]


@pytest.mark.parametrize("copy", ["another_claim", "same_claim", "zero_notice"])
def test_a_copy_refused_later_hides_no_share_put_on_the_patient(kind, copy):
    """The first payer put $90 on the deductible. The practice sent the claim again and the payer refused the copy (CO-18, or
    OA-18 on the same claim), or it sent a $0 notice that says nothing of the service. The share stands as it was: read as
    the newest answer, the copy hid it and the page named the $90 nowhere."""
    c = kind.conn
    usual(c)
    answer(c, 825, "2026-09-25", 0, ON_PATIENT, number="A")
    if copy == "another_claim":
        denied(c, 825, "2026-10-05", "18", claim="C002", number="B")
    elif copy == "same_claim":
        denied(c, 825, "2026-10-05", "18", "OA")
    else:
        answer(c, 825, "2026-10-05", 0, [("CO", "45", 150)])
    with_second(c, 825)
    assert noted(kind) == (1, 9000)


@pytest.mark.parametrize("status", ["1", "4"])
def test_a_share_the_first_payer_denied_since_is_the_denials_and_not_the_notes(kind, status):
    """The first payer put $90 on the deductible and then denied the same claim (CO-50). Its newest word is the denial, a line of
    the denials row: the same $90 is never named beside it as the second payer's to cover."""
    c = kind.conn
    usual(c)
    answer(c, 826, "2026-09-25", 0, ON_PATIENT, number="A")
    denied(c, 826, "2026-10-05", "50", status=status, number="A")
    with_second(c, 826)
    assert noted(kind) == (0, 0)
    assert where(kind, 826) == [("gap", "denial_in_window", "99213", 9000)]


def test_a_denial_of_another_claim_leaves_the_share_of_the_first(kind):
    """Two biopsies on two claims: one put on the deductible ($90), the other denied (CO-50) later. The denial is of its own
    claim, so the first one's $90 stays in the note and the second one is the denial's line."""
    c = kind.conn
    usual(c, code="11102")
    answer(c, 827, "2026-09-25", 0, ON_PATIENT, code="11102", number="A")
    denied(c, 827, "2026-10-05", "50", code="11102", claim="C002", number="B", mods='["59"]')
    with_second(c, 827, cpt="11102", balance=18000, contractual=12000, charges=30000, ins_charges=30000)
    assert noted(kind) == (1, 9000)


@pytest.mark.parametrize("billed,share", [(30000, 18000), (15000, 9000)])
def test_two_claims_are_two_shares_only_where_ema_billed_both(kind, billed, share):
    """Two biopsies on two claims, both put on the deductible, answered on two days: $180 to ask the second payer for. Where EMA
    billed one biopsy alone, the second claim is a copy of the first: its $90 once."""
    c = kind.conn
    usual(c, code="11102")
    answer(c, 828, "2026-09-25", 0, ON_PATIENT, code="11102", number="A")
    answer(c, 828, "2026-10-01", 0, ON_PATIENT, code="11102", claim="C002", number="B", mods='["59"]')
    with_second(c, 828, cpt="11102", balance=18000, contractual=12000, charges=billed, ins_charges=billed)
    assert noted(kind) == (1, share)


@pytest.mark.parametrize("status", ["1", "4", "2"])
@pytest.mark.parametrize("says", ["denied", "own_deductible"])
def test_a_second_payer_that_answered_before_the_first_answered_again_was_asked(kind, status, says):
    """The first payer put $90 on the deductible, the second payer answered, and then the first payer processed its claim again
    ($80). The second payer was asked: its denial is a line of its own, worth the $80 left now, and the share it put on its own
    deductible is the patient's. The note is for services nobody asked it about."""
    c = kind.conn
    usual(c)
    again = [("CO", "45", 70), ("PR", "1", 80)]
    answer(c, 829, "2026-09-25", 0, ON_PATIENT, number="A")
    if says == "denied":
        denied(c, 829, "2026-10-01", status=status, number="S", **SECOND)
    else:
        answer(c, 829, "2026-10-01", 0, [("OA", "23", 60), ("PR", "1", 90)], status=status, number="S", **SECOND)
    undo(c, 829, "2026-10-10", 0, ON_PATIENT, number="A")
    answer(c, 829, "2026-10-10", 0, again, number="A")
    with_second(c, 829, balance=8000)
    kind.reopen()
    r = audit(kind.conn, "2026-12-10")["rows"]["second_payer"]
    assert (r["on_patient_n"], r["on_patient_cents"]) == (0, 0)
    assert where(kind, 829, "2026-12-10") == ([("gap", "second_payer_denied", "99213", 8000)] if says == "denied" else [])


# ====================================================================================== 3. an answer placed by what stood on its day
@pytest.mark.parametrize("on_file", [True, False])
@pytest.mark.parametrize("status", ["2", "4", "1"])
@pytest.mark.parametrize("paid,adj,share", [(72, FIRST, 1800), (0, ON_PATIENT, 9000)])
def test_a_denied_share_stays_a_share_when_the_first_payer_answers_again(kind, paid, adj, share, status, on_file):
    """The first payer left a share, the payer asked next denied it, and nine days later the first payer took its answer back and
    gave the same one again. The denial is still of the share, whatever claim status that payer gave: read by the answers that
    stand today, the first payer's newest answer came after it, so a denial with status 4 or 1 was read as the denial of the
    whole visit, settled by the first payer's payment, and the $18 was named nowhere."""
    c = kind.conn
    usual(c)
    usual(c, start=420, **NEXT)
    answer(c, 830, "2026-09-25", paid, adj, number="A")
    denied(c, 830, "2026-10-01", "252", status=status, number="S", **NEXT)
    undo(c, 830, "2026-10-10", paid, adj, number="A")
    answer(c, 830, "2026-10-10", paid, adj, number="A")
    if on_file:
        ema_line(c, 830, svc=SVC, bill="ZZ00T0830", ins_paid=paid * 100, contractual=6000, balance=share, ins_answer_rows=2,
                 primary_payer="TESTCARE HEALTH", secondary_payer="BLUE CROSS TEST", first_ins_posting="2026-09-26",
                 first_charge_posted=SVC, status_class="answered")
    assert where(kind, 830, "2026-12-10") == [("gap", "second_payer_denied", "99213", share)]


def test_a_denial_that_came_after_the_first_payer_took_its_answer_back_is_of_no_share(kind):
    """The guard: the first payer took its $72 back on October 1, the other payer denied the visit on October 5, and the first
    payer paid it again on October 10. On October 5 no first payer's answer stood, so nothing says the other payer was asked for a
    share: its denial (status 4) is of the visit, which the payment since settles."""
    c = kind.conn
    usual(c)
    usual(c, start=420, **NEXT)
    answer(c, 831, "2026-09-25", 72, FIRST, number="A")
    undo(c, 831, "2026-10-01", 72, FIRST, number="A")
    denied(c, 831, "2026-10-05", "252", status="4", number="S", **NEXT)
    answer(c, 831, "2026-10-10", 72, FIRST, number="A")
    assert [x for x in where(kind, 831, "2026-12-10") if x[1] == "second_payer_denied"] == []


# ====================================================================================== 4. a share left once is counted once
LEFT_30 = [("CO", "45", 30), ("PR", "2", 30)]
LEFT_28 = [("CO", "45", 32), ("PR", "2", 28)]
HALF = [("CO", "45", 15), ("PR", "2", 15)]
ACCOUNT = [("CO", "45", 30), ("PR", "2", 30), ("PR", "187", -10)]


def left_by_the_first_payer(c, n: int, case: str) -> None:
    """The first payer's answers to one service of $150: each day's money and the share it left."""
    say = lambda day, paid, adj, **kw: answer(c, n, day, paid, adj, **kw)       # noqa: E731
    if case == "given_again":                               # the same claim answered twice, no reversal between
        say("2026-09-25", 90, LEFT_30, number="A")
        say("2026-10-02", 90, LEFT_28, number="A")
    elif case == "taken_back_and_given_again":
        say("2026-09-25", 90, LEFT_30, number="A")
        undo(c, n, "2026-10-02", 90, LEFT_30, number="A")
        say("2026-10-02", 90, LEFT_28, number="A")
    elif case == "two_halves":                              # one visit paid in two halves, seven days apart
        for day in ("2026-09-25", "2026-10-02"):
            say(day, 45, HALF, charge=75, number="A")
    elif case == "two_lesions":
        say("2026-09-25", 90, LEFT_30, number="A")
        say("2026-10-02", 90, LEFT_30, claim="C002", number="B", mods='["59"]')
    elif case == "two_lesions_one_taken_back":
        say("2026-09-25", 90, LEFT_30, number="A")
        say("2026-10-02", 90, LEFT_28, claim="C002", number="B", mods='["59"]')
        undo(c, n, "2026-10-08", 90, LEFT_30, number="A")
    elif case == "two_lesions_one_given_again":
        say("2026-09-25", 90, LEFT_30, number="A")
        say("2026-10-02", 90, LEFT_30, claim="C002", number="B", mods='["59"]')
        say("2026-10-08", 90, LEFT_28, number="A")
    elif case == "given_three_times":
        for day, adj in (("2026-09-25", LEFT_30), ("2026-10-02", LEFT_30), ("2026-10-08", LEFT_28)):
            say(day, 90, adj, number="A")
    elif case == "spending_account":                        # the patient's account paid $10 of it through the payer
        say("2026-09-25", 100, ACCOUNT, number="A")
        say("2026-10-02", 100, ACCOUNT, number="A")


@pytest.mark.parametrize("balance", [0, 15000], ids=["written_off", "write_down_never_posted"])
@pytest.mark.parametrize("case,billed,share", [
    ("given_again", 15000, 2800), ("taken_back_and_given_again", 15000, 2800), ("given_three_times", 15000, 2800),
    ("two_halves", 15000, 3000), ("two_lesions", 30000, 6000), ("two_lesions", 15000, 3000), ("spending_account", 15000, 2000),
    ("two_lesions_one_taken_back", 30000, 2800), ("two_lesions_one_given_again", 30000, 5800),
])
def test_a_share_the_first_payer_left_twice_is_counted_once(kind, case, billed, share, balance):
    """The first payer paid the service and left a share the second payer was never asked for. EMA wrote it off, or holds the
    whole charge open because it never posted the first payer's write-down. An answer given again leaves its share once, as
    its newest answer says it ($28, before: $58); two lesions, or two halves of one visit, are two shares while EMA billed
    both."""
    c = kind.conn
    usual(c)
    left_by_the_first_payer(c, 832, case)
    with_second(c, 832, balance=balance, ins_paid=9000, charges=billed, ins_charges=billed, last_ins_paid="2026-09-26",
                **({"noncontractual": 3000} if balance == 0 else {"contractual": 0}))
    assert where(kind, 832) == [("gap", "secondary_not_billed", "99213", share)]


@pytest.mark.parametrize("balance", [0, 15000], ids=["written_off", "write_down_never_posted"])
def test_the_share_a_second_payer_puts_on_its_own_deductible_is_no_second_share(kind, balance):
    """The first payer left $30. The second payer priced the visit by its own rate and put $45 of it on its own deductible
    (status 1). The row's note names that answer with the $30 the first payer left (before: both payers' words added up, $75)."""
    c = kind.conn
    usual(c)
    answer(c, 833, "2026-09-25", 90, LEFT_30)
    answer(c, 833, "2026-10-05", 0, [("CO", "45", 105), ("PR", "1", 45)], **SECOND)
    with_second(c, 833, balance=balance, ins_paid=9000, last_ins_paid="2026-09-26",
                **({"noncontractual": 3000} if balance == 0 else {"contractual": 0}))
    r, said = second_row(kind)
    assert (r["second_zero_n"], r["second_zero_cents"]) == (1, 3000)
    assert "$30 on 1 line the next payer answered with $0" in said, said
    assert where(kind, 833) == []


# ====================================================================================== 5. one question for all services
def denied_beside_a_share(c, first: int, services: int) -> None:
    """So many services the first payer paid $30 of and then denied, each with $10 a supplement paid beside it (status 1, OA-23)."""
    for n in range(first, first + services):
        answer(c, n, "2026-09-25", 30, [("CO", "45", 60), ("PR", "2", 18)], number=f"A{n}")
        answer(c, n, "2026-09-28", 10, [("OA", "23", 140)], status="1", number=f"S{n}", **SECOND)
        denied(c, n, "2026-10-05", number=f"A{n}")


def reads_of_the_adjustments(kind) -> int:
    """How many statements of one audit read the adjustments."""
    kind.reopen()
    seen: list[str] = []
    kind.conn.set_trace_callback(lambda sql: seen.append(sql) if "adjustments" in sql else None)
    try:
        audit(kind.conn)
    finally:
        kind.conn.set_trace_callback(None)
    return len(seen)


def test_the_audit_reads_the_adjustments_no_more_often_for_more_services(kind):
    """A compact store keeps no index on the adjustments, so a question for each denied service read them all each time (0.4
    seconds of the serverless host's 300 for each, on a store of a practice's size). The rule asks once, for all of them."""
    usual(kind.conn)
    denied_beside_a_share(kind.conn, 841, 1)
    once = reads_of_the_adjustments(kind)
    denied_beside_a_share(kind.conn, 842, 6)
    assert reads_of_the_adjustments(kind) == once


# ====================================================================================== 6. another lesion or part, on another claim
ANOTHER = {"another lesion": ("11402", None, '["59"]'), "the other side": ("11402", '["RT"]', '["LT"]'),
           "the other part": ("88305", '["TC"]', '["26"]')}


def refused_on_a_claim_of_its_own(c, n: int, which: str, *, billed: int | None = 30000, claim: str = "C002", code: str = "") -> str:
    """The payer paid one line of the code $90 on one of its claims, and a week later refused the other lesion, side or part on
    another of its claims. EMA billed `billed` for the code (None: it has no line). Returns the refused line."""
    own, first, second = ANOTHER[which]
    code = code or own
    usual(c, code=code)
    answer(c, n, "2026-10-01", 90, [("CO", "45", 60)], code=code, mods=first, number="A")
    lk = denied(c, n, "2026-10-08", "197", code=code, mods=second, claim=claim, number="B")
    if billed:
        ema_line(c, n, svc=SVC, cpt=code, bill=f"ZZ00T{n:04d}", charges=billed, ins_charges=billed, ins_paid=9000, contractual=6000,
                 balance=billed - 15000, status_class="answered", ins_answer_rows=2, first_ins_posting="2026-10-02", first_charge_posted=SVC)
    return lk


@pytest.mark.parametrize("claim", ["C002", "C001"])
@pytest.mark.parametrize("billed", [30000, None])
@pytest.mark.parametrize("which", sorted(ANOTHER))
def test_another_lesion_refused_on_a_claim_of_its_own_is_never_paid_by_the_first(kind, which, billed, claim):
    """Two lesions, the two sides, or the lab's two parts of one code: the payer paid the first and refused the other on
    another of its claims (the practice's second claim, or one claim the payer split in two). The first one's $90 settled the
    refusal in silence, though on one claim the same two lines were read right."""
    refused_on_a_claim_of_its_own(kind.conn, 851, which, billed=billed, claim=claim)
    assert where(kind, 851) == [("gap", "denial_in_window", ANOTHER[which][0], 9000)]


@pytest.mark.parametrize("claim,number,share,posted", [
    ("C003", "D", 0, True), ("C002", "B", 0, True), ("C003", "D", 18, True), ("C003", "D", 0, False), ("C003", "D", 0, None)],
    ids=["a new claim", "the same claim again", "part of it the patient's share", "not posted in EMA", "EMA has no line"])
def test_another_lesion_refused_and_paid_since_is_settled(kind, claim, number, share, posted):
    """The payer paid the first lesion, refused the second on a claim of its own, and paid it a month later. Both are paid. The
    later payment was taken for the first lesion's, and the audit named $90 missed on a visit paid in full."""
    c = kind.conn
    refused_on_a_claim_of_its_own(c, 855, "another lesion", billed=None if posted is None else 30000)
    answer(c, 855, "2026-11-05", 90 - share, [("CO", "45", 60)] + ([("PR", "2", share)] if share else []), code="11402", mods='["59"]',
           claim=claim, number=number)
    if posted:
        c.execute("UPDATE ema_lines SET ins_paid = ?, contractual = 12000, balance = ? WHERE bill = 'ZZ00T0855'", (18000 - share * 100, share * 100))
        c.commit()
    assert where(kind, 855) == []


@pytest.mark.parametrize("again,left", [(None, 5000), (35, None), (10, 4000)], ids=["never paid", "paid its price", "paid a little"])
@pytest.mark.parametrize("in_ema", [True, False])
def test_the_other_part_of_a_slide_is_worth_no_more_than_it_billed(kind, in_ema, again, left):
    """The lab's part of a slide paid ($55.00 of $100.00); the doctor's part, billed $50.00, refused on a claim of its own and then
    paid $35.00. The payer's usual payment for the code is the whole slide's, $90.00: held to half of that, the $35.00 settled
    nothing, and the audit named $50.00 missed on a slide paid in full."""
    c = kind.conn
    usual(c, code="88305")
    answer(c, 857, "2026-10-01", 55, [("CO", "45", 45)], charge=100, code="88305", mods='["TC"]', number="A")
    denied(c, 857, "2026-10-08", "197", charge=50, code="88305", mods='["26"]', claim="C002", number="B")
    if again:
        answer(c, 857, "2026-11-05", again, [("CO", "45", 50 - again)], charge=50, code="88305", mods='["26"]', claim="C003", number="D")
    if in_ema:
        paid = 5500 + 100 * (again or 0)
        ema_line(c, 857, svc=SVC, cpt="88305", bill="ZZ00T0857", charges=15000, ins_charges=15000, ins_paid=paid, contractual=4500,
                 balance=10500 - paid, status_class="answered", ins_answer_rows=3, first_ins_posting="2026-10-02", first_charge_posted=SVC)
    assert where(kind, 857) == ([("gap", "denial_in_window", "88305", left)] if left else [])


def test_three_lesions_refused_and_one_paid_since_leave_two(kind):
    """The payer paid the first lesion, refused three more on one claim, and paid one of them since: two are left."""
    c = kind.conn
    usual(c, code="11402")
    answer(c, 856, "2026-10-01", 90, [("CO", "45", 60)], code="11402", number="A")
    refused = (0, [("CO", "197", 150)])
    answer(c, 856, "2026-10-08", *refused, code="11402", mods='["59"]', claim="C002", number="B", also=(refused, refused))
    answer(c, 856, "2026-11-05", 90, [("CO", "45", 60)], code="11402", mods='["59"]', claim="C003", number="D")
    assert where(kind, 856) == [("gap", "denial_in_window", "11402", 18000)]


def test_the_item_of_the_other_lesion_holds_its_line(kind):
    c = kind.conn
    lk = refused_on_a_claim_of_its_own(c, 852, "another lesion")
    add_item(c, "b" * 24, signal="DENIED_AUTH", category="denial", patient_control_number="ZZ00T0852C002", line_key=lk,
             procedure_code="11402", service_date=SVC, payer_group="Testcare Health", status="open", work_state="work_now")
    assert where(kind, 852) == [("listed", "denial_in_window", "11402", 9000)]


def test_one_line_sent_again_under_another_modifier_is_no_second_lesion(kind):
    """EMA billed the code once: the practice sent the claim again with a 59, the payer had already paid the first one, and
    refused the second. Nothing is left to collect."""
    refused_on_a_claim_of_its_own(kind.conn, 853, "another lesion", billed=15000)
    assert where(kind, 853) == []


def test_a_visit_billed_twice_is_no_second_lesion_whatever_its_modifier(kind):
    """An office visit is paid at most once a day (the payer's 24 visits, none twice): a second one with a modifier is a
    charge posted twice."""
    usual(kind.conn, n=24, start=430)
    refused_on_a_claim_of_its_own(kind.conn, 854, "another lesion", code="99213")
    assert where(kind, 854) == []


# ====================================================================================== 7. a procedure paid at its cut price, then denied
CUT = [("CO", "59", 45), ("CO", "45", 60), ("CO", "253", 1)]


def paid_with_the_cut_then_denied(c, n: int, again: int, why: list) -> None:
    """The payer paid the biopsy $44, took it back and denied it (CO-B15) in one remittance. EMA shows `again` cents paid
    since on a check no 835 on file carries."""
    usual(c, code="11102")
    answer(c, n, "2026-09-25", 44, why, code="11102", number="A")
    undo(c, n, "2026-10-05", 44, why, code="11102", number="A")
    denied(c, n, "2026-10-05", "B15", code="11102", number="B")
    ema_line(c, n, svc=SVC, cpt="11102", bill=f"ZZ00T{n:04d}", ins_paid=again, contractual=0, balance=15000 - again, status_class="paid",
             ins_answer_rows=3, first_ins_posting="2026-09-26", first_charge_posted=SVC, last_ins_paid="2026-10-20" if again else None)
    if again:
        payment(c, n, "2026-10-20", again, svc=SVC, cpt="11102", check="880000077")


@pytest.mark.parametrize("again,left", [(0, 4400), (1000, 3400), (4400, None)])
def test_a_denial_of_a_procedure_paid_at_its_cut_price_is_worth_that_price(kind, again, left):
    """A later procedure of the day is paid at half. The payer paid it so, took the $44 back and denied it: what the denial
    costs is the $44, not the $90 a first procedure pays, and the payer's $44 on a later check settles it. Read at $90, a
    service paid again stood as $46 missed for good."""
    paid_with_the_cut_then_denied(kind.conn, 861, again, CUT)
    assert where(kind, 861) == ([("gap", "denial_in_window", "11102", left)] if left else [])


def test_a_payment_with_no_cut_says_nothing_of_the_price(kind):
    """The payer had paid $44 with no multiple-procedure cut (a short payment, for all anyone knows): the denial is worth what
    the payer usually pays."""
    paid_with_the_cut_then_denied(kind.conn, 862, 0, [("CO", "45", 106)])
    assert where(kind, 862) == [("gap", "denial_in_window", "11102", 9000)]


@pytest.mark.parametrize("case,left", [("both lesions denied", 18000), ("a payment that stands", 9000), ("another lesion's price", 9000)])
def test_a_cut_price_speaks_only_for_the_very_units_its_payer_had_paid(kind, case, left):
    """The $44 is the price of the one procedure it paid: never of two lesions denied since, of a second one denied while the
    first one's payment stands, or of another lesion."""
    c, n = kind.conn, 863
    usual(c, code="11102")
    kw = dict(code="11102", number="A")
    if case == "a payment that stands":
        _sent_837(c, "K863", f"ZZ00T{n:04d}C001", SVC, [("11102", 150), ("11102", 150)])
        answer(c, n, "2026-09-25", 44, CUT, **kw)
        denied(c, n, "2026-10-05", "B15", code="11102", claim="C002", number="B")
    else:
        mods = '["59"]' if case == "another lesion's price" else None
        answer(c, n, "2026-09-25", 44, CUT, mods=mods, **kw)
        undo(c, n, "2026-10-05", 44, CUT, mods=mods, **kw)
        denied(c, n, "2026-10-05", "B15", code="11102", number="B", also=((0, [("CO", "B15", 150)]),) if case == "both lesions denied" else ())
    assert [x for x in where(kind, n) if x[1] == "denial_in_window"] == [("gap", "denial_in_window", "11102", left)]
