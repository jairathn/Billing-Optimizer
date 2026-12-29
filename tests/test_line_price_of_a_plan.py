"""What a refused or lowered line is worth at its own plan (24 Dec 2026, the hand read of the billers' list).

The size of a refusal comes from what the payer usually allows. These are the cases where the claim itself, or the plan behind it,
says more: a payer that pays a share of the charge, a second unit nobody counted, a G2211 the payer never pays, a visit answered at a
lower level, a plan that pays its PAs and NPs another price.

Everything here is invented: names, member numbers, provider ids, claim ids, contract classes, traces and amounts. Each test runs on
both kinds of store: the server's file and the serverless image held in memory."""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch.mpfs import medicare_amount  # noqa: E402
from tests.test_plan_price import ANTHEM, CIGNA, HUMANA, TODAY  # noqa: E402
from tests.test_plan_rates import DR, NP2, NR, NR2, claim, many, pcn, types, visit  # noqa: E402
from tests.test_sizes_and_rates import DOC, NP, World, sv  # noqa: E402

UNION = dict(payer="UNITED MINE WORKERS OF AMERICA", payer_id="UMWTEST")
SMALL = dict(payer="RIVERBEND HEALTH PLAN", payer_id="RIVTEST")


@pytest.fixture(params=["file", "compact"])
def kind(request):
    return request.param


@pytest.fixture
def w(tmp_path, kind):
    world = World(tmp_path, kind)
    types(world, (DOC, "127.80", DR, 1), (NP, "108.63", NR, 40), (NP2, "108.63", NR2, 70))
    yield world
    world.store.close()


def ok(code: str, charge: str, allowed: str, dos: str = "20260512", **kw) -> str:
    return sv(code, charge, allowed, allowed, "1", f"CAS*CO*45*{float(charge) - float(allowed):.2f}~", dos, **kw)


def no(code: str, charge: str, dos: str = "20260512", carc: str = "16", units: str = "1", **kw) -> str:
    return sv(code, charge, "0", None, units, f"CAS*CO*{carc}*{charge}~", dos, **kw)


def answer(i: int, *lines: str, charge: str, paid: str, dos: str = "20260512", status: str = "1", **kw) -> str:
    return claim(i, "".join(lines), charge, paid, dos=dos, **kw).replace(f"CLP*{pcn(i)}*1*", f"CLP*{pcn(i)}*{status}*", 1)


def size(w: World, code: str, i: int = 900) -> tuple[int, str]:
    row = w.one(f"procedure_code='{code}' AND patient_control_number='{pcn(i)}'")
    return row["shortfall_cents"], row["ev"].get("basis") or ""


# ======================================================================================= a price that is a share of the charge
def shares(w: World, pct: float = 0.80, payer: dict = CIGNA) -> None:
    """The payer allows most plans the same share of every charge."""
    out = []
    for j, (code, charge) in enumerate((("99213", 150.00), ("11102", 200.00), ("17000", 100.00), ("G2211", 40.00))):
        out += many(100 + 30 * j, 25, code, f"{charge:.2f}", f"{charge * pct:.2f}", dos="20260110")
    w.remit(out, "20260301", **payer)


@pytest.mark.parametrize("code,charge,usual,here", [("99213", "150.00", 0.80, 0.85), ("G2211", "40.00", 0.95, 0.80)])
def test_a_refused_line_is_worth_the_share_of_the_charge_its_claims_other_lines_were_paid(w, code, charge, usual, here):
    """A payer that pays most plans one share of the charge paid the other lines of this claim another one: the refused line, won, is
    paid that share too."""
    shares(w, usual)
    first = ("99213", "150.00") if code == "G2211" else ("11102", "200.00")
    w.remit([answer(900, ok(*first, f"{float(first[1]) * here:.2f}"), ok("17000", "100.00", f"{100 * here:.2f}"), no(code, charge),
                    charge=f"{float(first[1]) + 100 + float(charge):.2f}", paid=f"{(float(first[1]) + 100) * here:.2f}")], "20260601", **CIGNA)
    w.run(today=TODAY)
    cents, basis = size(w, code)
    assert cents == round(float(charge) * here * 100), (cents, basis)
    assert f"{here:.0%} of the charge" in basis and "other lines" in basis, basis


