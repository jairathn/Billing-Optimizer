"""Each line's fees read in its insurer product's rate base (the insurer map, units 3, 3b and 4).

Rate base: a line whose contract class (835 REF*CE) names its line of business is priced as that line of business,
whatever its claim filing indicator says: a Medicare Advantage POS plan filed as POS, a Medicare plan filed as a
commercial PPO or as Medicaid, a Medicaid plan filed as PPO. Its rates, its routine amounts, its split days and the
payer's rate table are read in that base; its windows, routes and filters keep the payer group its name and filing
indicator give (the owner has not said whether windows follow the contract class: the insurer map's question 5).
Clinician type: Medicare's payments decide; a clinician they do not type is typed by the same vote on Medicare Advantage
lines, then by the 837's rendering taxonomy; a group's NPI is never typed.
Splits: an employer group (one plan across the payers of its family when its number is long enough), a product type and
a named product are read apart where their own fees differ; an HMO or EPO product too new to judge is sized by its base's
fee and never called short.

Everything here is invented: payer and plan names, group numbers, member numbers, NPIs, claim ids, traces and amounts.
Each test runs on both kinds of store: the server's file and the serverless image held in memory."""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import codes  # noqa: E402
from remitwatch import detect  # noqa: E402
from remitwatch.x12_837 import DDL as DDL_837  # noqa: E402
from tests.test_plan_rates import DR, by_pcn, claim, many, pcn, types, visit  # noqa: E402
from tests.test_sizes_and_rates import DOC, World, sv  # noqa: E402

DOC2 = "1555555554"         # another invented physician
PA = "1777777771"           # an invented physician assistant, new: no Medicare lines
PA2 = "1777777772"          # another, whose type only the 837 states
GROUP = "1888888881"        # an invented group NPI (the payer names the practice, no person)
PR, PR2, GR = "1*ASSISTANT*NEW", "1*ASSISTANT*TWO", "2*TEST SKIN GROUP*"


@pytest.fixture(params=["file", "compact"])
def kind(request):
    return request.param


def items(w: World, where: str = "category='underpayment'") -> dict:
    return {k: (r["signal"], r["expected_cents"], r["shortfall_cents"]) for k, r in by_pcn(w, where).items()}


# =============================================================================================== unit 3: the rate base
# (payer, payer id, the base's own filing indicator, the indicator the plan was filed with, its contract class,
#  the base's fee, the fee of the group its name and filing indicator give)
CORRECTED = {
    "medicare advantage POS filed as POS": ("HUMANA", "HUMTEST", "16", "13", "TEST MEDICARE ADVANTAGE POS", "117.60", "140.00"),
    "medicare plan filed as PPO": ("AETNA", "AETTEST", "16", "12", "PPO - TEST MEDICARE PLAN", "117.60", "140.00"),
    "medicare plan filed as Medicaid": ("ANTHEM", "ANTTEST", "16", "MC", "TESTSTATE MEDICARE PLAN", "117.60", "135.00"),
    "medicaid plan filed as PPO": ("HUMANA", "HUMTEST", "MC", "12", "TEST CAPITATED MEDICAID", "90.00", "140.00"),
}


