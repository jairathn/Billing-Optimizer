"""A second procedure of the day is paid at about half, and a contract's check does not call that short (insurer_map imap_lines.beside,
contracts.py). A claim does not say so where the first procedure is on another claim: a second Mohs site, a repair after it. Invented data."""
from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import contracts, detect, insurer_map_read as read  # noqa: E402
from tests import imap_world as world  # noqa: E402
from tests.test_insurer_map import ANTHEM, KINDS, PAID, UNITED, center, run, staff  # noqa: E402
from tests.test_plan_rates import claim, many, pcn, reversal, visit  # noqa: E402
from tests.test_sizes_and_rates import World, sv  # noqa: E402

CUT, REPAIR, VISIT = "11402", "12032", "99213"      # two procedures, and a visit
DAY = "20260401"


@pytest.fixture(params=KINDS)
def w(request, tmp_path):
    made = World(tmp_path, request.param)
    yield made
    made.store.close()


def office(w: World, *more: str) -> None:
    """25 excisions the plan paid at $100.00, each of a patient of their own, and what a test adds."""
    staff(w)
    w.remit(many(100, 25, CUT, "250.00", "100.00", dos="20260315") + list(more), PAID, *ANTHEM)


def beside(w: World) -> dict[str, list[int]]:
    """{claim: what the map says of each of its lines, in their order}, of the claims from 200 on."""
    out: dict[str, list[int]] = {}
    for bill, said in w.store.conn.execute("""SELECT l.patient_control_number, i.beside FROM imap_lines i JOIN lines l ON l.line_key = i.line_key
                                              ORDER BY l.patient_control_number, l.line_seq"""):
        if bill >= pcn(200):
            out.setdefault(bill, []).append(said)
    return out


def contract(w: World, fees: dict[str, int]) -> dict:
    """The check of a contract for every plan of Anthem commercial from 1 Jan 2026 on, with these fees."""
    p = next(p for p in read._plans(w.store.conn) if p["insurer"] == "Anthem")
    got = contracts.save(w.store.conn, {"kind": "fees", "name": "Ours", "target": {"insurer_id": p["insurer_id"], "lob": p["lob"]}, "starts": "2026-01-01"},
                         contracts.read_fees(None, "\n".join(f"{code}, {cents / 100:.2f}" for code, cents in fees.items()), None, {"kind": "fees"}), "the owner")
    a = contracts.contract_answer(w.store.conn, got["contract_id"])
    assert world.misfits(a, "ContractAnswer", of=contracts) == []
    return a


def test_the_two_procedures_are_ones_an_insurer_ranks():
    assert detect.is_surgical(CUT) and detect.is_surgical(REPAIR) and not detect.is_surgical(VISIT)


def test_a_line_says_whether_the_patient_had_another_procedure_that_day(w):
    two = sv(CUT, "250.00", "100.00", "100.00", "1", "CAS*CO*45*150.00~", DAY) + sv(CUT, "250.00", "50.00", "50.00", "1", "CAS*CO*45*200.00~", DAY, "59")
    refused = claim(212, sv(REPAIR, "500.00", "0.00", None, "1", "CAS*CO*50*500.00~", DAY), "500.00", "0.00", pat=211, dos=DAY)
    office(w,
           visit(200, CUT, "250.00", "100.00", pat=200, dos=DAY), visit(201, REPAIR, "500.00", "150.00", pat=200, dos=DAY),       # on another claim
           visit(202, CUT, "250.00", "50.00", pat=202, dos=DAY),                                                                # alone
           visit(203, CUT, "250.00", "100.00", pat=203, dos=DAY), visit(204, VISIT, "160.00", "72.00", pat=203, dos=DAY),          # with a visit
           visit(205, CUT, "250.00", "100.00", pat=205, dos=DAY), visit(206, REPAIR, "500.00", "150.00", pat=205, dos="20260402"),   # another day
           claim(207, two, "500.00", "150.00", pat=207, dos=DAY),                                                               # twice on one claim
           visit(211, CUT, "250.00", "100.00", pat=211, dos=DAY), refused)                                                      # the other one refused
    w.remit([visit(209, CUT, "250.00", "100.00", pat=209, dos=DAY)], PAID, *ANTHEM)
    # of another insurer (whose plan has patients enough for a row of its own)
    w.remit([visit(210, REPAIR, "500.00", "150.00", pat=209, dos=DAY)] + many(300, 12, CUT, "250.00", "100.00", dos="20260315"), PAID, *UNITED)
    run(w)
    want = {200: [1], 201: [1], 202: [0], 203: [0], 204: [0], 205: [0], 206: [0], 207: [1, 1], 209: [0], 210: [0], 211: [0]}
    said = beside(w)
    assert {i: said[pcn(i)] for i in want} == want


