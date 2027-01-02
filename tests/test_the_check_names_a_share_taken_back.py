"""
The weekly check reads, by itself, the patient's share that a second insurer paid and took back (selfcheck._cov_shares_taken).

An insurer's entry on a later check names the claim and one amount, never the service. Until 2 Jan 2027 the check read only the takebacks that come as
reversals, so it shared detection's blind spot. It now reads the claim as the entry names it: the shares the first insurer leaves, less what is paid of
them. Each story runs the lists first, then takes every item away: what nothing holds any more has to be named, and what is settled stays unnamed.

Every row is invented. Each story runs on the file store, the compact one, and that store's image opened again.
"""
from __future__ import annotations

import datetime as dt

import pytest

from remitwatch import selfcheck as sc
from tests import ema_fixtures as F
from tests.test_a_second_insurers_payment_taken_back_in_part import (DAY, TODAY, excision, in_ema, lowered, numbered, paid_then_taken, supplement, takes, took_in_ema,
                                                                     wart, whole_claim)
from tests.test_a_share_taken_back_that_emas_books_closed import TAKEN, an_ar, off
from tests.test_detect_second_payer_more import P, S, SEC, SUP, SVC, _env, patient_paid, pay, w  # noqa: F401
from tests.test_money_kept_back_on_its_own_check import two_excisions
from tests.test_the_second_payer_has_only_the_old_answer import back, medicare
from tests.test_words_second_payers import second_835

KEY = f"{F.bill_id(8)}|{S}"


def named(w, lst="gap", today=TODAY):
    """The check's lines of a second insurer's takeback: (service, dollars, last day)."""
    sc.self_audit(w.conn, today=today, force=True)
    return [(r["key"].split("|")[2], r["cents"] / 100, r["deadline"]) for r in sc.audit_lists(w.conn, lst, limit=10_000)
            if r["category"] == "taken_back_in_window" and r["key"].endswith("|next")]


def without_items(w):
    w.conn.execute("DELETE FROM findings")
    w.conn.commit()


def alone(w, *want):
    """What the check names once no item holds anything."""
    without_items(w)
    got = named(w)
    assert [x[:2] for x in got] == list(want), got
    return got


# ================================================================== taken back, and nothing since
def test_one_line_for_the_claim_held_by_either_services_item(w):
    paid_then_taken(w, 4200)
    w.run(TODAY)
    assert [x[:2] for x in named(w, "listed")] == [("11402", 42.0)] and named(w) == []
    w.conn.execute("DELETE FROM findings WHERE procedure_code = '11402'")         # (the other service's item holds the claim's line too)
    w.conn.commit()
    assert [x[:2] for x in named(w, "listed")] == [("11402", 42.0)] and named(w) == []
    alone(w, ("11402", 42.0))


@pytest.mark.parametrize("cents, line", [(1200, ("17000", 12.0)), (3000, ("11402", 30.0)), (2700, ("11402", 27.0))], ids=["the wart", "the excision", "a part"])
def test_the_service_of_that_amount_else_the_largest(w, cents, line):
    paid_then_taken(w, cents)
    w.run(TODAY)
    assert named(w) == [], "the item holds it"
    alone(w, line)


def test_the_newest_entry_dates_it(w):
    """The insurer's time to dispute runs from the day it took the money."""
    paid_then_taken(w, 1000)
    w.run(TODAY)
    first = alone(w, ("11402", 10.0))[0][2]
    takes(w, 500, on="2026-06-01", k=8)
    later = named(w)
    assert [x[:2] for x in later] == [("11402", 15.0)] and (dt.date.fromisoformat(later[0][2]) - dt.date.fromisoformat(first)).days == 31, (first, later)


def test_past_its_window_it_is_no_gap(w):
    paid_then_taken(w, 4200)
    w.run("2028-07-10")
    without_items(w)
    assert named(w, today="2028-07-10") == []


def test_a_check_that_keeps_back_what_it_pays(w):
    medicare(w, "2026-03-20", DAY, k=1)
    entry_on(w, supplement(w, 1, "2026-04-05"), 4200)
    w.run(TODAY)
    assert named(w) == []
    alone(w, ("11402", 42.0))


