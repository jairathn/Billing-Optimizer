"""The insurer map's fix round 6: the claims of check 4's rates lens (on round 4, 94dc2f8), each a case a practice's own data
can make. Each is about the schedule a line's fees are read in, so a short payment is measured against the right rate and
a denial is sized at it.

1. A BlueCard claim is priced by the host plan's local contract, whatever the home plan's product type: a BlueCard member's
   HMO product is never read in the local plan's HMO type (insurer_key.local_type).
2. Decision 1: the named-product pass judged a class's other lines only where it compared them with the rest of the base
   on a code or more, or where they are most of the base. A class compared on nothing is read at its plan's rate (the
   alias), and its lines never set the network's rate for a code the network bills rarely.
3. Decision 3 within one family: a pooled 837 group with no line in another administrator's base keeps the plan's label,
   though the plan has a schedule of its own there (round 5's labels carried within a base; kept here as its guard).
4. Decision 5's merge: an 837 group read with its plan's other claims takes all its lines at home into the plan's
   schedule, those of no contract class and of the employer's other plans too.
5. Decision 5's siblings are the plan's own schedules only (an 837-only group read apart and the plan's other claims): a
   product type or a group the remittances name lends its rate to no plan's lines.
6. Decision 6 takes a large product out of its type only where its rates differ from the rest of the type: products that
   pay the type's one rate stay in it, with its small products, its thin codes and the lines that back its rates.

Built as tests/test_imap_r4_*.py build theirs (tests/imap_r4_helpers.py): an invented payer's network pays the network's
fees (the biopsy $112.74, the visit $76.15, the destruction $73.45); at 80 percent they are $90.19, $60.92 and $58.76.
Everything is invented: payers, payer ids, plan names, group numbers, claim ids and amounts. Both kinds of store (the rules
are the same code on both hosts)."""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.imap_r4_helpers import at_share, network, release_id, reviews, sbr03, world  # noqa: E402
from tests.test_plan_rates import claim, many, pcn, visit  # noqa: E402
from tests.test_sizes_and_rates import sv  # noqa: E402

ALPHA = "TEST HMO ALPHA"
PLAN, GROUP = "TEST PPO HRA", "G0000009"


@pytest.fixture(params=["file", "compact"])
def kind(request):
    return request.param


def _denied(i: int, code: str, charge: str, **kw) -> str:
    return claim(i, sv(code, charge, "0.00", None, "1", f"CAS*CO*16*{charge}~"), charge, "0.00", **kw)


def _got(w, *numbers) -> dict:
    return {r["patient_control_number"]: (r["signal"], r["expected_cents"], r["shortfall_cents"])
            for r in w.rows("patient_control_number IN (" + ", ".join(f"'{pcn(i)}'" for i in numbers) + ")")}


def _second_rates(w) -> list:
    return sorted((r["procedure_code"], r["ev"]["key_parts"][6], len(r["ev"].get("claims") or []), r["shortfall_cents"])
                  for r in w.rows("signal = 'SECOND_RATE'"))


# ------------------------------------------------------------------------------------------------ 1. BlueCard
def test_a_bluecard_hmo_claim_is_not_held_to_the_local_hmo_products_rate(tmp_path, kind):
    """The local HMO product pays 80 percent on 60 lines (the HMO type, read apart). Nine BlueCard claims of an
    out-of-state member's HMO plan are paid the local network's fees, as the host plan prices BlueCard claims; a tenth, a
    biopsy, is denied. Round 4 read the BlueCard lines in the local HMO type and sized the denial at its $90.19; the
    network's $112.74 is right (the release before sized it so: the BlueCard plan is too small to read apart)."""
    w = world(tmp_path, kind)
    bluecard = "GA TEST BLUE HMO"
    claims = (network(1000, 100) + at_share(600, (20, 20, 20), 0.8, cls=ALPHA, cfi="HM")
              + at_share(700, (3, 3, 3), 1.0, cls=bluecard, cfi="HM") + [_denied(790, "11102", "150.00", cls=bluecard, cfi="HM")])
    w.remit(claims, "20260601", payer="ANTHEM", payer_id="ANTTEST")
    det = w.run(today="2026-06-15")
    lob = {det.products[l.iprod].lob for l in det.lines if l.patient_control_number == pcn(700)}
    rgs = {det._rate_group(l) for l in det.lines if l.patient_control_number == pcn(700)}
    assert lob == {"bluecard"}, lob
    assert _got(w, 790) == {pcn(790): ("DENIED_MISSING_INFO", 11274, 11274)}, (rgs, _got(w, 790))
    w.store.close()


