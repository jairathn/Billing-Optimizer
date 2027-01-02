"""
What EMA's A/R and Production reports add to RemitWatch's items, and what they show that the remittances never did.

The reports reach the store through remitwatch.ema_reports (the A/R, the catalog) and remitwatch.ema_ledger (Production's
postings, summarised into ema_lines, ema_line_payments, ema_line_reasons, ema_checks, ema_months, ema_link_map and
ema_link_events). This module reads those tables and the 835 tables and answers, check by check:

  C1  classify_checks       insurance payments EMA posted under a check no 835 carries, each with its likely cause
  C2  written_off_in_ema    what EMA wrote off on an item's own line (Build 1 v2), never added to the ERA-lines figure
  C3  claim_statuses, not_sent, rejected_claims, claim_answers, answers_through, unanswered_claims
                            claims that never left EMA, claims EMA shows answered, and claims no payer answered (G8)
  C4  unposted_remits       835 payments EMA never posted, and payments EMA posted short
  C5  ema_denials           denials EMA posted that no remittance showed
  C6  paid_in_ema           items EMA shows paid by a later payment no 835 carries (close, or a hint)
  C7  denial_as_contractual a payer's denials EMA writes off as contractual
  C8  credits               credit balances on the A/R, and Production's insurance credits the A/R leaves out
  C9  timely_writeoffs      timely-filing write-offs (report)
  W2-W4  overlays, unworked, ar_accounted: worked in EMA, the unworked number, the A/R accounted for
  W5  fax_vouch             whether EMA's reports vouch for an item the 835s alone would hold before a fax

The rules every check follows (spec 7.3 and the tech lead's amendments):
  - The 835 decides wherever it exists. EMA's money counts only where no 835 carries it, and is never added to an 835
    payment for the same check.
  - A claim status is claim-level and undated. It routes an item; it never closes one, never answers a claim on its
    own, and is never shown as the item's outcome. The outcome comes from the postings on the item's own line
    (line_outcomes), read one way for every check.
  - A write-off is never a payment and never closes an item. Closed in EMA is not paid.
  - The ASC's facility claims (twin links) never stand in for the professional claim.
  - A conclusion drawn from an absence (not posted, unanswered) needs Production at most 14 days old.
  - Nothing here loads a whole EMA table into Python: work goes through temporary key tables, 500 keys at a time.
  - The store holds keys, never names, record numbers, dates of birth or notes. No log line or message here holds a
    claim id, check number or claim number.

The detection wiring calls these functions in the order of amendment 4.5. This module never imports detect.py: the
Detector passes its own rules in as callables, rate(payer_group, code, year), ratio(payer_group, code), code_once(finding)
and has_835_finding(bill, service_date, code). store_rules(conn) builds stand-ins from the store's own tables, for use
outside a detection run.

Every list-returning check returns proto-findings: dicts the wiring hands to Detector._emit (see _proto).
"""
from __future__ import annotations

import itertools
import json
import math
import os
import re
import sqlite3
import time
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Iterable, Iterator, Mapping, Sequence

from . import cancelled
from . import claim_numbers
from . import ema_ledger as el
from . import ema_reports as er
from . import rarely_paid
from . import runlog
from . import stakes            # guard JLM: EMA's items read against the 835s (C14, C17)
from .answer_steps import reason_words      # what a reason says by itself, for a denial with no remittance on file
from . import twin_lines
from . import unanswered
from .codes import (ADD_ON_CODES, COMPONENTS, EM_CODES, GROUP_TWINS, MPPR_CODES, UNKNOWN_PART, appeal_rule, component_of, corrected_rule,
                    filing_rule, part_fits, rule_at, unanswered_until, window_end)
from .codes import legal_deadline as _legal_deadline
from .ema_reports import status_class  # noqa: F401  (re-exported: the spec's ema_checks.status_class)

# ----------------------------------------------------------------------------------------------------------- constants
TURNAROUND_KEY = "ema:turnaround"
LAG_KEY = "ema:posting_lag"
RECONCILE_KEY = "ema:reconcile"
AR_ACCOUNTED_KEY = "ema:ar_accounted"
POLICY_KEY = "ema:writeoff_policy"          # owner decision O11: {pattern: {decision, by, at}}
UNWORKED_KEY = "ema:unworked"
UNPOSTED_KEY = "ema:unposted"
C7_KEY = "ema:denial_as_contractual"
C5_LEFT_OUT_KEY = "ema:c5_left_out"      # EMA-only denials a rule left out, by rule: counts, dollars, reasons

# An item's EMA outcome, from the postings on its own line. Precedence (amendment 8.1, strict reading): paid after >
# patient > paid before > lost to timely filing > written off while pending > auto written off > the other write-offs >
# a claim action > closed unexplained > open.
OUTCOMES = ("paid_after", "paid_after_other", "paid_after_partial", "paid_before", "patient", "lost_to_timely_filing",
            "written_off_while_pending", "auto_written_off", "written_off_at_posting", "contractual_at_posting",
            "written_off_later", "contractual_later", "written_off_by_policy", "action", "closed_unexplained", "open",
            "shared_line", "not_found", "not_covered")
WRITE_OFF_OUTCOMES = ("lost_to_timely_filing", "written_off_while_pending", "auto_written_off", "written_off_at_posting",
                      "contractual_at_posting", "written_off_later", "contractual_later", "written_off_by_policy")

NO_ANSWER_DAYS = int(os.environ.get("REMITWATCH_NO_ANSWER_DAYS", "30") or 30)   # the same setting detect.py reads
STALE_DAYS = int(os.environ.get("REMITWATCH_EMA_STALE_DAYS", "8") or 8)       # a report older than this is stale
PRODUCTION_FRESH_DAYS = 14          # conclusions from an absence need Production at most this old (G13)
AR_FRESH_DAYS = 8
CHUNK = 500
MONEY_CATEGORIES = ("denial", "bundling", "downcoding", "underpayment")
CLAIM_SIGNALS = ("NO_ANSWER", "REJECTED_PRE_PAYER", "NOT_SENT")         # claim-level items with no remittance line
SHORT_CATEGORIES = ("downcoding", "underpayment")                       # a payment closes them only at 95% of the shortfall
ROUTINE_CLASSES = tuple(el.ROUTINE_CLASSES)                             # none, routine, patient, ema_kind
NOT_DENIAL_CODES = frozenset({"24"})        # CO-24 alone is a capitation note, not a denial (amendment 8)
# never an EMA-only denial (C5): a secondary's "the provider cannot bill the patient" (209) and a code reported for
# information only (246); detect.py lists neither (spec section 0, design 3's weakness)
C5_SKIP_CODES = frozenset({"24", "209", "246"})
ROUTINE_SHORT_CODES = frozenset({"45", "59", "131"})   # the contractual reduction that absorbs an underpayment or downcode
PENDING_CLASSES = ("information",)          # OA-133, CO-16 and the other "send what is missing" reasons (amendment 8.1)
TIMELY_CLASS = "timely"
POLICY_CODES = frozenset({"G2211", "99024"})                            # never itemized (detect.py's zero-paid rule)
WORK_ACTIONS = re.compile(r"APPEAL|CORRECTED|REPROCESS|RESUBMIT|RECORDS SENT|SENT MEDICAL RECORDS|ADJUSTMENT REQUEST", re.I)

DEFAULT_TURNAROUND = 45             # days, for a payer group with fewer than MIN_GROUP answers
LONGEST_WAIT = 90                   # days: an answer time above it is not the payer's (a few claims chased for months, or sent to another payer
                                    # first), and DEFAULT_TURNAROUND is waited for. One state's program read 210 days and takes no claim after 180
MIN_GROUP = 20
TURNAROUND_YEARS = 2                # the 835 answers measured: service in the two years before the newest remittance
DEFAULT_LAG_P50, DEFAULT_LAG_P95 = 3, 8

# C1
AFTER_FEED_DAYS = 3                 # checks first posted after the newest 835 + 3 days are "since the remittances stopped"
MISNUMBER_BEFORE, MISNUMBER_AFTER, MISNUMBER_CENTS = 45, 10, 100
SEPARATE_SHARE = 0.80
HISTORY_DAYS = 365
FEED_GAP_MIN, FEED_GAP_SHAPE = 5, 0.20
REMITS_MISSING_MIN, REMITS_MISSING_SHARE = 500_000, 0.02
ALERT_FEED_GAP_CENTS, ALERT_FEED_GAP_CHECKS = 200_000, 2

# C4. What is left to post on a payment is listed above $1, a check EMA never posted and one it posted short alike: $1 or less
# is rounding (the owner's decision of 22 Dec 2026: "chasing even $1 is worth it"; a check posted short by less than $25 was
# counted and never listed until then)
UNPOSTED_MIN_CENTS = 100
UNPOSTED_DAYS = 365
UNPOSTED_FROM = "2025-01-01"        # C4 never judges a payment before the population the owner's gates measure (selfcheck.SERVICE_FROM)
UNPOSTED_SERVICE_LAG = 21
UNPOSTED_POSTED = (-3, 21)
UNPOSTED_HIGH = 100_000
DIFF_MIN, DIFF_SHARE = 100, 0.005
OFFSET_DAYS = 60                    # a payer's over- and under-postings this close offset
NO_TRACE_COPY_DAYS = 7              # an 835 with no trace this close to another of its payer paying its claims the same is a copy
ONE_CHECK_DAYS = 7                  # a payer's 835s under one check number, the first and the last this close, are one check
# the claims whose money EMA lacks that an item names in its evidence (largest first; the count says how many in all)
MISSING_NAMED = 20
# PLB reasons by which a payer keeps money it owes (a recovery, a return, a balance carried forward, a levy): a remittance
# they bring to $0 moved its money all the same, so it is not an informational copy
OFFSET_PLB = frozenset({"WO", "72", "FB", "J1", "WU", "OB", "L3", "50", "IR", "LE", "GO", "BD", "B2"})
MANY_PAYER_GROUPS = ("Medicare Supplement carriers", "Self-funded plan TPAs")    # within one, only the payer's name says who
# K8 (the review of 2026-12-01): a payment is judged claim by claim. A fee the payer or its payment vendor takes from the
# deposit (a PLB adjustment or origination fee naming no claim) is money that never arrived, so EMA's posting of the
# deposit less it is the whole payment posted
FEE_PLB = frozenset({"CS", "AH"})
# a payment EMA posted from the payer's paper under a number no 835 carries: from this long before the 835's date (the
# paper can reach the practice first) to this long after it
ELSEWHERE_BEFORE, ELSEWHERE_AFTER = 30, 120
FIRST_PAYER_STATUSES = frozenset({"1", "19"})               # CLP02: processed as the first payer
# one payment sent on two remittances (the checker of 2026-12-02): a plan's payment vendor sends the paper check's
# remittance, then its own EFT of the same payment, less its fee, about a week later. BPR04 'CHK' is a paper check; these
# are the EFT methods. The two are at most this many days apart
EFT_METHODS = frozenset({"ACH", "BOP", "FWT"})
COPY_DAYS = 31
LATER_PAYER_STATUSES = frozenset({"2", "3", "20", "21"})    # processed as the second or third payer
# a claim id inside a PLB reference: detect.CLAIM_ID_IN_TEXT's shape (this module never imports detect.py)
_CLAIM_ID_TEXT = re.compile(r"[A-Z]{2}\d{2}[A-Z0-9]{5,6}C\d{1,3}")
# a payer's bonus paid on a remittance as a claim of its own (the judge read of 11 Dec 2026: a fund's bonus checks, paid on
# 'claims' whose only line is procedure code BONUS, charge = allowed = paid, under claim ids that are no EMA claim's, were
# listed "Post the payment"; the practice never posts them to a claim in EMA, so EMA's silence says nothing of the money).
# Such a claim is never money to post: a payment of such claims alone is a bonus check, counted apart (bonus_n,
# bonus_cents), and a payment that also pays real claims is judged on those claims alone (bonus_claim_sql), unless EMA
# holds the bonus too (bonus_on_claims)
BONUS_CODES = ("BONUS", "Bonus", "bonus")

# C5: the least a denial only EMA shows is worth to be listed (the owner's decision of 22 Dec 2026: from $1; it was $5)
DENIAL_MIN = 100
# a payer's policy, not a denial to appeal line by line: the code paid on this share or less of this many answered lines
POLICY_SINCE, POLICY_MIN_ANSWERED, POLICY_MAX_PAID_SHARE = "2025-01-01", 20, 0.05
PAID_SINCE_SHARE = 0.50
FALLBACK_SHARE = 0.45
HIGH_DAYS, HIGH_EXPECTED = 30, 10_000

# C6
CLOSE_SHARE, SHORT_SHARE = 0.50, 0.95
# K9 of the review of 2026-12-01: a denied line its payer then paid in EMA under a check no 835 carries, at the payer's
# share for the line's rank. A line the payer ranked below another procedure of the claim that day (a multiple procedure
# reduction halves its allowed, and the payer pays its share of that) is paid at this share of what it is expected to bring
RANKED_SHARE = 0.40
PAID_OUTCOMES = ("paid_after", "paid_after_other", "paid_after_partial", "paid_before")
CREDIT_MIN = 100                # a line more than $1 in credit

# C7
AS_CONTRACTUAL_MIN, AS_CONTRACTUAL_LINES, AS_CONTRACTUAL_HIGH = 100_000, 10, 2_500_000

# C8
CREDIT_DAYS, OTHER_CREDIT_MIN = 60, 50_000

# W3
UNWORKED_DAYS = 21

# C3b
NOT_SENT_DAYS, INVALID_DAYS = 14, 3


# ------------------------------------------------------------------------------------------------------------ helpers
def _today(today: str | None) -> str:
    """The day a check counts to: the caller's (the run's day), else the practice's (runtime.practice_today), as every
    list counts. Never the machine's: UTC on both hosts, a day ahead of a US practice from 7 PM Eastern."""
    if today:
        return str(today)[:10]
    from .runtime import practice_today
    return practice_today()


def _d(iso: Any) -> date | None:
    try:
        return date.fromisoformat(str(iso)[:10])
    except (TypeError, ValueError):
        return None


def _add(iso: Any, days: int) -> str | None:
    d = _d(iso)
    return (d + timedelta(days=int(days))).isoformat() if d else None


def _days(a: Any, b: Any) -> int | None:
    """Days from a to b (b - a)."""
    da, db = _d(a), _d(b)
    return (db - da).days if da and db else None


def _within(a: Any, b: Any, days: int) -> bool:
    """a and b at most `days` apart, the same day included; never when either date is missing (a gap of 0 days is a day's
    gap, never a missing one: the release review of 14 Dec 2026, two checks of one payer paid the same day never offset)."""
    n = _days(a, b)
    return n is not None and abs(n) <= days


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _table(conn: sqlite3.Connection, name: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def _cols(conn: sqlite3.Connection, table: str) -> set[str]:
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}


def _meta(conn: sqlite3.Connection, key: str, default: Any = None) -> Any:
    try:
        r = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    except sqlite3.OperationalError:
        return default
    if not r or r[0] is None:
        return default
    try:
        return json.loads(r[0])
    except ValueError:
        return r[0]


def _set_meta(conn: sqlite3.Connection, key: str, value: Any) -> None:
    conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (key, json.dumps(value, sort_keys=True, default=str)))


def _chunks(seq: Sequence, n: int = CHUNK) -> Iterator[Sequence]:
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


# What a payer allowed on EMA's line (`l`: ema_lines) by its postings there (`y`: ema_line_payments), grouped by line. One line paid
# in parts repeats one allowed amount on each posting: the largest is it. A line of two or more units (two lesions of one code) paid
# on several days has one for each: their sum, while the line's charge holds it (the last review of release 2: the largest stood
# for both payments, and the share it left was in no item and no figure). Never more than what stands on the line (l.allowed,
# ema_ledger.allowed_standing): a payment posted in two rows of one check has the amount twice, and one taken back since still
# has its own.
FIRST_ALLOWED_SQL = ("CASE WHEN MAX(COALESCE(l.units, 1)) > 1 AND SUM(COALESCE(y.allowed, 0)) <= MAX(COALESCE(l.charges, 0)) "
                     "THEN SUM(COALESCE(y.allowed, 0)) WHEN MAX(l.allowed) > 0 THEN MIN(MAX(COALESCE(y.allowed, 0)), MAX(l.allowed)) "
                     "ELSE MAX(COALESCE(y.allowed, 0)) END")


# What a payer takes off its own payment, or adds to it: the federal 2 percent cut, and the incentive or penalty of Medicare's quality program
OWN_CUT_CODES = ("253", "144", "237")


def own_cut(reasons: Iterable[tuple], paid: int) -> int:
    """What a payer that paid `paid` cents held back of its own payment, less what it added to it, by EMA's postings of the line (`reasons`: (code,
    contractual cents)). It is no price and nobody's share: what the payer allowed, less its payment, holds it too (1 Jan 2027: three lines a second
    payer had paid in full stood open for $3 to $9). The federal cut is never more than 2 percent of what the payment would have been: EMA's posting of a
    line sums a reason over its payers, and a supplement can repeat Medicare's."""
    got = Counter()
    for code, cents in reasons:
        got[code] += int(cents or 0)
    return min(max(0, got["253"]), round(max(0, paid) / 49) + 2) + got["144"] + got["237"]


_NEWEST_PAID = "MAX(CASE WHEN COALESCE(y.in_835, 0) = {} AND COALESCE(y.ins_paid, 0) > 0 THEN y.posted ELSE '' END)"
# Whether the payment that stands on a line came on a check of no remittance on file: EMA posted none on one that is, or all it paid on those was taken
# back since and its newest payment is on none of them (the first payer's postings `y` of a line, grouped by line: 1 Jan 2027)
PAID_ANEW_SQL = (f"({_NEWEST_PAID.format(0)} > '' AND {_NEWEST_PAID.format(0)} >= {_NEWEST_PAID.format(1)} "
                 "AND SUM(CASE WHEN COALESCE(y.in_835, 0) = 1 THEN COALESCE(y.ins_paid, 0) ELSE 0 END) <= 100)")


def _temp(conn: sqlite3.Connection, name: str, cols: Sequence[str], rows: Iterable[Sequence] = (),
          indexes: Sequence[str] = ()) -> None:
    """A temporary key table (dropped first if it exists), filled with `rows`, with the given indexes."""
    conn.execute(f"DROP TABLE IF EXISTS temp.{name}")
    conn.execute(f"CREATE TEMP TABLE {name} ({', '.join(cols)})")
    rows = list(rows)
    if rows:
        conn.executemany(f"INSERT INTO temp.{name} VALUES ({','.join('?' * len(cols))})", rows)
    for i, ix in enumerate(indexes):
        conn.execute(f"CREATE INDEX temp.ix_{name}_{i} ON {name}({ix})")


def _drop(conn: sqlite3.Connection, *names: str) -> None:
    for n in names:
        conn.execute(f"DROP TABLE IF EXISTS temp.{n}")


def _usd(cents: Any) -> str:
    c = int(cents or 0)
    return f"-${abs(c) / 100:,.2f}" if c < 0 else f"${c / 100:,.2f}"


def _tail(check: Any) -> str:
    """The last four letters or digits of a check or trace number: enough to find it, never the whole number."""
    return re.sub(r"[^A-Za-z0-9]", "", str(check or ""))[-4:]


def _trace_words(trace: Any) -> str:
    """How an item's title names its 835's trace: 'trace ending 1234', or 'no trace number' for an 835 that carries none."""
    tail = _tail(trace)
    return f"trace ending {tail}" if tail else "no trace number"


def _day(iso: Any) -> str:
    d = _d(iso)
    return f"{d:%b} {d.day}, {d.year}" if d else str(iso or "")


def _ev(f: dict) -> dict:
    ev = f.get("evidence")
    if isinstance(ev, dict):
        return ev
    try:
        return json.loads(ev) if ev else {}
    except (TypeError, ValueError):
        return {}


def _bill(pcn: Any) -> str | None:
    return er.bill_of_claim(pcn) if pcn else None


def _full_store(conn: sqlite3.Connection) -> bool:
    """Whether this is the whole store (it holds the key salt): the figures are worked out from its tables. The dashboard's
    copy (cloud.build_serving) holds part of the store and never the salt: there the pages read what detection stored
    (meta ema:reconcile, ema:c1_cells, ema:unposted, ema_ar.bucket), and nothing is written."""
    return er.stored_salt(conn) is not None


def _prepare(conn: sqlite3.Connection) -> None:
    """The EMA tables and the SQL functions the checks use. Never writes to a database that has no key salt (the
    dashboard's copy): the salt is never made here (the readers make it), and the schema is brought up to date only on
    the whole store, or where the EMA tables are missing altogether."""
    if _full_store(conn) or not _table(conn, "ema_report_files"):
        er.ensure_schema(conn)
    er.register_functions(conn, create=False)
    conn.create_function("rw_ckey", 1, el.check_key, deterministic=True)
    conn.create_function("rw_is_facility", 1, lambda c: 1 if er.is_facility_claim(c) else 0, deterministic=True)
    conn.create_function("rw_payer_family", 1, _family, deterministic=True)


_FAMILY_ALIASES = {"unitedhealthcare": "uhc", "united": "uhc", "uhc": "uhc", "aarp": "uhc", "bcbs": "anthem", "blue": "anthem"}


def _family(group: Any) -> str:
    """A payer group as two vocabularies can both spell it: the 835's (codes.payer_group_kind, which may append "Medicare
    Advantage" or "Medicaid" to a company's group) and EMA's (ema_reports.payer_group_of). Medicare Advantage and Medicaid
    products compare by company; every other group by its exact name. EMA's group of Wellcare's Medicare plan names no product: it
    is read as its remittances' group does (codes.GROUP_TWINS), or that plan's own answers pass for another payer's (1 Jan 2027)."""
    g = " ".join(str(group or "").split())
    if not g:
        return ""
    if "medicare advantage" not in g.lower():
        g = GROUP_TWINS.get(g, g)
    g = g.lower()
    tag = "ma" if "medicare advantage" in g else "medicaid" if "medicaid" in g else ""
    if not tag:
        return "=" + g
    first = re.split(r"[^a-z0-9]+", g)[0]
    return _FAMILY_ALIASES.get(first, first) + "|" + tag


def _same_payer(a: Any, b: Any) -> bool:
    return bool(a) and bool(b) and (a == b or _family(a) == _family(b))


def under_its_companys_name(named: Any, plan: Any, other: Any = None) -> bool:
    """Whether a payment EMA names by payer group `named` can be the Medicare Advantage plan's a line is charged to (`plan`): EMA posts many of
    those under the company's plain name ("Humana" for "Humana Medicare Advantage"). Never where the patient's other insurer (`other`, its
    group) is that company too: then only the payment's remittance tells whose it is."""
    from .detect import payer_company
    company = payer_company(plan)
    return (_family(plan).endswith("|ma") and _family(named).startswith("=") and bool(company)
            and payer_company(named) == company and payer_company(other) != company)


def first_insurers_posting(group: Any, name: Any, first: Any, other: Any = None, other_name: Any = None) -> bool:
    """Whether what EMA posted under payer `name` (its group `group`) is the answer of the insurer a line is charged to (`first`, a group):
    under that insurer's own name, or, a Medicare Advantage plan's, under its company's plain name (under_its_companys_name) or the name of
    the company's Medicaid plan, where EMA posts many payments of a plan for people with both programs (1 Jan 2027). Never where the
    patient's other insurer (`other`, `other_name`) is that company too."""
    from .detect import payer_company
    if _same_payer_named(group, name, first) or under_its_companys_name(group, first, other):
        return True
    its = (_catch_all_company(group, name) or "").split("|")[0]
    return (bool(its) and _family(first) == its + "|ma" and payer_company(other) != its
            and (_catch_all_company(other, other_name) or "").split("|")[0] != its)


def _second_group(conn: sqlite3.Connection, name: Any, cache: dict) -> str | None:
    """The payer group EMA's reports give a payer name (ema_reports.payer_group_of): the group of an EMA claim's secondary
    payer, which its lines do not carry. `cache` is the caller's, for one call on one store."""
    if not name or str(name).strip().lower() in ("none", "-", ""):
        return None
    if name not in cache:
        from .ema_reports import payer_group_of
        cache[name] = payer_group_of(conn, str(name))[0]
    return cache[name]


def _catch_all_company(group: Any, name: Any) -> str | None:
    """The family of the company an EMA payer name begins with, for a name the payer-name rules put in the Medicaid
    catch-all ('Medicaid (other)', states.MEDICAID_CATCH_ALL): EMA names a company's Medicaid plan '<company> Medicaid
    Community Plan', and a state's own program under a spelling the rules do not place (say 'Medicaid of Ohio'; the
    rules read Kentucky's and Indiana's as their own groups) lands there too, so only the name tells a company's plan
    from a state's Medicaid (fix6's reading, states._ema_payer_is_denier). None for any other payment: its group
    decides."""
    from .states import MEDICAID_CATCH_ALL
    if group != MEDICAID_CATCH_ALL or not name:
        return None
    fam = _family(name)
    return fam if fam and fam != _family(group) else None


def _same_payer_named(group: Any, name: Any, other: Any) -> bool:
    """Whether a payment EMA posted under payer `name` (its group `group`) is payer group `other`'s: by the groups
    (_same_payer), except that a company's plan in the Medicaid catch-all is that company's, never the state's Medicaid."""
    co = _catch_all_company(group, name)
    if co is not None:
        return bool(other) and co == _family(other)
    return _same_payer(group, other)


def first_payers(p: dict, share: dict, refused: str | None) -> bool:
    """Whether a payment EMA posted is the first payer's, beside a second payer's refusal of the share it left (`share`: the item's second_share).
    EMA posts two plans of one insurer under one name: the remittance its check is tells whose it is (first_checks), and a payment with none is the
    first plan's where it was posted by the day of the refusal (`refused`)."""
    group = share.get("first_payer_group")
    if not group:
        return _same_payer_named(p["group"], p["payer"], share.get("first_payer"))
    key = p.get("tk835")
    return _same_payer_named(p["group"], p["payer"], group) and (
        key in (share.get("first_checks") or ()) if key else bool(refused) and (p["posted"] or "") <= refused)


def next_payer_need(answers: Iterable[tuple], pat_paid: Any, written: Any) -> int:
    """What one line of a claim needed from the next payer for itself, in cents: the share the first payer's answers left on
    it, less what EMA shows the patient paid there (`pat_paid`) and what EMA wrote off there beyond the first payer's own
    write-down (`written`: contractual and not; the next payer's own, a person's). answers: the first payer's own 835
    answers to the line, as (day, claim status, charge, paid, the share it left), a reversal's below zero: a reversal takes
    its answer's share back, and an answer sent twice left its share once (never more than one day's answers left). 0 where
    no remittance answers the line. A next payer's posting on the line pays another line's share only with what is over
    this need (states._second_paid_on_claim, selfcheck._paid_on_claims_other_line)."""
    share = own = 0
    days: Counter = Counter()
    for day, status, charge, paid, left in answers:
        share += int(left or 0)
        own += int(charge or 0) - int(paid or 0) - int(left or 0)      # what the remittance neither paid nor left
        if status != "22":
            days[day] += int(left or 0)
    share = min(share, max(days.values(), default=0))
    return max(0, share - max(0, int(pat_paid or 0)) - max(0, int(written or 0) - own))


def _by_group(d: dict, group: Any, default: Any) -> Any:
    if not d:
        return default
    if group in d:
        return d[group]
    fam = _family(group)
    for g, v in d.items():
        if _family(g) == fam:
            return v
    return default


def _sql_percentiles(conn: sqlite3.Connection, sub: str, args: Sequence = ()) -> dict:
    """Per group: n, p50, p90 and p95 (nearest rank) of a subquery yielding (grp, d), worked out in SQL so no row list
    is held in Python. The group '' holds every row."""
    q = f"""WITH x AS (SELECT grp, d FROM ({sub}) WHERE d IS NOT NULL),
            y AS (SELECT g, d, ROW_NUMBER() OVER (PARTITION BY g ORDER BY d) AS rn, COUNT(*) OVER (PARTITION BY g) AS n
                  FROM (SELECT 'g:' || COALESCE(grp, 'Unknown') AS g, d FROM x UNION ALL SELECT '*', d FROM x))
            SELECT g, MAX(n), MAX(CASE WHEN rn = (n * 50 + 99) / 100 THEN d END), MAX(CASE WHEN rn = (n * 90 + 99) / 100 THEN d END),
                   MAX(CASE WHEN rn = (n * 95 + 99) / 100 THEN d END), SUM(d < 0)
            FROM y GROUP BY g"""
    out = {}
    for g, n, p50, p90, p95, early in conn.execute(q, tuple(args)):
        out["" if g == "*" else g[2:]] = {"n": n, "p50": p50, "p90": p90, "p95": p95, "early": early}
    return out


# ------------------------------------------------------------------------------------------- the Detector's stand-ins
class StoreRules:
    """Stand-ins for the Detector's rules, read from the store's own tables, for running the checks outside a detection
    run (the acceptance scripts, the CLI, reconcile_summary). In a detection run the Detector passes its own."""

    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn
        self._lines: dict[str, Counter] = {}
        self._rates: dict[tuple, int | None] = {}
        self._ratios: dict[tuple, float | None] = {}
        self._f835: set | None = None
        self._newest_month: str | None = None

    def code_once(self, f: dict) -> bool:
        """The claim carries the item's code once on its date (EMA's rows are by claim, code and date)."""
        ck = f.get("claim_key")
        if not ck or not _table(self.conn, "lines"):
            return True
        cnt = self._lines.get(ck)
        if cnt is None:
            if len(self._lines) > 50_000:
                self._lines.clear()
            cnt = self._lines[ck] = Counter((r[0], r[1]) for r in self.conn.execute(
                "SELECT service_date, procedure_code FROM lines WHERE claim_key=?", (ck,)))
        return cnt[(f.get("service_date"), f.get("procedure_code"))] <= 1

    def rate(self, payer_group: str | None, code: str | None, year: str | None) -> int | None:
        """The payer's usual allowed amount for the code (payer_rates: the office setting, a physician first), that year
        or the year before."""
        key = (payer_group, code, year)
        if key in self._rates:
            return self._rates[key]
        got = None
        if payer_group and code and year and _table(self.conn, "payer_rates"):
            for y in (str(year), str(int(year) - 1) if str(year).isdigit() else None):
                if not y:
                    continue
                r = self.conn.execute("""SELECT mode_cents FROM payer_rates WHERE payer_group=? AND code=? AND year=?
                                         ORDER BY (pos_class='office') DESC, (tier='physician') DESC, n DESC LIMIT 1""",
                                      (payer_group, code, y)).fetchone()
                if r and r[0]:
                    got = int(r[0])
                    break
        self._rates[key] = got
        return got

    def ratio(self, payer_group: str | None, code: str | None) -> float | None:
        """What the payer group paid of the charge for the code over the last 12 months of remittances, from at least
        10 paid lines (the exposure table)."""
        key = (payer_group, code)
        if key in self._ratios:
            return self._ratios[key]
        got = None
        if payer_group and code and _table(self.conn, "exposure"):
            if self._newest_month is None:
                self._newest_month = self.conn.execute("SELECT MAX(month) FROM exposure").fetchone()[0] or ""
            since = _add((self._newest_month or "") + "-01", -365) or ""
            r = self.conn.execute("""SELECT SUM(paid_cents), SUM(charge_cents), SUM(lines - zero_paid) FROM exposure
                                     WHERE payer_group=? AND code=? AND month >= ?""", (payer_group, code, since[:7])).fetchone()
            if r and r[2] and r[2] >= 10 and r[1]:
                got = max(0.0, min(1.0, (r[0] or 0) / r[1]))
        self._ratios[key] = got
        return got

    def has_835_finding(self, bill: str | None, svc: str | None, code: str | None, but: Iterable[str] = ()) -> bool:
        """An item the 835 rules made (any status) for this bill, date and code, or for the whole claim on that date, `but` one of these payers'."""
        if self._f835 is None:
            self._f835 = defaultdict(set)
            if _table(self.conn, "findings"):
                for pcn, svc_, code_, line, group in self.conn.execute(
                        """SELECT patient_control_number, service_date, procedure_code, line_key IS NOT NULL, payer_group FROM findings
                           WHERE patient_control_number IS NOT NULL AND claim_key IS NOT NULL"""):
                    self._f835[(_bill(pcn), svc_, code_ if line else None)].add(group)
        return others_items(self._f835, bill, svc, code, but)


def others_items(found: dict[tuple, set], bill: str | None, svc: str | None, code: str | None, but: Iterable[str] = ()) -> bool:
    """Whether {(bill, date, code; None for a whole claim): the payers with an item} holds one for the service, `but` one of these payers'."""
    got = found.get((bill, svc, code), set()) | found.get((bill, svc, None), set())
    return any(not any(_same_payer(g, b) for b in but) for g in got)


def store_rules(conn: sqlite3.Connection) -> StoreRules:
    return StoreRules(conn)


# ------------------------------------------------------------------------------------------------------- freshness
def freshness(conn: sqlite3.Connection, today: str | None = None) -> dict:
    """The reports' as-of dates and whether each is fresh enough for conclusions drawn from an absence: Production at most
    14 days old, the A/R at most 8 (G13). Also the 835s' first and newest payment dates and Production's boxes."""
    t = _today(today)
    cov = er.coverage(conn)
    prod = cov.get("production_as_of")
    ar = max((v.get("as_of") for v in (cov.get("ar") or {}).values() if v.get("as_of")), default=None)
    newest = first = None
    if _table(conn, "transactions"):
        newest, first = conn.execute("SELECT MAX(payment_date), MIN(payment_date) FROM transactions WHERE COALESCE(superseded,0)=0").fetchone()
    pd, ad = _days(prod, t), _days(ar, t)
    return {"today": t, "production_as_of": prod, "production_days": pd,
            "production_fresh": pd is not None and pd <= PRODUCTION_FRESH_DAYS, "ar_as_of": ar, "ar_days": ad,
            "ar_fresh": ad is not None and ad <= AR_FRESH_DAYS, "newest_835": newest, "first_835": first,
            "boxes": cov.get("production") or [], "ar_years": cov.get("ar") or {}}


def _svc_covered(boxes: Sequence[dict], svc: str | None, posted: str | None = None) -> bool:
    """Whether Production's current boxes hold the postings of a line of this service date (around `posted`)."""
    for b in boxes:
        if b.get("scope") == "posted":
            d = posted or svc
            if d and (b.get("posted_lo") or "") <= d <= (b.get("posted_hi") or ""):
                return True
        elif svc and (b.get("svc_lo") or "") <= svc <= (b.get("svc_hi") or ""):
            return True
    return False


def ran_to(boxes: Sequence[dict], days: Iterable[str | None]) -> str | None:
    """The day Production's current boxes run to for visits of all these days: a posting made by then shows on them. None where a day is
    covered by none."""
    ends = [max((str(b.get("as_of") or "")[:10] for b in boxes if _svc_covered([b], d)), default="") for d in days if d]
    return min(ends) or None if ends else None


def _ledger_rev(conn: sqlite3.Connection) -> str:
    return f"{_meta(conn, el.META_SEQ, '')}|{_meta(conn, el.META_REV, '')}"


# --------------------------------------------------------------------------------------------- turnaround, posting lag
def turnaround(conn: sqlite3.Connection, *, ledger: Any = None, today: str | None = None) -> dict:
    """How long each payer group takes to answer, as {group: {'svc_p95', 'charge_p95', 'n'}}, written to meta
    ema:turnaround:
      svc_p95     the 835s: days from the date of service to a bill's first answer (claim status 1, 19 or 4), service in
                  the last two years; groups with at least 20 bills, else 45 days
      charge_p95  Production: days from a claim's first charge posting to the payer's first answer on it (a payment, a $0
                  answer with its proof, or a reason code: first_answer_days; a bare $0 row under a check answers
                  nothing); at least 20 claims, else 45 days. Worked out from the store's EMA lines, which hold every
                  line of the posting ledger, when the ledger is given (basis 'ledger'), else kept from the last time it
                  was (while the ledger has not changed since), else from the lines as they are
    A time over LONGEST_WAIT is not waited for: the group reads 45 days there, and 'not_its_own' keeps what was measured."""
    _prepare(conn)
    svc: dict = {}
    if _table(conn, "claims") and _table(conn, "transactions"):
        newest = conn.execute("SELECT MAX(payment_date) FROM transactions WHERE COALESCE(superseded,0)=0").fetchone()[0]
        since = _add(newest, -365 * TURNAROUND_YEARS) or "0000"
        conn.execute("DROP TABLE IF EXISTS temp.ec_tat")
        conn.execute("""CREATE TEMP TABLE ec_tat AS
            SELECT rw_bill(c.patient_control_number) AS bill, t.payment_date AS ans, c.payer_name AS payer,
                   COALESCE(c.statement_from, (SELECT MIN(l.service_date) FROM lines l WHERE l.claim_key = c.claim_key)) AS svc
            FROM claims c JOIN transactions t ON t.transaction_key = c.transaction_key
            WHERE COALESCE(t.superseded, 0) = 0 AND c.claim_status_code IN ('1', '19', '4') AND c.patient_control_number IS NOT NULL
              AND t.payment_date IS NOT NULL""")
        svc = _sql_percentiles(conn, """SELECT rw_payer_group(payer) AS grp, CAST(julianday(ans) - julianday(svc0) AS INTEGER) AS d FROM (
                SELECT ans, payer, MIN(svc) OVER (PARTITION BY bill) AS svc0,
                       ROW_NUMBER() OVER (PARTITION BY bill ORDER BY ans, payer) AS rn FROM temp.ec_tat)
                WHERE rn = 1 AND svc0 >= ? AND ans >= svc0""", (since,))
        _drop(conn, "ec_tat")
    stored = _meta(conn, TURNAROUND_KEY, {}) or {}
    rev = _ledger_rev(conn)
    charge: dict = {}
    if ledger is None and stored.get("charge_basis") == "ledger" and stored.get("ledger_rev") == rev and stored.get("charge"):
        basis = "ledger"
        charge = stored["charge"]
    elif _table(conn, "ema_lines"):
        # each claim's first charge posting and the payer's first answer since (its bare $0 rows aside: a batch check that
        # lists a claim it does not pay is no answer, so it never makes the payer look quicker than it is)
        basis = "ledger" if ledger is not None else "kept_lines"
        newest_post = conn.execute("SELECT MAX(last_posted) FROM ema_lines").fetchone()[0]
        since = _add(newest_post, -365 * TURNAROUND_YEARS) or "0000"
        fa = first_answer_days(conn, "ec_tfa")
        charge = _sql_percentiles(conn, f"""SELECT grp, CAST(julianday(fa) - julianday(fc) AS INTEGER) AS d FROM (
                SELECT g.grp AS grp, g.fc AS fc, (SELECT MIN(a.d) FROM temp.{fa} a WHERE a.link = g.link AND a.d >= g.fc) AS fa
                FROM (SELECT link, MAX(payer_group) AS grp, MIN(first_charge_posted) AS fc FROM ema_lines
                      WHERE (COALESCE(flags, 0) & 17) = 0 GROUP BY link) g
                WHERE g.fc >= ?) WHERE fa IS NOT NULL""", (since,))
        _drop(conn, fa)
    else:
        basis = "kept_lines"
    out: dict = {}
    for g in sorted(set(svc) | set(charge)):
        if not g:
            continue
        s, c = svc.get(g) or {}, charge.get(g) or {}
        own = {k: v["p95"] for k, v in (("svc_p95", s), ("charge_p95", c)) if (v.get("n") or 0) >= MIN_GROUP}
        over = {k: d for k, d in own.items() if d > LONGEST_WAIT}
        out[g] = {**{k: DEFAULT_TURNAROUND if k in over else own.get(k, DEFAULT_TURNAROUND) for k in ("svc_p95", "charge_p95")},
                  "n": s.get("n") or 0, "n_charge": c.get("n") or 0, **({"not_its_own": over} if over else {})}
    _set_meta(conn, TURNAROUND_KEY, {"groups": out, "default": DEFAULT_TURNAROUND, "charge_basis": basis, "ledger_rev": rev,
                                     "charge": charge, "all": {"svc": svc.get(""), "charge": charge.get("")}, "at": _now()})
    conn.commit()
    return out


def _turnaround(conn: sqlite3.Connection) -> dict:
    """The stored turnaround (meta ema:turnaround), worked out once when nothing is stored yet."""
    got = _meta(conn, TURNAROUND_KEY, None)
    if not got or "groups" not in got:
        turnaround(conn)
        got = _meta(conn, TURNAROUND_KEY, {}) or {}
    return got


def turnaround_days(conn: sqlite3.Connection, group: str | None, which: str = "svc_p95") -> int:
    """A payer group's 95th-percentile answer time (svc_p95 or charge_p95), 45 days when it is not known."""
    g = _by_group((_turnaround(conn).get("groups") or {}), group, {}) or {}
    return int(g.get(which) or DEFAULT_TURNAROUND)


def time_known(conn: sqlite3.Connection, group: str | None, which: str = "svc_p95") -> bool:
    """Whether the days waited for a payer group's answer are its own (turnaround), and not the usual ones of a group nobody could measure."""
    g = _by_group((_meta(conn, TURNAROUND_KEY, None) or {}).get("groups") or {}, group, {}) or {}
    return (g.get("n" if which == "svc_p95" else "n_charge") or 0) >= MIN_GROUP and which not in (g.get("not_its_own") or ())


def turnaround_text(group: str | None, days: int, known: bool = True) -> str:
    """How long the payer usually takes, in words. `known`: whether that is its own time (time_known)."""
    if not known:
        return f"insurers usually answer claims within {days} days"
    from .codes import shared_group
    # (in a group of many companies the time is all of theirs, never the one's this item names)
    return f"{'payers like it answer' if shared_group(group) else (group or 'This payer') + ' answers'} 95% of claims within {days} days"


def posting_lag(conn: sqlite3.Connection) -> dict:
    """How long EMA takes to post a remittance after its payment date, per payer group: {group: p95 days} (8 days when a
    group has fewer than 20 matched checks), from the checks EMA posted under an 835 trace. Meta ema:posting_lag also
    keeps the median (the outcome anchor's estimate), p90 and the share posted early."""
    _prepare(conn)
    st = _sql_percentiles(conn, """SELECT payer_group AS grp, CAST(round(julianday(first_posted) - julianday(trace_payment_date)) AS INTEGER) AS d
                                   FROM ema_checks WHERE match IN ('exact', 'loose') AND trace_payment_date IS NOT NULL
                                     AND first_posted IS NOT NULL""")
    allv = st.get("") or {}
    d95 = allv.get("p95") if (allv.get("n") or 0) >= MIN_GROUP else DEFAULT_LAG_P95
    d50 = allv.get("p50") if (allv.get("n") or 0) >= MIN_GROUP else DEFAULT_LAG_P50
    d95 = max(0, d95 if d95 is not None else DEFAULT_LAG_P95)
    d50 = max(0, d50 if d50 is not None else DEFAULT_LAG_P50)
    p95, p50, n = {}, {}, {}
    for g, v in st.items():
        if not g:
            continue
        ok = (v.get("n") or 0) >= MIN_GROUP
        p95[g] = max(0, v["p95"]) if ok and v.get("p95") is not None else d95
        p50[g] = max(0, v["p50"]) if ok and v.get("p50") is not None else d50
        n[g] = v.get("n") or 0
    _set_meta(conn, LAG_KEY, {"p95": p95, "p50": p50, "n": n, "default_p95": d95, "default_p50": d50,
                              "all": allv, "at": _now()})
    conn.commit()
    return p95


def _lags(conn: sqlite3.Connection) -> dict:
    got = _meta(conn, LAG_KEY, None)
    if not got or "p95" not in got:
        posting_lag(conn)
        got = _meta(conn, LAG_KEY, {}) or {}
    return got


def _lag(lags: dict, group: str | None, which: str = "p95") -> int:
    d = lags.get("default_" + which, DEFAULT_LAG_P95 if which == "p95" else DEFAULT_LAG_P50)
    return int(_by_group(lags.get(which) or {}, group, d) or 0)


# -------------------------------------------------------------------------------------------- C1: missing remittances
def _ema_check_keys(conn: sqlite3.Connection) -> None:
    """temp.ec_ck: every EMA check as the 835 match compares it (exact key, loose key, last 10 characters in a group)."""
    conn.execute("DROP TABLE IF EXISTS temp.ec_ck")
    conn.execute("""CREATE TEMP TABLE ec_ck AS SELECT DISTINCT CAST(rw_ckey(check_no) AS TEXT) AS ckey,
                        CAST(rw_check_loose(check_no) AS TEXT) AS lkey, CAST(substr(trim(check_no), -10) AS TEXT) AS last10,
                        CAST(length(trim(check_no)) AS INTEGER) AS len, CAST(payer_group AS TEXT) AS grp
                    FROM ema_checks WHERE check_no IS NOT NULL AND check_no <> ''""")
    conn.execute("CREATE INDEX temp.ix_ec_ck_c ON ec_ck(ckey)")
    conn.execute("CREATE INDEX temp.ix_ec_ck_l ON ec_ck(lkey)")
    conn.execute("CREATE INDEX temp.ix_ec_ck_t ON ec_ck(last10, grp)")


def _unmatched_traces(conn: sqlite3.Connection) -> None:
    """temp.ec_ut: the 835 payments (not superseded) whose trace matches no EMA check, exactly or loosely."""
    _ema_check_keys(conn)
    conn.execute("DROP TABLE IF EXISTS temp.ec_ut")
    conn.execute("""CREATE TEMP TABLE ec_ut AS
        SELECT t.transaction_key AS tk, t.payment_date AS paid_on, CAST(rw_payer_group(t.payer_name) AS TEXT) AS grp,
               rw_payer_kind(t.payer_name) AS kind, t.payer_name AS payer, COALESCE(t.claim_paid_total_cents, 0) AS paid,
               t.payment_amount_cents AS deposit, t.trace_number AS trace
        FROM transactions t
        WHERE COALESCE(t.superseded, 0) = 0 AND t.trace_number IS NOT NULL AND trim(t.trace_number) <> ''
          AND NOT EXISTS (SELECT 1 FROM temp.ec_ck k WHERE k.ckey = rw_ckey(t.trace_number))
          AND NOT EXISTS (SELECT 1 FROM temp.ec_ck k WHERE k.lkey = rw_check_loose(t.trace_number))
          AND NOT (length(trim(t.trace_number)) >= 10 AND EXISTS (SELECT 1 FROM temp.ec_ck k
                   WHERE k.last10 = substr(trim(t.trace_number), -10) AND k.len >= 10 AND k.grp = rw_payer_group(t.payer_name)))""")
    conn.execute("CREATE INDEX temp.ix_ec_ut ON ec_ut(grp, paid_on)")
    conn.execute("CREATE INDEX temp.ix_ec_ut_tk ON ec_ut(tk)")


C1_CAUSES = ("misnumbered", "separate_payee", "no_era_va", "no_era", "feed_gap", "other")
C1_OTHER = ("after_feed", "before_feed", "damaged")


def classify_checks(conn: sqlite3.Connection) -> dict:
    """C1: give each insurance check EMA posted under a number no 835 carries its likely cause, in ema_checks.cause (and
    pair_trace), and the money by month, EMA payer and cause in ema_months (measure no835). Checks first posted between
    the first 835 payment and the newest 835 payment + 3 days are judged; later ones are 'after_feed' (since the
    remittances stopped), earlier ones 'before_feed'. A check with a number a spreadsheet damaged is 'damaged'. Status-only
    checks (no insurance money) are not judged. The first cause that applies:
      misnumbered     an 835 of the same payer group whose own trace matches no EMA check, dated 45 days before to 10
                      days after the check's first posting, paying within $1 of it: the same money under another number
                      (paired one to one, closest date first; C4 then lists neither)
      separate_payee  80% of the check's dollars are on the ASC's facility claims (a facility link, or a line whose twin
                      maps to an 835 bill): the ASC's remittances go to another payee
      no_era_va       VA community care, and the group had no matched check in the 365 days before
      no_era          no matched check under that EMA payer name in the 365 days before (the payer sends no 835 here)
      feed_gap        at least 5 matched checks in the 365 days before, at least 20% of them sharing this check's number
                      shape (digits 9, letters A): the 835 exists and never reached the feed. The EMA payer name's own
                      matched checks are compared when it has 5, else its payer group's (a group of many payers, such as
                      the supplement carriers, mixes their number series)
      other
    Returns the judged window's totals by cause."""
    _prepare(conn)
    c = conn
    c.execute("UPDATE ema_checks SET cause = NULL, pair_trace = NULL")
    first, newest = (None, None)
    if _table(c, "transactions"):
        first, newest = c.execute("SELECT MIN(payment_date), MAX(payment_date) FROM transactions WHERE COALESCE(superseded,0)=0").fetchone()
    out: dict = {"window": None, "by_cause": {}, "matched": {}, "pairs": 0}
    if not newest:
        c.execute("DELETE FROM ema_months WHERE measure='no835'")
        c.commit()
        return out
    end = _add(newest, AFTER_FEED_DAYS)
    out["window"] = [first, end]
    judged = "match = 'none' AND COALESCE(ins_paid, 0) <> 0 AND cause IS NULL AND first_posted BETWEEN ? AND ?"
    c.execute("UPDATE ema_checks SET cause = 'after_feed' WHERE match = 'none' AND COALESCE(ins_paid, 0) <> 0 AND first_posted > ?", (end,))
    c.execute("UPDATE ema_checks SET cause = 'before_feed' WHERE match = 'none' AND COALESCE(ins_paid, 0) <> 0 AND first_posted < ?", (first,))
    c.execute(f"UPDATE ema_checks SET cause = 'damaged' WHERE {judged} AND COALESCE(damaged, 0) = 1", (first, end))
    # 1. misnumbered: paired one to one with an unmatched 835 of the same group, closest date, then closest amount
    _unmatched_traces(c)
    cand = c.execute(f"""SELECT e.check_no, e.payer, u.tk,
                                abs(julianday(u.paid_on) - julianday(e.first_posted)) AS dd, abs(u.paid - e.ins_paid) AS da
                         FROM ema_checks e JOIN temp.ec_ut u ON u.grp = e.payer_group
                              AND u.paid_on BETWEEN date(e.first_posted, '-{MISNUMBER_BEFORE} days') AND date(e.first_posted, '+{MISNUMBER_AFTER} days')
                              AND abs(u.paid - e.ins_paid) <= {MISNUMBER_CENTS}
                         WHERE e.match = 'none' AND COALESCE(e.ins_paid, 0) <> 0 AND e.cause IS NULL AND e.first_posted BETWEEN ? AND ?
                         ORDER BY dd, da, e.check_no, e.payer, u.tk""", (first, end)).fetchall()
    used_c, used_t, pairs = set(), set(), []
    for chk, payer, tk, _dd, _da in cand:
        if (chk, payer) in used_c or tk in used_t:
            continue
        used_c.add((chk, payer))
        used_t.add(tk)
        pairs.append((tk, chk, payer))
    c.executemany("UPDATE ema_checks SET cause = 'misnumbered', pair_trace = ? WHERE check_no = ? AND payer = ?", pairs)
    # 1b. misnumbered in part: EMA posted part of an 835 under its own number and the rest under another. A check of the
    # same payer family, in the same window, within $1 of what that 835 still lacks in EMA, is that rest (C4 then sees
    # the 835 posted in full and C1 does not count the money as having no remittance)
    c.execute("DROP TABLE IF EXISTS temp.ec_short")
    c.execute("""CREATE TEMP TABLE ec_short AS
        SELECT t.transaction_key AS tk, t.payment_date AS paid_on, CAST(rw_payer_family(rw_payer_group(t.payer_name)) AS TEXT) AS fam,
               COALESCE(t.claim_paid_total_cents, 0) - x.ema AS short
        FROM transactions t JOIN (SELECT trace_key AS tk, SUM(ins_paid) AS ema FROM ema_checks WHERE trace_key IS NOT NULL
                                  GROUP BY trace_key) x ON x.tk = t.transaction_key
        WHERE COALESCE(t.superseded, 0) = 0 AND COALESCE(t.claim_paid_total_cents, 0) - x.ema > ?""", (MISNUMBER_CENTS,))
    c.execute("CREATE INDEX temp.ix_ec_short ON ec_short(fam, paid_on)")
    cand = c.execute(f"""SELECT e.check_no, e.payer, u.tk,
                                abs(julianday(u.paid_on) - julianday(e.first_posted)) AS dd, abs(u.short - e.ins_paid) AS da
                         FROM ema_checks e JOIN temp.ec_short u ON u.fam = rw_payer_family(e.payer_group)
                              AND u.paid_on BETWEEN date(e.first_posted, '-{MISNUMBER_BEFORE} days') AND date(e.first_posted, '+{MISNUMBER_AFTER} days')
                              AND abs(u.short - e.ins_paid) <= {MISNUMBER_CENTS}
                         WHERE e.match = 'none' AND COALESCE(e.ins_paid, 0) > 0 AND e.cause IS NULL AND e.first_posted BETWEEN ? AND ?
                         ORDER BY dd, da, e.check_no, e.payer, u.tk""", (first, end)).fetchall()
    part_pairs = []
    for chk, payer, tk, _dd, _da in cand:
        if (chk, payer) in used_c or tk in used_t:
            continue
        used_c.add((chk, payer))
        used_t.add(tk)
        part_pairs.append((tk, chk, payer))
    c.executemany("UPDATE ema_checks SET cause = 'misnumbered', pair_trace = ? WHERE check_no = ? AND payer = ?", part_pairs)
    _drop(c, "ec_short")
    out["pairs"] = len(pairs) + len(part_pairs)
    out["pairs_in_part"] = len(part_pairs)
    # 2. separate_payee: the check's dollars on the ASC's facility claims
    c.execute("DROP TABLE IF EXISTS temp.ec_sep")
    c.execute("""CREATE TEMP TABLE ec_sep AS
        SELECT y.check_no AS check_no, y.payer AS payer, SUM(y.ins_paid) AS cents
        FROM ema_line_payments y JOIN ema_lines l ON l.link = y.link AND l.svc = y.svc AND l.cpt = y.cpt
        WHERE y.check_no <> '' AND (COALESCE(l.facility, 0) = 1 OR EXISTS (SELECT 1 FROM ema_link_map m WHERE m.link = l.twin_link
              AND COALESCE(m.conflict, 0) = 0 AND m.bill IS NOT NULL AND COALESCE(m.facility, 0) = 0))
        GROUP BY y.check_no, y.payer""")
    c.execute("CREATE INDEX temp.ix_ec_sep ON ec_sep(check_no, payer)")
    c.execute(f"""UPDATE ema_checks SET cause = 'separate_payee' WHERE {judged} AND ins_paid > 0
                  AND COALESCE((SELECT s.cents FROM temp.ec_sep s WHERE s.check_no = ema_checks.check_no AND s.payer = ema_checks.payer), 0)
                      >= {SEPARATE_SHARE} * ins_paid""", (first, end))
    # 3-5. against the matched checks of the 365 days before the check's first posting
    c.execute("DROP TABLE IF EXISTS temp.ec_mt")
    c.execute("""CREATE TEMP TABLE ec_mt AS SELECT CAST(payer AS TEXT) AS payer, CAST(payer_group AS TEXT) AS grp,
                        CAST(first_posted AS TEXT) AS posted, CAST(shape AS TEXT) AS shape
                 FROM ema_checks WHERE match IN ('exact', 'loose')""")
    c.execute("CREATE INDEX temp.ix_ec_mt_p ON ec_mt(payer, posted)")
    c.execute("CREATE INDEX temp.ix_ec_mt_ps ON ec_mt(payer, shape, posted)")
    c.execute("CREATE INDEX temp.ix_ec_mt_g ON ec_mt(grp, posted)")
    c.execute("CREATE INDEX temp.ix_ec_mt_s ON ec_mt(grp, shape, posted)")
    win = f"m.posted BETWEEN date(ema_checks.first_posted, '-{HISTORY_DAYS} days') AND ema_checks.first_posted"
    c.execute(f"""UPDATE ema_checks SET cause = 'no_era_va' WHERE {judged} AND payer_kind = 'va'
                  AND NOT EXISTS (SELECT 1 FROM temp.ec_mt m WHERE m.grp = ema_checks.payer_group AND {win})""", (first, end))
    c.execute(f"""UPDATE ema_checks SET cause = 'no_era' WHERE {judged}
                  AND NOT EXISTS (SELECT 1 FROM temp.ec_mt m WHERE m.payer = ema_checks.payer AND {win})""", (first, end))
    by_name = f"(SELECT COUNT(*) FROM temp.ec_mt m WHERE m.payer = ema_checks.payer AND {win})"
    by_name_shape = f"(SELECT COUNT(*) FROM temp.ec_mt m WHERE m.payer = ema_checks.payer AND m.shape = ema_checks.shape AND {win})"
    by_grp = f"(SELECT COUNT(*) FROM temp.ec_mt m WHERE m.grp = ema_checks.payer_group AND {win})"
    by_grp_shape = f"(SELECT COUNT(*) FROM temp.ec_mt m WHERE m.grp = ema_checks.payer_group AND m.shape = ema_checks.shape AND {win})"
    c.execute(f"""UPDATE ema_checks SET cause = 'feed_gap' WHERE {judged} AND CASE
                    WHEN {by_name} >= {FEED_GAP_MIN} THEN {by_name_shape} >= {FEED_GAP_SHAPE} * {by_name}
                    ELSE {by_grp} >= {FEED_GAP_MIN} AND {by_grp_shape} >= {FEED_GAP_SHAPE} * {by_grp} END""", (first, end))
    c.execute(f"UPDATE ema_checks SET cause = 'other' WHERE {judged}", (first, end))
    c.execute("DELETE FROM ema_months WHERE measure='no835'")
    c.execute("""INSERT INTO ema_months (month, payer, measure, detail, cents, rows)
                 SELECT substr(first_posted, 1, 7), COALESCE(payer, ''), 'no835', cause, SUM(ins_paid), COUNT(*) FROM ema_checks
                 WHERE cause IS NOT NULL AND first_posted IS NOT NULL GROUP BY 1, 2, 4""")
    _drop(c, "ec_sep", "ec_mt")
    c.commit()
    for cause, n, cents in c.execute("""SELECT cause, COUNT(*), SUM(ins_paid) FROM ema_checks WHERE cause IS NOT NULL
                                        AND first_posted BETWEEN ? AND ? GROUP BY cause""", (first, end)):
        out["by_cause"][cause] = {"checks": n, "cents": cents or 0}
    n, cents = c.execute("""SELECT COUNT(*), SUM(ins_paid) FROM ema_checks WHERE match IN ('exact', 'loose')
                            AND first_posted BETWEEN ? AND ?""", (first, end)).fetchone()
    out["matched"] = {"checks": n, "cents": cents or 0}
    out["payer_equivalence"] = len(learn_payer_equivalence(c))
    return out


C1_CELLS_KEY = "ema:c1_cells"


def _c1_cells(conn: sqlite3.Connection) -> dict:
    """C1's figures by month, matched or not, cause and payer group (checks and dollars), and per month what EMA posted
    as insurance payments in all and on checks: the small table c1_summary adds up (stored by reconcile_summary for the
    dashboard's copy, which holds only the checks no 835 carries)."""
    cells = [[m, int(matched or 0), cause, grp, n, cents] for m, matched, cause, grp, n, cents in conn.execute(
        """SELECT substr(first_posted, 1, 7), match IN ('exact', 'loose'), COALESCE(cause, ''), COALESCE(payer_group, ''),
                  COUNT(*), COALESCE(SUM(ins_paid), 0)
           FROM ema_checks WHERE first_posted IS NOT NULL AND COALESCE(ins_paid, 0) <> 0 GROUP BY 1, 2, 3, 4""")]
    paid = {m: c for m, c in conn.execute("""SELECT month, COALESCE(SUM(cents), 0) FROM ema_months WHERE measure = 'ins_paid'
                                             GROUP BY month""") if m}
    on_checks = {m: c for m, c in conn.execute("""SELECT substr(first_posted, 1, 7), COALESCE(SUM(ins_paid), 0) FROM ema_checks
                                                  WHERE first_posted IS NOT NULL GROUP BY 1""") if m}
    return {"cells": cells, "paid": paid, "on_checks": on_checks}


def c1_summary(conn: sqlite3.Connection, date_from: str | None = None, date_to: str | None = None) -> dict:
    """C1 by month, cause and payer group (dollars and checks only), for /api/ema/reconcile and the Data tab, over the
    whole months the range touches. On the dashboard's copy it is added up from the cells detection stored."""
    _prepare(conn)
    data = _c1_cells(conn) if _full_store(conn) else (_meta(conn, C1_CELLS_KEY, None) or {})
    lo, hi = (date_from or "")[:7], (date_to or "")[:7]

    def inside(m: Any) -> bool:
        return bool(m) and (not lo or m >= lo) and (not hi or m <= hi)
    out: dict = {"months": {}, "causes": {}, "payers": {}, "matched_cents": 0, "unmatched_cents": 0}
    for month, matched, cause, grp, n, cents in data.get("cells") or []:
        if not inside(month):
            continue
        cents = cents or 0
        m = out["months"].setdefault(month, {"matched": 0, "unmatched": 0, "causes": {}})
        if matched:
            m["matched"] += cents
            out["matched_cents"] += cents
            continue
        m["unmatched"] += cents
        out["unmatched_cents"] += cents
        key = cause or "unjudged"
        m["causes"][key] = m["causes"].get(key, 0) + cents
        cc = out["causes"].setdefault(key, {"checks": 0, "cents": 0})
        cc["checks"] += n
        cc["cents"] += cents
        p = out["payers"].setdefault(grp or "Unknown", {})
        p[key] = p.get(key, 0) + cents
    # insurance payments EMA posted with no check number at all: no remittance can be matched to them. ema_months holds
    # whole months, so both sides are taken over the whole months the range touches
    all_paid = sum(c or 0 for m, c in (data.get("paid") or {}).items() if inside(m))
    on_checks = sum(c or 0 for m, c in (data.get("on_checks") or {}).items() if inside(m))
    out["no_check_cents"] = all_paid - on_checks
    out["posted_cents"] = all_paid
    return out


def checks_csv(conn: sqlite3.Connection, *, cause: str | None = None, date_from: str | None = None,
               date_to: str | None = None) -> Iterator[list]:
    """/api/ema/checks.csv: the checks no 835 carries (check number, first posted date, EMA payer, amount, cause), what
    TriZetto or the payer needs to find the remittances. No patient data."""
    _prepare(conn)
    yield ["check_number", "first_posted", "last_posted", "ema_payer", "payer_group", "amount", "cause", "claims"]
    where, args = ["match = 'none'", "COALESCE(ins_paid, 0) <> 0"], []
    if cause:
        where.append("cause = ?")
        args.append(cause)
    if date_from:
        where.append("first_posted >= ?")
        args.append(date_from)
    if date_to:
        where.append("first_posted <= ?")
        args.append(date_to)
    cur = conn.execute(f"""SELECT check_no, first_posted, last_posted, payer, payer_group, ins_paid, cause, links FROM ema_checks
                           WHERE {' AND '.join(where)} ORDER BY first_posted, check_no""", args)
    while True:
        rows = cur.fetchmany(CHUNK)
        if not rows:
            break
        for chk, fp, lp, payer, grp, cents, cs, links in rows:
            yield [chk, fp, lp, payer, grp, f"{(cents or 0) / 100:.2f}", cs or "", links or 0]


# ----------------------------------------------------------------------------------------- C4: 835 payments not posted
def _claim_dates_of(conn: sqlite3.Connection, tks: Sequence[str]) -> dict[str, dict]:
    """For these 835 payments: their claims' service dates and claim ids (never a payer's bonus paid as a claim of its own,
    bonus_claim_sql: no claim to post), and each claim's ('claims': [(claim id, its service dates, what it paid)], for
    Production's coverage claim by claim). A payment of such claims alone (a bonus check EMA holds more under than its
    bonus, the payer's over-posting) has its bonus claims' service dates, for Production's coverage, and no claim id."""
    out: dict[str, dict] = {}
    alone: dict[str, list] = {}
    for part in _chunks(list(tks)):
        _temp(conn, "ec_tk", ["tk TEXT PRIMARY KEY"], [(t,) for t in part])
        for tk, lo, hi, pcn, is_bonus, paid in conn.execute(f"""SELECT c.transaction_key,
                    COALESCE(c.statement_from, (SELECT MIN(l.service_date) FROM lines l WHERE l.claim_key = c.claim_key)),
                    COALESCE(c.statement_to, c.statement_from, (SELECT MAX(l.service_date) FROM lines l WHERE l.claim_key = c.claim_key)),
                    c.patient_control_number, {bonus_claim_sql('c')}, COALESCE(c.paid_cents, 0)
                FROM claims c WHERE c.transaction_key IN (SELECT tk FROM temp.ec_tk)"""):
            if is_bonus:
                alone.setdefault(tk, []).extend(x for x in (lo, hi) if x)
                continue
            d = out.setdefault(tk, {"svcs": [], "pcns": [], "claims": []})
            for x in (lo, hi):
                if x:
                    d["svcs"].append(x)
            if pcn:
                d["pcns"].append(pcn)
            d["claims"].append((pcn, [x for x in (lo, hi) if x], int(paid or 0)))
    _drop(conn, "ec_tk")
    for tk, svcs in alone.items():
        out.setdefault(tk, {"svcs": svcs, "pcns": [], "claims": []})
    return out


def _remit_covered(boxes: Sequence[dict], paid_on: str, svcs: Sequence[str]) -> str | None:
    """Whether Production must hold this 835 payment's postings: 'service' when each of its claims' service dates is in a
    current service-date box whose as_of is at least 21 days after the payment, 'posted' when posted-date boxes cover the
    payment date - 3 to + 21 days, else None."""
    need = _add(paid_on, UNPOSTED_SERVICE_LAG) or ""
    sboxes = [b for b in boxes if b.get("scope") != "posted"]
    if svcs and all(any((b.get("svc_lo") or "") <= s <= (b.get("svc_hi") or "") and (b.get("as_of") or "") >= need
                        for b in sboxes) for s in svcs):
        return "service"
    lo, hi = _add(paid_on, UNPOSTED_POSTED[0]), _add(paid_on, UNPOSTED_POSTED[1])
    if not lo:
        return None
    cur = lo
    for a, z in sorted((b.get("posted_lo") or "", b.get("posted_hi") or "") for b in boxes if b.get("scope") == "posted"):
        if a > cur:
            break
        cur = max(cur, _add(z, 1) or cur)
        if cur > hi:
            return "posted"
    return None


def bonus_claim_sql(c: str = "c") -> str:
    """SQL true for a claim (the claims row named `c`) that carries a payer's bonus, never a claim payment: it paid what it
    charged (not $0), and its service lines, at least one, are all procedure code BONUS (BONUS_CODES). A line coded BONUS
    on a claim paid below its charge, or beside a line of another code, leaves the claim a claim. Plain SQL."""
    codes = ", ".join(f"'{x}'" for x in BONUS_CODES)
    return (f"(COALESCE({c}.paid_cents, 0) <> 0 AND {c}.paid_cents = {c}.charge_cents "
            f"AND EXISTS (SELECT 1 FROM lines bx WHERE bx.claim_key = {c}.claim_key) "
            f"AND NOT EXISTS (SELECT 1 FROM lines bx WHERE bx.claim_key = {c}.claim_key "
            f"AND COALESCE(bx.procedure_code, '') NOT IN ({codes})))")


def _bonus_payments(conn: sqlite3.Connection) -> dict[str, dict]:
    """{transaction key: {'claims', 'cents', 'all'}}: the 835 payments that carry a payer's bonus (bonus_claim_sql), with
    the bonus claims' number and money, and whether every claim of the payment is one (a bonus check). One pass over the
    lines coded BONUS, then only those payments' claims."""
    out: dict[str, dict] = {}
    if not _table(conn, "lines") or not _table(conn, "claims"):
        return out
    codes = ", ".join(f"'{x}'" for x in BONUS_CODES)
    for tk, n, cents in conn.execute(f"""SELECT c.transaction_key, COUNT(*), SUM(COALESCE(c.paid_cents, 0)) FROM claims c
                                         WHERE c.claim_key IN (SELECT claim_key FROM lines WHERE procedure_code IN ({codes}))
                                           AND c.transaction_key IS NOT NULL AND {bonus_claim_sql('c')}
                                         GROUP BY c.transaction_key"""):
        out[tk] = {"claims": int(n or 0), "cents": int(cents or 0), "all": False}
    for part in _chunks(sorted(out)):
        _temp(conn, "ec_bn", ["tk TEXT PRIMARY KEY"], [(x,) for x in part])
        for tk, n in conn.execute("""SELECT transaction_key, COUNT(*) FROM claims WHERE transaction_key IN (SELECT tk FROM temp.ec_bn)
                                     GROUP BY transaction_key"""):
            out[tk]["all"] = int(n or 0) == out[tk]["claims"]
        _drop(conn, "ec_bn")
    return out


def bonus_on_claims(overs: Iterable[Any], cents: int, extra: int = 0, lacks: int = 0, own: Iterable[Any] = ()) -> bool:
    """Whether EMA holds a payer's bonus paid beside a payment's claims (bonus_claim_sql; `cents`, above $0) on those claims:
    one claim, or the claims together, holding more under the payment's checks than the payment left there (K8's
    'over_claims', their cents in `overs`) by the bonus, within max($1, 0.5%). The review of 11 Dec 2026: EMA posted a
    fund's bonus on a claim, and the bonus left out of the check's sum hid what another claim of the check lacked. A claim
    over by another amount is money posted on the wrong claim, never the bonus; unless EMA holds more under the checks
    than the claims paid (`extra`, given only above C4's rounding) and the claims together hold the bonus beyond what
    they paid and at most what the check's own claims lack besides (`lacks`, K8's 'missing'): the bonus, and a claim's
    money posted on the wrong claim beside it, which that claim then lacks. Never on the extra alone: money EMA holds
    under the check on another claim is another payment's, filed under this number (the same payer's offset reads it),
    or a claim's posted on the wrong claim (the review's third pass); the claims holding less than the bonus beyond what
    they paid hold a claim's money, not the bonus; and claims holding more than the bonus and their own check's lacks
    hold another payment's money (the review's fourth pass: a payment's money EMA filed on a claim the bonus's check also
    paid was read as the bonus, and that payment was listed for it). EMA does not post a bonus to a claim, so there the
    bonus is read as not posted; unless what of the claims' excess sits on the lines the payment paid there (K8's
    'own_overs', in `own`: a bonus EMA posts on a claim goes on its line, another payment's money on the line that payment
    paid) is the bonus, on one claim or the claims together. Left out there, the bonus EMA holds would offset that much
    more of the other payment, and hide what it lacks."""
    xs = [int(x or 0) for x in overs if int(x or 0) > 0]
    mine = [int(x or 0) for x in own if int(x or 0) > 0]
    tol = max(DIFF_MIN, DIFF_SHARE * abs(cents))
    return cents > 0 and bool(xs) and (any(abs(x - cents) <= tol for x in xs + mine) or abs(sum(xs) - cents) <= tol
                                       or (bool(mine) and abs(sum(mine) - cents) <= tol)
                                       or (extra > 0 and cents - tol <= sum(xs) <= cents + max(0, int(lacks or 0)) + tol))


def _bonus_places(overs: Iterable[dict], cents: int) -> tuple[list[dict], list[dict]]:
    """Where among the claims K8 found EMA over-posted under a payment's checks ('over_claims') EMA holds the payer's bonus
    (`cents`): the claim over by the bonus first (bonus_on_claims), then the largest. Returns (the over claims less the
    bonus, the largest first; the claims holding it, each with its part of it, how 'bonus')."""
    tol = max(DIFF_MIN, DIFF_SHARE * abs(cents))
    left = int(cents)
    rest: list[dict] = []
    on: list[dict] = []
    for o in sorted((o for o in overs if isinstance(o, dict)),
                    key=lambda o: (abs(int(o.get("cents") or 0) - cents) > tol, -int(o.get("cents") or 0), str(o.get("claim") or ""))):
        c = int(o.get("cents") or 0)
        take = max(0, min(left, c))
        if take > 0:
            on.append(dict(o, cents=take, how="bonus"))
            left -= take
        if c - take > 100:
            rest.append(dict(o, cents=c - take))
    return sorted(rest, key=lambda m: (-m["cents"], str(m.get("claim") or ""))), on


def _proto(signal: str, category: str, severity: str, actionable: str, title: str, *, key_parts: tuple, claim: dict,
           expected: int | None, shortfall: int | None, evidence: dict, carc: str | None = None, rarc: str | None = None,
           id_signal: str | None = None, deadline: str | None = None, basis: str | None = None, hint: str | None = None,
           source: str = "ema", link: int | None = None, heir_keys: Sequence[tuple] = (), **extra: Any) -> dict:
    """A proto-finding: what the wiring passes to Detector._emit(signal, category, severity, actionable, title, None,
    expected, shortfall, carc, rarc, evidence, key_parts=..., claim=..., id_signal=...), then sets appeal_deadline,
    deadline_basis, hint, source and ema_link on the stored item. `heir_keys` are (id signal, *key parts) of items whose
    work this one inherits."""
    out = {"signal": signal, "id_signal": id_signal, "key_parts": tuple(key_parts), "category": category, "severity": severity,
           "actionable": actionable, "title": title, "claim": claim, "expected_cents": expected, "shortfall_cents": shortfall,
           "carc": carc, "rarc": rarc, "evidence": evidence, "appeal_deadline": deadline, "deadline_basis": basis, "hint": hint,
           "source": source, "ema_link": link, "heir_keys": [tuple(h) for h in heir_keys]}
    out.update(extra)
    return out


def _unposted_since(conn: sqlite3.Connection, t: str) -> str:
    """The first payment day C4 judges: 365 days back, or Production's first posting when that is older (the earliest day
    any EMA check was first posted: from then on its silence on a payment proves EMA never posted it, as the weekly
    self-audit reads it), never before UNPOSTED_FROM (the money-gaps catalog's NP1: a payment older than 365 days inside
    Production's span was on no list while the audit counted it)."""
    since = _add(t, -UNPOSTED_DAYS) or t
    first = conn.execute("SELECT MIN(first_posted) FROM ema_checks WHERE COALESCE(first_posted, '') <> ''").fetchone()[0] \
        if _table(conn, "ema_checks") else None
    first = str(first or "")[:10]
    if first and first < since:
        since = max(first, UNPOSTED_FROM)
    return since


def _earlier_under(conn: sqlite3.Connection, rows: Sequence[tuple], since: str) -> list[tuple]:
    """The standing 835s paid before the first day C4 judges (`since`) under a check number one of its payments (`rows`)
    carries, shaped as `rows` are for _shared_numbers: (key, payment date, group, None, payer, claims paid, check key). A
    payer can use a number again (the review of this branch, L5): EMA's posting of the earlier payment, which the ledger
    gives to the newest 835 of the number, is never the newer one's."""
    keys = sorted({str(r[-1]) for r in rows if r[-1] and _tail(r[-1])})
    if not keys:
        return []
    _temp(conn, "ec_se", ["k TEXT PRIMARY KEY"], [(k,) for k in keys])
    got = conn.execute("""SELECT t.transaction_key, t.payment_date, rw_payer_group(t.payer_name), NULL, t.payer_name,
                                 COALESCE(t.claim_paid_total_cents, 0), rw_ckey(t.trace_number)
                          FROM transactions t WHERE COALESCE(t.superseded, 0) = 0 AND t.payment_date < ?
                            AND rw_ckey(t.trace_number) IN (SELECT k FROM temp.ec_se)
                          ORDER BY t.payment_date, t.transaction_key""", (since,)).fetchall()
    _drop(conn, "ec_se")
    return got


def _shared_numbers(conn: sqlite3.Connection, rows: Sequence[tuple], earlier: Sequence[tuple] = ()) -> tuple[dict, dict]:
    """The money-gaps catalog's NP2: the payments among C4's `rows` (unposted_remits' query: key first, payment date, group,
    kind, payer, claims paid, ..., the trace's check key last) whose check number another of them carries too. The ledger
    gives each EMA check (number, payer) to one 835 of the number (its trace_key: the one of its payer group, then the
    newest), and C4 skipped every other 835 of the number as matched by a key no EMA check carries: a payer's check split
    over two 835s, or another payer's 835 under the same paper number, was on no list.
    Here the payments of one number are taken by payer (the payer family, _family: a Medicare Advantage or Medicaid plan
    by its company), and so are EMA's checks of the number (exactly the number, or given to one of the payments). A check
    of a payer none of the payments has (EMA's name for a plan's administrator, say) is the one payer's whose own checks
    are missing there, when exactly one is; else it stays with the payment the ledger gave it to. EMA files some of a
    payer's money under another payer's name, so each payer also has as its own what EMA posted under the number, whatever
    the name, on the bills only its own 835s of the number paid: at most what they paid there beyond what its own checks
    hold, taken off the holder's (_held_on_own_bills, the review of this branch, N1). `earlier` (_earlier_under): 835s under
    these numbers too old to be judged. Each takes part with its payer, and what EMA posted under the number on a bill they
    paid is theirs, at most what they paid there, once the judged 835s of the payer have what they paid there (L5).
    Returns (own, splits):
    own {transaction key: {'checks': {(check, EMA payer): None, or the only bills a check of another payer's is its own
    on}, 'posted': cents, 'none': whether all EMA holds there is another payment's, 'zero_only': bool, 'split': key or None,
    'before': the payer's earlier use of the number, {'remittances', 'last', 'cents': EMA's postings of it} or None}} for
    each payment of such a number, `earlier` never among them; splits {key:
    {'number', 'members': [transaction keys, oldest first], 'paid', 'posted', 'paid_of' ({transaction key: cents}), 'apart'}} for the
    payers with two or more 835s under one number: one check, judged together (unposted_remits, _whole_check). 'apart':
    their first and last day, when more than ONE_CHECK_DAYS lie between them: the payer used one number for several payments
    (a placeholder, say), and the item says so (the review of this branch, L4); None for one check. A key of punctuation
    alone is no number: its 835s are never one check."""
    old = {r[0] for r in earlier}
    by_key: dict[str, list] = defaultdict(list)
    for r in (*rows, *earlier):
        if r[-1]:
            by_key[str(r[-1])].append(r)
    keys = {k: v for k, v in by_key.items() if len(v) > 1}
    if not keys or not _table(conn, "ema_checks"):
        return {}, {}
    members = {r[0]: k for k, v in keys.items() for r in v}
    checks: dict[str, dict] = defaultdict(dict)       # key -> {(check, payer): (group, trace_key, cents, rows, zero rows)}
    _temp(conn, "ec_sk", ["k TEXT PRIMARY KEY"], [(k,) for k in sorted(keys)])
    _temp(conn, "ec_sm", ["tk TEXT PRIMARY KEY"], [(t,) for t in sorted(members)])
    for chk, payer, grp, tk, ck, cents, n, z in conn.execute(
            """SELECT check_no, payer, payer_group, trace_key, rw_ckey(check_no), COALESCE(ins_paid, 0), COALESCE(rows, 0),
                      COALESCE(zero_rows, 0)
               FROM ema_checks WHERE check_no IS NOT NULL AND check_no <> ''
                 AND (trace_key IN (SELECT tk FROM temp.ec_sm) OR rw_ckey(check_no) IN (SELECT k FROM temp.ec_sk))"""):
        k = members.get(tk) if tk in members else ck
        if k in keys:
            checks[k][(chk, payer)] = (grp, tk, int(cents or 0), int(n or 0), int(z or 0))
    _drop(conn, "ec_sk", "ec_sm")
    own: dict[str, dict] = {}
    splits: dict[str, dict] = {}
    plan: dict[str, tuple] = {}
    for k, rs in keys.items():
        fams: dict[str, list] = defaultdict(list)
        for r in rs:
            fams[_family(r[2])].append(r)
        fam_of = {r[0]: f for f, v in fams.items() for r in v}
        mine: dict[str, dict] = defaultdict(dict)
        alias: dict = {}
        for c, (grp, tk, cents, n, z) in checks.get(k, {}).items():
            f = _family(grp)
            if f in fams:
                mine[f][c] = (cents, n, z)
            else:
                alias[c] = (tk, cents, n, z)
        orphans = [f for f in fams if not mine.get(f)]
        for c, (tk, cents, n, z) in alias.items():
            f = orphans[0] if len(orphans) == 1 else fam_of.get(tk)
            if f:
                mine[f][c] = (cents, n, z)
        plan[k] = (fams, mine)
    # the review of this branch, N1: EMA can file a payer's money under another payer's name (a plan's administrator, under the
    # plan's: another 835's payer here), all of it or one claim of it. What EMA posted under the number on the bills only a
    # payer's own 835s of the number paid is that payer's, at most what they paid there beyond what its own checks hold; it
    # leaves the posted total of the payer whose check holds it, which never paid those bills under the number
    many = {k for k, (fams, _mine) in plan.items() if len(fams) > 1 and checks.get(k)}
    again = {k for k in plan if checks.get(k) and any(r[0] in old for r in keys[k])}       # L5: a number used before
    read = many | again
    paid_of, posts = _held_on_own_bills(conn, sorted({r[0] for k in read for r in keys[k]}), read) if read else ({}, {})
    for k, (fams, mine) in plan.items():
        holder = {c: g for g, cs in mine.items() for c in cs}       # the payer each EMA check of the number went to
        only: dict[str, dict] = defaultdict(lambda: defaultdict(set))   # payer -> {another payer's check: its bills there}
        off: dict[str, int] = defaultdict(int)                          # payer -> what of its checks is another payment's
        for f in (list(fams) if k in many else ()):
            others = {b for g, v in fams.items() if g != f for r in v for b in paid_of.get(r[0], {})}
            on: dict[str, int] = defaultdict(int)          # what the payer's own 835s of the number paid on each bill
            for r in fams[f]:
                for b, cents in paid_of.get(r[0], {}).items():
                    on[b] += cents
            for b, cents in sorted(on.items()):
                if b in others:
                    continue                # a bill another 835 of the number paid too: that payer's posting there, never this one's
                held = posts.get((k, b)) or {}
                room = cents - sum(amt for c, amt in held.items() if holder.get(c) == f)
                for c, amt in sorted(held.items()):
                    g = holder.get(c)
                    take = min(room, amt)
                    if g == f or take <= 0:
                        continue
                    room -= take
                    if g is not None:
                        x = mine[g][c]
                        mine[g][c] = (x[0] - take, x[1], x[2])
                        off[g] += take
                    x = mine[f].get(c, (0, 0, 0))
                    mine[f][c] = (x[0] + take, x[1] + 1, x[2])
                    only[f][c].add(b)
        for f, all_ in fams.items():
            v = [r for r in all_ if r[0] not in old]
            if not v:
                continue
            cs = mine.get(f) or {}
            posted = sum(x[0] for x in cs.values())
            n_rows, n_zero = sum(x[1] for x in cs.values()), sum(x[2] for x in cs.values())
            before = None
            if len(v) < len(all_) and k in again:
                # L5: the number was the payer's before. EMA's postings on a bill are the judged 835s' first, at most what they
                # paid there, then the earlier ones'
                here, there = defaultdict(int), defaultdict(int)
                for r in all_:
                    for b, cents in paid_of.get(r[0], {}).items():
                        (there if r[0] in old else here)[b] += cents
                cents = sum(max(0, min(paid, sum(amt for c, amt in (posts.get((k, b)) or {}).items() if c in cs)
                                       - max(0, here.get(b, 0)))) for b, paid in there.items())
                if cents > 0:
                    posted -= cents
                    off[f] += cents
                    before = {"remittances": len(all_) - len(v), "last": max(str(r[1] or "")[:10] for r in all_ if r[0] in old),
                              "cents": cents}
            if len(fams) == 1 and len(v) == 1 and before is None:
                continue                # nothing to tell apart: the payment keeps the checks the ledger gave its trace
            split = f"{k}|{f}" if len(v) > 1 and _tail(k) else None         # punctuation alone is no number they share (L4)
            if split:
                days = sorted(str(r[1] or "")[:10] for r in v)
                splits[split] = {"number": k, "members": [r[0] for r in sorted(v, key=lambda r: (r[1] or "", r[0]))],
                                 "paid": sum(int(r[5] or 0) for r in v), "posted": posted,
                                 "paid_of": {r[0]: int(r[5] or 0) for r in v},
                                 "apart": (days[0], days[-1]) if (_days(days[0], days[-1]) or 0) > ONE_CHECK_DAYS else None}
            for r in v:
                own[r[0]] = {"checks": {c: frozenset(only[f][c]) if c in only[f] else None for c in cs}, "posted": posted,
                             "none": off[f] > 0 and posted <= 0, "zero_only": n_rows > 0 and n_rows == n_zero, "split": split,
                             "before": before}
    return own, splits


def _held_on_own_bills(conn: sqlite3.Connection, tks: Sequence[str], ckeys: set[str]) -> tuple[dict, dict]:
    """For _shared_numbers (N1): what each of these 835 payments paid on each bill ({transaction key: {bill: cents}}; never
    a payer's bonus paid as a claim of its own), and EMA's insurance postings under each of these check numbers (by
    rw_ckey) on those bills' EMA claims ({(check key, bill): {(check, EMA payer): cents}}), read through the trusted links
    K8 reads (ema_link_map, no conflict, no facility)."""
    paid_of: dict[str, dict] = defaultdict(lambda: defaultdict(int))
    posts: dict[tuple, dict] = defaultdict(lambda: defaultdict(int))
    if not tks or not ckeys or not _table(conn, "ema_line_payments") or not _table(conn, "ema_link_map"):
        return paid_of, posts
    for part in _chunks(list(tks)):
        _temp(conn, "ec_hb", ["tk TEXT PRIMARY KEY"], [(t,) for t in part])
        for tk, pcn, paid in conn.execute(f"""SELECT c.transaction_key, c.patient_control_number, COALESCE(c.paid_cents, 0)
                                              FROM claims c WHERE c.transaction_key IN (SELECT tk FROM temp.ec_hb)
                                                AND NOT {bonus_claim_sql('c')}"""):
            b = _bill(pcn)
            if b:
                paid_of[tk][b] += int(paid or 0)
        _drop(conn, "ec_hb")
    bills = sorted({b for v in paid_of.values() for b in v})
    bill_of_link: dict[int, set] = defaultdict(set)
    for part in _chunks(bills):
        _temp(conn, "ec_hl", ["bill TEXT PRIMARY KEY"], [(b,) for b in part])
        for b, lk in conn.execute("""SELECT bill, link FROM ema_link_map WHERE bill IN (SELECT bill FROM temp.ec_hl)
                                     AND COALESCE(conflict, 0) = 0 AND COALESCE(facility, 0) = 0"""):
            bill_of_link[lk].add(b)
        _drop(conn, "ec_hl")
    _temp(conn, "ec_hk", ["k TEXT PRIMARY KEY"], [(k,) for k in sorted(ckeys)])
    for part in _chunks(sorted(bill_of_link)):
        _temp(conn, "ec_hy", ["link INTEGER PRIMARY KEY"], [(x,) for x in part])
        for lk, chk, payer, ck, cents in conn.execute(
                """SELECT link, check_no, payer, rw_ckey(check_no), ins_paid FROM ema_line_payments
                   WHERE link IN (SELECT link FROM temp.ec_hy) AND COALESCE(ins_paid, 0) <> 0
                     AND rw_ckey(check_no) IN (SELECT k FROM temp.ec_hk)"""):
            for b in bill_of_link.get(lk, ()):
                posts[(ck, b)][(chk, payer)] += int(cents or 0)
        _drop(conn, "ec_hy")
    _drop(conn, "ec_hk")
    return paid_of, posts


def _sent_again(conn: sqlite3.Connection, own: dict, splits: dict, copies: dict, left: dict) -> tuple[set, dict]:
    """Takes out of each split check (`own` and `splits`, _shared_numbers') what one 835 of it repeats of another (`left`,
    _no_trace_copies'), so a claim on two versions of one remittance counts once (the release review of 22 Dec 2026, G3):
    out of its members where a version pays nothing else (`copies`), and out of what the check paid. Where EMA posted the
    claim for each version, that second posting is the other version's: it leaves what EMA holds under the number, at most
    what the version repeats ('again_on', {835: what of it sits on its claims}). Read as money EMA holds too much, it would
    have been set off against another payment of the patient. A check with one 835 left is that one's own (no split).
    Returns (the claim keys left out, {such an 835: it and its copies})."""
    out: set = set()
    alone: dict[str, list] = {}
    again = {k: sp for k, sp in splits.items() if any(m in left for m in sp["members"])}
    if not again:
        return out, alone
    paid_of, posts = _held_on_own_bills(conn, sorted({m for sp in again.values() for m in sp["members"]}),
                                        {sp["number"] for sp in again.values()})
    for key, sp in again.items():
        repeats: Counter = Counter()                    # bill -> what the versions repeat there
        for m in sp["members"]:
            for pcn, claims in (left.get(m) or {}).items():
                cents = sum(c for _ck, c in claims)
                out.update(ck for ck, _c in claims)
                sp["paid"] -= cents
                sp["paid_of"][m] -= cents
                if _bill(pcn) in paid_of.get(m, {}):
                    repeats[_bill(pcn)] += cents
        checks = own[sp["members"][0]]["checks"]
        twice: dict[str, int] = {}                      # bill -> what of it EMA posted for each version
        for b, cents in repeats.items():
            held = sum(amt for c, amt in (posts.get((sp["number"], b)) or {}).items()
                       if c in checks and (checks[c] is None or b in checks[c]))
            more = held - (sum(paid_of[m].get(b, 0) for m in sp["members"] if m in paid_of) - cents)
            twice[b] = max(0, min(more, cents)) if cents > 0 else min(0, max(more, cents))
        sp["copies"] = [m for m in sp["members"] if m in copies]
        sp["members"] = [m for m in sp["members"] if m not in copies]
        sp["again_on"] = {m: sum(cents for b, cents in twice.items() if b in paid_of.get(m, {})) for m in sp["members"]}
        sp["posted"] -= sum(twice.values())
        for m in sp["members"]:
            own[m]["posted"] = sp["posted"]
        if len(sp["members"]) == 1:
            own[sp["members"][0]]["split"] = None
            alone[sp["members"][0]] = [*sp["members"], *sp["copies"]]
            del splits[key]
    return out, alone


def _held_unseen(d: dict, j: dict) -> int:
    """What EMA holds under a payment's own number (`d`) on none of the claims it can be read on (`j`, the claim by claim
    reading): the money, first, of the payment's claims with no EMA claim to read (none on file, or its link in conflict).
    Such a claim shows nothing, so all of its payment reads as missing, up to what the check is short by; and a check is
    short by what its other claims explain too. A payer's own $40, added to a line and kept back, or a payment taken back
    since, was then money to post on a claim whose money EMA held (found when the owner's decision of 22 Dec 2026 took away
    the $25 floor that hid the small ones; a real check did carry money this way). A claim before Production's box is counted
    apart already (NP6), a number on several 835s is read as one check (unposted_remits' by_split), and an 835 with no
    number has nothing under it."""
    if d.get("split") or d.get("blank"):
        return 0
    blind = sum(int(m.get("cents") or 0) for m in j.get("missing_claims") or () if m.get("how") == "no_ema_claim"
                and _bill(m.get("claim")) not in (d.get("outside_bills") or ()))
    return min(blind, max(0, int(d["posted"]) - int(j.get("seen") or 0)))


def _whole_check(sp: dict, read: dict, nets: dict) -> None:
    """One check of a payer that came on several 835s (`sp`, a split of _shared_numbers), judged as a whole from what the
    claim by claim reading (`read`, _claims_unposted's results) found of each. An 835 of it can take money back, and EMA's
    posting of a takeback is no money EMA holds for another 835's claims, posted exactly or not at all (the release review
    of 22 Dec 2026, G1: read as money posted too much, it was set off against a claim EMA never posted, and that claim was
    on no list). Adds to `sp`:
      'held'   {835: what EMA holds under the number of its own claims, a takeback EMA posted counting below $0};
      'any'    {835: whether EMA holds anything of its own claims there};
      'over'   {835: what of its own takebacks EMA has not posted, beyond what EMA lacks of its payments};
      'back'   the same, less what nets another 835's payment of the same claim (below);
      'lacks'  what EMA lacks of the check: what it paid less what EMA holds under the number, 'back' put back in (a
               takeback to post and a payment to post are two postings, never one that hides the other);
      'spot'   the 835 on whose claims EMA holds the most beyond what the check paid there: what EMA holds beyond the whole
               check is its (G2 of the same review: put on the first 835, it hid another payment of the first one's claims,
               or was not found where it sits). The first one, where EMA's excess sits on none of the check's claims.
    One 835 can take a claim's payment back and another pay it again: where EMA has posted neither, it still holds the
    older payment, and only what the new one adds is to post. `nets` ({835: {bill: cents}}) receives that takeback, for the
    paying 835's own reading, each dollar of it once.
    A takeback of a claim no EMA claim on file is linked to cannot be seen on the claim: what EMA holds under the number
    beyond the claims it can be seen on says whether EMA posted it. Where that comes to what the check paid and took back
    on such claims, all of them are posted; else what is below $0 there is the takeback, as far as it went."""
    of = lambda m, k: (read.get(m) or {}).get(k)      # noqa: E731
    sp["held"] = {m: int(of(m, "held") or 0) for m in sp["members"]}
    sp["any"] = {m: bool(of(m, "any")) for m in sp["members"]}
    blind = {m: of(m, "blind") or (0, 0) for m in sp["members"]}        # (paid, taken back) on claims with no EMA claim on file
    sp["over"] = {m: max(0, sp["held"][m] - sp["paid_of"][m] - blind[m][1]) for m in sp["members"]}
    hidden = sum(took for _gave, took in blind.values())
    if hidden:
        rest = sp["posted"] - sum(sp["held"].values())
        hidden = 0 if abs(rest - sum(g - t for g, t in blind.values())) <= DIFF_MIN else max(0, hidden + min(0, rest))
        for m in sp["members"]:
            take = min(blind[m][1], hidden)
            sp["over"][m] += take
            hidden -= take
    back = dict(sp["over"])
    for m in sp["members"]:
        for b, (lack, owed) in sorted((of(m, "owed") or {}).items()):
            for t, cents in sorted(owed.items()):
                take = min(lack, cents, back.get(t, 0))
                if take > 0:
                    on = nets.setdefault(m, {})
                    on[b] = on.get(b, 0) + take
                    lack -= take
                    back[t] -= take
    sp["back"] = back
    sp["lacks"] = sp["paid"] - sp["posted"] + sum(back.values())
    # the first of those equal; a claim EMA posted for each of two versions of its remittance is no excess (_sent_again)
    sp["spot"] = max(sp["members"], key=lambda m: int(of(m, "beyond") or 0) - sp.get("again_on", {}).get(m, 0))


def unposted_remits(conn: sqlite3.Connection, *, today: str | None = None, save: bool = True,
                    taken: dict | None = None, gone: dict | None = None) -> list[dict]:
    """C4: the 835 payments EMA did not post. One REMIT_NOT_POSTED item per 835 payment (not superseded) dated within 365
    days, or since Production's first posting when that is older (never before 2025: _unposted_since), that Production
    covers (a current service-date box holding every claim's service date with an as_of at least 21 days after the
    payment, or posted-date boxes covering 3 days before to 21 days after it; or, NP6, such a box holding some of its
    claims: it is then judged on those claims alone, and what the report does not show posted of the others is counted
    apart, outside_box_n and outside_box_cents, the evidence's 'outside_box'), when either:
      - its trace matches no EMA check exactly or loosely, its claims paid over $1, and C1 did not pair it with a
        misnumbered EMA check ("not posted in EMA"); or
      - EMA posted less under it than its claims paid (CLP04, never the deposit) by more than $1 ("posted short"; $1 or less
        is rounding).
    Such a difference is then judged claim by claim (_claims_unposted, K8): what the payer took back since, the payer's
    newer word on a claim, a recoupment of another claim EMA posted under the check, money EMA posted under another
    number, a payment the same payer made twice with EMA holding one, and the payment's own fee are not money to post. A
    reversal of another payment no 835 on file carries (EMA posted that payment with no 835) is never taken from this one
    (_unfiled_reversals: its facts go in the evidence, 'unfiled_reversals'), nor is what EMA did not post of it under its
    remittance's number offset against it.
    A payment whose own number EMA carries only as $0 rows is first tested, like one no EMA check carries, for money
    posted under another number, by the payer EMA names on those rows (_zero_row_payers).
    A check number several standing 835s carry (_shared_numbers): EMA's checks of the number are each payment's only as far
    as they are of its payer, so another payer's 835 under the number is judged as its own payment (never posted, when no
    check of its payer is there); one payer's 835s under one number are one check, each judged by what EMA holds of its own
    claims under the number, and together never listed for more than the check lacks, what EMA's claims show missing first
    (the rest is the payer's money on the check's other claims, a posting to move: the evidence's 'shared_check'). What one
    that moved no money reported is no money the check lacks. A member of a check EMA holds in full leaves on purpose.
    An 835 with no trace number (NP10) can be no EMA check's: it is judged as one EMA never posted, by its claims (K8),
    and listed only for what claims EMA has a claim for lack ('no_trace' in the evidence; what no EMA claim on file shows,
    or all of an informational one, is counted apart: no_trace_n, no_trace_cents, the evidence's 'no_trace_unlinked_cents').
    What another standing 835 of the payer within 7 days carries too (_no_trace_copies: the same claim, processed the same)
    is counted apart (no_trace_copy_n, no_trace_copy_cents): a copy or an earlier version of it is never judged, and one
    that pays other claims too is judged on those (the evidence's 'copied'). So is a claim on two versions of one
    remittance under its own number (trace_copy_n, trace_copy_cents; _sent_again, G3).
    The item is what is left, never more than the trace's difference; what the claims explain is counted apart
    (accounted_n, accounted_cents; the payments made twice also as twice_n, twice_cents, a possible refund). `taken` is
    detection's ledger ({line key: [(day, cents)]}: what reversals and recoupments took from each payment line).
    What the claims show paid too much (the same lines paid twice with EMA holding the other payment, or a payment a person
    backed out of EMA with nothing left open on the claim: C04) is never money to post: when nothing else is missing the
    item says so ('overpaid'), and states.py has it wait for the payer to take it back. `gone` ({transaction key: reason}),
    when given, receives the payments this run judged and no longer lists, for the detector to retire their items on purpose
    (selfcheck's vanished check keeps an item that leaves without a route): 'unposted_explained' where nothing is left to
    post ($1 or less) by its own claims (EMA holds the money under its check, under another number or on its own claims,
    or the claims explain the rest), so even an item a person is working leaves; 'unposted_not_listed' where money is
    still missing that C4 does not list (set against another check of the payer within 60 days), or where C4 can check
    nothing of an 835 with no trace any more (no EMA claim on file for any of its claims), so an item a person is working
    stays (the review of this branch, N3); 'unposted_copy' where an 835 with no trace, or one of a shared number, is a copy
    or an earlier version of another 835 of its payer (that one carries its money, so even a worked item leaves, N2; the
    item that carries it takes its status and notes).
    A takeback EMA posted twice, where the payer's PLB credit naming the claim gave one back on the same remittance (the
    practice's refund applied, or a takeback deferred and recovered later: _credit_given_back), is no money to post either:
    a posting to tidy in EMA with no cash in it, counted apart (credited_n, credited_cents).
    A payer's bonus paid as a claim of its own (bonus_claim_sql: every line procedure code BONUS, paid as charged) is
    never money to post: a payment of such claims alone is a bonus check, counted apart (bonus_n, bonus_cents) and never
    offset against the payer's other payments (what EMA holds under its number, when more than the bonus, is another
    payment's money filed there: the payer's over-posting, offset as any other); a payment that also pays real claims is judged on those claims alone (what
    they paid, the bonus left out, against what EMA holds under it), its bonus counted apart beside them. Unless EMA holds
    the bonus too: a claim holds the bonus beyond what it paid (or the lines the payment paid on it do), or, where EMA
    holds more under the check than the claims paid, the claims together hold the bonus beyond what they paid and at most
    what the check's own claims lack besides (bonus_on_claims, on K8's reading; never money on another claim, nor more
    than that on its claims: another payment's money); then the payment is judged whole, and its evidence names where EMA
    holds the bonus ('bonus_held_cents', 'bonus_on'). A payment whose claims EMA holds once its bonus is left out leaves
    on purpose.
    Differences of one payer that offset within 60 days (EMA posted one payment's money under another of its checks, or
    left out both a takeback and the payment that replaced it) are reported, never itemized. An over-posting first meets
    what the claims explained of a payment it touches (_offset_touches: the same story told from both sides), and only
    the rest is offered to the other payments it touches: a bill they share, or EMA's excess under its checks sitting on
    the other payment's claims or patient. A stranger's shortfall (another patient, nothing of it under the over-posted
    check) is never offset: it stays listed for what EMA lacks. A difference counts only
    above max($1, 0.5%). An 835 EMA may have posted under a check number a spreadsheet damaged (scientific notation) is
    not listed: it is counted apart (H7 holds a file with many of them). Needs Production at most 14 days old: an absence
    proves nothing otherwise. A check EMA holds under its number short by more than $1 but within that tolerance (a large
    check: NP12) is read claim by claim all the same, and listed as posted short only for what its claims lack, when that is
    more than $1; nothing of it is counted apart otherwise. With `save`, the summary (counts and dollars) and the CSV's rows
    (no patient data) go to meta ema:unposted, which the dashboard's copy reads."""
    _prepare(conn)
    fr = freshness(conn, today)
    t = fr["today"]
    summary: dict = {"as_of": fr["production_as_of"], "fresh": fr["production_fresh"], "n": 0, "cents": 0, "short_n": 0,
                     "short_cents": 0, "offset_n": 0, "offset_cents": 0, "over_n": 0, "over_cents": 0, "damaged_n": 0,
                     "damaged_cents": 0, "elsewhere_n": 0, "elsewhere_cents": 0, "informational_n": 0, "informational_cents": 0,
                     "unfunded_n": 0, "unfunded_cents": 0, "accounted_n": 0, "accounted_cents": 0, "twice_n": 0,
                     "twice_cents": 0, "copy_n": 0, "copy_cents": 0, "overpaid_n": 0, "overpaid_cents": 0, "offset_self_n": 0,
                     "offset_self_cents": 0, "bonus_n": 0, "bonus_cents": 0, "credited_n": 0, "credited_cents": 0,
                     "no_trace_n": 0, "no_trace_cents": 0, "no_trace_copy_n": 0, "no_trace_copy_cents": 0,
                     "trace_copy_n": 0, "trace_copy_cents": 0,
                     "outside_box_n": 0, "outside_box_cents": 0,
                     "by_group": {}, "by_month": {}, "rows": []}
    if not _full_store(conn) or not fr["production_fresh"] or not _table(conn, "transactions"):
        if save and _full_store(conn):
            _set_meta(conn, UNPOSTED_KEY, summary)
            conn.commit()
        return []
    boxes = fr["boxes"]
    since = _unposted_since(conn, t)
    _unmatched_traces(conn)
    bonus = _bonus_payments(conn)
    bonus_tks: list[str] = []           # the bonus checks this run judged: an item an earlier release listed leaves on purpose
    paired_cents = {tk: cents or 0 for tk, cents in conn.execute(
        "SELECT pair_trace, SUM(ins_paid) FROM ema_checks WHERE pair_trace IS NOT NULL GROUP BY pair_trace")}
    paired = set(paired_cents)
    damaged = [(chk, grp, posted, cents or 0) for chk, grp, posted, cents in conn.execute(
        """SELECT check_no, payer_group, first_posted, ins_paid FROM ema_checks WHERE COALESCE(damaged, 0) = 1
           AND COALESCE(ins_paid, 0) > 0 AND first_posted IS NOT NULL""")]
    conn.execute("DROP TABLE IF EXISTS temp.ec_tt")
    conn.execute("""CREATE TEMP TABLE ec_tt AS SELECT trace_key AS tk, SUM(ins_paid) AS ema, SUM(COALESCE(rows, 0)) AS n_rows,
                           SUM(COALESCE(zero_rows, 0)) AS n_zero FROM ema_checks
                    WHERE trace_key IS NOT NULL GROUP BY trace_key""")
    conn.execute("CREATE INDEX temp.ix_ec_tt ON ec_tt(tk)")
    # a remittance that moved no money (BPR04 'NON', or a $0 deposit) unless a recovery the payer took (PLB WO, 72, ...) used
    # the money up: an informational copy (a plan's administrator reporting what the plan pays), never money to post ('no_money')
    offset_sql = (f"""EXISTS (SELECT 1 FROM plb p WHERE p.transaction_key = t.transaction_key
                              AND upper(COALESCE(p.reason_code, '')) IN ({','.join("'" + c + "'" for c in sorted(OFFSET_PLB))}))"""
                  if _table(conn, "plb") else "0")
    rows = conn.execute(f"""SELECT t.transaction_key, t.payment_date, rw_payer_group(t.payer_name), rw_payer_kind(t.payer_name),
                                  t.payer_name, COALESCE(t.claim_paid_total_cents, 0), t.payment_amount_cents, t.trace_number, x.ema,
                                  x.n_rows > 0 AND x.n_rows = x.n_zero, t.transaction_key IN (SELECT tk FROM temp.ec_ut),
                                  (upper(COALESCE(t.payment_method, '')) = 'NON' OR COALESCE(t.payment_amount_cents, 0) = 0)
                                      AND NOT {offset_sql}, rw_ckey(t.trace_number)
                           FROM transactions t LEFT JOIN temp.ec_tt x ON x.tk = t.transaction_key
                           WHERE COALESCE(t.superseded, 0) = 0 AND t.payment_date >= ?
                           ORDER BY t.payment_date, t.transaction_key""", (since,)).fetchall()
    # an 835 with no trace number (NP10: TRN02 is required, so a malformed file, but its money is real): no EMA check can be
    # its, so it is judged by its claims alone (K8), and listed only for what claims EMA has a claim for lack. What another
    # 835 of the payer carries too (a copy, or another version: the store hides one only by its trace) is counted apart,
    # never judged twice. A trace of punctuation alone ("---") names nothing either (the review of this branch, L4)
    blank = {r[0] for r in rows if not _tail(r[7])}
    # a check number several standing 835s carry (NP2): EMA's checks of the number are each payment's only as far as they
    # are of its payer, and one payer's 835s under one number are one check, judged claim by claim. Two of them can be two
    # versions of one remittance: a claim on both counts once (G3)
    own, splits = _shared_numbers(conn, rows, _earlier_under(conn, rows, since))
    shared = {m: key for key, sp in splits.items() for m in sp["members"] if m not in blank}
    copies, copied, repeated = _no_trace_copies(conn, rows, blank, shared) if blank or shared else ({}, {}, {})
    skip, alone = _sent_again(conn, own, splits, copies, repeated)
    others = {r[0]: (str(r[1] or "")[:10], None if r[0] in blank else _tail(r[7])) for r in rows} if copied else {}
    copies_of: dict[str, list] = defaultdict(list)      # an 835 -> its copies: what a person did on theirs comes to its item
    for tk, k in sorted(copies.items()):
        copies_of[k].append(("REMIT_NOT_POSTED", tk))
    # one set for all of a check's 835s: a payer can put one number (a placeholder, say) on hundreds of them
    mates = {tk: ms for sp in splits.values() for ms in (frozenset(sp["members"] if len(sp["members"]) > 1 else ()),) for tk in sp["members"]}
    leave = {tk: part["keys"] for tk, part in copied.items()}
    pre = _claims_unposted(conn, [{"tk": r[0], "paid_on": r[1]} for r in rows if r[0] in mates], taken, leave=leave, skip=skip,
                           own_checks={tk: o["checks"] for tk, o in own.items()}, mates=mates) if splits else {}
    nets: dict[str, dict] = {}          # an 835 of such a check -> bill -> what another one of it took back there, to post beside
    for sp in splits.values():
        _whole_check(sp, pre, nets)
    shared_done: list[str] = []         # the payments of a shared number EMA holds in full: an item listed before leaves on purpose
    diffs = []
    for tk, paid_on, grp, kind, payer, paid, deposit, trace, ema, zero_only, unmatched, no_money, _ckey in rows:
        # never one whose claims come to $0 or less themselves: what it took back paid the others, and each of them is a posting
        # (the last review of release 2: the payment made again beside its takeback was read as money that never came)
        informational = bool(no_money) and paid > 0
        if tk in copies or tk in copied:
            what = "no_trace_copy" if tk in blank else "trace_copy"
            summary[what + "_n"] += 1
            summary[what + "_cents"] += max(0, paid if tk in copies else copied[tk]["cents"])
        if tk in copies:
            continue
        # what another version of this very remittance carries too, under its number (G3): never this one's money to post
        again = int(copied[tk]["cents"]) if tk in copied and tk not in blank else 0
        paid -= again
        if tk in blank:
            if paid <= 0:
                continue                # no money to post: a takeback with no number
            unmatched, ema, zero_only = True, None, False
        sh = own.get(tk)
        split = splits.get(sh["split"]) if sh and sh.get("split") else None
        if sh is not None and tk not in blank:
            zero_only = sh["zero_only"]
            if split is None:
                # the only payment of its payer under a number another payer's 835 carries too: the checks of its own payer
                # under the number (or of a payer no other 835 there has) are its, and with none it is never posted there
                # (or all EMA holds there is another payment's: N1, L5)
                unmatched = not sh["checks"] or sh["none"]
                ema = None if unmatched else sh["posted"]
            else:
                lacks, rounding = split["lacks"], max(DIFF_MIN, DIFF_SHARE * abs(split["paid"]))
                if lacks <= UNPOSTED_MIN_CENTS:
                    # EMA holds the payer's whole check under its number (short by more, a large check is rounding only when
                    # its claims say so: NP12, below), but for the takebacks it has not posted: each is
                    # its own 835's over-posting, less what nets a payment of this check EMA has not posted either ('back':
                    # left in, it was set off against a later check's payment of the claim, which was on no list; the last
                    # review of release 2). What EMA holds beyond the whole check is one over-posting more, on the 835 whose
                    # claims hold it
                    over = split["back"][tk] + (-lacks if -lacks > rounding and tk == split["spot"] else 0)
                    if over <= DIFF_MIN:
                        shared_done.append(tk)
                        continue
                    ema, unmatched = paid + over, False
                else:
                    # what EMA holds of this payment's own claims under the number, signed (K8 on the check's postings): a
                    # takeback EMA posted counts below $0, as it does in what the payment paid. The rest of the check's money
                    # sits on the payer's other remittances' claims
                    ema, unmatched = split["held"][tk], not split["any"][tk]
                    if informational:
                        split["told"] = split.get("told", 0) + max(0, paid - ema)       # by_split, below
                    if not unmatched and abs(paid - ema) <= max(DIFF_MIN, DIFF_SHARE * abs(paid)) and paid - ema <= UNPOSTED_MIN_CENTS:
                        shared_done.append(tk)
                        continue
        if unmatched and tk in paired:
            continue                    # C1 paired it with an EMA check under another number
        if not unmatched and ema is None:
            continue                    # matched by a key no EMA check carries as its trace (another payment of that trace)
        posted = 0 if unmatched else (ema or 0) + paired_cents.get(tk, 0)       # the rest under a misnumbered check
        b = bonus.get(tk) or {}
        if again and copied[tk]["bonus"] and b and not b["all"]:
            b = dict(b, cents=int(b["cents"]) - copied[tk]["bonus"])        # the bonus both versions carry left with `again`
        beside = maybe = 0
        if b and not b["all"] and b["cents"] and abs(paid - posted) > max(DIFF_MIN, DIFF_SHARE * abs(paid)):
            # a payment that pays real claims and the payer's bonus beside them (bonus_claim_sql): EMA does not post a bonus
            # to a claim, so what EMA must hold under it is its claims' money alone (the review of 11 Dec 2026: a bonus made
            # a check whose claims EMA posted in full read short, and a bonus taken back on a remittance hid that much of a
            # claim EMA never posted). Unless EMA holds the bonus too (the review's second pass: a bonus EMA posted on a
            # claim, left out, cancelled what another claim of the check lacked): its claims hold the bonus beyond what they
            # paid ('maybe': K8's claims say, below, bonus_on_claims). Never where EMA's money under the check merely comes
            # to more than its claims paid: that money may sit on another payment's claim (the review's third pass). Then
            # the check is judged whole, the bonus in its sum. Else the bonus is counted apart
            cents = int(b["cents"])
            if cents > 0 and posted:
                maybe = cents
            else:
                beside = cents
                paid -= beside
                if beside > 0:
                    summary["bonus_n"] += 1
                    summary["bonus_cents"] += beside
        if unmatched and damaged and _damaged_could_hold(damaged, trace, grp, paid_on, paid):
            summary["damaged_n"] += 1
            summary["damaged_cents"] += paid
            continue                    # EMA may have posted it under a number a spreadsheet changed: never itemized
        diff = paid - posted
        # a large check EMA posted short by no more than max($1, 0.5%) of it (NP12: $40 of a $10,000 check, all of it one
        # claim's) is rounding only when its claims say so: one EMA holds under it, short by more than $1, is read claim by
        # claim (K8) and listed only for what claims lack ('inside'); pennies spread over its claims stay no item (K8's $1
        # floor for a claim)
        inside = (not unmatched and not informational and diff > UNPOSTED_MIN_CENTS and not (bonus.get(tk) or {}).get("all")
                  and abs(diff) <= max(DIFF_MIN, DIFF_SHARE * abs(paid)))
        if abs(diff) <= max(DIFF_MIN, DIFF_SHARE * abs(paid)) and not inside:
            if beside:
                # the bonus left out was all the difference: EMA holds the claims' money under the check. An item an earlier
                # release listed for it leaves on purpose (the review of 11 Dec 2026: with no route, the self-check kept it
                # on Work now as vanished)
                bonus_tks.append(tk)
            elif sh is not None:
                # EMA's check of a number another payer's 835 carries too can be that other 835's (its trace_key): the
                # self-check's own "EMA posted it" cannot see this one posted, so it leaves on purpose (N3)
                shared_done.append(tk)
            continue
        if (bonus.get(tk) or {}).get("all"):
            # a bonus check: every claim it pays is the payer's bonus paid as a claim of its own (bonus_claim_sql), money
            # outside any claim that EMA does not post to one. Never an item, its bonus never offset against the payer's
            # other payments: counted apart
            bonus_tks.append(tk)
            if diff > 0:
                summary["bonus_n"] += 1
                summary["bonus_cents"] += diff
            if diff > 0 or paid <= 0:
                continue
            # EMA holds more under its number than the bonus it paid (the release review of 14 Dec 2026). The check pays no
            # claim of its own and EMA does not post a bonus to one, so all EMA holds there is another payment's money filed
            # under this number, as on a check that also pays claims: the payer's over-posting, offset against the payments
            # it touches as any other, and counted (over_n, over_cents). The bonus is counted apart in full
            summary["bonus_n"] += 1
            summary["bonus_cents"] += paid
            beside, paid, diff = paid, 0, -posted
        diffs.append({"tk": tk, "paid_on": paid_on, "grp": grp, "kind": kind, "payer": payer, "paid": paid, "deposit": deposit,
                      "trace": trace, "posted": posted, "diff": diff, "unmatched": bool(unmatched), "left": diff, "bonus": beside,
                      "again": again, "bonus_held": 0, "bonus_maybe": maybe, "zero_only": bool(zero_only) and not unmatched,
                      "informational": informational and diff > 0, "to_zero": bool(no_money) and not informational,
                      "split": sh.get("split") if sh else None,
                      "own": sh["checks"] if sh else None, "before": sh["before"] if sh else None, "blank": tk in blank,
                      "inside": inside})
    dates = _claim_dates_of(conn, [d["tk"] for d in diffs])
    for d in diffs:
        info = dates.get(d["tk"]) or {"svcs": [], "pcns": []}
        part = copied.get(d["tk"])
        if part and d["diff"] > 0:
            # N2: an 835 with no trace some of whose claims another 835 of the payer carries is judged on its other claims,
            # and one of two versions under one number too (G3: what it repeats left `paid` above)
            d["copied"] = part
            if d["blank"]:
                d["left"] = max(0, d["left"] - part["cents"])
            cl = [c for c in info.get("claims") or [] if str(c[0] or "") not in part["ids"]]
            info = {"svcs": [x for c in cl for x in c[1]], "pcns": [c[0] for c in cl if c[0]], "claims": cl}
        d["covered"] = _remit_covered(boxes, d["paid_on"], info["svcs"])
        d["svcs"], d["pcns"] = info["svcs"], sorted(set(info["pcns"]))
        if not d["covered"]:
            # NP6: a payment some of whose claims are for services before Production's box (the report cannot show EMA's
            # postings of those) is judged on the claims it covers: the others' money is counted apart, never listed, and
            # never read as short (EMA may hold it out of the report's sight)
            cl = info.get("claims") or []
            inn = [c for c in cl if c[1] and _remit_covered(boxes, d["paid_on"], c[1]) == "service"]
            out_ = [c for c in cl if c not in inn]
            if inn and out_ and d["diff"] > 0:
                d["covered"] = "service"
                d["svcs"] = [x for c in inn for x in c[1]]
                d["pcns"] = sorted({c[0] for c in inn if c[0]})
                d["outside_bills"] = {_bill(c[0]) for c in out_}        # what the report cannot show of them: K8 says, below
    diffs = [d for d in diffs if d["covered"]]
    judged_tks = [d["tk"] for d in diffs]       # the payments this run judges: one it no longer lists left on purpose
    # an informational remittance whose every paid claim another, funded 835 also paid (the plan's own payment beside its
    # administrator's copy), or whose amounts EMA holds under any check: the money is accounted for, nothing to post or chase
    info = [d for d in diffs if d["informational"]]
    if info:
        done = _funded_twins(conn, info)
        done |= _posted_elsewhere(conn, [d for d in info if d["tk"] not in done], any_check=True)
        for d in info:
            if d["tk"] in done:
                summary["informational_n"] += 1
                summary["informational_cents"] += d["diff"]
        diffs = [d for d in diffs if d["tk"] not in done]
    # a payment EMA posted under another check number: every claim of the trace has EMA insurance payments of its amount
    # (within $1, or less the fee the payment's vendor took from the deposit) on its own EMA claims, 7 days before to 120
    # days after the 835's date. Not "never posted": counted apart
    fees = _trace_fees(conn, [d["tk"] for d in diffs if d["diff"] > 0])
    # a payment whose own number EMA carries only as $0 rows posted none of its money there: the $0 row says nothing of the
    # money (the judge read of 11 Dec 2026: EMA posted a second payer's paper check under the number it uses for that
    # payer's checks, and a $0 row under the 835's), so it is tested like a payment no EMA check carries, counting only the
    # postings of the payer EMA names on that $0 row, never another payer's
    zero_payers = _zero_row_payers(conn, [d["tk"] for d in diffs if d.get("zero_only")])
    elsewhere = _posted_elsewhere(conn, [d for d in diffs if d["unmatched"] or d["tk"] in zero_payers], fees=fees,
                                  payers=zero_payers)
    for d in diffs:
        if d["tk"] in elsewhere:
            summary["elsewhere_n"] += 1
            summary["elsewhere_cents"] += d["diff"]
    diffs = [d for d in diffs if d["tk"] not in elsewhere]
    # K8: what is still different is judged claim by claim. The part the payment's claims explain (taken back since, the
    # payer's newer word, recouped from another claim under the check, posted under another number, paid twice, the fee)
    # is no money to post: the item is what is left, and the rest is counted apart
    # (and each payment with a payer's bonus beside its claims, over-posted too: where EMA holds the bonus is read from its
    # claims, bonus_on_claims)
    # A remittance whose claims come to $0 is judged on its own: a claim's older payment is then read against what EMA posted
    # of the takeback there, as it is beside any other remittance EMA posted (the last review of release 2)
    judged: dict[str, dict] = {}
    for to_zero in (False, True):
        some = [d for d in diffs if d["to_zero"] is to_zero and (d["diff"] > 0 or d.get("bonus_maybe"))]
        if some or not to_zero:
            judged.update(_claims_unposted(conn, some, taken, fees, own_checks={d["tk"]: d["own"] for d in diffs if d.get("own") is not None},
                                           leave=leave, skip=skip, mates=mates, nets=nets))
    # a payer's bonus EMA may hold on a claim ('maybe'): a claim, or the claims together, holding the bonus beyond what the
    # payment left on them under its check, or on the lines it paid there (bonus_on_claims; when EMA holds more under the
    # check than its claims paid, the claims together holding the bonus and at most what the check's own claims lack
    # besides, K8's 'missing') holds it, and the check stays judged whole. Else the bonus is left out, as EMA does not
    # post one, and counted apart; a check that then holds its claims' money leaves on purpose, and one over-posted is an
    # over-posting of the payer (the same payer's offset)
    for d in diffs:
        cents = int(d.get("bonus_maybe") or 0)
        if not cents:
            continue
        extra = d["posted"] - (d["paid"] - cents)          # what EMA holds under the check beyond what its claims paid
        j = judged.get(d["tk"]) or {}
        if bonus_on_claims([o.get("cents") for o in j.get("over_claims") or ()], cents,
                           extra if extra > max(DIFF_MIN, DIFF_SHARE * abs(d["paid"] - cents)) else 0, int(j.get("missing") or 0),
                           j.get("own_overs") or ()):
            d["bonus_held"] = cents
            continue
        d["bonus"] = cents
        d["paid"] -= cents
        d["diff"] -= cents
        d["left"] = d["diff"]
        summary["bonus_n"] += 1
        summary["bonus_cents"] += cents
        if abs(d["diff"]) <= max(DIFF_MIN, DIFF_SHARE * abs(d["paid"])):
            d["posted_all"] = True
            bonus_tks.append(d["tk"])
    diffs = [d for d in diffs if not d.get("posted_all")]
    for d in diffs:
        j = judged.get(d["tk"])
        if j is None or d["diff"] <= 0:
            continue
        d["judged"] = j
        missing = j["missing"] - _held_unseen(d, j)
        if d.get("outside_bills"):
            # NP6: only the claims Production covers are judged. What the others lack is what the report cannot show: counted
            # apart, never listed. Never all they paid (the review of this branch, L2): what EMA shows posted of a claim only
            # partly in the box is in the check's total already, and taking it off again hid what another claim lacks
            unseen = [int(m.get("cents") or 0) for m in j.get("missing_claims") or () if _bill(m.get("claim")) in d["outside_bills"]]
            d["outside_claims"], d["outside_cents"] = len(unseen), sum(unseen)
            missing -= d["outside_cents"]
            d["left"] = max(0, d["left"] - d["outside_cents"])
            if d["outside_cents"] > 0:
                summary["outside_box_n"] += 1
                summary["outside_box_cents"] += d["outside_cents"]
        if missing < d["left"]:
            d["accounted"] = d["left"] - missing
            d["left"] = missing
            if d.get("inside"):
                continue                # inside the rounding: only what its claims lack is read, nothing counted apart
            summary["accounted_n"] += 1
            summary["accounted_cents"] += d["accounted"]
            if j["twice"] > 0:
                summary["twice_n"] += 1
                summary["twice_cents"] += j["twice"]
            if j["copy"] > 0:
                summary["copy_n"] += 1          # one payment on two remittances: EMA holds the other one
                summary["copy_cents"] += j["copy"]
            if j.get("offset_self", 0) > 0:
                summary["offset_self_n"] += 1   # added to its own lines and taken back on the same remittance (P4)
                summary["offset_self_cents"] += j["offset_self"]
            if j.get("credited", 0) > 0:
                summary["credited_n"] += 1      # a takeback EMA posted twice that the payer's credit gave back (no cash)
                summary["credited_cents"] += min(j["credited"], d["accounted"])
    # an 835 with no trace number is listed only for what claims EMA has a claim for lack: with no number to look for and no
    # EMA claim on file, nothing shows EMA lacks the money (it may sit on a claim RemitWatch cannot link), and an
    # informational one (no money moved) has no number to ask the payer about. That part is counted apart, never listed
    for d in diffs:
        if not d.get("blank") or d["diff"] <= 0:
            continue
        j = d.get("judged")
        cut = d["left"] if d["informational"] or j is None else min(d["left"], sum(
            int(m.get("cents") or 0) for m in j.get("missing_claims") or () if m.get("how") == "no_ema_claim"
            and _bill(m.get("claim")) not in (d.get("outside_bills") or ())))       # those are off already (NP6)
        if cut > 0:
            d["left"] -= cut
            d["no_trace"] = cut
            summary["no_trace_n"] += 1
            summary["no_trace_cents"] += cut
    # a split check lacks at most what EMA holds under its number short of the whole check: what one remittance's claims
    # lack beyond it sits on another remittance's claims of the check (a posting to move, never money to post). What EMA's
    # own claims show missing comes first, on every remittance of the check: a bill with no EMA claim to read (its link in
    # conflict, say) shows nothing, and EMA may hold all of it under the number. Taken largest first, such a bill had the
    # item, and the biller was sent to it while the claim EMA shows short was a gap of the weekly self-audit, which reads
    # the linked payments first too (selfcheck._whole_checks; found by release 2's merge). What a remittance that moved no
    # money reported ('told') EMA never has to hold: it leaves no room for the funded remittances' money to be called
    # missing (the audit's NP8 (3)), and its own item, which asks the payer for the money, comes after theirs
    by_split: dict[tuple, list] = defaultdict(list)
    for d in diffs:
        if d.get("split") and d["diff"] > 0:
            by_split[d["split"]].append(d)
    for key, ds in by_split.items():
        lacks = max(0, splits[key]["lacks"])
        room = max(0, lacks - int(splits[key].get("told") or 0))
        shown = {d["tk"]: min(d["left"], sum(int(m.get("cents") or 0) for m in (d.get("judged") or {}).get("missing_claims") or ()
                                             if m.get("how") != "no_ema_claim"
                                             and _bill(m.get("claim")) not in (d.get("outside_bills") or ()))) for d in ds}
        took = dict.fromkeys(shown, 0)
        blind = {d["tk"]: d["left"] - shown[d["tk"]] for d in ds if not d["informational"]}
        loose = max(0, splits[key]["posted"] - sum(splits[key]["held"].values()))       # as _held_unseen, for the whole check
        for part in (shown, blind):
            if part is blind:
                room = min(room, max(0, sum(blind.values()) - loose))
            for d in sorted((d for d in ds if not d["informational"]), key=lambda d: (-part[d["tk"]], d["paid_on"], d["tk"])):
                take = min(part[d["tk"]], room)
                took[d["tk"]] += take
                room -= take
        lacks -= sum(took.values())
        for d in sorted((d for d in ds if d["informational"]), key=lambda d: (-d["left"], d["paid_on"], d["tk"])):
            took[d["tk"]] = min(d["left"], lacks)
            lacks -= took[d["tk"]]
        for d in ds:
            d["moved"] = d["left"] - took[d["tk"]]
            d["left"] = took[d["tk"]]
    # differences of one payer that offset within 60 days are one payment posted under another number
    who = lambda d: d["payer"] if d["grp"] in MANY_PAYER_GROUPS else d["grp"]      # noqa: E731
    by_payer: dict[str, list] = defaultdict(list)
    for d in diffs:
        by_payer[who(d) or ""].append(d)
    # what EMA holds under a split check's number is read for the whole check, and what it holds beyond it is the over-posting
    # of one 835 of it (_whole_check's 'spot'); a takeback another one's EMA has not posted sits nowhere (G2)
    groups = {m: ([*sp["members"], *sp.get("copies", ())] if m == sp["spot"] and sp["lacks"] < 0 else ())
              for sp in splits.values() for m in sp["members"]} | alone
    touches = _offset_touches(conn, diffs, groups, {m: sp["members"] for sp in splits.values() for m in sp["members"]})
    for group in by_payer.values():
        overs = sorted((d for d in group if d["diff"] < 0), key=lambda d: (d["paid_on"], d["tk"]))
        shorts = [d for d in group if d["diff"] > 0]
        for s in shorts:
            s["explained"] = int(s.get("accounted") or 0)
        for o in overs:
            room = -o["diff"]
            mine = touches.get(o["tk"], set())
            # the checker of 2026-12-02: what the claims explained of a payment this one touches (it took back what that one
            # paid, or EMA posted its takeback or money under that one's check) is the other half of the same story. Both
            # halves are removed together: the over-posting is never offered to a third payment EMA did not post
            for s in sorted((s for s in shorts if s["tk"] in mine and s["explained"] > 0),
                            key=lambda s: (abs(_days(s["paid_on"], o["paid_on"]) or 0), s["paid_on"], s["tk"])):
                if room <= 0:
                    break
                take = min(room, s["explained"])
                s["explained"] -= take
                room -= take
            # only a payment whose story this one shares (_offset_touches): a stranger's shortfall is never what EMA
            # over-posted here (the judge read of 11 Dec 2026). Never another 835 of the same check: what EMA holds under
            # the number is shared out among them already (_whole_check), and a takeback on one, posted exactly or not at
            # all, is no money EMA holds for another's claims (the release review of 22 Dec 2026, G1)
            near = sorted((s for s in shorts if s["left"] > 0 and s["tk"] in mine
                           and not (o.get("split") and s.get("split") == o["split"])
                           and _within(s["paid_on"], o["paid_on"], OFFSET_DAYS)),
                          key=lambda s: (abs(_days(s["paid_on"], o["paid_on"]) or 0), s["paid_on"], s["tk"]))
            for s in near:
                if room <= 0:
                    break
                # never the reversal of another payment that K8 set aside for this one (_unfiled_reversals' 'unfiled_tks'):
                # EMA never posting it reads as an over-posting of its remittance, and that is the other payment's story
                # (the review of 11 Dec 2026). Only what EMA did not post of the reversal there: what else EMA holds under
                # that remittance's number (this payment's money filed under it, say) is still this payment's (the review's
                # second pass), and once EMA posted the reversal there, all of it is (the review of 12 Dec 2026)
                cut = int(((s.get("judged") or {}).get("unfiled_tks") or {}).get(o["tk"]) or 0)
                take = min(room - cut, s["left"])
                if take <= 0:
                    continue
                s["left"] -= take
                s["offset_took"] = int(s.get("offset_took") or 0) + take     # money read as posted under another check
                room -= take
            o["left"] = -room
    out: list[dict] = []
    kept_for = _kept_back(conn, [d["tk"] for d in diffs if d["diff"] > 0 and d["left"] > UNPOSTED_MIN_CENTS
                                 and (d["deposit"] or 0) < d["paid"] - DIFF_MIN])
    for d in diffs:
        if d["diff"] < 0:
            summary["over_n"] += 1
            summary["over_cents"] += -d["diff"]
            continue
        if d.get("inside") and d.get("judged") is None:
            continue                    # inside the rounding, and no claim on file to read: rounding, as before
        accounted = int(d.get("accounted") or 0)        # what the payment's claims explain (K8), counted apart
        moved = int(d.get("moved") or 0)                # a split check's money on another remittance's claims of it
        unlinked = int(d.get("no_trace") or 0)        # an 835 with no trace: what no EMA claim on file shows missing
        unlinked += int(d.get("outside_cents") or 0) if d["diff"] > 0 else 0   # NP6: claims Production cannot check
        unlinked += int((d.get("copied") or {}).get("cents") or 0) if d["blank"] else 0     # N2: claims another 835 carries
        unlinked = min(unlinked, max(0, d["diff"] - accounted - moved))
        if d["left"] < d["diff"] - accounted - moved - unlinked:
            summary["offset_n"] += 1
            summary["offset_cents"] += d["diff"] - accounted - moved - unlinked - d["left"]
        left = d["left"]
        of_n = ""
        if d.get("split"):
            n = len(splits[d["split"]]["members"])
            of_n = (f", a number this payer used on {n} remittances" if splits[d["split"]]["apart"] else
                    f", one of {n} remittances under this number")
        svc0 = min(d["svcs"]) if d["svcs"] else None
        claim = {"transaction_key": d["tk"], "payment_date": d["paid_on"], "payer_name": d["payer"], "payer_group": d["grp"],
                 "payer_kind": d["kind"], "patient_control_number": d["pcns"][0] if len(d["pcns"]) == 1 else None,
                 "service_date": svc0, "year": (svc0 or d["paid_on"] or "")[:4] or None, "procedure_code": None, "charge_cents": None}
        gave = d["paid"] + d["again"]       # what the remittance paid, as it shows it
        ev = {"trace_tail": _tail(d["trace"]), "claims": len(d["pcns"]), "claim_paid_cents": gave, "deposit_cents": d["deposit"],
              "ema_posted_cents": d["posted"], "payment_date": d["paid_on"], "production_as_of": fr["production_as_of"],
              "covered_by": d["covered"], "offset_cents": d["diff"] - accounted - moved - unlinked - left}
        if d["tk"] in kept_for:
            # what the payer kept back of the payment for other claims: the deposit is that much less, and the step says so
            ev["kept_back"] = kept_for[d["tk"]]
        if fees.get(d["tk"]):
            ev["fee_kept_cents"] = fees[d["tk"]]
        if d.get("outside_cents"):
            # NP6: what it paid on claims for services before Production's box, which the item leaves out: the step says so
            ev["outside_box"] = {"claims": d["outside_claims"], "cents": d["outside_cents"]}
        if d.get("blank"):
            # no number to post it under or look for: the drawer says to find the deposit by its date and amount
            ev["no_trace"] = True
            if d.get("no_trace"):
                ev["no_trace_unlinked_cents"] = d["no_trace"]
        if d.get("copied"):
            # N2, G3: what it paid on claims another 835 of the payer carries, which the item leaves out: the step says so
            on = d["copied"]["on"]
            ev["copied"] = {"claims": d["copied"]["n"], "cents": d["copied"]["cents"], "remittances": len(on),
                            "date": others[on[0]][0], "trace_tail": others[on[0]][1]}
        if d.get("split"):
            sp = splits[d["split"]]
            # one check of the payer on several remittances: the drawer says so, with what the check paid and EMA holds
            ev["shared_check"] = {"remittances": len(sp["members"]), "paid_cents": sp["paid"], "ema_posted_cents": sp["posted"]}
            if sp["apart"]:
                # a number the payer used for payments weeks or months apart (a placeholder, say): not one check (L4)
                ev["shared_check"]["first"], ev["shared_check"]["last"] = sp["apart"]
            if moved:
                ev["shared_check"]["on_other_claims_cents"] = moved
            back = sum(max(0, c + min(0, int((bonus.get(m) or {}).get("cents") or 0))) for m, c in sp["back"].items() if m != d["tk"])
            if back > DIFF_MIN:
                # what the check's other 835s took back of other claims and EMA has not posted (never a payer's bonus, which
                # EMA does not post): the step says to post it too
                ev["shared_check"]["takeback_unposted_cents"] = back
        if d.get("before"):
            # the payer used the number on an earlier payment too (L5): EMA's posting of that one is not this one's
            ev["number_before"] = d["before"]
        j = d.get("judged")
        named = [m for m in (j or {}).get("missing_claims") or () if not (d.get("blank") and m.get("how") == "no_ema_claim")
                 and _bill(m.get("claim")) not in (d.get("outside_bills") or ())]
        if named:
            # the claims EMA lacks this payment's money on, each with how (the judge read of 11 Dec 2026: an item that named
            # no claim on a check of many claims, and back-outs read as money never posted): the drawer's step names them.
            # An 835 with no trace names only the claims EMA has a claim for (the rest is counted apart, above)
            ev["missing_claims"] = named[:MISSING_NAMED]
            ev["missing_claims_n"] = len(named)
            if j.get("over_claims"):
                # the claims EMA holds more of under this check than the payment left on them: where the named claims' money
                # may sit, for the step (a posting to move, then what is left to post)
                ev["over_claims"] = j["over_claims"][:MISSING_NAMED]
        if j and j.get("unfiled"):
            # the payer's reversals of a payment no 835 on file carries, set aside with EMA's postings of that payment and
            # of its reversal (_unfiled_reversals): the drawer says what they were and that they are not this payment's money
            ev["unfiled_reversals"] = j["unfiled"]
        if j and j.get("lent"):
            # the takebacks EMA has not posted of an earlier payment of this one's claims (K2): the step says to post them
            # too, or EMA shows the claim paid twice
            ev["earlier_takebacks"] = j["lent"][:MISSING_NAMED]
        if accounted and j:
            # what the claims explained, for the drawer: the person sees why the item is less than the trace's difference
            ev["claims_explained_cents"] = accounted
            ev["claims_missing"] = j["claims_missing"]
            for k in ("taken_back", "elsewhere", "twice", "fee", "copy", "offset_self", "credited", "check_takeback", "given_back", "uncovered"):
                if j.get(k):
                    ev[k + "_cents"] = j[k]
        if d.get("bonus"):
            ev["bonus_cents"] = d["bonus"]      # the payer's bonus beside the claims, never part of what EMA must hold
        if d.get("bonus_held"):
            # the payer's bonus EMA holds under the check, so part of what it must hold there; the claims holding it (K8's
            # over-posted claims, the one over by the bonus first) are named apart, never a posting to move to a claim
            ev["bonus_held_cents"] = d["bonus_held"]
            rest, on = _bonus_places((j or {}).get("over_claims") or (), d["bonus_held"])
            if on:
                ev["bonus_on"] = on[:MISSING_NAMED]
            if ev.get("over_claims"):
                ev["over_claims"] = rest[:MISSING_NAMED]
                if not rest:
                    del ev["over_claims"]
        payer = d["payer"] or d["grp"]
        over = int((j or {}).get("overpaid") or 0) if j else 0
        if over > UNPOSTED_MIN_CENTS and not d["informational"] and left <= UNPOSTED_MIN_CENTS:
            # C04: nothing is missing but money the claims show paid too much: an overpayment to wait on, never a posting
            out.append(_overpaid_proto(d, j, ev, claim, payer))
            summary["overpaid_n"] += 1
            summary["overpaid_cents"] += over
            continue
        if j and int(j.get("offset_self") or 0) > 0 and not d["informational"] and left <= UNPOSTED_MIN_CENTS:
            # P4: what the payment added to its own lines it took back on the same remittance, and EMA holds what the payer
            # kept: nothing to post. No item is made; one an earlier release listed for it is closed as done with that
            # proof (detect.run_ema_unposted makes it only when it is on record, open)
            out.append(_own_offset_proto(d, j, ev, claim, payer))
            continue
        if d["informational"]:
            # an informational remittance reported the claims paid and moved no money, and no funded 835 or EMA posting
            # shows the payment: the money never arrived. Never "post it": ask the payer for it (R14, PM case C54)
            if left <= UNPOSTED_MIN_CENTS:
                continue
            title = (f"{payer} reported {_usd(gave)} paid on {d['paid_on']} ({_trace_words(d['trace'])}) on an "
                     "informational remittance that moved no money: the payment never arrived")
            ev.update(informational=True, payment_method="NON" if not (d["deposit"] or 0) else "other")
            ev["steps"] = [f"Ask {payer} (or the plan behind it) whether the payment it reported was issued: date, amount, EFT trace or check number.",
                           "If it was issued, find the deposit and post it in EMA under that trace.",
                           "If it was not, ask them to issue it; the patient's share it reported can be billed meanwhile."]
            hint = (f"The remittance was informational only (no money moved) and no payment followed: ask {payer} for the payment it reported; "
                    "there is nothing to post yet")
            summary["unfunded_n"] += 1
            summary["unfunded_cents"] += left
        elif d["unmatched"]:
            if left <= UNPOSTED_MIN_CENTS:
                continue
            title = f"Paid {_usd(gave)} by {payer} on {d['paid_on']} ({_trace_words(d['trace'])}{of_n}): not posted in EMA"
            if accounted or moved or unlinked or d["again"]:
                # part of it is accounted for claim by claim (K8): say how much is still to post
                title = (f"Paid {_usd(gave)} by {payer} on {d['paid_on']} ({_trace_words(d['trace'])}{of_n}): {_usd(left)} of "
                         "it not posted in EMA")
            ev["steps"] = ["Find the deposit in the bank statement or the payer's portal.",
                           "If EMA posted it under another number, fix the number in EMA.",
                           "If it never arrived, ask the payer to reissue it."]
            hint = _missing_hint(ev) or "Post the payment: find the deposit, then post it under this trace in EMA"
            summary["n"] += 1
            summary["cents"] += left
            g = summary["by_group"].setdefault(d["grp"] or "Unknown", {"n": 0, "cents": 0})
            g["n"] += 1
            g["cents"] += left
            m = summary["by_month"].setdefault(d["paid_on"][:7], {"n": 0, "cents": 0})
            m["n"] += 1
            m["cents"] += left
        else:
            if left <= UNPOSTED_MIN_CENTS:
                continue
            title = (f"Paid {_usd(gave)} by {payer} on {d['paid_on']} ({_trace_words(d['trace'])}{of_n}): EMA posted "
                     f"{_usd(d['posted'])}, {_usd(left)} short")
            ev.update(short=True, short_cents=left)
            hint = _missing_hint(ev) or (
                "EMA posted less than the remittance paid: post the claims it names" if ev.get("missing_claims") else
                "EMA posted less than the remittance paid: find which claims are missing and post them")
            summary["short_n"] += 1
            summary["short_cents"] += left
        out.append(_proto("REMIT_NOT_POSTED", "fees", "high" if left >= UNPOSTED_HIGH else "medium", "review", title,
                          key_parts=(d["tk"],), claim=claim, expected=left, shortfall=left, evidence=ev, source="835",
                          hint=hint, heir_keys=copies_of.get(d["tk"], ())))
        summary["rows"].append([ev["trace_tail"], d["paid_on"], d["payer"], d["grp"], ev["claims"], f"{left / 100:.2f}",
                                "never_arrived" if ev.get("informational") else "short" if ev.get("short") else "not_posted"])
    _drop(conn, "ec_tt", "ec_ut", "ec_ck")
    if save:
        _set_meta(conn, UNPOSTED_KEY, summary)
        conn.commit()
    if gone is not None:
        # filled last, so a step that fails part way retires nothing: each payment judged and not listed is counted above.
        # One C4 still sees money missing on (under the floor for a check posted short, or set against another check of the
        # payer) is not explained: an item a person is working stays on the list (the review of this branch, N3)
        made = {p["key_parts"][0] for p in out}
        missing = {d["tk"] for d in diffs if d["tk"] not in made and d["diff"] > 0 and not (d.get("inside") and d.get("judged") is None)
                   and (int(d.get("offset_took") or 0) > 0 or d["left"] > UNPOSTED_MIN_CENTS)}
        # nor is an 835 with no trace none of whose claims has an EMA claim on file any more (a bill's link lost since the item
        # was listed): C4 can check nothing of it, which is not EMA holding the money
        missing |= {d["tk"] for d in diffs if d["tk"] not in made and int(d.get("no_trace") or 0) > 0 and d["no_trace"] >=
                    d["diff"] - int((d.get("copied") or {}).get("cents") or 0) - int(d.get("outside_cents") or 0)}
        gone.update((tk, "unposted_not_listed" if tk in missing else "unposted_explained")
                    for tk in judged_tks + shared_done if tk not in made)
        gone.update((tk, "unposted_bonus") for tk in bonus_tks)
        gone.update((tk, "unposted_copy") for tk in copies)
    return out


def _no_trace_copies(conn: sqlite3.Connection, rows: Sequence[tuple], blank: set[str],
                     shared: dict[str, str] | None = None) -> tuple[dict[str, str], dict[str, dict], dict[str, dict]]:
    """The money of an 835 with no trace number (NP10) that another standing 835 of the payer carries too (the review of
    this branch, N2). The store hides a copy or an earlier version of a remittance only by its trace, so one sent again with
    no trace, on its date or a few days on, or sent again with a claim added, left both standing: the money was listed
    twice, or read as the payer paying twice. A claim id is the same money when another 835 of the payer (_same_835_payer)
    dated within NO_TRACE_COPY_DAYS processed it the same (each processing's payment, line by line: code, date, amount), and
    the payer did not take the claim back between the two (then it paid it again). An 835 that moved no money never stands
    for one that did. A claim paid another amount, or on other lines, is no copy: nothing shows which one the payer meant,
    so both are counted, as the store counts two versions of a traced remittance that each hold something the other does
    not. `rows`: unposted_remits' (transaction key, date, group, kind, payer name, claims paid, ..., 'no_money', check
    key). The 835s are read in order, one with a trace first, then the one with the most claims, the most paid, the newest,
    the first key: each keeps what no 835 before it carries.
    `shared` ({835: its split's key}, _shared_numbers): one payer's 835s under one check number are read the same way, each
    against the others of that number alone (the release review of 22 Dec 2026, G3). The store hides an earlier version of
    a remittance with a trace only where another one of the same date holds all of it, so one sent again under another
    date, or with a claim added and another left out, left both standing, and a claim on both was listed on both. There a
    claim under another claim number of the payer (CLP07) is another payment, and so is one a third 835 of the payer
    answered with money between the two or on their day: one check can pay a claim, take it back and pay it again. So is a
    payment that the 835 before it took back itself (_undone_here), where this one does not carry that takeback.
    Returns ({copy: the 835 that carries most of its money}, for one left with no money of its own; {835: {'ids': the claim
    ids left out, 'keys': their claim keys, 'n' and 'cents': those that paid money, and how much, 'bonus': what of it is
    the payer's bonus, 'on': the 835s that carry them}}, for one that pays other claims too: it is judged on those; {an 835
    of `shared`, of either kind: {claim id left out: [(claim key, cents)]}})."""
    shared = shared or {}
    head = {r[0]: (_d(r[1]), str(r[1] or "")[:10], int(r[5] or 0), bool(r[11])) for r in rows}
    ids = {tk: str(pid).strip() for tk, pid in conn.execute(
        "SELECT transaction_key, payer_id FROM transactions WHERE COALESCE(payer_id, '') <> '' AND COALESCE(superseded, 0) = 0")}
    word = lambda n: re.sub(r"[^A-Z0-9]", "", str(n or "").upper())      # noqa: E731
    # the payer of each 835 as _same_835_payer reads it: the same id, or the same name (one with neither: a kind of its own)
    who = {r[0]: [k for k in (("id", ids.get(r[0])), ("name", word(r[4]))) if k[1]] or [("none", "")] for r in rows}

    def on_days(tk: str) -> list:
        """The days an 835 close enough to this one can have been paid (its own, where its date does not read)."""
        d = head[tk][0]
        return [head[tk][1]] if d is None else list(range(d.toordinal() - NO_TRACE_COPY_DAYS, d.toordinal() + NO_TRACE_COPY_DAYS + 1))
    at = lambda tk: head[tk][0].toordinal() if head[tk][0] is not None else head[tk][1]     # noqa: E731
    window = {(w, d) for tk in (*blank, *shared) for w in who[tk] for d in on_days(tk)}
    near = sorted(tk for tk in head if any((w, at(tk)) in window for w in who[tk]))
    if len(near) < 2:
        return {}, {}, {}
    held: dict[str, dict] = defaultdict(lambda: defaultdict(Counter))   # 835 -> {claim id: its processings, as sent}
    keys: dict[str, dict] = defaultdict(lambda: defaultdict(list))      # 835 -> {claim id: [(claim key, paid)]}
    nums: dict[tuple, set] = defaultdict(set)                           # (835, claim id) -> the payer's claim numbers there
    bonus: Counter = Counter()                                          # claim key -> the payer's bonus it is
    back: dict[tuple, list] = defaultdict(list)     # (payer, claim id) -> [(day, a reversal as sent, or money, its 835)]
    for part in _chunks(near):
        _temp(conn, "ec_nt", ["tk TEXT PRIMARY KEY"], [(x,) for x in part])
        lines: dict[str, list] = defaultdict(list)
        for ck, code, svc, paid in conn.execute("""SELECT claim_key, COALESCE(procedure_code, ''),
                                                          COALESCE(substr(COALESCE(service_date, service_period_start), 1, 10), ''),
                                                          COALESCE(paid_cents, 0)
                                                   FROM lines WHERE transaction_key IN (SELECT tk FROM temp.ec_nt)"""):
            lines[ck].append((code, svc, int(paid or 0)))
        for tk, ck, pcn, st, paid, icn, is_bonus in conn.execute(
                f"""SELECT c.transaction_key, c.claim_key, COALESCE(c.patient_control_number, ''),
                           trim(COALESCE(c.claim_status_code, '')), COALESCE(c.paid_cents, 0),
                           trim(COALESCE(c.payer_claim_control_number, '')), {bonus_claim_sql('c')}
                    FROM claims c WHERE c.transaction_key IN (SELECT tk FROM temp.ec_nt)"""):
            sent = (st == "22", int(paid or 0), tuple(sorted(lines.get(ck) or ())))
            held[tk][pcn][sent] += 1
            keys[tk][pcn].append((ck, int(paid or 0)))
            if icn:
                nums[(tk, pcn)].add(icn)
            if is_bonus:
                bonus[ck] = int(paid or 0)
            if sent[0] or sent[1]:
                for w in who[tk]:
                    back[(w, pcn)].append((head[tk][1], sent, tk))
        _drop(conn, "ec_nt")
    undone = _undone_here(conn, {(tk, pcn): v for tk in shared for pcn, v in held.get(tk, {}).items()}, head, who, ids)

    def standing(k: str, tk: str, pcn: str, sent: Counter) -> Counter:
        """What 835 `k` holds of the claim that `tk`'s processings of it (`sent`) can be a version of: never a payment `k` took
        back itself, unless `tk` carries that takeback too. A takeback undoes an older payment of that amount first: one made
        on an earlier day, or on an 835 of the same day read before `tk`."""
        has = held[k].get(pcn, Counter())
        gone: Counter = Counter()
        for s, (n, others) in undone.get((k, pcn), {}).items():
            if not any(o[0] and o[1] == -s[1] for o in sent):
                n -= sum(c for t, day, c in others if t != tk and (day < head[k][1] or rank.get(t, 0) < rank[tk]))
                gone[s] = max(0, min(has[s], n))
        return has - gone
    order = sorted(near, key=lambda tk: (tk in blank, -sum(len(v) for v in keys[tk].values()), -head[tk][2],
                                         -(head[tk][0].toordinal() if head[tk][0] else 0), tk))
    rank = {tk: i for i, tk in enumerate(order)}
    kept: dict[tuple, list[str]] = defaultdict(list)    # (payer, day) -> the 835s read so far that carry money of their own
    copies: dict[str, str] = {}
    parts: dict[str, dict] = {}
    left: dict[str, dict] = {}
    for tk in order:
        found: dict[str, str] = {}                      # claim id -> the 835 before this one that processed it the same
        one = shared.get(tk)
        for k in sorted({x for w in who[tk] for d in on_days(tk) for x in kept.get((w, d), ()) if not one or shared.get(x) == one},
                        key=rank.get) if one or tk in blank else ():
            if head[k][3] and not head[tk][3]:
                continue
            lo, hi = sorted((head[tk][1], head[k][1]))
            for pcn, sent in held[tk].items():
                # taken back by a processing that is not on both: paid again since, never a copy
                if pcn not in found and not sent - (standing(k, tk, pcn, sent) if one else held[k].get(pcn, Counter())) and not any(
                        s not in sent and (s[0] and lo < day <= hi or one and t != k and lo <= day <= hi)
                        for w in who[tk] for day, s, t in back.get((w, pcn), ())) and not (
                        one and nums[(tk, pcn)] and nums[(k, pcn)] and not nums[(tk, pcn)] & nums[(k, pcn)]):
                    found[pcn] = k
        on: Counter = Counter()
        for pcn, k in found.items():
            if any(paid for _ck, paid in keys[tk][pcn]):
                on[k] += max(0, sum(paid for _ck, paid in keys[tk][pcn]))
        if on:
            cents = sum(paid for pcn in found for _ck, paid in keys[tk][pcn])
            # one of a shared number that only takes money back besides is still a part of its check
            whole = not any(paid for pcn, v in keys[tk].items() if pcn not in found for _ck, paid in v)
            if one:
                left[tk] = {pcn: v for pcn, v in keys[tk].items() if whole or pcn in found}
            if whole or not one and head[tk][2] <= cents:
                copies[tk] = min(on, key=lambda k: (-on[k], rank[k]))
                continue
            parts[tk] = {"ids": set(found), "keys": {ck for pcn in found for ck, _paid in keys[tk][pcn]}, "cents": cents,
                         "n": sum(1 for pcn in found if any(paid for _ck, paid in keys[tk][pcn])),
                         "bonus": sum(bonus[ck] for pcn in found for ck, _paid in keys[tk][pcn]),
                         "on": sorted(on, key=lambda k: (-on[k], rank[k]))}
        for w in who[tk]:
            kept[(w, at(tk))].append(tk)
    return copies, parts, left


def _undone_here(conn: sqlite3.Connection, held: dict[tuple, Counter], head: dict, who: dict, ids: dict) -> dict[tuple, dict]:
    """For _no_trace_copies: the payments of a claim whose own 835 took that amount back too. `held` ({(835, claim id): its
    processings: (a reversal, cents, lines)}) of the 835s of a shared number; `head`, `who` and `ids`: _no_trace_copies'.
    Returns {(835, claim id): {the payment, as sent: (how many takebacks of its amount are beside it, [(another 835, its day,
    how many payments of that amount the payer made of the claim there)], by that day)}}: a takeback undoes one of those
    first."""
    pairs: dict[tuple, Counter] = {}
    for key, v in held.items():
        back: Counter = Counter()
        for s, n in v.items():
            if s[0] and s[1] < 0:
                back[-s[1]] += n
        if any(not s[0] and s[1] in back for s in v):
            pairs[key] = back
    if not pairs:
        return {}
    others: dict[tuple, list] = defaultdict(list)       # (835, claim id, cents) -> the payer's payments of it on other 835s by then
    on_claim: dict[str, list] = defaultdict(list)
    for (k, pcn), back in pairs.items():
        on_claim[pcn].append((k, back))
    _temp(conn, "ec_nu", ["pcn TEXT PRIMARY KEY"], sorted({(pcn,) for _tk, pcn in pairs}))
    for tk, pcn, cents, pid, name, day, n in conn.execute("""
            SELECT c.transaction_key, c.patient_control_number, c.paid_cents, t.payer_id, t.payer_name, substr(t.payment_date, 1, 10),
                   COUNT(*)
            FROM temp.ec_nu n CROSS JOIN claims c ON c.patient_control_number = n.pcn
            JOIN transactions t ON t.transaction_key = c.transaction_key AND COALESCE(t.superseded, 0) = 0
            WHERE COALESCE(c.paid_cents, 0) > 0 AND trim(COALESCE(c.claim_status_code, '')) <> '22'
            GROUP BY c.transaction_key, c.patient_control_number, c.paid_cents ORDER BY 6, 1""").fetchall():
        for k, back in on_claim[pcn]:
            if k != tk and cents in back and str(day or "") <= head[k][1] and _same_835_payer(
                    (pid, name), (ids.get(k), next((w[1] for w in who[k] if w[0] == "name"), None))):
                others[(k, pcn, cents)].append((tk, str(day or ""), n))
    _drop(conn, "ec_nu")
    return {(k, pcn): {s: (back[s[1]], others[(k, pcn, s[1])]) for s in held[(k, pcn)] if not s[0] and s[1] in back}
            for (k, pcn), back in pairs.items()}


def _missing_hint(ev: dict) -> str | None:
    """The hint of a payment whose every claim the item names a person reversed in EMA under its own check, or whose
    charge EMA voided (states' post_backed_out and post_charge_voided): what to check first, never "post it". The same
    for a payment EMA never posted as for one it posted short (the release review of 14 Dec 2026: a payment EMA never
    posted for a voided charge kept "Post the payment" in its tooltip and drawer). None for any other."""
    ms = ev.get("missing_claims") or []
    hows = {m.get("how") for m in ms}
    every = ev.get("missing_claims_n") == len(ms)
    if hows == {"backed_out"} and every:
        return "A person reversed part of this payment in EMA under its own check: check for a refund before posting it again"
    if hows == {"voided"} and every:
        return "EMA voided the charge this payment paid: decide whether to reinstate it and post the payment, or refund it"
    if hows == {"out_twice"} and every:
        return "EMA shows part of this payment taken out twice: reverse the second entry, nothing new is to post"
    return None


def _offset_touches(conn: sqlite3.Connection, diffs: list[dict], groups: dict[str, Sequence[str]] | None = None,
                    parts: dict[str, Sequence[str]] | None = None) -> dict[str, set[str]]:
    """For each payment EMA shows over (EMA posted more under it than its claims paid), the payments EMA shows short whose
    story it shares: a bill both carry claims of (the one took back what the other paid, or paid again what the other took
    back), a bill of its own claims on which EMA holds money under the other's check (EMA posted its takeback, or its
    money, under that number), or where EMA put its excess (_excess_places): what EMA holds under its checks beyond what
    its claims paid there sits on a bill of the other's claims, or on the other's patient (EMA posted the other's money
    under this number, perhaps on another visit). Only these can be the two halves of one story; a payment that touches
    none is a stranger, and its over-posting offsets nothing (the judge read of 11 Dec 2026: another check of the payer,
    over-posted on another patient's claim, cut a payment EMA never posted to a few dollars while its own claim showed
    nothing posted). `groups`: _excess_places'. `parts` ({an 835 of a check on several: all of them}): EMA's rows of such a
    check name one of its 835s only, the ledger's choice, so its postings on a claim another one of them paid are that one's
    story (the last review of release 2). Returns {over's transaction key: {short's transaction key}}."""
    overs = [d for d in diffs if d["diff"] < 0]
    if not overs:
        return {}
    bills = {d["tk"]: {_bill(p) for p in d.get("pcns") or ()} - {None} for d in diffs}
    short_tks = {d["tk"] for d in diffs if d["diff"] > 0}
    of_bill: dict[str, set] = defaultdict(set)
    for tk in short_tks:
        for b in bills.get(tk, ()):
            of_bill[b].add(tk)
    out: dict[str, set] = defaultdict(set)
    over_of: dict[str, set] = defaultdict(set)
    for o in overs:
        for b in bills.get(o["tk"], ()):
            out[o["tk"]] |= of_bill.get(b, set())
            over_of[b].add(o["tk"])
    if not short_tks or not _table(conn, "ema_line_payments") or not _table(conn, "ema_link_map"):
        return out
    paid_there: dict[str, set] = defaultdict(set)       # an 835 of a check on several -> the bills it carries claims of
    for part in _chunks(sorted({m for t in short_tks for m in (parts or {}).get(t, ())})):
        _temp(conn, "ec_om", ["tk TEXT PRIMARY KEY"], [(t,) for t in part])
        for tk, pcn in conn.execute("""SELECT transaction_key, patient_control_number FROM claims
                                       WHERE transaction_key IN (SELECT tk FROM temp.ec_om)"""):
            paid_there[tk].add(_bill(pcn))
        _drop(conn, "ec_om")
    for part in _chunks(sorted(over_of)):
        _temp(conn, "ec_ob", ["bill TEXT PRIMARY KEY"], [(b,) for b in part])
        for b, tk, pt in conn.execute("""SELECT m.bill, k.trace_key, k.pair_trace
                                         FROM ema_link_map m JOIN ema_line_payments p ON p.link = m.link
                                         JOIN ema_checks k ON k.check_no = p.check_no AND k.payer = p.payer
                                         WHERE m.bill IN (SELECT bill FROM temp.ec_ob) AND COALESCE(m.conflict, 0) = 0
                                           AND COALESCE(p.ins_paid, 0) <> 0"""):
            for t in {tk, pt} & short_tks:
                if b not in bills.get(t, ()) and any(b in paid_there[m] for m in (parts or {}).get(t, ()) if m != t):
                    continue            # another 835 of this check paid that claim: its posting is no money of this one's
                for o in over_of.get(b, ()):
                    out[o].add(t)
        _drop(conn, "ec_ob")
    places = _excess_places(conn, [o["tk"] for o in overs], bills, groups)
    if places:
        # the short payments' own patients (their 835 names, as EMA's name keys read them)
        nks: dict[str, set] = defaultdict(set)
        for part in _chunks(sorted(short_tks)):
            _temp(conn, "ec_on2", ["tk TEXT PRIMARY KEY"], [(t,) for t in part])
            for tk, nk, cnk in conn.execute("""SELECT transaction_key, rw_name_key(patient_last, patient_first),
                                                      CASE WHEN corrected_patient_last IS NOT NULL OR corrected_patient_first IS NOT NULL
                                                           THEN rw_name_key(COALESCE(corrected_patient_last, patient_last),
                                                                            COALESCE(corrected_patient_first, patient_first)) END
                                               FROM claims WHERE transaction_key IN (SELECT tk FROM temp.ec_on2)"""):
                nks[tk] |= {int(n) for n in (nk, cnk) if n is not None}
            _drop(conn, "ec_on2")
        for o_tk, (ex_bills, ex_nks) in places.items():
            for s_tk in short_tks:
                if bills.get(s_tk, set()) & ex_bills or nks.get(s_tk, set()) & ex_nks:
                    out[o_tk].add(s_tk)
    return out


def _excess_places(conn: sqlite3.Connection, over_tks: Iterable[str], bills: dict[str, set],
                   groups: dict[str, Sequence[str]] | None = None) -> dict[str, tuple[set, set]]:
    """Where EMA put what it holds under each over-posted payment's checks (the trace's, or a misnumbered check C1 paired
    with it) beyond what the payment's claims paid: bill by bill, the money on a bill of its own claims above what those
    claims paid there, and all the money on any other EMA claim. Returns {payment: (the bills that money sits on, the name
    keys of the patients it sits on)}; a payment whose checks hold nothing beyond its claims is left out. `bills`: each
    payment's bills (its claims' ids less the submission suffix). `groups` ({an 835 of a check on several 835s: all of them,
    or none}): such a payment's checks and claims are the whole check's (EMA's rows name one of its 835s only, the ledger's
    choice), and one with none has no excess of its own to look for: what it is over by is its takeback, never posted."""
    groups = groups or {}
    want = sorted({t for t in over_tks if t and groups.get(t, (t,))})
    if not want or not _table(conn, "ema_checks"):
        return {}
    ck_of: dict[tuple, set] = defaultdict(set)          # (EMA check, EMA payer) -> the payments it is a check of
    paid_on: dict[str, dict] = defaultdict(lambda: defaultdict(int))     # payment -> bill -> what its claims paid there
    of_835: dict[str, set] = defaultdict(set)           # an 835 -> the payments it is read for (itself, or its check's)
    for t in want:
        for m in groups.get(t, (t,)):
            of_835[m].add(t)
    for part in _chunks(sorted(of_835)):
        _temp(conn, "ec_xo", ["tk TEXT PRIMARY KEY"], [(t,) for t in part])
        for chk, payer, tk, pt in conn.execute("""SELECT check_no, payer, trace_key, pair_trace FROM ema_checks
                                                  WHERE trace_key IN (SELECT tk FROM temp.ec_xo)
                                                     OR pair_trace IN (SELECT tk FROM temp.ec_xo)"""):
            for m in {tk, pt} & set(part):
                ck_of[(chk, payer)] |= of_835[m]
        for tk, pcn, cents in conn.execute("""SELECT transaction_key, patient_control_number, COALESCE(paid_cents, 0) FROM claims
                                              WHERE transaction_key IN (SELECT tk FROM temp.ec_xo)"""):
            b = _bill(pcn)
            if b:
                for t in of_835[tk]:
                    paid_on[t][b] += int(cents or 0)
        _drop(conn, "ec_xo")
    if not ck_of:
        return {}
    # EMA's postings under those checks, by link (one pass over the postings: they have no index by check number)
    got: dict[str, dict] = defaultdict(lambda: defaultdict(int))        # payment -> link -> money EMA holds under its checks
    nk_of: dict[int, set] = defaultdict(set)
    _temp(conn, "ec_xk", ["check_no TEXT", "payer TEXT"], sorted(ck_of), ["check_no, payer"])
    for chk, payer, lk, nk, cents in conn.execute("""SELECT p.check_no, p.payer, p.link, p.name_key, SUM(COALESCE(p.ins_paid, 0))
                                                     FROM ema_line_payments p JOIN temp.ec_xk k
                                                       ON k.check_no = p.check_no AND k.payer = p.payer
                                                     GROUP BY p.check_no, p.payer, p.link, p.name_key"""):
        for t in ck_of.get((chk, payer), ()):
            got[t][lk] += int(cents or 0)
        if nk is not None:
            nk_of[lk].add(int(nk))
    _drop(conn, "ec_xk")
    bill_of: dict[int, str] = {}
    links = sorted({lk for v in got.values() for lk in v if lk is not None})
    for part in _chunks(links):
        _temp(conn, "ec_xl", ["link INTEGER PRIMARY KEY"], [(x,) for x in part])
        for lk, b in conn.execute("""SELECT link, bill FROM ema_link_map WHERE link IN (SELECT link FROM temp.ec_xl)
                                     AND COALESCE(conflict, 0) = 0 AND bill IS NOT NULL"""):
            bill_of[lk] = b
        _drop(conn, "ec_xl")
    out: dict[str, tuple[set, set]] = {}
    for t, by_link in got.items():
        own = (bills.get(t) or set()) | (set(paid_on[t]) if t in groups else set())
        on_bill: dict[str, int] = defaultdict(int)
        ex_bills: set = set()
        ex_nks: set = set()
        for lk, cents in by_link.items():
            b = bill_of.get(lk)
            if b and b in own:
                on_bill[b] += cents
            elif cents > 100:
                # money on an EMA claim this payment did not pay at all
                if b:
                    ex_bills.add(b)
                ex_nks |= nk_of.get(lk, set())
        for b, cents in on_bill.items():
            if cents - paid_on[t].get(b, 0) > 100:
                # more on a bill of its own claims than those claims paid there
                ex_bills.add(b)
                ex_nks |= {n for lk, c in by_link.items() if bill_of.get(lk) == b for n in nk_of.get(lk, set())}
        if ex_bills or ex_nks:
            out[t] = (ex_bills, ex_nks)
    return out


def _own_offset_proto(d: dict, j: dict, ev: dict, claim: dict, payer: str) -> dict:
    """P4: the REMIT_NOT_POSTED item of a payment that added money to its own lines and took it back on the same remittance
    (PLB), EMA holding what the payer kept. Made only where an earlier release listed the payment ('only_if_listed'): its
    evidence ('own_offset': the PLB, the negative CAS, EMA's postings, the claims paid and the deposit) lets states.py close
    it as done (posted_net_of_own_offset)."""
    x = int(j["offset_self"])
    facts = dict(j.get("offset_self_facts") or {}, cents=x, payment_date=d["paid_on"], deposit_cents=d["deposit"],
                 unmatched=bool(d["unmatched"]), trace_tail=_tail(d["trace"]))
    ev = dict(ev, own_offset=facts)
    title = (f"Paid {_usd(d['paid'])} by {payer} on {d['paid_on']} ({_trace_words(d['trace'])}): {_usd(x)} of it added to its "
             "lines and taken back on the same remittance; EMA holds the rest")
    return _proto("REMIT_NOT_POSTED", "fees", "low", "review", title, key_parts=(d["tk"],), claim=claim, expected=x, shortfall=x,
                  evidence=ev, source="835", hint="Nothing to post: the remittance took back what it added", only_if_listed=True)


def _overpaid_proto(d: dict, j: dict, ev: dict, claim: dict, payer: str) -> dict:
    """C04: the REMIT_NOT_POSTED item of a payment whose claims EMA holds, less money they show paid too much: the same
    lines paid twice by the payer with EMA holding the other payment, or a payment a person backed out of EMA with nothing
    left open on the claim. Its evidence ('overpaid', 'overpaid_cents', 'overpaid_on', 'overpaid_how', and the claims it is
    on, 'overpaid_bills') lets states.py decide what is left to do by whose money it is (remitwatch.refunds; detection adds
    'owed_to'): an insurer's own is that insurer's to ask for, Medicare's and Medicaid's goes back within 60 days, and any
    other waits for the payer to take it back, then is a refund to decide. Its category is a credit's, 'refund': money paid
    too much is never a payment to post, nor a takeback or a fee to dispute."""
    over, on, how = int(j["overpaid"]), j.get("overpaid_on") or d["paid_on"], list(j.get("overpaid_how") or [])
    ev = dict(ev, overpaid=True, overpaid_cents=over, overpaid_on=on, overpaid_how=how,
              overpaid_bills=[[b, c] for b, c in sorted((j.get("overpaid_bills") or {}).items())])
    ev["steps"] = overpaid_steps(over, how, payer)
    title = (f"Overpaid {_usd(over)} by {payer} on {d['paid_on']} ({_trace_words(d['trace'])}): "
             + "; ".join(OVERPAID_HOW[h] for h in how if h in OVERPAID_HOW))
    return _proto("REMIT_NOT_POSTED", "refund", "medium", "review", title, key_parts=(d["tk"],), claim=claim, expected=over,
                  shortfall=over, evidence=ev, source="835", hint=OVERPAID_HINT)


OVERPAID_HOW = {"twice": "the payer paid the same lines twice and EMA holds the other payment",
                "backed_out": "a person backed it out of EMA, which has nothing left open on the claim"}
OVERPAID_HINT = "Money paid too much, not money to post"


def overpaid_steps(over: int, how: list, payer: str) -> list[str]:
    """What to do about a payment made too much, for a new item and for one an earlier release listed (detect._carry_unposted)."""
    return [f"Confirm in EMA why {_usd(over)} of this payment is not posted: " + "; or ".join(OVERPAID_HOW[h] for h in how if h in OVERPAID_HOW) + ".",
            f"A takeback by {payer} on a later remittance closes this.",
            "If it was owed after all, post it in EMA under this payment's trace."]


def _funded_twins(conn: sqlite3.Connection, diffs: list[dict]) -> set[str]:
    """The informational 835 payments (transaction keys) among these whose every paid claim (its claim id) another 835
    paid too, for its amount within $1, from 30 days before to 90 days after: one that moved money (not BPR04 'NON', a
    deposit above $0) and was not superseded. A plan's administrator and the plan itself report one payment twice."""
    out: set[str] = set()
    tks = sorted({d["tk"] for d in diffs})
    if not tks:
        return out
    when = {d["tk"]: d["paid_on"] for d in diffs}
    claims: dict[str, list] = defaultdict(list)
    for part in _chunks(tks):
        _temp(conn, "ec_ft2", ["tk TEXT PRIMARY KEY"], [(x,) for x in part])
        for tk, pcn, paid in conn.execute("""SELECT transaction_key, patient_control_number, COALESCE(paid_cents, 0) FROM claims
                                             WHERE transaction_key IN (SELECT tk FROM temp.ec_ft2)"""):
            claims[tk].append((pcn, paid))
    _drop(conn, "ec_ft2")
    pcns = sorted({pcn for v in claims.values() for pcn, paid in v if pcn and paid > 0})
    funded: dict[str, list] = defaultdict(list)
    for part in _chunks(pcns):
        _temp(conn, "ec_fp", ["pcn TEXT PRIMARY KEY"], [(x,) for x in part])
        for pcn, paid, tk2, on in conn.execute("""SELECT c.patient_control_number, COALESCE(c.paid_cents, 0), t.transaction_key, t.payment_date
                                                  FROM claims c JOIN transactions t ON t.transaction_key = c.transaction_key
                                                  WHERE c.patient_control_number IN (SELECT pcn FROM temp.ec_fp)
                                                    AND COALESCE(t.superseded, 0) = 0 AND upper(COALESCE(t.payment_method, '')) <> 'NON'
                                                    AND COALESCE(t.payment_amount_cents, 0) > 0"""):
            funded[pcn].append((paid, tk2, on or ""))
    _drop(conn, "ec_fp")
    for tk, cl in claims.items():
        lo, hi = _add(when.get(tk), -30) or "", _add(when.get(tk), 90) or ""
        paid_claims = [(pcn, paid) for pcn, paid in cl if paid > 0]
        if paid_claims and all(any(tk2 != tk and abs(p2 - paid) <= 100 and lo <= on <= hi for p2, tk2, on in funded.get(pcn or "", []))
                               for pcn, paid in paid_claims):
            out.add(tk)
    return out


def _trace_fees(conn: sqlite3.Connection, tks: Iterable[str]) -> dict[str, int]:
    """{transaction key: cents}: the fees and adjustments these 835 payments took from their deposits (PLB CS or AH, a
    positive amount, a reference naming no claim): the payer's or its payment vendor's fee, money that never arrived."""
    out: dict[str, int] = {}
    keys = sorted({t for t in tks if t})
    if not keys or not _table(conn, "plb"):
        return out
    for part in _chunks(keys):
        _temp(conn, "ec_fee", ["tk TEXT PRIMARY KEY"], [(x,) for x in part])
        for tk, ref, cents in conn.execute(f"""SELECT transaction_key, reference, amount_cents FROM plb
                                               WHERE transaction_key IN (SELECT tk FROM temp.ec_fee)
                                                 AND upper(COALESCE(reason_code, '')) IN ({','.join("'" + c + "'" for c in sorted(FEE_PLB))})
                                                 AND COALESCE(amount_cents, 0) > 0"""):
            if _CLAIM_ID_TEXT.search(str(ref or "").upper()):
                continue                # an adjustment of one claim, not a fee on the deposit
            out[tk] = out.get(tk, 0) + int(cents)
    _drop(conn, "ec_fee")
    return out


def _beyond_the_check(conn: sqlite3.Connection, tks: Iterable[str]) -> dict[str, int]:
    """{transaction key: cents}: what these 835 payments' claims say was paid beyond their check, the provider-level entries
    counted (CLP04s less PLB against BPR02). The hand read of 29 Dec 2026: an indemnity plan's remittance names its whole
    fixed benefit on the visit, part of it paid to the patient, and its check is the practice's part alone. The rest never
    came with the check, so nobody can post it. Only a payment that moved money, and more than $1."""
    out: dict[str, int] = {}
    plb = "(SELECT SUM(p.amount_cents) FROM plb p WHERE p.transaction_key = t.transaction_key)" if _table(conn, "plb") else "NULL"
    for part in _chunks(sorted({t for t in tks if t})):
        _temp(conn, "ec_bc", ["tk TEXT PRIMARY KEY"], [(x,) for x in part])
        out.update((tk, int(cents)) for tk, cents in conn.execute(
            f"""SELECT t.transaction_key, COALESCE(t.claim_paid_total_cents, 0) - COALESCE({plb}, t.plb_total_cents, 0)
                       - t.payment_amount_cents AS more
                FROM transactions t WHERE t.transaction_key IN (SELECT tk FROM temp.ec_bc)
                  AND COALESCE(t.payment_amount_cents, 0) > 0 AND upper(COALESCE(t.payment_method, '')) <> 'NON'""") if (cents or 0) > 100)
    _drop(conn, "ec_bc")
    return out


def _kept_back(conn: sqlite3.Connection, tks: Iterable[str]) -> dict[str, dict]:
    """{transaction key: {'cents', 'claims': [{'claim', 'svc', 'codes', 'cents'}]}}: what the payer kept back of these payments
    for other claims (PLB amounts of a recovery reason, OFFSET_PLB, that took money), with the claims their references name on
    file (_plb_named_claims; one bill each, else the amount alone is said). The hand read of 29 Dec 2026: the page sent the
    biller to the bank for what the claims were paid, and the deposit was hundreds of dollars less, or $0."""
    raw: dict[str, list] = defaultdict(list)
    keys = sorted({t for t in tks if t})
    if not keys or not _table(conn, "plb"):
        return {}
    for part in _chunks(keys):
        _temp(conn, "ec_kb", ["tk TEXT PRIMARY KEY"], [(x,) for x in part])
        for tk, ref, cents in conn.execute(f"""SELECT transaction_key, reference, amount_cents FROM plb
                                               WHERE transaction_key IN (SELECT tk FROM temp.ec_kb) AND COALESCE(amount_cents, 0) > 0
                                                 AND upper(COALESCE(reason_code, '')) IN ({','.join("'" + c + "'" for c in sorted(OFFSET_PLB))})"""):
            raw[tk].append((str(ref or "").strip(), int(cents)))
        _drop(conn, "ec_kb")
    if not raw:
        return {}
    names = _plb_named_claims(conn, {ref for v in raw.values() for ref, _c in v})
    out: dict[str, dict] = {}
    for tk, entries in raw.items():
        by_claim: dict[str, int] = defaultdict(int)
        for ref, cents in entries:
            of = sorted(names.get(ref, ()))
            if len({_bill(pcn) for pcn in of}) == 1:
                by_claim[of[0]] += cents
        claims = []
        for pcn, cents in sorted(by_claim.items(), key=lambda kv: (-kv[1], kv[0])):
            rows = conn.execute("""SELECT l.procedure_code, substr(COALESCE(l.service_date, l.service_period_start), 1, 10)
                                   FROM claims c JOIN lines l ON l.claim_key = c.claim_key
                                   WHERE c.patient_control_number = ? AND COALESCE(l.paid_cents, 0) > 0""", (pcn,)).fetchall()
            claims.append({"claim": pcn, "svc": min((s for _c, s in rows if s), default=None),
                           "codes": sorted({c for c, _s in rows if c}), "cents": cents})
        out[tk] = {"cents": sum(c for _r, c in entries), "claims": claims[:MISSING_NAMED]}
    return out


def _zero_row_payers(conn: sqlite3.Connection, tks: Iterable[str]) -> dict[str, set]:
    """{transaction key: the EMA payer names}: the payers EMA names on the checks it carries under these 835 payments' own
    numbers (each such check only $0 rows: unposted_remits' zero_only), the one payer whose postings elsewhere can be the
    payment's."""
    out: dict[str, set] = defaultdict(set)
    for part in _chunks(sorted({t for t in tks if t})):
        _temp(conn, "ec_zp", ["tk TEXT PRIMARY KEY"], [(x,) for x in part])
        for tk, payer in conn.execute("""SELECT trace_key, payer FROM ema_checks WHERE trace_key IN (SELECT tk FROM temp.ec_zp)
                                         AND COALESCE(payer, '') <> ''"""):
            out[tk].add(payer)
        _drop(conn, "ec_zp")
    return dict(out)


def posted_under_another(conn: sqlite3.Connection, payments: Sequence[dict]) -> set[str]:
    """The 835 payments (transaction keys) among these, each one EMA holds no money of under its own number, that C4 finds
    posted under another number, or none, for every claim (_posted_elsewhere, with the payments' own fees, and only by the
    payer EMA names where it holds $0 rows under the number: _zero_row_payers): for the weekly self-audit, which reads such
    a payment as C4 does. `payments`: [{'tk', 'paid_on'}]."""
    ds = [dict(p) for p in payments if p.get("tk")]
    if not ds:
        return set()
    tks = [d["tk"] for d in ds]
    return _posted_elsewhere(conn, ds, fees=_trace_fees(conn, tks), payers=_zero_row_payers(conn, tks))


def _posted_elsewhere(conn: sqlite3.Connection, diffs: list[dict], *, any_check: bool = False,
                      fees: dict[str, int] | None = None, payers: dict[str, set] | None = None) -> set[str]:
    """The 835 payments (transaction keys) among these whose every claim EMA posted, for its amount within $1, under
    another check number no 835 carries, on the claim's own EMA claims (the map: no conflict, never the ASC's facility
    claim), from 7 days before to 120 days after the 835's payment date. With `any_check`, a check an 835 carries counts
    too (an informational remittance whose money came on the plan's own funded payment, which EMA posted). `fees`
    ({transaction key: cents}, _trace_fees) is the fee a payment vendor took from the deposit: EMA posts the deposit, so
    any one claim may then be short of its amount by up to that fee, as long as the payment's claims together come to the
    claims paid or to the deposit within $1 (K8: a fee taken all from one claim's posting, or shared out). `payers`
    ({transaction key: EMA payer names}, _zero_row_payers) limits a payment's postings to those payers' (a payment whose
    own number EMA carries only as $0 rows: the payer EMA names there)."""
    out: set[str] = set()
    tks = sorted({d["tk"] for d in diffs})
    if not tks:
        return out
    when = {d["tk"]: d["paid_on"] for d in diffs}
    claims: dict[str, list] = defaultdict(list)
    for part in _chunks(tks):
        _temp(conn, "ec_pe", ["tk TEXT PRIMARY KEY"], [(x,) for x in part])
        # a payer's bonus paid as a claim of its own (bonus_claim_sql) is no claim EMA posts: only the payment's claims
        for tk, pcn, paid in conn.execute(f"""SELECT c.transaction_key, c.patient_control_number, COALESCE(c.paid_cents, 0) FROM claims c
                                              WHERE c.transaction_key IN (SELECT tk FROM temp.ec_pe) AND NOT {bonus_claim_sql('c')}"""):
            claims[tk].append((pcn, paid))
    _drop(conn, "ec_pe")
    bills = sorted({_bill(pcn) for v in claims.values() for pcn, _p in v if pcn})
    links: dict[str, set] = defaultdict(set)
    for part in _chunks(bills):
        _temp(conn, "ec_peb", ["bill TEXT PRIMARY KEY"], [(b,) for b in part])
        for b, lk in conn.execute("""SELECT bill, link FROM ema_link_map WHERE bill IN (SELECT bill FROM temp.ec_peb)
                                     AND COALESCE(conflict, 0) = 0 AND COALESCE(facility, 0) = 0"""):
            links[b].add(lk)
    _drop(conn, "ec_peb")
    pays: dict[int, list] = defaultdict(list)
    lks = sorted({lk for v in links.values() for lk in v})
    for part in _chunks(lks):
        _temp(conn, "ec_pel", ["link INTEGER PRIMARY KEY"], [(x,) for x in part])
        for lk, posted, payer, cents in conn.execute(f"""SELECT link, posted, payer, SUM(COALESCE(ins_paid, 0)) FROM ema_line_payments
                                                        WHERE link IN (SELECT link FROM temp.ec_pel) AND COALESCE(ins_paid, 0) <> 0
                                                          {'' if any_check else 'AND COALESCE(in_835, 0) = 0'}
                                                        GROUP BY link, posted, check_no, payer"""):
            pays[lk].append((posted, cents or 0, payer))
    _drop(conn, "ec_pel")
    for tk, cl in claims.items():
        paid_on = when.get(tk)
        lo, hi = _add(paid_on, -7) or "", _add(paid_on, 120) or ""
        fee = max(0, int((fees or {}).get(tk) or 0))
        only = (payers or {}).get(tk)
        ok = bool(cl)
        got_all = paid_all = 0
        for pcn, paid in cl:
            if paid <= 0:
                continue
            got = sum(c for lk in links.get(_bill(pcn) or "", ()) for posted, c, payer in pays.get(lk, [])
                      if lo <= (posted or "") <= hi and (only is None or payer in only))
            if got > paid + 100 or got < paid - fee - 100:
                ok = False
                break
            got_all += got
            paid_all += paid
        if ok and fee and abs(got_all - paid_all) > 100 and abs(got_all - (paid_all - fee)) > 100:
            ok = False                  # the claims' postings come to neither the claims paid nor the deposit
        if ok and any(paid > 0 for _p, paid in cl):
            out.add(tk)
    return out


def _same_835_payer(a: tuple, b: tuple) -> bool:
    """Whether two 835 payments, (payer id, payer name), are one payer's: the same payer id, or the same name."""
    word = lambda n: re.sub(r"[^A-Z0-9]", "", str(n or "").upper())      # noqa: E731
    return bool((a[0] and b[0] and str(a[0]).strip() == str(b[0]).strip()) or (word(a[1]) and word(a[1]) == word(b[1])))


def _one_payment(a: tuple, b: tuple, sent: dict, procs_of: Sequence[tuple]) -> bool:
    """Whether two processings of one claim by one payer, (payment, day, status, paid, (payer id, name), claim key), are one
    payment sent on two remittances (the checker of 2026-12-02: four plan payments read as paid twice, whose refund would
    have lost the money): the same payer claim number (CLP07), status and payment, one by paper check and the other by EFT,
    at most COPY_DAYS apart, and no reversal of the claim by the payer between them. `sent` maps a claim key to (payer
    claim number, payment method). The same claim number paid on two EFTs, or under new claim numbers, is two payments."""
    sa, sb = sent.get(a[5]), sent.get(b[5])
    if not sa or not sb or not sa[0] or sa[0] != sb[0] or a[2] != b[2] or a[3] != b[3] or a[3] <= 0:
        return False
    if {sa[1], sb[1]} - EFT_METHODS != {"CHK"} or not ({sa[1], sb[1]} & EFT_METHODS):
        return False
    apart = _days(a[1], b[1])
    if apart is None or abs(apart) > COPY_DAYS:
        return False
    lo, hi = min(a[1], b[1]), max(a[1], b[1])
    return not any(p[2] == "22" and lo <= p[1] <= hi and _same_835_payer(p[4], a[4]) for p in procs_of)


def _on_others_lines(rows: Sequence[tuple], lines_of: dict, items: set, others: Sequence[tuple]) -> int:
    """What of EMA's postings on a claim (`rows`, _claims_unposted's) sits on lines only the claim's other processings in
    `others` paid, at most what they paid on each: their money, never the payment's whose own paid lines are `items`
    ({(code, date)}). What sits on a line both paid cannot be told apart, and counts for both."""
    on_line: dict[tuple, int] = defaultdict(int)
    for p in others:
        for _lk, code, svc, lp in lines_of.get(p[5], ()):
            on_line[(str(code or ""), str(svc or ""))] += lp
    return sum(max(0, min(cents, sum(r[6] for r in rows if (str(r[1] or ""), str(r[0] or "")) == line)))
               for line, cents in on_line.items() if line not in items)


def _posted_of(ps: Sequence[tuple], total: int) -> set | None:
    """Which of a check's processings of a claim EMA posted (`ps`: [(day, 835, cents)], a takeback below $0, oldest first),
    where what EMA holds of the claim under the check's number (`total`) is what some of them come to, within $1: the most
    of them, the oldest first. None where no choice of them comes to it (EMA posted one short, say)."""
    if len(ps) > 12:
        return None
    for n in range(len(ps), -1, -1):
        for some in itertools.combinations(range(len(ps)), n):
            if abs(sum(ps[i][2] for i in some) - total) <= DIFF_MIN:
                return set(some)
    return None


def _part_of_check(x: dict, rows: Sequence[tuple], lines_of: dict, mine: Sequence[tuple], theirs: Sequence[tuple],
                   netted: bool = False) -> tuple[int, int, int, dict[str, int], int]:
    """A bill of a payment whose check came on several 835s (one check, NP2): what of EMA's postings there under the check
    (`rows`, _claims_unposted's) is this payment's. `mine` and `theirs`: this 835's processings of the bill and the other
    835s' [(835, day, status, cents, payer, claim key)]. What sits on lines only another of them paid is that one's
    (_on_others_lines). Where an 835 of the check took money back from the claim (the release review of 22 Dec 2026, G1),
    each payment and each takeback is a posting of its own: read as one sum, the takeback made what EMA holds of a payment
    smaller, a payment hid a takeback, and one posting stood for two payments. EMA keeps one figure a line, check and
    posting day, so a payment and its takeback posted the same day show only as their difference (`netted`: such a row of
    $0): what EMA holds there is the most of the check's processings that come to it (_posted_of). Where none do, a
    negative posting is the takebacks' first, and a line another 835 had paid before this one, as far as the check took
    money back there, holds that payment first. Returns (this payment's postings; what EMA holds of what it paid there;
    what EMA posted of what it took back there; {another 835: what it took back there and EMA has not posted}; what EMA
    holds of the check's payments there beyond all its 835s paid)."""
    paid = sum(max(0, p[3]) for p in (*mine, *theirs))
    if not any(p[3] < 0 for p in (*mine, *theirs)):
        part = sum(r[6] for r in rows)
        beyond = max(0, part - paid)
        part -= _on_others_lines(rows, lines_of, x["items"], theirs)
        return part, max(0, min(x["gave"], part)), 0, {}, beyond
    ps = sorted((p for p in (*mine, *theirs) if p[3]), key=lambda p: (p[1], p[0], p[5]))
    tk = mine[0][0]
    some = _posted_of([(p[1], p[0], p[3]) for p in ps], sum(r[6] for r in rows)) if rows or netted else set()
    owed: dict[str, int] = {}
    if some is not None:
        gave = sum(p[3] for i, p in enumerate(ps) if i in some and p[0] == tk and p[3] > 0)
        took = -sum(p[3] for i, p in enumerate(ps) if i in some and p[0] == tk and p[3] < 0)
        for i, p in enumerate(ps):
            if i not in some and p[0] != tk and p[3] < 0:
                owed[p[0]] = owed.get(p[0], 0) - p[3]
        return gave - took, gave, took, owed, 0
    neg = -sum(r[6] for r in rows if r[6] < 0)
    left = min(neg, -sum(p[3] for p in ps if p[3] < 0))             # the takebacks EMA posted
    gave = sum(r[6] for r in rows if r[6] > 0) - (neg - left)
    beyond = max(0, gave - paid)
    gave -= _on_others_lines([r for r in rows if r[6] > 0], lines_of, x["items"], [p for p in theirs if p[3] > 0])
    first: Counter = Counter()                          # line -> what the check's earlier 835s paid there
    for p in ps:
        if p[0] != tk and p[3] > 0 and (p[1], p[0]) < (mine[0][1], tk):
            for _lk, code, svc, cents in lines_of.get(p[5], ()):
                if cents > 0 and (str(code or ""), str(svc or "")) in x["items"]:
                    first[(str(code or ""), str(svc or ""))] += cents
    if first:
        on_line: Counter = Counter()
        for r in rows:
            if r[6] > 0:
                on_line[(str(r[1] or ""), str(r[0] or ""))] += r[6]
        gave -= min(-sum(p[3] for p in ps if p[3] < 0), sum(min(cents, on_line[line]) for line, cents in first.items()))
    took = 0
    for p in ps:
        if p[3] < 0:
            seen = min(-p[3], left)
            left -= seen
            if p[0] == tk:
                took += seen
            elif -p[3] > seen:
                owed[p[0]] = owed.get(p[0], 0) - p[3] - seen
    return gave - took, max(0, min(x["gave"], gave)), took, owed, beyond


def _standing(procs_of: Sequence[tuple], tk: str, me: tuple) -> list[tuple]:
    """The payer's payments of one claim id on other remittances than `tk` that no later remittance took back (CLP02 22)."""
    ps = [p for p in procs_of if _same_835_payer(p[4], me)]
    return [p for p in ps if p[0] != tk and p[2] not in ("22", "4") and p[3] > 0
            and not any(q[2] == "22" and q[0] != p[0] and q[1] >= p[1] for q in ps)]


def _taken_back_first(procs_of: Sequence[tuple], lines_of: dict, code: Any, svc: Any, cents: int, tk: str, day: str,
                      me: tuple, sent: dict) -> dict[str, str]:
    """The payer's other payments of one line, of `cents` or more, that it took back by `day`, the day `tk` paid the line:
    {claim key: the reversal's payment}. Such a payment and `tk`'s are not one line paid twice: the payer paid it, took it
    back and paid it again. A payer corrects a claim that way, often on one remittance (the reversal of its first answer
    beside the new one), and the unchanged lines read as paid twice: the money the correction added, never posted, was held
    as an overpayment. Each reversal (CLP02 22) undoes one payment, the newest before it that paid the line (with its copy
    on another remittance, _one_payment), never one its own remittance carries: that is the new answer. A reversal with no
    lines on file is read from its total."""
    def paid(p: tuple) -> int:
        ls = lines_of.get(p[5]) or ()
        return sum(x[3] for x in ls if (x[1], x[2]) == (code, svc)) if ls else p[3]
    ps = [p for p in procs_of if p[1] <= day and _same_835_payer(p[4], me)]
    out: dict[str, str] = {}
    for q in sorted((p for p in ps if p[2] == "22" and -paid(p) >= cents - 100), key=lambda p: (p[1], p[0], p[5])):
        before = [p for p in ps if p[2] not in ("22", "4") and p[0] not in (tk, q[0]) and p[1] <= q[1] and p[5] not in out
                  and paid(p) >= cents]
        if before:
            o = max(before, key=lambda p: (p[1], p[0], p[5]))
            out.update({p[5]: q[0] for p in before if p is o or _one_payment(o, p, sent, procs_of)})
    return out


def _held_since(again: dict, names: set, rows: Sequence[tuple], mine: set, lines_of: dict, taken: dict,
                checks_seen: Callable[[str], set], procs_of: Sequence[tuple]) -> int:
    """What of a payment EMA holds under the payer's other payment of the same lines, which the payer recouped since (`again`: {(day of
    service, code): [what it recouped, what this payment paid there]}). EMA's posting of the other payment holds this one as far as EMA has not
    posted the recoupment too, read as balances of the line: what the payer left there (its payments, `procs_of`, less all it took back of
    them), at most this payment's worth, against what EMA holds there of the payer (`names`), this payment's own checks (`mine`) apart but
    for a takeback posted there alone. Never by the day or the number of the takeback's posting: the payer recovers one recoupment over two
    checks or carries it to a later one, a person posts it under another number, and a takeback of another payment of the line, or of
    another service, is its own there (the readers of 23 Dec 2026). What a person posted under a number no 835 carries is read as `paper`
    where it adds money (_claims_unposted), and here where it takes money away. A takeback EMA posted on another line of the claim than the
    one the payer took it from counts here too: what it took there beyond what the payer took of that line."""
    left, took, gone = defaultdict(int), defaultdict(int), defaultdict(lambda: [0, 0])
    for p in procs_of:
        for lk, code, svc, cents in lines_of.get(p[5], ()):
            left[(svc, code)] += max(0, cents)
            gone[(svc, code, p[1])][0] += max(0, -cents)
            for day, c in taken.get(lk, ()):
                gone[(svc, code, str(day or "")[:10])][1] += int(c or 0)
    for (svc, code, _day), by in gone.items():
        cents = max(by)                 # a reversal is among the payer's lines and, within a run, among the ledger's takings: once
        left[(svc, code)] -= cents
        took[(svc, code)] += cents
    filed = set().union(*(checks_seen(p[0]) for p in procs_of))
    held, away, hand = defaultdict(int), defaultdict(int), defaultdict(int)
    for r in rows:
        if (r[2], r[3]) in mine:
            hand[(r[0], r[1], None)] += r[6]        # under this payment's own checks: a takeback, as far as it is more than the payment
        elif r[3] not in names:
            continue
        elif r[7] or (r[2], r[3]) in filed:
            held[(r[0], r[1])] += r[6]
            away[(r[0], r[1])] += max(0, -r[6])
        else:
            hand[(r[0], r[1], r[2])] += r[6]
    for (svc, code, _check), cents in hand.items():
        if cents < 0:
            held[(svc, code)] += cents
            away[(svc, code)] -= cents
    out = sum(max(0, back - max(0, min(left[line], paid) - held[line])) for line, (back, paid) in again.items())
    return max(0, out - sum(max(0, cents - took[line]) for line, cents in away.items() if line not in again))


def _payer_on_the_bill(x: dict, rows: list[tuple], procs: dict, me: tuple, mine: set, checks_other: dict, lo: str,
                       sent: dict | None = None, names: set | frozenset = frozenset(),
                       only: bool = False) -> tuple[dict[str, list], list[tuple], set]:
    """The paying payer on a bill, whole: ({claim id: its answers there, each payment once}, EMA's postings of its money there,
    EMA's checks of those answers). EMA's postings: under the checks of those answers, or under a check no 835 carries or none,
    for the payer's place on the claim or by the payer EMA names under the payment's own number (_payers_posting with `names`
    and `only`), from 30 days before the payment (`lo`)."""
    seen: set = set()
    payer_checks, statuses = set(mine), set()
    copies: set = set()
    counted: dict[str, list] = {}
    for pcn in x["pcns"]:
        for p in procs.get(pcn, ()):
            if p[5] in seen or not _same_835_payer(p[4], me):
                continue
            seen.add(p[5])
            payer_checks |= checks_other.get(p[0], set())     # EMA's postings under either copy are the payer's
            if (pcn, p[1], p[2], p[3]) in copies or any(_one_payment(q, p, sent or {}, procs.get(pcn, ()))
                                                        for qs in counted.values() for q in qs):
                continue            # the same answer for the same money on two remittances (a paper check and its EFT): one payment
            copies.add((pcn, p[1], p[2], p[3]))
            counted.setdefault(pcn, []).append(p)
            statuses.add(p[2])
    wrong_role = _wrong_role(statuses)
    return counted, [r for r in rows if (r[2], r[3]) in payer_checks
                     or (not r[7] and str(r[4] or "")[:10] >= lo and _payers_posting(r, wrong_role, names, only))], payer_checks


def _final_word_gap(x: dict, counted: dict[str, list], held_rows: list[tuple], under: int,
                    plbs: Callable[[str], list] | None = None, bill: str | None = None) -> tuple[int, int]:
    """How much of this payment's difference on a bill EMA still lacks once every answer of the payer on the bill is counted
    (C02 of the review of 2026-12-01): the payer's final word (what all its processings of the bill's claim ids paid, a
    reversal counting negative: `counted`) against what EMA holds from that payer on the bill's EMA claims (`held_rows`;
    both of _payer_on_the_bill), no more than this payment's own difference (what it paid on the bill less what EMA posted
    under its checks).
    Used where the payer's later word lowered what the payment left, or the payment took money back: there EMA's postings
    under this one check say nothing on their own. Less what a payer's PLB credit gave back of a takeback EMA posted twice
    (_credit_given_back, with `plbs` and the `bill`). Returns (the gap, what such a credit explained of it: 'credited')."""
    answers = [p for ps in counted.values() for p in ps]
    final, held = sum(p[3] for p in answers), sum(r[6] for r in held_rows)
    gap = max(0, min(x["paid"] - under, final - held))
    if gap <= 100 or not plbs or not bill:
        return gap, 0
    given = _credit_given_back(answers, held_rows, plbs, bill)
    left = max(0, min(x["paid"] - under, final - held - given))
    return left, gap - left


def _gone_back_before(ps: list[tuple], lines_of: dict) -> int:
    """What of a claim's payment had gone back to the payer before it reversed the claim (the hand read of 29 Dec 2026: a
    supplement paid $321, a person took $58 out of EMA, and months later the supplement reversed the claim for $263 and paid
    $263 again). A reversal (CLP02 22) undoes the payment as the payer then holds it. One that takes back less than the one
    payment standing on the claim, with the claim paid again after it, says the payer held only that much as paid by then: the
    rest had gone back to it before, on no remittance on file (a refund, say). A reversal that names services is read on those
    alone (one it leaves out was never reversed); one that names none only where the payment has a single paid service. 0
    where several payments stand, or nothing is paid again. `ps`: the payer's answers of one claim id, each payment once
    (_claims_unposted's processings); cents."""
    gone, stand = 0, []
    ps = sorted(ps, key=lambda p: (p[1], p[2] != "22", p[0], p[5]))         # on a remittance, the reversal comes before the new answer
    for i, p in enumerate(ps):
        if p[2] != "22":
            stand += [p] if p[3] > 0 else []
            continue
        if p[3] >= 0:
            continue
        whole = next((q for q in stand if abs(q[3] + p[3]) <= 100), None)
        if whole is not None:
            stand.remove(whole)         # an ordinary reversal, of all the payment
            continue
        if len(stand) != 1 or not any(q[2] != "22" and q[3] > 0 for q in ps[i + 1:]):
            return 0
        was: dict[tuple, int] = defaultdict(int)
        back: dict[tuple, int] = defaultdict(int)
        paid = stand.pop()
        for ck, into in ((paid[5], was), (p[5], back)):
            for _lk, code, svc, cents in lines_of.get(ck, ()):
                if cents and (cents > 0) == (into is was):
                    into[(code, svc)] += abs(cents)
        if not back and len(was) > 1:
            return 0                    # which of the services it reversed, it does not say
        part = sum(was.get(k, 0) for k in back) - sum(back.values()) if back else paid[3] + p[3]
        if part <= 100:
            return 0                    # it reversed some of the services whole: the others were never reversed
        gone += part
    return gone


def _holds_the_newest_answer(counted: dict[str, list], held_rows: list[tuple], lines_of: dict) -> bool:
    """Whether EMA holds of the payer's money on a bill exactly what the payer's newest answer pays (within $1), where the
    payer had some of an earlier payment back before it reversed the claim (_gone_back_before): then nothing is left to
    post, whatever EMA lacks of that earlier payment. `counted`, `held_rows`: _payer_on_the_bill's."""
    gone = sum(_gone_back_before(ps, lines_of) for ps in counted.values())
    return gone > 100 and abs(sum(p[3] for ps in counted.values() for p in ps) - gone - sum(r[6] for r in held_rows)) <= 100


def _out_twice(x: dict, rows: list[tuple], mine: set, payer_checks: set, gap: int) -> dict | None:
    """The same money taken out of EMA twice (the hand read of 29 Dec 2026: the item said to post a payment line by line that
    EMA had posted whole): EMA posted the payment on the claim in full under its own check (`mine`), a person took money out
    there, and EMA also posted the payer's own takeback, under another check of the payer's (`payer_checks`). By the payer's
    final word EMA lacks `gap`, and it is the person's entry that has to be reversed. Returns {'undone': [[day, code,
    cents]] (the entries under the payment's check, the newest first), 'undone_cents', 'own_back_on' (the day EMA posted the
    payer's own takeback)}, else None (the payment itself took money back, or its postings do not add up so)."""
    own = [r for r in rows if (r[2], r[3]) in mine]
    minus = [r for r in own if r[6] < 0]
    theirs = [str(r[4] or "")[:10] for r in rows if r[6] < 0 and (r[2], r[3]) in payer_checks - mine]
    cents = -sum(r[6] for r in minus)
    if x["took"] or not theirs or abs(sum(r[6] for r in own if r[6] > 0) - x["paid"]) > 100 or cents < gap - 100:
        return None
    return {"undone": [[str(r[4] or "")[:10], str(r[1] or ""), -int(r[6])] for r in sorted(
        minus, key=lambda r: (str(r[4] or "")[:10], r[6]), reverse=True)][:4], "undone_cents": int(cents), "own_back_on": max(theirs)}


def _wrong_role(statuses: set) -> set:
    """The place on a claim EMA's postings of a payer cannot be in, from the claim statuses (CLP02) of its answers there:
    a payer that answered only as a later payer never posts as the claim's first payer, nor the reverse."""
    later, first = bool(statuses & LATER_PAYER_STATUSES), bool(statuses & FIRST_PAYER_STATUSES)
    return {"primary"} if later and not first else {"secondary"} if first and not later else set()


def _payers_posting(r: tuple, wrong_role: set, names: set | frozenset = frozenset(), only: bool = False) -> bool:
    """Whether EMA's posting `r` (_claims_unposted's rows) is the paying payer's, where no check of its 835s holds it. One
    by a payer EMA names under the payment's own number (`names`) is, whatever its place on the claim (the review of 11
    Dec 2026: a supplement's 835 said it paid first while EMA files it as the claim's second payer, and its own postings
    under its paper number were left out). Another payer's is only in the place the 835s name (never `wrong_role`), and
    never with `only`: EMA holds only $0 rows under the payment's own number, and the payer they name is the one whose
    postings can be the payment's (as _posted_elsewhere reads it)."""
    if names and r[3] in names:
        return True
    return not only and (r[5] or "") not in wrong_role


def _unfiled_reversals(procs_b: list[tuple], tk: str, me: tuple, rows: list[tuple], lines_of: dict, checks_other: dict,
                       wrong_role: set) -> tuple[set, set, list, dict]:
    """The payer's reversals on a bill that undid a payment no 835 on file carries (the judge read of 11 Dec 2026: a
    supplement paid the second unit of a code on paper, EMA posted it with no 835, then the supplement's 835 reversed that
    payment; C4 took the reversal from the supplement's earlier payment of the whole claim, and listed less than a person
    had backed out of it). A reversal (CLP02 22) of the payer on another remittance is such a one when no earlier answer
    of the payer on the bill paid what it takes back (its original is not on file) and EMA holds that other payment: on each
    line the reversal takes money from, a posting from the payer's place on the claim under a check no 835 carries, of
    the amount taken back, dated no later than 30 days after the reversal. That payment and its reversal are no word on
    this payment: the reversal is left out of the payer's answers, and EMA's posting of that payment out of EMA's side,
    with EMA's posting of the reversal where it holds one (under the reversal's own check, or a negative posting of the
    amount with no 835 behind it, on or after the payment's; else, the review of 11 Dec 2026, a negative posting of the
    amount by the same EMA payer under any other check, this payment's own included, from the day the reversal came to
    30 days after it, the nearest first: EMA filed the reversal under the wrong check, and a person's back-out is not
    read as it). A reversal of this very payment, or whose other payment EMA does not hold so, is read as before. One whose
    original is another payment's 835 on file is read the same way when EMA posted that 835's money under a number no 835
    carries (the review of 11 Dec 2026: read as before, EMA's posting of it stood for this payment's money posted
    elsewhere, its reversal did not, and a person's back-out of this payment read smaller): that 835's answer is set aside
    with its reversal, and the facts name it ('on_file').
    `procs_b`: the payer's processings of the bill's claim ids (payment, day, status, paid, payer, claim key); `rows`:
    EMA's postings on the bill (_claims_unposted's rows). Returns (the reversals' claim keys, the indexes of those
    postings in `rows`, the facts for the item's evidence, {the reversals' payments: [their day, what they took back that
    EMA did not post under their own numbers]}: the remittances whose difference in EMA is, to that amount, that other
    payment's story too)."""
    mine = sorted((p for p in procs_b if _same_835_payer(p[4], me)), key=lambda p: (p[1], p[0], p[5]))
    originals = [p for p in mine if p[2] != "22" and p[3] > 0]
    used: set = set()
    skip: set = set()
    drop: set = set()
    facts: list = []
    pays: dict = {}
    for p in mine:
        if p[2] != "22" or p[3] >= 0 or p[0] == tk or p[5] in skip:
            continue
        o = next((q for q in originals if q[5] not in used and q[1] <= p[1] and abs(q[3] + p[3]) <= 100), None)
        if o is not None:
            used.add(o[5])
            if o[0] == tk:
                continue                # it undid this very payment: the payer's word on it, as before
            # its original is another payment's 835 on file: an ordinary reversal, unless EMA holds that payment under a
            # number no 835 carries (below). Then the pair is another payment's story on both sides, the original too (the
            # review of 11 Dec 2026: read as before, EMA's posting of it counted as this payment's money posted elsewhere
            # while its reversal did not, and hid what a person had backed out of this one)
        theirs = checks_other.get(p[0], set())
        late = _add(p[1], 30) or "~"
        took: list = []
        ok = False
        for _lk, code, svc, lp in lines_of.get(p[5], ()):
            if lp >= 0:
                continue
            taken = drop | set(took)
            paid_i = next((i for i, r in enumerate(rows) if i not in taken and not r[7] and r[2] and (r[0], r[1]) == (svc, code)
                           and r[6] > 0 and abs(r[6] + lp) <= 100 and (r[5] or "") not in wrong_role
                           and str(r[4] or "")[:10] <= late), None)
            if paid_i is None:
                ok = False
                break
            ok = True
            took.append(paid_i)
            on = str(rows[paid_i][4] or "")[:10]
            back_i = next((i for i, r in enumerate(rows) if i not in taken and i != paid_i and (r[0], r[1]) == (svc, code)
                           and r[6] < 0 and abs(r[6] - lp) <= 100
                           and ((r[2], r[3]) in theirs or (not r[7] and str(r[4] or "")[:10] >= on))), None)
            if back_i is None:
                # EMA filed the reversal under another check of the payer (this payment's own, say): the same EMA payer's
                # negative posting of the amount on the line, from the day the reversal came to 30 days after, the nearest
                # first. Later than that, it is a person's back-out, never the reversal (the review of 11 Dec 2026)
                came = str(p[1])[:10]
                back_i = min((i for i, r in enumerate(rows) if i not in taken and i != paid_i and (r[0], r[1]) == (svc, code)
                              and r[6] < 0 and abs(r[6] - lp) <= 100 and r[3] == rows[paid_i][3] and r[2]
                              and came <= str(r[4] or "")[:10] <= late),
                             key=lambda i: (str(rows[i][4] or "")[:10], i), default=None)
            if back_i is not None:
                took.append(back_i)
        if not ok:
            continue
        skip.add(p[5])
        drop |= set(took)
        # what of the reversal EMA did not post under its own remittance's number: only that reads as EMA holding more than
        # that remittance paid, the other payment's story. What EMA posted of it there matches the remittance, so what else
        # EMA holds under that number is no part of this story (the review of 12 Dec 2026: this payment's money filed there)
        there = -sum(rows[i][6] for i in took if rows[i][6] < 0 and (rows[i][2], rows[i][3]) in theirs)
        pays.setdefault(p[0], [str(p[1])[:10], 0])[1] += max(0, -int(p[3]) - there)
        paid_rows = [rows[i] for i in took if rows[i][6] > 0]
        fact = {"date": str(p[1])[:10], "cents": -int(p[3]), "codes": sorted({str(r[1]) for r in paid_rows if r[1]}),
                "posted": min(str(r[4] or "")[:10] for r in paid_rows), "reversal_posted": len(took) > len(paid_rows)}
        if o is not None:
            skip.add(o[5])
            fact["on_file"] = str(o[1])[:10]     # the original's own 835, which EMA posted under another number
        facts.append(fact)
    return skip, drop, facts, pays


def _credit_given_back(counted: list[tuple], held_rows: list[tuple], plbs: Callable[[str], list], bill: str) -> int:
    """C4 (the judge read of 11 Dec 2026: three payments listed to post that such a posting in EMA explained): what
    of EMA's shortfall against the payer's final word on a bill is a takeback EMA posted twice where the payer gave one
    back. On a remittance of the payer that took money back from the bill (its claims' net there below $0), a PLB credit
    (a negative amount) naming that bill alone gave the money back on the same remittance, so no cash moved: the refund
    the practice had sent, applied, or the takeback deferred, to be recovered later. EMA posts the claim's takeback and
    not the credit, beside the refund or the later recovery: the claim then shows less paid than the payer's word, with
    no cash missing. Such a credit counts only with its other side on file (EMA's negative postings from the payer on the
    bill, on one day after the payer's first answer there and before that remittance, coming to the credit: the refund; or
    a later remittance of the payer taking the same amount back with a PLB naming the bill: the recovery), and never
    beyond what EMA took back above the payer's own takebacks on the bill. `counted`: the payer's processings of the
    bill's claims (payment, day, status, paid, payer, claim key); `held_rows`: EMA's postings from the payer on the bill
    (_claims_unposted's rows); `plbs(payment)`: its PLB amounts with the bills each names, [(cents, bills)]. Cents."""
    net: dict[str, int] = defaultdict(int)
    day_of: dict[str, str] = {}
    for p in counted:
        net[p[0]] += int(p[3] or 0)
        day_of[p[0]] = str(p[1] or "")[:10]
    took = sum(-v for v in net.values() if v < 0)               # the payer's own takebacks on the bill
    excess = -sum(r[6] for r in held_rows if r[6] < 0) - took     # what EMA took back beyond them
    if excess <= 100:
        return 0

    def named(tk: str, credit: bool) -> int:
        return sum(abs(c) for c, bills in plbs(tk) if bills == {bill} and ((c < 0) if credit else (c > 0)))
    neg_on: dict[str, int] = defaultdict(int)                   # EMA's negative postings on the bill, by day
    for r in held_rows:
        if r[6] < 0:
            neg_on[str(r[4] or "")[:10]] -= r[6]
    first = min(day_of.values() or [""])                       # the payer's first answer on the bill
    given = 0
    for tk, v in net.items():
        give = min(-v, named(tk, True)) if v < 0 else 0
        if give <= 100:
            continue
        day = day_of.get(tk) or ""
        refund = any(first <= d < day and abs(c - give) <= 100 for d, c in neg_on.items())
        if refund or any(t2 != tk and (day_of.get(t2) or "") > day and abs(named(t2, False) - give) <= 100 for t2 in net):
            given += give           # the refund applied, or the deferred takeback recovered later
    return min(given, excess)


def _backed_out(rows: list[tuple], mine: set, kept: int, left: int, balance: int) -> tuple[int, str]:
    """C04 of the review of 2026-12-01: a payment EMA posted in full under its own check and a person then took back, in part
    or whole, under the same check, with EMA's claim left with nothing open to pay: the money a person decided was paid too
    much. Returns (cents, the day of the newest backing out) for what of `left` posting again would put in credit."""
    own = [r for r in rows if (r[2], r[3]) in mine]
    pos = sum(r[6] for r in own if r[6] > 0)
    neg = -sum(r[6] for r in own if r[6] < 0)
    if neg <= 100 or pos < kept - 100:
        return 0, ""
    over = min(left, neg) - max(0, balance)
    if over <= 100:
        return 0, ""
    return over, max(str(r[4] or "")[:10] for r in own if r[6] < 0)


def _person_back_out(rows: list[tuple], mine: set, kept: int, missing: int) -> dict | None:
    """The judge read of 11 Dec 2026 (payments read "EMA posted less than the remittance paid: find which claims are
    missing", whose one missing claim a person had reversed in EMA): what EMA lacks of a payment on a bill is a person's
    back-out when EMA posted the payment's money there in full under the payment's own check and later took at least that
    much back under that same check, while no 835 of the payer took any of it back (the caller's test: the payer kept all
    it paid there). The rules cannot tell a refund the practice sent from a reversal made by mistake: the item asks.
    Returns {'posted_on', 'posted_cents', 'backed_out_on', 'backed_out_cents'} (EMA's first posting under the check, what
    it put in, its newest takeback there and all it took back), else None."""
    own = [r for r in rows if (r[2], r[3]) in mine]
    pos = [r for r in own if r[6] > 0]
    neg = [r for r in own if r[6] < 0]
    put_in, took = sum(r[6] for r in pos), -sum(r[6] for r in neg)
    if not pos or not neg or put_in < kept - 100 or took < missing - 100:
        return None
    return {"posted_on": min(str(r[4] or "")[:10] for r in pos), "posted_cents": int(put_in),
            "backed_out_on": max(str(r[4] or "")[:10] for r in neg), "backed_out_cents": int(took)}


def _first_answer(x: dict, procs: dict, me: tuple) -> dict | None:
    """For a payment that answered a bill only as a later payer (CLP02 2, 3, 20 or 21): the first payer's newest answer
    of the bill's claims on file (another payer's, CLP02 1 or 19), {'payer', 'date', 'claim_key'}: what a request to the
    later payer to reprocess goes with. None otherwise."""
    if not (x["statuses"] & LATER_PAYER_STATUSES) or x["statuses"] & FIRST_PAYER_STATUSES:
        return None
    ans = [p for pcn in sorted(x["pcns"]) for p in procs.get(pcn, ())
           if p[2] in FIRST_PAYER_STATUSES and not _same_835_payer(p[4], me)]
    if not ans:
        return None
    p = max(ans, key=lambda q: (q[1], q[0], q[5]))
    return {"payer": str(p[4][1] or p[4][0] or ""), "date": str(p[1])[:10], "claim_key": p[5]}


def _missing_claim(x: dict, cents: int, how: str, back: dict | None = None, first: dict | None = None) -> dict:
    """One bill whose money from a payment EMA lacks (K8), as the item names it for the biller (the judge read of 11 Dec
    2026: a check of many claims read "find which claims are missing" while one claim was): the claim id, the first date of
    service and the codes of the payment's lines there, the cents, and how: 'backed_out' (_person_back_out, with its
    facts), 'no_ema_claim' (no EMA claim on file for the bill; 'voided' once _voided_charges finds EMA voided the charge)
    or 'short' (EMA holds less of it than the payer kept); or a bill EMA holds more of under the payment's own checks than
    the payment left there, 'over' (K8's 'over_claims', where the named claims' money may sit). With `first`, the first
    payer's newest answer (_first_answer) for a later payer's payment."""
    items = sorted(x.get("items") or ())
    m = {"claim": min(x["pcns"]) if x.get("pcns") else None, "svc": min((sv for _c, sv in items if sv), default=None),
         "codes": sorted({c for c, _sv in items if c}), "cents": int(cents), "how": how}
    if back:
        m.update(back)
    if first:
        m["first_payer"] = dict(first)
    return m


def _off_the_bills(told: dict[str, tuple[int, int]], cents: int) -> dict[str, tuple[int, int]]:
    """_claims_unposted's 'bills' with `cents` of what is missing explained after all, the claims missing most first: {bill:
    (missing, explained)}, each bill's sum as it was."""
    out = dict(told)
    for b in sorted(told, key=lambda b: (-told[b][0], b)):
        cut = min(out[b][0], cents)
        out[b] = (out[b][0] - cut, out[b][1] + cut)
        cents -= cut
    return out


def _takebacks_used_once(conn: sqlite3.Connection, out: dict[str, dict], leans: list[dict], judge: Callable) -> None:
    """K2 (the release review of 22 Dec 2026): a takeback EMA has not posted explains money once. The payer paid a claim
    (EMA posted it), took it back on a remittance that pays other claims too, and paid it again on a third one; EMA posted
    neither of the two. EMA's posting of the first payment holds the last one, as long as the takeback is not posted. But
    the same takeback already comes off its own remittance's other payments (one remittance is one deposit: its item is
    never more than its own difference). $165 explained both, and the last payment was on no list. What the takeback's
    remittance leaves out of its own payments for it is therefore missing on the last payment after all.
    `leans`: the claims read that way ({'tk', 'bill', 'day', 'held' (what EMA holds of the payments taken back), 'lean' (what
    of the last payment that explained), 'by' (the takebacks' remittances), 'x', 'named' (the claim as the item names it
    already, or None)}). A remittance's takebacks no payment rests on come off its own payments first: EMA holds money
    there the payer has back. `judge` reads the takebacks' remittances nobody asked for: [(transaction key, day)] ->
    _claims_unposted's results. `out` is changed in place; 'lent' names what to post first: [{'claim', 'cents' (what EMA
    holds of the payment taken back, at most what it has not posted of the takeback), 'date', 'trace_tail'}]."""
    rests: dict[str, set] = defaultdict(set)            # a takeback's remittance -> the bills a later payment rests on it for
    for ln in leans:
        for q in ln["by"]:
            rests[q].add(ln["bill"])
    of = {q: (str(on or "")[:10], trace) for q in sorted(rests) for on, trace in conn.execute(
        "SELECT payment_date, trace_number FROM transactions WHERE transaction_key = ?", (q,))}
    others = judge([(q, of[q][0]) for q in sorted(of) if q not in out]) if set(of) - set(out) else {}
    room: dict[str, int] = {}                           # a takeback's remittance -> what of its own payments its item leaves out
    for ln in sorted(leans, key=lambda v: (v["day"], v["tk"], v["bill"])):
        held, used = ln["held"], []
        for q in ln["by"]:
            r = out.get(q) or others.get(q)
            if not r:
                continue
            took = r["untaken"]
            if q not in room:
                room[q] = max(0, min(sum(took.values()), r["missing"]) - sum(c for b, c in took.items() if b not in rests[q]))
            use = min(room[q], took.get(ln["bill"], 0), held)
            if use > 0:
                room[q] -= use
                held -= use
                used.append(q)
        back = ln["lean"] - min(ln["lean"], held)
        res, m = out[ln["tk"]], ln["named"]
        if not used or back <= (100 if m is None else 0):
            continue
        ms = res.setdefault("missing_claims", [])
        if m is not None and any(m is y for y in ms):
            m["cents"] += back
        else:
            ms.append(_missing_claim(ln["x"], back, "short"))
            res["claims_missing"] += 1
        ms.sort(key=lambda y: (-y["cents"], y.get("claim") or ""))
        res["missing"] += back
        res["copy"] -= back
        on, told = res["bills"].get(ln["bill"], (0, 0))
        res["bills"][ln["bill"]] = (on + back, max(0, told - back))
        res.setdefault("lent", []).extend({"claim": min(ln["x"]["pcns"]), "date": of[q][0], "trace_tail": _tail(of[q][1]),
                                           "cents": min(ln["held"], int((out.get(q) or others[q])["untaken"][ln["bill"]]))} for q in used)


def _voided_charges(conn: sqlite3.Connection, out: dict[str, dict], own: dict, lines_of: dict, procs: dict, who: dict) -> None:
    """The judge read of 11 Dec 2026: a check of many claims EMA posted to the cent but for one claim, whose claim id no EMA
    report holds, so K8 found no EMA claim for it ('no_ema_claim') and the item said "find which claims are missing and
    post them". EMA had charged that patient's service of the day and then voided the charge: there was nothing in EMA to
    post the money to, and the work is a decision (reinstate the charge and post, or refund). A missing claim with no EMA
    claim on file is marked 'voided', in place, when every service the payment paid on it (its date and code) is on EMA's
    lines of that patient (the 835's name as EMA's name key reads it; never the ASC's facility claim) and every such line
    is voided (status class 'void'). A line still standing, or a service EMA does not hold, leaves the claim as it was.
    The facts it gains: 'ema_claim' (the voided charge's EMA claim number), 'charged_on' and 'last_posted' (the line's
    first charge posting and its last posting), and 'others' (what other payers paid on the claim on file, net of their
    reversals: [{'payer', 'date', 'cents'}], the date their newest payment's), since one decision settles every payment of
    the service. `out`: _claims_unposted's results; the rest its maps."""
    want = [(tk, m) for tk, res in out.items() for m in res.get("missing_claims") or ()
            if m.get("how") == "no_ema_claim" and m.get("claim")]
    if not want or not _table(conn, "ema_lines"):
        return
    er.register_functions(conn, create=False)       # rw_name_key, whoever calls (detection and the self-audit alike)
    cks: dict[tuple, list] = {}                     # (payment, claim) -> the payment's claim keys on that bill
    pcns_of: dict[tuple, set] = {}
    for tk, m in want:
        b = _bill(m["claim"])
        mine = [(ck, pcn) for ck, pcn, _st, _p in own.get(tk, ()) if pcn and _bill(pcn) == b]
        cks[(tk, m["claim"])] = [ck for ck, _pcn in mine]
        pcns_of[(tk, m["claim"])] = {pcn for _ck, pcn in mine}
    names: dict[str, set] = defaultdict(set)
    for part in _chunks(sorted({ck for v in cks.values() for ck in v})):
        _temp(conn, "ec_vn", ["ck TEXT PRIMARY KEY"], [(k,) for k in part])
        for ck, nk, cnk in conn.execute("""SELECT claim_key, rw_name_key(patient_last, patient_first),
                                                  CASE WHEN corrected_patient_last IS NOT NULL OR corrected_patient_first IS NOT NULL
                                                       THEN rw_name_key(COALESCE(corrected_patient_last, patient_last),
                                                                        COALESCE(corrected_patient_first, patient_first)) END
                                           FROM claims WHERE claim_key IN (SELECT ck FROM temp.ec_vn)"""):
            names[ck] |= {int(n) for n in (nk, cnk) if n is not None}
        _drop(conn, "ec_vn")
    need: dict[tuple, set] = {}                     # (payment, claim) -> (date, code) of each service it paid there
    keys: set = set()
    for key, ckl in cks.items():
        need[key] = {(str(svc), str(code)) for ck in ckl for _lk, code, svc, lp in lines_of.get(ck, ()) if lp > 0 and code and svc}
        for ck in ckl:
            keys |= {(n, svc, code) for n in names.get(ck, ()) for svc, code in need[key]}
    if not keys:
        return
    held: dict[tuple, list] = defaultdict(list)
    _temp(conn, "ec_vk", ["nk INTEGER", "svc TEXT", "cpt TEXT"], sorted(keys), ["nk, svc, cpt"])
    for nk, svc, cpt, lk, cls, first, last in conn.execute(
            """SELECT l.name_key, l.svc, l.cpt, l.link, COALESCE(l.status_class, ''), l.first_charge_posted, l.last_posted
               FROM ema_lines l JOIN temp.ec_vk k ON k.nk = l.name_key AND k.svc = l.svc AND k.cpt = l.cpt
               WHERE COALESCE(l.facility, 0) = 0"""):
        held[(int(nk), svc, cpt)].append((lk, cls, first, last))
    _drop(conn, "ec_vk")
    for tk, m in want:
        key = (tk, m["claim"])
        ns = sorted({n for ck in cks[key] for n in names.get(ck, ())})
        found = [[h for n in ns for h in held.get((n, svc, code), [])] for svc, code in sorted(need.get(key) or ())]
        if not ns or not found or not all(found) or any(h[1] != "void" for f_ in found for h in f_):
            continue                    # a service EMA does not hold, or holds on a charge still standing
        every = [h for f_ in found for h in f_]
        me = who.get(tk) or (None, None)
        net: dict[str, list] = {}       # another payer's name -> [its net cents, its newest paying day]
        for pcn in sorted(pcns_of[key]):
            for p in procs.get(pcn, ()):
                if p[0] == tk or _same_835_payer(p[4], me):
                    continue
                v = net.setdefault(str(p[4][1] or p[4][0] or ""), [0, ""])
                v[0] += int(p[3] or 0)
                if int(p[3] or 0) > 0:
                    v[1] = max(v[1], str(p[1] or "")[:10])
        m.update(how="voided", ema_claim=min(h[0] for h in every),
                 charged_on=min((h[2] for h in every if h[2]), default=None),
                 last_posted=max((h[3] for h in every if h[3]), default=None),
                 others=[{"payer": n, "date": v[1], "cents": v[0]} for n, v in sorted(net.items(), key=lambda kv: (kv[1][1], kv[0]))
                         if v[0] > 100])


def _patient_shares(conn: sqlite3.Connection, cks: Iterable[str]) -> dict[str, int]:
    """{claim key: cents}: what these 835 answers put on the patient (their PR adjustments, at the claim and on its lines)."""
    out: dict[str, int] = {}
    for part in _chunks(sorted({k for k in cks if k})):
        _temp(conn, "ec_ps", ["ck TEXT PRIMARY KEY"], [(k,) for k in part])
        for ck, cents in conn.execute("""SELECT claim_key, SUM(COALESCE(amount_cents, 0)) FROM adjustments
                                         WHERE claim_key IN (SELECT ck FROM temp.ec_ps) AND upper(COALESCE(group_code, '')) = 'PR'
                                         GROUP BY claim_key"""):
            out[ck] = int(cents or 0)
        _drop(conn, "ec_ps")
    return out


def _overpaid(res: dict, cents: int, on: str, how: str, bill: str) -> None:
    """Count money a payment's claims show paid too much (paid twice, or backed out by a person) on its judgement, and the
    claim it is on: one payment can pay the members of several plans, and the claim says which plan's money it is."""
    res["overpaid"] += cents
    res["overpaid_bills"][bill] = res["overpaid_bills"].get(bill, 0) + cents
    res["overpaid_on"] = max(res["overpaid_on"], str(on or "")[:10])
    if how not in res["overpaid_how"]:
        res["overpaid_how"].append(how)


def _plb_named_claims(conn: sqlite3.Connection, refs: Iterable[str]) -> dict[str, set]:
    """{PLB reference: the claim ids on file it names}: the reference itself, a claim id inside it, or a word of six
    characters or more that is a claim id or a payer's claim number on file. A reference naming nothing on file maps to an
    empty set."""
    out: dict[str, set] = {}
    want: dict[str, set] = {}
    for ref in {str(r or "").strip() for r in refs}:
        up = ref.upper()
        words = {w for w in re.split(r"[^0-9A-Za-z]+", ref) if len(w) >= 6}
        want[ref] = ({ref, up} | set(_CLAIM_ID_TEXT.findall(up)) | words | {w.upper() for w in words}) - {""}
        out[ref] = set()
    every = sorted({w for ws in want.values() for w in ws})
    by_word: dict[str, set] = defaultdict(set)
    for part in _chunks(every):
        _temp(conn, "ec_pn", ["w TEXT PRIMARY KEY"], [(x,) for x in part])
        for pcn, icn in conn.execute("""SELECT patient_control_number, payer_claim_control_number FROM claims
                                        WHERE patient_control_number IN (SELECT w FROM temp.ec_pn)
                                           OR payer_claim_control_number IN (SELECT w FROM temp.ec_pn)"""):
            for w in (pcn, icn):
                if w and pcn:
                    by_word[str(w)].add(pcn)
        _drop(conn, "ec_pn")
    for ref, ws in want.items():
        for w in ws:
            out[ref] |= by_word.get(w, set())
    return out


def _own_offsets(conn: sqlite3.Connection, tks: Iterable[str], own: dict, lines_of: dict) -> dict[str, dict]:
    """Sweep fix 2, P4 (d63b9851): money a remittance added to its own claims' lines and took back on the same remittance.
    A payment's positive PLB amounts of a recovery reason (OFFSET_PLB: WO, 72, FB...) that the negative CAS amounts of its
    own paid lines match to $1 (never a reversal's: its negative CAS undoes an earlier answer), or whose reference names one
    of its own claims, when no reference names another claim on file (then it is a recoupment of that claim, on that
    claim's side): the payer added the money and kept it in the same breath, so EMA's posting of the deposit is the whole
    payment. Only while the payment is the payer's last word on a bill: _claims_unposted drops a bill the payer answered
    again since (a reversal, a new answer). Returns {transaction key: {'cents': the PLB amounts, 'plb': [(reason, cents)],
    'by_bill': {bill: cents taken back on that bill}, 'cas': [(code, date, 'GRP-RC', cents, bill)], 'by': 'cas' or 'name'}}."""
    out: dict[str, dict] = {}
    keys = sorted({t for t in tks if t})
    if not keys or not _table(conn, "plb") or not _table(conn, "adjustments"):
        return out
    plbs: dict[str, list] = defaultdict(list)
    for part in _chunks(keys):
        _temp(conn, "ec_op", ["tk TEXT PRIMARY KEY"], [(x,) for x in part])
        for tk, rc, ref, cents in conn.execute(f"""SELECT transaction_key, upper(COALESCE(reason_code, '')), reference, amount_cents
                                                   FROM plb WHERE transaction_key IN (SELECT tk FROM temp.ec_op)
                                                     AND upper(COALESCE(reason_code, '')) IN ({','.join("'" + c + "'" for c in sorted(OFFSET_PLB))})
                                                     AND COALESCE(amount_cents, 0) > 0"""):
            plbs[tk].append((rc, str(ref or "").strip(), int(cents)))
        _drop(conn, "ec_op")
    if not plbs:
        return out
    where: dict[str, tuple] = {}                        # line key -> (payment, code, date, bill)
    for tk in plbs:
        for ck, pcn, st, _p in own.get(tk, ()):
            if st == "22":
                continue                # a reversal's negative CAS undoes an earlier answer: no money added
            for lk, code, svc, lp in lines_of.get(ck, ()):
                if lp > 0:              # money is added on a line the payer pays
                    where[lk] = (tk, code, svc, _bill(pcn) or ck)
    # by payment and bill: another payment of the same bill adds and takes back its own money, never this one's
    neg: dict[tuple, list] = defaultdict(list)          # (payment, bill) -> negative CAS rows of the payment's own lines
    for part in _chunks(sorted(where)):
        _temp(conn, "ec_on", ["lk TEXT PRIMARY KEY"], [(x,) for x in part])
        for lk, g, rc, cents in conn.execute("""SELECT line_key, group_code, reason_code, amount_cents FROM adjustments
                                                WHERE line_key IN (SELECT lk FROM temp.ec_on) AND COALESCE(amount_cents, 0) < 0"""):
            pay_tk, code, svc, b = where[lk]
            neg[(pay_tk, b)].append((code, svc, f"{g or ''}-{rc or ''}", -int(cents), b))
        _drop(conn, "ec_on")
    named = _plb_named_claims(conn, [ref for ps in plbs.values() for _rc, ref, _c in ps])
    for tk, ps in plbs.items():
        mine = {pcn for _ck, pcn, _st, _p in own.get(tk, ()) if pcn}
        bills = {_bill(pcn) or ck for ck, pcn, _st, _p in own.get(tk, ())}
        names = set().union(*(named.get(ref, set()) for _rc, ref, _c in ps))
        if names - mine:
            continue                    # a reference names another claim on file: a recoupment of that claim
        x = sum(c for _rc, _ref, c in ps)
        cas = [r for b in sorted(bills) for r in neg.get((tk, b), ())]
        a = sum(r[3] for r in cas)
        by_bill: dict[str, int] = defaultdict(int)
        if cas and abs(a - x) <= 100:
            how = "cas"
            for r in cas:
                by_bill[r[4]] += r[3]
        elif names and names <= mine:
            # the reference names this payment's own claim: what it took back was that claim's money, on that claim
            how, cas = "name", []
            for n in names:
                by_bill[_bill(n) or n] = x
        else:
            continue
        out[tk] = {"cents": x, "plb": [(rc, c) for rc, _ref, c in ps], "by_bill": dict(by_bill), "cas": cas, "by": how}
    return out


def payment_shortfalls(conn: sqlite3.Connection, payments: Sequence[dict], taken: dict | None = None,
                       overs: dict | None = None, own: dict | None = None, bills: dict | None = None) -> dict[str, int]:
    """C4's own claim-by-claim reading (K8, _claims_unposted) of what is still missing from 835 payments EMA holds less of
    than they paid, for the weekly self-audit (selfcheck._by_whole_check), so its money to post agrees with C4's in kind:
    {transaction key: cents}. `payments`: [{'tk', 'paid_on'}]. What the payments' claims explain (taken back since, the
    payer's newer word, a recoupment of another claim, money posted under another number, a payment made twice, the
    payment's own fee) is not missing. A payment with no claims on file is left out: nothing explains it. `overs`, when
    given, receives {transaction key: [cents]}: what each claim EMA holds more of under the payment's checks than the
    payment left there holds beyond it (where a payer's bonus may sit: bonus_on_claims); `own`, when given, {transaction
    key: [cents]}: what of that sits on the lines the payment paid there; `bills`, when given, {transaction key: {bill:
    (what of the shortfall is on it, what its claims explain there)}}."""
    judged = _claims_unposted(conn, [dict(p, diff=1) for p in payments if p.get("tk")], taken)
    if overs is not None:
        for tk, j in judged.items():
            if j.get("over_claims"):
                overs[tk] = [int(o.get("cents") or 0) for o in j["over_claims"]]
    if own is not None:
        for tk, j in judged.items():
            if j.get("own_overs"):
                own[tk] = [int(x or 0) for x in j["own_overs"]]
    if bills is not None:
        bills.update({tk: dict(j.get("bills") or {}) for tk, j in judged.items()})
    return {tk: max(0, int(j.get("missing") or 0)) for tk, j in judged.items()}


def _claims_unposted(conn: sqlite3.Connection, diffs: list[dict], taken: dict | None = None,
                     fees: dict[str, int] | None = None, own_checks: dict[str, dict] | None = None,
                     leave: dict[str, set] | None = None, mates: dict[str, set] | None = None,
                     nets: dict[str, dict] | None = None, skip: set | frozenset = frozenset(),
                     alone: bool = False) -> dict[str, dict]:
    """K8 (the review of 2026-12-01: 18 payments EMA had posted, or nobody had to post, were listed to post): each 835
    payment judged claim by claim, never as one sum. EMA's claims map to bills, so the payment's claims are taken bill by
    bill (the claim id less its submission suffix).
    What the payer finally kept of the payment on a bill: what it paid there, less what the payer's later reversals and
    recoupments naming the claim took of those very lines (`taken`, detection's ledger: {line key: [(day, cents)]}; else
    what the last run's ledger saved, ledger_taken), and no more than the payer's last word on the claim: after a reversal
    of the claim, its new answer's payment; a new answer paying $0 with CO-B13 ('previously paid') at the claim for the
    sum of its lines, that sum. Against it, EMA's postings on the bill's own EMA claims (the map: no conflict, never the
    ASC's facility claim): under the payment's own checks (its trace, or a misnumbered check C1 paired with it) first. What
    is still missing may be posted under a check no 835 carries, 30 days before to 120 days after the payment, for the
    payer's place on the claim (a second payer's payment is never covered by a payment EMA files under the claim's first
    payer, nor the reverse); or the same payer paid the same line again on another 835 (code, date and amount) and EMA
    posted that one: the payment made twice, EMA holding it once, is a possible refund and never money to post, unless
    the other 835 is this very payment sent again (a paper check and the vendor's EFT of it, _one_payment): then EMA holds
    it, paid once ('copy'). A bill
    with no EMA claim on file is missing all it kept. A shortfall no larger than the payment's own fee (`fees`) is the fee.
    A payer's bonus paid as a claim of its own (bonus_claim_sql) is never a claim judged: its money is 'bonus'. Where the
    payer's later word decides, what its PLB credit gave back of a takeback EMA posted twice is 'credited'
    (_credit_given_back): a posting to tidy in EMA, never money to post. A reversal of the payer whose original no 835 on
    file carries (or another payment's 835 EMA posted under such a number, set aside with it), where EMA holds that other
    payment under a number no 835 carries (_unfiled_reversals), is no word on this payment: it and EMA's postings of that
    payment are set aside ('unfiled': their facts, for the item's evidence; 'unfiled_tks': {the remittances of those
    reversals later than this payment: what the reversals took back that EMA did not post there}, an amount never offset
    against it). `own_checks` ({transaction key: {(check, EMA payer): None or bills}}, _shared_numbers), when given, are a
    payment's own checks in place of those the ledger gave its trace: a number other 835s carry too (C1's paired checks
    stay its). One with bills is another payer's check, the payment's own on those bills only.
    `leave` ({transaction key: claim keys}): claims never judged here, as another 835 of the payer carries their money
    (_no_trace_copies); `skip` (claim keys): what one version of a remittance repeats of another under its number is no
    answer of the payer's beside it (_sent_again). `mates` ({transaction key: the 835s of its check, itself too}, NP2): a claim
    two of them paid, each on lines of its own, is read line by line: what EMA holds under the check on a line only the
    other one paid is that one's, at most what it paid there, and a takeback of one is never the other's posting
    (_part_of_check). For such a
    payment the result also says 'held' (what EMA holds of its own claims under the check, its takebacks EMA posted below
    $0), 'any' (whether EMA holds anything of them there), 'owed' ({bill: (what EMA lacks of the payment there, {another
    835 of the check: what it took back there and EMA has not posted})}), 'blind' (what it paid and what it took back on
    claims with no EMA claim on file) and 'beyond' (what EMA holds on its claims under the check beyond what all the check's
    835s paid there), for _whole_check; `nets` ({transaction key: {bill: cents}}, _whole_check's) is what of that comes off
    its money to post ('check_takeback').
    A takeback EMA has not posted explains money once (_takebacks_used_once, K2): where a claim the payer paid, took back
    and paid again reads as held by EMA's posting of the first payment, and the takeback's own remittance leaves out as much
    of its other payments, the last payment is missing after all ('lent': the takebacks its step names). `alone` leaves that
    out (its own reading of a remittance not asked for).
    Returns {transaction key: {'missing', 'kept', 'paid', 'taken_back', 'under_check', 'elsewhere', 'twice', 'fee', 'copy',
    'bonus', 'credited', 'claims', 'claims_missing', 'unfiled' and 'unfiled_tks' where any, 'missing_claims' and
    'over_claims' where any (_missing_claim), 'own_overs' where any (what of the over claims' excess sits on the lines
    the payment paid there: bonus_on_claims), 'bills' ({bill: (what of 'missing' is on it, what its claims explain of the
    rest of the payment's money EMA does not hold there under its checks)}, for the self-audit: payment_shortfalls)}}, in
    cents; nothing for a payment with no claims on file."""
    out: dict[str, dict] = {}
    tks = sorted({d["tk"] for d in diffs if d.get("tk")})
    if not tks:
        return out
    fees = fees if fees is not None else _trace_fees(conn, tks)
    beyond_check = _beyond_the_check(conn, tks)
    ledger = taken                                      # as given: another reading of its own loads what it needs
    leans: list[dict] = []                              # the claims whose money EMA's posting of an earlier payment holds (K2)
    when = {d["tk"]: str(d.get("paid_on") or "")[:10] for d in diffs}
    who: dict[str, tuple] = {}
    day_of: dict[str, str] = {}
    own: dict[str, list] = defaultdict(list)            # payment -> [(claim key, claim id, status, paid)]
    lines_of: dict[str, list] = defaultdict(list)       # claim key -> [(line key, code, date, paid)]
    bonus_of: dict[str, int] = defaultdict(int)         # payment -> its payer's bonus paid as claims of their own
    of_checks = list({id(v): v for v in ((mates or {}).get(tk) for tk in tks) if v}.values())       # each check's 835s, once
    for part in _chunks(sorted(set(tks).union(*of_checks))):
        _temp(conn, "ec_jt", ["tk TEXT PRIMARY KEY"], [(x,) for x in part])
        for tk, pid, pname, on in conn.execute("""SELECT transaction_key, payer_id, payer_name, substr(payment_date, 1, 10)
                                                  FROM transactions WHERE transaction_key IN (SELECT tk FROM temp.ec_jt)"""):
            who[tk] = (pid, pname)
            day_of[tk] = str(on or "")
        for ck, tk, pcn, st, paid, is_bonus in conn.execute(f"""SELECT c.claim_key, c.transaction_key, c.patient_control_number,
                                                                      c.claim_status_code, COALESCE(c.paid_cents, 0), {bonus_claim_sql('c')}
                                                               FROM claims c WHERE c.transaction_key IN (SELECT tk FROM temp.ec_jt)"""):
            if is_bonus:
                bonus_of[tk] += int(paid or 0)      # the payer's bonus, never a claim to post (bonus_claim_sql)
                continue
            if leave and ck in leave.get(tk, ()):
                continue
            own[tk].append((ck, pcn, str(st or "").strip(), int(paid or 0)))
        for lk, ck, code, svc, paid in conn.execute("""SELECT line_key, claim_key, procedure_code,
                                                              substr(COALESCE(service_date, service_period_start), 1, 10),
                                                              COALESCE(paid_cents, 0)
                                                       FROM lines WHERE transaction_key IN (SELECT tk FROM temp.ec_jt)"""):
            lines_of[ck].append((lk, code, svc, int(paid or 0)))
    _drop(conn, "ec_jt")
    # money each payment added to its own lines and took back on the same remittance (P4): never money to post
    own_off = _own_offsets(conn, tks, own, lines_of)
    # the payer's other answers of the same claims (any payment): its last word on each claim, and the lines it paid again
    pcns = sorted({pcn for v in own.values() for _ck, pcn, _st, _p in v if pcn})
    procs: dict[str, list] = defaultdict(list)          # claim id -> [(payment, day, status, paid, (payer id, name), claim key)]
    sent: dict[str, tuple] = {}                         # claim key -> (payer claim number, payment method): _one_payment
    for part in _chunks(pcns):
        _temp(conn, "ec_jp", ["pcn TEXT PRIMARY KEY"], [(x,) for x in part])
        for pcn, tk, day, st, paid, pid, pname, ck, icn, method in conn.execute(
                """SELECT c.patient_control_number, c.transaction_key, substr(t.payment_date, 1, 10), c.claim_status_code,
                          COALESCE(c.paid_cents, 0), t.payer_id, t.payer_name, c.claim_key,
                          trim(COALESCE(c.payer_claim_control_number, '')), upper(trim(COALESCE(t.payment_method, '')))
                   FROM claims c JOIN transactions t ON t.transaction_key = c.transaction_key
                   WHERE c.patient_control_number IN (SELECT pcn FROM temp.ec_jp) AND COALESCE(t.superseded, 0) = 0"""):
            if ck in skip:
                continue
            procs[pcn].append((tk, day or "", str(st or "").strip(), int(paid or 0), (pid, pname), ck))
            sent[ck] = (icn, method)
        _drop(conn, "ec_jp")
    # the PLB amounts of every payment that processed these claims: a credit giving a takeback back on the same remittance,
    # or a recovery taking it later (_credit_given_back). What each reference names is read only when a bill asks (rarely:
    # EMA took back more than the payer did), since each lookup of names is a pass over the claims on the compact store
    plb_raw: dict[str, list] = defaultdict(list)        # payment -> [(reference, cents)]
    pay_tks = sorted({p[0] for v in procs.values() for p in v})
    if pay_tks and _table(conn, "plb"):
        for part in _chunks(pay_tks):
            _temp(conn, "ec_jq", ["tk TEXT PRIMARY KEY"], [(x,) for x in part])
            for t, ref, cents in conn.execute("""SELECT transaction_key, reference, amount_cents FROM plb
                                                 WHERE transaction_key IN (SELECT tk FROM temp.ec_jq)
                                                   AND COALESCE(amount_cents, 0) <> 0"""):
                plb_raw[t].append((str(ref or "").strip(), int(cents)))
            _drop(conn, "ec_jq")
    plb_named: dict[str, list] = {}

    def plbs_of(t: str) -> list:
        """A payment's PLB amounts with the bills each reference names: [(cents, bills)], worked out once."""
        if t not in plb_named:
            got = plb_raw.get(t) or []
            names = _plb_named_claims(conn, [ref for ref, _c in got]) if got else {}
            plb_named[t] = [(c, frozenset(_bill(x) for x in names.get(ref, ()) if x) - {None}) for ref, c in got]
        return plb_named[t]
    other_cks = sorted({p[5] for v in procs.values() for p in v} - {ck for v in own.values() for ck, *_r in v})
    b13: dict[str, int] = {}                            # claim key -> its claim-level B13 ('previously paid') amount
    for part in _chunks(other_cks):
        _temp(conn, "ec_jc", ["ck TEXT PRIMARY KEY"], [(x,) for x in part])
        for lk, ck, code, svc, paid in conn.execute("""SELECT line_key, claim_key, procedure_code,
                                                              substr(COALESCE(service_date, service_period_start), 1, 10),
                                                              COALESCE(paid_cents, 0)
                                                       FROM lines WHERE claim_key IN (SELECT ck FROM temp.ec_jc)"""):
            lines_of[ck].append((lk, code, svc, int(paid or 0)))
        for ck, cents in conn.execute("""SELECT claim_key, SUM(COALESCE(amount_cents, 0)) FROM adjustments
                                         WHERE claim_key IN (SELECT ck FROM temp.ec_jc) AND line_key IS NULL
                                           AND reason_code = 'B13' GROUP BY claim_key"""):
            b13[ck] = int(cents or 0)
        _drop(conn, "ec_jc")
    # what later events took of each of the payments' lines
    if taken is None:
        taken = defaultdict(list)
        if _table(conn, "ledger_taken"):
            keys = sorted({lk for ck in {ck for v in own.values() for ck, *_r in v}.union(other_cks) for lk, *_l in lines_of.get(ck, ())})
            for part in _chunks(keys):
                _temp(conn, "ec_jl", ["lk TEXT PRIMARY KEY"], [(x,) for x in part])
                for lk, cents, on in conn.execute("""SELECT line_key, taken_cents, taken_on FROM ledger_taken
                                                     WHERE line_key IN (SELECT lk FROM temp.ec_jl)"""):
                    taken[lk].append((str(on or "")[:10], int(cents or 0)))
                _drop(conn, "ec_jl")

    def paid_day(t: str) -> str:
        """The day of the remittance with this key ('' when it is not on file)."""
        if t not in day_of:
            got = conn.execute("SELECT substr(payment_date, 1, 10) FROM transactions WHERE transaction_key = ?", (t,)).fetchone()
            day_of[t] = str(got[0] or "") if got else ""
        return day_of[t]

    def taken_after(lk: str, day: str, cents: int) -> int:
        # only what an event after the payment took: a reversal or recoupment the payment itself carries is in its sum
        return min(cents, sum(int(c or 0) for d, c in taken.get(lk, ()) if str(d or "")[:10] > day))

    def last_word(tk: str, pcn: str, day: str, skip: set | frozenset = frozenset()) -> tuple[int | None, str]:
        """What the payer's later answers say the claim is worth, when they say it (None when they say nothing new), and how:
        'reversed' (taken back, or taken back and answered again) or 'b13' (answered again at $0, 'previously paid').
        `skip`: the processings (claim keys) that are no word on this payment (_unfiled_reversals)."""
        mine = who.get(tk) or (None, None)
        later = sorted((p for p in procs.get(pcn, ()) if p[0] != tk and p[1] > day and _same_835_payer(p[4], mine)
                        and p[5] not in skip), key=lambda p: (p[1], p[0], p[5]))
        if not later:
            return None, ""
        answers = [p for p in later if p[2] != "22"]
        if not answers:
            # reversed since, and not answered again: the payer took the claim back
            return 0, "reversed"
        last = answers[-1]
        if any(p[2] == "22" and p[1] <= last[1] for p in later):
            return max(0, last[3]), "reversed"      # reversed, then answered again: the new answer is the payer's word
        sum_lines = sum(x[3] for x in lines_of.get(last[5], ()))
        if last[3] <= 0 and sum_lines > 0 and abs(b13.get(last[5], 0) - sum_lines) <= 100:
            return sum_lines, "b13"     # answered again at $0, 'previously paid' for what its lines now come to
        return None, ""
    # EMA's side: the payments' checks, the bills' EMA claims and their insurance postings
    checks_of: dict[str, set] = defaultdict(set)
    size_of: dict[tuple, tuple] = {}                    # (check, EMA payer) -> (EMA's rows under it, those of $0)
    own_checks = own_checks or {}
    for part in _chunks(tks):
        _temp(conn, "ec_jk", ["tk TEXT PRIMARY KEY"], [(x,) for x in part])
        for chk, payer, tk, pt, n_rows, n_zero in conn.execute(
                """SELECT check_no, payer, trace_key, pair_trace, COALESCE(rows, 0), COALESCE(zero_rows, 0) FROM ema_checks
                   WHERE trace_key IN (SELECT tk FROM temp.ec_jk) OR pair_trace IN (SELECT tk FROM temp.ec_jk)"""):
            for t in {tk, pt} & set(part):
                if t == tk and t != pt and t in own_checks:
                    continue        # a shared number: its own checks are given below
                checks_of[t].add((chk, payer))
                size_of[(chk, payer)] = (int(n_rows or 0), int(n_zero or 0))
        _drop(conn, "ec_jk")
    if any(t in own_checks for t in tks):
        want = sorted({c for t in tks for c in own_checks.get(t) or ()})
        for part in _chunks(want):
            _temp(conn, "ec_jn", ["chk TEXT", "payer TEXT"], part)
            size_of.update({(chk, payer): (int(n or 0), int(z or 0)) for chk, payer, n, z in conn.execute(
                """SELECT e.check_no, e.payer, COALESCE(e.rows, 0), COALESCE(e.zero_rows, 0) FROM ema_checks e
                   JOIN temp.ec_jn j ON j.chk = e.check_no AND j.payer = e.payer""")})
            _drop(conn, "ec_jn")
        for t in tks:
            checks_of[t] |= set(own_checks.get(t) or ())
    bills = sorted({_bill(pcn) for v in own.values() for _ck, pcn, _st, _p in v if pcn} - {None})
    links_of: dict[str, set] = defaultdict(set)
    for part in _chunks(bills):
        _temp(conn, "ec_jb", ["bill TEXT PRIMARY KEY"], [(b,) for b in part])
        for b, lk in conn.execute("""SELECT bill, link FROM ema_link_map WHERE bill IN (SELECT bill FROM temp.ec_jb)
                                     AND COALESCE(conflict, 0) = 0 AND COALESCE(facility, 0) = 0"""):
            links_of[b].add(lk)
        _drop(conn, "ec_jb")
    pays: dict[int, list] = defaultdict(list)           # link -> [(date, code, check, payer, posted, role, cents, in 835, trace)]
    netted: dict[int, set] = defaultdict(set)           # link -> the checks EMA posted money and its takeback under, the same day
    bal_of: dict[int, int] = {}                         # link -> EMA's open balance on its lines
    off_of: dict[int, tuple] = {}                       # link -> (what EMA wrote off there, what the patient paid there)
    for part in _chunks(sorted({lk for v in links_of.values() for lk in v})):
        _temp(conn, "ec_jy", ["link INTEGER PRIMARY KEY"], [(x,) for x in part])
        for row in conn.execute("""SELECT link, svc, cpt, COALESCE(check_no, ''), payer, posted, role, ins_paid,
                                          COALESCE(in_835, 0), trace_key FROM ema_line_payments
                                   WHERE link IN (SELECT link FROM temp.ec_jy) AND COALESCE(ins_paid, 0) <> 0"""):
            pays[row[0]].append(tuple(row[1:]))
        # the rows of $0 where EMA posted a payment and its takeback the same day under one check (_part_of_check)
        for lk, chk, payer in conn.execute("""SELECT link, COALESCE(check_no, ''), payer FROM ema_line_payments
                                              WHERE link IN (SELECT link FROM temp.ec_jy) AND COALESCE(ins_paid, 0) = 0
                                                AND COALESCE(rows, 0) > 1""") if mates else ():
            netted[lk].add((chk, payer))
        # what EMA leaves open on each EMA claim: a payment a person backed out of a claim with nothing open is an overpayment
        for lk, bal, off_, patient in conn.execute(
                """SELECT link, SUM(COALESCE(balance, 0)), SUM(COALESCE(contractual, 0) + COALESCE(noncontractual, 0)),
                          SUM(COALESCE(pat_paid_joined, 0)) FROM ema_lines
                   WHERE link IN (SELECT link FROM temp.ec_jy) GROUP BY link"""):
            bal_of[lk] = int(bal or 0)
            off_of[lk] = (int(off_ or 0), int(patient or 0))
        _drop(conn, "ec_jy")
    # the checks of the other payments that paid these claims (a payment made twice: EMA may hold the other one)
    others = sorted({p[0] for v in procs.values() for p in v} - set(tks))
    checks_other: dict[str, set] = defaultdict(set)
    for part in _chunks(others):
        _temp(conn, "ec_jo", ["tk TEXT PRIMARY KEY"], [(x,) for x in part])
        for chk, payer, tk, pt in conn.execute("""SELECT check_no, payer, trace_key, pair_trace FROM ema_checks
                                                  WHERE trace_key IN (SELECT tk FROM temp.ec_jo)
                                                     OR pair_trace IN (SELECT tk FROM temp.ec_jo)"""):
            for t in {tk, pt} & set(part):
                checks_other[t].add((chk, payer))
        _drop(conn, "ec_jo")

    def checks_seen(t: str) -> set:
        """EMA's checks of a payment, whether it is judged here too or not."""
        return checks_of.get(t) or checks_other.get(t) or set()

    def closed(links: set, cents: int) -> dict:
        """Where EMA leaves less open on a claim than the payment to post brings (the hand read of 29 Dec 2026: a payment
        never posted, its lines closed by a write-off of the same amount): what is open, and what of the write-offs there has
        to come back with the money, or the claim goes into credit. No write-off is named where the patient paid on it: what
        closed it may be theirs."""
        open_ = max(0, sum(bal_of.get(lk, 0) for lk in links))
        if not links or cents - open_ <= 100:
            return {}
        off_, patient = (sum(off_of.get(lk, (0, 0))[i] for lk in links) for i in (0, 1))
        return {"open_cents": open_, **({"off_cents": cents - open_} if off_ >= cents - open_ and not patient else {})}
    # bill -> what each 835 of a check on several did there (NP2), read once: walked again for each of them, one number on 800
    # remittances took 10 seconds (the last review of release 2)
    on_bill: dict[str, list] = defaultdict(list)
    for m in sorted(m for v in of_checks for m in v):
        for ck, pcn, st, paid in own.get(m, ()):
            on_bill[_bill(pcn) or ck].append((m, day_of.get(m, ""), st, paid, who.get(m), ck))

    def seen_by(away: set, pcns: set) -> dict:
        """The payers' answers of these claim ids, the reversals of another payment (`away`, _unfiled_reversals) left out."""
        return {pcn: [p for p in procs.get(pcn, ()) if p[5] not in away] for pcn in pcns} if away else procs
    for tk in tks:
        if not own.get(tk):
            continue
        day = when.get(tk) or ""
        lo, hi = _add(day, -ELSEWHERE_BEFORE) or "", _add(day, ELSEWHERE_AFTER) or "~"
        mine = checks_of.get(tk, set())
        res = {"missing": 0, "kept": 0, "paid": 0, "taken_back": 0, "under_check": 0, "elsewhere": 0, "twice": 0, "fee": 0,
               "copy": 0, "given_back": 0, "uncovered": 0,
               "claims": 0, "claims_missing": 0, "overpaid": 0, "overpaid_on": "", "overpaid_how": [], "overpaid_bills": {},
               "offset_self": 0,
               "bonus": bonus_of.get(tk, 0), "credited": 0, "check_takeback": 0, "held": 0, "any": False, "owed": {},
               "blind": (0, 0), "beyond": 0, "untaken": {}, "seen": 0}
        here: dict[str, list] = defaultdict(list)       # bill -> what this 835 did there, and what the other 835s of its check
        beside: dict[str, list] = defaultdict(list)     # did (NP2, _part_of_check)
        ours = (mates or {}).get(tk) or ()
        for b in {_bill(pcn) or ck for ck, pcn, _st, _paid in own[tk]} if ours else ():
            for p in on_bill[b]:
                if p[0] in ours:
                    (here if p[0] == tk else beside)[b].append(p)
        off = own_off.get(tk)
        cut = dict(off["by_bill"]) if off else {}
        cap = [int(off["cents"]) if off else 0]
        ema_seen: list = []

        def took_back(b: str, cents: int) -> int:
            """What of a bill's missing money the payment's own PLB took back after adding it to the bill's lines (P4): the
            rest is still missing."""
            c = min(max(cents, 0), cut.get(b, 0), cap[0])
            if c > 0:
                cut[b] -= c
                cap[0] -= c
                res["offset_self"] += c
            return cents - c
        def answered_since(pcns: set) -> bool:
            """The payer processed one of the bill's claim ids again after this payment (a reversal, or a new answer; never
            this very payment sent again on another remittance, _one_payment): the payment is no longer its last word on
            the bill, so what it added and took back itself decides nothing there and the bill is judged as before P4 (the
            check of 3 Dec 2026: a reversal of the whole claim takes the add-on back a second time, and that money is
            missing)."""
            me = who.get(tk) or (None, None)
            for pcn in pcns:
                ps = [p for p in procs.get(pcn, ()) if p[5] not in unfiled]
                mine_p = [q for q in ps if q[0] == tk]
                if any(p[0] != tk and p[1] > day and _same_835_payer(p[4], me) and not any(_one_payment(q, p, sent, ps) for q in mine_p)
                       for p in ps):
                    return True
            return False
        # EMA's postings on each bill, and the payer's reversals of payments no 835 on file carries that EMA posted with no
        # 835 (_unfiled_reversals): that payment and its reversal are another payment's story, set aside on both sides
        rows_of: dict[str, list] = {}
        bill_pcns: dict[str, set] = defaultdict(set)
        bill_sts: dict[str, set] = defaultdict(set)
        for ck, pcn, st, _paid in own[tk]:
            b = _bill(pcn) or ck
            bill_sts[b].add(st)
            if pcn:
                bill_pcns[b].add(pcn)
        unfiled: set = set()
        drop_of: dict[str, set] = {}
        for b in bill_sts:
            rows_of[b] = [r for lk in sorted(links_of.get(b) or ()) for r in pays.get(lk, ())]
            if not rows_of[b] or not bill_pcns.get(b):
                continue
            ps_b = [p for pcn in sorted(bill_pcns[b]) for p in procs.get(pcn, ())]
            away, drop, facts, rev_pays = _unfiled_reversals(ps_b, tk, who.get(tk) or (None, None), rows_of[b], lines_of,
                                                             checks_other, _wrong_role(bill_sts[b]))
            if away:
                unfiled |= away
                drop_of[b] = drop
                res.setdefault("unfiled", []).extend(facts)
                # those reversals' remittances, when later than this payment (the reading before took them from it), with what
                # the reversals took back there: what EMA lacks of one (a reversal EMA never posted reads as an over-posting of
                # its remittance) is the other payment's story too, never offset against this one, up to that amount
                # (unposted_remits)
                for t, (d_, c_) in rev_pays.items():
                    if d_ > day:
                        res.setdefault("unfiled_tks", {})
                        res["unfiled_tks"][t] = res["unfiled_tks"].get(t, 0) + int(c_)
        held_at = {c: bs for c, bs in (own_checks.get(tk) or {}).items() if bs is not None}   # N1: another payer's checks
        all_mine = mine
        by_bill: dict[str, dict] = {}
        told: dict[str, tuple[int, int]] = {}       # bill -> (what EMA lacks of the payment there, what its claims explain)
        named: list = []                    # the claims whose money EMA lacks, as the item names them (_missing_claim)
        overs: list = []                    # the claims EMA holds more of under the payment's checks than it left there
        own_overs: list = []                # of that, what sits on the lines the payment paid there
        for ck, pcn, st, paid in own[tk]:
            b = _bill(pcn) or ck
            x = by_bill.setdefault(b, {"paid": 0, "kept": 0, "statuses": set(), "lines": [], "pcns": set(), "word": False,
                                       "items": set(), "kept_all": True, "gave": 0, "took": 0})
            x["paid"] += paid
            x["gave"] += max(0, paid)
            x["took"] += max(0, -paid)
            x["statuses"].add(st)
            if pcn:
                x["pcns"].add(pcn)
            ls = lines_of.get(ck) or []
            kept = paid - sum(lp for *_l, lp in ls)        # any part of the claim's payment its lines do not carry
            for lk, code, svc, lp in ls:
                if lp > 0:
                    # the lines this payment paid (own_overs). Never one it lists at $0: a payer lists the line another
                    # payment paid (a duplicate denied), and that payment's money EMA filed there under this check is never
                    # this payment's own (the review of 11 Dec 2026, its fifth pass)
                    x["items"].add((str(code or ""), str(svc or "")))
                k = lp - taken_after(lk, day, lp) if lp > 0 else lp
                if lp > 0 and k < lp:
                    x["kept_all"] = False   # a later takeback of the payer took part of this line
                kept += k
                if k > 0:
                    x["lines"].append((code, svc, lp, k, pcn, ck))
            word, via = last_word(tk, pcn, day, unfiled) if pcn else (None, "")
            # the payer reversed the claim since: its word is what all its processings add up to, and EMA's postings from the
            # payer in all are checked against it (_final_word_gap), whatever this payment's own lines kept
            x["word"] = x["word"] or via == "reversed"
            if word is not None and word < kept:
                kept = word
                x["kept_all"] = False       # the payer's newer word values the claim lower
            x["kept"] += kept
            res["claims"] += 1
        for b, x in by_bill.items():
            if b in cut and answered_since(x["pcns"]):
                del cut[b]                  # P4's bring-back: a newer answer of the bill by the payer
            kept, net = max(0, x["kept"]), 0
            res["paid"] += x["paid"]
            res["kept"] += kept
            res["taken_back"] += max(0, x["paid"] - kept)
            links = links_of.get(b) or set()
            drop = drop_of.get(b) or set()
            rows = [r for i, r in enumerate(rows_of.get(b) or ()) if i not in drop]
            mine = {c for c in all_mine if c not in held_at or b in held_at[c]} if held_at else all_mine
            # the payer EMA names under the payment's own number: its postings under another number are the payment's payer's,
            # whatever its place on the claim; where EMA holds only $0 rows there, no other payer's can be (_payers_posting).
            # Another payer's check, the payment's own on some bills (N1), lends its name on those bills only: on the others
            # what that payer posted is its own (the release review of 22 Dec 2026)
            names = {py for _c, py in mine if py}
            if held_at:
                # but where EMA holds that payer's own payment on the bill under a number an 835 carries, what it posted there in the
                # payer's name under a number no 835 carries is not that payer's: it is this payment's, filed as the others were.
                # Only one of this payment's own amount there: another is a check of that payer's that no 835 carries
                names |= {py for _c, py in all_mine if py and py not in names
                          and any(r[3] == py and r[7] and r[6] > 0 and (r[2], r[3]) not in mine for r in rows)
                          and any(r[3] == py and not r[7] and abs(r[6] - x["paid"]) <= 100 for r in rows)}
            n_rows, n_zero = (sum(size_of.get(c, (0, 0))[i] for c in mine) for i in (0, 1))
            only = bool(names) and n_rows > 0 and n_rows == n_zero
            under = sum(r[6] for r in rows if (r[2], r[3]) in mine)
            told[b] = (0, max(0, x["paid"] - max(0, under)))        # until the bill proves short, below
            res["seen"] += sum(r[6] for r in rows_of.get(b) or () if (r[2], r[3]) in all_mine)     # for _held_unseen
            part, owed = under, {}
            if (mates or {}).get(tk):
                # NP2: the other 835s of the check may have paid this claim too, on other lines, or taken it back
                part, gave, took, owed, beyond = _part_of_check(x, [r for r in rows if (r[2], r[3]) in mine], lines_of, here[b],
                                                                beside.get(b) or (), any(c in mine for lk in links for c in netted[lk]))
                res["held"] += gave - took
                res["beyond"] += beyond
                res["any"] = res["any"] or gave > 0 or took > 0
                if owed:
                    res["owed"][b] = (max(0, x["paid"] - part), owed)
                if not links:
                    res["blind"] = (res["blind"][0] + x["gave"], res["blind"][1] + x["took"])
                # another 835 of the check took money back from this very claim, and EMA has not posted that either: only the
                # rest is to post (_whole_check)
                net = max(0, min(x["paid"] - part, int(((nets or {}).get(tk) or {}).get(b) or 0)))
            if x["paid"] < 0:
                res["untaken"][b] = max(0, min(-x["paid"], part - x["paid"]))      # what EMA has not posted of a takeback (K2)
            if links and (x["paid"] < 0 or x["word"]):
                # the payer's later word lowered what this payment left on the claim, or this payment took money back: what
                # EMA holds from the payer in all must still reach the payer's final word (the review's RIGHT check: EMA
                # posted a reprocessing's takeback beside a payment it had posted short), less a takeback EMA posted twice
                # that the payer's own credit gave back on the same remittance (the judge read of 11 Dec 2026: no cash)
                counted, held_rows, its_checks = _payer_on_the_bill(x, rows, seen_by(unfiled, x["pcns"]), who.get(tk) or (None, None),
                                                                    mine, checks_other, lo, sent, names, only)
                gap, credited = _final_word_gap(x, counted, held_rows, part if beside.get(b) else under,
                                                plbs=plbs_of if plb_raw else None, bill=b)
                if gap > 100 and _holds_the_newest_answer(counted, held_rows, lines_of):
                    res["given_back"] += gap    # the payer had it back before it reversed the claim: EMA holds its newest answer
                    gap = 0
                res["credited"] += credited     # a takeback EMA posted twice that the payer's credit gave back: no cash
                cut_ = max(0, gap - (max(0, x["paid"] - part) - net)) if net else 0
                res["check_takeback"] += cut_   # what another 835 of the check took back of it, which EMA has not posted either
                gap = took_back(b, gap - cut_)
                if gap > 100:
                    res["missing"] += gap
                    res["claims_missing"] += 1
                    told[b] = (gap, max(0, told[b][1] - gap))
                    twice_ = _out_twice(x, rows, mine, its_checks, gap) if x["word"] else None
                    named.append(dict(_missing_claim(x, gap, "out_twice" if twice_ else "short", twice_), **closed(links, gap)))
                continue
            # a remittance that takes the claim back and pays it again leaves $0 there, or less: with the takeback alone posted,
            # EMA still lacks its payment (the last review of release 2: the claim read as nothing to post), unless the payer
            # took that payment back since
            if kept <= 0 and not (x["gave"] and x["took"] and x["kept_all"] and part < -100):
                continue
            if (mates or {}).get(tk):
                under = part
                told[b] = (0, max(0, x["paid"] - max(0, under)))
                net = max(0, min(net, kept - part))
                res["check_takeback"] += net
                kept -= net
            if not links:
                rest = took_back(b, kept)           # no EMA claim on file for it: nothing shows it posted
                if rest > 0 and (rest > 100 or rest == kept):
                    res["missing"] += rest
                    res["claims_missing"] += 1
                    told[b] = (rest, max(0, told[b][1] - rest))
                    named.append(_missing_claim(x, rest, "no_ema_claim"))
                continue
            res["under_check"] += min(kept, max(0, under))
            short = kept - under
            if short <= 100:
                if short < -100:
                    # EMA holds more of this claim under the payment's own checks than the payment left on it: where the money
                    # a claim named short may sit, on this same check (the review of 11 Dec 2026: the step said it was under
                    # another check of the payer, and to post the named claim in full, over-posting the check)
                    overs.append(_missing_claim(x, -short, "over"))
                    # and what of it sits on the lines this payment paid there (their code and date): a bonus EMA posts on a
                    # claim goes on the claim's line, while another payment's money filed under this check sits on the line
                    # that payment paid (bonus_on_claims; the review of 11 Dec 2026, its fourth pass)
                    mine_lines = sum(r[6] for r in rows if (r[2], r[3]) in mine and (str(r[1] or ""), str(r[0] or "")) in x["items"])
                    own_overs.append(max(0, min(-short, mine_lines - kept)))
                continue
            if x["took"]:
                # the remittance itself reversed the claim for less than the payer had paid, and paid it again
                counted, held_rows, _its = _payer_on_the_bill(x, rows, seen_by(unfiled, x["pcns"]), who.get(tk) or (None, None),
                                                              mine, checks_other, lo, sent, names, only)
                if _holds_the_newest_answer(counted, held_rows, lines_of):
                    res["given_back"] += short
                    continue
            later_payer = bool(x["statuses"] & LATER_PAYER_STATUSES)
            first_payer = bool(x["statuses"] & FIRST_PAYER_STATUSES)
            wrong_role = {"primary"} if later_payer and not first_payer else {"secondary"} if first_payer and not later_payer else set()
            filed = [r for r in rows if (r[2], r[3]) not in mine and r[2] and not r[7] and lo <= str(r[4] or "")[:10] <= hi
                     and _payers_posting(r, wrong_role, names, only)]
            paper = sum(r[6] for r in filed)
            if paper > 0:
                # another payment the payer made on the claim, and never took back, which EMA does not hold under its own
                # number either: what EMA filed on a line only that one paid is its money, up to what it lacks
                lacks = {p: p[3] - sum(r[6] for r in rows if (r[2], r[3]) in (checks_of.get(p[0]) or checks_other.get(p[0]) or ()))
                         for pcn in x["pcns"] for p in _standing([q for q in procs.get(pcn, ()) if q[5] not in unfiled], tk,
                                                                 who.get(tk) or (None, None))}
                others = [p for p, cents in lacks.items() if cents > 100]
                paper -= min(sum(lacks[p] for p in others), _on_others_lines(filed, lines_of, x["items"], others))
            twice, twice_on, copy = 0, "", 0
            # what the payer recouped of the other payment of these lines, where EMA holds it: {(day, code): [recouped, paid]}, and EMA's payer names
            again, again_by = {}, set()
            asked: dict[str, int] = {}      # and what EMA lacks of one the payer reversed itself, which is judged by the claim's final word: once
            used: set = set()
            undone: dict[str, str] = {}     # the payments of these lines the payer took back since -> the takeback's payment
            for code, svc, lp, k, pcn, ck in x["lines"]:
                me_p = next((p for p in procs.get(pcn, ()) if p[5] == ck), None)
                gone = _taken_back_first([p for p in procs.get(pcn, ()) if p[5] not in unfiled], lines_of, code, svc, lp, tk, day,
                                         who.get(tk) or (None, None), sent)
                for p in procs.get(pcn, ()):
                    if p[0] == tk or p[2] in ("22", "4") or not _same_835_payer(p[4], who.get(tk) or (None, None)):
                        continue
                    hit = next((lk2 for lk2, c2, s2, lp2 in lines_of.get(p[5], ()) if c2 == code and s2 == svc and lp2 == lp
                                and lk2 not in used), None)
                    if hit is None:
                        continue
                    if p[5] in gone:
                        undone[p[0]] = gone[p[5]]   # the payer took it back before it paid the line again: never paid twice
                        continue
                    theirs = checks_seen(p[0])
                    if sum(r[6] for r in rows if (r[2], r[3]) in theirs and r[0] == svc and r[1] == code) >= lp - 100:
                        used.add(hit)
                        if me_p is not None and _one_payment(me_p, p, sent, procs.get(pcn, ())):
                            copy += k       # the other remittance of this very payment: EMA holds it, paid once
                        else:
                            # a recoupment names the claim, never which of two payments it takes: the ledger puts it on the one made
                            # first, and so much of this one was never paid twice (it was listed as a refund to send, after the
                            # payer had taken the money back). It explains one payment, not each: first what EMA lacks of those made
                            # after this one, never of one the payer took back itself
                            ps = [q for q in procs.get(pcn, ()) if q[5] not in unfiled]
                            void = _taken_back_first(ps, lines_of, code, svc, lp, "", "~", who.get(tk) or (None, None), sent)
                            later = []
                            for q in ps:
                                if q[0] in (tk, p[0]) or q[2] in ("22", "4") or not _same_835_payer(q[4], who.get(tk) or (None, None)):
                                    continue
                                same = [lk2 for lk2, c2, s2, lp2 in lines_of.get(q[5], ()) if (c2, s2, lp2) == (code, svc, lp)]
                                lack = lp - sum(r[6] for r in rows if (r[2], r[3]) in checks_seen(q[0]) and r[0] == svc and r[1] == code)
                                if q[5] in void:
                                    asked.update({lk2: lack for lk2 in same if lack > 100})
                                elif (q[1], q[0], q[5]) > (day, tk, ck) and any(
                                        sum(int(c or 0) for _d, c in taken.get(lk2, ())) < lp - 100 for lk2 in same):
                                    later.append(lack)
                            back = min(k, max(0, sum(int(c or 0) for d, c in taken.get(hit, ()) if str(d or "")[:10] > (p[1] or ""))
                                              - sum(min(c, lp) for c in later if c > 100)))
                            if back > 0:
                                got = again.setdefault((svc, code), [0, 0])
                                got[0], got[1] = got[0] + back, got[1] + lp
                                again_by |= {py for _c, py in theirs}
                            if k > back:
                                twice += k - back
                                twice_on = max(twice_on, p[1] or "")
                        break
            held = 0
            if any(q != tk for q in undone.values()):
                # the payer paid the lines, took them back on a remittance before this one and paid them again here: EMA's
                # posting of the first payment holds this one as far as EMA has not taken it back too. What EMA holds of
                # those remittances on the bill beyond what they paid there, less a takeback it posted under a number no 835
                # carries, or under none (one in `paper` is that takeback, never this payment's money taken away)
                them = {t for p, q in undone.items() if q != tk for t in (p, q)}
                theirs = set().union(*(checks_other.get(t) or checks_of.get(t) or () for t in them)) - mine
                held = sum(r[6] for r in rows if (r[2], r[3]) in theirs) - sum(
                    p[3] for pcn in x["pcns"] for p in procs.get(pcn, ()) if p[0] in them and p[5] not in unfiled)
                # a takeback on another 835 of this very check: EMA posts it under this payment's own number, and what EMA has
                # not posted of it came off the money to post already
                held -= sum(-p[3] for p in beside.get(b) or () if p[0] in them and p[3] < 0) - sum(
                    c for t, c in owed.items() if t in them) + net
                by, first = {py for _c, py in theirs}, min(p[1] for pcn in x["pcns"] for p in procs.get(pcn, ()) if p[0] in them)
                for r in rows:
                    if held > 0 and r[6] < 0 and not r[7] and (r[2], r[3]) not in mine and r[3] in by and str(r[4] or "")[:10] >= first:
                        take = min(held, -r[6])
                        held -= take
                        if r[2] and lo <= str(r[4] or "")[:10] <= hi and _payers_posting(r, wrong_role, names, only):
                            paper += take
                copy += max(0, held)
            el = min(short, max(0, paper))
            cp = min(short - el, copy)
            lean = max(0, cp - (copy - max(0, held)))       # what of it rests on takebacks EMA has not posted (K2)
            by_ = {q for q in undone.values() if q != tk} - {p[0] for p in beside.get(b) or ()} if lean else ()
            if by_:
                leans.append({"tk": tk, "bill": b, "day": day, "held": held, "lean": lean, "by": sorted(by_), "x": x,
                              "named": None})
            since = 0
            if again:
                since = min(short - el - cp, sum(b for b, _p in again.values()), sum(asked.values()) + _held_since(
                    again, again_by, rows, mine, lines_of, taken, checks_seen, [
                        p for pcn in x["pcns"] for p in procs.get(pcn, ())
                        if p[5] not in unfiled and _same_835_payer(p[4], who.get(tk) or (None, None))]))
                res["taken_back"] += since
                res["kept"] -= since
            dup = min(short - el - cp - since, twice)
            res["elsewhere"] += el
            res["copy"] += cp
            res["twice"] += dup
            left = took_back(b, short - el - cp - since - dup)
            if off:
                # EMA's postings that hold the payment (under its checks, or under a number no 835 carries in its time):
                # the proof that EMA posted what the payer kept
                ema_seen.extend((str(r[4] or "")[:10], _tail(r[2]), int(r[6] or 0)) for r in rows
                                if (r[2], r[3]) in mine or (r[2] and not r[7] and lo <= str(r[4] or "")[:10] <= hi
                                                            and _payers_posting(r, wrong_role, names, only)))
            if dup > 100:
                # C04: the same payer paid the same lines twice and EMA holds the other payment: money the practice may owe
                # back, dated by the later of the two payments
                _overpaid(res, dup, max(day, twice_on), "twice", b)
            # money EMA took back under the check is a person's doing only beyond what the check took back of the claim itself
            by_person = -sum(r[6] for r in rows if (r[2], r[3]) in mine and r[6] < 0) > 100 + x["took"] - sum(
                p[3] for p in beside.get(b) or () if p[3] < 0)
            if left > 100 and by_person:
                # C04: a person backed this payment out of EMA under its own check, and posting it again would leave the claim
                # in credit: an overpayment the practice decided not to keep, never money to post
                over, on = _backed_out(rows, mine, kept, left, sum(bal_of.get(lk, 0) for lk in links))
                if over:
                    _overpaid(res, over, on, "backed_out", b)
                    left -= over
            if left > 100:
                res["missing"] += left
                res["claims_missing"] += 1
                told[b] = (left, max(0, told[b][1] - left))
                # the judge read of 11 Dec 2026: EMA posted this payment's money on the claim in full under its own check
                # and a person took it back there later, the payer having kept all of it: named as that, for a check first
                out_ = _person_back_out(rows, mine, kept, left) if by_person and x["kept_all"] and not x["word"] else None
                named.append(_missing_claim(x, left, "backed_out" if out_ else "short", out_,
                                            _first_answer(x, procs, who.get(tk) or (None, None)) if out_ else None))
                named[-1].update(closed(links, left) if not out_ else {})
                if by_:
                    leans[-1]["named"] = named[-1]
        fee = max(0, int((fees or {}).get(tk) or 0))
        # what the claims say was paid beyond the remittance's own check never came with it (_beyond_the_check)
        never = res["uncovered"] = min(res["missing"], beyond_check.get(tk, 0))
        if never and res["missing"] > never + fee + 100:
            res["missing"] -= never
            told = _off_the_bills(told, never)
            if len(named) == 1:
                named[0]["cents"] -= never      # of several claims, the remittance does not say whose money it was
        elif 0 < res["missing"] <= never + fee + 100:
            res["fee"] = res["missing"] - never         # what the payment's own fee took never arrived
            res["missing"] = 0
            res["claims_missing"] = 0
            told = {b: (0, m + more) for b, (m, more) in told.items()}
            named = []
        res["bills"] = told
        if named:
            asked = {m["first_payer"].get("claim_key") for m in named if m.get("first_payer")}
            shares = _patient_shares(conn, asked) if asked else {}
            for m in named:
                if m.get("first_payer"):
                    m["first_payer"]["patient_cents"] = shares.get(m["first_payer"].pop("claim_key", None), 0)
            res["missing_claims"] = sorted(named, key=lambda m: (-m["cents"], m.get("claim") or ""))
        if overs:
            # also where no claim is missing: a claim holding the payer's bonus is read from them (bonus_on_claims)
            res["over_claims"] = sorted(overs, key=lambda m: (-m["cents"], m.get("claim") or ""))
            if any(own_overs):
                res["own_overs"] = sorted((c for c in own_overs if c > 0), reverse=True)
        if res["offset_self"] > 0 and off:
            res["offset_self_facts"] = {"plb": off["plb"], "cas": [list(r[:4]) for r in off["cas"]], "ema": sorted(set(ema_seen)),
                                        "claims_paid": res["paid"], "by": off.get("by") or "cas"}
        out[tk] = res
    if alone:
        return out
    if leans:
        _takebacks_used_once(conn, out, leans, lambda qs: _claims_unposted(
            conn, [{"tk": q, "paid_on": d} for q, d in qs], ledger, None, own_checks, leave, mates, nets, skip, alone=True))
    # a claim with no EMA claim on file whose EMA charge was voided: a decision, never "post it" (_voided_charges)
    _voided_charges(conn, out, own, lines_of, procs, who)
    return out


_SCI_CHECK = re.compile(r"^(\d)(?:\.(\d+))?E\+?(\d{1,2})$", re.I)


def _sci_could_be(check: Any, trace: Any) -> bool:
    """Whether a check number a spreadsheet wrote in scientific notation (9.00001E+11) could be this trace: an all-digit
    trace of that many digits whose leading digits round to the ones shown."""
    m = _SCI_CHECK.match(str(check or "").strip())
    t = str(trace or "").strip().lstrip("0")
    if not m or not t.isdigit():
        return False
    shown = m.group(1) + (m.group(2) or "")
    if len(t) != int(m.group(3)) + 1 or len(shown) > len(t):
        return False
    k = len(shown)
    lead = int(t[:k]) + (1 if len(t) > k and t[k] >= "5" else 0)
    return lead == int(shown)


def _damaged_could_hold(damaged: list[tuple], trace: Any, grp: Any, paid_on: Any, paid: int) -> bool:
    """A check a spreadsheet damaged, first posted in the misnumbered window of this 835 (10 days before to 45 after its
    payment), that could be it: its digits round to the damaged number, or (digits lost) the same payer group posted at
    least the 835's amount under it."""
    lo, hi = _add(paid_on, -MISNUMBER_AFTER) or "", _add(paid_on, MISNUMBER_BEFORE) or ""
    for chk, g, posted, cents in damaged:
        if not (lo <= (posted or "") <= hi):
            continue
        if _sci_could_be(chk, trace):
            return True
        if not _SCI_CHECK.match(str(chk or "").strip()) and g and g == grp and cents >= paid - MISNUMBER_CENTS:
            return True
    return False


def unposted_csv(conn: sqlite3.Connection, *, today: str | None = None) -> Iterator[list]:
    """/api/ema/unposted.csv: the 835 payments EMA has not posted (trace ending, date, payer, amount). No patient data.
    Worked out on the whole store (nothing is written); on the dashboard's copy, the rows detection stored."""
    yield ["trace_ending", "payment_date", "payer", "payer_group", "claims", "amount", "kind"]
    if not _full_store(conn):
        for r in (_meta(conn, UNPOSTED_KEY, {}) or {}).get("rows") or []:
            yield list(r)
        return
    for p in unposted_remits(conn, today=today, save=False):
        ev = p["evidence"]
        yield [ev.get("trace_tail"), ev.get("payment_date"), p["claim"].get("payer_name"), p["claim"].get("payer_group"),
               ev.get("claims"), f"{(p['expected_cents'] or 0) / 100:.2f}", "short" if ev.get("short") else "not_posted"]


# ---------------------------------------------------------------------------------------------- C3: claim statuses
def claim_statuses(conn: sqlite3.Connection, *, claim_ids: Iterable[str] = (), links: Iterable[int] = ()) -> dict:
    """C3a: each claim's newest status across the A/R, Production and the Claim & Claim Status export, by as_of (the A/R
    first on a tie, then Production): {claim id or claim number: {'status', 'class', 'source', 'as_of'}}. A claim status
    is claim-level and undated: it routes an item, it never closes one. Whether Production holds an insurance answer for
    the claim (which tells Resolved/Other settled from given up) is line_answered_sql's: a bare $0 row is none.
    Production's status is the visit's first claim's: it says nothing of a claim number the A/R holds for the second payer
    (29 Dec 2026: a second payer's rejected claim read as paid when the A/R was a day older than Production)."""
    _prepare(conn)
    out: dict = {}

    def offer(key: Any, status: Any, source: str, as_of: Any, answered: bool | None = None) -> None:
        if key is None or status is None:
            return
        cur = out.get(key)
        if cur is None or _status_order(source, as_of) > _status_order(cur["source"], cur["as_of"]):
            out[key] = {"status": status, "class": status_class(status, answered), "source": source, "as_of": as_of}
    ids = sorted({str(x) for x in claim_ids if x})
    lks = sorted({int(x) for x in links if x is not None})
    has_rows = _table(conn, "ema_rows")
    src_at = "COALESCE(s.created_at, substr(s.recorded_at, 1, 10))" if _table(conn, "ema_sources") else "NULL"
    src_join = "LEFT JOIN ema_sources s ON s.sha256 = e.source_sha256" if _table(conn, "ema_sources") else ""
    for part in _chunks(ids):
        _temp(conn, "ec_ids", ["cid TEXT PRIMARY KEY"], [(x,) for x in part])
        for cid, st, as_of in conn.execute("""SELECT a.claim_id, a.claim_status, a.as_of FROM ema_ar a
                                              WHERE a.claim_id IN (SELECT cid FROM temp.ec_ids) AND a.claim_status IS NOT NULL"""):
            offer(cid, st, "ar", as_of)
        for cid, st, as_of, ans in conn.execute(f"""SELECT k.claim_id, l.status, l.as_of, {line_answered_sql('l')} FROM ema_claim_links k
                    JOIN ema_lines l ON l.link = k.link WHERE k.claim_id IN (SELECT cid FROM temp.ec_ids) AND l.status IS NOT NULL
                    AND NOT EXISTS (SELECT 1 FROM ema_ar s WHERE s.claim_id = k.claim_id AND s.claim_status IS NOT NULL
                                    AND lower(s.coverage) LIKE 'secondary%' AND lower(s.party) LIKE 'insur%')
                    ORDER BY l.last_posted"""):
            offer(cid, st, "production", as_of, bool(ans))
        if has_rows:
            for cid, st, as_of in conn.execute(f"""SELECT e.claim_id, e.claim_status, {src_at} FROM ema_rows e {src_join}
                        WHERE e.family = 'claim_status' AND e.claim_id IN (SELECT cid FROM temp.ec_ids) AND e.claim_status IS NOT NULL"""):
                offer(cid, st, "export", as_of)
    for part in _chunks(lks):
        _temp(conn, "ec_lk", ["link INTEGER PRIMARY KEY"], [(x,) for x in part])
        for lk, st, as_of in conn.execute("""SELECT a.link, a.claim_status, a.as_of FROM ema_ar a
                                             WHERE a.link IN (SELECT link FROM temp.ec_lk) AND a.claim_status IS NOT NULL"""):
            offer(lk, st, "ar", as_of)
        for lk, st, as_of, ans in conn.execute(f"""SELECT l.link, l.status, l.as_of, {line_answered_sql('l')} FROM ema_lines l
                    WHERE l.link IN (SELECT link FROM temp.ec_lk) AND l.status IS NOT NULL ORDER BY l.last_posted"""):
            offer(lk, st, "production", as_of, bool(ans))
    _drop(conn, "ec_ids", "ec_lk")
    return out


_STATUS_RANK = {"ar": 2, "production": 1, "export": 0}


def _status_order(source: Any, as_of: Any) -> tuple:
    """Which status is newer: by the day of its as_of (an export's is a timestamp, a report's a date), the A/R first on a
    tie, then Production, then the Claim & Claim Status export."""
    return (str(as_of or "")[:10], _STATUS_RANK.get(source, -1))


def went_out(conn: sqlite3.Connection, claims: Iterable[tuple]) -> dict[tuple, dict]:
    """The claims EMA's reports show at their payer now, that an older report called Rejected, Invalid, closed or still in a batch: {(claim
    id or None, EMA claim number or None): {'on': the first report that shows it out, 'after': the last that did not, 'was': what that one
    called it, 'now', 'source'}}, or, where the A/R alone holds a later claim number of the bill for the same side out with its payer (the
    claim made anew: _new_number), {'on': its first A/R, 'before': the last A/R without it, 'claim': that number, 'older': what the A/R last
    called the number before it, 'payer', 'group', 'kind': whom the A/R names now, ...}. EMA gives no day for a claim that goes out (29 Dec 2026).

    Read from every status the reports gave the claim: the A/R's own history of its rows, Production's lines and the changes kept of them
    (ema_link_events), and the weekly Claim & Claim Status exports; of one day the A/R's word stands, then Production's (_status_order).
    One whose newest word is that its payer answered or paid it is no such claim.
    Production's status is the visit's first claim's, so a claim the A/R holds for the second payer is read from the A/R and the
    exports. 'on' may be a report's own day, which the next report moves: the caller keeps the first one it saw for the same 'after'."""
    asked = {(str(cid) if cid else None, int(lk) if lk is not None else None) for cid, lk in claims} - {(None, None)}
    if not asked:
        return {}
    _prepare(conn)
    by_cid: dict[str, list] = defaultdict(list)
    by_link: dict[int, list] = defaultdict(list)
    for key in asked:
        if key[0]:
            by_cid[key[0]].append(key)
        if key[1] is not None:
            by_link[key[1]].append(key)
    seen: dict[tuple, list] = defaultdict(list)         # each claim: [(day, the source's rank, 1 for not out, status, source)]
    heard: dict[tuple, tuple] = {}                      # each claim: the newest (day, rank) a report calls it answered or paid
    second: set[tuple] = set()                          # the claims the A/R holds for the second payer
    # each bill's claim numbers on the A/R: {number: (its first A/R, its status on the newest that lists it, for the second payer, that A/R)}
    numbers: dict[str, dict] = defaultdict(dict)

    def tell(key: tuple, day: Any, status: Any, source: str) -> None:
        cls = status_class(status) if status else "none"
        if day and cls in ("paid", "answered"):
            heard[key] = max(heard.get(key, ("", 0)), (str(day)[:10], _STATUS_RANK[source]))
        elif day and cls not in ("none", "unknown"):
            seen[key].append((str(day)[:10], _STATUS_RANK[source], int(cls != "pending"), str(status), source))
    bills = sorted({b for b in map(_bill, by_cid) if b})
    for col, keys in (("rw_bill(i.claim_id)", bills), ("i.link", sorted(by_link))):
        for part in _chunks(keys):
            _temp(conn, "ec_wo", ["k PRIMARY KEY"], [(x,) for x in part])
            for cid, lk, cov, party, d0, s0, d1, s1, on, was, after, b_on, b_after in conn.execute(
                    f"""SELECT i.claim_id, i.link, i.coverage, i.party, i.first_seen, i.first_status, i.last_seen, i.last_status,
                               i.resent_on, i.resent_from, i.resent_after, i.left_batch_on, i.left_batch_after
                        FROM ema_ar_items i WHERE {col} IN (SELECT k FROM temp.ec_wo)"""):
                if not str(party or "").lower().startswith("insur"):
                    continue
                later = str(cov or "").lower().startswith("secondary")
                mine = list(by_cid.get(cid or "", ())) if col != "i.link" else [k for k in by_link.get(lk, ()) if not k[0] and not later]
                for key in mine:
                    if later:
                        second.add(key)
                    tell(key, d0, s0, "ar")
                    tell(key, d1, s1, "ar")
                    tell(key, after, was, "ar")
                    tell(key, on, "Payment Pending" if was else None, "ar")
                    tell(key, b_after, "Batched for Printing" if b_on else None, "ar")
                    tell(key, b_on, "Payment Pending", "ar")
                if col != "i.link" and cid and _bill(cid):
                    had, last = numbers[_bill(cid)].get(cid) or ("9", s1, later, ""), str(d1 or "")[:10]
                    numbers[_bill(cid)][cid] = (min(str(d0)[:10], had[0]), s1 if last >= had[3] else had[1], later, max(last, had[3]))
    for part in _chunks(sorted(by_link)):
        _temp(conn, "ec_wo", ["k PRIMARY KEY"], [(x,) for x in part])
        rows = conn.execute(
            "SELECT DISTINCT link, as_of, status FROM ema_lines WHERE link IN (SELECT k FROM temp.ec_wo) AND status IS NOT NULL").fetchall()
        for lk, value, on in conn.execute("""SELECT link, value, first_seen FROM ema_link_events
                                             WHERE link IN (SELECT k FROM temp.ec_wo) AND kind IN ('resent', 'left_batch')"""):
            was, _bar, after = str(value or "").rpartition("|")
            rows += [(lk, after, was), (lk, on, "Payment Pending")]
        for lk, day, st in rows:
            for key in by_link[lk]:
                if key not in second:
                    tell(key, day, st, "production")
    if _table(conn, "ema_rows") and by_cid:
        src_at = "COALESCE(s.created_at, substr(s.recorded_at, 1, 10))" if _table(conn, "ema_sources") else "NULL"
        src_join = "LEFT JOIN ema_sources s ON s.sha256 = e.source_sha256" if _table(conn, "ema_sources") else ""
        for part in _chunks(sorted(by_cid)):
            _temp(conn, "ec_wo", ["k PRIMARY KEY"], [(x,) for x in part])
            for cid, st, day in conn.execute(f"""SELECT DISTINCT e.claim_id, e.claim_status, {src_at} FROM ema_rows e {src_join}
                        WHERE e.family = 'claim_status' AND e.claim_id IN (SELECT k FROM temp.ec_wo) AND e.claim_status IS NOT NULL"""):
                for key in by_cid[cid]:
                    tell(key, day, st, "export")
    _drop(conn, "ec_wo")
    out: dict[tuple, dict] = {}
    ars = sorted({str(d)[:10] for (d,) in conn.execute("SELECT first_seen FROM ema_ar_items UNION SELECT last_seen FROM ema_ar_items") if d})
    for key, told in seen.items():
        told.sort()
        held = max((x for x in told if x[2]), default=None)
        since = [x for x in told if held and x > held]
        if since and heard.get(key, ("", 0)) <= since[-1][:2]:      # (a report that calls it answered ends it; one before that send does not)
            out[key] = {"on": since[0][0], "after": held[0], "was": held[3], "now": since[0][3], "source": since[0][4]}
    for key, (day, cid, st, older) in _new_number(conn, {k: _bill(k[0]) for k in asked if k[0] and numbers.get(_bill(k[0]))}, numbers, second).items():
        # (one the first A/R on file already held is of an unknown day)
        before = max((d for d in ars if d < day), default=None)
        if before and day >= (out.get(key) or {}).get("on", ""):
            to = conn.execute("""SELECT CASE WHEN lower(coverage) LIKE 'secondary%' THEN COALESCE(secondary_payer, primary_payer) ELSE primary_payer END,
                                        payer_group, payer_kind FROM ema_ar WHERE claim_id = ? AND lower(party) LIKE 'insur%' ORDER BY as_of DESC, row_no LIMIT 1""",
                              (cid,)).fetchone() or (None, None, None)
            out[key] = {"on": day, "before": before, "after": day, "was": None, "older": older, "now": st, "source": "ar", "claim": cid,
                        "payer": to[0], "group": to[1], "kind": to[2]}
    return out


def _new_number(conn: sqlite3.Connection, bill_of_key: dict[tuple, str], numbers: dict[str, dict], second: set) -> dict[tuple, tuple]:
    """Each of these claims ({(claim id, EMA claim number): its bill}) whose visit EMA has made a new claim for: {the claim: (the first A/R that
    holds the new number, that number, its status, what the A/R last called the number before it)}. The new number is the bill's latest for
    the same side on the A/R, out with its payer: a later one than the claim's own, or the claim's own where the bill had an earlier one.
    Never one the claim files or the weekly exports hold: those say themselves when it went out (detect: the 837 pass and the exports' own)."""
    if not bill_of_key:
        return {}
    dated: dict[str, set] = defaultdict(set)        # the numbers of these bills that a claim file or a weekly export holds
    _temp(conn, "ec_wb", ["k PRIMARY KEY"], [(b,) for b in sorted(set(bill_of_key.values()))])
    for table, col in (("claims_837", "patient_control_number"), ("ema_rows", "claim_id")):
        if _table(conn, table):
            for b, cid in conn.execute(f"SELECT DISTINCT w.k, x.{col} FROM temp.ec_wb w JOIN {table} x ON x.{col} >= w.k AND x.{col} < w.k || '~'"):
                if _bill(cid) == b:
                    dated[b].add(cid)
    _drop(conn, "ec_wb")
    out = {}
    for key, b in bill_of_key.items():
        side = {cid: x for cid, x in numbers[b].items() if x[2] == (key in second)}
        cid = max(side, default="")
        had_one = any(x < cid for x in set(side) | dated[b])
        if cid and status_class(side[cid][1]) == "pending" and cid not in dated[b] and (cid > key[0] or (cid == key[0] and had_one)):
            older = max((x for x in side if x < cid), default=None)
            out[key] = (side[cid][0], cid, side[cid][1], side[older][1] if older else None)
    return out


def _claim_id_of_links(conn: sqlite3.Connection, links: Iterable[int]) -> dict[int, str]:
    """Each claim number's claim id, from the A/R's pairs (the newest), else from the map."""
    out: dict[int, str] = {}
    lks = sorted({int(x) for x in links if x is not None})
    for part in _chunks(lks):
        _temp(conn, "ec_lk2", ["link INTEGER PRIMARY KEY"], [(x,) for x in part])
        for lk, cid in conn.execute("""SELECT m.link, m.claim_id FROM ema_link_map m WHERE m.link IN (SELECT link FROM temp.ec_lk2)
                                       AND m.claim_id IS NOT NULL AND COALESCE(m.conflict, 0) = 0"""):
            out[lk] = cid
        for lk, cid in conn.execute("""SELECT link, claim_id FROM ema_claim_links WHERE link IN (SELECT link FROM temp.ec_lk2)
                                       ORDER BY last_seen"""):
            out[lk] = cid
    _drop(conn, "ec_lk2")
    return out


def _first_charges(conn: sqlite3.Connection, links: Iterable[int]) -> dict[int, str]:
    out: dict[int, str] = {}
    lks = sorted({int(x) for x in links if x is not None})
    for part in _chunks(lks):
        _temp(conn, "ec_fc", ["link INTEGER PRIMARY KEY"], [(x,) for x in part])
        for lk, fc in conn.execute("""SELECT link, MIN(first_charge_posted) FROM ema_lines WHERE link IN (SELECT link FROM temp.ec_fc)
                                      GROUP BY link"""):
            if fc:
                out[lk] = fc
    _drop(conn, "ec_fc")
    return out


def _first_ins_paid(conn: sqlite3.Connection, links: Iterable[int]) -> dict[int, str]:
    """Each EMA claim's first insurance payment posting (its lines' first_ins_paid)."""
    out: dict[int, str] = {}
    lks = sorted({x for x in links if x is not None})
    for part in _chunks(lks):
        _temp(conn, "ec_fip", ["link INTEGER PRIMARY KEY"], [(x,) for x in part])
        for lk, d in conn.execute("""SELECT link, MIN(first_ins_paid) FROM ema_lines WHERE link IN (SELECT link FROM temp.ec_fip)
                                     AND first_ins_paid IS NOT NULL GROUP BY link"""):
            if d:
                out[lk] = str(d)[:10]
    _drop(conn, "ec_fip")
    return out


def _bill_created(conn: sqlite3.Connection, claim_ids: Iterable[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    if not _table(conn, "ema_rows"):
        return out
    ids = sorted({x for x in claim_ids if x})
    for part in _chunks(ids):
        _temp(conn, "ec_bc", ["cid TEXT PRIMARY KEY"], [(x,) for x in part])
        for cid, made in conn.execute("""SELECT claim_id, MIN(substr(bill_created, 1, 10)) FROM ema_rows
                                         WHERE claim_id IN (SELECT cid FROM temp.ec_bc) AND bill_created IS NOT NULL GROUP BY claim_id"""):
            if made:
                out[cid] = made
    _drop(conn, "ec_bc")
    return out


def _status_claims(conn: sqlite3.Connection, cls: str) -> dict[str, dict]:
    """Claims whose A/R rows or Production lines carry a status of this class, grouped by claim (the claim id when known,
    else 'link:<n>'), with their lines."""
    claims: dict[str, dict] = {}
    for cid, lk, svc, cpt, amt, st, as_of, grp, kind, payer, fac, second in conn.execute(
            """SELECT claim_id, link, svc, cpt, exposure_cents, claim_status, as_of, payer_group, payer_kind,
                      CASE WHEN lower(coverage) LIKE 'secondary%' AND secondary_payer IS NOT NULL THEN secondary_payer ELSE primary_payer END,
                      facility, CASE WHEN lower(COALESCE(coverage, '')) LIKE 'secondary%' THEN COALESCE(primary_payer, '?') END
               FROM ema_ar WHERE lower(party) LIKE 'insur%' AND status_class = ? AND (claim_id IS NOT NULL OR link IS NOT NULL)""", (cls,)):
        key = cid or f"link:{lk}"
        k = claims.setdefault(key, {"claim_id": cid, "links": set(), "lines": {}, "statuses": set(), "group": grp, "kind": kind,
                                    "payer": payer, "facility": 0, "sources": set(), "secondary": False})
        if lk:
            k["links"].add(lk)
        k["lines"][(cpt, svc)] = max(k["lines"].get((cpt, svc), 0), amt or 0)
        k["statuses"].add(st)
        k["facility"] = max(k["facility"], fac or 0)
        k["sources"].add("ar")
        k["secondary"] = k["secondary"] or second or False    # the claim to the second payer (the first one's name): what it left
    for lk, svc, cpt, bal, chg, st, grp, kind, payer, fac, cid in conn.execute(
            """SELECT l.link, l.svc, l.cpt, l.balance, l.charges, l.status, l.payer_group, l.payer_kind, l.primary_payer,
                      COALESCE(l.facility, 0), l.claim_id
               FROM ema_lines l WHERE l.status_class = ? AND (COALESCE(l.flags, 0) & 17) = 0 AND COALESCE(l.charges, 0) > 0""", (cls,)):
        key = cid or f"link:{lk}"
        if key not in claims:
            # a claim the A/R also lists under its id is the same claim
            key = next((k for k, v in claims.items() if lk in v["links"]), key)
        k = claims.setdefault(key, {"claim_id": cid, "links": set(), "lines": {}, "statuses": set(), "group": grp, "kind": kind,
                                    "payer": payer, "facility": 0, "sources": set(), "secondary": False})
        k["links"].add(lk)
        if (cpt, svc) not in k["lines"]:
            k["lines"][(cpt, svc)] = bal if bal and bal > 0 else (chg or 0)
        k["statuses"].add(st)
        k["facility"] = max(k["facility"], fac or 0)
        k["sources"].add("production")
        k["group"] = k["group"] or grp
        k["kind"] = k["kind"] or kind
        k["payer"] = k["payer"] or payer
    return claims


def _still_recoverable(grp: str | None, kind: str | None, first: str | None, svc: str | None, lags: dict, t: str,
                       payer: str | None = None, carc: str | None = None, own_deadline: str | None = None) -> bool:
    """Whether money written off on a denial is still inside a window that can recover it: the item's own last day when an
    item on file covers the line (`own_deadline`: the date the product gave it); else the payer's appeal window from EMA's
    posting less the payer's usual delay, with the plan facts the product passes (codes.rule_facts: the payer's name, the
    reason), the payer's own limit where later; or, for a payer that takes no appeal of an ordinary claim denial (Kentucky
    Medicaid, 907 KAR 1:671), its corrected or new claim's limit from the date of service (907 KAR 1:673: twelve months).
    The owner's rule 2 counts written-off money with what is still recoverable (deadlines review r1-4)."""
    if own_deadline:
        return str(own_deadline)[:10] >= t
    facts = {k: v for k, v in (("payer_name", payer), ("carc", carc)) if v}
    rule = appeal_rule(grp, kind, **facts)
    if rule.get("no_appeal"):
        fix = corrected_rule(grp, kind, **facts)
        end = window_end(svc, fix) if fix and svc else None
        return bool(end) and end >= t
    start = answered_about(first, _lag(lags, grp, "p95"), svc)
    if not start:
        return False
    used = rule_at(start, rule) or rule
    ends = [d for d in (window_end(start, used) or _add(start, used["days"]), _legal_deadline(start, used)) if d]
    return bool(ends) and max(ends) >= t


def _filing(grp: str | None, kind: str | None, svc: str | None, payer: str | None = None) -> tuple[str | None, str]:
    rule = filing_rule(grp, kind, payer_name=payer)
    limit = rule["label"] + ("" if rule["verified"] else ", not confirmed against the payer's current manual")
    return (window_end(svc, rule) if svc else None) or _add(svc, rule["days"]), limit


def g8_due(groups: dict, grp: str | None, charged: str | None) -> tuple[int, str | None]:
    """G8's wait for a payer's answer to an EMA claim, and the day that answer is due: from the claim's first charge posting,
    the longer of NO_ANSWER_DAYS and the payer group's 95th percentile from charge to first answer (groups: the stored
    turnaround's 'groups'; DEFAULT_TURNAROUND for a group not measured). The self-audit waits for its lines by this call."""
    p95 = int(_by_group(groups, grp, {}).get("charge_p95") or DEFAULT_TURNAROUND) if groups else DEFAULT_TURNAROUND
    return p95, _add(charged, max(NO_ANSWER_DAYS, p95))


def sent_due(groups: dict, grp: str | None, svc: str | None, sent: str | None) -> str | None:
    """The day the answer to a claim that went out is due, as the weekly exports' and the 837s' open-claim passes (P1, P2 in
    detect.py) wait for it: NO_ANSWER_DAYS after its newest send, or the payer group's 95th percentile from service to
    answer after the date of service where later (groups: the stored turnaround's 'groups'; DEFAULT_TURNAROUND for a group
    not measured). The self-audit waits for its lines by this call."""
    p95 = int(_by_group(groups, grp, {}).get("svc_p95") or DEFAULT_TURNAROUND) if groups else DEFAULT_TURNAROUND
    return max((d for d in (_add(sent, NO_ANSWER_DAYS), _add(svc, p95)) if d), default=None)


def never_answered_dates(grp: str | None, kind: str | None, svc: str | None, payer: str | None, charged: str | None,
                         due: str | None, *, reached: bool = True, plan: str | None = None, sent: bool = False) -> dict:
    """The dates of a claim no payer answered, as G8 (unanswered_claims) dates its item; the self-audit dates its lines of
    money never answered by the same call (selfcheck._cov_unanswered), so the two never drift apart. From the date of
    service: the first-filing limit (file_by: codes.filing_rule with the payer's name, and with the plan's name where the
    caller gives it: a plan's name can say its state where the payer's does not, as EMA names a plan '<plan> Medicaid of
    Ky', and Anthem's Kentucky Medicaid plan takes a claim for a year where its other plans take 90 days; G8 gives only the
    payer's name, the self-audit gives both) and its words (limit), the shortest
    common limit where the payer's own is not known (early), and the payer's own last day where it is later than file_by
    (legal: Medicare's moves off a weekend or Federal holiday). A claim charged on time (`charged`: the day it first went
    out as far as the caller knows, by the earliest limit, else by file_by: G8 gives its first charge posting, the
    self-audit its bill's first send where one is on file), not Medicare's, that went to the payer (`reached`: False for a
    claim EMA shows rejected before the payer or never sent) is timely: past the first-filing date the payer still owes a
    claim it has, and most take proof of timely filing for one they have no record of, so its date runs the payer's appeal
    window (ap) past the later of that limit and the day its answer was due (`due`), with that window's own last day as
    legal (PM case C45). Any other claim is dated by the limit: Medicare's year from the date of service is firm, and a
    claim that first went out after the limit, or that never reached the payer, has no answer to dispute. 'last': the last day
    its item is worked (states.windows: its date, the payer's own limit and the first-filing limit, the latest of them, and
    for a timely claim whose day is a send on file (`sent`), proof a payer takes, codes.unanswered_until); the item expires
    the day after."""
    # the plan facts both windows are looked up by (those known only): the plan's state is read from its name as every
    # window rule reads it (codes.plan_state), so a line is never given another plan's limit (NA2)
    facts = {k: v for k, v in (("payer_name", payer), ("plan", plan)) if v}
    rule_f = filing_rule(grp, kind, **facts)
    file_by = (window_end(svc, rule_f) if svc else None) or _add(svc, rule_f["days"])
    limit = rule_f["label"] + ("" if rule_f["verified"] else ", not confirmed against the payer's current manual")
    early = _add(svc, rule_f["earliest"]) if rule_f.get("earliest") else None
    first_legal = _legal_deadline(svc, rule_f)
    legal = first_legal if first_legal and file_by and first_legal > file_by else None
    deadline, ap = file_by, None
    timely = bool(reached and kind != "medicare" and file_by and charged and charged <= (early or file_by))
    if timely:
        ap = appeal_rule(grp, kind, **facts)     # the plan's state by its name, as the 837 pass reads it (fx-windows r2-1)
        start = max(file_by, due or file_by)
        deadline = _add(start, ap["days"])
        legal = _legal_deadline(start, ap)
    again = unanswered_until(svc, ap) if sent else None      # (no window to dispute, `ap`, for a claim that is not timely)
    last = max((d for d in (deadline, legal, file_by, first_legal, again) if d), default=None)
    return {"file_by": file_by, "limit": limit, "early": early, "legal": legal, "deadline": deadline, "timely": timely,
            "ap": ap, "last": last}


def _sends_837(conn: sqlite3.Connection, claim_ids: Iterable[str]) -> dict[str, list[dict]]:
    """#694: the 837 sends of these claims, {claim id: [send]}: each send's payer group (by its payer's name, as detection
    reads an 837's payer), whether its payer id is the VA's network, its place of service, its rendering clinician (2310B)
    and each line's own (2420A, by code and date), the state of its office (the service facility's, else the billing
    provider's; READ_VERSION 6) and its rank (a correction, frequency 7, first, then the newest file). A void (frequency 8)
    is no send. {} where the store keeps no 837."""
    from .codes import normalize_payer
    out: dict[str, list[dict]] = defaultdict(list)
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='claims_837'").fetchone():
        return {}
    cols = {r[1] for r in conn.execute("PRAGMA table_info(claims_837)")}
    state = ("COALESCE(c.facility_state, c.billing_state)" if {"facility_state", "billing_state"} <= cols else "NULL")
    ids = sorted({str(x) for x in claim_ids if x})
    keys: dict[str, dict] = {}
    for part in _chunks(ids):
        _temp(conn, "ec_s837", ["cid TEXT PRIMARY KEY"], [(x,) for x in part])
        for pcn, key, freq, made, name, pid, pos, npi, st in conn.execute(
                f"""SELECT c.patient_control_number, c.claim_837_key, TRIM(COALESCE(c.frequency_code, '')), c.bht_created,
                           c.payer_name, UPPER(TRIM(COALESCE(c.payer_id, ''))), TRIM(COALESCE(c.place_of_service, '')),
                           TRIM(COALESCE(c.rendering_npi, '')), {state}
                    FROM claims_837 c WHERE c.patient_control_number IN (SELECT cid FROM temp.ec_s837)"""):
            if freq == "8":
                continue
            s = {"key": key, "rank": (freq == "7", made or "", key or ""),
                 "group": normalize_payer(name)[0] if name else None, "va": pid in er.VA_PAYER_IDS,
                 "pos": pos or None, "npi": npi or None, "state": st or None, "lines": {}}
            out[pcn].append(s)
            keys[key] = s
        if keys and conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='lines_837'").fetchone():
            for key, code, dos, npi in conn.execute(
                    """SELECT l.claim_837_key, l.procedure_code, l.service_date, TRIM(l.rendering_npi) FROM lines_837 l
                       WHERE l.patient_control_number IN (SELECT cid FROM temp.ec_s837)
                       AND COALESCE(TRIM(l.rendering_npi), '') <> ''"""):
                if key in keys:
                    keys[key]["lines"].setdefault((code, dos), npi)
        _drop(conn, "ec_s837")
    return dict(out)


def _send_for(sends: list[dict] | None, grp: str | None, cpt: str | None, svc: str | None) -> dict | None:
    """#694: of a claim's 837 sends (_sends_837), the one that billed the denying payer: its sends whose payer's name gives
    the group EMA's posting gives, else, where every send went to one payer, those; the first by rank. Its clinician is the
    line's own (by code and date) where the line names one, else the claim's. None when no send is the payer's."""
    if not sends:
        return None
    mine = [s for s in sends if s["group"] == grp] or (sends if len({s["group"] for s in sends}) == 1 else [])
    if not mine:
        return None
    s = max(mine, key=lambda x: x["rank"])
    return dict(s, npi=s["lines"].get((cpt, svc)) or s["npi"])


def _claims_own_payer(conn: sqlite3.Connection, ln: dict, posted: str | None) -> tuple[str, str, str] | None:
    """(payer group, kind, name) of the insurer that refused an EMA line whose posting names one nobody billed, else None: EMA's charge names
    neither its first nor its second payer so, no claim of ours for the patient, the day and the code went to it (`posted`, its group), and every
    one went to the insurer the charge was made to. Six refusals of the VA's were posted under a Medicaid plan the patients did not have, and were
    read by that plan's limits (1 Jan 2027). A claim on file that did go to the named insurer keeps its name, and so does a service no claim file holds,
    or one whose own insurer has an answer of its own in EMA: the other is then of the insurer that one sent the claim on to."""
    own = ln.get("payer_group")
    if not posted or not own or posted == own or not ln.get("primary_payer"):
        return None
    if any(name and er.payer_group_of(conn, name)[0] == posted for name in (ln["primary_payer"], ln.get("secondary_payer"))):
        return None
    its_names = [r[0] for t in ("ema_line_payments", "ema_line_reasons") for r in conn.execute(
        f"SELECT DISTINCT payer FROM {t} WHERE link=? AND svc=? AND cpt=? AND payer IS NOT NULL", (ln["link"], ln["svc"], ln["cpt"]))]
    if any(er.payer_group_of(conn, name)[0] == own for name in its_names) or _billed_to(conn, ln["link"], ln["svc"], ln["cpt"]) != {own}:
        return None
    return own, er.payer_group_of(conn, ln["primary_payer"])[1], ln["primary_payer"]


def _billed_to(conn: sqlite3.Connection, link: int, svc: str | None, cpt: str | None) -> set[str | None]:
    """The payer groups the practice's claim files (837) sent this service to, for the patient of EMA's visit `link` on the day, a void apart."""
    from .codes import normalize_payer
    have = lambda t: conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (t,)).fetchone()      # noqa: E731
    if not have("claims_837") or not have("lines_837") or "person_key" not in {r[1] for r in conn.execute("PRAGMA table_info(claims_837)")}:
        return set()
    # (lines_837 has an index on the claim ID only)
    rows = conn.execute("""SELECT DISTINCT k.payer_name, UPPER(TRIM(COALESCE(k.payer_id, ''))) FROM claims_837 k
                           JOIN lines_837 l ON l.patient_control_number = k.patient_control_number AND l.claim_837_key = k.claim_837_key
                           WHERE k.person_key IN (SELECT person FROM ema_lines WHERE link = ? AND person IS NOT NULL)
                             AND COALESCE(l.service_date, k.service_date) = ? AND l.procedure_code = ? AND TRIM(COALESCE(k.frequency_code, '')) <> '8'""",
                        (link, svc, cpt)).fetchall()
    return {er.VA_GROUP[0] if pid in er.VA_PAYER_IDS else normalize_payer(name)[0] if name else None for name, pid in rows}


def _priced(rate: Callable | None, grp: str | None, lines: Iterable[tuple]) -> int | None:
    """What the payer usually pays for these lines (code, date, units), or None when no code has a usual rate."""
    if rate is None:
        return None
    got, any_ = 0, False
    for cpt, svc, units in lines:
        try:
            r = rate(grp, cpt, (svc or "")[:4])
        except Exception:       # noqa: BLE001  (a rule that cannot price a code prices nothing)
            r = None
        if r:
            got += int(r) * max(1, int(abs(units or 1)))
            any_ = True
    return got if any_ else None


def open_line_value(rate: Callable | None, ratio: Callable | None, grp: str | None, cpt: str, svc: str | None, units: Any,
                    charge: Any, balance: Any) -> int:
    """What a line its payer left open would bring, sized as C5 sizes a line left unpaid: the payer's usual rate, else the
    charge times what the payer paid of the charge for the code over 12 months (45% where that is not known), never above
    the charge nor what EMA still holds open."""
    chg = max(0, int(charge or 0))
    size = _priced(rate, grp, [(cpt, svc, units or 1)])
    if not size:
        size = int(round(chg * ((ratio(grp, cpt) if ratio is not None else None) or FALLBACK_SHARE)))
    return max(0, min(size, chg, int(balance or 0)))


def _paid_elsewhere_all(k: dict, paid_other: dict[tuple, dict]) -> bool:
    """Every line of a claim (_status_claims) was paid by its own payer on another of EMA's claims for the same patient,
    date and code."""
    keys = list(k["lines"])
    return bool(keys) and all(any((paid_other.get((lk, svc, cpt)) or {}).get("same") for lk in k["links"]) for (cpt, svc) in keys)


def _paid_elsewhere_other(lines: Iterable[tuple], paid_other: dict[tuple, dict]) -> dict | None:
    """What other payers paid on another of EMA's claims for these lines (link, date, code), for a hint."""
    cents, payers = 0, set()
    for key in lines:
        got = paid_other.get(tuple(key)) or {}
        if (got.get("cents") or 0) > (got.get("same") or 0):
            cents += got["cents"] - (got.get("same") or 0)
            payers.update(got.get("payers") or [])
    return {"cents": cents, "payers": sorted(payers)} if cents > 0 else None


def status_listed(st: dict, today: str) -> bool:
    """Whether a claim's newest status (claim_statuses) is young enough for the not-sent check (C3b) and the rejected check
    (C3f) to list the claim on it: at most PRODUCTION_FRESH_DAYS old (a status with no date reads as today's). Production's
    never-answered check (G8) reads the same test: an older Rejected or not-sent status is no longer either check's, and G8
    lists the claim as never answered with what EMA last called it (NA7), so the claim is never between the checks."""
    return (_days(st.get("as_of") or today, today) or 0) <= PRODUCTION_FRESH_DAYS


def not_sent(conn: sqlite3.Connection, *, today: str | None = None, rate: Callable | None = None,
             skip_claim_ids: Iterable[str] = (), parts: Callable | None = None, old: list | None = None) -> list[dict]:
    """C3b: claims that never left EMA. A claim (A/R rows or Production lines) whose newest status, across the reports,
    is Batched for Printing, Batched for Sending or Invalid, for 14 days or more (3 for Invalid) since its first charge
    posting, else the bill's creation date, else the date of service, as of that status's own date. The status must be
    at most 14 days old. One NOT_SENT item per claim, keyed EMA_OPEN_CLAIM by its claim id (else 'link:<n>'), so work
    follows the claim between NO_ANSWER, REJECTED_PRE_PAYER and NOT_SENT. Dated by the payer's first-filing limit from
    the date of service; high severity past 30 days. A claim whose every line its payer paid on another of EMA's claims,
    for the line's own part of the service (parts: as unanswered_claims), was billed and paid there: not listed. `old` takes the
    claims left out only because their status is older than that (detect.Detector._on_the_last_word)."""
    _prepare(conn)
    t = _today(today)
    skip = {x for x in skip_claim_ids if x}
    claims = _status_claims(conn, "not_sent")
    if not claims:
        return []
    statuses = claim_statuses(conn, claim_ids=[k["claim_id"] for k in claims.values() if k["claim_id"]],
                              links=[lk for k in claims.values() for lk in k["links"]])
    first_charge = _first_charges(conn, [lk for k in claims.values() for lk in k["links"]])
    first_paid = _first_ins_paid(conn, [lk for k in claims.values() if k.get("secondary") for lk in k["links"]])
    want = {(lk, svc, cpt): k["group"] for k in claims.values() for lk in k["links"] for (cpt, svc) in k["lines"]}
    paid_other = _paid_on_another_claim(conn, list(want), group_of=want, parts=parts or (lambda ks: line_parts(conn, ks)))
    made = _bill_created(conn, [k["claim_id"] for k in claims.values() if k["claim_id"]])
    out = []
    for key, k in sorted(claims.items()):
        if k["claim_id"] and k["claim_id"] in skip:
            continue
        st = statuses.get(k["claim_id"]) if k["claim_id"] else None
        if st is None:
            st = max((statuses[lk] for lk in k["links"] if lk in statuses), key=lambda s: _status_order(s["source"], s["as_of"]),
                     default=None)
        if st is None or st["class"] != "not_sent":
            continue                    # a newer report shows the claim moved on
        as_of = st["as_of"] or t
        fresh = status_listed(st, t)
        if not fresh and old is None:
            continue                    # too old to say the claim is still waiting in EMA
        days_ = sorted({svc for (_c, svc) in k["lines"] if svc})
        if not days_:
            continue
        fc = min((first_charge[lk] for lk in k["links"] if lk in first_charge), default=None)
        second = {"first_payer": k["secondary"] if k["secondary"] != "?" else None} if k.get("secondary") else None
        clock, clock_basis = ((fc, "the first charge posting") if fc else (made.get(k["claim_id"] or ""), "the date EMA created the bill")
                              if made.get(k["claim_id"] or "") else (days_[0], "the date of service"))
        if k.get("secondary"):
            # the claim to the second payer could only go once the first payer had paid: its wait starts then
            fp = min((first_paid[lk] for lk in k["links"] if lk in first_paid), default=None)
            if fp:
                clock, clock_basis = fp, "the first payer's payment, after which the claim to the second payer could go"
                second["posted"] = fp
        word = (st["status"] or "").strip()
        need = INVALID_DAYS if word.lower() == "invalid" else NOT_SENT_DAYS
        age = _days(clock, as_of)
        if age is None or age < need:
            continue
        grp, kind = k["group"] or "Unknown", k["kind"] or "other"
        if _paid_elsewhere_all(k, paid_other):
            continue                    # every line was paid on another of EMA's claims: billed and paid there, not stuck here
        file_by, limit = _filing(grp, kind, days_[0])
        lines = sorted(k["lines"].items(), key=lambda kv: (kv[0][1] or "", kv[0][0] or ""))
        codes = sorted({c for (c, _s) in k["lines"] if c})
        label = ", ".join(codes[:5]) + ("…" if len(codes) > 5 else "")
        balance = sum(v for v in k["lines"].values() if v)
        expected = _priced(rate, grp, [(c, s, 1) for (c, s) in k["lines"]])
        if expected and balance and expected > balance:
            expected = balance          # never worth more than the claim's open balance (a second payer's claim: the share left)
        age_now = _days(clock, t) or age
        top = max(lines, key=lambda kv: kv[1] or 0)[0][0] if lines else None
        lk0 = min(k["links"]) if k["links"] else None
        title = f"Never left EMA: {word} since {clock}: {label}"
        if not fresh:
            title = unanswered.last_word_title(word, as_of, grp, label)
        if k["facility"]:
            title = "ASC facility claim: " + title
        (out if fresh else old).append(_proto(
            "NOT_SENT", "denial", "high" if age_now > 30 else "medium", "correct_and_resubmit", title,
            id_signal="EMA_OPEN_CLAIM", key_parts=(k["claim_id"] or key,),
            claim={"patient_control_number": k["claim_id"], "payer_name": k["payer"], "payer_group": grp, "payer_kind": kind,
                   "service_date": days_[0], "year": days_[0][:4], "procedure_code": top, "charge_cents": balance or None},
            expected=expected, shortfall=expected, deadline=file_by,
            basis=f"Send it so that it reaches the payer by this date: {limit}",
            evidence={"codes": codes, "lines": [[c, s, v] for (c, s), v in lines], "ema_status": word,
                      "status_source": st["source"], "status_as_of": st["as_of"], "since": clock, "since_basis": clock_basis,
                      "days_waiting": age_now, "balance_cents": balance, "ema_links": sorted(k["links"]), "not_sent": True,
                      **({"entered_on": fc} if fc else {}), **({"first_answered": second} if second else {})},
            hint=(_paid_elsewhere_note(_paid_elsewhere_other([(lk, svc, cpt) for lk in k["links"] for (cpt, svc) in k["lines"]],
                                                             paid_other))
                  or f"EMA shows the claim as {word} since {clock}: send it, or fix what holds it") if fresh
            else unanswered.last_word_hint(word, as_of, grp), left_ar=None if fresh else _left_ar(conn, k, as_of),
            link=lk0, heir_keys=[("EMA_OPEN_CLAIM", f"link:{lk}") for lk in sorted(k["links"])] if k["claim_id"] else []))
    return out


def _left_ar(conn: sqlite3.Connection, k: dict, as_of: str) -> str | None:
    """The day of an A/R report of the claim's own service year, newer than its status (`as_of`), that no longer holds the claim (`k`:
    _status_claims), or None: nothing of it is open there, so EMA's last word on it says nothing any more."""
    if "ar" in k["sources"]:
        return None
    years = {svc[:4] for (_c, svc) in k["lines"] if svc}
    days = [str(conn.execute("SELECT MAX(as_of) FROM ema_ar WHERE svc_year = ?", (y,)).fetchone()[0] or "")[:10] for y in years]
    return min(days) if days and min(days) > str(as_of)[:10] else None


def rejected_claims(conn: sqlite3.Connection, *, today: str | None = None, rate: Callable | None = None,
                    skip_claim_ids: Iterable[str] = (), old: list | None = None) -> list[dict]:
    """C3f: claims the A/R (or Production) newest calls Rejected that the weekly exports did not already list: one
    REJECTED_PRE_PAYER item each, keyed EMA_OPEN_CLAIM by the claim id, dated by the first-filing limit. The status must
    be at most 14 days old. `old` takes the claims left out only because it is older (as not_sent's)."""
    _prepare(conn)
    t = _today(today)
    skip = {x for x in skip_claim_ids if x}
    claims = _status_claims(conn, "rejected")
    if not claims:
        return []
    statuses = claim_statuses(conn, claim_ids=[k["claim_id"] for k in claims.values() if k["claim_id"]],
                              links=[lk for k in claims.values() for lk in k["links"]])
    # guard JLM (C14): a claim its payer answered on an 835 all the same reached the payer: its lines are the 835's own items
    answered = stakes.rejected_answered(conn, claims)
    _set_meta(conn, "ema:rejected_answered", {"n": len(answered), "at": t,
                                              "cents": sum(sum(v for v in claims[key]["lines"].values() if v) for key in answered),
                                              "keys": sorted(claims[key]["claim_id"] or key for key in answered)})
    first_charge = _first_charges(conn, [lk for k in claims.values() for lk in k["links"]])
    out = []
    for key, k in sorted(claims.items()):
        if k["claim_id"] and k["claim_id"] in skip:
            continue
        if key in answered:
            continue
        fc = min((first_charge[lk] for lk in k["links"] if lk in first_charge), default=None)
        st = statuses.get(k["claim_id"]) if k["claim_id"] else None
        if st is None:
            st = max((statuses[lk] for lk in k["links"] if lk in statuses), key=lambda s: _status_order(s["source"], s["as_of"]),
                     default=None)
        if st is None or st["class"] != "rejected":
            continue
        fresh = status_listed(st, t)
        if not fresh and old is None:
            continue
        days_ = sorted({svc for (_c, svc) in k["lines"] if svc})
        if not days_:
            continue
        grp, kind = k["group"] or "Unknown", k["kind"] or "other"
        file_by, limit = _filing(grp, kind, days_[0])
        codes = sorted({c for (c, _s) in k["lines"] if c})
        label = ", ".join(codes[:5]) + ("…" if len(codes) > 5 else "")
        expected = _priced(rate, grp, [(c, s, 1) for (c, s) in k["lines"]])
        balance = sum(v for v in k["lines"].values() if v)
        if expected and balance and expected > balance:
            expected = balance          # never worth more than the claim's open balance (a second payer's claim: the share left)
        soon = bool(file_by) and file_by <= (_add(t, 30) or "")
        title = (f"Rejected before reaching {grp} (EMA: {st['status']}): {label}" if fresh else
                 unanswered.last_word_title(st["status"], st["as_of"], grp, label))
        if k["facility"]:
            title = "ASC facility claim: " + title
        (out if fresh else old).append(_proto(
            "REJECTED_PRE_PAYER", "denial", "high" if soon else "medium", "correct_and_resubmit", title,
            id_signal="EMA_OPEN_CLAIM", key_parts=(k["claim_id"] or key,),
            claim={"patient_control_number": k["claim_id"], "payer_name": k["payer"], "payer_group": grp, "payer_kind": kind,
                   "service_date": days_[0], "year": days_[0][:4],
                   "procedure_code": max(k["lines"].items(), key=lambda kv: kv[1] or 0)[0][0],
                   "charge_cents": sum(v for v in k["lines"].values() if v) or None},
            expected=expected, shortfall=expected, deadline=file_by,
            basis=f"Correct it and send it again so that it reaches the payer by this date: {limit}",
            evidence={"codes": codes, "lines": [[c, s, v] for (c, s), v in sorted(k["lines"].items(), key=lambda kv: (kv[0][1] or "", kv[0][0] or ""))],
                      "ema_status": st["status"], "status_source": st["source"], "status_as_of": st["as_of"],
                      **({"entered_on": fc} if fc else {}), "ema_links": sorted(k["links"])},
            hint=None if fresh else unanswered.last_word_hint(st["status"], st["as_of"], grp),
            left_ar=None if fresh else _left_ar(conn, k, st["as_of"]), link=min(k["links"]) if k["links"] else None,
            heir_keys=[("EMA_OPEN_CLAIM", f"link:{lk}") for lk in sorted(k["links"])] if k["claim_id"] else []))
    return out


_LAST_POST: dict = {}


def _group_last_posting(conn: sqlite3.Connection) -> dict:
    """Each payer group's newest EMA insurance posting (from every check EMA posted)."""
    key = (id(conn), conn.total_changes)
    got = _LAST_POST.get(key)
    if got is None:
        got = {g: d for g, d in conn.execute("SELECT payer_group, MAX(last_posted) FROM ema_checks GROUP BY payer_group") if g}
        _LAST_POST.clear()
        _LAST_POST[key] = got
    return got


def _posts_every_month(conn: sqlite3.Connection, upto: str) -> set:
    """The payer groups whose postings in the year up to `upto` came 30 days apart or less (three posting days or more): for these alone, 30 days
    with nothing posted say that their postings may have stopped. A plan with a handful of patients posts nothing for months."""
    out = set()
    for g, first, last, n in conn.execute("""SELECT payer_group, MIN(last_posted), MAX(last_posted), COUNT(DISTINCT last_posted) FROM ema_checks
                                             WHERE last_posted > ? AND last_posted <= ? GROUP BY payer_group""", (_add(upto, -365), upto)):
        if g and n >= 3 and (_days(first, last) or 0) <= 30 * (n - 1):
            out.add(g)
    return out


def answers_through(conn: sqlite3.Connection, payer_group: str | None, newest_835: str | None, *,
                    today: str | None = None) -> str | None:
    """C3d: the day up to which a payer group's answers are known: the newest 835, or EMA's postings through Production's
    as_of less 8 days when Production is at most 14 days old and the group has an EMA insurance posting in the 30 days
    before that as_of (later of the two)."""
    _prepare(conn)
    fr = freshness(conn, today)
    prod = fr["production_as_of"]
    if not prod or not fr["production_fresh"]:
        return newest_835
    last = _by_group(_group_last_posting(conn), payer_group, None)
    if not last or last < (_add(prod, -30) or ""):
        return newest_835
    cand = _add(prod, -DEFAULT_LAG_P95)
    return max(x for x in (newest_835, cand) if x)


# A payer's reason as EMA's Production report holds it (ema_line_reasons, alias zr): a CARC with its group, or a remark code
# (RARC: N130, MA130, M80), which the report can only hold as an adjustment kind of its own (group '')
_REASON_SQL = "(zr.grp <> '' OR zr.code GLOB 'N[0-9]*' OR zr.code GLOB 'M[0-9]*' OR zr.code GLOB 'MA[0-9]*')"


def zero_answer_sql(y: str = "y", same_check: bool = True) -> str:
    """SQL that is true for a $0 row EMA posted under a check (ema_line_payments, alias `y`: a check number and no insurance
    money) that is a payer's $0 answer: one that carries its proof, an allowed amount on the row, or the payer's reason
    (a CARC of any group: a denial, the contractual write-down, the patient's share; or a remark code) posted on the same
    line that day. A bare $0 row (a batch check that lists a claim it does not pay: no reason, no allowed amount, no
    adjustment, nothing put on the patient) answers nothing: the claim may be paid weeks later on another check, or never.
    EMA posts a payment's reasons and adjustments as rows of their own, without the check number, on the same day, and
    repeats the line's allowed amount on each of its rows: an allowed amount says the payer adjudicated the line. A $0 row
    on a check of the payer that paid another line of the same EMA claim (the same check number and payer) is its answer
    too: the payer adjudicated the claim on that check and paid nothing on this line (a second payer that pays the
    procedures' coinsurance and not the visit's copay; review fx-ema-r1-4). A store whose summary keeps the routine
    reasons (CO-45, the patient's share) of only some lines reads a $0 answer whose only proof is one of those as bare
    until it holds it: the claim stays listed, never dropped. same_check=False leaves the same-check reading out (a caller
    that must tell a $0 row's own proof from its check's: detect.run_secondary_not_billed)."""
    check = (f" OR EXISTS (SELECT 1 FROM ema_line_payments zck WHERE zck.link = {y}.link AND zck.check_no = {y}.check_no "
             f"AND zck.payer = {y}.payer AND COALESCE(zck.ins_paid, 0) > 0)") if same_check else ""
    return (f"(COALESCE({y}.check_no, '') <> '' AND COALESCE({y}.ins_paid, 0) = 0 AND (COALESCE({y}.allowed, 0) <> 0 "
            f"OR EXISTS (SELECT 1 FROM ema_line_reasons zr WHERE zr.link = {y}.link AND zr.svc = {y}.svc AND zr.cpt = {y}.cpt "
            f"AND {_REASON_SQL} AND (zr.first_posted = {y}.posted OR zr.last_posted = {y}.posted)){check}))")


def answer_row_sql(y: str = "y", same_check: bool = True) -> str:
    """SQL that is true for an EMA payment row (ema_line_payments, alias `y`) that is a payer's answer: insurance money on
    it (a payment, or one taken back), or a $0 answer that carries its proof (zero_answer_sql)."""
    return f"(COALESCE({y}.ins_paid, 0) <> 0 OR {zero_answer_sql(y, same_check)})"


def line_answered_sql(l: str = "l") -> str:
    """SQL that is true for an EMA claim line (ema_lines, alias `l`) a payer answered, its bare $0 rows aside, from the
    line's own figures (the ledger keeps them for every line, whatever the store keeps of its reasons): insurance money on
    it, an adjustment, an allowed amount, or an answer row that is not a $0 row under a check (a payment, or the payer's
    reason posted on its own). A line whose only answers are $0 rows with none of these was not answered."""
    return (f"(COALESCE({l}.ins_paid, 0) <> 0 OR COALESCE({l}.contractual, 0) <> 0 OR COALESCE({l}.noncontractual, 0) <> 0 "
            f"OR COALESCE({l}.allowed, 0) <> 0 OR COALESCE({l}.ins_answer_rows, 0) > COALESCE({l}.zero_pay_rows, 0))")


def first_answer_days(conn: sqlite3.Connection, name: str = "ec_fa") -> str:
    """temp.<name> (link, svc, cpt, d): the day each EMA claim line was first answered by a payer, its bare $0 rows aside
    (the never-answered rule's predicates: an answer row, answer_row_sql, insurance money or a $0 row under a check with
    its proof; or the payer's reason posted on the line, a CARC of any group or a remark code). A line no payer answered
    has no row. Returns the table's name."""
    conn.execute(f"DROP TABLE IF EXISTS temp.{name}")
    conn.execute(f"""CREATE TEMP TABLE {name} AS SELECT link, svc, cpt, MIN(d) AS d FROM (
                     SELECT y.link AS link, y.svc AS svc, y.cpt AS cpt, y.posted AS d FROM ema_line_payments y
                     WHERE {answer_row_sql('y')}
                     UNION ALL
                     SELECT zr.link, zr.svc, zr.cpt, zr.first_posted FROM ema_line_reasons zr WHERE {_REASON_SQL})
                     WHERE d IS NOT NULL GROUP BY link, svc, cpt""")
    conn.execute(f"CREATE INDEX temp.ix_{name} ON {name}(link, svc, cpt)")
    return name


def _bare_zero_rows(conn: sqlite3.Connection, links: Iterable[int]) -> dict[int, dict]:
    """The first bare $0 row (zero_answer_sql's placeholder) EMA posted on each of these EMA claims, and the money on the
    patient's side of the claim: {link: {'on', 'check_tail', 'patient_cents'}}, for the item's note."""
    out: dict[int, dict] = {}
    lks = sorted({int(x) for x in links if x is not None})
    for part in _chunks(lks):
        _temp(conn, "ec_bz", ["link INTEGER PRIMARY KEY"], [(x,) for x in part])
        for lk, posted, chk in conn.execute(f"""SELECT y.link, y.posted, y.check_no FROM temp.ec_bz b JOIN ema_line_payments y ON y.link = b.link
                    WHERE COALESCE(y.check_no, '') <> '' AND COALESCE(y.ins_paid, 0) = 0 AND NOT {zero_answer_sql('y')}
                    ORDER BY y.link, y.posted, y.check_no"""):
            if lk not in out:
                out[lk] = {"on": posted, "check_tail": _tail(chk)}
    _drop(conn, "ec_bz")
    for lk, cents in _patient_cents(conn, out).items():
        out[lk]["patient_cents"] = cents
    return out


def _patient_cents(conn: sqlite3.Connection, links: Iterable[int]) -> dict[int, int]:
    """The money on the patient's side of each of these EMA claims (paid by the patient, or written off there): whether the
    payer may have put the amount on the patient, for a bare $0 row's note. {link: cents}."""
    out: dict[int, int] = {}
    for part in _chunks(sorted({int(x) for x in links if x is not None})):
        _temp(conn, "ec_ps", ["link INTEGER PRIMARY KEY"], [(x,) for x in part])
        for lk, cents in conn.execute("""SELECT l.link, SUM(COALESCE(l.pat_paid_joined, 0) + COALESCE(l.pat_adj_joined, 0))
                                         FROM temp.ec_ps x JOIN ema_lines l ON l.link = x.link GROUP BY l.link"""):
            out[lk] = int(cents or 0)
    _drop(conn, "ec_ps")
    return out


def bare_zero_note(z: dict | None) -> str | None:
    """The item's note for a claim whose only answer in EMA is a bare $0 row (and the patient's side of it)."""
    if not z:
        return None
    note = (f"EMA shows a $0 row for this claim on a check (ending {z.get('check_tail') or '?'}, posted {z.get('on')}) with no "
            "reason, allowed amount or adjustment, and the remittance behind it is not on file: what the payer answered is not known "
            "here. Open that posting in EMA, or look it up on the payer's portal, and read the answer before anything is sent again")
    if (z.get("patient_cents") or 0) > 0:
        note += (f". EMA shows {_usd(z['patient_cents'])} paid by the patient or written off on the patient's side of this claim: "
                 "if the payer's answer put the amount on the patient, the claim is done")
    return note


# ------------------------------------------------------------------------------------- the part of a service a line bills
_REMEMBERED: dict = {}
REMEMBER_SECONDS = 600


def remembered(conn: sqlite3.Connection, name: str, marks: Sequence[str], make: Callable[[sqlite3.Connection], Any]) -> Any:
    """`make(conn)`, a figure of whole tables that only an analysis changes, kept in this process between page openings: opening one
    item read two of them again each time, a second of the second and a half it took on a practice's store (24 Dec 2026). Kept for one
    store file while `marks` (cheap questions about what it reads) answer the same, REMEMBER_SECONDS at most. Every opening has a
    connection of its own, which fills its own working tables first, so what a connection has written says nothing. A store in memory
    (the serverless host, whose one process also analyses) is read each time."""
    path = next((r[2] for r in conn.execute("PRAGMA database_list") if r[1] == "main"), "")
    if not path:
        return make(conn)
    seen = (path, tuple(tuple(r) for q in marks for r in conn.execute(q)))
    got = _REMEMBERED.get(name)
    if got is None or got[0] != seen or time.monotonic() - got[1] > REMEMBER_SECONDS:
        got = _REMEMBERED[name] = (seen, time.monotonic(), make(conn))
    return got[2]


def split_codes_kept(conn: sqlite3.Connection) -> frozenset[str]:
    """split_codes for a page opening one item (remembered)."""
    marks = [f"SELECT COUNT(*), MAX(rowid) FROM {t}" for t in ("lines", "lines_837", "ema_rows") if _table(conn, t)]
    return remembered(conn, "split_codes", marks, split_codes)


def split_codes(conn: sqlite3.Connection) -> frozenset[str]:
    """The codes the practice bills in parts: those that any line on the remittances, the 837s or EMA's weekly charge
    exports carries with a 26 or a TC. Only a line of one of these can be for a part of a service; every other code is
    billed whole, and its part needs no looking up."""
    codes: set[str] = set()
    for table, code, where in (("lines", "procedure_code", ""), ("lines_837", "procedure_code", ""),
                               ("ema_rows", "cpt", "family = 'charge_lines' AND ")):
        if not _table(conn, table):
            continue
        for c, m in conn.execute(f"""SELECT DISTINCT {code}, modifiers FROM {table}
                                     WHERE {where}(modifiers LIKE '%26%' OR modifiers LIKE '%TC%')"""):
            if c and component_of(m):
                codes.add(str(c).strip().upper())
    return frozenset(codes)


def own_part(parts: Iterable[str] | None) -> str:
    """The part of a service a claim's own line bills, from what line_parts found for it: the one part named; the whole
    service ('') when nothing names it, or when it bills both parts."""
    got = set(parts or ())
    return next(iter(got)) if len(got) == 1 else ""


def other_parts(parts: Iterable[str] | None, same_charge_as: str | None = None) -> set[str]:
    """The parts another claim's line answers, from what line_parts found for it. One nothing names is UNKNOWN_PART,
    unless its charge equals the claim's own line's (same_charge_as: that line's part): then it is the same service billed
    again, or the claim's own EMA claim, and answers that part (the practice charges each part its own fee)."""
    if parts:
        return set(parts)
    return {same_charge_as} if same_charge_as is not None else {UNKNOWN_PART}


def line_charges(conn: sqlite3.Connection, keys: Iterable[tuple]) -> dict[tuple, int]:
    """EMA's charge on each of these claim lines (link, date, code): {(link, date, code): cents}."""
    out: dict[tuple, int] = {}
    want = sorted({(int(k[0]), str(k[1])[:10], k[2]) for k in keys if k and k[0] is not None and k[1] and k[2]})
    for part in _chunks(want):
        _temp(conn, "ec_lch", ["link INTEGER", "svc TEXT", "cpt TEXT"], part, ["link, svc, cpt"])
        for lk, svc, cpt, chg in conn.execute("""SELECT l.link, l.svc, l.cpt, l.charges FROM temp.ec_lch x
                                                 JOIN ema_lines l ON l.link = x.link AND l.svc = x.svc AND l.cpt = x.cpt"""):
            out[(lk, svc, cpt)] = chg or 0
    _drop(conn, "ec_lch")
    return out


def line_parts(conn: sqlite3.Connection, keys: Iterable[tuple], codes: Iterable[str] | None = None) -> dict[tuple, frozenset]:
    """The parts of a service (26, TC, or '' for the whole) that EMA claim lines (link, date, code) bill, as the files that
    carry a line's modifiers say (EMA's Production report has none): the 837 lines, the remittances' lines and EMA's weekly
    charge lines of the claims EMA ties to the EMA claim (the A/R's claim id, else the claim-link map's claim id, else
    every claim of the bill the map gives it). Only lines of the codes billed in parts (`codes`, default split_codes) are
    looked up; a line nothing names is left out: its part is not known. {(link, date, code): frozenset of parts}."""
    codes = split_codes(conn) if codes is None else frozenset(codes)
    want = sorted({(int(k[0]), str(k[1])[:10], k[2]) for k in keys if k and k[0] is not None and k[1] and k[2] in codes})
    if not want:
        return {}
    links = sorted({k[0] for k in want})
    ids: dict[int, set] = defaultdict(set)
    bills: dict[int, set] = defaultdict(set)
    for part in _chunks(links):
        _temp(conn, "ec_lp", ["link INTEGER PRIMARY KEY"], [(x,) for x in part])
        if _table(conn, "ema_claim_links"):
            for lk, cid, bill in conn.execute("""SELECT link, claim_id, bill FROM ema_claim_links
                                                 WHERE link IN (SELECT link FROM temp.ec_lp) AND claim_id IS NOT NULL"""):
                ids[lk].add(cid)
                if bill:
                    bills[lk].add(bill)
        if _table(conn, "ema_link_map"):
            for lk, cid, bill in conn.execute("""SELECT link, claim_id, bill FROM ema_link_map
                                                 WHERE link IN (SELECT link FROM temp.ec_lp) AND COALESCE(conflict, 0) = 0"""):
                if cid:
                    ids[lk].add(cid)
                if bill:
                    bills[lk].add(bill)
    _drop(conn, "ec_lp")
    # a claim EMA ties by its bill alone: every claim of that bill on file
    by_bill = sorted({b for lk in links if not ids.get(lk) for b in bills.get(lk, ())})
    of_bill: dict[str, set] = defaultdict(set)
    for part in _chunks(by_bill):
        rows = [(b, b + "~") for b in part]
        _temp(conn, "ec_lb", ["bill TEXT PRIMARY KEY", "hi TEXT"], rows)
        for table in ("claims", "claims_837"):
            if _table(conn, table):
                for b, pcn in conn.execute(f"""SELECT x.bill, c.patient_control_number FROM temp.ec_lb x JOIN {table} c
                                               ON c.patient_control_number >= x.bill AND c.patient_control_number < x.hi"""):
                    if _bill(pcn) == b:
                        of_bill[b].add(pcn)
        if _table(conn, "ema_rows"):
            for b, cid in conn.execute("""SELECT DISTINCT x.bill, e.claim_id FROM temp.ec_lb x JOIN ema_rows e ON e.bill_id = x.bill
                                          WHERE e.family = 'charge_lines' AND e.claim_id IS NOT NULL"""):
                of_bill[b].add(cid)
    _drop(conn, "ec_lb")
    for lk in links:
        if not ids.get(lk):
            for b in bills.get(lk, ()):
                ids[lk] |= of_bill.get(b, set())
    claims = sorted({c for v in ids.values() for c in v})
    found: dict[tuple, set] = defaultdict(set)          # (claim id, date, code) -> parts
    for part in _chunks(claims):
        _temp(conn, "ec_lc", ["cid TEXT PRIMARY KEY"], [(x,) for x in part])
        srcs = []
        if _table(conn, "lines_837") and _table(conn, "claims_837"):
            srcs.append("""SELECT l.patient_control_number, SUBSTR(COALESCE(l.service_date, c8.service_date), 1, 10), l.procedure_code, NULL,
                                  l.modifiers FROM temp.ec_lc x JOIN lines_837 l ON l.patient_control_number = x.cid
                           JOIN claims_837 c8 ON c8.claim_837_key = l.claim_837_key""")
        if _table(conn, "lines") and _table(conn, "claims"):
            srcs.append("""SELECT c.patient_control_number, SUBSTR(COALESCE(l.service_date, c.statement_from), 1, 10), l.procedure_code,
                                  l.original_procedure_code, l.modifiers FROM temp.ec_lc x JOIN claims c ON c.patient_control_number = x.cid
                           JOIN lines l ON l.claim_key = c.claim_key""")
        if _table(conn, "ema_rows"):
            srcs.append("""SELECT e.claim_id, SUBSTR(e.service_date, 1, 10), e.cpt, NULL, e.modifiers FROM ema_rows e
                           WHERE e.family = 'charge_lines' AND e.claim_id IN (SELECT cid FROM temp.ec_lc)""")
        for sql in srcs:
            for cid, svc, code, ocode, mods in conn.execute(sql):
                for cd in {code, ocode} - {None, ""}:
                    if cd in codes and svc:
                        found[(cid, svc, cd)].add(component_of(mods))
    _drop(conn, "ec_lc")
    out: dict[tuple, frozenset] = {}
    for lk, svc, cpt in want:
        got = set()
        for cid in ids.get(lk, ()):
            got |= found.get((cid, svc, cpt), set())
        if got:
            out[(lk, svc, cpt)] = frozenset(got)
    return out


def _separate_checks(conn: sqlite3.Connection) -> None:
    conn.execute("DROP TABLE IF EXISTS temp.ec_sp")
    conn.execute("""CREATE TEMP TABLE ec_sp AS SELECT check_no, payer FROM ema_checks WHERE cause = 'separate_payee'""")
    conn.execute("CREATE INDEX temp.ix_ec_sp ON ec_sp(check_no, payer)")


def _lone_named_otherwise(claim: dict, ema_who: tuple) -> bool:
    """Whether the only EMA claim of a claim's content names another patient than the claim's own evidence does (catch-up
    review A-1): both sides give keyed persons (name and birth date) and share none, or, where either gives no person,
    both give keyed names and share none. The rule that chooses among several EMA claims of the content, applied to one.
    With nothing to compare on either side, the EMA claim is taken as it always was. ema_who: (EMA's persons, EMA's
    names) on that EMA claim's lines."""
    persons, names = set(claim.get("persons") or ()), set(claim.get("names") or ())
    pp, nn = ema_who
    if persons and pp:
        return not (pp & persons)
    if names and nn:
        return not (nn & names)
    return False


CLOSED_SLACK_CENTS = 100            # a visit with no more than a dollar open is closed (_visit_closed)


def _visit_closed(conn: sqlite3.Connection, link: int, sent: str | None, open_cents: int) -> dict | None:
    """How EMA shows a visit closed after its claim went to the second payer, for a claim that payer never answered; None while
    a dollar of it is open, or where nothing was taken off since the claim went out and the first payer last answered.
    {'on': the day of the last adjustment, 'cents': what the reasons posted last came to, 'codes', 'by': 'contractual', or
    'write_off' where a reason that is no contractual one is among them}. EMA's summary keeps one sum a reason, so a reason
    posted on several days counts whole: the words that name it say the reason and the day, and the amount only for a write-off."""
    if open_cents > CLOSED_SLACK_CENTS or not sent:
        return None
    first = conn.execute("SELECT MAX(posted) FROM ema_line_payments WHERE link = ? AND COALESCE(role, '') <> 'secondary'", (link,)).fetchone()[0]
    rows = conn.execute("""SELECT grp, code, MAX(last_posted), SUM(COALESCE(contractual, 0)), SUM(COALESCE(noncontractual, 0)) FROM ema_line_reasons
                           WHERE link = ? AND COALESCE(grp, '') NOT IN ('', 'PR') GROUP BY grp, code""", (link,)).fetchall()
    rows = [r for r in rows if r[2] and (r[3] or 0) + (r[4] or 0) > 0]
    on = max((str(r[2])[:10] for r in rows), default=None)
    if not on or on <= str(sent)[:10] or first and on <= str(first)[:10]:
        return None
    last = [r for r in rows if str(r[2])[:10] == on]
    off = [r for r in last if (r[4] or 0) > 0]
    got = off or last
    return {"on": on, "by": "write_off" if off else "contractual", "codes": sorted(f"{r[0]}-{r[1]}" for r in got),
            "cents": int(sum((r[4] if off else r[3]) or 0 for r in got))}


def claim_answers(conn: sqlite3.Connection, claims: list[dict]) -> dict:
    """C3e: whether EMA shows each claim answered after it was sent. claims: [{'claim_id', 'sent', 'lines': [(svc, cpt,
    charge cents)], 'payer_group', 'later_payer', 'persons', 'names'}]. The claim's EMA claim is found by its claim id (the
    A/R's pairs), else its bill (the map), else the content bridge: the claim's (date, code, charge) rows equal the charge
    rows of exactly one link that is not the ASC's facility claim, with the payer group agreeing (E8), unless that link
    names another patient than the claim's own evidence does (_lone_named_otherwise: 'named_otherwise' then gives it as
    context); among several, the one whose patient is the claim's. Answered means a net insurance payment, a
    $0 answer (a $0 row under a check that carries its proof: zero_answer_sql) or a payer's non-routine reason, posted after
    the claim was sent, on that EMA claim. A bare $0 row answers nothing: the first one after the send is kept for the
    item's note ('bare_zero'). Payments under the ASC's separate-payee checks never count, and a status alone never answers.
    A claim sent to the visit's second payer (its 837 sent it as a later payer's, 'later_payer', or its payer is its EMA
    claim's secondary payer and not its first), whichever bridge found its EMA claim, is answered only by that payer's own
    postings, and comes with 'second_payer' and what the first payer left, what EMA leaves open and what the patient paid on
    the visit (gapfix G6 and its review r1-1, r2-4), and 'closed' where EMA's books closed the visit after it went out
    (_visit_closed): no answer, and the states read it.
    Returns {claim_id: {'answered', 'how', 'on', 'paid_cents', 'link', 'bridge', 'bare_zero'}}, and 'candidates' (how many
    EMA claims share its content) for a claim the content bridge could not choose among several, 'named_otherwise' (the
    lone EMA claim of its content, which names another patient) for one it would not take."""
    _prepare(conn)
    out: dict = {}
    items = [c for c in claims if c.get("claim_id")]
    _separate_checks(conn)
    for part in _chunks(items):
        found: dict[str, tuple] = {}
        several: dict[str, int] = {}        # claim id -> EMA claims of its content when none could be chosen ('candidates')
        named_otherwise: dict[str, int] = {}    # claim id -> the only EMA claim of its content, which names another patient
        second_of: set[str] = set()         # claims found through their EMA claim's second payer
        groups_of: dict = {}                # payer name -> group, for the EMA claims' second payers
        _temp(conn, "ec_ca", ["cid TEXT PRIMARY KEY", "sent TEXT", "grp TEXT"],
              [(c["claim_id"], c.get("sent"), c.get("payer_group")) for c in part])
        agg: dict[tuple, int] = defaultdict(int)       # (claim id, date, code) -> charge: EMA keeps one line per date and code
        for c in part:
            for ln in c.get("lines") or []:
                if ln and len(ln) >= 3 and ln[0] and ln[1]:
                    agg[(c["claim_id"], ln[0], ln[1])] += int(ln[2] or 0)
        rows = [(cid, svc, cpt, chg) for (cid, svc, cpt), chg in sorted(agg.items())]
        _temp(conn, "ec_cl", ["cid TEXT", "svc TEXT", "cpt TEXT", "charge INTEGER"], rows, ["cid", "svc, cpt, charge"])
        for cid, lk in conn.execute("""SELECT a.cid, k.link FROM temp.ec_ca a JOIN ema_claim_links k ON k.claim_id = a.cid
                                       WHERE k.link IS NOT NULL AND rw_is_facility(k.claim_id) = 0
                                         AND k.link NOT IN (SELECT link FROM ema_link_map WHERE COALESCE(facility, 0) = 1)"""):
            found[cid] = (lk, "claim_id")
        for cid, lk in conn.execute("""SELECT a.cid, MIN(m.link) FROM temp.ec_ca a JOIN ema_link_map m ON m.bill = rw_bill(a.cid)
                                       AND COALESCE(m.conflict, 0) = 0 AND COALESCE(m.facility, 0) = 0 GROUP BY a.cid"""):
            if cid not in found and lk is not None:
                found[cid] = (lk, "bill")
        # a claim found by its claim id or its bill that went to the visit's second payer: its 837 sent it as a later payer's,
        # or its payer is its EMA claim's secondary payer and not its first. Whichever bridge found the EMA claim, the first
        # payer's postings there never answer it (gapfix review r2-4: the bill bridge handed such a claim its EMA claim with
        # no mark, and the first payer's payment, or the practice's write-off under its name, answered the claim to the
        # second payer, which left every list and count)
        by_id = [(cid, lk) for cid, (lk, b) in found.items() if b in ("claim_id", "bill")]
        if by_id:
            heads: dict[int, tuple] = {}
            for lpart in _chunks(sorted({lk for _c, lk in by_id})):
                _temp(conn, "ec_sl", ["link INTEGER PRIMARY KEY"], [(x,) for x in lpart])
                for lk, grp, second in conn.execute("""SELECT link, MAX(payer_group), MAX(secondary_payer) FROM ema_lines
                                                       WHERE link IN (SELECT link FROM temp.ec_sl) GROUP BY link"""):
                    heads[lk] = (grp, second)
            mine_of = {c["claim_id"]: c for c in part}
            for cid, lk in by_id:
                c, (grp, second) = mine_of[cid], heads.get(lk, (None, None))
                mine = c.get("payer_group")
                # (never when the claim's payer is EMA's first payer for the visit: EMA's postings under the first payer are
                # then its own, whatever place an 837 gave it)
                if mine and grp and _same_payer(grp, mine):
                    continue
                if c.get("later_payer") or (mine and second and _same_payer(_second_group(conn, second, groups_of), mine)):
                    second_of.add(cid)
                    found[cid] = (lk, found[cid][1] + "_secondary")
        need = {c["claim_id"]: c for c in part if c["claim_id"] not in found}
        if need:
            n_keys = Counter(r[0] for r in rows if r[0] in need)
            hits = conn.execute("""SELECT x.cid, l.link, COUNT(*), MAX(l.payer_group), MAX(l.secondary_payer) FROM temp.ec_cl x
                                   JOIN ema_lines l ON l.svc = x.svc AND l.cpt = x.cpt AND l.charges = x.charge
                                   WHERE COALESCE(l.facility, 0) = 0 AND (COALESCE(l.flags, 0) & 17) = 0
                                   GROUP BY x.cid, l.link""").fetchall()
            cand = [h for h in hits if h[0] in need and h[2] == n_keys.get(h[0])]
            links = sorted({h[1] for h in cand})
            charge_lines: dict[int, int] = {}
            for lpart in _chunks(links):
                _temp(conn, "ec_bl", ["link INTEGER PRIMARY KEY"], [(x,) for x in lpart])
                for lk, n in conn.execute("""SELECT link, COUNT(*) FROM ema_lines WHERE link IN (SELECT link FROM temp.ec_bl)
                                             AND COALESCE(charges, 0) > 0 GROUP BY link"""):
                    charge_lines[lk] = n
            by_claim: dict[str, list] = defaultdict(list)
            by_second: dict[str, list] = defaultdict(list)     # EMA claims whose SECOND payer is the claim's (gapfix G6)
            for cid, lk, n, grp, second in cand:
                if charge_lines.get(lk) != n:
                    continue
                if not need[cid].get("payer_group") or not grp or _same_payer(grp, need[cid]["payer_group"]):
                    by_claim[cid].append(lk)
                elif second and _same_payer(_second_group(conn, second, groups_of), need[cid]["payer_group"]):
                    by_second[cid].append(lk)
            # a claim sent to the visit's second payer: EMA files the visit under its first payer (its lines carry the
            # primary's group) and names the claim's payer as the secondary. With no EMA claim of the claim's own payer,
            # such a claim is its EMA claim, chosen as any other (one, or the patient's one among several); only that
            # second payer's own postings then answer it (below: the first payer's never do)
            for cid, lks in by_second.items():
                if cid not in by_claim:
                    by_claim[cid] = lks
                    second_of.add(cid)
            # several EMA claims of the same content that day (patients seen for the same visit at the same fee): the one
            # whose patient is the claim's (its keyed name with the birth date where both give one, else the keyed name: the
            # claim's own evidence, its 837 first) is its EMA claim, when exactly one is (the release's August 2026 hand
            # test: such claims were chased as never answered while EMA showed them paid)
            # (the same rule judges a lone EMA claim of the content: one that names another patient is not the claim's,
            # catch-up review A-1, below)
            named = {cid: lks for cid, lks in by_claim.items() if need[cid].get("persons") or need[cid].get("names")}
            many = {cid: lks for cid, lks in named.items() if len(lks) > 1}
            who_of: dict[int, tuple] = {}
            for lpart in _chunks(sorted({lk for lks in named.values() for lk in lks})):
                _temp(conn, "ec_bw", ["link INTEGER PRIMARY KEY"], [(x,) for x in lpart])
                for lk, per, nk in conn.execute("SELECT link, person, name_key FROM ema_lines WHERE link IN (SELECT link FROM temp.ec_bw)"):
                    pp, nn = who_of.setdefault(lk, (set(), set()))
                    if per is not None:
                        pp.add(per)
                    if nk is not None:
                        nn.add(nk)
            for cid, lks in by_claim.items():
                tag = "_secondary" if cid in second_of else ""
                if len(lks) == 1:
                    if cid in named and _lone_named_otherwise(need[cid], who_of.get(lks[0], (set(), set()))):
                        # the only EMA claim of the content names another patient than the claim's own evidence (its 837
                        # names its patient since READ_VERSION 2): not its own, so another patient's payment never answers
                        # it and another patient's unanswered claim is not hidden behind it. The claim is then one whose
                        # EMA claim was not found: listed when due, else counted with its dollars
                        named_otherwise[cid] = lks[0]
                        continue
                    found[cid] = (lks[0], "content" + tag)
                elif cid in many:
                    persons, names = set(need[cid].get("persons") or ()), set(need[cid].get("names") or ())
                    mine = [lk for lk in lks if (who_of.get(lk, (set(), set()))[0] & persons) or
                            (not (persons and who_of.get(lk, (set(), set()))[0]) and who_of.get(lk, (set(), set()))[1] & names)]
                    if len(mine) == 1:
                        found[cid] = (mine[0], "content_patient" + tag)
                if cid not in found and len(lks) > 1:
                    several[cid] = len(lks)
        for c in part:
            cid = c["claim_id"]
            got = found.get(cid)
            res = {"answered": False, "how": None, "on": None, "paid_cents": 0, "link": got[0] if got else None,
                   "bridge": got[1] if got else None, "bare_zero": None}
            if not got and several.get(cid):
                res["candidates"] = several[cid]       # EMA claims of its content, none chosen (the unseen count's 'ambiguous')
            if not got and cid in named_otherwise:
                res["named_otherwise"] = named_otherwise[cid]   # the lone EMA claim of its content, another patient's (context)
            if got and cid in second_of:
                res["second_payer"] = True             # found through its EMA claim's second payer: only its postings answer it
                # what the first payer left (the charge less insurance's payments and contractual adjustments: the second
                # payer's share), what EMA leaves open now, after any write-off the practice made, which says nothing of
                # what the second payer owes, and what the patient paid on the visit's lines (the share the practice holds
                # already: review r1-1)
                left, bal, pat = conn.execute("""SELECT COALESCE(SUM(COALESCE(charges, 0) - COALESCE(ins_paid, 0) - COALESCE(contractual, 0)), 0),
                                                        COALESCE(SUM(COALESCE(balance, 0)), 0), COALESCE(SUM(COALESCE(pat_paid_joined, 0)), 0)
                                                 FROM ema_lines WHERE link = ?""", (got[0],)).fetchone()
                res["first_left_cents"], res["open_cents"] = max(0, int(left or 0)), int(bal or 0)
                res["pat_paid_cents"] = max(0, int(pat or 0))
                closed = _visit_closed(conn, got[0], c.get("sent"), int(bal or 0))
                if closed:
                    res["closed"] = closed
            out[cid] = res
        _temp(conn, "ec_al", ["cid TEXT", "link INTEGER", "sent TEXT", "sec INTEGER"],
              [(cid, lk, next((c.get("sent") for c in part if c["claim_id"] == cid), None) or "", 1 if cid in second_of else 0)
               for cid, (lk, _b) in found.items()], ["link"])
        # a claim found through its EMA claim's second payer is answered by that payer's own postings only (a posting EMA
        # files under the line's secondary payer; a reason posted under that payer's name): the first payer's payment, $0
        # answer or reason, even after the send, is the first payer's answer, never the second payer's (gapfix G6, the guard)
        own = "(a.sec = 0 OR y.role = 'secondary')"
        for cid, posted, cents, chk, zero, proof in conn.execute(f"""SELECT a.cid, y.posted, y.ins_paid, y.check_no,
                    y.check_no <> '' AND COALESCE(y.ins_paid, 0) = 0, {zero_answer_sql('y')}
                    FROM temp.ec_al a JOIN ema_line_payments y ON y.link = a.link
                    WHERE y.posted > a.sent AND {own}
                      AND NOT EXISTS (SELECT 1 FROM temp.ec_sp s WHERE s.check_no = y.check_no AND s.payer = y.payer)
                    ORDER BY y.posted, y.check_no, y.svc, y.cpt"""):
            r = out[cid]
            if zero:
                if not proof:
                    if r["bare_zero"] is None:      # a check that lists the claim and pays nothing, with no reason: no answer
                        r["bare_zero"] = {"on": posted, "check_tail": _tail(chk)}
                elif not r["answered"]:
                    r.update(answered=True, how="zero_check", on=posted)
            else:
                r["paid_cents"] += cents or 0
        for cid, r in out.items():
            if r["paid_cents"] > 0 and r["how"] != "paid":
                first = conn.execute(f"""SELECT MIN(y.posted) FROM temp.ec_al a JOIN ema_line_payments y ON y.link = a.link
                                        WHERE a.cid = ? AND y.posted > a.sent AND COALESCE(y.ins_paid, 0) > 0 AND {own}
                                        AND NOT EXISTS (SELECT 1 FROM temp.ec_sp s WHERE s.check_no = y.check_no AND s.payer = y.payer)""",
                                     (cid,)).fetchone()[0]
                if not r["answered"] or (first and first <= (r["on"] or "9999")):
                    r.update(answered=True, how="paid", on=first)
        for cid, posted in conn.execute(f"""SELECT a.cid, MIN(z.first_posted) FROM temp.ec_al a JOIN ema_line_reasons z ON z.link = a.link
                    WHERE z.first_posted > a.sent AND z.grp NOT IN ('', 'PR') AND z.reason_class NOT IN ({_routine_sql()})
                      AND (a.sec = 0 OR z.payer IN (SELECT l2.secondary_payer FROM ema_lines l2 WHERE l2.link = a.link
                                                    AND l2.svc = z.svc AND l2.cpt = z.cpt))
                    GROUP BY a.cid"""):
            r = out[cid]
            if not r["answered"] or (posted and posted < (r["on"] or "9999")):
                r.update(answered=True, how="carc", on=posted)
    _drop(conn, "ec_ca", "ec_cl", "ec_bl", "ec_al", "ec_sp")
    # the patient's side of each claim left with only a bare $0 row, for the item's note
    links = {r["link"] for r in out.values() if not r["answered"] and r["bare_zero"] and r["link"] is not None}
    if links:
        cents = _patient_cents(conn, links)
        for r in out.values():
            if not r["answered"] and r["bare_zero"] and r["link"] in cents:
                r["bare_zero"]["patient_cents"] = cents[r["link"]]
    return out


def _routine_sql() -> str:
    return ",".join(f"'{c}'" for c in ROUTINE_CLASSES)


def answered_in_part(conn: sqlite3.Connection, links: Iterable[int]) -> dict[int, dict]:
    """NA9: the EMA claims among these that a payer answered on some lines and left others unanswered. {link: {'open':
    {(date, code): balance cents}, 'codes': the answered lines' codes, 'lines': [[code, date]] answered, 'on': the newest
    answer's day, 'check_tail': its check's last four letters or digits, 'paid_cents': insurance money on the claim}}. The
    newest answer (NEW-5) is the one the rest may still come with, and the one a biller reads first; it is the claim's own
    payer's where that payer answered at all (a second payer's later payment answers nothing the first payer left open),
    as the check for a line left unpaid dates it (E2, _left_unpaid).
    A line is answered when line_answered_sql reads it so, or an answer row (answer_row_sql: a $0 row under the check that
    paid another line of the claim is that payer's answer for this one) or the payer's reason (a CARC of any group, a
    remark code) is posted on it. A line is left unanswered when none of that is on it, it was charged $1 or more and
    billed to insurance (a line EMA charged to the patient alone, a cosmetic one say, is no insurer's to answer: it was
    listed for the payer), its balance is above $0, nothing is paid or adjusted on the patient's side of it (the payer's
    answer may have put it on the patient: E2's guard), and its code is not one payers fold into another or leave off by
    policy (POLICY_CODES). The
    caller waits UNPAID_WAIT_DAYS after that answer before it lists a claim no list held (EMA posts the rest of an
    answer within weeks, and a payer may hold one line for its records: E2's wait). A claim
    with a line whose balance is below $0 is never read in part: a payment above its line's charge most likely covers the
    other lines too (EMA posting a whole check on one line: the fix_risk of NA9), and the credit check reads that claim;
    neither is one whose balance is $0 or less. A payment below its line's charge with no write-down, no reason and no
    patient share beside it, part of the charge still open, may be a whole check too (NEW-4), and nothing in EMA can tell:
    the claim stays, and 'no_write_down' names those lines' codes for the item's words."""
    out: dict[int, dict] = {}
    for lines, posts, reasoned in _posted_on_lines(conn, links):
        for lk, ls in lines.items():
            if any(ln[3] < 0 for ln in ls) or sum(ln[3] for ln in ls) <= 0:
                continue
            answered, open_, answers, whole = [], {}, [], set()
            for svc, cpt, chg, bal, paid, ans, first, pat, cut, ins in ls:
                got = posts.get((lk, svc, cpt)) or []
                if ans or got:
                    answered.append((cpt, svc))
                    answers += got or [(str(first or "")[:10], "", False)]
                    if 0 < paid < chg and bal > 0 and not cut and not pat and (lk, svc, cpt) not in reasoned:
                        whole.add(cpt)
                elif chg >= 100 and bal > 0 and ins and not pat and str(cpt or "").strip().upper() not in POLICY_CODES:
                    open_[(svc, cpt)] = bal
            if not answered or not open_:
                continue
            on, chk, _sec = max([a for a in answers if not a[2]] or answers, key=lambda a: (a[0], bool(a[1]), a[1]))
            out[lk] = {"open": open_, "codes": sorted({c for c, _d in answered if c}),
                       "lines": [[c, d] for c, d in sorted(answered, key=lambda x: (x[1] or "", x[0] or ""))],
                       "on": on or None, "check_tail": _tail(chk) if chk else None,
                       "paid_cents": sum(ln[4] for ln in ls), **({"no_write_down": sorted(whole)} if whole else {})}
    return out


def _posted_on_lines(conn: sqlite3.Connection, links: Iterable[int]) -> Iterator[tuple[dict, dict, set]]:
    """What EMA's reports hold on every line of these EMA claims, CHUNK claims at a time: ({link: [(date, code, charge,
    balance, insurance paid, answered as line_answered_sql reads it, first insurance posting, money on the patient's side,
    money written down, billed to insurance)]}, {(link, date, code): [(day, check, the second payer's)] each answer posted on
    the line}, the lines a payer's reason is posted on)."""
    lks = sorted({int(x) for x in links if x is not None})
    for part in _chunks(lks):
        _temp(conn, "ec_ip", ["link INTEGER PRIMARY KEY"], [(x,) for x in part])
        lines: dict[int, list] = defaultdict(list)
        for lk, svc, cpt, chg, bal, paid, ans, first, pat, cut, ins in conn.execute(
                f"""SELECT l.link, l.svc, l.cpt, COALESCE(l.charges, 0), COALESCE(l.balance, 0), COALESCE(l.ins_paid, 0),
                           {line_answered_sql('l')}, l.first_ins_posting,
                           COALESCE(l.pat_paid_joined, 0) <> 0 OR COALESCE(l.pat_adj_joined, 0) <> 0,
                           COALESCE(l.contractual, 0) <> 0 OR COALESCE(l.noncontractual, 0) <> 0, COALESCE(l.ins_charges, 0) > 0
                    FROM temp.ec_ip x JOIN ema_lines l ON l.link = x.link"""):
            lines[lk].append((svc, cpt, int(chg or 0), int(bal or 0), int(paid or 0), bool(ans), first, bool(pat), bool(cut), bool(ins)))
        # (link, date, code): each answer posted on the line, (its day, its check, whether it is the second payer's)
        posts: dict[tuple, list] = defaultdict(list)
        reasoned: set[tuple] = set()
        for lk, svc, cpt, posted, chk, role in conn.execute(
                f"""SELECT y.link, y.svc, y.cpt, y.posted, y.check_no, y.role FROM temp.ec_ip x JOIN ema_line_payments y ON y.link = x.link
                    WHERE {answer_row_sql('y')}"""):
            posts[(lk, svc, cpt)].append((str(posted or "")[:10], chk or "", role == "secondary"))
        for lk, svc, cpt, first, last, second in conn.execute(
                f"""SELECT zr.link, zr.svc, zr.cpt, zr.first_posted, zr.last_posted,
                           COALESCE(zr.payer, '') <> '' AND zr.payer = COALESCE(l.secondary_payer, '')
                    FROM temp.ec_ip x JOIN ema_line_reasons zr ON zr.link = x.link
                    LEFT JOIN ema_lines l ON l.link = zr.link AND l.svc = zr.svc AND l.cpt = zr.cpt WHERE {_REASON_SQL}"""):
            # one row holds a reason of both payers (a CO-45 each posted): a last day the second payer answered on is its own
            theirs = {d for d, _chk, sec in posts[(lk, svc, cpt)] if sec}
            day = last if str(last or "")[:10] not in theirs else first
            posts[(lk, svc, cpt)].append((str(day or "")[:10], "", bool(second)))
            reasoned.add((lk, svc, cpt))
        _drop(conn, "ec_ip")
        yield lines, posts, reasoned


def lines_left_open(conn: sqlite3.Connection, links: Iterable[int]) -> dict[int, dict[tuple, int | None]]:
    """NA1: every line of these EMA claims as EMA leaves it, {link: {(date, code): balance cents, or None}}: its balance
    where it is open and no payer's answer is posted on it, by the tests of a claim answered in part (answered_in_part: no
    payment, $0 answer or reason, nothing on the patient's side, billed to insurance, a balance above $0); None where EMA
    shows it answered or settled. On a claim with a line whose balance is below $0, or with no balance left, every line reads
    None: the payment above that line's charge most likely covers the others, and the credit check reads the claim."""
    out: dict[int, dict[tuple, int | None]] = {}
    for lines, posts, _reasoned in _posted_on_lines(conn, links):
        for lk, ls in lines.items():
            whole = any(ln[3] < 0 for ln in ls) or sum(ln[3] for ln in ls) <= 0
            out[lk] = {(svc, cpt): (bal if bal > 0 and ins and not ans and not pat and not whole and not posts.get((lk, svc, cpt)) else None)
                       for svc, cpt, _chg, bal, _paid, ans, _first, pat, _cut, ins in ls}
    return out


# ------------------------------------------------------------------------------- NA1: the lines a remittance leaves out
ANSWERS_AS_PRIMARY = frozenset({"1", "4", "19"})     # CLP02: the payer processed the claim as its primary, or denied it
NEVER_CHASED = frozenset({"99024"})                  # a visit inside a surgery's global period: no payer pays it on its own


def _remits_of_bills(conn: sqlite3.Connection, bills: Iterable[str]) -> dict[str, list[dict]]:
    """Every remittance claim on file for these bills, whatever submission it answers and whoever sent it (a superseded copy
    aside), with its service lines: {bill: [{'key', 'status', 'name', 'id', 'group', 'kind', 'on', 'check', 'charge', 'paid',
    'lines': [(date, code, the code billed, part, modifiers, charge, paid)]}]}. A line's date is the one detection gives it
    (archive.LINE_DAY_SQL): its own, else its one-day service period's, else its claim's one-day statement's; None for a line
    dated only by a period of several days."""
    from .archive import LINE_DAY_SQL
    from .codes import payer_group_kind
    out: dict[str, list[dict]] = defaultdict(list)
    who: dict[tuple, tuple] = {}
    for part in _chunks(sorted({b for b in bills if b})):
        _temp(conn, "ec_lo", ["bill TEXT PRIMARY KEY", "hi TEXT"], [(b, b + "~") for b in part])
        at: dict[str, dict] = {}
        for (b, ck, pcn, status, name, pid, cfi, on, chk, tchk, chg, paid, line, day, code, ocode, mods, omods, lchg, lpaid) in conn.execute(
                f"""SELECT b.bill, cl.claim_key, cl.patient_control_number, cl.claim_status_code, cl.payer_name, cl.payer_id,
                           cl.claim_filing_indicator, cl.payment_date, cl.trace_number, t.trace_number, cl.charge_cents, cl.paid_cents,
                           l.line_key, {LINE_DAY_SQL}, l.procedure_code, l.original_procedure_code, l.modifiers, l.original_modifiers,
                           l.charge_cents, l.paid_cents
                    FROM temp.ec_lo b JOIN claims cl ON cl.patient_control_number >= b.bill AND cl.patient_control_number < b.hi
                    JOIN transactions t ON t.transaction_key = cl.transaction_key
                    LEFT JOIN lines l ON l.claim_key = cl.claim_key
                    WHERE COALESCE(t.superseded, 0) = 0"""):
            r = at.get(ck)
            if r is None:
                if _bill(pcn) != b:
                    continue                # (another id that only begins as this bill does)
                if (name, cfi) not in who:
                    who[(name, cfi)] = payer_group_kind(name, cfi)
                grp, kind = who[(name, cfi)]
                r = at[ck] = {"key": ck, "status": str(status or ""), "name": name, "id": pid, "group": grp, "kind": kind,
                              "on": str(on or "")[:10], "check": chk or tchk, "charge": chg, "paid": int(paid or 0), "lines": []}
                out[b].append(r)
            if line is not None:
                r["lines"].append((str(day)[:10] if day else None, code, ocode, component_of(omods if ocode and omods else mods),
                                   f"{mods or ''} {omods or ''}", int(lchg or 0), int(lpaid or 0)))
    _drop(conn, "ec_lo")
    return out


def _billed_on_bills(conn: sqlite3.Connection, bills: Iterable[str]) -> dict[str, list[tuple]]:
    """Every service the practice's own records bill under these bills, on any submission: the lines of the 837s that went out
    (voids left out) and EMA's Production lines the claim map gives the bill: {bill: [(date, code, cents, part, modifiers, or
    None where the source carries none)]}."""
    out: dict[str, list[tuple]] = defaultdict(list)
    has_837, has_ema = _table(conn, "lines_837") and _table(conn, "claims_837"), _table(conn, "ema_lines")
    for part in _chunks(sorted({b for b in bills if b})):
        _temp(conn, "ec_bo", ["bill TEXT PRIMARY KEY", "hi TEXT"], [(b, b + "~") for b in part])
        if has_837:
            for b, pcn, day, code, cents, mods in conn.execute(
                    """SELECT b.bill, l.patient_control_number, COALESCE(l.service_date, c8.service_date), l.procedure_code, l.charge_cents,
                              l.modifiers
                       FROM temp.ec_bo b JOIN lines_837 l ON l.patient_control_number >= b.bill AND l.patient_control_number < b.hi
                       JOIN claims_837 c8 ON c8.claim_837_key = l.claim_837_key
                       WHERE TRIM(COALESCE(c8.frequency_code, '')) <> '8'"""):
                if code and _bill(pcn) == b:
                    out[b].append((str(day)[:10] if day else None, code, abs(int(cents or 0)), component_of(mods), str(mods or "")))
        if has_ema:
            for b, day, code, cents in conn.execute("""SELECT bill, svc, cpt, charges FROM ema_lines
                                                       WHERE bill IN (SELECT bill FROM temp.ec_bo) AND COALESCE(map_method, '') <> 'conflict'"""):
                out[b].append((day, code, int(cents or 0), "", None))
    _drop(conn, "ec_bo")
    return out


def _adjusted_beyond_lines(conn: sqlite3.Connection, remits: Iterable[dict]) -> dict[str, tuple[int, int]]:
    """What each of these remittance claims (_remits_of_bills) accounts for beyond the lines it names: {claim key: (cents of its
    charge that no line of it carries and that it paid or adjusted at the claim's level, cents it paid above its lines'
    payments, interest aside)}. A claim's charge is its payment and every adjustment, its lines' and its own (the 835's own
    balancing rule), so what its lines leave of both is money it decided for a service it does not name. Its adjustments are
    read once, for these claims alone (the compact store has no index on them)."""
    mine = {r["key"]: r for r in remits}
    if not mine:
        return {}
    _temp(conn, "ec_ab", ["ck TEXT PRIMARY KEY"], [(k,) for k in sorted(mine)])
    whole: Counter = Counter()          # the claim-level adjustments
    less: Counter = Counter()           # ... the negative ones (interest the payer added: CO-225 and the like)
    on_lines: Counter = Counter()
    for ck, line, cents in conn.execute("""SELECT claim_key, line_key, amount_cents FROM adjustments
                                           WHERE claim_key IN (SELECT ck FROM temp.ec_ab)"""):
        if line is None:
            whole[ck] += int(cents or 0)
            less[ck] += min(0, int(cents or 0))
        else:
            on_lines[ck] += int(cents or 0)
    _drop(conn, "ec_ab")
    out = {}
    for ck, r in mine.items():
        charged, paid = sum(ln[5] for ln in r["lines"]), sum(ln[6] for ln in r["lines"])
        spare = (r["paid"] - paid) + whole[ck] - (charged - paid - on_lines[ck])
        more = spare if r["charge"] is None else min(spare, int(r["charge"]) - charged)
        out[ck] = (max(0, more), max(0, (r["paid"] - paid) + less[ck]))
    return out


PATIENTS_REASONS = frozenset({"PR-1", "PR-2", "PR-3"})         # a line's price on the patient: deductible, coinsurance, copay


def _in_the_exports(conn: sqlite3.Connection, services: set[tuple]) -> dict[tuple, dict]:
    """What EMA's weekly exports show of these services, {(bill, date, code)}, on any submission of the bill: {service:
    {'parts' the parts of it a payer answered there, 'since' whether that answer settles it and Production has not been the
    later word: it is older than that answer, or does not show the service open with nothing posted, 'words' the answer in
    words (None for a voided charge)}}. An answer there is an ERA line EMA holds for the service (paid, cut or denied; a bare
    $0 row that gives no reason answers nothing, as in EMA's ledger), or an insurer's payment that stands on it: the newest
    export's figure on its charge, or its payment rows, less those taken back. A claim-status row's denial may be of the
    claim's other line: it decides nothing here. The answer's remittance may never have reached this store. What the payer
    allowed settles the service ('settled', its parts): an insurer's payment nobody took back, an ERA line with money on it
    (the export's figure there is what the payer paid and what it left to the patient together), or the patient's share (PR-1,
    2 or 3). A denial, a reduction to $0 or a payment taken back settles nothing: no other list has it, so the service stays
    owed and its answer is read first. A service whose every charge the exports list was voided is owed by nobody. A service
    Production still shows open after that has an answer nobody posted, or was charged again: it is owed, and what the
    exports show is read first."""
    if not services or not _table(conn, "ema_rows"):
        return {}
    from .detect import INSURER_PAYMENT
    dated = _table(conn, "ema_sources")
    _temp(conn, "ec_xd", ["svc TEXT PRIMARY KEY"], [(d,) for d in sorted({s[1] for s in services})])
    _temp(conn, "ec_xc", ["cpt TEXT PRIMARY KEY"], [(c,) for c in sorted({s[2] for s in services})])
    got: dict[tuple, dict] = {}
    for cid, fam, act, item, svc, cpt, mods, units, cents, carc, ins, paid, cut, method, day, made, src in conn.execute(
            f"""SELECT e.claim_id, e.family, LOWER(COALESCE(e.activity_type, '')), COALESCE(e.bill_item_id, ''), e.service_date, e.cpt,
                       e.modifiers, e.units, e.charges_cents, e.carc, e.insurance_payments_cents, e.payments_cents, e.adjustments_cents,
                       e.payment_method,
                       SUBSTR(COALESCE(e.transaction_date, e.posted_date, ''), 1, 10), {"COALESCE(s.created_at, '')" if dated else "''"},
                       COALESCE(e.source_name, '')
                FROM ema_rows e {"LEFT JOIN ema_sources s ON s.sha256 = e.source_sha256" if dated else ""}
                WHERE e.family IN ('era_lines', 'charge_lines') AND e.claim_id IS NOT NULL
                  AND e.service_date IN (SELECT svc FROM temp.ec_xd) AND e.cpt IN (SELECT cpt FROM temp.ec_xc)"""):
        k = (_bill(cid), svc, cpt)
        if k not in services:
            continue
        x = got.setdefault(k, {"era": set(), "on": "", "reasons": set(), "share": set(), "lines": set(), "rows": set(), "charge": {},
                               "charged": {}, "voids": {}})
        part = component_of(mods)
        if fam == "era_lines":
            if carc or paid or cut:
                x["era"].add(part)
                x["reasons"] |= {carc} - {None, ""}
                x["on"] = max(x["on"], day)
                # (one row for each reason, the line's money on every one: each amount of a day once. A charge put on the patient
                # as not covered, PR-96 or PR-204, is a denial, whatever money its row names)
                if not str(carc or "").startswith("PR-") or carc in PATIENTS_REASONS:
                    x["lines"].add((part, day, int(paid or 0)))
                if carc in PATIENTS_REASONS:
                    x["share"].add((part, day, carc, int(cut or 0)))
        elif "void" in act and "payment" not in act and "adjust" not in act:         # a voided charge (not a voided payment)
            x["voids"][item] = max(day, x["voids"].get(item, ""))
        elif act == "charge":
            x["charged"][item] = max(day, x["charged"].get(item, ""))
            if ins is not None:                 # the newest export's figure for this charge, as Detector.load reads it
                same, now = (part, mods, abs(units or 0), abs(cents or 0)), (made, src, int(ins))
                x["charge"][same] = max(now, x["charge"].get(same, now))
        elif "payment" in act:
            # (signed: a payment taken back cancels the one posted before it; the same row in two exports is one)
            of = ins if ins is not None else paid if "patient" not in act and INSURER_PAYMENT.search(f"{act} {method or ''}") else 0
            if of:
                x["rows"].add((part, act, day, int(of)))
                x["on"] = max(x["on"], day)
    _drop(conn, "ec_xd", "ec_xc")
    if not got:
        return {}
    _temp(conn, "ec_xb", ["bill TEXT PRIMARY KEY"], [(b,) for b in sorted({k[0] for k in got})])
    still = {tuple(r) for r in conn.execute(
        f"""SELECT bill, svc, cpt FROM ema_lines WHERE bill IN (SELECT bill FROM temp.ec_xb) AND COALESCE(map_method, '') <> 'conflict'
              AND COALESCE(balance, 0) > 0 AND NOT {line_answered_sql('ema_lines')}""")} if _table(conn, "ema_lines") else set()
    _drop(conn, "ec_xb")
    as_of = freshness(conn)["production_as_of"] or ""
    out = {}
    for k, x in got.items():
        on_charge, rows, lines, share = Counter(), Counter(), Counter(), Counter()
        for same, (_made, _src, cents) in x["charge"].items():
            on_charge[same[0]] += cents
        for p, _act, _day, cents in x["rows"]:
            rows[p] += cents
        for p, _day, cents in x["lines"]:
            lines[p] += cents
        for p, _day, _carc, cents in x["share"]:
            share[p] += cents
        back = {p for p, cents in rows.items() if cents <= 0}           # an insurer's payment, taken back since
        settled = {p for c in (on_charge, rows) for p, cents in c.items() if cents > 0} | {
            p for c in (lines, share) for p, cents in c.items() if cents > 0 and p not in back}
        parts = x["era"] | settled
        ids = {i: d for i, d in x["charged"].items() if i} or x["charged"]
        # (a voided charge that carries an id is that one; one without was voided unless it was charged again after)
        live = [i for i, d in ids.items() if i not in x["voids"] or (not i and x["voids"][i] < d)]
        if parts:
            paid = max(0, sum(on_charge.values()), sum(rows.values()))
            allowed = max(sum(lines.values()), sum(share.values()))
            money = f"{_usd(allowed)} allowed" + (", taken back since" if back and not settled else "") if allowed > paid else f"{_usd(paid)} paid"
            out[k] = {"parts": parts, "settled": settled, "since": bool(settled) and (k not in still or x["on"] > as_of),
                      "words": f"EMA's weekly export shows the payer's answer on {k[2]}{' of ' + x['on'] if x['on'] else ''} "
                               f"({', '.join([*sorted(x['reasons']), money])})"}
        elif ids and not live and (k not in still or max(x["voids"].values()) > as_of):
            every = {"", *COMPONENTS}
            out[k] = {"parts": every, "settled": every, "since": True, "words": None}
    return out


def left_out_by_835(conn: sqlite3.Connection, claims: Iterable[dict], *,
                    not_primary: Iterable[str] = ()) -> tuple[dict, list[tuple]]:
    """NA1: the services of these claims that their payer's remittance leaves out. The payer answered the claim, as its
    primary, on some of its lines, and no remittance on file answers the others: no payment, no denial, no reason anywhere.
    Every rule that reads an answer by the whole claim took such a line for answered.
    claims: {'key', 'bill', 'lines': [(date, code, cents, part, modifiers)] every service the claim bills, and one of 'own'
    (whether a payer, by its group, name and id, is the claim's own) and 'group' (its own payer's group); with neither, the
    payer that answered the bill as its primary is; 'first_send': the first day the files on hand show the bill sent, by any
    submission; 'want': the (date, code) services asked about, where not all (EMA shows the others settled)}. The caller's own
    keys pass through: each result holds its claim as 'claim'.
    not_primary: bills no payer answered as their primary though a remittance reads so (a coordination denial its payer then
    answered as secondary: detect._cob_only).
    Returns ({key: what was answered}, [(claim, date, code, part, cents, reason)] the services set aside):
      {'source': '835', 'open': {(date, code, part): cents} the services left out, 'codes' and 'lines' [[code, date]] the ones
       its remittances answer, 'on' and 'check_tail' the newest answer's day and the last four of its check, 'first_on' the
       first one's day, 'paid_cents' the payer's payments on the bill, 'payer_group', 'payer_kind', 'payer_name', 'payer_id',
       'other_codes' [[code, cents]] services it answers that the practice never billed, 'paid_beyond_cents' money it paid
       above the lines it names, 'in_exports' {(date, code, part): what EMA's weekly exports show of it (_in_the_exports)}}.
    A service is answered, whatever the amount, when any remittance of the bill (any submission, any payer, a reversal too)
      - names it: its date and its code, the one billed (SVC06) or the one paid, for its own part (part_fits). A line with no
        date of its own has its one-day service period's or its claim's one-day statement's (archive.LINE_DAY_SQL);
      - names its code on a day the claim did not bill that code for (NA10: the payer dated it otherwise);
      - answers a claim of the bill with no service line at all (a whole claim paid or denied);
      - answers its charge: a line under a code nobody billed, of its own charge exactly; charges above those the claim billed
        for the lines the payer names, together exactly its own or all the left-out services' (the payer put it into another
        line); or the same at the claim's level (_adjusted_beyond_lines). Only an exact amount: any other leaves it open, and
        the item names what to check first.
    A code the remittance names under a period of several days, with no day, may be the claim's or not: nothing can tell, so
    it is set aside ('undated'), never listed. So are the services of a bill only another payer answered as primary, or
    nobody did ('other_payer'), of a bill whose payer's answers name nothing the practice billed ('other_lines'), and of a
    bill first answered before its 'first_send' ('before_files': it went out before the claim files on hand begin, and its
    other answers may be older than the remittances too).
    A charge under $1 and a 99024 are never owed. A G2211 is owed only beside an office visit of its day billed without
    modifier 25 (Medicare's rule, which payers follow), on the remittance and on every 837 of the bill; one whose visit
    nothing shows is set aside ('g2211_unsure')."""
    from itertools import islice
    not_primary = set(not_primary)
    out: dict = {}
    aside: list[tuple] = []

    def set_aside(c: dict, services: dict, why: str) -> None:
        aside.extend((c, *k, cents, why) for k, cents in services.items() if c.get("want") is None or k[:2] in c["want"])
    held: list[tuple] = []      # (claim, its remittances, its own payer's answers and payments, {service: cents} still left out)
    feed = iter(claims)
    while True:
        batch = list(islice(feed, CHUNK))
        if not batch:
            break
        remits = _remits_of_bills(conn, {c["bill"] for c in batch})
        for c in batch:
            rs = remits.get(c["bill"])
            if not rs or any(not r["lines"] and r["status"] in ANSWERS_AS_PRIMARY for r in rs):
                continue
            billed: Counter = Counter()
            for day, code, cents, part, _mods in c["lines"]:
                billed[(day, code, part)] += int(cents or 0)
            parts: dict[tuple, set] = defaultdict(set)      # (date, code) -> the parts of it some remittance line answers
            days: dict[str, set] = defaultdict(set)         # code -> the days remittance lines name it for
            for r in rs:
                for day, code, ocode, part, _mods, _chg, _paid in r["lines"]:
                    for cd in {code, ocode} - {None, ""}:
                        parts[(day, cd)].add(part)
                        days[cd].add(day)
            mine: dict[str, set] = defaultdict(set)
            for day, code, _part in billed:
                mine[code].add(day)
            left = {k: cents for k, cents in billed.items()
                    if k[0] and cents >= 100 and k[1] not in NEVER_CHASED and not part_fits(k[2], parts.get(k[:2]) or ())
                    and not any(d is not None and d not in mine[k[1]] for d in days.get(k[1]) or ())}
            if not left:
                continue
            is_own = c.get("own") or ((lambda g, _n, _i, grp=c["group"]: _same_payer(g, grp)) if c.get("group") else (lambda *_x: True))
            theirs = [r for r in rs if is_own(r["group"], r["name"], r["id"])] if c["bill"] not in not_primary else []
            own = [r for r in theirs if r["status"] in ANSWERS_AS_PRIMARY]
            if not own:
                set_aside(c, left, "other_payer")
                continue
            if c.get("first_send") and any(r["on"] and r["on"] < c["first_send"] for r in rs
                                           if r["status"] in ANSWERS_AS_PRIMARY or r["status"] == "22"):
                set_aside(c, left, "before_files")
                continue
            for k in [k for k in left if None in (days.get(k[1]) or ())]:
                set_aside(c, {k: left.pop(k)}, "undated")
            if left:
                paid = sum(r["paid"] for r in theirs if r["status"] in ANSWERS_AS_PRIMARY or r["status"] == "22")
                held.append((c, rs, own, paid, left))
    if not held:
        return out, aside
    shown = _in_the_exports(conn, {(h[0]["bill"], *k[:2]) for h in held for k in h[4]})
    known = _billed_on_bills(conn, {h[0]["bill"] for h in held})
    beyond = _adjusted_beyond_lines(conn, (r for h in held for r in h[2]))
    for c, rs, own, paid, left in held:
        billed = known.get(c["bill"], []) + list(c["lines"])
        services = {(day, code) for day, code, *_x in billed}
        codes = {code for _day, code in services}
        # what its own payer's answers name of what the practice billed: (the remittance's date, the code billed)
        told = [(r, {(ln[0] or "", next(cd for cd in (ln[2], ln[1]) if cd in codes)) for ln in r["lines"] if {ln[1], ln[2]} & codes})
                for r in own]
        told = [(r, names) for r, names in told if names]
        if not told:
            set_aside(c, left, "other_lines")
            continue

        def answer(cents: int, day: str | None = None) -> bool:
            """Exactly one service left out has this charge (that day's, when the line names a day), or all of them together."""
            fit = [k for k, v in left.items() if v == cents and (day is None or k[0] == day)]
            if len(fit) == 1:
                left.pop(fit[0])
            elif cents == sum(left.values()):
                left.clear()
            else:
                return False
            return True
        charged = {k: 0 for k in services}
        for day, code, cents, _part, _mods in c["lines"]:
            charged[(day, code)] += int(cents or 0)
        others: dict[str, int] = {}
        for r in rs:
            if not left:
                break
            if r["status"] not in ANSWERS_AS_PRIMARY:
                continue
            extra, on_service = 0, Counter()
            for day, code, ocode, _part, _mods, cents, _paid in r["lines"]:
                names = [cd for cd in (ocode, code) if cd]
                if any(cd in codes for cd in names):
                    of = next(((day, cd) for cd in names if (day, cd) in services), None)
                    if of:
                        on_service[of] += cents
                    continue
                if cents <= 0 or answer(cents, day):
                    continue
                extra += cents
                if names and any(r is x for x in own):
                    others[names[0]] = max(cents, others.get(names[0], 0))
            extra += sum(max(0, cents - charged[of]) for of, cents in on_service.items() if charged[of])
            if left and extra > 0:
                answer(extra)
        for r in own:
            if left and beyond[r["key"]][0] > 0:
                more = beyond[r["key"]][0]
                if more >= sum(left.values()):
                    left.clear()
                else:
                    answer(more)
        for k in [k for k in left if k[1] == "G2211"]:
            # (its visit's modifiers: on the remittances' lines, on the 837s' and, for a claim with an 837, on its own)
            visits = [m for day, code, _c, _p, m in billed if day == k[0] and code in EM_CODES] \
                + [ln[4] for r in rs for ln in r["lines"] if ln[0] == k[0] and (ln[1] in EM_CODES or ln[2] in EM_CODES)]
            if any("25" in re.findall(r"[A-Za-z0-9]{2}", m or "") for m in visits):
                left.pop(k)
            elif not any(m is not None for m in visits):
                set_aside(c, {k: left.pop(k)}, "g2211_unsure")
        left = {k: cents for k, cents in left.items() if c.get("want") is None or k[:2] in c["want"]}
        if not left:
            continue
        said = {k: dict(x, since=x["since"] and part_fits(k[2], x["settled"])) for k in left for x in [shown.get((c["bill"], *k[:2]))]
                if x and part_fits(k[2], x["parts"])}
        newest = max((r for r, _names in told), key=lambda r: (r["on"], str(r["check"] or "")))
        done = sorted(set().union(*(names for _r, names in told)))
        paid_more = max(beyond[r["key"]][1] for r in own)
        out[c["key"]] = {
            "claim": c, "source": "835", "open": left, "codes": sorted({cd for _d, cd in done}), "lines": [[cd, d] for d, cd in done],
            "on": newest["on"] or None, "first_on": min(r["on"] for r, _names in told) or None,
            "check_tail": _tail(newest["check"]) or None, "paid_cents": paid,
            "payer_group": newest["group"], "payer_kind": newest["kind"], "payer_name": newest["name"], "payer_id": newest["id"],
            **({"in_exports": said} if said else {}),
            **({"other_codes": [[cd, cents] for cd, cents in sorted(others.items())]} if others else {}),
            **({"paid_beyond_cents": paid_more} if paid_more >= 100 else {})}
    return out, aside


def still_left_out(ip: dict, open_: dict, shown: dict) -> dict:
    """One claim of left_out_by_835 for the services still asked about (`open_`), with what EMA's weekly exports show of them
    (`shown`, its 'in_exports') in words, for the item to say first (left_out_check_first)."""
    words = [x["words"] for k, x in sorted(shown.items()) if k in open_ and x["words"]]
    return dict({k: v for k, v in ip.items() if k != "in_exports"}, open=open_, **({"in_exports": words} if words else {}))


def answered_in_part_words(ip: dict, grp: str, label: str) -> str:
    """The never-answered item's words for a claim its payer answered in part (answered_in_part): what was answered and
    when, and that its answer (the EOB) is read before anything is sent again. For a line the payer's remittance leaves out
    (left_out_by_835, NA1) the answer is on file and names no such line: the payer is asked to process it."""
    if ip.get("source") == "835":
        chk = f" (check ending {ip['check_tail']})" if ip.get("check_tail") else ""
        first = left_out_check_first(ip, label)
        return (f"The remittance of {ip.get('on') or 'a day it does not give'}{chk} from {grp} answers {', '.join(ip.get('codes') or [])} "
                f"and does not name {label}, and no other remittance on file answers it"
                + ("; nothing is posted in EMA for it either" if ip.get("open_in_ema") else "")
                + f": ask {grp} whether it has {label} on this claim and to process it, or {left_out_send_words(ip, label)}"
                + (f". {first}" if first else ""))
    acodes = ", ".join(ip.get("codes") or []) or "part of the claim"
    chk = f" (check ending {ip['check_tail']})" if ip.get("check_tail") else ""
    whole = whole_check_words(ip, label)
    return (f"{grp} answered {acodes} on {ip.get('on') or 'a day EMA does not show'}{chk}, and no payment, $0 answer or reason code is "
            f"posted in EMA for {label}: read that answer (the EOB) first. If it paid or denied {label}, post it in EMA; if it left "
            f"{label} off, ask {grp} to process it, or send a corrected claim" + (f". {whole}" if whole else ""))


def left_out_send_words(ip: dict, label: str) -> str:
    """NA1: what is sent for a line the payer's remittance leaves out, when the payer has no record of it: a corrected claim
    that lists the whole visit (it replaces the first), or a new claim for that line alone where the payer is Medicare,
    which takes no corrected claim."""
    if ip.get("payer_kind") == "medicare":
        return f"send a new claim for {label} alone (Medicare takes no corrected claim)"
    return "send a corrected claim that lists every service of the visit"


def left_out_ema_calls(st: dict) -> dict | None:
    """NA1: EMA's word for a claim (claim_statuses) whose payer answered its other lines on a remittance, where that word is
    the first thing to read (left_out_check_first): Rejected or not sent (a corrected claim that never reached the payer),
    Denied (the payer's answer may be in EMA), or a remittance Ready for Posting (it may be a newer one). None for any other:
    a claim called paid was paid on those lines. A status alone never takes a line off the list."""
    cls = "ready" if er._status_word(st.get("status")) == "ready for posting" else st.get("class")
    if cls not in ("not_sent", "rejected", "denied", "ready"):
        return None
    return {"status": str(st.get("status") or "").strip(), "class": cls, "as_of": str(st.get("as_of") or "")[:10]}


def left_out_check_first(ip: dict, label: str) -> str | None:
    """NA1: what to read before anything is asked or sent for a line the payer's remittance does not name: the answer EMA's
    weekly exports show on it (_in_the_exports), what may be its answer in the remittance itself (a code it answers that the
    practice never billed, or money it paid above the lines it names), and EMA's word for the claim since
    (left_out_ema_calls)."""
    others = ", ".join(f"{code} ({_usd(cents)})" for code, cents in ip.get("other_codes") or [])
    calls = ip.get("ema_calls") if isinstance(ip.get("ema_calls"), dict) else {}
    on = f" (its report of {calls['as_of']})" if calls.get("as_of") else ""
    said = [f"{'. '.join(ip['in_exports'])}: read it in EMA first" if ip.get("in_exports") else None,
            f"The payer also answers {others}, which this claim did not bill: check first whether that is its answer for {label}"
            if others else None,
            f"EMA calls the claim {calls['status']}{on}: read why in EMA first, since a claim sent again may never have reached the payer"
            if calls.get("class") == "rejected" else None,
            f"EMA shows the claim as {calls['status']}{on}: a corrected claim may still be in EMA, so send it first, or fix what holds it"
            if calls.get("class") == "not_sent" else None,
            f"EMA calls the claim {calls['status']}{on}: look in EMA for the payer's answer on {label} first"
            if calls.get("class") == "denied" else None,
            f"EMA holds a remittance for the claim {calls['status']}{on}: open it first and see whether it answers {label}"
            if calls.get("class") == "ready" else None,
            f"The payer paid {_usd(ip['paid_beyond_cents'])} more on the claim than the lines it names: check first whether that is "
            f"for {label}" if ip.get("paid_beyond_cents") else None]
    return ". ".join(x for x in said if x) or None


def whole_check_words(ip: dict, label: str) -> str | None:
    """NEW-4: the warning for a claim whose payment EMA posted on one line with no write-down or patient share beside it: the
    payer's whole check may be on that line, the open line's payment in it. None when the posting shows its split."""
    codes = ", ".join(ip.get("no_write_down") or [])
    return (f"EMA shows the payment on {codes} with no write-down or patient share beside it: the check may have paid {label} too"
            if codes else None)


def unanswered_claims(conn: sqlite3.Connection, *, today: str | None = None, skip_claim_ids: Iterable[str] = (),
                      rate: Callable | None = None, parts: Callable | None = None, keep_skipped: bool = False,
                      unseen: bool = False, in_part: Callable | None = None, left_out: Callable | None = None,
                      elsewhere: list | None = None, other_bill: list | None = None) -> list[dict]:
    """G8: claims no payer answered, found in Production (the A/R lists only 30 days of activity). One NO_ANSWER item per
    EMA claim when all hold: it has insurance charge rows (no product or patient-only rows); no insurance payment, $0
    answer or reason code was ever posted on it (line_answered_sql: a bare $0 row under a check, with no reason, allowed
    amount or adjustment, is no answer, and the item says EMA shows one), or one was posted on some of its lines and
    others are left unanswered (answered_in_part, NA9: the item is for those lines alone, and says what was answered and
    when; while that answer is under UNPAID_WAIT_DAYS old the proto is marked 'in_part_waits', and the caller lists it
    only when its item is on record from an earlier run); its balance is above $0; its status is not one
    of the not-sent, rejected or voided classes; no remittance answers it (none on its bill, by the map, and no 835 line for
    its patient, date, code and part of the service), or its payer's remittance answers other lines of its bill and leaves
    some of its own out (left_out_by_835, NA1: the item is for those lines alone, when EMA leaves them open too; the same
    60 days after that answer, 'in_part_waits'); it is due (first charge posting + the longer of NO_ANSWER_DAYS and the group's p95
    from charge to first answer) by Production's as_of, however old Production is today (29 Dec 2026: a report that runs past the
    day the answer was due shows that none came by then, as silence.py reads it); the payer group has an EMA insurance posting in
    the 30 days before that as_of. A claim that fails only that last test, or that came due after a Production report more than 14
    days old ends, is not listed: its payer's postings may have stopped, or EMA may have posted its answer since. It comes back
    marked 'unseen' with the reason (production_stale: due since the old report's as_of, and by today; payer_quiet: the group posted
    nothing in those 30 days; never for a claim EMA last called Rejected or unsent, which never reached the payer: NA7; nor for one
    that has waited LONGEST_WAIT days for a payer that seldom posts at all: _posts_every_month), when the
    caller asks for them (unseen=True: the detection run), so that it counts each with its
    dollars (meta ema:unanswered_unseen) unless its item is on record (NA4: before, such a claim was skipped and counted
    nowhere); without unseen they are left out, as before. Keyed EMA_OPEN_CLAIM by the claim id when the A/R knows it, else
    'link:<n>'; a claim id the weekly exports already listed is skipped (that path wins). The ASC's facility claims are
    listed and titled as such. An answer counts only for its own part of the service (part_fits; parts(keys) gives the
    parts EMA claim lines bill, default line_parts): the TC paid never answers a claim for the reading (26).
    keep_skipped: a claim id in skip_claim_ids comes back all the same, marked 'held' (another pass lists it), so that
    the caller's one-service rule (detect._g8_one_service) sees its charges carry an older claim of the same service.
    in_part(links): answered_in_part as the caller reads it (the detection run leaves out the lines of a code the owner
    accepted as the payer's policy: detect._in_part); by default answered_in_part itself. left_out(claims): the same for the
    lines a remittance leaves out (detect._left_out: left_out_by_835 less the codes the payer never pays). elsewhere: gets
    (claim id, EMA claim number) of each claim whose every line left out so is answered or paid on another bill of the
    patient's, for the caller to name why its item leaves. other_bill: gets the same of every claim left out because another
    claim of the patient's answers or pays its services."""
    _prepare(conn)
    fr = freshness(conn, today)
    t = fr["today"]
    prod = fr["production_as_of"]
    if not prod:
        return []
    stale = not fr["production_fresh"]      # NA4: what came due since the report's day comes back unseen
    upto = t if stale else prod
    skip = {x for x in skip_claim_ids if x}
    last, monthly = _group_last_posting(conn), dict.fromkeys(_posts_every_month(conn, prod), True)
    tat = _turnaround(conn).get("groups") or {}
    rows = conn.execute(f"""SELECT link, MIN(svc), MIN(first_charge_posted), SUM(COALESCE(charges, 0)), SUM(COALESCE(balance, 0)),
                                  SUM(COALESCE(ins_answer_rows, 0)), MAX(COALESCE(flags, 0) & 17), MAX(payer_group), MAX(payer_kind),
                                  MAX(primary_payer), MAX(COALESCE(facility, 0)), MAX(bill), MAX(name_key),
                                  SUM(COALESCE(ins_charges, 0)), MAX({line_answered_sql('ema_lines')}),
                                  MAX(COALESCE(map_method, '') = 'conflict')
                           FROM ema_lines GROUP BY link
                           HAVING MIN({line_answered_sql('ema_lines')}) = 0 AND SUM(COALESCE(balance, 0)) > 0
                              AND MAX(COALESCE(flags, 0) & 17) = 0 AND SUM(COALESCE(charges, 0)) > 0
                              AND MIN(first_charge_posted) IS NOT NULL""").fetchall()
    cands = []
    for (lk, svc0, fc, charges, bal, _ans, _fl, grp, kind, payer, fac, bill, nk, ins_chg, answered, unsure) in rows:
        if not ins_chg:
            continue
        p95, due = g8_due(tat, grp, fc)
        if not due:
            continue
        lp = _by_group(last, grp, None)
        quiet = not lp or lp < (_add(prod, -30) or "")
        if quiet and (_add(fc, LONGEST_WAIT) or "9") <= prod and not _by_group(monthly, grp, False):
            quiet = False           # (a payer that seldom posts: its silence says nothing, and the claim has waited as long as any may)
        cands.append({"unseen": "production_stale" if stale and due > prod else "payer_quiet" if quiet else None, "link": lk, "svc": svc0,
                      "fc": fc, "charges": charges, "balance": bal, "group": grp or "Unknown", "kind": kind or "other",
                      "payer": payer, "facility": fac, "bill": bill, "p95": p95, "due": due, "answered": bool(answered),
                      "unsure": bool(unsure)})
    if not cands:
        return []
    # NA1: a remittance on the claim's bill answers the lines it names. A claim whose bill has one stays only for the lines
    # its payer's remittances leave out and EMA leaves open (a bill the claim map is not sure of tells nothing: as before)
    bills835 = _bills_with_835(conn, {c["bill"] for c in cands if c["bill"]})
    by_835 = _left_out_in_ema(conn, [c for c in cands if c["bill"] in bills835 and not c["unsure"]], skip, left_out, parts)
    for c in cands:
        c["part"] = by_835.get(c["link"])
    cands = [c for c in cands if c["part"] or not c["bill"] or c["bill"] not in bills835]
    statuses = claim_statuses(conn, links=[c["link"] for c in cands])
    kept = []
    for c in cands:
        st = statuses.get(c["link"]) or {}
        cls = st.get("class")
        if cls == "void":
            continue
        if c["part"]:
            # NA1: the payer had this claim, whatever EMA calls it since: EMA's word is said in the item, to be read first
            calls = left_out_ema_calls(st)
            if calls:
                c["part"]["ema_calls"] = calls
        elif cls in ("not_sent", "rejected") and (c["answered"] or status_listed(st, t)):
            if status_listed(st, t) or c["due"] > upto:
                # the not-sent or the rejected check lists it on that status (C3b, C3f); one a payer answered in part
                # reached the payer, so it waits as any claim the payer has
                continue
        elif cls in ("not_sent", "rejected"):
            # NA7: EMA last called it Rejected, or never sent, longer ago than either check reads a status: no report since
            # shows it again. As far as EMA shows it never reached the payer, so there is no answer to wait for: listed as
            # never answered from the day those checks let it go, with what EMA last called it
            c["old_status"] = st
            c["due"] = min(c["due"], _add(st.get("as_of"), PRODUCTION_FRESH_DAYS + 1) or c["due"])
            if c["unseen"] == "payer_quiet":
                c["unseen"] = None      # NEW-2: a claim that never reached its payer waits for none of the payer's postings
        elif c["due"] > upto:
            continue
        if c["unseen"] and not unseen:
            continue
        kept.append(c)
    # NA9: a claim with an answered line is kept only for the lines its payer left unanswered (answered_in_part)
    some = [c["link"] for c in kept if c["answered"] and not c["part"]]
    left_open = (in_part(some) if in_part is not None else answered_in_part(conn, some)) if some else {}
    cands = []
    for c in kept:
        if c["answered"] and not c["part"]:
            if c["link"] not in left_open:
                continue
            c["part"] = left_open[c["link"]]
        cands.append(c)
    # the claim's lines, and whether an 835 answered its bill or its patient-day-codes
    lines: dict[int, list] = defaultdict(list)
    for part in _chunks([c["link"] for c in cands]):
        _temp(conn, "ec_ul", ["link INTEGER PRIMARY KEY"], [(c,) for c in part])
        for lk, svc, cpt, chg, units, nk in conn.execute("""SELECT link, svc, cpt, charges, units, name_key FROM ema_lines
                                                            WHERE link IN (SELECT link FROM temp.ec_ul) ORDER BY svc, cpt"""):
            lines[lk].append((svc, cpt, chg or 0, units, nk))
    _drop(conn, "ec_ul")

    def only(c: dict, keep: Callable) -> None:
        """The claim with these of its lines alone: their charges, balance and first day."""
        ls = lines[c["link"]] = [ln for ln in lines[c["link"]] if keep(ln)]
        c.update(charges=sum(int(ln[2] or 0) for ln in ls), balance=sum(c["part"]["open"][(ln[0], ln[1])] for ln in ls),
                 svc=min((ln[0] for ln in ls if ln[0]), default=c["svc"]))
    for c in cands:
        if c.get("part"):
            # the lines its payer answered are not this item's: the lines left open are (their charges, balance and day)
            only(c, lambda ln, open_=c["part"]["open"]: (ln[0], ln[1]) in open_)
            until = _add(c["part"].get("on"), UNPAID_WAIT_DAYS)
            # E2's wait: EMA may still post the rest of the payer's answer. (A remittance that gives no date starts no wait
            # that could ever end, NA1: the claim's own due day decides, as the 837 pass has it)
            if until > t if until else c["link"] not in by_835:
                c["in_part_waits"] = until or t
            if c["due"] > upto and c["link"] in by_835:
                c["in_part_waits"] = max(c["due"], c.get("in_part_waits") or "")    # (nor before its own answer is due)
    # (the surgery center's claims by its own remittances, the clinicians' by theirs)
    seen835 = {center: _name_day_codes_835(conn, {(ln[4], ln[0], ln[1]) for c in cands if bool(c["facility"]) is center
                                                  for ln in lines[c["link"]] if ln[4] is not None},
                                           with_parts=True, line_day=True, center=center) for center in (False, True)}
    want = {(c["link"], ln[0], ln[1]): c["group"] for c in cands for ln in lines[c["link"]]}
    part_of = parts or (lambda ks: line_parts(conn, ks))
    own_parts = part_of(set(want))
    paid_other = _paid_on_another_claim(conn, list(want), group_of=want, parts=part_of)
    cid_of = _claim_id_of_links(conn, [c["link"] for c in cands])
    bare = _bare_zero_rows(conn, [c["link"] for c in cands])
    out = []
    for c in cands:
        lk = c["link"]

        def on_835(ln: tuple, lk: int = lk, seen: dict = seen835[bool(c["facility"])]) -> bool:
            """An 835 line for the patient, date and code answers a line when it is for the line's part of the service (one
            whose part nothing names is read as the whole service), the center's own for the center's line."""
            return ln[4] is not None and part_fits(own_part(own_parts.get((lk, ln[0], ln[1]))), seen.get((ln[4], ln[0], ln[1])) or ())

        def paid_there(ln: tuple, lk: int = lk) -> bool:
            """Its payer paid the line, its part of the service, on another of EMA's claims."""
            return bool((paid_other.get((lk, ln[0], ln[1])) or {}).get("same"))
        if lk in by_835:
            only(c, lambda ln: not on_835(ln) and not paid_there(ln))      # NA1: judged by the line, whatever bill answers it
            if not lines[lk]:
                if elsewhere is not None:
                    elsewhere.append((cid_of.get(lk), lk))
                if other_bill is not None:
                    other_bill.append((cid_of.get(lk), lk))
                continue
        ls = lines[lk]
        if any(on_835(ln) for ln in ls) or (ls and all(paid_there(ln) for ln in ls)):
            if other_bill is not None:
                other_bill.append((cid_of.get(lk), lk))
            continue
        cid = cid_of.get(lk)
        held = bool(cid and cid in skip)
        if held and not keep_skipped:
            continue
        codes = sorted({ln[1] for ln in ls if ln[1]})
        label = ", ".join(codes[:5]) + ("…" if len(codes) > 5 else "")
        grp, kind = c["group"], c["kind"]
        # its dates (never_answered_dates, which the self-audit dates its lines by too): charged on time, past the
        # first-filing limit the payer still owes a claim it has, and most take proof of timely filing for one they have no
        # record of (Medicare's year from the date of service is firm). As the weekly exports' path does, the date then runs
        # the payer's appeal window past that limit, so the item never expires on it (PM case C45)
        # NA7: a claim EMA last called Rejected or never sent reached no payer as far as EMA shows (the rejected check dates it
        # the same way): the first-filing limit is its date, never the appeal window run past it
        old = c.get("old_status")
        nd = never_answered_dates(grp, kind, c["svc"], c["payer"], c["fc"], c["due"], reached=not old)
        file_by, limit, early, legal = nd["file_by"], nd["limit"], nd["early"], nd["legal"]
        waited = _days(c["fc"], prod)
        expected = _priced(rate, grp, [(ln[1], ln[0], ln[3]) for ln in ls if (ln[2] or 0) > 0])
        deadline, basis = nd["deadline"], f"If the payer has no record of the claim, it must reach the payer by this date: {limit}"
        word = str((old or {}).get("status") or "").strip() or ("Rejected" if (old or {}).get("class") == "rejected" else "not sent")
        on = str((old or {}).get("as_of") or "")[:10]
        if old:
            basis = (f"EMA last called it {word} on {on}: as far as EMA shows it never reached the payer, so it must reach the "
                     f"payer by this date: {limit}")
        elif nd["timely"]:
            ap = nd["ap"]
            by = f"by {early} where you can, and by {file_by} at the latest" if early else f"by {file_by}"
            basis = (f"Charged on time ({c['fc']}). If the payer has no record of it, send it again {by}, the first-filing limit "
                     f"({limit}); after that, most payers take proof of timely filing (EMA's submission date, or the clearinghouse's "
                     f"acceptance report). The date shown runs the payer's appeal window past that limit ({ap['label']}), not "
                     "confirmed for a claim the payer never answered")
        soon = bool(file_by) and file_by <= (_add(t, 30) or "")
        ip = c.get("part")
        title = (unanswered.last_word_title(word, on, grp, label) if old else
                 f"Charged {c['fc']}, {grp} answered {', '.join(ip['codes'])}{' on ' + ip['on'] if ip.get('on') else ''}, no answer for the "
                 f"rest in {waited} days: {label}" if ip else
                 f"Charged {c['fc']}, no answer from {grp} in {waited} days: {label}")
        if c["facility"]:
            title = "ASC facility claim: " + title
        note = (_paid_elsewhere_note(_paid_elsewhere_other([(lk, ln[0], ln[1]) for ln in ls], paid_other)) or bare_zero_note(bare.get(lk)))
        if old:
            hint = unanswered.last_word_hint(word, on, grp) + (f". {note}" if note else "")
        elif ip:
            hint = answered_in_part_words(ip, grp, label) + (f". {note}" if note else "")
        else:
            hint = note or ("No payment, $0 answer or reason code is posted in EMA for this claim: look it up on the payer's portal "
                            "before sending it again")
        more = ({"ema_status": word, "status_as_of": on or None, "status_source": old.get("source"), "status_class": old.get("class"),
                 "never_reached": True} if old else {})
        if ip:
            more["answered_in_part"] = {k: v for k, v in ip.items() if k != "open"}
        out.append(_proto(
            "NO_ANSWER", "denial", "high" if soon else "medium", "review", title, id_signal="EMA_OPEN_CLAIM",
            key_parts=(cid or f"link:{lk}",),
            claim={"patient_control_number": cid, "payer_name": c["payer"], "payer_group": grp, "payer_kind": kind,
                   "service_date": c["svc"], "year": (c["svc"] or "")[:4] or None,
                   "procedure_code": max(ls, key=lambda ln: ln[2] or 0)[1] if ls else None, "charge_cents": c["charges"] or None},
            expected=expected, shortfall=expected, deadline=deadline, basis=basis, legal_deadline=legal,
            evidence={"codes": codes, "lines": [[ln[1], ln[0], ln[2]] for ln in ls], "charged": c["fc"], "answer_due": c["due"],
                      "days_waiting": waited, "production_as_of": prod, "turnaround_days": c["p95"],
                      "turnaround": turnaround_text(grp, c["p95"], time_known(conn, grp, "charge_p95")) + " of the charge being posted",
                      "balance_cents": c["balance"], "source": "production", "ema_link": lk,
                      **({"ema_bare_zero": bare[lk]} if lk in bare else {}), **more},
            hint=hint, link=lk, heir_keys=[("EMA_OPEN_CLAIM", f"link:{lk}")] if cid else []))
        if held:
            out[-1]["held"] = True      # another pass lists this claim: never emitted, it only carries an older charge
        if c.get("in_part_waits"):
            out[-1]["in_part_waits"] = c["in_part_waits"]
            out[-1]["bill"] = c["bill"]
        if c.get("unseen"):
            out[-1]["unseen"] = c["unseen"]     # NA4: not listed; the caller counts it unseen unless its item is on record
    return out


def _left_out_in_ema(conn: sqlite3.Connection, cands: list[dict], skip: set, left_out: Callable | None,
                     parts: Callable | None) -> dict[int, dict]:
    """NA1 for Production's claims whose bill has a remittance (unanswered_claims): the lines EMA leaves open
    (lines_left_open) that their payer's remittance leaves out (`left_out`, by default left_out_by_835): {link: what was
    answered, with 'open' as {(date, code): balance cents}}."""
    left = lines_left_open(conn, [c["link"] for c in cands]) if cands else {}
    cands = [c for c in cands if any(b is not None for b in (left.get(c["link"]) or {}).values())]
    if not cands:
        return {}
    lines: dict[int, list] = defaultdict(list)
    for part in _chunks([c["link"] for c in cands]):
        _temp(conn, "ec_uo", ["link INTEGER PRIMARY KEY"], [(lk,) for lk in part])
        for lk, svc, cpt, chg, units in conn.execute("""SELECT link, svc, cpt, charges, units FROM ema_lines
                                                        WHERE link IN (SELECT link FROM temp.ec_uo) ORDER BY svc, cpt"""):
            lines[lk].append((svc, cpt, int(chg or 0), units))
    _drop(conn, "ec_uo")
    of = (parts or (lambda ks: line_parts(conn, ks)))({(lk, ln[0], ln[1]) for lk, ls in lines.items() for ln in ls})
    ids = _claim_id_of_links(conn, [c["link"] for c in cands])
    claims = [{"key": c["link"], "bill": c["bill"], "group": c["group"], "payer": c["payer"], "link": c["link"], "cid": ids.get(c["link"]),
               "held": ids.get(c["link"]) in skip,          # (another pass has the claim: what is set aside is counted there)
               "lines": [(svc, cpt, chg, own_part(of.get((c["link"], svc, cpt))), None) for svc, cpt, chg, _u in lines[c["link"]]],
               "units": {(svc, cpt): u for svc, cpt, _c, u in lines[c["link"]]},
               "want": {k: b for k, b in left[c["link"]].items() if b is not None}} for c in cands]
    if left_out is not None:
        got = left_out(claims)
    else:       # (the detector's own rule, Detector._left_out, also drops the services the exports show settled since)
        got = {}
        for lk, ip in left_out_by_835(conn, claims)[0].items():
            shown = ip.get("in_exports") or {}
            open_ = {k: cents for k, cents in ip["open"].items() if not (shown.get(k) or {}).get("since")}
            if open_:
                got[lk] = still_left_out(ip, open_, shown)
    out = {}
    for lk, ip in got.items():
        out[lk] = {k: v for k, v in ip.items() if k != "claim"}
        out[lk].update(open={(day, code): left[lk][(day, code)] for day, code, _part in ip["open"]}, open_in_ema=True)
    return out


def _bills_with_835(conn: sqlite3.Connection, bills: Iterable[str]) -> set[str]:
    """The bills among these that have an 835 claim (any submission)."""
    got: set[str] = set()
    bl = sorted({b for b in bills if b})
    for part in _chunks(bl):
        _temp(conn, "ec_b", ["bill TEXT PRIMARY KEY", "hi TEXT"], [(b, b + "~") for b in part])
        for (b,) in conn.execute("""SELECT DISTINCT b.bill FROM temp.ec_b b JOIN claims c ON c.patient_control_number >= b.bill
                                    AND c.patient_control_number < b.hi WHERE rw_bill(c.patient_control_number) = b.bill"""):
            got.add(b)
    _drop(conn, "ec_b")
    return got


def _paid_on_other_links(conn: sqlite3.Connection, keys: set[tuple]) -> dict[tuple, dict[int, int]]:
    """{(name key, date, code): {EMA claim number: insurance money}} for these keys, on claims that are not the ASC's
    facility claims: what each of EMA's claims for that patient, date and code was paid."""
    out: dict[tuple, dict[int, int]] = defaultdict(lambda: defaultdict(int))
    nks = sorted({k[0] for k in keys if k[0] is not None})
    if not nks:
        return out
    for part in _chunks(nks):
        _temp(conn, "ec_pk", ["name_key INTEGER PRIMARY KEY"], [(x,) for x in part])
        for nk, svc, cpt, lk, cents in conn.execute(
                """SELECT y.name_key, y.svc, y.cpt, y.link, SUM(COALESCE(y.ins_paid, 0)) FROM ema_line_payments y
                   LEFT JOIN ema_link_map m ON m.link = y.link
                   WHERE y.name_key IN (SELECT name_key FROM temp.ec_pk) AND COALESCE(m.facility, 0) = 0
                   GROUP BY y.name_key, y.svc, y.cpt, y.link"""):
            if (nk, svc, cpt) in keys and cents:
                out[(nk, svc, cpt)][lk] += cents
    _drop(conn, "ec_pk")
    return out


def _visits_paid_on_another_claim(conn: sqlite3.Connection, lines: Iterable[dict]) -> dict[tuple, list[dict]]:
    """For visits refused as a duplicate (EMA lines), the same visit on another of EMA's claims, with insurance money still standing on it: {(link,
    date, code): [one per payer that paid there: link, group, payer, date, paid_cents, share_cents (left beside every payment and reduction),
    charge_cents]}. The same patient by EMA's own number (one name can be two people), day, code and charge, on a claim of the same kind (the
    clinician's or the surgery center's). A visit alone: of a procedure, another lesion may be the one refused."""
    out: dict[tuple, list[dict]] = defaultdict(list)
    for ln in lines:
        for lk2, charge, taken, all_paid in conn.execute(
                """SELECT o.link, o.charges, COALESCE(o.contractual, 0) + COALESCE(o.noncontractual, 0), COALESCE(o.ins_paid, 0)
                   FROM ema_lines l JOIN ema_lines o ON o.person = l.person AND o.svc = l.svc AND o.cpt = l.cpt AND o.link <> l.link
                   WHERE l.link = ? AND l.svc = ? AND l.cpt = ? AND o.charges = l.charges AND COALESCE(o.ins_paid, 0) > 0
                     AND COALESCE(o.status_class, '') <> 'void' AND COALESCE(o.facility, 0) = COALESCE(l.facility, 0) ORDER BY o.link""",
                (ln["link"], ln["svc"], ln["cpt"])).fetchall():
            for grp, payer, day, cents in conn.execute(
                    """SELECT payer_group, payer, MAX(CASE WHEN ins_paid > 0 THEN posted END), SUM(COALESCE(ins_paid, 0)) FROM ema_line_payments
                       WHERE link = ? AND svc = ? AND cpt = ? GROUP BY payer_group, payer HAVING SUM(COALESCE(ins_paid, 0)) > 0 ORDER BY 1, 2""",
                    (lk2, ln["svc"], ln["cpt"])).fetchall():
                out[(ln["link"], ln["svc"], ln["cpt"])].append({
                    "link": lk2, "group": grp, "payer": payer, "date": day, "paid_cents": int(cents), "charge_cents": int(charge or 0),
                    "share_cents": max(0, int(charge or 0) - int(taken) - int(all_paid))})
    return out


def _paid_on_another_claim(conn: sqlite3.Connection, lines: Iterable[tuple], group_of: dict | None = None,
                           parts: Callable | None = None) -> dict[tuple, dict]:
    """For EMA lines (link, date, code): what insurance paid on ANOTHER of EMA's claims for the same patient, date and code
    (the clinician's on the clinician's claims, the surgery center's on the center's: each bills the service under a claim of
    its own, and the payment of one is never the other's): a resubmission, or the same service billed twice. Returns {(link, date, code):
    {'cents': all of it, 'same': the part paid by that line's payer group (group_of), 'payers': the payer groups}}. With
    `parts` (keys -> the parts each EMA line bills: line_parts), 'same' counts only when the other claims paid the line's
    own part of the service (part_fits): the TC paid is no payment of the reading (26)."""
    want = sorted({tuple(x[:3]) for x in lines if x and x[0] is not None})
    nk_of: dict[tuple, int] = {}
    center: set[int] = set()            # the EMA claims asked about that are the surgery center's own
    for part in _chunks(want):
        _temp(conn, "ec_poc", ["link INTEGER", "svc TEXT", "cpt TEXT"], part, ["link, svc, cpt"])
        for lk, svc, cpt, nk, fac in conn.execute("""SELECT l.link, l.svc, l.cpt, l.name_key, COALESCE(m.facility, l.facility, 0)
                                                     FROM temp.ec_poc x JOIN ema_lines l ON l.link = x.link AND l.svc = x.svc AND l.cpt = x.cpt
                                                     LEFT JOIN ema_link_map m ON m.link = l.link WHERE l.name_key IS NOT NULL"""):
            nk_of[(lk, svc, cpt)] = nk
            if fac:
                center.add(lk)
    _drop(conn, "ec_poc")
    if not nk_of:
        return {}
    keys = {(nk, k[1], k[2]) for k, nk in nk_of.items()}
    rows: dict[tuple, list] = defaultdict(list)
    for part in _chunks(sorted({k[0] for k in keys})):
        _temp(conn, "ec_pk", ["name_key INTEGER PRIMARY KEY"], [(x,) for x in part])
        for nk, svc, cpt, lk, grp, fac, cents in conn.execute(
                """SELECT y.name_key, y.svc, y.cpt, y.link, y.payer_group, MAX(COALESCE(m.facility, 0)), SUM(COALESCE(y.ins_paid, 0))
                   FROM ema_line_payments y LEFT JOIN ema_link_map m ON m.link = y.link
                   WHERE y.name_key IN (SELECT name_key FROM temp.ec_pk)
                   GROUP BY y.name_key, y.svc, y.cpt, y.link, y.payer_group"""):
            if (nk, svc, cpt) in keys and (cents or 0) > 0:
                rows[(nk, svc, cpt)].append((lk, grp, cents, bool(fac)))
        _drop(conn, "ec_pk")
    every = set(nk_of) | {(lk2, k[1], k[2]) for k, nk in nk_of.items() for lk2, _g, _v, _f in rows.get((nk, k[1], k[2]), [])}
    pp = parts(every) if parts is not None else None
    charge = line_charges(conn, every) if parts is not None else {}
    out: dict[tuple, dict] = {}
    for k, nk in nk_of.items():
        grp = (group_of or {}).get(k)
        tot = same = 0
        payers: set = set()
        got_parts: set = set()
        for lk2, g2, v, fac in rows.get((nk, k[1], k[2]), []):
            if lk2 == k[0] or fac != (k[0] in center):
                continue
            tot += v
            if grp and grp != "Unknown" and _same_payer(grp, g2):
                same += v
                if pp is not None:
                    k2 = (lk2, k[1], k[2])
                    got_parts |= other_parts(pp.get(k2), own_part(pp.get(k)) if charge.get(k2) and charge.get(k2) == charge.get(k) else None)
            if g2:
                payers.add(g2)
        if pp is not None and same and not part_fits(own_part(pp.get(k)), got_parts):
            same = 0                    # its payer paid another part of the service only (T-C1)
        if tot > 0:
            out[k] = {"cents": tot, "same": same, "payers": sorted(payers)}
    return out


def _paid_elsewhere_note(got: dict | None) -> str | None:
    """The hint for a claim whose service was paid on another of EMA's claims by another payer (or one EMA does not name)."""
    if not got or not got.get("cents"):
        return None
    who = f" by {got['payers'][0]}" if len(got.get("payers") or []) == 1 else ""
    return (f"EMA shows {_usd(got['cents'])} paid{who} on another of its claims for this patient, date and code: check whether "
            "this claim is still owed")


def _name_day_codes_835(conn: sqlite3.Connection, keys: set[tuple], with_parts: bool = False,
                        line_day: bool = False, center: bool = False) -> set[tuple] | dict[tuple, set]:
    """The (name key, date, code) keys among these that an 835 line carries (its code or original code; the corrected
    name counts too). With with_parts: {key: the parts of the service those lines are for (component_of: '26', 'TC', or
    '' for the whole)}. With line_day, a line with no date of its own is read on the day detection gives it (its one-day
    service period's, or its claim's one-day statement's: archive.LINE_DAY_SQL), as the never-answered passes need (NA1).
    The surgery center and the clinician each bill the same code of the same day under a claim of their own, and each is
    paid apart: only the clinicians' remittances are read, or with `center` only the center's own (its claim numbers have
    the F in front). Before, the clinician's payment answered the center's claim (25 Dec 2026)."""
    if not keys or not _table(conn, "lines"):
        return {} if with_parts else set()
    dates = sorted({k[1] for k in keys if k[1]})
    codes = sorted({k[2] for k in keys if k[2]})
    _temp(conn, "ec_nd", ["svc TEXT PRIMARY KEY"], [(d,) for d in dates])
    _temp(conn, "ec_nc", ["cpt TEXT PRIMARY KEY"], [(c,) for c in codes])
    # (the days and codes asked together, so that a patient's name is keyed for the lines asked about alone)
    _temp(conn, "ec_np", ["svc TEXT", "cpt TEXT"], sorted({(k[1], k[2]) for k in keys if k[1] and k[2]}), ["svc, cpt"])
    found: dict[tuple, set] = defaultdict(set)
    from .archive import LINE_DAY_SQL
    day = LINE_DAY_SQL if line_day else "l.service_date"
    cur = conn.execute(f"""SELECT rw_name_key(cl.patient_last, cl.patient_first),
                                  CASE WHEN cl.corrected_patient_last IS NOT NULL OR cl.corrected_patient_first IS NOT NULL
                                       THEN rw_name_key(COALESCE(cl.corrected_patient_last, cl.patient_last),
                                                        COALESCE(cl.corrected_patient_first, cl.patient_first)) END,
                                  {day}, l.procedure_code, l.original_procedure_code, l.modifiers, cl.patient_control_number
                           FROM lines l JOIN claims cl ON cl.claim_key = l.claim_key
                           WHERE {day} IN (SELECT svc FROM temp.ec_nd)
                             AND (l.procedure_code IN (SELECT cpt FROM temp.ec_nc) OR l.original_procedure_code IN (SELECT cpt FROM temp.ec_nc))
                             AND EXISTS (SELECT 1 FROM temp.ec_np p WHERE p.svc = {day} AND p.cpt IN (l.procedure_code, l.original_procedure_code))""")
    while True:
        rows = cur.fetchmany(5000)
        if not rows:
            break
        for nk, cnk, svc, code, ocode, mods, pcn in rows:
            if er.is_facility_claim(pcn) != center:
                continue
            for n in (nk, cnk):
                if n is None:
                    continue
                for cd in (code, ocode):
                    if cd and (n, svc, cd) in keys:
                        found[(n, svc, cd)].add(component_of(mods))
    _drop(conn, "ec_nd", "ec_nc", "ec_np")
    return dict(found) if with_parts else set(found)


# ------------------------------------------------------------------------------------------ G3: an item's line outcome
def _targets(f: dict) -> list[tuple]:
    """The EMA lines an item is about, as (index, service date, [codes in the order EMA may hold them], link or None):
    the billed code first, then the original code, then the paid code (G3)."""
    ev = _ev(f)
    if f.get("signal") == "EMA_DENIED":
        lk = f.get("ema_link") or ev.get("ema_link")
        out = []
        for i, ln in enumerate(ev.get("lines") or []):
            if isinstance(ln, (list, tuple)) and len(ln) >= 2 and ln[0] and ln[1]:
                out.append((i, ln[1], [ln[0]], lk))
        return out
    svc = f.get("service_date")
    if f.get("line_key"):
        codes = []
        for c in (f.get("billed_code"), f.get("original_procedure_code"), f.get("procedure_code")):
            if c and c not in codes:
                codes.append(c)
        return [(0, svc, codes, None)] if codes and svc else []
    pairs = [p for p in ev.get("unpaid") or [] if isinstance(p, (list, tuple)) and len(p) == 2 and p[0]]
    if pairs:
        return [(i, p[1] or svc, [p[0]], None) for i, p in enumerate(pairs) if (p[1] or svc)]
    return [(i, svc, [c], None) for i, c in enumerate(ev.get("codes") or []) if c and svc]


def _wanted(f: dict) -> bool:
    if f.get("stale"):
        return False
    if f.get("signal") == "EMA_DENIED":
        return True
    return f.get("category") in MONEY_CATEGORIES and f.get("signal") not in CLAIM_SIGNALS


def _expected(f: dict) -> int:
    """What a payment EMA posted since is judged against: what the item is expected to bring, with what such payments already took
    off it (detect DN7's ema_since_cents: a $10 check that comes off a $30 share never closes the $20 left of it)."""
    e = f.get("expected_cents") or f.get("shortfall_cents") or 0
    share = _ev(f).get("second_share")
    return e + int(share.get("ema_since_cents") or 0) if isinstance(share, dict) else e


def _threshold(f: dict) -> int:
    """What the later payments must reach to count as paying the item: half of what it is expected to bring, or for a
    downcoding or underpayment 95% of the shortfall; any payment when neither is known."""
    if f.get("category") in SHORT_CATEGORIES:
        s = f.get("shortfall_cents") or 0
        return int(math.ceil(SHORT_SHARE * s)) if s > 0 else 1
    e = _expected(f)
    ps = _ev(f).get("paid_short")
    if isinstance(ps, dict) and ps.get("as_later"):
        # the payer paid the day's dearest procedure as a later one (refused_day.paid_as_later): that payment, half of its price,
        # is in the item's size already, and only money beyond it pays what it left
        return int(ps.get("paid_cents") or 0) + max(1, int(math.ceil(CLOSE_SHARE * (ps.get("left_cents") or 0))))
    return int(math.ceil(CLOSE_SHARE * e)) if e > 0 else 1


def _paid_at_rank(conn: sqlite3.Connection, f: dict, o: dict, same: int) -> str | None:
    """K9 of the review of 2026-12-01: whether the denied line's own payer's later payment in EMA (`same`, under a check no 835
    carries) is the payer's share for the line at its rank, though under half of what the item is expected to bring: at
    least what the payer's own 835 paid for the same code and day before (on any processing of the bill, one reversed
    since included: the payer's share for that line), or, with EMA's line closed ($0 open) and another procedure of the
    claim paid that day, RANKED_SHARE of what the item is expected to bring (a multiple procedure reduction ranked it
    second). Returns the reason in words, or None. A denial only (a short payment is judged against its shortfall)."""
    if f.get("category") not in ("denial", "bundling") or (f.get("paid_cents") or 0) > 0:
        return None
    b, code, svc = _bill(f.get("patient_control_number")), f.get("procedure_code"), str(f.get("service_date") or "")[:10]
    if not (b and code and svc) or not _table(conn, "lines"):
        return None
    from .codes import payer_group_kind
    best, ranked = 0, False
    for lpcn, ck, lcode, lsvc, paid, st, payer, cfi in conn.execute(
            """SELECT l.patient_control_number, l.claim_key, l.procedure_code,
                      substr(COALESCE(l.service_date, l.service_period_start), 1, 10), COALESCE(l.paid_cents, 0),
                      c.claim_status_code, c.payer_name, c.claim_filing_indicator
               FROM lines l JOIN claims c ON c.claim_key = l.claim_key
               WHERE l.patient_control_number >= ? AND l.patient_control_number < ?""", (b + "C", b + "D")):
        if _bill(lpcn) != b or lsvc != svc or str(st or "") == "22" or (paid or 0) <= 0:
            continue
        # the item's own claim is its payer's; another processing must be the same payer's (its filing indicator decides a
        # company's Medicare Advantage plan from its commercial one, as the items name them)
        if ck != f.get("claim_key") and not _same_payer(payer_group_kind(payer or "", cfi)[0], f.get("payer_group")):
            continue
        if lcode == code:
            best = max(best, int(paid))
        elif ck == f.get("claim_key"):
            ranked = True
    if best > 0 and same >= best - 100:
        return f"what its own 835 paid for this service before ({_usd(best)})"
    e = f.get("expected_cents") or f.get("shortfall_cents") or 0
    if ranked and e > 0 and (o.get("balance") or 0) <= 100 and same >= int(math.ceil(RANKED_SHARE * e)):
        return "its share for a procedure ranked below another it paid that day, with nothing left open"
    return None


def _paid_with_patient(same: int, cover: int, f: dict) -> bool:
    """Whether the item's own payer's later payment pays the item (C6), the patient's money on the line counted: with
    nothing from the patient, the payment reaches _threshold (half of what the item is expected to bring); with the
    patient's money beside it (`cover`: the copay, coinsurance or deductible the patient paid on the line), the payer's
    payment is judged against the share it owes, what the item is expected to bring less what the patient paid, and must
    reach half of that (CLOSE_SHARE), as a payment with no copay is judged against half of the whole. A token payment
    beside a large copay is a partial payment, never 'paid' (review fx-ema-r1-2, r2-6: $1 beside a $60 copay on a $100
    service, $12 beside $40). A short payment never counts the patient's money (the caller gives no cover)."""
    if same <= 0:
        return False
    if same >= _threshold(f):
        return True
    if cover <= 0 or f.get("category") in SHORT_CATEGORIES:
        return False
    e = f.get("expected_cents") or f.get("shortfall_cents") or 0
    owed = max(0, int(e) - int(cover))
    return same >= int(math.ceil(CLOSE_SHARE * owed))


def _pattern(f: dict, carc: str | None) -> str:
    mods = (f.get("modifiers") or "").split(",")[0].strip()
    return f"{f.get('payer_group') or ''}|{f.get('procedure_code') or ''}|{mods}|{carc or ''}"


_CARC = re.compile(r"^\s*(CO|PR|OA|PI|CR)?\s*-?\s*([A-Z0-9]{1,4})\s*$", re.I)


def _carc_key(text: Any) -> tuple[str, str]:
    m = _CARC.match(str(text or ""))
    return ((m.group(1) or "").upper(), m.group(2).upper()) if m else ("", str(text or "").strip().upper())


def line_outcomes(conn: sqlite3.Connection, findings: Iterable[dict], *, code_once: Callable[[dict], bool],
                  today: str | None = None) -> dict[str, dict]:
    """G3: one timeline per item, from the postings on its own EMA line, so every check reads one dollar one way. The
    line is the item's bill's EMA claim (the map, no conflict, never the ASC's facility claim) under the billed code
    first, then the original code, then the paid code; an EMA-only item names its own claim. The anchor is the day EMA
    posted the item's own remittance on that line, else the 835's payment date plus the group's median posting lag; of an
    EMA-only denial, each line's own refusal day.
    Payments are split: EMA-only (no 835 carries their check) after the anchor by the same payer group or another,
    carried by an 835 after the item's own remittance, and before it; the ASC's separate-payee checks never count for a
    professional item. Write-offs are the payer's non-routine reasons (or the item's own reason) outside group PR,
    netted, at posting (on or before the anchor's day) or later.

    Returns {finding id: {'link', 'bill', 'as_of', 'covered', 'facility', 'shared_line', 'anchor', 'anchor_basis',
    'outcome', 'outcome_on', 'paid_after_same', 'paid_after_other', 'paid_after_835', 'paid_before', 'first_paid_after',
    'written_off', 'written_off_kind', 'written_off_when', 'written_off_on', 'reasons', 'patient_after', 'balance',
    'status', 'status_class', 'action', 'evidence_level', 'pattern', 'payments', ...}} for the money items and EMA-only
    denials (claim-level chases are C3's)."""
    _prepare(conn)
    fr = freshness(conn, today)
    lags = _lags(conn)
    policy = _meta(conn, POLICY_KEY, {}) or {}
    items = [f for f in findings if _wanted(f)]
    out: dict[str, dict] = {}
    has_handling = _table(conn, "line_handling")
    for part in _chunks(items):
        out.update(_outcome_chunk(conn, part, code_once, fr, lags, policy, has_handling))
    return out


_LINE_COLS = ("link", "svc", "cpt", "bill", "claim_id", "facility", "charges", "ins_paid", "contractual", "noncontractual",
              "balance", "pat_after_denial", "pat_paid_joined", "status", "status_class", "action", "action_on", "as_of",
              "denial_first_posted", "payer_group", "allowed", "units", "last_posted", "first_charge_posted", "flags", "twin_link")


def _outcome_chunk(conn, part, code_once, fr, lags, policy, has_handling) -> dict:
    targets: dict[str, list] = {}
    rows = []
    for f in part:
        ts = _targets(f)
        targets[f["finding_id"]] = ts
        bill = _bill(f.get("patient_control_number"))
        for k, svc, codes, lk in ts:
            for pref, code in enumerate(codes):
                rows.append((f["finding_id"], k, svc, code, pref, None if lk else bill, lk))
    _temp(conn, "ec_ft", ["fid TEXT", "k INTEGER", "svc TEXT", "cpt TEXT", "pref INTEGER", "bill TEXT", "link INTEGER"], rows,
          ["bill", "link, svc, cpt"])
    cols = ", ".join("l." + c for c in _LINE_COLS)
    cand: dict[tuple, list] = defaultdict(list)
    for r in conn.execute(f"""SELECT f.fid, f.k, f.pref, {cols} FROM temp.ec_ft f
            JOIN ema_link_map m ON m.bill = f.bill AND COALESCE(m.conflict, 0) = 0 AND COALESCE(m.facility, 0) = 0
            JOIN ema_lines l ON l.link = m.link AND l.svc = f.svc AND l.cpt = f.cpt
            WHERE f.link IS NULL
            UNION ALL
            SELECT f.fid, f.k, f.pref, {cols} FROM temp.ec_ft f JOIN ema_lines l ON l.link = f.link AND l.svc = f.svc AND l.cpt = f.cpt
            WHERE f.link IS NOT NULL"""):
        cand[(r[0], r[1])].append((r[2], dict(zip(_LINE_COLS, r[3:]))))
    mapped = {r[0] for r in conn.execute("""SELECT DISTINCT f.fid FROM temp.ec_ft f JOIN ema_link_map m ON m.bill = f.bill
                                            AND COALESCE(m.conflict, 0) = 0 AND COALESCE(m.facility, 0) = 0""")}
    # the items' own remittances, as the check match compares them
    tks = sorted({f.get("transaction_key") for f in part if f.get("transaction_key")})
    own: dict[str, str] = {}
    own_payer: dict[str, str] = {}
    for tpart in _chunks(tks):
        _temp(conn, "ec_tk", ["tk TEXT PRIMARY KEY"], [(t,) for t in tpart])
        for tk, trace, payer in conn.execute("""SELECT transaction_key, trace_number, payer_name FROM transactions
                                                WHERE transaction_key IN (SELECT tk FROM temp.ec_tk)"""):
            own[tk] = el.check_key(trace)
            own_payer[tk] = payer
    lines_wanted = {(ln["link"], ln["svc"], ln["cpt"]) for v in cand.values() for _p, ln in v}
    _temp(conn, "ec_lw", ["link INTEGER", "svc TEXT", "cpt TEXT"], sorted(lines_wanted), ["link, svc, cpt"])
    pays: dict[tuple, list] = defaultdict(list)
    for (lk, svc, cpt, chk, posted, payer, grp, cents, in835, match, cause, tdate, pdate, pair, damaged, tk835) in conn.execute(
            """SELECT y.link, y.svc, y.cpt, y.check_no, y.posted, y.payer, y.payer_group, y.ins_paid, y.in_835,
                      c.match, c.cause, c.trace_payment_date, t2.payment_date, c.pair_trace, c.damaged, y.trace_key
               FROM temp.ec_lw w JOIN ema_line_payments y ON y.link = w.link AND y.svc = w.svc AND y.cpt = w.cpt
               LEFT JOIN ema_checks c ON c.check_no = y.check_no AND c.payer = y.payer
               LEFT JOIN transactions t2 ON t2.transaction_key = c.pair_trace"""):
        if damaged and cause != "misnumbered":
            cause = "damaged"           # whatever C1 made of it: a number a spreadsheet changed is most likely an 835's
        pays[(lk, svc, cpt)].append({"check": chk, "ckey": el.check_key(chk), "posted": posted, "payer": payer, "group": grp,
                                     "cents": cents or 0, "in_835": in835, "match": match, "cause": cause,
                                     "pair": pair if cause == "misnumbered" else None,
                                     "date_835": tdate if match in ("exact", "loose") else pdate if cause == "misnumbered" else None,
                                     # the 835 on file the check carries (its trace, or the one a misnumbered check is)
                                     "tk835": tk835 or (pair if cause == "misnumbered" else None)})
    reasons: dict[tuple, list] = defaultdict(list)
    for (lk, svc, cpt, grp, code, cls, payer, contr, nonc, first, last) in conn.execute(
            """SELECT z.link, z.svc, z.cpt, z.grp, z.code, z.reason_class, z.payer, z.contractual, z.noncontractual,
                      z.first_posted, z.last_posted
               FROM temp.ec_lw w JOIN ema_line_reasons z ON z.link = w.link AND z.svc = w.svc AND z.cpt = w.cpt"""):
        reasons[(lk, svc, cpt)].append({"grp": grp or "", "code": code or "", "cls": cls, "payer": payer, "contr": contr or 0,
                                        "nonc": nonc or 0, "first": first, "last": last})
    handled: dict[str, list] = defaultdict(list)
    lks = sorted({f["line_key"] for f in part if f.get("line_key")})
    if has_handling and lks:
        _temp(conn, "ec_lkh", ["lk TEXT PRIMARY KEY"], [(x,) for x in lks])
        for lk_, carc, status in conn.execute("""SELECT line_key, carc, upper(COALESCE(adjustment_status, '')) FROM line_handling
                                                 WHERE line_key IN (SELECT lk FROM temp.ec_lkh)"""):
            handled[lk_].append(_carc_key(carc) + (status,))
    _drop(conn, "ec_ft", "ec_tk", "ec_lw", "ec_lkh")
    out = {}
    same = _payer_matcher(conn, own_payer)
    for f in part:
        out[f["finding_id"]] = _outcome_of(f, targets[f["finding_id"]], cand, mapped, own, pays, reasons, handled, code_once, fr,
                                            lags, policy, same=same)
    # an answer EMA posted without its check number, read as a person's later write-off of its own reasons: read again with its day
    posted_on = _posted_unnumbered(conn, [f for f in part if f.get("line_key") and out[f["finding_id"]].get("anchor_basis") == "remit_plus_lag"
                                          and out[f["finding_id"]].get("written_off_when") == "later"], out, reasons)
    for f in part:
        if f["finding_id"] in posted_on:
            out[f["finding_id"]] = _outcome_of(f, targets[f["finding_id"]], cand, mapped, own, pays, reasons, handled, code_once, fr,
                                                lags, policy, same=same, posted_on=posted_on[f["finding_id"]])
    # E16: patient money after the denial is the patient's share only when no later remittance moved it there itself
    moved = [f for f in part if out[f["finding_id"]].get("outcome") == "patient" and f.get("signal") != "EMA_DENIED"]
    no_patient: set = set()
    if moved:
        stand = _moved_stands(conn, moved)
        for f in moved:
            if f["finding_id"] not in stand:
                no_patient.add(f["finding_id"])
                out[f["finding_id"]] = _outcome_of(f, targets[f["finding_id"]], cand, mapped, own, pays, reasons, handled, code_once,
                                                    fr, lags, policy, no_patient=True, same=same,
                                                    posted_on=posted_on.get(f["finding_id"]))
    # a line closed by routine contractual postings, one of them after the day EMA posted the item's own answer on a day EMA
    # posted another answer on file: read again with what those answers carry (_routine_late)
    again = [f for f in part if out[f["finding_id"]].pop("pricing_needed", None)]
    if again:
        wanted: dict[str, set] = defaultdict(set)
        for f in again:
            res = out[f["finding_id"]]
            for t in res.get("answers_after") or ():
                wanted[res.get("bill") or ""].add(t)
        pricing = _answer_pricing(conn, wanted)
        for f in again:
            out[f["finding_id"]] = _outcome_of(f, targets[f["finding_id"]], cand, mapped, own, pays, reasons, handled, code_once, fr,
                                                lags, policy, no_patient=f["finding_id"] in no_patient, same=same, pricing=pricing,
                                                posted_on=posted_on.get(f["finding_id"]))
    for res in out.values():
        res.pop("answers_after", None)
        res.pop("pricing_needed", None)
    return out


def _posted_unnumbered(conn: sqlite3.Connection, items: list[dict], out: dict, reasons: dict) -> dict[str, str]:
    """{finding id: the day EMA posted the item's own answer}, of items whose answer's check is on no posting of the line: the one day on
    which EMA holds every reduction of that answer (two reasons or more, each to the cent; the patient's own amounts apart). A person writes
    off one amount; all of an answer's reductions on one day are the answer (the read of 29 Dec 2026: a visit's CO-45 and OA-97, posted a
    week later with no check number, read as a person's write-off, with a step to post the same remittance)."""
    if not items or not _table(conn, "adjustments"):
        return {}
    said: dict[str, dict] = defaultdict(lambda: defaultdict(int))
    for part in _chunks(sorted({f["line_key"] for f in items})):
        _temp(conn, "ec_pu", ["lk TEXT PRIMARY KEY"], [(k,) for k in part])
        for lk, code, cents in conn.execute("""SELECT line_key, reason_code, amount_cents FROM adjustments
                                               WHERE line_key IN (SELECT lk FROM temp.ec_pu) AND COALESCE(group_code, '') <> 'PR'"""):
            said[lk][_carc_key(code)[1]] += int(cents or 0)
        _drop(conn, "ec_pu")
    days: dict[str, str] = {}
    for f in items:
        want = {c: a for c, a in said.get(f["line_key"], {}).items() if a}
        lines = out[f["finding_id"]].get("lines") or []
        if len(want) < 2 or len(lines) != 1:
            continue
        held: dict[tuple, int] = defaultdict(int)
        for z in reasons.get(tuple(lines[0]), []):
            if z["first"] and z["first"] == z["last"]:
                held[(str(z["first"])[:10], _carc_key(z["code"])[1])] += z["contr"] + z["nonc"]
        on = sorted(d for d in {k[0] for k in held} if d >= str(f.get("payment_date") or "") and all(held.get((d, c)) == a for c, a in want.items()))
        if on:
            days[f["finding_id"]] = on[0]
    return days


def _answer_pricing(conn: sqlite3.Connection, wanted: dict[str, set]) -> dict[tuple, dict]:
    """What the named remittances carry on each bill's lines, by the payer's own reasons: {(transaction key, bill, date of
    service, code): {(group, reason): cents}} for wanted {bill: {transaction keys}}, under the line's code and its original
    code. Read only for the few lines _routine_late cannot tell without it."""
    if not wanted or not _table(conn, "claims") or not _table(conn, "adjustments"):
        return {}
    lines: dict[str, tuple] = {}
    for part in _chunks(sorted(b for b in wanted if b)):
        _temp(conn, "ec_ap", ["bill TEXT PRIMARY KEY", "hi TEXT"], [(b, b + "~") for b in part])
        for b, tk, svc, code, ocode, lk in conn.execute("""SELECT b.bill, c.transaction_key, COALESCE(l.service_date, c.statement_from),
                    l.procedure_code, l.original_procedure_code, l.line_key
                FROM temp.ec_ap b JOIN claims c ON c.patient_control_number >= b.bill AND c.patient_control_number < b.hi
                JOIN lines l ON l.claim_key = c.claim_key
                WHERE rw_bill(c.patient_control_number) = b.bill"""):
            if lk and tk in wanted[b]:
                lines[lk] = (tk, b, str(svc or "")[:10], {x for x in (code, ocode) if x})
        _drop(conn, "ec_ap")
    out: dict[tuple, dict] = defaultdict(lambda: defaultdict(int))
    for part in _chunks(sorted(lines)):
        _temp(conn, "ec_apl", ["lk TEXT PRIMARY KEY"], [(k,) for k in part])
        for lk, g, rc, amt in conn.execute("""SELECT a.line_key, a.group_code, a.reason_code, a.amount_cents FROM adjustments a
                                               WHERE a.line_key IN (SELECT lk FROM temp.ec_apl)"""):
            tk, b, svc, codes = lines[lk]
            for c in codes:
                out[(tk, b, svc, c)][(str(g or "").upper(), str(rc or "").upper())] += int(amt or 0)
        _drop(conn, "ec_apl")
    return {k: dict(v) for k, v in out.items()}


def _routine_late(routine_co: list, bill: str | None, pricing: dict | None) -> tuple[list, list]:
    """The days of the routine contractual postings (CO-45 and the like, routine_co: EMA's reason rows of the item's lines,
    each with its line's anchor and the days EMA posted a check on that line) that are no payer's answer's posting: (those
    days, the 835s on file whose pricing would tell where pricing is None). EMA keeps one row of a reason for a line, its
    first and last posting days known. A day on or before the day EMA posted the item's own answer is an answer's posting
    when EMA posted a check that day (the posting rule's write-off of the rest included), or when the item's own posting is
    not found (its day a guess, as before); a day with no posting of a check is a contractual adjustment of its own (the
    review of 11 Dec 2026: a line taken off as CO-45 by itself on Jul 20, before the claim was answered again on Jul 25, was
    read as closed the day the first remittance posted). A day after it is a later answer's posting only when an 835 on
    file that EMA posted that day carries the reason (a contractual adjustment posted the day EMA posted a reversal, or a
    payment that carries none, is a person's)."""
    late: list = []
    need: list = []
    for z in routine_co:
        anchor, checks = z["anchor"], z["checks"]
        for d in {str(x)[:10] for x in (z.get("first"), z.get("last")) if x}:
            on = checks.get(d)
            if anchor and d <= anchor:
                if on or not z["own_day"]:
                    continue
                late.append(d)
                continue
            tks = sorted({t for t in on or () if t})
            if not tks:
                late.append(d)
            elif pricing is None:
                need += tks
                late.append(d)
            elif not any((pricing.get((t, bill, str(z["svc"] or "")[:10], z["cpt"])) or {}).get((z["grp"], z["code"]), 0) > 0
                         for t in tks):
                late.append(d)
    return late, need


def _moved_stands(conn: sqlite3.Connection, items: list[dict]) -> set[str]:
    """E16: of these items, those no 835 contradicts: no remittance for the bill, date and code assigns an amount to the
    patient (group PR) after the item's own denial."""
    if not _table(conn, "adjustments"):
        return {f["finding_id"] for f in items}
    by_bill = _lines_835_by_bill(conn, {_bill(f.get("patient_control_number")) for f in items if f.get("patient_control_number")})
    keys = sorted({ln[6] for lines in by_bill.values() for ln in lines if ln[6]})
    pr: set[str] = set()
    for part in _chunks(keys):
        _temp(conn, "ec_pr", ["lk TEXT PRIMARY KEY"], [(x,) for x in part])
        for (lk,) in conn.execute("""SELECT DISTINCT a.line_key FROM temp.ec_pr k JOIN adjustments a ON a.line_key = k.lk
                                     WHERE a.group_code = 'PR' AND COALESCE(a.amount_cents, 0) > 0"""):
            pr.add(lk)
    _drop(conn, "ec_pr")
    keep = set()
    for f in items:
        bill = _bill(f.get("patient_control_number"))
        mine = f.get("payment_date") or ""
        codes = {f.get("procedure_code"), f.get("original_procedure_code"), f.get("billed_code")} - {None}
        if any(ln[0] == f.get("service_date") and (ln[1] in codes or ln[2] in codes) and (ln[4] or "") > mine and ln[6] in pr
               for ln in by_bill.get(bill, [])):
            continue
        keep.add(f["finding_id"])
    return keep


def _outcome_of(f, ts, cand, mapped, own, pays, reasons, handled, code_once, fr, lags, policy, no_patient: bool = False,
                same: Callable | None = None, pricing: dict | None = None, posted_on: str | None = None) -> dict:
    fid = f["finding_id"]
    same = same or (lambda group, f_, payer=None: _same_payer_named(group, payer, f_.get("payer_group")) if f_.get("payer_group") else False)
    ema_item = f.get("signal") == "EMA_DENIED"
    bill = _bill(f.get("patient_control_number"))
    res: dict = {"link": None, "bill": bill, "as_of": None, "covered": False, "facility": 0, "shared_line": False,
                 "anchor": None, "anchor_basis": None, "outcome": None, "outcome_on": None, "paid_after_same": 0,
                 "paid_after_other": 0, "paid_after_835": 0, "paid_before": 0, "first_paid_after": None, "paid_before_first": None,
                 "written_off": 0, "written_off_kind": None, "written_off_when": None, "written_off_on": None, "reasons": [],
                 "patient_after": 0, "balance": None, "status": None, "status_class": None, "action": None,
                 "evidence_level": None, "pattern": None, "payments": [], "lines": [], "carcs": []}
    svc0 = ts[0][1] if ts else f.get("service_date")
    res["covered"] = ema_item or _svc_covered(fr["boxes"], svc0, f.get("payment_date"))
    if not res["covered"]:
        res["outcome"] = "not_covered"
        return res
    own_ck = own.get(f.get("transaction_key") or "")
    chosen = []
    for k, svc, codes, lk in ts:
        opts = cand.get((fid, k)) or []
        if not opts:
            continue
        best = min(p for p, _ln in opts)
        lines = [ln for p, ln in opts if p == best]
        # several EMA claims of one bill hold the line: the one that carries the item's own remittance
        lines.sort(key=lambda ln: (not any(p["ckey"] == own_ck for p in pays.get((ln["link"], ln["svc"], ln["cpt"]), [])) if own_ck else True,
                                   ln["link"]))
        chosen.append((k, lines[0]))
    if not chosen:
        res["outcome"] = "not_found"
        res["mapped"] = fid in mapped
        return res
    res["lines"] = [[ln["link"], ln["svc"], ln["cpt"]] for _k, ln in chosen]
    ln0 = chosen[0][1]
    res.update(link=ln0["link"], as_of=max(ln["as_of"] or "" for _k, ln in chosen) or None,
               facility=max(ln["facility"] or 0 for _k, ln in chosen), status=ln0["status"], status_class=ln0["status_class"],
               action=ln0["action"], balance=sum(ln["balance"] or 0 for _k, ln in chosen),
               charges=sum(ln["charges"] or 0 for _k, ln in chosen))
    if bill is None:
        res["bill"] = ln0["bill"]
    # the same code twice on the claim's date: EMA's figures are by claim, code and date, so they are not this line's own
    tcode = {k: codes[-1] for k, _svc, codes, _lk in ts}
    for k, ln in chosen:
        probe = f if f.get("line_key") else {"claim_key": f.get("claim_key"), "service_date": ln["svc"],
                                            "procedure_code": tcode.get(k) or ln["cpt"]}
        try:
            once = True if ema_item else bool(code_once(probe))
        except Exception:       # noqa: BLE001  (a rule that cannot tell leaves the line as its own)
            once = True
        if not once:
            # the line's figures are the code's on that date, not this line's own: the payments are still read (paid_in_ema
            # closes every item of the code together when they cover all of them), its outcome stays 'shared_line'
            res["shared_line"] = True
    grp = f.get("payer_group")
    own_carc = _carc_key(f.get("carc"))[1] if f.get("carc") else None
    thr = _threshold(f)
    after_ema: list = []
    first_wo: str | None = None
    counted: list = []
    routine_co: list = []
    others_later = False
    any_after = False
    paid_before_rows: list = []
    anchors = []
    takeback = 0
    own_tk = f.get("transaction_key")
    own_paid = int(f.get("paid_cents") or 0)
    # a second payer's denial of the share the first payer left (detect DN7): what the first payer paid, before the denial or
    # after it, is its own part of the service, never a payment of the share, so it is no payment "before" the denial either
    share = _ev(f).get("second_share")
    first_payer = share.get("first_payer") if isinstance(share, dict) else None
    # an EMA-only denial's lines have a day each, the day of their own refusal (evidence 'lines', the fifth entry): money
    # posted on a line after it is money since, though the item's day, its largest refusal's (denial_day), came later
    own_day = {i: str(x[4])[:10] for i, x in enumerate(_ev(f).get("lines") or []) if isinstance(x, (list, tuple)) and len(x) > 4 and x[4]} \
        if ema_item else {}
    # ... and where the payer paid a part of a line in the answer that refused the rest (C5 names the lines), or up to the last
    # day it posted the refusal that still stands, that money is neither before nor since the refusal, and the patient's
    # payment of its own part of the line settles no refusal
    paid_with = dict(enumerate(_ev(f).get("line_paid_with") or [])) if ema_item else {}
    last_word = dict(enumerate(_ev(f).get("line_last_refused") or [])) if ema_item else {}
    patients_part = dict(enumerate(_ev(f).get("line_patient_part") or [])) if ema_item else {}
    for k, ln in chosen:
        key = (ln["link"], ln["svc"], ln["cpt"])
        prows = pays.get(key, [])
        if first_payer:
            theirs = [p for p in prows if first_payers(p, share, f.get("payment_date"))]
            res["first_payer_paid"] = res.get("first_payer_paid", 0) + sum(p["cents"] or 0 for p in theirs)
            prows = [p for p in prows if p not in theirs]

        def is_own(p: dict) -> bool:
            # the item's own remittance: its trace, or another number C1 paired with that trace (EMA keyed it wrong)
            return bool(own_ck and p["ckey"] == own_ck) or bool(own_tk and p.get("pair") == own_tk)
        mine = [p["posted"] for p in prows if is_own(p)]
        if ema_item:
            anchor, basis = (own_day.get(k) or _ev(f).get("first_denial_posted") or ln["denial_first_posted"] or f.get("payment_date"),
                             "own_posting")
        elif mine:
            anchor, basis = min(mine), "own_posting"
        elif posted_on:
            anchor, basis = posted_on, "own_reasons"        # (its reductions, on a posting with no check number: _posted_unnumbered)
        else:
            anchor, basis = _add(f.get("payment_date"), _lag(lags, grp, "p50")), "remit_plus_lag"
        anchors.append((anchor, basis))
        remit_day = f.get("payment_date") or anchor
        # with no posting of its own trace, the item's own payment may sit under a number EMA mistyped (or left out): an
        # EMA-only payment of exactly its own paid amount, posted within the group's usual delay of the remittance, is
        # taken for it, never for a later payment (it would close an underpayment with its own money)
        prows = sorted(prows, key=lambda q: (q["posted"] or "", q["cents"] < 0, q["check"] or ""))
        own_guess = None
        if not mine and not ema_item and own_paid > 0 and f.get("payment_date"):
            last = _add(f.get("payment_date"), _lag(lags, grp, "p95")) or ""
            own_guess = next((i for i, p in enumerate(prows)
                              if p["cents"] == own_paid and f["payment_date"] <= (p["posted"] or "") <= last
                              and not (p["in_835"] or p["match"] in ("exact", "loose") or p["cause"] in ("misnumbered", "damaged"))),
                             None)
            if own_guess is not None:
                res["own_by_amount"] = True
        after_pos = {"835": 0, "same": 0, "other": 0}         # positive payments after the anchor not yet taken back
        for i, p in enumerate(prows):
            if i == own_guess:
                continue
            if is_own(p):
                if p["cents"] < 0:
                    takeback += -p["cents"]         # the item's own remittance took back an earlier payment
                continue
            if not p["cents"]:
                continue
            sep = p["cause"] == "separate_payee" and not (ln["facility"] or 0)
            if sep:
                continue
            # a check a spreadsheet damaged is most likely an 835's: like a misnumbered one, it never closes an item
            via835 = bool(p["in_835"]) or p["match"] in ("exact", "loose") or p["cause"] in ("misnumbered", "damaged")
            if via835:
                when = p["date_835"] or p["posted"]
                after = bool(when) and bool(remit_day) and when > remit_day
            else:
                after = bool(anchor) and (p["posted"] or "") >= anchor
                if ema_item and after and (p["posted"] or "") == anchor and not same(p["group"], f, p["payer"]):
                    # another payer's payment posted the day of an EMA-only denial came before it (C5's own rule): the first
                    # payer's payment on the posting that also carried the second payer's denial never pays that denial
                    after = False
                elif after and paid_with.get(k) and (p["posted"] or "") <= (last_word.get(k) or anchor):
                    res["paid_with"] = res.get("paid_with", 0) + p["cents"]
                    continue
            row = {"check": p["check"], "posted": p["posted"], "payer": p["payer"], "group": p["group"], "cents": p["cents"],
                   "kind": "835" if via835 else "ema", "same": same(p["group"], f, p["payer"]),
                   "link": ln["link"], "date_835": p["date_835"] if via835 else None, "svc": ln["svc"], "cpt": ln["cpt"]}
            pool = "835" if via835 else ("same" if row["same"] else "other")
            cents = p["cents"]
            if after and cents < 0:
                # a takeback after the anchor cancels a later payment first; the rest cancels one made before the item
                back = min(-cents, after_pos[pool])
                after_pos[pool] -= back
                takeback += -cents - back
                cents = -back
                if not cents:
                    continue
                row = dict(row, cents=cents)
            if after:
                any_after = True
                res["payments"].append(row)
                if cents > 0:
                    after_pos[pool] += cents
                if via835:
                    res["paid_after_835"] += cents
                else:
                    after_ema.append(row)
                    if row["same"]:
                        res["paid_after_same"] += cents
                    else:
                        res["paid_after_other"] += cents
            else:
                res["paid_before"] += cents
                if cents > 0:
                    paid_before_rows.append(row)
        for z in reasons.get(key, []):
            if z["grp"] in ("", "PR"):
                continue
            mine_reason = own_carc is not None and z["code"] == own_carc
            if z["cls"] in ROUTINE_CLASSES and not mine_reason:
                if z["grp"] == "CO" and z["code"] in ROUTINE_SHORT_CODES and (z["contr"] or 0) > 0:
                    # with the days EMA posted a check on the line (and the 835 each carries), and whether the anchor is the
                    # day EMA posted the item's own answer (_routine_late)
                    checks: dict[str, list] = defaultdict(list)
                    for q in pays.get(key, []):
                        if q.get("check") and q.get("posted"):
                            checks[str(q["posted"])[:10]].append(q.get("tk835"))
                    routine_co.append(dict(z, anchor=anchor, checks=checks, own_day=bool(mine) and not ema_item,
                                           svc=ln["svc"], cpt=ln["cpt"]))
                continue
            cents = (z["contr"] or 0) + (z["nonc"] or 0)
            res["reasons"].append([z["grp"], z["code"], cents, z["first"]])
            counted.append(dict(z, anchor=anchor, cents=cents, own=mine_reason))
            if z["last"] and anchor and z["last"] > anchor:
                others_later = True
        res["patient_after"] += max(0, (ln["pat_after_denial"] or 0) - (patients_part.get(k) or 0))
        res["patient_paid"] = res.get("patient_paid", 0) + (ln["pat_paid_joined"] or 0)
    res["anchor"], res["anchor_basis"] = anchors[0] if anchors else (None, None)
    if ema_item:
        res["anchor"] = _ev(f).get("first_denial_posted") or res["anchor"]          # the item's own day
    # what was paid before the item and still stands: takebacks (by the item's own remittance, or later) net it out
    res["taken_back"] = takeback
    res["paid_before"] = max(0, res["paid_before"] - takeback)
    if ema_item and any("balance left" in str(b) for b in _ev(f).get("expected_basis") or []):
        # an EMA-only denial valued at the balance the first payer left (C5, E17): that payer's payment is already taken
        # off the item's value, so it is the share the second payer was asked for, never a payment "before" this denial
        res["first_payer_paid"] = res["paid_before"]
        res["paid_before"] = 0
    if not res["paid_before"]:
        paid_before_rows = []
    # what the patient paid on the line (the copay, coinsurance or deductible the payer put on the patient) is part of what
    # a service brings: the item's own payer's later payment of its part on a check, the patient's share beside it, pays the
    # item (an Anthem Medicare Advantage 99212 paid in full with the copay is paid, not half paid). Never for a short
    # payment (its shortfall already leaves the patient's share out), never beside another payer's payment or a posting
    # that only moved a payment from another line (no check), and never for an item valued at the balance a first payer
    # left (that patient's money is the first payer's share, not this payer's)
    balance_left = bool(first_payer) or ema_item and any("balance left" in str(b) for b in _ev(f).get("expected_basis") or [])
    checked = any(r["same"] and r["check"] and r["cents"] > 0 for r in after_ema)
    cover = (max(0, res.get("patient_paid") or 0) if checked and not balance_left and f.get("category") not in SHORT_CATEGORIES
             else 0)
    res["patient_cover"] = cover
    after_ema.sort(key=lambda r: (r["posted"] or "", r["check"] or ""))
    if after_ema:
        a = after_ema[0]
        res["first_paid_after"] = {"date": a["posted"], "check_tail": _tail(a["check"]), "payer": a["payer"], "cents": a["cents"],
                                   "same_payer": a["same"]}
    if paid_before_rows:
        b = min(paid_before_rows, key=lambda r: (r["posted"] or "", r["check"] or ""))
        res["paid_before_first"] = {"date": b["posted"], "check_tail": _tail(b["check"]), "payer": b["payer"], "cents": b["cents"],
                                    "kind": b["kind"]}
    net = sum(z["cents"] for z in counted)
    contr = sum(z["contr"] for z in counted)
    nonc = sum(z["nonc"] for z in counted)
    res["carcs"] = sorted({f"{z['grp']}-{z['code']}" for z in counted if z["cents"]})
    category = "denial" if ema_item else f.get("category")
    if net > 0:
        res["written_off"] = net
        res["written_off_kind"] = "contractual" if contr >= nonc else "noncontractual"
        pos = [z for z in counted if z["cents"] > 0]
        first_wo = min((z["first"] for z in pos if z["first"]), default=None)
        res["written_off_on"] = max((z["last"] for z in counted if z["last"]), default=None)
        # at posting: every posting of the write-off falls on or before the day EMA posted the payer's answer (of an EMA-only
        # denial refused in several answers, each line's own); anything posted to it later (a reversal and a new write-off
        # included) is a person's doing
        at_ = all((z["last"] or z["first"] or "") <= ((z["anchor"] if ema_item else res["anchor"]) or "")
                  for z in counted if z["cents"] or z["contr"] or z["nonc"])
        res["written_off_when"] = "at_posting" if first_wo and at_ else "later"
        hrows = handled.get(f.get("line_key") or "", [])
        if res["written_off_when"] == "at_posting" and _has_handled(hrows, counted):
            res["evidence_level"] = "rule_proven"
        elif res["written_off_when"] == "at_posting" and _rule_ignored(hrows, counted):
            res["evidence_level"] = "rule_ignored"      # the export shows EMA's rule ignored it: not an automatic write-off
        elif res["written_off_when"] == "at_posting":
            res["evidence_level"] = "posting_day"
    # the outcome (strict reading: a write-off at posting is never counted as work)
    denial_type = any(z["cls"] not in ROUTINE_CLASSES and z["code"] not in NOT_DENIAL_CODES and z["cents"] > 0 for z in counted)
    pending = any(z["cls"] in PENDING_CLASSES and z["cents"] > 0 for z in counted)
    timely = [z for z in counted if z["cls"] == TIMELY_CLASS and z["cents"] > 0]
    earlier_other = [z for z in counted if z["cls"] not in (TIMELY_CLASS,) + ROUTINE_CLASSES]
    lost_timely = bool(timely) and (bool(earlier_other) and min(z["first"] or "" for z in timely) > min(z["first"] or "" for z in earlier_other)
                                    or (own_carc is not None and own_carc != "29" and f.get("category") in ("denial", "bundling")))
    patient_kinds = ("denial", "bundling")
    co_closed = any(z["grp"] == "CO" and z["cents"] > 0 for z in counted)
    # (a patient's payment settles what it could pay for, half of it or more, as in states.settled_in_ema: the dollar or two left of a copay, posted
    # on the visit the payer had refused beside it, closed that visit. 30 Dec 2026)
    enough = max(1, math.ceil(CLOSE_SHARE * (f.get("shortfall_cents") or 0)))
    moved = category in patient_kinds and res["patient_after"] >= enough and co_closed and not no_patient
    res["moved_to_patient"] = moved
    nothing_after = not any_after and res["patient_after"] == 0 and not others_later
    pay_after = res["paid_after_same"] + res["paid_after_other"]
    on = None
    if _paid_with_patient(res["paid_after_same"], cover, f):
        out, on = "paid_after", (res["first_paid_after"] or {}).get("date")
    elif res["paid_after_other"] > 0 and res["paid_after_other"] >= thr:
        out, on = "paid_after_other", (res["first_paid_after"] or {}).get("date")
    elif moved:
        out, on = "patient", res["written_off_on"]
    elif res["paid_before"] > 0 and category in patient_kinds and (f.get("paid_cents") or 0) == 0:
        out, on = "paid_before", (res["paid_before_first"] or {}).get("date")
    elif net > 0:
        at = res["written_off_when"] == "at_posting"
        on = first_wo if at else res["written_off_on"]
        if lost_timely:
            out = "lost_to_timely_filing"
        elif at and pending:
            out = "written_off_while_pending"
        elif at and denial_type and nothing_after and res.get("evidence_level") != "rule_ignored":
            out = "auto_written_off"
        elif at:
            out = "written_off_at_posting" if denial_type or res["written_off_kind"] == "noncontractual" else "contractual_at_posting"
        else:
            out = "written_off_later" if denial_type or res["written_off_kind"] == "noncontractual" else "contractual_later"
    elif pay_after > 0:
        out, on = "paid_after_partial", (res["first_paid_after"] or {}).get("date")
    elif routine_co and (res["balance"] or 0) <= 0:
        # closed by the routine contractual reduction (CO-45 and the like): for an underpayment or a downcode that is
        # the shortfall accepted as contractual; for a denial, EMA posted it under a routine reason
        first_r = min((z["first"] for z in routine_co if z["first"]), default=None)
        # at posting only when every posting of it is a payer's answer's (_routine_late): a contractual adjustment posted by
        # itself closed the line later, on its own day, whether before the day EMA posted the item's own answer (the claim
        # answered again after it) or after (the check of 11 Dec 2026: a denied lesion's line, priced by its answer's CO-45
        # the day it posted, was closed by the rest taken off as CO-45 months later, and read as taken as contractual the
        # day the remittance posted); a later answer's own pricing posted with it is no person's
        last_r = max((z["last"] or z["first"] for z in routine_co if z["last"] or z["first"]), default=None)
        late, need = _routine_late(routine_co, res["bill"] or bill, pricing)
        if need:
            res["pricing_needed"], res["answers_after"] = True, need
        at = bool(first_r) and bool(res["anchor"]) and not late
        out, on = ("contractual_at_posting", first_r) if at else ("contractual_later", max(late) if late else last_r or first_r)
        res["written_off_kind"] = "contractual"
        res["written_off_when"] = "at_posting" if at else "later"
        short = f.get("shortfall_cents") or 0
        routine = sum(z["contr"] for z in routine_co)
        res["contractual_routine"] = min(routine, short) if short > 0 else routine
    elif res["action"] and WORK_ACTIONS.search(res["action"] or ""):
        out, on = "action", ln0.get("action_on")
    elif (res["balance"] or 0) <= 0:
        out, on = "closed_unexplained", ln0.get("last_posted")
    else:
        out = "open"
    if res["shared_line"]:
        # EMA's line holds this code more than once: no outcome of this line's own (its payments are read together, by
        # paid_in_ema); what was paid or written off before is the code's, perhaps another line's, never this line's proof
        res["outcome"], res["outcome_on"] = "shared_line", None
        res["paid_before"], res["paid_before_first"] = 0, None
        res.update(written_off=0, written_off_kind=None, written_off_when=None, written_off_on=None, evidence_level=None, pattern=None)
        return res
    if out in WRITE_OFF_OUTCOMES:
        # the reason that took the most; a line closed by the routine reduction alone is named by that reason (CO-45)
        top = max(counted, key=lambda z: z["cents"], default=None) or max(routine_co, key=lambda z: z["contr"] or 0, default=None)
        res["pattern"] = _pattern(f, f"{top['grp']}-{top['code']}" if top else None)
        if (policy.get(res["pattern"]) or {}).get("decision") == "accept":
            out = "written_off_by_policy"
    res["outcome"], res["outcome_on"] = out, on
    return res


EQUIV_KEY = "ema:payer_equivalence"
EQUIV_MIN_CHECKS, EQUIV_MIN_SHARE = 3, 0.05


def learn_payer_equivalence(conn: sqlite3.Connection) -> dict:
    """Which EMA payer groups are the same payer as each 835 payer, learned from the checks EMA posted under a number that
    is exactly an 835 trace of that payer (the same money): {835 payer name: [EMA payer groups]}. A group counts when at
    least 3 such checks and 5% of the payer's matched checks carry it (one check keyed under the wrong payer does not).
    The two vocabularies name some payers differently (a TPA, a payer's Medicare Advantage plan), so a payment by the
    item's own payer is not read as another payer's. Kept in meta ema:payer_equivalence; classify_checks refreshes it."""
    out: dict[str, list] = {}
    if not _table(conn, "transactions"):
        return out
    per: dict[str, Counter] = defaultdict(Counter)
    for name, grp, n in conn.execute("""SELECT t.payer_name, c.payer_group, COUNT(*) FROM ema_checks c
                                        JOIN transactions t ON t.transaction_key = c.trace_key
                                        WHERE c.match = 'exact' AND c.payer_group IS NOT NULL AND t.payer_name IS NOT NULL
                                        GROUP BY 1, 2"""):
        per[name][grp] += n
    for name, groups in per.items():
        total = sum(groups.values())
        keep = sorted(g for g, n in groups.items() if n >= EQUIV_MIN_CHECKS and n >= EQUIV_MIN_SHARE * total)
        if keep:
            out[name] = keep
    _set_meta(conn, EQUIV_KEY, out)
    conn.commit()
    return out


def _payer_matcher(conn: sqlite3.Connection, own_payer: dict) -> Callable[[Any, dict], bool]:
    """same(EMA payer group, item, EMA payer name): the item's own payer, by the group names (_same_payer) or by the EMA
    groups seen paying the item's 835 payer's own traces (learn_payer_equivalence). A company's plan EMA names into the
    Medicaid catch-all is that company's (_catch_all_company), never the state's Medicaid: a Medicare Advantage plan's
    check posted under '<company> Medicaid Community Plan' never pays a Medicaid denial as Medicaid's own."""
    equiv = {k: set(v) for k, v in (_meta(conn, EQUIV_KEY, {}) or {}).items() if isinstance(v, list)}

    def same(group: Any, f: dict, payer: Any = None) -> bool:
        if not group:
            return False
        co = _catch_all_company(group, payer)
        if co is not None:
            return bool(f.get("payer_group")) and co == _family(f.get("payer_group"))
        if f.get("payer_group") and _same_payer(group, f.get("payer_group")):
            return True
        name = own_payer.get(f.get("transaction_key") or "") or f.get("payer_name")
        return bool(name) and group in equiv.get(name, ())
    return same


def _handling_for(rows: list[tuple], counted: list[dict]) -> list[str]:
    """What EMA's ERA-lines export recorded its posting rule doing with these reasons: the handling of each matching row
    (WRITE_OFF, IGNORE, TRANSFER_RESPONSIBILITY ...)."""
    if not rows:
        return []
    want = {(z["grp"], z["code"]) for z in counted if z["cents"] > 0}
    codes = {c for _g, c in want}
    return [st for g, c, st in rows if (g, c) in want or (not g and c in codes)]


def _has_handled(rows: list[tuple], counted: list[dict]) -> bool:
    """EMA's ERA-lines export recorded its posting rule writing off one of these reasons (handling WRITE_OFF)."""
    return "WRITE_OFF" in _handling_for(rows, counted)


def _rule_ignored(rows: list[tuple], counted: list[dict]) -> bool:
    """EMA's ERA-lines export has rows for these reasons and none says WRITE_OFF: its posting rule left the adjustment
    alone, so a write-off posted the same day was someone's (or something else's), not the rule's."""
    got = _handling_for(rows, counted)
    return bool(got) and "WRITE_OFF" not in got


# ------------------------------------------------------------------------------------------------------- C6: paid in EMA
def _used(p: dict) -> tuple:
    """The payment a closure counts as recovered, at the grain EMA posts it: the check, its posting day and the line (EMA
    claim number, date and code). One check paying two lines of a claim is two recoveries; two items on one line share one."""
    return (p["check"], p["posted"], p["link"], p.get("svc"), p.get("cpt"))


def waiting_to_fold(det: Any) -> set[str]:
    """The items the archive's rules fold this run into another listed item (archive_rules.hook_fold runs after the EMA
    steps): repeats of a service whose carrier holds it. EMA's payment closes the service once, on its carrier, and the
    repeat folds into it: never a closed item of its own beside it (the checker of 2026-12-02: three closures of one
    service on one payment, two of them first seen that run). An item a person worked never folds: it is judged as ever."""
    pending = [a for a in (getattr(det, "archive_folds", None) or []) if a.get("into") in det.findings
               and a.get("finding_id") in det.findings]
    if not pending:
        return set()
    from .archive_rules import worked_ids
    worked = set(worked_ids(det.conn, [a["finding_id"] for a in pending]))
    return {a["finding_id"] for a in pending if a["finding_id"] not in worked}


def paid_in_ema(conn: sqlite3.Connection, findings: Iterable[dict], outcomes: dict, *, closes: bool = True,
                folding: Iterable[str] = ()) -> dict[str, dict]:
    """C6 (amendment E5): close or confirm what EMA shows paid. A payment counts only when no 835 carries its check (not
    matched, not misnumbered), it is not the ASC's separate-payee money, it is on the item's own mapped line (not a
    facility claim), the claim carries the code once on that date, and EMA posted it after the item's own remittance.
    Same payer group and at least half of what the item is expected to bring (95% of the shortfall for downcoding and
    underpayment) closes it; another payer's payment gives a hint about a second payer; less gives a "partly paid per
    EMA" hint; a payment before the item's remittance gives the paid-before hint (G4), never a closure. Later payments
    an 835 carries are the archive rules' (the 835 decides). The patient's money counts only beside the payer's own
    payment on a check (o['patient_cover']): the payer's payment is then judged against the share it owes, half of what
    the item is expected to bring less what the patient paid (_paid_with_patient), and the patient's part is returned
    ('patient_cents', 'patient_date') for a proof row of its own.
    Returns {finding id: {'action': 'close'|'hint_other_payer'|'hint_partial'|'hint_paid_before', 'paid_cents', 'date',
    'check_tail', 'payer', 'note', 'hint', 'used': (check, posted, link, date of service, code)}}. The wiring calls _mark_paid for 'close' when
    REMITWATCH_EMA_CLOSES is on, else sets the hint; with closes=False the note is worded as a hint. `folding`: the items
    that fold into another this run (waiting_to_fold): their carrier is judged for them, never they on their own."""
    out: dict[str, dict] = {}
    skip = set(folding or ())
    findings = [f for f in findings if f.get("finding_id") not in skip]
    shared: dict[tuple, list] = defaultdict(list)
    for f in findings:
        fid = f.get("finding_id")
        o = outcomes.get(fid)
        if not o or f.get("auto_status") or f.get("signal") in CLAIM_SIGNALS or not _wanted(f):
            continue
        if o.get("covered") and o.get("shared_line") and o.get("link") and o.get("lines") and not o.get("facility"):
            shared[tuple(o["lines"][0])].append(f)
            continue
        if not o.get("covered") or o.get("shared_line") or not o.get("link"):
            continue
        if o.get("facility") and f.get("signal") != "EMA_DENIED":
            continue
        thr = _threshold(f)
        same, other = o.get("paid_after_same") or 0, max(0, (o.get("paid_after_other") or 0) - twin_lines.shares(f))
        rows = [p for p in o.get("payments") or [] if p["kind"] == "ema"]
        as_of = o.get("as_of")
        # the patient's share beside the payer's payment (o['patient_cover']: what the patient paid on the line; none for a
        # short payment): the payer's payment is then judged against the share it owes (_paid_with_patient)
        cover = o.get("patient_cover") or 0
        ranked = _paid_at_rank(conn, f, o, same) if same > 0 and not _paid_with_patient(same, cover, f) else None
        if ranked:
            # K9: the payer paid this line in EMA at its share for the line's rank, under a check no 835 carries: payment
            first = min((p for p in rows if p["same"]), key=lambda p: (p["posted"] or "", p["check"] or ""))
            payer = first["payer"] or first["group"]
            note = (f"Paid per EMA: {payer} paid {_usd(same)} on {first['posted']} (check ending {_tail(first['check'])}, not in the "
                    f"835 feed), {ranked}. Reopen it if that payment is for something else.")
            out[fid] = {"action": "close", "paid_cents": same, "date": first["posted"], "check_tail": _tail(first["check"]),
                        "payer": payer, "note": note if closes else f"Paid per EMA: {payer} paid {_usd(same)}, {ranked}: check before marking it paid",
                        "hint": f"Paid per EMA: {payer} paid {_usd(same)} on {first['posted']} (no 835), {ranked}: check before marking it paid",
                        "used": _used(first), "patient_cents": 0, "patient_date": None, "no835": True}
            continue
        if _paid_with_patient(same, cover, f):
            first = min((p for p in rows if p["same"]), key=lambda p: (p["posted"] or "", p["check"] or ""))
            payer = first["payer"] or first["group"]
            note = (f"EMA shows {_usd(same)} paid by {payer} on {first['posted']} (check ending {_tail(first['check'])}, "
                    + (f"and {_usd(cover)} paid by the patient on the line, " if same < thr and cover else "")
                    + f"postings through {as_of}). Reopen it if that payment is for something else.")
            out[fid] = {"action": "close", "paid_cents": same, "date": first["posted"], "check_tail": _tail(first["check"]),
                        "payer": payer, "note": note,
                        "hint": f"EMA shows {_usd(same)} paid by {payer} on {first['posted']} (no 835): check before marking it paid",
                        "used": _used(first),
                        # the patient's money that, beside the payer's payment, made the item paid: a proof row of its own
                        # (detect._close_from_ema), dated by its newest posting where the store keeps it
                        "patient_cents": cover if same < thr and cover else 0,
                        "patient_date": o.get("patient_paid_on") if same < thr and cover else None}
            b = o.get("paid_before_first") or {}
            if (f.get("category") in ("denial", "bundling") and not (f.get("paid_cents") or 0) and b
                    and (o.get("paid_before") or 0) >= thr and (o.get("balance") or 0) < -CREDIT_MIN):
                # the line was paid before this denial and the later payment left it in credit: a duplicate payment the payer
                # may take back (the credit item lists it), not money recovered by working this item
                dup = (f"Already paid: EMA shows this line paid {_usd(o['paid_before'])} by {b.get('payer') or 'insurance'} on "
                       f"{b.get('date')}, before this denial. The {_usd(same)} posted on {first['posted']} (check ending "
                       f"{_tail(first['check'])}) left the line in credit: it looks like a duplicate payment the payer may take "
                       "back, so nothing is counted as recovered here")
                out[fid].update(recover_cents=0, duplicate=True, note=dup, hint=dup)
            if not closes:
                out[fid]["note"] = out[fid]["hint"]
        elif other > 0 and other >= thr:
            first = min((p for p in rows if not p["same"]), key=lambda p: (p["posted"] or "", p["check"] or ""))
            payer = first["payer"] or first["group"]
            hint = (f"EMA shows {_usd(other)} paid by {payer}, another payer, on {first['posted']} (check ending "
                    f"{_tail(first['check'])}): a second payer may have paid it; confirm before marking it paid")
            out[fid] = {"action": "hint_other_payer", "paid_cents": other, "date": first["posted"],
                        "check_tail": _tail(first["check"]), "payer": payer, "note": hint, "hint": hint,
                        "used": _used(first)}
        elif same + other > 0:
            first = min(rows, key=lambda p: (p["posted"] or "", p["check"] or ""))
            short = f.get("category") in SHORT_CATEGORIES
            hint = (f"Partly paid per EMA: {_usd(same + other)} posted on {first['posted']} (check ending {_tail(first['check'])}), "
                    + ("less than the shortfall" if short else "less than half of what this is expected to bring"))
            out[fid] = {"action": "hint_partial", "paid_cents": same + other, "date": first["posted"],
                        "check_tail": _tail(first["check"]), "payer": first["payer"] or first["group"], "note": hint, "hint": hint,
                        "used": _used(first)}
        elif (o.get("paid_before") or 0) > 0 and o.get("paid_before_first") and f.get("category") in ("denial", "bundling") \
                and not (f.get("paid_cents") or 0) and not cancelled.of(f):       # (a claim the practice cancelled says so, and nothing else)
            b = o["paid_before_first"]
            payer = b.get("payer") or "insurance"
            hint = (f"EMA shows this line paid {_usd(o['paid_before'])} by {payer} on {b.get('date')}, before this denial: "
                    "check whether the denial is a duplicate or a second payer's answer")
            out[fid] = {"action": "hint_paid_before", "paid_cents": o["paid_before"], "date": b.get("date"),
                        "check_tail": b.get("check_tail"), "payer": payer, "note": hint, "hint": hint, "used": None}
    out.update(_paid_in_ema_shared(shared, outcomes, closes))
    # a hint, never a closure: the service paid on another of EMA's claims for the same patient, date and code (the store's
    # copy of EMA's lines and payments is partial, so a payment it does not hold cannot be seen)
    rest = [(f, outcomes[f["finding_id"]]) for f in findings if f.get("finding_id") in outcomes and f["finding_id"] not in out
            and not f.get("auto_status") and not f.get("hint") and _wanted(f) and f.get("signal") not in CLAIM_SIGNALS
            and (outcomes[f["finding_id"]].get("lines") or []) and outcomes[f["finding_id"]].get("covered")
            and not outcomes[f["finding_id"]].get("facility") and outcomes[f["finding_id"]].get("outcome") not in PAID_OUTCOMES]
    if rest:
        elsewhere = _paid_on_another_claim(conn, [tuple(o["lines"][0]) for _f, o in rest])
        for f, o in rest:
            got = elsewhere.get(tuple(o["lines"][0])) or {}
            if (got.get("cents") or 0) >= _threshold(f):
                payer = got["payers"][0] if len(got.get("payers") or []) == 1 else None
                hint = (f"EMA shows {_usd(got['cents'])} paid{' by ' + payer if payer else ''} on another of its claims for this "
                        "patient, date and code: check whether that paid this service (a resubmission, or the service billed "
                        "twice) before working it")
                out[f["finding_id"]] = {"action": "hint_paid_elsewhere", "paid_cents": got["cents"], "date": None,
                                        "check_tail": None, "payer": payer, "note": hint, "hint": hint, "used": None}
    return out


def _paid_in_ema_shared(shared: dict[tuple, list], outcomes: dict, closes: bool) -> dict[str, dict]:
    """C6 for a code the claim carries more than once on the date (EMA's line holds them together): what the payer paid on
    the code after the latest of the items' denials is compared with the sum of what each item must reach. Covering them
    all closes each one with its part of the payment (split by what each was expected to bring); less is a partly-paid hint
    on each; another payer's payment covering them all is the rebilled hint the wiring judges (PM case C02)."""
    out: dict[str, dict] = {}
    for _key, group in shared.items():
        os_ = [outcomes[f["finding_id"]] for f in group]
        need = sum(_threshold(f) for f in group)
        same = min(o.get("paid_after_same") or 0 for o in os_)          # after the latest denial of the code
        # (less the patient's share of the claim's other lines of the code, which a supplement paid: twin_lines)
        other = max(0, min(o.get("paid_after_other") or 0 for o in os_) - max(twin_lines.shares(f) for f in group))
        rows = [p for o in os_ for p in o.get("payments") or [] if p["kind"] == "ema"]
        weights = [max(1, f.get("expected_cents") or f.get("shortfall_cents") or 0) for f in group]
        total_w = sum(weights)
        n = len(group)
        for f, o, w in zip(group, os_, weights):
            fid = f["finding_id"]
            if same > 0 and same >= need and any(p["same"] for p in rows):
                first = min((p for p in rows if p["same"]), key=lambda p: (p["posted"] or "", p["check"] or ""))
                payer = first["payer"] or first["group"]
                part = int(round(same * w / total_w))
                note = (f"EMA shows {_usd(same)} paid by {payer} on {first['posted']} for the {n} listed line(s) of {f.get('procedure_code')} "
                        f"on this date (check ending {_tail(first['check'])}, postings through {o.get('as_of')}); this line's part is "
                        f"{_usd(part)}. Reopen it if that payment is for something else.")
                hint = f"EMA shows {_usd(same)} paid by {payer} on {first['posted']} for this code and date (no 835): check before marking it paid"
                out[fid] = {"action": "close", "paid_cents": part, "date": first["posted"], "check_tail": _tail(first["check"]),
                            "payer": payer, "note": note if closes else hint, "hint": hint, "used": _used(first) + (fid,),
                            "shared": n}
            elif other > 0 and other >= need and any(not p["same"] for p in rows):
                first = min((p for p in rows if not p["same"]), key=lambda p: (p["posted"] or "", p["check"] or ""))
                payer = first["payer"] or first["group"]
                part = int(round(other * w / total_w))
                hint = (f"EMA shows {_usd(other)} paid by {payer}, another payer, on {first['posted']} for the {n} listed line(s) of this code "
                        f"(check ending {_tail(first['check'])}): a second payer may have paid it; confirm before marking it paid")
                out[fid] = {"action": "hint_other_payer", "paid_cents": part, "date": first["posted"], "check_tail": _tail(first["check"]),
                            "payer": payer, "note": hint, "hint": hint, "used": _used(first) + (fid,), "shared": n}
            elif same + other > 0 and rows:
                first = min(rows, key=lambda p: (p["posted"] or "", p["check"] or ""))
                hint = (f"Partly paid per EMA: {_usd(same + other)} posted for {f.get('procedure_code')} on this date ({first['posted']}, check "
                        f"ending {_tail(first['check'])}), for {n} listed line(s) of the code: less than they are expected to bring; check "
                        "which line it paid")
                out[fid] = {"action": "hint_partial", "paid_cents": same + other, "date": first["posted"], "check_tail": _tail(first["check"]),
                            "payer": first["payer"] or first["group"], "note": hint, "hint": hint, "used": None, "shared": n}
    return out


# ---------------------------------------------------------------------------------------------- C2: written off in EMA
def written_off_in_ema(conn: sqlite3.Connection, findings: Iterable[dict], outcomes: dict) -> dict[str, dict]:
    """C2 (Build 1 v2): what EMA wrote off on an item's own line. The postings counted are the payer's insurance
    adjustments (contractual or not) with a non-routine reason or the item's own reason, outside group PR, on the item's
    line, netted so reversals cancel; the total counts only above $0, and only where the claim carries the code once on
    that date. written_off_cents = the larger of the ERA-lines figure already on the item and min(net, the item's value):
    the two are never added. The value is the shortfall, else the expected amount, else (detect could not price the
    item) the line's charge less what was paid on it before; written_off_basis says which. Never on the ASC's facility
    claims, never a payment, never a closure.
    Returns {finding id: {'written_off_cents', 'written_off_on', 'written_off_source', 'written_off_kind',
    'written_off_when', 'evidence_level', 'written_off_basis'}}."""
    out: dict[str, dict] = {}
    for f in findings:
        fid = f.get("finding_id")
        o = outcomes.get(fid)
        if not o or f.get("auto_status") or not _wanted(f) or f.get("signal") in CLAIM_SIGNALS:
            continue
        if not o.get("covered") or o.get("shared_line") or not o.get("link"):
            continue
        if o.get("facility") and f.get("signal") != "EMA_DENIED":
            continue
        net = o.get("written_off") or 0
        era = f.get("written_off_cents") or 0
        short = f.get("shortfall_cents") or 0
        expected = f.get("expected_cents") or 0
        # the item's value caps the figure: its shortfall, else what it is expected to bring, else (an item detect could not
        # price) what was billed on the line and not paid before it; never the line's whole write-off from every payer
        if short > 0:
            cap, basis = short, "shortfall"
        elif expected > 0:
            cap, basis = expected, "expected"
        else:
            cap, basis = max(0, (o.get("charges") or 0) - (o.get("paid_before") or 0) - (f.get("paid_cents") or 0)), "charge_less_paid"
        prod = max(0, min(net, cap))
        cents = max(era, prod)
        if cents <= 0:
            continue
        source = "production" if prod >= era and prod > 0 else "era_lines"
        kind = "moved_to_patient" if o.get("moved_to_patient") and o.get("outcome") == "patient" else o.get("written_off_kind")
        out[fid] = {"written_off_cents": cents,
                    "written_off_on": o.get("written_off_on") if source == "production" else f.get("written_off_on"),
                    "written_off_source": source, "written_off_kind": kind,
                    "written_off_when": o.get("written_off_when") if source == "production" else None,
                    "evidence_level": o.get("evidence_level"), "written_off_basis": basis if source == "production" else "era_lines"}
    return out


# ------------------------------------------------------------------------------------- the write-off policy (O11)
def set_policy(conn: sqlite3.Connection, pattern: str, decision: str, user: str) -> dict:
    """Owner decision O11: mark a write-off pattern (payer group|code|modifier|reason) 'accept' (EMA's rule is right: its
    items leave the work queue as written off by policy, still findable) or 'pursue' (the default). Records who and when."""
    if decision not in ("accept", "pursue"):
        raise ValueError("decision is accept or pursue")
    pol = _meta(conn, POLICY_KEY, {}) or {}
    pol[str(pattern)[:200]] = {"decision": decision, "by": str(user or "")[:80], "at": _now()}
    _set_meta(conn, POLICY_KEY, pol)
    conn.commit()
    return pol[str(pattern)[:200]]


def policy_summary(conn: sqlite3.Connection, findings: Iterable[dict], outcomes: dict, *, today: str | None = None) -> list[dict]:
    """The pattern table for owner decision O11 (G5, amendment 8): payer group x code x modifier x reason of the items EMA
    wrote off, with items, dollars, how many are still appealable, how many were written off at posting, and the share of
    the archive's zero-paid items of the pattern later closed as paid. Largest first."""
    t = _today(today)
    pol = _meta(conn, POLICY_KEY, {}) or {}
    pats: dict[str, dict] = {}
    for f in findings:
        o = outcomes.get(f.get("finding_id")) or {}
        if o.get("outcome") not in WRITE_OFF_OUTCOMES or not o.get("pattern"):
            continue
        p = pats.setdefault(o["pattern"], {"pattern": o["pattern"], "items": 0, "cents": 0, "appealable": 0, "appealable_cents": 0,
                                           "at_posting": 0, "auto": 0, "rule_proven": 0})
        cents = f.get("shortfall_cents") or 0
        p["items"] += 1
        p["cents"] += cents
        if f.get("appeal_deadline") and f["appeal_deadline"] >= t:
            p["appealable"] += 1
            p["appealable_cents"] += cents
        p["at_posting"] += o.get("written_off_when") == "at_posting"
        p["auto"] += o.get("outcome") == "auto_written_off"
        p["rule_proven"] += o.get("evidence_level") == "rule_proven"
    if pats and _table(conn, "findings"):
        hist: dict[str, list] = {}
        for grp, code, mods, carc, resolved in conn.execute(
                """SELECT payer_group, procedure_code, modifiers, carc, status = 'resolved' AND auto_note IS NOT NULL
                   FROM findings WHERE COALESCE(paid_cents, 0) = 0 AND line_key IS NOT NULL"""):
            m = (mods or "").split(",")[0].strip()
            for g in ("CO", "OA", "PI", "CR"):
                key = f"{grp or ''}|{code or ''}|{m}|{g}-{carc or ''}"
                if key in pats:
                    h = hist.setdefault(key, [0, 0])
                    h[0] += 1
                    h[1] += 1 if resolved else 0
        for key, p in pats.items():
            h = hist.get(key)
            p["later_paid_share"] = round(h[1] / h[0], 3) if h and h[0] else None
    for key, p in pats.items():
        p.setdefault("later_paid_share", None)
        p["decision"] = (pol.get(key) or {}).get("decision", "pursue")
    return sorted(pats.values(), key=lambda p: (-p["cents"], p["pattern"]))


# ------------------------------------------------------------------------------------------ C5: denials only EMA saw
def _lines_835_by_bill(conn: sqlite3.Connection, bills: Iterable[str]) -> dict[str, list]:
    """Every 835 line of these bills: (date, code, original code, claim status, payment date, claim key, line key, payer, its filing indicator)."""
    out: dict[str, list] = defaultdict(list)
    if not _table(conn, "claims"):
        return out
    bl = sorted({b for b in bills if b})
    for part in _chunks(bl):
        _temp(conn, "ec_b5", ["bill TEXT PRIMARY KEY", "hi TEXT"], [(b, b + "~") for b in part])
        for b, *row in conn.execute("""SELECT b.bill, COALESCE(l.service_date, c.statement_from),
                    l.procedure_code, l.original_procedure_code, c.claim_status_code, c.payment_date, c.claim_key, l.line_key,
                    COALESCE(c.payer_name, t.payer_name), c.claim_filing_indicator
                FROM temp.ec_b5 b JOIN claims c ON c.patient_control_number >= b.bill AND c.patient_control_number < b.hi
                JOIN transactions t ON t.transaction_key = c.transaction_key
                LEFT JOIN lines l ON l.claim_key = c.claim_key
                WHERE rw_bill(c.patient_control_number) = b.bill AND COALESCE(t.superseded, 0) = 0"""):
            out[b].append(tuple(row))
    _drop(conn, "ec_b5")
    return out


def _its_second_insurers(conn: sqlite3.Connection, ln: dict, payer: Any, cfi: Any) -> bool:
    """Whether a remittance (its payer, its filing indicator) is the insurer's EMA holds as the line's second one, and not its first one's nor its
    first one's company's: that insurer's word, whether it filed the claim as the second's, as the first's or as refused."""
    from .codes import payer_group_kind
    from .detect import payer_company
    if not payer or not ln.get("primary_payer") or not ln.get("secondary_payer"):
        return False
    group = payer_group_kind(payer, cfi)[0]
    first, second = (er.payer_group_of(conn, ln[k])[0] for k in ("primary_payer", "secondary_payer"))
    company = payer_company(first)
    return _same_payer(group, second) and not _same_payer(group, first) and not (company and company in (payer_company(group), payer_company(second)))


def _later_payer_answers(conn: sqlite3.Connection, lines: Sequence[dict]) -> dict[tuple, tuple[set[str], int]]:
    """E1 (guard-ML): for EMA lines an 835 line seems to answer, {(link, svc, cpt): (the payer groups of those 835s, what they paid)} where
    every 835 line for the EMA line's bill (and, for a professional line, its patient), date and code is on a claim a payer
    processed as a later payer (LATER_PAYER_STATUSES), or is the line's second insurer's own (_its_second_insurers: Medicaid refused a whole
    claim as if it came first, and a repair the first plan had left unpaid stood on no list, 2 Jan 2027). Such a remittance is the second
    payer's answer (OA-23: the first payer's decision stands): it is no remittance of the first payer's, so it cannot stand for a denial the
    first payer posted in EMA when that payer's own 835 is not on file. A line with any other 835 line (an answer as primary, a whole
    claim denied, a reversal) is left out: the 835 decides there, as before. What they paid is net of their takebacks. lines: dicts with link,
    svc, cpt, bill, map_method, name_key, facility, primary_payer, secondary_payer."""
    found: dict[tuple, dict] = defaultdict(dict)       # (link, svc, cpt) -> {835 line: (claim status, 835 payer, its filing indicator, paid)}
    if not lines or not _table(conn, "lines"):
        return {}
    by_bill: dict[str, list] = defaultdict(list)
    for ln in lines:
        if ln.get("bill") and ln.get("map_method") != "conflict":
            by_bill[ln["bill"]].append(ln)
    for part in _chunks(sorted(by_bill)):
        _temp(conn, "ec_lp", ["bill TEXT PRIMARY KEY", "hi TEXT"], [(b, b + "~") for b in part])
        for b, svc, code, ocode, lk, st, payer, cfi, paid in conn.execute("""SELECT b.bill, COALESCE(l.service_date, c.statement_from),
                    l.procedure_code, l.original_procedure_code, l.line_key, c.claim_status_code, COALESCE(c.payer_name, t.payer_name),
                    c.claim_filing_indicator, COALESCE(l.paid_cents, 0)
                FROM temp.ec_lp b JOIN claims c ON c.patient_control_number >= b.bill AND c.patient_control_number < b.hi
                JOIN transactions t ON t.transaction_key = c.transaction_key
                JOIN lines l ON l.claim_key = c.claim_key
                WHERE rw_bill(c.patient_control_number) = b.bill AND COALESCE(t.superseded, 0) = 0"""):
            for ln in by_bill[b]:
                if svc == ln["svc"] and ln["cpt"] in (code, ocode):
                    found[(ln["link"], ln["svc"], ln["cpt"])][lk] = (str(st or ""), payer, cfi, paid)
    _drop(conn, "ec_lp")
    nks: dict[tuple, list] = defaultdict(list)
    for ln in lines:
        if not (ln.get("facility") or 0) and ln.get("name_key") is not None:
            nks[(ln["name_key"], ln["svc"], ln["cpt"])].append((ln["link"], ln["svc"], ln["cpt"]))
    if nks:
        _temp(conn, "ec_lpd", ["svc TEXT PRIMARY KEY"], [(d,) for d in sorted({k[1] for k in nks if k[1]})])
        _temp(conn, "ec_lpc", ["cpt TEXT PRIMARY KEY"], [(c,) for c in sorted({k[2] for k in nks if k[2]})])
        for nk, cnk, svc, code, ocode, lk, st, payer, cfi, paid in conn.execute(
                """SELECT rw_name_key(c.patient_last, c.patient_first),
                          CASE WHEN c.corrected_patient_last IS NOT NULL OR c.corrected_patient_first IS NOT NULL
                               THEN rw_name_key(COALESCE(c.corrected_patient_last, c.patient_last),
                                                COALESCE(c.corrected_patient_first, c.patient_first)) END,
                          l.service_date, l.procedure_code, l.original_procedure_code, l.line_key, c.claim_status_code,
                          COALESCE(c.payer_name, t.payer_name), c.claim_filing_indicator, COALESCE(l.paid_cents, 0)
                   FROM lines l JOIN claims c ON c.claim_key = l.claim_key
                   JOIN transactions t ON t.transaction_key = c.transaction_key
                   WHERE COALESCE(t.superseded, 0) = 0 AND l.service_date IN (SELECT svc FROM temp.ec_lpd)
                     AND (l.procedure_code IN (SELECT cpt FROM temp.ec_lpc) OR l.original_procedure_code IN (SELECT cpt FROM temp.ec_lpc))"""):
            for n in {nk, cnk} - {None}:
                for cd in {code, ocode} - {None}:
                    for key in nks.get((n, svc, cd), ()):
                        found[key][lk] = (str(st or ""), payer, cfi, paid)
        _drop(conn, "ec_lpd", "ec_lpc")
    from .codes import normalize_payer
    by_key = {(ln["link"], ln["svc"], ln["cpt"]): ln for ln in lines}
    return {key: ({normalize_payer(p)[0] for _st, p, _cfi, _paid in rows.values() if p}, sum(paid for *_x, paid in rows.values())) for key, rows in found.items()
            if all(st in LATER_PAYER_STATUSES or _its_second_insurers(conn, by_key[key], p, cfi) for st, p, cfi, _paid in rows.values())}


def _first_payers_own_denial(conn: sqlite3.Connection, ln: dict, dgrp: str | None, later: set[str]) -> bool:
    """E1 (guard-ML): whether a denial EMA posted for a line whose only 835s are a later payer's (_later_payer_answers) is the
    visit's first payer's own, which no remittance on file answers: the denying payer is the line's first payer, and none
    of the 835s is that payer's (a payer's own denial with its own 835 on file stays the 835's)."""
    if not dgrp or not ln.get("primary_payer"):
        return False
    first = er.payer_group_of(conn, ln["primary_payer"])[0]
    return _same_payer(dgrp, first) and not any(_same_payer(dgrp, g) for g in later)


def _first_payers_check(conn: sqlite3.Connection, ln: dict, checks: Iterable[tuple]) -> bool:
    """Whether one of these postings of a claim (EMA's payer name and group, each with its remittance on file) is by the insurer the line is charged to first.
    A second insurer's remittance says nothing of what the first one decided (1 Jan 2027: a visit Medicare left unpaid, which only EMA showed, stood on no
    list because the supplement's answer to it was on file)."""
    first = er.payer_group_of(conn, ln["primary_payer"])[0] if ln.get("primary_payer") else ln["payer_group"]
    other = ln.get("secondary_payer")
    return any(name == ln.get("primary_payer") or not other or first_insurers_posting(grp, name, first, er.payer_group_of(conn, other)[0], other) for name, grp in checks)


# E2 and N1 (guard-ML): how long after the payer answered the visit a line it left unpaid, with nothing on the patient and
# no reason posted, is listed (EMA posts the rest of an answer within weeks; the auditor's sample lines waited 3 to 7 months)
UNPAID_WAIT_DAYS = 60
NOTHING_PAID = "Nothing paid"           # an E2/N1 line's reason on the item (no reason was posted)
TAKEN_BACK = "Payment taken back"       # an N1 line the payer paid and took back, nothing paid since
TAKEN_OFF = "Whole charge taken off"    # the payer took the whole charge as the contract's reduction (PRICE_REASON) and allowed nothing
PRICE_REASON = "45"


def ema_paid_share(conn: sqlite3.Connection) -> dict[tuple, list]:
    """{(payer group, code): [services paid, services answered]} since 2025 by EMA's own postings (rule 4.2's measure where
    the remittances hold too few answers): per service (the patient, date and code, on any of EMA's claims for it: a claim
    denied and sent again is one service), by its final outcome: answered when any of its lines was (a bare $0 row under a
    check answers nothing: line_answered_sql), paid when insurance money stands on any of them (rule 4.2 counts services,
    never answers, so a service denied three times and then paid is one paid service)."""
    return {(g, c): [paid or 0, n or 0] for g, c, n, paid in conn.execute(f"""SELECT g, c, COUNT(*), SUM(paid > 0) FROM (
                SELECT payer_group AS g, cpt AS c, MAX(COALESCE(ins_paid, 0)) AS paid,
                       MAX({line_answered_sql('ema_lines')} OR denial_first_posted IS NOT NULL) AS answered
                FROM ema_lines WHERE svc >= ? GROUP BY payer_group, cpt, svc, COALESCE(name_key, -link))
            WHERE answered GROUP BY g, c""", (POLICY_SINCE,))}


def _posted_as_one_sum(conn: sqlite3.Connection, link: int) -> bool:
    """Whether a person posted the payment of an EMA claim as one sum: a line of it paid its whole charge, with no remittance and no reduction. No
    payer pays a whole charge (but the VA, whose prices are the practice's charges on some codes), so what was paid for the claim's other lines is
    inside that sum, and a $0 on them says nothing of what the payer decided."""
    return conn.execute("""SELECT 1 FROM ema_lines WHERE link = ? AND COALESCE(charges, 0) > 500 AND COALESCE(ins_paid, 0) >= charges
                           AND COALESCE(ins_paid_no835, 0) >= charges AND COALESCE(contractual, 0) <= 0 AND COALESCE(noncontractual, 0) <= 0
                           LIMIT 1""", (link,)).fetchone() is not None


def _left_unpaid(conn: sqlite3.Connection, today: str, have: set[tuple]) -> list[dict]:
    """Professional lines nobody paid, with no denial reason and nothing paid or adjusted on the patient's side, after the visit's first
    payer answered:
      E2  (guard-ML) open with insurance, the payer paid the claim's other lines of that day (after this line was charged) and nothing
          at all is posted on this one (the payer's answer of the line, a denial most often, was never posted);
      N1  the payer's own answer of this line (its write-down, under its check) left the rest open and paid nothing; or
          the payer paid the line and took the payment back, and nothing was paid since;
      whole (1 Jan 2027) the payer's own answer took the whole charge as the contract's reduction (CO-45) and allowed nothing: a refusal,
          as on a remittance (detect._settle_co45_candidates), whatever EMA's status of the line, which holds nothing open;
      zero  (1 Jan 2027) a Medicaid plan's own $0 under its check with no reason, all of it open, on a line EMA shows closed: at another
          insurer that is the patient's deductible, and a Medicaid member has none. (A $0 on a line EMA does not show closed answers
          nothing: the never-answered rule lists it, with that posting beside it.)
    Neither of the last two beside a payment posted as one sum (_posted_as_one_sum).
    A line still Payment Pending is listed UNPAID_WAIT_DAYS after that answer (EMA posts the rest of an answer within
    weeks, and a payer may hold one line for its records); one EMA shows Denied or closed is listed at once, as the A/R's Denied row
    with an amount is. Money the payer has not paid that no one worked, wrote off or moved to the patient: with no
    remittance on file only EMA shows it, so EMA_DENIED lists it (the caller checks that no 835 covers it). Returns the
    lines as ema_denials reads them, each with 'unpaid_after': (the date of the payer's answer, 'other_lines',
    'write_down', 'taken_back', 'whole' or 'zero') and 'unpaid_most': the most it can be worth. have: the (link, date, code) keys
    already read (a reason or the A/R's Denied row)."""
    cols = _LINE_COLS + ("nonroutine", "name_key", "map_method", "secondary_payer", "primary_payer", "payer_kind")
    cut = _add(today, -UNPAID_WAIT_DAYS) or ""
    whole_off = "COALESCE(l.contractual, 0) >= l.charges AND COALESCE(l.allowed, 0) = 0"
    rows = conn.execute(f"""SELECT {', '.join('l.' + c for c in cols)}, COALESCE(l.ins_answer_rows, 0), COALESCE(l.zero_pay_rows, 0), {whole_off}
                            FROM ema_lines l
                            WHERE COALESCE(l.ins_paid, 0) = 0 AND COALESCE(l.nonroutine, 0) < ? AND COALESCE(l.noncontractual, 0) = 0
                              AND (COALESCE(l.balance, 0) >= ? AND (COALESCE(l.status_class, '') IN ('pending', 'denied')
                                                                    OR l.payer_kind = 'medicaid' AND COALESCE(l.zero_pay_rows, 0) > 0)
                                   OR {whole_off})
                              AND COALESCE(l.status_class, '') NOT IN ('void', 'rejected', 'not_sent', 'gave_up')
                              AND COALESCE(l.pat_paid_joined, 0) = 0 AND COALESCE(l.pat_adj_joined, 0) = 0
                              AND COALESCE(l.facility, 0) = 0 AND (COALESCE(l.flags, 0) & 17) = 0 AND COALESCE(l.charges, 0) > 100
                              AND l.cpt NOT IN ('G2211', '99024')""", (DENIAL_MIN, DENIAL_MIN)).fetchall()
    out: list[dict] = []
    groups: dict = {}

    def group(name: Any) -> tuple[str | None, str | None]:
        if name not in groups:
            groups[name] = er.payer_group_of(conn, name) if name else (None, None)
        return groups[name]
    for r in rows:
        ln = dict(zip(cols, r[:len(cols)]))
        answers, zeros, whole = r[len(cols):]
        key = (ln["link"], ln["svc"], ln["cpt"])
        first, kind = group(ln["primary_payer"])
        first, kind = (first, kind) if first else (ln["payer_group"], ln["payer_kind"])
        if key in have or not first:
            continue

        def its(name: Any) -> bool:
            return bool(name) and name == ln["primary_payer"] or first_insurers_posting(group(name)[0], name, first, group(ln["secondary_payer"])[0], ln["secondary_payer"])
        # a line EMA shows Denied waits for nothing more; one still pending waits UNPAID_WAIT_DAYS after the answer
        open_ = ln["status_class"] in ("pending", "denied") and (ln["balance"] or 0) >= DENIAL_MIN
        if not open_ and kind != "va" and _posted_as_one_sum(conn, ln["link"]):
            continue                # (a person closed the line with the payment of the whole claim)
        until = cut if ln["status_class"] == "pending" and not whole else today
        ln["unpaid_most"] = ln["charges"] if whole else ln["balance"] or 0
        posted = conn.execute("SELECT posted, payer, COALESCE(ins_paid, 0) FROM ema_line_payments WHERE link = ? AND svc = ? AND cpt = ?", key).fetchall()
        paid = [(p, payer, c) for p, payer, c in posted if c]
        if paid and (open_ or whole):
            # N1: paid and taken back (the line's net insurance payment is 0), by the first payer, nothing paid since
            on = max((p for p, _payer, _c in paid if p), default=None)
            if not on or on > until or not all(its(payer) for _p, payer, _c in paid):
                continue
            ln["unpaid_after"] = (on, "taken_back")
            if whole:
                ln["unpaid_worth"] = sum(c for _p, _payer, c in paid if c > 0)
        elif paid:
            continue
        elif (ln["contractual"] or 0) > 0:
            # N1: every reason on the line is the first payer's own (a write-down another payer posted is not this answer)
            said = conn.execute("""SELECT payer, code, COALESCE(contractual, 0) FROM ema_line_reasons WHERE link = ? AND svc = ? AND cpt = ?""", key).fetchall()
            if not answers or not ln["last_posted"] or ln["last_posted"] > until or not said or not (open_ or whole) or not all(its(p) for p, _c, _x in said):
                continue
            if whole and sum(x for _p, c, x in said if str(c or "").strip().upper() == PRICE_REASON) < (ln["charges"] or 0):
                continue            # taken off for a reason of its own (a capitation agreement): no price of nothing
            ln["unpaid_after"] = (ln["last_posted"], "whole" if whole else "write_down")
        else:
            # E2: the first payer's own payment of another line of the claim that day, after this line was charged
            # (a line whose payment the payer took back since holds no answer: its net insurance payment must stand)
            paid_on = [p for p, payer in conn.execute(
                """SELECT y.posted, y.payer FROM ema_line_payments y JOIN ema_lines o ON o.link = y.link AND o.svc = y.svc AND o.cpt = y.cpt
                   WHERE y.link = ? AND y.svc = ? AND y.cpt <> ? AND COALESCE(y.ins_paid, 0) > 0 AND COALESCE(o.ins_paid, 0) > 0""", key)
                if p and its(payer)] if open_ else []
            on = max(paid_on, default=None)
            if on and (on > until or on < (ln["first_charge_posted"] or "")):
                on = None
            # a Medicaid plan's own $0 on a line EMA shows closed
            zero = max((p for p, payer, _c in posted if p and its(payer)), default=None) if zeros and kind == "medicaid" and not open_ else None
            if not on and not zero:
                continue
            ln["unpaid_after"] = (on, "other_lines") if on else (zero, "zero")
        out.append(ln)
    return out


def _reason_text(top: tuple, ln: dict) -> str:
    """The reason a line of an EMA_DENIED item shows: the payer's group and code, the A/R's Denied status when no reason was
    posted, or for a line left unpaid after the payer answered (_left_unpaid) NOTHING_PAID, TAKEN_BACK or TAKEN_OFF."""
    if top[0]:
        return f"{top[0]}-{top[1]}"
    if ln.get("unpaid_after") and not ln.get("ar_denied"):
        return {"taken_back": TAKEN_BACK, "whole": TAKEN_OFF}.get(ln["unpaid_after"][1], NOTHING_PAID)
    return "A/R Denied"


def _priced_apart(it: dict) -> None:
    """Of one payer's lines of a claim that EMA alone shows refused: the lines it priced and left unpaid leave an item that holds a line it
    refused (`beside`: [code, the price it left], for the item's page). An item of priced lines alone stays as it is."""
    priced = {(c, d) for c, d, _left in it["priced"]}
    keep = [i for i, x in enumerate(it["lines"]) if (x[0], x[1]) not in priced]
    if not priced or not keep:
        return
    out = [x for i, x in enumerate(it["lines"]) if i not in keep]
    it["beside"] = sorted([c, left] for c, _d, left in it["priced"])
    it["charge"] -= sum(x[2] or 0 for x in out)
    it["ask"] -= sum(x[6] for x in out)
    it["expected"] -= sum(x[7] for x in out)
    it["lines"], it["copies"] = [it["lines"][i] for i in keep], [it["copies"][i] for i in keep]
    it["bases"] = {it["bases_by"][(x[0], x[1])] for x in it["lines"]}
    it["priced"] = []


def _class_category(cls: str, code: str | None) -> str:
    if cls == "bundling":
        return "bundling"
    if cls == "level" and code in EM_CODES:
        return "downcoding"
    return "denial"


def _actionable(cls: str) -> str:
    if cls in ("coding", "information"):
        return "correct_and_resubmit"
    if cls in ("auth", "medical_necessity", "frequency", "level", "bundling", "timely"):
        return "appeal"
    return "review"


_CLASS_WORDS = {"auth": "no authorization", "medical_necessity": "medical necessity", "frequency": "frequency or units",
                "noncovered": "not covered", "information": "information missing", "coding": "a coding error",
                "bundling": "bundled", "level": "the level of service", "cob": "another payer is primary",
                "provider": "the clinician's enrollment", "duplicate": "a duplicate", "timely": "filed too late", "other": "another reason"}


LATER_PROCEDURE_SHARE = 0.5      # a payer's share for a second procedure where detection has not learned its own


def _reducible(cpt: Any) -> bool:
    """A procedure the multiple-procedure rule ranks and reduces (detect.is_surgical: the same lists)."""
    return bool(cpt) and cpt in MPPR_CODES and cpt not in ADD_ON_CODES


def _paid_day_procedures(conn: sqlite3.Connection, lines: list[dict]) -> dict[tuple, list[tuple]]:
    """The reducible procedures a payer paid on the patients' professional EMA claims of these lines' days: {(name key, date)
    or (-claim number, date) where EMA keys no patient: [(claim number, code, units, insurance paid, allowed, charge, payer
    group)]}. The ASC's facility claims are the surgery center's own and never rank a clinician's day; voided lines none."""
    out: dict[tuple, list[tuple]] = defaultdict(list)
    if not lines:
        return out
    named = sorted({(ln["name_key"], ln["svc"]) for ln in lines if ln.get("name_key") is not None})
    links = sorted({(ln["link"], ln["svc"]) for ln in lines if ln.get("name_key") is None})
    cols = "l.link, l.svc, l.cpt, l.units, l.ins_paid, l.allowed, l.charges, l.payer_group, l.name_key"
    keep = ("COALESCE(l.facility, 0) = 0 AND COALESCE(l.ins_paid, 0) > 0 AND COALESCE(l.status_class, '') <> 'void' "
            "AND (COALESCE(l.flags, 0) & 17) = 0")
    for part in _chunks(named):
        _temp(conn, "ec_pd", ["name_key INTEGER", "svc TEXT"], part, ["name_key, svc"])
        for lk, svc, cpt, units, paid, allowed, charges, grp, nk in conn.execute(
                f"SELECT {cols} FROM temp.ec_pd x JOIN ema_lines l ON l.name_key = x.name_key AND l.svc = x.svc WHERE {keep}"):
            if _reducible(cpt):
                out[(nk, svc)].append((lk, cpt, units, paid, allowed, charges, grp))
        _drop(conn, "ec_pd")
    for part in _chunks(links):
        _temp(conn, "ec_pl", ["link INTEGER", "svc TEXT"], part, ["link, svc"])
        for lk, svc, cpt, units, paid, allowed, charges, grp, _nk in conn.execute(
                f"SELECT {cols} FROM temp.ec_pl x JOIN ema_lines l ON l.link = x.link AND l.svc = x.svc WHERE {keep}"):
            if _reducible(cpt):
                out[(-lk, svc)].append((lk, cpt, units, paid, allowed, charges, grp))
        _drop(conn, "ec_pl")
    return out


def _worth_more_paid(ln: dict, day: Iterable[tuple], per_unit: float, grp: str | None, rate: Callable | None) -> str | None:
    """The code of a procedure the payer paid that day on the patient's claims that is worth more than this line (per unit
    at the payer's usual rate, else what it was allowed, else its charge), the line itself left out; None where none is.
    A tie never makes this line the later one."""
    best = None
    for lk, cpt, units, _paid, allowed, charges, pgrp in day:
        if (lk, cpt) == (ln["link"], ln["cpt"]) or not _same_payer(pgrp, grp):
            continue
        u = max(1, int(abs(units or 1)))
        w = _priced(rate, grp, [(cpt, ln["svc"], 1)]) or ((allowed or 0) / u) or ((charges or 0) / u)
        if w > per_unit and (best is None or w > best[0]):
            best = (w, cpt)
    return best[1] if best else None


def _refused_on(rows: Iterable[tuple], charge: int, pays: Iterable[tuple]) -> str | None:
    """The day a line was refused: of the days its standing reasons were posted, the one whose reasons took the most (the
    earlier on a tie), so that $2.40 cut first never dates the $647.60 refused two months later. EMA keeps one row of a reason,
    with its dollars in all and its first and last days: where the line had been paid too much by the last day for most of them
    to have been taken before it (paid $597.60 of $650.00, then taken back and refused whole), the last day is the refusal's.
    rows: (group, code, class, payer, contractual, noncontractual, first, last); pays: the line's payments (check, day, payer,
    group, cents, ...)."""
    took: dict[str, int] = defaultdict(int)
    for _g, _code, _cls, _payer, contr, nonc, first, last in rows:
        first, last, cents = first or last, last or first, contr + nonc
        if not first or cents <= 0:
            continue
        if last > first:
            held = sum(p[4] or 0 for p in pays if (p[1] or "") < last)
            early = min(cents, max(0, charge - max(0, held)))           # the most the first day can have refused
            first = last if cents - early > early else first
        took[first] += cents
    return min(took, key=lambda d: (-took[d], d)) if took else None


def denial_day(lines: Iterable, asks: Iterable) -> str | None:
    """The day an EMA_DENIED item is dated by: that of its refusal that asks for the most, the earlier on a tie. Dated by the
    first refusal of any line, a $2.40 drug refused in March took a $650.00 surgery refused in May off the list as past its
    deadline (the review of 22 Dec 2026). lines: evidence 'lines' (a line's fifth entry is the day it was refused); asks: what
    the item asks for on each ('line_expected')."""
    days = [(-int(ask or 0), str(ln[4])[:10]) for ln, ask in zip(lines, asks) if len(ln) > 4 and ln[4]]
    return min(days)[1] if days else None


def answered_about(posted: str | None, lag: int, visit: str | None) -> str | None:
    """About the day of an answer only EMA's posting shows: that posting less the payer's usual delay, and never before the visit it answers.
    (1 Jan 2027: a plan whose postings have come as late as 83 days had one posted 29 days after the visit. Its answer was dated 54 days before
    the visit itself, and its item was to close those 54 days too early.)"""
    day, seen = _add(posted, -lag) if posted else None, str(visit or "")[:10]
    return seen if day and day < seen <= str(posted)[:10] else day


def denial_window(claim: dict, carc: str | None, lag: int, lines: Iterable, asks: Iterable) -> tuple[str | None, str]:
    """(deadline, basis) of an EMA_DENIED item, from its day (claim 'payment_date': denial_day), EMA's usual posting delay
    `lag`, and the window its reasons and its payer's name pick (Anthem's clinical appeal for a clinical line among others, a
    state's managed care plan EMA names '<plan> Medicaid of Ky': fx-windows, review r2-1, r2-2). A smaller refusal posted before
    that day is named with the end of its own window, which comes first. A payer that takes no appeal of an ordinary denial
    (Kentucky Medicaid, 907 KAR 1:671): a corrected or new claim within its filing limit from the date of service is the way,
    so the item is dated by it."""
    grp, kind, payer, day = claim.get("payer_group"), claim.get("payer_kind"), claim.get("payer_name"), claim.get("payment_date")
    rule = appeal_rule(grp, kind, carc=carc, payer_name=payer, carcs=claim.get("carcs"))

    visit = str(claim.get("service_date") or "")[:10]

    def closes(on: str | None) -> tuple[str | None, dict]:
        start = answered_about(on, lag, visit)
        used = rule_at(start, rule) or rule         # the rule the date is counted by: the one before an effective date if earlier
        return (_add(start, used["days"]) if start else None), used
    deadline, used = closes(day)
    unconfirmed = "" if used["verified"] else " (not confirmed against the payer's current manual)"
    basis = f"{used['label']}{unconfirmed}. " + (
        f"Counted from the visit ({visit}), for no answer came before it: EMA posted this one on {day}, and posts this payer's up to {lag} days late"
        if day and answered_about(day, lag, visit) == visit != _add(day, -lag) else
        f"Counted from EMA's posting ({day}) less its usual delay of {lag} days; the EOB's date can be earlier")
    fix = corrected_rule(grp, kind, carc=carc, payer_name=payer) if rule.get("no_appeal") else None
    if fix and claim.get("service_date"):
        return window_end(claim["service_date"], fix), \
            fix["label"] + ". It takes no appeal of an ordinary claim denial (907 KAR 1:671 Sections 8 and 9)"
    before = [(str(ln[4])[:10], ln[0], int(ask or 0)) for ln, ask in zip(lines, asks) if day and len(ln) > 4 and ln[4] and str(ln[4])[:10] < day]
    if before:
        first = min(d for d, _c, _a in before)
        codes = sorted({str(c) for _d, c, _a in before})
        basis += (f". {', '.join(codes[:5])}{'…' if len(codes) > 5 else ''} ({_usd(sum(a for _d, _c, a in before))} of it) was refused "
                  f"first, on {first}: its own window ends {closes(first)[0]}")
    return deadline, basis


def _once_a_pass():
    """True the first time each name is asked for, then False: a callback of detection's that raises inside ema_denials is
    logged once a pass, not once for each of thousands of lines (CLAUDE.md: never caught without logging)."""
    seen: set[str] = set()

    def once(name: str) -> bool:
        if name in seen:
            return False
        seen.add(name)
        return True
    return once


LEVEL_REASONS = frozenset({"150", "186"})       # the payer paid the service at a lower level than the one billed


def _allowed_on_claim(conn: sqlite3.Connection, ln: Mapping, grp: str) -> tuple[float, int] | None:
    """(the share of its charge the payer allowed, on how many lines) of the EMA claim's other lines it paid: the middle one's, the higher of
    two (a later procedure of the day is at its half). Drugs are left out, and a line another payer paid on. None where none is on file."""
    from .codes import DRUG_RE
    shares = []
    for svc, cpt, charge, allowed, paid, g1, g2, p1 in conn.execute(
            f"""SELECT l.svc, l.cpt, MAX(l.charges), {FIRST_ALLOWED_SQL}, SUM(COALESCE(y.ins_paid, 0)), MIN(y.payer_group), MAX(y.payer_group),
                       MAX(y.payer)
                FROM ema_lines l JOIN ema_line_payments y ON y.link = l.link AND y.svc = l.svc AND y.cpt = l.cpt
                WHERE l.link = ? GROUP BY l.svc, l.cpt ORDER BY l.svc, l.cpt""", (ln["link"],)):
        if (svc, cpt) != (ln["svc"], ln["cpt"]) and (paid or 0) > 0 and 0 < (allowed or 0) <= (charge or 0) and g1 == g2 \
                and _same_payer_named(g1, p1, grp) and not DRUG_RE.match(cpt or ""):
            shares.append(allowed / charge)
    return (sorted(shares)[len(shares) // 2], len(shares)) if shares else None


def ema_denials(conn: sqlite3.Connection, *, today: str | None = None, rate: Callable | None = None,
                ratio: Callable | None = None, has_835_finding: Callable | None = None,
                paid_share: Callable | None = None, share: Callable | None = None,
                rate_as: Callable | None = None) -> list[dict]:
    """C5: denials only EMA saw. Per EMA line (claim, date, code), all of:
      1. a denial: the payer's non-routine adjustments (group not PR) net to at least $1 (from $5 until the owner's decision
         of 22 Dec 2026: no amount is too small to ask for), or an A/R Denied row carries a denial amount and no reason was
         posted;
      2. no 835 coverage: no 835 line for (bill, date, code or original code), no 835 claim-level denial and no 835 item
         for that bill and date. A claim the map could not tie to a bill counts as having none only when none of its
         checks is an 835 trace and no 835 line exists for its patient, date and code (E17; the ASC's facility claims,
         whose twin carries that key, are judged by their own checks);
      3. not paid since: insurance payments after its denial, with the denying payer's own payments posted that same day (a
         line paid on the posting that carried the adjustment was paid, not denied), are under half of what it is expected
         to bring, and the payments posted after that day alone under half of the payer's part of it (the patient's share
         left out) and under what was asked for. A payment posted with the refusal is the part the payer paid, and so is one
         posted by the last day the payer posted the part it still refuses: the item keeps it (evidence line_paid_with and
         line_last_refused), and C6 never reads it as money since;
      4. not paid on another claim: insurance payments for the same patient, date and code on another of EMA's claims (a
         resubmission; never the ASC's facility claim) are under half of it too. (A visit refused as a duplicate of one the same payer
         paid there, however little its part was, keeps its item with that payment as its proof, evidence 'copy_of', and is done:
         settled.copy_on_another_claim.)
    Left out: G2211, 99024 and charges of $1 or less, products, patient-side rows, voided lines, denials that net to 0.
    One EMA_DENIED item per (claim number, reason class) and payer: where two payers refused lines of one claim, the one
    asked for the most has the claim's item and the other one of its own. Expected: the usual rate x units, else EMA's allowed amount,
    else the charge x the share the payer allowed on the claim's other lines (_allowed_on_claim), else the charge x the
    group's paid/charge ratio, else 45% of the charge, capped at the charge; when another payer
    paid the line before the denial, the balance left at the denial (E17). That is the line's worth (expected_cents); the
    item asks for no more of it than the denial took (shortfall_cents: its reasons, and what EMA still holds open where it
    waits for the payer with nothing paid; once the payer answered, the open part is the patient's). A reducible procedure that the payer paid
    beside a procedure worth more on the patient's claims of that day (_paid_day_procedures: the same EMA claim, or the
    patient's other professional claims that day) was a later procedure: it is expected at the payer's share for a
    second procedure (`share(group)`, detection's learned share; 50% without it), and one paid that much since is no
    item (counted under 'paid_at_day_share', with the claim numbers and reason classes for the self-check's route). The
    item's day is the day of the refusal that asks for the most (denial_day); its deadline that day less the group's p95
    posting lag, plus the appeal window, a smaller refusal posted before it named with its own window (denial_window). The
    ASC's facility claims are titled "ASC facility claim".
    Left out and counted (meta ema:c5_left_out): a second payer's denial when Medicaid is that payer or the first payer
    has not paid; and a code the denying payer pays on 5% or less of at least 20 answered 2025-2026 lines (its 835s via
    `paid_share(group, code) -> (paid, answered)`, else EMA's lines): its policy, folded into one pattern per payer and
    code for the owner's table (pattern 'group|code||payer_policy'), listed line by line only once the owner chooses
    'pursue'.
    As the claim's 837 bills it (#694, the insurer map): the claim's latest 837 to the denying payer (_sends_837, _send_for)
    prices its line by its rendering clinician (the line's own, else the claim's) and its place of service
    (`rate_as(group, code, year, npi, place of service, office state) -> (rate, words)`, the detector's: a PA's or an NP's
    rate, a facility's), and none where it bills a physician at an office or the claim has no 837 (the usual rate, as
    before). A claim whose 837 went to a VA network payer id is the VA's, its rate, window and payer policy the VA's,
    whatever name EMA posted its denial under (the network's administrator); EMA's postings of it are read under that
    name, as before. A denial posted under an insurer nobody billed is its claim's own payer's (_claims_own_payer)."""
    _prepare(conn)
    fr = freshness(conn, today)
    t = fr["today"]
    lags = _lags(conn)
    more = ("nonroutine", "name_key", "map_method", "secondary_payer", "primary_payer")
    rows = conn.execute(f"""SELECT {', '.join(_LINE_COLS + more)} FROM ema_lines
                            WHERE COALESCE(nonroutine, 0) >= ? AND (COALESCE(flags, 0) & 17) = 0
                              AND COALESCE(status_class, '') <> 'void' AND COALESCE(charges, 0) > 100
                              AND cpt NOT IN ('G2211', '99024')""", (DENIAL_MIN,)).fetchall()
    lines = [dict(zip(_LINE_COLS + more, r)) for r in rows]
    # A/R Denied rows with a denial amount and no reason posted
    ar_only = conn.execute("""SELECT a.link, a.svc, a.cpt, a.denial_cents, a.aging_date, a.payer_group, a.payer_kind, a.primary_payer,
                                     a.claim_id, a.as_of, a.facility
                              FROM ema_ar a WHERE lower(a.party) LIKE 'insur%' AND a.status_class = 'denied' AND COALESCE(a.denial_cents, 0) > 0
                                AND a.link IS NOT NULL AND COALESCE(a.product, 0) = 0 AND a.cpt NOT IN ('G2211', '99024')""").fetchall()
    have = {(ln["link"], ln["svc"], ln["cpt"]) for ln in lines}
    extra_keys = [(r[0], r[1], r[2]) for r in ar_only if (r[0], r[1], r[2]) not in have]
    ar_info = {(r[0], r[1], r[2]): r for r in ar_only}
    if extra_keys:
        _temp(conn, "ec_ax", ["link INTEGER", "svc TEXT", "cpt TEXT"], extra_keys, ["link, svc, cpt"])
        for r in conn.execute(f"""SELECT {', '.join('l.' + c for c in _LINE_COLS + more)}
                                  FROM temp.ec_ax x JOIN ema_lines l ON l.link = x.link AND l.svc = x.svc AND l.cpt = x.cpt"""):
            ln = dict(zip(_LINE_COLS + more, r))
            # no payer's reason of its own was posted (a routine contractual reduction, CO-45, may stand beside the A/R's
            # denial: 27 such Denied rows on real data were never listed)
            no_reason = (ln["nonroutine"] or 0) < DENIAL_MIN
            if no_reason and (ln["flags"] or 0) & 17 == 0 and ln["status_class"] != "void" and (ln["charges"] or 0) > 100:
                ln["ar_denied"] = ar_info[(ln["link"], ln["svc"], ln["cpt"])]
                lines.append(ln)
        _drop(conn, "ec_ax")
    # E2/N1: lines the payer left unpaid after it answered the visit, no reason posted (_left_unpaid)
    lines += _left_unpaid(conn, t, {(ln["link"], ln["svc"], ln["cpt"]) for ln in lines})
    if not lines:
        _set_meta(conn, C5_LEFT_OUT_KEY, {"at": t})
        return []
    keys = sorted({(ln["link"], ln["svc"], ln["cpt"]) for ln in lines})
    reasons: dict[tuple, list] = defaultdict(list)
    pays: dict[tuple, list] = defaultdict(list)
    allowed_by: dict[tuple, int] = {}       # what the payer allowed on the line, once (EMA repeats it on every row it posts)
    link_835: dict[int, set[tuple]] = {}    # EMA's claims with a check whose remittance is on file: whose checks those are
    for part in _chunks(keys):
        _temp(conn, "ec_dl", ["link INTEGER", "svc TEXT", "cpt TEXT"], part, ["link, svc, cpt"])
        for lk, svc, cpt, grp, code, cls, payer, contr, nonc, first, last in conn.execute(
                """SELECT z.link, z.svc, z.cpt, z.grp, z.code, z.reason_class, z.payer, z.contractual, z.noncontractual, z.first_posted,
                          z.last_posted FROM temp.ec_dl x JOIN ema_line_reasons z ON z.link = x.link AND z.svc = x.svc AND z.cpt = x.cpt"""):
            reasons[(lk, svc, cpt)].append((grp or "", code or "", cls, payer, contr or 0, nonc or 0, first, last))
        for lk, svc, cpt, chk, posted, payer, grp, cents, in835, match, cause in conn.execute(
                """SELECT y.link, y.svc, y.cpt, y.check_no, y.posted, y.payer, y.payer_group, y.ins_paid, y.in_835, c.match, c.cause
                   FROM temp.ec_dl x JOIN ema_line_payments y ON y.link = x.link AND y.svc = x.svc AND y.cpt = x.cpt
                   LEFT JOIN ema_checks c ON c.check_no = y.check_no AND c.payer = y.payer"""):
            pays[(lk, svc, cpt)].append((chk, posted, payer, grp, cents or 0, in835, match, cause))
        allowed_by.update({(lk, svc, cpt): int(cents or 0) for lk, svc, cpt, cents in conn.execute(
            f"""SELECT x.link, x.svc, x.cpt, {FIRST_ALLOWED_SQL} FROM temp.ec_dl x
                JOIN ema_lines l ON l.link = x.link AND l.svc = x.svc AND l.cpt = x.cpt
                JOIN ema_line_payments y ON y.link = x.link AND y.svc = x.svc AND y.cpt = x.cpt GROUP BY x.link, x.svc, x.cpt""")})
        _temp(conn, "ec_dk", ["link INTEGER PRIMARY KEY"], [(x,) for x in sorted({k[0] for k in part})])
        for lk, payer, grp in conn.execute("""SELECT DISTINCT y.link, y.payer, y.payer_group FROM ema_line_payments y WHERE y.link IN (SELECT link FROM temp.ec_dk)
                                     AND (y.in_835 = 1 OR y.check_no IN (SELECT check_no FROM ema_checks WHERE match IN ('exact', 'loose')
                                          OR cause = 'misnumbered'))"""):
            link_835.setdefault(lk, set()).add((payer, grp))
    _drop(conn, "ec_dl", "ec_dk")
    mapped = [ln for ln in lines if ln["bill"] and ln["map_method"] != "conflict"]
    by_bill = _lines_835_by_bill(conn, {ln["bill"] for ln in mapped})
    nk_keys = {(ln["name_key"], ln["svc"], ln["cpt"]) for ln in lines if not (ln["facility"] or 0) and ln["name_key"] is not None}
    seen_nk = _name_day_codes_835(conn, nk_keys, with_parts=True)
    # the part of the service each EMA line bills (EMA's lines carry no modifiers): an 835 line for the patient, date and
    # code answers it only for its own part (part_fits: the TC paid never covers a denial of the reading, 26)
    own_parts = line_parts(conn, {(ln["link"], ln["svc"], ln["cpt"]) for ln in lines if ln["name_key"] is not None})
    paid_elsewhere = _paid_on_other_links(conn, nk_keys)
    from .detect import DUP_CARCS
    visit_copies = _visits_paid_on_another_claim(conn, [ln for ln in lines if ln["cpt"] in EM_CODES and any(
        r[1] in DUP_CARCS for r in reasons.get((ln["link"], ln["svc"], ln["cpt"]), ()))])
    day_paid = _paid_day_procedures(conn, [ln for ln in lines if _reducible(ln["cpt"])])

    def covered_835(ln: dict, key: tuple) -> bool:
        """2. an 835 line for the EMA line: by its patient, date and code (a professional line's part of the service: a
        corrected claim under a new bill), or by its bill, date and code (or original code)."""
        if not (ln["facility"] or 0) and ln["name_key"] is not None and part_fits(
                own_part(own_parts.get(key)), seen_nk.get((ln["name_key"], ln["svc"], ln["cpt"])) or ()):
            return True
        return bool(ln["bill"] and ln["map_method"] != "conflict" and any(
            x[0] == ln["svc"] and ln["cpt"] in (x[1], x[2]) for x in by_bill.get(ln["bill"], [])))
    # E1: of the lines of a visit with a second payer that an 835 line covers, those whose every 835 line is only that later
    # payer's answer: the first payer's own denial there is EMA's to show (decided once the denying payer is known, below)
    later_only = _later_payer_answers(conn, [ln for ln in lines if ln.get("secondary_payer")
                                             and covered_835(ln, (ln["link"], ln["svc"], ln["cpt"]))])
    claim_ids = _claim_id_of_links(conn, {ln["link"] for ln in lines})
    # what each claim's 837 says of its lines (#694): the payer and payer id it went to, the clinician, the place of service
    sends = _sends_837(conn, set(claim_ids.values()) | {ln["claim_id"] for ln in lines if ln.get("claim_id")})
    by_file: dict[int, list[dict]] = {}
    seconds: dict[str, str | None] = {}

    def sends_of(ln: dict) -> list[dict] | None:
        """The sends of the line's claim: by the number EMA gives, else every one of the claim the claim file holds for the visit
        (claim_numbers.by_link). Most refusals no remittance shows have no number in EMA, so they were priced as a physician's at an office
        whoever saw the patient."""
        cid, lk = claim_ids.get(ln["link"]) or ln.get("claim_id"), ln["link"]
        if cid:
            return sends.get(cid)
        if lk not in by_file:
            bill = claim_numbers.bill_of(claim_numbers.by_link(conn, [lk]).get(lk))
            by_file[lk] = [s for one in _sends_837(conn, claim_numbers.of_bill(conn, bill)).values() for s in one] if bill else []
        return by_file[lk]
    items: dict[tuple, list[dict]] = {}         # (claim, kind of reason) -> one entry per payer that refused lines of it
    sec_groups: dict[str, tuple] = {}
    from .detect import SHORT_MIN_SHARE
    left_out: dict[str, dict] = {}          # lines a rule leaves out, counted (meta ema:c5_left_out): never a silent drop
    decisions = _meta(conn, POLICY_KEY, {}) or {}
    ema_share: dict[tuple, list] = {}

    once = _once_a_pass()

    def measure(grp: str, cpt: str) -> tuple | None:
        """(paid, answered): the services of this payer and code since 2025 it answered and paid (rule 4.2's measure),
        when at least 20 are on file, else None."""
        got = None
        if paid_share is not None:
            try:
                got = paid_share(grp, cpt)
            except Exception as exc:       # noqa: BLE001  (a rule that cannot tell decides nothing; logged once a pass)
                if once("paid_share"):
                    runlog.caught(exc, "ema_checks:paid_share", level="warning")
                got = None
        if not got:
            if not ema_share:
                ema_share.update(ema_paid_share(conn))
                ema_share[("", "")] = [0, 0]
            got = ema_share.get((grp, cpt))
        return tuple(got) if got and got[1] >= POLICY_MIN_ANSWERED else None

    def never_paid(m: tuple | None) -> tuple | None:
        """The measure when this payer pays the code on 5% or less of at least 20 answered 2025-2026 services."""
        return m if m and m[0] <= POLICY_MAX_PAID_SHARE * m[1] else None
    for ln in lines:
        key = (ln["link"], ln["svc"], ln["cpt"])
        rs = [r for r in reasons.get(key, []) if r[0] not in ("", "PR") and r[2] not in ROUTINE_CLASSES and r[1] not in C5_SKIP_CODES]
        by_reason: dict[tuple, int] = defaultdict(int)
        for r in rs:
            by_reason[(r[0], r[1], r[2], r[3])] += r[4] + r[5]
        net = sum(by_reason.values())
        ar_row = ln.get("ar_denied")
        unpaid = ln.get("unpaid_after") if net < DENIAL_MIN and not ar_row else None
        if net < DENIAL_MIN and not ar_row and not unpaid:
            continue
        # 2. no 835 coverage (covered_835); an 835 that is only a later payer's answer is decided below (E1)
        covered = covered_835(ln, key)
        if unpaid and (covered and key not in later_only or _first_payers_check(conn, ln, link_835.get(ln["link"]) or ())):
            continue                # E2/N1: the first payer's remittance of the visit on file decides (never the next one's alone)
        if covered and key not in later_only:
            continue
        # (only other insurers' answers are on file: below, once the one that refused is known)
        others, theirs_835 = later_only[key] if covered else (None, 0)
        if unpaid and theirs_835 > 0:
            continue                # a line nobody paid is this rule's (_left_unpaid), and the next insurer has paid this one: EMA has not posted it yet
        # whose refusal it is: the first insurer's own (its reason, or its silence on a service of an answer it gave), beside the second one's. What the
        # first one priced and left to the patient is the second one's to pay, and a Denied status of the A/R with no reason posted is the newest
        # answer's: where the second one refused the claim, its own item asks for both
        apart = None if (unpaid and unpaid[1] == "write_down") or (ar_row and net < DENIAL_MIN) else others
        if ln["bill"] and ln["map_method"] != "conflict":
            if any(x[3] == "4" and (x[0] == ln["svc"] or x[0] is None) and not (apart and _its_second_insurers(conn, ln, x[7], x[8]))
                   for x in by_bill.get(ln["bill"], [])):
                continue
            if has_835_finding is not None:
                try:
                    # (the item of the second insurer's answer is no item of the first one's)
                    if has_835_finding(ln["bill"], ln["svc"], ln["cpt"], *([apart] if apart else [])):
                        continue
                except Exception as exc:       # noqa: BLE001  (the line is read as having no 835 item; logged once a pass)
                    if once("has_835_finding"):
                        runlog.caught(exc, "ema_checks:has_835_finding", level="warning")
        elif ln["link"] in link_835 and not unpaid and others is None:
            others = {grp for _name, grp in link_835[ln["link"]] if grp}
        if unpaid:
            # E2/N1: the first payer answered the visit and paid nothing on this line; dated by that answer
            top = ("", "", "other", ln["primary_payer"], 0)
            first_denial = unpaid[0]
            dgrp, dkind = er.payer_group_of(conn, ln["primary_payer"]) if ln["primary_payer"] else (ln["payer_group"], None)
        elif ar_row and net < DENIAL_MIN:
            top = ("", "", "other", ar_row[7], 0)
            first_denial = ar_row[4] or ar_row[9]
            dgrp, dkind = ar_row[5], ar_row[6]
        else:
            (g, code, cls, payer), _c = max(by_reason.items(), key=lambda kv: (kv[1], str(kv[0])))
            top = (g, code, cls, payer, _c)
            # dated by the reasons that make the item (those still standing), never by an earlier reason a reversal undid,
            # one C5 leaves out, or another payer's: that date sets the window and what "paid since" means. Refused in part
            # on several days, by the day that took the most (_refused_on)
            first_denial = (_refused_on([r for r in rs if by_reason[(r[0], r[1], r[2], r[3])] > 0], ln["charges"] or 0, pays.get(key, []))
                            or min((r[6] for r in rs if r[6]), default=None) or ln["denial_first_posted"])
            dgrp, dkind = er.payer_group_of(conn, payer) if payer else (ln["payer_group"], None)
        cls = top[2]
        dgrp = dgrp or ln["payer_group"] or "Unknown"
        dkind = dkind or "other"
        if others is not None and not _first_payers_own_denial(conn, ln, dgrp, others):
            continue                # the 835 on file is the denying payer's own, or the denial is not the first payer's (E1)
        # 3. not paid since; and what the line is expected to bring
        # paid_after: posted with the refusal or after it; since: after it; after_last: after the last day this payer posted a
        # reason that still stands (never another payer's refusal of the share it was asked for)
        # others_since, others_last: what other payers paid of `since` and of `after_last` (a second payer's payment is first of
        # all the patient's share, below)
        paid_after, since, after_last, paid_before = 0, 0, 0, []
        others_since, others_last = 0, 0
        last_word = max([first_denial or "", *(
            r[7] or r[6] or "" for r in rs if by_reason[(r[0], r[1], r[2], r[3])] > 0
            and (r[3] == top[3] or _same_payer_named(er.payer_group_of(conn, r[3])[0] if r[3] else None, r[3], dgrp)))])
        for p in pays.get(key, []):
            if not p[4] or not first_denial:
                continue
            day = p[1] or ""
            # a payment of the denying payer's posted the day of its denial paid the line (C6 reads it the same way), except
            # beside an A/R denial with no reason posted: there it is the part the payer paid, the A/R's amount the rest
            ar_partial = bool(ar_row) and net < DENIAL_MIN
            if day > first_denial or (day == first_denial and _same_payer_named(p[3], p[2], dgrp) and not ar_partial):
                paid_after += p[4]
                since += p[4] if day > first_denial else 0
                after_last += p[4] if day > last_word else 0
                if not _same_payer_named(p[3], p[2], dgrp):
                    others_since += p[4] if day > first_denial else 0
                    others_last += p[4] if day > last_word else 0
            else:
                paid_before.append(p)
        charge = ln["charges"] or 0
        units = ln["units"] or 1
        expected, basis = None, None
        # #694: the claim's 837 to the denying payer. Sent to the VA's network (its payer id), the claim is the VA's: its rate,
        # window and payer policy below are the VA's (pgrp), though EMA posted it under the network's administrator, whose
        # name EMA's own postings above are read under (dgrp). Its clinician and place of service price the line (rate_as)
        sent = _send_for(sends_of(ln), dgrp, ln["cpt"], ln["svc"])
        its_second = dgrp != ln["payer_group"] and dgrp == _second_group(conn, ln.get("secondary_payer"), seconds)      # (the second payer's own refusal)
        pgrp, pkind, pname = *(er.VA_GROUP if sent is not None and sent["va"] and dgrp != er.VA_GROUP[0] and not its_second else (dgrp, dkind)), top[3]
        own = _claims_own_payer(conn, ln, dgrp)
        if own:
            pgrp, pkind, pname = own        # EMA's posting names an insurer nobody billed: the refusal is the claim's own payer's
        as_sent = None
        if sent is not None and rate_as is not None:
            try:
                as_sent = rate_as(pgrp, ln["cpt"], (ln["svc"] or "")[:4], sent["npi"], sent["pos"], sent["state"])
            except Exception as exc:       # noqa: BLE001  (priced at the usual rate; logged once a pass)
                if once("rate_as"):
                    runlog.caught(exc, "ema_checks:rate_as", level="warning")
                as_sent = None
        r_ = (int(as_sent[0]) * max(1, int(abs(units))) if as_sent and as_sent[0] else
              _priced(rate, pgrp, [(ln["cpt"], ln["svc"], units)]))
        full_expected = None            # what the line would bring as the day's first procedure, where it is a later one
        its_own = None
        if unpaid and ln.get("unpaid_worth"):
            expected, basis = ln["unpaid_worth"], "what the payer had paid before it took it back"
        elif r_:
            expected, basis = r_, (f"the payer's usual rate for {ln['cpt']} x {max(1, int(abs(units)))}"
                                   + (as_sent[1] if as_sent and as_sent[0] else ""))
        elif (allowed_by.get(key) or ln["allowed"] or 0) > 0 and not (unpaid and unpaid[1] == "zero"):     # (a $0 with no reason has the charge as its price)
            # as the payer's own posting has it, else as the line has it (an answer posted as its reasons alone, under no check)
            expected, basis = allowed_by.get(key) or ln["allowed"], "EMA's allowed amount"
        elif (its_own := _allowed_on_claim(conn, ln, dgrp)) and charge > 0:
            # what it allowed of the charges it paid on this very claim, before what it pays of them elsewhere (24 Dec 2026)
            expected, basis = int(round(charge * its_own[0])), (f"the charge x {its_own[0]:.0%}, what {pgrp} allowed of the charges it paid on "
                                                                f"this claim ({its_own[1]} line{'s' if its_own[1] != 1 else ''})")
        else:
            q = None
            if ratio is not None:
                try:
                    q = ratio(pgrp, ln["cpt"])
                except Exception as exc:       # noqa: BLE001  (sized at the fallback share; logged once a pass)
                    if once("ratio"):
                        runlog.caught(exc, "ema_checks:ratio", level="warning")
                    q = None
            if q:
                expected, basis = int(round(charge * q)), f"the charge x what {pgrp} paid of the charge for {ln['cpt']} over 12 months"
            else:
                expected, basis = int(round(charge * FALLBACK_SHARE)), "45% of the charge"
        if r_ or its_own:
            # a later procedure of the day (K12): the payer paid a procedure worth more on the patient's claims that day, so this
            # one was owed the payer's share for a second procedure, never its full rate (a Mohs paid its share beside a repair
            # paid in full read as a denial of its whole rate). Only a procedure the rule ranks and reduces (_reducible): a visit,
            # an add-on or a drug that day keeps its full rate (the checker's finding of 2026-12-02: a denied 99213 beside the
            # day's paid procedures was cut to half, and one paid in part left the list as paid at the day's share)
            above = (_worth_more_paid(ln, day_paid.get((ln["name_key"], ln["svc"]) if ln["name_key"] is not None else (-ln["link"], ln["svc"]), ()),
                                      expected / max(1, int(abs(units))), pgrp, rate)
                     if _reducible(ln["cpt"]) else None)
            if above:
                full_expected = expected
                expected = int(round(expected * (share(pgrp) if share is not None else LATER_PROCEDURE_SHARE)))
                basis += (f"; a later procedure that day ({above} was worth more and paid): the payer's share for a second "
                          "procedure")
        expected = min(expected, charge) if charge > 0 else expected
        if unpaid:
            expected = min(expected, ln["unpaid_most"])       # never more than the line still holds open (E2/N1), or its charge where it was taken off whole
        if ar_row and net < DENIAL_MIN and (ar_row[3] or 0) > 0 and expected and expected > ar_row[3]:
            expected, basis = ar_row[3], "the denial amount on EMA's A/R"      # never worth more than the A/R says was denied
        other_first = [p for p in paid_before if not _same_payer(p[3], dgrp)]
        # the second payer on file denied it, not the line's primary: a second payer owes only the share the first payer
        # left, once that payer has paid. Medicaid as the second payer pays that share only up to its own rate and the member
        # cannot be billed for it: never money to recoup (the answer key's R3; a CO-B7 there is at most an enrollment
        # question). Its denial before the first payer paid is the order of the payers, not this line's money.
        sec = (ln.get("secondary_payer") or "").strip()
        if sec and dgrp and not _same_payer(dgrp, ln["payer_group"]):
            if sec not in sec_groups:
                sec_groups[sec] = er.payer_group_of(conn, sec)
            sgrp, skind = sec_groups[sec]
            if sgrp and _same_payer(dgrp, sgrp):
                why = ("second_payer_medicaid" if "medicaid" in (skind, dkind) else
                       None if other_first else "second_payer_before_first")
                if why:
                    lo = left_out.setdefault(why, {"n": 0, "cents": 0, "by_reason": {}})
                    lo["n"] += 1
                    lo["cents"] += expected or 0
                    rk = _reason_text(top, ln)
                    lo["by_reason"][rk] = lo["by_reason"].get(rk, 0) + 1
                    continue
        if other_first:
            routine_contr = (ln["contractual"] or 0) - sum(r[4] for r in rs)
            left = charge - sum(p[4] for p in paid_before) - max(0, routine_contr)
            expected, basis = max(0, left), "the balance left when this payer denied it, after the first payer's payment"
        # what is left to ask for (`ask`): never more than the denial took there, as the drawer says it (story._expected): $2.40
        # refused beside a payment is $2.40, never the code's whole rate (the owner's decision of 22 Dec 2026: every dollar is
        # listed, however small, so its size has to be right). What is still open is the payer's only where EMA still waits for
        # it with nothing paid (a second payer's denial: with none of the share the first left paid by it): an answer's payment,
        # write-down, refused part and patient's share add up to the charge, so once the payer answered the open part is the
        # patient's (a $2.00 cut beside an open $90.00 deductible asked the payer for $92.00: the review of that day). The
        # patient's part, what the payer allowed (the charge less the write-down where no payment says it) less what was paid,
        # never more than what is open or the patient paid, is no part of the worth (`due`) its payments are measured by. The
        # worth itself stays the line's (expected_cents): what came in since is measured by it here and in C6, so $264 paid of
        # a $650 line never passes for payment in full of the $386 refused
        due, ask, waiting, to_patient, beside, theirs, lowered = expected or 0, expected or 0, False, 0, 0, 0, 0
        if expected and not unpaid and net >= DENIAL_MIN:
            open_, by_patient = ln["balance"] or 0, max(0, ln["pat_paid_joined"] or 0)
            written_down = max(0, (ln["contractual"] or 0) - sum(r[4] for r in rs))
            own_paid = (ln["ins_paid"] or 0) - sum(p[4] for p in other_first)
            waiting = own_paid <= 0 and ln["status_class"] in ("pending", "denied") and (bool(other_first) or not by_patient)
            to_patient = 0 if waiting or other_first else max(0, min(
                (allowed_by.get(key) or charge - written_down) - (ln["ins_paid"] or 0), open_ + by_patient))
            due = max(0, expected - to_patient)
            ask = min(expected, net + (max(0, open_) if waiting else 0))
            # paid at a lower level (CO-186, CO-150): what the payer allowed for that level comes off, so only the rest is asked for (24 Dec
            # 2026: two such visits stood at the whole price of the level billed)
            if own_paid > 0 and not other_first and any(r[1] in LEVEL_REASONS and by_reason[(r[0], r[1], r[2], r[3])] > 0 for r in rs):
                kept = max(own_paid, charge - written_down - net)
                if expected - kept < ask:
                    ask, lowered = max(0, expected - kept), kept
            # what the payer left beside the refused part, written off since or not: with a second payer on file its share, and
            # none of this item's money (detect._second_remainder_once)
            beside = 0 if waiting or other_first else max(0, charge - written_down - (ln["ins_paid"] or 0) - by_patient - net)
            # what the payer had left on the patient before another payer paid some of it, the refused part apart
            theirs = 0 if waiting or other_first else max(0, min(allowed_by.get(key) or charge, charge - written_down - net)
                                                          - ((ln["ins_paid"] or 0) - others_since))
        # a part the payer still refuses in its newest answer: what came with that answer, or before it, never paid it (refused
        # whole on April 1, then $70.00 paid on April 21 and $40.00 refused again that day: the $40.00 is owed yet)
        # what another payer paid since is the patient's share before it is the refused part: $30.00 refused beside a $90.00
        # deductible is owed yet once the second payer paid the $90.00, or half of it (the review of 22 Dec 2026: it left every list)
        paid_after -= min(theirs, others_since)
        if ask < (expected or 0):
            since, others_since = after_last, others_last
        since -= min(theirs, others_since)
        # paid: half or more of the line's worth came in, or, of money posted after the refusal, half of the payer's part of it (all
        # that was asked for, where that is less). Money posted with the refusal is the part the payer paid, never an answer to
        # the refused part (S5 of the review: $50.00 refused beside $100.00 paid and a $500.00 deductible was on no list)
        if expected and paid_after > 0 and (paid_after >= PAID_SINCE_SHARE * expected or since > 0
                                            and since >= PAID_SINCE_SHARE * min(due if ask >= expected else max(due, ask), ask + since)):
            # paid as the later procedure it was, or by what the payer itself allowed (where the releases before read EMA's
            # allowed amount once for every row, or the patient's share as the payer's): counted, and named for the self-check
            # (an item an earlier release listed for it leaves by this route: detect._retire_paid_at_day_share). `rows`: how
            # often those releases added it, once for the charge and once for each payment and reason EMA posted on the line
            rows = 1 + len(pays.get(key, ())) + len(reasons.get(key, ()))
            before = max(expected, min(charge, (ln["allowed"] or 0) * rows) if basis == "EMA's allowed amount" else 0)
            why = ("paid_at_day_share" if full_expected and paid_after < PAID_SINCE_SHARE * full_expected else
                   "paid_as_allowed" if paid_after < PAID_SINCE_SHARE * before else None)
            if why:
                lo = left_out.setdefault(why, {"n": 0, "cents": 0, "keys": []})
                lo["n"] += 1
                lo["cents"] += paid_after
                if [ln["link"], cls] not in lo["keys"]:
                    lo["keys"].append([ln["link"], cls])
                lo.setdefault("payer_keys", []).append([ln["link"], cls, pgrp])
            continue
        if not expected:
            continue
        # guard JLM (C17): a line the payer allowed and that was paid to that amount (the insurer and the patient together)
        # carries no denial: what EMA posted beside it is a pricing remainder, counted here, never listed
        # (a payment that came whole but for a sliver EMA posted under such a reason is the same, whatever the allowed amount on
        # file: $1.20 under OA-274 beside $48.00 paid, the 2.5 percent some payments come short by. Under the share a short
        # payment starts at, the owner's 3 percent, it is a fee or a price, never a denial to work)
        if (paid_after > 0 and ask < SHORT_MIN_SHARE * (paid_after + ask)) or stakes.pricing_remainder(conn, ln, by_reason):
            lo = left_out.setdefault("pricing_remainder", {"n": 0, "cents": 0, "by_reason": {}, "keys": []})
            lo["n"] += 1
            lo["cents"] += sum(v for v in by_reason.values() if v > 0)
            rk = f"{top[0]}-{top[1]}" if top[0] else "A/R Denied"
            lo["by_reason"][rk] = lo["by_reason"].get(rk, 0) + 1
            lo["keys"].append([ln["link"], cls])
            lo.setdefault("payer_keys", []).append([ln["link"], cls, pgrp])
            continue
        # 4. not paid on another claim: the same patient, date and code paid on another of EMA's claims (a resubmission;
        # never the ASC's facility claim)
        if not (ln["facility"] or 0) and ln["name_key"] is not None:
            got = sum(v for lk2, v in paid_elsewhere.get((ln["name_key"], ln["svc"], ln["cpt"]), {}).items() if lk2 != ln["link"])
            if got > 0 and got >= PAID_SINCE_SHARE * ask:
                continue
        if lowered:
            basis += f"; less the ${lowered / 100:,.2f} it allowed for the lower level it paid"
        elif ask < expected:
            basis += f"; at most what the denial took in EMA (its reasons{' and what is still open' if waiting else ''})"
        m = measure(pgrp, ln["cpt"])
        pol = never_paid(m)
        # a payer and code the research covers for this payer group counts too (remitwatch.rarely_paid, the owner's
        # decision 4), on the dates its rule covers: a pattern per period where the rule changed on a date. The owner's
        # table shows the measure whenever it is known, rare or not, so a researched pattern says how often the payer paid
        res = rarely_paid.entry_for(pgrp, ln["cpt"], ln["svc"])
        if pol or rarely_paid.applies(res, False):
            # the owner's table shows the pattern whatever the decision (so it can be changed back); its lines are left out
            # unless the owner chose to pursue them
            key_p = rarely_paid.pattern_key(pgrp, ln["cpt"], ln["svc"])
            # the owner's decision 16: pursued until accepted; a decision made for the pair at every date covers each period
            dec_p = rarely_paid.decision_for(decisions, key_p)
            decision = (dec_p or {}).get("decision") or "pursue"
            lo = left_out.setdefault("payer_policy", {"n": 0, "cents": 0, "patterns": {}, "lines": []})
            pt = lo["patterns"].setdefault(key_p, {"group": pgrp, "code": ln["cpt"], "paid": m[0] if m else None,
                                                   "answered": m[1] if m else None, "n": 0, "cents": 0, "decision": decision,
                                                   "default": dec_p is None,
                                                   "researched": res["verdict"] if rarely_paid.applies(res, bool(pol)) else None})
            pt["n"] += 1
            pt["cents"] += ask
            if decision != "pursue":
                lo["n"] += 1
                lo["cents"] += ask
                lo["lines"].append(list(key))       # (so that the never-answered passes' count of the same line is one)
                continue
        # an item names one payer: the lines another payer of the claim refused for the same kind of reason are an item of their
        # own (a supplement's $2.00 gave Medicare's $650.00 its name, its portal and its deadline: the review of 22 Dec 2026)
        mine = items.setdefault((ln["link"], cls), [])
        it = next((x for x in mine if (pname and x["payer"] == pname) or _same_payer(x["group"], pgrp)), None)
        if it is None:
            it = {"lines": [], "priced": [], "group": pgrp, "kind": pkind, "payer": pname, "facility": ln["facility"] or 0,
                  "bill": ln["bill"] if ln["map_method"] != "conflict" else None, "link": ln["link"],
                  "claim_id": claim_ids.get(ln["link"]), "reasons": Counter(),
                  "expected": 0, "ask": 0, "charge": 0, "bases": set(), "status": ln["status"], "copies": []}
            mine.append(it)
        # a line the payer priced and paid nothing on (its price reduction posted, no reason beside it): the price it left is most likely the
        # patient's copay or deductible, so beside a line it refused it is no part of what the payer is asked for (_priced_apart; the read of
        # 29 Dec 2026: an injection's $41.93, the payer's own price to the cent, listed as refused with the visit that was)
        if unpaid and unpaid[1] == "write_down" and _reason_text(top, ln) == NOTHING_PAID:
            it["priced"].append([ln["cpt"], ln["svc"], ln["balance"] or 0])
        it["lines"].append([ln["cpt"], ln["svc"], charge, _reason_text(top, ln), first_denial,
                            sum(r[4] for r in rs), ask, expected, max(0, paid_after - since) if ask < expected else 0,
                            to_patient if ask < expected else 0, beside,
                            last_word if ask < expected and paid_after > since and last_word > (first_denial or "") else None])
        it["bases_by"] = {**it.get("bases_by", {}), (ln["cpt"], ln["svc"]): basis}
        it["copies"].append(next((x for x in visit_copies.get(key, ()) if _same_payer_named(x["group"], x["payer"], dgrp)), None) if top[1] in DUP_CARCS else None)
        it["reasons"][f"{top[0]}-{top[1]}" if top[0] else ""] += top[4]
        it["expected"] += expected
        it["ask"] += ask
        it["charge"] += charge
        it["bases"].add(basis)
    for its in items.values():
        for it in its:
            _priced_apart(it)
    # the payer that is asked for the most (on a tie, of the first line) keeps the claim's item, its id and so what people
    # recorded on it, and the claim's chase; another payer's has its group in its id
    raised: dict[tuple, dict] = {}
    for ik in sorted(items):
        for i, it in enumerate(sorted(items[ik], key=lambda x: (-x["ask"], min((ln[1] or "", ln[0] or "") for ln in x["lines"])))):
            raised[ik if not i else (*ik, it["group"])] = it
    out = []
    for kp, it in raised.items():
        lk, cls = kp[:2]
        ls = sorted(it["lines"], key=lambda x: (x[1] or "", x[0] or ""))
        top_reason = max(it["reasons"].items(), key=lambda kv: (kv[1], kv[0]))[0] if it["reasons"] else ""
        carc = top_reason.split("-", 1)[1] if "-" in top_reason else None
        grp, kind = it["group"], it["kind"]
        lag = _lag(lags, grp, "p95")
        item_carcs = sorted({k.split("-", 1)[1] for k in it["reasons"] if "-" in k})
        asks = [x[6] for x in ls]
        first = denial_day(ls, asks)
        pcn = it["claim_id"] or it["bill"]
        claim = {"patient_control_number": pcn, "payer_name": it["payer"], "payer_group": grp, "payer_kind": kind,
                 "service_date": ls[0][1], "year": (ls[0][1] or "")[:4] or None, "charge_cents": it["charge"] or None,
                 "payment_date": first, "carcs": item_carcs}
        deadline, dbasis = denial_window(claim, carc, lag, ls, asks)
        soon = bool(deadline) and deadline <= (_add(t, HIGH_DAYS) or "") and deadline >= t
        codes = sorted({x[0] for x in ls})
        label = ", ".join(codes[:5]) + ("…" if len(codes) > 5 else "")
        top_line = max(ls, key=lambda x: x[2] or 0)
        word = reason_words(top_reason) or _CLASS_WORDS.get(cls, "another reason")
        title = f"Denied in EMA ({top_reason or 'A/R Denied'}: {word}), no remittance on file: {label} on {ls[0][1]}"
        taken_off = [x for x in ls if x[3] == TAKEN_OFF]
        if all(x[3] in (NOTHING_PAID, TAKEN_BACK, TAKEN_OFF) for x in ls):
            why = ("the payer took its payment back and has not paid again" if any(x[3] == TAKEN_BACK for x in ls) else
                   "the payer took the whole charge as the contract's reduction" if len(taken_off) == len(ls) else
                   "the payer priced it and paid nothing" if it["priced"] and len(it["priced"]) == len(ls) else
                   "the payer answered the visit and paid nothing here")
            title = f"Not paid in EMA ({why}), no remittance on file: {label} on {ls[0][1]}"
        if it["facility"]:
            title = f"ASC facility claim: denied in EMA ({top_reason or 'A/R Denied'}: {word}): {label} on {ls[0][1]}"
        heirs = [("EMA_OPEN_CLAIM", it["claim_id"])] if it["claim_id"] and len(kp) == 2 else []
        copy = None         # every service it refused as a duplicate was paid on one other claim: what that claim's answer was
        if all(it["copies"]) and len({x["link"] for x in it["copies"]}) == 1:
            one = it["copies"][0]["link"]
            copy = {"claim": _claim_id_of_links(conn, [one]).get(one), "link": one, "date": max(str(x["date"] or "") for x in it["copies"]), "how": "paid",
                    "codes": codes, "by": "ema", **{k: sum(x[k] for x in it["copies"]) for k in ("paid_cents", "share_cents", "charge_cents")}}
        out.append(_proto(
            "EMA_DENIED", _class_category(cls, top_line[0]), "high" if soon and it["ask"] >= HIGH_EXPECTED else "medium",
            _actionable(cls), title, key_parts=kp,
            claim=dict(claim, procedure_code=top_line[0]),
            expected=it["expected"], shortfall=it["ask"], carc=carc, deadline=deadline, basis=dbasis,
            # each line's part of the item's dollars beside it ('line_expected', in the lines' order): a line the owner's rule for
            # a code leaves out takes its own amount with it (detect._owner_split_proto). 'line_worth': what each line should
            # bring in all, where the denial took only a part of it
            evidence={"lines": [[x[0], x[1], x[2], x[3], x[4], x[5]] for x in ls], "line_expected": asks,
                      **({"line_worth": [x[7] for x in ls]} if it["ask"] < it["expected"] else {}),
                      # of a line refused in part: what the payer paid in that same answer, and the patient's part of the line
                      # (C6 reads neither as money since: _outcome_of)
                      **({"line_paid_with": [x[8] for x in ls]} if any(x[8] for x in ls) else {}),
                      # (paid up to that day: the last one the payer posted the refusal that stands, where it is not the first)
                      **({"line_last_refused": [x[11] for x in ls]} if any(x[11] for x in ls) else {}),
                      **({"line_patient_part": [x[9] for x in ls]} if any(x[9] for x in ls) else {}),
                      **({"copy_of": copy} if copy else {}),
                      # what it priced and left unpaid: the whole item, or lines beside it that the item does not ask for
                      **({"priced": sum(x[2] for x in it["priced"])} if it["priced"] and len(it["priced"]) == len(ls) else {}),
                      **({"priced_beside": it["beside"]} if it.get("beside") else {}),
                      **({"whole_off": True} if taken_off and len(taken_off) == len(ls) else {}),
                      # what the payer left beside the refused part, which the item does not ask for (a second payer's share)
                      **({"line_beside": [x[10] for x in ls]} if any(x[10] for x in ls) else {}),
                      "ema_link": lk, "reason_class": cls,
                      "first_denial_posted": first, "expected_basis": sorted(it["bases"]), "posting_lag_days": lag,
                      "ema_status": it["status"], "facility": bool(it["facility"]), "source": "ema"},
            hint="No remittance on file: get the EOB from the payer's portal before appealing",
            link=lk, heir_keys=heirs, ema_heir_keys=[(it["bill"], x[1], x[0]) for x in ls if it["bill"]]))
    # guard JLM (C17): an item whose every line was a pricing remainder is no longer raised: its key, for the run's route out
    pr = left_out.get("pricing_remainder")
    if pr:
        pr["keys"] = sorted({tuple(k) for k in pr["keys"]} - set(raised))
    for lo in left_out.values():            # ... and the item of its own a claim's other payer may have had (its group in its id)
        if lo.get("payer_keys"):
            lo["payer_keys"] = sorted({tuple(k) for k in lo["payer_keys"]} - set(raised))
    _set_meta(conn, C5_LEFT_OUT_KEY, {"at": t, **left_out})
    return out


# ------------------------------------------------------------------------- C7: denial reasons posted as contractual
def denial_as_contractual(conn: sqlite3.Connection, *, today: str | None = None, ratio: Callable | None = None,
                          skip_codes: Iterable[str] = ()) -> list[dict]:
    """C7: one EMA_DENIAL_AS_CONTRACTUAL item per payer group x reason x posted year when EMA posted a payer's denial
    reason (non-routine, outside group PR) as a contractual adjustment for at least $1,000 on at least 10 lines. Outside
    the money totals (no expected amount). Evidence: every code ('codes') and the top codes; the dollars split, in this
    order, into lines under an item on file (C2's marks), lines no remittance covers (C5's ground), lines out by policy
    (G2211, 99024, $1 or less) and other 835 lines no item lists; the part still inside its window; the value at the group's
    paid/charge ratio (45% when none). High severity from $25,000. `skip_codes`: the codes the owner's rules for every payer
    name (actions.owner_codes): a reason with a write-off left on any other code (a G2211, a 99024 or a token charge too) is
    sized without them (its per-code table and its dollars), evidence 'not_pursued' saying what was left out; one wholly on
    them (no other code under it holds a written-off dollar) lists their lines alone, and the rule lets it go. The
    thresholds read every line, so a reason listed before stays listed."""
    _prepare(conn)
    t = _today(today)
    lags = _lags(conn)
    rows = conn.execute(f"""SELECT z.link, z.svc, z.cpt, z.grp, z.code, z.payer, z.contractual, z.first_posted, l.charges, l.bill,
                                   l.map_method, l.name_key, COALESCE(l.facility, 0)
                            FROM ema_line_reasons z LEFT JOIN ema_lines l ON l.link = z.link AND l.svc = z.svc AND l.cpt = z.cpt
                            WHERE COALESCE(z.contractual, 0) <> 0 AND z.grp NOT IN ('', 'PR')
                              AND z.reason_class NOT IN ({_routine_sql()})""").fetchall()
    fkeys = _finding_line_keys(conn)
    fdl = _finding_line_deadlines(conn)
    ekeys = _ema_item_links(conn)
    by_bill = _lines_835_by_bill(conn, {r[9] for r in rows if r[9] and r[10] != "conflict"})
    nk835 = _name_day_codes_835(conn, {(r[11], r[1], r[2]) for r in rows if r[11] is not None and not r[12]})
    gcache: dict = {}
    groups: dict[tuple, dict] = {}
    totals = Counter()
    skip = {str(c).upper() for c in skip_codes or ()}
    for lk, svc, cpt, g, code, payer, contr, first, charges, bill, method, nk, fac in rows:
        if payer not in gcache:
            gcache[payer] = er.payer_group_of(conn, payer)
        grp, kind = gcache[payer]
        year = (first or "")[:4]
        k = (grp, f"{g}-{code}", year)
        it = groups.setdefault(k, {"cents": 0, "lines": set(), "codes": Counter(), "split": Counter(), "inside": 0, "kind": kind,
                                   "all_lines": set(), "all_cents": 0, "skipped": Counter(), "skipped_lines": set()})
        it["all_cents"] += contr
        it["all_lines"].add((lk, svc, cpt))
        if str(cpt or "").upper() in skip:
            # the owner's rule for a code from every payer: kept apart, and in the reason's figures only when the reason is
            # wholly on such codes (below)
            it["skipped"][cpt] += contr
            it["skipped_lines"].add((lk, svc, cpt))
            it.setdefault("skipped_rows", []).append((lk, svc, cpt, g, code, payer, contr, first, charges, bill, method, nk, fac))
            continue
        it["cents"] += contr
        it["lines"].add((lk, svc, cpt))
        it["codes"][cpt] += contr
        mapped = bool(bill) and method != "conflict"
        part = _c7_part(fkeys, ekeys, by_bill, nk835, lk, svc, cpt, charges, bill, method, nk, fac)
        it["split"][part] += contr
        totals[part] += contr
        own = _own_deadline(fdl, (bill, svc, cpt), grp) if mapped else None
        if _still_recoverable(grp, kind, first, svc, lags, t, payer=payer, carc=code, own_deadline=own):
            it["inside"] += contr
    out = []
    for (grp, reason, year), it in sorted(groups.items()):
        if it["all_cents"] < AS_CONTRACTUAL_MIN or len(it["all_lines"]) < AS_CONTRACTUAL_LINES:
            continue
        left = None
        if it["skipped"] and not any(v > 0 for v in it["codes"].values()):
            # wholly on the owner's codes: no other code under it holds a written-off dollar (no other line, or each other
            # code's write-offs reversed). Listed on those codes' lines alone, with their figures, so the rule covers it and
            # lets it go after the save. A write-off left on any other code keeps the reason listed for it, whatever the code
            # or the amount: this check lists a reason on G2211 alone, and G2211, 99024 and token charges are in its dollars
            # like any code (lines 'out by policy' are only a part of its split, never nothing), so letting such a reason go
            # would hide them. Judged code by code, as its table is: a reversal on one code never cancels another's write-off
            it["cents"], it["lines"], it["codes"] = sum(it["skipped"].values()), it["skipped_lines"], Counter(it["skipped"])
            it["split"], it["inside"] = Counter(), 0
            for lk, svc, cpt, _g, _code, payer, contr, first, charges, bill, method, nk, fac in it.get("skipped_rows") or []:
                it["split"][_c7_part(fkeys, ekeys, by_bill, nk835, lk, svc, cpt, charges, bill, method, nk, fac)] += contr
                own = _own_deadline(fdl, (bill, svc, cpt), grp) if bool(bill) and method != "conflict" else None
                if _still_recoverable(grp, it["kind"], first, svc, lags, t, payer=payer, carc=reason.split("-", 1)[1], own_deadline=own):
                    it["inside"] += contr
        elif it["skipped"]:
            left = {"codes": sorted(it["skipped"]), "cents": sum(it["skipped"].values()), "lines": len(it["skipped_lines"])}
        top = [[c, v] for c, v in it["codes"].most_common(5)]
        value = 0
        for c, v in it["codes"].items():
            q = None
            if ratio is not None:
                try:
                    q = ratio(grp, c)
                except Exception:       # noqa: BLE001  (a rule that cannot price a code prices nothing)
                    q = None
            value += int(round(v * (q if q else FALLBACK_SHARE)))
        title = f"{grp}: {reason} denials posted as contractual in {year}, {_usd(it['cents'])} on {len(it['lines'])} lines"
        out.append(_proto(
            "EMA_DENIAL_AS_CONTRACTUAL", "contract", "high" if it["cents"] >= AS_CONTRACTUAL_HIGH else "medium", "review", title,
            key_parts=(grp, reason, year),
            claim={"patient_control_number": None, "payer_name": grp, "payer_group": grp, "payer_kind": it["kind"],
                   "service_date": None, "year": year, "procedure_code": top[0][0] if top else None, "charge_cents": it["cents"]},
            expected=None, shortfall=None, carc=reason.split("-", 1)[1] if "-" in reason else None,
            evidence={"reason": reason, "year": year, "written_off_cents": it["cents"], "lines": len(it["lines"]), "top_codes": top,
                      "codes": sorted(it["codes"]), **({"not_pursued": left} if left else {}),
                      "split_cents": dict(it["split"]), "inside_window_cents": it["inside"], "value_cents": value,
                      "next_step": ("Have EMA post this reason as non-contractual so it reaches the denial queue; then decide per "
                                    "code: appeal, bill it differently, or stop billing it.")},
            hint="EMA writes these denials off as contractual, so they never reach a denial queue"))
    # the totals leave out the owner's codes (never pursued, from any payer): their dollars are said apart, so none drops
    not_pursued = sum(sum(it["skipped"].values()) for it in groups.values())
    _set_meta(conn, C7_KEY, {"cents": sum(totals.values()), "split_cents": dict(totals), "items": len(out), "at": _now(),
                             **({"not_pursued_cents": not_pursued} if not_pursued else {})})
    conn.commit()
    return out


def _c7_part(fkeys, ekeys, by_bill, nk835, lk, svc, cpt, charges, bill, method, nk, fac) -> str:
    """Which part of C7's split a line posted as contractual is in: under an item on file (C2's marks), on no remittance
    (C5's ground), out by policy (G2211, 99024, $1 or less), or another 835 line no item lists."""
    mapped = bool(bill) and method != "conflict"
    covered = (mapped and any(x[0] == svc and cpt in (x[1], x[2]) for x in by_bill.get(bill, []))) or \
              (nk is not None and not fac and (nk, svc, cpt) in nk835)
    if mapped and (bill, svc, cpt) in fkeys:
        return "c2"
    if lk in ekeys or not covered:
        return "c5"                     # no remittance covers it: C5's ground (G2211 and 99024 lines among them are never items)
    if cpt in POLICY_CODES or (charges or 0) <= 100:
        return "policy"
    return "other_835"


_DAY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _finding_line_deadlines(conn: sqlite3.Connection) -> dict[tuple, list[tuple]]:
    """{(bill, date, code): [(payer group, last day)]}: each 835 item on file for the line with its payer group and its last
    day (its own deadline, or the payer's own limit where later), so an inside-the-window count reads a line an item
    covers by the date of the item of the payer whose write-off it counts (_own_deadline), never by another payer's item
    on the same bill, date and code (review fx-ema-r2-7). A date that is empty or not a day is no date (r2-8: an empty
    deadline once stopped C7 and C9 for the whole store)."""
    out: dict[tuple, list] = defaultdict(list)
    if not _table(conn, "findings"):
        return out
    have = _cols(conn, "findings")
    if not {"patient_control_number", "service_date", "procedure_code", "appeal_deadline"} <= have:
        return out
    pick = ", ".join(c if c in have else "NULL" for c in ("original_procedure_code", "billed_code", "legal_deadline", "payer_group"))
    where = " AND COALESCE(stale, 0) = 0" if "stale" in have else ""
    for pcn, svc, code, ocode, bcode, legal, grp, dl in conn.execute(
            f"""SELECT patient_control_number, service_date, procedure_code, {pick}, appeal_deadline FROM findings
                WHERE patient_control_number IS NOT NULL AND appeal_deadline IS NOT NULL{where}"""):
        days = [str(x)[:10] for x in (dl, legal) if x and _DAY_RE.match(str(x)[:10])]
        if not days:
            continue
        b, last = _bill(pcn), max(days)
        for c in {code, ocode, bcode} - {None, ""}:
            out[(b, svc, c)].append((grp, last))
    return out


def _own_deadline(fdl: dict, key: tuple, group: str | None) -> str | None:
    """The latest last day of the items on file for the line (bill, date, code) whose payer is `group` (the payer group of
    the write-off being counted), or None when no item of that payer covers the line: the payer's own rule dates it then
    (_still_recoverable)."""
    got = [last for g, last in fdl.get(key) or () if g and group and _same_payer(g, group)]
    return max(got) if got else None


def _finding_line_keys(conn: sqlite3.Connection) -> set[tuple]:
    """(bill, date, code) of the 835 items on file (any code the line carries)."""
    out: set[tuple] = set()
    if not _table(conn, "findings"):
        return out
    have = _cols(conn, "findings")
    if not {"patient_control_number", "service_date", "procedure_code"} <= have:
        return out
    pick = ", ".join(c if c in have else "NULL" for c in ("original_procedure_code", "billed_code"))
    where = " AND claim_key IS NOT NULL" if "claim_key" in have else ""
    where += " AND COALESCE(stale, 0) = 0" if "stale" in have else ""
    for pcn, svc, code, ocode, bcode in conn.execute(
            f"""SELECT patient_control_number, service_date, procedure_code, {pick} FROM findings
                WHERE patient_control_number IS NOT NULL{where}"""):
        b = _bill(pcn)
        for c in (code, ocode, bcode):
            if c:
                out.add((b, svc, c))
    return out


def _ema_item_links(conn: sqlite3.Connection) -> set[int]:
    if not _table(conn, "findings") or "ema_link" not in _cols(conn, "findings"):
        return set()
    return {r[0] for r in conn.execute("SELECT DISTINCT ema_link FROM findings WHERE signal='EMA_DENIED' AND ema_link IS NOT NULL")}


def g2211_figures(conn: sqlite3.Connection) -> dict:
    """For G2211_DENIED's evidence: what EMA wrote off on G2211 lines, by payer group and posted year (contractual and
    not), and on how many lines."""
    _prepare(conn)
    out: dict = {}
    gcache: dict = {}
    for payer, year, contr, nonc, n in conn.execute(
            f"""SELECT payer, substr(first_posted, 1, 4), SUM(contractual), SUM(noncontractual), COUNT(*) FROM ema_line_reasons
                WHERE cpt = 'G2211' AND grp NOT IN ('', 'PR') AND reason_class NOT IN ({_routine_sql()}) GROUP BY 1, 2"""):
        if payer not in gcache:
            gcache[payer] = er.payer_group_of(conn, payer)[0]
        d = out.setdefault(gcache[payer], {}).setdefault(year, {"contractual": 0, "noncontractual": 0, "lines": 0})
        d["contractual"] += contr or 0
        d["noncontractual"] += nonc or 0
        d["lines"] += n
    return out


def timely_writeoffs(conn: sqlite3.Connection, *, today: str | None = None) -> dict:
    """C9: timely-filing write-offs (CO-29 and the like) by posted month and payer group, with how much sits on a line an
    item covers and how much is still inside an appeal window (recoverable only with proof of timely filing)."""
    _prepare(conn)
    t = _today(today)
    lags = _lags(conn)
    fkeys = _finding_line_keys(conn)
    fdl = _finding_line_deadlines(conn)
    ekeys = _ema_item_links(conn)
    out: dict = {"cents": 0, "rows": 0, "by_month": {}, "by_group": {}, "covered_cents": 0, "inside_cents": 0}
    gcache: dict = {}
    for lk, svc, cpt, payer, cents, first, bill in conn.execute(
            """SELECT z.link, z.svc, z.cpt, z.payer, COALESCE(z.contractual, 0) + COALESCE(z.noncontractual, 0), z.first_posted, l.bill
               FROM ema_line_reasons z LEFT JOIN ema_lines l ON l.link = z.link AND l.svc = z.svc AND l.cpt = z.cpt
               WHERE z.reason_class = 'timely' AND z.grp NOT IN ('', 'PR')"""):
        if payer not in gcache:
            gcache[payer] = er.payer_group_of(conn, payer)
        grp, kind = gcache[payer]
        out["cents"] += cents
        out["rows"] += 1
        m = (first or "")[:7]
        out["by_month"][m] = out["by_month"].get(m, 0) + cents
        out["by_group"][grp] = out["by_group"].get(grp, 0) + cents
        if (bill and (bill, svc, cpt) in fkeys) or lk in ekeys:
            out["covered_cents"] += cents
        if _still_recoverable(grp, kind, first, svc, lags, t, payer=payer,
                              own_deadline=_own_deadline(fdl, (bill, svc, cpt), grp) if bill else None):
            out["inside_cents"] += cents
    return out


# ------------------------------------------------------------------------------- W2: worked in EMA, the item overlays
def overlays(conn: sqlite3.Connection, findings: Iterable[dict], outcomes: dict, *, today: str | None = None) -> dict[str, dict]:
    """W2 and the EMA display columns of each item: ema_link, ema_status (the claim's newest status, with its source and
    as_of; shown second, never as the outcome), ema_balance_cents, ema_outcome and ema_outcome_on (the line's own result,
    shown first), and ema_worked_on / ema_worked_how: the newest of the A/R's worked marks (a note changed, a follow-up
    date set or moved, a claim action set, a resubmission), a higher submission of the claim after the item's
    remittance, a Production claim action of appeal, correction or reprocessing, and a non-routine posting after the
    item's remittance day. A write-off on the posting day is EMA's rule, never work. Never changes an item's status."""
    _prepare(conn)
    fl = [f for f in findings if f.get("finding_id")]
    claim_ids = {f.get("patient_control_number") for f in fl if f.get("patient_control_number")}
    links = {(outcomes.get(f["finding_id"]) or {}).get("link") or f.get("ema_link") for f in fl}
    links.discard(None)
    statuses = claim_statuses(conn, claim_ids=claim_ids, links=links)
    worked: dict[str, list] = defaultdict(list)       # claim id -> [(date, how, cpt, svc)]
    ar_bal: dict[str, int] = defaultdict(int)
    ids = sorted(claim_ids)
    for part in _chunks(ids):
        _temp(conn, "ec_wid", ["cid TEXT PRIMARY KEY"], [(x,) for x in part])
        for cid, on, how, cpt, svc in conn.execute("""SELECT claim_id, worked_on, worked_how, cpt, svc FROM ema_ar_items
                                                      WHERE claim_id IN (SELECT cid FROM temp.ec_wid) AND worked_on IS NOT NULL"""):
            worked[cid].append((on, how, cpt, svc))
        for cid, bal in conn.execute("""SELECT claim_id, SUM(exposure_cents) FROM ema_ar WHERE claim_id IN (SELECT cid FROM temp.ec_wid)
                                        GROUP BY claim_id"""):
            ar_bal[cid] = bal or 0
    subs: dict[str, list] = defaultdict(list)       # bill -> [(claim id, first seen)]
    bills = sorted({_bill(c) for c in claim_ids if c})
    for part in _chunks(bills):
        _temp(conn, "ec_wb", ["bill TEXT PRIMARY KEY"], [(x,) for x in part])
        for cid, bill, seen in conn.execute("SELECT claim_id, bill, first_seen FROM ema_claim_links WHERE bill IN (SELECT bill FROM temp.ec_wb)"):
            subs[bill].append((cid, seen))
    actions: dict[int, list] = defaultdict(list)
    for part in _chunks(sorted(links)):
        _temp(conn, "ec_wl", ["link INTEGER PRIMARY KEY"], [(x,) for x in part])
        for lk, value, seen in conn.execute("""SELECT link, value, first_seen FROM ema_link_events WHERE kind = 'action'
                                               AND link IN (SELECT link FROM temp.ec_wl)"""):
            if WORK_ACTIONS.search(value or ""):
                actions[lk].append((seen, value))
    _drop(conn, "ec_wid", "ec_wb", "ec_wl")
    sub_no = lambda c: int(m.group(1)) if (m := re.search(r"C(\d{1,3})$", c or "")) else 0      # noqa: E731
    out: dict[str, dict] = {}
    for f in fl:
        fid = f["finding_id"]
        o = outcomes.get(fid) or {}
        pcn = f.get("patient_control_number")
        lk = o.get("link") or f.get("ema_link")
        st = statuses.get(pcn) if pcn else None
        if lk in statuses and (st is None or _status_order(statuses[lk]["source"], statuses[lk]["as_of"])
                               > _status_order(st["source"], st["as_of"])):
            st = statuses[lk]
        after = f.get("payment_date") or ""
        marks: list[tuple] = []
        for on, how, cpt, svc in worked.get(pcn or "", []):
            if f.get("line_key") and cpt and svc and (cpt not in {f.get("procedure_code"), f.get("original_procedure_code"),
                                                                f.get("billed_code")} or svc != f.get("service_date")):
                continue
            marks.append((on, how or "ar"))
        for cid, seen in subs.get(_bill(pcn) or "", []):
            if sub_no(cid) > sub_no(pcn) and seen and seen > after:
                marks.append((seen, "resubmitted"))
        for seen, value in actions.get(lk, []):
            if seen and seen > after:
                marks.append((seen, "claim_action"))
        anchor = o.get("anchor") or after
        for r in o.get("reasons") or []:
            if r[3] and anchor and r[3] > anchor:
                marks.append((r[3], "posting"))
        worked_on, worked_how = (max(marks) if marks else (None, None))
        bal = o.get("balance")
        if bal is None and pcn in ar_bal:
            bal = ar_bal[pcn]
        out[fid] = {"ema_link": lk, "ema_status": (st or {}).get("status"), "ema_status_src": (st or {}).get("source"),
                    "ema_as_of": o.get("as_of") or (st or {}).get("as_of"), "ema_balance_cents": bal,
                    "ema_worked_on": worked_on, "ema_worked_how": worked_how, "ema_outcome": o.get("outcome"),
                    "ema_outcome_on": o.get("outcome_on")}
    return out


# ---------------------------------------------------------------------------------------------------- W3: unworked
def unworked_sql(data_through: str) -> tuple[str, list]:
    """The W3 rule as a condition on the findings table (api._filters uses it, so the count equals the list): a money
    item, To do, not stale, inside its window (or with no window), and no EMA work in the 21 days before data_through.
    A biller's work only: the owner's work (detect.OWNER_WORK_SIGNALS, a contract question settled once with the payer) is
    never work a biller left untouched in EMA."""
    from .detect import owner_work_sql
    return ("category IN ('denial','bundling','downcoding','underpayment') AND status = 'open' AND COALESCE(stale, 0) = 0 "
            "AND (appeal_deadline IS NULL OR appeal_deadline >= ?) AND (ema_worked_on IS NULL OR ema_worked_on < ?) "
            f"AND NOT {owner_work_sql()}", [data_through, _add(data_through, -UNWORKED_DAYS)])


def unworked(conn: sqlite3.Connection, findings: Iterable[dict], *, data_through: str) -> dict:
    """W3: the items nobody has touched: in a money category, To do, inside their window, not stale, with no EMA work in
    the 21 days before data_through, a biller's work only (unworked_sql: the owner's contract questions are not in it).
    Written-off items are included, with the split shown. Written to meta ema:unworked for Today's header box."""
    from .detect import OWNER_WORK_SIGNALS
    since = _add(data_through, -UNWORKED_DAYS) or ""
    out = {"n": 0, "cents": 0, "written_off": {"n": 0, "cents": 0, "at_posting": 0, "later": 0}, "data_through": data_through,
           "by_category": {}}
    for f in findings:
        if f.get("category") not in MONEY_CATEGORIES or (f.get("status") or "open") != "open" or f.get("stale"):
            continue
        if f.get("signal") in OWNER_WORK_SIGNALS:
            continue
        if f.get("appeal_deadline") and f["appeal_deadline"] < data_through:
            continue
        if f.get("ema_worked_on") and f["ema_worked_on"] >= since:
            continue
        cents = f.get("shortfall_cents") or 0
        out["n"] += 1
        out["cents"] += cents
        c = out["by_category"].setdefault(f["category"], {"n": 0, "cents": 0})
        c["n"] += 1
        c["cents"] += cents
        if (f.get("written_off_cents") or 0) > 0:
            out["written_off"]["n"] += 1
            out["written_off"]["cents"] += cents
            if f.get("written_off_when") in ("at_posting", "later"):
                out["written_off"][f["written_off_when"]] += 1
    _set_meta(conn, UNWORKED_KEY, out)
    conn.commit()
    return out


# ------------------------------------------------------------------------------------------- W5: vouching before a fax
NO_REMITTANCE_MESSAGE = "No remittance on file: get the EOB from the payer's portal, then Fax it anyway."


def fax_vouch(conn: sqlite3.Connection, findings: Iterable[dict], outcomes: dict, *, today: str | None = None) -> dict[str, dict]:
    """W5: whether EMA's reports vouch for an item that the 835s alone would hold as stale before a fax. appeals_send
    holds an item only when neither the 835s nor Production can vouch for it. Production vouches when all of these hold:
      - Production is at most 14 days old;
      - the item's line is on an EMA claim tied to its bill, with no conflict;
      - no insurance payment was posted on the line after the item's remittance;
      - the line is on an A/R at most 8 days old, or its EMA balance is over $0, or EMA closed it with a write-off or a
        contractual adjustment (a write-off is not a payment: the item is still unpaid and still appealable).
    An EMA_DENIED item has no remittance at all: it is always held, code no_remittance. outcomes: line_outcomes' result.
    Returns {finding id: {'vouched': bool, 'code': None or why not, 'message'}}."""
    _prepare(conn)
    fr = freshness(conn, today)
    t = fr["today"]
    fs = [f for f in findings if f.get("finding_id")]
    links = sorted({int(o["link"]) for f in fs for o in [outcomes.get(f["finding_id"]) or {}] if o.get("link") is not None})
    mapped: set[int] = set()
    on_ar: set[int] = set()
    since = _add(t, -AR_FRESH_DAYS) or ""
    for part in _chunks(links):
        _temp(conn, "ec_fv", ["link INTEGER PRIMARY KEY"], [(x,) for x in part])
        mapped.update(r[0] for r in conn.execute("""SELECT m.link FROM temp.ec_fv v JOIN ema_link_map m ON m.link = v.link
                                                    WHERE m.bill IS NOT NULL AND COALESCE(m.conflict, 0) = 0"""))
        on_ar.update(r[0] for r in conn.execute("""SELECT DISTINCT a.link FROM temp.ec_fv v JOIN ema_ar a ON a.link = v.link
                                                   WHERE a.as_of >= ? AND a.as_of <= ?""", (since, t)))
    _drop(conn, "ec_fv")
    out: dict[str, dict] = {}
    for f in fs:
        o = outcomes.get(f["finding_id"]) or {}
        lk = o.get("link")
        if f.get("signal") == "EMA_DENIED":
            code, msg = "no_remittance", NO_REMITTANCE_MESSAGE
        elif not fr["production_fresh"]:
            code = "production_old"
            msg = (f"EMA's Production report is {fr['production_days']} days old: pull a new one so it can vouch for this item."
                   if fr["production_days"] is not None else "No EMA Production report on file to vouch for this item.")
        elif lk is None or int(lk) not in mapped:
            code, msg = "not_mapped", "This item's line is not tied to its EMA claim, so EMA cannot vouch for it."
        elif (o.get("paid_after_same") or 0) + (o.get("paid_after_other") or 0) + (o.get("paid_after_835") or 0) > 0:
            code, msg = "paid_after", "EMA shows a payment on this line after its remittance: check it before you fax."
        elif int(lk) not in on_ar and (o.get("balance") or 0) <= 0 and o.get("outcome") not in WRITE_OFF_OUTCOMES:
            # a balance EMA wrote off is still unpaid (amendment 8): only a line closed some other way is held
            code, msg = "no_balance", "EMA shows no balance on this line and it is not on an A/R from the last 8 days."
        else:
            code, msg = None, f"EMA's postings through {fr['production_as_of']} vouch for this item."
        out[f["finding_id"]] = {"vouched": code is None, "code": code, "message": msg}
    return out


# ------------------------------------------------------------------------------------------------------ C8: credits
def credits(conn: sqlite3.Connection, *, today: str | None = None) -> dict:
    """C8 (E3): credit balances. A credit is a negative exposure on the A/R (Current A/R, else the Denial Amount, never
    both); its age counts from the aging date (the line's last posting) when there is one, else the date of service, to
    the A/R's as_of. Medicare primary credits over 60 days (Medicare's 60-day overpayment rule) and Medicare Advantage
    credits are listed apart. Data health 'credits' is not ok on any Medicare primary credit over 60 days, or other
    credits over 60 days of $500 or more. Also the insurance-side credit balances Production shows that the A/R leaves
    out (its lean lines only: a credit on a line paid cleanly may be pruned). On the dashboard's copy (which holds only
    the lines the pages show) the figures detection stored in meta ema:reconcile are given."""
    _prepare(conn)
    if not _full_store(conn):
        stored = (_meta(conn, RECONCILE_KEY, {}) or {}).get("c8")
        if stored:
            return stored
    out: dict = {"insurance": {"n": 0, "cents": 0}, "patient": {"n": 0, "cents": 0}, "medicare_primary_over60": {"n": 0, "cents": 0},
                 "medicare_advantage": {"n": 0, "cents": 0}, "other_over60": {"n": 0, "cents": 0},
                 "patient_over60": {"n": 0, "cents": 0}, "by_coverage": {}, "production_not_on_ar": {"n": 0, "cents": 0,
                                                                                                    "medicare_over60": {"n": 0, "cents": 0}}}
    for party, cov, kind, cents, age in conn.execute(
            """SELECT CASE WHEN lower(party) LIKE 'insur%' THEN 'insurance' ELSE 'patient' END, COALESCE(coverage, ''), payer_kind,
                      exposure_cents, CAST(julianday(as_of) - julianday(COALESCE(aging_date, svc)) AS INTEGER)
               FROM ema_ar WHERE COALESCE(exposure_cents, 0) < 0"""):
        out[party]["n"] += 1
        out[party]["cents"] += cents
        c = out["by_coverage"].setdefault(f"{party}|{cov}", {"n": 0, "cents": 0})
        c["n"] += 1
        c["cents"] += cents
        over = (age or 0) > CREDIT_DAYS
        primary = cov.lower().startswith("primary")
        if party == "insurance" and kind == "medicare" and primary and over:
            out["medicare_primary_over60"]["n"] += 1
            out["medicare_primary_over60"]["cents"] += cents
        elif over:
            out["other_over60"]["n"] += 1
            out["other_over60"]["cents"] += cents
            if party == "patient":
                out["patient_over60"]["n"] += 1
                out["patient_over60"]["cents"] += cents
        if party == "insurance" and kind == "medicare_advantage":
            out["medicare_advantage"]["n"] += 1
            out["medicare_advantage"]["cents"] += cents
    for kind, cents, age in conn.execute(
            """SELECT l.payer_kind, l.balance, CAST(julianday(l.as_of) - julianday(l.last_posted) AS INTEGER) FROM ema_lines l
               WHERE COALESCE(l.balance, 0) < 0 AND (COALESCE(l.flags, 0) & 17) = 0 AND COALESCE(l.ins_paid, 0) > 0
                 AND NOT EXISTS (SELECT 1 FROM ema_ar a WHERE a.link = l.link AND a.svc = l.svc AND a.cpt = l.cpt)"""):
        p = out["production_not_on_ar"]
        p["n"] += 1
        p["cents"] += cents
        if kind == "medicare" and (age or 0) > CREDIT_DAYS:
            p["medicare_over60"]["n"] += 1
            p["medicare_over60"]["cents"] += cents
    out["ok"] = out["medicare_primary_over60"]["n"] == 0 and -out["other_over60"]["cents"] < OTHER_CREDIT_MIN
    return out


def credits_csv(conn: sqlite3.Connection) -> Iterator[list]:
    """/api/ema/credits.csv: initials, service date, code, amount, age, party, coverage. No names, no record number."""
    _prepare(conn)
    yield ["initials", "service_date", "code", "amount", "age_days", "party", "coverage", "payer_group"]
    cur = conn.execute("""SELECT initials, svc, cpt, exposure_cents, CAST(julianday(as_of) - julianday(COALESCE(aging_date, svc)) AS INTEGER),
                                 party, coverage, payer_group FROM ema_ar WHERE COALESCE(exposure_cents, 0) < 0 ORDER BY svc, cpt""")
    while True:
        rows = cur.fetchmany(CHUNK)
        if not rows:
            break
        for ini, svc, cpt, cents, age, party, cov, grp in rows:
            yield [ini or "", svc, cpt or "", f"{(cents or 0) / 100:.2f}", age, party, cov or "", grp or ""]


# ---------------------------------------------------------------------------------------- W4: the A/R accounted for
AR_BUCKETS = ("waiting", "chase", "paid_elsewhere", "denied_todo", "denied_started", "denied_sent", "denied_worked",
              "denied_no_item", "not_sent", "settled", "facility", "unbilled", "other", "credits")
AR_BUCKET_LABELS = {
    "waiting": "Waiting inside the payer's usual time", "chase": "Past it: no answer from the payer (chase)",
    "paid_elsewhere": "Paid elsewhere, still open in EMA", "denied_todo": "Denied, with an item To do",
    "denied_started": "Denied, with an item Started", "denied_sent": "Denied, with an item Sent",
    "denied_worked": "Denied, worked in EMA", "denied_no_item": "Denied, with no item", "not_sent": "Rejected or never sent",
    "settled": "Settled since the pull (Production shows it)", "facility": "The ASC's facility claims",
    "unbilled": "Held for insurance, no claim created", "other": "Other statuses", "credits": "Credits"}


def ar_accounted(conn: sqlite3.Connection, findings: Iterable[dict] | None = None, *, today: str | None = None,
                 save: bool = True) -> dict:
    """W4: the insurance A/R (exposure: Current A/R, else the Denial Amount) in buckets that add up exactly to its total.
    Each insurance row goes to the first bucket that fits: credits; held for insurance with no claim; the ASC's facility
    claims; settled since the pull (Production shows the line's balance at $0 with a posting after the A/R's as_of);
    rejected or never sent; denied (by the item on it: To do, Started, Sent; worked in EMA; or no item); pending (paid
    elsewhere, still open in EMA; past the payer's usual time with a NO_ANSWER item; or waiting); other statuses. Also the
    line the A/R leaves out ("not in this export"), from Production, outside the total. With `save` (detection), written
    to meta ema:ar_accounted, and each A/R row's bucket to ema_ar.bucket, so the list a bucket opens (ar_list) is the
    same rows on the dashboard's copy, which cannot work the buckets out (it holds no keys and only part of the lines).
    `findings`: the items (finding_id, signal, status, patient_control_number, service_date, procedure_code, ema_link);
    the store's own when None. On the copy it gives what detection stored."""
    _prepare(conn)
    if not _full_store(conn):
        return dict(_meta(conn, AR_ACCOUNTED_KEY, None) or {}, _rows=[])
    if findings is None:
        findings = _stored_findings(conn)
    open_items: dict[tuple, str] = {}         # (bill, svc, code) -> best status among items on it
    chase_ids: set = set()
    ema_links: dict[int, str] = {}
    rank = {"appealed": 3, "in_progress": 2, "open": 1}
    for f in findings:
        st = f.get("status") or "open"
        if f.get("stale") or st not in rank:
            continue
        if f.get("signal") in ("NO_ANSWER",):
            chase_ids.add(f.get("patient_control_number") or "")
            for kp in [f.get("ema_link")]:
                if kp:
                    chase_ids.add(f"link:{kp}")
            continue
        if f.get("signal") == "EMA_DENIED" and f.get("ema_link"):
            if rank[st] > rank.get(ema_links.get(f["ema_link"], ""), 0):
                ema_links[f["ema_link"]] = st
            continue
        pcn = f.get("patient_control_number")
        if not pcn:
            continue
        for code in {f.get("procedure_code"), f.get("original_procedure_code"), f.get("billed_code")} - {None}:
            k = (_bill(pcn), f.get("service_date"), code)
            if rank[st] > rank.get(open_items.get(k, ""), 0):
                open_items[k] = st
        if not f.get("line_key"):
            k = (_bill(pcn), f.get("service_date"), None)
            if rank[st] > rank.get(open_items.get(k, ""), 0):
                open_items[k] = st
    tat = _turnaround(conn).get("groups") or {}
    buckets = {b: {"n": 0, "cents": 0} for b in AR_BUCKETS}
    total = {"n": 0, "cents": 0}
    by_row: list[tuple] = []
    paid_keys = _paid_elsewhere_keys(conn)
    cur = conn.execute("""SELECT a.file_id, a.row_no, a.claim_id, a.bill, a.link, a.svc, a.cpt, a.exposure_cents, a.status_class,
                                 a.as_of, a.facility, a.payer_group, a.name_key, i.worked_on,
                                 l.balance, l.last_posted, l.ins_paid
                          FROM ema_ar a LEFT JOIN ema_ar_items i ON i.item_key = a.item_key
                          LEFT JOIN ema_lines l ON l.link = a.link AND l.svc = a.svc AND l.cpt = a.cpt
                          WHERE lower(a.party) LIKE 'insur%'""")
    while True:
        rows = cur.fetchmany(CHUNK)
        if not rows:
            break
        for (fid_, row_no, cid, bill, lk, svc, cpt, cents, cls, as_of, fac, grp, nk, worked_on, bal, last, ins_paid) in rows:
            cents = cents or 0
            total["n"] += 1
            total["cents"] += cents
            if cents < 0:
                b = "credits"
            elif not cid:
                b = "unbilled"
            elif fac:
                b = "facility"
            elif bal is not None and bal <= 0 and last and as_of and last > as_of:
                b = "settled"
            elif cls in ("rejected", "not_sent"):
                b = "not_sent"
            elif cls == "denied":
                st = open_items.get((bill, svc, cpt)) or open_items.get((bill, svc, None)) or (ema_links.get(lk) if lk else None)
                if st == "appealed":
                    b = "denied_sent"
                elif st == "in_progress":
                    b = "denied_started"
                elif st == "open":
                    b = "denied_todo"
                elif worked_on:
                    b = "denied_worked"
                else:
                    b = "denied_no_item"
            elif cls in ("pending", "none", "answered"):
                if nk is not None and (nk, svc, cpt) in paid_keys and paid_keys[(nk, svc, cpt)] != lk:
                    b = "paid_elsewhere"
                elif cid in chase_ids or (lk and f"link:{lk}" in chase_ids):
                    b = "chase"
                else:
                    b = "waiting"
            else:
                b = "other"
            buckets[b]["n"] += 1
            buckets[b]["cents"] += cents
            by_row.append((fid_, row_no, b))
    not_in = conn.execute("""SELECT COUNT(*), COALESCE(SUM(l.balance), 0) FROM ema_lines l
                             WHERE COALESCE(l.balance, 0) > 0 AND (COALESCE(l.flags, 0) & 17) = 0 AND COALESCE(l.ins_charges, 0) > 0
                               AND COALESCE(l.status_class, '') NOT IN ('denied', 'void', 'paid', 'settled', 'gave_up')
                               AND NOT EXISTS (SELECT 1 FROM ema_ar a WHERE a.link = l.link AND a.svc = l.svc AND a.cpt = l.cpt)""").fetchone()
    fr = freshness(conn, today)
    out = {"as_of": fr["ar_as_of"], "total": total, "buckets": buckets, "labels": AR_BUCKET_LABELS,
           "adds_up": sum(v["cents"] for v in buckets.values()) == total["cents"] and sum(v["n"] for v in buckets.values()) == total["n"],
           "not_in_export": {"n": not_in[0], "cents": not_in[1],
                             "label": "Not in this export (no activity in 30 days, not denied), from Production"},
           "turnaround_groups": len(tat), "at": _now()}
    if save:
        _set_meta(conn, AR_ACCOUNTED_KEY, out)
        conn.execute("UPDATE ema_ar SET bucket = NULL WHERE bucket IS NOT NULL")
        conn.executemany("UPDATE ema_ar SET bucket = ? WHERE file_id = ? AND row_no = ?", [(b, f, r) for f, r, b in by_row])
        conn.commit()
    out["_rows"] = by_row
    return out


def _paid_elsewhere_keys(conn: sqlite3.Connection) -> dict:
    """(name key, date, code) -> the claim number insurance paid it under, for the A/R's insurance lines (another EMA
    claim of the same patient, date and code that insurance paid, never the ASC's facility claim)."""
    out: dict = {}
    conn.execute("DROP TABLE IF EXISTS temp.ec_arn")
    conn.execute("""CREATE TEMP TABLE ec_arn AS SELECT DISTINCT CAST(name_key AS INTEGER) AS nk, CAST(svc AS TEXT) AS svc,
                        CAST(cpt AS TEXT) AS cpt FROM ema_ar WHERE lower(party) LIKE 'insur%' AND name_key IS NOT NULL""")
    conn.execute("CREATE INDEX temp.ix_ec_arn ON ec_arn(nk, svc, cpt)")
    for nk, svc, cpt, lk in conn.execute("""SELECT l.name_key, l.svc, l.cpt, l.link FROM ema_lines l
            JOIN temp.ec_arn a ON a.nk = l.name_key AND a.svc = l.svc AND a.cpt = l.cpt
            WHERE COALESCE(l.ins_paid, 0) > 0 AND COALESCE(l.facility, 0) = 0"""):
        out[(nk, svc, cpt)] = lk
    _drop(conn, "ec_arn")
    return out


def _stored_findings(conn: sqlite3.Connection) -> list[dict]:
    if not _table(conn, "findings"):
        return []
    cols = _cols(conn, "findings")
    want = [c for c in ("finding_id", "signal", "category", "status", "stale", "patient_control_number", "service_date",
                        "procedure_code", "original_procedure_code", "billed_code", "line_key", "ema_link", "shortfall_cents",
                        "appeal_deadline", "written_off_cents", "written_off_when", "ema_worked_on") if c in cols]
    cur = conn.execute(f"SELECT {', '.join(want)} FROM findings WHERE COALESCE(stale, 0) = 0 AND status IN ('open','in_progress','appealed')")
    return [dict(zip(want, r)) for r in cur.fetchall()]


def ar_list(conn: sqlite3.Connection, bucket: str, page: int = 1, *, size: int = 100) -> dict:
    """/api/ema/ar?bucket=...: one page of the A/R rows in a W4 bucket: claim id, claim number, payer group, service date,
    code, balance, status, days since service, whether a note exists. No names. The rows come by the buckets detection
    stored (ema_ar.bucket), so the list holds what the W4 count it opens from counted, on the server and on the dashboard's
    copy alike; on the whole store, an A/R read since detection is bucketed afresh (never written). `pending`: rows of an
    A/R read since detection that the copy cannot bucket yet. Never writes."""
    if bucket not in AR_BUCKETS:
        raise ValueError("unknown bucket")
    _prepare(conn)
    page = max(1, int(page or 1))
    insurance = "lower(a.party) LIKE 'insur%'"
    has_col = "bucket" in _cols(conn, "ema_ar")
    unset = conn.execute(f"SELECT COUNT(*) FROM ema_ar a WHERE {insurance}" + (" AND a.bucket IS NULL" if has_col else "")).fetchone()[0]
    cols = "a.claim_id, a.link, a.payer_group, a.svc, a.cpt, a.exposure_cents, a.claim_status, a.as_of, a.has_note"
    order = "ORDER BY a.svc, a.claim_id, a.file_id, a.row_no LIMIT ? OFFSET ?"
    pending = 0
    if _full_store(conn) and unset:
        acc = ar_accounted(conn, save=False)
        keys = [(f, r) for f, r, b in acc.pop("_rows") if b == bucket]
        count, cents = len(keys), acc["buckets"][bucket]["cents"]
        _temp(conn, "ec_arl", ["file_id TEXT", "row_no INTEGER"], keys, ["file_id, row_no"])
        got = conn.execute(f"""SELECT {cols} FROM temp.ec_arl k JOIN ema_ar a ON a.file_id = k.file_id AND a.row_no = k.row_no
                               {order}""", (size, (page - 1) * size)).fetchall()
        _drop(conn, "ec_arl")
    elif has_col:
        pending = unset
        count, cents = conn.execute(f"SELECT COUNT(*), COALESCE(SUM(a.exposure_cents), 0) FROM ema_ar a WHERE {insurance} "
                                    "AND a.bucket = ?", (bucket,)).fetchone()
        got = conn.execute(f"SELECT {cols} FROM ema_ar a WHERE {insurance} AND a.bucket = ? {order}",
                           (bucket, size, (page - 1) * size)).fetchall()
    else:
        pending, count, cents, got = unset, 0, 0, []
    rows = [{"claim_id": cid, "link": lk, "payer_group": grp, "service_date": svc, "code": cpt, "balance_cents": c, "status": st,
             "days": _days(svc, as_of), "has_note": bool(note)} for cid, lk, grp, svc, cpt, c, st, as_of, note in got]
    return {"bucket": bucket, "label": AR_BUCKET_LABELS[bucket], "page": page, "size": size, "count": count, "cents": cents,
            "rows": rows, "pending": pending}


# ----------------------------------------------------------------------------------------- the reconcile summary
def reconcile_summary(conn: sqlite3.Connection, *, today: str | None = None, save: bool = True) -> dict:
    """Everything /api/ema/reconcile shows, in counts and dollars only: freshness and map coverage; C1 by month, cause and
    payer group (and what was posted since the remittances stopped); the C4 summary; C7 by payer group and reason; C8
    credits; C9 timely-filing write-offs; the G5 policy table counts; the W4 buckets; data health's remits_missing.
    Detection calls it with `save` on the whole store: it is written to meta ema:reconcile, with the cells c1_summary adds
    up (ema:c1_cells), for the dashboard's copy, which holds part of the store. A page calls it with save=False; on the
    copy it gives what detection stored and never writes."""
    _prepare(conn)
    if not _full_store(conn):
        return _meta(conn, RECONCILE_KEY, None) or {}
    fr = freshness(conn, today)
    c1 = c1_summary(conn)
    after = conn.execute("""SELECT COUNT(*), COALESCE(SUM(ins_paid), 0) FROM ema_checks WHERE cause = 'after_feed'""").fetchone()
    out = {"at": _now(), "freshness": {k: v for k, v in fr.items() if k not in ("boxes", "ar_years")},
           "map": _meta(conn, el.META_MAP_COVERAGE, None), "c1": c1,
           "since_feed_stopped": {"checks": after[0], "cents": after[1]},
           "c4": _meta(conn, UNPOSTED_KEY, None), "c7": _meta(conn, C7_KEY, None),
           "c8": credits(conn, today=today), "c9": timely_writeoffs(conn, today=today),
           "w4": _meta(conn, AR_ACCOUNTED_KEY, None), "unworked": _meta(conn, UNWORKED_KEY, None),
           "turnaround": (_meta(conn, TURNAROUND_KEY, {}) or {}).get("groups"),
           "posting_lag": {k: v for k, v in (_meta(conn, LAG_KEY, {}) or {}).items() if k in ("p95", "default_p95", "all")}}
    if _table(conn, "findings") and "ema_outcome" in _cols(conn, "findings"):
        pol: dict = {}
        for outcome, when, n, cents in conn.execute(
                """SELECT ema_outcome, COALESCE(written_off_when, ''), COUNT(*), COALESCE(SUM(shortfall_cents), 0) FROM findings
                   WHERE COALESCE(stale, 0) = 0 AND status IN ('open','in_progress','appealed') AND ema_outcome IS NOT NULL
                   GROUP BY 1, 2"""):
            pol.setdefault(outcome, {})[when or "-"] = {"n": n, "cents": cents}
        out["outcomes"] = pol
    out["remits_missing"] = _remits_missing(conn, fr)
    if save:
        _set_meta(conn, RECONCILE_KEY, out)
        _set_meta(conn, C1_CELLS_KEY, _c1_cells(conn))
        conn.commit()
    return out


# --------------------------------------------------------------------------------------------------- data health
def data_health(conn: sqlite3.Connection, *, today: str | None = None) -> list[dict]:
    """The EMA items of the Data tab's health list, in insights.data_health's shape ({key, ok, title, detail, who, ...}):
    ema_reports_missing, ema_ar_stale, ema_production_stale, ema_report_held, ema_columns, ema_map, ema_link_conflicts,
    remits_missing, credits, ema_status_words."""
    _prepare(conn)
    fr = freshness(conn, today)
    t = fr["today"]
    items: list[dict] = []
    have = {r[0]: r[1] for r in conn.execute("""SELECT report, COUNT(*) FROM ema_report_files
                                               WHERE status IN ('current','partly_replaced') GROUP BY report""")}
    missing = [n for r, n in (("ar_report", "A/R report"), ("production", "Production report")) if not have.get(r)]
    items.append({"key": "ema_reports_missing", "ok": not missing, "missing": missing,
                  "title": "EMA's A/R and Production reports are on file" if not missing else f"No {' or '.join(missing)} on file yet",
                  "detail": "" if not missing else "The checks against EMA need both reports, pulled every Monday.",
                  "who": "Billing lead: export the reports from EMA and put them in the Dropbox folder or on the Upload page."})
    for key, label, days in (("ema_ar_stale", "A/R report", fr["ar_days"]), ("ema_production_stale", "Production report", fr["production_days"])):
        if days is None:
            continue
        ok = days <= STALE_DAYS
        items.append({"key": key, "ok": ok, "days": days,
                      "title": f"The {label} is current" if ok else f"The {label} is {days} days old",
                      "detail": "" if ok else "Checks that rest on what EMA has not posted wait until a newer one arrives.",
                      "who": "Billing lead: pull a new one from EMA."})
    held = conn.execute("SELECT COUNT(*) FROM ema_report_files WHERE status='held'").fetchone()[0]
    items.append({"key": "ema_report_held", "ok": held == 0, "n": held,
                  "title": "No EMA report is held" if not held else f"{held} EMA {'report waits' if held == 1 else 'reports wait'} for a decision",
                  "detail": "" if not held else "A held report is read only when someone presses Apply (or Discard) on the Data tab.",
                  "who": "Billing lead: open the Data tab and decide."})
    need = {"production": ("claim status", "payment allowed amount", "primary payer", "secondary payer"),
            "ar_report": ("denial amount", "aging date", "claim action", "bill follow up date", "last billing note")}
    short_cols: list[str] = []
    for report, cols_json in conn.execute("""SELECT report, columns FROM ema_report_files WHERE status IN ('current','partly_replaced')
                                             ORDER BY as_of DESC"""):
        try:
            names = {er.norm(c) for c in json.loads(cols_json or "[]")}
        except ValueError:
            continue
        for n in need.get(report, ()):
            if n not in names and n not in short_cols:
                short_cols.append(n)
    items.append({"key": "ema_columns", "ok": not short_cols, "columns": short_cols,
                  "title": "EMA's reports carry every column the checks use" if not short_cols else
                           f"EMA's reports lack {len(short_cols)} column{'s' if len(short_cols) != 1 else ''} the checks use",
                  "detail": "" if not short_cols else "Missing: " + ", ".join(short_cols) + ".",
                  "who": "Billing lead: export the reports with every column."})
    cov = _meta(conn, el.META_MAP_COVERAGE, None) or {}
    if cov:
        share = cov.get("share")
        ok = share is None or share >= 0.90
        items.append({"key": "ema_map", "ok": ok, "share": share,
                      "title": f"{(share or 0):.0%} of the remittance bills Production covers are tied to their EMA claim",
                      "detail": "" if ok else "Under 90%: checks that need the tie (paid in EMA, written off) miss the rest.",
                      "who": "Practice administrator: tell RemitWatch's maintainer."})
        links, conflicts = cov.get("links") or 0, cov.get("conflicts") or 0
        share_c = conflicts / links if links else 0
        items.append({"key": "ema_link_conflicts", "ok": share_c <= 0.02, "share": round(share_c, 4), "n": conflicts,
                      "title": f"{conflicts:,} EMA claims tie to two remittance bills",
                      "detail": "" if share_c <= 0.02 else "Over 2%: some EMA claims are not used until the tie is clear.",
                      "who": "Practice administrator: tell RemitWatch's maintainer."})
    full = _full_store(conn)
    stored_rm = None if full else (_meta(conn, RECONCILE_KEY, {}) or {}).get("remits_missing")
    items.append(stored_rm or _remits_missing(conn, fr))
    cr = credits(conn, today=t)
    items.append({"key": "credits", "ok": cr["ok"], "medicare_primary_over60": cr["medicare_primary_over60"],
                  "other_over60": cr["other_over60"],
                  "title": "No credit balance needs a refund decision" if cr["ok"] else
                           (f"{cr['medicare_primary_over60']['n']} Medicare primary credit{'s' if cr['medicare_primary_over60']['n'] != 1 else ''} "
                            f"over 60 days ({_usd(cr['medicare_primary_over60']['cents'])})" if cr["medicare_primary_over60"]["n"]
                            else f"Credits over 60 days total {_usd(cr['other_over60']['cents'])}"),
                  "detail": "" if cr["ok"] else "Medicare expects an overpayment back within 60 days of finding it. A person decides each one.",
                  "who": "Billing lead with the compliance lead: review the credits list (Data tab, credits.csv)."})
    words = _meta(conn, er.META_UNKNOWN_STATUS, []) or []
    items.append({"key": "ema_status_words", "ok": not words, "words": words[:20],
                  "title": "Every EMA claim status is known" if not words else f"{len(words)} EMA claim status{'es' if len(words) != 1 else ''} RemitWatch does not know",
                  "detail": "" if not words else "Read with the older rules until they are added: " + ", ".join(words[:10]) + ".",
                  "who": "Practice administrator: tell RemitWatch's maintainer what each means."})
    return items


def _remits_missing(conn: sqlite3.Connection, fr: dict) -> dict:
    """Data health remits_missing: not ok when the last full month's checks with no remittance for a feed reason
    (feed_gap, no_era, no_era_va) exceed the larger of $5,000 and 2% of the matched checks."""
    newest = fr.get("newest_835")
    # the last full month the remittances reach: the newest 835's month when it is that month's last day, else the one before
    month = (_add((_add(newest, 1) or "")[:7] + "-01", -1) or "")[:7] if newest else None
    if not month:
        return {"key": "remits_missing", "ok": True, "title": "No remittances to compare yet", "detail": "", "who": ""}
    gap, matched = conn.execute("""SELECT COALESCE(SUM(CASE WHEN cause IN ('feed_gap','no_era','no_era_va') THEN ins_paid END), 0),
                                          COALESCE(SUM(CASE WHEN match IN ('exact','loose') THEN ins_paid END), 0)
                                   FROM ema_checks WHERE substr(first_posted, 1, 7) = ?""", (month,)).fetchone()
    limit = max(REMITS_MISSING_MIN, REMITS_MISSING_SHARE * (matched or 0))
    ok = (gap or 0) <= limit
    return {"key": "remits_missing", "ok": ok, "month": month, "cents": gap, "matched_cents": matched,
            "title": f"Payments without a remittance in {month}: {_usd(gap)}",
            "detail": "" if ok else "EMA posted these payments, and no 835 for them reached RemitWatch: the remittance or the payer's ERA enrollment is missing.",
            "who": "Billing lead, with TriZetto: send checks.csv (Data tab) and ask in writing for copies of the missing remittances that do not go to "
                   "ModMed, as EMA has posted these payments; enroll VA ERAs."}


def alert_candidates(conn: sqlite3.Connection, *, today: str | None = None) -> list[dict]:
    """Alerts for alerts.AlertEngine to raise: REMITS_MISSING (per payer group and posted month, when checks with a feed
    gap reach $2,000 on at least 2 checks) and EMA_STALE (either report more than 8 days old; it clears itself)."""
    _prepare(conn)
    fr = freshness(conn, today)
    out = []
    for grp, month, n, cents in conn.execute("""SELECT payer_group, substr(first_posted, 1, 7), COUNT(*), SUM(ins_paid) FROM ema_checks
                                               WHERE cause = 'feed_gap' GROUP BY 1, 2
                                               HAVING SUM(ins_paid) >= ? AND COUNT(*) >= ? ORDER BY 2, 1""",
                                            (ALERT_FEED_GAP_CENTS, ALERT_FEED_GAP_CHECKS)):
        out.append({"kind": "REMITS_MISSING", "severity": "high" if cents >= 5 * ALERT_FEED_GAP_CENTS else "medium",
                    "payer_group": grp, "key": ("REMITS_MISSING", grp, month), "n": n, "cents": cents,
                    "title": f"{grp}: {_usd(cents)} paid in {month} on {n} checks whose remittances never arrived",
                    "detail": "The check numbers follow this payer's own 835 series, so the remittances exist: ask TriZetto in writing for copies "
                              "that do not go to ModMed (checks.csv)."})
    for label, days in (("A/R report", fr["ar_days"]), ("Production report", fr["production_days"])):
        if days is not None and days > STALE_DAYS:
            out.append({"kind": "EMA_STALE", "severity": "medium", "payer_group": None, "key": ("EMA_STALE", label), "n": days,
                        "cents": None, "title": f"EMA's {label} is {days} days old",
                        "detail": "Pull a new one every Monday; checks that rest on an absence wait for it."})
    return out


# --------------------------------------------------------------------------------------------------- the claim view
def claim_block(conn: sqlite3.Connection, *, claim_id: str | None = None, bill: str | None = None, links: Sequence[int] = (),
                ledger: Any = None) -> dict:
    """The 'ema' block of /api/findings/{id} and /api/claims/view: the claim's EMA claim numbers, its A/R rows (with first
    seen and the worked marks), its lines (payments marked carried by an 835 or not), write-offs by reason, the balance,
    status and as_of, and on the server the ledger's postings (newest 500, no keys); on a serverless host a note that
    they are kept on the server. No names, initials or keys."""
    _prepare(conn)
    lks = {int(x) for x in links if x is not None}
    b = bill or _bill(claim_id)
    if claim_id:
        lks |= {r[0] for r in conn.execute("SELECT link FROM ema_claim_links WHERE claim_id=? AND link IS NOT NULL", (claim_id,))}
    if b:
        lks |= {r[0] for r in conn.execute("SELECT link FROM ema_link_map WHERE bill=? AND COALESCE(conflict, 0) = 0", (b,))}
    out: dict = {"links": sorted(lks), "claim_url": er.claim_url_template(conn), "ar": [], "lines": [], "writeoffs": [],
                 "statuses": {}, "postings": None, "postings_note": None}
    if not lks and not claim_id:
        return out
    q = ",".join("?" * len(lks)) or "NULL"
    ar_where = ([f"a.link IN ({q})"] if lks else []) + (["a.claim_id = ?"] if claim_id else [])
    for r in conn.execute(f"""SELECT a.claim_id, a.link, a.coverage, a.svc, a.cpt, a.exposure_cents, a.denial_cents, a.claim_status,
                                     a.status_class, a.as_of, a.follow_up, a.claim_action, a.has_note, a.payer_group,
                                     i.first_seen, i.worked_on, i.worked_how, i.note_changed
                              FROM ema_ar a LEFT JOIN ema_ar_items i ON i.item_key = a.item_key
                              WHERE {' OR '.join(ar_where)} ORDER BY a.svc, a.cpt""", sorted(lks) + ([claim_id] if claim_id else [])):
        out["ar"].append(dict(zip(("claim_id", "link", "coverage", "service_date", "code", "balance_cents", "denial_cents", "status",
                                   "status_class", "as_of", "follow_up", "claim_action", "has_note", "payer_group", "first_seen",
                                   "worked_on", "worked_how", "note_changed"), r)))
    if lks:
        for r in conn.execute(f"""SELECT link, svc, cpt, charges, ins_paid, ins_paid_no835, contractual, noncontractual, balance,
                                         status, status_class, action, as_of, facility, map_method
                                  FROM ema_lines WHERE link IN ({q}) ORDER BY svc, cpt""", sorted(lks)):
            out["lines"].append(dict(zip(("link", "service_date", "code", "charges_cents", "ins_paid_cents", "ins_paid_no835_cents",
                                          "contractual_cents", "noncontractual_cents", "balance_cents", "status", "status_class",
                                          "action", "as_of", "facility", "map_method"), r)))
        pays: dict[tuple, list] = defaultdict(list)
        for lk, svc, cpt, chk, posted, payer, cents, in835 in conn.execute(
                f"""SELECT link, svc, cpt, check_no, posted, payer, ins_paid, in_835 FROM ema_line_payments
                    WHERE link IN ({q}) ORDER BY posted""", sorted(lks)):
            pays[(lk, svc, cpt)].append({"posted": posted, "payer": payer, "cents": cents, "check_tail": _tail(chk),
                                         "remittance": "835" if in835 else "no 835"})
        for ln in out["lines"]:
            ln["payments"] = pays.get((ln["link"], ln["service_date"], ln["code"]), [])
        for r in conn.execute(f"""SELECT link, svc, cpt, grp, code, reason_class, payer, contractual, noncontractual, first_posted, last_posted
                                  FROM ema_line_reasons WHERE link IN ({q}) ORDER BY first_posted""", sorted(lks)):
            out["writeoffs"].append(dict(zip(("link", "service_date", "code", "group", "reason", "reason_class", "payer",
                                              "contractual_cents", "noncontractual_cents", "first_posted", "last_posted"), r)))
    out["statuses"] = {str(k): v for k, v in claim_statuses(conn, claim_ids=[claim_id] if claim_id else [], links=lks).items()}
    if ledger is not None and lks:
        out["postings"] = [{k: v for k, v in p.items() if k not in ("person", "name_key")} for p in el.ledger_postings(ledger, sorted(lks))]
    elif lks:
        out["postings_note"] = "EMA's postings are kept on the server; this site shows the summaries."
    return out
