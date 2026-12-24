"""The practice's contracts with insurers: the prices agreed, and whether each payment was what was agreed.

A person gives a contract as a file of fees or as a percent of Medicare's fee, says whom it is for and from which day, sees how it fits
what was paid, and says "use this contract". Only then do the pages compare with it. It is a person's work: its tables are no part of
the map (insurer_map.TABLES), no analysis touches them, and they are on the server's store only. Rules alone read a file; no
fee is ever guessed from a near code or a near year.

Which contract a payment is held to: of those in use whose dates hold its day of service, the most particular that has a fee for the code
(one plan's, then one price list's, then an insurer's), so a code a plan's own contract has no fee for falls to the next. The fee is
for that code, part and place, or for every place where the contract gives one for all; a fee for the whole service never stands for its
reading or its technical part, and none stands for a surgery center's own claim. An insurer pays the lower of the fee and the charge,
so what is expected is that. A payment within 1 percent of it is as agreed. Money over is kept apart: it never makes up for money short.
A drug's fee under a dollar keeps its parts of a cent: they count for each unit, and what the whole line comes to is rounded once.

A clinician nobody names was paid as agreed at the physicians' fee, at the PAs' and NPs', and anywhere between the two, since the
remittance does not say which was due: such a payment is short only under the lower one, and over only above the higher.
"""
from __future__ import annotations

import csv
import io
import json
import logging
import re
import secrets
import sqlite3
import time
import unicodedata
import warnings
import zipfile
from bisect import bisect_right
from collections import Counter, defaultdict
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from itertools import islice
from typing import Iterable, NamedTuple

from . import insurer_key, insurer_map as im, insurer_map_read as read, mpfs, runtime
from .codes import pos_class
from .detect import HALF_BAND, is_surgical
from .insurer_names import CannotSave

TABLES = ("contract_schedules", "contract_fees")
DDL = (
    """CREATE TABLE IF NOT EXISTS contract_schedules (      -- one row a contract, kept when it is taken away
        contract_id TEXT PRIMARY KEY,                        -- 12 hex characters, random
        name TEXT, scope TEXT, scope_id TEXT, scope_name TEXT,   -- for one plan: insurer_map.plan_key; one price list: its list_id; else ''
        insurer TEXT, lob TEXT, kind TEXT, starts TEXT, ends TEXT,   -- ends '': no last day
        terms TEXT,                                          -- JSON: pa_np_pct; for a percent: pct, medicare_year ('' each year's own), except
        source TEXT, note TEXT, saved_by TEXT, saved_at TEXT, used_by TEXT, used_at TEXT,      -- used_at NULL: a draft, compared with nowhere
        removed_by TEXT, removed_at TEXT)""",
    """CREATE TABLE IF NOT EXISTS contract_fees (           -- a file's fees, for one unit; place '': the same everywhere
        contract_id TEXT, code TEXT, part TEXT, place TEXT,
        cents NUMERIC,                                       -- a Fee: a drug's under a dollar can hold parts of a cent
        PRIMARY KEY (contract_id, code, part, place)) WITHOUT ROWID""",
)
SCOPES = ("plan", "list", "insurer")        # the most particular first: its word counts first, and a code it has no fee for falls to the next
KINDS = ("fees", "percent")
STATES = ("draft", "ahead", "now", "past")  # not in use yet; in use, its first day still to come; in use now; its last day is past
COLUMNS = ("code", "modifier", "office", "facility", "every", "none")       # what a column of a file can be ('every': one fee for every place)
AMOUNTS = ("office", "facility", "every")   # of them, those that hold fees
Fee = int | float               # cents for one unit: whole ones, but for a fee under a dollar (a drug's $0.144 is 14.4)

# ------------------------------------------------------------------------------------------------------- what a person may give
NAME_MAX, NOTE_MAX, FILE_NAME_MAX, EXCEPT_MAX, CODES_MAX = 80, 500, 120, 20, 200
FIRST_DAY, LAST_DAY = "2000-01-01", "2100-12-31"
PCT_RANGE, PA_NP_RANGE, PA_NP_USUAL = (1, 1000), (50, 100), 85
MAX_BYTES, MAX_ROWS = 10 * 1024 * 1024, 50_000
MAX_CENTS = 100_000 * 100       # a fee above this is a misread column
WITHOUT_MAX = 50                # codes a contract has no fee for, on its own page
SAVED_AGAIN = timedelta(minutes=10)     # the very same contract, saved by the same person so soon after, is the one it was saved as first
# --------------------------------------------------------------------------------------- the sentences of a refusal: never what was sent
GONE = "This contract is not on file any more. Go back to the contracts."                             # a 404
PUT_IN_USE = "It was put in use since you opened it. Look at it again."                              # a 409 (Changed): nothing was done
NEW_LAST_DAY = "Its last day was changed since you opened it. Look at it again."                     # likewise
NOT_UNDERSTOOD = "The request could not be read. Reload the page and try again."
NAME_SAYS = f"Give the contract a name of 1 to {NAME_MAX} characters: letters, digits and ordinary signs."
NOTE_SAYS = f"A note can have {NOTE_MAX} characters at most: letters, digits and ordinary signs."
WHOM_SAYS = "Say whom the contract is for: every plan of an insurer's line of business, one price list, or one plan."
NOT_ONE_PLAN = "That row is several small plans together, so no contract can be for it alone. Choose their price list or the insurer."
STARTS_SAYS = "Give the contract's first day, between 2000 and 2100."
ENDS_SAYS = "Give the contract's last day, between 2000 and 2100."
ORDER_SAYS = "The last day is before the first day."
PCT_SAYS = f"A percent of Medicare's fee is a number from {PCT_RANGE[0]} to {PCT_RANGE[1]:,}, with two decimals at most."
PA_NP_SAYS = f"What a PA or NP is paid is a percent from {PA_NP_RANGE[0]} to {PA_NP_RANGE[1]}, with two decimals at most."
YEAR_SAYS = "Medicare's fees of that year are not on file. Add the fees as a file instead."
EXCEPT_SAYS = f"An exception is codes and their own percent: 11102-11107, 88305. {EXCEPT_MAX} exceptions at most."
KIND_SAYS = "Say whether the prices are a list of fees or a percent of Medicare's fee."
NO_PRICES = "Give the fees: a file, or the text pasted in."
NO_FEES = "This contract has no fee yet, so nothing can be compared with it. Add its fees first."
IN_USE = "{name} is in use for the same plans in those days, {dates}. Give it a last day, or remove it, first."      # the other contract's name and dates
COMMAS = "The amounts have a comma before their cents. Write them with a point, 72.50, and give the fees again."
MANY_TABLES = "The file holds too many tables that each have columns of their own. Give each as a file of its own."
COLUMNS_SAY = "Each column can be one thing only. Choose the columns again."
TOO_LARGE = f"The file is larger than {MAX_BYTES // 1024 ** 2} MB. Give only the pages with the fees."
TOO_MANY = f"The file has more than {MAX_ROWS:,} rows. Give only the rows with the fees."
EMPTY = "There is nothing in the file."
TOO_LONG = "This file takes too long to read here. Give only the sheet or the pages with the fees."
OLD_EXCEL = "This is an old Excel file (.xls). Open it in Excel, save it as .xlsx or CSV, and give that file."
LOCKED_EXCEL = "This workbook is locked with a password. Open it in Excel, save it without the password, and give that file."
UNPACKS = "This workbook unpacks to far more than a list of fees. Copy the sheet with the fees to a new workbook, and give that file."
FAR_BELOW = "The sheet has something filled in far below its rows. Delete what is below the fees, save the workbook, and give it again."
NOT_READ = "This workbook cannot be read. Open it in Excel, save it again as .xlsx or CSV, and give that file."
NO_SHEET = "The workbook has no sheet of that name any more. Read the file again."
LOCKED_PDF = "This PDF is locked with a password. Save a copy without the password, or ask the insurer for the fees as a spreadsheet."
PICTURES = "This PDF holds pictures of its pages and no text, so it cannot be read. Ask the insurer for the fees as a spreadsheet."
NOT_A_PDF = "This PDF cannot be read. Ask the insurer for the fees as a spreadsheet, or paste its text."
OTHER_FILE = "This page reads a CSV, an Excel file (.xlsx) and a PDF. Save the fees as one of those."

# The types are insurer_map's, and one more: percent, a number with two decimals at most (110 for 110%, never 1.1)
_SHAPES = """
Contract: the prices the practice agreed with an insurer, as a person saved them
  contract_id         id
  name                text        what the person calls it
  scope               scope       what it is for: one plan, one price list, or every plan of an insurer's line of business
  scope_words         text        the plan's name, the price list's, or "every Anthem commercial plan"
  insurer             text
  lob                 lob
  plan_id             id?         for one plan: the plan on file it is for; null where none is it any more
  list_id             id?         for one price list: likewise
  plans_n             count       the plans on file it is for now; 0: none any more, so it compares nothing
  contract_kind       contract_kind   fees: a list of fees; percent: a percent of Medicare's fee
  prices_words        text        "312 fees", "110% of Medicare's fee of the year of service", "115% of Medicare's 2026 fee"
  fees_n              count       0 for a percent
  pct                 percent?    for a percent: 110 for 110%
  medicare_year       year?       for a percent: the year whose fee it is of; null for that of each year of service
  pa_np_pct           percent     what a PA or NP is paid of it: 85 for 85%
  except              [Except]    for a percent: codes with a percent of their own
  starts              day
  ends                day?        its last day; null without one
  contract_state      contract_state   draft, ahead, now, past
  source              text?       the file's name
  note                text?
  saved_by            text
  saved_at            time
  used_by             text?       who said "use this contract"
  used_at             time?
  check               ContractCheck?  null while no payment for a service inside its dates can be compared
  elsewhere           [CheckedElsewhere]
Except
  codes               text        as they were typed: "11102-11107, 88305"
  pct                 percent
ContractsAnswer + Answer: /api/insurers/contracts
  contracts           [Contract]  in use now, then ahead, drafts, past; within each by insurer and name
  removed_n           count       taken away since: kept, compared with nowhere
  targets             [Target]    whom a contract can be for, the insurer allowed the most first
  medicare_years      [year]      the years whose Medicare fees are on file, for a percent of one year's fee
Target: an insurer's line of business
  insurer_id          id
  insurer             text
  lob                 lob
  name                text        "Anthem commercial"
  lists               [TargetList]
  plans               [PlanName]
TargetList: a price list its plans share
  list_id             id
  name                text
  plans_n             count
ContractAnswer + Answer: /api/insurers/contract
  contract            Contract
  rows                [ContractRow]   the most short first, then the most lines
  without             [WithoutFee]    what it has no fee for, the most allowed first: WITHOUT_MAX at most
  without_n           count       all of them
  nowhere_n           count       of them, those with a payment that no other contract in use has a fee for either
  others              [ContractName]  the other contracts in use whose dates and plans meet this one's
ContractRow + Service: the payments for one way of billing a code, against the contract
  fee_cents           cents       for one unit, for the newest of those services (a clinician nobody names: the lower of the two fees)
  usual_cents         cents       the amount most of them were allowed for one unit (of two as common, the higher)
  lines               count       at_n, under_n and over_n add up to it
  at_n                count
  under_n             count
  over_n              count
  short_cents         cents
  over_cents          cents
  plans               [PlanName]  whose payments they are, the most lines first
WithoutFee + Service
  lines               count
  allowed_cents       cents
  elsewhere_n         count       of the payments, those that another contract in use has a fee for
ContractName
  contract_id         id
  name                text
  first               flag        whether its word counts before this one's, where both have a fee
ReadAnswer: what a file or pasted text holds. Nothing is saved
  source              text?       the file's name
  sheets              [text]      a workbook's sheets, in their order; [] for anything else
  sheet               text?       the one that was read
  columns             [FileColumn]
  rows_n              count       the rows with anything in them, the heading not counted: fees_rows and the rows left out add up to it
  fees_rows           count       rows that give a fee
  fees_n              count       the fees they give (a row with an office fee and a facility fee gives two)
  fees                [FeeRow]    the first ten, as they would be saved
  left                [LeftOut]   the rows that give none, by reason, the most first
  covers              Covers?     null until the person has said whom the contract is for
FileColumn
  n                   count       from 0
  head                text        its heading; "Column 3" where it has none
  samples             [text]      its first three values
  column              column      what it was read as: what the person said, else what its heading and values say
FeeRow
  code                text
  part                part
  place               fee_place
  cents               cents
LeftOut
  why                 text        a sentence
  n                   count
  rows                [count]     the first five, as the file numbers its rows, from 1
Covers: of the codes those plans paid at a full price in the months of the map
  codes               count
  with_fee            count       those with a fee for one of the ways they were billed, or for all
  without             [text]      the codes with no fee, the most allowed first: 20 at most
SavedAnswer: what every change answers
  contract_id         id
"""
SHAPES = {**im.SHAPES, **im.read_shapes(_SHAPES, im.SHAPES)}
CHOICES = {**im.CHOICES, "scope": SCOPES, "contract_kind": KINDS, "contract_state": STATES, "column": COLUMNS, "fee_place": ("", "office", "facility")}
ANSWERS = {"/api/insurers/contracts": "ContractsAnswer", "/api/insurers/contract": "ContractAnswer"}


def ensure_schema(conn: sqlite3.Connection) -> None:
    for ddl in DDL:
        conn.execute(ddl)


# ------------------------------------------------------------------------------------------------------------- what a person typed
def _typed(value, most: int, says: str, lines: bool = False) -> str:
    """Typed words as they are kept: spaces at the ends and doubled ones gone. Raises CannotSave with `says`."""
    if not isinstance(value, str | None):
        raise CannotSave(says)
    rows = unicodedata.normalize("NFC", value or "").splitlines() if lines else [unicodedata.normalize("NFC", value or "")]
    value = "\n".join(" ".join(r.split()) for r in rows).strip()
    if len(value) > most or any(unicodedata.category(ch)[0] == "C" for ch in value if ch != "\n"):
        raise CannotSave(says)
    return value


def _percent(value, of: tuple[int, int], says: str) -> int | float:
    said = str(value).strip().removesuffix("%").strip() if isinstance(value, int | float | str) and not isinstance(value, bool) else ""
    if not re.fullmatch(r"[0-9]{1,4}(\.[0-9]{1,2})?", said) or not of[0] <= float(said) <= of[1]:
        raise CannotSave(says)
    return int(float(said)) if float(said).is_integer() else float(said)


def _day(value, says: str) -> str:
    try:
        day = date.fromisoformat(value if isinstance(value, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value) else "").isoformat()
    except ValueError:
        raise CannotSave(says) from None
    if not FIRST_DAY <= day <= LAST_DAY:
        raise CannotSave(says)
    return day


CODE = re.compile(r"[0-9]{4}[0-9A-Z]|[A-V][0-9]{4}")         # 99213, 0446T, J3301


def _ranges(codes: str) -> list[tuple[str, str]]:
    """The codes an exception names ("11102-11107, 88305"), each as the first and the last of a range; [] where a word of it is neither a
    code nor a range between two codes of one kind (all digits, or the same letter in the same place)."""
    out = []
    for word in filter(None, re.split(r"[\s,;]+", re.sub(r"\s*[-\u2013]\s*", "-", codes))):
        low, dash, high = word.partition("-")
        high = high if dash else low
        if not (CODE.fullmatch(low) and CODE.fullmatch(high)) or _kind(low) != _kind(high) or low > high:
            return []
        out.append((low, high))
    return out


def _kind(code: str) -> str:
    return re.sub("[0-9]", "0", code)


def _exceptions(given) -> list[dict]:
    if not isinstance(given, list | None) or len(given or []) > EXCEPT_MAX:
        raise CannotSave(EXCEPT_SAYS)
    out = []
    for e in given or []:
        codes = " ".join(e["codes"].upper().split()) if isinstance(e, dict) and isinstance(e.get("codes"), str) else ""
        if len(codes) > CODES_MAX or not _ranges(codes):
            raise CannotSave(EXCEPT_SAYS)
        out.append({"codes": codes, "pct": _percent(e.get("pct"), PCT_RANGE, PCT_SAYS)})
    return out


def asked(about: str) -> dict:
    """`about` of a request as the dict it must be. Raises CannotSave."""
    try:
        got = json.loads(about)
    except (ValueError, RecursionError):
        got = None
    if not isinstance(got, dict):
        raise CannotSave(NOT_UNDERSTOOD)
    return got


