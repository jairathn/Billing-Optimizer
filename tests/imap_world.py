"""One invented practice for every test of the insurer map (remitwatch/insurer_map.py), in two forms that say the same thing:

  load(store)       its remittances, and the office of each visit as EMA gives it, for a test that runs detection on them
  write_rows(conn)  the imap_ rows a build should save for it, with the rows of the store a reader looks up beside them, for a
                    test that cannot wait for the build. wrong_rows(conn) says where the rows a build made differ from them

and answers(), what every request should answer for it. All three come from the tables below (PLANS, VISITS) by plain counting
and arithmetic: nothing here reads remitwatch but Medicare's published fees, so an answer can never be right only because it was
copied from the code it checks. tests/imap_answers.json is answers() written down (python -m tests.imap_world writes it again).

Everything is invented: people, member numbers, plan names, prices. The insurers' names are public ones.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
from collections import Counter, defaultdict
from datetime import date
from functools import lru_cache
from typing import NamedTuple
from urllib.parse import parse_qsl

from remitwatch.mpfs import medicare_amount

TODAY = "2026-12-12"            # the day a test should set (runtime.practice_today) for days_left and the printed sheet
RUN, BUILT_AT = "run-1", "2026-12-11T15:00:00+00:00"
NEWER_RUN, NEWER_AT = "run-2", "2026-12-12T15:00:00+00:00"        # (fall_behind)
KEY = bytes(range(16))          # the map's key (imap:key): both forms plant it, so a build makes the very ids of the answers
VERSION = "3"                   # insurer_map.VERSION, held equal by tests/test_insurer_map_frame.py
MONTHS = ("2025-12", "2026-11")     # the 12 months: the newest payment is of December 10, 2026
NEWEST, LAST = "2026", "2025"       # the two years of service

# what the practice bills, what the page calls it, and whether a PA is paid less than a physician for it
CODES = {
    "99213": (16000, "Established patient visits", True),
    "99214": (23000, "Established patient visits", True),
    "17000": (6000, "Destruction, premalignant", True),         # a charge under Medicare's fee: nothing can bring more than it
    "17110": (18000, "Destruction, benign", True),
    "11305": (15000, "Excisions and shaves", True),
    "11200": (14000, "Excisions and shaves", True),
    "11102": (16000, "Biopsies", True),
    "88305": (11000, "Pathology and lab", False),               # its price is not the clinician's
    "J3301": (1000, "Drugs", False),                            # billed by the dose
}
DRUGS = ("J3301",)
NEVER_BILLED = {"99215": (None, "Established patient visits", True)}


class Person(NamedTuple):
    npi: str
    remit: str          # as a remittance names them (NM1*82)
    name: str           # as the Providers tab does (provider_roster)
    clinician: str


PEOPLE = {
    "one": Person("1000000011", "1*ONE*DOCTOR", "One, Doctor", "physician"),
    "two": Person("1000000022", "1*TWO*DOCTOR", "Two, Doctor", "physician"),
    "pa": Person("1000000033", "1*THREE*ASSISTANT", "Three, Assistant", "pa_np"),
}
OFFICES = {"A": ("Office A", "KY"), "B": ("Office B", "IN")}


class Plan(NamedTuple):
    payer: str          # on the remittance: the name, the id, CLP06 and the contract class
    payer_id: str
    filing: str
    cls: str
    insurer: str
    lob: str
    negotiable: str
    ptype: str | None
    name: str
    price_list: str     # detection's rate group
    patients: int

    @property
    def short(self) -> str:
        return self.name.partition(" (" + self.cls)[0] if self.cls else self.name

    @property
    def kind(self) -> str:
        return {"medicaid_mco": "medicaid"}.get(self.lob, self.lob)

    @property
    def list_id(self) -> str | None:
        """The id of its price list. None for a company of a payer group that holds many: the group's price is none of its own."""
        return None if self.price_list in ("Medicare Supplement carriers", "Self-funded plan TPAs") else _id("list", self.price_list)


PLANS = {
    # one price list shared by three plans: maple has lines of its own for everything, birch too few of its own for a price
    # (they come from the list), cedar 4 percent under it on both its codes: too near for detection to read it apart
    "maple": Plan("AETNA", "AETNA", "12", "MAPLE PPO", "Aetna", "commercial", "yes", "PPO", "Aetna commercial PPO (MAPLE PPO)", "Aetna", 40),
    "birch": Plan("AETNA", "AETNA", "12", "BIRCH PPO", "Aetna", "commercial", "yes", "PPO", "Aetna commercial PPO (BIRCH PPO)", "Aetna", 11),
    "cedar": Plan("AETNA", "AETNA", "12", "CEDAR PPO", "Aetna", "commercial", "yes", "PPO", "Aetna commercial PPO (CEDAR PPO)", "Aetna", 22),
    # the plan with few payments, which agree
    "aetna_ma": Plan("AETNA MEDICARE", "AETNA", "16", "", "Aetna", "medicare_advantage", "yes", None, "Aetna Medicare Advantage",
                     "Aetna Medicare Advantage", 12),
    "cigna": Plan("CIGNA", "CIGNA", "12", "", "Cigna", "commercial", "yes", "PPO", "Cigna commercial PPO", "Cigna", 30),
    # 11 patients keep their row; 10 and 3 are folded together, and the fold has 13
    "cigna_epo": Plan("CIGNA", "CIGNA", "14", "", "Cigna", "commercial", "yes", "EPO", "Cigna commercial EPO", "Cigna", 11),
    "cigna_pos": Plan("CIGNA", "CIGNA", "13", "", "Cigna", "commercial", "yes", "POS", "Cigna commercial POS", "Cigna", 10),
    "cigna_hmo": Plan("CIGNA", "CIGNA", "HM", "", "Cigna", "commercial", "yes", "HMO", "Cigna commercial HMO", "Cigna", 3),
    "uhc": Plan("UNITED HEALTHCARE", "UHC", "12", "", "UnitedHealth", "commercial", "yes", "PPO", "UnitedHealth commercial PPO",
                "UnitedHealthcare", 30),        # one flat share of Medicare's fee
    "anthem": Plan("ANTHEM", "ANTHM", "12", "", "Anthem", "commercial", "yes", "PPO", "Anthem commercial PPO", "Anthem / BCBS", 30),
    "humana": Plan("HUMANA", "HUMAN", "12", "", "Humana", "commercial", "yes", "PPO", "Humana commercial PPO", "Humana", 22),
    "humana_ma": Plan("HUMANA MEDICARE ADVANTAGE", "HUMAN", "16", "", "Humana", "medicare_advantage", "yes", None, "Humana Medicare Advantage",
                      "Humana Medicare Advantage", 22),
    # Medicare's own rows must read 100 percent, the PA's too
    "ky": Plan("KY MEDICARE", "15102", "MB", "", "Medicare", "medicare", "no", "Part B", "Medicare KY (CGS J15) Part B",
               "Medicare KY (CGS J15)", 22),
    "in": Plan("IN MEDICARE", "08102", "MB", "", "Medicare", "medicare", "no", "Part B", "Medicare IN (WPS J8) Part B",
               "Medicare IN (WPS J8)", 22),
    "medicaid": Plan("WELLCARE", "WELLC", "MC", "", "Centene", "medicaid_mco", "rarely", None, "Centene Medicaid managed care",
                     "WellCare / Ambetter (Centene) Medicaid", 22),
    # answers only as a second insurer; paid nothing in the 12 months; gives no allowed amounts; two patients in all, so it is
    # in the accounting only
    "second": Plan("MUTUAL OF OMAHA", "MUTOM", "15", "", "Mutual Of Omaha", "supplement", "no", "indemnity",
                   "Mutual Of Omaha Medicare supplement indemnity", "Medicare Supplement carriers", 11),
    "quiet": Plan("AMBETTER", "AMBET", "HM", "", "Centene", "commercial", "yes", "HMO", "Centene commercial HMO", "Ambetter (Centene)", 11),
    "unread": Plan("UMWA HEALTH", "UMWAH", "12", "", "UMWA Health & Retirement Funds", "commercial", "yes", "PPO",
                   "UMWA Health & Retirement Funds commercial PPO", "UMWA Health & Retirement Funds", 11),
    "tiny": Plan("TRICARE", "TRICR", "CH", "", "TRICARE", "tricare", "no", None, "TRICARE", "Tricare", 2),
}
# the visits, one claim each: (plan, year of service, code, allowed, clinician, office, how many, what is special about them).
# 22 are two a month (January to November, and in 2025 February to December); any other count one a month from January to
# October, but the short ones, all of October (an analysis makes no new item of a payment whose day to dispute it has passed).
# The insurer pays on the 10th of the next month, 80 percent of the allowed amount
VISITS = [
    ("maple", "2026", "99213", 7200, "one", "A", 11, ""),
    ("maple", "2026", "99213", 7200, "one", "B", 11, ""),
    ("maple", "2026", "99213", 7200, "one", "", 2, ""),             # an office nothing places
    ("maple", "2026", "99213", 7200, "two", "B", 11, ""),
    ("maple", "2026", "99213", 5760, "two", "A", 3, "short"),       # paid under the price: three short payments on the worklist
    ("maple", "2026", "99213", 6120, "pa", "A", 22, ""),
    ("maple", "2026", "99213", 7200, "", "A", 3, ""),               # no clinician named: paid the physicians' price...
    ("maple", "2026", "99213", 6120, "", "A", 1, ""),               # ...the PA's...
    ("maple", "2026", "99213", 6600, "", "A", 2, ""),               # ...and neither: a row of its own, never compared
    ("maple", "2026", "99213", 7200, "one", "A", 3, "patient"),     # all of it on the patient's deductible
    ("maple", "2026", "99213", 0, "one", "A", 2, "denied"),
    ("maple", "2025", "99213", 7200, "one", "A", 22, ""),           # the same price as a year ago...
    ("maple", "2026", "99214", 10000, "one", "A", 22, ""),
    ("maple", "2026", "99214", 10000, "two", "B", 11, ""),
    ("maple", "2025", "99214", 9500, "one", "A", 22, ""),           # ...and a raise
    ("maple", "2026", "17000", 4500, "one", "A", 22, ""),
    ("maple", "2026", "17110", 11000, "two", "B", 22, ""),          # above Medicare's fee
    ("maple", "2026", "17110", 5500, "two", "B", 2, "half"),        # a stopped procedure (modifier 53), at half
    ("maple", "2026", "11305", 7000, "one", "A", 12, ""),           # no one price: 12 of 22 lines are not 60 percent
    ("maple", "2026", "11305", 8000, "one", "A", 10, ""),
    ("maple", "2026", "11200", 7500, "one", "A", 6, ""),            # few payments
    ("maple", "2026", "88305", 5200, "one", "A", 22, ""),
    ("maple", "2026", "J3301", 800, "one", "A", 11, "doses"),       # four doses a line: money, but no price
    ("birch", "2026", "99213", 7200, "one", "A", 11, ""),
    ("birch", "2026", "99214", 10000, "one", "A", 11, ""),
    ("birch", "2026", "17000", 4500, "one", "A", 3, ""),            # a price from the list behind three patients: on screen only
    ("cedar", "2026", "99213", 6912, "one", "A", 22, ""),
    ("cedar", "2026", "99214", 9600, "one", "A", 22, ""),
    ("aetna_ma", "2026", "99213", 8952, "one", "A", 12, ""),
    ("cigna", "2026", "99213", 8000, "one", "A", 22, ""),
    ("cigna", "2026", "99213", 6800, "pa", "A", 22, ""),
    ("cigna", "2026", "99214", 11200, "one", "A", 22, ""),
    ("cigna", "2026", "17000", 5600, "one", "A", 22, ""),
    ("cigna", "2026", "88305", 6000, "one", "A", 22, ""),
    ("cigna_epo", "2026", "99213", 8000, "one", "A", 11, ""),
    ("cigna_pos", "2026", "99213", 8000, "one", "A", 10, ""),
    ("cigna_hmo", "2026", "99213", 8000, "one", "A", 3, ""),
    ("uhc", "2026", "99213", 7600, "one", "A", 22, ""),
    ("uhc", "2026", "99213", 6460, "pa", "A", 22, ""),
    ("uhc", "2026", "99214", 10800, "one", "A", 22, ""),
    ("uhc", "2026", "17000", 5200, "one", "A", 22, ""),             # the second other insurer with a price for it: under three, no middle
    ("uhc", "2026", "17110", 8624, "one", "A", 22, ""),
    ("uhc", "2026", "88305", 5800, "one", "A", 22, ""),
    ("anthem", "2026", "99213", 8400, "one", "A", 22, ""),
    ("anthem", "2026", "99213", 7140, "pa", "A", 22, ""),
    ("anthem", "2026", "99214", 11800, "one", "A", 22, ""),
    ("anthem", "2026", "88305", 6200, "one", "A", 22, ""),
    ("humana", "2026", "99213", 8800, "one", "A", 22, ""),
    ("humana", "2026", "99213", 8800, "one", "A", 1, "again"),      # paid, taken back and paid again: one visit in the year
    ("humana_ma", "2026", "99213", 8057, "one", "A", 22, ""),
    ("ky", "2026", "99213", 8952, "one", "A", 22, ""),              # these three tell detection who is a PA, and where each
    ("ky", "2026", "99213", 7609, "pa", "A", 22, ""),               # office is
    ("in", "2026", "99213", 9009, "two", "B", 22, ""),
    ("medicaid", "2026", "99213", 4500, "one", "A", 22, ""),
    ("second", "2026", "99213", 1600, "one", "A", 11, "second"),
    ("quiet", "2025", "99213", 5000, "one", "A", 11, ""),
    ("unread", "2026", "99213", 7000, "one", "A", 11, "no allowed"),
    ("tiny", "2026", "99213", 8000, "one", "A", 2, ""),
    # a price that moved inside the year: 13 payments at $80 to June, 11 at $72 since July (54 percent of the year's: detection reads no price)
    ("humana", "2026", "11102", 8000, "one", "A", 13, "early"),
    ("humana", "2026", "11102", 7200, "one", "A", 11, "late"),
]
SPREAD = {"short": (10, 1), "early": (1, 6), "late": (7, 5)}         # the first month of service, and over how many months, where it is special
# (plan, year of service, code) -> the month since which its price is another one, and what it was before. Its price list, with no more
# payments since than the plan has, has no price since
MOVED = {("humana", "2026", "11102"): ("2026-07", 8000)}


