"""The rules that put a payer's own entries on the claims they belong to (remitwatch/returned.py), each on the smallest set of
remittances that shows it. tests/test_medicare_gives_money_back.py has the same rules on whole files, on both store kinds.

Every claim, number, day and amount here is invented."""
from __future__ import annotations

import json
import os
import sqlite3
import sys
from collections import defaultdict

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import returned  # noqa: E402
from remitwatch import selfcheck as sc  # noqa: E402

A, B = "CLAIM A", "CLAIM B"
FULL = 12_000
TODAY = "2026-09-01"


class Book:
    """Remittances as the ledger hands them to returned.py: their entries, and their answers to the claims."""

    def __init__(self) -> None:
        self.rows, self.answers, self.named, self.n = [], [], set(), 0

    def remit(self, day: str, answers: tuple = (), entries: tuple = (), who: str = "P1", name: str = "MEDICARE TEST") -> list[int]:
        """One remittance: its answers (claim, claim status, cents paid) and its entries (reason, reference, cents). The places of its entries."""
        self.n += 1
        for claim, status, cents in answers:
            self.answers.append((claim, who, day, f"r{self.n}", status, cents))
            self.named.add(claim)
        at = len(self.rows)
        self.rows += [(ref, cents, day, who, f"r{self.n}", code, name) for code, ref, cents in entries]
        return list(range(at, len(self.rows)))

    def paid(self, claim: str, day: str = "2026-04-10", cents: int = FULL) -> None:
        self.remit(day, [(claim, "1", cents)])

    def carried(self, claim: str, day: str = "2026-05-01", cents: int = FULL) -> None:
        """The payment reversed, and its balance carried forward to a later check."""
        self.remit(day, [(claim, "22", -cents), (claim, "1", 0)], [("FB", claim, -cents)])

    def withheld(self, claim: str, day: str = "2026-05-15", cents: int = FULL) -> list[int]:
        return self.remit(day, (), [("WO", claim, cents)])

    def gone(self, claim: str) -> None:
        """Paid, reversed, and the money withheld from a later check."""
        self.paid(claim), self.carried(claim), self.withheld(claim)

    def approved(self, claim: str, day: str = "2026-06-15", cents: int = FULL) -> None:
        """Approved again on a remittance that holds the new payment back."""
        self.remit(day, [(claim, "22", 0), (claim, "1", cents)], [("J1", claim, cents)])

    def back(self, day: str, cents: int = FULL, code: str = "72", **k) -> int:
        """Money added to a check under a number of the payer's own, which names no claim."""
        return self.remit(day, (), [(code, f"4001{self.n:05d}", -cents)], **k)[0]

    @staticmethod
    def payer_of(claim: str, who: str) -> tuple:
        return "payer", who

    def moves(self) -> dict:
        return returned.moves(self.rows, [r[0] for r in self.rows], self.named, self.answers, self.payer_of)

    def elsewhere(self) -> dict[int, str]:
        return returned.recovered_elsewhere(self.rows, [r[0] for r in self.rows], self.named, self.moves(), self.payer_of)

    def place(self, today: str = TODAY, by_name=lambda claim, name: None) -> dict:
        answered: dict = defaultdict(lambda: defaultdict(int))
        for claim, _who, _day, remit, _status, cents in self.answers:
            answered[remit][claim] += cents
        names = [r[0] for r in self.rows]
        return returned.place(self.rows, names, self.named, set(names) - self.named, self.moves(), answered, {}, self.payer_of, by_name, today)


@pytest.fixture
def book() -> Book:
    return Book()


# ------------------------------------------------------------------ what one remittance did for a claim
def test_a_hold_released_by_an_entry_of_its_own_is_money(book):
    """The payer releases what it had held back: the check is larger by it, so the money came."""
    book.gone(A), book.approved(A)
    book.remit("2026-06-20", (), [("J1", A, -FULL)])
    last = book.moves()[(A, ("payer", "P1"))][-1]
    assert (last.cash, last.sent, last.forward) == (FULL, FULL, 0)


