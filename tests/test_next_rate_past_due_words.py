"""The Data tab's words on rate items made too late to list (insights.data_health 'rate_past_due') count payments, not
items: a clinician's rate gap on 12 claims is 12 payments below the rate. Invented data only, both store kinds."""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch.insights import data_health  # noqa: E402
from tests.test_rate_reviews_expire_past_every_window import World, _env, _feed_gap  # noqa: E402,F401


@pytest.mark.parametrize("kind", ["file", "compact"])
def test_a_clinicians_rate_gap_on_12_claims_is_not_called_a_payment(tmp_path, kind):
    """One clinician paid $90.99 on 12 biopsies where Anthem pays $112.74 (a rate gap of $261.00 on 12 claims), found only
    on 2 June 2028, past every window. The Data tab counts one item, and its words say 'A payment below the payer's own
    rate', so a person reads one payment where there are 12. They say 12 payments."""
    w = World(tmp_path, kind)
    _feed_gap(w)
    w.run("2028-06-02")
    check = {h["key"]: h for h in data_health(w.store.conn, "2026-06-01", "2028-06-02")}.get("rate_past_due")
    assert check, "the gap was not counted at all"
    assert not check["title"].startswith("A payment"), check["title"]
    assert check["title"].startswith("12 payments"), check["title"]
