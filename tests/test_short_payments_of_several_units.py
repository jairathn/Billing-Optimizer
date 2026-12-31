"""A line of several units, paid short of the payer's own price per unit.

The rule for short payments read lines of one unit only, so a line of two units or more paid short was on no list: twelve
lesions treated and ten paid, a slide read four times at less than four times its price. Each is now held to the payer's own
usual amount per unit, with the checks a one-unit line has, and only where the payer is known to pay several units of the
code: some codes are paid once a day however many units are billed. What it does not list is counted with its dollars.

Everything here is invented: names, member numbers, provider ids, claim ids, payer claim numbers, traces and amounts. Each
test runs on both kinds of store: the server's file and the serverless image held in memory."""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import appeals, detect, routes, selfcheck, states, story  # noqa: E402
from remitwatch.actions import apply_status  # noqa: E402
from remitwatch.detect import _fid  # noqa: E402
from remitwatch.mpfs import medicare_amount  # noqa: E402
from remitwatch.x12_837 import DDL as DDL_837  # noqa: E402
from tests.test_own_limit_on_the_pages import HOSTS  # noqa: E402
from tests.test_plan_rates import DR, NR, claim, pcn, reversal, types, visit  # noqa: E402
from tests.test_sizes_and_rates import DOC, NP, World, clean, clm, paid, sv  # noqa: E402
from tests.test_step_from_evidence import _env, _says  # noqa: E402, F401

ANTHEM = "Anthem / BCBS"
CIGNA = {"payer": "CIGNA HEALTHCARE", "payer_id": "CIGNA"}
TODAY = "2026-06-15"
SHORT = "signal='UNDERPAID_VS_OWN_RATE'"


@pytest.fixture(params=["file", "compact"])
def kind(request):
    return request.param


@pytest.fixture
def w(tmp_path, kind):
    """A store where Anthem's usual amount for 17003 (each lesion after the first) is $5.00 a unit, read on 24 lines of one unit,
    and it has paid ten units of it in full on one line, on two visits."""
    world = World(tmp_path, kind)
    types(world, (DOC, "100.00", DR, 1))
    world.remit(clean(100, 24, "17003", "12.00", "5.00") + [several(130, 10, "50.00"), several(131, 10, "50.00")], "20260420")
    yield world
    world.store.close()


@pytest.fixture
def on_patient_rated(monkeypatch):
    """The rule for lines the payer put wholly on the patient switched on (detect.ON_PATIENT_RATE), whatever the release holds."""
    monkeypatch.setattr(detect, "ON_PATIENT_RATE", True)


def several(i: int, n: int, allowed: str, code: str = "17003", each: float = 12.00, **kw) -> str:
    """A claim with one line of `n` units, charged `each` a unit and paid at `allowed` for all of them."""
    return paid(i, code, f"{n * each:.2f}", allowed, units=str(n), **kw)


def on_patient(i: int, n: int, allowed: str, code: str = "17003", each: float = 12.00, **kw) -> str:
    """The same line with all of the allowed amount on the patient's deductible, so paid $0."""
    line = sv(code, f"{n * each:.2f}", "0.00", allowed, str(n), f"CAS*PR*1*{allowed}~CAS*CO*45*{n * each - float(allowed):.2f}~", kw.get("dos", "20260401"))
    return claim(i, line, f"{n * each:.2f}", "0.00", **kw)


def one_of(i: int, n: int, allowed: str, code: str = "96900", each: float = 60.00, **kw) -> str:
    """A claim with one line of `n` units of which the payer says it paid one (SVC05 1, SVC07 `n`), at `allowed`."""
    charge = f"{n * each:.2f}"
    line = sv(code, charge, allowed, allowed, "1", f"CAS*CO*45*{n * each - float(allowed):.2f}~", kw.get("dos", "20260401"), billed_units=str(n))
    return clm(pcn(i), "1", charge, allowed, line, i=i, **kw)


def count(det, name: str) -> tuple[int, int]:
    return det.ema_counts.get(name, 0), det.ema_counts.get(f"{name}_cents", 0)


def failed(det) -> list:
    """The self-checks of the run that did not pass (the age of these invented feeds apart): an item that left with no reason is one."""
    return [c for c in det.selfcheck["checks"] if c["status"] not in ("ok", "skip") and c["id"] != "feed_835"]


def steps_after_a_dispute(w, monkeypatch, finding_id: str) -> tuple[str, str]:
    """(the item's last step once a dispute sent in June brought no answer, its next step on a day that may explain the amount)."""
    with monkeypatch.context() as m:
        m.setattr(states, "short_check", lambda conn, fx: {"kind": "reduced", "text": "this looks like a surgery-center day"})
        action = story.next_step(w.store.conn, finding_id, today=TODAY)["action"]
    apply_status(w.store.conn, finding_id, "appealed", "Asked the payer", actor="biller", at="2026-06-16T15:00:00+00:00")
    w.store.conn.commit()
    w.run(today="2026-08-20")
    return story.next_step(w.store.conn, finding_id, today="2026-08-20")["steps"][-1], action


# =============================================================================================== what is listed
def test_ten_of_twelve_units_paid_is_an_item_that_says_so(w):
    """Twelve units billed, ten paid at the payer's price: the item says how many, not a price per unit nobody set."""
    w.remit([several(900, 12, "50.00")], "20260520")
    det = w.run(today=TODAY)
    row = w.one(SHORT)
    assert row["title"] == "17003: allowed 10 of the 12 units billed at Anthem / BCBS's usual $5.00 a unit"
    assert (row["expected_cents"], row["allowed_cents"], row["shortfall_cents"]) == (6000, 5000, 1000)
    assert row["finding_id"] == _fid("UNDERPAID_VS_OWN_RATE", row["line_key"])          # the id a one-unit item of the line has
    assert (row["category"], row["actionable"], row["work_state"]) == ("underpayment", "appeal", "work_now")
    ev = row["ev"]
    assert {k: ev.get(k) for k in ("units_billed", "units_allowed", "unit_price_cents", "most_units_paid")} == \
        {"units_billed": 12, "units_allowed": 10, "unit_price_cents": 500, "most_units_paid": 10}, ev
    assert ev["usual_n"] >= 24 and ev["usual_share"] >= 0.6 and ev["basis"], ev
    assert not failed(det), failed(det)


def test_a_line_paid_a_price_between_two_counts_names_both_amounts(w):
    """Four units allowed $12.00 where four are worth $20.00: no whole number of units, so the title gives the amounts."""
    w.remit([several(900, 4, "12.00")], "20260520")
    w.run(today=TODAY)
    row = w.one(SHORT)
    assert row["title"] == "17003 x 4: allowed $12.00, usual $20.00 ($5.00 a unit)"
    assert (row["expected_cents"], row["shortfall_cents"]) == (2000, 800)
    assert "units_allowed" not in row["ev"] and row["ev"]["units_billed"] == 4 and row["ev"]["most_units_paid"] == 10, row["ev"]


def test_a_code_that_is_no_procedure_is_read_too(w):
    """Slides read (88305): the payer pays several on one line, and one line of four was allowed less."""
    w.remit(clean(300, 24, "88305", "150.00", "70.00") + [several(330, 3, "210.00", "88305", 150.00)], "20260420")
    w.remit([several(900, 4, "210.00", "88305", 150.00)], "20260520")
    w.run(today=TODAY)
    row = w.one(SHORT)
    assert row["title"] == "88305: allowed 3 of the 4 units billed at Anthem / BCBS's usual $70.00 a unit"
    assert (row["expected_cents"], row["shortfall_cents"], row["ev"]["most_units_paid"]) == (28000, 7000, 3)


def test_the_charge_caps_what_the_units_are_worth(w):
    """Four units charged $4.50 each are worth the $18.00 charged, not the $20.00 the payer's price makes."""
    w.remit([several(900, 4, "12.00", each=4.50)], "20260520")
    w.run(today=TODAY)
    row = w.one(SHORT)
    assert (row["expected_cents"], row["shortfall_cents"]) == (1800, 600)
    assert row["title"] == "17003 x 4: allowed $12.00, usual $18.00 ($5.00 a unit, capped at the line's charge)"
    assert "capped at the line's charge" in row["ev"]["basis"]
    said = story.explain(w.store.conn, row["finding_id"], today=TODAY)["verdict"]["sentence"]
    step = story.next_step(w.store.conn, row["finding_id"], today=TODAY)
    assert "against its usual $18.00 ($5.00 a unit, up to the charge)" in said, said
    assert step["action"] == "Ask Anthem / BCBS to reprocess all 4 units of 17003 at its usual $5.00 a unit ($18.00, up to the line's charge)."
    assert "$5.00 a unit for the 4 units of 17003, up to the line's charge, less" in step["expected_basis"], step["expected_basis"]


def test_units_left_out_of_a_line_on_the_patients_deductible(w, on_patient_rated):
    """Ten of twelve units allowed, all of it on the deductible: the two left out are short all the same, the patient's to pay or the payer's
    once the deductible is met (the owner's rule for a line of one unit). The words ask the payer to allow them, not to pay them."""
    w.remit([on_patient(900, 12, "50.00")], "20260520")
    det = w.run(today=TODAY)
    row = w.one(SHORT)
    assert row["title"] == ("17003: allowed 10 of the 12 units billed at Anthem / BCBS's usual $5.00 a unit, all of it on the patient's "
                            "deductible")
    assert (row["expected_cents"], row["shortfall_cents"], row["ev"]["to_patient"]) == (6000, 1000, {"deductible": 5000})
    assert row["work_state"] == "work_now" and not failed(det), failed(det)
    said = story.explain(w.store.conn, row["finding_id"], today=TODAY)["verdict"]["sentence"]
    assert ("Allowed below its rate, all of it on the patient's deductible: Anthem / BCBS allowed 10 of the 12 units of 17003 billed, $50.00 "
            "against its usual $60.00 ($5.00 a unit)") in said and "$10.00 less, and paid $0." in said, said
    step = story.next_step(w.store.conn, row["finding_id"], today=TODAY)
    assert step["action"] == "Ask Anthem / BCBS to allow the 2 units of 17003 it left out, at its usual $5.00 a unit ($10.00).", step["action"]
    assert "put all of it on the patient's deductible" in " ".join(step["steps"])
    told = letter(row)
    for words in ("Please allow every unit billed at that amount, or send the plan's written limit on units for this code.",
                  "Requested action: reprocess at the expected allowed amount of $60.00, with the member's cost share"):
        assert words in told, (words, told)
    f = dict(row, evidence=row["ev"])
    asked = routes.values(w.store.conn, f, {}, {}, {"route": "rate", "action": ""}, None, False, TODAY)["reason"]
    assert asked.endswith("Please allow the units billed (underpaid by $10.00)."), asked


