"""
Short payments from 3 percent and $1, and only where nothing else paid the rest.

The owner's decisions of 22 Dec 2026: list payments 3 to 5 percent under what the payer usually allows ("Yes but make sure 100%
they haven't been paid elsewhere like patient portion secondary insurance etc"), and leave no small amount out ("chasing even $1 is
worth it"; under a dollar is rounding). The lists left out everything under 5 percent or $2 until then, and the weekly self-audit
counted from 3 percent and $2.

- The cutoffs, in the lists and in the audit: 3 percent and $1 of the payer's usual amount.
- Paid elsewhere: another insurer's 835 that brings the money on the service to its usual amount closes the item
  (states: paid_in_full_835s, new), as EMA's figures do where the insurers and the patient together paid it (paid_in_full_ema), and
  as a later payment of the same payer does. A second payer that paid only the share left to it, or EMA's line closed by a
  write-down, proves nothing: the item stays.
- From 3 to 5 percent, or $1 to $2, a payment is short only where the price it is held to is certain (the review of 22 Dec 2026):
  the practice gains few of them, and one wrong item is worse than one missed. A plan that pays a few percent less than its
  payer's other plans is no schedule of its own (that starts at 5 percent and $2, detect.PLAN_GAP): its own lower price excuses
  the lines at that price, and its really short payments stay listed. What is left out is counted with its dollars.
- The audit counts a line of a plan with a price list of its own apart (own_prices) where nothing on file proves that plan's
  price for the code.

Everything here is invented: payers, plans, claim ids, patients and amounts. The tests run on the server's file store, the compact
in-memory store and (the audit's and EMA's) that store's image saved and opened again.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import selfcheck as sc, states, story  # noqa: E402
from remitwatch.mpfs import medicare_amount  # noqa: E402
from tests import ema_fixtures as F  # noqa: E402
from tests.limits import every_limit_confirmed
from tests.test_audit_money_rules import OTHER, SP_PAID, SP_SVC, _paid_line, _short_gaps, kind  # noqa: E402,F401
from tests.test_audit_more_short_payments import (EXC_RATE, LES, LES_CHARGE, _day, _first, _key, _rate as _payer_rate, _rates,  # noqa: E402
                                                  _second, _short, _visit)
from tests.test_detect_second_payer_more import _env, late, patient_paid, w  # noqa: E402,F401
from tests.test_ema_wiring import adj, charge, pay, remit  # noqa: E402
from tests.test_plan_rates import claim, many, visit  # noqa: E402
from tests.test_selfcheck import add_item, remit as remit_line  # noqa: E402
from tests.test_sizes_and_rates import World, sv  # noqa: E402

D = dt.date
P = F.PAYERS
SVC, TODAY = "2026-03-02", "2026-05-20"
BCBS, CIGNA = "BLUE CROSS TEST", "CIGNA TEST PLAN"
SHORT = "signal = 'UNDERPAID_VS_OWN_RATE' AND COALESCE(stale, 0) = 0"
RATE_ITEMS = "signal IN ('UNDERPAID_VS_OWN_RATE', 'SECOND_RATE', 'MPPR_EXCESS', 'PROVIDER_RATE_GAP', 'OLD_FEE_SCHEDULE')"


# ============================================================================================ the lists: the cutoffs
@pytest.mark.parametrize("store_kind", ["file", "compact"])
@pytest.mark.parametrize("usual,allowed,short", [
    ("94.00", "90.00", 400),        # 4.3 percent: under the 5 percent of before
    ("94.00", "91.18", 282),        # 3 percent to the cent
    ("94.00", "91.19", None),       # under it
    ("25.00", "23.80", 120),        # 4.8 percent and $1.20: under the $2 of before too
    ("25.00", "24.00", 100),        # $1 to the cent
    ("25.00", "24.01", None),       # 99 cents: rounding
    ("25.00", "22.50", 250),        # what the lists held before
])
def test_a_payment_three_percent_and_a_dollar_short_is_listed(tmp_path, store_kind, usual, allowed, short):
    """Forty visits allowed the payer's usual amount and one allowed less: an item of the difference from 3 percent and $1 of
    it, none under either."""
    w = World(tmp_path, store_kind)
    w.remit(many(100, 40, "99213", "156.00", usual) + [visit(1, "99213", "156.00", allowed)], "20260415")
    w.run(TODAY)
    got = [(r["patient_control_number"], r["shortfall_cents"], r["expected_cents"], r["work_state"]) for r in w.rows(SHORT)]
    assert got == ([("CB0000001C017", short, round(float(usual) * 100), "work_now")] if short else []), got


def _counted(det, name: str) -> tuple:
    """(lines, cents) of one of the run's counts of what a rule left out."""
    return det.ema_counts.get(name, 0), det.ema_counts.get(f"{name}_cents", 0)


@pytest.mark.parametrize("store_kind", ["file", "compact"])
def test_a_plans_own_price_three_to_five_percent_lower_is_never_a_short_payment(tmp_path, store_kind):
    """An employer plan allows 99213 at $90.50 (twenty-five visits) and 99214 at $125.50 (twelve), where its payer's other plans
    allow $94.00 and $130.00: 3.7 and 3.5 percent lower, the plan's own prices. None of those visits is an item, and what
    they fall short by is counted. One of its visits allowed $86.80 is 7.7 percent short of the usual amount: that one is."""
    w = World(tmp_path, store_kind)
    own = dict(group="TESTGRP77")
    w.remit(many(100, 40, "99213", "156.00", "94.00") + many(200, 40, "99214", "220.00", "130.00")
            + many(300, 25, "99213", "156.00", "90.50", **own) + many(400, 12, "99214", "220.00", "125.50", **own)
            + [visit(1, "99213", "156.00", "86.80", **own)], "20260415")
    det = w.run(TODAY)
    got = [(r["signal"], r["patient_control_number"], r["shortfall_cents"], r["expected_cents"]) for r in w.rows(RATE_ITEMS)]
    assert got == [("UNDERPAID_VS_OWN_RATE", "CB0000001C017", 720, 9400)], got
    assert _counted(det, "small_short_plan_price") == (37, 25 * 350 + 12 * 450), dict(det.ema_counts)


@pytest.mark.parametrize("store_kind", ["file", "compact"])
def test_a_plans_own_price_a_dollar_or_two_lower_is_never_a_short_payment(tmp_path, store_kind):
    """The same on two small codes: the employer plan allows $23.50 and $28.50 where its payer's other plans allow $25.00 and
    $30.00. $1.50 is over the $1 a short payment starts at, and it is the plan's own price. One of its visits allowed $22.30 is
    $2.70 short, 10.8 percent: that one is listed."""
    w = World(tmp_path, store_kind)
    own = dict(group="TESTGRP77")
    w.remit(many(100, 40, "99211", "60.00", "25.00") + many(200, 40, "17003", "75.00", "30.00")
            + many(300, 25, "99211", "60.00", "23.50", **own) + many(400, 12, "17003", "75.00", "28.50", **own)
            + [visit(1, "99211", "60.00", "22.30", **own)], "20260415")
    det = w.run(TODAY)
    got = [(r["signal"], r["patient_control_number"], r["shortfall_cents"], r["expected_cents"]) for r in w.rows(RATE_ITEMS)]
    assert got == [("UNDERPAID_VS_OWN_RATE", "CB0000001C017", 270, 2500)], got
    assert _counted(det, "small_short_plan_price") == (37, 37 * 150), dict(det.ema_counts)


@pytest.mark.parametrize("under,votes", [(200, (0, 2)), (199, (0, 0)), (100, (0, 0)), (10, (2, 0))])
def test_a_schedule_of_its_own_differs_by_five_percent_and_two_dollars(under, votes):
    """Two codes at $25.00 and $30.00 on the payer's other lines: a price $2 lower on each is another schedule's (5 percent of it
    too), $1.99 or $1 says nothing either way, 10 cents is the same price. (Read apart from $1 and 3 percent, a plan a few percent
    lower was a schedule of its own with no price for its other codes, and its really short payments left the lists.)"""
    from collections import Counter
    from remitwatch import detect
    other = {("2026", "99211", "office"): Counter({2500: 20}), ("2026", "36415", "office"): Counter({3000: 20})}
    mine = {("2026", "99211", "office"): (2500 - under, 12), ("2026", "36415", "office"): (3000 - under, 12)}
    assert detect._rate_votes(mine, other) == votes
    assert detect._rates_differ(mine, other) == (votes == (0, 2))


@pytest.mark.parametrize("store_kind", ["file", "compact"])
def test_a_plan_a_few_percent_lower_keeps_its_really_short_payments_listed(tmp_path, store_kind):
    """The payer's usual amounts are $94.00 (99213), $130.00 (99214), $70.00 (17000), $110.00 (11102) and $640.00 (17311). An employer
    plan allowed four visits $90.50 and four $126.00, and a destruction and a biopsy the usual amounts; then it allowed a Mohs
    $320.00, a biopsy $60.00, a visit $60.00 and a destruction $30.00. All four are short and all four are listed. (Read apart for
    its two lower prices, the plan showed none for three of the codes, and those left the lists without a word.)"""
    w = World(tmp_path, store_kind)
    own = dict(group="TESTGRP77")
    usual = (("99213", "156.00", "94.00"), ("99214", "220.00", "130.00"), ("17000", "120.00", "70.00"), ("11102", "200.00", "110.00"),
             ("17311", "1500.00", "640.00"))
    w.remit([x for i, (code, billed, amount) in enumerate(usual) for x in many(1000 + 100 * i, 40, code, billed, amount)]
            + many(300, 4, "99213", "156.00", "90.50", **own) + many(310, 4, "99214", "220.00", "126.00", **own)
            + many(320, 1, "17000", "120.00", "70.00", **own) + many(330, 1, "11102", "200.00", "110.00", **own)
            + [visit(1, "17311", "1500.00", "320.00", **own), visit(2, "11102", "200.00", "60.00", **own),
               visit(3, "99213", "156.00", "60.00", **own), visit(4, "17000", "120.00", "30.00", **own)], "20260415")
    w.run(TODAY)
    got = sorted((r["patient_control_number"], r["shortfall_cents"], r["expected_cents"]) for r in w.rows(RATE_ITEMS))
    assert got == [("CB0000001C017", 32000, 64000), ("CB0000002C017", 5000, 11000), ("CB0000003C017", 3400, 9400),
                   ("CB0000004C017", 4000, 7000)], got


PLANS_OTHERS = {
    # case: (the plan's other bills [(code, charge, allowed, how many)], the short payments listed at $3.50)
    "no_other_bill": ([], 1),
    "its_other_visits_at_the_usual_amount": ([("99213", "156.00", "94.00", 3)], 1),
    "another_visit_at_the_same_amount": ([("99213", "156.00", "90.50", 1)], 0),
    "its_other_visits_at_a_lower_price": ([("99213", "156.00", "90.25", 3)], 0),
    "its_other_codes_a_few_percent_lower": ([("99214", "220.00", "125.50", 3)], 0),
    "its_other_codes_at_the_usual_amount": ([("99214", "220.00", "130.00", 3)], 1),
    "two_slips_of_eight_visits": ([("99213", "156.00", "94.00", 6), ("99213", "156.00", "90.50", 1)], 2),
}


@pytest.mark.parametrize("plan", [dict(group="TESTGRP77"), dict(cls="TESTCLASS7")], ids=["group_number", "contract_class"])
@pytest.mark.parametrize("case", sorted(PLANS_OTHERS))
@pytest.mark.parametrize("store_kind", ["file", "compact"])
def test_a_small_difference_is_listed_only_where_the_plan_does_not_say_otherwise(tmp_path, store_kind, case, plan):
    """One visit allowed $90.50 of the payer's usual $94.00: $3.50, 3.7 percent. It is an item unless the visit's own plan (its
    group number or its contract class) shows a price of its own: another visit at that amount, other visits at a lower one, or its
    other codes a few percent under the usual amounts. Two slips in a plan that mostly pays the usual amount are both listed. A plan
    with a contract class of its own and no other payment has no price anyone knows (24 Dec 2026, the hand read): counted by that name."""
    from remitwatch.plan_price import NO_PRICE
    w = World(tmp_path, store_kind)
    others, listed = PLANS_OTHERS[case]
    unknown = case == "no_other_bill" and "cls" in plan
    listed = 0 if unknown else listed
    w.remit(many(100, 40, "99213", "156.00", "94.00") + many(200, 40, "99214", "220.00", "130.00")
            + [x for i, (code, billed, amount, n) in enumerate(others) for x in many(300 + 10 * i, n, code, billed, amount, **plan)]
            + [visit(1, "99213", "156.00", "90.50", **plan)], "20260415")
    det = w.run(TODAY)
    got = [(r["signal"], r["shortfall_cents"], r["expected_cents"]) for r in w.rows(RATE_ITEMS)]
    assert got == [("UNDERPAID_VS_OWN_RATE", 350, 9400)] * listed, (case, got)
    left = det.ema_counts.get(NO_PRICE if unknown else "small_short_plan_price", 0)
    assert (left > 0) == (listed == 0), (case, dict(det.ema_counts))


@pytest.mark.parametrize("store_kind", ["file", "compact"])
def test_a_review_whose_every_line_is_its_plans_price_leaves_by_name(tmp_path, store_kind):
    """Five employers' visits, one each, allowed $90.50 of the usual $94.00: one review, as each of five lines at one amount.
    A month later each employer shows two more visits at $90.50: it is what those plans pay. The review leaves the list by that
    reason, so the self-check raises no alarm, and the visits are counted with their dollars."""
    w = World(tmp_path, store_kind)
    w.remit(many(1000, 40, "99213", "156.00", "94.00") + [visit(i, "99213", "156.00", "90.50", group=f"TESTGRP{i}") for i in range(1, 6)],
            "20260415")
    w.run(TODAY)
    assert [(r["signal"], r["shortfall_cents"]) for r in w.rows()] == [("SECOND_RATE", 1750)]
    w.remit([visit(10 * i + n, "99213", "156.00", "90.50", group=f"TESTGRP{i}") for i in range(1, 6) for n in range(2)], "20260518")
    det = w.run("2026-06-21")
    assert w.rows() == []
    assert _counted(det, "small_short_plan_price") == (15, 5250), dict(det.ema_counts)
    check = next(c for c in det.selfcheck["checks"] if c["id"] == "vanished")
    assert check["status"] == "ok", check


