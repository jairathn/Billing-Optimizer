"""The insurer map's check 3 (on 43dea2f), D2: two schedules with one review key.

A routine-rate review's id and grouping key carry the line's rate base and the label of the schedule its lines are read in
(not the schedule's own base). An employer group only the 837s name, long enough to be read across its family's
administrators (pooled), took a plan's label in its home base (UHC here) since round 3. The same plan had a schedule of its
own in the other administrator's base (UMR: its claims there with no 837 on file), under the same label. So the group's UMR
lines and the plan's own UMR lines made one review key: their routine-rate reviews were merged into one, and all its lines
were measured at one schedule's rate. Here 6 UMR visits of the group (its rate $60.92, $18.28 short each) and 6 UMR visits
of the plan with no 837 (its rate $64.73, $22.09 short each) were one review of 12 visits at $64.73: $265.08 instead of
$109.68 + $132.54 = $242.22. 7f80409 listed them as two reviews at their own rates.

Round 4 (decision 3): two schedules never make one review. A pooled group may not take a label a schedule in another rate
base already carries: it keeps its own. Where no other schedule carries the plan's label (the common case: one schedule
per label), the group takes it as before and the review keeps its id.

Everything is invented: payer ids, plan name, group number, claim ids and amounts. Both kinds of store."""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.imap_r4_helpers import at_share, network, release_id, reviews, sbr03, world  # noqa: E402
from tests.test_plan_rates import many  # noqa: E402

PLAN, GROUP = "TEST PPO HRA", "G0000123"


@pytest.fixture(params=["file", "compact"])
def kind(request):
    return request.param


def _uhc_and_umr(w, umr_own: bool = True) -> None:
    w.remit(network(100, 40) + at_share(600, (4, 30, 4), 0.8, cls=PLAN) + many(660, 6, "99213", "156.66", "42.64", cls=PLAN),
            "20260601", payer="UNITED HEALTHCARE", payer_id="UHCTEST")
    umr = network(3100, 40) + at_share(3600, (6, 8, 6), 0.8, cls=PLAN) + many(3660, 6, "99213", "156.66", "42.64", cls=PLAN)
    if umr_own:
        umr += at_share(3700, (10, 20, 10), 0.85, cls=PLAN) + many(3760, 6, "99213", "156.66", "42.64", cls=PLAN)
    w.remit(umr, "20260601", payer="UMR", payer_id="UMRTEST")
    sbr03(w, list(range(600, 638)) + list(range(660, 666)), GROUP, payer="UNITED HEALTHCARE")
    sbr03(w, list(range(3600, 3620)) + list(range(3660, 3666)), GROUP, payer="UMR")


def test_two_schedules_of_one_label_are_never_one_review(tmp_path, kind):
    w = world(tmp_path, kind)
    _uhc_and_umr(w)
    det = w.run(today="2026-06-15")
    rg_of = {l.patient_control_number: det._rate_group(l) for l in det.lines}
    for r in reviews(w):
        schedules = {rg_of[x[0]] for x in r["ev"].get("claims") or []}
        assert len(schedules) == 1, (r["ev"]["key_parts"], sorted(schedules))
    # each visit short of its own schedule's rate: UHC's 6 at $60.92, the group's 6 UMR visits at $60.92, the plan's 6 UMR
    # visits with no 837 at $64.73 (7f80409's three reviews)
    total = sum(r["shortfall_cents"] for r in reviews(w))
    assert total == 10968 + 10968 + 13254, total
    assert len(reviews(w)) == 3
    # the plan's own UMR schedule keeps the plan's label (the release before read it apart by its contract class)
    assert release_id(PLAN, base="UMR") in {r["finding_id"] for r in reviews(w)}
    w.store.close()


def test_a_pooled_group_no_other_schedule_shares_a_label_with_keeps_the_plans_label(tmp_path, kind):
    """The common case: the plan's UMR claims all name the group, so the group is the plan's only schedule. It carries the
    plan's label, and the UHC review keeps the id the release before gave it."""
    w = world(tmp_path, kind)
    _uhc_and_umr(w, umr_own=False)
    w.run(today="2026-06-15")
    ids = {r["finding_id"] for r in reviews(w)}
    assert release_id(PLAN, base="UnitedHealthcare") in ids, sorted(r["ev"]["key_parts"][1:5] for r in reviews(w))
    w.store.close()
