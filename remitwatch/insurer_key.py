"""The insurer product key: the insurer family, line of business, product type, named product and employer group a
remittance line belongs to (its insurer product), and the rate base its fees are read in.

One payer can run several fee schedules (its commercial plans, its HMO products, its Medicare Advantage plans, an employer
plan with fees of its own), and a claim filing indicator (CLP06) sometimes states another line of business than the plan
the remittance names: a Medicare Advantage plan filed as POS, a Medicare plan filed as PPO or as Medicaid. A yardstick
read in the wrong schedule calls correct payments short. This module says, by fixed rules, which product a line is and
which rate base its fees belong to; detection keys its rates by it and the insurer map lists products and schedules by it.

Pure rules over fields both hosts hold for every line (the 835's payer name and id, CLP06, contract class REF*CE and group
number REF*1L; the 837's SBR03 where the 835 has no group number): no database, no settings, nothing learned from the data.
The same fields give the same key in any order the lines are read, on the server and on the serverless site.

Privacy. Some payers send a member-level number as the contract class. A contract class is shown as text only when it
reads as a product's name (NAME_MIN_PATIENTS patients carry it, or it holds a product word, and no run of four digits).
Any other value (coded) and every group number stay labels: inside the store and in item ids, a dimension letter and 8 hex
of an unsalted SHA-256 (split_label, the form of the plan splits detection already makes, the same on both hosts); on a
page, '#' and 6 hex keyed by the store's own salt (label_display), which nobody can reverse by trying short numbers. A
product (InsurerProduct) never holds a raw contract class that is coded, nor any group number.
"""
from __future__ import annotations

import hashlib
import hmac
import re
import unicodedata
from typing import Iterable, Mapping, NamedTuple

from . import codes
from .ratebook import PLAN as CFI_LABELS

# joins a rate base and the label of a schedule read apart from it: detect.PLAN_SEP, the form fix7c gave plan rate groups
PLAN_SEP = "#plan:"
SOURCES = ("835", "837", "ema")

# ------------------------------------------------------------------------------------------------------------ families
# The company behind each payer group the name rules (codes.PAYER_RULES) give. A group of many payers is no company: each
# payer in it is a family of its own (family_of). A group not listed (Medicaid (other), an unknown payer's own name) is its
# own family. tests/test_insurer_key.py fails when a name rule is added without a family decided here.
FAMILY_OF = {
    "Anthem / BCBS": "Anthem", "Anthem / BCBS Medicaid": "Anthem", "Anthem Medicare Advantage": "Anthem",
    "UnitedHealthcare": "UnitedHealth", "UHC Medicare Advantage": "UnitedHealth", "AARP Medicare Supplement (UHC)": "UnitedHealth",
    "UHC Integrated Services (Wausau)": "UnitedHealth", "UMR": "UnitedHealth", "Optum (UHC)": "UnitedHealth",
    "Surest (UHC)": "UnitedHealth",
    "Humana": "Humana", "Humana Medicare Advantage": "Humana",
    "Aetna": "Aetna", "Aetna Medicare Advantage": "Aetna", "Aetna Senior Supplemental (American Continental)": "Aetna",
    "Cigna": "Cigna", "Cigna Medicare Supplement": "Cigna",
    "WellCare / Ambetter (Centene)": "Centene", "WellCare / Ambetter (Centene) Medicaid": "Centene", "Ambetter (Centene)": "Centene",
    "Medicare KY (CGS J15)": "Medicare", "Medicare IN (WPS J8)": "Medicare", "Railroad Medicare": "Medicare",
    "Medicare (other)": "Medicare",
    "Medicaid KY": "Medicaid KY", "Medicaid IN": "Medicaid IN",
    "Tricare": "TRICARE", "VA Community Care": "VA",
    "UMWA Health & Retirement Funds": "UMWA Health & Retirement Funds",
}
MEDICARE_FAMILY, VA_FAMILY, ANTHEM_FAMILY = "Medicare", "VA", "Anthem"
# groups of many payers (detect.MANY_PAYER_GROUPS): only the payer's own name says which company a claim went to
MANY_PAYER_GROUPS = ("Medicare Supplement carriers", "Self-funded plan TPAs")
# a state's own Medicaid program: fee for service, and its numbers are no employer plan's. Medicaid (other) holds both
# managed care plans and other states' programs; it is read as managed care until a name rule tells them apart.
STATE_MEDICAID = frozenset({"Medicaid KY", "Medicaid IN"})

