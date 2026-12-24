"""The weekly check reads a plan's own price as the lists do (remitwatch/plan_price.py, selfcheck._plans_own_prices).

The lists leave out a payment at its plan's own price (tests/test_plan_price.py). The weekly check works out the short payments again
without the lists, so it has to say the same: here every item is taken away after a run, and what the check then counts as money
nobody works must be exactly the lines the lists would hold, each at the same amount.

Everything here is invented: names, member numbers, provider ids, claim ids, contract classes, traces and amounts. Each test runs on
both kinds of store: the server's file and the serverless image held in memory."""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import selfcheck as sc  # noqa: E402
from tests.test_plan_price import (ANTHEM, CIGNA, HUMANA, SHORT, TODAY, TPA, _site, network, np_visits)  # noqa: E402
from tests.test_plan_rates import DR, NP2, NR, NR2, many, pcn, types, visit  # noqa: E402
from tests.test_sizes_and_rates import DOC, NP, World  # noqa: E402

FEP = dict(cls="FEDERAL EMPLOYEE PROGRAM")
FAST = dict(cls="PERFORMANCE NETWORK")


@pytest.fixture(params=["file", "compact"])
def kind(request):
    return request.param


@pytest.fixture
def w(tmp_path, kind):
    world = World(tmp_path, kind)
    types(world, (DOC, "127.80", DR, 1), (NP, "108.63", NR, 40), (NP2, "108.63", NR2, 70))
    yield world
    world.store.close()


def both(w: World) -> tuple[list, list, dict]:
    """(the lists' short payments, the weekly check's with no item on file, its row): [(claim, cents)] each."""
    w.run(today=TODAY)
    listed = sorted((r["patient_control_number"][:9], r["shortfall_cents"]) for r in w.rows(SHORT))
    w.store.conn.execute("DELETE FROM findings")
    w.store.conn.commit()
    row = sc.self_audit(w.store.conn, today=TODAY, force=True)["rows"]["short_payments"]
    found = sorted((x["key"].split("|")[0][:9], x["cents"]) for x in sc.audit_lists(w.store.conn, "gap", row="short_payments", limit=10_000))
    return listed, found, row


def a_federal_plan(w: World) -> list:
    w.remit(network("17311", "1500.00", "660.00") + [visit(300 + k, "17311", "1500.00", "610.00", dos=f"202602{k + 1:02d}", **FEP) for k in range(3)],
            "20260301", **ANTHEM)
    w.remit([visit(900, "17311", "1500.00", "610.00", dos="20260512", **FEP), visit(901, "17311", "1500.00", "540.00", dos="20260513", **FEP)],
            "20260601", **ANTHEM)
    return [(901, 7000)]


def a_product_never_seen(w: World) -> list:
    w.remit(network("88305", "190.00", "98.00"), "20260301", **CIGNA)
    w.remit([visit(900, "88305", "190.00", "74.00", dos="20260512", **FAST)], "20260601", **CIGNA)
    return []


def a_product_at_the_companys_price(w: World) -> list:
    w.remit(network("88305", "190.00", "98.00") + many(300, 2, "88305", "190.00", "98.00", dos="20260202", **FAST), "20260301", **CIGNA)
    w.remit([visit(900, "88305", "190.00", "74.00", dos="20260512", **FAST)], "20260601", **CIGNA)
    return [(900, 2400)]


def an_administrators_employers(w: World) -> list:
    w.remit([visit(100 + k, "17110", "150.00", "90.00", dos="20260110", group=f"EMP{k % 5}00") for k in range(25)], "20260301", **TPA)
    w.remit([visit(900, "17110", "150.00", "65.00", dos="20260512", group="EMPNEW"),
             visit(901, "17110", "150.00", "65.00", dos="20260513", group="EMP100")], "20260601", **TPA)
    return [(901, 2500)]


def a_price_that_moved(w: World) -> list:
    """(Four lines of forty-nine at the new price: under the tenth of them the check has always read as a second rate.)"""
    w.remit(many(100, 45, "99202", "180.00", "70.00", cfi="16", dos="20260201")
            + [visit(200 + k, "99202", "180.00", "65.00", cfi="16", dos=f"202605{k + 1:02d}") for k in range(3)], "20260520", **HUMANA)
    w.remit([visit(900, "99202", "180.00", "65.00", cfi="16", dos="20260505")], "20260601", **HUMANA)
    return []


