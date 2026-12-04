"""What titles call a plan read apart (the insurer map, unit 5).

A plan that pays fees of its own (an employer group, a product type or a named product read apart from its rate base:
Detector._plan_schedules) is named in an item's title by its insurer product's short name (insurer_key.display_label,
short: the family, its line of business and its type). A title never holds a group number, an internal label or a '#'
label: the letters to the payer quote it. An item of a line read in its payer group keeps its title, and no item's id or
dollars change.

Everything here is invented: payer and plan names, group numbers, member numbers, NPIs, claim ids and amounts. Each test
runs on both kinds of store: the server's file and the serverless image held in memory."""
from __future__ import annotations

import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import detect  # noqa: E402
from remitwatch import ema_reports as er  # noqa: E402
from remitwatch import insurer_key as ik  # noqa: E402
from tests.test_plan_rates import DR, claim, many, pcn, types, visit  # noqa: E402
from tests.test_product_rates import at_share, network, splits  # noqa: E402
from tests.test_sizes_and_rates import DOC, World, sv  # noqa: E402

GROUP = "G0000001"                          # an invented employer group number
GROUP_LABEL = ik.split_label("g", GROUP)    # its internal label: never on a page or in a title
PLAN = dict(group=GROUP, cls="TEST PPO HRA")
KEYED = re.compile(r"#[0-9a-f]{6}")


@pytest.fixture(params=["file", "compact"])
def kind(request):
    return request.param


def world(tmp_path, kind: str, extra: list[str], *, cls: str = "TEST PPO HRA", per: tuple[int, int, int] = (20, 4, 4),
          salted: bool = False) -> tuple[World, detect.Detector]:
    """Anthem-like network fees (a biopsy $112.74, a visit $76.15, a destruction $73.45) and one employer plan (GROUP, a PPO
    product `cls`) paying 80 percent of them, read apart by its group, with the `extra` claims. `salted`: the store has its
    key salt (reading an EMA report makes it)."""
    w = World(tmp_path, kind)
    if salted:
        er.key_salt(w.store.conn)
    types(w, (DOC, "127.80", DR, 1))
    w.remit(network(100) + at_share(500, per, 0.8, group=GROUP, cls=cls) + extra, "20260601", payer="ANTHEM", payer_id="ANTTEST")
    det = w.run(today="2026-06-15")
    assert [(k[0], v) for k, v in splits(det).items()] == [("g", ("g", "Anthem / BCBS"))], splits(det)
    return w, det


def two(i: int, biopsy: str, destruction: str, **kw) -> str:
    """One claim of a biopsy (11102) and a destruction (17000), each allowed what it says."""
    return claim(i, sv("11102", "150.00", biopsy, biopsy, "1", f"CAS*CO*45*{150 - float(biopsy):.2f}~")
                 + sv("17000", "90.00", destruction, destruction, "1", f"CAS*CO*45*{90 - float(destruction):.2f}~"),
                 "240.00", f"{float(biopsy) + float(destruction):.2f}", **kw)


def titles(w: World) -> dict:
    return {(r["signal"], r["patient_control_number"]): (r["expected_cents"], r["shortfall_cents"], r["title"])
            for r in w.rows("category='underpayment'")}


def never_raw(text: str | None, *raw: str) -> None:
    for x in (GROUP, GROUP_LABEL, "#plan:") + raw:
        assert x not in (text or ""), (x, text)


# =============================================================================================== titles
def test_a_short_line_of_a_plan_read_apart_names_the_plan_in_its_title(tmp_path, kind):
    """The plan's biopsy allowed $78.92 is short of the plan's own $90.19: its title names the plan, 'Anthem commercial
    PPO', never the payer group, the group number or a label. A network biopsy allowed the same is short of $112.74 and
    keeps its title, which names its payer group. Each item's id is its line's: a title is no part of an id."""
    w, _det = world(tmp_path, kind, [visit(900, "11102", "150.00", "78.92"), visit(901, "11102", "150.00", "78.92", **PLAN)])
    assert titles(w) == {
        ("UNDERPAID_VS_OWN_RATE", pcn(900)): (11274, 3382, "11102 allowed $78.92 vs usual $112.74 (Anthem / BCBS)"),
        ("UNDERPAID_VS_OWN_RATE", pcn(901)): (9019, 1127, "11102 allowed $78.92 vs usual $90.19 (Anthem commercial PPO)")}, titles(w)
    for r in w.rows("category='underpayment'"):
        assert r["finding_id"] == detect._fid("UNDERPAID_VS_OWN_RATE", r["line_key"])
        never_raw(r["title"])
        assert not KEYED.search(r["title"]), r["title"]
    w.store.close()


def test_a_plans_highest_valued_procedure_cut_as_the_second_one_names_the_plan(tmp_path, kind):
    """The plan's biopsy (its own rate $90.19) cut to $45.10 on a claim whose destruction it paid in full ($58.76): on
    five other claims billing both, the payer ranked the biopsy first, so the full rate was due. The title names the plan."""
    w, _det = world(tmp_path, kind, [two(950 + k, "112.74", "36.73") for k in range(5)] + [two(960, "45.10", "58.76", **PLAN)])
    assert titles(w) == {("UNDERPAID_VS_OWN_RATE", pcn(960)): (
        9019, 4509, "11102 allowed $45.10 vs usual $90.19 (Anthem commercial PPO): cut as a second procedure although it is "
                    "the highest-valued one on the claim")}, titles(w)
    w.store.close()


def test_a_plans_split_day_names_the_plan(tmp_path, kind):
    """A patient's biopsy and destruction of one day on two claims of the plan: the biopsy, the higher-valued at the plan's
    own rates ($90.19 against $58.76), cut to $45.10, the destruction paid in full. The day's item names the plan."""
    w, _det = world(tmp_path, kind, [visit(960, "11102", "150.00", "45.10", pat=960, dos="20260402", **PLAN),
                                     visit(961, "17000", "90.00", "58.76", pat=960, dos="20260402", **PLAN)], per=(20, 4, 20))
    assert titles(w) == {("UNDERPAID_VS_OWN_RATE", pcn(960)): (
        9019, 1571, "11102 allowed $45.10 vs usual $90.19 (Anthem commercial PPO): cut as a second procedure although it is "
                    "the highest-valued one that day; $15.71 net with the other claim")}, titles(w)
    w.store.close()


def test_a_routine_lower_amount_in_a_plan_read_apart_is_titled_by_the_plan(tmp_path, kind):
    """Five of the plan's biopsies allowed $81.17 against its own $90.19, and five network biopsies allowed $101.47 against
    $112.74: two routine-rate reviews. The plan's review names the plan; the network's names its payer group, as before."""
    w, _det = world(tmp_path, kind, many(700, 5, "11102", "150.00", "81.17", **PLAN) + many(800, 5, "11102", "150.00", "101.47"))
    # two reviews of one signal and no claim: listed, not keyed by (signal, claim)
    got = sorted((r["signal"], r["expected_cents"], r["shortfall_cents"], r["title"]) for r in w.rows("category='underpayment'"))
    assert got == [
        ("SECOND_RATE", 45095, 4510, "Anthem commercial PPO allowed 11102 at $81.17 instead of its usual $90.19 on 5 lines in 2026 "
                                     "(90% of usual)"),
        ("SECOND_RATE", 56370, 5635, "Anthem / BCBS allowed 11102 at $101.47 instead of its usual $112.74 on 5 lines in 2026 "
                                     "(90% of usual)")], got
    for r in w.rows("category='underpayment'"):
        never_raw(r["title"])
    w.store.close()