def test_the_same_service_answered_again_is_no_other_procedure(w):
    """Paid, taken back and paid again at another amount; and left to the patient's deductible, then paid: one excision each, whatever the number
    of answers."""
    owed = claim(201, sv(CUT, "250.00", "0.00", "100.00", "1", "CAS*CO*45*150.00~CAS*PR*1*100.00~", DAY), "250.00", "0.00", pat=201, dos=DAY)
    office(w, visit(200, CUT, "250.00", "90.00", pat=200, dos=DAY), owed)
    w.remit([reversal(200, CUT, "250.00", "90.00", pat=200, dos=DAY), visit(200, CUT, "250.00", "100.00", pat=200, dos=DAY),
             visit(201, CUT, "250.00", "100.00", pat=201, dos=DAY)], "20260422", *ANTHEM)
    run(w)
    assert set(sum(beside(w).values(), [])) == {0}


def test_a_refused_procedure_is_none_though_its_answer_names_a_price(w):
    """An insurer can send with a refusal what it would have allowed. Refused on a claim of its own, or beside the paid one, it was not done as far as the
    insurer pays: half of the fee is short then. One that is left to the patient's deductible was."""
    refused = "CAS*CO*45*200.00**50*300.00~"
    office(w, visit(200, CUT, "250.00", "50.00", pat=200, dos=DAY), claim(201, sv(REPAIR, "500.00", "0.00", "300.00", "1", refused, DAY), "500.00", "0.00", pat=200, dos=DAY),
           claim(202, sv(CUT, "250.00", "50.00", "50.00", "1", "CAS*CO*45*200.00~", DAY) + sv(REPAIR, "500.00", "0.00", "300.00", "1", refused, DAY), "750.00", "50.00", pat=202, dos=DAY),
           visit(203, CUT, "250.00", "50.00", pat=203, dos=DAY),
           claim(204, sv(REPAIR, "500.00", "0.00", "300.00", "1", "CAS*CO*45*200.00~CAS*PR*1*300.00~", DAY), "500.00", "0.00", pat=203, dos=DAY))
    run(w)
    assert beside(w) == {pcn(200): [0], pcn(202): [0], pcn(203): [1], pcn(204): [1]}
    k = contract(w, {CUT: 10000})["contract"]["check"]
    assert (k["under_n"], k["half_n"], k["short_cents"]) == (1, 1, 5000), "(of the claim with both no line is at full price: detection ranks them)"


def test_the_surgery_centers_own_claim_is_no_other_procedure(w):
    """A procedure at the surgery center is billed twice: by the clinician, and by the center for the use of its room. It is one procedure, and half of the
    clinician's fee is short. Two of them that day are two, on the clinician's claims and on the center's."""
    there = {"dos": DAY, "pos": "24"}
    office(w, visit(200, CUT, "250.00", "50.00", pat=200, **there), center(visit(200, CUT, "2500.00", "900.00", pat=200, **there)),
           visit(202, CUT, "250.00", "50.00", pat=202, **there), visit(203, REPAIR, "500.00", "300.00", pat=202, **there),
           center(visit(202, CUT, "2500.00", "450.00", pat=202, **there)), center(visit(203, REPAIR, "2500.00", "900.00", pat=202, **there)))
    run(w)
    assert beside(w) == {pcn(200): [0], pcn(202): [1], pcn(203): [1], "F" + pcn(200): [0], "F" + pcn(202): [1], "F" + pcn(203): [1]}
    k = contract(w, {CUT: 10000})["contract"]["check"]
    assert (k["under_n"], k["half_n"], k["short_cents"]) == (1, 1, 5000)


