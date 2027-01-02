"""
A second payer's answer that says nothing was left, after the first payer had left a share (the past-date reruns of 1 Jan 2027).

Medicare refuses a visit and sends the claim on, then pays it after all and leaves a share. The second payer's $0 comes on that day or later, and by its date
it looked like the answer to that share: the share was on no list. What the answer says shows what it read: its reason 23 (settled by the payers
before it) covers the whole charge, so it had been told that nothing was left. That is Medicare's first answer, the refusal. In the practice's files 34
of 34 such payers that were asked again within 45 days paid, and 15 of 17 of those that gave no answer to the refusal before.

Every row is invented. Each story runs on the server's file store, the compact in-memory store, and that store's image opened again.
"""
from __future__ import annotations

import datetime as dt
import json

import pytest

from tests.test_detect_second_payer_more import MED835, S, SUP, _env, ema_medicare, w  # noqa: F401
from tests.test_second_payer_read_by_hand import said, state
from tests.test_the_second_payer_has_only_the_old_answer import (PAID, REFUSED, TODAY, agrees, back, in_ema, medicare, none, one, posting, supplement)
from tests.test_words_second_payers import second_835

D = dt.date
NOTHING_LEFT = ("OA", "23", 150)
LESS = [(S, "99213", 150, 78, [("CO", "45", 60), ("PR", "2", 12)], {"allowed_cents": 9000})]


def _refused_then_paid(w, *, answered_it=False, **kw):
    medicare(w, "2026-03-20", REFUSED, status="19", crossover=SUP, k=1)
    if answered_it:
        supplement(w, "2026-04-10", NOTHING_LEFT, k=2)
    medicare(w, "2026-05-01", PAID, **kw)


@pytest.mark.parametrize("answered_it", [False, True], ids=["its only answer", "had answered the refusal"])
@pytest.mark.parametrize("on", ["2026-05-01", "2026-05-08", "2026-06-05"])
@pytest.mark.parametrize("status,why", [("1", NOTHING_LEFT), ("2", NOTHING_LEFT), ("2", ("OA", "94", 150))])
def test_it_answered_the_refusal_whatever_its_day(w, status, why, on, answered_it):
    _refused_then_paid(w, answered_it=answered_it)
    supplement(w, on, why, status=status)
    w.load(in_ema(posting(D.fromisoformat(on) + dt.timedelta(days=3))))
    w.run(TODAY)
    f = one(w)
    assert state(w) == ("work_now", "second_needs_new_answer", 1800), (w.snb(), w.wiring())
    verdict, action, steps, title, basis = said(w, TODAY)
    day = {"2026-05-01": "May 1, 2026", "2026-05-08": "May 8, 2026", "2026-06-05": "Jun 5, 2026"}[on]
    assert action.startswith(f"Send {MED835}'s new remittance to ") and "ask it to process the coinsurance ($18.00) again" in action, action
    assert f"its answer of {day} says that nothing was left to pay" in action, action
    assert f"answered on {day} that nothing was left to pay" in basis and "not by the one of May 1, 2026" in basis, basis
    assert f"answered on {day} as if nothing were left" in verdict and "first answer, not by this payment" in verdict, verdict
    assert "answered as if nothing were left" in title and "never billed" not in title + verdict + action, title
    assert " before " not in action + verdict and "before this payment came" not in title, (action, verdict, title)      # (it came after)
    assert f"Say that its answer of {day} went by the first payer's earlier answer, which that remittance replaces." in steps, steps
    before = json.loads(f["evidence"])["second_before"]
    assert (before["on"], before["paid"], before["known"], before["since"]) == (on, 0, 0, True), before
    agrees(w, 1800)


