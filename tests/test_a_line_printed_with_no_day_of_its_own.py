"""
An answer whose line gives no day, only a period (the read of every new row, 1 Jan 2027).

A plan had paid its part of a visit. Five weeks later it refused a copy of the claim, and printed that one line with a period that began a month before the visit in place of
its day. The two answers read as two visits, and the row asked for the whole $150 again. The line is of the day the bill's other answer gives for the same code, where that
day lies in the period; a line nothing else dates stays as it came.

Every row is invented. Each story runs on the server's file store, the compact in-memory store, and that store's image opened again.
"""
from __future__ import annotations

import datetime as dt

import pytest

from remitwatch import ema_ledger as EL
from remitwatch import store as ST
from tests import ema_fixtures as F
from tests.test_detect_second_payer_more import MED835, P, S, SEC, SVC, _env, ema_claim, first_payer, late, w  # noqa: F401
from tests.test_ema_wiring import pay
from tests.test_second_payer_read_by_hand import second_835

D = dt.date
TODAY = "2026-07-10"


def no_day(w, tk, first="2026-02-01", last=S):
    """The remittance's line as the payer printed it: a period, and no day."""
    w.conn.execute("UPDATE lines SET service_date = NULL, service_period_start = ?, service_period_end = ? WHERE transaction_key = ?", (first, last, tk))
    w.conn.execute("UPDATE claims SET statement_from = ?, statement_to = ? WHERE transaction_key = ?", (first, last, tk))
    w.conn.commit()


def world(w, *, period=("2026-02-01", S), paid=18):
    """Medicare paid $72 of a $150 visit and left $18; the second plan paid it, then refused a copy with a period for its day."""
    first_payer(w, 8, payer=MED835, paid_on="2026-04-01", lines=[(S, "99213", 150, 72, [("CO", "45", 60), ("PR", "2", 18)], {"allowed_cents": 9000})])
    second_835(w, 1, "2026-04-20", [(S, "99213", 150, paid, [("CO", "45", 60), ("PR", "2", 72)], {"allowed_cents": 9000})], payer=SEC, status="1")
    no_day(w, second_835(w, 2, "2026-05-26", [(S, "99213", 150, 0, [("OA", "18", 150)])], payer=SEC, status="1"), *period)
    theirs = pay(F.link_no(8), F.check_no(701), paid, cpt="99213", svc=SVC, posted=D(2026, 4, 22), payer=SEC, patient=2, secondary=SEC, primary=P["medicare"])
    w.load(ema_claim(8, second=SEC, paid=72, co45=60, posted=D(2026, 4, 3), primary=P["medicare"], payer=P["medicare"]) + [theirs, late(D(2026, 7, 8))])
    w.run(TODAY)


def open_rows(w):
    return [(f["signal"], f["carc"], f["shortfall_cents"]) for f in w.items("COALESCE(stale, 0) = 0 AND work_state = 'work_now' AND category <> 'info'")]


def days(w):
    return [r[0] for r in w.conn.execute("SELECT service_date FROM lines WHERE charge_cents = 15000 ORDER BY paid_cents DESC, line_key")]


def test_a_copy_of_a_visit_the_plan_had_paid_is_no_visit_of_its_own(w):
    world(w)
    assert days(w) == [S, S, S] and open_rows(w) == [], (days(w), open_rows(w))


@pytest.mark.parametrize("period", [("2026-02-01", "2026-02-20"), ("2026-03-03", "2026-03-20")], ids=["before the visit", "after it"])
def test_a_period_the_visit_does_not_lie_in_dates_nothing(w, period):
    world(w, period=period)
    assert days(w).count(None) == 1, days(w)


def test_a_line_nothing_else_dates_stays_as_it_came(w):
    no_day(w, first_payer(w, 9, payer=MED835, paid_on="2026-04-01", lines=[(S, "99213", 150, 0, [("CO", "16", 150)])]))
    assert ST.own_days(w.conn) == 0 and days(w) == [None]


@pytest.mark.parametrize("last", [S, None], ids=["from and to", "from alone"])
def test_a_period_of_one_day_is_that_day(w, last):
    """A group of supplements prints every visit so (2 Jan 2027). Detection read it, and the item's state and page did not."""
    tk = second_835(w, 1, "2026-04-20", [(S, "99213", 150, 18, [("OA", "23", 132)])], payer=SEC)
    no_day(w, tk, S, last)
    w.conn.execute("UPDATE claims SET statement_from = NULL, statement_to = NULL WHERE transaction_key = ?", (tk,))
    assert days(w) == [None]
    assert ST.own_days(w.conn) == 1 and days(w) == [S]
    assert ST.own_days(w.conn) == 0