def test_a_plan_with_its_own_share_of_the_charge_sizes_a_claim_refused_whole(w):
    """No other line of the claim was paid: the plan's other claims say which share it pays."""
    shares(w)
    own = dict(cls="PPO SELECT NETWORK", group="GRP77")
    w.remit([visit(300 + k, c, ch, a, dos=f"202602{k + 1:02d}", **own) for k, (c, ch, a) in enumerate(
        (("11102", "200.00", "170.00"), ("17000", "100.00", "85.00"), ("11102", "200.00", "170.00"), ("17000", "100.00", "85.00")))],
        "20260301", **CIGNA)
    w.remit([answer(900, no("99213", "150.00"), charge="150.00", paid="0", **own)], "20260601", **CIGNA)
    w.run(today=TODAY)
    cents, basis = size(w, "99213")
    assert cents == 12750 and "85% of the charge" in basis, (cents, basis)


def test_a_payer_with_a_price_list_is_never_read_as_a_share_of_the_charge(w):
    """The payer's usual prices are no round share of the charges: a line of the claim that is one by chance says nothing."""
    w.remit(many(100, 25, "99213", "150.00", "97.13", dos="20260110") + many(130, 25, "11102", "200.00", "103.40", dos="20260110"), "20260301", **CIGNA)
    w.remit([answer(900, ok("11102", "200.00", "170.00"), no("99213", "150.00"), charge="350.00", paid="170.00")], "20260601", **CIGNA)
    w.run(today=TODAY)
    assert size(w, "99213")[0] == 9713


# ======================================================================================= a visit lowered on the answer
@pytest.mark.parametrize("allowed, want, doctors, nurses", [("76.00", 3400, 25, 8), ("76.00", 3400, 25, 0), ("64.60", 2890, 25, 8), ("64.60", 2890, 0, 25)],
                         ids=["at the full price", "at the full price, the NP's not known", "at the NP's price", "only NPs were paid the lower level"])
def test_a_lowered_visit_is_worth_the_price_its_own_answer_paid_at(w, allowed, want, doctors, nurses):
    """The plan pays its physicians $110.00 for 99214 and $76.00 for 99213, and its NPs 85 percent of each. A nurse practitioner's 99214 was
    answered as a 99213. Allowed at the full $76.00, the plan paid this visit at its full prices: the 99214 is worth $110.00, and $34.00 is
    missing, not the $17.50 left up to the NP's price (a row of the hand read of 29 Dec 2026). Allowed at the NP's $64.60, it is $28.90."""
    nurse = dict(npi=NP, prov=NR)
    w.remit(many(100, 25, "99214", "200.00", "110.00", dos="20260110") + many(130, doctors, "99213", "150.00", "76.00", dos="20260110")
            + many(160, 8, "99214", "200.00", "93.50", dos="20260110", **nurse)
            + many(170, nurses, "99213", "150.00", "64.60", dos="20260110", **nurse), "20260301", **CIGNA)
    line = sv("99213", "200.00", allowed, allowed, "1*HC:99214", f"CAS*CO*45*{200 - float(allowed):.2f}~", "20260512")
    w.remit([answer(900, line, charge="200.00", paid=allowed, **nurse)], "20260601", **CIGNA)
    w.run(today=TODAY)
    row = w.one(f"patient_control_number='{pcn(900)}'")
    assert (row["signal"], row["shortfall_cents"]) == ("DOWNCODE_SVC06", want), (row["signal"], row["shortfall_cents"], row["ev"].get("basis"))
    assert ("full price" in row["ev"]["basis"]) is (want == 3400), row["ev"]["basis"]


# ======================================================================================= the units a refusal does not say
@pytest.mark.parametrize("said", ["1", ""], ids=["the refusal says one", "it says nothing"])
def test_two_specimens_refused_on_one_line_are_worth_two(w, said):
    """The line was billed at twice what the practice charges for one 88305: two specimens, whatever the refusal counts."""
    w.remit(many(100, 25, "88305", "190.00", "98.00", dos="20260110"), "20260301", **CIGNA)
    w.remit([answer(900, no("88305", "380.00", units=said), ok("99213", "150.00", "90.00"), charge="530.00", paid="90.00"),
             answer(901, no("88305", "285.00", units=said), ok("99213", "150.00", "90.00"), charge="435.00", paid="90.00")], "20260601", **CIGNA)
    w.run(today=TODAY)
    cents, basis = size(w, "88305")
    assert cents == 19600 and "2 units" in basis, (cents, basis)
    assert size(w, "88305", 901)[0] == 9800             # (one and a half charges are no count of units)


