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
