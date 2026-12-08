"""The insurer map's check 3 (on 43dea2f): routine-rate reviews the release before (fix7c) keyed by a plan's contract class
that took a new id under the map, so an upgrade listed them twice: the self-check keeps the old review beside the new one
when no new 835 came in since the run before ($109.68 listed as $219.36 in each case below).

Each case has one named plan the release read apart by its contract class, with a routine lower 99213 amount (6 visits at
$42.64 against the plan's $60.92): one review, $109.68, whose id carries the class's label.
- type_half: a named HMO product is exactly half of its HMO type's clean lines (44 of 88; the type's other lines are HM
  claims with no contract class at the same 80 percent): the type takes the class's label only when the class is more
  than half of it, so the review takes a new id;
- group_half: the same with a group only the 837s name (SBR03), holding the plan's 44 lines and 44 of its claims with no
  contract class;
- named_by_few: every claim's 837 names group G, and 3 of the plan's 44 remittances name it too (REF*1L). Round 3 counted
  any remittance naming the group as "a group a remittance names", which keeps its own label. Round 4 (decision 4): only
  10 or more of the group's clean lines carrying REF*1L in its home base make it so, and the review keeps its id;
- time_split: the plan's older claims (60, no 837 on file) and its newer ones (46, the 837s name group G), the routine
  lower amount on newer claims. Round 4 (decision 5): the group pays what the plan's other claims pay, so it is read with
  them as one schedule, and the review keeps its id;
- corrected_base: a plan whose contract class names Medicare Advantage, filed 12 under the payer's commercial name: the
  review moves to the Medicare Advantage rate base, so it takes a new id.

Where the id changes, the upgrade lists the review once (decision 2, the heir route): the release's review leaves as
replaced, its heir (the map's review of the same claims) names it in its evidence and in finding_heirs, and Work now
counts $109.68 once. The upgrade is built as the release before left the store: the map's first run, then the review saved
under the id the release's key gave it (tests/imap_r4_helpers.as_the_release_saved), then the map's run again with no new
835.

Everything is invented: payer, payer id, plan names, group number, claim ids and amounts. Both kinds of store."""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.imap_r4_helpers import (  # noqa: E402
    as_the_release_saved, at_share, claims_of, folded_ids, heir_of, network, release_id, reviews, sbr03, thirds, work_now,
    world)
from tests.test_plan_rates import many, pcn  # noqa: E402

GROUP = "G0000009"


@pytest.fixture(params=["file", "compact"])
def kind(request):
    return request.param


def type_half(others: int):
    plan = "TEST HMO ONE"
    claims = (network(1000, 100) + at_share(600, (4, 30, 4), 0.8, cls=plan) + many(660, 6, "99213", "156.66", "42.64", cls=plan)
              + at_share(2000, thirds(others), 0.8, cfi="HM"))
    return plan, claims, [], range(660, 666)


def group_half(others: int):
    plan = "TEST PPO HRA"
    claims = (network(1000, 100) + at_share(600, (4, 30, 4), 0.8, cls=plan) + many(660, 6, "99213", "156.66", "42.64", cls=plan)
              + at_share(2000, thirds(others), 0.8))
    return plan, claims, list(range(600, 638)) + list(range(660, 666)) + list(range(2000, 2000 + others)), range(660, 666)


def named_by_few(named: int = 3):
    plan = "TEST PPO HRA"
    lines = at_share(600, (4, 30, 4), 0.8, cls=plan)
    for k in range(named):          # some of the plan's remittances name the group too
        lines[k] = lines[k].replace("REF*CE*", f"REF*1L*{GROUP}~REF*CE*")
    claims = network(100) + lines + many(660, 6, "99213", "156.66", "42.64", cls=plan)
    return plan, claims, list(range(600, 638)) + list(range(660, 666)), range(660, 666)


def time_split():
    plan = "TEST PPO HRA"
    claims = (network(100, 40) + at_share(1600, (20, 20, 20), 0.8, cls=plan) + at_share(700, (10, 24, 6), 0.8, cls=plan)
              + many(760, 6, "99213", "156.66", "42.64", cls=plan))
    return plan, claims, list(range(700, 740)) + list(range(760, 766)), range(760, 766)


def corrected_base():
    plan = "TEST MEDICARE ADVANTAGE PPO"
    claims = network(100) + at_share(600, (4, 30, 4), 0.8, cls=plan) + many(660, 6, "99213", "156.66", "42.64", cls=plan)
    return plan, claims, [], range(660, 666)


CASES = {
    "type_half": lambda: type_half(44),
    "group_half": lambda: group_half(44),
    "named_by_few": named_by_few,
    "time_split": time_split,
    "corrected_base": corrected_base,
}
KEEPS_ID = ("named_by_few", "time_split")       # round 4 keeps these reviews' ids; the others take new ones (the heir route)


