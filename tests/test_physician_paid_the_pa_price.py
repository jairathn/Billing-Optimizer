"""A physician's visit paid at the lower price for physician assistants and nurse practitioners, by an insurer whose remittances never
name the clinician.

Where most of an insurer's lines of a code are PAs' and NPs', its usual amount for the code is their lower price, so a physician's line
allowed that amount looked right and was on no list. The practice's own claims (837) say who gave each service: the price for physicians
is read on the unnamed lines whose claim names one, and a line allowed the lower price against it is an item. An insurer that pays
physicians the lower price again and again is counted, not listed claim by claim.

Everything here is invented: names, member numbers, provider ids, claim ids, payer claim numbers, traces and amounts. Each test runs on
both kinds of store: the server's file and the serverless image held in memory."""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import appeals, detect, routes, selfcheck, story, x12_837  # noqa: E402
from remitwatch.actions import apply_status  # noqa: E402
from remitwatch.detect import _fid  # noqa: E402
from remitwatch.mpfs import medicare_amount  # noqa: E402
from tests.test_plan_rates import DR, NR, claim, many, pcn, reversal, types  # noqa: E402
from tests.test_short_payments_of_several_units import count, failed, nameless, sent_as, steps_after_a_dispute  # noqa: E402
from tests.test_sizes_and_rates import DOC, NP, World, sv  # noqa: E402

CIGNA = {"payer": "CIGNA HEALTHCARE", "payer_id": "CIGNA"}
HUMANA = {"payer": "HUMANA MEDICARE ADVANTAGE", "payer_id": "61101"}
TODAY = "2026-06-15"
SHORT = "signal='UNDERPAID_VS_OWN_RATE'"
ROUTINE = "physician_at_np_price_routine"


@pytest.fixture(params=["file", "compact"])
def kind(request):
    return request.param


@pytest.fixture
def w(tmp_path, kind):
    """Cigna names no clinician. By the claims as sent, 40 visits were an NP's, at $68.00, and 12 a physician's, at $80.00: its usual
    amount for the visit is the $68.00."""
    world = World(tmp_path, kind)
    types(world, (DOC, "100.00", DR, 1), (NP, "85.00", NR, 40))
    visits(world, 100, 40, "68.00", NP)
    visits(world, 200, 12, "80.00", DOC)
    yield world
    world.store.close()


@pytest.fixture
def on_patient_rated(monkeypatch):
    """The rule for lines the payer put wholly on the patient switched on (detect.ON_PATIENT_RATE), whatever the release holds."""
    monkeypatch.setattr(detect, "ON_PATIENT_RATE", True)


def one(i: int, allowed: str, code: str = "99213", charge: str = "160.00", units: str = "1", cas: str = "", dos: str = "20260401",
        cfi: str = "CI", **kw) -> str:
    """A claim of one line paid at `allowed`, naming no clinician."""
    co = f"{float(charge) - float(allowed):.2f}"
    return nameless(claim(i, sv(code, charge, allowed, allowed, units, cas or f"CAS*CO*45*{co}~", dos), charge, allowed, cfi=cfi, dos=dos, **kw))


def on_patient(i: int, allowed: str = "68.00", **kw) -> str:
    """The same visit with all of the allowed amount on the patient's deductible, so paid $0."""
    line = sv("99213", "160.00", "0.00", allowed, "1", f"CAS*PR*1*{allowed}~CAS*CO*45*{160 - float(allowed):.2f}~")
    return nameless(claim(i, line, "160.00", "0.00", cfi="CI", **kw))


def visits(w, start: int, n: int, allowed: str, npi: str | None, day: str = "20260420", code: str = "99213", payer: dict = CIGNA, **kw) -> None:
    """`n` such claims, sent under the clinician `npi` (None: no claim as sent is on file)."""
    w.remit([one(start + k, allowed, code, **kw) for k in range(n)], day, **payer)
    for k in range(n if npi else 0):
        sent_as(w, start + k, npi, code)


def in_kentucky(w) -> None:
    """Every claim as sent names a Kentucky office (a product's price is its office's state's)."""
    x12_837.ensure_schema(w.store.conn)
    w.store.conn.execute("UPDATE claims_837 SET billing_state = 'KY'")
    w.store.conn.commit()


