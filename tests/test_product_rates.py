"""Each line's fees read in its insurer product's rate base (the insurer map, units 3, 3b and 4).

Rate base: a line whose contract class (835 REF*CE) names its line of business is priced as that line of business,
whatever its claim filing indicator says: a Medicare Advantage POS plan filed as POS, a Medicare plan filed as a
commercial PPO or as Medicaid, a Medicaid plan filed as PPO. Its rates, its routine amounts, its split days and the
payer's rate table are read in that base. A Medicare Advantage plan filed as a commercial one is that plan for its windows, routes
and filters as well since 1 Jan 2027 (store.own_plans; tests/test_a_plan_filed_as_another_kind.py); every other plan keeps there
the payer group its name and filing indicator give.
Clinician type: Medicare's payments decide; a clinician they do not type is typed by the same vote on Medicare Advantage
lines, then by the 837's rendering taxonomy; a group's NPI is never typed.
Splits: an employer group (one plan across the payers of its family when its number is long enough), a product type and
a named product are read apart where their own fees differ. An HMO or EPO product too new to judge is sized by its base's
fee; it is never called short only where detect.TOO_NEW_HELD is on, which is off until the owner answers (held, its short
lines would leave Work now where its rate base is its payer group).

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
from tests.test_plan_rates import DR, _sent_837, by_pcn, claim, many, pcn, types, visit  # noqa: E402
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
    (main held it to the other group's fee). One paid $20.00 under the plan's fee is short against the plan's fee. A Medicare Advantage
    plan filed as a commercial one is filed under that plan, its window too; any other keeps its payer group's. The payer's rate table
    counts the plan's lines in the plan's base."""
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
    under = (base, bkind) if (gkind, bkind) == ("commercial", "medicare_advantage") else (grp, gkind)
    assert (item["payer_group"], item["payer_kind"]) == under
    assert item["ev"]["basis"].startswith(f"{base} usual 2026 rate for 99214 ("), item["ev"]["basis"]
    mine = codes.window_end("2026-06-01", codes.appeal_rule(*under, cls))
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
    each claim's window is that group's."""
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


def test_a_routine_amount_paid_before_a_corrected_plans_rate_rose_names_the_rise(tmp_path, kind):
    """Every claim of the plan is filed as Medicaid under its Medicare contract class: the usual $117.60 from 1 May, six
    visits of April at $100.00. The routine amount's reasons are read on the base's own lines, so the review says the
    plan's rate was raised since."""
    w = World(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1))
    w.remit(many(100, 25, "99214", "223.65", "117.60", cfi="MC", cls="TESTSTATE MEDICARE PLAN", dos="20260501")
            + many(200, 6, "99214", "223.65", "100.00", cfi="MC", cls="TESTSTATE MEDICARE PLAN"), "20260601", payer="ANTHEM",
            payer_id="ANTTEST")
    w.run(today="2026-06-15")
    item = w.one("signal='SECOND_RATE'")
    assert "raised since" in item["ev"]["note"], item["ev"]["note"]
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


def test_a_split_day_reads_the_837s_procedure_answered_under_the_plans_other_filing_indicator(tmp_path, kind):
    """The surgery center's claims of the day are answered as POS under the plan's Medicare Advantage contract class, with
    the patient's name spelled another way, so only the 837s tie them to the day; their answers are the plan's own. A Mohs
    halved beside a 14301 allowed $943.80 was rightly the second procedure: no item. One halved beside a 14040 allowed
    $491.64 in full is owed $292.56 less $245.82, $46.74 (main took both answers for another payer's and listed each
    half whole)."""
    w = World(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1))
    hum = dict(payer="HUMANA", payer_id="HUMTEST")
    w.remit(many(100, 25, "17311", "900.00", "585.12", cfi="16") + many(200, 6, "14040", "1500.00", "491.64", cfi="16", pos="24")
            + many(220, 6, "14301", "2500.00", "943.80", cfi="16", pos="24"), "20260301", **hum)

    def other_name(c: str) -> str:
        return c.replace("NM1*QC*1*PATIENT*", "NM1*QC*1*PATIENTE*")
    pos_plan = dict(cfi="13", cls="TEST MEDICARE ADVANTAGE POS", pos="24")
    w.remit([visit(810, "17311", "900.00", "292.56", cfi="16", pat=810, dos="20260302"),
             other_name(visit(811, "14301", "2500.00", "943.80", pat=810, dos="20260302", **pos_plan)),
             visit(812, "17311", "900.00", "292.56", cfi="16", pat=812, dos="20260303"),
             other_name(visit(813, "14040", "1500.00", "491.64", pat=812, dos="20260303", **pos_plan))], "20260410", **hum)
    _sent_837(w, [(811, 810, "20260302", "14301", "24"), (813, 812, "20260303", "14040", "24")])
    w.run(today="2026-06-15")
    assert items(w) == {pcn(812): ("UNDERPAID_VS_OWN_RATE", 58512, 4674)}, items(w)
    w.store.close()