@pytest.mark.parametrize("status", ["1", "2"])
def test_one_that_says_when_it_got_the_claim_is_asked_the_same_way(w, status):
    """Its remittance names the day it received the claim, after Medicare's payment: read as a claim sent again, whose refusal is worked with its reason.
    On 1 Jan 2027 one such row said "Read the reason (the denial): fix and resubmit if it names an error, appeal if the payer is wrong"."""
    _refused_then_paid(w, answered_it=True)
    tk = supplement(w, "2026-06-05", NOTHING_LEFT, status=status)
    w.conn.execute("UPDATE claims SET received_date = '2026-05-20' WHERE transaction_key = ?", (tk,))
    w.conn.commit()
    w.load(in_ema(posting(D(2026, 6, 8))))
    w.run(TODAY)
    assert state(w) == ("work_now", "second_needs_new_answer", 1800), (w.snb(), w.wiring())
    verdict, action, steps, title, basis = said(w, TODAY)
    assert action.startswith(f"Send {MED835}'s new remittance to ") and "its answer of Jun 5, 2026 says that nothing was left to pay" in action, action
    assert "the denial" not in action + " ".join(steps) and "went by" in basis, (steps, basis)


@pytest.mark.parametrize("answered_it,open_", [(True, False), (False, True)])
def test_after_45_days_only_its_first_answer_is_read_so(w, answered_it, open_):
    """It had answered the refusal, and weeks later it answers again with nothing: one in five of those asked again paid, so that stands as its answer."""
    _refused_then_paid(w, answered_it=answered_it)
    supplement(w, "2026-06-25", NOTHING_LEFT)
    w.load(in_ema())
    w.run(TODAY)
    if open_:
        assert state(w) == ("work_now", "second_needs_new_answer", 1800), (w.snb(), w.wiring())
    else:
        none(w)


@pytest.mark.parametrize("why", [[("OA", "23", 132), ("CO", "45", 18)], [("OA", "23", 132), ("PR", "1", 18)], [("PR", "204", 150)], [("OA", "23", 140), ("CO", "45", 10)]],
                         ids=["cut by its contract", "its own deductible", "not in its plan", "it saw a part of it"])
def test_an_answer_that_saw_the_share_settles_it(w, why):
    _refused_then_paid(w)
    supplement(w, "2026-05-20", *why)
    w.load(in_ema())
    w.run(TODAY)
    none(w)
    agrees(w)


def test_nothing_left_on_medicares_only_answer_settles_it(w):
    """Some plans pay nothing once another has paid, and say so with the same reason. Medicare had refused nothing here: there is no older answer to have read."""
    medicare(w, "2026-05-01", PAID, status="19", crossover=SUP)
    supplement(w, "2026-05-12", NOTHING_LEFT)
    w.load(in_ema())
    w.run(TODAY)
    none(w)


def test_nothing_left_where_medicare_had_left_a_share_from_the_start_settles_it(w):
    """Medicare paid twice, and each of its answers left a share. "Nothing was left" can be about neither: this plan pays nothing beside another."""
    medicare(w, "2026-03-20", LESS, status="19", crossover=SUP, k=1)
    medicare(w, "2026-05-01", PAID)
    supplement(w, "2026-05-12", NOTHING_LEFT)
    w.load(in_ema())
    w.run(TODAY)
    assert w.snb() == [], (w.snb(), w.wiring())


def test_a_payment_medicare_took_back_is_no_answer_that_left_nothing(w):
    """Medicare paid, took it back and paid again a week later, the same share each time."""
    medicare(w, "2026-04-10", PAID, status="19", crossover=SUP, k=1)
    medicare(w, "2026-05-04", back(PAID), status="22", k=2)
    medicare(w, "2026-05-11", PAID)
    supplement(w, "2026-05-18", NOTHING_LEFT)
    w.load(in_ema())
    w.run(TODAY)
    none(w)


def test_what_had_been_settled_may_stand_beside_one_piece_alone(w):
    """The service on two lines, and what the payers before it had settled of both beside the first."""
    _refused_then_paid(w)
    second_835(w, 1, "2026-05-20", [(S, "99213", 100, 0, [("OA", "23", 150)]), (S, "99213", 50, 0, [])], payer=SUP)
    w.load(in_ema())
    w.run(TODAY)
    assert state(w) == ("work_now", "second_needs_new_answer", 1800), (w.snb(), w.wiring())
    agrees(w, 1800)


