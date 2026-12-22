"""
The middle of an even number of a payer's own lines that agree on no amount (Detector._own_median; the release review's
amounts-5).

A denial of a code the payer has no rate of its own for is sized by the middle of its own lines of the year. With four or
six lines there are two middle amounts, and the rule took the upper one, so every such denial was sized up while its basis
said "the middle": $50, $60, $70 and $200 sized it at $70. It now takes the lower of the two ($60), never more than the
payer pays its own lines, and the basis says so. An odd count keeps its one middle.

Every claim, payer and amount is invented (tests/test_expected_amounts.py's builders); each test runs detection on the
server's file store and on the compact in-memory image.
"""
from __future__ import annotations

import pytest

from remitwatch import story
from tests.test_expected_amounts import KINDS, LOWER, SPREAD_TODAY, World, _spread, _spread_items, ev


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("amounts,middle,why", [
    (["50.00", "60.00", "70.00", "200.00"], 6000, LOWER + ", too few and too far apart"),
    (["50.00", "60.00", "70.00", "80.00", "90.00", "200.00"], 7000, LOWER + ", too far apart"),
    (["50.00", "60.00", "70.00", "80.00", "200.00"], 7000, ", too far apart"),
], ids=["four", "six", "five"])
def test_an_even_count_is_sized_by_the_lower_middle_amount(tmp_path, kind, amounts, middle, why):
    w = World(tmp_path, kind)
    _spread(w, amounts)
    auth = _spread_items(w)["DENIED_AUTH"]
    basis = ev(auth).get("basis") or ""
    assert (auth["expected_cents"], auth["shortfall_cents"]) == (middle, middle), (auth["expected_cents"], basis)
    assert f"the middle of its {len(amounts)} lines that year{why} for a rate of its own" in basis, basis
    assert story.next_step(w.store.conn, auth["finding_id"], today=SPREAD_TODAY)["expected_cents"] == middle
    w.store.close()