@pytest.mark.parametrize("case", sorted(CORRECTED))
def test_a_plan_whose_contract_class_names_its_line_of_business_is_priced_in_that_base(tmp_path, kind, case):
    """The payer's own lines of the plan's kind pay 99214 its fee; its lines filed with the other indicator and no
    contract class pay another. A claim of the plan filed with the other indicator and paid the plan's fee is not short
    (main held it to the other group's fee). One paid $20.00 under the plan's fee is short against the plan's fee, and
    its window is the one its payer group's rule gives, as on main (question 5). The payer's rate table counts the plan's
    lines in the plan's base."""
    payer, pid, own_cfi, filed, cls, fee, other = CORRECTED[case]
    w = World(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1))
    w.remit(many(100, 25, "99214", "223.65", fee, cfi=own_cfi) + many(200, 25, "99214", "223.65", other, cfi=filed)
            + [visit(900, "99214", "223.65", fee, cfi=filed, cls=cls)]
            + [visit(901, "99214", "223.65", f"{float(fee) - 20:.2f}", cfi=filed, cls=cls)], "20260601", payer=payer, payer_id=pid)
    w.run(today="2026-06-15")
    assert items(w) == {pcn(901): ("UNDERPAID_VS_OWN_RATE", int(round(float(fee) * 100)), 2000)}, items(w)
    item = w.one(f"patient_control_number='{pcn(901)}'")
    grp, gkind = codes.payer_group_kind(payer, filed)
    base, bkind = codes.payer_group_kind(payer, own_cfi)
    assert (item["payer_group"], item["payer_kind"]) == (grp, gkind)
    mine = codes.window_end("2026-06-01", codes.appeal_rule(grp, gkind, cls))
    assert item["appeal_deadline"] == mine, (item["appeal_deadline"], mine)
    rates = {(r["payer_group"], r["payer_kind"]): r["n"] for r in w.store.query(
        "SELECT payer_group, payer_kind, n FROM payer_rates WHERE code='99214' AND tier='physician'")}
    assert rates[(base, bkind)] == 27 and rates[(grp, gkind)] == 25, rates
    w.store.close()


def test_the_windows_of_a_corrected_plan_are_its_payer_groups_where_the_bases_differ():
    """The case above has teeth: for a Medicare plan filed as Medicaid and a Medicaid plan filed as PPO, the plan's base
    and its payer group give different windows, so a window read from the base would move the item's deadline."""
    for case in ("medicare plan filed as Medicaid", "medicaid plan filed as PPO"):
        payer, _pid, own_cfi, filed, cls, _fee, _other = CORRECTED[case]
        grp, gkind = codes.payer_group_kind(payer, filed)
        base, bkind = codes.payer_group_kind(payer, own_cfi)
        assert codes.window_end("2026-06-01", codes.appeal_rule(grp, gkind, cls)) != \
            codes.window_end("2026-06-01", codes.appeal_rule(base, bkind, cls)), case


def test_a_plan_with_no_rate_of_its_own_is_sized_as_its_line_of_business(tmp_path, kind):
    """A Medicare plan filed as PPO, denied, with no rate of its own for the code: sized at Medicare's fee, as a Medicare
    Advantage plan is (main sized it at the typical commercial amount, $150.00)."""
    w = World(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1))
    w.remit(many(100, 20, "99214", "223.65", "150.00"), "20260601", payer="ANTHEM", payer_id="ANTTEST")
    w.remit([claim(900, sv("99214", "223.65", "0.00", None, "1", "CAS*CO*16*223.65~"), "223.65", "0.00", cfi="12",
                   cls="PPO - TEST MEDICARE PLAN")], "20260601", payer="AETNA", payer_id="AETTEST")
    w.run(today="2026-06-15")
    item = w.one(f"patient_control_number='{pcn(900)}'")
    assert item["expected_cents"] == 12780, (item["signal"], item["expected_cents"], item["ev"].get("basis"))
    w.store.close()


def test_a_routine_amount_of_a_corrected_plan_is_one_review_in_its_base_with_its_payer_groups_windows(tmp_path, kind):
    """Anthem Medicare Advantage-like: six claims of a Medicare plan filed as Medicaid, each paid $100.00 against the plan's
    usual $117.60: one routine-rate review in the plan's base (main read them as a Medicaid group's own $100.00 rate and
    listed nothing). The item's payer group and kind are the ones the claims' payer name and filing indicator give, and
    each claim's window is that group's (question 5)."""
    w = World(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1))
    w.remit(many(100, 25, "99214", "223.65", "117.60", cfi="16")
            + many(200, 6, "99214", "223.65", "100.00", cfi="MC", cls="TESTSTATE MEDICARE PLAN"), "20260601", payer="ANTHEM",
            payer_id="ANTTEST")
    w.run(today="2026-06-15")
    item = w.one("signal='SECOND_RATE'")
    assert item["ev"]["lines"] == 6 and item["shortfall_cents"] == 6 * 1760
    assert (item["payer_group"], item["payer_kind"]) == ("Anthem / BCBS Medicaid", "medicaid")
    mine = codes.window_end("2026-06-01", codes.appeal_rule("Anthem / BCBS Medicaid", "medicaid", "TESTSTATE MEDICARE PLAN"))
    assert item["appeal_deadline"] == mine, (item["appeal_deadline"], mine)
    assert not w.rows("signal='UNDERPAID_VS_OWN_RATE'")
    w.store.close()


