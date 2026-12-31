"""
Results and ROI: what RemitWatch brings back, worked out by fixed rules, every figure with its rule and the exact list of
items behind it (unit R).

WHAT REMITWATCH CLAIMS: "Recovered through RemitWatch" is bucket (a) below and nothing else: money paid after a person's
  work in RemitWatch. The owner, 29 Nov 2026: "RemitWatch hasn't saved us any money because nothing has been worked on the
  platform yet." The Recovered tile, the Results headline, the return on cost, Today's Recovered and the weekly email all
  read (a). Money that came back with nobody working the item in RemitWatch ((b) and (c)) is shown as what came back after
  the flag, never as RemitWatch's.

THE MONEY AFTER THE FLAG (the lists "returned", by week, month, payer and reason; the scoreboard's "after flag"):
  Every dollar a payer paid on an item's line (or claim, for a claim-level item) after RemitWatch first flagged that item,
  plus the money RemitWatch found. Never money paid before the item was first flagged. One payment counts once: each
  payment record goes to the earliest-raised item that covers it and was flagged before it (items that share a record, the
  same line seen by two checks or a claim-level item and a line of the same claim, form one group for the lift and the
  outcomes). Beneath it, the split, strongest first:
    (a) after RemitWatch work: paid after a person's work in RemitWatch on an item that covers the payment's own record
        (its line, or the claim for a claim-level item: never work on another service of the claim) (a fax or appeal
        sent through RemitWatch, a corrected claim or appeal marked Sent, a call or portal check logged, a patient or
        second payer billed; bookkeeping, marking a payment posted in EMA, is never work that brings money: real_work)
        and inside that payer's answer time after the work (the 90th percentile from the archive, states.response_days,
        by the kind of work), from the payer the work was aimed at (an appeal, a call or a fix: the item's payer; a bill to
        a second payer, or any work on a second payer nobody billed: another payer, or the item's payer answering as the
        second payer, the owner's decision 3; _aimed_at, review E-1). When the work is on another item of the same
        service, the proof names that item;
    (b) missed by the practice's own systems, not worked in RemitWatch in time: money the practice's own systems missed,
        on the payment's own record (money from a payer other than the one that answered, on a service where no second
        payer had been billed; an 835 payment EMA never posted, then posted, always here whatever work came before it:
        the payer paid it before the flag and posting it is bookkeeping, review E-7; a claim that never left EMA, then
        sent and paid), with no work in RemitWatch inside the payer's answer time;
    (c) flagged, not worked in time: paid with no work recorded in RemitWatch inside the payer's answer time (none at
        all, or the payer paid after its answer time had passed). Shown on the page as money that came back with no work
        in RemitWatch inside the payer's answer time, never as RemitWatch's.
  A payment the payer later took back is no longer counted (a reversal pairs with the payment it reverses, by the bill's
  rules read again over the group, the same payer by name included): the payment counts where it was paid and the
  reversal takes it back, on the same item. Money the payer had paid before the flag and took back after it is
  subtracted (newest money first) and paid back first by any later payment; money counted after the flag that the payer
  took back on a later day is paid back next, in the group it was counted in (newest taken first); only what a payment
  brings beyond both is new money in its own group. So a reprocessing counts the same whether it comes on one remittance
  or two, and it never turns money the payer paid before anyone worked the item into money recovered by the work (review
  rv2-5); a reversal and a payment on the same day net on that day and leave nothing owed. A reversal of money no
  835 here shows paid takes back EMA's posting of that check when EMA posted it after the flag (the check then counts),
  and is otherwise taken as money paid before the flag. What is left over after that is shown as "taken back", never
  hidden. An EMA posting an 835 carries (the check match's own rule, _via835) is that 835's payment, never one of its
  own. A person's Paid mark counts only on an item whose line can bring money back, and only when no payment record of
  its group moved after its flag. An item whose bill the archive took keeps the money and work the last refresh saw.

THE QUALIFIER (the owner's decision of 2026-11-22, kept in the figures as money["anyway"]; the pages and the email no longer
show it since RemitWatch claims only (a)): Z is the share of unworked items, in the patterns and age bands of the worked
ones, that were paid; Y = Z x the dollars flagged on the items of bucket (c), at most bucket (c).

LIFT: the share of worked items that brought money against similar unworked items (payer group x code x reason, the same
age band since the flag), with the counts; the incremental dollars are the worked items' money less what the unworked
rate predicts. Under 20 cases on either side the page says "not enough cases yet".

Everything else on the Results tab (work done, outcomes of the open book, hours saved as an estimate, denials by month,
cost and ROI, spot checks) is described where it is worked out below. The daily run calls refresh() on the full store
(both hosts): it keeps a registry of every item RemitWatch ever flagged (results_items; an item that drops off the list
keeps its first-flag date, so money on it still counts), works out the figures into meta results:dashboard and the lists
behind them into meta results:lists, freezes each week's figures once they settle (results_snapshots) and the "before"
on its first run. The pages never work money out on a serverless host's dashboard copy: they read what the run stored.
Counts that rest only on the findings table (items by state, at risk in 14 days, given up without a decision) are counted
live on both hosts, with the same condition as the list they open.

This module writes only its own tables (results_items, results_snapshots, spot_checks) and meta keys under results:; on a
serverless host the page's own records (the owner's figures, the spot checks) live in the state folder under results/
and the run copies them in (merge_state). Money is integer cents, dates ISO strings; the clock is read only through
_today() and _now(), so tests drive it day by day.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import secrets
import sqlite3
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Iterable, Iterator, Sequence

from . import refunds, token_drug

VERSION = "5"                               # the attribution rules: every figure and snapshot records it (2: money
                                            # taken back and paid again, bookkeeping, every counted dollar, rv2; 3: the
                                            # owner's work out of lost to deadlines, on a line of its own, 1 Dec 2026; 4:
                                            # "I asked the payer" is work, an unposted payment's posting is never (a), the
                                            # other part of a service, the payer the work was aimed at, PLB recoupments
                                            # taken back, review E-1, E-2, E-5, E-6, E-7; 5: a loss dated once, on the day
                                            # the run first saw the item closed (_closing_day), and withdrawn when the item
                                            # comes back to Work now, review E-4 and the lost-ahead follow-ups; an Undo's
                                            # lines are no work: Mark billed's line goes with its Sent, and a report put
                                            # back on the list is no work, release brief of 4 Dec, (a) and (b); a loss
                                            # whose week froze without it counts on the day of the run that first counted
                                            # it after (_frozen_rule), review rvE4-1 and rvE4-2)
DASH_KEY = "results:dashboard"              # meta: the figures the run worked out
MONTHS_SHOWN = 24                           # the return on cost's months on the page (every month counts in its totals)
LISTS_KEY = "results:lists"                 # meta: the items behind each figure (counts equal lists)
SETTINGS_KEY = "results:settings"           # meta: the owner's minutes and costs, with their history
BASELINE_KEY = "results:baseline"           # meta: the "before", frozen on the first run
CLINICIAN_KEY = "results:denials_clinician"  # meta: denial rates by clinician (owner only)
DENIALS_KEY = "results:denials_cache"       # meta: denial rates, worked out again only when the 835s change
SALT_KEY = "results:salt"                   # meta: the spot checks' random seed (no secret: it only spreads the picks)
STATE_SETTINGS = "results/settings.json"    # serverless: the owner's figures as the page saved them
STATE_SPOT = "results/spot_checks_{year}.json"   # serverless: each day's picks and the answers

RETURN_CATEGORIES = ("denial", "bundling", "downcoding", "underpayment")    # items whose line can bring money back
REGISTER_CATEGORIES = RETURN_CATEGORIES + ("fees", "refund")               # items the registry keeps
# a clinician's rate gap (category 'contract') stands for claims with filing windows like a routine-rate review, and expires
# when the last closes (states.WINDOWED_CONTRACT): the registry keeps it too, so its dollars are counted lost to the deadline.
# It brings no money of its own back (not returnable), so no other figure counts it
REGISTER_SIGNALS = ("PROVIDER_RATE_GAP",)
# items that stand for claims, each with its own filing window: lost to the deadline claim by claim (_lost_of)
WINDOWED_SIGNALS = ("SECOND_RATE", "PROVIDER_RATE_GAP")
STATE_CATEGORIES = ("downcoding", "bundling", "denial", "underpayment", "fees", "contract")   # = api.MONEY_CATEGORIES
FOUND_SIGNALS = ("SECONDARY_NOT_BILLED", "REMIT_NOT_POSTED", "NOT_SENT")
OPEN_STATES = ("work_now", "waiting")
BOOK_STATES = OPEN_STATES + ("cant_check",)     # an item in one of these joins the open book (it was still unresolved)
CLOSED_STATES = ("done", "accepted", "expired")
GIVEN_UP_FROM = "2025-01-01"                # written off on service from this day on (the owner's "2025+")
# The owner's decision of 29 Nov 2026 ("Make sure the scoreboard already accounts for what was worked and what was given up
# this year. Starting Jan 1. Then it should continue from there."): the scoreboard's weeks start with the week holding this
# day and go on from there, every week, with no cap and no reset at a new year. A figure counts only days from this day on
# (the first row, the week of Monday Dec 29, 2025, holds Jan 1 to Jan 4). One constant: every page, list and email reads it.
SCOREBOARD_FROM = "2026-01-01"
SINCE_LABEL = "Since Jan 1, 2026"
# what each of the scoreboard's columns counts, the words on hover and in the docs (year_figures is the one rule)
YEAR_BASIS = {
    "worked": ("Items a person worked that week, each once: a status a person set or work recorded in RemitWatch, a fax that "
               "went out, and the work and decisions EMA shows with a date (claim actions, A/R billing notes, a follow-up date "
               "on the day it was set, a bill sent again). EMA's A/R keeps only the newest note of a line, so work between two "
               "pulls can be missed: this is the least that was done, never more."),
    "back": ("Money paid on denied or short-paid lines after the denial or short payment: what came after RemitWatch flagged "
             "the item (the money returned at the top of Results) and the payment that closed an item that RemitWatch's "
             "money after the flag does not hold (paid before the flag, or paid before it and posted after it). Each payment "
             "counts in one week only, never twice."),
    "returned": ("The part of it that came after RemitWatch flagged the item: the money returned at the top of Results, the "
                 "return on RemitWatch, which never counts money paid before RemitWatch flagged an item."),
    "lost": ("Items whose last window to appeal or correct closed that week with the money still owed and no person's decision "
             "made before it closed (denied and short-paid lines and refunds), at their dollars short, each line once, never "
             "more than the item was ever short less what EMA wrote off on it (counted as given up) and what came back on it. "
             "An item a person let go, sent or marked done before its window closed, or that an owner-approved policy "
             "accepts, is never lost; a decision made after the window closed does not take the loss back. A loss is dated "
             "once, on the day RemitWatch first saw the item closed: its last window's day when that had passed, else the day "
             "of that run, or the day RemitWatch first flagged it if it was already closed then (the rules can close an item "
             "before its own last day: the claim went to another payer, whose window to dispute its answer closed). That day "
             "never changes, and it is never in a week still to come. A week's figures never change once frozen: a loss its "
             "week did not count when it froze (the item was paid then and the payment was taken back, it was sent in time "
             "and marked Started later, or a person let it go after its window closed) counts instead on the day of the run "
             "that first counted it after, and keeps that day. An item that comes back to Work now is no longer lost, "
             "unless a frozen week counts its loss: then it is left out until it closes again, and the frozen week keeps "
             "it. The owner's work (a contract question, a payment vendor's fees) is not counted here: what its windows "
             "took is on the owner's own line."),
    "given_up": ("What EMA wrote off that week at posting on items no person decided and no owner-approved policy covers "
                 "(service from 2025 on)."),
}
YEAR_COLUMNS = ("worked", "back", "lost", "given_up")
# owner_lost: the owner's work (detect.OWNER_WORK_SIGNALS) whose windows closed, which the scoreboard says on the owner's own
# line and never in its lost to deadlines (year_figures)
YEAR_KEY_RE = re.compile(r"(worked|back|lost|given_up|returned|owner_lost):(?:(week|week_now):(\d{4}-\d{2}-\d{2})|since)")
AT_RISK_DAYS = 14
SETTLE_DAYS = 14                            # a week's money figures freeze this long after the week ends
MIN_RATE_N = 20                             # fewer cases than this on either side: "not enough cases yet"
MIN_STRATUM = 5                             # a pattern's unworked rate needs this many cases, else a wider pattern
SAME_PAYMENT_DAYS = 45                      # an EMA posting of an 835's amount within this many days is that payment
FACTS_CHUNK = 800                           # items per states.facts_of call (bounds the memory of one call)
SPOT_PER_DAY = 5
SPOT_STRATA = (("work_now", 2), ("waiting", 1), ("done", 1), ("closed_auto", 1))
SPOT_RECENT_DAYS = 30                       # "recently closed": closed automatically within this many days
SPOT_REPEAT_DAYS = 90                       # an item checked within this many days is not picked again
SPOT_ANSWERS = ("agree", "disagree")
SPOT_REASONS = {"already_worked": "Already worked", "already_paid": "Already paid", "not_paid": "Not paid",
                "wrong_amount": "Wrong amount", "wrong_deadline": "Wrong deadline", "other": "Other"}
STRATUM_LABELS = {"work_now": "Work now", "waiting": "Waiting", "done": "Done", "closed_auto": "Closed by RemitWatch"}
STATE_LABELS = {"work_now": "Work now", "waiting": "Waiting", "done": "Done", "accepted": "Accepted", "expired": "Expired",
                "cant_check": "Can't be checked"}
AGE_BANDS = ((30, "0 to 30 days"), (90, "31 to 90 days"), (180, "91 to 180 days"), (None, "over 180 days"))
BUCKETS = ("a", "b", "c")
# what each counted dollar carries into the figures split by it (results._by_event, the gaps from work to money)
MONEY_EVENT_KEYS = ("date", "bucket", "counted_cents", "work_kind", "work_who", "work_date", "restored", "paid_on", "older_build")
BUCKET_LABELS = {"a": "After work in RemitWatch", "b": "Missed by your systems, not worked in time", "c": "Flagged, not worked in time"}
# money the payer took back and paid again counts in the weaker of the two payments' groups (review rv3-money-1): RemitWatch's
# own (a) only when both were, and money your systems missed (b) before money that came with nothing found (c)
STRENGTH = {"a": 3, "b": 2, "c": 1}
# what a money record carries only while it is matched (attribute's settle): never kept in an item's events. 'role': the role
# the payer paid in, 'primary' or 'secondary' (_payment_role), which only says whose money the work was aimed at (_aimed_at)
MATCH_KEYS = ("id", "covers", "reverses", "before_flag", "read", "role")

# What counts as a person's work on an item in RemitWatch, and how long the payer is given to answer each kind
# (states.response_days: the payer's 90th percentile from the archive, at least its appeal decision time for an appeal)
WORK_KINDS = {"fax": "Fax or appeal sent through RemitWatch", "sent": "Corrected claim or appeal marked sent",
              "call": "Call or portal check logged", "posted": "Payment marked posted", "billed": "Patient or second payer billed",
              "fix": "Fix recorded (credentialing, authorization, coding)"}
# 'asked': the route card's "I asked the payer" (api.EVENT_KINDS), a claim status call or portal check a person made and
# logged in RemitWatch: the owner's decision 1 counts a logged call or portal check as work (review E-5, G-3)
EVENT_WORK = {"sent": "sent", "resubmitted": "sent", "corrected": "sent", "appeal": "sent", "mark_sent": "sent",
              "call": "call", "portal": "call", "outcome": "call", "log_outcome": "call", "asked": "call",
              "posted": "posted", "mark_posted": "posted", "billed": "billed", "mark_billed": "billed", "fix": "fix"}
WORK_PHRASES = {"fax": "fax sent through RemitWatch", "sent": "claim or appeal marked Sent", "call": "call or portal check",
                "posted": "payment marked posted", "billed": "billing of the patient or second payer", "fix": "fix recorded"}
WAIT_OF = {"fax": "fax", "sent": "sent", "call": "call", "posted": "call", "billed": "secondary", "fix": "corrected"}
SYSTEM_ACTORS = frozenset({"system", "hide rule", "packets", "fax", "remitwatch"})
# a fix noted on an item (a note on a pattern item that says what was fixed): the marker on the denial-rate chart
FIX_RE = re.compile(r"\b(credential\w*|enrol\w*|re-?enrol\w*|authori[sz]\w*|prior auth|retro-?auth|coding|modifier|"
                    r"fixed|fix(es)? (made|in place|applied)|front desk (told|trained))\b", re.I)
FIX_KINDS = (("credentialing", re.compile(r"credential|enrol", re.I)), ("authorization", re.compile(r"auth", re.I)),
             ("coding", re.compile(r"coding|modifier", re.I)))

DEFAULT_SETTINGS = {
    # minutes a person would spend by hand on each task RemitWatch did (the owner edits each; the history keeps them)
    "minutes": {"investigate": 12, "packet": 20, "fax": 10, "duplicate": 5},
    # monthly costs in dollars, and the cost of one fax page and one AI call
    "costs": {"hosting_month": 0.0, "other_month": 0.0, "fax_page": 0.0, "ai_call": 0.0},
}
MINUTE_LABELS = {"investigate": "Items RemitWatch proved settled or closed by itself (minutes to investigate one by hand)",
                 "packet": "Appeal packets built (minutes saved per packet)",
                 "fax": "Faxes sent and followed up by RemitWatch (minutes saved per fax)",
                 "duplicate": "Repeat listings folded into one item (minutes saved per item)"}
COST_LABELS = {"hosting_month": "Hosting per month", "other_month": "Other costs per month", "fax_page": "Cost of one fax page",
               "ai_call": "Cost of one AI call"}
MINUTE_SHORT = {"investigate": "The minutes to investigate one item by hand", "packet": "The minutes saved per appeal packet",
                "fax": "The minutes saved per fax", "duplicate": "The minutes saved per repeat listing"}
SETTINGS_HISTORY = 100

FINDING_FIELDS = ("finding_id", "signal", "category", "status", "stale", "line_key", "claim_key", "transaction_key",
                  "patient_control_number", "service_date", "payment_date", "procedure_code", "original_procedure_code",
                  "billed_code", "ema_link", "payer_group", "payer_kind", "carc", "shortfall_cents", "expected_cents", "first_seen",
                  "work_state", "appeal_deadline", "legal_deadline", "evidence", "auto_note", "recovered_cents", "recovered_date",
                  "status_changed_at", "state_basis", "ema_outcome", "written_off_cents", "written_off_on", "notes", "state_rule",
                  # the last day any window stays open (_deadline_of dates a loss by it, as every page and the scoreboard do)
                  "closes_on")
# the rules of a done state that bring or prove no money: a person's Done (nothing recovered, the owner's decision 2) and an
# item no longer listed (stale). An item lost to its deadline that turns done by one of these stays lost (_lost)
DONE_NO_MONEY = ("person_done", "stale")
ITEM_KEYS = ("finding_id", "signal", "category", "status", "line_key", "claim_key", "transaction_key", "patient_control_number",
             "service_date", "payment_date", "procedure_code", "original_procedure_code", "billed_code", "ema_link", "payer_group",
             "payer_kind", "carc")
EVIDENCE_KEYS = ("unpaid", "lines", "codes", "ema_link", "ema_links")
# a routine-rate review (one item for many claims): a recovery on any of its claims counts for it (fix wave F2). The registry
# keeps every claim the review ever listed (its item's 'ever': [claim id, date of service, code, line key]), so a claim the
# payer repaid, which leaves the review for it, keeps counting
PATTERN_SIGNALS = ("SECOND_RATE", "OLD_FEE_SCHEDULE")

SCHEMA = """
CREATE TABLE IF NOT EXISTS results_items (
    finding_id TEXT PRIMARY KEY, first_flagged TEXT, last_seen TEXT, gone_on TEXT, ever_open TEXT,
    signal TEXT, category TEXT, payer_group TEXT, payer_kind TEXT, procedure_code TEXT, carc TEXT, service_date TEXT,
    flagged_cents INTEGER, shortfall_cents INTEGER, last_state TEXT, last_status TEXT,
    expired_on TEXT, lost_on TEXT, lost_cents INTEGER, flag_info TEXT, item TEXT);
CREATE TABLE IF NOT EXISTS results_snapshots (week TEXT PRIMARY KEY, at TEXT, final INTEGER DEFAULT 0, version TEXT, data TEXT);
CREATE TABLE IF NOT EXISTS results_money (finding_id TEXT PRIMARY KEY, at TEXT, data TEXT);
CREATE TABLE IF NOT EXISTS spot_checks (
    day TEXT, finding_id TEXT, stratum TEXT, picked_at TEXT, state TEXT, signal TEXT, payer_group TEXT, cents INTEGER,
    basis TEXT, answer TEXT, reason TEXT, note TEXT, who TEXT, answered_at TEXT, PRIMARY KEY (day, finding_id));
"""


class ResultsError(ValueError):
    """A request the Results figures refuse, in words a person can act on (the route answers it with a 4xx)."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.message, self.status = message, status


# --------------------------------------------------------------------------------------------------------- helpers
def _today(today: Any = None) -> str:
    """The day the figures are for: the run's day when it passes one, else the practice's (runtime.practice_today), the
    day every list counts its windows from; never UTC's, a day ahead of a US practice each evening. The one place the
    clock is read for a date."""
    if today:
        return str(today)[:10]
    from .runtime import practice_today
    return practice_today()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _d(iso: Any) -> date | None:
    """A stored day as written, or the practice's date of a stored moment (an item first flagged, a packet built, a fax at
    9:30 PM Eastern: that day, as the states and work_of date them, never UTC's next): every day count and week here."""
    if iso is None:
        return None
    s = str(iso)
    try:
        if len(s) > 10:
            from .runtime import practice_date
            s = practice_date(s)
        return date.fromisoformat(s[:10])
    except (TypeError, ValueError):
        return None


def _days(a: Any, b: Any) -> int | None:
    x, y = _d(a), _d(b)
    return (y - x).days if x and y else None


def _add(iso: Any, n: int) -> str | None:
    x = _d(iso)
    return (x + timedelta(days=n)).isoformat() if x else None


def _near(a: Any, b: Any, days: int) -> bool:
    """Whether two dates are at most `days` apart (the same day included); False when either is missing."""
    g = _days(a, b)
    return g is not None and abs(g) <= days


def week_of(iso: Any) -> str | None:
    """The Monday of an ISO date's week."""
    x = _d(iso)
    return (x - timedelta(days=x.weekday())).isoformat() if x else None


def usd(cents: Any) -> str:
    c = int(cents or 0)
    return f"-${abs(c) / 100:,.2f}" if c < 0 else f"${c / 100:,.2f}"


def _table(conn: sqlite3.Connection, name: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def _cols(conn: sqlite3.Connection, table: str) -> set[str]:
    try:
        return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
    except sqlite3.Error:
        return set()


def _meta(conn: sqlite3.Connection, key: str, default: Any = None) -> Any:
    if not _table(conn, "meta"):
        return default
    r = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    if not r or r[0] is None:
        return default
    try:
        return json.loads(r[0])
    except ValueError:
        return default


def _set_meta(conn: sqlite3.Connection, key: str, value: Any) -> None:
    conn.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")
    conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (key, json.dumps(value, separators=(",", ":"), default=str)))


def _json(raw: Any) -> dict:
    if isinstance(raw, dict):
        return raw
    try:
        out = json.loads(raw) if raw else {}
    except (TypeError, ValueError):
        return {}
    return out if isinstance(out, dict) else {}


def _chunks(seq: Sequence, n: int = 500):
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


def _temp_ids(conn: sqlite3.Connection, name: str, ids: Iterable[str]) -> None:
    conn.execute(f"DROP TABLE IF EXISTS temp.{name}")
    conn.execute(f"CREATE TEMP TABLE {name} (id TEXT PRIMARY KEY)")
    conn.executemany(f"INSERT OR IGNORE INTO temp.{name} VALUES (?)", [(x,) for x in ids])


def _drop(conn: sqlite3.Connection, *names: str) -> None:
    for n in names:
        conn.execute(f"DROP TABLE IF EXISTS temp.{n}")


FINDINGS_NEEDED = frozenset({"finding_id", "signal", "category", "status", "stale", "first_seen", "payer_group", "payer_kind",
                             "procedure_code", "shortfall_cents", "evidence", "work_state", "state_basis", "appeal_deadline",
                             "auto_note", "recovered_cents", "recovered_date", "status_changed_at", "written_off_cents"})


def _fx(conn: sqlite3.Connection) -> bool:
    """Whether the findings table is there with the columns the figures read (a store the analysis has brought up to the
    current schema). Without them every figure is empty, never an error."""
    return _table(conn, "findings") and FINDINGS_NEEDED <= _cols(conn, "findings")


def _pct(k: int, n: int) -> float | None:
    return round(k / n, 4) if n else None


def _median(vals: list) -> float | None:
    v = sorted(x for x in vals if x is not None)
    if not v:
        return None
    m = len(v) // 2
    return float(v[m]) if len(v) % 2 else (v[m - 1] + v[m]) / 2


def _labels() -> dict:
    try:
        from .insights import SHORT_LABELS
        return SHORT_LABELS
    except ImportError:         # a build without the labels still shows the signal's own name
        return {}


def ensure_schema(conn: sqlite3.Connection) -> None:
    """This module's own tables, made where missing (safe on every call)."""
    conn.executescript(SCHEMA)


# ---------------------------------------------------------------------------------------------------- the settings
def _clean_settings(raw: Any) -> dict:
    """The owner's figures with every value checked: minutes 0 to 600, dollars 0 to 1,000,000, anything else back to its
    default. Unknown keys are dropped."""
    out = json.loads(json.dumps(DEFAULT_SETTINGS))
    src = raw if isinstance(raw, dict) else {}
    for group, lo, hi in (("minutes", 0, 600), ("costs", 0, 1_000_000)):
        got = src.get(group) if isinstance(src.get(group), dict) else {}
        for k in out[group]:
            v = got.get(k)
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)) or not lo <= float(v) <= hi:
                continue
            out[group][k] = round(float(v), 4) if group == "costs" else round(float(v), 2)
    return out


def settings_problem(values: Any) -> str | None:
    """Why figures sent by the page cannot be saved, in plain words, or None."""
    if not isinstance(values, dict):
        return "Send the figures as an object."
    for group, lo, hi, unit in (("minutes", 0, 600, "minutes"), ("costs", 0, 1_000_000, "dollars")):
        got = values.get(group)
        if got is None:
            continue
        if not isinstance(got, dict):
            return f"The {group} must be a list of named figures."
        names = MINUTE_SHORT if group == "minutes" else COST_LABELS
        for k, v in got.items():
            if k not in DEFAULT_SETTINGS[group]:
                return "There is no such figure on this page: read the page again."
            what = names.get(k, k)
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)):
                return f"{what} must be a number."
            if not lo <= float(v) <= hi:
                return (f"{what} must be between {lo} and {hi:,} minutes." if unit == "minutes"
                        else f"{what} must be between $0 and ${hi:,}.")
    return None


def settings_record(raw: Any) -> dict:
    """{'values', 'history', 'version'}: the saved figures (defaults where none were saved), every earlier version (who,
    when, the values in force), and a version string a save names to refuse a stale one."""
    rec = raw if isinstance(raw, dict) else {}
    values = _clean_settings(rec.get("values"))
    hist = [h for h in (rec.get("history") or []) if isinstance(h, dict)][-SETTINGS_HISTORY:]
    version = hashlib.sha256(json.dumps(rec.get("values") or {}, sort_keys=True).encode()).hexdigest()[:16] if rec.get("values") else ""
    return {"values": values, "history": hist, "version": version, "at": rec.get("at"), "by": rec.get("by"),
            "saved": bool(rec.get("values"))}


def _apply_settings(rec: dict, values: dict, who: str, at: str) -> dict:
    merged = _clean_settings({g: dict((rec.get("values") or {}).get(g) or {}, **(values.get(g) or {})) for g in ("minutes", "costs")})
    hist = [h for h in (rec.get("history") or []) if isinstance(h, dict)]
    hist.append({"at": at, "by": who, "values": merged})
    return {"values": merged, "history": hist[-SETTINGS_HISTORY:], "at": at, "by": who}


def read_settings(conn: sqlite3.Connection | None = None, state: Any = None, files: Any = None) -> dict:
    """The owner's figures: on a serverless host the state folder's copy first (what the page saved last), else what the
    run copied into meta, else the defaults. files: the page load's reader (StateFiles), so the file is read once."""
    if state is not None:
        if files is not None:
            got = files.read(STATE_SETTINGS)
            if got:
                return settings_record(got)
        else:
            raw = state.get(STATE_SETTINGS)
            if raw:
                return settings_record(_json(raw.decode() if isinstance(raw, bytes) else raw))
    return settings_record(_meta(conn, SETTINGS_KEY, {}) if conn is not None else {})


def save_settings(values: dict, *, who: str, base_version: str | None, conn: sqlite3.Connection | None = None,
                  state: Any = None) -> dict:
    """Save the owner's figures (a server's store, or a serverless host's state folder), refusing a save made from an older
    version than the one now saved (ResultsError 409, the page reads them again). Returns the new record."""
    problem = settings_problem(values)
    if problem:
        raise ResultsError(problem)
    who = (str(who or "").strip() or "someone")[:80]
    at = _now()
    if state is not None:
        from .state import Conflict
        meta = state.meta(STATE_SETTINGS)
        raw = state.get(STATE_SETTINGS) if meta else None
        cur = _json(raw.decode() if isinstance(raw, bytes) else raw) if raw else {}
        if (base_version or "") != settings_record(cur)["version"]:
            raise ResultsError("These figures were changed in another window since this one read them. Read them again and save once more.", 409)
        new = _apply_settings(cur, values, who, at)
        blob = json.dumps(new, separators=(",", ":")).encode()
        try:
            state.put(STATE_SETTINGS, blob, mode="update", rev=meta["rev"]) if meta else state.put(STATE_SETTINGS, blob, mode="add")
        except Conflict:
            raise ResultsError("These figures were changed in another window since this one read them. Read them again and save once more.", 409)
        return settings_record(new)
    conn.execute("BEGIN IMMEDIATE")
    try:
        cur = _meta(conn, SETTINGS_KEY, {}) or {}
        if (base_version or "") != settings_record(cur)["version"]:
            raise ResultsError("These figures were changed in another window since this one read them. Read them again and save once more.", 409)
        new = _apply_settings(cur, values, who, at)
        _set_meta(conn, SETTINGS_KEY, new)
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    return settings_record(new)


# ------------------------------------------------------------------------------------------------- the registry
def _deadline_of(f: dict) -> str | None:
    """The last day an item could still be worked: its last window (closes_on, states.last_window) or the payer's own limit
    when later than the safe date."""
    vals = [str(v)[:10] for v in (f.get("appeal_deadline"), f.get("legal_deadline"), f.get("closes_on")) if v]
    return max(vals) if vals else None


def _lost_day(f: dict, today: str) -> str:
    """The day an item's last window closed, as a run that sees it closed reads it: its own last day (_deadline_of) when
    that has passed, else the run's own day. The rules can close an item before its own last day (states C60: the claim
    went to another payer, which answered, and that payer's window to dispute the answer closed): its loss is never dated
    in a week still to come."""
    d = _deadline_of(f)
    return d if d and d < today else today


def _registry_lost_on(r: dict) -> Any:
    """The day of a registry row's loss (one loss; a review that expired twice has its parts, _lost_parts_of): the day
    this build gave it when a frozen week or the day it was moved to decided it (flag_info 'lost_moved'), else lost_on,
    never after the day the run saw the item close (expired_on): a row a build before this one stored on the item's own
    later last day reads as the day the run saw it close."""
    fi = r.get("flag_info")
    fi = fi if isinstance(fi, dict) else _json(fi)
    if fi.get("lost_moved"):
        return fi["lost_moved"]
    lo, ex = r.get("lost_on"), r.get("expired_on")
    if lo and ex and str(lo)[:10] > str(ex)[:10]:
        return ex
    return lo or ex


def _closed_day(f: dict, today: str, first: str | None) -> str:
    """The day a run first saw an item closed (YEAR_BASIS['lost']): its last window's day when that had passed (_lost_day),
    else the run's day, or, for an item already closed when RemitWatch first flagged it, that first flag (`first`; never a
    day before SCOREBOARD_FROM, which would drop a loss of this year from every week). Recorded once (flag_info 'closed_on'
    for an item no run saw leave Work now): the day a person's decision is weighed against (one made after it takes no loss
    back), whatever week the loss is counted in (_frozen_rule)."""
    own = _deadline_of(f)
    day = _lost_day(f, today)
    if day == today and (not own or own > today) and first and SCOREBOARD_FROM <= first <= today:
        day = first
    return day


def _closing_day(f: dict, today: str, first: str | None, frozen: set, held: str | None = None) -> str:
    """The day of a loss the registry counts as the run sees the item close (_closed_day), recorded once as its lost_on.
    A loss is never added to a week whose figures were already frozen without it (`frozen`): it is the run's day then. An
    item a frozen week already counts lost (`held`: that week, as a build before this one froze it) keeps a day in it.
    year_figures reads every loss by the same rule (_frozen_rule)."""
    own = _deadline_of(f)
    if held:
        return own if own and week_of(own) == held else held
    day = _closed_day(f, today, first)
    return today if week_of(day) in frozen else day


def _frozen(conn: sqlite3.Connection, today: str) -> tuple[set, dict[str, str], set]:
    """The weeks whose figures are frozen (results_snapshots, from the week of RemitWatch's first run on: a week before it
    is worked out from the files each time it is read), the items a frozen week counts lost, {finding id: the first such
    week}, and the frozen weeks that hold the scoreboard's own columns (a week frozen before the scoreboard kept them holds
    the registry's losses alone): a loss is never added to a frozen week, nor moved out of one."""
    if not _table(conn, "results_snapshots"):
        return set(), {}, set()
    weeks: set = set()
    year_weeks: set = set()
    held: dict[str, str] = {}
    for w, year_lost, lost in conn.execute(
            """SELECT week, CASE WHEN json_valid(data) THEN json_extract(data, '$.lists.year.lost') END,
                      CASE WHEN json_valid(data) THEN json_extract(data, '$.lists.lost') END
               FROM results_snapshots WHERE final=1 AND week >= ? ORDER BY week""", (week_of(first_run_day(conn, today)),)):
        weeks.add(w)
        if year_lost is not None:
            year_weeks.add(w)
        try:
            rows = json.loads(year_lost if year_lost is not None else (lost or "[]"))
        except (TypeError, ValueError):
            rows = []
        for x in rows if isinstance(rows, list) else ():
            if isinstance(x, list) and x and int(x[1] if len(x) > 1 and isinstance(x[1], (int, float)) else 0) > 0:
                held.setdefault(str(x[0]), w)
    return weeks, held, year_weeks


def _pattern_refs(signal: Any, code: Any, ev: dict, left: bool = True) -> list[list]:
    """The claims a routine-rate review names, [claim id, date of service, code, line key or None]: those it lists
    ('claims', their lines in 'line_keys'; a repricing request's claims carry their own code), and with `left` those that
    left it because the payer took them back or repaid them ('left'; a repricing request's 'repriced' and 'taken_back')."""
    def rows(k: str) -> list:
        v = ev.get(k)
        return [c for c in v if isinstance(c, list) and len(c) >= 2 and c[0]] if isinstance(v, list) else []
    keys = ev.get("line_keys") if isinstance(ev.get("line_keys"), list) else []
    claims = ev.get("claims") if isinstance(ev.get("claims"), list) else []
    old = signal == "OLD_FEE_SCHEDULE"
    out = [[c[0], c[1], c[2] if old and len(c) > 2 else code, keys[i] if i < len(keys) else None]
           for i, c in enumerate(claims) if isinstance(c, list) and len(c) >= 2 and c[0]]
    if left:
        out += [[c[0], c[1], code, c[4] if len(c) > 4 else None] for c in rows("left")]
        out += [[c[0], c[1], c[2], c[at] if len(c) > at else None] for k, at in (("repriced", 6), ("taken_back", 4))
                for c in rows(k) if len(c) > 2]
    return out


def _pattern_ever(f: dict, ev: dict, prev: Any) -> list[list]:
    """Every claim a routine-rate review listed: this run's and those the registry kept from earlier runs (`prev`, the
    review's registered item). On the review's first registration (or its first by this code) the claims that had left it
    are taken in too; after that, a claim that came and went between two runs, never listed, is not."""
    old = _json(_json(prev).get("evidence")).get("ever") if prev else None
    have: dict[tuple, list] = {}
    for c in old if isinstance(old, list) else []:
        if isinstance(c, list) and len(c) >= 3 and c[0]:
            have[(c[0], c[1], c[2])] = [c[0], c[1], c[2], c[3] if len(c) > 3 else None]
    for c in _pattern_refs(f.get("signal"), f.get("procedure_code"), ev, left=not isinstance(old, list)):
        k = (c[0], c[1], c[2])
        if k not in have:
            have[k] = c
        elif c[3] and not have[k][3]:
            have[k][3] = c[3]
    return sorted(have.values(), key=lambda c: (str(c[1] or ""), str(c[0] or ""), str(c[2] or "")))


