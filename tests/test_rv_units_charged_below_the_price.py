"""Twelve units of 17003 charged at $4.00 each, below the insurer's usual $5.00: an insurer pays no more than the charge, so each unit it allows
is $4.00. It allowed one, or six, of the twelve, on the patient's deductible: the units left out are worth $44.00, or $24.00, and are only counted
as a gap in price. The same line paid is listed. Where it allowed ten ($40.00), the item says "allowed 8 of the 12" and asks for "the 4 units it
left out": two are left out, $8.00. Invented data, on the file store and the compact image."""
from __future__ import annotations

import pytest

from remitwatch import story
from tests.test_short_payments_of_several_units import SHORT, on_patient, several
from tests.test_units_left_out_on_the_patient import kind, w  # noqa: F401  (w: Anthem's usual $5.00 a unit of 17003, on ten units too)


@pytest.mark.parametrize("line", [on_patient, several], ids=["on the deductible", "paid"])
@pytest.mark.parametrize("k", [1, 6], ids=["one of twelve", "six of twelve"])
def test_units_left_out_at_the_charge_are_asked_for(w, line, k):
    w.remit([line(900, 12, f"{k * 4:.2f}", each=4.00)], "20260520")
    det = w.run(today="2026-06-15")
    got = [(r["shortfall_cents"], r["work_state"]) for r in w.rows(SHORT)]
    assert got == [((12 - k) * 400, "work_now")], (got, {n: v for n, v in det.ema_counts.items() if v and "patient" in n})


@pytest.mark.parametrize("line", [on_patient, several], ids=["on the deductible", "paid"])
def test_the_units_of_a_line_charged_below_the_price_are_counted_at_the_charge(w, line):
    w.remit([line(900, 12, "40.00", each=4.00)], "20260520")
    w.run(today="2026-06-15")
    row = w.one(SHORT)
    n = story.next_step(w.store.conn, row["finding_id"], today="2026-06-15")
    assert row["shortfall_cents"] == 800
    assert "8 of the 12" not in row["title"] and "the 4 units" not in n["action"], (row["title"], n["action"])


def _said(w, *lines) -> tuple:
    """The one item of `lines`: its row, and its next step's action."""
    w.remit(list(lines), "20260520")
    w.run(today="2026-06-15")
    row = w.one(SHORT)
    return row, story.next_step(w.store.conn, row["finding_id"], today="2026-06-15")["action"]


@pytest.mark.parametrize("line, ask", [(on_patient, "allow"), (several, "pay")], ids=["on the deductible", "paid"])
def test_the_words_name_the_insurers_price_and_the_charge_as_the_most(w, line, ask):
    """Counted at the charge, said at the price: "$4.00 a unit" is what the practice bills, never what the insurer usually pays."""
    row, action = _said(w, line(900, 12, "24.00", each=4.00))
    assert row["title"].startswith("17003: allowed 6 of the 12 units billed at Anthem / BCBS's usual $5.00 a unit"), row["title"]
    assert action == f"Ask Anthem / BCBS to {ask} the 6 units of 17003 it left out, at its usual $5.00 a unit ($24.00, up to the line's charge).", action


def test_one_unit_at_the_insurers_own_price_is_one_unit(w):
    """28 Dec 2026, on the practice's own data: five units charged $4.00 each, $5.00 allowed. That is one unit at the insurer's price, no count of $4.00."""
    row, action = _said(w, several(900, 5, "5.00", each=4.00))
    assert row["title"].startswith("17003: allowed 1 of the 5 units billed at Anthem / BCBS's usual $5.00 a unit"), row["title"]
    assert row["shortfall_cents"] == 1500 and "the 4 units of 17003 it left out" in action, (row["shortfall_cents"], action)


@pytest.mark.parametrize("allowed, each", [("39.96", 4.00), ("49.95", 4.50)], ids=["at the charge", "at the price"])
def test_the_most_units_a_line_holds_are_read_at_the_charge_or_the_price(w, allowed, each):
    """9.99 units, the most some claim systems hold on one line: $39.96 at the $4.00 charged for each, or $49.95 at the insurer's $5.00."""
    row, _action = _said(w, several(900, 12, allowed, each=each))
    assert row["title"].startswith("17003: priced as 9.99 units of the 12 billed"), row["title"]


def test_a_charge_that_is_no_whole_number_of_cents_a_unit_is_counted_too(w):
    """Seven units charged $30.00 in all, $4.29 each: $17.14 allowed is four of them."""
    row, _action = _said(w, several(900, 7, "17.14", each=30.00 / 7))
    assert row["title"].startswith("17003: allowed 4 of the 7 units billed") and row["shortfall_cents"] == 1286, (row["title"], row["shortfall_cents"])

