"""The insurer map's check 3 (on 43dea2f): the two known edges round 3's note listed, built on invented data so the owner
can see what a person would see.

1. Two large named products in one HMO type schedule. Product A (44 lines) and product B (34 lines), both paid 80 percent,
   both read apart by the release before (fix7c) under their own contract classes, each with a routine lower 99213 amount
   (A: 6 visits at $42.64, $109.68; B: 6 visits at $40.00, $125.52). On 43dea2f the HMO type held both and took A's label,
   so B's review took a new id made with A's label, and an upgrade listed it twice (Work now $360.72 for $235.20 of
   questions). Where the two pay schedules of their own (A 80 percent on 60 lines, B 70 percent on 20), the type read them
   as one schedule at A's rate and B's 12 visits, each paid B's own $53.30, were listed as one routine-rate review against
   A's $60.92 ($91.44). Round 4: a named product with enough clean lines of its own (10, with a rate of its own) is measured
   on its own schedule, never held to another product's rate in its type: a type that holds two such products, or one whose
   rates differ from the rest of the type, leaves them to the named-product pass. Round 6 (the map's check 4): only one
   whose rates differ from the rest of the type, another such product's among them. Two products paying the type's one rate
   stay in it (taken out, the type's small products, its thin codes and its backing were lost:
   tests/test_imap_r6_rates.py), so the type takes A's label and B's review an id made with it; the upgrade lists each
   review once, B's old one replaced by the review of its own claims (decision 2's heir route).

2. Ownership moving between runs. A plan's older claims (no 837 on file) hold more of it than the group its newer claims'
   837s name; a late 837 file (no new 835) names the group on more of the plan's claims. In the check's case (the group and
   the older claims both paid 80 percent, the late file naming the group on 45 older claims) 43dea2f moved the plan's label
   to the group, both reviews took new ids and the self-check kept both old ones: four reviews, Work now $470.40 for
   $235.20. Round 4 never reads such a group apart from its plan (decision 5): nothing moves, two reviews before and after.
   Where the group pays a schedule of its own (90 percent) and the late file names it on 35 of its own claims, the label does
   move to it and both reviews take new ids: each old review leaves as replaced by the one that lists its claims (decision 2,
   the heir route), two reviews, Work now counted once.

Everything is invented: payer, payer id, plan names, group numbers, claim ids and amounts. Both kinds of store."""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.imap_r4_helpers import (  # noqa: E402
    as_the_release_saved, at_share, claims_of, folded_ids, heir_of, network, release_id, reviews, sbr03, work_now, world)
from tests.test_plan_rates import many, pcn  # noqa: E402


@pytest.fixture(params=["file", "compact"])
def kind(request):
    return request.param


def test_two_named_products_in_one_hmo_type_are_each_listed_once_on_the_upgrade(tmp_path, kind):
    a, b = "TEST HMO ONE", "TEST HMO TWO"
    w = world(tmp_path, kind)
    w.remit(network(1000, 100) + at_share(600, (4, 30, 4), 0.8, cls=a) + many(660, 6, "99213", "156.66", "42.64", cls=a)
            + at_share(2000, (4, 20, 4), 0.8, cls=b) + many(2060, 6, "99213", "156.66", "40.00", cls=b),
            "20260601", payer="ANTHEM", payer_id="ANTTEST")
    w.run(today="2026-06-15")
    first = {r["ev"]["key_parts"][6]: r for r in reviews(w)}
    assert sorted((k, r["shortfall_cents"]) for k, r in first.items()) == [(4000, 12552), (4264, 10968)], first
    assert first[4264]["finding_id"] == release_id(a, 4264)     # the type took A's label: A's review keeps its id
    old = as_the_release_saved(w, first[4000], b)               # the upgrade's first step: B's review as the release saved it
    assert old == release_id(b, 4000) != first[4000]["finding_id"]
    w.run(today="2026-06-16")
    now = {r["ev"]["key_parts"][6]: r for r in reviews(w)}
    assert sorted(now) == [4000, 4264], [(r["finding_id"], r["hint"]) for r in reviews(w)]
    assert now[4264]["finding_id"] == release_id(a, 4264)
    assert claims_of(now[4000]) == {pcn(2060 + k) for k in range(6)} and now[4000]["shortfall_cents"] == 12552
    # B's old review left as replaced: its heir lists its claims and names it as its proof; Work now counts each once
    assert heir_of(w, old) == now[4000]["finding_id"] and old in folded_ids(now[4000])
    assert not w.store.conn.execute("SELECT 1 FROM findings WHERE finding_id = ?", (old,)).fetchone()
    assert work_now(w) == (2, 23520), work_now(w)
    w.store.close()


