"""
"Previously paid" (reason B13) of a service whose only payment the payer has taken back (1 Jan 2027).

A remittance that says "payment for this service may have been provided in a previous payment" repeats a payment that stands: nothing is owed, and
where that payment is not on file the page sends the biller to look it up. But where the payer's payment of the service IS on file, and so is the
reversal that took all of it back, there is nothing left for the answer to repeat: the page sent a biller to look for a payment whose takeback the
files hold. Such a refusal is worked as what it is, a payment taken back and never given again.

Every row is invented; the remittances go through the real loader and the Detector, on the server's store, the compact one and its image.
"""
from __future__ import annotations

import sqlite3

import pytest

from remitwatch import story
from tests import ema_fixtures as F
from tests.test_detect_second_payer_more import S, SUP, _env, remit, w  # noqa: F401
from tests.test_the_second_payer_has_only_the_old_answer import TODAY, medicare
from tests.test_words_second_payers import second_835

FIRST = [(S, "99213", 150, 72, [("CO", "45", 60), ("PR", "2", 18)], {"allowed_cents": 9000})]


def undone(lines):
    return [(s, c, -a, -p, [(g, r, -x) for g, r, x in adj], {"allowed_cents": 0}) for s, c, a, p, adj, _k in lines]


def page(w, f):
    was, w.conn.row_factory = w.conn.row_factory, sqlite3.Row
    try:
        out = story.explain(w.conn, f["finding_id"], today=TODAY)
    finally:
        w.conn.row_factory = was
    return " ".join([out["verdict"]["sentence"], out["next_step"]["action"], *(out["next_step"].get("steps") or [])])


def previously_paid(w, cents, *, back, again=None):
    """Medicare paid $72.00 on Mar 20 (`back`: and took it back on Apr 20), and answers on May 20 that it paid `cents` before."""
    medicare(w, "2026-03-20", FIRST, k=1, status="1")
    if back:
        medicare(w, "2026-04-20", undone(FIRST), status="22", k=2)
    if again:
        medicare(w, "2026-05-02", again, k=3, status="1")
    medicare(w, "2026-05-20", [(S, "99213", 150, 0, [("CO", "45", 150 - cents), ("PI", "B13", cents)])], k=4, status="1")
    w.run(TODAY)
    return w.items("signal LIKE 'DENIED%'")


@pytest.mark.parametrize("cents", [72, 90])
def test_a_payment_taken_back_is_none_it_can_repeat(w, cents):
    """Whether it names the payment itself or the amount allowed."""
    got = previously_paid(w, cents, back=True)
    assert len(got) == 1 and got[0]["work_state"] == "work_now", [(f["signal"], f["work_state"], f["state_rule"]) for f in got]
    text = page(w, got[0])
    assert got[0]["state_rule"] != "check_first" and "remittance is not on file" not in text, text
    assert "took back its $72.00" in text or "took the payment back" in text, text


def test_a_payment_that_stands_is_the_one_it_repeats(w):
    """The control: nothing was taken back, so nothing is owed."""
    got = previously_paid(w, 72, back=False)
    assert [f for f in got if f["work_state"] == "work_now"] == [], [(f["signal"], f["work_state"], f["state_rule"]) for f in got]


def test_a_payment_made_again_since_is_the_one_it_repeats(w):
    """It took the first payment back and paid the service anew before it answered so."""
    got = previously_paid(w, 72, back=True, again=FIRST)
    assert [f for f in got if f["work_state"] == "work_now"] == [], [(f["signal"], f["work_state"], f["state_rule"]) for f in got]


def test_beside_a_smaller_payment_that_stands_the_answer_is_no_new_refusal(w):
    """It took the $72.00 back, paid $40.00 anew, and says that it paid $72.00 before. The $40.00 stands, and whether that is short is that payment's
    own question: this answer refuses nothing."""
    smaller = [(S, "99213", 150, 40, [("CO", "45", 92), ("PR", "2", 18)], {"allowed_cents": 5800})]
    got = previously_paid(w, 72, back=True, again=smaller)
    assert [f for f in got if f["work_state"] == "work_now"] == [], [(f["signal"], f["work_state"], f["state_rule"]) for f in got]


