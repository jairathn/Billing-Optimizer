"""
A reversal undoes an answer given before it, never the new one printed beside it.

The read of 1 Jan 2027: an insurer took a late-filing refusal back (claim status 22, CO-29 with a minus) and printed its new answer on the same
remittance: processed as second insurer, nothing left to pay. The refusal itself never reached us. The new answer was the only other one of that day,
so the page took it for the answer undone and told the biller to work an older refusal. The same held for 800 reversals of three years, and for 150
more whose new answer repeats the old one cent for cent: the reversal was tied to the new one, and the old one went on standing.

Invented data only.
"""
from __future__ import annotations

import pytest

from remitwatch import results, states
from tests import ema_fixtures as F


def rec(key, date, status, paid, adj, *, received="2026-03-05", number="P1", charge=15000, code="99213", payer="BLUE CROSS TEST", pcn=None, cfi="12"):
    return {"line_key": key, "claim_key": key, "pcn": pcn or F.claim_id(1), "status": status, "payer": payer, "date": date, "code": code,
            "charge": charge if status != "22" else -charge, "paid": paid, "adj": adj, "pccn": number, "received": received, "cfi": cfi}


def undo(key, date, x, **kw):
    """The reversal of answer `x`: its charge, payment and reasons with a minus."""
    more = {"received": x["received"], "number": x["pccn"], "charge": x["charge"], **kw}
    return rec(key, date, "22", -x["paid"], [(g, r, -a) for g, r, a in x["adj"]], **more)


@pytest.fixture(params=["states", "results"])
def pairs(request):
    def run(*recs):
        recs = list(recs)
        if request.param == "states":
            states._pair_reversals(recs)
        else:
            results._pair_group({x["line_key"]: x for x in recs})
        return {x["line_key"]: x["reverses"] for x in recs if x["status"] == "22"}
    return run


LATE = rec("gone", "2026-04-20", "2", 0, [("CO", "29", 15000)])
SECOND = [("CO", "45", 7000), ("OA", "23", 8000)]


@pytest.mark.parametrize("old, new", [
    (LATE, rec("new", "2026-05-20", "2", 0, SECOND)),
    (rec("gone", "2026-04-20", "1", 5000, [("PR", "3", 2000), ("CO", "45", 8000)]), rec("new", "2026-05-20", "1", 6000, [("PR", "3", 1000), ("CO", "45", 8000)])),
    (rec("gone", "2026-04-20", "1", 5000, [("PR", "3", 2000), ("CO", "45", 8000)]), rec("new", "2026-05-20", "1", 0, [("CO", "97", 15000)])),
    (rec("gone", "2026-04-20", "1", 0, [("CO", "97", 15000)]), rec("new", "2026-05-20", "1", 6000, [("PR", "3", 1000), ("CO", "45", 8000)])),
    (rec("gone", "2026-04-20", "2", 5000, [("OA", "23", 10000)]), rec("new", "2026-05-20", "2", 5000, [("PI", "94", -100), ("OA", "23", 10100)])),
], ids=["a refusal", "another payment", "a payment now refused", "a refusal now paid", "the same payment for other reasons"])
def test_the_new_answer_beside_a_reversal_is_not_the_one_it_undoes(pairs, old, new):
    """The answer undone is not on file: the reversal stays without one, and the new answer stands."""
    assert pairs(new, undo("back", "2026-05-20", old)) == {"back": None}
    assert new["reversed_by"] is None


@pytest.mark.parametrize("paid, adj", [(5000, [("PR", "3", 2000), ("CO", "45", 8000)]), (0, [("CO", "97", 15000)])], ids=["paid", "refused"])
def test_an_answer_undone_on_its_own_day_is_still_found(pairs, paid, adj):
    """Nothing but the day's own answer says what the reversal takes back."""
    same = rec("same", "2026-05-20", "1", paid, adj)
    other = rec("other", "2026-05-20", "1", 4000, [("PR", "1", 3000), ("CO", "45", 8000)], received="2026-05-02")
    assert pairs(same, other, undo("back", "2026-05-20", same, received="2026-05-02")) == {"back": "same"}


@pytest.mark.parametrize("received", ["2026-03-05", "2026-05-02"], ids=["the first claim's day", "the new request's day"])
@pytest.mark.parametrize("number", ["P1", "P2"], ids=["one number", "a number of its own"])
def test_a_new_answer_that_repeats_the_old_one_stands(pairs, received, number):
    """The insurer ran the claim again and said the same: the old answer is undone, and the new one is its last word, whichever received day the
    reversal prints."""
    for paid, adj in ((5000, [("PR", "3", 2000), ("CO", "45", 8000)]), (0, [("CO", "45", 15000)])):
        old = rec("old", "2026-04-20", "2", paid, adj)
        new = rec("new", "2026-05-20", "2", paid, adj, received="2026-05-02", number=number)
        assert pairs(new, old, undo("back", "2026-05-20", old, received=received)) == {"back": "old"}
        assert new["reversed_by"] is None


