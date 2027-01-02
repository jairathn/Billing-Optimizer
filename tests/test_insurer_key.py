"""The insurer product key (remitwatch/insurer_key.py): the insurer family, line of business, product type, named product
and employer group a remittance line belongs to, and the rate base its fees are read in.

The key is pure: the same fields give the same key in any order and in any Python process, so both hosts give a line the
same key. Each line-of-business rule is checked in its order; the rate base is checked against codes.payer_group_kind for
every payer-name rule and every claim filing indicator (no contract class: the rates detection reads today stay as they
are); a coded contract class and a group number never reach any text, only their labels do.

Everything here is invented: payer names that reach the name rules (or none), contract classes, group numbers, payer ids,
patient keys and salts."""
from __future__ import annotations

import hashlib
import hmac
import importlib
import importlib.util
import json
import os
import random
import re
import shutil
import subprocess
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from remitwatch import codes, detect  # noqa: E402
from remitwatch import insurer_key as ik  # noqa: E402
from remitwatch.ratebook import PLAN  # noqa: E402

SALT, SALT2 = b"\x01" * 32, b"\x02" * 32
CODED, GROUP = "M00012345", "G0000001"          # an invented member-level contract class and group number

# invented payer names, one or more for every group the name rules give, an unknown payer and none at all
NAMES = ["KY MEDICARE", "MEDICARE OF INDIANA", "RAILROAD MEDICARE", "MEDICARE PART B", "WELLCARE MEDICAID", "ANTHEM MEDICAID",
         "KY MEDICAID", "IN MEDICAID", "TESTSTATE MEDICAID", "HUMANA CARE PLAN", "HUMANA", "AARP MEDICARE ADVANTAGE",
         "AARP MEDICARE SUPPLEMENT", "UNITED HEALTHCARE OF ALL STATES", "WAUSAU", "UMR", "VETERANS AFFAIRS", "OPTUM", "SUREST",
         "ANTHEM MEDICARE ADVANTAGE", "ANTHEM", "AETNA MEDICARE", "AMERICAN CONTINENTAL", "AETNA", "CIGNA MEDICARE", "CIGNA",
         "AMBETTER HEALTH", "WELLCARE", "TRICARE", "UMWA", "ACME SUPPLEMENT INSURANCE", "ACME BENEFIT ADMINISTRATORS",
         "ACME HEALTH PLAN", "", None]
CFIS = sorted(PLAN) + [None, "", "hm", " 16"]


def p(name, cfi=None, cc=None, group=None, pid=None, **kw) -> ik.InsurerProduct:
    return ik.product_of(name, cfi, cc, group, pid, **kw)


# ------------------------------------------------------------------------------------------------ line of business
@pytest.mark.parametrize("cfi,filed", [("12", "PPO"), ("13", "POS"), ("HM", "HMO"), ("15", "Indemnity"), ("MC", "Medicaid")])
def test_a_medicare_word_in_the_contract_class_is_medicare_advantage_whatever_clp06_says(cfi, filed):
    x = p("HUMANA", cfi, "TEST MEDICARE ADVANTAGE POS")
    assert (x.family, x.lob, x.ptype) == ("Humana", "medicare_advantage", "POS")
    assert (x.rate_base, x.rate_kind, x.filed_as) == ("Humana Medicare Advantage", "medicare_advantage", filed)
    y = p("ANTHEM", cfi, "TESTSTATE MEDICARE PLAN")
    assert (y.lob, y.rate_base, y.filed_as) == ("medicare_advantage", "Anthem / BCBS Medicare Advantage", filed)


@pytest.mark.parametrize("cfi", ["ZZ", "OF", "17", "WC", None, "", "hm"])
def test_a_filing_indicator_that_states_no_line_of_business_is_not_filed_as_anything(cfi):
    x = p("HUMANA", cfi, "TEST MEDICARE ADVANTAGE POS")
    assert (x.lob, x.rate_base, x.filed_as) == ("medicare_advantage", "Humana Medicare Advantage", None)
    assert p("ACME HEALTH PLAN", cfi, "TEST CAPITATED MEDICAID").filed_as is None


def test_each_medicare_word_and_ma_only_as_a_whole_word():
    for cc in ("TEST MCARE ESSENTIAL", "TEST ADVANTAGE GOLD", "TEST MA PPO", "TEST PPO - MA", "TEST MEDICAREPLUS"):
        assert p("AETNA", "12", cc).lob == "medicare_advantage", cc
    for cc in ("TESTMA PPO", "TEST MAPLE PPO", "MAX TEST PPO"):
        assert p("AETNA", "12", cc).lob == "commercial", cc
    # a contract class that names neither leaves the line of business to CLP06 and the name
    assert p("AETNA", "16", "TEST PPO HRA").lob == "medicare_advantage"


def test_a_supplement_word_comes_before_a_medicare_word():
    x = p("HUMANA", "16", "TEST MEDICARE SUPPLEMENT")
    assert (x.lob, x.rate_base, x.rate_kind, x.filed_as) == ("supplement", "Humana Medicare Supplement", "supplement",
                                                             "Medicare Advantage")
    # the same product under the name the Medicare Advantage plan uses joins the same rate base
    y = p("HUMANA CARE PLAN", "15", "TEST MEDICARE SUPPLEMENT")
    assert (y.lob, y.rate_base, y.filed_as) == ("supplement", "Humana Medicare Supplement", "Indemnity")
    for cc in ("TEST MEDSUPP PLAN", "TESTMEDIGAP"):
        assert p("HUMANA", "16", cc).lob == "supplement", cc
    # a group that is already a supplement group keeps its name
    z = p("ACME SUPPLEMENT INSURANCE", "16", "TEST MEDICARE SUPPLEMENT")
    assert (z.lob, z.rate_base, z.rate_kind, z.filed_as) == ("supplement", "Medicare Supplement carriers", "supplement",
                                                             "Medicare Advantage")
    # a supplement carrier's supplement filed as indemnity is filed as what its name already says: no "filed as"
    assert p("ACME SUPPLEMENT INSURANCE", "15", "TEST MEDICARE SUPPLEMENT").filed_as is None