def test_a_patient_nobody_names_is_not_taken_for_another(w):
    """Two claims with no patient's name that day: nobody can say it is one person."""
    bare = [visit(i, CUT, "250.00", "50.00", dos=DAY).replace(f"NM1*QC*1*PATIENT*P{i:05d}****MI*M{i:08d}~", "NM1*QC*1~") for i in (200, 201)]
    office(w, *bare)
    run(w)
    assert beside(w) == {pcn(200): [0], pcn(201): [0]}


def test_a_second_procedure_paid_at_half_is_not_short_of_the_contract(w):
    """About half the price beside another procedure is how a second one is paid: left out and counted. A first one cut to half is short, and
    so is a second one paid a little less than the fee."""
    office(w,
           visit(200, CUT, "250.00", "50.00", pat=200, dos=DAY), visit(201, REPAIR, "500.00", "300.00", pat=200, dos=DAY),        # half, beside
           visit(202, CUT, "250.00", "50.00", pat=202, dos=DAY),                                                                # half, alone
           visit(203, CUT, "250.00", "80.00", pat=203, dos=DAY), visit(204, REPAIR, "500.00", "300.00", pat=203, dos=DAY),        # a little less, beside
           visit(205, CUT, "250.00", "100.00", pat=205, dos=DAY), visit(206, REPAIR, "500.00", "150.00", pat=205, dos=DAY))       # the repair is the second one
    run(w)
    a = contract(w, {CUT: 10000, REPAIR: 30000})
    k = a["contract"]["check"]
    assert (k["lines"], k["at_n"], k["under_n"], k["over_n"], k["half_n"]) == (30, 28, 2, 0, 2)
    assert (k["short_cents"], k["over_cents"]) == (5000 + 2000, 0)
    assert {(r["code"], r["lines"], r["under_n"], r["short_cents"]) for r in a["rows"]} == {(CUT, 28, 2, 7000), (REPAIR, 2, 0, 0)}


@pytest.mark.parametrize("allowed, half", [("25.00", 0), ("46.99", 0), ("47.00", 1), ("53.00", 1), ("53.01", 0), ("75.00", 0)])
def test_about_half_is_detections_own_band(w, allowed, half):
    office(w, visit(200, CUT, "250.00", allowed, pat=200, dos=DAY), visit(201, REPAIR, "500.00", "300.00", pat=200, dos=DAY))
    run(w)
    k = contract(w, {CUT: 10000})["contract"]["check"]
    assert (k["half_n"], k["under_n"], k["lines"]) == (half, 1 - half, 26 - half)


@pytest.mark.parametrize("allowed, how", [("100.00", "under_n"), ("50.00", "half_n"), ("70.00", "half_n"), ("60.00", "under_n")])
def test_half_is_of_what_the_plan_pays_or_of_what_was_agreed(w, allowed, how):
    """A contract agrees $140.00 and the plan pays $100.00, which is 71 percent of it: its full price beside another procedure is short like
    every other payment. Half of that price is a second procedure's, and so is half of what was agreed."""
    office(w, visit(200, CUT, "250.00", allowed, pat=200, dos=DAY), visit(201, REPAIR, "500.00", "300.00", pat=200, dos=DAY))
    run(w)
    k = contract(w, {CUT: 14000})["contract"]["check"]
    assert (k["under_n"], k["half_n"], k["at_n"], k["over_n"]) == ((26, 0, 0, 0) if how == "under_n" else (25, 1, 0, 0))