def test_a_held_payment_that_is_reversed_brings_nothing(book):
    book.gone(A), book.approved(A)
    book.remit("2026-06-20", [(A, "22", -FULL)], [("J1", A, -FULL)])
    last = book.moves()[(A, ("payer", "P1"))][-1]
    assert (last.cash, last.sent) == (0, 0)


def test_a_refund_the_practice_sent_is_money_out_of_its_hand(book):
    """The practice refunded the payment by a check of its own: the payer's reversal and its 72 net to nothing on the remittance, and the
    claim's money is gone all the same. Approved again, a return of that amount is this claim's."""
    book.paid(A)
    book.remit("2026-05-01", [(A, "22", -FULL)], [("72", A, -FULL)])
    book.approved(A)
    i = book.back("2026-06-30")
    assert book.place()["placed"] == {i: A}


def test_a_refund_beside_a_larger_withholding_leaves_no_balance():
    took_more = returned.Move("2026-05-01", "r1", took=20_000, gave=FULL, refund=FULL)
    paid_a_balance = returned.Move("2026-05-01", "r1", forward=FULL), returned.Move("2026-06-01", "r2", gave=FULL, refund=FULL)
    assert returned.balance([took_more]) == {}
    assert returned.balance(list(paid_a_balance)) == {"r2": FULL}


# ------------------------------------------------------------------ a balance carried under a claim and withheld under another number
def test_a_balance_is_looked_for_elsewhere_only_once_the_claim_is_approved_again(book):
    book.paid(A), book.carried(A)
    i, = book.withheld("990011")
    book.remit("2026-06-20", [(A, "1", 0)])             # (an answer that approves nothing)
    assert book.elsewhere() == {}
    book.approved(A, "2026-06-25")
    assert book.elsewhere() == {i: A}


def test_a_balance_withheld_in_parts_under_one_number_is_that_balance(book):
    book.paid(A), book.carried(A)
    parts = book.withheld("990011", cents=7_000) + book.withheld("990011", "2026-05-22", 5_000)
    book.withheld("990022", cents=5_000)                # another number's, which is no part of it
    book.approved(A)
    assert book.elsewhere() == {i: A for i in parts}


@pytest.mark.parametrize("day", ["2026-04-20", "2026-06-20"], ids=["before the balance was carried", "after the approval"])
def test_money_withheld_at_another_time_is_not_that_balance(book, day):
    book.paid(A), book.carried(A)
    book.withheld("990011", day)
    book.approved(A)
    assert book.elsewhere() == {}


def test_one_withholding_is_the_balance_of_one_claim(book):
    """Two claims carried $120.00 each and one withholding of $120.00: the money is short once, on the claim carried first."""
    for claim, day in ((A, "2026-05-01"), (B, "2026-05-02")):
        book.paid(claim), book.carried(claim, day)
    i, = book.withheld("990011")
    book.approved(A), book.approved(B)
    assert book.elsewhere() == {i: A}


# ------------------------------------------------------------------ whose money a return is
def test_a_fee_that_names_no_claim_is_not_a_claim_a_return_can_be_for(book):
    """An entry for something else (here CS) of the same amount stands beside the claim's withholding: the return is the claim's."""
    book.gone(A)
    book.remit("2026-05-20", (), [("CS", "990033", FULL)])
    i = book.back("2026-06-30")
    got = book.place()
    assert (got["placed"], got["several"]) == ({i: A}, set())


def test_what_was_withheld_under_a_number_not_on_file_can_be_what_a_return_is_for(book):
    book.gone(A)
    book.withheld("990011")
    i = book.back("2026-06-30")
    got = book.place()
    assert (got["placed"], got["several"], got["unclear"][(A, ("payer", "P1"))]["claims"]) == ({}, {i}, 2)


def test_an_approval_older_than_the_newest_withholding_approves_other_money(book):
    """A was approved and sent its money in May, then taken back again. B's approval is the one the return of June answers."""
    book.gone(A), book.approved(A, "2026-05-20")
    book.remit("2026-05-25", (), [("WO", A, -FULL)])
    book.carried(A, "2026-06-01"), book.withheld(A, "2026-06-10")
    book.gone(B), book.approved(B)
    i = book.back("2026-06-30")
    assert book.place()["placed"] == {i: B}