@pytest.mark.parametrize("units_on, short", [(True, [1000]), (False, [])], ids=["its part for units on", "that part off too"])
def test_a_line_on_the_patient_while_that_rule_is_held(w, monkeypatch, units_on, short):
    """The rule for lines on the patient is held but for its part for units (detect.ON_PATIENT_UNITS, 25 Dec 2026): ten of twelve units on
    the deductible is an item for the two left out. With that part off as well, no line on the patient is read."""
    monkeypatch.setattr(detect, "ON_PATIENT_RATE", False)
    monkeypatch.setattr(detect, "ON_PATIENT_UNITS", units_on)
    w.remit([on_patient(900, 12, "50.00")], "20260520")
    det = w.run(today=TODAY)
    assert [r["shortfall_cents"] for r in w.rows(SHORT)] == short and not failed(det), failed(det)


def test_a_line_on_the_patient_a_few_percent_short_waits_for_a_certain_price_and_is_listed_from_a_dollar(w, on_patient_rated):
    """Eight units allowed $38.40 of $40.00, on the deductible: $1.60, 4 percent. Listed once the payer's price is shown on both sides
    of the visit's day; the same line paid by the payer is no short payment, at 4 percent. Four units $0.80 short stay off the lists,
    counted as items under a dollar. Three units $1.50 short are 10 percent short: no small difference, however few the dollars."""
    w.remit([on_patient(900, 8, "38.40", dos="20260502"), on_patient(902, 3, "13.50", dos="20260502"),
             on_patient(903, 4, "19.20", dos="20260502")], "20260520")
    det = w.run(today=TODAY)
    assert {r["patient_control_number"]: r["shortfall_cents"] for r in w.rows(SHORT)} == {pcn(902): 150}
    assert count(det, "small_short_other_day") == (2, 240)
    w.remit(clean(141, 2, "17003", "12.00", "5.00", dos="20260510"), "20260525")
    det = w.run(today=TODAY)
    assert {r["patient_control_number"]: r["shortfall_cents"] for r in w.rows(SHORT)} == {pcn(900): 160, pcn(902): 150}
    assert count(det, "under_a_dollar") == (1, 80)


def test_a_line_on_the_patient_at_its_own_plans_amount_is_only_counted(w, on_patient_rated):
    """Another visit under the same group number was allowed $4.00 for one unit: four units at $16.00 on the deductible are that plan's
    price, as one unit is. The same line under no plan's number is short."""
    w.remit([visit(890, "17003", "12.00", "4.00", group="TESTGRP77")], "20260510")
    w.remit([on_patient(900, 4, "16.00", group="TESTGRP77"), on_patient(901, 4, "16.00")], "20260520")
    det = w.run(today=TODAY)
    assert [r["patient_control_number"] for r in w.rows(SHORT) if r["ev"].get("units_billed")] == [pcn(901)]
    assert count(det, "several_units_own_price") == (1, 400), dict(det.ema_counts)


def test_the_deductible_line_answered_again_in_full_closes_the_item(w, on_patient_rated):
    w.remit([on_patient(900, 12, "50.00")], "20260520")
    w.run(today=TODAY)
    w.remit([on_patient(900, 12, "60.00")], "20260610")
    det = w.run(today="2026-06-20")
    left = [r for r in w.rows(SHORT) if not r["stale"] and r["status"] in ("open", "in_progress") and r["work_state"] == "work_now"]
    assert not left and not failed(det), ([(r["title"], r["work_state"], r["state_rule"]) for r in left], failed(det))


def test_the_units_come_from_the_claim_where_the_remittance_gives_none(w):
    """SVC05 empty and the line's amounts account for its whole charge: the claim file says four units were billed."""
    w.store.conn.executescript(DDL_837)
    w.store.conn.execute("""INSERT INTO lines_837 (line_837_key, claim_837_key, patient_control_number, line_seq, procedure_code,
                            charge_cents, units, service_date) VALUES ('L1', 'C1', ?, 1, '17003', 4800, 4, '2026-04-01')""", (pcn(900),))
    w.store.conn.commit()
    w.remit([paid(900, "17003", "48.00", "12.00", units="")], "20260520")
    w.run(today=TODAY)
    row = w.one(SHORT)
    assert (row["expected_cents"], row["shortfall_cents"], row["ev"]["units_billed"]) == (2000, 800, 4)


def test_a_payer_that_says_it_paid_ten_of_twelve_units_is_read_by_the_units_billed(w):
    """The remittance itself says ten units paid (SVC05) of twelve billed (SVC07): the two units it left out are the item."""
    w.remit([clm(pcn(900), "1", "144.00", "50.00", sv("17003", "144.00", "50.00", "50.00", "10", "CAS*CO*45*70.00**151*24.00~",
                                                      billed_units="12"), i=900)], "20260520")
    w.run(today=TODAY)
    row = w.one(SHORT)
    assert row["title"].startswith("17003: allowed 10 of the 12 units billed") and row["shortfall_cents"] == 1000
    assert row["carc"] == "151"


def test_a_line_the_payer_split_in_two_is_not_short_of_its_other_half(w):
    """Twelve units billed on one line, which the payer answered as ten and two (both say twelve were billed): all are paid."""
    two = sv("17003", "120.00", "50.00", "50.00", "10", "CAS*CO*45*70.00~", billed_units="12") \
        + sv("17003", "24.00", "10.00", "10.00", "2", "CAS*CO*45*14.00~", billed_units="12")
    w.remit([clm(pcn(900), "1", "144.00", "60.00", two, i=900)], "20260520")
    w.run(today=TODAY)
    assert not w.rows(SHORT)


@pytest.mark.parametrize("other, more", [("paid", 0), ("denied", 1), ("no charge", 0)])
def test_another_line_of_the_code_billed_on_its_own_answers_none_of_the_units_left_out(w, other, more):
    """Twelve units billed and ten paid, and the claim has a line of three more units of the code, billed on its own: paid, or denied (an
    item of its own), or an empty line with no charge. The two units left out of the twelve are owed all the same."""
    line = {"paid": sv("17003", "36.00", "15.00", "15.00", "3", "CAS*CO*45*21.00~", mods="59"),
            "denied": sv("17003", "36.00", "0.00", None, "3", "CAS*CO*97*36.00~", mods="59"),
            "no charge": sv("17003", "0.00", "0.00", None, "2", billed_units="12")}[other]
    charge, got = {"paid": ("180.00", "65.00"), "denied": ("180.00", "50.00"), "no charge": ("144.00", "50.00")}[other]
    w.remit([clm(pcn(900), "1", charge, got, sv("17003", "144.00", "50.00", "50.00", "10", "CAS*CO*45*94.00~", billed_units="12") + line, i=900)],
            "20260520")
    det = w.run(today=TODAY)
    row = w.one(SHORT)
    assert row["title"].startswith("17003: allowed 10 of the 12 units billed") and row["shortfall_cents"] == 1000, row["title"]
    assert len(w.rows("signal<>'UNDERPAID_VS_OWN_RATE' AND procedure_code='17003'")) == more and not failed(det), failed(det)


@pytest.mark.parametrize("units, billed", [("2", "12"), ("2", ""), ("0", "2")], ids=["of the twelve", "its own two", "none paid of two"])
def test_the_half_of_a_split_line_the_payer_denied_is_not_asked_for_twice(w, units, billed):
    """Twelve units billed on one line, which the payer answered as ten paid and two denied, with the charge shared between the two: the
    denial asks for the two, and the ten are paid in full."""
    two = sv("17003", "120.00", "50.00", "50.00", "10", "CAS*CO*45*70.00~", billed_units="12") \
        + sv("17003", "24.00", "0.00", None, units, "CAS*CO*222*24.00~", billed_units=billed)
    w.remit([clm(pcn(900), "1", "144.00", "50.00", two, i=900)], "20260520")
    w.run(today=TODAY)
    assert not w.rows(SHORT) and w.one("procedure_code='17003'")["signal"] == "DENIED_FREQUENCY"


def test_small_ones_wait_until_the_price_is_certain(w):
    """Ten units allowed $48.00 of $50.00, 4 percent short: the payer paid its price before that day, so far nothing after it."""
    w.remit([several(900, 10, "48.00", dos="20260502")], "20260520")
    det = w.run(today=TODAY)
    assert not w.rows(SHORT) and count(det, "small_short_other_day") == (1, 200)
    w.remit([several(140, 10, "50.00", dos="20260510")] + clean(141, 2, "17003", "12.00", "5.00", dos="20260510"), "20260525")
    det = w.run(today=TODAY)
    row = w.one(SHORT)
    assert (row["patient_control_number"], row["shortfall_cents"], row["ev"]["units_billed"]) == (pcn(900), 200, 10)
    assert count(det, "small_short_other_day") == (0, 0) and not failed(det), failed(det)


def test_the_units_are_asked_for_after_a_dispute_with_no_answer_and_on_a_day_that_may_explain_it(w, monkeypatch):
    w.remit([several(900, 12, "50.00")], "20260520")
    w.run(today=TODAY)
    ask = "ask Anthem / BCBS to pay the 2 units of 17003 it left out, at its usual $5.00 a unit ($10.00)."
    last, action = steps_after_a_dispute(w, monkeypatch, w.one(SHORT)["finding_id"])
    assert last == f"Denied again, or nothing on file: {ask}"
    assert action == f"Check first: this looks like a surgery-center day. If that explains the amount, let it go with that reason; if not, {ask}"