# ==================================================================================================================== the lines
class Line(NamedTuple):
    claim: int          # the claim's number: its id is claim_id(claim)
    plan: str
    code: str
    units: int
    charge: int
    allowed: int | None
    paid: int
    patient: int        # what the remittance puts on the patient
    who: str
    office: str
    served: str
    paid_on: str
    person: int
    status: str         # CLP02
    special: str
    use: str            # which use of the design's 3.1 the line has
    priced: bool        # a price is read on it: detection's rule, less what the insurer took back later

    @property
    def per(self) -> int:
        return _cents(self.allowed or 0, self.units)

    @property
    def in_year(self) -> bool:
        return MONTHS[0] <= self.paid_on[:7] <= MONTHS[1]

    @property
    def clinician(self) -> str:
        return ("any" if not CODES[self.code][2] else PEOPLE[self.who].clinician if self.who else "unnamed")


USE_OF = {"patient": "patient", "denied": "nothing", "half": "special", "doses": "special", "second": "second", "no allowed": "no_allowed"}


def claim_id(n: int) -> str:
    return f"CB{n:07d}C017"


def bill(n: int) -> str:
    return f"CB{n:07d}"


def member(l: Line) -> int:
    """The patient's own number: no two plans share a patient."""
    return 100 * (list(PLANS).index(l.plan) + 1) + l.person


def _adjustments(l: Line) -> list[tuple[str, str, int]]:
    """What the remittance takes off the line's charge: (group, reason, cents)."""
    allowed = l.allowed if l.allowed is not None else l.paid + l.patient
    if l.special == "second":           # what the first insurer paid
        return [("OA", "23", l.charge - l.paid)]
    out = [("CO", "16" if l.special == "denied" else "45", l.charge - allowed)]
    return out + [("PR", "1" if l.special == "patient" else "2", l.patient)] * bool(l.patient)


def _next_month(day: str) -> str:
    y, m = int(day[:4]), int(day[5:7])
    return f"{y + m // 12:04d}-{m % 12 + 1:02d}-10"


@lru_cache(maxsize=None)
def lines() -> list[Line]:
    """Every line the practice was sent, but for the one remittance that came twice (load)."""
    out: list[Line] = []
    made: Counter = Counter()
    for plan, year, code, allowed, who, office, count, special in VISITS:
        first, months = SPREAD.get(special) or ((1 if year == NEWEST else 2, 11) if count == 22 else (1, 10))
        for i in range(count):
            k = made[plan]          # the plan's patients take turns
            made[plan] += 1
            # a clinician is at one office a day: the two offices have days of their own, and so has the unknown one
            day = f"{year}-{first + i % months:02d}-{ {'A': 2, 'B': 16, '': 15}[office] + (k % 13 if office else 0):02d}"
            units = 4 if special == "doses" else 1
            charge, paid = CODES[code][0] * units, _cents(allowed * 8, 10)
            patient = allowed - paid
            if special == "patient":
                paid, patient = 0, allowed
            elif special == "second":
                paid, patient = allowed, 0
            line = Line(sum(made.values()), plan, code, units, charge, None if special == "no allowed" else allowed, paid, patient, who, office,
                        day, _next_month(day), k % PLANS[plan].patients, "2" if special == "second" else "1", special,
                        USE_OF.get(special, "full"), special in ("", "short", "again", "early", "late"))
            if special == "again":      # the first payment, the insurer taking it back a month later, and its new payment
                back = _next_month(line.paid_on)
                out.append(line._replace(use="replaced", priced=False))
                out.append(line._replace(charge=-charge, allowed=-allowed, paid=-paid, patient=-patient, paid_on=back, status="22",
                                         use="reversal", priced=False))
                line = line._replace(paid_on=_next_month(back))
            out.append(line)
    return out


def _cents(n: int, d: int) -> int:
    """n / d to the nearest cent, a half up (insurer_map.rounded, written again: nothing here reads the code it checks)."""
    return (2 * n + d) // (2 * d)


# =========================================================================================================== the remittances
def load(store) -> None:
    """The remittances of the practice into a store of either kind, one file a payer and payment day; the office of each visit
    as EMA's rows give it; and the map's key."""
    import tempfile

    from tests.test_plan_rates import claim
    from tests.test_remitwatch import remit
    from tests.test_sizes_and_rates import sv
    money = lambda c: f"{c / 100:.2f}"      # noqa: E731
    files: dict[tuple, list] = defaultdict(list)
    for l in lines():
        p, day = PLANS[l.plan], l.served.replace("-", "")
        cas = "".join(f"CAS*{group}*{reason}*{money(cents)}~" for group, reason, cents in _adjustments(l))
        svc = sv(l.code, money(l.charge), money(l.paid), money(l.allowed) if l.allowed else None, str(-1 if l.charge < 0 else l.units), cas, day,
                 "53" if l.special == "half" else "")
        who = PEOPLE.get(l.who)
        text = claim(l.claim, svc, money(l.charge), money(l.paid), pat=member(l), npi=who.npi if who else "",
                     prov=who.remit if who else "", cfi=p.filing, dos=day, cls=p.cls or None, status=l.status)
        text = text.replace("*0.00*" + p.filing, f"*{money(l.patient)}*{p.filing}", 1)      # the patient's share (CLP05)
        files[(l.paid_on, p.payer, p.payer_id)].append((l.paid, text if who else text.replace("NM1*82*****XX*~", "")))
    with tempfile.TemporaryDirectory() as folder:
        paths = []

        def write(i: int, data: bytes) -> None:
            paths.append(os.path.join(folder, f"r{i:04d}.RMT"))
            with open(paths[-1], "wb") as f:
                f.write(data)
        for i, ((day, payer, payer_id), claims) in enumerate(sorted(files.items())):
            data = remit("".join(t for _p, t in claims), money(sum(p for p, _t in claims)), payer=payer, payer_id=payer_id, seg_count=99,
                         isa_ctrl=f"{i:09d}", pay_date=day.replace("-", ""))
            write(i, data)
            if payer == PLANS["tiny"].payer and day == "2026-02-10":        # sent twice: the store hides one of the two
                write(len(files), data.replace(b"MAIN ST", b"MAIN STREET"))
        store.ingest_835_paths(paths)
    store.mark_superseded()             # as every cycle does once it has read new files
    store.conn.executemany("INSERT INTO ema_rows (row_fingerprint, family, claim_id, location) VALUES (?,?,?,?)",
                           [(f"office{l.claim:05d}", "charge_lines", claim_id(l.claim), OFFICES[l.office][0]) for l in lines()
                            if l.office and l.use not in ("reversal", "replaced")])
    plant_key(store.conn)
    store.conn.commit()


def plant_key(conn) -> None:
    conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('imap:key', ?)", (KEY.hex(),))


# =========================================================================================================== the map's rows
# What a build saves of this practice, by plain counting: the design's 3.1 to 3.6. Where the design leaves a step open, the
# comment beside it is the rule, for the build as for the readers
MIN_PATIENTS, PRICE_LINES, FEW_LINES, PRICE_SHARE, OTHERS_MIN = 11, 20, 5, 0.6, 3
YEAR_USES, COMPARED = ("patient", "full", "special"), ("plan", "list")
SHORT_TITLE, DUE = "99213 allowed $57.60 vs usual $72.00 (Aetna)", "2027-05-09"


def _id(kind: str, *parts) -> str:
    text = json.dumps([kind, *(p or "" for p in parts)], separators=(",", ":"))
    return hmac.new(KEY, text.encode(), hashlib.sha256).hexdigest()[:12]


def line_key(l: Line) -> str:
    return f"line-{l.claim:05d}-{l.paid_on[:7]}"        # (one claim is answered three times: paid, taken back, paid again)


def _patients(ls) -> int:
    """How many patients a plan or a row has: with a line in the months, or on any line where it has none there."""
    return len({(l.plan, l.person) for l in ls if l.in_year} or {(l.plan, l.person) for l in ls})


def _usual(per: Counter) -> tuple[int, int, float]:
    """The amount most lines have (of two as common, the higher), how many lines there are, and its share of them."""
    top, n = max(per, key=lambda a: (per[a], a)), sum(per.values())
    return top, n, per[top] / n


def _read(ls, code: str, clinician: str) -> Counter:
    """The amounts of the full-price lines a price is read on: a PA's on the PAs' lines, a physician's on every line not known to
    be a PA's (one that names nobody too), and where the price is not the clinician's ('any'), on all."""
    return Counter(l.per for l in ls if l.priced and l.code == code and (clinician == "any" or (l.clinician == "pa_np") == (clinician == "pa_np")))


def _near(a: int, b: int | None) -> bool:
    return bool(b) and abs(a - b) * 100 <= b        # within 1 percent: one price


