"""The surgery center's own fees, from EMA's books: a part of the insurer map (insurer_map.BESIDE).

The remittances the app gets hold the surgeon's part of an operation at the center. The center's own bill goes to another payee, so its
remittances never come here. EMA's Production report has those bills and what was posted on them (ema_lines where `facility` is 1, and
ema_line_payments), so every figure of this file is from EMA's books, and the page says so. Nothing here makes an item.

A price is read as the rest of the map reads one (detect.full_rate, at least FEW_LINES lines and PRICE_SHARE of them at one amount), with
three rules of its own, since a posting tells less than a remittance:
  - only money the first insurer paid, and that still stands, tells a price, and it tells it once: EMA repeats the allowed amount on every
    posting of a payment (standing, allowed_once). A second insurer's amount is its share of the first one's, never a price;
  - a patient's day and code is one service, however many bills it was sent on (_once);
  - the second and later procedures of an operation can be paid at half. A code done almost only beside a larger one could show that half
    as its price, so the price of such a code is read where it was the operation's largest procedure (_first, read_price).
Each price is held against the fee Medicare publishes for a surgery center at the practice's place, the one the ASC page shows (asc_fee).
"""
from __future__ import annotations

import json
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing

from . import ascfs, ascrates, codes, ema_checks, insurer_map as im, insurer_map_read as read
from .calculator import ASC_SITE, _negotiable
from .detect import MAX_UNITS, full_rate, in_band, is_surgical

NAME = "insurer_center"         # its place in insurer_map.BESIDE
# the center's lines: never a product, nor the patient's side of a visit (ema_reports' flags 1 and 16)
CENTERS = "COALESCE(l.facility, 0) = 1 AND (COALESCE(l.flags, 0) & 17) = 0"
AGES = (90, 365)                # days: what is open is told as up to 90 days old, up to a year, and older
PRODUCTION_DAYS = ema_checks.PRODUCTION_FRESH_DAYS      # a report older than this is called old, as every page does
CENT = 2                        # two amounts of one line this near are one: a charge split by units is rounded

# ------------------------------------------------------------------------------------------------- the words of the tables
# Every line of the center's bills has one use: the first that fits, in this order
USES = {
    "void": "The claim is void in EMA",
    "again": "Another bill of a service that is counted once",         # (_once: older or newer than the one that counts)
    "small": "The insurer has too few patients at the center to show",
    "nothing": "The first insurer paid nothing: denied, all of it the patient's share, or not answered yet",
    "back": "Paid, and taken back since",
    "unclear": "Paid, but EMA does not show clearly what was allowed",
    "counted": "Paid, and in the figures above",
}
NOT_OPEN = ("void", "again")    # what EMA shows open on these is no money anybody can owe: said apart
PRICE_FROM = {"own": "What most of its payments allowed", "differ": "No one price", "few": "Too few payments",
              # (whether it was cut nobody can tell: an insurer can pay each procedure of a day in full)
              "beside": "Paid only beside a larger procedure of the day, so its full price is not known.",
              "mostly": "Its usual amount was paid only beside other procedures of the day, so its full price is not known."}
NO_FEE = {"": "", "year": "Medicare's fees of that year are not on file", "packaged": "Medicare pays it inside the main procedure's fee",
          "unlisted": "Medicare publishes no fee for it at a surgery center"}
FOLDS = {"": "", "kind": "several small insurers of one kind", "all": "several small insurers"}
FOLD_NAMES = {"commercial": "Small commercial insurers", "medicare_advantage": "Small Medicare Advantage plans",
              "medicaid": "Small Medicaid plans", "medicare": "Small Medicare payers", "supplement": "Small Medicare supplement insurers"}
NO_INSURER = "No insurer named in EMA"
GOVERNMENT = ("medicare", "medicaid", "tricare", "va")          # kinds of payer whose price no practice negotiates
NO_CONTRACT = "Not known as an insurer you have a contract with"
SEVERAL_KINDS = "Several kinds of insurer together"             # some of them may have a price to negotiate, and some not
# EMA's own claim statuses (ema_reports.status_class), as this page says them. They say where a bill stands, never why
STATUSES = {
    "pending": "Waiting for the insurer", "denied": "Denied", "rejected": "Rejected before the insurer read it", "not_sent": "Not sent yet",
    "answered": "Answered, ready to be posted", "paid": "Marked paid, with a balance left", "settled": "Marked resolved, with a balance left",
    "gave_up": "Marked resolved, with no answer from the insurer", "none": "No status in EMA", "unknown": "Another status"}
NOT_MADE = "The newest analysis could not make the surgery center's figures ({type}). The rest of the insurer map is whole."
NO_REPORT = "EMA's Production report has not been read yet. The surgery center's bills are in it."
NO_CENTER = "EMA's Production report holds no surgery center's bill."

