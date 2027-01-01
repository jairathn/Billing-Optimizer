"""The insurer map: what every insurer and plan pays the practice for each code, for the Insurers page, its meeting sheet
and Ask.

Detection already decides, line by line, which plan a line belongs to, whether its price counts and what the usual price is.
The map saves that and reads no price a second way, so the page and the worklist use one price (but for the few lines that say
none here: NO_PRICE_USES). One step after detection (refresh) reads the finished run in memory and replaces every imap_ table at
once; everything else only reads them. The tables are on the server's store only: the serverless site sends its readers to the
server's.

This file is what the parts of the feature agree on: the tables, the numbers more than one part needs, the ids an address may
hold, whether the map is there (info) or has to be made (stale), and every field of every answer (SHAPES), written down once.
Three parts have files of their own, which make their tables in the same build (BESIDE). What a person says of a plan is no part of
the map and outlives every build: a contract's fees (contracts.py) and a plan's own name (insurer_names.py).
"""
from __future__ import annotations

import hashlib
import hmac
import importlib
import json
import re
import secrets
import sqlite3
import time
from array import array
from collections import Counter, defaultdict
from contextlib import nullcontext
from datetime import datetime, timezone
from itertools import groupby
from typing import Callable, Iterable, Iterator, NamedTuple

from . import codes, insurer_key, mpfs, runlog, runtime
from .detect import (DETECT_VERSION, FULL_SHARE, MAX_UNITS, NP_TIER, RATE_COMPONENTS, RATE_SIGNALS, SAME_BAND, SECOND_ROLE, STATE_NAMES,
                     _rate_line_keys, bill_of, component_of, feed_date, full_rate, is_surgical, professional_service,
                     read_rate, real_day)

VERSION = "3"                   # bump when the tables or the way they are filled change: the next analysis makes them again
INFO_KEY, ERROR_KEY, KEY_KEY = "imap:info", "imap:error", "imap:key"        # rows of the meta table
STEP = "insurer_map"            # the build's name in the run's log
STEP_SECONDS = 60               # the build stops itself past this and keeps the last tables: it may never hold up a cycle...
STEP_LINES = 20_000             # ...so it looks at the clock every so many lines
LINES_MONTHS = 24               # imap_lines holds the lines behind this year's prices and last year's, not the whole archive

# ------------------------------------------------------------------------------------- what a figure needs before it is shown
# (what detection owns is read from detect, here or where it is used: short_enough, SECOND_ROLE, professional_service...)
MIN_PATIENTS = 11               # before a plan or a payer's name is shown, or a code row leaves the screen: a row may never be one person
PRICE_LINES = 20                # lines behind a price that the sheet for an insurer prints, a code at a time: what Detector._backed asks for
FEW_LINES = 5                   # lines before an amount is shown at all: Detector._build_yardsticks reads no rate on fewer. Where they
#   agree (PRICE_SHARE) they tell a price the practice's own pages compare
#   (detect.py has no name for 20 and 5: tests/test_insurer_map_frame.py holds them to what those two functions do)
PRICE_SHARE = FULL_SHARE        # of those lines at one amount, or there is no one price
SAME_PRICE = SAME_BAND          # two amounts this near are one price
HALF = 0.5                      # of a plan's services money compared, before it has a percent or a gain; and of a plan's own
#                                 lines at its price list's price, before it is given that price
OTHERS_MIN = 3                  # other insurers with a price for the code, before there is a middle of them
PA_NP_SHARE = NP_TIER           # what Medicare pays a PA or NP of its fee, rounded to the cent
MEDICARE_BAND = (0.25, 4.0)     # a price outside these shares of Medicare's fee is another thing (a facility's fee, a count of units)
CHANGE_MIN = 0.01               # a price that moved less is not listed as changed
FLAT_BAND, FLAT_CODES = 0.04, 5     # one flat share of Medicare's fee: the rule of calculator.py's `indexed` (all but the lowest
#                                 and highest tenth of the codes this near each other, on this many codes)
MOST_MONEY = 0.9                # the first rows of a plan's page make this share of its services money
PAYER_NAMES_MAX, AMOUNTS_MAX, LINES_PAGE = 8, 8, 100        # payer names on a plan, amounts on a row with no one price, lines a page
SHEET_TOP, SHEET_PCTS = 10, (100, 110, 120)     # the meeting sheet's own half: the codes worth the most, the percents of Medicare's fee
PCT_RANGE = (50, 300)           # the percent of Medicare's fee a person may type

# ------------------------------------------------------------------------------------------------- the words of the tables
# Every line on file has one use: the first that fits, in this order. The words are the page's
USES = {
    "orphan": "The remittance it came on is not on file",
    "no_code": "No procedure code",
    "reversal": "The insurer's own entry taking money back",
    "second": "Answered as a second insurer",
    "other": "Another claim status",
    "replaced": "Taken back later, or answered again",
    "patient": "Allowed, all of it the patient's share",
    "nothing": "Denied, or nothing paid",
    "no_allowed": "Paid, with no allowed amount given",
    "full": "Paid at its full price",
    "special": "Paid at a reduced or special share",
}
PRICED_USE = "full"                             # the only lines a price is read on: those Detector._rate_line gives an amount
NO_PRICE_USES = ("second", "replaced")          # lines detection reads a price on and the map does not. What a second insurer paid
#   beside the first one is no price of a service (detection reads none on it either, but where the first one's answer is not on
#   file: Detector._second_answer_lines), and what an insurer took back is no longer what it pays: 60 visits paid too low and
#   taken back outweigh the first 30 paid again
YEAR_USES = ("patient", "full", "special")      # the lines that make a plan's year (allowed, units, percent and gain)
PARTS = dict(zip(RATE_COMPONENTS, ("Whole service", "Reading only (26)", "Technical part only (TC)")))
# (codes.pos_class gives the first two. The third is the surgery center's own claims, by ema_reports.is_facility_claim: a rule
# that may find nothing, since not every practice's remittances carry that claim id. Its fee is never compared with a clinician's)
PLACES = {"office": "Office", "facility": "Facility", "center": "Surgery center's own fee"}
# 'any': a drug, a supply or a test, whose price is not the clinician's (detect.professional_service). 'unnamed': no clinician
# of a known type on the line or on its claim, and paid neither the physicians' nor the PAs' price of its year of service
# (SAME_PRICE, and only a price the pages compare, _Price.told): counted, never compared
CLINICIANS = {"physician": "Physician", "pa_np": "PA or NP", "any": "Any", "unnamed": "Clinician not named"}
GROUPS = {"services": "Services", "drugs": "Drugs", "skin": "Skin substitutes", "radiation": "Radiation"}
APART = ("drugs", "skin", "radiation")          # in a plan's allowed money, never in its percent, its gain or the lead
PRICE_FROM = {"plan": "Its own payments", "list": "From the price list it shares", "differ": "No one price",
              "few": "Few payments", "none": "Too few payments"}
COMPARED_FROM = ("plan", "list")                # the prices on PRICE_LINES payments: those the sheet for an insurer may print
MEDICARE_FROM = {"published": "Medicare's published fee", "paid": "What Medicare paid you"}
# How a plan under MIN_PATIENTS is folded, step by step, until the fold has them: with the insurer's others of its line of
# business on one price list, on any, with the insurer's others, with the other small insurers. Past that it has no row of its
# own: its lines are in imap_uses under NO_PLAN, as an orphan line's are
FOLDS = {"": "", "list": "Small plans of {insurer}, {lob}", "lob": "Small plans of {insurer}, {lob}",
         "insurer": "Small plans of {insurer}", "all": "Small insurers"}
NO_PLAN, TOO_SMALL = "", "Plans too small to name"
NEGOTIABLE = ("yes", "rarely", "no")            # calculator._negotiable's answers
AGAINST = ("medicare", "others", "plan", "contract")        # what a price is compared with: ?against=
SHOW = {"negotiable": "Insurers you can negotiate with", "government": "Prices set by the government", "all": "All insurers"}
ITEM_SIGNALS = RATE_SIGNALS                     # the open short payments beside a plan
CONTRACT_SIGNALS = ("CONTRACT_RATE_GAP", "MA_BELOW_MEDICARE")      # the contract questions, listed under their price list
# The parts of the map with a file of their own: prices that moved and plans that are new (insurer_moves), the signs that a clinician is
# not set up with a plan (insurer_signs), and the surgery center's own fees (insurer_center). Each has TABLES, DDL and work(build), which
# answers {table: its rows}. A part that fails leaves its tables empty and its error's type in Info.parts, so that its page can say so:
# the rest of the map is saved all the same
BESIDE = ("insurer_moves", "insurer_signs", "insurer_center")

# --------------------------------------------------------------------------------------------------- the sentences of an answer
NOT_BUILT = "The insurer map is made by the next analysis. Press Sync and analyse now on the Data tab."
ON_SERVER = "The insurer map is on the practice's server site{site}."       # site: ' (<the address>)' where REMITWATCH_SERVER_SITE is set
BEHIND = "Figures of {built}. The newer analysis of {newest} is not in them: {why}."       # days as 'Dec 20'
BEHIND_STOPPED = "the last build stopped ({type})"
BEHIND_PUT_OFF = "that run made no map, as a run short of time or memory does"
MAKING = "The insurer map is being made now, for the first time. Look again in a few minutes."
CUT_OFF = "cut off before its end"      # the type of a build's own note while it works: one that is killed leaves it behind
UNKNOWN_PLAN = "This plan is not in the newest figures. Go back to all insurers."                    # a 404
NO_CHOICE = "This address asks for something the page does not have. Go back to all insurers."      # a 400; never the value itself
# The note of a plan (the first five, the first that is so) or of a code row (the last four): what its other fields cannot say.
# With less than HALF of its services compared: 'few' where at least half of the rest is in rows with few payments or none, else 'half'
NOTES = {
    "no_allowed": "Its remittances give no allowed amount, so its prices cannot be read",
    "few": "Too few payments to tell its prices",
    "half": "Less than half of its services could be compared",
    "government": "Set by the government",
    "rarely": "Its contract seldom goes above the state's list",
    "charge": "Compared with your own charge, which is lower: raise your fee first",
    "band": "Not compared: under a quarter of Medicare's fee, or over four times",
    "never": "Not compared: a code you never pursue",
    "asked": "The worklist asks for the difference since it went down: it may be a mistake, not a new price",
    # (against your contract only: a plan no contract in use is for, and one whose payments none of those has a fee for yet)
    "no_contract": "No contract of yours is on file for it",
    "no_payment": "None of its payments can be compared with your contract yet",
}

# ------------------------------------------------------------------------------------------------------------------ the tables
TABLES = ("imap_plans", "imap_uses", "imap_lists", "imap_list_prices", "imap_cells", "imap_lines", "imap_offices", "imap_items")
DDL = (
    """CREATE TABLE IF NOT EXISTS imap_plans (            -- one row a plan, or a fold of small ones
        plan_id TEXT PRIMARY KEY, insurer_id TEXT, insurer TEXT, lob TEXT, kind TEXT, negotiable TEXT, ptype TEXT,
        name TEXT, short_name TEXT,
        payer_names TEXT,           -- JSON, PAYER_NAMES_MAX at most, each with MIN_PATIENTS of its own; [] for a fold
        list_id TEXT,               -- NULL for a fold across price lists, and in a payer group of many companies
        fold TEXT, folded INTEGER,  -- a key of FOLDS, and how many plans it holds
        patients INTEGER,           -- with a line in the months; with none there, on any line on file
        first_month TEXT, last_month TEXT,          -- of its payments
        plan_key TEXT)              -- NULL for a fold. The plan whatever price list it is on: what a person says of it goes by this""",
    """CREATE TABLE IF NOT EXISTS imap_uses (             -- one row a plan (or NO_PLAN) and use: every line on file, once
        plan_id TEXT, use TEXT, lines INTEGER, paid_cents INTEGER,
        year_lines INTEGER, year_charge_cents INTEGER, year_allowed_cents INTEGER, year_paid_cents INTEGER,
        year_patient_cents INTEGER,         -- the remittance's own patient adjustments (group PR), here and in imap_cells
        PRIMARY KEY (plan_id, use))""",
    """CREATE TABLE IF NOT EXISTS imap_lists (            -- one row a price list (detection's rate group) that a plan's row names
        list_id TEXT PRIMARY KEY, base TEXT, name TEXT,
        apart INTEGER,              -- 1: a plan's or a product's own schedule, split from the payer's (base: Detector._split_group)
        plans INTEGER)              -- the rows of imap_plans on it""",
    """CREATE TABLE IF NOT EXISTS imap_list_prices (      -- detection's own record for a price list (det.yard), copied
        list_id TEXT, year TEXT, code TEXT, part TEXT, place TEXT,
        -- mode, n, share, n_all and mid of the record; a PA's or NP's price and its words by Detector._np_rate
        price_cents INTEGER, lines INTEGER, share REAL, lines_all INTEGER, middle_cents INTEGER, pa_np_cents INTEGER, pa_np_how TEXT,
        PRIMARY KEY (list_id, year, code, part, place))""",
    """CREATE TABLE IF NOT EXISTS imap_cells (            -- one row a plan, code, part, place and type of clinician
        cell_id INTEGER PRIMARY KEY, plan_id TEXT, code TEXT, part TEXT, place TEXT, clinician TEXT, group_name TEXT,
        year_lines INTEGER, year_units INTEGER, year_charge_cents INTEGER, year_allowed_cents INTEGER,
        year_older_cents INTEGER,           -- of year_allowed_cents, what services of a year before price_year were allowed; 0 without one
        year_paid_cents INTEGER, year_patient_cents INTEGER,
        -- the price of price_year; its list's own (backed by PRICE_LINES and PRICE_SHARE) in list_cents; the year before in the two
        -- 'last' ones: last_cents only where it was read the same way, the plan's own with its own, the list's with the list's (and
        -- that only where the plan was paid it then)
        price_year TEXT, price_cents INTEGER, price_from TEXT, price_lines INTEGER, price_share REAL, list_cents INTEGER,
        last_cents INTEGER, last_list_cents INTEGER,
        -- Medicare's fee in price_year, the year before and the year after: each state's, by how many of the row's lines were seen
        -- there (those of the year's money; with none, those a price was read on)
        medicare_cents INTEGER, medicare_last_cents INTEGER, medicare_next_cents INTEGER, medicare_from TEXT,
        -- 1: fewer than MIN_PATIENTS behind the row (as imap_plans.patients counts), or behind the payments its price was read on (the
        -- plan's own; the list's: every plan's on it, to that type of clinician, that year), so it stays on the screen
        few_patients INTEGER,
        -- JSON, {year: cents}: Medicare's published fee for one unit in every year there is one for here, a physician's on a PA's row too,
        -- by the same states ({} where none is published). A contract can go by another year's fee than the price's
        medicare_years TEXT,
        -- a price that moved inside price_year (insurer_moves): the month of service since which it is price_cents, and what it was before.
        -- With no price since (price_from 'none'), its price list's moved and too few of its own payments since say what it is paid now.
        -- year_moved_cents: what the services of year_allowed_cents before such a change come to at the price since, less what they were
        -- allowed. NULL, NULL and 0 where it did not move
        moved_month TEXT, moved_from_cents INTEGER, year_moved_cents INTEGER,
        UNIQUE (plan_id, code, part, place, clinician))""",
    "CREATE INDEX IF NOT EXISTS ix_imap_cells_code ON imap_cells (code, place, clinician)",
    """CREATE TABLE IF NOT EXISTS imap_lines (            -- every line a price is read on or that makes the year, LINES_MONTHS of them
        cell_id INTEGER, year TEXT, per_cents INTEGER, line_key TEXT,       -- year: of service; per_cents: allowed for one unit
        priced INTEGER,             -- 1: a price is read on it
        npi TEXT, office_id INTEGER,       -- NULL unless a person's; NULL where the office is not known
        day TEXT, units INTEGER, charge_cents INTEGER,     -- of service, and the whole line's: here also once the archive has the line itself
        beside INTEGER,             -- 1: a procedure, and the insurer allowed the patient another one that day (_Build._beside_another)
        PRIMARY KEY (cell_id, year, per_cents, line_key)) WITHOUT ROWID""",
    "CREATE TABLE IF NOT EXISTS imap_offices (office_id INTEGER PRIMARY KEY, name TEXT, state TEXT)",
    """CREATE TABLE IF NOT EXISTS imap_items (            -- the rate items, each on one plan, and the contract questions
        finding_id TEXT PRIMARY KEY,
        plan_id TEXT,               -- NULL for a contract question: it belongs to its price list, not to one plan
        list_id TEXT, code TEXT, signal TEXT)""",
)