@pytest.mark.parametrize("doubtful,certain", [(2, 4), (5, 1), (0, 4), (2, 2)])
@pytest.mark.parametrize("store_kind", ["file", "compact"])
def test_an_amount_the_payer_uses_routinely_is_one_question_however_many_visits_are_in_doubt(tmp_path, store_kind, doubtful, certain):
    """The payer allowed 99213 $94.00 on forty visits and $90.50 on six. Two of the six are an employer plan's, whose own price that
    may be: counted, not listed. The other four are one question to the payer, never four appeals of $3.50: it used the amount six
    times. So with one visit left of six. Four visits at the amount in all, doubtful ones counted, are four items of their own."""
    w = World(tmp_path, store_kind)
    w.remit(many(100, 40, "99213", "156.00", "94.00") + many(300, doubtful, "99213", "156.00", "90.50", group="TESTGRP77")
            + many(1, certain, "99213", "156.00", "90.50"), "20260415")
    det = w.run(TODAY)
    got = [(r["signal"], r["shortfall_cents"]) for r in w.rows(RATE_ITEMS)]
    routine = doubtful + certain >= 5
    assert got == ([("SECOND_RATE", 350 * certain)] if routine else [("UNDERPAID_VS_OWN_RATE", 350)] * certain), got
    assert _counted(det, "small_short_plan_price") == (doubtful, 350 * doubtful), dict(det.ema_counts)
    if routine:
        ev = json.loads(w.rows()[0]["evidence"])
        assert (ev["lines"], ev["payer_lines_at_this_amount"]) == (certain, 6)
        assert f"on 6 lines in all. {doubtful} of them may be" in ev["note"], ev["note"]


@pytest.mark.parametrize("store_kind", ["file", "compact"])
def test_a_review_whose_only_certain_visit_is_paid_up_leaves_the_lists(tmp_path, store_kind):
    """Five of the six visits allowed $90.50 are in doubt and one is not: one question of $3.50. Another insurer then paid that one
    up: nothing is left to ask, and the review leaves by name."""
    from tests import test_sizes_and_rates as SR
    w = World(tmp_path, store_kind)
    w.remit(many(100, 40, "99213", "156.00", "94.00") + many(300, 5, "99213", "156.00", "90.50", group="TESTGRP77")
            + many(1, 1, "99213", "156.00", "90.50"), "20260415")
    w.run(TODAY)
    was = w.one("signal='SECOND_RATE'")
    assert was["shortfall_cents"] == 350
    w.remit([SR.clm("CB0000001C017", "2", "156.00", "3.50", sv("99213", "156.00", "3.50", cas="CAS*OA*23*152.50~"), i=1)],
            "20260518", payer="CIGNA TEST PLAN", payer_id="CIGTEST")
    det = w.run("2026-05-25")
    assert [(r["signal"], r["work_state"], r["state_rule"]) for r in w.rows(RATE_ITEMS)] == [
        ("UNDERPAID_VS_OWN_RATE", "done", "paid_in_full_835s")]
    assert det.retired.get(was["finding_id"]) == "review_paid_up"
    assert next(c for c in det.selfcheck["checks"] if c["id"] == "vanished")["status"] == "ok"


@pytest.mark.parametrize("store_kind", ["file", "compact"])
def test_a_short_payment_leaves_by_name_once_its_payer_shows_no_clear_usual_amount(tmp_path, store_kind):
    """The payer allows most visits $94.00, six $85.00 and three others $70.00, $71.00 and $72.00: a question of $54.00 and three items. Then
    forty more visits come in at $99.00, and no amount is what it pays on most of them any more: nothing says those payments were short. The
    question and two of the items leave by that name, never as items that vanished. The one a person started is kept on the list."""
    from remitwatch import actions
    w = World(tmp_path, store_kind)
    w.remit(many(100, 40, "99213", "156.00", "94.00") + many(300, 6, "99213", "156.00", "85.00")
            + [visit(1, "99213", "156.00", "70.00"), visit(2, "99213", "156.00", "71.00"), visit(3, "99213", "156.00", "72.00")], "20260415")
    w.run(TODAY)
    was = {(r["signal"], r["shortfall_cents"]): r["finding_id"] for r in w.rows(RATE_ITEMS)}
    assert set(was) == {("SECOND_RATE", 5400), ("UNDERPAID_VS_OWN_RATE", 2400), ("UNDERPAID_VS_OWN_RATE", 2300), ("UNDERPAID_VS_OWN_RATE", 2200)}
    actions.apply_status(w.store.conn, was[("UNDERPAID_VS_OWN_RATE", 2300)], "in_progress", notes="invented note", at="2026-05-20T15:00:00+00:00")
    w.store.conn.commit()
    w.remit(many(500, 40, "99213", "156.00", "99.00"), "20260418")
    det = w.run("2026-05-25")
    left = [k for k, f in was.items() if det.retired.get(f) == "no_clear_usual_price"]
    assert set(left) >= {("SECOND_RATE", 5400), ("UNDERPAID_VS_OWN_RATE", 2400), ("UNDERPAID_VS_OWN_RATE", 2200)}, (left, dict(det.ema_counts))
    mine = [was[("UNDERPAID_VS_OWN_RATE", 2300)]]
    assert [r["finding_id"] for r in w.rows(RATE_ITEMS)] == mine
    # (work a person began is never dropped by a rule: the self-check keeps it, and only it)
    assert next(c for c in det.selfcheck["checks"] if c["id"] == "vanished")["examples"] == mine
    assert [r[0] for r in w.store.conn.execute("SELECT finding_id FROM finding_events WHERE kind = 'kept_by_selfcheck'")] == mine
    # nothing of it was listed: a payer with no clear usual amount leaves nothing to count
    assert det.ema_counts["no_clear_usual_price"] == 9


@pytest.mark.parametrize("store_kind", ["file", "compact"])
def test_what_a_plan_with_no_price_for_a_code_leaves_out_is_counted_and_leaves_by_name(tmp_path, store_kind):
    """An employer plan's destruction was allowed $50.00 of the payer's usual $70.00, and one done second on a claim $14.00 where a
    second procedure is worth $35.00: two items. Then twelve visits of the plan come in at prices far below its payer's ($80.00 of
    $94.00, $110.00 of $130.00): it pays a schedule of its own and shows no price for 17000, so neither item stays. Both leave by a
    named rule with their dollars counted, and the check for items that vanish stays quiet. One a person started stays."""
    from remitwatch import actions
    w = World(tmp_path, store_kind)
    own = dict(group="TESTGRP77")
    usual = (("99213", "156.00", "94.00"), ("99214", "220.00", "130.00"), ("17000", "120.00", "70.00"), ("11602", "600.00", "250.00"))
    second = (sv("11602", "600.00", "250.00", "250.00", "1", "CAS*CO*45*350.00~")
              + sv("17000", "120.00", "14.00", "14.00", "1", "CAS*CO*45*50.00**59*56.00~"))
    w.remit([x for i, (code, billed, amount) in enumerate(usual) for x in many(1000 + 100 * i, 40, code, billed, amount)]
            + [visit(1, "17000", "120.00", "50.00", **own), visit(2, "17000", "120.00", "45.00", **own),
               claim(3, second, "720.00", "264.00", **own)], "20260415")
    w.run(TODAY)
    was = {r["patient_control_number"]: r for r in w.rows(RATE_ITEMS)}
    assert {k: (r["signal"], r["shortfall_cents"]) for k, r in was.items()} == {
        "CB0000001C017": ("UNDERPAID_VS_OWN_RATE", 2000), "CB0000002C017": ("UNDERPAID_VS_OWN_RATE", 2500),
        "CB0000003C017": ("MPPR_EXCESS", 2100)}
    actions.apply_status(w.store.conn, was["CB0000002C017"]["finding_id"], "in_progress", notes="invented note", at="2026-05-20T15:00:00+00:00")
    w.store.conn.commit()
    w.remit(many(300, 6, "99213", "156.00", "80.00", **own) + many(310, 6, "99214", "220.00", "110.00", **own), "20260418")
    det = w.run("2026-05-21")
    assert [(r["patient_control_number"], r["shortfall_cents"], r["status"]) for r in w.rows(RATE_ITEMS)] == [
        ("CB0000002C017", 2500, "in_progress")]
    assert _counted(det, "plan_price_unknown") == (2, 4100), dict(det.ema_counts)
    assert {det.retired.get(was[k]["finding_id"]) for k in ("CB0000001C017", "CB0000003C017")} == {"plan_price_unknown"}
    vanished = next(c for c in det.selfcheck["checks"] if c["id"] == "vanished")
    assert vanished["status"] == "ok", vanished


# ======================================================================================= the lists: the price of its day
# case: (the days of the visits allowed the usual $94.00, the day of the one allowed $90.50, whether it is a short payment)
PRICE_DAYS = {
    "before_a_raise": (("20260415", "20260505"), "20260210", False),
    "after_a_cut": (("20260210", "20260415"), "20260505", False),
    "last_years_price": (("20251105", "20251210"), "20260115", False),
    "between": (("20260210", "20260505"), "20260415", True),
    "on_the_day": (("20260415",), "20260415", True),
    "on_the_last_day": (("20260210", "20260415"), "20260415", True),
}


@pytest.mark.parametrize("store_kind", ["file", "compact"])
@pytest.mark.parametrize("case", sorted(PRICE_DAYS))
def test_a_small_difference_is_listed_only_at_the_price_of_its_day(tmp_path, store_kind, case):
    """A payer raised a visit from $90.50 to $94.00 in April, or cut it back in May. A visit allowed $90.50 is $3.50 short only
    where the payer paid $94.00 for visits on both sides of its day, or on it, in its own year: else that was the price of its
    day. It is counted, not listed. One allowed $80.00 is far below either price and stays listed."""
    days, day, listed = PRICE_DAYS[case]
    w = World(tmp_path, store_kind)
    w.remit([x for i, d in enumerate(days) for x in many(1000 + 100 * i, 30, "99213", "156.00", "94.00", dos=d)], "20260512")
    w.remit([visit(1, "99213", "156.00", "90.50", dos=day), visit(2, "99213", "156.00", "80.00", dos=day)], "20260514")
    det = w.run("2026-05-21")
    assert sorted((r["patient_control_number"], r["shortfall_cents"]) for r in w.rows(RATE_ITEMS)) == [
        *([("CB0000001C017", 350)] if listed else []), ("CB0000002C017", 1400)]
    assert _counted(det, "small_short_other_day") == ((0, 0) if listed else (1, 350)), dict(det.ema_counts)


@pytest.mark.parametrize("store_kind", ["file", "compact"])
def test_a_visit_after_the_last_usual_payment_is_listed_once_a_later_one_shows_the_price(tmp_path, store_kind):
    """The newest visit of all is allowed $90.50 where the others were allowed $94.00: a cut from that day, or a short payment?
    Nothing says yet, so it is counted. Two weeks later the payer allows $94.00 again: the visit is $3.50 short, and listed."""
    w = World(tmp_path, store_kind)
    w.remit(many(1000, 40, "99213", "156.00", "94.00", dos="20260210"), "20260301")
    w.remit([visit(1, "99213", "156.00", "90.50", dos="20260415")], "20260501")
    det = w.run("2026-05-10")
    assert w.rows(RATE_ITEMS) == [] and _counted(det, "small_short_other_day") == (1, 350)
    w.remit([visit(2, "99213", "156.00", "94.00", dos="20260420")], "20260510")
    w.run(TODAY)
    assert [(r["patient_control_number"], r["shortfall_cents"]) for r in w.rows(RATE_ITEMS)] == [("CB0000001C017", 350)]


# =================================================================================== the lists: Medicare's published fees
FEE_CODES = (("99213", "156.00"), ("99214", "220.00"), ("17000", "120.00"), ("11102", "200.00"))
FOLLOW_MEDICARE = {"medicare": ("KY MEDICARE", "15102", "MB"), "advantage": ("HUMANA MEDICARE ADVANTAGE", "61101", "16")}


def _fee(year: str, code: str, state: str = "KY", share: float = 1.0) -> str:
    """The fee Medicare published for a code (the app's own table), or a share of it."""
    return f"{round(medicare_amount(year, state, code) * share) / 100:.2f}"