# =============================================================================================== what is listed
def test_a_physicians_visit_allowed_the_pa_price_is_an_item(w):
    visits(w, 900, 1, "68.00", DOC, "20260520")
    visits(w, 910, 1, "68.00", NP, "20260520")                     # the NP's own visit that day is paid right
    det = w.run(today=TODAY)
    row = w.one(SHORT)
    assert row["patient_control_number"] == pcn(900) and row["finding_id"] == _fid("UNDERPAID_VS_OWN_RATE", row["line_key"])
    assert row["title"] == "99213 allowed $68.00, the lower price for PAs and NPs, vs $80.00 for a physician (Cigna)"
    assert (row["expected_cents"], row["allowed_cents"], row["shortfall_cents"]) == (8000, 6800, 1200)
    assert (row["category"], row["actionable"], row["work_state"]) == ("underpayment", "appeal", "work_now")
    ev = row["ev"]
    assert (ev["clinician_by_837"], ev["usual_n"], ev["usual_share"]) == ("physician", 13, round(12 / 13, 3)), ev
    assert ev["basis"] == "Cigna usual 2026 rate for 99213 where the claim as sent names a physician (n=13)"
    assert count(det, ROUTINE) == (0, 0) and det.ema_counts["physician_lines_by_837"] == 13 and not failed(det), failed(det)


def test_the_price_never_goes_above_the_lines_charge(w):
    """Billed at $75.00, so $75.00 is all Cigna owes a physician for it. A line billed at the $68.00 it was allowed is short of nothing."""
    visits(w, 900, 1, "68.00", DOC, "20260520", charge="75.00")
    visits(w, 910, 1, "68.00", DOC, "20260520", charge="68.00")
    w.run(today=TODAY)
    row = w.one(SHORT)
    assert (row["patient_control_number"], row["expected_cents"], row["shortfall_cents"]) == (pcn(900), 7500, 700)
    assert row["title"] == "99213 allowed $68.00, the lower price for PAs and NPs, vs $75.00 for a physician (Cigna)"
    assert row["ev"]["basis"].endswith(", capped at the line's charge"), row["ev"]


# =============================================================================================== what proves no price
@pytest.mark.parametrize("lines, listed", [([("80.00", 8)], 0), ([("80.00", 9)], 1), ([("80.00", 6), ("90.00", 5)], 0)],
                         ids=["nine lines in all", "ten lines in all", "no one amount on six in ten"])
def test_the_price_for_physicians_takes_ten_lines_and_one_amount(tmp_path, kind, lines, listed):
    w = World(tmp_path, kind)
    types(w, (DOC, "100.00", DR, 1), (NP, "85.00", NR, 40))
    visits(w, 100, 40, "68.00", NP)
    for at, (allowed, n) in enumerate(lines):
        visits(w, 200 + 20 * at, n, allowed, DOC)
    visits(w, 900, 1, "68.00", DOC, "20260520")
    w.run(today=TODAY)
    assert len(w.rows(SHORT)) == listed
    w.store.close()


@pytest.mark.parametrize("what", ["no claim as sent", "another year", "a price of its own", "a small difference", "far below", "drug", "facility",
                                  "several units", "units on the claim only", "taken back", "copy", "after another payer", "voided"])