def test_a_medicaid_word_comes_before_clp06_12_and_before_a_medicare_word():
    x = p("HUMANA", "12", "TEST CAPITATED MEDICAID")
    assert (x.lob, x.rate_base, x.rate_kind, x.filed_as) == ("medicaid_mco", "Humana Medicaid", "medicaid", "PPO")
    assert p("HUMANA", "12", "TEST MEDICARE MEDICAID DUAL").lob == "medicaid_mco"       # rule 5 is read before rule 6
    # a state's own program is Medicaid fee for service
    y = p("KY MEDICAID", "MC", "TEST CAPITATED MEDICAID")
    assert (y.family, y.lob, y.rate_base, y.filed_as) == ("Medicaid KY", "medicaid_ffs", "Medicaid KY", None)
    # a plan named for Medicaid that is a Medicare Advantage plan, by its contract class, joins the family's base
    z = p("WELLCARE", "16", "TEST CAPITATED MEDICAID")
    assert (z.lob, z.rate_base) == ("medicaid_mco", "WellCare / Ambetter (Centene) Medicaid")


def test_the_federal_employee_program_is_its_own_line_of_business_in_the_commercial_rate_base():
    x = p("ANTHEM", "12", "FEDERAL EMPLOYEE PROGRAM")
    assert (x.lob, x.ptype, x.rate_base, x.rate_kind, x.filed_as) == ("fep", "PPO", "Anthem / BCBS", "commercial", None)
    y = p("ANTHEM", "16", "FEDERAL EMPLOYEE PROGRAM")
    assert (y.lob, y.rate_base, y.rate_kind, y.filed_as) == ("fep", "Anthem / BCBS", "commercial", "Medicare Advantage")
    assert p("ANTHEM", "12", "ITS HOST FEDERAL EMPLOYEE PROGRAM").lob == "fep"      # read before the BlueCard words


def test_bluecard_only_in_the_anthem_family():
    for cc in ("ITS HOST TEST PPO", "TEST BLUE CARD PPO", "GA TEST PPO", "GA-TEST PPO"):
        x = p("ANTHEM", "12", cc)
        assert (x.lob, x.rate_base, x.filed_as) == ("bluecard", "Anthem / BCBS", None), cc
    for cc in ("KY TEST PPO", "IN TEST PPO", "TEST PPO GA"):
        assert p("ANTHEM", "12", cc).lob == "commercial", cc
    assert p("ANTHEM", "MC", "ITS HOST TEST PPO").rate_base == "Anthem / BCBS"
    for name in ("AETNA", "UNITED HEALTHCARE OF ALL STATES", "ACME HEALTH PLAN"):
        assert p(name, "12", "ITS HOST TEST PPO").lob != "bluecard", name


def test_a_medicare_word_comes_before_the_bluecard_words():
    """Rule 6 before rule 7: another Blue plan's Medicare Advantage member is read in the Medicare Advantage base, and a
    plan that says MA is Medicare Advantage even where MA could be Massachusetts' code (the module says why)."""
    for cc in ("ITS HOST TEST MEDICARE PPO", "MA TEST PPO", "TEST BLUECARD ADVANTAGE"):
        x = p("ANTHEM", "MC", cc)
        assert (x.lob, x.rate_base, x.filed_as) == ("medicare_advantage", "Anthem / BCBS Medicare Advantage", "Medicaid"), cc
    assert p("ANTHEM", "12", "MT TEST PPO").lob == "bluecard"        # another state's code is BlueCard


def test_a_va_payer_id_comes_before_everything():
    x = p("KY MEDICARE", "MB", "TEST MEDICARE SUPPLEMENT", GROUP, "VACCN")
    assert (x.family, x.lob) == ("VA", "va")
    # the rate base stays the name's and CLP06's (today's): the contract class did not decide the line of business
    assert (x.rate_base, x.rate_kind) == codes.payer_group_kind("KY MEDICARE", "MB")
    y = p("OPTUM", "CI", None, None, " twvaccn ")
    assert (y.family, y.lob, y.rate_base) == ("VA", "va", "Optum (UHC)")
    assert p("VETERANS AFFAIRS").family == "VA"           # the VA by its name is the same family


def test_ambetter_is_commercial_whatever_clp06_or_the_plan_says():
    for cfi, cc in (("16", "TEST MEDICARE ADVANTAGE PPO"), ("MC", "TEST CAPITATED MEDICAID"), ("MC", None)):
        x = p("AMBETTER HEALTH", cfi, cc)
        assert (x.family, x.lob, x.rate_base, x.rate_kind, x.filed_as) == ("Centene", "commercial", "Ambetter (Centene)",
                                                                           "commercial", None), (cfi, cc)