def test_with_the_first_insurers_answer_not_on_file(w):
    """What the supplement had paid says what the share was."""
    supplement(w, 1, "2026-04-05")
    takes(w, 4200)
    w.run(TODAY)
    alone(w, ("11402", 42.0))


def test_the_first_insurers_refusal_of_a_copy_leaves_no_share_of_nothing(w):
    """Medicare's payment is not on file, only its refusal of the claim sent twice. That is no answer to the services."""
    medicare(w, "2026-03-30", [(S, c, n, 0, [("OA", "18", n)]) for c, n in (("11402", 300), ("17000", 120))], k=1)
    supplement(w, 1, "2026-04-05")
    takes(w, 4200)
    w.run(TODAY)
    alone(w, ("11402", 42.0))


def entry_on(w, tk, cents, reason="WO", payer=SUP):
    """An entry of that very remittance."""
    day = w.conn.execute("SELECT payment_date FROM transactions WHERE transaction_key = ?", (tk,)).fetchone()[0]
    w.conn.execute("INSERT INTO plb (transaction_key, payer_name, payment_date, reason_code, reference, amount_cents) VALUES (?, ?, ?, ?, ?, ?)",
                   (tk, payer, day, reason, F.claim_id(8), cents))
    w.conn.commit()


# ================================================================== settled, or another rule's: never named
def answered_again(w):
    paid_then_taken(w, 4200)
    supplement(w, 2, "2026-06-01")


def answered_again_for_the_whole_claim(w):
    paid_then_taken(w, 4200)
    whole_claim(w, 2, "2026-06-01", 42, "OA", "23")


def answered_again_with_nothing(w):
    """Its newest word is that it owes nothing: the lists read that answer."""
    paid_then_taken(w, 4200)
    second_835(w, 2, "2026-06-01", [(S, c, n, 0, [("OA", "23", n)]) for c, n in (("11402", 30), ("17000", 12))], payer=SUP)


def answered_the_whole_claim_with_nothing(w):
    paid_then_taken(w, 4200)
    whole_claim(w, 2, "2026-06-01", 0, "OA", "23")


def given_back(w):
    paid_then_taken(w, 4200)
    takes(w, -4200, on="2026-06-01", k=8)


def an_older_balance(w):
    """An FB on the check that pays the claim recovers a balance of another one."""
    medicare(w, "2026-03-20", DAY, k=1)
    entry_on(w, supplement(w, 1, "2026-04-05"), 4200, "FB")


def two_checks_that_each_hold_back_the_others(w):
    medicare(w, "2026-03-20", DAY, k=1)
    entry_on(w, supplement(w, 1, "2026-04-05"), 1200)
    entry_on(w, supplement(w, 2, "2026-04-05"), 3000)


def the_first_insurer_lowered_it(w):
    paid_then_taken(w, 1500)
    lowered(w, excision(15), wart())


def another_insurer_paid_it(w):
    """A third insurer pays both shares after the takeback."""
    paid_then_taken(w, 4200)
    second_835(w, 3, "2026-06-01", [(S, "11402", 30, 30, []), (S, "17000", 12, 12, [])], status="3")


def another_insurer_paid_the_whole_claim(w):
    """Its answer names no service."""
    paid_then_taken(w, 4200)
    whole_claim(w, 3, "2026-06-01", 42, "OA", "23", status="3", payer=SEC)


def under_a_dollar(w):
    paid_then_taken(w, 60)


NOTHING_OPEN = [answered_again, answered_again_for_the_whole_claim, answered_again_with_nothing, answered_the_whole_claim_with_nothing, given_back, an_older_balance,
                two_checks_that_each_hold_back_the_others, the_first_insurer_lowered_it, another_insurer_paid_it, another_insurer_paid_the_whole_claim,
                under_a_dollar]


@pytest.mark.parametrize("story", NOTHING_OPEN, ids=lambda f: f.__name__)
def test_a_share_that_is_settled_is_never_named(w, story):
    story(w)
    w.run(TODAY)
    assert named(w) == []
    alone(w)


# ================================================================== what EMA's books and the practice's people say
def in_the_books(w, *posted, cents=4200, more=(), today=TODAY):
    """The day is paid, $42.00 of it is taken on May 1, and EMA's books hold `posted` beside the payments."""
    paid_then_taken(w, cents)
    for f in more:
        f(w)
    w.load(in_ema(*posted), ar_rows=an_ar())
    w.run(today)
    without_items(w)