def test_lines_left_alone(w, what):
    """A line nothing says who gave; the price of another year; a line paid $75.00 (6 percent under: no PA's price) or $64.00 (20 percent); a
    drug, whose price hangs on nobody's degree; a surgery center's line; several units, on the remittance or on the claim alone; a payment
    taken back since; an answer delivered twice (one item); an answer after another payer; and one to a claim the practice voided."""
    listed = 0
    if what == "no claim as sent":
        visits(w, 900, 1, "68.00", None, "20260520")
    elif what == "another year":
        w.remit([one(900, "68.00", dos="20251201")], "20251220", **CIGNA)
        sent_as(w, 900, DOC)
    elif what in ("a price of its own", "far below"):
        visits(w, 900, 1, "75.00" if what == "a price of its own" else "64.00", DOC, "20260520")
    elif what == "a small difference":
        for start, n, allowed, npi in ((300, 40, "4.25", NP), (350, 12, "5.00", DOC), (900, 1, "4.25", DOC)):
            visits(w, start, n, allowed, npi, code="17003", charge="12.00")
    elif what == "drug":
        for start, n, allowed, npi in ((300, 40, "17.00", NP), (350, 12, "20.00", DOC), (900, 1, "17.00", DOC)):
            visits(w, start, n, allowed, npi, code="J3301", charge="50.00")
    elif what == "facility":
        for start, n, allowed, npi in ((300, 40, "51.00", NP), (350, 12, "60.00", DOC), (900, 1, "51.00", DOC)):
            visits(w, start, n, allowed, npi, pos="22")
    elif what == "several units":
        for start, n, allowed, npi in ((300, 40, "17.00", NP), (350, 12, "20.00", DOC)):
            visits(w, start, n, allowed, npi, code="96900", charge="60.00")
        visits(w, 900, 1, "34.00", DOC, code="96900", charge="120.00", units="2")
    elif what == "units on the claim only":
        for start, n, allowed, npi in ((300, 40, "17.00", NP), (350, 12, "20.00", DOC), (900, 1, "17.00", DOC)):
            visits(w, start, n, allowed, npi, code="96900", charge="60.00", units="" if start == 900 else "1")
        w.store.conn.execute("UPDATE lines_837 SET units = 2, charge_cents = 6000, line_seq = 1, patient_control_number = ? WHERE claim_837_key = 's900'",
                             (pcn(900),))
        w.store.conn.commit()
    elif what == "voided":
        w.remit([one(900, "68.00").replace("*11~NM1*QC", "*11*8~NM1*QC")], "20260520", **CIGNA)
        sent_as(w, 900, DOC)
    elif what == "taken back":
        visits(w, 900, 1, "68.00", DOC, "20260520")
        w.remit([nameless(reversal(900, "99213", "160.00", "68.00", cfi="CI"))], "20260601", **CIGNA)
    elif what == "copy":
        listed = 1
        visits(w, 900, 1, "68.00", DOC, "20260520")
        w.remit([one(900, "68.00")], "20260520", **CIGNA)
    elif what == "after another payer":
        w.remit([claim(900, sv("99213", "160.00", "20.00", "20.00", "1", "CAS*CO*45*140.00~"), "160.00", "20.00")], "20260505")
        w.remit([one(900, "68.00", cas="CAS*OA*23*20.00~CAS*CO*45*72.00~")], "20260520", **CIGNA)
        sent_as(w, 900, DOC)
    det = w.run(today=TODAY)
    assert len([r for r in w.rows(SHORT) if r["ev"].get("clinician_by_837")]) == listed, w.rows(SHORT)
    assert count(det, ROUTINE) == (0, 0)


def test_a_line_the_usual_rule_already_lists_is_one_item(tmp_path, kind):
    """Most of the insurer's lines are physicians': its usual amount is the $80.00, and the visit at $68.00 is on the list by that."""
    w = World(tmp_path, kind)
    types(w, (DOC, "100.00", DR, 1), (NP, "85.00", NR, 40))
    visits(w, 200, 24, "80.00", DOC)
    visits(w, 900, 1, "68.00", DOC, "20260520")
    w.run(today=TODAY)
    row = w.one(SHORT)
    assert row["title"] == "99213 allowed $68.00 vs usual $80.00 (Cigna)" and "clinician_by_837" not in row["ev"]
    w.store.close()


def test_a_line_another_rule_lists_is_one_item(w):
    """The visit was charged the fee of 99214 and paid as 99213: that item asks for the higher level's price, this line's lower price with it."""
    visits(w, 300, 30, "120.00", DOC, code="99214", charge="220.00")
    visits(w, 900, 1, "68.00", DOC, "20260520", charge="220.00")
    w.run(today=TODAY)
    rows = w.rows(f"patient_control_number='{pcn(900)}'")
    assert [r["signal"] for r in rows] == ["DOWNCODE_CHARGE"], [r["title"] for r in rows]


def test_too_few_lines_behind_the_usual_amount_prove_the_physicians_price_all_the_same(tmp_path, kind):
    """Twelve physicians' visits at $80.00 and three NPs': the $80.00 is Cigna's usual amount, with too few lines behind it for a line of a
    clinician nobody names. Twelve lines by physicians are enough for a physician's."""
    w = World(tmp_path, kind)
    types(w, (DOC, "100.00", DR, 1), (NP, "85.00", NR, 40))
    visits(w, 100, 3, "68.00", NP)
    visits(w, 200, 12, "80.00", DOC)
    visits(w, 900, 1, "68.00", DOC, "20260520")
    det = w.run(today=TODAY)
    assert w.one(SHORT)["patient_control_number"] == pcn(900) and not failed(det), failed(det)
    w.store.close()