def test_a_small_one_is_never_judged_as_one_units_price(w):
    """Ten units allowed $48.00 on an HMO claim, and three HMO visits where one unit of the code was allowed $48.00 (a price of their own):
    what one unit was allowed there says nothing of ten."""
    w.remit(clean(300, 3, "17003", "60.00", "48.00", cfi="HM"), "20260501")
    w.remit([several(900, 10, "48.00", cfi="HM")], "20260520")          # (a day whose Medicare claims show the office's state)
    det = w.run(today=TODAY)
    assert w.one(SHORT)["patient_control_number"] == pcn(900) and not det.ema_counts.get("paid_product_own_amount"), dict(det.ema_counts)


# =============================================================================================== what is counted apart
def test_a_surgical_code_is_cut_for_its_second_unit_and_is_only_counted(w):
    """Two shaves of one code on one line: the multiple-procedure rule pays the second at half. Nothing is listed; the difference
    from two full prices is counted."""
    w.remit(clean(300, 24, "11301", "250.00", "100.00") + [several(330, 2, "200.00", "11301", 250.00)], "20260420")
    w.remit([several(900, 2, "150.00", "11301", 250.00)], "20260520")
    det = w.run(today=TODAY)
    assert not w.rows(SHORT) and count(det, "several_units_surgical") == (1, 5000)


def test_a_surgical_code_paid_for_one_of_two_units_stays_with_the_one_unit_rule(w):
    """Two shaves billed and one paid, at half its price: the one it paid is $50.00 short, as a line of one unit is. Its second unit is the
    multiple-procedure rule's."""
    w.remit(clean(300, 24, "11301", "200.00", "100.00"), "20260420")
    w.remit([clm(pcn(900), "1", "400.00", "50.00", sv("11301", "400.00", "50.00", "50.00", "1", "CAS*CO*45*350.00~", billed_units="2"), i=900)],
            "20260520")
    det = w.run(today=TODAY)
    assert w.one(SHORT)["title"] == "11301 allowed $50.00 vs usual $100.00 (Anthem / BCBS)" and count(det, "several_units_surgical") == (0, 0)


def test_a_code_paid_once_a_day_owes_nothing_for_its_second_unit(w):
    """Light treatment billed for two units and paid one price each time: the payer has never paid several units of it."""
    w.remit(clean(300, 24, "96900", "60.00", "20.00"), "20260420")
    w.remit([several(900 + k, 2, "20.00", "96900", 60.00) for k in range(3)], "20260520")
    det = w.run(today=TODAY)
    assert not w.rows(SHORT) and count(det, "several_units_never_paid") == (3, 6000)
    # until it pays two units of it once: then each of the others is asked for
    w.remit([several(910, 2, "40.00", "96900", 60.00)], "20260601")
    det = w.run(today=TODAY)
    assert len(w.rows(SHORT)) == 3 and count(det, "several_units_never_paid") == (0, 0)
    assert {r["ev"]["most_units_paid"] for r in w.rows(SHORT)} == {2}


@pytest.mark.parametrize("refused", [False, True], ids=["taken back", "taken back and refused as the second insurer"])
def test_an_insurer_that_comes_second_owes_none_of_the_units(w, refused):
    """Anthem allowed ten of twelve units, then took its payment back because Humana comes first, and Humana paid the claim, more than
    Anthem's own price. Anthem owes nothing for the two units, and nobody has work: Humana's payment is no new answer of Anthem's."""
    w.remit(clean(100, 24, "17003", "12.00", "5.00") + [several(130, 10, "50.00")], "20260420")
    w.remit([several(900, 12, "50.00")], "20260505")
    w.run(today="2026-05-10")
    assert w.one(SHORT)["shortfall_cents"] == 1000
    second = [claim(900, sv("17003", "144.00", "0.00", "0.00", "12", "CAS*OA*22*144.00~"), "144.00", "0.00", dos="20260401")] if refused else []
    w.remit([reversal(900, "17003", "144.00", "50.00").replace("**-1~", "**-12~"), *second], "20260601")
    w.remit([several(900, 12, "72.00")], "20260610", payer="HUMANA", payer_id="61101")
    det = w.run(today=TODAY)
    assert not w.rows("work_state='work_now'") and not w.rows(SHORT) and not failed(det), ([r["title"] for r in w.rows("work_state='work_now'")], failed(det))


@pytest.mark.parametrize("again", ["ten units on one line and two on another", "a corrected claim of ten units", "a share after another insurer",
                                   "an amount it uses again and again"])
def test_a_new_answer_that_owes_nothing_more_leaves_no_item_on_the_one_taken_back(w, again):
    """Anthem allowed ten of twelve units, took that payment back and answered again. The new answer is the one to judge: it pays all twelve on
    two lines, or the ten the practice billed on its corrected claim, or a share after Humana's payment, or an amount a unit Anthem uses again
    and again (counted). Nobody is sent to ask for more on the old one."""
    often = "42.00"
    w.remit(clean(100, 24, "17003", "12.00", "5.00") + [several(130, 10, "50.00")] + [several(300 + k, 12, often) for k in range(5)], "20260420")
    w.remit([several(900, 12, "50.00")], "20260505")
    w.run(today="2026-05-10")
    assert [r["shortfall_cents"] for r in w.rows(SHORT)] == [1000]
    back = reversal(900, "17003", "144.00", "50.00").replace("**-1~", "**-12~")
    if again == "a share after another insurer":
        w.remit([back], "20260601")
        w.remit([several(900, 12, "48.00")], "20260605", payer="HUMANA", payer_id="61101")
        w.remit([claim(900, sv("17003", "144.00", "2.00", "60.00", "12", "CAS*CO*45*84.00~CAS*OA*23*58.00~"), "144.00", "2.00", dos="20260401")], "20260610")
    else:
        w.remit([back, {"ten units on one line and two on another": claim(
                            900, sv("17003", "120.00", "50.00", "50.00", "10", "CAS*CO*45*70.00~")
                            + sv("17003", "24.00", "10.00", "10.00", "2", "CAS*CO*45*14.00~"), "144.00", "60.00", dos="20260401"),
                        "a corrected claim of ten units": several(900, 10, "50.00"),
                        "an amount it uses again and again": several(900, 12, often)}[again]], "20260601")
    det = w.run(today=TODAY)
    more = again == "an amount it uses again and again"
    left = [(r["signal"], r["title"], r["work_state"], r["shortfall_cents"], r["recovered_cents"]) for r in w.rows(f"{SHORT} OR work_state='work_now'")]
    assert not left and not failed(det), (left, failed(det))
    assert count(det, "several_units_routine") == (5 + more, (5 + more) * 1800)


@pytest.mark.parametrize("why, code, n, each, short, price, others", [
    ("several_units_routine", "17003", 12, 12.00, "42.00", "60.00", 5),
    ("several_units_surgical", "11301", 2, 250.00, "150.00", "200.00", 1)], ids=["routine", "surgical"])
def test_a_line_paid_again_in_full_is_no_count(w, why, code, n, each, short, price, others):
    """Lines of several units the rule counts and does not list: an amount a unit the payer uses again and again, or a second shave. The payer
    takes one of them back and pays it in full. The others are counted, without it, and it reads as paid."""
    w.remit(clean(100, 24, "17003", "12.00", "5.00") + clean(300, 24, "11301", "250.00", "100.00")
            + [several(130, 10, "50.00"), several(330, 2, "200.00", "11301", 250.00)], "20260420")
    w.remit([several(900 + k, n, short, code, each) for k in range(others + 1)], "20260520")
    det = w.run(today=TODAY)
    gap = round((float(price) - float(short)) * 100)
    assert not w.rows(SHORT) and count(det, why) == (others + 1, (others + 1) * gap), dict(det.ema_counts)
    w.remit([reversal(900, code, f"{n * each:.2f}", short).replace("**-1~", f"**-{n}~"), several(900, n, price, code, each)], "20260601")
    det = w.run(today=TODAY)
    assert count(det, why) == (others, others * gap) and not failed(det), (dict(det.ema_counts), failed(det))
    assert [(r["patient_control_number"], r["work_state"], r["recovered_cents"]) for r in w.rows(SHORT)] == [(pcn(900), "done", gap)]


def test_a_small_difference_paid_in_full_since_is_no_count(w):
    """Ten units allowed $48.00 of $50.00 on two bills of one employer's plan: each says the other may be the plan's own price, so both are only
    counted. The payer takes one back and pays it in full. That one reads as paid, and the other is $2.00 short."""
    def small(i, allowed):
        return claim(i, sv("17003", "120.00", allowed, allowed, "10", f"CAS*CO*45*{120 - float(allowed):.2f}~"), "120.00", allowed, group="TESTGRP77")
    w.remit([small(900, "48.00"), small(901, "48.00")], "20260520")
    det = w.run(today=TODAY)
    assert not w.rows(SHORT) and count(det, "small_short_plan_price") == (2, 400), dict(det.ema_counts)
    w.remit([reversal(900, "17003", "120.00", "48.00", group="TESTGRP77").replace("**-1~", "**-10~"), small(900, "50.00")], "20260601")
    det = w.run(today=TODAY)
    assert {r["patient_control_number"]: (r["work_state"], r["shortfall_cents"], r["recovered_cents"]) for r in w.rows(SHORT)} == {
        pcn(900): ("done", 200, 200), pcn(901): ("work_now", 200, None)}
    assert count(det, "small_short_plan_price") == (0, 0) and not failed(det), (dict(det.ema_counts), failed(det))


def test_units_counted_apart_are_counted_once_when_the_payer_takes_its_answer_back_and_repeats_it(w):
    """Two units paid as one, by a payer that never paid two; then it takes the answer back and gives the same one again. One line stands,
    and its second unit is counted once."""
    w.remit(clean(300, 24, "96900", "60.00", "20.00"), "20260420")
    w.remit([several(900, 2, "20.00", "96900", 60.00)], "20260520")
    w.remit([reversal(900, "96900", "120.00", "20.00").replace("**-1~", "**-2~"), several(900, 2, "20.00", "96900", 60.00)], "20260601")
    det = w.run(today=TODAY)
    assert not w.rows(SHORT) and count(det, "several_units_never_paid") == (1, 2000) and not failed(det), (dict(det.ema_counts), failed(det))