def test_a_split_day_takes_the_837s_procedure_its_plan_answered_under_another_payer_group(tmp_path, kind):
    """The days of the test above, with the surgery center's answers under the patient's whole name and another member
    number: one person to the 837's answers, but no day of procedures without the 837 (_day_person). Those answers are
    the plan's own, filed as POS, so their payer group is Humana's commercial one: the day joins them by the plan's
    company and line of business, not by the payer group. Without that, each Mohs read as the day's only procedure, and
    the one rightly halved beside the 14301 was listed short by its half."""
    w = World(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1))
    hum = dict(payer="HUMANA", payer_id="HUMTEST")
    w.remit(many(100, 25, "17311", "900.00", "585.12", cfi="16") + many(200, 6, "14040", "1500.00", "491.64", cfi="16", pos="24")
            + many(220, 6, "14301", "2500.00", "943.80", cfi="16", pos="24"), "20260301", **hum)

    def other_number(c: str, pat: int) -> str:
        return c.replace(f"****MI*M{pat:08d}~", f"****MI*M{pat + 7000:08d}~")
    pos_plan = dict(cfi="13", cls="TEST MEDICARE ADVANTAGE POS", pos="24")
    w.remit([visit(810, "17311", "900.00", "292.56", cfi="16", pat=810, dos="20260302"),
             other_number(visit(811, "14301", "2500.00", "943.80", pat=810, dos="20260302", **pos_plan), 810),
             visit(812, "17311", "900.00", "292.56", cfi="16", pat=812, dos="20260303"),
             other_number(visit(813, "14040", "1500.00", "491.64", pat=812, dos="20260303", **pos_plan), 812)], "20260410", **hum)
    _sent_837(w, [(811, 810, "20260302", "14301", "24"), (813, 812, "20260303", "14040", "24")])
    w.run(today="2026-06-15")
    assert items(w) == {pcn(812): ("UNDERPAID_VS_OWN_RATE", 58512, 4674)}, items(w)
    w.store.close()


def test_the_lines_derived_values_are_pinned():
    """A line holds its insurer product (an index into the run's product list) and its rate base (pooled): two slots, the
    serverless budget's few megabytes. A new derived value is a decision, not a drift."""
    assert detect.LINE_DERIVED == ("modifiers_list", "year", "payer_group", "payer_kind", "pricing_mod", "pos", "pos_class", "plan",
                                   "month", "provider_tier", "surg_rank", "surg_count", "clean", "office_837", "iprod",
                                   "rate_base")
    assert detect.DETECT_RULES == "2.29"