def test_what_the_patient_paid_since_settles_it(w):
    in_the_books(w, *(patient_paid(8, n, cpt=c, posted=SVC + dt.timedelta(days=90)) for c, n in (("11402", 3000), ("17000", 1200))))
    assert named(w) == []


def test_medicares_check_of_that_day_says_nothing_of_the_supplements_takeback(w):
    """Medicare refused the claim sent twice on the very day the supplement took its money, and EMA posted that answer. The takeback itself is not in EMA's books: they
    still show both shares as paid."""
    medicare(w, "2026-05-01", [(S, c, n, 0, [("OA", "18", n)]) for c, n in (("11402", 300), ("17000", 120))], k=5)
    in_the_books(w, *(pay(F.link_no(8), F.check_no(213), 0, cpt=c, svc=SVC, posted=TAKEN, payer=P["medicare"], patient=2, secondary=SUP, primary=P["medicare"])
                      for c in ("11402", "17000")))
    keys = {r[0] for r in w.conn.execute("SELECT t.payment_date FROM ema_line_payments y JOIN transactions t ON t.transaction_key = y.trace_key WHERE y.posted = ?", (TAKEN.isoformat(),))}
    assert keys == {"2026-05-01"}, keys
    assert [x[:2] for x in named(w)] == [("11402", 42.0)]


def test_a_part_the_patient_paid(w):
    in_the_books(w, patient_paid(8, 3000, cpt="11402", posted=SVC + dt.timedelta(days=90)))
    assert [x[1] for x in named(w)] == [12.0]


def test_ema_posted_the_takeback_and_nobody_paid(w):
    """Its line shows nothing open because the posting took the share off (OA-23): still open."""
    in_the_books(w, *took_in_ema(("11402", -30), ("17000", -12)), off(3000), off(1200, cpt="17000"))
    assert [x[:2] for x in named(w)] == [("11402", 42.0)]


@pytest.mark.parametrize("code", ["PR-2", "OA-23"])
@pytest.mark.parametrize("on, open_", [(dt.date(2026, 6, 10), []), (TAKEN, [("11402", 42.0)])], ids=["a person's", "the posting's own"])
def test_a_persons_write_off_since_is_their_decision(w, on, open_, code):
    """Whatever reason they gave it: staff use the remittances' own OA-23 for it too."""
    in_the_books(w, *took_in_ema(("11402", -30), ("17000", -12)), off(3000, code, on=on), off(1200, code, on=on, cpt="17000"))
    assert [x[:2] for x in named(w)] == open_


def test_a_share_taken_off_the_patients_balance_is_a_persons_decision(w):
    in_the_books(w, *took_in_ema(("11402", -30)), F.production_row(cpt="11402", pat_adj=30.0, patient=2, svc=SVC, posted=dt.date(2026, 6, 10), payer="Patient"), cents=3000)
    assert named(w) == []


def test_a_write_off_on_many_patients_lines_is_nobodys_decision(w):
    """EMA posted the same reason that day on ten patients' lines."""
    day = dt.date(2026, 6, 10)
    many = [x for n in range(20, 30) for x in (F.production_row(link=F.link_no(n), cpt="11402", charges=300, svc=SVC, posted=SVC, patient=3, dob=dt.date(1950, 1, n), primary=P["medicare"], payer=None),
                                               off(3000, "PR-2", on=day, link=F.link_no(n), patient=3, dob=dt.date(1950, 1, n)))]
    in_the_books(w, *took_in_ema(("11402", -30)), off(3000, "PR-2", on=day), *many, cents=3000)
    assert [x[:2] for x in named(w)] == [("11402", 30.0)]


def paid_by_a_check_no_remittance_has(on, *by):
    """The supplement's payment as EMA alone holds it."""
    return [pay(F.link_no(8), F.check_no(780), n, cpt=c, svc=SVC, posted=on, payer=SUP, patient=2, secondary=SUP, primary=P["medicare"]) for c, n in by]


@pytest.mark.parametrize("by, open_", [((("11402", 30), ("17000", 12)), []), ((("11402", 30),), [("17000", 12.0)])], ids=["both", "one of them"])
def test_a_payment_ema_alone_shows_since(w, by, open_):
    in_the_books(w, *took_in_ema(("11402", -30), ("17000", -12)), *paid_by_a_check_no_remittance_has(dt.date(2026, 6, 20), *by))
    assert [x[:2] for x in named(w)] == open_