@pytest.mark.parametrize("left", [0, 18], ids=["paid nothing of it", "paid it"])
def test_a_payer_that_answers_in_pieces_is_read_as_a_whole(w, left):
    """One payer gives each service on three lines: the share, a cent of its contract, and what the first payer had settled, with reason 23 for the whole of that piece.
    That piece alone says nothing of the share."""
    _refused_then_paid(w)
    second_835(w, 1, "2026-05-20", [(S, "99213", 18, left, [] if left else [("PR", "1", 18)]), (S, "99213", 1, 0, [("CO", "45", 1)]), (S, "99213", 131, 0, [("OA", "23", 131)])], payer=SUP)
    w.load(in_ema(*([posting(D(2026, 5, 22), 18)] if left else [])))
    w.run(TODAY)
    none(w)


def test_what_it_paid_and_took_back_was_not_its_last_word(w):
    """Medicare left a share and the supplement paid it. Medicare then refused the visit, so the supplement took its money back and answered with nothing left.
    Medicare has paid again since. All of what it leaves now is open: the old payment does not stand for a part of it."""
    medicare(w, "2026-03-20", PAID, status="19", crossover=SUP, k=1)
    supplement(w, "2026-04-01", ("OA", "23", 132), paid=18, k=2)
    medicare(w, "2026-04-20", back(PAID), status="22", k=2)
    medicare(w, "2026-04-20", REFUSED, k=3)
    second_835(w, 3, "2026-05-05", [(S, "99213", -150, -18, [("OA", "23", -132)])], status="22", payer=SUP)
    supplement(w, "2026-05-05", NOTHING_LEFT, k=4)
    medicare(w, "2026-05-20", PAID)
    w.load(in_ema(posting(D(2026, 4, 3), 18, k=2), posting(D(2026, 5, 7), -18, k=3), posting(D(2026, 5, 7), k=4)))
    w.run(TODAY)
    f = one(w)
    assert state(w) == ("work_now", "second_needs_new_answer", 1800), (w.snb(), w.wiring())
    before = json.loads(f["evidence"])["second_before"]
    assert (before["on"], before["paid"], before["known"]) == ("2026-05-05", 0, 0) and not before.get("since"), before
    agrees(w, 1800)


@pytest.mark.parametrize("today,listed", [("2026-06-10", False), (TODAY, True)])
def test_where_medicare_sent_its_new_answer_on_the_usual_time_runs_first(w, today, listed):
    """The supplement has Medicare's new answer too, and may take a few weeks to give its own."""
    _refused_then_paid(w, status="19", crossover=SUP)
    supplement(w, "2026-05-08", NOTHING_LEFT)
    w.load(in_ema(ends=D.fromisoformat(today) - dt.timedelta(days=2)))
    w.run(today)
    if not listed:
        none(w)
        return
    assert state(w) == ("work_now", "second_needs_new_answer", 1800), (w.snb(), w.wiring())
    _verdict, action, _steps, _title, basis = said(w, today)
    assert "its answer of May 8, 2026 says that nothing was left to pay" in action, (action, basis)


# ------------------------------------------------------------- it names Medicare's payment on every service but this one (2 Jan 2027)
WHOLE_CUT = [("CO", "45", 150)]
WART = (S, "17110", 100, 64, [("CO", "45", 20), ("PR", "2", 16)], {"allowed_cents": 8000})
WART_PAID = (S, "17110", 100, 16, [("OA", "23", 64), ("CO", "45", 20)])