def test_a_products_price_made_by_its_pas_lines_is_no_physicians(tmp_path, kind):
    """Cigna's usual amount is the $80.00. On its HMO claims three NPs' visits were allowed $68.00: beside them a visit at $68.00 that names
    nobody looks paid the HMO's own price. The claim names a physician."""
    w = World(tmp_path, kind)
    types(w, (DOC, "100.00", DR, 1), (NP, "85.00", NR, 40))
    visits(w, 200, 24, "80.00", DOC)
    visits(w, 100, 3, "68.00", NP, cfi="HM")
    visits(w, 900, 1, "68.00", DOC, "20260520", cfi="HM")
    in_kentucky(w)
    det = w.run(today=TODAY)
    row = w.one(SHORT)
    assert row["ev"].get("clinician_by_837") == "physician" and row["finding_id"] not in det.retired, det.retired
    w.store.close()


@pytest.mark.parametrize("most", [NP, DOC], ids=["most lines are NPs'", "most lines are physicians'"])
def test_85_percent_of_medicares_fee_is_no_physicians_price(tmp_path, kind, most):
    """An Advantage plan pays by Medicare's fee schedule. 85 percent of the fee is right for a PA or NP, and an unnamed line at it is read
    as theirs; the claim as sent names a physician for this one. The weekly audit does not call the item settled."""
    w = World(tmp_path, kind)
    types(w, (DOC, "100.00", DR, 1), (NP, "85.00", NR, 40))
    fee = medicare_amount("2026", "KY", "99213")
    full, lower = f"{fee / 100:.2f}", f"{round(fee * 0.85) / 100:.2f}"
    plan = dict(payer=HUMANA, cfi="16")
    visits(w, 100, 40 if most == NP else 3, lower, NP, **plan)
    visits(w, 200, 12 if most == NP else 30, full, DOC, **plan)
    visits(w, 900, 1, lower, DOC, "20260520", **plan)
    in_kentucky(w)
    det = w.run(today=TODAY)
    row = w.one(SHORT)
    gap = fee - round(fee * 0.85)
    assert (row["patient_control_number"], row["shortfall_cents"]) == (pcn(900), gap)
    assert ("clinician_by_837" in row["ev"]) == (most == NP) and not failed(det), failed(det)
    # the three NPs' own visits are paid right and counted so (where most are theirs, the 85 percent is the usual amount itself)
    assert count(det, "paid_medicare_fee") == ((0, 0) if most == NP else (3, 3 * gap)), dict(det.ema_counts)
    said = selfcheck.self_audit(w.store.conn, today=TODAY, force=True)
    assert (said["precision"]["possible_waste"], said["coverage"]["missed"], said["gaps_n"], said["wasted_n"]) == (0, 0, 0, 0), said
    w.store.close()


def test_medicares_own_fee_is_a_physicians_price(tmp_path, kind):
    """The plan pays its physicians a fifth more than Medicare's fee. One physician's visit was allowed the fee itself, which is near a
    PA's share of the plan's price by chance: paid by the published schedule, and counted."""
    w = World(tmp_path, kind)
    types(w, (DOC, "100.00", DR, 1), (NP, "85.00", NR, 40))
    fee = medicare_amount("2026", "KY", "99213")
    full = round(fee / 0.84)
    plan = dict(payer=HUMANA, cfi="16")
    visits(w, 100, 40, f"{round(full * 0.85) / 100:.2f}", NP, **plan)
    visits(w, 200, 12, f"{full / 100:.2f}", DOC, **plan)
    visits(w, 900, 1, f"{fee / 100:.2f}", DOC, "20260520", **plan)
    in_kentucky(w)
    det = w.run(today=TODAY)
    assert not w.rows(SHORT) and count(det, "physician_at_np_price_own_product") == (1, full - fee), dict(det.ema_counts)
    w.store.close()


def test_a_line_of_a_review_someone_worked_stays_there(tmp_path, kind):
    """Six unnamed visits at $68.00 beside Cigna's usual $80.00 are one question for the owner, who asked it. Then the NPs' visits come in,
    and $68.00 is the usual amount. Two of the six are physicians' by their claims: they stay on that review, with no second item."""
    w = World(tmp_path, kind)
    types(w, (DOC, "100.00", DR, 1), (NP, "85.00", NR, 40))
    visits(w, 200, 24, "80.00", DOC)
    visits(w, 300, 4, "68.00", None, "20260422")
    visits(w, 900, 2, "68.00", DOC, "20260422")
    det = w.run(today=TODAY)
    review = w.one("signal='SECOND_RATE'")
    assert len(review["ev"]["line_keys"]) == 6 and not w.rows(SHORT) and count(det, ROUTINE) == (0, 0)
    apply_status(w.store.conn, review["finding_id"], "appealed", "Asked Cigna about the six", actor="owner", at="2026-06-16T15:00:00+00:00")
    visits(w, 400, 60, "68.00", NP, "20260618")
    det = w.run(today="2026-06-20")
    assert not w.rows(SHORT), [r["title"] for r in w.rows(SHORT)]
    assert len(w.one("signal='SECOND_RATE'")["ev"]["line_keys"]) == 6 and not failed(det), failed(det)
    w.store.close()