def test_the_one_unit_paid_of_two_is_held_to_the_price_of_one_where_the_payer_never_paid_two(w):
    """Light treatment billed for two units and paid for one, at $12.00 of its $20.00. The payer has never paid two of it, so nothing says it
    owes the second; the one it did pay is $8.00 short all the same. The second's $20.00 is counted. Once the payer pays two of it on a
    visit, the same item asks for both."""
    w.remit(clean(300, 24, "96900", "60.00", "20.00"), "20260420")
    w.remit([one_of(900, 2, "12.00"), one_of(901, 2, "20.00")], "20260520")
    det = w.run(today=TODAY)
    row = w.one(SHORT)
    assert row["title"] == "96900 allowed $12.00 vs usual $20.00 (Anthem / BCBS)" and "units_billed" not in row["ev"]
    assert (row["patient_control_number"], row["expected_cents"], row["shortfall_cents"]) == (pcn(900), 2000, 800)
    assert count(det, "several_units_never_paid") == (2, 4000) and not failed(det), (dict(det.ema_counts), failed(det))
    w.remit([several(910, 2, "40.00", "96900", 60.00)], "20260601")
    det = w.run(today=TODAY)
    both = {r["patient_control_number"]: r for r in w.rows(SHORT)}
    assert both[pcn(900)]["finding_id"] == row["finding_id"] and both[pcn(900)]["shortfall_cents"] == 2800, both[pcn(900)]["title"]
    assert both[pcn(901)]["title"] == "96900: allowed 1 of the 2 units billed at Anthem / BCBS's usual $20.00 a unit"
    assert len(both) == 2 and count(det, "several_units_never_paid") == (0, 0) and not failed(det), failed(det)


def test_one_unit_paid_of_two_counts_toward_the_payers_routine_amount(w):
    """Five visits at $15.00 of $20.00, one of them billed for two units and paid for one: one question for the payer about all five, never
    an appeal for each of the other four."""
    w.remit(clean(300, 24, "96900", "60.00", "20.00"), "20260420")
    w.remit(clean(400, 4, "96900", "60.00", "15.00") + [one_of(900, 2, "15.00")], "20260520")
    det = w.run(today=TODAY)
    review = w.one("signal='SECOND_RATE'")
    assert len(review["ev"]["line_keys"]) == 5 and review["shortfall_cents"] == 2500 and not w.rows(SHORT)
    assert count(det, "several_units_never_paid") == (1, 2000) and not failed(det), failed(det)


def test_a_low_amount_for_the_one_unit_paid_is_no_amount_for_two(w):
    """Five visits billed for two units, each paid for one at $15.00, by a payer that has paid two units in full: it left a unit out each
    time. $15.00 is no routine amount for two, so all five are items; none is only counted."""
    w.remit(clean(300, 24, "96900", "60.00", "20.00") + [several(350, 2, "40.00", "96900", 60.00)], "20260420")
    w.remit([one_of(900 + k, 2, "15.00") for k in range(5)], "20260520")
    det = w.run(today=TODAY)
    assert [(r["title"], r["shortfall_cents"]) for r in w.rows(SHORT)] == [("96900 x 2: allowed $15.00, usual $40.00 ($20.00 a unit)", 2500)] * 5
    assert count(det, "several_units_routine") == (0, 0) and not failed(det), failed(det)


def as_the_release_before(w, monkeypatch, today: str = TODAY):
    """A run that reads a line by the units the payer paid alone, as the release before lines of several units were read did."""
    with monkeypatch.context() as m:
        m.setattr(detect.Detector, "_units_owed", lambda self, l, code: self.paid_units_of(l))
        return w.run(today=today)


@pytest.mark.parametrize("paid_two", [False, True], ids=["never paid two", "paid two once"])
@pytest.mark.parametrize("what", ["SECOND_RATE", "OLD_FEE_SCHEDULE"], ids=["a review", "a repricing request"])
def test_a_claim_of_a_request_someone_sent_stays_in_it(w, monkeypatch, what, paid_two):
    """Someone sent the payer one request about six visits, one of them billed for two units and paid for one. The request keeps all six,
    and none of them is asked for again in an item of its own. The second unit is counted."""
    if what == "SECOND_RATE":
        price, low = "20.00", "15.00"
    else:
        price, low = "22.00", "20.00"                       # (last year's price, on this year's visits)
        w.remit(clean(200, 24, "96900", "60.00", low, dos="20251103"), "20251120")
    w.remit(clean(300, 24, "96900", "60.00", price), "20260420")
    if paid_two:
        w.remit([several(350, 2, f"{2 * float(price):.2f}", "96900", 60.00)], "20260420")
    w.remit(clean(400, 5, "96900", "60.00", low) + [one_of(900, 2, low)], "20260520")
    as_the_release_before(w, monkeypatch)
    sent = w.one(f"signal='{what}'")
    assert len(sent["ev"]["line_keys"]) == 6, sent["ev"]
    apply_status(w.store.conn, sent["finding_id"], "appealed", "Sent the list", actor="owner", at="2026-06-16T15:00:00+00:00")
    w.store.conn.commit()
    det = w.run(today="2026-06-20")
    now = w.one(f"signal='{what}'")
    assert (now["finding_id"], now["status"], now["shortfall_cents"]) == (sent["finding_id"], "appealed", sent["shortfall_cents"])
    assert sorted(now["ev"]["line_keys"]) == sorted(sent["ev"]["line_keys"]) and not w.rows(SHORT), w.rows(SHORT)
    assert count(det, "several_units_on_worked_line") == (1, int(float(price) * 100)), dict(det.ema_counts)
    assert not failed(det), failed(det)


def test_an_item_someone_sent_for_the_one_unit_paid_keeps_its_amount(w, monkeypatch):
    """A biller asked the payer for the $5.00 the one unit it paid was short. While nothing shows the payer pays two units of the code, the
    item stays at the $5.00 asked for."""
    w.remit(clean(300, 24, "96900", "60.00", "20.00"), "20260420")
    w.remit([one_of(900, 2, "15.00")], "20260520")
    as_the_release_before(w, monkeypatch)
    row = w.one(SHORT)
    apply_status(w.store.conn, row["finding_id"], "appealed", "Asked the payer", actor="biller", at="2026-06-16T15:00:00+00:00")
    w.store.conn.commit()
    det = w.run(today="2026-06-20")
    now = w.one(SHORT)
    assert (now["title"], now["status"], now["shortfall_cents"]) == (row["title"], "appealed", 500) and not failed(det), failed(det)


def test_an_item_someone_sent_about_a_multiple_procedure_cut_is_the_lines_one_item(w, monkeypatch):
    """Four lesions billed and one paid, cut as a later procedure (CARC 59), which an add-on code never is: an item of its own name, and a
    biller sent it. The line gets no second item for its other units; they are counted."""
    line = sv("17003", "48.00", "3.00", "3.00", "1", "CAS*CO*59*2.00**45*43.00~", billed_units="4")
    w.remit([clm(pcn(900), "1", "48.00", "3.00", line, i=900)], "20260520")
    as_the_release_before(w, monkeypatch)
    sent = w.one("signal='MPPR_EXCESS'")
    apply_status(w.store.conn, sent["finding_id"], "appealed", "Asked the payer", actor="biller", at="2026-06-16T15:00:00+00:00")
    w.store.conn.commit()
    det = w.run(today="2026-06-20")
    now = w.one("signal='MPPR_EXCESS'")
    assert (now["status"], now["stale"], now["shortfall_cents"]) == ("appealed", 0, sent["shortfall_cents"]) and not w.rows(SHORT), w.rows(SHORT)
    assert count(det, "several_units_on_worked_line") == (1, 1500) and not failed(det), (dict(det.ema_counts), failed(det))


@pytest.mark.parametrize("what", ["a drug", "half a unit", "past a count", "delivered again", "taken back", "after another payer"])
def test_the_other_units_of_a_line_paid_for_one_are_counted_once(w, what):
    """Paid for one unit of several, that one $5.00 short. A drug's units are doses, and half a unit is no unit: the one paid is judged as
    before, and no more is said. More units than a line holds are counted as that. An answer delivered twice counts once, and one taken
    back not at all. What a second insurer allowed for one of the units is its share of what the first one left: neither listed nor counted."""
    code = "J3301" if what == "a drug" else "96900"
    w.remit(clean(300, 24, code, "60.00", "20.00"), "20260420")
    line = one_of(900, {"past a count": 30, "half a unit": 1.5}.get(what, 2), "15.00", code)
    if what == "after another payer":
        w.remit([several(900, 2, "36.00", code, 60.00, cfi="CI")], "20260505", **CIGNA)
        assert "CAS*CO*45*105.00~" in line
        line = line.replace("CAS*CO*45*105.00~", "CAS*OA*23*36.00**45*69.00~")
    w.remit([line], "20260520")
    if what == "delivered again":
        w.remit([line], "20260520")
    if what == "taken back":
        w.remit([reversal(900, code, "120.00", "15.00")], "20260601")
    det = w.run(today=TODAY)
    counted = {k: count(det, k) for k in ("several_units_never_paid", "several_units_past_count") if count(det, k)[0]}
    assert counted == {"past a count": {"several_units_past_count": (1, 29 * 2000)},
                       "delivered again": {"several_units_never_paid": (1, 2000)}}.get(what, {}), counted
    if what == "after another payer":
        assert not w.rows(SHORT) and det.ema_counts["after_other_payer_not_rated"] == 1, dict(det.ema_counts)
    elif what != "taken back":
        row = w.one(SHORT)
        assert "units_billed" not in row["ev"], row["title"]
        if what == "delivered again":                   # paid twice, as far as the files say: the insurer's to ask back, $15.00, and nobody's work
            assert (row["work_state"], row["state_rule"], row["shortfall_cents"]) == ("done", "insurer_has_to_ask", 1500), (row["state_rule"], row["shortfall_cents"])
        else:
            assert row["expected_cents"] == 2000, row["title"]              # one unit's price


