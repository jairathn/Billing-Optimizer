"""Independent check of the insurer map, round 2 (unit 4, commit 8a11227): a named HMO product the release before read apart
by its contract class, in a payer group that also has a few other HMO lines.

One named HMO product (38 clean lines paid 80 percent of the network fees, in a payer group whose own lines are PPO lines)
has a routine lower amount on 99213 (6 lines at $42.64): one routine-rate review, $109.68. The release before (fix7c) read
the product apart by its contract class, so the review's id carries the class's label; the few other HMO lines stayed in the
payer group. The map reads the product type first, and the HMO type now holds the product's lines and those few others.
8a11227 gives the type the product's label only when its clean lines are exactly the product's, so here the type keeps its
own label and the review gets a new id, with the same 6 claims and the same $109.68. On an upgrade the vanished-item
self-check keeps the old review on the list beside the new one, and Work now counts $219.36 for one $109.68 question.

Two kinds of other HMO lines, each realistic: two HMO claims filed HM with no contract class, paid the network fee; three
lines of a second named HMO product too small to be read apart alone.

Everything is invented: payer, payer id, plan names, claim ids and amounts. Both kinds of store."""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import insurer_key as ik  # noqa: E402
from remitwatch.detect import _fid  # noqa: E402
from tests.test_plan_rates import DR, many, pcn, types, visit  # noqa: E402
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


OTHER_HMO = {
    # two HMO claims with no contract class, filed HM, paid the network fee
    "filed_hm": lambda: [visit(700, "99213", "156.66", "76.15", cfi="HM"), visit(701, "11102", "150.00", "112.74", cfi="HM")],
    # a second named HMO product, three lines, too small to be read apart alone (fix7c left it in the payer group)
    "small_product": lambda: many(720, 3, "99213", "156.66", "76.15", cls="TEST HMO TWO"),
}


@pytest.mark.parametrize("other", sorted(OTHER_HMO))
def test_a_named_hmo_products_review_keeps_its_id_when_the_hmo_type_holds_a_few_other_lines(tmp_path, kind, other):
    w = World(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1))
    claims = (_network(100) + _at_share(600, (4, 30, 4), 0.8, cls=PLAN) + many(660, 6, "99213", "156.66", "42.64", cls=PLAN)
              + OTHER_HMO[other]())
    w.remit(claims, "20260601", payer="ANTHEM", payer_id="ANTTEST")
    w.run(today="2026-06-15")
    review = [r for r in w.rows() if r["signal"] == "SECOND_RATE"]
    assert len(review) == 1, [(r["signal"], r["title"]) for r in w.rows()]
    # the same claims and dollars as the release before: only the id is in question
    assert {c[0] for c in review[0]["ev"].get("claims") or []} == {pcn(660 + k) for k in range(6)}
    assert review[0]["shortfall_cents"] == 10968, review[0]["shortfall_cents"]
    # the id the release before (fix7c) gave this review, from the same remittances: the contract class's label
    release_id = _fid("SECOND_RATE", "SECOND_RATE", "Anthem / BCBS", "2026", "99213",
                      f"full plan {ik.split_label('c', PLAN)}", "office", 4264)
    assert review[0]["finding_id"] == release_id, (review[0]["finding_id"], review[0]["ev"].get("key_parts"))
    w.store.close()
