"""The insurer map's check, round 2 (unit 4): a named HMO product the release before read apart by its contract class.

One named HMO product (38 clean lines paid 80 percent of the network fees, in a payer group whose own lines are PPO lines)
has a routine lower amount on 99213 (6 lines at $42.64): one routine-rate review. The release before (fix7c) read the
product apart by its contract class, so the review's id carries the class's label. The map reads the product type first,
and here the HMO type holds only the product's lines: the same schedule, at the same rates. The type takes the label fix7c
gave the product, so the review keeps its id (round 2 gave it the label only where its lines were exactly the product's;
since round 3, where the product is more than half of the type's clean lines. Since round 4 a type holding two products
large enough alone, or one whose rates differ from the rest of the type, leaves them to their own schedules, and a review
whose id moves all the same is replaced by its heir: tests/test_imap_r4_*.py). Under a new id the upgrade listed the
review again beside the old one, which the vanished-item self-check keeps on the list, and Work now counted its dollars
twice.

Everything is invented: payer, payer id, plan name, claim ids and amounts. Both kinds of store: the server's file and the
serverless image held in memory."""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import insurer_key as ik  # noqa: E402
from remitwatch.detect import _fid  # noqa: E402
from tests.test_plan_rates import DR, many, pcn, types  # noqa: E402
from tests.test_sizes_and_rates import DOC, World  # noqa: E402

NET = (("11102", "150.00", "112.74"), ("99213", "156.66", "76.15"), ("17000", "90.00", "73.45"))
PLAN = "TEST HMO ONE"


@pytest.fixture(params=["file", "compact"])
def kind(request):
    return request.param


def _network(start: int) -> list[str]:
    out = []
    for j, (code, charge, fee) in enumerate(NET):
        out += many(start + 100 * j, 20, code, charge, fee)
    return out


def _at_share(start: int, per_code: tuple[int, int, int], share: float, **kw) -> list[str]:
    out, k = [], 0
    for (code, charge, fee), n in zip(NET, per_code):
        out += many(start + k, n, code, charge, f"{float(fee) * share:.2f}", **kw)
        k += n
    return out


def test_a_named_hmo_products_review_keeps_the_id_the_release_before_gave_it(tmp_path, kind):
    w = World(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1))
    claims = _network(100) + _at_share(600, (4, 30, 4), 0.8, cls=PLAN) + many(660, 6, "99213", "156.66", "42.64", cls=PLAN)
    w.remit(claims, "20260601", payer="ANTHEM", payer_id="ANTTEST")
    det = w.run(today="2026-06-15")
    review = [r for r in w.rows() if r["signal"] == "SECOND_RATE"]
    assert len(review) == 1, [(r["signal"], r["title"]) for r in w.rows()]
    assert {c[0] for c in review[0]["ev"].get("claims") or []} == {pcn(660 + k) for k in range(6)}
    # the id the release before (fix7c) gave this review: its key carries the contract class's label, fix7c's form
    label = ik.split_label("c", PLAN)
    release_id = _fid("SECOND_RATE", "SECOND_RATE", "Anthem / BCBS", "2026", "99213", f"full plan {label}", "office", 4264)
    assert review[0]["finding_id"] == release_id, (review[0]["finding_id"], review[0]["ev"].get("key_parts"))
    assert review[0]["shortfall_cents"] == 6 * (6092 - 4264), review[0]["shortfall_cents"]       # $109.68, as before
    # still read apart by its type, as the map reads it: only the schedule's label is the one fix7c gave the product
    assert [(k, s.dim, s.rate_group) for k, s in det.splits.items()] == \
        [(("t", "Anthem / BCBS", "HMO"), "t", ik.rate_group("Anthem / BCBS", label))], det.splits
    w.store.close()


def test_an_hmo_type_holding_two_named_products_keeps_the_types_label(tmp_path, kind):
    """Two named HMO products of 6 clean lines each pay 30 percent less: neither is a schedule alone, together they are one
    (the HMO type). The release before read neither apart, so the type's own label stands: a type takes a product's label
    only where the product is more than half of its clean lines, and each is half here."""
    w = World(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1))
    w.remit(_network(100) + _at_share(500, (2, 2, 2), 0.7, cls=PLAN) + _at_share(520, (2, 2, 2), 0.7, cls="TEST HMO TWO"),
            "20260601", payer="ANTHEM", payer_id="ANTTEST")
    det = w.run(today="2026-06-15")
    assert [(k, s.dim, s.rate_group) for k, s in det.splits.items()] == \
        [(("t", "Anthem / BCBS", "HMO"), "t", ik.rate_group("Anthem / BCBS", ik.split_label("t", "HMO")))], det.splits
    w.store.close()