# ------------------------------------------------------------------------------------------------------------ lines of business
LOBS = ("commercial", "fep", "bluecard", "medicare_advantage", "medicaid_mco", "medicaid_ffs", "medicare", "supplement",
        "tricare", "va", "other")
# each line of business in the kinds codes.normalize_payer and payer_group_kind use (MEDICARE_PRICED and the windows read
# them): the Federal Employee Program and BlueCard are commercial plans
KIND_OF_LOB = {"commercial": "commercial", "fep": "commercial", "bluecard": "commercial", "medicare_advantage": "medicare_advantage",
               "medicaid_mco": "medicaid", "medicaid_ffs": "medicaid", "medicare": "medicare", "supplement": "supplement",
               "tricare": "tricare", "va": "va", "other": "other"}
LOB_WORDS = {"commercial": "commercial", "fep": "Federal Employee Program", "bluecard": "BlueCard",
             "medicare_advantage": "Medicare Advantage", "medicaid_mco": "Medicaid managed care", "medicaid_ffs": "Medicaid",
             "medicare": "Medicare", "supplement": "Medicare supplement", "tricare": "TRICARE", "va": "VA", "other": ""}
# the word that already says a line of business where a label's first words hold it ("Medicaid KY" needs no "Medicaid")
_LOB_SAID = {"fep": "Federal Employee", "bluecard": "BlueCard", "medicare_advantage": "Medicare Advantage",
             "medicaid_mco": "Medicaid", "medicaid_ffs": "Medicaid", "medicare": "Medicare", "supplement": "Supplement",
             "tricare": "TRICARE", "va": "VA"}
# the line of business CLP06 (or the 837's SBR09) gives, where it gives one (rule 8). MA and MB are not here: Medicare's
# indicators never make another payer Medicare (codes.payer_group_kind's rule); a Medicare carrier is Medicare by name.
CFI_LOB = {"16": "medicare_advantage", "MC": "medicaid_mco", "CH": "tricare", "TV": "tricare", "VA": "va"}
# the kind each filing indicator states, for "filed as": an indicator that states none (dental, auto, liability, workers'
# compensation, other federal, unknown) never makes a line "filed as" anything
CFI_STATES = {"11": "commercial", "12": "commercial", "13": "commercial", "14": "commercial", "15": "commercial",
              "BL": "commercial", "CI": "commercial", "HM": "commercial", "16": "medicare_advantage", "MA": "medicare",
              "MB": "medicare", "MC": "medicaid", "CH": "tricare", "TV": "tricare", "VA": "va"}
# a payer of these kinds never sells a Medicare Advantage plan, whatever Medicare word its contract class holds: a
# supplement carrier's Medicare Select plan stays a supplement; a Medicare word in the contract class of a crossover to the
# VA or to a state's own Medicaid program (STATE_MEDICAID, checked beside these) does not make the line Medicare Advantage
NEVER_ADVANTAGE = ("supplement", "tricare", "va")

# ------------------------------------------------------------------------------------------------------------ words
# Generic words only, matched on the normalized contract class (normalize_cc). The line-of-business words are read as
# parts of words (a plan named 'MEDICAREPLUS' is a Medicare plan), MA only as a whole word. MA is also Massachusetts'
# code: a BlueCard plan named by it ('MA PPO') is read as Medicare Advantage, because rule 6 comes before rule 7 (a plan
# that says MA is far likelier a Medicare Advantage plan than a Massachusetts member's). If such a plan shows up, its own
# words go to rule 7 and are read before rule 6.
SUPPLEMENT_WORDS = ("SUPPLEMENT", "MEDSUPP", "MEDIGAP")
MEDICAID_WORDS = ("MEDICAID", "CAPITATED")
MEDICARE_WORDS = ("MEDICARE", "MCARE", "ADVANTAGE")
MEDICARE_WHOLE_WORDS = ("MA",)
# the product type: the first of these words the contract class holds as a whole word, in this order
TYPE_WORDS = (("PPO", "PPO"), ("HMO", "HMO"), ("POS", "POS"), ("EPO", "EPO"), ("INDEMNITY", "indemnity"))
# else the filing indicator's
CFI_TYPE = {"12": "PPO", "13": "POS", "14": "EPO", "15": "indemnity", "HM": "HMO", "MB": "Part B", "MA": "Part A"}
# a contract class holding one of these as a whole word reads as a product's name: the type words, the line-of-business
# words, and words payers name products with
PRODUCT_WORDS = ("PPO", "HMO", "POS", "EPO", "INDEMNITY", "SUPPLEMENT", "MEDSUPP", "MEDIGAP", "MEDICAID", "CAPITATED",
                 "MEDICARE", "MCARE", "ADVANTAGE", "MA", "FEDERAL EMPLOYEE", "ITS", "HOST", "BLUECARD", "BLUE CARD",
                 "ACCESS", "CHOICE", "SELECT", "ESSENTIAL", "PLUS", "NATIONAL", "GROUP", "PLAN", "NETWORK", "HRA", "HSA", "HDHP",
                 "RETIREE", "DUAL", "SNP", "GATED")