def test_each_line_carries_its_product_and_rate_base(tmp_path, kind):
    """The product is computed once per distinct payer name, filing indicator, contract class, group number and payer id;
    a line no contract class corrects keeps its payer group as its rate base."""
    w = World(tmp_path, kind)
    w.remit([visit(1, "99214", "223.65", "117.60", cfi="13", cls="TEST MEDICARE ADVANTAGE POS"),
             visit(2, "99214", "223.65", "117.60", cfi="13", cls="TEST MEDICARE ADVANTAGE POS"),
             visit(3, "99214", "223.65", "140.00", cfi="12")], "20260415", payer="HUMANA", payer_id="HUMTEST")
    det = w.run(today="2026-06-15")
    got = {l.patient_control_number: (l.rate_base, det.products[l.iprod].lob, det.products[l.iprod].filed_as) for l in det.lines}
    assert got == {pcn(1): ("Humana Medicare Advantage", "medicare_advantage", None),             # (store.own_plans gave it its own indicator)
                   pcn(2): ("Humana Medicare Advantage", "medicare_advantage", None),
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
    top. A PA and a physician with neither kind of line are typed by the taxonomy their 837s state (READ_VERSION 6's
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


# =============================================================================================== unit 4: splits g, t and c
# Anthem-like network fees: a biopsy $112.74, a visit $76.15, a destruction $73.45; 20 clean lines of each make them firm
NET = (("11102", "150.00", "112.74"), ("99213", "156.66", "76.15"), ("17000", "90.00", "73.45"))


def network(start: int, **kw) -> list[str]:
    out = []
    for j, (code, charge, fee) in enumerate(NET):
        out += many(start + 100 * j, 20, code, charge, fee, **kw)
    return out


def at_share(start: int, per_code: tuple[int, int, int], share: float, **kw) -> list[str]:
    """Clean lines paid `share` of the network fee, `per_code` of them on each of the three codes."""
    out, k = [], 0
    for (code, charge, fee), n in zip(NET, per_code):
        out += many(start + k, n, code, charge, f"{float(fee) * share:.2f}", **kw)
        k += n
    return out


def splits(det) -> dict:
    return {k: (s.dim, s.rate_group.partition("#plan:")[0]) for k, s in det.splits.items()}


def test_an_hmo_type_is_read_apart_where_each_of_its_products_is_too_small_alone(tmp_path, kind):
    """Two named HMO products of 6 clean lines each pay 30 percent less on three codes: neither has the 10 lines a named
    product needs, together they have 12. The HMO type is read apart from the PPO base and its lines are not short (main
    listed each of them). A PPO line paid 70 percent is short."""
    w = World(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1))
    w.remit(network(100) + at_share(500, (2, 2, 2), 0.7, cls="TEST HMO ONE") + at_share(520, (2, 2, 2), 0.7, cls="TEST HMO TWO")
            + [visit(900, "11102", "150.00", "78.92")], "20260601", payer="ANTHEM", payer_id="ANTTEST")
    det = w.run(today="2026-06-15")
    assert splits(det) == {("t", "Anthem / BCBS", "HMO"): ("t", "Anthem / BCBS")}, splits(det)
    assert items(w) == {pcn(900): ("UNDERPAID_VS_OWN_RATE", 11274, 3382)}, items(w)
    w.store.close()


@pytest.mark.parametrize("sbr", [False, True])
def test_an_employer_plan_paid_through_two_payers_of_one_family_is_read_apart_once(tmp_path, kind, sbr):
    """UMR and Wausau-like administrators of one family pay the network fees; one employer plan (group G0000001) pays 80
    percent of them through both, 8 clean lines through UMR and 6 through Wausau: too few in either alone, one schedule of
    its own together. It is read apart once, in UMR's base (it holds most of the plan's lines), and holds both payers'
    lines: none is short. A Wausau claim of the same plan under a new group number, paid exactly the plan's fee, is not
    called short either. With `sbr`, the Wausau claims' remittances carry no group number and their 837s (READ_VERSION
    5's sbr_group_number) do: one sent to another payer does not count."""
    w = World(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1))
    w.remit(network(100) + at_share(500, (3, 3, 2), 0.8, group="G0000001"), "20260601", payer="UMR", payer_id="UMRTEST")
    plan = at_share(600, (2, 2, 2), 0.8, group=None if sbr else "G0000001")
    w.remit(network(1000) + plan + [visit(900, "11102", "150.00", "90.19", group="G0000002")], "20260601", payer="WAUSAU",
            payer_id="WAUTEST")
    if sbr:
        c = w.store.conn
        c.executescript(DDL_837)
        if "sbr_group_number" not in {r[1] for r in c.execute("PRAGMA table_info(claims_837)")}:
            c.execute("ALTER TABLE claims_837 ADD COLUMN sbr_group_number TEXT")
        rows = [(f"s837-{600 + k}", pcn(600 + k), "WAUSAU BENEFITS", "G0000001") for k in range(6)]
        rows += [("s837-x", pcn(600), "ANTHEM", "G9999999")]       # the same claim id sent to another payer: not this plan's
        c.executemany("INSERT INTO claims_837 (claim_837_key, patient_control_number, payer_name, sbr_group_number, frequency_code, "
                      "bht_created, service_date) VALUES (?, ?, ?, ?, '1', '20260402', '2026-04-01')", rows)
        c.commit()
    det = w.run(today="2026-06-15")
    got = splits(det)
    assert len(got) == 1 and list(got.values()) == [("g", "UMR")] and list(got)[0][:3] == ("g", "UnitedHealth", "commercial"), got
    rg = next(iter(det.splits.values())).rate_group
    held = {det._rate_group(l) for l in det.lines if l.patient_control_number in {pcn(500 + k) for k in range(8)} | {pcn(600 + k) for k in range(6)}}
    assert held == {rg}, held
    assert items(w) == {}, items(w)
    w.store.close()


