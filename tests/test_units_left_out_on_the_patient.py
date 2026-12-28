"""Units left out of a line the insurer put wholly on the patient (25 Dec 2026).

An insurer that allowed one of eleven treated spots, and put that one on the patient's deductible, paid $0: the rules for short
payments read paid lines only, so the ten it left out were on no list. The rule for lines on the patient (detect.ON_PATIENT_RATE) is
held, because a gap in price alone is often the plan's own price. Its part for units is not (ON_PATIENT_UNITS): a line billed for
several units whose allowed amount is a count of fewer, at the insurer's usual price or the plan's own, is an item, and nothing else
about a line on the patient is.

With it, what an item says of a price that is the plan's own, and of an insurer whose system holds 9.99 units on one line.

Everything here is invented: names, member numbers, provider ids, claim ids, contract classes, payer claim numbers, traces and
amounts. Each test runs on both kinds of store: the server's file and the serverless image held in memory."""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import detect, plan_price, routes, selfcheck as sc, story  # noqa: E402
from remitwatch.actions import apply_status  # noqa: E402
from tests.test_plan_price import counted, leftover  # noqa: E402
from tests.test_plan_rates import DR, claim, many, types, visit  # noqa: E402
from tests.test_short_payments_of_several_units import SHORT, failed, letter, on_patient, several  # noqa: E402
from tests.test_sizes_and_rates import DOC, World, clean, sv  # noqa: E402

CIGNA = dict(payer="CIGNA HEALTHCARE", payer_id="CIGTEST")
TODAY = "2026-06-15"
OWN = dict(cls="TRADITIONAL INDEMNITY")         # a plan of the insurer's with a price list of its own
PRICE_ONLY = "on_patient_price_only"


@pytest.fixture(params=["file", "compact"])
def kind(request):
    return request.param


@pytest.fixture
def w(tmp_path, kind):
    """Anthem's usual price for 17003 (each lesion after the first) is $5.00 a unit, read on 24 lines of one unit, and it has paid ten
    units of it in full on one line, on two visits."""
    world = World(tmp_path, kind)
    types(world, (DOC, "100.00", DR, 1))
    world.remit(clean(100, 24, "17003", "12.00", "5.00") + [several(130, 10, "50.00"), several(131, 10, "50.00")], "20260420")
    yield world
    world.store.close()


@pytest.fixture
def c(tmp_path, kind):
    """Cigna's network pays $5.00 a unit for 17003, on 25 lines of one unit and two of ten. Its traditional plan has a list of its own:
    $4.00 on four claims."""
    world = World(tmp_path, kind)
    types(world, (DOC, "100.00", DR, 1))
    world.remit(many(100, 25, "17003", "12.00", "5.00", dos="20260110") + [several(130, 10, "50.00", dos="20260112"), several(131, 10, "50.00", dos="20260113")]
                + many(140, 4, "17003", "12.00", "4.00", dos="20260301", **OWN), "20260420", **CIGNA)
    yield world
    world.store.close()


def plan_paid(i: int, n: int, allowed: str, dos: str = "20260512", **plan) -> str:
    """The traditional plan's claim (or `plan`'s) with one line of `n` units of 17003, paid at `allowed` for all of them."""
    charge = f"{n * 12:.2f}"
    return claim(i, sv("17003", charge, allowed, allowed, str(n), f"CAS*CO*45*{n * 12 - float(allowed):.2f}~", dos), charge, allowed, dos=dos, **(plan or OWN))


def drawer(w: World, row: dict) -> tuple[str, str, str]:
    """(the item's sentence on its page, its next step, its steps in one text)."""
    said = story.explain(w.store.conn, row["finding_id"], today=TODAY)
    step = story.next_step(w.store.conn, row["finding_id"], today=TODAY)
    return said["verdict"]["sentence"], step["action"], " ".join(str(x) for x in step["steps"])


def estimate(w: World, row: dict) -> str:
    """What the item's page says its figure rests on."""
    return story.next_step(w.store.conn, row["finding_id"], today=TODAY)["expected_basis"]