def _store(tmp_path, kind, case):
    plan, claims, sbr, routine = CASES[case]()
    w = world(tmp_path, kind)
    w.remit(claims, "20260601", payer="ANTHEM", payer_id="ANTTEST")
    if sbr:
        sbr03(w, sbr, GROUP)
    return w, plan, routine


@pytest.mark.parametrize("case", sorted(CASES))
def test_a_plans_review_is_listed_once_on_the_upgrade(tmp_path, kind, case):
    w, plan, routine = _store(tmp_path, kind, case)
    w.run(today="2026-06-15")
    got = reviews(w, 4264)
    assert len(got) == 1, [(r["signal"], r["title"]) for r in w.rows()]
    assert claims_of(got[0]) == {pcn(i) for i in routine}
    assert got[0]["shortfall_cents"] == 10968, got[0]["shortfall_cents"]
    if case in KEEPS_ID:
        assert got[0]["finding_id"] == release_id(plan), (got[0]["finding_id"], got[0]["ev"].get("key_parts"))
    # the upgrade: the release before left this review under its own id; the map runs again with no new 835
    old = as_the_release_saved(w, got[0], plan)
    w.run(today="2026-06-16")
    now = reviews(w, 4264)
    assert len(now) == 1, [(r["finding_id"], r["hint"]) for r in now]
    assert claims_of(now[0]) == {pcn(i) for i in routine} and now[0]["shortfall_cents"] == 10968
    assert work_now(w) == (1, 10968), work_now(w)          # Work now counts the question once
    if now[0]["finding_id"] != old:
        # the release's review left as replaced: its heir lists its claims and names it as its proof
        assert case not in KEEPS_ID
        assert heir_of(w, old) == now[0]["finding_id"]
        assert old in folded_ids(now[0])
        assert not w.store.conn.execute("SELECT 1 FROM findings WHERE finding_id = ?", (old,)).fetchone()
        assert "self-check" not in (now[0].get("hint") or "")
    w.store.close()


@pytest.mark.parametrize("case", ["type_43", "group_43"])
def test_one_line_fewer_beside_the_plan_keeps_the_id(tmp_path, kind, case):
    """The other side of the threshold: the class is more than half of the schedule's clean lines (44 of 87)."""
    plan, claims, sbr, routine = (type_half if case == "type_43" else group_half)(43)
    w = world(tmp_path, kind)
    w.remit(claims, "20260601", payer="ANTHEM", payer_id="ANTTEST")
    if sbr:
        sbr03(w, sbr, GROUP)
    w.run(today="2026-06-15")
    assert [r["finding_id"] for r in reviews(w, 4264)] == [release_id(plan)]
    w.store.close()


@pytest.mark.parametrize("named", [9, 10])
def test_a_group_is_named_by_the_remittances_from_ten_of_its_lines(tmp_path, kind, named):
    """Decision 4: a group counts as named by the remittances only when 10 or more of its clean lines carry REF*1L in its
    home base. 9 such lines: the group is an 837 group and takes the plan's label (the release's id); 10: the release
    before read it apart by that number first, so it keeps a label of its own."""
    w = world(tmp_path, kind)
    plan, claims, sbr, routine = named_by_few(named)
    w.remit(claims, "20260601", payer="ANTHEM", payer_id="ANTTEST")
    sbr03(w, sbr, GROUP)
    det = w.run(today="2026-06-15")
    [r] = reviews(w, 4264)
    assert (r["finding_id"] == release_id(plan)) == (named < 10), (named, r["ev"]["key_parts"])
    assert [k[0] for k in det.splits] == ["g"], det.splits
    w.store.close()


def test_remittances_that_name_the_group_in_another_base_do_not_count(tmp_path, kind):
    """Ten lines carrying REF*1L, all in another administrator's base (the group is read across its family, at home where
    most of its lines are): at home none of its lines carries the number, so it takes the plan's label."""
    w = world(tmp_path, kind)
    plan = "TEST PPO HRA"
    w.remit(network(100) + at_share(600, (4, 30, 4), 0.8, cls=plan) + many(660, 6, "99213", "156.66", "42.64", cls=plan),
            "20260601", payer="UNITED HEALTHCARE", payer_id="UHCTEST")
    other = at_share(3600, (2, 6, 2), 0.8, cls=plan)
    other = [x.replace("REF*CE*", f"REF*1L*{GROUP}~REF*CE*") for x in other]
    w.remit(network(3100) + other, "20260601", payer="UMR", payer_id="UMRTEST")
    sbr03(w, list(range(600, 638)) + list(range(660, 666)), GROUP, payer="UNITED HEALTHCARE")
    w.run(today="2026-06-15")
    [r] = reviews(w, 4264)
    assert r["finding_id"] == release_id(plan, base="UnitedHealthcare"), r["ev"]["key_parts"]
    w.store.close()
