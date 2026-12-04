"""The insurer map's check, round 2 (unit 4 with SBR03): a product the release before read apart by its contract class,
whose claims' 837s carry a group number (SBR03) the remittances leave out.

A named PPO product (38 clean lines paid 80 percent of the network fees) has a routine lower amount on 99213 (6 lines at
$42.64): one routine-rate review, which the release before (fix7c) keyed by the contract class's label. The map reads the
837's SBR03 as the employer group where the 835 has no REF*1L, and reads the employer group first. Here the group holds
exactly the product's lines, and no remittance names the group (so fix7c never saw it): the same schedule, at the same
rates. The schedule keeps the label fix7c gave the product, so the review keeps its id. Under a new id the upgrade listed
the review again beside the old one, and Work now counted its dollars twice. Nothing about the lines or the dollars
changed. A group the remittances name keeps its own label, as fix7c read it apart by that number first.

Everything is invented: payer, payer id, plan name, group number, claim ids and amounts. Both kinds of store: the
server's file and the serverless image held in memory."""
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


def _sbr03(w: World, claim_numbers) -> None:
    """The claims' 837s, sent to the same payer, carry the group number (SBR03) their remittances leave out."""
    c = w.store.conn
    c.executescript(DDL_837)
    ensure_schema(c)
    for i in claim_numbers:
        c.execute("INSERT INTO claims_837 (claim_837_key, patient_control_number, payer_name, place_of_service, service_date, "
                  "sbr_group_number) VALUES (?, ?, 'ANTHEM', '11', '2026-04-01', ?)", (f"k837-{i}", pcn(i), GROUP))
    c.commit()


def test_a_plans_review_keeps_its_id_when_its_837s_name_a_group_number(tmp_path, kind):
    w = World(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1))
    claims = _network(100) + _at_share(600, (4, 30, 4), 0.8, cls=PLAN) + many(660, 6, "99213", "156.66", "42.64", cls=PLAN)
    w.remit(claims, "20260601", payer="ANTHEM", payer_id="ANTTEST")
    _sbr03(w, list(range(600, 638)) + list(range(660, 666)))
    det = w.run(today="2026-06-15")
    review = [r for r in w.rows() if r["signal"] == "SECOND_RATE"]
    assert len(review) == 1, [(r["signal"], r["title"]) for r in w.rows()]
    assert {x[0] for x in review[0]["ev"].get("claims") or []} == {pcn(660 + k) for k in range(6)}
    # the id the release before (fix7c) gave this review, from the same remittances: the contract class's label
    label = ik.split_label("c", PLAN)
    release_id = _fid("SECOND_RATE", "SECOND_RATE", "Anthem / BCBS", "2026", "99213", f"full plan {label}", "office", 4264)
    assert review[0]["finding_id"] == release_id, (review[0]["finding_id"], review[0]["ev"].get("key_parts"))
    assert review[0]["shortfall_cents"] == 6 * (6092 - 4264), review[0]["shortfall_cents"]       # $109.68, as before
    # still read apart by its employer group, as the map reads it: only the schedule's label is the one fix7c gave it
    assert [(k[0], s.dim, s.rate_group) for k, s in det.splits.items()] == \
        [("g", "g", ik.rate_group("Anthem / BCBS", label))], det.splits
    w.store.close()


def test_a_group_the_remittances_name_keeps_its_own_label(tmp_path, kind):
    """The same plan, its remittances naming the group (REF*1L): fix7c read it apart by the group number first, so the
    schedule keeps the group's label and the review its id, whatever product its lines carry."""
    w = World(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1))
    claims = (_network(100) + _at_share(600, (4, 30, 4), 0.8, cls=PLAN, group=GROUP)
              + many(660, 6, "99213", "156.66", "42.64", cls=PLAN, group=GROUP))
    w.remit(claims, "20260601", payer="ANTHEM", payer_id="ANTTEST")
    det = w.run(today="2026-06-15")
    review = [r for r in w.rows() if r["signal"] == "SECOND_RATE"]
    assert len(review) == 1, [(r["signal"], r["title"]) for r in w.rows()]
    label = ik.split_label("g", GROUP)
    release_id = _fid("SECOND_RATE", "SECOND_RATE", "Anthem / BCBS", "2026", "99213", f"full plan {label}", "office", 4264)
    assert review[0]["finding_id"] == release_id, (review[0]["finding_id"], review[0]["ev"].get("key_parts"))
    assert [(k[0], s.rate_group) for k, s in det.splits.items()] == [("g", ik.rate_group("Anthem / BCBS", label))], det.splits
    w.store.close()


def test_a_group_holding_part_of_a_products_lines_is_a_schedule_of_its_own_beside_the_products_other_lines(tmp_path, kind):
    """The 837s name the group on 44 of the plan's lines; 12 more of its lines carry no group. Two schedules, never one label
    for both (their lines would be read as one schedule). The group holds most of the product's lines, so it is the schedule
    the release before read as the product: it keeps the product's label, and the review the release before listed keeps
    its id (check 3: under a new label the upgrade listed it again beside the old one). The product's other 12 lines, read
    apart on their own, take a label of their own. Round 2 gave the group a new label here, and the review a new id."""
    w = World(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1))
    claims = (_network(100) + _at_share(600, (4, 30, 4), 0.8, cls=PLAN) + many(660, 6, "99213", "156.66", "42.64", cls=PLAN)
              + _at_share(700, (4, 4, 4), 0.8, cls=PLAN))
    w.remit(claims, "20260601", payer="ANTHEM", payer_id="ANTTEST")
    _sbr03(w, list(range(600, 638)) + list(range(660, 666)))
    det = w.run(today="2026-06-15")
    product = ik.rate_group("Anthem / BCBS", ik.split_label("c", PLAN))
    by_dim = {k[0]: s.rate_group for k, s in det.splits.items()}
    assert sorted(by_dim) == ["c", "g"] and by_dim["g"] == product, det.splits
    rest = by_dim["c"]
    assert rest != product and ik.rate_group_parts(rest)[0] == "Anthem / BCBS", det.splits
    rgs = {pcn(i): det._rate_group(l) for l in det.lines for i in (600, 660, 700) if l.patient_control_number == pcn(i)}
    assert rgs == {pcn(600): product, pcn(660): product, pcn(700): rest}, rgs
    w.store.close()