def form(w: World, row: dict) -> str:
    """The reason the payer's own form is filled in with."""
    return routes.values(w.store.conn, dict(row, evidence=row["ev"]), {}, {}, {"route": "rate", "action": ""}, None, False, TODAY)["reason"]


def on_the_list(w: World) -> list[dict]:
    return [r for r in w.rows(SHORT) if not r["stale"] and r["status"] in ("open", "in_progress") and r["work_state"] == "work_now"]


def test_what_the_release_holds():
    """The part for units is on; the rest of the rule for lines on the patient waits for the plans' fee schedules."""
    assert detect.ON_PATIENT_UNITS is True and detect.ON_PATIENT_RATE is False


# =============================================================================================== what is listed
def test_one_of_eleven_units_on_the_deductible_is_an_item(w):
    """Eleven spots billed, one allowed at the usual price, all of it on the deductible: the ten left out are asked for."""
    w.remit([on_patient(900, 11, "5.00")], "20260520")
    det = w.run(today=TODAY)
    row = w.one(SHORT)
    assert row["title"] == ("17003: allowed 1 of the 11 units billed at Anthem / BCBS's usual $5.00 a unit, all of it on the patient's "
                            "deductible")
    assert (row["expected_cents"], row["allowed_cents"], row["shortfall_cents"], row["work_state"]) == (5500, 500, 5000, "work_now")
    assert (row["ev"]["units_allowed"], row["ev"]["to_patient"]) == (1, {"deductible": 500}) and not failed(det), failed(det)
    said, action, steps = drawer(w, row)
    assert ("Allowed below its rate, all of it on the patient's deductible: Anthem / BCBS allowed 1 of the 11 units of 17003 billed, $5.00 "
            "against its usual $55.00 ($5.00 a unit)") in said, said
    assert action == "Ask Anthem / BCBS to allow the 10 units of 17003 it left out, at its usual $5.00 a unit ($50.00).", action
    assert "put all of it on the patient's deductible, paying $0." in steps, steps


@pytest.mark.parametrize("reason,where", [("2", "coinsurance"), ("3", "copay")])
def test_units_left_out_of_a_line_on_the_coinsurance_or_the_copay(w, reason, where):
    line = sv("17003", "132.00", "0.00", "5.00", "11", f"CAS*PR*{reason}*5.00~CAS*CO*45*127.00~")
    w.remit([claim(900, line, "132.00", "0.00")], "20260520")
    w.run(today=TODAY)
    row = w.one(SHORT)
    assert row["title"].endswith(f", all of it on the patient's {where}") and row["ev"]["to_patient"] == {where: 500}, row["title"]


def test_the_payers_own_count_of_the_units_is_read_too(w):
    """The remittance itself says one unit of eleven: the payer's count (SVC05) beside the units billed (SVC07)."""
    line = sv("17003", "132.00", "0.00", "5.00", "1", "CAS*PR*1*5.00~CAS*CO*45*127.00~", billed_units="11")
    w.remit([claim(900, line, "132.00", "0.00")], "20260520")
    w.run(today=TODAY)
    assert w.one(SHORT)["shortfall_cents"] == 5000


def test_one_of_thirteen_units_at_the_plans_own_price_says_whose_price_it_is(c):
    """The traditional plan pays $4.00 where the network pays $5.00. It allowed $4.00 for thirteen units: one unit at its own price. The
    item asks for the twelve others at that price, and no word calls it the insurer's usual one."""
    c.remit([on_patient(900, 13, "4.00", dos="20260512", **OWN)], "20260601", **CIGNA)
    det = c.run(today=TODAY)
    row = c.one(SHORT)
    assert row["title"] == "17003: allowed 1 of the 13 units billed at its plan's own $4.00 a unit (Cigna), all of it on the patient's deductible"
    assert (row["expected_cents"], row["shortfall_cents"]) == (5200, 4800) and not failed(det), (row["shortfall_cents"], failed(det))
    ev = row["ev"]
    assert (ev["units_allowed"], ev["unit_price_cents"], ev["plan_price_cents"]) == (1, 400, 400) and "$5.00 a unit" in ev["basis"], ev
    said, action, steps = drawer(c, row)
    assert "Cigna allowed 1 of the 13 units of 17003 billed, $4.00 against its plan's own $52.00 ($4.00 a unit)" in said, said
    assert action == "Ask Cigna to allow the 12 units of 17003 it left out, at its plan's own $4.00 a unit ($48.00).", action
    told, asked = letter(row), form(c, row)
    assert "allowed at $4.00, the plan's own price for 1 unit." in told and "The plan's own price for this code, as its other payments show, is $4.00 a unit, $52.00 for the 13 units." in told, told
    assert "at your plan's own $4.00 a unit it is $52.00. Please allow the units billed (underpaid by $48.00)." in asked, asked
    for words in (said, action, steps, asked):
        assert "usual" not in words, words
    assert "usual amount" not in told and "usual allowed" not in told, told