TABLES = ("imap_center", "imap_center_payers", "imap_center_open", "imap_center_uses")
DDL = (
    """CREATE TABLE IF NOT EXISTS imap_center (           -- one row a year of service, insurer and code: what the center was allowed for it
        year TEXT, payer_id TEXT, code TEXT, lines INTEGER, units INTEGER, operations INTEGER, charge_cents INTEGER, allowed_cents INTEGER,
        -- for one unit, as the operation's largest procedure; NULL with no one price. price_lines and price_share: the lines it was read
        -- on and how many of them agree; amounts: JSON, the shape Amounts, where price_from is 'differ'
        price_cents INTEGER, price_from TEXT, price_lines INTEGER, price_share REAL, amounts TEXT,
        -- Medicare's surgery center fee of the year and of the next one; no_fee: a key of NO_FEE
        fee_cents INTEGER, no_fee TEXT, next_cents INTEGER,
        -- what the price is held to: the fee, or the center's own charge where that is lower (at_charge 1), since the lower of the two is
        -- paid. gain_cents: what the year's services would have been allowed at it, less what they were. NULL where nothing is compared
        against_cents INTEGER, at_charge INTEGER, gain_cents INTEGER,
        few_patients INTEGER,       -- 1: fewer than MIN_PATIENTS behind the row
        PRIMARY KEY (year, payer_id, code)) WITHOUT ROWID""",
    """CREATE TABLE IF NOT EXISTS imap_center_payers (    -- one row a year and insurer, or several small ones together
        year TEXT, payer_id TEXT, name TEXT, kind TEXT,     -- kind: codes.normalize_payer's; NULL where a fold holds several kinds of insurer
        negotiable TEXT, fold TEXT, folded INTEGER,         -- fold: a key of FOLDS, and how many insurers it holds
        patients INTEGER,           -- with a bill of the center's that year
        operations INTEGER,         -- a patient's day at the center, with an amount allowed
        compared_operations INTEGER,        -- of those, the ones with a code that is compared with Medicare's fee
        PRIMARY KEY (year, payer_id)) WITHOUT ROWID""",
    """CREATE TABLE IF NOT EXISTS imap_center_open (      -- what EMA shows open, one row a year of service, insurer and EMA's status
        year TEXT, payer_id TEXT, status TEXT,      -- payer_id '': insurers too small to show, with no status
        lines INTEGER, cents INTEGER,
        new_cents INTEGER, year_cents INTEGER, old_cents INTEGER,       -- of cents, by AGES, from the service to the report's own day
        few_patients INTEGER, PRIMARY KEY (year, payer_id, status)) WITHOUT ROWID""",
    """CREATE TABLE IF NOT EXISTS imap_center_uses (      -- one row a year of service and use: every line of the center's bills, once
        year TEXT, use TEXT, lines INTEGER, paid_cents INTEGER,     -- paid by every insurer
        open_lines INTEGER, open_cents INTEGER, credit_lines INTEGER, credit_cents INTEGER,     -- a balance above 0, and one below it
        patient_cents INTEGER,      -- of open_cents, at most this much may be paid by the patient already (_patient_paid)
        PRIMARY KEY (year, use)) WITHOUT ROWID""",
)


# ---------------------------------------------------------------------------------------------------------------- Medicare's fee
def asc_fee(year: str, code: str) -> tuple[int | None, str]:
    """Medicare's fee for one unit of a code at a surgery center at the practice's place in a year, or None and why there is none (a key
    of NO_FEE). It is the ASC page's own: that page prices the codes of ascfs with asc_amount, and looks any other up in CMS's full tables
    (ascrates). The two differ by a cent on a few codes, so the same one goes first here."""
    place, listed = ASC_SITE["office"], ascfs.ASC.get(year, {})
    if code in listed:
        fee = ascfs.asc_amount(year, place, code)
        return fee, "" if fee else "packaged" if listed[code][0] == "N1" else "unlisted"
    if year not in ascrates.tables().years:
        return None, "year"
    row = (ascrates.tables().rates.get(code) or {}).get(year)
    got = ascrates.amounts(row["rate"], row["copay"], ascrates.office_wage_index(place, year), ascrates.wage_adjusted(row["pi"])) if row else None
    return (got["total"], "") if got and got["total"] else (None, "packaged" if row and row["pi"] == "N1" else "unlisted")


def fee_years() -> list[str]:
    return sorted(ascrates.tables().years)


def halved(code: str) -> bool:
    """Whether this code can be paid at half as the second or a later procedure of an operation: detection's own rule for a surgical code, and
    every code Medicare's surgery center list marks so."""
    row = ascrates.tables().rates.get(code) or {}
    return is_surgical(code) or any((row.get(y) or {}).get("mpd") == "Y" for y in fee_years())


# ------------------------------------------------------------------------------------------------------- what EMA's postings say
def standing(payments: list[tuple]) -> tuple[list[tuple], bool]:
    """The first insurer's payments that still stand, of (posted, paid, allowed, postings), and whether some money was taken back that
    is no one payment, nor all of them: what was allowed for the rest is then not known."""
    kept: list[tuple] = []
    odd = False
    for row in sorted(payments, key=lambda r: (r[0] or "", -r[1])):
        if row[1] > 0:
            kept.append(row)
        elif row[1] < 0:
            same = [i for i, k in enumerate(kept) if k[1] == -row[1]]
            if same:
                kept.pop(same[-1])
            elif kept and sum(k[1] for k in kept) == -row[1]:
                kept = []
            else:
                odd = True
    return kept, odd