@lru_cache(maxsize=None)
def tables() -> dict[str, list[dict]]:
    """Every imap_ table, a dict a row."""
    ls = lines()
    out: dict[str, list[dict]] = {t: [] for t in ("imap_plans", "imap_uses", "imap_lists", "imap_list_prices", "imap_cells", "imap_lines",
                                                  "imap_offices", "imap_items")}
    # --- the plans. The small ones of one insurer, line of business and price list are folded into one row. What is left under
    # 11 patients (tiny) finds no company at any further step: it has no row, and its lines count under plan_id ''
    small: dict[tuple, list] = defaultdict(list)
    held: list[tuple[list, str]] = []
    for key, p in PLANS.items():
        if _patients([l for l in ls if l.plan == key]) >= MIN_PATIENTS:
            held.append(([key], ""))
        else:
            small[(p.insurer, p.lob, p.price_list)].append(key)
    held += [(keys, "list") for keys in small.values() if _patients([l for l in ls if l.plan in keys]) >= MIN_PATIENTS]
    rowed = [k for keys, _fold in held for k in keys]
    held.append(([k for k in PLANS if k not in rowed], "none"))
    lists = list(dict.fromkeys(PLANS[k].price_list for k in rowed if PLANS[k].list_id))
    prices = _list_prices(lists)
    out["imap_list_prices"] = prices
    offices = {o: i for i, o in enumerate(OFFICES, 1)}
    out["imap_offices"] = [{"office_id": i, "name": OFFICES[o][0], "state": OFFICES[o][1]} for o, i in offices.items()]

    for keys, fold in held:
        p, own = PLANS[keys[0]], [l for l in ls if l.plan in keys]
        plan = "" if fold == "none" else plan_id(keys[0])
        for use in dict.fromkeys(l.use for l in own):
            of, year = [l for l in own if l.use == use], [l for l in own if l.use == use and l.in_year]
            out["imap_uses"].append({
                "plan_id": plan, "use": use, "lines": len(of), "paid_cents": sum(l.paid for l in of), "year_lines": len(year),
                "year_charge_cents": sum(l.charge for l in year), "year_allowed_cents": sum(l.allowed or 0 for l in year),
                "year_paid_cents": sum(l.paid for l in year), "year_patient_cents": sum(l.patient for l in year)})
        if not plan:
            continue
        name = f"Small plans of {p.insurer}, {p.lob}" if fold else p.name
        by_name: dict[str, set] = defaultdict(set)
        for l in own:
            by_name[PLANS[l.plan].payer].add((l.plan, l.person))
        months = sorted(l.paid_on[:7] for l in own)
        out["imap_plans"].append({
            "plan_id": plan, "insurer_id": _id("insurer", p.insurer), "insurer": p.insurer, "lob": p.lob, "kind": p.kind,
            "negotiable": p.negotiable, "ptype": None if fold else p.ptype, "name": name, "short_name": name if fold else p.short,
            "payer_names": json.dumps([] if fold else [n for n, who in by_name.items() if len(who) >= MIN_PATIENTS]),
            "list_id": p.list_id, "fold": fold, "folded": len(keys) if fold else 0, "patients": _patients(own),
            "first_month": months[0], "last_month": months[-1],         # of its payments
            # the plan whatever price list it is on: what a person says of it goes by this
            "plan_key": None if fold else _id("plan_key", p.insurer, p.lob, p.ptype, _product(p), p.price_list, None)})
        for cell, behind in _cells(own, p.price_list, prices):
            cell.update(cell_id=len(out["imap_cells"]) + 1, plan_id=plan)
            out["imap_cells"].append(cell)
            out["imap_lines"] += [{"cell_id": cell["cell_id"], "year": l.served[:4], "per_cents": l.per, "line_key": line_key(l),
                                   "priced": int(l.priced), "npi": PEOPLE[l.who].npi if l.who else None, "office_id": offices.get(l.office),
                                   "day": l.served, "units": l.units, "charge_cents": l.charge, "beside": 0}
                                  for l in behind]
    # --- the price lists a plan's row names (one that only plans too small to name are paid by is not listed)
    for name in lists:
        out["imap_lists"].append({"list_id": _id("list", name), "base": name, "name": name, "apart": 0,
                                  "plans": sum(r["list_id"] == _id("list", name) for r in out["imap_plans"])})
    out["imap_items"] = [{"finding_id": f["finding_id"], "plan_id": plan_id("maple") if f["line_key"] else None, "list_id": _id("list", "Aetna"),
                          "code": f["procedure_code"], "signal": f["signal"]} for f in findings()]
    return out


def moves() -> list[dict]:
    """imap_moves, of the part insurer_moves: each change of a code row's price, the step from last year's price or that inside its year (nobody's
    price moves inside the year before). BIRCH PPO, which paid nothing for the code last year, saw no step. What the year's services come to at the
    price since, less what they do at the one before. The one plan whose price moves inside a year is the only one on its price list: the list's own
    price moves with it."""
    out = []
    for c in tables()["imap_cells"]:
        month, was, now, last, year = (c[k] for k in ("moved_month", "moved_from_cents", "price_cents", "last_cents", "price_year"))
        early = [l for l in _behind(c, year) if l.served[:7] < (month or "9")]
        since, steps = [l for l in _behind(c, year) if l not in early], []
        if last and not _near(was or now, last) and (before := _behind(c, str(int(year) - 1))):
            steps.append((f"{year}-01", 0, f"{year}-01-01", last, was or now, len(before), len(early), None))
        if month:
            steps.append((month, 1, min(l.served for l in since), was, now, len(early), len(since), month))
        out += [dict(zip(("month", "inside", "day", "before_cents", "now_cents", "lines_before", "lines_now", "list_month"), s), cell_id=c["cell_id"],
                     year_cents=_cents(_today(c) * (s[4] - s[3]), now)) for s in steps]
    return out


def at_two_plans(conn) -> None:
    """For what tells one change at two plans of a price list: as if BIRCH PPO had paid for nine visits of 99214 last year too, at the list's $95.00."""
    (birch,) = [c["cell_id"] for c in tables()["imap_cells"] if (c["plan_id"], c["code"]) == (plan_id("birch"), "99214")]
    (maples,) = [m for m in moves() if not m["inside"]]
    _insert(conn, "imap_moves", [maples | {"cell_id": birch, "lines_before": 9, "lines_now": 11, "year_cents": 11 * 500}])


def _product(p: Plan) -> str | None:
    """The part of a plan's ids that is its contract class."""
    return "c" + hashlib.sha256(f"c|{p.cls}".encode()).hexdigest()[:8] if p.cls else None


def plan_id(key: str) -> str:
    """The id of a plan's row: its own, or that of the fold which holds it. '' where it has none."""
    p = PLANS[key]
    if key in ("cigna_pos", "cigna_hmo"):
        return _id("plan", p.insurer, p.lob, None, None, p.price_list, "list")
    return "" if key == "tiny" else _id("plan", p.insurer, p.lob, p.ptype, _product(p), p.price_list, "")


def insurer_id(key: str) -> str:
    return _id("insurer", PLANS[key].insurer)


