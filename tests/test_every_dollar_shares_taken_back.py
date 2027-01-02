"""
The patient's share, paid by the second insurer and taken back: the every-dollar pass names it (remitwatch/every_dollar.py, part "share_taken").

Until 2 Jan 2027 such a share read as "closed in EMA", so nothing named a share whose insurer had taken its payment back and never answered again.
The pass reads the raw rows by itself, never detection's ledger: where detection misses one, this names it. An insurer that answered again says what
it owes now, by service, for the whole claim at once, or on the check that took the money.

Every row is invented. Each story runs on the file store and on the compact one.
"""
from __future__ import annotations

import pytest

from tests.test_every_dollar import C1, MEDICARE, SECOND, claim, ema, item, ln, look, remit, store  # noqa: F401  (the fixture)

ADMIN = "TESTGAP ADMINISTRATORS MEDICARE SUPPLEMENT"           # the same insurer by the name its administrator prints
DAY = (("11402", 30000, 15000, 3000), ("17000", 12000, 6000, 1200), ("11102", 15000, 7500, 1500))


def medicare(store, *codes, on="2026-02-01"):  # noqa: F811
    """Medicare allowed half of each charge and left a fifth of that."""
    remit(store, claim(C1, *[ln(c, ch, al - sh, [("CO", "45", ch - al), ("PR", "2", sh)]) for c, ch, al, sh in DAY if c in codes]), on=on, payer=MEDICARE)


def paid(*codes, back=False):
    """The supplement's lines: each share paid, or that answer turned round."""
    n = -1 if back else 1
    return [ln(c, n * ch, n * sh, [("OA", "23", n * (ch - sh))]) for c, ch, _al, sh in DAY if c in codes]


def supplement(store, *lines, on="2026-02-20", st="2", payer=SECOND, plb=(), **kw):  # noqa: F811
    remit(store, claim(C1, *lines, st=st, **kw), on=on, payer=payer, plb=list(plb))


def takes(store, *entries, on="2026-04-20", payer=SECOND):  # noqa: F811
    """A later check of the insurer's: entries that name the claim, and no claim of ours."""
    remit(store, on=on, payer=payer, plb=list(entries))


def named(store):  # noqa: F811
    return sorted((g["part"], g["reason"], g["code"], g["cents"]) for g in look(store)["gap_lines"])


BOTH = ("11402", "17000")
WHOLE = [("share_taken", "PLB", "11402", 3000), ("share_taken", "PLB", "17000", 1200)]


@pytest.fixture
def day(store):  # noqa: F811
    medicare(store, *BOTH)
    supplement(store, *paid(*BOTH))
    assert named(store) == []
    return store


# ================================================================== taken back, and nothing since
def test_by_a_reversal(day):
    supplement(day, *paid(*BOTH, back=True), on="2026-04-20", st="22")
    assert named(day) == [("share_taken", "reversal", "11402", 3000), ("share_taken", "reversal", "17000", 1200)]


def test_by_one_entry_for_the_claim(day):
    takes(day, ("WO", C1, 4200))
    assert named(day) == WHOLE


@pytest.mark.parametrize("entries, want", [
    ([("WO", C1, 3000)], [("11402", 3000)]), ([("WO", C1, 1200)], [("17000", 1200)]),
    ([("WO", C1, 2700)], [("11402", 2700)]),                                                # no service's amount: the largest first
    ([("WO", C1, 1000), ("WO", C1, 2000)], [("11402", 3000)]),                              # pieces of one check
    ([("WO", C1, 4200), ("WO", C1, -3000)], [("17000", 1200)])], ids=["one service", "the other", "a part", "two pieces", "a part came back"])
def test_the_amount_says_which(day, entries, want):
    takes(day, *entries)
    assert named(day) == [("share_taken", "PLB", c, n) for c, n in want]


def test_some_of_the_payments_add_up_to_it(store):  # noqa: F811
    """$27.00 is the wart's and the biopsy's payment together, not a part of the excision's (one of a whole visit for five services was read off the largest)."""
    medicare(store, *BOTH, "11102")
    supplement(store, *paid(*BOTH, "11102"))
    takes(store, ("WO", C1, 2700))
    assert named(store) == [("share_taken", "PLB", "11102", 1500), ("share_taken", "PLB", "17000", 1200)]


def test_each_take_has_its_own_day(day):
    """An insurer's own year to ask runs from the day it took each payment."""
    takes(day, ("WO", C1, 1200), on="2026-03-20")
    takes(day, ("WO", C1, 3000), on="2026-05-20")
    got = {g["code"]: g["last_day"] for g in look(day)["gap_lines"]}
    assert set(got) == {"11402", "17000"} and got["17000"] < got["11402"], got