# ======================================================================================= a G2211 its payer never pays
def never_paid(w: World, payer: dict) -> None:
    """The payer refuses every G2211 beside a visit it pays; another payer pays it $16.00."""
    w.remit(many(100, 25, "99213", "150.00", "90.00", dos="20260110"), "20260301", **payer)
    w.remit([answer(200 + k, ok("99213", "150.00", "90.00", f"202602{k + 1:02d}"), no("G2211", "40.00", f"202602{k + 1:02d}", carc="96"),
                    charge="190.00", paid="90.00", dos=f"202602{k + 1:02d}") for k in range(24)], "20260310", **payer)
    w.remit(many(400, 25, "G2211", "40.00", "16.00", dos="20260110"), "20260301", **HUMANA)


def test_a_claim_refused_whole_leaves_out_a_g2211_its_payer_never_pays(w):
    never_paid(w, CIGNA)
    w.remit([answer(900, no("99213", "150.00", carc="197"), no("G2211", "40.00", carc="197"), charge="190.00", paid="0", status="4")], "20260601", **CIGNA)
    w.run(today=TODAY)
    row = w.one("signal='CLAIM_DENIED_UNPAID'")
    assert row["shortfall_cents"] == 9000 and row["ev"].get("never_paid") == ["G2211"], (row["shortfall_cents"], row["ev"])


def test_a_claim_never_answered_leaves_out_a_g2211_its_payer_never_pays(w):
    never_paid(w, CIGNA)
    det = w.run(today=TODAY)
    grp = next(x["payer_group"] for x in det.lines if x.get("patient_control_number") == pcn(100))
    lines, why = [("99213", "2026-05-12", 15000, 1, []), ("G2211", "2026-05-12", 4000, 1, [])], []
    got = det.price_unanswered_lines(grp, "commercial", "2026", lines, bases=why)
    assert [x[3] for x in got] == [9000, 0] and "never pays" in why[1], (got, why)


def test_a_g2211_a_payer_pays_stays_in_the_claims_amount(w):
    w.remit(many(100, 25, "99213", "150.00", "90.00", dos="20260110") + many(130, 25, "G2211", "40.00", "16.00", dos="20260110"), "20260301", **CIGNA)
    w.remit([answer(900, no("99213", "150.00", carc="197"), no("G2211", "40.00", carc="197"), charge="190.00", paid="0", status="4")], "20260601", **CIGNA)
    w.run(today=TODAY)
    row = w.one("signal='CLAIM_DENIED_UNPAID'")
    assert row["shortfall_cents"] == 10600 and "never_paid" not in row["ev"], (row["shortfall_cents"], row["ev"])


# ======================================================================================= a whole claim refused as filed late
@pytest.mark.parametrize("shown", ["its reduction", "its allowed amount"])
def test_a_claim_refused_as_filed_late_is_worth_the_prices_printed_on_it(w, shown):
    """The refusal prints what each line was allowed, by the write-down beside the reason or as an amount of its own: that is what the
    claim is worth, above what the payer usually allows."""
    w.remit(many(100, 25, "99213", "150.00", "90.00", dos="20260110") + many(130, 25, "17000", "100.00", "60.00", dos="20260110"), "20260301", **CIGNA)
    if shown == "its reduction":
        a = sv("99213", "150.00", "0", None, "1", "CAS*CO*45*48.00**29*102.00~", "20260512")
        b = sv("17000", "100.00", "0", None, "1", "CAS*CO*45*30.00**29*70.00~", "20260512")
    else:
        a = sv("99213", "150.00", "0", "102.00", "1", "CAS*CO*29*150.00~", "20260512")
        b = sv("17000", "100.00", "0", "70.00", "1", "CAS*CO*29*100.00~", "20260512")
    w.remit([answer(900, a, b, charge="250.00", paid="0", status="4")], "20260601", **CIGNA)
    w.run(today=TODAY)
    row = w.one("signal='CLAIM_DENIED_UNPAID'")
    assert row["shortfall_cents"] == 17200, (row["shortfall_cents"], row["ev"])