def test_a_split_day_across_the_plans_two_filing_indicators_is_ranked_as_one_day(tmp_path, kind):
    """Humana Medicare Advantage-like: a Mohs on a claim filed 16 is halved; the patient's repair that day was filed as POS
    under the plan's Medicare Advantage contract class and paid in full. One family and line of business: the day is
    ranked as one. The Mohs is the higher-valued: owed its half less the $114.48 a correct ranking takes back, $178.08
    (main listed the whole half, $292.56, as the repair sat in another payer group)."""
    w = World(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1))
    hum = dict(payer="HUMANA", payer_id="HUMTEST")
    w.remit(many(100, 25, "17311", "900.00", "585.12", cfi="16") + many(220, 6, "13132", "900.00", "228.96", cfi="16", pos="24"),
            "20260301", **hum)
    w.remit([visit(800, "17311", "900.00", "292.56", cfi="16", pat=800, dos="20260302"),
             visit(801, "13132", "1800.00", "228.96", cfi="13", pat=800, dos="20260302", pos="24", cls="TEST MEDICARE ADVANTAGE POS")],
            "20260410", **hum)
    w.run(today="2026-06-15")
    assert items(w) == {pcn(800): ("UNDERPAID_VS_OWN_RATE", 58512, 17808)}, items(w)
    f = w.one(f"patient_control_number='{pcn(800)}'")
    assert f["ev"]["highest_valued"] is True
    assert {d["code"]: d["claim"] for d in f["ev"]["same_day"]}["13132"] == pcn(801)
    w.store.close()


def test_the_lines_derived_values_are_pinned():
    """A line holds its insurer product (an index into the run's product list) and its rate base (pooled): two slots, the
    serverless budget's few megabytes. A new derived value is a decision, not a drift."""
    assert detect.LINE_DERIVED == ("modifiers_list", "year", "payer_group", "payer_kind", "pricing_mod", "pos", "pos_class", "plan",
                                   "month", "provider_tier", "surg_rank", "surg_count", "clean", "office_837", "iprod",
                                   "rate_base")
    assert detect.DETECT_RULES == "2.13"


def test_each_line_carries_its_product_and_rate_base(tmp_path, kind):
    """The product is computed once per distinct payer name, filing indicator, contract class, group number and payer id;
    a line no contract class corrects keeps its payer group as its rate base."""
    w = World(tmp_path, kind)
    w.remit([visit(1, "99214", "223.65", "117.60", cfi="13", cls="TEST MEDICARE ADVANTAGE POS"),
             visit(2, "99214", "223.65", "117.60", cfi="13", cls="TEST MEDICARE ADVANTAGE POS"),
             visit(3, "99214", "223.65", "140.00", cfi="12")], "20260415", payer="HUMANA", payer_id="HUMTEST")
    det = w.run(today="2026-06-15")
    got = {l.patient_control_number: (l.rate_base, det.products[l.iprod].lob, det.products[l.iprod].filed_as) for l in det.lines}
    assert got == {pcn(1): ("Humana Medicare Advantage", "medicare_advantage", "POS"),
                   pcn(2): ("Humana Medicare Advantage", "medicare_advantage", "POS"),
                   pcn(3): ("Humana", "commercial", None)}, got
    assert len(det.products) == 2
    w.store.close()


# =============================================================================================== unit 3b: the clinician's type
def _ma_world(w: World) -> None:
    """Humana Medicare Advantage-like: the physician (typed by Medicare's payments) is paid 99214 $117.60; a new PA with no
    Medicare lines is paid 12 visits at $99.96, 85 percent of it."""
    types(w, (DOC, "127.80", DR, 1))
    w.remit(many(100, 25, "99214", "223.65", "117.60", cfi="16") + many(300, 12, "99214", "223.65", "99.96", cfi="16", npi=PA, prov=PR),
            "20260601", payer="HUMANA", payer_id="HUMTEST")