def test_a_medicare_carriers_mb_stays_medicare_and_a_supplement_carriers_mb_stays_supplement():
    x = p("KY MEDICARE", "MB")
    assert (x.family, x.lob, x.ptype, x.rate_base) == ("Medicare", "medicare", "Part B", "Medicare KY (CGS J15)")
    assert p("MEDICARE OF INDIANA", "MB", "TEST MEDICARE ADVANTAGE PPO").lob == "medicare"     # rule 3 before any word
    y = p("ACME SUPPLEMENT INSURANCE", "MB")
    assert (y.lob, y.rate_base, y.rate_kind) == ("supplement", "Medicare Supplement carriers", "supplement")
    # a supplement carrier's Medicare plan with no supplement word stays a supplement (rule 6 skips supplement carriers)
    z = p("ACME SUPPLEMENT INSURANCE", "15", "TEST MEDICARE SELECT")
    assert (z.lob, z.rate_base, z.filed_as) == ("supplement", "Medicare Supplement carriers", None)
    assert p("TRICARE", "CH", "TEST MEDICARE WRAP").lob == "tricare"
    # CLP06 MA or MB never makes another payer Medicare: the name's kind stands (the rate base stays today's)
    h = p("HUMANA", "MB")
    assert (h.lob, h.rate_base) == ("commercial", "Humana")


def test_the_va_and_a_states_own_medicaid_never_sell_a_medicare_advantage_plan():
    """As for supplement and TRICARE carriers: a Medicare word in the contract class of the VA or of a state's own Medicaid
    program (a crossover from Medicare) does not make the line Medicare Advantage."""
    assert p("KY MEDICAID", "MC", "TEST MEDICARE CROSSOVER").lob == "medicaid_ffs"
    assert p("IN MEDICAID", None, "TEST MEDICARE CROSSOVER").lob == "medicaid_ffs"
    assert p("VETERANS AFFAIRS", "VA", "TEST MEDICARE").lob == "va"
    # a Medicaid managed care plan of a payer that also sells Medicare Advantage is read by its contract class
    assert p("ANTHEM MEDICAID", "MC", "TESTSTATE MEDICARE PLAN").rate_base == "Anthem / BCBS Medicare Advantage"


@pytest.mark.parametrize("name,cfi,lob", [
    ("HUMANA", "16", "medicare_advantage"), ("HUMANA", "MC", "medicaid_mco"), ("KY MEDICAID", "MC", "medicaid_ffs"),
    ("HUMANA", "CH", "tricare"), ("HUMANA", "TV", "tricare"), ("HUMANA", "VA", "va"), ("HUMANA", "12", "commercial"),
    ("HUMANA CARE PLAN", "15", "commercial"), ("HUMANA CARE PLAN", "16", "medicare_advantage"), ("HUMANA CARE PLAN", None, "medicare_advantage"),
    ("ACME HEALTH PLAN", "12", "other"), ("TRICARE", None, "tricare"),
    ("VETERANS AFFAIRS", None, "va"), ("TESTSTATE MEDICAID", None, "medicaid_mco"), ("AARP MEDICARE SUPPLEMENT", "15", "supplement"),
    ("IN MEDICAID", None, "medicaid_ffs"), (None, None, "other")])
def test_with_no_contract_class_clp06_then_the_names_kind_decide(name, cfi, lob):
    x = p(name, cfi)
    assert x.lob == lob
    assert x.filed_as is None and x.named is None and x.named_kind is None and x.cc_label is None


# ------------------------------------------------------------------------------------------------ the rate base
def test_with_no_contract_class_the_rate_base_is_todays_group_for_every_name_and_clp06():
    """Detection reads today's rates by codes.payer_group_kind: a line whose contract class says nothing keeps that group and
    kind, for every name rule and every filing indicator (malformed ones too)."""
    reached = {codes.normalize_payer(n)[0] for n in NAMES}
    assert reached == {g for _pat, g, _k in codes.PAYER_RULES} | {"Acme Health Plan", "Unknown"}     # every name rule
    for name in NAMES:
        for cfi in CFIS:
            want = codes.payer_group_kind(name, cfi)
            for cc in (None, "", "TEST PPO HRA", CODED):
                x = p(name, cfi, cc)
                assert (x.rate_base, x.rate_kind) == want, (name, cfi, cc)


@pytest.mark.parametrize("name,cfi,cc,base,kind", [
    ("HUMANA", "13", "TEST MEDICARE ADVANTAGE POS", "Humana Medicare Advantage", "medicare_advantage"),
    ("AETNA", "12", "TEST PPO - MEDICARE", "Aetna Medicare Advantage", "medicare_advantage"),
    ("ANTHEM", "MC", "TESTSTATE MEDICARE PLAN", "Anthem / BCBS Medicare Advantage", "medicare_advantage"),
    ("ANTHEM", "15", "TESTSTATE MEDICARE PLAN", "Anthem / BCBS Medicare Advantage", "medicare_advantage"),
    ("ANTHEM MEDICAID", "MC", "TESTSTATE MEDICARE PLAN", "Anthem / BCBS Medicare Advantage", "medicare_advantage"),
    ("ACME HEALTH PLAN", "12", "TEST MEDICARE ADVANTAGE PPO", "Acme Health Plan Medicare Advantage", "medicare_advantage"),
    ("ACME HEALTH PLAN", "MB", "TEST MEDICARE ADVANTAGE PPO", "Acme Health Plan Medicare Advantage", "medicare_advantage"),
    ("HUMANA", "12", "TEST CAPITATED MEDICAID", "Humana Medicaid", "medicaid"),
    ("HUMANA CARE PLAN", "16", "TEST CAPITATED MEDICAID", "Humana Medicaid", "medicaid"),
    ("CIGNA MEDICARE", "MC", "TEST CAPITATED MEDICAID", "Cigna Medicaid", "medicaid"),
    ("HUMANA", "16", "TEST MEDICARE SUPPLEMENT", "Humana Medicare Supplement", "supplement"),
    ("HUMANA CARE PLAN", "15", "TEST MEDICARE SUPPLEMENT", "Humana Medicare Supplement", "supplement"),
    ("CIGNA MEDICARE", "16", "TEST MEDICARE SUPPLEMENT", "Cigna Medicare Supplement", "supplement"),
    ("ANTHEM", "16", "FEDERAL EMPLOYEE PROGRAM", "Anthem / BCBS", "commercial"),
    ("ANTHEM", "MC", "ITS HOST TEST PPO", "Anthem / BCBS", "commercial"),
    # corrected to the kind the name and CLP06 already give: no change
    ("HUMANA", "16", "TEST MEDICARE ADVANTAGE PPO", "Humana Medicare Advantage", "medicare_advantage"),
    ("ANTHEM", "12", "FEDERAL EMPLOYEE PROGRAM", "Anthem / BCBS", "commercial"),
])
def test_the_rate_base_for_every_corrected_kind(name, cfi, cc, base, kind):
    x = p(name, cfi, cc)
    assert (x.rate_base, x.rate_kind) == (base, kind)