def test_units_priced_as_999_on_the_deductible(w):
    """Thirteen units priced as 9.99, the most the insurer's system holds on one line: $49.95 on the deductible, $15.05 short."""
    w.remit([on_patient(900, 13, "49.95")], "20260520")
    det = w.run(today=TODAY)
    row = w.one(SHORT)
    assert row["title"] == "17003: priced as 9.99 units of the 13 billed, at Anthem / BCBS's usual $5.00 a unit, all of it on the patient's deductible"
    assert (row["shortfall_cents"], row["ev"]["units_priced"]) == (1505, "9.99") and not failed(det), failed(det)
    assert drawer(w, row)[1] == "Ask Anthem / BCBS to reprocess the line for all 13 units of 17003, not 9.99, at its usual $5.00 a unit ($15.05 more)."


# =============================================================================================== what stays off the list
@pytest.mark.parametrize("units,allowed,short", [(4, "12.00", 800), (10, "36.00", 1400)])
def test_a_gap_in_price_alone_is_counted_and_not_listed(w, units, allowed, short):
    """No whole number of units makes the amount: the plan may simply pay that. Its fee schedule would say; until it is loaded the gap
    is counted with its dollars."""
    w.remit([on_patient(900, units, allowed)], "20260520")
    det = w.run(today=TODAY)
    assert not w.rows(SHORT) and counted(det, PRICE_ONLY) == (1, short) and not failed(det), (dict(det.ema_counts), failed(det))


@pytest.mark.parametrize("line", ["one unit under the price", "a visit at half its price", "a paid line's 85 percent"])
def test_lines_on_the_patient_of_one_unit_are_left_as_they_were(w, line):
    w.remit(clean(300, 24, "99213", "150.00", "80.00"), "20260421")
    w.remit({"one unit under the price": [on_patient(900, 1, "3.00")],
             "a visit at half its price": [claim(900, sv("99213", "150.00", "0.00", "40.00", "1", "CAS*PR*1*40.00~CAS*CO*45*110.00~", mods="25")
                                                 + sv("17003", "12.00", "5.00", "5.00", "1", "CAS*CO*45*7.00~"), "162.00", "5.00")],
             "a paid line's 85 percent": [on_patient(900, 1, "4.25")]}[line], "20260520")
    det = w.run(today=TODAY)
    assert not w.rows(SHORT) and counted(det, PRICE_ONLY) == (0, 0) and not failed(det), ([r["title"] for r in w.rows(SHORT)], failed(det))


def test_a_line_the_payer_counts_as_one_unit_waits_with_the_rest_of_the_rule(tmp_path, kind):
    """Billed as eleven units, answered as one by a payer never seen to pay several, under its price for one: a line of one unit, whatever was
    billed. Paid, it is an item. On the patient it is a gap in price, which stays held."""
    world = World(tmp_path, kind)
    types(world, (DOC, "100.00", DR, 1))
    world.remit(clean(100, 24, "17003", "12.00", "5.00"), "20260420")
    paid = sv("17003", "132.00", "3.20", "3.20", "1", "CAS*CO*45*128.80~", billed_units="11")
    owed = sv("17003", "132.00", "0.00", "3.20", "1", "CAS*PR*1*3.20~CAS*CO*45*128.80~", billed_units="11")
    world.remit([claim(900, paid, "132.00", "3.20"), claim(901, owed, "132.00", "0.00")], "20260520")
    det = world.run(today=TODAY)
    assert [(r["paid_cents"], r["shortfall_cents"]) for r in world.rows(SHORT)] == [(320, 180)] and not failed(det), \
        ([r["title"] for r in world.rows(SHORT)], failed(det))
    world.store.close()