@pytest.mark.parametrize("store_kind", ["file", "compact"])
@pytest.mark.parametrize("follows", sorted(FOLLOW_MEDICARE))
def test_the_first_visits_of_january_are_paid_right_at_medicares_new_fees(tmp_path, store_kind, follows):
    """Medicare's fees change every January: 99213 from $89.52 to $85.54 in 2027 (4 percent), 17000 from $61.33 to $57.63 (6
    percent). Forty services of each code at the fee of 2026, then three of each at the published fee of 2027, one of them by a
    nurse practitioner at 85 percent of it, and a second procedure at half: paid right, at any size of difference. None is an
    item, what is let go is counted, and one visit allowed $60.00 stays listed."""
    from tests.test_plan_rates import types
    from tests.test_sizes_and_rates import DOC, NP
    payer, pid, cfi = FOLLOW_MEDICARE[follows]
    w = World(tmp_path, store_kind)
    types(w, (DOC, "127.80", "1*DOCTOR*ONE", 8000), (NP, "108.63", "1*NURSE*TWO", 8100))
    w.remit([x for i, (code, billed) in enumerate(FEE_CODES) for x in many(1000 + 100 * i, 40, code, billed, _fee("2026", code), cfi=cfi,
                                                                          dos="20261006")], "20261020", payer=payer, payer_id=pid)
    new = dict(cfi=cfi, dos="20270105")
    half = _fee("2027", "17000", share=0.5)
    second = (sv("11102", "200.00", _fee("2027", "11102"), _fee("2027", "11102"), "1", f"CAS*CO*45*{200 - float(_fee('2027', '11102')):.2f}~", "20270105")
              + sv("17000", "120.00", half, half, "1", f"CAS*CO*59*{120 - float(half):.2f}~", "20270105"))
    w.remit([x for i, (code, billed) in enumerate(FEE_CODES) for x in many(100 + 10 * i, 2, code, billed, _fee("2027", code), **new)]
            + [visit(200 + i, code, billed, _fee("2027", code, share=0.85), npi=NP, prov="1*NURSE*TWO", **new)
               for i, (code, billed) in enumerate(FEE_CODES)]
            + [claim(300, second, "320.00", f"{float(_fee('2027', '11102')) + float(half):.2f}", **new)]
            + [visit(1, "99213", "156.00", "60.00", **new)], "20270119", payer=payer, payer_id=pid)
    det = w.run("2027-01-25")
    assert [r["patient_control_number"] for r in w.rows(RATE_ITEMS)] == ["CB0000001C017"]
    n, cents = _counted(det, "paid_medicare_fee")
    assert n >= 12 and cents > 0, dict(det.ema_counts)


@pytest.mark.parametrize("store_kind", ["file", "compact"])
@pytest.mark.parametrize("office,listed", [("KY", False), ("IN", True), (None, False)], ids=["kentucky", "indiana", "not_known"])
def test_a_plan_that_pays_each_office_its_own_states_medicare_fee(tmp_path, store_kind, office, listed):
    """An Advantage plan pays phototherapy (96910) $106.22 in Indiana, Medicare's fee there. A visit allowed $102.16, Kentucky's
    fee, is paid right when its office is in Kentucky, or when nothing says where it was. In Indiana it is $4.06 short."""
    from tests.test_sizes_and_rates import DOC, DOC2
    dr2 = "1*OTHER*ODA"
    w = World(tmp_path, store_kind)
    if office:      # the clinician's Medicare visit of that day, sent to the carrier of the office's state
        payer, pid = (("KY MEDICARE", "15102"), ("IN MEDICARE", "00630"))[office == "IN"]
        w.remit([visit(8000, "99214", "223.65", _fee("2026", "99214", office), npi=DOC, cfi="MB", dos="20260401")], "20260415",
                payer=payer, payer_id=pid)
    w.remit(many(1000, 40, "96910", "210.00", _fee("2026", "96910", "IN"), npi=DOC2, prov=dr2, cfi="16")
            + [visit(1, "96910", "210.00", _fee("2026", "96910"), npi=DOC, cfi="16")], "20260420",
            payer="HUMANA MEDICARE ADVANTAGE", payer_id="61101")
    det = w.run(TODAY)
    assert [(r["patient_control_number"], r["shortfall_cents"]) for r in w.rows(RATE_ITEMS)] == ([("CB0000001C017", 406)] if listed else [])
    assert _counted(det, "paid_medicare_fee") == ((0, 0) if listed else (1, 406)), dict(det.ema_counts)


# case: (what the plan allowed for the biopsy, for the lesion beside it, and for the visit, each as a share of Medicare's fee; short by, in cents, None where the
# price is the plan's own). The company's other plans allow the visit $94.00 and Medicare's fee is $89.52
WHOLE_CLAIM = {
    "every line at the fee": ((1, 0.5, 1), None),
    "every line at a PA's share of it": ((0.85, 0.425, 0.85), None),
    "the visit below the fee": ((1, 0.5, 0.9), 1343),
    "another line above it": ((1, 0.55, 1), 448),
    "one other line only": ((1, None, 1), 448),
}


@pytest.mark.parametrize("store_kind", ["file", "compact"])
@pytest.mark.parametrize("case", sorted(WHOLE_CLAIM))
def test_a_plan_that_priced_the_whole_claim_by_medicares_fees_paid_it_right(tmp_path, store_kind, case):
    """Another state's Blue Cross plan comes through the local one under its name and its kind, and can pay Medicare's fees. One claim says so: every service of it
    with a published fee was allowed that fee to the cent. The visit is no short payment at the local plan's usual price (1 Jan 2027: $11.04 was asked back of a
    surgery priced so). One line that disagrees, or a claim with too few lines to say it, and the visit is listed."""
    (biopsy, lesion, seen), short = WHOLE_CLAIM[case]
    w = World(tmp_path, store_kind)
    for k, day_ in enumerate(("20260310", "20260410")):         # (the company's usual prices, on both sides of the visit)
        w.remit([x for i, (code, billed, usual) in enumerate((("99213", "156.00", "94.00"), ("11102", "200.00", "150.00"), ("17000", "120.00", "75.00")))
                 for x in many(1000 + 100 * i + 50 * k, 20, code, billed, usual, dos=day_)], "20260420")

    def line(code, billed, share, mods=""):
        allowed = _fee("2026", code, share=share)
        return sv(code, billed, allowed, allowed, "1", f"CAS*CO*45*{float(billed) - float(allowed):.2f}~", "20260401", mods), float(allowed)
    lines = [line("99213", "156.00", seen, "25"), line("11102", "200.00", biopsy)] + ([line("17000", "120.00", lesion, "59")] if lesion else [])
    w.remit([claim(1, "".join(x for x, _a in lines), "476.00" if lesion else "356.00", f"{sum(a for _x, a in lines):.2f}")], "20260421")
    det = w.run(TODAY)
    visits = [(r["patient_control_number"], r["shortfall_cents"]) for r in w.rows(RATE_ITEMS) if r["procedure_code"] == "99213"]
    assert visits == ([("CB0000001C017", short)] if short else []), dict(det.ema_counts)
    assert (_counted(det, "paid_medicare_fee")[0] > 0) is (short is None), dict(det.ema_counts)
    sc.self_audit(w.store.conn, today=TODAY, force=True)
    assert not [x for x in sc.audit_lists(w.store.conn, "gap", limit=10_000) if x["source"] == "short_payments" and "99213" in str(x)]


# ==================================================================================== the lists: paid elsewhere, or not
def _rate(w, code="99213", amount=150, allowed=94.0, n=30, start=400, payer=BCBS, days=(("2026-02-10", "2026-02-20"),
                                                                                        ("2026-03-20", "2026-03-27"))) -> None:
    """The payer's usual amount for a code: n visits of other patients allowed it, half of them before the visit the tests
    are about (2026-03-02) and half after it. days: their (date of service, date paid)."""
    for k, (svc, paid_on) in enumerate(days):
        remit(w.s, trace=F.check_no(start + k), paid_on=paid_on, payer=payer, claims=[
            {"pcn": F.claim_id(start + i), "last": f"OTHERPT{i:02d}", "first": "GAMMA", "member": f"MEMBER9{i:05d}",
             "lines": [(svc, code, amount, allowed, [("CO", "45", amount - allowed)], {"allowed_cents": round(allowed * 100)})]}
            for i in range(k, n, len(days))])


def _claim(lines, status="1", n=8, **kw) -> dict:
    return {"pcn": F.claim_id(n), "last": "SAMPLE", "first": "DELTA", "status": status, "lines": lines, **kw}


def _line(paid, allowed, left, code="99213", amount=150):
    """One service: paid, the rest of the allowed amount the patient's coinsurance, what is over it written down."""
    adjs = [("CO", "45", amount - allowed)] + ([("PR", "2", left)] if left else [])
    return (SVC, code, amount, paid, adjs, {"allowed_cents": round(allowed * 100)})


def _blue_cross(w, lines=None, *, paid_on="2026-04-01", check=108, status="1") -> None:
    """Blue Cross allowed the visit $90.00 where it usually allows $94.00: $72.00 paid, $18.00 left to the patient."""
    remit(w.s, trace=F.check_no(check), paid_on=paid_on, payer=BCBS, status=status,
          claims=[_claim(lines or [_line(72, 90, 18)], status)])


def _ema(*, down, patient=None, second=None) -> list:
    """EMA's claim for the visit: Blue Cross's $72.00 under its check, a write-down, what the patient paid, and what a second
    insurer paid on a check no 835 carries."""
    kk = dict(patient=2, primary=P["bcbs"], secondary=CIGNA)
    rows = [charge(F.link_no(8), amount=150, svc=D(2026, 3, 2), **kk),
            pay(F.link_no(8), F.check_no(108), 72, svc=D(2026, 3, 2), posted=D(2026, 4, 3), **kk),
            adj(F.link_no(8), "CO-45", down, svc=D(2026, 3, 2), posted=D(2026, 4, 3), contractual=True, **kk)]
    if patient:
        rows.append(patient_paid(8, patient * 100, on_link=True, primary=P["bcbs"], secondary=CIGNA))
    if second:
        rows.append(pay(F.link_no(8), "PAPER-8", second, svc=D(2026, 3, 2), posted=D(2026, 4, 28), payer=CIGNA, **kk))
    return rows


def _cigna(w, paid, lines=None, *, paid_on="2026-04-25", check=208) -> None:
    """Cigna's 835 as the second payer."""
    remit(w.s, trace=F.check_no(check), paid_on=paid_on, payer=CIGNA, status="2",
          claims=[_claim(lines or [(SVC, "99213", 150, paid, [("OA", "23", 150 - paid)])], "2")])


ELSEWHERE = {
    # case: (what else is on file, the item's state and rule)
    "nothing_else": ("work_now", "open"),
    "a_second_insurer_paid_the_rest": ("done", "paid_in_full_835s"),
    "a_second_insurer_paid_only_its_share": ("work_now", "open"),
    "the_patient_paid_the_rest_in_ema": ("done", "paid_in_full_ema"),
    "a_second_insurer_paid_the_rest_in_ema_alone": ("done", "rebilled_paid"),
    "a_second_insurer_paid_only_its_share_in_ema_alone": ("work_now", "open"),
    "ema_wrote_the_rest_down": ("work_now", "open"),
}


@pytest.mark.parametrize("case", sorted(ELSEWHERE))
def test_a_short_payment_is_work_only_where_nothing_else_paid_the_rest(w, case):
    """Blue Cross allowed $90.00 of its usual $94.00, 4.3 percent short. The $4.00 is work, unless a second insurer or the
    patient paid it: Cigna's 835 with $22.00 (the $18.00 left and the $4.00), or EMA's line with $94.00 from insurance and the
    patient and no balance. Cigna's $18.00 alone (on its 835, or in EMA with the $4.00 written down), or the patient's, leaves
    it owed: EMA's $0 balance is the write-down's."""
    _rate(w)
    _blue_cross(w)
    if case.startswith("a_second_insurer_paid_the_rest") and "ema" not in case:
        _cigna(w, 22)
    elif case == "a_second_insurer_paid_only_its_share":
        _cigna(w, 18)
    rows = {"the_patient_paid_the_rest_in_ema": lambda: _ema(down=56, patient=22),
            "a_second_insurer_paid_the_rest_in_ema_alone": lambda: _ema(down=56, second=22),
            "a_second_insurer_paid_only_its_share_in_ema_alone": lambda: _ema(down=60, second=18),
            "ema_wrote_the_rest_down": lambda: _ema(down=60, patient=18)}.get(case)
    w.load((rows() if rows else []) + [late(D(2026, 5, 19))])
    w.run(TODAY)
    got = w.items(SHORT + " AND patient_control_number = ?", F.claim_id(8))
    assert [(x["work_state"], x["state_rule"], x["shortfall_cents"]) for x in got] == [ELSEWHERE[case] + (400,)], (case, [
        (x["signal"], x["work_state"], x["state_rule"], x["shortfall_cents"]) for x in got])
    if case == "a_second_insurer_paid_the_rest":
        verdict = story.explain(w.conn, got[0]["finding_id"], today=TODAY)["verdict"]
        said = verdict["sentence"]
        assert "Paid in full" in said and "$72.00" in said and "$22.00" in said and "together" in said, said
        assert "(rows " in said, said           # both insurers' payments, to check it by hand


@pytest.mark.parametrize("other,left", [(98, 400), (102, None)], ids=["the_other_line_in_full", "the_other_line_made_it_up"])
def test_a_line_paid_in_full_never_hides_a_short_one_of_the_same_code(w, other, left):
    """Two specimens of 88305 on one claim: Blue Cross allowed one $94.00 of its usual $98.00 and the other in full, and Cigna
    paid each line's share. The money on the other line is not this line's, and $192.00 of $196.00 is not paid in full: the
    $4.00 is still owed. (A tolerance of 5 percent over both lines closed it: "not short".) With $102.00 allowed on the other
    line the payer spread the $196.00 unevenly, and nothing is short."""
    _rate(w, code="88305", amount=200, allowed=98.0)
    _blue_cross(w, [_line(75.2, 94, 18.8, "88305", 200), _line(other * 0.8, other, other * 0.2, "88305", 200)])
    _cigna(w, 0, [(SVC, "88305", 200, 18.8, [("OA", "23", 181.2)]), (SVC, "88305", 200, other * 0.2, [("OA", "23", 200 - other * 0.2)])])
    w.load([late(D(2026, 5, 19))])
    w.run(TODAY)
    got = [(x["work_state"], x["shortfall_cents"]) for x in w.items(
        SHORT + " AND patient_control_number = ? AND work_state = 'work_now'", F.claim_id(8))]
    assert got == ([("work_now", left)] if left else []), got


@pytest.mark.parametrize("case", ["paid_later", "paid_later_on_a_line_of_the_whole_charge", "paid_again_after_a_reversal",
                                  "taken_back"])