def test_two_named_products_in_one_hmo_type_are_each_held_to_their_own_rate(tmp_path, kind):
    """The first edge where the two products pay schedules of their own (A 80 percent on 60 lines, B 70 percent on 20): the
    release read each apart under its own class and listed nothing; so does round 4."""
    a, b = "TEST HMO ONE", "TEST HMO TWO"
    w = world(tmp_path, kind)
    w.remit(network(1000, 100) + at_share(600, (10, 40, 10), 0.8, cls=a) + at_share(2000, (4, 12, 4), 0.7, cls=b),
            "20260601", payer="ANTHEM", payer_id="ANTTEST")
    w.run(today="2026-06-15")
    got = [(r["signal"], len(r["ev"].get("claims") or []), r["shortfall_cents"]) for r in reviews(w)]
    assert got == [], got
    w.store.close()


def test_a_large_product_whose_rates_differ_from_the_rest_of_its_type_is_measured_on_its_own(tmp_path, kind):
    """One named HMO product (60 lines at 80 percent) in an HMO type whose other lines, HM claims with no contract class,
    pay 70 percent on 90 lines. Read as one schedule, the type holds the product to a rate of the two mixed: on 43dea2f its
    99213 lines (40 at $60.92, 30 at $53.30, 6 at $42.64) showed no clear rate, and the product's 6 visits at $42.64 were not
    listed at all. Measured on its own schedule: against its own $60.92, $109.68, under the id the release before gave it."""
    plan = "TEST HMO ONE"
    w = world(tmp_path, kind)
    w.remit(network(1000, 100) + at_share(600, (10, 40, 10), 0.8, cls=plan) + many(660, 6, "99213", "156.66", "42.64", cls=plan)
            + at_share(2000, (30, 30, 30), 0.7, cfi="HM"), "20260601", payer="ANTHEM", payer_id="ANTTEST")
    w.run(today="2026-06-15")
    got = [(r["finding_id"], len(r["ev"].get("claims") or []), r["shortfall_cents"]) for r in reviews(w, 4264)]
    assert got == [(release_id(plan), 6, 10968)], got
    # and the pages name the product's own schedule, not the type it was left out of
    assert [r["plan_name"] for r in reviews(w, 4264)] == ["Anthem / BCBS, TEST HMO ONE"]
    # and the HM claims are read in their type, at its own 70 percent: none of them is short
    assert not [r for r in w.rows("signal IN ('SECOND_RATE', 'UNDERPAID_VS_OWN_RATE')")
                if r.get("patient_control_number", "") and r["patient_control_number"] >= pcn(2000)
                or any(c[0] >= pcn(2000) for c in r["ev"].get("claims") or [])], "an HM claim was called short"
    w.store.close()