NAME_MIN_PATIENTS = 10      # a value this many patients carry is a plan's, never one member's number
NAME_MAX_CHARS = 50         # X12 allows a REF value 50 characters: a longer one is no product's name
NUMBERS_MIN = 5             # numbers that came on so many payment days tell whether a payer numbers its payments there or its plans
NUMBERS_ONCE = 0.9          # this share of them on one payment day only: its payments
EMPLOYER_POOL_MIN = 5       # a group number this long names one employer plan across the payers of one family

_SUPP = re.compile("|".join(SUPPLEMENT_WORDS))
_MCAID = re.compile("|".join(MEDICAID_WORDS))
_MCARE = re.compile("|".join(MEDICARE_WORDS) + "|" + "|".join(rf"\b{w}\b" for w in MEDICARE_WHOLE_WORDS))
# a plan that gives Medicare and Medicaid in one (fully integrated, for people with both): its first answer is a Medicare Advantage plan's (store.own_plans)
DUAL_PLAN = re.compile(r"\bFIDE\b")
_FEP = re.compile(codes.FEP_PLAN)
_HOME = re.compile(codes.ANTHEM_HOME_PLAN)
_TYPES = tuple((re.compile(rf"\b{w}\b"), label) for w, label in TYPE_WORDS)
_PRODUCT = re.compile(r"\b(?:" + "|".join(PRODUCT_WORDS) + r")\b")
_DIGIT_RUN = re.compile(r"\d{4,}")
_PUNCT = re.compile(r"[\W_]+")

# ------------------------------------------------------------------------------------------------------------ network signals
# What the remittances say about a product's network for a clinician at an office (the map groups lines by them; detect's
# PROVIDER_CARCS and AUTH_CARCS keep deciding the items' signals). Eligibility and authorization are context only.
SIGNALS = ("cred", "network", "elig", "auth")
SIGNAL_CARCS = {"cred": frozenset({"B7", "8", "170", "171", "172", "185", "208", "147"}),
                "network": frozenset({"242", "243", "38", "256", "24"}),
                "elig": frozenset({"26", "27", "31", "32", "33", "109", "177", "200"}),
                "auth": frozenset({"197", "198", "15", "62", "39", "210", "288"})}
SIGNAL_RARCS = {"cred": frozenset({"N570", "N198", "N290", "N257", "N95"}), "elig": frozenset({"N30", "N382"})}
# a paid line whose coinsurance (PR-2) is this share of the allowed amount or more was paid at an out-of-network level
OON_COINSURANCE_SHARE = 0.40


class InsurerProduct(NamedTuple):
    """A line's insurer product and rate base. The product is family, lob, ptype, the contract class (named or coded) and
    the employer group (product_key); filed_as, rate_base and rate_kind say how this line was filed and priced."""
    family: str                 # the company behind the payer (FAMILY_OF), or a payer of a many-payer group
    lob: str                    # line of business (LOBS)
    ptype: str | None           # PPO, HMO, POS, EPO, indemnity, Part B, Part A
    named: str | None           # the normalized contract class, only when it reads as a product's name
    named_kind: str | None      # 'name', 'coded' (never shown as text) or None (no contract class)
    cc_label: str | None        # the contract class's split label, named or coded
    employer_label: str | None  # the employer group's split label
    filed_as: str | None        # CLP06's label where the contract class names another line of business
    rate_base: str              # the payer group the line's fees are read in, its line of business corrected
    rate_kind: str              # that group's kind
    employer_pooled: bool       # the group number names one employer plan across the payers of the family (EMPLOYER_POOL_MIN)


