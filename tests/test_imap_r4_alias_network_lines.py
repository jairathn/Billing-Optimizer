"""The insurer map's check 3 (on 43dea2f), D1: the plan-rate alias read a contract class's lines that no schedule holds at
the rate of the schedule that took the class's label, also when those lines are many and pay the payer group's own network
fees. Round 4's rule (detect.Detector._plan_schedules): the alias is made only where the named-product pass could not judge
the class's other lines (fewer than 10 clean lines, or no rate of their own); never where it could, whether it found them
paying the base's fees (they agree on at least as many codes as differ) or they are the base itself.

Three cases, each read the same on both kinds of store:
- a payer whose remittances carry one network product name on nearly every claim, and an employer group only the 837s
  name (SBR03) that pays 80 percent of the network's fees on 40 of that product's lines. On 43dea2f the group took the
  product's label and the alias put the 300 network lines of the product in the group's schedule: the group's rate became
  the network's, and its 40 lines (paid its own schedule) were listed as three routine-rate reviews, $677.00 (the same
  where the product's lines are the payer group's only lines);
- a product with no type word, filed HM on some claims (the HMO type, 80 percent) and 12 on others (30 lines paid the
  network's fees): on 43dea2f the 12-filed lines were read at the HMO type's rate, so a denied 99213 was sized $60.92
  instead of the network's $76.15, and a 99213 paid $68.54 was no longer listed $7.61 short;
- the same product with 100 lines filed 12 at the network's fees: on 43dea2f they made the HMO type's 99213 rate the
  network's, and the product's 30 HMO visits paid the HMO schedule's $60.92 were listed as one routine-rate review, $456.90.

And the alias still serves what it is for: a class whose other lines are too few to judge (r3's test) and one whose other
lines show no rate of their own (spread over codes, under three lines each) are read at the plan's rate.

Everything is invented: payers, payer ids, plan names, group numbers, claim ids and amounts."""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.imap_r4_helpers import BASE, at_share, network, sbr03, world  # noqa: E402
from tests.test_plan_rates import claim, many, pcn, visit  # noqa: E402
from tests.test_sizes_and_rates import sv  # noqa: E402


@pytest.fixture(params=["file", "compact"])
def kind(request):
    return request.param


def test_a_payer_wide_product_name_is_not_read_at_an_837_groups_own_rate(tmp_path, kind):
    w = world(tmp_path, kind)
    network_product, group = "TEST NETWORK PPO", "G0000077"
    claims = network(1000, 100, cls=network_product) + network(5000, 10) + at_share(600, (10, 20, 10), 0.8, cls=network_product)
    w.remit(claims, "20260601", payer="ANTHEM", payer_id="ANTTEST")
    sbr03(w, range(600, 640), group)
    det = w.run(today="2026-06-15")
    # the network's lines stay in the payer group: the group pays a schedule of its own, they do not
    net_rgs = {det._rate_group(l) for l in det.lines if l.patient_control_number in (pcn(1000), pcn(1100), pcn(1200))}
    assert net_rgs == {BASE}, net_rgs
    # the group's lines are paid its own schedule: nothing is short
    got = [(r["signal"], r["shortfall_cents"]) for r in w.rows("signal IN ('SECOND_RATE', 'UNDERPAID_VS_OWN_RATE')")]
    assert got == [], got
    w.store.close()


def test_a_product_name_on_every_line_of_its_payer_is_never_read_at_an_837_groups_rate(tmp_path, kind):
    """The same with no claim outside the network product: its 300 network lines are the payer group's whole base, so
    there is nothing else to compare them with, but they are many and show rates of their own (the named-product pass
    could judge them). They stay the base: the group's 40 lines are paid its own schedule, nothing is short."""
    w = world(tmp_path, kind)
    network_product, group = "TEST NETWORK PPO", "G0000077"
    w.remit(network(1000, 100, cls=network_product) + at_share(600, (10, 20, 10), 0.8, cls=network_product),
            "20260601", payer="ANTHEM", payer_id="ANTTEST")
    sbr03(w, range(600, 640), group)
    det = w.run(today="2026-06-15")
    assert {det._rate_group(l) for l in det.lines if l.patient_control_number == pcn(1100)} == {BASE}
    got = [(r["signal"], r["shortfall_cents"]) for r in w.rows("signal IN ('SECOND_RATE', 'UNDERPAID_VS_OWN_RATE')")]
    assert got == [], got
    w.store.close()