def test_a_plans_reviews_are_listed_once_when_its_label_moves_to_the_group_its_837s_name(tmp_path, kind):
    """The checker's case: the group's claims and the plan's other claims both pay 80 percent, so the group is read with its
    plan before and after the late 837 file: the same two reviews, under the same ids."""
    plan, group = "TEST PPO HRA", "G0000009"
    w = world(tmp_path, kind)
    older = at_share(600, (20, 40, 20), 0.8, cls=plan) + many(680, 6, "99213", "156.66", "42.64", cls=plan)
    newer = at_share(700, (10, 30, 10), 0.8, cls=plan) + many(760, 6, "99213", "156.66", "40.00", cls=plan)
    w.remit(network(100, 40) + older + newer, "20260601", payer="ANTHEM", payer_id="ANTTEST")
    sbr03(w, list(range(700, 750)) + list(range(760, 766)), group)
    w.run(today="2026-06-15")
    assert work_now(w) == (2, 10968 + 12552), work_now(w)
    ids = sorted(r["finding_id"] for r in reviews(w))
    sbr03(w, list(range(600, 615)) + list(range(620, 635)) + list(range(660, 675)), group)    # a late 837 file; no new 835
    w.run(today="2026-06-16")
    assert work_now(w) == (2, 10968 + 12552), work_now(w)
    assert sorted(r["finding_id"] for r in reviews(w)) == ids
    w.store.close()


def test_a_plans_reviews_leave_as_replaced_when_its_label_moves_to_a_group_with_a_schedule_of_its_own(tmp_path, kind):
    """The group pays 90 percent (a schedule of its own), the plan's other claims 80 percent. On the first run 35 of the
    group's claims have no 837 on file yet: they are read with the plan's other claims, which hold more of the plan than
    the group, so the plan's own schedule carries its label (the 6 visits at $42.64: $109.68) and the group its own (6
    visits at $40.00 against its $68.54: $171.24). A late 837 file (no new 835) names the group on those 35 claims: the
    group now holds more of the plan and takes its label, and the plan's other claims are read under a label of their own.
    Both reviews take new ids; each old one leaves as replaced by the review that lists its claims, the dollars unchanged."""
    plan, group = "TEST PPO HRA", "G0000009"
    w = world(tmp_path, kind)
    older = at_share(600, (20, 40, 20), 0.8, cls=plan) + many(680, 6, "99213", "156.66", "42.64", cls=plan)
    known = at_share(700, (10, 30, 10), 0.9, cls=plan) + many(760, 6, "99213", "156.66", "40.00", cls=plan)
    late = at_share(800, (10, 15, 10), 0.9, cls=plan)
    w.remit(network(100, 100) + older + known + late, "20260601", payer="ANTHEM", payer_id="ANTTEST")
    sbr03(w, list(range(700, 750)) + list(range(760, 766)), group)
    w.run(today="2026-06-15")
    before = {r["ev"]["key_parts"][6]: r for r in reviews(w)}
    assert sorted((a, r["shortfall_cents"]) for a, r in before.items()) == [(4000, 6 * (6854 - 4000)), (4264, 10968)], before
    assert before[4264]["finding_id"] == release_id(plan)
    sbr03(w, range(800, 835), group)                    # a late 837 file; no new 835
    w.run(today="2026-06-16")
    after = {r["ev"]["key_parts"][6]: r for r in reviews(w)}
    assert len(reviews(w)) == 2 and sorted(after) == [4000, 4264], [(r["finding_id"], r["ev"]["key_parts"]) for r in reviews(w)]
    assert work_now(w) == (2, 6 * (6854 - 4000) + 10968), work_now(w)
    assert after[4000]["finding_id"] == release_id(plan, 4000)      # the group now carries the plan's label
    for amount, old in before.items():
        new = after[amount]
        assert new["finding_id"] != old["finding_id"]
        assert claims_of(new) == claims_of(old) and new["shortfall_cents"] == old["shortfall_cents"]
        # the old review left as replaced: its heir lists its claims and names it, and keeps the day it was first listed
        assert heir_of(w, old["finding_id"]) == new["finding_id"]
        assert old["finding_id"] in folded_ids(new)
        assert new["first_seen"] == old["first_seen"]
    assert not w.store.conn.execute("SELECT COUNT(*) FROM findings WHERE finding_id IN (?, ?)",
                                    tuple(r["finding_id"] for r in before.values())).fetchone()[0]
    w.store.close()