class Split(NamedTuple):
    """A schedule read apart from a rate base (detection reads them from the data): its rate group, the dimension it was
    read by (g employer group, t product type, c named product) and the words a page shows for it."""
    rate_group: str
    dim: str
    display: str


# ------------------------------------------------------------------------------------------------------------ labels
def normalize_cc(value) -> str | None:
    """A contract class as the rules read it: compatibility forms folded (full-width letters, no-break spaces), upper case,
    each run of spaces and punctuation one space, trimmed. None when nothing is left."""
    if value is None:
        return None
    s = _PUNCT.sub(" ", unicodedata.normalize("NFKC", str(value)).upper()).strip()
    return s or None


def split_label(dim: str, value) -> str:
    """The internal label of a value a schedule can be read apart by (fix7c's form: the dimension letter and 8 hex of
    SHA-256 of 'dim|value'). Never shown and never logged: a short group number can be found again from it by trying."""
    return dim + hashlib.sha256(f"{dim}|{value}".encode("utf-8")).hexdigest()[:8]


def keyed_label(salt: bytes | None, dim: str, value) -> str | None:
    """'#' and 6 hex of HMAC-SHA256(the store's key salt, 'dim|value'): what a page shows for a coded product or an
    employer group. Without the store's salt nobody can tell which value it labels. None when there is no salt."""
    if not salt or value is None:
        return None
    return "#" + hmac.new(bytes(salt), f"{dim}|{value}".encode("utf-8"), hashlib.sha256).hexdigest()[:6]


def label_display(salt: bytes | None, label: str | None) -> str | None:
    """The page's label for an internal split label. Keyed on the internal label rather than the raw value, so a page needs
    no raw value to name a group or a coded product, and two values detection reads as one get one label."""
    return keyed_label(salt, label[:1], label) if label else None


def rate_group(base: str, label: str | None) -> str:
    """The rate group of a schedule read apart from `base` (detection's form '<rate base>#plan:<label>'), or the base."""
    return f"{base}{PLAN_SEP}{label}" if label else base


def rate_group_parts(rg: str | None) -> tuple[str, str | None]:
    """(rate base, split label or None) of a rate group."""
    base, _sep, label = (rg or "").partition(PLAN_SEP)
    return base, (label or None)


# ------------------------------------------------------------------------------------------------------------ the key
def family_of(group: str, payer_name: str | None = None, payer_id: str | None = None) -> str:
    """The family of a payer group: the VA by its network's payer ids first; each payer of a group of many payers on its
    own (its name, title case, spaces collapsed); else FAMILY_OF, else the group itself."""
    if str(payer_id or "").strip().upper() in codes.VA_PAYER_IDS:
        return VA_FAMILY
    if group in MANY_PAYER_GROUPS:
        return " ".join(str(payer_name or "").split()).title() or group
    return FAMILY_OF.get(group, group)


def _medicaid(family: str) -> str:
    return "medicaid_ffs" if family in STATE_MEDICAID else "medicaid_mco"


def _lob_of_kind(kind: str, family: str) -> str:
    return _medicaid(family) if kind == "medicaid" else (kind if kind in KIND_OF_LOB else "other")


def _by_contract_class(family: str, kind: str, cc: str | None) -> str | None:
    """Rules 4 to 7: the line of business the contract class names, or None."""
    if not cc:
        return None
    if _SUPP.search(cc):
        return "supplement"
    if _MCAID.search(cc):
        return _medicaid(family)
    if _MCARE.search(cc) and kind not in NEVER_ADVANTAGE and family not in STATE_MEDICAID:
        return "medicare_advantage"
    if _FEP.search(cc):
        return "fep"
    if family == ANTHEM_FAMILY and _HOME.search(cc):
        return "bluecard"
    return None


def _line_of_business(family: str, group: str, kind: str, cfi: str | None, cc: str | None,
                      payer_id: str) -> tuple[str, bool, str]:
    """(line of business, whether the contract class decided it, what CLP06 and the name alone give): rules 1 to 9 below,
    the first that applies."""
    if payer_id in codes.VA_PAYER_IDS:                          # 1: the VA's network, whatever the name says
        return "va", False, "va"
    if group in codes.FIXED_KIND_GROUPS:                        # 2: a plan whose kind its filing indicator misreports
        lob = _lob_of_kind(kind, family)
        return lob, False, lob
    if kind == "medicare":                                      # 3: a Medicare carrier
        return "medicare", False, "medicare"
    by_cfi = CFI_LOB.get(cfi or "")                             # 8
    plain = (_medicaid(family) if by_cfi == "medicaid_mco" else by_cfi) if by_cfi else _lob_of_kind(kind, family)   # 9
    by_cc = _by_contract_class(family, kind, cc)                # 4 to 7
    if by_cc == "bluecard" and plain == "medicare_advantage":
        by_cc = None                    # another Blue plan's Medicare Advantage member (store.own_plans): Medicare's prices, not the PPO's
    return (by_cc, True, plain) if by_cc else (plain, False, plain)


