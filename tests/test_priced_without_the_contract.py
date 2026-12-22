"""
A line the payer priced without the contract and denied for it is worth the contract rate, never that price (the release
review's amounts-4).

detect.answer_price caps a denied line at the price the payer's own answer put on it (the charge less CO-45 and CO-59, the
rest denied by a reason of its own): reversing the denial pays that price. Not where the reason is the pricing itself: CO-147
(the clinician's contracted rate is not on file) and CO-242 (services not provided by network providers) price the line
without the contract, and once the clinician is loaded on the contract (or the network question fixed) the payer reprocesses
it at the contract rate, which can be more. Archive rule 8 already reads it so ("the line's own allowed amount is the
non-contract one"). The list and the drawer capped such a line at the non-contract price, so it was understated and ranked
below its money.

Every claim, patient, payer and amount here is invented (the builders of tests/test_list_amounts.py); each test runs
detection on the server's file store and on the compact in-memory image.
"""
from __future__ import annotations

import pytest

from remitwatch import story
from remitwatch.detect import Detector, answer_price
from tests.test_list_amounts import _priced_item, _priced_visit
from tests.test_listed_once import KINDS


@pytest.mark.parametrize("reason", ["147", "242"])
def test_a_price_set_without_the_contract_is_no_price_to_cap_by(reason):
    adj = [("CO", "45", 11000), ("CO", reason, 10000)]
    assert answer_price(21000, adj) is None
    assert answer_price(21000, [("CO", "45", 11000), ("CO", "197", 10000)]) == 10000      # any other reason keeps the price


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("reason", ["147", "242"])
def test_a_line_priced_without_the_contract_is_worth_the_usual_rate_in_the_list_and_the_drawer(tmp_path, kind, reason):
    """The payer priced the biopsy at $95.40 ($210.00 less CO-45 $114.60) and denied the $95.40 for the contract (CO-147) or
    the network (CO-242): reprocessed on the contract it pays the usual rate, $120.00, in the list and in the drawer alike."""
    s = _priced_visit(tmp_path, kind, f"CAS*CO*45*114.60~CAS*CO*{reason}*95.40~")
    Detector(s, run_id="t", today="2026-11-24").run()
    got = _priced_item(s)
    assert (got["expected_cents"], got["shortfall_cents"]) == (12000, 12000), dict(got)
    nxt = story.explain(s.conn, got["finding_id"], today="2026-11-24")["next_step"]
    assert nxt["expected_cents"] == 12000 and "CO-45" not in (nxt.get("expected_basis") or ""), nxt.get("expected_basis")
    s.close()