def test_a_payment_taken_back_later_says_nothing_of_an_answer_before_it(w):
    """Medicare says on May 20 that it paid $72.00 before, and its one payment on file is from June: the payment it means is an older one, and the page
    says to look it up. That June's payment was taken back since changes nothing of that."""
    medicare(w, "2026-05-20", [(S, "99213", 150, 0, [("CO", "45", 78), ("PI", "B13", 72)])], k=4, status="1")
    medicare(w, "2026-06-10", FIRST, k=5, status="1")
    medicare(w, "2026-06-24", undone(FIRST), status="22", k=6)
    w.run(TODAY)
    got = [f for f in w.items("signal LIKE 'DENIED%'") if f["payment_date"] == "2026-05-20"]
    assert [f["state_rule"] for f in got] == ["check_first"], [(f["signal"], f["work_state"], f["state_rule"]) for f in got]


def test_with_no_payment_on_file_at_all_the_page_still_says_to_look_it_up(w):
    """The older rule's own case: the payment it means is on no remittance here."""
    medicare(w, "2026-05-20", [(S, "99213", 150, 0, [("CO", "45", 78), ("PI", "B13", 72)])], k=4, status="1")
    w.run(TODAY)
    got = w.items("signal LIKE 'DENIED%'")
    assert [(f["work_state"], f["state_rule"]) for f in got] == [("work_now", "check_first")], [(f["signal"], f["work_state"], f["state_rule"]) for f in got]
    assert "remittance is not on file" in page(w, got[0])


@pytest.mark.parametrize("carc", ["18", "B13"])
@pytest.mark.parametrize("took, asked", [(0, []), (2, [("TAKEBACK", None, 200)]), (5, [("DENIED_DUPLICATE_UNPAID", "its own", 1800)])],
                         ids=["nothing taken back", "a little of it", "all of it"])
def test_a_second_insurers_answer_stands_while_most_of_its_payment_does(w, took, asked, carc):
    """Medicare left $18.00 on each of two lesions. The supplement paid $5.00 of each, by its own price, and refuses both as copies when the claim comes
    again. Of a payment it took a little back from, the answer stands: the copy's refusal asks for nothing, only the $2.00 it took is a row of its own
    (rules 2.31). With all of one payment taken back, nothing is left of that lesion's answer, and its share is asked for."""
    lesion = (S, "17000", 150, 72, [("CO", "45", 60), ("PR", "2", 18)], {"allowed_cents": 9000})
    medicare(w, "2026-03-20", [lesion, lesion], k=1)
    second_835(w, 1, "2026-04-05", [(S, "17000", 18, 5, [("CO", "45", 13)])] * 2, payer=SUP)
    if took:
        tk = remit(w.s, trace=F.check_no(709), paid_on="2026-05-01", payer=SUP, claims=[
            {"pcn": F.claim_id(60), "last": "OTHER", "first": "ECHO", "lines": [("2026-03-05", "99212", 90, 30, [("CO", "45", 60)])]}])
        w.conn.execute("INSERT INTO plb (transaction_key, payer_name, payment_date, reason_code, reference, amount_cents) VALUES (?, ?, '2026-05-01', 'WO', ?, ?)",
                       (tk, SUP, F.claim_id(8), took * 100))
        w.conn.commit()
    second_835(w, 3, "2026-06-01", [(S, "17000", 18, 0, [("OA", carc, 18)])] * 2, payer=SUP)
    w.run(TODAY)
    got = [(f["signal"], f["carc"], f["work_state"], f["shortfall_cents"]) for f in w.items()]
    assert got == [(signal, why and carc, "work_now", cents) for signal, why, cents in asked], got