def test_a_named_product_is_read_on_the_lines_no_employer_plan_read_apart_holds(tmp_path, kind):
    """An employer plan's twelve lines, all under one named product, pay 80 percent: the plan is read apart. The product's
    two other lines are too few to read the product apart on: the plan's lines belong to the plan only."""
    w = World(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1))
    w.remit(network(100) + at_share(500, (4, 4, 4), 0.8, group="G0000001", cls="TEST PPO HRA")
            + at_share(600, (2, 0, 0), 0.8, cls="TEST PPO HRA"), "20260601", payer="ANTHEM", payer_id="ANTTEST")
    det = w.run(today="2026-06-15")
    assert [k[0] for k in det.splits] == ["g"], splits(det)
    w.store.close()


def test_a_group_number_of_four_characters_is_not_one_plan_across_payers(tmp_path, kind):
    """The same plan under a 4-character group number: too short to be one employer's across two payers (a short number
    repeats between payers), and too few lines in either payer alone. Nothing is read apart. Wausau's six lines are short
    against its network fees. UMR runs employers' own plans, so its eight are held to that employer's payments (24 Dec 2026,
    remitwatch/plan_price.py): 80 percent is its price, or nobody knows it, and they are counted, not listed."""
    w = World(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1))
    w.remit(network(100) + at_share(500, (3, 3, 2), 0.8, group="G001"), "20260601", payer="UMR", payer_id="UMRTEST")
    w.remit(network(1000) + at_share(600, (2, 2, 2), 0.8, group="G001"), "20260601", payer="WAUSAU", payer_id="WAUTEST")
    det = w.run(today="2026-06-15")
    assert splits(det) == {}
    assert sorted(items(w)) == [pcn(i) for i in range(600, 606)], items(w)
    assert det.ema_counts.get("short_at_plan_price", 0) + det.ema_counts.get("short_no_plan_price", 0) == 8, dict(det.ema_counts)
    w.store.close()


def test_the_bases_commonest_type_is_never_read_apart(tmp_path, kind):
    """The PPO lines (the base's commonest type) pay 30 percent more than the base's lines that state no type: the rest of
    the base never stands for anything but its commonest type, so PPO is not read apart."""
    w = World(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1))
    w.remit(network(100) + at_share(500, (10, 10, 10), 1 / 1.3, cfi="CI"), "20260601", payer="ANTHEM", payer_id="ANTTEST")
    det = w.run(today="2026-06-15")
    assert splits(det) == {}, splits(det)
    w.store.close()


def test_a_type_that_pays_alike_is_not_read_apart(tmp_path, kind):
    """Twelve HMO lines paid the network fees: nothing of their own."""
    w = World(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1))
    w.remit(network(100) + at_share(500, (4, 4, 4), 1.0, cls="TEST HMO ONE"), "20260601", payer="ANTHEM", payer_id="ANTTEST")
    det = w.run(today="2026-06-15")
    assert splits(det) == {} and items(w) == {}, (splits(det), items(w))
    w.store.close()