def test_a_visit_billed_twice_on_one_line_waits_too(w):
    """A visit billed as two units and answered as one, at the price of the level below. Paid, it is an item for its level. On the patient it
    is held with the rest of the rule: a visit's units are never units left out."""
    w.remit(clean(200, 24, "99214", "250.00", "130.00") + clean(230, 24, "99213", "180.00", "90.00"), "20260421")
    owed = sv("99214", "500.00", "0.00", "90.00", "1", "CAS*PR*1*90.00~CAS*CO*45*410.00~", billed_units="2")
    paid = sv("99214", "500.00", "90.00", "90.00", "1", "CAS*CO*45*410.00~", billed_units="2")
    w.remit([claim(900, owed, "500.00", "0.00"), claim(901, paid, "500.00", "90.00")], "20260520")
    det = w.run(today=TODAY)
    assert [(r["signal"], r["paid_cents"], r["shortfall_cents"]) for r in w.rows("status='open'")] == [("DOWNCODE_RATE", 9000, 4000)] and not failed(det), \
        ([(r["signal"], r["title"], r["shortfall_cents"]) for r in w.rows("status='open'")], failed(det))


def test_a_line_on_the_patient_cut_in_part_as_bundled_waits_too(w):
    """Twelve units with $30.00 taken off as bundled and $30.00 on the deductible: the cut is held with the rest of the rule, though the
    amount is six units' as well. The same line paid is an item for its cut."""
    owed = sv("17003", "144.00", "0.00", "30.00", "12", "CAS*PR*1*30.00~CAS*CO*236*30.00~CAS*CO*45*84.00~")
    paid = sv("17003", "144.00", "30.00", "30.00", "12", "CAS*CO*236*30.00~CAS*CO*45*84.00~")
    w.remit([claim(900, owed, "144.00", "0.00")], "20260520")
    det = w.run(today=TODAY)
    assert not w.rows("status='open'") and not failed(det), ([r["title"] for r in w.rows("status='open'")], failed(det))
    w.remit([claim(901, paid, "144.00", "30.00")], "20260521")
    det = w.run(today=TODAY)
    assert [(r["paid_cents"], r["shortfall_cents"]) for r in w.rows("status='open'")] == [(3000, 3000)] and not failed(det), \
        ([(r["signal"], r["title"], r["shortfall_cents"]) for r in w.rows("status='open'")], failed(det))


def test_the_rules_for_one_unit_read_none_of_these_lines(w):
    """The rules that speak of one unit's price (a physician's at the PAs' price, a visit at half) are told of no line on the patient while
    the rest of the rule is held, whatever the payer's own count of its units says."""
    line = sv("17003", "132.00", "0.00", "4.25", "1", "CAS*PR*1*4.25~CAS*CO*45*127.75~", billed_units="11")
    w.remit([on_patient(900, 11, "5.00"), claim(901, line, "132.00", "0.00")], "20260520")
    det = w.run(today=TODAY)
    assert not det.pt_lines and [r["shortfall_cents"] for r in w.rows(SHORT)] == [5000] and not failed(det), ([r["title"] for r in w.rows(SHORT)], failed(det))


def test_both_switches_off_lists_none(w, monkeypatch):
    monkeypatch.setattr(detect, "ON_PATIENT_UNITS", False)
    w.remit([on_patient(900, 11, "5.00")], "20260520")
    det = w.run(today=TODAY)
    assert not w.rows(SHORT) and counted(det, PRICE_ONLY) == (0, 0) and not failed(det), failed(det)


def test_all_the_units_at_the_plans_own_price_are_right(c):
    c.remit([on_patient(900, 13, "52.00", dos="20260512", **OWN)], "20260601", **CIGNA)
    det = c.run(today=TODAY)
    assert not c.rows(SHORT) and not failed(det), ([r["title"] for r in c.rows(SHORT)], leftover(det))