def _meta(conn: sqlite3.Connection, key: str) -> dict:
    try:
        r = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        got = json.loads(r[0]) if r and r[0] else {}
    except (sqlite3.Error, ValueError):         # no meta table yet, or a value cut short: nothing is recorded
        return {}
    return got if isinstance(got, dict) else {}


def beside() -> dict:
    """{name: module} of BESIDE. (Imported here: each of them reads this file.)"""
    return {name: importlib.import_module(f"{__package__}.{name}") for name in BESIDE}


def ensure_schema(conn: sqlite3.Connection) -> bool:
    """Makes the tables where they are missing, its parts' too, on the server's store only; tables another version filled go first, since
    their columns may be other ones. True when the tables are there. It neither commits nor ends the caller's transaction."""
    if runtime.serverless():
        return False
    conn.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")
    of = beside().values()
    if _meta(conn, INFO_KEY).get("version") not in (None, VERSION):
        for t in (*TABLES, *(t for part in of for t in part.TABLES)):
            conn.execute(f"DROP TABLE IF EXISTS {t}")
    for statement in (*DDL, *(statement for part in of for statement in part.DDL)):
        conn.execute(statement)
    return True


def info(conn: sqlite3.Connection) -> dict:
    """What the last good build recorded (the shape Info), {} where a reader has nothing to read: never built, another
    version's tables, or the serverless site. An answer is ready exactly when this is not empty."""
    got = {} if runtime.serverless() else _meta(conn, INFO_KEY)
    return got if got.get("version") == VERSION else {}


def price_on(price_year: str | None, price_cents: int | None, price_from: str | None, last_cents: int | None, moved_month: str | None,
             moved_from_cents: int | None, day: str | None) -> int | None:
    """What a row of imap_cells says its plan paid for one unit on a day of service: its price of that year (from the month it moved in,
    else what it was before), or the price of the year before. None where no one price is known for that day."""
    year = str(day or "")[:4]
    if not price_year or not year.isdigit():
        return None
    if year == price_year:
        if moved_month and str(day)[:7] < moved_month:
            return moved_from_cents
        return price_cents if price_from in COMPARED_FROM else None
    return last_cents if year == _year_before(price_year) else None


def part_failed(made: dict, part: str) -> str:
    """The error's type where the newest build could not make a part (BESIDE) of the map `made` (info), else ''."""
    return (made.get("parts") or {}).get(part, "")


def last_error(conn: sqlite3.Connection) -> dict:
    """What the last try recorded where it failed, or the note a try makes when it begins (the shape Failed); {} after a good
    one, which removes it."""
    return _meta(conn, ERROR_KEY)


def stale(conn: sqlite3.Connection, skip=(), pressed: bool = False) -> bool:
    """Whether the map asks for an analysis of its own: neither the tables nor the last failed try carry this version (a build that
    keeps failing, or is killed each time, would otherwise start a full analysis every cycle), and the cycle has not put off its
    optional steps (`skip`, the plan's list: 'activity' stands for every table made after detection). `pressed`: a person asked for
    this cycle, as the page tells them to where there is no map, so the last try's failure does not count. Never on the
    serverless site, nor for a store with no lines."""
    if runtime.serverless() or "activity" in skip:
        return False
    try:
        if conn.execute("SELECT 1 FROM lines LIMIT 1").fetchone() is None:
            return False
    except sqlite3.Error:
        return False
    return VERSION not in (info(conn).get("version"), None if pressed else last_error(conn).get("version"))


def put_off(conn: sqlite3.Connection) -> bool:
    """Whether the newest analysis made no map and did not try to: its cycle had put off its optional steps. A cycle that analyses
    nothing cannot make up for it, so the step stays owed and the week it may wait (selfcheck.MAX_DEFER_DAYS) goes on."""
    newest = None if runtime.serverless() else conn.execute(
        "SELECT run_id, finished_at FROM detection_runs ORDER BY finished_at DESC, rowid DESC LIMIT 1").fetchone()
    return bool(newest) and info(conn).get("run_id") != newest[0] and (last_error(conn).get("at") or "") < newest[1]


# --------------------------------------------------------------------------------------------------------------------- the ids
# An address may hold these ids. They are keyed: insurer_key.product_id has no key, so anyone could test a guessed group number
# against it. What goes in is the internal label of a contract class (InsurerProduct.cc_label), never the value itself
def map_key(conn: sqlite3.Connection) -> bytes:
    """The map's own key, 16 random bytes made once and kept in the store. The caller commits it with the tables it keyed."""
    conn.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")
    conn.execute("INSERT OR IGNORE INTO meta (key, value) VALUES (?, ?)", (KEY_KEY, secrets.token_hex(16)))
    return bytes.fromhex(conn.execute("SELECT value FROM meta WHERE key=?", (KEY_KEY,)).fetchone()[0])


def keyed_id(key: bytes, kind: str, *parts: str | None) -> str:
    """12 hex characters of HMAC-SHA256 over the kind and the parts (as JSON, so no two lists of parts read the same)."""
    text = json.dumps([kind, *(p or "" for p in parts)], separators=(",", ":"))
    return hmac.new(key, text.encode("ascii"), hashlib.sha256).hexdigest()[:12]


def insurer_id(key: bytes, insurer: str) -> str:
    """`insurer`: InsurerProduct.family."""
    return keyed_id(key, "insurer", insurer)


def list_id(key: bytes, rate_group: str) -> str:
    """`rate_group`: Detector._rate_group's answer."""
    return keyed_id(key, "list", rate_group)


def plan_id(key: bytes, insurer: str | None, lob: str | None = None, ptype: str | None = None, product: str | None = None,
            rate_group: str | None = None, fold: str = "") -> str:
    """A plan: its family, line of business, product type, contract class (cc_label) and rate group. A fold: only the parts
    its step holds one of (insurer, lob and rate_group for 'list'; insurer and lob for 'lob'; insurer; none for 'all')."""
    return keyed_id(key, "plan", insurer, lob, ptype, product, rate_group, fold)


def plan_key(key: bytes, insurer: str, lob: str, ptype: str | None, product: str | None, base: str, employer: str | None = None) -> str:
    """A plan whatever price list it is on (imap_plans.plan_key): plan_id moves when detection reads its prices apart from its payer's, and
    what a person said of the plan has to stay with it. `base`: the payer whose list it is or was read apart from; `employer`: the label of
    the group whose own prices make the plan, None for any other."""
    return keyed_id(key, "plan_key", insurer, lob, ptype, product, base, employer)


# ------------------------------------------------------------------------------------------------------------- shared rules
def code_alone(code: str | None) -> str:
    """A code without its modifiers: some insurers send them in the same field, "J3301 JZ"."""
    return re.split(r"[\s:\-,/]", (code or "").strip().upper().removeprefix("HC:"))[0]


def group_of(code: str | None) -> str:
    """The key of GROUPS a code belongs to. Skin substitutes and radiation as the dashboard counts them apart
    (states.service_family: a skin substitute's application codes with its products), so its parts and the map's agree."""
    if codes.skin_substitute_kind(code):
        return "skin"
    if codes.is_radiation_code(code):
        return "radiation"
    # (the pricing family also holds pass-through drugs and supplies: priced by the dose, like a drug)
    c = code_alone(code)
    return "drugs" if codes.DRUG_RE.match(c) or codes.SKIN_SUBSTITUTE_RE.match(c) else "services"


def rounded(n: int, d: int) -> int:
    """n / d to the nearest whole cent, a half up (a loss's half toward 0), on whole numbers: two parts that work out one
    figure can never differ by the last cent. d is above 0."""
    return (2 * n + d) // (2 * d)


# ------------------------------------------------------------------------------------------------------------------- the build
class TooSlow(Exception):
    """The build ran past STEP_SECONDS and stopped itself."""


class WrongTotal(Exception):
    """A total of the build did not come out, so nothing of it is saved. Its words are the check's name and counts, nothing else."""


def refresh(det) -> None:
    """Makes the map from the finished detection run (detect.run_detection), on the server's store only. It never raises: the
    run is saved already, and a fault here may cost it nothing. The last good tables then stay as they are, and the error's
    type is kept for the page (last_error). A note goes on file before the work begins, since a killed process can leave none."""
    if runtime.serverless():
        return
    conn, rl = det.conn, runlog.current()
    try:
        conn.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")
        _record(conn, ERROR_KEY, {"version": VERSION, "type": CUT_OFF, "at": _now()})
        conn.commit()
        with rl.step(STEP) if rl is not None else nullcontext() as step:
            counts = _Build(det).run()
            if step is not None:
                step.counts = counts
    except Exception as exc:
        runlog.caught(exc, STEP)
        try:
            conn.rollback()
            _record(conn, ERROR_KEY, {"version": VERSION, "type": type(exc).__name__, "at": _now()})
            conn.commit()
        except sqlite3.Error as exc2:       # (a full disk, or a store another program holds: the last word on file stays)
            runlog.caught(exc2, STEP)
            if conn.in_transaction:
                conn.rollback()


def _record(conn: sqlite3.Connection, key: str, value: dict) -> None:
    conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (key, json.dumps(value)))


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _year_before(year: str) -> str:
    return f"{int(year) - 1:04d}"


def _same_price(per: int, price: int) -> bool:
    return abs(per - price) <= SAME_PRICE * price + 1e-9


def _physicians_alone(code: str, amounts: Counter, doctors: Counter | None) -> bool:
    """Whether a physician's price is read on the payments to known physicians (`doctors`) alone, not on all those to a clinician not
    known to be a PA or NP (`amounts`, as detection reads it): where FEW_LINES or more of them agree (PRICE_SHARE) on another amount than
    all together. Visits that name nobody can be a PA's most of the time, and their 85 percent would pass for the physicians' price."""
    if not doctors or sum(doctors.values()) < FEW_LINES:
        return False
    known, every = (full_rate(of, halves=is_surgical(code)) for of in (doctors, amounts))
    return known["share"] >= PRICE_SHARE and not _same_price(known["mode"], every["mode"])


def _no_majority(code: str, amounts: Counter, doctors: Counter | None) -> bool:
    """Whether detection's reading of a price (read_rate) turned to the payments to known physicians by itself: all those to a clinician
    not known to be a PA or NP (`amounts`) agree on no price, and FEW_LINES or more of them are to known physicians."""
    return sum((doctors or {}).values()) >= FEW_LINES and full_rate(amounts, halves=is_surgical(code))["share"] < FULL_SHARE


class _Price(NamedTuple):
    """What one type of clinician is paid for a code in one year of service: a price or why there is none (PRICE_FROM), the
    lines it was read on, their share at it, what the plan's price list pays (cents), whichever of the two it is, whether
    it is the plan's own as known physicians' payments alone say it (_physicians_alone, _no_majority), the changes of the price inside the
    year (then the first five are of the payments since the last one), the plan's own full-price lines of the whole year, and which of those
    changes is its price list's too: (its day, the month the list's own price moved)."""
    source: str
    cents: int | None
    lines: int
    share: float | None
    listed: int | None
    alone: bool = False
    moves: tuple = ()           # (insurer_moves.Move)
    year_lines: int = 0
    with_list: tuple = ()

    @property
    def told(self) -> bool:
        """Whether the pages compare it: they do where 5 to 19 payments say it too, if PRICE_SHARE of them agree."""
        return self.source in COMPARED_FROM or self.source == "few" and self.share >= PRICE_SHARE

    @property
    def own(self) -> bool:
        """Whether PRICE_LINES payments of the plan's own in the year say it, a price that moved with those before the change."""
        return self.source == "plan" or self.source == "few" and bool(self.moves) and self.year_lines >= PRICE_LINES

    @property
    def since(self) -> str:
        """The day of service the price now began, '' where it is the whole year's."""
        return self.moves[-1].day if self.moves else ""

    def on(self, day: str | None) -> int | None:
        """The price on a day of the year; None where there is none that the pages compare."""
        then = next((m.before for m in self.moves if (day or "") < m.day), None)
        return then or (self.cents if self.told else None)


class _ListMove(NamedTuple):
    """A price list's price that moved inside a year, for one type of clinician: the last change (insurer_moves.Move; `now` 0 where the doctors'
    price moved and what the list pays a PA since is not known), the list's record read on the payments since, whether on known physicians'
    alone, and whose payments those are, by type of clinician (MIN_PATIENTS of each at most)."""
    move: tuple
    record: dict
    alone: bool
    people: dict[str, set[int]]


class _Row:
    """A row of imap_plans while it is made, or the one for the lines of plans too small to name."""
    __slots__ = ("plan_id", "fold", "plans", "patients", "group", "priced", "uses", "can", "names", "months", "cells", "in_rows")

    def __init__(self, plan: str = NO_PLAN, fold: str = "", plans=(), patients: int = 0, group: str | None = None):
        self.plan_id, self.fold, self.patients = plan, fold, patients
        self.plans = plans                                      # the parts of each plan it holds (_Build._plans)
        self.group = group                                      # its price list; None: it has none
        self.priced = bool(plans) and not (fold and group is None)      # whether it shows prices: a fold only its price list's
        self.uses: dict[str, list[int]] = {}                    # use -> the seven figures of imap_uses
        self.can: Counter = Counter()                           # what NEGOTIABLE says of its plans -> what the year allowed on them
        self.names: dict[str, set[int]] = defaultdict(set)      # a payer's name on its remittances -> the patients behind it
        self.months: set[str] = set()                           # of its payments
        self.cells: dict[tuple, array] = {}                     # (code, part, place) -> its lines
        self.in_rows = [0] * 5                                  # what its code rows add up to: lines, charge, allowed, paid, patient


