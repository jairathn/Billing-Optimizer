"""The insurer map's check 3 (on 43dea2f): a plan whose 837s name a group on part of its claims was read as two schedules
(the group's, and the plan's other claims under a label of their own), each on fewer lines than the release before (fix7c)
read the whole plan on. Two consequences, both also on 7f80409:

- the plan's other claims were measured at the network's rate for a code their own schedule had too few lines for: a
  denied 99214 of a claim with no 837 on file was sized at the network's $110.00, though the plan pays $88.00 on 6 visits
  (the release sized it $88.00);
- a routine-rate review needs 20 lines behind its rate: the plan's routine lower 99213 amount (6 visits at $42.64 against
  its $60.92), which the release listed as one review ($109.68), was no longer listed at all once the group held 14 of
  the plan's lines and its other claims had 16 lines of 99213.

Round 4 (the owner's decision 5): an 837-only group is not read apart from its own plan when their rates agree (the group
and the plan's claims with no group pay one schedule: read as one, as the release before read them). Where they are read
apart (their rates differ), the plan's two schedules back each other: a code one has no rate for is sized at the other's
rate before the network's (sized, never called short against it), and a rate both pay counts both schedules' lines toward
the 20 a routine-rate review needs.

Everything is invented: payer, payer id, plan name, group numbers, claim ids and amounts. Both kinds of store."""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.imap_r4_helpers import at_share, network, release_id, reviews, sbr03, world  # noqa: E402
from tests.test_plan_rates import claim, many, pcn  # noqa: E402
from tests.test_sizes_and_rates import sv  # noqa: E402

PLAN, GROUP = "TEST PPO HRA", "G0000009"


@pytest.fixture(params=["file", "compact"])
def kind(request):
    return request.param


def _denied_99214(i: int) -> str:
    return claim(i, sv("99214", "223.65", "0.00", None, "1", "CAS*CO*16*223.65~"), "223.65", "0.00", cls=PLAN)


def test_a_plans_claim_with_no_837_is_sized_at_the_plans_rate_for_a_code_only_its_group_part_shows(tmp_path, kind):
    w = world(tmp_path, kind)
    claims = (network(100) + many(400, 20, "99214", "223.65", "110.00")
              + at_share(600, (4, 30, 4), 0.8, cls=PLAN) + many(640, 6, "99214", "223.65", "88.00", cls=PLAN)
              + many(660, 6, "99213", "156.66", "42.64", cls=PLAN)
              + at_share(700, (4, 4, 4), 0.8, cls=PLAN)
              + [_denied_99214(740)])
    w.remit(claims, "20260601", payer="ANTHEM", payer_id="ANTTEST")
    sbr03(w, list(range(600, 646)) + list(range(660, 666)), GROUP)
    w.run(today="2026-06-15")
    got = [(r["signal"], r["expected_cents"]) for r in w.rows(f"patient_control_number = '{pcn(740)}'")]
    assert got == [("DENIED_MISSING_INFO", 8800)], got          # the release: the plan's own $88.00
    w.store.close()


def test_a_plans_routine_lower_amount_stays_one_review_when_its_837s_name_a_group_on_part_of_its_claims(tmp_path, kind):
    w = world(tmp_path, kind)
    claims = (network(100) + at_share(600, (10, 10, 10), 0.8, cls=PLAN) + at_share(700, (4, 6, 4), 0.8, cls=PLAN)
              + many(760, 6, "99213", "156.66", "42.64", cls=PLAN))
    w.remit(claims, "20260601", payer="ANTHEM", payer_id="ANTTEST")
    sbr03(w, range(700, 714), GROUP)
    w.run(today="2026-06-15")
    got = [(r["finding_id"], len(r["ev"].get("claims") or []), r["shortfall_cents"]) for r in reviews(w)]
    assert got == [(release_id(PLAN), 6, 10968)], got           # the release: one review, $109.68, under the plan's label
    w.store.close()