# ------------------------------------------------------------------------------------------------ 2. decision 1
def test_a_plans_lines_compared_on_no_code_never_set_the_networks_rate_for_it(tmp_path, kind):
    """The network bills the 99214 visit rarely (3 lines at $110.00). Group G0000009 (named only by the 837s) pays 80
    percent on 40 lines of plan TEST PPO HRA, a schedule of its own under the plan's label. The plan's 10 claims with no 837
    are all 99214 visits at the plan's $88.00: the pass had no 5 lines of the base's to compare them with. A network
    claim's 99214 is denied. Round 4 called the plan's lines judged, left them in the base, and their 10 of its 13 lines
    made the base's 99214 rate $88.00: the network's denial was sized at the plan's amount. They are read at the plan's
    rate, as the release before read them, and the denial is sized at the network's own $110.00."""
    w = world(tmp_path, kind)
    claims = (network(1000, 100) + many(400, 3, "99214", "223.65", "110.00")
              + at_share(600, (14, 14, 12), 0.8, cls=PLAN)
              + many(700, 10, "99214", "223.65", "88.00", cls=PLAN)
              + [_denied(790, "99214", "223.65")])
    w.remit(claims, "20260601", payer="ANTHEM", payer_id="ANTTEST")
    sbr03(w, range(600, 640), GROUP)
    det = w.run(today="2026-06-15")
    rgs = {n: det._rate_group(l) for l in det.lines for n in (600, 700, 400) if l.patient_control_number == pcn(n)}
    assert rgs[700] == rgs[600] != rgs[400], rgs           # the plan's other lines in the group's schedule, at the plan's rate
    assert _got(w, 790) == {pcn(790): ("DENIED_MISSING_INFO", 11000, 11000)}, (rgs, _got(w, 790))
    w.store.close()


# ------------------------------------------------------------------------------------------------ 3. decision 3
def test_a_pooled_group_with_no_line_in_another_base_keeps_the_plans_label(tmp_path, kind):
    """Plan TEST PPO HRA paid through UHC, every claim's 837 naming pooled group G0000123 (38 lines at 80 percent and 6
    visits at $42.64). At UMR the same plan has 46 claims with no 837 (85 percent), a schedule of its own under the plan's
    label. The group has no UMR claim, so its UHC review and the UMR schedule's reviews can never share a key. Round 4
    dropped the group's label all the same, and its UHC review took a new id for no reason of its own."""
    w = world(tmp_path, kind)
    group = "G0000123"
    w.remit(network(100, 40) + at_share(600, (4, 30, 4), 0.8, cls=PLAN) + many(660, 6, "99213", "156.66", "42.64", cls=PLAN),
            "20260601", payer="UNITED HEALTHCARE", payer_id="UHCTEST")
    w.remit(network(3100, 40) + at_share(3700, (10, 26, 10), 0.85, cls=PLAN), "20260601", payer="UMR", payer_id="UMRTEST")
    sbr03(w, list(range(600, 638)) + list(range(660, 666)), group, payer="UNITED HEALTHCARE")
    w.run(today="2026-06-15")
    got = sorted((r["finding_id"], r["shortfall_cents"]) for r in reviews(w))
    assert got == [(release_id(PLAN, base="UnitedHealthcare"), 10968)], (release_id(PLAN, base="UnitedHealthcare"), got)
    w.store.close()


