"""
Works the insurer map out again from the store, without a line of the code that made it, and says where the two differ.

    python plans/tools/insurer_map/check_insurer_map.py COPY.sqlite
    python plans/tools/insurer_map/check_insurer_map.py COPY.sqlite --prices 100 --seed 7
    python plans/tools/insurer_map/check_insurer_map.py COPY.sqlite --against OTHER.sqlite

For a person with a copy of the server's store in which the map has been built. A wrong map looks just like a right one, so this
script takes nothing from the modules that price a line or name a plan. It reads the remittances with SQL of its own and follows
the rules as the map's design words them (the sections named below are that design's), and those the map has learned since, as
ARCHITECTURE.md words them ("The insurer map"). Two things it does take from the program:
Medicare's fees (remitwatch.mpfs), and which clinicians' numbers are a person's (remitwatch.activity, the Providers tab's rule: the
map only borrows it too). Rules both must know (which codes Medicare reduces, which places are facilities) are written here once
more, and tests/test_check_insurer_map.py holds them to the program's.

Every difference with a reason the design gives is counted under that reason. A difference with none is a fault, and one fault
is enough to end with exit code 1 (0: none). What is printed: the map's own ids, the store's own keys, codes, counts and
dollars. Never a name, a group number, a claim, a check or an NPI.

The store is opened read only and nothing is written to it. Take the copy after an analysis and before the archive pass of the
same cycle: the lines that pass moves out later are counted and named, but their money can no longer be checked here.

--against: a second copy, to compare detection's tables and the map's row for row (points 6 and 7). Give the same store analysed
without the map's step, or with the map built once more, on the same day: an item's state follows the calendar.

What this check cannot see: whether a payer's name was read as the right insurer and line of business. Look at the names under
each insurer on the page for that.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import itertools
import json
import os
import random
import re
import sqlite3
import sys
import traceback
import unicodedata
from collections import ChainMap, Counter, defaultdict
from datetime import date
from fractions import Fraction
from pathlib import Path
from typing import Any, Iterable, NamedTuple
from urllib.parse import quote

sys.path.insert(0, str(next(folder for folder in Path(__file__).resolve().parents if (folder / "remitwatch").is_dir())))

from remitwatch import activity, mpfs  # noqa: E402

MAP_VERSION = "3"               # the map this check knows (imap:info's "version"). Of any other, bring the check up to it first

# ----------------------------------------------------------------------------------------------- the design's own numbers (3)
MIN_PATIENTS, NAMES_MAX = 11, 8                         # behind a plan's name, and behind a payer's; the payers' names shown
PRICE_LINES, FEW_LINES, PRICE_SHARE = 20, 5, 0.6        # behind a price that is compared; behind any amount; at one amount
HALF_OF, PA_OF, BIG = (0.47, 0.53), (0.83, 0.87), 0.2   # what a full price is read without, beside an amount a fifth of the lines have
MEDICARE_BAND = (0.25, 4)                               # a price outside it is another thing than Medicare's fee for the code
LINES_MONTHS = 24                                       # "about 24 months" of lines behind the prices
OWN_PRICES_MIN = 10                                     # detection reads no employer group's prices apart on fewer full-price lines
PA_RULE_LINES, PA_RULE_SHARE = 10, 0.6                  # PAs' and NPs' lines of a list's year, before they tell one rule for all its codes
MOST_UNITS = 20                                         # a count of units past it, or not a whole one, is a misread one and counts once
NUMBERS_DAYS, NUMBERS_ONCE = 5, 0.9                     # a payer's numbers for a contract class: their payment days in all, and the share of them that came on one
# a price that moved inside a year of service: the lines of a year it is looked for on; those of an amount that can be a price, and how many of
# these; how many lines at another price one change has to be worth; and one in how many of a price's lines may lie where another one is paid
MOVE_LINES, MOVE_AMOUNT_LINES, MOVE_AMOUNTS, MOVE_WORTH, MOVE_ASTRAY = 10, 3, 8, 2, 10
# a procedure Medicare halves, on one side of a change: what a second one of the day is paid, of a price that this many payments say in full; two
# prices that are never one that moved; and how near two have to be, to need nothing that shows the lower one to be a price itself
SECOND_PAID, ABOUT_HALF, FULL_LINES, NEAR_ENOUGH = (0.4, 0.6), (0.45, 0.55), 3, 0.7
# payer groups that hold many companies: detection reads one price for all of them, so none of them has a price list on the map
MANY_COMPANIES = ("Medicare Supplement carriers", "Self-funded plan TPAs")
HALF_SEEN = "a price list some of whose lines are of plans folded across lists, or too small to name: when its price moved"
OLD_LINES = "a price that moved, read on older lines too that no row shows: this check cannot say whose they are"
USES = ("orphan", "no_code", "reversal", "second", "other", "replaced", "patient", "nothing", "no_allowed", "full", "special")
YEAR_USES = ("patient", "full", "special")
PRIMARY, SECOND = ("1", "19"), ("2", "3", "20", "21")       # claim statuses (CLP02)
FIGURES = ("lines", "paid_cents", "year_lines", "year_charge_cents", "year_allowed_cents", "year_paid_cents", "year_patient_cents")
STATES = ("KY", "IN")
RATE_ITEMS = ("UNDERPAID_VS_OWN_RATE", "SECOND_RATE", "MPPR_EXCESS", "PROVIDER_RATE_GAP", "OLD_FEE_SCHEDULE", "BUNDLED_IN_PART")
CONTRACT_ITEMS = ("CONTRACT_RATE_GAP", "MA_BELOW_MEDICARE")
# detection's tables that hold findings, rates and exposure, and what it reads them from
DETECTIONS = ("findings", "payer_rates", "exposure", "exposure_daily", "rate_points", "fee_table", "provider_tiers", "ledger_taken",
              "ledger_reversed")
MAPS = ("imap_plans", "imap_uses", "imap_lists", "imap_list_prices", "imap_cells", "imap_lines", "imap_offices", "imap_items", "imap_moves",
        "imap_new_plans")

# ------------------------------------------------------------------------------------------------------- public coding facts
FACILITY = {"02", "19", "21", "22", "23", "24", "26", "31", "34", "41", "42", "51", "52", "53", "56", "61"}      # places of service
REPRICED = {"50", "52", "53", "54", "55", "56", "62", "66", "80", "81", "82", "AS", "22", "51", "73", "74", "FY", "GY"}  # modifiers
CUTS_REASONS = ("59", "B10", "97", "236", "234", "150", "186")      # a second procedure, a bundled part, a level cut
OWN_CONTRACT = "147"                                                # priced off the clinician's own contract
PRICING_ONLY = ("45", "253", "144", "23", "94", "187", "59", "131", "237", "A2", "P1", "W1", "3", "2", "1")      # restate a price
VISITS = {"99202", "99203", "99204", "99205", "99211", "99212", "99213", "99214", "99215"}
UNLISTED = set("""15999 17999 19499 20999 21299 21499 22899 22999 23929 24999 25999 26989 27299 27599 27899 28899 29799 29999 30999 31299
    31599 36299 37799 38999 40799 40899 41599 41899 42299 42699 42999 46999 54699 55899 58999 60699 64999 66999 67299 67399 67599 67999
    68399 68899 69399 69799 69949 69979 76499 76999 77299 77399 77499 77799 79999 84999 85999 86849 87999 88099 88199 88299 88399 89240
    90749 90899 92499 93799 94799 95199 95999 96379 96549 96999 97039 97139 97799 99199 99429 99499 99600 J3490 J3590 J3591 J7599 J7699
    J7799 J7999 J8499 J8597 J8999 J9999 C9399 A4649 A9698 A9699 A9999 E1399 L8699 Q4100 T1999 T5999""".split())
# the procedures Medicare pays half of when they are the second of a day (its multiple-procedure indicator), as spans of its fee
# table's codes, and those of them the table has no fee for
HALVED_SPANS = """10005 10007 10009 10011 10021-10035 10040-11000 11004 11006 11010-11044 11055-11102 11104 11106 11200 11300-11719 11730
    11740-11921 11950-13101 13120-13121 13131-13132 13151-13152 13160-14301 14350 15006 15008 15050-15100 15110 15115 15120 15130 15135
    15150 15155 15200 15220 15240 15260 15271 15273 15275 15277 15570-15771 15773 15775-15776 15778-15786 15788-15845 15851-15852
    15860-16035 17000 17106-17311 17313 17340-19000 19020-19081 19083 19085 19100-19125 19281 19283 19285 19287 19296 19298-20555
    20600-36473 36475 36478 37765-56605 57100-64420 64425-69020 69100-69222 96920-96922"""
HALVED_NO_FEE = "10011 15824 15825 15826 15828 15829 15876 15877 15878 15879 15999 17380 17999 19499 36468 67999"
# the procedures whose fee covers no later day (global period 0), the same way. Beside a visit with modifier 25, one of them puts the
# claim under Medicare's rule of 2027: every service of the day but the dearest at 80 percent
ZERO_DAY_SPANS = """10030-10035 11000 11004-11006 11011-11044 11055-11102 11104 11106 11300-11313 11719-11730 11740 11755 11900-11921 11950-11954
    11976-12018 15002 15004 15040 15271 15273 15275 15277 15775-15776 15778 15851-15852 15860 16000-16035 17250 17311 17313 19000 19030-19081
    19083 19085 19100 19105 19281 19283 19285 19287 19296 19298 19396 20501 20526-20555 20600-20612 29580-30100 36465-36473 36475 36478 40490
    40806 54100 56605 57100 64400-64420 64425-64455 67810-67820 67875 69100-69105 69200 69209-69220 77778-77789 96573-96574 96920-96922 97597"""
ZERO_DAY_NO_FEE = "15824 15825 15826 15828 15829 15876 15877 15878 15879 17380 36468"


def _spans(text: str) -> set[str]:
    out: set[str] = set()
    for span in text.split():
        first, _dash, last = span.partition("-")
        out |= {f"{n:05d}" for n in range(int(first), int(last or first) + 1)}
    return out


WITH_A_FEE = {code for states in mpfs.MPFS.values() for fees in states.values() for code in fees}
# (96405 and 96406, a lesion injected with a chemotherapy drug: Medicare's fee schedule gives both the multiple-procedure indicator 2)
HALVED = _spans(HALVED_SPANS) & WITH_A_FEE | set(HALVED_NO_FEE.split()) | {"96405", "96406"}
ZERO_DAY = _spans(ZERO_DAY_SPANS) & WITH_A_FEE | set(ZERO_DAY_NO_FEE.split())
_DOSE = re.compile(r"J\d{4}|Q4\d{3}|A2\d{3}|C9\d{3}")                   # its units are doses, not services
_ONE_FIELD = re.compile(r"(?:HC:)?([A-Z0-9]{5})(?:[ :,/-]+[A-Z0-9]{2})*")     # a code, which some insurers send with its modifiers in one field
_SKIN = re.compile(r"Q4[1-9]\d{2}|A2\d{3}|1527[1-8]|C527[1-8]")
_RADIATION = re.compile(r"77.*|G60(?:0[1-9]|1[0-7])|039[45]T")
_CENTER = re.compile(r"F[A-Z]{2}\d{2}[A-Z0-9]{5,6}C\d{0,3}")           # the surgery center's own claim ids
_BILL = re.compile(r"([A-Z]{2}\d{2}[A-Z0-9]{5,6})C\d{0,3}")             # a bill, then which send of it this is


def own_service(code: str) -> bool:
    """A clinician's own service, which most insurers pay a PA or NP 85 percent of. Not a drug, a supply or a test."""
    if code.isdigit() and len(code) == 5:
        return 10000 <= int(code) < 70000 or 90800 <= int(code) < 100000
    return code.startswith("G")


def alone(code: str) -> str:
    """The code itself, where an insurer sent its modifiers in the same field."""
    return m.group(1) if (m := _ONE_FIELD.fullmatch(code)) else code


def group_of(code: str) -> str:
    """Skin substitutes, radiation, drugs or the services."""
    code = alone(code)
    return ("skin" if _SKIN.fullmatch(code) else "radiation" if _RADIATION.fullmatch(code) else "drugs" if _DOSE.fullmatch(code)
            else "services")


# --------------------------------------------------------------------------------------------------------- small helpers
def nearest(n: int, d: int) -> int:
    """n / d to the whole cent, half a cent up."""
    return (2 * n + d) // (2 * d)


def either_way(n: int, d: int) -> set[int]:
    """n / d to the whole cent: both cents where it is exactly half of one (some code rounds a half up, some to the even cent)."""
    return {nearest(n, d)} | ({nearest(n, d) - 1} if 2 * n % (2 * d) == d else set())


def near(a: int, b: int | None) -> bool:
    return bool(b) and abs(a - b) * 100 <= b            # within 1 percent: the same price (3.3)


def money(cents: int) -> str:
    return f"{'-' if cents < 0 else ''}${abs(cents) / 100:,.2f}"


def letters(value: Any) -> str:
    return "".join(ch for ch in str(value or "").upper() if ch.isalnum())


def plain(value: Any) -> str:
    """A contract class or a name as it is compared: upper case, each run of punctuation and spaces one space."""
    return re.sub(r"[\W_]+", " ", unicodedata.normalize("NFKC", str(value or "")).upper()).strip()


def numbers_of_payments(came: Iterable[tuple[str, str, str]]) -> set[tuple[str, str]]:
    """The contract classes that are none, as (payer, class), of what came as (payer, class, payment day). Some payers put the number of the payment or
    of the claim in the place of the class. A payer's numbers, each with four or more digits in a row, are that where they came on five payment days or
    more in all, and nine in ten of them on one day only: a plan's own code comes again."""
    days: dict[str, dict[str, set]] = defaultdict(lambda: defaultdict(set))
    for payer, cls, day in came:
        if day and re.search(r"\d{4}", cls):
            days[payer][cls].add(day)
    return {(payer, cls) for payer, of in days.items() for cls in of
            if len(set().union(*of.values())) >= NUMBERS_DAYS and sum(len(on) == 1 for on in of.values()) >= NUMBERS_ONCE * len(of)}


def months_between(a: str, b: str) -> int:
    return (int(b[:4]) - int(a[:4])) * 12 + int(b[5:7]) - int(a[5:7])


def month_plus(month: str, n: int) -> str:
    at = int(month[:4]) * 12 + int(month[5:7]) - 1 + n
    return f"{at // 12:04d}-{at % 12 + 1:02d}"


def in_calendar(day: str) -> bool:
    """Whether a day is one a calendar has. A remittance can carry one that none has, and the store keeps it as it was written."""
    try:
        return bool(re.fullmatch(r"\d{4}-\d\d-\d\d", day) and date.fromisoformat(day))
    except ValueError:
        return False


# Nothing is printed as the store has it, unless it has the shape of something that can name nobody
SHOWN = {"count": r"-?\d{1,12}", "id": r"[0-9a-f]{12}", "item": r"[0-9a-f]{24}", "line": r"[0-9a-f]{16}(?::[0-9A-Za-z]{1,12}){1,4}", "code": r"[A-Z0-9]{5}|[A-Z]\d{4}[ :,/-][A-Z0-9]{2}",
         "year": r"\d{4}", "month": r"\d{4}-\d{2}", "time": r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2})?(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?",
         "run": r"run-[0-9TZ]{1,20}(?:-[0-9a-f]{4,8})?",
         "word": "|".join((*USES, "office", "facility", "center", "physician", "pa_np", "any", "unnamed", "26", "TC", "plan", "list", "differ",
                           "few", "none", "published", "paid", "lob", "insurer", "all", "medicare", *RATE_ITEMS, *CONTRACT_ITEMS))}


def shown(kind: str, value: Any) -> str:
    text = str(value if value is not None else "")
    return text if re.fullmatch(SHOWN[kind], text) else "(not shown)" if text else "(none)"


class Point:
    """One point of the check as it is printed: what was compared, what differs for a reason, what could not be checked, and what
    differs for no reason."""

    def __init__(self, title: str):
        self.title = title
        self.words: list[str] = []
        self.reasons: dict[str, list[int]] = {}
        self.open: dict[str, list[int]] = {}
        self.faults: dict[str, tuple[list[int], list[str]]] = {}

    def say(self, words: str) -> None:
        self.words.append(words)

    def same(self, what: str, n: int, wrong: int = 0) -> None:
        self.say(f"{what}: {n:,} compared, {n - wrong:,} agree" + (f", {wrong:,} do not" if wrong else ""))

    def because(self, reason: str, cents: int = 0, n: int = 1) -> None:
        if not n:
            return
        got = self.reasons.setdefault(reason, [0, 0])
        got[0], got[1] = got[0] + n, got[1] + cents

    def unsure(self, reason: str, n: int = 1) -> None:
        if n:
            self.open.setdefault(reason, [0, 0])[0] += n

    def fault(self, kind: str, where: str = "", cents: int = 0, n: int = 1) -> None:
        if not n:
            return
        got, places = self.faults.setdefault(kind, ([0, 0], []))
        got[0], got[1] = got[0] + n, got[1] + cents
        if where and len(places) < 5:
            places.append(where)

    def show(self) -> None:
        print(f"\n{self.title}")
        for words in self.words:
            print(f"   {words}")
        for title, found in (("Differs, for this reason:", {k: (v, []) for k, v in self.reasons.items()}),
                             ("Could not be checked, for this reason:", {k: (v, []) for k, v in self.open.items()}),
                             ("DIFFERS, AND NOTHING HERE SAYS WHY:", self.faults)):
            if found:
                print(f"   {title}")
            for kind, ((n, cents), places) in sorted(found.items(), key=lambda kv: (-kv[1][0][0], kv[0])):
                print(f"     {n:,}  {kind}" + (f" ({money(cents)})" if cents else ""))
                for where in places:
                    print(f"          {where}")


# ------------------------------------------------------------------------------------------------------------- the store
def open_store(path: str) -> sqlite3.Connection:
    """Read only. A copy nobody else has open (no journal beside it) is read as a file that cannot change, so SQLite leaves nothing
    next to it."""
    alone = not os.path.exists(path + "-wal")
    conn = sqlite3.connect(f"file:{quote(os.path.abspath(path))}?{'immutable=1' if alone else 'mode=ro'}", uri=True, isolation_level=None)
    conn.execute("PRAGMA temp_store=MEMORY")
    conn.execute("BEGIN")               # every read below sees one state of the store
    conn.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()
    return conn


def columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}


def rows(conn: sqlite3.Connection, sql: str, values: Iterable = ()) -> list[dict]:
    cur = conn.execute(sql, tuple(values))
    names = [d[0] for d in cur.description]
    return [dict(zip(names, r)) for r in cur]


def meta(conn: sqlite3.Connection, key: str, empty: Any = None) -> Any:
    """A record of the meta table, `empty` ({}) where it is not there, was cut short or is of another kind."""
    empty = {} if empty is None else empty
    got = conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone() if columns(conn, "meta") else None
    try:
        value = json.loads(got[0]) if got and got[0] else empty
    except ValueError:
        return empty
    return value if isinstance(value, type(empty)) else empty


class Line:
    """One line of a remittance that stands, as this script reads it."""
    __slots__ = ("key", "claim", "remit", "code", "part", "repriced", "changed", "status", "charge", "paid", "allowed", "raised", "said", "units",
                 "patient", "on_patient", "cut", "own_contract", "gone", "day", "year", "paid_on", "id", "bill", "payer", "payer_id", "npi", "who",
                 "by_claim", "tier", "clinician", "place", "facility", "location", "state", "words", "person", "rank", "same_day", "after", "rate",
                 "per", "use", "plan", "insurer", "cell", "claimed", "beside")

    @property
    def month(self) -> str:
        return self.paid_on[:7]

    @property
    def stands(self) -> int:
        """What is left of a payment once what the insurer took back is off it, in cents."""
        return max(self.paid - self.gone, 0) if self.status in PRIMARY else 0