# ======================================================================================= a visit answered at a lower level
def lowered(w: World, payer: dict, allowed: str, **kw) -> tuple[int, str]:
    line = (f"SVC*HC:99213*200.00*{allowed}**1*HC:99214~DTM*472*20260512~CAS*CO*45*{200 - float(allowed):.2f}~AMT*B6*{allowed}~")
    w.remit([claim(900, line, "200.00", allowed, dos="20260512", **kw)], "20260601", **payer)
    w.run(today=TODAY)
    row = w.one("category='downcoding'")
    return row["shortfall_cents"], row["ev"].get("basis") or ""


def test_a_lowered_visit_is_short_of_the_plans_price_for_the_billed_level(w):
    """Both levels' prices are the plan's own: the gap is the one less the other."""
    w.remit(many(100, 25, "99213", "150.00", "80.00", dos="20260110") + many(130, 25, "99214", "200.00", "118.00", dos="20260110"), "20260301", **CIGNA)
    assert lowered(w, CIGNA, "80.00")[0] == 3800


def test_a_plan_that_never_answered_the_billed_level_is_read_by_medicares_ratio_of_the_two(w):
    """The plan paid 99213 many times and 99214 never; another payer's plans pay 99214 $92.00. What another payer allows says nothing here:
    Medicare's fees for the two levels say how much more the higher one brings."""
    w.remit(many(100, 25, "99213", "150.00", "80.00", dos="20260110"), "20260301", **CIGNA)
    w.remit(many(200, 25, "99214", "200.00", "92.00", dos="20260110"), "20260301", **ANTHEM)
    hi, lo = medicare_amount("2026", "KY", "99214"), medicare_amount("2026", "KY", "99213")
    cents, basis = lowered(w, CIGNA, "80.00")
    assert cents == round(8000 * hi / lo) - 8000, (cents, basis)
    assert "Medicare" in basis and "99214" in basis and "99213" in basis, basis


# ======================================================================================= a plan that pays its PAs and NPs another price
def test_a_plan_with_two_prices_sizes_a_refusal_at_the_clinicians_own(w):
    """A small plan with no Medicare payments to type its clinicians by: its visits sit at two prices, $110.00 and 85 percent of it, each
    clinician at one of them. A refused visit is worth its own clinician's price, never one between the two or the other's."""
    doc, pa = "1777777772", "1999999999"
    w.remit([visit(100 + k, "99214", "200.00", "110.00", npi=doc, prov="1*HILL*ANN", dos=f"202602{k + 1:02d}") for k in range(5)]
            + [visit(120 + k, "99214", "200.00", "93.50", npi=pa, prov="1*LAKE*SAM", dos=f"202602{k + 1:02d}") for k in range(5)], "20260301", **UNION)
    w.remit([answer(900, no("99214", "200.00"), charge="200.00", paid="0", npi=pa, prov="1*LAKE*SAM"),
             answer(901, no("99214", "200.00"), charge="200.00", paid="0", npi=doc, prov="1*HILL*ANN", dos="20260513")], "20260601", **UNION)
    w.run(today=TODAY)
    assert (size(w, "99214", 900)[0], size(w, "99214", 901)[0]) == (9350, 11000), (size(w, "99214", 900), size(w, "99214", 901))


# ======================================================================================= a plan that left the code to the deductible
def test_a_refused_visit_is_never_worth_its_whole_charge_where_the_plan_priced_the_code(w):
    """The plan priced the visit on four claims, each left to the patients' deductible: $72.00 is its price, not the charge."""
    ded = [claim(300 + k, sv("99203", "260.00", "0", "72.00", "1", "CAS*CO*45*188.00~CAS*PR*1*72.00~", f"202602{k + 1:02d}"), "260.00", "0",
                 dos=f"202602{k + 1:02d}") for k in range(4)]
    w.remit(ded, "20260301", **SMALL)
    w.remit([answer(900, no("99203", "260.00"), charge="260.00", paid="0")], "20260601", **SMALL)
    w.run(today=TODAY)
    assert size(w, "99203")[0] == 7200, size(w, "99203")