def _corrected_base(group: str, name_kind: str, kind: str) -> str:
    """The rate base where the contract class decided the kind: the name's group named for that kind as
    codes.payer_group_kind names one ('<group> Medicare Advantage', '<group> Medicaid'), from the group's stem (a group
    named for another kind loses that kind's words), so a plan reaches one base under each of its payer's names; a
    supplement adds ' Medicare Supplement' unless the group is a supplement group already; the Federal Employee Program
    and BlueCard keep the commercial group."""
    stem = group
    for suffix in (" Medicare Advantage", " Medicaid", " Medicare Supplement"):
        if stem.endswith(suffix):
            stem = stem[:-len(suffix)]
            break
    if kind == "medicare_advantage":
        return group if "Medicare Advantage" in group else f"{stem} Medicare Advantage"
    if kind == "medicaid":
        return group if "Medicaid" in group else f"{stem} Medicaid"
    if kind == "supplement":
        return group if name_kind == "supplement" else f"{stem} Medicare Supplement"
    return stem


def _product_type(cc: str | None, cfi: str | None) -> str | None:
    if cc:
        for rx, label in _TYPES:
            if rx.search(cc):
                return label
    return CFI_TYPE.get(cfi or "")


def _named(cc: str | None, patients: int | None) -> tuple[str | None, str | None]:
    if not cc:
        return None, None
    if len(cc) <= NAME_MAX_CHARS and not _DIGIT_RUN.search(cc) and (_PRODUCT.search(cc) or (patients or 0) >= NAME_MIN_PATIENTS):
        return cc, "name"
    return None, "coded"


def product_of(payer_name: str | None, cfi: str | None, contract_class: str | None, group_number: str | None,
               payer_id: str | None, *, source: str = "835", sbr03: str | None = None, patients: int | None = None,
               group_kind: tuple[str, str] | None = None) -> InsurerProduct:
    """A line's insurer product and rate base from what its remittance carries.

    source '835': the 835's payer name (N1*PR), CLP06, contract class (REF*CE), group number (REF*1L) and payer id (N1*PR04
    or REF*2U); `sbr03` is the group number of the claim's latest 837 sent to the same payer, read when the 835 has none.
    source '837' (a claim no payer answered): the 837's payer name and id, SBR09 as `cfi` and SBR03 as `sbr03`.
    source 'ema' (a claim only EMA knows): EMA's payer name, with `group_kind` the (payer group, kind)
    ema_reports.payer_group_of gives it (else the name rules); EMA carries no filing indicator, contract class or type.
    `patients`: how many patients' claims carry this contract class (patients_per_cc), counted in the store.

    The rate base is codes.payer_group_kind's group and kind for every line whose contract class names no line of business
    (most lines): the rates detection reads today stay as they are. Where the contract class names one, the line is read
    in the payer's base for that kind (_corrected_base)."""
    if source not in SOURCES:
        raise ValueError("source must be '835', '837' or 'ema'")
    pid = str(payer_id or "").strip().upper()
    if source == "ema":
        cfi = cc = None
        group, kind = group_kind if group_kind else codes.normalize_payer(payer_name)
        pg_group, pg_kind = group, kind
    else:
        if group_kind is not None:
            raise ValueError("group_kind is for EMA's payer names only")
        cfi = cfi or None
        cc = normalize_cc(contract_class)
        group, kind = codes.named_group(payer_name, cfi)
        pg_group, pg_kind = codes.payer_group_kind(payer_name, cfi)
    family = family_of(group, payer_name, pid)
    lob, by_cc, plain = _line_of_business(family, group, kind, cfi, cc, pid)
    new_kind = KIND_OF_LOB[lob]
    if by_cc:
        # the contract class says which plan this is: its kind's base, named from the group's stem. That is today's group
        # wherever the contract class only confirms CLP06 (a Medicare Advantage payer name filed MC included: today's rule
        # names it by its family's Medicaid base since the people review's F8, 'Humana Medicaid'). Only the rates move here:
        # windows, routes and filters read codes.payer_group_kind's group and kind, which for a Medicare Advantage plan filed as a
        # commercial one is that plan's own since 1 Jan 2027 (store.own_plans gives the claim its indicator before anything reads it)
        rate_base, rate_kind = _corrected_base(group, kind, new_kind), new_kind
    else:
        rate_base, rate_kind = pg_group, pg_kind
    filed_as = None
    # "filed as": the contract class names another line of business than CLP06 and the name give, and CLP06 states one
    if by_cc and new_kind != KIND_OF_LOB[plain] and CFI_STATES.get(cfi or "", new_kind) != new_kind:
        filed_as = CFI_LABELS[cfi]
    named, named_kind = _named(cc, patients)
    grp_no = str(group_number or "").strip() or str(sbr03 or "").strip() or None
    if grp_no and (family == MEDICARE_FAMILY or family in STATE_MEDICAID):
        grp_no = None                   # a Medicare carrier's or a state program's numbers are no employer plan's
    return InsurerProduct(family=family, lob=lob, ptype=_product_type(cc, cfi), named=named,
                          named_kind=named_kind, cc_label=split_label("c", cc) if cc else None,
                          employer_label=split_label("g", grp_no) if grp_no else None, filed_as=filed_as,
                          rate_base=rate_base, rate_kind=rate_kind,
                          employer_pooled=bool(grp_no) and len(grp_no) >= EMPLOYER_POOL_MIN)