# ------------------------------------------------------------------------------------------------ 4. decision 5's merge
def _merged(w, other_cls=None) -> None:
    """Group G0000009 (named only by the 837s) pays 80 percent on every claim: 26 lines of plan TEST PPO HRA and 11 other
    lines (no contract class, or `other_cls`): 8 visits, a biopsy and a destruction paid, a biopsy denied and a visit paid
    $50.00. The plan's 30 claims with no 837 pay the same 80 percent, so the group is read with its plan (decision 5)."""
    claims = (network(1000, 100)
              + at_share(600, (6, 14, 6), 0.8, cls=PLAN)
              + many(700, 8, "99213", "156.66", "60.92", cls=other_cls)
              + many(708, 1, "11102", "150.00", "90.19", cls=other_cls) + many(709, 1, "17000", "90.00", "58.76", cls=other_cls)
              + [_denied(790, "11102", "150.00", cls=other_cls)] + many(791, 1, "99213", "156.66", "50.00", cls=other_cls)
              + at_share(1600, (10, 10, 10), 0.8, cls=PLAN))
    w.remit(claims, "20260601", payer="ANTHEM", payer_id="ANTTEST")
    sbr03(w, list(range(600, 626)) + list(range(700, 710)) + [790, 791], GROUP)


@pytest.mark.parametrize("other_cls", [None, "TEST PPO BASIC"])
def test_a_merged_groups_other_lines_keep_the_groups_rate(tmp_path, kind, other_cls):
    """Round 4 read only the group's lines of its plan with the plan: its lines of no contract class (or of a second plan of
    the employer with no other claims, too few to read apart) fell to the payer's base, the denied biopsy was sized at the
    network's $112.74 and the $50.00 visit listed $26.15 short of $76.15. Read with the plan, as the whole group is: $90.19,
    and $10.92 short of the group's own $60.92."""
    w = world(tmp_path, kind)
    _merged(w, other_cls)
    det = w.run(today="2026-06-15")
    rgs = {det._rate_group(l) for l in det.lines if l.patient_control_number in (pcn(600), pcn(700), pcn(1600))}
    assert len(rgs) == 1 and "#plan:" in next(iter(rgs)), rgs       # one schedule: the plan's
    assert _got(w, 790, 791) == {pcn(790): ("DENIED_MISSING_INFO", 9019, 9019),
                                 pcn(791): ("UNDERPAID_VS_OWN_RATE", 6092, 1092)}, (rgs, _got(w, 790, 791))
    w.store.close()


def test_a_merged_groups_visits_of_no_contract_class_are_no_routine_rate_review(tmp_path, kind):
    """The group's lines of no contract class also hold 6 visits of 99214 at $88.00, its own amount for the code (80 percent
    of the network's $110.00, which 20 network visits show). Round 4 put them in the base, where nothing explains the amount:
    one routine-rate review, $132.00. In the plan's schedule they are its 99214 rate: nothing is short."""
    w = world(tmp_path, kind)
    _merged(w)
    w.remit(many(400, 20, "99214", "223.65", "110.00") + many(720, 6, "99214", "223.65", "88.00"), "20260602",
            payer="ANTHEM", payer_id="ANTTEST")
    sbr03(w, range(720, 726), GROUP)
    w.run(today="2026-06-15")
    assert _second_rates(w) == [], _second_rates(w)
    w.store.close()


def test_a_merged_groups_lines_of_a_second_plan_are_not_held_to_that_plans_other_rate(tmp_path, kind):
    """The group's lines carry two of the employer's plans: 25 of TEST PPO HRA and 15 of TEST PPO PLUS (9 visits), all at
    the group's 80 percent. The PPO HRA's 30 claims with no 837 pay the same 80 percent (the group is read with it); the
    PPO PLUS's 40 claims with no 837 pay 90 percent, a schedule of their own. Round 4 put the group's PPO PLUS lines in that
    schedule and listed its 9 visits as one routine-rate review, $68.58, though the group paid them its own rate."""
    w = world(tmp_path, kind)
    plus = "TEST PPO PLUS"
    claims = (network(1000, 100)
              + at_share(600, (8, 9, 8), 0.8, cls=PLAN) + at_share(640, (3, 9, 3), 0.8, cls=plus)
              + at_share(1600, (10, 10, 10), 0.8, cls=PLAN)
              + at_share(1700, (13, 14, 13), 0.9, cls=plus))
    w.remit(claims, "20260601", payer="ANTHEM", payer_id="ANTTEST")
    sbr03(w, list(range(600, 625)) + list(range(640, 655)), GROUP)
    det = w.run(today="2026-06-15")
    rgs = {n: det._rate_group(l) for l in det.lines for n in (600, 640, 1700) if l.patient_control_number == pcn(n)}
    short = [(r["patient_control_number"], r["shortfall_cents"]) for r in w.rows("signal = 'UNDERPAID_VS_OWN_RATE'")]
    assert (_second_rates(w), short) == ([], []), (rgs, _second_rates(w), short)
    assert rgs[640] == rgs[600] != rgs[1700], rgs
    w.store.close()