def test_a_short_payment_the_payer_answered_again_is_no_longer_short(w, case):
    """Blue Cross pays the $4.00 on a later 835 (its line for $4.00 of the charge, or for the whole $150.00 again); or reverses
    its answer and answers again at $94.00; or takes the payment back. Nothing is short any more in the first two, and a payment
    taken back is a takeback, never a short payment. (The $4.00 on a line of the whole charge read as a second payment of the
    visit: a "possible overpayment of $4.00" to give back.)"""
    _rate(w)
    _blue_cross(w)
    w.load([late(D(2026, 5, 19))])
    w.run("2026-04-10")
    assert [(x["work_state"], x["shortfall_cents"]) for x in w.items(SHORT)] == [("work_now", 400)]
    back = (SVC, "99213", -150, -72, [("CO", "45", -60), ("PR", "2", -18)], {"allowed_cents": -9000})
    if case.startswith("paid_later"):
        whole = case.endswith("whole_charge")
        remit(w.s, trace=F.check_no(109), paid_on="2026-04-20", payer=BCBS, claims=[_claim([
            (SVC, "99213", 150 if whole else 4, 4, [("CO", "45", 146)] if whole else [], {"allowed_cents": 400})])])
    else:
        remit(w.s, trace=F.check_no(109), paid_on="2026-04-20", payer=BCBS, claims=[_claim([back], "22")] + (
            [_claim([_line(76, 94, 18)])] if case == "paid_again_after_a_reversal" else []))
    w.run(TODAY)
    left = [(x["signal"], x["work_state"], x["state_rule"], x["shortfall_cents"]) for x in w.items("work_state = 'work_now'")
            if x["patient_control_number"] == F.claim_id(8) and x["signal"] != "TAKEBACK"]
    assert left == [], (case, left)


@pytest.mark.parametrize("case", ["topped_up_part_of_the_way", "topped_up_part_of_the_way_and_posted_in_ema",
                                  "topped_up_part_of_the_way_on_a_line_of_the_whole_charge", "answered_again_still_short"])
def test_what_a_later_payment_still_leaves_short_stays_listed(w, case):
    """Blue Cross allowed $80.00 of its usual $94.00, then $10.00 more; or reversed its answer and allowed $90.00. $4.00 is still
    missing, 4.3 percent: it stays work, at the $4.00, once. (Within 5 percent of the usual amount it was closed as paid in full; and
    the $10.00 that had already brought the item down to $4.00 was counted a second time, as the payment of those $4.00.)"""
    _rate(w)
    _blue_cross(w, [_line(64, 80, 16)])
    rows = []
    if case.startswith("topped_up"):
        whole = case.endswith("whole_charge")
        remit(w.s, trace=F.check_no(109), paid_on="2026-04-20", payer=BCBS, claims=[_claim([
            (SVC, "99213", 150 if whole else 10, 10, [("CO", "45", 140)] if whole else [], {"allowed_cents": 1000})])])
        if case.endswith("ema"):
            kk = dict(svc=D(2026, 3, 2), patient=2, primary=P["bcbs"])
            rows = [charge(F.link_no(8), amount=150, **kk), pay(F.link_no(8), F.check_no(108), 64, posted=D(2026, 4, 3), **kk),
                    adj(F.link_no(8), "CO-45", 60, posted=D(2026, 4, 3), contractual=True, **kk),
                    pay(F.link_no(8), F.check_no(109), 10, posted=D(2026, 4, 22), **kk)]
    else:
        back = (SVC, "99213", -150, -64, [("CO", "45", -70), ("PR", "2", -16)], {"allowed_cents": -8000})
        remit(w.s, trace=F.check_no(109), paid_on="2026-04-20", payer=BCBS, claims=[_claim([back], "22"), _claim([_line(72, 90, 18)])])
    w.load(rows + [late(D(2026, 5, 19))])
    w.run(TODAY)
    got = [(x["work_state"], x["state_rule"], x["shortfall_cents"]) for x in w.items(SHORT + " AND work_state != 'expired'")
           if x["patient_control_number"] == F.claim_id(8) and x["status"] == "open"]
    # the $10.00's own line has an item: it asks for the $4.00, and the first answer's closes on it (never two gaps)
    first = [("done", "archive_answered_again", 0)] if case.endswith("whole_charge") else []
    assert sorted(got) == first + [("work_now", "open", 400)], (case, got)


# ================================================================================ one service answered twice: one item
def _again(shape: str, before: float, now: float) -> tuple:
    """Blue Cross's second answer of a visit it had allowed `before` dollars for ($18.00 of them the patient's), with no
    reversal: it has now allowed `now` in all and pays the difference. Four shapes name the new allowed amount and what was
    paid before (OA-B13, CO-B13, OA-23, OA-94), and two more take off all it had allowed before, the patient's $18.00 too, which
    they do not repeat; two name only the difference as allowed (on a line of the whole $150.00
    charge again, and the same with a part of the difference on the patient); two name no price at all (the whole charge
    again with no allowed amount, and a supplement line for the difference)."""
    more, paid = now - before, before - 18
    if shape == "difference":
        return (SVC, "99213", 150, more, [("CO", "45", 150 - more)], {"allowed_cents": round(more * 100)})
    if shape == "difference_part_on_the_patient":
        return (SVC, "99213", 150, more - 2, [("CO", "45", 150 - more), ("PR", "2", 2)], {"allowed_cents": round(more * 100)})
    if shape == "no_allowed_amount":
        return (SVC, "99213", 150, more, [("CO", "45", 150 - more)])
    if shape == "supplement":
        return (SVC, "99213", more, more, [], {"allowed_cents": round(more * 100)})
    group, reason, *share = shape.split("-")
    if share:
        return (SVC, "99213", 150, more, [("CO", "45", 150 - now), (group, reason, before)], {"allowed_cents": round(now * 100)})
    return (SVC, "99213", 150, more, [("CO", "45", 150 - now), (group, reason, paid), ("PR", "2", 18)], {"allowed_cents": round(now * 100)})


def _claim_file(w, n: int, lines: list) -> None:
    """The claim file (837) of bill n: one send with the lines (code, dollars billed) on the visit's day."""
    from remitwatch import x12_837
    x12_837.ensure_schema(w.conn)
    w.conn.execute("INSERT INTO claims_837 (claim_837_key, patient_control_number, bht_created, frequency_code) VALUES (?,?,?,'1')",
                   (f"K837-{n:04d}", F.claim_id(n), "2026-03-05"))
    w.conn.executemany("""INSERT INTO lines_837 (line_837_key, claim_837_key, patient_control_number, line_seq, procedure_code, charge_cents,
                          units, service_date) VALUES (?,?,?,?,?,?,1,?)""",
                       [(f"K837-{n:04d}-{i}", f"K837-{n:04d}", F.claim_id(n), i, code, round(amount * 100), SVC)
                        for i, (code, amount) in enumerate(lines, 1)])
    w.conn.commit()


def _weekly(w, today=TODAY) -> dict:
    """The weekly check's short payments over the store the lists were made from: {'gap': on no list, 'listed': on one,
    'past': past its window}, each [(service, cents)]."""
    sc.self_audit(w.conn, today=today, force=True)
    return {name: sorted((x["key"], int(x["cents"] or 0)) for x in sc.audit_lists(w.conn, lst, limit=10_000)
                         if x["category"] == "short_vs_payer_rate")
            for name, lst in (("gap", "gap"), ("listed", "listed"), ("past", "past_window"))}


VISIT = f"{F.bill_id(8)}|{SVC}|99213"          # the visit most of these tests are about, as the weekly check names it
NAMED = ("OA-B13", "CO-B13", "OA-23", "OA-94", "OA-23-with_the_share", "OA-B13-with_the_share")
DIFFERENCE = ("difference", "difference_part_on_the_patient")
NO_PRICE = ("no_allowed_amount", "supplement")


def _short_items(w, n=8) -> list:
    """The visit's short payment items: (paid on, state, the rule that decided it, dollars asked)."""
    return sorted((x["payment_date"], x["work_state"], x["state_rule"], x["shortfall_cents"]) for x in w.items(SHORT)
                  if x["patient_control_number"][:-3] == F.claim_id(n)[:-3])


@pytest.mark.parametrize("before,now", [(74, 84), (84, 90), (60, 80)])
@pytest.mark.parametrize("shape", NAMED + DIFFERENCE)
def test_a_visit_answered_twice_and_still_short_is_one_item_on_the_newest_answer(w, shape, before, now):
    """Blue Cross allowed a visit $74.00 of its usual $94.00, then answered it again with no reversal: $84.00 in all. $10.00 is
    missing, once: the item is the newest answer's, whose window is the open one, and the first answer's item closes with
    that answer as its proof. (Both items asked for the same $10.00; and where the second line named only the difference, the
    rest stayed on the first answer's item alone.)"""
    _rate(w)
    _blue_cross(w, [_line(before - 18, before, 18)])
    w.load([late(D(2026, 4, 9))])
    w.run("2026-04-10")
    assert _short_items(w) == [("2026-04-01", "work_now", "open", 100 * (94 - before))]
    remit(w.s, trace=F.check_no(109), paid_on="2026-05-05", payer=BCBS, claims=[_claim([_again(shape, before, now)])])
    w.load([late(D(2026, 5, 19))])
    w.run(TODAY)
    assert _short_items(w) == [("2026-04-01", "done", "archive_answered_again", 0),
                               ("2026-05-05", "work_now", "open", 100 * (94 - now))], (shape, _short_items(w))
    first = next(x for x in w.items(SHORT) if x["payment_date"] == "2026-04-01")
    said = story.explain(w.conn, first["finding_id"], today=TODAY)["verdict"]["sentence"]
    assert "newer answer" in said and "$%.2f" % now in said, said
    assert _weekly(w) == {"gap": [], "listed": [(VISIT, 100 * (94 - now))], "past": []}
    # nor is it counted among the items that cost time for nothing: the first payment is already in what it asks for
    assert sc.audit_lists(w.conn, "wasted", limit=10_000) == []


@pytest.mark.parametrize("shape", NAMED)
def test_a_visit_the_payers_second_answer_paid_up_is_done(w, shape):
    """The second answer brings the visit to its usual $94.00, whether it repeats the patient's $18.00 or takes them off with its first
    payment: nothing is asked for, on the lists or in the weekly check."""
    _rate(w)
    _blue_cross(w, [_line(56, 74, 18)])
    remit(w.s, trace=F.check_no(109), paid_on="2026-05-05", payer=BCBS, claims=[_claim([_again(shape, 74, 94)])])
    w.load([late(D(2026, 5, 19))])
    w.run(TODAY)
    assert [x[1] for x in _short_items(w)] == ["done"], (shape, _short_items(w))
    proof = states.state_of(w.conn, w.items(SHORT)[0], today=TODAY)["proof"]
    assert (proof or {}).get("rule") == "paid_later_835", (shape, proof)            # (and the drawer reads that answer as its proof)
    assert _weekly(w) == {"gap": [], "listed": [], "past": []}


@pytest.mark.parametrize("named", [70, 132], ids=["the_payment_alone", "the_write_down_too"])
def test_a_second_plan_that_names_a_price_of_its_own_brings_only_what_it_paid(w, named):
    """A couple's two plans are both with Blue Cross. The first allowed the visit $88.00 of the usual $94.00, paid $70.00 and left $18.00 to
    the patient. The second answers as if it paid first (claim status 1): it names $94.00 as allowed, takes off what came before it
    (OA-23: the payment, or the payment and the write-down) and pays the $18.00. The patient owes nothing any more, and $6.00 is
    still missing: the price the second plan names brings nothing, and the $18.00 is not counted twice."""
    _rate(w)
    _blue_cross(w, [_line(70, 88, 18)])
    why = [("OA", "23", named)] + ([("CO", "45", 132 - named)] if named < 132 else [])
    remit(w.s, trace=F.check_no(109), paid_on="2026-05-05", payer=BCBS, claims=[_claim([(SVC, "99213", 150, 18, why, {"allowed_cents": 9400})])])
    w.load([late(D(2026, 5, 19))])
    w.run(TODAY)
    assert _short_items(w) == [("2026-04-01", "work_now", "open", 600)], _short_items(w)
    assert _weekly(w) == {"gap": [], "listed": [(VISIT, 600)], "past": []}


@pytest.mark.parametrize("before,now", [(74, 84), (84, 90), (60, 80)])
@pytest.mark.parametrize("shape", NO_PRICE)
def test_a_line_that_names_no_price_leaves_one_item_with_its_own_time_to_dispute(w, shape, before, now):
    """The payer paid a part of the rest on a line that names no price of the visit's (a supplement, or no allowed amount):
    such a line has no item of its own, so the first answer's asks for what is missing, and its time runs from the newest
    answer, as the newest answer's own item would."""
    _rate(w)
    _blue_cross(w, [_line(before - 18, before, 18)])
    w.load([late(D(2026, 4, 9))])
    w.run("2026-04-10")
    was = w.items(SHORT)[0]["appeal_deadline"]
    remit(w.s, trace=F.check_no(109), paid_on="2026-05-05", payer=BCBS, claims=[_claim([_again(shape, before, now)])])
    w.load([late(D(2026, 5, 19))])
    w.run(TODAY)
    assert _short_items(w) == [("2026-04-01", "work_now", "open", 100 * (94 - now))], (shape, _short_items(w))
    f = w.items(SHORT)[0]
    assert f["appeal_deadline"] > was and "newer answer of 2026-05-05" in f["deadline_basis"], (was, f["appeal_deadline"], f["deadline_basis"])
    assert _weekly(w) == {"gap": [], "listed": [(VISIT, 100 * (94 - now))], "past": []}