def product_key(p: InsurerProduct) -> tuple[str, str, str, str, str]:
    """What makes two lines one product: family, line of business, type, contract class and employer group (labels). How a
    line was filed and the rate base it is read in are not part of it."""
    return (p.family, p.lob, p.ptype or "", p.cc_label or "", p.employer_label or "")


def product_id(p: InsurerProduct) -> str:
    """An internal id of a product (16 hex of SHA-256 of its key): the same on both hosts for the same data."""
    return hashlib.sha256("|".join(product_key(p)).encode("utf-8")).hexdigest()[:16]


def patients_per_cc(pairs: Iterable[tuple[str | None, str | None]]) -> dict[str, int]:
    """Distinct patients per normalized contract class, from (contract class, patient key) pairs, one per claim (the
    caller's key: detect.patient_keys). What product_of's `patients` reads; counted in the store, never shown."""
    seen: dict[str, set] = {}
    for cc, who in pairs:
        n = normalize_cc(cc)
        if n and who:
            seen.setdefault(n, set()).add(who)
    return {k: len(v) for k, v in seen.items()}


def payment_numbers(seen: Iterable[tuple[str | None, str | None, str | None]]) -> set[str]:
    """The payers whose numbers in the place of a contract class are those of their payments or claims, never a plan's. `seen`: the payer's name,
    the class and the payment day, of every line or claim. A plan's number comes again with the next payment; these come on one payment day only,
    all but one in ten (a claim answered again keeps its number). Told once they came on NUMBERS_MIN days, and never by a class in words."""
    days: dict[str, dict[str, set]] = {}
    for payer, cc, day in set(seen):
        n = normalize_cc(cc)
        if payer and n and is_number(n):
            days.setdefault(payer, {}).setdefault(n, set()).add(day)
    return {payer for payer, of in days.items() if len(set().union(*of.values())) >= NUMBERS_MIN
            and sum(len(d) == 1 for d in of.values()) >= NUMBERS_ONCE * len(of)}


def is_number(cc: str | None) -> bool:
    """Whether a class (normalize_cc) is a number rather than a name: no plan is named with four digits in a row."""
    return bool(cc and _DIGIT_RUN.search(cc))


# ------------------------------------------------------------------------------------------------------------ schedules
def local_type(p: InsurerProduct) -> str | None:
    """The product type whose local network fees a product's lines follow in its rate base: its own type, except for a
    BlueCard plan's, which the host plan prices by its own local contract whatever the home plan's type (the map's check 4:
    a BlueCard member's HMO was read in the local plan's HMO type and its denial sized at the local HMO's rate)."""
    return None if p.lob == "bluecard" else p.ptype