def test_a_merged_groups_lines_at_another_administrator_stay_in_that_base(tmp_path, kind):
    """The other side: a pooled group (its 837s name it at UHC and at UMR) read with its plan at home (UHC: 30 lines at 80
    percent, and the plan's 30 claims with no 837 at the same 80 percent). Its 15 UMR lines pay 85 percent, the plan's UMR
    schedule. Only its lines at home join the UHC plan's schedule: a denied UMR biopsy of the group is sized at the UMR
    schedule's $95.83, not at the UHC plan's $90.19 (a schedule is read within one rate base, decision 3)."""
    w = world(tmp_path, kind)
    group = "G0000321"
    w.remit(network(100, 40) + at_share(600, (10, 10, 10), 0.8, cls=PLAN) + at_share(1600, (10, 10, 10), 0.8, cls=PLAN),
            "20260601", payer="UNITED HEALTHCARE", payer_id="UHCTEST")
    w.remit(network(3100, 40) + at_share(3600, (5, 5, 5), 0.85, cls=PLAN) + [_denied(3690, "11102", "150.00", cls=PLAN)],
            "20260601", payer="UMR", payer_id="UMRTEST")
    sbr03(w, range(600, 630), group, payer="UNITED HEALTHCARE")
    sbr03(w, list(range(3600, 3615)) + [3690], group, payer="UMR")
    det = w.run(today="2026-06-15")
    rgs = {n: det._rate_group(l) for l in det.lines for n in (600, 1600, 3600) if l.patient_control_number == pcn(n)}
    assert rgs[600] == rgs[1600] != rgs[3600] and rgs[3600].startswith("UMR"), rgs
    assert _got(w, 3690) == {pcn(3690): ("DENIED_MISSING_INFO", 9583, 9583)}, (rgs, _got(w, 3690))
    w.store.close()


# ------------------------------------------------------------------------------------------------ 5. decision 5's siblings
def test_a_plans_line_is_not_sized_at_the_hmo_types_rate_of_other_products(tmp_path, kind):
    """The HMO type (two small HMO products and 6 HM-filed lines of plan TEST PLAN ONE, 24 lines, all at 70 percent) is
    read apart. The plan's 22 lines filed 12 pay 105 percent of the network's biopsy and visit: a schedule of their own,
    which shows two destructions only, no rate. Round 4 counted the HMO type among the plan's schedules (it holds the
    plan's HM-filed lines) and sized a denied destruction filed 12 at the type's $51.41, other products' rate, 30 percent
    below the network's, for a plan paying 5 percent above it. The payer's other plans' rate sizes it, the network's
    $73.45, as before."""
    w = world(tmp_path, kind)
    plan = "TEST PLAN ONE"
    claims = (network(1000, 100)
              + at_share(600, (3, 3, 3), 0.7, cls="TEST HMO XONE", cfi="HM") + at_share(620, (3, 3, 3), 0.7, cls="TEST HMO XTWO", cfi="HM")
              + at_share(640, (2, 2, 2), 0.7, cls=plan, cfi="HM")
              + at_share(700, (10, 10, 2), 1.05, cls=plan, cfi="12")
              + [_denied(790, "17000", "90.00", cls=plan, cfi="12")])
    w.remit(claims, "20260601", payer="ANTHEM", payer_id="ANTTEST")
    det = w.run(today="2026-06-15")
    rgs = sorted({det._rate_group(l) for l in det.lines if l.patient_control_number in (pcn(600), pcn(640), pcn(700))})
    assert len(rgs) == 2, rgs                                  # the HMO type, and the plan's lines filed 12
    assert _got(w, 790) == {pcn(790): ("DENIED_MISSING_INFO", 7345, 7345)}, (rgs, _got(w, 790))
    w.store.close()