def test_a_return_larger_than_what_the_approval_still_owes_is_another_claims(book):
    """A was approved for $80.00 of its $120.00 before the return came: the payer sends no more than that. The $120.00 are B's."""
    book.gone(A), book.approved(A, cents=8_000)
    book.gone(B), book.approved(B)
    i = book.back("2026-06-30")
    got = book.place()
    assert (got["placed"], got["several"]) == ({i: B}, set())


def test_money_that_came_back_by_name_is_not_given_back_again(book):
    """The claim was paid once more as a claim sent again, then its first money came back by an entry that names it. A later return of
    the same amount is not its."""
    book.paid(A), book.withheld(A)
    book.paid(A, "2026-06-01")
    i = book.back("2026-06-30")
    assert book.place()["placed"] == {i: A}             # (the first one's money, which nothing had given back)
    book.remit("2026-06-10", (), [("WO", A, -FULL)])
    got = book.place()
    assert (got["placed"], got["several"]) == ({}, set())


def test_an_allowance_is_a_claims_only_where_it_is_all_that_is_missing(book):
    book.gone(A), book.approved(A)
    book.back("2026-06-30", 4_730, "C5")
    assert book.place()["placed"] == {}
    i = book.back("2026-07-02", FULL, "C5")
    assert book.place()["placed"] == {i: A}


def test_an_allowance_before_the_approval_is_the_claims_only_beside_its_return(book):
    """The approval of June 15 adds $1.50. A C5 of $1.50 that came before it on a check of its own can be anybody's; one beside the
    claim's return is the claim's."""
    book.gone(A)
    first = book.back("2026-05-19")
    book.back("2026-06-01", 150, "C5")
    book.approved(A, cents=12_150)
    assert book.place()["placed"] == {first: A}
    beside = Book()
    beside.gone(A)
    both = beside.remit("2026-05-19", (), [("72", "400100001", -FULL), ("C5", "400100002", -150)])
    beside.approved(A, cents=12_150)
    assert beside.place()["placed"] == {i: A for i in both}


def test_a_return_under_another_payer_id_is_found_by_the_payers_name(book):
    book.gone(A), book.approved(A)
    i = book.back("2026-06-30", who="P2")
    assert book.place()["placed"] == {}
    assert book.place(by_name=lambda claim, name: ("payer", "P1") if name == "MEDICARE TEST" else None)["placed"] == {i: A}


def test_what_comes_by_name_later_settles_whose_an_earlier_return_was(book):
    """In May the return can be A's or B's. In June A's money comes by an entry that names A: the return was B's."""
    book.gone(A), book.gone(B)
    i = book.back("2026-05-19")
    assert book.place()["several"] == {i}
    book.remit("2026-06-25", (), [("WO", A, -FULL)])
    got = book.place()
    assert (got["placed"], got["several"], got["unclear"]) == ({i: B}, set(), {})


def test_a_balance_the_remittance_itself_carries_forward_offsets_no_return(book):
    """One remittance reverses another claim's payment, carries that balance forward under a number of its own, and returns $120.00: the
    return is money, not the acknowledgement of a refund."""
    book.gone(A), book.approved(A)
    i = book.remit("2026-06-30", [(B, "22", -FULL)], [("FB", "990044", -FULL), ("72", "400100009", -FULL)])[1]
    assert book.place()["placed"] == {i: A}


def test_a_return_that_its_own_remittance_takes_again_moved_no_money(book):
    book.gone(A), book.approved(A)
    book.remit("2026-06-30", [(B, "22", -FULL)], [("72", "400100009", -FULL)])
    assert book.place()["placed"] == {}