class Store:
    """The remittances on file, read with this script's own SQL: the lines that stand, and what is counted beside them."""

    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn
        self.tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        self.lines: dict[str, Line] = {}
        self.copies: dict[str, int] = {}        # {line key: cents paid}: the remittances sent twice, hidden
        self.orphans: dict[str, int] = {}       # {line key: cents paid}: the remittance or the claim is not on file
        self._read()
        self._claims()
        self._people()
        self._rank()
        self._units()
        self.persons = set(activity.identify_people(conn)[0])       # (an insurer can send the practice's own number: nobody's)
        self._settings()
        self._clinicians()
        for l in self.lines.values():
            l.per = self._one_unit(l)

    # The answer names a drug by its NDC: the code the practice billed is then in the "original" columns
    NDC = ("(l.procedure_qualifier = 'N4' AND COALESCE(l.original_procedure_qualifier, 'HC') = 'HC' "
           "AND COALESCE(l.original_procedure_code, '') <> '')")
    LINES = f"""
        SELECT l.line_key, l.claim_key, l.transaction_key, t.superseded, c.claim_key IS NOT NULL,
               CASE WHEN {NDC} THEN l.original_procedure_code ELSE l.procedure_code END,
               CASE WHEN {NDC} THEN l.original_modifiers ELSE l.modifiers END,
               CASE WHEN {NDC} THEN 0 ELSE COALESCE(l.original_procedure_code, '') <> '' END,
               l.claim_status_code, COALESCE(l.charge_cents, 0), COALESCE(l.paid_cents, 0), COALESCE(l.allowed_cents, 0), l.paid_units,
               ABS(COALESCE(l.original_units, 0)),
               COALESCE(l.service_date,
                        CASE WHEN l.service_period_start = COALESCE(l.service_period_end, l.service_period_start) THEN l.service_period_start END,
                        CASE WHEN c.statement_from = COALESCE(c.statement_to, c.statement_from) THEN c.statement_from END),
               l.payment_date, t.payment_date, COALESCE(l.patient_control_number, ''), l.payer_name, l.payer_id, l.rendering_provider_npi,
               c.claim_filing_indicator, c.contract_class, TRIM(COALESCE(c.group_number, '')), c.facility_type_code
        FROM lines l LEFT JOIN claims c ON c.claim_key = l.claim_key LEFT JOIN transactions t ON t.transaction_key = l.transaction_key"""
    # What a remittance took off each line, added up: by the insurer, on the patient, and the reasons that say how it was priced
    CUTS = f"""
        SELECT line_key,
               SUM(CASE WHEN group_code IN ('CO', 'OA', 'PI') THEN amount_cents ELSE 0 END),
               MAX(COALESCE(group_code, '') = 'PR' AND COALESCE(amount_cents, 0) > 0),
               SUM(CASE WHEN group_code = 'PR' THEN amount_cents ELSE 0 END),
               SUM(CASE WHEN group_code = 'PR' AND reason_code IN ('1', '2', '3') THEN amount_cents ELSE 0 END),
               SUM(amount_cents),
               MAX(COALESCE(reason_code, '') IN {CUTS_REASONS}),
               MAX(COALESCE(reason_code, '') = '{OWN_CONTRACT}'),
               MAX(COALESCE(amount_cents, 0) <> 0 AND CASE WHEN group_code = 'PR' THEN COALESCE(reason_code, '') NOT IN ('1', '2', '3')
                   ELSE COALESCE(reason_code, '') NOT IN {PRICING_ONLY + ("97", "B10", "234", "236")} END),
               MAX(COALESCE(group_code, '') <> 'PR' AND COALESCE(reason_code, '') IN ('22', '23'))
        FROM adjustments WHERE line_key IS NOT NULL GROUP BY line_key"""

    def _read(self) -> None:
        cuts = {r[0]: tuple(x or 0 for x in r[1:]) for r in self.conn.execute(self.CUTS)}
        second = {r[0] for r in self.conn.execute("""SELECT DISTINCT claim_key FROM adjustments WHERE level = 'claim'
                                                     AND COALESCE(group_code, '') <> 'PR' AND reason_code IN ('22', '23')""")}
        # what the insurers took back of each payment, as detection's ledger has it: an entry of a later check is on no line here
        gone: Counter = Counter()
        for table, cents in (("ledger_taken", "taken_cents"), ("ledger_reversed", "reversed_cents")):
            if table in self.tables:
                for key, n in self.conn.execute(f"SELECT line_key, COALESCE({cents}, 0) FROM {table}"):
                    gone[key] += n
        pool: dict = {}
        modifiers: dict = {}
        classes: dict = {}
        no_cut = (0,) * 9
        for (key, claim, remit, hidden, has_claim, code, mods, changed, status, charge, paid, allowed, said, asked, day, day_paid, remit_paid,
             pcn, payer, payer_id, npi, filing, cls, group, pos) in self.conn.execute(self.LINES):
            if hidden:
                self.copies[key] = paid
                continue
            if hidden is None or not has_claim:
                self.orphans[key] = paid
                continue
            l = Line()
            if mods not in modifiers:
                modifiers[mods] = self._modifiers(mods)
            if cls not in classes:
                classes[cls] = plain(cls)
            l.part, l.repriced, with_25 = modifiers[mods]
            l.key, l.claim, l.remit, l.status, l.changed = key, claim, pool.setdefault(remit, remit), status, bool(changed)
            l.code, l.payer, l.payer_id, l.npi = (pool.setdefault(v, v) for v in (code or "", payer or "", payer_id or "", npi or ""))
            by_insurer, any_patient, l.patient, share, total, l.cut, l.own_contract, other_reason, after_other = cuts.get(key, no_cut)
            l.after = bool(after_other) or claim in second      # another insurer answered first: 22 or 23, on the line or at its claim
            l.charge, l.paid, l.allowed, l.raised = charge, paid, allowed, 0
            # an insurer that gives what it paid as what it allowed, beside a share of the patient's: it allowed the charge less its own cuts
            if allowed and allowed == paid and charge and any_patient and charge - by_insurer > allowed:
                l.allowed, l.raised = charge - by_insurer, charge - by_insurer - allowed
            l.on_patient = status in PRIMARY and not paid and l.allowed > 0 and share == l.allowed and not other_reason and not l.after
            l.gone = gone.get(key, 0)
            l.day = pool.setdefault(day or "", day or "")
            l.paid_on = pool.setdefault(day_paid or remit_paid or "", day_paid or remit_paid or "")
            l.year = pool.setdefault((l.day or day_paid or "")[:4], (l.day or day_paid or "")[:4])
            l.said, l.units = said, abs(said or 0)
            if not l.units and charge and abs(charge - paid - total) <= 1:
                l.units = asked or None         # its cuts account for the whole charge, so it answers every unit billed (_units)
            l.id, l.bill = pcn, (m.group(1) if (m := _BILL.fullmatch(pcn)) else pcn)
            l.place, l.facility = pos or "", False
            l.words = tuple(pool.setdefault(v, v) for v in (l.payer, l.payer_id, filing or "", classes[cls], group))
            l.rank = 0
            l.who = l.by_claim = l.tier = l.clinician = l.location = l.state = l.use = l.plan = l.insurer = l.cell = l.claimed = l.person = None
            l.same_day = with_25 and l.code in VISITS           # (_rank reads the rest of its claim)
            self.lines[key] = l
        none = numbers_of_payments((l.payer, l.words[3], l.paid_on) for l in self.lines.values())
        for l in self.lines.values() if none else ():           # (their plan is the one they have as if the remittance gave no class)
            if (l.payer, l.words[3]) in none:
                l.words = (*l.words[:3], "", l.words[4])

    @staticmethod
    def _modifiers(text: str | None) -> tuple[str, bool, bool]:
        """(the part of the service: '26', 'TC' or '', whether one changes the price, whether one is 25)"""
        try:
            mods = [str(m or "").strip().upper() for m in json.loads(text or "[]")]
        except (ValueError, TypeError):
            mods = []
        return next((m for m in mods if m in ("26", "TC")), ""), any(m in REPRICED for m in mods), "25" in mods

    def _claims(self) -> None:
        """What was paid or taken at each claim itself, on none of its lines: {claim: (what it was paid less what its lines were, what it
        says it takes off, its status)}. The lines are added up here: the claim's own word on their total is what the build goes by."""
        on_lines = dict(self.conn.execute("SELECT claim_key, SUM(paid_cents) FROM lines GROUP BY claim_key"))
        taken = dict(self.conn.execute("SELECT claim_key, SUM(amount_cents) FROM adjustments WHERE level = 'claim' AND amount_cents > 0 GROUP BY claim_key"))
        self.claims = {claim: (paid - (on_lines.get(claim) or 0), taken.get(claim) or 0, status) for claim, status, paid in self.conn.execute(
            """SELECT c.claim_key, c.claim_status_code, COALESCE(c.paid_cents, 0) FROM claims c
               JOIN transactions t ON t.transaction_key = c.transaction_key WHERE t.superseded = 0""")}

    @staticmethod
    def _says_who(member: str | None, last: str | None, first: str | None) -> list[int]:
        """What a claim says of its patient that another claim of the same person says too, hashed: the last name with the first word of
        the first name, and the member number with the first letter of that word. The three letters a plan may write before a member
        number are cut, and a number under six characters tells nobody apart. A claim without a whole name says nothing of anybody."""
        number, family, words = letters(member), letters(last), [w for w in map(letters, str(first or "").split()) if w]
        if not family or not words:
            return []
        number = "" if len(number) < 6 else number[3:] if len(number) >= 12 and not number[:3].isdigit() else number
        return [hash(("name", family, words[0]))] + [hash(("number", number, words[0][0]))] * bool(number)

    def _people(self) -> None:
        """Whose each line is, as a number (None: nobody's). From one claim to every other that says one of the same things of its
        patient, and on from those: all that can be reached so are one person's."""
        mine = {l.claim for l in self.lines.values()}
        says = {claim: self._says_who(*of) for claim, *of in
                self.conn.execute("SELECT claim_key, patient_id, patient_last, patient_first FROM claims") if claim in mine}
        alike: dict[int, list[str]] = defaultdict(list)
        for claim, things in says.items():
            for thing in things:
                alike[thing].append(claim)
        person: dict[str, int] = {}
        for n, claim in enumerate(says, 1):
            reached = [claim] if says[claim] and claim not in person else []
            while reached:
                one = reached.pop()
                if one not in person:
                    person[one] = n
                    for thing in says[one]:
                        reached += alike.pop(thing, ())         # (each thing said leads on once)
        for l in self.lines.values():
            l.person = person.get(l.claim)

    def _rank(self) -> None:
        """The first procedure of a claim is paid whole and the next ones half: their places, by what each was allowed (two allowed
        the same, as they come on the remittance)."""
        surgeries: dict[str, list[Line]] = defaultdict(list)
        same_day = {l.claim for l in self.lines.values() if l.same_day} & {l.claim for l in self.lines.values() if l.code in ZERO_DAY}
        for l in self.lines.values():
            l.same_day = l.claim in same_day and l.day >= "2027"        # (Medicare's rule, where the payer follows it: _of_one_day)
            if l.code in HALVED and l.allowed > 0:
                surgeries[l.claim].append(l)
        for of in surgeries.values():
            of.sort(key=lambda l: -l.allowed)
            for i, l in enumerate(of, 1):
                l.rank = i

    def _units(self) -> None:
        """The units of a line whose remittance leaves them out: those its 837 or EMA's charge line billed, else one."""
        asks = {(l.id, l.day, l.code) for l in self.lines.values() if l.units is None}
        billed: dict[tuple, dict[int, float]] = defaultdict(dict)
        sources = []
        if "lines_837" in self.tables:
            sources.append("SELECT patient_control_number, service_date, procedure_code, charge_cents, units FROM lines_837 WHERE units > 1")
        if "ema_rows" in self.tables:
            sources.append("""SELECT claim_id, service_date, cpt, charges_cents, units FROM ema_rows
                              WHERE family = 'charge_lines' AND activity_type = 'Charge' AND units > 1""")
        for sql in sources if asks else ():
            for pcn, day, code, charge, units in self.conn.execute(sql):
                if (pcn, day, code) in asks and units <= 20:
                    billed[pcn, day, code].setdefault(abs(charge or 0), units)
        for l in self.lines.values():
            if l.units is None:
                of = billed.get((l.id, l.day, l.code)) or {}
                l.units = of.get(abs(l.charge)) or (next(iter(of.values())) if len(of) == 1 else 0)
            l.units = l.units or 1

    def _latest_837(self, wanted: str, where: str = "1 = 1", per: str = "patient_control_number") -> list[tuple]:
        """What the latest 837 of each claim says: a correction (frequency 7) over the claim first sent, then the newest file."""
        need = {"patient_control_number", "frequency_code", "bht_created", "claim_837_key", *re.findall(r"[a-z_0-9]+", wanted)}
        if not need <= columns(self.conn, "claims_837"):        # none on file, or read before the 837's reader kept this
            return []
        return self.conn.execute(f"""
            SELECT patient_control_number, {wanted} FROM (
                SELECT patient_control_number, {wanted}, ROW_NUMBER() OVER (PARTITION BY {per} ORDER BY
                    COALESCE(TRIM(frequency_code), '') = '7' DESC, COALESCE(bht_created, '') DESC, COALESCE(claim_837_key, '') DESC) AS n
                FROM claims_837 WHERE patient_control_number IS NOT NULL AND {where}) WHERE n = 1""").fetchall()

    def _settings(self) -> None:
        """Where each visit was: its office in EMA, the place of service, the state the 837 names, and the plan's group number the
        837 gives where the remittance has none."""
        votes: dict[str, Counter] = defaultdict(Counter)
        if "ema_rows" in self.tables:
            for pcn, office, n in self.conn.execute("""SELECT claim_id, location, COUNT(*) FROM ema_rows
                                                       WHERE claim_id IS NOT NULL AND location IS NOT NULL GROUP BY 1, 2"""):
                votes[pcn][office] += n
        office_of = {pcn: min(v, key=lambda o, v=v: (-v[o], o)) for pcn, v in votes.items()}
        billed_at = dict(self._latest_837("place_of_service", "COALESCE(TRIM(place_of_service), '') <> ''"))
        of_837 = {r[0]: (r[1] if any(r[i] is not None for i in (1, 3, 4, 5)) else r[2]) for r in
                  self._latest_837("facility_state, billing_state, facility_npi, facility_name, facility_zip5")}
        groups: dict[str, list] = defaultdict(list)
        for pcn, payer, group in self._latest_837("payer_name, sbr_group_number", "COALESCE(TRIM(sbr_group_number), '') <> ''",
                                                  "patient_control_number, payer_name"):
            groups[pcn].append((payer or "", group.strip()))
        # an office whose claims (20 or more) nearly all say one place of service says it for its claims that give none
        seen: dict[str, Counter] = defaultdict(Counter)
        counted: set[str] = set()
        for l in self.lines.values():
            l.location = office_of.get(l.id)
            if l.location and l.place and l.claim not in counted:
                counted.add(l.claim)
                seen[l.location][l.place] += 1
        one_place = {office: v.most_common(1)[0][0] for office, v in seen.items()
                     if sum(v.values()) >= 20 and v.most_common(1)[0][1] >= 0.9 * sum(v.values())}
        for l in self.lines.values():
            pos = l.place or (billed_at.get(l.id) or "").strip() or one_place.get(l.location, "")
            l.facility = pos in FACILITY
            l.place = "center" if _CENTER.fullmatch(l.id) else "facility" if l.facility else "office"
            l.state = of_837.get(l.id)
            if not l.words[4]:
                l.words += (tuple(sorted(groups.get(l.id, ()))),)

    def _clinicians(self) -> None:
        """Who billed each line, and of what type, by detection's table of clinicians. A person the remittance names stays, of a known
        type or not. Where it names none (no number, or one that is nobody's), it is the clinician of the practice's own claim: on the
        line, else on the claim, of its latest 837 that is not a void. That has to be a person, of a known type."""
        kind = {"physician": "physician", "nonphysician": "pa_np"}
        tiers = {npi: kind[tier] for npi, tier in self.conn.execute("SELECT npi, tier FROM provider_tiers") if tier in kind} \
            if "provider_tiers" in self.tables else {}
        nobody = {l.id for l in self.lines.values() if l.npi not in self.persons}
        latest = {r[0]: r[1:] for r in self._latest_837("claim_837_key, rendering_npi", "COALESCE(TRIM(frequency_code), '') <> '8'") if r[0] in nobody}
        by_line: dict[tuple, str] = {}
        if latest and {"claim_837_key", "rendering_npi"} <= columns(self.conn, "lines_837"):
            keys = {key for key, _npi in latest.values()}
            for key, code, day, npi in self.conn.execute(
                    "SELECT claim_837_key, procedure_code, service_date, rendering_npi FROM lines_837 WHERE COALESCE(TRIM(rendering_npi), '') <> ''"):
                if key in keys:
                    by_line.setdefault((key, code, day), npi.strip())
        for l in self.lines.values():
            l.tier = tiers.get(l.npi)               # as detection has it: by the number on the remittance, whosever that is
            l.who, l.by_claim = (l.npi if l.npi in self.persons else None), False
            if l.who is None and l.id in latest:
                key, npi = latest[l.id]
                npi = by_line.get((key, l.code, l.day)) or (npi or "").strip()
                if npi in tiers and npi in self.persons:
                    l.who, l.by_claim = npi, True
            l.clinician = tiers.get(l.who) if own_service(l.code) and l.place != "center" else "any"        # (the center's fee is no clinician's)

    @staticmethod
    def _one_unit(l: Line) -> int | None:
        """What a line that shows the insurer's full price allows for one unit (3.1, `full`), None for any other line: a second
        procedure, a modifier that changes the price, a bundled part, the clinician's own contract, doses, a changed code."""
        if (l.status not in PRIMARY or l.paid <= 0 or not l.allowed or not l.code or l.changed or l.code in UNLISTED or l.rank > 1
                or l.repriced or l.cut or l.own_contract):
            return None
        if l.units != 1 and (not 1 <= l.units <= 20 or l.units != int(l.units) or _DOSE.fullmatch(l.code)):
            return None
        return round(l.allowed / int(l.units)) or None         # (half a cent to the even one, as detection has it)


# ------------------------------------------------------------------------------------------------ a price, by the design's 3.3
class Read(NamedTuple):
    """The full price in a set of amounts for one unit: the usual amount, the lines it was read on, its share of them, their middle
    amount, and all the lines there are."""
    cents: int
    n: int
    share: float
    middle: int
    n_all: int
    set_apart: int | None       # a PA's or NP's amount beside it, where it was read with theirs


NOBODY: Counter = Counter()


def within(a: int, b: int, band: tuple[float, float]) -> bool:
    return band[0] <= a / b <= band[1]


def usual(amounts: Counter) -> int:
    """The amount most lines have; of two as common, the higher."""
    return max(amounts, key=lambda a: (amounts[a], a))


def halves(amounts: Counter, code: str) -> set[int]:
    """The amounts about half of one that a fifth of the lines have, for a procedure Medicare halves when it is the second of a day."""
    big = [a for a, k in amounts.items() if k >= BIG * sum(amounts.values())] if code in HALVED else []
    return {a for a in amounts if any(within(a, b, HALF_OF) for b in big if b > a)}


def read(amounts: Counter, code: str, pa_lines: Counter = NOBODY) -> Read:
    """The amount most lines have (of two as common, the higher). Left out first: amounts about half of one that a fifth of the
    lines have, for a procedure Medicare halves when it is the second of a day; and, where the PAs' and NPs' lines are read along,
    their 85 percent of such an amount."""
    n_all, half = sum(amounts.values()), halves(amounts, code)
    big = [a for a, k in amounts.items() if k >= BIG * n_all]
    theirs = {a for a, k in amounts.items() if a not in half and pa_lines[a] * 2 >= k and any(within(a, b, PA_OF) for b in big if b > a)}
    kept = Counter({a: k for a, k in amounts.items() if a not in half and a not in theirs}) or amounts
    top, n = usual(kept), sum(kept.values())
    return Read(top, n, kept[top] / n, middle(kept), n_all, max(theirs, key=lambda a: (amounts[a], a)) if theirs else None)