@pytest.mark.parametrize("cls,listed", [("PERFORMANCE NETWORK", 0), (None, 1)], ids=["a plan never seen before", "the insurer's own network"])
def test_a_count_that_may_be_a_price_is_a_count_only_where_the_plans_price_is_known(c, cls, listed):
    """Ten units allowed $40.00: eight at $5.00, or ten at $4.00. A plan with no other payment of the code may pay $4.00; the insurer's
    own network pays $5.00."""
    c.remit([on_patient(900, 10, "40.00", dos="20260512", **(dict(cls=cls) if cls else {}))], "20260601", **CIGNA)
    det = c.run(today=TODAY)
    assert len(c.rows(SHORT)) == listed and counted(det, plan_price.NO_PRICE) == ((0, 0) if listed else (1, 1000)), leftover(det)


def test_a_count_at_the_usual_price_stays_at_it_where_the_plans_own_price_makes_none(c):
    """Thirteen units allowed $35.00 under the plan with its own $4.00: no whole number of units at that price, and seven at the insurer's
    usual $5.00. The line itself shows the price it was paid at: the six left out are asked for at that price."""
    c.remit([on_patient(900, 13, "35.00", dos="20260512", **OWN)], "20260601", **CIGNA)
    c.run(today=TODAY)
    row = c.one(SHORT)
    assert row["title"] == "17003: allowed 7 of the 13 units billed at Cigna's usual $5.00 a unit, all of it on the patient's deductible", row["title"]
    assert row["shortfall_cents"] == 3000 and "plan_price_cents" not in row["ev"], row["ev"]


def test_a_few_units_are_a_count_at_a_plan_never_seen_before(c):
    """No plan pays eleven units 45 cents each: $5.00 is one unit of the eleven, whatever plan it is."""
    c.remit([on_patient(900, 11, "5.00", dos="20260512", cls="PERFORMANCE NETWORK")], "20260601", **CIGNA)
    c.run(today=TODAY)
    assert c.one(SHORT)["shortfall_cents"] == 5000


# =============================================================================================== answered again, and people's items
@pytest.mark.parametrize("again", ["on the deductible", "paid"])
def test_a_later_answer_with_one_unit_more_is_listed_once(w, again):
    """Ten of twelve units allowed, then eleven: one item, on the newer answer, for the one unit still left out. The older answer's item goes,
    and what the newer answer brought is no money recovered on it: the payer is still short."""
    w.remit([on_patient(900, 12, "50.00")], "20260520")
    w.run(today=TODAY)
    w.remit([on_patient(900, 12, "55.00") if again == "on the deductible" else several(900, 12, "55.00")], "20260610")
    det = w.run(today="2026-06-20")
    left, every = on_the_list(w), w.rows(SHORT)
    assert [(r["allowed_cents"], r["shortfall_cents"]) for r in left] == [(5500, 500)] and not failed(det), ([r["title"] for r in left], failed(det))
    assert len(every) == 1 and not every[0]["recovered_cents"], [(r["title"], r["state_rule"], r["recovered_cents"], r["auto_note"]) for r in every]
    assert det.ema_counts["on_patient_answered_again"] == 1, dict(det.ema_counts)


@pytest.mark.parametrize("again", ["on the deductible", "paid"])
def test_a_later_answer_at_the_whole_charge_leaves_nothing_to_ask(w, again):
    """Twelve units billed at $48.00, less than twelve times the usual price: what is owed is the charge. Four units allowed, then all of the
    charge: the item closes on that answer, and none is made for the newer one."""
    w.remit([on_patient(900, 12, "20.00", each=4.00)], "20260520")
    w.run(today=TODAY)
    assert w.one(SHORT)["shortfall_cents"] == 2800, w.one(SHORT)["title"]
    w.remit([on_patient(900, 12, "48.00", each=4.00) if again == "on the deductible" else several(900, 12, "48.00", each=4.00)], "20260610")
    det = w.run(today="2026-06-20")
    (row,) = w.rows(SHORT)
    assert (row["allowed_cents"], row["work_state"]) == (2000, "done") and det.ema_counts["on_patient_answered_again"] == 0 and not failed(det), \
        (row["title"], row["state_rule"], dict(det.ema_counts), failed(det))