def test_the_payers_own_count_of_units_paid_proves_it_pays_several(tmp_path, kind):
    """The only line of several units on file: the payer says it paid ten of the twelve billed, at its price for each. No code paid once a
    day is paid so: the two left out are asked for."""
    x = World(tmp_path, kind)
    types(x, (DOC, "100.00", DR, 1))
    x.remit(clean(100, 24, "17003", "12.00", "5.00"), "20260420")
    x.remit([clm(pcn(900), "1", "144.00", "50.00", sv("17003", "144.00", "50.00", "50.00", "10", "CAS*CO*45*70.00~CAS*CO*151*24.00~",
                                                      billed_units="12"), i=900)], "20260520")
    det = x.run(today=TODAY)
    row = x.one(SHORT)
    assert row["title"] == "17003: allowed 10 of the 12 units billed at Anthem / BCBS's usual $5.00 a unit", dict(det.ema_counts)
    assert (row["shortfall_cents"], row["ev"]["most_units_paid"]) == (1000, 10) and not failed(det), failed(det)
    # ten units it says it paid at $30.00 are not ten units paid in full
    x.remit([reversal(900, "17003", "144.00", "50.00").replace("**-1~", "**-10~"),
             clm(pcn(900), "1", "144.00", "30.00", sv("17003", "144.00", "30.00", "30.00", "10", "CAS*CO*45*90.00~CAS*CO*151*24.00~",
                                                      billed_units="12"), i=900)], "20260601")
    det = x.run(today=TODAY)
    assert not x.rows(SHORT) and count(det, "several_units_never_paid") == (1, 3000), dict(det.ema_counts)
    x.store.close()


@pytest.mark.parametrize("proof", [None, "a few dollars under", "after another payer", "taken back", "with a modifier", "by its price"])
def test_what_does_not_prove_the_payer_pays_several_units(w, proof):
    """Four slides allowed $210.00 at $80.00 each. The only other line of several slides was allowed $312.00 of $320.00 (not short, and not
    in full: more than a dollar a slide under), or answered after another payer, or taken back since, or paid with a modifier that sets
    a price. None shows the payer paying several of the code in full; a line it did pay so does."""
    w.remit(clean(300, 24, "88305", "200.00", "80.00"), "20260420")
    line = sv("88305", "800.00", "320.00", "320.00", "4", "CAS*CO*45*480.00~")
    if proof == "a few dollars under":
        w.remit([several(330, 4, "312.00", "88305", 200.00)], "20260420")
    elif proof == "after another payer":
        w.remit([several(330, 4, "300.00", "88305", 200.00, cfi="CI")], "20260410", **CIGNA)
        w.remit([claim(330, line.replace("CAS*CO*45*480.00~", "CAS*OA*23*300.00~CAS*CO*45*180.00~"), "800.00", "320.00")], "20260420")
    elif proof == "taken back":
        w.remit([claim(330, line, "800.00", "320.00")], "20260420")
        w.remit([reversal(330, "88305", "800.00", "320.00").replace("**-1~", "**-4~")], "20260425")
    elif proof == "with a modifier":
        w.remit([several(330, 4, "320.00", "88305", 200.00, mods="50")], "20260420")
    elif proof == "by its price":
        w.remit([claim(330, line, "800.00", "320.00")], "20260420")
    w.remit([several(900, 4, "210.00", "88305", 200.00)], "20260520")
    det = w.run(today=TODAY)
    if proof == "by its price":
        assert w.one(SHORT)["ev"]["most_units_paid"] == 4
    else:
        assert not w.rows(SHORT) and count(det, "several_units_never_paid") == (1, 11000), dict(det.ema_counts)


def test_near_a_cheap_codes_price_is_no_proof_it_pays_several_units(w, tmp_path, kind):
    """A price of $5.00 a unit: twelve units allowed $50.00 are within a dollar a unit of it, and are not twelve units paid."""
    (tmp_path / "x").mkdir()
    x = World(tmp_path / "x", kind)                             # (a store of its own: no line of ten units paid in full on it)
    types(x, (DOC, "100.00", DR, 1))
    x.remit(clean(100, 24, "17003", "12.00", "5.00") + [several(900, 12, "50.00")], "20260420")
    det = x.run(today=TODAY)
    assert not x.rows(SHORT) and count(det, "several_units_never_paid") == (1, 1000)
    x.store.close()


def test_an_amount_a_unit_the_payer_uses_again_and_again_is_its_rule(w):
    """Four units at $12.00 on four visits are four items; on a fifth, it is what the payer allows, and all five are counted."""
    w.remit([several(900 + k, 4, "12.00") for k in range(4)], "20260520")
    det = w.run(today=TODAY)
    assert len(w.rows(SHORT)) == 4 and count(det, "several_units_routine") == (0, 0)
    w.remit([several(904, 6, "18.00")], "20260525")             # the same $3.00 a unit on another count
    det = w.run(today=TODAY)
    assert not w.rows(SHORT) and count(det, "several_units_routine") == (5, 4 * 800 + 1200)
    assert not failed(det), failed(det)
    assert [v for v in det.retired.values()].count("several_units_routine") >= 4       # the four left by the rule that counts them
    assert not w.rows("signal IN ('SECOND_RATE', 'PROVIDER_RATE_GAP', 'OLD_FEE_SCHEDULE', 'MPPR_EXCESS')")


def test_what_a_plan_puts_on_its_patients_is_no_routine_amount_for_a_paid_line(w):
    """Five lines of twelve units allowed at $42.00, all on the deductible, and one line paid the same. What a payer pays again and again is read
    from the lines it paid: the paid one stays an item."""
    w.remit([on_patient(900 + i, 12, "42.00") for i in range(5)] + [several(910, 12, "42.00")], "20260520")
    det = w.run(today=TODAY)
    row = w.one(f"{SHORT} AND paid_cents > 0")
    assert (row["shortfall_cents"], count(det, "several_units_routine")) == (1800, (0, 0)), dict(row)


def test_a_routine_amount_is_no_count_of_units_where_five_of_them_happen_to_make_three(w):
    """Anthem allows $3.00 a unit for four units on four visits, and for five units on a fifth: $15.00, which is also three units at its price.
    It is the same amount a unit on all five, so nobody left two units out: all five are counted."""
    w.remit([several(900 + k, 4, "12.00") for k in range(4)] + [several(904, 5, "15.00")], "20260520")
    det = w.run(today=TODAY)
    assert not w.rows(SHORT), [r["title"] for r in w.rows(SHORT)]
    assert count(det, "several_units_routine") == (5, 4 * 800 + 1000) and not failed(det), failed(det)


def test_an_answer_delivered_again_makes_no_amount_routine(w):
    """Four lines at $3.00 a unit, two of them delivered twice the same day: four lines, not six."""
    four = [several(900 + k, 4, "12.00") for k in range(4)]
    w.remit(four, "20260520")
    w.remit(four[:2], "20260520")
    det = w.run(today=TODAY)
    assert len(w.rows(SHORT)) == 4 and count(det, "several_units_routine") == (0, 0)


def test_the_claims_lower_schedule_takes_no_line_of_several_units(w):
    """Anthem allowed 99213 $70.00 of its $100.00 on six visits (one review for the owner). One of them has four units of 17003 at 70
    percent of their price too: an item of its own, never a review that would call $14.00 the price of the code."""
    w.remit(clean(300, 24, "99213", "160.00", "100.00"), "20260420")
    w.remit(clean(400, 5, "99213", "160.00", "70.00")
            + [claim(900, sv("99213", "160.00", "70.00", "70.00", "1", "CAS*CO*45*90.00~")
                     + sv("17003", "48.00", "14.00", "14.00", "4", "CAS*CO*45*34.00~"), "208.00", "84.00")], "20260520")
    w.run(today=TODAY)
    assert w.one(SHORT)["title"] == "17003 x 4: allowed $14.00, usual $20.00 ($5.00 a unit)"
    assert w.one("signal='SECOND_RATE'")["procedure_code"] == "99213"


def test_a_whole_number_of_units_is_asked_for_however_often(w):
    """Ten of the units billed paid, on six visits: each says how many were left out; that is no price of the payer's. It paid twelve
    in full once, so ten is no limit of its own either (where it never pays more than ten, tests/test_plan_price.py: 24 Dec 2026)."""
    w.remit([several(900 + k, 12, "50.00") for k in range(6)] + [several(910, 12, "60.00")], "20260520")
    det = w.run(today=TODAY)
    assert len(w.rows(SHORT)) == 6 and count(det, "several_units_routine") == (0, 0)


def test_several_units_join_no_review_of_one_unit_lines(w):
    """Anthem allows $4.00 for one unit on six visits (a routine-rate review for the owner). Lines of several units at $4.00 a unit
    are at the same routine amount: counted apart, never among the review's claims."""
    w.remit(clean(300, 6, "17003", "12.00", "4.00"), "20260515")
    w.remit([several(900, 3, "12.00"), several(901, 5, "20.00")], "20260520")
    det = w.run(today=TODAY)
    review = w.one("signal='SECOND_RATE'")
    assert review["ev"]["line_keys"] and len(review["ev"]["line_keys"]) == 6
    assert not w.rows(SHORT) and count(det, "several_units_routine") == (2, 300 + 500)


def test_units_past_a_count_are_counted_never_read_as_a_price(w):
    """Thirty units are past what a line of lesions holds (a misread count, or a test billed by the dozen): nothing is listed, and what
    they would be short of is counted."""
    w.remit([several(900, 30, "100.00")], "20260520")
    det = w.run(today=TODAY)
    assert not w.rows(SHORT) and count(det, "several_units_past_count") == (1, 5000)


def test_more_units_of_17003_than_the_code_holds_are_only_counted(w):
    """17003 is each lesion from the second to the 14th, thirteen units at most; fifteen lesions or more are another code (17004). A payer
    that paid thirteen of fifteen units owes no more of this one: nothing is asked for, and the two are counted. So are those of a line it
    paid for one, whose one unit is judged as ever. Thirteen units are read like any other count."""
    w.remit([several(900, 15, "65.00"), several(901, 13, "60.00"), one_of(902, 14, "3.75", "17003", 12.00)], "20260520")
    det = w.run(today=TODAY)
    assert {r["patient_control_number"]: r["title"] for r in w.rows(SHORT)} == {
        pcn(901): "17003: allowed 12 of the 13 units billed at Anthem / BCBS's usual $5.00 a unit",
        pcn(902): "17003 allowed $3.75 vs usual $5.00 (Anthem / BCBS)"}
    assert count(det, "several_units_past_count") == (2, 1000 + 6500) and not failed(det), (dict(det.ema_counts), failed(det))