def test_a_group_paying_what_its_plans_other_claims_pay_is_read_with_its_plan(tmp_path, kind):
    """The group (46 lines with 837s) and the plan's 60 claims with no 837 pay one schedule: one schedule, under the label
    the release before gave the plan, so the review keeps its id; the group is no schedule of its own."""
    w = world(tmp_path, kind)
    claims = (network(100, 40) + at_share(1600, (20, 20, 20), 0.8, cls=PLAN) + at_share(700, (10, 24, 6), 0.8, cls=PLAN)
              + many(760, 6, "99213", "156.66", "42.64", cls=PLAN))
    w.remit(claims, "20260601", payer="ANTHEM", payer_id="ANTTEST")
    sbr03(w, list(range(700, 740)) + list(range(760, 766)), GROUP)
    det = w.run(today="2026-06-15")
    assert [k[0] for k in det.splits] == ["c"], det.splits
    got = [(r["finding_id"], len(r["ev"].get("claims") or []), r["shortfall_cents"]) for r in reviews(w)]
    assert got == [(release_id(PLAN), 6, 10968)], got
    w.store.close()


def _apart(w, *, routine_in_other: bool) -> None:
    """The group pays 80 percent on all three codes; the plan's claims with no 837 pay 85 percent on the biopsy and the
    destruction and the same 80 percent on the visit: two codes differ, so the two are read apart. The group alone shows
    the plan's 99214 ($88.00 on 6 visits); a 99214 of a claim with no 837 was denied."""
    claims = (network(100) + many(400, 20, "99214", "223.65", "110.00")
              + at_share(600, (10, 10, 10), 0.8, cls=PLAN) + many(640, 6, "99214", "223.65", "88.00", cls=PLAN)
              + at_share(700, (10, 10, 10), (0.85, 0.8, 0.85), cls=PLAN) + [_denied_99214(740)]
              + many(760, 6, "99213", "156.66", "42.64", cls=PLAN))
    w.remit(claims, "20260601", payer="ANTHEM", payer_id="ANTTEST")
    grp = list(range(600, 630)) + list(range(640, 646)) + ([] if routine_in_other else list(range(760, 766)))
    sbr03(w, grp, GROUP)


def test_a_plans_two_schedules_size_a_denial_at_the_others_rate_before_the_networks(tmp_path, kind):
    w = world(tmp_path, kind)
    _apart(w, routine_in_other=True)
    det = w.run(today="2026-06-15")
    rgs = {det._rate_group(l) for l in det.lines if l.patient_control_number in (pcn(600), pcn(700))}
    assert len(rgs) == 2, rgs                                   # read apart: two schedules of one plan
    got = [(r["signal"], r["expected_cents"]) for r in w.rows(f"patient_control_number = '{pcn(740)}'")]
    assert got == [("DENIED_MISSING_INFO", 8800)], got          # the plan's other schedule's $88.00, not the network's $110.00
    w.store.close()


def test_a_plans_two_schedules_back_each_others_rate_for_a_routine_rate_review(tmp_path, kind):
    """The 6 visits at $42.64 sit in the schedule of the claims with no 837 (10 visits at $60.92 and these 6: 16 lines),
    beside the group's 10 visits at the same $60.92: 26 lines back the plan's rate, so the review is made."""
    w = world(tmp_path, kind)
    _apart(w, routine_in_other=True)
    w.run(today="2026-06-15")
    got = [(len(r["ev"].get("claims") or []), r["shortfall_cents"]) for r in reviews(w)]
    assert got == [(6, 10968)], got
    w.store.close()


def test_a_rate_the_two_schedules_do_not_share_backs_nothing(tmp_path, kind):
    """The other side: the group pays the visit $64.73 (85 percent), not the $60.92 of the claims with no 837, so its 10
    visits back no part of that rate: 16 lines, too few for a rate a line is called short against (T-N4's 20), so nothing
    is listed for the 6 visits, as before."""
    w = world(tmp_path, kind)
    claims = (network(100) + at_share(600, (10, 10, 10), 0.85, cls=PLAN)
              + at_share(700, (10, 10, 10), 0.8, cls=PLAN) + many(760, 6, "99213", "156.66", "42.64", cls=PLAN))
    w.remit(claims, "20260601", payer="ANTHEM", payer_id="ANTTEST")
    sbr03(w, range(600, 630), GROUP)
    w.run(today="2026-06-15")
    assert reviews(w) == [], [(len(r["ev"].get("claims") or []), r["shortfall_cents"]) for r in reviews(w)]
    w.store.close()
