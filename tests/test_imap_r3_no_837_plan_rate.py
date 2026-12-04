"""Independent check of the insurer map, round 2 (unit 4 with SBR03; from 7b01cf7, not mended by 8a11227): a product's
claims that have no 837 on file are measured against the payer's network rate instead of the product's own.

A named PPO product pays 80 percent of the network fees (99213 at $60.92 against the network's $76.15) on 38 clean lines,
plus 6 lines at a routine lower amount. The 837s of most of its claims carry a group number (SBR03); three paid claims, one
denied 99213 and one 99213 paid $50.00 have no 837 on file. The release before read the whole product apart by its contract
class: the denial was sized at the product's $60.92 and the $50.00 line was $10.92 short. The map reads the claims whose
837 names the group apart as an employer group, and the product's other claims (too few to be read apart on their own)
in the payer group, so they are measured against the network's $76.15: the denial is sized $15.23 too high and the $50.00
line is listed $26.15 short instead of $10.92. The payer group is its own rate base here, where the map must change no
dollar; nothing about these claims changed but whether an 837 is on file. 8a11227's own guard test
(test_a_group_holding_part_of_a_products_lines_is_a_schedule_of_its_own_beside_the_products_other_lines) keeps such lines
apart from the group, which holds them to the product's rate only when they are ten clean lines or more.

Everything is invented: payer, payer id, plan name, group number, claim ids and amounts. Both kinds of store."""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch.x12_837 import DDL as DDL_837, ensure_schema  # noqa: E402
from tests.test_plan_rates import DR, claim, many, pcn, types, visit  # noqa: E402
from tests.test_sizes_and_rates import DOC, World, sv  # noqa: E402

NET = (("11102", "150.00", "112.74"), ("99213", "156.66", "76.15"), ("17000", "90.00", "73.45"))
PLAN, GROUP = "TEST PPO HRA", "G0000009"
NO_837 = {600, 601, 610}        # three of the product's paid claims whose 837 is not on file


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


def test_a_plans_claims_with_no_837_are_measured_by_the_plans_own_rate(tmp_path, kind):
    w = World(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1))
    claims = (_network(100) + _at_share(600, (4, 30, 4), 0.8, cls=PLAN) + many(660, 6, "99213", "156.66", "42.64", cls=PLAN)
              + [claim(740, sv("99213", "156.66", "0.00", None, "1", "CAS*CO*16*156.66~"), "156.66", "0.00", cls=PLAN),
                 visit(741, "99213", "156.66", "50.00", cls=PLAN)])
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
    got = {r["patient_control_number"]: (r["signal"], r["expected_cents"], r["shortfall_cents"])
           for r in w.rows(f"patient_control_number IN ('{pcn(740)}', '{pcn(741)}')")}
    # the release before: the product's own 99213 rate, $60.92, for both
    assert got == {pcn(740): ("DENIED_MISSING_INFO", 6092, 6092), pcn(741): ("UNDERPAID_VS_OWN_RATE", 6092, 1092)}, got
    w.store.close()