def test_the_self_audit_counts_what_came_back_from_the_newest_reversal_on():
    """Paid, reversed and sent back in June; reversed again in July, and withheld. What came in June is the money that July took."""
    who = sc._payer_key("MEDICARE", "15101")
    row = lambda on, lk: ("99214", on, -FULL, "MEDICARE", "MB", 0, "15101", "22", "", "", "2026-04-01", *[None] * 3, lk, FULL, 1, None, 1, A)      # noqa: E731
    first = [(who, "FB", "2026-05-01", -FULL, 0), (who, "WO", "2026-05-15", FULL, 0), (who, "WO", "2026-06-05", -FULL, FULL)]
    again = [(who, "FB", "2026-07-01", -FULL, 0), (who, "WO", "2026-07-15", FULL, 0)]
    took = [("2026-05-01", "L1"), ("2026-07-01", "L2")]
    rev = [(who, on, lk, FULL) for on, lk in took]
    assert sc._returned_since({A: (first, rev[:1])}, [row(*took[0])]) == FULL
    assert sc._returned_since({A: (first + again, rev)}, [row(*x) for x in took]) == 0


def test_returns_that_together_are_what_the_remittance_takes_moved_no_money():
    assert returned._no_money([7_000, 5_000], [FULL]) == {0, 1}
    assert returned._no_money([7_000, 5_000], [5_000]) == {1}
    assert returned._no_money([7_000, 5_000], []) == returned._no_money([], [FULL]) == set()


def test_a_return_gives_back_only_what_was_withheld_before_its_day():
    day = ("2026-05-19", 1)
    assert returned.settle([(day, 0)], [(day, 0)], lambda n: A) == ([], [])
    assert returned.settle([(day, 0)], [(("2026-05-18", 1), 0)], lambda n: A)[0] == [((day, 0), (("2026-05-18", 1), 0))]


def test_money_that_comes_back_settles_the_withholding_of_its_own_amount_first():
    older, newer = ["2026-05-01", FULL], ["2026-06-01", 5_000]
    assert returned._absorb([older, newer], FULL) == [(older, FULL)] and (older[1], newer[1]) == (0, 5_000)
    older, newer = ["2026-05-01", FULL], ["2026-06-01", 5_000]
    assert returned._absorb([older, newer], 6_000) == [(newer, 5_000), (older, 1_000)]


def test_a_claims_money_is_out_from_its_first_withholding_until_all_of_it_is_back(book):
    book.paid(A), book.carried(A)
    book.withheld(A, "2026-05-15", 7_000), book.withheld(A, "2026-05-22", 5_000)
    book.remit("2026-06-10", (), [("WO", A, -FULL)])
    book.carried(A, "2026-06-20"), book.withheld(A, "2026-07-01")
    assert book.place()["rounds"] == {(A, ("payer", "P1")): ["2026-05-15", "2026-07-01"]}


# ------------------------------------------------------------------ what the pages read of it
def test_the_pages_read_only_the_claims_an_entry_was_settled_on():
    """The table also holds what an entry that names its own claim really brought. That is no claim it was settled on."""
    conn = sqlite3.connect(":memory:")
    conn.execute(f"CREATE TABLE {returned.TABLE} (plb_id INTEGER, claim_id TEXT, returned_cents INTEGER, returned_on TEXT, reason_code TEXT, "
                 "settled INTEGER, came_cents INTEGER, refund_cents INTEGER)")
    conn.executemany(f"INSERT INTO {returned.TABLE} VALUES (?,?,?,?,?,?,?,?)",
                     [(1, A, FULL, "2026-06-30", "72", 1, None, None), (2, B, FULL, "2026-05-01", "WO", 0, 0, 0)])
    assert returned.claims_of(conn) == {1: A}
    assert returned.less_than_said(conn) == {2: (0, 0)}


def item(**k) -> dict:
    return {"signal": "TAKEBACK", "payer_group": "Medicare KY", "shortfall_cents": FULL,
            "evidence": json.dumps({"approved_again": {"date": "2026-06-15", "withheld_on": "2026-05-15", "back_cents": 0}}), **k}


def facts(*rows: dict, pays: tuple = (), entries: tuple = ()) -> dict:
    return {"r835": {"rows": list(rows), "plb": list(entries)}, "ema": {"pays": list(pays)}}


APPROVAL = {"line_key": "x1", "claim_key": "c1", "status": "1", "paid": FULL, "date": "2026-06-15", "tk": "t9", "trace": "TR0009", "taken": FULL, "taken_listed": 1}