def _list_prices(lists) -> list[dict]:
    """Detection's own record of each price list (det.yard), without the lines that were taken back: every service year and code with 5
    full-price lines or more."""
    out = []
    ls = [l for l in lines() if l.priced]
    for name, year, code in sorted({(PLANS[l.plan].price_list, l.served[:4], l.code) for l in ls}):
        year_of = [l for l in ls if PLANS[l.plan].price_list == name and l.served[:4] == year]
        on = [l for l in year_of if l.code == code]
        if name not in lists or len(on) < FEW_LINES:
            continue
        by_clinician = CODES[code][2]
        per = _read(on, code, "physician" if by_clinician else "any")
        usual, n, share = _usual(per)
        pa, pays_pa, how, pa_cents = _read(on, code, "pa_np"), any(l.clinician == "pa_np" for l in year_of), "", None
        if by_clinician and sum(pa.values()) >= FEW_LINES:
            pa_cents, how = _usual(pa)[0], "; the payer's PA/NP amount for it, 85% of that"
        elif by_clinician and (pays_pa or name.startswith("Medicare ")):
            pa_cents = _cents(usual * 85, 100)
            how = f"; at the PA/NP 85 percent {'this payer pays on its other codes' if pays_pa else 'Medicare pays'}"
        out.append({"list_id": _id("list", name), "year": year, "code": code, "part": "", "place": "office", "price_cents": usual, "lines": n,
                    "share": round(share, 4), "lines_all": len(on), "middle_cents": sorted(per.elements())[(n - 1) // 2],
                    "pa_np_cents": pa_cents, "pa_np_how": how})
    return out


def _list_price(prices, name: str, year: str, code: str, clinician: str) -> tuple | None:
    """What a price list pays: (cents, the lines behind it, their share), where 20 lines or more and 60 percent of them say so."""
    for r in prices if (name, year, code) not in {(PLANS[k].price_list, y, c) for k, y, c in MOVED} else ():
        if (r["list_id"], r["year"], r["code"]) == (_id("list", name), year, code) and r["lines"] >= PRICE_LINES and r["share"] >= PRICE_SHARE:
            cents = r["pa_np_cents"] if clinician == "pa_np" else r["price_cents"]
            return (cents, r["lines"], r["share"]) if cents else None
    return None


def _change_of(own, code: str, year: str) -> tuple[str, int | None]:
    """(The month since which a plan's price is another one, what it was before): ('', None) where it did not move inside the year."""
    return MOVED.get((own[0].plan, year, code), ("", None))


def _price(own, name: str, prices, code: str, clinician: str, year: str) -> tuple:
    """A plan's price for one year of service, by the steps of the design's 3.3: (where it is from, cents, lines, share). Where it moved
    inside the year, the payments since say it."""
    per = _read([l for l in own if l.served[:4] == year and l.served[:7] >= _change_of(own, code, year)[0]], code, clinician)
    usual, n, share = _usual(per) if per else (None, 0, None)
    if n >= PRICE_LINES:
        return ("plan", usual, n, share) if share >= PRICE_SHARE else ("differ", None, n, None)
    listed = _list_price(prices, name, year, code, clinician)
    if listed and 2 * sum(k for a, k in per.items() if _near(a, listed[0])) >= n:
        return ("list", *listed)
    return ("few", usual, n, share) if n >= FEW_LINES else ("none", None, n, None)


def _cells(own, name: str, prices):
    """The code rows of a plan or a fold, each with the lines behind it: those of the year's money and those a price is read on."""
    for code, (_charge, _family, by_clinician) in CODES.items():
        those = [l for l in own if l.code == code and (l.use in YEAR_USES or l.priced)]
        kinds = ("physician", "pa_np") if by_clinician else ("any",)
        price = {(k, y): _price(own, name, prices, code, k, y) for k in kinds for y in (NEWEST, LAST)}
        rows: dict[str, list] = {k: [] for k in (*kinds, "unnamed")}
        for l in those:         # a line that names nobody joins the row whose price it was paid
            told = {k: p for k in kinds if (p := price[k, l.served[:4]])[0] in COMPARED or p[0] == "few" and 10 * p[3] >= 6}
            month, was = _change_of(own, code, l.served[:4])
            joins = [k for k, p in told.items() if _near(l.per, was if l.served[:7] < month else p[1])]
            rows[l.clinician if l.clinician != "unnamed" else joins[0] if joins else "unnamed"].append(l)
        for k, behind in rows.items():
            if not behind:
                continue
            by_year = {y: price.get((k, y), ("none", None, len(behind), None)) for y in (NEWEST, LAST)}
            # the newest year of service, or the one before where the newest has too few payments and that one has a price
            year = next((y for y, r in by_year.items() if r[0] not in ("few", "none")), next((y for y, r in by_year.items() if r[0] == "few"), None))
            source, cents, n, share = by_year[year or NEWEST]
            before = str(int(year) - 1) if year else ""
            listed, listed_before = ((_list_price(prices, name, y, code, k) or (None,))[0] for y in (year, before))
            last = by_year[before][1] if source == "plan" and by_year.get(before, ("",))[0] == "plan" else listed_before if source == "list" else None
            money = [l for l in behind if l.in_year and l.use in YEAR_USES]
            # Medicare's fee is each state's by how many of the row's lines were seen there: those of the year's money, and with
            # none those a price was read on. A line whose office is not known takes the mix of the others
            seen = Counter(OFFICES[l.office][1] for l in (money or behind) if l.office)
            fee = {y: _fee(y, code, k, seen) for y in (year, before, str(int(year) + 1) if year else "")}
            # the people whose full-price payments of that year say the price: the plan's own, or for a list's price every plan's on it
            month, was = _change_of(own, code, year or "")
            said_by = {(l.plan, l.person) for l in (own if source != "list" else lines()) if l.priced and l.code == code and l.served[:4] == year
                       and l.served[:7] >= month
                       and (k == "any" or (l.clinician == "pa_np") == (k == "pa_np")) and (source != "list" or PLANS[l.plan].price_list == name)}
            yield {"code": code, "part": "", "place": "office", "clinician": k, "group_name": "drugs" if code in DRUGS else "services",
                   "year_lines": len(money), "year_units": sum(l.units for l in money), "year_charge_cents": sum(l.charge for l in money),
                   "year_allowed_cents": sum(l.allowed for l in money), "year_paid_cents": sum(l.paid for l in money),
                   "year_older_cents": sum(l.allowed for l in money if year and int(l.served[:4]) < int(year)),
                   "year_patient_cents": sum(l.patient for l in money), "price_year": year, "price_cents": cents, "price_from": source,
                   "price_lines": n, "price_share": round(share, 4) if share else None, "list_cents": listed, "last_cents": last,
                   "last_list_cents": listed_before, "medicare_cents": fee[year], "medicare_last_cents": fee[before],
                   "medicare_next_cents": list(fee.values())[-1], "medicare_from": "published" if fee[year] else None,
                   "few_patients": int(_patients(behind) < MIN_PATIENTS or bool(cents) and len(said_by) < MIN_PATIENTS),
                   # a physician's, on a PA's row too, in every year there is a fee for
                   "medicare_years": json.dumps({y: _fee(y, code, "physician", seen) for y in ("2025", "2026", "2027")
                                                 if year and _fee(y, code, "physician", seen)}),
                   "moved_month": month or None, "moved_from_cents": was,
                   "year_moved_cents": _cents(was_paid * cents, was) - was_paid if (was_paid := sum(
                       l.allowed for l in money if l.served[:4] == year and l.served[:7] < month)) else 0}, behind


def _fee(year: str | None, code: str, clinician: str, seen: Counter) -> int | None:
    """Medicare's published fee for a clinician's own office, 85 percent of it for a PA or NP, to the cent in each state."""
    fees = {s: medicare_amount(year or "", s, code) for s in seen}
    if not fees or None in fees.values():
        return None
    return _cents(sum(n * (_cents(fees[s] * 85, 100) if clinician == "pa_np" else fees[s]) for s, n in seen.items()), sum(seen.values()))


def findings() -> list[dict]:
    """The items detection makes of this practice that the map lists: three short payments of maple's (a person has sent an
    appeal for the last one since, so it waits for an answer), and the question whether Aetna's contract is too low."""
    out = []
    for i, l in enumerate(l for l in lines() if l.special == "short"):
        out.append({"finding_id": hashlib.sha256(f"short {l.claim}".encode()).hexdigest()[:24], "signal": "UNDERPAID_VS_OWN_RATE",
                    "title": SHORT_TITLE, "line_key": line_key(l), "claim_key": f"claim-{line_key(l)}",
                    "patient_control_number": claim_id(l.claim), "payer_group": "Aetna",
                    "year": NEWEST, "procedure_code": l.code, "expected_cents": 7200, "shortfall_cents": 7200 - l.allowed, "appeal_deadline": DUE,
                    "status": "appealed" if i == 2 else "open", "work_state": "waiting" if i == 2 else "work_now", "stale": 0})
    n = sum(l.priced and l.clinician == "physician" and l.code == "99213" and l.served[:4] == NEWEST and PLANS[l.plan].price_list == "Aetna"
            for l in lines())
    fee = medicare_amount(NEWEST, "KY", "99213")
    out.append(dict.fromkeys(out[0], None) | {
        "finding_id": hashlib.sha256(b"contract 99213").hexdigest()[:24], "signal": "CONTRACT_RATE_GAP", "payer_group": "Aetna", "year": NEWEST,
        "title": f"Aetna pays 99213 at {7200 / fee:.0%} of Medicare (2026, physician, {n} lines)", "procedure_code": "99213",
        "expected_cents": fee, "shortfall_cents": (fee - 7200) * n, "status": "open", "work_state": "work_now", "stale": 0})
    return out


# =============================================================================================================== the answers
# What each request answers with, worked out from the rows above by the design's 3.7 to 3.9 (the fields: insurer_map.SHAPES).
# The words are the page's own, written here once more, so that a changed sentence is seen by a test
USE_WORDS = {
    "orphan": "The remittance it came on is not on file", "no_code": "No procedure code",
    "reversal": "The insurer's own entry taking money back", "second": "Answered as a second insurer", "other": "Another claim status",
    "replaced": "Taken back later, or answered again", "patient": "Allowed, all of it the patient's share",
    "nothing": "Denied, or nothing paid", "no_allowed": "Paid, with no allowed amount given", "full": "Paid at its full price",
    "special": "Paid at a reduced or special share"}
NO_ALLOWED, FEW = "Its remittances give no allowed amount, so its prices cannot be read", "Too few payments to tell its prices"
HALF = "Less than half of its services could be compared"
BY_LAW = {"no": "Set by the government", "rarely": "Its contract seldom goes above the state's list"}
OWN_CHARGE = "Compared with your own charge, which is lower: raise your fee first"
NOT_BUILT = "The insurer map is made by the next analysis. Press Sync and analyse now on the Data tab."
ON_SERVER = "The insurer map is on the practice's server site."
BEHIND = "Figures of Dec 11. The newer analysis of Dec 12 is not in them: the last build stopped (ValueError)."
UNKNOWN_PLAN = "This plan is not in the newest figures. Go back to all insurers."
NO_CHOICE = "This address asks for something the page does not have. Go back to all insurers."
REFUSED = {      # the owner's password, as api.require_owner refuses
    "locked": (403, "These figures open with the owner's password."), "wrong": (403, "That is not the owner's password."),
    "blocked": (429, "Too many wrong tries at the owner's password from this address. Wait ten minutes."),
    "unusable": (503, "The provider figures are switched off: the owner's password cannot be used as it is set. The setup page says why.")}
MEDICARE = ("medicare", 100, None)      # a comparison: its kind, the percent of Medicare's fee, the plan compared with


def answer(address: str, state: str = "built") -> tuple[int, dict]:
    """(status, body) of a request, as its page sends it. `state`: built; behind (a newer analysis whose build stopped);
    not_built; serverless; or how the owner's password is refused (REFUSED)."""
    if state in REFUSED:
        return REFUSED[state][0], {"detail": REFUSED[state][1]}
    head = dict.fromkeys(("message", "built_at", "months", "price_year", "behind", "against"))
    if state in ("not_built", "serverless"):
        return 200, {"ready": False, **head, "message": NOT_BUILT if state == "not_built" else ON_SERVER}
    path, _q, query = address.partition("?")
    ask = dict(parse_qsl(query, keep_blank_values=True))
    kind, pct, other = ask.get("against", "medicare"), ask.get("pct", "100"), ask.get("with")
    choices = {"against": ("medicare", "others", "plan"), "show": ("negotiable", "government", "all"), "part": ("", "26", "TC"),
               "place": ("office", "facility", "center"), "clinician": ("physician", "pa_np", "any", "unnamed")}
    needs = {"plan": ("plan",), "code": ("code",), "who": ("plan", "code"), "lines": ("plan", "code"),
             "sheet": ("insurer" if "insurer" in ask else "plan",)}.get(path.rpartition("/")[2], ()) + (("with",) if kind == "plan" else ())
    if any(ask.get(k, of[0]) not in of for k, of in choices.items()) or not all(ask.get(k) for k in needs) \
            or not (pct.isdigit() and 50 <= int(pct) <= 300) or not all(ask.get(k, "1").isdigit() for k in ("year", "amount", "page")):
        return 400, {"detail": NO_CHOICE}
    plans = {r["plan_id"]: r for r in tables()["imap_plans"]}
    if any(i not in plans for i in (ask.get("plan", MAPLE), other if kind == "plan" else MAPLE)) \
            or ask.get("insurer", insurer_id("maple")) not in {r["insurer_id"] for r in plans.values()}:
        return 404, {"detail": UNKNOWN_PLAN}
    base = (kind, int(pct), other)
    words = {"medicare": "Medicare's fee" if pct == "100" else f"{pct}% of Medicare's fee", "others": "your other insurers",
             "plan": plans[other]["name"] if other in plans else ""}[kind]
    body = {"/api/insurers": _list, "/api/insurers/plan": _plan, "/api/insurers/code": _code, "/api/insurers/who": _who,
            "/api/insurers/lines": _line_list, "/api/insurers/sheet": _sheet}[path](ask, base)
    against = None if path.endswith(("/who", "/lines")) else {
        "kind": kind, "pct": int(pct) / 100 if kind == "medicare" else None, "plan_id": other if kind == "plan" else None, "words": words}
    head |= {"built_at": BUILT_AT, "months": {"from": MONTHS[0], "to": MONTHS[1], "n": 12}, "price_year": NEWEST, "against": against}
    if state == "behind":
        head |= {"message": BEHIND, "behind": {"map_run": RUN, "newest_run": NEWER_RUN}}
    return 200, _public({"ready": True, **head, **body})


def _public(v):
    """Without the figures kept for a sum only (their names begin with '_')."""
    if isinstance(v, dict):
        return {k: _public(x) for k, x in v.items() if not k.startswith("_")}
    return [_public(x) for x in v] if isinstance(v, list) else v


def _share(n, d) -> float | None:
    return round(n / d, 4) if d else None


def _cells_of(plan: str, group: str = "services") -> list[dict]:
    return [c for c in tables()["imap_cells"] if c["plan_id"] == plan and (c["group_name"] == "services") == (group == "services")]


def _told(c: dict) -> bool:
    """Whether its payments tell a row's price: 20 of them, its price list's, or 5 and more of which 60 percent agree."""
    return c["price_from"] in COMPARED or c["price_from"] == "few" and 10 * c["price_share"] >= 6


def _same_service(c: dict, plan: str) -> list[dict]:
    return [x for x in tables()["imap_cells"] if x["plan_id"] == plan and all(x[k] == c[k] for k in ("code", "part", "place", "clinician"))]


def _others(c: dict) -> tuple[int | None, int]:
    """(The middle price of the other insurers of its kind, how many have one): each insurer once, at the plan it allowed the
    most on for this service; of an even number the lower of the two, and none under three."""
    plans = {r["plan_id"]: r for r in tables()["imap_plans"]}
    mine, best = plans[c["plan_id"]], {}
    for plan, p in plans.items():
        for x in _same_service(c, plan):
            if p["insurer_id"] != mine["insurer_id"] and p["kind"] == mine["kind"] and _told(x):
                best[p["insurer_id"]] = max(best.get(p["insurer_id"], (-1, 0)), (x["year_allowed_cents"], x["price_cents"]))
    prices = sorted(price for _allowed, price in best.values())
    return (prices[(len(prices) - 1) // 2] if len(prices) >= OTHERS_MIN else None), len(prices)


def _held_to(c: dict, base: tuple) -> tuple[int | None, bool]:
    """The price a code row is compared with, and whether that is the practice's own average charge, which no payer goes above (an
    average under what the plan already pays holds nothing down)."""
    kind, pct, other = base
    price, fee = c["price_cents"], c["medicare_cents"]
    # (a price under a quarter of Medicare's fee or over four times it is another thing: none is here)
    if c["group_name"] != "services" or not _told(c) or (fee and not fee <= 4 * price <= 16 * fee):
        return None, False
    if kind == "plan":
        q = next((x["price_cents"] for x in _same_service(c, other) if _told(x)), None)
    else:
        q = _others(c)[0] if kind == "others" else _cents(fee * pct, 100) if fee else None
    charge = _cents(c["year_charge_cents"], c["year_units"]) if c["year_units"] else q
    return ((charge, True) if price < charge < q else (price, True) if charge <= price < q else (q, False)) if q else (None, False)


def _today(c: dict) -> int:
    """What a row's services are allowed at the price now: what an older price allowed in the year is worth this much of it."""
    now, last, older = c["price_cents"], c["last_cents"], c["year_older_cents"]
    return c["year_allowed_cents"] + (_cents(older * now, last) - older if older and last and now else 0) + c["year_moved_cents"]


def _gain(c: dict, base: tuple) -> int | None:
    q = _held_to(c, base)[0]
    return _cents(_today(c) * (q - c["price_cents"]), c["price_cents"]) if q else None


def _moved(cells: list[dict]) -> tuple[float | None, float | None]:
    """What the rows with a price in both years allowed, over what they would have at last year's; and what Medicare's fee did on
    the same rows. Nothing where those rows are under half of the services' money."""
    now = [c for c in cells if (c["price_from"] in COMPARED or c["moved_month"]) and c["last_cents"] and c["year_allowed_cents"]]
    if 2 * sum(c["year_allowed_cents"] for c in now) < sum(c["year_allowed_cents"] for c in cells):
        return None, None
    fee = [c for c in now if c["medicare_cents"] and c["medicare_last_cents"]]

    def change(rows, last, price):
        return _share(sum(c["year_allowed_cents"] for c in rows), sum(_cents(c["year_allowed_cents"] * c[last], c[price]) for c in rows))
    moved, medicare = change(now, "last_cents", "price_cents"), change(fee, "medicare_last_cents", "medicare_cents")
    return moved and round(moved - 1, 4), medicare and round(medicare - 1, 4)


def _all_allowed() -> int:
    return sum(r["year_allowed_cents"] for r in tables()["imap_uses"] if r["use"] in YEAR_USES)


def _plan_row(p: dict, base: tuple) -> dict:
    uses = {r["use"]: r for r in tables()["imap_uses"] if r["plan_id"] == p["plan_id"]}
    allowed, paid = (sum(uses[u][k] for u in YEAR_USES if u in uses) for k in ("year_allowed_cents", "year_paid_cents"))
    no_allowed = uses["no_allowed"]["year_paid_cents"] if "no_allowed" in uses else 0
    cells = _cells_of(p["plan_id"])
    services = sum(c["year_allowed_cents"] for c in cells)

    def held(b):        # the rows that can be compared, what they allowed, and at the prices now, and their gains; whether they are half of the services
        rows = [(c, _gain(c, b)) for c in cells if _gain(c, b) is not None]
        got = sum(c["year_allowed_cents"] for c, _g in rows)
        return [c for c, _g in rows], got, sum(_today(c) for c, _g in rows), [g for _c, g in rows], bool(services) and 2 * got >= services
    those, compared, today, gains, enough = held(base)
    _those, o_compared, o_today, o_gains, o_enough = held(("others", 100, None))
    shown = enough and p["negotiable"] == "yes"
    too_few = sum(c["year_allowed_cents"] for c in cells if c["price_from"] in ("few", "none") and not _told(c))
    note = NO_ALLOWED if no_allowed and not allowed else None if not services else BY_LAW.get(p["negotiable"]) if enough \
        else FEW if 2 * too_few >= services - compared else HALF
    change, medicare = _moved(cells)
    now, waiting = ([i for i in _items(p["plan_id"]) if i["state"] == s] for s in ("work_now", "waiting"))
    return {
        **{k: p[k] for k in ("plan_id", "insurer_id", "name", "insurer", "lob", "kind", "negotiable", "ptype", "list_id")},
        "own_name": None, "app_name": p["name"],        # (nobody has named a plan here: tests/test_insurer_names.py does)
        "list_name": _list_name(p["list_id"]),
        **{k: p[k] for k in ("fold", "folded", "patients")},
        "year_allowed_cents": allowed, "year_paid_cents": paid, "no_allowed_cents": no_allowed, "share": round(allowed / _all_allowed(), 4),
        "compared_cents": compared, "compared_share": _share(compared, services), **_on(those if enough else []),
        "pct": _share(today, today + sum(gains)) if enough else None,
        "others_pct": _share(o_today, o_today + sum(o_gains)) if o_enough else None,
        "others_n": max(_others(c)[1] for c in cells if _held_to(c, ("others", 100, None))[0]) if o_enough else None,
        "change": change, "medicare_change": medicare if change is not None else None,
        "gain_cents": sum(gains) if shown else None, "below_cents": sum(g for g in gains if g > 0) if shown else None,
        "above_cents": sum(g for g in gains if g < 0) if shown else None,
        "insurer_part_cents": _cents(sum(gains) * sum(c["year_paid_cents"] for c in those), compared) if shown else None,
        "at_charge_n": sum(_held_to(c, base)[1] for c in those) if enough else 0,
        "open_n": len(now), "open_cents": sum(i["cents"] for i in now), "waiting_n": len(waiting), "note": note,
        "_services": services, "_those": those, "_today": (today, sum(gains)), "_others": (o_today, sum(o_gains), o_compared)}


def _on(cells: list[dict]) -> dict:
    """What a percent rests on: the codes of its rows, the code where they are all of one, and the months' payments."""
    of = sorted({c["code"] for c in cells})
    return {"compared_codes": len(of), "compared_code": of[0] if len(of) == 1 else None, "compared_lines": sum(c["year_lines"] for c in cells)}


def _total(rows: list[dict], *fields: str) -> dict:
    """Each field added up; null where no row has one."""
    return {f: sum(r[f] or 0 for r in rows) if any(r[f] is not None for r in rows) else None for f in fields}


def _insurer_row(rows: list[dict]) -> dict:
    """An insurer: the sums of its plans shown."""
    services = sum(r["_services"] for r in rows)
    pct, o_pct = [r for r in rows if r["pct"] is not None], [r for r in rows if r["others_pct"] is not None]
    compared, (today, gain) = sum(r["compared_cents"] for r in pct), (sum(r["_today"][i] for r in pct) for i in (0, 1))
    o_today, o_gain, o_compared = (sum(r["_others"][i] for r in o_pct) for i in (0, 1, 2))
    change, medicare = _moved([c for r in rows for c in _cells_of(r["plan_id"])])
    allowed, notes = sum(r["year_allowed_cents"] for r in rows), {r["note"] for r in rows}
    return {"insurer_id": rows[0]["insurer_id"], "name": rows[0]["insurer"], "plans": rows, "year_allowed_cents": allowed,
            **_total(rows, "year_paid_cents", "no_allowed_cents"), "share": round(allowed / _all_allowed(), 4),
            "compared_cents": compared, "compared_share": _share(compared, services),
            **_on([c for r in pct for c in r["_those"]] if services and 2 * compared >= services else []),
            "pct": _share(today, today + gain) if services and 2 * compared >= services else None,
            "others_pct": _share(o_today, o_today + o_gain) if services and 2 * o_compared >= services else None,
            "others_n": max(r["others_n"] for r in o_pct) if services and 2 * o_compared >= services else None,
            "change": change, "medicare_change": medicare,
            **_total(rows, "gain_cents", "below_cents", "above_cents", "insurer_part_cents", "at_charge_n", "open_n", "open_cents", "waiting_n"),
            "note": notes.pop() if len(notes) == 1 else None}


def _list(ask: dict, base: tuple) -> dict:
    show, t = ask.get("show", "negotiable"), tables()
    rows = sorted((_plan_row(p, base) for p in t["imap_plans"]), key=lambda r: (-r["year_allowed_cents"], -r["no_allowed_cents"], r["name"]))
    paid = [r for r in rows if r["year_allowed_cents"] or r["no_allowed_cents"]]
    shown: dict[str, list] = {}
    for r in paid:
        if show == "all" or (r["negotiable"] == "yes") == (show == "negotiable"):
            shown.setdefault(r["insurer_id"], []).append(r)
    insurers = sorted(map(_insurer_row, shown.values()), key=lambda r: (-r["year_allowed_cents"], -r["no_allowed_cents"], r["name"]))
    # where to start: an insurer's plans of one kind together where they have a percent, else each of its plans that has one
    contracts: dict[tuple, list] = {}
    for r in paid:
        if r["negotiable"] == "yes":
            contracts.setdefault((r["insurer_id"], r["kind"]), []).append(r)
    can = [(row, rs) for rs in contracts.values() for row, rs in
           ([(_insurer_row(rs), rs)] if _insurer_row(rs)["pct"] else [(r, [r]) for r in rs if r["pct"]])]
    lead = None
    if can:
        best, rs = max(can, key=lambda c: c[0]["gain_cents"])
        assert best["gain_cents"] > 0, "every invented comparison has a plan under it"
        one = max((r for r in rs if r["pct"] and not r["fold"]), key=lambda r: r["gain_cents"])
        lead = {"kind": "below", "insurer": one["insurer"], "payer_kind": one["kind"], "plans_n": len(rs), "pct": best["pct"],
                "gain_cents": best["gain_cents"], "insurer_part_cents": best["insurer_part_cents"], "at_charge_n": best["at_charge_n"],
                "unread_n": sum(_insurer_row(rs)["pct"] is None for rs in contracts.values()), "patient_part_cents": best["gain_cents"] - best["insurer_part_cents"], "insurer_id": one["insurer_id"],
                "plan_id": one["plan_id"], "name": one["name"], "plan_gain_cents": one["gain_cents"]}
    second = sorted(({"plan_id": r["plan_id"], "name": r["name"], "year_lines": u["year_lines"], "year_paid_cents": u["year_paid_cents"]}
                     for r in rows for u in t["imap_uses"] if (u["plan_id"], u["use"]) == (r["plan_id"], "second") and u["year_paid_cents"]),
                    key=lambda r: (-r["year_paid_cents"], r["name"]))
    last = {p["plan_id"]: p["last_month"] for p in t["imap_plans"]}
    quiet = [{"plan_id": r["plan_id"], "name": r["name"], "patients": r["patients"], "last_month": last[r["plan_id"]]}
             for r in rows if r not in paid and r["plan_id"] not in {s["plan_id"] for s in second}]
    add = ("lines", "paid_cents", "year_lines", "year_charge_cents", "year_allowed_cents", "year_paid_cents", "year_patient_cents")
    uses = [{"use": u, "words": words, "in_year": u in YEAR_USES, **{k: sum(r[k] for r in t["imap_uses"] if r["use"] == u) for k in add}}
            for u, words in USE_WORDS.items()]
    small, twice = [r for r in t["imap_uses"] if not r["plan_id"]], sent_twice()
    return {"show": show, "lead": lead, "insurers": insurers,
            "together": {"year_allowed_cents": 0, "at_charge_n": 0, "open_n": 0, "open_cents": 0, "waiting_n": 0,
                         "share": round(sum(r["year_allowed_cents"] for r in insurers) / _all_allowed(), 4),
                         **_total(insurers, "year_allowed_cents", "gain_cents", "insurer_part_cents", "at_charge_n", "open_n", "open_cents", "waiting_n")},
            "quiet": sorted(quiet, key=lambda r: r["last_month"], reverse=True), "second": second,
            "accounting": {"uses": uses, "lines": sum(u["lines"] for u in uses), "paid_cents": sum(u["paid_cents"] for u in uses),
                           "small_lines": sum(r["lines"] for r in small), "small_paid_cents": sum(r["paid_cents"] for r in small),
                           "copies_lines": len(twice), "copies_paid_cents": sum(l.paid for l in twice),
                           "claims_beyond_n": 0, "claims_beyond_cents": 0}}         # (every claim here is paid what its lines are)


def sent_twice() -> list[Line]:
    """The lines of the one remittance that came twice: the store keeps both, and one of the two stands."""
    return [l for l in lines() if l.plan == "tiny" and l.paid_on == "2026-02-10"]


# ----------------------------------------------------------------------------------------------------------------- one plan
def _family(code: str) -> str:
    return (CODES | NEVER_BILLED)[code][1]


def _service(c: dict) -> dict:
    return {"code": c["code"], "family": _family(c["code"]), "part": c["part"], "place": c["place"], "clinician": c["clinician"]}


def _behind(c: dict, year: str | None) -> list[Line]:
    """The full-price lines of a code row, of one year of service."""
    keys = {r["line_key"] for r in tables()["imap_lines"] if r["cell_id"] == c["cell_id"] and r["priced"] and r["year"] == year}
    return [l for l in lines() if line_key(l) in keys]


def _amounts(ls: list[Line]) -> list[dict]:
    per: dict[int, list] = defaultdict(list)
    for l in ls:
        per[l.per].append(l.served[:7])
    return [{"per_cents": a, "lines": len(m), "from": min(m), "to": max(m)} for a, m in sorted(per.items(), key=lambda x: (-len(x[1]), -x[0]))][:8]


def _spread_amounts(c: dict) -> dict | None:
    """What a row with no one price was paid. The middle half: a quarter of its lines, rounded down, left out at each end."""
    if c["price_from"] != "differ":
        return None
    per = sorted(l.per for l in _behind(c, c["price_year"]))
    return {"n": len(set(per)), "middle_from_cents": per[len(per) // 4], "middle_to_cents": per[-1 - len(per) // 4],
            "rows": _amounts(_behind(c, c["price_year"]))}


def _code_row(c: dict, p: dict, base: tuple, most: set) -> dict:
    (q, at_charge), (others, others_n) = _held_to(c, base), _others(c)
    return {**_service(c), "group": c["group_name"], "units": c["year_units"], "allowed_cents": c["year_allowed_cents"],
            "most_money": c["cell_id"] in most, **{k: c[k] for k in ("price_cents", "price_from", "price_year", "price_lines", "price_share",
                                                                    "list_cents", "last_cents", "moved_month", "moved_from_cents")},
            "change": round(c["price_cents"] / c["last_cents"] - 1, 4) if c["last_cents"] else None,
            **{k: c[k] for k in ("medicare_cents", "medicare_next_cents", "medicare_from")}, "against_cents": q,
            "pct": _share(c["price_cents"], q) if q else None, "others_cents": others, "others_n": others_n,
            "gain_cents": _gain(c, base) if p["negotiable"] == "yes" else None, "at_charge": at_charge, "few_patients": bool(c["few_patients"]),
            "amounts": _spread_amounts(c), "note": OWN_CHARGE if at_charge else None,
            # (no contract is on file here: tests/test_contracts.py gives this practice some)
            "contract_cents": None, "contract_until": None, "contract_held_cents": None, "contract_lines": 0, "contract_under_n": 0, "contract_short_cents": 0}


def _items(plan: str = "", price_list: str = "") -> list[dict]:
    """The open items of a plan, or the questions of a price list, as findings holds them: Work now first, the largest first."""
    ids = {i["finding_id"] for i in tables()["imap_items"] if (i["plan_id"] == plan if plan else not i["plan_id"] and i["list_id"] == price_list)}
    out = [{"finding_id": f["finding_id"], "title": f["title"], "code": f["procedure_code"], "state": f["work_state"], "cents": f["shortfall_cents"],
            "due": f["appeal_deadline"], "past_usual": False, "days_left": (date.fromisoformat(f["appeal_deadline"]) - date.fromisoformat(TODAY)).days
            if f["appeal_deadline"] else None} for f in findings() if f["finding_id"] in ids]
    return sorted(out, key=lambda i: (i["state"] != "work_now", -i["cents"], i["due"] or "9", i["finding_id"]))


def _by_allowed(cells: list[dict]) -> list[dict]:
    return sorted(cells, key=lambda c: -c["year_allowed_cents"])


def _plan(ask: dict, base: tuple) -> dict:
    p = next(r for r in tables()["imap_plans"] if r["plan_id"] == ask["plan"])
    cells = _by_allowed(_cells_of(p["plan_id"]))
    most, money = set(), 0
    for c in cells:             # the rows that make the first 90 percent of its services money
        if 10 * money < 9 * sum(x["year_allowed_cents"] for x in cells) and c["year_allowed_cents"]:
            most.add(c["cell_id"])
            money += c["year_allowed_cents"]
    rows = [_code_row(c, p, base, most) for c in cells]
    apart = [_code_row(c, p, base, most) for c in _by_allowed(_cells_of(p["plan_id"], "apart"))]
    changes = [{**_service(c), "allowed_cents": c["year_allowed_cents"], "price_year": c["price_year"], "last_cents": c["last_cents"],
                "price_cents": c["price_cents"],
                "change": round(c["price_cents"] / c["last_cents"] - 1, 4),
                "medicare_change": round(c["medicare_cents"] / c["medicare_last_cents"] - 1, 4) if c["medicare_last_cents"] else None}
               for c in cells if c["last_cents"] and abs(c["price_cents"] - c["last_cents"]) * 100 >= c["last_cents"]]
    codes: dict[str, dict] = {}         # each code once, at its row with the most money
    for c in cells:
        if _told(c) and c["medicare_from"] == "published":
            codes.setdefault(c["code"], c)
    pcts, of = sorted(c["price_cents"] / c["medicare_cents"] for c in codes.values()), {c["price_year"] for c in codes.values()}
    flat = len(pcts) >= 5 and pcts[int(0.9 * (len(pcts) - 1))] - pcts[int(0.1 * (len(pcts) - 1))] <= 0.04
    on_list = [_plan_row(r, base) for r in tables()["imap_plans"] if p["list_id"] and r["list_id"] == p["list_id"] and r is not p]
    return {"plan": _plan_row(p, base), "payer_names": json.loads(p["payer_names"]),
            "shares_with": [{"plan_id": r["plan_id"], "name": r["name"]} for r in _by_allowed(on_list)],
            "rows": sorted(rows, key=lambda r: (r["gain_cents"] is None, -(r["gain_cents"] or 0))), "apart": apart, "changes": changes, "cut": None,
            "spread": {"codes": len(pcts), "flat": round(pcts[(len(pcts) - 1) // 2], 4) if flat else None, "low": round(pcts[0], 4),
                       "high": round(pcts[-1], 4), "year": min(of) if len(of) == 1 else None} if pcts else None,
            "items": _items(p["plan_id"]), "questions": _items(price_list=p["list_id"]) if p["list_id"] else [], "contracts": []}


# ----------------------------------------------------------------------------------------------- one code at every insurer
def _at_one_price(cells: list[dict]) -> list[tuple[bool, list[dict]]]:
    """The rows of one service, those paid their price list's price together. A plan whose own payments say another price, or no
    one price, is alone (True), as is one on no list; few payments go with their list where the list has no price either, but not where
    its price moved: each plan's payments since are its own."""
    lists, out = {p["plan_id"]: p["list_id"] for p in tables()["imap_plans"]}, {}
    for c in _by_allowed(cells):
        own = not lists[c["plan_id"]] or c["price_from"] == "differ" or (
            c["price_from"] == "plan" or c["price_from"] == "few" and bool(c["list_cents"])) and not _near(c["price_cents"], c["list_cents"]) \
            or bool(c["moved_month"]) and not c["list_cents"]
        out.setdefault((c["cell_id"],) if own else (lists[c["plan_id"]], c["price_year"]), (own, []))[1].append(c)
    return list(out.values())


def _one_row(cells: list[dict]) -> dict:
    """One row for the plans at one price: a plan alone as its own page has it; several with their units and money added up, their
    price list's own price, and Medicare's fee by their units."""
    units, first = sum(c["year_units"] for c in cells), cells[0]
    row = {k: first[k] for k in ("price_cents", "price_from", "price_year", "price_lines", "price_share", "last_cents", "medicare_cents",
                                 "medicare_next_cents", "medicare_from", "moved_month", "moved_from_cents")}      # (no plan of several moved here)
    if len(cells) > 1 and first["price_year"]:
        listed = next(r for r in tables()["imap_list_prices"] if (r["list_id"], r["year"], r["code"]) == (
            _of(first)["list_id"], first["price_year"], first["code"]))
        row |= {"price_cents": first["list_cents"] or listed["price_cents"], "price_from": "list" if first["list_cents"] else "few",
                "price_lines": listed["lines"], "price_share": listed["share"], "last_cents": first["last_list_cents"],
                **{k: _cents(sum(c[k] * c["year_units"] for c in cells), units) if units and all(c[k] for c in cells) else first[k]
                   for k in ("medicare_cents", "medicare_next_cents")}}
    price, last, fee = row["price_cents"], row["last_cents"], row["medicare_cents"]
    return {**row, "units": units, "allowed_cents": sum(c["year_allowed_cents"] for c in cells),
            "change": round(price / last - 1, 4) if price and last else None,
            "pct": _share(price, fee) if _told(row) and fee else None,
            "few_patients": all(c["few_patients"] for c in cells)}      # (11 behind one of them are 11 behind them all)


def _of(c: dict) -> dict:
    return next(r for r in tables()["imap_plans"] if r["plan_id"] == c["plan_id"])


def _list_name(list_id: str | None) -> str | None:
    return next((r["name"] for r in tables()["imap_lists"] if r["list_id"] == list_id), None)


def _code(ask: dict, _base: tuple) -> dict:
    cells = [c for c in tables()["imap_cells"] if c["code"] == ask["code"]]
    ways: Counter = Counter()
    for c in cells:
        ways[c["part"], c["place"], c["clinician"]] += c["year_allowed_cents"]
    choices = sorted(ways, key=lambda w: (-ways[w], w))
    way = next((w for w in choices if all(ask.get(k, v) == v for k, v in zip(("part", "place", "clinician"), w))), (
        ask.get("part", ""), ask.get("place", "office"), ask.get("clinician", "physician" if (CODES | NEVER_BILLED)[ask["code"]][2] else "any")))
    rows = []
    for own, those in _at_one_price([c for c in cells if (c["part"], c["place"], c["clinician"]) == way]):
        p = _of(those[0])
        row = _one_row(those)
        del row["medicare_next_cents"]          # (only the meeting sheet says what Medicare's fee was the year after)
        rows.append({"list_id": p["list_id"], "name": p["name"] if own else _list_name(p["list_id"]), "insurer": p["insurer"],
                     "plans": [{"plan_id": c["plan_id"], "name": _of(c)["name"]} for c in those], **row, "amounts": _spread_amounts(those[0])})
    fees = {o["state"]: _fee(NEWEST, ask["code"], way[2], Counter([o["state"]])) for o in tables()["imap_offices"] if way[:2] == ("", "office")}
    return {**_service(dict(zip(("code", "part", "place", "clinician"), (ask["code"], *way)))),
            "choices": [{"part": w[0], "place": w[1], "clinician": w[2], "allowed_cents": ways[w]} for w in choices],
            "medicare": [{"state": s, "cents": fee} for s, fee in sorted(fees.items()) if fee], "no_state": False,
            "rows": sorted([r for r in rows if _told(r)], key=lambda r: (r["price_cents"], r["name"]))
            + sorted([r for r in rows if not _told(r)], key=lambda r: (-r["allowed_cents"], r["name"]))}


# ------------------------------------------------------------------------------------- clinicians by offices, and the lines
def _read_on(ask: dict) -> tuple[dict, list[dict], str, list[str]]:
    """What a request for clinicians or lines names: the plan, its code rows, the year of service, and the years with lines."""
    p = next(r for r in tables()["imap_plans"] if r["plan_id"] == ask["plan"])
    way = {"code": ask["code"], "part": ask.get("part", ""), "place": ask.get("place", "office"), "plan_id": p["plan_id"]}
    cells = [c for c in tables()["imap_cells"] if all(c[k] == v for k, v in way.items()) and ask.get("clinician", c["clinician"]) == c["clinician"]]
    ids = {c["cell_id"] for c in cells}
    years = sorted({r["year"] for r in tables()["imap_lines"] if r["cell_id"] in ids and r["priced"]}, reverse=True)
    return p, cells, ask.get("year") or max((c["price_year"] or "" for c in cells), default="") or (years or [NEWEST])[0], years


def _npi(l: Line) -> str:
    return PEOPLE[l.who].npi if l.who else "unattributed"


def _name(npi: str) -> str:
    return next((p.name for p in PEOPLE.values() if p.npi == npi), "No clinician named")


def _office(l: Line) -> str:
    return OFFICES[l.office][0] if l.office else ""


def _who(ask: dict, _base: tuple) -> dict:
    p, cells, year, years = _read_on(ask)
    behind = [l for c in cells for l in _behind(c, year)]
    prices: dict = dict.fromkeys(("physician", "pa_np", "any"))
    moved = {c["clinician"]: (c["moved_month"], c["moved_from_cents"]) for c in cells if c["moved_month"] and c["price_year"] == year}
    for c in cells:
        if _told(c) and c["clinician"] in prices:
            before = str(int(c["price_year"]) - 1)
            prices[c["clinician"]] = {c["price_year"]: c["price_cents"], before: c["last_cents"]}.get(year)
    seen = Counter(map(_office, behind))
    offices = sorted(seen, key=lambda o: (not o, -seen[o], o))
    rows = []
    for npi in {_npi(l) for l in behind}:
        kind = next((q.clinician for q in PEOPLE.values() if q.npi == npi), None)
        price = prices["any"] or prices.get(kind)
        there = [[l for l in behind if _npi(l) == npi and _office(l) == o] for o in offices]
        rows.append({"who": npi, "name": _name(npi), "clinician": kind,
                     "cells": [_who_cell(ls, price, p["plan_id"], *moved.get(kind, ("", None))) if ls else None for ls in there]})
    rank = {"physician": 0, "pa_np": 1, None: 2}
    return {"plan_id": p["plan_id"], "name": p["name"], "code": ask["code"], "family": _family(ask["code"]), "part": ask.get("part", ""),
            "place": ask.get("place", "office"), "year": year, "years": years, "prices": prices,
            "moved_month": min((month for month, _was in moved.values()), default=None), "offices": offices,
            "rows": sorted(rows, key=lambda r: (r["who"] == "unattributed", rank[r["clinician"]], r["name"])), "amounts": _amounts(behind)}


def _who_cell(ls: list[Line], price: int | None, plan: str, month: str, was: int | None) -> dict:
    since = [l for l in ls if l.served[:7] >= month]        # (a clinician with none since is held to the price before)
    at, price, until = (since, price, None) if since else (ls, was, month)
    usual, _n, _share_of = _usual(Counter(l.per for l in at))
    under = price - usual if price else 0
    keys = {f["finding_id"]: f["line_key"] for f in findings()}
    item = next((i["finding_id"] for i in _items(plan) if keys[i["finding_id"]] in map(line_key, ls)), None)
    short = under >= 100 and 100 * under >= 3 * price       # detect.short_enough: a dollar, and 3 percent
    return {"per_cents": usual, "lines": sum(l.per == usual for l in at), "all_lines": len(ls), "under_cents": under if short else None,
            "finding_id": item, "why": None, "until": until, "price_cents": price}


def _line_list(ask: dict, _base: tuple) -> dict:
    p, cells, year, _years = _read_on(ask)
    ls = [l for c in cells for l in _behind(c, year) if ask.get("who", _npi(l)) == _npi(l) and ask.get("office", _office(l)) == _office(l)
          and int(ask.get("amount", l.per)) == l.per]
    ls = sorted(sorted(ls, key=lambda l: bill(l.claim)), key=lambda l: l.served, reverse=True)
    page = int(ask.get("page", 1))
    return {"plan_id": p["plan_id"], "name": p["name"], "code": ask["code"], "family": _family(ask["code"]), "part": ask.get("part", ""),
            "place": ask.get("place", "office"), "clinician": ask.get("clinician"), "year": year,
            "per_cents": int(ask["amount"]) if "amount" in ask else None, "who": ask.get("who"),
            "who_name": _name(ask["who"]) if "who" in ask else None, "office": ask.get("office"), "lines": len(ls), "archived": 0, "page": page,
            "pages": max(1, -(-len(ls) // 100)), "rows": [
                {"bill": bill(l.claim), "service_date": l.served, "payment_date": l.paid_on, "clinician": _name(_npi(l)) if l.who else "", "office": _office(l),
                 "units": l.units, "charge_cents": l.charge, "allowed_cents": l.allowed, "paid_cents": l.paid, "patient_cents": l.patient,
                 "per_cents": l.per} for l in ls[100 * page - 100:100 * page]]}


# -------------------------------------------------------------------------------------------------------- the meeting sheet
def _sheet(ask: dict, _base: tuple) -> dict:
    plans = [p for p in tables()["imap_plans"]
             if ask.get("plan", p["plan_id"]) == p["plan_id"] and ask.get("insurer", p["insurer_id"]) == p["insurer_id"]]
    parts, patients = [], []
    for part_of in dict.fromkeys(p["list_id"] or p["plan_id"] for p in plans):         # (a plan on no price list is a part of its own)
        on = _by_allowed([_plan_row(p, MEDICARE) for p in plans if part_of in (p["list_id"], p["plan_id"])])
        rows = []
        for own, those in _at_one_price([c for r in on for c in _cells_of(r["plan_id"]) if c["price_from"] in COMPARED and not c["few_patients"]]):
            by_service: dict[tuple, list] = {}
            for c in those:
                by_service.setdefault((c["code"], c["part"], c["place"], c["clinician"]), []).append(c)
            for cells in by_service.values():
                (others, others_n), gains = _others(cells[0]), [_gain(c, MEDICARE) for c in cells]
                rows.append({**_service(cells[0]), "plan": _of(cells[0])["name"] if own and len(on) > 1 else None, **_one_row(cells),
                             "others_cents": others, "others_n": others_n, "_today": sum(map(_today, cells)),
                             "gain_cents": sum(g or 0 for g in gains) if _of(cells[0])["negotiable"] == "yes" else 0})
        if not rows:
            continue            # a list with no price that may be printed has no part
        rows, fee = _by_allowed([{**r, "year_allowed_cents": r["allowed_cents"]} for r in rows]), [r for r in rows if r["pct"]]
        patients += [r["patients"] for r in on]
        hand = ("code", "family", "part", "place", "clinician", "plan", "units", "price_cents", "price_year", "medicare_cents", "medicare_from",
                "pct", "medicare_next_cents", "last_cents", "change")
        mine = ("code", "family", "part", "place", "clinician", "plan", "gain_cents", "others_cents", "others_n")
        by_gain = sorted(rows, key=lambda r: -r["gain_cents"])
        asked = [c for r in on for c in _cells_of(r["plan_id"]) if c["price_from"] in COMPARED and not c["few_patients"] and r["negotiable"] == "yes"]

        def at(pct: int) -> dict:       # the codes printed, at that percent of Medicare's fee
            held = [(_gain(c, ("medicare", pct, None)), _held_to(c, ("medicare", pct, None))[1]) for c in asked]
            gains = [g for g, _own in held if g is not None]
            return {"pct": pct / 100, "gain_cents": sum(gains) if gains else None, "at_charge_n": sum(own for _g, own in held)}
        parts.append({
            "list_name": _list_name(part_of) or _of(on[0])["short_name"], "plans": [r["name"] for r in on],
            "hand": {"rows": [{k: r[k] for k in hand} for r in rows], "allowed_cents": sum(r["allowed_cents"] for r in rows),
                     "pct": _share(sum(r["_today"] for r in fee), sum(_cents(r["_today"] * r["medicare_cents"], r["price_cents"]) for r in fee))},
            "own": {"top": [{k: r[k] for k in mine} for r in by_gain if r["gain_cents"] > 0][:10],
                    "at": [at(pct) for pct in (100, 110, 120)],
                    "above": [{k: r[k] for k in mine} for r in reversed(by_gain) if r["gain_cents"] < 0],
                    "open_n": sum(r["open_n"] for r in on), "open_cents": sum(r["open_cents"] for r in on)}})
    return {"title": plans[0]["short_name"] if "plan" in ask else plans[0]["insurer"], "insurer": plans[0]["insurer"], "practice": None,
            "printed": TODAY, "patients": patients[0] if len(patients) == 1 else None, "parts": sorted(parts, key=lambda r: -r["hand"]["allowed_cents"])}


# ------------------------------------------------------------------------------------------------------ the answers on file
MAPLE = plan_id("maple")
CASES = {       # name: (the request, the state of the store or of the password)
    "list": ("/api/insurers", "built"),
    "list_others": ("/api/insurers?against=others", "built"),
    "list_government": ("/api/insurers?show=government", "built"),
    "plan": (f"/api/insurers/plan?plan={MAPLE}", "built"),
    "plan_against_plan": (f"/api/insurers/plan?plan={plan_id('uhc')}&against=plan&with={plan_id('cigna')}", "built"),
    "plan_moved": (f"/api/insurers/plan?plan={plan_id('humana')}", "built"),
    "code": ("/api/insurers/code?code=99213&place=office&clinician=physician", "built"),
    "code_one_way": ("/api/insurers/code?code=11305", "built"),
    "code_never": ("/api/insurers/code?code=99215", "built"),
    "who": (f"/api/insurers/who?plan={MAPLE}&code=99213&place=office", "built"),
    "who_moved": (f"/api/insurers/who?plan={plan_id('humana')}&code=11102&place=office", "built"),
    "lines": (f"/api/insurers/lines?plan={MAPLE}&code=99213&place=office&year=2026&amount=7200&who=1000000011&office=Office%20B", "built"),
    "sheet": (f"/api/insurers/sheet?plan={MAPLE}", "built"),
    "sheet_insurer": (f"/api/insurers/sheet?insurer={insurer_id('maple')}", "built"),
    "behind": ("/api/insurers?show=government", "behind"),
    "not_ready": ("/api/insurers", "not_built"),
    "serverless": ("/api/insurers", "serverless"),
    "unknown_plan": ("/api/insurers/plan?plan=000000000000", "built"),
    "no_choice": ("/api/insurers?pct=20", "built"),
    **{state: ("/api/insurers", state) for state in REFUSED},
}


def answers() -> dict:
    """tests/imap_answers.json: each case with its request, the state it is asked in, and what it must answer."""
    out = {}
    for name, (address, state) in CASES.items():
        status, body = answer(address, state)
        out[name] = {"request": address, "state": state, "status": status, "body": body}
    return out


ANSWERS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "imap_answers.json")


def as_text(v, indent: int = 0, taken: int = 0) -> str:
    """JSON with one object a line where it fits in 150 characters, so that a change shows as the rows it changed. `taken`: what
    already stands on its line (a field's name)."""
    flat = json.dumps(v, ensure_ascii=False)
    if indent + taken + len(flat) < 150 or not isinstance(v, (dict, list)) or not v:
        return flat
    pad, named = " " * (indent + 1), isinstance(v, dict)
    items = [f"{json.dumps(k)}: {as_text(x, indent + 1, len(k) + 4)}" for k, x in v.items()] if named else [as_text(x, indent + 1) for x in v]
    rows: list[str] = []
    for item in items:          # short fields share a line
        if rows and "\n" not in rows[-1] + item and indent + len(rows[-1]) + len(item) < 146:
            rows[-1] += f", {item}"
        else:
            rows.append(item)
    opened, closed = "{}" if named else "[]"
    return f"{opened}\n{pad}" + f",\n{pad}".join(rows) + f"\n{' ' * indent}{closed}"


# ====================================================================================================== two helpers for tests
def misfits(value, shape: str, where: str = "", of=None) -> list[str]:
    """How an answer differs from its shape (insurer_map.SHAPES, or those of the module `of`): a field missing, one too many, null where it
    may not be, or a value that is not of its type. [] when it fits. An answer that is not ready is an Answer and nothing more."""
    from remitwatch import insurer_map
    CHOICES, SHAPES = (of or insurer_map).CHOICES, (of or insurer_map).SHAPES
    where = where or shape
    if shape.startswith("["):
        if not isinstance(value, list):
            return [f"{where}: not a list"]
        inner = shape[1:-1]
        there = [(i, v) for i, v in enumerate(value) if v is not None or not inner.endswith("?")]
        return [m for i, v in there for m in misfits(v, inner.rstrip("?"), f"{where}[{i}]", of)]
    if shape in SHAPES:
        if not isinstance(value, dict):
            return [f"{where}: not an object"]
        fields = SHAPES["Answer"] if value.get("ready") is False else SHAPES[shape]
        out = [f"{where}.{k}: missing" for k in fields if k not in value] + [f"{where}.{k}: no such field" for k in value if k not in fields]
        for k, (kind, null, _words) in fields.items():
            if k in value and value[k] is None:
                out += [] if null else [f"{where}.{k}: null"]
            elif k in value:
                out += misfits(value[k], kind, f"{where}.{k}", of)
        return out
    whole, number = isinstance(value, int) and not isinstance(value, bool), isinstance(value, (int, float)) and not isinstance(value, bool)
    text = {"id": r"[0-9a-f]{12}", "year": r"\d{4}", "month": r"\d{4}-\d\d", "day": r"\d{4}-\d\d-\d\d",
            "time": r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+00:00", "text": r"[\s\S]*"}
    if shape in CHOICES:
        fits = value in CHOICES[shape]
    elif shape in text:
        fits = isinstance(value, str) and bool(re.fullmatch(text[shape], value))
    else:
        fits = {"flag": isinstance(value, bool), "count": whole and value >= 0, "number": whole, "cents": whole,
                "percent": number and round(value, 2) == value,         # (contracts.py's: 110 for 110%)
                "share": number and round(value, 4) == value and abs(value) < 10}[shape]       # (82.9 is a percent number)
    return [] if fits else [f"{where}: {value!r} is no {shape}"]


def differences(got, want, where: str = "") -> list[str]:
    """Where two answers differ, field by field; two shares may be 0.0001 apart, by the way they were rounded. [] when equal."""
    if isinstance(got, dict) and isinstance(want, dict):
        return [d for k in (*want, *(k for k in got if k not in want)) for d in (
            [f"{where}.{k}: missing"] if k not in got else [f"{where}.{k}: not expected"] if k not in want
            else differences(got[k], want[k], f"{where}.{k}"))]
    if isinstance(got, list) and isinstance(want, list) and len(got) == len(want):
        return [d for i, (g, w) in enumerate(zip(got, want)) for d in differences(g, w, f"{where}[{i}]")]
    near = isinstance(want, float) and isinstance(got, (int, float)) and not isinstance(got, bool) and abs(got - want) < 0.00011
    return [] if near or (got == want and isinstance(got, bool) == isinstance(want, bool)) else [f"{where}: {got!r}, not {want!r}"]


# ======================================================================================================== the rows, ready made
def write_rows(conn, state: str = "built") -> None:
    """The map of this practice as a good build leaves it, in a new store of either kind: every imap_ table, what the build
    recorded, and beside them what a reader looks up: the lines with their claims, remittances and adjustments, the clinicians'
    names, the items and the run. `state`: built, or behind (fall_behind)."""
    from remitwatch import activity, detect, insurer_map
    detect.ensure_schema(conn)
    activity.ensure_schema(conn)
    insurer_map.ensure_schema(conn)
    for table, rows in (*tables().items(), ("imap_moves", moves())):
        _insert(conn, table, rows)
    _insert(conn, "findings", findings())
    held: dict[str, list] = {"transactions": [], "claims": [], "lines": [], "adjustments": []}
    for l, copy in [(l, 0) for l in lines()] + [(l, 1) for l in sent_twice()]:
        p, npi = PLANS[l.plan], PEOPLE[l.who].npi if l.who else None
        keys = {"transaction_key": f"remit-{l.paid_on}-{p.payer}" + "-again" * copy, "claim_key": f"claim-{line_key(l)}" + "-again" * copy}
        shared = {"patient_control_number": claim_id(l.claim), "claim_status_code": l.status, "charge_cents": l.charge, "paid_cents": l.paid,
                  "payer_name": p.payer, "payer_id": p.payer_id, "payment_date": l.paid_on, "rendering_provider_npi": npi}
        held["transactions"].append({"transaction_key": keys["transaction_key"], "payer_name": p.payer, "payer_id": p.payer_id,
                                     "payment_date": l.paid_on, "superseded": copy})
        held["claims"].append({**keys, **shared, "patient_responsibility_cents": l.patient, "claim_filing_indicator": p.filing,
                               "contract_class": p.cls or None, "patient_last": "PATIENT", "patient_first": f"P{member(l):05d}",
                               "patient_id": f"M{member(l):08d}", "facility_type_code": "11", "line_count": 1})
        key, half = line_key(l) + "-again" * copy, l.special == "half"
        held["lines"].append({"line_key": key, **keys, **shared, "line_seq": 1, "procedure_code": l.code, "service_date": l.served,
                              "modifiers": '["53"]' if half else None, "modifier_1": "53" if half else None,
                              "paid_units": -1 if l.charge < 0 else l.units, "allowed_cents": l.allowed or None})
        held["adjustments"] += [{**keys, "line_key": key, "level": "line", "group_code": group, "reason_code": reason, "amount_cents": cents}
                                for group, reason, cents in _adjustments(l)]
    for table, rows in held.items():
        _insert(conn, table, rows)
    people = [(p.npi, p.name, "person", {"pa_np": "nonphysician"}.get(p.clinician, p.clinician), sum(l.who == k for l in lines()))
              for k, p in PEOPLE.items()]
    people.append(("unattributed", "No clinician on the remittance", "unattributed", "unknown", sum(not l.who for l in lines())))
    _insert(conn, "provider_roster", [dict(zip(("provider_id", "name", "kind", "tier", "patients"), p)) for p in people])
    _run(conn, RUN, BUILT_AT)
    plant_key(conn)
    _meta(conn, "imap:info", info())
    conn.commit()
    if state == "behind":
        fall_behind(conn)


def info() -> dict:
    """What the build records of itself (insurer_map.INFO_KEY)."""
    return {"version": VERSION, "detect_version": "invented", "run_id": RUN, "built_at": BUILT_AT,
            "months": {"from": MONTHS[0], "to": MONTHS[1], "n": 12}, "price_year": NEWEST, "newest_payment": "2026-12-10",
            "lines": len(lines()), "paid_cents": sum(l.paid for l in lines()), "copies_lines": len(sent_twice()),
            "copies_paid_cents": sum(l.paid for l in sent_twice()), "claims_beyond_n": 0, "claims_beyond_cents": 0,
            "plans": len(tables()["imap_plans"]), "cells": len(tables()["imap_cells"]),
            "checks": [{"name": "lines and cents", "missed": 0}],
            "parts": {"insurer_moves": "", "insurer_signs": "", "insurer_center": ""}, "seconds": 1}


def fall_behind(conn) -> None:
    """A newer analysis whose build of the map stopped: the last good figures stay, and every answer says so."""
    _run(conn, NEWER_RUN, NEWER_AT)
    _meta(conn, "imap:error", {"version": VERSION, "type": "ValueError", "at": NEWER_AT})
    conn.commit()


def wrong_rows(conn) -> list[str]:
    """Where the map in a store differs from this practice's, for the test of a build made after load(): [] when every imap_ row and
    every total recorded is the same. A build numbers cells and offices its own way, the store has keys of its own for lines and
    detection ids of its own for items, so each of these is read as what it stands for."""
    def plain(rows: dict[str, list[dict]], line_of: dict, item_of: dict) -> dict[str, list[dict]]:
        names = {"cell_id": {r["cell_id"]: " ".join(r[k] for k in ("plan_id", "code", "part", "place", "clinician")) for r in rows["imap_cells"]},
                 "office_id": {r["office_id"]: r["name"] for r in rows["imap_offices"]}, "line_key": line_of, "finding_id": item_of}
        return {t: [{k: names[k].get(v, v) if k in names else v for k, v in r.items()} for r in of] for t, of in rows.items()}

    def read(sql: str) -> list[dict]:
        cur = conn.execute(sql)
        return [dict(zip([d[0] for d in cur.description], r)) for r in cur]
    said = {r["line_key"]: f"{r['patient_control_number']} of {r['payment_date']}" for r in read("SELECT * FROM lines")}
    items = [{r["finding_id"]: f"{r['signal']} {r['patient_control_number']}" for r in of} for of in (read("SELECT * FROM findings"), findings())]
    got = plain({t: read(f"SELECT * FROM {t}") for t in (*tables(), "imap_moves")}, said, items[0])
    want = plain(tables() | {"imap_moves": moves()}, {line_key(l): f"{claim_id(l.claim)} of {l.paid_on}" for l in lines()}, items[1])
    kept = next((json.loads(r["value"]) for r in read("SELECT value FROM meta WHERE key = 'imap:info'")), {})
    its_own = ("detect_version", "run_id", "built_at", "checks", "seconds")
    out = [d for k, v in info().items() if k not in its_own for d in differences(kept.get(k), v, k)]
    for t, rows in want.items():
        keys = [r["name"] for r in read(f"PRAGMA table_info({t})") if r["pk"]]
        a, b = ({" ".join(str(r[k]) for k in keys): r for r in of} for of in (got[t], rows))
        out += [f"{t}: a row stands twice"] * (len(got[t]) - len(a)) + differences(a, b, t)
    return out


def _run(conn, run: str, at: str) -> None:
    _insert(conn, "detection_runs", [{"run_id": run, "started_at": at, "finished_at": at, "version": "invented", "lines": len(lines()),
                                      "findings": len(findings())}])


def _meta(conn, key: str, value: dict) -> None:
    conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (key, json.dumps(value)))


def _insert(conn, table: str, rows: list[dict]) -> None:
    cols = list(rows[0])
    conn.executemany(f"INSERT OR REPLACE INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
                     [tuple(r[c] for c in cols) for r in rows])


if __name__ == "__main__":
    with open(ANSWERS, "w", encoding="utf-8") as f:
        f.write(as_text(answers()) + "\n")