def test_one_plan_reaches_one_rate_base_under_each_of_its_payers_names():
    """Where the contract class confirms the kind CLP06 gives, the plan joins its family's base for that kind, where its
    lines under the payer's other name are. Today's group names the Medicare Advantage payer name filed MC by its family's
    Medicaid base as well (the people review's F8: 'Humana Medicaid', no longer a group for two kinds); with no contract
    class, today's group."""
    a = p("HUMANA CARE PLAN", "MC", "TEST CAPITATED MEDICAID")
    b = p("HUMANA", "MC", "TEST CAPITATED MEDICAID")
    assert (a.rate_base, a.rate_kind) == (b.rate_base, b.rate_kind) == ("Humana Medicaid", "medicaid")
    assert codes.payer_group_kind("HUMANA CARE PLAN", "MC")[0] == "Humana Medicaid"     # today's name (F8)
    assert p("HUMANA CARE PLAN", "MC").rate_base == "Humana Medicaid"                  # no plan named
    assert a.filed_as is None and ik.product_key(a) == ik.product_key(b)
    c = p("ANTHEM MEDICAID", "16", "TESTSTATE MEDICARE PLAN")
    assert (c.rate_base, c.rate_kind, c.filed_as) == ("Anthem / BCBS Medicare Advantage", "medicare_advantage", None)
    assert codes.payer_group_kind("ANTHEM MEDICAID", "16")[0] == "Anthem / BCBS Medicaid Medicare Advantage"


# ------------------------------------------------------------------------------------------------ families
def test_umr_and_wausau_are_one_family_and_two_supplement_carriers_are_two():
    assert {p(n, "12").family for n in ("UMR", "WAUSAU", "UNITED HEALTHCARE OF ALL STATES", "OPTUM", "SUREST")} == {"UnitedHealth"}
    a, b = p("ACME SUPPLEMENT INSURANCE", "15"), p("ZENITH  MEDIGAP COMPANY", "15")
    assert (a.family, b.family) == ("Acme Supplement Insurance", "Zenith Medigap Company")
    assert a.rate_base == b.rate_base == "Medicare Supplement carriers"            # the rate base stays today's group
    c, d = p("ACME BENEFIT ADMINISTRATORS", "12"), p("ZENITH BENEFIT ADMINISTRATOR", "12")
    assert c.family != d.family and c.rate_base == d.rate_base == "Self-funded plan TPAs"
    assert p("AARP MEDICARE SUPPLEMENT", "15").family == "UnitedHealth"
    assert {p(n).family for n in ("ANTHEM", "ANTHEM MEDICAID", "ANTHEM MEDICARE ADVANTAGE")} == {"Anthem"}
    assert {p(n).family for n in ("KY MEDICARE", "MEDICARE OF INDIANA", "RAILROAD MEDICARE", "MEDICARE PART B")} == {"Medicare"}
    assert (p("KY MEDICAID").family, p("IN MEDICAID").family, p("TESTSTATE MEDICAID").family) == (
        "Medicaid KY", "Medicaid IN", "Medicaid (other)")
    assert (p("ACME HEALTH PLAN").family, p(None).family, p("").family) == ("Acme Health Plan", "Unknown", "Unknown")


def test_every_group_the_name_rules_give_has_a_family_decided():
    """A name rule added to codes.py without a family here fails this test: each group is mapped, is a group of many payers
    (each payer its own family), or is listed as its own family."""
    groups = {g for _pat, g, _k in codes.PAYER_RULES}
    assert groups - set(ik.FAMILY_OF) - set(ik.MANY_PAYER_GROUPS) == {"Medicaid (other)"}
    assert set(ik.FAMILY_OF) <= groups
    assert set(ik.MANY_PAYER_GROUPS) == set(detect.MANY_PAYER_GROUPS)
    assert ik.STATE_MEDICAID <= groups


# ------------------------------------------------------------------------------------------------ type, named product, group
def test_the_product_type_words_before_clp06_then_clp06_then_none():
    assert p("ANTHEM", "12", "TEST HMO PLAN").ptype == "HMO"                    # the words over CLP06 12
    assert p("ANTHEM", "12", "TEST HMO POS").ptype == "HMO"                     # the first of PPO, HMO, POS, EPO, indemnity
    assert p("ANTHEM", "HM", "TEST POS PPO").ptype == "PPO"
    assert p("ANTHEM", "12", "TEST INDEMNITY PLAN").ptype == "indemnity"
    assert p("ANTHEM", "13", "TESTPPO PLAN").ptype == "POS"                     # a word only when whole
    want = {"12": "PPO", "13": "POS", "14": "EPO", "15": "indemnity", "HM": "HMO", "MB": "Part B", "MA": "Part A"}
    for cfi in CFIS:
        assert p("ACME HEALTH PLAN", cfi).ptype == want.get(cfi), cfi
    assert p("HUMANA", "16", "TEST GOLD PLAN").ptype is None