def test_a_plans_line_is_not_sized_at_a_named_employer_groups_rate(tmp_path, kind):
    """An employer group the remittances name (REF*1L on all its 30 lines) pays 120 percent of the network's fees on the
    plan's product; the plan's 20 other claims pay 80 percent of the biopsy and the visit (a schedule of their own) and show
    no destruction. Round 4 sized a denied destruction of the plan's other claims at the named group's $88.14. A named group
    is its employer's own contract, no part of the plan: the payer's other plans' rate sizes it, the network's $73.45."""
    w = world(tmp_path, kind)
    plan = "TEST PLAN ONE"
    claims = (network(1000, 100)
              + at_share(600, (10, 10, 10), 1.2, cls=plan, group="G0000777")
              + at_share(700, (10, 10, 0), 0.8, cls=plan)
              + [_denied(790, "17000", "90.00", cls=plan)])
    w.remit(claims, "20260601", payer="ANTHEM", payer_id="ANTTEST")
    det = w.run(today="2026-06-15")
    rgs = sorted({det._rate_group(l) for l in det.lines if l.patient_control_number in (pcn(600), pcn(700))})
    assert len(rgs) == 2, rgs
    assert _got(w, 790) == {pcn(790): ("DENIED_MISSING_INFO", 7345, 7345)}, (rgs, _got(w, 790))
    w.store.close()


# ------------------------------------------------------------------------------------------------ 6. decision 6
def test_a_products_hm_lines_keep_the_hmo_rate_beside_another_hmo_product_paying_it(tmp_path, kind):
    """Round 4's own case (tests/test_imap_r4_alias_network_lines.py): plan TEST PLAN ONE filed HM on 44 lines (80 percent,
    6 visits at $42.64) and 12 on 32 (the network's fees, a 99213 denied, one paid $68.54), here beside a second HMO
    product paying the same 80 percent on 60 lines. Round 4 took both out of the HMO type, the plan's HM lines met its lines
    filed 12 in the named-product pass and were read in the base: its 6 visits were listed against the network's $76.15
    ($201.06). They stay in the type: one review against its $60.92, $109.68, and the lines filed 12 keep the network's."""
    w = world(tmp_path, kind)
    plan = "TEST PLAN ONE"
    claims = (network(1000, 100) + at_share(600, (4, 30, 4), 0.8, cls=plan, cfi="HM")
              + many(660, 6, "99213", "156.66", "42.64", cls=plan, cfi="HM")
              + at_share(2000, (10, 10, 10), 1.0, cls=plan, cfi="12")
              + [_denied(2100, "99213", "156.66", cls=plan, cfi="12"), visit(2101, "99213", "156.66", "68.54", cls=plan, cfi="12")]
              + at_share(3000, (20, 20, 20), 0.8, cls=ALPHA, cfi="HM"))
    w.remit(claims, "20260601", payer="ANTHEM", payer_id="ANTTEST")
    det = w.run(today="2026-06-15")
    rgs = {n: det._rate_group(l) for l in det.lines for n in (600, 2000, 3000) if l.patient_control_number == pcn(n)}
    assert rgs[600] == rgs[3000] != rgs[2000], rgs
    assert _got(w, 2100, 2101) == {pcn(2100): ("DENIED_MISSING_INFO", 7615, 7615),
                                   pcn(2101): ("UNDERPAID_VS_OWN_RATE", 7615, 761)}, _got(w, 2100, 2101)
    assert _second_rates(w) == [("99213", 4264, 6, 10968)], (rgs, _second_rates(w))
    w.store.close()


def _hmo(w, *products) -> None:
    w.remit(network(1000, 100) + [x for p in products for x in p], "20260601", payer="ANTHEM", payer_id="ANTTEST")


def test_a_second_hmo_product_paying_the_types_rate_is_sized_by_it_not_by_the_network(tmp_path, kind):
    """Product A: 60 lines at 80 percent. Product B: 10 lines at 80 percent (8 visits, a biopsy, a destruction), a rate of
    its own on the visit only, so the named-product pass cannot read it apart. Round 4 took both out of the HMO type and B's
    lines fell to the payer's base: its denied biopsy sized $112.74, its $50.00 visit $26.15 short of the network's $76.15.
    In the type: $90.19, and $10.92 short of $60.92."""
    w = world(tmp_path, kind)
    b = "TEST HMO BETA"
    _hmo(w, at_share(600, (20, 20, 20), 0.8, cls=ALPHA, cfi="HM"),
         many(700, 8, "99213", "156.66", "60.92", cls=b, cfi="HM") + many(708, 1, "11102", "150.00", "90.19", cls=b, cfi="HM")
         + many(709, 1, "17000", "90.00", "58.76", cls=b, cfi="HM"),
         [_denied(790, "11102", "150.00", cls=b, cfi="HM")] + many(791, 1, "99213", "156.66", "50.00", cls=b, cfi="HM"))
    w.run(today="2026-06-15")
    assert _got(w, 790, 791) == {pcn(790): ("DENIED_MISSING_INFO", 9019, 9019),
                                 pcn(791): ("UNDERPAID_VS_OWN_RATE", 6092, 1092)}, _got(w, 790, 791)
    w.store.close()