class _Build:
    """One build. It works everything out first and writes at the end, so that the store is held for the writing only. Every
    list that is as long as det.lines is in its order, and a line is its place there."""

    def __init__(self, det):
        self.started = time.monotonic()
        self.det, self.conn, self.lines, self.products = det, det.conn, det.lines, det.products
        # the lines a price is read on are detection's own answer, never a second copy of its rule: each line's amount for one
        # unit, 0 where no price is read on it, and its part of the service. (A copy: _uses takes out a few that say no price)
        per_of, self.comp_of = det.rate_lines or det._rate_lines()
        self.per_of = per_of[:]
        if len(self.per_of) != len(self.lines):
            raise WrongTotal(f"prices were read on {len(self.per_of)} lines of {len(self.lines)}")
        self.salt = det._key_salt()             # of the '#' names of an employer group and a coded plan, the item panel's own
        self.key = map_key(self.conn)
        self.conn.commit()                      # (made once: no write lock is held while the rest is worked out)

    def run(self) -> dict:
        """The whole build, in order. What it returns is for the run's log: counts only."""
        self._when()
        self._who()
        self._plans()
        self._clinicians()
        self._uses()
        self._price_lists()
        self._code_rows()
        self._items()
        self._check()
        self._make_parts()
        self._write()
        return {"lines": len(self.lines), "plans": len(self.rows), "cells": len(self.cells), "price_lists": len(self.lists),
                "read_again": len(self.read_again), "questions_without_a_list": self.questions_left,
                **{f"missed_{c['name'].replace(' ', '_')}": c["missed"] for c in self.checks}}

    def _look(self) -> None:
        """Stops the build once it has had its time: it may never hold up a cycle."""
        if time.monotonic() - self.started > STEP_SECONDS:
            raise TooSlow(f"over {STEP_SECONDS} seconds")

    def _numbered(self, things: Iterable) -> Iterator[tuple]:
        for i, x in enumerate(things):
            if not i % STEP_LINES:
                self._look()
            yield i, x

    # ---------------------------------------------------------------------------------------------------- when, who and which plan
    def _when(self) -> None:
        """The months of the year's money: the ones "Your fees" reads (insights.fee_months), from the first the file has. And
        the years a price is read in: the newest year of service on file, and the one before it. A line dated after its own
        payment, or after today, says nothing of the newest."""
        from .insights import fee_months
        today = self.det.today
        self.newest_payment = feed_date(self.conn, today)
        start, self.last = fee_months(self.newest_payment)
        # (a remittance can carry a payment date no calendar has, and the store keeps it as the file wrote it)
        self.paid_months = {m for m in {l.month for l in self.lines} if m <= today[:7] and real_day(m + "-01")}
        begins = min(self.paid_months, default="")
        self.first = max(start or "", begins)
        self.months = self.since = None
        if begins and self.last and self.first <= self.last:
            count = [12 * int(m[:4]) + int(m[5:7]) - 1 for m in (self.first, self.last)]
            self.months = {"from": self.first, "to": self.last, "n": count[1] - count[0] + 1}
            y, m = divmod(count[0] - (LINES_MONTHS - 12), 12)
            self.since = f"{y:04d}-{m + 1:02d}"
        else:
            self.first, self.last = "~", ""         # (after every month and before it: no line is in the year)
        newest = ""
        for l in self.lines:
            day = l.service_date or ""
            if day[:4] > newest and day <= min(l.payment_date or l.txn_payment_date or today, today) and real_day(day):
                newest = day[:4]
        self.years = (newest, _year_before(newest)) if newest else ()

    def _in_year(self, l) -> bool:
        return self.first <= l.month <= self.last

    def _kept(self, l) -> bool:
        """Whether imap_lines holds a line: of the two years a price is read in, or paid in the last LINES_MONTHS months. With
        no full month on file yet, all of them."""
        return self.since is None or l.month >= self.since or bool(self.years) and l.year >= self.years[1]

    def _who(self) -> None:
        """The patient of each line, as a number that says nothing (0: the remittance names nobody). Two claims are one person's where
        they have the member number (codes.member_core) and the first letter of the first name in common, or the last name and the
        first word of the first name; so is a chain of them. Nobody counts twice toward MIN_PATIENTS, then, for a middle initial, a
        new member number or a new last name. (Elsewhere the app asks for the number and the whole name, detect.patient_keys: there
        the worse mistake is to take two people for one, here to take one for two. Never the number alone: a family can share it.)
        Without a number the name decides; without a whole name the claim is nobody's. No name is kept, only hashes, and those
        only until every line has its number."""
        of_claim = dict.fromkeys((l.claim_key for l in self.lines), 0)
        seen: dict[int, int] = {}       # what claims say of a person, hashed -> that person's number
        same = [0]                      # a number -> itself, or a lower one the same person has

        def lowest(n: int) -> int:
            while same[n] != n:
                same[n] = n = same[same[n]]
            return n

        def letters(v: str | None) -> str:
            return "".join(ch for ch in (v or "").upper() if ch.isalnum())
        for _i, (claim, member, last, first) in self._numbered(
                self.conn.execute("SELECT claim_key, patient_id, patient_last, patient_first FROM claims")):
            if claim not in of_claim:
                continue
            family, words, core = letters(last), [w for w in map(letters, (first or "").split()) if w], codes.member_core(member)
            if not family or not words:
                continue
            says = [hash(f"{family}|{words[0]}"), *([hash(f"#{core}|{words[0][0]}")] if core else [])]
            numbers = {lowest(seen[x]) for x in says if x in seen}
            if not numbers:
                numbers = {len(same)}
                same.append(len(same))
            of_claim[claim] = min(numbers)
            for n in numbers:
                same[n] = min(numbers)
            seen.update(dict.fromkeys(says, min(numbers)))
        self.who = array("i", (lowest(of_claim[l.claim_key]) for l in self.lines))

    def _drop_payment_numbers(self) -> None:
        """Takes the contract class off the products whose payer puts the number of the payment or of the claim there: every payment run would
        be a plan of its own. (On the map only: detection reads a price list apart by a class where enough payments agree on one.)"""
        numbered = insurer_key.payment_numbers((l.payer_name, l.contract_class, l.payment_date or l.txn_payment_date) for l in self.lines)
        if numbered:
            self.products = list(self.products)
            for i in {l.iprod for l in self.lines if l.payer_name in numbered and insurer_key.is_number(insurer_key.normalize_cc(l.contract_class))}:
                self.products[i] = self.products[i]._replace(cc_label=None, named=None, named_kind=None)

    def _plans(self) -> None:
        """Every line's plan, and the rows of the map. A plan is detection's own product of the line without its employer group:
        insurer, line of business, product type, contract class and price list. (A group that pays prices of its own has a
        price list of its own, so it is a plan of its own all the same.) One with fewer than MIN_PATIENTS is folded with
        others, step by step (FOLDS), and what no step can fold has no row."""
        from .calculator import _negotiable
        self._drop_payment_numbers()
        det, products = self.det, self.products
        lines_of = Counter(l.iprod for l in self.lines)
        parts_of: dict[int, tuple] = {}
        for l in self.lines:
            if l.iprod not in parts_of:
                p = products[l.iprod]
                parts_of[l.iprod] = (p.family, p.lob, p.ptype, p.cc_label, det._rate_group(l))
        self.plan_of = parts_of                                                 # a product's plan, one too small for a row of its own too
        self.group_of = {i: parts[4] for i, parts in parts_of.items()}          # its price list
        self.can_of = {i: _negotiable(products[i].rate_base, products[i].rate_kind) for i in parts_of}
        same: dict[tuple, list[int]] = defaultdict(list)
        for i, parts in parts_of.items():
            same[parts].append(i)
        # the product a plan is named by: the one most of its lines have
        self.face = {parts: products[max(of, key=lambda i: (lines_of[i], repr(products[i])))] for parts, of in same.items()}
        lately: dict[tuple, set[int]] = defaultdict(set)
        ever: dict[tuple, set[int]] = defaultdict(set)
        for i, l in self._numbered(self.lines):
            if self.who[i]:
                ever[parts_of[l.iprod]].add(self.who[i])
                if self._in_year(l):
                    lately[parts_of[l.iprod]].add(self.who[i])

        def patients(plans: list[tuple]) -> int:
            return len(set().union(*(lately[p] for p in plans)) or set().union(*(ever[p] for p in plans)))
        self.rows: list[_Row] = []
        small = []
        for plan in sorted(same, key=repr):
            n = patients([plan])
            if n < MIN_PATIENTS:
                small.append(plan)
            else:
                insurer, lob, ptype, product, group = plan
                # detection reads one price for all the companies of such a payer group (each of its lines of business has a name
                # that starts with the group's). Here each is an insurer of its own, so none has that price list: it would show
                # what another company pays. A plan of theirs has the price its own payments say
                many = det._split_group(group)[0].startswith(insurer_key.MANY_PAYER_GROUPS)
                self.rows.append(_Row(plan_id(self.key, insurer, lob, ptype, product, group), "", [plan], n, None if many else group))
        # a fold shows prices only on one price list, and only on one a plan with a name uses: a list that small plans alone
        # are paid by would tell what a few people's plan pays
        named = {row.group for row in self.rows}

        def one_list(plans: list[tuple]) -> str | None:
            groups = {group for *_parts, group in plans}
            return next(iter(groups)) if len(groups) == 1 and groups <= named else None
        for fold in filter(None, FOLDS):
            together: dict[tuple, list[tuple]] = defaultdict(list)
            for plan in small:
                together[(plan[0] if fold != "all" else None, plan[1] if fold in ("list", "lob") else None,
                          plan[4] if fold == "list" else None)].append(plan)
            small = []
            for (insurer, lob, group), plans in together.items():
                n = patients(plans)
                if n < MIN_PATIENTS:
                    small += plans
                else:
                    self.rows.append(_Row(plan_id(self.key, insurer, lob, rate_group=group, fold=fold), fold, plans, n, one_list(plans)))
        self.rows.sort(key=lambda row: row.plan_id)
        self.too_small = _Row()
        row_of = {plan: row for row in self.rows for plan in row.plans}
        self.row_of = {i: row_of.get(parts, self.too_small) for i, parts in parts_of.items()}
        for i, row in self.row_of.items():
            row.can[self.can_of[i]] += 0

    # ------------------------------------------------------------------------------------------------- what every line was used for
    def _use(self, i: int, l) -> str:
        """The first use that fits a line, in the order of USES. (One the patient owes all of may still turn out answered again:
        _answered_since.)"""
        paid, status = l.paid_cents or 0, l.claim_status_code
        if not l.procedure_code:
            return "no_code"
        if status == "22" or paid < 0:
            return "reversal"
        if status in SECOND_ROLE or paid and status in ("1", "19") and self._after_another(l):
            return "second"
        if status not in ("1", "19", "4"):
            return "other"
        if status == "4":
            return "nothing"
        if not paid:
            return "patient" if self.det.whole_pt_share(l) else "nothing"
        if i in self.held_again or not self.det.standing.get(l.line_key):
            return "replaced"
        if (l.allowed_cents or 0) <= 0:
            return "no_allowed"
        return "full" if self.per_of[i] else "special"

    def _after_another(self, l) -> bool:
        """Whether a payment was made as second insurer: some send it with a first one's status, and the reason on it says so. (What this
        insurer itself paid before is taken off by the same reason: _paid_again.)"""
        return l.claim_key not in self.own_again and self.det._after_other_payer(l)

    def _service(self, l) -> tuple:
        """The service a line answers for, and the insurer: two lines with the same are answers to one service."""
        return bill_of(l.patient_control_number), l.procedure_code, component_of(l.modifiers_list), l.service_date, self.products[l.iprod].family

    def _day(self, i: int) -> str:
        return self.lines[i].payment_date or self.lines[i].txn_payment_date or ""

    def _paid_again(self) -> tuple[set[int], set[str]]:
        """The payments a later answer of the same insurer holds: it lists on its line what it paid for the service before and takes that
        off at the claim (B13 or 23 there), so that the claim pays nothing, or only the difference. In detection's ledger both payments
        stand; the visit is one, and its newest answer counts. Each line of such a claim takes the place of the newest payment of its
        service before it, as far as the money the claim takes off goes: a claim that pays a little less than its lines for another
        reason (a cut of 2 percent of the whole claim) holds no earlier payment. And the claims that hold one: the money another insurer
        paid is taken off by the same reason 23 (_use), but here it is this insurer's own."""
        lines, standing = self.lines, self.det.standing
        # what each claim takes off. (Interest is in what a claim paid, so its own adjustments can say more than the difference does. A
        # claim stored before the store kept the difference has the two totals it is made of)
        off = {claim: max(-beyond, sum(cents for _group, _reason, cents in self.det.claim_adj.get(claim, ()) if cents > 0))
               for claim, beyond in self.conn.execute(
                   """SELECT claim_key, COALESCE(claim_paid_minus_lines_cents, COALESCE(paid_cents, 0) - COALESCE(line_paid_total_cents, 0)) beyond
                      FROM claims WHERE beyond < 0 AND claim_status_code IN ('1', '19', '4')""")}
        asked = {self._service(l) for l in lines if l.claim_key in off} if off else ()
        codes_days = {(code, day) for _bill, code, _part, day, _insurer in asked}
        answers: dict[tuple, list[int]] = defaultdict(list)
        for i, l in self._numbered(lines) if asked else ():
            if (l.procedure_code, l.service_date) in codes_days and l.claim_status_code in ("1", "19", "4") and (
                    l.claim_key in off or standing.get(l.line_key)) and self._service(l) in asked:
                answers[self._service(l)].append(i)
        held: set[int] = set()
        own: set[str] = set()

        def order(i: int) -> tuple:         # (of one day, the claims that take money off come last: it is what they take off)
            return self._day(i), lines[i].claim_key in off, lines[i].claim_key
        for of in answers.values():
            before: list[int] = []
            for (_day, less, claim), same in groupby(sorted(of, key=order), key=order):
                same = list(same)
                for i in same if less else ():
                    if (lines[i].paid_cents or 0) > 0 and not standing.get(lines[i].line_key):
                        continue            # (this answer was itself taken back: the payment before it stands)
                    j = next((j for j in reversed(before) if standing[lines[j].line_key] <= off[claim]), None)
                    if j is not None:
                        before.remove(j)
                        off[claim] -= standing[lines[j].line_key]
                        held.add(j)
                        if lines[j].claim_key in own or not self.det._after_other_payer(lines[j]):
                            own.add(claim)      # (what it holds was paid as first insurer)
                before += [i for i in same if standing.get(lines[i].line_key)]
        return held, own

    def _answered_since(self, on_patient: list[int]) -> Iterator[int]:
        """Those of the lines the patient owes all of that the insurer took back later, or answered again later as the first
        insurer with a payment or again all on the patient: only its newest answer to a service counts, once. Detection's ledger
        (`standing`) says it of payments; these lines have none. A later denial takes nothing back: the first answer stands. An entry
        that takes money back takes back a payment, never one of these."""
        lines = self.lines
        mine, asked = set(on_patient), {(lines[i].procedure_code, lines[i].service_date) for i in on_patient}
        answers: dict[tuple, list[int]] = defaultdict(list)
        for i, l in self._numbered(lines):
            if (l.procedure_code, l.service_date) in asked and (
                    i in mine or l.claim_status_code == "22" and not l.paid_cents
                    or l.claim_status_code in ("1", "19") and (l.paid_cents or 0) > 0 and not self._after_another(l)):
                answers[self._service(l)].append(i)
        for of in answers.values():
            standing: list[int] = []
            for _day, same_day in groupby(sorted(of, key=self._day), key=self._day):
                fresh = []
                for i in same_day:
                    if lines[i].claim_status_code != "22":
                        fresh.append(i)
                        continue
                    # a reversal states the charge again, below zero; the newest answer it fits is the one taken back
                    back = next((j for j in reversed(standing) if (lines[j].charge_cents or 0) == -(lines[i].charge_cents or 0)), None)
                    if back is not None:
                        standing.remove(back)
                        yield back
                if fresh:
                    yield from standing
                    standing = [i for i in fresh if i in mine]

    def _cents(self, l) -> tuple[int, int, int, int]:
        """(charged, allowed, paid, put on the patient by the remittance)."""
        return (l.charge_cents or 0, l.allowed_cents or 0, l.paid_cents or 0,
                sum(cents for group, _reason, cents in self.det.adj.get(l.line_key, ()) if group == "PR"))

    def _uses(self) -> None:
        """Every line counted once, under its plan and its use; and the lines of each code row to come."""
        from .ema_reports import is_facility_claim
        words = list(USES)
        number = {use: n for n, use in enumerate(words)}
        self.held_again, self.own_again = self._paid_again()
        self.use_of = use_of = bytearray(number[self._use(i, l)] for i, l in self._numbered(self.lines))
        for i in self._answered_since([i for i, n in enumerate(use_of) if n == number["patient"]]):
            use_of[i] = number["replaced"]
        self.money = bytearray(len(self.lines))         # 1: it makes the year's money
        self.counted: dict[tuple, list[int]] = defaultdict(lambda: [0, 0])      # detection's price key -> (lines, cents) a price is read on
        self.again: set[tuple] = set()                  # those of them the map reads for itself (_price_lists)
        self.doctors: dict[tuple, Counter] = defaultdict(Counter)       # price key -> what known physicians were allowed for one unit
        self.not_pas: dict[tuple, Counter] = defaultdict(Counter)       # ... and those with all who are not known to be a PA or NP
        self.people: dict[tuple, set[int]] = defaultdict(set)   # (*price key, type of clinician) -> whose payments: MIN_PATIENTS of each at most
        for i, l in self._numbered(self.lines):
            row, use, per, in_year = self.row_of[l.iprod], words[use_of[i]], self.per_of[i], self._in_year(l)
            figures = row.uses.setdefault(use, [0] * 7)
            figures[0] += 1
            figures[1] += l.paid_cents or 0
            if in_year:
                for at, n in enumerate((1, *self._cents(l)), 2):
                    figures[at] += n
            center = is_facility_claim(l.patient_control_number)
            if per:
                key = self._price_key(i, l)
                self.counted[key][0] += 1
                self.counted[key][1] += per
                if center or l.line_key in self.sent or use in NO_PRICE_USES:
                    self.again.add(key)
                if use in NO_PRICE_USES:        # (neither the plan's price nor its price list's is read on it)
                    self.per_of[i] = per = 0
                elif not center:
                    kind = self._clinician(l)
                    if kind == "physician":
                        self.doctors[key][per] += 1
                    if kind != "pa_np":
                        self.not_pas[key][per] += 1
                    if self.who[i] and l.year in self.years and len(people := self.people[(*key, kind)]) < MIN_PATIENTS:
                        people.add(self.who[i])
            if row is self.too_small:
                continue
            row.months.add(l.month)
            if not row.fold and self.who[i]:
                row.names[(l.payer_name or "").strip()].add(self.who[i])
            if use in YEAR_USES:
                self.money[i] = in_year
                row.can[self.can_of[l.iprod]] += (l.allowed_cents or 0) * in_year
            if per or use in YEAR_USES:
                part = RATE_COMPONENTS[self.comp_of[i]] if per else component_of(l.modifiers_list)
                row.cells.setdefault((l.procedure_code, part, "center" if center else l.pos_class), array("i")).append(i)

    def _price_key(self, i: int, l) -> tuple:
        """What detection files a line's price under (det.yard): (price list, year of service, code, place, part)."""
        return self.group_of[l.iprod], l.year, l.procedure_code, l.pos_class, RATE_COMPONENTS[self.comp_of[i]]

    # ------------------------------------------------------------------------------------------------------------------ the prices
    def _price_lists(self) -> None:
        """The price lists the plans' rows name, with detection's own record of each (det.yard). One is read again, the same way,
        where the surgery center's own claims stand behind it (without them: their fee is another thing than a clinician's), or
        lines that say no price (NO_PRICE_USES, without them), where the practice's own claim tells who billed a line behind it
        (self.sent), and where known physicians agree on another amount (_physicians_alone). (Not in a year the archive took bills
        of: the lines left there are not the ones it was read on.)"""
        from .archive import _locked_years
        from .ema_reports import is_facility_claim
        det = self.det
        self.locked, self.beside = _locked_years(self.conn), self._beside_another()
        # (detection's usual amount stands for all its payments: another one is what known physicians have to agree on)
        self.again |= {key for key, known in self.doctors.items() if professional_service(key[2]) and (r := det.yard.get(key))
                       and _physicians_alone(key[2], Counter([r["mode"]]), known)}
        amounts = {key: (Counter(), Counter(), Counter()) for key in self.again if key[1] not in self.locked}
        for i, l in self._numbered(self.lines) if amounts else ():
            of = amounts.get(self._price_key(i, l)) if self.per_of[i] else None
            if of and not is_facility_claim(l.patient_control_number):
                for counter in (of[0], {"pa_np": of[1], "physician": of[2]}.get(self._clinician(l))):
                    if counter is not None:
                        counter[self.per_of[i]] += 1
        self.read_again: dict[tuple, dict | None] = {}
        # the price keys read on known physicians alone
        self.alone = {key for key, known in self.doctors.items() if key[1] not in self.locked and _no_majority(key[2], self.not_pas[key], known)}
        for key, (every, pa, doctors) in amounts.items():
            self.read_again[key], alone = self._record_of(key[2], every, pa, doctors)
            if alone:
                self.alone.add(key)
        self.records = {**det.yard, **self.read_again} if amounts else det.yard
        on: dict[str, list[_Row]] = defaultdict(list)
        for row in self.rows:
            if row.group:
                on[row.group].append(row)
        self.lists = {group: list_id(self.key, group) for group in sorted(on)}
        self.list_rows = [(self.lists[group], det._split_group(group)[0], self._list_name(group, rows),
                           int(det._split_group(group)[1] is not None), len(rows)) for group, rows in sorted(on.items())]
        self.price_rows = [(self.lists[group], year, code, part, place, r["mode"], r["n"], round(r["share"], 4), r["n_all"], r["mid"],
                            *self._pa_price(group, year, code, r))
                           for (group, year, code, place, part), r in sorted((k, r) for k, r in self.records.items() if r and k[0] in self.lists)]
        self._lists_moved()

    @staticmethod
    def _record_of(code: str, every: Counter, pa: Counter, doctors: Counter) -> tuple[dict | None, bool]:
        """A price list's record, read as detection reads it, and whether on known physicians alone. (`every`: PAs' and NPs' lines too.)"""
        if professional_service(code) and _physicians_alone(code, every - pa, doctors):
            return read_rate(code, pa + doctors, pa, doctors) | {"n_all": sum(every.values())}, True
        return read_rate(code, every, pa, doctors), False

    def _changes(self, code: str, kind: str, numbers: list[int], alone: bool) -> Iterator[tuple]:
        """The changes of a price inside a year, as its lines say it, and for the physicians' price as known physicians' among them do:
        whichever finds any. (`alone`: the price is read on those alone, since the visits that name nobody say another.) One that is only
        another clinician's price (_same_clinicians) is none, nor is what came before it: the price now has to follow from the last."""
        from . import insurer_moves
        lines, doctors = self.lines, [i for i in numbers if kind == "physician" and self._clinician(self.lines[i]) == "physician"]
        for of in (doctors,) if alone else (numbers, doctors) if len(doctors) < len(numbers) else (numbers,):
            got = insurer_moves.changes(((lines[i].service_date, self.per_of[i], i in self.beside) for i in of), is_surgical(code))
            until = [m.day for m in got[1:]] + ["9"]
            none = [j for j, m in enumerate(got) if not self._moved_for(kind, self._same_clinicians(code, of, m, until[j]))]
            if got := got[none[-1] + 1:] if none else got:
                yield tuple(got)

    @staticmethod
    def _moved_for(kind: str, same: bool | None) -> bool:
        """Whether a price moved, by whose the lines since are (_same_clinicians). Where those do not say, it can be a new clinician's own: each has one
        for a visit, but as a rule nobody has one for what any clinician can bill (a drug, a test, radiation)."""
        return kind == "any" if same is None else same

    def _same_clinicians(self, code: str, numbers: list[int], move, until: str) -> bool | None:
        """Whether a change (insurer_moves.Move, to the day of the next, `until`) is one of clinicians who were paid the price before (_theirs), or of
        lines that name nobody. False where most of those are paid another amount since: the new price is other clinicians' own, whatever the service."""
        lines = self.lines
        there = {self._billed_by(lines[i]) for i in numbers if lines[i].service_date < move.day and _same_price(self.per_of[i], move.before)} | {None}
        since = self._whole(code, [i for i in numbers if move.day <= lines[i].service_date < until], move.now)
        return self._theirs([i for i in since if self._billed_by(lines[i]) in there], since, move.now)

    def _theirs(self, own: list[int], since: list[int], price: int) -> bool | None:
        """Whether the lines since a change say that the price moved for those who were paid the one before (`own`: their lines among them), and not only
        that others came. False where FACE_LINES are theirs and most of those (PRICE_SHARE) were paid another. Else half of the lines are theirs, or
        FACE_LINES are and most of those were paid the new price. None where neither can be said."""
        from .insurer_moves import FACE_LINES
        enough, at = len(own) >= FACE_LINES, self._share_at(own, price)
        if enough and at <= 1 - PRICE_SHARE:
            return False
        return True if 2 * len(own) >= len(since) or enough and at >= PRICE_SHARE else None

    def _whole(self, code: str, numbers: list[int], price: int) -> list[int]:
        """Some lines of a code from one side of a change, whose price there is `price`, without the second procedures (insurer_moves.halved):
        what those were paid is no evidence of the price."""
        if not is_surgical(code):
            return numbers
        from .insurer_moves import halved
        lines = [(self.per_of[i], i in self.beside) for i in numbers]
        seconds = halved(lines, price)
        return [i for i, line in zip(numbers, lines) if line not in seconds] if seconds else numbers

    def _lists_moved(self) -> None:
        """The price lists whose price moved inside one of the two years. Their record (detection's) is of the whole year, so that a plan
        with few payments of its own would be told the old price as its price now. A list did not move where only plans that were never paid
        the old price are paid the new one: other plans' patients came (_list_moved)."""
        from .ema_reports import is_facility_claim
        from .insurer_moves import may_move
        lines, self.list_moves = self.lines, {}
        numbers: dict[tuple, list[int]] = {key: [] for key, amounts in self.det.yard_obs.items() if key[0] in self.lists
                                           and key[1] in self.years and key[1] not in self.locked and may_move(amounts)}
        for i, l in self._numbered(lines) if numbers else ():
            of = numbers.get(self._price_key(i, l)) if self.per_of[i] else None
            if of is not None and not is_facility_claim(l.patient_control_number):
                of.append(i)
        for key, every in numbers.items():
            by_clinician, kind_of = professional_service(key[2]), {i: self._clinician(lines[i]) for i in every}
            found = None
            for kind in ("physician", "pa_np") if by_clinician else ("any",):
                own = [i for i in every if not by_clinician or (kind_of[i] == "pa_np") == (kind == "pa_np")]
                of_theirs = next((m[-1] for m in self._changes(key[2], kind, own, kind == "physician" and key in self.alone)
                                   if self._list_moved(key[2], own, m[-1])), None)
                found = of_theirs or found      # (a PA's price follows the physicians', where few payments to PAs say it)
                if not found:
                    continue
                before, since = (self._read_on(key[2], self._whole(key[2], [i for i in every if (lines[i].service_date < found.day) == early], price))
                                 for early, price in ((True, found.before), (False, found.now)))
                (record, alone), was = since, before[0]
                now = record and self._list_price(key, record, kind) or 0
                if of_theirs and now and not _same_price(now, found.now):
                    found = None                # (what most lines since were paid is not the price the change was found on: neither is told)
                    continue
                if of_theirs and not now and not (kind == "pa_np" and self._by_state(key[0], key[1])):
                    now = found.now             # (3 or 4 lines in full beside second procedures say a change, but no price of a whole list)
                # (what it pays a PA since may not be known. It moved all the same: the price before is no price now)
                old = found.before if of_theirs else next((cents for r in (was, self.records.get(key)) if r and (cents := self._list_price(key, r, kind))), None)
                if old and not (now and _same_price(now, old) and _same_price(old, now)):       # (a fall of 1 percent of either is one, as there)
                    people: dict[str, set[int]] = defaultdict(set)
                    for i in every:
                        if lines[i].service_date >= found.day and self.who[i] and len(people[kind_of[i]]) < MIN_PATIENTS:
                            people[kind_of[i]].add(self.who[i])
                    self.list_moves[key, kind] = _ListMove(found._replace(before=old, now=now), record, alone, people)

    def _read_on(self, code: str, numbers: list[int]) -> tuple[dict | None, bool]:
        by: dict[str, Counter] = defaultdict(Counter)
        for i in numbers:
            by[self._clinician(self.lines[i])][self.per_of[i]] += 1
        return self._record_of(code, sum(by.values(), Counter()), by["pa_np"], by["physician"])

    def _list_moved(self, code: str, numbers: list[int], move) -> bool:
        """Whether a change of the lines at a price list is one of plans that were paid its old price (_theirs)."""
        plans, lines = self.plan_of, self.lines
        there = {plans[lines[i].iprod] for i in numbers if lines[i].service_date < move.day and _same_price(self.per_of[i], move.before)}
        since = self._whole(code, [i for i in numbers if lines[i].service_date >= move.day], move.now)
        return bool(self._theirs([i for i in since if plans[lines[i].iprod] in there], since, move.now))

    def _list_price(self, key: tuple, record: dict, kind: str) -> int | None:
        return self._pa_price(key[0], key[1], key[2], record)[0] if kind == "pa_np" else None if kind == "physician" and record.get("pa_read") else record["mode"]

    def _split_key(self, product, group: str) -> tuple | None:
        """The key (insurer_key.split_keys) a product's price list was read apart by; None for its payer's own list."""
        of = self.det.__dict__.get("_split_of") or self.det.splits
        return next((key for key in insurer_key.split_keys(product) if key in of and of[key].rate_group == group), None)

    def _list_name(self, group: str, rows: list[_Row]) -> str:
        """The payer's own list by the payer's name; one read apart by the words of a plan with a row of its own, so that a
        contract class is named only where MIN_PATIENTS carry it."""
        named = [(key not in self.det.splits, -row.patients, row.plan_id, key[0], self.face[row.plans[0]]) for row in rows
                 if not row.fold and (key := self._split_key(self.face[row.plans[0]], group))]
        if not named:
            return insurer_key.schedule_label(group)
        *_order, dim, product = min(named, key=lambda x: x[:3])
        return insurer_key.split_display(self.det._split_group(group)[0], dim, product, self.salt)

    def _by_state(self, group: str, year: str) -> bool:
        """Whether a price list pays PAs and NPs by the state of the office, so that there is no one price for them."""
        return bool(self.det._np_state_of(group, self.det._split_group(group)[0], year))

    def _pa_price(self, group: str, year: str, code: str, r: dict) -> tuple[int | None, str]:
        """What a price list pays a PA or NP for a code, and detection's words for how it knows (Detector._np_rate, which says
        nothing where the list pays them in full: that is its price then). None where it is not known, and where the payer
        has them paid by the state of the office, so that there is no one price."""
        base = self.det._split_group(group)[0]
        if not professional_service(code) or self._by_state(group, year):
            return None, ""
        cents, how = self.det._np_rate(r, group, year, self.det.kind_of_group.get(base), code)
        in_full = r.get("np_full") or self.det._np_ratio_of(group, base, year) == 1.0
        return (r["mode"] if cents is None and in_full else cents), how

    def _listed(self, group: str | None, year: str, code: str, part: str, place: str, kind: str) -> tuple[int, int, float] | None:
        """What a price list pays (cents, the lines behind it, their share), where enough of them say so: since its last change, where its
        price moved inside the year. A price that only PAs' and NPs' lines were left to read is no physician's."""
        key = group, year, code, place, part
        r = self.list_moves[key, kind].record if (key, kind) in self.list_moves else self.records.get(key)
        if not r or r["n"] < PRICE_LINES or r["share"] < PRICE_SHARE:
            return None
        cents = self._list_price(key, r, kind)
        return (cents, r["n"], r["share"]) if cents else None

    def _people_on(self, group: str | None, year: str, code: str, part: str, place: str, kind: str) -> set[int]:
        """The people whose payments to clinicians of this type a price list's price was read on, whatever their plan; not all of them
        where they are MIN_PATIENTS or more. (A physician's price: those of visits that name nobody too, unless it was read without.)"""
        key = group, year, code, place, part
        moved = self.list_moves.get((key, kind))
        alone = moved.alone if moved else key in self.alone
        kinds = {"pa_np": ("pa_np",), "physician": ("physician",) if alone else ("physician", "unnamed")}.get(kind, CLINICIANS)
        return set().union(*(moved.people.get(k, ()) if moved else self.people.get((*key, k), ()) for k in kinds))

    def _price(self, code: str, amounts: Counter, doctors: Counter | None, listed: tuple | None) -> _Price:
        """The price of one year, by the steps of the design's 3.3: the plan's own payments, none where they say more than one
        thing, the price list's where they do not contradict it, a few payments' usual amount, none. `amounts`: what the
        plan's own full-price lines were allowed for one unit; `doctors`: those of known physicians among them."""
        if alone := _physicians_alone(code, amounts, doctors):
            amounts = doctors
        own = read_rate(code, amounts, None, doctors)
        alone = alone or _no_majority(code, amounts, doctors)
        lst = listed[0] if listed else None
        if own and own["n"] >= PRICE_LINES and own["share"] >= PRICE_SHARE:
            return _Price("plan", own["mode"], own["n"], own["share"], lst, alone)
        n = full_rate(amounts, halves=is_surgical(code))["n"] if amounts else 0
        if n >= PRICE_LINES:
            return _Price("differ", None, n, None, lst)
        if listed and sum(k for per, k in amounts.items() if _same_price(per, lst)) >= HALF * n:
            return _Price("list", *listed, lst)
        if own and own["n"] >= FEW_LINES:
            return _Price("few", own["mode"], own["n"], own["share"], lst, alone)
        return _Price("none", None, n, None, lst)

    # --------------------------------------------------------------------------------------------------------------- the code rows
    def _code_rows(self) -> None:
        """imap_cells, and the lines behind each of its rows."""
        self.cells: list[tuple] = []
        self.behind: list[tuple[bool, array]] = []      # (whether prices are read on the row's plan, its lines)
        self.moved: list[tuple] = []                    # (cell, price year, _Price of that year and of the one before, last_cents where the
        #                                                 step from it is the plan's, the cell's money)
        self.mix: dict[str, Counter] = {}
        for row in self.rows:
            for code, part, place in sorted(row.cells):
                self._look()
                self._rows_of(row, code, part, place)

    def _clinicians(self) -> None:
        """Who billed the lines whose remittance names no person: nobody, or the practice's own number, which some payers send with
        every clinician's name (activity.identify_people tells the two apart, as for the Providers tab). It is the clinician the
        practice's own claim names (Detector.clinicians_sent), where detection knows their type."""
        from .activity import identify_people
        self.persons, types = set(identify_people(self.conn)[0]), self.det.provider_tier
        sent = self.det.clinicians_sent([l for l in self.lines if l.rendering_provider_npi not in self.persons]) or {}
        self.sent = {key: npi for key, npi in sent.items() if npi in self.persons and npi in types}

    def _clinician(self, l) -> str:
        """The type of a line's clinician, by detection."""
        sent = self.sent.get(l.line_key)
        return {"nonphysician": "pa_np", "physician": "physician"}.get(self.det.provider_tier[sent] if sent else l.provider_tier, "unnamed")

    def _billed_by(self, l) -> str | None:
        """The number of the clinician who billed a line: the one its remittance names, else its claim (_clinicians). None where neither names one."""
        return l.rendering_provider_npi if l.rendering_provider_npi in self.persons else self.sent.get(l.line_key)

    def _since(self, numbers: list[int], day: str) -> list[int]:
        return [i for i in numbers if self.lines[i].service_date >= day] if day else numbers

    def _share_at(self, numbers: list[int], price: int) -> float:
        """The share of some lines that were paid a price."""
        return sum(_same_price(self.per_of[i], price) for i in numbers) / len(numbers) if numbers else 0.0

    def _said(self, code: str, kind: str, numbers: list[int], listed: tuple | None) -> _Price:
        """A plan's price of a code as some of a type's lines say it, or its price list's (`listed`) where those are too few."""
        doctors = Counter(self.per_of[i] for i in numbers if self._clinician(self.lines[i]) == "physician") if kind == "physician" else None
        return self._price(code, Counter(self.per_of[i] for i in numbers), doctors, listed)

    def _price_of(self, row: _Row, code: str, part: str, place: str, kind: str, year: str, numbers: list[int],
                  paid_the_lists: Callable[[], bool | None]) -> _Price:
        """What a plan pays a type of clinician for a service in one year, by the plan's payments of it that year (`numbers`) and its price list's.
        The one reading of a year: the map's two, and any other that insurer_signs asks for. `paid_the_lists`: whether the plan was paid what
        its list pays the last time before a year (None: it never was paid for it). If not, neither the list's price nor a change of it is its."""
        listed = self._listed(row.group, year, code, part, place, kind)         # (no list has a price for the center's place)
        p = self._said(code, kind, numbers, listed)
        if numbers or paid_the_lists() is not False:
            p = self._moved_since(row, code, part, place, kind, year, numbers, listed, p, paid_the_lists)
        else:
            p = _Price("none", None, 0, None, p.listed)
        return p._replace(year_lines=len(numbers))

    def _moved_since(self, row: _Row, code: str, part: str, place: str, kind: str, year: str, numbers: list[int], listed: tuple | None,
                     whole: _Price, paid_the_lists: Callable[[], bool | None]) -> _Price:
        """The price now where it moved inside the year: read on the payments since. `whole`: as the whole year's say it, which stands
        where it did not. The plan's own payments tell a change (not a fold's: they are of several plans); so does its price list's, for
        a plan that was paid the list's price until then. But its own payments since decide, however few: where most of them are at the
        price before, or five or more say neither price, the plan did not go with its list."""
        p = whole
        for steps in self._changes(code, kind, numbers, whole.alone) if not row.fold and len(numbers) >= 2 * FEW_LINES else ():
            own = self._whole(code, self._since(numbers, steps[-1].day), steps[-1].now)
            now = self._said(code, kind, own, listed)
            if now.source == "none" and steps[-1].lines_now < FEW_LINES:        # (three or four, and second procedures at half of them)
                now = _Price("few", steps[-1].now, len(own), self._share_at(own, steps[-1].now), now.listed)
            if now.cents and _same_price(now.cents, steps[-1].now):
                p = now._replace(moves=steps)
                break
        theirs = self.list_moves.get(((row.group, year, code, place, part), kind))
        if not theirs:
            return p
        step = theirs.move
        if step.day <= p.since:     # (the plan's own payments tell what became of it since: it went with the list if one of its changes is the same)
            same = next((m for m in p.moves if m.day >= step.day and _same_price(m.before, step.before) and _same_price(m.now, step.now)), None)
            return p._replace(with_list=(same.day, step.day[:7])) if same else p
        earlier = [i for i in self._since(numbers, p.since) if self.lines[i].service_date < step.day]
        before = self._whole(code, earlier, step.before)
        own = self._whole(code, self._since(numbers, step.day), step.now)
        late = full_rate(Counter(self.per_of[i] for i in own), halves=is_surgical(code))
        if before and self._share_at(before, step.before) < HALF or self._share_at(own, step.before) >= PRICE_SHARE or late and late["n"] >= FEW_LINES \
                and not (late["share"] >= PRICE_SHARE and _same_price(late["mode"], step.now)):
            return p
        if not earlier and not paid_the_lists():
            return p            # (all its payments of the year are since, and nothing says that it was ever paid the old price)
        now, told = self._said(code, kind, own, listed), [m._replace(lines_now=len(before)) if m is p.moves[-1] else m for m in p.moves]
        return now._replace(moves=(*told, step._replace(now=now.cents, lines_before=len(before), lines_now=len(own))), with_list=(step.day, step.day[:7]))

    def _rows_of(self, row: _Row, code: str, part: str, place: str) -> None:
        """The rows of one code as a plan was billed it: one for each type of clinician with a line imap_lines holds."""
        from .insurer_moves import Move
        lines, by_clinician = self.lines, place != "center" and professional_service(code)
        kinds = ("physician", "pa_np") if by_clinician else ("any",)
        of: dict[str, list[int]] = {kind: [] for kind in CLINICIANS}
        read_on: dict[tuple, list[int]] = defaultdict(list)         # (type, year of service) -> the lines its price is read on
        for i in row.cells[code, part, place]:
            kind = self._clinician(lines[i]) if by_clinician else "any"
            of[kind].append(i)
            if self.per_of[i] and row.priced:
                # (a line that names no clinician of a known type counts toward the physicians' price, as in detection)
                read_on["physician" if kind == "unnamed" else kind, lines[i].year].append(i)
        made: dict[tuple, _Price] = {}

        def price(kind: str, year: str) -> _Price:
            if (kind, year) not in made:
                made[kind, year] = self._price_of(row, code, part, place, kind, year, read_on.get((kind, year), []), lambda: was_the_lists(kind, year))
            return made[kind, year]

        def was_the_lists(kind: str, year: str) -> bool | None:
            """Whether the plan's own payments said what its price list paid, the last time before a year that there were any; None where
            there never were. Each January a list has the new year's price before most plans on it have a payment of that year: one that
            was paid less than the list goes on being so, for all anyone knows."""
            last = max((y for k, y in read_on if k == kind and y < year), default=None)
            p = price(kind, last) if last else None
            return None if p is None else None not in (p.cents, p.listed) and _same_price(p.cents, p.listed)

        def newest(kind: str) -> tuple[str | None, _Price]:
            """The newest year of service, or the one before it where the newest has too few payments and that one has more. (Where
            that one's agree on no price, the newest year's few that do say more: each January most rows are at that point.)"""
            tried = [(year, price(kind, year)) for year in self.years]
            if tried and tried[0][1].moves:         # (also with too few payments since: last year's price is not what it pays now)
                return tried[0]
            if tried and tried[0][1].source == "few":           # (what its price list paid in a year without a payment of the plan's was never its price)
                tried = [of for of in tried if of[1].source != "list" or of[1].year_lines]
            for enough, of in ((("plan", "list", "differ"), tried[:1]), (("plan", "list"), tried), (("few",), tried), (("differ",), tried)):
                for year, p in of:
                    if p.source in enough:
                        return year, p
            return None, tried[0][1] if tried else _Price("none", None, 0, None, None)
        unnamed, of["unnamed"] = of["unnamed"], []
        for i in unnamed:       # each joins the row whose price it was paid in its year of service
            paid = [kind for kind in kinds if (at := price(kind, lines[i].year).on(lines[i].service_date)) and _same_price(self._per(i), at)]
            of[paid[0] if paid else "unnamed"].append(i)
        for kind, numbers in of.items():
            behind = [i for i in numbers if self._kept(lines[i])]
            if not behind:
                continue
            if kind == "unnamed":       # counted, never compared
                there = sum(1 for i in behind if self.per_of[i] and row.priced and lines[i].year == self.years[0]) if self.years else 0
                year, now = None, _Price("none", None, there, None, None)
            else:
                year, now = newest(kind)
            before = price(kind, _year_before(year)) if year else None
            # last year's price only where it was read the same way: the two ways side by side would show a cut that never was
            # (and the list's only where it was the plan's price then)
            last = None if not before else before.cents if now.own and before.own else \
                before.listed if now.source == "list" and was_the_lists(kind, year) is not False else None
            same: bool | None = True            # (what the plan's own payments since say of the step from it)
            if last and now.own and now.cents:
                step = Move(f"{year}-01-01", last, now.moves[0].before if now.moves else now.cents, 0, 0)
                same = self._same_clinicians(code, [*read_on[kind, _year_before(year)], *read_on[kind, year]], step, now.moves[0].day if now.moves else "9")
                last = None if same is False else last          # (other clinicians' price beside it would show such a cut too)
            money = [i for i in behind if self.money[i]]
            figures = [0] * 5
            for i in money:
                for at, n in enumerate((1, *self._cents(lines[i]))):
                    figures[at] += n
            row.in_rows = [a + b for a, b in zip(row.in_rows, figures)]
            _n, charged, allowed, *paid = figures
            older = sum(self._cents(lines[i])[1] for i in money if lines[i].year < year) if year else 0
            earlier: Counter = Counter()        # (whether of the price's own year, the price on its day) -> what services before a change were allowed
            for i in money if now.cents else ():
                p = now if lines[i].year == year else before if last and lines[i].year == _year_before(year) else None
                if p and (lines[i].service_date or "") < p.since:
                    earlier[p is now, p.on(lines[i].service_date)] += self._cents(lines[i])[1]
            # (year_older_cents is turned into the price now from last year's price, so of those lines only the rest is missing)
            to_now = sum(rounded(cents * now.cents, was) - (cents if own_year else rounded(cents * now.cents, last)) for (own_year, was), cents in earlier.items())
            *fees, by_year = self._medicare(row, code, part, place, kind, year, money or behind) if year else (None,) * 5
            # enough people behind the row are not enough: one of them can have made all the payments its price was read on, and then
            # the price is what one person was paid for. Those payments are the plan's own, or its price list's
            patients = {self.who[i] for i in behind if self._in_year(lines[i])} - {0} or {self.who[i] for i in behind} - {0}
            behind_it = [] if now.source == "list" else self._since(read_on.get((kind, year), []), now.since)
            whose = self._people_on(row.group, year, code, part, place, kind) if now.source == "list" else \
                {self.who[i] for i in (self._whole(code, behind_it, now.cents) if now.moves and now.cents else behind_it)
                 if not (now.alone and self._clinician(lines[i]) == "unnamed")} - {0}
            few = len(patients) < MIN_PATIENTS or now.cents is not None and len(whose) < MIN_PATIENTS
            self.behind.append((row.priced, array("i", behind)))
            self.cells.append((
                len(self.behind), row.plan_id, code, part, place, kind, group_of(code), len(money), sum(self._units(lines[i]) for i in money),
                charged, allowed, older, *paid, year, now.cents, now.source, now.lines, round(now.share, 4) if now.share else None,
                now.listed if year else None, last, before.listed if before else None, *fees, int(few), json.dumps(by_year or {}),
                now.since[:7] or None, now.moves[-1].before if now.moves else None, to_now))
            if now.cents:
                # (the step from last year's price is told as the plan's own only where it is no other clinician's price, nor one that was
                # its price list's alone, from before the plan's first payment)
                told = self._moved_for(kind, same) and was_the_lists(kind, year) is not None
                self.moved.append((len(self.behind), year, now, before, last if told else None, {
                    "year_allowed_cents": allowed, "year_older_cents": older, "last_cents": last, "price_cents": now.cents,
                    "year_moved_cents": to_now}))

    def _units(self, l) -> int:
        """The units a line's payment pays, by detection, whole: a count no service has is a misread one and counts once, as
        detection reads it. A drug's or a skin substitute's are doses, so any whole count is."""
        units, code = self.det.paid_units_of(l), code_alone(l.procedure_code)
        if codes.DRUG_RE.match(code) or codes.SKIN_SUBSTITUTE_RE.match(code):
            return max(round(units), 1)
        return int(units) if 1 <= units <= MAX_UNITS and units == int(units) else 1

    def _per(self, i: int) -> int:
        """What a line was allowed for one unit."""
        l = self.lines[i]
        return self.per_of[i] or rounded(l.allowed_cents, self._units(l))

    def _states(self, numbers: Iterable[int]) -> Counter:
        """How many lines were seen in each state (Detector._fee_state: the office's, else the one the payer's own name gives)."""
        lines = (self.lines[i] for i in numbers)
        return Counter(st for l in lines if (st := self.det._fee_state(l, l.payer_group, l.rate_base)) in STATE_NAMES)

    def _medicare(self, row: _Row, code: str, part: str, place: str, kind: str, year: str, numbers: list[int]) -> tuple:
        """Medicare's fee for one unit in a price's year, the year before and the year after, where it is from, and every year's published
        one for a physician ({year: cents}: imap_cells.medicare_years). Each state's own, by how many of the row's lines were seen there. A
        line no one places takes the mix of the others: the row's, its plan's where the row has none, the practice's where the plan has
        none. Where no fee is published (a part of a service, some codes, a year before the table begins), what Medicare paid the practice
        for it (det.medicare_yard)."""
        if place == "center":
            return (None,) * 5
        seen = self._states(numbers)
        for key, of in ((row.plan_id, [row]), (NO_PLAN, self.rows)):
            if not seen:
                if key not in self.mix:
                    self.mix[key] = self._states(i for r in of for cell in r.cells.values() for i in cell)
                seen = self.mix[key]

        def cut(cents: int) -> int:
            return rounded(cents * round(100 * PA_NP_SHARE), 100) if kind == "pa_np" else cents

        def published(y: str, cut=cut) -> int | None:
            fees = {st: mpfs.medicare_amount(y, st, code, facility=place == "facility") for st in seen}
            if part or not seen or not all(fees.values()):
                return None
            return rounded(sum(n * cut(fees[st]) for st, n in seen.items()), sum(seen.values()))
        by_year = {y: fee for y in mpfs.MPFS_YEARS if (fee := published(y, cut=int))}

        def paid(y: str) -> int | None:
            cents = self.det.medicare_yard.get((y, code, place, part))
            return cut(cents) if cents else None
        for source, fee in (("published", published), ("paid", paid)):
            now = fee(year)
            if now:
                return now, fee(_year_before(year)), published(f"{int(year) + 1:04d}") if source == "published" else None, source, by_year
        return *(None,) * 4, by_year

    # ---------------------------------------------------------------------------------------------------- the items and the checks
    def _items(self) -> None:
        """The short payments on the worklist, each on the plan of its line, or, for a review of several claims, on the plan most
        of its lines have; and the contract questions, each under the price list it was made for."""
        from .archive import CLOSED_STATES
        cols = ("finding_id", "signal", "payer_group", "procedure_code", "line_key", "evidence", "work_state")
        found = [dict(zip(cols, r)) for r in self.conn.execute(
            f"""SELECT {', '.join(cols)} FROM findings
                WHERE COALESCE(stale, 0) = 0 AND signal IN ({', '.join('?' * len(ITEM_SIGNALS + CONTRACT_SIGNALS))}) ORDER BY finding_id""",
            ITEM_SIGNALS + CONTRACT_SIGNALS)]
        keys = {f["finding_id"]: {f["line_key"]} if f["line_key"] else _rate_line_keys(f) for f in found if f["signal"] in ITEM_SIGNALS}
        asked = set().union(*keys.values())
        row_of = {l.line_key: self.row_of[l.iprod] for l in self.lines if l.line_key in asked}
        self.items, self.items_left, self.questions_left = [], 0, 0
        for f in found:
            fid, code, signal = f["finding_id"], f["procedure_code"], f["signal"]
            if fid not in keys:
                if f["payer_group"] in self.lists:
                    self.items.append((fid, None, self.lists[f["payer_group"]], code, signal))
                else:
                    self.questions_left += 1
                continue
            rows = Counter(row_of[key] for key in keys[fid] if key in row_of)
            if not rows:        # (none of its lines is one the run read: counted while it asks for work, never put on a plan by a guess)
                self.items_left += f["work_state"] not in CLOSED_STATES
                continue
            row = min(rows, key=lambda r: (-rows[r], r.plan_id))
            self.items.append((fid, row.plan_id, self.lists.get(row.group), code, signal))

    def _check(self) -> None:
        """The build's own checks. The first and the third have to hold, or nothing is saved."""
        # 1: every line of the store once, by a count of the store itself: those that stand, the ones whose remittance or claim is
        # not on file among them, and the first copies of a remittance sent twice
        held = {kind: (n, paid) for kind, n, paid in self.conn.execute(
            """SELECT CASE WHEN t.superseded <> 0 THEN 'copy' WHEN t.superseded IS NULL OR c.claim_key IS NULL THEN 'orphan' ELSE 'read' END,
                      COUNT(*), COALESCE(SUM(l.paid_cents), 0)
               FROM lines l LEFT JOIN transactions t ON t.transaction_key = l.transaction_key LEFT JOIN claims c ON c.claim_key = l.claim_key
               GROUP BY 1""")}
        if "orphan" in held:
            self.too_small.uses["orphan"] = [*held["orphan"], *self._orphans()]
        rows = [*self.rows, self.too_small]
        self.stand = tuple(sum(f[at] for row in rows for f in row.uses.values()) for at in (0, 1))
        self.copies = held.get("copy", (0, 0))
        every = tuple(self.conn.execute("SELECT COUNT(*), COALESCE(SUM(paid_cents), 0) FROM lines").fetchone())
        if (self.stand[0] + self.copies[0], self.stand[1] + self.copies[1]) != every:
            raise WrongTotal(f"lines and cents: {self.stand} standing and {self.copies} sent twice, of {every}")
        # (what a claim was paid beside its lines, or taken off at the claim itself, below zero: no line says it. A claim stored
        # before the store kept the difference has the two totals it is made of)
        beyond, n, paid = self.conn.execute(
            """SELECT COALESCE(SUM(beyond), 0), COUNT(NULLIF(beyond, 0)), COALESCE(SUM(paid_cents), 0) FROM (
                 SELECT c.paid_cents, COALESCE(c.claim_paid_minus_lines_cents, COALESCE(c.paid_cents, 0) - COALESCE(c.line_paid_total_cents, 0)) beyond
                 FROM claims c JOIN transactions t ON t.transaction_key = c.transaction_key WHERE t.superseded = 0)""").fetchone()
        self.beyond = beyond, n
        if held.get("read", (0, 0))[1] + beyond != paid:
            raise WrongTotal(f"claims: {held.get('read', (0, 0))[1]} cents on lines and {beyond} beside them, of {paid}")
        # 2: the lines a price is read on are the ones detection read it on, in every year the archive took nothing of
        read = {key: [sum(cnt.values()), sum(per * n for per, n in cnt.items())] for key, cnt in self.det.yard_obs.items()}
        prices = sum(max(abs(a[0] - b[0]), int(a != b)) for key in {**read, **self.counted} if key[1] not in self.locked
                     for a, b in [(read.get(key, [0, 0]), self.counted.get(key, [0, 0]))])
        # 3: the code rows add up to their plans
        for row in self.rows:
            plan = [sum(figures[at] for use, figures in row.uses.items() if use in YEAR_USES) for at in range(2, 7)]
            if row.in_rows != plan:
                raise WrongTotal(f"rows and plans: {row.in_rows[0]} lines in the rows, {plan[0]} in the plan")
        # 4: every short payment is on one plan (a contract question is not: it is its price list's)
        self.checks = [{"name": "lines and cents", "missed": 0}, {"name": "lines behind prices", "missed": prices},
                       {"name": "rows and plans", "missed": 0}, {"name": "items on a plan", "missed": self.items_left}]

    def _orphans(self) -> tuple[int, int, int, int, int]:
        """What the lines whose remittance or claim is not on file add to the year, by the payment date they carry themselves."""
        where = """FROM lines l LEFT JOIN transactions t ON t.transaction_key = l.transaction_key LEFT JOIN claims c ON c.claim_key = l.claim_key
                   WHERE (t.superseded IS NULL OR t.superseded = 0 AND c.claim_key IS NULL)
                     AND substr(COALESCE(l.payment_date, t.payment_date), 1, 7) BETWEEN ? AND ?"""
        months = (self.first, self.last)
        n, *cents = self.conn.execute(f"""SELECT COUNT(*), COALESCE(SUM(l.charge_cents), 0), COALESCE(SUM(l.allowed_cents), 0),
                                                 COALESCE(SUM(l.paid_cents), 0) {where}""", months).fetchone()
        patient = self.conn.execute(f"""SELECT COALESCE(SUM(amount_cents), 0) FROM adjustments
                                        WHERE group_code = 'PR' AND line_key IN (SELECT l.line_key {where})""", months).fetchone()[0]
        return n, *cents, patient

    def _make_parts(self) -> None:
        """What the parts with a file of their own (BESIDE) make of this build: {table: its rows}, each whole before anything is written. One
        that fails costs only itself."""
        self.part_rows: dict[str, list[tuple]] = {}
        self.parts: dict[str, str] = {}
        for name, part in beside().items():
            self._look()
            try:
                made = {table: list(rows) for table, rows in part.work(self).items()}
                if not set(made) <= set(part.TABLES):
                    raise WrongTotal(f"{name} filled a table that is not its own")
                failed = ""
            except TooSlow:
                raise
            except Exception as exc:
                runlog.caught(exc, f"{STEP}.{name}")
                made, failed = {}, type(exc).__name__
            self.part_rows |= {table: made.get(table, []) for table in part.TABLES}
            self.parts[name] = failed

    # ----------------------------------------------------------------------------------------------------------------- the writing
    def _plan_rows(self) -> Iterator[tuple]:
        for row in self.rows:
            product, stays = self.face[row.plans[0]], None
            insurer, lob = product.family if row.fold != "all" else None, product.lob if row.fold in ("", "list", "lob") else None
            # an insurer's small plans of several lines of business are of one kind where all of them are: "Raise the rates" goes by it
            kinds = {insurer_key.KIND_OF_LOB.get(self.face[p].lob) for p in row.plans} if insurer else set()
            if row.fold:
                name = short = FOLDS[row.fold].format(insurer=insurer, lob=insurer_key.LOB_WORDS.get(lob, "")).rstrip(", ")
            else:
                # the employer group is in the name only where prices of its own are what makes the plan
                key = self._split_key(product, row.plans[0][4])
                p = product._replace(filed_as=None, employer_label=product.employer_label if key and key[0] == "g" else None)
                name, short = insurer_key.display_label(p, self.salt), insurer_key.display_label(p, short=True)
                stays = plan_key(self.key, *row.plans[0][:4], self.det._split_group(row.plans[0][4])[0], p.employer_label)
            names = sorted((-len(who), said) for said, who in row.names.items() if said and len(who) >= MIN_PATIENTS)
            months = sorted(row.months & self.paid_months)
            yield (row.plan_id, insurer_id(self.key, insurer) if insurer else None, insurer or FOLDS["all"], lob, kinds.pop() if len(kinds) == 1 else None,
                   max(sorted(row.can), key=row.can.get), None if row.fold else product.ptype, name, short,
                   json.dumps([said for _n, said in names[:PAYER_NAMES_MAX]]), self.lists.get(row.group), row.fold,
                   len(row.plans) if row.fold else 0, row.patients, *((months[0], months[-1]) if months else (None, None)), stays)

    def _beside_another(self) -> set[int]:
        """The lines of a procedure that insurers rank (detect.is_surgical: the second of a day is paid at about half) whose patient the same
        insurer allowed another one that day. A price is read on the first procedure of each claim (surg_rank), and a second one can stand on a
        claim of its own: another clinician's, or the repair after the excision. So its amount can be half with nothing on the claim to say
        why, and whoever holds one payment to a price has to ask here first. Another one is another service: of another bill, another code, or
        listed twice on one claim. A second answer to the same service is none, nor is one the insurer refused (also where it says what it would
        have allowed) or took back, nor one it has answered again since. The surgery center's own claims are a day of their own: they are for the
        room of the same procedures."""
        from .ema_reports import is_facility_claim
        days: dict[tuple, list[int]] = defaultdict(list)
        for i, l in self._numbered(self.lines):
            if self.who[i] and l.service_date and is_surgical(l.procedure_code):
                days[self.who[i], self.products[l.iprod].family, l.service_date, is_facility_claim(l.patient_control_number)].append(i)
        out: set[int] = set()
        counts = {n for n, use in enumerate(USES) if use in YEAR_USES}
        for of in days.values():
            if len(of) < 2:
                continue
            allowed: dict[tuple, Counter] = defaultdict(Counter)        # {service: {claim: the lines of it that stand}}
            service = {i: (bill_of(self.lines[i].patient_control_number), self.lines[i].procedure_code) for i in of}
            for i in of:
                if self.use_of[i] in counts:
                    allowed[service[i]][self.lines[i].claim_key] += 1
            done = {k: max(claims.values()) for k, claims in allowed.items()}
            out.update(i for i in of if sum(done.values()) - (service[i] in done) > 0)
        return out

    def _line_rows(self) -> Iterator[tuple]:
        """imap_lines in the order of its key, which is the order the table is kept in. The offices are numbered on the way."""
        det, beside = self.det, self.beside
        self.offices: dict[str, int] = {}
        for cell, (priced, behind) in enumerate(self.behind, 1):
            self._look()
            for year, per, key, i in sorted((self.lines[i].year, self._per(i), self.lines[i].line_key, i) for i in behind):
                l = self.lines[i]
                office = det.claim_location.get(l.patient_control_number or "")
                yield (cell, year, per, key, int(priced and self.per_of[i] > 0),
                       self._billed_by(l),
                       self.offices.setdefault(office, len(self.offices) + 1) if office else None, l.service_date, self._units(l), l.charge_cents,
                       int(i in beside))

    def _write(self) -> None:
        """Replaces every table and the build's own record in one transaction: a reader sees the last map or this one, whole."""
        conn, det = self.conn, self.det
        conn.execute("BEGIN IMMEDIATE")
        ensure_schema(conn)

        def fill(table: str, rows: Iterable[tuple]) -> None:
            conn.execute(f"DELETE FROM {table}")
            width = len(conn.execute(f"PRAGMA table_info({table})").fetchall())
            conn.executemany(f"INSERT INTO {table} VALUES ({', '.join('?' * width)})", rows)
        fill("imap_plans", self._plan_rows())
        fill("imap_uses", ((row.plan_id, use, *figures) for row in [*self.rows, self.too_small] for use, figures in row.uses.items()))
        fill("imap_lists", self.list_rows)
        fill("imap_list_prices", self.price_rows)
        fill("imap_cells", self.cells)
        fill("imap_lines", self._line_rows())
        # an office's state is the one its Medicare payments show, never the one an 837 states: that one is not the map's to keep
        det._office_state({})
        fill("imap_offices", ((n, name, det._day_state[1].get(name)) for name, n in self.offices.items()))
        fill("imap_items", self.items)
        for name, part in beside().items():
            # (a row the store refuses, its key twice or a column too many, costs its own part and not the map)
            conn.execute("SAVEPOINT part")
            try:
                for table in part.TABLES:
                    fill(table, self.part_rows[table])
            except Exception as exc:
                runlog.caught(exc, f"{STEP}.{name}")
                conn.execute("ROLLBACK TO part")
                for table in part.TABLES:
                    fill(table, ())
                self.parts[name] = type(exc).__name__
            conn.execute("RELEASE part")
        _record(conn, INFO_KEY, {
            "version": VERSION, "detect_version": DETECT_VERSION, "run_id": det.run_id, "built_at": _now(), "months": self.months,
            "price_year": self.years[0] if self.years else None, "newest_payment": self.newest_payment, "lines": self.stand[0],
            "paid_cents": self.stand[1], "copies_lines": self.copies[0], "copies_paid_cents": self.copies[1],
            "claims_beyond_n": self.beyond[1], "claims_beyond_cents": self.beyond[0], "plans": len(self.rows), "cells": len(self.cells),
            "checks": self.checks, "parts": self.parts, "seconds": round(time.monotonic() - self.started)})
        conn.execute("DELETE FROM meta WHERE key = ?", (ERROR_KEY,))
        conn.commit()