def test_named_against_coded():
    for cc, patients in ((CODED, None), (CODED, 500), ("TEST PPO 1234", 50), ("TEST PPO " * 10, 50), ("ZEBRA GOLD", 9),
                         ("ZEBRA GOLD", None), ("ZEBRA GOLD", 0)):
        x = p("UMWA", "15", cc, patients=patients)
        assert (x.named, x.named_kind) == (None, "coded"), (cc, patients)
        assert x.cc_label == ik.split_label("c", ik.normalize_cc(cc))
    for cc, patients in (("TEST PPO HRA", None), ("TEST PPO 123", None), ("ZEBRA GOLD", 10), ("ZEBRA GOLD", 11),
                         ("TEST RETIREE", 0), ("TEST FEDERAL EMPLOYEE", None), ("TEST BLUE CARD", None)):
        x = p("ANTHEM", "12", cc, patients=patients)
        assert (x.named, x.named_kind) == (ik.normalize_cc(cc), "name"), (cc, patients)
    for cc in (None, "", "   ", "---", "_/_"):
        x = p("ANTHEM", "12", cc)
        assert (x.named, x.named_kind, x.cc_label, x.lob) == (None, None, None, "commercial"), cc


def test_the_contract_class_is_normalized_before_any_rule():
    assert ik.normalize_cc("  test ppo -  hra ") == "TEST PPO HRA"
    assert ik.normalize_cc("TEST__PPO//HRA") == "TEST PPO HRA"
    assert ik.normalize_cc("ｔｅｓｔ　ＰＰＯ") == "TEST PPO"     # full-width letters
    assert ik.normalize_cc("TEST PPO​HRA") == "TEST PPO HRA"
    assert ik.normalize_cc("Ünïcode ppo") == "ÜNÏCODE PPO"
    assert ik.normalize_cc(None) is None and ik.normalize_cc(" -- ") is None
    one = {p("ANTHEM", "12", cc) for cc in ("TEST PPO HRA", "test ppo - hra", "TEST  PPO/HRA", "ｔest ppo hra")}
    assert len(one) == 1


@pytest.mark.parametrize("seen, runs", [
    ([(f"{k}4444-26", (k,)) for k in range(10, 15)], True),                                 # five numbers, each on a payment day of its own
    ([(f"{k}4444-26", (k,)) for k in range(10, 14)], False),                                # four: too few to tell
    ([(f"{k}4444-26", (10 + k % 4,)) for k in range(10, 30)], False),                       # twenty on four payment days: too few days
    ([(f"{k}4444-26", (10 + k % 5,)) for k in range(10, 30)], True),                        # on five
    ([(f"{k}4444-26", (k,)) for k in range(10, 19)] + [("994444-26", (11, 12))], True),     # nine of ten came once: a claim paid again
    ([(f"{k}4444-26", (k,)) for k in range(10, 18)] + [("984444", (11, 12)), ("994444", (11, 12))], False),         # eight of ten
    ([(f"{k}4444-26", (k, k + 1)) for k in range(10, 30)], False),                          # plans' own numbers: seen again
    ([(f"OAK {w} PPO", (k,)) for k, w in enumerate("ABCDEFGHIJ")], False),                  # words, not numbers
    ([(f"OAK {k} PPO", (k,)) for k in range(100, 110)], False),                             # a plan's name can hold a short number
    ([(None, (k,)) for k in range(10, 30)], False),                                         # no class at all
    ([], False)])
def test_whose_contract_class_is_the_number_of_a_payment(seen, runs):
    """A payer's numbers are those of its payments, not of its plans, where nine of ten came on one payment day only, on at least five days in
    all. One payer's say nothing of another's."""
    rows = [("OAK FUND", cc, f"2026-01-{day:02d}") for cc, days in seen for day in days]
    others = [("ASH FUND", f"{k}4444", f"2026-01-{day:02d}") for k in range(10, 16) for day in (k, k + 1)]
    assert ik.payment_numbers(rows + others) == ({"OAK FUND"} if runs else set())
    assert ik.payment_numbers(reversed(others + rows + rows)) == ({"OAK FUND"} if runs else set())


def test_the_employer_group_the_835s_before_sbr03_and_none_for_medicare_or_a_states_medicaid():
    x = p("ANTHEM", "12", None, GROUP, sbr03="G0000002")
    assert x.employer_label == ik.split_label("g", GROUP)
    assert p("ANTHEM", "12", None, "  ", sbr03=" G0000002 ").employer_label == ik.split_label("g", "G0000002")
    assert p("ANTHEM", "12", None, None).employer_label is None
    for name, cfi in (("KY MEDICARE", "MB"), ("RAILROAD MEDICARE", "MB"), ("KY MEDICAID", "MC"), ("IN MEDICAID", "MC")):
        assert p(name, cfi, None, GROUP, sbr03=GROUP).employer_label is None, name
    assert p("HUMANA", "MC", None, GROUP).employer_label == ik.split_label("g", GROUP)        # a managed care plan keeps it
    assert p("UMR", "12", None, "G0001").employer_pooled is True                               # 5 characters or more
    assert p("UMR", "12", None, "G001").employer_pooled is False
    assert p("UMR", "12", None, None).employer_pooled is False


def test_split_labels_keep_fix7cs_form_and_the_rate_group_its_separator():
    assert ik.split_label("g", GROUP) == "g" + hashlib.sha256(f"g|{GROUP}".encode()).hexdigest()[:8]
    assert ik.split_label("c", "TEST PPO HRA") == "c" + hashlib.sha256(b"c|TEST PPO HRA").hexdigest()[:8]
    assert ik.PLAN_SEP == detect.PLAN_SEP
    assert ik.rate_group("UMR", "g1234abcd") == "UMR#plan:g1234abcd"
    assert ik.rate_group_parts("UMR#plan:g1234abcd") == ("UMR", "g1234abcd")
    assert ik.rate_group_parts("UMR") == ("UMR", None)