def allowed_once(rows: list[tuple], units: int, charge: int, contractual: int) -> int | None:
    """What the first insurer allowed for a line, from its payments that stand; None where EMA does not show it. A payment is posted in one
    row or in several (paid, written off, the patient's share), each with the allowed amount, and its row here adds them up; a line of
    several units can instead have one posting for each. The charge less what was written off under the contract tells which it is. Where
    that says neither, the rule for EMA's lines stands (ema_checks.FIRST_ALLOWED_SQL), but only on payments of one posting each."""
    every = sum(r[2] for r in rows)
    once = [im.rounded(r[2], max(1, r[3])) for r in rows]
    found = None
    if len(rows) == 1 and rows[0][3] <= 1:
        found = every
    elif near := [x for x in (max(once), sum(once), every) if abs(x - (charge - contractual)) <= CENT]:
        found = near[0]
    elif all(r[3] <= 1 for r in rows):
        found = every if units == len(rows) and every <= charge else max(once)          # (100 units in two payments are not a payment each)
    return found if found and 0 < found <= charge else None


def units_of(code: str, units: float | None) -> int:
    """The units of a line, whole, by the map's own rule (insurer_map._Build._units): a drug's or a skin substitute's are doses, so any count is
    one. Of anything else, a count no service has is a number typed into the wrong box, and counts once."""
    n = units or 1
    if codes.DRUG_RE.match(code) or codes.SKIN_SUBSTITUTE_RE.match(code):
        return max(round(n), 1)
    return int(n) if 1 <= n <= MAX_UNITS and n == int(n) else 1


class _Line:
    """One line of the center's bills. `use` is '' until it has one (USES)."""
    __slots__ = ("link", "day", "year", "code", "who", "payer", "units", "charge", "paid", "contractual", "balance", "status", "posted",
                 "purse", "patient_paid", "payments", "use", "allowed", "per", "first", "beside")

    def __init__(self, link, svc, cpt, person, name_key, group, kind, units, charge, paid, contractual, balance, status, posted):
        self.link, self.day = link, svc         # (always a day of the calendar: the report's reader leaves out, and counts, a row without one)
        self.year, self.code = svc[:4], im.code_alone(cpt)
        # a person's number and a name's key are two kinds of number: tagged, so that one never meets the other
        self.who = ("person", person) if person is not None else ("name", name_key) if name_key is not None else None
        self.payer = (group or "Unknown", kind or "other")
        self.units = units_of(self.code, units)
        self.charge, self.paid, self.contractual, self.balance = charge or 0, paid or 0, contractual or 0, balance or 0
        self.status, self.posted = status if status in STATUSES or status == "void" else "unknown", posted or ""
        self.purse, self.patient_paid, self.payments, self.use, self.allowed, self.per = None, 0, [], "", None, None
        self.first = self.beside = False        # (_first)

    @property
    def operation(self) -> tuple:
        """A patient's day at the center (with nobody named, a bill)."""
        return (self.who or ("bill", self.link), self.day)

    def answered(self) -> str:
        """Its use by what the first insurer paid, with the amount allowed where that is known."""
        kept, odd = standing(self.payments)
        if not kept:
            return "back" if odd or any(p[1] for p in self.payments) else "nothing"
        self.allowed = None if odd else allowed_once(kept, self.units, self.charge, self.contractual)
        if self.allowed is None:
            return "unclear"
        self.per = im.rounded(self.allowed, self.units)
        return "counted"


def _lines(conn) -> list[_Line]:
    """The center's lines, with the first insurer's payments and what the patients paid that EMA's report ties to no one bill."""
    rows = {(r[0], r[1], r[2]): _Line(*r) for r in conn.execute(f"""SELECT l.link, l.svc, l.cpt, l.person, l.name_key, l.payer_group, l.payer_kind,
        l.units, l.charges, l.ins_paid, l.contractual, l.balance, l.status_class, l.last_posted FROM ema_lines l WHERE {CENTERS}""")}
    for link, svc, cpt, posted, paid, allowed, postings in conn.execute(f"""SELECT p.link, p.svc, p.cpt, p.posted, p.ins_paid, p.allowed, p.rows
            FROM ema_line_payments p JOIN ema_lines l ON l.link = p.link AND l.svc = p.svc AND l.cpt = p.cpt
            WHERE {CENTERS} AND p.role = 'primary'"""):
        rows[link, svc, cpt].payments.append((posted, paid or 0, allowed or 0, postings or 1))
    # The surgeon's bill has the same patient, day and code, so EMA's report does not say which of the two bills a patient's payment was
    # for (ema_ledger: pat_join 'several'), and the balance still holds it. Two bills of the center's share the one sum (_patient_paid)
    purses: dict[tuple, list[int]] = {}
    for link, svc, cpt, person, cents in conn.execute(f"""SELECT l.link, l.svc, l.cpt, l.person, COALESCE(s.pat_paid, 0) + COALESCE(s.pat_adj, 0)
            FROM ema_lines l JOIN ema_patient_side s ON s.person = l.person AND s.svc = l.svc AND s.cpt = l.cpt
            WHERE {CENTERS} AND l.pat_join = 'several'"""):
        rows[link, svc, cpt].purse = purses.setdefault((person, svc, cpt), [max(0, cents)])
    return list(rows.values())