def test_the_step_says_whether_ema_already_shows_the_payment():
    """The approval's remittance says $120.00 paid, though no money came with it, and EMA posts what a remittance says."""
    again = returned.approved_of(item())
    posted = returned._in_ema(facts(APPROVAL, pays=({"trace_key": "t9", "cents": FULL, "posted": "2026-06-18"},)), again)
    by_check = returned._in_ema(facts(APPROVAL, pays=({"check": "TR0009", "cents": FULL, "posted": "2026-06-18"},)), again)
    assert posted == by_check == ("EMA already shows the $120.00 as paid: it posted the remittance of Jun 15, 2026 on Jun 18, 2026, though no money "
                                  "came with it. Do not post it a second time.")
    not_yet = returned._in_ema(facts(APPROVAL, pays=({"trace_key": "t1", "cents": FULL, "posted": "2026-04-12"},)), again)
    assert not_yet.startswith("Posting the remittance of Jun 15, 2026 already puts the $120.00 on the claim in EMA"), not_yet


@pytest.mark.parametrize("rule, asked", [("approved_not_paid", False), ("person_started", False), ("follow_up_due", True), ("work_stale", True),
                                         ("person_reported_follow_up", True)])
def test_a_second_call_quotes_the_first(rule, asked):
    do, steps, who = returned.step(item(), {"rule": rule, "work": {"date": "2026-07-20"}}, "The facts.", facts(APPROVAL))
    assert do == ("Call Medicare KY: it approved this claim again on Jun 15, 2026. Ask on which date and check it sent the $120.00 it had held back.")
    assert steps[0].startswith("It was asked before, on Jul 20, 2026, and no payment has come since.") is asked, steps[0]
    assert steps[int(asked)] == "The facts." and who == "A/R follow-up biller"


def test_the_wait_after_a_call_says_what_for_and_until_when():
    st = {"rule": "appeal_wait", "follow_up_on": "2026-08-19", "work": {"date": "2026-07-20"}}
    do, steps, _who = returned.wait_step(item(), st)
    assert do == "Wait for the $120.00 Medicare KY approved on Jun 15, 2026: it was asked for on Jul 20, 2026. Follow up on Aug 19, 2026 if nothing comes."
    assert "quoting the first call's reference number" in steps[0]
    assert returned.wait_step(item(), dict(st, rule=returned.NOT_YET)) is returned.wait_step(item(), dict(st, follow_up_on=None)) is None
    assert returned.wait_step(item(signal="UNDERPAID"), st) is None


@pytest.mark.parametrize("since, rule, block", [(None, returned.NOT_YET, "waiting"), ("2026-06-01", returned.NOT_YET, "waiting"), ("2026-06-20", None, "call")],
                         ids=["nobody's yet", "started before the approval", "started after it"])
def test_who_owes_the_next_word_once_the_claim_is_approved_again(since, rule, block):
    """Within the 30 days the money may still come: the payer owes the next word, unless somebody started on the item after the approval."""
    res: dict = {}
    got = returned.approved_state(item(), "2026-06-25", res, lambda state, rule, basis, rows=None, follow=None: {"state": state, "rule": rule, "follow": follow}, since)
    assert (got and got["rule"], res["appeal_block"]) == (rule, block)
    assert got is None or (got["state"], got["follow"]) == ("waiting", "2026-07-15")


def test_an_approval_is_followed_on_its_own_item_only_where_its_remittance_held_the_payment_back():
    held = {"reason": "J1", "cents": FULL, "tk": "t9"}
    answer = {"paid": FULL, "claim_key": "c1"}
    assert returned.followed(facts(APPROVAL, entries=(held,)), answer) == APPROVAL
    assert returned.followed(facts(APPROVAL), answer) is None                                   # taken back later, by another remittance
    assert returned.followed(facts(APPROVAL, entries=(dict(held, tk="t3"),)), answer) is None
    assert returned.followed(facts(dict(APPROVAL, taken_listed=0), entries=(held,)), answer) is None