def reversed_by_one_answered_by_another(w):
    """The remittance that reverses the shares carries the new payment under a claim number of no one's here."""
    second_835(w, 9, "2026-05-01", back([(S, "11402", 30, 30, []), (S, "17000", 12, 12, [])]), status="22", payer=SUP)


@pytest.mark.parametrize("posted, open_", [((0, 0), []), ((-30, -12), [("11402", 42.0)])], ids=["paid again", "gone"])
def test_emas_posting_of_that_very_check_says_whether_it_paid_again(w, posted, open_):
    """EMA posted the check that reversed the shares as $0.00, net of the new payment, or as what it took."""
    medicare(w, "2026-03-20", DAY, k=1)
    supplement(w, 1, "2026-04-05")
    reversed_by_one_answered_by_another(w)
    w.load(in_ema(*took_in_ema(("11402", posted[0]), ("17000", posted[1]))), ar_rows=an_ar())
    w.run(TODAY)
    without_items(w)
    assert [x[:2] for x in named(w)] == open_


def test_emas_books_say_nothing_of_a_payment_its_own_check_kept_back(w):
    """EMA posted that check as paid: the money it kept back never came."""
    medicare(w, "2026-03-20", DAY, k=1)
    entry_on(w, supplement(w, 1, "2026-04-05"), 4200)
    w.load(in_ema(), ar_rows=an_ar())
    w.run(TODAY)
    alone(w, ("11402", 42.0))


@pytest.mark.parametrize("posted", [dt.date(2026, 3, 30), dt.date(2026, 6, 20)], ids=["before it", "after it"])
def test_the_check_that_paid_it_first_is_found(w, posted):
    """A person found the check the supplement means, and posted it: whenever it came, it pays the share."""
    medicare(w, "2026-03-20", DAY, k=1)
    entry_on(w, supplement(w, 1, "2026-04-05"), 4200)
    w.load(in_ema(*paid_by_a_check_no_remittance_has(posted, ("11402", 30), ("17000", 12))), ar_rows=an_ar())
    w.run(TODAY)
    alone(w)


# ================================================================== the payer's own word, line by line
def commercial(w, k, on, paid, left, cut, *, status="2", code="11402"):
    """A commercial plan as second payer: it pays by its own price, leaves its own coinsurance, and takes the rest off."""
    return second_835(w, k, on, [(S, code, 300, paid, [("OA", "23", 300 - paid - left - cut), ("PR", "2", left), ("CO", "45", cut)])], status=status, payer=SEC)


def deductible(w):
    """Medicare allows $80.00 for the excision, and all of it is the patient's deductible."""
    medicare(w, "2026-03-20", [(S, "11402", 300, 0, [("CO", "45", 220), ("PR", "1", 80)], {"allowed_cents": 8000})], k=1)


def test_a_plan_that_pays_by_its_own_price_owes_no_more(w):
    """It paid $45.00 of the $80.00 twice and took one back: what its price leaves is nobody's to ask for."""
    deductible(w)
    commercial(w, 1, "2026-04-05", 45, 10, 25)
    commercial(w, 2, "2026-04-12", 45, 10, 25)
    takes(w, 4500, payer=SEC)
    w.run(TODAY)
    alone(w)
    takes(w, 4500, on="2026-06-01", k=8, payer=SEC)
    assert [x[:2] for x in named(w)] == [("11402", 45.0)], "the second one too: nothing of it is paid"


def test_an_answer_given_twice_in_one_remittance_and_undone_once(w):
    """A plan printed its payment twice on one day and reversed one of the two: the other stands."""
    deductible(w)
    commercial(w, 1, "2026-04-05", 45, 10, 25)
    commercial(w, 2, "2026-04-05", 45, 10, 25)
    second_835(w, 3, "2026-04-05", back([(S, "11402", 300, 45, [("OA", "23", 220), ("PR", "2", 10), ("CO", "45", 25)])]), status="22", payer=SEC)
    w.run(TODAY)
    alone(w)