def test_a_plans_whole_price_can_be_half_of_what_was_agreed(w):
    """A contract agrees $200.00 and the plan pays $100.00 for an excision, alone or not: short, beside another procedure too. Half of the $100.00 is
    a second one's."""
    office(w, visit(200, CUT, "250.00", "100.00", pat=200, dos=DAY), visit(201, REPAIR, "500.00", "300.00", pat=200, dos=DAY),
           visit(202, CUT, "250.00", "50.00", pat=202, dos=DAY), visit(203, REPAIR, "500.00", "300.00", pat=202, dos=DAY))
    run(w)
    k = contract(w, {CUT: 20000})["contract"]["check"]
    assert (k["under_n"], k["half_n"], k["short_cents"]) == (26, 1, 26 * 10000)


@pytest.mark.parametrize("alone, halves", [(0, 24), (5, 24), (6, 0)])
def test_a_price_read_on_second_procedures_is_no_whole_price(w, alone, halves):
    """Repairs after an excision, each paid at half: the map's price of the repair is that half. One in five for a repair alone, and it is the
    plan's whole price."""
    office(w, *[x for i in range(24) for x in (visit(200 + i, CUT, "250.00", "100.00", pat=200 + i, dos=DAY), visit(300 + i, REPAIR, "500.00", "150.00", pat=200 + i, dos=DAY))],
           *[visit(400 + i, REPAIR, "500.00", "150.00", pat=400 + i, dos=DAY) for i in range(alone)])
    run(w)
    assert w.store.conn.execute("SELECT price_cents FROM imap_cells WHERE code = ?", (REPAIR,)).fetchone()[0] == 15000, "the practice is not what the test says it is"
    a = contract(w, {CUT: 10000, REPAIR: 30000})
    k = a["contract"]["check"]
    assert (k["half_n"], k["under_n"], k["at_n"]) == (halves, alone + 24 - halves, 25 + 24)


def test_payments_before_the_contract_tell_its_whole_price_too(w):
    """The contract starts in 2026. The plan paid $100.00 for the procedure alone in 2025, and what it paid since stands beside another one."""
    staff(w)
    w.remit(many(100, 25, CUT, "250.00", "100.00", dos="20251115"), "20251210", *ANTHEM)
    w.remit([x for i in range(6) for x in (visit(200 + i, CUT, "250.00", "100.00", pat=200 + i, dos=DAY), visit(300 + i, REPAIR, "500.00", "300.00", pat=200 + i, dos=DAY))],
            PAID, *ANTHEM)
    run(w)
    k = contract(w, {CUT: 20000})["contract"]["check"]
    assert (k["lines"], k["under_n"], k["half_n"]) == (6, 6, 0)


def test_half_of_the_practices_own_charge_where_that_is_lower(w):
    """A contract agrees $140.00 and one bill asks $120.00: a payer pays the lower of the two, so $60.00 is how its second procedure is paid."""
    office(w, visit(200, CUT, "120.00", "60.00", pat=200, dos=DAY), visit(201, REPAIR, "500.00", "300.00", pat=200, dos=DAY))
    run(w)
    k = contract(w, {CUT: 14000})["contract"]["check"]
    assert (k["under_n"], k["half_n"]) == (25, 1)


# what a plan pays now: $100.00 since a change inside 2026, $90.00 before it, $80.00 in 2025
PLAN = {"price_year": "2026", "price_cents": 10000, "moved_from_cents": 9000, "last_cents": 8000}


@pytest.mark.parametrize("per, year, fee, charge, units, want", [
    (5000, "2026", 16000, 50000, 1, True), (4500, "2026", 16000, 50000, 1, True), (4000, "2026", 16000, 50000, 1, False),  # this year's two prices
    (4000, "2025", 16000, 50000, 1, True), (5000, "2025", 16000, 50000, 1, False),                                         # last year's own price
    (4000, "2024", 16000, 50000, 1, False),                                                                                # no price is known of 2024
    (5000, "2027", 16000, 50000, 1, True), (4000, "2027", 16000, 50000, 1, False),                                         # the price stands until a newer one
    (8000, "2024", 16000, 50000, 1, True), (8000, "2026", 16000, 50000, 1, True),                                          # half of what was agreed
    (8000, "2026", 16000, 12000, 1, True),                                                                                 # which the charge does not cut
    (6000, "2024", 16000, 12000, 1, True), (6000, "2024", 16000, 36000, 3, True), (6000, "2024", 16000, 36000, 1, False),  # or of one unit's own charge
    (6000, "2024", 16000, None, 1, False), (6000, "2024", 16000, 0, 1, False),
    (16000, "2026", 16000, 50000, 1, False), (12000, "2026", 16000, 50000, 1, False)])