def test_each_of_two_reversals_of_one_day_finds_its_own_answer(pairs):
    one = rec("one", "2026-04-20", "1", 5000, [("PR", "3", 2000), ("CO", "45", 8000)])
    two = rec("two", "2026-04-28", "1", 0, [("OA", "18", 15000)], received="2026-04-22", number="P2")
    new = rec("new", "2026-05-20", "1", 0, [("OA", "18", 15000)], received="2026-04-22", number="P3")
    got = pairs(one, two, new, undo("a", "2026-05-20", one), undo("b", "2026-05-20", two))
    assert got == {"a": "one", "b": "two"} and new["reversed_by"] is None


def test_an_answer_under_another_number_and_for_another_reason_is_not_undone(pairs):
    """The older refusal was of another copy of the claim: a reversal that gives another reason and number back says nothing of it."""
    copy = rec("copy", "2026-04-25", "2", 0, [("OA", "18", 15000)], number="P7")
    new = rec("new", "2026-05-20", "2", 0, SECOND)
    assert pairs(copy, new, undo("back", "2026-05-20", LATE)) == {"back": None}
    assert copy["reversed_by"] is None


@pytest.mark.parametrize("number", ["P1", None], ids=["its own number", "no number"])
def test_an_older_answer_of_the_claim_is_undone_whatever_reason_is_printed(pairs, number):
    """The same claim number: the insurer has run that claim again since, so its older answer no longer stands."""
    older = rec("older", "2026-04-20", "1", 0, [("CO", "252", 15000)], number=number)
    new = rec("new", "2026-05-20", "1", 0, [("CO", "97", 15000)])
    back = rec("back", "2026-05-20", "22", 0, [("CO", "226", -15000)])
    assert pairs(older, new, back) == {"back": "older"} and new["reversed_by"] is None


@pytest.mark.parametrize("other_pays, left", [(5000, None), (4000, None)], ids=["the like amount", "another amount"])
@pytest.mark.parametrize("day", ["2026-04-20", "2026-05-20"], ids=["before it", "on its day"])
def test_a_claim_taken_back_twice_undoes_no_payment_of_another_number(pairs, day, other_pays, left):
    """A supplement took the same claim back a second time (what it had paid again in between never reached us). Its payment of the corrected claim, under
    another number, for the like amount, was read as the one taken back, and a paid lesion as unpaid (2 Jan 2027)."""
    adj = [("OA", "23", 15000 - 5000)]
    first = rec("first", "2026-02-20", "2", 5000, adj, received="2026-02-05")
    corrected = rec("corrected", day, "2", other_pays, [("OA", "23", 15000 - other_pays)], received="2026-03-25", number="P2")
    backs = [undo("back 1", "2026-03-20", first, received="2026-05-01"), undo("back 2", "2026-05-20", first, received="2026-05-01")]
    assert pairs(first, corrected, *backs) == {"back 1": "first", "back 2": left}
    assert corrected["reversed_by"] is None


def test_a_payment_that_names_no_claim_number_can_be_the_one_taken_back(pairs):
    """Nothing says that it was another claim's."""
    adj = [("OA", "23", 10000)]
    first = rec("first", "2026-02-20", "2", 5000, adj, received="2026-02-05")
    nameless = rec("nameless", "2026-04-20", "2", 5000, adj, received="2026-03-25", number=None)
    backs = [undo("back 1", "2026-03-20", first, received="2026-05-01"), undo("back 2", "2026-05-20", first, received="2026-05-01")]
    assert pairs(first, nameless, *backs) == {"back 1": "first", "back 2": "nameless"}


def test_an_older_answer_is_undone_under_the_new_ones_number(pairs):
    """The insurer ran the claim again under a new number, and prints the reversal of the old payment under that number beside its new answer."""
    old = rec("old", "2026-04-20", "1", 5000, [("PR", "3", 2000), ("CO", "45", 8000)])
    new = rec("new", "2026-05-20", "1", 0, [("CO", "97", 15000)], number="P2")
    assert pairs(old, new, undo("back", "2026-05-20", old, number="P2")) == {"back": "old"}


def test_the_payment_in_between_is_the_one_taken_back_the_second_time(pairs):
    """Where it is on file, under either number."""
    adj = [("OA", "23", 10000)]
    first = rec("first", "2026-02-20", "2", 5000, adj, received="2026-02-05")
    for number in ("P1", "P3"):
        again = rec("again", "2026-04-20", "2", 5000, adj, received="2026-02-05", number=number)
        corrected = rec("corrected", "2026-04-25", "2", 5000, adj, received="2026-03-25", number="P2")
        for x in (first, again, corrected):
            x.update(reversed_by=None, reverses=None)
        backs = [undo("back 1", "2026-03-20", first, received="2026-05-01"), undo("back 2", "2026-05-20", first, received="2026-05-01", number=number)]
        assert pairs(first, again, corrected, *backs) == {"back 1": "first", "back 2": "again"}, number


def test_a_reversal_that_gives_no_reasons_goes_by_its_payment(pairs):
    paid = rec("paid", "2026-05-20", "1", 5000, [("CO", "45", 10000)])
    back = rec("back", "2026-05-20", "22", -5000, [])
    assert pairs(paid, back) == {"back": "paid"}
    other = rec("other", "2026-05-20", "1", 6000, [("CO", "45", 9000)])
    assert pairs(other, rec("back", "2026-05-20", "22", -5000, [])) == {"back": None}