def test_small_hmo_products_keep_the_types_rate_beside_two_large_ones(tmp_path, kind):
    """Three small HMO products (3 visits each: 9 lines, too few for a type alone) beside two large ones paying the same 80
    percent. Round 4 took the large ones out, the type kept 9 lines and was not read apart, and a small product's denied
    visit was sized at the network's $76.15. In the type: $60.92."""
    w = world(tmp_path, kind)
    smalls = []
    for j, name in enumerate(("TEST HMO SMALL ONE", "TEST HMO SMALL TWO", "TEST HMO SMALL THREE")):
        smalls += many(800 + 3 * j, 3, "99213", "156.66", "60.92", cls=name, cfi="HM")
    _hmo(w, at_share(600, (20, 20, 20), 0.8, cls=ALPHA, cfi="HM"), at_share(700, (20, 20, 20), 0.8, cls="TEST HMO BETA", cfi="HM"),
         smalls, [_denied(890, "99213", "156.66", cls="TEST HMO SMALL ONE", cfi="HM")])
    w.run(today="2026-06-15")
    assert _got(w, 890) == {pcn(890): ("DENIED_MISSING_INFO", 6092, 6092)}, _got(w, 890)
    w.store.close()


def test_a_large_products_thin_code_keeps_the_types_rate(tmp_path, kind):
    """A and B: 20 visits and 20 destructions each at 80 percent; the biopsy 3 times in A and twice in B (5 in the type, a
    rate of the type's: $90.19). Round 4 read A and B each on its own schedule, neither had 5 biopsies, and A's denied
    biopsy was sized at the network's $112.74. In the type: $90.19."""
    w = world(tmp_path, kind)
    b = "TEST HMO BETA"
    _hmo(w, many(600, 20, "99213", "156.66", "60.92", cls=ALPHA, cfi="HM") + many(620, 20, "17000", "90.00", "58.76", cls=ALPHA, cfi="HM")
         + many(640, 3, "11102", "150.00", "90.19", cls=ALPHA, cfi="HM"),
         many(700, 20, "99213", "156.66", "60.92", cls=b, cfi="HM") + many(720, 20, "17000", "90.00", "58.76", cls=b, cfi="HM")
         + many(740, 2, "11102", "150.00", "90.19", cls=b, cfi="HM"),
         [_denied(790, "11102", "150.00", cls=ALPHA, cfi="HM")])
    w.run(today="2026-06-15")
    assert _got(w, 790) == {pcn(790): ("DENIED_MISSING_INFO", 9019, 9019)}, _got(w, 790)
    w.store.close()


def test_a_routine_lower_amount_backed_by_the_type_is_still_listed(tmp_path, kind):
    """A: 5 biopsies, 12 visits at $60.92 and 6 at $42.64, 5 destructions; B: 5, 10 and 5. All at 80 percent. Read apart,
    A's visit rate rested on its own 18 lines, fewer than the 20 a routine-rate review needs, and A's 6 visits at $42.64
    were not listed. In the type the rate rests on 28 lines: one review, 6 x $18.28 = $109.68."""
    w = world(tmp_path, kind)
    _hmo(w, at_share(600, (5, 12, 5), 0.8, cls=ALPHA, cfi="HM") + many(660, 6, "99213", "156.66", "42.64", cls=ALPHA, cfi="HM"),
         at_share(700, (5, 10, 5), 0.8, cls="TEST HMO BETA", cfi="HM"))
    w.run(today="2026-06-15")
    assert _second_rates(w) == [("99213", 4264, 6, 10968)], _second_rates(w)
    w.store.close()