# ------------------------------------------------------------------------------------------------ the schedule: splits
def _split(base, dim, prod, salt=None):
    label = {"g": prod.employer_label, "t": ik.split_label("t", prod.ptype), "c": prod.cc_label}[dim]
    return ik.Split(ik.rate_group(base, label), dim, ik.split_display(base, dim, prod, salt))


def test_the_rate_group_reads_the_splits_group_then_type_then_named_product():
    umr = p("UMR", "12", "TEST PPO HRA", GROUP)
    wau = p("WAUSAU", "12", "TEST PPO HRA", GROUP)
    g_umr, g_wau = ik.split_keys(umr)[0], ik.split_keys(wau)[0]
    assert g_umr == g_wau == ("g", "UnitedHealth", "commercial", umr.employer_label)   # one employer plan over two payers
    splits = {g_umr: _split("UMR", "g", umr)}
    assert ik.rate_group_of(umr, splits) == ik.rate_group_of(wau, splits) == f"UMR#plan:{umr.employer_label}"
    short_umr, short_wau = p("UMR", "12", None, "G001"), p("WAUSAU", "12", None, "G001")
    assert ik.split_keys(short_umr)[0] == ("g", "UMR", short_umr.employer_label)          # not pooled across payers
    assert ik.split_keys(short_umr)[0] != ik.split_keys(short_wau)[0]
    assert ik.rate_group_of(short_wau, {ik.split_keys(short_umr)[0]: _split("UMR", "g", short_umr)}) == "UHC Integrated Services (Wausau)"

    hmo = p("ANTHEM", "HM", "TEST HMO PLAN", GROUP)
    keys = ik.split_keys(hmo)
    assert [k[0] for k in keys] == ["g", "t", "c"]
    assert keys[1] == ("t", "Anthem / BCBS", "HMO") and keys[2] == ("c", "Anthem / BCBS", hmo.cc_label)
    sg, st, sc = _split("Anthem / BCBS", "g", hmo), _split("Anthem / BCBS", "t", hmo), _split("Anthem / BCBS", "c", hmo)
    assert ik.rate_group_of(hmo, {keys[0]: sg, keys[1]: st, keys[2]: sc}) == sg.rate_group
    assert ik.rate_group_of(hmo, {keys[1]: st, keys[2]: sc}) == st.rate_group
    assert ik.rate_group_of(hmo, {keys[2]: sc}) == sc.rate_group
    assert ik.rate_group_of(hmo, {}) == ik.rate_group_of(hmo, None) == "Anthem / BCBS"
    assert ik.rate_group_of(p("ANTHEM", "12", "TEST PPO HRA"), {keys[1]: st}) == "Anthem / BCBS"     # a PPO is not the HMO
    assert ik.split_keys(p("ANTHEM", "16")) == ()                                                     # no type, plan or group


def test_the_schedule_names_its_split_and_never_its_internal_label():
    hmo = p("ANTHEM", "HM", "TEST HMO PLAN", GROUP)
    keys = ik.split_keys(hmo)
    splits = {keys[1]: _split("Anthem / BCBS", "t", hmo), keys[2]: _split("Anthem / BCBS", "c", hmo)}
    assert ik.schedule_label("Anthem / BCBS", splits) == "Anthem / BCBS"
    assert ik.schedule_label(splits[keys[1]].rate_group, splits) == "Anthem / BCBS, HMO products"
    assert ik.schedule_label(splits[keys[2]].rate_group, splits) == "Anthem / BCBS, TEST HMO PLAN"
    gone = ik.rate_group("Anthem / BCBS", "g12345678")
    assert ik.schedule_label(gone, splits) == ik.schedule_label(gone) == "Anthem / BCBS, a plan with fees of its own"
    umr = p("UMR", "12", CODED, GROUP)
    assert ik.split_display("UMR", "g", umr, SALT) == f"UnitedHealth commercial, group {ik.label_display(SALT, umr.employer_label)}"
    assert ik.split_display("UMR", "g", umr) == "UnitedHealth commercial, an employer group"
    assert ik.split_display("UMR", "c", umr, SALT) == f"UMR, plan {ik.label_display(SALT, umr.cc_label)}"
    assert ik.split_display("UMR", "c", umr) == "UMR, a coded plan"
    short = p("UMR", "12", None, "G001")
    assert ik.split_display("UMR", "g", short) == "UMR, an employer group"