# ------------------------------------------------------------------------------------------------------ the shapes of the answers
# One unit for each kind of figure, everywhere: money is whole cents; a share, a percent or a change is a fraction with four
# decimals (0.8 is 80 percent, a change of -0.05 is 5 percent down), never a percent number. Only the request's own `pct` is one
# (?pct=110). A figure worked out from others is rounded once, row by row (rounded), and every total adds the rounded rows; a
# percent is what the rows allowed over that plus their gain, so the percent and the gain can never disagree.
#
# The requests, all GET, refused as the Providers tab's are ({"detail": sentence}: 403, 429 or 503, never 401):
#   /api/insurers         against, pct, with, show                                       ListAnswer
#   /api/insurers/plan    plan, against, pct, with                                       PlanAnswer
#   /api/insurers/code    code, part, place, clinician                                   CodeAnswer
#   /api/insurers/who     plan, code, part, place, year                                  WhoAnswer
#   /api/insurers/lines   plan, code, part, place, clinician, year, amount, who, office, page       LinesAnswer
#   /api/insurers/sheet   plan or insurer                                                SheetAnswer (against Medicare's fee, 100 percent)
# What is left out: against is medicare, pct 100, show negotiable, part '', place office, year the price's own (the newest where
# types of clinician differ), page 1. Code without a clinician, a place or a part answers for the first of its choices that fits;
# lines without a clinician, an amount, a who or an office answers for all of them.
# against: medicare (with pct) | others | plan (with=<plan id>) | contract. show, part, place and clinician: a key of their table above.
# amount: per_cents, as an answer gave it. who: WhoRow.who. office: a name of WhoAnswer.offices; office= (sent empty) is the
# office not known. A plan or an insurer that is not on file is a 404 with UNKNOWN_PLAN. A value that is no choice, and a request
# without its plan, code or with, is a 400 with NO_CHOICE: take every value as text and check it, since FastAPI's own 422 has a
# list in `detail`. A code (or a way to bill it) the practice never billed is an answer with empty lists, for what was asked: left
# out, its clinician is then a physician, or 'any' where the price is not the clinician's (detect.professional_service).
#
# Below: a field, its type ('?': it may be null), what it is and when it is null. Types: flag; text; count (a whole number, 0
# or more); number (a whole number, below 0 too); cents (whole, below 0 too); share (a fraction, four decimals); id (12 hex
# characters, above); year '2026', month '2026-11', day '2026-11-05', time (UTC, ISO); a key of CHOICES (one of its values);
# another shape; [x] a list of x, empty and never null. "Shape + Other" holds Other's fields too.
_SHAPES = """
Answer: what every answer carries
  ready               flag        false: nothing to read. Then message says why, the rest of these fields are null and no other is sent
  message             text?       the sentence to show on top: why there is nothing, or that the figures are behind
  built_at            time?       when the map was made
  months              Months?     the months of payments behind every figure of "the year": units, allowed, percent and gain
  price_year          year?       the newest year of service on file: a price is read in it, or in the one before where it is too new
  behind              Behind?     null when the newest analysis made this map
  against             Against?    what the percents and gains compare with; null where an answer has none (who, lines)
Months: full months of payments, both included
  from                month
  to                  month
  n                   count       12, or fewer where the file is shorter: the year's figures are then for those months, never scaled up
Behind: a newer analysis is not in the map
  map_run             text        the run the map was made by
  newest_run          text        the newest run
Against: the comparison
  kind                against
  pct                 share?      of Medicare's fee: 1.0 for 100 percent; null for the others
  plan_id             id?         the plan compared with; null for the others
  words               text        as a heading names it: "Medicare's fee", "110% of Medicare's fee", "your other insurers", a plan's name,
                                  "your contract"
Money: a plan's or an insurer's year
    Against "contract" the fields from compared_cents to at_charge_n are of a check, not of an estimate (contracts.py), but for others_* and
    the two on last year: each payment for a service inside a contract's dates, LINES_MONTHS back at most, beside the fee agreed. compared_* is
    what was checked, drugs, skin substitutes and radiation too (compared_lines: the payments, older than the months too); pct is what they were
    allowed of what was agreed, and no HALF holds it back; gain_cents and below_cents are both the money the short ones are short, whatever
    `negotiable` says (it is owed, not asked for); above_cents is what those over it are above it, below zero and in no sum with the gain
  year_allowed_cents  cents       allowed, all groups: the insurer's part and the patient's
  year_paid_cents     cents       the insurer's own part of it
  no_allowed_cents    cents       paid in the months on lines that give no allowed amount: in no other figure
  share               share       of what all the practice's insurers allowed in the months
  compared_cents      cents       of its services: allowed on the rows whose price could be compared (an insurer: of its plans with a pct)
  compared_share      share?      compared_cents of what all its services were allowed; null when it had none
  compared_codes      count       how many codes the rows behind pct are; 0 with no pct
  compared_code       text?       the code, where that is one
  compared_lines      count       the months' payments on those rows; 0 with no pct
  pct                 share?      those rows at their prices now, of the same services at the comparison price; null under HALF compared
  others_pct          share?      the same against the middle of the other insurers of its kind; null under HALF compared that way
  others_n            count?      how many other insurers stand behind it, on the row with the most; null with others_pct
  change              share?      since last year, on the rows with a price in both years; null where they make under HALF of its services
  medicare_change     share?      what Medicare's fee did on those same rows; null with change
  gain_cents          cents?      what the year's services would allow at the comparison price, less what they do at the prices now (money
                                  allowed at last year's price is turned into this year's first, imap_cells.year_older_cents); null with
                                  pct, and where the price is not the practice's to negotiate
  below_cents         cents?      the rows where it pays less, 0 or more
  above_cents         cents?      the rows where it pays more, 0 or less: the two add up to gain_cents
  insurer_part_cents  cents?      the insurer's part of gain_cents, by what it paid of the rows compared
  at_charge_n         count       of the rows compared, those held to the practice's own charge, since it is the lower (CodeRow.at_charge);
                                  0 with no pct
  open_n              count       short payments in Work now
  open_cents          cents       what they are short
  waiting_n           count       short payments that wait for an answer
  note                text?       one of NOTES: why there is no percent, or no gain; an insurer's: its plans', where all have the same
PlanRow + Money: a plan, or a fold of small ones
  plan_id             id
  insurer_id          id?         null for a fold of several insurers
  name                text        as every page of the map shows it: the practice's own name for it first, where it has given one
  own_name            text?       that name (insurer_names); null without one
  app_name            text        what the app calls it, whatever the practice does: the sheet for an insurer prints this one
  insurer             text        the company; "Small insurers" for a fold of several
  lob                 lob?        its line of business; null for a fold of several
  kind                text?       insurer_key.KIND_OF_LOB's word for it, on a fold the one all its plans share; null for "Small insurers"
  negotiable          negotiable
  ptype               text?       PPO, HMO...; null for a fold, or where nothing names one
  list_id             id?         its price list; null for a fold across price lists, and in a payer group of many companies
  list_name           text?
  fold                fold        '' for a plan
  folded              count       how many plans a fold holds; 0 for a plan
  patients            count       with a line in the months (with none: on any line on file); MIN_PATIENTS or more
InsurerRow + Money: its plans shown, added up and never an average of their percents; compared_cents, pct and others_pct add
    those that have a percent (again null under HALF of all its services), the gains those that have one
  insurer_id          id?         null for "Small insurers"
  name                text
  plans               [PlanRow]   the most allowed first
ListAnswer + Answer: /api/insurers
  show                show
  lead                Lead?       null when no plan the practice can negotiate with could be compared
  insurers            [InsurerRow] those shown, the most allowed first, with their plans that were allowed or paid anything in the months
  together            Together    the rows shown, added up
  quiet               [QuietRow]  the plans on neither of the other two lists, the newest payment first: of every kind, whatever is shown
  second              [SecondRow] what second insurers paid in the months, the most first: of every kind, whatever is shown
  accounting          Accounting
Lead: where to start, of what the practice can negotiate, whatever is shown: an insurer's commercial plans together, or its Medicare
      Advantage ones, as Raise the rates adds them up; one plan of it alone where they have no percent together
  kind                lead        below: the largest gain; none: none pays under the comparison, and this one pays the least of it
  insurer             text
  payer_kind          text        commercial or medicare_advantage
  plans_n             count       the plans this adds up, of those that paid in the months
  pct                 share
  gain_cents          cents
  insurer_part_cents  cents
  at_charge_n         count       as in Money
  unread_n            count       the groups like this one that paid in the months and have no pct together: this says nothing of them
  patient_part_cents  cents       the rest of the gain
  insurer_id          id
  plan_id             id          its plan with the largest gain (kind none: the least percent), small plans together only where it has no other
  name                text
  plan_gain_cents     cents
Together: no practice gets all of this
  year_allowed_cents  cents
  share               share
  gain_cents          cents?      null when no row has one
  insurer_part_cents  cents?
  at_charge_n         count       as in Money
  open_n              count
  open_cents          cents
  waiting_n           count
QuietRow
  plan_id             id
  name                text
  patients            count
  last_month          month?      of its newest payment; null where every one is dated ahead of today's month
SecondRow
  plan_id             id
  name                text
  year_lines          count
  year_paid_cents     cents
Accounting: every line on file, once
  uses                [UseRow]    all of USES, in their order
  lines               count       they add up to this
  paid_cents          cents
  small_lines         count       of them, in plans too small to name (TOO_SMALL)
  small_paid_cents    cents
  copies_lines        count       beside them: remittances sent twice, whose first copy stands
  copies_paid_cents   cents
  claims_beyond_n     count       claims that were paid another amount than their lines add up to
  claims_beyond_cents cents       what those were paid at the claim itself and on no line, below zero where more was taken off: with
                                  the lines' paid_cents it is all the claims were paid (money moved on a check, outside
                                  its claims, is on neither)
UseRow
  use                 use
  words               text
  in_year             flag        whether its lines make the year's figures (YEAR_USES)
  lines               count       every line on file
  paid_cents          cents
  year_lines          count       of them, paid in the months
  year_charge_cents   cents
  year_allowed_cents  cents
  year_paid_cents     cents
  year_patient_cents  cents       what the remittances put on the patient
Service: one way a code is billed
  code                text
  family              text        activity.FAMILY_LABEL's words for it: the official descriptions are not ours to show
  part                part
  place               place
  clinician           clinician
CodeRow + Service: at one plan
  group               group
  units               count       paid in the months
  allowed_cents       cents       in the months
  most_money          flag        among the rows that make the first MOST_MONEY of its services money, the most allowed first
  price_cents         cents?      for one unit; null for 'differ' and 'none'
  price_from          price_from
  price_year          year?       the year of service it was read in; null for 'none'
  price_lines         count       the full-price lines it was read on (for 'list', the price list's); for 'none', those there are
  price_share         share?      of them at that amount; null with price_cents
  list_cents          cents?      its price list's own price that year; null where the list has none
  last_cents          cents?      the price the year before, at its end, read the same way; null without one
  change              share?      null with last_cents
  moved_month         month?      since this month of service it is price_cents: it moved inside price_year; null where it did not. The three
                                  above are then of the payments since. With price_from 'none' its price list's moved, and too few of its
                                  own payments since say what it is paid now
  moved_from_cents    cents?      what it was before; null with moved_month
  medicare_cents      cents?      Medicare's fee for one unit that year, by the states its lines were seen in; null where there is none
  medicare_next_cents cents?      the year after, where it is published
  medicare_from       medicare_from?
  against_cents       cents?      the comparison price it was held to, never above the practice's own average charge (nor, for that charge,
                                  under what the plan already pays); null when not compared
  pct                 share?      price_cents of against_cents
  others_cents        cents?      the middle of the other insurers of its kind; null under OTHERS_MIN of them
  others_n            count       how many have a price
  gain_cents          cents?      null when not compared, and where the price is not the practice's to negotiate
  at_charge           flag        against_cents is the practice's own charge
  few_patients        flag        fewer than MIN_PATIENTS behind it, or behind the payments its price was read on: compared on the screen
                                  and given by Ask with those words, left out of the sheet for an insurer
  amounts             Amounts?    for 'differ' only (null there too where none of the lines it was read on is on file here)
  note                text?       one of NOTES
  contract_cents      cents?      what a contract of the practice's agrees for one unit today (a clinician nobody names: the lower of the two
                                  fees); where none in force today has a fee for it, the newest fee that was in force; null without one
  contract_until      day?        the last day of such an older fee; null for today's
  contract_held_cents cents?      what the newest payment checked was held to, where that was another fee. Against "contract" this one (else
                                  contract_cents) is against_cents, held to the practice's own charge; pct, gain_cents are then of the check (Money)
  contract_lines      count       payments checked against a contract in use (contracts.py); 0 without one
  contract_under_n    count       of them, those under it by more than 1 percent
  contract_short_cents    cents   what those are short, for all their units
Amounts: what a row with no one price was paid, on its full-price lines of price_year
  n                   count       how many different amounts
  middle_from_cents   cents       the middle half lies between these two: a quarter of the lines, rounded down, left out at each end
  middle_to_cents     cents
  rows                [AmountRow] AMOUNTS_MAX at most, the most lines first, then the higher amount
AmountRow
  per_cents           cents       for one unit
  lines               count
  from                month       of service, the first and the last
  to                  month
PlanName
  plan_id             id
  name                text
PlanAnswer + Answer: /api/insurers/plan
  plan                PlanRow     as the list has it
  payer_names         [text]      the names its remittances come under
  shares_with         [PlanName]  the other plans on its price list, the most allowed first
  rows                [CodeRow]   its services: the largest gain first, then those with none, the most allowed first
  apart               [CodeRow]   drugs, skin substitutes and radiation, the most allowed first
  changes             [ChangeRow] prices that moved CHANGE_MIN or more, the most allowed first
  cut                 Cut?        an open "rate cut" alert for its insurer
  spread              Spread?     null when no price could be compared with Medicare's published fee
  items               [ItemRow]   its short payments in Work now, then waiting: the largest first, then the soonest due, then by id
  questions           [ItemRow]   its price list's contract questions: every year on file, where the gain is one year
  contracts           [PlanContract]  the practice's contracts in use that are for it, in the order their word counts, then the newest first
ContractCheck: the payments a price is read on (full price, one unit's allowed amount known), for services inside the dates, of codes the
    contract has a fee for, each against that fee or the practice's own charge where it is lower. A draft: as if it were the only one
  from                day         the first and the last day of service among them
  to                  day
  lines               count       at_n, under_n and over_n add up to it
  at_n                count       as agreed: within 1 percent (insurer_map.SAME_PRICE)
  under_n             count
  over_n              count
  short_cents         cents       what those under it are short, for all their units
  over_cents          cents       what those over it are above it
  half_n              count       not in lines: procedures done beside another that day and paid about half the plan's price, or the fee, as
                                  insurers pay a second procedure, and lines of several of one, the first paid in full and the others so
                                  (contracts.second). They say nothing of whether the contract is kept
  codes               count       the codes of the payments checked
  without_codes       count       codes the same plans paid in those days that it has no fee for
  without_cents       cents       what those were allowed
PlanContract: a contract that is for a plan, on the plan's page (PlanAnswer.contracts)
  contract_id         id
  name                text
  scope               scope
  scope_words         text
  prices_words        text
  starts              day
  ends                day?
  contract_state      contract_state   ahead, now or past: a draft is on no other page
  check               ContractCheck?  of this plan's payments alone
  elsewhere           [CheckedElsewhere]  likewise
CheckedElsewhere: payments a contract in use has a fee for too, but another one checks, since its word counts first (contracts.py): by that other
    one, the most payments first. A draft has none: it is judged as if it were the only one
  contract_id         id          the other one
  name                text
  lines               count       the payments it checks
ChangeRow + Service
  allowed_cents       cents
  price_year          year        the year of price_cents; last_cents is of the year before it
  last_cents          cents
  price_cents         cents
  change              share
  medicare_change     share?
Cut
  alert_id            text
  title               text
Spread: its prices that can be compared as shares of Medicare's published fee, each code once, at its row with the most allowed
  codes               count
  flat                share?      the middle one (the lower of two) where they are one flat share (FLAT_BAND, FLAT_CODES); null otherwise
  low                 share
  high                share
  year                year?       the year of those prices and fees; null where they are of more than one
ItemRow: as findings holds it now
  finding_id          text
  title               text
  code                text?
  state               state
  cents               cents
  due                 day?
  days_left           number?     from today, where the practice is
  past_usual          flag        open only past a limit nobody has confirmed: no day of its own is known, and it is work for now
CodeAnswer + Answer + Service: /api/insurers/code
  choices             [Choice]    how the practice bills the code, the most allowed first
  medicare            [StateFee]  Medicare's published fee in price_year for that place and type of clinician, in the states of
                                  the practice's offices, by their letters; [] where it has none
  no_state            flag        no office's state is known yet, which is then why
  rows                [AtRow]     of every kind of insurer: the lowest price first, then those with no price or no one price, the
                                  most allowed first
Choice
  part                part
  place               place
  clinician           clinician
  allowed_cents       cents
StateFee
  state               text
  cents               cents
AtRow: a price list with the plans on it; or one plan of it whose own payments show another price (SAME_PRICE) or no one price.
    With one plan its figures are the plan's own row's; with several, the list's price, and Medicare's fee by their units
  list_id             id?         null as PlanRow's is
  name                text        the price list's, or that plan's
  insurer             text
  plans               [PlanName]  the most allowed first
  units               count
  allowed_cents       cents
  price_cents         cents?      as in CodeRow, down to amounts
  price_from          price_from
  price_year          year?
  price_lines         count
  price_share         share?
  last_cents          cents?
  change              share?
  moved_month         month?      as in CodeRow; of several plans, as most of their money saw it: the month their price list's own price moved
                                  for all that went with it, a plan's own month where it moved alone; null where most of it saw no change
  moved_from_cents    cents?
  medicare_cents      cents?
  medicare_from       medicare_from?
  pct                 share?      of Medicare's fee; null for a price that is not compared
  few_patients        flag        every one of its plans' rows has it (CodeRow)
  amounts             Amounts?
WhoAnswer + Answer: /api/insurers/who: the lines a price is read on (imap_lines.priced), all types of clinician
  plan_id             id
  name                text
  code                text
  family              text
  part                part
  place               place
  year                year        of service
  years               [year]      those with lines, the newest first
  prices              Prices
  moved_month         month?      since this month they are the prices, where one moved inside the year (of several types the first). A cell's
                                  amount is then of its lines since, or, where it has none, of its last ones before (WhoCell.until)
  offices             [text]      the columns: EMA's location names, the most lines first, and '' last for the office not known
  rows                [WhoRow]    physicians, then PAs and NPs, then the rest, by name; "No clinician named" last
  amounts             [AmountRow] as in Amounts
Prices: the plan's price that year for each type of clinician, as its code rows have it; null without one that is compared
  physician           cents?
  pa_np               cents?
  any                 cents?
WhoRow
  who                 text        the Providers tab's own id (provider_roster.provider_id); 'unattributed' for no clinician named
  name                text
  clinician           clinician?  physician or pa_np; null where nothing tells
  cells               [WhoCell?]  one for each of offices; null where the clinician has no line there
WhoCell: that clinician's lines at that office
  per_cents           cents       the amount most of them were allowed for one unit (of two as common, the higher), without those paid about
                                  half as a second procedure of the day, unless there are no others
  lines               count       at that amount
  all_lines           count
  under_cents         cents?      how far that is under price_cents; null unless detect.short_enough, and where all were second procedures
  finding_id          text?       the item open for one of them, the first as PlanAnswer.items sorts them
  why                 text?       why it is no item, where detection says
  until               month?      its lines are all of before this month, when the price of their time ended; null where it has any since the
                                  plan's price last moved in the year, or the price did not
  price_cents         cents?      what it is held to: the plan's price for the clinician's type, with `until` the one before that month
LinesAnswer + Answer: /api/insurers/lines, on screen only: the lines a price is read on, so that they count as WhoAnswer's do
  plan_id             id
  name                text
  code                text
  family              text
  part                part
  place               place
  clinician           clinician?  null: every type
  year                year        of service
  per_cents           cents?      null: every amount
  who                 text?       null: everyone
  who_name            text?
  office              text?       null: every office; '': the office not known
  lines               count       all of them
  archived            count       of them, moved out by the archive: counted, not listed
  page                count       from 1
  pages               count
  rows                [LineRow]   LINES_PAGE a page, the newest service first, then by bill
LineRow
  bill                text        what openClaim takes; it goes in the X-Claim header, never in an address
  service_date        day?
  payment_date        day?        of its remittance
  clinician           text        a name; '' for none
  office              text        '' where it is not known
  units               count
  charge_cents        cents
  allowed_cents       cents
  paid_cents          cents
  patient_cents       cents
  per_cents           cents
SheetAnswer + Answer: /api/insurers/sheet, services only, from prices that may be printed (COMPARED_FROM, not few_patients)
  title               text        the plan's short name, or the insurer's
  insurer             text
  practice            text?       appeals.PRACTICE's name; null where it is not set (it is then '[practice name]')
  printed             day         today, where the practice is
  patients            count?      of the one plan in its parts; null for several, since a person can be on two of them
  parts               [SheetPart] one for each price list with a price to print, the most allowed first
SheetPart
  list_name           text
  plans               [text]      the plans it is for, the most allowed first; one whose name holds a '#' by its short name
  hand                Hand        the half to hand over
  own                 Own         the half for the practice only
Hand: for a plan, its own rows; for an insurer, its plans at one price in one row, as in AtRow
  rows                [SheetRow]  the most allowed first
  allowed_cents       cents       what those rows allowed
  pct                 share?      the prices now of Medicare's fee, on those that have one; the fee itself, also where the practice charges less
                                  (the plan's page stops at the charge), so that the insurer can work it out from the sheet
SheetRow + Service
  plan                text?       for a plan whose own payments show another price than the list's; null for the others together
  units               count
  price_cents         cents
  price_year          year
  medicare_cents      cents?
  medicare_from       medicare_from?
  pct                 share?
  medicare_next_cents cents?
  last_cents          cents?
  change              share?
Own: the gains are the plans' own rows', as their page has them; top and above are empty where the price is not to negotiate
  top                 [OwnRow]    the SHEET_TOP rows worth the most at Medicare's fee
  at                  [AtPct]     for each of SHEET_PCTS
  above               [OwnRow]    the rows that already pay more than Medicare's fee, the most first
  open_n              count
  open_cents          cents
OwnRow + Service
  plan                text?
  gain_cents          cents
  others_cents        cents?
  others_n            count
AtPct
  pct                 share
  gain_cents          cents?      what the codes of `hand` would bring at that percent, those above it taken off, also of a plan with no
                                  percent of its own; null where the price is not to negotiate
  at_charge_n         count       of those codes, the plans' rows held to the practice's own charge at that percent
Refusal: a 400, 403, 404, 429 or 503
  detail              text
Check: one of the build's own checks
  name                text
  missed              count       0 when it holds
Info: the meta row imap:info
  version             text        VERSION
  detect_version      text
  run_id              text        detection_runs.run_id of the run it was made by
  built_at            time
  months              Months?     null for a store with no full month
  price_year          year?
  newest_payment      day?        the day the feed reaches (detect.feed_date)
  lines               count       that stand: imap_uses adds up to them
  paid_cents          cents
  copies_lines        count
  copies_paid_cents   cents
  claims_beyond_n     count       of the remittances that stand: paid at the claim itself, on no line (see Accounting)
  claims_beyond_cents cents
  plans               count
  cells               count
  checks              [Check]
  parts               PartsMade
  seconds             count
PartsMade: what became of each part with a file of its own (BESIDE): the error's type where it failed, else ''
  insurer_moves       text
  insurer_signs       text
  insurer_center      text
Failed: the meta row imap:error
  version             text        VERSION
  type                text        the exception's type name, never its message; CUT_OFF from the start of a build to its end
  at                  time
"""