def a_price_paid_again_since(w: World) -> list:
    w.remit(many(100, 45, "99202", "180.00", "70.00", cfi="16", dos="20260201")
            + [visit(200 + k, "99202", "180.00", "65.00", cfi="16", dos=f"202605{k + 1:02d}") for k in range(3)]
            + [visit(210, "99202", "180.00", "70.00", cfi="16", dos="20260520")], "20260530", **HUMANA)
    return [(200, 500), (201, 500), (202, 500)]


def a_visit_from_a_surgery_center(w: World) -> list:
    w.remit(many(100, 25, "99213", "156.66", "98.00", cfi="16", dos="20260110")
            + many(300, 3, "99213", "156.66", "71.00", cfi="16", dos="20260112", pos="24"), "20260301", **HUMANA)
    w.remit([visit(900, "99213", "156.66", "71.00", cfi="16", dos="20260512"), visit(901, "99213", "156.66", "71.00", cfi="16", dos="20260513")],
            "20260601", **HUMANA)
    _site(w, [900])
    return [(901, 2700)]


def a_surgery_center_with_no_price(w: World) -> list:
    w.remit(many(100, 25, "99213", "156.66", "98.00", cfi="16", dos="20260110"), "20260301", **HUMANA)
    w.remit([visit(900, "99213", "156.66", "66.00", cfi="16", dos="20260512")], "20260601", **HUMANA)
    _site(w, [900])
    return []


def a_nurse_practitioners_85_percent(w: World) -> list:
    w.remit(many(100, 25, "17000", "120.00", "70.00", dos="20260110") + np_visits(420, 5, "17110", "150.00", "76.50", "20260406", npi=NP2, prov=NR2)
            + many(300, 12, "17110", "150.00", "90.00", dos="20260112"), "20260430", **CIGNA)
    w.remit([visit(900, "17000", "120.00", "59.50", npi=NP, prov=NR, dos="20260512")], "20260601", **CIGNA)
    return []


CASES = (a_federal_plan, a_product_never_seen, a_product_at_the_companys_price, an_administrators_employers, a_price_that_moved,
         a_price_paid_again_since, a_visit_from_a_surgery_center, a_surgery_center_with_no_price, a_nurse_practitioners_85_percent)


@pytest.mark.parametrize("case", CASES, ids=[c.__name__ for c in CASES])
def test_the_weekly_check_counts_the_short_payments_the_lists_would_hold(w, case):
    want = [(pcn(i)[:9], cents) for i, cents in case(w)]
    listed, found, row = both(w)
    assert listed == want, (case.__name__, listed)
    assert found == want, (case.__name__, found, row.get("own_prices_n"), row.get("no_facility_rate_n"))


@pytest.mark.parametrize("case,note,cents", [(a_product_never_seen, "own_prices", 2400), (an_administrators_employers, "own_prices", 2500),
                                             (a_surgery_center_with_no_price, "no_facility_rate", 3200)])
def test_a_plan_with_no_price_known_is_counted_apart_with_its_dollars(w, case, note, cents):
    """Nothing says what the plan pays: no money missed, and the page still names it."""
    case(w)
    _listed, _found, row = both(w)
    assert (row.get(f"{note}_n"), row.get(f"{note}_cents")) == (1, cents), row


def test_a_payment_left_to_the_deductible_shows_the_plans_price_too(w):
    """The federal plan's other three payments of the code went to the patients' deductible: it priced each at $610.00, so $610.00 is its
    price, for the lists and for the check."""
    from tests.test_plan_rates import claim
    from tests.test_sizes_and_rates import sv
    ded = [claim(300 + k, sv("17311", "1500.00", "0", "610.00", "1", "CAS*CO*45*890.00~CAS*PR*1*610.00~", f"202602{k + 1:02d}"), "1500.00", "0",
                 dos=f"202602{k + 1:02d}", **FEP) for k in range(3)]
    w.remit(network("17311", "1500.00", "660.00") + ded, "20260301", **ANTHEM)
    w.remit([visit(900, "17311", "1500.00", "610.00", dos="20260512", **FEP)], "20260601", **ANTHEM)
    listed, found, row = both(w)
    assert (listed, found) == ([], []), (listed, found, row.get("own_prices_n"))