@pytest.mark.parametrize("held", [False, True])
@pytest.mark.parametrize("alike, listed", [(3, False), (9, True)])
def test_an_hmo_product_too_new_to_judge_is_sized_by_its_base_and_never_called_short(tmp_path, kind, alike, listed, held,
                                                                                     monkeypatch):
    """An HMO product with 4 clean lines in a PPO base (3 at the network fee and one at 70 percent): too few to tell whether
    it pays fees of its own. Held (detect.TOO_NEW_HELD, the owner's question), the short line is not listed; it is sized at
    the base's fee. With 10 (9 at the fee), the product shows it pays the base's fees: the short line is listed. A short
    POS line is listed either way. Not held (the default until the owner answers), the short HMO line is listed as before,
    sized at the base's fee: no item changes where the rate base is the payer group."""
    if held:
        monkeypatch.setattr(detect, "TOO_NEW_HELD", True)
    listed = listed or not held
    w = World(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1))
    claims = network(100) + many(500, alike, "11102", "150.00", "112.74", cls="TEST HMO ONE")
    claims += [visit(900, "11102", "150.00", "78.92", cls="TEST HMO ONE"), visit(901, "11102", "150.00", "78.92", cfi="13")]
    w.remit(claims, "20260601", payer="ANTHEM", payer_id="ANTTEST")
    det = w.run(today="2026-06-15")
    assert splits(det) == {}
    want = {pcn(900): ("UNDERPAID_VS_OWN_RATE", 11274, 3382)} if listed else {}
    want[pcn(901)] = ("UNDERPAID_VS_OWN_RATE", 11274, 3382)          # a POS line: only an HMO or EPO product is too new
    assert items(w) == want, items(w)
    l = next(x for x in det.lines if x.patient_control_number == pcn(900))
    rate, basis, r = det.usual_rate(l, "11102")
    assert rate == 11274 and bool(r.get("plan_unknown")) is not listed, (rate, basis, r)
    assert ("HMO product has too few lines" in basis) is not listed, basis
    w.store.close()


def test_a_fee_below_a_payer_groups_rate_keeps_the_groups_kind_when_its_lines_are_read_in_another_base(tmp_path, kind):
    """Every claim of the payer group is the company's Medicaid plan filed as POS: its fees are read in the plan's
    base, so the run knows no kind for the payer group itself. The fee item is keyed by the payer group and says its kind,
    as the lines do (it said none)."""
    w = World(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1))
    plan = dict(cfi="13", cls="TEST CAPITATED MEDICAID")
    w.remit(many(100, 6, "99213", "156.66", "76.15", **plan) + many(200, 8, "99213", "60.00", "60.00", **plan), "20260601",
            payer="HUMANA", payer_id="HUMTEST")
    det = w.run(today="2026-06-15")
    hum = {l.rate_base for l in det.lines if l.payer_group == "Humana"}
    assert hum == {"Humana Medicaid"} and "Humana" not in det.kinds, (hum, det.kinds)
    item = w.one("signal='CHARGE_BELOW_RATE'")
    assert (item["payer_group"], item["payer_kind"], item["shortfall_cents"]) == ("Humana", "commercial", 8 * 1615), item
    w.store.close()