# =============================================================================================== what is left alone
@pytest.mark.parametrize("what", ["modifier", "changed", "drug", "skin", "charge", "copy", "taken_back", "part"])
def test_lines_the_rule_does_not_read(w, what):
    """A price of its own by a modifier, a code the payer changed, a drug, a skin substitute, a line paid what it charged, an answer
    delivered twice, a payment taken back since, and half a unit."""
    if what == "modifier":
        w.remit([several(900, 4, "12.00", mods="52")], "20260520")
    elif what == "changed":
        line = sv("17003", "48.00", "12.00", "12.00", "4", "CAS*CO*45*36.00~").replace("**4~", "**4*HC:17004~")
        w.remit([clm(pcn(900), "1", "48.00", "12.00", line, i=900)], "20260520")
    elif what in ("drug", "skin"):
        code = "J3301" if what == "drug" else "Q4101"
        w.remit(clean(300, 24, code, "12.00", "5.00") + [several(330, 10, "50.00", code)], "20260420")
        w.remit([several(900, 4, "12.00", code)], "20260520")
    elif what == "charge":
        w.remit([several(900, 4, "12.00", each=3.00)], "20260520")
    elif what == "copy":
        w.remit([several(900, 4, "12.00")], "20260520")
        w.remit([several(900, 4, "12.00")], "20260520")
        det = w.run(today=TODAY)
        assert len(w.rows(SHORT)) == 1, "the same answer delivered twice is one item"
        return
    elif what == "taken_back":
        w.remit(clean(300, 24, "96900", "60.00", "20.00"), "20260420")        # (a code it pays once a day: such a line would be counted)
        w.remit([several(900, 2, "20.00", "96900", 60.00)], "20260520")
        w.remit([reversal(900, "96900", "120.00", "20.00").replace("**-1~", "**-2~")], "20260601")
    elif what == "part":
        w.remit([paid(900, "17003", "30.00", "7.50", units="2.5")], "20260520")
    det = w.run(today=TODAY)
    assert not [r for r in w.rows(SHORT) if r["ev"].get("units_billed")], w.rows(SHORT)
    assert not det.ema_counts.get("several_units_routine") and not det.ema_counts.get("several_units_never_paid")


# =============================================================================================== whose price it is held to
def sent_as(w, i: int, npi: str, code: str = "17003") -> None:
    """The 837 of claim `i` as the practice sent it, naming the clinician `npi`."""
    w.store.conn.executescript(DDL_837)
    w.store.conn.execute("INSERT INTO claims_837 (claim_837_key, patient_control_number, frequency_code, bht_created, rendering_npi) "
                         "VALUES (?, ?, '1', '2026-04-02', ?)", (f"s{i}", pcn(i), npi))
    w.store.conn.execute("INSERT INTO lines_837 (line_837_key, claim_837_key, procedure_code, service_date) VALUES (?, ?, ?, '2026-04-01')",
                         (f"s{i}-1", f"s{i}", code))
    w.store.conn.commit()


def nameless(claim_text: str) -> str:
    """The claim with nobody named as its clinician."""
    assert f"NM1*82*{DR}****XX*{DOC}~" in claim_text
    return claim_text.replace(f"NM1*82*{DR}****XX*{DOC}~", "")


def test_a_pas_units_are_held_to_the_pas_price(w):
    """Anthem pays an NP $4.25 a unit. Four units at $17.00 are paid in full; at $8.50 two of the four were left out."""
    types(w, (NP, "85.00", NR, 40))
    w.remit(clean(200, 12, "17003", "12.00", "4.25", npi=NP, prov=NR), "20260420")
    w.remit([several(900, 4, "17.00", npi=NP, prov=NR), several(901, 4, "8.50", npi=NP, prov=NR)], "20260520")
    w.run(today=TODAY)
    row = w.one(SHORT)
    assert row["patient_control_number"] == pcn(901) and row["title"] == "17003: allowed 2 of the 4 units billed at Anthem / BCBS's usual $4.25 a unit"
    assert (row["expected_cents"], row["shortfall_cents"], row["ev"]["unit_price_cents"]) == (1700, 850, 425)


def test_an_unnamed_line_whose_claim_names_a_pa_is_read_as_theirs(w):
    """The remittance names no clinician for three lines of four units. The claim as sent names an NP for one at $17.00: paid in full at
    the NP's price, and counted so. Nothing says so of the second at $17.00: $4.25 a unit is an amount Anthem uses again and again. The
    third, at $16.00, is $4.00 short of a physician's price and at nobody's."""
    types(w, (NP, "85.00", NR, 40))
    w.remit(clean(200, 12, "17003", "12.00", "4.25", npi=NP, prov=NR), "20260420")
    w.remit([nameless(several(900 + k, 4, amount)) for k, amount in enumerate(("17.00", "17.00", "16.00"))], "20260520")
    sent_as(w, 900, NP)
    det = w.run(today=TODAY)
    row = w.one(SHORT)
    assert row["patient_control_number"] == pcn(902) and row["title"] == "17003 x 4: allowed $16.00, usual $20.00 ($5.00 a unit)"
    assert count(det, "several_units_np_rate") == (1, 300) and count(det, "several_units_routine") == (1, 300)


def test_a_pas_line_where_nothing_says_what_the_payer_pays_pas(w):
    """An NP's four units at 85 percent of the price: no other line of theirs is on file at this payer, so nothing is shown short."""
    types(w, (NP, "85.00", NR, 40))
    w.remit([several(900, 4, "17.00", npi=NP, prov=NR)], "20260520")
    det = w.run(today=TODAY)
    assert not w.rows(SHORT) and count(det, "several_units_np_rate") == (1, 300)


def test_medicares_fee_a_unit_is_nobodys_mistake(w):
    """An Advantage plan that pays one and a half times Medicare's fee allowed four units at Medicare's own fee a unit: paid right by a
    schedule it prices by, and counted as it is for one unit."""
    fee = medicare_amount("2026", "KY", "17003")
    full, plan = fee * 3 // 2, dict(payer="HUMANA MEDICARE ADVANTAGE", payer_id="61101")
    w.remit(clean(500, 24, "17003", "40.00", f"{full / 100:.2f}", cfi="16")
            + [several(530, 4, f"{4 * full / 100:.2f}", each=40.00, cfi="16")], "20260420", **plan)
    w.remit([several(900, 4, f"{4 * fee / 100:.2f}", each=40.00, cfi="16"), several(901, 4, f"{4 * fee / 100 - 2:.2f}", each=40.00, cfi="16")],
            "20260520", **plan)
    det = w.run(today=TODAY)
    assert w.one(SHORT)["patient_control_number"] == pcn(901) and count(det, "paid_medicare_fee") == (1, 4 * (full - fee))


DOC2, DR2 = "1888888887", "1*OTHER*ODA"
HUMANA = dict(payer="HUMANA MEDICARE ADVANTAGE", payer_id="61101")


def test_a_clinicians_own_amount_of_the_year_before(tmp_path, kind):
    """January's first visits are held to last year's price. Anthem paid one physician $3.50 a unit on twelve of last year's visits: four units
    at $14.00 in January are at that amount, one question for the owner. Another physician's are short."""
    w = World(tmp_path, kind)
    types(w, (DOC, "100.00", DR, 1), (DOC2, "100.00", DR2, 70))
    before = dict(dos="20251210")
    w.remit(clean(100, 24, "17003", "12.00", "5.00", **before) + clean(140, 12, "17003", "12.00", "3.50", npi=DOC2, prov=DR2, **before)
            + [several(130, 10, "50.00", **before)], "20251220")
    w.remit([several(900, 4, "14.00", npi=DOC2, prov=DR2, dos="20260105"), several(901, 4, "14.00", dos="20260105")], "20260115")
    det = w.run(today="2026-01-20")
    assert w.one(SHORT + " AND service_date LIKE '2026%'")["patient_control_number"] == pcn(901)
    assert count(det, "several_units_routine") == (1, 600), dict(det.ema_counts)
    w.store.close()


@pytest.mark.parametrize("whose", ["tier", "level", "discount", "product"])
def test_a_clinicians_or_a_products_own_amount_a_unit_is_only_counted(w, whose):
    """Four units at the amount a unit: an Advantage plan now pays the NP by Medicare's 85 percent (it paid her in full before); Anthem now
    pays the NP, across her codes; it pays one physician on twelve visits (one question for the owner); and one of its products pays."""
    types(w, (NP, "85.00", NR, 40), (DOC2, "100.00", DR2, 70))
    np, late = dict(npi=NP, prov=NR), dict(dos="20260425")
    if whose == "tier":
        ma = dict(cfi="16", **np)
        w.remit(clean(500, 24, "17003", "40.00", "8.00", cfi="16", dos="20260110") + [several(530, 4, "32.00", each=40.00, cfi="16", dos="20260110")]
                + clean(540, 14, "17003", "40.00", "8.00", dos="20260110", **ma), "20260201", **HUMANA)
        for k, day in enumerate(("20260410", "20260418")):
            w.remit(clean(560 + 10 * k, 2, "17003", "40.00", "6.80", dos=day, **ma), "20260501", **HUMANA)
        w.remit([several(900, 4, "27.20", each=40.00, **ma, **late)], "20260520", **HUMANA)
        want = ("np_level_medicare_85", 480)
    elif whose == "level":
        w.remit(clean(500, 24, "11103", "120.00", "50.00") + [several(530, 4, "200.00", "11103", 120.00)]
                + clean(540, 14, "11103", "120.00", "50.00", dos="20260110", **np), "20260420")
        w.remit(clean(560, 4, "11103", "120.00", "35.00", dos="20260410", **np), "20260501")
        w.remit([several(900, 4, "140.00", "11103", 120.00, **np, **late)], "20260520")
        want = ("several_units_routine", 6000)
    elif whose == "discount":
        w.remit(clean(540, 12, "17003", "12.00", "3.50", npi=DOC2, prov=DR2), "20260501")
        w.remit([several(900, 4, "14.00", npi=DOC2, prov=DR2)], "20260520")
        want = ("several_units_routine", 600)
    else:
        w.remit(clean(540, 3, "17003", "12.00", "3.50", cfi="HM"), "20260501")
        w.remit([several(900, 4, "14.00", cfi="HM"), several(901, 4, "14.00")], "20260520")
        want = ("several_units_own_price", 600)
    det = w.run(today=TODAY)
    assert [r["patient_control_number"] for r in w.rows(SHORT) if r["ev"].get("units_billed")] == ([pcn(901)] if whose == "product" else [])
    assert count(det, want[0]) == (1, want[1]), dict(det.ema_counts)