@pytest.mark.parametrize("case", ["corrected_claim", "posted_in_ema", "three_answers", "at_the_price_by_the_third"])
def test_one_item_too_on_a_corrected_claim_in_ema_and_after_three_answers(w, case):
    """The same where the second answer is to the corrected claim (C002), where both payments are posted in EMA, and after a
    third answer: $88.00 in all leaves one item of $6.00 on the third, $94.00 leaves none."""
    _rate(w)
    _blue_cross(w, [_line(56, 74, 18)])
    w.load([late(D(2026, 4, 9))])
    w.run("2026-04-10")
    second = _claim([_again("OA-B13", 74, 84)])
    if case == "corrected_claim":
        second["pcn"] = second["pcn"][:-3] + "002"
    remit(w.s, trace=F.check_no(109), paid_on="2026-05-05", payer=BCBS, claims=[second])
    now = {"three_answers": 88, "at_the_price_by_the_third": 94}.get(case)
    if now:
        remit(w.s, trace=F.check_no(110), paid_on="2026-05-12", payer=BCBS, claims=[_claim([_again("OA-B13", 84, now)])])
    rows = []
    if case == "posted_in_ema":
        kk = dict(svc=D(2026, 3, 2), patient=2, primary=P["bcbs"])
        rows = [charge(F.link_no(8), amount=150, **kk), pay(F.link_no(8), F.check_no(108), 56, posted=D(2026, 4, 3), **kk),
                adj(F.link_no(8), "CO-45", 66, posted=D(2026, 4, 3), contractual=True, **kk),
                pay(F.link_no(8), F.check_no(109), 10, posted=D(2026, 5, 7), **kk)]
    w.load(rows + [late(D(2026, 5, 19))])
    w.run(TODAY)
    left = [(d, cents) for d, state, _r, cents in _short_items(w) if state == "work_now"]
    assert left == {"three_answers": [("2026-05-12", 600)], "at_the_price_by_the_third": []}.get(case, [("2026-05-05", 1000)]), (
        case, _short_items(w))


@pytest.mark.parametrize("shape", ["OA-B13", "difference", "supplement"])
def test_the_rest_is_asked_for_in_the_newest_answers_window(w, shape):
    """Cigna paid a visit of June 2025 $40.00 short, and $10.00 more on May 5, 2026. Its limit for the first answer has closed:
    the $30.00 still missing is on Work now all the same, as the newest answer can still be appealed."""
    _rate(w, payer=CIGNA, days=(("2025-05-20", "2025-06-10"), ("2025-06-20", "2025-07-05")))
    svc = "2025-06-02"
    remit(w.s, trace=F.check_no(108), paid_on="2025-06-20", payer=CIGNA, claims=[_claim([(svc,) + _line(36, 54, 18)[1:]])])
    w.load([late(D(2025, 7, 19))])
    w.run("2025-07-20")
    remit(w.s, trace=F.check_no(109), paid_on="2026-05-05", payer=CIGNA, claims=[_claim([(svc,) + _again(shape, 54, 64)[1:]])])
    w.load([late(D(2026, 5, 19))])
    w.run(TODAY)
    paid_on = "2025-06-20" if shape == "supplement" else "2026-05-05"
    assert [x for x in _short_items(w) if x[1] != "done"] == [(paid_on, "work_now", "open", 3000)], _short_items(w)
    row = next(x for x in w.items(SHORT) if x["payment_date"] == paid_on)
    assert row["appeal_deadline"] > TODAY, row["appeal_deadline"]


def test_an_item_never_closes_on_an_answer_that_has_none(w, monkeypatch):
    """Cigna paid a visit $40.00 short in June 2025 and $10.00 more that July, and the July answer reached the software in May
    2026, past its own time to appeal: it makes no item. The first answer's item keeps the $30.00 as lost to the deadline; it is
    never "done" on the word of an item nobody can find."""
    every_limit_confirmed(monkeypatch)
    _rate(w, payer=CIGNA, days=(("2025-05-20", "2025-06-10"), ("2025-06-20", "2025-07-05")))
    svc = "2025-06-02"
    remit(w.s, trace=F.check_no(108), paid_on="2025-06-20", payer=CIGNA, claims=[_claim([(svc,) + _line(36, 54, 18)[1:]])])
    w.load([late(D(2025, 7, 1))])
    w.run("2025-07-02")
    assert [x[1:] for x in _short_items(w)] == [("work_now", "open", 4000)]
    remit(w.s, trace=F.check_no(109), paid_on="2025-07-10", payer=CIGNA, claims=[_claim([(svc,) + _again("OA-B13", 54, 64)[1:]])])
    w.load([late(D(2026, 5, 19))])
    w.run(TODAY)
    got = _short_items(w)
    assert [(x[0], x[1]) for x in got] == [("2025-06-20", "expired")], got


@pytest.mark.parametrize("case", ["started", "sent", "a_note", "let_go_before_the_new_answer", "let_go_after_it"])
def test_a_person_working_the_first_answers_item_keeps_it(w, case):
    """A person started, sent or noted the first answer's item, and Blue Cross then answered again, still $10.00 short. Their item
    stays listed, at the $10.00, and the newest answer's waits under it: one item to work, never two. An item they let go
    before the new answer holds nothing: the new answer is a new matter. One let go after it covers the same money."""
    from remitwatch import actions
    _rate(w)
    _blue_cross(w, [_line(56, 74, 18)])
    w.load([late(D(2026, 4, 9))])
    w.run("2026-04-10")
    fid = w.items(SHORT)[0]["finding_id"]

    def person(status, at, notes="invented note") -> None:
        actions.apply_status(w.conn, fid, status, notes=notes, at=at)
        w.conn.commit()
    if case != "let_go_after_it":
        person({"started": "in_progress", "sent": "appealed", "a_note": "open"}.get(case, "dismissed"), "2026-04-11T10:00:00+00:00")
    remit(w.s, trace=F.check_no(109), paid_on="2026-05-05", payer=BCBS, claims=[_claim([_again("OA-B13", 74, 84)])])
    w.load([late(D(2026, 5, 19))])
    if case == "let_go_after_it":
        person("dismissed", "2026-05-10T10:00:00+00:00")
    w.run(TODAY)
    got = {x["payment_date"]: (x["status"], x["work_state"], x["state_rule"], x["shortfall_cents"]) for x in w.items(SHORT)}
    first, newest = got["2026-04-01"], got["2026-05-05"]
    if case == "let_go_before_the_new_answer":
        assert first[1] == "accepted" and newest == ("open", "work_now", "open", 1000), got
        return
    assert newest[:3] == ("open", "waiting", "listed_under"), got
    if case == "let_go_after_it":
        assert first[1] == "accepted", got
    else:
        assert first[1] in ("work_now", "waiting") and first[3] == 1000, got


@pytest.mark.parametrize("name_it", [True, False], ids=["the_new_allowed_amount_named", "a_supplement_line"])
def test_many_visits_paid_a_part_of_the_rest_never_hold_the_run(w, name_it):
    """Blue Cross allowed eight visits less than its usual $94.00, each another amount, then paid $10.00 more on each. What is
    still missing stays on the list, once for each visit, and the run is not held: its check that nothing on Work now was paid
    already counted the $10.00 that had brought each item down as the payment of what it left."""
    _rate(w)
    who = lambda k: {"last": f"SAMPLE{'ABCDEFGH'[k]}", "member": f"MEMBER7{k:05d}"}     # noqa: E731
    low = [70 + k for k in range(8)]
    remit(w.s, trace=F.check_no(108), paid_on="2026-04-01", payer=BCBS,
          claims=[_claim([_line(a - 18, a, 18)], n=20 + k, **who(k)) for k, a in enumerate(low)])
    w.load([late(D(2026, 4, 9))])
    w.run("2026-04-10")
    top = [_again("OA-B13", a, a + 10) if name_it else (SVC, "99213", 10, 10, [], {"allowed_cents": 1000}) for a in low]
    remit(w.s, trace=F.check_no(109), paid_on="2026-05-05", payer=BCBS,
          claims=[_claim([x], n=20 + k, **who(k)) for k, x in enumerate(top)])
    w.load([late(D(2026, 5, 19))])
    det = w.run(TODAY)
    held = [c["id"] for c in det.selfcheck["checks"] if c["status"] == "fail" and c["severity"] == "critical"]
    assert held == [], held
    got = {k: [x[3] for x in _short_items(w, 20 + k) if x[1] == "work_now"] for k in range(8)}
    assert got == {k: [100 * (94 - a - 10)] for k, a in enumerate(low)}, got


# ================================================================ the lists: all the money on a service, and on a claim's lines
MONEY_SINCE = {
    # case: ((allowed, paid, left to the patient) of the usual $94.00, the next answer (payer, claim status, paid, copay it left),
    #        what the item still asks for: None when it is closed)
    "the_rest_and_a_copay": ((90, 72, 18), (CIGNA, "2", 17, 5), None),
    "all_but_a_dollar": ((60, 48, 12), (CIGNA, "2", 45, 0), None),
    # (never $80.00, 85 percent of the usual amount: the weekly check takes it for the price of a PA's visit)
    "all_but_two_dollars": ((75, 60, 15), (CIGNA, "2", 32, 0), None),
    "all_but_three_dollars": ((75, 60, 15), (CIGNA, "2", 31, 0), 300),
    "half_of_the_rest": ((60, 48, 12), (CIGNA, "2", 30, 0), 1600),
    "a_part_of_the_rest_and_a_copay": ((60, 48, 12), (CIGNA, "2", 20, 5), 2100),
    "a_share_and_nothing_more": ((60, 48, 12), (CIGNA, "2", 12, 0), 3400),
    # (its own deductible: Blue Cross's contract lets the patient owe no more than the $12.00 it left)
    "a_second_insurers_own_deductible": ((60, 48, 12), (CIGNA, "2", 10, 60), 2400),
    "less_than_its_share": ((60, 48, 12), (CIGNA, "2", 5, 0), 3400),
    "a_second_plan_of_the_same_payer_paid_the_rest": ((90, 72, 18), (BCBS, "2", 22, 0), None),
    "a_second_plan_of_the_same_payer_paid_its_share": ((90, 72, 18), (BCBS, "2", 18, 0), 400),
    "a_second_plan_answering_as_first_paid_the_rest": ((88, 70, 18), (BCBS, "1", 24, 0), None),
    "a_second_plan_answering_as_first_paid_its_share": ((88, 70, 18), (BCBS, "1", 18, 0), 600),
}


def _second_answer(w, payer, status, paid, copay, *, check=208, paid_on="2026-04-25") -> None:
    """The next insurer's 835 for the visit: what it paid, the copay it left, the rest named as the first payer's (OA-23)."""
    adjs = [("OA", "23", 150 - paid - copay)] + ([("PR", "3", copay)] if copay else [])
    remit(w.s, trace=F.check_no(check), paid_on=paid_on, payer=payer, status=status, claims=[_claim([(SVC, "99213", 150, paid, adjs)], status)])


@pytest.mark.parametrize("case", sorted(MONEY_SINCE))
def test_everyones_money_on_the_service_counts_and_only_the_rest_is_asked_for(w, case):
    """Blue Cross paid the visit short of its usual $94.00. What the next insurer paid beyond the share left to it, with the copay it
    leaves the patient, comes off what is missing. Under 3 percent or $1 the item closes; else it asks for what is still missing, and
    says so again whenever it is read. The second plan of a couple, with the same payer, is a second insurer like any other. The
    weekly check counts the same dollars."""
    first, then, asks = MONEY_SINCE[case]
    _rate(w)
    allowed, paid, left = first
    _blue_cross(w, [_line(paid, allowed, left)])
    _second_answer(w, *then)
    w.load([late(D(2026, 5, 19))])
    for _ in range(2):              # (a second run reads the same)
        w.run(TODAY)
        items = [x for x in w.items("COALESCE(stale, 0) = 0 AND work_state <> 'done'")]
        assert [(x["signal"], x["state_rule"], x["shortfall_cents"], x["expected_cents"]) for x in items] == (
            [("UNDERPAID_VS_OWN_RATE", "open", asks, 9400)] if asks else []), items
    done = [x for x in w.items("COALESCE(stale, 0) = 0 AND work_state = 'done'") if x["shortfall_cents"]]
    if not asks and then[1] != "1":
        assert [x["state_rule"] for x in done] == ["paid_in_full_835s"], done
    if asks:
        st = states.state_of(w.conn, items[0], today=TODAY)
        assert (st.get("size_cents") or items[0]["shortfall_cents"]) == asks, st
        if asks < 9400 - allowed * 100:
            assert f"${asks / 100:.2f} is still missing" in items[0]["state_basis"], items[0]["state_basis"]
            nxt = story.explain(w.conn, items[0]["finding_id"], today=TODAY)["next_step"]
            assert nxt["expected_cents"] == asks and "still missing" in nxt["expected_basis"], nxt
    assert _weekly(w) == {"gap": [], "listed": [(VISIT, asks)] if asks else [], "past": []}


@pytest.mark.parametrize("cigna,asks", [(18, 1000), (24, 400), (28, None)])
def test_a_payer_that_answered_twice_and_a_second_insurer_are_counted_together(w, cigna, asks):
    """Blue Cross allowed $74.00, then $84.00 in all, $18.00 of it the patient's: $10.00 of the usual $94.00 is missing. Cigna pays the
    $18.00, or more: only what is more comes off the $10.00."""
    _rate(w)
    _blue_cross(w, [_line(56, 74, 18)])
    remit(w.s, trace=F.check_no(109), paid_on="2026-05-05", payer=BCBS, claims=[_claim([_again("OA-B13", 74, 84)])])
    _second_answer(w, CIGNA, "2", cigna, 0, paid_on="2026-05-12")
    w.load([late(D(2026, 5, 19))])
    w.run(TODAY)
    assert [x[2:] for x in _short_items(w) if x[1] == "work_now"] == ([("open", asks)] if asks else []), _short_items(w)
    assert _weekly(w) == {"gap": [], "listed": [(VISIT, asks)] if asks else [], "past": []}


def test_a_copay_the_third_insurer_paid_is_not_counted_twice(w):
    """Blue Cross allowed $60.00 and left $12.00. Cigna paid $20.00 and left a $5.00 copay, which a third insurer paid: $73.00 came in, and
    $21.00 of the usual $94.00 is missing."""
    _rate(w)
    _blue_cross(w, [_line(48, 60, 12)])
    _second_answer(w, CIGNA, "2", 20, 5)
    _second_answer(w, "AETNA", "3", 5, 0, check=209, paid_on="2026-05-08")
    w.load([late(D(2026, 5, 19))])
    w.run(TODAY)
    assert _short_items(w) == [("2026-04-01", "work_now", "open", 2100)], _short_items(w)
    assert _weekly(w) == {"gap": [], "listed": [(VISIT, 2100)], "past": []}