def test_an_answer_taken_back_asks_for_nothing(w):
    w.remit([on_patient(900, 12, "50.00")], "20260520")
    w.run(today=TODAY)
    back = "SVC*HC:17003*-144.00*0.00**-12~DTM*472*20260401~CAS*PR*1*-50.00~CAS*CO*45*-94.00~"
    w.remit([claim(900, back, "-144.00", "0.00", status="22")], "20260610")
    det = w.run(today="2026-06-20")
    assert not on_the_list(w) and not failed(det), ([r["title"] for r in on_the_list(w)], failed(det))


@pytest.mark.parametrize("again", ["on the deductible", "paid"])
def test_all_the_units_allowed_later_closes_it(w, again):
    w.remit([on_patient(900, 11, "5.00")], "20260520")
    w.run(today=TODAY)
    w.remit([on_patient(900, 11, "55.00") if again == "on the deductible" else several(900, 11, "55.00")], "20260610")
    det = w.run(today="2026-06-20")
    assert not on_the_list(w) and not failed(det), ([(r["title"], r["state_rule"]) for r in on_the_list(w)], failed(det))


def test_a_persons_item_stays_and_carries_the_later_answer(w):
    """Someone asked for the units left out. The insurer answers one unit more: the person's item stays, with no second one beside it."""
    w.remit([on_patient(900, 12, "50.00")], "20260520")
    w.run(today=TODAY)
    mine = w.one(SHORT)["finding_id"]
    apply_status(w.store.conn, mine, "in_progress", "Calling the payer", actor="biller", at="2026-06-02T15:00:00+00:00")
    w.store.conn.commit()
    w.remit([on_patient(900, 12, "55.00")], "20260610")
    det = w.run(today="2026-06-20")
    rows = [r for r in w.rows(SHORT) if not r["stale"]]
    assert [r["finding_id"] for r in rows] == [mine] and rows[0]["status"] == "in_progress" and not failed(det), ([r["title"] for r in rows], failed(det))


def test_a_persons_item_stays_where_the_amount_is_a_price_alone(w, monkeypatch):
    """Listed while the whole rule was on, and worked: it stays when only the part for units is on."""
    monkeypatch.setattr(detect, "ON_PATIENT_RATE", True)
    w.remit([on_patient(900, 4, "12.00")], "20260520")
    w.run(today=TODAY)
    mine = w.one(SHORT)["finding_id"]
    apply_status(w.store.conn, mine, "in_progress", "Calling the payer", actor="biller", at="2026-06-02T15:00:00+00:00")
    w.store.conn.commit()
    monkeypatch.setattr(detect, "ON_PATIENT_RATE", False)
    det = w.run(today="2026-06-20")
    row = w.one(SHORT)
    assert (row["finding_id"], row["status"], row["shortfall_cents"]) == (mine, "in_progress", 800) and not failed(det), failed(det)


def test_the_weekly_check_calls_no_such_item_settled(w):
    w.remit([on_patient(900, 11, "5.00"), on_patient(901, 13, "49.95"), on_patient(902, 4, "12.00")], "20260520")
    w.run(today=TODAY)
    ids = {r["finding_id"] for r in on_the_list(w)}
    sc.self_audit(w.store.conn, today=TODAY, force=True, why="weekly")
    wasted = {x["finding_id"] for x in sc.audit_lists(w.store.conn, "wasted", limit=1000)}
    gap = [x for x in sc.audit_lists(w.store.conn, "gap", limit=1000) if x["category"] == "short_vs_payer_rate"]
    assert len(ids) == 2 and not ids & wasted and not gap, (ids, wasted, gap)