# ------------------------------------------------------------------------------------------------ what people read
def test_the_labels_people_read():
    x = p("HUMANA", "13", "TEST MEDICARE ADVANTAGE POS")
    assert ik.display_label(x, short=True) == "Humana Medicare Advantage POS, filed as POS"
    assert ik.display_label(x) == "Humana Medicare Advantage POS (TEST MEDICARE ADVANTAGE POS), filed as POS"
    assert ik.display_label(p("ANTHEM", "HM", "TEST HMO PLAN")) == "Anthem commercial HMO (TEST HMO PLAN)"
    assert ik.display_label(p("KY MEDICARE", "MB")) == "Medicare KY (CGS J15) Part B"
    assert ik.display_label(p("RAILROAD MEDICARE", "MB")) == "Railroad Medicare Part B"
    assert ik.display_label(p("KY MEDICAID", "MC")) == "Medicaid KY"
    assert ik.display_label(p("TESTSTATE MEDICAID")) == "Medicaid (other)"
    assert ik.display_label(p("ACME SUPPLEMENT INSURANCE", "MB")) == "Acme Supplement Insurance Part B"
    assert ik.display_label(p("CIGNA MEDICARE", "15")) == "Cigna Medicare supplement indemnity"
    assert ik.display_label(p("ANTHEM", "12", "FEDERAL EMPLOYEE PROGRAM")) == (
        "Anthem Federal Employee Program PPO (FEDERAL EMPLOYEE PROGRAM)")
    assert ik.display_label(p("OPTUM", "CI", None, None, "VACCN")) == "VA"
    assert ik.display_label(p("TRICARE", "CH")) == "TRICARE"
    assert ik.display_label(p(None)) == "Unknown"
    assert ik.display_label(p("ACME HEALTH PLAN", "12")) == "Acme Health Plan PPO"
    coded = p("UMR", "12", CODED, GROUP)
    assert ik.display_label(coded) == "UnitedHealth commercial PPO (a coded plan), an employer group"
    assert ik.display_label(coded, SALT) == (f"UnitedHealth commercial PPO (plan {ik.label_display(SALT, coded.cc_label)}), "
                                             f"group {ik.label_display(SALT, coded.employer_label)}")
    assert ik.display_label(coded, SALT, short=True) == "UnitedHealth commercial PPO"


def test_no_raw_value_in_any_label_or_text_of_a_coded_value_or_a_group():
    for name, cfi in (("UMR", "12"), ("ANTHEM", "HM"), ("ACME HEALTH PLAN", None)):
        x = p(name, cfi, CODED, GROUP, sbr03="G0000002", patients=3)
        texts = [repr(x), json.dumps(x), ik.display_label(x), ik.display_label(x, SALT), ik.display_label(x, SALT2, short=True),
                 ik.product_id(x), repr(ik.product_key(x)), repr(ik.split_keys(x))]
        for dim in ("g", "c") + (("t",) if x.ptype else ()):
            s = _split(x.rate_base, dim, x, SALT)
            texts += [repr(s), ik.schedule_label(s.rate_group, {("k",): s}), ik.split_display(x.rate_base, dim, x)]
        for raw in (CODED, GROUP, "00012345", "0000001", "0000002", "12345"):
            assert not any(raw in t for t in texts), (name, raw)
    # the page's label is keyed by the store's own salt: the same on one store, another on another, never the internal one
    x = p("UMR", "12", CODED, GROUP)
    a, b = ik.label_display(SALT, x.employer_label), ik.label_display(SALT2, x.employer_label)
    assert re.fullmatch(r"#[0-9a-f]{6}", a) and a != b and a == ik.label_display(SALT, x.employer_label)
    assert a[1:] not in x.employer_label and ik.label_display(SALT, x.cc_label) != a
    assert ik.keyed_label(SALT, "g", "x") == "#" + hmac.new(SALT, b"g|x", hashlib.sha256).hexdigest()[:6]
    assert ik.keyed_label(None, "g", "x") is None and ik.keyed_label(b"", "g", "x") is None
    # the internal labels need no salt: the same on both hosts for the same data
    assert x.employer_label == ik.split_label("g", GROUP) and x.cc_label == ik.split_label("c", CODED)


# ------------------------------------------------------------------------------------------------ same key everywhere
INPUTS = [(n, cfi, cc, g, pid) for n in ("HUMANA", "ANTHEM", "UMR", "WAUSAU", "KY MEDICARE", "ACME SUPPLEMENT INSURANCE", None)
          for cfi in ("12", "16", "MC", None)
          for cc in (None, "TEST MEDICARE ADVANTAGE POS", "ITS HOST TEST PPO", CODED, "TEST EPO HMO POS PPO", "TEST SUPPLEMENT MEDICAID")
          for g, pid in ((None, None), (GROUP, "VACCN"))]


def test_the_same_fields_give_the_same_key_in_any_order():
    first = {i: p(*i) for i in INPUTS}
    again = list(INPUTS)
    random.Random(7).shuffle(again)
    assert {i: p(*i) for i in again} == first
    assert all(p(*i) == first[i] for i in reversed(INPUTS))


def test_the_same_fields_give_the_same_key_in_any_python_process():
    """No set or dict order and no salted hash reaches a key: two processes with different hash seeds agree."""
    code = ("import json, sys; sys.path.insert(0, sys.argv[1]); from remitwatch import insurer_key as ik; "
            "print(json.dumps([[list(ik.product_of(*i)), ik.product_id(ik.product_of(*i)), "
            "ik.display_label(ik.product_of(*i))] for i in json.loads(sys.argv[2])]))")
    outs = []
    for seed in ("1", "2", "3"):
        env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
        env["PYTHONHASHSEED"] = seed
        r = subprocess.run([sys.executable, "-B", "-c", code, ROOT, json.dumps(INPUTS)], capture_output=True, text=True, env=env,
                           cwd=ROOT, timeout=60)
        assert r.returncode == 0, r.stderr[-2000:]
        outs.append(json.loads(r.stdout))
    assert outs[0] == outs[1] == outs[2] and len(outs[0]) == len(INPUTS)


def test_one_product_filed_two_ways_is_one_product():
    a, b = p("HUMANA", "13", "TEST MEDICARE ADVANTAGE POS", GROUP), p("HUMANA", "16", "TEST MEDICARE ADVANTAGE POS", GROUP)
    assert a.filed_as == "POS" and b.filed_as is None and a.rate_base == b.rate_base
    assert ik.product_key(a) == ik.product_key(b) and ik.product_id(a) == ik.product_id(b)
    assert re.fullmatch(r"[0-9a-f]{16}", ik.product_id(a))
    assert ik.product_id(p("HUMANA", "16", "TEST MEDICARE ADVANTAGE POS", "G0000002")) != ik.product_id(a)
    assert ik.product_id(p("HUMANA", "16", "TEST MEDICARE ADVANTAGE POS")) != ik.product_id(a)