def middle(amounts: Counter) -> int:
    """The middle line's amount, of an even number the lower of the two."""
    return sorted(amounts.elements())[(sum(amounts.values()) - 1) // 2]


class Change(NamedTuple):
    """A price that moved inside a year of service: the day of the first line at the price since, the usual amount before and since, and the lines
    on each side, up to the next change."""
    day: str
    before: int
    now: int
    n_before: int
    n_now: int


def whole(lines: list[Line], code: str) -> tuple[list[Line], int]:
    """The payments on one side of a change that can say its price, and how many of the others count toward the five that takes. For a procedure
    Medicare halves, a second one of the day at 40 to 60 percent of an amount paid on that side says nothing of the price; but one odd payment makes no
    second procedures of many: 3 are at that amount, or as many as at the half. Nor does half of an amount that 3 or more are at, though nothing on
    file says what else was done that day. Where 3 or more say the price, those at half of it count toward the five: of that price and no other (one
    paid at half of the price since says nothing of the price before, however near the two are)."""
    if code not in HALVED or not lines:
        return lines, 0
    amounts = Counter(l.per for l in lines)
    kept = [l for l in lines if not any(within(l.per, a, SECOND_PAID if l.beside else ABOUT_HALF) and (
        n >= FULL_LINES or l.beside and n >= amounts[l.per]) for a, n in amounts.items())]
    said = Counter(l.per for l in kept)
    top = usual(said)
    return kept, sum(near(2 * l.per, top) for l in lines) - sum(near(2 * l.per, top) for l in kept) if said[top] >= FULL_LINES else 0


def one_that_moved(code: str, before: tuple[int, list[Line]], since: tuple[int, list[Line]]) -> bool:
    """Whether two prices, each with the payments on its side, can be one that moved. For a procedure Medicare halves, never where one is about half
    of the other; at 40 to 60 percent only where at least half of the payments at the lower one are for the procedure alone that day; and under 70
    percent only where something shows the lower one to be a price itself: a payment for the procedure alone, or a second one at half of it."""
    (low, lines), (high, _lines) = sorted((before, since), key=lambda side: side[0])
    if code not in HALVED or low >= NEAR_ENOUGH * high:
        return True
    alone = [not l.beside for l in lines if near(l.per, low)]
    if within(low, high, SECOND_PAID):
        return not within(low, high, ABOUT_HALF) and 2 * sum(alone) >= len(alone)
    return any(alone) or any(within(l.per, low, SECOND_PAID if l.beside else ABOUT_HALF) for l in lines)


def moved_for_them(theirs: list[Line], since: list[Line], now: int) -> bool:
    """Whether the lines since a change show that the price moved for those who were paid the one before: half of the lines are theirs, or 3 are and 60
    percent of theirs are at the price since, and not as many at another. Where only others came with a price of their own, nobody's price moved."""
    return not paid_another(theirs, now) and (
        2 * len(theirs) >= len(since) or len(theirs) >= FULL_LINES and sum(near(l.per, now) for l in theirs) >= PRICE_SHARE * len(theirs))


def paid_another(theirs: list[Line], now: int) -> bool:
    """Whether the lines since show that the price did not move for those who were paid the one before: 3 or more are theirs, and 60 percent of those
    are at another price than the one since. That one is then others' own, whatever the service."""
    return len(theirs) >= FULL_LINES and sum(not near(l.per, now) for l in theirs) >= PRICE_SHARE * len(theirs)


def whose_since(code: str, lines: Iterable[Line], day: str, before: int, until: str = "9999-99") -> tuple[list[Line], list[Line]]:
    """The lines since a day, up to the next change, that can say a price: those of clinicians who had a line at the price before, and all of them.
    A line that names nobody counts as one of before."""
    lines = [l for l in lines if in_calendar(l.day)]
    here = {None} | {l.who for l in lines if l.day < day and near(l.per, before)}
    since = whole([l for l in lines if day <= l.day < until], code)[0]
    return [l for l in since if l.who in here], since


def by_the_same_clinicians(code: str, lines: Iterable[Line], day: str, before: int, now: int, until: str = "9999-99") -> bool:
    """Whether a price moved on a day by whose the lines since are, up to the next change: those of clinicians who had a line at the price before have
    to say so (moved_for_them). A new clinician with a price of their own moves nobody's price. The price of a drug, a skin substitute, a test or
    radiation is as a rule not its clinician's, so there only payments that say otherwise (paid_another) are heard."""
    theirs, since = whose_since(code, lines, day, before, until)
    return moved_for_them(theirs, since, now) or not own_service(code) and not paid_another(theirs, now)


def changes(lines: Iterable[Line], code: str) -> list[Change]:
    """When the price moved in a set of lines of one year, by the day of service and what one unit was allowed. The year is cut by the day into
    stretches of one price each, so that the fewest lines lie at another price than their stretch's; a stretch that does not say its price is
    joined to its neighbour. Two prices paid side by side all year are no change, nor is a new clinician's own, nor what comes before one that is none:
    the price now has to follow from the last. A payment at half is in its place in a stretch of the whole price (`whole`)."""
    lines = sorted((l for l in lines if in_calendar(l.day)), key=lambda l: l.day)
    amounts, prices = Counter(l.per for l in lines), []
    for a in sorted(amounts, key=lambda a: (-amounts[a], -a)):
        if amounts[a] >= MOVE_AMOUNT_LINES and len(prices) < MOVE_AMOUNTS and not any(near(a, price) for price in prices):
            prices.append(a)
    if len(prices) < 2 or len(lines) < MOVE_LINES:
        return []
    price_of = {a: next((price for price in prices if near(a, price)), None) for a in amounts}
    by_day: dict[str, Counter] = defaultdict(Counter)       # day -> {price: how many lines would be out of place in a stretch of it}
    begins: dict[str, set] = defaultdict(set)               # day -> the prices with a line that day
    for l in lines:
        begins[l.day].add(price_of[l.per])
        by_day[l.day].update(price for price in prices if price_of[l.per] not in (None, price) and not (     # (None: at none of these prices)
            code in HALVED and within(l.per, price, SECOND_PAID if l.beside else ABOUT_HALF)))
    # the best cut of the days so far that ends at each price: the lines out of place, with 2 for each change; its stretches; the day each began
    # (of two cuts as good in both, the one that says the change sooner), and the price of each
    best = {price: (0, 1, ("",), (price,)) for price in prices}
    for day, of in by_day.items():
        cost, n, begun, at = min(best.values())         # (a stretch that begins today follows the best cut so far, at whatever price that one is)
        for price in prices:
            way = min(best[price], (cost + MOVE_WORTH, n + 1, (*begun, day), (*at, price))) if price in begins[day] else best[price]
            best[price] = way[0] + of[price], *way[1:]
    _cost, _n, begun, at = min(best.values())
    stretches = [(price, begin, [l for l in lines if begin <= l.day < end]) for price, begin, end in zip(at, begun, (*begun[1:], "9999-99"))]

    def of_whole(side: list[Line]) -> Counter:
        return Counter(l.per for l in whole(side, code)[0])

    def says(price: int, side: list[Line]) -> bool:
        (kept, more), of = whole(side, code), of_whole(side)
        return len(kept) + more >= FEW_LINES and of[usual(of)] >= PRICE_SHARE * len(kept) and near(usual(of), price)

    def join(i: int, price: int) -> None:               # (a stretch and the one after it, at the price of one of the two)
        stretches[i:i + 2] = [(price, stretches[i][1], stretches[i][2] + stretches[i + 1][2])]
    if code in HALVED:                                  # (a stretch cut at a whole price that hardly anyone was paid is of the half)
        stretches = [(price_of[usual(of_whole(side))] or price, begin, side) for price, begin, side in stretches]
    while len(stretches) > 1:
        same = [i for i in range(len(stretches) - 1) if stretches[i][0] == stretches[i + 1][0] or code in HALVED and within(
            *sorted((stretches[i][0], stretches[i + 1][0])), ABOUT_HALF)]           # (a price and its half are one)
        if same:
            join(same[0], max(stretches[same[0]][0], stretches[same[0] + 1][0]))
            continue
        silent = [i for i, (price, _begin, side) in enumerate(stretches) if not says(price, side)]
        if not silent:
            break
        i = max(silent[-1] - 1, 0)                      # (joined to the one before it, and the year's first to the one after)
        join(i, stretches[i if silent[-1] else 1][0])
    for i in range(1, len(stretches)) if code in HALVED else ():            # (halves from before the first payment of a price are of the side before)
        (was, start, earlier), (price, _begin, later) = stretches[i - 1:i + 1]
        begin = min((l.day for l in later if price_of[l.per] == price), default=_begin)
        stretches[i - 1:i + 1] = [(was, start, earlier + [l for l in later if l.day < begin]), (price, begin, [l for l in later if l.day >= begin])]

    def lines_at(price: int, elsewhere: bool = False) -> int:           # (elsewhere: in the stretches of another price)
        return sum(k for at, _begin, side in stretches if not (elsewhere and at == price) for a, k in of_whole(side).items() if price_of[a] == price)
    told: list[Change] = []
    evidence = [l for _price, _begin, side in stretches for l in whole(side, code)[0]]
    for (was, _begin, earlier), (now, day, later) in reversed(list(itertools.pairwise(stretches))):
        before, since = of_whole(earlier), of_whole(later)
        if any(MOVE_ASTRAY * lines_at(price, elsewhere=True) > lines_at(price) for price in (was, now)) or not one_that_moved(
                code, (usual(before), earlier), (usual(since), later)) or not by_the_same_clinicians(
                code, evidence, day, usual(before), usual(since), told[0].day if told else "9999-99"):
            break
        told.insert(0, Change(day, usual(before), usual(since), sum(before.values()), sum(since.values())))
    return told


class ListMove(NamedTuple):
    """A price list's price that moved inside a year: the day, what it was before and since, and what a plan on the list goes by now: (cents,
    lines, share), or None where too few payments since say it."""
    day: str
    before: int
    now: int
    listed: tuple[int, int, float] | None


def not_a_pas(of: dict) -> Counter:
    return of.get("physician", NOBODY) + of.get(None, NOBODY)


def physicians_alone(of: dict, code: str) -> bool:
    """Whether a physician's price is read on the payments to known physicians alone. It is read on all that are not known to be a PA's
    or NP's; but visits that name nobody can be a PA's most of the time, and their 85 percent would pass for the physicians' price. So
    five payments or more to known physicians say it alone where 60 percent of them agree on another amount than all together."""
    doctors = of.get("physician", NOBODY)
    if not own_service(code) or sum(doctors.values()) < FEW_LINES:
        return False
    known = read(doctors, code)
    return known.share >= PRICE_SHARE and not near(known.cents, read(not_a_pas(of), code).cents)


def on_known_alone(of: dict, code: str) -> bool:
    """Whether a physician's price was read on the payments to known physicians and on no others: so too where the payments to all that
    are not known to be a PA's or NP's do not agree on one amount."""
    doctors = of.get("physician", NOBODY)
    return own_service(code) and sum(doctors.values()) >= FEW_LINES and (
        physicians_alone(of, code) or read(not_a_pas(of), code).share < PRICE_SHARE)


def pas_alone(of: dict, code: str) -> bool:
    """Whether only PAs' and NPs' payments were left to read a price on: that is no physician's price."""
    return own_service(code) and sum(not_a_pas(of).values()) < FEW_LINES and bool(of.get("pa_np"))


def whose(clinician: str) -> set[str | None]:
    """The types of clinician whose payments say a row's price: a PA's or NP's say theirs, all not known to be a PA's or NP's a physician's."""
    return {"physician", None} if clinician == "physician" else {None if clinician == "unnamed" else clinician}


def changed_on(clinician: str, on_known: bool) -> list[set]:
    """The lines a change of a price is looked for on, one set after the other. A physician's: all not known to be a PA's or NP's, then those of
    known physicians; and only these where the whole year's price was read on them alone."""
    return [whose(clinician), {"physician"}][on_known:] if clinician == "physician" else [whose(clinician)]


def by_steps(of: dict, code: str, clinician: str, listed: tuple[int, int, float] | None, more: int = 0) -> tuple[str, int | None, int, float | None]:
    """A row's price by the steps of 3.3: (where it is from, cents, the lines behind it, their share), from a plan's own amounts by type of
    clinician, and from what its price list pays (cents, lines, share), where it says so. `more`: second procedures that count toward its five."""
    mine, doctors = sum((of.get(kind, NOBODY) for kind in whose(clinician)), Counter()), of.get("physician", NOBODY) if clinician == "physician" else NOBODY
    if clinician == "physician" and physicians_alone(of, code):
        mine = doctors
    every = read(mine, code) if mine else None
    got = every if sum(mine.values()) + more >= FEW_LINES else None
    if got and got.share < PRICE_SHARE and sum(doctors.values()) >= FEW_LINES:
        got = read(doctors, code)           # (where all do not agree, the known physicians' alone may)
    if got and got.n >= PRICE_LINES and got.share >= PRICE_SHARE:
        return "plan", got.cents, got.n, got.share
    n = every.n if every else 0
    if n >= PRICE_LINES:
        return "differ", None, n, None
    if listed and 2 * sum(k for a, k in mine.items() if near(a, listed[0])) >= n:
        return ("list", *listed)
    return ("few", got.cents, got.n, got.share) if got and got.n + more >= FEW_LINES else ("none", None, n, None)


def compared(source: str, share: float | None) -> bool:
    """Whether a price counts in a plan's percent, its gain and its share compared: its own or its list's, or one read on 5 to 19
    payments when 60 percent of them or more are at one amount."""
    return source in ("plan", "list") or source == "few" and (share or 0) >= PRICE_SHARE


def list_price(of: dict, code: str) -> tuple[Read, int | None, bool] | None:
    """Detection's own record of a price list (det.yard), from its lines' amounts by type of clinician: (the price, what it pays a
    PA or NP where their own lines show it, whether those show the full price). None under five lines."""
    every = sum(of.values(), Counter())
    if sum(every.values()) < FEW_LINES:
        return None
    if not own_service(code):
        return read(every, code), None, False
    pas, doctors, got = of.get("pa_np", NOBODY), of.get("physician", NOBODY), None
    if sum(not_a_pas(of).values()) >= FEW_LINES:
        got = read(not_a_pas(of), code)
        if got.share < PRICE_SHARE and sum(doctors.values()) >= FEW_LINES:
            got = read(doctors, code)
    got = (got or read(every, code, pas))._replace(n_all=sum(every.values()))
    if got.set_apart is None and sum(pas.values()) >= FEW_LINES:
        usual = max(pas, key=lambda a: (pas[a], a))
        if near(usual, got.cents):
            return got, None, True
        if within(usual, got.cents, PA_OF):
            return got, usual, False
    return got, got.set_apart, False


def the_lists(of: dict, code: str) -> tuple[Read, int | None, bool] | None:
    """A price list's price as the map has it: detection's reading, but on known physicians alone where they say another price."""
    if not physicians_alone(of, code):
        return list_price(of, code)
    price, pas, full = list_price({kind: amounts for kind, amounts in of.items() if kind is not None}, code)
    return price._replace(n_all=sum(sum(amounts.values()) for amounts in of.values())), pas, full


class Map:
    """The map's tables, as the build left them in the store."""

    def __init__(self, conn: sqlite3.Connection):
        self.info, self.error = meta(conn, "imap:info"), meta(conn, "imap:error")
        self.plans = {r["plan_id"]: r for r in rows(conn, "SELECT * FROM imap_plans")}
        self.said = {(plan, plain(name)) for plan, r in self.plans.items() for name in json.loads(r["payer_names"] or "[]")}     # (a plan, a payer's name on it)
        self.lists = {r["list_id"]: r for r in rows(conn, "SELECT * FROM imap_lists")}
        self.uses = {(r["plan_id"], r["use"]): r for r in rows(conn, "SELECT * FROM imap_uses")}
        self.prices = {(r["list_id"], (r["code"], r["part"], r["place"]), r["year"]): r for r in rows(conn, "SELECT * FROM imap_list_prices")}
        self.cells = {r["cell_id"]: r for r in rows(conn, "SELECT * FROM imap_cells ORDER BY cell_id")}
        self.offices = {r["office_id"]: r for r in rows(conn, "SELECT * FROM imap_offices")}
        self.items = rows(conn, "SELECT * FROM imap_items ORDER BY finding_id")
        self.moves = {(r["cell_id"], r["day"], r["inside"]): r for r in rows(conn, "SELECT * FROM imap_moves ORDER BY cell_id, day")}
        self.lines = conn.execute("SELECT line_key, cell_id, year, per_cents, priced, npi, office_id, day, units, charge_cents, beside FROM imap_lines").fetchall()

    def list_of(self, plan: str | None) -> str | None:
        """The price list all of a row's lines are paid by; None for a fold across lists, and for lines with no row."""
        return (self.plans.get(plan) or {}).get("list_id")


def service_of(cell: dict) -> tuple[str, str, str]:
    return cell["code"], cell["part"], cell["place"]


def named(cell: dict) -> str:
    """A code row, as a person finds it on the page."""
    code, part, place = service_of(cell)
    return (f"plan {shown('id', cell['plan_id'])}, {shown('code', code)}{'-' + shown('word', part) if part else ''}, {shown('word', place)}, "
            f"{shown('word', cell['clinician'])}")


def line_named(l: Line) -> str:
    return f"line {shown('line', l.key)}, {shown('code', l.code)}"


def people(lines: Iterable[Line]) -> int:
    """How many patients lines are of. A line that does not say whose it is adds nobody."""
    return len({l.person for l in lines if l.person})


def at_least(n: int, wrong: int) -> float:
    """What a random sample shows with 95 percent certainty: the share that is right is at least this."""
    if wrong >= n:
        return 0.0
    low, high = 0.0, 1.0
    for _ in range(50):
        right = (low + high) / 2
        chance, term = 0.0, right ** n              # of finding this few wrong, were only `right` of them right
        for k in range(wrong + 1):
            chance, term = chance + term, term * (n - k) / (k + 1) * (1 - right) / right if right else 0.0
        low, high = (right, high) if chance < 0.05 else (low, right)
    return low


class Check:
    """The points of 9.4, in order. Each compares, and says on a Point of its own what it found."""

    def __init__(self, conn: sqlite3.Connection):
        self.conn, self.map, self.store = conn, Map(conn), Store(conn)
        self.lines = list(self.store.lines.values())
        self.points: list[Point] = []
        self.locked = {str(y) for y in meta(conn, "archive:locked_years", [])}      # detection keeps these years' prices as they were
        self.named_lists = {r["list_id"] for r in self.map.plans.values() if not r["fold"]}
        self.told: dict[tuple, tuple] = {}      # (plan, service, clinician, year) -> its price by the steps of 3.3, and how it moved that year
        self.moves_of: dict[tuple, dict] = {}   # (list, service, year) -> how its price moved that year, by type of clinician
        self.doubted: set[tuple] = set()        # price lists of years with bills gone, read the other way (_verdict)
        self.on_the_sum: set[int] = set()       # rows whose services before a change the map turns into the price since all at once (_expected)

    def point(self, title: str) -> Point:
        self.points.append(Point(title))
        return self.points[-1]

    # ------------------------------------------------------------------------------------------------------------- the run
    def the_run(self) -> None:
        p, info = self.point("The run the map was made from"), self.map.info
        p.say(f"Built {shown('time', info.get('built_at'))}, in {shown('count', info.get('seconds'))} seconds by its own count.")
        newest = self.conn.execute("""SELECT run_id, version FROM detection_runs WHERE finished_at IS NOT NULL
                                      ORDER BY finished_at DESC, run_id DESC LIMIT 1""").fetchone()
        if not newest or newest[0] != info.get("run_id"):
            p.fault("a newer analysis is on file: the map's prices are an older one's")
        elif newest[1] != info.get("detect_version"):
            p.fault("the map names another version of detection than its run does")
        if info.get("version") != MAP_VERSION:
            p.fault("the map is of another version than this check knows: bring the check up to it, then run it again")
        if self.map.error:
            p.fault("the last build stopped: these tables are an older one's")
        for c in info.get("checks") or []:
            if c.get("missed"):
                p.fault("the build's own checks missed something", n=c["missed"])
        self.made_on = str(info.get("built_at") or "")[:10] or "9999"
        days = [min(d, self.made_on) for (d,) in self.conn.execute("SELECT DISTINCT payment_date FROM transactions WHERE superseded = 0") if in_calendar(d or "")]
        on_file = max(days, default="")                         # (a payment dated after today counts as today's)
        feed = meta(self.conn, "feed:date").get("date") or on_file
        if on_file > feed:
            p.because("payments dated after the day the feed reaches (a hole in it, or payers that are behind)", n=self.conn.execute(
                "SELECT COUNT(*) FROM transactions WHERE superseded = 0 AND payment_date > ?", (feed,)).fetchone()[0])
        if (info.get("newest_payment") or "") != feed:
            p.fault("the map says the feed reaches another day than detection does")
        last = month_plus(feed, -1) if feed else ""
        self.months = (month_plus(last, -11), last) if feed else ("", "")
        self.real_months = {m for m in {l.month for l in self.lines} if in_calendar(m + "-01") and m <= self.made_on[:7]}
        first = min(self.real_months, default="")
        months = info.get("months") or {}
        if months.get("to", last) != last or months.get("from", self.months[0]) not in {self.months[0], max(first, self.months[0])}:
            p.fault("the year is not the 12 full months before the newest payment's",
                    f"{shown('month', months.get('from'))} to {shown('month', months.get('to'))}, here {self.months[0]} to {last}")
        # a line dated after its own payment, after today or on a day no calendar has never sets the newest year
        newest_year = max((l.year for l in self.lines if in_calendar(l.day) and l.day <= min(l.paid_on or self.made_on, self.made_on)), default=None)
        if info.get("price_year") != newest_year:
            p.fault("the year the prices are read in is not the newest year of service", f"{shown('year', info.get('price_year'))}, here "
                    f"{shown('year', newest_year)}")
        self.year = newest_year
        p.say(f"The year is {self.months[0]} to {self.months[1]}; prices are read in {shown('year', self.year)}, or the year before.")

    def in_year(self, l: Line) -> bool:
        return self.months[0] <= l.month <= self.months[1]

    def _kept(self, l: Line) -> bool:
        """Whether the map keeps a line behind its row: those of the two years a price is read in, and those paid in the last 24 months."""
        by_year = bool(self.year) and l.year >= str(int(self.year) - 1)
        return by_year or not self.months[1] or bool(l.month) and months_between(l.month, self.months[1]) < LINES_MONTHS

    # ------------------------------------------------------------------------------- point 1: lines, paid cents, allowed cents
    def the_money(self) -> None:
        p = self.point("1. Every line of the store, its paid cents, and what the year allowed")
        self._place(p)
        self._uses(p)
        self._one_use_each(p)
        self._too_small(p)
        self._nobodys_number(p)
        self._amounts()
        self._line_by_line(p)
        self._rows_add_up(p)
        self._bridge(p)

    def _of_one_day(self) -> None:
        """Medicare's rule of 2027 is Medicare's and the Medicare Advantage plans'. Under it nothing on the claim shows the full price."""
        for l in self.lines:
            if l.same_day:
                kind = (self.map.plans.get(l.plan) or {}).get("kind")
                l.same_day = kind.startswith("medicare") if kind else l.words[2] in ("16", "MA", "MB")
                l.per = None if l.same_day else l.per

    def _place(self, p: Point) -> None:
        """Each line's plan. The map's rows say it for the lines behind them, and what decides a plan (the payer's name and id, the
        filing code, the contract class and the group) is then one plan's alone: it says it for the other lines that carry the same."""
        votes: dict[tuple, Counter] = defaultdict(Counter)
        for key, cell_id, *claimed in self.map.lines:
            l, cell, where = self.store.lines.get(key), self.map.cells.get(cell_id), f"line {shown('line', key)}"
            if l is None:
                p.fault("a line on a row that the store hides as a copy" if key in self.store.copies else
                        "a line on a row whose remittance is not on file" if key in self.store.orphans else
                        "a line on a row that is not in the store", where)
            elif cell is None:
                p.fault("a line on a row that is not there", where)
            elif l.cell is not None:
                p.fault("a line counted twice", f"{line_named(l)}: {named(self.map.cells[l.cell])}; {named(cell)}", l.allowed)
            else:
                l.cell, l.claimed = cell_id, claimed
                votes[l.words][cell["plan_id"]] += 1
        plan_of = {}
        for words, plans in votes.items():
            ranked = plans.most_common()
            plan_of[words] = ranked[0][0]
            for plan, n in ranked[1:]:
                p.fault("lines of one payer, contract class and group under two plans", f"plan {shown('id', ranked[0][0])}, and {n:,} under "
                        f"plan {shown('id', plan)}", n=n)
        # an employer's group is no part of a plan, unless it pays prices of its own, and none is found to on fewer than 10 lines. So
        # a line of another, small group is of the plan of the others with its payer, filing code and class
        full = Counter(g for l in self.lines if l.per is not None for g in self._groups(l.words))
        small = {words: all(full[g] < OWN_PRICES_MIN for g in self._groups(words)) for words in {l.words for l in self.lines}}
        alike: dict[tuple, set] = defaultdict(set)
        for words, plan in plan_of.items():
            if small[words]:
                alike[words[:4]].add(plan)
        for l in self.lines:
            l.plan = plan_of.get(l.words)
            if l.plan is None and small[l.words] and len(alike.get(l.words[:4], ())) == 1:
                l.plan = next(iter(alike[l.words[:4]]))
        self._of_one_day()
        self._insurers()
        # what a plan is made of: one contract class and one type, for a row that is not a fold; and a payer is one insurer
        classes, groups, insurers = defaultdict(set), defaultdict(list), defaultdict(set)
        for words, plan in plan_of.items():
            row = self.map.plans.get(plan) or {}
            if not row:
                p.fault("a row of a plan that is not in the list of plans", f"plan {shown('id', plan)}")
            if not row.get("fold"):
                classes[plan].add(words[3])
                groups[plan].append(self._groups(words))
            if row.get("fold") != "all":
                insurers[words[:2]].add(row.get("insurer_id"))
        # an employer group that detection found to pay prices of its own is one row, on a price list apart: whatever classes and types
        # its lines have, and with the lines of its plan that no claim gives a group for
        self.apart = {plan for plan in classes if (self.map.lists.get(self.map.list_of(plan)) or {}).get("apart")}
        for plan, of in classes.items():
            with_a_group = [g for g in groups[plan] if g]
            if len(of) > 1 and not (plan in self.apart and with_a_group and set.intersection(*with_a_group)):
                p.fault("a plan's row holds more than one contract class", f"plan {shown('id', plan)}: {len(of)} classes")
        p.because("a payer whose lines are under more than one insurer (its contract classes, ids or groups name them)",
                  n=sum(len(of) > 1 for of in insurers.values()))

    def _insurers(self) -> None:
        """Which insurer answered each line: its plan's; of a line of no plan, the one most lines of the same payer are under, or the one whose plans
        give the payer's name (one it has not used in two years is on no row's lines), else its payer."""
        votes: dict[Any, Counter] = defaultdict(Counter)
        under: dict[str, set] = defaultdict(set)
        for plan, name in self.map.said:
            under[name].add(self.map.plans[plan]["insurer_id"])
        for l in self.lines:
            l.insurer = (self.map.plans.get(l.plan) or {}).get("insurer_id")
            if l.insurer:
                for payer in ((l.payer, l.payer_id), l.payer):
                    votes[payer][l.insurer] += 1
        most = {payer: of.most_common(1)[0][0] for payer, of in votes.items()}
        for payer in {l.payer for l in self.lines} - most.keys():
            if len(of := under.get(plain(payer), ())) == 1:
                most[payer] = next(iter(of))
        for l in self.lines:
            l.insurer = l.insurer or most.get((l.payer, l.payer_id)) or most.get(l.payer) or l.payer or l.payer_id

    @staticmethod
    def _groups(words: tuple) -> set[str]:
        """The employer groups a line's remittance names, or where it names none, its 837s."""
        return {words[4]} if words[4] else {group for _payer, group in words[5]}

    def _too_small(self, p: Point) -> None:
        """The lines on no row must be of plans too small to name, and those have fewer than 11 patients all together: more than that
        make a row of their own, whoever insures them (3.2, the last fold)."""
        lost = [l for l in self.lines if l.plan is None]
        if people(l for l in lost if l.use in YEAR_USES and self.in_year(l)) >= MIN_PATIENTS:
            p.fault("lines of 11 patients or more in the year's money that are on no row of any plan")
        # one with nothing in the year is as large as all its lines on file make it, where no other line of the payer is in the year
        seen = {v for l in self.lines if self.in_year(l) for v in (l.payer, l.payer_id) if v}
        quiet: dict[tuple, list[Line]] = defaultdict(list)
        for l in lost:
            if l.per is not None and self._kept(l) and not {l.payer, l.payer_id} & seen:
                quiet[l.words[:4]].append(l)
        p.fault("a plan with 11 patients or more, none of them in the year, that has no row", n=sum(people(of) >= MIN_PATIENTS for of in quiet.values()))

    @staticmethod
    def _service(l: Line) -> tuple:
        """What a line answers for, and whose answer it is: two lines with the same are two answers to one service."""
        return l.bill, l.code, l.part, l.day, l.insurer

    def _uses(self, p: Point) -> None:
        """Each line's use: the first of 3.1 that fits. An insurer's payment as the second one is no price of the service, and what it took
        back is no longer what it pays, so no price is read on those two (l.rate keeps what detection reads on them)."""
        self._listed_again(p)
        since = self._answered_since(p)
        for l in self.lines:
            l.rate = l.per
            if not l.code:
                l.use = "no_code"
            elif l.status == "22" or l.paid < 0:
                l.use = "reversal"
            elif l.status in SECOND or self._as_second(l):
                l.use = "second"
            elif l.status not in (*PRIMARY, "4"):
                l.use = "other"
            elif l.on_patient:
                l.use = "replaced" if l.key in since else "patient"
            elif l.status == "4" or not l.paid:
                l.use = "nothing"
            elif l.key in self.held or not l.stands:
                l.use = "replaced"
            else:
                l.use = "no_allowed" if l.allowed <= 0 else "special" if l.per is None else "full"
            if l.use in ("second", "replaced"):
                l.per = None

    def _as_second(self, l: Line) -> bool:
        """Paid as a second insurer whatever claim status it was sent with: the reason on it says that another one answered first. Not where
        that reason is the insurer's own payment before, which the claim lists again."""
        return l.status in PRIMARY and l.paid > 0 and l.after and l.claim not in self.its_own

    def _listed_again(self, p: Point) -> None:
        """The payments a later answer of the same insurer lists once more (self.held). It says on its lines what it paid before and takes
        that off at the claim, so that the claim pays nothing, or only the difference: the visit is one, and its newest answer counts.
        Claim by claim, as they were paid: each line of such a claim takes the place of the newest payment of its service before it, as
        far as the money the claim takes off goes. And the claims that hold what was paid as first insurer (self.its_own)."""
        self.held: set[str] = set()
        self.its_own: set[str] = set()
        # (interest is in what a claim was paid, so what it says it takes off can be more than it was paid less than its lines)
        off = {claim: max(-beside, taken) for claim, (beside, taken, status) in self.store.claims.items() if beside < 0 and status in (*PRIMARY, "4")}
        asked = {self._service(l) for l in self.lines if l.claim in off} if off else set()
        answers: dict[tuple, list[Line]] = defaultdict(list)            # (of one day the claims that take money off come last)
        for l in self.lines if asked else ():
            if l.status in (*PRIMARY, "4") and (l.claim in off or l.stands) and self._service(l) in asked:
                answers[l.paid_on, l.claim in off, l.claim].append(l)
        before: dict[tuple, list[Line]] = defaultdict(list)             # service -> its payments that stand, the newest last
        for (_day, takes_off, claim), of in sorted(answers.items(), key=lambda kv: kv[0]):
            of.sort(key=lambda l: l.key)
            if takes_off:
                every = [x for service in {self._service(l) for l in of} for x in before[service]]
                # where the money does not go round, whose payment it holds is not said: the reading with the fewest lines in another place
                # than on the map, of the claim's own order and of those first whose payment the map has on no row
                ways = [self._holds(order, off[claim], before) for order in (
                    of, sorted(of, key=lambda l: any(x.cell is not None for x in before[self._service(l)][-1:])))]
                held = min(ways, key=lambda way: sum((x.cell is None) != (x in way) for x in every))
                if {x.key for x in held} != {x.key for x in ways[0]}:
                    p.because("a claim that takes off less than its lines list again: whose payments those are is not said, and the rows tell")
                for x in held:
                    before[self._service(x)].remove(x)
                    self.held.add(x.key)
                    if x.claim in self.its_own or not x.after:
                        self.its_own.add(claim)
            for l in of:
                if l.stands:
                    before[self._service(l)].append(l)

    def _holds(self, lines: list[Line], left: int, before: dict[tuple, list[Line]]) -> list[Line]:
        """The payments that a claim's lines take the place of, one line after the other, until the money it takes off is spent."""
        held: list[Line] = []
        for l in lines:
            if l.paid > 0 and not l.stands:
                continue                # (this answer was itself taken back: what was paid before it stands)
            one = next((x for x in reversed(before[self._service(l)]) if x not in held and x.stands <= left), None)
            if one:
                held.append(one)
                left -= one.stands
        return held

    def _answered_since(self, p: Point) -> set[str]:
        """Of the lines left whole to the patient, those that are not what the insurer says now. Only its newest answer to a service
        counts, as first insurer: a payment, or again all of it on the patient. A denial is no such answer: what stood goes on standing.
        And an entry taking such an answer back, after that newest day, takes back one: the newest with the charge it states below zero. It
        pays nothing back itself: one that does is of a payment, which the ledger answers for."""
        of: dict[tuple, list[Line]] = {self._service(l): [] for l in self.lines if l.on_patient}
        for l in self.lines if of else ():
            if l.status in (*PRIMARY, "22") and (lines := of.get(self._service(l))) is not None:
                lines.append(l)
        gone: set[str] = set()
        for lines in of.values():
            last = max(l.paid_on for l in lines if l.on_patient or l.status in PRIMARY and l.paid > 0 and not self._as_second(l))
            stand = {l.key: l for l in lines if l.on_patient and l.paid_on == last}
            gone |= {l.key for l in lines if l.on_patient and l.key not in stand}
            for entry in lines:
                if entry.status == "22" and not entry.paid and entry.paid_on > last:
                    fits = [l for l in stand.values() if l.charge == -entry.charge]
                    if fits:
                        newest = max(fits, key=lambda l: l.key)
                        taken = newest if newest.cell is None else max(fits, key=lambda l: (l.cell is None, l.key))
                        if taken is not newest:
                            p.because("two answers of one day that an entry taking one back fits alike: the rows tell which the build took")
                        gone.add(stand.pop(taken.key).key)
        return gone

    def _figures(self, l: Line) -> tuple[int, ...]:
        """A line's part of a row of imap_uses, in the order of FIGURES."""
        return (1, l.paid, 1, l.charge, l.allowed, l.paid, l.patient) if self.in_year(l) else (1, l.paid, 0, 0, 0, 0, 0)

    def _one_use_each(self, p: Point) -> None:
        """Every line under one use: the store's own totals by use beside the map's, then plan by plan."""
        theirs: dict[str, list[int]] = {u: [0] * 7 for u in USES}
        for (_plan, use), r in self.map.uses.items():
            if use not in theirs:
                p.fault("a use that 3.1 does not have", shown("word", use), r["paid_cents"], r["lines"])
                continue
            theirs[use] = [a + (r[f] or 0) for a, f in zip(theirs[use], FIGURES)]
        own: dict[str, list[int]] = {u: [0] * 7 for u in USES}
        for l in self.lines:
            of = own[l.use]
            for i, x in enumerate(self._figures(l)):
                of[i] += x
        own["orphan"][:2] = len(self.store.orphans), sum(self.store.orphans.values())
        lines, cents = sum(of[0] for of in own.values()), sum(of[1] for of in own.values())
        on_file, on_file_cents = self.conn.execute("SELECT COUNT(*), COALESCE(SUM(paid_cents), 0) FROM lines").fetchone()
        copies, copies_cents = len(self.store.copies), sum(self.store.copies.values())
        p.say(f"{on_file:,} lines on file, {money(on_file_cents)} paid: {lines:,} lines ({money(cents)}) stand, {copies:,} ({money(copies_cents)}) are copies.")
        if (lines + copies, cents + copies_cents) != (on_file, on_file_cents):
            p.fault("this check did not give every line one use")
        moved = self._archived_since()
        gap = sum(of[0] for of in theirs.values()) - lines
        gone = gap if 0 < gap <= moved else 0
        if gone:
            p.because("lines the archive moved out of the store after the map was made (their dollars cannot be checked here)", n=gone)
        info = self.map.info
        if (info.get("copies_lines"), info.get("copies_paid_cents")) != (copies, copies_cents):
            p.fault("the copies the map counts are not the store's", f"{shown('count', info.get('copies_lines'))}, here {copies:,}")
        if not gone and (info.get("lines"), info.get("paid_cents")) != (lines, cents):
            p.fault("the lines or paid cents the map says it was made of are not the store's",
                    f"{shown('count', info.get('lines'))} lines, here {lines:,}")
        wrong = 0
        for use in USES:            # (whether a line whose remittance is not on file has a year is not said)
            pairs = list(zip(FIGURES, theirs[use], own[use]))[2 if gone else 0:2 if use == "orphan" else None]
            bad = [(f, a, b) for f, a, b in pairs if a != b]
            wrong += bool(bad)
            if bad:
                p.fault("a use whose lines or dollars are not the store's", f"{use}: " + ", ".join(
                    f"{f} {self._as(f, a)}, here {self._as(f, b)}" for f, a, b in bad), sum(a - b for f, a, b in bad if f == "paid_cents"))
        p.same("Uses, over all plans (lines, paid cents and the year's figures)", len(USES), wrong)
        self._beside_the_lines(p, moved)
        self._plan_by_plan(p)

    def _beside_the_lines(self, p: Point, moved: int) -> None:
        """What was paid or taken at claims themselves, on none of their lines, which the map only counts."""
        beside = [cents for cents, _taken, _status in self.store.claims.values() if cents]
        there, here = [self.map.info.get(k) for k in ("claims_beyond_n", "claims_beyond_cents")], [len(beside), sum(beside)]
        p.say(f"At claims themselves, on no line: {money(here[1])} on {here[0]:,} claims, which the map counts beside its lines.")
        if there != here and moved:
            p.unsure("the money at claims themselves, since the archive moved claims out of the store after the map was made")
        elif there != here:
            p.fault("the money paid or taken at claims themselves is not the store's", f"{shown('count', there[0])} claims, "
                    f"{self._as('cents', there[1])}, here {here[0]:,}, {money(here[1])}", (there[1] or 0) - here[1])

    @staticmethod
    def _as(field: str, value: int | None) -> str:
        return "none" if value is None else money(value) if field.endswith("cents") else f"{value:,}"

    def _archived_since(self) -> int:
        if "archive_bills" not in self.store.tables:
            return 0
        return self.conn.execute("SELECT COALESCE(SUM(lines), 0) FROM archive_bills WHERE archived_at >= ?",
                                 (str(self.map.info.get("built_at") or "9"),)).fetchone()[0]

    def _plan_by_plan(self, p: Point) -> None:
        """The same by plan. The year's money is on rows, so there it has to be equal. Of the other uses the store can place only
        the lines whose payer, class and group the rows show: no more of them than the map counts."""
        own: dict[tuple, list[int]] = defaultdict(lambda: [0] * 7)
        for l in self.lines:
            of = own[l.plan or "", l.use]
            for i, x in enumerate(self._figures(l)):
                of[i] += x
        n = wrong = placed = 0
        for key in sorted({*own, *self.map.uses}):
            (plan, use), here = key, own[key]
            r = self.map.uses.get(key) or dict.fromkeys(FIGURES, 0)
            there = [r[f] or 0 for f in FIGURES]
            n += 1
            if use in YEAR_USES and here[2:] != there[2:]:
                bad = [f"{f} {self._as(f, a)}, here {self._as(f, b)}" for f, a, b in list(zip(FIGURES, there, here))[2:] if a != b]
                p.fault("a plan's year that is not its lines'", f"{'plan ' + shown('id', plan) if plan else 'plans too small to name'}, {use}: "
                        + ", ".join(bad), there[4] - here[4])
            elif plan and here[0] > there[0]:
                p.fault("a plan with more lines of a use here than on the map", f"plan {shown('id', plan)}, {use}: {there[0]:,}, here {here[0]:,}")
            elif plan and here[0] == there[0] and here[1:] != there[1:]:
                p.fault("a plan's lines whose dollars are not the map's", f"plan {shown('id', plan)}, {use}", there[1] - here[1])
            else:
                placed += here[0] if plan else 0
                continue
            wrong += 1
        p.same("Plans and uses", n, wrong)
        unplaced = sum(1 for l in self.lines if l.plan is None)
        p.say(f"{placed:,} lines carry what a row's lines carry, so their plan is sure. {unplaced:,} do not: of those only the use is checked, that "
              "their year's money is counted under the plans too small to name, and that fewer than 11 patients are behind it.")

    def _nobodys_number(self, p: Point) -> None:
        """A number that is nobody's (the practice's own) can have a type all the same: detection reads it from what was paid under it.
        Whether a line under one, with no claim on file that names its clinician, is of that type or of none is not said. The rows
        such lines are on tell which the build took."""
        of = [l for l in self.lines if l.who is None and l.tier and l.clinician is None]
        on_a_row = [l for l in of if l.cell is not None]
        if on_a_row and all(self.map.cells[l.cell]["clinician"] == l.tier for l in on_a_row):
            p.because("lines under a number that is nobody's, on the row of the type detection gives that number", n=len(on_a_row))
            for l in of:
                l.clinician = l.tier

    def _amounts(self) -> None:
        """What the lines at a full price were allowed for one unit, by plan and by price list: what every price is read on, and whose
        payments those are."""
        self.of_plan: dict[tuple, dict] = defaultdict(lambda: defaultdict(Counter))         # (plan, service, year) -> {clinician: amounts}
        self.of_list: dict[tuple, dict] = defaultdict(lambda: defaultdict(Counter))         # (list, service, year), the same way
        self.of_detection: dict[tuple, dict] = defaultdict(lambda: defaultdict(Counter))    # ... and as detection reads the list
        self.paid_to: dict[tuple, dict] = defaultdict(lambda: defaultdict(set))             # (plan or list, service, year) -> {clinician: patients}
        self.years_of: dict[tuple, set] = defaultdict(set)      # (plan, service) -> the years with such a line
        self.dated: dict[tuple, list] = defaultdict(list)       # (plan or list, service, year) -> such lines, each with its type of clinician there
        self.adrift: Counter = Counter()        # (service, year) -> such lines on no price list the map names
        self.astray: Counter = Counter()        # (payer, service, year) -> such lines of no plan this check can tell, too old to be on a row
        self.older: dict[tuple, Counter] = defaultdict(Counter)     # service -> of those, by (payer, filing code and class, year, clinician, amount)
        self.payers: dict[str, set] = defaultdict(set)              # plan -> the payers' names on its lines...
        self.filed: dict[str, set] = defaultdict(set)               # ... and their filing codes with their contract classes
        self.on_row: dict[int, list[Line]] = defaultdict(list)
        beside = self._beside_another()
        for l in self.lines:
            l.beside = l.key in beside
            if l.plan:
                self.payers[l.plan].add(l.payer)
                self.filed[l.plan].add(l.words[2:4])
            if l.cell is not None:
                self.on_row[l.cell].append(l)
            if l.rate is None:
                continue
            service, to, own = (l.code, l.part, l.place), self.map.list_of(l.plan), own_service(l.code)
            if to:          # (detection knows a clinician by the number on the remittance, and has no place for the center's own claims)
                place = "facility" if l.facility else "office"
                self.of_detection[to, (l.code, l.part, place), l.year][l.tier if own else "any"][l.rate] += 1
            if l.per is None:
                continue
            if l.plan:
                self.of_plan[l.plan, service, l.year][l.clinician][l.per] += 1
                self.years_of[l.plan, service].add(l.year)
                self.paid_to[l.plan, service, l.year][l.clinician].add(l.person)
                self.dated[l.plan, service, l.year].append((l.clinician, l))
            elif not self._kept(l):
                self.astray[l.payer, service, l.year] += 1
                self.older[service][l.payer, l.words[2:4], l.year, l.clinician, l.per] += 1
            if to:
                kind = "any" if not own else l.clinician if l.by_claim else l.tier
                self.of_list[to, service, l.year][kind][l.per] += 1
                self.paid_to[to, service, l.year][kind].add(l.person)
                self.dated[to, service, l.year].append((kind, l))
            else:
                self.adrift[service, l.year] += 1
        self._states()          # (a PA's price can hang on the state of the office, and a price list's that moved is read before its lines' rows are)
        self._pas_rules()

    # ----------------------------------------------------------------------------------------- a price that moved inside a year
    def _on_a_side(self, key: tuple, kinds: set | None = None, since: str = "", before: str = "9999-99") -> tuple[list[tuple], int]:
        """A plan's or a price list's full-price lines of one year from one day on, or before one, each with its type of clinician: those that can say
        the price of that side of a change, and how many more count toward its five (`whole`)."""
        lines = [(kind, l) for kind, l in self.dated.get(key, ()) if (kinds is None or kind in kinds) and since <= l.day < before and in_calendar(l.day)]
        kept, more = whole([l for _kind, l in lines], key[1][0])
        says = {l.key for l in kept}
        return [(kind, l) for kind, l in lines if l.key in says], more

    def _side(self, key: tuple, kinds: set | None = None, since: str = "", before: str = "9999-99") -> tuple[dict[str | None, Counter], int]:
        """The amounts of those lines by type of clinician, and how many more count toward the five."""
        of: dict[str | None, Counter] = defaultdict(Counter)
        lines, more = self._on_a_side(key, kinds, since, before)
        for kind, l in lines:
            of[kind][l.per] += 1
        return of, more

    def _own_plan(self, l: Line) -> tuple:
        """A line's plan: of one too small for a row of its own, by its type and class, since such a row holds several."""
        return (l.plan, self._type(l.words), l.words[3]) if (self.map.plans.get(l.plan) or {}).get("fold") else (l.plan,)

    def _list_moves(self, to: str, service: tuple, year: str) -> dict[str, ListMove]:
        """What moved inside a year on a price list, by the type of clinician it is paid to. The list's record is of the whole year; what a
        plan on it goes by is what the list pays since. A change is the list's where the lines since of plans that were paid the old price before
        say so (moved_for_them): else other plans came, and none of them saw a price move."""
        key, code, own = (to, service, year), service[0], own_service(service[0])
        if key in self.moves_of:
            return self.moves_of[key]
        out = self.moves_of[key] = {}
        if not self.map.prices.get(key) or year in self.locked or not self.year or year < str(int(self.year) - 1):
            return out

        def the_lists_own(clinician: str) -> Change | None:
            """The last change of the lines of a type of clinician that is the list's: of the first of these lines that show one."""
            lines = [(kind, l) for kind, l in self.dated[key] if kind in whose(clinician) and in_calendar(l.day)]
            for kinds in changed_on(clinician, on_known_alone(self.of_list[key], code)):
                last = next(reversed(changes([l for kind, l in lines if kind in kinds], code)), None)
                if last:
                    paid_it = {self._own_plan(l) for _kind, l in lines if l.day < last.day and near(l.per, last.before)}
                    since = whole([l for _kind, l in lines if l.day >= last.day], code)[0]
                    if moved_for_them([l for l in since if self._own_plan(l) in paid_it], since, last.now):
                        return last
            return None

        def listed(**when) -> tuple[dict, tuple | None]:
            of = self._side(key, **when)[0]
            return of, the_lists(of, code)

        def to_a_pa(got: tuple | None) -> int | None:
            cents, ways = self._to_a_pa(to, year, code, *got) if got else (None, set())
            return min(ways, key=lambda way: way % 2, default=cents)            # (half a cent to the even one, as the record of a whole year has it)
        doctors = the_lists_own("physician" if own else "any")
        if doctors:
            of, got = listed(since=doctors.day)
            says = got and got[0].n >= PRICE_LINES and got[0].share >= PRICE_SHARE and not (own and pas_alone(of, code))
            out["physician" if own else "any"] = ListMove(*doctors[:3], (got[0].cents, got[0].n, got[0].share) if says else None)
        pas = the_lists_own("pa_np") if own else None
        if own and (at := pas or doctors):
            got = listed(since=at.day)[1]
            before, now = pas.before if pas else to_a_pa(listed(before=at.day)[1]), to_a_pa(got)
            if pas and not now and not self._pas_by_state(to, year):
                now = pas.now               # (too few payments since say a price of the whole list: the PAs' own say theirs)
            if before and now and not near(now, before):
                says = got and got[0].n >= PRICE_LINES and got[0].share >= PRICE_SHARE
                out["pa_np"] = ListMove(at.day, before, now, (now, got[0].n, got[0].share) if says else None)
        return out

    def _line_by_line(self, p: Point) -> None:
        """Every line behind the rows: on the right row, with the right amount for one unit; and every line that belongs there, there."""
        n = 0
        wrong: set[str] = set()

        def fault(l: Line, kind: str, more: str = "") -> None:
            wrong.add(l.key)
            p.fault(kind, line_named(l) + more, l.allowed)
        for l in self.lines:
            for_a_price, for_the_year = l.per is not None, l.use in YEAR_USES and self.in_year(l)
            if l.cell is None:
                if l.plan not in self.map.plans or not (for_a_price or l.use in YEAR_USES):
                    continue
                n += 1
                if for_the_year:
                    fault(l, "a line of the year's money that is on no row of its plan")
                elif self._kept(l):
                    fault(l, "a line a price is read on that is on no row of its plan" if for_a_price else
                          "a line of the last two years that is on no row of its plan")
                elif for_a_price:
                    p.because("lines behind an old price, from before the two years of lines the map keeps", l.allowed)
                continue
            n += 1
            cell, (year, per, priced, npi, office, *whole) = self.map.cells[l.cell], l.claimed
            if not for_a_price and l.use not in YEAR_USES:
                fault(l, "a line on a row that is neither in the year's money nor behind a price", f": {l.use}")
                continue
            if not self._kept(l):
                fault(l, "a line on a row from before the two years of lines the map keeps")
            if bool(priced) != (for_a_price and self._shows_prices(cell["plan_id"])):
                fault(l, "a line the map reads a price on, though it shows none" if priced else "a line at the full price that the map reads no price on")
            if (cell["code"], cell["part"], cell["place"]) != (l.code, l.part, l.place):
                fault(l, "a line on a row of another code, part or place", f": {named(cell)}")
            elif (row := self._clinician_row(l)) != cell["clinician"]:
                if l.clinician is None and self.astray[l.payer, (l.code, l.part, l.place), l.year]:
                    p.unsure("a line that names no clinician, of a year with older lines whose plan the map's rows do not show")
                elif l.clinician is None and self._half_seen(l.plan, (l.code, l.part, l.place), l.year):
                    p.unsure("a line that names no clinician, by a list some of whose lines are of plans folded across lists, or too small to name")
                else:
                    fault(l, "a line on the row of another type of clinician", f": {named(cell)}, here {row}")
            if year != l.year:
                fault(l, "a line under another year of service", f": {shown('year', year)}, here {shown('year', l.year)}")
            of_one = l.per if for_a_price else nearest(l.allowed, self.units_of(l))
            if per != of_one and per in either_way(l.allowed, self.units_of(l)):
                p.because("half a cent of one unit, rounded the other way")
            elif per != of_one:
                fault(l, "a line with another amount for one unit", f": {money(per)}, here {money(of_one)}")
            if npi != l.who:
                fault(l, "a line that does not carry the clinician the practice's own claim names" if l.by_claim else
                      "a line under another clinician, or a number that is nobody's shown as a person's")
            if ((self.map.offices.get(office) or {}).get("name") if office is not None else None) != l.location:
                fault(l, "a line under another office")
            # (the map keeps these three for the day the archive has the line itself. A day of one claim is a patient's: never printed)
            day, units, charge, another = whole
            if (day or "") != l.day:
                fault(l, "a line with another day of service")
            if units != self.units_of(l):
                fault(l, "a line with another count of units", f": {shown('count', units)}, here {self.units_of(l):,}")
            if charge != l.charge:
                fault(l, "a line with another charge", f": {self._said('cents', charge)}, here {money(l.charge)}")
            if another != l.beside:
                fault(l, "a line said to be a procedure done beside another that day, where none is on file" if another else
                      "a procedure done beside another that day, and the map does not say so")
        p.same("Lines behind the rows, one by one (row, year, amount for one unit, clinician, office, day, units, charge, beside another)", n, len(wrong))

    def _beside_another(self) -> set[str]:
        """The procedures an insurer cuts to half when they are not the first of the day, of a patient whom the same insurer allowed another one
        that day. Another one: of another bill, or another code on the same bill, or the same code twice on one claim. An answer that was
        refused (whatever it says it would have allowed), taken back or given by a second insurer is of no procedure done beside it, and a second
        answer to one service is the same one."""
        of_a_day: dict[tuple, list[Line]] = defaultdict(list)
        for l in self.lines:
            if l.person and l.day and l.code in HALVED:
                of_a_day[l.person, l.day, l.insurer].append(l)
        found = set()
        for of in of_a_day.values():
            good = [l for l in of if l.use in YEAR_USES]
            twice = {(l.bill, l.code) for i, l in enumerate(good) for other in good[:i] if (other.claim, other.code) == (l.claim, l.code)}
            found |= {l.key for l in of if (l.bill, l.code) in twice or any((o.bill, o.code) != (l.bill, l.code) for o in good)}
        return found

    @staticmethod
    def units_of(l: Line) -> int:
        """The units a line's payment pays, whole. A drug's or a skin substitute's are doses, so any whole count is one; of anything else a
        count over 20, or one that is not whole, is a misread one and counts once."""
        if _DOSE.fullmatch(alone(l.code)):
            return max(round(l.units), 1)
        return int(l.units) if 1 <= l.units <= MOST_UNITS and l.units == int(l.units) else 1

    def _clinician_row(self, l: Line) -> str:
        """The type of clinician whose row a line is on. One that names nobody joins the row whose price of its own year of service it was
        paid, where the pages compare that price: one that 5 to 19 payments tell counts too, where most of them agree."""
        if l.clinician:
            return l.clinician
        service, of_one = (l.code, l.part, l.place), l.per if l.per is not None else nearest(l.allowed, self.units_of(l))
        for clinician in ("physician", "pa_np") if self._shows_prices(l.plan) else ():
            source, cents, _n, share = self.steps(l.plan, service, clinician, l.year)
            then = next((c.before for c in self.moved(l.plan, service, clinician, l.year) if l.day < c.day), None) if in_calendar(l.day) else None
            if near(of_one, then or cents if compared(source, share) else then):
                return clinician
        return "unnamed"

    def _rows_add_up(self, p: Point) -> None:
        """The rows' year is their lines' year, and the plans' year is their rows'."""
        fields = ("year_lines", "year_units", *FIGURES[3:], "year_older_cents")
        own: dict[int, list] = defaultdict(lambda: [0] * 7)
        for l in self.lines:
            if l.cell is not None and l.use in YEAR_USES and self.in_year(l):
                older = l.allowed if l.year < (self.map.cells[l.cell]["price_year"] or "") else 0          # (at an earlier year's price)
                own[l.cell] = [a + b for a, b in zip(own[l.cell], (1, self.units_of(l), l.charge, l.allowed, l.paid, l.patient, older))]
        by_plan: dict[str, list[int]] = defaultdict(lambda: [0] * 5)
        wrong = 0
        for cell_id, c in self.map.cells.items():
            there, here = [c[f] or 0 for f in fields], own[cell_id]
            by_plan[c["plan_id"]] = [a + b for a, b in zip(by_plan[c["plan_id"]], there[:1] + there[2:-1])]
            bad = [(f, a, b) for f, a, b in zip(fields, there, here) if a != b]
            if bad and bad[0][0] == "year_older_cents":
                wrong += 1
                p.fault("a row whose money at an earlier year's price is not that of its lines", f"{named(c)}: {money(bad[0][1])}, here {money(bad[0][2])}",
                        bad[0][1] - bad[0][2])
            elif bad:
                wrong += 1
                p.fault("a row whose year is not its lines'", f"{named(c)}: " + ", ".join(
                    f"{f} {self._as(f, a)}, here {self._as(f, b)}" for f, a, b in bad), sum(a - b for f, a, b in bad if f == "year_allowed_cents"))
        p.same("Rows: the year's lines, units and dollars are those of the lines behind them", len(self.map.cells), wrong)
        wrong = 0
        for plan in self.map.plans:
            of = [sum(self.map.uses.get((plan, u), {}).get(f) or 0 for u in YEAR_USES) for f in ("year_lines", *FIGURES[3:])]
            if of != by_plan[plan]:
                wrong += 1
                p.fault("a plan whose rows do not add up to its year", f"plan {shown('id', plan)}: allowed {money(by_plan[plan][2])} on its rows, "
                        f"{money(of[2])} in its uses", by_plan[plan][2] - of[2])
        p.same("Plans: their rows add up to their year", len(self.map.plans), wrong)

    def _bridge(self, p: Point) -> None:
        """From what the remittances say was allowed in the year to what the map says, over detection's exposure table, each step with
        its count and its dollars."""
        answered = [l for l in self.lines if l.status in PRIMARY and l.code and l.charge > 0]
        own: dict[str, list[int]] = defaultdict(lambda: [0] * 4)
        for l in answered:
            own[l.month] = [a + b for a, b in zip(own[l.month], (1, l.charge, l.allowed, l.paid))]
        own.pop("", None)
        theirs = {m: list(r) for m, *r in self.conn.execute(
            "SELECT month, SUM(lines), SUM(charge_cents), SUM(allowed_cents), SUM(paid_cents) FROM exposure GROUP BY month")} \
            if "exposure" in self.store.tables else {}
        wrong, moved = 0, self._archived_since()
        for month in sorted({*own, *theirs}):
            if (a := theirs.get(month, [0] * 4)) != (b := own.get(month, [0] * 4)):
                if month < self.months[0] and 0 < a[0] - b[0] <= moved:
                    moved -= a[0] - b[0]
                    p.because("a month the archive has taken lines of since the analysis: exposure still has them", a[2] - b[2])
                    continue
                wrong += 1
                p.fault("a month whose answered lines are not those of detection's exposure table",
                        f"{shown('month', month)}: {a[0]:,} lines, {money(a[2])} allowed; here {b[0]:,} lines, {money(b[2])}", a[2] - b[2])
        p.same("Months of the exposure table (answered lines, charged, allowed, paid)", len({*own, *theirs}), wrong)
        year = [l for l in answered if self.in_year(l)]
        raised = [l for l in year if l.raised]
        steps = [("on answered lines, as the remittances give it", len(year), sum(l.allowed - l.raised for l in year)),
                 ("that detection adds, where a payer only repeats what it paid", len(raised), sum(l.raised for l in raised))]
        at = steps[0][2] + steps[1][2]
        in_exposure = sum(theirs.get(m, [0] * 4)[2] for m in theirs if self.months[0] <= m <= self.months[1])
        p.say("The year's allowed dollars, from the remittances to the map:")
        for words, n, cents in steps:
            p.say(f"   {money(cents):>16}  {words} ({n:,} lines)")
        p.say(f"   {money(at):>16}  so far, and exposure has {money(in_exposure)}")
        for use, words in (("replaced", "less the payments taken back later, or answered again"),
                           ("second", "less what was paid as second insurer, sent as a first insurer's answer"),
                           ("reversal", "less the insurer's own entries taking money back"),
                           ("nothing", "less what a line paid nothing still says was allowed"), ("no_allowed", "less lines paid with no allowed amount")):
            of = [l for l in year if l.use == use]
            if of:
                at -= sum(l.allowed for l in of)
                p.say(f"   {money(-sum(l.allowed for l in of)):>16}  {words} ({len(of):,} lines)")
        free = [l for l in self.lines if l.use in YEAR_USES and l.charge <= 0 and self.in_year(l)]
        if free:
            at += sum(l.allowed for l in free)
            p.say(f"   {money(sum(l.allowed for l in free)):>16}  with lines that carry no charge, which exposure leaves out ({len(free):,} lines)")
        on_map = sum(r["year_allowed_cents"] or 0 for (_plan, use), r in self.map.uses.items() if use in YEAR_USES)
        p.say(f"   {money(at):>16}  is what the year should be, and the map has {money(on_map)}")
        if at != on_map:
            p.fault("the year's allowed dollars do not follow from the remittances", cents=on_map - at)
        self._taken_back(p)

    def _taken_back(self, p: Point) -> None:
        """What was taken back is detection's ledger's word. Beside it, the plain reading: a paid line, and an entry of the same bill,
        code, day and payer that takes the same amount back. (A payment that a later answer lists again stands in the ledger: that one is
        this check's own reading, _listed_again.)"""
        plain = Counter((l.bill, l.code, l.day, l.payer_id or l.payer, -l.paid) for l in self.lines if l.use == "reversal" and l.paid < 0)
        ledger: Counter = Counter()
        again = []
        for l in self.lines:
            if l.use == "replaced" and l.paid > 0 and l.key in self.held:
                again.append(l.paid)
            elif l.use == "replaced" and l.paid > 0:
                ledger[l.bill, l.code, l.day, l.payer_id or l.payer, l.paid] += 1
        both = sum((plain & ledger).values())
        p.say(f"Payments taken back whole: {sum(ledger.values()):,} by detection's ledger; {both:,} of them have an entry of the same amount on file. "
              f"Payments a later answer lists again and takes off at the claim: {len(again):,} ({money(sum(again))}).")
        p.because("payments the ledger says were taken back in parts, by a later check's own entry, or under another number of the claim",
                  sum(k[-1] * n for k, n in (ledger - plain).items()), sum((ledger - plain).values()))
        p.because("entries that take back an amount of no payment the ledger calls taken back (its payment is not on file, or was another insurer's)",
                  -sum(k[-1] * n for k, n in (plain - ledger).items()), sum((plain - ledger).values()))

    # ------------------------------------------------------------------------------------------------------- point 2: prices
    def _listed(self, plan: str, service: tuple, clinician: str, year: str) -> tuple[int, int, float] | None:
        """What a plan's price list pays a type of clinician, where 20 of its lines or more, and 60 percent of them, say so: of one that moved
        inside the year, those since. A list read on PAs' and NPs' payments alone has no price for a physician."""
        key = self.map.list_of(plan), service, year
        if move := self._list_moves(*key).get(clinician):
            return move.listed
        r = self.map.prices.get(key)
        if not r or r["lines"] < PRICE_LINES or r["share"] < PRICE_SHARE:
            return None
        if clinician == "physician" and pas_alone(self.of_list.get(key, {}), service[0]) != (key in self.doubted):
            return None
        cents = r["pa_np_cents" if clinician == "pa_np" else "price_cents"]
        return (cents, r["lines"], r["share"]) if cents else None

    def _mine(self, plan: str, service: tuple, clinician: str, year: str) -> Counter:
        """The amounts of a plan's own lines that a price is read on: a PA's on the PAs', a physician's on every line not known to be a
        PA's, and all of them where the price is not the clinician's."""
        of = self.of_plan.get((plan, service, year), {})
        return sum((of.get(kind, NOBODY) for kind in whose(clinician)), Counter())

    def steps(self, plan: str, service: tuple, clinician: str, year: str) -> tuple[str, int | None, int, float | None]:
        """A row's price for one year of service, by the steps of 3.3: (where it is from, cents, the lines behind it, their share). One that
        moved inside the year is the price since. The list's price without a payment of the plan's own that year only where its own payments
        said the list's before."""
        return self._told(plan, service, clinician, year)[0]

    def moved(self, plan: str, service: tuple, clinician: str, year: str) -> list[Change]:
        """How that price moved inside the year, the last change last."""
        return self._told(plan, service, clinician, year)[1]

    def _told(self, *key) -> tuple[tuple, list[Change]]:
        if key not in self.told:
            got = self._steps(*key)
            if got[0][0] == "list" and not self._mine(*key) and not self._was_the_lists(*key):
                got = ("none", None, 0, None), []
            self.told[key] = got
        return self.told[key]

    def _steps(self, plan: str, service: tuple, clinician: str, year: str) -> tuple[tuple, list[Change]]:
        """The whole year's price; then the price since the plan's own last change, where its lines since say the new one; then the price
        since its price list's, where the list moved later and the plan goes with it: most of its own payments of the year until then were at the
        list's price; or it had none, and its last ones of an earlier year were. One never paid before that day is told no change."""
        key, code, listed, found = (plan, service, year), service[0], self._listed(plan, service, clinician, year), []
        of = self.of_plan.get(key, {})
        got = by_steps(of, code, clinician, listed)
        if not (self.map.plans.get(plan) or {}).get("fold") and sum(self._mine(plan, service, clinician, year).values()) >= MOVE_LINES:
            for kinds in changed_on(clinician, got[0] in ("plan", "few") and on_known_alone(of, code)):
                own = changes((l for kind, l in self.dated.get(key, ()) if kind in kinds), code)
                of_since, more = self._side(key, whose(clinician), own[-1].day) if own else ({}, 0)
                since = by_steps(of_since, code, clinician, listed, more) if own else got
                if own and near(since[1] or 0, own[-1].now):
                    got, found = since, own
                    break
        move = self._list_moves(self.map.list_of(plan), service, year).get(clinician)
        if move and (not found or found[-1].day < move.day):
            of_since, more = self._side(key, whose(clinician), move.day)
            before = sum(self._side(key, whose(clinician), found[-1].day if found else "", move.day)[0].values(), Counter())
            after = sum(of_since.values(), Counter())
            own, since = read(after, code) if after else None, by_steps(of_since, code, clinician, move.listed, more)
            # its own payments since hold it where it was: most of them at the price before, however few they are, or five and more that do not say the new one
            stays = own and (sum(k for a, k in after.items() if near(a, move.before)) >= PRICE_SHARE * own.n or own.n >= FEW_LINES and not (
                near(own.cents, move.now) and own.share >= PRICE_SHARE))
            if not stays and (2 * sum(k for a, k in before.items() if near(a, move.before)) >= sum(before.values()) if before else (
                    self._paid_before(plan, service, clinician, year) and self._was_the_lists(plan, service, clinician, year))):
                if found:
                    found[-1] = found[-1]._replace(n_now=sum(before.values()))
                found = [*found, Change(*move[:3], sum(before.values()), sum(after.values()))]
                got = since
        return got, found

    def _paid_before(self, plan: str, service: tuple, clinician: str, year: str) -> str | None:
        """The last year before one in which a plan paid this type of clinician for a service at all."""
        return max((y for y in self.years_of.get((plan, service), ()) if y < year and self._mine(plan, service, clinician, y)), default=None)

    def _was_the_lists(self, plan: str, service: tuple, clinician: str, year: str) -> bool:
        """Whether the plan's own payments said what its price list paid, the last time before a year that there were any; so too where
        there never were. Each January a list has the new year's price before most plans on it have a payment of that year, and one that
        was paid less than its list goes on being so, for all anyone knows."""
        last = self._paid_before(plan, service, clinician, year)
        if not last:
            return True
        cents, listed = self.steps(plan, service, clinician, last)[1], self._listed(plan, service, clinician, last)
        return bool(cents and listed) and near(cents, listed[0])

    def _shows_prices(self, plan: str) -> bool:
        """A fold shows prices only while it holds one price list that a named plan also uses (3.2)."""
        row = self.map.plans.get(plan) or {}
        return bool(row) and (not row["fold"] or row["list_id"] is not None and row["list_id"] in self.named_lists)

    PRICE = ("price_from", "price_cents", "price_year", "price_lines", "list_cents", "last_cents", "last_list_cents", "price_share", "moved_month",
             "moved_from_cents", "year_moved_cents")

    def _expected(self, cell: dict) -> dict:
        """What 3.3 gives for a row: the newest year's price, or none where its many payments do not agree; else the price of the year
        before; else what a few payments say, the newest first; and last, that the many of the year before do not agree. A price that moved in
        the newest year is the row's, also where too few payments since say one. What its list paid the year before is no price beside a few payments
        of the newest year where the plan had none that year before."""
        out = dict.fromkeys(self.PRICE) | {"price_from": "none", "price_lines": 0, "year_moved_cents": 0}
        if not self.year or not self._shows_prices(cell["plan_id"]):
            return out
        if cell["clinician"] == "unnamed":          # (counted, never compared: how many there are is all it says)
            return out | {"price_lines": sum(l.per is not None and l.year == self.year for l in self.on_row[cell["cell_id"]])}
        of, before = (cell["plan_id"], service_of(cell), cell["clinician"]), str(int(self.year) - 1)
        got = {y: self.steps(*of, y) for y in (self.year, before)}
        if got[self.year][0] == "few" and got[before][0] == "list" and not self._mine(*of, before):
            got[before] = "none", None, 0, None
        year = self.year if self.moved(*of, self.year) else next((y for y, sources in (
            (self.year, ("plan", "list", "differ")), (before, ("plan", "list")), (self.year, ("few",)), (before, ("few",)), (before, ("differ",)))
            if got[y][0] in sources), None)
        if year is None:
            return out | {"price_lines": got[self.year][2]}
        source, cents, n, share = got[year]
        before = str(int(year) - 1)
        listed, list_before, moved = self._listed(*of, year), self._listed(*of, before), self.moved(*of, year)
        last = None         # only like with like: its own price in both years, or its list's, where that was what it was paid
        if self._its_own(*of, year) and self._its_own(*of, before):
            last = self.steps(*of, before)[1]
            if last and cents and paid_another(whose_since(cell["code"], self._lines_of(*of, before, year), f"{year}-01-01", last, moved[0].day if moved else "9999-99")[0],
                                               moved[0].before if moved else cents):
                last = None         # (nor beside a price that is other clinicians' own)
        elif source == "list" and list_before and self._was_the_lists(*of, year):
            last = list_before[0]
        (more, exactly), of_older = self._since_it_moved(cell, moved, year, cents), 0
        if last and cents:          # (the year before's services count at last year's price, which is turned into this one: `today`)
            older, of_older = self._since_it_moved(cell, self.moved(*of, before), before, last)
            more, exactly = more + nearest(older * cents, last), exactly + of_older * cents / last
        told = cell["year_moved_cents"] or 0
        if told != more and abs(told - exactly) < (2 if of_older else 1):           # (two sums, of a change in each year)
            more = told
            self.on_the_sum.add(cell["cell_id"])
        return {"price_from": source, "price_cents": cents, "price_year": year, "price_lines": n, "list_cents": listed and listed[0],
                "last_cents": last, "last_list_cents": list_before and list_before[0], "price_share": share,
                "moved_month": moved[-1].day[:7] if moved else None, "moved_from_cents": moved[-1].before if moved else None, "year_moved_cents": more}

    def _since_it_moved(self, cell: dict, moves: list[Change], year: str, now: int | None) -> tuple[int, Fraction]:
        """What the row's services of a year from before its price last moved come to at the price since, less what they were allowed: below zero
        where it was cut. Each by the price of its own day and to the whole cent, and all of them to no cent at all. None where no price since is known."""
        was = [(l.allowed, next((m.before for m in moves if l.day < m.day), None)) for l in self.on_row[cell["cell_id"]]
               if l.use in YEAR_USES and self.in_year(l) and l.year == year and in_calendar(l.day)] if moves and now else []
        was = [(allowed, then) for allowed, then in was if then]
        return sum(nearest(allowed * now, then) - allowed for allowed, then in was), sum((Fraction(allowed * now, then) - allowed for allowed, then in was), Fraction())

    def _its_own(self, *of) -> bool:
        """Whether a year's price is the plan's own: 20 payments say it, or, of one that moved inside the year, 5 to 19 since of 20 or more."""
        source = self.steps(*of)[0]
        return source == "plan" or source == "few" and bool(self.moved(*of)) and sum(self._mine(*of).values()) >= PRICE_LINES

    def _unlike(self, cell: dict, want: dict) -> list[str]:
        """The fields of a row's price that are not what 3.3 gives."""
        return [f for f in self.PRICE if cell[f] != want[f] and not (f == "year_moved_cents" and not cell[f] and not want[f]) and not (
            f == "price_share" and None not in (cell[f], want[f]) and abs(cell[f] - want[f]) <= 0.0006)]

    def _under_another_name(self, cell: dict) -> bool:
        """Whether a row's price is the map's once older lines under a payer's name that no row shows are its plan's own. One insurer can
        have sent its remittances under another name once, and lines that old are on no row to say so. They can be the plan's only with its
        filing code and class, and only where its price list was read on lines of their years that are not found here, as many or more (of a
        year with no record, that it was read on fewer than five)."""
        plan, service = cell["plan_id"], service_of(cell)
        to, named = self.map.list_of(plan), set().union(*self.payers.values())
        older = {k: n for k, n in self.older[service].items() if k[0] not in named and k[1] in self.filed[plan]}
        names = sorted({k[0] for k in older})

        def missing(year: str) -> int:
            key = to, service, year
            read_on = self.map.prices[key]["lines_all"] if key in self.map.prices else FEW_LINES - 1
            return read_on - sum(sum(c.values()) for c in self.of_list.get(key, {}).values())
        for some in dict.fromkeys((*((name,) for name in names), tuple(names))) if names else ():       # (one of the names, or all of them)
            own: dict[tuple, dict] = {}
            for (payer, _filed, year, clinician, amount), n in older.items():
                if payer in some:
                    own.setdefault((plan, service, year), defaultdict(Counter))[clinician][amount] += n
            if any(sum(sum(c.values()) for c in of.values()) > missing(key[2]) for key, of in own.items()):
                continue
            for key, of in own.items():
                for clinician, c in self.of_plan.get(key, {}).items():
                    of[clinician] += c
            was = self.told, self.of_plan, self.years_of
            self.told, self.of_plan = {}, ChainMap(own, self.of_plan)
            self.years_of = ChainMap({(plan, service): self.years_of.get((plan, service), set()) | {key[2] for key in own}}, self.years_of)
            same = not self._unlike(cell, self._expected(cell))
            self.told, self.of_plan, self.years_of = was
            if same:
                return True
        return False

    def _half_seen(self, plan: str | None, service: tuple, *years: str) -> bool:
        """Whether a plan's price list has lines of a year that this check cannot place, of plans folded across lists or too small to name. The
        map's record of the whole year says what it paid; whether that moved inside the year, and when, hangs on those lines too."""
        to = self.map.list_of(plan)
        return any((r := self.map.prices.get((to, service, y))) and 0 < r["lines_all"] - len(self.dated.get((to, service, y), ())) <= self.adrift[service, y]
                   for y in years)

    def _verdict(self, cell: dict) -> tuple[str, str, dict]:
        """('same', 'unsure' or 'fault', the words for it, what this check gives the row)."""
        want = self._expected(cell)
        if not (unlike := self._unlike(cell, want)):
            return "same", "", want
        if cell["clinician"] == "unnamed" and cell["price_from"] != "none":
            return "fault", "lines that name no clinician, with a price of their own", want
        # an older line of its insurer whose plan nothing here says may be the plan's own: the last to say whether it was paid its list's price
        by_list = "list" in (cell["price_from"], want["price_from"])
        if (by_list or unlike == ["last_cents"]) and any((payer, service_of(cell)) in self.strays for payer in self.payers[cell["plan_id"]]):
            return "unsure", "its insurer has older lines for the code whose plan the map's rows do not show", want
        if (by_list or unlike == ["last_cents"]) and self._under_another_name(cell):
            return "unsure", "older lines under a payer's name that no row shows: taken as the plan's own, they give the map's price", want
        of, years = (cell["plan_id"], service_of(cell)), (self.year, str(int(self.year or 1) - 1))
        by_a_move = by_list or cell["moved_month"] or {*unlike} <= {"list_cents", "last_cents", "last_list_cents"} or any(
            self.moved(*of, cell["clinician"], y) for y in years)
        if by_a_move and self._half_seen(*of, *years):
            return "unsure", HALF_SEEN, want
        # of a year the archive took bills of, the lines on file do not say whether its list was read on PAs' and NPs' alone
        to = self.map.list_of(cell["plan_id"])
        if doubted := {(to, service_of(cell), y) for y in self.locked if (to, service_of(cell), y) in self.map.prices}:
            told, self.told, self.doubted = self.told, {}, doubted
            other = self._expected(cell)
            self.told, self.doubted = told, set()
            if not self._unlike(cell, other):
                return "unsure", "a price list of a year the archive has taken lines of: whether it was read on PAs' and NPs' alone", other
        return "fault", "; ".join(f"{f} {self._said(f, cell[f])}, here {self._said(f, want[f])}" for f in unlike), want

    @staticmethod
    def _said(field: str, value: Any) -> str:
        if value is None:
            return "none"
        if field.endswith("cents"):
            return money(value)
        return f"{value:.1%}" if field == "price_share" else shown({"price_from": "word", "price_year": "year", "moved_month": "month", "list_month": "month"}.get(field, "count"), value)

    def the_prices(self, how_many: int, seed: int) -> None:
        p = self.point("2. The price now of every row, by the steps of 3.3 on the amounts of its own lines")
        self.strays = {(payer, service) for payer, service, _year in self.astray}
        self.verdicts = {i: self._verdict(c) for i, c in self.map.cells.items()}
        order = sorted((i for i, c in self.map.cells.items() if c["price_cents"] is not None and c["clinician"] != "unnamed"),
                       key=lambda i: (self.map.cells[i]["plan_id"], *service_of(self.map.cells[i]), self.map.cells[i]["clinician"]))
        sizes = sorted(r["patients"] or 0 for r in self.map.plans.values() if not r["fold"])
        middling = sizes[len(sizes) // 2] if sizes else 0
        small_plans = {plan for plan, r in self.map.plans.items() if r["fold"] or (r["patients"] or 0) < middling}
        small = [i for i in order if self.map.cells[i]["plan_id"] in small_plans]
        rest = [i for i in order if self.map.cells[i]["plan_id"] not in small_plans]
        few = min(max(round(how_many / 3), how_many - len(rest)), len(small))
        rng = random.Random(seed)
        picked = rng.sample(small, few) + rng.sample(rest, min(how_many - few, len(rest)))
        settled = [i for i in picked if self.verdicts[i][0] != "unsure"]
        wrong = [i for i in settled if self.verdicts[i][0] == "fault"]
        p.say(f"{len(picked)} random prices of {len(order):,} (seed {seed}), {few} of them of small plans: {len(settled) - len(wrong)} right, "
              f"{len(wrong)} wrong" + (f", {len(picked) - len(settled)} that could not be checked" if len(settled) < len(picked) else "") + ".")
        if settled:
            p.say(f"   What that shows, with 95 percent certainty: at least {int(at_least(len(settled), len(wrong)) * 1000) / 10} percent of the prices are "
                  "right (59 checked and none wrong shows 95).")
        for i, (verdict, words, _want) in self.verdicts.items():
            if verdict == "unsure":
                p.unsure(words)
            elif self.map.cells[i]["clinician"] == "unnamed" and verdict == "fault" and self.map.cells[i]["price_from"] != "none":
                p.fault(words, named(self.map.cells[i]))
            elif verdict == "fault":
                p.fault("a row whose price is not what its lines give", f"{'(in the sample) ' if i in picked else ''}{named(self.map.cells[i])}: {words}")
        p.because("a cent or so of what a row's services before its price moved come to since: rounded for all of them together, not for each",
                  n=len(self.on_the_sum))
        kinds = Counter(v[0] for v in self.verdicts.values())
        p.same("Every row, the same way", len(self.verdicts) - kinds["unsure"], kinds["fault"])
        p.say("Ten to find on the page by hand, under two minutes each (the amounts are those of the plan's own lines for one unit, that year):")
        for i in (picked[:few][:3] + picked[few:])[:10]:
            c = self.map.cells[i]
            amounts = self._mine(c["plan_id"], service_of(c), c["clinician"], c["price_year"])
            listed = ", ".join(f"{money(a)} x{n:,}" for a, n in sorted(amounts.items(), key=lambda kv: (-kv[1], -kv[0]))[:6])
            p.say(f"   {named(c)}, {shown('year', c['price_year'])}: {money(c['price_cents'])} ({shown('word', c['price_from'])}). "
                  f"On file: {listed or 'none of its own'}")
        self._price_lists(p)
        self._moves(p)

    def _moves(self, p: Point) -> None:
        """The map's list of the prices that moved in the price's year of service and the one before, beside the changes found here: the day, the price
        before and since, the plan's own lines on each side, what the row's year of services comes to at the price since, less what it does at the
        one before, and the month its price list moved so, where the plan went with it: on the list's day or later, between the same two prices. A row
        with no price now is not on it, nor is a change of the year before with no price since, nor January's for a plan with no earlier payment."""
        here = {}

        def with_its_list(m: Change, plan: str, service: tuple, clinician: str) -> str | None:
            move = self._list_moves(self.map.list_of(plan), service, m.day[:4]).get(clinician)
            return move.day[:7] if move and m.day >= move.day and near(m.before, move.before) and near(m.now, move.now) else None
        right = {i: c for i, c in self.map.cells.items() if self.verdicts[i][0] == "same"}          # (of the others the difference is said already)
        for i, c in right.items():
            if c["price_cents"] is None or c["clinician"] == "unnamed":
                continue
            of, year, before = (c["plan_id"], service_of(c), c["clinician"]), c["price_year"], str(int(c["price_year"]) - 1)
            then, now = (self.moved(*of, y) if self.steps(*of, y)[1] is not None else [] for y in (before, year))
            here |= {(i, m.day, 1): (*m[1:], with_its_list(m, *of)) for m in (*then, *now)}
            at_first = now[0].before if now else c["price_cents"]
            if c["last_cents"] and not near(at_first, c["last_cents"]) and self._paid_before(*of, year) and (
                    not (self._its_own(*of, before) and self._its_own(*of, year)) or by_the_same_clinicians(
                        c["code"], self._lines_of(*of, before, year), f"{year}-01-01", c["last_cents"], at_first, now[0].day if now else "9999-99")):
                n_then, n_now = (sum(self._mine(*of, y).values()) for y in (before, year))
                here[i, f"{year}-01-01", 0] = c["last_cents"], at_first, then[-1].n_now if then else n_then, now[0].n_before if now else n_now, None
        for key, (was, since, *lines, list_month) in here.items():
            c = right[key[0]]
            year = self.today(c["year_allowed_cents"] or 0, c["year_older_cents"] or 0, c["price_cents"], c["last_cents"], c["year_moved_cents"] or 0)
            ways, told = either_way(year * (since - was), c["price_cents"]), (self.map.moves.get(key) or {}).get("year_cents")
            here[key] = was, since, *lines, told if told in ways else max(ways), list_month
        fields = ("before_cents", "now_cents", "lines_before", "lines_now", "year_cents", "list_month")
        there = {key: tuple(r[f] for f in fields) for key, r in self.map.moves.items() if key[0] in right or key[0] not in self.map.cells}
        for key in here.keys() & there.keys():
            c = right[key[0]]
            if here[key][:-1] == there[key][:-1] and here[key] != there[key] and self._half_seen(c["plan_id"], service_of(c), key[1][:4]):
                here[key] = there[key]
                p.unsure(HALF_SEEN)
        unlike = sorted((key for key in {*here, *there} if here.get(key) != there.get(key)), key=str)

        def counted(of: dict, i: int, year: str) -> int | None:
            """How many of the plan's own lines of a year a list of changes counts: on the sides of those inside it, or of the step into it or out of it."""
            inside = sorted((key, m) for key, m in of.items() if (key[0], key[1][:4], key[2]) == (i, year, 1))
            into, out = of.get((i, f"{year}-01-01", 0)), of.get((i, f"{int(year) + 1}-01-01", 0))
            return inside[0][1][2] + sum(m[3] for _key, m in inside) if inside else into[3] if into else out[2] if out else None

        def by_old_lines(key: tuple) -> bool:
            """Whether a difference is of lines from before the two years the map keeps: of a year of the change, the map counts more of the plan's own than
            are found here, and its price list's record at least as many more. A plan on no price list has none: there it is the lines of that year
            under its payers' names whose plan nothing here says."""
            i, c = key[0], right.get(key[0])
            of = c and (c["plan_id"], service_of(c), c["clinician"])
            for year in (key[1][:4], str(int(key[1][:4]) - 1))[:2 - key[2]] if c else ():
                listed = self.map.list_of(of[0]), of[1], year
                record, told, found = self.map.prices.get(listed), counted(there, i, year), counted(here, i, year)
                found = sum(self._mine(*of, year).values()) if found is None else found
                more = record["lines_all"] - len(self.dated.get(listed, ())) if record else sum(
                    n for k, n in self.older[of[1]].items() if k[2] == year and (of[0], plain(k[0])) in self.map.said)
                if told and 0 < told - found <= more:
                    return True
            return False
        old = {key for key in unlike if by_old_lines(key)}
        p.unsure(OLD_LINES, len(old))
        wrong = [key for key in unlike if key not in old]
        for key in wrong:
            where = named(self.map.cells[key[0]]) if key[0] in self.map.cells else "no row"
            p.fault("a price that moved, and the map's list of them says another thing", f"{where}, {shown('month', key[1][:7])}: " + (
                "the map has none" if key not in there else "none is found here" if key not in here else "; ".join(
                    f"{f} {self._said(f, a)}, here {self._said(f, b)}" for f, a, b in zip(fields, there[key], here[key]) if a != b)))
        for key, r in self.map.moves.items():
            if r["month"] != key[1][:7]:
                p.fault("a price that moved in another month than its day's", shown("month", r["month"]))
        p.same("The prices that moved in a price's year or the one before: the day, the price before and since, the lines on each side", len({*here, *there}), len(wrong))

    def _lines_of(self, plan: str, service: tuple, clinician: str, *years: str) -> list[Line]:
        """A plan's own lines of these years that a price is read on."""
        return [l for y in years for kind, l in self.dated.get((plan, service, y), ()) if kind in whose(clinician)]

    def _price_lists(self, p: Point) -> None:
        """Each price list's prices, beside this check's own reading of the list's lines. Only the lines whose list the map names can be
        found again."""
        n = wrong = 0

        def fault(kind: str, where: str) -> None:
            nonlocal wrong
            wrong += 1
            p.fault(kind, where)
        for key in sorted({*self.of_list, *self.map.prices}, key=str):
            (list_id, service, year), r, of = key, self.map.prices.get(key), self.of_list.get(key, {})
            code, part, place = service
            where = (f"list {shown('id', list_id)}, {shown('code', code)}{'-' + shown('word', part) if part else ''}, {shown('word', place)}, "
                     f"{shown('year', year)}")
            here = sum(sum(c.values()) for c in of.values())
            if place == "center" and not r or not r and here < FEW_LINES:
                continue            # (the surgery center's own fee is no price of the list's)
            if year in self.locked:
                p.because("prices of a year the archive has taken lines of: detection keeps them as they were")
                continue
            n += 1
            there = r["lines_all"] if r else 0
            if there != here:
                centers = sum(sum(c.values()) for c in self.of_list.get((list_id, (code, part, "center"), year), {}).values())
                if place == "facility" and centers and there - here == centers:
                    fault("a list's facility price that is still read with the surgery center's own claims", where)
                elif 0 < there - here <= self.adrift[service, year]:
                    n -= 1
                    p.unsure("a list some of whose lines are of plans folded across lists, or too small to name")
                else:
                    fault("a list's price read on another number of lines", f"{where}: {there:,}, here {here:,}")
                continue
            got, pas, full = the_lists(of, code)
            bad = [f"{f} {self._said(f, r[f])}, here {self._said(f, x)}"
                   for f, x in (("price_cents", got.cents), ("lines", got.n), ("middle_cents", got.middle)) if r[f] != x]
            if abs((r["share"] or 0) - got.share) > 0.0006:
                bad.append(f"share {r['share'] or 0:.1%}, here {got.share:.1%}")
            theirs, mine, ways = r["pa_np_cents"], *self._to_a_pa(list_id, year, code, got, pas, full)
            if theirs != mine and theirs in ways:
                p.because("half a cent of 85 percent, rounded to the even one")
            elif theirs != mine and self.loose_pas[year] and theirs in {None, got.cents, *either_way(got.cents * 85, 100)}:
                p.unsure("what a list pays its PAs and NPs, by a rule read on their lines of plans folded across lists or too small to name too")
            elif theirs != mine:
                bad.append(f"pa_np_cents {self._said('cents', theirs)}, here {self._said('cents', mine)}")
            if bad:
                fault("a list's price that is not what its lines give", f"{where}: " + "; ".join(bad))
        p.same("Price lists: each code's price, the lines behind it, its share, its middle and what a PA or NP gets", n, wrong)

    def _pas_rules(self) -> None:
        """What each price list pays its PAs and NPs, whatever the code: one rule a year. Their payments, each beside the list's price for its
        code: ten or more, of which 60 percent are at 85 percent of it, or at the whole of it. And the same by the state of the office: a
        payer whose rule is another one in each state has no one price for them."""
        votes: dict[tuple, Counter] = defaultdict(Counter)
        prices = {key: got[0].cents for key, of in self.of_detection.items() if (got := list_price(of, key[1][0]))}
        self.loose_pas: Counter = Counter()             # year -> such lines on no price list the map names
        for l in self.lines:
            if l.rate is None or l.tier != "pa_np":
                continue
            to = self.map.list_of(l.plan)
            price = prices.get((to, (l.code, l.part, "facility" if l.facility else "office"), l.year)) if to else None
            self.loose_pas[l.year] += not to
            if price:
                of = "full" if near(l.rate, price) else "85" if within(l.rate, price, PA_OF) else "other"
                for state in {None, l.state or None}:
                    votes[to, l.year, state][of] += 1
        self.pas_lines = Counter({key[:2]: sum(of.values()) for key, of in votes.items() if key[2] is None})
        self.pas_rule: dict[tuple, dict] = defaultdict(dict)            # (list, year) -> {None: its rule, a state: its rule there}
        for (to, year, state), of in votes.items():
            (most, n), = of.most_common(1)
            if sum(of.values()) >= PA_RULE_LINES and n >= PA_RULE_SHARE * sum(of.values()) and most != "other":
                self.pas_rule[to, year][state] = most

    def _main_of(self, to: str) -> str:
        base = (self.map.lists.get(to) or {}).get("base")
        return next((i for i, r in self.map.lists.items() if not r["apart"] and r["base"] == base), to)

    def _pas_by_state(self, to: str, year: str) -> bool:
        """Whether a price list pays PAs and NPs by the state of the office: no one price is theirs then."""
        states = lambda rule: {r for state, r in rule.items() if state}         # noqa: E731
        by_state = states(self.pas_rule.get((to, year), {}))
        if len(by_state) < 2 and self.pas_lines[to, year] < PA_RULE_LINES:
            by_state = states(self.pas_rule.get((self._main_of(to), year), {}))
        return len(by_state) > 1

    def _to_a_pa(self, to: str, year: str, code: str, price: Read, pas: int | None, full: bool) -> tuple[int | None, set[int]]:
        """What a price list pays a PA or NP for a code, and what it could be by the way half a cent is rounded. A list apart with under ten
        such lines of its own goes by its payer's main one; Medicare pays them 85 percent where nothing on file says it."""
        if not own_service(code):
            return None, set()
        main, few = self._main_of(to), self.pas_lines[to, year] < PA_RULE_LINES
        if self._pas_by_state(to, year):
            return None, set()
        rule = self.pas_rule.get((to, year), {}).get(None) or (self.pas_rule.get((main, year), {}).get(None) if few else None)
        if pas or full or rule == "full":
            return pas or price.cents, set()
        if rule == "85" or any(r["list_id"] == main and r["kind"] == "medicare" for r in self.map.plans.values()):
            return nearest(price.cents * 85, 100), either_way(price.cents * 85, 100)
        return None, set()

    # ----------------------------------------------------------------------------- point 3: Medicare's fee, and Medicare's own rows
    def _states(self) -> None:
        """The state of each line's office (3.6): the one its 837 names; else that of the Medicare carrier the same clinician's claims
        of that day went to; else that of its office in EMA, where 20 or more such lines nearly all say one. For its fee last the one its
        payer's own name gives. A row none of whose lines has one is seen where its plan's lines are, and with none there, the practice's."""
        carriers = {(l.payer, l.payer_id): base[9:11] for l in self.lines if (base := (self.map.lists.get(self.map.list_of(l.plan)) or {}).get("base"))
                    and base[:9] == "Medicare " and base[9:11] in STATES}
        carrier: dict[tuple, str] = {}
        for l in self.lines:
            if (state := carriers.get((l.payer, l.payer_id))) and l.npi and l.day:
                carrier[l.npi, l.day] = state if carrier.get((l.npi, l.day), state) == state else ""
        seen: dict[str, Counter] = defaultdict(Counter)
        for l in self.lines:
            if l.location and (state := carrier.get((l.npi, l.day))):
                seen[l.location][state] += 1
        self.office_state = {o: v.most_common(1)[0][0] for o, v in seen.items() if sum(v.values()) >= 20 and v.most_common(1)[0][1] >= 0.9 * sum(v.values())}
        year: dict[int, Counter] = defaultdict(Counter)
        behind: dict[int, Counter] = defaultdict(Counter)
        self.mix: dict[str | None, Counter] = defaultdict(Counter)          # a plan (None: all of them) -> how many of its lines were seen where
        in_name = {i: m.group() for i, r in self.map.lists.items() if (m := re.search(rf"\b({'|'.join(STATES)})\b", r["base"] or ""))}
        for l in self.lines:
            l.state = l.state or carrier.get((l.npi, l.day)) or self.office_state.get(l.location)
            at = l.state or in_name.get(self.map.list_of(l.plan))
            if at and l.plan in self.map.plans and (l.per is not None or l.use in YEAR_USES):
                self.mix[l.plan][at] += 1
                self.mix[None][at] += 1
            if l.cell is not None:
                (year if l.use in YEAR_USES and self.in_year(l) else behind)[l.cell][at] += 1
        # what says a state that this check cannot see: an older line of no plan it can tell, and a visit of Medicare's own on a plan too small to name
        self.blind = (any(l.plan is None and l.state and (l.per is not None or l.use in YEAR_USES) for l in self.lines),
                      any(l.words[2] == "MB" and l.npi and (l.payer, l.payer_id) not in carriers for l in self.lines))
        # each row's: where the lines of its year's money were; with none, those a price is read on. A line nothing places is left out
        self.states = {i: Counter({s: n for s, n in (year.get(i) or behind.get(i) or NOBODY).items() if s}) for i in self.map.cells}

    @staticmethod
    def fees_of(cell: dict, year: str | None, states: Counter | dict) -> list[int]:
        """Medicare's published fee for a row: its place's, each state's by how many of the lines were there, 85 percent of it for a
        PA's or NP's own service, to the cent. First this check's own figure, then those that differ only in how a half cent is rounded
        or in taking the 85 percent once the states are averaged. Empty where there is no fee: a part of a service, a code or a year
        the table does not have."""
        if cell["part"] or cell["place"] == "center" or not year or not states:
            return []
        fees = {s: mpfs.medicare_amount(year, s, cell["code"], facility=cell["place"] == "facility") for s in states}
        if None in fees.values():
            return []
        lines = sum(states.values())
        if cell["clinician"] != "pa_np" or not own_service(cell["code"]):
            whole = sum(n * fees[s] for s, n in states.items())
            return sorted(either_way(whole, lines), reverse=True)
        first = nearest(sum(n * nearest(fees[s] * 85, 100) for s, n in states.items()), lines)
        ways = [either_way(fees[s] * 85, 100) for s in states]
        found = {x for way in itertools.product(*ways) for x in either_way(sum(n * f for n, f in zip(states.values(), way)), lines)}
        found |= either_way(85 * sum(n * fees[s] for s, n in states.items()), 100 * lines)
        return [first, *sorted(found - {first})]

    def fee(self, cell: dict, year: str | None, states: Counter | dict) -> int | None:
        return next(iter(self.fees_of(cell, year, states)), None)

    def medicare(self) -> None:
        p = self.point("3. Medicare's fee beside every row, and Medicare's own rows at 100 percent of it")
        self.fees: dict[int, int | None] = {}
        n = wrong = 0
        fields = ("medicare_cents", "medicare_last_cents", "medicare_next_cents")
        self._every_year(p)
        for i, c in self.map.cells.items():
            year, states = c["price_year"], self._where(i)
            self.fees[i] = None
            if c["place"] == "center" or not year:
                if any(c[f] is not None for f in fields):
                    wrong += 1
                    p.fault("a surgery center's own fee, set beside Medicare's for a clinician" if c["place"] == "center" else
                            "a fee of Medicare's on a row with no year of a price", named(c))
                continue
            n += 1
            ways = [self.fees_of(c, str(int(year) + k), states) for k in (0, -1, 1)]
            source = "published" if ways[0] else "paid"
            if source == "paid":
                ways = [[f] if (f := self._medicare_paid(c, str(int(year) + k))) else [] for k in (0, -1)] + [[]]
                source, ways = ("paid", ways) if ways[0] else (None, [[], [], []])
            self.fees[i] = next(iter(ways[0]), None)
            bad, by_half = [], False
            for field, way in zip(fields, ways):
                there, here = c[field], next(iter(way), None)
                by_half |= there != here and there in way
                if there != here and there not in way:
                    bad.append(f"{field} {self._said(field, there)}, here {self._said(field, here)}")
            if c["medicare_from"] != source:
                bad.append({("paid", "published"): "what Medicare paid is shown, though it has a published fee"}.get(
                    (c["medicare_from"], source), f"from {shown('word', c['medicare_from'])}, here {shown('word', source)}"))
            blind = (self.blind[1] or self.blind[0] and not self.states[i]) and self._between(c, year, fields)
            if not bad or blind or source != "published" and self.adrift[service_of(c), year]:
                self.fees[i] = c["medicare_cents"]          # (what differs for a reason makes no second difference in the gain)
            if not bad:
                if by_half:
                    p.because("half a cent of Medicare's fee, rounded the other way")
            elif source != "published" and self.adrift[service_of(c), year]:
                p.unsure("what Medicare paid for a code with no published fee, some of it on plans folded across lists or too small to name")
            elif blind:
                p.unsure("a fee between the two states': which visits were in which, by lines of other rows or plans that this check cannot all place")
            else:
                wrong += 1
                p.fault("a row beside another fee than Medicare's", f"{named(c)}, {shown('year', year)}: " + "; ".join(bad))
        p.same("Rows with a price: Medicare's fee in its year, the year before and the year after", n, wrong)
        self._medicares_own(p)

    def _where(self, i: int) -> Counter:
        """The states a row's fee is weighed by: its own lines', else its plan's, else the practice's."""
        return self.states[i] or self.mix.get(self.map.cells[i]["plan_id"]) or self.mix.get(None) or NOBODY

    def _every_year(self, p: Point) -> None:
        """Medicare's published fee in every year of its table, on each row with a price: what a contract that goes by an older or a newer
        fee is read against. A physician's, on a PA's row too: the contract says the PA's share itself. None on any other row."""
        n = wrong = 0
        for i, c in self.map.cells.items():
            n += 1
            try:
                there = json.loads(c["medicare_years"])
                there = there if isinstance(there, dict) and all(isinstance(f, int) for f in there.values()) else None
            except (TypeError, ValueError):
                there = None
            if there is None:
                wrong += 1
                p.fault("a row whose fees of every year cannot be read", named(c))
                continue
            states = self._where(i) if c["price_year"] else NOBODY
            ways = {y: self.fees_of(c | {"clinician": "physician"}, y, states) for y in mpfs.MPFS}
            here = {y: way[0] for y, way in ways.items() if way}
            if there == here:
                continue
            if there.keys() == here.keys() and all(there[y] in ways[y] for y in here):
                p.because("half a cent of Medicare's fee, rounded the other way")
            elif c["price_year"] and (self.blind[1] or self.blind[0] and not self.states[i]) and self._each_between(c, there):
                p.unsure("a fee between the two states': which visits were in which, by lines of other rows or plans that this check cannot all place")
            else:
                wrong += 1
                bad = [f"{shown('year', y)} {self._said('cents', there.get(y))}, here {self._said('cents', here.get(y))}"
                       for y in sorted(there.keys() | here.keys()) if there.get(y) != here.get(y)]
                p.fault("a row with other fees of Medicare's by year than its table's", f"{named(c)}: " + "; ".join(bad))
        p.same("Rows: Medicare's fee in every year of its table, a physician's", n, wrong)

    def _each_between(self, c: dict, there: dict) -> bool:
        """Whether a row's fees of every year are all between the two states', and are those of the years with one."""
        either = {y: [f for f in (self.fee(c | {"clinician": "physician"}, y, {s: 1}) for s in STATES) if f is not None] for y in mpfs.MPFS}
        either = {y: of for y, of in either.items() if of}
        return there.keys() == either.keys() and all(min(either[y]) <= f <= max(either[y]) for y, f in there.items())

    def _between(self, c: dict, year: str, fields: tuple) -> bool:
        """Whether a row's fees are all between the two states'."""
        for field, k in zip(fields, (0, -1, 1)):
            either = [f for f in (self.fee(c, str(int(year) + k), {s: 1}) for s in STATES) if f is not None]
            if c[field] is None and either or c[field] is not None and not (either and min(either) <= c[field] <= max(either)):
                return False
        return True

    def _medicare_paid(self, cell: dict, year: str) -> int | None:
        """What Medicare paid the practice for a code with no published fee: the price its carriers' payments say, ten of them or more, as
        detection reads them. Kentucky's carrier first, then the one with the most. Of a PA's or NP's own service 85 percent."""
        code, _part, _place = service = service_of(cell)
        found = []
        for i in {r["list_id"] for r in self.map.plans.values() if r["kind"] == "medicare" and r["list_id"]}:
            of, r = self.of_detection.get((i, service, year), {}), self.map.prices.get((i, service, year))
            n, price = sum(sum(amounts.values()) for amounts in of.values()), list_price(of, code)
            if year in self.locked and r:           # (its lines are not all on file any more)
                n, cents = r["lines_all"], r["price_cents"]
            else:
                cents = price and price[0].cents
            if n >= PA_RULE_LINES and cents:
                found.append((not (self.map.lists[i]["base"] or "").startswith("Medicare KY"), -n, i, cents))
        cents = min(found)[3] if found else None
        return nearest(cents * 85, 100) if cents and cell["clinician"] == "pa_np" and own_service(code) else cents

    def _medicares_own(self, p: Point) -> None:
        """The end-to-end check of 3.6: a Medicare row whose price is not Medicare's fee means that units, state, place or type of
        clinician is wrong somewhere, and then no other percent can be trusted."""
        table: dict[tuple, list[int]] = defaultdict(lambda: [0, 0, 0])
        full_charge = {(l.cell, l.per) for l in self.lines if l.cell is not None and l.per is not None and l.allowed == l.charge}
        by_few = 0
        for i, c in self.map.cells.items():
            row = self.map.plans.get(c["plan_id"]) or {}
            if row.get("kind") != "medicare" or c["group_name"] != "services" or c["clinician"] == "unnamed" or not compared(c["price_from"], c["price_share"]):
                continue
            if c["medicare_from"] != "published" or c["place"] == "center":
                p.because("Medicare's rows with no published fee to set beside them (a part of a service, a test, a center's own fee)", c["year_allowed_cents"])
                continue
            base = (self.map.lists.get(row["list_id"]) or {}).get("base") or ""
            of = table[base[9:11] if base[9:11] in STATES else "other", c["place"], c["clinician"]]
            price, fee = c["price_cents"], self.fees[i]
            of[0], of[2] = of[0] + 1, of[2] + (c["year_allowed_cents"] or 0)
            by_few += c["price_from"] == "few"
            if price == fee or price in self.fees_of(c, c["price_year"], self.states[i]):
                of[1] += 1
            elif len(self.states[i]) > 1 and price in {self.fee(c, c["price_year"], {s: 1}) for s in self.states[i]}:
                p.because("a carrier's row with lines seen in both states: one state's fee, beside the mix of the two", c["year_allowed_cents"])
            elif fee and price < fee and (i, price) in full_charge:
                p.because("Medicare paid the practice's own charge, which is under its fee", c["year_allowed_cents"])
            else:
                p.fault("Medicare's own price is not its published fee", f"{named(c)}, {shown('year', c['price_year'])}: {self._said('cents', price)}, "
                        f"and the fee is {self._said('cents', fee)}", c["year_allowed_cents"])
        if not table:
            large = {words for words in {l.words[:4] for l in self.lines if l.words[2] == "MB"}         # (under 11 patients in the year have no row)
                     if people(l for l in self.lines if l.words[:4] == words and self.in_year(l)) >= MIN_PATIENTS}
            of: dict[tuple, Counter] = defaultdict(Counter)
            for l in self.lines:
                if (l.per is not None and l.words[:4] in large and l.year == self.year and not l.part and l.place != "center" and l.clinician
                        and mpfs.medicare_amount(l.year, "KY", l.code)):
                    of[l.words[:4], l.code, l.place, l.clinician][l.per] += 1
            enough = any(sum(amounts.values()) >= PRICE_LINES and max(amounts.values()) >= PRICE_SHARE * sum(amounts.values()) for amounts in of.values())
            (p.fault if enough else p.unsure)("no row of Medicare's has a price to set beside its fee: nothing here shows that units, state, place and "
                                              "clinician are read right")
        for (state, place, clinician), (n, right, cents) in sorted(table.items()):
            p.say(f"   Medicare {state}, {shown('word', place)}, {shown('word', clinician)}: {n:,} rows, {right:,} at 100 percent "
                  f"({money(cents)} allowed in the year)")
        if by_few:
            p.say(f"   {by_few:,} of these prices are read on 5 to 19 payments, which count since the design's change on few payments.")

    # ---------------------------------------------------------------------------------------------- point 4: the percent and the gain
    def _never(self) -> set[str]:
        """The codes the owner never pursues: the rules in force that name codes for every payer, and nothing narrower."""
        have = columns(self.conn, "hide_rules")
        if not {"payer_group", "signal", "code"} <= have:
            return set()
        where = " AND ".join([f"COALESCE({c}, '*') IN ('*', '')" for c in ("payer_group", "signal", "modifier", "reason") if c in have]
                             + ["removed_at IS NULL"] * ("removed_at" in have))
        return {code.strip().upper() for (codes,) in self.conn.execute(f"SELECT code FROM hide_rules WHERE {where}")
                for code in str(codes or "").split(",") if re.fullmatch(r"[A-Z0-9]{3,7}", code.strip().upper())}

    @staticmethod
    def today(allowed: int, older: int, price: int | None, last: int | None, moved: int = 0) -> int:
        """What the year's services on a row are allowed at its price now: what was allowed at last year's price (`older`) is turned into
        this year's, where last year's is known, and with it goes what a change inside a year makes of the services before it (`moved`).
        Else a price cut would show as a gain that is partly the cut itself."""
        return allowed + moved + (nearest(older * price, last) - older if older and last and price else 0)

    @staticmethod
    def gain(today: int, units: int, charge: int, price: int, fee: int) -> tuple[int, bool]:
        """(what the year's services on a row would be allowed at the fee, less what they are at today's price; whether the practice's own
        charge holds it). A payer pays the lower of its price and the charge, so the fee counts only up to the practice's average charge a
        unit. That average can be of bills from before the practice raised its fees, so it never counts as less than what the plan pays."""
        held = min(fee, max(nearest(charge, units), price)) if units > 0 and charge > 0 else fee
        return nearest(today * (held - price), price), held < fee

    def _plan_gain(self, rowed: Iterable[tuple]) -> dict:
        """A plan's percent and gain by 3.8, from its services' rows: (allowed, units, charge, paid, older, last year's price, what a price that
        moved inside a year makes of the services before it, price or None, fee or None)."""
        out = dict(services=0, compared=0, paid=0, today=0, gain=0, below=0, above=0, held=0)
        for allowed, units, charge, paid, older, last, moved, price, fee in rowed:
            out["services"] += allowed
            if price and fee and MEDICARE_BAND[0] * fee <= price <= MEDICARE_BAND[1] * fee:
                today = self.today(allowed, older, price, last, moved)
                gain, held = self.gain(today, units, charge, price, fee)
                for k, x in (("compared", allowed), ("paid", paid), ("today", today), ("gain", gain), ("below" if gain > 0 else "above", gain),
                             ("held", held)):
                    out[k] += x
        out["enough"] = out["services"] > 0 and 2 * out["compared"] >= out["services"]
        return out

    @staticmethod
    def _percent(of: dict) -> str:
        return f"{of['today'] / (of['today'] + of['gain']):.1%}" if of["today"] + of["gain"] else "none"

    def the_gain(self) -> None:
        p = self.point("4. The percent and the yearly gain of the largest plans, against Medicare's fee")
        never, by_plan = self._never(), defaultdict(list)
        wants = {i: self.map.cells[i] if verdict == "unsure" else want for i, (verdict, _words, want) in self.verdicts.items()}
        own_year: dict[int, list] = defaultdict(lambda: [0] * 5)
        for l in self.lines:
            if l.cell is not None and l.use in YEAR_USES and self.in_year(l):
                older = l.allowed if l.year < (wants[l.cell]["price_year"] or "") else 0
                own_year[l.cell] = [a + b for a, b in zip(own_year[l.cell], (l.allowed, self.units_of(l), l.charge, l.paid, older))]
        few_rows: Counter = Counter()
        for i, c in self.map.cells.items():
            if c["group_name"] != "services":
                continue
            counts = c["code"] not in never and c["clinician"] != "unnamed"
            want, theirs = wants[i], compared(c["price_from"], c["price_share"])
            ours = compared(want["price_from"], want["price_share"])
            few_rows[c["plan_id"]] += bool(counts and theirs and c["price_from"] == "few" and c["medicare_cents"])
            by_plan[c["plan_id"]].append((
                (*(c[f] or 0 for f in ("year_allowed_cents", "year_units", "year_charge_cents", "year_paid_cents", "year_older_cents")), c["last_cents"],
                 c["year_moved_cents"] or 0, c["price_cents"] if counts and theirs else None, c["medicare_cents"]),
                (*own_year[i], want["last_cents"], want["year_moved_cents"] or 0, want["price_cents"] if counts and ours else None, self.fees[i])))
        self.gains = {plan: self._plan_gain(r[0] for r in by_plan[plan]) for plan in self.map.plans}
        ours = {plan: self._plan_gain(r[1] for r in by_plan[plan]) for plan in self.map.plans}
        wrong = [plan for plan in self.gains if self.gains[plan] != ours[plan]]
        for plan in wrong:
            a, b = self.gains[plan], ours[plan]
            p.fault("a plan whose gain by its rows is not the gain by its lines", f"plan {shown('id', plan)}: {money(a['gain'])} on "
                    f"{money(a['compared'])} compared; here {money(b['gain'])} on {money(b['compared'])}", a["gain"] - b["gain"])
        p.same("Plans and folds: the gain from the map's rows, and once more from the store's own lines", len(self.gains), len(wrong))
        year = {plan: sum((self.map.uses.get((plan, u)) or {}).get("year_allowed_cents") or 0 for u in YEAR_USES) for plan in self.map.plans}
        with_gain = [plan for plan, r in self.map.plans.items() if r["negotiable"] == "yes" and self.gains[plan]["enough"]]
        p.say("The five largest the practice can negotiate with, as their pages should say:")
        for plan in sorted(with_gain, key=lambda x: (-year[x], x))[:5]:
            g, allowed = self.gains[plan], year[plan]
            p.say(f"   plan {shown('id', plan)}: {money(allowed)} allowed in the year, {g['compared'] / g['services']:.0%} of its services compared, "
                  f"{self._percent(g)} of Medicare's fee. Gain {money(g['gain'])}: {money(g['below'])} below, {money(g['above'])} above; the insurer's part "
                  f"{money(nearest(g['gain'] * g['paid'], g['compared']))}.")
            if g["held"] or few_rows[plan]:
                p.say(f"      ({g['held']:,} rows are held to the practice's own charge, and {few_rows[plan]:,} rest on 5 to 19 payments.)")
        self._first_box(p)

    def _first_box(self, p: Point) -> None:
        """What the page's first box should name: a contract is with an insurer, so it is the insurer whose plans of one kind together
        have the largest gain; one whose plans have no percent together may be named by its best plan. Where none of these pays under
        Medicare's fee, one plan alone that does, since its insurer's better plans hide it; and where none does, the one that pays the least."""
        together: dict[tuple, list[str]] = defaultdict(list)
        for plan, r in self.map.plans.items():
            if r["negotiable"] == "yes" and r["kind"] and r["insurer_id"]:
                together[r["insurer_id"], r["kind"]].append(plan)
        found, under = [], []
        for (insurer, kind), plans in together.items():
            has = [x for x in plans if self.gains[x]["enough"]]
            total = {k: sum(self.gains[x][k] for x in has) for k in ("compared", "today", "gain")}
            if 2 * total["compared"] >= sum(self.gains[x]["services"] for x in plans) > 0:
                found.append((f"insurer {shown('id', insurer)}, its {len(plans)} "
                              f"{'Medicare Advantage' if kind == 'medicare_advantage' else 'commercial'} plans together", total))
            else:
                found += [(f"plan {shown('id', x)} (its insurer's plans have no percent together)", self.gains[x]) for x in has]
            under += [x for x in has if self.gains[x]["gain"] > 0]
        words, best = max(found, key=lambda f: (f[1]["gain"], f[0]), default=("", None))
        if best and best["gain"] <= 0 and under:
            one = max(under, key=lambda x: (not self.map.plans[x].get("fold"), self.gains[x]["gain"], x))
            words, best = f"plan {shown('id', one)} (its insurer's better plans hide it together)", self.gains[one]
        if best and best["gain"] > 0:
            p.say(f"The first box should name {words}: {self._percent(best)} of Medicare's fee, a gain of {money(best['gain'])}.")
        elif best:
            words, best = min(found, key=lambda f: f[1]["today"] / (f[1]["today"] + f[1]["gain"]))
            p.say("No insurer the practice can negotiate with pays under Medicare's fee, so the first box should say that. The least of it pays "
                  f"{words}: {self._percent(best)}.")

    # ------------------------------------------------------------------------------------------- point 5: payer_rates and the lists
    def the_other_table(self) -> None:
        """payer_rates reads the same payments by an older rule. Where it has another price than the insurer's main list, its rule is
        walked over to the list's one step at a time, and the steps that move the price are the reason."""
        p = self.point("5. Detection's payer_rates, beside each insurer's main price list")
        mains = {r["base"]: i for i, r in self.map.lists.items() if not r["apart"]}
        theirs = rows(self.conn, "SELECT payer_group, year, code, tier, pos_class, mode_cents, n FROM payer_rates") \
            if "payer_rates" in self.store.tables else []
        # a line's payer is its list's. But an employer group with prices of its own can be paid through several payers of one insurer,
        # and its list says one of them: there it is the payer whose main list the other lines of the same name are on
        home: dict[tuple, Counter] = defaultdict(Counter)
        for l in self.lines:
            on = self.map.lists.get(self.map.list_of(l.plan))
            if on and not on["apart"]:
                home[l.words[:3]][on["base"]] += 1
        index: dict[tuple, list[Line]] = defaultdict(list)
        loose: Counter = Counter()              # such lines on no price list the map names
        for l in self.lines:
            on, place = self.map.lists.get(self.map.list_of(l.plan)), "facility" if l.facility else "office"
            if l.status in PRIMARY and l.paid > 0 and l.allowed and l.code and not (l.changed or l.part or l.repriced or l.cut or l.rank > 1):
                if on:
                    base = home[l.words[:3]].most_common(1)[0][0] if on["apart"] and l.words[:3] in home else on["base"]
                    index[base, l.year, l.code, place].append(l)
                else:
                    loose[l.year, l.code, place] += 1
        if not theirs:
            enough = any(n >= FEW_LINES for of in index.values() for n in Counter(l.tier for l in of if self._counts_there(l)).values())
            (p.fault if enough else p.unsure)("payer_rates is empty: there is nothing to compare the lists with")
            return
        n = same = unnamed = 0
        for r in theirs:
            main = mains.get(r["payer_group"])
            if main is None:
                unnamed += 1
                continue
            rec = self.map.prices.get((main, (r["code"], "", r["pos_class"]), r["year"]))
            pa = r["tier"] == "nonphysician" and own_service(r["code"])
            price = rec and (pa and rec["pa_np_cents"] or rec["price_cents"])
            n += 1
            if price == r["mode_cents"]:
                same += 1
                continue
            where = (f"list {shown('id', main)}, {shown('code', r['code'])}, {shown('year', r['year'])}: {money(r['mode_cents'])} there, "
                     f"{self._said('cents', price)} on the list")
            if r["year"] in self.locked:
                p.because("a year the archive has taken lines of: both tables keep it as it was read then")
                continue
            at = r["year"], r["code"], r["pos_class"]
            verdict, why = self._walk(r, index[r["payer_group"], *at], loose[at], main, price, pa)
            getattr(p, verdict)(*((why, where) if verdict == "fault" else (why,)))
        p.say(f"{n:,} prices compared, {same:,} agree, {n - same:,} do not. {unnamed:,} more are of payers with no main price list on the map (their "
              "plans are too small to name, or all pay by lists of their own).")

    @staticmethod
    def _usual(amounts: list[int]) -> int | None:
        """payer_rates' own usual amount: the most common, of two as common the one nearest the middle, then the lower."""
        cnt, line = Counter(amounts), sorted(amounts)
        return min(cnt, key=lambda a: (-cnt[a], abs(a - line[len(line) // 2]), a)) if cnt else None

    @staticmethod
    def _counts_there(l: Line) -> bool:
        """payer_rates reads lines of one unit, or none said, and none under Medicare's rule of 2027."""
        return l.said in (None, 1) and not l.same_day

    def _walk(self, r: dict, lines: list[Line], loose: int, main: str, price: int | None, pa: bool) -> tuple[str, str]:
        tier = {"physician": "physician", "nonphysician": "pa_np"}.get(r["tier"])
        its_own = [l for l in lines if l.tier == tier and self._counts_there(l)]
        at = self._usual([l.allowed for l in its_own])
        if len(its_own) != r["n"] or at != r["mode_cents"]:
            if 0 < r["n"] - len(its_own) <= loose:
                return "unsure", "a price some of whose lines are of plans folded across lists, or too small to name"
            return "fault", "a price of payer_rates that this check does not find on the payer's lines"
        moved = []
        clean = {l.key for l in lines if l.rate is not None and self.map.list_of(l.plan) == main and l.place != "center"}
        full = [l for l in lines if l.key in clean and l.per is not None]
        theirs = [l for l in full if l.tier == "pa_np"]
        pools = self.of_list.get((main, (r["code"], "", r["pos_class"]), r["year"]), {})
        for words, amounts in (
                ("plans with a price list of their own are not on the main one", [l.allowed for l in its_own if self.map.list_of(l.plan) == main]),
                ("a price set by the clinician's own contract (CO-147) is not the list's",
                 [l.allowed for l in its_own if self.map.list_of(l.plan) == main and not l.own_contract]),
                ("the surgery center's own claims are not on the list", [l.allowed for l in its_own if l.key in clean]),
                ("a payment taken back, listed again later or paid as second insurer is no price on the list",
                 [l.allowed for l in its_own if l.key in clean and l.per is not None]),
                ("a line of several units counts at its amount a unit", [l.per for l in full if l.tier == tier]),
                ("the list reads the lines of every clinician not known to be a PA or NP together",
                 [l.per for l in (theirs if pa else full if not own_service(r["code"]) else [l for l in full if l.tier != "pa_np"])]),
                ("a clinician whom only the practice's own claim names counts on the list",
                 [*(pools.get("pa_np", NOBODY) if pa else sum((of for k, of in pools.items() if k != "pa_np"), Counter())).elements()]),
                *([("the physicians the remittances or the claims name say another price than the visits that name nobody: they say it alone",
                    [*pools["physician"].elements()])] if not pa and physicians_alone(pools, r["code"]) else [])):
            now = self._usual(amounts)
            if now != at:
                moved.append(words)
            at = now
        if at != price:
            moved.append("the list gives a PA or NP 85 percent of its full price, or that full price, where their own lines are few" if pa else
                         "the list leaves out payments at half or at 85 percent, takes the higher of two amounts as common, and shows none under five lines")
        got = the_lists(pools, r["code"])
        wants = {None} if got is None else {got[1], got[0].cents, *either_way(got[0].cents * 85, 100)} if pa else {got[0].cents}
        if price not in wants and not self.adrift[(r["code"], "", r["pos_class"]), r["year"]]:
            return "fault", "a price of the list that its own lines do not give"
        return "because", "; ".join(moved)

    # ------------------------------------------------------------------------------ plans, names, patients and items (3.2, 3.9, 5.1)
    TYPES = {"12": "PPO", "13": "POS", "14": "EPO", "15": "indemnity", "HM": "HMO", "MB": "Part B", "MA": "Part A"}     # by filing code

    def _type(self, words: tuple) -> str | None:
        """A plan's product type: the one its contract class names, else its filing code's."""
        named_types = [w for w in ("PPO", "HMO", "POS", "EPO", "INDEMNITY") if w in words[3].split()]
        return (named_types[0] if named_types[0] != "INDEMNITY" else "indemnity") if named_types else self.TYPES.get(words[2])

    def the_plans(self) -> None:
        p = self.point("Plans: patients, names, folds, and what may never be stored (3.2, 5.1)")
        in_months, ever, sure = defaultdict(set), defaultdict(set), defaultdict(lambda: [0, 0])
        months: dict[str, set] = defaultdict(set)
        parts: dict[str, set] = defaultdict(set)            # the plans inside a row: its product types and contract classes
        worded: dict[str, set] = defaultdict(set)           # ... and what its lines carry, which a fold across price lists needs
        for l in self.lines:
            if l.plan is None:
                continue
            sure[l.plan] = [a + b for a, b in zip(sure[l.plan], (1, self.in_year(l)))]
            if l.month in self.real_months:
                months[l.plan].add((l.month, l.paid > 0))
            part = self._type(l.words), l.words[3]
            parts[l.plan].add(part)
            worded[l.plan].add(l.words)
            for key in ((l.plan,), (l.plan, "payer", l.payer.strip()), (l.plan, "part", part), (l.plan, "words", l.words)):
                ever[key].add(l.person)
                if self.in_year(l):
                    in_months[key].add(l.person)
        heads = lambda of: len(of - {None})         # noqa: E731

        def patients(*key) -> int:                  # in the year; of one with none there, on any line on file
            return heads(in_months.get(key) or set()) or heads(ever.get(key) or set())
        few = lambda n: "fewer than 11" if n < MIN_PATIENTS else f"{n:,}"       # noqa: E731
        classes = {l.words[3] for l in self.lines if l.words[3]}
        n = wrong = 0

        def fault(kind: str, plan: str, more: str = "") -> None:
            nonlocal wrong
            wrong += 1
            p.fault(kind, f"plan {shown('id', plan)}{more}")
        for plan, r in self.map.plans.items():
            n += 1
            # lines the map counts under the plan that this check cannot place there: each may be one more patient
            counted = [sum(u[f] or 0 for (of, _use), u in self.map.uses.items() if of == plan) for f in ("lines", "year_lines")]
            hidden, of_the_year = (max(0, a - b) for a, b in zip(counted, sure[plan]))
            low, says = patients(plan), r["patients"] or 0
            high = low + (of_the_year if heads(in_months.get((plan,)) or set()) else hidden)
            if of_the_year and not heads(in_months.get((plan,)) or set()):
                low = 0
            if says < MIN_PATIENTS or high < MIN_PATIENTS:
                fault("a row of fewer than 11 patients", plan)
            elif not low <= says <= high:
                fault("a row that says another number of patients", plan, f": {says:,}, here {few(low)}" + (f" to {few(high)}" if high > low else ""))
            try:
                names = json.loads(r["payer_names"] or "[]")
            except ValueError:
                names = []
            if names and r["fold"] or len(names) > NAMES_MAX:
                fault("payers' names on a fold, or more than 8 of them", plan)
            known = {name: heads(of) for (at, *what), of in ever.items() if at == plan and what[:1] == ["payer"] for name in what[1:]}
            for name in names:
                if known.get(name, 0) + hidden < MIN_PATIENTS:
                    fault("a payer's name with fewer than 11 patients behind it", plan)
            if not r["fold"] and len(names) < NAMES_MAX and any(of >= MIN_PATIENTS and name and name not in names for name, of in known.items()):
                fault("a payer's name with 11 patients or more that the plan does not give", plan)
            here = [(min(of), max(of)) for of in ({m for m, _paid in months[plan]}, {m for m, paid in months[plan] if paid}) if of]
            if not here:
                p.unsure("a plan none of whose lines is on a row (all second answers, denials, with no allowed amount, or too old): its patients and months")
            elif not any((r["first_month"], r["last_month"]) == of or hidden and r["first_month"] <= of[0] and of[1] <= r["last_month"] for of in here):
                fault("a row that says other months of payments", plan, f": {shown('month', r['first_month'])} to {shown('month', r['last_month'])}")
            if r["fold"]:
                inside = [patients(plan, "part", part) for part in parts[plan]] if r["fold"] == "list" else [patients(plan, "words", w) for w in worded[plan]]
                if any(n >= MIN_PATIENTS for n in inside):
                    fault("a plan with 11 patients or more, hidden in a fold", plan)
                if len(parts[plan]) > (r["folded"] or 0) or r["fold"] == "list" and not hidden and len(parts[plan]) != r["folded"]:
                    fault("a fold that holds another number of plans than it says", plan)
            else:
                types = {kind for kind, _cls in parts[plan]}
                if types and types != {r["ptype"]} and not (plan in self.apart and r["ptype"] in {None, *types}):
                    fault("a plan of another product type than its lines say", plan)
                inside = plain(m.group(1)) if (m := re.search(r"\(([^()]*)\)\s*$", r["name"] or "")) else ""
                if parts[plan] and inside in classes and inside not in {cls for _kind, cls in parts[plan]}:
                    fault("a plan under the contract class of another", plan)
        p.same("Plans and folds: patients, payers' names, months, type and what a fold holds", n, wrong)
        self._own_keys(p)
        bad = 0
        for i, c in self.map.cells.items():
            for_price, unsure = self._behind_the_price(c)
            few_here = min(heads({l.person for l in self.on_row[i] if self.in_year(l)}) or heads({l.person for l in self.on_row[i]}), for_price) < MIN_PATIENTS
            if bool(c["few_patients"]) != few_here:
                if few_here and unsure:
                    p.unsure("a price list's price some of whose lines are of plans folded across lists, or too small to name: how many patients are behind it")
                    continue
                bad += 1
                p.fault("a row not marked as resting on fewer than 11 patients" if few_here else
                        "a row marked as resting on few patients, with 11 or more", named(c))
            if c["group_name"] != group_of(c["code"]):
                bad += 1
                p.fault("a code in the wrong group (services, drugs, skin substitutes, radiation)", named(c), c["year_allowed_cents"])
        p.same("Rows: the mark for fewer than 11 patients, and the group of the code", len(self.map.cells), bad)
        held = Counter(r["list_id"] for r in self.map.plans.values() if r["list_id"])
        for i, r in self.map.lists.items():
            if held[i] != r["plans"]:
                p.fault("a price list that says another number of plans", f"list {shown('id', i)}: {shown('count', r['plans'])}, here {held[i]:,}")
        for i in held.keys() - self.map.lists.keys():
            p.fault("a plan on a price list that is not there", f"list {shown('id', i)}")
        for base, of in Counter(r["base"] for r in self.map.lists.values() if not r["apart"]).items():
            if of > 1:
                p.fault("an insurer with more than one main price list", n=of)
        self._many_companies(p)
        self._offices(p)
        self._nothing_private(p)

    def _own_keys(self, p: Point) -> None:
        """The key a plan keeps when detection reads its prices apart from its payer's: what a person says of the plan goes by it. It is
        made of the insurer, the line of business, the product type, the contract class and the payer whose list it is or was read apart
        from, and of an employer's group only where that group's own prices make the plan. A fold is no plan, so it has none."""
        key = self._key(self.conn)
        if not re.fullmatch(r"[0-9a-f]{32}", str(key)):
            return                                  # (said by _nothing_private: without the key no id can be made again)
        words_of: dict[str, set] = defaultdict(set)
        for l in self.lines:
            words_of[l.plan].add(l.words)
        label = lambda kind, value: kind + hashlib.sha256(f"{kind}|{value}".encode()).hexdigest()[:8]        # noqa: E731
        # (a payer group of many companies has no list on the map: its name is detection's own, with the line of business at its end)
        many = {(g or "").partition("#plan:")[0] for (g,) in (self.conn.execute("SELECT DISTINCT payer_group FROM exposure") if "exposure" in self.store.tables else ())}
        many = {g for g in many if g.startswith(MANY_COMPANIES)} | set(MANY_COMPANIES)
        every_class = {w[3] for of in words_of.values() for w in of}
        n = wrong = 0
        kept: Counter = Counter()
        for plan, r in self.map.plans.items():
            n += 1
            if r["fold"]:
                if r["plan_key"] is not None:
                    wrong += 1
                    p.fault("a key of its own on a fold, which is no plan", f"plan {shown('id', plan)}")
                continue
            kept[r["plan_key"]] += 1
            classes = {w[3] for w in words_of[plan]} or every_class      # (a plan none of whose lines is on a row: one of the store's own)
            # the group is in the key only where the page names the plan by it, which it does only on a price list of the group's own
            by_group = plan in self.apart and re.search(r", (?:group #[0-9a-f]{6}|an employer group)", r["name"] or "")
            groups = [g for g in map(self._groups, words_of[plan]) if g] if by_group else []
            employers = [label("g", g) for g in set.intersection(*groups)] if groups else [None]
            bases = {self.map.lists[r["list_id"]]["base"]} if r["list_id"] in self.map.lists else many
            may_be = {hmac.new(bytes.fromhex(key), json.dumps(["plan_key", *(v or "" for v in (
                r["insurer"], r["lob"], r["ptype"], cls and label("c", cls), base, employer))], separators=(",", ":")).encode(), hashlib.sha256).hexdigest()[:12]
                for cls in classes for base in bases for employer in employers}
            if r["plan_key"] not in may_be:
                wrong += 1
                p.fault("a plan whose own key is not made of what the plan is", f"plan {shown('id', plan)}")
        for of in kept.values():
            if of > 1:
                wrong += of - 1
                p.fault("plans with one key between them: what a person says of one would be said of the other", n=of - 1)
        p.same("Plans: the key each keeps when its prices are read apart", n, wrong)

    def _many_companies(self, p: Point) -> None:
        """A payer group that holds many companies has one price in detection, but no company of it is ever held to another's: such a plan
        has no price list, and shows what its own payments say. Every other named plan has one."""
        for i, r in self.map.lists.items():
            if (r["base"] or "").startswith(MANY_COMPANIES):
                p.fault("a price list of a payer group that holds many companies", f"list {shown('id', i)}")
        # (detection's own count of the lines it read says which payer groups were paid for a code, by a clinician, in a month)
        paid_by: dict[tuple, set] = defaultdict(set)
        for *of, group in self.conn.execute("SELECT DISTINCT month, npi, code, pos_class, payer_group FROM exposure") if "exposure" in self.store.tables else ():
            paid_by[tuple(of)].add(group or "")
        without = {plan for plan, r in self.map.plans.items() if not r["fold"] and not r["list_id"]}
        for l in self.lines if without else ():
            if l.plan in without and l.status in PRIMARY and not l.changed:
                groups = paid_by.get((l.month, l.npi, l.code, "facility" if l.facility else "office"))
                if groups and not any(g.startswith(MANY_COMPANIES) for g in groups):
                    without.discard(l.plan)
                    p.fault("a plan with no price list, though its payer group is one company's", f"plan {shown('id', l.plan)}")

    def _behind_the_price(self, c: dict) -> tuple[int, bool]:
        """(how many patients' payments a row's price was read on, whether some of them may be out of this check's sight): its price
        list's, to that type of clinician; else the plan's own; and of a price that moved inside the year, those since. Of a physician's price
        the visits that name nobody too, but where it was read without them. One patient can have made all of those payments, and then the price
        is what one patient was paid for."""
        if c["price_cents"] is None:
            return MIN_PATIENTS, False
        by_list = c["price_from"] == "list"
        key = self.map.list_of(c["plan_id"]) if by_list else c["plan_id"], service_of(c), c["price_year"]
        paid_to, of = self.paid_to.get(key, {}), (self.of_list if by_list else self.of_plan).get(key, {})
        moved = [self._list_moves(*key).get(c["clinician"])] if by_list else self.moved(c["plan_id"], *key[1:2], c["clinician"], key[2])
        if moved and moved[-1]:
            of, paid_to = self._side(key, since=moved[-1].day)[0], defaultdict(set)
            for kind, l in self._on_a_side(key, since=moved[-1].day)[0]:
                paid_to[kind].add(l.person)
        kinds = {c["clinician"]} if c["clinician"] != "any" else set(paid_to)
        if c["clinician"] == "physician" and not (on_known_alone(of, c["code"]) and not (by_list and c["price_year"] in self.locked)):
            kinds.add(None)
        return len(set().union(*(paid_to.get(k, ()) for k in kinds)) - {None}), by_list and bool(self.adrift[service_of(c), c["price_year"]])

    def _offices(self, p: Point) -> None:
        on_file = {l.location for l in self.lines if l.location}
        for r in self.map.offices.values():
            if r["name"] not in on_file:
                p.fault("an office that is no location of EMA's")
            elif r["state"] and self.office_state.get(r["name"], r["state"]) != r["state"]:
                p.fault("an office in another state than its claims say")

    def _nothing_private(self, p: Point) -> None:
        """No group number, coded contract class, member number, claim, check or patient's name in any text of the map. What is found is
        never printed: only the kind, and where. (Of the build's own record its texts, each by itself: a day, the time it was built and a count
        can be some group's number by chance.)"""
        def said(value: Any) -> Iterable[str]:
            for v in value.values() if isinstance(value, dict) else value if isinstance(value, list) else (value,):
                if isinstance(v, (dict, list)):
                    yield from said(v)
                elif isinstance(v, str):
                    yield re.sub(r"\b\d{4}-\d\d-\d\d(T[\d:.]+(Z|[+-]\d\d:\d\d)?)?", " ", v)
        texts = [(f"imap_plans.{f}, plan {shown('id', i)}", r[f]) for i, r in self.map.plans.items()
                 for f in ("insurer", "lob", "kind", "ptype", "name", "short_name", "payer_names")]
        texts += [(f"imap_lists.{f}, list {shown('id', i)}", r[f]) for i, r in self.map.lists.items() for f in ("base", "name")]
        texts += [("imap_offices.name", r["name"]) for r in self.map.offices.values()]
        texts += [("imap_list_prices.pa_np_how", t) for t in {r["pa_np_how"] for r in self.map.prices.values()}]
        texts += [(where, text) for where, record in (("the build's own record", self.map.info), ("the record of a failed build", self.map.error))
                  for text in said(record)]
        spaced: dict[str, set] = defaultdict(set)
        joined: dict[str, set] = defaultdict(set)
        for where, text in texts:
            words = plain(re.sub(r"#[0-9a-f]{6}\b", " ", str(text or ""))).split()      # (a label keyed with the store's salt names nobody)
            for size in range(1, 5):
                for i in range(len(words) - size + 1):
                    joined["".join(words[i:i + size])].add(where)
                    if size > 1:
                        spaced[" ".join(words[i:i + size])].add(where)
        looked = 0
        coded = lambda v: len(v) >= 4 and any(ch.isdigit() for ch in v)         # noqa: E731
        for kind, sql in (("an employer group's number", "SELECT DISTINCT group_number FROM claims"),
                          ("an employer group's number", "SELECT DISTINCT sbr_group_number FROM claims_837"),
                          ("a member's number", "SELECT DISTINCT patient_id FROM claims"),
                          ("a claim's number", "SELECT DISTINCT patient_control_number FROM claims"),
                          ("a check's number", "SELECT DISTINCT trace_number FROM transactions")):
            table, column = sql.split()[4], sql.split()[2]
            if column not in columns(self.conn, table):
                continue
            for (value,) in self.conn.execute(sql):
                looked += 1
                for where in joined.get(letters(value), ()) if coded(letters(value)) else ():
                    p.fault(f"{kind} in the map's own text", where)
        for (value,) in self.conn.execute("SELECT DISTINCT contract_class FROM claims"):
            looked += 1
            if re.search(r"\d{4}", value or ""):        # (a class with no run of digits is a product's name)
                for where in joined.get(letters(value), ()):
                    p.fault("a contract class that is a code, in the map's own text", where)
        for last, first in self.conn.execute("SELECT DISTINCT patient_last, patient_first FROM claims"):
            looked += 1
            for name in {plain(f"{last or ''} {first or ''}"), plain(f"{first or ''} {last or ''}")} if last and first else ():
                for where in spaced.get(name, ()):
                    p.fault("a patient's name in the map's own text", where)
        insurers = {r["insurer_id"] for r in self.map.plans.values() if r["insurer_id"]}
        for kind, ids in (("a plan", self.map.plans), ("a list", self.map.lists), ("an insurer", insurers)):
            p.fault(f"the id of {kind} that is not 12 hex characters", n=sum(not re.fullmatch(SHOWN["id"], str(i)) for i in ids))
        if not re.fullmatch(r"[0-9a-f]{32}", str(self._key(self.conn))):
            p.fault("no key for the map's ids in the store: anyone could test a guessed group number against them")
        p.say(f"{len(texts):,} texts of the map, searched for {looked:,} group, member, claim and check numbers, coded classes and patients' names "
              "of the store.")

    @staticmethod
    def _key(conn: sqlite3.Connection) -> str:
        return (conn.execute("SELECT value FROM meta WHERE key = 'imap:key'").fetchone() or ("",))[0] or ""

    def the_items(self) -> None:
        p = self.point("Open short payments, each on one plan (3.9)")
        signals = (*RATE_ITEMS, *CONTRACT_ITEMS)
        found = {r["finding_id"]: r for r in rows(self.conn, f"""SELECT finding_id, signal, payer_group, procedure_code, line_key, work_state,
                                                                 COALESCE(stale, 0) AS stale FROM findings
                                                                 WHERE signal IN ({', '.join('?' * len(signals))})""", signals)}
        bases = {r["base"] for r in self.map.lists.values()}
        wrong = 0
        listed = set()

        def fault(kind: str, i: str) -> None:
            nonlocal wrong
            wrong += 1
            p.fault(kind, f"item {shown('item', i)}")
        for r in self.map.items:
            i, f = r["finding_id"], found.get(r["finding_id"])
            listed.add(i)
            line = self.store.lines.get((f or {}).get("line_key"))
            if f is None:
                fault("an item that is not among detection's rate items", i)
            elif (r["signal"], r["code"]) != (f["signal"], f["procedure_code"]):
                fault("an item with another signal or code than detection gives it", i)
            elif r["signal"] in CONTRACT_ITEMS:
                if r["plan_id"] is not None or r["list_id"] is None:
                    fault("a contract question on a plan, or on no price list: it is its price list's", i)
            elif r["plan_id"] and (r["plan_id"] not in self.map.plans or self.map.list_of(r["plan_id"]) not in (None, r["list_id"])):
                fault("an item on a plan that is not there, or on another price list than its plan's", i)
            elif not r["plan_id"] and (line is None or line.plan is None):
                p.because("short payments of plans too small to name: on no row of the page")
            elif line is None:
                p.because("reviews of several claims: the plan with most of their lines is taken as the map gives it")
            elif line.plan not in (None, r["plan_id"]):
                fault("an item on another plan than its line's", i)
        for i, f in found.items():
            if i in listed or f["stale"] or f["work_state"] not in ("work_now", "waiting"):
                continue
            base, _mark, apart = (f["payer_group"] or "").partition("#plan:")
            if f["signal"] in CONTRACT_ITEMS and base not in bases:
                p.because("contract questions of a payer with no price list on the map: they stay on the worklist")
            elif f["signal"] in CONTRACT_ITEMS and apart:
                p.unsure("a contract question of a price list read apart, by a label the map does not keep: whether that list is on the map")
            else:
                fault("an open item of the worklist that is on no plan", i)
        p.same("Items of the map, and the open ones of the worklist that belong there", len(listed | found.keys()), wrong)

    # ---------------------------------------------------------------------------------------------------- point 8: time and memory
    def the_step(self) -> None:
        p = self.point("8. The step's seconds and memory, from the run's manifest")
        manifests = rows(self.conn, "SELECT started_at, finished_at, seconds, peak_mb, summary FROM run_log ORDER BY started_at DESC") \
            if "run_log" in self.store.tables else []
        cut = False
        for r in manifests:
            try:
                steps = json.loads(r["summary"] or "{}").get("steps")
            except ValueError:
                steps = None
            built = str(self.map.info.get("built_at") or "")[:19]
            cut = cut or steps is None and str(r["started_at"])[:19] <= built <= str(r["finished_at"])[:19]
            step = next((s for s in steps or [] if s.get("step") == "insurer_map"), None)
            if step is None:
                continue
            seconds = (step.get("ms") or 0) / 1000
            p.say(f"The run of {shown('time', r['started_at'])}: {seconds:,.1f} of its {r['seconds'] or 0:,.0f} seconds; the process stood at "
                  f"{step.get('peak_mb') or 0:,} MB at most, {step.get('peak_rise_mb') or 0:,} MB of it added by this step (the run's own peak: "
                  f"{r['peak_mb'] or 0:,} MB).")
            if not step.get("ok"):
                p.fault("the step did not finish: the tables are an older run's")
            if seconds > 30:
                p.say("Over 30 seconds: keep 12 months of lines behind the rows first, then make it one pass a year of service (4.5).")
            return
        if cut:
            p.unsure("the run's manifest was cut short in the store: its steps are in the log file of that run")
        else:
            p.fault("no run on file has the map's step in its manifest: its seconds and memory are not known")


# ------------------------------------------------------------------------------------------------- points 6 and 7: two stores
class Side:
    """One of two stores. What is its own run's says nothing of a difference: the run's id, and the times inside it."""

    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn
        self.tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        run = conn.execute("""SELECT run_id, started_at, finished_at FROM detection_runs WHERE finished_at IS NOT NULL
                              ORDER BY finished_at DESC, run_id DESC LIMIT 1""").fetchone() if "detection_runs" in self.tables else None
        self.run, self.start, self.end = (str(v or "") for v in run or ("", "", ""))

    def plain(self, value: Any) -> Any:
        if not isinstance(value, str) or not self.run:
            return value
        if re.match(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d", value) and self.start[:19] <= value[:19] <= self.end[:19]:
            return "(in the run)"
        return value.replace(self.run, "(the run)")

    def table(self, name: str) -> list[dict]:
        """A table's rows. The map numbers its rows and offices anew each time, so a number is read as what it stands for."""
        got = rows(self.conn, f"SELECT * FROM {name}")
        if name in ("imap_cells", "imap_lines", "imap_offices", "imap_moves"):
            cells = {r[0]: r[1:] for r in self.conn.execute("SELECT cell_id, plan_id, code, part, place, clinician FROM imap_cells")}
            offices = dict(self.conn.execute("SELECT office_id, name FROM imap_offices"))
            for r in got:
                if name == "imap_cells":
                    del r["cell_id"]
                elif name == "imap_offices":
                    del r["office_id"]
                elif name == "imap_moves":
                    r["cell_id"] = cells.get(r["cell_id"])
                else:
                    r["cell_id"], r["office_id"] = cells.get(r["cell_id"]), offices.get(r["office_id"])
        return [{k: self.plain(v) for k, v in r.items()} for r in got]

    def key_of(self, name: str) -> list[str]:
        if name == "imap_cells":
            return ["plan_id", "code", "part", "place", "clinician"]
        return [r[1] for r in sorted(self.conn.execute(f"PRAGMA table_info({name})"), key=lambda r: r[5]) if r[5]] if name != "imap_offices" else ["name"]


def same_tables(p: Point, a: Side, b: Side, names: Iterable[str]) -> None:
    for name in names:
        if (name in a.tables) != (name in b.tables):
            p.fault("a table that only one of the two stores has", name)
        if name not in a.tables or name not in b.tables:
            continue
        ours, theirs, key = a.table(name), b.table(name), a.key_of(name)
        fixed = lambda r: tuple(sorted((k, repr(v)) for k, v in r.items()))         # noqa: E731
        left, right = Counter(map(fixed, ours)), Counter(map(fixed, theirs))
        only_a, only_b = left - right, right - left
        p.same(f"{name}, row for row", max(len(ours), len(theirs)), max(sum(only_a.values()), sum(only_b.values())))
        if not only_a and not only_b:
            continue
        # a row with the same key on both sides: which of its columns differ. The columns' names are the program's own
        by_key = [{tuple(dict(r)[k] for k in key): dict(r) for r in only} if key else {} for only in (only_a, only_b)]
        fields: Counter = Counter()
        for k in by_key[0].keys() & by_key[1].keys():
            fields.update(f for f in by_key[0][k].keys() | by_key[1][k].keys() if by_key[0][k].get(f) != by_key[1][k].get(f))
        for field, n in fields.items():
            p.fault(f"rows of {name} that differ in {field}", n=n)
        for words, mine, other, only in (("first", by_key[0], by_key[1], only_a), ("second", by_key[1], by_key[0], only_b)):
            alone = len(mine.keys() - other.keys()) if key else sum(only.values())
            if alone:
                p.fault(f"rows of {name} that only the {words} store has", n=alone)


def two_stores(conn: sqlite3.Connection, other: sqlite3.Connection) -> list[Point]:
    a, b = Side(conn), Side(other)
    six = Point("6. Detection's tables in the two stores")
    seven = Point("7. The map in the two stores")
    count = "SELECT COUNT(*), COALESCE(SUM(paid_cents), 0), COALESCE(MAX(payment_date), '') FROM lines"
    if conn.execute(count).fetchone() != other.execute(count).fetchone():
        six.fault("the two stores do not hold the same remittances, so nothing else here can be the same")
    same_tables(six, a, b, DETECTIONS)
    with_map = [s for s in (a, b) if "imap_plans" in s.tables and meta(s.conn, "imap:info")]
    if len(with_map) < 2:
        seven.say("Only one of the two stores has a map: that is point 6's question, and point 7 needs the map built twice.")
        return [six, seven]
    if Check._key(conn) != Check._key(other):
        seven.fault("the two maps were keyed apart, so they are not two builds of one store: their ids cannot be compared")
        return [six, seven]
    same_tables(seven, a, b, MAPS)
    infos = [{k: s.plain(v) for k, v in meta(s.conn, "imap:info").items() if k not in ("built_at", "seconds", "run_id")} for s in (a, b)]
    for field in sorted(infos[0].keys() | infos[1].keys()):
        if infos[0].get(field) != infos[1].get(field):
            seven.fault(f"the builds' own records differ in {field if re.fullmatch('[a-z_]{1,30}', field) else 'a field'}")
    return [six, seven]


# ------------------------------------------------------------------------------------------------------------------- the run
def check(args: argparse.Namespace) -> bool:
    conn = open_store(args.store)
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    if not set(MAPS) <= tables or not meta(conn, "imap:info"):
        print("This store has no insurer map. Run an analysis on the copy first, and take care that the build did not stop.")
        return False
    c = Check(conn)
    c.the_run()
    c.the_money()
    c.the_prices(args.prices, args.seed)
    c.medicare()
    c.the_gain()
    c.the_other_table()
    points = c.points
    if args.against:
        points += two_stores(conn, open_store(args.against))
    c.the_step()
    c.the_plans()
    c.the_items()
    for p in points:
        p.show()
    faults = sum(n for p in points for (n, _cents), _places in p.faults.values())
    if faults:
        print(f"\nThe map is not what the store says: {faults:,} differences have no reason. Find each one's before anyone reads a price from it.")
    else:
        print("\nEvery difference above has its reason. The map is what the store says.")
    return not faults


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Works the insurer map out again from a copy of the store, and says where the two differ.")
    parser.add_argument("store", help="a copy of the server's store, with the map in it")
    parser.add_argument("--prices", type=int, default=60, help="how many random prices to check and to list (60)")
    parser.add_argument("--seed", type=int, default=1, help="which random prices: the same number picks the same ones (1)")
    parser.add_argument("--against", metavar="OTHER", help="a second copy, to compare detection's tables and the map's row for row")
    args = parser.parse_args(argv)
    try:
        return 0 if check(args) else 1
    except Exception as exc:        # its text can hold a value of the store, so only its kind and its place are said
        at = [f.lineno for f in traceback.extract_tb(exc.__traceback__) if f.filename == __file__]
        print(f"\nThe check itself stopped ({type(exc).__name__}, line {at[-1] if at else 0}). Nothing is shown by it.")
        return 1


if __name__ == "__main__":
    sys.exit(main())