def test_what_about_half_is_read_against(per, year, fee, charge, units, want):
    assert contracts.second(per, PLAN, year, (fee, fee), charge, units) is want
    if year == "2026":
        assert contracts.second(per, PLAN | {"price_year": None, "price_cents": None, "last_cents": None, "moved_from_cents": None}, year,
                                (fee, fee), charge, units) is (per == fee // 2), "a plan without a price has the contract alone"


def lot(i: int, code: str, units: int, allowed: str, **kw) -> str:
    """A claim of one line with several of one service on it, each charged $250.00."""
    asked, kw = f"{250 * units:.2f}", {"dos": DAY, "pat": i} | kw
    return claim(i, sv(code, asked, allowed, allowed, str(units), f"CAS*CO*45*{float(asked) - float(allowed):.2f}~", DAY), asked, allowed, **kw)


def test_several_of_one_procedure_on_a_line_are_second_ones_after_the_first(w):
    """Two excisions on one line paid $150.00 are one in full and one at half, as two lines would be: not short, and counted. (Detection lists no such
    line either: several_units_surgical.) Two paid at $90.00 each are short, and so are two paid as one. Beside a repair all of them can be at half.
    A service insurers do not rank has no second one: two slides paid at three quarters are short."""
    slides = many(300, 25, "88305", "250.00", "100.00", dos="20260315")
    office(w, *slides, lot(200, CUT, 2, "150.00"), lot(201, CUT, 3, "200.00"), lot(202, CUT, 2, "200.00"), lot(203, CUT, 2, "180.00"), lot(204, CUT, 2, "100.00"),
           lot(205, CUT, 2, "100.00"), visit(206, REPAIR, "500.00", "300.00", pat=205, dos=DAY),
           lot(207, CUT, 2, "150.00"), visit(208, REPAIR, "500.00", "150.00", pat=207, dos=DAY), lot(209, "88305", 2, "150.00"))
    run(w)
    a = contract(w, {CUT: 10000, "88305": 10000})
    k = a["contract"]["check"]
    assert {r["code"]: (r["lines"], r["under_n"], r["short_cents"]) for r in a["rows"]} == {CUT: (28, 2, 2 * 1000 + 2 * 5000), "88305": (26, 1, 2 * 2500)}
    assert (k["at_n"], k["under_n"], k["half_n"]) == (25 + 1 + 25, 2 + 1, 4)


@pytest.mark.parametrize("per, units, alone, beside", [
    (7500, 2, True, True), (7350, 2, True, True), (7650, 2, True, True), (7340, 2, False, False), (7660, 2, False, False),      # one and a half, in detection's own band
    (6667, 3, True, True), (6250, 4, True, True), (7500, 3, False, False), (7500, 1, False, False),
    (5000, 2, False, True), (5000, 1, False, True), (10000, 2, False, False)])                                                  # all of them at half: only beside another
def test_what_several_on_a_line_are_read_against(per, units, alone, beside):
    plan = {"price_year": None, "price_cents": None, "last_cents": None, "moved_from_cents": None}
    assert [contracts.second(per, plan, "2026", (10000, 10000), None, units, b) for b in (False, True)] == [alone, beside]


def test_half_of_either_fee_where_nobody_knows_who_worked():
    """A PA's fee and a physician's: the row whose clinician nobody names is held to both."""
    said = [contracts.second(per, PLAN, "2024", (13600, 16000), 50000, 1) for per in (6800, 8000, 6000, 12000)]
    assert said == [True, True, False, False]


def test_a_price_that_moved_inside_the_year_has_two_halves(w):
    """$100.00 until February and $120.00 since April: half of either is a second procedure's."""
    staff(w)
    w.remit(many(100, 15, CUT, "250.00", "100.00", dos="20260210") + many(120, 15, CUT, "250.00", "120.00", dos="20260410")
            + [visit(200, CUT, "250.00", "50.00", pat=200, dos="20260212"), visit(201, REPAIR, "500.00", "300.00", pat=200, dos="20260212"),
               visit(202, CUT, "250.00", "60.00", pat=202, dos="20260412"), visit(203, REPAIR, "500.00", "300.00", pat=202, dos="20260412")], "20260504", *ANTHEM)
    run(w)
    moved = w.store.conn.execute("SELECT price_cents, moved_from_cents FROM imap_cells WHERE code = ?", (CUT,)).fetchone()
    assert tuple(moved) == (12000, 10000), "the practice is not what the test says it is"
    k = contract(w, {CUT: 12000})["contract"]["check"]
    assert (k["at_n"], k["under_n"], k["half_n"]) == (15, 15, 2)


def test_the_price_before_it_moved_is_a_whole_price_too(w):
    """$100.00 until February and $120.00 since April, for an excision alone, and a contract that agrees $200.00: the $100.00 paid beside a repair in
    February is half of what was agreed, but it is what the plan paid for one alone, so it is short like the others."""
    staff(w)
    w.remit(many(100, 15, CUT, "250.00", "100.00", dos="20260210") + many(120, 15, CUT, "250.00", "120.00", dos="20260410")
            + [visit(200, CUT, "250.00", "100.00", pat=200, dos="20260212"), visit(201, REPAIR, "500.00", "300.00", pat=200, dos="20260212")], "20260504", *ANTHEM)
    run(w)
    moved = w.store.conn.execute("SELECT price_cents, moved_from_cents FROM imap_cells WHERE code = ?", (CUT,)).fetchone()
    assert tuple(moved) == (12000, 10000), "the practice is not what the test says it is"
    k = contract(w, {CUT: 20000})["contract"]["check"]
    assert (k["under_n"], k["half_n"], k["short_cents"]) == (31, 0, 16 * 10000 + 15 * 8000)


def test_a_contract_with_nothing_but_halves_has_no_check(w):
    """What was left out says nothing of whether the contract is kept."""
    office(w, visit(200, REPAIR, "500.00", "150.00", pat=200, dos=DAY), visit(201, CUT, "250.00", "100.00", pat=200, dos=DAY))
    run(w)
    a = contract(w, {REPAIR: 30000})
    assert a["contract"]["check"] is None and a["rows"] == []


def test_the_plans_page_leaves_them_out_too(w):
    """The plan compared with its contract, and the code's own row there: the halves are in neither count. Another plan's are not this one's."""
    other = {"cls": "MAPLE PPO", "dos": DAY}
    office(w, visit(200, CUT, "250.00", "50.00", pat=200, dos=DAY), visit(201, REPAIR, "500.00", "300.00", pat=200, dos=DAY),
           visit(202, CUT, "250.00", "90.00", pat=202, dos=DAY), *many(300, 12, CUT, "250.00", "100.00", **other),
           visit(320, CUT, "250.00", "50.00", pat=320, **other), visit(321, REPAIR, "500.00", "300.00", pat=320, **other))
    run(w)
    a = contract(w, {CUT: 10000})
    contracts.confirm(w.store.conn, a["contract"]["contract_id"], "the owner")
    assert a["contract"]["check"]["half_n"] == 2 and len(a["rows"][0]["plans"]) == 2
    got = read.plan_answer(w.store.conn, a["rows"][0]["plans"][0]["plan_id"], "contract")
    row = next(r for r in got["rows"] if r["code"] == CUT)
    assert (row["contract_lines"], row["contract_under_n"], row["contract_short_cents"], row["gain_cents"]) == (26, 1, 1000, 1000)
    assert got["contracts"][0]["check"]["half_n"] == 1 and json.dumps(got).count('"half_n"') == 1
    book = contracts.Book(w.store.conn, read._plans(w.store.conn))
    book.work()                                         # (every plan read before one is asked for)
    assert [book.check(book.contracts[0], [p["plan_id"]])["half_n"] for p in a["rows"][0]["plans"]] == [1, 1]