def test_a_plan_apart_with_no_price_for_the_code_owes_nothing_known(w):
    """An employer's plan pays two visit codes on a schedule of its own and shows no price for 17003: nothing says what four units are."""
    own, group = [], dict(group="TESTGRP77")
    for i, (code, charge, usual, plan) in enumerate((("99213", "156.00", "94.00", "80.00"), ("99214", "220.00", "130.00", "110.00"))):
        w.remit([claim(1000 + 100 * i + k, sv(code, charge, usual, usual), charge, usual) for k in range(40)], "20260415")
        own += [claim(300 + 10 * i + k, sv(code, charge, plan, plan), charge, plan, **group) for k in range(6)]
    w.remit(own, "20260418")
    w.remit([claim(900, sv("17003", "48.00", "12.00", "12.00", "4", "CAS*CO*45*36.00~"), "48.00", "12.00", **group)], "20260520")
    det = w.run(today=TODAY)
    assert not w.rows(SHORT) and count(det, "plan_price_unknown") == (1, 800), dict(det.ema_counts)


def test_an_authorization_denial_of_nearly_all_of_it_is_that_denial(w):
    """Twelve units allowed $1.00, and $59.00 refused for want of an authorization (CARC 197): the denial, sized by the units, with the id
    a short payment of the line has."""
    w.remit([clm(pcn(900), "1", "144.00", "1.00", sv("17003", "144.00", "1.00", "1.00", "12", "CAS*CO*45*84.00**197*59.00~"), i=900)], "20260520")
    det = w.run(today=TODAY)
    row = w.one("signal='DENIED_AUTH'")
    assert (row["expected_cents"], row["shortfall_cents"]) == (6000, 5900) and not w.rows(SHORT) and not failed(det), failed(det)
    assert row["finding_id"] == _fid("UNDERPAID_VS_OWN_RATE", row["line_key"])


def test_a_later_years_price_calls_no_units_short(w):
    """Four units of December 2025 at $12.00, and Anthem's price is on file for 2026 alone."""
    w.remit([several(900, 4, "12.00", dos="20251215")], "20260115")
    det = w.run(today=TODAY)
    assert not w.rows(SHORT) and count(det, "several_units_later_year") == (1, 800)


def test_the_amount_a_unit_a_plan_of_the_payer_pays_is_that_plans_price(tmp_path, kind):
    """An employer's plan pays 17003 at $3.00 a unit and 99213 at $80.00, on a schedule of its own. Four units at $12.00 under a group
    number too new to be read apart are at that schedule's price, not $8.00 short of the network's."""
    w = World(tmp_path, kind)
    types(w, (DOC, "100.00", DR, 1))
    plan = {"group": "EMP100", "cls": "PPO"}

    def one(i, code, charge, allowed, units="1", **kw):
        co = f"{float(charge) - float(allowed):.2f}"
        return claim(i, sv(code, charge, allowed, allowed, units, f"CAS*CO*45*{co}~"), charge, allowed, **kw)
    w.remit([one(100 + k, "17003", "12.00", "5.00", cls="PPO") for k in range(24)] + [one(130, "17003", "120.00", "50.00", "10", cls="PPO")]
            + [one(140 + k, "99213", "160.00", "110.00", cls="PPO") for k in range(24)], "20260420")
    w.remit([one(200 + k, "17003", "12.00", "3.00", **plan) for k in range(24)]
            + [one(240 + k, "99213", "160.00", "80.00", **plan) for k in range(24)], "20260420")
    w.remit([one(900, "17003", "48.00", "12.00", "4", group="EMP200", cls="PPO")], "20260520")
    det = w.run(today=TODAY)
    assert det.splits, "the plan's schedule is read apart"
    assert not w.rows(SHORT + " AND patient_control_number='" + pcn(900) + "'") and count(det, "several_units_own_price") == (1, 800), dict(det.ema_counts)
    w.store.close()


def test_a_second_insurers_share_of_several_units_is_no_short_payment(w):
    """Cigna paid four units first and Anthem allowed $8.00 for what was left: a second payer's share."""
    w.remit([several(900, 4, "12.00", cfi="CI")], "20260505", **CIGNA)
    w.remit([claim(900, sv("17003", "48.00", "8.00", "8.00", "4", "CAS*OA*23*12.00~CAS*CO*45*28.00~"), "48.00", "8.00")], "20260520")
    det = w.run(today=TODAY)
    assert not w.rows(SHORT) and det.ema_counts["after_other_payer_not_rated"] == 1, dict(det.ema_counts)
    assert not failed(det), failed(det)


# =============================================================================================== what happens to the item
def test_a_persons_item_stays_when_the_amount_turns_out_routine(w):
    """Four lines of four units at $12.00; a biller asked about one. A fifth line shows it is what the payer allows: the three nobody
    worked leave, the one asked about stays as the biller left it, and no second one is made of it."""
    w.remit([several(900 + k, 4, "12.00") for k in range(4)], "20260520")
    w.run(today=TODAY)
    fid = w.one(f"{SHORT} AND patient_control_number='{pcn(900)}'")["finding_id"]
    apply_status(w.store.conn, fid, "appealed", "Asked the payer for the units left out", actor="biller", at="2026-06-16T15:00:00+00:00")
    w.remit([several(904, 4, "12.00")], "20260618")
    det = w.run(today="2026-06-20")
    row = w.one(SHORT)
    assert (row["finding_id"], row["status"], row["shortfall_cents"]) == (fid, "appealed", 800)
    assert count(det, "several_units_routine") == (4, 3200) and not failed(det), failed(det)


def test_a_persons_item_stays_when_the_payment_is_taken_back(w):
    """A biller asked about the units left out; then the payer took the payment back. The item stays theirs, and all twelve are owed now, as
    a one-unit item of a payment taken back is for its whole price."""
    w.remit([several(900, 12, "50.00")], "20260520")
    w.run(today=TODAY)
    fid = w.one(SHORT)["finding_id"]
    apply_status(w.store.conn, fid, "appealed", "Asked the payer for the units left out", actor="biller", at="2026-06-16T15:00:00+00:00")
    w.remit([reversal(900, "17003", "144.00", "50.00").replace("**-1~", "**-12~")], "20260618")
    det = w.run(today="2026-06-20")
    row = w.one(SHORT)
    assert (row["finding_id"], row["status"], row["shortfall_cents"]) == (fid, "appealed", 6000) and not failed(det), failed(det)


@pytest.mark.parametrize("how", ["answered again", "the rest on a line of its own", "topped up"])
def test_the_difference_paid_later_closes_the_item(w, how):
    """Ten of twelve units paid; later the payer takes its answer back and pays all twelve, or pays the two units on a line of their own,
    or sends $10.00 more for the line. Nothing is left to ask for: the item closes as paid, with the $10.00 that came in, as one for one
    unit does. It never just leaves the lists."""
    w.remit([several(900, 12, "50.00")], "20260520")
    w.run(today=TODAY)
    fid = w.one(SHORT)["finding_id"]
    more = {"answered again": [reversal(900, "17003", "144.00", "50.00").replace("**-1~", "**-12~"), several(900, 12, "60.00")],
            "the rest on a line of its own": [several(900, 2, "10.00")],
            "topped up": [claim(900, sv("17003", "144.00", "10.00", "60.00", "12", "CAS*CO*45*84.00~CAS*OA*23*50.00~"), "144.00", "10.00")]}[how]
    w.remit(more, "20260610")
    det = w.run(today="2026-06-20")
    left = [r for r in w.rows(SHORT) if not r["stale"] and r["status"] in ("open", "in_progress") and r["work_state"] == "work_now"]
    assert not left, [(r["finding_id"] == fid, r["title"], r["work_state"], r["state_rule"], r["state_basis"]) for r in left]
    row = w.one(SHORT)
    assert (row["finding_id"], row["status"], row["work_state"], row["recovered_cents"]) == (fid, "resolved", "done", 1000), row["auto_note"]
    assert not failed(det), failed(det)


@pytest.mark.parametrize("units, billed, on_file", [("10", "12", False), ("10", "12", True), ("12", "", False), ("12", "", True), ("", "", True)],
                         ids=["ten of twelve said", "said, and the claim file on hand", "twelve said", "twelve, and the claim file on hand",
                              "the claim file alone gives them"])
def test_a_second_insurers_money_for_the_units_left_out_closes_the_item(w, units, billed, on_file):
    """Ten of twelve units paid, beside a line of three more that was paid in full; then the second insurer pays the $10.00. Each line is
    worth its own units, those the claim billed: nothing is left to ask for, and the item says what the two lines are worth."""
    if on_file:
        w.store.conn.executescript(DDL_837)
        w.store.conn.execute("INSERT INTO claims_837 (claim_837_key, patient_control_number, frequency_code, bht_created) "
                             "VALUES ('C1', ?, '1', '2026-04-02')", (pcn(900),))
        for n, (mods, many, charge) in enumerate((("", 12, 14400), ("59", 3, 3600))):
            w.store.conn.execute("""INSERT INTO lines_837 (line_837_key, claim_837_key, patient_control_number, line_seq, procedure_code, modifiers,
                                    charge_cents, units, service_date) VALUES (?, 'C1', ?, ?, '17003', ?, ?, ?, '2026-04-01')""",
                                 (f"L{n}", pcn(900), n + 1, mods, charge, many))
        w.store.conn.commit()
    two = sv("17003", "144.00", "50.00", "50.00", units, "CAS*CO*45*94.00~", billed_units=billed) \
        + sv("17003", "36.00", "15.00", "15.00", "3", "CAS*CO*45*21.00~", mods="59")
    w.remit([clm(pcn(900), "1", "180.00", "65.00", two, i=900)], "20260520")
    w.run(today=TODAY)
    assert w.one(SHORT)["shortfall_cents"] == 1000
    w.remit([claim(900, sv("17003", "144.00", "10.00", "60.00", "12", "CAS*OA*23*50.00~CAS*CO*45*84.00~"), "144.00", "10.00", status="2", cfi="CI")],
            "20260601", **CIGNA)
    det = w.run(today=TODAY)
    row = w.one(SHORT)
    assert (row["work_state"], row["state_rule"]) == ("done", "paid_in_full_835s"), (row["shortfall_cents"], row["state_basis"])
    assert "together at least the usual allowed amount of $75.00 for the 2 lines" in row["state_basis"], row["state_basis"]
    assert not failed(det), failed(det)