# ======================================================================================= the last batch of the hand read (24 Dec 2026)
MEDICAID = dict(payer="KENTUCKY MEDICAID", payer_id="KYMCD")


@pytest.mark.parametrize("years", ["this year", "over two years"])
def test_a_g2211_kentucky_medicaid_never_paid_is_no_part_of_a_whole_claim(w, years):
    """Kentucky Medicaid refused every G2211 beside a visit it paid. A whole claim it refused is worth the visit alone, whether the
    refusals are all of the claim's year or some are of the year before."""
    w.remit(many(100, 25, "99213", "150.00", "62.00", dos="20260110", cfi="MC"), "20260301", **MEDICAID)
    out = []
    for k in range(12):
        dos = f"202602{k + 1:02d}" if years == "this year" or k % 2 else f"202511{k + 1:02d}"
        out.append(answer(200 + k, ok("99213", "150.00", "62.00", dos), no("G2211", "40.00", dos, carc="96"), charge="190.00", paid="62.00",
                          dos=dos, cfi="MC"))
    w.remit(out, "20260310", **MEDICAID)
    w.remit([answer(900, no("99213", "150.00", carc="197"), no("G2211", "40.00", carc="197"), charge="190.00", paid="0", status="4", cfi="MC")],
            "20260601", **MEDICAID)
    w.run(today=TODAY)
    row = w.one("signal='CLAIM_DENIED_UNPAID'")
    assert row["shortfall_cents"] == 6200 and row["ev"].get("never_paid") == ["G2211"], (row["shortfall_cents"], row["ev"])


@pytest.mark.parametrize("whole", [False, True], ids=["one line refused", "the claim refused whole"])
def test_a_plan_that_pays_most_of_the_charge_never_sizes_a_visit_at_all_of_it(w, whole):
    """The payer's other plans pay more than the practice charges, so the usual price is capped at the charge. This claim's plan pays 93
    percent of every charge: the refused visit is worth that, never its whole charge."""
    w.remit(many(100, 25, "99213", "150.00", "150.00", dos="20260110") + many(130, 25, "11102", "200.00", "200.00", dos="20260110"), "20260301", **CIGNA)
    own = dict(cls="PPO SELECT NETWORK", group="GRP93")
    w.remit([visit(300 + k, c, ch, f"{float(ch) * 0.93:.2f}", dos=f"202602{k + 1:02d}", **own) for k, (c, ch) in enumerate(
        (("11102", "200.00"), ("17000", "100.00"), ("11102", "200.00"), ("17000", "100.00"), ("99214", "215.00")))], "20260301", **CIGNA)
    if whole:
        w.remit([answer(900, no("99213", "150.00", carc="197"), charge="150.00", paid="0", status="4", **own)], "20260601", **CIGNA)
    else:
        w.remit([answer(900, no("99213", "150.00"), charge="150.00", paid="0", **own)], "20260601", **CIGNA)
    w.run(today=TODAY)
    row = w.one(f"category='denial' AND patient_control_number='{pcn(900)}'")
    assert row["shortfall_cents"] == 13950, (row["shortfall_cents"], row["ev"])


@pytest.mark.parametrize("group", ["CO", "PR"])
def test_a_copay_the_payer_left_on_a_visit_is_no_part_of_the_refused_claim(w, group):
    """A claim refused whole as the payer counts it (status 4): the visit's own line was priced and left to the patient as the copay, only
    the biopsy was refused, under the contract or in the patient's name. The claim is worth the biopsy."""
    w.remit(many(100, 25, "99213", "150.00", "90.00", dos="20260110") + many(130, 25, "11102", "200.00", "120.00", dos="20260110"), "20260301", **CIGNA)
    seen = sv("99213", "150.00", "0", "90.00", "1", "CAS*CO*45*60.00~CAS*PR*3*90.00~", "20260512")
    refused = sv("11102", "200.00", "0", "0", "1", f"CAS*{group}*197*200.00~", "20260512")
    w.remit([answer(900, seen, refused, charge="350.00", paid="0", status="4")], "20260601", **CIGNA)
    w.run(today=TODAY)
    row = w.one("signal='CLAIM_DENIED_UNPAID'")
    assert row["shortfall_cents"] == 12000 and row["ev"]["codes"] == ["11102"], (row["shortfall_cents"], row["ev"])