def test_two_visits_in_the_period_leave_the_line_alone(w):
    """A bill with the same code on two days: which of them the line is nobody can say."""
    for day, n in ((S, 1), ("2026-03-09", 2)):
        second_835(w, n, "2026-04-20", [(day, "99213", 150, 18, [("CO", "45", 132)])], payer=SEC)
    no_day(w, second_835(w, 3, "2026-05-26", [(S, "99213", 150, 0, [("OA", "18", 150)])], payer=SEC), "2026-03-01", "2026-03-31")
    assert ST.own_days(w.conn) == 0 and days(w).count(None) == 1, days(w)


def test_another_code_or_another_bill_dates_nothing(w):
    second_835(w, 1, "2026-04-20", [(S, "99214", 200, 18, [("CO", "45", 182)])], payer=SEC)
    first_payer(w, 9, payer=MED835, paid_on="2026-04-01", lines=[(S, "99213", 150, 72, [("CO", "45", 78)])])
    no_day(w, second_835(w, 3, "2026-05-26", [(S, "99213", 150, 0, [("OA", "18", 150)])], payer=SEC))
    assert ST.own_days(w.conn) == 0 and days(w).count(None) == 1, days(w)


def test_the_code_as_it_was_billed_counts(w):
    """A payer that answers under another code names the one that was billed beside it."""
    tk = second_835(w, 1, "2026-04-20", [(S, "99213", 150, 18, [("CO", "45", 132)])], payer=SEC)
    w.conn.execute("UPDATE lines SET original_procedure_code = procedure_code, procedure_code = '99212' WHERE transaction_key = ?", (tk,))
    no_day(w, second_835(w, 3, "2026-05-26", [(S, "99213", 150, 0, [("OA", "18", 150)])], payer=SEC))
    assert ST.own_days(w.conn) == 1 and days(w) == [S, S], days(w)
    assert ST.own_days(w.conn) == 0


def only_the_supplement(w, *more):
    """Medicare's remittance never came. The supplement's prints the visit as a period of one day and gives the claim no day at all, and EMA posted it."""
    tk = second_835(w, 1, "2026-04-20", [(S, "99213", 150, 18, [("OA", "23", 132)])], payer=SEC)
    no_day(w, tk, S, S)
    w.conn.execute("UPDATE claims SET statement_from = NULL, statement_to = NULL WHERE transaction_key = ?", (tk,))
    w.conn.commit()
    theirs = pay(F.link_no(8), F.check_no(701), 18, cpt="99213", svc=SVC, posted=D(2026, 4, 22), payer=SEC, patient=2, secondary=SEC, primary=P["medicare"])
    w.load(ema_claim(8, second=SEC, paid=72, co45=60, posted=D(2026, 4, 3), primary=P["medicare"], payer=P["medicare"]) + [theirs, *more, late(D(2026, 7, 8))])


def mapped(w):
    got = w.conn.execute("SELECT bill, method FROM ema_link_map WHERE link = ?", (int(F.link_no(8)),)).fetchone()
    return tuple(got) if got else None


def test_emas_visit_finds_its_remittance_by_that_day(w):
    """The map of EMA's visits is made before the analysis: it has to know the day too, or the visit reads as one no remittance names."""
    only_the_supplement(w)
    assert mapped(w) == (F.bill_id(8), "payment"), mapped(w)


def test_a_map_made_before_the_days_were_known_is_made_again(w):
    """A store an older build mapped: its next refresh ties the visit, with no new report, and once."""
    first_payer(w, 9, payer=MED835, paid_on="2026-04-01", lines=[(S, "99213", 150, 72, [("CO", "45", 60), ("PR", "2", 18)], {"allowed_cents": 9000})])
    only_the_supplement(w, *ema_claim(9, second=SEC, paid=72, co45=60, posted=D(2026, 4, 3), primary=P["medicare"], payer=P["medicare"]))
    w.conn.execute("DELETE FROM ema_link_map WHERE link = ?", (int(F.link_no(8)),))
    w.conn.execute("UPDATE lines SET service_date = NULL")
    w.conn.execute("UPDATE meta SET value = '4' WHERE key = ?", (EL.META_MAP_RULE,))
    w.conn.commit()
    assert mapped(w) is None
    assert EL.refresh(w.s, None, log=lambda *_a: None)["part_b"] is not None and mapped(w) == (F.bill_id(8), "payment"), mapped(w)
    assert EL.refresh(w.s, None, log=lambda *_a: None)["part_b"] is None