def test_a_product_that_pays_physicians_the_lower_price_is_only_counted(w):
    """The twelve physicians' visits at $80.00 were on Cigna's commercial claims. On its HMO claims (filing indicator HM) two were allowed
    $68.00: two items, as two lines are no price of a product for any other short payment. A third shows the HMO's own price for
    physicians, a contract question: all three are counted."""
    for k in range(3):
        sent_as(w, 900 + k, DOC)
    in_kentucky(w)
    w.remit([one(900 + k, "68.00", cfi="HM") for k in range(2)], "20260520", **CIGNA)
    det = w.run(today=TODAY)
    assert len(w.rows(SHORT)) == 2 and count(det, "physician_at_np_price_own_product") == (0, 0), dict(det.ema_counts)
    w.remit([one(902, "68.00", cfi="HM")], "20260601", **CIGNA)
    det = w.run(today=TODAY)
    assert not w.rows(SHORT) and count(det, "physician_at_np_price_own_product") == (3, 3600) and not failed(det), failed(det)


@pytest.mark.parametrize("most_of_cignas", ["68.00", "60.00"], ids=["the same lower price", "another amount"])
def test_the_amount_of_an_employers_plan(tmp_path, kind, most_of_cignas):
    """An employer's plan at Cigna pays the visit at $68.00, on a schedule of its own. A physician's visit at $68.00 under no plan's number
    may be that plan's, and is counted. Where $68.00 is also what Cigna itself pays its PAs and NPs, the plan's equal amount says nothing,
    and the visit is an item."""
    w = World(tmp_path, kind)
    types(w, (DOC, "100.00", DR, 1), (NP, "85.00", NR, 40))
    visits(w, 100, 40, most_of_cignas, NP)
    visits(w, 200, 12, "80.00", DOC)
    plan = dict(group="EMP100", cfi="CI")
    w.remit([nameless(c) for c in many(300, 24, "99214", "220.00", "130.00", cfi="CI") + many(330, 24, "17003", "12.00", "5.00", cfi="CI")
             + many(400, 24, "99213", "160.00", "68.00", **plan) + many(430, 24, "99214", "220.00", "100.00", **plan)
             + many(460, 24, "17003", "12.00", "3.00", **plan)], "20260420", **CIGNA)
    visits(w, 900, 1, "68.00", DOC, "20260520")
    det = w.run(today=TODAY)
    assert det.splits, "the plan's schedule is read apart"
    mine = [r for r in w.rows(SHORT) if r["patient_control_number"] == pcn(900)]
    if most_of_cignas == "68.00":
        assert len(mine) == 1 and mine[0]["shortfall_cents"] == 1200, dict(det.ema_counts)
    else:
        assert not mine and count(det, "physician_at_np_price_own_product") == (1, 1200), dict(det.ema_counts)
    w.store.close()


def test_a_line_of_a_repricing_request_is_left_there(tmp_path, kind):
    """Cigna raised its PAs' and NPs' price from $68.00 to $69.00 in January. A physician's visit priced at last year's $68.00 is one line of
    the request to reprice the year's visits: no second item beside it."""
    w = World(tmp_path, kind)
    types(w, (DOC, "100.00", DR, 1), (NP, "85.00", NR, 40))
    w.remit([one(300 + k, "68.00", dos="20251110") for k in range(40)], "20251120", **CIGNA)
    w.remit([one(400 + k, "69.00", dos="20260201") for k in range(40)], "20260220", **CIGNA)
    w.remit([one(500 + k, "81.00", dos="20260201") for k in range(12)], "20260220", **CIGNA)
    for k in range(12):
        sent_as(w, 500 + k, DOC)
    visits(w, 900, 1, "68.00", DOC, "20260520")
    det = w.run(today=TODAY)
    asked = w.one("signal='OLD_FEE_SCHEDULE'")
    assert not w.rows(SHORT) and len(asked["ev"]["line_keys"]) == 1, (w.rows(SHORT), asked["ev"])
    assert not failed(det), failed(det)
    w.store.close()