def _patient_paid(lines: list[_Line]) -> None:
    """Gives each line what of its open balance its patient may have paid already: a payment is spent once on all the bills of the day, and first
    on those whose balance is counted as open."""
    for l in sorted((l for l in lines if l.purse and l.balance > 0), key=lambda l: (l.use in NOT_OPEN, l.link)):
        l.patient_paid = min(l.balance, l.purse[0])
        l.purse[0] -= l.patient_paid


def _once(lines: list[_Line]) -> None:
    """Gives every line its use, but for the small insurers' (_payers): a service on several bills counts on those the first insurer's money
    stands on, or with none of those on the newest bill that has a charge."""
    bills = defaultdict(list)
    for l in lines:
        l.use = "void" if l.status == "void" else l.answered()
        if l.use != "void" and l.who:
            bills[l.who, l.day, l.code].append(l)
    for copies in bills.values():
        if len(copies) > 1:
            paid = [l for l in copies if l.use in ("counted", "unclear")] \
                or [max(copies, key=lambda l: (l.charge > 0, l.posted, l.link))]
            for l in copies:
                if l not in paid:
                    l.use = "again"


def _first(lines: list[_Line]) -> None:
    """Marks the lines that were the largest procedure of their operation, the one paid in full (`first`), and those that had a larger one
    beside them (`beside`): of the codes that can be halved, by the amount for a first unit. (A line of several units has the others at half:
    three units are twice the first one's amount.) Where one of them has no amount, denied or not paid yet, nothing says that the largest of
    the rest was paid in full."""
    of = defaultdict(list)
    for l in lines:
        if halved(l.code):
            of[l.operation].append(l)
    for ls in of.values():
        paid = [l for l in ls if l.use == "counted"]
        most = max((2 * l.allowed / (l.units + 1) for l in paid), default=0)
        for l in paid:
            l.beside = 2 * l.allowed / (l.units + 1) < most - CENT
            l.first = not l.beside and len(paid) == len(ls)


# ----------------------------------------------------------------------------------------------------------------------- a price
def read_price(code: str, lines: list[_Line]) -> dict:
    """An insurer's price for one unit of a code in a year: {'price', 'from', 'lines', 'share', 'amounts'}. A code that can be halved is read
    on its lines of one unit that were their operation's largest procedure. With too few of those, on all its lines of one unit, but only
    where the amount found was paid at least once to a largest procedure: else it may be a part of a price nobody saw."""
    halves = halved(code)
    one = [l for l in lines if l.units == 1] if halves else lines
    first = [l for l in one if l.first] if halves else one
    sample = first if len(first) >= im.FEW_LINES else one
    if len(sample) < im.FEW_LINES:
        return {"price": None, "from": "few", "lines": len(sample), "share": None, "amounts": None}
    rate = full_rate(Counter(l.per for l in sample), halves=halves)
    out = {"price": None, "from": "few", "lines": rate["n"], "share": None, "amounts": None}
    if sample is not first and not any(l.per == rate["mode"] for l in first):
        return out | {"from": "beside" if all(l.beside for l in lines) else "mostly"}
    if rate["n"] < im.FEW_LINES:
        return out
    out["share"] = round(rate["share"], 4)
    if rate["share"] < im.PRICE_SHARE:
        return out | {"from": "differ", "amounts": _amounts(sample)}
    return out | {"from": "own", "price": rate["mode"]}