def test_a_lower_new_price_is_its_newest_word(w):
    deductible(w)
    commercial(w, 1, "2026-04-05", 45, 10, 25)
    commercial(w, 2, "2026-05-01", 30, 10, 40)
    takes(w, 4500, payer=SEC)
    w.run(TODAY)
    alone(w)


def test_a_share_the_first_insurer_no_longer_leaves(w):
    """Medicare took its payment back and refused the service: the supplement owed nothing of it."""
    medicare(w, "2026-03-20", [excision()], k=1)
    second_835(w, 1, "2026-04-05", [(S, "11402", 30, 30, [])], payer=SUP)
    medicare(w, "2026-04-20", back([excision()[:5]]), k=2, status="22")
    medicare(w, "2026-04-20", [(S, "11402", 300, 0, [("CO", "97", 300)])], k=3)
    takes(w, 3000)
    w.run(TODAY)
    alone(w)


def test_two_lesions_are_two_shares(w):
    """Medicare paid two excisions on two claims; the supplement paid both shares and took one back."""
    two_excisions(w)
    w.run(TODAY)
    assert [x[:2] for x in named(w, "listed")] == [("11402", 12.0)] and named(w) == []
    alone(w, ("11402", 12.0))


@pytest.mark.parametrize("how", [dict(second_paid=False), dict(kept_back=0)], ids=["Medicare paid one", "both shares paid"])
def test_nothing_of_a_second_lesion_is_open(w, how):
    two_excisions(w, **how)
    w.run(TODAY)
    alone(w)


def test_a_g2211_alone_is_never_chased(w):
    medicare(w, "2026-03-20", [(S, "G2211", 30, 12, [("CO", "45", 15), ("PR", "2", 3)], {"allowed_cents": 1500})], k=1)
    second_835(w, 1, "2026-04-05", [(S, "G2211", 3, 3, [])], payer=SUP)
    takes(w, 300)
    w.run(TODAY)
    alone(w)


def test_a_copys_refusal_since_settles_nothing(w):
    paid_then_taken(w, 4200)
    second_835(w, 2, "2026-06-01", [(S, c, n, 0, [("OA", "18", n)]) for c, n in (("11402", 30), ("17000", 12))], payer=SUP)
    w.run(TODAY)
    alone(w, ("11402", 42.0))


def reversed_by_line(w):
    medicare(w, "2026-03-20", DAY, k=1)
    supplement(w, 1, "2026-04-05")
    second_835(w, 2, "2026-05-01", back([(S, "11402", 30, 30, []), (S, "17000", 12, 12, [])]), status="22", payer=SUP)


def test_a_copys_refusal_of_the_whole_claim_settles_nothing(w):
    """It names no service, and says only that the claim was answered before."""
    paid_then_taken(w, 4200)
    whole_claim(w, 2, "2026-06-01", 0, "OA", "18")
    w.run(TODAY)
    alone(w, ("11402", 42.0))


def test_a_reversal_with_nothing_in_its_place(w):
    """Medicare's own payment stands, so the other rule reads the service as paid: the supplement's share is what is open."""
    reversed_by_line(w)
    w.run(TODAY)
    assert [x[:2] for x in named(w, "listed")] == [("11402", 42.0)] and named(w) == []
    alone(w, ("11402", 42.0))


def test_an_entry_that_recovers_a_reversals_balance_takes_nothing_more(w):
    """The reversal gave up $42.00; a later check recovers that balance under the claim's name. Then the supplement pays the excision again."""
    reversed_by_line(w)
    takes(w, 4200, on="2026-05-20")
    w.run(TODAY)
    alone(w, ("11402", 42.0))
    second_835(w, 3, "2026-05-25", [(S, "11402", 30, 30, [])], payer=SUP)
    assert [x[:2] for x in named(w)] == [("17000", 12.0)], "the wart alone is still open"


def test_a_reversal_and_a_new_answer(w):
    reversed_by_line(w)
    supplement(w, 3, "2026-05-01")
    w.run(TODAY)
    alone(w)


def test_two_names_of_one_payer_id_are_read_once(w):
    """The insurer's check prints another name under the same payer id."""
    paid_then_taken(w, 1200)
    w.conn.execute("UPDATE claims SET payer_id = '77001' WHERE payer_name = ?", (SUP,))
    w.conn.execute("UPDATE transactions SET payer_id = '77001' WHERE payer_name = ?", (SUP,))
    w.conn.commit()
    w.run(TODAY)
    alone(w, ("17000", 12.0))