@pytest.mark.parametrize("plan", [None, "TESTGRP77", "TESTGRP88"], ids=["no plan named", "a plan that pays physicians in full", "another plan"])
def test_a_physicians_visit_on_the_patients_deductible(w, on_patient_rated, plan):
    """All of the $68.00 is on the deductible: short all the same, the patient's to pay or the payer's (the owner's rule for any short
    payment). Under a plan that was not seen to allow a physician the $80.00, the amount may be that plan's own: counted."""
    visits(w, 880, 1, "80.00", DOC, "20260501", group="TESTGRP77")
    w.remit([on_patient(900, group=plan)], "20260520", **CIGNA)
    sent_as(w, 900, DOC)
    det = w.run(today=TODAY)
    if plan == "TESTGRP88":
        assert not w.rows(SHORT) and count(det, "physician_at_np_price_own_product") == (1, 1200), dict(det.ema_counts)
        return
    row = w.one(SHORT)
    assert row["title"] == ("99213 allowed $68.00, the lower price for PAs and NPs, vs $80.00 for a physician (Cigna), all of it on the "
                            "patient's deductible")
    assert (row["shortfall_cents"], row["ev"]["to_patient"], row["ev"]["usual_n"]) == (1200, {"deductible": 6800}, 13), row["ev"]
    assert not failed(det), failed(det)
    said = story.explain(w.store.conn, row["finding_id"], today=TODAY)["verdict"]["sentence"]
    assert ("Allowed at the lower price for PAs and NPs, all of it on the patient's deductible: Cigna allowed $68.00 for 99213, and pays a "
            "physician $80.00") in said and "$12.00 less, and paid $0. Its remittance names no clinician" in said, said
    told = " ".join(story.next_step(w.store.conn, row["finding_id"], today=TODAY)["steps"])
    assert "put all of it on the patient's deductible" in told, told


# =============================================================================================== what the insurer does as a rule
def test_a_lower_price_paid_to_physicians_again_and_again_is_counted_not_listed(w):
    """Four visits are four items. A fifth shows Cigna pays physicians so as a rule: one question about its contract. All five are counted,
    the items leave by that name, and the one a biller asked about stays."""
    visits(w, 900, 4, "68.00", DOC, "20260520")
    det = w.run(today=TODAY)
    assert len(w.rows(SHORT)) == 4 and count(det, ROUTINE) == (0, 0)
    fid = w.one(f"{SHORT} AND patient_control_number='{pcn(900)}'")["finding_id"]
    apply_status(w.store.conn, fid, "appealed", "Asked Cigna for the physician's price", actor="biller", at="2026-06-16T15:00:00+00:00")
    visits(w, 904, 1, "68.00", DOC, "20260618")
    det = w.run(today="2026-06-20")
    row = w.one(SHORT)
    assert (row["finding_id"], row["status"], row["shortfall_cents"]) == (fid, "appealed", 1200)
    assert count(det, ROUTINE) == (4, 4800) and not failed(det), failed(det)
    assert list(det.retired.values()).count(ROUTINE) >= 3
    assert not w.rows("signal IN ('SECOND_RATE', 'PROVIDER_RATE_GAP')")


def test_a_physicians_price_is_asked_for_after_a_dispute_with_no_answer_and_on_a_day_that_may_explain_it(w, monkeypatch):
    visits(w, 900, 1, "68.00", DOC, "20260520")
    w.run(today=TODAY)
    ask = "ask Cigna to reprocess 99213 at its price for a physician ($80.00): the claim as sent names one."
    last, action = steps_after_a_dispute(w, monkeypatch, w.one(SHORT)["finding_id"])
    assert last == f"Denied again, or nothing on file: {ask}"
    assert action == f"Check first: this looks like a surgery-center day. If that explains the amount, let it go with that reason; if not, {ask}"