def split_keys(p: InsurerProduct) -> tuple[tuple, ...]:
    """The keys a product's lines can be read apart under, in the order detection reads them: its employer
    group (one plan across the payers of its family and line of business when the number is long enough, else within its
    rate base), its product type within its rate base (local_type: none for a BlueCard plan), its contract class within its
    rate base."""
    out = []
    if p.employer_label:
        out.append(("g", p.family, p.lob, p.employer_label) if p.employer_pooled else ("g", p.rate_base, p.employer_label))
    if local_type(p):
        out.append(("t", p.rate_base, p.ptype))
    if p.cc_label:
        out.append(("c", p.rate_base, p.cc_label))
    return tuple(out)


def rate_group_of(p: InsurerProduct, splits: Mapping[tuple, Split] | None) -> str:
    """The rate group a line's fees are read in: the first of its split keys that detection read apart (`splits`: split
    key -> Split), else its rate base."""
    if splits:
        for key in split_keys(p):
            s = splits.get(key)
            if s is not None:
                return s.rate_group
    return p.rate_base


def split_display(base: str, dim: str, p: InsurerProduct, salt: bytes | None = None) -> str:
    """What a page calls a schedule read apart from `base` by one of `p`'s keys. A coded product and an employer group
    show their '#' label when the store's salt is given, else words only."""
    if dim == "g":
        # an employer plan read across the payers of its family is named for the family, not one payer: what the owner
        # wants it called (the plan paid through two administrators, the insurer map's open question 11) would go here
        head = " ".join(w for w in (p.family, LOB_WORDS.get(p.lob, "")) if w) if p.employer_pooled else base
        return f"{head}, group {label_display(salt, p.employer_label)}" if salt else f"{head}, an employer group"
    if dim == "t" and p.ptype:
        return f"{base}, {p.ptype} products"
    if dim == "c" and p.cc_label:
        if p.named_kind == "name" and p.named:
            return f"{base}, {p.named}"
        return f"{base}, plan {label_display(salt, p.cc_label)}" if salt else f"{base}, a coded plan"
    raise ValueError("the product has no value for that split dimension")


def schedule_label(rg: str, splits: Mapping[tuple, Split] | None = None) -> str:
    """What pages, titles and the export call a rate group: its rate base, or the words of the split it is. A split this
    run did not read apart is named without its internal label."""
    base, label = rate_group_parts(rg)
    if not label:
        return base
    for s in (splits or {}).values():
        if s.rate_group == rg:
            return s.display
    return f"{base}, a plan with fees of its own"


def display_label(p: InsurerProduct, salt: bytes | None = None, *, short: bool = False) -> str:
    """What pages, titles and the export call a product: the family (a Medicare carrier by its own name), its line of
    business where the name does not say it, its type, then the named product in brackets, the employer group, and the
    plan type it was filed as. `short` leaves out the named product and the group. A coded product and an employer group
    show their '#' label when the store's salt is given, else words only."""
    head = p.rate_base if p.lob == "medicare" else p.family
    parts = [head]
    said = _LOB_SAID.get(p.lob)
    if LOB_WORDS.get(p.lob) and not (said and re.search(rf"\b{re.escape(said)}\b", head, re.I)):
        parts.append(LOB_WORDS[p.lob])
    if p.ptype:
        parts.append(p.ptype)
    text = " ".join(parts)
    if not short:
        if p.named_kind == "name" and p.named:
            text += f" ({p.named})"
        elif p.named_kind == "coded":
            text += f" (plan {label_display(salt, p.cc_label)})" if salt else " (a coded plan)"
        if p.employer_label:
            text += f", group {label_display(salt, p.employer_label)}" if salt else ", an employer group"
    if p.filed_as:
        text += f", filed as {p.filed_as}"
    return text


# ------------------------------------------------------------------------------------------------------------ network signals
def signals_of(carcs: Iterable | None, rarcs: Iterable | None = None) -> tuple[str, ...]:
    """The network signals (SIGNALS order) a line's reason codes ('CO-B7', 'B7') and remark codes give."""
    cs = {codes._carc_of(c) for c in carcs or () if c}
    rs = {str(r).strip().upper() for r in rarcs or () if r}
    return tuple(s for s in SIGNALS if cs & SIGNAL_CARCS[s] or rs & SIGNAL_RARCS.get(s, frozenset()))


def oon_level(coinsurance_cents: int | None, allowed_cents: int | None) -> bool:
    """Whether a paid line's coinsurance is the share of its allowed amount an out-of-network benefit level leaves."""
    return bool(allowed_cents and allowed_cents > 0 and (coinsurance_cents or 0) >= OON_COINSURANCE_SHARE * allowed_cents)