def test_what_a_sequestration_kept_is_not_missing_again(w):
    """A plan allowed $75.00, left $15.00 to the patient and kept $1.20 as sequestration. The next insurer paid $31.40, $16.40 more than
    the share: $2.60 is missing, under 3 percent of the $94.00, so nothing is asked for."""
    _rate(w)
    svc, code, amount, _paid, adjs, more = _line(58.8, 75, 15)
    _blue_cross(w, [(svc, code, amount, 58.8, [("CO", "45", 75), ("CO", "253", 1.2), ("PR", "2", 15)], more)])
    _second_answer(w, CIGNA, "2", 31.4, 0)
    w.load([late(D(2026, 5, 19))])
    w.run(TODAY)
    assert [x[1:3] for x in _short_items(w)] == [("done", "paid_in_full_835s")], _short_items(w)
    assert _weekly(w) == {"gap": [], "listed": [], "past": []}


@pytest.mark.parametrize("cigna,asks", [((22.8, 0), []), ((18.8, 78.4), [400])], ids=["it_paid_the_rest", "it_paid_the_refused_one_too"])
def test_a_specimen_the_payer_refused_never_pays_for_the_short_one(w, cigna, asks):
    """Blue Cross paid one specimen $4.00 short and refused the other. Cigna's payment beyond the share pays the $4.00. Where Cigna paid
    the refused specimen as well, that money is the refused one's, and the $4.00 stays listed."""
    _rate(w, code="88305", amount=200, allowed=98.0)
    _blue_cross(w, [_line(75.2, 94, 18.8, code="88305", amount=200), (SVC, "88305", 200, 0, [("CO", "97", 200)], {"allowed_cents": 0})])
    _cigna(w, 0, [(SVC, "88305", 200, c, [("OA", "23", round(200 - c, 2))]) for c in cigna])
    w.load([late(D(2026, 5, 19))])
    w.run(TODAY)
    got = [x["shortfall_cents"] for x in w.items(SHORT) if x["work_state"] == "work_now"]
    assert got == asks, w.items(SHORT)


@pytest.mark.parametrize("patient,asks", [(12, 3400), (28, 1800), (45, None), (46, None)])
def test_what_the_patient_paid_beyond_the_share_comes_off_too(w, patient, asks):
    """Blue Cross allowed $60.00 of its usual $94.00 and paid $48.00. In EMA the patient paid $12.00 (the share), or more, and the line
    is closed: what is over the share comes off the $34.00."""
    _rate(w)
    _blue_cross(w, [_line(48, 60, 12)])
    kk = dict(patient=2, primary=P["bcbs"], secondary=None)
    w.load([charge(F.link_no(8), amount=150, svc=D(2026, 3, 2), **kk),
            pay(F.link_no(8), F.check_no(108), 48, svc=D(2026, 3, 2), posted=D(2026, 4, 3), **kk),
            adj(F.link_no(8), "CO-45", 102 - patient, svc=D(2026, 3, 2), posted=D(2026, 4, 3), contractual=True, **kk),
            patient_paid(8, patient * 100, on_link=True, primary=P["bcbs"], secondary=None), late(D(2026, 5, 19))])
    w.run(TODAY)
    got = [(x["work_state"], x["state_rule"], x["shortfall_cents"]) for x in w.items("signal = 'UNDERPAID_VS_OWN_RATE'")]
    assert got == [("work_now", "open", asks) if asks else ("done", "paid_in_full_ema", 3400)], got
    assert _weekly(w) == {"gap": [], "listed": [(VISIT, asks)] if asks else [], "past": []}


TWO_LINES = {
    # case: (Blue Cross's allowed amount on each of the two specimens (usual $98.00), Cigna's payment on each or None, what the
    #        patient paid in EMA or None, the dollars still asked for, one figure an item)
    "nobody_else_paid": ((94, 94), None, None, [400, 400]),
    "a_second_insurer_paid_both_rests": ((94, 94), (22.8, 22.8), None, []),
    "a_second_insurer_paid_both_larger_rests": ((86, 86), (29.2, 29.2), None, []),
    "a_second_insurer_paid_the_shares_only": ((94, 94), (18.8, 18.8), None, [400, 400]),
    "a_second_insurer_paid_one_rest_of_two": ((94, 94), (22.8, 18.8), None, [400]),
    "a_second_insurer_paid_a_part_of_both_rests": ((86, 86), (23.2, 23.2), None, [1200]),
    "one_line_short_and_its_rest_paid": ((94, 98), (22.8, 19.6), None, []),
    "the_patient_paid_both_rests_in_ema": ((94, 94), None, 45.6, []),
    "the_patient_paid_one_rest_of_two_in_ema": ((94, 94), None, 41.6, [400]),
    "the_payer_paid_the_difference_on_the_other_line": ((94, 102), None, None, []),
    "the_payer_paid_most_of_it_on_the_other_line": ((94, 100), None, None, []),
    "the_payer_paid_a_part_of_it_on_the_other_line": ((86, 100), None, None, [1000]),
}


@pytest.mark.parametrize("modifier", [None, "59"])
@pytest.mark.parametrize("case", sorted(TWO_LINES))
def test_a_claims_two_lines_of_one_code_are_weighed_together(w, case, modifier):
    """Two specimens (88305) on one claim, on a line each. All the money on both, whoever paid it, is held to the usual amount for
    both: at that amount neither is short, and below it what is missing is listed once."""
    allowed, cigna, patient, asks = TWO_LINES[case]
    _rate(w, code="88305", amount=200, allowed=98.0)
    mods = [{}, {"modifiers": json.dumps([modifier])} if modifier else {}]
    lines = [_line(round(a * 0.8, 2), a, round(a * 0.2, 2), code="88305", amount=200) for a in allowed]
    _blue_cross(w, [x[:5] + ({**x[5], **m},) for x, m in zip(lines, mods)])
    if cigna:
        _cigna(w, 0, [(SVC, "88305", 200, c, [("OA", "23", round(200 - c, 2))], m) for c, m in zip(cigna, mods)])
    rows = [late(D(2026, 5, 19))]
    if patient is not None:
        kk = dict(patient=2, primary=P["bcbs"], secondary=None)
        got = round(sum(allowed) * 0.8, 2)
        rows += [charge(F.link_no(8), cpt="88305", amount=400, units=2, svc=D(2026, 3, 2), **kk),
                 pay(F.link_no(8), F.check_no(108), got, cpt="88305", svc=D(2026, 3, 2), posted=D(2026, 4, 3), **kk),
                 adj(F.link_no(8), "CO-45", round(400 - got - patient, 2), cpt="88305", svc=D(2026, 3, 2), posted=D(2026, 4, 3),
                     contractual=True, **kk),
                 patient_paid(8, round(patient * 100), cpt="88305", on_link=True, primary=P["bcbs"], secondary=None)]
    w.load(rows)
    for _ in range(2):
        w.run(TODAY)
        items = w.items(SHORT + " AND COALESCE(stale, 0) = 0")
        assert sorted(x["shortfall_cents"] for x in items if x["work_state"] == "work_now") == asks, items
    closed = {x["state_rule"] for x in items if x["work_state"] == "done"}
    # (what the payer itself paid on the other line can close the item in the run already: auto_closed)
    assert closed <= {"paid_in_full_835s" if cigna else "paid_in_full_ema" if patient else "paid_in_full_split", "auto_closed"}, closed
    weekly = _weekly(w)
    assert (weekly["gap"], sum(c for _k, c in weekly["listed"]), weekly["past"]) == ([], sum(asks), []), weekly


# ==================================================================================== the lists: a review of several visits
def _who(k: int) -> dict:
    """The k-th patient of a batch: a name and a member number of their own."""
    return {"last": "SAMPLE" + "ABCDEFGH"[k] * 3, "member": f"MEMBER7{k:05d}"}


def _batch(w, n=8, allowed=84.0, payer=BCBS) -> None:
    """The payer allowed n visits `allowed` of the usual $94.00, $18.00 of it left to each patient."""
    remit(w.s, trace=F.check_no(108), paid_on="2026-04-01", payer=payer,
          claims=[_claim([_line(allowed - 18, allowed, 18)], n=20 + k) | _who(k) for k in range(n)])


def _batch_ema(n: int, patients_paid: int | None = None) -> list:
    """EMA's claims for the batch: Blue Cross's $66.00 and a write-down of $56.00. patients_paid: instead, the $28.00 left that so
    many of the patients paid later."""
    rows = []
    for k in range(n if patients_paid is None else patients_paid):
        kk = dict(patient=_who(k)["last"] + ", DELTA", dob=D(1970, 1, 1 + k), primary=P["bcbs"], secondary=None)
        if patients_paid is None:
            rows += [charge(F.link_no(20 + k), amount=150, svc=D(2026, 3, 2), **kk),
                     pay(F.link_no(20 + k), F.check_no(108), 66, svc=D(2026, 3, 2), posted=D(2026, 4, 3), **kk),
                     adj(F.link_no(20 + k), "CO-45", 56, svc=D(2026, 3, 2), posted=D(2026, 4, 3), contractual=True, **kk)]
        else:
            rows.append(patient_paid(20 + k, 2800, on_link=True, posted=D(2026, 5, 4), **kk))
    return rows


def _batch_items(w) -> dict:
    """{(signal, state): (how many, dollars)} of the batch's items."""
    out: dict = {}
    for x in w.items("signal IN ('UNDERPAID_VS_OWN_RATE', 'SECOND_RATE') AND COALESCE(stale, 0) = 0"):
        n, cents = out.get((x["signal"], x["work_state"]), (0, 0))
        out[(x["signal"], x["work_state"])] = (n + 1, cents + x["shortfall_cents"])
    return out


@pytest.mark.parametrize("who", ["a_second_insurer", "the_patient_in_ema"])
@pytest.mark.parametrize("settled", [8, 3, 5, 0])
def test_a_review_asks_only_for_the_visits_nobody_has_paid_up(w, who, settled):
    """Blue Cross allowed eight visits $84.00 of its usual $94.00: one review, $10.00 a visit. A second insurer, or the patient,
    then paid the $28.00 left on `settled` of them. Those are paid in full and leave the review, each with its proof; the review
    asks for the others only and says how many left. Under five, the others are ordinary single items."""
    _rate(w)
    _batch(w)
    w.load(_batch_ema(8) + [late(D(2026, 4, 9))])
    w.run("2026-04-10")
    assert _batch_items(w) == {("SECOND_RATE", "work_now"): (1, 8000)}
    was = w.items("signal = 'SECOND_RATE'")[0]["finding_id"]
    if who == "a_second_insurer" and settled:
        remit(w.s, trace=F.check_no(208), paid_on="2026-04-25", payer=CIGNA, status="2",
              claims=[_claim([(SVC, "99213", 150, 28, [("OA", "23", 122)])], "2", n=20 + k) | _who(k) for k in range(settled)])
    w.load((_batch_ema(8, settled) if who == "the_patient_in_ema" else []) + [late(D(2026, 5, 19))])
    det = w.run(TODAY)
    left = 8 - settled
    want = {("UNDERPAID_VS_OWN_RATE", "done"): (settled, 1000 * settled)} if settled else {}
    if left >= 5:
        want[("SECOND_RATE", "work_now")] = (1, 1000 * left)
    elif left:
        want[("UNDERPAID_VS_OWN_RATE", "work_now")] = (left, 1000 * left)
    assert _batch_items(w) == want
    assert _counted(det, "review_visits_paid_up") == (settled, 1000 * settled), dict(det.ema_counts)
    review = w.items("signal = 'SECOND_RATE' AND COALESCE(stale, 0) = 0")
    assert [x["finding_id"] for x in review] == ([was] if left >= 5 else [])
    if settled and left >= 5:
        assert "3 of them have been paid the rest since" in json.loads(review[0]["evidence"])["note"], review[0]["evidence"]
    # a review that no longer has five visits leaves the lists by name, so the self-check never holds it there
    assert det.retired.get(was) == (None if left >= 5 else "review_paid_up")
    assert next(c for c in det.selfcheck["checks"] if c["id"] == "vanished")["status"] in ("ok", "skip")