def test_part_of_the_difference_paid_later_leaves_the_rest(w):
    """Of twelve units ten were paid, then one more: $5.00 is left, and the item says so."""
    w.remit([several(900, 12, "50.00")], "20260520")
    w.run(today=TODAY)
    w.remit([several(900, 1, "5.00")], "20260610")
    w.run(today="2026-06-20")
    row = w.one(SHORT)
    assert (row["shortfall_cents"], row["work_state"]) == (500, "work_now"), (row["title"], row["state_rule"], row["state_basis"])


# =============================================================================================== the words
def letter(row) -> str:
    return appeals.build_packet({"finding": dict(row, evidence=row["ev"]), "remit": {}, "claim": {}, "lines": []})["letter"]


def test_the_letter_asks_for_the_units_left_out(w):
    w.remit([several(900, 12, "50.00")], "20260520")
    w.run(today=TODAY)
    said = letter(w.one(SHORT))
    for words in ("CPT 17003 on the date of service above was billed for 12 units and allowed at $50.00, the plan's usual amount for 10 units.",
                  "is $5.00 a unit, $60.00 for the 12 units, as ", " of its other payments to this practice in 2026 show.",
                  "Please allow every unit billed at that amount and pay the difference, or send the plan's written limit on units for this code.",
                  "Requested action: pay the difference of $10.00."):
        assert words in said, (words, said)
    assert "most units" not in said, "what the payer has paid at most is for the biller, not an argument to hand the payer"


@pytest.mark.parametrize("carc", ["151", "59"], ids=["too many units", "a multiple-procedure cut"])
def test_the_letter_names_the_reason_the_remittance_gives(w, carc):
    """The payer says the information does not support this many units (CARC 151), or cut the line as a later procedure (CARC 59, which an
    add-on code never takes): the letter answers that, and never says no reason was given."""
    w.remit([clm(pcn(900), "1", "144.00", "50.00", sv("17003", "144.00", "50.00", "50.00", "12", f"CAS*CO*45*84.00~CAS*CO*{carc}*10.00~"),
                 i=900)], "20260520")
    w.run(today=TODAY)
    said = letter(w.one(SHORT))
    assert f"The remittance gives reason code {carc} (" in said and "No multiple-procedure reduction" not in said, said
    assert ("An add-on code is priced in full beside its primary procedure" in said) == (carc == "59"), said


def test_the_letter_for_an_amount_that_is_no_number_of_units(w):
    w.remit([several(900, 4, "12.00")], "20260520")
    w.run(today=TODAY)
    said = letter(w.one(SHORT))
    for words in ("was billed for 4 units and allowed at $12.00. The plan's usual allowed amount for this code and provider type is $5.00 a unit, "
                  "$20.00 for the 4 units, as ", "No multiple-procedure reduction, modifier, or other adjustment reason",
                  "Please reconcile the allowed amount to the fee schedule in effect on the date of service and pay the difference"):
        assert words in said, (words, said)


@pytest.mark.parametrize("units, allowed, sentence, action, steps", [
    (12, "50.00", "allowed 10 of the 12 units of 17003 billed, $50.00 against its usual $60.00 ($5.00 a unit)",
     "Ask Anthem / BCBS to pay the 2 units of 17003 it left out, at its usual $5.00 a unit ($10.00).",
     ("it should show the 12 units billed", "the most units of 17003 it has paid on one line on file is 10")),
    (4, "12.00", "allowed $12.00 for 4 units of 17003 against its usual $20.00 ($5.00 a unit)",
     "Ask Anthem / BCBS to reprocess all 4 units of 17003 at its usual $5.00 a unit ($20.00).", ("it should show the 4 units billed",)),
], ids=["units left out", "a lower amount"])
def test_the_drawer_speaks_of_units(w, units, allowed, sentence, action, steps):
    """Beside a dearer lesion the same day, which cuts no price of an add-on code: no "check first" for a multiple-procedure cut."""
    w.remit([claim(900, sv("17000", "150.00", "70.00", "70.00", "1", "CAS*CO*45*80.00~")
                   + sv("17003", f"{units * 12:.2f}", allowed, allowed, str(units), f"CAS*CO*45*{units * 12 - float(allowed):.2f}~"),
                   f"{150 + units * 12:.2f}", f"{70 + float(allowed):.2f}")], "20260520")
    w.run(today=TODAY)
    row = w.one(SHORT)
    said = story.explain(w.store.conn, row["finding_id"], today=TODAY)["verdict"]["sentence"]
    step = story.next_step(w.store.conn, row["finding_id"], today=TODAY)
    assert row["state_rule"] == "open" and sentence in said and "multiple-procedure" not in said, (row["state_rule"], said)
    assert ("The most units of 17003 it has paid on one line on file is 10." in said) == (units == 12), said
    told = " ".join(step["steps"])
    assert step["action"] == action and all(words in told for words in steps), (step["action"], told)
    assert "multiple-procedure" not in told and ("limit on units a day" in told) == (units == 12), told
    assert "$5.00 a unit for the " in step["expected_basis"], step["expected_basis"]


@pytest.mark.parametrize("each", [12.00, 4.75], ids=["the price", "up to the charge"])
def test_the_words_once_part_of_the_difference_was_paid(w, each):
    """Of twelve units ten were paid, then one more. What is left is less than the two units first left out, so every sentence asks for the
    money still due and none for two units; and the note may show eleven."""
    due = min(6000, int(round(12 * each * 100)))
    w.remit([several(900, 12, "50.00", each=each)], "20260520")
    w.run(today=TODAY)
    w.remit([several(900, 1, "2.50", each=2.50)], "20260610")
    w.run(today="2026-06-20")
    row = w.one(SHORT)
    left, cap = f"${(due - 5250) / 100:.2f}", ", up to the line's charge" if due < 6000 else ""
    assert (row["shortfall_cents"], row["work_state"]) == (due - 5250, "work_now"), (row["title"], row["state_rule"])
    said = story.explain(w.store.conn, row["finding_id"], today="2026-06-20")["verdict"]["sentence"]
    step = story.next_step(w.store.conn, row["finding_id"], today="2026-06-20")
    assert f", {left} still due after another payment." in said and " less." not in said, said
    assert step["action"] == (f"Ask Anthem / BCBS to pay the {left} still due on the 12 units of 17003 billed, at its usual $5.00 a unit{cap}.")
    told = " ".join(step["steps"])
    assert "it should show the 12 units billed." in told and "shows only" not in told and "limit on units a day" in told, told
    asked = letter(row)
    assert f"Another payment covered part of the rest: {left} is still due." in asked, asked
    assert f"Requested action: pay the difference of {left}." in asked, asked
    f = dict(row, evidence=row["ev"])
    form = routes.values(w.store.conn, f, {}, {}, {"route": "rate", "action": ""}, None, False, "2026-06-20")["reason"]
    assert form.endswith(f"Please pay the rest of the units billed ({left} is still due after your other payment)."), form


@pytest.mark.parametrize("host", HOSTS)
def test_the_drawer_the_export_and_ask_say_the_same(tmp_path, monkeypatch, host):
    w = World(tmp_path, "file" if host == "server" else "compact")
    types(w, (DOC, "100.00", DR, 1))
    w.remit(clean(100, 24, "17003", "12.00", "5.00") + [several(130, 10, "50.00")], "20260420")
    w.remit([several(900, 12, "50.00")], "20260520")
    w.run(today=TODAY)
    got = _says(host, tmp_path, monkeypatch, w.store, w.one(SHORT), TODAY)
    assert got["drawer"] == "Ask Anthem / BCBS to pay the 2 units of 17003 it left out, at its usual $5.00 a unit ($10.00)."
    assert got["amount"] == "10.00" and got["export_what"] == got["ask_what"] == "Paid less than this payer usually pays", got
    # the lists say the page's own request, and when not to send it
    assert got["export"] == got["drawer"] + " Check the note first: it should show the 12 units billed. If it shows only the 10 the payer allowed, let it go.", got
    assert got["ask"] == got["export"], got


def test_the_request_for_the_payers_portal_speaks_of_units(w):
    w.remit([several(900, 12, "50.00")], "20260520")
    w.run(today=TODAY)
    row = w.one(SHORT)
    f = dict(row, evidence=row["ev"])
    said = routes.values(w.store.conn, f, {}, {}, {"route": "rate", "action": ""}, None, False, TODAY)
    assert said["reason"] == ("17003 was billed for 12 units and allowed $50.00; at your usual $5.00 a unit it is $60.00. Please pay the "
                              "units billed (underpaid by $10.00).")


def test_the_self_audit_neither_calls_the_item_settled_nor_misses_the_lines_counted_apart(w):
    """The weekly audit of the lists: the item is no waste, and a surgical code's second unit and a routine amount are no miss."""
    w.remit(clean(300, 24, "11301", "200.00", "100.00") + [several(330 + k, 2, "150.00", "11301", 200.00) for k in range(2)], "20260420")
    w.remit([several(900, 12, "50.00")] + [several(910 + k, 4, "12.00") for k in range(5)], "20260520")
    det = w.run(today=TODAY)
    w.one(SHORT)
    assert count(det, "several_units_surgical")[0] == 2 and count(det, "several_units_routine")[0] == 5
    said = selfcheck.self_audit(w.store.conn, today=TODAY, force=True)
    assert (said["precision"]["possible_waste"], said["coverage"]["missed"], said["gaps_n"], said["wasted_n"]) == (0, 0, 0, 0), said