def test_a_procedure_only_the_837_shows_is_priced_in_the_days_own_plan(tmp_path, kind):
    """A day's procedure only an 837 shows (_billed_lines) is priced as the day's own claim is: in the schedule read apart
    that holds the claim's plan (the HMO type, which pays 30 percent less), and in its rate base (a Medicaid
    plan's claim filed as POS). Without them the procedure was priced at the payer group's fees."""
    w = World(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1))
    w.remit(network(100) + at_share(500, (2, 2, 2), 0.7, cls="TEST HMO ONE") + at_share(520, (2, 2, 2), 0.7, cls="TEST HMO TWO")
            + [visit(900, "11102", "150.00", "112.74", cfi="13", cls="TEST CAPITATED MEDICAID")], "20260601", payer="ANTHEM",
            payer_id="ANTTEST")
    det = w.run(today="2026-06-15")
    hmo = next(x for x in det.lines if x.patient_control_number == pcn(500))
    ma = next(x for x in det.lines if x.patient_control_number == pcn(900))
    for l in (hmo, ma):
        made = det._billed_lines(l, [(pcn(990), "11102", "", "11", 1, [])], [])
        assert len(made) == 1, made
        assert (det._rate_group(made[0]), det._base(made[0])) == (det._rate_group(l), det._base(l)), (l.patient_control_number, made[0])
    assert det._rate_group(hmo) != det._base(hmo) and det._base(ma) != ma.payer_group, (det._rate_group(hmo), det._base(ma))
    w.store.close()


def test_the_splits_and_items_do_not_depend_on_the_order_the_files_are_read_in(tmp_path, kind):
    """The HMO type and the employer plan of the tests above, fed in two orders: the same splits and the same items (a
    line's key is made from its file's hash, so the items are compared by claim, signal and amounts)."""
    def build(sub: str, order: int) -> tuple:
        os.makedirs(tmp_path / sub, exist_ok=True)
        w = World(tmp_path / sub, kind)
        types(w, (DOC, "127.80", DR, 1))
        feeds = [(network(100) + at_share(500, (2, 2, 2), 0.7, cls="TEST HMO ONE") + at_share(520, (2, 2, 2), 0.7, cls="TEST HMO TWO")
                  + [visit(900, "11102", "150.00", "78.92")], dict(payer="ANTHEM", payer_id="ANTTEST")),
                 (network(1100) + at_share(1500, (3, 3, 2), 0.8, group="G0000001"), dict(payer="UMR", payer_id="UMRTEST")),
                 (network(2100) + at_share(2600, (2, 2, 2), 0.8, group="G0000001"), dict(payer="WAUSAU", payer_id="WAUTEST"))]
        for claims, who in (feeds if order == 0 else feeds[::-1]):
            w.remit(claims if order == 0 else claims[::-1], "20260601", **who)
        det = w.run(today="2026-06-15")
        got = (sorted((k, tuple(s)) for k, s in det.splits.items()),
               sorted((r["patient_control_number"] or "", r["signal"], r["expected_cents"], r["shortfall_cents"]) for r in w.rows()))
        w.store.close()
        return got
    first, second = build("a", 0), build("b", 1)
    assert first == second
    assert len(first[0]) == 2 and first[1]


def claims_of(r: dict) -> tuple:
    """The claims an item covers: its own, or a routine-rate review's listed claims."""
    return tuple(sorted(({r["patient_control_number"]} | {c[0] for c in r["ev"].get("claims") or []}) - {None}))