def tiers(w: World) -> dict:
    return {r["npi"]: (r["tier"], r["source"]) for r in w.store.query("SELECT npi, tier, source FROM provider_tiers")}


def test_a_new_pa_with_no_medicare_lines_is_typed_by_its_medicare_advantage_payments(tmp_path, kind):
    """The same vote as Medicare's, on the plan's own amounts: the PA's usual 99214 is 85 percent of the top clinician's in
    the plan, so it is a PA. Its visits at that amount are the plan's PA rate: neither an underpayment nor a routine-rate
    review (main held them to the physician fee)."""
    w = World(tmp_path, kind)
    _ma_world(w)
    w.run(today="2026-06-15")
    assert tiers(w)[PA] == ("nonphysician", "medicare_advantage") and tiers(w)[DOC] == ("physician", "medicare")
    got = [(r["signal"], r["patient_control_number"]) for r in w.rows("signal IN ('UNDERPAID_VS_OWN_RATE','SECOND_RATE')")]
    assert got == [], got
    w.store.close()


def test_the_clinicians_type_medicare_first_then_medicare_advantage_then_the_837_never_a_group(tmp_path, kind):
    """A physician with Medicare lines at the full amount keeps Medicare's vote though the plan pays him 85 percent of the
    top. A PA and a physician with neither kind of line are typed by the taxonomy their 837s state (READ_VERSION 5's
    rendering_taxonomy). The group's NPI (no person's name on the remittance) stays unknown whatever its Medicare
    Advantage amounts and its 837 say, and so does a PA the only clinician its plan paid. Two runs on the same store type
    every clinician the same."""
    w = World(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1), (DOC2, "127.80", "1*DOCTOR*TWO", 40))
    w.remit(many(100, 25, "99214", "223.65", "117.60", cfi="16") + many(200, 12, "99214", "223.65", "99.96", cfi="16", npi=DOC2,
                                                                       prov="1*DOCTOR*TWO")
            + many(300, 12, "99214", "223.65", "99.96", cfi="16", npi=GROUP, prov=GR), "20260601", payer="HUMANA", payer_id="HUMTEST")
    # a PA the only clinician a plan paid: nobody to be measured against, no vote
    w.remit(many(600, 12, "99214", "223.65", "99.96", cfi="16", npi="1777777773", prov="1*ASSISTANT*THREE"), "20260601",
            payer="AETNA", payer_id="AETTEST")
    w.remit(many(400, 6, "99214", "223.65", "140.00", npi=PA2, prov=PR2) + many(500, 6, "99214", "223.65", "140.00", npi="1555555556",
                                                                          prov="1*DOCTOR*THREE"), "20260601")
    c = w.store.conn
    c.executescript(DDL_837)
    if "rendering_taxonomy" not in {r[1] for r in c.execute("PRAGMA table_info(claims_837)")}:
        c.execute("ALTER TABLE claims_837 ADD COLUMN rendering_taxonomy TEXT")
    for k, (npi, tax) in enumerate([(PA2, "363A00000X"), (PA2, "363A00000X"), ("1555555556", "207N00000X"), (GROUP, "363L00000X"),
                                    (DOC2, "363A00000X")]):
        c.execute("INSERT INTO claims_837 (claim_837_key, patient_control_number, rendering_npi, rendering_taxonomy, frequency_code, "
                  "bht_created, service_date) VALUES (?, ?, ?, ?, '1', '20260402', '2026-04-01')", (f"t837-{k}", pcn(400 + k), npi, tax))
    c.commit()
    w.run(today="2026-06-15")
    first = tiers(w)
    assert first == {DOC: ("physician", "medicare"), DOC2: ("physician", "medicare"), PA2: ("nonphysician", "837"),
                     "1555555556": ("physician", "837")}, first
    assert [r["tier"] for r in w.store.query("SELECT tier FROM providers WHERE npi=?", (GROUP,))] == ["unknown"]
    w.run(today="2026-06-15")
    assert tiers(w) == first
    w.store.close()