def test_a_copy_it_refuses_since_says_nothing_of_the_share(day):
    takes(day, ("WO", C1, 4200))
    supplement(day, *[ln(c, ch, 0, [("OA", "18", ch)]) for c, ch, _al, _sh in DAY if c in BOTH], on="2026-05-10")
    assert named(day) == WHOLE


# ================================================================== answered again: its newest answer says what it owes
def by_line(s):
    supplement(s, *paid(*BOTH), on="2026-05-01")


def for_the_whole_claim(s):
    """A supplement often answers again with no service named: one amount for the claim."""
    supplement(s, on="2026-04-20", charge=42000, paid=4200, cadj=[("OA", "23", 37800)], svc="2026-01-05")


def with_nothing(s):
    supplement(s, *[ln(c, ch, 0, [("OA", "23", ch)]) for c, ch, _al, _sh in DAY if c in BOTH], on="2026-05-01")


def with_nothing_for_the_whole_claim(s):
    supplement(s, on="2026-05-01", charge=42000, paid=0, cadj=[("OA", "23", 42000)], svc="2026-01-05")


def given_back(s):
    takes(s, ("WO", C1, -4200), on="2026-05-01")


@pytest.mark.parametrize("since", [by_line, for_the_whole_claim, with_nothing, with_nothing_for_the_whole_claim, given_back], ids=lambda f: f.__name__)
def test_an_insurer_that_answered_again_took_nothing(day, since):
    takes(day, ("WO", C1, 4200))
    since(day)
    assert named(day) == []


def test_the_first_plans_new_answer_is_not_the_second_plans(store):  # noqa: F811
    """A patient with two plans of one insurer: the second one took its payment back, and then the first one answered anew."""
    one = "BLUE CROSS TEST"
    first = lambda n=1: ln("11402", n * 30000, n * 12000, [("CO", "45", n * 15000), ("PR", "2", n * 3000)])      # noqa: E731
    remit(store, claim(C1, first()), on="2026-02-01", payer=one)
    supplement(store, *paid("11402"), payer=one)
    supplement(store, *paid("11402", back=True), on="2026-04-20", st="22", payer=one)
    want = [("share_taken", "reversal", "11402", 3000)]
    assert named(store) == want
    remit(store, claim(C1, first(-1), st="22"), claim(C1, first()), on="2026-05-10", payer=one)
    assert named(store) == want


def test_a_payment_for_the_whole_claim_is_for_the_share_not_held_yet(store):  # noqa: F811
    """It paid the excision by line and the wart with no service named. What it takes back is the wart's."""
    medicare(store, *BOTH)
    supplement(store, *paid("11402"))
    supplement(store, on="2026-03-01", charge=12000, paid=1200, cadj=[("OA", "23", 10800)], svc="2026-01-05")
    takes(store, ("WO", C1, 1200))
    assert named(store) == [("share_taken", "PLB", "17000", 1200)]


def test_two_checks_that_each_hold_back_the_others_payment(store):  # noqa: F811
    medicare(store, *BOTH)
    supplement(store, *paid(*BOTH), plb=[("WO", C1, 1200)])
    supplement(store, *paid(*BOTH), plb=[("WO", C1, 3000)])
    assert named(store) == []


def test_a_check_that_keeps_all_it_says_it_pays(store):  # noqa: F811
    medicare(store, *BOTH)
    supplement(store, *paid(*BOTH), plb=[("WO", C1, 4200)])
    assert named(store) == WHOLE


def test_a_share_the_first_insurer_lowered(store):  # noqa: F811
    """Medicare halved the excision. The supplement answers again with half the share and keeps that half back: its first payment stays."""
    medicare(store, "11402")
    supplement(store, *paid("11402"))
    remit(store, claim(C1, ln("11402", -30000, -12000, [("CO", "45", -15000), ("PR", "2", -3000)]), st="22"),
          claim(C1, ln("11402", 30000, 6000, [("CO", "45", 15000), ("CO", "59", 7500), ("PR", "2", 1500)])), on="2026-03-20", payer=MEDICARE)
    supplement(store, ln("11402", 30000, 1500, [("OA", "23", 28500)]), on="2026-04-20", plb=[("WO", C1, 1500)])
    assert [g[0] for g in named(store)] == ["lowered"]          # (Medicare's own cut is named; the share is paid)


# ================================================================== what EMA's books say, and whose item it is
@pytest.mark.parametrize("paper, balance, open_", [(3000, 0, 0), (2000, 0, 0), (0, 3000, 3000)], ids=["all of it", "most of it, and the line is closed", "nothing"])
def test_a_payment_no_remittance_shows_paid_it(store, paper, balance, open_):  # noqa: F811
    """EMA holds Medicare's $120.00 of the excision, and what came on a check none of our remittances carries."""
    medicare(store, "11402")
    supplement(store, *paid("11402"))
    takes(store, ("WO", C1, 3000))
    ema(store, 1, "11402", charges=30000, ins_paid=12000 + paper, balance=balance, second=SECOND)
    store.conn.execute("UPDATE ema_lines SET ins_paid_no835 = ?", (paper,))
    assert [g[3] for g in named(store) if g[0] == "share_taken"] == ([open_] if open_ else [])