def _item_json(f: dict, prev: Any = None) -> str:
    """What states.facts_of needs to find an item's payments again after it drops off the list (no names). A routine-rate
    review keeps every claim it ever listed (`prev`: its item as the registry holds it)."""
    out = {k: f.get(k) for k in ITEM_KEYS if f.get(k) not in (None, "")}
    ev = _json(f.get("evidence"))
    sub = {k: ev[k] for k in EVIDENCE_KEYS if k in ev}
    if f.get("signal") in PATTERN_SIGNALS:
        sub["ever"] = _pattern_ever(f, ev, prev)
    if sub:
        out["evidence"] = json.dumps(sub, separators=(",", ":"), default=str)
    return json.dumps(out, separators=(",", ":"), default=str)


def _flag_info(f: dict) -> str:
    """Facts kept as they were when the item was first registered (an unposted payment: what EMA had posted then)."""
    ev = _json(f.get("evidence"))
    keep = {k: ev.get(k) for k in ("ema_posted_cents", "claim_paid_cents", "deposit_cents") if ev.get(k) is not None}
    return json.dumps(keep, separators=(",", ":"))


def _windowed_lines(f: dict) -> list[tuple] | None:
    """The claims of a routine-rate review or a clinician's rate gap as (line key, the claim's last day, its dollars
    short) from the item's evidence (detect._emit_pattern, emit_provider_gaps), or None when the evidence does not list
    them. Each claim is dated as a one-off item of it is (release check F1): its row is [claim, date, allowed, due], with
    the payer's own last day after it where that is later, and the claim's last day is the later of the two, the day a
    one-off item of it expires. A review's dollars are its usual rate less what was allowed, claim by claim (its
    shortfall's own sum). A rate gap keeps its dollars by deadline only (evidence 'deadlines': [due, claims, cents], with
    the payer's own last day after them where there is one): each claim carries its share of its row's cents, the row's
    total kept to the cent."""
    def day(v: Any) -> str | None:
        return str(v or "")[:10] or None

    def last(due: str | None, own: str | None) -> str | None:
        return max(due, own) if due and own else due
    ev = _json(f.get("evidence"))
    keys = ev.get("line_keys") if isinstance(ev.get("line_keys"), list) else []
    claims = ev.get("claims") if isinstance(ev.get("claims"), list) else []
    rows = [(keys[i] if i < len(keys) else None, day(c[3]), day(c[4]) if len(c) > 4 else None, c) for i, c in enumerate(claims)
            if isinstance(c, list) and len(c) >= 4]
    if not rows:
        return None
    if f.get("signal") == "SECOND_RATE":
        rate = int(ev.get("usual_cents") or 0)
        return [(lk, last(due, own), max(rate - int(c[2] or 0), 0)) for lk, due, own, c in rows]
    days: dict = defaultdict(list)
    for lk, due, own, _c in rows:
        days[(due, own)].append(lk)
    out = []
    for d in ev.get("deadlines") or []:
        if not (isinstance(d, list) and len(d) in (3, 4)):
            continue
        due, own, cents = day(d[0]), (day(d[3]) if len(d) == 4 else None), int(d[2] or 0)
        lks = days.pop((due, own), [])
        for i, lk in enumerate(lks):
            out.append((lk, last(due, own), cents // len(lks) + (1 if i < cents % len(lks) else 0)))
    return out


def _heirs(conn: sqlite3.Connection) -> dict[str, str]:
    """{old id: its newest heir}: the ids detection gave an item's money when new information changed its signal
    (detect.carry_to_heirs). An item and the ids it had before are one item's money, so its loss counts once on the chain:
    a whole-claim item has no line to tell it by. Both hosts read it (the dashboard's copy holds finding_heirs)."""
    if not _table(conn, "finding_heirs"):
        return {}
    return {str(o): str(n) for o, n in conn.execute("SELECT old_id, new_id FROM finding_heirs WHERE old_id <> new_id")}


def _counted_lost(conn: sqlite3.Connection, chains: bool = False) -> dict[str, str]:
    """The lines whose dollars the registry already counts as lost to a deadline, {line key: the item that counted them}:
    a line item's own line, and the claims an expired routine-rate review or clinician's rate gap counted (its flag_info
    'lost_lines'). With `chains`, also 'heir:<newest id>' for every other item that holds a loss, keyed by the newest id of
    its chain (_heirs): the heir's loss is that same loss (_lost_of), the item's own when it has no line key."""
    out: dict[str, str] = {}
    heirs = _heirs(conn) if chains else {}
    for fid, item, info, cents, sig in conn.execute("""SELECT finding_id, item, flag_info, lost_cents, signal FROM results_items
                                                      WHERE expired_on IS NOT NULL"""):
        fi = _json(info)
        if fi.get("lost_elsewhere"):
            continue
        for lk in fi.get("lost_lines") or []:
            out.setdefault(str(lk), fid)
        lk = _json(item).get("line_key")
        if lk and int(cents or 0) > 0:
            out.setdefault(str(lk), fid)
        if chains and int(cents or 0) > 0 and sig not in WINDOWED_SIGNALS:
            out.setdefault("heir:" + heirs.get(fid, fid), fid)
    return out


def _lost_of(f: dict, first: str, counted: dict[str, str]) -> tuple[int, list[str], str | None]:
    """What an item that expired while Work now lost to its deadline: (cents, the lines it counts, the item that already
    counted them all, or None). Each line's dollars are counted once, whichever item lists the line when its window closes
    (rule 5's scoreboard): a line another item already counted lost (`counted`, _counted_lost) adds nothing again. A routine-
    rate review or a clinician's rate gap stands for claims, each with its own window: it counts the claims whose window
    closed on or after its first flag (`first`), the ones it was listed for while they could still be raised (a claim
    already past its window when it was found was never listed as work), less those counted. Any other item counts its
    dollars short, unless its line was counted or an id it had before holds its loss (the chain's key)."""
    lk = f.get("line_key")
    if f.get("signal") in WINDOWED_SIGNALS:
        got = _windowed_lines(f)
        if got is None:     # evidence of an older shape: its dollars short, as before
            return int(f.get("shortfall_cents") or 0), [], None
        live = [(k, c) for k, due, c in got if due and due >= first]
        mine = [(k, c) for k, c in live if not (k and k in counted)]
        if live and not mine:
            return 0, [], counted.get(live[0][0])
        return sum(c for _k, c in mine), sorted({k for k, _c in mine if k}), None
    if lk and lk in counted:
        return 0, [], counted[lk]
    chain = counted.get(f"heir:{f.get('finding_id')}")
    if chain and chain != f.get("finding_id"):
        return 0, [], chain             # an id this item had before holds its loss (_counted_lost's chains)
    return int(f.get("shortfall_cents") or 0), [lk] if lk else [], None


def _lost_parts_of(fi: dict, lost_on: Any, lost_cents: Any) -> list[tuple]:
    """An item's losses to its deadlines as (day, cents): one, on lost_on, unless a routine-rate review or rate gap expired
    again after it was listed for new claims (flag_info 'lost_parts', update_registry), each loss with its own day. A
    loss of no dollars of its own (every line counted by another item) is no part."""
    parts = fi.get("lost_parts") if isinstance(fi, dict) else None
    if isinstance(parts, list) and parts:
        return [(p[0], int(p[1] or 0)) for p in parts if isinstance(p, (list, tuple)) and len(p) == 2 and int(p[1] or 0) > 0]
    return [(lost_on, int(lost_cents or 0))] if int(lost_cents or 0) > 0 else []


def _info_with(info: str, **kw: Any) -> str:
    """The registry row's kept facts (flag_info) with these added."""
    d = _json(info)
    d.update({k: v for k, v in kw.items() if v})
    return json.dumps(d, separators=(",", ":"))


def update_registry(conn: sqlite3.Connection, today: Any = None) -> dict:
    """Keep the registry of every item RemitWatch ever flagged up to date with the findings just saved: a new item is
    written with its first-flag date (the item's own first_seen); a listed one keeps the earliest first-flag date ever
    seen; one no longer listed is marked gone (it stays, so money that comes on it later still counts); an item that went
    from Work now to Expired is recorded as lost to its deadline, with its dollars, each line's dollars once (_lost_of).
    Every loss gets its day once, on the run that first sees the item closed (_closing_day; an item no run saw leave Work
    now keeps it as flag_info 'closed_on' for year_figures), and that day never moves, unless the week of that day froze
    without the loss (the item was not lost then): the loss then counts on the day of the run that first counted it after
    (flag_info 'lost_moved', _frozen_rule, recorded by refresh). An item that comes back to Work now is no longer lost: its
    loss is taken back, unless a frozen week holds it (that week keeps it; the item is left out, flag_info 'reopened', until
    it closes again). Returns the counts."""
    from .runtime import practice_date
    ensure_schema(conn)
    t = _today(today)
    have: dict[str, tuple] = {}
    # a routine-rate review's registered item: the claims it listed before (_pattern_ever)
    pats = ",".join(f"'{s}'" for s in PATTERN_SIGNALS)
    for r in conn.execute(f"""SELECT finding_id, first_flagged, last_state, expired_on, lost_on, lost_cents, ever_open, flagged_cents,
                                     gone_on, flag_info, CASE WHEN signal IN ({pats}) THEN item END, signal FROM results_items"""):
        have[r[0]] = r
    if not _fx(conn):
        return {"listed": 0, "new": 0, "gone": 0, "lost": 0}
    # the weeks already frozen and the losses they hold, read before this run's figures: a loss is never added to a frozen
    # week or moved out of one
    frozen, held, _year_weeks = _frozen(conn, t)
    fc = _cols(conn, "findings")
    sel = [c for c in FINDING_FIELDS if c in fc]
    cats = ",".join("?" * len(REGISTER_CATEGORIES))
    sigs = ",".join("?" * len(REGISTER_SIGNALS))
    rows, seen = [], set()
    now: dict[str, tuple] = {}                     # each listed item's state, for the ids it had before (_chain_losses)
    n_new = n_lost = 0
    counted: dict[str, str] | None = None          # the lines already counted lost (_counted_lost), read at the first loss
    for r in conn.execute(f"SELECT {', '.join(sel)} FROM findings WHERE category IN ({cats}) OR signal IN ({sigs})",
                          REGISTER_CATEGORIES + REGISTER_SIGNALS):
        f = dict(zip(sel, r))
        fid = f["finding_id"]
        seen.add(fid)
        # the first-flag day on the practice's calendar, as a person's Paid (recovered_date) and the payers' dates it is
        # compared with: an item raised by a run at 9 PM Eastern was flagged that day, not UTC's next (a row stored on
        # UTC's day is lowered to it by the min() below)
        first = practice_date(str(f.get("first_seen") or "")) or t
        ws = f.get("work_state")
        windowed = f.get("signal") in WINDOWED_SIGNALS
        now[fid] = (ws, f.get("status"), windowed)
        prev = have.get(fid)
        if prev is None:
            n_new += 1
            ever_open = first if ws in BOOK_STATES else None
            expired_on = lost_on = lost_cents = None
            flagged = f.get("shortfall_cents")
            fi = _json(_flag_info(f))
            if ws == "expired" and not windowed and _deadline_of(f):
                # already closed when RemitWatch first flagged it: the day its window closed, recorded once (a review or a
                # rate gap is lost claim by claim, each on its own window's day). The week its loss counts in is
                # year_figures' (_frozen_rule): never one frozen without it
                fi["closed_on"] = _closed_day(f, t, first)
        else:
            first = min(prev[1] or first, first)
            ever_open = prev[6] or (t if ws in BOOK_STATES else None)
            expired_on, lost_on, lost_cents = prev[3], prev[4], prev[5]
            flagged = prev[7] if prev[7] is not None else f.get("shortfall_cents")
            fi = _json(prev[9] or _flag_info(f))
            reads = _registry_lost_on({"lost_on": lost_on, "expired_on": expired_on, "flag_info": fi}) \
                if expired_on and lost_on and not fi.get("lost_parts") and not fi.get("lost_moved") else None
            if reads and str(reads)[:10] != str(lost_on)[:10]:
                # a loss a build before this one dated on the item's own later last day, which this build reads on the day
                # the run saw the item close: written so once, unless a frozen week holds it where it was (it stays there)
                # or that day's week froze without it (the day of this run). The row then holds its one day for good
                h = held.get(fid)
                day = (str(lost_on)[:10] if week_of(lost_on) == h else h) if h else \
                    (t if week_of(reads) in frozen else str(reads)[:10])
                lost_on = day
                if day > str(expired_on)[:10]:
                    fi["lost_moved"] = day
            if prev[2] == "work_now" and ws == "expired" and not expired_on:
                if counted is None:
                    counted = _counted_lost(conn, chains=True)
                lost_cents, mine, elsewhere = _lost_of(f, first, counted)
                # the day the run first saw it closed: the one it was given before when a frozen week kept it while the
                # item was back in Work now (flag_info 'closed_on'), else this run's reading (_closing_day)
                expired_on = t
                lost_on = str(fi.pop("closed_on", "") or "")[:10] or _closing_day(f, t, None, frozen, held.get(fid))
                fi.pop("reopened", None)
                for k in mine:
                    counted.setdefault(k, fid)
                if windowed and mine:
                    fi["lost_lines"] = mine
                if elsewhere:
                    fi["lost_elsewhere"] = elsewhere
                n_lost += 1
            elif prev[2] == "work_now" and ws == "expired" and windowed:
                # a review or rate gap listed again after its loss, for claims the payer paid the same way since, that
                # expired again unworked: the claims it was listed for since are lost too (rule 5: no dollar drops
                # silently), each line once (the lines it counted before are in `counted`), and in the week their own
                # window closed: the earlier loss keeps its week (a frozen week is never counted again) (review r1 of A1)
                if counted is None:
                    counted = _counted_lost(conn, chains=True)
                more, mine, _elsewhere = _lost_of(f, first, counted)
                if more > 0:
                    day = _closing_day(f, t, None, frozen)
                    was = _registry_lost_on({"lost_on": lost_on, "expired_on": expired_on, "flag_info": fi})
                    parts = [[str(p[0]), int(p[1])] for p in _lost_parts_of(fi, was, lost_cents)] + [[day, more]]
                    for k in mine:
                        counted.setdefault(k, fid)
                    fi.pop("lost_elsewhere", None)      # the item now holds a loss of its own
                    fi.pop("lost_moved", None)          # each part keeps its own day
                    fi["lost_lines"] = sorted(set(fi.get("lost_lines") or []) | set(mine))
                    fi["lost_parts"] = parts
                    lost_cents, lost_on = sum(p[1] for p in parts), day
                    n_lost += 1
            elif ws == "expired" and not expired_on and not windowed and not fi.get("closed_on") and _deadline_of(f):
                # closed with no run having seen it leave Work now (it was Waiting, or already closed when an older build
                # registered it): the day its window closed, recorded once (year_figures' second path weighs a decision
                # against it; the week its loss counts in is _frozen_rule's)
                fi["closed_on"] = _closed_day(f, t, first if not prev[6] and prev[2] == "expired" else None)
            if ws == "expired":
                fi.pop("reopened", None)        # closed again: the loss its frozen week kept counts again, on its day
            back = ws == "work_now" or (ws == "waiting" and not expired_on and f.get("status") in ("open", "in_progress"))
            if back and not windowed and (expired_on or fi.get("closed_on") or fi.get("lost_moved")):
                # back in Work now (review E-4: the rules found a window still open), or, for a loss no run saw leave Work
                # now, open again with nobody's decision: no longer lost, never lost and at risk at once. A loss a frozen
                # week holds stays in that week; the item is left out of the losses until it closes again. A frozen week
                # that never counted it (it was not lost when the week froze) keeps nothing: the loss is taken back
                if held.get(fid):
                    fi.setdefault("reopened", t)
                else:
                    expired_on = lost_on = lost_cents = None
                    for k in ("closed_on", "lost_lines", "lost_parts", "lost_elsewhere", "done_rule", "lost_moved", "reopened"):
                        fi.pop(k, None)
            if expired_on:
                # a loss's item that turns done: the rule that made it done is kept beside the loss (flag_info 'done_rule'),
                # and dropped when it is no longer done, so the figure can tell money that came after all from a person's
                # Done or a stale row (_lost)
                rule = (f.get("state_rule") or "unknown") if ws == "done" else None
                if rule:
                    fi["done_rule"] = rule
                else:
                    fi.pop("done_rule", None)
        info = json.dumps(fi, separators=(",", ":"))
        rows.append((fid, first, t, None, ever_open, f.get("signal"), f.get("category"), f.get("payer_group"), f.get("payer_kind"),
                     f.get("procedure_code"), f.get("carc"), f.get("service_date"), flagged, f.get("shortfall_cents"), ws,
                     f.get("status"), expired_on, lost_on, lost_cents, info, _item_json(f, prev[10] if prev else None)))
    conn.executemany("""INSERT OR REPLACE INTO results_items (finding_id, first_flagged, last_seen, gone_on, ever_open, signal, category,
                        payer_group, payer_kind, procedure_code, carc, service_date, flagged_cents, shortfall_cents, last_state,
                        last_status, expired_on, lost_on, lost_cents, flag_info, item) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                     rows)
    _chain_losses(conn, have, seen, now, held, t)
    gone = [fid for fid, r in have.items() if fid not in seen and not r[8]]
    conn.executemany("UPDATE results_items SET gone_on=? WHERE finding_id=?", [(t, fid) for fid in gone])
    return {"listed": len(seen), "new": n_new, "gone": len(gone), "lost": n_lost}


def _chain_losses(conn: sqlite3.Connection, have: dict, seen: set, now: dict, held: dict, t: str) -> None:
    """The loss an id holds that the item no longer has (detect.carry_to_heirs gave its money a new id) follows the heir,
    as the item's own loss would (update_registry, review E-4): the heir back in Work now (or open again with nobody's
    decision, for a loss no run saw leave Work now) takes it back, unless a frozen week holds it (flag_info 'reopened': left
    out until the heir closes again); the heir closed again makes it count again (the heir's own loss is that one:
    _lost_of, the chain's key). A routine-rate review or a rate gap is lost claim by claim: never here."""
    fix = []
    for old, new in _heirs(conn).items():
        prev, st = have.get(old), now.get(new)
        if prev is None or st is None or old in seen or st[2] or prev[11] in WINDOWED_SIGNALS:
            continue
        ws, status = st[0], st[1]
        expired_on, lost_on, lost_cents = prev[3], prev[4], prev[5]
        fi = _json(prev[9])
        if not (expired_on or fi.get("closed_on") or fi.get("lost_moved")):
            continue
        back = ws == "work_now" or (ws == "waiting" and not expired_on and status in ("open", "in_progress"))
        if back and (held.get(old) or held.get(new)):     # a week frozen with the loss under either id
            if fi.get("reopened"):
                continue
            fi["reopened"] = t
        elif back:
            expired_on = lost_on = lost_cents = None
            for k in ("closed_on", "lost_lines", "lost_parts", "lost_elsewhere", "done_rule", "lost_moved", "reopened"):
                fi.pop(k, None)
        elif ws == "expired" and fi.get("reopened"):
            fi.pop("reopened")          # closed again: the loss its frozen week kept counts again, on its day
        else:
            continue
        fix.append((expired_on, lost_on, lost_cents, json.dumps(fi, separators=(",", ":")), old))
    conn.executemany("UPDATE results_items SET expired_on=?, lost_on=?, lost_cents=?, flag_info=? WHERE finding_id=?", fix)


def load_registry(conn: sqlite3.Connection) -> dict[str, dict]:
    """Every registered item: {finding_id: {..., 'F' (first-flag day), 'item' (the facts_of dict), 'returnable'}}."""
    if not _table(conn, "results_items"):
        return {}
    cols = [r[1] for r in conn.execute("PRAGMA table_info(results_items)")]
    out = {}
    for r in conn.execute("SELECT * FROM results_items"):
        d = dict(zip(cols, r))
        d["F"] = d.get("first_flagged") or ""
        d["item"] = _json(d.get("item"))
        d["item"]["finding_id"] = d["finding_id"]
        d["flag_info"] = _json(d.get("flag_info"))
        # (a payment the payer made twice is category 'refund': money that goes back, or that the payer asks for, never money found)
        d["returnable"] = d.get("category") in RETURN_CATEGORIES or (d.get("signal") == "REMIT_NOT_POSTED" and d.get("category") != "refund")
        out[d["finding_id"]] = d
    return out


# --------------------------------------------------------------------------------------------- the work on items
# A person's status Sent says what went by its note, as the app writes it: the fax send marks the item Sent "Faxed to
# ...", Mark billed writes "Billed: ..." beside its own 'billed' line, Billed the patient writes "Billed the patient..." (the
# owner's decision 2), Log what happened writes "Call or portal check: ...".
STATUS_NOTE_KINDS = (("Faxed to", "fax"), ("Billed:", "billed"), ("Billed the patient", "billed"), ("Call or portal check:", "call"))
REPORT_PREFIX = "Listed by mistake"     # the history line of a person's report (mistakes.REPORT_NOTE): no work, no decision
FOLD_DAYS = 3               # a status line within this many days of the fax or 'billed' line it repeats is that same work
BOOKKEEPING_KINDS = frozenset({"posted"})   # done after the money came (a payment marked posted): never what makes an item
                                            # "worked" in the comparison with similar unworked items


def _work_kind(kind: Any, to_status: Any, actor: Any, note: Any = None) -> str | None:
    """The kind of a person's work an item history line records, or None (an automatic line, a note, a packet)."""
    if kind == "manual":
        if to_status != "appealed":
            return None
        text = str(note or "")
        if text.startswith(REPORT_PREFIX):
            # "Already worked, waiting on the payer" (remitwatch.mistakes) is Sent by a person's report that the work was
            # done elsewhere: never work in RemitWatch, so money after it is never claimed as RemitWatch's (bucket a)
            return None
        return next((k for prefix, k in STATUS_NOTE_KINDS if text.startswith(prefix)), "sent")
    if str(actor or "").strip().lower() in SYSTEM_ACTORS or not str(actor or "").strip():
        return None
    return EVENT_WORK.get(str(kind or ""))


def _repeats(w: dict, o: dict) -> bool:
    """Whether the status line `w` repeats the work `o`: the status line the app writes beside a fax that went out
    ("Faxed to ...") or beside Mark billed's own 'billed' line ("Billed: ...") is that same work, not a second one, when
    the two are at most FOLD_DAYS apart. The one rule of "the same work": work_of counts the two once (_fold_work), and an
    Undo of the status line takes the other back with it (repeated_line)."""
    if w.get("src") != "status" or w.get("kind") not in ("fax", "billed"):
        return False
    twin = "fax" if w["kind"] == "fax" else "event"
    return o.get("src") == twin and o.get("kind") == w["kind"] and _near(o.get("date"), w.get("date"), FOLD_DAYS)


def _fold_work(ws: list[dict]) -> list[dict]:
    """One piece of work counted once (_repeats): a status line with no such twin, a fax whose own record never settled
    say, still counts, as the work it says."""
    return [w for w in ws if not any(_repeats(w, o) for o in ws)]


def repeated_line(conn: sqlite3.Connection, finding_id: str, line_id: int) -> int | None:
    """The line of the item's history that the person's status line `line_id` repeats (_repeats: Mark billed's own
    'billed' line beside its Sent), or None. An Undo of the status line takes this line back with it
    (actions.undo_change), so the press it undoes counts as work nowhere. Only the same person's line, and only the one
    nearest the status line in time, of those nearer to it than to any other status line of that person that repeats them:
    of two presses of Mark billed, the Undo of the second takes back the second's line, never the first's. A fax is never
    taken back (it went out); a line with no person's name is no work to begin with (_work_kind)."""
    from .runtime import practice_date
    from .states import _moment
    if not _table(conn, "finding_events"):
        return None
    note = "note" if "note" in _cols(conn, "finding_events") else "NULL"
    rows = []
    for lid, at, kind, to, actor, text in conn.execute(f"""SELECT id, at, kind, to_status, actor, {note} FROM finding_events
                                                           WHERE finding_id=? ORDER BY at, id""", (finding_id,)):
        k = _work_kind(kind, to, actor, text)
        if k and at:
            rows.append({"id": lid, "at": str(at), "date": practice_date(str(at)), "kind": k, "who": str(actor or "").strip(),
                         "src": "status" if kind == "manual" else "event"})
    me = next((r for r in rows if r["id"] == line_id and r["src"] == "status"), None)
    if me is None:
        return None

    def gap(a: dict, b: dict) -> float:
        x, y = _moment(a["at"]), _moment(b["at"])
        return abs((x - y).total_seconds()) if x and y else float("inf")

    def nearest(of: dict, among: list[dict]) -> dict | None:
        return min(among, key=lambda r: (gap(of, r), r["id"])) if among else None

    mine = [e for e in rows if e["src"] == "event" and e["who"] == me["who"] and _repeats(me, e)]
    # each such line goes with the status line nearest it (of the same person's that repeat it)
    mine = [e for e in mine
            if (nearest(e, [s for s in rows if s["src"] == "status" and s["who"] == e["who"] and _repeats(s, e)]) or {}).get("id") == line_id]
    got = nearest(me, mine)
    return got["id"] if got else None


def real_work(ws: list[dict] | None) -> list[dict]:
    """The work that can bring money (everything but bookkeeping such as a payment marked posted)."""
    return [w for w in ws or [] if w["kind"] not in BOOKKEEPING_KINDS]


def work_of(conn: sqlite3.Connection, fids: Iterable[str]) -> dict[str, list[dict]]:
    """Each item's work in RemitWatch, oldest first: {'date', 'at', 'kind', 'who', 'pages', 'src'}. A person's status Sent
    (as the work its note names), the work lines the item's buttons record (sent, call, posted, billed, fix) and every fax
    sent through RemitWatch (a fax counts once it went out: status 'sent'); the status line that only repeats a fax or a
    'billed' line is folded into it."""
    from .runtime import practice_date
    from .states import _moment, fax_day
    ids = sorted(set(fids))
    out: dict[str, list[dict]] = {fid: [] for fid in ids}
    if not ids:
        return out
    # 'date': the day of the work where the practice is (the records keep UTC: a Sent at 9 PM Eastern is that day's, and
    # counts in that day's week); 'at' keeps the moment itself
    if _table(conn, "finding_events"):
        note = "e.note" if "note" in _cols(conn, "finding_events") else "NULL"
        for part in _chunks(ids):
            _temp_ids(conn, "rs_w", part)
            for fid, at, kind, to, actor, text in conn.execute(f"""SELECT e.finding_id, e.at, e.kind, e.to_status, e.actor, {note}
                                                                  FROM finding_events e WHERE e.finding_id IN (SELECT id FROM temp.rs_w)
                                                                  ORDER BY e.at, e.id"""):
                k = _work_kind(kind, to, actor, text)
                if k and at:
                    out[fid].append({"date": practice_date(str(at)), "at": str(at), "kind": k, "who": str(actor or "").strip()[:80] or "a person",
                                     "pages": 0, "src": "status" if kind == "manual" else "event"})
        _drop(conn, "rs_w")
    if _table(conn, "faxes") and {"finding_id", "direction", "status"} <= _cols(conn, "faxes"):
        for part in _chunks(ids):
            _temp_ids(conn, "rs_fx", part)
            for fid, status, sent_at, created_at, pages, doc in conn.execute(
                    """SELECT x.finding_id, x.status, x.sent_at, x.created_at, x.pages, x.doc FROM faxes x
                       WHERE x.direction='out' AND x.finding_id IN (SELECT id FROM temp.rs_fx)"""):
                # the day it went, as the states date it (never before it was queued; a fax line's own words are no day)
                day = fax_day(sent_at, created_at)
                if status != "sent" or not day:
                    continue
                when = str(sent_at if _moment(sent_at) else created_at or sent_at or "")
                who = str(_json(doc).get("actor") or "").strip()[:80] or "RemitWatch"
                out[fid].append({"date": day, "at": when, "kind": "fax", "who": who, "pages": int(pages or 0), "src": "fax"})
        _drop(conn, "rs_fx")
    for fid, v in out.items():
        v.sort(key=lambda w: (w["at"], w["kind"]))
        out[fid] = _fold_work(v)
    return out


# ------------------------------------------------------------------------------------------------ money on a line
def _newest_data(conn: sqlite3.Connection) -> str:
    """The newest day any payment record reaches (835 remittances, EMA's postings and checks)."""
    vals = []
    if _table(conn, "transactions"):
        sup = "COALESCE(superseded,0)=0" if "superseded" in _cols(conn, "transactions") else "1=1"
        vals.append(conn.execute(f"SELECT MAX(payment_date) FROM transactions WHERE {sup}").fetchone()[0])
    if _table(conn, "ema_line_payments"):
        vals.append(conn.execute("SELECT MAX(posted) FROM ema_line_payments").fetchone()[0])
    if _table(conn, "ema_checks"):
        vals.append(conn.execute("SELECT MAX(last_posted) FROM ema_checks").fetchone()[0])
    return max((str(v)[:10] for v in vals if v), default="")


def _candidates(conn: sqlite3.Connection, items: dict[str, dict]) -> set[str]:
    """The items whose bill shows an 835 answer, or whose EMA lines show a posting, dated after the item was first
    flagged: only these can have money after the flag (the rest are not gathered at all)."""
    from .states import bill_of
    out: set[str] = set()
    rows = []
    for fid, r in items.items():
        it = r["item"]
        b = bill_of(it.get("patient_control_number"))
        if b and r["F"]:
            rows.append((fid, b, b + "~", r["F"]))
    if not rows:
        return out
    has_tx = _table(conn, "claims") and _table(conn, "transactions")
    sup = "COALESCE(t.superseded,0)=0" if "superseded" in _cols(conn, "transactions") else "1=1"
    has_map = _table(conn, "ema_link_map") and _table(conn, "ema_line_payments")
    mcols = _cols(conn, "ema_link_map")
    fac = "COALESCE(m.facility,0)=0" if "facility" in mcols else "1=1"
    for part in _chunks(rows):
        conn.execute("DROP TABLE IF EXISTS temp.rs_c")
        conn.execute("CREATE TEMP TABLE rs_c (fid TEXT PRIMARY KEY, bill TEXT, hi TEXT, f TEXT)")
        conn.executemany("INSERT OR IGNORE INTO temp.rs_c VALUES (?,?,?,?)", part)
        if has_tx:
            out.update(r[0] for r in conn.execute(f"""SELECT DISTINCT r.fid FROM temp.rs_c r
                    JOIN claims c ON c.patient_control_number >= r.bill AND c.patient_control_number < r.hi
                    JOIN transactions t ON t.transaction_key = c.transaction_key
                    WHERE {sup} AND t.payment_date > r.f"""))
        if has_map:
            out.update(r[0] for r in conn.execute(f"""SELECT DISTINCT r.fid FROM temp.rs_c r
                    JOIN ema_link_map m ON m.bill = r.bill AND COALESCE(m.conflict,0)=0 AND {fac}
                    JOIN ema_line_payments y ON y.link = m.link AND y.posted > r.f"""))
    _drop(conn, "rs_c")
    if _table(conn, "ema_line_payments"):
        linked = []
        for fid, r in items.items():
            it = r["item"]
            ev = _json(it.get("evidence"))
            for v in [it.get("ema_link"), ev.get("ema_link")] + list(ev.get("ema_links") or []):
                try:
                    if v is not None and r["F"]:
                        linked.append((fid, int(v), r["F"]))
                except (TypeError, ValueError):
                    continue
        for part in _chunks(linked):
            conn.execute("DROP TABLE IF EXISTS temp.rs_l")
            conn.execute("CREATE TEMP TABLE rs_l (fid TEXT, link INTEGER, f TEXT)")
            conn.executemany("INSERT INTO temp.rs_l VALUES (?,?,?)", part)
            out.update(r[0] for r in conn.execute("""SELECT DISTINCT r.fid FROM temp.rs_l r JOIN ema_line_payments y
                                                     ON y.link = r.link AND y.posted > r.f"""))
        _drop(conn, "rs_l")
    return out


def _facts(conn: sqlite3.Connection, items: list[dict], today: str, errors: list) -> dict[str, dict]:
    """The 835 adjudications (reversals paired) and EMA's postings of each item's services, from states.facts_of: the
    same rows the item's story shows, less the 835 rows of another part of the service (_same_part)."""
    from . import states
    out: dict[str, dict] = {}
    ctx = None
    line_of = {it.get("finding_id"): it.get("line_key") for it in items}
    for part in _chunks(items, FACTS_CHUNK):
        try:
            got = states.facts_of(conn, part, outcomes={}, today=today, context=ctx)
        except Exception as exc:        # recorded on the figures (errors), and the items stay without money: never a guess
            from . import runlog
            runlog.caught(exc, "results.facts_of")
            errors.append(f"facts_of: {type(exc).__name__}: {str(exc)[:200]}")
            continue
        for fid, fx in got.items():
            out[fid] = {"rows": _same_part((fx.get("r835") or {}).get("rows") or [], line_of.get(fid)),
                        "pays": (fx.get("ema") or {}).get("pays") or []}
            if ctx is None:
                ctx = fx.get("ctx")
        del got
    return out


def _same_part(rows: list[dict], line_key: Any) -> list[dict]:
    """The 835 rows that pay toward the part of the service the item's own line bills (codes.component_of: '26' the
    reading, 'TC' the technical part, '' the whole service), by detection's rule (detect.pays_part, review money-7). states
    matches rows by date of service and code only, so a payment of the technical part after work on a denied reading was
    counted as money back on it (review E-6). An item with no line of its own on file keeps every row, as before."""
    own = next((x for x in rows if line_key and x.get("line_key") == line_key), None)
    if own is None:
        return rows
    from .codes import component_of
    from .detect import pays_part
    want = component_of(own.get("modifiers"))
    return [x for x in rows if pays_part(component_of(x.get("modifiers")), want)]


def _pattern_claims(items: dict[str, dict]) -> tuple[dict[str, dict], dict[str, str]]:
    """Each claim a routine-rate review ever listed, as an item of its own (its claim id, date of service, code and paying
    line; the review's payer, kind, status and work), so its money is worked out as any line's is: ({claim's id: registry
    row}, {claim's id: the review's finding id}). A recovery on any of its claims is the review's (fix wave F2: the review
    has no claim of its own, so nothing was ever found for it). Each claim's first-flag day starts as the review's
    (_pattern_facts moves it to the day the payer paid that claim when that came later)."""
    subs: dict[str, dict] = {}
    of: dict[str, str] = {}
    for fid, r in items.items():
        it = r["item"]
        if it.get("signal") not in PATTERN_SIGNALS:
            continue
        ev = _json(it.get("evidence"))
        refs = ev.get("ever") if isinstance(ev.get("ever"), list) else _pattern_refs(it.get("signal"), it.get("procedure_code"), ev)
        for i, c in enumerate(refs):
            if not isinstance(c, list) or len(c) < 3 or not c[0] or not c[2]:
                continue
            sid = f"{fid}#{i}"
            sub = {"finding_id": sid, "signal": it.get("signal"), "category": it.get("category"), "status": it.get("status"),
                   "patient_control_number": c[0], "service_date": c[1], "procedure_code": c[2],
                   "payer_group": it.get("payer_group"), "payer_kind": it.get("payer_kind"),
                   "line_key": c[3] if len(c) > 3 else None}
            subs[sid] = dict(r, finding_id=sid, item=sub, last_status=None)
            of[sid] = fid
    return subs, of


def _pattern_facts(subs: dict[str, dict], facts: dict[str, dict]) -> None:
    """A routine-rate review's claims keep only its payer's records (what a second payer pays on them is no answer to a
    rate the first payer set), and each claim's first-flag day is the review's, or the day the payer paid that claim when it
    came later (a claim that joined the review after its flag: its own payment is never money back, and a takeback of it is
    money paid before that claim's flag)."""
    for sid, r in subs.items():
        fx = facts.get(sid)
        if fx is None:
            continue
        grp = r.get("payer_group")
        fx["rows"] = [x for x in fx.get("rows") or [] if _same_payer(_row_payer(x), grp)]
        fx["pays"] = [p for p in fx.get("pays") or [] if _same_payer(p.get("group"), grp)]
        lk = r["item"].get("line_key")
        own = [x for x in fx["rows"] if lk and x.get("line_key") == lk]
        paid = own or [x for x in fx["rows"] if x.get("status") != "22" and _amount(x) > 0]
        days = [str(x.get("date") or "")[:10] for x in paid if x.get("date")]
        if days and min(days) > (r["F"] or ""):
            r["F"] = min(days)


def _fold_patterns(sub_of: dict[str, str], items: dict, out_items: dict, item_events: dict, group_of: dict, group_members: dict,
                   record_days: dict, answered: dict, denied_again: dict, work: dict, keep_events: int) -> None:
    """A routine-rate review's claims, worked out as items of their own (_pattern_claims), give their money to the review:
    what came back on each claim (each claim's takebacks offset its own payments only), their events, and their groups (a
    claim's group is the review's: the review was put in every group of its claims)."""
    if not sub_of:
        return
    claims_of: dict[str, list] = defaultdict(list)
    for c, f in sub_of.items():
        claims_of[f].append(c)
    for f, cs in claims_of.items():
        got = [out_items.pop(c) for c in sorted(cs) if c in out_items]
        evs = [e for c in sorted(cs) for e in item_events.pop(c, [])]
        if evs:
            item_events[f] = list(item_events.get(f) or []) + evs
        if not got:
            continue
        kept = sorted((e for o in got for e in o.get("events") or []), key=lambda e: (e["date"], e["cents"] < 0))
        firsts = [o["first_money"] for o in got if o.get("first_money")]
        out_items[f] = dict({b: sum(o[b] for o in got) for b in BUCKETS}, returned=sum(o["returned"] for o in got),
                            taken_back=sum(o["taken_back"] for o in got), events=kept[:keep_events],
                            money_events=[e for o in got for e in _money_events(o)],
                            n_events=sum(o.get("n_events") or 0 for o in got), members=[f], F=items[f]["F"],
                            first_money=min(firsts) if firsts else None)
    for c in sub_of:
        for d in (group_of, answered, denied_again, work):
            d.pop(c, None)
    for rep in list(group_members):
        mem = group_members[rep]
        if rep in sub_of or any(m in sub_of for m in mem):
            new = sorted({sub_of.get(m, m) for m in mem})
            to = sub_of.get(rep, rep)
            del group_members[rep]
            group_members[to] = sorted(set(group_members.get(to) or []) | set(new))
            if rep != to:
                record_days[to] = sorted(set(record_days.get(to) or []) | set(record_days.pop(rep, None) or []))
            for m in new:
                group_of[m] = to
    for fid, o in out_items.items():
        rep = group_of.get(fid)
        if rep in group_members:
            o["members"] = group_members[rep]


def _row_id(x: dict) -> tuple:
    return ("835", x.get("line_key") or x.get("claim_key"))


def _pay_id(p: dict) -> tuple:
    return ("ema", p.get("link"), p.get("svc"), p.get("cpt"), p.get("check"), p.get("posted"), p.get("payer"))


def _amount(x: dict) -> int:
    v = x.get("paid") if x.get("line_key") else x.get("claim_paid")
    return int(v or 0)


def _line_words(x: dict) -> str:
    code = x.get("code") or x.get("cpt") or ""
    svc = x.get("svc") or ""
    return (f" for {code}" if code else "") + (f" of {svc}" if svc else "")


def _own(item: dict, x: dict) -> bool:
    """Whether an 835 row is the remittance an item was raised from (it never counts as money after that item's flag)."""
    tk, ck = item.get("transaction_key"), item.get("claim_key")
    return bool((tk and x.get("tk") == tk) or (ck and x.get("claim_key") == ck))


def _row_payer(x: dict) -> Any:
    from . import states
    group = getattr(states, "row_group", None)
    if group is None:       # an older states module: the payer's group by name
        from .codes import normalize_payer
        return normalize_payer(x.get("payer") or "")[0]
    return group(x)[0]


def _same_payer(a: Any, b: Any) -> bool:
    from . import states
    same = getattr(states, "_same_payer", None)
    return bool(same(a, b)) if same else bool(a) and a == b


def _same_name(a: dict, b: dict) -> bool:
    """The same payer by its name alone (a payer that reprocessed a claim under another product, a Medicare Advantage
    plan of the same company say, reverses the first answer under the new product's filing indicator)."""
    from .codes import normalize_payer
    na, nb = normalize_payer(a.get("payer") or "")[0], normalize_payer(b.get("payer") or "")[0]
    return bool(a.get("payer")) and na == nb and na != "Unknown"


def _same_number(a: dict, b: dict) -> bool:
    """One claim by the payer's own records whatever group its names fall in: the same non-empty payer claim number and
    claim id (states._same_claim_number)."""
    from . import states
    same = getattr(states, "_same_claim_number", None)
    return bool(same(a, b)) if same else False


def _pair_group(rows: dict) -> None:
    """Which earlier answer each 835 reversal of one group cancels, read again over the group's rows (copies), by the
    rules states.facts_of pairs a bill with (same payer, code and charge, answered on or before the reversal, never a line
    the payer received after the reversal's received date; the same received date first, then the reasons it negates
    exactly, then the opposite payment, then an earlier remittance, then the newest), with one more: the same payer by name
    counts when the filing indicator moved the claim to another of its products (a reversal then repeats the new
    product's indicator, and the bill's pairing finds only the new answer sent on the reversal's own remittance); and any
    payer group when the answer carries the reversal's own payer claim number and claim id (a company reversing under
    another of its names, sweep fix 3 P3). An answer dated before the reversal is preferred after the reasons and the
    amount, then the same payer group. Sets 'reverses' and 'reversed_by' on the rows."""
    recs = list(rows.values())
    for x in recs:
        x["reversed_by"] = None
        x["reverses"] = None
    key = lambda r: r.get("line_key") or r.get("claim_key") or ""      # noqa: E731
    for x in sorted((r for r in recs if r.get("status") == "22"), key=lambda r: (str(r.get("date") or ""), str(key(r)))):
        rx = x.get("received")
        gx = _row_payer(x)
        cands = [o for o in recs if o is not x and o.get("status") != "22" and not o.get("reversed_by")
                 and str(o.get("date") or "") <= str(x.get("date") or "") and o.get("code") == x.get("code")
                 and abs(o.get("charge") or 0) == abs(x.get("charge") or 0)
                 and (_same_payer(_row_payer(o), gx) or _same_name(o, x) or _same_number(o, x))
                 and (o.get("pccn") == x.get("pccn") or not o.get("pccn") or not x.get("pccn") or o.get("pcn") == x.get("pcn"))
                 and not (rx and o.get("received") and o["received"] > rx)]
        if not cands:
            continue
        mirror = sorted((g, c, -a) for g, c, a in (x.get("adj") or []))

        def score(o: dict) -> tuple:
            return (bool(rx) and o.get("received") == rx, bool(mirror) and sorted(o.get("adj") or []) == mirror,
                    _amount(o) == -_amount(x), str(o.get("date") or "") < str(x.get("date") or ""), _same_payer(_row_payer(o), gx),
                    str(o.get("date") or ""), str(key(o)))
        pick = max(cands, key=score)
        pick["reversed_by"] = key(x)
        x["reverses"] = key(pick)


def _via835(conn: sqlite3.Connection, facts: dict[str, dict]) -> None:
    """Which of EMA's postings an 835 carries, by ema_checks' own rule (line_outcomes): the ledger matched the check to an
    835 (in_835), or the check match found that 835 exactly or loosely, or paired the check with an 835 EMA keyed under
    another number (misnumbered), or a spreadsheet damaged the check's number. Sets 'via835' on every posting of `facts`.
    Such a posting is that 835's payment: it counts through the 835 (or, for an 835 payment EMA had not posted, as money
    found), never as a payment of its own."""
    want: set = set()
    for fx in facts.values():
        for p in fx.get("pays", []):
            if not p.get("in_835") and p.get("check"):
                want.add((str(p["check"]), str(p.get("payer") or "")))
    carried: set = set()
    if want and _table(conn, "ema_checks"):
        cols = _cols(conn, "ema_checks")
        match = "c.match" if "match" in cols else "NULL"
        cause = "c.cause" if "cause" in cols else "NULL"
        damaged = "c.damaged" if "damaged" in cols else "0"
        for part in _chunks(sorted(want)):
            conn.execute("DROP TABLE IF EXISTS temp.rs_ck")
            conn.execute("CREATE TEMP TABLE rs_ck (check_no TEXT, payer TEXT, PRIMARY KEY (check_no, payer))")
            conn.executemany("INSERT OR IGNORE INTO temp.rs_ck VALUES (?,?)", part)
            for chk, payer, m, c, dmg in conn.execute(f"""SELECT c.check_no, c.payer, {match}, {cause}, {damaged} FROM temp.rs_ck k
                                                         JOIN ema_checks c ON c.check_no = k.check_no AND c.payer = k.payer"""):
                if m in ("exact", "loose") or c in ("misnumbered", "damaged") or dmg:
                    carried.add((str(chk), str(payer or "")))
        _drop(conn, "rs_ck")
    for fx in facts.values():
        for p in fx.get("pays", []):
            p["via835"] = bool(p.get("in_835")) or (str(p.get("check") or ""), str(p.get("payer") or "")) in carried


def _plb_taken(conn: sqlite3.Connection, facts: dict[str, dict]) -> None:
    """What the payer's recoupments naming a claim (PLB WO, FB, J1) took from each 835 payment line,
    as the detection run's ledger paired them (ledger_taken, detect._save_taken: the cents taken and the day of the last
    take). Only 835 reversals took money back here, so a payment recouped this way stayed counted (review E-2). Sets
    'plb_taken' (day, cents) on the payment rows of `facts` a recoupment took from."""
    if not _table(conn, "ledger_taken") or not {"line_key", "taken_cents", "taken_on"} <= _cols(conn, "ledger_taken"):
        return
    keys = sorted({x["line_key"] for fx in facts.values() for x in fx.get("rows", [])
                   if x.get("line_key") and x.get("status") != "22" and _amount(x) > 0})
    got: dict[str, tuple] = {}
    for part in _chunks(keys):
        _temp_ids(conn, "rs_lt", part)
        for lk, cents, on in conn.execute("""SELECT t.line_key, t.taken_cents, t.taken_on FROM ledger_taken t
                                             JOIN temp.rs_lt k ON k.id = t.line_key"""):
            if int(cents or 0) > 0 and on:
                got[lk] = (str(on)[:10], int(cents))
    _drop(conn, "rs_lt")
    for fx in facts.values():
        for x in fx.get("rows", []):
            if x.get("line_key") in got and x.get("status") != "22" and _amount(x) > 0:
                x["plb_taken"] = got[x["line_key"]]


def _assign_events(rows: dict, pays: dict, claim_of: dict, items: dict) -> dict[str, list[dict]]:
    """The money on one group's records, each record given to the earliest item that covers it and was flagged before it
    (never the remittance that raised that item): standing 835 payments, less the 835 reversals after the line's first
    flag of payments made on or before it; and EMA's insurer postings that no 835 carries. A posting an 835 carries
    (via835) is that 835's payment and never counts as its own; neither does EMA's copy of an 835 payment or reversal under
    a number the check match did not find (the same amount on the same service within SAME_PAYMENT_DAYS of an 835 row of
    it, reversed or not). A reversal of money no 835 here shows paid takes back the check EMA posted for it (which then
    counts in its own right) or, with none, money paid before the flag. An 835 payment after the flag that a later
    reversal cancels counts where it was paid, and its reversal takes it back on the same item (settle pays such money
    back first, in the group it was counted in: a reprocessing never turns money paid before the work into money the work
    brought, review rv2-5); the payment is marked 'reversed' (never an answer won). What a recoupment naming the claim
    took of an 835 payment (_plb_taken, the ledger's pairing) takes it back the same way, on the day of the take; of a
    payment made on or before the flag and recouped after it, it is money paid before the flag (review E-2). Each event
    names the items that cover its record ('covers': whose work and signals decide its part of the split) and the
    record's payer group. {finding id: [event, ...]}."""
    out: dict[str, list[dict]] = defaultdict(list)

    def order(ids: Iterable[str]) -> list[str]:
        return sorted(set(ids), key=lambda m: (items[m]["F"], m))
    by_key = {(x.get("line_key") or x.get("claim_key")): x for x in rows.values()}
    paid_835 = [(rid, x) for rid, x in rows.items() if x.get("status") != "22" and _amount(x) > 0 and x.get("date")]
    back_835 = [(rid, x) for rid, x in rows.items() if x.get("status") == "22" and _amount(x) < 0 and x.get("date")]

    def copy_of_835(pid: tuple, cents: int, posted: str) -> bool:
        # EMA's posting of an 835's money under a check number the match did not find: the same amount, on a service the
        # 835 row also answers, within SAME_PAYMENT_DAYS (the same day included), whatever became of the 835 payment since
        mine = set(claim_of.get(pid) or [])
        return any(_amount(x) == cents and _near(x.get("date"), posted, SAME_PAYMENT_DAYS) and mine & set(claim_of.get(rid) or [])
                   for rid, x in (paid_835 if cents > 0 else back_835))
    # a reversal of money no 835 here shows paid (its pair paid nothing, or it has none): the check EMA posted outside the
    # 835s for that amount on the line, on or before the reversal, is the money it takes back; with no such posting the
    # money is taken as paid before the flag (the archive does not hold that payment)
    unseen: dict = {}
    taken: set = set()
    for rid, x in sorted(rows.items(), key=lambda kv: (str(kv[1].get("date") or ""), str(kv[0]))):
        if x.get("status") != "22" or _amount(x) >= 0:
            continue
        o = by_key.get(x.get("reverses")) if x.get("reverses") else None
        if o is not None and _amount(o) > 0:
            continue
        d = str(x.get("date") or "")[:10]
        mine = set(claim_of.get(rid) or [])
        cands = [pid for pid, p in pays.items() if pid not in taken and not p.get("in_835") and not p.get("via835")
                 and int(p.get("cents") or 0) == -_amount(x) and str(p.get("posted") or "")[:10] <= d and mine & set(claim_of.get(pid) or [])]
        pid = max(cands, key=lambda q: (str(pays[q].get("posted") or ""), str(q))) if cands else None
        if pid is not None:
            taken.add(pid)
        unseen[rid] = pid

    def took_back(first: str, rid: tuple, x: dict, took: int, why: str, reverses: Any = None, before_flag: bool = False) -> None:
        # 'reverses': the payment record it takes back (settle takes that payment's money first, review rv3-money-1);
        # 'before_flag': it takes back money paid before the flag, never counted (no counted money is taken for it)
        d = str(x.get("date") or "")[:10]
        ev = {"id": ("835r", rid[1]), "date": d, "cents": took, "kind": "takeback", "source": "835", "payer": x.get("payer") or "",
              "group": _row_payer(x), "covers": order(claim_of.get(rid) or []),
              "text": f"{x.get('payer') or 'The payer'} took back {usd(-took)}{_line_words(x)} on {d} ({why})"}
        if reverses is not None:
            ev["reverses"] = reverses
        if before_flag:
            ev["before_flag"] = True
        out[first].append(ev)
    # the 835 payments after the flag a later reversal cancels, and the item each goes to (the payment's own: its earliest
    # item flagged before it, never one it raised), by the reversal's key: the pair is given to that one item together
    paid_back: dict = {}
    for rid, x in rows.items():
        if x.get("status") == "22" or not x.get("reversed_by") or _amount(x) <= 0 or x["reversed_by"] not in by_key:
            continue
        d = str(x.get("date") or "")[:10]
        elig = [m for m in order(claim_of.get(rid) or []) if d and d > items[m]["F"] and not _own(items[m]["item"], x)]
        if elig:
            paid_back[x["reversed_by"]] = (elig[0], rid)
    for rid, x in sorted(rows.items(), key=lambda kv: (str(kv[1].get("date") or ""), str(kv[0]))):
        d = str(x.get("date") or "")[:10]
        cl = order(claim_of.get(rid) or [])
        if not d or not cl:
            continue
        key = x.get("line_key") or x.get("claim_key")
        if x.get("status") == "22" and key in paid_back:
            o = rows[paid_back[key][1]]
            amt = _amount(x)
            took_back(paid_back[key][0], rid, x, amt if amt < 0 else -_amount(o),
                      f"it reverses the payment of {str(o.get('date') or '')[:10]}", reverses=paid_back[key][1])
            continue
        if x.get("status") == "22":
            first = cl[0]
            F0 = items[first]["F"]
            if d <= F0:
                continue
            if rid in unseen:
                if unseen[rid] is None:
                    took_back(first, rid, x, _amount(x), "paid before the flag; no 835 here shows that payment", before_flag=True)
                continue        # with EMA's posting of that check: settled with the posting below
            o = by_key.get(x.get("reverses")) if x.get("reverses") else None
            if o is None:
                continue
            od = str(o.get("date") or "")[:10]
            amt = _amount(x)
            took = amt if amt < 0 else -_amount(o)
            if od and od <= F0 and took < 0:
                took_back(first, rid, x, took, "paid before the flag", before_flag=True)
            continue
        amt = _amount(x)
        if amt <= 0:
            continue
        if x.get("reversed_by"):
            pair = paid_back.get(x["reversed_by"])
            if pair is None or pair[1] != rid:
                continue        # a payment on or before the flag: its reversal takes back money paid before the flag
            out[pair[0]].append({"id": rid, "date": d, "cents": amt, "kind": "payment", "source": "835", "payer": x.get("payer") or "",
                                 "group": _row_payer(x), "covers": cl, "reversed": True, "read": x.get("read"),
                                 "role": _payment_role(x.get("status")),
                                 "text": f"{x.get('payer') or 'The payer'} paid {usd(amt)}{_line_words(x)} on {d} (835 remittance, "
                                         f"reversed on {str(by_key[x['reversed_by']].get('date') or '')[:10]})"})
            continue
        elig = [m for m in cl if d > items[m]["F"] and not _own(items[m]["item"], x)]
        if elig:
            out[elig[0]].append({"id": rid, "date": d, "cents": amt, "kind": "payment", "source": "835", "payer": x.get("payer") or "",
                                 "group": _row_payer(x), "covers": cl, "read": x.get("read"), "role": _payment_role(x.get("status")),
                                 "text": f"{x.get('payer') or 'The payer'} paid {usd(amt)}{_line_words(x)} on {d} (835 remittance)"})
        if x.get("plb_taken"):
            # a recoupment of this payment (a reversed payment above is taken back in full by its reversal): it takes the
            # payment back on the item that holds it, or, paid on or before the flag, it is money paid before the flag
            on, cents = max(x["plb_taken"][0], d), min(int(x["plb_taken"][1]), amt)
            F0 = items[cl[0]]["F"]
            ev = {"id": ("plb", rid[1]), "date": on, "cents": -cents, "kind": "takeback", "source": "835", "payer": x.get("payer") or "",
                  "group": _row_payer(x), "covers": cl,
                  "text": f"{x.get('payer') or 'The payer'} took back {usd(cents)}{_line_words(x)} on {on} (a recoupment naming the "
                          f"claim, of the payment of {d})"}
            if elig:
                out[elig[0]].append(dict(ev, reverses=rid))
            elif d <= F0 < on:
                out[cl[0]].append(dict(ev, before_flag=True))
    rev_of = {pid: rid for rid, pid in unseen.items() if pid is not None}
    for pid, p in sorted(pays.items(), key=lambda kv: (str(kv[1].get("posted") or ""), str(kv[0]))):
        posted = str(p.get("posted") or "")[:10]
        cents = int(p.get("cents") or 0)
        cl = order(claim_of.get(pid) or [])
        if not posted or p.get("in_835") or p.get("via835") or not cents or not cl:
            continue
        rid = rev_of.get(pid)       # an 835 reversal takes this check back: it is its own payment, not an 835's
        if rid is None and copy_of_835(pid, cents, posted):
            continue
        if cents > 0:
            elig = [m for m in cl if posted > items[m]["F"]]
            winner = elig[0] if elig else None
        else:
            winner = cl[0] if posted > items[cl[0]]["F"] else None
        if rid is not None and winner is None:
            # EMA posted that check on or before the flag: money paid before the flag, taken back after it
            first = order(claim_of.get(rid) or [])[0]
            if str(rows[rid].get("date") or "")[:10] > items[first]["F"]:
                took_back(first, rid, rows[rid], _amount(rows[rid]), "paid before the flag", before_flag=True)
            continue
        if winner is None:
            continue
        who = p.get("payer") or p.get("group") or "the payer"
        back_on = str(rows[rid].get("date") or "")[:10] if rid is not None else ""
        ev = {"id": pid, "date": posted, "cents": cents, "kind": "payment" if cents > 0 else "takeback", "source": "production",
              "payer": who, "group": p.get("group") or None, "covers": cl,
              "role": p.get("role") if p.get("role") in ("primary", "secondary") else None,
              "text": (f"EMA posted {usd(cents)} from {who}{_line_words(p)} on {posted} (a check no 835 carries"
                       + (f", reversed on {back_on})" if back_on else ")")
                       if cents > 0 else f"EMA posted a takeback of {usd(-cents)} from {who}{_line_words(p)} on {posted}")}
        if rid is not None and cents > 0:
            ev["reversed"] = True       # an 835 reversal takes this check back: no answer won, like an 835 payment reversed
        out[winner].append(ev)
        if rid is not None:
            took_back(winner, rid, rows[rid], _amount(rows[rid]), f"the check EMA posted on {posted}", reverses=pid)
    for evs in out.values():
        evs.sort(key=lambda e: (e["date"], str(e["id"])))
    return out


def _found_postings(conn: sqlite3.Connection, items: dict[str, dict]) -> dict[str, list[dict]]:
    """An 835 payment EMA had not posted when RemitWatch flagged it, posted since: EMA's checks matched to that 835
    (ema_checks.trace_key = the item's payment) or paired with it under another number (cause misnumbered, pair_trace),
    the amount posted beyond what EMA had posted when the item was first flagged, at most what was unposted then, dated by
    EMA's newest posting of those checks (after the flag)."""
    out: dict[str, list[dict]] = {}
    rnp = {fid: r for fid, r in items.items() if r.get("signal") == "REMIT_NOT_POSTED" and r["item"].get("transaction_key")
           and r.get("category") != "refund"}       # posting a payment the payer made twice brings the practice nothing it is owed
    if not rnp or not _table(conn, "ema_checks") or "trace_key" not in _cols(conn, "ema_checks"):
        return out
    by_tk: dict[str, list] = defaultdict(list)
    for fid, r in rnp.items():
        by_tk[r["item"]["transaction_key"]].append(fid)
    cols = _cols(conn, "ema_checks")
    paired = ("""UNION ALL SELECT pair_trace AS k, last_posted, ins_paid FROM ema_checks WHERE cause = 'misnumbered'
                 AND pair_trace IN (SELECT id FROM temp.rs_tk) AND COALESCE(trace_key, '') <> pair_trace"""
              if {"cause", "pair_trace"} <= cols else "")
    got: dict[str, tuple] = {}
    for part in _chunks(sorted(by_tk)):
        _temp_ids(conn, "rs_tk", part)
        for tk, last, cents in conn.execute(f"""SELECT k, MAX(last_posted), SUM(ins_paid) FROM (
                                                   SELECT trace_key AS k, last_posted, ins_paid FROM ema_checks
                                                   WHERE trace_key IN (SELECT id FROM temp.rs_tk) {paired}) GROUP BY k"""):
            got[tk] = (str(last or "")[:10], int(cents or 0))
    _drop(conn, "rs_tk")
    for tk, fids in by_tk.items():
        if tk not in got:
            continue
        last, now_cents = got[tk]
        for fid in fids:
            r = rnp[fid]
            before = int((r.get("flag_info") or {}).get("ema_posted_cents") or 0)
            cap = int(r.get("flagged_cents") or 0)
            found = min(cap, max(0, now_cents - before)) if cap > 0 else 0
            if found > 0 and last and last > r["F"]:
                out[fid] = [{"id": ("posted", tk), "date": last, "cents": found, "kind": "posting", "source": "production",
                             "payer": r.get("payer_group") or "", "group": r.get("payer_group") or None, "covers": [fid],
                             "text": f"EMA posted {usd(found)} of this 835 payment by {last}, after RemitWatch found it unposted"}]
    return out


def _window(conn: sqlite3.Connection, group: Any, kind_of_payer: Any, work: str, cache: dict) -> int:
    key = (group, kind_of_payer, work)
    if key not in cache:
        from . import states
        cache[key] = int(states.response_days(conn, group, work=WAIT_OF.get(work, "claim"), payer_kind=kind_of_payer))
    return cache[key]


FOUND_WHY = {"secondary": "a second payer nobody had billed", "unposted": "an 835 payment EMA had not posted",
             "not_sent": "a claim that had never left EMA"}


def _found_why(ev: dict, cover: list[str], reg: dict) -> str | None:
    """Why this payment is money the practice's own systems missed, or None: EMA's posting of an 835 payment it had not
    posted (an unposted payment's own money); any money on a claim that had never left EMA; money from a payer other than
    the one that answered, on a service where no second payer had been billed (a person's Paid mark on such an item says
    the second payer paid). Only the items covering the payment's own record count, never another service's item."""
    if ev.get("kind") == "posting":
        return "unposted"
    regs = [reg[m] for m in cover if m in reg]
    if any(r.get("signal") == "NOT_SENT" for r in regs):
        return "not_sent"
    for r in regs:
        # another payer's money only when both payers are known: a payment or an item with no payer named is never a guess
        if r.get("signal") == "SECONDARY_NOT_BILLED" and (
                ev.get("kind") == "mark" or (_known_payer(ev.get("group")) and _known_payer(r.get("payer_group"))
                                             and not _same_payer(ev.get("group"), r.get("payer_group")))):
            return "secondary"
    return None


def _known_payer(group: Any) -> bool:
    return group not in (None, "", "Unknown")


def _payment_role(status: Any) -> str | None:
    """The role an 835 payment came in, by its claim status: 'primary' (states.FIRST_PAYER_STATUS), 'secondary' (as the
    second or third payer, states.SECOND_STATUS), else None."""
    from .states import FIRST_PAYER_STATUS, SECOND_STATUS
    s = str(status or "")
    return "primary" if s in FIRST_PAYER_STATUS else "secondary" if s in SECOND_STATUS else None


def _aimed_at(w: dict, r: dict, ev: dict) -> bool:
    """Whether a payment is money from the payer a person's work was aimed at (review E-1; decision 1: only money the work
    brought). Billing a second payer, and any work on an item whose work goes to another payer (routes.OTHER_PAYER: the
    second plan never billed), is aimed at a payer other than the item's: the item's own payer paying as primary since is
    its own reprocessing, never what the bill brought, while the item's payer answering in the second role after denying
    as primary is what arrived (the owner's decision 3). Any other work (an appeal, a corrected claim, a call, a fix) is
    aimed at the item's payer: another payer's money, a second payer's routine share say, is not what it brought. A payer
    not named on either side is never a guess: the work keeps its credit."""
    from .routes import OTHER_PAYER
    item, paid = r.get("payer_group"), ev.get("group")
    if not (_known_payer(item) and _known_payer(paid)):
        return True
    same = _same_payer(paid, item)
    if w["kind"] == "billed" or r.get("signal") in OTHER_PAYER:
        return not (same and ev.get("role") == "primary")
    return same


def _before_answer(w: dict, read: datetime | None, read_day: str) -> bool:
    """Whether work came before RemitWatch read the payment's remittance (the payer's answer on file): by the moments when
    both are known, else by the practice's days."""
    from .states import _moment
    at = _moment(w.get("at"))
    if read is not None and at is not None:
        return at < read
    return not read_day or w["date"] < read_day


def _bucket(conn: sqlite3.Connection, ev: dict, cover: list[str], reg: dict, work: dict,
            cache: dict) -> tuple[str, dict | None, int | None, str | None, dict | None]:
    """(a) when a person's work in RemitWatch on an item that covers this payment's own record (its line, or the claim for
    a claim-level item) came before the payment, and the payment came inside the payer's answer time for that kind of work
    (the most recent such work is credited). Bookkeeping (a payment marked posted) is never work that brings money, as the
    lift reads it too (real_work). Work after RemitWatch read the payment's remittance never brought it, whatever date the
    payment carries: an 835 often comes days before its payment date, and a call made after the answer was on file did not
    bring the answer (review rv3-money-3). Else (b) when the money is money the practice's own systems missed (_found_why);
    else (c). EMA's posting of an 835 payment it had not posted is always (b): the payer paid before the flag, and posting
    it is bookkeeping, never money a person's work brought (review E-7). Work aimed at another payer than the one that paid
    never brought the payment either (_aimed_at, review E-1). Returns (bucket, the work credited with the item that holds
    it ('item'), the answer time, why it was found, the newest work left out only because it came after the remittance was
    on file, with under 'aimed' the newest work inside the answer time left out only because it was aimed at another
    payer (for the proof), or None)."""
    if ev.get("kind") == "posting":
        return "b", None, None, "unposted", None
    from .runtime import practice_date
    from .states import _moment
    read = _moment(ev.get("read"))
    read_day = practice_date(str(ev.get("read") or "")) if ev.get("read") else ""
    works = sorted(((w, m) for m in cover for w in real_work(work.get(m))), key=lambda wm: wm[0]["at"], reverse=True)
    late = None
    aimed = None
    for w, m in works:
        if w["date"] >= ev["date"]:
            continue
        if not _before_answer(w, read, read_day):
            late = late or dict(w, item=m, read_day=read_day)
            continue
        r = reg.get(m) or {}
        win = _window(conn, r.get("payer_group"), r.get("payer_kind"), w["kind"], cache)
        gap = _days(w["date"], ev["date"])
        if gap is not None and gap <= win:
            if _aimed_at(w, r, ev):
                return "a", dict(w, item=m), win, None, None
            aimed = aimed or dict(w, item=m)
    if aimed:
        late = dict(late or {}, aimed=aimed)
    why = _found_why(ev, cover, reg)
    return ("b", None, None, why, late) if why else ("c", None, None, None, late)


def _rule_text(bucket: str, ev: dict, credit: dict | None, win: int | None, F: str, why: str | None, own: str | None = None,
               late: dict | None = None) -> str:
    """Why a payment counts where it does, in words a person checks by hand. Work on another item of the same service is
    named with that item, so the list opens an item and its proof says where the work is (review rv2-12); work left out
    because the payer's remittance was on file before it is named with the day it was on file (review rv3-money-3), and
    work aimed at another payer than the one that paid is named as such (review E-1)."""
    if bucket == "a" and credit:
        where = f" on item {credit['item']}, another item for this service" if credit.get("item") and own and credit["item"] != own else ""
        return (f"{ev['text']}: {_days(credit['date'], ev['date'])} days after the {WORK_PHRASES.get(credit['kind'], 'work')} of "
                f"{credit['date']} by {credit['who']}{where}, inside the payer's {win}-day answer time")
    after = (f" before its remittance was on file on {late['read_day']} (the {WORK_PHRASES.get(late['kind'], 'work')} of "
             f"{late['date']} came after it)" if late and late.get("read_day") else "")
    if late and late.get("aimed"):
        aim = late["aimed"]
        after += (f" toward the payer that paid (the {WORK_PHRASES.get(aim['kind'], 'work')} of {aim['date']} by {aim['who']} "
                  f"was aimed at another payer)")
    if bucket == "b" and why == "unposted":
        # the rule that decided it (_bucket): work logged before EMA's posting is there and must not read as absent (E-7)
        return (f"{ev['text']}: money on {FOUND_WHY['unposted']}, flagged by RemitWatch on {F}; the payer had paid it before "
                f"RemitWatch found it unposted, and posting it in EMA is bookkeeping, never money work in RemitWatch brings")
    if bucket == "b":
        return (f"{ev['text']}: money on {FOUND_WHY.get(why or '', 'something your own systems missed')}, flagged by RemitWatch on {F}, "
                f"with no work in RemitWatch inside the payer's answer time{after}")
    return f"{ev['text']}: after RemitWatch flagged it on {F}, with no work recorded in RemitWatch inside the payer's answer time{after}"


# --------------------------------------------------------------------------- what the figures keep for archived bills
def _saved(conn: sqlite3.Connection) -> dict[str, dict]:
    """What the last refresh kept of each item's money and work (results_money)."""
    if not _table(conn, "results_money"):
        return {}
    return {fid: _json(data) for fid, data in conn.execute("SELECT finding_id, data FROM results_money")}


def _archived(conn: sqlite3.Connection, reg: dict, saved: dict) -> set[str]:
    """The items whose bill the archive (remitwatch.archive) has taken out of the store: their claims, lines, history and
    the item itself are gone, so their money and work are what the last refresh before the archive kept."""
    if not saved or not _table(conn, "archive_bills"):
        return set()
    from .states import bill_of
    bills: dict[str, list] = defaultdict(list)
    for fid in saved:
        b = bill_of(((reg.get(fid) or {}).get("item") or {}).get("patient_control_number"))
        if b:
            bills[b].append(fid)
    out: set[str] = set()
    for part in _chunks(sorted(bills)):
        conn.execute("DROP TABLE IF EXISTS temp.rs_ab")
        conn.execute("CREATE TEMP TABLE rs_ab (bill TEXT PRIMARY KEY)")
        conn.executemany("INSERT OR IGNORE INTO temp.rs_ab VALUES (?)", [(b,) for b in part])
        for (b,) in conn.execute("SELECT a.bill FROM archive_bills a JOIN temp.rs_ab k ON k.bill = a.bill"):
            out.update(bills.get(b, []))
    _drop(conn, "rs_ab")
    return out


def save_money(conn: sqlite3.Connection, att: dict) -> dict:
    """Keep each item's money and work as this refresh worked them out (results_money), so the figures of an item whose
    bill the archive takes later stay what they were: never a dollar dropped because the rows behind it moved out. Only
    rows that changed are written; an archived item's row is never touched. Returns the counts."""
    ensure_schema(conn)
    if att.get("errors"):
        # part of the money could not be worked out this time: what was kept stays as it was (never a saved dollar
        # replaced by a gap); the next run that works everything out brings it up to date
        return {"written": 0, "removed": 0, "skipped": "errors"}
    keep = set(att.get("archived") or ())
    have = {fid: data for fid, data in conn.execute("SELECT finding_id, data FROM results_money")}
    now: dict[str, str] = {}
    members = att.get("group_members") or {}
    for fid in set(att["items"]) | {f for f, ws in att["work"].items() if ws} | set(att.get("mark_back") or ()):
        if fid in keep:
            continue
        rep = att["groups"].get(fid)
        rec = {"money": att["items"].get(fid), "work": att["work"].get(fid) or [], "rep": rep,
               "members": members.get(rep) if rep else None, "answered": att["answered"].get(fid),
               "denied_again": att["denied_again"].get(fid), "mark_back": fid in set(att.get("mark_back") or ())}
        now[fid] = json.dumps(rec, separators=(",", ":"), sort_keys=True, default=str)
    at = _now()
    write = [(fid, at, data) for fid, data in now.items() if have.get(fid) != data]
    gone = [fid for fid in have if fid not in now and fid not in keep]
    conn.executemany("INSERT OR REPLACE INTO results_money (finding_id, at, data) VALUES (?,?,?)", write)
    conn.executemany("DELETE FROM results_money WHERE finding_id=?", [(f,) for f in gone])
    return {"written": len(write), "removed": len(gone), "kept_archived": len(keep)}


def attribute(conn: sqlite3.Connection, today: Any = None, *, registry: dict | None = None, errors: list | None = None,
              keep_events: int = 12) -> dict:
    """The top line, item by item. Each payment record goes to the earliest item that covers it and was flagged before it;
    items that share a record form a group (the line counted once in the lift and the outcomes). Returns {'items':
    {finding id: {'a', 'b', 'c', 'returned', 'taken_back', 'events', 'members', 'F', 'first_money'}}, 'groups': {finding
    id: the group's earliest item}, 'group_members', 'group_money', 'work': {finding id: [...]}, 'denied_again': {finding
    id: date}, 'answered': {finding id: 'win'|'loss'}, 'mark_back': [...], 'archived': [...], 'candidates': n, 'newest':
    day, 'errors': [...]}. An item whose bill the archive took keeps the money and work the last refresh saw."""
    t = _today(today)
    errors = errors if errors is not None else []
    reg = registry if registry is not None else load_registry(conn)
    saved = _saved(conn)
    archived = _archived(conn, reg, saved)
    items = {fid: r for fid, r in reg.items() if r["returnable"] and r["F"] and fid not in archived}
    newest = _newest_data(conn)
    work = work_of(conn, [f for f in reg if f not in archived])
    for fid in archived:
        work[fid] = list(saved[fid].get("work") or [])
    # a routine-rate review's money is its claims': each claim is worked out as an item of its own (_pattern_claims; its
    # first-flag day and its payer's records, _pattern_facts), in the review's group, then folded into the review
    subs, sub_of = _pattern_claims(items)
    hit = _candidates(conn, dict(items, **subs))
    subs = {c: r for c, r in subs.items() if c in hit}
    sub_of = {c: f for c, f in sub_of.items() if c in subs}
    cands = sorted(hit | set(sub_of.values()))
    facts = _facts(conn, [(subs.get(f) or items[f])["item"] for f in sorted(hit)], t, errors)
    _pattern_facts(subs, facts)
    plain_items = items
    items = dict(items, **subs)
    regx = dict(reg, **subs) if subs else reg
    for c, f in sub_of.items():
        work[c] = work.get(f) or []
    _via835(conn, facts)
    _plb_taken(conn, facts)
    # one group per set of items that share a payment record (union by the records' identities)
    parent: dict[str, str] = {}

    def find(x: str) -> str:
        while parent.setdefault(x, x) != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[max(ra, rb)] = min(ra, rb)
    first_of: dict[tuple, str] = {}
    for fid in cands:
        find(fid)
        fx = facts.get(fid) or {}
        for x in fx.get("rows", []):
            union(fid, first_of.setdefault(_row_id(x), fid))
        for p in fx.get("pays", []):
            union(fid, first_of.setdefault(_pay_id(p), fid))
    for c, f in sub_of.items():
        union(c, f)
    members: dict[str, list] = defaultdict(list)
    claim_of: dict[tuple, list] = defaultdict(list)
    for fid in cands:
        members[find(fid)].append(fid)
        fx = facts.get(fid) or {}
        for x in fx.get("rows", []):
            claim_of[_row_id(x)].append(fid)
        for p in fx.get("pays", []):
            claim_of[_pay_id(p)].append(fid)
    found = _found_postings(conn, plain_items)
    out_items: dict[str, dict] = {}
    group_of: dict[str, str] = {}
    group_members: dict[str, list] = {}
    record_days: dict[str, list] = {}
    item_events: dict[str, list] = {}
    cache: dict = {}
    denied_again: dict[str, str] = {}
    answered: dict[str, str] = {}

    def settle(fid: str, evs: list[dict]) -> None:
        r = items.get(fid) or regx[fid]
        stack: list[list] = []          # [record, cents still counted, id of the payment that holds it], newest on top
        took = 0                        # money paid before the flag, taken back after it, not paid back yet (never counted)
        owed: list[list] = []           # [record, cents]: counted money the payer took back on a later day, not paid back yet
        kept: list[dict] = []
        paid_day = {e["id"]: e["date"] for e in evs if e["cents"] > 0}

        def phase(e: dict) -> int:
            # on one day, first what the payer takes back of money it paid on an earlier day (a reversal of that payment, or
            # of money paid before the flag), then its payments, then what else it takes back. A reprocessing (the old payment
            # reversed and a new one paid on one remittance) so has the new payment pay the old money back, in the weaker of
            # the two payments' groups, and the reversed payment is never what stands (review rv3-money-2); money taken back
            # with no payment named nets with the same day's payments (review rv2-5)
            if e["cents"] > 0:
                return 1
            if e.get("before_flag") or paid_day.get(e.get("reverses"), e["date"]) < e["date"]:
                return 0
            return 2

        def take(i: int, need: int, day: str) -> int:
            entry = stack[i]
            use = min(need, entry[1])
            entry[1] -= use
            if entry[0]["date"] < day:
                owed.append([entry[0], use])        # counted on an earlier day: owed until a later payment pays it back
            if entry[1] == 0:
                del stack[i]
            return use
        for e in sorted(evs, key=lambda e: (e["date"], phase(e), str(e["id"]))):
            rec = {k: v for k, v in e.items() if k not in MATCH_KEYS}
            if e["cents"] > 0:
                cover = [m for m in (e.get("covers") or [fid]) if m in regx] or [fid]
                b, credit, win, why, late = _bucket(conn, e, cover, regx, work, cache)
                mine = {"bucket": b, "work_kind": credit["kind"] if credit else None, "work_who": credit["who"] if credit else None,
                        "work_date": credit["date"] if credit else None}
                # money paid before the flag that the payer took back earlier: a later payment first pays that back, and only
                # what it brings beyond it is new money (a reprocessing split over two remittances counts as one on the same day)
                repay = min(took, e["cents"])
                took -= repay
                rest = e["cents"] - repay
                # then money counted after the flag that the payer took back on an earlier day, the weakest group's first, in the
                # weaker of the two payments' groups: a reprocessing never turns money the payer paid before anyone worked the
                # item into money the work brought (review rv2-5), and money paid again after the payer's answer time is never
                # RemitWatch's because the money it pays back once was (review rv3-money-1)
                back = 0
                while rest > 0 and owed:
                    j = min(range(len(owed)), key=lambda k: (STRENGTH.get(owed[k][0].get("bucket"), 0), -k))
                    src, amt = owed[j]
                    use = min(rest, amt)
                    first_paid = src.get("paid_on") or src["date"]
                    was = src.get("bucket")
                    if STRENGTH.get(b, 0) < STRENGTH.get(was, 0):
                        credit_of, how = mine, (f"counted as this payment is ({BUCKET_LABELS.get(b, '')}), not as that money was "
                                                f"({BUCKET_LABELS.get(was, '')})")
                    else:
                        credit_of = {k: src.get(k) for k in mine}
                        how = f"counted as that money was ({BUCKET_LABELS.get(was, '')})"
                    part = dict(rec, **credit_of, cents=use, repaid_cents=0, restored=True, paid_on=first_paid,
                                rule=f"{e['text']}: {usd(use)} of it pays back money the payer had first paid on {first_paid} and "
                                     f"taken back, {how}")
                    kept.append(part)
                    stack.append([part, use, e["id"]])
                    rest -= use
                    back += use
                    owed[j][1] -= use
                    if owed[j][1] == 0:
                        del owed[j]
                rule = _rule_text(b, e, credit, win, r["F"], why, own=fid, late=late)
                if repay:
                    rule += f"; {usd(repay)} of it only paid back money the payer had paid before the flag and taken back"
                if back:
                    rule += f"; {usd(back)} of it paid back money the payer had paid after the flag and taken back"
                rec.update(mine, rule=rule, repaid_cents=repay)
                kept.append(rec)
                if rest > 0:
                    stack.append([rec, rest, e["id"]])
            else:
                need = -e["cents"]
                if e.get("before_flag"):
                    took += need        # money paid before the flag: never counted, so nothing counted is taken for it
                    need = 0
                target = e.get("reverses")
                # the payment it reverses first, newest part first (review rv3-money-1), then the newest money
                i = len(stack) - 1
                while need > 0 and target is not None and i >= 0:
                    if stack[i][2] == target:
                        need -= take(i, need, e["date"])
                    i -= 1
                while need > 0 and stack:
                    need -= take(len(stack) - 1, need, e["date"])
                took += need
                rec.update(bucket=None, rule=e["text"])
                kept.append(rec)
        left = {id(entry[0]): entry[1] for entry in stack}
        split = {b: 0 for b in BUCKETS}
        for rec in kept:
            if rec["cents"] > 0:
                rec["counted_cents"] = left.get(id(rec), 0)
                split[rec["bucket"]] += rec["counted_cents"]
        # the day each counted dollar was first paid (a payment that pays back money taken back carries that money's day):
        # what the lift asks of the work, which never brought money paid before it (review rv3-money-4)
        firsts = [rec.get("paid_on") or rec["date"] for rec in kept if (rec.get("counted_cents") or 0) > 0]
        rep = group_of.get(fid, fid)
        # every counted dollar with what the figures split it by (week, month, work, person): the events kept for display
        # stop at keep_events, the figures never do (review rv2-6)
        money_events = [{k: rec.get(k) for k in MONEY_EVENT_KEYS} for rec in kept if (rec.get("counted_cents") or 0) > 0]
        out_items[fid] = dict(split, returned=sum(split.values()), taken_back=took, events=kept[:keep_events], n_events=len(kept),
                              money_events=money_events, members=sorted(group_members.get(rep) or [fid]), F=r["F"],
                              first_money=min(firsts) if firsts else None)
        item_events[fid] = list(evs)

    for root, mem in members.items():
        rep = min(mem, key=lambda m: (items[m]["F"], m))
        rows: dict = {}
        pays: dict = {}
        for m in mem:
            group_of[m] = rep
            fx = facts.get(m) or {}
            for x in fx.get("rows", []):
                rows.setdefault(_row_id(x), dict(x))
            for p in fx.get("pays", []):
                pays.setdefault(_pay_id(p), p)
        group_members[rep] = sorted(mem)

        def early(rid: tuple, d: str) -> bool:
            # a record of a routine-rate review's claim dated on or before that claim's own flag (its own payment)
            cov = claim_of.get(rid) or []
            return bool(cov) and all(c in sub_of and d <= items[c]["F"] for c in cov)
        record_days[rep] = sorted({str(x.get("date") or "")[:10] for rid, x in rows.items() if _amount(x) and x.get("date")
                                   and not early(rid, str(x.get("date") or "")[:10])}
                                  | {str(p.get("posted") or "")[:10] for pid, p in pays.items() if int(p.get("cents") or 0) and p.get("posted")
                                     and not early(pid, str(p.get("posted") or "")[:10])})
        _pair_group(rows)
        per = _assign_events(rows, pays, claim_of, items)
        for m in mem:
            if m in found:
                per[m].extend(found[m])
        for m, evs in per.items():
            if evs:
                settle(m, evs)
        group_evs = [e for evs in per.values() for e in evs]
        # worked items answered again: money on the line after the first work (a win), or a denial after it and no money (a
        # loss). Bookkeeping (a payment marked posted) is not work that asks the payer anything.
        for m in mem:
            ws = real_work(work.get(m))
            if not ws:
                continue
            w0 = ws[0]["date"]
            # a payment its reversal took back is no answer won (review rv2-5 counts the pair; it never was one)
            paid_after = any(e["cents"] > 0 and e["date"] > w0 and not e.get("reversed") for e in group_evs)
            denied = None
            for x in rows.values():
                d = str(x.get("date") or "")[:10]
                if d > w0 and x.get("status") != "22" and not x.get("reversed_by") and _amount(x) == 0 and (
                        x.get("status") == "4" or any(g in ("CO", "OA", "PI") and (a or 0) > 0 for g, _rc, a in (x.get("adj") or []))):
                    denied = min(denied or d, d)
            if denied:
                denied_again[m] = denied
            if paid_after:
                answered[m] = "win"
            elif denied:
                answered[m] = "loss"
    _fold_patterns(sub_of, items, out_items, item_events, group_of, group_members, record_days, answered, denied_again, work,
                   keep_events)
    # an unposted payment found posted, on an item no 835 or EMA line ties to another
    for fid, evs in found.items():
        if fid not in group_of:
            group_of[fid], group_members[fid] = fid, [fid]
            settle(fid, list(evs))

    def group_money(rep: str) -> int:
        return sum((out_items.get(m) or {}).get("returned", 0) for m in group_members.get(rep, [rep]))
    # a person who marked an item Paid, where no payment record of its group shows any money after its flag (paid or taken
    # back): their amount, on their day (one mark per group, the earliest-raised marked item's, so two people marking the
    # same line Paid count it once). Only items whose line can bring money back: a refund to sign, a fee or takeback item
    # and an unposted payment (whose money is found by its posting) are never money a payer returned. A mark on a group
    # whose records after the flag came to nothing (the payer paid and took it back) is listed apart, never counted.
    marks: dict[str, tuple] = {}
    mark_back: list[str] = []
    if _fx(conn):
        resolved = [fid for fid, r in reg.items() if r.get("last_status") == "resolved" and r["F"] and fid not in archived
                    and r.get("category") in RETURN_CATEGORIES and r.get("signal") != "REMIT_NOT_POSTED"]
        for part in _chunks(sorted(resolved)):
            _temp_ids(conn, "rs_pm", part)
            for fid, rc, rd, auto in conn.execute("""SELECT finding_id, recovered_cents, recovered_date, auto_note FROM findings
                                                     WHERE status='resolved' AND finding_id IN (SELECT id FROM temp.rs_pm)"""):
                r = reg[fid]
                if auto or not (rc or 0) > 0 or not rd or str(rd)[:10] <= r["F"]:
                    continue
                rep = group_of.get(fid, fid)
                if group_money(rep):
                    continue
                if any(d > r["F"] for d in record_days.get(rep, ())):
                    mark_back.append(fid)
                    continue
                e = {"id": ("mark", fid), "date": str(rd)[:10], "cents": int(rc), "kind": "mark", "source": "person",
                     "payer": r.get("payer_group") or "", "group": None, "covers": [fid],
                     "text": f"Marked Paid ({usd(rc)}) on {str(rd)[:10]} by a person; no payment record shows it yet"}
                if rep not in marks or (r["F"], fid) < marks[rep][0]:
                    marks[rep] = ((r["F"], fid), e)
        _drop(conn, "rs_pm")
    for rep, ((_f, fid), e) in marks.items():
        group_of.setdefault(fid, rep)
        group_members.setdefault(rep, [fid])
        settle(fid, list(item_events.get(fid) or []) + [e])
    # the items whose bill the archive took: what the last refresh before it saw
    for fid in sorted(archived):
        s = saved.get(fid) or {}
        rep = s.get("rep") or fid
        group_of.setdefault(fid, rep)
        group_members.setdefault(rep, sorted(s.get("members") or [fid]))
        if isinstance(s.get("money"), dict):
            out_items[fid] = s["money"]
        if s.get("answered"):
            answered[fid] = s["answered"]
        if s.get("denied_again"):
            denied_again[fid] = s["denied_again"]
        if s.get("mark_back"):
            mark_back.append(fid)
    money_of_group = {rep: group_money(rep) for rep in group_members}
    return {"items": out_items, "groups": group_of, "group_members": group_members, "group_money": money_of_group, "work": work,
            "denied_again": denied_again, "answered": answered, "mark_back": sorted(set(mark_back)), "archived": sorted(archived),
            "candidates": sum(1 for c in cands if c not in sub_of), "newest": newest, "errors": errors}


# ------------------------------------------------------------------------------------------------------------- lift
def _band(F: str, today: str) -> str:
    d = _days(F, today) or 0
    for lim, label in AGE_BANDS:
        if lim is None or d <= lim:
            return label
    return AGE_BANDS[-1][1]


def _pattern(r: dict) -> tuple:
    return (r.get("payer_group") or "", r.get("procedure_code") or "", str(r.get("carc") or r.get("signal") or ""))


def _worked_before_money(att: dict, mem: list[str]) -> bool:
    """Whether a group was worked before its money came: work that can bring money (not bookkeeping such as a payment
    marked posted) dated before the group's first counted payment, or any such work when nothing came. Work recorded after
    the money (marking it posted, logging the payment) never makes an item 'worked' in the comparison: it would credit the
    work with money that came first."""
    firsts = [(att["items"].get(m) or {}).get("first_money") for m in mem]
    first = min((f for f in firsts if f), default=None)
    ws = [w for m in mem for w in real_work(att["work"].get(m))]
    return any(w["date"] < first for w in ws) if first else bool(ws)


def lift(reg: dict, att: dict, today: Any = None) -> dict:
    """Worked against unworked, among the items that can bring money back: the share that brought money in each pattern
    (payer group x code x reason) and age band since the flag, the worked items' money against what the unworked rate
    predicts for them (the pattern's own rate when it has MIN_STRATUM unworked cases, else payer group x reason, else the
    age band, else every unworked item), and Z: the share paid among the unworked items the comparison used. An item is
    worked when it was worked before its money came (_worked_before_money)."""
    t = _today(today)
    groups = att["groups"]
    money = att["items"]
    pop = []
    for fid, r in reg.items():
        if not r["returnable"] or not r["F"]:
            continue
        rep = groups.get(fid)
        if rep is not None and rep != fid:
            continue            # its money is its group's: the group is counted once, by its earliest item
        mem = (att.get("group_members") or {}).get(fid) or [fid]
        worked = _worked_before_money(att, mem)
        ret = int((att.get("group_money") or {}).get(fid, (money.get(fid) or {}).get("returned") or 0) or 0)
        stake = max(int(reg[m].get("flagged_cents") or 0) for m in mem if m in reg) if mem else 0
        pat = _pattern(r)
        band = _band(r["F"], t)
        pop.append({"fid": fid, "worked": worked, "paid": ret > 0, "ret": ret, "stake": max(stake, 0),
                    "keys": ((pat[0], pat[1], pat[2], band), (pat[0], pat[2], band), (band,), ())})
    levels: list[dict] = [defaultdict(lambda: [0, 0, 0, 0]) for _ in range(4)]       # n, paid, stake, returned
    for p in pop:
        if p["worked"]:
            continue
        for i, k in enumerate(p["keys"]):
            s = levels[i][k]
            s[0] += 1
            s[1] += int(p["paid"])
            s[2] += p["stake"]
            s[3] += p["ret"]
    worked = [p for p in pop if p["worked"]]
    unworked = [p for p in pop if not p["worked"]]
    pred_n = pred_cents = 0.0
    used: set = set()
    level_used = Counter()
    for p in worked:
        for i, k in enumerate(p["keys"]):
            s = levels[i].get(k)
            if s and s[0] >= (MIN_STRATUM if i < 3 else 1):
                pred_n += s[1] / s[0]
                pred_cents += p["stake"] * (s[3] / s[2]) if s[2] else 0
                used.add((i, k))
                level_used[i] += 1
                break
    matched = [p for p in unworked if any((i, k) in used for i, k in enumerate(p["keys"]))]
    zpop = matched if worked else unworked
    z_n, z_k = len(zpop), sum(1 for p in zpop if p["paid"])
    w_n, w_k = len(worked), sum(1 for p in worked if p["paid"])
    u_n, u_k = len(unworked), sum(1 for p in unworked if p["paid"])
    w_ret = sum(p["ret"] for p in worked)

    def entries(ps: list) -> list:
        return sorted(([p["fid"], p["ret"]] for p in ps), key=lambda x: (-x[1], x[0]))
    lists = {"lift:worked": entries(worked), "lift:worked:paid": entries([p for p in worked if p["paid"]]),
             "lift:unworked": entries(unworked), "lift:unworked:paid": entries([p for p in unworked if p["paid"]]),
             "lift:z": entries(zpop), "lift:z:paid": entries([p for p in zpop if p["paid"]])}
    return {"lists": lists,
            "worked": {"n": w_n, "paid": w_k, "rate": _pct(w_k, w_n), "returned_cents": w_ret, "stake_cents": sum(p["stake"] for p in worked)},
            "unworked": {"n": u_n, "paid": u_k, "rate": _pct(u_k, u_n), "returned_cents": sum(p["ret"] for p in unworked),
                         "stake_cents": sum(p["stake"] for p in unworked)},
            "predicted_paid": round(pred_n, 1), "predicted_cents": int(round(pred_cents)),
            "incremental_cents": int(round(w_ret - pred_cents)), "z": _pct(z_k, z_n), "z_n": z_n, "z_paid": z_k,
            "enough": w_n >= MIN_RATE_N and u_n >= MIN_RATE_N,
            "levels_used": {["pattern and age", "payer group and reason", "age band", "every unworked item"][i]: n for i, n in level_used.items()},
            "basis": (f"Worked items: {w_k} of {w_n} brought money. Similar items nobody worked: {u_k} of {u_n}. "
                      f"Matched by payer group, code and reason in the same age band since the flag (a wider pattern where "
                      f"fewer than {MIN_STRATUM} unworked items match).")}


# ------------------------------------------------------------------------------------------------------ the figures
def _sum_rows(rows: list[tuple], key: Callable) -> list[dict]:
    agg: dict = defaultdict(lambda: {"n": 0, "cents": 0, "a": 0, "b": 0, "c": 0})
    for fid, it in rows:
        k = key(fid, it)
        if k is None:
            continue
        s = agg[k]
        s["n"] += 1
        s["cents"] += it["returned"]
        for b in BUCKETS:
            s[b] += it[b]
    return sorted(({"key": k, **v} for k, v in agg.items()), key=lambda r: (-r["cents"], str(r["key"])))


def _money_events(it: dict) -> list[dict]:
    """Every counted dollar of an item (attribute's money_events). An item an older build saved (an archived bill's money)
    kept only the events it showed, the first twelve by day: what its split counts beyond them is dated on the last day
    those events show (the dollars left out were paid on it or later), in its own group with the last credit of that group,
    and marked an older build's, so every figure split by day, work or person still adds up to the item's own split (owner's
    rule 1; review rv3-money-5)."""
    evs = it.get("money_events")
    if evs is not None:
        return list(evs)
    shown = list(it.get("events") or [])
    out = [e for e in shown if int(e.get("counted_cents") or 0) > 0]
    last_day = max((str(e.get("date") or "") for e in shown), default="")
    for b in BUCKETS:
        left = int(it.get(b) or 0) - sum(int(e.get("counted_cents") or 0) for e in out if e.get("bucket") == b)
        if left <= 0 or not last_day:
            continue
        like = max((e for e in out if e.get("bucket") == b), key=lambda e: str(e.get("date") or ""), default={})
        out.append({"date": last_day, "bucket": b, "counted_cents": left, "work_kind": like.get("work_kind"),
                    "work_who": like.get("work_who"), "work_date": like.get("work_date"), "restored": None, "paid_on": None,
                    "older_build": True})
    return out


def _by_event(att: dict, reg: dict, key: Callable) -> tuple[list[dict], dict]:
    """Money split by something each counted dollar carries (its week, its month, the kind of work credited, who did it):
    every counted dollar, never only the events kept for display (review rv2-6).
    Returns the rows and {key: [[finding id, cents], ...]} for the lists."""
    agg: dict = defaultdict(lambda: {"cents": 0, "a": 0, "b": 0, "c": 0, "ids": defaultdict(int)})
    for fid, it in att["items"].items():
        for e in _money_events(it):
            c = int(e.get("counted_cents") or 0)
            if c <= 0:
                continue
            k = key(fid, e)
            if k is None:
                continue
            s = agg[k]
            s["cents"] += c
            s[e["bucket"]] += c
            s["ids"][fid] += c
    rows, lists = [], {}
    for k, s in agg.items():
        rows.append({"key": k, "n": len(s["ids"]), "cents": s["cents"], "a": s["a"], "b": s["b"], "c": s["c"]})
        lists[k] = sorted(([f, c] for f, c in s["ids"].items()), key=lambda x: (-x[1], x[0]))
    return sorted(rows, key=lambda r: str(r["key"])), lists


def _money(conn: sqlite3.Connection, reg: dict, att: dict, lf: dict, today: str) -> tuple[dict, dict]:
    items = att["items"]
    rows = sorted(((fid, it) for fid, it in items.items() if it["returned"] > 0), key=lambda x: (-x[1]["returned"], x[0]))
    lists: dict[str, list] = {"returned": [[fid, it["returned"]] for fid, it in rows]}
    for b in BUCKETS:
        lists[f"returned:{b}"] = [[fid, it[b]] for fid, it in sorted(rows, key=lambda x: (-x[1][b], x[0])) if it[b] > 0]
    lists["taken_back"] = [[fid, it["taken_back"]] for fid, it in sorted(items.items(), key=lambda x: (-x[1]["taken_back"], x[0]))
                           if it["taken_back"] > 0]
    # marked Paid by a person, but the payment records after the flag came to nothing (the payer paid and took it back)
    lists["mark_taken_back"] = [[fid, 0] for fid in att.get("mark_back") or []]
    tot = {b: sum(it[b] for _f, it in rows) for b in BUCKETS}
    total = sum(tot.values())
    # the qualifier: Z of the dollars flagged on the items whose money is in (c), at most (c)
    c_flagged = sum(int(reg[f].get("flagged_cents") or 0) for f, it in rows if it["c"] > 0 and f in reg)
    z = lf.get("z")
    # the exact share (paid / n), not the rounded rate shown, so the dollars are not off by the rounding
    y = min(int(round(lf["z_paid"] * c_flagged / lf["z_n"])), tot["c"]) if z is not None and lf.get("z_n") else None
    by_payer = _sum_rows(rows, lambda f, it: (reg.get(f) or {}).get("payer_group") or "Unknown")
    by_signal = _sum_rows(rows, lambda f, it: (reg.get(f) or {}).get("signal") or "")
    for r in by_payer:
        lists[f"returned:payer:{r['key']}"] = [[f, it["returned"]] for f, it in rows if ((reg.get(f) or {}).get("payer_group") or "Unknown") == r["key"]]
    for r in by_signal:
        lists[f"returned:signal:{r['key']}"] = [[f, it["returned"]] for f, it in rows if (reg.get(f) or {}).get("signal") == r["key"]]
    by_action, la = _by_event(att, reg, lambda f, e: e.get("work_kind") or ("found" if e["bucket"] == "b" else "none"))
    by_person, lp = _by_event(att, reg, lambda f, e: (e.get("work_who") or "Not recorded") if e["bucket"] == "a" else None)
    by_week, lw = _by_event(att, reg, lambda f, e: week_of(e["date"]))
    by_month, lm = _by_event(att, reg, lambda f, e: str(e["date"])[:7])
    for k, v in la.items():
        lists[f"returned:action:{k}"] = v
    for k, v in lp.items():
        lists[f"returned:person:{k}"] = v
    for k, v in lw.items():
        lists[f"returned:week:{k}"] = v
    for k, v in lm.items():
        lists[f"returned:month:{k}"] = v
    # the money after work in RemitWatch by month (bucket a): what the return on cost counts, each month opening its own list
    _ma, lma = _by_event(att, reg, lambda f, e: str(e["date"])[:7] if e["bucket"] == "a" else None)
    for k, v in lma.items():
        lists[f"returned:a_month:{k}"] = v
    # from the work to the money: the payments the work brought (a payment that only paid back money taken back is not one)
    gaps = [_days(e["work_date"], e["date"]) for it in items.values() for e in _money_events(it)
            if e.get("bucket") == "a" and e.get("work_date") and not e.get("restored") and not e.get("older_build")
            and (e.get("counted_cents") or 0) > 0]
    first_flag = min((r["F"] for r in reg.values() if r["F"]), default=None)
    # what payers paid beyond the amount flagged (the owner's decision, 2026-11-28): counted in the money returned, shown
    # apart, while each item's own recovered figure stops at the amount flagged
    above = [(fid, it["returned"] - int((reg.get(fid) or {}).get("flagged_cents") or 0)) for fid, it in rows
             if int((reg.get(fid) or {}).get("flagged_cents") or 0) > 0]
    above = sorted(((f, c) for f, c in above if c > 0), key=lambda x: (-x[1], x[0]))
    lists["above_flagged"] = [[f, c] for f, c in above]
    out = {"returned_cents": total, "a_cents": tot["a"], "b_cents": tot["b"], "c_cents": tot["c"], "items": len(rows),
           "above_flagged_cents": sum(c for _f, c in above), "above_flagged_items": len(above),
           "a_items": len(lists["returned:a"]), "b_items": len(lists["returned:b"]), "c_items": len(lists["returned:c"]),
           # the items with money that came back with no work in RemitWatch in time, each once (an item can hold both)
           "bc_items": len({f for f, _c in lists["returned:b"]} | {f for f, _c in lists["returned:c"]}),
           "taken_back_cents": sum(it["taken_back"] for it in items.values()), "taken_back_items": len(lists["taken_back"]),
           "mark_taken_back_items": len(lists["mark_taken_back"]),
           "anyway": {"cents": y, "rate": z, "n": lf.get("z_n"), "paid": lf.get("z_paid"), "c_flagged_cents": c_flagged,
                      "enough": bool(lf.get("z_n") and lf["z_n"] >= MIN_RATE_N),
                      "basis": (f"Similar items with no work were paid at {round((z or 0) * 100)}% ({lf.get('z_n')} items); that share "
                                f"of the {usd(c_flagged)} flagged on the items that came back with no work, at most what they brought "
                                f"back ({usd(tot['c'])})") if z is not None else "Not enough similar items yet"},
           "by_payer": by_payer[:40], "by_signal": by_signal[:40], "by_action": by_action, "by_person": by_person,
           "by_week": by_week, "by_month": by_month, "median_days_work_to_money": _median(gaps), "first_flag": first_flag,
           "rules": {b: BUCKET_LABELS[b] for b in BUCKETS}}
    return out, lists


def _money_items_count(att: dict) -> int:
    return sum(1 for it in att["items"].values() if it["returned"] > 0)


def _work_done(conn: sqlite3.Connection, reg: dict, att: dict, today: str) -> tuple[dict, dict]:
    """Items worked by kind of work, the faxes sent (pages), by person and by week; items let go with a reason and items
    accepted by the owner's policy or a hide rule."""
    work = att["work"]
    by_kind: dict = defaultdict(lambda: {"items": set(), "n": 0, "pages": 0})
    by_person: dict = defaultdict(lambda: {"items": set(), "n": 0})
    by_week: dict = defaultdict(lambda: defaultdict(int))
    fax_pages: dict = defaultdict(int)
    for fid, ws in work.items():
        for w in ws:
            s = by_kind[w["kind"]]
            s["items"].add(fid)
            s["n"] += 1
            s["pages"] += w.get("pages") or 0
            p = by_person[w["who"]]
            p["items"].add(fid)
            p["n"] += 1
            by_week[week_of(w["date"])][w["kind"]] += 1
            if w["kind"] == "fax":
                fax_pages[str(w["date"])[:7]] += w.get("pages") or 0
    lists = {f"work:{k}": [[f, 0] for f in sorted(v["items"])] for k, v in by_kind.items()}
    lists.update({f"work:person:{k}": [[f, 0] for f in sorted(v["items"])] for k, v in by_person.items()})
    let_go, policy = [], []
    if _fx(conn):
        has_ev = _table(conn, "finding_events")
        cats = ",".join("?" * len(RETURN_CATEGORIES))
        if has_ev:
            let_go = [r[0] for r in conn.execute(f"""SELECT f.finding_id FROM findings f WHERE f.status IN ('dismissed','lost')
                    AND f.category IN ({cats}) AND EXISTS (SELECT 1 FROM finding_events e WHERE e.finding_id=f.finding_id
                    AND e.kind='manual' AND e.to_status IN ('dismissed','lost') AND COALESCE(e.note,'') <> '')""", RETURN_CATEGORIES)]
        # accepted by the owner's policy or a hide rule: never a person's own decision in EMA (STAFF_DECISION_RULES), counted
        # with the staff's decisions (the mend of 3 Dec 2026)
        fc = set(_cols(conn, "findings"))
        staff, sargs = ((f" AND COALESCE(state_rule, '') NOT IN ({','.join('?' * len(STAFF_DECISION_RULES))})", STAFF_DECISION_RULES)
                        if "state_rule" in fc else ("", ()))
        policy = [r[0] for r in conn.execute(f"""SELECT finding_id FROM findings WHERE work_state='accepted' AND category IN ({cats})
                    AND status NOT IN ('dismissed','lost'){staff}""", RETURN_CATEGORIES + sargs)] if "work_state" in fc else []
        if has_ev:
            hidden = {r[0] for r in conn.execute(f"""SELECT DISTINCT f.finding_id FROM findings f JOIN finding_events e ON e.finding_id=f.finding_id
                    WHERE e.kind='hidden' AND f.status='dismissed' AND f.category IN ({cats})""", RETURN_CATEGORIES)}
            policy = sorted(set(policy) | hidden)
            let_go = sorted(set(let_go) - hidden)
    lists["work:let_go"] = [[f, 0] for f in sorted(let_go)]
    lists["work:policy"] = [[f, 0] for f in sorted(policy)]
    worked_items = sorted({f for f, ws in work.items() if ws})
    lists["work:any"] = [[f, 0] for f in worked_items]
    out = {"kinds": [{"key": k, "label": WORK_KINDS.get(k, k), "items": len(v["items"]), "n": v["n"], "pages": v["pages"]}
                     for k, v in sorted(by_kind.items(), key=lambda kv: -len(kv[1]["items"]))],
           "people": [{"key": k, "items": len(v["items"]), "n": v["n"]} for k, v in sorted(by_person.items(), key=lambda kv: -kv[1]["n"])],
           "weeks": [{"week": w, **dict(v)} for w, v in sorted(by_week.items()) if w][-26:],
           "let_go": len(let_go), "policy": len(policy), "worked_items": len(worked_items),
           "fax_pages_by_month": dict(sorted(fax_pages.items())),
           "faxes_sent": by_kind["fax"]["n"] if "fax" in by_kind else 0, "fax_pages": by_kind["fax"]["pages"] if "fax" in by_kind else 0}
    return out, lists


def _closure(r: dict, f: dict | None, money: int) -> str | None:
    """Why an item of the open book is closed now, or None while it is open: paid, patient, second payer, owner policy,
    let go by a person, expired, otherwise settled, or no longer listed. A row the detection run keeps stale is on no list
    (every list asks for live rows): whatever state it was stored with, it is no longer listed, closed as paid when money
    came back on it, else gone; never still open (replay-fix-2a A4: a second payer's bill a person sent, kept stale once the
    payer paid, was counted 'Still open: Work now' with no list holding it)."""
    if f is None:
        return "paid" if money > 0 else "gone"
    ws, st = f.get("work_state"), f.get("status")
    basis = str(f.get("state_basis") or "").lower()
    outcome = str(f.get("ema_outcome") or "")
    rule = str(f.get("state_rule") or "")
    if ws in OPEN_STATES or ws == "cant_check" or ws is None:
        if f.get("stale"):
            return "paid" if money > 0 else "gone"
        # paid too much (24 Dec 2026, remitwatch.refunds): on the refunds list or a posting to fix, nothing left to get back
        return "overpaid" if rule in OVERPAID_RULES else None
    if str(f.get("state_rule") or "") in REPORT_RULES:
        # a person said it was listed by mistake (remitwatch.mistakes): counted apart, never paid, let go or lost. A payment
        # that came after a waiting report closed it as Paid on the run's own proof (auto_closed): that one is paid
        return "reported"
    if st == "resolved" and not money and basis.startswith("marked done by"):
        return "done"           # a person's Done on a patient-group denial (the owner's decision 2): no money, never a payment
    if basis.startswith("paid by the patient") and not money:
        return "patient_paid"   # billed to the patient, and EMA shows the patient's payment
    if st == "resolved" or money > 0 or outcome.startswith("paid_after"):
        return "paid"
    if ws == "accepted":
        if str(f.get("state_rule") or "") in STAFF_DECISION_RULES and st not in ("dismissed", "lost"):
            # a person's decision in EMA (a write-off they posted, a decision not to appeal in the billing note): theirs,
            # counted with the staff's decisions, never the owner's policy (the mend of 3 Dec 2026)
            return "staff"
        # a hide rule (a payer's, or the owner's rule for a code from every payer) is a policy, never a person's let go
        return "let_go" if st in ("dismissed", "lost") and "hidden by the rule" not in basis else "policy"
    if ws == "expired":
        return "expired"
    if rule in OVERPAID_RULES:
        return "overpaid"       # its words can name the patient or another payer: whose money it is, never who settled it
    if rule == "share_written_off_in_ema":
        # the patient's share EMA's posting rule wrote off with nobody's decision (states.patient_side_in_ema): given up, never
        # "moved to the patient" (its words name the patient's share)
        return "given_up"
    if rule == "patient_settled_in_ema":
        return "other"          # EMA's line closed and its A/R holds nothing for it: settled, by no one rule can name
    if outcome == "patient" or "patient" in basis:
        return "patient"
    if "second payer" in basis or "secondary" in basis or "another payer" in basis or "other payer" in basis:
        return "secondary"
    return "other"


# the state rules of a person's report that an item was listed by mistake (remitwatch.mistakes.RULES, written out here so
# this module reads them without importing the API's side)
REPORT_RULES = ("person_reported", "person_reported_waiting", "person_reported_follow_up", "person_reported_answered")
# the state rules of a person's decision in EMA that the staff's figure counts (settled.STAFF_RULES and DECIDED_RULES: a
# write-off a person posted, a charge removed, a decision not to appeal in the billing note), written out here as REPORT_RULES
# are (tests/test_sweep_fix.py holds the two lists equal)
STAFF_DECISION_RULES = ("staff_writeoff", "patient_share_written_off", "charge_removed", "decided_no_appeal")
# the state rules of money paid too much, on any list (remitwatch.refunds)
OVERPAID_RULES = frozenset(refunds.REFUND_RULES + refunds.POSTING_RULES + (refunds.INSURER_ASKS,))
CLOSURE_LABELS = {"reported": "Listed by mistake (a person said it was already worked or paid)",
                  "overpaid": "Paid too much (nothing left to get back)",
                  "paid": "Paid", "patient": "Moved to the patient", "patient_paid": "Paid by the patient after billing",
                  "done": "Marked done by a person", "secondary": "Settled by another payer", "policy": "Owner policy or hide rule",
                  "given_up": "Written off in EMA with no decision (counted as given up without a decision)",
                  "staff": "A person's decision in EMA (a write-off, or no appeal)",
                  "let_go": "Let go by a person", "expired": "Expired",
                  "other": "Otherwise settled (paid before the flag, or the same service listed twice)",
                  "gone": "No longer listed"}


def _outcomes(conn: sqlite3.Connection, reg: dict, att: dict, today: str) -> tuple[dict, dict]:
    """The open book: every item that was ever Work now or Waiting. How many are closed now and why, how many cannot be
    checked and why, how many were worked and wait with no money yet (and for how long), how many were worked and denied
    again, and the win rate by kind of work and by pattern."""
    book = {fid: r for fid, r in reg.items() if r.get("ever_open") and (r["returnable"])}
    cur: dict[str, dict] = {}
    if book and _fx(conn):
        fc = _cols(conn, "findings")
        sel = [c for c in ("finding_id", "work_state", "status", "state_basis", "ema_outcome", "follow_up_on", "stale", "state_rule") if c in fc]
        for part in _chunks(sorted(book)):
            _temp_ids(conn, "rs_o", part)
            for r in conn.execute(f"SELECT {', '.join(sel)} FROM findings WHERE finding_id IN (SELECT id FROM temp.rs_o)"):
                cur[r[0]] = dict(zip(sel, r))
        _drop(conn, "rs_o")
    gm = att.get("group_money") or {}
    money = {fid: gm.get(att["groups"].get(fid, fid), (att["items"].get(fid) or {}).get("returned", 0)) for fid in book}
    closed: dict[str, list] = defaultdict(list)
    cant: dict[str, list] = defaultdict(list)
    still: dict[str, list] = defaultdict(list)       # the book's items still open now, by state
    waiting_no_money, waited = [], []
    for fid, r in book.items():
        f = cur.get(fid)
        why = _closure(r, f, money.get(fid, 0))
        if why:
            closed[why].append(fid)
        elif f and f.get("work_state") == "cant_check":
            basis = str(f.get("state_basis") or "No reason recorded")
            cant[re.split(r"[:.(]", basis, maxsplit=1)[0].strip()[:80] or "No reason recorded"].append(fid)
        else:
            still[(f or {}).get("work_state") if (f or {}).get("work_state") in OPEN_STATES else "unknown"].append(fid)
        ws = real_work(att["work"].get(fid))
        # worked and still open with nothing back yet; an item denied again after the work had its answer (counted apart)
        if ws and f and f.get("work_state") in OPEN_STATES and not f.get("stale") and not money.get(fid) \
                and fid not in att["denied_again"]:
            waiting_no_money.append(fid)
            waited.append(_days(ws[-1]["date"], today))
    n = len(book)
    n_closed = sum(len(v) for v in closed.values())
    worked = [fid for fid in book if real_work(att["work"].get(fid))]
    denied = sorted(fid for fid in worked if fid in att["denied_again"])
    wins = defaultdict(lambda: [0, 0])
    pat = defaultdict(lambda: [0, 0])
    for fid in worked:
        a = att["answered"].get(fid)
        if not a:
            continue
        k = real_work(att["work"][fid])[0]["kind"]
        wins[k][0 if a == "win" else 1] += 1
        p = _pattern(book[fid])
        pat[" x ".join(x for x in p if x) or "Unknown"][0 if a == "win" else 1] += 1
    lists = {f"closed:{k}": [[f, 0] for f in sorted(v)] for k, v in closed.items()}
    lists["closed:any"] = [[f, 0] for f in sorted(fid for v in closed.values() for fid in v)]
    lists.update({f"cant:{k}": [[f, 0] for f in sorted(v)] for k, v in cant.items()})
    lists["cant:any"] = [[f, 0] for f in sorted(fid for v in cant.values() for fid in v)]
    lists.update({f"book:open:{k}": [[f, 0] for f in sorted(v)] for k, v in still.items()})
    lists["waiting_no_money"] = [[f, 0] for f in sorted(waiting_no_money)]
    lists["denied_again"] = [[f, 0] for f in denied]
    lists["book"] = [[f, 0] for f in sorted(book)]
    n_cant = sum(len(v) for v in cant.values())
    out = {"book": n, "closed": n_closed, "closed_rate": _pct(n_closed, n),
           "open_by": [{"key": k, "label": STATE_LABELS.get(k, "Still listed, no state yet"), "n": len(v)}
                       for k, v in sorted(still.items(), key=lambda kv: (kv[0] not in OPEN_STATES, kv[0]))],
           "still_open": sum(len(v) for v in still.values()),
           "closed_by": [{"key": k, "label": CLOSURE_LABELS.get(k, k), "n": len(v), "rate": _pct(len(v), n)}
                         for k, v in sorted(closed.items(), key=lambda kv: -len(kv[1]))],
           "cant_check": n_cant, "cant_rate": _pct(n_cant, n),
           "cant_by": [{"key": k, "n": len(v)} for k, v in sorted(cant.items(), key=lambda kv: -len(kv[1]))][:12],
           "worked": len(worked), "waiting_no_money": len(waiting_no_money), "waiting_no_money_rate": _pct(len(waiting_no_money), len(worked)),
           "waiting_median_days": _median(waited), "denied_again": len(denied), "denied_again_rate": _pct(len(denied), len(worked)),
           "win_by_kind": [{"key": k, "label": WORK_KINDS.get(k, k), "won": v[0], "lost": v[1], "rate": _pct(v[0], v[0] + v[1])}
                           for k, v in sorted(wins.items())],
           "win_by_pattern": [{"key": k, "won": v[0], "lost": v[1], "rate": _pct(v[0], v[0] + v[1])}
                              for k, v in sorted(pat.items(), key=lambda kv: -(kv[1][0] + kv[1][1]))][:15]}
    return out, lists


HOUR_KINDS = ("investigate", "packet", "fax", "duplicate")


def _hours_counts(conn: sqlite3.Connection, att: dict, today: str) -> tuple[dict, dict]:
    """What the hours-saved estimate multiplies: items RemitWatch proved settled or closed by itself, appeal packets built,
    faxes sent, and repeat listings folded into one item. Each count with how many items it is on (the list a count opens
    holds the items), and dated by week (by_week: the minutes in force that week price it; see hours_saved)."""
    lists: dict[str, list] = {}
    dated: dict[str, dict] = {k: defaultdict(int) for k in HOUR_KINDS}
    invest: list = []
    fc = _cols(conn, "findings") if _fx(conn) else set()
    if fc and "work_state" in fc:
        w, p = live_sql("hours:investigate", today)
        changed = "f.status_changed_at" if "status_changed_at" in fc else "NULL"
        for fid, at, first, st in conn.execute(f"SELECT f.finding_id, {changed}, f.first_seen, f.status FROM findings f WHERE {w} "
                                               f"ORDER BY f.finding_id", p):
            invest.append(fid)
            dated["investigate"][week_of((at if st == "resolved" else None) or first) or ""] += 1
    packet_rows: list = []
    event_rows: list = []
    if _table(conn, "appeal_packets") and "finding_id" in _cols(conn, "appeal_packets"):
        made = "created_at" if "created_at" in _cols(conn, "appeal_packets") else "NULL"
        packet_rows = [(fid, at) for fid, at in conn.execute(f"SELECT finding_id, {made} FROM appeal_packets") if fid]
    if _table(conn, "finding_events"):
        event_rows = [(fid, at) for fid, at in conn.execute("SELECT finding_id, at FROM finding_events WHERE kind='packet'") if fid]
    packets = sorted({fid for fid, _at in packet_rows + event_rows})
    # a packet is in both places when the app recorded it in the item's history too: counted once, from the fuller record
    for _fid, at in (packet_rows if len(packet_rows) >= len(event_rows) else event_rows):
        dated["packet"][week_of(at) or ""] += 1
    faxed = sorted({f for f, ws in att["work"].items() for w in ws if w["kind"] == "fax"})
    for ws in att["work"].values():
        for w in ws:
            if w["kind"] == "fax":
                dated["fax"][week_of(w["date"]) or ""] += 1
    carriers = []
    if fc and "evidence" in fc:
        for fid, ev, first in conn.execute("SELECT finding_id, evidence, first_seen FROM findings WHERE evidence LIKE '%\"folded\"%'"):
            k = len(_json(ev).get("folded") or [])
            if k:
                dated["duplicate"][week_of(first) or ""] += k
                carriers.append(fid)
    lists["hours:investigate"] = [[f, 0] for f in invest]
    lists["hours:packet"] = [[f, 0] for f in packets]
    lists["hours:fax"] = [[f, 0] for f in faxed]
    lists["hours:duplicate"] = [[f, 0] for f in sorted(carriers)]
    out = {k: sum(dated[k].values()) for k in HOUR_KINDS}
    out["items"] = {"investigate": len(invest), "packet": len(packets), "fax": len(faxed), "duplicate": len(carriers)}
    out["by_week"] = {k: dict(sorted(dated[k].items())) for k in HOUR_KINDS}
    return out, lists


def _ai_calls(conn: sqlite3.Connection) -> dict:
    """AI calls the app makes, counted from its own records, by month: each payer fax it read, each appeal packet built
    (a visit-note review), each documentation template written on request."""
    out: dict = defaultdict(int)
    if _table(conn, "faxes") and "direction" in _cols(conn, "faxes"):
        for m, n in conn.execute("SELECT substr(created_at,1,7), COUNT(*) FROM faxes WHERE direction='in' AND created_at IS NOT NULL GROUP BY 1"):
            out[m] += n
    if _table(conn, "appeal_packets") and "created_at" in _cols(conn, "appeal_packets"):
        for m, n in conn.execute("SELECT substr(created_at,1,7), COUNT(*) FROM appeal_packets WHERE created_at IS NOT NULL GROUP BY 1"):
            out[m] += n
    elif _table(conn, "finding_events"):
        for m, n in conn.execute("SELECT substr(at,1,7), COUNT(*) FROM finding_events WHERE kind='packet' GROUP BY 1"):
            out[m] += n
    if _table(conn, "note_lessons") and "created_at" in _cols(conn, "note_lessons"):
        for m, n in conn.execute("SELECT substr(created_at,1,7), COUNT(*) FROM note_lessons WHERE tips IS NOT NULL AND tips <> '[]' GROUP BY 1"):
            out[m] += n
    return dict(sorted((k, v) for k, v in out.items() if k))


def _credits(conn: sqlite3.Connection, today: str) -> dict:
    """Credits (CREDIT_BALANCE items): open (to send back, or a posting to fix), settled, the Medicare ones open more than 60 days
    (compliance), and what insurers have to ask for themselves (24 Dec 2026, remitwatch.refunds: neither open nor settled), the
    part of a credit that is open for the rest of it too."""
    if not _fx(conn):
        return {}
    out = {"open_n": 0, "open_cents": 0, "settled_n": 0, "settled_cents": 0, "medicare_overdue_n": 0, "insurers_n": 0, "insurers_cents": 0}
    fc = _cols(conn, "findings")
    ws = "work_state" if "work_state" in fc else "NULL"
    # #674: Medicare's 60 days are the clock detection set (Medicare named, or its money nothing clears), never the kind
    # alone: a Medicare its own 835s clear, or a credit that is only a takeback EMA never posted, owes nothing back
    clock = "appeal_deadline" if "appeal_deadline" in fc else "NULL"
    rule = "state_rule" if "state_rule" in fc else "NULL"
    asks = f"CASE WHEN {refunds.asks_sql()} THEN {refunds.asks_cents_sql()} ELSE 0 END" if {"state_rule", "evidence", "category"} <= fc else "0"
    for st, wst, kind, cents, first, due, why, ask in conn.execute(
            f"""SELECT status, {ws}, payer_kind, shortfall_cents, first_seen, {clock}, {rule}, {asks}
                FROM findings WHERE signal='CREDIT_BALANCE' AND COALESCE(stale,0)=0"""):
        if ask:
            out["insurers_n"] += 1
            out["insurers_cents"] += int(ask)
        if why == refunds.INSURER_ASKS and st in ("open", "in_progress", "appealed"):
            continue
        if st == "resolved" or wst == "done":
            out["settled_n"] += 1
            out["settled_cents"] += int(cents or 0)
        elif st not in ("dismissed", "lost"):
            out["open_n"] += 1
            out["open_cents"] += int(cents or 0)
            if kind == "medicare" and due and (_days(first, today) or 0) > 60:
                out["medicare_overdue_n"] += 1
    return out


def _settled_after_loss(r: dict) -> bool:
    """A registry row lost to its deadline whose item is now done by a rule that brought or proved money (update_registry
    keeps the rule as flag_info 'done_rule'; a rule it could not read, 'unknown', proves nothing)."""
    rule = (r.get("flag_info") or {}).get("done_rule")
    return r.get("last_state") == "done" and bool(rule) and rule not in DONE_NO_MONEY + ("unknown",)


def _lost(reg: dict, heirs: dict | None = None) -> tuple[dict, dict]:
    """Items that expired while they were Work now (lost to the deadline), recorded by the registry when the state changed.
    An item whose every line another item already counted lost (flag_info 'lost_elsewhere', update_registry) is that
    item's loss, never a second one. An item done since by money (its last state done by a rule that proves a payment or a
    person's Paid: say paid before by another payer once the link map gave a visit's denial its EMA claim back) lost
    nothing: the registry keeps its expiry, the figure leaves it out. One a person let go or marked Done (nothing
    recovered), or that left the list, after it expired stays lost: the loss came at the deadline. One back in Work now
    while the week of its loss is frozen (flag_info 'reopened', update_registry) is left out until it closes again: the
    frozen week keeps it, and it is never lost and at risk at once. Each loss is read on its one day (_registry_lost_on).
    An item and the ids it had before (heirs: _heirs) are one item's money: where a build before this one recorded a loss on
    two ids of one chain, the first one counts, once (a review or a rate gap is lost claim by claim, its lines once each)."""
    rows = sorted(((fid, r) for fid, r in reg.items() if r.get("expired_on") and not (r.get("flag_info") or {}).get("lost_elsewhere")
                   and not (r.get("flag_info") or {}).get("reopened") and not _settled_after_loss(r)),
                  key=lambda x: (-(x[1].get("lost_cents") or 0), x[0]))
    if heirs:
        first: dict[str, tuple] = {}
        for fid, r in rows:
            if r.get("signal") not in WINDOWED_SIGNALS:
                k, at = heirs.get(fid, fid), (str(_registry_lost_on(r) or ""), fid)
                if k not in first or at < first[k]:
                    first[k] = at
        rows = [(fid, r) for fid, r in rows if r.get("signal") in WINDOWED_SIGNALS or first[heirs.get(fid, fid)][1] == fid]
    weeks: dict = defaultdict(lambda: [0, 0])
    by_week: dict = defaultdict(list)
    for fid, r in rows:
        # a routine-rate review that expired twice (listed again for new claims) has two losses, each in its own week
        fi = r.get("flag_info") or {}
        parts = _lost_parts_of(fi, _registry_lost_on(r), r.get("lost_cents")) if fi.get("lost_parts") else \
            [(_registry_lost_on(r), int(r.get("lost_cents") or 0))]
        for day, cents in parts:
            w = week_of(day)
            weeks[w][0] += 1
            weeks[w][1] += cents
            by_week[w].append([fid, cents])
    lists = {"lost": [[fid, int(r.get("lost_cents") or 0)] for fid, r in rows]}
    for w in weeks:
        lists[f"lost:week:{w}"] = sorted(by_week[w], key=lambda x: (-x[1], x[0]))
    return {"n": len(rows), "cents": sum(int(r.get("lost_cents") or 0) for _f, r in rows),
            "weeks": [{"week": w, "n": v[0], "cents": v[1]} for w, v in sorted(weeks.items()) if w]}, lists


# ---------------------------------------------------------------------------------- denials by month, and their fixes
def _denials(conn: sqlite3.Connection, today: str, errors: list) -> tuple[dict, dict]:
    """Denial rates from the 835s, month by month (payment month), the last 24 months: denied lines over answered lines and
    denied dollars over billed dollars, by payer group, by code family and by clinician (owner only). A line is answered
    when its claim was processed (status 1, 2, 3, 4, 19 or 20, never a reversal) and denied when the payer allowed and paid
    nothing on it. Fix markers: a fix noted on an item (a credentialing, authorization or coding fix) with the payer
    group's rate before and after. The top rising and falling reasons: the last 90 days of payments against the 90 before.
    Worked out again only when the 835s change."""
    if not (_table(conn, "lines") and _table(conn, "claims") and _table(conn, "transactions")):
        return {"months": [], "by_group": [], "by_family": [], "markers": [], "reasons": {}}, {}
    newest = conn.execute("SELECT MAX(payment_date) FROM transactions WHERE COALESCE(superseded,0)=0").fetchone()[0]
    count = conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0]
    rev = f"{VERSION}|{newest}|{count}"
    cached = _meta(conn, DENIALS_KEY, None)
    fix_rows = _fix_markers(conn)
    if isinstance(cached, dict) and cached.get("rev") == rev:
        base, clin = cached["base"], cached["clinicians"]
    else:
        if not newest:
            return {"months": [], "by_group": [], "by_family": [], "markers": [], "reasons": {}}, {}
        from .codes import code_category, payer_group_kind
        since = (_add(newest, -730) or "")[:7] + "-01"
        gk: dict = {}

        def grp(name: Any, cfi: Any) -> str:
            k = (name, cfi)
            if k not in gk:
                gk[k] = payer_group_kind(name, cfi)[0] if name else "Unknown"
            return gk[k]
        g = defaultdict(lambda: [0, 0, 0, 0])       # answered, denied, billed, denied cents
        fam = defaultdict(lambda: [0, 0, 0, 0])
        cl = defaultdict(lambda: [0, 0, 0, 0])
        lcols = _cols(conn, "lines")
        npi = "COALESCE(l.rendering_provider_npi, c.rendering_provider_npi)" if "rendering_provider_npi" in lcols else "c.rendering_provider_npi"
        for m, payer, cfi, code, who, n, den, billed, dcents in conn.execute(
                f"""SELECT substr(t.payment_date,1,7), c.payer_name, c.claim_filing_indicator, COALESCE(l.original_procedure_code, l.procedure_code),
                           {npi}, COUNT(*),
                           SUM(CASE WHEN COALESCE(l.paid_cents,0)=0 AND COALESCE(l.allowed_cents,0)=0 THEN 1 ELSE 0 END),
                           SUM(l.charge_cents),
                           SUM(CASE WHEN COALESCE(l.paid_cents,0)=0 AND COALESCE(l.allowed_cents,0)=0 THEN l.charge_cents ELSE 0 END)
                    FROM lines l JOIN claims c ON c.claim_key = l.claim_key JOIN transactions t ON t.transaction_key = l.transaction_key
                    WHERE COALESCE(t.superseded,0)=0 AND c.claim_status_code IN ('1','2','3','4','19','20') AND COALESCE(l.charge_cents,0) > 0
                      AND t.payment_date >= ?
                    GROUP BY 1,2,3,4,5""", (since,)):
            for book, k in ((g, (m, grp(payer, cfi))), (fam, (m, code_category(code))), (cl, (m, who or ""))):
                s = book[k]
                s[0] += n
                s[1] += den or 0
                s[2] += billed or 0
                s[3] += dcents or 0
        base = {"newest": newest, "group": [[k[0], k[1], *v] for k, v in sorted(g.items())],
                "family": [[k[0], k[1], *v] for k, v in sorted(fam.items())], "reasons": _reasons(conn, newest)}
        names = {}
        if _table(conn, "providers"):
            names = {r[0]: r[1] for r in conn.execute("SELECT npi, name FROM providers")}
        clin = [[k[0], k[1], names.get(k[1]) or "", *v] for k, v in sorted(cl.items())]
        _set_meta(conn, DENIALS_KEY, {"rev": rev, "base": base, "clinicians": clin})
    months = sorted({r[0] for r in base["group"]})
    totals = defaultdict(lambda: [0, 0, 0, 0])
    for m, _g, *v in base["group"]:
        for i in range(4):
            totals[m][i] += v[i]

    def rates(v):
        return {"answered": v[0], "denied": v[1], "billed_cents": v[2], "denied_cents": v[3],
                "line_rate": _pct(v[1], v[0]), "dollar_rate": _pct(v[3], v[2])}
    month_rows = [dict(month=m, **rates(totals[m])) for m in months]
    by_group = _rate_table(base["group"])
    by_family = _rate_table(base["family"])
    shown = {r["key"] for r in by_group}
    small = [r for r in base["group"] if r[1] not in shown]        # the payers the table's length leaves out, counted together
    rest = dict(n=len({r[1] for r in small}), **rates([sum(r[2 + i] for r in small) for i in range(4)]))
    markers = []
    for mk in fix_rows:
        m0 = str(mk["date"])[:7]
        before = [r for r in base["group"] if r[1] == mk["payer_group"] and _months_between(r[0], m0) in (1, 2, 3)]
        after = [r for r in base["group"] if r[1] == mk["payer_group"] and _months_between(m0, r[0]) in (1, 2, 3)]
        bsum = [sum(r[2 + i] for r in before) for i in range(4)]
        asum = [sum(r[2 + i] for r in after) for i in range(4)]
        markers.append(dict(mk, before=rates(bsum), after=rates(asum)))
    out = {"months": month_rows[-24:], "by_group": by_group, "by_group_rest": rest, "by_family": by_family, "markers": markers,
           "reasons": base.get("reasons") or {}, "newest_835": base.get("newest"),
           "definition": ("A line is answered when the payer processed its claim, and denied when the payer allowed and paid "
                          "nothing on it. Months are payment months.")}
    lists = {f"denial_fix:{i}": [[mk["finding_id"], 0]] for i, mk in enumerate(markers)}
    return out, lists


def _months_between(a: str, b: str) -> int | None:
    try:
        return (int(b[:4]) - int(a[:4])) * 12 + int(b[5:7]) - int(a[5:7])
    except (TypeError, ValueError):
        return None


def _rate_table(rows: list) -> list[dict]:
    """[{key, months: [{month, line_rate, dollar_rate, answered, denied}], answered, denied, line_rate}] largest first."""
    by: dict = defaultdict(list)
    for m, k, *v in rows:
        by[k].append((m, v))
    out = []
    for k, ms in by.items():
        tot = [sum(v[i] for _m, v in ms) for i in range(4)]
        out.append({"key": k, "answered": tot[0], "denied": tot[1], "billed_cents": tot[2], "denied_cents": tot[3],
                    "line_rate": _pct(tot[1], tot[0]), "dollar_rate": _pct(tot[3], tot[2]),
                    "months": [{"month": m, "answered": v[0], "denied": v[1], "line_rate": _pct(v[1], v[0]), "dollar_rate": _pct(v[3], v[2])}
                               for m, v in sorted(ms)][-24:]})
    return sorted(out, key=lambda r: -r["answered"])[:25]


def _reasons(conn: sqlite3.Connection, newest: str) -> dict:
    """The reasons on denied lines (group and reason code), the last 90 days of payments against the 90 before: the five
    that rose most and the five that fell most, by lines."""
    if not _table(conn, "adjustments"):
        return {"rising": [], "falling": []}
    mid, lo = _add(newest, -90), _add(newest, -180)
    cnt: dict = defaultdict(lambda: [0, 0])
    for grp_code, rc, recent, n in conn.execute(
            """SELECT a.group_code, a.reason_code, t.payment_date > ?, COUNT(DISTINCT l.line_key)
               FROM lines l JOIN claims c ON c.claim_key = l.claim_key JOIN transactions t ON t.transaction_key = l.transaction_key
               JOIN adjustments a ON a.line_key = l.line_key
               WHERE COALESCE(t.superseded,0)=0 AND c.claim_status_code IN ('1','2','3','4','19','20') AND COALESCE(l.charge_cents,0) > 0
                 AND COALESCE(l.paid_cents,0)=0 AND COALESCE(l.allowed_cents,0)=0 AND t.payment_date > ? AND a.group_code IN ('CO','OA','PI','PR')
                 AND COALESCE(a.amount_cents,0) > 0
               GROUP BY 1,2,3""", (mid, lo)):
        cnt[f"{grp_code}-{rc}"][1 if recent else 0] += n
    from .codes import carc_text
    rows = [{"reason": k, "meaning": carc_text(k.split("-", 1)[1]) or "", "before": v[0], "recent": v[1], "change": v[1] - v[0]}
            for k, v in cnt.items()]
    return {"rising": sorted((r for r in rows if r["change"] > 0), key=lambda r: (-r["change"], r["reason"]))[:5],
            "falling": sorted((r for r in rows if r["change"] < 0), key=lambda r: (r["change"], r["reason"]))[:5],
            "window": [lo, mid, newest]}


def _fix_markers(conn: sqlite3.Connection) -> list[dict]:
    """Fixes people recorded on items: a line in an item's history of kind 'fix', or a person's note that names a
    credentialing, authorization or coding fix. Each with its day, the item's payer group and the kind of fix (the note
    itself is not copied)."""
    if not (_table(conn, "finding_events") and _fx(conn)):
        return []
    from .runtime import practice_date
    out, seen = [], set()
    for fid, at, kind, note, actor, grp, sig in conn.execute(
            """SELECT e.finding_id, e.at, e.kind, e.note, e.actor, f.payer_group, f.signal FROM finding_events e
               JOIN findings f ON f.finding_id = e.finding_id
               WHERE (e.kind='fix' OR (e.kind='manual' AND e.note IS NOT NULL AND e.note <> '')) ORDER BY e.at"""):
        text = str(note or "")
        if kind != "fix" and not FIX_RE.search(text):
            continue
        what = next((k for k, rx in FIX_KINDS if rx.search(text)), "fix")
        day = practice_date(str(at or ""))           # the practice's day of the fix (the history keeps UTC times)
        key = (grp, day, what)
        if key in seen:
            continue
        seen.add(key)
        out.append({"date": day, "payer_group": grp or "", "kind": what, "finding_id": fid, "signal": sig})
    return out[-40:]


# --------------------------------------------------------------------------------------- live counts (both hosts)
def _last_day_sql(today: str, cols: set | None = None) -> str:
    """states.last_day_sql over `findings f`, by the columns the store has (cols: None names both)."""
    from .states import last_day_sql
    return last_day_sql(today, "f", has_legal=cols is None or "legal_deadline" in cols, has_closes=cols is None or "closes_on" in cols)


def live_sql(key: str, today: str, cols: set | None = None) -> tuple[str, list]:
    """A figure counted on the findings table alone, as one condition over `findings f`: the count and the list it opens
    run the same condition, so they agree on either host. cols: the findings' columns (None names them all), so a store
    without legal_deadline or closes_on dates by what it has (states.last_day_sql). Raises KeyError for a key that is not
    one of these."""
    from .detect import OWNER_OPEN_STATES, owner_open_sql, owner_work_sql
    money = ",".join(f"'{c}'" for c in RETURN_CATEGORIES)
    scope = ",".join(f"'{c}'" for c in STATE_CATEGORIES)
    paid_back = f" AND NOT {refunds.aside_sql('f.')}" if cols is None or "state_rule" in cols else ""
    if key.startswith("state:"):
        st = key.split(":", 1)[1]
        if st not in STATE_LABELS:
            raise KeyError(key)
        # an open state (Work now, Waiting) counts the billers' items: the owner's open questions are the owner_work figure.
        # A closed state keeps every item, so each item is in exactly one figure
        # ... and money paid too much, whatever the item's own category, is on the refunds list, never in the billers' work
        billers = f" AND NOT {owner_work_sql('f.')}{paid_back}" if st in OWNER_OPEN_STATES else ""
        return f"f.category IN ({scope}) AND COALESCE(f.stale,0)=0 AND f.work_state=?{billers}", [st]
    if key == "owner_work":
        # the owner's open questions (a contract question, a payment vendor's fees), said once on a line of their own. Whether the
        # practice bought a drug it billed at a token charge is one too, with dollars that no kind of money holds (token_drug)
        return f"(f.category IN ({scope}) OR f.signal='{token_drug.SIGNAL}') AND {owner_open_sql('f.')}", []
    last = _last_day_sql(today, cols)
    if key == "at_risk":
        # the last day the money can be asked for, as Work and Today date it (states.last_day_sql, review e-1). A biller's
        # money: the owner's work closing then is the owner's (owner_work), never at risk here
        return (f"f.category IN ({money}) AND COALESCE(f.stale,0)=0 AND f.work_state='work_now' AND {last} >= ? "
                f"AND {last} <= ? AND NOT {owner_work_sql('f.')}{paid_back}", [today, _add(today, AT_RISK_DAYS)])
    if key in ("given_up", "given_up:recoverable", "given_up:past", "given_up:weeks", "given_up:skin"):
        from .states import SKIN_POLICY, SKIN_RULE
        # the owner's skin substitute policy: a write-off EMA made on a day the policy was in force carries owner_policy
        # (states._skin_policy, whatever the item's state and whatever the switch says later): the policy's, never given
        # up without a decision. One made before the owner decided or while the policy was off stays given up, in its own
        # week (given_up:weeks: past weeks do not change), even on an item the policy holds now; the live figure leaves out
        # every item the policy holds (accepted, as every accepted item), whose money skin_policy_figure counts.
        # given_up:skin is what the policy covers of what would otherwise be given up (skin_policy_figure adds it)
        # a store or a dashboard's copy older than the policy has neither column: no item is the policy's there
        op = "COALESCE(f.owner_policy,'')" if cols is None or "owner_policy" in cols else "''"
        sr = "COALESCE(f.state_rule,'')" if cols is None or "state_rule" in cols else "''"
        if key == "given_up:weeks":
            keep = (f"(COALESCE(f.work_state,'') <> 'accepted' OR {sr} = '{SKIN_RULE}') "
                    f"AND {op} <> '{SKIN_POLICY}' ")
        elif key == "given_up:skin":
            keep = f"COALESCE(f.work_state,'') NOT IN ('accepted') AND {op} = '{SKIN_POLICY}' "
        else:
            keep = f"COALESCE(f.work_state,'') NOT IN ('accepted') AND {op} <> '{SKIN_POLICY}' "
        cond = (f"f.category IN ({money}) AND COALESCE(f.stale,0)=0 AND COALESCE(f.written_off_cents,0) > 0 AND f.service_date >= ? "
                f"AND f.status='open' AND {keep}"
                f"AND NOT EXISTS (SELECT 1 FROM finding_events e WHERE e.finding_id=f.finding_id AND e.kind IN ('manual','hidden'))")
        params: list = [GIVEN_UP_FROM]
        # still inside a window: its last day is not past and the rules have not closed it (an item the rules closed
        # before its own last day, states C60, can no longer be appealed: its write-off is given up for good, as the
        # scoreboard counts it)
        if key == "given_up:recoverable":
            cond += f" AND {last} >= ? AND COALESCE(f.work_state,'') <> 'expired'"
            params.append(today)
        elif key == "given_up:past":
            cond += f" AND ({last} IS NULL OR {last} < ? OR COALESCE(f.work_state,'') = 'expired')"
            params.append(today)
        return cond, params
    if key == "hours:investigate":
        return ((f"f.category IN ({scope}) AND ((f.status='resolved' AND f.auto_note IS NOT NULL) OR "
                 f"(f.work_state='done' AND f.status='open' AND COALESCE(f.stale,0)=0))"), [])
    raise KeyError(key)


LIVE_KEYS = tuple([f"state:{s}" for s in STATE_LABELS] + ["at_risk", "given_up", "given_up:recoverable", "given_up:past", "owner_work"])


# The last day of one row of a windowed item's 'deadlines' ([due, claims, cents], with the payer's own last day after them
# where that is later: detect._deadline_rows), as SQL over json_each's `d`: the later of the two, as a one-off item of
# those claims stays open until (release check F1); a row with no due date (no payment date on the remittance) is open.
_ROW_LAST_DAY = "MAX(COALESCE(json_extract(d.value, '$[0]'), '9999-12-31'), COALESCE(json_extract(d.value, '$[3]'), ''))"


def live_cents(key: str, today: str) -> tuple[str, list]:
    """The dollars one item adds to a live figure, as an expression over `findings f` with its parameters: the figure and
    the list it opens add the same dollars (live_figures, list_entries). Given up counts what was written off; every other
    figure the item's dollars short, except at risk: a routine-rate review or a clinician's rate gap stands for claims,
    each with its own window (evidence 'deadlines': [day, claims, cents]), and only those still inside their window are at
    risk; a claim whose window closed is lost to its deadline (the registry counts it when the item expires) and is never
    at risk again, as it was for a review listed again for new claims after its loss (review r1 of replay-fix-2a A1). A
    window not known counts as open (detect._emit_pattern)."""
    if key.startswith("given_up"):
        return "f.written_off_cents", []
    if key == "at_risk":
        sigs = ",".join(f"'{s}'" for s in WINDOWED_SIGNALS)
        # nested CASE: the JSON is read only on a windowed item whose evidence parses
        return (f"(CASE WHEN f.signal IN ({sigs}) AND json_valid(f.evidence) THEN (CASE WHEN json_type(f.evidence, '$.deadlines') = 'array' "
                f"THEN MIN(COALESCE(f.shortfall_cents, 0), (SELECT COALESCE(SUM(CAST(json_extract(d.value, '$[2]') AS INTEGER)), 0) "
                f"FROM json_each(f.evidence, '$.deadlines') d WHERE {_ROW_LAST_DAY} >= ?)) "
                f"ELSE f.shortfall_cents END) ELSE f.shortfall_cents END)", [today])
    return "f.shortfall_cents", []


def live_figures(conn: sqlite3.Connection, today: Any = None) -> dict:
    """The figures counted on the findings table at the moment of asking (both hosts): items by state, money at risk in
    the next 14 days, money given up without a decision (with the part still inside its window), and the owner's open
    questions (owner_work), which no other figure here counts."""
    t = _today(today)
    out: dict = {"states": {}, "at_risk": {"n": 0, "cents": 0}, "given_up": {"n": 0, "cents": 0}, "owner_work": {"n": 0, "cents": 0}}
    if not _fx(conn):
        return out
    fc = _cols(conn, "findings")
    if "work_state" not in fc:
        return out
    has_ev = _table(conn, "finding_events")
    for key in LIVE_KEYS:
        if key.startswith("given_up") and (not has_ev or "written_off_cents" not in fc):
            continue
        w, p = live_sql(key, t, fc)
        ce, cp = live_cents(key, t)
        n, c = conn.execute(f"SELECT COUNT(*), COALESCE(SUM({ce}),0) FROM findings f WHERE {w}", cp + p).fetchone()
        if key.startswith("state:"):
            out["states"][key.split(":", 1)[1]] = {"n": n, "cents": c}
        else:
            out[key.replace(":", "_")] = {"n": n, "cents": c}
    if "expected_value_cents" in fc:    # the self-check's ranking (brief_3a), where the run has written it: what the at-risk items are likely worth
        w, p = live_sql("at_risk", t, fc)
        ce, cp = live_cents("at_risk", t)
        # an item at risk for part of its dollars (a review's claims still inside their windows) is worth that part's share
        ev = f"(CASE WHEN COALESCE(f.shortfall_cents,0) > 0 THEN f.expected_value_cents * ({ce}) / f.shortfall_cents ELSE f.expected_value_cents END)"
        n_ev, c_ev = conn.execute(f"SELECT COUNT(f.expected_value_cents), COALESCE(SUM({ev}),0) FROM findings f WHERE {w}",
                                  cp + p).fetchone()
        if n_ev:
            out["at_risk"].update(expected_cents=int(c_ev), expected_n=n_ev)
    out["given_up"]["source"] = "results"
    out["given_up"]["basis"] = ("Worked out here until the self-check is in place: dollars EMA wrote off on service from 2025 on "
                                "that no person decided and no owner-approved policy covers.")
    g = _given_up_selfcheck(conn, t)
    if g:
        out["given_up_selfcheck"] = g
    return out


def _given_up_selfcheck(conn: sqlite3.Connection, today: str) -> dict | None:
    """The self-check's own figure for money given up without a decision, when the run stores it (unit G), named as its
    own: every write-off standing now, whenever it was made; with the items it counted ('ids': [[finding id, cents], ...])
    when it stores them (the 'given_up' list then opens exactly those), and its week by week. The scoreboard shows it as
    a cross-check beside its own figure (year_figures, since Jan 1, 2026), never as a second figure of the same name."""
    g = _meta(conn, "selfcheck:given_up", None)
    if not (isinstance(g, dict) and g.get("cents") is not None):
        return None
    out = {"cents": int(g.get("cents") or 0), "n": g.get("n") if g.get("n") is not None else g.get("items"),
           "recoverable_cents": g.get("recoverable_cents"), "at": g.get("at"), "source": "selfcheck",
           "weeks": [w for w in g.get("weeks") or [] if isinstance(w, dict)]}
    if isinstance(g.get("ids"), list):
        ids = []
        for x in g["ids"]:
            if isinstance(x, (list, tuple)) and x:
                ids.append([str(x[0]), int(x[1] or 0) if len(x) > 1 and isinstance(x[1], (int, float)) else 0])
            elif isinstance(x, str):
                ids.append([x, 0])
        out["ids"] = ids
    return out


def _given_up_items(conn: sqlite3.Connection, today: str) -> list[tuple]:
    """The items given up without a decision, each with the day EMA wrote it off and its dollars (live_sql's given_up:weeks:
    written off at posting, no person's decision, no owner-approved policy): [(finding id, day, cents), ...]."""
    if not _fx(conn) or not _table(conn, "finding_events") or "written_off_on" not in _cols(conn, "findings"):
        return []
    w, p = live_sql("given_up:weeks", today, _cols(conn, "findings"))
    return [(fid, on, int(cents or 0)) for fid, on, cents in
            conn.execute(f"SELECT f.finding_id, f.written_off_on, f.written_off_cents FROM findings f WHERE {w}", p)]


def _given_up_weeks(conn: sqlite3.Connection, today: str) -> list[dict]:
    agg: dict = defaultdict(lambda: [0, 0])
    for _fid, on, cents in _given_up_items(conn, today):
        wk = week_of(on)
        if wk:
            agg[wk][0] += 1
            agg[wk][1] += cents
    return [{"week": k, "n": v[0], "cents": v[1]} for k, v in sorted(agg.items())]


# ----------------------------------------------------------------------------- the scoreboard from January 1, 2026
def scoreboard_weeks(today: Any = None) -> list[str]:
    """Every week of the scoreboard (the practice's weeks, week_of: Monday to Sunday) from the week holding SCOREBOARD_FROM
    through today's week, oldest first: no cap and no reset at a new year."""
    t = _today(today)
    first, last = week_of(min(SCOREBOARD_FROM, t)), week_of(t)
    out, w = [], first
    while w and last and w <= last:
        out.append(w)
        w = _add(w, 7)
    return out


def _from_start(day: Any) -> str | None:
    """A day (a stored moment: the practice's day of it) as an ISO date when it is on or after SCOREBOARD_FROM, else None."""
    x = _d(day)
    s = x.isoformat() if x else None
    return s if s and s >= SCOREBOARD_FROM else None


_UTC_MOMENT = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:\+00:00|Z)")


class _Days:
    """The practice's day of many stored dates and moments, exactly as _from_start gives each, fast: the scoreboard reads
    every status, fax and write-off of the year on each page that shows it. A moment written in UTC (as the store writes
    them) is placed between the UTC instants the practice's days begin, worked out once for the days around the year; a
    plain date is read once; anything else goes through _from_start. week(day) is the Monday of a day it gave."""

    def __init__(self, today: str):
        from bisect import bisect_right
        from .runtime import practice_day_start
        self._bisect = bisect_right
        first, last = date.fromisoformat(_add(SCOREBOARD_FROM, -2)), date.fromisoformat(_add(today, 45))
        self._days = [(first + timedelta(days=i)).isoformat() for i in range((last - first).days + 2)]
        self._starts = [practice_day_start(x)[:19] for x in self._days]
        self._plain: dict[str, str | None] = {}
        self._weeks: dict[str, str | None] = {}

    def __call__(self, v: Any) -> str | None:
        if v is None:
            return None
        s = str(v)
        if len(s) <= 10:
            if s not in self._plain:
                self._plain[s] = _from_start(s)
            return self._plain[s]
        if _UTC_MOMENT.fullmatch(s):
            i = self._bisect(self._starts, s[:19]) - 1
            if 0 <= i < len(self._days) - 1:
                x = self._days[i]
                return x if x >= SCOREBOARD_FROM else None
        return _from_start(s)

    def week(self, day: str) -> str | None:
        if day not in self._weeks:
            self._weeks[day] = week_of(day)
        return self._weeks[day]


def _year_parts(conn: sqlite3.Connection, lists: dict, detail: dict, att: dict | None = None, gone: dict | None = None) -> dict:
    """What the run's attribution and registry give the scoreboard's weeks, kept in the figures so both hosts read it
    without the lists: the money after RemitWatch flagged an item, week by week and item by item ('returned'), the losses
    the registry counted ('lost') with the signal of each item they name ('lost_signals'), every item and line the
    registry counted lost ('lost_items', 'lost_lines': never counted again) with the dollars each was short at its first
    flag ('lost_sizes'), and the days money was counted on each item's attribution group and on every item of the same line
    ('paid_days', _line_mates: a payment that closed an item near a day the attribution counted money on its group or line
    is that same payment). gone: what the registry kept of each item no longer listed (compute's, as stored with the lists)."""
    start = week_of(SCOREBOARD_FROM)
    parts: dict = {"returned": {}, "lost": {}}
    for k, v in lists.items():
        for col in ("returned", "lost"):
            pre = f"{col}:week:"
            if k.startswith(pre) and k[len(pre):] >= start:
                parts[col][k[len(pre):]] = v
    # the signal of each item these losses name, as the run read it: the findings' own, else what the registry kept of an
    # item no longer listed. The scoreboard tells the owner's work from a biller's by it (_owner_ids), and the dashboard's
    # copy holds no registry (results_items is not in cloud.SERVING_TABLES): kept here, both hosts read the same signal
    named = sorted({str(r[0]) for rows in parts["lost"].values() for r in rows or () if isinstance(r, (list, tuple)) and r})
    signals: dict[str, str] = {}
    if named and _fx(conn):
        signals.update({fid: s for fid, s in _in_rows(conn, "SELECT finding_id, signal FROM findings WHERE finding_id IN ({ids})",
                                                       named) if s})
    for fid in named:
        g = (gone or {}).get(fid)
        if fid not in signals and isinstance(g, dict) and g.get("signal"):
            signals[fid] = g["signal"]
    parts["lost_signals"] = signals
    days: dict[str, set] = defaultdict(set)
    # the run's own attribution when it is at hand (every counted dollar's day); the stored detail (the events kept for
    # display) for figures an older run stored
    src = {fid: (it.get("members"), _money_events(it)) for fid, it in att["items"].items()} if att is not None else \
        {fid: (det.get("members"), det.get("events") or []) for fid, det in (detail or {}).items()}
    for fid, (members, evs) in src.items():
        got = {str(e.get("date") or "")[:10] for e in evs if int(e.get("counted_cents") or 0) > 0}
        for m in set(members or []) | {fid}:
            days[m] |= {x for x in got if x}
    lines = sorted(_counted_lost(conn)) if _table(conn, "results_items") else []
    closed, windows, reopened = _closing_days(conn)
    # an item back in Work now while the week of its loss is frozen is no loss as read today, on either path (the frozen
    # week keeps it): never counted again on year_figures' second path
    lost_items = sorted({f for f, _c in lists.get("lost") or []} | reopened)
    # the most each lost item was short when it was first flagged (the registry's dollars): a loss is never cut below what
    # was left once a part payment came, nor counted beside a write-off for more than the item was ever short
    sizes = {fid: int(c) for fid, c in _in_rows(conn, "SELECT finding_id, flagged_cents FROM results_items WHERE finding_id IN ({ids})",
                                                lost_items) if c is not None} if lost_items and _table(conn, "results_items") else {}
    return dict(parts, lost_items=lost_items, lost_lines=lines, lost_sizes=sizes, closed_days=closed, window_days=windows,
                paid_days={k: sorted(v) for k, v in _line_mates(conn, days).items() if v})


def _closing_days(conn: sqlite3.Connection) -> tuple[dict[str, str], dict[str, str], set[str]]:
    """The day each loss is dated on (update_registry: the registry's loss day, or flag_info 'closed_on' for an item no
    run saw leave Work now; flag_info 'lost_moved' where the week of that day froze without the loss, _frozen_rule) where
    it is not the item's own last day as the findings hold it now ({finding id: day}: the rules closed it early, or a
    frozen week decided its day); for an item no run saw leave Work now whose loss is dated away from the day its window
    closed, that day ({finding id: day}: a person's decision is weighed against it, never against the day its loss counts
    on); and the items back in Work now while a frozen week holds their loss. The figures carry them (year_parts), so every
    reader on either host dates a loss on the one day the scoreboard does: year_figures, Today's "Window closed in the last
    30 days" and the Work list's missed deadlines (closed_days below). A review or a rate gap is lost claim by claim on
    each claim's own day: never here."""
    if not _table(conn, "results_items"):
        return {}, {}, set()
    days: dict[str, str] = {}
    shut: dict[str, str | None] = {}
    reopened: set[str] = set()
    for fid, sig, ex, lo, info in conn.execute(
            """SELECT finding_id, signal, expired_on, lost_on, flag_info FROM results_items WHERE gone_on IS NULL
               AND (expired_on IS NOT NULL OR flag_info LIKE '%"closed_on"%' OR flag_info LIKE '%"lost_moved"%'
                    OR flag_info LIKE '%"reopened"%')"""):
        fi = _json(info)
        if fi.get("reopened"):
            reopened.add(fid)
        elif sig not in WINDOWED_SIGNALS:
            if ex:
                day = _registry_lost_on({"lost_on": lo, "expired_on": ex, "flag_info": fi})
            else:
                day = fi.get("lost_moved") or fi.get("closed_on")
                if fi.get("lost_moved"):
                    shut[fid] = str(fi.get("closed_on") or "")[:10] or None     # None: its own last day
            if day:
                days[fid] = str(day)[:10]
    windows: dict[str, str] = {}
    if days and _fx(conn):
        fc = _cols(conn, "findings")
        dcols = [c for c in ("appeal_deadline", "legal_deadline", "closes_on") if c in fc]
        own = {}
        if dcols:
            for row in _in_rows(conn, f"SELECT finding_id, {', '.join(dcols)} FROM findings WHERE finding_id IN ({{ids}})", sorted(days)):
                own[row[0]] = _deadline_of(dict(zip(dcols, row[1:])))
        days = {fid: d for fid, d in days.items() if fid in own and d != own[fid]}
        windows = {fid: w for fid, w in ((f, shut[f] or own[f]) for f in shut if f in days) if w and w != days[fid]}
    return dict(sorted(days.items())), dict(sorted(windows.items())), reopened


def closed_days(conn: sqlite3.Connection, d: dict | None = None) -> dict[str, str]:
    """The day each loss was dated on where it differs from the item's own last day, as the newest figures carry it (both
    hosts: the dashboard's copy holds them): {finding id: day}. Read straight from the stored figures, not the whole
    payload: Today and the Work list read it on every page."""
    if d is not None:
        got = ((d or {}).get("year_parts") or {}).get("closed_days")
    elif not _table(conn, "meta"):
        return {}
    else:
        try:
            row = conn.execute("SELECT CASE WHEN json_valid(value) THEN json_extract(value, '$.year_parts.closed_days') END "
                               "FROM meta WHERE key=?", (DASH_KEY,)).fetchone()
            got = json.loads(row[0]) if row and row[0] else None
        except (sqlite3.Error, TypeError, ValueError) as exc:
            from . import runlog
            runlog.caught(exc, "results.closed_days")
            got = ((_meta(conn, DASH_KEY, None) or {}).get("year_parts") or {}).get("closed_days")
    return {str(k): str(v)[:10] for k, v in got.items() if k and v} if isinstance(got, dict) else {}


def _pay_key(line_key: Any, claim_key: Any) -> str | None:
    """Where an item's payments land, to tell one payment counted on two items: its line, or its claim for an item of a
    whole claim (no line of its own)."""
    return str(line_key) if line_key else (f"claim:{claim_key}" if claim_key else None)


def _line_mates(conn: sqlite3.Connection, days: dict) -> dict[str, set]:
    """The days money was counted on each item (days: {finding id: days}) given as well to every listed item whose payments
    land on the same line (the same claim for an item of a whole claim): an item raised on that line after the money came
    (the same denial read again under another signal) is outside the attribution's group, and its closing payment on one
    of those days is that same payment. Lines from the findings (both hosts), else from the registry (an item no longer
    listed, on the server). Store keys stay in here: what it returns is keyed by finding id."""
    out: dict[str, set] = {k: set(v) for k, v in days.items() if v}
    if not out or not _fx(conn) or not {"line_key", "claim_key"} <= _cols(conn, "findings"):
        return out
    where: dict[str, str] = {}
    for fid, lk, ck in _in_rows(conn, "SELECT finding_id, line_key, claim_key FROM findings WHERE finding_id IN ({ids})", out):
        k = _pay_key(lk, ck)
        if k:
            where[fid] = k
    if _table(conn, "results_items"):
        for fid, raw in _in_rows(conn, "SELECT finding_id, item FROM results_items WHERE finding_id IN ({ids})", out):
            it = _json(raw)
            k = _pay_key(it.get("line_key"), it.get("claim_key"))
            if k and fid not in where:
                where[fid] = k
    keyed: dict[str, set] = defaultdict(set)
    for fid, k in where.items():
        keyed[k] |= out[fid]
    claims = [k[len("claim:"):] for k in keyed if k.startswith("claim:")]
    for fid, lk, ck in list(_in_rows(conn, "SELECT finding_id, line_key, claim_key FROM findings WHERE line_key IN ({ids})",
                                     [k for k in keyed if not k.startswith("claim:")])) + list(_in_rows(
            conn, "SELECT finding_id, line_key, claim_key FROM findings WHERE COALESCE(line_key, '') = '' AND claim_key IN ({ids})", claims)):
        k = _pay_key(lk, ck)
        if k in keyed:
            out.setdefault(fid, set()).update(keyed[k])
    return out


def _in_rows(conn: sqlite3.Connection, sql: str, ids: Iterable) -> Iterator[tuple]:
    """The rows of `sql` (its one '{ids}' stands for the list) for these ids, a few hundred at a time with bound values: a
    read that writes nothing, not even a temporary table, so it never leaves a transaction open on the connection of a page,
    an email or a report that reads the figures."""
    ids = list(ids)
    for part in _chunks(ids, 500):
        yield from conn.execute(sql.format(ids=",".join("?" * len(part))), part)


def _year_blank() -> dict:
    return {"worked": {}, "back": {}, "returned": {}, "lost": {}, "given_up": {}, "owner_lost": {},
            "extra": {"back": 0, "returned": 0, "lost": 0}}


def _owner_ids(conn: sqlite3.Connection, ids: Iterable[str], signals: dict | None = None) -> set[str]:
    """Which of these items are the owner's work (detect.OWNER_WORK_SIGNALS), by their signal on the findings, else as the
    run stored it with the losses it counted (signals: year_parts' lost_signals), else, for figures a build before stored
    without it, in the gone map the run stored with its lists (meta results:lists). Never by the registry (results_items):
    the dashboard's copy does not hold it, and a loss read on the server's store and on the serverless pages must land on
    the same line."""
    from .detect import OWNER_WORK_SIGNALS
    ids = sorted(set(ids))
    sig: dict[str, Any] = {}
    if ids and _fx(conn):
        sig.update({fid: s for fid, s in _in_rows(conn, "SELECT finding_id, signal FROM findings WHERE finding_id IN ({ids})", ids)})
    kept = signals if isinstance(signals, dict) else {}
    rest = [f for f in ids if f not in sig]
    for fid in rest:
        if kept.get(fid):
            sig[fid] = kept[fid]
    rest = [f for f in rest if f not in sig]
    if rest:
        stored = _meta(conn, LISTS_KEY, {})
        gone = stored.get("gone") if isinstance(stored, dict) else None
        for fid in rest:
            g = gone.get(fid) if isinstance(gone, dict) else None
            if isinstance(g, dict):
                sig[fid] = g.get("signal")
    return {fid for fid, s in sig.items() if s in OWNER_WORK_SIGNALS}


def year_figures(conn: sqlite3.Connection, today: Any = None, *, d: dict | None = None) -> dict:
    """The scoreboard's columns as read today, week by week from SCOREBOARD_FROM and item by item: the one definition of
    each (YEAR_BASIS), which the week rows, the Since line, the lists behind them, the weekly email and the frozen weeks
    all read, on both hosts (the findings, their history, the faxes and the run's figures: the dashboard's copy holds them
    all). d: the run's figures (dashboard(), or the ones a run is storing). Returns {'weeks': {week: {'worked': {finding id:
    0}, 'back': {id: cents}, 'returned': {id: cents} (the part after RemitWatch flagged it), 'lost': {id: cents},
    'given_up': {id: cents}, 'extra': {column: cents an older run's figures give without their items}}}, 'flag_known':
    whether the run's attribution is there to tell the part}. Every dollar once: a payment counts in one week, a loss and a
    write-off once each, and an item's loss never counts what the same item gave up or got back."""
    t = _today(today)
    d = dashboard(conn) if d is None else d
    parts = (d or {}).get("year_parts") if isinstance((d or {}).get("year_parts"), dict) else None
    weeks: dict[str, dict] = defaultdict(_year_blank)
    flag_known = bool(d and d.get("money"))
    if not _fx(conn):
        return {"weeks": dict(weeks), "flag_known": flag_known}
    if parts is None and flag_known:
        # figures a run stored before the scoreboard kept its parts: the same parts from the lists that run stored with them
        # (both hosts hold them), so a payment is still told from the same payment on another item of its line
        stored = _meta(conn, LISTS_KEY, {}) or {}
        if isinstance(stored.get("lists"), dict):
            parts = _year_parts(conn, stored["lists"], stored.get("detail") or {}, gone=stored.get("gone"))
    fc = _cols(conn, "findings")
    money = ",".join(f"'{c}'" for c in RETURN_CATEGORIES)
    start_week = week_of(SCOREBOARD_FROM)
    lo = _add(SCOREBOARD_FROM, -1)              # a moment stored in UTC on Jan 1 can be Dec 31 where the practice is
    day_of = _Days(t)                           # the practice's day of each date and moment below, from Jan 1, 2026 on
    # ---------------------------------------------------------------------------------------------------- worked
    if "work_days" in fc:
        # the days the states read a person's work or decision on the item (states.work_days), kept by every run
        for fid, raw in conn.execute("SELECT finding_id, work_days FROM findings WHERE work_days IS NOT NULL AND work_days <> ''"):
            try:
                days = json.loads(raw)
            except (TypeError, ValueError):
                continue
            for day in days if isinstance(days, list) else ():
                s = day_of(day)
                if s:
                    weeks[day_of.week(s)]["worked"][fid] = 0
    if _table(conn, "finding_events"):
        note = "e.note" if "note" in _cols(conn, "finding_events") else "NULL"
        kinds = ",".join(f"'{k}'" for k in sorted(set(EVENT_WORK) | {"manual"}))
        for fid, at, kind, to, actor, text in conn.execute(
                f"""SELECT e.finding_id, e.at, e.kind, e.to_status, e.actor, {note} FROM finding_events e
                    WHERE e.kind IN ({kinds}) AND e.at >= ?""", (lo,)):
            # the app's own marks: every status a person set (kind manual), and the work lines the item's buttons record for
            # a person (work_of's own rule), on the practice's day, as soon as they are made (the next analysis adds nothing)
            if kind != "manual" and not _work_kind(kind, to, actor, text):
                continue
            s = day_of(at)
            if s:
                weeks[day_of.week(s)]["worked"][fid] = 0
    if _table(conn, "faxes") and {"finding_id", "direction", "status", "sent_at", "created_at"} <= _cols(conn, "faxes"):
        from .states import fax_day
        for fid, sent_at, created_at in conn.execute("""SELECT x.finding_id, x.sent_at, x.created_at FROM faxes x WHERE x.direction='out'
                                                        AND x.status='sent' AND x.finding_id IS NOT NULL"""):
            s = day_of(fax_day(sent_at, created_at))
            if s:
                weeks[day_of.week(s)]["worked"][fid] = 0
    # ------------------------------------------------------------------------------------------------ money back
    paid_days = (parts or {}).get("paid_days") or {}
    # the run's own week by week figures (the money after the flag by payment week, the registry's losses by deadline week):
    # each week keeps the figure the run stored, item by item where the run kept the items (a run from before the scoreboard
    # kept them gives its week's figure alone)
    d_weeks = {r["week"]: r for r in (d or {}).get("weeks") or [] if isinstance(r, dict) and str(r.get("week") or "") >= start_week}
    if flag_known:
        for w, rows in ((parts or {}).get("returned") or {}).items():
            for fid, cents in rows:
                if int(cents or 0):
                    weeks[w]["returned"][fid] = weeks[w]["returned"].get(fid, 0) + int(cents)
                    weeks[w]["back"][fid] = weeks[w]["back"].get(fid, 0) + int(cents)
        for w, r in d_weeks.items():
            rest = int(_after_flag(r) or 0) - sum(weeks[w]["returned"].values())
            if rest > 0:
                weeks[w]["extra"]["returned"] += rest
                weeks[w]["extra"]["back"] += rest
    # the run's days, given again to the items on the same lines as read now (an item raised after the run's figures)
    paid_days = _line_mates(conn, paid_days) if flag_known else paid_days
    if {"recovered_cents", "recovered_date", "first_seen"} <= fc:
        auto_col = "auto_note" if "auto_note" in fc else "NULL"
        near_days: dict[str, list] = {}
        for fid, cents, paid_on, first, auto in conn.execute(
                f"""SELECT finding_id, recovered_cents, recovered_date, first_seen, {auto_col} FROM findings WHERE status='resolved'
                    AND COALESCE(stale,0)=0 AND COALESCE(recovered_cents,0) > 0 AND category IN ({money})
                    AND recovered_date >= ?""", (lo,)):
            s = day_of(paid_on)
            if not s:
                continue
            if flag_known:
                # whether the attribution counted this payment, asked of the attribution itself: a payment it counted on the
                # item's group or on another item of its line near the closure's day (SAME_PAYMENT_DAYS, the rule for one
                # payment posted twice) is that payment, whichever side of the flag either date falls (EMA's posting day and
                # the 835's own date can straddle it). An automatic closure it counted nothing near is money back on its day,
                # before the flag or after it (money the payer paid before the flag that EMA posted after it is never the
                # attribution's). A person's Paid after the flag is the attribution's to count (its mark rule).
                if fid not in near_days:
                    near_days[fid] = [x for x in (_d(v) for v in paid_days.get(fid) or ()) if x]
                paid = date.fromisoformat(s)
                if any(abs((x - paid).days) <= SAME_PAYMENT_DAYS for x in near_days[fid]):
                    continue
                flag = _d(first)
                if flag and s > flag.isoformat() and not auto:
                    continue
            weeks[day_of.week(s)]["back"][fid] = weeks[day_of.week(s)]["back"].get(fid, 0) + int(cents)
    # an item and the ids it had before (detect.carry_to_heirs: new information gave its money a new id) are one item's
    # money: its loss counts once on the chain, on its newest id, and what came back or was written off on any of its ids
    # is weighed against it (_heirs)
    heirs = _heirs(conn)

    def canon(fid: Any) -> str:
        return heirs.get(str(fid), str(fid))
    # -------------------------------------------------------------------------------------------------- given up
    gu_of: dict[str, int] = defaultdict(int)
    for fid, on, cents in _given_up_items(conn, t):
        s = day_of(on)
        if s and cents:
            weeks[day_of.week(s)]["given_up"][fid] = weeks[day_of.week(s)]["given_up"].get(fid, 0) + cents
            gu_of[canon(fid)] += cents
    back_of: dict[str, int] = defaultdict(int)
    for wk in list(weeks.values()):
        for fid, cents in wk["back"].items():
            back_of[canon(fid)] += cents
    # ------------------------------------------------------------------------------------------------------ lost
    losses: dict[str, list] = defaultdict(list)          # finding id -> [[day (the registry's: its week), cents], ...]
    counted = set((parts or {}).get("lost_items") or [])
    if parts is None and d:
        # a run from before the scoreboard kept its items: the items its losses name are still never counted twice
        counted = {str(x[0]) for x in ((_meta(conn, LISTS_KEY, {}) or {}).get("lists") or {}).get("lost") or []
                   if isinstance(x, (list, tuple)) and x}
    chain = {canon(c) for c in counted}                 # the newest id of every item counted, never counted again
    origin: dict[str, str] = {}                         # the registry's id of a loss counted on its newest id
    gross: dict[str, int] = defaultdict(int)
    # what the owner's rule for a code from every payer let go is an owner-approved policy, never lost to a deadline, even
    # where its window closed before the owner made the rule: the owner says that money was never the practice's to chase
    # (owner_rule_figure counts it on its own line)
    from .actions import owner_rule_ids
    ruled = owner_rule_ids(conn) if _table(conn, "finding_events") else set()
    # the registry's losses: items that expired while they were in Work now, each line once, as the run counted them. A
    # loss figures a build before this one stored in a week still to come at its run (on the item's own later last day) is
    # read in the week of that run, the day this build would have given it, until the next run works the figures out again
    ran = str((d or {}).get("today") or "")[:10] or None
    ran_week = week_of(ran) if ran else None
    for w, rows in ((parts or {}).get("lost") or {}).items():
        at = ran_week if ran_week and w > ran_week else w
        for fid, cents in rows:
            if int(cents or 0) > 0:
                if fid not in ruled and canon(fid) not in ruled:
                    losses[canon(fid)].append([at, int(cents)])
                    origin.setdefault(canon(fid), fid)
                gross[w] += int(cents)
    for w, r in d_weeks.items():
        rest = int(r.get("lost_cents") or 0) - gross.get(w, 0)
        if rest > 0:
            weeks[w]["extra"]["lost"] += rest
    if "work_state" in fc:
        # every other item whose last window closed with the money still owed and no person's decision made before it closed:
        # one still expired with nobody's decision, and one a person decided (let go, marked Lost, Sent, Done; a hide rule)
        # only after its last window had closed, whose loss came at the deadline, as results._lost keeps it for an item a
        # run saw expire in Work now (a person's decision made later never takes a loss back out of its week). An owner-
        # approved policy's item is accepted, never lost; the skin substitute policy's money is counted apart.
        taken = set((parts or {}).get("lost_lines") or [])
        if counted and "line_key" in fc:
            taken |= {r[0] for r in _in_rows(conn, "SELECT line_key FROM findings WHERE line_key IS NOT NULL AND finding_id IN ({ids})",
                                             sorted(counted | chain))}
        # the day the last window closed: the latest of the item's own date, the payer's own limit and its last window, the
        # day states.last_day gives an item past all of them (every page dates it so)
        dates = [f"COALESCE(f.{c}, '')" for c in ("appeal_deadline", "legal_deadline", "closes_on") if c in fc]
        last = (f"NULLIF(MAX({', '.join(dates)}), '')" if len(dates) > 1 else f"NULLIF({dates[0]}, '')") if dates else "NULL"
        from .states import SKIN_POLICY
        op = "COALESCE(f.owner_policy, '')" if "owner_policy" in fc else "''"
        ev = "f.evidence" if "evidence" in fc else "NULL"
        lk_col = "f.line_key" if "line_key" in fc else "NULL"
        sr = "COALESCE(f.state_rule, '')" if "state_rule" in fc else "''"
        # the registry's own scope (results._lost counts a payment fee, a refund and a clinician's rate gap that expired too):
        # one scope for the column, whichever run saw the item first
        scope = ",".join(f"'{c}'" for c in REGISTER_CATEGORIES)
        sigs = ",".join(f"'{c}'" for c in REGISTER_SIGNALS)
        # an item a person reported listed by mistake (remitwatch.mistakes) while the report stands: their word that it was
        # already worked or paid, never a decision made after the deadline, so never a loss (rule 5)
        from .mistakes import in_force_sql
        rep = (f"AND NOT EXISTS (SELECT 1 FROM item_reports r WHERE r.finding_id = f.finding_id AND {in_force_sql('r.', 'f.')}) "
               if _table(conn, "item_reports") else "")
        # the day on money paid too much is the day it is due back (remitwatch.refunds), never a window that closed on money owed
        back_sql = f"AND NOT {refunds.refund_sql('f.')} AND NOT {refunds.aside_sql('f.')} " if {"state_rule", "category"} <= set(fc) else ""
        rows = conn.execute(f"""SELECT f.finding_id, f.signal, f.shortfall_cents, {last}, {lk_col}, {ev}, f.work_state, f.status
                                FROM findings f WHERE (f.category IN ({scope}) OR f.signal IN ({sigs})) AND COALESCE(f.stale,0)=0
                                  AND {op} <> '{SKIN_POLICY}' {back_sql}{rep}
                                  AND ((f.work_state='expired' AND f.status IN ('open','in_progress'))
                                       OR f.status IN ('dismissed','lost','appealed')
                                       OR (f.status='resolved' AND {sr}='person_done'))""").fetchall()
        # the first day a person decided each item (a status that decides it, or a hide rule), on the practice's calendar: a
        # Started is no decision, so one Started in time and let go after the window closed stays lost. A decision made
        # before Jan 1, 2026 needs no day: its item's window closed after it (decided in time) or before 2026 (no week here)
        decided: dict[str, str] = {}
        late = [r[0] for r in rows if not (r[6] == "expired" and r[7] in ("open", "in_progress"))]
        if late and _table(conn, "finding_events"):
            for fid, at in _in_rows(conn, "SELECT finding_id, MIN(at) FROM finding_events WHERE kind IN ('manual','hidden') "
                                          "AND to_status IN ('dismissed','lost','appealed','resolved') AND finding_id IN ({ids}) "
                                          "GROUP BY finding_id", late):
                x = day_of(at)
                if x:
                    decided[fid] = x
        # the day each loss was recorded on where it is not the item's own last day (update_registry: the day a run first
        # saw the item closed, once; year_parts carries it to both hosts). An item no run recorded (figures a build before
        # this one stored) is dated by its own last day once that has passed; one still expired with its own day ahead, by
        # the day of the run that stored the figures: never in a week still to come, never moving from read to read. A
        # loss dated away from the day its window closed (the week of that day froze without it, _frozen_rule) is weighed
        # against the day its window closed (window_days): a decision made after it takes no loss back
        closed = (parts or {}).get("closed_days") or {}
        shut = (parts or {}).get("window_days") or {}
        keep: list[tuple] = []
        for r in rows:
            fid, sig, own, ws, st = r[0], r[1], str(r[3] or "")[:10], r[6], r[7]
            if fid in ruled:
                continue                # the owner's rule for a code let it go: a policy, never lost (above)
            undecided = ws == "expired" and st in ("open", "in_progress")
            read = own if not own or own < t or not undecided else min(x for x in (own, ran, t) if x)
            day = str(closed.get(fid) or "")[:10] or read
            window = str(shut.get(fid) or "")[:10] or day
            if undecided:
                keep.append((r, None, day))
            elif ws == "accepted" and st not in ("dismissed", "lost"):
                continue                # an owner-approved policy accepts it (a person's let go is accepted too, and decided)
            elif fid in decided and sig in WINDOWED_SIGNALS:
                keep.append((r, decided[fid], own))     # its claims whose windows had closed before the decision
            elif fid in decided and window and window < t and decided[fid] > window:
                # decided after the day its last window closed: the loss came then, on the one day it is dated on
                keep.append((r, decided[fid], day))
        for r, before, day in sorted(keep, key=lambda x: (x[2], x[0][0])):
            fid, sig, short, _own, lk, evid = r[:6]
            if fid in counted or fid in chain:
                continue                # its loss is counted, under this id or one it had before
            if sig in WINDOWED_SIGNALS:
                got = _windowed_lines({"signal": sig, "evidence": evid})
                if got is not None:
                    # a routine-rate review stands for claims: each lost in the week its own window closed, each line once
                    for k, due, cents in got:
                        s = day_of(due)
                        if before and not (due and str(due)[:10] < before and str(due)[:10] < t):
                            continue
                        if s and cents > 0 and not (k and k in taken):
                            losses[fid].append([s, int(cents)])
                            if k:
                                taken.add(k)
                    continue
                if before and not (day and str(day)[:10] < before):
                    continue
            s = day_of(day)
            if not s or int(short or 0) <= 0 or (lk and lk in taken):
                continue
            losses[fid].append([s, int(short)])
            if lk:
                taken.add(lk)
    # every dollar once on an item: what it lost, what EMA wrote off on it (on any day, before Jan 1 too: given up, never
    # lost again) and what came back on it never add up to more than the most it was ever short (the registry's dollars at
    # its first flag, its dollars before a part payment detection took off, its dollars short now). A loss detection already
    # sized at what was left after a part payment is not cut again; the cut comes off the earliest losses first
    size_of: dict[str, int] = {}
    wo_of: dict[str, int] = {}
    if losses:
        wo_col = "written_off_cents" if "written_off_cents" in fc else "0"
        ev_col = "evidence" if "evidence" in fc else "NULL"
        for fid, short, wo, raw in _in_rows(conn, f"SELECT finding_id, shortfall_cents, {wo_col}, {ev_col} FROM findings "
                                                  "WHERE finding_id IN ({ids})", sorted(losses)):
            pre = _json(_json(raw).get("second_role")).get("size_before_cents") if raw else None
            size_of[fid] = max(int(short or 0), int(pre) if isinstance(pre, (int, float)) else 0)
            wo_of[fid] = max(int(wo or 0), 0)
        for fid, flagged in ((parts or {}).get("lost_sizes") or {}).items():
            if canon(fid) in losses and isinstance(flagged, (int, float)):
                size_of[canon(fid)] = max(size_of.get(canon(fid), 0), int(flagged))
    for fid, rows in losses.items():
        total = sum(c for _day, c in rows)
        size = max(size_of.get(fid, 0), total)      # never less than its own losses (a review's claims, each lost once)
        allowed = max(0, size - max(wo_of.get(fid, 0), gu_of.get(fid, 0)) - back_of.get(fid, 0))
        cut = max(0, total - allowed)
        for day, cents in sorted(rows):
            take = min(cut, cents)
            cut -= take
            if cents - take > 0:
                w = day_of.week(day)
                weeks[w]["lost"][fid] = weeks[w]["lost"].get(fid, 0) + cents - take
    # the owner's work whose windows closed (a routine lower rate's claims, a payment vendor's fees: detect.OWNER_WORK_SIGNALS)
    # is the owner's, said once on the owner's own line (owner_lost), never in the billers' lost to deadlines. Each dollar
    # stays counted once: it moves from one column to the other
    owner = _owner_ids(conn, {fid for wk in weeks.values() for fid in wk["lost"]}, (parts or {}).get("lost_signals"))
    for wk in weeks.values():
        for fid in [f for f in wk["lost"] if f in owner]:
            wk["owner_lost"][fid] = wk["lost"].pop(fid)
    # a frozen week never changes: no loss is added to it after it froze, none is moved out of it
    if isinstance(parts, dict) and isinstance(parts.get("frozen"), list):
        frozen, held = set(parts["frozen"]), parts.get("held") if isinstance(parts.get("held"), dict) else {}
    else:
        _all, held, frozen = _frozen(conn, t)         # figures a build before this one stored: the store's own snapshots
    if heirs and held:
        # a week frozen with the loss under an id the item had then holds it under its newest id (the first such week)
        on: dict[str, str] = {}
        for fid, w in held.items():
            on[canon(fid)] = min(on.get(canon(fid), w), w)
        held = on
    moved = _frozen_rule(weeks, frozen, held, ran, t)
    # the day a loss was given is recorded on the registry's row that holds it (refresh, _record_moved)
    moved = {origin.get(fid, fid): day for fid, day in moved.items()}
    return {"weeks": dict(weeks), "flag_known": flag_known, "moved": moved}


def _frozen_rule(weeks: dict, frozen: set, held: dict, ran: str | None, t: str) -> dict[str, str]:
    """A frozen week never changes (YEAR_BASIS['lost']). A loss a frozen week holds (`held`: the first week frozen with it)
    counts in that week, whatever day it reads on now. A loss whose day falls in a week frozen without it (`frozen`: the
    weeks frozen with the scoreboard's columns; it was not lost then: paid since and taken back, sent in time and marked
    Started after, let go after its window closed with no run in between) counts on the day of the run that first counted
    it after that week froze: the day a run recorded for it (flag_info 'lost_moved', read as its closing day), else the day
    of the run that stored the figures (a run never freezes its own week), or today. The billers' losses only: the owner's
    work is on a line of its own, frozen in no week. Returns {finding id: day} for each loss given the run's day, for the
    run to record (refresh), so a later run never moves it again."""
    if not frozen and not held:
        return {}
    day = next((x for x in (ran, t) if x and week_of(x) not in frozen), t)
    to = week_of(day)
    moved: dict[str, str] = {}
    for w in sorted(weeks):
        lost = weeks[w]["lost"]
        for fid in sorted(lost):
            h = held.get(fid)
            dest = h if h else (to if w in frozen else None)
            if dest and dest != w:
                weeks[dest]["lost"][fid] = weeks[dest]["lost"].get(fid, 0) + lost.pop(fid)
                if not h:
                    moved[fid] = day
    return moved


def year_summary(wk: dict | None) -> dict:
    """One week's figures (or the Since line's) from its items: items worked, money back with its part after RemitWatch
    flagged it, lost to deadlines and given up without a decision, each with its count of items."""
    wk = wk or _year_blank()
    ex = wk.get("extra") or {}
    own = wk.get("owner_lost") or {}
    return {"worked_n": len(wk["worked"]), "back_cents": sum(wk["back"].values()) + ex.get("back", 0), "back_n": len(wk["back"]),
            "returned_cents": sum(wk["returned"].values()) + ex.get("returned", 0),
            "lost_cents": sum(wk["lost"].values()) + ex.get("lost", 0), "lost_n": len(wk["lost"]),
            "given_up_cents": sum(wk["given_up"].values()), "given_up_n": len(wk["given_up"]),
            "owner_lost_cents": sum(own.values()), "owner_lost_n": len(own)}


def year_list(wk: dict | None, col: str) -> list[list]:
    """The items behind one column of a week (or of the Since line): [[finding id, cents], ...], most dollars first; an
    item worked is [id, 0], by id."""
    wk = wk or _year_blank()
    if col == "worked":
        return [[f, 0] for f in sorted(wk["worked"])]
    return sorted(([f, c] for f, c in (wk.get(col) or {}).items()), key=lambda x: (-x[1], x[0]))


def year_since(yr: dict) -> dict:
    """The Since line's items: every week from the start on, as read today (an item worked in two weeks is one item)."""
    tot = _year_blank()
    for w, wk in yr["weeks"].items():
        if w < week_of(SCOREBOARD_FROM):
            continue
        for col in ("worked", "back", "returned", "lost", "given_up", "owner_lost"):
            for f, c in (wk.get(col) or {}).items():
                tot[col][f] = tot[col].get(f, 0) + c
        for k, v in wk["extra"].items():
            tot["extra"][k] += v
    return tot


def first_run_day(conn: sqlite3.Connection, today: Any = None) -> str:
    """The day of RemitWatch's first run on this store (the "before" frozen then), or today before it: a week that ended
    before it was never measured while it went, so its figures are worked out from the files every time they are read."""
    return str((_meta(conn, BASELINE_KEY, None) or {}).get("day") or _today(today))[:10]


# ------------------------------------------------------------------------------------------------ compute and store
def data_rev(conn: sqlite3.Connection, today: Any = None) -> str:
    """What the figures rest on, as one string: the newest detection run, the newest history line, the faxes, the spot
    checks, the owner's figures, the newest payment record and the day. Equal strings: nothing to work out again."""
    parts = [VERSION, _today(today)]
    for table, sql in (("detection_runs", "SELECT MAX(finished_at), COUNT(*) FROM detection_runs"),
                       ("finding_events", "SELECT MAX(id), COUNT(*) FROM finding_events"),
                       ("faxes", "SELECT MAX(updated_at), COUNT(*) FROM faxes"),
                       ("spot_checks", "SELECT MAX(answered_at), COUNT(*) FROM spot_checks"),
                       ("findings", "SELECT COUNT(*), SUM(CASE WHEN status='resolved' THEN 1 ELSE 0 END) FROM findings")):
        if _table(conn, table):
            try:
                parts.append(json.dumps(list(conn.execute(sql).fetchone()), default=str))
            except sqlite3.Error:
                parts.append("?")
    parts.append(json.dumps(_meta(conn, SETTINGS_KEY, {}), sort_keys=True, default=str))
    parts.append(_newest_data(conn))
    return hashlib.sha256("|".join(parts).encode()).hexdigest()[:20]


def compute(conn: sqlite3.Connection, today: Any = None, *, errors: list | None = None, save: bool = False) -> tuple[dict, dict]:
    """Every figure of the Results tab from the full store, and the lists behind them: (payload, lists). save: keep each
    item's money and work for the day the archive takes its bill (save_money; the run's step does)."""
    t = _today(today)
    errors = errors if errors is not None else []
    reg = load_registry(conn)
    att = attribute(conn, t, registry=reg, errors=errors)
    if save:
        save_money(conn, att)
    lf = lift(reg, att, t)
    money, lists = _money(conn, reg, att, lf, t)
    lists.update(lf.pop("lists"))
    work, wl = _work_done(conn, reg, att, t)
    lists.update(wl)
    outcomes, ol = _outcomes(conn, reg, att, t)
    lists.update(ol)
    hours, hl = _hours_counts(conn, att, t)
    lists.update(hl)
    lost, ll = _lost(reg, _heirs(conn))
    lists.update(ll)
    try:
        denials, dl = _denials(conn, t, errors)
        lists.update(dl)
    except sqlite3.Error as exc:     # recorded on the figures; the rest of the page stands
        from . import runlog
        runlog.caught(exc, "results.denials")
        errors.append(f"denials: {type(exc).__name__}: {str(exc)[:200]}")
        denials = {"months": [], "by_group": [], "by_family": [], "markers": [], "reasons": {}}
    gone = {}
    for f, r in reg.items():
        if r.get("gone_on"):
            gone[f] = {"signal": r.get("signal"), "payer_group": r.get("payer_group"), "procedure_code": r.get("procedure_code"),
                       "service_month": str(r.get("service_date") or "")[:7], "first_flagged": r.get("F"), "gone_on": r.get("gone_on"),
                       "flagged_cents": r.get("flagged_cents")}
    detail = {}
    for f, it in att["items"].items():
        detail[f] = {"a": it["a"], "b": it["b"], "c": it["c"], "returned": it["returned"], "taken_back": it["taken_back"],
                     "F": it["F"], "members": it["members"],
                     "events": [{k: e.get(k) for k in ("date", "cents", "counted_cents", "bucket", "kind", "source", "rule", "work_kind")}
                                for e in it["events"]]}
    payload = {"version": VERSION, "at": _now(), "today": t, "money": money, "lift": lf, "work": work, "outcomes": outcomes,
               "hours_counts": hours, "ai_calls_by_month": _ai_calls(conn), "lost": lost, "denials": denials,
               "credits": _credits(conn, t), "registry": {"items": len(reg), "gone": len(gone)},
               "candidates": att["candidates"], "newest_data": att["newest"], "errors": errors[:20],
               "counts": {k: len(v) for k, v in lists.items()}}
    # what the scoreboard's weeks from Jan 1, 2026 read of this run (the money after the flag and the registry's losses, item
    # by item): kept in the figures, so a serverless host's copy reads them without the lists (year_figures)
    payload["year_parts"] = _year_parts(conn, lists, detail, att, gone)
    _frozen_parts(conn, payload, t)
    return payload, {"lists": lists, "detail": detail, "gone": gone}


def _frozen_parts(conn: sqlite3.Connection, payload: dict, today: str) -> None:
    """The frozen weeks that hold the scoreboard's columns and the losses frozen weeks hold, {finding id: week}, in the
    figures (year_parts 'frozen' and 'held'): the dashboard's copy holds no snapshots table, and both hosts read every
    loss by the same frozen rule (_frozen_rule)."""
    _all, held, year_weeks = _frozen(conn, today)
    payload.setdefault("year_parts", {}).update(frozen=sorted(year_weeks), held=dict(sorted(held.items())))


def _after_flag(week_row: dict) -> Any:
    """A stored week row's money after the flag (worked or not): after_flag_cents, or recovered_cents in figures stored by
    a build before Recovered meant only the money after work in RemitWatch."""
    return week_row.get("after_flag_cents", week_row.get("recovered_cents"))


def _weeks_payload(payload: dict) -> None:
    """The scoreboard's week by week money (recovered by payment week, lost by deadline week) from the payload itself: every
    week, never a cap (the owner's decision of 29 Nov 2026: the scoreboard keeps every week from SCOREBOARD_FROM on)."""
    rec = {r["key"]: r["cents"] for r in payload["money"].get("by_week") or [] if r.get("key")}
    lost = {r["week"]: r["cents"] for r in payload["lost"].get("weeks") or []}
    weeks = sorted(set(rec) | set(lost))
    payload["weeks"] = [{"week": w, "after_flag_cents": rec.get(w, 0), "lost_cents": lost.get(w, 0)} for w in weeks]


def snapshot(conn: sqlite3.Connection, payload: dict, live: dict, today: Any = None, settings: dict | None = None,
             lists: dict | None = None, yr: dict | None = None) -> dict:
    """Weekly snapshots (results_snapshots). The current week's row keeps what holds at a moment (items by state, money at
    risk) as of the newest run in the week; a week is frozen once it ended SETTLE_DAYS ago: its money figures are written
    with the settings in force, the lists behind them (finding ids and cents, so the frozen figure opens the items it
    counted, whatever happens to them later) and the hours saved that week at the minutes then in force. A frozen week is
    never written again. yr: year_figures of this payload, when the caller already read them. Returns what it did."""
    ensure_schema(conn)
    t = _today(today)
    wk = week_of(t)
    did = {"week": wk, "point": False, "frozen": []}
    row = conn.execute("SELECT final, data FROM results_snapshots WHERE week=?", (wk,)).fetchone()
    point = {"at": _now(), "states": live.get("states") or {}, "at_risk": live.get("at_risk") or {}, "given_up": live.get("given_up") or {}}
    if row is None:
        conn.execute("INSERT INTO results_snapshots (week, at, final, version, data) VALUES (?,?,0,?,?)",
                     (wk, _now(), VERSION, json.dumps({"point": point}, separators=(",", ":"))))
        did["point"] = True
    elif not row[0]:
        data = _json(row[1])
        data["point"] = point
        conn.execute("UPDATE results_snapshots SET at=?, data=? WHERE week=? AND final=0", (_now(), json.dumps(data, separators=(",", ":")), wk))
        did["point"] = True
    money_week = {r["key"]: r for r in payload["money"].get("by_week") or []}
    lost_week = {r["week"]: r for r in payload["lost"].get("weeks") or []}
    # the scoreboard's columns from Jan 1, 2026 (year_figures), frozen with a week from the week of RemitWatch's first run
    # on: a week that ended before it is worked out from the files each time, as it says on the page
    yr = yr if yr is not None else year_figures(conn, t, d=payload)
    run_week = week_of(first_run_day(conn, t))
    year_weeks = {w for w, v in yr["weeks"].items() if w >= run_week and any(v[c] for c in YEAR_COLUMNS)}
    # a settled week with money or losses that has no row yet (before the first run, or a week no run fell in) is frozen
    # the first time a run sees it, without the moment-figures nobody measured then
    have = {r[0] for r in conn.execute("SELECT week FROM results_snapshots")}
    # every week from the first run's week on gets its row, a quiet one too (nothing dated in it, no run in it: on the
    # serverless site a run comes only on a press), so each settled week is frozen by the next run, never "still moving"
    quiet, w = set(), run_week
    while w and w < wk:
        quiet.add(w)
        w = _add(w, 7)
    for w in sorted((set(money_week) | set(lost_week) | year_weeks | quiet) - have):
        if w and w < wk:
            conn.execute("INSERT OR IGNORE INTO results_snapshots (week, at, final, version, data) VALUES (?,?,0,?,?)",
                         (w, _now(), VERSION, json.dumps({"point": None}, separators=(",", ":"))))
    for w, data_raw in conn.execute("SELECT week, data FROM results_snapshots WHERE final=0 AND week < ? ORDER BY week", (wk,)).fetchall():
        end = _add(w, 6)
        if not end or _add(end, SETTLE_DAYS) > t:
            continue
        data = _json(data_raw)
        m = money_week.get(w) or {}
        data.update(money={"returned_cents": m.get("cents", 0), "a_cents": m.get("a", 0), "b_cents": m.get("b", 0),
                           "c_cents": m.get("c", 0), "items": m.get("n", 0)},
                    lost={"n": (lost_week.get(w) or {}).get("n", 0), "cents": (lost_week.get(w) or {}).get("cents", 0)},
                    lists={"returned": list((lists or {}).get(f"returned:week:{w}") or []),
                           "lost": list((lists or {}).get(f"lost:week:{w}") or [])},
                    hours=hours_saved(payload.get("hours_counts") or {}, settings or {}, week=w),
                    settings=(settings or {}).get("values"), frozen_at=_now(), rules_version=VERSION)
        if w >= run_week and w >= week_of(SCOREBOARD_FROM):
            # the week's items worked, money back, lost and given up, with the items behind each: never changed again
            data["year"] = year_summary(yr["weeks"].get(w))
            data["lists"]["year"] = {c: year_list(yr["weeks"].get(w), c) for c in YEAR_COLUMNS}
        conn.execute("UPDATE results_snapshots SET final=1, at=?, data=? WHERE week=? AND final=0",
                     (_now(), json.dumps(data, separators=(",", ":")), w))
        did["frozen"].append(w)
    return did


def snapshots(conn: sqlite3.Connection, d: dict | None = None, lists: bool = False) -> list[dict]:
    """The weekly snapshots, oldest first: the store's table, or, on a serverless host's dashboard copy (which carries no
    such table), the copy the run put in its figures, so both hosts show the same frozen weeks. lists: with each frozen
    week's lists (the store's table only; the run keeps them for the copy in its lists, see list_entries)."""
    out = []
    if _table(conn, "results_snapshots"):
        out = [{"week": w, "at": at, "final": bool(fin), "version": v, **_json(data)}
               for w, at, fin, v, data in conn.execute("SELECT week, at, final, version, data FROM results_snapshots ORDER BY week")]
    if not out:
        d = d if d is not None else dashboard(conn)
        out = [dict(s) for s in (d or {}).get("snapshots") or [] if isinstance(s, dict)]
    if not lists:
        for s in out:
            s.pop("lists", None)
    return out


def baseline(conn: sqlite3.Connection, live: dict, today: Any = None) -> dict | None:
    """The "before", frozen on the first run after the release: the worklist on that day (items and dollars by state) and
    the self-audit's counts when the run has them. Never written again. Returns it when it was written now."""
    if _meta(conn, BASELINE_KEY, None):
        return None
    t = _today(today)
    base = {"at": _now(), "day": t, "version": VERSION, "states": live.get("states") or {}, "at_risk": live.get("at_risk"),
            "given_up": live.get("given_up")}
    audit = _meta(conn, "selfcheck:audit", None)
    if isinstance(audit, dict):
        base["self_audit"] = {k: audit.get(k) for k in ("coverage", "precision", "matrix", "at") if k in audit}
    _set_meta(conn, BASELINE_KEY, base)
    return base


def refresh(conn: sqlite3.Connection, *, today: Any = None, run_id: Any = None, host: str | None = None, state: Any = None,
            force: bool = False, log: Callable | None = None) -> dict:
    """The run's step (both hosts, after detection saved its items): bring in what the page saved in the state folder
    (serverless), update the registry, work out every figure and the lists behind them, take the week's snapshot, freeze
    the "before" on the first run. Does nothing when nothing it rests on changed (data_rev). Returns {'changed', ...}."""
    import time
    t0 = time.time()
    t = _today(today)
    ensure_schema(conn)
    out: dict = {"changed": False, "host": host, "run_id": run_id}
    if state is not None:
        out["merged"] = merge_state(conn, state)
    rev = data_rev(conn, t)
    dash = _meta(conn, DASH_KEY, None)
    if not force and isinstance(dash, dict) and dash.get("rev") == rev:
        out["skipped"] = "nothing changed"
        return out
    errors: list = []
    out["registry"] = update_registry(conn, t)
    payload, lists = compute(conn, t, errors=errors, save=True)
    live = live_figures(conn, t)
    _weeks_payload(payload)
    yr = year_figures(conn, t, d=payload)
    out["snapshot"] = snapshot(conn, payload, live, t, read_settings(conn), lists=lists["lists"], yr=yr)
    # a loss the frozen rule dated on this run's day (the week of its own day froze without it) keeps that day for good:
    # recorded on the registry (flag_info 'lost_moved'), and the figures carry it, with the weeks this run froze
    if yr.get("moved") and _record_moved(conn, yr["moved"]):
        closed, windows, _reopened = _closing_days(conn)
        payload["year_parts"].update(closed_days=closed, window_days=windows)
    _frozen_parts(conn, payload, t)
    out["moved"] = len(yr.get("moved") or {})
    # the frozen weeks travel with the figures (a serverless host's dashboard copy carries meta, not the snapshots table),
    # their lists with the lists, so a frozen figure opens what it counted on either host
    snaps = snapshots(conn, lists=True)
    lists["frozen"] = {sn["week"]: sn.get("lists") or {} for sn in snaps if sn.get("final") and isinstance(sn.get("lists"), dict)}
    # every frozen week travels with the figures, never a cap (the scoreboard keeps every week from SCOREBOARD_FROM on)
    payload["snapshots"] = [{k: v for k, v in sn.items() if k != "lists"} for sn in snaps]
    payload.update(rev=rev, run_id=run_id, host=host, seconds=round(time.time() - t0, 1), detect_run=detect_run(conn),
                   first_run=(_meta(conn, BASELINE_KEY, None) or {}).get("day") or t)
    _set_meta(conn, DASH_KEY, payload)
    _set_meta(conn, LISTS_KEY, lists)
    b = baseline(conn, live, t)
    out["baseline"] = bool(b)
    conn.commit()
    out.update(changed=True, seconds=round(time.time() - t0, 1), returned_cents=payload["money"]["returned_cents"],
               items=payload["money"]["items"], candidates=payload["candidates"], errors=errors[:5])
    if log:
        log(f"results: {payload['money']['items']} items with money returned, {payload['candidates']} looked at, "
            f"{out['seconds']} s" + (f", {len(errors)} errors" if errors else ""))
    return out


def _record_moved(conn: sqlite3.Connection, moved: dict[str, str]) -> int:
    """Record on the registry the day the run gave each loss the frozen rule dated away from a week frozen without it
    (flag_info 'lost_moved'): every later run and page reads it on that day. Returns how many rows changed."""
    if not moved or not _table(conn, "results_items"):
        return 0
    rows = list(_in_rows(conn, "SELECT finding_id, flag_info FROM results_items WHERE finding_id IN ({ids})", sorted(moved)))
    n = 0
    for fid, info in rows:
        fi = _json(info)
        if fi.get("lost_moved") != moved[fid]:
            fi["lost_moved"] = moved[fid]
            conn.execute("UPDATE results_items SET flag_info=? WHERE finding_id=?", (json.dumps(fi, separators=(",", ":")), fid))
            n += 1
    return n


def merge_state(conn: sqlite3.Connection, state: Any) -> dict:
    """Serverless: copy what the page saved in the state folder into the store (the owner's figures into meta, the spot
    checks into spot_checks), so the run's figures include them. Newest answer wins; a pick is never removed."""
    ensure_schema(conn)
    out = {"settings": False, "spot": 0}
    raw = state.get(STATE_SETTINGS)
    if raw:
        rec = _json(raw.decode() if isinstance(raw, bytes) else raw)
        if rec.get("values") and rec != _meta(conn, SETTINGS_KEY, {}):
            _set_meta(conn, SETTINGS_KEY, rec)
            out["settings"] = True
    for m in state.list("results/"):
        name = m.get("name") or ""
        if not re.fullmatch(r"results/spot_checks_\d{4}\.json", name):
            continue
        data = _json((state.get(name) or b"{}").decode())
        for day, rec in (data.get("days") or {}).items():
            for p in rec.get("picks") or []:
                out["spot"] += _upsert_spot(conn, day, p, (rec.get("answers") or {}).get(p.get("finding_id")))
    return out


def _upsert_spot(conn: sqlite3.Connection, day: str, pick: dict, ans: dict | None) -> int:
    fid = pick.get("finding_id")
    if not fid:
        return 0
    conn.execute("""INSERT OR IGNORE INTO spot_checks (day, finding_id, stratum, picked_at, state, signal, payer_group, cents, basis)
                    VALUES (?,?,?,?,?,?,?,?,?)""", (day, fid, pick.get("stratum"), pick.get("picked_at"), pick.get("state"),
                                                    pick.get("signal"), pick.get("payer_group"), pick.get("cents"), pick.get("basis")))
    if ans and ans.get("answer") in SPOT_ANSWERS:
        cur = conn.execute("SELECT answered_at FROM spot_checks WHERE day=? AND finding_id=?", (day, fid)).fetchone()
        if not cur or not cur[0] or str(cur[0]) < str(ans.get("answered_at") or ""):
            conn.execute("UPDATE spot_checks SET answer=?, reason=?, note=?, who=?, answered_at=? WHERE day=? AND finding_id=?",
                         (ans.get("answer"), ans.get("reason"), ans.get("note"), ans.get("who"), ans.get("answered_at"), day, fid))
            return 1
    return 0


# ------------------------------------------------------------------------------------------------------------ reading
def dashboard(conn: sqlite3.Connection) -> dict | None:
    """What the run stored (both hosts), or None before the first run that worked it out."""
    d = _meta(conn, DASH_KEY, None)
    return d if isinstance(d, dict) and d.get("version") else None


def stale(conn: sqlite3.Connection, today: Any = None) -> bool:
    """Whether the stored figures rest on older data than the store holds now."""
    d = dashboard(conn)
    return d is None or d.get("rev") != data_rev(conn, today)


def detect_run(conn: sqlite3.Connection) -> str | None:
    """When the newest analysis finished (the figures are worked out again after each one)."""
    if not _table(conn, "detection_runs"):
        return None
    r = conn.execute("SELECT MAX(finished_at) FROM detection_runs").fetchone()
    return r[0] if r else None


def needs_compute(conn: sqlite3.Connection) -> bool:
    """A server's page works the figures out itself only before the first run that did, after an analysis that came after
    them (new data), or after a deploy that changed the rules (VERSION: figures an older build stored, review rv2-8). Work
    a person recorded since shows after the next run; the run's own step (refresh) keeps them current on both hosts."""
    d = dashboard(conn)
    return d is None or d.get("detect_run") != detect_run(conn) or str(d.get("version") or "") != VERSION


def _minutes_at(settings: dict | None, day: str) -> dict:
    """The minutes in force on a day: the newest version the owner saved on or before it (the history keeps each), the
    defaults before the first save."""
    from .runtime import practice_date
    best = None
    for h in (settings or {}).get("history") or []:
        at = practice_date(str(h.get("at") or ""))       # the practice's day of the save, as the weeks are counted
        if at and at <= day and (best is None or at >= best[0]):
            best = (at, h)
    got = ((best[1].get("values") or {}).get("minutes") if best else None) or {}
    return {k: got.get(k, v) for k, v in DEFAULT_SETTINGS["minutes"].items()}


def hours_saved(counts: dict | None, settings: dict, week: str | None = None) -> dict:
    """The estimate (labelled as one): each thing RemitWatch did times the minutes the owner set for it, at the minutes in
    force the week it happened (editing a figure prices what happens from then on; the history keeps the earlier ones).
    counts None (no run has worked them out yet): every count and hour is None. week: only that week's things (a frozen
    week keeps its own hours)."""
    cur = {k: v for k, v in DEFAULT_SETTINGS["minutes"].items()}
    cur.update(((settings or {}).get("values") or {}).get("minutes") or {})
    if counts is None:
        return {"rows": [{"key": k, "label": MINUTE_LABELS[k], "n": None, "items": None, "minutes": cur.get(k), "hours": None}
                         for k in HOUR_KINDS], "hours": None}
    by_week = counts.get("by_week") or {}
    items = counts.get("items") or {}
    rows = []
    total = 0.0
    priced: dict[str, dict] = {}
    for k in HOUR_KINDS:
        weeks = {wk: n for wk, n in (by_week.get(k) or {}).items() if week is None or wk == week}
        n = int(sum(weeks.values()) if week is not None else (counts.get(k) or 0))
        mins = 0.0
        for wk, cnt in weeks.items():
            if wk:
                if wk not in priced:
                    priced[wk] = _minutes_at(settings, _add(wk, 6) or wk)
                mins += cnt * float(priced[wk].get(k) or 0)
        undated = n - sum(cnt for wk, cnt in weeks.items() if wk)
        mins += max(undated, 0) * float(cur.get(k) or 0)
        h = mins / 60
        total += h
        rows.append({"key": k, "label": MINUTE_LABELS[k], "n": n, "items": items.get(k) if week is None else None,
                     "minutes": cur.get(k), "hours": round(h, 1)})
    return {"rows": rows, "hours": round(total, 1)}


def roi(payload: dict, settings: dict, today: Any = None) -> dict:
    """Cost and ROI by month with the owner's costs: hosting and other costs, fax pages at their price, AI calls at theirs.
    ROI = the month's money recovered through RemitWatch (bucket a: paid after a person's work in RemitWatch) over its cost
    (the headline); beside it the lift-adjusted ROI: (a) scaled by the share of the worked items' money that the unworked
    rate does not explain, over the cost. Money paid after the flag with nobody working it in RemitWatch (b, c) is never
    RemitWatch's return (the owner, 29 Nov 2026: "RemitWatch hasn't saved us any money because nothing has been worked on
    the platform yet")."""
    t = _today(today)
    costs = (settings or {}).get("values", {}).get("costs") or DEFAULT_SETTINGS["costs"]
    money = payload.get("money") or {}
    lf = payload.get("lift") or {}
    # the lift-adjusted return rests on the measured lift: with fewer than MIN_RATE_N cases on either side there is none
    enough = bool(lf.get("enough"))
    w_ret = (lf.get("worked") or {}).get("returned_cents") or 0
    factor = max(0.0, min(1.0, (lf.get("incremental_cents") or 0) / w_ret)) if w_ret > 0 else 0.0
    pages = (payload.get("work") or {}).get("fax_pages_by_month") or {}
    ai = payload.get("ai_calls_by_month") or {}
    by_month = {r["key"]: r for r in money.get("by_month") or []}
    first = (money.get("first_flag") or t)[:7]
    # every month from the first flag to this one, and on to the newest month with money after work in it (an EFT dated
    # ahead is in Recovered: it is in the return too, review rv2-10); every month counts in the totals, the page shows the
    # newest MONTHS_SHOWN of them
    last = max([t[:7]] + [str(k)[:7] for k, v in by_month.items() if k and int(v.get("a") or 0)])
    months, m = [], first
    while m <= last and len(months) < 1200:
        months.append(m)
        y, mo = int(m[:4]), int(m[5:7]) + 1
        m = f"{y + (mo > 12)}-{(mo - 1) % 12 + 1:02d}"
    rows = []
    fixed = round((float(costs.get("hosting_month") or 0) + float(costs.get("other_month") or 0)) * 100)
    for m in months:
        r = by_month.get(m) or {}
        cost = fixed + round(pages.get(m, 0) * float(costs.get("fax_page") or 0) * 100) + round(ai.get(m, 0) * float(costs.get("ai_call") or 0) * 100)
        top = int(r.get("a") or 0)
        cons = int(round((r.get("a") or 0) * factor)) if enough else None
        rows.append({"month": m, "returned_cents": top, "conservative_cents": cons, "cost_cents": cost, "fax_pages": pages.get(m, 0),
                     "ai_calls": ai.get(m, 0), "roi": round(top / cost, 2) if cost > 0 else None,
                     "roi_conservative": round(cons / cost, 2) if cost > 0 and cons is not None else None})
    tot_cost = sum(r["cost_cents"] for r in rows)
    tot = sum(r["returned_cents"] for r in rows)
    tot_cons = sum(r["conservative_cents"] for r in rows) if enough else None
    return {"months": rows[-MONTHS_SHOWN:], "months_all": len(rows), "cost_cents": tot_cost, "returned_cents": tot, "conservative_cents": tot_cons,
            "roi": round(tot / tot_cost, 2) if tot_cost > 0 else None,
            "roi_conservative": round(tot_cons / tot_cost, 2) if tot_cost > 0 and tot_cons is not None else None,
            "factor": round(factor, 3) if enough else None, "costs_set": tot_cost > 0, "enough": enough,
            "basis": ("The return is the money recovered through RemitWatch (paid after someone worked the item in RemitWatch) over "
                      "what RemitWatch cost that month; money that came back with nobody working it in RemitWatch is not counted. The "
                      "return counting only what the work added takes the share of that money that similar unworked items do not "
                      "explain" + ("." if enough else f"; it needs {MIN_RATE_N} worked and {MIN_RATE_N} unworked items: not enough cases yet."))}


# ------------------------------------------------------------------------------------------------------------- lists
FROZEN_RE = re.compile(r"(returned|lost):week:(\d{4}-\d{2}-\d{2})")


def list_entries(conn: sqlite3.Connection, key: str, today: Any = None, lists: dict | None = None,
                 spot_rows: list[dict] | None = None) -> list[list]:
    """The items behind one figure: [[finding id, cents], ...] in the order shown. Live keys are counted on the findings
    table now ('given_up', every write-off standing now: the self-check's own items when it stores them); the scoreboard's
    columns from Jan 1, 2026 ('<column>:since', '<column>:week:<week>') are year_figures'; a frozen week's figure opens the
    list frozen with it ('returned:week_now:<week>' opens that week's money as read today); every other key is the run's
    own list, from the same run as the figure."""
    t = _today(today)
    if key.startswith("mistake:"):
        # "Listed by mistake" (remitwatch.mistakes): counted on the reports at the moment of asking, on both hosts
        from . import mistakes
        return mistakes.list_entries(conn, key, spot_rows)
    if key.startswith("audit:"):
        # money on the table (Results' panel, selfcheck.money_table): the newest weekly self-audit's lines of one kind of
        # money, as the audit kept them ('audit:<listed|held|gap|unseen>:<row>'); its count is the panel's figure
        from . import selfcheck
        parts = key.split(":")
        if len(parts) != 3 or parts[1] not in ("listed", "held") + selfcheck.LINE_LISTS or parts[2] not in selfcheck.ROWS:
            raise KeyError(key)
        return selfcheck.audit_entries(conn, parts[1], parts[2])
    if key == "given_up":
        g = _given_up_selfcheck(conn, t)
        if g and g.get("ids") is not None:
            return sorted(g["ids"], key=lambda x: (-x[1], x[0]))
    if key in LIVE_KEYS:
        fc = _cols(conn, "findings")
        w, p = live_sql(key, t, fc)
        col, cp = live_cents(key, t)        # the same dollars the figure adds (live_figures)
        if key == "at_risk":
            sql, args = f"SELECT f.finding_id, {col} FROM findings f WHERE {w} ORDER BY {_last_day_sql(t, fc)}, f.finding_id", cp + p
        else:
            sql, args = f"SELECT f.finding_id, {col} FROM findings f WHERE {w} ORDER BY COALESCE({col},0) DESC, f.finding_id", cp + p + cp
        return [[r[0], int(r[1] or 0)] for r in conn.execute(sql, args)]
    got = lists if lists is not None else _meta(conn, LISTS_KEY, {}) or {}
    y = YEAR_KEY_RE.fullmatch(key)
    if y and not (y.group(1) == "returned" and y.group(2)):
        # the scoreboard's columns from Jan 1, 2026 (year_figures): a frozen week opens what it froze (a week frozen before the
        # scoreboard kept its columns, its own losses), every other week and the Since line open today's reading
        col, kind, wk = y.group(1), y.group(2), y.group(3)
        frozen = (got.get("frozen") or {}).get(wk) if kind == "week" else None
        if isinstance(frozen, dict):
            fy = frozen.get("year")
            if isinstance(fy, dict) and col in fy:
                return list(fy[col])
            if col == "lost" and "lost" in frozen and wk >= week_of(first_run_day(conn, t)):
                return list(frozen["lost"])
        yr = year_figures(conn, t)
        return year_list(year_since(yr) if kind is None else yr["weeks"].get(wk), col)
    m = FROZEN_RE.fullmatch(key)
    if m:
        frozen = (got.get("frozen") or {}).get(m.group(2))
        if isinstance(frozen, dict):
            return list(frozen.get(m.group(1)) or [])
    if key.startswith("returned:week_now:"):
        key = "returned:week:" + key.split(":", 2)[2]
    if key not in (got.get("lists") or {}) and key.startswith("returned:a_month:") and isinstance(got.get("detail"), dict):
        # figures an older build stored (before the return linked its months, review rv2-8): the month's money after work
        # from each item's stored events, until the next run stores the list itself
        mo = key.split(":", 2)[2]
        ids = {f: sum(int(e.get("counted_cents") or 0) for e in (d.get("events") or [])
                      if e.get("bucket") == "a" and str(e.get("date") or "")[:7] == mo) for f, d in got["detail"].items()}
        return sorted(([f, c] for f, c in ids.items() if c > 0), key=lambda x: (-x[1], x[0]))
    if key not in (got.get("lists") or {}):
        raise KeyError(key)
    return got["lists"][key]


def list_rows(conn: sqlite3.Connection, key: str, *, today: Any = None, page: int = 0, per: int = 50, show_phi: bool = False,
              spot_rows: list[dict] | None = None) -> dict:
    """One page of the items behind a figure, with what each brought back and why: {'key', 'total', 'items': [...]}.
    Items no longer listed show what the registry kept of them. spot_rows: the spot checks as the page reads them (a
    serverless page's are in the state folder), for "Listed by mistake"'s lists."""
    t = _today(today)
    stored = _meta(conn, LISTS_KEY, {}) or {}
    entries = list_entries(conn, key, t, stored, spot_rows)
    # an item worked counts once, with no dollars of its own in the figure: its list shows each item's dollars short
    worked = key.startswith("worked:") and bool(YEAR_KEY_RE.fullmatch(key))
    total = len(entries)
    per = max(1, min(int(per or 50), 500))
    page = max(0, int(page or 0))
    part = entries[page * per:(page + 1) * per]
    if key.startswith(("audit:gap:", "audit:unseen:")):
        # the self-audit's gaps, and the lines nothing on file can judge yet, are lines, not items: their rows say how RemitWatch
        # holds each (selfcheck.audit_rows), the month of service only, and the bill as the claim id only when the names switch is on
        from . import selfcheck
        return {"key": key, "total": total, "page": page, "per": per,
                "items": selfcheck.audit_rows(conn, part, show_phi=show_phi, list_name=key.split(":")[1])}
    ids = [e[0] for e in part]
    found: dict[str, dict] = {}
    if ids and _fx(conn):
        fc = _cols(conn, "findings")
        sel = [c for c in ("finding_id", "signal", "category", "payer_group", "procedure_code", "service_date", "shortfall_cents",
                           "work_state", "status", "appeal_deadline", "state_basis", "patient_control_number", "first_seen",
                           "expected_value_cents", "recovery_basis") if c in fc]
        _temp_ids(conn, "rs_lr", ids)
        for r in conn.execute(f"SELECT {', '.join(sel)} FROM findings WHERE finding_id IN (SELECT id FROM temp.rs_lr)"):
            found[r[0]] = dict(zip(sel, r))
        _drop(conn, "rs_lr")
    labels = _labels()
    detail = stored.get("detail") or {}
    gone = stored.get("gone") or {}
    rows = []
    audit = key.startswith(("audit:listed:", "audit:held:"))
    for e in part:
        fid, cents = e[0], e[1]
        f = found.get(fid)
        d = detail.get(fid) or {}
        g = gone.get(fid) or {}
        row = {"finding_id": fid, "cents": cents, "listed": f is not None}
        src = f or g
        sig = src.get("signal")
        row.update(signal=sig, label=labels.get(sig or "", sig or ""), payer_group=src.get("payer_group"), procedure_code=src.get("procedure_code"),
                   service_date=(f or {}).get("service_date") or g.get("service_month"), work_state=(f or {}).get("work_state"),
                   status=(f or {}).get("status"), appeal_deadline=(f or {}).get("appeal_deadline"),
                   state_basis=((f or {}).get("state_basis") or "")[:200], first_flagged=d.get("F") or g.get("first_flagged"),
                   shortfall_cents=(f or {}).get("shortfall_cents", g.get("flagged_cents")),
                   expected_value_cents=(f or {}).get("expected_value_cents"), recovery_basis=(f or {}).get("recovery_basis"))
        if worked:
            row["cents"] = int(row.get("shortfall_cents") or 0)
        if d:
            row.update(a=d.get("a"), b=d.get("b"), c=d.get("c"), returned=d.get("returned"), taken_back=d.get("taken_back"),
                       events=d.get("events") or [], members=d.get("members") or [])
        if audit and len(e) > 2 and not e[2]:
            # a line of money on the table no usual payment sizes (selfcheck.audit_entries): its dollars are blank, never
            # "$0" nor the item's own figure, and its row names its charge, as the figure that opened the list does
            from .selfcheck import unsized_words
            row.update(cents=None, sized=False, charge_cents=e[3],
                       events=[{"rule": unsized_words(e[3])}] + list(row.get("events") or []))
        if show_phi and f:
            row["claim_id"] = f.get("patient_control_number")
        rows.append(row)
    return {"key": key, "total": total, "page": page, "per": per, "items": rows}


CSV_COLUMNS = (("finding_id", "Finding ID"), ("label", "What it is"), ("payer_group", "Payer group"), ("procedure_code", "Code"),
               ("service_date", "Service date"), ("first_flagged", "First flagged"), ("work_state", "State"), ("status", "Status"),
               ("cents", "Dollars"), ("a", BUCKET_LABELS["a"]), ("b", BUCKET_LABELS["b"]), ("c", BUCKET_LABELS["c"]),
               ("taken_back", "Taken back"), ("expected_value_cents", "Likely worth"), ("recovery_basis", "How likely worth is worked out"),
               ("rule", "Why it counts"))
CSV_MONEY = frozenset({"cents", "a", "b", "c", "taken_back", "expected_value_cents"})
STATUS_WORDS = {"open": "To do", "in_progress": "Started", "appealed": "Sent", "resolved": "Paid", "lost": "Lost", "dismissed": "Let go"}


def _dollars(cents: Any) -> str:
    """Cents as dollars with two decimals (the app's other exports write money this way); blank for none."""
    if cents is None or cents == "":
        return ""
    c = int(cents)
    return f"{'-' if c < 0 else ''}{abs(c) // 100}.{abs(c) % 100:02d}"


def list_csv(conn: sqlite3.Connection, key: str, *, today: Any = None, show_phi: bool = False, spot_rows: list[dict] | None = None) -> str:
    """Every item behind a figure as CSV, dollars with two decimals under plain headers (no patient details; the claim ID
    only when the names switch is on)."""
    import csv
    import io
    buf = io.StringIO()
    cols = list(CSV_COLUMNS) + ([("claim_id", "Claim ID")] if show_phi else [])
    w = csv.writer(buf)
    w.writerow([h for _k, h in cols])
    got = list_rows(conn, key, today=today, page=0, per=500, show_phi=show_phi, spot_rows=spot_rows)
    pages = (got["total"] + 499) // 500
    for pg in range(max(pages, 1)):
        part = got if pg == 0 else list_rows(conn, key, today=today, page=pg, per=500, show_phi=show_phi, spot_rows=spot_rows)
        for r in part["items"]:
            rule = "; ".join(e.get("rule") or "" for e in (r.get("events") or [])[:3])
            vals = dict(r, rule=rule, work_state=STATE_LABELS.get(r.get("work_state") or "", r.get("work_state")),
                        status=STATUS_WORDS.get(r.get("status") or "", r.get("status")))
            w.writerow([_dollars(vals.get(k)) if k in CSV_MONEY else _csv_safe(vals.get(k)) for k, _h in cols])
    return buf.getvalue()


def _csv_safe(v: Any) -> Any:
    """A cell a spreadsheet would read as a formula starts with an apostrophe."""
    if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + v
    return "" if v is None else v


# -------------------------------------------------------------------------------------------------------- scoreboard
def scoreboard(conn: sqlite3.Connection, today: Any = None) -> dict:
    """Today's money scoreboard: recovered (the top line, to date), lost to deadlines, at risk in the next 14 days and given
    up without a decision, week by week. Recovered comes from the run's figures (None before the first run: the page shows
    a dash): the money after work in RemitWatch (bucket a) and nothing else; each week's row gives the week's money after
    the flag, worked or not, as after_flag_cents (one name for each figure); lost to deadlines and given up are the year's (year_figures: since Jan 1, 2026, the totals the Since line
    shows and the week rows add up to, each opening its list, 'keys'); at risk is counted now on the findings table. A
    frozen week shows what was frozen and opens the list frozen with it; where money moved in that week since, the reading
    of today is given beside it (now_cents, opening its own list)."""
    t = _today(today)
    d = dashboard(conn)
    live = live_figures(conn, t)
    # every week from the week holding Jan 1, 2026 on (the owner's decision of 29 Nov 2026), as read today (year_figures):
    # the scoreboard's lost to deadlines and given up without a decision, on every tile, week and list, are the year's own
    # (one definition of each: tests/test_one_definition.py); a frozen week keeps what it froze
    yr = year_figures(conn, t, d=d)
    since = year_summary(year_since(yr))
    # Recovered is what RemitWatch can claim: money paid after a person's work in RemitWatch (bucket a). Money that came
    # back after the flag with nobody working it there stays in Money back, never here (the owner, 29 Nov 2026)
    out = {"recovered_cents": d["money"].get("a_cents", 0) if d else None, "lost_cents": since["lost_cents"],
           "at_risk_cents": live["at_risk"]["cents"], "given_up_cents": since["given_up_cents"], "as_of": (d or {}).get("at"),
           "today": t, "counts": {"recovered": d["money"].get("a_items", 0) if d else None, "lost": since["lost_n"],
                                  "at_risk": live["at_risk"]["n"], "given_up": since["given_up_n"]},
           "basis": {"recovered": ("Money paid after someone worked the item in RemitWatch (a fax, an appeal or claim marked Sent, a "
                                   "call or portal check logged, a bill to the patient or a second payer), inside the payer's usual "
                                   "answer time. Money that came back after the flag with no work in RemitWatch inside the payer's "
                                   "answer time is not counted: it is in Money back."),
                     "lost": f"{SINCE_LABEL}. {YEAR_BASIS['lost']}",
                     "at_risk": f"Work now items whose filing date is in the next {AT_RISK_DAYS} days, the billers' work only: the "
                                "owner's contract questions are on the owner's own line.",
                     "given_up": f"{SINCE_LABEL}. {YEAR_BASIS['given_up']}"},
           "given_up_source": "results", "keys": {"recovered": "returned:a", "lost": "lost:since", "given_up": "given_up:since"}}
    # the self-check's own reading of money given up (every write-off standing now, whenever it was made), beside the figure
    # as a cross-check that opens nothing: never a second figure under the same name
    g = live.get("given_up_selfcheck")
    if g:
        out["given_up_check"] = {"cents": g.get("cents"), "n": g.get("n"), "at": g.get("at"), "source": "selfcheck"}
    # the money the owner's skin substitute policy lets go, apart from every figure above (one definition: skin_policy_figure)
    out["skin_policy"] = skin_policy_figure(conn, t)
    # the owner's open questions and what their windows took since Jan 1, 2026: one line of their own, in none of the
    # figures above (owner_work_figure, the one the weekly email says)
    out["owner_work"] = owner_work_figure(conn, t, yr=yr, live=live)
    # and what the owner's rule for a code from every payer lets go, on its own line (one definition: owner_rule_figure)
    out["owner_rule"] = owner_rule_figure(conn, t)
    if live["at_risk"].get("expected_n"):
        out["at_risk_expected_cents"] = live["at_risk"]["expected_cents"]
        out["counts"]["at_risk_expected"] = live["at_risk"]["expected_n"]
        out["basis"]["at_risk_expected"] = ("Each at-risk item's dollars at stake times its pattern's recovery rate (payer group, code "
                                            "and reason, from the payment archive), where the run has worked it out.")
    # a frozen week keeps what it froze and gives today's reading beside it where it moved since
    cur = week_of(t)
    first = week_of(min(SCOREBOARD_FROM, t))
    run_week = week_of(first_run_day(conn, t))
    weeks: dict = {}

    def row(wk: str) -> dict:
        if wk not in weeks:
            s = year_summary(yr["weeks"].get(wk))
            weeks[wk] = {"week": wk, "after_flag_cents": 0, "lost_cents": s["lost_cents"], "at_risk_cents": None,
                         "given_up_cents": s["given_up_cents"], "worked_n": s["worked_n"], "back_cents": s["back_cents"],
                         "back_n": s["back_n"], "lost_n": s["lost_n"], "given_up_n": s["given_up_n"],
                         # a week that ended before RemitWatch's first run was never measured while it went: worked out from
                         # the files each time it is read
                         "from_files": wk < run_week}
        return weeks[wk]
    for wk in scoreboard_weeks(t):
        row(wk)
    for wk, v in yr["weeks"].items():
        if wk > cur and any(v[c] for c in YEAR_COLUMNS):
            row(wk)                     # money or a write-off dated ahead (an EFT dated next Monday): a later row
    for r in (d or {}).get("weeks") or []:
        if r.get("week") and r["week"] >= first:
            row(r["week"])["after_flag_cents"] = _after_flag(r) or 0
    keys = ("worked_n", "back_cents", "back_n", "lost_cents", "lost_n", "given_up_cents", "given_up_n")
    for sn in snapshots(conn, d):
        if sn["week"] < first:
            continue
        pt = sn.get("point") or {}
        w = row(sn["week"])
        if pt.get("at_risk"):
            w["at_risk_cents"] = pt["at_risk"].get("cents")
        if sn.get("final") and sn.get("money"):
            now = w["after_flag_cents"]
            w["after_flag_cents"] = sn["money"].get("returned_cents", now)
            w["frozen"] = True
            w["frozen_at"] = str(sn.get("frozen_at") or "")[:10] or None
            if now != w["after_flag_cents"]:
                w["now_cents"] = now
            # frozen under an older build's counting rules: today's reading beside it can differ with nothing new since, and
            # the page says the rules changed, never that money came or was taken back (review rv3-version-1)
            if str(sn.get("rules_version") or "") != VERSION:
                w["older_rules"] = True
            reading = {k: w[k] for k in keys}
            if isinstance(sn.get("year"), dict):
                w.update({k: sn["year"][k] for k in keys if k in sn["year"]})
                w["from_files"] = False
            elif sn.get("lost") and sn["week"] >= run_week:
                # a week measured while it went but frozen before the scoreboard kept its columns: the losses it froze
                # stand, the rest is read today (a week that ended before the first run is worked out from the files, its
                # losses too: nothing was measured while it went)
                w["lost_cents"] = int(sn["lost"].get("cents") or 0)
                w["lost_n"] = int(sn["lost"].get("n") or 0)
            moved = {k: reading[k] for k in keys if reading[k] != w[k]}
            if moved:
                w["now"] = moved
    for wk, x in weeks.items():
        # a week measured while it went whose figures should have settled (it ended SETTLE_DAYS ago) but that no run has
        # frozen yet (no run since: the serverless site runs on a press): the next run freezes it, and the page says so
        if not x.get("frozen") and not x["from_files"] and (_add(wk, 6 + SETTLE_DAYS) or "9999") <= t:
            x["settled"] = True
    w = row(cur)
    w["at_risk_cents"] = live["at_risk"]["cents"]
    # the practice's own week: money dated later (an EFT dated next Monday, a posting typed ahead) adds a later row, never
    # a later "this week" (Today's strip and Results' This week read this key, review uiv-m)
    out["this_week"] = cur
    out["weeks"] = [weeks[k] for k in sorted(weeks) if first <= k <= cur] + [weeks[k] for k in sorted(weeks) if k > cur]
    out["given_up_weeks"] = "written off in that week"
    # the Since line: every column's total from Jan 1, 2026, as read today, each with its basis and the list behind it
    s = since
    out["scoreboard_from"] = SCOREBOARD_FROM
    out["since"] = dict(s, label=SINCE_LABEL, start=SCOREBOARD_FROM, first_run=first_run_day(conn, t),
                        returned_cents=s["returned_cents"] if yr["flag_known"] else None,
                        at_risk_cents=live["at_risk"]["cents"], at_risk_n=live["at_risk"]["n"],
                        basis=dict(YEAR_BASIS, at_risk=out["basis"]["at_risk"]),
                        keys={"worked": "worked:since", "back": "back:since", "returned": "returned:since", "lost": "lost:since",
                              "given_up": "given_up:since", "at_risk": "at_risk"})
    return out


def skin_policy_figure(conn: sqlite3.Connection, today: Any = None) -> dict:
    """The money the owner's skin substitute policy lets go (remitwatch.states.SKIN_RULE): the items it holds now (accepted
    with that rule, live), their dollars, the part still inside a window (its one last day, states.last_day: the item's own
    date until it passes, then the last day any of its windows stays open, closes_on; an item with no date at all counts as
    still inside, never lost by default),
    by payer group and by reason, what EMA wrote off on them, and the policy's record. Today's line, the Work page's flag,
    Results and the weekly summary show this one figure; it is never in 'given up without a decision', 'lost to deadlines'
    or 'at risk'. written_off_cents also holds what EMA wrote off while the policy was in force on the items it does not
    hold (an item that expired before the owner decided, one the owner turned back to the work since: owner_policy), apart
    as other_written_off_n and other_written_off_cents: given up leaves out exactly those (live_sql's given_up:skin)."""
    from .codes import CARC
    from .states import SKIN_BASIS, SKIN_RULE, skin_policy
    t = _today(today)
    rec = skin_policy(conn)
    out = {"on": rec["on"], "by": rec["by"], "at": rec["at"], "default": rec["default"], "basis": SKIN_BASIS, "n": 0, "cents": 0,
           "recoverable_n": 0, "recoverable_cents": 0, "written_off_cents": 0, "other_written_off_n": 0, "other_written_off_cents": 0,
           "by_payer": [], "by_reason": [], "today": t}
    if not _table(conn, "findings"):
        return out
    fc = _cols(conn, "findings")
    if not {"work_state", "state_rule", "stale", "shortfall_cents"} <= fc:
        return out
    last = _last_day_sql(t, fc)
    closes = "f.closes_on" if "closes_on" in fc else "NULL"
    wo = "COALESCE(f.written_off_cents, 0)" if "written_off_cents" in fc else "0"
    inside = f"(({last}) >= ? OR COALESCE({closes}, '') >= ? OR (({last}) IS NULL AND {closes} IS NULL))"
    # a routine-rate review or a clinician's rate gap stands for claims, each with its own window (evidence 'deadlines':
    # [day, claims, cents]): only those still inside are recoverable, as Work, Today and at risk count it (live_cents)
    sigs = ",".join(f"'{s}'" for s in WINDOWED_SIGNALS)
    inside_cents = ("(CASE WHEN f.signal IN (" + sigs + ") AND json_valid(f.evidence) AND json_type(f.evidence, '$.deadlines') = 'array' "
                    "THEN MIN(COALESCE(f.shortfall_cents, 0), (SELECT COALESCE(SUM(CAST(json_extract(d.value, '$[2]') AS INTEGER)), 0) "
                    f"FROM json_each(f.evidence, '$.deadlines') d WHERE {_ROW_LAST_DAY} >= ?)) "
                    f"WHEN {inside} THEN COALESCE(f.shortfall_cents, 0) ELSE 0 END)") if "evidence" in fc and "signal" in fc else \
        f"(CASE WHEN {inside} THEN COALESCE(f.shortfall_cents, 0) ELSE 0 END)"
    n_args = 3 if "evidence" in fc and "signal" in fc else 2
    payers: dict = defaultdict(lambda: {"n": 0, "cents": 0, "recoverable_cents": 0})
    reasons: dict = defaultdict(lambda: {"n": 0, "cents": 0, "recoverable_cents": 0})
    # the items it holds, as Work's own list of them reads them (a status a person set since the newest run decides first:
    # an item a person pressed Started on is theirs again, on every page at once; insights.skin_held_sql)
    from .insights import skin_held_sql
    held = skin_held_sql(conn) or f"(f.work_state = 'accepted' AND f.state_rule = '{SKIN_RULE}')"
    for grp, carc, cents, rc, w in conn.execute(
            f"""SELECT COALESCE(f.payer_group, 'Unknown'), COALESCE(f.carc, ''), COALESCE(f.shortfall_cents, 0), {inside_cents}, {wo}
                FROM findings f WHERE COALESCE(f.stale, 0) = 0 AND {held}""", (t,) * n_args):
        cents, rc = int(cents or 0), int(rc or 0)
        out["n"] += 1
        out["cents"] += cents
        out["written_off_cents"] += int(w or 0)
        for agg, key in ((payers, grp), (reasons, carc)):
            agg[key]["n"] += 1
            agg[key]["cents"] += cents
            agg[key]["recoverable_cents"] += rc
        if rc:
            out["recoverable_n"] += 1
            out["recoverable_cents"] += rc
    if {"owner_policy", "written_off_cents", "written_off_on", "service_date", "status", "category"} <= fc \
            and _table(conn, "finding_events"):
        w2, p2 = live_sql("given_up:skin", t, fc)
        n2, c2 = conn.execute(f"SELECT COUNT(*), COALESCE(SUM(f.written_off_cents), 0) FROM findings f WHERE {w2}", p2).fetchone()
        out["other_written_off_n"], out["other_written_off_cents"] = int(n2 or 0), int(c2 or 0)
        out["written_off_cents"] += int(c2 or 0)
    out["by_payer"] = [dict(v, payer_group=k) for k, v in sorted(payers.items(), key=lambda kv: (-kv[1]["cents"], kv[0]))]
    out["by_reason"] = [dict(v, reason=k, text=CARC.get(k, "")) for k, v in sorted(reasons.items(), key=lambda kv: (-kv[1]["cents"], kv[0]))]
    return out


OWNER_RULE_WORDS = "Not pursued by the owner's rule"


def owner_rule_figure(conn: sqlite3.Connection, today: Any = None) -> dict:
    """What the owner's rule for a code from every payer lets go (the owner's decision of 1 Dec 2026: 77600 is never pursued,
    from any payer): the items it let go (actions.owner_rule_ids), their dollars short, the part still inside a window
    (states' last day, as Work dates it), by payer group and by code; and the parts the analysis leaves out of the amounts
    of items kept for their other codes (evidence 'not_pursued', remitwatch.detect: a claim's 77600 among its other lines,
    whatever has become of the claim since; an item with no amount of its own, a reason EMA posts as contractual, has no
    part). One figure on its own line, 'Not pursued by the owner's rule: N items, $X' (words): Today, Results' scoreboard
    and the weekly summary show it. An owner-approved policy: never in given up without a decision, lost to deadlines or
    at risk. Nothing is read where no such rule was ever made (actions.owner_rule_ever: Today asks on every visit)."""
    from .actions import owner_rule_ever, owner_rule_ids
    from .archive_rules import code_rule_ok, read_hide_rules, rule_codes
    t = _today(today)
    out: dict = {"n": 0, "cents": 0, "recoverable_n": 0, "recoverable_cents": 0, "parts_n": 0, "parts_cents": 0, "codes": [],
                 "by_payer": [], "by_code": [], "today": t, "words": ""}
    if not _table(conn, "findings"):
        return out
    rules = [r for r in read_hide_rules(conn) if code_rule_ok(r)]
    codes = sorted({c for r in rules for c in rule_codes(r)})
    out["codes"] = codes
    fc = _cols(conn, "findings")
    held = owner_rule_ids(conn) if _table(conn, "finding_events") else set()
    if held and {"status", "shortfall_cents", "evidence"} <= fc:
        last = _last_day_sql(t, fc)
        payers: dict = defaultdict(lambda: {"n": 0, "cents": 0})
        by_code: dict = defaultdict(lambda: {"n": 0, "cents": 0})
        pc = "f.procedure_code" if "procedure_code" in fc else "NULL"
        bc = "f.billed_code" if "billed_code" in fc else "NULL"
        for fid, grp, code, billed, cents, day, ev in conn.execute(
                f"""SELECT f.finding_id, COALESCE(f.payer_group, 'Unknown'), {pc}, {bc}, COALESCE(f.shortfall_cents, 0), {last},
                           f.evidence FROM findings f WHERE COALESCE(f.stale, 0) = 0 AND f.status = 'dismissed'"""):
            if fid not in held:
                continue
            cents = int(cents or 0)
            out["n"] += 1
            out["cents"] += cents
            if not day or str(day) >= t:            # no date at all counts as still inside, never lost by default
                out["recoverable_n"] += 1
                out["recoverable_cents"] += cents
            payers[grp]["n"] += 1
            payers[grp]["cents"] += cents
            mine = next((c for c in (billed, code) if c in codes), None) or next(iter(sorted(_np_codes(ev) & set(codes))), None) \
                or (codes[0] if len(codes) == 1 else "")
            by_code[mine]["n"] += 1
            by_code[mine]["cents"] += cents
        out["by_payer"] = [dict(v, payer_group=k) for k, v in sorted(payers.items(), key=lambda kv: (-kv[1]["cents"], kv[0]))]
        out["by_code"] = [dict(v, code=k) for k, v in sorted(by_code.items(), key=lambda kv: (-kv[1]["cents"], kv[0]))]
    if "evidence" in fc and owner_rule_ever(conn):
        # the parts the analysis left out of items kept for their other codes (a claim's 77600 among its other lines)
        for (ev,) in conn.execute("""SELECT evidence FROM findings WHERE COALESCE(stale, 0) = 0 AND shortfall_cents IS NOT NULL
                                     AND evidence LIKE '%"not_pursued"%'"""):
            np = _json(ev).get("not_pursued")
            if isinstance(np, dict):
                out["parts_n"] += 1
                out["parts_cents"] += int(np.get("cents") or 0)
    words = f"{OWNER_RULE_WORDS}: {_items(out['n'])}, {usd(out['cents'])}"
    if out["parts_n"]:
        words += f", and {usd(out['parts_cents'])} left out of {_items(out['parts_n'])} kept for their other codes"
    out["words"] = words + (f" (code {', '.join(codes)} from every payer)." if codes else ".")
    return out


def _np_codes(ev: Any) -> set:
    """The codes an item lists in its evidence (its claim's codes and lines), for the owner's rule's figure by code."""
    from .archive_rules import listed_codes
    return set(listed_codes({"evidence": ev}))


# ------------------------------------------------------------------------------------------------------- spot checks
def _salt(conn: sqlite3.Connection | None, state: Any = None) -> str:
    s = _meta(conn, SALT_KEY, None) if conn is not None else None
    if isinstance(s, str) and s:
        return s
    if conn is not None and state is None:
        try:
            s = secrets.token_hex(8)
            _set_meta(conn, SALT_KEY, s)
            conn.commit()
            return s
        except sqlite3.Error:
            pass
    return "remitwatch-spot"


def spot_candidates(conn: sqlite3.Connection, day: str, recent_ids: set) -> dict[str, list[dict]]:
    """The items each stratum may pick from: open items in Work now, items Waiting, items Done (proved settled while
    still open), and items RemitWatch closed on a payment in the last 30 days. Never one checked in the last 90 days."""
    out: dict[str, list[dict]] = {k: [] for k, _n in SPOT_STRATA}
    if not _fx(conn) or "work_state" not in _cols(conn, "findings"):
        return out
    since = _add(day, -SPOT_RECENT_DAYS)
    scope = ",".join(f"'{c}'" for c in RETURN_CATEGORIES)
    conds = {"work_now": "f.work_state='work_now' AND f.status IN ('open','in_progress')",
             "waiting": "f.work_state='waiting'",
             "done": "f.work_state='done' AND f.status='open'",
             "closed_auto": "f.status='resolved' AND f.auto_note IS NOT NULL AND f.status_changed_at >= ?"}
    for k, cond in conds.items():
        params = [since] if k == "closed_auto" else []
        for fid, sig, grp, ws, cents, basis in conn.execute(
                f"""SELECT f.finding_id, f.signal, f.payer_group, f.work_state, f.shortfall_cents, f.state_basis FROM findings f
                    WHERE f.category IN ({scope}) AND COALESCE(f.stale,0)=0 AND {cond}""", params):
            if fid not in recent_ids:
                out[k].append({"finding_id": fid, "signal": sig, "payer_group": grp, "state": ws, "cents": int(cents or 0),
                               "basis": str(basis or "")[:300]})
    return out


def pick_spot_checks(conn: sqlite3.Connection, day: str, salt: str, recent_ids: set) -> list[dict]:
    """The day's picks, at random but the same for every instance on the same data: each candidate is ranked by a hash of
    the salt, the day and its finding id; each stratum takes its share and a stratum with too few gives its places to
    the next."""
    cands = spot_candidates(conn, day, recent_ids)

    def rank(fid: str) -> str:
        return hashlib.sha256(f"{salt}|{day}|{fid}".encode()).hexdigest()
    for k in cands:
        cands[k].sort(key=lambda c: rank(c["finding_id"]))
    picks, taken = [], set()
    short = 0
    for k, n in SPOT_STRATA:
        got = [c for c in cands[k] if c["finding_id"] not in taken][:n]
        short += n - len(got)
        for c in got:
            taken.add(c["finding_id"])
            picks.append(dict(c, stratum=k))
    for k, _n in SPOT_STRATA:
        if short <= 0:
            break
        more = [c for c in cands[k] if c["finding_id"] not in taken][:short]
        for c in more:
            taken.add(c["finding_id"])
            picks.append(dict(c, stratum=k))
        short -= len(more)
    at = _now()
    return [dict(p, picked_at=at) for p in picks[:SPOT_PER_DAY]]


def spot_day(conn: sqlite3.Connection, day: Any = None) -> list[dict]:
    """Server: the day's picks with their answers, picked and kept on the first ask of the day."""
    ensure_schema(conn)
    d = _today(day)
    rows = _spot_rows(conn, d)
    if rows:
        return rows
    recent = {r[0] for r in conn.execute("SELECT finding_id FROM spot_checks WHERE day >= ?", (_add(d, -SPOT_REPEAT_DAYS),))}
    picks = pick_spot_checks(conn, d, _salt(conn), recent)
    conn.execute("BEGIN IMMEDIATE")
    try:
        if not conn.execute("SELECT 1 FROM spot_checks WHERE day=? LIMIT 1", (d,)).fetchone():
            for p in picks:
                _upsert_spot(conn, d, p, None)
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    return _spot_rows(conn, d)


def _spot_rows(conn: sqlite3.Connection, day: str) -> list[dict]:
    cols = ["day", "finding_id", "stratum", "picked_at", "state", "signal", "payer_group", "cents", "basis", "answer", "reason", "note",
            "who", "answered_at"]
    return [dict(zip(cols, r)) for r in conn.execute(f"SELECT {', '.join(cols)} FROM spot_checks WHERE day=? ORDER BY rowid", (day,))]


def _check_answer(answer: Any, reason: Any, note: Any) -> tuple[str, str | None, str]:
    a = str(answer or "")
    if a not in SPOT_ANSWERS:
        raise ResultsError("Answer agree or disagree.")
    r = str(reason or "") or None
    if a == "disagree" and r not in SPOT_REASONS:
        raise ResultsError("Pick what is wrong: already worked, already paid, not paid, wrong amount, wrong deadline or other.")
    if a == "agree":
        r = None
    n = str(note or "").strip()[:500]
    if a == "disagree" and r == "other" and not n:
        raise ResultsError("Say in a few words what is wrong.")
    return a, r, n


def record_spot_check(conn: sqlite3.Connection, day: str, finding_id: str, answer: str, reason: str | None, note: str | None,
                      who: str) -> dict:
    """Server: a person's answer on one of the day's picks (agree, or disagree with the reason), with who and when. A
    newer answer replaces an older one."""
    a, r, n = _check_answer(answer, reason, note)
    ensure_schema(conn)
    conn.execute("BEGIN IMMEDIATE")
    try:
        row = conn.execute("SELECT 1 FROM spot_checks WHERE day=? AND finding_id=?", (day, finding_id)).fetchone()
        if not row:
            raise ResultsError("That item is not one of the spot checks of that day.", 404)
        at = _now()
        conn.execute("UPDATE spot_checks SET answer=?, reason=?, note=?, who=?, answered_at=? WHERE day=? AND finding_id=?",
                     (a, r, n or None, (who or "someone")[:80], at, day, finding_id))
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    return {"ok": True, "answered_at": at}


def _state_spot_name(day: str) -> str:
    return STATE_SPOT.format(year=day[:4])


_OLD_FILES: dict = {}           # (folder, name) -> (read at, data): a past year's spot-check file, which nothing writes any more
OLD_FILE_SECONDS = 600


class StateFiles:
    """One page load's reads of the state folder (on a serverless host each read is one Dropbox call, made while the
    person waits): every file read once, with a plain read (no separate look at its revision), and a past year's
    spot-check file, which no answer changes any more, kept by the instance for OLD_FILE_SECONDS."""

    def __init__(self, state: Any, today: Any = None):
        self.state = state
        self.year = _today(today)[:4]
        self.got: dict[str, dict] = {}

    def _folder(self) -> str:
        return str(getattr(self.state, "base", None) or getattr(self.state, "root", None) or id(self.state))

    def read(self, name: str) -> dict:
        if name in self.got:
            return self.got[name]
        m = re.fullmatch(r"results/spot_checks_(\d{4})\.json", name)
        past = bool(m) and m.group(1) < self.year
        key = (self._folder(), name)
        import time
        hit = _OLD_FILES.get(key) if past else None
        if hit and time.time() - hit[0] < OLD_FILE_SECONDS:
            data = json.loads(json.dumps(hit[1]))
        else:
            raw = self.state.get(name)
            data = _json(raw.decode() if isinstance(raw, bytes) else raw) if raw else {}
            if past:
                if len(_OLD_FILES) > 32:
                    _OLD_FILES.clear()
                _OLD_FILES[key] = (time.time(), json.loads(json.dumps(data)))
        self.got[name] = data
        return data

    def wrote(self, name: str, data: dict) -> None:
        self.got[name] = data


def _read_state_spot(state: Any, year_day: str) -> tuple[dict, dict | None]:
    """The year's file with its revision, for a write that must not overwrite another person's."""
    name = _state_spot_name(year_day)
    meta = state.meta(name)
    raw = state.get(name) if meta else None
    return (_json(raw.decode() if isinstance(raw, bytes) else raw) if raw else {}), meta


def _write_state_spot(state: Any, day: str, change: Callable[[dict], dict | None], tries: int = 6) -> dict:
    """Read the year's file, apply one change, write it only if nobody wrote in between (else read again and retry)."""
    from .state import Conflict
    name = _state_spot_name(day)
    for _i in range(tries):
        data, meta = _read_state_spot(state, day)
        data.setdefault("days", {})
        new = change(data)
        if new is None:
            return data
        blob = json.dumps(new, separators=(",", ":")).encode()
        try:
            if meta:
                state.put(name, blob, mode="update", rev=meta["rev"])
            else:
                state.put(name, blob, mode="add")
            return new
        except Conflict:
            continue
    raise ResultsError("Someone else saved at the same moment several times. Press the button again.", 409)


def _files(state: Any, files: StateFiles | None, today: Any = None) -> StateFiles:
    return files if files is not None else StateFiles(state, today)


def spot_day_state(conn: sqlite3.Connection, state: Any, day: Any = None, files: StateFiles | None = None) -> list[dict]:
    """Serverless: the day's picks with their answers, kept in the state folder; picked from the dashboard copy on the
    first ask of the day (every instance picks the same items from the same copy; the first one written wins)."""
    d = _today(day)
    fl = _files(state, files, d)
    name = _state_spot_name(d)
    rec = (fl.read(name).get("days") or {}).get(d)
    if not rec:
        recent = set()
        since = _add(d, -SPOT_REPEAT_DAYS)
        for y in sorted({d[:4], since[:4]}):
            for od, orec in (fl.read(_state_spot_name(y)).get("days") or {}).items():
                if od >= since:
                    recent.update(p.get("finding_id") for p in orec.get("picks") or [])
        picks = pick_spot_checks(conn, d, _salt(conn, state), recent)

        def add(data: dict) -> dict | None:
            if d in data["days"]:
                return None
            data["days"][d] = {"picks": picks, "answers": {}}
            return data
        data = _write_state_spot(state, d, add)
        fl.wrote(name, data)
        rec = data["days"][d]
    answers = rec.get("answers") or {}
    return [dict(p, day=d, **{k: (answers.get(p["finding_id"]) or {}).get(k) for k in ("answer", "reason", "note", "who", "answered_at")})
            for p in rec.get("picks") or []]


def record_spot_check_state(state: Any, day: str, finding_id: str, answer: str, reason: str | None, note: str | None, who: str) -> dict:
    """Serverless: a person's answer, written into the year's file in the state folder (two people at once: both kept,
    the newer answer for the same item wins)."""
    a, r, n = _check_answer(answer, reason, note)
    at = _now()

    def put(data: dict) -> dict | None:
        rec = data["days"].get(day)
        if not rec or finding_id not in {p.get("finding_id") for p in rec.get("picks") or []}:
            raise ResultsError("That item is not one of the spot checks of that day.", 404)
        rec.setdefault("answers", {})[finding_id] = {"answer": a, "reason": r, "note": n or None, "who": (who or "someone")[:80],
                                                     "answered_at": at}
        return data
    _write_state_spot(state, day, put)
    return {"ok": True, "answered_at": at}


def spot_rows_all(conn: sqlite3.Connection | None = None, state: Any = None, today: Any = None, years: int = 2,
                  files: StateFiles | None = None) -> list[dict]:
    """Every pick with its answer: the store's table (a server, and a serverless run after merge_state), or the state
    folder's files (a serverless page)."""
    rows: list[dict] = []
    if state is not None:
        fl = _files(state, files, today)
        y = int(_today(today)[:4])
        for yr in range(y - years + 1, y + 1):
            data = fl.read(_state_spot_name(f"{yr}-01-01"))
            for d, rec in sorted((data.get("days") or {}).items()):
                ans = rec.get("answers") or {}
                for p in rec.get("picks") or []:
                    rows.append(dict(p, day=d, **{k: (ans.get(p["finding_id"]) or {}).get(k)
                                                  for k in ("answer", "reason", "note", "who", "answered_at")}))
        return rows
    if conn is None or not _table(conn, "spot_checks"):
        return rows
    cols = ["day", "finding_id", "stratum", "state", "signal", "payer_group", "cents", "basis", "answer", "reason", "note", "who", "answered_at"]
    return [dict(zip(cols, r)) for r in conn.execute(f"SELECT {', '.join(cols)} FROM spot_checks ORDER BY day, rowid")]


def spot_summary(rows: list[dict]) -> dict:
    """The agreement rate overall, by stratum, by signal and week by week (answered picks only), and every disagreement."""
    answered = [r for r in rows if r.get("answer") in SPOT_ANSWERS]

    def rate(rs):
        n = len(rs)
        k = sum(1 for r in rs if r["answer"] == "agree")
        return {"n": n, "agree": k, "rate": _pct(k, n)}
    by = lambda key: [dict(key=k, **rate(v)) for k, v in sorted(_group(answered, key).items())]      # noqa: E731
    out = {"picked": len(rows), "answered": len(answered), **rate(answered),
           "by_stratum": [dict(r, label=STRATUM_LABELS.get(r["key"], r["key"])) for r in by(lambda r: r.get("stratum") or "")],
           "by_signal": by(lambda r: r.get("signal") or ""), "by_week": by(lambda r: week_of(r.get("day"))),
           "disagreements": [{"day": r.get("day"), "finding_id": r.get("finding_id"), "stratum": r.get("stratum"), "signal": r.get("signal"),
                              "payer_group": r.get("payer_group"), "reason": r.get("reason"), "reason_label": SPOT_REASONS.get(r.get("reason") or "", ""),
                              "note": r.get("note"), "who": r.get("who"), "answered_at": r.get("answered_at"), "basis": r.get("basis")}
                             for r in answered if r["answer"] == "disagree"][-200:]}
    return out


def _group(rows: list[dict], key: Callable) -> dict:
    out: dict = defaultdict(list)
    for r in rows:
        out[key(r)].append(r)
    return out


def spot_check_cases(conn: sqlite3.Connection, days: int = 90, today: Any = None) -> list[dict]:
    """The disagreements of the last `days` days for the diagnostic bundle (unit H): finding id, day, stratum, the state
    and rule RemitWatch held when it was picked, the reason given. The typed note is left out (it is free text a person
    wrote and may name a patient); only its length is given."""
    since = _add(_today(today), -days)
    out = []
    for r in spot_rows_all(conn):
        if r.get("answer") == "disagree" and (r.get("day") or "") >= (since or ""):
            out.append({"finding_id": r["finding_id"], "day": r["day"], "stratum": r.get("stratum"), "state": r.get("state"),
                        "signal": r.get("signal"), "payer_group": r.get("payer_group"), "reason": r.get("reason"),
                        "basis": r.get("basis"), "note_chars": len(r.get("note") or ""), "answered_at": r.get("answered_at")})
    return out


# ------------------------------------------------------------------------------------------------------------- email
def _items(n: Any) -> str:
    n = int(n or 0)
    return f"{n:,} item" if n == 1 else f"{n:,} items"


def recovered_lines(conn: sqlite3.Connection, today: Any = None) -> list[str]:
    """What RemitWatch recovered (money after work in it, bucket a) and, apart, what came back on flagged items with no work
    in it inside the payer's answer time: the weekly email's first lines, in the email both hosts send (report.year_section)
    and in email_lines. Empty before the first run that worked the figures out. The owner, 29 Nov 2026: "RemitWatch hasn't
    saved us any money because nothing has been worked on the platform yet". Figures worked out on an earlier day say that
    day, so an email never gives old figures as today's (review rv3-hosts-3)."""
    d = dashboard(conn)
    if not d:
        return []
    m = d["money"]
    made = _d(d.get("today"))
    when = f" (as worked out on {made:%b} {made.day}, {made.year})" if made and made.isoformat() < _today(today) else ""
    lines = [f"Recovered through work in RemitWatch: {usd(m.get('a_cents', 0))} on {_items(m.get('a_items', 0))}{when}."]
    other_c = int(m.get("b_cents", 0)) + int(m.get("c_cents", 0))
    if other_c:
        n = m.get("bc_items", int(m.get("b_items", 0)) + int(m.get("c_items", 0)))      # each item once (figures before rv2)
        lines.append(f"Came back on flagged items with no work in RemitWatch inside the payer's answer time: {usd(other_c)} on "
                     f"{_items(n)} (not counted as RemitWatch's).")
    return lines


def email_lines(conn: sqlite3.Connection, today: Any = None) -> list[str]:
    """A few plain lines for the weekly email: what RemitWatch recovered and, apart, what came back with no work in it
    (recovered_lines), at risk, how the spot checks agree, and the scoreboard's totals since Jan 1, 2026 (year_lines: items
    worked, money back, lost to deadlines, given up without a decision), then the owner's open questions once
    (owner_line), in none of the billers' figures."""
    lines = recovered_lines(conn, today)
    if not lines:
        return []
    live = live_figures(conn, today)
    # lost to deadlines and given up are the scoreboard's own (year_lines, below): one definition of each in the email too
    lines.append(f"At risk in the next {AT_RISK_DAYS} days: {usd(live['at_risk']['cents'])} on {_items(live['at_risk']['n'])}.")
    sk = skin_policy_figure(conn, today)
    if sk["n"]:
        lines.append(f"Skin substitutes, not pursued (the owner's decision of Nov 28, 2026): {usd(sk['cents'])} on {sk['n']} items, "
                     f"{usd(sk['recoverable_cents'])} of it still inside a window; let go by the owner's policy, never counted as given up.")
    if sk["other_written_off_cents"]:
        n = sk["other_written_off_n"]
        lines.append(f"Skin substitutes written off in EMA while the owner's policy was in force, on {n} item{'' if n == 1 else 's'} it "
                     f"does not hold: {usd(sk['other_written_off_cents'])}; let go by the owner's policy, never counted as given up.")
    ow = owner_rule_figure(conn, today)
    if ow["n"] or ow["parts_n"]:
        lines.append(ow["words"][:-1] + "; let go by the owner's rule, never counted as given up or lost.")
    s = spot_summary(spot_rows_all(conn))
    if s["answered"]:
        lines.append(f"Spot checks: people agreed with RemitWatch on {s['agree']} of {s['answered']} items checked.")
    try:
        yr = year_figures(conn, _today(today))
    except sqlite3.Error as exc:
        from . import runlog
        runlog.caught(exc, "results.email_lines")
        return lines
    own = owner_line(owner_work_figure(conn, today, yr=yr, live=live))
    return lines + year_lines(conn, today, yr=yr) + ([own] if own else [])


def owner_work_figure(conn: sqlite3.Connection, today: Any = None, *, yr: dict | None = None, live: dict | None = None) -> dict:
    """The owner's open questions (live: a contract question or a payment vendor's fees, detect.OWNER_WORK_SIGNALS, in
    Work now or Waiting) and what their windows took since Jan 1, 2026 (year_figures' owner_lost): the one line the
    scoreboard and the weekly email give them, in none of the billers' figures. Each figure opens its own list ('key',
    'lost_key'). yr and live: what the caller already read."""
    from .detect import OWNER_WORK_WORDS
    t = _today(today)
    live = live if live is not None else live_figures(conn, t)
    yr = yr if yr is not None else year_figures(conn, t)
    s = year_summary(year_since(yr))
    ow = live.get("owner_work") or {"n": 0, "cents": 0}
    return {"n": ow["n"], "cents": ow["cents"], "lost_cents": s["owner_lost_cents"], "lost_n": s["owner_lost_n"], "label": OWNER_WORK_WORDS,
            "key": "owner_work", "lost_key": "owner_lost:since",
            "basis": ("A contract question (a rate below Medicare or below the payer's usual rate on many claims, a fee schedule "
                      "loaded late, a charge below what the payer allows, denials EMA posts as contractual) or a payment vendor's "
                      "fees, in Work now or Waiting: the owner settles each once with the payer or the vendor, so no biller's "
                      "figure counts it. A drug billed at a token charge counts at what its claims would bring if the practice "
                      f"bought it. {SINCE_LABEL}, what their windows took is said here and never in Lost to deadlines.")}


def owner_line(fig: dict, money: Callable[[Any], str] = usd) -> str | None:
    """The owner's line in words ("Contract questions for the owner: N, $X"), for the weekly email and its report; None when
    there is nothing to say. `money`: how the page or the email writes dollars."""
    if not fig.get("n") and not fig.get("lost_cents"):
        return None
    line = (f"{fig['label']}: {int(fig.get('n') or 0):,}, {money(fig.get('cents') or 0)}. Not in the money above: no biller can appeal "
            "them; the owner settles each once with the payer or the vendor.")
    if fig.get("lost_cents"):
        line += f" {SINCE_LABEL}, {money(fig['lost_cents'])} of their money passed its filing windows."
    return line


def year_lines(conn: sqlite3.Connection, today: Any = None, *, yr: dict | None = None) -> list[str]:
    """The scoreboard's totals from Jan 1, 2026 (the Since line, as read today), one line each, for the weekly email and
    report: items worked, money back with its part after RemitWatch flagged it, lost to deadlines, given up without a
    decision. Empty when they cannot be read (the rest of the email stands; the error is logged). yr: year_figures as the
    caller already read them."""
    if yr is None:
        try:
            yr = year_figures(conn, _today(today))
        except sqlite3.Error as exc:
            from . import runlog
            runlog.caught(exc, "results.year_lines")
            return []
    s = year_summary(year_since(yr))
    part = f", of it {usd(s['returned_cents'])} after RemitWatch flagged it" if yr["flag_known"] else ""
    n = lambda k, one="item": f"{s[k]:,} {one if s[k] == 1 else one + 's'}"      # noqa: E731
    return [f"{SINCE_LABEL}, items worked: {n('worked_n')} (EMA's A/R keeps only the newest note of a line: the least that was done).",
            f"{SINCE_LABEL}, money back: {usd(s['back_cents'])} on {n('back_n')}{part}.",
            f"{SINCE_LABEL}, lost to deadlines: {usd(s['lost_cents'])} on {n('lost_n')}.",
            f"{SINCE_LABEL}, given up without a decision: {usd(s['given_up_cents'])} on {n('given_up_n')}."]