@pytest.mark.parametrize("apart", [False, True])
def test_a_split_never_changes_an_items_id_where_the_split_equals_the_base(tmp_path, kind, monkeypatch, apart):
    """An employer group (G0000003), an HMO product and a named PPO product each have the lines to be read apart, and pay the
    network fees: none is read apart, and every item (its id, title and dollars) is the one a run with no split dimensions
    at all makes. Among the items: the HMO product's routine lower amount on 99213 (a review whose id carries the rate
    group it was read in) and a short line of each product and of the base. With `apart`, an employer plan (G0000001)
    paying 80 percent is read apart: the items of every line read in its base are still the same."""
    from remitwatch import insurer_key as ik
    plan = {pcn(800 + k) for k in range(12)}

    def build(sub: str, dims: bool) -> tuple:
        os.makedirs(tmp_path / sub, exist_ok=True)
        w = World(tmp_path / sub, kind)
        types(w, (DOC, "127.80", DR, 1))
        claims = (network(100)
                  + at_share(500, (4, 4, 4), 1.0, cls="TEST HMO ONE") + many(520, 6, "99213", "156.66", "45.69", cls="TEST HMO ONE")
                  + at_share(600, (4, 4, 4), 1.0, cls="TEST PPO HRA") + [visit(630, "17000", "90.00", "51.42", cls="TEST PPO HRA")]
                  + at_share(700, (4, 4, 4), 1.0, group="G0000003") + [visit(730, "11102", "150.00", "78.92", group="G0000003")]
                  + [visit(900, "99213", "156.66", "53.31")])
        if apart:
            claims += at_share(800, (4, 4, 4), 0.8, group="G0000001")
        w.remit(claims, "20260601", payer="ANTHEM", payer_id="ANTTEST")
        with monkeypatch.context() as m:
            if not dims:
                m.setattr(ik, "split_keys", lambda p: ())
            det = w.run(today="2026-06-15")
        got = {r["finding_id"]: (r["signal"], r["title"], r["expected_cents"], r["shortfall_cents"], claims_of(r)) for r in w.rows()}
        w.store.close()
        return splits(det), got

    (on_splits, on), (off_splits, off) = build("on", True), build("off", False)
    if apart:
        off = {k: v for k, v in off.items() if not plan & set(v[-1])}     # the plan's lines are paid its own fees
    assert on == off, (sorted(on.values()), sorted(off.values()))
    assert off_splits == {} and list(on_splits.values()) == ([("g", "Anthem / BCBS")] if apart else []), on_splits
    review = [v for v in on.values() if v[0] == "SECOND_RATE"]
    assert len(review) == 1 and set(review[0][-1]) == {pcn(520 + k) for k in range(6)}, review
    short = {v[-1] for v in on.values() if v[0] == "UNDERPAID_VS_OWN_RATE"}
    assert {(pcn(630),), (pcn(730),), (pcn(900),)} <= short, short


@pytest.mark.parametrize("spellings", [("TEST PPO HRA",), ("test ppo-hra",), ("Test  PPO/HRA",),
                                       ("test ppo-hra", "TEST PPO HRA"), ("TEST PPO HRA", "test ppo-hra")])
def test_a_plan_read_apart_by_its_contract_class_keeps_the_label_the_release_before_gave_it(tmp_path, kind, spellings):
    """A product read apart by its contract class (38 clean lines paid 80 percent of the network fees) has a routine lower
    amount on 99213 (6 lines at $42.64): one review, whose id carries the label of the schedule it was read in. The
    insurer map reads a contract class in one form (upper case, each run of spaces and punctuation one space), so two
    spellings of a class are one product; with a second spelling, 4 more lines carry it. The schedule keeps the label
    fix7c made from the class as the remittances spell it (the spelling most of its lines carry), so the review keeps the
    id the release before gave it. With a new label, the upgrade listed the review again under a new id, beside the old
    one the self-check keeps on the list, and Work now counted its dollars twice."""
    from remitwatch import insurer_key as ik
    w = World(tmp_path, kind)
    types(w, (DOC, "127.80", DR, 1))
    main = spellings[0]
    claims = network(100) + at_share(600, (4, 30, 4), 0.8, cls=main) + many(660, 6, "99213", "156.66", "42.64", cls=main)
    if len(spellings) > 1:
        claims += at_share(700, (2, 1, 1), 0.8, cls=spellings[1])
    w.remit(claims, "20260601", payer="ANTHEM", payer_id="ANTTEST")
    det = w.run(today="2026-06-15")
    label = ik.split_label("c", main)                  # fix7c's: the label of the class as the remittances spell it
    before = ik.rate_group("Anthem / BCBS", label)
    assert [(k[0], s.rate_group) for k, s in det.splits.items()] == [("c", before)], splits(det)
    assert {det._rate_group(l) for l in det.lines if (l.plan or "") in spellings} == {before}
    review = [r for r in w.rows() if r["signal"] == "SECOND_RATE"]
    assert len(review) == 1, [(r["signal"], r["title"]) for r in w.rows()]
    kp = review[0]["ev"]["key_parts"]
    assert kp[4] == f"full plan {label}" and review[0]["finding_id"] == detect._fid("SECOND_RATE", *kp), kp
    assert claims_of(review[0]) == tuple(sorted(pcn(660 + k) for k in range(6))), claims_of(review[0])
    w.store.close()