# ------------------------------------------------------------------------------------------------ other sources
def test_an_ema_only_claim_takes_its_family_and_line_of_business_from_emas_payer_group_and_no_type():
    x = p("Invented EMA Payer", "16", "TEST MEDICARE ADVANTAGE PPO", source="ema",
          group_kind=("Humana Medicare Advantage", "medicare_advantage"))
    assert (x.family, x.lob, x.ptype, x.named_kind, x.cc_label, x.filed_as) == ("Humana", "medicare_advantage", None, None,
                                                                                 None, None)
    assert (x.rate_base, x.rate_kind) == ("Humana Medicare Advantage", "medicare_advantage")
    y = p("Invented EMA Payer", source="ema", group_kind=("VA Community Care", "va"))
    assert (y.family, y.lob) == ("VA", "va")
    z = p("Humana Medicare", "12", source="ema")                 # no group given: the name rules
    assert (z.family, z.lob, z.ptype, z.rate_base) == ("Humana", "medicare_advantage", None, "Humana Medicare Advantage")
    with pytest.raises(ValueError):
        p("HUMANA", "12", group_kind=("Humana", "commercial"))
    with pytest.raises(ValueError):
        p("HUMANA", "12", source="x12")


def test_a_claim_no_payer_answered_reads_its_837():
    x = p("HUMANA", "16", None, None, "TEST1", source="837", sbr03=GROUP)
    assert (x.family, x.lob, x.employer_label, x.rate_base) == ("Humana", "medicare_advantage", ik.split_label("g", GROUP),
                                                                "Humana Medicare Advantage")


def test_the_patients_behind_a_contract_class_are_counted_on_its_normalized_value():
    pairs = [("TEST PLAN", "P1"), ("test plan", "P1"), ("TEST PLAN", "P2"), ("TEST-PLAN", "P3"), (None, "P4"), ("ZEBRA", None),
             ("", "P5"), ("ZEBRA", "P6")]
    assert ik.patients_per_cc(pairs) == {"TEST PLAN": 3, "ZEBRA": 1}
    assert ik.patients_per_cc([]) == {}


# ------------------------------------------------------------------------------------------------ network signals (6.1)
def test_the_network_signal_sets_are_pinned():
    assert ik.SIGNALS == ("cred", "network", "elig", "auth")
    assert ik.SIGNAL_CARCS == {"cred": {"B7", "8", "170", "171", "172", "185", "208", "147"},
                               "network": {"242", "243", "38", "256", "24"},
                               "elig": {"26", "27", "31", "32", "33", "109", "177", "200"},
                               "auth": {"197", "198", "15", "62", "39", "210", "288"}}
    assert ik.SIGNAL_RARCS == {"cred": {"N570", "N198", "N290", "N257", "N95"}, "elig": {"N30", "N382"}}
    assert ik.OON_COINSURANCE_SHARE == 0.40
    assert ik.signals_of(["CO-B7"]) == ("cred",) and ik.signals_of(["PR-242"]) == ("network",)
    assert ik.signals_of([], ["N570"]) == ("cred",) and ik.signals_of(["45"], ["N30"]) == ("elig",)
    assert ik.signals_of(["197", "26", "pi 243", "8"]) == ("cred", "network", "elig", "auth")
    assert ik.signals_of(["45", "2", None, ""], [None]) == () and ik.signals_of(None, None) == ()
    assert (ik.oon_level(3999, 10000), ik.oon_level(4000, 10000)) == (False, True)
    assert (ik.oon_level(100, 0), ik.oon_level(None, 100), ik.oon_level(50, -100)) == (False, False, False)


def test_the_filing_indicator_tables_hold_only_real_indicators():
    for table in (ik.CFI_LOB, ik.CFI_STATES, ik.CFI_TYPE):
        assert set(table) <= set(PLAN)
    assert set(ik.CFI_LOB) <= set(ik.CFI_STATES) and all(ik.CFI_STATES[c] == ik.KIND_OF_LOB[v] for c, v in ik.CFI_LOB.items())
    assert set(ik.KIND_OF_LOB) == set(ik.LOBS) == set(ik.LOB_WORDS)
    assert set(ik.KIND_OF_LOB.values()) <= {k for _p, _g, k in codes.PAYER_RULES} | {"other"}


def _version_of(tree, alias: str) -> str:
    pkg = os.path.join(str(tree), "remitwatch")
    spec = importlib.util.spec_from_file_location(alias, os.path.join(pkg, "__init__.py"), submodule_search_locations=[pkg])
    mod = importlib.util.module_from_spec(spec)
    sys.modules[alias] = mod
    spec.loader.exec_module(mod)
    return importlib.import_module(alias + ".detect").DETECT_VERSION


def test_the_key_is_part_of_the_rules_version(tmp_path):
    """A change to the key's rules re-analyses the archive once, like any rule change: the file is hashed with the rules."""
    assert "insurer_key.py" in detect.RULE_FILES
    base = tmp_path / "base"
    shutil.copytree(os.path.join(ROOT, "remitwatch"), base / "remitwatch", ignore=shutil.ignore_patterns("__pycache__", "static"))
    v0 = _version_of(base, "rw_ik_v0")
    changed = tmp_path / "changed"
    shutil.copytree(base, changed)
    with open(changed / "remitwatch" / "insurer_key.py", "a") as fh:
        fh.write("\n# changed\n")
    assert _version_of(changed, "rw_ik_v1") != v0