def _amounts(lines: list[_Line]) -> dict:
    """What was seen where there is no one price (the shape Amounts)."""
    by, per = defaultdict(list), sorted(l.per for l in lines)
    for l in lines:
        by[l.per].append(l.day[:7])
    rows = sorted(({"per_cents": p, "lines": len(m), "from": min(m), "to": max(m)} for p, m in by.items()), key=lambda r: (-r["lines"], -r["per_cents"]))
    return {"n": len(rows), "middle_from_cents": per[len(per) // 4], "middle_to_cents": per[-1 - len(per) // 4], "rows": rows[:im.AMOUNTS_MAX]}


def _people(lines: list[_Line]) -> int:
    return len({l.who for l in lines})          # (lines with nobody named may be one person's: they count as one)


def _code_row(year: str, payer_id: str, code: str, lines: list[_Line]) -> dict:
    """A row of imap_center."""
    allowed, units, charge = (sum(getattr(l, k) for l in lines) for k in ("allowed", "units", "charge"))
    got, (fee, no_fee) = read_price(code, lines), asc_fee(year, code)
    price, against, at_charge, gain = got["price"], None, 0, None
    if price and fee and in_band(price / fee, im.MEDICARE_BAND):
        own = max(price, im.rounded(charge, units))         # (nobody is paid above their own charge, whatever its average says)
        against, at_charge = min(fee, own), int(own < fee)
        gain = im.rounded(allowed * (against - price), price)       # by what was allowed, so a procedure paid at half gains half
    return {"year": year, "payer_id": payer_id, "code": code, "lines": len(lines), "units": units, "operations": len({l.operation for l in lines}),
            "charge_cents": charge, "allowed_cents": allowed, "price_cents": price, "price_from": got["from"], "price_lines": got["lines"],
            "price_share": got["share"], "amounts": json.dumps(got["amounts"]) if got["amounts"] else None, "fee_cents": fee, "no_fee": no_fee,
            "next_cents": asc_fee(str(int(year) + 1), code)[0], "against_cents": against, "at_charge": at_charge, "gain_cents": gain,
            "few_patients": int(_people(lines) < im.MIN_PATIENTS)}


# ------------------------------------------------------------------------------------------------------------------- the insurers
def _payers(key: bytes, year: str, lines: list[_Line]) -> list[tuple[dict, list[_Line]]]:
    """A year's insurers with their lines. One with fewer than MIN_PATIENTS at the center is added up with the others of its kind, and those
    kinds that are still too small with each other: none of them is named. What is left has no row, and its lines the use 'small'."""
    of = defaultdict(list)
    for l in lines:
        of[l.payer].append(l)
    out, small = [], defaultdict(list)
    for (group, kind), ls in sorted(of.items()):
        if _people(ls) >= im.MIN_PATIENTS:
            out.append(({"payer_id": im.keyed_id(key, "center", group, kind), "name": NO_INSURER if group == "Unknown" else group, "kind": kind,
                         "negotiable": _negotiable(group, kind), "fold": "", "folded": 0}, ls))
        else:
            small[kind].append((group, ls))
    folds, rest = [], []
    for kind, members in small.items():
        if _people([l for _, ls in members for l in ls]) >= im.MIN_PATIENTS:
            folds.append(("kind", kind, [(g, kind, ls) for g, ls in members]))
        else:
            rest += [(g, kind, ls) for g, ls in members]
    if rest and _people([l for _, _, ls in rest for l in ls]) >= im.MIN_PATIENTS:
        folds.append(("all", None, rest))
        rest = []
    for fold, kind, members in folds:
        may = {_negotiable(g, k) for g, k, _ in members}
        # (a state's own Medicaid program and a plan's Medicaid are of one kind, and only the plan's price can be negotiated)
        out.append(({"payer_id": im.keyed_id(key, "center fold", fold, kind), "kind": kind if len(may) == 1 else None, "fold": fold, "folded": len(members),
                     "name": "Small insurers" if fold == "all" else FOLD_NAMES.get(kind, "Small insurers of other kinds"),
                     "negotiable": may.pop() if len(may) == 1 else "no"}, [l for _, _, ls in members for l in ls]))
    for _, _, ls in rest:
        for l in ls:
            l.use = "small"
    return [({"year": year, **row, "patients": _people(ls)}, ls) for row, ls in out]


def _age(day: str, as_of: str) -> int:
    """0, 1 or 2: which of the AGES a service falls in on the report's own day."""
    days = ema_checks._days(day, as_of) or 0
    return sum(days > limit for limit in AGES)


def _open_rows(year: str, payer_id: str, lines: list[_Line], as_of: str) -> list[dict]:
    """The rows of imap_center_open of one insurer ('': those too small to show, whose statuses are not told)."""
    of = defaultdict(list)
    for l in lines:
        if l.balance > 0:
            of[l.status if payer_id else ""].append(l)
    out = []
    for status, ls in of.items():
        ages = [0, 0, 0]
        for l in ls:
            ages[_age(l.day, as_of)] += l.balance
        out.append({"year": year, "payer_id": payer_id, "status": status, "lines": len(ls), "cents": sum(ages), "new_cents": ages[0],
                    "year_cents": ages[1], "old_cents": ages[2], "few_patients": int(_people(ls) < im.MIN_PATIENTS)})
    return out


def work(build) -> dict[str, list[tuple]]:
    """{table: its rows} of one build (insurer_map._Build)."""
    conn = build.conn
    if not read._has(conn, "ema_lines"):        # (a store no report of EMA's was ever read into)
        return {}
    lines = _lines(conn)
    _once(lines)
    _patient_paid(lines)
    as_of = ema_checks.freshness(conn, build.det.today)["production_as_of"] or build.det.today
    years, tables = defaultdict(list), {t: [] for t in TABLES}
    for l in lines:
        years[l.year].append(l)
    for year, of in sorted(years.items()):
        here = [l for l in of if l.use not in NOT_OPEN]
        for row, ls in _payers(build.key, year, here):
            counted = [l for l in ls if l.use == "counted"]
            _first(ls)
            by_code = defaultdict(list)
            for l in counted:
                by_code[l.code].append(l)
            rows = [_code_row(year, row["payer_id"], code, some) for code, some in sorted(by_code.items())]
            compared = {r["code"] for r in rows if r["gain_cents"] is not None and im.group_of(r["code"]) not in im.APART}
            row["operations"] = len({l.operation for l in counted})
            row["compared_operations"] = len({l.operation for l in counted if l.code in compared})
            tables["imap_center_payers"].append(row)
            tables["imap_center"] += rows
            tables["imap_center_open"] += _open_rows(year, row["payer_id"], ls, as_of)
        tables["imap_center_open"] += _open_rows(year, "", [l for l in here if l.use == "small"], as_of)
        for use in USES:
            if some := [l for l in of if l.use == use]:
                due, credit = [l for l in some if l.balance > 0], [l for l in some if l.balance < 0]
                tables["imap_center_uses"].append({
                    "year": year, "use": use, "lines": len(some), "paid_cents": sum(l.paid for l in some), "open_lines": len(due),
                    "open_cents": sum(l.balance for l in due), "credit_lines": len(credit), "credit_cents": sum(l.balance for l in credit),
                    "patient_cents": sum(l.patient_paid for l in due)})
    # every line has one use, and every open dollar is an insurer's or among those too small to show
    uses, open_rows = tables["imap_center_uses"], tables["imap_center_open"]
    if sum(u["lines"] for u in uses) != len(lines) or sum(u["open_cents"] for u in uses if u["use"] not in NOT_OPEN) != sum(r["cents"] for r in open_rows):
        raise im.WrongTotal("the surgery center's lines do not add up")
    with closing(sqlite3.connect(":memory:")) as c:         # (the order of the columns is the tables' own, written down once: DDL)
        for statement in DDL:
            c.execute(statement)
        columns = {t: [r[1] for r in c.execute(f"PRAGMA table_info({t})")] for t in TABLES}
    return {t: [tuple(r[c] for c in columns[t]) for r in rows] for t, rows in tables.items()}


# --------------------------------------------------------------------------------------------------------------------- the answer
def _figures(rows: list[dict], negotiable: str, kind: str | None) -> dict:
    """An insurer's year from its code rows, by the map's own rule: the percent is what the services compared were allowed, of what they
    would be at the price they are held to, so that the percent and the dollars can never disagree. Null under HALF of its services
    compared; the dollars only where the price is the practice's to negotiate. Drugs, skin substitutes and radiation are not in it."""
    services = [r for r in rows if im.group_of(r["code"]) not in im.APART]
    held = [r for r in services if r["gain_cents"] is not None]
    allowed, compared = sum(r["allowed_cents"] for r in services), sum(r["allowed_cents"] for r in held)
    out = {"allowed_cents": sum(r["allowed_cents"] for r in rows), "compared_share": read._share(compared, allowed),
           **dict.fromkeys(("pct", "below_cents", "above_cents", "next_change", "note"))}
    if not compared or compared < im.HALF * allowed:
        thin = sum(r["allowed_cents"] for r in services if r["price_from"] in ("few", "beside", "mostly"))
        out["note"] = NO_FEE["year"] if any(r["no_fee"] == "year" for r in services) \
            else im.NOTES["few" if thin >= im.HALF * (allowed - compared) else "half"]
        return out
    gains = [r["gain_cents"] for r in held]
    out["pct"] = read._share(compared, compared + sum(gains))
    if negotiable == "yes":
        out |= {"below_cents": sum(g for g in gains if g > 0), "above_cents": sum(g for g in gains if g < 0)}
    else:
        out["note"] = (SEVERAL_KINDS if kind is None else im.NOTES["rarely"] if negotiable == "rarely" else im.NOTES["government"] if kind in GOVERNMENT
                       else NO_CONTRACT)
    # what Medicare's fee does next year, by these services: each at this year's fee, and at the next one's
    if both := [r for r in held if r["next_cents"]]:
        now, then = (sum(im.rounded(r["allowed_cents"] * r[k], r["price_cents"]) for r in both) for k in ("fee_cents", "next_cents"))
        out["next_change"] = round(then / now - 1, 4)
    return out


def _code(r: dict, negotiable: str) -> dict:
    held, gain = r["against_cents"], r["gain_cents"]
    note = im.NOTES["charge"] if r["at_charge"] else im.NOTES["band"] if r["price_cents"] and r["fee_cents"] and held is None else None
    return {**{k: r[k] for k in ("code", "lines", "units", "operations", "allowed_cents", "price_cents", "price_from", "price_lines", "price_share",
                                 "fee_cents", "next_cents", "against_cents")},
            "family": read._family(r["code"]), "apart": im.group_of(r["code"]) in im.APART, "amounts": json.loads(r["amounts"]) if r["amounts"] else None,
            "no_fee": NO_FEE[r["no_fee"]] or None, "next_change": read._change(r["next_cents"], r["fee_cents"]), "at_charge": bool(r["at_charge"]),
            "pct": read._share(r["price_cents"], held) if held else None, "gain_cents": gain if negotiable == "yes" else None,
            "few_patients": bool(r["few_patients"]), "note": note}


def _lead(insurers: list[dict]) -> dict | None:
    """Of the insurers named here whose price the practice can negotiate, the one furthest under Medicare's fee and the one furthest over, each over
    all of its codes that are compared: the percent is of all of them, so the dollars beside it have to be."""
    those = sorted((i for i in insurers if not i["fold"] and i["negotiable"] == "yes" and i["pct"] is not None), key=lambda i: (i["pct"], i["name"]))
    if not those:
        return None

    def said(i: dict) -> dict:
        return {f: i[f] for f in SHAPES["CenterSide"]}
    lowest, highest = those[0], max(those, key=lambda i: i["pct"])
    return {"compared": len(those), "under": said(lowest) if round(lowest["pct"], 2) < 1 else None,         # (99.7% reads as 100%: neither under nor over)
            "over": said(highest) if round(highest["pct"], 2) > 1 else None}


AGE_FIELDS = ("cents", "lines", "new_cents", "year_cents", "old_cents")


def _open(conn, year: str, names: dict[str, str]) -> dict:
    """What EMA shows open: of every year, and by insurer of the year shown."""
    rows = read._rows(conn, "SELECT * FROM imap_center_open ORDER BY year DESC, cents DESC, payer_id, status")
    uses = read._rows(conn, "SELECT * FROM imap_center_uses")
    left, due = ([u for u in uses if (u["use"] in NOT_OPEN) is out] for out in (True, False))

    def total(some: list[dict]) -> dict:
        return {f: sum(r[f] for r in some) for f in AGE_FIELDS}
    insurers = []
    for payer in dict.fromkeys(r["payer_id"] for r in rows if r["year"] == year):
        of = [r for r in rows if r["year"] == year and r["payer_id"] == payer]
        insurers.append({"payer_id": payer or None, "name": names.get(payer, "Insurers too small to show"), **total(of), "few_patients": all(r["few_patients"] for r in of),
                         "statuses": [{"status": r["status"], "words": STATUSES[r["status"]], **{f: r[f] for f in AGE_FIELDS},
                                       "few_patients": bool(r["few_patients"])} for r in of] if payer else []})
    return {**total(rows), "years": [{"year": y, **total([r for r in rows if r["year"] == y])} for y in dict.fromkeys(r["year"] for r in rows)],
            "insurers": sorted(insurers, key=lambda i: (i["payer_id"] is None, -i["cents"], i["name"])), "patient_cents": sum(u["patient_cents"] for u in due),
            "credit_lines": sum(u["credit_lines"] for u in uses), "credit_cents": sum(u["credit_cents"] for u in uses),
            "left_lines": sum(u["open_lines"] for u in left), "left_cents": sum(u["open_cents"] for u in left)}


@read._answer
def center_answer(conn: sqlite3.Connection, year: str | None = None) -> dict:
    """/api/insurers/center (the shape CenterAnswer), of one year of service: the one asked for, else the newest whose prices can be compared
    with Medicare's fee, else the newest with a price, else the newest."""
    of = ema_checks.freshness(conn)
    failed = im.part_failed(im.info(conn), NAME)
    out = {**dict.fromkeys(SHAPES["CenterAnswer"].keys() - im.SHAPES["Answer"].keys()), "center": False, "failed": bool(failed), "as_of": of["production_as_of"],
           "days_old": of["production_days"], "old": not of["production_fresh"], "years": [], "fee_years": fee_years(), "insurers": [], "uses": [],
           "place": f"{ASC_SITE['label']}, {ASC_SITE['state']}"}
    years = [r["year"] for r in read._rows(conn, "SELECT DISTINCT year FROM imap_center_uses ORDER BY year DESC")]
    if failed or not years:
        return out | {"why": NOT_MADE.format(type=failed) if failed else NO_CENTER if of["production_as_of"] else NO_REPORT}
    if year is None:
        told = read._rows(conn, """SELECT MAX(CASE WHEN gain_cents IS NOT NULL THEN year END) AS compared, MAX(CASE WHEN price_cents IS NOT NULL
                                   THEN year END) AS priced FROM imap_center""")[0]
        year = told["compared"] or told["priced"] or years[0]
    elif year not in years:
        raise read.NoChoice
    codes_of = defaultdict(list)
    for r in read._rows(conn, "SELECT * FROM imap_center WHERE year = ? ORDER BY allowed_cents DESC, code", (year,)):
        codes_of[r["payer_id"]].append(r)
    insurers = []
    for p in read._rows(conn, "SELECT * FROM imap_center_payers WHERE year = ?", (year,)):
        rows = codes_of[p["payer_id"]]
        insurers.append({**{k: p[k] for k in ("payer_id", "name", "kind", "negotiable", "fold", "folded", "patients", "operations")},
                         **_figures(rows, p["negotiable"], p["kind"]), "codes": [_code(r, p["negotiable"]) for r in rows]})
        insurers[-1]["compared_operations"] = p["compared_operations"] if insurers[-1]["pct"] is not None else 0
    insurers.sort(key=lambda i: (bool(i["fold"]), -i["allowed_cents"], i["name"]))
    uses = {u["use"]: u for u in read._rows(conn, "SELECT * FROM imap_center_uses WHERE year = ?", (year,))}
    return out | {"center": True, "years": years, "year": year, "lead": _lead(insurers), "insurers": insurers,
                  "open": _open(conn, year, {i["payer_id"]: i["name"] for i in insurers}),
                  "uses": [{"use": k, "words": words, "lines": uses[k]["lines"], "paid_cents": uses[k]["paid_cents"]} for k, words in USES.items() if k in uses]}


# --------------------------------------------------------------------------------------------------- the answer's fields, as insurer_map.SHAPES
_SHAPES = """
CenterSide: an insurer of the lead
  payer_id            id
  name                text
  pct                 share
  compared_operations count
  below_cents         cents       as in CenterInsurer, and with it
  above_cents         cents       what the operations behind pct would have been allowed at Medicare's fee, less what they were: above 0 for `under`
CenterLead: null where no insurer named here, whose price the practice can negotiate, could be compared
  compared            count       how many could
  under               CenterSide? the one furthest under Medicare's fee; null where none is under it
  over                CenterSide? the one furthest over; null where none is over it
CenterCode: a code at an insurer, services of the year shown
  code                text        '' where EMA's line has none
  family              text        the kind of service
  apart               flag        a drug, a skin substitute or radiation: in what was allowed, never in the insurer's percent and dollars
  lines               count       lines the insurer paid, and whose allowed amount EMA shows
  units               count
  operations          count
  allowed_cents       cents
  price_cents         cents?      what it allows for one unit, as an operation's largest procedure; null with no one price
  price_from          center_price
  price_lines         count       the lines it was read on
  price_share         share?      of them at one amount; null under FEW_LINES, and where its usual amount was only paid beside other procedures
  amounts             Amounts?    what was seen where there is no one price
  fee_cents           cents?      Medicare's fee for one unit at a surgery center there, that year
  no_fee              text?       why there is none
  next_cents          cents?      the next year's; null where it is not published yet, or has none for the code
  next_change         share?      from this year's fee to the next one's
  against_cents       cents?      what the price is held to: the fee, or the center's own charge where that is lower; null where nothing is compared
  at_charge           flag        it is the charge
  pct                 share?      the price, of what it is held to
  gain_cents          cents?      what the year's services would have been allowed at it, less what they were; null where the practice cannot negotiate
  few_patients        flag        fewer than MIN_PATIENTS behind the row: for the screen only
  note                text?       one of insurer_map.NOTES
CenterInsurer: an insurer, or several small ones together
  payer_id            id
  name                text
  kind                text?       codes.normalize_payer's word for it; null where it holds several kinds of insurer
  negotiable          negotiable
  fold                center_fold '' for one insurer
  folded              count       how many a fold holds; 0 for one insurer
  patients            count       with a bill of the center's that year; MIN_PATIENTS or more
  operations          count       a patient's day at the center, with an amount allowed
  allowed_cents       cents
  compared_share      share?      of its services' money, what could be compared; null with none
  compared_operations count       the operations behind pct; 0 with no pct
  pct                 share?      what those services were allowed, of what they would be at Medicare's fee; null under HALF compared
  below_cents         cents?      more they would have brought at Medicare's fee where it pays less; null where the practice cannot negotiate, or with no pct
  above_cents         cents?      0 or less: the same where it pays more
  next_change         share?      what Medicare's fee does next year, on those services
  note                text?       why there is no percent, or no dollars
  codes               [CenterCode] the most allowed first
OpenMoney: money EMA shows open, by its age from the day of service to the day of the report (AGES)
  cents               cents
  lines               count
  new_cents           cents       up to 90 days
  year_cents          cents       up to a year
  old_cents           cents       older
OpenYear + OpenMoney
  year                year        of service
OpenStatus + OpenMoney
  status              center_status
  words               text        EMA's claim status in plain words
  few_patients        flag
OpenInsurer + OpenMoney
  payer_id            id?         null for the insurers too small to show
  name                text
  few_patients        flag        every one of its rows has it
  statuses            [OpenStatus] the most open first; none for the insurers too small to show
CenterOpen + OpenMoney: every year together. Not in it: void claims, and another bill of a service that is counted once
  years               [OpenYear]  the newest first
  insurers            [OpenInsurer] of the year shown
  patient_cents       cents       of `cents`, at most this much may be paid already: what patients paid for the same code and day, which EMA's
                                  report ties to neither the center's bill nor the surgeon's
  credit_lines        count       lines with a balance below zero, on any bill, and what it comes to: in no other figure
  credit_cents        cents
  left_lines          count       lines with a balance on a void claim or on another bill of a service that is counted once, and what it comes to:
                                  in no other figure
  left_cents          cents
CenterUse: every line of the center's bills of the year shown, once
  use                 center_use
  words               text
  lines               count
  paid_cents          cents       paid by every insurer
CenterAnswer + Answer: /api/insurers/center, from EMA's books alone
  center              flag        false: there is nothing to show, `why` says why, and the lists are empty
  why                 text?
  failed              flag        the newest analysis could not make this part, so nobody knows whether there is a center: `why` says it
  as_of               day?        the day EMA's newest Production report was made; null where none was read
  days_old            count?
  old                 flag        over PRODUCTION_DAYS days old, or none was read: what was billed or paid since is not in it
  years               [year]      with a line of the center's, the newest first
  year                year?       the one shown
  fee_years           [year]      with Medicare's surgery center fees on file
  place               text        whose fees they are
  lead                CenterLead?
  insurers            [CenterInsurer] the most allowed first, the small ones together last
  open                CenterOpen?
  uses                [CenterUse]
"""
SHAPES = {**im.SHAPES, **im.read_shapes(_SHAPES, im.SHAPES)}
CHOICES = {**im.CHOICES, "center_price": tuple(PRICE_FROM), "center_status": tuple(STATUSES), "center_use": tuple(USES), "center_fold": tuple(FOLDS)}
ANSWERS = {"/api/insurers/center": "CenterAnswer"}