def _said(w, f) -> tuple[str, str, str]:
    """What the drawer says of an item, its letter to the payer, and its steps."""
    from remitwatch import appeals, story
    return (str(story.item_verdict(w.store.conn, f["finding_id"], today=TODAY)),
            str(appeals.build_packet({"finding": dict(f, evidence=f["ev"]), "remit": {}, "claim": {}, "lines": []})),
            " ".join(story.next_step(w.store.conn, f["finding_id"], today=TODAY)["steps"]))


def test_a_line_paid_a_default_share_of_the_charge_is_short_of_the_plans_fee(w):
    """The plan's fee for the shave is $160.00. One claim's was paid 35 percent of the charge, $80.00, which is half of the fee by chance:
    no second procedure's half (nothing else was done that day), but the share a payer uses when it finds no fee."""
    w.remit(many(100, 25, "11310", "228.57", "160.00", dos="20260110"), "20260301", **CIGNA)
    w.remit([visit(890, "11310", "228.57", "160.00", dos="20260420")], "20260501", **CIGNA)
    w.remit([visit(900, "11310", "228.57", "80.00", dos="20260512")], "20260601", **CIGNA)
    w.run(today=TODAY)
    row = w.one(f"patient_control_number='{pcn(900)}'")
    assert row["shortfall_cents"] == 8000, row["shortfall_cents"]
    got = row["ev"].get("default_share")
    assert got == {"percent": 35, "fee": 16000, "paid_on": "2026-05-01", "n": 26}, row["ev"]
    assert "35% of the charge" in row["title"] and "second procedure" not in (row["title"] + str(row["ev"])), (row["title"], row["ev"])
    said, letter, steps = _said(w, row)
    assert "paid it on 26 other claims" in steps and "multiple-procedure" not in steps, steps
    assert "35% of the charge" in said and "the last on May 1, 2026" in said and "about half" not in said, said
    assert "35% of the billed charge" in letter and "2026-05-01" in letter and "No multiple-procedure" not in letter, letter


@pytest.mark.parametrize("off_by", [1.0, 1.015], ids=["to the cent", "another year's schedule"])
@pytest.mark.parametrize("site", [True, False], ids=["billed from a surgery center", "billed from the office"])
def test_a_flap_paid_half_of_the_facility_price_beside_mohs_is_paid_right_only_at_a_facility(w, site, off_by):
    """The payer's office price for the flap is $900.00 and nothing shows its price at a facility. Beside the Mohs surgery the flap is the
    day's second procedure: at a surgery center half of the facility price is what it is owed, whatever the remittance says of the place;
    in the office half of the office price is."""
    from tests.test_plan_price import _site
    fac, off = medicare_amount("2026", "KY", "14040", facility=True), medicare_amount("2026", "KY", "14040")
    paid = f"{round(90000 * fac / off / 2 * off_by) / 100:.2f}"
    w.remit(many(100, 25, "14040", "2000.00", "900.00", dos="20260110") + many(130, 25, "17311", "1500.00", "1000.00", dos="20260110"), "20260301", **CIGNA)
    w.remit([answer(900, ok("17311", "1500.00", "1000.00"), sv("14040", "2000.00", paid, paid, "1", f"CAS*CO*45*{2000 - float(paid):.2f}~", "20260512"),
                    charge="3500.00", paid=f"{1000 + float(paid):.2f}")], "20260601", **CIGNA)
    if site:
        _site(w, [900])
    w.run(today=TODAY)
    rows = w.rows(f"patient_control_number='{pcn(900)}'")
    if site:
        assert rows == [], [(r["signal"], r["shortfall_cents"], r["title"]) for r in rows]
    else:
        assert [r["shortfall_cents"] for r in rows] == [45000 - round(float(paid) * 100)], [(r["signal"], r["shortfall_cents"], r["title"]) for r in rows]
        assert "50% of the facility price in the office" in rows[0]["title"] and "place of service" in rows[0]["ev"]["note"], (rows[0]["title"], rows[0]["ev"])
        said, letter, steps = _said(w, rows[0])
        assert "send a corrected claim with 11" in steps and "surgery-center day" not in steps, steps
        assert "50% of its price for a hospital or surgery center" in said and "place of service 11" in letter, (said, letter)