@pytest.mark.parametrize("why, paper, balance, open_", [
    ("18", 2800, 0, 0), ("18", 0, 0, 3000), ("18", 2800, 200, 200), ("16", 2800, 0, 200)],
    ids=["a copy, and EMA shows its payment", "a copy, and nobody paid", "the line is open", "no copy"])
def test_a_copys_refusal_beside_a_payment_only_ema_shows(store, why, paper, balance, open_):  # noqa: F811
    """The supplement paid $28.00 of the $30.00 on a check none of our remittances carries, and refused the claim it got twice. EMA closed the line."""
    medicare(store, "11402")
    supplement(store, ln("11402", 30000, 0, [("OA", why, 30000)]), on="2026-03-20")
    ema(store, 1, "11402", charges=30000, ins_paid=12000 + paper, balance=balance, second=SECOND)
    store.conn.execute("UPDATE ema_lines SET ins_paid_no835 = ?", (paper,))
    assert named(store) == ([("share_refused", f"OA-{why}", "11402", open_)] if open_ else [])


@pytest.mark.parametrize("signal", ["DENIED_OTHER", "SECONDARY_NOT_BILLED"])
def test_the_insurers_refusal_or_the_unbilled_share_holds_it(day, signal):
    """An item that asks that insurer for the share asks for the same money, whatever it is called."""
    takes(day, ("WO", C1, 3000))
    item(day, C1, "11402", signal=signal, group="Medicare Supplement carriers")
    assert named(day) == []


# ================================================================== one supplement by two names
@pytest.mark.parametrize("known", [True, False], ids=["a name that had answered", "a name seen once"])
def test_the_other_name_takes_it_back(day, known):
    """A name that gave no other answer on the bill is not taken for the same insurer: the takeback is named as one whose payment is not on file."""
    if known:
        supplement(day, *[ln(c, ch, 0, [("OA", "18", ch)]) for c, ch, _al, _sh in DAY if c in BOTH], on="2026-03-20", payer=ADMIN)
    supplement(day, *paid(*BOTH, back=True), on="2026-04-20", st="22", payer=ADMIN)
    part, why = ("share_taken", "reversal") if known else ("taken_unfiled", "its payment is not on file")
    assert named(day) == [(part, why, "11402", 3000), (part, why, "17000", 1200)]


def test_the_other_name_takes_it_back_and_pays_again(day):
    supplement(day, *paid(*BOTH, back=True), on="2026-04-20", st="22", payer=ADMIN)
    supplement(day, *paid(*BOTH), on="2026-04-20", payer=ADMIN)
    assert named(day) == []


def test_the_other_name_takes_it_back_by_an_entry(day):
    """Its check names our claim: an insurer that had answered the claim under the other name only."""
    supplement(day, *[ln(c, ch, 0, [("OA", "18", ch)]) for c, ch, _al, _sh in DAY if c in BOTH], on="2026-03-20", payer=ADMIN)
    takes(day, ("WO", C1, 4200), payer=ADMIN)
    assert named(day) == WHOLE


def test_two_names_of_one_group_where_one_is_the_first_insurer(store):  # noqa: F811
    """Two plan administrators, one behind the other: two insurers. What the first one takes back is no share."""
    one, two = "TESTCARE BENEFIT ADMINISTRATORS TPA", "OTHER BENEFIT ADMINISTRATORS TPA"
    remit(store, claim(C1, ln("11402", 30000, 12000, [("CO", "45", 15000), ("PR", "2", 3000)])), on="2026-02-01", payer=one)
    supplement(store, *paid("11402"), payer=two)
    takes(store, ("WO", C1, 12000), payer=one)
    got = named(store)
    assert [g[0] for g in got] == ["taken_back"] and got[0][3] == 12000, got


def test_a_first_insurer_that_refused_a_copy_as_a_later_one_stays_the_first(store):  # noqa: F811
    """Its refusal of the claim sent twice comes under the place of a second payer. What it takes back later is its own payment, no share."""
    one, two = "TESTCARE BENEFIT ADMINISTRATORS TPA", "OTHER BENEFIT ADMINISTRATORS TPA"
    remit(store, claim(C1, ln("11402", 30000, 12000, [("CO", "45", 15000), ("PR", "2", 3000)])), on="2026-02-01", payer=one)
    supplement(store, ln("11402", 30000, 0, [("OA", "18", 30000)]), on="2026-02-10", payer=one)
    supplement(store, *paid("11402"), payer=two)
    takes(store, ("WO", C1, 3000), payer=one)
    assert [(g[0], g[3]) for g in named(store)] == [("taken_back", 3000)], named(store)