# =================================================================================================== reading a file or pasted text
SEEN = 200                      # rows whose values say what a column holds, and which sign the columns are told apart by
HEADING_ROWS = 50               # rows among which a heading is looked for
MAX_COLUMNS, MAX_TABLES = 60, 200
MAX_PAGES, READ_SECONDS = 1_000, 40     # (a file is read while the page waits)
MAX_BLANK_RUN = 1_000           # as ema_exports.MAX_BLANK_RUN: a sheet's rows end here, and anything filled in below is refused
MAX_UNPACKED = 256 * 1024 * 1024        # a workbook of 50,000 rows is far under it
# Why a row gives no fee: each a sentence of its own
NO_CODE = "The row has no procedure code."
SEVERAL = "The row is for several codes at once. Give each code a row of its own."
OTHER_MODIFIER = "The code has another modifier than 26 or TC."
IN_WORDS = "The code stands among other words. Give it a cell of its own, or begin the line with it."
A_PART = "The words of the row say that the fee is for the reading or the technical part alone. Write 26 or TC as its modifier."
A_PERCENT = "The row says that its rate is a percent of another price, so it is no fee in dollars."
NOT_SURE = "It is not sure which column holds the code, or which holds the fee. Say it for each column."
ONE_PLACE = "A title names one place of service alone, the office or a facility. Say for the column of the fees whether they hold there or everywhere."
WHOSE_FEES = ("The file has fees for different plans under titles of their own. If these rows are your contract's, say which column holds the fee. "
              "If not, give a file with its fees alone.")
OTHER_TABLE = "The row is in another table of the file, and it is not sure what each of its columns holds. Give that table as a file of its own."
OTHER_PLANS = "The row stands under a title for other plans than most of the fees."
ABOVE = "The row stands above the heading of the fees."
OTHER_PLACE = "It is not plain whether the place of service of the row is the office or a facility."
NO_AMOUNT = "The row has no amount."
ZERO = "The amount is zero."
BELOW_ZERO = "The amount is below zero."
NOT_A_NUMBER = "The amount is not a number."
NO_CENTS = "The number at the end of the line has no cents, so it may belong to the words before it. Write an amount as 72.00."
TOO_MUCH = f"The amount is over ${MAX_CENTS // 100:,}."
TWO_FEES = "The same code is there with two fees, so neither is used."
FOR_SOME = ("A column of the file gives this fee to some only: one specialty or kind of clinician, one state, one plan, or up to an earlier day than the "
            "other fees. Give only the rows that are your contract's.")
SEVERAL_UNITS = "The row says that its fee is for several units. Give the fee of one unit."
OTHER_COUNT = "The row has another number of amounts or columns than the others, so nobody can tell which is which."

DASHES, NO_FEE = ("-", "--", "\u2013"), ("N/A", "NA", "NONE", "BR", "$-")      # what a table prints where it has no fee, or no modifier
MODIFIERS = frozenset("""22 23 24 25 26 27 32 33 47 50 51 52 53 54 55 56 57 58 59 62 63 66 73 74 76 77 78 79 80 81 82 90 91 92 93 95 96 97 99 AA AD AS
    CO CQ E1 E2 E3 E4 F1 F2 F3 F4 F5 F6 F7 F8 F9 FA FQ FS FT FX FY GA GC GE GG GN GO GP GQ GT GX GY GZ JW JZ KX LC LD LT NU PA PB PC PI PN PO PS QK QS QW QX QY
    QZ RC RR RT SA SG SL T1 T2 T3 T4 T5 T6 T7 T8 T9 TA TC UE XE XP XS XU""".split())
MONEY = re.compile(r"\(?-?\$?-?([0-9]{1,3}(,[0-9]{3})+|[0-9]+)\.[0-9]{2,4}\)?-?|\(?-?\$-?([0-9]{1,3}(,[0-9]{3})+|[0-9]+)(\.[0-9]+)?\)?-?")
WHOLE = re.compile(r"[0-9]{1,3}(,[0-9]{3})+|[0-9]{1,6}")
COMMA = re.compile(r"[$\u20ac]? ?(?:[0-9]{1,3}(?:\.[0-9]{3})+|[0-9]+),[0-9]{2} ?[$\u20ac]?")         # 72,50 for seventy-two and a half
BINDS = re.compile(r"level|type|stage|grade|phase|class|part|to|over|under|than|first|next|last|each|per|x|no\.?|#|up|at|by|plus|and|or|of|for|ages?|least|most|"
                   r"page|with|=|<|>|\+", re.I)
MORE = re.compile(r"or|to|and|thru|through|more|\+", re.I)        # (11201 26 or more: a count, no modifier)
UNITS = re.compile(r"(cm|mm|cc|ml|mg|mcg|gm?|kg|sq|sqcm|inch(es)?|hours?|hrs?|min(utes?)?|percent|%)\b", re.I)     # after a number of a description
A_CODE = re.compile(rf"\b(?:{CODE.pattern})\b")
RANGE = re.compile(rf"\b(?:{CODE.pattern})(?:\s*(?:[-\u2013/,;&+]|\b(?:to|thru|through|and|or)\b)\s*|\s+)(?:{CODE.pattern})\b", re.I)      # 99202 - 99205
SHORT_RANGE = re.compile(rf"\b(?:{CODE.pattern})-[0-9]{{1,3}}(?![0-9.,])", re.I)       # 99202-05
DAYS_AFTER = {"", "10", "90", "XXX", "YYY", "ZZZ", "MMM"}        # (0 without its zeros)
A_FEE = {*AMOUNTS, "?"}         # what _said says of a heading that names a fee
AS_CODE = re.compile(rf"(?:=\"|')?[+*#\u2020\u2021\s]*({CODE.pattern})(?:\.0)?(?:[\s\-\u2013/.:,;(]*([0-9A-Z]{{2}}(?:[\s\-\u2013/.:,;]+[0-9A-Z]{{2}})*))?[)*#\u2020\u2021\s]*\"?")


def _blank(v) -> bool:
    return v is None or isinstance(v, str) and not v.strip()


def _code(v) -> tuple[str, list[str]] | None:
    """The code a cell holds, and the modifiers written with it ("11102-26", "88305 TC", and with no sign between them); a spreadsheet may keep a code as
    the number 99213.0, or as ="99213". Two digits that are no modifier are part of another thing: a range, an amount."""
    if isinstance(v, bool) or not isinstance(v, str | int | float):
        return None
    m = AS_CODE.fullmatch(str(int(v) if isinstance(v, float) and v.is_integer() else v).strip().upper())
    mods = re.findall("[0-9A-Z]{2}", m[2] or "") if m else []
    return (m[1], mods) if m and all(x in MODIFIERS or not x.isdigit() for x in mods) else None


def _several(v) -> bool:
    """Whether a cell or a line begins with several codes: 99202 - 99205, 99202-05, 99213/99214."""
    said = v.lstrip("*+#=(\"' \t") if isinstance(v, str) else ""
    return bool(RANGE.match(said) or SHORT_RANGE.match(said) and not _code(said.split()[0]))


def _modifiers(v) -> list[str]:
    said = re.sub(r"\.0+$", "", str(v).strip().upper()) if v is not None else ""
    if m := re.fullmatch(r"(PROF|TECH)(ESSIONAL|NICAL)?\.?( COMP(ONENT)?\.?| PART| ONLY)?", said):
        return ["26" if m[1] == "PROF" else "TC"]
    return [] if said in ("", "00", "GLOBAL", *DASHES, *NO_FEE) else re.split(r"[\s\-\u2013/.:,;]+", said)


def _cents(v) -> Fee | str:
    """The amount of a cell in cents, one under a dollar with the parts of a cent it is written with (0.144 is 14.4), or the reason it gives none."""
    if _blank(v) or isinstance(v, str) and v.strip() in DASHES:
        return NO_AMOUNT
    said = " ".join(str(v).split())         # (of a long run of blanks each part of the pattern could take some: it would try every way)
    if re.fullmatch(r"[$0-9.,]+-", said):       # (an accountant's minus stands behind)
        said = f"-{said[:-1]}"
    m = re.fullmatch(r"(\()?\s*(-)?\s*\$?\s*(-)?\s*((?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][-+]?[0-9]{1,3})?\s*(\))?", said)
    if not m or isinstance(v, bool) or not isinstance(v, str | int | float) or bool(m[1]) != bool(m[5]) or isinstance(v, str) and "e" in said.lower():
        return NOT_A_NUMBER
    n = Decimal(m[4].replace(",", "")) if isinstance(v, str) else abs(Decimal(said))
    if m[1] or m[2] or m[3]:
        return BELOW_ZERO
    if n * 100 > MAX_CENTS:
        return TOO_MUCH
    cents = (n * 100).quantize(Decimal("0.01") if n < 1 else Decimal(1), ROUND_HALF_UP)
    return ZERO if cents < Decimal("0.5") else int(cents) if cents == int(cents) else float(cents)


def _amount(v) -> bool:
    """Whether a cell holds an amount that can be a fee."""
    return not isinstance(_cents(v), str)


def _shown(v, most: int) -> str:
    """A cell as the page shows it back to the person who gave the file."""
    v = int(v) if isinstance(v, float) and v.is_integer() else v.date() if isinstance(v, datetime) else v
    said = " ".join(str("" if v is None else v)[:4 * most].split())
    return "".join(ch for ch in said if unicodedata.category(ch)[0] != "C")[:most]


def file_name(name) -> str | None:
    """The name of a file as it is kept: no folder, and no sign that could turn the words around it."""
    return _shown(re.split(r"[\\/]", name)[-1], FILE_NAME_MAX) or None if isinstance(name, str) else None


class _Part(NamedTuple):
    """One table of a file: its rows, each with the number the file gives it, and what its columns are."""
    rows: list[tuple[int, list]]        # those below its heading
    heads: list = []                    # the words over each column
    head: tuple = ()                    # the rows of the heading itself
    title: frozenset[str] = frozenset() # what a line above it says of all its fees: the place, or the plans, they are for
    odd: dict[int, str] = {}            # rows nobody can tell the cells of, each with the reason
    says: dict[str, int] = {}           # {what: its column}: without a fee where the person has to say which column holds it
    asks: str = NOT_SURE                # why the person has to say it
    lines: bool = False                 # made of lines of text: those without a code are one cell
    unused: str | None = None           # why no fee of it is used


class _Table(NamedTuple):
    """The rows of a file as cells, each with the number the file gives it, those with nothing in them left out."""
    rows: list[tuple[int, list]]
    text: bool = False                  # a row with too many cells is one whose amounts were cut at their own commas
    wide: frozenset[int] = frozenset()  # rows written with more cells than most, the empty ones at their end counted
    odd: frozenset[int] = frozenset()   # rows nobody can tell the cells of
    title: frozenset[str] = frozenset() # as _Part's: by the name of the sheet
    parts: list[_Part] | None = None    # of lines of text, whose tables are told apart as they are read
    sheets: tuple[str, ...] = ()
    sheet: str | None = None


class Reading(NamedTuple):
    """What a file holds (ReadAnswer), with every fee."""
    source: str | None
    sheets: tuple[str, ...]
    sheet: str | None
    columns: list[dict]
    rows_n: int
    fees_rows: int
    fees: dict[tuple[str, str, str], Fee]       # {(code, part, place): cents}
    left: list[dict]