@pytest.mark.parametrize("settled", [0, 3, 12])
@pytest.mark.parametrize("review", ["PROVIDER_RATE_GAP", "OLD_FEE_SCHEDULE"])
@pytest.mark.parametrize("store_kind", ["file", "compact"])
def test_a_visit_others_paid_up_leaves_a_clinicians_review_and_a_repricing_request_too(tmp_path, store_kind, review, settled):
    """One physician's twelve biopsies allowed $90.99 where the payer's other physicians get $112.74 are one contract review; twelve
    January visits paid $76.64, last year's price, where the new one is $82.36 are one repricing request. Another insurer then paid
    the difference on `settled` of them: those are closed on that payment, and the review asks for the others only. With all twelve
    paid it leaves the lists by name."""
    from tests import test_plan_rates as PR, test_sizes_and_rates as SR
    w = World(tmp_path, store_kind)
    if review == "PROVIDER_RATE_GAP":
        w.remit(SR.medicare_em(1, 25, SR.DOC, "127.80", "1*DOCTOR*ONE") + SR.medicare_em(40, 25, SR.DOC2, "127.80", "1*DOCTOR*TWO"),
                "20260301", payer="KY MEDICARE", payer_id="15102")
        doc = dict(npi=SR.DOC2, prov="1*DOCTOR*TWO")
        w.remit(SR.clean(100, 25, "11102", "150.00", "112.74") + SR.clean(200, 12, "11102", "150.00", "90.99", **doc), "20260601")
        first, gap, rest = 200, 2175, lambda i: SR.clm(f"CB{i:07d}C017", "2", "150.00", "21.75", SR.sv(
            "11102", "150.00", "21.75", cas="CAS*OA*23*128.25~"), i=i, **doc)
    else:
        PR.types(w, (PR.DOC, "127.80", PR.DR, 1))
        payer = dict(payer="UNITEDHEALTHCARE", payer_id="UHCTEST")
        w.remit(many(100, 25, "99213", "156.66", "76.64", cfi="16", dos="20250610"), "20250701", **payer)
        w.remit(many(200, 25, "99213", "156.66", "82.36", cfi="16", dos="20260105"), "20260310", **payer)
        w.remit(many(900, 12, "99213", "156.66", "76.64", cfi="16", dos="20260112"), "20260215", **payer)
        first, gap, rest = 900, 572, lambda i: SR.clm(f"CB{i:07d}C017", "2", "156.66", "5.72", SR.sv(
            "99213", "156.66", "5.72", cas="CAS*OA*23*150.94~", dos="20260112"), i=i, dos="20260112")
    w.run("2026-06-10")
    was = w.one(f"signal='{review}'")
    assert was["shortfall_cents"] == 12 * gap
    if settled:
        w.remit([rest(first + k) for k in range(settled)], "20260612", payer="CIGNA TEST PLAN", payer_id="CIGTEST")
    det = w.run("2026-06-20")
    got = [(r["finding_id"], r["shortfall_cents"]) for r in w.rows(f"signal='{review}'")]
    assert got == ([(was["finding_id"], (12 - settled) * gap)] if settled < 12 else []), got
    alone = [(r["work_state"], r["state_rule"], r["shortfall_cents"]) for r in w.rows("signal='UNDERPAID_VS_OWN_RATE'")]
    assert alone == [("done", "paid_in_full_835s", gap)] * settled, alone
    assert det.retired.get(was["finding_id"]) == ("review_paid_up" if settled == 12 else None)
    assert next(c for c in det.selfcheck["checks"] if c["id"] == "vanished")["status"] == "ok"


@pytest.mark.parametrize("more", [10, 16])
def test_lines_that_only_add_to_a_payment_never_make_a_review(w, more):
    """Blue Cross allowed eight visits $74.00 of its usual $94.00, then paid each $10.00 (or $16.00) more on a line that repeats
    the whole charge. $10.00 (or $4.00) is missing on each: eight items. The added $10.00 is no price of its own (a review held
    the eight lines to $94.00 each, and asked for $672.00)."""
    _rate(w)
    _batch(w, allowed=74.0)
    remit(w.s, trace=F.check_no(109), paid_on="2026-05-05", payer=BCBS,
          claims=[_claim([(SVC, "99213", 150, more, [("CO", "45", 150 - more)], {"allowed_cents": more * 100})], n=20 + k) | _who(k)
                  for k in range(8)])
    w.load([late(D(2026, 5, 19))])
    w.run(TODAY)
    got = _batch_items(w)
    assert ("SECOND_RATE", "work_now") not in got, got
    assert got[("UNDERPAID_VS_OWN_RATE", "work_now")] == (8, 8 * (2000 - 100 * more)), got


def test_claims_past_our_target_date_stay_in_the_review_that_lists_them(w):
    """A small insurer's review of eight visits is on the lists, and our own target date for it (180 days) passes. Another insurer
    had paid up five of them by then. As new items of their own the other three would come too late to be made, so the review keeps
    them: $30.00 never leaves the lists without a word."""
    small = "SILVER MUTUAL TEST"
    _rate(w, payer=small)
    _batch(w, payer=small)
    w.run("2026-04-10")
    was = w.items("signal = 'SECOND_RATE'")[0]
    assert (was["shortfall_cents"], was["appeal_deadline"]) == (8000, "2026-09-28")
    remit(w.s, trace=F.check_no(208), paid_on="2026-04-25", payer=CIGNA, status="2",
          claims=[_claim([(SVC, "99213", 150, 28, [("OA", "23", 122)])], "2", n=20 + k) | _who(k) for k in range(5)])
    det = w.run("2026-10-01")
    review = w.items("signal = 'SECOND_RATE' AND COALESCE(stale, 0) = 0")
    assert [(x["finding_id"], x["shortfall_cents"], len(json.loads(x["evidence"])["line_keys"])) for x in review] == [
        (was["finding_id"], 3000, 3)], review
    assert next(c for c in det.selfcheck["checks"] if c["id"] == "vanished")["status"] in ("ok", "skip")


@pytest.mark.parametrize("settled", [3, 8])
def test_a_review_a_person_started_keeps_its_place_and_asks_for_what_is_left(w, settled):
    """A person started the review of the eight visits. A second insurer then paid the rest of three of them (or of all): the
    same review stays Started, asks for the other five, and names the visits that left. With all eight paid it asks for $0.00
    and says there is nothing left to ask the payer."""
    from remitwatch import actions
    _rate(w)
    _batch(w)
    w.load(_batch_ema(8) + [late(D(2026, 4, 9))])
    w.run("2026-04-10")
    review = w.items("signal = 'SECOND_RATE' AND COALESCE(stale, 0) = 0")[0]
    actions.apply_status(w.conn, review["finding_id"], "in_progress", notes="invented note", at="2026-04-12T15:00:00+00:00")
    w.conn.commit()
    remit(w.s, trace=F.check_no(208), paid_on="2026-04-25", payer=CIGNA, status="2",
          claims=[_claim([(SVC, "99213", 150, 28, [("OA", "23", 122)])], "2", n=20 + k) | _who(k) for k in range(settled)])
    w.load([late(D(2026, 5, 19))])
    det = w.run(TODAY)
    now = {x["finding_id"]: x for x in w.items("signal = 'SECOND_RATE' AND COALESCE(stale, 0) = 0")}
    assert set(now) == {review["finding_id"]}
    x = now[review["finding_id"]]
    assert (x["status"], x["shortfall_cents"]) == ("in_progress", 1000 * (8 - settled)), (x["status"], x["shortfall_cents"])
    ev = json.loads(x["evidence"])
    assert sorted(row[2] for row in ev.get("left") or []) == ["the rest paid by others since"] * settled, ev.get("left")
    if settled == 8:
        assert "nothing more to ask" in (x["hint"] or "").lower(), x["hint"]
    assert next(c for c in det.selfcheck["checks"] if c["id"] == "vanished")["status"] in ("ok", "skip")


def test_a_line_with_a_price_of_its_own_never_pays_for_the_short_one(w):
    """Blue Cross allowed one specimen $94.00 of its usual $98.00, and another with modifier 22 (more work than usual) one and a half
    times the price. The second line's $147.00 is its own price: the $4.00 stays listed."""
    _rate(w, code="88305", amount=200, allowed=98.0)
    more = _line(117.6, 147, 29.4, code="88305", amount=200)
    _blue_cross(w, [_line(75.2, 94, 18.8, code="88305", amount=200), more[:5] + ({**more[5], "modifiers": json.dumps(["22"])},)])
    w.load([late(D(2026, 5, 19))])
    w.run(TODAY)
    assert [x["shortfall_cents"] for x in w.items(SHORT) if x["work_state"] == "work_now"] == [400], w.items(SHORT)
    assert _weekly(w) == {"gap": [], "listed": [(f"{F.bill_id(8)}|{SVC}|88305", 400)], "past": []}


@pytest.mark.parametrize("billed", [1, 2])
def test_money_for_a_specimen_this_answer_does_not_carry_pays_nothing_on_the_other(w, billed):
    """Blue Cross answered one specimen, $4.00 short, on a claim file with one line of the code, or with two. Cigna paid $22.80 on a line
    that names no specimen. With one on the claim file it is this one's, and pays the $4.00; with two it can be the other's."""
    _rate(w, code="88305", amount=200, allowed=98.0)
    _blue_cross(w, [_line(75.2, 94, 18.8, code="88305", amount=200)])
    _cigna(w, 0, [(SVC, "88305", 200, 22.8, [("OA", "23", 177.2)])])
    _claim_file(w, 8, [("88305", 200)] * billed)
    w.load([late(D(2026, 5, 19))])
    w.run(TODAY)
    got = [(x["work_state"], x["shortfall_cents"]) for x in w.items(SHORT)]
    assert got == ([("done", 400)] if billed == 1 else [("work_now", 400)]), w.items(SHORT)


def test_a_second_insurers_shares_never_close_two_specimens_answered_twice(w):
    """Blue Cross allowed two specimens $88.00 each of its usual $98.00, then $92.00 each in all, on a second claim. Cigna paid the share of
    each, and no more. Which of the two a second answer is for is not known, so nothing counts as the rest of either: neither closes."""
    _rate(w, code="88305", amount=200, allowed=98.0)
    _blue_cross(w, [_line(70.4, 88, 17.6, code="88305", amount=200)] * 2)
    again = (SVC, "88305", 200, 4, [("CO", "45", 108), ("OA", "B13", 70.4), ("PR", "2", 17.6)], {"allowed_cents": 9200})
    remit(w.s, trace=F.check_no(109), paid_on="2026-05-05", payer=BCBS, claims=[_claim([again, again])])
    _cigna(w, 0, [(SVC, "88305", 200, 17.6, [("OA", "23", 182.4)])] * 2, paid_on="2026-05-12")
    w.load([late(D(2026, 5, 19))])
    w.run(TODAY)
    got = [(x["work_state"], x["state_rule"], x["shortfall_cents"]) for x in w.items(SHORT) if x["payment_date"] == "2026-04-01"]
    assert got == [("work_now", "open", 1000)] * 2, got


# ====================================================================================== the weekly check (the self-audit)
def _usual(c, code: str, paid: float, n: int, *, start: int, **kw) -> None:
    """The payer's usual amount for a code: n lines allowed it before the visits judged (April 1) and two after them, so it is
    shown to be the price of their day."""
    _payer_rate(c, code, paid, n, start=start, **kw)
    _payer_rate(c, code, paid, 2, start=start + n, svc="2026-04-20", paid_on="2026-05-05", **kw)


@pytest.mark.parametrize("usual,allowed,gap", [(94, 90, 400), (94, 91.18, 282), (94, 91.19, 0), (25, 23.8, 120), (25, 24, 100),
                                               (25, 24.01, 0)])
def test_the_weekly_check_counts_the_same_short_payments_the_lists_hold(kind, usual, allowed, gap):
    """Sixty visits allowed the payer's usual amount and one, on no list, allowed less: counted from 3 percent and $1 of it, as
    the lists hold them. (It counted from $2, so a $1.20 short payment nobody listed was never missed.)"""
    c = kind.conn
    _usual(c, "99213", usual, 60, start=400)
    _visit(c, 31, "99213", allowed)
    _r, lines, _w = _short(kind)
    assert lines == ([(_key(31, "99213"), gap)] if gap else []), lines


@pytest.mark.parametrize("now,gap", [(84, 1000), (90, 400), (92, 0), (94, 0)])
@pytest.mark.parametrize("shape", NAMED + DIFFERENCE + NO_PRICE)
def test_the_weekly_check_counts_a_service_answered_twice_once(kind, shape, now, gap):
    """Testcare allowed a visit $74.00 of its usual $94.00 and answered it again with no reversal, `now` in all. No list holds
    it: what is still missing is counted once, and nothing once both answers together are within 3 percent of the usual
    amount. (Each answer was held to the $94.00 on its own: $20.00 and $10.00 counted where $10.00 was missing, and $84.00
    on a line that only added the difference.)"""
    c = kind.conn
    _usual(c, "99213", 94, 60, start=400)
    _paid_line(c, 31, 56, [("CO", "45", 76), ("PR", "2", 18)], allowed=74)
    _svc, _code, billed, paid, why, *more = _again(shape, 74, now)
    _paid_line(c, 31, paid, why, allowed=more[0]["allowed_cents"] / 100 if more else 0, charge=billed, paid_on="2026-05-02")
    got, lines = _short_gaps(kind)
    assert lines == ([(_key(31, "99213"), gap)] if gap else []), lines
    assert got == ((1, gap) if gap else (0, 0)), got


@pytest.mark.parametrize("told_apart,gap", [("a_control_number_of_its_own", 2000), ("modifier_59", 2000), ("nothing", 1000)])
def test_the_weekly_check_never_joins_two_services_of_a_day(kind, told_apart, gap):
    """Testcare allowed one visit $74.00 and, on another claim of the bill, $10.00. With a line control number of its own, or
    modifier 59, the second is another service of the day: the first is $20.00 short all the same. With nothing to tell them
    apart, the $10.00 is a part of the first's rest, and $10.00 is still missing."""
    c = kind.conn
    _usual(c, "99213", 94, 60, start=400)
    numbered = told_apart.startswith("a_control")
    _paid_line(c, 31, 74, [("CO", "45", 76)], allowed=74, lcn="1" if numbered else None)
    lk = _paid_line(c, 31, 10, [("CO", "45", 140)], allowed=10, lcn="2" if numbered else None, suffix="C002", paid_on="2026-05-02")
    if told_apart == "modifier_59":
        c.execute("UPDATE lines SET modifiers = '[\"59\"]' WHERE line_key = ?", (lk,))
        c.commit()
    got, lines = _short_gaps(kind)
    assert (got, lines) == ((1, gap), [(_key(31, "99213"), gap)]), (told_apart, lines)


def test_the_weekly_check_dates_what_is_missing_by_the_newest_answer(kind):
    """The first answer's time to dispute has passed and the newest one's has not: what is still missing can be asked for, so it
    is money on no list, not money past its window."""
    c = kind.conn
    _payer_rate(c, "99213", 94, 60, start=400, svc="2025-03-01", paid_on="2025-03-20")
    for paid_on, line in (("2025-04-01", _line(56, 74, 18)), ("2026-05-02", _again("OA-B13", 74, 84))):
        remit_line(c, paid_on, "ZZ00T0031C001", [("99213", 150, line[3], line[4], "2025-03-10", {"allowed": line[5]["allowed_cents"] / 100})])
    _r, lines, _words = _short(kind, today="2026-06-01")
    assert lines == [(_key(31, "99213", "2025-03-10"), 1000)], lines
    assert sc.audit_lists(kind.conn, "past_window", limit=10_000) == []