@pytest.mark.parametrize("cas", ["", "CAS*CO*45*80.00**97*12.00~"], ids=["below the usual amount", "cut in part as bundled"])
def test_an_item_someone_started_keeps_its_words(tmp_path, kind, cas):
    """Most visits are the physicians' here, so the line has an item by another rule. Once a person started it, that rule makes it again
    each run, and this one writes no other words over it."""
    w = World(tmp_path, kind)
    types(w, (DOC, "100.00", DR, 1), (NP, "85.00", NR, 40))
    visits(w, 100, 3, "68.00", NP)
    visits(w, 200, 40, "80.00", DOC)
    visits(w, 900, 1, "68.00", DOC, "20260520", cas=cas)
    w.run(today=TODAY)
    mine = f"patient_control_number='{pcn(900)}'"
    before = w.one(mine)
    w.store.conn.execute("UPDATE findings SET status='in_progress' WHERE finding_id=?", (before["finding_id"],))
    w.store.conn.commit()
    det = w.run(today=TODAY)
    after = w.one(mine)
    assert (after["finding_id"], after["status"], after["shortfall_cents"]) == (before["finding_id"], "in_progress", 1200)
    assert (after["signal"], after["title"]) == (before["signal"], before["title"]) == \
        (("BUNDLED_IN_PART" if cas else "UNDERPAID_VS_OWN_RATE"), before["title"]) and "clinician_by_837" not in after["ev"]
    assert not failed(det), failed(det)
    w.store.close()


def test_a_claims_lower_schedule_takes_no_physicians_line(w):
    """Cigna allowed 11102 $70.00 of its $100.00 on six visits (one review for the owner), five of them an NP's. The sixth is a
    physician's, allowed the NPs' $68.00 for 99213 too: an item of its own, for whose line it is, never a review of that code."""
    lines = sv("99213", "160.00", "68.00", "68.00", "1", "CAS*CO*45*92.00~") + sv("11102", "200.00", "70.00", "70.00", "1", "CAS*CO*45*130.00~")
    visits(w, 300, 24, "100.00", None, code="11102", charge="200.00")
    w.remit([nameless(claim(900 + k, lines, "360.00", "138.00", cfi="CI")) for k in range(6)], "20260520", **CIGNA)
    for k in range(6):
        sent_as(w, 900 + k, NP if k else DOC, "99213")
    w.run(today=TODAY)
    row = w.one(SHORT)
    assert (row["patient_control_number"], row["procedure_code"], row["shortfall_cents"]) == (pcn(900), "99213", 1200)
    assert w.one("signal='SECOND_RATE'")["procedure_code"] == "11102"


def test_a_payment_taken_back_is_no_sign_of_what_the_insurer_pays(w):
    """Five physicians' visits at $68.00, one of them taken back since: four are listed, not five counted as Cigna's rule."""
    visits(w, 900, 5, "68.00", DOC, "20260520")
    w.remit([nameless(reversal(904, "99213", "160.00", "68.00", cfi="CI"))], "20260601", **CIGNA)
    det = w.run(today=TODAY)
    assert {r["patient_control_number"] for r in w.rows(SHORT)} == {pcn(900 + k) for k in range(4)} and count(det, ROUTINE) == (0, 0)


# =============================================================================================== what happens to the item, and its words
@pytest.mark.parametrize("others, cfi", [(0, "CI"), (4, "CI"), (5, "CI"), (3, "HM")], ids=[
    "alone", "beside four at the lower price", "beside five at the lower price, Cigna's rule", "beside three of its HMO's, the HMO's own price"])
def test_the_payer_paying_the_physicians_price_closes_the_item(w, others, cfi):
    """Cigna takes its answer back and pays the physician's price: the item closes as paid, with the $12.00 that came in. It never just leaves
    the lists. And it is no line of its own in what the others show: four at the lower price are four items, five are Cigna's rule and three on
    HMO claims are its HMO's own price, counted without it."""
    visits(w, 900, 1, "68.00", DOC, "20260520", cfi=cfi)
    w.run(today=TODAY)
    assert w.one(SHORT)["work_state"] == "work_now"
    visits(w, 901, others, "68.00", DOC, "20260520", cfi=cfi)
    in_kentucky(w)
    w.remit([nameless(reversal(900, "99213", "160.00", "68.00", cfi=cfi)), one(900, "80.00", cfi=cfi)], "20260610", **CIGNA)
    det = w.run(today="2026-06-20")
    got = {r["patient_control_number"]: (r["status"], r["work_state"], r["recovered_cents"]) for r in w.rows(SHORT)}
    listed = others if others == 4 else 0
    assert got == {pcn(900): ("resolved", "done", 1200), **{pcn(901 + k): ("open", "work_now", None) for k in range(listed)}}, got
    assert count(det, ROUTINE) == ((5, 6000) if others == 5 else (0, 0)) and not failed(det), failed(det)
    assert count(det, "physician_at_np_price_own_product") == ((3, 3600) if cfi == "HM" else (0, 0)), dict(det.ema_counts)