def read_fees(data: bytes | None, text: str, name, about: dict) -> Reading:
    """The fees of a file (`data`) or of pasted text. `about` may name the sheet and say what the columns are. Raises CannotSave."""
    chosen, wanted = _chosen(about.get("columns")), about.get("sheet")
    if data is None and not text.strip():
        raise CannotSave(NO_PRICES)
    if data is not None and len(data) > MAX_BYTES or len(text) > MAX_BYTES:
        raise CannotSave(TOO_LARGE)
    if data is None:
        table = _text_table(text)
    elif not data.strip():
        raise CannotSave(EMPTY)
    elif data[:4] == b"PK\x03\x04":
        with _quietly():
            table = _workbook(data, wanted if isinstance(wanted, str) and wanted else None)
    elif data[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":       # (the old Excel's own file, and the case a locked workbook is put in)
        raise CannotSave(LOCKED_EXCEL if "EncryptedPackage".encode("utf-16-le") in data else OLD_EXCEL)
    elif b"%PDF-" in data[:1024]:
        with _quietly():
            table = _lines_table(_pdf_text(data).splitlines())
    else:
        table = _text_table(_decoded(data))
    rows = [cells for part in table.parts for _n, cells in part.rows] if table.parts is not None else [cells for _n, cells in table.rows]
    if sum(map(_with_commas, rows)) > sum(map(_gives, rows)):
        raise CannotSave(COMMAS)
    out = _reading(table, chosen)._replace(source=file_name(name) if data is not None else None)
    if out.rows_n > MAX_ROWS:
        raise CannotSave(TOO_MANY)
    return out


@contextmanager
def _quietly():
    """The libraries' own warnings hold pieces of the file they read: none of them goes to the server's log."""
    log = logging.getLogger("pypdf")
    was = log.level
    log.setLevel(logging.CRITICAL + 1)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            yield
    finally:
        log.setLevel(was)


def _chosen(columns) -> dict[str, int] | None:
    """What a person said the columns are, {what: its number}; None where they said nothing."""
    if not columns:
        return None
    if not isinstance(columns, dict):
        raise CannotSave(COLUMNS_SAY)
    said = {k: v for k, v in columns.items() if k != "none" and v is not None and v != ""}
    if any(k not in COLUMNS or isinstance(v, bool) or not re.fullmatch("[0-9]{1,3}", str(v)) or int(v) >= MAX_COLUMNS for k, v in said.items()):
        raise CannotSave(COLUMNS_SAY)
    said = {k: int(v) for k, v in said.items()}
    if len(set(said.values())) < len(said):
        raise CannotSave(COLUMNS_SAY)
    return said


# ------------------------------------------------------------------------------------------------------ from each kind of file to rows
def _decoded(data: bytes) -> str:
    """The text of a file, in the ways a spreadsheet program saves one."""
    ways = ["utf-16"] if data[:2] in (b"\xff\xfe", b"\xfe\xff") else ["utf-8-sig"]
    if b"\0" in data and ways != ["utf-16"]:        # (UTF-16 without its mark has a zero in every other place)
        ways = [w for w, at in (("utf-16-le", 1), ("utf-16-be", 0)) if data[at::2].count(0) > len(data) // 4]
    for way in ways:
        try:
            text = data.decode(way)
            break
        except UnicodeDecodeError:
            continue
    else:
        text = data.decode("cp1252", "replace")
    if "\0" in text:
        raise CannotSave(OTHER_FILE)
    return text


def _text_table(text: str) -> _Table:
    """A CSV, by whichever of the four signs gives the most rows with a code in one cell and an amount in another; lines of text where those give more."""
    widths: dict[int, int] = {}

    def cells(sign: str, most: int | None) -> list[tuple[int, list]]:
        out = []
        for n, row in islice(enumerate(csv.reader(io.StringIO(text, newline=""), delimiter=sign), 1), most):
            widths[n] = len(row)
            while row and not row[-1].strip():
                row.pop()
            if row:
                out.append((n, row[:MAX_COLUMNS]))
            if len(out) > MAX_ROWS + 1:
                raise CannotSave(TOO_MANY)
        return out

    def fits(sign: str) -> tuple[int, int]:
        rows = cells(sign, HEADING_ROWS + SEEN)
        return sum(1 for _n, row in rows if _gives(row) or sign != "," and _with_commas(row)), sum(1 for _n, row in rows if len(row) > 1)
    try:
        best, sign = max(((fits(sign), sign) for sign in "\t|;,"), key=lambda x: x[0])         # (the first of those as good: a comma can be an amount's own)
        some = _lines_table(text.splitlines()[:HEADING_ROWS + SEEN])
        good = sum(1 for part in some.parts or () for _n, row in part.rows if len(row) > 2)
        if good <= best[0] and (best[0] or best[1]):
            rows, odd = _in_step(cells(sign, None), sign == ",")
            usual = max(Counter(widths[n] for n, _row in rows).items(), key=lambda x: x[::-1], default=(0, 0))[0]
            return _Table(rows, text=True, odd=odd, wide=frozenset(n for n, _row in rows if widths[n] > usual))
    except csv.Error:           # (a cell longer than any is: a quote that nothing closes)
        pass
    return _lines_table(text.splitlines())


def _with_commas(cells: list) -> bool:
    """Whether a row holds a code, and an amount with a comma before its cents."""
    return any(map(_code, cells)) and any(isinstance(v, str) and COMMA.fullmatch(v.strip()) for v in cells)


_CUT = re.compile(r"\s*(?:\$\s?[0-9]{1,3},[0-9]{3}(?:\.[0-9]{2})?|[0-9]{1,3},[0-9]{3}\.[0-9]{2})\s*")       # (two fees in whole dollars look like 150,110)


def _in_step(rows: list[tuple[int, list]], commas: bool) -> tuple[list[tuple[int, list]], frozenset[int]]:
    """A list as the page asks for it, one fee a line: the code, 26 or TC where it is only that part, then the fee. "99213, 112.00" and
    "11102, 26, 45.50" have two amounts of cells, so no column of them was one thing: a line without a modifier gets an empty cell in its place, and an
    amount cut at its own comma ("17311, 1,050.00") is one cell again. With them, the lines nobody can tell apart. Any other table stays as it is."""
    top = _headings(rows)[:1]
    head = rows[top[0][1]][1] if top else []
    named = _said(head[1]) if len(head) == 3 else None
    if len(head) > 3 or named not in (None, "modifier"):        # (the heading says that the second column is another thing: 26 is a fee there)
        return rows, frozenset()
    out, odd, parts, plain = [], set(), False, False
    for n, row in rows:
        if not _code(row[0]):           # (a heading or a title)
            out.append((n, row))
            continue
        second = row[1].strip().upper() if len(row) > 1 else ""
        plain = plain or len(row) == 2
        if commas and len(row) > 2 and _CUT.fullmatch(",".join(row[-2:])):
            typed = row[-2][:1].isspace()       # (a blank after the other commas and none after this one: it is the amount's own)
            its_part = len(row) == 3 and second in MODIFIERS
            row = row if its_part else [*row[:-2], ",".join(row[-2:])]
            if typed == its_part:       # "17311, 26,234.50": 26 at 234.50, or 26,234.50? "J3301,1,234.50": one unit at 234.50, or 1,234.50?
                odd.add(n)
        # (a number of two digits beside another whole number can be a fee: 50 and 40 in an office and a facility)
        a_part = len(row) == 3 and second in MODIFIERS and (second in ("26", "TC") or not second.isdigit() or re.search(r"[.$]", row[2]))
        if len(row) > 2 and not a_part:
            return rows, frozenset()
        parts = parts or a_part and second in ("26", "TC")
        out.append((n, row))
    if not parts:
        return (rows, frozenset()) if odd and not plain else (out, frozenset(odd))
    alone = MODIFIERS if named else ("26", "TC")        # a line that ends with one of these is a part with no fee
    return [(n, [row[0], "", row[1]] if len(row) == 2 and row[1].strip().upper() not in alone else row) for n, row in out], frozenset(odd)


def _amounts(words: list[str], whole: bool) -> list[bool]:
    """Which words of a line, those after its code, are amounts. A whole number is one where nothing else stands there, and at the end of a line where the
    list is in whole dollars (`whole`): but for a year, and a number that belongs to the word before it ("level 3")."""
    found = [bool(MONEY.fullmatch(w) or COMMA.fullmatch(w)) and not (i + 1 < len(words) and UNITS.match(words[i + 1])) for i, w in enumerate(words)]
    if whole or len(words) == 1:
        at = len(words)
        while at and WHOLE.fullmatch(words[at - 1]) and not _DAY.fullmatch(words[at - 1]) and not (at > 1 and BINDS.fullmatch(words[at - 2].lower())):
            at -= 1
        found = [one or i >= at for i, one in enumerate(found)]
    for i, w in enumerate(words):       # what a table prints for no fee, beside a fee: it keeps the others in their places
        found[i] = found[i] or w.upper() in (*DASHES, *NO_FEE) and i > 0 and found[i - 1]
    for i in range(len(words) - 2, -1, -1):     # (a dash right after the code only parts the two)
        found[i] = found[i] or words[i].upper() in (*DASHES * bool(i), *NO_FEE) and found[i + 1]
    return found


def _pieces(words: list[str]) -> list[list[str]]:
    """The words of a line from each of its codes on: the one that begins the line, and one between two amounts (tables that stand side by side). Where
    no code begins it, the one code with nothing but its modifier and amounts behind it, with the words before it put after it (Office visit 99213 $72.00)."""
    codes = [i for i, w in enumerate(words) if _code(w.rstrip(",;:"))]
    money = [i for i, w in enumerate(words) if MONEY.fullmatch(w)]
    if not codes:
        return []
    if at := codes[0]:
        alone = len(codes) == 1 and money and all(i in money or words[i].upper() in ("26", "TC", *DASHES, *NO_FEE) for i in range(at + 1, len(words)))
        return [[words[at], *words[:at], *words[at + 1:]]] if alone else []
    at = [0]
    for i in codes[1:]:
        if money and money[-1] > i and CODE.fullmatch(words[i].rstrip(",;:").upper()) and any(at[-1] < m < i for m in money):
            at.append(i)
    return [words[a:b] for a, b in zip(at, [*at[1:], len(words)])]


def _line(words: list[str], whole: bool, marks: Iterable[str]) -> tuple[list[str], tuple[bool, bool], str | None]:
    """(the code of a line, its modifier and its amounts; whether words stand between the amounts, and after them; why it gives no fee, or None).
    A modifier is the word after the code, or the one before the first amount: there 26 or TC, and any where the heading names a column of them (`marks`)."""
    rest, mods = words[1:], []

    def mark(w: str) -> str:
        return w.strip("-,;:().").upper()
    if len(rest) > 1 and rest[0] in DASHES and mark(rest[1]) in MODIFIERS:
        rest = rest[1:]
    while rest and mark(rest[0]) in MODIFIERS and not (len(rest) > 1 and (UNITS.match(rest[1]) or MORE.fullmatch(rest[1]))) and not (
            whole and len(rest) == 1 and rest[0].isdigit() and rest[0] != "26"):
        mods.append(mark(rest.pop(0)))
    found = _amounts(rest, whole)
    amounts = [i for i, one in enumerate(found) if one]
    before, after = rest[:amounts[0]] if amounts else rest, rest[amounts[-1] + 1:] if amounts else []
    if amounts and before and mark(before[-1]) in marks:
        mods.append(mark(before.pop()))
    why = _said_of(" ".join(before)) or (A_PART if amounts and ENDS_A_PART.search(" ".join(before)) else None)
    why = None if mods and why == A_PART else why

    def bare(i: int) -> bool:       # (a number with no cents, or one decimal, right beside the amounts: another column's fee in whole dollars?)
        return 0 <= i < len(rest) and bool(re.fullmatch(rf"({WHOLE.pattern})(\.[0-9])?", rest[i])) and not _DAY.fullmatch(rest[i]) and not (
            i and BINDS.fullmatch(rest[i - 1].lower())) and not (i + 1 < len(rest) and UNITS.match(rest[i + 1]))
    beside = bool(amounts) and (bare(amounts[0] - 1) and not mods or bare(amounts[-1] + 1))
    if not amounts and len(rest) > 1 and re.fullmatch(rf"({WHOLE.pattern})(\.[0-9])?", rest[-1]) and not _DAY.fullmatch(rest[-1]) and not BINDS.fullmatch(rest[-2].lower()):
        why = NO_CENTS
    return ([words[0].rstrip(",;:"), " ".join(dict.fromkeys(mods)), *(rest[i] for i in amounts)],
            (bool(amounts) and amounts[-1] - amounts[0] >= len(amounts), any(re.search("[A-Za-z0-9]", w) for w in after), beside), why)


def _of_lines(over: list[tuple[int, str]], rows: list[tuple[int, list[str], bool]], title: frozenset[str], whole: bool) -> _Part:
    """A table of lines. `over`: the number and the words of each line of its heading. One line of them that names both places says which of two amounts is
    which, and the line that names the codes for which place one amount alone is. Where they say that an amount is another's fee or a part's, or do not name
    both amounts on one line, the person is asked. `rows`: (the number of a line, its words, whether they begin with a code)."""
    codes = [n for n, words in over if LINE_OF_CODES.match(words)]
    # ("Professional fee schedule" is what a list of physicians' fees is called; over a column "Professional fee" is one part's)
    near = [(n, words if n in codes else re.sub(r"\bprofessional (?=(?:fee|rate)s?\b)", "", words))
            for n, words in over if not codes or any(abs(n - c) < 2 for c in codes)]
    marks = MODIFIERS if any(re.search(r"\bmod(ifiers?|s)?[1-4]?\b", words) for _n, words in near) else ("26", "TC")
    cells, shapes, odd = [], {}, {}
    for n, words, coded in rows:
        one, shape, why = _line(words, whole, marks) if coded else ([" ".join(words)], (False, False, False), None)
        cells.append((n, one))
        if why:
            odd[n] = why
        elif len(one) > 2:
            shapes.setdefault(len(one) - 2, []).append((n, shape))
    usual = max(shapes, key=lambda k: (len(shapes[k]), k), default=1)
    for amounts, of in shapes.items():
        for k in (0, 1):        # (words between or after the amounts of a few lines: those amounts are another thing than the others)
            some = [n for n, shape in of if amounts != usual or shape[k]]
            odd.update(dict.fromkeys(some if amounts != usual or 2 * len(some) <= len(of) else [], OTHER_COUNT))
    if not whole and 2 * sum(shape[1] for _n, shape in shapes.get(usual, ())) > len(shapes.get(usual, ())):
        # (where most lines have more behind their amount, a number that stands alone behind a code can be that: 99213 72.00 1, and 99214 1)
        odd |= {n: NO_CENTS for n, one in cells if len(one) == 3 and n not in odd and WHOLE.fullmatch(one[2])}
    says: dict[str, int] = {}
    numbered = [shape[2] for _n, shape in shapes.get(usual, ())]
    another = 2 * sum(numbered) > len(numbered) and not any(_COUNTS.search(words) or _MAY_COUNT.search(words) for _n, words in near)
    if not another and not any(some.search(words) for _n, words in near for some in (_THEIRS, _SHARE, _PARTS, _IN_CENTS)):
        named = [(n in codes, tuple("office" if w[0] in "no" else "facility" for w in PLACES.findall(words))) for n, words in near]
        if usual == 1:
            own = {place for coded, places in named if coded for place in places}
            says = {next(iter(own), "every"): 2} if len(own) < 2 else {}
        else:
            both = [(coded, places) for coded, places in named if len(places) == usual == len(set(places))]
            both = {places for coded, places in both if coded} or {places for _coded, places in both}
            says = {place: 2 + i for i, place in enumerate(*both)} if len(both) == 1 else {}
    return _Part(cells, ["Code", "Modifier", *([f"Amount {i + 1}" for i in range(usual)] if usual > 1 else ["Amount"])], (), title, odd,
                 {"code": 0, "modifier": 1, **says}, lines=True)


def _lines_table(lines: list[str]) -> _Table:
    """Lines of text, as a PDF gives them: one that begins with a code and holds amounts is a row, and its cells are the code, the modifier and the
    amounts. A line that holds the words of headings alone, a column of codes or both places among them, begins a table, and so does a title among the fees
    that says another place or other plans."""
    read = []
    for n, line in enumerate(lines, 1):
        line = re.sub(r"\.{3,}|_{3,}|(?:\. ){3,}", " ", re.sub(r"\$\s+(?=[0-9(.-])", "$", line))        # (dots that lead to the amount, $ 72.00)
        words = [w for w in (w.strip("*\u2020\u2021|").rstrip(",;") for w in line.split()) if w]
        if len(words) > 1 and LINE_OF_CODES.fullmatch(_norm(words[0][:20])) and _code(words[1].rstrip(":")):
            del words[0]        # (CPT 99213 ...)
        if words:
            read.append((n, words, _pieces(words)))
        if len(read) > MAX_ROWS + 1:
            raise CannotSave(TOO_MANY)
    pieces = [words[1:] for _n, _words, of in read for words in of]
    cents = any(one and not WHOLE.fullmatch(w) for words in pieces for w, one in zip(words, _amounts(words, False)))
    whole = not cents and 2 * sum(any(_amounts(words, True)) for words in pieces) >= len(pieces)        # (a list in whole dollars)
    tables: dict[tuple, tuple[list, list]] = {}
    over, loose, title, named, now, old = [], [], frozenset(), set(), None, False       # (as in _tables; `old`: the heading is that of the table above)
    for n, words, of in read:
        line = " ".join(words)
        several = RANGE.search(line) if _several(line) or not of and MONEY.fullmatch(words[-1]) else None
        if of or several:
            if now is None:
                title, named = _retitled(title, named), set()
                now = tables.setdefault((title, *(w for _n, w in over)), (over, []))[1]
                now += loose
                loose, old = [], True
            now += [(n, line[several.start():].split(), False)] if several else [(n, piece, True) for piece in of]
            continue
        said, names = _norm(line) if _headish(line) else "", _titled(line)
        a_heading = bool(said) and bool(LINE_OF_CODES.match(said) or len(PLACES.findall(said)) > 1)
        if a_heading and all(said != w for _n, w in over) or names and not a_heading:
            now = None
            if a_heading and old:
                over, old = [], False
        if now is None and said and not old:
            over.append((n, said))
        if not a_heading:
            named |= names
        (loose if now is None else now).append((n, words, False))
    if loose:
        tables.setdefault(next(reversed(tables), (title,)), (over, []))[1].extend(loose)
    return _Table([], parts=[_of_lines(over, rows, key[0], whole) for key, (over, rows) in tables.items()] or [_of_lines([], [], title, whole)])


def _pdf_text(data: bytes) -> str:
    from pypdf import PdfReader
    try:
        pdf = PdfReader(io.BytesIO(data))
        locked = pdf.is_encrypted
    except Exception:           # noqa: BLE001  (whatever a broken file makes the reader raise, the page says what to do)
        raise CannotSave(NOT_A_PDF) from None
    stop, pages = time.monotonic() + READ_SECONDS, []
    try:
        if locked and not pdf.decrypt(""):          # (a PDF locked against changes alone opens with no password)
            raise CannotSave(LOCKED_PDF)
        for i, page in enumerate(pdf.pages):
            if i >= MAX_PAGES or time.monotonic() > stop:
                raise CannotSave(TOO_LONG)
            pages.append(page.extract_text() or "")
    except CannotSave:
        raise
    except Exception:           # noqa: BLE001  (as above; a lock this server has no key for among them)
        raise CannotSave(LOCKED_PDF if locked else NOT_A_PDF) from None
    if not any(p.strip() for p in pages):
        raise CannotSave(PICTURES)
    return "\n".join(pages)


def _workbook(data: bytes, wanted: str | None) -> _Table:
    """The sheet named, else the first with a code and an amount in one row, else the first with anything in it. A hidden one only when it is named."""
    from .ema_reports import zip_refusal
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            parts = z.infolist()
    except (zipfile.BadZipFile, OSError, ValueError):
        raise CannotSave(NOT_READ) from None
    if not any(p.filename == "xl/workbook.xml" for p in parts):
        raise CannotSave(OTHER_FILE)
    if sum(p.file_size for p in parts) > MAX_UNPACKED or zip_refusal(data) is not None:
        raise CannotSave(UNPACKS)
    import openpyxl
    book, stop = None, time.monotonic() + READ_SECONDS
    try:
        book = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)     # (a formula is never worked out: its last value counts)
        names, first = tuple(ws.title for ws in book.worksheets), None
        if wanted is not None and wanted not in names:
            raise CannotSave(NO_SHEET)
        for ws in book.worksheets:
            if ws.title == wanted or wanted is None and ws.sheet_state == "visible":
                # (a sheet "Office" beside a sheet "Facility", or "Hospital")
                other = any("facility" in _titled(name) or _HOSPITAL.search(_norm(name)) for name in names if name != ws.title)
                title = _titled(ws.title) - (set() if other or NOT_OFFICE.search(ws.title) else {"office"})
                table = _Table(_sheet_rows(ws, stop), title=frozenset(title), sheets=names, sheet=ws.title)
                if wanted or any(_gives(cells) or _with_commas(cells) for _n, cells in table.rows):
                    return table
                first = first or (table if table.rows else None)
        return first or _Table([], sheets=names, sheet=names[0] if names else None)
    except CannotSave:
        raise
    except Exception:           # noqa: BLE001  (whatever a broken workbook makes openpyxl raise)
        raise CannotSave(NOT_READ) from None
    finally:
        if book is not None:
            book.close()


def _as_percent(how: str) -> float:
    """What a number is shown times by a format of Excel's that shows a percent (0% : 1.06 is 106%, 0"%" : 106 is), 0 for any other."""
    return 100 if "%" in re.sub(r'"[^"]*"|\\.', "", how) else 1 if "%" in how else 0


def _sheet_rows(ws, stop: float) -> list[tuple[int, list]]:
    ws.reset_dimensions()       # (the size a sheet declares can be far larger than what it holds)
    shown: dict[int, float] = {}        # {a cell's style: _as_percent}

    def value(cell):
        """A cell's value, but a percent in words ("106%"): it is a part of another price, and 1.06 would be a dollar and six cents."""
        v = cell.value
        if not isinstance(v, int | float) or isinstance(v, bool):
            return v
        if (times := shown.get(cell._style_id)) is None:
            times = shown[cell._style_id] = _as_percent(cell.number_format or "")
        return f"{v * times:g}%" if times else v
    out, blank = [], 0
    for n, cells in enumerate(ws.iter_rows(max_col=MAX_COLUMNS), 1):
        if n % 1000 == 0 and time.monotonic() > stop:
            raise CannotSave(TOO_LONG)
        row = [value(c) for c in cells]
        while row and _blank(row[-1]):
            row.pop()
        if not row:
            blank += 1
            continue
        if blank >= MAX_BLANK_RUN:
            raise CannotSave(FAR_BELOW)
        blank = 0
        out.append((n, row))
        if len(out) > MAX_ROWS + 1:
            raise CannotSave(TOO_MANY)
    return out


# ------------------------------------------------------------------------------------------------------------ what the words of a heading say
def _any(words: str) -> re.Pattern:
    """A pattern for the whole words of a heading ("~": a blank or nothing)."""
    return re.compile(rf"\b(?:{'|'.join(words.split()).replace('~', ' ?')})\b")


_DAY = re.compile(r"\b[0-9]{1,2}[/.-][0-9]{1,2}[/.-](?:[0-9]{2}){1,2}\b|\b(?:19|20)[0-9]{2}(?:-[0-9]{2}-[0-9]{2})?\b")       # (or a year alone)
_FEE = re.compile(_any("fees? rates? allowed allowable allowances? amounts? amts? prices? pricing payments? reimbursements? schedule").pattern + r"|\$")
_IN_WORDS = _any(r"desc\w* definition names? notes? comments? remarks? narrative")
_THEIRS = _any(r"billed charges? submitted medicare(?!~(?:advantage|hmo|ppo|plans?|replacement|risk|ma|mapd|products?|managed)\b) cms prior previous old limiting difference variance changes? discounts? adjust\w* savings withhold\w* tax\w*")
_SHARE = _any(r"co~?pay\w* co~?ins\w* deductible patients? members?")
_IN_CENTS = _any(r"\w*rvus? factors? conversion gpci ratio weight multiplier percent pct")         # (numbers that look like amounts)
_COUNTS = _any(r"units days percent pct w?rvus? factors? conversion gpci anesthesia qty quantit\w*")
_MAY_COUNT = _any("unit per period hours? hrs? minutes? time ages? volume counts? frequency utilization claims? ratio weight multiplier limits? mue dosage doses? strength size")
_A_NUMBER = _any(r"ids? no nbr num numbers? indicators? npi phone fax zip pos rev revenue tin ndc seq sequence lines? rows? pages? year")
_THAT = _any(r"flags? address types? status category group dates? source basis localit\w* special\w* taxonomy state county start end term\w* place site setting diagnos\w* dx icd\w*")
_PARTS = _any("professional technical prof tech components? interpretation 26 tc pa pas np nps pac aprn mid~levels? npps? apps? extenders? non~physicians? assistants? asst "
              "ascs? ambulatory hospital outpatient inpatient opps apc surgery~centers? surgical~centers? paid average avg median")
_CODES, LINE_OF_CODES = _any("cpt4? hcpcs? procedure proc"), re.compile(r"(?:cpt4?|hcpcs?|codes?|procedure|proc|service|svc|billing)\b")
_OFFICE, _FACILITY = _any(r"non~fac\w* nf office"), _any("fac(?:il(?:ity)?)?")
PLACES = re.compile(r"\bnon ?fac\w*|\bnf\b|\boffice\b|\bfac(?:il(?:ity)?)?\b")
NOT_OFFICE = re.compile(r"\bnon[\s-]*fac(?:ility)?\b|\bnf\b", re.I)       # (in any sentence; "office" and "facility" can stand in an address)
PERCENT_OF = re.compile(r"(?:%|\bpercent\b|\bpct\b)\s*(?:of\s+)?(?:the\s+)?(?:billed|charges?|medicare|cms|allowed|allowable|awp|asp|wac|rbrvs)\b|"
                        r"\b(?:awp|asp|wac)\s*[-+]\s*[0-9.]+\s*%|^\s*(?:%|percent(?:age)?|pct|poc)\s*$", re.I)
PART_WORDS = re.compile(r"\b(?:professional|technical|prof|tech)\.?\s+(?:comp(?:onents?)?|portion|part|only)\b|\b(?:modifiers?|mod)\s*[/-]?\s*(?:26|TC)\b|"
                        r"(?:^|[\s(,/])(?:-26|\(26\)|/26|-?TC)(?=$|[\s),.;:-])", re.I)
ENDS_A_PART = re.compile(r"(?<!\bcare )(?<!\bqualified )(?<!\bother )(?<!\bmedical )(?<!\blicensed )\b(?:prof(?:essional)?|tech(?:nical)?)\.?$", re.I)     # (right before the amount)
_PLACE, _HOSPITAL = _any("pos place site setting"), _any("fac(?:il(?:ity)?)? f hospital inpatient outpatient asc")
_OF_ANOTHER_KIND = re.compile(r"\b(adjusted|discount(ed)?|withhold|special(ty|ists?))\b|\byear [0-9]|\b(next|this) year\b")
_QUANTITY = _any(r"qty quantit\w* billing~units? units?~(?:priced|billed) (?:priced?|per)~units?")
_WHOM = _any(r"specialt\w* specialists? taxonomy providers? clinicians? practitioners? physicians? degrees? credentials? line~of~business lob products? plans? networks? programs? markets? states? "
             r"localit\w* regions? county billing~class ages?")
_WHERE = _any(r"states? localit\w* regions? county markets?")
_PLANS = _any("commercial medicare medicaid hmo ppo pos epo exchange marketplace advantage indemnity")
_ENDS = _any(r"end ends ended ending term\w* expir\w* through thru")
_PAS = _any("pa pas np nps pac aprns? mid~levels? npps? apps? extenders? non~physicians? physicians?~assistants? nurse~practitioners?")
_PHYSICIANS = _any(r"mds? dos? physicians? doctors? dermatolog\w* professional")
_LINE_OF = _any("commercial(?!~(?:st|street|ave|avenue|rd|road|dr|drive|blvd|way|pkwy|plaza)) ppo hmo epo medicaid marketplace")
_A_NOTE = _any("not must may needs? requires? required valid see apply applies members? patients? except excluding includes? including")
_BESIDES = _any(r"codes? service svc billing mods? modifiers? and or of for per the in as from to thru through by with a on effective eff new current proposed total max\w* min\w* standard "
                r"base contract\w* negotiated agreed advantage medicare network plan physicians? md do global non par full short long only jan\w* feb\w* mar\w* apr\w* may june? july? "
                r"aug\w* sep\w* oct\w* nov\w* dec\w* cy fy q[1-4] region area tier")


def _norm(head) -> str:
    """The words of a heading, without its days and years. (An "allowable charge" is no charge: it is what is allowed. POS 11 is the office.)"""
    words = " ".join(re.findall("[a-z0-9%$]+", _DAY.sub(" ", str(head).lower().replace("#", " no "))))
    words = re.sub(r"\bpos ([0-9]{2})\b", lambda m: "nf" if pos_class(m[1]) == "office" else "facility", words)
    words = re.sub(r"\bnon ?office\b", "facility", words)
    return re.sub(r"\b(allow(?:ed|able)) charges?\b", r"\1", words)


def _said(head) -> str | None:
    """What a heading says its column is: one of COLUMNS ('none': another thing), None where it says nothing this page knows, and "?" where it is a fee
    but not plainly a physician's for the whole service: one part's, a PA's, a surgery center's. (Of "Fee Type" or "Facility ID" the last word counts.)"""
    if not isinstance(head, str) or len(head) > 80:
        return None
    words = _norm(head)
    fee = max((m.end() for m in _FEE.finditer(words)), default=0)
    if _IN_WORDS.search(words):
        return "none"
    if re.search(r"\bmod(ifiers?|s)?[1-4]?\b", words):
        return "?" if fee or re.search(r"\b(26|tc)\b", words) else "modifier"
    # (a price at a percent of another one, or for others: 110%, ASP+6%, Rate, specialist, Locality adjusted, Rate year 2; the plan's part and the patient's)
    if re.search("[0-9] ?%", words) or (fee or PLACES.search(words)) and _OF_ANOTHER_KIND.search(words) or _SHARE.search(words) and re.search(r"\ballow", words):
        return "?"
    if "%" in words or _THEIRS.search(words) or _SHARE.search(words) or _COUNTS.search(words) or not fee and _MAY_COUNT.search(words):
        return "none"
    if not fee and _CODES.search(words):
        return "none" if _THAT.search(words) else "code"
    if re.search(r"\b(group|localit\w*|state|county) [0-9]", words) and not fee:        # (a fee for each of them)
        return None
    if _THAT.search(words, fee) or _A_NUMBER.search(words, fee) or not fee and re.search(r"\beff(ective)?\b", words) and not _DAY.search(head):
        return "none"
    place = "office" if _OFFICE.search(words) else "facility" if _FACILITY.search(words) else None
    if place == "office" and _FACILITY.search(_OFFICE.sub(" ", words)):
        return "?"      # (one fee for both, or for which?)
    if re.search(r"\bcodes?\b", words[fee:]):
        return "none" if fee or place else "code"
    return "?" if _PARTS.search(words) else place or ("every" if fee else None)


def _headish(v) -> bool:
    """Whether a cell or a line holds nothing but the words of headings, days and years."""
    if not isinstance(v, str):
        return isinstance(v, date) or isinstance(v, int | float) and not isinstance(v, bool) and bool(_DAY.fullmatch(str(v)))
    if len(v) > 200 or re.search("[0-9][.,][0-9]", _DAY.sub(" ", v)):         # (too long, or with an amount)
        return False
    words = _norm(v)
    for some in (_FEE, _IN_WORDS, _THEIRS, _SHARE, _COUNTS, _MAY_COUNT, _A_NUMBER, _THAT, _PARTS, _CODES, _OFFICE, _FACILITY, _LINE_OF, _BESIDES):
        words = some.sub(" ", words)
    return not re.sub(r"[\s%]|\b[0-9]{1,2}\b", "", words)


def _numbers(head) -> bool:
    """Whether the words over a column say that it holds numbers which are no fee."""
    words = _norm(head)
    return "%" in words or any(some.search(words) for some in (_THEIRS, _SHARE, _COUNTS, _MAY_COUNT, _A_NUMBER))


IN_PLACES = frozenset(("office", "facility"))


def _titled(v) -> set[str]:
    """What a line above or among the fees says of all those below it: the place they are for ("Non-Facility Fee Schedule"; an address can name an office
    as well), and the plans ("Medicare Advantage")."""
    if not isinstance(v, str) or len(v) > 200:
        return set()
    words, plain = _norm(v), _headish(v)
    out = set() if _A_NOTE.search(words) else {*_LINE_OF.findall(words), *re.findall(r"\bmedicare\b" if plain else r"\bmedicare(?= advantage\b)", words)}
    if NOT_OFFICE.search(v):
        out.add("office")
    if plain and _said(v) in ("office", "facility", "?"):
        out |= {place for place, some, of in (("office", _OFFICE, words), ("facility", _FACILITY, _OFFICE.sub(" ", words))) if some.search(of)}
    return out


def _retitled(title: frozenset[str], named: set[str]) -> frozenset[str]:
    """A title goes on until another one says a place, or plans, anew."""
    return frozenset((named & IN_PLACES or title & IN_PLACES) | (named - IN_PLACES or title - IN_PLACES))


# --------------------------------------------------------------------------------------------------- which column is which, and the fees
class _Seen:
    """The first rows of a table that hold a code, and what a column holds by them: that is what at least half of its values are."""

    def __init__(self, part: _Part):
        self.rows = list(islice((cells for _n, cells in part.rows if any(map(_code, cells))), SEEN))
        self.width, self.headed = max(map(len, self.rows), default=0), {n for n, h in enumerate(part.heads) if not _blank(h)}

    def of(self, n: int) -> list:
        return [cells[n] for cells in self.rows if n < len(cells) and not _blank(cells[n])]

    def _most(self, values: list, test) -> int:
        good = sum(1 for v in values if test(v))
        return good if 2 * good >= len(values) else 0

    def codes(self, n: int) -> int:
        return self._most(self.of(n), _code)

    def money(self, n: int) -> int:
        """(A column of 0, 10 and 90 counts the days after a procedure; one or two such numbers can be fees.)"""
        values = self.of(n)
        if len(values) > 2 and {str(v).strip().upper().lstrip("0") for v in values} <= DAYS_AFTER:
            return 0
        return self._most(values, lambda v: _amount(v) and not _code(v))

    def fees(self, n: int) -> bool:
        """Whether it could be a column of fees: its amounts stand under a heading, or in more than half of the rows. (Else those rows have a cell too many.)"""
        return bool(self.money(n)) and (n in self.headed or 2 * len(self.of(n)) > len(self.rows))

    def moved(self, n: int) -> bool:
        """Whether amounts with cents fill it in most rows, but for the end of one cut at its comma (1 | 234.50). Under a heading of words or days, the cells
        do not stand below their own headings then."""
        return n in self.headed and 2 * sum(1 for cells in self.rows if n < len(cells) and _moved(cells[n]) and not (
            n and isinstance(cells[n], str) and _CUT.fullmatch(f"{cells[n - 1]},{cells[n]}"))) > len(self.rows)

    def marks(self, n: int) -> set[str]:
        """The modifiers of a column that holds nothing else."""
        said = {m for v in self.of(n) for m in _modifiers(v)}
        return said if said <= MODIFIERS else set()


def _gives(cells: list) -> bool:
    """Whether a row holds a code in one cell and an amount in another."""
    at = next((n for n, v in enumerate(cells) if _code(v)), None)
    return at is not None and any(_amount(v) for n, v in enumerate(cells) if n != at)


def _given(v) -> bool:
    """Whether a cell holds a code, several codes or an amount, as no heading does. (A year is none, nor is the 26 of a part.)"""
    if isinstance(v, str):
        v = v.strip()
        return bool(_code(v) or _several(v) or MONEY.fullmatch(v) or re.fullmatch("[0-9][0-9.,]*", v) and v != "26" and not _DAY.fullmatch(v))
    return isinstance(v, int | float) and v != 26 and not _headish(v)


def _headings(rows: list[tuple[int, list]]) -> list[tuple[int, int, int]]:
    """(the first row, the one that names the columns, the last) of each heading of a sheet: a row of several cells, none of them a code or an amount, that
    names a column of codes; among the fees one that names a fee behind another word is enough (Drug, Rate). Where none names the codes above the first
    fee: the row there that names the most kinds of column, else words right above the first code."""
    filled = [[v for v in cells if not _blank(v)] for _n, cells in rows]
    first = next((i for i, (_n, cells) in enumerate(rows) if _gives(cells)), len(rows))
    said = {i: [_said(v) for v in of] for i, of in enumerate(filled) if len(of) > 1 and not any(map(_given, of))}
    tops = [i for i, kinds in said.items() if "code" in kinds and (A_FEE & set(kinds) or any(k == "code" and _headish(v) for k, v in zip(kinds, filled[i])))
            or i > first and kinds[0] not in A_FEE and any(k in A_FEE and _headish(v) for k, v in zip(kinds, filled[i]))]
    if not tops or tops[0] > first:
        some = {i: set(said[i]) - {None, "none", "?"} for i in range(max(0, first - HEADING_ROWS), first) if i in said}
        best = max(some, key=lambda i: (len(some[i]), i), default=-1)
        if best >= 0 and len(some[best]) < 2 and "code" not in some[best]:
            best = next((i for i, of in enumerate(filled) if any(map(_code, of))), 0) - 1
            best = best if best in some and any(isinstance(v, str) and re.search("[A-Za-z]", v) for v in filled[best]) else -1
        tops = [best, *tops] if best >= 0 else tops
    out, end = [], -1
    for top in tops:
        if top > end:
            at = next((n for n, v in enumerate(rows[top][1]) if _said(v) == "code"), 0)
            low = high = top
            while low > max(end + 1, top - 2) and _goes_on(rows, low - 1, low, top, at):
                low -= 1
            while high < min(len(rows) - 1, top + 2) and _goes_on(rows, high + 1, high, top, at):
                high += 1
            out.append((low, top, high))
            end = high
    return out


def _goes_on(rows: list[tuple[int, list]], i: int, beside: int, top: int, at: int) -> bool:
    """Whether a row is one more of a heading's (`top`, whose cell `at` stands over the codes): words of headings right beside it, and nothing over the
    codes but more of their own name. (A title begins in the first cell and is alone there.)"""
    n, cells = rows[i]
    filled, over = [v for v in cells if not _blank(v)], cells[at] if at < len(cells) else None
    return abs(n - rows[beside][0]) == 1 and all(_headish(v) and not _given(v) for v in filled) and (
        _blank(over) or len(filled) > 1 and _said(f"{over} {rows[top][1][at]}") == "code")


def _over(block: list[list]) -> list:
    """The words over each column, of a heading's rows. Words that stand over several columns are in the first of their cells alone."""
    if len(block) == 1:
        return block[0]

    def placed(words: str) -> bool:
        return bool(_OFFICE.search(_norm(words)) or _FACILITY.search(_norm(words)))
    out = [""] * max(map(len, block))
    for k, cells in enumerate(block):
        last = ""
        for n in range(len(out)):
            v, below = _shown(cells[n], 60) if n < len(cells) else "", " ".join(_shown(of[n], 60) for of in block[k + 1:] if n < len(of))
            if v:
                last = v if _said(v) not in ("code", "modifier") and not _IN_WORDS.search(_norm(v)) else ""
            elif below and not (placed(last) and placed(below)):
                v = last
            if v.lower() != out[n].lower():
                out[n] = f"{out[n]} {v}".strip()
    return out


def _low(heads: Iterable) -> list[str]:
    words = [_shown(h, 60).lower() for h in heads]
    while words and not words[-1]:
        words.pop()
    return words


def _tables(table: _Table) -> list[_Part]:
    """The tables of a sheet or a CSV, one below the other: each begins at a heading of its own, or where a title among the fees says another place or other
    plans. The same heading under the same title once more, as on a new page, goes on with its table. A row or two with a code above the first heading are
    no table."""
    rows, blocks, known = table.rows, _headings(table.rows), {}
    first, ends = blocks[0][0] if blocks else 0, {low: high + 1 for low, _top, high in blocks}
    few = any(_code(v) for _n, cells in rows[:first] for v in cells) and sum(1 for _n, cells in rows[:first] if _gives(cells)) < 3
    out = [_Part(rows[:first], unused=ABOVE)] if few else []
    head, heads, loose, title, named, now, i = [], [], [], table.title, set(), None, first if few else 0
    while i < len(rows):                # (`loose`: what stands between the last fee and the next one; `now`: the rows of the table the fees belong to)
        if i in ends:
            loose, head, now = [*loose, *head], rows[i:ends[i]], None
            heads, i = _over([cells for _n, cells in head]), ends[i]
            continue
        n, cells = rows[i]
        i += 1
        if not any(_code(v) or _several(v) for v in cells):
            names = set().union(*map(_titled, cells))
            if names:
                named, now = named | names, None
            (loose if now is None else now).append((n, cells))
            continue
        if now is None:
            title, named = _retitled(title, named), set()
            at = known.setdefault((title, *_low(heads)), len(out))
            if at > MAX_TABLES:
                raise CannotSave(MANY_TABLES)
            if at == len(out):
                out.append(_Part([], heads, tuple(head), title))
                head = []
            now = out[at].rows
            now += [*head, *loose]
            head, loose = [], []
        now.append((n, cells))
    if head or loose:
        out = out or [_Part([], heads, tuple(head), title)]
        out[-1].rows.extend(loose if out[-1].head == tuple(head) else [*head, *loose])
    return out


def _beside(part: _Part) -> list[_Part]:
    """The tables that stand side by side in one (CPT, Fee, CPT, Fee), a table alone as it is. Those with the same words over them are one."""
    seen, heads = _Seen(part), list(part.heads)
    codes = [n for n in range(seen.width) if (_said(heads[n]) if n < len(heads) else None) in ("code", "modifier", None) and seen.codes(n)]
    width = max(max((len(cells) for _n, cells in part.rows), default=0), len(heads))
    each = [(n - codes[0], after - codes[0]) for n, after in zip(codes, [*codes[1:], width + codes[0] if codes else 0])]
    if len(each) < 2 or not all(any(map(seen.money, range(n + 1, b))) for n, (_a, b) in zip(codes, each)):
        return [part]
    out: list[_Part] = []
    for a, b in each:
        rows = [(n, cells[a:b]) for n, cells in part.rows if any(not _blank(v) for v in cells[a:b])]
        if out and _low(heads[a:b]) in ([], _low(heads[:each[0][1]])):
            out[0].rows.extend(rows)
        else:
            out.append(part._replace(rows=[(n, [None] * a + cells) for n, cells in rows], heads=[None] * a + heads[a:b], head=() if out else part.head))
    return out


def _as_one(part: _Part) -> _Part:
    """Several columns of modifiers as one, where the first of them stands: a fee is the reading's whichever of them says 26. (A column of
    codes may be headed "CPT/Mod".) Several of codes likewise, where no row fills in two of them (CPT, HCPCS). And a column of nothing but dollar signs
    gives its heading to the one right of it."""
    rows, heads = part.rows, list(part.heads)
    for n in range(len(heads) - 1, -1, -1):
        signs = {str(cells[n]).strip() for _n, cells in rows[:SEEN] if n < len(cells) and not _blank(cells[n]) and any(map(_code, cells))}
        if heads[n] and signs == {"$"} and (n + 1 == len(heads) or _blank(heads[n + 1])):
            heads[n:n + 2] = [None, heads[n]]
    for kind in ("modifier", "code"):
        of = [n for n, h in enumerate(heads) if _said(h) == kind]
        if kind == "modifier":
            of = [n for n in of if not any(_code(cells[n]) for _n, cells in rows[:SEEN] if n < len(cells))]
        if len(of) < 2 or kind == "code" and any(sum(1 for n in of if n < len(cells) and not _blank(cells[n])) > 1 for _n, cells in rows):
            continue

        def one(cells: list) -> list:
            here = [cells[n] for n in of if n < len(cells) and not _blank(cells[n])]
            said = here[0] if len(here) == 1 else " ".join(m for v in here for m in _modifiers(v))
            return [said if n == of[0] else None if n in of else v for n, v in enumerate(cells)] if here else cells
        rows = [(n, one(cells)) for n, cells in rows]
        heads = [", ".join(_shown(heads[i], 60) for i in of) if n == of[0] else None if n in of else h for n, h in enumerate(heads)]
    return part._replace(rows=rows, heads=heads)


def _layout(part: _Part) -> dict[str, int]:
    """What each column is, {what: its number}: as its heading says it, and where the headings do not, by the values. Of several that could be the
    same thing none is taken. Nor is a fee where one more column holds amounts and nothing says what they are: the person is asked."""
    seen, said, words = _Seen(part), {n: _said(h) for n, h in enumerate(part.heads)}, {n: _norm(h) for n, h in enumerate(part.heads) if isinstance(h, str)}
    # ("Medicare Rate" beside "Commercial Rate" is what the insurer pays for its Medicare plans, not Medicare's own fee)
    lines = {" ".join(_LINE_OF.sub(" ", w).split()) for w in words.values() if _LINE_OF.search(w)}
    said |= {n: "?" for n, w in words.items() if said[n] == "none" and "medicare" in w.split() and " ".join(w.replace("medicare", " ").split()) in lines}
    said |= {n: "facility" for n, w in words.items() if w == "f" and "office" in said.values()}
    said |= {n: "none" for n in said if said[n] in AMOUNTS and _all_places(seen.of(n))}      # ("F/NF")
    unsaid, out = [n for n in range(seen.width) if said.get(n) is None], {}
    for of in ([n for n in said if said[n] == "code"], [n for n in said if said[n] == "modifier"], unsaid):        # ("CPT/Mod" is a column of codes)
        if some := [n for n in of if seen.codes(n)]:
            if of is not unsaid or len(some) == 1:
                out["code"] = max(some, key=lambda n: (seen.codes(n), -n))
            break
    mods = [n for n in said if said[n] == "modifier" and n != out.get("code")] or [n for n in range(seen.width) if n != out.get("code") and (marks := seen.marks(n)) and (
        "TC" in marks or "component" in words.get(n, "") or any(str(v).strip().lower() == "global" for v in seen.of(n)) or said.get(n) is None and (any(m[0].isalpha() for m in marks) or any(str(v).strip() == "26" for v in seen.of(n))))]
    if len(mods) == 1:
        out["modifier"] = mods[0]
    fees = {kind: [n for n in said if said[n] == kind and n not in mods] for kind in AMOUNTS}
    if not any(fees.values()):
        of = [n for n in unsaid if n not in mods and seen.money(n)]
        fees["every"] = of if len(of) < 2 else [n for n in of if seen.fees(n)]
    for kind, of in fees.items():
        of = of if len(of) < 2 else [n for n in of if seen.money(n)]
        if len(of) == 1:
            out[kind] = of[0]
    if "office" in out and "facility" in out:
        out.pop("every", None)      # (it would stand for no place)
    more = [n for n, what in said.items() if what in (*AMOUNTS, "?") and n not in out.values() and n not in mods and not seen.of(n)]      # (a new fee on a few rows)
    if any(seen.fees(n) and said.get(n) != "none" or seen.moved(n) and not _numbers(words.get(n, "")) for n in range(seen.width)
           if n not in out.values() and n not in mods) or more and any(
            n < len(cells) and _amount(cells[n]) for _n, cells in part.rows for n in more):
        out = {kind: n for kind, n in out.items() if kind not in AMOUNTS}
    return out


def _laid_out(table: _Table) -> list[_Part]:
    """The tables of a sheet or a CSV, each with what its columns are."""
    out = []
    for part in _tables(table):
        lengths = Counter(len(cells) for _n, cells in part.rows[:SEEN])
        most = max(max(lengths.items(), key=lambda x: x[::-1], default=(0, 0))[0], max((n + 1 for n, h in enumerate(part.heads) if not _blank(h)), default=0))
        odd = {n: OTHER_COUNT for n, cells in part.rows if n in table.odd or table.text and len(cells) > most}
        out += [of._replace(says=_layout(of)) for of in map(_as_one, _beside(part._replace(odd=odd)))]
    return out


def _main(parts: list[_Part]) -> _Part:
    """The table with the most fees: the one the page shows, and the one a person's word on the columns is for."""
    return parts[0] if len(parts) == 1 else max(parts, key=lambda part: 0 if part.unused else 1 + sum(1 for _n, cells in part.rows if _gives(cells)), default=_Part([]))


def _by_title(parts: list[_Part]) -> list[_Part]:
    """What the titles over the tables say of their fees. One fee for every place under a title that names a place ("Non-Facility Fee Schedule") is that
    place's where another title names the other one; else the person says it. Under titles for different plans the person says whether the largest table is
    the contract's, and the others are left out."""
    main, both = _main(parts), IN_PLACES <= set().union(*(part.title for part in parts))
    plans = main.title - IN_PLACES

    def others(part: _Part) -> bool:
        of = part.title - IN_PLACES
        return of != plans and not (of and plans and (of <= plans or plans <= of)) and any(_gives(cells) for _n, cells in part.rows)
    whose = any(map(others, parts))

    def one(part: _Part) -> _Part:
        mine = part.title & IN_PLACES
        if part.unused is None and others(part):
            return part._replace(unused=OTHER_PLANS)
        if whose and part is main:
            return part._replace(says={what: n for what, n in part.says.items() if what not in AMOUNTS}, asks=WHOSE_FEES)
        if not mine or "every" not in part.says or IN_PLACES & set(part.says):
            return part
        says = dict(part.says)
        at = says.pop("every")
        return part._replace(says=says | {next(iter(mine)): at}) if both and len(mine) == 1 else part._replace(says=says, asks=ONE_PLACE)
    return [one(part) for part in parts]


def _apart(table: _Table, part: _Part, is_what: dict[str, int]):
    """What the other cells of a row say of its fee: a function that gives (why nobody can tell it, or None; the place the row says it is for, or None).
    An amount with cents where a column holds words, or nothing as a rule, says that the cells have moved; another code, that the row is for both."""
    if part.lines:
        return lambda n, cells: (part.odd.get(n), None)
    seen, used, heads = _Seen(part), set(is_what.values()), {n: h if isinstance(h, str) else "" for n, h in enumerate(part.heads)}
    others = [n for n in range(MAX_COLUMNS) if n not in used]
    words, says = {n: _norm(heads.get(n, "")) for n in others}, {n: _said(heads.get(n)) for n in others}
    moved = [n for n in others if not (_numbers(words[n]) or seen.codes(n) or (2 * seen.money(n) > len(seen.rows) if _IN_WORDS.search(words[n]) else seen.fees(n)))]
    codes = [n for n in others if says[n] == "code" or says[n] is None and (not words[n] or len({str(v) for v in seen.of(n) if _code(v)}) > 1)]
    places = [n for n in others if _PLACE.search(words[n]) or _all_places(seen.of(n))]
    threes = {n for n in others if (of := seen.of(n)) and 2 * sum(1 for v in of if re.fullmatch("[0-9]{3}", str(v).strip())) >= len(of)}
    counts, prices = [n for n in others if _QUANTITY.search(words[n])], used | {n for n in others if says[n] in (*AMOUNTS, "?")}
    billed = [n for n in others if says[n] in (None, "none") and (of := {str(v).strip().upper() for v in seen.of(n)}) and "G" in of and {"G"} < of <= {"G", "P", "T"}]

    def told(n: int, cells: list) -> tuple[str | None, str | None]:
        code = _code(cells[is_what["code"]]) if is_what.get("code", MAX_COLUMNS) < len(cells) else None
        if code and any(i < len(cells) and (other := _code(cells[i])) and other[0] != code[0] for i in codes):
            return SEVERAL, None
        if n in part.odd:
            return part.odd[n], None
        if table.text and _cut(cells, is_what, heads, threes, prices, n in table.wide) or any(i < len(cells) and _moved(cells[i]) for i in moved):
            return OTHER_COUNT, None
        if any(i < len(cells) and not _blank(cells[i]) and re.fullmatch(r"[0-9.]+", str(cells[i]).strip()) and float(cells[i]) != 1 for i in counts):
            return SEVERAL_UNITS, None
        if any(i < len(cells) and str(cells[i]).strip().upper() in ("P", "T") for i in billed):         # (global, professional, technical)
            return A_PART, None
        said = {_place(cells[i]) for i in places if i < len(cells) and not _blank(cells[i])} - {"both"}
        return (OTHER_PLACE, None) if None in said or len(said) > 1 else (None, next(iter(said), None))
    return told


OURS, OF_PAS = "a physician", "a pa or np"


def _whom(v, words: str) -> str:
    """Whom a cell says that a fee is for: "" for everyone, OURS for physicians and dermatology, OF_PAS, else its own words. (`words`: its heading. PA and
    MD are two states as well.)"""
    said = " ".join(re.findall("[a-z0-9]+", str("" if v is None else v).lower()))
    if re.fullmatch(r"|n a|na|none|both|y|n|yes|no|true|false|(all|any|every)(?! others?\b)( \w+)?", said):
        return ""
    if _WHERE.search(words):
        return said
    pas = _PAS.search(said)
    return OURS if _PHYSICIANS.search(_PAS.sub(" ", said)) else OF_PAS if pas else said


def _drugs(words: str, values: Iterable[str]) -> bool:
    """Whether a column of products names drugs, and no plans."""
    return not _WHOM.search(re.sub(r"\bproducts?\b", "", words)) and not any(_PLANS.search(_norm(v)) for v in values)


def _last_day(v) -> str:
    """The day a cell holds, as 2026-12-31; "" for none."""
    said = v.strftime("%Y-%m-%d") if isinstance(v, date) else str("" if v is None else v).strip()
    if m := re.match(r"([0-9]{1,2})[/.-]([0-9]{1,2})[/.-]([0-9]{4}|[0-9]{2})\b", said):
        return f"{m[3] if len(m[3]) == 4 else '20' + m[3]}-{int(m[1]):02d}-{int(m[2]):02d}"
    m = re.match(r"((?:19|20|21|99)[0-9]{2})-?([01][0-9])-?([0-3][0-9])\b", said)
    return "-".join(m.groups()) if m else ""


def _for_whom(part: _Part, used: set[int]):
    """Whom the fee of a row is for, by the columns that say it (Specialty, Provider type, State, Line of business, the day it ends): a function that gives
    "" for everyone's, OURS, OF_PAS, else what they say. A column says it only where its rows differ."""
    rows, seen, says = [] if part.lines else [cells for _n, cells in part.rows if any(map(_code, cells))], _Seen(part), []
    for n, head in enumerate(part.heads if rows else ()):
        words = _norm(head) if isinstance(head, str) else ""
        if n in used or _FEE.search(words) or not (_ENDS.search(words) or _WHOM.search(words)):
            continue
        here = {str(v): v for cells in rows for v in [cells[n] if n < len(cells) else None]}
        if _ENDS.search(words) and (days := [day for v in here.values() if (day := _last_day(v))]):
            last = max(days) if len(days) == len(here) else "9"
            of = {said: "" if day in ("", last) else f"until {day}" for said, v in here.items() for day in [_last_day(v)]}
        elif not _WHOM.search(words) or _drugs(words, here) or seen.money(n) and (re.search("[0-9]", words) or not _WHERE.search(words) and not re.search(r"\bspecial", words)
                                                           or any(re.search("[.$]", str(v)) for v in seen.of(n))):
            continue            # (a column of fees or of another number)
        else:
            of = {said: _whom(v, words) for said, v in here.items()}
        if len(set(of.values())) > 1 or OF_PAS in of.values():
            says.append((n, of))

    def told(cells: list) -> str:
        said = [who for n, of in says if (who := of.get(str(cells[n] if n < len(cells) else None), ""))]
        return OF_PAS if OF_PAS in said else "; ".join(who for who in said if who != OURS) or (OURS if said else "")
    return told


PLACE_WORDS = set("office non fac nonfac facility nonfacility nf f both all any only or and hospital inpatient outpatient asc".split())


def _all_places(values: list) -> bool:
    """Whether a column holds nothing but the names of places: Office and Facility, NF and F. (F alone can be anything.)"""
    words = {w for v in values for w in _norm(v).split()}
    return bool(words - {"f"}) and words <= PLACE_WORDS


def _place(v) -> str | None:
    """The place of service that a cell names, by its code (11, 22) or in words: office, facility or both; None where that is not plain."""
    said = " ".join(re.sub(r"\.0$", "", str(v)).lower().split())
    if re.fullmatch(r"[0-9]{1,2}(\W+[0-9]{1,2})*", said):
        of = {pos_class(n.zfill(2)) for n in re.findall("[0-9]+", said)}
    else:
        words = _norm(said[:80])
        of = {"office"} if _OFFICE.search(words) else set()
        of |= {"facility"} if _HOSPITAL.search(_OFFICE.sub(" ", words)) else set()
        of |= {"office", "facility"} if re.search(r"\b(both|all|any|every)\b", words) else set()
    return "both" if len(of) > 1 else next(iter(of), None)


def _moved(v) -> bool:
    return isinstance(v, str) and bool(MONEY.fullmatch(v.strip())) or isinstance(v, float) and v != round(v)


def _cut(cells: list, is_what: dict[str, int], heads: dict[int, str], threes: set[int], prices: set[int], wide: bool) -> bool:
    """Whether a fee was cut at its own comma: 17311,1,234.50 under CPT,Fee,Notes has no cell too many. The three digits right of a fee are another
    column's own where that holds such numbers: another fee (`prices`) or a charge not many times as high, or most of its values by a heading that
    says numbers. Never in a row that is wider than the others (`wide`)."""
    for n in (n for kind, n in is_what.items() if kind in AMOUNTS and n + 1 < len(cells)):
        head, tail = " ".join(str(cells[n]).split()).removeprefix("$").strip(), str(cells[n + 1] or "").strip()
        if re.fullmatch("[0-9]{1,3}", head) and re.fullmatch(r"[0-9]{3}(\.[0-9]+)?", tail):
            times, words = float(tail) / (float(head) or 1), _norm(heads.get(n + 1) or "")
            own = times < 5 if n + 1 in prices else times < 10 if _THEIRS.search(words) or _SHARE.search(words) else (
                _numbers(words) and n + 1 in threes and "." not in tail and float(head) >= 10)
            if wide or not own:
                return True
    return False


def _said_of(words: str) -> str | None:
    """Why the words of a row say that its amount is not the fee of the whole service: it is for one part of it (a professional component, a TC; both of
    them are the whole), or a percent of another price."""
    if len(words) > 2_000:
        return None
    parts = {re.sub("[^a-z]", "", said.lower())[:4] for said in PART_WORDS.findall(words)}
    return A_PART if parts and not {"prof", "tech"} <= parts else A_PERCENT if PERCENT_OF.search(words) else None


def _reading(table: _Table, chosen: dict[str, int] | None) -> Reading:
    """The fees of a file and what became of each of its rows. The page shows the columns of the table with the most fees, and what a person says of them is
    for that table alone: the others go by their own headings, or are left out."""
    parts = _by_title(_laid_out(table) if table.parts is None else table.parts)
    main = _main(parts)
    left, given, amounts, whose, rows_n = defaultdict(list), [], defaultdict(lambda: defaultdict(set)), defaultdict(set), 0
    for part in parts:
        is_what = chosen if chosen is not None and part is main else part.says
        apart, used = _apart(table, part, is_what), set(is_what.values())
        whom = _for_whom(part, used)
        for n, cells in part.rows if part is main else [*part.head, *part.rows]:
            rows_n += 1
            why, place = apart(n, cells)
            way, got = _row(cells, is_what, used, part.unused or why)
            if way and place:       # (the row's own word: a fee for every place is for that one)
                got = {place: cents for kind, cents in got.items() if kind in ("", place)}
                way, got = (way, got) if got else (None, OTHER_PLACE)
            if way is None:
                left[got if got != NOT_SURE else part.asks if part is main else OTHER_TABLE].append(n)
                continue
            given.append((n, way, got, whom(cells)))
            whose[way].add(given[-1][3])

    def anothers(way: tuple[str, str], who: str) -> bool:
        """Whether a row's fee is for some only, and not the contract's for all the file says: a PA's; one beside a physician's own; one of a code that
        only they have. (Where a code has the same fee for each of them it is everyone's, and with two fees it has none: `two`.)"""
        return who == OF_PAS or who not in ("", OURS) and (OURS in whose[way] or len(whose[way] - {OF_PAS}) == 1)
    left[FOR_SOME] += [n for n, way, _got, who in given if anothers(way, who)]
    given = [(n, way, got) for n, way, got, who in given if not anothers(way, who)]
    for _n, way, got in given:
        for where, cents in got.items():
            amounts[way][where].add(cents)
            amounts[way]["alone" if len(got) == 1 and not where else "placed" if "" not in got else "both"].add(cents)

    def two(of: dict[str, set[Fee]]) -> bool:
        """Whether a code has two fees for one place, or one for every place and another for some: which of them is the contract's?"""
        return any(len(of[where]) > 1 for where in ("", "office", "facility")) or bool(of["alone"] and of["placed"]) and len(of["alone"] | of["placed"]) > 1
    fees: dict[tuple[str, str, str], Fee] = {}
    for n, way, got in given:
        if two(amounts[way]):       # (all of a code's rows)
            left[TWO_FEES].append(n)
        else:
            fees.update({(*way, where): cents for where, cents in got.items()})
    seen, heads = [cells for _n, cells in main.rows if len(cells) > 1 or not main.lines][:SEEN], [_shown(h, 60) for h in main.heads]
    what = {n: kind for kind, n in (main.says if chosen is None else chosen).items()}
    columns = []
    for n in range(max(map(len, [heads, *seen]))):
        head = heads[n] if n < len(heads) else ""
        samples = list(islice((_shown(cells[n], 40) for cells in seen if n < len(cells) and not _blank(cells[n])), 3))
        if head or samples:
            columns.append({"n": n, "head": head or f"Column {n + 1}", "samples": samples, "column": what.get(n, "none")})
    return Reading(None, table.sheets, table.sheet, columns, rows_n, rows_n - sum(map(len, left.values())), fees,
                   sorted(({"why": why, "n": len(of), "rows": sorted(set(of))[:5]} for why, of in left.items() if of), key=lambda r: (-r["n"], r["why"])))


def _row(cells: list, is_what: dict[str, int], used: set[int], odd: str | None) -> tuple[tuple[str, str] | None, dict[str, Fee] | str]:
    """((code, part), {place: cents}) of a row, or (None, why it gives no fee)."""
    def cell(what: str):
        n = is_what.get(what)
        return cells[n] if n is not None and n < len(cells) else None
    code = _code(cell("code"))
    if not code:
        some = [cell("code")] if "code" in is_what else cells
        if any(map(_several, some)):
            return None, SEVERAL
        if any(isinstance(v, str) and len(v) < 2_000 and A_CODE.search(v.upper()) for v in some) and any(
                _amount(v) or v in some and isinstance(v, str) and any(map(MONEY.fullmatch, v.split())) for v in cells):
            return None, NOT_SURE if any(map(_code, some)) else IN_WORDS
        return None, NO_CODE if "code" in is_what or not any(map(_code, cells)) else NOT_SURE
    said = {*code[1], *_modifiers(cell("modifier"))}
    if said - {"26", "TC"} or len(said) > 1:
        return None, OTHER_MODIFIER
    if odd and not (said and odd == A_PART):
        return None, odd
    why = next((of for n, v in enumerate(cells) if n not in used and isinstance(v, str) and (of := _said_of(v))), None)
    if why and not (said and why == A_PART):
        return None, why
    got = {kind: _cents(cell(kind)) for kind in AMOUNTS if kind in is_what}
    if not got:
        return None, NOT_SURE if any(_amount(v) for n, v in enumerate(cells) if n not in used) else NO_AMOUNT
    good = {"" if kind == "every" else kind: cents for kind, cents in got.items() if not isinstance(cents, str)}
    # (of a row's two amounts one can be no fee, as where a service is never given in an office: the other one counts)
    why = next((r for r in (BELOW_ZERO, TOO_MUCH, ZERO, NOT_A_NUMBER) if r in got.values()), NO_AMOUNT)
    return ((code[0], "".join(said)), good) if good else (None, why)


# ============================================================================================ the contracts on file, and their fees
class Contract:
    """One contract as a person saved it: whom it holds, when, and what it agrees for one unit of a code row."""

    def __init__(self, row: dict):
        self.row, self.id, self.terms = row, row["contract_id"], json.loads(row["terms"])
        self.rank, self.starts, self.ends = SCOPES.index(row["scope"]), row["starts"], row["ends"]
        self.after = (date.fromisoformat(self.ends) + timedelta(1)).isoformat() if self.ends else ""        # the first day it holds no more
        self.fees: dict[tuple[str, str, str], Fee] = {}
        self.except_ = [(_ranges(e["codes"]), e["pct"]) for e in self.terms.get("except", ())]

    def holds(self, p: dict) -> bool:
        """Whether a plan on file is one of those it is for: a fold of small plans too, where its price list or its line of business is."""
        r = self.row
        if r["scope"] == "insurer":
            return (p["insurer"], p["lob"]) == (r["insurer"], r["lob"])
        return p["plan_key" if r["scope"] == "plan" else "list_id"] == r["scope_id"]

    def on(self, day: str) -> bool:
        return self.starts <= day and (not self.ends or day <= self.ends)

    def meets(self, starts: str, ends: str) -> bool:
        return (not ends or self.starts <= ends) and (not self.ends or starts <= self.ends)

    def state(self, today: str) -> str:
        return "draft" if not self.row["used_at"] else "ahead" if today < self.starts else "now" if self.on(today) else "past"

    def pct(self, code: str) -> int | float:
        """The percent of Medicare's fee it pays for a code: the first exception that holds the code, else its own."""
        return next((pct for ranges, pct in self.except_ if any(low <= code <= high and _kind(code) == _kind(low) for low, high in ranges)),
                    self.terms["pct"])

    def fee(self, c: dict, year: str, medicare: dict[str, int]) -> tuple[Fee, Fee] | None:
        """(the lower, the higher) it agrees for one unit on a code row in a year of service: two fees for a clinician nobody names, else one
        twice; None where it has none. `medicare`: Medicare's own fee there by year, a physician's."""
        if self.row["kind"] == "fees":
            whole, pct = fee_for(self.fees, c["code"], c["part"], c["place"]), 100
        else:
            whole, pct = medicare.get(self.terms["medicare_year"] or year) if c["place"] != "center" else None, self.pct(c["code"])
        if not whole:
            return None
        # (percents have two decimals at most; rounded once, at the end: to the cent, or to its hundredth where the fee has parts of one)
        fine = 1 if isinstance(whole, int) else 100
        physician = im.rounded(round(fine * whole) * round(100 * pct), 100 * 100)
        pa_np = im.rounded(round(fine * whole) * round(100 * pct) * round(100 * self.terms["pa_np_pct"]), 100 ** 4)
        low, high = {"pa_np": (pa_np, pa_np), "unnamed": (pa_np, physician)}.get(c["clinician"], (physician, physician))
        return None if low <= 0 else (low, high) if fine == 1 else (low / fine, high / fine)


def fee_for(fees: dict, code: str, part: str, place: str) -> Fee | None:
    """The fee of a list for a service: for its place, else for every place. A surgery center's own claim is for the use of its room, which no
    clinician's fee is for."""
    return None if place == "center" else fees.get((code, part, place)) or fees.get((code, part, ""))


def _on_file(conn: sqlite3.Connection, where: str = "used_at IS NOT NULL", params=()) -> list[Contract]:
    """The contracts not taken away (those in use, when nothing else is asked), each with its fees for the codes the practice was paid."""
    if not read._has(conn, "contract_schedules"):
        return []
    out = [Contract(r) for r in read._rows(conn, f"SELECT * FROM contract_schedules WHERE removed_at IS NULL AND {where} ORDER BY contract_id", params)]
    for c in out:
        if c.row["kind"] == "fees":
            c.fees = {(code, part, place): cents for code, part, place, cents in conn.execute(
                """SELECT f.code, f.part, f.place, f.cents FROM (SELECT DISTINCT code FROM imap_cells) x
                   JOIN contract_fees f ON f.contract_id = ? AND f.code = x.code""", (c.id,))}
    return out


# ================================================================================================= the check, payment by payment
AS_AGREED, UNDER, OVER = "at_n", "under_n", "over_n"
ALONE = 0.2             # of the payments at a price, those for the procedure alone: from here on it is the plan's whole price, not a second procedure's


def to_cent(fee: Fee) -> int:
    """A fee in whole cents, as an answer gives it."""
    return fee if isinstance(fee, int) else im.rounded(round(100 * fee), 100)


def by_unit(fee: Fee, units: int) -> int:
    """What a line paid exactly as agreed comes to for one unit, as the map keeps it (imap_lines.per_cents): the whole line is rounded to the cent
    once, then divided by its units. Four units at $0.144 are $0.58, so 15 cents each."""
    return fee if isinstance(fee, int) else im.rounded(im.rounded(round(100 * fee) * units, 100), units)


def judge(per: int, fee: tuple[Fee, Fee], charge: int | None, units: int) -> tuple[str, int]:
    """(as agreed, under or over, what was expected for one unit) of a payment: `per` allowed for one unit, beside the fee or the line's own
    charge for one unit where that is lower. (An insurer may round a drug's fee for one unit before it counts the units: that is as agreed too.)"""
    own = im.rounded(charge, units) if charge and charge > 0 else None
    low, high, *for_one = (min(f, own) if own else f for f in (*(by_unit(f, units) for f in fee), *map(to_cent, fee)))
    for price in (low, high, *for_one):
        if im._same_price(per, price):
            return AS_AGREED, price
    return (UNDER, low) if per < low else (OVER, high) if per > high else (AS_AGREED, per)


def second(per: int, c: dict, year: str, fee: tuple[Fee, Fee], charge: int | None, units: int, beside: bool = True) -> bool:
    """Whether a procedure done beside another that day (imap_lines.beside) was paid as insurers pay a second one: about half (HALF_BAND, as
    detection has it) of what the plan pays for it that year, on either side of a price that moved, or of the contract's fee or the practice's
    own charge where that is lower. The claim itself does not say so where the first procedure is on another claim, and the contract's fee
    is that of a procedure done alone. So such a payment says nothing of the contract: it is counted beside the check, never called short.
    (Half, not "well under": a plan that pays 70 percent of what was agreed is short beside another procedure too.)
    Several of one procedure on a line are second ones after the first, beside another or not: one in full and the others at about half."""
    low, high = (round(100 * x) for x in HALF_BAND)
    own = im.rounded(charge, units) if charge and charge > 0 else fee[0]
    shares = [(units * low, units * high)] * bool(beside) + [(100 + (units - 1) * low, 100 + (units - 1) * high)] * (units > 1)
    return any(least * p <= 100 * per * units <= most * p for p in (*own_prices(c, year), *fee, min(fee[0], own)) for least, most in shares)


def own_prices(c: dict, year: str) -> tuple[int, ...]:
    """What the plan paid on a code row that year by the map: its price, which stands until a newer one shows, and the one before it moved; or
    last year's."""
    ahead = int(year or 0) - int(c["price_year"]) if c["price_year"] else None
    prices = () if ahead is None else (c["price_cents"], c["moved_from_cents"]) if ahead >= 0 else (c["last_cents"],) if ahead == -1 else ()
    return tuple(p for p in prices if p)


class Tally:
    """Payments checked, and their money for all their units."""
    __slots__ = ("lines", "at_n", "under_n", "over_n", "short_cents", "over_cents", "allowed", "expected", "first", "last", "fee", "paid")

    def __init__(self):
        self.lines = self.at_n = self.under_n = self.over_n = self.short_cents = self.over_cents = self.allowed = self.expected = 0
        self.first, self.last, self.fee = "9", "", 0        # fee: for the newest of them (the lower, where nobody names the clinician)
        self.paid: Counter = Counter()                      # {allowed for one unit: payments}

    def add(self, n: int, per: int, units: int, how: str, fair: int, fee: Fee, first: str, last: str) -> None:
        self.lines += n
        setattr(self, how, getattr(self, how) + n)
        self.allowed += n * units * per
        self.expected += n * units * fair
        if how == UNDER:
            self.short_cents += n * units * (fair - per)
        elif how == OVER:
            self.over_cents += n * units * (per - fair)
        if last > self.last:
            self.last, self.fee = last, to_cent(fee)
        self.first = min(self.first, first)
        self.paid[per] += n

    @classmethod
    def of(cls, some: Iterable[Tally]) -> Tally:
        out = cls()
        for t in some:
            for k in ("lines", "at_n", "under_n", "over_n", "short_cents", "over_cents", "allowed", "expected"):
                setattr(out, k, getattr(out, k) + getattr(t, k))
            if t.last > out.last:
                out.last, out.fee = t.last, t.fee
            out.first = min(out.first, t.first)
            out.paid += t.paid
        return out


class Book:
    """The contracts beside plans of the map: which hold a plan, and what the check of its payments says. `drafts`: the drafts too, each judged as
    if it were the only contract. Without any contract nothing is read but whether there is one."""

    def __init__(self, conn: sqlite3.Connection, plans: Iterable[dict], drafts: bool = False, contracts: list[Contract] | None = None):
        self.conn, self.today = conn, runtime.practice_today()
        self.contracts = contracts if contracts is not None else _on_file(conn, "1" if drafts else "used_at IS NOT NULL")
        # {plan: those that hold it: in use, in the order their word counts and then the newest first; the drafts after them}
        self.of: dict[str, list[Contract]] = {p["plan_id"]: sorted(
            sorted((c for c in self.contracts if c.holds(p)), key=lambda c: c.starts, reverse=True),
            key=lambda c: (not c.row["used_at"], c.rank)) for p in plans} if self.contracts else {}
        self.cells: dict[int, dict] = {}                                # the code rows read so far
        self.checked: dict[str, dict[int, Tally]] = defaultdict(dict)   # {contract: {code row: its payments}}
        self.halves: dict[str, Counter] = defaultdict(Counter)          # {contract: {code row: second procedures paid at about half}}
        # {contract: {code row: [payments it has no fee for, allowed, those of them that another contract in use has a fee for]}}
        self.without: dict[str, dict[int, list[int]]] = defaultdict(dict)
        self.behind: dict[str, dict[int, Counter]] = defaultdict(dict)  # {contract: {code row: payments it has a fee for, by the one that checks them first}}
        self._done: set[str] = set()
        self._medicare: dict[int, dict[str, int]] = {}

    def work(self, plan_ids: Iterable[str] | None = None) -> None:
        """Checks every payment of these plans (all of them, when none is named) that a contract's dates hold."""
        ids = [i for i in (self.of if plan_ids is None else plan_ids) if self.of.get(i) and i not in self._done]
        self._done.update(ids)
        if not ids:
            return
        cells = {c["cell_id"]: c for c in read._rows(self.conn, f"""SELECT cell_id, plan_id, code, part, place, clinician, price_year, price_cents,
                                                                         last_cents, moved_from_cents, medicare_years
                                                                  FROM imap_cells WHERE plan_id IN ({read._marks(ids)})""", ids)}
        self.cells |= cells
        self._fees_not_made(cells)
        # Payments are alike where a contract's word on them is: so many days as contracts begin or end part them, not each day
        days = sorted({d for i in ids for c in self.of[i] for d in (c.starts, c.after) if d})
        spans = {c.id: (bisect_right(days, c.starts), bisect_right(days, c.after) if c.after else len(days) + 1) for i in ids for c in self.of[i]}
        span = f"CASE {' '.join(f'WHEN i.day < ? THEN {n}' for n in range(len(days)))} ELSE {len(days)} END"
        # (CROSS JOIN: SQLite then takes the plans' rows first, whatever it guesses of the tables' sizes)
        alike = self.conn.execute(f"""SELECT i.cell_id, i.year, {span}, i.per_cents, i.units, i.charge_cents, i.beside, COUNT(*), MIN(i.day), MAX(i.day)
                                      FROM imap_cells c CROSS JOIN imap_lines i ON i.cell_id = c.cell_id
                                      WHERE c.plan_id IN ({read._marks(ids)}) AND i.priced = 1 AND i.day >= ?
                                      GROUP BY 1, 2, 3, 4, 5, 6, 7""", (*days, *ids, days[0]))
        word: tuple | None = None
        halves = []
        for cell_id, year, at, per, units, charge, beside, n, first, last in alike:
            if (cell_id, year, at) != word:
                word = cell_id, year, at
                says, none, in_use = self._word(cells[cell_id], year,
                                                [c for c in self.of[cells[cell_id]["plan_id"]] if spans[c.id][0] <= at < spans[c.id][1]])
            for contract, fee, after in says:
                if (beside or units > 1 and is_surgical(cells[cell_id]["code"])) and second(per, cells[cell_id], year, fee, charge, units, beside):
                    halves.append((contract, fee, after, cell_id, year, per, units, charge, n, first, last))
                else:
                    self._held(contract, fee, after, cell_id, per, units, charge, n, first, last)
            for left in none:
                left[0] += n
                left[1] += n * units * per
                left[2] += n if in_use else 0
        whole = self._whole_prices({h[3] for h in halves})
        for contract, fee, after, cell_id, year, per, units, charge, n, first, last in halves:
            if any(im._same_price(per, p) and (cell_id, p) in whole for p in own_prices(cells[cell_id], year)):
                self._held(contract, fee, after, cell_id, per, units, charge, n, first, last)
            else:
                self.halves[contract][cell_id] += n

    def _held(self, contract: str, fee: tuple[Fee, Fee], after: list[str], cell_id: int, per: int, units: int, charge: int | None, n: int,
              first: str, last: str) -> None:
        """Payments that are alike, held to a contract's fee. `after`: the others in use that have one too, whose word counts after its."""
        self.checked[contract].setdefault(cell_id, Tally()).add(n, per, units, *judge(per, fee, charge, units), fee[0], first, last)
        for other in after:
            self.behind[other].setdefault(cell_id, Counter())[contract] += n

    def _whole_prices(self, cell_ids: set[int]) -> set[tuple[int, int]]:
        """(code row, one of its prices) where the plan pays that price for the procedure alone as well, by all its payments on file. About half of
        what was agreed can be a plan's whole price. Where nobody is paid it for the procedure alone, the price itself was read on second
        procedures (a repair in a hospital, after the excision of the same day)."""
        paid: dict[tuple[int, int], list[int]] = defaultdict(lambda: [0, 0])     # -> [payments at the price, of those alone]
        for some in (list(cell_ids)[i:i + 500] for i in range(0, len(cell_ids), 500)):
            for cell_id, year, per, beside, n in self.conn.execute(f"""SELECT cell_id, year, per_cents, beside, COUNT(*) FROM imap_lines
                    WHERE priced = 1 AND cell_id IN ({read._marks(some)}) GROUP BY 1, 2, 3, 4""", some):
                for p in own_prices(self.cells[cell_id], year):
                    if im._same_price(per, p):
                        paid[cell_id, p][0] += n
                        paid[cell_id, p][1] += 0 if beside else n
        return {at for at, (n, alone) in paid.items() if alone >= ALONE * n}

    def _word(self, c: dict, year: str, there: list[Contract]) -> tuple[list[tuple[str, tuple[Fee, Fee], list[str]]], list[list[int]], bool]:
        """Of the contracts whose dates hold a payment: ([(the contract that checks it, the fee it is held to, those in use whose word would have come
        after its)], [where it is counted as one without a fee], whether one in use has a fee for it). A payment Medicare has no published fee for in
        its year alone is in none: the check says from which day it reads."""
        says, none, after = [], [], None
        for contract in there:
            fee, in_use = contract.fee(c, year, self._medicare[c["cell_id"]]), bool(contract.row["used_at"])
            if fee is None:
                if not (contract.row["kind"] == "percent" and self._medicare[c["cell_id"]] and not contract.terms["medicare_year"] and c["place"] != "center"):
                    none.append(self.without[contract.id].setdefault(c["cell_id"], [0, 0, 0]))
            elif in_use and after is not None:
                after.append(contract.id)
            else:
                says.append((contract.id, fee, []))
                after = says[-1][2] if in_use else after
        return says, none, after is not None

    def _fees_not_made(self, cells: dict[int, dict]) -> None:
        """Medicare's published fee for one unit on each code row, a physician's, by year. The build works it out for a row it reads a price on
        (imap_cells.medicare_years); for one with too few payments, or of a clinician nobody names, the build's rule is followed here: each
        state's fee, by how many of the row's lines were seen there; the plan's where none of them says, else the practice's."""
        self._medicare |= {i: json.loads(c["medicare_years"] or "{}") for i, c in cells.items()}
        bare = [c for i, c in cells.items() if not self._medicare[i] and not c["price_year"] and not c["part"] and c["place"] != "center"
                and any(x.row["kind"] == "percent" for x in self.of[c["plan_id"]])]
        seen: dict[int | str, Counter] = {}

        def states_of(key: int | str, where: str) -> Counter:
            if key not in seen:
                seen[key] = Counter(dict(self.conn.execute(
                    f"""SELECT o.state, COUNT(*) FROM imap_cells c CROSS JOIN imap_lines i ON i.cell_id = c.cell_id
                        JOIN imap_offices o ON o.office_id = i.office_id WHERE {where} = ? AND o.state IS NOT NULL GROUP BY 1""", (key,))))
            return seen[key]
        for c in bare:
            states = states_of(c["cell_id"], "c.cell_id") or states_of(c["plan_id"], "c.plan_id") or states_of("", "''")
            for year in mpfs.MPFS_YEARS:
                fees = {s: mpfs.medicare_amount(year, s, c["code"], facility=c["place"] == "facility") for s in states}
                if fees and all(fees.values()):
                    self._medicare[c["cell_id"]][year] = im.rounded(sum(n * fees[s] for s, n in states.items()), sum(states.values()))

    # ----------------------------------------------------------------------- what the map's own pages ask (a book without drafts)
    def row(self, c: dict) -> Tally | None:
        """A code row's payments against the contracts in use, one tally of them all; None where none was checked."""
        if not self.of.get(c["plan_id"]):
            return None
        self.work([c["plan_id"]])
        some = [t for x in self.of[c["plan_id"]] if (t := self.checked[x.id].get(c["cell_id"]))]
        return some[0] if len(some) == 1 else Tally.of(some) if some else None

    def fee_now(self, c: dict) -> tuple[int | None, str | None]:
        """(what a contract agrees for one unit on a code row today, None); where none in force today has a fee for it, (the newest fee that was in
        force, its last day). For a clinician nobody names the lower of the two fees, as everywhere."""
        there = [x for x in self.of.get(c["plan_id"], ()) if x.starts <= self.today]
        if not there:
            return None, None
        self.work([c["plan_id"]])
        medicare, was = self._medicare[c["cell_id"]], (None, None)
        for x in there:             # (in the order their word counts)
            to = min(x.ends or self.today, self.today)
            # its last day with a fee: a percent of Medicare's fee of the year of service has none in a year whose fees are not published yet
            for year in range(int(to[:4]), int(x.starts[:4]) - 1, -1):
                if fee := x.fee(c, str(year), medicare):
                    last = min(to, f"{year}-12-31")
                    if last == self.today:
                        return to_cent(fee[0]), None
                    was = max(was, (to_cent(fee[0]), last), key=lambda w: w[1] or "")
                    break
        return was

    def fee_held(self, c: dict) -> int | None:
        """The fee the payments on a code row are held to, by the newest of them; where none was checked, today's."""
        checked = self.row(c)
        fee, until = (checked.fee, None) if checked else self.fee_now(c)
        return None if until else fee

    def _plans_of(self, contract: Contract, plan_ids: Iterable[str] | None) -> set[str]:
        """The plans it holds, or of some plans those, their payments checked."""
        ids = {i for i, of in self.of.items() if contract in of} & set(self.of if plan_ids is None else plan_ids)
        self.work(ids)
        return ids

    def elsewhere(self, contract: Contract, plan_ids: Iterable[str] | None = None) -> list[dict]:
        """[CheckedElsewhere] of a contract, or of some plans' payments alone. A draft has none: it is judged as if it were the only one."""
        ids, lines, names = self._plans_of(contract, plan_ids), Counter(), {c.id: c.row["name"] for c in self.contracts}
        for i, by in self.behind[contract.id].items():
            if self.cells[i]["plan_id"] in ids:
                lines.update(by)
        return [{"contract_id": i, "name": names[i], "lines": n} for i, n in sorted(lines.items(), key=lambda x: (-x[1], names[x[0]], x[0]))]

    def check(self, contract: Contract, plan_ids: Iterable[str] | None = None) -> dict | None:
        """ContractCheck of a contract's payments, or of those of some plans alone."""
        ids = self._plans_of(contract, plan_ids)
        some = {i: t for i, t in self.checked[contract.id].items() if self.cells[i]["plan_id"] in ids}
        without = {i: v for i, v in self.without[contract.id].items() if self.cells[i]["plan_id"] in ids}
        if not some:
            return None
        t = Tally.of(some.values())
        return {"from": t.first, "to": t.last, **{k: getattr(t, k) for k in ("lines", "at_n", "under_n", "over_n", "short_cents", "over_cents")},
                "half_n": sum(n for i, n in self.halves[contract.id].items() if self.cells[i]["plan_id"] in ids),
                "codes": len({self.cells[i]["code"] for i in some}), "without_codes": len({self.cells[i]["code"] for i in without}),
                "without_cents": sum(v[1] for v in without.values())}

    def plan(self, p: dict) -> list[dict]:
        """PlanAnswer.contracts."""
        return [{"contract_id": c.id, "name": c.row["name"], "scope": c.row["scope"], "scope_words": _scope_words(c, [p]),
                 "prices_words": _prices_words(self.conn, c), "starts": c.starts, "ends": c.ends or None, "contract_state": c.state(self.today),
                 "check": self.check(c, [p["plan_id"]]), "elsewhere": self.elsewhere(c, [p["plan_id"]])} for c in self.of.get(p["plan_id"], ())]


# ================================================================================================================= the answers
def _line_words(insurer: str, lob: str) -> str:
    """'Anthem commercial': an insurer's line of business, said once where the insurer's own name says it."""
    words = insurer_key.LOB_WORDS.get(lob, "")
    return insurer if not words or words.lower() in insurer.lower() else f"{insurer} {words}"


def _scope_words(c: Contract, plans: Iterable[dict]) -> str:
    """Whom a contract is for, by the name it has on file now; by the one it had when it was saved, where it is on file no more."""
    if c.row["scope"] == "insurer":
        return f"every {_line_words(c.row['insurer'], c.row['lob'])} plan"
    name = "name" if c.row["scope"] == "plan" else "list_name"
    return next((p[name] for p in plans if c.holds(p) and p[name]), c.row["scope_name"])


def _said_pct(pct: int | float) -> str:
    return f"{pct:.2f}".rstrip("0").rstrip(".") + "%"


def _fees_n(conn: sqlite3.Connection, c: Contract) -> int:
    return conn.execute("SELECT COUNT(*) FROM contract_fees WHERE contract_id = ?", (c.id,)).fetchone()[0] if c.row["kind"] == "fees" else 0


def _prices_words(conn: sqlite3.Connection, c: Contract) -> str:
    if c.row["kind"] == "fees":
        n = _fees_n(conn, c)
        return f"{n:,} {'fee' if n == 1 else 'fees'}"
    year = c.terms["medicare_year"]
    return f"{_said_pct(c.terms['pct'])} of Medicare's " + (f"{year} fee" if year else "fee of the year of service")


def _contract(book: Book, c: Contract, plans: list[dict]) -> dict:
    """The shape Contract."""
    r, held = c.row, [p for p in plans if c.holds(p)]
    return {"contract_id": c.id, **{k: r[k] for k in ("name", "scope", "insurer", "lob", "starts", "saved_by", "saved_at")},
            "scope_words": _scope_words(c, held), "plan_id": held[0]["plan_id"] if held and r["scope"] == "plan" else None,
            "list_id": r["scope_id"] if held and r["scope"] == "list" else None, "plans_n": len(held), "contract_kind": r["kind"],
            "prices_words": _prices_words(book.conn, c), "fees_n": _fees_n(book.conn, c), "pct": c.terms.get("pct"),
            "medicare_year": c.terms.get("medicare_year") or None, "pa_np_pct": c.terms["pa_np_pct"], "except": c.terms.get("except", []),
            "contract_state": c.state(book.today), **{k: r[k] or None for k in ("ends", "source", "note", "used_by", "used_at")}, "check": book.check(c),
            "elsewhere": book.elsewhere(c)}


def _allowed(conn: sqlite3.Connection) -> Counter:
    """{plan: what its year allowed}."""
    return Counter(dict(conn.execute(f"SELECT plan_id, SUM(year_allowed_cents) FROM imap_uses WHERE use IN ({read._marks(im.YEAR_USES)}) GROUP BY plan_id",
                                     im.YEAR_USES)))


def _targets(conn: sqlite3.Connection, plans: list[dict]) -> list[dict]:
    """Whom a contract can be for: each insurer's lines of business, with their price lists and plans, the most allowed first."""
    allowed, lines, insurers, on_list = _allowed(conn), defaultdict(list), Counter(), Counter(p["list_id"] for p in plans)
    for p in sorted(plans, key=lambda p: (-allowed[p["plan_id"]], p["name"])):
        if p["insurer_id"] and p["lob"]:
            lines[p["insurer_id"], p["lob"]].append(p)
            insurers[p["insurer_id"]] += allowed[p["plan_id"]]
    out = []
    for (insurer_id, lob), of in lines.items():
        lists = {p["list_id"]: p["list_name"] for p in of if p["list_id"]}
        out.append({"insurer_id": insurer_id, "insurer": of[0]["insurer"], "lob": lob, "name": _line_words(of[0]["insurer"], lob),
                    "lists": [{"list_id": i, "name": name, "plans_n": on_list[i]} for i, name in lists.items()],
                    "plans": [{"plan_id": p["plan_id"], "name": p["name"]} for p in of if p["plan_key"]]})      # (small plans together are no one plan)
    return sorted(out, key=lambda t: (-insurers[t["insurer_id"]], t["insurer"], -sum(allowed[p["plan_id"]] for p in lines[t["insurer_id"], t["lob"]]), t["lob"]))


@read._answer
def contracts_answer(conn: sqlite3.Connection) -> dict:
    """/api/insurers/contracts: every contract on file with its check, and whom one can be for."""
    plans = read._plans(conn)
    book = Book(conn, plans, drafts=True)
    book.work()
    order = ("now", "ahead", "draft", "past")
    removed = conn.execute("SELECT COUNT(*) FROM contract_schedules WHERE removed_at IS NOT NULL").fetchone()[0] if read._has(conn, TABLES[0]) else 0
    return {"contracts": sorted((_contract(book, c, plans) for c in book.contracts),
                                key=lambda r: (order.index(r["contract_state"]), r["insurer"], r["name"], r["starts"], r["contract_id"])),
            "removed_n": removed, "targets": _targets(conn, plans), "medicare_years": list(mpfs.MPFS_YEARS)}


@read._answer
def contract_answer(conn: sqlite3.Connection, contract: str) -> dict:
    """/api/insurers/contract: one contract, way of billing by way of billing."""
    plans = read._plans(conn)
    this, in_use = _one(conn, contract), _on_file(conn)
    # (what the others in use say of the same payments counts for one in use; a draft is alone)
    book = Book(conn, plans, contracts=[this] + [c for c in in_use if c.id != this.id])
    head, held = _contract(book, this, plans), {i for i, of in book.of.items() if this in of}
    names = {p["plan_id"]: p["name"] for p in plans}
    ways: dict[tuple, dict[str, list[Tally]]] = defaultdict(lambda: defaultdict(list))
    for i, t in book.checked[this.id].items():
        ways[read._way(book.cells[i])][book.cells[i]["plan_id"]].append(t)
    rows = []
    for way, of in ways.items():
        t = Tally.of(t for some in of.values() for t in some)
        by_plan = sorted(of, key=lambda i: (-sum(t.lines for t in of[i]), names[i]))
        rows.append({**read._service(*way), "fee_cents": t.fee, "usual_cents": max(t.paid, key=lambda per: (t.paid[per], per)),
                     **{k: getattr(t, k) for k in ("lines", "at_n", "under_n", "over_n", "short_cents", "over_cents")},
                     "plans": [{"plan_id": i, "name": names[i]} for i in by_plan]})
    without: dict[tuple, list[int]] = defaultdict(lambda: [0, 0, 0])
    for i, these in book.without[this.id].items():
        way = read._way(book.cells[i])
        without[way] = [x + y for x, y in zip(without[way], these)]
    bare = sorted(({**read._service(*way), "lines": n, "allowed_cents": cents, "elsewhere_n": other} for way, (n, cents, other) in without.items()),
                  key=lambda r: (-r["allowed_cents"], -r["lines"], r["code"], r["part"], r["place"], r["clinician"]))
    # (of two with the same scope the one in use counts: this one is then a draft)
    others = [c for c in in_use if c.id != this.id and c.meets(this.starts, this.ends) and any(c in book.of[i] for i in held)]
    return {"contract": head, "without": bare[:WITHOUT_MAX], "without_n": len(bare), "nowhere_n": sum(r["elsewhere_n"] < r["lines"] for r in bare),
            "rows": sorted(rows, key=lambda r: (-r["short_cents"], -r["lines"], r["code"], r["part"], r["place"], r["clinician"])),
            "others": [{"contract_id": c.id, "name": c.row["name"], "first": c.rank <= this.rank}
                       for c in sorted(others, key=lambda c: (c.rank, c.row["name"], c.starts))]}


def _one(conn: sqlite3.Connection, contract_id) -> Contract:
    """A contract on file. Raises NotOnFile (bare) where it was taken away or never was."""
    got = _on_file(conn, "contract_id = ?", (contract_id if isinstance(contract_id, str) else "",))
    if not got:
        raise read.NotOnFile
    return got[0]


# ========================================================================================================= what a person changes
def _target(conn: sqlite3.Connection, about: dict) -> tuple[dict, list[dict]]:
    """Whom a contract is for, as contract_schedules has it, and the plans on file it is for now. Raises CannotSave, and LookupError where
    the plan, the price list or the insurer is not in the newest figures."""
    asked_for = about.get("target")
    if not isinstance(asked_for, dict) or asked_for.get("plan_id") and asked_for.get("list_id"):
        raise CannotSave(WHOM_SAYS)
    plans = read._plans(conn) if im.info(conn) else []
    of = [p for p in plans if p["insurer_id"] and (p["insurer_id"], p["lob"]) == (asked_for.get("insurer_id"), asked_for.get("lob"))]
    out = {"scope": "insurer", "scope_id": "", "scope_name": ""}
    if asked_for.get("plan_id"):
        of = [p for p in of if p["plan_id"] == asked_for["plan_id"]]
        if of and not of[0]["plan_key"]:
            raise CannotSave(NOT_ONE_PLAN)
        out = {"scope": "plan", "scope_id": of[0]["plan_key"], "scope_name": of[0]["name"]} if of else out
    elif asked_for.get("list_id"):
        of = [p for p in of if p["list_id"] == asked_for["list_id"]]
        out = {"scope": "list", "scope_id": of[0]["list_id"], "scope_name": of[0]["list_name"]} if of else out
    if not of:
        raise LookupError
    out |= {"insurer": of[0]["insurer"], "lob": of[0]["lob"]}
    if out["scope"] == "insurer":
        out["scope_name"] = f"every {_line_words(out['insurer'], out['lob'])} plan"
    whole = Contract(out | {"contract_id": "", "terms": "{}", "starts": "", "ends": ""})
    return out, [p for p in plans if whole.holds(p)]


def read_answer(conn: sqlite3.Connection, about: dict, got: Reading) -> dict:
    """/api/insurers/contracts/read: what a file holds, and how much of what those plans were paid it has a fee for."""
    covers = None
    if about.get("target"):
        plans = [p["plan_id"] for p in _target(conn, about)[1]]
        allowed, with_fee = Counter(), set()
        for code, part, place, cents in conn.execute(
                f"""SELECT code, part, place, year_allowed_cents FROM imap_cells c WHERE plan_id IN ({read._marks(plans)}) AND year_lines > 0
                    AND EXISTS (SELECT 1 FROM imap_lines i WHERE i.cell_id = c.cell_id AND i.priced = 1)""", plans):
            allowed[code] += cents
            if fee_for(got.fees, code, part, place):
                with_fee.add(code)
        bare = sorted((c for c in allowed if c not in with_fee), key=lambda c: (-allowed[c], c))
        covers = {"codes": len(allowed), "with_fee": len(with_fee), "without": bare[:20]}
    first = [{"code": code, "part": part, "place": place, "cents": to_cent(cents)} for (code, part, place), cents in islice(got.fees.items(), 10)]
    return {"source": got.source, "sheets": list(got.sheets), "sheet": got.sheet, "columns": got.columns, "rows_n": got.rows_n,
            "fees_rows": got.fees_rows, "fees_n": len(got.fees), "fees": first, "left": got.left, "covers": covers}


def typed(about: dict) -> dict:
    """What a person typed of a contract, checked: the columns of contract_schedules that no file and no plan gives. Raises CannotSave."""
    kind = about.get("kind")
    if kind not in KINDS:
        raise CannotSave(KIND_SAYS)
    name = _typed(about.get("name"), NAME_MAX, NAME_SAYS)
    if not name:
        raise CannotSave(NAME_SAYS)
    starts, ends = _day(about.get("starts"), STARTS_SAYS), _day(about["ends"], ENDS_SAYS) if about.get("ends") else ""
    if ends and ends < starts:
        raise CannotSave(ORDER_SAYS)
    pa_np = about.get("pa_np_pct")
    terms: dict = {"pa_np_pct": PA_NP_USUAL if pa_np in (None, "") else _percent(pa_np, PA_NP_RANGE, PA_NP_SAYS)}
    if kind == "percent":
        year = about.get("medicare_year") or ""
        if year and str(year) not in mpfs.MPFS_YEARS:
            raise CannotSave(YEAR_SAYS)
        terms |= {"pct": _percent(about.get("pct"), PCT_RANGE, PCT_SAYS), "medicare_year": str(year), "except": _exceptions(about.get("except"))}
    return {"kind": kind, "name": name, "starts": starts, "ends": ends, "terms": json.dumps(terms), "note": _typed(about.get("note"), NOTE_MAX, NOTE_SAYS, True)}


def save(conn: sqlite3.Connection, about: dict, got: Reading | None, who: str) -> dict:
    """Keeps a contract as a draft: compared with nowhere until a person says it is used. Sent once more a few minutes later (the answer to the first
    was lost on its way), it is the contract the first one made. The caller holds the transaction."""
    row = typed(about) | _target(conn, about)[0] | {"source": got.source if got else None, "saved_by": who}
    if row["kind"] == "fees" and got is None:
        raise CannotSave(NO_PRICES)
    ensure_schema(conn)
    now, fees = _now(), got.fees if row["kind"] == "fees" else {}
    for (this,) in conn.execute(f"SELECT contract_id FROM contract_schedules WHERE {' AND '.join(f'{k} IS ?' for k in row)} AND saved_at >= ? AND removed_at IS NULL",
                                [*row.values(), (datetime.fromisoformat(now) - SAVED_AGAIN).isoformat()]).fetchall():
        if fees == {tuple(way): cents for *way, cents in conn.execute("SELECT code, part, place, cents FROM contract_fees WHERE contract_id = ?", (this,))}:
            return {"contract_id": this}
    row |= {"contract_id": secrets.token_hex(6), "saved_at": now}
    conn.execute(f"INSERT INTO contract_schedules ({', '.join(row)}) VALUES ({read._marks(row)})", list(row.values()))
    conn.executemany("INSERT INTO contract_fees (contract_id, code, part, place, cents) VALUES (?, ?, ?, ?, ?)",
                     [(row["contract_id"], *way, cents) for way, cents in fees.items()])
    return {"contract_id": row["contract_id"]}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _span_words(c: Contract) -> str:
    def day(d: str) -> str:
        return f"{date.fromisoformat(d):%b} {int(d[8:])}, {d[:4]}"
    return f"{day(c.starts)} to {day(c.ends)}" if c.ends else f"from {day(c.starts)} on"


def _alone(conn: sqlite3.Connection, this: Contract, ends: str) -> None:
    """Refuses a contract whose days another in use for the very same scope has: nobody could say which of the two counts."""
    same = ("scope", "scope_id", "insurer", "lob") if this.row["scope"] == "insurer" else ("scope", "scope_id")
    for c in _on_file(conn):
        if c.id != this.id and all(c.row[k] == this.row[k] for k in same) and c.meets(this.starts, ends):
            raise CannotSave(IN_USE.format(name=c.row["name"], dates=_span_words(c)))


class Changed(CannotSave):
    """A press on a contract that another person has changed since the page showed it: what happened, and nothing is done."""


def _as_seen(this: Contract, seen: dict | None) -> None:
    """Refuses a press where the contract is not as the page showed it: `seen` is its {state, ends} there (None: no page was pressed). Two things of
    a contract can change under a person's hand: it is put in use, and it is given a last day. (A day that passed changes its state too, but not
    what the press does.)"""
    if seen is None:
        return
    draft = not this.row["used_at"]
    if seen.get("state") not in STATES or not isinstance(seen.get("ends"), str | None) or draft and seen["state"] != "draft":
        raise CannotSave(NOT_UNDERSTOOD)
    if seen["state"] == "draft" and not draft:
        raise Changed(PUT_IN_USE)
    if (seen["ends"] or "") != this.ends:
        raise Changed(NEW_LAST_DAY)


def confirm(conn: sqlite3.Connection, contract_id, who: str, seen: dict | None = None) -> dict:
    """Use this contract: from now on the pages compare with it. Pressed twice, by one person or two, it is used once."""
    this = _one(conn, contract_id)
    _as_seen(this, seen)
    if not this.row["used_at"]:
        if this.row["kind"] == "fees" and not _fees_n(conn, this):
            raise CannotSave(NO_FEES)
        _alone(conn, this, this.ends)
        conn.execute("UPDATE contract_schedules SET used_by = ?, used_at = ? WHERE contract_id = ?", (who, _now(), this.id))
    return {"contract_id": this.id}


def end(conn: sqlite3.Connection, contract_id, day, seen: dict | None = None) -> dict:
    """Its last day. A later one than before may not reach into the days of the contract that follows it."""
    this = _one(conn, contract_id)
    _as_seen(this, seen)
    day = _day(day, ENDS_SAYS)
    if day < this.starts:
        raise CannotSave(ORDER_SAYS)
    if this.row["used_at"]:
        _alone(conn, this, day)
    conn.execute("UPDATE contract_schedules SET ends = ? WHERE contract_id = ?", (day, this.id))
    return {"contract_id": this.id}


def remove(conn: sqlite3.Connection, contract_id, who: str, seen: dict | None = None) -> dict:
    """Takes a contract away from every page. Its row and its fees are kept."""
    this = _one(conn, contract_id)
    _as_seen(this, seen)
    conn.execute("UPDATE contract_schedules SET removed_by = ?, removed_at = ? WHERE contract_id = ?", (who, _now(), this.id))
    return {"contract_id": this.id}