# =============================================================================================== a price that is the plan's own
def test_a_paid_line_at_the_plans_own_price_counts_its_units(c):
    """The plan's own price came after the item was named: the count, the price a unit and the words are its plan's."""
    c.remit([plan_paid(900, 13, "4.00")], "20260601", **CIGNA)
    c.run(today=TODAY)
    row = c.one(SHORT)
    assert row["title"] == "17003: allowed 1 of the 13 units billed at its plan's own $4.00 a unit (Cigna)", row["title"]
    assert (row["shortfall_cents"], row["ev"]["units_allowed"], row["ev"]["unit_price_cents"]) == (4800, 1, 400), row["ev"]
    said, action, _steps = drawer(c, row)
    assert "Paid short: Cigna allowed 1 of the 13 units of 17003 billed, $4.00 against its plan's own $52.00 ($4.00 a unit)" in said, said
    assert action == "Ask Cigna to pay the 12 units of 17003 it left out, at its plan's own $4.00 a unit ($48.00).", action


def test_a_paid_line_between_two_counts_of_the_plans_own_price(c):
    """No whole number of units at either price: the title gives both amounts, the second as the plan's own."""
    c.remit([plan_paid(900, 13, "33.00")], "20260601", **CIGNA)
    c.run(today=TODAY)
    row = c.one(SHORT)
    assert row["title"] == "17003 x 13: allowed $33.00, its plan's own price $52.00 ($4.00 a unit)", row["title"]
    assert row["shortfall_cents"] == 1900 and "units_allowed" not in row["ev"], row["ev"]
    said, action, _steps = drawer(c, row)
    assert "Cigna allowed $33.00 for 13 units of 17003 against its plan's own $52.00 ($4.00 a unit)" in said, said
    assert action == "Ask Cigna to reprocess all 13 units of 17003 at its plan's own $4.00 a unit ($52.00).", action


def test_999_units_at_the_plans_own_price(c):
    """A plan that pays $4.30 a unit allowed $42.96 for thirteen: 9.99 units at its own price."""
    c.remit(many(150, 4, "17003", "12.00", "4.30", dos="20260301", cls="MAJOR MEDICAL"), "20260421", **CIGNA)
    c.remit([plan_paid(900, 13, "42.96", cls="MAJOR MEDICAL")], "20260601", **CIGNA)
    c.run(today=TODAY)
    row = c.one(SHORT)
    assert row["title"] == "17003: priced as 9.99 units of the 13 billed, at its plan's own $4.30 a unit (Cigna)", row["title"]
    assert (row["shortfall_cents"], row["ev"]["units_priced"]) == (1294, "9.99"), row["ev"]
    said, action, steps = drawer(c, row)
    assert "That is 9.99 units at its plan's own price" in said and "at its plan's own $4.30 a unit ($12.94 more)" in action, (said, action)
    assert "usual" not in said + action + steps, (said, steps)


def test_a_line_of_one_unit_at_the_plans_own_price_says_so_on_the_page(c):
    """A visit under a plan with a price of its own, paid short of it: the page never calls that price the usual one."""
    c.remit(many(300, 25, "99213", "150.00", "80.00", dos="20260110") + many(330, 4, "99213", "150.00", "70.00", dos="20260301", **OWN), "20260421", **CIGNA)
    c.remit([visit(900, "99213", "150.00", "55.00", dos="20260512", **OWN)], "20260601", **CIGNA)
    c.run(today=TODAY)
    row = c.one(SHORT)
    assert row["title"] == "99213 allowed $55.00 vs its plan's own price $70.00 (Cigna)", row["title"]
    said, action, _steps = drawer(c, row)
    assert "Cigna allowed $55.00 for 99213 against its plan's own $70.00" in said, said
    assert "this plan's own price ($70.00)" in action, action
    told, asked = letter(row), form(c, row)
    assert "The plan's own price for this code, as its other payments show, is $70.00." in told and "usual allowed" not in told, told
    assert "your plan's own rate for it is $70.00" in asked, asked