OWN = dict(group="BIG001")          # an employer that pays by a price list of its own


def _own_list(c) -> None:
    """The payer's rates ($94 for 99213, $130 for 99214, $70 for 17000, eighty lines each) and an employer group of its that
    pays 99213 $88 and 99214 $120 (six visits each, under a tenth of the payer's lines: no schedule of the payer's own)."""
    for i, (code, usual) in enumerate((("99213", 94), ("99214", 130), ("17000", 70))):
        _usual(c, code, usual, 80, start=400 + 100 * i)
    for i, (code, price) in enumerate((("99213", 88), ("99214", 120))):
        for n in range(6):
            _visit(c, 700 + 10 * i + n, code, price, **OWN)


@pytest.mark.parametrize("case", ["no_item_holds_it", "an_item_holds_it", "past_its_window"])
def test_a_line_of_a_plan_with_a_price_list_of_its_own_is_counted_apart(kind, case):
    """An employer pays 99213 $88 and 99214 $120, where its payer's other plans pay $94 and $130: a price list of its own, so
    none of those visits is short. Its one 17000 is allowed $56 where the others pay $70. Nothing on file says what this
    employer pays for 17000, so nothing proves it $14 short: counted apart, with its words, and no longer once its window has
    closed. Where an item holds the line, it is on a list like any other."""
    c = kind.conn
    _own_list(c)
    lk = _visit(c, 31, "17000", 56, **OWN)
    if case == "an_item_holds_it":
        add_item(c, "a" * 24, signal="UNDERPAID_VS_OWN_RATE", category="underpayment", patient_control_number="ZZ00T0031C001",
                 service_date="2026-04-01", procedure_code="17000", line_key=lk, paid_cents=5600, expected_cents=7000,
                 shortfall_cents=1400, payer_group="Testcare Health")
    r, lines, words = _short(kind, **({"today": "2029-06-01"} if case == "past_its_window" else {}))
    assert (r["gap_n"], lines) == (0, []), (case, lines)
    apart = (r.get("own_prices_n") or 0, r.get("own_prices_cents") or 0)
    assert (apart, r["listed_n"]) == {"no_item_holds_it": ((1, 1400), 0), "an_item_holds_it": ((0, 0), 1),
                                      "past_its_window": ((0, 0), 0)}[case], (case, r)
    said = ("1 line of a plan that pays by a price list of its own, or paid the code too few times to say what it pays: up to $14 "
            "below what the payer's other plans pay. Nothing on file proves that plan pays more for the code: not counted.")
    assert (said in words) == (case == "no_item_holds_it"), words


@pytest.mark.parametrize("prices,own,apart", [
    ((("99213", 88, 7), ("99214", 120, 3)), True, 1),       # ten lines at prices of its own, on two codes
    ((("99213", 88, 6), ("99214", 120, 3)), False, 0),      # nine are too few to call it a list
    ((("99213", 88, 12),), False, 0),                       # one code is that code's price, not a list
    ((("99213", 88, 6), ("99214", 120, 3), ("99213", 94, 8)), False, 6),    # half of its lines are paid as its payer's others:
                                                                            # two prices for 99213, no list
    ((("99213", 90, 7), ("99214", 125, 3)), False, 0),      # 4 percent lower is no list of its own: the $14 is short
], ids=["a_list", "too_few_lines", "one_code", "half_at_the_payers_rate", "a_few_percent_lower"])
def test_what_makes_a_price_list_of_a_plans_own(kind, prices, own, apart):
    """Ten or more clean lines of its other codes, six in ten of them at another price than the payer's usual one, on two codes or
    more. Anything less proves no list of the plan's own: its 17000 allowed $56 is $14 short of the payer's $70. (The short
    line's own code is no evidence: with one other code at a price of its own, the 17000 made the second.)"""
    c = kind.conn
    for i, (code, usual) in enumerate((("99213", 94), ("99214", 130), ("17000", 70))):
        _usual(c, code, usual, 60, start=400 + 100 * i)
    n = 700
    for code, price, many_ in prices:
        for _i in range(many_):
            n += 1
            _visit(c, n, code, price, **OWN)
    _visit(c, 31, "17000", 56, **OWN)
    r, lines, _w = _short(kind)
    assert lines == ([] if own else [(_key(31, "17000"), 1400)]), lines
    assert (r.get("own_prices_n") or 0) == apart, r


@pytest.mark.parametrize("allowed,apart", [(88, True), (74.8, True), (89, False)], ids=["the_price", "85_percent_of_it", "another"])
def test_exactly_another_such_plans_price_is_a_price(kind, allowed, apart):
    """An employer the store has seen once was allowed $88.00 for 99213, to the cent what the employer with a price list of its
    own pays, or a nurse practitioner's 85 percent of it: priced on that list, under a number too new to tell. Counted apart.
    One allowed $89.00 is $5 short of the payer's $94."""
    c = kind.conn
    _own_list(c)
    _visit(c, 31, "99213", allowed, group="NEW002")
    r, lines, _w = _short(kind)
    assert lines == ([] if apart else [(_key(31, "99213"), 500)]), lines
    assert (r.get("own_prices_n") or 0) == (1 if apart else 0), r


@pytest.mark.parametrize("case", sorted(PLANS_OTHERS))
def test_the_weekly_check_counts_a_small_difference_only_where_the_plan_does_not_say_otherwise(kind, case):
    """The lists' own cases, read by the weekly check's own rule: a visit $3.50 short of the usual $94.00 that no list holds is
    money missed, unless its plan shows a price of its own. Then it is counted apart, with its words, and the plan's other
    visits with it."""
    c = kind.conn
    others, listed = PLANS_OTHERS[case]
    for i, (code, usual) in enumerate((("99213", 94), ("99214", 130))):
        _usual(c, code, usual, 60, start=400 + 100 * i)
    n = 700
    for code, _billed, amount, many_ in others:
        for _i in range(many_):
            n += 1
            _visit(c, n, code, float(amount), **OWN)
    _visit(c, 31, "99213", 90.5, **OWN)
    r, lines, words = _short(kind)
    assert [cents for _k, cents in lines] == [350] * listed, (case, lines)
    apart = (r.get("unsure_price_n") or 0) + (r.get("own_prices_n") or 0)
    assert (apart > 0) == (not listed and case != "its_other_visits_at_a_lower_price"), (case, r)
    if r.get("unsure_price_n"):
        assert "nothing on file proves that amount was the price of" in words and "Not counted." in words, words


@pytest.mark.parametrize("case", sorted(PRICE_DAYS))
def test_the_weekly_check_reads_a_small_difference_at_the_price_of_its_day(kind, case):
    """The lists' own cases again: a visit $3.50 short of a price its payer paid only before it, or only after it, is counted
    apart. (The check never holds a visit to last year's price, so the visit of January is not counted at all.)"""
    days, day, listed = PRICE_DAYS[case]
    iso = lambda d: f"{d[:4]}-{d[4:6]}-{d[6:]}"        # noqa: E731
    for i, d in enumerate(days):
        _payer_rate(kind.conn, "99213", 94, 30, start=400 + 100 * i, svc=iso(d), paid_on="2026-05-12")
    _visit(kind.conn, 31, "99213", 90.5, svc=iso(day), paid_on="2026-05-14")
    r, lines, words = _short(kind)
    assert [cents for _k, cents in lines] == [350] * listed, (case, lines)
    assert (r.get("unsure_price_n") or 0, r.get("unsure_price_cents") or 0) == (
        (0, 0) if listed or case == "last_years_price" else (1, 350)), (case, r)


@pytest.mark.parametrize("office,short", [("KY", False), ("IN", True), (None, False)], ids=["kentucky", "indiana", "not_known"])
def test_the_weekly_check_takes_medicares_published_fee_as_paid_right(kind, office, short):
    """Phototherapy at $106.22, Medicare's fee in Indiana, on sixty visits of an Advantage plan, and one visit at $102.16,
    Medicare's fee in Kentucky: paid right in a Kentucky office, or where nothing says which office. In Indiana it is short."""
    from remitwatch import x12_837
    c, plan = kind.conn, dict(payer=dict(payer="HUMANA MEDICARE ADVANTAGE", payer_id="61101", cfi="16"), charge=210)
    _usual(c, "96910", 106.22, 60, start=400, **plan)
    _visit(c, 31, "96910", 102.16, **plan)
    x12_837.ensure_schema(c)
    if office:
        c.execute("INSERT INTO claims_837 (claim_837_key, patient_control_number, bht_created, frequency_code, billing_state) "
                  "VALUES ('K837-1', 'ZZ00T0031C001', '2026-04-02', '1', ?)", (office,))
        c.commit()
    r, lines, words = _short(kind)
    assert [cents for _k, cents in lines] == [406] * short, (lines, r)
    assert not r.get("unsure_price_n"), r


def test_a_plans_later_procedures_show_its_price_too(kind):
    """An employer's smaller excision was the claim's only procedure once, allowed $160 (the payer's usual amount is $200), and
    its second procedure twice, allowed $80: the half of $160. Three lines show the employer's $160: nothing is short. One more,
    allowed $140 as the only procedure, is $20 short of the employer's price, never $60 short of the payer's."""
    c = kind.conn
    _rates(c)
    _visit(c, 31, LES, 160, charge=LES_CHARGE, **OWN)
    for n in (32, 33, 34):
        _day(c, n, [_first(), _second(80)], **OWN)
    _visit(c, 35, LES, 140, charge=LES_CHARGE, **OWN)
    _r, lines, _w = _short(kind)
    assert lines == [(_key(35, LES), 2000)], lines


@pytest.mark.parametrize("low,apart", [(6, True), (3, False), (2, False)], ids=["one_in_four", "a_repeated_mistake", "two"])
def test_a_contract_class_paid_at_two_prices_is_counted_apart(kind, low, apart):
    """A plan's contract class (REF*CE) pays 88305 $98 on eighteen lines and $64 on six more, one line in four: two prices, and
    nothing on file proves the $64 short. On three of twenty-one, or two of twenty, the same $64 is a mistake made more than
    once: each is $34 short."""
    c = kind.conn
    _payer_rate(c, "88305", 98, 60, start=400)
    keys = [_visit(c, 600 + i, "88305", 98) for i in range(18)] + [_visit(c, 31 + i, "88305", 64) for i in range(low)]
    c.executemany("UPDATE claims SET contract_class = 'TESTCLASS7' WHERE claim_key = (SELECT claim_key FROM lines WHERE line_key = ?)",
                  [(k,) for k in keys])
    c.commit()
    r, lines, _w = _short(kind)
    assert lines == ([] if apart else [(_key(31 + i, "88305"), 3400) for i in range(low)]), lines
    assert (r.get("own_prices_n") or 0, r.get("own_prices_cents") or 0) == ((low, low * 3400) if apart else (0, 0)), r


@pytest.mark.parametrize("case,gap", [("nobody", 400), ("their_share", 400), ("the_rest_too", 0), ("two_lines", 400),
                                      ("taken_back", 400)])
def test_the_weekly_check_never_counts_a_line_the_other_payers_paid_up(kind, case, gap):
    """Testcare allowed a visit $90 of its usual $94 and paid $72. Another payer that then paid $22 (the $18 left to it and the
    $4) paid the rest: nothing is missed. One that paid its $18 did not; nor one whose $22 came back; nor one that paid $22 on a
    claim whose code Testcare answered on two lines, where the money may be the other line's."""
    c = kind.conn
    _usual(c, "99213", 94, 60, start=400)
    lines = [("99213", 150, 72, [("CO", "45", 60), ("PR", "2", 18)], SP_SVC, {"allowed": 90})]
    if case == "two_lines":
        lines.append(("99213", 150, 75.2, [("CO", "45", 56), ("PR", "2", 18.8)], SP_SVC, {"allowed": 94}))
    remit_line(c, SP_PAID, "ZZ00T0031C001", lines)
    if case != "nobody":
        paid = 18 if case == "their_share" else 22
        _paid_line(c, 31, paid, [("OA", "23", 150 - paid)], allowed=90, status="2", payer=OTHER, paid_on="2026-05-02")
        if case == "taken_back":
            _paid_line(c, 31, -paid, [("OA", "23", paid - 150)], allowed=-90, charge=-150, status="22", payer=OTHER,
                       paid_on="2026-05-10")
    got, lines = _short_gaps(kind)
    # (the other payer's $18 taken back is a line of its own on the service: each line's key then names its kind of money)
    assert lines == ([(_key(31, "99213") + ("|short_payments" if case == "taken_back" else ""), gap)] if gap else []), (case, lines)
    assert got == ((1, gap) if gap else (0, 0)), (case, got)
    other = [(x["key"], x["cents"]) for x in sc.audit_lists(kind.conn, "gap", limit=10_000) if x["category"] == "taken_back_in_window"]
    assert other == ([(_key(31, "99213") + "|takebacks|next", 1800)] if case == "taken_back" else []), (case, other)


def test_two_specimens_of_one_claim_at_a_price_in_doubt_are_counted_once(kind):
    """The payer paid 88305 $98.00 only on visits before March. Two specimens of one claim in April were allowed $94.50 each: $7.00 below
    that, counted apart as one service, never as two of $7.00."""
    c = kind.conn
    _payer_rate(c, "88305", 98, 60, start=400, charge=200, svc="2026-01-20", paid_on="2026-02-05")
    _day(c, 31, [("88305", 200, 94.5, []), ("88305", 200, 94.5, [])])
    r, lines, _words = _short(kind)
    assert lines == [] and (r.get("unsure_price_n"), r.get("unsure_price_cents")) == (1, 700), (lines, r)