def test_a_products_lines_filed_as_another_type_that_pay_the_network_keep_the_networks_rate(tmp_path, kind):
    w = world(tmp_path, kind)
    plan = "TEST PLAN ONE"
    claims = (network(1000, 100) + at_share(600, (4, 30, 4), 0.8, cls=plan, cfi="HM")
              + many(660, 6, "99213", "156.66", "42.64", cls=plan, cfi="HM")
              + at_share(2000, (10, 10, 10), 1.0, cls=plan, cfi="12")
              + [claim(2100, sv("99213", "156.66", "0.00", None, "1", "CAS*CO*16*156.66~"), "156.66", "0.00", cls=plan, cfi="12"),
                 visit(2101, "99213", "156.66", "68.54", cls=plan, cfi="12")])
    w.remit(claims, "20260601", payer="ANTHEM", payer_id="ANTTEST")
    w.run(today="2026-06-15")
    got = {r["patient_control_number"]: (r["signal"], r["expected_cents"], r["shortfall_cents"])
           for r in w.rows(f"patient_control_number IN ('{pcn(2100)}', '{pcn(2101)}')")}
    # the release and 7f80409: the network's $76.15, which the product's 30 lines filed 12 are paid
    assert got == {pcn(2100): ("DENIED_MISSING_INFO", 7615, 7615), pcn(2101): ("UNDERPAID_VS_OWN_RATE", 7615, 761)}, got
    w.store.close()


def test_network_lines_of_a_product_never_set_its_hmo_types_rate(tmp_path, kind):
    w = world(tmp_path, kind)
    plan = "TEST PLAN ONE"
    claims = (network(1000, 100) + at_share(600, (4, 30, 4), 0.8, cls=plan, cfi="HM")
              + many(660, 6, "99213", "156.66", "42.64", cls=plan, cfi="HM")
              + at_share(2000, (20, 60, 20), 1.0, cls=plan, cfi="12"))
    w.remit(claims, "20260601", payer="ANTHEM", payer_id="ANTTEST")
    w.run(today="2026-06-15")
    reviews = sorted((r["ev"]["key_parts"][6], len(r["ev"].get("claims") or []), r["shortfall_cents"])
                     for r in w.rows("signal = 'SECOND_RATE'"))
    # one review: the 6 visits at $42.64 against the HMO schedule's $60.92 (7f80409's answer). Not one of the 30 HMO visits
    # paid the HMO schedule's own amount
    assert reviews == [(4264, 6, 10968)], reviews
    w.store.close()


def test_a_class_whose_other_lines_show_no_rate_of_their_own_is_read_at_the_plans_rate(tmp_path, kind):
    """The alias stays where the named-product pass cannot judge the class's other lines: 12 lines of the plan with no 837
    on file, two each of six codes (no code with three lines at one amount, so no rate of their own). A denied 99213 of one
    of them is sized at the plan's $60.92, as the release before sized it, not at the network's $76.15."""
    w = world(tmp_path, kind)
    plan, group = "TEST PPO HRA", "G0000009"
    odd = (("11103", "60.00", "38.40"), ("17003", "20.00", "12.80"), ("11104", "160.00", "96.00"),
           ("11105", "60.00", "38.40"), ("99212", "110.00", "48.00"), ("99214", "223.65", "88.00"))
    others = []
    for j, (code, charge, fee) in enumerate(odd):
        others += many(800 + 2 * j, 2, code, charge, fee, cls=plan)
    claims = (network(100) + at_share(600, (4, 30, 4), 0.8, cls=plan) + others
              + [claim(840, sv("99213", "156.66", "0.00", None, "1", "CAS*CO*16*156.66~"), "156.66", "0.00", cls=plan)])
    w.remit(claims, "20260601", payer="ANTHEM", payer_id="ANTTEST")
    sbr03(w, range(600, 638), group)
    w.run(today="2026-06-15")
    got = [(r["signal"], r["expected_cents"]) for r in w.rows(f"patient_control_number = '{pcn(840)}'")]
    assert got == [("DENIED_MISSING_INFO", 6092)], got
    w.store.close()