@pytest.mark.parametrize("on_them", [False, True], ids=["paid", "on the deductible"])
def test_the_plans_own_price_is_asked_for_up_to_the_units_the_company_pays_in_a_day(tmp_path, kind, on_them):
    """The company pays ten units a day on every plan. Twelve billed under the plan with its own price and one allowed: nine more are
    owed at that price, not eleven."""
    w = World(tmp_path, kind)
    types(w, (DOC, "100.00", DR, 1))
    w.remit(many(100, 25, "17003", "12.00", "5.00", dos="20260110") + [several(130 + k, 11 + k % 3, "50.00", dos=f"202601{12 + k}") for k in range(6)]
            + many(140, 4, "17003", "12.00", "4.00", dos="20260301", **OWN), "20260420", **CIGNA)
    w.remit([on_patient(900, 12, "4.00", dos="20260512", **OWN) if on_them else plan_paid(900, 12, "4.00")], "20260601", **CIGNA)
    w.run(today=TODAY)
    row = w.one(SHORT)
    end = ", all of it on the patient's deductible" if on_them else ""
    assert row["title"] == f"17003: allowed 1 of the 10 units Cigna pays in a day, at its plan's own $4.00 a unit{end}", row["title"]
    assert (row["expected_cents"], row["shortfall_cents"]) == (4000, 3600), (row["expected_cents"], row["shortfall_cents"])
    action = drawer(w, row)[1]
    assert action == (f"Ask Cigna to {'allow' if on_them else 'pay'} 9 more units of 17003, up to the 10 it allows in a day, at its plan's own $4.00 a unit "
                      "($36.00)."), action
    told, much = letter(row), estimate(w, row)
    assert "is $4.00 a unit, $40.00 for the 10 units the plan allows in a day." in told and "Please allow those units at that amount" in told, told
    assert "every unit billed" not in told, told
    assert much.startswith("RemitWatch's estimate: the plan's own $4.00 a unit for the 10 units of 17003 it allows in a day less what it allowed"), much
    w.store.close()


def test_a_limit_on_units_is_never_called_the_lines_charge(tmp_path, kind):
    """Twelve units allowed $32.00 where the company pays ten a day: the $50.00 is ten units at its price, not the charge."""
    w = World(tmp_path, kind)
    types(w, (DOC, "100.00", DR, 1))
    w.remit(many(100, 25, "17003", "12.00", "5.00", dos="20260110") + [several(130 + k, 11 + k % 3, "50.00", dos=f"202601{12 + k}") for k in range(6)],
            "20260420", **CIGNA)
    w.remit([several(900, 12, "32.00", dos="20260512")], "20260601", **CIGNA)
    w.run(today=TODAY)
    assert w.one(SHORT)["title"] == "17003 x 12: allowed $32.00, usual $50.00 ($5.00 a unit for the 10 units Cigna pays in a day)", w.one(SHORT)["title"]
    w.store.close()


# =============================================================================================== what went wrong, in words
usd = "${:,.2f}".format


def cents(c: int) -> str:
    return usd(c / 100)


def test_an_insurer_that_paid_more_units_on_one_line_is_never_said_to_hold_no_more():
    """"Its system holds no more on one line" beside "it has paid 12 units on one line in full" said two opposite things."""
    more = plan_price.why_short({"units_priced": "9.99", "most_units_paid": 12}, cents, str)
    assert more == ("That is 9.99 units at its usual price, the most some claim systems hold on one line. It has paid more than that before: 12 units "
                    "of this code on one line, in full."), more
    assert "no more" not in more
    alone = plan_price.why_short({"units_priced": "9.99", "most_units_paid": 1}, cents, str)
    assert alone == "That is 9.99 units at its usual price, the most some claim systems hold on one line.", alone
    own = plan_price.why_short({"units_priced": "99.99", "most_units_paid": 3, "plan_price_cents": 400}, cents, str)
    assert own == "That is 99.99 units at its plan's own price, the most some claim systems hold on one line.", own


def test_the_step_tells_the_payer_what_went_wrong(w):
    w.remit([several(900, 13, "49.95")], "20260520")
    w.run(today=TODAY)
    steps = drawer(w, w.one(SHORT))[2]
    assert ("Tell Anthem / BCBS what went wrong: 9.99 units at its usual price, the most some claim systems hold on one line. It has paid more than "
            "that before: 10 units of this code on one line, in full.") in steps, steps