def test_a_share_beside_the_first_insurers_own_takeback_is_one_line(w):
    """Medicare takes its payment back and answers no more, and the supplement follows with its share: the service is open once, as Medicare's money."""
    medicare(w, "2026-03-20", DAY, k=1)
    supplement(w, 1, "2026-04-05")
    medicare(w, "2026-05-01", back(DAY), status="22", k=3)
    takes(w, 4200, on="2026-05-10")
    w.run(TODAY)
    without_items(w)
    assert named(w) == []
    assert ("11402", "taken_back_in_window") in {(r["key"].split("|")[2], r["category"]) for r in sc.audit_lists(w.conn, "gap", limit=10_000)}


def test_what_it_had_paid_above_a_share_is_not_asked_back(w):
    """It paid $35.00 on the excision's $30.00 and $5.00 on the wart's $12.00, and took it all back: $35.00 is what it owes by its own word, $5.00 of its money was too much."""
    medicare(w, "2026-03-20", DAY, k=1)
    second_835(w, 1, "2026-04-05", [(S, "11402", 300, 35, [("OA", "23", 265)]), (S, "17000", 120, 5, [("OA", "23", 115)])], payer=SUP)
    takes(w, 4000)
    w.run(TODAY)
    alone(w, ("11402", 35.0))


@pytest.mark.parametrize("cents, line", [(4200, [("17000", 12.0)]), (3000, [])], ids=["both shares", "the excision's alone"])
def test_a_share_medicare_left_anew_is_the_second_insurers_row(w, cents, line):
    """Medicare answered the excision again after the takeback, and the supplement has not seen that answer: the check names that share as one nobody has answered,
    once. What the supplement took of the wart's is a line of its own."""
    paid_then_taken(w, cents)
    medicare(w, "2026-05-10", back([excision()]), status="22", k=3)
    medicare(w, "2026-05-10", [excision()], k=4)
    in_the_books_as_they_are(w)
    assert [x[:2] for x in named(w)] == line
    gaps = [(r["key"].split("|")[2], r["category"], r["cents"] / 100) for r in sc.audit_lists(w.conn, "gap", limit=10_000)]
    assert ("11402", "secondary_not_billed", 30.0) in gaps and len(gaps) == 1 + len(line), gaps


def in_the_books_as_they_are(w):
    w.load(in_ema(), ar_rows=an_ar())
    w.run(TODAY)
    without_items(w)


@pytest.mark.parametrize("line, number, on, named_", [
    ("10000002", "MCR1", "2026-04-20", True), ("10000001", "MCR1", "2026-04-20", False), (None, "MCR2", "2026-04-20", True), (None, None, "2026-04-20", False),
    ("10000001", "MCR1", "2026-03-10", True)], ids=["another line of the claim", "the same line", "another claim", "nothing says", "the same line, before it was paid"])
def test_a_refusal_of_another_lesion_leaves_the_share(w, line, number, on, named_):
    """Medicare paid one excision and left its share, then refused an excision of that day for a reason of its own. It is that one answered again, and leaves no share,
    unless the practice's line number or Medicare's claim number says that it is another."""
    numbered(w, medicare(w, "2026-03-20", [(*excision()[:5], {**excision()[5], "line_control_number": "10000001"})], k=1), "MCR1")
    second_835(w, 1, "2026-04-05", [(S, "11402", 30, 30, [])], payer=SUP)
    refusal = medicare(w, on, [(S, "11402", 300, 0, [("CO", "50", 300)], {"line_control_number": line})], k=4)
    if number:
        numbered(w, refusal, number)
    takes(w, 3000)
    w.run(TODAY)
    without_items(w)
    assert [x[:2] for x in named(w)] == ([("11402", 30.0)] if named_ else [])


def test_a_medicaid_plans_takeback_is_not_named(w):
    """It owes no more than its own price, and its member is never billed."""
    medicare(w, "2026-03-20", [excision(), wart()], k=1)
    second_835(w, 1, "2026-04-05", [(S, "11402", 30, 30, []), (S, "17000", 12, 12, [])], payer="KENTUCKY MEDICAID")
    takes(w, 4200, payer="KENTUCKY MEDICAID")
    w.run(TODAY)
    alone(w)