def read_shapes(text: str, known: dict | None = None) -> dict[str, dict[str, tuple[str, bool, str]]]:
    """The shapes a text writes down, as SHAPES has them. A shape of another file's text may build on those of `known`."""
    shapes: dict[str, dict[str, tuple[str, bool, str]]] = {}
    fields: dict[str, tuple[str, bool, str]] = {}
    last = ""
    for row in filter(None, text.split("\n")):
        if not row.startswith(" "):
            name, *more = row.partition(":")[0].split(" + ")
            fields, last = {k: v for other in more for k, v in {**(known or {}), **shapes}[other].items()}, ""
            shapes[name] = fields
        elif row.startswith("   "):         # the words above go on: a field's, or the shape's own
            if last:
                kind, null, words = fields[last]
                fields[last] = (kind, null, f"{words} {row.strip()}")
        else:
            last, kind, words = (row.split(None, 2) + [""])[:3]
            fields[last] = (kind.removesuffix("?"), kind.endswith("?"), words.strip())
    return shapes


# {shape: {field: (type, whether it may be null, what it is)}}, and the values the types with a few set values may take
SHAPES = read_shapes(_SHAPES)
CHOICES: dict[str, tuple[str, ...]] = {
    "use": tuple(USES), "part": tuple(PARTS), "place": tuple(PLACES), "clinician": tuple(CLINICIANS), "group": tuple(GROUPS),
    "price_from": tuple(PRICE_FROM), "medicare_from": tuple(MEDICARE_FROM), "fold": tuple(FOLDS), "negotiable": NEGOTIABLE,
    "against": AGAINST, "show": tuple(SHOW), "lob": insurer_key.LOBS, "lead": ("below", "none"), "state": ("work_now", "waiting"),
    "scope": ("plan", "list", "insurer"), "contract_state": ("draft", "ahead", "now", "past")}       # (contracts.py's, for PlanAnswer.contracts)
# what each request answers
ANSWERS = {"/api/insurers": "ListAnswer", "/api/insurers/plan": "PlanAnswer", "/api/insurers/code": "CodeAnswer",
           "/api/insurers/who": "WhoAnswer", "/api/insurers/lines": "LinesAnswer", "/api/insurers/sheet": "SheetAnswer"}
