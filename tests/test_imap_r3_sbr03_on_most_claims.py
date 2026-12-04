"""Independent check of the insurer map, round 2 (unit 4 with SBR03, commit 8a11227): a product the release before read
apart by its contract class, when the 837s of most of its claims, not all, carry a group number (SBR03).

A named PPO product (38 clean lines paid 80 percent of the network fees) has a routine lower amount on 99213 (6 lines at
$42.64): one routine-rate review, $109.68, which the release before (fix7c) keyed by the contract class's label. The map reads
the 837's SBR03 as the employer group where the 835 has no REF*1L, and reads the employer group first. Three of the
product's claims have no 837 on file (claims sent before the 837s were kept, or on paper), so the group holds the product's
lines but three. 8a11227 gives the group the product's label only when its clean lines are exactly all the product's, so
here the group keeps its own label and the review gets a new id, with the same 6 claims and the same $109.68. On an upgrade
(the version-5 re-read fills SBR03) the vanished-item self-check keeps the old review on the list beside the new one, and
Work now counts $219.36 for one $109.68 question. The three lines are too few to be a schedule of their own, so no other
schedule could take the label.

Everything is invented: payer, payer id, plan name, group number, claim ids and amounts. Both kinds of store."""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import insurer_key as ik  # noqa: E402
from remitwatch.detect import _fid  # noqa: E402
from remitwatch.x12_837 import DDL as DDL_837, ensure_schema  # noqa: E402
from tests.test_plan_rates import DR, many, pcn, types  # noqa: E402
from tests.test_sizes_and_rates import DOC, World  # noqa: E402

NET = (("11102", "150.00", "112.74"), ("99213", "156.66", "76.15"), ("17000", "90.00", "73.45"))
PLAN, GROUP = "TEST PPO HRA", "G0000009"
NO_837 = {600, 601, 610}        # three of the product's claims whose 837 is not on file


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


def test_a_plans_review_keeps_its_id_when_most_of_its_claims_837s_name_a_group_number(tmp_path, kind):
    w = World(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1))
    claims = _network(100) + _at_share(600, (4, 30, 4), 0.8, cls=PLAN) + many(660, 6, "99213", "156.66", "42.64", cls=PLAN)
    w.remit(claims, "20260601", payer="ANTHEM", payer_id="ANTTEST")
    c = w.store.conn
    c.executescript(DDL_837)
    ensure_schema(c)
    for i in list(range(600, 638)) + list(range(660, 666)):
        if i not in NO_837:
            c.execute("INSERT INTO claims_837 (claim_837_key, patient_control_number, payer_name, place_of_service, service_date, "
                      "sbr_group_number) VALUES (?, ?, 'ANTHEM', '11', '2026-04-01', ?)", (f"k837-{i}", pcn(i), GROUP))
    c.commit()
    w.run(today="2026-06-15")
    review = [r for r in w.rows() if r["signal"] == "SECOND_RATE"]
    assert len(review) == 1, [(r["signal"], r["title"]) for r in w.rows()]
    # the same claims and dollars as the release before: only the id is in question
    assert {x[0] for x in review[0]["ev"].get("claims") or []} == {pcn(660 + k) for k in range(6)}
    assert review[0]["shortfall_cents"] == 10968, review[0]["shortfall_cents"]
    # the id the release before (fix7c) gave this review, from the same remittances: the contract class's label
    release_id = _fid("SECOND_RATE", "SECOND_RATE", "Anthem / BCBS", "2026", "99213",
                      f"full plan {ik.split_label('c', PLAN)}", "office", 4264)
    assert review[0]["finding_id"] == release_id, (review[0]["finding_id"], review[0]["ev"].get("key_parts"))
    w.store.close()