def _beside_a_wart(w, *why, on="2026-05-18", first=REFUSED, wart=WART_PAID, answered_it=False, status="2"):
    """A visit beside a procedure Medicare paid from the start; the supplement answers both on one claim, and pays the procedure's share."""
    medicare(w, "2026-03-20", [*first, WART], status="19", crossover=SUP, k=1)
    if answered_it:
        second_835(w, 3, "2026-04-10", [(S, "99213", 150, 0, [NOTHING_LEFT]), WART_PAID], payer=SUP)
    medicare(w, "2026-05-01", [*back(first), *back([WART])], status="22", k=2)
    medicare(w, "2026-05-01", [*PAID, WART])
    if why:
        second_835(w, 1, on, [(S, "99213", 150, 0, list(why)), *([wart] if wart else [])], status=status, payer=SUP)
    w.load(in_ema(*ema_medicare(8, posted=D(2026, 3, 22), paid=64, co45=20, cpt="17110", amount=100), posting(D(2026, 5, 21), 16, cpt="17110"), posting(D(2026, 5, 21))))
    w.run(TODAY)


@pytest.mark.parametrize("status", ["2", "3"])
@pytest.mark.parametrize("on", ["2026-05-01", "2026-05-18"])
def test_an_answer_that_names_no_payment_for_this_service_alone_read_the_refusal(w, on, status):
    """The supplement paid the procedure's share and named Medicare's $64.00 there. The visit it took off whole, as its contract's, and named no payment by Medicare:
    it knew the visit as Medicare had first answered it, refused. Two such shares of 2026 were on no list, for that $0 read as the plan's last word."""
    _beside_a_wart(w, *WHOLE_CUT, on=on, status=status)
    f = one(w)
    assert (f["procedure_code"], *state(w)) == ("99213", "work_now", "second_needs_new_answer", 1800), (w.snb(), w.wiring())
    verdict, action, steps, title, basis = said(w, TODAY)
    day = {"2026-05-01": "May 1, 2026", "2026-05-18": "May 18, 2026"}[on]
    assert action.startswith(f"Send {MED835}'s new remittance to ") and f"its answer of {day} names no payment by {MED835} for this service" in action, action
    assert f"answered on {day} as if {MED835} had paid nothing: it went by {MED835}'s first answer, not by this payment" in verdict, verdict
    assert f"answered on {day} as if {MED835} had paid nothing: it went by {MED835}'s first answer, not by the one of May 1, 2026" in basis, basis
    assert "nothing was left" not in action + basis and "never billed" not in title + verdict + action, (title, action, basis)
    before = json.loads(f["evidence"])["second_before"]
    assert (before["on"], before["paid"], before["known"], before["since"], before["no_payment"]) == (on, 0, 0, True, True), before
    agrees(w, 1800)


@pytest.mark.parametrize("case", ["it names the payment here", "no other service says it", "a part of the charge", "another reason", "a discount of its own",
                                  "Medicare had left the share from the start", "it had answered, and 45 days are over"])
def test_every_other_cut_of_its_contract_settles_the_share(w, case):
    """The controls: a plan whose contract pays nothing more says so with the same reason, and that is its word on the share. The weekly check agrees."""
    why = {"it names the payment here": [("OA", "23", 72), ("CO", "45", 78)], "a part of the charge": [("CO", "45", 132)],
           "another reason": [("CO", "96", 150)], "a discount of its own": [("CO", "131", 150)]}.get(case, WHOLE_CUT)
    wart = (S, "17110", 100, 16, [("CO", "45", 84)]) if case == "no other service says it" else WART_PAID
    first = PAID if case == "Medicare had left the share from the start" else REFUSED
    late_ = case == "it had answered, and 45 days are over"
    _beside_a_wart(w, *why, wart=wart, first=first, answered_it=late_, on="2026-06-25" if late_ else "2026-05-18")
    got = [f for f in w.items("signal = 'SECONDARY_NOT_BILLED' AND procedure_code = '99213' AND COALESCE(stale, 0) = 0") if f["work_state"] in ("work_now", "waiting", "cant_check")]
    assert got == [], [(f["work_state"], f["state_rule"]) for f in got]
    agrees(w)