@pytest.mark.parametrize("share", [False, True], ids=["nothing more", "its share after Humana"])
def test_an_insurer_that_comes_second_owes_no_physicians_price(w, share):
    """Cigna takes its answer back because Humana comes first. Humana pays, more than Cigna's own price, and Cigna may then pay its share after
    it and allow its full $80.00. That is no new answer of a first insurer's: nobody has work on the visit, and nothing is counted as recovered."""
    visits(w, 900, 1, "68.00", DOC, "20260520")
    w.run(today=TODAY)
    assert w.one(SHORT)["work_state"] == "work_now"
    w.remit([nameless(reversal(900, "99213", "160.00", "68.00", cfi="CI"))], "20260610", **CIGNA)
    w.remit([claim(900, sv("99213", "160.00", "90.00", "90.00", "1", "CAS*CO*45*70.00~"), "160.00", "90.00")], "20260612", payer="HUMANA", payer_id="61101")
    if share:
        w.remit([nameless(claim(900, sv("99213", "160.00", "5.00", "80.00", "1", "CAS*CO*45*65.00~CAS*OA*23*90.00~"), "160.00", "5.00", cfi="CI"))],
                "20260614", **CIGNA)
    det = w.run(today="2026-06-20")
    assert not w.rows(SHORT) and not w.rows("work_state='work_now'") and not failed(det), ([dict(r) for r in w.rows(SHORT)], failed(det))


def test_an_answer_taken_back_and_given_again_is_counted_once(w):
    """Five physicians' visits at the lower price are Cigna's rule. One of them was taken back and answered the same way again: five, not six."""
    visits(w, 900, 5, "68.00", DOC, "20260520")
    w.remit([nameless(reversal(904, "99213", "160.00", "68.00", cfi="CI")), one(904, "68.00")], "20260601", **CIGNA)
    det = w.run(today=TODAY)
    assert not w.rows(SHORT) and count(det, ROUTINE) == (5, 6000) and not failed(det), (dict(det.ema_counts), failed(det))


def test_the_words_say_the_remittance_names_nobody_and_the_claim_a_physician(w):
    visits(w, 900, 1, "68.00", DOC, "20260520")
    w.run(today=TODAY)
    row = w.one(SHORT)
    said = story.explain(w.store.conn, row["finding_id"], today=TODAY)["verdict"]["sentence"]
    for words in ("Paid at the lower price for PAs and NPs: Cigna allowed $68.00 for 99213, and pays a physician $80.00", "$12.00 less",
                  "Its remittance names no clinician; the claim as sent names a physician."):
        assert words in said, (words, said)
    step = story.next_step(w.store.conn, row["finding_id"], today=TODAY)
    assert step["action"] == "Ask Cigna to reprocess 99213 at its price for a physician ($80.00): the claim as sent names one.", step["action"]
    told = " ".join(step["steps"])
    assert "has the clinician on file as a PA or NP" in told and "multiple-procedure" not in told, told
    assert "price for a physician for 99213" in step["expected_basis"], step["expected_basis"]
    f = dict(row, evidence=row["ev"])
    letter = appeals.build_packet({"finding": f, "remit": {}, "claim": {}, "lines": []})["letter"]
    for words in ("CPT 99213 on the date of service above was allowed at $68.00.", "is $80.00, as 13 of its other payments to this practice in 2026 show.",
                  "The remittance names no rendering clinician. The claim as submitted names a physician, and the amount allowed is the plan's "
                  "lower rate for physician assistants and nurse practitioners.", "Requested action: pay the difference of $12.00."):
        assert words in letter, (words, letter)
    assert "No multiple-procedure reduction" not in letter
    asked = routes.values(w.store.conn, f, {}, {}, {"route": "rate", "action": ""}, None, False, TODAY)["reason"]
    assert asked == ("99213 was allowed $68.00. The claim names a physician, and your price for one is $80.00. Please reprocess it at that "
                     "price (underpaid by $12.00).")


def test_the_self_audit_calls_no_such_item_settled(w):
    visits(w, 900, 1, "68.00", DOC, "20260520")
    w.run(today=TODAY)
    w.one(SHORT)
    said = selfcheck.self_audit(w.store.conn, today=TODAY, force=True)
    assert (said["precision"]["possible_waste"], said["coverage"]["missed"], said["gaps_n"], said["wasted_n"]) == (0, 0, 0, 0), said
