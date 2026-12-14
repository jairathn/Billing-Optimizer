"""
RemitWatch runs itself (unit G): self-regulation of memory and time, the self-check of every run with safe mode, the weekly
self-audit, its own track record, the pattern watch, housekeeping, and the money checks the owner made non-negotiable
(every dollar accounted for, money given up without a decision, blindness in dollars), with the recovery rates the
worklist ranks by. Plain rules and arithmetic only: no AI anywhere in this module.

Every function a run calls takes the run's context explicitly (the connection, the run id, the host mode, today) and
returns what it did. The clock is read only through today_of() and now_of(), and the environment only through setting(),
so a test (or the fourteen simulated days of the verification) can drive it day by day.

1. Self-regulation (plan_next, mark, budgets). Each run ends with its peak memory, wall time and /tmp use per step in its
   status (cloud.py already keeps memory per step; mark() adds /tmp and seconds beside it). The next run reads that status:
   past 80% of a budget (serverless: a 2,188 MB memory budget, whose 80% mark is release gate 3's 1.75 GB of the 2,278 MB
   function, so Vercel's normal runs of 1.3-1.5 GB are calm; its time budget; 512 MB of /tmp; server: the configured
   budgets), or killed by the platform before it wrote any status (runlog's open marker, found when the next run's log
   starts), it steps up one level, in this order, each step logged: 1 spread the work across runs (one report file per
   run, detection in a fresh invocation), 2 run the archive at the tighter end of its allowed horizon (unit E's bounds),
   3 leave the optional steps (provider tables, report email, export-time backfill, the weekly audit) for a calm run, but
   never one of them for more than MAX_DEFER_DAYS (then it runs, in a run that does no detection, before it may be left
   again), and 4, when nothing more can be shed, one alert ("near its memory limit ... nothing was lost ... this is what
   it did"). Three calm runs in a row step it down again.

2. The self-check (begin_detection, after_detection, check_ledger, check_serving; CHECKS). A battery of rule-based
   invariants over the run's output, each with a name, a plain sentence, the count of offending items, their dollars and
   up to 20 example finding ids. Results are kept per run (meta selfcheck:history), so a check that starts failing shows
   as a change. A critical check (money or state) that finds offenders the last good run did not have, beyond its small
   tolerance, puts the run in SAFE MODE: the store keeps everything the run read and worked out (the run's own items are
   kept, compressed, in selfcheck_held for diagnosis), but the worklist people see goes back to the items as they were
   before the run (the last good run's), with every status and note a person saved while the run ran put back on top,
   and with the new items to work the run found that no failing check names (a hold never hides new work); the run's
   automatic closures are held, and an alert says why and what to check. The next good run releases it. Offenders the
   last good run already had keep the check red and its alert on without freezing the worklist again (holding would not
   remove them, and would stop new work from showing); a person can accept a change on the Data tab (accept_findings: a
   business decision, recorded with who and when, for exactly the offenders of the run the person looked at). The first
   run of the self-check sets the baseline and holds nothing. An open item people were shown that disappears, or that
   detection keeps only as a stale row (an item a person worked that no rule produces any more), with no reason (no
   closure, no item this run made for its line, not folded, not superseded, nothing new on its claim since the run
   before) is KEPT on the worklist with a note on every run, the first included, until a person accepts the change.

3. The weekly self-audit (self_audit). Independent of the detection code: a separate, simpler rule set over the raw
   tables (the 835 archive and the store's EMA lines, checks and A/R, which keep every line its rules look at), on the
   rules of the frozen answer keys (gate 1: coverage of every 2025+ line with recoverable dollars inside a window; gate 2:
   precision of the WORK NOW list). A line counts as covered only when it is listed or a person (or the owner's policy)
   decided it; one RemitWatch closed, expired or set aside by itself is a gap the audit names with its item. It lists
   coverage gaps (with dollars) and possible wasted work (with the reason), keeps the confusion matrix week by week, and
   raises an alert when any new gap appears (no dollar floor: the owner's decision 9) or more than 10 new wasted items.

4. The track record (updated by after_detection from what changed; track_record). Automatic closures later reopened (a
   payment taken back) as an error rate by rule; waiting items the payer then paid or denied, and how long it took (each
   payer group's answer time measured from RemitWatch's own waits); items a person let go that were later paid; deadlines
   missed (an item that expired while WORK NOW).

5. The pattern watch (pattern_watch): the last 30 days against the 90 before them: a new or rising denial at payer group x
   code x modifier x reason grain (only where the existing RAMP, RISING, NEW_BEHAVIOR, RESUMED and NEW_REASON_CODE alerts do
   not already cover the payer: they are extended with pattern_breakdown, not duplicated); a new clinician a payer denies
   for credentialing or enrollment; a clinician paid below the practice's own rate for the same code and payer; a payer
   that reprocessed and paid a batch of identical denials while others of the batch are still open. REMITS_MISSING (a
   payer's remittances missing while EMA posts its checks) stays ema_checks' alert.

6. Housekeeping (housekeeping): the clean-ups of units A1, A2 and E called from the cycle with their results recorded.

8-12. Money (check_ledger, check_posted, given_up, blindness, scoreboard, recovery_rates, expected_value): money
   conservation per service month and payer group from the posting ledger (every posting's money lands in exactly one
   piece); money posted in a closed month never disappears (a newer export of a box that lost a posting is a critical gap,
   from the high-water mark of every earlier check); EMA's A/R against the postings both ways, including lines that left
   the A/R while their postings leave money open; every unattributed dollar counted in a gap total with its amount; the
   dollars given up without a decision; what the app cannot see and what that is worth; G's figures for the Results tab;
   and each item's dollars x the recovery rate of its pattern from the 835 archive (payer group x code x reason, then the
   fallbacks, always named in the basis).

Everything a page shows is kept in meta selfcheck:* keys, so the dashboard's copy (which carries meta) shows the same
panel as the store (panel, data_health). Nothing here deletes source data or hides an item.
"""
from __future__ import annotations

import gc
import hashlib
import json
import math
import os
import re
import sqlite3
import time
import zlib
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Iterable, Sequence

VERSION = "1"                       # this rule set's version (the history and the decision log name it)

# ------------------------------------------------------------------------------------------------------------ words
MONEY = ("denial", "bundling", "downcoding", "underpayment")
OPEN_STATUSES = ("open", "in_progress", "appealed")
CLOSED_STATUSES = ("resolved", "lost", "dismissed")
STATES = ("work_now", "waiting", "done", "accepted", "expired", "cant_check")
LISTED = ("work_now", "waiting")
CLAIM_SIGNALS = ("NO_ANSWER", "REJECTED_PRE_PAYER", "NOT_SENT")
EMA_ONLY = ("EMA_DENIED", "NO_ANSWER", "REJECTED_PRE_PAYER", "NOT_SENT", "REMIT_NOT_POSTED")
NOT_A_DENIAL = ("CREDIT_BALANCE", "REMIT_NOT_POSTED", "EMA_DENIAL_AS_CONTRACTUAL", "SECONDARY_NOT_BILLED", "FORWARDED_TO_CARRIER")
# the "nobody has worked it" openings of states.py's automatic work-now basis (states._open_basis), used where the store
# keeps no state_rule column yet
OPEN_BASIS = ("Not paid and nobody has worked it", "No answer from the payer on file", "Never reached the payer",
              "Never left EMA", "Denied in EMA, no remittance on file", "Nothing from ")
# CARCs a payer uses for its routine reductions and the patient's share: never a denial
ROUTINE_CARCS = frozenset({"45", "253", "144", "23", "94", "187", "59", "131", "237", "A2", "P1", "W1", "3", "2", "1", "42", "B6"})
# of those, the two that cut a price only beside what the payer allowed (paid, or put on the patient or a next payer): alone on
# a line that brought nothing and put nothing there, they refused the whole line, and detection lists it (EMA_DENIED,
# DENIED_OTHER: detect.IGNORE_CARCS has neither; the review's denials_writeoffs-2)
PRICE_CUT_CARCS = frozenset({"42", "B6"})
PATIENT_SHARE = frozenset({"1", "2", "3"})
# enrollment and credentialing denials (detect.PROVIDER_CARCS, and the remark codes that name the rendering provider)
PROVIDER_CARCS = frozenset({"B7", "170", "171", "185", "208", "242", "54", "147"})
PROVIDER_RARCS = frozenset({"N290", "N95", "N55", "M16"})
SERVICE_FROM = "2025-01-01"         # the population the owner's gates measure

# ------------------------------------------------------------------------------------------------------------ settings
GATE_MEMORY_MB = 1750               # release gate 3: a serverless run peaks under 1.75 GB (Vercel's function has 2,278 MB)
SERVERLESS_MEMORY_BUDGET_MB = 2188  # the budget whose 80% mark is that gate: Vercel's normal 1.3-1.5 GB runs are calm
TMP_BUDGET_MB = 512                 # Vercel's /tmp
PRESSURE_SHARE = 0.80               # a run past this share of a budget makes the next one act
CALM_RUNS_TO_STEP_DOWN = 3
LEVELS = ("calm", "spread", "archive", "shed", "alert")
OPTIONAL_STEPS = ("activity", "report", "backfill", "audit")
MAX_DEFER_DAYS = 7                  # an optional step is never left for a calm run longer than this
HISTORY_RUNS = 30                   # invariant results kept in meta for the panel (all runs in selfcheck_runs, up to 400)
EXAMPLES = 20
# the weekly self-audit runs once per ISO week (audit_due), the week every page and the email read (money_table)
AUDIT_WASTED_ALERT = 10             # more than 10 new possibly wasted items raise the audit's alert (a count, not money)
# The owner's decision 9 ("no dollar amount is too small"): ANY new coverage gap raises the audit alert, and ANY rise in
# the week's money given up without a decision raises GIVEN_UP_RISING. There is no dollar floor to set.
TRACK_ALERT_SHARE = 0.05            # a closure rule whose reopen rate passes 5% (with 20 closures at least)
RATE_MIN_CASES = 10                 # a recovery-rate pattern needs this many cases, else the next level is used
# the item states whose only work is a posting in EMA (states.py: a takeback EMA never posted, nothing owed back): worth 0
# to recover, whatever the denial's dollars
POSTING_ONLY_RULES = frozenset({"credit_unposted_takeback", "credit_posting_gap"})   # (remitwatch.once C03)
# the item states whose work is money paid too much (states.overpaid_state, C04): a refund to decide, worth 0 to recover
OWED_BACK_RULES = frozenset({"overpaid_wait", "overpaid_refund"})
# the item states that are a check a person makes first, sized at $0 on purpose while the payer's rate stays the item's
# expected amount (states.PREOP_RULE, states.PATIENT_SIDE_CREDIT_RULE: their sizes are in states.RATE_KEPT_SIZES): worth 0
# to recover until a person decides them, never the rate they keep (the release review's critic-1)
ZERO_CHECK_RULES = frozenset({"preop_visit", "patient_side_credit"})
RATE_MATURE_DAYS = 90               # a denial younger than this (from the newest answer its source shows) has not had time to be paid
RATE_BASIS_CHARS = 300              # the basis words kept on an item: a long payer name and a fallback still fit
LATER_PAID_SHARE = 0.95             # a later payment of at least this share of the shortfall covers it (precision guard)
# a payer's provider-level adjustments that take money back from a claim they name (an overpayment recovered, a balance
# carried forward and recovered, Medicare's withholding, interest given back): later_payments nets them, as detection's
# ledger and states.py read them
TAKEBACK_PLB = ("WO", "FB", "J1", "L6")
# of them, those detection's ledger nets per claim and payer (detect._build_ledger; states.TAKEBACK_REASONS), with an
# adjustment (CS) or an authorized return (72) naming the claim, which never starts a takeback alone: a recoupment its own
# adjustment cancels, or a balance carried forward and recovered later, takes nothing (fx-ledger-r2-1, review B-7)
LEDGER_TAKEBACK_PLB = ("WO", "FB", "J1")
LEDGER_NET_PLB = ("WO", "FB", "J1", "CS", "72")
# items about a payer's own rate or level (a downcode, an underpayment): only that payer's later money pays them; another
# payer's payment after them is its share of what the first left (a second payer's copay), never the first payer's money
OWN_PAYER_CATEGORIES = ("downcoding", "underpayment")
SETTLED_SHARE = 0.50                # the self-audit's "paid" test (half the target, as the answer keys have it)
STALE_835_DAYS = 10                 # alerts.STALE_DAYS
STALE_PRODUCTION_DAYS = 14          # ema_checks.PRODUCTION_FRESH_DAYS
STALE_AR_DAYS = 8                   # ema_checks.AR_FRESH_DAYS


def setting(name: str, default: Any = None) -> Any:
    """The one place this module reads the environment."""
    v = os.environ.get(name)
    return default if v in (None, "") else v


def _int_setting(name: str, default: int) -> int:
    try:
        return int(setting(name, default))
    except (TypeError, ValueError):
        return default


def today_of(today: Any = None) -> str:
    """Today as YYYY-MM-DD: the run's own day when it passes one, else REMITWATCH_TODAY (simulated days), else the
    practice's day by the clock (runtime.practice_today), the day every list counts from; never UTC's, a day ahead of a
    US practice each evening."""
    if today:
        return str(today)[:10]
    v = setting("REMITWATCH_TODAY")
    if v and re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(v)[:10]):
        return str(v)[:10]
    from .runtime import practice_today
    return practice_today()


def now_of(now: Any = None) -> str:
    """Now as an ISO time (UTC, seconds): the run's own time when it passes one, else the clock."""
    if now:
        return str(now)
    v = setting("REMITWATCH_TODAY")
    if v and re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(v)[:10]):
        return str(v)[:10] + "T12:00:00+00:00"
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ------------------------------------------------------------------------------------------------------------ helpers
def _d(iso: Any) -> date | None:
    try:
        return date.fromisoformat(str(iso)[:10])
    except (TypeError, ValueError):
        return None


def _add(iso: Any, days: int) -> str | None:
    x = _d(iso)
    return (x + timedelta(days=days)).isoformat() if x else None


def _days(a: Any, b: Any) -> int | None:
    x, y = _d(a), _d(b)
    return (y - x).days if x and y else None


def usd(cents: Any) -> str:
    c = int(cents or 0)
    return f"-${abs(c) / 100:,.2f}" if c < 0 else f"${c / 100:,.2f}"


def usd0(cents: Any) -> str:
    c = int(cents or 0)
    return f"-${abs(c) / 100:,.0f}" if c < 0 else f"${c / 100:,.0f}"


def _n(k: int, word: str, plural: str | None = None) -> str:
    return f"{k:,} {word if k == 1 else (plural or word + 's')}"


def _has_table(conn: sqlite3.Connection, name: str, schema: str = "main") -> bool:
    master = "sqlite_temp_master" if schema == "temp" else f"{schema}.sqlite_master"
    try:
        return conn.execute(f"SELECT 1 FROM {master} WHERE type='table' AND name=?", (name,)).fetchone() is not None
    except sqlite3.Error:
        return False


def _cols(conn: sqlite3.Connection, table: str, schema: str = "main") -> list[str]:
    try:
        return [r[1] for r in conn.execute(f"PRAGMA {schema}.table_info({table})")]
    except sqlite3.Error:
        return []


def meta_get(conn: sqlite3.Connection, key: str, default: Any = None) -> Any:
    try:
        r = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    except sqlite3.Error:
        return default
    if not r or r[0] is None:
        return default
    try:
        return json.loads(r[0])
    except (TypeError, ValueError):
        return r[0]


def meta_set(conn: sqlite3.Connection, key: str, value: Any) -> None:
    conn.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")
    conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (key, json.dumps(value, default=str, sort_keys=True)))


def _ev(raw: Any) -> dict:
    if isinstance(raw, dict):
        return raw
    try:
        v = json.loads(raw) if raw else {}
    except (TypeError, ValueError):
        return {}
    return v if isinstance(v, dict) else {}


_BILL = re.compile(r"^(F?[A-Z]{2}\d{2}[A-Z0-9]{5,6})C\d{0,3}$")
_FACILITY = re.compile(r"^F[A-Z]{2}\d{2}[A-Z0-9]{5,6}C\d{0,3}$")


def bill_of(pcn: Any) -> str | None:
    """An EMA claim id's bill (the id less its submission suffix; the surgery center's F kept). Any other id is its own bill."""
    if not pcn:
        return None
    s = str(pcn).strip()
    m = _BILL.match(s)
    return m.group(1) if m else s


def is_facility(pcn: Any) -> bool:
    return bool(pcn) and bool(_FACILITY.match(str(pcn).strip()))


# _BILL's shape in GLOB patterns (SQLite has no regular expressions): the bill of an EMA claim id, the surgery center's F kept
_BILL_GLOBS = tuple(f + "[A-Z][A-Z][0-9][0-9]" + "[A-Z0-9]" * n for f in ("", "F") for n in (5, 6))


def _bill_sql(col: str) -> str:
    """SQL for the bill of a claim id column, as bill_of gives it: an EMA claim id less its C and up to three digits; any
    other id is its own bill (an id such as a date and a sequence number ending in C and digits is never cut, so two
    claims never share a bill by it, and the bill is the one the items are indexed by). Plain SQL only."""
    parts = []
    for d in (3, 2, 1, 0):
        test = " OR ".join(f"{col} GLOB '{g}C{'[0-9]' * d}'" for g in _BILL_GLOBS)
        parts.append(f"WHEN {test} THEN substr({col}, 1, length({col}) - {d + 1})")
    return f"CASE {' '.join(parts)} ELSE {col} END"


def _codes_of(item: dict) -> list[str]:
    out = []
    for k in ("procedure_code", "original_procedure_code", "billed_code"):
        v = item.get(k)
        if v and v not in out:
            out.append(str(v))
    return out


def _digits(s: Any) -> str:
    return re.sub(r"\D", "", str(s or "")).lstrip("0")


_GROUPS: dict[tuple, tuple[str, str]] = {}


def _group_kind(name: Any, cfi: Any = None) -> tuple[str, str]:
    """codes.payer_group_kind, remembered per (name, filing indicator): the archive has a few hundred of them."""
    k = (name, cfi)
    got = _GROUPS.get(k)
    if got is None:
        try:
            from .codes import payer_group_kind
            got = payer_group_kind(name, cfi)
        except Exception as exc:          # noqa: BLE001  (a payer name the rules cannot read stays its own group)
            _caught(exc, "payer_group")
            got = (str(name or "Unknown"), "other")
        if len(_GROUPS) > 50_000:
            _GROUPS.clear()
        _GROUPS[k] = got
    return got


def _log(name: str, **fields: Any) -> None:
    """An event in the run's log (remitwatch.runlog: this module keeps no logger of its own)."""
    try:
        from . import runlog
        runlog.event("selfcheck", name, **fields)
    except Exception:          # noqa: BLE001  (no run log in progress, or none installed: nothing to write to)
        return


def _caught(exc: BaseException, step: str, inputs: Any = None) -> None:
    """An exception this module contains, with its stack, in the run's log."""
    try:
        from . import runlog
        runlog.caught(exc, "selfcheck:" + step, inputs=inputs, level="warning")
    except Exception:          # noqa: BLE001  (no run log in progress, or none installed)
        return


def _pct(values: list, p: int) -> Any:
    if not values:
        return None
    v = sorted(values)
    return v[min(len(v) - 1, max(0, (len(v) * p + 99) // 100 - 1))]


def peak_mb() -> int | None:
    """The most memory this run has held so far, in MB (remitwatch.runtime.peak_mb: a run sets the high-water mark back
    when it starts, so on a warm serverless instance an earlier invocation's peak is not taken as this run's)."""
    try:
        from .runtime import peak_mb as run_peak
        return run_peak()
    except Exception as exc:          # noqa: BLE001  (no measure on this platform: the run records none)
        _caught(exc, "peak_mb")
        return None


def tmp_used_mb(folder: str | None = None, limit: int = 20000) -> int | None:
    """What the temporary folder holds now, in MB: the files under it (at most `limit` entries looked at) and the files
    this process holds open there that are no longer listed (SQLite unlinks its temporary files as it opens them, so a
    sort or a temporary table spilled to /tmp is on no directory listing yet takes the same space)."""
    import tempfile
    root = folder or tempfile.gettempdir()
    total, seen = 0, 0
    try:
        for dirpath, _dirs, files in os.walk(root):
            for f in files:
                seen += 1
                if seen > limit:
                    return (total + _open_unlinked_bytes(root)) >> 20
                try:
                    total += os.lstat(os.path.join(dirpath, f)).st_size
                except OSError:
                    pass
    except OSError:
        return None
    return (total + _open_unlinked_bytes(root)) >> 20


def _open_unlinked_bytes(root: str) -> int:
    """Bytes in files this process holds open under `root` that were deleted from it (Linux: /proc/self/fd), each counted
    once; 0 where the platform has no /proc."""
    try:
        base = os.path.realpath(root).rstrip(os.sep) + os.sep
        fds = os.listdir("/proc/self/fd")
    except OSError:
        return 0
    total, seen = 0, set()
    for fd in fds:
        try:
            target = os.readlink(f"/proc/self/fd/{fd}")
        except OSError:
            continue
        if not target.endswith(" (deleted)") or not target.startswith(base):
            continue                           # a listed file is counted by the walk
        try:
            st = os.fstat(int(fd))
        except (OSError, ValueError):
            continue
        if (st.st_dev, st.st_ino) in seen:
            continue
        seen.add((st.st_dev, st.st_ino))
        total += st.st_size
    return total


# ------------------------------------------------------------------------------------------------------------ schema
DDL = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS selfcheck_runs (run_id TEXT PRIMARY KEY, at TEXT, today TEXT, mode TEXT, held INTEGER DEFAULT 0,
    first INTEGER DEFAULT 0, failing INTEGER, critical INTEGER, checks TEXT, summary TEXT);
CREATE TABLE IF NOT EXISTS selfcheck_baseline (check_id TEXT NOT NULL, key TEXT NOT NULL, cents INTEGER, since TEXT,
    accepted_by TEXT, PRIMARY KEY (check_id, key)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS selfcheck_held (run_id TEXT NOT NULL, kind TEXT NOT NULL, part INTEGER NOT NULL, data BLOB,
    PRIMARY KEY (run_id, kind, part)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS selfcheck_cycles (started TEXT PRIMARY KEY, finished TEXT, mode TEXT, seconds REAL, budget_s REAL,
    peak_mb INTEGER, budget_mb INTEGER, limit_mb INTEGER, tmp_mb INTEGER, tmp_budget_mb INTEGER, pressure TEXT, level INTEGER,
    plan TEXT, error TEXT, steps TEXT);
CREATE TABLE IF NOT EXISTS selfcheck_audits (audit_id TEXT PRIMARY KEY, at TEXT, today TEXT, why TEXT, summary TEXT);
CREATE TABLE IF NOT EXISTS selfcheck_audit_items (audit_id TEXT NOT NULL, list TEXT NOT NULL, key TEXT NOT NULL, finding_id TEXT,
    category TEXT, reason TEXT, payer_group TEXT, service_month TEXT, cents INTEGER, deadline TEXT, new INTEGER,
    sized INTEGER DEFAULT 1, charge_cents INTEGER, PRIMARY KEY (audit_id, list, key)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS selfcheck_track (finding_id TEXT NOT NULL, kind TEXT NOT NULL, started TEXT NOT NULL, ended TEXT,
    outcome TEXT, days INTEGER, payer_group TEXT, rule TEXT, cents INTEGER, run_id TEXT,
    PRIMARY KEY (finding_id, kind, started)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS selfcheck_money (month TEXT NOT NULL, payer_group TEXT NOT NULL, measure TEXT NOT NULL, cents INTEGER,
    rows INTEGER, PRIMARY KEY (month, payer_group, measure)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS selfcheck_offenders (check_id TEXT NOT NULL, key TEXT NOT NULL, cents INTEGER, run_id TEXT,
    PRIMARY KEY (check_id, key)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS selfcheck_facts (finding_id TEXT PRIMARY KEY, fp TEXT) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS selfcheck_posted (svc_month TEXT NOT NULL, posted_month TEXT NOT NULL, payer_group TEXT NOT NULL,
    measure TEXT NOT NULL, high_cents INTEGER, last_cents INTEGER, at TEXT,
    PRIMARY KEY (svc_month, posted_month, payer_group, measure)) WITHOUT ROWID;
"""
TABLES = ("selfcheck_runs", "selfcheck_baseline", "selfcheck_held", "selfcheck_cycles", "selfcheck_audits",
          "selfcheck_audit_items", "selfcheck_track", "selfcheck_money", "selfcheck_offenders", "selfcheck_facts",
          "selfcheck_posted")
# the finding columns the worklist ranks by (written at detection save from recovery_rates and expected_value)
# and the past cases the rate rests on (expected_value_cases), which the default order weighs it by (remitwatch.flags)
VALUE_COLUMNS = {"expected_value_cents": "INTEGER", "recovery_rate": "REAL", "recovery_basis": "TEXT", "recovery_n": "INTEGER"}

K_LAST = "selfcheck:last"
K_HISTORY = "selfcheck:history"
K_SAFE = "selfcheck:safe_mode"
K_REGULATE = "selfcheck:regulate"
K_AUDIT = "selfcheck:audit"
K_TRACK = "selfcheck:track"
K_PATTERNS = "selfcheck:patterns"
K_MONEY = "selfcheck:money"
K_POSTED = "selfcheck:posted"
K_POSTED_GROUPS = "selfcheck:posted_groups"   # {EMA payer name: the payer group its posted-money marks were made with}
K_ACCEPTED = "selfcheck:acceptances"
K_GIVEN_UP = "selfcheck:given_up"
K_BLIND = "selfcheck:blind"
K_RATES = "selfcheck:rates"
K_HOUSE = "selfcheck:housekeeping"
K_ANSWER = "selfcheck:answer_days"
K_FACTS_VERSION = "selfcheck:facts_version"
K_FACTS_PAYMENT = "selfcheck:facts_payment_version"
K_FACTS_INPUT = "selfcheck:facts_input"
# the fingerprint's own version (_facts_of): a build that reads another part of every item's claim changes every
# fingerprint, so fingerprints another build stored are never compared (raise it whenever _facts_of reads anything else
# for every item)
FACTS_VERSION = "3"
# the version of the part only an item about an 835 payment itself has (a transaction and no line or claim:
# REMIT_NOT_POSTED, TAKEBACK): EMA's checks of that payment. Raised on its own, so a build that changes only that part
# leaves out only those items' stored fingerprints, and its first run still compares every other item's (byte for byte
# the same). 1: EMA's checks of the payment (2026-11-28)
FACTS_PAYMENT_VERSION = "1"
# ... and of the part only a routine-rate review or a repricing request has (_pattern_bills: the 835 answers on the bills of
# the claims it lists, in place of the feed as a whole). 1: the insurer map's check 4 (2026-12-08)
K_FACTS_PATTERN = "selfcheck:facts_pattern_version"
FACTS_PATTERN_VERSION = "1"


# columns added to a table of this module after its first release: ensure_tables adds them to a store made before them
NEWER_COLUMNS: dict[str, dict[str, str]] = {
    # the self-audit's lines its rule could not size (no usual payment on file: counted in the lines with their charge, never
    # in the dollars), and each line's charge or EMA's own amount, said beside its dollars (plan step 3c)
    "selfcheck_audit_items": {"sized": "INTEGER DEFAULT 1", "charge_cents": "INTEGER"},
}


def ensure_tables(conn: sqlite3.Connection) -> None:
    """Create this module's tables, and the columns added since on a store made before them. The dashboard's copy carries
    two of them (cloud.SERVING_TABLES): the lists behind a red check (selfcheck_offenders) and the weekly self-audit's lists
    (selfcheck_audit_items); everything else the pages show is in meta, which the copy carries too. selfcheck_audits stays
    in the store: on the copy the newest audit is meta's. A copy that cannot be written keeps its older columns: its readers
    take what it has (audit_lists)."""
    conn.executescript(DDL)
    for table, cols in NEWER_COLUMNS.items():
        have = set(_cols(conn, table))
        for col, typ in cols.items():
            if have and col not in have:
                try:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typ}")
                except sqlite3.OperationalError as exc:     # a copy opened to read only: its readers take its older columns
                    _caught(exc, "selfcheck.ensure_tables", {"table": table})
                    break


def ensure_value_columns(conn: sqlite3.Connection) -> list[str]:
    """Add the ranking columns to findings when a store does not have them yet (detect.EXTRA_FINDING_COLS adds them once
    wired). Returns the columns added."""
    have = set(_cols(conn, "findings"))
    added = []
    if not have:
        return added
    for col, decl in VALUE_COLUMNS.items():
        if col not in have:
            conn.execute(f"ALTER TABLE findings ADD COLUMN {col} {decl}")
            added.append(col)
    return added


# =====================================================================================================================
# 1. Self-regulation
# =====================================================================================================================
def budgets(mode: str, *, budget_s: Any = None) -> dict:
    """The budgets a run is measured against. Serverless: 2,188 MB (REMITWATCH_MEMORY_BUDGET_MB), so that its 80% mark is
    release gate 3's 1.75 GB: Vercel's normal runs (1.3-1.5 GB of the 2,278 MB function) are calm and a run past the gate
    makes the next one act; the run's time budget; 512 MB of /tmp. Server: the configured memory budget (none unless
    REMITWATCH_MEMORY_BUDGET_MB is set) and REMITWATCH_CYCLE_BUDGET_SECONDS (3600)."""
    serverless = mode == "serverless"
    mem = setting("REMITWATCH_MEMORY_BUDGET_MB")
    try:
        mem_mb = int(mem) if mem else (SERVERLESS_MEMORY_BUDGET_MB if serverless else None)
    except ValueError:
        mem_mb = SERVERLESS_MEMORY_BUDGET_MB if serverless else None
    try:
        secs = float(budget_s) if budget_s else float(setting("REMITWATCH_MAX_SECONDS", 240) if serverless
                                                      else setting("REMITWATCH_CYCLE_BUDGET_SECONDS", 3600))
    except (TypeError, ValueError):
        secs = 240.0 if serverless else 3600.0
    # serverless: the store image's save goes through one block SQLite caps at 1,024 MB (store.MEMDB_CEILING_MB); a bigger
    # image is saved with a third copy of the store, past what the function's memory holds
    from .store import MEMDB_CEILING_MB
    return {"memory_mb": mem_mb, "seconds": secs, "tmp_mb": TMP_BUDGET_MB if serverless else None, "share": PRESSURE_SHARE,
            "ceiling_mb": MEMDB_CEILING_MB if serverless else None}


def mark(out: dict, step: str, started: float | None = None, *, tmp: bool | None = None) -> dict:
    """Record a step's figures in a run's status, beside the memory per step cloud.py keeps: peak memory so far
    (out['memory_mb'][step]), /tmp in use (out['tmp_mb'][step], serverless by default) and the step's seconds
    (out['step_seconds'][step], when `started` is given). Returns the figures."""
    fig = {"mem": peak_mb()}
    out.setdefault("memory_mb", {})[step] = fig["mem"]
    if tmp if tmp is not None else (out.get("mode") == "serverless"):
        # RemitWatch's temporary folder (REMITWATCH_TMP, as runlog.tmp_usage reads it; on Vercel /tmp is the function's own)
        fig["tmp"] = tmp_used_mb(setting("REMITWATCH_TMP") or None)
        out.setdefault("tmp_mb", {})[step] = fig["tmp"]
    if started is not None:
        fig["seconds"] = round(time.time() - started, 1)
        out.setdefault("step_seconds", {})[step] = fig["seconds"]
    return fig


def pressure_of(status: dict | None, b: dict) -> dict:
    """How close a finished run came to each budget: {'memory', 'time', 'tmp' (shares), 'pressured', 'killed', 'worst',
    'text'}. A run that stopped with an error that names memory or time, or that never finished, counts as pressured."""
    st = status or {}
    mem = st.get("memory_mb") or {}
    vals = [v for v in mem.values() if isinstance(v, (int, float))] if isinstance(mem, dict) else []
    peak = mem.get("peak") if isinstance(mem, dict) and isinstance(mem.get("peak"), (int, float)) else (max(vals) if vals else None)
    tmpd = st.get("tmp_mb") or {}
    tvals = [v for v in tmpd.values() if isinstance(v, (int, float))] if isinstance(tmpd, dict) else []
    tmp = max(tvals) if tvals else None
    secs = st.get("seconds")
    if not isinstance(secs, (int, float)) and st.get("started") and st.get("finished"):
        try:                                    # the server's cycle summary has its start and end, not its seconds
            secs = (datetime.fromisoformat(str(st["finished"])) - datetime.fromisoformat(str(st["started"]))).total_seconds()
        except (TypeError, ValueError):
            secs = None
    budget_s = st.get("budget_seconds") or b.get("seconds")
    image = (st.get("store") or {}).get("image_mb") if isinstance(st.get("store"), dict) else None
    image = image if isinstance(image, (int, float)) and image > 0 else None
    share = {"memory": (peak / b["memory_mb"]) if peak and b.get("memory_mb") else None,
             "time": (float(secs) / float(budget_s)) if isinstance(secs, (int, float)) and budget_s else None,
             "tmp": (tmp / b["tmp_mb"]) if tmp is not None and b.get("tmp_mb") else None,
             "image": (image / b["ceiling_mb"]) if image and b.get("ceiling_mb") else None}
    err = str(st.get("error") or "")
    killed = bool(re.search(r"MemoryError|OutOfTime|out of time|Killed|Timeout|timed out", err, re.I)) or \
        (bool(st.get("started")) and not st.get("finished") and not st.get("skipped"))
    over = {k: v for k, v in share.items() if v is not None and v >= b.get("share", PRESSURE_SHARE)}
    worst = max(over, key=lambda k: over[k]) if over else None
    parts = []
    if peak and b.get("memory_mb"):
        parts.append(f"peak memory {peak:,} MB of a {b['memory_mb']:,} MB budget ({share['memory']:.0%})")
    if isinstance(secs, (int, float)) and budget_s:
        parts.append(f"{secs:,.0f} s of a {float(budget_s):,.0f} s budget ({share['time']:.0%})")
    if tmp is not None and b.get("tmp_mb"):
        parts.append(f"/tmp {tmp:,} MB of {b['tmp_mb']:,} MB ({share['tmp']:.0%})")
    if image and b.get("ceiling_mb"):
        parts.append(f"the store {image:,.0f} MB in memory, of the {b['ceiling_mb']:,} MB a run saves in one piece ({share['image']:.0%})")
    if killed:
        parts.append(err[:160] if err else "the run stopped before it finished")
    return {**{k: (round(v, 3) if v is not None else None) for k, v in share.items()}, "peak_mb": peak, "seconds": secs,
            "tmp_mb": tmp, "image_mb": image, "ceiling_mb": b.get("ceiling_mb"), "pressured": bool(over) or killed,
            "killed": killed, "worst": worst or ("killed" if killed else None), "text": "; ".join(parts)}


def plan_for(level: int, pressure: dict | None = None) -> dict:
    """What a run at this level does, with the plain sentences the panel and the log show."""
    level = max(0, min(level, len(LEVELS) - 1))
    actions = []
    if level >= 1:
        actions.append("Spread the work across runs: one report file per run, and detection in a fresh run of its own.")
    if level >= 2:
        actions.append("Ran the archive at the tighter end of its allowed horizon (never below the windows open items need).")
    if level >= 3:
        actions.append("Left the optional steps for a calm run: the provider tables, the report email, the export-time "
                       f"backfill and the weekly self-audit (never one of them for more than {MAX_DEFER_DAYS} days).")
    if level >= 4:
        actions.append("Nothing more can be shed: an alert asks a person to look.")
    return {"level": level, "name": LEVELS[level], "spread": level >= 1, "archive_tight": level >= 2,
            "skip": list(OPTIONAL_STEPS) if level >= 3 else [], "overdue": [], "alert": level >= 4, "actions": actions,
            "pressure": pressure or {}}


def _killed_runs(killed: Any) -> list[dict]:
    """The runs the platform stopped before they wrote any status: the given list (or one dict), else what the run log in
    progress found when it started (remitwatch.runlog.start_run records each open marker of a run that is gone)."""
    if killed is None:
        try:
            from . import runlog
            rl = runlog.current()
            killed = ((getattr(rl, "manifest", None) or {}).get("sections") or {}).get("killed_runs") if rl is not None else None
        except Exception as exc:       # noqa: BLE001  (no run log: nothing known to be killed)
            _caught(exc, "killed_runs")
            killed = None
    if isinstance(killed, dict):
        killed = [killed]
    return [k for k in (killed or []) if isinstance(k, dict)]


def plan_next(conn: sqlite3.Connection, prev: dict | None, *, mode: str, budget_s: Any = None, now: Any = None,
              killed: Any = None) -> dict:
    """At the start of a run: read the previous run's status (cloud: status.json; server: meta pipeline:last) and the runs
    the platform killed since (`killed`, else the run log in progress: their open markers), record their figures
    (selfcheck_cycles), step the regulation level up (a run passed 80% of a budget, stopped before finishing, or was
    killed) or, after three calm runs, down, and return this run's plan ({'level', 'name', 'spread', 'archive_tight',
    'skip', 'overdue', 'alert', 'actions', 'pressure'}). A status or a killed run already counted changes nothing. An
    optional step left for a calm run for MAX_DEFER_DAYS is not left again until it has run (record_did's 'ran', and the
    self-audit's own record)."""
    ensure_tables(conn)
    reg = meta_get(conn, K_REGULATE, {}) or {}
    level = int(reg.get("level") or 0)
    calm = int(reg.get("calm") or 0)
    pressure = reg.get("last_pressure") or {}
    from .runtime import practice_date
    t = today_of(practice_date(str(now)) if now else None)        # the practice's date of the run's start, as record_did's

    def step(st: dict, b: dict) -> None:
        nonlocal level, calm, pressure
        was = pressure
        pressure = pressure_of(st, b)
        if pressure.get("image_mb") is None and isinstance(was, dict) and was.get("image_mb"):
            # a run that saved no store (one that stopped, an idle one) measured no image, but the image is as large as
            # the last save left it: its size is kept, so the ceiling's warning stays up until a save measures it smaller.
            # It does not step the level: only a run that measured it does that
            ceiling = pressure.get("ceiling_mb") or was.get("ceiling_mb")
            pressure = dict(pressure, image_mb=was["image_mb"], ceiling_mb=ceiling, image_carried=True,
                            image=round(float(was["image_mb"]) / float(ceiling), 3) if ceiling else was.get("image"))
        before = level
        if pressure["pressured"]:
            level, calm = min(level + 1, len(LEVELS) - 1), 0
        else:
            calm += 1
            if calm >= CALM_RUNS_TO_STEP_DOWN and level > 0:
                level, calm = level - 1, 0
        _record_cycle(conn, st, pressure, b, level, mode)
        if level != before:
            reg["since"] = now_of(now)
            hist = list(reg.get("changes") or [])[-19:]
            hist.append({"at": now_of(now), "from": LEVELS[before], "to": LEVELS[level], "why": pressure.get("text")})
            reg["changes"] = hist
    # a run is known by its run id (two runs of a chain can start within one second: by the start alone, the second was
    # taken for the first and its pressure never counted); a regulation state from before run ids knows the start alone
    key = str((prev or {}).get("run_id") or (prev or {}).get("started") or "")
    counted = (key == reg.get("last_run_key")) if reg.get("last_run_key") else \
        bool(prev) and prev.get("started") == reg.get("last_started")
    if prev and prev.get("started") and not counted and not prev.get("skipped"):
        step(prev, budgets(mode, budget_s=prev.get("budget_seconds") or budget_s))
        reg.update(last_started=prev.get("started"), last_run_key=key,
                   last_run={k: prev.get(k) for k in ("started", "finished", "seconds", "budget_seconds", "trigger", "more",
                                                      "error", "deferred")})
    seen = list(reg.get("killed_seen") or [])
    for k in _killed_runs(killed):
        key = str(k.get("run_id") or k.get("started_at") or "")
        if not key or key in seen:
            continue
        seen.append(key)
        where = f" in its step {k['last_step']}" if k.get("last_step") else ""
        st = {"started": k.get("started_at") or k.get("last_at") or now_of(now), "finished": None, "mode": mode,
              "error": f"Killed by the platform{where} before it finished (no status written)",
              "memory_mb": {"peak": k["peak_mb"]} if isinstance(k.get("peak_mb"), (int, float)) else {}}
        step(st, budgets(mode, budget_s=budget_s))
        _log("killed_run_counted", detail={"run": key, "last_step": k.get("last_step"), "peak_mb": k.get("peak_mb")})
    reg["killed_seen"] = seen[-50:]
    reg.update(level=level, calm=calm, last_pressure=pressure)
    plan = plan_for(level, pressure)
    _defer(conn, reg, plan, t)
    reg["plan"] = {k: plan[k] for k in ("level", "name", "spread", "archive_tight", "skip", "overdue", "alert", "actions")}
    reg["mode"] = mode
    reg["seq"] = int(reg.get("seq") or 0) + 1         # which state is newer: the store's or a status's (adopt_regulation)
    meta_set(conn, K_REGULATE, reg)
    conn.commit()
    return plan


def regulation_state(conn: sqlite3.Connection) -> dict:
    """The self-regulation state the run leaves (meta selfcheck:regulate). A serverless run writes it in its status.json:
    an idle run saves no store, and without it the next run would start from the level the last saving run left."""
    return meta_get(conn, K_REGULATE, {}) or {}


def adopt_regulation(conn: sqlite3.Connection, status: dict | None) -> bool:
    """Before plan_next on a serverless host: the state the last run left in its status (status['regulate']) when it is
    newer than the store's (a higher 'seq': that run saved no store). Calm runs then count toward a step down and runs
    past a budget toward the alert, saved store or not. Returns True when adopted."""
    got = (status or {}).get("regulate")
    if not isinstance(got, dict):
        return False
    have = meta_get(conn, K_REGULATE, {}) or {}
    try:
        newer = int(got.get("seq") or 0) > int(have.get("seq") or 0)
    except (TypeError, ValueError):
        return False
    if newer:
        meta_set(conn, K_REGULATE, got)
        conn.commit()
    return newer


STEP_WORDS = {"activity": "the provider tables", "report": "the weekly report email", "backfill": "the export-time backfill",
              "audit": "the weekly self-audit"}


def _defer(conn: sqlite3.Connection, reg: dict, plan: dict, today: str) -> None:
    """Never leave an optional step for a calm run for more than MAX_DEFER_DAYS: a step left that long stays in the plan
    (it runs in a run that does no detection) until it has run (record_did 'ran'; the self-audit's own record), and only
    then may it be left again. Changes plan['skip'] and plan['overdue'] in place and keeps the dates in `reg`."""
    since = dict(reg.get("shed_since") or {})
    ran = dict(reg.get("last_ran") or {})
    try:
        last_audit = conn.execute("SELECT MAX(today) FROM selfcheck_audits").fetchone()[0]
    except sqlite3.Error:
        last_audit = None
    if last_audit:
        ran["audit"] = max(str(ran.get("audit") or ""), str(last_audit))
    keep, overdue = [], []
    for s in plan.get("skip") or []:
        first = since.get(s)
        if first and ran.get(s) and str(ran[s]) >= str(first):
            first = None                       # it ran since it was first left: a new stretch starts today
        if not first:
            since[s] = today
            keep.append(s)
        elif (_days(first, today) or 0) >= MAX_DEFER_DAYS:
            overdue.append(s)
        else:
            keep.append(s)
    if not plan.get("skip"):
        since = {}
    plan["skip"], plan["overdue"] = keep, overdue
    if overdue:
        plan["actions"] = list(plan["actions"]) + [
            f"{'; '.join(STEP_WORDS.get(s, s) for s in overdue).capitalize()}: left for a calm run for a week already, so it runs "
            "now (in a run that does no detection) and is never left longer."]
    reg["shed_since"] = since


def _record_cycle(conn: sqlite3.Connection, st: dict, p: dict, b: dict, level: int, mode: str) -> None:
    steps = {"memory_mb": st.get("memory_mb"), "tmp_mb": st.get("tmp_mb"), "step_seconds": st.get("step_seconds"),
             "shed": st.get("shed"), "archive": (st.get("archive") or {}) if isinstance(st.get("archive"), dict) else None}
    mem = st.get("memory_mb") if isinstance(st.get("memory_mb"), dict) else {}
    conn.execute("""INSERT OR REPLACE INTO selfcheck_cycles (started, finished, mode, seconds, budget_s, peak_mb, budget_mb,
                    limit_mb, tmp_mb, tmp_budget_mb, pressure, level, plan, error, steps) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                 (st.get("started"), st.get("finished"), st.get("mode") or mode, st.get("seconds"),
                  st.get("budget_seconds") or b.get("seconds"), p.get("peak_mb"), b.get("memory_mb"), mem.get("limit"),
                  p.get("tmp_mb"), b.get("tmp_mb"), json.dumps(p, default=str), level,
                  json.dumps(st.get("plan") or {}, default=str), str(st.get("error") or "")[:300] or None,
                  json.dumps(steps, default=str)))
    conn.execute("DELETE FROM selfcheck_cycles WHERE started NOT IN (SELECT started FROM selfcheck_cycles ORDER BY started DESC LIMIT 400)")


def record_did(conn: sqlite3.Connection, did: dict, *, today: Any = None) -> None:
    """What this run actually did with its plan (what it shed, which optional steps ran, what the archive retired): kept
    with the regulation state so the panel can say it, and 'ran' ends an optional step's deferral (plan_next). `did` is a
    small dict such as {'shed': ['activity'], 'ran': ['report'], 'archive': {...}, 'deferred': True}."""
    reg = meta_get(conn, K_REGULATE, {}) or {}
    reg["did"] = dict(did or {}, at=now_of())
    t = today_of(today)
    ran = dict(reg.get("last_ran") or {})
    for s in (did or {}).get("ran") or []:
        if s in OPTIONAL_STEPS:
            ran[s] = t
    reg["last_ran"] = ran
    meta_set(conn, K_REGULATE, reg)


def archive_budget_state(plan: dict) -> dict:
    """What unit E's archive.run takes as `budget_state`: the last run's memory figures, with the share raised to the 80%
    mark when this run's plan says to archive at the tighter end of the horizon (archive.effective_horizon then takes six
    months more, never below its floor or the windows open items need), and the measured share otherwise (so a calm run
    lets the horizon relax)."""
    p = (plan or {}).get("pressure") or {}
    shares = [s for s in (p.get("memory"), p.get("image")) if isinstance(s, (int, float))]
    share = max(shares) if shares else None          # memory against its budget, or the image against its one-block ceiling
    if (plan or {}).get("archive_tight"):
        share = max(float(share or 0), PRESSURE_SHARE)
    return {"peak_mb": p.get("peak_mb"), "budget_mb": SERVERLESS_MEMORY_BUDGET_MB if p.get("peak_mb") else None, "share": share,
            "level": (plan or {}).get("level", 0), "why": p.get("text")}


CEILING_WARN_SHARE = 0.75           # the store image at this share of its one-block ceiling: said loudly, well before it


def ceiling_warning(conn: sqlite3.Connection) -> dict | None:
    """The serverless store image near the one block its save goes through (store.MEMDB_CEILING_MB), from the last run's
    figures (meta selfcheck:regulate): what would stop being checked if it went on, in dollars and items (the open items
    on the lists, and every new remittance). None below CEILING_WARN_SHARE or on a server."""
    p = (meta_get(conn, K_REGULATE, {}) or {}).get("last_pressure") or {}
    share, image, ceiling = p.get("image"), p.get("image_mb"), p.get("ceiling_mb")
    if not (isinstance(share, (int, float)) and share >= CEILING_WARN_SHARE and image and ceiling):
        return None
    n = cents = 0
    if _has_table(conn, "findings") and "work_state" in _cols(conn, "findings"):
        n, cents = conn.execute("""SELECT COUNT(*), COALESCE(SUM(shortfall_cents), 0) FROM findings WHERE COALESCE(stale, 0) = 0
                                   AND work_state IN ('work_now', 'waiting')""").fetchone()
    title = (f"The store is {image:,.0f} MB in memory, {share:.0%} of the {ceiling:,} MB a run can save in one piece. Past it, "
             f"each save needs a third copy of the store, more than this host's memory: the runs would stop, and "
             f"{_n(int(n), 'open item')} ({usd0(cents)}) and every new remittance would no longer be checked. RemitWatch moves "
             "older settled claims to the archive sooner to keep it down; if this stays, tell whoever looks after the hosting "
             "(a shorter horizon, REMITWATCH_RETENTION_MONTHS, or the server as the host that analyses).")
    return {"image_mb": image, "ceiling_mb": ceiling, "share": share, "n": int(n), "cents": int(cents),
            "severity": "high" if share >= PRESSURE_SHARE else "medium", "title": title}


def regulation(conn: sqlite3.Connection) -> dict:
    """The regulation state for the panel and the alert."""
    reg = meta_get(conn, K_REGULATE, {}) or {}
    plan = reg.get("plan") or plan_for(0)
    p = reg.get("last_pressure") or {}
    return {"level": plan.get("level", 0), "name": plan.get("name", "calm"), "actions": plan.get("actions") or [],
            "since": reg.get("since"), "last_run": reg.get("last_run") or {}, "pressure": p, "did": reg.get("did") or {},
            "changes": reg.get("changes") or []}


# =====================================================================================================================
# 2. The self-check
# =====================================================================================================================
# id -> (severity, containment, tolerance (new offenders allowed before a hold), title, sentence, what to check)
CHECKS: dict[str, tuple] = {
    "state_valid": ("critical", "hold", 0, "Every open item has one state",
                    "Every open item has exactly one state (work now, waiting, done, accepted, expired or can't be checked).",
                    "States are decided in remitwatch/states.py at detection's save: read the run's errors (meta ema:wiring) and "
                    "an example item's state_basis."),
    "followup_date": ("critical", "hold", 0, "Every waiting item has its follow-up day",
                      "A waiting item without a follow-up day (or with one already past) would never come back.",
                      "states.py sets follow_up_on for every waiting item: look at the example items' state_basis."),
    "open_and_closed": ("critical", "hold", 0, "Nothing is both open and closed",
                        "An item closed (paid, lost or let go) is never listed to work, and an open item never carries a closing note.",
                        "Compare the example items' status, work_state and auto_note."),
    "closure_proof": ("critical", "hold", 0, "Every automatic closure carries its proof",
                      "Each item RemitWatch closed by itself names the payment that closed it (date, amount, source).",
                      "Closures are written by Detector._mark_paid: the example items' evidence.paid_later must hold the payment."),
    "facility_twin": ("critical", "hold", 0, "No surgery-center payment closed a professional line",
                      "A payment on the surgery center's facility claim never closes the clinician's own line.",
                      "Look at the example closures' proof: the claim or EMA claim number it names is a facility claim."),
    "precision_guard": ("critical", "hold", 5, "No item to work was already paid after its denial",
                        "Every item listed Work now still lacks the money: no later payment covers what it claims.",
                        "For each example, the 835 archive or EMA shows a later payment for the same bill, date and code; "
                        "detection should have closed it (resolve_elsewhere, the EMA outcomes) or states.py made it done."),
    "past_window": ("critical", "hold", 0, "No item to work is past every window",
                    "Nothing nobody has worked stays Work now past the payer's last window (states.EXPIRE_GRACE_DAYS after it; "
                    "the owner's decision 1: none).",
                    "states.py expires an item the day its last window closes: compare the example's deadlines and state_basis."),
    "vanished": ("critical", "keep", 0, "No open item disappeared without a reason",
                 "An item people were shown as work leaves the list only by a closure, a person's decision, an item this run "
                 "made for its line or claim, a fold into another item, its remittance being superseded, or new facts on its "
                 "own claim; never as a stale row nobody sees.",
                 "The run no longer produced these items: find the rule that stopped (the signal of the examples). They were "
                 "kept on the worklist with a note; accept the change on the Data tab once it is intended."),
    "money_conservation": ("critical", "hold", 0, "Each month's money adds up to its charges",
                           "For every service month and payer group, charges = insurer paid + patient paid + contractual + "
                           "written off + open +/- credits, to the dollar: every posting's money lands in exactly one piece.",
                           "The cell's pieces are in meta selfcheck:money; a gap means a posting was counted twice or in no piece "
                           "(a reason the rules do not know). A posting that left the ledger is caught by 'posted money' and by "
                           "the A/R check, not here."),
    "posted_money": ("critical", "hold", 0, "Money posted in EMA never disappears",
                     "The insurer's and the patient's payments and the adjustments EMA posted in a closed month stay in the "
                     "posting ledger: a newer export of the same dates that lacks some of them is a gap with its dollars.",
                     "Compare the newest Production export of those dates with the one before (a filtered or partial export "
                     "replaced a complete one): send the complete export again, or accept the change on the Data tab if EMA "
                     "itself removed those postings. A payer name that changed group (an alias learned or dropped from the "
                     "weekly exports' payer ids, the owner's REMITWATCH_EMA_PAYER_ALIASES, a release's name rules) takes its "
                     "money with it and none leaves: the check counts each name under the group its marks were made with and "
                     "moves the marks once nothing is missing, so that alone never fails it."),
    "ledger_store": ("critical", "hold", 0, "The store's EMA money equals the posting ledger's",
                     "The money the store's EMA summaries hold equals what the posting ledger holds, month by month and file by file.",
                     "A run that saved one and not the other, or a refresh that stopped part-way: ema_ledger.refresh repairs it "
                     "(the self-repair registry runs it once)."),
    "serving_copy": ("critical", None, 0, "The dashboard's copy shows what the store holds",
                     "The counts and dollars the dashboard's copy holds equal the store's.",
                     "Build the copy again (cloud.save_serving); if it still differs, compare the two findings tables."),
    "deadline_basis": ("warning", None, 0, "Every item to work has a deadline and its basis",
                       "Items to work that are claims or denials carry the date they must be worked by and why.",
                       "detect.py sets appeal_deadline and deadline_basis per signal: the example signals lack one."),
    "counts_lists": ("warning", None, 0, "Counts equal the lists they open",
                     "Each count the pages show equals the length of the list it opens.",
                     "Compare the count's query with the list's query for the named pair."),
    "feed_835": ("warning", None, 0, "The remittances are current",
                 "The newest remittance is at most 10 days old.",
                 "Check the TriZetto download and the Dropbox folder (Data tab)."),
    "feed_ema": ("warning", None, 0, "EMA's reports are current",
                 "The Production report is at most 14 days old and the A/R at most 8.",
                 "Pull the weekly EMA reports (Upload page lists them)."),
    "left_record": ("warning", None, 0, "No item left the record without a reason",
                    "An item no list shows (expired past its windows, done, closed with its proof) is the scoreboard's record: "
                    "one the run no longer produced, with no reason found, is counted here (it is not put back).",
                    "The run no longer produced these items: find the rule that stopped (the signal of the examples, 'gone' "
                    "in the run's decision log). A rule changed on purpose explains them; a whole signal gone is a bug."),
    "line_balance": ("warning", None, 0, "EMA's A/R agrees with its postings",
                     "Each line carries on EMA's newest A/R the balance its postings leave, to the dollar, both ways (a denied "
                     "line by its Denial Amount); a line the A/R no longer lists (settled in EMA) leaves nothing open in its "
                     "postings.",
                     "A posting missing from the Production export (the postings leave more than the A/R), or one missing from "
                     "the A/R, or an A/R pulled before the postings: compare the example lines in EMA."),
}
CRITICAL = tuple(k for k, v in CHECKS.items() if v[0] == "critical")
# offenders' keys a result carries (the baseline and the items kept): more than the whole worklist
KEYS_MAX = 50000


def _result(check_id: str, offenders: list | None = None, *, status: str | None = None, info: dict | None = None,
            examples: list | None = None, text: str | None = None) -> dict:
    """One check's result. `offenders` is a list of (key, cents, finding_id or None)."""
    sev, contain, tol, title, sentence, what = CHECKS[check_id]
    offs = offenders or []
    n = len(offs)
    cents = sum(int(c or 0) for _k, c, _f in offs)
    ex = examples if examples is not None else [f for _k, _c, f in offs if f][:EXAMPLES]
    st = status or ("ok" if n == 0 else "fail")
    return {"id": check_id, "severity": sev, "contain": contain, "tolerance": tol, "title": title, "sentence": sentence,
            "what_to_check": what, "status": st, "n": n, "cents": cents, "examples": ex[:EXAMPLES],
            "keys": [(str(k), int(c or 0)) for k, c, _f in offs][:KEYS_MAX], "info": info or {},
            "text": text or (f"{title}: yes" if st == "ok" else
                             f"{title}: no. {_n(n, 'item')} ({usd0(cents)})" if st == "fail" else f"{title}: not checked")}


def _skip(check_id: str, why: str) -> dict:
    return _result(check_id, [], status="skip", info={"why": why}, text=f"{CHECKS[check_id][3]}: not checked ({why})")


def _findings_ok(conn: sqlite3.Connection) -> set[str]:
    return set(_cols(conn, "findings"))


def check_state_valid(conn: sqlite3.Connection, today: str) -> dict:
    cols = _findings_ok(conn)
    if "work_state" not in cols:
        return _skip("state_valid", "the store keeps no states yet")
    marks = ",".join("?" * len(STATES))
    rows = conn.execute(f"""SELECT finding_id, COALESCE(shortfall_cents, 0) FROM findings
                            WHERE COALESCE(stale, 0) = 0 AND status IN ('open','in_progress','appealed')
                              AND (work_state IS NULL OR work_state NOT IN ({marks}))""", STATES).fetchall()
    return _result("state_valid", [(f, c, f) for f, c in rows])


def check_followup_date(conn: sqlite3.Connection, today: str) -> dict:
    cols = _findings_ok(conn)
    if "work_state" not in cols or "follow_up_on" not in cols:
        return _skip("followup_date", "the store keeps no states yet")
    rows = conn.execute("""SELECT finding_id, COALESCE(shortfall_cents, 0) FROM findings
                           WHERE COALESCE(stale, 0) = 0 AND work_state = 'waiting'
                             AND (follow_up_on IS NULL OR follow_up_on = '' OR follow_up_on < ?)""", (today,)).fetchall()
    return _result("followup_date", [(f, c, f) for f, c in rows])


def check_open_and_closed(conn: sqlite3.Connection, today: str) -> dict:
    cols = _findings_ok(conn)
    if "work_state" not in cols:
        return _skip("open_and_closed", "the store keeps no states yet")
    auto = "auto_note" if "auto_note" in cols else "NULL"
    rows = conn.execute(f"""SELECT finding_id, COALESCE(shortfall_cents, 0),
                                   CASE WHEN status IN ('resolved','lost','dismissed') AND work_state IN ('work_now','waiting')
                                        THEN 'closed_but_listed'
                                        WHEN status IN ('open','in_progress','appealed') AND {auto} IS NOT NULL THEN 'open_with_closing_note'
                                        ELSE 'closed_by_analysis_not_done' END
                            FROM findings WHERE COALESCE(stale, 0) = 0 AND (
                                  (status IN ('resolved','lost','dismissed') AND work_state IN ('work_now','waiting'))
                               OR (status IN ('open','in_progress','appealed') AND {auto} IS NOT NULL)
                               OR (status = 'resolved' AND {auto} IS NOT NULL AND COALESCE(work_state, '') <> 'done'))""").fetchall()
    kinds = Counter(k for _f, _c, k in rows)
    return _result("open_and_closed", [(f, c, f) for f, c, _k in rows], info={"by_kind": dict(kinds)})


NO_MONEY_KINDS = frozenset({"denial", "to_patient", "baseline", "answer"})    # proof rows that show an answer, never a payment
ANSWER_KINDS = frozenset({"answer", "to_patient", "payment"})        # the rows of a payer's answer lines (detect._answer_rows)
TAKEBACK_KINDS = frozenset({"reversal", "takeback"})                 # money taken back, whatever the sign it is written with


def proof_money(rows: Iterable[Any]) -> int:
    """The money a closure's proof rows show was paid: dated rows of payments (a row with no kind is one) net of the
    takebacks among them, 0 unless at least one payment is above $0. A $0 payment, a denial row or a takeback is no
    payment."""
    pos = net = 0
    for r in rows:
        if not isinstance(r, dict) or not r.get("date"):
            continue
        kind = str(r.get("kind") or "payment")
        amt = r.get("amount_cents")
        if kind in NO_MONEY_KINDS or not isinstance(amt, (int, float)):
            continue
        amt = -abs(int(amt)) if kind in TAKEBACK_KINDS else int(amt)
        net += amt
        pos += max(amt, 0)
    return net if pos > 0 and net > 0 else 0


def answer_reconciles(row: Any) -> bool:
    """One proof row of a payer's answer line (detect._answer_rows) adds up to the cent (review privacy-3): its charge is
    what the payer paid plus every adjustment it gave on the line (with the claim-level ones it carries, where the payer
    put its reason on the claim), and where it puts the allowed amount on the patient (kind to_patient) the allowed amount
    is what was paid plus the patient's share. A row without those amounts does not reconcile."""
    if not isinstance(row, dict):
        return False
    try:
        charge, paid = int(row["charge_cents"]), int(row["amount_cents"])
        adj = [(str(a.get("group") or ""), int(a["amount_cents"])) for a in row.get("adjustments") or []]
        extra = [int(a["amount_cents"]) for a in row.get("claim_adjustments") or []]
    except (KeyError, TypeError, ValueError, AttributeError):
        return False
    own = sum(a for _g, a in adj)
    if charge != paid + own and not (extra and charge == paid + own + sum(extra)):
        return False
    if row.get("kind") == "to_patient":
        allowed = row.get("allowed_cents")
        return isinstance(allowed, (int, float)) and int(allowed) == paid + sum(a for g, a in adj if g == "PR")
    return True


def has_proof(ev: dict) -> bool:
    """An automatic closure names the payment that closed it: proof rows that show money paid (proof_money), or a payment
    above $0 with its date and the trace or claim it came on. A closure by the payer's own later answer that settled it
    with nothing owed (detect._close_by_answer: settled_by) has its proof in that answer's lines, each dated, on its claim,
    and adding up to the cent (answer_reconciles); settled_by alone is no proof (review privacy-3)."""
    pl = ev.get("paid_later") if isinstance(ev.get("paid_later"), dict) else {}
    ar = ev.get("archive_rule") if isinstance(ev.get("archive_rule"), dict) else {}
    rows = list(pl.get("proof") or []) + (list(ar.get("proof") or []) if ar.get("action") == "close_with_proof" else [])
    if proof_money(rows) > 0:
        return True
    sb = ev.get("settled_by") if isinstance(ev.get("settled_by"), dict) else {}
    if sb.get("date") and sb.get("claim") and sb.get("how"):
        answers = [r for r in pl.get("proof") or [] if isinstance(r, dict) and r.get("kind") in ANSWER_KINDS]
        if answers and all(r.get("date") and r.get("claim") and answer_reconciles(r) for r in answers):
            return True         # the payer's own later answer settled it: its lines, dated, on its claim, adding up to the cent
    paid = pl.get("paid_cents")
    if not (isinstance(paid, (int, float)) and paid > 0):
        return False
    if pl.get("payment_date") and (pl.get("trace") or pl.get("claim")):
        return True
    # what EMA's report shows paid by insurance on the claim (the weekly charge lines carry no payment date): the amount,
    # the claim and the report that shows it let a person find it in EMA
    return bool(pl.get("claim")) and bool(pl.get("source"))


def check_closure_proof(conn: sqlite3.Connection, today: str) -> dict:
    cols = _findings_ok(conn)
    if "auto_note" not in cols:
        return _skip("closure_proof", "the store keeps no automatic notes")
    offs = []
    for fid, ev, cents in conn.execute("""SELECT finding_id, evidence, COALESCE(shortfall_cents, 0) FROM findings
                                         WHERE status = 'resolved' AND auto_note IS NOT NULL AND COALESCE(stale, 0) = 0"""):
        if not has_proof(_ev(ev)):
            offs.append((fid, cents, fid))
    return _result("closure_proof", offs)


def _facility_links(conn: sqlite3.Connection) -> set[int]:
    links: set[int] = set()
    for table, col in (("ema_link_map", "facility"), ("ema_lines", "facility")):
        if _has_table(conn, table) and col in _cols(conn, table):
            links.update(int(r[0]) for r in conn.execute(f"SELECT DISTINCT link FROM {table} WHERE COALESCE({col}, 0) = 1 "
                                                         "AND link IS NOT NULL"))
    return links


def check_facility_twin(conn: sqlite3.Connection, today: str) -> dict:
    cols = _findings_ok(conn)
    if "auto_note" not in cols:
        return _skip("facility_twin", "the store keeps no automatic notes")
    fac = _facility_links(conn)
    link_col = "ema_link" if "ema_link" in cols else "NULL"
    offs = []
    for fid, pcn, own_link, ev, cents in conn.execute(f"""SELECT finding_id, patient_control_number, {link_col}, evidence,
                                                         COALESCE(shortfall_cents, 0) FROM findings
                                                         WHERE status = 'resolved' AND auto_note IS NOT NULL AND COALESCE(stale, 0) = 0"""):
        try:
            own_link = int(own_link) if own_link is not None else None
        except (TypeError, ValueError):
            own_link = None
        if is_facility(pcn) or (own_link is not None and own_link in fac):
            continue                    # the surgery center's own item: its own claim may close it
        pl = _ev(ev).get("paid_later") or {}
        if not isinstance(pl, dict):
            continue
        link = pl.get("ema_link")
        try:
            link = int(link) if link is not None else None
        except (TypeError, ValueError):
            link = None
        if is_facility(pl.get("claim")) or (link is not None and link in fac and link != own_link):
            offs.append((fid, cents, fid))
    return _result("facility_twin", offs)


def _other_lesions_unpaid(conn: sqlite3.Connection, it: dict, cache: dict) -> bool:
    """The payer answered the item's line apart from another lesion of the same code and has not paid them all (guard-ML
    D1, the mend): the bill's claim file (837) billed the code that day on lines of their own (the units
    archive_rules.claim_file_units counts), the item's own answer carries fewer of those units, and the item's payer has
    paid fewer than the claim file billed. A payment of the code on another answer after the item's is then another
    lesion's (the first lesion paid a week after the second was denied as its duplicate), and none of it is the item's own
    money. Units paid count on the bill's standing answers of the item's payer (any payer's answers as primary when the
    item names none), less its reversals. An item with no answer of its own, or whose answer carries every unit billed,
    is read as before. `cache` is the caller's, for the run's bills."""
    from .archive_rules import bill_of as bill_837, claim_file_units
    from .codes import component_of
    from .ema_checks import _same_payer
    bill, svc, ck = bill_837(str(it.get("patient_control_number") or "")), str(it.get("service_date") or "")[:10], it.get("claim_key")
    codes = set(_codes_of(it))
    if not (bill and svc and codes and ck) or not (_has_table(conn, "claims") and _has_table(conn, "lines")):
        return False
    part = component_of(it.get("modifiers"))
    files = cache.setdefault("_837", {})
    filed = max(claim_file_units(conn, bill, c, svc, part, cache=files) for c in codes)
    if not filed:
        return False
    rows = cache.get(bill)
    if rows is None:
        rows = cache[bill] = conn.execute(
            """SELECT c.patient_control_number, l.service_date, l.procedure_code, l.original_procedure_code, l.modifiers,
                      COALESCE(l.paid_cents, 0), l.paid_units, c.claim_status_code, c.payer_name, c.claim_filing_indicator,
                      c.claim_key, COALESCE(l.charge_cents, 0), l.original_units
               FROM claims c JOIN lines l ON l.claim_key = c.claim_key JOIN transactions t ON t.transaction_key = c.transaction_key
               WHERE c.patient_control_number >= ? AND c.patient_control_number < ? AND COALESCE(t.superseded, 0) = 0""",
            (bill, bill + "~")).fetchall()
    own_group = it.get("payer_group")
    answered = paid_units = 0.0
    for pcn, sd, pc, opc, mods, paid, units, st, payer, cfi, claim, charge, ounits in rows:
        if bill_837(pcn) != bill or is_facility(pcn) or str(sd or "")[:10] != svc or not ({pc, opc} & codes) \
                or component_of(mods) != part:
            continue
        if claim == ck and charge:
            answered += abs(ounits or 0) or abs(units or 0) or 1
        if own_group:
            if not _same_payer(_group_kind(payer, cfi)[0], own_group):
                continue
        elif st not in ("1", "19", "22"):
            continue
        if paid > 0 and st in ("1", "2", "3", "19", "20", "21"):
            paid_units += abs(units or 0) or 1
        elif paid < 0 and st == "22":
            paid_units -= abs(units or 0) or 1
    return answered < filed and paid_units < filed


def later_payments(conn: sqlite3.Connection, items: list[dict]) -> dict[str, dict]:
    """For each item (finding dicts with finding_id, patient_control_number, service_date, codes, payment_date, ema_link,
    transaction_key, category, payer_group, paid_cents), the money paid on the same bill, date of service and code AFTER
    the item's own remittance: from the 835 archive (net of reversals; never a surgery-center claim) and from EMA's
    payments no 835 carries (never the item's own check). {finding_id: {'r835', 'ema', 'total', 'first', 'same_payer'}}.
    Reads the 835 tables by the claim id index both kinds of store keep (claims by claim id, lines by claim), one bill at
    a time. What counts as the item's money:
      - for a downcode or an underpayment, only its own payer's (by payer group: ema_checks._same_payer): another payer's
        payment after it is that payer's share of what the first payer left (a second payer paying the copay), never the
        first payer's level change or rate paid;
      - a payment a later provider-level adjustment took back (PLB WO, FB, J1 or L6 whose reference names the paying claim,
        by its claim id or the payer's claim number, dated on or after the payment, the WO, FB and J1 entries netted with
        the payer's CS and 72 entries naming the claim as detection's ledger nets them: _plb_taken) counts only for what
        is left of it;
      - a later answer that repeats the item's own (the same claim id, code and paid amount: the plan's network answering
        the claim again under another payer name) is no new money, nor is the reversal of such a repeat."""
    out: dict[str, dict] = {}
    by_bill: dict[str, list[dict]] = defaultdict(list)
    for it in items:
        b = bill_of(it.get("patient_control_number"))
        if b and it.get("service_date") and _codes_of(it):
            by_bill[b].append(it)
    has_835 = _has_table(conn, "claims") and _has_table(conn, "lines")
    traces: dict[str, str] = {}
    if has_835 and items:
        tks = sorted({it.get("transaction_key") for it in items if it.get("transaction_key")})
        for i in range(0, len(tks), 500):
            part = tks[i:i + 500]
            for tk, tr in conn.execute(f"SELECT transaction_key, trace_number FROM transactions WHERE transaction_key IN "
                                       f"({','.join('?' * len(part))})", part):
                traces[tk] = _digits(tr)
    rows_of: dict[str, list] = {}
    if has_835:
        for bill in by_bill:
            # (claim id, date of service, code, billed code, paid on, cents, claim status, payer, line, claim, payer's claim
            # number, filing indicator), in the order the money came
            rows_of[bill] = sorted(conn.execute(
                """SELECT c.patient_control_number, l.service_date, l.procedure_code, l.original_procedure_code, l.payment_date,
                          COALESCE(l.paid_cents, 0), c.claim_status_code, c.payer_name, l.line_key, c.claim_key,
                          c.payer_claim_control_number, c.claim_filing_indicator
                   FROM claims c JOIN lines l ON l.claim_key = c.claim_key
                   JOIN transactions t ON t.transaction_key = c.transaction_key
                   WHERE c.patient_control_number >= ? AND c.patient_control_number < ?
                     AND COALESCE(t.superseded, 0) = 0""", (bill, bill + "~")).fetchall(),
                key=lambda r: (str(r[4] or ""), str(r[8] or "")))
    taken = _plb_taken(conn, rows_of)
    from .ema_checks import _same_payer, _same_payer_named
    lesions: dict = {}
    for bill, its in by_bill.items():
        rows = rows_of.get(bill, [])
        for it in its:
            codes = set(_codes_of(it))
            after = str(it.get("payment_date") or "")[:10]
            svc = str(it.get("service_date") or "")[:10]
            own_group = it.get("payer_group")
            own_only = it.get("category") in OWN_PAYER_CATEGORIES
            own_pcn = str(it.get("patient_control_number") or "")
            own_paid = int(it.get("paid_cents") or 0)
            r835 = same = 0
            first = None
            mine_rows = []                      # the rows that can be this item's later money, in the order the money came
            for pcn, sd, pc, opc, pd, paid, st, payer, lk, _ck, _cn, cfi in rows:
                if bill_of(pcn) != bill or is_facility(pcn) or str(sd or "")[:10] != svc or lk == it.get("line_key"):
                    continue
                if not ({pc, opc} & codes) or not pd or str(pd)[:10] <= after:
                    continue
                if st not in ("1", "2", "3", "19", "20", "21", "22"):
                    continue
                mine = bool(own_group) and _same_payer(_group_kind(payer, cfi)[0], own_group)
                if own_only and not mine:
                    continue                    # another payer's share, not this payer's rate or level
                mine_rows.append((pcn, pd, paid, st, lk, mine))
            if mine_rows and _other_lesions_unpaid(conn, it, lesions):
                mine_rows = []                  # another lesion's payment: the claim file billed the code on lines of their own

            def repeat(pcn, paid, st) -> bool:
                return own_paid > 0 and str(pcn) == own_pcn and paid == own_paid and st != "22"
            # the item's own answer delivered again (a reprocessing at the same amount, the plan's network answering under
            # another payer name) is no new money, and as many reversals of the item's own amount go with those repeats,
            # whatever order the lines of one day come in (counted first, so a reversal read before its repayment is one)
            repeats = sum(1 for pcn, _pd, paid, st, _lk, _m in mine_rows if repeat(pcn, paid, st))
            for pcn, pd, paid, st, lk, mine in mine_rows:
                if repeat(pcn, paid, st):
                    continue                    # the item's own answer delivered again: no new money
                if repeats and st == "22" and str(pcn) == own_pcn and paid == -own_paid:
                    repeats -= 1                # ... and the reversal that goes with it
                    continue
                if paid > 0:
                    paid = max(0, paid - taken.get(lk, 0))      # what a later takeback left of it
                r835 += paid
                if paid > 0:
                    first = min(first or str(pd)[:10], str(pd)[:10])
                    if mine:
                        same += paid
            ema = 0
            link = it.get("ema_link")
            if link and _has_table(conn, "ema_line_payments"):
                own = traces.get(it.get("transaction_key") or "", "")
                pcols = set(_cols(conn, "ema_line_payments"))
                who = ", payer, payer_group" if {"payer", "payer_group"} <= pcols else ", NULL, NULL"
                for check, posted, cents, in835, pname, pgroup in conn.execute(
                        f"""SELECT check_no, posted, COALESCE(ins_paid, 0), COALESCE(in_835, 0){who} FROM ema_line_payments
                            WHERE link = ? AND svc = ? AND cpt IN ({','.join('?' * len(codes))})""",
                        (int(link), svc, *sorted(codes))):
                    if in835 or not posted or str(posted)[:10] <= after or (own and _digits(check) == own):
                        continue
                    if own_only and not (own_group and _same_payer_named(pgroup, pname, own_group)):
                        continue                # another payer's posting: its share, not this payer's money
                    ema += cents
                    if cents > 0:
                        first = min(first or str(posted)[:10], str(posted)[:10])
            out[it["finding_id"]] = {"r835": r835, "ema": ema, "total": r835 + ema, "first": first, "same_payer": same}
    return out


def _plb_taken(conn: sqlite3.Connection, rows_of: dict[str, list]) -> dict[str, int]:
    """What the payers' provider-level takebacks (TAKEBACK_PLB) took from the payments in `rows_of` (later_payments'
    rows by bill): {line key: cents}. An entry names a claim as detection's ledger and states.py read a reference: its
    whole text is the claim id; else exactly one claim id of these bills inside it (detect.CLAIM_ID_IN_TEXT); else a word
    of it (6 characters or more) is the payer's claim number of exactly one of these claims. A claim's entries of one
    company net as detection's ledger nets them (LEDGER_NET_PLB, any sign: a recoupment the payer's own adjustment naming
    the claim cancels, or a balance it carried forward and recovered later, takes nothing; review B-7, where every
    positive entry took on its own and the guard counted as taken a payment the ledger says stands): a positive net with
    a WO, FB or J1 among them takes, dated as their latest. A positive L6 (interest given back, which the ledger does not
    read) takes on its own. Each takes from that claim's payments by the same company (detect.payer_company with
    LEDGER_COMPANIES, as detection's ledger compares payers: a PLB remittance carries no claim, so its payer name gives
    the company's commercial group, while a Medicare Advantage or Medicaid plan's payment carries its product) dated on
    or before it, the newest first, each at most to what is left of it. A claim status 22 reversal, which later_payments
    counts itself, first takes the payment it reverses (the same claim id, company, date of service and code, dated
    before it, the newest first): a PLB entry recovering the balance that reversal carried forward takes only what the
    reversal left, so one takeback is never counted twice (detection's ledger skips such an entry the same way)."""
    out: dict[str, int] = {}
    if not rows_of or not _has_table(conn, "plb") or not {"reference", "amount_cents", "reason_code"} <= set(_cols(conn, "plb")):
        return out
    from .detect import CLAIM_ID_IN_TEXT, LEDGER_COMPANIES, payer_company

    def company(group: Any) -> str:
        co = payer_company(group)
        return LEDGER_COMPANIES.get(co, co)
    pays: dict[str, list] = defaultdict(list)       # claim id -> [paid on, line, cents, company, date of service, codes]
    numbers: dict[str, set] = defaultdict(set)      # the payer's claim number -> claim ids
    revs: list[tuple] = []                          # status 22 reversals: (claim id, day, cents, company, date of service, codes)
    for rows in rows_of.values():
        for pcn, sd, pc, opc, pd, paid, st, payer, lk, _ck, cn, cfi in rows:
            if not pcn:
                continue
            if cn and str(cn).strip():
                numbers[str(cn).strip().upper()].add(str(pcn))
            if paid > 0 and st in ("1", "2", "3", "19", "20", "21") and lk and pd:
                pays[str(pcn).upper()].append([str(pd)[:10], lk, int(paid), company(_group_kind(payer, cfi)[0]),
                                               str(sd or "")[:10], {pc, opc} - {None, ""}])
            elif paid < 0 and st == "22" and pd:
                revs.append((str(pcn).upper(), str(pd)[:10], -int(paid), company(_group_kind(payer, cfi)[0]),
                             str(sd or "")[:10], {pc, opc} - {None, ""}))
    if not pays:
        return out
    codes = ",".join("'" + c + "'" for c in sorted(set(TAKEBACK_PLB) | set(LEDGER_NET_PLB)))
    entries = conn.execute(f"""SELECT p.reference, p.amount_cents, COALESCE(p.payment_date, t.payment_date), COALESCE(p.payer_name, t.payer_name),
                                      upper(COALESCE(p.reason_code, ''))
                               FROM plb p JOIN transactions t ON t.transaction_key = p.transaction_key
                               WHERE COALESCE(t.superseded, 0) = 0 AND upper(COALESCE(p.reason_code, '')) IN ({codes})
                                 AND COALESCE(p.amount_cents, 0) <> 0 AND COALESCE(p.reference, '') <> ''""").fetchall()
    if not entries:
        return out
    left = {p[1]: p[2] for ps in pays.values() for p in ps}
    for name, day, cents, co, sd, rcodes in sorted(revs, key=lambda r: (r[1], r[0], r[2])):
        for d, lk, _paid, g, psd, pcodes in sorted(pays.get(name, ()), key=lambda x: (x[0], x[1]), reverse=True):
            if cents <= 0:
                break
            # only a payment dated before the reversal (a same-day payment beside it is its repayment), of the same service
            if d >= day or psd != sd or not (pcodes & rcodes) or (co and g and co != g) or left.get(lk, 0) <= 0:
                continue
            take = min(cents, left[lk])
            left[lk] -= take
            cents -= take
    # (claim id, company) -> [its entries' net, their latest day, a WO, FB or J1 among them]: netted as detection's ledger
    # nets a claim's entries; a positive L6 takes on its own
    nets: dict[tuple, list] = {}
    takes: list[tuple] = []                         # (day, claim id, company, cents)
    for ref, cents, day, payer, code in entries:
        text = str(ref or "").strip().upper()
        name = text if text in pays else None
        if name is None:
            ids = {x for x in CLAIM_ID_IN_TEXT.findall(text) if x in pays}
            name = next(iter(ids)) if len(ids) == 1 else None
        if name is None:
            found = {p.upper() for w in [text] + [w for w in re.split(r"[^0-9A-Z]+", text) if len(w) >= 6]
                     for p in (numbers.get(w) or ()) if len(numbers[w]) == 1}
            name = next(iter(found)) if len(found) == 1 else None
        if name is None or name not in pays:
            continue
        co = (company(_group_kind(payer)[0]) if payer else None) or ""
        if code in LEDGER_NET_PLB:
            n = nets.setdefault((name, co), [0, "", False])
            n[0] += int(cents or 0)
            n[1] = max(n[1], str(day or "")[:10])
            n[2] = n[2] or code in LEDGER_TAKEBACK_PLB
        elif int(cents or 0) > 0:
            takes.append((str(day or "")[:10], name, co, int(cents)))
    takes += [(day, name, co, net) for (name, co), (net, day, starts) in nets.items() if net > 0 and starts]
    for day, name, co, rest in sorted(takes):
        for d, lk, _paid, g, _sd, _codes in sorted(pays[name], key=lambda x: (x[0], x[1]), reverse=True):
            if rest <= 0:
                break
            if d > day or (co and g and co != g) or left.get(lk, 0) <= 0:
                continue
            take = min(rest, left[lk])
            left[lk] -= take
            out[lk] = out.get(lk, 0) + take
            rest -= take
    return out


def _work_now_money(conn: sqlite3.Connection, where: str = "", args: Sequence = ()) -> list[dict]:
    cols = _findings_ok(conn)
    want = ["finding_id", "signal", "category", "status", "patient_control_number", "service_date", "procedure_code",
            "original_procedure_code", "billed_code", "payment_date", "payer_group", "shortfall_cents", "expected_cents",
            "paid_cents", "transaction_key", "line_key", "ema_link", "work_state", "appeal_deadline", "legal_deadline",
            "state_basis", "carc", "claim_key", "evidence", "payer_kind", "first_seen", "appeal_block", "modifiers", "closes_on"]
    sel = ", ".join(c if c in cols else f"NULL AS {c}" for c in want)
    cur = conn.execute(f"""SELECT {sel} FROM findings WHERE COALESCE(stale, 0) = 0 AND status = 'open'
                           AND work_state = 'work_now' AND category IN ('denial','bundling','downcoding','underpayment') {where}""",
                       tuple(args))
    names = [d[0] for d in cur.description]
    return [dict(zip(names, r)) for r in cur.fetchall()]


def check_precision_guard(conn: sqlite3.Connection, today: str) -> dict:
    cols = _findings_ok(conn)
    if "work_state" not in cols:
        return _skip("precision_guard", "the store keeps no states yet")
    items = [it for it in _work_now_money(conn) if (it.get("shortfall_cents") or 0) > 0
             and it.get("signal") not in CLAIM_SIGNALS + NOT_A_DENIAL and not _credit_work(it)]
    # one service (bill, date of service, code) can carry several items (lines of the same code, resubmissions): the money
    # paid on it after the earliest of them must cover all of them, or the guard cannot tell which line it paid
    groups: dict[tuple, list] = defaultdict(list)
    for it in items:
        groups[(bill_of(it.get("patient_control_number")), str(it.get("service_date") or "")[:10],
                tuple(sorted(_codes_of(it))))].append(it)
    reps = []
    for members in groups.values():
        first = min(members, key=lambda x: (str(x.get("payment_date") or ""), x["finding_id"]))
        reps.append(dict(first, finding_id="group:" + first["finding_id"], line_key=None))
    later = later_payments(conn, reps)
    offs = []
    by_signal: Counter = Counter()
    for key, members in groups.items():
        first = min(members, key=lambda x: (str(x.get("payment_date") or ""), x["finding_id"]))
        got = later.get("group:" + first["finding_id"])
        # lines of one code on one claim are separate units (their shortfalls add up); the same service sent again on a
        # new claim is the same money (the largest claim's total counts once)
        per_claim: dict[str, int] = defaultdict(int)
        for m in members:
            per_claim[str(m.get("patient_control_number") or m.get("claim_key") or m["finding_id"])] += int(m.get("shortfall_cents") or 0)
        short = max(per_claim.values())
        if not got or got["total"] <= 0 or short <= 0:
            continue
        if got["total"] >= max(short - 100, int(short * LATER_PAID_SHARE)):
            for m in members:
                offs.append((m["finding_id"], int(m.get("shortfall_cents") or 0), m["finding_id"]))
                by_signal[m.get("signal")] += 1
    return _result("precision_guard", offs, info={"checked": len(items), "services": len(groups),
                                                 "by_signal": dict(by_signal.most_common(10))})


def _credit_work(it: dict) -> bool:
    """An item whose work is a credit to refund (states.py: appeal_block 'credit'), not money to collect."""
    return it.get("appeal_block") == "credit" or str(it.get("state_basis") or "").startswith("EMA shows a credit")



def _grace_days() -> int:
    try:
        from .states import EXPIRE_GRACE_DAYS
        return int(EXPIRE_GRACE_DAYS)
    except Exception:          # noqa: BLE001  (a store without the states module)
        return 30


def _automatic_open(row: dict) -> bool:
    """The item is Work now by one of states.py's rules for work nobody has done (state_rule when the store keeps it): its
    'nobody has worked it' rule, or the owner's question on an item that carries an appeal_deadline (a routine-rate review
    or a clinician's rate gap stands for claims with filing windows, and states.py expires it the day after the last one
    closes: replay-fix-2a A1)."""
    rule = row.get("state_rule")
    if rule:
        return rule == "open" or (rule == "owner_decision" and bool(row.get("appeal_deadline")))
    basis = str(row.get("state_basis") or "")
    return basis.startswith(OPEN_BASIS)


def check_past_window(conn: sqlite3.Connection, today: str) -> dict:
    cols = _findings_ok(conn)
    if "work_state" not in cols:
        return _skip("past_window", "the store keeps no states yet")
    grace = _grace_days()
    cut = _add(today, -grace)
    legal = "legal_deadline" if "legal_deadline" in cols else "NULL"
    rule = "state_rule" if "state_rule" in cols else "NULL"
    basis = "state_basis" if "state_basis" in cols else "NULL"
    offs, within = [], 0
    ema_only = ",".join(f"'{s}'" for s in EMA_ONLY)
    # a Started no person set (the run handed it on from a claim's chase: no status line of a person's on the item names it,
    # states.person_started) is decided by the automatic states, so it is checked as To do is (replay-fix-2a A2)
    handed = ("COALESCE((SELECT e.to_status FROM finding_events e WHERE e.finding_id = findings.finding_id AND e.kind = 'manual' "
              "ORDER BY e.at DESC, e.id DESC LIMIT 1), '') <> 'in_progress'") if _has_table(conn, "finding_events") else "0"
    # a contract question with a filing window of its own (a routine-rate review, a clinician's rate gap: _automatic_open)
    for fid, cents, ad, ld, r, b, st in conn.execute(
            f"""SELECT finding_id, COALESCE(shortfall_cents, 0), appeal_deadline, {legal}, {rule}, {basis}, status FROM findings
                WHERE COALESCE(stale, 0) = 0 AND (status = 'open' OR (status = 'in_progress' AND {handed}))
                  AND work_state = 'work_now'
                  AND (category IN ('denial','bundling','downcoding','underpayment') OR signal IN ({ema_only})
                       OR (category = 'contract' AND appeal_deadline IS NOT NULL))
                  AND COALESCE(appeal_deadline, {legal}) IS NOT NULL"""):
        last = max(str(x)[:10] for x in (ad, ld) if x)
        if last >= today:
            continue
        # a handed-on Started kept as a person's (rule person_started with no person's status line) is nobody's work either
        if not (_automatic_open({"state_rule": r, "state_basis": b, "appeal_deadline": ad}) or (st == "in_progress" and r == "person_started")):
            continue
        if last < cut:
            offs.append((fid, cents, fid))
        else:
            within += 1
    return _result("past_window", offs, info={"grace_days": grace, "past_last_window_in_grace": within})


def check_deadline_basis(conn: sqlite3.Connection, today: str) -> dict:
    cols = _findings_ok(conn)
    if "work_state" not in cols:
        return _skip("deadline_basis", "the store keeps no states yet")
    basis = "deadline_basis" if "deadline_basis" in cols else "NULL"
    rows = conn.execute(f"""SELECT finding_id, COALESCE(shortfall_cents, 0), signal FROM findings
                            WHERE COALESCE(stale, 0) = 0 AND status IN ('open','in_progress','appealed') AND work_state = 'work_now'
                              AND category IN ('denial','bundling','downcoding','underpayment')
                              AND (appeal_deadline IS NULL OR {basis} IS NULL OR {basis} = '')""").fetchall()
    by_signal = Counter(s for _f, _c, s in rows)
    return _result("deadline_basis", [(f, c, f) for f, c, _s in rows], info={"by_signal": dict(by_signal.most_common(15))})


# The pairs a page shows as a count beside the list it opens. A pair is (name, count SQL -> (n, cents), list SQL -> rows of
# (finding_id, cents)), both over findings. The hook-in agent and the pages' owners add their own with register_pair.
COUNT_PAIRS: list[tuple[str, str, str]] = [
    ("work_now", "SELECT COUNT(*), COALESCE(SUM(shortfall_cents), 0) FROM findings WHERE COALESCE(stale,0)=0 AND work_state='work_now'",
     "SELECT finding_id, COALESCE(shortfall_cents, 0) FROM findings WHERE COALESCE(stale,0)=0 AND work_state='work_now'"),
    ("waiting", "SELECT COUNT(*), COALESCE(SUM(shortfall_cents), 0) FROM findings WHERE COALESCE(stale,0)=0 AND work_state='waiting'",
     "SELECT finding_id, COALESCE(shortfall_cents, 0) FROM findings WHERE COALESCE(stale,0)=0 AND work_state='waiting'"),
]
_EXTRA_PAIRS: list[tuple[str, Callable, Callable]] = []


def register_pair(name: str, count_fn: Callable[[sqlite3.Connection, str], tuple], list_fn: Callable[[sqlite3.Connection, str], list]) -> None:
    """Add a page's count and the list it opens to the counts_lists check: count_fn(conn, today) -> (n, cents) and
    list_fn(conn, today) -> [(finding_id, cents), ...]."""
    _EXTRA_PAIRS[:] = [p for p in _EXTRA_PAIRS if p[0] != name] + [(name, count_fn, list_fn)]


def _hidden_after_save(conn: sqlite3.Connection, run_id: str) -> dict[tuple, tuple[int, int]]:
    """The items the run's hide pass let go after its save (a hide rule's line in their history from the moment the save
    finished, still let go): {(category, the status the snapshot saw): (items, cents)}. Each item once, by its first such
    line. Empty without the history or the run's row."""
    if not (_has_table(conn, "finding_events") and _has_table(conn, "detection_runs")):
        return {}
    row = conn.execute("SELECT finished_at FROM detection_runs WHERE run_id = ?", (run_id,)).fetchone()
    if not row or not row[0]:
        return {}
    from .actions import HIDE_ACTOR
    out: dict[tuple, tuple[int, int]] = {}
    for cat, was, cents in conn.execute(
            """SELECT f.category, e.from_status, COALESCE(f.shortfall_cents, 0)
               FROM finding_events e JOIN findings f ON f.finding_id = e.finding_id
               WHERE e.id IN (SELECT MIN(id) FROM finding_events WHERE kind = 'hidden' AND actor = ? AND at >= ? GROUP BY finding_id)
                 AND COALESCE(f.stale, 0) = 0 AND f.status = 'dismissed'""", (HIDE_ACTOR, row[0])):
        k = (cat, was or "open")
        n, c = out.get(k, (0, 0))
        out[k] = (n + 1, c + int(cents or 0))
    return out


def check_counts_lists(conn: sqlite3.Connection, today: str, run_id: str | None = None) -> dict:
    if "work_state" not in _findings_ok(conn):
        return _skip("counts_lists", "the store keeps no states yet")
    offs, pairs = [], []
    for name, csql, lsql in COUNT_PAIRS:
        n, cents = conn.execute(csql).fetchone()
        rows = conn.execute(lsql).fetchall()
        pairs.append((name, (n, cents), rows))
    for name, cf, lf in _EXTRA_PAIRS:
        try:
            pairs.append((name, tuple(cf(conn, today)), list(lf(conn, today))))
        except Exception as exc:       # noqa: BLE001  (a page's own function failing is that pair's failure)
            offs.append((f"{name}:error", 0, None))
            pairs.append((name + ":error", (0, 0), [("", type(exc).__name__)]))
    shown = {}
    for name, (n, cents), rows in pairs:
        ln, lc = len(rows), sum(int(c or 0) for _f, c in rows if isinstance(c, (int, float)))
        shown[name] = {"count": n, "cents": cents, "list": ln, "list_cents": lc}
        if n != ln or (cents or 0) != lc:
            offs.append((name, abs((cents or 0) - lc), None))
    # the Progress page's counts for this run (detection's progress_snapshots) against the items themselves
    if run_id and _has_table(conn, "progress_snapshots"):
        snap = {(c, s): (n, cents) for c, s, n, cents in conn.execute(
            "SELECT category, status, n, cents FROM progress_snapshots WHERE run_id = ?", (run_id,))}
        if snap:
            now = {(c, s): (n, cents) for c, s, n, cents in conn.execute(
                """SELECT category, status, COUNT(*), COALESCE(SUM(shortfall_cents), 0) FROM findings
                   WHERE COALESCE(stale, 0) = 0 GROUP BY category, status""")}
            # what the run's own hide pass let go after the save took the snapshot (actions.apply_hide_rules: the owner's rule
            # for a code from every payer lets go new items most weeks) is counted where the snapshot saw it: the swing alarm
            # counts those as changes after the run, as a person's, so the snapshot stays as the save took it
            for (cat, was), (n, cents) in _hidden_after_save(conn, run_id).items():
                for key, sign in (((cat, "dismissed"), -1), ((cat, was), 1)):
                    got = now.get(key, (0, 0))
                    now[key] = (got[0] + sign * n, got[1] + sign * cents)
                    if now[key] == (0, 0):
                        del now[key]
            for k in set(snap) | set(now):
                if snap.get(k, (0, 0)) != now.get(k, (0, 0)):
                    offs.append((f"progress:{k[0]}:{k[1]}", abs(snap.get(k, (0, 0))[1] - now.get(k, (0, 0))[1]), None))
    return _result("counts_lists", offs, info={"pairs": shown}, examples=[])


def check_feed_835(conn: sqlite3.Connection, today: str) -> dict:
    if not _has_table(conn, "transactions"):
        return _skip("feed_835", "no remittances yet")
    newest = conn.execute("SELECT MAX(payment_date) FROM transactions WHERE COALESCE(superseded, 0) = 0").fetchone()[0]
    if not newest:
        return _skip("feed_835", "no remittances yet")
    age = _days(newest, today) or 0
    days = _int_setting("REMITWATCH_STALE_DAYS", STALE_835_DAYS)
    st = "ok" if age <= max(days, 0) else "fail"
    return _result("feed_835", [] if st == "ok" else [("835", 0, None)], status=st, info={"newest": newest, "days": age},
                   text=f"The newest remittance is from {newest} ({age} days ago)")


def check_feed_ema(conn: sqlite3.Connection, today: str) -> dict:
    if not _has_table(conn, "ema_report_files") or not conn.execute("SELECT 1 FROM ema_report_files LIMIT 1").fetchone():
        return _skip("feed_ema", "no EMA report on file yet")
    try:
        from .ema_checks import freshness
        fr = freshness(conn, today)
    except Exception as exc:       # noqa: BLE001  (the reports' module failing is a finding of its own)
        return _skip("feed_ema", f"freshness could not be read ({type(exc).__name__})")
    offs = []
    if fr.get("production_days") is not None and fr["production_days"] > STALE_PRODUCTION_DAYS:
        offs.append(("production", 0, None))
    if fr.get("ar_days") is not None and fr["ar_days"] > STALE_AR_DAYS:
        offs.append(("ar", 0, None))
    return _result("feed_ema", offs, info={k: fr.get(k) for k in ("production_as_of", "production_days", "ar_as_of", "ar_days")},
                   text=f"Production as of {fr.get('production_as_of') or 'never'}, A/R as of {fr.get('ar_as_of') or 'never'}")


ITEM_CHECKS: dict[str, Callable] = {
    "state_valid": check_state_valid, "followup_date": check_followup_date, "open_and_closed": check_open_and_closed,
    "closure_proof": check_closure_proof, "facility_twin": check_facility_twin, "precision_guard": check_precision_guard,
    "past_window": check_past_window, "deadline_basis": check_deadline_basis, "feed_835": check_feed_835,
    "feed_ema": check_feed_ema,
}


def run_checks(conn: sqlite3.Connection, *, today: Any = None, run_id: str | None = None, only: Iterable[str] | None = None) -> list[dict]:
    """The item checks on the saved findings, with no side effects (vanished needs begin_detection's snapshot; the money
    checks need the ledger: check_ledger). A check that fails to run is reported as failed with its error, never
    swallowed."""
    t = today_of(today)
    out = []
    for cid, fn in list(ITEM_CHECKS.items()) + [("counts_lists", lambda c, d: check_counts_lists(c, d, run_id))]:
        if only is not None and cid not in set(only):
            continue
        try:
            out.append(fn(conn, t))
        except Exception as exc:       # noqa: BLE001  (a check that cannot run is a failed check, with its error)
            _caught(exc, cid)
            out.append(_check_error(cid, exc))
    return out


def _check_error(cid: str, exc: BaseException) -> dict:
    r = _result(cid, [("error", 0, None)], info={"error": f"{type(exc).__name__}: {str(exc)[:160]}"},
                text=f"{CHECKS[cid][3]}: the check could not run ({type(exc).__name__})")
    r["status"] = "error"
    return r


def _title_in(title: str) -> str:
    """A check's title inside a sentence: its first word in lower case when it is an ordinary word ("Every ...", "The
    ..."), never a name ("EMA's reports ..."), and nothing else changed ("money posted in EMA", not "ema")."""
    t = str(title or "")
    return t[:1].lower() + t[1:] if t[1:2].islower() else t


# ---------------------------------------------------------------------------------------------- the run: before and after
SNAPSHOT = "sc_before"
# what a person (or a hide rule a person made) records in an item's history: put back on a held worklist (an Undo of a
# person's status change, actions.UNDO, puts back what the item had before that change)
PERSON_KINDS = ("manual", "hidden", "unhidden", "undo")
ROW_COLS = ("finding_id", "signal", "category", "status", "work_state", "follow_up_on", "line_key", "claim_key",
            "patient_control_number", "service_date", "procedure_code", "shortfall_cents", "payer_group", "auto_note",
            "transaction_key", "payment_date", "stale", "evidence", "hint", "appeal_deadline", "recovered_cents", "ema_link",
            "first_seen", "original_procedure_code", "paid_cents",     # the code billed and what was paid, as
                                                                        # detect.fold_payer_policy read them (_owner_accepted)
            "run_id",                                                   # the run that last wrote it (RELEASE_ACCEPTANCES)
            "state_rule")                                               # a person's report waits apart (_update_track)


def begin_detection(conn: sqlite3.Connection, *, run_id: str | None = None, today: Any = None) -> dict:
    """Before detection saves: a copy of the findings as people see them now (temp.sc_before, in this connection's
    temporary database), for the vanished check, the track record and safe mode, and the newest entry of the items'
    history (a status a person saves while the run runs is put back on a held worklist). Cheap: one table copy."""
    ensure_tables(conn)
    conn.execute(f"DROP TABLE IF EXISTS temp.{SNAPSHOT}")
    n = 0
    if _has_table(conn, "findings"):
        conn.execute(f"CREATE TEMP TABLE {SNAPSHOT} AS SELECT * FROM main.findings")
        n = conn.execute(f"SELECT COUNT(*) FROM temp.{SNAPSHOT}").fetchone()[0]
    events_max = None
    if _has_table(conn, "finding_events"):
        events_max = int(conn.execute("SELECT COALESCE(MAX(id), 0) FROM finding_events").fetchone()[0] or 0)
    return {"run_id": run_id, "today": today_of(today), "before": n, "at": now_of(), "t0": time.time(),
            "events_max": events_max}


def _rows_of(conn: sqlite3.Connection, table: str, schema: str = "main") -> dict[str, dict]:
    cols = set(_cols(conn, table, schema))
    if not cols:
        return {}
    sel = ", ".join(c if c in cols else f"NULL AS {c}" for c in ROW_COLS)
    cur = conn.execute(f"SELECT {sel} FROM {schema}.{table}")
    names = [d[0] for d in cur.description]
    return {r[0]: dict(zip(names, r)) for r in cur.fetchall()}


def _before_rows(conn: sqlite3.Connection) -> dict[str, dict]:
    if not _has_table(conn, SNAPSHOT, "temp"):
        return {}
    return _rows_of(conn, SNAPSHOT, "temp")


def _after_rows(conn: sqlite3.Connection) -> dict[str, dict]:
    return _rows_of(conn, "findings")


def _is_listed(r: dict, states_kept: bool) -> bool:
    """On a list people work from: not stale, open, and Work now or Waiting (an open money item where the store keeps no
    states yet). An open item with no state in a store that keeps them is listed: every list reads a missing state as
    Work now or Waiting (api._STATE_GUESS), so people see it."""
    if r.get("stale") or r.get("status") not in OPEN_STATUSES:
        return False
    if not states_kept:
        return r.get("status") == "open" and r.get("category") in MONEY
    return r.get("work_state") in LISTED or r.get("work_state") is None


def check_vanished(conn: sqlite3.Connection, before: dict[str, dict], after: dict[str, dict], *,
                   facts: dict[str, str] | None = None, delivered_again: Any = None, retired: Any = None) -> dict:
    """Open items people were shown as work (Work now or Waiting) before the run that the run no longer has, or keeps only
    as a stale row (an item a person worked that no rule produces any more: it is on no list), with no route out: a
    person's own decision on it while the run ran; an item THIS run made for the same line, claim and code, or service (an
    old item left on the line, such as one a person let go long ago, carries nothing on); for an item about a whole claim
    (no answer, rejected, never sent), an item this run made for its bill and day or an 835 answer on its bill since it
    was raised; a fold into another item; its remittance superseded; or new facts on its own claim since the run before
    (`facts`: the fingerprints that run stored, selfcheck_facts: the 835 answers on its bill, EMA's lines and newest A/R
    rows for its EMA claim number), as the rules' answer may then rightly change; or its line is a copy of an answer the
    payer delivered again the same day (`delivered_again`: the lines the detector passed by, detect._answer_copies), whose
    one item the other delivery keeps; or detection stopped raising it on purpose and counts its dollars elsewhere
    (`retired`: {finding id: the counter}, Detector.retired: a second payer's share past its limit and a month's grace,
    snb_past_limit; a claim no source can show the answer to, the unseen count). That route is only for an item nobody
    worked: one a person worked is kept as a stale row, and a dropped rule keeps people's work on the list."""
    if not before:
        return _skip("vanished", "no items before this run")
    again = {str(x) for x in (delivered_again or ()) if x}
    gone_by_rule = {str(k): str(v) for k, v in dict(retired or {}).items() if k and v}
    states_kept = any(r.get("work_state") for r in before.values())
    new_rows = [r for f, r in after.items() if f not in before and not r.get("stale")]
    lines = {r["line_key"] for r in new_rows if r.get("line_key")}
    own_lines = set(lines)
    for r in new_rows:                  # a routine-rate pattern this run made lists the lines it groups (evidence line_keys)
        if not r.get("line_key") and r.get("evidence") and "line_keys" in str(r["evidence"]):
            lines.update(str(x) for x in (_ev(r["evidence"]).get("line_keys") or []) if x)
    for f, r in after.items():          # ... and an older pattern this run gave more lines (a reopened continuation takes back
        b = before.get(f)               # the lines a later one held): its lines grew this run
        if b is None or r.get("stale") or r.get("line_key") or not r.get("evidence") or "line_keys" not in str(r["evidence"]):
            continue
        grown = {str(x) for x in (_ev(r["evidence"]).get("line_keys") or []) if x} - \
            {str(x) for x in (_ev(b.get("evidence")).get("line_keys") or []) if x}
        lines.update(grown)
        own_lines.update(grown)
    claim_codes = {(r.get("claim_key"), r.get("procedure_code")) for r in new_rows if r.get("claim_key")}
    service = {(bill_of(r.get("patient_control_number")), str(r.get("service_date") or "")[:10], r.get("procedure_code"))
               for r in new_rows if r.get("patient_control_number")}
    bill_days = {(bill_of(r.get("patient_control_number")), str(r.get("service_date") or "")[:10])
                 for r in new_rows if r.get("patient_control_number")}
    folded: set[str] = set()
    for r in after.values():
        ev = r.get("evidence")
        if r.get("stale") or not ev or "folded" not in str(ev):
            continue
        for x in _ev(ev).get("folded") or []:
            if isinstance(x, dict) and x.get("finding_id"):
                folded.add(str(x["finding_id"]))
            elif isinstance(x, str):
                folded.add(x)
    routes: Counter = Counter()
    uroutes: Counter = Counter()        # the same routes for the items no list shows (the left_record check)
    cands: list[dict] = []
    ucands: list[dict] = []
    for fid, r in before.items():
        listed = _is_listed(r, states_kept)
        a = after.get(fid)
        if a is not None and not a.get("stale"):
            continue                            # still on record: where it went is the other checks' business
        if not listed and (a is not None or r.get("stale")):
            continue                            # not on a list, and still on record (a stale row): nothing left it
        rt = routes if listed else uroutes
        if a is not None and a.get("status") not in OPEN_STATUSES:
            rt["decided"] += 1                  # a person let it go, lost it or marked it paid while the run ran
            continue
        lk = r.get("line_key")
        b = bill_of(r.get("patient_control_number"))
        svc = str(r.get("service_date") or "")[:10]
        if lk and lk in lines:
            rt["same_line"] += 1
        elif r.get("claim_key") and (r["claim_key"], r.get("procedure_code")) in claim_codes:
            rt["same_claim_code"] += 1
        elif not lk and b and (b, svc, r.get("procedure_code")) in service:
            rt["same_service"] += 1             # a claim-level item carried on by an item for its service
        elif not lk and b and r.get("signal") in CLAIM_SIGNALS and (b, svc) in bill_days:
            rt["claim_answered"] += 1           # the claim's answer brought items of its own
        elif fid in folded:
            rt["folded"] += 1
        elif not lk and r.get("evidence") and own_lines & {str(x) for x in (_ev(r["evidence"]).get("line_keys") or []) if x}:
            rt["regrouped"] += 1                # a pattern whose lines this run lists one by one again
        elif lk and lk in again:
            rt["delivered_again"] += 1          # one answer delivered twice is one item: the other delivery keeps it (T-I3)
        elif a is None and fid in gone_by_rule:
            rt["retired:" + gone_by_rule[fid]] += 1     # retired by its rule on purpose, its dollars in that counter
        else:
            (cands if listed else ucands).append(r)
    left = _no_route(conn, cands, routes, facts)
    uleft = _no_route(conn, ucands, uroutes, facts)
    offs = [(r["finding_id"], int(r.get("shortfall_cents") or 0), r["finding_id"]) for r in left]
    by_signal = Counter(r.get("signal") for r in left)
    out = _result("vanished", offs, info={"routes": dict(routes), "by_signal": dict(by_signal.most_common(10)),
                                          "stale": sum(1 for r in left if r["finding_id"] in after)})
    uoffs = [(r["finding_id"], int(r.get("shortfall_cents") or 0), r["finding_id"]) for r in uleft]
    out["left_record"] = _result("left_record", uoffs, info={
        "routes": dict(uroutes), "by_signal": dict(Counter(r.get("signal") for r in uleft).most_common(10)),
        "by_state": dict(Counter(str(r.get("work_state") or r.get("status")) for r in uleft).most_common(10))})
    return out


def _no_route(conn: sqlite3.Connection, cands: list[dict], routes: Counter, facts: dict[str, str] | None) -> list[dict]:
    """The candidates the store's own records give no route out: not their remittance superseded, not an 835 payment EMA
    has since posted in full, not a claim answered or sent again since, not the owner's accepted pattern, not new facts on
    their own claim (`facts`). Counts the routes."""
    superseded: set[str] = set()
    tks = sorted({r.get("transaction_key") for r in cands if r.get("transaction_key")})
    if tks and _has_table(conn, "transactions"):
        for i in range(0, len(tks), 500):
            part = tks[i:i + 500]
            have = {tk: sup for tk, sup in conn.execute(f"SELECT transaction_key, COALESCE(superseded, 0) FROM transactions "
                                                        f"WHERE transaction_key IN ({','.join('?' * len(part))})", part)}
            superseded.update(tk for tk in part if have.get(tk, 1))     # gone from the store, or superseded
    posted = _posted_in_ema(conn, [r for r in cands if r.get("signal") == "REMIT_NOT_POSTED" and r.get("transaction_key")])
    claim_items = [r for r in cands if not r.get("line_key") and r.get("signal") in CLAIM_SIGNALS]
    answered = _answered_since(conn, claim_items)
    sent_again = _sent_again(conn, claim_items)
    accepted = _policy_accepts(conn)
    policy = meta_get(conn, "ema:writeoff_policy", {}) or {}
    left: list[dict] = []
    for r in cands:
        if r.get("transaction_key") and r["transaction_key"] in superseded:
            routes["superseded"] += 1
        elif r["finding_id"] in posted:
            routes["posted_in_ema"] += 1        # EMA now holds the 835's payment: C4 rightly stops listing it (Results counts it)
        elif r["finding_id"] in answered:
            routes["claim_answered"] += 1
        elif r["finding_id"] in sent_again:
            routes["sent_again"] += 1           # its bill went out again: the earlier chase waits for the new one (detect.save)
        elif (accepted or policy) and _owner_accepted(r, accepted, policy):
            routes["owner_policy"] += 1         # the owner accepted its pattern (a person's decision): it left the work
        else:
            left.append(r)
    if facts and left:
        now_fp = _facts_of(conn, left)
        kept_left = []
        for r in left:
            old, new = facts.get(r["finding_id"]), now_fp.get(r["finding_id"])
            if old and new and old != new:
                routes["facts_changed"] += 1
            else:
                kept_left.append(r)
        left = kept_left
    return left


_SUB_NO = re.compile(r"C(\d{1,3})$")


def _sent_again(conn: sqlite3.Connection, items: list[dict]) -> set[str]:
    """Items about a whole claim whose bill went out again: under a later submission number (EMA's rows with a submission
    date, an 837 or an 835 claim of the same bill), or under the same claim id (an 837 of it created, or EMA's submission
    date of it, after the send the item is about, its evidence's `sent`; for an item that names no send, on or after the
    practice's day it was first seen). Detection chases only a bill's newest submission and waits for a send's due day:
    the earlier item waits, stale, and the claim shows on the Waiting view until the new send comes due (detect.save hands
    its notes on, and lists it again with them if that send goes unanswered)."""
    from .runtime import practice_date
    out: set[str] = set()
    sources = [(t, col, extra) for t, col, extra in (("ema_rows", "claim_id", " AND COALESCE(claim_submission_date,'') != ''"),
                                                     ("claims_837", "patient_control_number", ""),
                                                     ("claims", "patient_control_number", ""))
               if _has_table(conn, t) and col in _cols(conn, t)
               and (not extra or "claim_submission_date" in _cols(conn, t))]
    resent = [(t, col, day) for t, col, day in (("claims_837", "patient_control_number", "bht_created"),
                                                ("ema_rows", "claim_id", "claim_submission_date"))
              if _has_table(conn, t) and {col, day} <= set(_cols(conn, t))]
    for r in items:
        pcn = str(r.get("patient_control_number") or "")
        b, m = bill_of(pcn), _SUB_NO.search(pcn)
        found = False
        if b and m:
            mine = int(m.group(1))
            for t, col, extra in sources:
                for (other,) in conn.execute(f"SELECT DISTINCT {col} FROM {t} WHERE {col} >= ? AND {col} < ?{extra}", (b + "C", b + "D")):
                    mo = _SUB_NO.search(str(other or ""))
                    if mo and bill_of(other) == b and int(mo.group(1)) > mine:
                        found = True
                        break
                if found:
                    break
        own = str(_ev(r.get("evidence")).get("sent") or "")[:10]
        since = practice_date(str(r.get("first_seen") or ""))
        if not found and pcn and (own or since) and resent:
            # the same claim id sent again (a rejected claim fixed and sent, or an unanswered one sent again, with no new
            # submission number): a send dated after the send the item is about (its evidence's `sent`: the newest send
            # either source showed when it was raised), whenever its 837 was read (837 files come in batches, often after
            # the run that raised the item); for an item that names no send, one dated on or after the practice's day it
            # was raised
            for t, col, day in resent:
                (newest,) = conn.execute(f"SELECT MAX({day}) FROM {t} WHERE {col} = ? AND COALESCE({day}, '') != ''", (pcn,)).fetchone()
                d = str(newest or "")[:10]
                if d and (d > own if own else d >= since):
                    found = True
                    break
        if found:
            out.add(r["finding_id"])
    return out


def _ema_checks_of(conn: sqlite3.Connection, tks: Iterable[Any]) -> dict[str, list]:
    """EMA's checks of each of these 835 payments (transaction keys), read as ema_checks.unposted_remits reads them: the
    checks matched to the payment (trace_key) and the ones C1 paired with it under another number (pair_trace).
    {transaction key: [checks, cents posted, first posting, newest posting]}; a payment no check holds is left out."""
    out: dict[str, list] = {}
    keys = sorted({str(t) for t in tks if t})
    if not keys or not _has_table(conn, "ema_checks"):
        return out
    cols = set(_cols(conn, "ema_checks"))
    if not {"trace_key", "ins_paid", "first_posted", "last_posted"} <= cols:
        return out
    pair = "pair_trace" in cols
    for i in range(0, len(keys), 400):
        part = keys[i:i + 400]
        q = ",".join("?" * len(part))
        paired = (f"""UNION ALL SELECT pair_trace AS k, ins_paid, first_posted, last_posted FROM ema_checks
                      WHERE pair_trace IN ({q}) AND COALESCE(trace_key, '') <> pair_trace""" if pair else "")
        for k, n, cents, first, last in conn.execute(
                f"""SELECT k, COUNT(*), SUM(COALESCE(ins_paid, 0)), MIN(first_posted), MAX(last_posted) FROM (
                        SELECT trace_key AS k, ins_paid, first_posted, last_posted FROM ema_checks WHERE trace_key IN ({q})
                        {paired}) GROUP BY k""", part + (part if pair else [])):
            out[str(k)] = [int(n or 0), int(cents or 0), str(first or "")[:10] or None, str(last or "")[:10] or None]
    return out


def _posted_in_ema(conn: sqlite3.Connection, items: list[dict]) -> set[str]:
    """REMIT_NOT_POSTED items whose 835 payment EMA's checks now hold in full: the checks of its trace (and the ones C1
    paired with it) hold what its claims paid (the transaction's claim_paid_total) within unposted_remits' tolerance,
    max($1, 0.5%). C4 then rightly stops listing it and Results counts the posting as money found: the work is done."""
    out: set[str] = set()
    if not items or not _has_table(conn, "transactions"):
        return out
    from .ema_checks import DIFF_MIN, DIFF_SHARE
    held = _ema_checks_of(conn, [r.get("transaction_key") for r in items])
    tks = sorted(held)
    paid: dict[str, int] = {}
    for i in range(0, len(tks), 500):
        part = tks[i:i + 500]
        paid.update({str(tk): int(c or 0) for tk, c in conn.execute(
            f"SELECT transaction_key, claim_paid_total_cents FROM transactions WHERE transaction_key IN ({','.join('?' * len(part))})",
            part)})
    for r in items:
        tk = str(r.get("transaction_key") or "")
        p = paid.get(tk)
        if tk in held and p and p > 0 and abs(p - held[tk][1]) <= max(DIFF_MIN, DIFF_SHARE * abs(p)):
            out.add(r["finding_id"])
    return out


def _owner_accepted(r: dict, accepted: set[str], policy: dict | None = None) -> bool:
    """Whether the owner accepted the item's pattern (ema_checks.set_policy) in a way that took it off the run: its
    write-off pattern ('group|code|modifier|reason'), or its payer's policy for a code it almost never pays, read exactly
    as the two steps that leave such items out read it: detect.fold_payer_policy folds a remittance line by the first
    service rarely_paid.item_codes names (the billed code of a changed one included), and ema_checks C5 drops each line of
    an EMA-only denial, so that item goes only when every one of its lines is accepted. A decision is read per period of
    the payer's rule (rarely_paid.pattern_key, the owner's decision 4) with the one made for the pair at every date, the
    newer winning (rarely_paid.decision_for). A whole-claim denial is never left out by a payer-policy decision."""
    if set(_pattern_key(r)) & accepted:
        return True
    if not policy:
        return False
    from . import rarely_paid as rp

    def accepted_at(code: str, svc: str | None) -> bool:
        d = rp.decision_for(policy, rp.pattern_key(r.get("payer_group"), code, svc))
        return bool(d) and d.get("decision") == "accept"
    try:
        codes = rp.item_codes(r)
        if not codes:
            return False
        if r.get("line_key"):
            return accepted_at(*codes[0])
        if r.get("signal") == "EMA_DENIED":
            return all(accepted_at(c, s) for c, s in codes)
    except Exception as exc:        # noqa: BLE001  (an item it cannot read keeps no route: it stays listed, never dropped)
        _caught(exc, "vanished.owner_policy")
    return False


def _answered_since(conn: sqlite3.Connection, items: list[dict]) -> set[str]:
    """Items about a whole claim whose bill has an 835 answer (not superseded) paid on or after the day they were raised: the
    practice's day of first_seen (runtime.practice_date), as _sent_again's, since an evening run's UTC stamp is the next day
    there (catch-up review F-answered)."""
    from .runtime import practice_date
    out: set[str] = set()
    if not items or not (_has_table(conn, "claims") and _has_table(conn, "transactions")):
        return out
    for r in items:
        b = bill_of(r.get("patient_control_number"))
        if not b:
            continue
        since = practice_date(str(r.get("first_seen") or ""))
        for pcn, paid_on in conn.execute("""SELECT c.patient_control_number, c.payment_date FROM claims c
                                            JOIN transactions t ON t.transaction_key = c.transaction_key
                                            WHERE c.patient_control_number >= ? AND c.patient_control_number < ?
                                              AND COALESCE(t.superseded, 0) = 0""", (b, b + "~")):
            if bill_of(pcn) == b and str(paid_on or "")[:10] >= since:
                out.add(r["finding_id"])
                break
    return out


def _facts_of(conn: sqlite3.Connection, items: list[dict]) -> dict[str, str]:
    """A fingerprint of what each item's own claim shows in the data now: the 835 answers on its bill (how many, the
    newest date, the money), and for its EMA claim number EMA's lines (count, insurer paid, balance, newest posting, status
    classes) and the newest A/R rows (claim status, balance), or with no EMA claim number EMA's lines on file for its bill,
    date and code; for an item with no bill, the remittance feed as a whole, except a routine-rate review or a repricing
    request (detect.PATTERN_SIGNALS), which lists its claims: the 835 answers on each of their bills (_pattern_bills; the
    feed as a whole made any day's remittance, about any claim, new facts on every review, so on a release's first run the
    self-check kept none of the reviews its rules no longer make, and a review a person worked was left on no list: the
    insurer map's check 4). An item about an 835 payment itself (a transaction and no line or claim: a payment EMA did not
    post, a takeback) adds EMA's checks of that payment (how many, the money posted, the first and newest posting), once any
    check holds it: EMA posting it is new facts on its subject. Two runs that see the same fingerprint saw the same facts,
    so an item that left between them left because a rule changed, not because its claim did."""
    out: dict[str, str] = {}
    if not items:
        return out
    has_835 = _has_table(conn, "claims") and _has_table(conn, "transactions")
    has_lines = _has_table(conn, "ema_lines")
    has_ar = _has_table(conn, "ema_ar")
    by_trace = _ema_checks_of(conn, [it.get("transaction_key") for it in items if _about_payment(it)])
    feed = list(conn.execute("SELECT COUNT(*), MAX(payment_date) FROM transactions WHERE COALESCE(superseded, 0) = 0")
                .fetchone()) if has_835 else None
    by_bill: dict[str, list] = {}
    by_link: dict[int, list] = {}
    by_service: dict[tuple, list | None] = {}

    def bill_facts(b: str) -> list:
        if b not in by_bill:
            mine = [(pd, paid) for pcn, pd, paid in conn.execute(
                """SELECT c.patient_control_number, c.payment_date, COALESCE(c.paid_cents, 0) FROM claims c
                   JOIN transactions t ON t.transaction_key = c.transaction_key
                   WHERE c.patient_control_number >= ? AND c.patient_control_number < ? AND COALESCE(t.superseded, 0) = 0""",
                (b, b + "~")) if bill_of(pcn) == b]
            by_bill[b] = [len(mine), max((str(pd or "") for pd, _p in mine), default=""), sum(int(p or 0) for _pd, p in mine)]
        return by_bill[b]
    for it in items:
        b = bill_of(it.get("patient_control_number"))
        if b and has_835:
            bill_facts(b)
        own = _pattern_bills(it) if not b and has_835 else None
        link = it.get("ema_link")
        try:
            link = int(link) if link is not None else None
        except (TypeError, ValueError):
            link = None
        if link is not None and link not in by_link:
            ema = ar = None
            if has_lines:
                ema = list(conn.execute("""SELECT COUNT(*), SUM(COALESCE(ins_paid, 0)), SUM(COALESCE(balance, 0)), MAX(last_posted)
                                           FROM ema_lines WHERE link = ?""", (link,)).fetchone())
                ema.append(sorted({str(s or "") for (s,) in conn.execute("SELECT status_class FROM ema_lines WHERE link = ?", (link,))}))
            if has_ar:
                ar = [list(x) for x in conn.execute("""SELECT COALESCE(claim_status, ''), SUM(COALESCE(balance_cents, 0)) FROM ema_ar
                                                       WHERE link = ? AND as_of = (SELECT MAX(as_of) FROM ema_ar WHERE link = ?)
                                                       GROUP BY 1 ORDER BY 1""", (link, link))]
            by_link[link] = [ema, ar]
        parts = [by_bill.get(b) if b else ([bill_facts(x) for x in own] if own else feed),
                 by_link.get(link) if link is not None else None]
        svc, code = str(it.get("service_date") or "")[:10], it.get("procedure_code")
        if link is None and b and has_lines and svc and code:
            # an item raised before EMA's line was on file (the item makes the next summary keep the line): the line's
            # coming is new facts on its own claim. Only a line on file is added, so an item with none keeps its fingerprint
            k = (b, svc, str(code))
            if k not in by_service:
                n, paid, bal, posted = conn.execute("""SELECT COUNT(*), SUM(COALESCE(ins_paid, 0)), SUM(COALESCE(balance, 0)),
                                                              MAX(last_posted) FROM ema_lines WHERE bill = ? AND svc = ? AND cpt = ?""",
                                                    k).fetchone()
                by_service[k] = [n, paid, bal, posted] if n else None
            if by_service[k] is not None:
                parts.append(by_service[k])
        if _about_payment(it) and str(it["transaction_key"]) in by_trace:
            parts.append(["ema_checks", *by_trace[str(it["transaction_key"])]])
        raw = json.dumps(parts, default=str)
        out[it["finding_id"]] = hashlib.sha1(raw.encode()).hexdigest()[:16]
    return out


def _is_pattern(it: dict) -> bool:
    """A routine-rate review or a repricing request (detect.PATTERN_SIGNALS): an item of many claims, with no bill of its
    own."""
    from .detect import PATTERN_SIGNALS
    return it.get("signal") in PATTERN_SIGNALS and not it.get("patient_control_number")


def _pattern_bills(it: dict) -> list[str] | None:
    """The bills of the claims a routine-rate review or a repricing request lists (its evidence's claim rows, the claim id
    first), in order: the subject of its fingerprint (_facts_of). None for any other item, or one that lists none."""
    if not _is_pattern(it):
        return None
    bills = sorted({b for row in (_ev(it.get("evidence")).get("claims") or []) if isinstance(row, list) and row
                    for b in (bill_of(row[0]),) if b})
    return bills or None


def _about_payment(it: dict) -> bool:
    """An item about an 835 payment itself (its transaction, and no line or claim of it): REMIT_NOT_POSTED, TAKEBACK."""
    return bool(it.get("transaction_key")) and not it.get("line_key") and not it.get("claim_key")


def _input_position(conn: sqlite3.Connection) -> list:
    """How much source data the store has read: the 835 transactions (count, newest row), the 835 files and EMA's report
    files applied (count, newest). New facts on a claim can only come with a file read: when this has not moved, a
    fingerprint that changed is RemitWatch's own summaries changing (a refresh, a rebuild, a release), not new input."""
    pos: list = []
    for sql in ("SELECT COUNT(*), MAX(rowid) FROM transactions", "SELECT COUNT(*), MAX(ingested_at) FROM files",
                "SELECT COUNT(*), MAX(applied_at) FROM ema_report_files WHERE applied_at IS NOT NULL"):
        try:
            pos.append(list(conn.execute(sql).fetchone()))
        except sqlite3.Error as exc:    # a store without that table (an old copy, a test's): nothing read of that kind
            _caught(exc, "input_position")
            pos.append(None)
    return pos


def _stored_facts(conn: sqlite3.Connection, before: dict[str, dict] | None = None) -> dict[str, str]:
    """The fingerprints the run before stored, when this build makes them the same way and a source file was read since
    (else none: never compared, so no departure is excused as new facts). When only the part of an item about a payment
    was made another way (FACTS_PAYMENT_VERSION), only those items' fingerprints are left out (`before`: the items as the
    run found them, which tells which are about a payment)."""
    if meta_get(conn, K_FACTS_VERSION) != FACTS_VERSION:
        return {}
    if meta_get(conn, K_FACTS_INPUT) == _input_position(conn):
        return {}                       # nothing read since the run before: no claim has new facts
    try:
        facts = {f: fp for f, fp in conn.execute("SELECT finding_id, fp FROM selfcheck_facts")}
    except sqlite3.Error as exc:
        _caught(exc, "facts")
        return {}
    if facts and meta_get(conn, K_FACTS_PAYMENT) != FACTS_PAYMENT_VERSION:
        # made before this build's payment part: an item about a payment is not compared (kept once if it left on new
        # facts alone), every other item's fingerprint is made the same way and still is
        facts = {f: fp for f, fp in facts.items() if f in (before or {}) and not _about_payment(before[f])}
    if facts and meta_get(conn, K_FACTS_PATTERN) != FACTS_PATTERN_VERSION:
        # made before this build's pattern part: a review or request is not compared (kept once if it left on new facts
        # alone: on the insurer map's first run, the release's reviews its rules no longer make, decision 8)
        facts = {f: fp for f, fp in facts.items() if f in (before or {}) and not _is_pattern(before[f])}
    return facts


def _save_facts(conn: sqlite3.Connection) -> int:
    """The fingerprints of the items on record now, listed or not (the next run's vanished and left_record checks compare
    against them), and the source data read so far."""
    rows = _after_rows(conn)
    fps = _facts_of(conn, [r for r in rows.values() if not r.get("stale")])
    conn.execute("DELETE FROM selfcheck_facts")
    conn.executemany("INSERT OR REPLACE INTO selfcheck_facts (finding_id, fp) VALUES (?, ?)", list(fps.items()))
    meta_set(conn, K_FACTS_VERSION, FACTS_VERSION)
    meta_set(conn, K_FACTS_PAYMENT, FACTS_PAYMENT_VERSION)
    meta_set(conn, K_FACTS_PATTERN, FACTS_PATTERN_VERSION)
    meta_set(conn, K_FACTS_INPUT, _input_position(conn))
    return len(fps)


def _add_facts(conn: sqlite3.Connection, items: list[dict]) -> int:
    """The fingerprints of the new items a held run still lists (safe mode never hides new work), made from the data they
    were found on, beside the last good run's, whose input position stays. None when the stored ones are of another build
    (the next good run saves them all)."""
    if not items or meta_get(conn, K_FACTS_VERSION) != FACTS_VERSION:
        return 0
    fps = _facts_of(conn, items)
    conn.executemany("INSERT OR REPLACE INTO selfcheck_facts (finding_id, fp) VALUES (?, ?)", list(fps.items()))
    return len(fps)


def _stored_results(conn: sqlite3.Connection) -> list[dict]:
    """The checks other steps ran and kept in meta: the money checks (check_ledger, while the store's EMA summaries are of
    the ledger revision they were measured on), posted money (check_posted: the ledger's own history, current whenever it
    ran) and the dashboard copy's check (check_serving, of the last copy built: the serverless run keeps it in the copy's
    mark and folds it into meta before its checks, cloud.fold_serving_check; a server has no copy, and the move from
    Vercel leaves it behind, cli.cmd_import_cloud). A check that could not run is said as one ('error')."""
    out = []
    money = meta_get(conn, K_MONEY, {}) or {}
    current = money.get("ledger_seq") is None or str(money.get("ledger_seq")) == str(meta_get(conn, "ema:ledger_seq"))
    for m in (money.get("checks") or []):
        if isinstance(m, dict) and m.get("id") in CHECKS and m.get("id") != "posted_money":
            r = dict(m, keys=[tuple(k) for k in m.get("keys") or []])
            if not current:
                r.update(status="skip", text=f"{CHECKS[r['id']][3]}: measured on an earlier ledger revision; checked again "
                                             "when the ledger is next open")
            out.append(r)
    posted = (meta_get(conn, K_POSTED, {}) or {}).get("check")
    if isinstance(posted, dict) and posted.get("id") == "posted_money":
        out.append(dict(posted, keys=[tuple(k) for k in posted.get("keys") or []]))
    sv = meta_get(conn, "selfcheck:serving")
    if isinstance(sv, dict) and sv.get("status") in ("ok", "fail"):
        n = int(sv.get("n") or 0)
        r = _result("serving_copy", [(f"copy:{i}", 0, None) for i in range(n)], status=sv["status"], text=sv.get("text"),
                    examples=[], info={"at": sv.get("at"), "data_rev": sv.get("data_rev")})
        r["cents"] = int(sv.get("cents") or 0)          # the dollars the copy and the store differ by, as the check measured
        out.append(r)
    elif isinstance(sv, dict) and sv.get("status") == "error":
        # the copy's check raised: a guard that is off, said every run until a copy is checked again (CHECK_FAILED)
        err = str(sv.get("error") or "an error")[:60]
        r = _result("serving_copy", [("error", 0, None)], info={"error": err, "at": sv.get("at")},
                    text=f"{CHECKS['serving_copy'][3]}: the check could not run ({err})", examples=[])
        r["status"] = "error"
        out.append(r)
    return out


def _baseline(conn: sqlite3.Connection) -> dict[str, dict[str, int]]:
    """The offenders each check already had, with their cents (_new_keys compares a run's offenders with them). Accepting
    posted money moved the cell's mark to what the ledger held (accept_findings), so its gap starts again from 0 there: a
    later fall in that cell is new money gone, whatever was accepted (the accepted cents stay in the table, on record)."""
    out: dict[str, dict[str, int]] = defaultdict(dict)
    for cid, key, cents, by in conn.execute("SELECT check_id, key, cents, accepted_by FROM selfcheck_baseline"):
        out[cid][key] = 0 if cid == "posted_money" and by is not None else int(cents or 0)
    return out


def _accepted(conn: sqlite3.Connection) -> dict[str, set[str]]:
    """The offenders a person accepted (accept_findings), by check."""
    out: dict[str, set[str]] = defaultdict(set)
    for cid, key in conn.execute("SELECT check_id, key FROM selfcheck_baseline WHERE accepted_by IS NOT NULL"):
        out[cid].add(key)
    return out


def _set_baseline(conn: sqlite3.Connection, results: list[dict], at: str) -> None:
    """This run's offenders of each critical check that holds become the baseline the next run is compared with (a
    person's acceptances stay). The vanished check keeps no baseline of its own: an item stays kept until accepted."""
    for r in results:
        if r["severity"] != "critical" or r["status"] not in ("ok", "fail") or r.get("contain") == "keep":
            continue
        conn.execute("DELETE FROM selfcheck_baseline WHERE check_id = ? AND accepted_by IS NULL", (r["id"],))
        conn.executemany("INSERT OR IGNORE INTO selfcheck_baseline (check_id, key, cents, since, accepted_by) VALUES (?,?,?,?,?)",
                         [(r["id"], k, c, at, None) for k, c in r["keys"]])


MONEY_CHECKS = ("money_conservation", "ledger_store", "posted_money")
# a held run still lists the new items to work it found, up to this many or this share of the items listed before it
# (more is a flood: held with the run until it is released or a person looks)
NEW_WORK_FLOOD = (20, 0.10)
# The checks about the data a run read (the posting ledger, EMA's reports and the store's copy of them), not about what
# the run decided: when one of them holds a run, the run's new items rest on data that check distrusts (the hook's fault
# run: 2% of the ledger's rows gone, and 33 new items listed from what was left), so they are held with the run, counted
# on the banner with their dollars, and listed by the next run that passes. A check of the remittances themselves belongs
# here too when one is added.
INPUT_CHECKS = MONEY_CHECKS


def _new_keys(r: dict, base: dict[str, dict[str, int]]) -> list[tuple[str, int]]:
    """Offenders the baseline does not have; for a money check also a known cell whose gap grew by more than $1."""
    known = base.get(r["id"], {})
    out = []
    for k, c in r["keys"]:
        if k not in known or (r["id"] in MONEY_CHECKS and int(c or 0) > known[k] + 100):
            out.append((k, c))
    return out


def _save_offenders(conn: sqlite3.Connection, results: list[dict], rid: str) -> None:
    """Every offender of each failing critical check of this run (not only the 20 examples): what a person accepts, and
    what the Data tab lists (offenders)."""
    conn.execute("DELETE FROM selfcheck_offenders")
    rows = [(r["id"], str(k), int(c or 0), rid) for r in results if r["severity"] == "critical" and r["status"] == "fail"
            for k, c in r["keys"]]
    conn.executemany("INSERT OR REPLACE INTO selfcheck_offenders (check_id, key, cents, run_id) VALUES (?,?,?,?)", rows)
    meta_set(conn, "selfcheck:offenders_run", rid)


def offenders(conn: sqlite3.Connection, check_id: str, *, limit: int = 5000) -> list[dict]:
    """The latest run's offenders of one critical check, largest first (the Data tab's list behind a failing check, and
    what accept_findings accepts): [{'key', 'cents', 'run_id', 'accepted'}]."""
    ensure_tables(conn)
    acc = _accepted(conn).get(check_id, set())
    if check_id == "posted_money" and acc:
        # accepting posted money moved the cell's mark (accept_findings): a cell a later run lists again fell again, and
        # that fall is accepted only once a person accepts what that run found
        shown = meta_get(conn, "selfcheck:offenders_run")
        if not any(isinstance(h, dict) and h.get("run_id") == shown and "posted_money" in (h.get("checks") or {})
                   for h in meta_get(conn, K_ACCEPTED, []) or []):
            acc = set()
    return [{"key": k, "cents": c, "run_id": rid, "accepted": k in acc} for k, c, rid in conn.execute(
        "SELECT key, cents, run_id FROM selfcheck_offenders WHERE check_id = ? ORDER BY cents DESC, key LIMIT ?", (check_id, limit))]


def _pack(rows: list) -> list[bytes]:
    raw = json.dumps(rows, default=str).encode()
    blob = zlib.compress(raw, 6)
    return [blob[i:i + (4 << 20)] for i in range(0, len(blob), 4 << 20)] or [b""]


def _unpack(parts: list[bytes]) -> list:
    if not parts:
        return []
    return json.loads(zlib.decompress(b"".join(parts)).decode())


def _new_work(conn: sqlite3.Connection, run_id: str, results: list[dict], before: dict[str, dict],
              after: dict[str, dict], hold_ids: Iterable[str] | None = None) -> tuple[list[str], list[str], str | None]:
    """The run's new items to work that a held worklist must still show: not on the worklist before, open and listed, no
    status of their own from this run (an item that inherits a person's work or closes at once is the run's to hold), named
    by no failing critical check, and on no line (or claim-level service) an item of the held worklist already covers.
    Returns (the ids it lists, the ids held back with the run, why they are held): 'input' when a check that holds the run
    is about the data the run read (INPUT_CHECKS: the new items rest on it), 'flood' when they are more than
    NEW_WORK_FLOOD allows, None when every one is listed."""
    blocked = {str(k) for r in results if r["severity"] == "critical" and r["status"] == "fail" for k, _c in r.get("keys") or []}
    touched = {f for (f,) in conn.execute("SELECT DISTINCT finding_id FROM finding_events WHERE run_id = ?", (run_id,))} \
        if _has_table(conn, "finding_events") else set()
    lines = {r["line_key"] for r in before.values() if r.get("line_key")}
    services = {(bill_of(r.get("patient_control_number")), str(r.get("service_date") or "")[:10], r.get("procedure_code"))
                for r in before.values()}
    states_kept = any(r.get("work_state") for r in after.values())
    out = []
    for fid, r in after.items():
        if fid in before or fid in blocked or fid in touched or r.get("status") != "open" or not _is_listed(r, states_kept):
            continue
        if r.get("line_key"):
            if r["line_key"] in lines:
                continue
        elif (bill_of(r.get("patient_control_number")), str(r.get("service_date") or "")[:10], r.get("procedure_code")) in services:
            continue
        out.append(fid)
    listed_before = sum(1 for r in before.values() if _is_listed(r, states_kept))
    if out and any(c in INPUT_CHECKS for c in (hold_ids or ())):
        return [], out, "input"     # found on data a failing check distrusts: held with the run until one passes
    if len(out) > NEW_WORK_FLOOD[0] and len(out) > NEW_WORK_FLOOD[1] * listed_before:
        return [], out, "flood"     # more new work than one run brings: a held run holds it too (the swing guard's to judge)
    return out, [], None


def _reapply_person_changes(conn: sqlite3.Connection, since_id: int | None) -> int:
    """Put back on the restored worklist every status a person saved while the run ran (remitwatch.actions.apply_status:
    the same columns, from the history entry it wrote), and every item a hide rule a person made let go or brought back:
    those history entries belong to no run, so the item must say what its history says. A status change the person undid
    while the run ran is no longer 'manual' (actions.UNDONE), and an Undo puts back what its line keeps (what the item had
    before the change: actions.undo_change), whenever the change was made. Returns the changes put back."""
    if since_id is None or not _has_table(conn, "finding_events"):
        return 0
    from .actions import UNDO, UNDO_COLUMN
    from .runtime import practice_date
    cols = set(_cols(conn, "findings"))
    undo = UNDO_COLUMN if UNDO_COLUMN in _cols(conn, "finding_events") else "NULL"
    n = 0
    marks = ",".join("?" * len(PERSON_KINDS))
    for fid, at, kind, to, amount, note, kept in conn.execute(
            f"""SELECT finding_id, at, kind, to_status, amount_cents, note, {undo} FROM finding_events WHERE id > ? AND kind IN ({marks})
                ORDER BY id""", (since_id, *PERSON_KINDS)).fetchall():
        sets, args = [], []
        if kind == UNDO:
            try:
                restored = json.loads(kept).get("restored") if kept else None
            except (ValueError, AttributeError) as exc:
                _caught(exc, "undo_line")       # a line this build did not write: nothing to put back
                restored = None
            back = {c: v for c, v in restored.items() if c in cols} if isinstance(restored, dict) else {}
            if back:
                n += conn.execute(f"UPDATE findings SET {', '.join(f'{c} = ?' for c in back)} WHERE finding_id = ?",
                                  (*back.values(), fid)).rowcount
            continue
        if kind == "manual" and to:
            sets, args = ["status = ?"], [to]
            for col, expr, vals in (("notes", "notes = COALESCE(?, notes)", [note]),
                                    ("status_changed_at", "status_changed_at = ?", [at]),
                                    ("recovered_cents", "recovered_cents = ?", [amount if to == "resolved" else None]),
                                    ("recovered_date", "recovered_date = ?", [practice_date(at) if to == "resolved" else None]),
                                    ("appealed_at", "appealed_at = CASE WHEN ? = 'appealed' AND appealed_at IS NULL THEN ? "
                                                    "ELSE appealed_at END", [to, at]),
                                    ("auto_note", "auto_note = NULL", []), ("prev_status", "prev_status = NULL", [])):
                if col in cols:
                    sets.append(expr)
                    args += vals
            n += conn.execute(f"UPDATE findings SET {', '.join(sets)} WHERE finding_id = ?", (*args, fid)).rowcount
        elif kind in ("hidden", "unhidden"):
            want, was = ("dismissed", "open") if kind == "hidden" else ("open", "dismissed")
            extra = ", status_changed_at = ?" if "status_changed_at" in cols else ""
            n += conn.execute(f"UPDATE findings SET status = ?{extra} WHERE finding_id = ? AND status = ?",
                              (want, *([at] if extra else []), fid, was)).rowcount
    return n


def _hold(conn: sqlite3.Connection, run_id: str, at: str, ctx: dict, results: list[dict], before: dict[str, dict],
          after: dict[str, dict], hold_ids: Iterable[str] | None = None) -> dict:
    """Safe mode: keep the run's items (compressed, selfcheck_held) and events, put the items back as they were before the
    run (temp.sc_before: the last good run's), add the run's new items to work that no failing check names (a hold never
    hides new work), take this run's events out of the item history (they describe changes that were held), put back every
    status a person saved while the run ran, and rebuild this run's progress counts from what people see."""
    cols = _cols(conn, "findings")
    bcols = set(_cols(conn, SNAPSHOT, "temp"))
    use = [c for c in cols if c in bcols]
    held_rows = [list(r) for r in conn.execute(f"SELECT {', '.join(cols)} FROM findings")]
    has_ev = _has_table(conn, "finding_events")
    closures = conn.execute("SELECT COUNT(*) FROM finding_events WHERE run_id = ? AND kind = 'paid_on_later_remit'",
                            (run_id,)).fetchone()[0] if has_ev else 0
    ev_cols = _cols(conn, "finding_events")
    events = [list(r) for r in conn.execute(f"SELECT {', '.join(ev_cols)} FROM finding_events WHERE run_id = ?", (run_id,))] \
        if ev_cols else []
    conn.execute("DELETE FROM selfcheck_held")
    for kind, payload in (("findings", {"cols": cols, "rows": held_rows}), ("events", {"cols": ev_cols, "rows": events})):
        for i, part in enumerate(_pack(payload)):
            conn.execute("INSERT INTO selfcheck_held (run_id, kind, part, data) VALUES (?,?,?,?)", (run_id, kind, i, part))
    new_ids, held_new, why_new = _new_work(conn, run_id, results, before, after, hold_ids)
    for tb in ("sc_new", "sc_new_rows"):
        conn.execute(f"DROP TABLE IF EXISTS temp.{tb}")
    conn.execute("CREATE TEMP TABLE sc_new (finding_id TEXT PRIMARY KEY)")
    conn.executemany("INSERT OR IGNORE INTO temp.sc_new VALUES (?)", [(f,) for f in new_ids])
    conn.execute("CREATE TEMP TABLE sc_new_rows AS SELECT * FROM main.findings WHERE finding_id IN (SELECT finding_id FROM temp.sc_new)")
    conn.execute("DELETE FROM findings")
    conn.execute(f"INSERT INTO findings ({', '.join(use)}) SELECT {', '.join(use)} FROM temp.{SNAPSHOT}")
    conn.execute(f"INSERT OR IGNORE INTO findings ({', '.join(cols)}) SELECT {', '.join(cols)} FROM temp.sc_new_rows")
    for tb in ("sc_new", "sc_new_rows"):
        conn.execute(f"DROP TABLE IF EXISTS temp.{tb}")
    _label_put_back(conn)
    unmoved = _unmove_heirs(conn, run_id)
    if ev_cols:
        conn.execute("DELETE FROM finding_events WHERE run_id = ?", (run_id,))
    person = _reapply_person_changes(conn, ctx.get("events_max"))
    if has_ev and ctx.get("events_max") is not None and "actor" in ev_cols:
        # the hide rules' entries for the run's held items (no item of the worklist carries them): kept with the held copy
        conn.execute("""DELETE FROM finding_events WHERE id > ? AND kind = 'hidden' AND actor = 'hide rule'
                        AND finding_id NOT IN (SELECT finding_id FROM findings)""", (ctx["events_max"],))
    if _has_table(conn, "progress_snapshots"):
        conn.execute("DELETE FROM progress_snapshots WHERE run_id = ?", (run_id,))
        conn.execute("""INSERT INTO progress_snapshots (run_id, at, category, status, n, cents)
                        SELECT ?, ?, category, status, COUNT(*), COALESCE(SUM(shortfall_cents), 0) FROM findings
                        WHERE COALESCE(stale, 0) = 0 GROUP BY category, status""", (run_id, at))
    cents = lambda ids: sum(int(after.get(f, {}).get("shortfall_cents") or 0) for f in ids)    # noqa: E731
    return {"held_items": len(held_rows), "held_events": len(events), "held_closures": closures,
            "kept_items": conn.execute("SELECT COUNT(*) FROM findings").fetchone()[0], "new_items": len(new_ids),
            "new_items_cents": cents(new_ids), "new_items_held": len(held_new), "new_items_held_cents": cents(held_new),
            "new_items_why": why_new, "person_changes": person, "heirs_put_back": unmoved}


def _unmove_heirs(conn: sqlite3.Connection, run_id: str) -> int:
    """A held run's items are put back under the ids they had (_hold), so what that run's save moved to their heirs comes
    back with them: the faxes, packets, history and reports (detect.Detector.save and carry_to_heirs move them before the
    self-check runs), the payer's letters tied to the item, and the older ids that pointed at the item. Else, while safe
    mode holds, the item shows no fax and no history, its appeal is not chased, and the guard against a second appeal does
    not see the first (catch-up review F-held). Only the run's own pairs (finding_heirs.run_id) whose old id is listed again
    and whose heir is in no list; the save makes each heir once, from one old id. A review the save folded into a review on
    file (the heir route) gets back the rows the save noted as moved from it, and only those (_unmove_folds). Returns the
    pairs put back."""
    folds = _unmove_folds(conn, run_id)
    if not _has_table(conn, "finding_heirs"):
        return folds
    pairs = conn.execute("""SELECT old_id, new_id FROM finding_heirs WHERE run_id = ? AND old_id <> new_id
                            AND old_id IN (SELECT finding_id FROM findings)
                            AND new_id NOT IN (SELECT finding_id FROM findings)""", (run_id,)).fetchall()
    if not pairs:
        conn.execute("DELETE FROM finding_heirs WHERE old_id = new_id OR old_id IN (SELECT finding_id FROM findings)")
        return folds
    back = {n: o for o, n in pairs}
    for table in ("faxes", "appeal_packets", "finding_events", "item_reports"):
        if _has_table(conn, table):
            conn.executemany(f"UPDATE {table} SET finding_id = ? WHERE finding_id = ?", [(o, n) for n, o in back.items()])
    if _has_table(conn, "faxes"):           # a payer's letter tied to the item (or offered to it) names it in its record
        for key, doc in conn.execute("SELECT fax_key, doc FROM faxes WHERE direction = 'in' AND doc IS NOT NULL").fetchall():
            try:
                d = json.loads(doc)
            except ValueError as exc:
                from . import runlog
                runlog.caught(exc, "selfcheck:unmove_heirs", level="warning")      # a record that does not read: left as it is
                continue
            if not isinstance(d, dict):
                continue
            changed = False
            for field in ("tied", "suggested"):
                ids = d.get(field)
                if isinstance(ids, list) and any(i in back for i in ids):
                    d[field] = list(dict.fromkeys(back.get(i, i) for i in ids))
                    changed = True
            if changed:
                conn.execute("UPDATE faxes SET doc = ? WHERE fax_key = ?", (json.dumps(d, default=str), key))
    # an older id the run pointed at the heir points at the item again; the item, listed again, is nobody's heir
    conn.executemany("UPDATE finding_heirs SET new_id = ? WHERE new_id = ? AND old_id <> ?", [(o, n, o) for n, o in back.items()])
    conn.execute("DELETE FROM finding_heirs WHERE old_id = new_id OR old_id IN (SELECT finding_id FROM findings)")
    return len(pairs) + folds


def _unmove_folds(conn: sqlite3.Connection, run_id: str) -> int:
    """The rows a held run's save moved from a review it folded into a review on file (detect.note_fold_moves noted them,
    on this connection): back to the old review, which the hold lists again, and the payer's letters that named it as they
    were. The review on file keeps its own rows: it was on the list before the run, with records of its own (the map's
    check 4). Returns the reviews put back."""
    if not _has_table(conn, "heir_fold_moves", "temp"):
        return 0
    rows = conn.execute("""SELECT tbl, rid, old_id, new_id FROM temp.heir_fold_moves WHERE run_id = ?
                           AND old_id IN (SELECT finding_id FROM main.findings)""", (run_id,)).fetchall()
    from .detect import FOLD_TABLES
    for tbl, rid, old, new in rows:
        if tbl in FOLD_TABLES and _has_table(conn, tbl):
            conn.execute(f"UPDATE main.{tbl} SET finding_id = ? WHERE rowid = ? AND finding_id = ?", (old, rid, new))
    if rows and _has_table(conn, "heir_fold_docs", "temp") and _has_table(conn, "faxes"):
        for key, doc in conn.execute("SELECT fax_key, doc FROM temp.heir_fold_docs WHERE run_id = ?", (run_id,)).fetchall():
            conn.execute("UPDATE main.faxes SET doc = ? WHERE fax_key = ?", (doc, key))
    conn.execute("DELETE FROM temp.heir_fold_moves WHERE run_id = ?", (run_id,))
    if _has_table(conn, "heir_fold_docs", "temp"):
        conn.execute("DELETE FROM temp.heir_fold_docs WHERE run_id = ?", (run_id,))
    return len({(old, new) for _t, _r, old, new in rows})


# The owner's acceptance of a release's changes, written in the code because the owner asked for it instead of pressing
# Accept on the Data tab (2026-11-28, for the 2026-11-27 release): the vanished check's items that the code before the
# release listed (last written by a run that started before `written_before`, UTC) and the release's code no longer
# produces are accepted on each host's first run after it, with who in the acceptance history, as the Data tab's Accept
# would. An item a run after the release listed, or one whose run nothing dates, is kept as usual when a later run drops it.
RELEASE_ACCEPTANCES = (
    {"id": "release-2026-11-27", "written_before": "2026-11-27T21:05:00",
     "by": "owner, in the code: the 2026-11-27 release's changes, accepted 2026-11-28"},
)
_RUN_ID_TIME = re.compile(r"run-(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})Z")


def _runs_started(conn: sqlite3.Connection, run_ids: Iterable[str]) -> dict[str, str]:
    """When each run started, UTC 'YYYY-MM-DDTHH:MM:SS': detection_runs, else the time in the run id (run-YYYYMMDDTHHMMSSZ);
    a run neither dates is left out."""
    ids = sorted({str(r) for r in run_ids if r})
    out: dict[str, str] = {}
    if ids and _has_table(conn, "detection_runs"):
        for i in range(0, len(ids), 500):
            part = ids[i:i + 500]
            for rid, st in conn.execute(f"SELECT run_id, started_at FROM detection_runs WHERE run_id IN ({','.join('?' * len(part))})",
                                        part):
                if st and re.match(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}", str(st)):
                    out[str(rid)] = str(st)[:19]
    for rid in ids:
        m = None if rid in out else _RUN_ID_TIME.match(rid)
        if m:
            out[rid] = f"{m[1]}-{m[2]}-{m[3]}T{m[4]}:{m[5]}:{m[6]}"
    return out


def _release_accept(conn: sqlite3.Connection, van: dict, before: dict[str, dict], at: str, rid: str) -> int:
    """Accept the vanished items a release acceptance covers (RELEASE_ACCEPTANCES): the accepted baseline with who, and a
    line in the acceptance history, as accept_findings writes them. Returns how many."""
    keys = [(k, c) for k, c in van.get("keys", []) if k in before]
    if not keys:
        return 0
    started = _runs_started(conn, (before[k].get("run_id") for k, _c in keys))
    done = _accepted(conn).get("vanished", set())
    total = 0
    for rel in RELEASE_ACCEPTANCES:
        take = [(k, c) for k, c in keys if k not in done
                and started.get(str(before[k].get("run_id") or ""), "9999") < rel["written_before"]]
        if not take:
            continue
        conn.executemany("INSERT OR REPLACE INTO selfcheck_baseline (check_id, key, cents, since, accepted_by) VALUES (?,?,?,?,?)",
                         [("vanished", k, c, at, rel["by"]) for k, c in take])
        hist = list(meta_get(conn, K_ACCEPTED, []) or [])[-49:]
        hist.append({"at": at, "by": rel["by"], "run_id": rid, "checks": {"vanished": len(take)}, "release": rel["id"]})
        meta_set(conn, K_ACCEPTED, hist)
        done |= {k for k, _c in take}
        total += len(take)
        _log("release_accepted", counts={"accepted": len(take), "cents": sum(int(c or 0) for _k, c in take)},
             detail={"run_id": rid})
    return total


KEPT_HINT = ("Kept by RemitWatch's self-check: the newest analysis no longer lists this item and nothing explains why "
             "(no payment, no replacement, no fold). It stays until a person checks it.")


def _label_put_back(conn: sqlite3.Connection, fids: list[str] | None = None) -> None:
    """The service label (findings.service_family, task 718) on the items the self-check puts back from the snapshot
    (_keep_vanished: the given ids; _hold: every item, None). An item put back as it was keeps its label; one saved before
    the label has none, and nothing else gives it one: a kept item is never listed by a later analysis, and a hold puts
    back the whole last good worklist on every run it holds. So it gets it here, from its own codes, as detection gives it
    to every item it lists (states.service_family). A label only: no check, state, closure or ranking reads it."""
    if "service_family" not in _cols(conn, "findings"):
        return
    from .states import service_family

    def label(cur: sqlite3.Cursor) -> None:
        names = [d[0] for d in cur.description]
        at = names.index("finding_id")
        conn.executemany("UPDATE findings SET service_family = ? WHERE finding_id = ?",
                         [(service_family(dict(zip(names, r))), r[at]) for r in cur.fetchall()])

    if fids is None:
        label(conn.execute("SELECT * FROM findings WHERE service_family IS NULL"))
        return
    for i in range(0, len(fids), 500):
        part = list(fids[i:i + 500])
        label(conn.execute(f"SELECT * FROM findings WHERE service_family IS NULL AND finding_id IN ({','.join('?' * len(part))})",
                           part))


def _keep_vanished(conn: sqlite3.Connection, fids: list[str], run_id: str, at: str, before: dict[str, dict],
                   after: dict[str, dict]) -> int:
    """Put back the items that disappeared with no reason, as they were before the run, and list again the ones detection
    kept only as stale rows (with the person's status and notes as they are now, and the state people last saw when the
    new one is not a list's), each with a note and a line in its history."""
    if not fids:
        return 0
    cols = _cols(conn, "findings")
    bcols = set(_cols(conn, SNAPSHOT, "temp"))
    use = [c for c in cols if c in bcols]
    gone = [f for f in fids if f not in after]
    for i in range(0, len(gone), 500):
        part = gone[i:i + 500]
        conn.execute(f"INSERT OR IGNORE INTO findings ({', '.join(use)}) SELECT {', '.join(use)} FROM temp.{SNAPSHOT} "
                     f"WHERE finding_id IN ({','.join('?' * len(part))})", part)
    _label_put_back(conn, gone)
    state_cols = [c for c in ("work_state", "follow_up_on", "state_basis", "appeal_block") if c in cols and c in bcols]
    for f in fids:
        if f not in after:
            continue
        sets, args = ["stale = 0"], []
        if after[f].get("work_state") not in LISTED:
            for c in state_cols:
                sets.append(f"{c} = (SELECT {c} FROM temp.{SNAPSHOT} WHERE finding_id = ?)")
                args.append(f)
        conn.execute(f"UPDATE findings SET {', '.join(sets)} WHERE finding_id = ?", (*args, f))
    if "work_state" in cols:
        # an item kept from a store that kept no states (the first wired run) has none: it gets the one every list already
        # shows for it (api._STATE_GUESS: Sent waits on the payer, anything else is Work now), so it is on Work now and the
        # next run's vanished check sees it as listed (state_valid holds too)
        for i in range(0, len(fids), 500):
            part = fids[i:i + 500]
            conn.execute(f"""UPDATE findings SET work_state = CASE WHEN status = 'appealed' THEN 'waiting' ELSE 'work_now' END
                             WHERE finding_id IN ({','.join('?' * len(part))})
                               AND (work_state IS NULL OR work_state NOT IN ('work_now', 'waiting'))""", part)
    if "hint" in cols:
        for i in range(0, len(fids), 500):
            part = fids[i:i + 500]
            conn.execute(f"UPDATE findings SET hint = ? WHERE finding_id IN ({','.join('?' * len(part))})", (KEPT_HINT, *part))
    if _has_table(conn, "finding_events"):
        conn.executemany("""INSERT INTO finding_events (finding_id, at, kind, from_status, to_status, amount_cents, actor, note, run_id)
                            VALUES (?, ?, 'kept_by_selfcheck', NULL, NULL, NULL, 'system', ?, ?)""",
                         [(f, at, "The analysis no longer listed it with no reason; kept so nothing is dropped silently", run_id)
                          for f in fids])
    return len(fids)


def after_detection(conn: sqlite3.Connection, ctx: dict | None = None, *, mode: str = "server", today: Any = None,
                    run_id: str | None = None) -> dict:
    """After detection saved (inside Detector.run, after the hide rules, before the decision log): run the checks, keep
    what disappeared with no reason (every run, the first included), decide safe mode, update the track record, the
    history, the offenders a person may accept and the facts the next run's vanished check compares against (a held run
    keeps the last good run's, adding only those of the new items it still lists). Returns
    {'held', 'first', 'failing', 'errors', 'new', 'kept', 'checks': [...summaries], 'safe_mode': {...}}."""
    ensure_tables(conn)
    ctx = ctx or {}
    t = today_of(today or ctx.get("today"))
    rid = run_id or ctx.get("run_id") or ("run-" + now_of()[:19])
    at = now_of()
    before = _before_rows(conn)
    after = _after_rows(conn)
    results = run_checks(conn, today=t, run_id=rid)
    try:
        van = check_vanished(conn, before, after, facts=_stored_facts(conn, before), delivered_again=ctx.get("delivered_again"),
                             retired=ctx.get("retired"))
        left_record = van.pop("left_record", None)
        results.append(van)
        if left_record:
            results.append(left_record)     # the items no list shows that left the record: counted, never put back
    except Exception as exc:       # noqa: BLE001
        _caught(exc, "vanished")
        results.append(_check_error("vanished", exc))
    results.extend(_stored_results(conn))
    first = conn.execute("SELECT COUNT(*) FROM selfcheck_runs").fetchone()[0] == 0
    van = next((r for r in results if r["id"] == "vanished"), None)
    if van and van["status"] == "fail":
        try:
            _release_accept(conn, van, before, at, rid)      # before the baseline is read: accepted items are not new
        except Exception as exc:       # noqa: BLE001  (the items stay kept, as without it: nothing is dropped)
            _caught(exc, "release_accept")
    base = _baseline(conn)
    new_by: dict[str, list] = {}
    hold_ids: list[str] = []
    for r in results:
        if r["severity"] != "critical" or r["status"] != "fail":
            continue
        nk = _new_keys(r, base)
        new_by[r["id"]] = nk
        r["new"] = len(nk)
        if r["contain"] == "hold" and len(nk) > r["tolerance"]:
            hold_ids.append(r["id"])
    kept = 0
    misses: dict = {}
    accepted = _accepted(conn).get("vanished", set())
    van_new = [k for k, _c in (van or {}).get("keys", []) if k not in accepted] if van and van["status"] == "fail" else []
    held_info: dict = {}
    can_hold = not first and len(before) > 0 and _has_table(conn, SNAPSHOT, "temp")
    held = bool(hold_ids) and can_hold
    track: dict = {}
    if held:
        held_info = _hold(conn, rid, at, ctx, results, before, after, hold_ids)
        _log("safe_mode", counts={"held_items": held_info.get("held_items"), "held_closures": held_info.get("held_closures"),
                                  "new_items": held_info.get("new_items"), "person_changes": held_info.get("person_changes")},
             detail={"checks": hold_ids, "run_id": rid})
    elif van_new:
        # kept on every run, the first included (keeping needs no baseline: only the hold does), until a person accepts
        kept = _keep_vanished(conn, van_new, rid, at, before, after)
        _log("kept_vanished", counts={"kept": kept}, detail={"examples": van_new[:EXAMPLES]})
    if not held:
        # this run is the last good one: its offenders are the baseline (a person's acceptances stay)
        _set_baseline(conn, results, at)
        if before:
            try:
                track = _update_track(conn, before, _after_rows(conn), t, rid)
            except Exception as exc:       # noqa: BLE001  (the track record waits for the next run; the checks stand)
                _caught(exc, "track")
        # the miss record (remitwatch.hindsight.record): the items that left the billers' list since the run before on
        # evidence dated before they were listed, and the items people closed as already worked or paid. For people to fix
        # rules: it changes no rule, state or ranking. A held run's worklist is the last good one's, so it records nothing
        try:
            from . import hindsight
            misses = hindsight.record(conn, today=t, run_id=rid, now=at)
            _log("misses", counts={"listed": misses.get("listed"), "left": misses.get("left"), "misses": misses.get("misses")},
                 detail={"by_how": misses.get("by_how"), "by_kind": misses.get("by_kind")})
        except Exception as exc:       # noqa: BLE001  (the next run compares against the list this run could not keep)
            _caught(exc, "misses")
            misses = {}
        conn.execute("DELETE FROM selfcheck_held")
        # the facts go with the worklist: the next run's vanished check compares against the facts of this run's items
        try:
            _save_facts(conn)
        except Exception as exc:       # noqa: BLE001  (without them the next run judges every departure as unexplained)
            _caught(exc, "facts")
    else:
        # A held run put back the last good run's worklist, decided on that run's facts: those facts and the input position
        # they were taken at stay as they are, or the next good run would read an answer that came before this run as old
        # and keep every item it settled. Only the new items this run still lists (found on its own data) add theirs.
        try:
            _add_facts(conn, [r for f, r in _after_rows(conn).items() if f not in before and not r.get("stale")])
        except Exception as exc:       # noqa: BLE001  (their departure is then judged as unexplained: kept, never dropped)
            _caught(exc, "facts")
    _save_offenders(conn, results, rid)
    safe = _safe_state(conn, held, hold_ids, results, rid, at, held_info, first, can_hold)
    summary = _store_results(conn, results, rid, t, mode, held, first, kept, at)
    conn.execute(f"DROP TABLE IF EXISTS temp.{SNAPSHOT}")
    conn.commit()
    _log("checks", counts={"failing": sum(1 for r in results if r["status"] == "fail"), "kept": kept, "held": int(held)},
         detail={r["id"]: r["status"] for r in results})
    return {"run_id": rid, "held": held, "first": first, "hold_checks": hold_ids, "kept": kept, "track": track,
            "misses": {k: v for k, v in (misses if not held else {}).items() if k in ("listed", "left", "misses", "by_kind")},
            "failing": [r["id"] for r in results if r["status"] == "fail"], "errors": [r["id"] for r in results if r["status"] == "error"],
            "new": {k: len(v) for k, v in new_by.items()}, "checks": summary, "safe_mode": safe,
            "seconds": round(time.time() - ctx.get("t0", time.time()), 1)}


def _new_items_sentence(held_info: dict, why: list[dict], *, long: bool) -> str:
    """What safe mode did with the held run's new items to work, with their dollars, and why (the reason is said either
    way): held with the run because a failing check distrusts the data they rest on, held as a flood, or listed because
    the failing checks are about what the run decided (its closures and states), not the data it read. '' when the run
    found none. long: the Data tab's sentence; else the banner's."""
    n, cents = int(held_info.get("new_items") or 0), int(held_info.get("new_items_cents") or 0)
    h, h_cents = int(held_info.get("new_items_held") or 0), int(held_info.get("new_items_held_cents") or 0)
    reason = held_info.get("new_items_why")
    out = ""
    if h and reason == "input":
        data = "; ".join(_title_in(r["title"]) for r in why if r["id"] in INPUT_CHECKS) or "the data the run read"
        out += (f"It held the {_n(h, 'new item')} to work ({usd(h_cents)}) the run found as well: they rest on data a failing "
                f"check distrusts ({data}), so the next run that passes lists them. " if long else
                f"It holds back the {_n(h, 'new item')} ({usd(h_cents)}) that run found: they rest on data a failing check "
                "distrusts. ")
    elif h:
        out += (f"It held the {_n(h, 'new item')} ({usd(h_cents)}) the run found as well: more than one run usually brings. "
                if long else f"It holds back the {_n(h, 'new item')} ({usd(h_cents)}) that run found: more than one run "
                "usually brings. ")
    if n:
        out += (f"It still lists the {_n(n, 'new item')} to work ({usd(cents)}) the run found: the failing "
                f"{'check is' if len(why) == 1 else 'checks are'} about what the run decided, not the data it read. " if long else
                f"It lists the {_n(n, 'new item')} ({usd(cents)}) that run found: the failing "
                f"{'check is' if len(why) == 1 else 'checks are'} about what it decided, not the data it read. ")
    return out


def _safe_state(conn, held, hold_ids, results, rid, at, held_info, first, can_hold) -> dict:
    prev = meta_get(conn, K_SAFE, {}) or {}
    if held:
        why = [r for r in results if r["id"] in hold_ids]
        n_new, n_person = int(held_info.get("new_items") or 0), int(held_info.get("person_changes") or 0)
        state = {"on": True, "since": prev.get("since") if prev.get("on") else at, "run_id": rid, "at": at,
                 "checks": [{"id": r["id"], "title": r["title"], "n": r["n"], "new": r.get("new", 0), "cents": r["cents"],
                             "examples": r["examples"][:EXAMPLES], "what_to_check": r["what_to_check"]} for r in why],
                 **held_info,
                 "text": ("RemitWatch kept the worklist as it was before this run and held the run's automatic closures, "
                          f"because {'this check' if len(why) == 1 else 'these checks'} failed: "
                          f"{'; '.join(_title_in(r['title']) for r in why)}. "
                          + _new_items_sentence(held_info, why, long=True)
                          + ("The 1 change a person saved during the run stands. " if n_person == 1 else
                             f"The {n_person:,} changes people saved during the run stand. " if n_person else "")
                          + "Nothing was lost: the new results are kept for diagnosis. The next run that passes releases it."),
                 "new_line": _new_items_sentence(held_info, why, long=False).strip(),
                 "runs_held": int(prev.get("runs_held") or 0) + 1 if prev.get("on") else 1}
    else:
        state = {"on": False, "at": at, "run_id": rid}
        if prev.get("on"):
            state["released"] = {"at": at, "run_id": rid, "since": prev.get("since"), "runs_held": prev.get("runs_held")}
        elif prev.get("released"):
            state["released"] = prev["released"]
        blocked = [r["id"] for r in results if r["severity"] == "critical" and r["status"] == "fail" and r.get("new", 0) > r["tolerance"]
                   and r["contain"] == "hold"]
        if blocked and not can_hold:
            state["not_held"] = {"checks": blocked, "why": "first run of the self-check: it sets the baseline" if first
                                 else "nothing to keep from before this run"}
    meta_set(conn, K_SAFE, state)
    return state


def _store_results(conn, results, rid, today, mode, held, first, kept, at) -> list[dict]:
    summary = []
    for r in results:
        summary.append({k: r.get(k) for k in ("id", "severity", "status", "n", "cents", "new", "title", "sentence", "text",
                                              "what_to_check", "examples", "info")})
    failing = sum(1 for r in results if r["status"] == "fail")
    critical = sum(1 for r in results if r["status"] in ("fail", "error") and r["severity"] == "critical")
    conn.execute("""INSERT OR REPLACE INTO selfcheck_runs (run_id, at, today, mode, held, first, failing, critical, checks, summary)
                    VALUES (?,?,?,?,?,?,?,?,?,?)""",
                 (rid, at, today, mode, int(held), int(first), failing, critical,
                  json.dumps({r["id"]: r["status"] for r in results}),
                  json.dumps({"kept": kept, "version": VERSION}, default=str)))
    conn.execute("DELETE FROM selfcheck_runs WHERE run_id NOT IN (SELECT run_id FROM selfcheck_runs ORDER BY at DESC LIMIT 400)")
    meta_set(conn, K_LAST, {"run_id": rid, "at": at, "today": today, "mode": mode, "held": held, "first": first, "kept": kept,
                            "version": VERSION, "checks": summary})
    hist = list(meta_get(conn, K_HISTORY, []) or [])
    hist.append({"run_id": rid, "at": at, "held": held, "checks": {r["id"]: r["status"] for r in results}})
    meta_set(conn, K_HISTORY, hist[-HISTORY_RUNS:])
    return summary


CRASHED_TITLE = "The checks after the analysis"


def crashed(conn: sqlite3.Connection, exc: BaseException, *, run_id: str | None = None, today: Any = None) -> dict:
    """after_detection itself failed (a code bug in the checks). The items detection saved stand and the next run tries
    again; what after_detection left half done is rolled back. It is said as a critical check that could not run (the
    CHECK_FAILED alert, every run until the checks run again), never silent. Only the exception's type is kept."""
    try:
        conn.rollback()
        conn.execute(f"DROP TABLE IF EXISTS temp.{SNAPSHOT}")
    except sqlite3.Error as e2:
        _caught(e2, "crashed")
    rid, at, t = run_id or ("run-" + now_of()[:19]), now_of(), today_of(today)
    what = ("Download the diagnostic bundle from the Data tab and give it to the maintainer: until the checks run again, a run "
            "that drops or closes items wrongly is not held.")
    check = {"id": "selfcheck", "severity": "critical", "status": "error", "n": None, "cents": None, "new": None,
             "title": CRASHED_TITLE, "sentence": "The checks themselves could not run after this analysis.",
             "text": f"{CRASHED_TITLE}: they could not run ({type(exc).__name__})", "what_to_check": what, "examples": [],
             "info": {"error": type(exc).__name__}}
    meta_set(conn, K_LAST, {"run_id": rid, "at": at, "today": t, "mode": None, "held": False, "first": False, "kept": 0,
                            "version": VERSION, "checks": [check], "crashed": True})
    hist = list(meta_get(conn, K_HISTORY, []) or [])
    hist.append({"run_id": rid, "at": at, "held": False, "checks": {"selfcheck": "error"}})
    meta_set(conn, K_HISTORY, hist[-HISTORY_RUNS:])
    conn.commit()
    return {"run_id": rid, "held": False, "first": False, "crashed": True, "kept": 0, "failing": [], "errors": ["selfcheck"],
            "checks": [check], "safe_mode": meta_get(conn, K_SAFE, {}) or {}}


def accept_findings(conn: sqlite3.Connection, user: str, check_ids: Iterable[str] | None = None, *,
                    run_id: str | None = None) -> dict:
    """A person accepts what the latest checks found (a business decision on the Data tab: "this change is intended", or
    "use the new results"): exactly the offenders of the run they looked at (selfcheck_offenders: every one, not only the
    20 examples) become the accepted baseline, recorded with who and when, so they no longer hold a run or keep items; an
    offender a later run finds is new again. With `run_id` (the run the page showed), an acceptance that arrives after the
    checks ran again accepts nothing and says so. Accepting posted money moves its marks to what the ledger holds now.
    Returns what was accepted."""
    ensure_tables(conn)
    ids = set(check_ids) if check_ids is not None else set(CRITICAL)
    at = now_of()
    who = str(user or "")[:80]
    latest = meta_get(conn, "selfcheck:offenders_run")
    if run_id and latest and str(run_id) != str(latest):
        return {"accepted": {}, "by": who, "at": at, "run_id": latest, "stale": True,
                "text": "The checks ran again after this page was opened: look at the new results, then accept them."}
    accepted = {}
    for cid in sorted(ids):
        rows = conn.execute("SELECT key, cents FROM selfcheck_offenders WHERE check_id = ?", (cid,)).fetchall()
        if not rows:
            continue
        conn.executemany("INSERT OR REPLACE INTO selfcheck_baseline (check_id, key, cents, since, accepted_by) VALUES (?,?,?,?,?)",
                         [(cid, k, c, at, who) for k, c in rows])
        accepted[cid] = len(rows)
        if cid == "posted_money":
            conn.executemany("""UPDATE selfcheck_posted SET high_cents = last_cents
                                WHERE svc_month || '|' || posted_month || '|' || payer_group || '|' || measure = ?""",
                             [(k,) for k, _c in rows])
    if accepted:
        hist = list(meta_get(conn, K_ACCEPTED, []) or [])[-49:]
        hist.append({"at": at, "by": who, "run_id": latest, "checks": accepted})
        meta_set(conn, K_ACCEPTED, hist)
    conn.commit()
    if accepted:
        text = ("Accepted: " + "; ".join(f"{_n(n, 'item')} of '{CHECKS[c][3] if c in CHECKS else c}'" for c, n in sorted(accepted.items()))
                + f", what run {latest} found. They no longer hold a run or stay on the worklist because of these checks.")
    else:
        # a warning check keeps no list to accept (it holds no run and keeps no item), and a check that passed has none
        text = ("Nothing was accepted: the checks named have no items to accept (a warning keeps no list: it holds no run "
                "and keeps no item on the worklist).")
    return {"accepted": accepted, "by": who, "at": at, "run_id": latest, "text": text}


def held_copy(conn: sqlite3.Connection) -> dict:
    """The items and events of the run safe mode held, for the diagnostic bundle: {'run_id', 'findings': {cols, rows},
    'events': {cols, rows}} (an empty dict when nothing is held)."""
    out: dict = {}
    if not _has_table(conn, "selfcheck_held"):
        return out
    parts: dict[tuple, list] = defaultdict(list)
    for rid, kind, _p, data in conn.execute("SELECT run_id, kind, part, data FROM selfcheck_held ORDER BY run_id, kind, part"):
        parts[(rid, kind)].append(data)
        out["run_id"] = rid
    for (_rid, kind), ps in parts.items():
        out[kind] = _unpack(ps)
    return out


def safe_mode(conn: sqlite3.Connection) -> dict:
    """The current safe-mode state ({'on': False} when the last run stood)."""
    return meta_get(conn, K_SAFE, {"on": False}) or {"on": False}


# =====================================================================================================================
# 4. The track record (from what changed between two runs)
# =====================================================================================================================
def _closure_rule(ev: Any) -> str:
    e = _ev(ev)
    ar = e.get("archive_rule") if isinstance(e.get("archive_rule"), dict) else {}
    if ar.get("action") == "close_with_proof":
        return "archive:" + str(ar.get("rule") or "rule")
    pl = e.get("paid_later") if isinstance(e.get("paid_later"), dict) else {}
    src = str(pl.get("source") or "")
    if pl.get("proof") or "Production" in src:
        return "ema:paid_in_production"
    if "EMA" in str(pl.get("trace") or "") or src:
        return "ema:shows_paid"
    if pl.get("how") and "already paid" in str(pl.get("how")):
        return "remittance:paid_before"
    return "remittance:paid_later"


def _update_track(conn: sqlite3.Connection, before: dict[str, dict], after: dict[str, dict], today: str, run_id: str) -> dict:
    """What happened to each item since the run before: waits that ended (paid, denied again, nothing came), automatic
    closures and their reopenings, items let go that were then paid, deadlines missed while Work now."""
    n: Counter = Counter()
    open_waits = {f: s for f, s in conn.execute("SELECT finding_id, started FROM selfcheck_track WHERE kind='waiting' AND ended IS NULL")}
    closures = {f: s for f, s in conn.execute("SELECT finding_id, started FROM selfcheck_track WHERE kind='closure' AND ended IS NULL")}
    for fid, a in after.items():
        b = before.get(fid)
        ws_b = (b or {}).get("work_state")
        ws_a = a.get("work_state")
        closed_a = a.get("status") == "resolved" and a.get("auto_note")
        closed_b = b is not None and b.get("status") == "resolved" and b.get("auto_note")
        # waits. A person's report "Already worked, waiting on the payer" (remitwatch.mistakes) is their wait, never
        # RemitWatch's: it is counted apart as listed by mistake (track_record), so its answer is never read as a wait paid
        reported = str(a.get("state_rule") or "").startswith("person_reported")
        if ws_a == "waiting" and fid not in open_waits and not reported:
            conn.execute("INSERT OR IGNORE INTO selfcheck_track (finding_id, kind, started, payer_group, cents, run_id) VALUES (?,?,?,?,?,?)",
                         (fid, "waiting", today, a.get("payer_group"), a.get("shortfall_cents"), run_id))
            n["wait_started"] += 1
        elif ws_a != "waiting" and fid in open_waits:
            if closed_a or ws_a == "done":
                outcome = "paid"
            elif b is not None and a.get("payment_date") and str(a.get("payment_date")) > str(b.get("payment_date") or ""):
                outcome = "denied_again"
            elif ws_a == "expired":
                outcome = "expired"
            else:
                outcome = "no_answer"
            conn.execute("UPDATE selfcheck_track SET ended=?, outcome=?, days=? WHERE finding_id=? AND kind='waiting' AND started=?",
                         (today, outcome, _days(open_waits[fid], today), fid, open_waits[fid]))
            n["wait_" + outcome] += 1
        # closures and reopenings
        if closed_a and not closed_b and fid not in closures:
            conn.execute("""INSERT OR IGNORE INTO selfcheck_track (finding_id, kind, started, payer_group, rule, cents, run_id)
                            VALUES (?,?,?,?,?,?,?)""", (fid, "closure", today, a.get("payer_group"), _closure_rule(a.get("evidence")),
                                                        a.get("recovered_cents") or a.get("shortfall_cents"), run_id))
            n["closed"] += 1
        elif closed_b and not closed_a and a.get("status") in OPEN_STATUSES:
            started = closures.get(fid)
            if started:
                conn.execute("UPDATE selfcheck_track SET ended=?, outcome='reopened', days=? WHERE finding_id=? AND kind='closure' AND started=?",
                             (today, _days(started, today), fid, started))
            else:
                conn.execute("""INSERT OR IGNORE INTO selfcheck_track (finding_id, kind, started, ended, outcome, payer_group, rule, cents, run_id)
                                VALUES (?,?,?,?,?,?,?,?,?)""", (fid, "closure", today, today, "reopened", a.get("payer_group"),
                                                                 _closure_rule(b.get("evidence")), a.get("shortfall_cents"), run_id))
            n["reopened"] += 1
        # let go, then paid
        if a.get("status") in ("dismissed", "lost") and str(a.get("hint") or "").startswith("A later payment was found") and \
                not str((b or {}).get("hint") or "").startswith("A later payment was found"):
            conn.execute("""INSERT OR IGNORE INTO selfcheck_track (finding_id, kind, started, outcome, payer_group, cents, run_id)
                            VALUES (?,?,?,?,?,?,?)""", (fid, "let_go_paid", today, a.get("status"), a.get("payer_group"),
                                                         a.get("shortfall_cents"), run_id))
            n["let_go_paid"] += 1
        # a deadline missed: expired while Work now
        if ws_b == "work_now" and ws_a == "expired":
            conn.execute("""INSERT OR IGNORE INTO selfcheck_track (finding_id, kind, started, outcome, payer_group, cents, run_id)
                            VALUES (?,?,?,?,?,?,?)""", (fid, "missed_deadline", today, "expired", a.get("payer_group"),
                                                         (b or {}).get("shortfall_cents"), run_id))
            n["missed_deadline"] += 1
    return dict(n)


def track_record(conn: sqlite3.Connection, *, today: Any = None, save: bool = True) -> dict:
    """RemitWatch's own record, from selfcheck_track: closures reopened as an error rate by rule; waits by outcome and how
    long they took, with each payer group's 90th percentile (meta selfcheck:answer_days, n >= 20); items let go then paid;
    deadlines missed, week by week. Saved in meta selfcheck:track for the panel."""
    ensure_tables(conn)
    t = today_of(today)
    by_rule: dict[str, dict] = {}
    for rule, n, reopened in conn.execute("""SELECT COALESCE(rule, 'unknown'), COUNT(*), SUM(outcome = 'reopened')
                                             FROM selfcheck_track WHERE kind = 'closure' GROUP BY 1"""):
        by_rule[rule] = {"closures": n, "reopened": reopened or 0, "rate": round((reopened or 0) / n, 4) if n else None}
    waits = Counter()
    days_by_group: dict[str, list] = defaultdict(list)
    for grp, outcome, d in conn.execute("SELECT payer_group, outcome, days FROM selfcheck_track WHERE kind='waiting' AND ended IS NOT NULL"):
        waits[outcome] += 1
        if outcome in ("paid", "denied_again") and d is not None:
            days_by_group[grp or "Unknown"].append(d)
    answer = {g: {"p90": _pct(v, 90), "p50": _pct(v, 50), "n": len(v)} for g, v in days_by_group.items()}
    open_waits = conn.execute("SELECT COUNT(*) FROM selfcheck_track WHERE kind='waiting' AND ended IS NULL").fetchone()[0]
    let_go = conn.execute("SELECT COUNT(*), COALESCE(SUM(cents), 0) FROM selfcheck_track WHERE kind='let_go_paid'").fetchone()
    weeks: dict[str, dict] = {}
    for started, kind, cents in conn.execute("""SELECT started, kind, cents FROM selfcheck_track
                                               WHERE kind IN ('missed_deadline', 'closure', 'let_go_paid') AND started >= ?""",
                                            (_add(t, -84) or "",)):
        wk = _week_of(started)
        w = weeks.setdefault(wk, {"week": wk, "missed_n": 0, "missed_cents": 0, "closed_n": 0, "let_go_paid_n": 0})
        if kind == "missed_deadline":
            w["missed_n"] += 1
            w["missed_cents"] += int(cents or 0)
        elif kind == "closure":
            w["closed_n"] += 1
        else:
            w["let_go_paid_n"] += 1
    reopened = conn.execute("""SELECT COUNT(*) FROM selfcheck_track WHERE kind='closure' AND outcome='reopened'""").fetchone()[0]
    closed = conn.execute("SELECT COUNT(*) FROM selfcheck_track WHERE kind='closure'").fetchone()[0]
    out = {"at": now_of(), "closures": closed, "reopened": reopened,
           "closure_error_rate": round(reopened / closed, 4) if closed else None, "by_rule": by_rule,
           "waits": dict(waits), "waiting_now": open_waits, "answer_days": answer,
           "let_go_paid": {"n": let_go[0], "cents": let_go[1]},
           "weeks": [weeks[k] for k in sorted(weeks)][-12:]}
    try:
        # items a person said were listed by mistake (remitwatch.mistakes): counted apart from RemitWatch's own waits and
        # closures, by reason and week by week, never as a wait that ended or a closure
        from . import mistakes
        out["listed_by_mistake"] = mistakes.summary(conn, t)
    except Exception as exc:        # noqa: BLE001  (the record stands without it; the Results tab counts the reports itself)
        from . import runlog
        runlog.caught(exc, "selfcheck:listed_by_mistake", level="warning")
    if save:
        meta_set(conn, K_TRACK, out)
        meta_set(conn, K_ANSWER, {g: v for g, v in answer.items() if v["n"] >= 20})
    return out


def _week_of(iso: Any) -> str:
    d = _d(iso)
    if not d:
        return ""
    y, w, _ = d.isocalendar()
    return f"{y}-W{w:02d}"


# =====================================================================================================================
# 8. Money: the ledger against the store, conservation per month and payer group, the A/R against the postings
# =====================================================================================================================
def check_ledger(conn: sqlite3.Connection, ledger: Any, *, today: Any = None, sample: int = 2000, seed: str | None = None) -> dict:
    """When the posting ledger is open (a server cycle; a serverless run that applies a Production file): the store's EMA
    money against the ledger's (ledger_store), money conservation per service month and payer group from the ledger
    (money_conservation), EMA's A/R against its postings both ways, in the same pass over the ledger (line_balance), and
    money posted in a closed month never disappearing (check_posted: posted_money). Every dollar the checks cannot tie
    is counted in out['gaps'] (a total with its parts). Saved in meta selfcheck:money with the ledger's seq (posted money
    in selfcheck:posted); after_detection counts these results while the store's summaries are of that seq. Returns the
    dict, its 'checks' with posted_money last."""
    ensure_tables(conn)
    t = today_of(today)
    lc = ledger.conn if hasattr(ledger, "conn") else ledger
    seq = None
    try:
        seq = int(ledger.seq()) if hasattr(ledger, "seq") else None
    except Exception:          # noqa: BLE001
        seq = None
    store_seq = meta_get(conn, "ema:ledger_seq")
    out: dict = {"at": now_of(), "today": t, "ledger_seq": seq, "store_seq": store_seq}
    behind = seq is not None and store_seq is not None and str(store_seq) != str(seq)
    checks = []
    if behind:
        checks.append(_skip("ledger_store", f"the store's EMA summaries are of ledger revision {store_seq}, the ledger is at {seq}: "
                                            "the next refresh brings them level"))
    else:
        checks.append(_ledger_store(conn, lc, sample=sample, seed=seed or t))
    cons = _conservation(conn, lc, t, ar=_ar_lines(conn))
    checks.append(cons.pop("check"))
    bal = cons.pop("ar_balance")
    checks.append(bal.pop("check"))
    out["conservation"] = cons
    out["ar_balance"] = bal
    for c in checks:
        c["current"] = True
    posted = check_posted(conn, ledger, today=t)
    out["posted"] = {k: posted.get(k) for k in ("status", "n", "cents", "text", "info")}
    out["gaps"] = _gap_total(checks[1], cons, bal, posted)
    out["checks"] = checks
    meta_set(conn, K_MONEY, out)
    conn.commit()
    return dict(out, checks=checks + [posted])


def _gap_total(conservation: dict, cons: dict, bal: dict, posted: dict) -> dict:
    """Every dollar the money checks could not tie, by kind, and their total (NON-NEGOTIABLE 1: an unreconciled dollar is
    a visible gap with an amount)."""
    g = {"posted_drop_cents": int(posted.get("cents") or 0) if posted.get("status") == "fail" else 0,
         "cells_off_cents": int(conservation.get("cents") or 0) if conservation.get("status") == "fail" else 0,
         "unlinked_since_cents": int(cons.get("unlinked_since_cents") or 0),
         "ar_above_cents": int(bal.get("ar_above_cents") or 0), "postings_above_cents": int(bal.get("postings_above_cents") or 0),
         "left_ar_cents": int(bal.get("left_ar_cents") or 0), "not_in_postings_cents": int(bal.get("not_in_postings_cents") or 0)}
    g["total_cents"] = sum(abs(v) for v in g.values())
    return g


def _ledger_store(conn: sqlite3.Connection, lc: sqlite3.Connection, *, sample: int, seed: str) -> dict:
    """ema_months (posted month x EMA payer x measure) against a fresh sum of the ledger's postings; the catalog's live rows
    against the ledger's files; and a sample of the store's kept lines against their postings."""
    offs: list = []
    info: dict = {}
    if not _has_table(lc, "postings") or not _has_table(conn, "ema_months"):
        return _skip("ledger_store", "no posting ledger or no EMA summaries")
    # 1. money by posted month and payer, measure by measure (the measures ema_ledger._months writes from every posting)
    store = defaultdict(int)
    for month, payer, measure, cents in conn.execute("""SELECT month, payer, measure, SUM(cents) FROM ema_months
                                                        WHERE measure IN ('ins_paid','pat_paid','charges','product')
                                                        GROUP BY 1, 2, 3"""):
        store[(month, payer, measure)] += int(cents or 0)
    led = defaultdict(int)
    names = {i: n for i, n in lc.execute("SELECT id, name FROM names")}
    for pm in [m for (m,) in lc.execute("SELECT DISTINCT substr(posted, 1, 7) FROM postings") if m]:
        for month, payer, product, ins, pat, chg in lc.execute(
                """SELECT substr(posted, 1, 7), payer, ((flags & 1) <> 0), SUM(COALESCE(ins_paid, 0)), SUM(COALESCE(pat_paid, 0)),
                          SUM(COALESCE(charges, 0))
                   FROM postings WHERE posted >= ? AND posted < ? GROUP BY 1, 2, 3""", (pm + "-01", pm + "-32")):
            payer = names.get(payer) or ""
            if ins:
                led[(month, payer, "ins_paid")] += int(ins)
            if pat:
                led[(month, payer, "pat_paid")] += int(pat)
            if chg:
                led[(month, payer, "product" if product else "charges")] += int(chg)
    diff_cells = 0
    for k in set(store) | set(led):
        d = store.get(k, 0) - led.get(k, 0)
        if abs(d) > 100:
            diff_cells += 1
            offs.append((f"month:{k[0]}|{k[2]}|{hashlib.sha256(k[1].encode()).hexdigest()[:10]}", abs(d), None))
    info["month_cells"] = len(set(store) | set(led))
    info["month_cells_off"] = diff_cells
    # 2. the files: what the catalog says each applied file holds against the ledger
    if _has_table(conn, "ema_report_files") and _has_table(lc, "ledger_files"):
        cat = {fid: (st, live) for fid, st, live in conn.execute(
            "SELECT file_id, status, live_rows FROM ema_report_files WHERE report = 'production'")}
        per_src = {src: n for src, n in lc.execute("SELECT src, COUNT(*) FROM postings GROUP BY src")}
        for fid, st, live, src in lc.execute("SELECT file_id, status, live_rows, src FROM ledger_files"):
            got = per_src.get(src, 0)
            if st in ("current", "partly_replaced") and (live or 0) != got:
                offs.append((f"file:{str(fid)[:16]}:ledger", abs((live or 0) - got), None))
            c = cat.get(fid)
            if c is not None and st in ("current", "partly_replaced") and c[1] is not None and int(c[1]) != got:
                offs.append((f"file:{str(fid)[:16]}:catalog", abs(int(c[1]) - got), None))
        info["files"] = len(cat)
    # 3. a sample of the kept lines (the same lines for one day, a different sample each day)
    if _has_table(conn, "ema_lines"):
        total = conn.execute("SELECT COUNT(*) FROM ema_lines").fetchone()[0]
        mod = max(1, total // max(sample, 1))
        pick = int(hashlib.sha256(seed.encode()).hexdigest(), 16) % mod
        rows = conn.execute("""SELECT link, svc, cpt, COALESCE(charges, 0), COALESCE(ins_paid, 0), COALESCE(contractual, 0),
                                      COALESCE(noncontractual, 0) FROM ema_lines WHERE (link % ?) = ? LIMIT ?""",
                            (mod, pick, sample)).fetchall()
        by_link: dict[int, list] = defaultdict(list)
        for r in rows:
            by_link[int(r[0])].append(r)
        off_lines = 0
        links = sorted(by_link)
        for i in range(0, len(links), 400):
            part = links[i:i + 400]
            sums = {(int(l), s, c or ""): (a, b, x, y) for l, s, c, a, b, x, y in lc.execute(
                f"""SELECT link, svc, COALESCE(cpt, ''), SUM(COALESCE(charges, 0)), SUM(COALESCE(ins_paid, 0)),
                           SUM(COALESCE(contractual, 0)), SUM(COALESCE(noncontractual, 0)) FROM postings
                    WHERE link IN ({','.join('?' * len(part))}) GROUP BY link, svc, COALESCE(cpt, '')""", part)}
            for link in part:
                for r in by_link[link]:
                    got = sums.get((int(r[0]), r[1], r[2] or ""), (0, 0, 0, 0))
                    d = sum(abs(int(a) - int(b)) for a, b in zip(r[3:], got))
                    if d > 100:
                        off_lines += 1
                        offs.append((f"line:{r[0]}|{r[1]}|{r[2]}", d, None))
        info["lines_sampled"] = len(rows)
        info["lines_off"] = off_lines
    return _result("ledger_store", offs, info=info, examples=[])


def _reason_class_fn() -> Callable:
    try:
        from .ema_ledger import reason_class
        return reason_class
    except Exception:          # noqa: BLE001  (a store without the ledger module)
        return lambda grp, code, kind=None: "none" if not grp else ("patient" if grp == "PR" else "other")


ROUTINE_CLASSES = ("none", "routine", "patient", "ema_kind")


def _conservation(conn: sqlite3.Connection, lc: sqlite3.Connection, today: str, *, ar: dict | None = None) -> dict:
    """Money conservation per service month and payer group, from every posting of the ledger. Each line (EMA claim number,
    date of service, code) belongs to the cell of its service month and the group of its newest primary payer; each
    posting's money goes to one piece by its own column and reason:
      charges = insurer paid + patient paid + contractual (routine) + written off (by reason: EMA's rule at posting, a person
      later, timely filing) + patient adjustments + open (lines with a balance) - credits (lines paid past their charge)
    The pieces are summed by separate rules (a reason class the rules do not know lands in no piece) and the open and
    credit pieces come from each line's own balance, so a posting counted twice or in no piece shows as a cell whose pieces
    do not add up (critical past $1); a posting that left the ledger is posted_money's and line_balance's to see. Postings
    that belong to no line (patient money with no claim number that matches no single line, insurance money with no claim
    number) are a visible gap of their own, by cell. In the same pass, with `ar` (_ar_lines: EMA's newest A/R by line),
    each line inside the A/R's service dates is compared with what its postings up to the A/R's day leave (line_balance,
    both ways, below). One service month at a time (the ledger's service-date index), so neither memory nor the temporary
    folder holds more than a month's lines. Stored in selfcheck_money."""
    if not _has_table(lc, "postings"):
        return {"check": _skip("money_conservation", "no posting ledger"), "cells": 0,
                "ar_balance": {"check": _skip("line_balance", "no posting ledger")}}
    from . import ema_reports as er
    rc = _reason_class_fn()
    names = {i: n for i, n in lc.execute("SELECT id, name FROM names")}
    # each posting's reason class (ema_ledger.reason_class), worked out once per distinct (group, code, kind)
    lc.execute("DROP TABLE IF EXISTS temp.sc_cls")
    lc.execute("CREATE TEMP TABLE sc_cls (grp TEXT, code TEXT, kind INTEGER, cls TEXT)")
    lc.executemany("INSERT INTO temp.sc_cls VALUES (?,?,?,?)",
                   [(g or "", c or "", k if k is not None else -1, rc(g, c, names.get(k)))
                    for g, c, k in lc.execute("SELECT DISTINCT grp, code, kind FROM postings").fetchall()])
    lc.execute("CREATE UNIQUE INDEX temp.ix_sc_cls ON sc_cls(grp, code, kind)")
    group_cache: dict[Any, str] = {}

    def group(name_id: Any) -> str:
        if name_id not in group_cache:
            nm = names.get(name_id)
            try:
                group_cache[name_id] = er.payer_group_of(conn, nm)[0] if nm else "No payer named"
            except Exception as exc:          # noqa: BLE001  (an unreadable payer name is its own group)
                _caught(exc, "payer_group")
                group_cache[name_id] = str(nm or "No payer named")
        return group_cache[name_id]
    routine = ",".join(f"'{c}'" for c in ROUTINE_CLASSES)
    money = "COALESCE(p.contractual, 0) + COALESCE(p.noncontractual, 0)"
    left_expr = ("COALESCE(p.charges, 0) - COALESCE(p.ins_paid, 0) - COALESCE(p.pat_paid, 0) - COALESCE(p.contractual, 0) "
                 "- COALESCE(p.noncontractual, 0) - COALESCE(p.pat_adj, 0)")
    moneyed_expr = ("COALESCE(ins_paid, 0) + COALESCE(pat_paid, 0) + COALESCE(contractual, 0) + COALESCE(noncontractual, 0) "
                    "+ COALESCE(pat_adj, 0)")
    months = [m for (m,) in lc.execute("SELECT DISTINCT substr(svc, 1, 7) FROM postings ORDER BY 1") if m]
    cells: dict[tuple, Counter] = defaultdict(Counter)
    line_rows = 0
    joined_total = 0
    cmp = _ArCompare(ar, _facility_links(conn)) if ar else None
    for m in months:
        lo, hi = m + "-01", m + "-32"
        asof = cmp.as_of(m) if cmp else None
        for tb in ("sc_ans", "sc_prim"):
            lc.execute(f"DROP TABLE IF EXISTS temp.{tb}")
        lc.execute("""CREATE TEMP TABLE sc_ans AS SELECT DISTINCT link, svc, COALESCE(cpt, '') AS cpt, posted FROM postings
                      WHERE svc >= ? AND svc < ? AND link IS NOT NULL AND check_no IS NOT NULL""", (lo, hi))
        lc.execute("CREATE INDEX temp.ix_sc_ans ON sc_ans(link, svc, cpt, posted)")
        lc.execute("""CREATE TEMP TABLE sc_prim AS SELECT link, svc, COALESCE(cpt, '') AS cpt, primary_payer AS prim,
                             MAX(posted || printf('%012d', rowid)) AS k
                      FROM postings WHERE svc >= ? AND svc < ? AND link IS NOT NULL AND primary_payer IS NOT NULL
                      GROUP BY link, svc, COALESCE(cpt, '')""", (lo, hi))
        lc.execute("CREATE UNIQUE INDEX temp.ix_sc_prim ON sc_prim(link, svc, cpt)")
        lines: dict[tuple, list] = {}
        for (link, svc, cpt, person, prim, chg, ins, pat, contr_r, wo_post, wo_later, timely, padj, bal, bal_ar) in lc.execute(
                f"""SELECT p.link, p.svc, COALESCE(p.cpt, ''), MAX(p.person), pr.prim, SUM(COALESCE(p.charges, 0)),
                           SUM(COALESCE(p.ins_paid, 0)), SUM(COALESCE(p.pat_paid, 0)),
                           SUM(CASE WHEN x.cls IN ({routine}) THEN {money} ELSE 0 END),
                           SUM(CASE WHEN x.cls NOT IN ({routine}, 'timely') AND a.posted IS NOT NULL THEN {money} ELSE 0 END),
                           SUM(CASE WHEN x.cls NOT IN ({routine}, 'timely') AND a.posted IS NULL THEN {money} ELSE 0 END),
                           SUM(CASE WHEN x.cls = 'timely' THEN {money} ELSE 0 END),
                           SUM(COALESCE(p.pat_adj, 0)), SUM({left_expr}),
                           SUM(CASE WHEN p.posted <= ? THEN {left_expr} ELSE 0 END)
                    FROM postings p
                    LEFT JOIN temp.sc_cls x ON x.grp = COALESCE(p.grp, '') AND x.code = COALESCE(p.code, '')
                         AND x.kind = COALESCE(p.kind, -1)
                    LEFT JOIN temp.sc_ans a ON a.link = p.link AND a.svc = p.svc AND a.cpt = COALESCE(p.cpt, '') AND a.posted = p.posted
                    LEFT JOIN temp.sc_prim pr ON pr.link = p.link AND pr.svc = p.svc AND pr.cpt = COALESCE(p.cpt, '')
                    WHERE p.svc >= ? AND p.svc < ? AND p.link IS NOT NULL
                    GROUP BY p.link, p.svc, COALESCE(p.cpt, '')""", (asof or "0000", lo, hi)):
            lines[(link, svc, cpt)] = [person, prim, chg or 0, ins or 0, pat or 0, contr_r or 0, wo_post or 0, wo_later or 0,
                                       timely or 0, padj or 0, bal or 0, bal_ar or 0]
        by_pd: dict[tuple, list] = defaultdict(list)
        for k, v in lines.items():
            if v[0] is not None:
                by_pd[(v[0], k[1], k[2])].append(k)
        # money with no claim number, by patient, day and code: joined to the one line with the same keys (the ledger's
        # own rule for the patient's payments); a patient-side service of its own when it carries charges (a self-pay
        # visit, a product); otherwise a visible gap (and, for the A/R comparison, money of that patient and day)
        own_lines: list[list] = []
        unlinked_pd: dict[tuple, int] = defaultdict(int)
        for (person, svc, cpt, payer, prim, chg, ins, pat, contr, nonc, padj, n_rows, moneyed_ar) in lc.execute(
                f"""SELECT person, svc, COALESCE(cpt, ''), MAX(payer), MAX(primary_payer), SUM(COALESCE(charges, 0)),
                           SUM(COALESCE(ins_paid, 0)), SUM(COALESCE(pat_paid, 0)), SUM(COALESCE(contractual, 0)),
                           SUM(COALESCE(noncontractual, 0)), SUM(COALESCE(pat_adj, 0)), COUNT(*),
                           SUM(CASE WHEN posted <= ? THEN {moneyed_expr} ELSE 0 END)
                    FROM postings WHERE svc >= ? AND svc < ? AND link IS NULL GROUP BY person, svc, COALESCE(cpt, '')""",
                (asof or "0000", lo, hi)):
            cands = by_pd.get((person, svc, cpt)) if person is not None else None
            moneyed = (ins or 0) + (pat or 0) + (contr or 0) + (nonc or 0) + (padj or 0)
            if not chg and cands and len(cands) == 1:
                v = lines[cands[0]]
                v[3] += ins or 0
                v[4] += pat or 0
                v[5] += (contr or 0) + (nonc or 0)          # adjustments on the patient's side: routine (they carry no payer reason)
                v[9] += padj or 0
                v[10] -= moneyed
                v[11] -= moneyed_ar or 0
                joined_total += moneyed
            elif chg:
                own_lines.append([None, prim if prim is not None else payer, chg or 0, ins or 0, pat or 0, (contr or 0) + (nonc or 0),
                                  0, 0, 0, padj or 0, (chg or 0) - moneyed, 0])
            else:
                c = cells[(m, group(prim if prim is not None else payer))]
                c["unlinked_money"] += moneyed
                c["unlinked_rows"] += n_rows or 0
                if person is not None:
                    unlinked_pd[(person, svc)] += int(moneyed_ar or 0)
        if cmp is not None and asof:
            cmp.month(lines, unlinked_pd)
        for v in list(lines.values()) + own_lines:
            line_rows += 1
            person, prim, chg, ins, pat, contr_r, wo_post, wo_later, timely, padj, bal, _bal_ar = v
            c = cells[(m, group(prim))]
            c["charges"] += chg
            c["ins_paid"] += ins
            c["pat_paid"] += pat
            c["contractual"] += contr_r
            c["wo_at_posting"] += wo_post
            c["wo_later"] += wo_later
            c["wo_timely"] += timely
            c["pat_adj"] += padj
            c["lines"] += 1
            if bal > 0:
                c["open"] += bal
            elif bal < 0:
                c["credit"] += -bal
    for tb in ("sc_ans", "sc_prim", "sc_cls"):
        lc.execute(f"DROP TABLE IF EXISTS temp.{tb}")
    offs, gaps = [], []
    conn.execute("DELETE FROM selfcheck_money")
    rows = []
    for (m, g), c in sorted(cells.items(), key=lambda kv: (kv[0][0] or "", kv[0][1] or "")):
        pieces = (c["ins_paid"] + c["pat_paid"] + c["contractual"] + c["wo_at_posting"] + c["wo_later"] + c["wo_timely"]
                  + c["pat_adj"] + c["open"] - c["credit"])
        gap = c["charges"] - pieces
        c["gap"] = gap
        if abs(gap) > 100:
            offs.append((f"{m}|{g}", abs(gap), None))
        if c["unlinked_money"]:
            gaps.append({"month": m, "payer_group": g, "unlinked_money_cents": c["unlinked_money"], "rows": c["unlinked_rows"]})
        for measure, cents in c.items():
            rows.append((m or "", g or "", measure, int(cents), None))
    conn.executemany("INSERT OR REPLACE INTO selfcheck_money (month, payer_group, measure, cents, rows) VALUES (?,?,?,?,?)", rows)
    since = {k: v for k, v in cells.items() if (k[0] or "") >= SERVICE_FROM[:7]}
    tot = Counter()
    for c in since.values():
        tot.update(c)
    summary = {"cells": len(cells), "lines": line_rows, "since": SERVICE_FROM[:7],
               "totals_since": {k: int(v) for k, v in tot.items()},
               "cells_off": [{"cell": k, "gap_cents": c} for k, c in [(o[0], o[1]) for o in offs]][:50],
               "unlinked": sorted(gaps, key=lambda x: -abs(x["unlinked_money_cents"]))[:50],
               "unlinked_money_cents": int(sum(c["unlinked_money"] for c in cells.values())),
               "unlinked_since_cents": int(tot.get("unlinked_money", 0)), "patient_money_joined_cents": int(joined_total)}
    text = (f"{_n(len(cells), 'month and payer cell')} checked; " +
            ("every one adds up to its charges" if not offs else f"{_n(len(offs), 'cell')} do not add up ({usd0(sum(o[1] for o in offs))})") +
            f"; {usd0(summary['unlinked_since_cents'])} of patient or insurance money since {SERVICE_FROM[:7]} sits on no line")
    summary["check"] = _result("money_conservation", offs, info={"cells": len(cells), "lines": line_rows,
                                                                 "unlinked_since_cents": summary["unlinked_since_cents"]},
                               examples=[], text=text)
    summary["ar_balance"] = cmp.result() if cmp is not None else {"check": _skip("line_balance", "no A/R on file")}
    return summary


def _ar_lines(conn: sqlite3.Connection) -> dict | None:
    """EMA's newest A/R by line (EMA claim number, date of service, code), the money it holds open (a denied line's
    Denial Amount when its Current A/R is $0), the insurance and the patient rows together:
    {'lines': {(link, svc, cpt): cents}, 'spans': [(first service date, last service date, as-of day)], 'as_of', 'left':
    lines an earlier A/R listed that the newest no longer does}, from each current A/R file of the catalog on its own day, or
    the newest day's rows when the catalog lists none. The span a file covers is its catalog's service dates, else the
    service dates of its rows (it picks the as-of day a month's postings are cut at). None when there is no A/R."""
    if not _has_table(conn, "ema_ar") or not conn.execute("SELECT 1 FROM ema_ar LIMIT 1").fetchone():
        return None
    files = []
    if _has_table(conn, "ema_report_files"):
        files = [f for f in conn.execute("""SELECT file_id, svc_lo, svc_hi, as_of FROM ema_report_files
                                            WHERE report = 'ar_report' AND status = 'current'""").fetchall()
                 if conn.execute("SELECT 1 FROM ema_ar WHERE file_id = ? LIMIT 1", (f[0],)).fetchone()]
    lines: dict[tuple, int] = defaultdict(int)
    spans = []
    # what the A/R holds open on the line: its open amount, or for a denied line, which EMA lists with $0 in Current A/R,
    # the money in Denial Amount (ema_reports keeps that as exposure_cents)
    held = ("COALESCE(exposure_cents, balance_cents, 0)" if "exposure_cents" in _cols(conn, "ema_ar")
            else "COALESCE(balance_cents, 0)")

    def take(where: str, args: tuple, lo: Any, hi: Any, as_of: Any) -> None:
        svc_lo, svc_hi, row_as_of = conn.execute(f"SELECT MIN(svc), MAX(svc), MAX(as_of) FROM ema_ar WHERE {where}", args).fetchone()
        for link, svc, cpt, bal in conn.execute(f"""SELECT link, svc, cpt, SUM({held}) FROM ema_ar
                                                    WHERE {where} AND link IS NOT NULL AND COALESCE(facility, 0) = 0
                                                    GROUP BY link, svc, cpt""", args):
            lines[(int(link), str(svc)[:10], cpt or "")] += int(bal or 0)
        a = str(as_of or row_as_of or "")[:10]
        if a and (lo or svc_lo):
            spans.append((str(lo or svc_lo)[:10], str(hi or svc_hi or a)[:10], a))
    if files:
        for fid, lo, hi, as_of in files:
            take("file_id = ?", (fid,), lo, hi, as_of)
    else:
        newest = conn.execute("SELECT MAX(as_of) FROM ema_ar").fetchone()[0]
        take("as_of = ?", (newest,), None, None, newest)
    if not spans:
        return None
    left = set()
    if _has_table(conn, "ema_ar_items") and "absent_since" in _cols(conn, "ema_ar_items"):
        # lines an earlier A/R listed and the newest no longer does (settled in EMA): the A/R's own history
        left = {(int(link), str(svc)[:10], cpt or "") for link, svc, cpt in conn.execute(
            """SELECT link, svc, cpt FROM ema_ar_items WHERE absent_since IS NOT NULL AND link IS NOT NULL""")}
    return {"lines": dict(lines), "spans": spans, "as_of": max(s[2] for s in spans), "left": left}


class _ArCompare:
    """EMA's newest A/R against what each line's postings leave up to the A/R's day: for a line on the A/R, both ways (the
    A/R holds more: a posting missing from Production, or an A/R pulled before the postings; the postings leave more: a
    payment or adjustment missing from Production); for a line that LEFT the A/R (an earlier A/R listed it, the newest no
    longer does: settled in EMA, ema_ar_items.absent_since) while its postings still leave money open, a gap; an A/R line
    with no posting at all, a gap. A line no A/R ever listed is not compared (the A/R lists open balances, and not every
    patient balance). A difference that patient money paid on no claim number, by the same patient on the same day, can
    account for is counted beside, not as a gap."""

    def __init__(self, ar: dict, facility: set[int]):
        self.ar = ar["lines"]
        self.left = set(ar.get("left") or ()) - set(self.ar)
        self.spans = ar["spans"]
        self.as_of_day = ar["as_of"]
        self.fac = facility
        self.seen: set[tuple] = set()
        self.offs: list[tuple] = []
        self.n = Counter()
        self.cents = Counter()

    def as_of(self, month: str) -> str | None:
        hits = [a for lo, hi, a in self.spans if lo[:7] <= month <= hi[:7]]
        return min(hits) if hits else None

    def _off(self, kind: str, key: tuple, cents: int) -> None:
        self.n[kind] += 1
        self.cents[kind] += cents
        self.offs.append((f"{kind}:{key[0]}|{key[1]}|{key[2]}", cents, None))

    def month(self, lines: dict[tuple, list], unlinked_pd: dict[tuple, int]) -> None:
        for (link, svc, cpt), v in lines.items():
            key = (int(link), str(svc)[:10], cpt or "")
            if key[0] in self.fac:
                continue
            a = self.ar.get(key)
            if a is None and key not in self.left:
                continue                        # no A/R ever listed it: nothing to compare with
            led = int(v[11] or 0)
            if a is not None:
                self.seen.add(key)
                if a - led > 100:
                    self._off("ar_above", key, a - led)
                    continue
                excess = led - a
            else:
                excess = led
            if excess <= 100:
                self.n["equal" if a is not None else "settled"] += 1
                continue
            u = unlinked_pd.get((v[0], key[1]), 0) if v[0] is not None else 0
            if u > 0 and excess <= u + 100:
                self.n["explained"] += 1
                self.cents["explained"] += excess
                continue
            self._off("postings_above" if a is not None else "left_ar", key, excess)

    def result(self) -> dict:
        for key, bal in self.ar.items():
            if key not in self.seen and key[0] not in self.fac and abs(bal) > 100:
                self._off("not_in_postings", key, abs(bal))
        info = {"as_of": self.as_of_day, "lines": len(self.ar), "left_lines": len(self.left), "equal": self.n["equal"],
                "settled": self.n["settled"], "explained": self.n["explained"], "explained_cents": self.cents["explained"]}
        for kind in ("ar_above", "postings_above", "left_ar", "not_in_postings"):
            info[kind] = self.n[kind]
            info[kind + "_cents"] = self.cents[kind]
        off_cents = sum(o[1] for o in self.offs)
        text = (f"{_n(len(self.ar), 'line')} on the A/R of {self.as_of_day}: {self.n['equal']:,} agree with the postings to the "
                f"dollar; {_n(len(self.offs), 'line')} do not ({usd0(off_cents)}): the A/R holds more on {self.n['ar_above']:,}, "
                f"the postings leave more on {self.n['postings_above']:,}, {self.n['left_ar']:,} left the A/R while their postings "
                f"leave money open, {self.n['not_in_postings']:,} have no posting")
        return dict(info, check=_result("line_balance", self.offs, info=dict(info), examples=[], text=text),
                    off=len(self.offs), off_cents=off_cents)


def _retain_floor(lc: sqlite3.Connection, newest: str) -> str:
    """The first service day whose postings the ledger's own retention (ema_ledger.Ledger.retain: service more than
    retain_days() before the newest posting) will not drop for a while: the first day of the second month after its
    cutoff, or after the cutoff it last applied, whichever is later."""
    cut = None
    try:
        from .ema_ledger import retain_days
        cut = _add(newest, -int(retain_days()))
    except Exception as exc:       # noqa: BLE001  (the ledger module's default, as a server keeps it)
        _caught(exc, "retain_days")
        cut = _add(newest, -1100)
    try:
        row = lc.execute("SELECT value FROM ledger_meta WHERE key = 'retained_before'").fetchone()
        if row and row[0] and str(row[0])[:10] > str(cut or ""):
            cut = str(row[0])[:10]
    except sqlite3.Error:
        pass
    d = _d(cut)
    if not d:
        return "0000-00-00"
    y, mo = d.year, d.month + 2
    y, mo = y + (mo - 1) // 12, (mo - 1) % 12 + 1
    return f"{y:04d}-{mo:02d}-01"


def check_posted(conn: sqlite3.Connection, ledger: Any, *, today: Any = None) -> dict:
    """Money EMA posted in a closed month never disappears (NON-NEGOTIABLE 1: an unreconciled dollar is a visible gap).
    For every service month, closed posting month (before the month of the ledger's newest posting) and payer group, the
    insurer's payments, the patient's payments, the adjustments and the patient adjustments, against the most this check
    has ever seen for them (their high-water mark, selfcheck_posted). Corrections and takebacks are new postings in their
    own month, so a closed month's money can only fall when postings left the ledger: a newer export of the same dates that
    lacks some (a filtered or partial export replacing a complete one), or EMA deleting them. Each fall over $1 is an
    offender with its dollars until a person accepts it (accept_findings moves the mark) or the missing postings are read
    again. Service months the ledger's retention is about to drop are left out, and nothing is judged while the catalog
    has a Production file waiting to be read again. A payer name that changes group (the name rules of now: an alias
    learned or dropped, the owner's aliases, a release's rules) takes its money with it, which is no money leaving: each
    name's money is compared under the group the marks were made with (meta selfcheck:posted_groups), and the marks move
    to the groups of now once nothing is missing, each moved cell keeping the fall it already had. Marks an earlier
    version made, with no such record, are judged month by month once (_posted_by_month), and the groups are recorded
    then. Cheap (one grouped pass); called by check_ledger and, on a serverless host, right after each Production file is
    applied. Saved in meta selfcheck:posted, which after_detection counts."""
    ensure_tables(conn)
    lc = ledger.conn if hasattr(ledger, "conn") else ledger
    at = now_of()

    def done(r: dict, **extra: Any) -> dict:
        meta_set(conn, K_POSTED, {"at": at, "today": today_of(today), "check": r, **extra})
        conn.commit()
        return r
    if lc is None or not _has_table(lc, "postings"):
        return done(_skip("posted_money", "no posting ledger"))
    if _has_table(conn, "ema_report_files") and conn.execute(
            "SELECT 1 FROM ema_report_files WHERE report = 'production' AND status = 'reread' LIMIT 1").fetchone():
        return done(_skip("posted_money", "the posting ledger is reading a Production file again: checked once it holds every file"))
    newest = lc.execute("SELECT MAX(posted) FROM postings").fetchone()[0]
    if not newest:
        return done(_skip("posted_money", "the posting ledger holds no posting yet"))
    open_month = str(newest)[:7]
    floor = _retain_floor(lc, str(newest)[:10])
    floor_m = floor[:7]
    from . import ema_reports as er
    names = {i: n for i, n in lc.execute("SELECT id, name FROM names")}
    groups: dict[Any, str] = {}

    def group(pid: Any) -> str:
        if pid not in groups:
            nm = names.get(pid)
            try:
                groups[pid] = er.payer_group_of(conn, nm)[0] if nm else "No payer named"
            except Exception as exc:          # noqa: BLE001
                _caught(exc, "payer_group")
                groups[pid] = str(nm or "No payer named")
        return groups[pid]
    # The name rules change on their own (an alias learned or dropped from the weekly exports' payer ids, the owner's
    # REMITWATCH_EMA_PAYER_ALIASES, a release's rules), and a payer name that changes group takes its money with it. So
    # each name's money is compared with the marks under the group the marks were made with (meta selfcheck:posted_groups):
    # the move itself is never read as money leaving the ledger, and a real loss shows with its own dollars.
    kept = meta_get(conn, K_POSTED_GROUPS)
    kept = kept if isinstance(kept, dict) else None

    def group_then(pid: Any) -> str:
        nm = names.get(pid)
        return str(kept[nm]) if kept is not None and nm and nm in kept else group(pid)
    now_cells: dict[tuple, int] = defaultdict(int)
    then_cells: dict[tuple, int] = defaultdict(int)
    payers: set = set()
    moved: set = set()
    # marks an earlier version made keep no record of each name's group: for the one check that moves them to the groups
    # of now (_posted_by_month), each name's money of each (service month, posted month, measure), with its group of now
    by_name: dict[tuple, list] = defaultdict(list)
    for svc_m, post_m, payer, ins, pat, adj, padj in lc.execute(
            """SELECT substr(svc, 1, 7), substr(posted, 1, 7), payer, SUM(COALESCE(ins_paid, 0)), SUM(COALESCE(pat_paid, 0)),
                      SUM(COALESCE(contractual, 0) + COALESCE(noncontractual, 0)), SUM(COALESCE(pat_adj, 0))
               FROM postings WHERE svc >= ? AND posted < ? GROUP BY 1, 2, 3""", (floor, open_month + "-01")):
        g, g_then = group(payer), group_then(payer)
        for measure, v in (("ins_paid", ins), ("pat_paid", pat), ("adjustments", adj), ("pat_adj", padj)):
            if v:
                now_cells[(svc_m, post_m, g, measure)] += int(v)
                then_cells[(svc_m, post_m, g_then, measure)] += int(v)
                payers.add(payer)
                if g != g_then:
                    moved.add(payer)
                if kept is None:
                    by_name[(svc_m, post_m, measure)].append((payer, g, int(v)))
    marks = {(s, p, g, m): h for s, p, g, m, h in conn.execute(
        "SELECT svc_month, posted_month, payer_group, measure, high_cents FROM selfcheck_posted")}

    def inside(k: tuple) -> bool:
        return k[0] >= floor_m and k[1] < open_month
    offs: list[tuple] = []
    rows = []
    for k in sorted(set(then_cells) | set(marks)):
        if not inside(k):
            continue
        now_c = int(then_cells.get(k, 0))
        high = marks.get(k)
        if high is None or now_c > high:
            high = now_c
        elif high - now_c > 100:
            offs.append((k, high - now_c))
        rows.append((*k, high, now_c, at))
    regrouped: dict = {}
    if kept is None and marks and offs:
        # marks an earlier version made, with no record of each name's group: a name that changed group since shows as a
        # fall in one group and a rise in another in the same months. A month whose total did not fall, and whose falls
        # whole payer names can have made by changing group, lost nothing: its marks move to the groups of now. Any other
        # month keeps its marks, and its fall is caught. Once: the groups are recorded below
        offs, rows, slices, cents = _posted_by_month(offs, rows, marks, now_cells, by_name, inside, at)
        if slices:
            regrouped = {"slices": slices, "cents": cents}
    elif moved and not offs:
        # nothing is missing under the groups the marks were made with: the marks move to the groups of now. A cell the
        # move changed starts again from what it holds now, keeping the fall it already had (at most $1), so a leak of
        # less than $1 a time is still caught when a name's group changes back and forth; every other cell keeps its mark
        changed = {k for k in set(now_cells) | set(then_cells) if inside(k) and now_cells.get(k, 0) != then_cells.get(k, 0)}
        rows = []
        for k in sorted(set(now_cells) | set(marks)):
            if inside(k):
                now_c, high = int(now_cells.get(k, 0)), marks.get(k)
                if k in changed:
                    short = max(0, int(high) - int(then_cells.get(k, 0))) if high is not None else 0
                    rows.append((*k, now_c + short, now_c, at))
                else:
                    rows.append((*k, now_c if high is None else max(high, now_c), now_c, at))
        regrouped = {"names": len(moved), "cells": len(changed)}
    elif moved:
        regrouped = {"names": len(moved), "waiting": True}     # moved once nothing is missing (read again, or accepted)
    conn.execute("DELETE FROM selfcheck_posted WHERE svc_month < ? OR posted_month >= ?", (floor_m, open_month))
    conn.executemany("""INSERT OR REPLACE INTO selfcheck_posted (svc_month, posted_month, payer_group, measure, high_cents, last_cents, at)
                        VALUES (?,?,?,?,?,?,?)""", rows)
    # the groups the marks stand in now: those of now once nothing is missing, and after the one check that moved an
    # earlier version's marks (its months that fell keep their marks, compared from then on under the groups of now);
    # else the ones they were made with (a name met for the first time takes its group of now)
    if not offs or kept is None:
        meta_set(conn, K_POSTED_GROUPS, {names[p]: group(p) for p in payers if names.get(p)})
    else:
        meta_set(conn, K_POSTED_GROUPS, {**kept, **{names[p]: group_then(p) for p in payers if names.get(p) and names[p] not in kept}})
    drop = sum(c for _k, c in offs)
    info = {"cells": len(rows), "closed_before": open_month, "service_from": floor_m, "first": not marks,
            "by_measure": dict(Counter(k[3] for k, _c in offs))}
    if regrouped:
        info["regrouped"] = regrouped
    if offs:
        text = (f"Money EMA posted left the posting ledger: {usd0(drop)} across {_n(len(offs), 'month cell')} (a newer export of "
                "the same dates lacks postings the one before had)")
        if regrouped.get("waiting"):
            k = regrouped["names"]
            text += (f". {_n(k, 'payer name')} also changed group: the check counts {'its' if k == 1 else 'their'} money "
                     "under the group the marks were made with until nothing is missing, then moves the marks")
        elif regrouped.get("slices"):
            text += f". In {_n(regrouped['slices'], 'other month cell')} {_moved_text(regrouped['cents'])}"
    else:
        text = f"{_n(len(rows), 'closed month cell')} checked: the money EMA posted stayed in the posting ledger"
        if regrouped.get("names"):
            k = regrouped["names"]
            text += (f"; {_n(k, 'payer name')} changed group, and the check moved {'its' if k == 1 else 'their'} marks with "
                     f"{'it' if k == 1 else 'them'}")
        elif regrouped.get("slices"):
            text += f"; in {_n(regrouped['slices'], 'month cell')} {_moved_text(regrouped['cents'])}"
    seq = None
    try:
        seq = int(ledger.seq()) if hasattr(ledger, "seq") else None
    except Exception:          # noqa: BLE001
        seq = None
    return done(_result("posted_money", [("|".join(k), c, None) for k, c in offs], info=info, examples=[], text=text),
                ledger_seq=seq)


def _moved_text(cents: int) -> str:
    return (f"{usd0(cents)} moved with whole payer names from one group to another and those months' totals did not fall (a "
            "payer name that changed group does this; if none did, compare the newest Production export of those dates "
            "with the one before)")


def _posted_by_month(offs: list[tuple], rows: list[tuple], marks: dict, now_cells: dict, by_name: dict[tuple, list],
                     inside: Callable[[tuple], bool], at: str) -> tuple[list[tuple], list[tuple], int, int]:
    """check_posted on marks that kept no record of each payer name's group (an earlier version's), once: the check records
    the groups after it. A name that changed group since took all its money with it: in every (service month, posted
    month, measure) where it has money, its old group's cell fell and its group of now changed by at least that money,
    the same way (a takeback, negative money, lowers it). So a name can have moved only when that holds in each of its
    months (by_name: each name's money there and its group of now; months whose total fell are left out). A month whose
    total did not fall by more than $1, and whose falls the money of such names in their groups of now covers (up to what
    each group changed), lost nothing: its cells start again from what they hold under the groups of now (a fall of at
    most $1 there is let go once). Any other month keeps its marks and offenders: a loss that another group's gain
    offsets is caught unless the gain is all the money a name has in the window (that one check cannot tell it from a
    name that moved; its text gives the dollars), and so are two names that swapped groups (a person accepts that).
    Returns (offenders, rows, how many months started again, the cents their falling cells lost)."""
    def month(k: tuple) -> tuple:
        return (k[0], k[1], k[3])
    lost: dict[tuple, int] = defaultdict(int)
    for k, c in offs:
        lost[month(k)] += int(c)
    change: dict[tuple, dict] = defaultdict(lambda: defaultdict(int))      # month -> payer group -> now less its mark
    for k, h in marks.items():
        if inside(k):
            change[month(k)][k[2]] -= int(h or 0)
    for k, v in now_cells.items():
        if inside(k):
            change[month(k)][k[2]] += int(v)
    fell = {m for m, ch in change.items() if -sum(ch.values()) > 100}       # the month's total fell: money left the ledger
    stayed = set()                      # names whose groups did not change by their money in one of their months
    for m, entries in by_name.items():
        if m not in fell:
            for payer, g, v in entries:
                d = change[m].get(g, 0)
                if abs(v) > 100 and not (v * d > 0 and abs(v) <= abs(d) + 100):
                    stayed.add(payer)
    calm = set()
    for m, f in lost.items():
        if m in fell:
            continue
        ch = change[m]
        can: dict[str, int] = defaultdict(int)
        for payer, g, v in by_name.get(m, ()):
            if payer not in stayed and v * ch.get(g, 0) > 0:
                can[g] += abs(v)
        if f <= sum(min(abs(ch[g]), c) for g, c in can.items()) + 100:
            calm.add(m)
    if not calm:
        return offs, rows, 0, 0
    rows = [r for r in rows if (r[0], r[1], r[3]) not in calm] + [
        (*k, int(now_cells.get(k, 0)), int(now_cells.get(k, 0)), at) for k in sorted(set(now_cells) | set(marks))
        if inside(k) and month(k) in calm]
    return ([(k, c) for k, c in offs if month(k) not in calm], rows, len(calm),
            sum(c for k, c in offs if month(k) in calm))


def check_serving(conn: sqlite3.Connection, serving: sqlite3.Connection) -> dict:
    """The dashboard's copy against the store: the items' counts and dollars by state and status, and the alerts. Saved
    in meta selfcheck:serving (of the store) for the next run's history and the panel."""
    def figures(c: sqlite3.Connection) -> dict:
        cols = set(_cols(c, "findings"))
        ws = "work_state" if "work_state" in cols else "NULL"
        out = {}
        for st, wk, n, cents in c.execute(f"""SELECT status, {ws}, COUNT(*), COALESCE(SUM(shortfall_cents), 0) FROM findings
                                              WHERE COALESCE(stale, 0) = 0 GROUP BY 1, 2"""):
            out[f"{st}|{wk}"] = [n, cents]
        if _has_table(c, "alerts"):
            out["alerts"] = [c.execute("SELECT COUNT(*) FROM alerts WHERE status != 'cleared'").fetchone()[0], 0]
        return out
    a, b = figures(conn), figures(serving)
    offs = [(k, abs((a.get(k, [0, 0])[1] or 0) - (b.get(k, [0, 0])[1] or 0)), None) for k in sorted(set(a) | set(b))
            if a.get(k, [0, 0]) != b.get(k, [0, 0])]
    r = _result("serving_copy", offs, examples=[], info={"store": a, "copy": b})
    meta_set(conn, "selfcheck:serving", {k: r[k] for k in ("status", "n", "cents", "text")} | {"at": now_of()})
    return r


# =====================================================================================================================
# 9-11. Money given up without a decision, blindness, the scoreboard figures
# =====================================================================================================================
AT_POSTING = ("at_posting",)
WRITE_OFF_OUTCOMES = ("auto_written_off", "written_off_at_posting", "contractual_at_posting", "written_off_while_pending",
                      "lost_to_timely_filing")


def _policy_accepts(conn: sqlite3.Connection) -> set[str]:
    pol = meta_get(conn, "ema:writeoff_policy", {}) or {}
    return {k for k, v in pol.items() if isinstance(v, dict) and v.get("decision") == "accept"}


def _pattern_key(row: dict) -> list[str]:
    mod = str(row.get("modifiers") or "").split(",")[0].strip()
    carc = str(row.get("carc") or "")
    return [f"{row.get('payer_group') or ''}|{row.get('procedure_code') or ''}|{mod}|{g}-{carc}" for g in ("CO", "OA", "PI", "CR")]


def given_up(conn: sqlite3.Connection, *, today: Any = None, save: bool = True) -> dict:
    """Money given up without a decision: the dollars EMA wrote off on 2025+ service, at the remittance's posting (EMA's
    posting rule: no person decided) on items no person let go and no owner policy accepts, by payer group, reason and
    service month, split into the part still inside its window (recoverable) and the part already lost. The window is the
    item's own deadlines; an item with none on file is judged by its payer's appeal window from the day the payer answered
    (codes.py's windows: never 'lost' by default), and one with no date at all counts as recoverable. An item the rules
    closed (Expired) is lost whatever its own date says: the rules can close an item before its own last day (states C60,
    the claim went to another payer whose window to dispute its answer closed), and the scoreboard counts it so. When the posting
    ledger's money check has run, the dollars written off at posting with no RemitWatch item at all (whatever the item's
    status: one a person let go is an item) are given beside it. Kept week by week in meta selfcheck:given_up; Today,
    Progress and the weekly email read it."""
    t = today_of(today)
    cols = set(_cols(conn, "findings"))
    if not {"written_off_cents", "written_off_when"} <= cols:
        return {"at": now_of(), "cents": 0, "items": 0, "note": "the store has no write-off columns yet"}
    accept = _policy_accepts(conn)
    legal = "legal_deadline" if "legal_deadline" in cols else "NULL"
    closes = "closes_on" if "closes_on" in cols else "NULL"     # the item's last window (states.last_window, detect)
    outcome = "ema_outcome" if "ema_outcome" in cols else "NULL"
    kind = "payer_kind" if "payer_kind" in cols else "NULL"
    wstate = "work_state" if "work_state" in cols else "NULL"
    # the owner's skin substitute policy: a write-off EMA made while it was in force (owner_policy, states.SKIN_POLICY, any
    # state, whatever the switch says later) and every item the policy holds are never given up without a decision; one
    # made before the owner decided or while the policy was off on an item it does not hold stays given up (the weeks kept
    # before stay as they were)
    from .states import SKIN_POLICY, SKIN_RULE
    skin = (f" AND COALESCE(owner_policy, '') <> '{SKIN_POLICY}'" if "owner_policy" in cols else "") + (
        f" AND NOT (COALESCE(work_state, '') = 'accepted' AND COALESCE(state_rule, '') = '{SKIN_RULE}')"
        if {"work_state", "state_rule"} <= cols else "")
    if {"work_state", "state_rule"} <= cols:
        # an item counted with the staff's decisions (settled.staff_figure: a write-off a person posted in EMA, a decision
        # not to appeal recorded in its billing note) is a person's decision: never also given up without one, each dollar
        # once (the mend of 3 Dec 2026: an accepted decision on a line EMA wrote off at posting was counted in both)
        from .settled import staff_sql
        skin += f" AND NOT ({staff_sql()} AND status NOT IN ('dismissed', 'lost', 'resolved'))"
    by: dict[tuple, Counter] = defaultdict(Counter)
    tot = Counter()
    for row in conn.execute(f"""SELECT finding_id, payer_group, procedure_code, modifiers, carc, service_date, written_off_cents,
                                       appeal_deadline, {legal}, status, {outcome}, signal, {kind}, payment_date, {closes},
                                       {wstate}
                                FROM findings WHERE COALESCE(stale, 0) = 0 AND COALESCE(written_off_cents, 0) > 0
                                  AND written_off_when = 'at_posting' AND service_date >= ?
                                  AND status NOT IN ('dismissed', 'lost'){skin}""", (SERVICE_FROM,)):
        fid, grp, code, mods, carc, svc, cents, ad, ld, status, oc, sig, pkind, paid_on, cl, ws = row
        if sig == "EMA_DENIAL_AS_CONTRACTUAL":
            continue
        if any(k in accept for k in _pattern_key({"payer_group": grp, "procedure_code": code, "modifiers": mods, "carc": carc})):
            continue
        last = max([str(x)[:10] for x in (ad, ld, cl) if x] or [""])
        if not last:
            # no deadline on file (677 items to work had none on the real archive): the payer's own appeal window from
            # its answer decides, never 'lost' by default
            days, _f = _windows(grp, pkind)
            last = _add(paid_on or svc, days) or ""
            tot["window_from_payer"] += int(cents)
        part = "lost" if ws == "expired" else ("recoverable" if not last or last >= t else "lost")
        if not last:
            tot["window_unknown"] += int(cents)
        key = (grp or "Unknown", str(carc or "?"), str(svc or "")[:7])
        by[key][part] += int(cents)
        by[key]["items"] += 1
        tot[part] += int(cents)
        tot["items"] += 1
    rows = sorted(({"payer_group": k[0], "reason": k[1], "month": k[2], "recoverable_cents": v["recoverable"],
                    "lost_cents": v["lost"], "items": v["items"]} for k, v in by.items()),
                  key=lambda r: -(r["recoverable_cents"] + r["lost_cents"]))
    money = meta_get(conn, K_MONEY, {}) or {}
    ledger_wo = (money.get("conservation") or {}).get("totals_since", {}).get("wo_at_posting")
    on_items = _written_off_on_items(conn)
    out = {"at": now_of(), "today": t, "week": _week_of(t), "cents": tot["recoverable"] + tot["lost"],
           "recoverable_cents": tot["recoverable"], "lost_cents": tot["lost"], "items": tot["items"], "n": tot["items"],
           "window_from_payer_cents": tot["window_from_payer"], "window_unknown_cents": tot["window_unknown"],
           "by_payer": _top(rows, "payer_group"), "by_reason": _top(rows, "reason"), "by_month": _top(rows, "month"),
           "rows": rows[:200], "ledger_written_off_at_posting_cents": ledger_wo, "items_written_off_cents": on_items,
           "with_no_item_cents": max(0, int(ledger_wo) - on_items) if isinstance(ledger_wo, int) else None}
    # rule 2's other half (guard A): what a person settled by a write-off in EMA, decided so never given up, counted beside
    # it every week with what can still be recovered (remitwatch.settled.staff_figure)
    from .settled import staff_figure
    staff = staff_figure(conn, t)
    out["by_staff"] = staff
    if save:
        prev = meta_get(conn, K_GIVEN_UP, {}) or {}
        weeks = [w for w in (prev.get("weeks") or []) if w.get("week") != out["week"]]
        weeks.append({"week": out["week"], "cents": out["cents"], "recoverable_cents": out["recoverable_cents"],
                      "lost_cents": out["lost_cents"], "items": out["items"], "staff_cents": staff["cents"],
                      "staff_recoverable_cents": staff["recoverable_cents"], "staff_items": staff["items"]})
        out["weeks"] = sorted(weeks, key=lambda w: w["week"])[-26:]
        meta_set(conn, K_GIVEN_UP, out)
    return out


def _written_off_on_items(conn: sqlite3.Connection) -> int:
    """The dollars written off at posting on 2025+ service that RemitWatch has an item for, whatever the item's status or
    whether it is listed (a person let it go, a policy accepts it, it is kept stale): each service (bill, date, code) once,
    at its largest write-off, so two items on one line are not counted twice."""
    cols = set(_cols(conn, "findings"))
    if not {"written_off_cents", "written_off_when"} <= cols:
        return 0
    per: dict[tuple, int] = {}
    for fid, pcn, svc, code, cents in conn.execute(
            """SELECT finding_id, patient_control_number, service_date, procedure_code, written_off_cents FROM findings
               WHERE COALESCE(written_off_cents, 0) > 0 AND written_off_when = 'at_posting' AND service_date >= ?""", (SERVICE_FROM,)):
        k = (bill_of(pcn), str(svc or "")[:10], code) if pcn else (fid,)
        per[k] = max(per.get(k, 0), int(cents or 0))
    return sum(per.values())


def _top(rows: list[dict], key: str, k: int = 15) -> list[dict]:
    agg: dict[str, Counter] = defaultdict(Counter)
    for r in rows:
        a = agg[r[key]]
        a["recoverable_cents"] += r["recoverable_cents"]
        a["lost_cents"] += r["lost_cents"]
        a["items"] += r["items"]
    return sorted(({key: name, **dict(v)} for name, v in agg.items()),
                  key=lambda x: -(x["recoverable_cents"] + x["lost_cents"]))[:k]


def blindness(conn: sqlite3.Connection, *, today: Any = None, save: bool = True) -> dict:
    """What the app cannot see, since when, and the dollars of claims it cannot check. The 835 feed: claims billed to
    insurance since the newest remittance with no payer's answer on file (their charges, line by line from the store's
    EMA lines, leaving out each line whose answer EMA posted; else EMA's monthly totals, prorated, marked 'about'). EMA's
    reports: the items to work whose 'already worked or paid in EMA' check rests on a report older than its limit. One
    banner sentence for every page; never 'all clear' while blind."""
    t = today_of(today)
    sources, feeds = [], []
    newest = None
    if _has_table(conn, "transactions"):
        newest = conn.execute("SELECT MAX(payment_date) FROM transactions WHERE COALESCE(superseded, 0) = 0").fetchone()[0]
    days = _days(newest, t) if newest else None
    limit = _int_setting("REMITWATCH_STALE_DAYS", STALE_835_DAYS)
    if newest:
        feeds.append({"feed": "835", "label": "Remittances (835)", "since": str(newest)[:10], "days": days,
                      "stale": days is not None and days > limit})
    if newest and days is not None and days > limit:
        cents, about = _charges_since(conn, newest, t)
        sources.append({"source": "835", "since": newest, "days": days, "cents": cents, "about": about,
                        "text": f"No remittance since {newest} ({days} days): {'about ' if about else ''}{usd0(cents)} billed since "
                                "then has no payer's answer on file (no 835, and none posted in EMA). RemitWatch sees only what "
                                "EMA posted for it."})
    if _has_table(conn, "ema_report_files") and conn.execute("SELECT 1 FROM ema_report_files LIMIT 1").fetchone():
        try:
            from .ema_checks import freshness
            fr = freshness(conn, t)
        except Exception:          # noqa: BLE001  (no freshness: say nothing rather than guess)
            fr = {}
        stale = []
        for key, label, lim in (("production", "Production report", STALE_PRODUCTION_DAYS), ("ar", "A/R report", STALE_AR_DAYS)):
            d = fr.get(f"{key}_days")
            if d is None:
                continue
            feeds.append({"feed": key, "label": f"EMA's {label}", "since": str(fr.get(f"{key}_as_of") or "")[:10] or None,
                          "days": d, "stale": d > lim})
            if d > lim:
                stale.append((key, label, fr.get(f"{key}_as_of"), d))
        if stale:
            cols = set(_cols(conn, "findings"))
            ws = "work_state = 'work_now'" if "work_state" in cols else "status = 'open'"
            # the items a biller works (the Work now tile's count beside it): the owner's work (detect.OWNER_WORK_SIGNALS) is
            # a contract question nobody posts or works in EMA
            from .detect import owner_work_sql
            n, cents = conn.execute(f"""SELECT COUNT(*), COALESCE(SUM(shortfall_cents), 0) FROM findings
                                       WHERE COALESCE(stale, 0) = 0 AND {ws}
                                         AND category IN ('denial','bundling','downcoding','underpayment') AND NOT {owner_work_sql()}""").fetchone()
            for key, label, as_of, d in stale:
                sources.append({"source": key, "since": as_of, "days": d, "cents": cents, "items": n, "about": False,
                                "text": f"EMA's {label} is {d} days old (as of {as_of}): for {_n(n, 'item')} to work ({usd0(cents)}) "
                                        "RemitWatch cannot see whether someone worked or posted them in EMA since."})
    # the dollars the site cannot check: the charges with no payer answer, plus the items to work once (both EMA reports
    # being old concerns the same items)
    cents = sum(int(x["cents"] or 0) for x in sources if x["source"] == "835") + \
        max([int(x["cents"] or 0) for x in sources if x["source"] != "835"], default=0)
    banner_text = " ".join(x["text"] for x in sources) if sources else None
    out = {"at": now_of(), "today": t, "blind": bool(sources), "sources": sources, "banner": banner_text,
           "feeds": feeds, "cents": cents, "lines": [x["text"] for x in sources], "basis": banner_text,
           "since": min((str(x["since"])[:10] for x in sources if x.get("since")), default=None)}
    if save:
        meta_set(conn, K_BLIND, out)
    return out


def _charges_since(conn: sqlite3.Connection, newest: str, today: str) -> tuple[int, bool]:
    """Charges billed to insurance for services after the newest remittance that have no payer's answer on file: from the
    store's EMA lines, line by line (a line whose insurer's answer EMA posted, a payment or a denial, is not blind; the
    summary keeps every line), exact; else EMA's monthly charges (the ledger's cells when the money check has run, else
    ema_months), the newest remittance's month prorated by days: 'about', and they cannot tell an answered claim from
    one with none."""
    if _has_table(conn, "ema_lines") and conn.execute("SELECT 1 FROM ema_lines LIMIT 1").fetchone():
        cols = set(_cols(conn, "ema_lines"))
        if {"svc", "charges"} <= cols:
            # a line the insurer answered, as the never-answered rule reads it (a bare $0 row under a check is no answer)
            from .ema_checks import line_answered_sql
            need = {"ins_paid", "contractual", "noncontractual", "allowed", "ins_answer_rows", "zero_pay_rows"}
            no_answer = (f"NOT {line_answered_sql('ema_lines')}" if need <= cols else
                         "COALESCE(ins_answer_rows, 0) = 0" if "ins_answer_rows" in cols else "1")
            to_ins = "COALESCE(ins_charges, 0) > 0" if "ins_charges" in cols else "1"
            n = conn.execute(f"""SELECT COALESCE(SUM(charges), 0) FROM ema_lines WHERE svc > ? AND {to_ins} AND {no_answer}""",
                             (str(newest)[:10],)).fetchone()[0]
            return int(n or 0), False
    month = newest[:7]
    try:
        d = _d(newest)
        import calendar
        last = calendar.monthrange(d.year, d.month)[1]
        share = max(0.0, (last - d.day) / last)
    except Exception:          # noqa: BLE001
        share = 0.0
    if _has_table(conn, "selfcheck_money") and conn.execute("SELECT 1 FROM selfcheck_money LIMIT 1").fetchone():
        tot = 0.0
        for m, cents in conn.execute("SELECT month, SUM(cents) FROM selfcheck_money WHERE measure='charges' AND month >= ? GROUP BY 1",
                                     (month,)):
            tot += (cents or 0) * (share if m == month else 1.0)
        return int(tot), True
    if _has_table(conn, "ema_months"):
        tot = 0.0
        for m, cents in conn.execute("SELECT month, SUM(cents) FROM ema_months WHERE measure='charges' AND month >= ? GROUP BY 1",
                                     (month,)):
            tot += (cents or 0) * (share if m == month else 1.0)
        return int(tot), True
    return 0, True


def scoreboard(conn: sqlite3.Connection, *, today: Any = None) -> dict:
    """G's figures for the Results tab (unit R owns the page and the attribution): money given up without a decision (by
    week), money lost to deadlines (items that expired while Work now, by week), money at risk (Work now items due within
    14 days), the self-audit's gaps and possibly wasted work (by week), and the track record."""
    t = today_of(today)
    cols = set(_cols(conn, "findings"))
    ws = "work_state = 'work_now'" if "work_state" in cols else "status = 'open'"
    risk = conn.execute(f"""SELECT COUNT(*), COALESCE(SUM(shortfall_cents), 0) FROM findings WHERE COALESCE(stale, 0) = 0 AND {ws}
                            AND category IN ('denial','bundling','downcoding','underpayment')
                            AND appeal_deadline >= ? AND appeal_deadline <= ?""", (t, _add(t, 14))).fetchone() \
        if "appeal_deadline" in cols else (0, 0)
    gu = meta_get(conn, K_GIVEN_UP, {}) or {}
    tr = meta_get(conn, K_TRACK, {}) or {}
    au = meta_get(conn, K_AUDIT, {}) or {}
    return {"at": now_of(), "today": t, "at_risk_14": {"n": risk[0], "cents": risk[1]},
            "given_up": {"cents": gu.get("cents"), "recoverable_cents": gu.get("recoverable_cents"), "weeks": gu.get("weeks") or []},
            "lost_to_deadlines": [{"week": w["week"], "n": w["missed_n"], "cents": w["missed_cents"]} for w in tr.get("weeks") or []],
            "audit": {"gaps_cents": (au.get("latest") or {}).get("gaps_cents"), "wasted_n": (au.get("latest") or {}).get("wasted_n"),
                      "weeks": au.get("weeks") or []},
            "track": {k: tr.get(k) for k in ("closure_error_rate", "closures", "reopened", "waits", "let_go_paid")}}


# =====================================================================================================================
# 12. Recovery rates by pattern (every answer the store holds: the 835 archive and EMA's books) and each item's value
# =====================================================================================================================
def _denial_cases(conn: sqlite3.Connection, newest: str, med: dict | None = None) -> list[tuple]:
    """Every matured denial in the 835 archive: a line its payer answered as primary with nothing paid and a denial reason
    (CO, OA or PI, not a routine reduction), and whether the same bill, date and code was paid later (any payer, net of
    reversals), how much and how soon. Rows: (payer group, code, modifier, reason, expected cents, later paid cents,
    days to the payment or None). `med`: _usual_rates(conn, since=None), when the caller has it."""
    mature = _add(newest, -RATE_MATURE_DAYS) or newest
    conn.execute("DROP TABLE IF EXISTS temp.sc_den")
    conn.execute("""CREATE TEMP TABLE sc_den AS
                    SELECT a.line_key AS line_key, MAX(a.reason_code) AS carc, SUM(a.amount_cents) AS cents
                    FROM adjustments a WHERE a.line_key IS NOT NULL AND a.group_code IN ('CO','OA','PI') AND a.amount_cents > 0
                      AND a.reason_code NOT IN (""" + ",".join(f"'{c}'" for c in sorted(ROUTINE_CARCS)) + """)
                    GROUP BY a.line_key""")
    conn.execute("CREATE INDEX temp.ix_sc_den ON sc_den(line_key)")
    bill = _bill_sql("l.patient_control_number")
    conn.execute("DROP TABLE IF EXISTS temp.sc_pay")
    conn.execute(f"""CREATE TEMP TABLE sc_pay AS
                     SELECT {bill} AS bill, l.service_date AS svc, COALESCE(l.original_procedure_code, l.procedure_code) AS code,
                            l.payment_date AS paid_on, COALESCE(l.paid_cents, 0) AS paid
                     FROM lines l JOIN transactions t ON t.transaction_key = l.transaction_key
                     WHERE COALESCE(t.superseded, 0) = 0 AND COALESCE(l.paid_cents, 0) <> 0
                       AND l.claim_status_code IN ('1','2','3','19','20','21','22')""")
    conn.execute("CREATE INDEX temp.ix_sc_pay ON sc_pay(bill, svc, code)")
    rows = conn.execute(f"""SELECT l.line_key, l.patient_control_number, {bill}, l.service_date,
                                   COALESCE(l.original_procedure_code, l.procedure_code), l.modifiers, l.payment_date,
                                   l.payer_name, c.claim_filing_indicator, d.carc, COALESCE(l.charge_cents, 0)
                            FROM lines l JOIN sc_den d ON d.line_key = l.line_key
                            JOIN claims c ON c.claim_key = l.claim_key
                            JOIN transactions t ON t.transaction_key = l.transaction_key
                            WHERE COALESCE(t.superseded, 0) = 0 AND l.claim_status_code IN ('1','19')
                              AND COALESCE(l.paid_cents, 0) = 0 AND COALESCE(l.charge_cents, 0) > 0
                              AND l.payment_date <= ?""", (mature,)).fetchall()
    med = med if med is not None else _usual_rates(conn, since=None)
    out = []
    for lk, pcn, b, svc, code, mods, paid_on, name, cfi, carc, charge in rows:
        grp = _group_kind(name, cfi)[0]
        later = conn.execute("SELECT paid_on, paid FROM sc_pay WHERE bill = ? AND svc = ? AND code = ? AND paid_on > ? ORDER BY paid_on",
                             (b, svc, code, paid_on)).fetchall()
        net = sum(p for _d2, p in later)
        first = next((d2 for d2, p in later if p > 0), None)
        exp = med.get((grp, code)) or (net if net > 0 else None) or int(charge * 0.4)
        mod = ""
        if mods:
            try:
                ml = json.loads(mods) if str(mods).startswith("[") else str(mods).split(",")
                mod = str(ml[0]).strip() if ml else ""
            except (TypeError, ValueError):
                mod = ""
        out.append((grp, code, mod, str(carc), int(exp), max(0, int(net)), _days(paid_on, first) if first and net > 0 else None))
    conn.execute("DROP TABLE IF EXISTS temp.sc_den")
    conn.execute("DROP TABLE IF EXISTS temp.sc_pay")
    return out


def _ema_denial_cases(conn: sqlite3.Connection, med: dict) -> list[tuple]:
    """Every matured denial only EMA's books hold, as _denial_cases' rows (modifier '': EMA's lines carry none): an EMA
    claim line its primary payer denied for a reason of its own (CO, OA or PI, not a routine reduction, netting to at
    least ema_checks.DENIAL_MIN) with no insurance money on the line up to that day, and the insurance money posted after
    the denial on the line, or on another of EMA's claims for the same patient, date and code (a claim sent again). A
    denial EMA posted and then took back (two rows or more of the reason, netting under DENIAL_MIN) counts when insurance
    money followed it: the payer overturned it and paid, an answer recovered, as the 835 archive counts the denial line
    and its later payment (counted only while it stands, the wins of an appeal would never show). Taken back with
    nothing paid after it, it decides nothing: a posting corrected, or the amount moved to the patient.
    Only a line no remittance answers counts (C5's ground, ema_checks.ema_denials): no 835 line for its bill, date and
    code and no 835 denial of its whole claim that day; no 835 line for its patient, date and code; no check on its EMA
    claim that an 835 carries. Any of these means the 835 archive holds the answer, and _denial_cases counts it there:
    one answer is never counted twice. Mature: denied RATE_MATURE_DAYS or more before the newest posting EMA's books
    show (their own clock: the books can run behind the remittances, or ahead of them). The payer group is the denying
    payer's in EMA's vocabulary (ema_reports.payer_group_of), as its EMA_DENIED item names it."""
    if not all(_has_table(conn, t) for t in ("ema_lines", "ema_line_reasons", "ema_line_payments")):
        return []
    newest = conn.execute("SELECT MAX(last_posted) FROM ema_lines").fetchone()[0]
    mature = _add(newest, -RATE_MATURE_DAYS)
    if not mature:
        return []
    from . import ema_checks as ec
    from . import ema_reports as er
    ec._prepare(conn)                   # rw_bill and rw_name_key, which the 835 lookups below use
    lines: dict[tuple, tuple] = {}
    # every line a payer's own reason was posted on (the ledger's first non-routine adjustment), standing or taken back
    for link, svc, cpt, bill, how, nk, fac, grp, charge in conn.execute(
            """SELECT link, svc, cpt, bill, map_method, name_key, COALESCE(facility, 0), payer_group, COALESCE(charges, 0)
               FROM ema_lines WHERE link IS NOT NULL AND (COALESCE(flags, 0) & 17) = 0
                 AND COALESCE(status_class, '') <> 'void' AND COALESCE(charges, 0) > 100
                 AND denial_first_posted IS NOT NULL AND denial_first_posted <= ?""", (mature,)):
        lines[(link, svc, cpt)] = (bill if bill and how != "conflict" else None, nk, int(fac or 0), grp, int(charge or 0))
    if not lines:
        return []
    skip = ROUTINE_CARCS | ec.C5_SKIP_CODES
    reasons: dict[tuple, dict] = defaultdict(dict)      # line -> {(group, reason, payer): [net cents, first posted, rows]}
    pays: dict[tuple, list] = defaultdict(list)         # line -> [(posted, insurance cents)]
    carried: set = set()                                # EMA claims one of whose checks an 835 carries
    matched = (" OR y.check_no IN (SELECT check_no FROM ema_checks WHERE match IN ('exact', 'loose') OR cause = 'misnumbered')"
               if _has_table(conn, "ema_checks") else "")
    for part in ec._chunks(sorted(lines)):
        ec._temp(conn, "sc_el", ["link INTEGER", "svc TEXT", "cpt TEXT"], part, ["link, svc, cpt"])
        for link, svc, cpt, g, carc, cls, payer, cents, first, n_rows in conn.execute(
                """SELECT z.link, z.svc, z.cpt, z.grp, z.code, z.reason_class, z.payer,
                          COALESCE(z.contractual, 0) + COALESCE(z.noncontractual, 0), z.first_posted, COALESCE(z.rows, 0)
                   FROM temp.sc_el x JOIN ema_line_reasons z ON z.link = x.link AND z.svc = x.svc AND z.cpt = x.cpt
                   WHERE z.grp IN ('CO', 'OA', 'PI')"""):
            if cls in ec.ROUTINE_CLASSES or str(carc or "") in skip:
                continue
            r = reasons[(link, svc, cpt)].setdefault((g, str(carc or ""), payer or ""), [0, None, 0])
            r[0] += int(cents or 0)
            r[2] += int(n_rows or 0)
            if first and (r[1] is None or first < r[1]):
                r[1] = first
        for link, svc, cpt, posted, cents in conn.execute(
                """SELECT y.link, y.svc, y.cpt, y.posted, SUM(COALESCE(y.ins_paid, 0)) FROM temp.sc_el x
                   JOIN ema_line_payments y ON y.link = x.link AND y.svc = x.svc AND y.cpt = x.cpt
                   WHERE COALESCE(y.ins_paid, 0) <> 0 GROUP BY y.link, y.svc, y.cpt, y.posted"""):
            pays[(link, svc, cpt)].append((posted or "", int(cents or 0)))
        for (link,) in conn.execute(f"""SELECT DISTINCT y.link FROM ema_line_payments y
                                        WHERE y.link IN (SELECT link FROM temp.sc_el) AND (y.in_835 = 1{matched})"""):
            carried.add(link)
    ec._drop(conn, "sc_el")
    group_of: dict[str, str] = {}
    todo: list[tuple] = []
    for key, by in reasons.items():
        if key[0] in carried:
            continue
        back = sum(v[0] for v in by.values()) < ec.DENIAL_MIN
        if not back:
            # the reason that makes the denial (the most money), dated by the reasons still standing, as C5 dates its item
            (_g, carc, payer), _v = max(by.items(), key=lambda kv: (kv[1][0], str(kv[0])))
            first = (min((v[1] for v in by.values() if v[0] > 0 and v[1]), default=None)
                     or min((v[1] for v in by.values() if v[1]), default=None))
        else:
            # taken back: a reason posted and reversed (two rows or more; one $0 row is no denial), dated by its first posting
            gone = [kv for kv in by.items() if kv[1][2] >= 2 and kv[1][1]]
            if not gone:
                continue
            (_g, carc, payer), (_c, first, _n) = min(gone, key=lambda kv: (kv[1][1], str(kv[0])))
        if not first or first > mature:
            continue
        bill, nk, fac, lgrp, charge = lines[key]
        if payer and payer not in group_of:
            group_of[payer] = er.payer_group_of(conn, payer)[0]
        dgrp = (group_of.get(payer) if payer else None) or lgrp or "Unknown"
        # answered as the primary payer, as the 835 cases are (claim status 1 or 19): a second payer's denial of the share
        # the first payer left says nothing of whether the payer pays the code
        if lgrp and lgrp != "Unknown" and not ec._same_payer(dgrp, lgrp):
            continue
        # paid on the day it was denied, or before: a reduction of a paid line, not a denial with nothing paid
        if sum(c for d, c in pays.get(key, ()) if d <= first) > 0:
            continue
        todo.append((key, bill, nk, fac, dgrp, carc, first, charge, back))
    by_bill = ec._lines_835_by_bill(conn, {t[1] for t in todo if t[1]})

    def billed(t: tuple) -> bool:
        svc, cpt, got = t[0][1], t[0][2], by_bill.get(t[1]) or ()
        return (any(x[0] == svc and cpt in (x[1], x[2]) for x in got)
                or any(x[3] == "4" and (x[0] == svc or x[0] is None) for x in got))
    todo = [t for t in todo if not (t[1] and billed(t))]
    # the patient, date and code of a professional line (the ASC's facility claims share them with their twin, so they
    # are judged by their own checks, as C5 does): a claim sent again under another bill, answered on an 835
    pdc = {(t[2], t[0][1], t[0][2]) for t in todo if t[2] is not None and not t[3]}
    seen = ec._name_day_codes_835(conn, pdc)
    todo = [t for t in todo if not (t[2] is not None and not t[3] and (t[2], t[0][1], t[0][2]) in seen)]
    pdc = {(t[2], t[0][1], t[0][2]) for t in todo if t[2] is not None and not t[3]}
    other: dict[tuple, list] = defaultdict(list)        # (name key, date, code) -> [(EMA claim, posted, cents)]
    if pdc:
        fac_join = "LEFT JOIN ema_link_map m ON m.link = y.link" if _has_table(conn, "ema_link_map") else ""
        fac_out = "AND COALESCE(m.facility, 0) = 0" if fac_join else ""
        for part in ec._chunks(sorted({k[0] for k in pdc})):
            ec._temp(conn, "sc_nk", ["name_key INTEGER PRIMARY KEY"], [(x,) for x in part])
            for nk, svc, cpt, link, posted, cents in conn.execute(
                    f"""SELECT y.name_key, y.svc, y.cpt, y.link, y.posted, SUM(COALESCE(y.ins_paid, 0)) FROM ema_line_payments y
                        {fac_join} WHERE y.name_key IN (SELECT name_key FROM temp.sc_nk) AND COALESCE(y.ins_paid, 0) <> 0 {fac_out}
                        GROUP BY y.name_key, y.svc, y.cpt, y.link, y.posted"""):
                if (nk, svc, cpt) in pdc:
                    other[(nk, svc, cpt)].append((link, posted or "", int(cents or 0)))
        ec._drop(conn, "sc_nk")
    out = []
    for (link, svc, cpt), _bill, nk, fac, dgrp, carc, first, charge, back in todo:
        after = [(d, c) for d, c in pays.get((link, svc, cpt), ()) if d > first]
        if nk is not None and not fac:
            after += [(d, c) for lk2, d, c in other.get((nk, svc, cpt), ()) if lk2 != link and d > first]
        net = sum(c for _d, c in after)
        if back and net <= 0:
            continue                    # taken back with nothing paid after it: a correction, or the patient's share
        paid_on = min((d for d, c in after if c > 0), default=None)
        exp = med.get((dgrp, cpt)) or (net if net > 0 else None) or int(charge * 0.4)
        out.append((dgrp, cpt, "", carc, int(exp), max(0, int(net)), _days(first, paid_on) if paid_on and net > 0 else None))
    return out


def _answers(x: Any) -> int | None:
    """A count the run's evidence holds (JSON it wrote itself): 0 when it is missing, None when it is not a count (text,
    true or false, a negative number), so that pair decides nothing."""
    if x is None:
        return 0
    return x if isinstance(x, int) and not isinstance(x, bool) and x >= 0 else None


def _rate_facts(conn: sqlite3.Connection) -> dict:
    """The run's "why not paid" facts (remitwatch.rarely_paid's evidence, meta rarely_paid:why, which the detection run
    writes before its save) as the payer's own count for each pair, as the item drawer's "Why <payer> does not pay <code>"
    block shows it: the remittance lines the payer answered as the primary payer and the ones it paid, or the rows of
    EMA's books it answered and paid, whichever holds more answers (the remittances' on a tie; a payer whose remittances
    never reach the store has EMA's only). {pattern key: {'n', 'paid', 'source': '835' | 'ema', 'from', 'to', 'widened':
    the groups the remittances' count took in}}; {} when the run kept none."""
    from . import rarely_paid as rp
    got = meta_get(conn, rp.WHY_META, {})
    pairs = got.get("pairs") if isinstance(got, dict) else None
    out: dict[str, dict] = {}
    for key, ev in (pairs.items() if isinstance(pairs, dict) else ()):
        if not isinstance(ev, dict):
            continue
        ema = ev.get("ema")
        if ema is not None and not isinstance(ema, dict):
            continue
        counts = [_answers(ev.get("answered")), _answers(ev.get("paid")), _answers((ema or {}).get("answered")),
                  _answers((ema or {}).get("paid"))]
        if None in counts:
            continue
        n835, p835, nema, pema = counts
        if p835 > n835 or pema > nema:
            continue                    # more paid than answered: not the run's own count
        src, n, p = ("835", n835, p835) if n835 >= nema else ("ema", nema, pema)
        if n <= 0:
            continue
        wide = [g for g in ev.get("groups") or [] if isinstance(g, str)] if src == "835" and ev.get("widened") is True else []
        out[str(key)] = {"n": n, "paid": p, "source": src, "from": ev.get("from"), "to": ev.get("to"), "widened": wide}
    return out


def recovery_rates(conn: sqlite3.Connection, *, save: bool = True) -> dict:
    """The share of denied dollars later paid, by pattern, from every answer the store holds: the 835 archive's denials
    (_denial_cases) and the denials only EMA's books show (_ema_denial_cases: a payer whose remittances never reach the
    store, a remittance that is missing), each answer counted once. Levels: payer group x code x reason x modifier, payer
    group x code x reason, payer group x code, payer group x reason, reason, and all denials, each with the cases it rests
    on, how many of them EMA's books hold (ema_n) and the median days to the payment. A pattern needs RATE_MIN_CASES
    cases; expected_value falls back level by level and says so. Beside them, the run's "why not paid" facts as the
    payer's own count for each pair (_rate_facts). Returns {'levels': {level: {key: {...}}}, 'all': {...}, 'facts',
    'sources': {'835': cases, 'ema': cases}, 'newest', 'cases', 'at'}; a summary goes to meta selfcheck:rates."""
    out: dict = {"levels": {"gcrm": {}, "gcr": {}, "gc": {}, "gr": {}, "r": {}}, "all": None, "cases": 0, "at": now_of(),
                 "sources": {"835": 0, "ema": 0}, "facts": _rate_facts(conn)}
    has835 = _has_table(conn, "lines") and _has_table(conn, "adjustments")
    newest = (conn.execute("SELECT MAX(payment_date) FROM transactions WHERE COALESCE(superseded, 0) = 0").fetchone()[0]
              if has835 and _has_table(conn, "transactions") else None)
    med = _usual_rates(conn, since=None) if has835 and _has_table(conn, "claims") else {}
    cases = [c + ("835",) for c in _denial_cases(conn, newest, med)] if newest else []
    out["sources"]["835"] = len(cases)
    ema = _ema_denial_cases(conn, med)
    out["sources"]["ema"] = len(ema)
    cases += [c + ("ema",) for c in ema]
    if not newest and not ema:
        return out
    out["newest"] = newest
    acc: dict[str, dict[tuple, list]] = {lv: defaultdict(lambda: [0, 0, 0, 0, [], 0]) for lv in out["levels"]}
    allc = [0, 0, 0, 0, [], 0]

    def tally(a: list, exp: int, got: int, net: int, days: Any, src: str) -> None:
        a[0] += 1
        a[1] += exp
        a[2] += got
        a[3] += 1 if net > 0 else 0
        if days is not None:
            a[4].append(days)
        a[5] += 1 if src == "ema" else 0
    for grp, code, mod, carc, exp, net, days, src in cases:
        got = min(net, exp) if exp > 0 else 0
        keys = {"gcrm": (grp, code, carc, mod), "gcr": (grp, code, carc), "gc": (grp, code), "gr": (grp, carc), "r": (carc,)}
        for lv, k in keys.items():
            if lv == "gcrm" and not mod:
                continue
            tally(acc[lv][k], exp, got, net, days, src)
        tally(allc, exp, got, net, days, src)

    def pack(a: list) -> dict:
        return {"n": a[0], "denied_cents": a[1], "paid_cents": a[2], "paid_n": a[3],
                "rate": round(a[2] / a[1], 4) if a[1] > 0 else 0.0, "median_days": _pct(a[4], 50), "ema_n": a[5]}
    for lv in acc:
        out["levels"][lv] = {"|".join(str(x or "") for x in k): pack(v) for k, v in acc[lv].items()}
    out["all"] = pack(allc)
    out["cases"] = allc[0]
    if save:
        top = sorted(((k, v) for k, v in out["levels"]["gcr"].items() if v["n"] >= RATE_MIN_CASES), key=lambda kv: -kv[1]["denied_cents"])[:40]
        meta_set(conn, K_RATES, {"at": out["at"], "newest": newest, "cases": out["cases"], "all": out["all"],
                                 "patterns": len([1 for v in out["levels"]["gcr"].values() if v["n"] >= RATE_MIN_CASES]),
                                 "top": [{"pattern": k, **v} for k, v in top], "sources": out["sources"],
                                 "facts": len(out["facts"])})
    return out


LEVEL_WORDS = {"gcrm": "payer group x code x reason x modifier", "gcr": "payer group x code x reason", "gc": "payer group x code",
               "gr": "payer group x reason", "r": "reason", "all": "all denials", "facts": "payer group x code, all answers",
               "codes": "each unpaid code of the claim"}
NO_HISTORY_WORDS = ("No recovery history for this kind of item (a short payment, an unanswered claim or a contract question): "
                    "ranked by its full dollars")
NO_DENIALS_WORDS = "No denial history on file yet: ranked by its full dollars"
NO_REASON_WORDS = "EMA shows no reason for this denial"
# the levels whose rate is the same for every code of an item (the payer's reason on any code, every payer's reason, all
# denials, none): a whole claim's codes that share one are told once
CODE_FREE_LEVELS = (None, "gr", "r", "all")


def _from_ema_words(v: dict) -> str:
    """Where a level's cases are: said when EMA's books hold some of them (a person checks those in EMA, not the 835s)."""
    e, n = int(v.get("ema_n") or 0), int(v.get("n") or 0)
    if e <= 0:
        return ""
    return ", all from EMA's books" if e >= n else f", {e:,} of them from EMA's books"


def _level_words(level: str, v: dict, grp: str, code: str, carc: str, mod: str) -> str:
    """A level's rate in words, naming whose count it is: the payer's own denials, or every payer's for a reason."""
    if level in ("r", "all"):
        head = (f"reason: all payers later paid {v['paid_n']:,} of {v['n']:,} of their denials for reason {carc}" if level == "r"
                else f"all denials: {v['paid_n']:,} of {v['n']:,} later paid")
    else:
        what = ((f" of {code}" if level != "gr" and code else "") + (f" with modifier {mod}" if level == "gcrm" else "")
                + (f" for reason {carc}" if level != "gc" else ""))
        head = f"{LEVEL_WORDS[level]}: {grp or 'this payer'} later paid {v['paid_n']:,} of {v['n']:,} of its denials{what}"
    return f"{head} ({v['rate']:.0%} of their dollars){_from_ema_words(v)}"


def _item_facts(item: dict, grp: str, code: str, rates: dict) -> dict | None:
    """The run's own count for the item's payer and code (_rate_facts), when its drawer shows that pair's "Why <payer>
    does not pay <code>" block: the pair rarely_paid.item_codes gives for the code the item is ranked by."""
    facts = (rates or {}).get("facts") or {}
    if not facts or not grp or not code:
        return None
    from . import rarely_paid as rp
    want = code.strip().upper()
    for c, day in rp.item_codes(item):
        if c == want:
            return facts.get(rp.pattern_key(grp, c, day))
    return None


def _facts_words(fact: dict, grp: str, code: str) -> str:
    """The payer's own count in the drawer's words and numbers (rarely_paid.evidence_words): who, how many answers, how
    many paid, from which books, for which services."""
    from . import rarely_paid as rp
    n, p = fact["n"], fact["paid"]
    who = grp or "this payer"
    if fact.get("widened"):
        who += f" (with {', '.join(g for g in fact['widened'] if g != grp) or 'its other plans'})"
    when = rp.period_words({"from": fact.get("from"), "to": fact.get("to")}) or f"from {rp.SINCE}"
    books = "EMA's books" if fact.get("source") == "ema" else "its remittances"
    return f"{LEVEL_WORDS['facts']}: {who} paid {p:,} of {n:,} of its answers to {code} ({rp._pct(p, n)}; {books}, services {when})"


def _own_words(who: str, counts: list[tuple[str, int]], carc: str = "", k_reason: int = 0) -> str:
    """How few denials of its own the payer has where every payer's record decided: of the item's code, of each code of a
    whole claim, or for the reason when the item names no code."""
    def n(k: int) -> str:
        return f"{k:,} denial{'' if k == 1 else 's'}"
    if not counts:
        return f"{who} has {n(k_reason)} for reason {carc} on file, fewer than {RATE_MIN_CASES}"
    from . import rarely_paid as rp
    parts = [f"{n(counts[0][1])} of {counts[0][0]}"] + [f"{k:,} of {c}" for c, k in counts[1:]]
    return f"{who} has {rp._and(parts)} on file, fewer than {RATE_MIN_CASES}{' each' if len(counts) > 1 else ''}"


def _code_rate(grp: str, code: str, carc: str, mod: str, fact: dict | None, rates: dict, *, no_reason: bool = False) -> dict:
    """One code's recovery rate, in the order expected_value gives, with what its words need: {'rate' (None: its full
    dollars), 'level' (a LEVEL_WORDS key, or None), 'v' (the level's counts, or the run's facts), 'own' (the payer's own
    denials of the code where every payer's record decided), 'r_n' (every payer's denials for the reason, where all
    denials decided), 'words' (the basis of an item about this code alone)}. `fact`: the run's count of the payer's answers
    to the code, where the item's drawer shows it (rarely_paid's facts)."""
    from . import rarely_paid as rp
    if fact and rp.is_rare(fact["paid"], fact["n"]):
        return {"rate": round(fact["paid"] / fact["n"], 4), "level": "facts", "v": fact, "words": _facts_words(fact, grp, code)}
    if (not carc and not no_reason) or carc in ROUTINE_CARCS:
        return {"rate": None, "level": None, "words": NO_HISTORY_WORDS}
    lv = rates.get("levels") or {}
    tried: list[str] = []
    note = f"; {NO_REASON_WORDS}" if no_reason else ""

    def fell_back() -> str:
        return (f"; {' and '.join(tried)} had fewer than {RATE_MIN_CASES} cases" if tried else "") + note
    for level, key in (("gcrm", (grp, code, carc, mod)), ("gcr", (grp, code, carc)), ("gr", (grp, carc)), ("gc", (grp, code)),
                       ("facts", None)):
        if (level == "gcrm" and not mod) or (level in ("gcrm", "gcr", "gc") and not code) \
                or (no_reason and level in ("gcrm", "gcr", "gr")):
            continue
        if level == "facts":
            # the payer's own answers to the code, paid or not: its own record still, before any payer's but its own
            if fact and fact["n"] >= RATE_MIN_CASES:
                return {"rate": round(fact["paid"] / fact["n"], 4), "level": "facts", "v": fact,
                        "words": _facts_words(fact, grp, code) + fell_back()}
            continue
        v = (lv.get(level) or {}).get("|".join(key))
        if v and v["n"] >= RATE_MIN_CASES:
            return {"rate": v["rate"], "level": level, "v": v, "words": _level_words(level, v, grp, code, carc, mod) + fell_back()}
        tried.append(LEVEL_WORDS[level])
    # every payer's record, only now: the payer's own is too thin for the code (and the reason), and the words say so
    who = grp or "this payer"
    if code:
        k = int(((lv.get("gc") or {}).get(f"{grp}|{code}") or {}).get("n") or 0)
        own = _own_words(who, [(code, k)])
    else:
        k = int(((lv.get("gr") or {}).get(f"{grp}|{carc}") or {}).get("n") or 0)
        own = _own_words(who, [], carc, k)
    a = rates.get("all")
    if no_reason:
        # no reason to look up every payer's denials by: all of them
        if a and a.get("n"):
            return {"rate": a["rate"], "level": "all", "v": a, "own": k,
                    "words": f"{_level_words('all', a, grp, code, carc, mod)}; {NO_REASON_WORDS}, and {own}"}
        return {"rate": None, "level": None, "words": NO_DENIALS_WORDS}
    v = (lv.get("r") or {}).get(carc)
    if v and v["n"] >= RATE_MIN_CASES:
        return {"rate": v["rate"], "level": "r", "v": v, "own": k, "words": f"{_level_words('r', v, grp, code, carc, mod)}; {own}"}
    if a and a.get("n"):
        r_n = int((v or {}).get("n") or 0)
        return {"rate": a["rate"], "level": "all", "v": a, "own": k, "r_n": r_n,
                "words": f"{_level_words('all', a, grp, code, carc, mod)}; {own}, and every payer has {r_n:,} for reason {carc}"}
    return {"rate": None, "level": None, "words": NO_DENIALS_WORDS}


def is_whole_claim(item: dict) -> bool:
    """An item about a whole claim the payer denied (CLAIM_DENIED_UNPAID): a claim and no line, its codes only in its
    evidence (rarely_paid.item_codes). A denial only EMA saw carries its own code (its largest line's)."""
    return bool(item.get("claim_key")) and not item.get("line_key") and item.get("signal") != "EMA_DENIED"


def _pair_charge(charges: dict, code: str, day: str | None) -> int | None:
    """The claim's charge for one of its codes on a date (claim_charges: {(code, date): cents}). A line with no date of
    its own (its item's date stands for it among the item's codes) or on another date: the code's charges on the claim.
    None when the claim's lines on file do not hold the code; $0 when it charged nothing (that code brought no dollars)."""
    got = charges.get((code, day))
    if got is None:
        hits = [v for (c, _d), v in charges.items() if c == code]
        got = sum(hits) if hits else None
    return None if got is None else max(0, int(got))


def _code_clause(res: dict, carc: str) -> str:
    """One code's part of a whole claim's words, the payer named once before them ("its"): its count and whose it is."""
    lv, v = res.get("level"), res.get("v") or {}
    if lv == "facts":
        return f"paid {v['paid']:,} of {v['n']:,} of its answers" + (", EMA's books" if v.get("source") == "ema" else "")
    if lv in ("gcrm", "gcr", "gc"):
        return (f"later paid {v['paid_n']:,} of {v['n']:,} of its denials of it" + (f" for reason {carc}" if lv != "gc" else "")
                + _from_ema_words(v))
    if lv == "gr":
        return f"later paid {v['paid_n']:,} of {v['n']:,} of its denials for reason {carc}{_from_ema_words(v)}"
    if lv == "r":
        return (f"too few of its own: every payer later paid {v['paid_n']:,} of {v['n']:,} of their denials for reason {carc}"
                f"{_from_ema_words(v)}")
    if lv == "all":
        return f"too few of its own: {v['paid_n']:,} of {v['n']:,} of all denials later paid{_from_ema_words(v)}"
    return "no reason on the remittance: its full dollars" if not carc else "no recovery history for it: its full dollars"


def _cases(res: dict) -> int | None:
    """The past cases one code's rate rests on (_code_rate's level counts, or the run's facts): None without a rate."""
    if res.get("rate") is None:
        return None
    n = (res.get("v") or {}).get("n")
    return int(n) if isinstance(n, int) and not isinstance(n, bool) and n > 0 else None


def _claim_value(item: dict, dollars: int, grp: str, pairs: list[tuple[str, str | None]], carc: str,
                 rates: dict) -> tuple[int, float | None, str, int | None]:
    """A whole claim's denial: each unpaid code (rarely_paid.item_codes, the pairs the drawer's "Why <payer> does not pay
    <code>" blocks show) takes its own rate in expected_value's order, as an item about that code alone would, and the
    item is worth each code's share of its dollars at that rate. The shares follow the claim's charges for the codes
    (claim_charges, which apply_expected_values reads from the lines), else are even. A share nothing speaks for (no
    reason on the remittance, no history) counts at its full dollars, as such an item did. One rate in the same words for
    every code (one code, a code on two dates, the payer's reason on any code): those words; every payer's rate for every
    code: its words, naming each code's count of the payer's own; else one part per code, the largest share first. The
    fourth value is the past cases the rate rests on: one rate's own, else the fewest of the codes that have a rate (a mix
    is no surer than its least-known part)."""
    from . import rarely_paid as rp
    facts = rates.get("facts") or {}
    charges = item.get("claim_charges") or {}
    got = [(c, _code_rate(grp, c, carc, "", facts.get(rp.pattern_key(grp, c, d)), rates), _pair_charge(charges, c, d))
           for c, d in pairs]
    first = got[0][1]
    if all(r["rate"] is None for _c, r, _w in got) or all((r["rate"], r["words"]) == (first["rate"], first["words"])
                                                         for _c, r, _w in got):
        return (dollars, None, first["words"], None) if first["rate"] is None else (int(round(dollars * first["rate"])), first["rate"],
                                                                                    first["words"], _cases(first))
    who = grp or "this payer"
    if first["level"] in ("r", "all") and all((r["level"], r["rate"]) == (first["level"], first["rate"]) for _c, r, _w in got):
        counts = list(dict((c, int(r.get("own") or 0)) for c, r, _w in got).items())
        head = _level_words(first["level"], first["v"], grp, "", carc, "")
        words = f"{head}; {_own_words(who, counts)}" + (
            f", and every payer has {int(first.get('r_n') or 0):,} for reason {carc}" if first["level"] == "all" else "")
        return int(round(dollars * first["rate"])), first["rate"], words, _cases(first)
    # a code the claim's lines on file do not hold leaves no charge to split by: an even split, said so. A code the claim
    # charged nothing for brought no dollars, so it takes no share of them
    by_charge = all(w is not None for _c, _r, w in got) and sum(w or 0 for _c, _r, w in got) > 0
    weights = [(w or 0) if by_charge else 1 for _c, _r, w in got]
    total = sum(weights)
    rate = round(sum(wt * (r["rate"] if r["rate"] is not None else 1.0) for wt, (_c, r, _w) in zip(weights, got)) / total, 4)
    # one part per code, the largest share first; a rate that is the same on any code (the payer's reason, every payer's,
    # all denials, none) is told once for its codes, their shares added
    parts: dict[tuple, list] = {}
    for i in sorted(range(len(got)), key=lambda j: (-weights[j], got[j][0])):
        c, r, _w = got[i]
        lvl, v = r["level"], r.get("v") or {}
        pct = rp._pct(v["paid"], v["n"]) if lvl == "facts" else ("100%" if r["rate"] is None else f"{r['rate']:.0%}")
        body = _code_clause(r, carc)
        p = parts.setdefault((pct, body) if lvl in CODE_FREE_LEVELS else (c, pct, body), [[], 0.0, pct, body])
        if c not in p[0]:
            p[0].append(c)
        p[1] += dollars * weights[i] / total
    clauses = [f"{rp._and(codes)} {usd0(round(share))} at {pct} ({body})" for codes, share, pct, body in parts.values()]
    head = (f"{LEVEL_WORDS['codes']}: {who}'s own record unless said, its dollars split "
            f"{'by charge' if by_charge else 'evenly (no charges on file)'}; ")
    words, k = head + "; ".join(clauses), len(clauses)
    while len(words) > RATE_BASIS_CHARS and k > 1:
        # the item keeps the rate of every code; the words keep the largest shares that fit, and say how many are left out
        k -= 1
        rest = sum(len(p[0]) for p in list(parts.values())[k:])
        words = head + "; ".join(clauses[:k]) + f"; and {rest} more code{'' if rest == 1 else 's'}"
    known = [n for n in (_cases(r) for _c, r, _w in got) if n is not None]
    return int(round(dollars * rate)), rate, words, (min(known) if known else None)


def _sized_in_part(item: dict, dollars: int) -> str | None:
    """The rank's words for a claim no payer answered that a yardstick sizes only in part (detect's 'unsized_lines': the
    lines nothing prices, with their charges): its dollars count only the lines that have one and it is ranked by those (an
    unknown is ranked low, never sized up: rule 4), the lines it leaves out named with their charges (rule 1). None for any
    other item. The checker's finding of 2026-12-02 (ee491fbf): such a claim was ranked as if fully sized."""
    if item.get("signal") not in CLAIM_SIGNALS or '"unsized_lines"' not in str(item.get("evidence") or ""):
        return None
    left = [x for x in _ev(item.get("evidence")).get("unsized_lines") or [] if isinstance(x, list) and x and x[0]]
    if not left:
        return None
    named = ", ".join(f"{x[0]} (billed {usd(x[2])})" if len(x) > 2 and isinstance(x[2], (int, float)) and not isinstance(x[2], bool)
                      else f"{x[0]} (charge not known)"
                      for x in left[:4]) + (f" and {len(left) - 4} more" if len(left) > 4 else "")
    return (f"Sized in part: nothing prices {named} at this payer, so its {usd(dollars)} counts only the lines that have a "
            "yardstick and it is ranked by those; the claim may be worth more")


def expected_value(item: dict, rates: dict) -> tuple[int, float | None, str]:
    """(expected value in cents, the recovery rate, its basis) for an item: expected_value_cases without the cases."""
    return expected_value_cases(item, rates)[:3]


def expected_value_cases(item: dict, rates: dict) -> tuple[int, float | None, str, int | None]:
    """(expected value in cents, the recovery rate, its basis, the past cases the rate rests on) for an item: its dollars at stake x the share of denied
    dollars its pattern later recovered, the basis naming the level, whose count it is and any fallback. In this order:
      1. the run's own count for the payer and code (rarely_paid's facts, the item drawer's "Why <payer> does not pay
         <code>") when it says the payer almost never pays the code (rarely_paid.is_rare): the rate is that count and the
         words name it, so the ranking and the drawer say the same thing (the owner's decision 4: such items stay listed
         and pursued, ranked as what they are);
      2. the payer's own denials (the 835 archive's and EMA's books', each counted once): payer group x code x reason x
         modifier, payer group x code x reason, payer group x reason (on the practice's matured denials the reason
         foretells a recovery better than the code: plans/progress/recovery-rates.md), then its record for the code:
         payer group x code, then the facts' count of its answers to the code where it holds RATE_MIN_CASES answers;
      3. only when the payer's own record is too thin: every payer's denials for the reason, then all denials, the words
         saying how few cases the payer has.
    A denial EMA shows with no reason posted (an "A/R Denied" item) takes the levels that need no reason: the payer's own
    record for the code, then all denials, the words saying EMA shows no reason. A whole claim the payer denied has no
    code of its own: each of its unpaid codes takes this order on its own, and the item is worth each code's share of its
    dollars at its code's rate (_claim_value).
    Each level needs RATE_MIN_CASES cases. Money owed back and items with nothing at stake (a check its state sized at $0
    on purpose too, whatever rate it keeps as its expected amount: ZERO_CHECK_RULES) are worth 0 to recover; kinds
    of item no denial history speaks for (short payments, unanswered claims, contract questions) keep their full
    dollars, and say so. The cases: the level's own count (its denials, or the run's facts' answers), None where no rate
    on record speaks (a rate a rule sets, money owed back or a posting, rests on no cases)."""
    dollars = int(item.get("shortfall_cents") or 0)
    if dollars <= 0 and item.get("state_rule") in ZERO_CHECK_RULES:
        # a check its state sized at $0 on purpose (a pre-op visit's note, a patient's credit): the payer's rate it keeps as
        # its expected amount is no money at stake, so it never ranks above money to recover (critic-1)
        return 0, None, "A check at $0: nothing to recover until a person decides it, so it ranks below money to recover", None
    if dollars <= 0 and item.get("expected_cents"):
        dollars = max(0, int(item.get("expected_cents") or 0) - int(item.get("paid_cents") or 0))
    cat, sig = item.get("category"), item.get("signal")
    if cat == "refund" or sig == "CREDIT_BALANCE":
        return 0, 0.0, "Money owed back, not money to recover", None
    if item.get("state_rule") in POSTING_ONLY_RULES:
        # its state says what is left is a posting in EMA (a takeback EMA never posted: K9 of the review of 2026-12-01 ranked
        # one at the denial's dollars times a recovery rate): nothing to recover, so it never ranks above money to get back
        return 0, 0.0, "A posting in EMA: nothing is owed back and nothing is to recover", None
    if item.get("state_rule") in OWED_BACK_RULES:
        return 0, 0.0, "Money owed back, not money to recover", None
    if item.get("state_rule") == "listed_under":
        # it waits under the item that carries the same money (remitwatch.once): counted there, once
        return 0, 0.0, "Counted on the item it is listed under", None
    if dollars <= 0:
        if cat in ("denial", "bundling") and item.get("shortfall_cents") is None and item.get("expected_cents") is None:
            # no size at all: no rate of the payer's own prices it (a payer with no remittance on file and none of its
            # answers in EMA's postings). Ranked last, and said, never as an item with nothing at stake (rule 4, K14)
            return 0, None, "No yardstick: its size is not known (no rate of the payer's own prices it), so it is ranked last", None
        return 0, None, "Nothing at stake on this item", None
    if cat not in ("denial", "bundling") or sig in CLAIM_SIGNALS:
        return dollars, None, _sized_in_part(item, dollars) or NO_HISTORY_WORDS, None
    from . import rarely_paid as rp
    rates = rates or {}
    grp = str(item.get("payer_group") or "")
    code = str(item.get("billed_code") or item.get("original_procedure_code") or item.get("procedure_code") or "")
    carc = str(item.get("carc") or "").strip()
    m = re.match(r"^(?:CO|OA|PI|PR|CR)?-?([A-Z0-9]{1,4})$", carc.upper()) if carc else None
    carc = m.group(1) if m else carc
    if not code and is_whole_claim(item):
        # its codes are in its evidence: without them only the payer's reason and every payer's records were left, never
        # the payer's own record for the codes nor the run's facts its drawer shows
        pairs = rp.item_codes(item)
        if pairs:
            return _claim_value(item, dollars, grp, pairs, carc, rates)
    # a denial EMA's A/R shows with no reason posted (ema_checks.ema_denials' "A/R Denied"): still the payer's denial of the
    # code, so its own record for the code speaks for it, never its full dollars as if it were sure to be paid
    no_reason = not carc and sig == "EMA_DENIED" and bool(code)
    mod = str(item.get("modifiers") or "").split(",")[0].strip()
    got = _code_rate(grp, code, carc, mod, _item_facts(item, grp, code, rates), rates, no_reason=no_reason)
    if got["rate"] is None:
        return dollars, None, got["words"], None
    return int(round(dollars * got["rate"])), got["rate"], got["words"], _cases(got)


def _claim_charges(conn: sqlite3.Connection, keys: Iterable[str]) -> dict[str, dict[tuple, int]]:
    """Each claim's charges by code and date of service, from its remittance lines: {claim key: {(code, date): cents}},
    codes and dates as rarely_paid.item_codes gives them. Both hosts' stores index the lines by claim."""
    out: dict[str, dict[tuple, int]] = defaultdict(dict)
    ks = sorted({k for k in keys if k})
    for i in range(0, len(ks), 500):
        part = ks[i:i + 500]
        for ck, code, svc, cents in conn.execute(
                f"""SELECT claim_key, procedure_code, service_date, SUM(COALESCE(charge_cents, 0)) FROM lines
                    WHERE claim_key IN ({','.join('?' * len(part))}) GROUP BY claim_key, procedure_code, service_date""", part):
            c = str(code or "").strip().upper()
            if c:
                day = str(svc)[:10] if svc else None
                out[ck][(c, day)] = out[ck].get((c, day), 0) + int(cents or 0)
    return dict(out)


def apply_expected_values(conn: sqlite3.Connection, rates: dict | None = None) -> dict:
    """Write expected_value_cents, recovery_rate, recovery_basis and recovery_n (the past cases the rate rests on) on every
    item that is not stale (detection's save calls this with this run's rates, on both hosts). Returns counts."""
    ensure_value_columns(conn)
    rates = rates if rates is not None else recovery_rates(conn)
    cols = set(_cols(conn, "findings"))
    want = ["finding_id", "category", "signal", "shortfall_cents", "expected_cents", "paid_cents", "carc", "payer_group",
            "billed_code", "original_procedure_code", "procedure_code", "modifiers", "service_date", "line_key", "claim_key", "state_rule"]
    sel = [c if c in cols else f"NULL AS {c}" for c in want]
    # the evidence only where rarely_paid.item_codes reads an item's codes from it (a denial only EMA saw, a whole-claim
    # denial), so the run's facts are found for the codes the drawer shows; read in batches, never the whole table at once
    # (and a claim no payer answered that a yardstick sizes only in part, whose rank says so: _sized_in_part)
    sel.append("CASE WHEN signal = 'EMA_DENIED' OR (line_key IS NULL AND claim_key IS NOT NULL) "
               "OR (signal IN ('NO_ANSWER', 'REJECTED_PRE_PAYER') AND instr(evidence, '\"unsized_lines\"') > 0) THEN evidence END AS evidence"
               if {"evidence", "signal", "line_key", "claim_key"} <= cols else "NULL AS evidence")
    lines_on_file = _has_table(conn, "lines")
    cur = conn.execute(f"SELECT {', '.join(sel)} FROM findings WHERE COALESCE(stale, 0) = 0")
    names = [d[0] for d in cur.description]
    upd = []
    levels: Counter = Counter()
    while True:
        batch = cur.fetchmany(2000)
        if not batch:
            break
        its = [dict(zip(names, r)) for r in batch]
        # a whole-claim denial's codes share its dollars by the claim's charges for them (expected_value, _claim_value)
        whole = [it for it in its if it.get("category") in ("denial", "bundling") and is_whole_claim(it)
                 and not (it.get("billed_code") or it.get("original_procedure_code") or it.get("procedure_code"))]
        charges = _claim_charges(conn, (it["claim_key"] for it in whole)) if whole and lines_on_file else {}
        for it in whole:
            it["claim_charges"] = charges.get(it["claim_key"]) or {}
        for it in its:
            cents, rate, basis, n = expected_value_cases(it, rates)
            upd.append((cents, rate, basis[:RATE_BASIS_CHARS], n, it["finding_id"]))
            levels[basis.split(":")[0]] += 1
    conn.executemany("UPDATE findings SET expected_value_cents = ?, recovery_rate = ?, recovery_basis = ?, recovery_n = ? WHERE finding_id = ?",
                     upd)
    conn.commit()
    return {"items": len(upd), "by_basis": dict(levels.most_common(8))}


# =====================================================================================================================
# 3. The weekly self-audit (independent of the detection code: its own, simpler rules over the raw tables)
# =====================================================================================================================
def audit_due(conn: sqlite3.Connection, today: Any = None) -> bool:
    """The weekly self-audit is due when no audit of today's ISO week (Monday to Sunday) exists: a server audits in the
    first cycle of each week, and on Vercel the first press of a week has its weekly email wait for the chain's tidy run
    that audits (cloud.run_cloud_cycle, report_waits). An audit by hand or on demand counts for its week. The pages read
    the same week (money_table's this_week), so "Not measured this week" is said only when no audit of the week exists."""
    ensure_tables(conn)
    mon = _week_monday(today_of(today))
    if mon is None:
        return True
    got = conn.execute("SELECT 1 FROM selfcheck_audits WHERE today >= ? AND today < ? LIMIT 1",
                       (mon.isoformat(), (mon + timedelta(days=7)).isoformat())).fetchone()
    return got is None


def _windows(group: str | None, kind: str | None, **facts: Any) -> tuple[int, int]:
    """(appeal days, filing days) for a payer group: codes.py's windows, read as data (as the answer keys did), with the
    plan facts the product passes (codes.rule_facts: the payer's name, the filing indicator, the reason, paid or not), so
    one plan of a group is never given another's window."""
    try:
        from .codes import appeal_rule, filing_rule
        a = appeal_rule(group, kind, **facts)
        f = filing_rule(group, kind, **facts)
        legal = a.get("legal") or {}
        days = int(a.get("days") or 180)
        if legal.get("days"):
            days = max(days, int(legal["days"]))
        elif legal.get("months") or legal.get("years"):
            days = max(days, int(30.44 * (int(legal.get("months") or 0) + 12 * int(legal.get("years") or 0))))
        return days, int(f.get("days") or 365)
    except Exception:          # noqa: BLE001
        return 180, 365


def _rule_facts(**facts: Any) -> dict:
    """The plan facts the product passes for a line (codes.rule_facts: the plan, the payer's name and id, the filing
    indicator, the denial's reason, paid or not), those known only: what the self-audit hands the window rules."""
    try:
        from .codes import PLAN_FACTS
    except ImportError:                 # pragma: no cover  (an older codes.py: the names it always took)
        PLAN_FACTS = ("plan", "payer_name", "payer_id", "cfi", "state", "carc", "paid")
    out = {}
    for k, v in facts.items():
        if k not in PLAN_FACTS or v is None:
            continue
        if isinstance(v, str):
            v = v.strip()
            if not v:
                continue
        out[k] = v
    return out


def _appeal_end(group: str | None, kind: str | None, answered: str | None, svc: str | None, **facts: Any) -> str | None:
    """The last day to work a line the payer answered on `answered`, as the product dates its item (states.windows, with the
    plan facts codes.rule_facts gives): the payer's dispute window from that answer, its own limit where later
    (codes.window_end, codes.legal_deadline); for a payer that takes no appeal of an ordinary claim denial (Kentucky
    Medicaid, 907 KAR 1:671) its corrected or new claim's window from the date of service (codes.corrected_rule)."""
    try:
        from . import codes
        r = codes.appeal_rule(group, kind, **facts)
        if r.get("no_appeal"):
            cr = codes.corrected_rule(group, kind, **facts)
            return codes.window_end(svc, cr) if cr and svc else None
        ends = [d for d in (codes.window_end(answered, r), codes.legal_deadline(answered, r)) if d]
        return max(ends) if ends else None
    except Exception as exc:          # noqa: BLE001  (a rule that cannot date the line dates it by the usual 180 days)
        _caught(exc, "selfcheck.appeal_end")
        return _add(answered, 180)


def _link_bills(conn: sqlite3.Connection) -> dict[int, str]:
    """An EMA claim number's bill: from the map (835 claims) and from the A/R's claim ids (claims no 835 answered)."""
    out: dict[int, str] = {}
    for table in ("ema_claim_links", "ema_link_map"):
        if _has_table(conn, table):
            for link, bill in conn.execute(f"SELECT link, bill FROM {table} WHERE link IS NOT NULL AND bill IS NOT NULL"):
                out[int(link)] = bill
    return out


def _link_key(link: Any) -> str:
    """The bill part of the key of a line whose EMA claim no bill is known for (_Facts: 'link:<EMA claim number>')."""
    return f"link:{int(link)}"


# the items that hold several lines of one EMA claim and name one code (the largest line's): an EMA-only denial
# (ema_checks.ema_denials, one item per EMA claim and reason) lists each line in its evidence, [code, date of service, ...]
LISTED_LINES_SIGNALS = ("EMA_DENIED",)
# The items for many claims that a short line goes to instead of a one-off (detect._emit_underpaid): a routine-rate review, a
# clinician's rate gap (the owner's questions) and a repricing request. Their row names no claim and no date; their evidence
# lists their lines (line_keys) with a claim row for each, as detection keeps a worked one's claims with it (Detector.__init__).
# (The owner's E/M-25 question lists visits billed with 25, which the short-payment rule never reads.)
RATE_LINES_SIGNALS = ("SECOND_RATE", "OLD_FEE_SCHEDULE", "PROVIDER_RATE_GAP")


def _item_index(conn: sqlite3.Connection) -> dict:
    """Which services RemitWatch lists, and how: {(bill, svc, code): [(finding_id, work_state, status, signal, automatic)]}
    (automatic: closed by RemitWatch itself, with its note), with the finding's EMA claim number too, so a line can be
    found by either; the credit items by their EMA claim ('credit_link': {link: entries}) and the payment-fee items by
    their payer and month ('fee': {(payer name, YYYY-MM): entries}), whose lines are not services. And the items that
    name no code, which hold lines by what they are about (_line_entries): a claim no payer answered by its bill ('bill'),
    a whole claim's denial by its bill ('whole': stakes.WHOLE_CLAIM_SIGNALS), holding only the services its evidence lists
    and a takeback only when its denial came on or after the payment taken back ('whole_of': _whole_entries), and a
    payment EMA did not post by the 835 payment it lists ('payment': REMIT_NOT_POSTED, one item per payment,
    ema_checks.unposted_remits).
    An item with no claim id of its own (an EMA-only item) is read under its EMA claim's bill, as the audit's own lines
    are (_Facts: the bill the claim map knows, else 'link:<EMA claim number>'), and an item that lists several lines of
    its EMA claim (LISTED_LINES_SIGNALS) holds each of them, not only the one code it names. The items for many claims
    (RATE_LINES_SIGNALS: a routine-rate review, a clinician's rate gap, a repricing request) hold the short payments of the
    lines their evidence lists ('rate': _rate_index), and nothing else on those services.
    An item the rules no longer raise (stale) is indexed only when a person decided it, and holds only what that decision
    was about (_live): what each item is about ('matter': _matter), the practice's day each such decision came ('stale_on':
    the day of its status), and the day of the answer each item about a takeback's money, or decided and no longer raised,
    was raised on ('answered')."""
    from .runtime import practice_date
    from .stakes import WHOLE_CLAIM_SIGNALS
    link_bill = _link_bills(conn)
    cols = set(_cols(conn, "findings"))
    ws = "work_state" if "work_state" in cols else "NULL"
    link = "ema_link" if "ema_link" in cols else "NULL"
    auto = "auto_note IS NOT NULL" if "auto_note" in cols else "0"
    tkc = "transaction_key" if "transaction_key" in cols else "NULL"
    chg = "status_changed_at" if "status_changed_at" in cols else "NULL"
    catc = "category" if "category" in cols else "NULL"
    matter: dict[str, str] = {}
    stale_on: dict[str, str] = {}
    answered: dict[str, str] = {}
    by_service: dict[tuple, list] = defaultdict(list)
    by_link: dict[tuple, list] = defaultdict(list)
    by_bill: dict[str, list] = defaultdict(list)
    by_whole: dict[str, list] = defaultdict(list)
    # a whole claim's item: (the day of the payer's answer, the services its evidence lists, or None: its whole bill)
    whole_of: dict[str, tuple] = {}
    by_payment: dict[str, list] = defaultdict(list)
    by_credit: dict[int, list] = defaultdict(list)
    by_fee: dict[tuple, list] = defaultdict(list)
    # the evidence of the whole claims' items only (the services they list), read in the same scan
    wev = (f"CASE WHEN signal IN ({','.join('?' * len(WHOLE_CLAIM_SIGNALS))}) THEN evidence END" if "evidence" in cols
           else "NULL")
    for fid, pcn, svc, pc, opc, bc, wk, st, lk, sig, is_auto, payer, paid_on, tk, stale, ev, changed, cat in conn.execute(
            f"""SELECT finding_id, patient_control_number, service_date, procedure_code, original_procedure_code,
                       {'billed_code' if 'billed_code' in cols else 'NULL'}, {ws}, status, {link}, signal, {auto}, payer_name,
                       payment_date, {tkc}, COALESCE(stale, 0), {wev}, {chg}, {catc} FROM findings""",
            WHOLE_CLAIM_SIGNALS if "evidence" in cols else ()):
        b = bill_of(pcn)
        if not b and lk is not None:
            b = link_bill.get(int(lk)) or _link_key(lk)
        entry = (fid, wk, st, sig, bool(is_auto))
        if stale and not _decided(entry):
            # an item the rules no longer raise holds its line only by a person's decision on it (the owner's rule 2: the
            # money has its owner); a decision is never listed (its status is not an open one)
            continue
        matter[fid] = m = _matter(sig, cat)
        if m in TAKEBACK_WORK or stale:
            answered[fid] = str(paid_on or "")[:10]
        if stale:
            # ... and only what that decision was about, from the day it came (_live): an answer or a takeback that came
            # after it is a new matter, as detection reads one (detect.save)
            stale_on[fid] = practice_date(str(changed)) if changed else ""
        codes = {pc, opc, bc} - {None, ""}
        for code in codes:
            by_service[(b, str(svc or "")[:10], code)].append(entry)
            if lk is not None:
                by_link[(int(lk), str(svc or "")[:10], code)].append(entry)
        if b and sig in CLAIM_SIGNALS:
            by_bill[b].append(entry)
        if b and not codes and sig in WHOLE_CLAIM_SIGNALS:
            by_whole[b].append(entry)
            whole_of[fid] = (str(paid_on or "")[:10], _whole_services(ev, svc))
        if sig == "REMIT_NOT_POSTED" and tk:
            by_payment[str(tk)].append(entry)
        if sig == "CREDIT_BALANCE" and lk is not None:
            by_credit[int(lk)].append(entry)
        elif sig == "FEE_SKIM" and payer and paid_on:
            by_fee[(str(payer), str(paid_on)[:7])].append(entry)
    if "evidence" in cols:
        for fid, pcn, wk, st, sig, is_auto, lk, ev, stale in conn.execute(
                f"""SELECT finding_id, patient_control_number, {ws}, status, signal, {auto}, {link}, evidence, COALESCE(stale, 0)
                    FROM findings WHERE signal IN ({','.join('?' * len(LISTED_LINES_SIGNALS))}) AND evidence IS NOT NULL""",
                LISTED_LINES_SIGNALS):
            b = bill_of(pcn) or ((link_bill.get(int(lk)) or _link_key(lk)) if lk is not None else None)
            entry = (fid, wk, st, sig, bool(is_auto))
            if not b or (stale and not _decided(entry)):
                continue
            for code, svc in _listed_lines(ev):
                for index, key in ((by_service, (b, svc, code)), (by_link, (int(lk), svc, code) if lk is not None else None)):
                    if key is not None and entry not in index[key]:
                        index[key].append(entry)
    # the owner's G2211 question (one per payer and service year: detect's _g2211_counts) holds that payer's G2211 lines of
    # the year; a whole group's question an earlier release raised, kept for a person's work, holds every payer's of it
    by_g2211: dict[tuple, list] = defaultdict(list)
    if {"payer_group", "year"} <= cols:
        from .detect import MANY_PAYER_GROUPS
        from .stakes import g2211_who
        pid = "payer_id" if "payer_id" in cols else "NULL"
        for fid, wk, st, sig, is_auto, grp, name, payer_id, year, stale in conn.execute(
                f"""SELECT finding_id, {ws}, status, signal, {auto}, payer_group, payer_name, {pid}, year, COALESCE(stale, 0)
                    FROM findings WHERE signal = 'G2211_DENIED'"""):
            entry = (fid, wk, st, sig, bool(is_auto))
            if not grp or not year or (stale and not _decided(entry)):
                continue
            whole = grp in MANY_PAYER_GROUPS and (name or "") == grp
            who = (grp, "*") if whole else g2211_who({"payer_group": grp, "payer_name": name, "payer_id": payer_id})
            by_g2211[(who[0], who[1], str(year)[:4])].append(entry)
    return {"service": by_service, "link": by_link, "bill": by_bill, "whole": by_whole, "whole_of": whole_of,
            "payment": by_payment, "credit_link": by_credit, "fee": by_fee, "g2211": by_g2211,
            "rate": _rate_index(conn, cols, ws, auto), "matter": matter, "stale_on": stale_on, "answered": answered}


def _whole_services(evidence: Any, svc: Any) -> frozenset | None:
    """The services {(date of service, code)} a whole claim's item pursues, read from its evidence as detection reads them
    (detect._service_keys, archive_rules.listed_codes): each 'unpaid' [code, date] pair (the item's own date for a pair with
    none; (None, code), the code on any date, when neither has one), else each of its 'codes' on its date. The owner's
    codes it left out ('not_pursued') and the services another claim settled are not among them. None when the evidence
    lists no service (a claim with no service lines) or cannot be read: the item then holds its whole bill, as it always
    did."""
    if evidence is None:
        return None
    try:
        ev = json.loads(evidence) if isinstance(evidence, (str, bytes)) else None
    except (TypeError, ValueError) as exc:
        _caught(exc, "audit_whole_lines")
        return None
    if not isinstance(ev, dict):
        return None
    dos = str(svc or "")[:10]
    rows = ev.get("unpaid")
    got = {(str(p[1] or dos)[:10] or None, p[0]) for p in (rows if isinstance(rows, list) else [])
           if isinstance(p, (list, tuple)) and len(p) == 2 and isinstance(p[0], str) and p[0]
           and (p[1] is None or isinstance(p[1], str))}
    if not got:
        codes = ev.get("codes")
        got = {(dos or None, c) for c in (codes if isinstance(codes, list) else []) if isinstance(c, str) and c}
    return frozenset(got) or None


def _listed_lines(evidence: Any) -> list[tuple[str, str]]:
    """The (code, date of service) of each line an item's evidence lists ({"lines": [[code, date, ...], ...]}); nothing
    from evidence that cannot be read so (an item still holds its own code)."""
    try:
        lines = (json.loads(evidence) or {}).get("lines") if isinstance(evidence, (str, bytes)) else None
    except (TypeError, ValueError, AttributeError) as exc:
        _caught(exc, "audit_item_lines")
        return []
    if not isinstance(lines, list):
        return []
    return [(str(x[0]), str(x[1])[:10]) for x in lines
            if isinstance(x, (list, tuple)) and len(x) >= 2 and isinstance(x[0], str) and x[0] and isinstance(x[1], str) and x[1]]


def _rate_lines(evidence: Any) -> tuple[list[str], list]:
    """An item's line keys and the claim row beside each (the same order: detection writes both from one list); nothing from
    evidence that cannot be read so."""
    try:
        ev = json.loads(evidence) if isinstance(evidence, (str, bytes)) else None
    except (TypeError, ValueError) as exc:
        _caught(exc, "audit_rate_lines")
        return [], []
    if not isinstance(ev, dict):
        return [], []
    keys, rows = ev.get("line_keys"), ev.get("claims")
    return ([k if isinstance(k, str) else "" for k in keys] if isinstance(keys, list) else [],
            rows if isinstance(rows, list) else [])


def _rate_row_key(signal: str, code: Any, row: Any) -> tuple | None:
    """The service (bill, date, code) a claim row names: a repricing request's [claim, date, code, allowed, ...], a review's
    [claim, date, allowed, ...] of the item's own code (a clinician's gap over several codes has none: its rows name no
    line). detect's Detector._review_heirs reads them the same way."""
    if not isinstance(row, list) or len(row) < 3 or not all(isinstance(x, str) and x for x in row[:2]):
        return None
    if signal == "OLD_FEE_SCHEDULE":
        code = row[2] if len(row) >= 4 else None
    if not isinstance(code, str) or not code:
        return None
    b = bill_of(row[0])
    return (b, row[1][:10], code) if b else None


def _rate_index(conn: sqlite3.Connection, cols: set, ws: str, auto: str) -> dict[tuple, list]:
    """The short payments each item for many claims (RATE_LINES_SIGNALS) holds: {(bill, svc, code): entries}, by the lines
    its evidence lists, read through the lines on file as the short-payment rule keys them (the code paid), else by the
    claim row beside the line key (a remittance delivered again, or a line the cold archive took). An item the rules no
    longer raise holds its lines only by a person's decision, as any item does."""
    out: dict[tuple, list] = defaultdict(list)
    if "evidence" not in cols:
        return out
    items, want = [], set()
    for fid, sig, code, wk, st, is_auto, ev, stale in conn.execute(
            f"""SELECT finding_id, signal, procedure_code, {ws}, status, {auto}, evidence, COALESCE(stale, 0) FROM findings
                WHERE signal IN ({','.join('?' * len(RATE_LINES_SIGNALS))}) AND evidence IS NOT NULL""", RATE_LINES_SIGNALS):
        entry = (fid, wk, st, sig, bool(is_auto))
        if stale and not _decided(entry):
            continue
        keys, rows = _rate_lines(ev)
        items.append((entry, code, keys, rows))
        want.update(k for k in keys if k)
    on_file: dict[str, list[tuple]] = {}
    if want and _has_table(conn, "lines"):
        ks = sorted(want)
        for i in range(0, len(ks), 500):
            part = ks[i:i + 500]
            for lk, pcn, svc, code in conn.execute(
                    f"""SELECT line_key, patient_control_number, service_date, procedure_code FROM lines
                        WHERE line_key IN ({','.join('?' * len(part))})""", part):
                b = bill_of(pcn)
                on_file[lk] = [(b, str(svc or "")[:10], code)] if b and code else []
    for entry, code, keys, rows in items:
        for i in range(max(len(keys), len(rows))):
            at = on_file.get(keys[i]) if i < len(keys) and keys[i] else None
            if at is None:
                rk = _rate_row_key(entry[3], code, rows[i] if i < len(rows) else None)
                at = [rk] if rk else []
            for key in at:
                if entry not in out[key]:
                    out[key].append(entry)
    return out


CREDIT_KEY, FEE_KEY = "credit|", "fee|"      # the keys of lines that are not services: a credit's EMA claim, a payer's month


def _key_entries(idx: dict, key: Any) -> list | None:
    """The items of a line that is not a service: a credit's (its EMA claim number) or a month's payment fees (the payer's
    name and the month); None for a service's key (bill|date|code), whose items _holders and the gap list read."""
    k = str(key or "")
    if k.startswith(CREDIT_KEY):
        try:
            return idx["credit_link"].get(int(k[len(CREDIT_KEY):])) or []
        except ValueError:
            return []
    if k.startswith(FEE_KEY):
        payer, _sep, month = k[len(FEE_KEY):].rpartition("|")
        return idx["fee"].get((payer, month)) or []
    return None


DENIAL_CATEGORIES = ("denial_in_window", "auto_written_off_appealable")
# the lines a whole claim's denial (stakes.WHOLE_CLAIM_SIGNALS: one item for the claim, no code) holds, of the services its
# evidence lists (_whole_entries): a denial, EMA's write-off of it at posting, and a payment the payer took back when it
# answered the claim again with that denial since the payment (the denial is then the work: detect._taken_back_items)
WHOLE_CLAIM_HELD = DENIAL_CATEGORIES + ("taken_back_in_window",)


def _taken(ln: dict) -> tuple[str | None, str]:
    """A takeback line's days, as _cov_takebacks gives them: the newest takeback's ('taken_on'), and the day of the payment
    it took back ('paid_on'), never later than the takeback (a line of no known payment: the takeback's own day). (None, '')
    for a line of another kind, ('', '') for a takeback of no known day."""
    if ln.get("category") != "taken_back_in_window":
        return None, ""
    took = str(ln.get("taken_on") or "")[:10]
    return took, (min(str(ln.get("paid_on") or "")[:10] or took, took) if took else "")


def _whole_entries(idx: dict, parts: tuple, ln: dict) -> list:
    """The whole-claim items of a line's bill that hold it: each whose evidence lists the line's service, or lists none (a
    claim with no service lines: its whole bill), as detection reads the services it pursues (idx['whole_of'],
    _whole_services). Never another service of the bill, another claim's, or a code the owner never pursues that the item
    left out. A takeback only when the whole-claim denial came on or after the day of the payment the newest takeback took
    back (the line's 'paid_on'; with no payment on file, the takeback's own day, 'taken_on'): the payer answered the
    service again since that payment, and detection reads that answer as the work, never a takeback of its own
    (detect._taken_back_items), even when the money was taken back after the denial. A denial that came before the payment
    is not that takeback's work, and a takeback of no known day is held by none."""
    whole_of = idx.get("whole_of") or {}
    took, since = _taken(ln)
    out = []
    for e in (idx.get("whole") or {}).get(parts[0]) or ():
        answered, services = whole_of.get(e[0], ("", None))
        if services is not None and (len(parts) < 3 or not ({(parts[1], parts[2]), (None, parts[2])} & services)):
            continue                    # a service it does not list (a pair with no date lists its code on any date)
        if took is not None and not (since and answered and answered >= since):
            continue                    # its denial came before the payment the payer took back
        out.append(e)
    return out


# the items about the next payer's turn (a second payer never billed, a claim sent on to another carrier)
NEXT_PAYER_SIGNALS = ("SECONDARY_NOT_BILLED", "FORWARDED_TO_CARRIER")
# what a person's decision on an item the rules no longer raise can hold, by the kind of line (_live): the works on such a
# line, each the matters (_matter) detection reads as one work on it. A denial, or EMA's write-off of one: a denial's item
# (the 835's, an EMA-only one, a whole claim's) or a level denied, the same denial, and apart from them the owner's G2211
# question (the payer's policy for every G2211, never one line's denial). A takeback: its own item, or the payer's denial
# since the payment, which detection names it on (detect._taken_back_items). A short payment: the payer's rate or a level
# cut, the same shortfall. A claim no payer answered: a claim's item. The next payer's turn: its own item. A payment EMA
# never posted: its payment's item. Nothing else: a decision on a claim's chase never holds the denial or the short payment
# the payer answered it with since, and one on a denial never holds the short payment the payer paid it with since
LINE_WORKS = {"denial_in_window": (("denial", "downcoding"), ("G2211_DENIED",)),
              "auto_written_off_appealable": (("denial", "downcoding"), ("G2211_DENIED",)),
              "taken_back_in_window": (("TAKEBACK", "denial"),),
              "short_vs_payer_rate": (("rate", "downcoding"),),
              "unanswered_in_filing_limit": (("claim",),),
              "secondary_not_billed": (("next_payer",),),
              "open_balance_in_window": (("next_payer",),),
              "era_payment_not_posted": (("REMIT_NOT_POSTED",),)}
TAKEBACK_WORK = LINE_WORKS["taken_back_in_window"][0]


def _matter(signal: Any, category: Any) -> str:
    """What kind of money an item is about, as far as a person's decision on it counts once the rules no longer raise it
    (_live, LINE_WORKS): a claim no payer answered, rejected or never sent (CLAIM_SIGNALS: 'claim'), the next payer's turn
    (NEXT_PAYER_SIGNALS: 'next_payer'), the payer's rate (underpayment and contract: a one-off, and the review for many
    claims a short line goes to instead), a level cut (downcoding), a denial (denial and bundling: the 835's item and an
    EMA-only one, a line's and its whole claim's), else its own signal (a takeback, a payment to post, the owner's G2211
    question, a credit, a fee: detection files them under fees and info). The claim's and the next payer's signals first:
    detection files them under denial."""
    if signal in CLAIM_SIGNALS:
        return "claim"
    if signal in NEXT_PAYER_SIGNALS:
        return "next_payer"
    if category in ("underpayment", "contract"):
        return "rate"
    if category == "downcoding":
        return "downcoding"
    if category in ("denial", "bundling"):
        return "denial"
    return str(signal)


def _live(idx: dict, ents: list, more: list, ln: dict) -> tuple[list, list]:
    """The items that may hold a line (its service's, and the others about it: _more_entries and _alt_entries), less a
    person's decision on an item the rules no longer raise (stale: idx 'stale_on') that was not about the line's money.
    Such a decision holds only a line of a work it was about (LINE_WORKS), and never beside a current item of that work:
    detection raised that item as a new matter, which never takes the earlier decision (detect.save), so its state
    decides and a gap names it. A takeback only by a decision that came on or after the newest takeback, or on an item
    that answered the service on or after the day of the payment taken back (the line's days: _taken), which detection
    reads as the takeback's work; a current item is that work only so too, and never by a decision a person marked Paid
    on a denial before the payment: it says the payment came, the very money the takeback took (the owner's rule 2).
    None for a takeback of no known day: money taken after a decision was not what it decided. A denial, or EMA's
    write-off of one, only by a decision on a denial or a level denied made on or after its newest denial ('denied_on'),
    or on an item raised on an answer on or after it (with no day of the decision on file, that answer's day): a denial
    that came after was a new matter (detect.save), never what the person decided. The owner's G2211 question is the
    payer's policy for the year, of no one denial's day. Current items are as they were."""
    stale = idx.get("stale_on") or {}
    if not stale:
        return ents, more
    matter = idx.get("matter") or {}
    answered = idx.get("answered") or {}
    works = LINE_WORKS.get(ln.get("category"), ())
    took, since = _taken(ln)

    def work(e: tuple) -> int | None:
        return next((i for i, w in enumerate(works) if matter.get(e[0]) in w), None)

    def since_payment(e: tuple) -> bool:
        # a takeback's work is an item that answered the service since the payment it took (detect._taken_back_items)
        return took is None or bool(since and answered.get(e[0], "") >= since)
    now = {work(e) for e in (*ents, *more) if e[0] not in stale and since_payment(e)}

    def held_by(e: tuple) -> bool:
        if e[0] not in stale:
            return True
        w = work(e)
        if w is None or w in now:
            return False                # not about the line's money, or a current item of its work decides
        if took is None:
            denied = ln.get("denied_on") if ln.get("category") in DENIAL_CATEGORIES and w == 0 else None
            return not denied or denied <= max(stale[e[0]], answered.get(e[0], ""))
        # a Paid on a denial says the payment came: never the owner of its takeback, unless the denial since the payment
        paid = matter.get(e[0]) == "denial" and e[2] == "resolved" and not e[4]
        return bool(took) and ((stale[e[0]] >= took and not paid) or since_payment(e))
    return [e for e in ents if held_by(e)], [e for e in more if held_by(e)]


def _more_entries(idx: dict, parts: tuple, ln: dict) -> list:
    """The items that name no code but are about a line, by its category (_line_entries)."""
    cat = ln.get("category")
    if cat == "unanswered_in_filing_limit":
        return idx["bill"].get(parts[0]) or []
    if cat in WHOLE_CLAIM_HELD:
        more = _whole_entries(idx, parts, ln)
        who = ln.get("g2211")
        if who and cat in DENIAL_CATEGORIES and len(parts) >= 2:
            # a G2211 denied under its payer's G2211 policy: the owner's question for that payer and year holds it
            g = idx.get("g2211") or {}
            more = list(more) + list(g.get((who[0], who[1], parts[1][:4])) or []) + list(g.get((who[0], "*", parts[1][:4])) or [])
        return more
    if cat == "era_payment_not_posted":
        pay = idx.get("payment") or {}
        return [e for tk in ln.get("tks") or () for e in pay.get(tk, ())]
    if cat == "short_vs_payer_rate":
        # a routine-rate review, a clinician's rate gap or a repricing request that lists the line (RATE_LINES_SIGNALS): the
        # payer's rate is what it asks for, never a takeback's or a denial's money on the same service
        return (idx.get("rate") or {}).get(parts) or []
    return []


def _alt_entries(idx: dict, ln: dict) -> list:
    """The items of the same service under the bill of the 835 EMA posted on a line, when EMA's A/R names another claim id
    (its 'alt' keys: _Facts.posted_835, the same date, code and patient): that bill's items of the service, and for a
    line a whole claim's denial holds (WHOLE_CLAIM_HELD) its whole-claim denial that lists the service (_whole_entries),
    hold the line as they hold the 835's own line. Read with the items about the line, after its own service's
    (_line_entries), and a person's decision among them only for what it was about (_live)."""
    out: list = []
    for k in ln.get("alt") or ():
        ap = tuple(str(k).split("|"))
        out += list(idx["service"].get(ap) or [])
        if ln.get("category") in WHOLE_CLAIM_HELD:
            out += _whole_entries(idx, ap, ln)
    return out


def _line_entries(idx: dict, ln: dict) -> list:
    """The items of a line, as every reader of the audit reads them (the rules' 'held', the listed and held lists, a gap's
    holding): a credit's or a month's payment fees' own (_key_entries); else its service's, and when nothing on the service
    holds it, the items that name no code but are about the line (_more_entries): an unanswered claim's bill (a claim
    item), the whole-claim denial of its bill that lists its service, for a denial, a write-off, or a takeback of a
    payment the denial came on or after (_whole_entries), the owner's G2211 question of a G2211 denial's payer and year
    (its 'g2211': the payer group and the payer's own name, stakes.g2211_who), the items for many claims whose evidence
    lists a short payment's line ('rate': a routine-rate review, a clinician's rate gap, a repricing request), and the
    items of the 835 payments a line of money to post was paid by (its 'tks'); and the items of the same service under
    the bill of the 835 EMA posted on the line, when EMA's A/R names another claim id (its 'alt' keys,
    _Facts.posted_835: _alt_entries). A person's decision on an item the rules no longer raise counts only for the
    money it was about (_live)."""
    own = _key_entries(idx, ln["key"])
    if own is not None:
        return own
    parts = tuple(str(ln["key"]).split("|"))
    ents, more = _live(idx, idx["service"].get(parts) or [], _more_entries(idx, parts, ln) + _alt_entries(idx, ln), ln)
    if _covered(ents) is not None:
        return ents
    # the items that hold it, else (a gap) its service's own items first, as its holding names them
    return more if _covered(more) is not None else (ents or more)


def _line_held(idx: dict, ln: dict) -> dict:
    """The line with how RemitWatch holds it (_covered over _line_entries), set in place."""
    ln["held"] = _covered(_line_entries(idx, ln))
    return ln


def _hold_owner_codes(conn: sqlite3.Connection, lines: list[dict]) -> None:
    """The owner's rules for every payer that name codes (actions.owner_codes: never pursue 77600) hold the money of those
    codes to collect from a payer by that decision, item or not: detection leaves those codes out of a claim's item, so
    no item may name the line (the owner's rule 2: the money has its owner). Money a payer paid that EMA must post is not
    pursued, so it stays a line to post. Set in place on the lines nothing listed or decided."""
    from .actions import owner_codes
    codes = owner_codes(conn)
    if not codes:
        return
    for ln in lines:
        parts = str(ln.get("key") or "").split("|")
        if ln.get("held") is None and len(parts) >= 3 and parts[2] in codes and _kind_of(ln) == "collect":
            ln["held"] = "reason"


def _decided(entry: tuple) -> bool:
    """A person's or the owner's decision holds the line: let go or lost, a pattern the owner's policy accepts, or marked
    paid by a person (resolved with no automatic note)."""
    _f, wk, st, _sig, is_auto = entry
    return st in ("dismissed", "lost") or wk == "accepted" or (st == "resolved" and not is_auto)


def _covered(entries: list) -> str | None:
    """How RemitWatch holds a line: 'listed' (Work now or Waiting), 'reason' (a person's or the owner's decision:
    _decided), None (no item, or only items RemitWatch set aside by itself: closed automatically, done, expired, can't be
    checked; those are the disagreements the audit exists to show)."""
    if not entries:
        return None
    if any(e[1] in LISTED and e[2] in OPEN_STATUSES for e in entries):
        return "listed"
    if any(_decided(e) for e in entries):
        return "reason"
    return None


def _held_as(entries: list) -> tuple[str, str | None]:
    """For a gap: how RemitWatch holds the line ('no_item', or the automatic state of its item) and that item's id."""
    if not entries:
        return "no_item", None
    e = sorted(entries, key=lambda x: x[0])[0]
    if e[2] == "resolved" and e[4]:
        return "closed_by_remitwatch", e[0]
    return (str(e[1]) if e[1] else "not_listed"), e[0]


def self_audit(conn: sqlite3.Connection, *, today: Any = None, force: bool = False, why: str = "weekly") -> dict:
    """Once a week (or on demand): (a) coverage: every 2025+ line with recoverable dollars inside a window (a denial, an
    automatic write-off still appealable, an unanswered claim, a short payment, an 835 payment EMA never posted in whole or
    in part, a payment taken back and never paid again, a second payer never billed, an open insurance balance) must have
    an item in Work now or Waiting or a person's (or the owner's policy) decision; every one that does not is a coverage gap
    with its dollars, named with the item RemitWatch closed, expired or set aside by itself when there is one. Beside that
    money, never in it: credits owed back and payment fees withheld, counted the same way; a line no usual payment sizes
    (counted with its charge), the lines past their window and what the rules counted apart, each said with its dollars;
    (b) precision: every Work now item with evidence it is settled (paid
    after or before, the patient's share, worked and waiting, a duplicate listing, a facility twin, past every window) is
    possible wasted work; (c) the confusion matrix by count and dollars, kept week by week; (d) the alert when any new gap
    (no dollar floor) or more than 10 new wasted items appear. Its rules are its own (the answer keys' rules, simplified),
    never the detection code. It reads the 835 archive and the store's own EMA lines (the summary keeps every line the
    ledger holds), the same on both hosts, so it takes no ledger. Returns the summary."""
    ensure_tables(conn)
    t = today_of(today)
    if not force and not audit_due(conn, t):
        return {"skipped": "done this week", "last": conn.execute("SELECT MAX(today) FROM selfcheck_audits").fetchone()[0]}
    t0 = time.time()
    idx = _item_index(conn)
    cov = _cov_all(conn, t, idx)
    notes, counted = cov["notes"], cov["counted"]
    plb = cov["plb"] or {**{f"{b}_cents": 0 for b in PLB_BUCKETS}, "other_by_reason": {}, "total_cents": 0, "n": 0}
    # one line per service, kind of money and payer: two rules that find the same kind of one payer's money on one service
    # count its dollars once (so do two bills of one service: _one_service); money to post, the first payer's money and
    # a next payer's on one service are lines of their own, each in its own row (no dollar dropped)
    uniq, found = _one_per_kind(cov["lines"])
    _hold_owner_codes(conn, uniq)
    past_rows, past_totals, past_recent = _past_window(cov["past"], found, idx, t)
    del cov, found
    # the rules' facts and rows are gone (the audit's memory peak is inside _cov_all): free them before the precision
    # rules read the Work now items, so the serverless tidy run never holds both
    gc.collect()
    listed = [x for x in uniq if x["held"] == "listed"]
    reasons = [x for x in uniq if x["held"] == "reason"]
    gaps = [x for x in uniq if x["held"] is None]
    for g in gaps:
        g["held_as"], g["finding_id"] = _held_as(_line_entries(idx, g))
    # money to recover (to collect, and paid to post): what gaps_n, gaps_cents, the coverage and the matrix count. Credits
    # owed back and payment fees withheld are said beside it in their own figures, never added in
    money = [x for x in uniq if _kind_of(x) in ON_TABLE_KINDS]
    m_listed = [x for x in money if x["held"] == "listed"]
    m_reasons = [x for x in money if x["held"] == "reason"]
    m_gaps = [x for x in money if x["held"] is None]
    wasted = _precision(conn, t)
    week = _week_of(t)
    # a gap is new against the newest audit of an earlier ISO week: a rerun in the same week (by hand, on demand) counts the
    # week's new gaps again, so it never swallows them or clears their alert
    prev = _audit_before(conn, t)
    prev_id = (prev,) if prev else None
    prev_keys: dict[str, set] = defaultdict(set)
    prev_version = None
    if prev_id:
        # a gap is the same line as last week's when it is the same kind of one payer's money on the same service (_line_id:
        # whatever key it was stored under, and either bill of one service under two: _idents); possibly wasted work by
        # its item
        for lst, key, cat in conn.execute("""SELECT list, key, category FROM selfcheck_audit_items WHERE audit_id = ?
                                             AND list IN ('gap', 'wasted')""", (prev_id[0],)):
            prev_keys[lst].add(_line_id(key, cat) if lst == "gap" else key)
        r = conn.execute("SELECT summary FROM selfcheck_audits WHERE audit_id = ?", (prev_id[0],)).fetchone()
        prev_version = str(_ev(r[0] if r else None).get("audit_version") or "0")
    audit_id = f"{t}-{why}"
    # an earlier run of this same audit (the same day, for the same reason: Run the self-audit now pressed twice): the lines
    # it found and the alert tokens it left, read before its lists are replaced, so a line only this run finds is mailed
    rerun = _audit_lines(conn, audit_id)
    conn.execute("DELETE FROM selfcheck_audit_items WHERE audit_id = ?", (audit_id,))
    # the dollars by kind of money (CATEGORY_ROWS), worked out after _cov_all dropped its tables (after the audit's peak);
    # the listed and held lines behind each figure go in the same table (the lists the panel opens)
    blind = meta_get(conn, K_BLIND, {}) or {}
    blind = blind if isinstance(blind, dict) else {}
    rows, totals, kept = _money_rows(uniq, idx, blind, counted, audit_id)
    totals["past_window"] = past_totals
    items = []
    for g in gaps:
        items.append((audit_id, "gap", g.get("skey") or g["key"], g.get("finding_id"), g["category"], g.get("reason"),
                      g.get("payer_group"), g.get("month"), _sized_cents(g), g.get("deadline"),
                      int(bool(prev_id) and prev_keys["gap"].isdisjoint(_idents(g))),
                      int(g.get("sized", True) is not False), _charge_of(g)))
    for w in wasted:
        items.append((audit_id, "wasted", w["finding_id"], w["finding_id"], w.get("category"), w["reason"], w.get("payer_group"),
                      w.get("month"), int(w["cents"]), w.get("deadline"), int(bool(prev_id) and w["finding_id"] not in prev_keys["wasted"]),
                      1, None))
    for x in past_recent:
        items.append((audit_id, "past_window", x["key"], x.get("finding_id"), x["category"], x.get("reason"), x.get("payer_group"),
                      x.get("month"), int(x["cents"]), x.get("deadline"), 0, int(bool(x["sized"])), x.get("charge_cents")))
    items.extend(kept)
    del kept, past_recent
    conn.executemany("""INSERT OR REPLACE INTO selfcheck_audit_items (audit_id, list, key, finding_id, category, reason, payer_group,
                        service_month, cents, deadline, new, sized, charge_cents) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""", items)
    del items
    cols = set(_cols(conn, "findings"))
    ws = "work_state" if "work_state" in cols else "NULL"
    wn_n, wn_cents = conn.execute(f"""SELECT COUNT(*), COALESCE(SUM(shortfall_cents), 0) FROM findings WHERE COALESCE(stale, 0) = 0
                                      AND {ws} = 'work_now' AND category IN ('denial','bundling','downcoding','underpayment')""").fetchone()
    nl_n, nl_cents = conn.execute(f"""SELECT COUNT(*), COALESCE(SUM(shortfall_cents), 0) FROM findings WHERE COALESCE(stale, 0) = 0
                                      AND COALESCE({ws}, '') NOT IN ('work_now', 'waiting')
                                      AND category IN ('denial','bundling','downcoding','underpayment')""").fetchone()
    w_n, w_cents = len(wasted), sum(int(w["cents"]) for w in wasted)
    # listed lines in line dollars only (the units every other cell counts); the Work now items not flagged settled are said
    # beside them in their own dollars, never added in (a matrix frozen before this, with no units, mixed the two)
    matrix = {"needs_work_listed": {"n": len(m_listed), "cents": sum(_sized_cents(x) for x in m_listed), "lines": len(m_listed),
                                    "items": max(0, wn_n - w_n), "items_cents": max(0, wn_cents - w_cents), "units": "lines"},
              "needs_work_missed": {"n": len(m_gaps), "cents": sum(_sized_cents(x) for x in m_gaps)},
              "no_work_listed": {"n": w_n, "cents": w_cents},
              "no_work_not_listed": {"n": nl_n, "cents": nl_cents},
              "held_by_reason": {"n": len(m_reasons), "cents": sum(_sized_cents(x) for x in m_reasons)}}
    new_gaps = [g for g in gaps if prev_id and prev_keys["gap"].isdisjoint(_idents(g))]
    new_wasted = [w for w in wasted if prev_id and w["finding_id"] not in prev_keys["wasted"]]
    mail_gaps, mail_wasted = _mail_tokens(conn, t, audit_id, new_gaps, new_wasted, rerun)
    wasted_alert = _int_setting("REMITWATCH_AUDIT_WASTED_ITEMS", AUDIT_WASTED_ALERT)
    big_new = list(new_gaps)                    # the owner's decision 9: any new gap, of any kind, whatever its dollars
    by_kind_new = _gaps_by_kind(new_gaps)
    # the first audit made by newer money rules than the one this week's new gaps are counted against: its alert names
    # them (lines the new rules count for the first time are new to the audit, not to the practice)
    new_rules = bool(prev_id) and _version_num(prev_version) < _version_num(AUDIT_VERSION)
    # coverage: of the lines with money to recover (and no reason to be left), the share the worklist listed; precision: of
    # the items in Work now, the share the audit found no sign of being already paid or settled
    coverage = {"lines": len(money), "listed": len(m_listed), "held_by_reason": len(m_reasons), "missed": len(m_gaps),
                "missed_cents": sum(_sized_cents(x) for x in m_gaps), "missed_by": dict(Counter(g["held_as"] for g in m_gaps)),
                "share": round(len(m_listed) / (len(m_listed) + len(m_gaps)), 4) if (m_listed or m_gaps) else None}
    precision = {"work_now": wn_n, "possible_waste": w_n, "possible_waste_cents": w_cents,
                 "share": round(1 - w_n / wn_n, 4) if wn_n else None}
    by_kind = _gaps_by_kind(gaps)
    summary = {"audit_id": audit_id, "at": now_of(), "today": t, "why": why, "seconds": round(time.time() - t0, 1),
               "coverage": coverage, "precision": precision,
               # money to recover only (to collect and to post): a line no usual payment sizes is counted here with $0 and
               # its charge said in gaps_unsized_*; credits owed back and payment fees withheld have their own figures
               "gaps_n": len(m_gaps), "gaps_cents": sum(_sized_cents(x) for x in m_gaps),
               "gaps_unsized_n": sum(v["unsized_n"] for k, v in by_kind.items() if k in ON_TABLE_KINDS),
               "gaps_unsized_charge_cents": sum(v["unsized_charge_cents"] for k, v in by_kind.items() if k in ON_TABLE_KINDS),
               "gaps_owed_back_n": by_kind["owed_back"]["n"], "gaps_owed_back_cents": by_kind["owed_back"]["cents"],
               "gaps_withheld_n": by_kind["withheld"]["n"], "gaps_withheld_cents": by_kind["withheld"]["cents"],
               "gaps_by_category": _by(m_gaps, "category"), "gaps_by_payer": _by(m_gaps, "payer_group")[:12],
               "gaps_by_holding": _by(m_gaps, "held_as"),
               "wasted_n": w_n, "wasted_cents": w_cents, "wasted_by_reason": _by(wasted, "reason"),
               "wasted_by_signal": _by(wasted, "signal")[:12], "matrix": matrix,
               "covered_by_category": {c: {"lines": sum(1 for x in uniq if x["category"] == c),
                                           "listed": sum(1 for x in listed if x["category"] == c),
                                           "reason": sum(1 for x in reasons if x["category"] == c),
                                           "gap": sum(1 for x in gaps if x["category"] == c)} for c in CATEGORY_ORDER},
               # the new gaps of money to recover, as gaps_n and gaps_cents count it; new_big_gaps is every new gap of any kind
               # (each raises the alert), new_gaps_by_kind each kind's part
               "new_gaps_n": sum(v["n"] for k, v in by_kind_new.items() if k in ON_TABLE_KINDS),
               "new_gaps_cents": sum(v["cents"] for k, v in by_kind_new.items() if k in ON_TABLE_KINDS),
               "new_gaps_by_kind": by_kind_new, "new_big_gaps": len(big_new),
               "new_wasted_n": len(new_wasted), "first": not bool(prev_id), "notes": notes,
               # the audit that last found new lines this week's earlier audit had not counted (a rerun by hand or on
               # demand): the week's alert is mailed again when it changes, so a new line is never left unmailed
               "mail_gaps": mail_gaps, "mail_wasted": mail_wasted,
               "new_rules": new_rules, "rules_since": prev_version,
               "alert": bool(big_new) or len(new_wasted) > wasted_alert,
               "thresholds": {"gap_cents": 0, "wasted_items": wasted_alert},
               # money on the table by kind (money_table reads it): the rows, their totals, what RemitWatch cannot see (the
               # last blindness reading, with its time) and whether safe mode held the lists when this ran
               "week": week, "rows": rows, "totals": totals, "blind": _blind_summary(blind),
               "safe_mode": _safe_summary(meta_get(conn, K_SAFE, {}) or {}), "audit_version": AUDIT_VERSION,
               # the lines past their window by row, and the account of the payments' own adjustments (counts, dollars and
               # reason codes only)
               "past_window": past_rows, "plb": plb}
    try:        # the week's items listed but already handled, by the evidence that showed it (remitwatch.hindsight)
        from . import hindsight
        summary["misses"] = hindsight.week_summary(conn, t)
    except sqlite3.Error as exc:
        _caught(exc, "audit_misses")
    conn.execute("INSERT OR REPLACE INTO selfcheck_audits (audit_id, at, today, why, summary) VALUES (?,?,?,?,?)",
                 (audit_id, summary["at"], t, why, json.dumps(summary, default=str)))
    # the gaps and the possibly wasted work of the newest three audits, and of the earlier week's audit the next rerun of
    # this week counts its new gaps against; the listed, held and past-window lines of this audit only (the panel opens the
    # newest)
    keep = [r[0] for r in conn.execute("SELECT audit_id FROM selfcheck_audits ORDER BY today DESC, at DESC LIMIT 3")]
    keep += [prev_id[0]] if prev_id else []
    conn.execute(f"DELETE FROM selfcheck_audit_items WHERE audit_id NOT IN ({','.join('?' * len(keep))})", keep)
    conn.execute("DELETE FROM selfcheck_audit_items WHERE list IN ('listed', 'held', 'past_window') AND audit_id <> ?", (audit_id,))
    weeks = _audit_weeks(conn, t)
    meta_set(conn, K_AUDIT, {"latest": summary, "weeks": weeks, "at": summary["at"], "coverage": coverage,
                             "precision": precision, "matrix": matrix, "week": week, "rows": rows, "totals": totals})
    conn.commit()
    return summary


def _audit_lines(conn: sqlite3.Connection, audit_id: str) -> tuple[str, dict, dict] | None:
    """A stored audit's time, its gap lines (by _line_id) and possibly wasted items (by finding id), and its summary; None
    when that audit is not on file."""
    row = conn.execute("SELECT at, summary FROM selfcheck_audits WHERE audit_id = ?", (audit_id,)).fetchone()
    if not row:
        return None
    had: dict[str, set] = defaultdict(set)
    for lst, key, cat in conn.execute("""SELECT list, key, category FROM selfcheck_audit_items WHERE audit_id = ?
                                         AND list IN ('gap', 'wasted')""", (audit_id,)):
        had[lst].add(_line_id(key, cat) if lst == "gap" else key)
    return str(row[0] or ""), had, _ev(row[1])


def _next_token(audit_id: str, before: Any) -> str:
    """A token the week's alert has not carried: the audit's id, numbered past the token an earlier run of the same audit
    left (a second run the same day for the same reason keeps the id, so its token must still change)."""
    prev = _mail_token(before)
    if not prev or prev.split("#")[0] != audit_id:
        return audit_id
    head, _sep, k = prev.partition("#")
    return f"{audit_id}#{int(k) + 1 if k.isdigit() else 2}"


def _mail_tokens(conn: sqlite3.Connection, today: str, audit_id: str, new_gaps: list[dict], new_wasted: list[dict],
                 rerun: tuple[str, dict, dict] | None = None) -> tuple[str | None, str | None]:
    """Which audit's new lines the week's AUDIT_GAPS and WASTED_WORK alerts last named: a new token when this audit found a
    new line the week's newest earlier audit had not counted (a gap or possibly wasted item that audit did not list: a
    rerun by hand or on demand found it mid-week), else that audit's (None when neither found any). The week's newest
    earlier audit is another audit of the week or an earlier run of this same one (`rerun`: the same day and reason, read
    before its lists were replaced), whichever ran last. A rerun with the same new lines keeps the token, so its alert
    stands as mailed; one with a line no mail named changes it (_next_token: never the token it replaces), and the alert
    is mailed again (alerts.AlertEngine.run). The lists of the week's audits are kept (self_audit keeps the newest three)."""
    mon = _week_monday(today)
    refs = [rerun] if rerun else []
    if mon:
        same = conn.execute("""SELECT audit_id FROM selfcheck_audits WHERE today >= ? AND today < ? AND audit_id <> ?
                               ORDER BY today DESC, at DESC LIMIT 1""",
                            (mon.isoformat(), (mon + timedelta(days=7)).isoformat(), audit_id)).fetchone()
        other = _audit_lines(conn, same[0]) if same else None
        if other:
            refs.append(other)
    if not refs:
        return (audit_id if new_gaps else None), (audit_id if new_wasted else None)
    _at, had, before = max(refs, key=lambda r: r[0])
    fresh_gaps = any(had["gap"].isdisjoint(_idents(g)) for g in new_gaps)
    fresh_wasted = any(w["finding_id"] not in had["wasted"] for w in new_wasted)
    return (_next_token(audit_id, before.get("mail_gaps")) if fresh_gaps else _mail_token(before.get("mail_gaps")),
            _next_token(audit_id, before.get("mail_wasted")) if fresh_wasted else _mail_token(before.get("mail_wasted")))


def audit_figures(summary: dict) -> dict:
    """What a cycle's own summary (its status and run log on both hosts) keeps of an audit: counts, dollars and whether it
    alerted. Never a line's key (a bill and a date of service are patient data: they stay in the store)."""
    tot = summary.get("totals") if isinstance(summary.get("totals"), dict) else {}
    return {**{k: summary.get(k) for k in ("gaps_n", "gaps_cents", "gaps_unsized_n", "gaps_owed_back_cents", "gaps_withheld_cents",
                                           "wasted_n", "alert")},
            "on_table_cents": tot.get("on_table_cents"), "share_cents": tot.get("share_cents")}


# one category per line, the most actionable first (the answer key's R20): a line two rules find is counted once, by the
# first of these that finds it
CATEGORY_ORDER = ("era_payment_not_posted", "taken_back_in_window", "auto_written_off_appealable", "denial_in_window",
                  "short_vs_payer_rate", "secondary_not_billed", "open_balance_in_window", "unanswered_in_filing_limit",
                  "credit_owed_back", "fee_withheld")
# each category in plain words (the Data tab's lists, Data health): ops.js OP_CATEGORY says the same
CATEGORY_WORDS = {"era_payment_not_posted": "an 835 payment EMA never posted", "taken_back_in_window": "a payment taken back, never paid again",
                  "auto_written_off_appealable": "written off by EMA, still appealable", "denial_in_window": "a denial inside its window",
                  "short_vs_payer_rate": "paid below the payer's own rate", "secondary_not_billed": "a second payer never billed",
                  "open_balance_in_window": "an open balance nobody answered",
                  "unanswered_in_filing_limit": "never answered, still inside the filing limit",
                  "credit_owed_back": "a credit to refund or fix", "fee_withheld": "payment fees withheld"}

# Money on the table, by kind of money: one row per kind, the one table the two 95s share (plans/HANDOFF.md 2e and 3a).
# key: never changes once stored (the weekly entries keep their rows by it): add a row, never rename one. kind: money to
# collect from a payer, money paid that EMA must post, money owed back (a credit to refund or fix), money withheld (a
# payment vendor's fees) or money to move (EMA posted it under the right check to other lines); only collect and post are
# money on the table, the other three are said beside it and never added. since: the audit version a row came with (an
# audit stored before it has no rule for it: never "none").
# audit: the self-audit's own categories the row counts (the owner's line is counted on Today, with no money rule of the
# audit's). feeds: the data the row's rules read, for its blind dollars (selfcheck.blindness's sources: the 835s, EMA's
# Production report). Other: any category no row names, shown and never dropped.
CATEGORY_ROWS: tuple[dict, ...] = (
    {"key": "denials", "label": "Denials", "kind": "collect", "audit": ("denial_in_window", "auto_written_off_appealable"),
     "feeds": ("835", "production")},
    {"key": "short_payments", "label": "Short payments", "kind": "collect", "audit": ("short_vs_payer_rate",), "feeds": ("835",)},
    {"key": "never_answered", "label": "Never answered", "kind": "collect", "audit": ("unanswered_in_filing_limit",),
     "feeds": ("production", "835")},
    {"key": "second_payer", "label": "Second payer never billed", "kind": "collect", "audit": ("secondary_not_billed",),
     "feeds": ("production", "835")},
    {"key": "open_balance", "label": "Open balance in EMA", "kind": "collect", "audit": ("open_balance_in_window",),
     "feeds": ("production", "835")},
    {"key": "not_posted", "label": "Payments EMA never posted", "kind": "post", "audit": ("era_payment_not_posted",),
     "feeds": ("835", "production")},
    # a service's money that EMA posted under its check to other lines or claims (the check holds no shortfall for it):
    # a posting to move in EMA, said beside the money on the table and never in it (counted apart, as a note: no list)
    {"key": "posted_elsewhere", "label": "Posted by EMA to other lines of the same check", "kind": "move",
     "audit": ("era_payment_posted_elsewhere",), "feeds": ("835", "production"), "since": "3"},
    {"key": "takebacks", "label": "Takebacks", "kind": "collect", "audit": ("taken_back_in_window",), "feeds": ("835",)},
    {"key": "credits", "label": "Credits to refund or fix", "kind": "owed_back", "audit": ("credit_owed_back",),
     "feeds": ("production",)},
    {"key": "fees", "label": "Payment fees withheld", "kind": "withheld", "audit": ("fee_withheld",), "feeds": ("835",)},
    {"key": "owner", "label": "The owner's line", "kind": "collect", "audit": (), "feeds": ()},
    {"key": "other", "label": "Other", "kind": "collect", "audit": (), "feeds": ()},
)
ROWS: dict[str, dict] = {r["key"]: r for r in CATEGORY_ROWS}
ROW_OF: dict[str, str] = {c: r["key"] for r in CATEGORY_ROWS for c in r["audit"]}
ON_TABLE_KINDS = ("collect", "post")
# the money rules' version the summary names. 1: the money by kind (plan step 3a); 2: takebacks, credits and payment fees,
# a line with no usual payment counted with its charge, partial postings, CO-209, CO-24 and CO-29, and the lines past their
# window counted (3c); 3: a whole claim's denial, a second payer's denial, each unit of one code denied, money paid at the
# claim's level, a check EMA posted before Production's first posting and a check a recoupment netted to $0 (the
# verification of the second fix round); 4: the money round's rules that can count a line the earlier ones did not
# (plans/progress/money-gaps.md): a payer's rate read from what it allowed beside the patient's share (a remittance whose
# allowed amount only repeats the payment) and in the line of business its plan's contract class names (SP4, SP7); a
# whole claim's denial holding only the services it lists, and a person's decision on an item the rules no longer raise
# holding only the work it was about (the holdings review); an automatic write-off dated and sized by the payer that
# denied it, its window run from that payer's remittance, a write-off pattern read with the line's first modifier, and a
# Medicaid second payer's denial counted up to Medicaid's rate (AW9b, AW2, AW6c, AW8 (ii)), and a denial the payer priced
# that EMA wrote off counted, its allowed amount the patient's only as far as EMA left it on the patient's side; CO-42 or
# B6 alone on a line that brought nothing counted as the whole line's denial (step 5's denials and write-offs); a short
# payment read in its setting and a later procedure held to the payer's own share of the rate (SP3, SP8). A rule that
# only takes lines out, holds them or counts them apart (AW6a, AW9a, AW10, SP6; one service under two bills counted once;
# a G2211 EMA wrote off held by the question of the payer its 835 names) needs no new version.
# The first audit of a new version names its new rules in its alert (NEW_RULES_WORDS, in the same order)
AUDIT_VERSION = "4"
NEW_RULES_WORDS = {"2": "takebacks, credits, payment fees, checks EMA posted only in part, money a payer sends to the second payer "
                        "(CO-209), capitation (CO-24) and timely filing (CO-29) denials",
                   "3": "claims denied as a whole, a second payer's denial, each lesion of one code denied, money a payer paid "
                        "at the claim's level, checks paid before EMA's Production report begins and checks a recoupment took "
                        "to $0",
                   "4": "a payer's usual rate read from what it allowed beside the patient's share, where its remittance "
                        "repeats the payment as the amount allowed, and in the line of business a plan's contract class "
                        "names (a Medicare Advantage plan filed as commercial); a whole claim's denial holding only the "
                        "services it lists, and a person's decision on an item the rules no longer raise holding only the "
                        "work it was about; an automatic write-off dated and sized by the payer that denied it, its window "
                        "run from that payer's remittance, a write-off pattern read with the modifier the line was billed "
                        "with, a Medicaid second payer's denial counted up to Medicaid's rate, and a denial the payer "
                        "priced that EMA wrote off counted, its allowed amount the patient's share only as far as EMA left "
                        "that money on the patient's side (for a charge posted before EMA's Production report begins, only "
                        "where EMA posted a patient's share under the payer that denied); CO-42 or B6 alone on a line that "
                        "brought nothing and put nothing on the patient or a next payer counted as the denial of the whole "
                        "line; a short payment read in its setting (a facility line held to the payer's facility rate), and a "
                        "later procedure held to the payer's own share of its rate"}
AUDIT_LISTS = ("gap", "wasted", "listed", "held", "past_window")
PAST_RECENT_DAYS = 90               # a line past its window closed within these days is listed (selfcheck_audit_items)
PAST_FIGURES = ("n", "cents", "recent_n", "recent_cents", "unsized_n", "unsized_charge_cents", "recent_unsized_n",
                "recent_unsized_charge_cents")
# what a rule counts apart from its lines, never a line and never in the dollars on the table (each row's own figures):
# payments too recent or too old to check against EMA (unchecked), a denial part paid with no usual payment to judge it,
# a timely-filing denial with no proof of a timely send (filed late: lost), a service paid twice by one payer while EMA
# holds one payment (a possible refund), a bill paid on a check EMA posted that has no EMA lines to compare (nolines), a
# write-off on a claim EMA shows voided while its charge stays on the line and no item lists it (voided: its usual
# payment, and the charge of the lines no usual payment sizes), a Medicaid second payer's denial with no Medicaid rate on
# file for the code and no item that holds it (medicaid_second: its charge), a line in a facility setting whose payer has
# no facility rate of its own to judge it by (no_facility_rate), a line short of a rate too few of the payer's lines show
# to prove it (thin_rate), a payer's bonus paid as a claim of its own on a check EMA never posted (bonus: money outside any
# claim, never posted to one)
NOTE_FIGURES = ("unchecked_n", "unchecked_cents", "part_paid_n", "part_paid_charge_cents", "filed_late_n", "filed_late_cents",
                "filed_late_charge_cents", "paid_twice_n", "paid_twice_cents", "nolines_n", "nolines_cents",
                "explained_n", "explained_cents", "moved_n", "moved_cents", "to_patient_n", "to_patient_cents",
                "not_chased_n", "not_chased_cents", "voided_n", "voided_cents", "voided_charge_cents",
                "medicaid_second_n", "medicaid_second_charge_cents", "no_facility_rate_n", "no_facility_rate_cents",
                "thin_rate_n", "thin_rate_cents", "bonus_n", "bonus_cents")
PLB_BUCKETS = ("fee", "recouped", "returned", "interest", "adjustment", "other")
PLB_CODE = re.compile(r"^[A-Z0-9]{1,3}$")     # an 835 PLB adjustment reason code (WO, FB, L6, 72...): the only shape kept by name
WEEKS_SHOWN = 26                    # ISO weeks of money on the table kept in meta and drawn on Results
# a figure's lines no usual payment sizes, by state (listed, held, gap) and the owner's part of the listed, with their
# charge: each figure names them, never "$0"
UNSIZED_FIGURES = ("listed_unsized_n", "listed_unsized_charge_cents", "held_unsized_n", "held_unsized_charge_cents",
                   "gap_unsized_n", "gap_unsized_charge_cents", "listed_owner_unsized_n", "listed_owner_unsized_charge_cents")
ROW_FIGURES = ("listed_n", "listed_cents", "held_n", "held_cents", "gap_n", "gap_cents", "unsized_n", "unsized_charge_cents",
               "share_cents", "share_n") + UNSIZED_FIGURES
NO_ENTRY_LIMIT = 10 ** 9            # a list behind a figure holds every line the figure counts


def row_of(category: Any) -> str:
    """The row of CATEGORY_ROWS a self-audit category counts in: 'other' for one no row names (never dropped)."""
    return ROW_OF.get(str(category or ""), "other")


def _kind_of(ln: dict) -> str:
    """The kind of money a line is (its row's): collect, post, owed_back or withheld."""
    return ROWS[row_of(ln.get("category"))]["kind"]


# a next payer's money (a second payer never billed, an open balance after a crossover): never the first payer's, so a
# line of it and one of the first payer's on one service are two lines (_one_per_kind)
NEXT_PAYER = frozenset({"secondary_not_billed", "open_balance_in_window"})


def _turn_of(category: Any) -> str:
    """Whose turn the money of a line is: a next payer's ('next': NEXT_PAYER) or the first payer's ('first': a denial, a
    write-off, a takeback, a short payment, a claim never answered; and the money to post, owed back or withheld)."""
    return "next" if str(category or "") in NEXT_PAYER else "first"


def _ident(ln: dict) -> tuple[str, str, str]:
    """A line's identity among the audit's lines: its service's key, its kind of money and whose turn the money is."""
    return ln["key"], _kind_of(ln), _turn_of(ln.get("category"))


def _idents(ln: dict) -> list[tuple[str, str, str]]:
    """A line's identity (_ident) and, for one service under two bills, the other bill's (_one_service: 'also'): a gap is
    the same line as last week's, or as an earlier run's of the week, under either bill."""
    kind, turn = _kind_of(ln), _turn_of(ln.get("category"))
    return [_ident(ln)] + [(k, kind, turn) for k in ln.get("also") or ()]


def _rank(category: Any) -> int:
    """A category's place in CATEGORY_ORDER (after every one it names when it names none)."""
    return CATEGORY_ORDER.index(category) if category in CATEGORY_ORDER else 99


def _one_service(first: dict[tuple, dict], found: set) -> set[int]:
    """One service under two bills: EMA's write-off of a denial whose 835 answered another bill of the same patient, date
    and code (the line's 'alt' keys: _Facts.posted_835, _alt_entries) and the line of the same kind of money and payer's
    turn another rule finds under that bill (the denial rule's line of that 835) are the same dollars, counted once. The
    two rules read different items and days (the write-off both bills' items and the denial EMA wrote off, the 835's
    line its own bill's and its newest denial), so the line that counts them is a gap when either is one, never held by
    a reading the other contradicts: the first of CATEGORY_ORDER among the gaps, else among them all. It names the other
    bill's key ('also': _idents). Two write-off lines are two of EMA's lines, never merged, and the line of a bill that
    EMA posted on two of its lines (two units of one 835 claim) is left its own line, as each of them is: no line of
    EMA's is ever dropped for it. Returns the ids of the lines another line counts; `found` gains the other bills'
    identities (_past_window counts the service once)."""
    alts = [(ident, ln) for ident, ln in first.items() if ln.get("alt")]
    named = Counter((a, ident[1], ident[2]) for ident, ln in alts for a in ln["alt"])
    gone: set[int] = set()
    for (_key, kind, turn), ln in alts:
        group = [ln]
        for a in ln["alt"]:
            found.add((a, kind, turn))
            o = first.get((a, kind, turn))
            if o is not None and o is not ln and o.get("category") != ln.get("category") and named[(a, kind, turn)] == 1:
                group.append(o)
        if len(group) < 2:
            continue
        keep = min([x for x in group if x.get("held") is None] or group, key=lambda x: _rank(x.get("category")))
        keep["also"] = sorted({x["key"] for x in group if x is not keep})
        gone.update(id(x) for x in group if x is not keep)
    return gone


def _one_per_kind(lines: list[dict]) -> tuple[list[dict], set]:
    """The audit's lines, one per service (its key), kind of money (its row's: to collect, to post, owed back, withheld)
    and payer whose turn it is (_turn_of: the first payer's money, or a next payer's), in CATEGORY_ORDER. Two rules that
    find the same kind of one payer's money on one service find the same dollars: they are counted once, by the first of
    CATEGORY_ORDER (the answer key's R20); so are EMA's write-off of a denial whose 835 answered another bill of the same
    service and that 835's own line under its bill (_one_service: a gap when either is one). Lines of different kinds, or
    of two payers, on one service are different money (a check EMA posted short and a short payment against the payer's
    own rate; a short payment and the coinsurance the second payer owes): each stays, in its own row, judged by that
    service's items. A next payer's line sized from EMA's balance (basis 'ema': no 835 named its share) keeps only what is
    left beyond the first payer's own line on the service (unless EMA wrote that line's money off by its posting rule:
    then its balance never held it). Each line gets the key the audit's lists store it under ('skey'): its service's key,
    and for a second line on one service the key with its row added (a list keeps one line per key). Returns the lines
    and the (service, kind, turn) triples the rules found inside a window, the other bill's of one service under two
    among them (_past_window counts a service once per each). The lines are changed in place (no copy: the tidy run's
    memory)."""
    first: dict[tuple, dict] = {}
    for ln in sorted(lines, key=lambda x: _rank(x["category"])):
        first.setdefault(_ident(ln), ln)
    found = set(first)
    gone = _one_service(first, found)
    out: list[dict] = []
    stored: set[str] = set()
    for (key, kind, turn), ln in first.items():
        if id(ln) in gone:
            continue                    # one service under two bills: the line that counts it is another bill's
        if turn == "next" and kind == "collect" and ln.get("basis") == "ema" and ln.get("sized", True) is not False:
            fp = first.get((key, "collect", "first"))
            # EMA's balance holds the first payer's money still owed, never money EMA's posting rule wrote off (an automatic
            # write-off still appealable is out of the balance: the next payer's share is the balance as it is)
            if fp is not None and fp.get("category") != "auto_written_off_appealable":
                left = int(ln.get("cents") or 0) - _sized_cents(fp)
                if left <= 0:
                    continue
                ln["cents"] = left
        ln["skey"] = key if key not in stored else f"{key}|{row_of(ln['category'])}"
        stored.add(key)
        out.append(ln)
    return out, found


def _line_id(key: Any, category: Any) -> tuple[str, str, str]:
    """A stored line's identity: its service's key (whatever key it was stored under: _one_per_kind adds a row to a second
    line's), its kind of money and whose turn the money is (_ident). A credit's or a month's payment fees' key is its own."""
    k = str(key or "")
    if not k.startswith((CREDIT_KEY, FEE_KEY)):
        k = "|".join(k.split("|")[:3])
    return k, ROWS[row_of(category)]["kind"], _turn_of(category)


def _sized_cents(ln: dict) -> int:
    """A line's dollars, $0 for one its rule could not size (counted with its charge, never in the dollars)."""
    return int(ln.get("cents") or 0) if ln.get("sized", True) is not False else 0


def _gaps_by_kind(gaps: list[dict]) -> dict[str, dict]:
    """Gaps by kind of money: {kind: {n, cents (sized only), unsized_n, unsized_charge_cents}}, every kind present."""
    out = {r["kind"]: {"n": 0, "cents": 0, "unsized_n": 0, "unsized_charge_cents": 0} for r in CATEGORY_ROWS}
    for g in gaps:
        k = out[_kind_of(g)]
        k["n"] += 1
        k["cents"] += _sized_cents(g)
        if g.get("sized", True) is False:
            k["unsized_n"] += 1
            k["unsized_charge_cents"] += int(g.get("charge_cents") or 0)
    return out


def _version_num(v: Any) -> int:
    try:
        return int(str(v or "0"))
    except ValueError:
        return 0


def _past_window(past: list[tuple], inwin: set, idx: dict, today: str) -> tuple[dict, dict, list[dict]]:
    """The lines past their window by RemitWatch's own window rules (hole 4: counted, never dropped, never on the table),
    each service once per kind of money and payer (the first of its categories in CATEGORY_ORDER; a service with a line of
    the same kind and payer inside another rule's window is that line: `inwin` holds those (service, kind, turn) triples,
    _one_per_kind): per row {n, cents,
    recent_n, recent_cents, and the lines no usual payment sizes with their charge: unsized_n, unsized_charge_cents,
    recent_unsized_n, recent_unsized_charge_cents} (recent: closed within PAST_RECENT_DAYS; rows with none left out), the
    totals over every row, and the recent lines for the list ('past_window', with the item that holds each when there is
    one)."""
    since = _add(today, -PAST_RECENT_DAYS) or ""
    seen: set[tuple] = set()
    stored: set[str] = set()
    rows: dict[str, dict] = {}
    recent: list[dict] = []
    for key, cat, reason, grp, month, cents, deadline, sized, charge in sorted(
            past, key=lambda x: (CATEGORY_ORDER.index(x[1]) if x[1] in CATEGORY_ORDER else 99, str(x[0]))):
        ident = (key, ROWS[row_of(cat)]["kind"], _turn_of(cat))
        if ident in inwin or ident in seen:
            continue                    # the same money on a service another line counts (in its window or past it)
        seen.add(ident)
        r = rows.setdefault(row_of(cat), {f: 0 for f in PAST_FIGURES})
        r["n"] += 1
        r["cents"] += int(cents or 0)
        if not sized:                   # no usual payment sizes it: counted with its charge, never as $0
            r["unsized_n"] += 1
            r["unsized_charge_cents"] += int(charge or 0)
        if str(deadline) >= since:
            r["recent_n"] += 1
            r["recent_cents"] += int(cents or 0)
            if not sized:
                r["recent_unsized_n"] += 1
                r["recent_unsized_charge_cents"] += int(charge or 0)
            ents = _key_entries(idx, key)
            ents = idx["service"].get(tuple(str(key).split("|"))) if ents is None else ents
            _how, fid = _held_as(ents or [])
            recent.append({"key": key if key not in stored else f"{key}|{row_of(cat)}", "category": cat, "reason": reason,
                           "payer_group": grp, "month": month, "cents": int(cents or 0), "deadline": deadline,
                           "sized": bool(sized), "charge_cents": charge, "finding_id": fid})
            stored.add(key)
    totals = {f: sum(r[f] for r in rows.values()) for f in PAST_FIGURES}
    return rows, totals, recent


def _share(part: Any, whole: Any) -> float | None:
    """part over whole cut (never rounded up) to four places, so 99.996% reads 0.9999 and is never shown as 100%; None for
    nothing on either side."""
    part, whole = int(part or 0), int(whole or 0)
    return (part * 10000 // whole) / 10000 if whole > 0 else None


def _pct_down(share: Any) -> int | None:
    """A share (four places, as _share cuts it) as a whole percent, rounded down."""
    try:
        return None if share is None else int(round(float(share) * 10000)) // 100
    except (TypeError, ValueError):
        return None


def _holders(idx: dict, ln: dict) -> list:
    """The items that decided how a line is held, as its rule read them (_line_entries)."""
    return _line_entries(idx, ln)


def _row_blind(row: dict, blind: dict) -> dict:
    """What the row cannot see (blindness's own formula, limited to the row's feeds): the 835 feed's dollars when the row
    rests on the 835s, plus the largest stale EMA report's it rests on. Never summed across rows."""
    feeds = set(row["feeds"])
    srcs = [s for s in (blind.get("sources") or []) if isinstance(s, dict) and s.get("source") in feeds]
    c835 = [int(s.get("cents") or 0) for s in srcs if s.get("source") == "835"]
    ema = [int(s.get("cents") or 0) for s in srcs if s.get("source") != "835"]
    since = min((str(s["since"])[:10] for s in srcs if s.get("since")), default=None)
    return {"feeds": list(row["feeds"]), "cents": sum(c835) + max(ema, default=0), "since": since}


def _blind_summary(blind: dict) -> dict:
    """The last blindness reading as the audit keeps it: numbers and days only (its words stay in its own meta)."""
    srcs = [s for s in (blind.get("sources") or []) if isinstance(s, dict)]
    return {"cents": int(blind.get("cents") or 0), "at": blind.get("at"),
            "sources": [{"source": s.get("source"), "since": str(s["since"])[:10] if s.get("since") else None,
                         "days": s.get("days"), "cents": int(s.get("cents") or 0)} for s in srcs]}


def _safe_summary(safe: Any) -> dict:
    on = bool(isinstance(safe, dict) and safe.get("on"))
    return {"on": on, "since": safe.get("since") if on else None}


def _money_rows(uniq: list[dict], idx: dict, blind: dict, unchecked: list[dict], audit_id: str) -> tuple[dict, dict, list]:
    """Money on the table by row (CATEGORY_ROWS), from the lines the audit found and the item index it already holds: for
    each row the lines the lists hold (listed: an item in Work now or Waiting; the part only the owner's items hold), the
    lines a person or the owner's policy decided (held), the lines no item works (gap), in counts and dollars, the dollar
    and line shares, its blind dollars and (payments too recent or too old to check) its unchecked ones; the totals over the
    money to collect and to post; and the listed and held rows behind each figure, each with the item that holds it (the
    lowest id among the items that list it, or the one that decided it). A line its rule could not size (3c: no usual
    payment on file) counts in the lines with its charge apart, never in the dollars: unsized_n and unsized_charge_cents
    over the lines on the table, and each state's own (UNSIZED_FIGURES), so every figure that holds one names it with its
    charge, never as "$0". `unchecked` holds the rules' note rows ({category, NOTE_FIGURES...}: what a rule counted apart,
    never a line), added to their rows' own figures."""
    from .detect import OWNER_WORK_SIGNALS
    rows: dict[str, dict] = {}
    for r in CATEGORY_ROWS:
        rows[r["key"]] = {"label": r["label"], "kind": r["kind"], "has_rule": bool(r["audit"]), "listed_n": 0, "listed_cents": 0,
                          "listed_owner_n": 0, "listed_owner_cents": 0, "held_n": 0, "held_cents": 0, "gap_n": 0, "gap_cents": 0,
                          "unsized_n": 0, "unsized_charge_cents": 0, **{f: 0 for f in UNSIZED_FIGURES + NOTE_FIGURES}}
    kept: list[tuple] = []
    for ln in uniq:
        r = rows[row_of(ln.get("category"))]
        r["has_rule"] = True
        sized = ln.get("sized", True) is not False
        cents = int(ln.get("cents") or 0) if sized else 0
        state = "listed" if ln.get("held") == "listed" else "held" if ln.get("held") == "reason" else "gap"
        r[state + "_n"] += 1
        r[state + "_cents"] += cents
        if not sized:
            r[state + "_unsized_n"] += 1
            r[state + "_unsized_charge_cents"] += int(ln.get("charge_cents") or 0)
            if state != "held":
                r["unsized_n"] += 1
                r["unsized_charge_cents"] += int(ln.get("charge_cents") or 0)
        if state == "gap":
            continue
        ents = _holders(idx, ln)
        if state == "listed":
            by = [e for e in ents if e[1] in LISTED and e[2] in OPEN_STATUSES]
            if by and all(e[3] in OWNER_WORK_SIGNALS for e in by):
                r["listed_owner_n"] += 1
                r["listed_owner_cents"] += cents
                if not sized:           # the owner's part names its lines no usual payment sizes with their charge
                    r["listed_owner_unsized_n"] += 1
                    r["listed_owner_unsized_charge_cents"] += int(ln.get("charge_cents") or 0)
        else:
            by = [e for e in ents if _decided(e)]
        kept.append((audit_id, state, ln.get("skey") or ln["key"], min(e[0] for e in by) if by else None, ln.get("category"), ln.get("reason"),
                     ln.get("payer_group"), ln.get("month"), cents, ln.get("deadline"), 0, int(sized), _charge_of(ln)))
    for u in unchecked:
        r = rows[row_of(u.get("category"))]
        for f in NOTE_FIGURES:
            r[f] += int(u.get(f) or 0)
    for key, r in rows.items():
        r["share_cents"] = _share(r["listed_cents"], r["listed_cents"] + r["gap_cents"])
        r["share_n"] = _share(r["listed_n"], r["listed_n"] + r["gap_n"])
        r["blind"] = _row_blind(ROWS[key], blind)
    on = [r for r in rows.values() if r["kind"] in ON_TABLE_KINDS]
    tot = {f: sum(r[f] for r in on) for f in ("listed_n", "listed_cents", "gap_n", "gap_cents", "held_n", "held_cents",
                                              "listed_owner_n", "listed_owner_cents", "unsized_n", "unsized_charge_cents")
                                             + UNSIZED_FIGURES + NOTE_FIGURES}
    tot["on_table_n"] = tot["listed_n"] + tot["gap_n"]
    tot["on_table_cents"] = tot["listed_cents"] + tot["gap_cents"]
    tot["share_cents"] = _share(tot["listed_cents"], tot["on_table_cents"])
    tot["share_n"] = _share(tot["listed_n"], tot["on_table_n"])
    tot["by_kind"] = {}
    for k in ON_TABLE_KINDS:
        part = [r for r in on if r["kind"] == k]
        listed_c, gap_c = sum(r["listed_cents"] for r in part), sum(r["gap_cents"] for r in part)
        tot["by_kind"][k] = {"listed_n": sum(r["listed_n"] for r in part), "gap_n": sum(r["gap_n"] for r in part),
                             "listed_cents": listed_c, "gap_cents": gap_c, "on_table_cents": listed_c + gap_c}
    beside = lambda k: sum(r["listed_cents"] + r["gap_cents"] for r in rows.values() if r["kind"] == k)     # noqa: E731
    tot["beside"] = {"owed_back_cents": beside("owed_back"), "withheld_cents": beside("withheld"),
                     # what EMA posted under the same check to other lines: counted apart on its own row, never a line
                     "moved_n": sum(r["moved_n"] for r in rows.values() if r["kind"] == "move"),
                     "moved_cents": sum(r["moved_cents"] for r in rows.values() if r["kind"] == "move")}
    tot["blind_cents"] = int(blind.get("cents") or 0)          # blindness's own figure, once: never a sum of the rows'
    return rows, tot, kept


def _week_monday(iso: Any) -> date | None:
    d = _d(iso)
    if not d:
        return None
    y, w, _ = d.isocalendar()
    return date.fromisocalendar(y, w, 1)


def _last_weeks(iso: Any, n: int = WEEKS_SHOWN) -> list[str]:
    """The n ISO weeks ending with iso's, oldest first ('2026-W47')."""
    mon = _week_monday(iso)
    return [_week_of(mon - timedelta(weeks=i)) for i in range(n - 1, -1, -1)] if mon else []


def _audit_before(conn: sqlite3.Connection, today: str) -> str | None:
    """The newest audit of an ISO week before today's: what this week's new gaps are counted against."""
    mon = _week_monday(today)
    if not mon:
        return None
    r = conn.execute("SELECT audit_id FROM selfcheck_audits WHERE today < ? ORDER BY today DESC, at DESC LIMIT 1",
                     (mon.isoformat(),)).fetchone()
    return r[0] if r else None


def _week_entry(audit_id: str, at: Any, today: str, why: Any, x: dict) -> dict:
    """One week's figures as meta keeps them (rows None for an audit from before the money by kind)."""
    tot = x.get("totals") if isinstance(x.get("totals"), dict) else {}
    rows = x.get("rows") if isinstance(x.get("rows"), dict) else None
    safe = x.get("safe_mode") if isinstance(x.get("safe_mode"), dict) else None
    blind = x.get("blind") if isinstance(x.get("blind"), dict) else None
    return {"week": _week_of(today), "today": today, "audit_id": audit_id, "why": why, "at": at,
            "safe_mode": bool(safe.get("on")) if safe is not None else None,
            "blind_cents": blind.get("cents") if blind is not None else None,
            # the figure's lines with it: those no usual payment sizes are named with their charge on the week's box
            **{k: tot.get(k) for k in ("on_table_cents", "listed_cents", "gap_cents", "held_cents", "share_cents", "share_n",
                                       "on_table_n", "unsized_n", "unsized_charge_cents")},
            "rows": None if rows is None else {k: {f: v.get(f) for f in ROW_FIGURES} for k, v in rows.items() if isinstance(v, dict)},
            "gaps_n": x.get("gaps_n"), "gaps_cents": x.get("gaps_cents"), "wasted_n": x.get("wasted_n"),
            "wasted_cents": x.get("wasted_cents"), "matrix": x.get("matrix")}


def _audit_weeks(conn: sqlite3.Connection, today: str) -> list[dict]:
    """The 26 ISO weeks ending with today's, one entry each, oldest first: the newest audit of each week (by its day, then
    its time), so a by-hand or on-demand audit replaces its week's entry; selfcheck_audits keeps every audit as history. A
    week with no audit has no entry (a hole, never filled), and a summary that cannot be read is left out."""
    mon = _week_monday(today)
    if not mon:
        return []
    lo, hi = (mon - timedelta(weeks=WEEKS_SHOWN - 1)).isoformat(), (mon + timedelta(days=7)).isoformat()
    best: dict[str, dict] = {}
    for aid, at, tdy, why, s in conn.execute("""SELECT audit_id, at, today, why, summary FROM selfcheck_audits
                                                WHERE today >= ? AND today < ? ORDER BY today, at""", (lo, hi)):
        x = _ev(s)
        wk = _week_of(tdy)
        if x and wk:
            best[wk] = _week_entry(aid, at, str(tdy)[:10], why, x)
    return [best[k] for k in sorted(best)]


def _by(rows: list[dict], key: str) -> list[dict]:
    agg: dict[str, list] = defaultdict(lambda: [0, 0])
    for r in rows:
        a = agg[str(r.get(key) or "")]
        a[0] += 1
        a[1] += int(r.get("cents") or 0)
    return [{key: k, "n": v[0], "cents": v[1]} for k, v in sorted(agg.items(), key=lambda kv: -kv[1][1])]


def _usual_rates(conn: sqlite3.Connection, since: str | None = "default") -> dict:
    """What each payer group usually allows for a code: the median allowed amount of its paid one-unit lines (from
    `since`, by default the year before the gates' population), with at least 3 lines. {(payer group, code): cents}."""
    lo = _add(SERVICE_FROM, -365) if since == "default" else (since or "0000")
    counts: dict[tuple, Counter] = defaultdict(Counter)
    for name, cfi, code, allowed, n in conn.execute(
            """SELECT l.payer_name, c.claim_filing_indicator, COALESCE(l.original_procedure_code, l.procedure_code),
                      COALESCE(l.allowed_cents, l.paid_cents), COUNT(*) FROM lines l JOIN claims c ON c.claim_key = l.claim_key
               WHERE l.claim_status_code IN ('1','19') AND COALESCE(l.paid_cents, 0) > 0 AND COALESCE(l.paid_units, 1) <= 1
                 AND l.service_date >= ? GROUP BY 1, 2, 3, 4""", (lo,)):
        if allowed and allowed > 0:
            counts[(_group_kind(name, cfi)[0], code)][int(allowed)] += n
    out = {}
    for k, cnt in counts.items():
        total = sum(cnt.values())
        if total < 3:
            continue
        half, run = (total + 1) // 2, 0
        for amount in sorted(cnt):
            run += cnt[amount]
            if run >= half:
                out[k] = amount
                break
    return out


# The denial reasons the denial rule leaves out (plan step 3c, hole 3): 246 (a code reported for information: no money) and
# 209 (by regulatory agreement the patient cannot be billed; the money may go to a next payer: the second-payer rule counts
# it). Capitation (24) and timely filing (29) are judged: 24 as a denial the owner's write-off policy can hold, 29 by proof
# of a timely send (_cov_timely).
EXCLUDED_DENIAL_CARCS = frozenset({"209", "246"})
_MOD = re.compile(r"[A-Za-z0-9]{2}")


def _first_mod(mods: Any) -> str:
    """A line's first modifier ('' for none), from the 835's JSON list or a comma list: the write-off policy's pattern
    names it (_pattern_key)."""
    got = _MOD.findall(str(mods or ""))
    return got[0].upper() if got else ""


def _charge_of(ln: dict) -> int | None:
    """A line's charge (or EMA's own amount), said beside its dollars; None when its rule has none."""
    v = ln.get("charge_cents")
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


# Two reads of the 835 tables whose first loop must be their own short list: the compact store keeps few indexes, and SQLite
# with no table statistics may otherwise start from the lines and look up every one of them (a pass over the biggest table
# in the serverless tidy run). CROSS JOIN keeps the order: the short list, then each table by an index (its key, the
# claim-id index, the claim index), as tests/test_audit_money_rules.py's plan test checks on every store kind.
# The money a payer put on CO/OA-209, per service: the lines sc_pr found with any (few), each looked up by its key.
COST_SHARE_209_SQL = f"""SELECT {_bill_sql('l.patient_control_number')}, l.service_date,
                                COALESCE(l.original_procedure_code, l.procedure_code), SUM(p.c209)
                         FROM temp.sc_pr p CROSS JOIN lines l JOIN transactions t ON t.transaction_key = l.transaction_key
                         WHERE l.line_key = p.line_key AND p.c209 <> 0 AND COALESCE(t.superseded, 0) = 0 AND l.service_date >= ?
                         GROUP BY 1, 2, 3"""
# The lines of the bills a check EMA posted may have left short (_partial_postings' candidates, temp.sc_pb): their claims by
# the claim-id index (every claim id of a bill starts with the bill), then those claims' lines.
PARTIAL_LINES_SQL = f"""SELECT p.bill, l.service_date, COALESCE(l.original_procedure_code, l.procedure_code), COALESCE(l.paid_cents, 0),
                               l.claim_status_code, t.transaction_key, t.payment_date, c.payer_name, c.claim_filing_indicator,
                               l.modifiers, c.patient_control_number
                        FROM temp.sc_pb p CROSS JOIN claims c CROSS JOIN lines l JOIN transactions t ON t.transaction_key = c.transaction_key
                        WHERE c.patient_control_number >= p.bill AND c.patient_control_number < p.bill || '~'
                          AND ({_bill_sql('c.patient_control_number')}) = p.bill AND l.claim_key = c.claim_key
                          AND COALESCE(t.superseded, 0) = 0 AND l.service_date >= ?
                          AND l.claim_status_code IN ('1','2','3','19','20','21','22')"""
# the money a claim was paid at its own level, above its service lines (CLP04 less its SVC03s: all of it when the payer
# answered the claim with no service line, else interest or a claim-level adjustment), dated by the claim's first date of
# service, with whether it has lines: for the bills _bill_postings reads (CLAIM_MONEY_SQL) and the payments _cov_unposted
# reads (CLAIM_MONEY_TK_SQL)
_CLAIM_ABOVE = ("COALESCE(c.paid_cents, 0) - COALESCE((SELECT SUM(COALESCE(l.paid_cents, 0)) FROM lines l WHERE l.claim_key = c.claim_key), 0)")
_CLAIM_DAY = ("COALESCE(c.statement_from, (SELECT MIN(l.service_date) FROM lines l WHERE l.claim_key = c.claim_key), t.payment_date)")
_CLAIM_HAS_LINES = "EXISTS (SELECT 1 FROM lines l WHERE l.claim_key = c.claim_key)"
CLAIM_MONEY_SQL = f"""SELECT p.bill, {_CLAIM_DAY}, {_CLAIM_ABOVE}, c.claim_status_code, t.transaction_key, t.payment_date,
                             c.payer_name, c.claim_filing_indicator, c.patient_control_number, {_CLAIM_HAS_LINES}
                      FROM temp.sc_pb p CROSS JOIN claims c JOIN transactions t ON t.transaction_key = c.transaction_key
                      WHERE c.patient_control_number >= p.bill AND c.patient_control_number < p.bill || '~'
                        AND ({_bill_sql('c.patient_control_number')}) = p.bill AND COALESCE(t.superseded, 0) = 0
                        AND c.claim_status_code IN ('1','2','3','19','20','21','22')"""
CLAIM_MONEY_TK_SQL = f"""SELECT c.transaction_key, k.np, c.patient_control_number, {_bill_sql('c.patient_control_number')},
                                {_CLAIM_DAY}, {_CLAIM_ABOVE}, c.claim_status_code, {_CLAIM_HAS_LINES}
                         FROM temp.sc_tk k JOIN claims c ON c.transaction_key = k.tk JOIN transactions t ON t.transaction_key = c.transaction_key
                         WHERE c.claim_status_code IN ('1','2','3','19','20','21','22')"""


class _Facts:
    """What the self-audit reads once, by service (bill, date of service, code), from the raw tables: EMA's lines (the
    store's lean summaries), the 835 answers of 2025+ service, each payer group's pay share and usual amount per code; and
    what its rules hand on: the lines past their window (counted, never dropped), the timely-filing lines waiting for their
    proof, what a rule counted apart from its lines (NOTE_FIGURES), and the account of the payments' own adjustments."""

    def __init__(self, conn: sqlite3.Connection, today: str):
        self.conn, self.today = conn, today
        self.ema: dict[tuple, dict] = {}
        self.past: list[tuple] = []          # (key, category, reason, payer group, month, cents, deadline, sized, charge)
        self.timely: list[dict] = []         # timely-filing lines inside their window, waiting for _cov_timely's proof
        self.counted: dict[str, Counter] = {}    # {category: NOTE_FIGURES}: counted apart, never a line
        self.part_paid: set[str] = set()     # the services counted apart as part paid (once each, whichever rule saw it)
        self.plb: dict | None = None         # the payments' own adjustments, every dollar in a named bucket (_cov_fees)
        self._claim_only: set[str] | None = None
        self.accepts = _policy_accepts(conn)  # the patterns the owner's write-off policy accepts
        # the owner's decisions on codes a payer almost never pays (rarely_paid.pattern_key: 'group|code|period|payer_policy',
        # kept in the same meta key as the write-off patterns), read with the reasons their evidence named (policy_holds)
        pol = meta_get(conn, "ema:writeoff_policy", {}) or {}
        self.payer_policy: dict = ({k: v for k, v in pol.items() if str(k).endswith("|payer_policy") and isinstance(v, dict)}
                                   if isinstance(pol, dict) else {})
        self._named: dict[str, set] | None = None
        self._group_of: dict[str, tuple] = {}       # an EMA payer name: (payer group, kind) (group_of)
        self._reason_cols: set[str] | None = None
        self._c209: dict[tuple, int] | None = None
        self._v25: set[tuple] | None = None
        self._billed: dict[str, dict] = {}          # bill: {(code, date): lines its claim file billed} (billed_lines)
        self._has_837: bool | None = None
        # an EMA claim number's bill: from the map (835 claims) and from the A/R's claim ids (claims no 835 answered)
        self.bill_of_link: dict[int, str] = _link_bills(conn)
        if _has_table(conn, "ema_lines"):
            # whether and when a payer answered each line, as the never-answered rule reads it (ema_checks: a bare $0 row
            # under a check, no reason, allowed amount or adjustment, answers nothing)
            from .ema_checks import first_answer_days, line_answered_sql
            fa = first_answer_days(conn, "sc_fa") if _has_table(conn, "ema_line_payments") and _has_table(conn, "ema_line_reasons") else None
            first_sql = f"(SELECT a.d FROM temp.{fa} a WHERE a.link = l.link AND a.svc = l.svc AND a.cpt = l.cpt)" if fa else "l.first_ins_posting"
            # what the patient paid on the line, and whether that payment is one of several lines' (a store from before
            # these columns has neither: no line is then read as paid in full by its patient)
            ecols = set(_cols(conn, "ema_lines"))
            pat_sql = "COALESCE(l.pat_paid_joined, 0)" if "pat_paid_joined" in ecols else "0"
            join_sql = "l.pat_join" if "pat_join" in ecols else "NULL"
            allowed_sql = "COALESCE(l.allowed, 0)" if "allowed" in ecols else "0"
            # every insurance adjustment on the line, contractual or not: what the charge leaves past them and the insurance
            # money is on the patient's side (paid, adjusted there or owed: the ledger's identity), _cov_auto_writeoffs
            for (bill, link, svc, cpt, grp, kind, second, charges, ins_charges, ins, bal, nonroutine, den_first, first_ans,
                 last_paid, status_class, fac, answers, first_charge, payer, plan, pat, pat_join, allowed,
                 adjusted) in conn.execute(
                    f"""SELECT l.bill, l.link, l.svc, l.cpt, l.payer_group, l.payer_kind, l.secondary_payer, COALESCE(l.charges, 0),
                              COALESCE(l.ins_charges, 0), COALESCE(l.ins_paid, 0), COALESCE(l.balance, 0), COALESCE(l.nonroutine, 0),
                              l.denial_first_posted, {first_sql}, l.last_ins_paid, l.status_class, COALESCE(l.facility, 0),
                              {line_answered_sql('l')}, l.first_charge_posted, l.primary_payer, l.plan, {pat_sql}, {join_sql},
                              {allowed_sql}, COALESCE(l.contractual, 0) + COALESCE(l.noncontractual, 0)
                       FROM ema_lines l WHERE l.svc >= ?""", (SERVICE_FROM,)):
                key = (bill or self.bill_of_link.get(int(link)) or f"link:{link}", str(svc)[:10], cpt or "")
                e = self.ema.get(key)
                if e is None:
                    e = self.ema[key] = {"links": [], "group": grp, "kind": kind, "second": second, "payer": payer,
                                         "plan": (plan or "").strip() or None, "charges": 0, "ins_charges": 0,
                                         "ins_paid": 0, "balance": 0, "nonroutine": 0, "den_first": None, "first_ans": None,
                                         "last_paid": None, "status": set(), "facility": False, "answers": 0, "first_charge": None,
                                         "pat_paid": 0, "several": False, "allowed": 0, "adjusted": 0}
                e["links"].append(link)
                for k, v in (("charges", charges), ("ins_charges", ins_charges), ("ins_paid", ins), ("balance", bal),
                             ("nonroutine", nonroutine), ("answers", answers), ("pat_paid", pat), ("adjusted", adjusted)):
                    e[k] += v or 0
                e["several"] = e["several"] or pat_join == "several"
                e["allowed"] = max(e["allowed"], int(allowed or 0))
                e["den_first"] = min(x for x in (e["den_first"], den_first) if x) if (e["den_first"] or den_first) else None
                e["first_ans"] = min(x for x in (e["first_ans"], first_ans) if x) if (e["first_ans"] or first_ans) else None
                e["last_paid"] = max(x for x in (e["last_paid"], last_paid) if x) if (e["last_paid"] or last_paid) else None
                e["first_charge"] = min(x for x in (e["first_charge"], first_charge) if x) if (e["first_charge"] or first_charge) else None
                e["status"].add(status_class)
                e["facility"] = e["facility"] or bool(fac)
            if fa:
                conn.execute(f"DROP TABLE IF EXISTS temp.{fa}")
        self.reasons: dict[tuple, set] = defaultdict(set)
        if _has_table(conn, "ema_line_reasons") and _has_table(conn, "ema_lines"):
            for bill, link, svc, cpt, code, cls in conn.execute(
                    """SELECT l.bill, r.link, r.svc, r.cpt, r.code, r.reason_class FROM ema_line_reasons r
                       JOIN ema_lines l ON l.link = r.link AND l.svc = r.svc AND l.cpt = r.cpt
                       WHERE r.svc >= ? AND r.reason_class NOT IN ('routine', 'patient', 'none')""", (SERVICE_FROM,)):
                self.reasons[(bill or self.bill_of_link.get(int(link)) or f"link:{link}", str(svc)[:10], cpt or "")].add((str(code), cls))
        self.has_835 = _has_table(conn, "lines") and _has_table(conn, "claims")
        bill = _bill_sql("l.patient_control_number")
        if self.has_835:
            conn.execute("DROP TABLE IF EXISTS temp.sc_svc")
            conn.execute(f"""CREATE TEMP TABLE sc_svc AS
                             SELECT {bill} AS bill, l.service_date AS svc, COALESCE(l.original_procedure_code, l.procedure_code) AS code,
                                    l.payment_date AS paid_on, COALESCE(l.paid_cents, 0) AS paid, l.claim_status_code AS st,
                                    c.payer_name AS payer, c.claim_filing_indicator AS cfi, l.line_key AS line_key,
                                    l.patient_control_number AS pcn, COALESCE(l.charge_cents, 0) AS charge,
                                    c.contract_class AS plan, c.payer_id AS payer_id, l.modifiers AS mods,
                                    l.transaction_key AS tk, l.claim_key AS ck
                             FROM lines l JOIN claims c ON c.claim_key = l.claim_key
                             JOIN transactions t ON t.transaction_key = l.transaction_key
                             WHERE COALESCE(t.superseded, 0) = 0 AND l.service_date >= ?""", (SERVICE_FROM,))
            conn.execute("CREATE INDEX temp.ix_sc_svc ON sc_svc(bill, svc, code)")
            conn.execute("DROP TABLE IF EXISTS temp.sc_pr")
            # the patient's share each line moved (PR 1-3), and in the same scan the money a payer put on CO/OA-209 (the
            # patient cannot be billed for it; it may go to a next payer: _cov_secondary) and everything it put on the
            # patient under any reason (pr_any: a line CO-42 or B6 alone refused has none, _cov_denials)
            conn.execute("""CREATE TEMP TABLE sc_pr AS SELECT a.line_key AS line_key,
                                   SUM(CASE WHEN a.group_code = 'PR' AND a.reason_code IN ('1','2','3') THEN a.amount_cents ELSE 0 END) AS pr,
                                   SUM(CASE WHEN a.reason_code = '209' THEN a.amount_cents ELSE 0 END) AS c209,
                                   SUM(CASE WHEN a.group_code = 'PR' THEN a.amount_cents ELSE 0 END) AS pr_any
                            FROM adjustments a WHERE a.line_key IS NOT NULL AND (a.group_code = 'PR' OR a.reason_code = '209')
                            GROUP BY a.line_key""")
            conn.execute("CREATE INDEX temp.ix_sc_pr ON sc_pr(line_key)")
        self.usual = _usual_rates(conn) if self.has_835 else {}
        # each payer group's pay share for a code over its answered 2025+ primary lines (the answer key's policy rule R9)
        self.share: dict[tuple, tuple] = {}
        if self.has_835:
            agg: dict[tuple, list] = defaultdict(lambda: [0, 0])
            for payer, cfi, code, n, paid_n in conn.execute(
                    """SELECT payer, cfi, code, COUNT(*), SUM(paid > 0) FROM temp.sc_svc WHERE st IN ('1','19')
                       GROUP BY payer, cfi, code"""):
                a = agg[(_group_kind(payer, cfi)[0], code)]
                a[0] += n
                a[1] += paid_n or 0
            self.share = {k: (v[0], v[1]) for k, v in agg.items()}

    def policy(self, group: str, code: str) -> bool:
        n, paid = self.share.get((group, code), (0, 0))
        return n >= 20 and paid <= 0.05 * n

    def accepted(self, group: str, code: str, mod: str, carc: Any) -> bool:
        """Whether the owner's write-off policy accepts this denial's pattern (payer group, code, first modifier, reason):
        a decision that holds the line (the Write-off policy page, meta ema:writeoff_policy)."""
        if not self.accepts or not carc:
            return False
        return any(k in self.accepts for k in _pattern_key({"payer_group": group, "procedure_code": code, "modifiers": mod,
                                                             "carc": str(carc)}))

    def first_mod(self, key: tuple) -> str:
        """The first modifier the 835 billed a service with ('' for none, or with no 835 line: EMA's lines carry none), read
        from the payer's newest first answer, a denial before a payment, as the denial rule reads it: the write-off
        policy's pattern names it (_pattern_key), as detection's item for the line does."""
        if not self.has_835:
            return ""
        row = self.conn.execute(f"""SELECT mods FROM temp.sc_svc WHERE bill = ? AND svc = ? AND code = ?
                                     AND st IN ({','.join("'" + x + "'" for x in FIRST_ANSWER)})
                                     ORDER BY paid = 0 DESC, paid_on DESC, line_key LIMIT 1""", key).fetchone()
        return _first_mod(row[0]) if row else ""

    def denier(self, key: tuple, day: Any) -> str | None:
        """The EMA payer name a line's first denial was posted under: of the payers' denial reasons on its EMA lines (group
        CO, OA, PI or CR, never a routine reason nor the money for a next payer) first posted on the day of the first
        denial, the payer whose reasons hold the most money. EMA's lines name the claim's primary payer, which need not be
        the payer that denied (Medicare's denial on a claim EMA names Blue Cross for). None when no such reason names a
        payer. Each line's reasons are read by its key (ema_line_reasons' own index), only for the lines a rule asks about."""
        e = self.ema.get(key)
        d = str(day or "")[:10]
        if not e or not d:
            return None
        if self._reason_cols is None:
            self._reason_cols = set(_cols(self.conn, "ema_line_reasons")) if _has_table(self.conn, "ema_line_reasons") else set()
        if not {"payer", "first_posted", "contractual", "noncontractual"} <= self._reason_cols:
            return None
        by: dict[str, int] = defaultdict(int)
        for link in e["links"]:
            for payer, first, cents, grp, code, cls in self.conn.execute(
                    """SELECT payer, first_posted, COALESCE(contractual, 0) + COALESCE(noncontractual, 0), grp, code, reason_class
                       FROM ema_line_reasons WHERE link = ? AND svc = ? AND cpt = ?""", (link, key[1], key[2])):
                if (payer and str(first or "")[:10] == d and grp in ("CO", "OA", "PI", "CR")
                        and cls not in ("routine", "patient", "none") and str(code) not in ROUTINE_CARCS
                        and str(code) not in EXCLUDED_DENIAL_CARCS):
                    by[str(payer)] += int(cents or 0)
        return max(by.items(), key=lambda kv: (kv[1], kv[0]))[0] if by else None

    def posted_835(self, keys: Iterable[tuple]) -> dict[tuple, list[tuple]]:
        """The 835 lines EMA posted on each of these EMA lines (the audit's service keys): of the payments EMA posted on a
        line, those whose check the ledger matched to an 835 payment exactly (ema_line_payments.trace_key), and on that
        payment the lines of the same date of service and code (the code billed), as {key: [(bill, the 835's payment
        date, the day EMA posted it, same, the payer EMA posted it under)]}. `same`: the 835's line is the service's own
        (its bill is the line's), or its claim names the same patient as EMA's line (its name or its corrected name,
        keyed as EMA keys a name): another patient's line on the same check never is. One join of these lines' postings
        (ema_line_payments' own key) and one pass over the 835 lines of their payments (temp.sc_svc); a claim's patient
        is read (its own key) only for a line under another bill."""
        conn, out = self.conn, {}
        if not self.has_835 or not _has_table(conn, "ema_line_payments"):
            return out
        if not {"trace_key", "posted", "name_key"} <= set(_cols(conn, "ema_line_payments")):
            return out
        want: dict[tuple, tuple] = {}
        for key in keys:
            for link in (self.ema.get(key) or {}).get("links") or ():
                want[(int(link), key[1], key[2])] = key
        if not want:
            return out
        posts: dict[tuple, set] = defaultdict(set)      # key: {(the 835 payment, the day EMA posted it, EMA's patient, payer)}
        conn.execute("DROP TABLE IF EXISTS temp.sc_wo_lines")
        conn.execute("CREATE TEMP TABLE sc_wo_lines (link INTEGER, svc TEXT, cpt TEXT, PRIMARY KEY (link, svc, cpt))")
        try:
            conn.executemany("INSERT OR IGNORE INTO temp.sc_wo_lines VALUES (?, ?, ?)", sorted(want))
            for link, svc, cpt, tk, day, nk, payer in conn.execute(
                    """SELECT x.link, x.svc, x.cpt, y.trace_key, y.posted, y.name_key, y.payer FROM temp.sc_wo_lines x
                       JOIN ema_line_payments y ON y.link = x.link AND y.svc = x.svc AND y.cpt = x.cpt
                       WHERE COALESCE(y.trace_key, '') <> ''"""):
                posts[want[(int(link), svc, cpt)]].add((str(tk), str(day or "")[:10], nk, str(payer or "")))
        finally:
            conn.execute("DROP TABLE IF EXISTS temp.sc_wo_lines")
        if not posts:
            return out
        found: dict[tuple, list] = defaultdict(list)    # (835 payment, date, code): [(bill, payment date, claim)]
        conn.execute("DROP TABLE IF EXISTS temp.sc_wo_traces")
        conn.execute("CREATE TEMP TABLE sc_wo_traces (tk TEXT, svc TEXT, code TEXT, PRIMARY KEY (tk, svc, code))")
        try:
            conn.executemany("INSERT OR IGNORE INTO temp.sc_wo_traces VALUES (?, ?, ?)",
                             sorted({(tk, k[1], k[2]) for k, ps in posts.items() for tk, _d, _n, _py in ps}))
            for tk, svc, code, b, paid_on, ck in conn.execute(
                    """SELECT tk, SUBSTR(svc, 1, 10), code, bill, paid_on, ck FROM temp.sc_svc
                       WHERE (tk, SUBSTR(svc, 1, 10), code) IN (SELECT tk, svc, code FROM temp.sc_wo_traces)"""):
                if b:
                    found[(str(tk), svc, code)].append((b, str(paid_on or "")[:10], ck))
        finally:
            conn.execute("DROP TABLE IF EXISTS temp.sc_wo_traces")
        salt, names = None, {}
        for key, ps in posts.items():
            got = set()
            for tk, day, nk, payer in ps:
                for b, paid_on, ck in found.get((tk, key[1], key[2]), ()):
                    if b != key[0] and nk is not None and ck not in names:
                        if salt is None:
                            from .ema_reports import stored_salt
                            salt = stored_salt(conn) or b""
                        names[ck] = self._patient_keys(ck, salt)
                    got.add((b, paid_on, day, b == key[0] or (nk is not None and nk in names.get(ck, ())), payer))
            if got:
                out[key] = sorted(got)
        return out

    def _patient_keys(self, ck: Any, salt: bytes) -> set:
        """The keys of the patient an 835 claim names (its name, and its corrected name), as EMA keys a name; none without
        the store's salt (the dashboard's copy holds none)."""
        if not salt:
            return set()
        from .ema_reports import name_key_parts
        r = self.conn.execute("""SELECT patient_last, patient_first, corrected_patient_last, corrected_patient_first FROM claims
                                 WHERE claim_key = ?""", (ck,)).fetchone()
        if not r:
            return set()
        got = {name_key_parts(salt, r[0], r[1])}
        if r[2] or r[3]:
            got.add(name_key_parts(salt, r[2] or r[0], r[3] or r[1]))
        return got - {None}

    def group_of(self, name: Any) -> tuple:
        """(payer group, kind) EMA's reports give a payer name (ema_reports.payer_group_of), read once per name; (None,
        None) for no name."""
        n = str(name or "").strip()
        if not n or n.lower() in ("none", "-"):
            return None, None
        if n not in self._group_of:
            from .ema_reports import payer_group_of
            self._group_of[n] = tuple(payer_group_of(self.conn, n))
        return self._group_of[n]

    def policy_holds(self, group: str, code: str, svc: str, carcs: Iterable[Any]) -> bool:
        """Whether the owner accepted the payer's policy for this code on this date of service (rarely_paid.pattern_key: the
        period of the payer's rule where the research names one, read with the decision for the pair at every date, the
        newer winning: rarely_paid.decision_for), for reasons that pattern's evidence named: detection deletes such an item
        (fold_payer_policy), so the owner's decision holds the line. The evidence is what the owner's policy page shows
        with the pattern (meta rarely_paid:why: the reasons on its unpaid lines, the 835s' and EMA's), and every reason of
        the line must be among them: those of the line's own pattern, and those of the pair at every date only when the
        decision that applies is that row's (the owner accepted it as its evidence showed it). A date outside the period,
        another payer group's code, a reason the evidence never named, or no evidence on file: not held (counted)."""
        rs = {str(c).strip().upper() for c in carcs or () if c}
        if not rs or not group or not code or not any(v.get("decision") == "accept" for v in self.payer_policy.values()):
            return False
        from . import rarely_paid as rp
        key = rp.pattern_key(group, code, svc)
        dec = rp.decision_for(self.payer_policy, key)
        if not dec or dec.get("decision") != "accept":
            return False
        named = self._named_reasons(key)
        if dec.get("from_key") and dec["from_key"] != key:
            named = named | self._named_reasons(dec["from_key"])
        return rs <= named

    def _named_reasons(self, key: str | None) -> set:
        """The reason codes (CO-96 is '96') a payer-policy pattern's evidence named on its unpaid lines, read once per audit."""
        if self._named is None:
            from .rarely_paid import WHY_META
            self._named = {}
            why = meta_get(self.conn, WHY_META, {}) or {}
            pairs = why.get("pairs") if isinstance(why, dict) else None
            for k, p in (pairs.items() if isinstance(pairs, dict) else ()):
                if not isinstance(p, dict):
                    continue
                got: set = set()
                for src in (p, p.get("ema")):
                    for r in (src.get("reasons") or ()) if isinstance(src, dict) else ():
                        if isinstance(r, (list, tuple)) and r and isinstance(r[0], str):
                            got.add(r[0].rpartition("-")[2].strip().upper())
                self._named[str(k)] = got
        return self._named.get(key or "", set())

    def answers(self, key: tuple) -> list[tuple]:
        if not self.has_835:
            return []
        return self.conn.execute("""SELECT s.paid_on, s.paid, s.st, s.payer, s.cfi, COALESCE(p.pr, 0), s.line_key FROM temp.sc_svc s
                                    LEFT JOIN temp.sc_pr p ON p.line_key = s.line_key
                                    WHERE s.bill = ? AND s.svc = ? AND s.code = ?""", key).fetchall()

    def patient_share(self, key: tuple, group: str) -> int:
        """What a payer group's answers to a service put on the patient's share (PR 1-3, a reversal's own taken back), as
        the run's 835 table keys it: the patient's to pay, never the payer's."""
        return max(0, sum(int(pr or 0) for _d, _p, st, py, cf, pr, _lk in self.answers(key)
                          if st not in LATER_ANSWER and _group_kind(py, cf)[0] == group))

    def share_posted(self, key: tuple, e: dict, group: Any) -> bool:
        """Whether EMA posted a patient's share on an EMA line (a reason of group PR: the deductible, coinsurance or copay)
        under a name of payer group `group`, the payer that denied it: that payer put money on the patient. A share another
        payer put on the patient (the first payer's, which a second payer was asked to pay) is not this payer's. Read only
        for a line whose charge EMA holds no row of (_allowed_to_patient), by its key (ema_line_reasons' own index)."""
        if not group or not e["links"] or not _has_table(self.conn, "ema_line_reasons"):
            return False
        if self._reason_cols is None:
            self._reason_cols = set(_cols(self.conn, "ema_line_reasons"))
        if "payer" not in self._reason_cols:
            return False                        # whose share it was cannot be read: nothing is read as the patient's
        from .ema_checks import _same_payer
        q = ",".join("?" * len(e["links"]))
        return any(_same_payer(self.group_of(payer)[0], group) for (payer,) in self.conn.execute(
            f"""SELECT DISTINCT payer FROM ema_line_reasons WHERE link IN ({q}) AND svc = ? AND cpt = ?
                AND reason_class = 'patient'""", (*e["links"], key[1], key[2])))

    def paid_net(self, key: tuple) -> int | None:
        """What a service's payers paid it, net, in every remittance not superseded (a reversal or a negative line takes
        its payment back), as the run's 835 table keys it (bill, date of service, code); None when that cannot be read
        (no 835 tables, or a line with no claim id or no code: its money is never capped by a figure that cannot be read)."""
        if not self.has_835 or not key or not key[0] or not key[2]:
            return None
        return sum(int(p or 0) for _d, p, _st, _py, _c, _pr, _lk in self.answers(key))

    def refused_whole(self, key: tuple, e: dict) -> bool:
        """Whether the payers of an EMA line written off under CO-42 or B6 alone refused its whole charge: no insurance money
        (EMA's, or the 835s' for the service), and nothing put on the patient or a next payer (the 835s' PR of any reason
        or CO-209 on the service, what EMA's allowed amount leaves on the patient's side: _allowed_to_patient, or a patient
        reason EMA posted on the line). Beside any of these CO-42 and B6 cut a price, routine as the denial rule reads them;
        without them they refused the line, as detection lists it (EMA_DENIED, DENIED_OTHER). Read only for such lines."""
        if int(e["ins_paid"]) > 0 or (self.paid_net(key) or 0) > 0 or _allowed_to_patient(e) > 0:
            return False
        if self.has_835 and key[0] and key[2]:
            row = self.conn.execute("""SELECT COALESCE(SUM(p.pr_any), 0) + COALESCE(SUM(p.c209), 0)
                                       FROM temp.sc_svc s JOIN temp.sc_pr p ON p.line_key = s.line_key
                                       WHERE s.bill = ? AND s.svc = ? AND s.code = ?""", key).fetchone()
            if int((row or [0])[0] or 0) > 0:
                return False
        if not _has_table(self.conn, "ema_line_reasons") or not e["links"]:
            return True
        q = ",".join("?" * len(e["links"]))
        return self.conn.execute(f"""SELECT 1 FROM ema_line_reasons WHERE link IN ({q}) AND svc = ? AND cpt = ?
                                       AND reason_class = 'patient' LIMIT 1""", (*e["links"], key[1], key[2])).fetchone() is None

    def claim_only_bills(self) -> set[str]:
        """The bills a payer answered at the claim's level only (a claim of a remittance not superseded with no service
        line): such an answer covers every service of the claim, as detection reads it, so none of them is unanswered."""
        if self._claim_only is None:
            self._claim_only = set()
            if self.has_835:
                for (b,) in self.conn.execute(f"""SELECT DISTINCT {_bill_sql('c.patient_control_number')} FROM claims c
                                                  JOIN transactions t ON t.transaction_key = c.transaction_key
                                                  WHERE COALESCE(t.superseded, 0) = 0 AND COALESCE(c.line_count, 0) = 0
                                                    AND NOT EXISTS (SELECT 1 FROM lines l WHERE l.claim_key = c.claim_key)"""):
                    if b:
                        self._claim_only.add(b)
        return self._claim_only

    def visits_25(self) -> set[tuple]:
        """The days a payer answered an office visit billed with modifier 25 (_visits_with_25), read once per audit."""
        if self._v25 is None:
            self._v25 = _visits_with_25(self.conn) if self.has_835 else set()
        return self._v25

    def billed_lines(self, key: tuple) -> int:
        """The lines of a service's code and date its bill's claim file (837) billed, in the send that billed the most (a
        second lesion is a line of its own; a resend repeats the visit, so sends are never added; a $0.00 line bills
        nothing): 0 with no claim file on file. Read once per bill, when first asked."""
        b = key[0]
        got = self._billed.get(b)
        if got is None:
            got = self._billed[b] = {}
            if self._has_837 is None:
                self._has_837 = _has_table(self.conn, "lines_837")
            if self._has_837 and b:
                per: Counter = Counter()
                for k837, pcn, cpt, day in self.conn.execute(
                        """SELECT claim_837_key, patient_control_number, procedure_code, service_date FROM lines_837
                           WHERE patient_control_number >= ? AND patient_control_number < ? AND COALESCE(charge_cents, 0) != 0""",
                        (b, b + "~")):
                    if cpt and day and bill_of(pcn) == b:
                        per[(k837, cpt, str(day)[:10])] += 1
                for (_k, cpt, day), n in per.items():
                    got[(cpt, day)] = max(got.get((cpt, day), 0), n)
        return got.get((key[2], key[1]), 0)

    def cost_share_209(self) -> dict[tuple, int]:
        """{service: the money its payers put on CO/OA-209} (2025+ service, remittances not superseded): the lines sc_pr
        found, looked up by their own key (a reversal's negative 209 nets it out; COST_SHARE_209_SQL)."""
        if self._c209 is None:
            self._c209 = {}
            if self.has_835:
                for b, svc, code, cents in self.conn.execute(COST_SHARE_209_SQL, (SERVICE_FROM,)):
                    if b and (cents or 0) > 0:
                        self._c209[(b, str(svc)[:10], code)] = int(cents)
        return self._c209

    def note(self, category: str, **figures: int) -> None:
        """Count something apart from the lines (NOTE_FIGURES), in the row of its category: never a line, never in the
        dollars on the table."""
        c = self.counted.setdefault(category, Counter())
        for k, v in figures.items():
            c[k] += int(v or 0)

    def dated(self, ln: dict) -> dict | None:
        """A line inside its window as it is. One whose window closed (by RemitWatch's own window rules, codes.py's) is
        counted past its window (self.past: never on the table, never dropped: hole 4). None for a line no window dates."""
        d = ln.get("deadline")
        if not d:
            return None
        if d >= self.today:
            return ln
        sized = ln.get("sized", True) is not False
        self.past.append((ln["key"], ln["category"], ln.get("reason"), ln.get("payer_group"), ln.get("month"),
                          int(ln.get("cents") or 0) if sized else 0, d, sized, _charge_of(ln)))
        return None

    def close(self) -> None:
        for tb in ("sc_svc", "sc_pr"):
            self.conn.execute(f"DROP TABLE IF EXISTS temp.{tb}")


# the rules, in the order they run (each a function of (facts, idx) returning its lines and its note rows); the timely
# proof runs after the two rules that hand it their lines; the unposted payments run last, as before
RULES = ("_cov_denials", "_cov_auto_writeoffs", "_cov_timely", "_cov_unanswered", "_cov_secondary", "_cov_short_pay",
         "_cov_takebacks", "_cov_credits", "_cov_fees", "_cov_unposted")


def _cov_all(conn: sqlite3.Connection, today: str, idx: dict) -> dict:
    """Gate-1 rule set over every 2025+ service (bill, date of service, code), one category per service (most actionable
    first, the answer key's R20): an 835 payment EMA never posted (whole checks, and the part of a check EMA did not post),
    a payment taken back and never paid again, an automatic write-off still appealable, a denial in window, a short
    payment, a second payer never billed, an unanswered claim; and beside the money to recover, a credit to refund or fix
    and a month's payment fees withheld. Returns {'lines', 'notes' (words: a rule that could not run), 'counted' (the rules'
    note rows: what they counted apart, never a line), 'past' (the lines past their window), 'plb' (the account of the
    payments' own adjustments)}."""
    facts = _Facts(conn, today)
    notes: list[str] = []
    found: list[dict] = []
    counted: list[dict] = []

    def take(rows: list[dict]) -> None:
        for x in rows:
            (found if "key" in x else counted).append(x)
    try:
        for name in RULES:
            fn = globals()[name]            # by name, so a rule a test replaces is the one that runs
            try:
                take(fn(facts, idx))
            except sqlite3.Error as exc:
                _caught(exc, name)
                notes.append(f"{name[5:]}: could not run ({type(exc).__name__})")
    finally:
        facts.close()
    if not facts.ema:
        notes.append("EMA's lines are not on file: automatic write-offs, unanswered claims, second payers and credits are not checked")
    counted += [dict(cnt, category=cat) for cat, cnt in facts.counted.items()]
    return {"lines": found, "notes": notes, "counted": counted, "past": facts.past, "plb": facts.plb}


def _held(idx: dict, key: tuple) -> str | None:
    """How a next payer's line (_cov_secondary: both its categories read alike) is held: by its service's items, as every
    reader reads them (_line_entries)."""
    return _covered(_line_entries(idx, {"key": "|".join(key), "category": "secondary_not_billed"}))


COPY_CARCS = frozenset({"18", "B13"})       # a denial of a copy (an exact duplicate, or paid before): archive_rules.COPY_CARCS
FIRST_ANSWER = ("1", "19", "4")             # the first payer's answers (paid, or the claim denied as a whole: status 4)
LATER_ANSWER = ("2", "20", "3", "21")       # a second or third payer's answers


def _cov_denials(facts: _Facts, idx: dict) -> list[dict]:
    """Denials (answer key R2, R3, R9, R10, R19, simplified): a 2025+ service whose primary payer's newest answer denies it
    (nothing paid, a denial reason other than the routine ones, the reporting code 246 and the money for a next payer,
    209; on the line, or written at the claim's level for a line with none of its own; the claim denied as a whole, status
    4, too; CO-42 and B6 cut a price beside what the payer allowed, and alone on a first payer's line that paid nothing
    and put nothing on the patient or a next payer they refused the whole line, as detection reads them), with no money
    for it since or before from any payer (835 or EMA) reaching half its usual amount, nor that money and what a later
    answer moved to the patient reaching 80% of it, not a code the payer never pays (5% of 20 answers), worth the usual
    amount less what came in and what moved to the patient. Each unit
    the answer denied counts (two lines of one code on one date, two lesions: twice the usual amount), and money the same
    answer paid on another line of the code pays that line, never the denied one (a copy of a paid line, CO-18 or B13, is
    no unit). A copy of a service an answer of the same payer still allows (paid, or put on the patient's share), on any
    claim of the bill, is no unit either, unless the claim file billed more lines of the code that day than those answers
    allow (a second lesion: _Facts.billed_lines). With no usual amount on file (hole 1) the line is never sized by a guess: it is counted with its charge (in
    the lines, not in the dollars), or, when some money came, counted apart as part paid with no usual payment to judge
    it. A timely-filing denial (CO-29) waits for its proof (_cov_timely); a capitation denial (CO-24) is a denial like any
    other, and a pattern the owner's write-off policy accepts is held by that decision, as is a code the owner accepted as
    the payer's policy for that date of service, for the reasons its evidence named (_Facts.policy_holds: detection
    deletes such an item). A post-op visit (99024) has no fee,
    and a G2211 is never paid beside a visit the payer answered billed with modifier 25 that day (MLN Matters MM13473):
    neither is money. A G2211 its payer denies under its G2211 policy is held by the owner's question for that payer and
    year (G2211_DENIED: _line_entries). Dated by the payer's window from that answer: a line past it is counted past its
    window (_Facts.dated). A second payer's denial of the share the first payer left it is a denial too (_second_denials)."""
    if not facts.has_835:
        return []
    conn = facts.conn
    excluded = ",".join(f"'{c}'" for c in sorted(ROUTINE_CARCS | EXCLUDED_DENIAL_CARCS))
    den = f"a.reason_code NOT IN ({excluded})"
    cut = "a.reason_code IN (" + ",".join(f"'{c}'" for c in sorted(PRICE_CUT_CARCS)) + ")"
    conn.execute("DROP TABLE IF EXISTS temp.sc_den")
    # each line's denial reasons and, in the same scan, its CO-42 and B6 (a cut beside what the payer allowed)
    conn.execute(f"""CREATE TEMP TABLE sc_den AS SELECT a.line_key AS line_key, MAX(CASE WHEN {den} THEN a.reason_code END) AS carc,
                            MAX(a.reason_code = '29') AS timely, GROUP_CONCAT(DISTINCT CASE WHEN {den} THEN a.reason_code END) AS carcs,
                            MAX(CASE WHEN {cut} THEN a.reason_code END) AS cut,
                            GROUP_CONCAT(DISTINCT CASE WHEN {cut} THEN a.reason_code END) AS cuts
                     FROM adjustments a WHERE a.line_key IS NOT NULL AND a.group_code IN ('CO','OA','PI') AND a.amount_cents > 0
                       AND ({den} OR {cut}) GROUP BY a.line_key""")
    conn.execute("CREATE INDEX temp.ix_sc_den ON sc_den(line_key)")
    # CO-42 or B6 with no denial reason beside them: a cut (routine), unless a first payer's answer paid the line nothing and
    # put nothing on the patient (PR, any reason) or a next payer (CO-209): then they refused the whole line, as detection
    # reads them (DENIED_OTHER: detect.IGNORE_CARCS has neither; the review's denials_writeoffs-2)
    first = ",".join(f"'{x}'" for x in FIRST_ANSWER)
    conn.execute(f"""DELETE FROM temp.sc_den WHERE carc IS NULL AND (
                         NOT EXISTS (SELECT 1 FROM lines l WHERE l.line_key = sc_den.line_key AND COALESCE(l.paid_cents, 0) = 0
                                     AND l.claim_status_code IN ({first}))
                         OR EXISTS (SELECT 1 FROM temp.sc_pr p WHERE p.line_key = sc_den.line_key
                                    AND (COALESCE(p.pr_any, 0) > 0 OR COALESCE(p.c209, 0) > 0)))""")
    conn.execute("UPDATE temp.sc_den SET carc = cut, carcs = cuts WHERE carc IS NULL")
    # the reasons a payer wrote at the claim's level only (no line named): a line it paid nothing with no reason of its own
    # takes them
    conn.execute("DROP TABLE IF EXISTS temp.sc_cden")
    conn.execute(f"""CREATE TEMP TABLE sc_cden AS SELECT a.claim_key AS claim_key, MAX(a.reason_code) AS carc,
                            MAX(a.reason_code = '29') AS timely, GROUP_CONCAT(DISTINCT a.reason_code) AS carcs
                     FROM adjustments a WHERE a.line_key IS NULL AND a.claim_key IS NOT NULL AND a.group_code IN ('CO','OA','PI')
                       AND a.amount_cents > 0 AND a.reason_code NOT IN ({excluded}) GROUP BY a.claim_key""")
    conn.execute("CREATE INDEX temp.ix_sc_cden ON sc_cden(claim_key)")
    latest: dict[tuple, tuple] = {}
    later: dict[tuple, tuple] = {}
    units: dict[tuple, list] = defaultdict(list)     # (service, answer day, claim): [(charge, reason)] of each line it denied
    # (service, answer day, claim): every reason of the lines that answer denied (the line's own, else its claim's), as the
    # owner's payer-policy decision reads a line: every one must be among those its evidence named (_Facts.policy_holds)
    said: dict[tuple, set] = defaultdict(set)
    try:
        for b, svc, code, paid_on, payer, cfi, carc, charge, pcn, plan, pid, timely, mods, st, ck, carcs in conn.execute(
                f"""SELECT s.bill, s.svc, s.code, s.paid_on, s.payer, s.cfi, COALESCE(d.carc, cd.carc), s.charge, s.pcn, s.plan,
                           s.payer_id, COALESCE(d.timely, cd.timely), s.mods, s.st, s.ck, COALESCE(d.carcs, cd.carcs)
                    FROM temp.sc_svc s LEFT JOIN temp.sc_den d ON d.line_key = s.line_key
                    LEFT JOIN temp.sc_cden cd ON cd.claim_key = s.ck AND d.line_key IS NULL
                    WHERE s.st IN ({','.join("'" + x + "'" for x in FIRST_ANSWER + LATER_ANSWER)}) AND s.paid = 0 AND s.charge > 0
                      AND (d.line_key IS NOT NULL OR cd.claim_key IS NOT NULL)"""):
            key = (b, str(svc)[:10], code)
            if not b or is_facility(pcn):
                continue
            said[(key, str(paid_on), ck)].update(x for x in str(carcs or carc or "").split(",") if x)
            row = (paid_on, payer, cfi, carc, charge, plan, pid, timely, mods, ck)
            if st in LATER_ANSWER:
                if key not in later or str(paid_on) > str(later[key][0]):
                    later[key] = row
                continue
            units[(key, str(paid_on), ck)].append((int(charge), str(carc or "")))
            if key not in latest or str(paid_on) > str(latest[key][0]):
                latest[key] = row
    finally:
        conn.execute("DROP TABLE IF EXISTS temp.sc_den")
        conn.execute("DROP TABLE IF EXISTS temp.sc_cden")
    out = []
    visit_25 = facts.visits_25() if any(k[2] == "G2211" for k in latest) else set()
    for key, (paid_on, payer, cfi, carc, charge, plan, pid, timely, mods, ck) in latest.items():
        grp, kind = _group_kind(payer, cfi)
        if facts.policy(grp, key[2]) or key[2] == "99024":
            continue                            # a code the payer never pays; a post-op visit (no fee: nothing to pursue)
        if key[2] == "G2211" and (key[0], key[1], grp) in visit_25:
            continue                            # never paid beside a visit billed with modifier 25 (MLN Matters MM13473)
        e = facts.ema.get(key) or {}
        if "paid" in (e.get("status") or set()):
            continue                            # EMA shows it paid: settled
        ans = facts.answers(key)
        r835 = sum(p for _d, p, st, _py, _c, _pr, _lk in ans if st in ("1", "2", "3", "19", "20", "21", "22"))
        moved = sum(pr for d2, _p, _st, _py, _c, pr, _lk in ans if str(d2) > str(paid_on))
        # the lines of the code the newest answer paid: their money is theirs, never the denied units'; a copy of a paid
        # line (CO-18, B13) beside them is no unit of its own
        same = 0
        if r835 > 0:
            same = int(conn.execute("""SELECT COALESCE(SUM(paid), 0) FROM temp.sc_svc WHERE bill = ? AND svc = ? AND code = ?
                                       AND ck IS ? AND paid > 0""", (key[0], key[1], key[2], ck)).fetchone()[0] or 0)
        denied = [(c, r) for c, r in units[(key, str(paid_on), ck)] if not (same > 0 and r in COPY_CARCS)]
        copies = [x for x in denied if x[1] in COPY_CARCS]
        if copies:
            # a copy of a service an answer of the same payer still allows (paid, or put on the patient's share), on any
            # claim of the bill: that answer stands, and the copy is no unit of its own, unless the claim file billed more
            # lines of the code that day than those answers allow (a second lesion denied as the first's duplicate)
            allows = sum(1 if p + pr > 0 else -1 if p + pr < 0 else 0
                         for _d, p, _st, py, cf, pr, _lk in ans if _group_kind(py, cf)[0] == grp)
            if allows > 0:
                keep = min(len(copies), max(0, facts.billed_lines(key) - allows))
                denied = [x for x in denied if x[1] not in COPY_CARCS] + copies[:keep]
        if not denied:
            continue                            # only copies of a service the payer's answers allow
        n_units, charge = len(denied), sum(c for c, _r in denied)
        got = max(0, max(r835, int(e.get("ins_paid") or 0)) - same)
        usual = facts.usual.get((grp, key[2]))
        exp = usual * n_units if usual else None
        # what came back and what a later answer moved to the patient settle it together at 80% of the usual amount (a
        # claim sent again, allowed: part paid, the rest on the deductible); half paid settles it alone
        shared = max(0, moved)
        if exp and (got >= SETTLED_SHARE * exp or got + shared >= 0.8 * exp):
            continue
        # the plan facts the product passes for the item (codes.rule_facts: the plan, the payer's name and id, the filing
        # indicator, the reason, unpaid), so one plan of a group is dated by its own window
        deadline = _appeal_end(grp, kind, paid_on, key[1], **_rule_facts(plan=plan, payer_name=payer, payer_id=pid, cfi=cfi,
                                                                          carc=carc, paid=False))
        if not deadline:
            continue
        if not exp and (got > 0 or moved > 0):
            # some money came and no usual payment says what is left of it: never judged, counted apart (inside its window),
            # once per service
            k = "|".join(key)
            if deadline >= facts.today and k not in facts.part_paid:
                facts.part_paid.add(k)
                facts.note("denial_in_window", part_paid_n=1, part_paid_charge_cents=int(charge))
            continue
        # worth what the payment and the patient's share leave of the usual amount: the patient's share is never the payer's
        cents = max(0, min(int(charge), int(exp) - max(0, got) - shared)) if exp else 0
        if exp and cents <= 0:
            continue
        # denied_on: the newest denial's day, which a person's decision on an item no longer raised must reach (_live)
        ln = {"key": "|".join(key), "category": "denial_in_window", "reason": str(carc), "payer_group": grp,
              "month": key[1][:7], "cents": cents, "deadline": deadline, "sized": bool(exp), "charge_cents": int(charge),
              "denied_on": str(paid_on or "")[:10]}
        if key[2] == "G2211":
            from .stakes import g2211_who
            ln["g2211"] = g2211_who({"payer_group": grp, "payer_name": payer, "payer_id": pid})
        ln = _line_held(idx, ln)
        if ln["held"] is None and (facts.accepted(grp, key[2], _first_mod(mods), carc)
                                   or facts.policy_holds(grp, key[2], key[1], said.get((key, str(paid_on), ck)) or (carc,))):
            ln["held"] = "reason"               # a pattern the owner's write-off or payer policy accepts: the owner decided
        if timely and deadline >= facts.today:
            facts.timely.append({"line": ln, "bill": key[0], "group": grp, "kind": kind, "svc": key[1],
                                 "facts": _rule_facts(plan=plan, payer_name=payer, payer_id=pid, cfi=cfi)})
            continue
        ln = facts.dated(ln)
        if ln:
            out.append(ln)
    return out + _second_denials(facts, idx, later, set(latest), said)


def _visits_with_25(conn: sqlite3.Connection) -> set[tuple]:
    """{(bill, date of service, payer group)}: the days a payer answered an office visit billed with modifier 25 (any
    answer of a remittance not superseded), when G2211 is not paid beside it (Medicare's rule, MLN Matters MM13473, which
    plans that follow Medicare apply too: detect._g2211_correctable's g2211_visit_25)."""
    from .codes import EM_CODES
    out: set[tuple] = set()
    ems = ",".join(f"'{c}'" for c in sorted(EM_CODES))
    for b, svc, payer, cfi, mods in conn.execute(f"SELECT bill, svc, payer, cfi, mods FROM temp.sc_svc WHERE code IN ({ems}) AND mods IS NOT NULL"):
        if b and "25" in (m.upper() for m in _MOD.findall(str(mods or ""))):
            out.add((b, str(svc)[:10], _group_kind(payer, cfi)[0]))
    return out


def _second_denials(facts: _Facts, idx: dict, later: dict, first_denied: set, said: dict | None = None) -> list[dict]:
    """A second payer's denial of the share the first payer left it (its newest answer pays nothing with a denial reason:
    CO-16, information missing, for one): money to collect from that payer, worth the patient's share the first payer's
    newest answer moved (PR 1-3) less what any later payer paid (in an 835, or EMA's insurance money beyond the first
    payer's), dated by the second payer's window from its answer. Nothing when the first payer denied the service itself
    (that denial is the line), when the share was paid in half or more, or when EMA shows it paid. The owner's acceptance
    of the second payer's policy for the code holds it when its evidence named every reason of the lines that answer
    denied (`said`: {(service, answer day, claim): reasons}; _Facts.policy_holds)."""
    out = []
    for key, (paid_on, payer, cfi, carc, charge, plan, pid, timely, mods, ck) in later.items():
        if key in first_denied:
            continue
        e = facts.ema.get(key) or {}
        if "paid" in (e.get("status") or set()):
            continue
        ans = facts.answers(key)
        firsts = [(str(d), p, pr) for d, p, st, _py, _c, pr, _lk in ans if st in ("1", "19") and p > 0 and str(d) <= str(paid_on)]
        if not firsts:
            continue
        day = max(d for d, _p, _pr in firsts)
        share = sum(int(pr or 0) for d, _p, pr in firsts if d == day)
        first_paid = sum(int(p or 0) for _d, p, st, _py, _c, _pr, _lk in ans if st in ("1", "19", "22"))
        paid_later = sum(int(p or 0) for _d, p, st, _py, _c, _pr, _lk in ans if st in LATER_ANSWER)
        got = max(paid_later, int(e.get("ins_paid") or 0) - first_paid)
        if share <= 0 or got >= SETTLED_SHARE * share:
            continue
        grp, kind = _group_kind(payer, cfi)
        deadline = _appeal_end(grp, kind, paid_on, key[1], **_rule_facts(plan=plan, payer_name=payer, payer_id=pid, cfi=cfi,
                                                                          carc=carc, paid=False))
        if not deadline:
            continue
        cents = max(0, min(int(charge), share - max(0, got)))
        if cents <= 0:
            continue
        ln = _line_held(idx, {"key": "|".join(key), "category": "denial_in_window", "reason": str(carc), "payer_group": grp,
                              "month": key[1][:7], "cents": cents, "deadline": deadline,
                              "denied_on": str(paid_on or "")[:10]})
        if ln["held"] is None and facts.policy_holds(grp, key[2], key[1], (said or {}).get((key, str(paid_on), ck)) or (carc,)):
            ln["held"] = "reason"               # the owner accepted the second payer's policy for the code: the owner decided
        ln = facts.dated(ln)
        if ln:
            out.append(ln)
    return out


def _allowed_to_patient(e: dict, share_posted: bool = False) -> int:
    """What EMA's allowed amount for a line (_Facts.ema) leaves beyond the insurance money on the patient's side: only as far
    as EMA left it there, what the charge leaves past the insurance money and every adjustment (paid by the patient,
    adjusted there or owed: the ledger's identity). A denial the payer priced (its allowed amount reported, nothing put on
    the patient) that EMA wrote off left nothing there, and its allowed amount is the very money denied (the review's
    denials_writeoffs-1). A line whose charge EMA holds no row of (charged before Production's span begins) leaves no
    identity to read: there the allowed amount beyond the insurance money is the patient's only where EMA posted the
    patient's share under the payer that denied the line (`share_posted`: _Facts.share_posted), and nothing is otherwise
    (the review's second round: a deductible beside a cut EMA wrote off was a gap the payer owed nothing of)."""
    want = max(0, int(e["allowed"]) - int(e["ins_paid"]))
    if int(e["charges"]) == 0 and not e["first_charge"]:
        return want if share_posted else 0
    return min(want, max(0, int(e["charges"]) - int(e["ins_paid"]) - int(e["adjusted"])))


def _cov_auto_writeoffs(facts: _Facts, idx: dict) -> list[dict]:
    """EMA's automatic write-offs (answer key R4, R9, simplified): a 2025+ EMA line whose denial EMA wrote off on the day
    the payer's first answer posted (its posting rule, not a person), with no insurance money reaching half its usual
    amount, the reasons not only the reporting code or the money for a next payer, not a code the payer never pays, worth
    the usual payment less the insurance money in, up to EMA's amount (said beside it: the owner's choice 2); with no
    usual payment on file it is counted with EMA's amount as its charge (in the lines, not in the dollars). The insurance
    money in is what EMA holds, or what the 835s show the payers paid the service when that is more (a payment EMA never
    posted, or one too recent to check: EMA's write-off reads it as unpaid; the payment is the money to post, never also
    money to collect, inside the window or past it). With no usual payment on file, such money is counted apart as part
    paid with no usual payment to judge what is left, once per service (the denial rule may have counted it). One whose
    only reason is timely filing waits for its proof (_cov_timely); a pattern the owner's write-off policy accepts is held
    by that decision (the pattern names the first modifier the 835 billed the line with, none with no 835 line:
    _Facts.first_mod), as is a code the owner accepted as the payer's policy for that date of service when the pattern's
    evidence named every one of the payer's denial reasons on the line, read as the denial rule reads a remittance's: the
    money for a next payer (209), the reporting code (246) and an adjustment of EMA's own are none (_Facts.policy_holds).
    G2211 and the post-op visit are read as the denial rule reads them (no money beside a visit with modifier 25, or for
    99024; the owner's G2211 question holds its payer's G2211: in a group of many payers, the payer the service's newest
    835 answer of that group names, under the line's bill or the bill of the 835 EMA posted on it, EMA's name only with
    none on file). Dated by the payer's window from its remittance, as detection dates the 835's item: the 835's payment
    date when the check EMA posted on that day under the payer that denied is matched exactly to an 835 that answered the
    service (the line's own, or the same patient's under another bill: _Facts.posted_835; the newest of two), else that
    day; a line past it is counted past its window. The payer is the one that denied, whose name EMA posted the first
    denial's reasons under (_Facts.denier), never EMA's primary payer when that is another payer group: its window, its
    usual payment and its rules size and date the line. When that payer is Medicaid as the second payer on file, it owes
    nothing beyond its own rate (the answer key's R3): the line counts, at Medicaid's usual payment less what came in,
    only where that usual payment is above what came in, whatever share of it that was (the money in is the first
    payer's, never Medicaid's own payment, so no half-paid test settles it), and the share the first payer left is never
    read as the patient's there (a Medicaid member is never billed for it); with no Medicaid rate on file for the code what it owes
    is not known, so the line is counted apart with its charge (medicaid_second: inside its window, when no item holds
    it), never sized by a guess and never dropped. Detection's C5 leaves out every such denial, whatever Medicaid's rate
    (second_payer_medicaid), so a line counted at Medicaid's rate is a gap with no item unless an 835's item holds it:
    C5's miss, or the owner's question on R3. Its reasons are read as the denial rule reads them (a line with only
    routine reasons is no denial; CO-42 and B6 among them cut a price beside what the payer allowed, and alone on a line
    its payers paid nothing and put nothing on the patient or a next payer they refused the whole charge, as detection
    lists it: _Facts.refused_whole); what the payer allowed onto the patient's share (the 835's
    PR 1-3 of its answers, or what EMA's allowed amount leaves beyond the insurance money as far as EMA left it on the
    patient's side: what the charge leaves past the insurance money and every adjustment, so a denial the payer priced and
    EMA wrote off leaves the patient nothing; with no charge row of the line in Production's span, only where EMA posted
    the patient's share under the payer that denied it) is the patient's, never the payer's: with what came in it
    settles the line at 80% of the usual amount, and an open line is worth what both leave; and a line whose charge EMA
    reversed (a claim voided: net charges at or below zero after a charge posting) is no money. When EMA's A/R names
    another claim id than the 835 whose check EMA posted on the line (_Facts.posted_835: the same date, code and
    patient), that bill's items of the service hold the line when nothing holds its own key, as they hold the 835's own
    line, and that 835's own line under its bill is the same money, counted once with it (_one_service). A line whose
    claim EMA shows voided (its newest status) while its charge stays, with no item that holds it, is counted apart
    (voided: its count, its usual payment and the charge of one no usual payment sizes), never a gap with no item and
    never dropped."""
    from .ema_checks import _same_payer

    def reached(e: dict) -> bool:
        return not (e["facility"] or e["nonroutine"] <= 0 or not e["den_first"] or e["den_first"] != e["first_ans"])
    # the 835 lines EMA posted on each line the rule reaches, read in one pass
    posted = facts.posted_835([k for k, e in facts.ema.items() if reached(e)])
    out = []
    for key, e in facts.ema.items():
        if not reached(e):
            continue
        if e["charges"] < 0 or (e["charges"] == 0 and e["first_charge"]):
            continue                            # EMA reversed the charge (a claim voided): nothing is billed, nothing owed
        rs = facts.reasons.get(key, set())
        codes = {c for c, _cls in rs if c not in ROUTINE_CARCS}
        cuts = {c for c, _cls in rs if c in PRICE_CUT_CARCS}
        if rs and not codes and cuts and facts.refused_whole(key, e):
            # CO-42 or B6 alone, on a line its payers paid nothing and put nothing on the patient or a next payer: they
            # refused the whole charge, as detection lists it (EMA_DENIED, DENIED_OTHER); beside any of that they cut a price
            codes = cuts
        if rs and (not codes or codes <= EXCLUDED_DENIAL_CARCS):
            continue                            # only routine reasons, the reporting code or the money for a next payer
        only_timely = any(cls == "timely" for _c, cls in rs) and len(codes) <= 1
        grp, kind, payer, plan = e["group"], e["kind"], e.get("payer"), e.get("plan")
        # the payer that denied gives the window, the usual payment and its own rules: EMA's lines name the claim's primary
        # payer, which need not be the payer whose denial EMA posted (a Medicare denial is dated by Medicare's window)
        by = facts.denier(key, e["den_first"])
        dgrp, dkind = facts.group_of(by)
        second_medicaid = False
        if dgrp and not _same_payer(dgrp, grp):
            sgrp, skind = facts.group_of(e.get("second"))
            # Medicaid, the second payer on file, denied the share the first payer left: it owes nothing beyond its own
            # rate (the answer key's R3). Detection's C5 leaves out every such line whatever that rate (second_payer_medicaid)
            second_medicaid = bool(sgrp) and _same_payer(dgrp, sgrp) and "medicaid" in (skind, dkind)
            grp, kind, payer, plan = dgrp, dkind or "other", by, None
        if facts.policy(grp, key[2]) or key[2] == "99024":
            continue                            # a code the payer never pays; a post-op visit (no fee: nothing to pursue)
        if key[2] == "G2211" and (key[0], key[1], grp) in facts.visits_25():
            continue                            # never paid beside a visit billed with modifier 25 (MLN Matters MM13473)
        usual = facts.usual.get((grp, key[2]))
        amount = min(int(e["nonroutine"]), int(e["charges"])) if e["charges"] > 0 else int(e["nonroutine"])
        exp = usual or amount
        # the money in: EMA's, or the 835s' when they show more (a payment EMA never posted, or one too recent to check)
        r835 = facts.paid_net(key) or 0
        got = max(int(e["ins_paid"]), r835)
        if second_medicaid and usual and usual <= got:
            continue                            # nothing beyond Medicaid's rate: the first payer paid it
        # what the payer allowed onto the patient's share: the patient's to pay, never the payer's. EMA's allowed amount
        # beyond the insurance money is the patient's only as far as EMA left it on the patient's side (_allowed_to_patient):
        # a denial the payer priced that EMA wrote off left nothing there, and detection lists it (EMA_DENIED, or the 835's
        # own item; the review's denials_writeoffs-1); with no charge row of the line in the span, only where EMA posted the
        # patient's share under the payer that denied it (read for such a line alone). The share the first payer left (EMA's
        # allowed amount beyond the insurance money) is what Medicaid as the second payer covers up to its rate, never the
        # member's to pay (the answer key's R3): only Medicaid's own patient share counts there
        no_charge_row = int(e["charges"]) == 0 and not e["first_charge"]
        moved = max(facts.patient_share(key, grp), 0 if second_medicaid else _allowed_to_patient(
            e, share_posted=no_charge_row and facts.share_posted(key, e, grp)))
        # what came in on a Medicaid second payer's line is the first payer's money, never a payment of Medicaid's: the
        # half-paid test of the denying payer's own payment never settles it (the release review's audit-1: a first payer
        # paying $30 of Medicaid's $50 dropped the $20 Medicaid owes). It owes its rate less what came in (sized below),
        # settled only by the first payer's paying all of it (above); with no Medicaid rate on file it is counted apart
        settled = not second_medicaid and (got >= SETTLED_SHARE * exp or got + moved >= 0.8 * exp)
        if settled or (e["last_paid"] and e["last_paid"] > e["den_first"]):
            continue
        top = sorted(codes)
        # the payer's window runs from its remittance, as detection dates the 835's item, never from the day EMA posted it:
        # the 835's payment date when the check EMA posted on the day of the first denial, under the payer that denied (any
        # payer's when no reason names one), is matched exactly to an 835 that answered the service (its own line, or the
        # same patient's under another bill), the newest of two such answers as the denial rule dates a service; another
        # payer's 835 posted that day (a supplement's crossover) never dates it; EMA's posting otherwise
        answered = max((p for _b, p, d, same, py in posted.get(key, ())
                        if same and p and d == e["den_first"] and (not by or py.strip().upper() == str(by).strip().upper())),
                       default=None) or e["den_first"]
        deadline = _appeal_end(grp, kind, answered, key[1], **_rule_facts(
            plan=plan, payer_name=payer, carc=top[0] if len(top) == 1 else None, paid=e["ins_paid"] > 0))
        if not deadline or amount <= 0:
            continue
        if not usual and r835 > int(e["ins_paid"]):
            # money EMA does not show came, and no usual payment says what is left of it: never judged, counted apart
            # (inside its window), once per service
            k = "|".join(key)
            if deadline >= facts.today and k not in facts.part_paid:
                facts.part_paid.add(k)
                facts.note("auto_written_off_appealable", part_paid_n=1, part_paid_charge_cents=amount)
            continue
        cents = max(0, min(amount, int(usual) - max(0, got) - moved)) if usual else 0
        if usual and cents <= 0:
            continue
        # the same service under the bill of the 835 EMA posted on the line (its A/R names another claim id): never another
        # patient's line on the same check
        alt_bills = sorted({b for b, _p, _d, same, _py in posted.get(key, ()) if same and b != key[0]})
        alt = [f"{b}|{key[1]}|{key[2]}" for b in alt_bills]
        # held as every reader of the audit reads the line (_line_entries): a whole claim's denial item holds it too, and
        # the owner's G2211 question its payer's G2211
        who = None
        if key[2] == "G2211":
            from .detect import MANY_PAYER_GROUPS
            from .stakes import g2211_who
            named = payer
            if grp in MANY_PAYER_GROUPS:
                # in a group of many payers the question is the payer's own, named as its 835s name it (detection counts a
                # G2211 under its 835's name): the newest answer of the line's group to the service, under its own bill or
                # the bill of the 835 EMA posted on it, when one is on file. EMA's payer list can spell an administrator
                # another way (the review's denials_writeoffs-3); with no such answer on file EMA's name is all there is
                newest = max(((str(d or ""), str(py)) for b in (key[0], *alt_bills)
                              for d, _p, _st, py, cf, _pr, _lk in facts.answers((b, key[1], key[2]))
                              if py and _group_kind(py, cf)[0] == grp), default=None)
                named = newest[1] if newest else payer
            who = g2211_who({"payer_group": grp, "payer_name": named})
        # the denial's day, which a person's decision on an item no longer raised must reach (_live): the newest 835 answer
        # on or before EMA's posting of it (EMA posts after the payer's check), the line's own or the one of the same
        # patient under the bill of another claim id that EMA posted on the line (alt: the same denial), else that
        # posting's day
        posted_on = str(e["den_first"])[:10]
        denied_on = max([str(d)[:10] for d, *_r in facts.answers(key) if d and str(d)[:10] <= posted_on]
                        + [p for b, p, _d, same, _py in posted.get(key, ()) if same and b != key[0] and p and p <= posted_on],
                        default=posted_on)
        hold = {"key": "|".join(key), "category": "auto_written_off_appealable", "g2211": who, "denied_on": denied_on}
        if alt:
            hold["alt"] = alt
        held = _covered(_line_entries(idx, hold))
        # the write-off pattern names the line's first modifier, as detection's item for it does: a pattern for '59' holds a
        # line billed with 59, and the pattern with none never holds it (read only when the owner accepted any pattern)
        mod = facts.first_mod(key) if held is None and facts.accepts else ""
        # the payer-policy hold reads the payer's denial reasons only (those read as the denial above: CO-42 or B6 only
        # where they refused the whole line), as the denial rule reads a remittance's: the money for a next payer (209), the
        # reporting code (246) and EMA's own adjustment kinds are no denial, and no evidence names an EMA kind (detection
        # takes the line off the lists whatever they are)
        denied_for = [c for c, cls in sorted(rs) if c in codes and c not in EXCLUDED_DENIAL_CARCS and cls != "ema_kind"]
        if held is None and (any(facts.accepted(grp, key[2], mod, c) for c in top)
                             or facts.policy_holds(grp, key[2], key[1], denied_for)):
            held = "reason"                     # a pattern the owner's write-off or payer policy accepts: the owner decided
        if held is None and e["status"] == {"void"} and deadline >= facts.today:
            # EMA's newest status says the claim was voided while its charge stays on the line (EMA contradicting itself: a
            # claim voided by mistake and never sent again is money, a void whose charge was never reversed is none), and no
            # item lists it (detection's C5 leaves voided lines out): counted apart in its row, never a gap with no item and
            # never dropped; past its window it is counted past its window, as any line is
            facts.note("auto_written_off_appealable", voided_n=1, voided_cents=cents, voided_charge_cents=0 if usual else amount)
            continue
        if held is None and second_medicaid and not usual and deadline >= facts.today:
            # Medicaid as the second payer pays the share the first payer left only up to its own rate, and no Medicaid rate
            # for the code is on file to say what is left: never sized by a guess and never dropped (hole 1), counted apart
            # in its row with its charge (C5 lists none of these); a line an item holds keeps that holding, and one past its
            # window is counted past its window, as any line is
            facts.note("auto_written_off_appealable", medicaid_second_n=1, medicaid_second_charge_cents=amount)
            continue
        # basis 'ema': what is owed read from EMA's own postings (a next payer's line sized from EMA's balance keeps only
        # what is left beyond it: _one_per_kind)
        ln = {"key": "|".join(key), "category": "auto_written_off_appealable", "reason": ",".join(top) or "posting_rule",
              "payer_group": grp, "month": key[1][:7], "cents": cents, "deadline": deadline, "held": held,
              "sized": bool(usual), "charge_cents": amount, "basis": "ema", "g2211": who, "denied_on": denied_on}
        if alt:
            ln["alt"] = alt                     # every reader of the line finds the same items (_line_entries)
        if only_timely and deadline >= facts.today:
            facts.timely.append({"line": ln, "bill": key[0], "group": grp, "kind": kind, "svc": key[1],
                                 "facts": _rule_facts(plan=plan, payer_name=payer)})
            continue
        ln = facts.dated(ln)
        if ln:
            out.append(ln)
    return out


def _cov_timely(facts: _Facts, idx: dict) -> list[dict]:
    """Timely-filing denials (CO-29) and EMA's automatic write-offs whose only reason is timely filing, inside their
    window, judged by proof (plan step 3c, hole 3; the owner's choice 5): the bill's first 837 to the same payer group (a
    void left out) sent on or before the payer's first-filing limit from the service (codes.window_end of
    codes.filing_rule), in a store whose 837s reach back to the service (its earliest 837 on or before it, else nothing is
    proven), is a timely send on file: the line stands, its reason naming the send's day. Otherwise it is counted apart as
    filed late with no proof on file of a timely send: lost, never on the table and never a gap, with its count and its
    usual dollars (its charge when no usual payment sizes it). One scan of the 837s, limited to these bills by a temp
    table."""
    pend, facts.timely = facts.timely, []
    if not pend:
        return []
    conn = facts.conn
    first: dict[tuple, str] = {}
    earliest = None
    if _has_table(conn, "claims_837"):
        fi = "c.filing_indicator" if "filing_indicator" in set(_cols(conn, "claims_837")) else "NULL"
        conn.execute("DROP TABLE IF EXISTS temp.sc_tf")
        conn.execute("CREATE TEMP TABLE sc_tf (bill TEXT PRIMARY KEY)")
        conn.executemany("INSERT OR IGNORE INTO temp.sc_tf VALUES (?)", [(p["bill"],) for p in pend])
        # one scan: these bills' sends by payer (a void left out) and, over every send, the store's earliest
        for b, payer, cfi, day, any_day in conn.execute(
                f"""SELECT t.bill, CASE WHEN t.bill IS NULL THEN NULL ELSE c.payer_name END,
                           CASE WHEN t.bill IS NULL THEN NULL ELSE {fi} END,
                           MIN(CASE WHEN TRIM(COALESCE(c.frequency_code, '')) <> '8' THEN SUBSTR(c.bht_created, 1, 10) END),
                           MIN(SUBSTR(c.bht_created, 1, 10))
                    FROM claims_837 c LEFT JOIN temp.sc_tf t ON t.bill = ({_bill_sql('c.patient_control_number')})
                    WHERE c.bht_created IS NOT NULL GROUP BY 1, 2, 3"""):
            if any_day and (earliest is None or any_day < earliest):
                earliest = any_day
            if b and day:
                k = (b, _group_kind(payer, cfi)[0])
                if k not in first or day < first[k]:
                    first[k] = day
        conn.execute("DROP TABLE IF EXISTS temp.sc_tf")
    from . import codes
    out: list[dict] = []
    late: set[str] = set()
    for p in sorted(pend, key=lambda x: CATEGORY_ORDER.index(x["line"]["category"])):
        ln = p["line"]
        try:
            limit = codes.window_end(p["svc"], codes.filing_rule(p["group"], p["kind"], **p["facts"]))
        except Exception as exc:          # noqa: BLE001  (a rule that cannot date the limit proves nothing)
            _caught(exc, "selfcheck.timely_limit")
            limit = None
        sent = first.get((p["bill"], p["group"]))
        if limit and sent and sent <= limit and earliest and earliest <= p["svc"]:
            ln["reason"] = f"{ln['reason']}: sent {sent}"        # the proof's day, kept with the line
            out.append(ln)
        elif ln["key"] not in late:            # a service both rules found is counted once
            late.add(ln["key"])
            sized = ln.get("sized", True) is not False
            facts.note(ln["category"], filed_late_n=1, filed_late_cents=ln["cents"] if sized else 0,
                       filed_late_charge_cents=0 if sized else int(ln.get("charge_cents") or 0))
    return out


def _cov_unanswered(facts: _Facts, idx: dict) -> list[dict]:
    """Unanswered claims (answer key R7, R11, simplified): a 2025+ EMA line billed to insurance with no answer in EMA or in
    the 835 archive, older than the payer's answer time (at least 30 days), inside the first-filing limit plus the payer's
    window for a claim sent in time (a line past it is counted past its window). Worth the payer's usual payment, up to
    EMA's amount (said beside it: the owner's choice 2); with no usual payment on file it is counted with EMA's amount as
    its charge (in the lines, not in the dollars)."""
    turn = meta_get(facts.conn, "ema:turnaround", {}) or {}
    groups = (turn.get("groups") or {}) if isinstance(turn, dict) else {}
    out = []
    for key, e in facts.ema.items():
        if e["facility"] or e["answers"] > 0 or e["ins_charges"] <= 0 or e["balance"] <= 0 or not e["first_charge"]:
            continue
        if e["status"] & {"paid", "settled", "void", "gave_up"}:
            continue
        if facts.answers(key) or key[0] in facts.claim_only_bills():
            continue                    # the payer answered it in an 835 (on its line, or the whole claim): not unanswered
        g = groups.get(e["group"]) or {}
        wait = max(30, int(g.get("svc_p95") or g.get("p95") or 45)) if isinstance(g, dict) else 45
        if (_days(e["first_charge"], facts.today) or 0) < wait:
            continue
        appeal_days, filing_days = _windows(e["group"], e["kind"], **_rule_facts(plan=e.get("plan"), payer_name=e.get("payer")))
        deadline = _add(key[1], filing_days + appeal_days)
        usual = facts.usual.get((e["group"], key[2]))
        amount = min(int(e["balance"]), int(e["charges"])) if e["charges"] > 0 else int(e["balance"])
        cents = max(0, min(amount, int(usual) - max(0, int(e["ins_paid"])))) if usual else 0
        if usual and cents <= 0:
            continue
        # its service's items, else its bill's claim items, as every reader reads them
        held = _covered(_line_entries(idx, {"key": "|".join(key), "category": "unanswered_in_filing_limit"}))
        ln = facts.dated({"key": "|".join(key), "category": "unanswered_in_filing_limit",
                          "reason": ",".join(sorted(x for x in e["status"] if x)), "payer_group": e["group"],
                          "month": key[1][:7], "cents": cents, "deadline": deadline, "held": held, "sized": bool(usual),
                          "charge_cents": amount, "basis": "ema"})
        if ln:
            out.append(ln)
    return out


def _cov_unposted(facts: _Facts, idx: dict) -> list[dict]:
    """835 money never posted (answer key R12): a 2025+ remittance that moved money (funded: not $0, not informational; or
    one a recoupment of its own netted to $0 or less, whose claims were paid all the same) at least three weeks older than
    the newest EMA posting, inside the span EMA's Production covers, that no EMA check was matched to (ema_checks.trace_key:
    a check EMA never posted), and the part of a check EMA did post that its bills' EMA lines do not hold (hole 2). A check
    EMA posted is checked whatever day the payer paid it (EMA posted it inside the span: Production's first posting is the
    earliest any matched check has). Both are judged bill by bill, once (_bill_postings): what the payers paid a bill against
    what EMA holds on it, so a dollar EMA holds is credited once, whatever check it came on. The money a claim was paid at its
    own level (all of it when the payer answered the claim with no service line; the part above its lines on a check EMA
    never posted) is a service of the bill with no code. A line no bill names cannot be compared with EMA's: what a check
    EMA never posted paid it is to post as it is. A payment outside that span (too recent to say EMA never posted it, or
    before the first posting Production holds and matched to none, or every one when no Production is on file) cannot be
    checked: counted in one note row {category, unchecked_n, unchecked_cents} after the lines, never dropped and never a
    line."""
    conn = facts.conn
    if not _has_table(conn, "transactions"):
        return []
    lo = hi = None
    matched: set = set()
    if _has_table(conn, "ema_checks"):
        lo, hi = conn.execute("SELECT MIN(first_posted), MAX(last_posted) FROM ema_checks").fetchone()
        matched = {tk for (tk,) in conn.execute("SELECT DISTINCT trace_key FROM ema_checks WHERE trace_key IS NOT NULL")}
    cut = _add(min(facts.today, hi), -21) if lo and hi else None
    # the remittances a recoupment of their own took money from: one that moved no money still paid its claims
    netted = ({tk for (tk,) in conn.execute("SELECT DISTINCT transaction_key FROM plb WHERE COALESCE(amount_cents, 0) > 0")}
              if _has_table(conn, "plb") else set())
    unposted: dict[str, Any] = {}   # inside the span, matched to no EMA check: {transaction: its payer}
    checked: set = set()            # matched to an EMA check, paid up to the cut: its bills are checked line by line
    early: set = set()              # of those, paid before Production's first posting (EMA posted it on or after it)
    recent: set = set()             # matched to an EMA check, paid after the cut: EMA's postings of it are known
    n_out, cents_out = 0, 0
    # one scan: the payments inside the span Production checks and those outside it, told apart by a CASE
    for tk, paid_on, cents, payer, inside, claims_paid, method in conn.execute(
            """SELECT transaction_key, payment_date, COALESCE(payment_amount_cents, 0), payer_name,
                      CASE WHEN ? IS NOT NULL AND payment_date <= ? AND payment_date >= ? THEN 1 ELSE 0 END,
                      COALESCE(claim_paid_total_cents, 0), COALESCE(payment_method, '')
               FROM transactions
               WHERE COALESCE(superseded, 0) = 0 AND payment_date >= ?
                 AND ((COALESCE(payment_amount_cents, 0) > 0 AND COALESCE(payment_method, '') <> 'NON')
                      OR COALESCE(claim_paid_total_cents, 0) > 0)""", (cut, cut, lo, SERVICE_FROM)):
        if int(cents or 0) <= 0 or method == "NON":
            if tk not in netted:
                continue                # informational: no money moved and nothing took it
            cents = int(claims_paid or 0)   # its claims' money, which a recoupment took: never "$0" unchecked
        if tk in matched:
            if cut and str(paid_on) > cut:
                recent.add(tk)
            elif cut:
                checked.add(tk)
                if lo and str(paid_on) < str(lo):
                    early.add(tk)
            continue
        if inside:
            unposted[tk] = payer
        else:
            n_out += 1
            cents_out += int(cents or 0)
    del matched
    note = [{"category": "era_payment_not_posted", "unchecked_n": n_out, "unchecked_cents": cents_out}] if n_out else []
    lines: list[dict] = []
    np_bills: set = set()
    recent_by_bill: dict[str, int] = defaultdict(int)
    if unposted or (recent and checked):
        conn.execute("DROP TABLE IF EXISTS temp.sc_tk")
        conn.execute("CREATE TEMP TABLE sc_tk (tk TEXT PRIMARY KEY, np INTEGER)")
        conn.executemany("INSERT OR IGNORE INTO temp.sc_tk VALUES (?, ?)",
                         [(tk, 1) for tk in unposted] + [(tk, 0) for tk in recent])
        # the bills the checks EMA never posted paid (each judged whole below), and what the checks paid after the cut that
        # EMA posted paid each bill (EMA's lines hold it: the comparison counts it too)
        odd: dict[tuple, list] = {}
        from .ema_checks import bonus_claim_sql
        try:
            # a payer's bonus paid as a claim of its own (ema_checks.bonus_claim_sql: every line procedure code BONUS, paid as
            # charged) is money outside any claim, which EMA does not post to one: never a line to post, as detection's C4
            # never lists it. A check EMA never posted counts its bonus apart, on the payments row
            rows = conn.execute(
                f"""SELECT c.transaction_key, k.np, c.patient_control_number, {_bill_sql('l.patient_control_number')},
                           l.service_date, COALESCE(l.original_procedure_code, l.procedure_code), COALESCE(l.paid_cents, 0),
                           l.claim_status_code
                    FROM temp.sc_tk k JOIN claims c ON c.transaction_key = k.tk JOIN lines l ON l.claim_key = c.claim_key
                    WHERE COALESCE(l.paid_cents, 0) <> 0 AND l.service_date >= ? AND NOT {bonus_claim_sql('c')}""",
                (SERVICE_FROM,)).fetchall()
            for _tk, cents in conn.execute(f"""SELECT c.transaction_key, SUM(COALESCE(c.paid_cents, 0)) FROM temp.sc_tk k
                                               JOIN claims c ON c.transaction_key = k.tk WHERE k.np = 1 AND {bonus_claim_sql('c')}
                                               GROUP BY c.transaction_key"""):
                if int(cents or 0) > 0:
                    facts.note("era_payment_not_posted", bonus_n=1, bonus_cents=int(cents))
            # and the money its claims were paid at their own level, under no code (CLAIM_MONEY_SQL's rule)
            for tk, is_np, pcn, b, svc, above, st, has_lines in conn.execute(CLAIM_MONEY_TK_SQL):
                if above and str(svc or "") >= SERVICE_FROM and (is_np or not has_lines):
                    rows.append((tk, is_np, pcn, b, svc, "", above, st))
            for tk, is_np, pcn, b, svc, code, paid, st in rows:
                paid = int(paid or 0)
                if not is_np:
                    if b and paid > 0 and st in PAID_STATUSES:
                        recent_by_bill[b] += paid
                elif b and code is not None:
                    np_bills.add(b)
                else:
                    # a line no bill names: never compared with EMA's lines, its money is to post as it is
                    key = (bill_of(pcn) or "", str(svc)[:10], code or "")
                    w = odd.setdefault(key, [0, Counter(), set(), Counter()])
                    w[0] += paid
                    w[2].add(tk)
                    if paid > 0:
                        w[1][_group_kind(unposted.get(tk))[0]] += paid
                        w[3][tk] += paid
        finally:
            conn.execute("DROP TABLE IF EXISTS temp.sc_tk")
        for key, (cents, groups, tks, by_tk) in sorted(odd.items()):
            if cents > 0:
                lines.append(_line_held(idx, {"key": "|".join(key), "category": "era_payment_not_posted", "reason": "check_not_posted",
                                              "payer_group": groups.most_common(1)[0][0] if groups else None, "month": key[1][:7],
                                              "cents": int(cents), "deadline": None, "tks": sorted(tks),
                                              "pay_by": dict(by_tk)}))
    if np_bills or checked:
        lines += _bill_postings(facts, idx, np_bills, set(unposted), checked, recent, recent_by_bill, lo, cut, early)
    return _by_whole_check(facts, lines) + note


PAID_STATUSES = frozenset({"1", "2", "3", "19", "20", "21", "22"})     # the claim statuses whose lines carry a payer's money


def _claim_named(ref: Any) -> str | None:
    """What a payment's adjustment (an 835 PLB segment) names in its reference: its whole text a claim id, or exactly one
    claim id inside it (detect.CLAIM_ID_IN_TEXT, as detection's ledger reads one): that claim id; several claim ids of one
    bill: that bill; None otherwise."""
    s = str(ref or "").strip().upper()
    if not s:
        return None
    if _BILL.match(s):
        return s
    from .detect import CLAIM_ID_IN_TEXT
    ids = set(CLAIM_ID_IN_TEXT.findall(s))
    if len(ids) == 1:
        return ids.pop()
    bills = {bill_of(m) for m in ids}
    return bills.pop() if len(bills) == 1 else None


def _bill_named(ref: Any) -> str | None:
    """The bill a payment's adjustment (an 835 PLB segment) names in its reference (_claim_named's bill); None otherwise."""
    named = _claim_named(ref)
    return bill_of(named) if named else None


def _plb_by_bill(conn: sqlite3.Connection, lo: str, cut: str) -> dict[str, dict[str, int]]:
    """What the payers took back from whole payments per bill and per claim id their references name ({bill: {claim id
    (or the bill, when the reference names several claims of it): cents}}), from Production's first posting on, netted as
    detection's ledger nets a claim's entries (LEDGER_NET_PLB: WO, FB and J1 that are not fees, and the claim adjustments CS
    and 72 naming the same claim, any sign): a net is a takeback only with a WO, FB or J1 among it (a recoupment its own
    adjustment cancels took nothing; a CS alone never starts one), money paid back (below zero) counted as it is, up to the
    cut (money paid back after it is not checked yet). A takeback counts whatever its day, as a negative line does: EMA
    applies it to the claim's own line, so the bill's 835 money is compared with EMA's less it, beyond what that claim's own
    reversals took back (_plb_beyond: a payer that reversed a claim and carried the balance forward recovers it later under
    the claim's id). One scan of the PLB table."""
    out: dict[str, dict[str, int]] = defaultdict(dict)
    if not lo or not (_has_table(conn, "plb") and _has_table(conn, "transactions")):
        return out
    if not {"reference", "amount_cents", "reason_code"} <= set(_cols(conn, "plb")):
        return out
    nets: dict[str, list] = {}
    for ref, code, day, amt in conn.execute(
            f"""SELECT p.reference, UPPER(TRIM(COALESCE(p.reason_code, ''))), COALESCE(p.payment_date, t.payment_date),
                      COALESCE(p.amount_cents, 0)
               FROM plb p JOIN transactions t ON t.transaction_key = p.transaction_key
               WHERE COALESCE(t.superseded, 0) = 0 AND COALESCE(p.payment_date, t.payment_date) >= ?
                 AND UPPER(TRIM(COALESCE(p.reason_code, ''))) IN ({','.join("'" + c + "'" for c in LEDGER_NET_PLB)})""", (lo,)):
        amt = int(amt or 0)
        if "FEE" in str(ref or "").upper() or (code == "J1" and amt < 0):
            continue                    # a payment vendor's fee (the fees' bucket), or not a takeback
        if amt < 0 and cut and str(day or "") > cut:
            continue                    # paid back after the cut: like a payment, not checked yet
        named = _claim_named(ref)
        if named:
            n = nets.setdefault(named, [0, False])
            n[0] += amt
            n[1] = n[1] or code in LEDGER_TAKEBACK_PLB
    for named, (net, starts) in nets.items():
        if starts and net:
            out[bill_of(named) or named][named] = net
    return out


def _plb_beyond(plb_b: int, reversed_b: int) -> int:
    """A claim's PLB takeback (_plb_by_bill) that its own lines do not already take back. A takeback is counted only beyond
    the claim's reversals (its lines paid below zero, which its 835 money already holds): a payer that reverses a claim and
    carries the balance forward recovers it later under the claim's id (as detection's ledger reads it), the same money
    once. A takeback naming a corrected claim the reversal never touched takes from it whole. Money paid back (below zero)
    is counted as it is."""
    return max(0, plb_b - max(0, reversed_b)) if plb_b > 0 else plb_b


def _ema_other_payers(facts: _Facts, keys_of: dict[str, list]) -> dict[tuple, list]:
    """EMA's postings on these EMA lines by a payer other than the line's primary (ema_line_payments' role): {EMA key:
    [(payer group, payer name, cents)]}, read only for the bills _bill_postings compares, by the payments' own key. A store
    whose payments carry no role names none (every posting then counts as the 835s')."""
    conn = facts.conn
    out: dict[tuple, list] = defaultdict(list)
    if not keys_of or not _has_table(conn, "ema_line_payments"):
        return out
    cols = set(_cols(conn, "ema_line_payments"))
    if not {"payer", "role", "ins_paid"} <= cols:
        return out
    grp = "y.payer_group" if "payer_group" in cols else "NULL"
    where: dict[tuple, tuple] = {}
    for ks in keys_of.values():
        for k in ks:
            for link in facts.ema[k]["links"]:
                where[(int(link), k[1], k[2])] = k
    conn.execute("DROP TABLE IF EXISTS temp.sc_pl")
    conn.execute("CREATE TEMP TABLE sc_pl (link INTEGER PRIMARY KEY)")
    conn.executemany("INSERT OR IGNORE INTO temp.sc_pl VALUES (?)", sorted({(w[0],) for w in where}))
    try:
        for link, svc, cpt, name, pgroup, cents in conn.execute(
                f"""SELECT y.link, y.svc, y.cpt, y.payer, {grp}, SUM(COALESCE(y.ins_paid, 0))
                    FROM temp.sc_pl k JOIN ema_line_payments y ON y.link = k.link
                    WHERE COALESCE(y.role, 'primary') <> 'primary' GROUP BY 1, 2, 3, 4, 5"""):
            k = where.get((int(link), str(svc)[:10], cpt or ""))
            if k is not None and cents:
                out[k].append((pgroup or _group_kind(name)[0], name, int(cents)))
    finally:
        conn.execute("DROP TABLE IF EXISTS temp.sc_pl")
    return out


def _paid_twice(pays: dict, held: int) -> int:
    """What one payer group (with one first modifier) paid a service more than once, the same amount within $1 each time,
    while EMA holds at least one such payment: every copy but one (a possible refund). A payment of another amount (a
    supplemental payment) is never a copy: it is money to post when EMA does not hold it."""
    extra = 0
    for amounts in pays.values():
        run: list[int] = []
        for a in sorted(amounts) + [None]:
            if a is not None and run and a - run[0] <= 100:
                run.append(a)
                continue
            if len(run) >= 2 and held >= max(run) - 100:
                extra += sum(run) - max(run)
            run = [a] if a is not None else []
    return extra


def _bill_postings(facts: _Facts, idx: dict, np_bills: set, unposted: set, checked: set, recent: set,
                   recent_by_bill: dict, lo: str, cut: str, early: set | None = None) -> list[dict]:
    """Money to post, bill by bill (plan step 3c, hole 2): every bill a check EMA never posted paid, and every bill a check
    EMA posted (matched, paid up to the cut) paid whose 835 money is more than EMA holds on it by over $1. A bill's 835
    money is every remittance not superseded (claim statuses 1, 2, 3 and 19 to 22, from Production's first posting on, or
    on a check EMA posted whatever day it was paid (`early`: its posting is inside the span): a payment after the cut 21
    days before EMA's newest posting counted when it takes money back, or when it is on a check EMA posted, whose postings
    EMA's lines hold), with the money its claims were paid at their own level (CLAIM_MONEY_SQL), less what the payers took
    back from whole payments naming the bill's claims (PLB: EMA applies that to the claim's line); EMA's is its insurance
    money on the bill's lines, less what a payer that sent no 835 for the bill posted (a second payer that paid on paper).
    What is missing, up to what the checks EMA never posted and the checks it posted paid the bill, is placed once
    (_place_bill). A bill EMA has no lines for: what a check EMA never posted paid it is to post, and what a check EMA
    posted paid it is counted apart (nolines: not checked line by line). The candidates are found in one pass over the
    run's own 835 table; only their bills are read again (through the claim index the compact store keeps)."""
    conn = facts.conn
    if not facts.has_835 or not lo or not cut:
        return []
    early = early or set()
    ema_by_bill: dict[str, int] = defaultdict(int)
    for (b, _s, _c), e in facts.ema.items():
        ema_by_bill[b] += int(e["ins_paid"] or 0)
    plb = _plb_by_bill(conn, lo, cut)
    bills = set(np_bills)
    if checked:
        # what EMA holds from payers other than a line's primary (a second payer on paper is no 835's money): the candidates
        # are compared without it (a superset: _place_bill keeps only the payers that sent no 835 for the bill)
        others_by_bill = _ema_others_by_bill(facts)
        extra = ""
        if early:
            conn.execute("DROP TABLE IF EXISTS temp.sc_early")
            conn.execute("CREATE TEMP TABLE sc_early (tk TEXT PRIMARY KEY)")
            conn.executemany("INSERT OR IGNORE INTO temp.sc_early VALUES (?)", [(tk,) for tk in sorted(early)])
            extra = " OR tk IN (SELECT tk FROM temp.sc_early)"
        try:
            for b, net, rev in conn.execute(
                    f"""SELECT bill, SUM(paid), SUM(CASE WHEN paid < 0 THEN -paid ELSE 0 END) FROM temp.sc_svc
                       WHERE st IN ('1','2','3','19','20','21','22') AND ((paid_on >= ? AND (paid_on <= ? OR paid < 0)){extra})
                       GROUP BY bill HAVING SUM(paid) > 100""", (lo, cut)):
                if b and (int(net or 0) + recent_by_bill.get(b, 0) - _plb_beyond(sum((plb.get(b) or {}).values()), int(rev or 0))
                          - (ema_by_bill.get(b, 0) - others_by_bill.get(b, 0))) > 100:
                    bills.add(b)
        finally:
            conn.execute("DROP TABLE IF EXISTS temp.sc_early")
    if not bills:
        return []
    keys_of: dict[str, list] = defaultdict(list)
    for k in facts.ema:
        if k[0] in bills:
            keys_of[k[0]].append(k)
    others = _ema_other_payers(facts, keys_of)
    conn.execute("DROP TABLE IF EXISTS temp.sc_pb")
    conn.execute("CREATE TEMP TABLE sc_pb (bill TEXT PRIMARY KEY)")
    conn.executemany("INSERT OR IGNORE INTO temp.sc_pb VALUES (?)", [(b,) for b in sorted(bills)])
    del bills
    per: dict[str, dict] = {}
    try:
        rows = conn.execute(PARTIAL_LINES_SQL, (SERVICE_FROM,)).fetchall()
        # the money each claim was paid at its own level, under no code: all of it for a claim with no service line, the
        # part above its lines only on a check EMA never posted (EMA may post a posted check's interest anywhere)
        for b, svc, above, st, tk, paid_on, payer, cfi, pcn, has_lines in conn.execute(CLAIM_MONEY_SQL):
            if above and str(svc or "") >= SERVICE_FROM and (not has_lines or tk in unposted):
                rows.append((b, svc, "", above, st, tk, paid_on, payer, cfi, None, pcn))
        for b, svc, code, paid, st, tk, paid_on, payer, cfi, mods, pcn in rows:
            d = per.setdefault(b, {"net": 0, "rev": 0, "rev_by": defaultdict(int), "groups": set(), "svc": {}})
            s = d["svc"].setdefault((str(svc)[:10], code or ""), {"net": 0, "all": 0, "np": 0, "ck": 0, "by": Counter(),
                                                                    "pays": defaultdict(list), "tks": set(),
                                                                    "np_by": Counter(), "ck_by": Counter()})
            paid = int(paid or 0)
            grp = _group_kind(payer, cfi)[0]
            s["all"] += paid
            day = str(paid_on or "")
            if (day >= lo or tk in early) and (day <= cut or paid < 0 or tk in recent):
                d["net"] += paid
                s["net"] += paid
                if paid < 0:
                    d["rev"] -= paid            # what the bill's own reversals took back (_plb_beyond), and each claim's
                    d["rev_by"][str(pcn or "").strip().upper()] -= paid
            if paid > 0:
                d["groups"].add(grp)            # the payer groups whose 835s pay the bill
            if tk in unposted:
                s["np"] += paid
                if paid > 0:
                    s["by"][grp] += paid
                    s["tks"].add(tk)
                    s["np_by"][tk] += paid
            elif tk in checked and paid > 0:
                s["ck"] += paid
                s["by"][grp] += paid
                s["tks"].add(tk)
                s["ck_by"][tk] += paid
            if paid > 0 and st != "22":
                s["pays"][(grp, _first_mod(mods))].append(paid)
    finally:
        conn.execute("DROP TABLE IF EXISTS temp.sc_pb")
    out: list[dict] = []
    for b, d in sorted(per.items()):
        # a takeback naming a claim counts beyond that claim's own reversals; one naming the bill (several of its claims)
        # beyond the bill's
        taken = sum(_plb_beyond(cents, d["rev"] if named == b else d["rev_by"].get(named, 0))
                    for named, cents in (plb.get(b) or {}).items())
        out += _place_bill(facts, idx, b, d, ema_by_bill, taken, others, keys_of.get(b) or [])
    return out


def _ema_others_by_bill(facts: _Facts) -> dict[str, int]:
    """What EMA's postings by a payer other than a line's primary (ema_line_payments' role) on a check no 835 carries
    (in_835: paper, or a check RemitWatch could not match) hold, per bill (the bills of EMA's lines the audit reads): one
    grouped scan."""
    conn = facts.conn
    out: dict[str, int] = defaultdict(int)
    cols = set(_cols(conn, "ema_line_payments")) if _has_table(conn, "ema_line_payments") else set()
    if not {"role", "ins_paid", "link"} <= cols:
        return out
    bill_of_link: dict[int, str] = {}
    for (b, _s, _c), e in facts.ema.items():
        for link in e["links"]:
            bill_of_link[int(link)] = b
    paper = " AND COALESCE(in_835, 0) = 0" if "in_835" in cols else ""
    for link, cents in conn.execute(f"""SELECT link, SUM(COALESCE(ins_paid, 0)) FROM ema_line_payments
                                        WHERE COALESCE(role, 'primary') <> 'primary'{paper} GROUP BY link"""):
        b = bill_of_link.get(int(link)) if link is not None else None
        if b and cents:
            out[b] += int(cents)
    return out


def _keyed_twice(svcs: dict, held: dict) -> dict:
    """What EMA holds on a service beyond what the 835s paid it that is one of the service's own payments over again (EMA
    keyed it twice: a posting to correct, never a payment of another service's), when no payment of another service of the
    bill has that amount (else it may be that check, posted on the wrong line: bill 768's case, credited as it is). Within
    $1. {service: cents}."""
    amounts = {sc: [a for v in s["pays"].values() for a in v] for sc, s in svcs.items()}
    out = {}
    for sc, s in svcs.items():
        over = held[sc] - max(0, s["net"])
        if over <= 100:
            continue
        own = any(abs(over - a) <= 100 for a in amounts[sc])
        other = any(abs(over - a) <= 100 for o, v in amounts.items() if o != sc for a in v)
        if own and not other:
            out[sc] = over
    return out


def _place_bill(facts: _Facts, idx: dict, b: str, d: dict, ema_by_bill: dict, plb_b: int, others: dict,
                keys: list) -> list[dict]:
    """One bill's money to post (_bill_postings), placed once, every cent on a service: missing = min(what the checks EMA
    never posted and the checks it posted paid the bill, the bill's 835 money less EMA's). Each service's own shortfall is
    the 835's money on it less what EMA holds on it; what EMA holds on a service as one of its own payments keyed twice
    (_keyed_twice) is no payment of the bill's other services. First a service one payer group paid the same amount twice
    while EMA holds one of those payments is counted apart (paid twice: a possible refund, never a gap); then what the
    checks EMA never posted paid each service, up to its own shortfall (check_not_posted); then what the checks EMA posted
    left short, up to each service's own shortfall (posted_short: the line is on the service EMA left short and is held by
    its items); then a remainder no service's shortfall explains (a takeback EMA posted on a code no remittance names, for
    one) is spread over the services the checks paid, largest first, never more than they paid a service beyond what is
    counted on it. One line per service, both reasons kept ('check_not_posted+posted_short'). Under $1 beside a check EMA
    never posted, or under $1 in all, the posted-short part is rounding, not money."""
    from .ema_checks import _same_payer_named
    svcs = d["svc"]
    np_total = sum(max(0, s["np"]) for s in svcs.values())
    ck_total = sum(s["ck"] for s in svcs.values())
    out: list[dict] = []
    if np_total <= 0 and ck_total <= 0:
        return out
    if b not in ema_by_bill:
        if ck_total > 0:
            facts.note("era_payment_not_posted", nolines_n=1, nolines_cents=ck_total)
        for sc, s in sorted(svcs.items()):
            cents = min(max(0, s["np"]), max(0, s["all"]))       # never more than its payers paid it, net
            if cents > 0:
                out.append(_post_line(idx, b, sc, s, cents, 0))
        return out
    # what a payer that sent no 835 for this bill posted in EMA (a second payer that paid on paper) is not the 835s' money
    paper: dict[tuple, int] = defaultdict(int)
    for k in keys:
        for grp, name, cents in others.get(k, ()):
            if name and not any(_same_payer_named(grp, name, g) for g in d["groups"]):
                paper[(k[1], k[2])] += cents
    held = {sc: int((facts.ema.get((b,) + sc) or {}).get("ins_paid") or 0) - paper.get(sc, 0) for sc in svcs}
    twice = _keyed_twice(svcs, held)
    for sc, cents in twice.items():
        held[sc] -= cents
    short = d["net"] - plb_b - (ema_by_bill[b] - sum(paper.values()) - sum(twice.values()))
    missing = min(np_total + ck_total, short)
    if missing <= 0 or (np_total <= 0 and missing <= 100):
        return out
    own = {sc: max(0, s["net"] - held[sc]) for sc, s in svcs.items()}
    rest = max(0, short - sum(own.values()))
    left = dict(own)
    dup: dict[tuple, int] = {}
    for sc, s in sorted(svcs.items()):
        if missing <= 0:
            break
        extra = _paid_twice(s["pays"], held[sc])
        if extra <= 0 or left[sc] <= 100:
            continue
        dup[sc] = take = min(missing, left[sc], extra)
        facts.note("era_payment_not_posted", paid_twice_n=1, paid_twice_cents=take)
        missing -= take
        left[sc] -= take
    placed = {sc: [0, 0] for sc in svcs}
    for part, field in ((0, "np"), (1, "ck")):
        if part == 1 and np_total > 0 and missing <= 100:
            missing = 0                         # rounding beside a check EMA never posted
        for sc in sorted(svcs, key=lambda x: (-left[x], x)):
            if missing <= 0:
                break
            take = min(missing, left[sc], max(0, svcs[sc][field]))
            if take > 0:
                placed[sc][part] += take
                left[sc] -= take
                missing -= take
    spread = min(missing, rest)
    for sc, s in sorted(svcs.items(), key=lambda kv: (-(kv[1]["ck"] + max(0, kv[1]["np"])), kv[0])):
        if spread <= 0:
            break
        room = s["ck"] + max(0, s["np"]) - sum(placed[sc]) - dup.get(sc, 0)
        if room <= 0:
            continue
        take = min(spread, room)
        placed[sc][1 if s["ck"] > 0 else 0] += take
        spread -= take
    for sc in sorted(svcs):
        if sum(placed[sc]) > 0:
            out.append(_post_line(idx, b, sc, svcs[sc], placed[sc][0], placed[sc][1]))
    return out


def _post_line(idx: dict, b: str, sc: tuple, s: dict, np_cents: int, ck_cents: int) -> dict:
    """One service's line of money to post: what the checks EMA never posted paid it (check_not_posted) and what EMA left
    short of the checks it posted (posted_short), both reasons kept; named with the payer group that paid most of it, and
    held by its service's items or by the items of the payments that paid it (detection's REMIT_NOT_POSTED: _line_entries)."""
    key = (b,) + tuple(sc)
    reason = "+".join(r for r, c in (("check_not_posted", np_cents), ("posted_short", ck_cents)) if c > 0)
    pay_by = Counter(s.get("np_by") or {})
    pay_by.update(s.get("ck_by") or {})
    return _line_held(idx, {"key": "|".join(key), "category": "era_payment_not_posted", "reason": reason,
                            "payer_group": s["by"].most_common(1)[0][0] if s["by"] else None, "month": str(sc[0])[:7],
                            "cents": int(np_cents + ck_cents), "deadline": None, "tks": sorted(s.get("tks") or ()),
                            "pay_by": dict(pay_by)})


def _whole_checks(conn: sqlite3.Connection, tks: Iterable[str]) -> tuple[dict[str, str], dict[str, dict]]:
    """The checks the 835 payments `tks` came on, each judged whole, as detection's own check of unposted payments (ema_checks
    C4) judges a payment: what the 835's claims under the check's number paid (CLP04, every remittance of that number not
    superseded; a payer's bonus paid as a claim of its own, which EMA does not post to a claim, only where EMA holds it too:
    a claim over by the bonus, or the lines the check paid on it, or, where EMA holds more under the check than its claims
    paid, its claims over by the bonus and at most what its own claims lack besides, ema_checks.bonus_on_claims) against
    EMA's insurance postings under it (its checks of that number, ema_ledger.check_key, and those C1 matched or paired to
    one of its payments). A check EMA posted within max($1, 0.5%) of it (C4's DIFF_MIN, DIFF_SHARE)
    holds no money to post: EMA posted it, to other lines or claims where the bill-by-bill comparison sees a line short
    ('full'). One posted short, or not at all, holds at most what it is short by, less what its payments' claims explain
    (C4's own claim-by-claim reading, ema_checks.payment_shortfalls: taken back since, the payer's newer word, a recoupment
    of another claim, money posted under another number, a payment made twice, the payment's own fee), read for a payment
    whose every bill has an EMA claim on file (the claim-link map C4 reads: without it C4 sees nothing of EMA's side, and
    the bill-by-bill comparison has already netted the payer's own takebacks). Returns ({payment: its check's key},
    {check's key: {'paid', 'posted', 'short' (what it is short by), 'cap' (what can be money to post), 'full'}}); a payment
    with no check number has no check."""
    from . import ema_reports as er
    from .ema_checks import DIFF_MIN, DIFF_SHARE, bonus_claim_sql, bonus_on_claims, payment_shortfalls
    from .ema_ledger import check_key
    want = {str(t) for t in tks if t}
    out_tk: dict[str, str] = {}
    checks: dict[str, dict] = {}
    if not want or not _has_table(conn, "transactions"):
        return out_tk, checks
    rows = [(tk, check_key(trace), str(day or "")[:10]) for tk, trace, day in conn.execute(
        """SELECT transaction_key, trace_number, payment_date FROM transactions
           WHERE COALESCE(superseded, 0) = 0 AND trace_number IS NOT NULL AND trim(trace_number) <> ''""")]
    keys = {k for tk, k, _d in rows if tk in want and k}
    if not keys:
        return out_tk, checks
    members: dict[str, list] = defaultdict(list)        # check's key -> [(payment, its day)]
    for tk, k, day in rows:
        if k in keys:
            members[k].append((tk, day))
            out_tk[tk] = k
    del rows
    paid: dict[str, int] = defaultdict(int)
    extra: dict[str, int] = defaultdict(int)            # payment -> the payer's bonus paid beside its claims
    bills_of: dict[str, set] = defaultdict(set)
    conn.execute("DROP TABLE IF EXISTS temp.sc_wc")
    conn.execute("CREATE TEMP TABLE sc_wc (tk TEXT PRIMARY KEY)")
    try:
        conn.executemany("INSERT OR IGNORE INTO temp.sc_wc VALUES (?)", [(tk,) for tk in sorted(out_tk)])
        # a payer's bonus paid as a claim of its own beside the claims (ema_checks.bonus_claim_sql) is money EMA does not post
        # to a claim: what the check's claims paid leaves it out, as C4's does (a bonus made a check EMA posted in full read
        # short, and a bonus taken back cut a claim's money to post), unless EMA holds it too (below)
        for tk, pcn, cents, is_bonus in conn.execute(f"""SELECT c.transaction_key, c.patient_control_number,
                                                                COALESCE(c.paid_cents, 0), {bonus_claim_sql('c')}
                                                         FROM temp.sc_wc w JOIN claims c ON c.transaction_key = w.tk"""):
            if is_bonus:
                extra[tk] += int(cents or 0)
                continue
            paid[tk] += int(cents or 0)
            bills_of[tk].add(er.bill_of_claim(pcn) if pcn else "")
    finally:
        conn.execute("DROP TABLE IF EXISTS temp.sc_wc")
    posted: dict[str, int] = defaultdict(int)
    if _has_table(conn, "ema_checks"):
        pair = "pair_trace" if "pair_trace" in set(_cols(conn, "ema_checks")) else "NULL"
        for chk, ins, trace_key, pair_trace in conn.execute(
                f"SELECT check_no, COALESCE(ins_paid, 0), trace_key, {pair} FROM ema_checks"):
            k = check_key(chk)
            k = k if k in keys else out_tk.get(str(trace_key or "")) or out_tk.get(str(pair_trace or ""))
            if k:
                posted[k] += int(ins or 0)

    def judged(p: int, po: int) -> dict:
        short = p - po
        # within C4's rounding of what EMA posted under it (a check EMA holds nothing under is never posted, whatever its size:
        # the audit has no dollar floor)
        full = po != 0 and short <= max(DIFF_MIN, DIFF_SHARE * abs(p))
        return {"paid": p, "posted": po, "short": max(0, short), "cap": 0 if full else short, "full": full}
    # check -> (the payer's bonus beside its claims that EMA may hold on a claim, what EMA holds under the check beyond what
    # its claims paid, above C4's rounding)
    maybe: dict[str, tuple[int, int]] = {}
    for k, ms in members.items():
        p = sum(paid.get(tk, 0) for tk, _d in ms)
        bonus = sum(extra.get(tk, 0) for tk, _d in ms)
        po = posted.get(k, 0)
        if bonus > 0 and po != 0 and p + bonus - po > max(DIFF_MIN, DIFF_SHARE * abs(p + bonus)):
            # EMA may hold the bonus too (the review of 11 Dec 2026: a bonus EMA posted on a claim, left out of the check's
            # sum, hid what another claim lacked): it does when a claim (or the lines the check paid on it) holds the bonus
            # beyond what it paid, or, where EMA holds more under the check than its claims paid, the claims together hold
            # the bonus beyond what they paid and at most what the check's own claims lack besides (C4's reading:
            # ema_checks.bonus_on_claims, below). Never on EMA's money under the check alone: it may sit on another claim,
            # another payment's or a claim's posted on the wrong claim (the review's third pass), nor on claims holding
            # more than that (another payment's money, the review's fourth pass). Then the check is judged whole, the bonus
            # in its sum
            maybe[k] = (bonus, po - p if po - p > max(DIFF_MIN, DIFF_SHARE * abs(p)) else 0)
        checks[k] = judged(p, po)
    short_ones = {tk: day for k, ms in members.items() if not checks[k]["full"] or k in maybe for tk, day in ms}
    linked: set[str] = set()
    if short_ones and _has_table(conn, "ema_link_map"):
        bills = sorted({b for tk in short_ones for b in bills_of.get(tk, ()) if b})
        have: set[str] = set()
        conn.execute("DROP TABLE IF EXISTS temp.sc_wb")
        conn.execute("CREATE TEMP TABLE sc_wb (bill TEXT PRIMARY KEY)")
        try:
            conn.executemany("INSERT OR IGNORE INTO temp.sc_wb VALUES (?)", [(b,) for b in bills])
            have = {b for (b,) in conn.execute("""SELECT DISTINCT m.bill FROM temp.sc_wb w JOIN ema_link_map m ON m.bill = w.bill
                                                  WHERE COALESCE(m.conflict, 0) = 0 AND COALESCE(m.facility, 0) = 0""")}
        finally:
            conn.execute("DROP TABLE IF EXISTS temp.sc_wb")
        linked = {tk for tk in short_ones if bills_of.get(tk) and all(b and b in have for b in bills_of[tk])}
    missing: dict[str, int] = {}
    overs: dict[str, list] = {}
    own: dict[str, list] = {}
    if linked:
        try:
            missing = payment_shortfalls(conn, [{"tk": tk, "paid_on": short_ones[tk]} for tk in sorted(linked)], overs=overs,
                                         own=own)
        except sqlite3.Error as exc:
            _caught(exc, "whole_check")
            missing, overs, own = {}, {}, {}
    for k, (bonus, more) in maybe.items():
        if bonus_on_claims([x for tk, _d in members[k] for x in overs.get(tk, ())], bonus, more,
                           sum(missing.get(tk, 0) for tk, _d in members[k]), [x for tk, _d in members[k] for x in own.get(tk, ())]):
            checks[k] = judged(checks[k]["paid"] + bonus, checks[k]["posted"])
    for k, ms in members.items():
        c = checks[k]
        if not c["full"]:
            c["cap"] = max(0, min(c["short"], sum(missing.get(tk, paid.get(tk, 0)) for tk, _d in ms)))
    return out_tk, checks


def _by_whole_check(facts: _Facts, lines: list[dict]) -> list[dict]:
    """The money to post judged by whole check (_whole_checks), as C4 judges it: a line's money is money to post only as far
    as the checks that paid it (its 'pay_by': what each payment paid the line's service) are short after what their claims
    explain. Lines are taken largest first; each draws on its checks' shortfalls (the largest left first, never more than a
    check paid it), then on what its checks' claims explain. The rest is counted apart, never a line: what the payments'
    claims explain on the money to post's row (explained), and what EMA posted under the same checks to other lines or
    claims on the row of its own (era_payment_posted_elsewhere: a posting to move in EMA, not money to recover). A line all
    of whose money is counted apart leaves the lists; a payment with no check number keeps what it paid as it is."""
    tks = {tk for ln in lines for tk in (ln.get("pay_by") or {})}
    if not tks:
        return lines
    of, checks = _whole_checks(facts.conn, tks)
    if not checks:
        return lines
    room = {k: [c["cap"], 0 if c["full"] else max(0, c["short"] - c["cap"])] for k, c in checks.items()}
    out = []
    for ln in sorted(lines, key=lambda x: (-int(x.get("cents") or 0), str(x["key"]))):
        cents = int(ln.get("cents") or 0)
        by: dict[str, int] = defaultdict(int)       # check's key -> what its payments paid the line's service
        free = 0                                    # what payments with no check number paid it
        for tk, c in (ln.get("pay_by") or {}).items():
            if of.get(tk) in checks:
                by[of[tk]] += int(c or 0)
            else:
                free += int(c or 0)
        if not by:
            out.append(ln)
            continue
        keep = min(cents, free)
        left = cents - keep
        explained = 0
        for part in (0, 1):                         # the checks' shortfalls first, then what their claims explain
            for k in sorted(by, key=lambda k: (-room[k][part], k)):
                take = min(left, by[k], room[k][part])
                if take <= 0:
                    continue
                by[k] -= take
                room[k][part] -= take
                left -= take
                if part == 0:
                    keep += take
                else:
                    explained += take
        if explained:
            facts.note("era_payment_not_posted", explained_n=1, explained_cents=explained)
        if left:
            facts.note("era_payment_posted_elsewhere", moved_n=1, moved_cents=left)
        if keep > 0:
            ln["cents"] = keep
            out.append(ln)
    out.sort(key=lambda x: str(x["key"]))
    return out


def _cov_secondary(facts: _Facts, idx: dict) -> list[dict]:
    """Second payer never billed (answer key R5, simplified): a 2025+ EMA line whose primary paid more than 30 days ago (in
    EMA, or in an 835 on a check EMA never posted), with a second payer on file (not Medicaid), no money or answer from any
    other payer in EMA or the 835s, and a balance left, inside the second payer's filing limit from that payment (a line
    past it is counted past its window). Worth the second payer's share as the 835s name it, where they answered the
    service: the patient's share (PR 1-3) and the money for a next payer (CO/OA-209), never more than EMA's balance (a
    payment EMA never posted, or money it adjusted off, is no second payer's money); EMA's balance where no 835 answered
    it (basis 'ema'). The money a payer put on CO/OA-209 (the patient cannot be billed for it; it may go to a next payer)
    counts even when EMA's balance is $0 (written off): reason 209_to_second_payer, worth the 209 money (hole 3)."""
    conn = facts.conn
    if not _has_table(conn, "ema_line_payments"):
        return []
    from .ema_checks import answer_row_sql
    to_second = facts.cost_share_209()
    out = []
    for key, e in facts.ema.items():
        second = e["second"]
        if e["facility"] or not second or second in ("", "None"):
            continue
        c209 = to_second.get(key, 0)
        if e["balance"] <= 0 and c209 <= 0:
            continue
        if re.search(r"MEDICAID|PASSPORT|HEALTHY HORIZONS", str(second).upper()) or _group_kind(second)[1] == "medicaid":
            continue
        own_group = e["group"]
        ans = None
        paid_on = e["last_paid"]
        if e["ins_paid"] <= 0:
            # EMA shows no payment, but the primary may have paid on a check EMA never posted (money to post on its own
            # line): its 835 answer still opens the second payer's turn
            ans = facts.answers(key)
            days = [str(d)[:10] for d, p, st, py, cfi, _pr, _lk in ans
                    if p > 0 and st in ("1", "19") and _group_kind(py, cfi)[0] == own_group and d]
            if not days:
                continue
            paid_on = max(days)
        if not paid_on or (_days(paid_on, facts.today) or 0) < 30:
            continue
        # an answer on the line from a payer other than the primary, as the product reads one (detect._ema_lines_for): a
        # payment row that answers (ema_checks.answer_row_sql: a bare $0 row, no reason, allowed amount or adjustment,
        # answers nothing) or that payer's own reason posted on the line
        roles = set()
        for link in e["links"]:
            roles |= {r for (r,) in conn.execute(f"""SELECT DISTINCT y.role FROM ema_line_payments y
                                                     WHERE y.link = ? AND y.svc = ? AND y.cpt = ? AND {answer_row_sql('y')}""",
                                                 (link, key[1], key[2]))}
            if _has_table(conn, "ema_line_reasons"):
                for (who,) in conn.execute("""SELECT DISTINCT payer FROM ema_line_reasons WHERE link = ? AND svc = ? AND cpt = ?
                                              AND COALESCE(grp, '') NOT IN ('', 'PR') AND payer IS NOT NULL""", (link, key[1], key[2])):
                    if who != e.get("payer") and _group_kind(who)[0] != e["group"]:
                        roles.add("other")
        if roles - {"primary"}:
            continue
        if ans is None:
            ans = facts.answers(key)
        if any(st in ("2", "3", "20", "21") or (_group_kind(py, cfi)[0] != own_group and p > 0)
               for _d, p, st, py, cfi, _pr, _lk in ans):
            continue
        crossed = any(st == "19" for _d, _p, st, _py, _cfi, _pr, _lk in ans)
        if crossed and (_days(paid_on, facts.today) or 0) < 45:
            continue
        # the second payer's own first-filing rule, as it counts a claim it gets second (codes.second_claim_window, as the
        # product dates the item), from the group its name gives: never its name read as a group
        deadline = _second_end(conn, second, key[1], paid_on, own_group)
        if e["balance"] <= 0:
            ln = {"key": "|".join(key), "category": "secondary_not_billed", "reason": "209_to_second_payer", "payer_group": own_group,
                  "month": key[1][:7], "cents": int(c209), "deadline": deadline, "held": _held(idx, key)}
        else:
            if ans:
                # the share the primary's answer left to a next payer, as its 835s name it, up to EMA's balance
                cents, basis = min(sum(int(pr or 0) for _d, _p, _st, _py, _c, pr, _lk in ans) + c209, int(e["balance"])), "835"
            else:
                # no 835 answered it: EMA's balance (basis 'ema': it keeps only what is left beyond the first payer's own
                # line on the service, _one_per_kind)
                cents, basis = int(e["balance"]), "ema"
            if cents <= 0:
                continue
            ln = {"key": "|".join(key), "category": "open_balance_in_window" if crossed else "secondary_not_billed",
                  "reason": "crossover_no_answer" if crossed else "second_payer", "payer_group": own_group,
                  "month": key[1][:7], "cents": int(cents), "deadline": deadline, "held": _held(idx, key), "basis": basis}
        ln = facts.dated(ln)
        if ln:
            out.append(ln)
    return out


def _second_end(conn: sqlite3.Connection, second: str, svc: str | None, first_paid: str | None, first_group: str | None) -> str | None:
    """A second payer's last day for a share the first payer left: its group by EMA's name rules, its first-filing rule
    with its name as the plan fact, counted as it counts a second claim (codes.second_claim_window: the safe date, the
    payer's own last day where later), as the product dates SECONDARY_NOT_BILLED."""
    try:
        from . import codes
        from .ema_reports import payer_group_of
        sgrp, skind = payer_group_of(conn, second)
        rule = codes.filing_rule(sgrp, skind, payer_name=second)
        safe, last, _how = codes.second_claim_window(rule, svc, str(first_paid or "")[:10] or None, first_payer=first_group)
        return last or safe
    except Exception as exc:          # noqa: BLE001  (a rule that cannot date the share dates it a year from the payment)
        _caught(exc, "selfcheck.second_end")
        return _add(first_paid, 365)


# what a payer allowed a line, as detection reads it (detect.load): where AMT*B6 only repeats the payment beside a patient
# share (a payer that reports what it paid as allowed), the charge less the payer's own adjustments (CO, OA, PI), which is
# what it allowed the patient and itself together (the owner's rule on rate evidence, section 3 fix 5). Read beside
# temp.sc_b6 (_b6_table), joined as b
ALLOWED_SQL = """CASE WHEN b.line_key IS NOT NULL THEN MAX(l.allowed_cents, l.charge_cents - COALESCE(b.payer_adj, 0))
                      ELSE COALESCE(l.allowed_cents, 0) END"""
# the place of service of a line as detection reads it (detect.load, _fill_setting): the remittance's own (CLP08), else
# that of the claim id's latest 837 (temp.sc_pos), which is never read over the remittance's. Last, the line's rank as a
# later procedure (temp.sc_mppr: None for any other line)
SHORT_PAY_SQL = f"""SELECT l.line_key, l.patient_control_number, l.service_date, l.procedure_code, l.payment_date, l.payer_name,
                          c.claim_filing_indicator, {ALLOWED_SQL}, COALESCE(l.paid_cents, 0), l.modifiers,
                          c.contract_class, c.payer_id, COALESCE(l.charge_cents, 0), l.line_control_number,
                          NULLIF(TRIM(c.group_number), ''), l.payer_id, COALESCE(NULLIF(c.facility_type_code, ''), p.pos), m.rk
                   FROM lines l JOIN claims c ON c.claim_key = l.claim_key JOIN transactions t ON t.transaction_key = l.transaction_key
                   LEFT JOIN temp.sc_b6 b ON b.line_key = l.line_key LEFT JOIN temp.sc_pos p ON p.pcn = l.patient_control_number
                   LEFT JOIN temp.sc_mppr m ON m.line_key = l.line_key
                   WHERE COALESCE(t.superseded, 0) = 0 AND l.claim_status_code IN ('1','19') AND COALESCE(l.paid_cents, 0) > 0
                     AND COALESCE(l.paid_units, 1) = 1 AND l.service_date >= ? AND l.procedure_code GLOB '[0-9][0-9][0-9][0-9][0-9]'"""
# the services a payer split into pieces: lines of one claim id, date, code and remittance day that share the service's
# line control number (REF*6R), across claims of one remittance (MA15) or as two lines of a claim; with what the pieces
# allowed and charged together. One grouped pass (a compact store keeps no index to look them up line by line)
SPLIT_SQL = f"""SELECT l.patient_control_number, l.service_date, l.procedure_code, l.payment_date, l.line_control_number,
                      SUM({ALLOWED_SQL}), SUM(COALESCE(l.charge_cents, 0))
               FROM lines l JOIN transactions t ON t.transaction_key = l.transaction_key LEFT JOIN temp.sc_b6 b ON b.line_key = l.line_key
               WHERE COALESCE(t.superseded, 0) = 0 AND l.claim_status_code IN ('1','19') AND l.service_date >= ?
                 AND COALESCE(l.line_control_number, '') <> '' AND l.procedure_code GLOB '[0-9][0-9][0-9][0-9][0-9]'
                 AND ({ALLOWED_SQL}) > 0
               GROUP BY l.patient_control_number, l.service_date, l.procedure_code, l.payment_date, l.line_control_number
               HAVING COUNT(*) > 1"""


# the state of each claim id's office, as detection reads it (_fill_office): its latest 837 (a correction first, then the
# newest file), the service facility's state, else the billing provider's where that 837 names no facility
OFFICE_SQL = """SELECT pcn, CASE WHEN fac THEN fs ELSE bs END FROM (
                    SELECT patient_control_number AS pcn, facility_state AS fs, billing_state AS bs,
                           (facility_npi IS NOT NULL OR facility_name IS NOT NULL OR facility_state IS NOT NULL
                            OR facility_zip5 IS NOT NULL) AS fac,
                           ROW_NUMBER() OVER (PARTITION BY patient_control_number
                                              ORDER BY COALESCE(TRIM(frequency_code), '') = '7' DESC, COALESCE(bht_created, '') DESC,
                                                       claim_837_key DESC) AS rn
                    FROM claims_837 WHERE patient_control_number IS NOT NULL)
                WHERE rn = 1"""
OFFICE_COLS = {"facility_state", "billing_state", "facility_npi", "facility_name", "facility_zip5"}
# a plan's own rate for a code that year (_plan_rate): this many of its lines, two in three of them at one amount
# (detection's PRODUCT_MIN_LINES and its test of a product's own amount, K12)
PLAN_RATE_MIN_LINES = 3
# the lines a payer's rate is read on (SHORT_PAY_MIN_LINES or more, SHORT_PAY_SHARE at one amount: _short_pay_lines), and
# the lines that prove it, as detection's evidence rule counts them (T-N4: _backed calls no line short on a rate fewer than
# SHORT_PAY_BACKED of the payer's clean first procedures of the code back, under a modifier that does not price them apart
# too, and FULL_SHARE wants SHORT_PAY_SHARE of them at the rate)
SHORT_PAY_MIN_LINES, SHORT_PAY_BACKED, SHORT_PAY_SHARE = 8, 20, 0.6
# detection keeps a payer's rate record for a code, year and setting on this many of its clean first procedures, whatever
# their share (_build_yardsticks): a line nothing places that the payer allowed its facility record's amount is held to it
SHORT_PAY_RECORD_LINES = 5


def _office_states(conn: sqlite3.Connection) -> dict[str, str]:
    """{claim id: the state of its office} from the 837s (OFFICE_SQL); empty where the store's 837s carry no office (read
    before x12_837.READ_VERSION 6) or there are none."""
    if not OFFICE_COLS <= set(_cols(conn, "claims_837")):
        return {}
    pool: dict[str, str] = {}
    return {pcn: pool.setdefault(st, st) for pcn, st in conn.execute(OFFICE_SQL) if pcn and st}


class _Plans:
    """Each line's product as detection reads it (insurer_key.product_of, from what its remittance carries): its rate base
    (the payer group of the line of business its contract class names: a Medicare Advantage plan filed as commercial is
    read in the payer's Medicare Advantage base) and the plans it can be read apart by, in detection's order: its employer
    group, its product type and its contract class within the base (insurer_key.split_keys), then the product in its
    office's state (the base, the filing indicator and the state, as detection's _product_keys). Remembered per value: a
    store holds a few thousand."""

    def __init__(self, states: dict | None = None):
        from . import insurer_key
        self.ik = insurer_key
        self.states = states
        self._base: dict[tuple, str] = {}
        self._prod: dict[tuple, tuple] = {}

    def _product(self, name, cfi, cc, grp_no, pid) -> tuple:
        """(the product or None, its split keys), remembered per value."""
        k = (name, cfi, cc, grp_no, pid)
        got = self._prod.get(k)
        if got is None:
            try:
                p = self.ik.product_of(name, cfi, cc, grp_no, pid)
                got = (p, self.ik.split_keys(p))
            except Exception as exc:          # noqa: BLE001  (a value the rules cannot read: the payer group, no plan)
                _caught(exc, "plan_product")
                got = (None, ())
            if len(self._prod) > 200_000:
                self._prod.clear()
            self._prod[k] = got
        return got

    def base(self, name, cfi, cc, pid) -> str:
        k = (name, cfi, cc, pid)
        got = self._base.get(k)
        if got is None:
            p = self._product(name, cfi, cc, None, pid)[0]
            got = self._base[k] = p.rate_base if p else _group_kind(name, cfi)[0]
        return got

    def keys(self, pcn, name, cfi, cc, grp_no, pid) -> tuple:
        p, sk = self._product(name, cfi, cc, grp_no, pid)
        st = self.states.get(pcn or "") if self.states and p else None
        return sk + ((("s", p.rate_base, cfi.strip(), st),) if st and cfi and cfi.strip() else ())


def _plan_rate(cnt: Counter | None) -> int | None:
    """A plan's own rate for a code that year: the amount on two in three of its lines, PLAN_RATE_MIN_LINES or more (detection
    reads a product's own amount so, K12); None when it has no rate of its own."""
    if not cnt:
        return None
    n = sum(cnt.values())
    top, m = cnt.most_common(1)[0]
    return top if n >= PLAN_RATE_MIN_LINES and m * 3 >= n * 2 else None


def _a_cut(allowed: int, rates: tuple, code: str, mppr: frozenset) -> bool:
    """An amount at a known cut of any of `rates`: a PA's or NP's 85 percent of any code, a multiple-procedure 50, 75 or 25
    percent of a code the rule reduces (2 points either way)."""
    ratios = [allowed / r for r in rates if r]
    return any(abs(x - 0.85) <= 0.02 for x in ratios) or (
        code in mppr and any(abs(x - r) <= 0.02 for x in ratios for r in (0.5, 0.75, 0.25)))


def _b6_table(conn: sqlite3.Connection) -> None:
    """temp.sc_b6: the payer's own adjustments (CO, OA, PI) of each 2025+ line whose AMT*B6 only repeats the payment beside
    a patient share (allowed equal to paid, PR above zero): what ALLOWED_SQL reads for them. Built in two scans of the
    adjustments and indexed, since a compact store keeps no index on them; dropped by its caller."""
    conn.execute("DROP TABLE IF EXISTS temp.sc_b6")
    conn.execute("""CREATE TEMP TABLE sc_b6 AS SELECT a.line_key AS line_key,
                           SUM(CASE WHEN a.group_code IN ('CO','OA','PI') THEN a.amount_cents ELSE 0 END) AS payer_adj
                    FROM adjustments a
                    WHERE a.line_key IN (SELECT p.line_key FROM adjustments p JOIN lines l ON l.line_key = p.line_key
                                         WHERE p.group_code = 'PR' AND p.amount_cents > 0 AND l.service_date >= ?
                                           AND COALESCE(l.allowed_cents, 0) <> 0 AND l.allowed_cents = COALESCE(l.paid_cents, 0)
                                           AND COALESCE(l.charge_cents, 0) <> 0)
                    GROUP BY a.line_key""", (SERVICE_FROM,))
    conn.execute("CREATE INDEX temp.ix_sc_b6 ON sc_b6(line_key)")


# the place of service a claim id's latest 837 names, as detection reads it for a line whose remittance names none
# (_fill_setting): a correction (frequency 7) over the claim first sent, then the newest file. An office's place of service
# is kept too: a line it names is never one whose setting nothing names (_short_pay_lines)
POS_837_SQL = """SELECT pcn, pos FROM (
                     SELECT patient_control_number AS pcn, TRIM(place_of_service) AS pos,
                            ROW_NUMBER() OVER (PARTITION BY patient_control_number
                                               ORDER BY COALESCE(TRIM(frequency_code), '') = '7' DESC, COALESCE(bht_created, '') DESC,
                                                        claim_837_key DESC) AS rn
                     FROM claims_837 WHERE patient_control_number IS NOT NULL AND COALESCE(TRIM(place_of_service), '') <> '')
                 WHERE rn = 1"""
POS_837_COLS = {"patient_control_number", "place_of_service", "frequency_code", "bht_created", "claim_837_key"}
# each claim id's EMA location, as detection reads it (Detector.claim_location): the one most of its EMA rows name, a tie
# to the first by name
LOCATION_SQL = """SELECT claim_id, location FROM (
                      SELECT claim_id, location, ROW_NUMBER() OVER (PARTITION BY claim_id ORDER BY COUNT(*) DESC, location) AS rn
                      FROM ema_rows WHERE claim_id IS NOT NULL AND location IS NOT NULL GROUP BY claim_id, location)
                  WHERE rn = 1"""
# the places of service the remittances name for the claims of each EMA location, one vote a claim (detection's
# _location_settings): a location is one setting where LOCATION_MIN_CLAIMS or more claims vote and LOCATION_SHARE of them
# name one place of service (a surgery center)
LOCATION_VOTES_SQL = """SELECT s.location, c.facility_type_code, COUNT(*)
                        FROM claims c JOIN transactions t ON t.transaction_key = c.transaction_key
                        JOIN temp.sc_loc s ON s.pcn = c.patient_control_number
                        WHERE COALESCE(t.superseded, 0) = 0 AND COALESCE(c.facility_type_code, '') <> ''
                          AND EXISTS (SELECT 1 FROM lines l WHERE l.claim_key = c.claim_key)
                        GROUP BY s.location, c.facility_type_code"""
LOCATION_MIN_CLAIMS, LOCATION_SHARE = 20, 0.9


def _pos_table(conn: sqlite3.Connection) -> None:
    """temp.sc_pos: the place of service of each claim id whose remittance may name none, as detection fills it
    (_fill_setting), for SHORT_PAY_SQL: the one its latest 837 names (POS_837_SQL), else, for a claim id no 837 places, the
    one its EMA location's claims name where the location is one setting (LOCATION_SQL, LOCATION_VOTES_SQL). Grouped
    passes over the 837s, the EMA rows and the claims, kept by claim id (its primary key indexes it); empty where the
    store holds neither. Dropped by its caller, with temp.sc_loc."""
    for tb in ("sc_pos", "sc_loc"):
        conn.execute(f"DROP TABLE IF EXISTS temp.{tb}")
    conn.execute("CREATE TEMP TABLE sc_pos (pcn TEXT PRIMARY KEY, pos TEXT)")
    if POS_837_COLS <= set(_cols(conn, "claims_837")):
        conn.execute(f"INSERT INTO temp.sc_pos (pcn, pos) {POS_837_SQL}")
    if not {"claim_id", "location"} <= set(_cols(conn, "ema_rows")):
        return
    conn.execute("CREATE TEMP TABLE sc_loc (pcn TEXT PRIMARY KEY, location TEXT)")
    conn.execute(f"INSERT INTO temp.sc_loc (pcn, location) {LOCATION_SQL}")
    votes: dict[str, Counter] = defaultdict(Counter)
    for loc, pos, n in conn.execute(LOCATION_VOTES_SQL):
        votes[loc][pos] += n
    for loc, v in sorted(votes.items()):
        top, n = min(v.items(), key=lambda kv: (-kv[1], str(kv[0])))
        if sum(v.values()) >= LOCATION_MIN_CLAIMS and n >= LOCATION_SHARE * sum(v.values()):
            # an 837's place of service is never replaced by its location's (OR IGNORE keeps the row already there)
            conn.execute("INSERT OR IGNORE INTO temp.sc_pos (pcn, pos) SELECT pcn, ? FROM temp.sc_loc WHERE location = ?", (top, loc))


# the lines a payer can have cut as a later procedure, as detection ranks a claim's reducible procedures (detect.load,
# surg_rank): the codes codes.MPPR_CODES lists, never an add-on (temp.sc_mppr_codes), that the payer allowed something
# for, highest allowed first on each claim of a remittance, whatever their dates; kept where ranked second or later, or
# where the payer cut the line under its multiple-procedure reason itself (CARC 59: the day's larger procedure can be on
# another claim), with its rank. Read beside temp.sc_b6, as ALLOWED_SQL
MPPR_RANK_SQL = f"""SELECT line_key, rk FROM (
                        SELECT l.line_key AS line_key,
                               ROW_NUMBER() OVER (PARTITION BY l.claim_key ORDER BY {ALLOWED_SQL} DESC, l.line_key) AS rk,
                               l.line_key IN (SELECT a.line_key FROM adjustments a WHERE a.reason_code = '59') AS c59
                        FROM lines l LEFT JOIN temp.sc_b6 b ON b.line_key = l.line_key
                        WHERE ({ALLOWED_SQL}) > 0 AND l.procedure_code IN (SELECT code FROM temp.sc_mppr_codes))
                    WHERE rk > 1 OR c59"""
# a payer's multiple-procedure share, as detection learns and applies it (detect.build_baselines, run_line_rules): a later
# procedure allowed within MPPR_TOLERANCE of its share of the rate is that cut. The share is learned from MPPR_MIN_LINES
# or more later procedures of codes whose rate rests on MPPR_RATE_LINES lines or more: the median of what was allowed as
# a share of the rate, snapped to one of MPPR_SHARES within MPPR_SNAP; else the usual half (MPPR_USUAL)
MPPR_TOLERANCE, MPPR_SNAP, MPPR_MIN_LINES, MPPR_RATE_LINES = 0.07, 0.08, 15, 10
MPPR_SHARES, MPPR_USUAL = (1.0, 0.75, 0.5, 0.25), 0.5


def _mppr_table(conn: sqlite3.Connection, codes) -> None:
    """temp.sc_mppr: each line a payer can have cut as a later procedure (MPPR_RANK_SQL), with its rank on its claim (1 for
    a first procedure cut under CARC 59), indexed by line for SHORT_PAY_SQL; the codes it ranks in temp.sc_mppr_codes.
    One pass over the lines and one over the adjustments, beside temp.sc_b6. Both dropped by their caller."""
    from .codes import ADD_ON_CODES
    for tb in ("sc_mppr", "sc_mppr_codes"):
        conn.execute(f"DROP TABLE IF EXISTS temp.{tb}")
    conn.execute("CREATE TEMP TABLE sc_mppr_codes (code TEXT PRIMARY KEY)")
    conn.executemany("INSERT INTO temp.sc_mppr_codes (code) VALUES (?)", [(c,) for c in sorted(set(codes) - ADD_ON_CODES)])
    conn.execute(f"CREATE TEMP TABLE sc_mppr AS {MPPR_RANK_SQL}")
    conn.execute("CREATE INDEX temp.ix_sc_mppr ON sc_mppr(line_key)")


def _priced_apart(mods: str | None, memo: dict) -> bool:
    """Whether a line's modifiers (its JSON list) price its service apart (detection's PRICING_MODIFIERS: a part, both
    sides, a reduced or an assistant's service...): such a later procedure is no evidence of the share its payer allows
    one, while one under any other modifier (a distinct lesion, a side) is, as detection learns the share. Remembered per
    value; a list that cannot be read is priced apart."""
    got = memo.get(mods)
    if got is None:
        from .detect import PRICING_MODIFIERS
        try:
            vals = json.loads(mods) if mods else []
            got = not isinstance(vals, list) or any(str(m).strip() in PRICING_MODIFIERS for m in vals)
        except ValueError as exc:
            _caught(exc, "selfcheck.priced_apart")
            got = True
        memo[mods] = got
    return got


def _mppr_shares(later_paid: dict, usual: dict) -> dict:
    """The share of its rate each rate base allows a later procedure, as detection learns it (mppr_pct): {(base, year,
    rank class): share} from that year's later procedures, and {(base, rank class): share} from all its years (detection
    reads a payer's share across its years: the share of a year that teaches none of its own). The rank class is 2 for
    a second procedure, 3 for a third or later. `later_paid` counts what each base allowed its later procedures, by code,
    year, setting and rank class (those under a modifier that does not price them apart too: _priced_apart); a code
    counts where its rate (`usual`) rests on MPPR_RATE_LINES lines or more."""
    ratios: dict[tuple, list] = defaultdict(list)
    for (base, code, yr, setting, cls), cnt in later_paid.items():
        u = usual.get((base, code, yr, setting))
        if u and u[2] >= MPPR_RATE_LINES:
            for amt, m in cnt.items():
                ratios[(base, yr, cls)].extend([amt / u[0]] * m)
                ratios[(base, cls)].extend([amt / u[0]] * m)
    out = {}
    for k, vals in ratios.items():
        if len(vals) >= MPPR_MIN_LINES:
            med = sorted(vals)[len(vals) // 2]
            snap = min(MPPR_SHARES, key=lambda p: abs(p - med))
            if abs(snap - med) <= MPPR_SNAP:
                out[k] = snap
    return out


def _share_of(shares: dict, base: str, yr: str, rk: int | None) -> float | None:
    """The share of its rate a later procedure is owed (None for any other line): its rate base's for that year and rank
    class (a first procedure cut under CARC 59 is read as a second), else its base's across its years, else the usual
    half (_mppr_shares)."""
    if rk is None:
        return None
    cls = min(max(rk, 2), 3)
    return shares.get((base, yr, cls)) or shares.get((base, cls)) or MPPR_USUAL


def _expected(rate: int, charge: int, share: float | None) -> int:
    """What a line is owed against a rate: the rate, or a later procedure's share of it, capped at the charge (a payer
    allows the lesser of the two)."""
    exp = rate if share is None else int(round(rate * share))
    return min(exp, int(charge)) if charge and charge > 0 else exp


def _paid_as_cut(allowed: int, rate: int, exp: int, share: float | None, code: str, mppr: frozenset) -> bool:
    """Whether what a line was allowed is a cut it is due against a rate (exp: _expected): for a later procedure, its
    share of the rate within MPPR_TOLERANCE (detection's MPPR_EXCESS starts below it), or a PA's or NP's 85% of the share;
    for any other line, a known cut of the rate (_a_cut)."""
    if share is None:
        return _a_cut(allowed, (rate, exp), code, mppr)
    return allowed / rate >= share - MPPR_TOLERANCE or _a_cut(allowed, (exp,), code, frozenset())


def _made_up_since(facts: _Facts, key: tuple, grp: str, paid_on: str, exp: int, short: int) -> bool:
    """Whether the payer that paid a service short made it up since, read from its later answers (states: paid_later_835,
    on its own): what it paid after the short answer (a reversal takes its payment back) reaches 95% of the shortfall, or
    its newest later payment allowed 99% of what the service is worth. Another payer's money, or a second payer's answer,
    never makes up the first payer's shortfall."""
    later = [a for a in facts.answers(key) if str(a[0] or "") > str(paid_on or "") and a[2] not in LATER_ANSWER
             and _group_kind(a[3], a[4])[0] == grp]
    if not later:
        return False
    if sum(int(a[1] or 0) for a in later) >= max(1, int(0.95 * short)):
        return True
    paid = [a for a in later if (a[1] or 0) > 0]
    if not paid:
        return False
    newest = max(paid, key=lambda a: (str(a[0] or ""), str(a[6] or "")))
    row = facts.conn.execute(f"SELECT {ALLOWED_SQL} FROM lines l LEFT JOIN temp.sc_b6 b ON b.line_key = l.line_key WHERE l.line_key = ?",
                             (newest[6],)).fetchone()
    return bool(row) and int(row[0] or 0) >= int(0.99 * exp)


def _cov_short_pay(facts: _Facts, idx: dict) -> list[dict]:
    """Short payments (answer key R8, simplified): a 2025+ one-unit CPT line its payer paid, with no modifier, below the
    payer's own consistent rate for the code that year (the most frequent allowed amount, at least 60% of at least 8 lines)
    by more than max($2, 3%), where the amount paid is not one the payer pays regularly (10% of its lines: another
    schedule) and not a known cut (the non-physician 85%; a multiple-procedure 50%, 75% or 25% of a reducible procedure
    first on its claim, whose day's larger procedure can be on another claim), inside the window (a line past it is
    counted past its window). A claim's reducible procedures (codes.MPPR_CODES, never an add-on) are ranked as detection
    ranks them, highest allowed first (temp.sc_mppr): the rates are read on first procedures only, as detection reads
    them on full-rate lines, and a second or later procedure, or one the payer cut under its multiple-procedure reason
    (CARC 59), is owed the payer's share of its rate for its year and rank, learned from the payer's own later procedures
    as detection learns it (_mppr_shares: the year's, else its other years', else the usual half). Allowed that share
    within seven points, or a PA's or NP's 85% of it, it is the payer's cut (_paid_as_cut); short of it, it is counted at
    what it is short of the share (detection's MPPR_EXCESS), never at the full rate's gap. The allowed amount is read as
    detection reads it (ALLOWED_SQL: a B6 that only repeats the payment beside a patient share is the charge less the
    payer's adjustments), for the rates, the ranks and the lines; the rate is capped at the line's charge (a payer allows
    the lesser of the two); a service the payer split is judged by its pieces together (SPLIT_SQL); and a shortfall the
    same payer made up since (_made_up_since), or that EMA shows paid in full by insurance and the patient with no
    balance (states: paid_in_full_ema), is no money. Each line is read in its own product, as detection reads it
    (_Plans): the rates are kept by rate base (a plan whose contract class names
    another line of business is read in that line's base), and a line is held to the lower of its base's rate and the
    rate of its own plan (its employer group, product type or contract class, or the product in its office's state,
    the first with a rate of its own: _plan_rate), so a plan that pays less is the owner's contract question, never a
    short line, and a plan that pays more never makes one. Each line is read in its setting, as detection reads it: its
    place of service is the remittance's (CLP08), else the one its claim id's latest 837 names, else the one its EMA
    location's claims name where the location is one setting (temp.sc_pos), and the rates of a payer and of its plans
    are kept by setting (codes.pos_class), so a line in a facility setting (a hospital, a surgery center, a telehealth
    visit) is held to the payer's facility rate, which is lower than its office rate: that of the line's year, else,
    where the year has fewer than five facility lines (no record of its own, SHORT_PAY_RECORD_LINES), that of the year
    before, as detection reads a rate (_own_yard), never a later year's; a line nothing places, allowed the payer's
    facility amount, was priced at the facility and is held to it (the amount of detection's facility rate record: on
    five of the payer's clean facility lines or more, whatever their share, a tie to the higher amount; of the line's
    year, else the year before's, else the year after's: _record_amount). A facility line whose payer has no facility
    rate of its own that year or the year before is counted apart, with what it falls below the office rate (the most it
    could be short; the row's note, inside its window), never a line: nothing proves it short. Its lines are
    read in streamed passes (the rates, the lines short of them, the rates of their plans), never held in memory at
    once: the audit's peak is here, on the serverless host's tidy run. A rate proves no line short unless the payer's
    lines prove it as detection's evidence rule does (_backed and FULL_SHARE, trace finding T-N4: detection lists none):
    20 or more of its clean first procedures of the code that year in that setting (SHORT_PAY_BACKED: those with no
    modifier and those under one that does not price them apart, such as 25 beside a procedure, 59 or RT), 60% of them
    at the rate (SHORT_PAY_SHARE). A line short of a rate they do not prove is counted apart, with what it falls short
    of that rate (the row's note, inside its window), never a line, so the edge stays named on the page and never sends
    anyone after money no rule can show."""
    conn = facts.conn
    if not facts.has_835:
        return []
    try:
        from .codes import MPPR_CODES as mppr
    except ImportError:
        mppr = frozenset()
    try:
        _short_pay_tables(conn, mppr)
        return _short_pay_lines(facts, idx, mppr)
    finally:
        for tb in SHORT_PAY_TABLES:
            conn.execute(f"DROP TABLE IF EXISTS temp.{tb}")


# the temporary tables SHORT_PAY_SQL reads beside the store (_short_pay_tables), dropped once the rule has run
SHORT_PAY_TABLES = ("sc_b6", "sc_pos", "sc_loc", "sc_mppr", "sc_mppr_codes")


def _short_pay_tables(conn: sqlite3.Connection, mppr) -> None:
    """The temporary tables SHORT_PAY_SQL reads, in order (the ranks read the allowed amounts beside temp.sc_b6): the
    allowed amounts (_b6_table), the places of service (_pos_table) and the later procedures (_mppr_table, of the codes
    `mppr`). Whoever reads SHORT_PAY_SQL builds them so and drops SHORT_PAY_TABLES after."""
    _b6_table(conn)
    _pos_table(conn)
    _mppr_table(conn, mppr)


def _record_amount(amounts: dict, base: str, code: str, yr: str) -> int | None:
    """The amount of the payer's rate record for a code (`amounts`: {(base, code, year): amount}) as detection reads one
    for a line of year `yr` (_own_yard): the year's own, else the year before's, else the year after's, the first it
    finds; None where none of the three has one."""
    years = (yr, str(int(yr) - 1), str(int(yr) + 1)) if yr.isdigit() else (yr,)
    return next((amounts[(base, code, y)] for y in years if (base, code, y) in amounts), None)


def _short_pay_lines(facts: _Facts, idx: dict, mppr: frozenset) -> list[dict]:
    """_cov_short_pay's passes, beside SHORT_PAY_TABLES: the rates by rate base and setting (first procedures only), the
    rates the payer's lines prove, and the payer's shares of them for later procedures; the lines short of them; the rates
    of those lines' own plans in their setting; then each line judged."""
    from .codes import pos_class
    conn = facts.conn
    plans = _Plans()
    modes: dict[tuple, Counter] = defaultdict(Counter)
    backing: dict[tuple, Counter] = defaultdict(Counter)
    later_paid: dict[tuple, Counter] = defaultdict(Counter)
    priced: dict = {}
    for (_lk, _pcn, svc, code, _pd, name, cfi, allowed, _paid, mods, cc, _pid, _chg, _lcn, _grp_no,
         lpid, pos, rk) in conn.execute(SHORT_PAY_SQL, (SERVICE_FROM,)):
        if allowed <= 0:
            continue
        plain = not (mods and mods not in ("[]", ""))
        if rk is None:
            if plain or not _priced_apart(mods, priced):
                # the payer's clean first procedures, plain or under a modifier that does not price them apart (25 beside
                # a procedure, 59 or XS for a distinct lesion, RT for a side): what proves a rate, as detection's evidence
                # rule counts it (_rate_line, _backed). The rate itself is read on the plain ones
                k = (plans.base(name, cfi, cc, lpid), code, str(svc)[:4], pos_class(pos))
                backing[k][allowed] += 1
                if plain:
                    modes[k][allowed] += 1
        elif rk >= 2 and (plain or not _priced_apart(mods, priced)):
            # a later procedure is no evidence of the full rate (detection reads its rates on first procedures only),
            # but of the share the payer allows one (_mppr_shares), whether or not it names a distinct lesion or side
            later_paid[(plans.base(name, cfi, cc, lpid), code, str(svc)[:4], pos_class(pos), min(rk, 3))][allowed] += 1
    usual = {}
    for k, cnt in modes.items():
        n = sum(cnt.values())
        top, m = cnt.most_common(1)[0]
        if n >= SHORT_PAY_MIN_LINES and m / n >= SHORT_PAY_SHARE:
            usual[k] = (top, cnt, n)
    del modes
    # the rates the payer's lines prove (detection's _backed and FULL_SHARE): SHORT_PAY_BACKED or more of its clean first
    # procedures of the code that year in that setting, SHORT_PAY_SHARE of them at the rate. Counting the plain lines alone
    # called a rate thin that its visits with 25 prove, and proved one its visits with 25 at half leave unproven
    proven = set()
    # and the payer's facility amount for each code and year, as detection's facility rate record reads it: on
    # SHORT_PAY_RECORD_LINES of those lines or more, any share, a tie to the higher amount (full_rate)
    fac_amount: dict[tuple, int] = {}
    for k, cnt in backing.items():
        nb = sum(cnt.values())
        if k in usual and nb >= SHORT_PAY_BACKED and cnt.get(usual[k][0], 0) >= SHORT_PAY_SHARE * nb:
            proven.add(k)
        if k[3] == "facility" and nb >= SHORT_PAY_RECORD_LINES:
            fac_amount[k[:3]] = max(cnt.items(), key=lambda kv: (kv[1], kv[0]))[0]
    del backing
    shares = _mppr_shares(later_paid, usual)
    del later_paid
    splits = {tuple(r[:5]): (int(r[5] or 0), int(r[6] or 0)) for r in conn.execute(SPLIT_SQL, (SERVICE_FROM,))}
    short = []
    for (lk, pcn, svc, code, paid_on, name, cfi, allowed, paid, mods, cc, pid, charge, lcn, grp_no,
         lpid, pos, rk) in conn.execute(SHORT_PAY_SQL, (SERVICE_FROM,)):
        if (mods and mods not in ("[]", "")) or is_facility(pcn) or allowed <= 0:
            continue
        base, yr, setting = plans.base(name, cfi, cc, lpid), str(svc)[:4], pos_class(pos)
        rkey = (base, code, yr, setting)        # the payer's rate in the line's setting, its lines' proof in proven
        u = usual.get(rkey)
        if u is None and setting == "facility" and yr.isdigit() and (base, code, yr) not in fac_amount:
            # a year with too few facility lines for a record of its own (SHORT_PAY_RECORD_LINES): the payer's
            # facility rate of the year before holds the line, as detection reads a rate (_own_yard). A year with a
            # record of its own is never read past (detection lists nothing on so few lines), nor is a later year's
            # rate read: it never calls a line short
            rkey = (base, code, str(int(yr) - 1), setting)
            u = usual.get(rkey)
        # a facility line whose payer has no facility rate of its own that year or the year before: read against the
        # office rate only to be counted apart below, whatever proves that rate (detection's office figure is good
        # enough to size a denial, never to call a line underpaid)
        unrated = u is None and setting == "facility"
        if unrated:
            u = usual.get((base, code, yr, "office"))
        if not u:
            continue
        rate, cnt, n = u
        if allowed >= rate:
            continue
        if not pos:
            # nothing names its setting (no place of service on its remittance, an 837 or its EMA location) and the payer
            # allowed it its own facility amount: priced at the facility, it is held to that amount (detection's
            # usual_rate, which reads the facility record of the line's year, else the year before's or after's). The
            # facility rate of the line's year alone, on eight lines, counted short of the office rate a line the base's
            # pooled 10% rule passed
            fac = _record_amount(fac_amount, base, code, yr)
            if fac and abs(allowed - fac) <= 1:
                continue
        if lcn and (pcn, svc, code, paid_on, lcn) in splits:
            # a service the payer split (pieces sharing its line control number on one remittance): judged together
            allowed, charge = splits[(pcn, svc, code, paid_on, lcn)]
        # a later procedure is owed the payer's share of its rate (detection's MPPR_EXCESS), any other line the rate; the
        # payer allows the lesser of the charge and that: never more than the charge is owed
        share = _share_of(shares, base, yr, rk)
        exp = _expected(rate, charge, share)
        if exp - allowed <= max(200, int(rate * 0.03)) or cnt.get(allowed, 0) >= 0.10 * n \
                or _paid_as_cut(allowed, rate, exp, share, code, mppr):
            continue
        short.append((pcn, svc, code, paid_on, name, cfi, allowed, cc, pid, charge, grp_no, lpid, rate, setting, unrated,
                      share, rkey not in proven))
    del usual, proven, fac_amount, splits
    if not short:
        return []
    # the plans of the lines short of their base's rate, and the rates those plans pay the code that year in that setting
    # (one more pass, counting only the plans, codes and settings these lines need)
    plans.states = _office_states(conn)
    want = {(k, x[2], str(x[1])[:4], x[13]) for x in short for k in plans.keys(x[0], x[4], x[5], x[7], x[10], x[11])}
    own: dict[tuple, Counter] = defaultdict(Counter)
    if want:
        codes_years = {(w[1], w[2]) for w in want}
        for (_lk, pcn, svc, code, _pd, name, cfi, allowed, _paid, mods, cc, _pid, _chg, _lcn, grp_no,
             lpid, pos, rk) in conn.execute(SHORT_PAY_SQL, (SERVICE_FROM,)):
            yr = str(svc)[:4]
            # a plan's rate is read on its first procedures only, as its payer's is
            if allowed > 0 and (code, yr) in codes_years and not (mods and mods not in ("[]", "")) and rk is None:
                setting = pos_class(pos)
                for k in plans.keys(pcn, name, cfi, cc, grp_no, lpid):
                    if (k, code, yr, setting) in want:
                        own[(k, code, yr, setting)][allowed] += 1
    out = []
    for pcn, svc, code, paid_on, name, cfi, allowed, cc, pid, charge, grp_no, lpid, base_rate, setting, unrated, share, thin in short:
        rate = base_rate
        for k in plans.keys(pcn, name, cfi, cc, grp_no, lpid):
            got = _plan_rate(own.get((k, code, str(svc)[:4], setting)))
            if got is not None:
                rate = min(base_rate, got)      # a plan that pays more never makes a line short
                break
        exp = _expected(rate, charge, share)    # a later procedure: the payer's share of its plan's rate
        gap = exp - allowed
        if rate < base_rate and (gap <= max(200, int(rate * 0.03)) or _paid_as_cut(allowed, rate, exp, share, code, mppr)):
            continue                            # its own plan's rate, or a cut of it: no short payment
        grp, kind = _group_kind(name, cfi)
        key = (bill_of(pcn), str(svc)[:10], code)
        if _made_up_since(facts, key, grp, paid_on, exp, gap):
            continue                            # the same payer made it up since (states: paid_later_835)
        e = facts.ema.get(key)
        if (e and not e["several"] and e["balance"] <= 0 and e["charges"] == int(charge)
                and e["ins_paid"] + e["pat_paid"] >= int(0.99 * exp)):
            continue                            # EMA shows it paid in full by insurance and the patient (paid_in_full_ema)
        # the window keeps the payer group's (product_of: only the rates follow the plan its contract class names)
        deadline = _appeal_end(grp, kind, paid_on, str(svc)[:10], **_rule_facts(plan=cc, payer_name=name, payer_id=pid,
                                                                                    cfi=cfi, paid=True))
        if unrated:
            # nothing proves a facility line with no facility rate of its own short: counted apart inside its window, with
            # what it falls below the office rate (the most it could be short), never a line and never past its window
            if deadline and deadline >= facts.today:
                facts.note("short_vs_payer_rate", no_facility_rate_n=1, no_facility_rate_cents=int(gap))
            continue
        if thin:
            # a rate the payer's lines do not prove (fewer than SHORT_PAY_BACKED of them, or under SHORT_PAY_SHARE of them at
            # it) proves no line short (detection lists none: _backed, FULL_SHARE, T-N4): counted apart inside its window,
            # with what it falls short of that rate, never a line and never past it
            if deadline and deadline >= facts.today:
                facts.note("short_vs_payer_rate", thin_rate_n=1, thin_rate_cents=int(gap))
            continue
        ln = facts.dated(_line_held(idx, {"key": "|".join(key), "category": "short_vs_payer_rate", "reason": "below_own_rate",
                                          "payer_group": grp, "month": key[1][:7], "cents": int(gap), "deadline": deadline}))
        if ln:
            out.append(ln)
    return out


def _cov_takebacks(facts: _Facts, idx: dict) -> list[dict]:
    """Takebacks (plan step 3c): a 2025+ service a payer paid and then took back (a reversal, claim status 22, or a line
    paid below zero), never paid again. Per service: what was taken (the takebacks' sum), the days of the first and the
    newest takeback, what the service is worth (W) and what came back (N, never below zero): what the positive payments
    leave after the takebacks, and what EMA posted from payers after the first takeback on checks no 835 on file carries
    (paid again off the feed: _ema_paid_back, the proof the takeback's own state rule closes it on). W is the usual amount
    of the payer that has paid the service as primary since the first takeback, when known and below the largest payment
    (paid again at the payer's own rate after an overpayment, or the right primary paid after a coordination of
    benefits), else the largest payment: one payment's worth at most, so a second takeback of a payment no 835 on file
    carries adds nothing, and what a repayment leaves short of a higher usual amount is a short payment's. Nothing when N
    reaches half of W (paid again, or a duplicate payment returned) or less than $1 was taken. The share the taking
    payer's answers since the first takeback put on the patient (PR 1-3, net of the reversals' own: re-processed to a
    deductible or a coinsurance) is the patient's to pay, never the payer's: a line it brings to half of W is counted
    apart (the row's note), never a line, and so is a takeback of G2211 or 99024, which detection never chases
    (detect._taken_back_items). Else worth what was taken, up to W less N and that share, dated by the window
    of the payer that took it back from the newest takeback (a line past it is counted past its window). Read from the
    run's own 835 table (no new pass over the store). The recoupments a payer takes from whole payments (PLB WO, FB, J1)
    are counted in the account of the payments' own adjustments (_cov_fees), not judged claim by claim here: that needs
    detection's ledger of what each took (ledger_taken)."""
    if not facts.has_835:
        return []
    conn = facts.conn
    per: dict[tuple, dict] = {}
    for b, svc, code, paid_on, paid, payer, cfi, plan, pid, st in conn.execute(
            """SELECT s.bill, s.svc, s.code, s.paid_on, s.paid, s.payer, s.cfi, s.plan, s.payer_id, s.st FROM temp.sc_svc s
               JOIN (SELECT bill, svc, code FROM temp.sc_svc WHERE paid < 0 GROUP BY bill, svc, code) k
                 ON k.bill = s.bill AND k.svc = s.svc AND k.code = s.code"""):
        key = (b, str(svc)[:10], code)
        d = per.setdefault(key, {"taken": 0, "day": None, "first": None, "who": None, "top": 0, "pos": 0, "firsts": [],
                                 "pays": []})
        paid = int(paid or 0)
        if paid < 0:
            d["taken"] -= paid
            if d["day"] is None or str(paid_on) > d["day"]:
                d["day"], d["who"] = str(paid_on), (payer, cfi, plan, pid)
            if d["first"] is None or str(paid_on) < d["first"]:
                d["first"] = str(paid_on)
        elif paid > 0:
            d["top"] = max(d["top"], paid)
            d["pos"] += paid
            d["pays"].append(str(paid_on))
            if st in ("1", "19"):
                d["firsts"].append((str(paid_on), payer, cfi))
    back = _ema_paid_back(facts, {k: d["first"] for k, d in per.items() if d["taken"] >= 100 and k[0]})
    out = []
    for key, d in per.items():
        taken, top = d["taken"], d["top"]
        left = max(0, d["pos"] - taken + back.get(key, 0))
        # what the service is worth: once a payer has paid it as primary since the first takeback (paid again, or the right
        # primary paid: coordination of benefits), that payer's usual amount for the code when known and below the largest
        # payment; else the largest payment. Never more than one payment's worth: a second takeback of a payment no 835 on
        # file carries is no money, and a usual amount above the payment taken back never raises the bar (what a repayment
        # leaves short of the usual amount is a short payment, the same payer's money on this service: _one_per_kind)
        again = max((p for p in d["firsts"] if p[0] >= d["first"]), default=None)
        usual_again = facts.usual.get((_group_kind(again[1], again[2])[0], key[2])) if again else None
        worth = min(usual_again, top) if usual_again else top
        if taken < 100 or left >= SETTLED_SHARE * worth or not key[0]:
            continue
        payer, cfi, plan, pid = d["who"]
        grp, kind = _group_kind(payer, cfi)
        deadline = _appeal_end(grp, kind, d["day"], key[1], **_rule_facts(plan=plan, payer_name=payer, payer_id=pid, cfi=cfi,
                                                                           paid=True))
        if key[2] in ("G2211", "99024"):
            # detection never chases these codes' takebacks (a post-op visit or G2211 is nothing to pursue, as on a denial):
            # counted apart, never a line
            if deadline and deadline >= facts.today:
                facts.note("taken_back_in_window", not_chased_n=1, not_chased_cents=int(min(taken, worth - left)))
            continue
        # the patient's share the taking payer's answers since the first takeback moved (its reversals' own netted): money
        # the patient owes, never the payer
        moved = max(0, sum(int(pr or 0) for day, _p, _st, py, cf, pr, _lk in facts.answers(key)
                           if str(day) >= d["first"] and _group_kind(py, cf)[0] == grp))
        if moved and left + moved >= SETTLED_SHARE * worth:
            if deadline and deadline >= facts.today:
                facts.note("taken_back_in_window", to_patient_n=1, to_patient_cents=int(min(taken, worth - left)))
            continue
        cents = min(taken, worth - left - moved)
        if cents <= 0:
            continue
        # taken_on: the newest takeback's day; paid_on: the day of the payment it took back (the newest payment before it: a
        # payment of the takeback's own day is the payer's new answer, never the one it took), which a whole claim's denial
        # must reach to hold it: detection reads the payer's answer since that payment as the work, never a takeback of its
        # own (_whole_entries); a person's decision on an item the rules no longer raise holds it from either day (_live)
        paid_on = max((x for x in d["pays"] if x < d["day"]), default=None)
        ln = facts.dated(_line_held(idx, {"key": "|".join(key), "category": "taken_back_in_window", "reason": "taken_back",
                                          "payer_group": grp, "month": key[1][:7], "cents": int(cents), "deadline": deadline,
                                          "taken_on": d["day"], "paid_on": paid_on}))
        if ln:
            out.append(ln)
    return out


def _ema_paid_back(facts: _Facts, since: dict[tuple, str]) -> dict[tuple, int]:
    """{service: what EMA posted to its lines from payers after since[service] (the day of its first takeback) on checks
    no 835 on file carries}: the money that came back off the 835 feed (a paper check, a payer the feed does not carry),
    the proof the takeback's own state rule closes it on (states: repaid_after_takeback). A posting of an 835's check (one
    the ledger matched to an 835 payment, exactly or loosely, or a number it found mistyped or damaged, as ema_checks reads
    them) is that 835's own money, already in the service's payments: never counted twice. A posting below zero after the
    first repayment takes that money back again. Empty when EMA's postings cannot be read."""
    conn = facts.conn
    if not since or not _has_table(conn, "ema_line_payments"):
        return {}
    cols = {r[1] for r in conn.execute("PRAGMA table_info(ema_line_payments)")}
    if "in_835" not in cols:
        return {}
    if _has_table(conn, "ema_checks"):
        sql = """SELECT y.posted, COALESCE(y.ins_paid, 0), COALESCE(y.in_835, 0), c.match, c.cause, COALESCE(c.damaged, 0)
                 FROM ema_line_payments y LEFT JOIN ema_checks c ON c.check_no = y.check_no AND c.payer = y.payer
                 WHERE y.link = ? AND substr(y.svc, 1, 10) = ? AND COALESCE(y.cpt, '') = ?"""
    else:
        sql = """SELECT y.posted, COALESCE(y.ins_paid, 0), COALESCE(y.in_835, 0), NULL, NULL, 0 FROM ema_line_payments y
                 WHERE y.link = ? AND substr(y.svc, 1, 10) = ? AND COALESCE(y.cpt, '') = ?"""
    out: dict[tuple, int] = {}
    for key, first in since.items():
        links = (facts.ema.get(key) or {}).get("links") or []
        if not links or not first:
            continue
        rows = []
        for link in sorted(set(links)):
            for posted, cents, in835, match, cause, damaged in conn.execute(sql, (link, key[1], key[2])):
                via835 = bool(in835) or match in ("exact", "loose") or cause in ("misnumbered", "damaged") or bool(damaged)
                if not via835 and posted and str(posted) > first and cents:
                    rows.append((str(posted), int(cents)))
        rows.sort(key=lambda r: (r[0], r[1] < 0))
        again = next((p for p, c in rows if c > 0), None)
        if again is None:
            continue
        got = sum(c for p, c in rows if c > 0) + sum(c for p, c in rows if c < 0 and p > again)
        if got > 0:
            out[key] = got
    return out


def _cov_credits(facts: _Facts, idx: dict) -> list[dict]:
    """Credits (the owner's rule 1: money the practice holds that may not be its own): an EMA claim of 2025+ service whose
    lines hold more than $1 more than they were owed, on the claim as a whole and on one line at least (a line's credit
    another line of the claim absorbs is a posting to the wrong line, not money owed back), the surgery center's claims
    aside: one line per claim, keyed by its EMA claim number (never a service), worth the credit, money owed back (beside
    the money on the table, never in it: recoverable $0). Medicare's is due back 60 days after the report that shows it
    (42 CFR 401.305); another payer's has no deadline (the owner's choice 7). Held by a credit item on the claim: listed in
    Work now or Waiting, decided by a person; one RemitWatch set aside by itself, or none, is a gap. One pass over EMA's
    lines, grouped by claim."""
    conn = facts.conn
    if not _has_table(conn, "ema_lines"):
        return []
    out = []
    for link, svc, bal, grp, kind, as_of, fac in conn.execute(
            """SELECT link, MIN(svc), SUM(COALESCE(balance, 0)), MAX(payer_group), MAX(payer_kind), MAX(as_of), MAX(COALESCE(facility, 0))
               FROM ema_lines WHERE svc >= ? AND link IS NOT NULL GROUP BY link
               HAVING SUM(COALESCE(balance, 0)) < -100 AND MIN(COALESCE(balance, 0)) < -100""", (SERVICE_FROM,)):
        if fac:
            continue
        medicare = str(kind or "") == "medicare"
        out.append({"key": f"{CREDIT_KEY}{int(link)}", "category": "credit_owed_back", "reason": "credit_balance",
                    "payer_group": grp, "month": str(svc or "")[:7], "cents": -int(bal),
                    "deadline": _add(as_of, 60) if medicare and as_of else None,
                    "held": _covered(idx["credit_link"].get(int(link)))})
    return out


def _cov_fees(facts: _Facts, idx: dict) -> list[dict]:
    """Payment fees and the account of the payments' own adjustments (plan step 3c): every dollar of the 835s' PLB
    segments of 2025+ payments (remittances not superseded) in one named bucket: fees (AH, or CS, 72 or J1 whose reference
    names a fee, above $0), recouped (WO, FB or J1 that is not a fee, above $0: money taken from a whole payment), returned
    (WO or FB below $0), interest (L6), claim adjustments (CS or 72 that is not a fee), and every other reason by its code
    (said with its dollars, never silent). The entries naming one claim (_claim_named) are one net, as detection's ledger
    nets them (LEDGER_NET_PLB): recouped or returned when a WO, FB or J1 is among them (a recoupment its own adjustment
    cancels took nothing), a claim adjustment when only CS or 72 are. The fees make one line per payer and month, keyed by both (never a service):
    money withheld by a payment vendor, beside the money on the table and never in it (recoverable $0: the owner's
    decision is about future payments, the owner's choice 6), held by the owner's payment-fee item for that payer and
    month (FEE_SKIM, on the owner's line). The account is facts.plb, the summary's 'plb'. One scan of the PLB table."""
    conn = facts.conn
    if not (_has_table(conn, "plb") and _has_table(conn, "transactions")):
        return []
    acct: dict[str, Any] = {f"{b}_cents": 0 for b in PLB_BUCKETS}
    acct.update(other_by_reason={}, total_cents=0, n=0)
    fees: dict[tuple, int] = defaultdict(int)
    named: dict[str, list] = {}         # a claim's takeback entries, netted as detection's ledger nets them: [net, starts]
    for payer, day, code, ref, amt in conn.execute(
            """SELECT p.payer_name, COALESCE(p.payment_date, t.payment_date), p.reason_code, p.reference, COALESCE(p.amount_cents, 0)
               FROM plb p JOIN transactions t ON t.transaction_key = p.transaction_key
               WHERE COALESCE(t.superseded, 0) = 0 AND COALESCE(p.payment_date, t.payment_date) >= ?""", (SERVICE_FROM,)):
        code, amt = str(code or "").strip().upper(), int(amt or 0)
        fee_like = code == "AH" or (code in ("CS", "72", "J1") and "FEE" in str(ref or "").upper())
        claim = _claim_named(ref) if code in LEDGER_NET_PLB and not fee_like and not (code == "J1" and amt < 0) else None
        if claim:
            # a recoupment and the payer's own adjustment naming the same claim are one net (a recoupment its adjustment
            # cancels took nothing): bucketed below, once per claim
            n = named.setdefault(claim, [0, False])
            n[0] += amt
            n[1] = n[1] or code in LEDGER_TAKEBACK_PLB
            acct["total_cents"] += amt
            acct["n"] += 1
            continue
        if fee_like and amt > 0:
            bucket = "fee"
            fees[(str(payer or ""), str(day or "")[:7])] += amt
        elif code in ("WO", "FB", "J1") and not fee_like and amt > 0:
            bucket = "recouped"
        elif code in ("WO", "FB") and amt < 0:
            bucket = "returned"
        elif code == "L6":
            bucket = "interest"
        elif code in ("CS", "72") and not fee_like:
            bucket = "adjustment"
        else:
            bucket = "other"
            # named by the code's own shape only: whatever else a file holds where a code belongs is a value read from it
            # (it never reaches meta, the summary or the words), counted under '?'
            name = code if PLB_CODE.match(code) else "?"
            acct["other_by_reason"][name] = acct["other_by_reason"].get(name, 0) + amt
        acct[f"{bucket}_cents"] += amt
        acct["total_cents"] += amt
        acct["n"] += 1
    for net, starts in named.values():
        # with a WO, FB or J1 among them: taken back (above zero) or paid back (below it); CS or 72 alone: a claim adjustment
        acct["recouped_cents" if starts and net > 0 else "returned_cents" if starts else "adjustment_cents"] += net
    facts.plb = acct
    out = []
    for (payer, month), cents in sorted(fees.items()):
        out.append({"key": f"{FEE_KEY}{payer}|{month}", "category": "fee_withheld", "reason": "fee", "payer_group": _group_kind(payer)[0],
                    "month": month, "cents": int(cents), "deadline": None, "held": _covered(idx["fee"].get((payer, month)))})
    return out


def _precision(conn: sqlite3.Connection, today: str) -> list[dict]:
    """Gate-2 rule set over the Work now items: settled (paid after or before by the payer, another payer, or the patient's
    share), already worked and waiting, a duplicate listing, a facility claim, or past every window."""
    items = _work_now_money(conn)
    if not items:
        return []
    later = later_payments(conn, [it for it in items if it.get("signal") not in CLAIM_SIGNALS])
    before = _earlier_payments(conn, items)
    worked = _work_after(conn, items, today)
    out = []
    groups: dict[tuple, list] = defaultdict(list)
    for it in items:
        key = (bill_of(it.get("patient_control_number")), str(it.get("service_date") or "")[:10],
               it.get("billed_code") or it.get("original_procedure_code") or it.get("procedure_code"), it.get("signal"))
        if all(key[:3]):
            groups[key].append(it)
    dup: set[str] = set()
    for members in groups.values():
        if len(members) > 1:
            members.sort(key=lambda x: (str(x.get("payment_date") or ""), x["finding_id"]))
            dup.update(m["finding_id"] for m in members[:-1])
    grace = _grace_days()
    for it in items:
        fid = it["finding_id"]
        target = int(it.get("shortfall_cents") or 0) or max(0, int(it.get("expected_cents") or 0) - int(it.get("paid_cents") or 0))
        reason = None
        lp = later.get(fid) or {}
        bp = before.get(fid) or {}
        # the item's last day as every figure reads it (states.last_day): a later window (a Medicare reopening) keeps it open
        last = max([str(x)[:10] for x in (it.get("appeal_deadline"), it.get("legal_deadline"), it.get("closes_on")) if x] or [""])
        if target > 0 and lp.get("total", 0) >= SETTLED_SHARE * target and lp.get("total", 0) > 0:
            reason = "paid_after" if lp.get("same_payer", 0) > 0 else "paid_other_payer"
        elif target > 0 and bp.get("paid", 0) >= SETTLED_SHARE * target and bp.get("balance_ok"):
            reason = "paid_before"
        elif is_facility(it.get("patient_control_number")):
            reason = "asc_twin"
        elif fid in worked:
            reason = "worked_waiting"
        elif fid in dup:
            reason = "duplicate_listing"
        elif last and last < (_add(today, -grace) or ""):
            reason = "expired"
        if reason:
            out.append({"finding_id": fid, "reason": reason, "signal": it.get("signal"), "category": it.get("category"),
                        "payer_group": it.get("payer_group"), "month": str(it.get("service_date") or "")[:7],
                        "cents": target, "deadline": last or None})
    return out


def _earlier_payments(conn: sqlite3.Connection, items: list[dict]) -> dict[str, dict]:
    """The same payer's money on the same bill, date and code BEFORE the item's remittance, net of reversals, and whether
    EMA's line balance is $1 or less (gate 2: paid before)."""
    out: dict[str, dict] = {}
    by_bill: dict[str, list] = defaultdict(list)
    for it in items:
        b = bill_of(it.get("patient_control_number"))
        if b and it.get("service_date"):
            by_bill[b].append(it)
    bal: dict[tuple, int] = {}
    if _has_table(conn, "ema_lines"):
        links = sorted({int(it["ema_link"]) for it in items if it.get("ema_link")})
        for i in range(0, len(links), 500):
            part = links[i:i + 500]
            for link, svc, cpt, b in conn.execute(f"SELECT link, svc, cpt, COALESCE(balance, 0) FROM ema_lines WHERE link IN "
                                                  f"({','.join('?' * len(part))})", part):
                bal[(int(link), str(svc)[:10], cpt)] = int(b)
    for b, its in by_bill.items():
        rows = conn.execute("""SELECT c.patient_control_number, l.service_date, l.procedure_code, l.original_procedure_code, l.payment_date,
                                      COALESCE(l.paid_cents, 0), c.payer_name, c.claim_filing_indicator
                               FROM claims c JOIN lines l ON l.claim_key = c.claim_key JOIN transactions t ON t.transaction_key = c.transaction_key
                               WHERE c.patient_control_number >= ? AND c.patient_control_number < ? AND COALESCE(t.superseded, 0) = 0""",
                            (b, b + "~")).fetchall()
        for it in its:
            codes = set(_codes_of(it))
            svc = str(it.get("service_date") or "")[:10]
            on = str(it.get("payment_date") or "")[:10]
            paid = sum(p for pcn, sd, pc, opc, pd, p, name, cfi in rows
                       if bill_of(pcn) == b and not is_facility(pcn) and str(sd or "")[:10] == svc and ({pc, opc} & codes)
                       and pd and str(pd)[:10] < on and _group_kind(name, cfi)[0] == it.get("payer_group"))
            link = it.get("ema_link")
            balance_ok = True
            if link:
                bl = [bal.get((int(link), svc, c)) for c in codes if (int(link), svc, c) in bal]
                balance_ok = bool(bl) and all(x <= 100 for x in bl)
            out[it["finding_id"]] = {"paid": paid, "balance_ok": balance_ok}
    return out


def _work_after(conn: sqlite3.Connection, items: list[dict], today: str | None = None) -> set[str]:
    """Items with dated work after their adverse answer, within 90 days of today (gate 2: worked and waiting): a person's
    status change or note in RemitWatch, EMA's claim action on the line, an A/R note about an appeal, call or resubmission."""
    from .runtime import practice_date
    out: set[str] = set()
    t = today_of(today)
    fids = [it["finding_id"] for it in items]
    on = {it["finding_id"]: str(it.get("payment_date") or "")[:10] for it in items}
    if _has_table(conn, "finding_events"):
        for i in range(0, len(fids), 500):
            part = fids[i:i + 500]
            for fid, at in conn.execute(f"""SELECT finding_id, MAX(at) FROM finding_events WHERE actor <> 'system' AND kind = 'manual'
                                            AND finding_id IN ({','.join('?' * len(part))}) GROUP BY finding_id""", part):
                if at and practice_date(str(at)) >= on.get(fid, ""):     # the practice's day of the change, as the answer's
                    out.add(fid)
    if _has_table(conn, "ema_lines"):
        cols = set(_cols(conn, "ema_lines"))
        if {"action", "action_on"} <= cols:
            by_link: dict[int, list] = defaultdict(list)
            for it in items:
                if it.get("ema_link"):
                    by_link[int(it["ema_link"])].append(it)
            links = sorted(by_link)
            for i in range(0, len(links), 500):
                part = links[i:i + 500]
                for link, svc, action, action_on in conn.execute(
                        f"""SELECT link, svc, action, action_on FROM ema_lines WHERE link IN ({','.join('?' * len(part))})
                            AND action IS NOT NULL AND action NOT IN ('', 'None')""", part):
                    if not re.search(r"APPEAL|CORRECT|RESUBMIT|REPROCESS|RECORDS", str(action), re.I):
                        continue
                    for it in by_link[int(link)]:
                        if str(svc)[:10] == str(it.get("service_date") or "")[:10] and action_on and str(action_on)[:10] >= on[it["finding_id"]] \
                                and (_days(action_on, t) or 0) <= 90:
                            out.add(it["finding_id"])
    if _has_table(conn, "ema_ar") and "note_kind" in set(_cols(conn, "ema_ar")):
        by_link2: dict[int, list] = defaultdict(list)
        for it in items:
            if it.get("ema_link"):
                by_link2[int(it["ema_link"])].append(it)
        links = sorted(by_link2)
        for i in range(0, len(links), 500):
            part = links[i:i + 500]
            for link, kinds, nd in conn.execute(f"""SELECT link, note_kind, note_date FROM ema_ar WHERE link IN ({','.join('?' * len(part))})
                                                    AND note_kind IS NOT NULL""", part):
                if re.search(r"appeal|call|resubmitted|records|reprocess", str(kinds or "")):
                    for it in by_link2[int(link)]:
                        if nd and str(nd)[:10] >= on[it["finding_id"]] and (_days(nd, t) or 0) <= 90:
                            out.add(it["finding_id"])
    return out


def _newest_audit_id(conn: sqlite3.Connection) -> str | None:
    """The newest self-audit: the store's own table, or on the dashboard's copy (which carries meta and the audit's lists,
    not the audits themselves) the one meta names."""
    try:
        r = conn.execute("SELECT audit_id FROM selfcheck_audits ORDER BY today DESC, at DESC LIMIT 1").fetchone()
    except sqlite3.Error:
        r = None
    if r and r[0]:
        return r[0]
    au = meta_get(conn, K_AUDIT, {}) or {}
    la = au.get("latest") if isinstance(au, dict) else None
    aid = la.get("audit_id") if isinstance(la, dict) else None
    return aid if isinstance(aid, str) and aid else None


def _row_where(row: str | None) -> tuple[str, list]:
    """The SQL that keeps one row's lines (its categories; Other: every category no row names)."""
    if row is None:
        return "", []
    if row not in ROWS:
        raise ValueError("That kind of money is not one the self-audit counts.")
    if row == "other":
        named = sorted(ROW_OF)
        return f" AND COALESCE(category, '') NOT IN ({','.join('?' * len(named))})", named
    cats = list(ROWS[row]["audit"])
    if not cats:
        return " AND 0", []
    return f" AND category IN ({','.join('?' * len(cats))})", cats


def audit_lists(conn: sqlite3.Connection, list_name: str = "gap", *, audit_id: str | None = None, limit: int = 500,
                row: str | None = None) -> list[dict]:
    """The latest self-audit's list, largest first: 'gap' (money no item works), 'wasted' (Work now items that look
    settled), 'listed' (money an item in Work now or Waiting holds, with that item's id) or 'held' (money a person or the
    owner's policy decided, with the deciding item's id); row: one row of CATEGORY_ROWS only (ValueError for a row the
    table does not have). Gaps carry no finding id unless RemitWatch's own item set the line aside: their key names the
    bill, the date of service and the code (patient data: the store, the copy and signed-in pages only)."""
    if list_name not in AUDIT_LISTS:
        raise ValueError(f"no such list: {list_name}")
    where, args = _row_where(row)
    ensure_tables(conn)
    aid = audit_id or _newest_audit_id(conn)
    if not aid:
        return []
    # a copy an older build made has neither column: every line it holds was sized, with no charge said beside it
    have = set(_cols(conn, "selfcheck_audit_items"))
    sized = "COALESCE(sized, 1)" if "sized" in have else "1"
    charge = "charge_cents" if "charge_cents" in have else "NULL"
    cur = conn.execute(f"""SELECT key, finding_id, category, reason, payer_group, service_month, cents, deadline, new,
                                  {sized} AS sized, {charge} AS charge_cents
                           FROM selfcheck_audit_items WHERE audit_id = ? AND list = ?{where}
                           ORDER BY cents DESC, COALESCE({charge}, 0) DESC, key LIMIT ?""", [aid, list_name] + args + [int(limit)])
    names = [d[0] for d in cur.description]
    return [dict(zip(names, r)) for r in cur.fetchall()]


def audit_entries(conn: sqlite3.Connection, list_name: str, row: str) -> list[list]:
    """Every line behind one figure of money on the table (results.list_entries 'audit:<list>:<row>'), largest first, so
    the list's length is the figure's count: [finding id, cents, sized, charge cents] for 'listed' and 'held' (the item
    that holds the line), [key, cents, sized, charge cents] for 'gap' (results.list_rows turns them into rows with
    audit_rows). A line no usual payment sizes carries sized 0 and its charge, so its row names the charge, never "$0"."""
    if list_name not in ("listed", "held", "gap"):
        raise ValueError(f"no such list: {list_name}")
    got = audit_lists(conn, list_name, row=row, limit=NO_ENTRY_LIMIT)
    pick = "key" if list_name == "gap" else "finding_id"
    return [[x[pick], int(x["cents"] or 0), int(x["sized"] if x["sized"] is not None else 1), x["charge_cents"]] for x in got]


def unsized_words(charge: Any) -> str:
    """A line no usual payment sizes, in the words its list and CSV row say: never "$0", always its charge."""
    return f"No usual payment on file to size it ({_dollars(charge)} charged)"


HOLDING_WORDS = {"none": "No item works this line", "gone": "Its item is no longer on file",
                 "auto": "RemitWatch closed its item by itself", "expired": "Its item expired",
                 "done": "Its item is done", "cant_check": "Its item cannot be checked",
                 "listed": "Its item is on the lists now", "other": "Its item is not on a list"}


def _holding(fid: Any, item: tuple | None) -> str:
    if not fid:
        return HOLDING_WORDS["none"]
    if item is None:
        return HOLDING_WORDS["gone"]
    wk, st, auto = item
    if st == "resolved" and auto:
        return HOLDING_WORDS["auto"]
    if wk in ("expired", "done", "cant_check"):
        return HOLDING_WORDS[wk]
    if wk in LISTED and st in OPEN_STATUSES:
        return HOLDING_WORDS["listed"]
    return HOLDING_WORDS["other"]


def audit_rows(conn: sqlite3.Connection, part: list[list], *, show_phi: bool = False) -> list[dict]:
    """One page of a gap list for Results (results.list_rows, 'audit:gap:<row>'), in the shape of its other lists: the
    row's label, the payer group, the code, the month of service only, the dollars, the last day, how RemitWatch holds the
    line in words (its 'why'), and the finding id when RemitWatch's own item set it aside (it opens that item). A line no
    usual payment sizes says so with its charge (never '$0'). The bill is the claim id only when the names switch is on (a
    credit's: its EMA claim number; a month's payment fees have none); the key never leaves this function."""
    aid = _newest_audit_id(conn)
    keys = [str(e[0]) for e in part]
    got: dict[str, tuple] = {}
    have = set(_cols(conn, "selfcheck_audit_items"))
    sized = "COALESCE(sized, 1)" if "sized" in have else "1"
    charge = "charge_cents" if "charge_cents" in have else "NULL"
    if aid and keys:
        for i in range(0, len(keys), 500):
            chunk = keys[i:i + 500]
            for key, fid, cat, grp, month, deadline, sz, ch in conn.execute(
                    f"""SELECT key, finding_id, category, payer_group, service_month, deadline, {sized}, {charge}
                        FROM selfcheck_audit_items
                        WHERE audit_id = ? AND list = 'gap' AND key IN ({','.join('?' * len(chunk))})""", [aid] + chunk):
                got[key] = (fid, cat, grp, month, deadline, sz, ch)
    fids = sorted({v[0] for v in got.values() if v[0]})
    items: dict[str, tuple] = {}
    if fids and _has_table(conn, "findings"):
        cols = set(_cols(conn, "findings"))
        ws = "work_state" if "work_state" in cols else "NULL"
        auto = "auto_note" if "auto_note" in cols else "NULL"
        for i in range(0, len(fids), 500):
            chunk = fids[i:i + 500]
            for fid, wk, st, an in conn.execute(f"""SELECT finding_id, {ws}, status, {auto} FROM findings
                                                    WHERE finding_id IN ({','.join('?' * len(chunk))})""", chunk):
                items[fid] = (wk, st, an)
    out = []
    for e in part:
        key, cents = e[0], e[1]
        fid, cat, grp, month, deadline, sz, ch = got.get(str(key)) or (None, None, None, None, None, 1, None)
        k = str(key)
        own = k.startswith((CREDIT_KEY, FEE_KEY))          # a credit's EMA claim or a payer's month: no service parts
        bits = [] if own else k.split("|")
        item = items.get(fid) if fid else None
        words = _holding(fid, item)
        unsized = sz is not None and not int(sz)
        # a line no usual payment sizes has no dollars to say: its row leaves them blank (the CSV too) and names its charge
        row = {"finding_id": fid, "cents": None if unsized else int(cents or 0), "listed": item is not None, "gap": True,
               "label": ROWS[row_of(cat)]["label"], "signal": None, "payer_group": grp,
               "procedure_code": bits[2] if len(bits) > 2 else None, "service_date": month,
               "work_state": item[0] if item else None, "status": item[1] if item else None, "appeal_deadline": deadline,
               "state_basis": "", "first_flagged": None, "shortfall_cents": None, "expected_value_cents": None,
               "recovery_basis": None, "holding": words, "sized": not unsized, "charge_cents": ch,
               "events": ([{"rule": unsized_words(ch)}] if unsized else []) + [{"rule": words}]}
        if show_phi:
            if bits:
                row["claim_id"] = bits[0]
            elif k.startswith(CREDIT_KEY):
                row["claim_id"] = k[len(CREDIT_KEY):]       # the EMA claim number
        out.append(row)
    return out


# ------------------------------------------------------------------------------------------------ money on the table
def _num(v: Any) -> int:
    """A stored figure as an int (0 for anything else: a figure an older or damaged summary holds never raises)."""
    try:
        return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else 0
    except (TypeError, ValueError, OverflowError):
        return 0


def _dollars(cents: Any) -> str:
    """Whole dollars as the pages round them (half up, like the page's money()), so the words and the panel agree. An
    amount that is not zero but rounds to no dollar is said "under $1", never "$0" (the owner's decision 9: no amount is
    too small to say)."""
    c = _num(cents)
    if 0 < abs(c) < 50:
        return "under $1"
    return f"{'-' if c < 0 else ''}${(abs(c) + 50) // 100:,}"


def _parts_said(whole: Any, parts: list) -> list[int]:
    """Parts of a whole, in cents, as they are said so that they add up to the whole as it is said: each part's dollars
    rounded down, and the dollars the whole has beyond their sum given first to a part with money but no whole dollar,
    then to the parts with the largest remainders (so a whole of $180.80 said "$181" is never split into "$90" and "$90",
    and one of $91.20 is "$90" and "$1", never "$91" and "$1"). A part with money that took no dollar is under $1 (its
    cents capped below 50, so it is said "under $1", never a dollar the whole does not hold). Parts that do not add up to
    the whole, or a part below zero, are said as they are. static/results.js rsPartsSaid says the same."""
    w = _num(whole)
    cents = [_num(x) for x in parts]
    if w <= 0 or any(c < 0 for c in cents) or sum(cents) != w:
        return cents
    down = [c // 100 for c in cents]
    extra = (w + 50) // 100 - sum(down)
    order = sorted(range(len(cents)), key=lambda i: (not (cents[i] and not down[i]), -(cents[i] % 100), i))
    for i in order[:max(0, extra)]:
        down[i] += 1
    return [d * 100 if d else min(c, 49) for d, c in zip(down, cents)]


def _day_long(iso: Any) -> str:
    d = _d(iso)
    return f"{d:%b} {d.day}, {d.year}" if d else str(iso or "")


def _day_short(iso: Any) -> str:
    d = _d(iso)
    return f"{d:%b} {d.day}" if d else str(iso or "")


def _lines_word(n: int, verb_one: str = "", verb_many: str = "") -> str:
    return _n(n, "line") + ((" " + (verb_one if n == 1 else verb_many)) if verb_one else "")


def _no_usual(n: Any, charge: Any) -> str:
    """'N lines with no usual payment on file ($C charged)': lines no usual payment sizes, named with their charge."""
    return f"{_lines_word(_num(n))} with no usual payment on file ({_dollars(charge)} charged)"


def _figure(cents: Any, n: Any, unsized_n: Any = 0, unsized_charge: Any = 0, *, on_lines: bool = True) -> tuple[str, bool]:
    """A figure of money on lines in words, and whether its verb is plural. The lines no usual payment sizes are named
    with their charge, never said as "$0" (the owner's rule 1, spec risk 1): '$X on N lines' ('$X' with on_lines False),
    'U lines with no usual payment on file ($C charged)' when every line is one, and '$X on N lines and U lines with no
    usual payment on file ($C charged)' when some are."""
    n, un = _num(n), _num(unsized_n)
    sized = max(0, n - un)
    money = f"{_dollars(cents)} on {_lines_word(sized)}" if on_lines else _dollars(cents)
    if not un:
        return money, False
    if not sized:
        return _no_usual(un, unsized_charge), un > 1
    return f"{money} and {_no_usual(un, unsized_charge)}", True


def _state_figure(r: dict, state: str, *, on_lines: bool = True) -> tuple[str, bool]:
    """One state's figure (listed, held or gap) of a row or of the totals in words (_figure)."""
    return _figure(r.get(f"{state}_cents"), r.get(f"{state}_n"), r.get(f"{state}_unsized_n"),
                   r.get(f"{state}_unsized_charge_cents"), on_lines=on_lines)


def _past_words(p: dict) -> str:
    """Lines past their window in words: '$X on N lines ($R closed in the last 90 days)', the lines no usual payment
    sizes named with their charge ('all' when every one closed in those days, 'none' when none did)."""
    every, _m = _figure(p.get("cents"), p.get("n"), p.get("unsized_n"), p.get("unsized_charge_cents"))
    if not _num(p.get("recent_n")):
        recent = "none"
    elif all(_num(p.get(f"recent_{f}")) == _num(p.get(f)) for f in ("n", "cents", "unsized_n", "unsized_charge_cents")):
        recent = "all"
    else:
        recent = _figure(p.get("recent_cents"), p.get("recent_n"), p.get("recent_unsized_n"), p.get("recent_unsized_charge_cents"),
                         on_lines=False)[0]
    return f"{every} ({recent} closed in the last {PAST_RECENT_DAYS} days)"


def _late_words(n: Any, cents: Any, charge: Any, with_none: str) -> str:
    """What a timely-filing denial with no proof of a timely send would have been worth: about its usual payment, and the
    charge of the lines no usual payment sizes (never "$0")."""
    if not _num(cents):
        return f"no usual payment on file to size {'it' if _num(n) == 1 else 'them'}, {_dollars(charge)} charged"
    return f"about {_dollars(cents)} at the usual payment" + (f", and {_dollars(charge)} charged on {with_none}" if _num(charge) else "")


def _table_row(r: dict, stored: Any, la: dict | None = None) -> dict:
    """One row of the table for the pages: the row's own words and kind, and its stored figures (zeros for a row the
    stored summary does not have), with its shares as whole percents rounded down; its lines past their window and what
    its rules counted apart, and those in words ('notes'), with the account of the payments' own adjustments on the
    takebacks and the fees rows (so no dollar of it is silent)."""
    s = stored if isinstance(stored, dict) else {}
    la = la if isinstance(la, dict) else {}
    out = {"key": r["key"], "label": r["label"], "kind": r["kind"],
           "has_rule": bool(s.get("has_rule")) if "has_rule" in s else bool(r["audit"]) and not r.get("since")}
    for f in ("listed_n", "listed_cents", "listed_owner_n", "listed_owner_cents", "held_n", "held_cents", "gap_n", "gap_cents",
              "unsized_n", "unsized_charge_cents") + UNSIZED_FIGURES + NOTE_FIGURES:
        out[f] = _num(s.get(f))
    out["share_cents"] = _share(out["listed_cents"], out["listed_cents"] + out["gap_cents"])
    out["share_n"] = _share(out["listed_n"], out["listed_n"] + out["gap_n"])
    out["pct"], out["pct_n"] = _pct_down(out["share_cents"]), _pct_down(out["share_n"])
    b = s.get("blind") if isinstance(s.get("blind"), dict) else {}
    out["blind"] = {"feeds": list(r["feeds"]), "cents": _num(b.get("cents")), "since": b.get("since")}
    pw = la.get("past_window") if isinstance(la.get("past_window"), dict) else {}
    p = pw.get(r["key"]) if isinstance(pw.get(r["key"]), dict) else {}
    out["past"] = {f: _num(p.get(f)) for f in PAST_FIGURES}
    out["notes"] = _row_notes(r["key"], out, la.get("plb") if isinstance(la.get("plb"), dict) else {})
    return out


def _plb_other_words(plb: dict) -> str:
    """The payments' own adjustments that are neither a fee nor a takeback, with their dollars ('' when none): the claim
    adjustments (CS, 72: kept from or added to a payment), the interest (L6: paid below zero, taken back above it) and
    every other reason by its code. The owner's rule 1: a dollar of the account is said, never silent."""
    said = []
    adj, interest = _num(plb.get("adjustment_cents")), _num(plb.get("interest_cents"))
    if adj:
        said.append(f"{'kept' if adj > 0 else 'added'} {_dollars(abs(adj))} as claim adjustments (reasons CS and 72)")
    if interest:
        said.append(f"{'paid' if interest < 0 else 'took back'} {_dollars(abs(interest))} of interest (reason L6)")
    other = plb.get("other_by_reason") if isinstance(plb.get("other_by_reason"), dict) else {}
    if _num(plb.get("other_cents")) or other:
        parts = ", ".join(f"{'reason ' + code if PLB_CODE.match(str(code)) else 'a reason that could not be read'} {_dollars(c)}"
                          for code, c in sorted(other.items(), key=lambda kv: -abs(_num(kv[1])))[:6])
        said.append(f"made other adjustments of {_dollars(plb.get('other_cents'))}" + (f" ({parts})" if parts else ""))
    if not said:
        return ""
    return ("Beside fees and takebacks, the payers' adjustments of whole payments " + "; ".join(said)
            + ": said here so no dollar goes unseen.")


def _row_notes(key: str, r: dict, plb: dict) -> list[str]:
    """A row's own words for what its rules counted apart from its lines, never in its dollars."""
    out = []
    took, back = _num(plb.get("recouped_cents")), abs(_num(plb.get("returned_cents")))
    if key == "takebacks" and (took or back):
        said = " and ".join(x for x in (f"took back {_dollars(took)}" if took else "", f"paid back {_dollars(back)}" if back else "") if x)
        out.append(f"The payers' adjustments of whole payments {said}: counted here, not judged claim by claim.")
    if key in ("takebacks", "fees"):
        other = _plb_other_words(plb)
        if other:
            out.append(other)
    if r.get("part_paid_n"):
        out.append(f"{_lines_word(r['part_paid_n'])} part paid with no usual payment on file to judge what is left "
                   f"({_dollars(r['part_paid_charge_cents'])} charged): not counted.")
    if r.get("filed_late_n"):
        out.append(f"{_lines_word(r['filed_late_n'])} denied as filed late with no proof on file of a timely send "
                   f"({_late_words(r['filed_late_n'], r['filed_late_cents'], r['filed_late_charge_cents'], 'lines with none')}): "
                   "counted as lost, never on the table.")
    if r.get("paid_twice_n"):
        out.append(f"{_n(r['paid_twice_n'], 'service')} paid twice by one payer while EMA holds one payment "
                   f"({_dollars(r['paid_twice_cents'])}): a possible refund, not counted.")
    if r.get("nolines_n"):
        out.append(f"{_n(r['nolines_n'], 'bill')} paid on checks EMA posted with no lines in EMA to compare "
                   f"({_dollars(r['nolines_cents'])}): not checked line by line.")
    if r.get("bonus_n"):
        out.append(f"{_n(r['bonus_n'], 'check')} EMA never posted carried a payer's bonus paid outside any claim (procedure code "
                   f"BONUS, {_dollars(r['bonus_cents'])}): EMA does not post a bonus to a claim, so it is not money to post; "
                   "confirm the check was deposited.")
    if r.get("explained_n"):
        out.append(f"{_lines_word(r['explained_n'])} short in EMA that the payments' own claims explain "
                   f"({_dollars(r['explained_cents'])}: taken back since, the payer's newer word, a recoupment, posted under "
                   "another number, paid twice, the payment's fee, or a takeback EMA posted twice that the payer's own "
                   "credit gave back): not money to post.")
    if r.get("not_chased_n"):
        out.append(f"{_dollars(r['not_chased_cents'])} of G2211 or 99024 taken back on {_lines_word(r['not_chased_n'])}: RemitWatch "
                   "does not chase these codes' takebacks; not counted.")
    if r.get("voided_n"):
        out.append(f"{_lines_word(r['voided_n'])} written off on claims EMA shows as voided while the charge stays on the line "
                   f"({_late_words(r['voided_n'], r['voided_cents'], r['voided_charge_cents'], 'lines with none')}): no item lists "
                   "them. Check each claim in EMA: send it again if it was voided by mistake, or reverse its charge. Not counted.")
    if r.get("medicaid_second_n"):
        out.append(f"{_lines_word(r['medicaid_second_n'])} denied by Medicaid as the second payer, with no Medicaid rate on file "
                   f"for the code ({_dollars(r['medicaid_second_charge_cents'])} charged): Medicaid pays what the first payer left "
                   "only up to its own rate, so what it owes is not known. Check Medicaid's fee schedule. Not counted.")
    if r.get("to_patient_n"):
        out.append(f"{_dollars(r['to_patient_cents'])} taken back on {_lines_word(r['to_patient_n'])} that the payer's new answer "
                   "put on the patient (a deductible, a coinsurance or a copay): the patient's to pay, not counted.")
    if r.get("thin_rate_n"):
        out.append(f"{_lines_word(r['thin_rate_n'])} below a rate fewer than {SHORT_PAY_BACKED} of the payer's own lines show, "
                   f"or under {SHORT_PAY_SHARE:.0%} of them: up to {_dollars(r['thin_rate_cents'])} short. Too few lines prove "
                   f"that rate, so nothing proves {'it' if r['thin_rate_n'] == 1 else 'them'} short: not counted.")
    if r.get("no_facility_rate_n"):
        out.append(f"{_lines_word(r['no_facility_rate_n'])} in a facility setting whose payer has no facility rate of its own on "
                   f"file: up to {_dollars(r['no_facility_rate_cents'])} below its office rate, which a facility setting is "
                   f"not paid. Nothing proves {'it' if r['no_facility_rate_n'] == 1 else 'them'} short: not counted.")
    if r.get("moved_n"):
        out.append(f"{_dollars(r['moved_cents'])} on {_lines_word(r['moved_n'])}: EMA posted this money under the right check, "
                   "but to other lines or claims. Move the postings to the right lines in EMA; it is not money to recover "
                   "and is never counted in the money on the table.")
    p = r.get("past") or {}
    if p.get("n"):
        out.append(f"Past its window: {_past_words(p)}.")
    return out


def _table_totals(t: Any) -> dict:
    t = t if isinstance(t, dict) else {}
    out = {f: _num(t.get(f)) for f in ("on_table_n", "on_table_cents", "listed_n", "listed_cents", "gap_n", "gap_cents", "held_n",
                                       "held_cents", "listed_owner_n", "listed_owner_cents", "unsized_n", "unsized_charge_cents",
                                       "blind_cents") + UNSIZED_FIGURES + NOTE_FIGURES}
    pw = t.get("past_window") if isinstance(t.get("past_window"), dict) else {}
    out["past_window"] = {f: _num(pw.get(f)) for f in PAST_FIGURES}
    out["share_cents"] = _share(out["listed_cents"], out["on_table_cents"])
    out["share_n"] = _share(out["listed_n"], out["on_table_n"])
    out["pct"], out["pct_n"] = _pct_down(out["share_cents"]), _pct_down(out["share_n"])
    bk = t.get("by_kind") if isinstance(t.get("by_kind"), dict) else {}
    out["by_kind"] = {k: {f: _num((bk.get(k) or {}).get(f) if isinstance(bk.get(k), dict) else 0)
                          for f in ("listed_n", "gap_n", "listed_cents", "gap_cents", "on_table_cents")} for k in ON_TABLE_KINDS}
    bs = t.get("beside") if isinstance(t.get("beside"), dict) else {}
    out["beside"] = {"owed_back_cents": _num(bs.get("owed_back_cents")), "withheld_cents": _num(bs.get("withheld_cents")),
                     "moved_n": _num(bs.get("moved_n")), "moved_cents": _num(bs.get("moved_cents"))}
    return out


def _blind_words(blind: dict) -> str:
    parts = []
    srcs = blind.get("sources")
    for s in srcs if isinstance(srcs, list) else []:
        if not isinstance(s, dict):
            continue
        days = s.get("days")
        if s.get("source") == "835":
            parts.append(f"no remittance since {_day_long(s.get('since'))}" + (f" ({days} days)" if days is not None else ""))
        elif s.get("source") == "production":
            parts.append(f"EMA's Production report is {days} days old" if days is not None else "EMA's Production report is old")
        elif s.get("source") == "ar":
            parts.append(f"EMA's A/R report is {days} days old" if days is not None else "EMA's A/R report is old")
    return "; ".join(parts) or "a feed is behind"


# each money rule of the audit in words (its function's name less "_cov_"), for a rule that could not run
RULE_WORDS = {"denials": "denials", "auto_writeoffs": "EMA's automatic write-offs", "timely": "denials for timely filing",
              "unanswered": "claims never answered", "secondary": "second payers never billed", "short_pay": "short payments",
              "takebacks": "takebacks", "credits": "credits to refund or fix", "fees": "payment fees",
              "unposted": "payments EMA never posted"}
NOT_ON_FILE = "EMA's lines are not on file"


def _not_measured(notes: Any) -> list[str]:
    """What the audit could not measure, in words (its summary's 'notes': a rule that could not run, EMA's lines not on
    file): its money is left out of the figures, never counted as none. Only the notes' own fixed shapes are said. A rule
    that could not run is said on Today's line too (_table_words); EMA's reports missing are already on every page, in
    dollars, as what the app cannot check (blindness)."""
    out = []
    for n in notes if isinstance(notes, list) else []:
        s = str(n or "")
        if s.startswith(NOT_ON_FILE):
            out.append("Left out of these figures, never counted as none: EMA's lines are not on file, so EMA's automatic "
                       "write-offs, claims never answered, second payers and credits were not checked.")
            continue
        rule, sep, _rest = s.partition(": could not run")
        if sep and rule in RULE_WORDS:
            out.append(f"Left out of these figures, never counted as none: the self-audit's rule for {RULE_WORDS[rule]} could "
                       "not run. The diagnostic bundle on the Data tab says why.")
    return out


def audit_schedule_words(serverless: bool) -> str:
    """When the weekly self-audit runs on this host, in words (the email, the pages and the Data tab say the same): a
    server audits by itself in the first daily cycle of each ISO week, analysing or not (pipeline.run_cycle, audit_due);
    the Vercel site in the run after someone presses Run the analysis now (cloud.run_cloud_cycle's tidy run)."""
    return ("(on this site, in the run after someone presses Run the analysis now)" if serverless
            else "by itself, in the first daily cycle of each week")


def _table_words(latest: dict | None, la: dict | None, this_week: bool, serverless: bool) -> dict:
    """The words of money on the table, made here only (the pages and the email place them): the head, the lines under it,
    Today's one line and the email's section. A figure that holds lines no usual payment sizes names them with their
    charge (_figure), never as "$0"."""
    if not la:
        head = "Not measured yet: the weekly self-audit has not run."
        return {"head": head, "lines": [], "today": "Money on the table: not measured yet (the weekly self-audit has not run).",
                "email": [head]}
    if latest is None:          # an audit from before the money by kind: its figures have no rows
        head = "Not measured yet: the next weekly self-audit counts the money on the table by kind."
        return {"head": head, "lines": [], "email": [head],
                "today": "Money on the table: not measured yet (the next weekly self-audit counts it)."}
    tot, day = latest["totals"], latest.get("today")
    on_n, on_c = tot["on_table_n"], tot["on_table_cents"]
    on_un, on_uc = tot["unsized_n"], tot["unsized_charge_cents"]
    who = "the weekly self-audit" if latest.get("why") == "weekly" else "the self-audit"
    if on_n:
        fig, many = _figure(on_c, on_n, on_un, on_uc)
        found = f"Money on the table: {fig} still {'need' if many else 'needs'} work, by {who} of {_day_long(day)}"
    else:
        found = f"Money on the table: none found by {who} of {_day_long(day)}"
    found += f" (services from {_day_long(SERVICE_FROM)})."
    lines = []
    # the two parts said so they add up to the whole said (the exact cents are on the pages' hover)
    listed_c, gap_c = _parts_said(on_c, [tot["listed_cents"], tot["gap_cents"]])
    if on_n:
        pct = (f": {tot['pct']}% of the dollars, {tot['pct_n']}% of the lines" if tot["pct"] is not None
               else f": {tot['pct_n']}% of the lines" if tot["pct_n"] is not None else "")
        if not tot["listed_n"]:
            on_lists = "The lists hold none of it."
        elif not tot["listed_unsized_n"]:
            on_lists = f"The lists hold {_dollars(listed_c)} of it{pct}."
        else:
            on_lists = (f"Of it, the lists hold {_figure(listed_c, tot['listed_n'], tot['listed_unsized_n'], tot['listed_unsized_charge_cents'], on_lines=False)[0]}"
                        f"{pct}.")
        if tot["gap_n"]:
            fig, many = _figure(gap_c, tot["gap_n"], tot["gap_unsized_n"], tot["gap_unsized_charge_cents"])
            gap = f"{fig} {'have' if many else 'has'} no item."
        else:
            gap = "Every line of it has an item."
        lines.append(f"{on_lists} {gap}")
    if tot["listed_owner_n"]:
        # the owner's part, its lines no usual payment sizes named with their charge (never "$0", never left out)
        fig, many = _figure(tot["listed_owner_cents"], tot["listed_owner_n"], tot["listed_owner_unsized_n"],
                            tot["listed_owner_unsized_charge_cents"], on_lines=False)
        lines.append(f"Of what the lists hold, {fig} {'are' if many else 'is'} on the owner's line.")
    if tot["held_n"]:
        lines.append(f"A person decided {_state_figure(tot, 'held')[0]} (let go, accepted or marked paid): not counted above.")
    if tot["unsized_n"]:
        lines.append(f"{_lines_word(tot['unsized_n'], 'has', 'have')} no usual payment on file to size "
                     f"{'it' if tot['unsized_n'] == 1 else 'them'} ({_dollars(tot['unsized_charge_cents'])} charged): counted in "
                     "the lines, not in the dollars.")
    if tot["unchecked_n"]:
        lines.append(f"{_n(tot['unchecked_n'], 'remittance payment')} ({_dollars(tot['unchecked_cents'])}) could not be checked "
                     "against EMA's postings: too recent, or outside the span EMA's Production report covers. Not counted above.")
    # what the rules counted apart from the lines (each row says its own part): never in the dollars above
    if tot["part_paid_n"]:
        lines.append(f"{_lines_word(tot['part_paid_n'], 'was', 'were')} part paid with no usual payment on file to judge what is "
                     f"left ({_dollars(tot['part_paid_charge_cents'])} charged): not counted above.")
    if tot["filed_late_n"]:
        about = _late_words(tot["filed_late_n"], tot["filed_late_cents"], tot["filed_late_charge_cents"],
                            "lines with no usual payment")
        lines.append(f"{_lines_word(tot['filed_late_n'], 'was', 'were')} denied as filed late with no proof on file of a timely "
                     f"send ({about}): counted as lost, never on the table.")
    if tot["paid_twice_n"]:
        lines.append(f"{_n(tot['paid_twice_n'], 'service')} {'looks' if tot['paid_twice_n'] == 1 else 'look'} paid twice by one "
                     "payer while EMA holds one payment "
                     f"({_dollars(tot['paid_twice_cents'])}): a possible refund, not counted above.")
    if tot["explained_n"]:
        lines.append(f"{_lines_word(tot['explained_n'], 'is', 'are')} short in EMA by money the payments' own claims explain "
                     f"({_dollars(tot['explained_cents'])}: taken back since, the payer's newer word, a recoupment, posted "
                     "under another number, paid twice, the payment's fee, or a takeback EMA posted twice that the payer's "
                     "own credit gave back): not money to post, not counted above.")
    if tot["bonus_n"]:
        lines.append(f"{_n(tot['bonus_n'], 'check')} EMA never posted carried a payer's bonus paid outside any claim (procedure "
                     f"code BONUS, {_dollars(tot['bonus_cents'])}): EMA does not post a bonus to a claim, so it is not money "
                     "to post, not counted above. Confirm the check was deposited.")
    if tot["nolines_n"]:
        one = tot["nolines_n"] == 1
        lines.append(f"{_n(tot['nolines_n'], 'bill')} paid on checks EMA posted {'has' if one else 'have'} no lines in EMA to "
                     f"compare {'it' if one else 'them'} with "
                     f"({_dollars(tot['nolines_cents'])}): not checked line by line.")
    pw = tot.get("past_window") or {}
    if pw.get("n"):
        lines.append(f"Past its window by RemitWatch's window rules: {_past_words(pw)}. Never on the table; the Data tab lists "
                     "the lines of the last 90 days.")
    other = _plb_other_words(latest.get("plb") or {})
    if other:
        lines.append(other)
    blind = latest.get("blind") or {}
    if _num(blind.get("cents")):
        # the last blindness reading's (a run by hand days later reads it as it stood): its day is said with it
        read_on = f" (as read on {_day_long(blind.get('at'))})" if _d(blind.get("at")) else ""
        lines.append(f"RemitWatch cannot check {_dollars(blind.get('cents'))}{read_on}: {_blind_words(blind)}. The figure "
                     "leaves it out.")
    if (latest.get("safe_mode") or {}).get("on"):
        lines.append("Safe mode was on when this ran: the lists were the ones kept from before the last run.")
    unmeasured = _not_measured(la.get("notes"))
    lines += unmeasured
    broken = [x for x in unmeasured if "could not run" in x]
    bs = tot["beside"]
    # only the kinds that hold money are named (a kind with none is never said as "$0")
    beside = [f"{_dollars(bs[k])} of {what}" for k, what in (("owed_back_cents", "credits to refund or fix"),
                                                            ("withheld_cents", "payment fees withheld")) if bs[k]]
    if bs.get("moved_cents"):
        beside.append(f"{_dollars(bs['moved_cents'])} posted by EMA to other lines of the same check (a posting to move in "
                      "EMA, not money to recover)")
    if beside:
        lines.append(f"Not counted as money on the table: {' and '.join(beside)}.")
    by_kind = []
    for r in latest["rows"]:
        if r["kind"] in ON_TABLE_KINDS and (r["listed_n"] or r["gap_n"] or r["held_n"]):
            # beside a line no usual payment sizes the share of the dollars is not the share of the money: both are said
            if not (r["listed_unsized_n"] or r["gap_unsized_n"]):
                share = f", {r['pct']}% on the lists" if r["pct"] is not None else ""
            elif r["pct"] is not None:
                share = f", {r['pct']}% of the dollars ({r['pct_n']}% of the lines) on the lists"
            else:
                share = f", {r['pct_n']}% of the lines on the lists" if r["pct_n"] is not None else ""
            held = f"; a person decided {_state_figure(r, 'held', on_lines=False)[0]}" if r["held_n"] else ""
            # the two parts said so they add up to the row's money said whole, as the Results panel's cells say them
            r_listed, r_gap = _parts_said(r["listed_cents"] + r["gap_cents"], [r["listed_cents"], r["gap_cents"]])
            listed = (f"{_figure(r_listed, r['listed_n'], r['listed_unsized_n'], r['listed_unsized_charge_cents'], on_lines=False)[0]} "
                      "on the lists") if r["listed_n"] else "none on the lists"
            gap = (f"{_figure(r_gap, r['gap_n'], r['gap_unsized_n'], r['gap_unsized_charge_cents'], on_lines=False)[0]} "
                   "with no item") if r["gap_n"] else "none without an item"
            by_kind.append(f"- {r['label']}: {listed}, {gap}{share}{held}")
    if this_week:
        head = found
        if on_n and not tot["listed_n"]:
            today = (f"Money on the table: {_figure(on_c, on_n, on_un, on_uc, on_lines=False)[0]} by the self-audit of "
                     f"{_day_short(day)}; none of it has an item yet.")
        elif on_n:
            # beside a line no usual payment sizes the share of the dollars is not the share of the money: both are said
            if not tot["unsized_n"]:
                share = f": the lists hold {tot['pct']}% of it" if tot["pct"] is not None else ""
            elif tot["pct"] is not None:
                share = f": the lists hold {tot['pct']}% of the dollars ({tot['pct_n']}% of the lines)"
            else:
                share = f": the lists hold {tot['pct_n']}% of the lines" if tot["pct_n"] is not None else ""
            if tot["gap_n"]:
                fig, many = _figure(gap_c, tot["gap_n"], tot["gap_unsized_n"], tot["gap_unsized_charge_cents"], on_lines=False)
                gap = f"{fig} {'have' if many else 'has'} no item yet."
            else:
                gap = "every line of it has an item."
            today = (f"Money on the table: {_figure(on_c, on_n, on_un, on_uc, on_lines=False)[0]} by the self-audit of "
                     f"{_day_short(day)}{share}; {gap}")
        else:
            today = f"Money on the table: none found by the self-audit of {_day_short(day)}."
        if broken:
            today += " Part of it could not be checked: Results says which."
    else:
        # the week the audit counts is the ISO week (audit_due): a server audits in its first cycle of each week, this site
        # in the run after the week's first press
        how = audit_schedule_words(serverless)
        last = _figure(on_c, on_n, on_un, on_uc, on_lines=False)[0] if on_n else "nothing"
        head = (f"Not measured this week. The self-audit runs once a week {how}. The last one, of {_day_long(day)}, found "
                f"{last} on the table.")
        today = f"Money on the table: not measured this week (the last self-audit, of {_day_short(day)}, found {last})."
    return {"head": head, "lines": lines, "today": today, "email": [head] + lines + by_kind}


def money_table(conn: sqlite3.Connection, today: Any = None) -> dict:
    """Money on the table, the one reader every page, the email and the lists use (meta only, so the dashboard's copy shows
    what the store holds): {'measured' (an audit with the money by kind), 'this_week' (that audit is of today's ISO week),
    'week', 'today', 'latest' {today, at, why, week, audit_id, safe_mode, blind, totals, rows (one per CATEGORY_ROWS row, in
    its order, with its key, label, kind and has_rule)} or None, 'weeks' (the 26 ISO weeks ending with today's: each the
    stored entry with measured True, or {week, measured: False}), 'words' {head, lines, today, email}}. Percentages are
    whole and rounded down (99.6% never reads 100%). An older or damaged meta never raises: what cannot be read is left out."""
    t = today_of(today)
    au = meta_get(conn, K_AUDIT, {})
    au = au if isinstance(au, dict) else {}
    la = au.get("latest") if isinstance(au.get("latest"), dict) else None
    measured = bool(la and isinstance(la.get("rows"), dict) and isinstance(la.get("totals"), dict))
    week = _week_of(t)
    latest = None
    if measured:
        lt = str(la.get("today") or "")[:10]
        plb = la.get("plb") if isinstance(la.get("plb"), dict) else {}
        latest = {"today": lt, "at": la.get("at"), "why": la.get("why"), "week": _week_of(lt), "audit_id": la.get("audit_id"),
                  "safe_mode": _safe_summary(la.get("safe_mode")) if isinstance(la.get("safe_mode"), dict) else {"on": False, "since": None},
                  "blind": la.get("blind") if isinstance(la.get("blind"), dict) else {"cents": 0, "at": None, "sources": []},
                  "totals": _table_totals(la.get("totals")),
                  "rows": [_table_row(r, la["rows"].get(r["key"]), la) for r in CATEGORY_ROWS],
                  "audit_version": la.get("audit_version"),
                  "plb": {**{f"{b}_cents": _num(plb.get(f"{b}_cents")) for b in PLB_BUCKETS},
                          "other_by_reason": {str(k): _num(v) for k, v in (plb.get("other_by_reason") or {}).items()}
                          if isinstance(plb.get("other_by_reason"), dict) else {},
                          "total_cents": _num(plb.get("total_cents")), "n": _num(plb.get("n"))}}
    this_week = bool(latest and latest["week"] and latest["week"] == week)
    stored: dict[str, dict] = {}
    for w in au.get("weeks") if isinstance(au.get("weeks"), list) else []:
        if not isinstance(w, dict):
            continue
        wk = w.get("week") if isinstance(w.get("week"), str) and w.get("week") else _week_of(w.get("today"))
        if not wk:
            continue
        old = stored.get(wk)       # an older build's meta could hold two audits of one week: the newest stands
        if old is None or (str(w.get("today") or ""), str(w.get("at") or "")) >= (str(old.get("today") or ""), str(old.get("at") or "")):
            stored[wk] = w
    cells = []
    for wk in _last_weeks(t):
        w = stored.get(wk)
        if w is None:
            cells.append({"week": wk, "measured": False})
            continue
        cell = dict(w, week=wk, measured=True)
        cell["pct"], cell["pct_n"] = _pct_down(w.get("share_cents")), _pct_down(w.get("share_n"))
        cells.append(cell)
    from .runtime import serverless
    return {"measured": measured, "this_week": this_week, "week": week, "today": t, "latest": latest, "weeks": cells,
            "words": _table_words(latest, la, this_week, serverless())}


# =====================================================================================================================
# 5. Pattern watch
# =====================================================================================================================
def _asof(conn: sqlite3.Connection, today: str) -> str:
    if _has_table(conn, "transactions"):
        r = conn.execute("SELECT MAX(payment_date) FROM transactions WHERE COALESCE(superseded, 0) = 0").fetchone()
        if r and r[0]:
            return str(r[0])[:10]
    return today


def _poisson_sf(k: int, lam: float) -> float:
    if k <= 0:
        return 1.0
    if lam <= 0:
        return 0.0
    if lam > 400:
        return 0.5 * math.erfc(((k - 0.5 - lam) / math.sqrt(lam)) / math.sqrt(2))
    term = math.exp(-lam)
    cdf = term
    for i in range(1, k):
        term *= lam / i
        cdf += term
    return max(0.0, 1.0 - cdf)


COVERING_KINDS = ("RAMP", "RISING", "NEW_BEHAVIOR", "RESUMED", "NEW_REASON_CODE")
KNOWN_RATIOS = (0.85, 0.5, 0.75)        # the non-physician rate, and the multiple-procedure cuts: never a clinician's own rate


def pattern_watch(conn: sqlite3.Connection, *, today: Any = None, asof: Any = None, active: dict | None = None,
                  save: bool = True) -> list[dict]:
    """The rule-based pattern alerts (alert dicts as alerts.AlertEngine raises them: kind, severity, title, detail,
    payer_group, key, n, cents). The last 30 days against the 90 before them, from the newest remittance's date."""
    t = today_of(today)
    a = str(asof)[:10] if asof else _asof(conn, t)
    out: list[dict] = []
    covered = set()
    for v in (active or {}).values():
        if v.get("kind") in COVERING_KINDS:
            covered.add(v.get("payer_group"))
    for fn in (_pw_denials, _pw_credentialing, _pw_below_group, _pw_batch):
        try:
            out.extend(fn(conn, a, covered))
        except sqlite3.Error as exc:
            out.append({"kind": "PATTERN_ERROR", "severity": "info", "title": f"A pattern rule could not run ({type(exc).__name__})",
                        "detail": {"rule": fn.__name__}, "payer_group": None, "key": ("PATTERN_ERROR", fn.__name__), "n": 0, "cents": 0})
    if save:
        meta_set(conn, K_PATTERNS, {"at": now_of(), "asof": a, "alerts": [{k: x[k] for k in ("kind", "severity", "title", "payer_group", "n", "cents")}
                                                                         for x in out][:60]})
    return out


def _pw_denials(conn: sqlite3.Connection, asof: str, covered: set) -> list[dict]:
    """A new or rising denial at payer group x code x modifier x reason x remark grain, from the items (denials and
    bundling, not let go): at least 5 in the last 30 days and none in the 90 before (new), or at least twice the earlier
    daily rate with p < 0.01 (rising). Skipped where an existing payer-level alert covers the payer."""
    cols = set(_cols(conn, "findings"))
    if "payment_date" not in cols:
        return []
    r0, b0 = _add(asof, -30), _add(asof, -120)
    rarc = "rarc" if "rarc" in cols else "NULL"
    billed = "billed_code" if "billed_code" in cols else "procedure_code"
    recent, base, cents, ids = Counter(), Counter(), Counter(), defaultdict(list)
    for fid, grp, code, mods, carc, rc, pd, sc in conn.execute(
            f"""SELECT finding_id, payer_group, COALESCE({billed}, procedure_code), modifiers, carc, {rarc}, payment_date,
                       COALESCE(shortfall_cents, 0) FROM findings
                WHERE COALESCE(stale, 0) = 0 AND status <> 'dismissed' AND category IN ('denial', 'bundling')
                  AND payment_date > ? AND payment_date <= ? AND payer_group IS NOT NULL AND carc IS NOT NULL""", (b0, asof)):
        k = (grp, code or "", str(mods or "").split(",")[0].strip(), str(carc), str(rc or "").split(",")[0].strip())
        if pd > r0:
            recent[k] += 1
            cents[k] += max(sc, 0)
            ids[k].append(fid)
        else:
            base[k] += 1
    out = []
    for k, n in recent.items():
        if n < 5 or k[0] in covered:
            continue
        b = base.get(k, 0)
        grp, code, mod, carc, rc = k
        what = f"{code or 'whole claims'}{'-' + mod if mod else ''}, reason {carc}{' / ' + rc if rc else ''}"
        if b == 0:
            kind, title = "DENIAL_PATTERN", f"{grp} began denying {what}: {n} in the last 30 days ({usd0(cents[k])}), none in the 90 before"
        else:
            lam = b / 90 * 30
            p = _poisson_sf(n, lam)
            if not (n >= 2 * lam and p < 0.01):
                continue
            kind, title = "DENIAL_PATTERN", f"{grp} is denying {what} more often: {n} in the last 30 days against about {lam:.1f} before ({usd0(cents[k])})"
        out.append({"kind": kind, "severity": "high" if cents[k] >= 250000 or n >= 15 else "medium", "title": title,
                    "detail": {"pattern": list(k), "recent": n, "before": b, "items": ids[k][:EXAMPLES], "window": [r0, asof]},
                    "payer_group": grp, "key": ("DENIAL_PATTERN",) + k, "n": n, "cents": cents[k]})
    return out


def pattern_breakdown(conn: sqlite3.Connection, payer_group: str, *, asof: Any = None, limit: int = 8) -> list[dict]:
    """For an existing RAMP or RISING alert on a payer: which code x modifier x reason drives it (the last 30 days), so the
    alert can be extended rather than duplicated."""
    a = str(asof)[:10] if asof else _asof(conn, today_of())
    cols = set(_cols(conn, "findings"))
    billed = "billed_code" if "billed_code" in cols else "procedure_code"
    rows = conn.execute(f"""SELECT COALESCE({billed}, procedure_code), carc, COUNT(*), COALESCE(SUM(shortfall_cents), 0) FROM findings
                            WHERE COALESCE(stale, 0) = 0 AND payer_group = ? AND category IN ('denial','bundling','downcoding','underpayment')
                              AND payment_date > ? AND payment_date <= ? GROUP BY 1, 2 ORDER BY 3 DESC LIMIT ?""",
                        (payer_group, _add(a, -30), a, limit)).fetchall()
    return [{"code": c, "reason": r, "n": n, "cents": cents} for c, r, n, cents in rows]


def _provider_names(conn: sqlite3.Connection) -> dict:
    if not _has_table(conn, "providers"):
        return {}
    return {npi: name for npi, name in conn.execute("SELECT npi, name FROM providers")}


def _pw_credentialing(conn: sqlite3.Connection, asof: str, covered: set) -> list[dict]:
    """A new clinician (first remittance line within 180 days) whose claims a payer denies for credentialing or enrollment:
    at least 3 lines in the last 30 days with an enrollment reason or remark."""
    if not (_has_table(conn, "lines") and _has_table(conn, "adjustments")):
        return []
    r0 = _add(asof, -30)
    first = {npi: d for npi, d in conn.execute("""SELECT rendering_provider_npi, MIN(payment_date) FROM lines
                                                   WHERE rendering_provider_npi IS NOT NULL GROUP BY 1""")}
    new = {npi for npi, d in first.items() if d and d >= (_add(asof, -180) or "")}
    if not new:
        return []
    # the claims a payer denied for enrollment or credentialing: one pass over the reasons and remarks (indexed temp tables,
    # so the compact store, which keeps no index on them, is not rescanned line by line)
    conn.execute("DROP TABLE IF EXISTS temp.sc_cred")
    conn.execute("CREATE TEMP TABLE sc_cred (claim_key TEXT PRIMARY KEY)")
    conn.execute(f"""INSERT OR IGNORE INTO temp.sc_cred SELECT claim_key FROM adjustments WHERE claim_key IS NOT NULL
                     AND reason_code IN ({','.join('?' * len(PROVIDER_CARCS))})""", sorted(PROVIDER_CARCS))
    if _has_table(conn, "remarks"):
        conn.execute(f"""INSERT OR IGNORE INTO temp.sc_cred SELECT claim_key FROM remarks WHERE claim_key IS NOT NULL
                         AND code IN ({','.join('?' * len(PROVIDER_RARCS))})""", sorted(PROVIDER_RARCS))
    hits: dict[tuple, list] = defaultdict(list)
    for npi, name, cfi, charge, lk in conn.execute(
            """SELECT l.rendering_provider_npi, l.payer_name, c.claim_filing_indicator, COALESCE(l.charge_cents, 0), l.line_key
               FROM temp.sc_cred d JOIN claims c ON c.claim_key = d.claim_key JOIN lines l ON l.claim_key = c.claim_key
               WHERE l.payment_date > ? AND l.payment_date <= ? AND COALESCE(l.paid_cents, 0) = 0""", (r0, asof)):
        if npi in new:
            hits[(npi, _group_kind(name, cfi)[0])].append((charge, lk))
    conn.execute("DROP TABLE IF EXISTS temp.sc_cred")
    names = _provider_names(conn)
    out = []
    for (npi, grp), rows in hits.items():
        if len(rows) < 3:
            continue
        cents = sum(c for c, _l in rows)
        who = names.get(npi) or "a new clinician"
        fids = _finding_ids_for_lines(conn, [lk for _c, lk in rows])
        out.append({"kind": "CREDENTIALING", "severity": "high", "payer_group": grp, "n": len(rows), "cents": cents,
                    "title": f"{grp} is denying {who}'s claims for enrollment or credentialing: {len(rows)} lines in 30 days "
                             f"({usd0(cents)} billed). Check the clinician's enrollment with this payer.",
                    "detail": {"npi": npi, "first_line": first.get(npi), "lines": len(rows), "items": fids[:EXAMPLES]},
                    "key": ("CREDENTIALING", npi, grp)})
    return out


def _finding_ids_for_lines(conn: sqlite3.Connection, line_keys: list[str]) -> list[str]:
    out = []
    for i in range(0, len(line_keys), 500):
        part = line_keys[i:i + 500]
        out += [r[0] for r in conn.execute(f"SELECT finding_id FROM findings WHERE line_key IN ({','.join('?' * len(part))})", part)]
    return out


def _pw_below_group(conn: sqlite3.Connection, asof: str, covered: set) -> list[dict]:
    """A clinician paid below the practice's own rate for the same code and payer: over the last 90 days, the clinician's
    usual allowed amount for a one-unit code is at least 5% (and $2) below the most frequent amount the payer allowed
    the other clinicians of the same tier, with 5 lines of theirs and 10 of the others'."""
    if not _has_table(conn, "lines"):
        return []
    tiers = {npi: tier for npi, tier in conn.execute("SELECT npi, tier FROM provider_tiers")} if _has_table(conn, "provider_tiers") else {}
    by: dict[tuple, Counter] = defaultdict(Counter)
    for npi, name, cfi, code, allowed in conn.execute(
            """SELECT l.rendering_provider_npi, l.payer_name, c.claim_filing_indicator, l.procedure_code, l.allowed_cents
               FROM lines l JOIN claims c ON c.claim_key = l.claim_key
               WHERE l.payment_date > ? AND l.payment_date <= ? AND l.claim_status_code IN ('1','19')
                 AND COALESCE(l.paid_cents, 0) > 0 AND COALESCE(l.paid_units, 1) = 1 AND l.rendering_provider_npi IS NOT NULL
                 AND COALESCE(l.allowed_cents, 0) > 0 AND (l.modifiers IS NULL OR l.modifiers IN ('', '[]'))""",
            (_add(asof, -90), asof)):
        by[(_group_kind(name, cfi)[0], code, tiers.get(npi) or "unknown", npi)][allowed] += 1
    pools: dict[tuple, Counter] = defaultdict(Counter)
    for (grp, code, tier, npi), cnt in by.items():
        pools[(grp, code, tier)].update(cnt)
    names = _provider_names(conn)
    try:
        from .codes import MPPR_CODES as mppr
    except ImportError:
        mppr = frozenset()
    out = []
    for (grp, code, tier, npi), cnt in by.items():
        n = sum(cnt.values())
        if n < 5:
            continue
        others = pools[(grp, code, tier)] - cnt
        n_o = sum(others.values())
        if n_o < 10:
            continue
        mode_o = others.most_common(1)[0][0]
        mine = _pct(sorted(a for a, k in cnt.items() for _ in range(k)), 50)
        if mine is None or mine >= mode_o * 0.95 or mode_o - mine < 200:
            continue
        ratio = mine / mode_o if mode_o else 1.0
        if code in mppr or any(abs(ratio - r) <= 0.015 for r in KNOWN_RATIOS):
            continue                    # a multiple-procedure cut or the non-physician rate, not this clinician's own rate
        cents = (mode_o - mine) * n
        who = names.get(npi) or "one clinician"
        out.append({"kind": "CLINICIAN_BELOW_GROUP", "severity": "medium", "payer_group": grp, "n": n, "cents": cents,
                    "title": f"{grp} pays {who} {usd(mine)} for {code}, below the {usd(mode_o)} it pays the practice's other "
                             f"clinicians ({n} lines in 90 days, about {usd0(cents)} short). Check the clinician's enrollment and fee schedule.",
                    "detail": {"npi": npi, "code": code, "tier": tier, "clinician_cents": mine, "others_cents": mode_o, "lines": n,
                               "others_lines": n_o}, "key": ("CLINICIAN_BELOW_GROUP", npi, grp, code)})
    return out


def _pw_batch(conn: sqlite3.Connection, asof: str, covered: set) -> list[dict]:
    """A payer that reprocessed and paid a batch of identical denials (payer group x code x reason) in the last 30 days, at
    least 3 closed by a later payment, while at least 2 of the same pattern are still Work now: the rest of the batch is
    one call to the payer (unit B's rule makes it one item; this raises the alert)."""
    cols = set(_cols(conn, "findings"))
    if not {"auto_note", "work_state"} <= cols:
        return []
    r0 = _add(asof, -30)
    paid = defaultdict(list)
    for fid, grp, code, carc, ev in conn.execute("""SELECT finding_id, payer_group, procedure_code, carc, evidence FROM findings
                                                     WHERE status = 'resolved' AND auto_note IS NOT NULL AND COALESCE(stale, 0) = 0
                                                       AND category IN ('denial','bundling') AND carc IS NOT NULL"""):
        pl = _ev(ev).get("paid_later") or {}
        when = str(pl.get("payment_date") or "")[:10] if isinstance(pl, dict) else ""
        if when and r0 < when <= asof:
            paid[(grp, code, str(carc))].append(fid)
    out = []
    for k, closed in paid.items():
        if len(closed) < 3:
            continue
        open_ = conn.execute("""SELECT finding_id, COALESCE(shortfall_cents, 0) FROM findings WHERE COALESCE(stale, 0) = 0
                                AND work_state = 'work_now' AND status = 'open' AND payer_group = ? AND procedure_code = ? AND carc = ?""",
                             k).fetchall()
        if len(open_) < 2:
            continue
        cents = sum(c for _f, c in open_)
        grp, code, carc = k
        out.append({"kind": "BATCH_REPROCESSED", "severity": "medium", "payer_group": grp, "n": len(open_), "cents": cents,
                    "title": f"{grp} reprocessed and paid {len(closed)} denials of {code} (reason {carc}) in 30 days; {len(open_)} like them "
                             f"({usd0(cents)}) are still to work: ask {grp} to reprocess the rest as one batch.",
                    "detail": {"paid": closed[:EXAMPLES], "open": [f for f, _c in open_][:EXAMPLES], "pattern": list(k)},
                    "key": ("BATCH_REPROCESSED",) + k})
    return out


# =====================================================================================================================
# The alerts G raises (alerts.AlertEngine raises them, as it does ema_checks.alert_candidates)
# =====================================================================================================================
def _mail_token(v: Any) -> str | None:
    """The audit that last found lines its week's alert had not named ('mail_gaps', 'mail_wasted' of the summary): when
    it changes, the week's alert is mailed again (alerts.AlertEngine.run). None for an older or damaged summary."""
    return v if isinstance(v, str) and v else None


def alert_candidates(conn: sqlite3.Connection, *, today: Any = None, active: dict | None = None) -> list[dict]:
    """SAFE_MODE (a run held), CHECK_FAILED (a critical check red without a hold), NEAR_LIMIT (nothing more to shed),
    AUDIT_GAPS and WASTED_WORK (the weekly self-audit), TRACK_RECORD (a closure rule reopened too often), GIVEN_UP_RISING
    (money given up without a decision rose this week), and the pattern alerts. Each names its numbers and the items."""
    t = today_of(today)
    out: list[dict] = []
    safe = meta_get(conn, K_SAFE, {}) or {}
    if safe.get("on"):
        n = sum(int(c.get("n") or 0) for c in safe.get("checks") or [])
        out.append({"kind": "SAFE_MODE", "severity": "high", "payer_group": None, "key": ("SAFE_MODE",), "n": n,
                    "cents": sum(int(c.get("cents") or 0) for c in safe.get("checks") or []),
                    "title": "RemitWatch is in safe mode: it kept the worklist from before its last run and held that run's "
                             "automatic closures. " + "; ".join(f"{c['title']}: {c['n']} items" for c in safe.get("checks") or [])
                             + ". Open the Data tab and download the diagnostic bundle.",
                    "detail": {"checks": safe.get("checks"), "since": safe.get("since"), "runs_held": safe.get("runs_held")}})
    last = meta_get(conn, K_LAST, {}) or {}
    for c in last.get("checks") or []:
        if c.get("severity") != "critical":
            continue
        if c.get("status") == "error":
            # a check that cannot run is a guard that is off: said every run until it runs again (never a hold: a check that
            # crashes every run would freeze the worklist for good)
            out.append({"kind": "CHECK_FAILED", "severity": "high", "payer_group": None, "key": ("CHECK_FAILED", c["id"]),
                        "n": None, "cents": None,
                        "title": f"Self-check: the check '{_title_in(c['title'])}' could not run "
                                 f"({(c.get('info') or {}).get('error') or 'an error'}). The guard it gives is off until it runs again: "
                                 "download the diagnostic bundle from the Data tab for the maintainer.",
                        "detail": {"check": c["id"], "info": c.get("info")}})
        elif c.get("status") == "fail" and not safe.get("on"):
            out.append({"kind": "CHECK_FAILED", "severity": "high" if c["id"] in ("money_conservation", "ledger_store", "closure_proof",
                                                                                 "vanished", "posted_money") else "medium",
                        "payer_group": None, "key": ("CHECK_FAILED", c["id"]), "n": c.get("n"), "cents": c.get("cents"),
                        "title": f"Self-check: the check '{_title_in(c['title'])}' failed for {_n(int(c.get('n') or 0), 'item')} "
                                 f"({usd0(c.get('cents'))}). "
                                 f"{c.get('what_to_check') or ''}",
                        "detail": {"check": c["id"], "examples": c.get("examples"), "info": c.get("info")}})
    ceil = ceiling_warning(conn)
    if ceil:
        out.append({"kind": "NEAR_CEILING", "severity": ceil["severity"], "payer_group": None, "key": ("NEAR_CEILING",),
                    "n": ceil["n"], "cents": ceil["cents"], "title": ceil["title"],
                    "detail": {k: ceil[k] for k in ("image_mb", "ceiling_mb", "share")}})
    reg = regulation(conn)
    if reg["level"] >= len(LEVELS) - 1:
        p = reg.get("pressure") or {}
        out.append({"kind": "NEAR_LIMIT", "severity": "high", "payer_group": None, "key": ("NEAR_LIMIT",), "n": None, "cents": None,
                    "title": f"RemitWatch is near its limits: {p.get('text') or 'its last runs passed 80% of a budget'}. Nothing was lost. "
                             f"What it did: {' '.join(reg['actions'][:3])}",
                    "detail": {"pressure": p, "actions": reg["actions"], "since": reg.get("since")}})
    au = _audit_latest(conn)
    if au.get("alert") is True:
        # keyed by the audit's ISO week: a rerun in the same week (by hand, on demand) keeps the week's alert, and mails it
        # again only when it names new lines the mailed one did not (alerts.AlertEngine.run, by the alert's 'mail' figure)
        wk = au.get("week") if isinstance(au.get("week"), str) else str(au.get("audit_id") or "")
        thresholds = au.get("thresholds") if isinstance(au.get("thresholds"), dict) else {}
        if _num(au.get("new_big_gaps")) > 0:
            out.append({"kind": "AUDIT_GAPS", "severity": "high", "payer_group": None, "key": ("AUDIT_GAPS", wk),
                        # every new gap of any kind (an audit before the kinds counted money lines only: the same), and the
                        # dollars of money to recover; the title gives each kind its own dollars
                        "n": _num(au.get("new_big_gaps")), "cents": _num(au.get("new_gaps_cents")),
                        "title": f"The weekly self-audit found {_new_gap_words(au)}.{_new_rules_sentence(au)}{_share_sentence(au)} "
                                 "The Data tab lists them.",
                        "detail": {"by_category": au.get("gaps_by_category"), "audit_id": au.get("audit_id"),
                                   "by_kind": au.get("new_gaps_by_kind"), "mail": _mail_token(au.get("mail_gaps"))}})
        if _num(au.get("new_wasted_n")) > _num(thresholds.get("wasted_items", AUDIT_WASTED_ALERT)):
            out.append({"kind": "WASTED_WORK", "severity": "medium", "payer_group": None, "key": ("WASTED_WORK", wk),
                        "n": _num(au.get("new_wasted_n")), "cents": None,
                        "title": f"The weekly self-audit found {_n(_num(au.get('new_wasted_n')), 'new item')} listed Work now that look "
                                 "settled already (paid, worked or duplicate): check them before working them.",
                        "detail": {"by_reason": au.get("wasted_by_reason"), "audit_id": au.get("audit_id"),
                                   "mail": _mail_token(au.get("mail_wasted"))}})
    tr = meta_get(conn, K_TRACK, {}) or {}
    for rule, v in (tr.get("by_rule") or {}).items():
        if (v.get("closures") or 0) >= 20 and (v.get("rate") or 0) > TRACK_ALERT_SHARE:
            out.append({"kind": "TRACK_RECORD", "severity": "medium", "payer_group": None, "key": ("TRACK_RECORD", rule),
                        "n": v.get("reopened"), "cents": None,
                        "title": f"Closures by the rule {rule} were reopened {v.get('reopened')} times out of {v.get('closures')} "
                                 f"({v['rate']:.0%}): the payments it closes on are being taken back.",
                        "detail": v})
    gu = meta_get(conn, K_GIVEN_UP, {}) or {}
    weeks = gu.get("weeks") or []
    if len(weeks) >= 2 and int(weeks[-1].get("cents") or 0) > int(weeks[-2].get("cents") or 0):     # any rise (decision 9)
        out.append({"kind": "GIVEN_UP_RISING", "severity": "medium", "payer_group": None, "key": ("GIVEN_UP_RISING", weeks[-1]["week"]),
                    "n": gu.get("items"), "cents": weeks[-1]["cents"],
                    "title": f"Money written off with no decision rose to {usd0(weeks[-1]['cents'])} this week (from "
                             f"{usd0(weeks[-2]['cents'])}); {usd0(gu.get('recoverable_cents'))} of it can still be appealed.",
                    "detail": {"by_payer": gu.get("by_payer"), "by_reason": gu.get("by_reason")}})
    try:
        out.extend(pattern_watch(conn, today=t, active=active))
    except sqlite3.Error:
        pass
    return out


# =====================================================================================================================
# 6. Housekeeping
# =====================================================================================================================
def housekeeping(*, mode: str, db_path: str | None = None, state: Any = None, conn: sqlite3.Connection | None = None,
                 now: float | None = None, keep_days: int = 30, archive_result: dict | None = None, uploads: bool = True) -> dict:
    """The clean-ups of units A1, A2 and E, called from the cycle with what each did: upload pieces left unfinished for a
    day (uploads.sweep), the ledger's and refreshes' work files (ema_ledger.clean_work_files), kept upload copies the
    reports' catalog no longer needs after `keep_days` (only a file whose report was applied and later replaced or
    superseded, or read as 'already'; the sidecar, the record of what happened, stays; never a held or waiting file's, and
    never the newest of a report). It does not compact the archive (VACUUM needs the store's size again; unit E runs
    archive.compact before detection): the cycle passes that result as `archive_result` to record it with the rest. Each
    step reports or records its error; nothing waits for a person. `uploads=False`: the cycle swept the uploads at its
    start already (a cut-off report can hold patient data: it goes first), so they are not swept twice."""
    now = now or time.time()
    out: dict = {"at": now_of(), "mode": mode}
    try:
        from . import uploads as up
        if not uploads:
            out["uploads"] = {"swept_at_start": True}
        elif mode == "serverless" and state is not None:
            out["uploads"] = up.state_uploads(state).sweep(now)
        elif db_path:
            out["uploads"] = up.ServerUploads(db_path).sweep(now)
    except Exception as exc:       # noqa: BLE001  (recorded: the next cycle tries again)
        _caught(exc, "housekeeping:uploads")
        out["uploads"] = {"error": type(exc).__name__}
    try:
        from . import ema_ledger, runtime
        folder = runtime.tmp_dir() if mode == "serverless" else os.path.dirname(os.path.abspath(ema_ledger.ledger_path(db_path))) \
            if db_path else None
        if folder:
            out["work_files"] = ema_ledger.clean_work_files(folder)
    except Exception as exc:       # noqa: BLE001
        out["work_files"] = {"error": type(exc).__name__}
    try:
        out["kept_copies"] = _old_copies(mode, db_path, state, conn, now, keep_days)
    except Exception as exc:       # noqa: BLE001
        out["kept_copies"] = {"error": type(exc).__name__}
    if archive_result is not None:
        out["archive"] = archive_result
    if conn is not None:
        try:
            meta_set(conn, K_HOUSE, out)
        except sqlite3.Error:
            pass
    return out


def _old_copies(mode: str, db_path: str | None, state: Any, conn: sqlite3.Connection | None, now: float, keep_days: int) -> dict:
    """Kept upload copies (incoming/done on a server, intake/done in the state folder) whose report was applied and is
    covered by a newer file, or that were the same rows as a file on record, older than keep_days: the data file goes, its
    sidecar stays. The newest file of each report, a held or waiting file and anything the catalog does not know stay."""
    if conn is None or not _has_table(conn, "ema_report_files"):
        return {"skipped": "no catalog"}
    cut = now - keep_days * 86400
    cat = {}
    newest: dict[str, tuple] = {}
    for fid, report, status, received in conn.execute("SELECT file_id, report, status, received_at FROM ema_report_files"):
        cat[fid] = (report, status)
        if status in ("current", "partly_replaced") and (report not in newest or (received or "") > newest[report][1]):
            newest[report] = (fid, received or "")
    keep_ids = {v[0] for v in newest.values()}
    removed, kept = 0, 0

    def removable(sc: dict) -> bool:
        res = sc.get("result") or {}
        fid = res.get("file_id") or sc.get("sha256")
        st = res.get("status")
        if fid in keep_ids or st in ("held", "waiting", "failed", "not_read"):
            return False
        if st == "already":
            return True
        c = cat.get(fid)
        return bool(c) and c[1] in ("replaced", "superseded", "discarded")
    if mode == "serverless" and state is not None:
        for e in state.list("intake/done/"):
            name = e.get("name") or ""                  # relative to the state folder: intake/done/<pair>.json
            if not name.endswith(".json"):
                continue
            if "/" not in name:
                name = "intake/done/" + name
            ts = e.get("modified") or e.get("server_modified") or e.get("mtime")
            try:
                when = ts if isinstance(ts, (int, float)) else (datetime.fromisoformat(str(ts).replace("Z", "+00:00")).timestamp()
                                                                if ts else now)
            except ValueError:
                when = now
            if when > cut:
                continue
            try:
                sc = json.loads(state.get(name) or b"{}")
            except ValueError:
                continue
            data = name[:-5]
            if removable(sc) and state.meta(data):
                if state.delete(data):
                    removed += 1
            else:
                kept += 1
    elif db_path:
        from . import uploads
        folder = os.path.join(uploads.data_dir(db_path), "incoming", "done")
        if os.path.isdir(folder):
            for name in os.listdir(folder):
                if not name.endswith(".json"):
                    continue
                p = os.path.join(folder, name)
                try:
                    if os.path.getmtime(p) > cut:
                        continue
                    with open(p, "rb") as fh:
                        sc = json.loads(fh.read() or b"{}")
                except (OSError, ValueError):
                    continue
                data = p[:-5]
                if removable(sc) and os.path.exists(data):
                    os.remove(data)
                    removed += 1
                else:
                    kept += 1
    return {"removed": removed, "kept": kept, "keep_days": keep_days}


# =====================================================================================================================
# 7. The panel ("Running on its own") and Data health
# =====================================================================================================================
def _audit_latest(conn: sqlite3.Connection) -> dict:
    """The newest self-audit's summary as meta keeps it ({} for none, or for one that cannot be read: an older or damaged
    meta never raises in a reader)."""
    au = meta_get(conn, K_AUDIT, {})
    la = au.get("latest") if isinstance(au, dict) else None
    return la if isinstance(la, dict) else {}


def _day_of(la: dict) -> str:
    """An audit summary's day as it was stored ('' for one that cannot be read)."""
    d = la.get("today")
    return d[:10] if isinstance(d, str) and _d(d) else ""


# the newest summary's figures the Data tab's page says as numbers (static/ops.js opSelfcheckHtml)
PANEL_FIGURES = ("gaps_n", "gaps_cents", "gaps_unsized_n", "gaps_unsized_charge_cents", "gaps_owed_back_n",
                 "gaps_owed_back_cents", "gaps_withheld_n", "gaps_withheld_cents", "wasted_n", "wasted_cents")


def _panel_audit(audit: Any) -> dict:
    """The stored audit as the Data tab's page reads it: the newest summary's figures as numbers (a damaged one reads 0,
    never "NaN" or "[object Object]" on the page), its day as stored ('an unknown day' when it cannot be read) and its
    totals as money_table reads them (left out when they cannot be read: the page then says no money line, never "$0")."""
    au = audit if isinstance(audit, dict) else {}
    la = au.get("latest") if isinstance(au.get("latest"), dict) else None
    if la is None:
        return {k: v for k, v in au.items() if k != "latest"}
    t = la.get("totals")
    return {**au, "latest": {**la, **{f: _num(la.get(f)) for f in PANEL_FIGURES}, "today": _day_of(la) or "an unknown day",
                             "totals": _table_totals(t) if isinstance(t, dict) else None}}


def panel(conn: sqlite3.Connection, today: Any = None) -> dict:
    """The Data tab's "Running on its own" panel, from meta only (so the dashboard's copy shows the same as the store):
    the last run (when, how long, peak memory against the budget, what it shed or archived), the checks with their
    history, safe mode, the last self-audit (said "Not measured this week" when it is of an earlier ISO week than the
    practice's day, as the other pages say it), the track record, the pattern alerts, the money checks, money given up
    without a decision, blindness and housekeeping. Plain sentences in 'lines'; 'audit_when' says when the self-audit runs
    on this host and 'audit_this_week' whether the last one is of this week (ops.js says them before any audit and on its
    money line). A damaged audit summary never raises here: what cannot be read is left out."""
    from .runtime import serverless
    reg = regulation(conn)
    last = meta_get(conn, K_LAST, {}) or {}
    hist = meta_get(conn, K_HISTORY, []) or []
    safe = meta_get(conn, K_SAFE, {"on": False}) or {"on": False}
    audit = meta_get(conn, K_AUDIT, {}) or {}
    track = meta_get(conn, K_TRACK, {}) or {}
    pats = meta_get(conn, K_PATTERNS, {}) or {}
    money = meta_get(conn, K_MONEY, {}) or {}
    gu = meta_get(conn, K_GIVEN_UP, {}) or {}
    blind = meta_get(conn, K_BLIND, {}) or {}
    house = meta_get(conn, K_HOUSE, {}) or {}
    rates = meta_get(conn, K_RATES, {}) or {}
    checks = []
    for c in last.get("checks") or []:
        checks.append({**{k: c.get(k) for k in ("id", "title", "severity", "status", "n", "cents", "new", "text", "sentence",
                                                "what_to_check", "examples")},
                       "history": [h.get("checks", {}).get(c.get("id"), "-") for h in hist][-14:]})
    lr = reg.get("last_run") or {}
    p = reg.get("pressure") or {}
    lines = []
    if lr.get("started"):
        lines.append(f"Last run {str(lr.get('started'))[:16].replace('T', ' ')}: {lr.get('seconds') or '?'} s"
                     + (f"; {p.get('text')}" if p.get("text") else "") + ".")
    if reg["level"]:
        lines.append(f"Working lighter ({reg['name']}): " + " ".join(reg["actions"]))
    if safe.get("on"):
        lines.append(safe.get("text") or "Safe mode is on.")
    failing = [c for c in checks if c["status"] == "fail"]
    broken = [c for c in checks if c["status"] == "error"]
    lines.append("Every check passed." if checks and not failing and not broken else
                 (f"{_n(len(failing), 'check')} failing: " + "; ".join(c["title"] for c in failing[:4]) + "." if failing else
                  "The checks have not run yet." if not checks else ""))
    if broken:
        lines.append(f"{_n(len(broken), 'check')} could not run: " + "; ".join(c["title"] for c in broken[:4]) + ".")
    if last.get("kept"):
        lines.append(f"{_n(int(last['kept']), 'item')} the newest analysis no longer lists, with no reason found, kept on the "
                     "worklist until a person accepts the change.")
    la = _audit_latest(conn)
    day = _day_of(la)
    this_week = bool(day) and _week_of(day) == _week_of(today_of(today))
    if la:
        gaps_words = (_money_gap_words(la, 'with money and no item') if _num(la.get("gaps_n"))
                      else "every line with money to recover has an item")
        said = (f"{gaps_words}; {_n(_num(la.get('wasted_n')), 'item')} to work that look settled." + _beside_sentence(la)
                + _share_sentence(la) + _past_sentence(la))
        lines.append(f"Self-audit of {day or 'an unknown day'}"
                     + ("" if this_week or not day else " (not measured this week: this is the last one)") + f": {said}")
    if gu.get("cents") is not None:
        lines.append(f"Written off with no decision (2025 on): {usd0(gu.get('cents'))}, of which {usd0(gu.get('recoverable_cents'))} can "
                     "still be appealed.")
    past = second_payer_past_limit(conn)
    if past:
        lines.append(f"Patients' shares a second payer on file never paid, now past that payer's filing limit and a month's "
                     f"grace: {_n(past['n'], 'share')} ({usd0(past['cents'])}). They are no longer work (the second-payer rule "
                     "counts them every run); the ones that expired on Work now are also in Results' lost to deadlines.")
    mcd = medicaid_nothing_owed(conn)
    if mcd:
        lines.append(f"Claims to a Medicaid plan after another payer that nobody answered, where the plan's own rate less what "
                     f"the payers before it paid is $0 on every service: {_n(mcd['n'], 'claim')} ({usd0(mcd['cents'])} of "
                     "patients' shares). They stay on the Work now list, because the plan's own remittances cannot always be told "
                     "apart from another plan's: a person checks the plan's answer before anyone is billed. The member cannot be "
                     "billed: when the plan's $0 answer comes, adjust the share off in EMA.")
    gaps = (money.get("gaps") or {}) if isinstance(money, dict) else {}
    if gaps.get("total_cents"):
        lines.append(f"Money the checks could not tie to the cent: {usd0(gaps['total_cents'])} (the Data tab shows each part).")
    if blind.get("blind"):
        lines.append(blind.get("banner") or "")
    return {"title": "Running on its own", "lines": [x for x in lines if x], "regulation": reg, "safe_mode": safe,
            "audit_when": audit_schedule_words(serverless()), "audit_this_week": this_week,
            "audit_day": _day_short(day) if day else None,
            "last_check": {k: last.get(k) for k in ("run_id", "at", "today", "held", "first", "kept", "version")},
            "checks": checks, "audit": _panel_audit(audit), "track": track, "patterns": pats,
            "money": {k: money.get(k) for k in ("at", "ledger_seq", "conservation", "ar_balance", "posted", "gaps")},
            "acceptances": (meta_get(conn, K_ACCEPTED, []) or [])[-10:],
            "given_up": gu, "blind": blind, "housekeeping": house, "rates": rates, "second_payer_past_limit": past,
            "medicaid_nothing_owed": mcd}


def second_payer_past_limit(conn: sqlite3.Connection) -> dict | None:
    """The second payers' shares the newest analysis counted past their filing limit and a month's grace (detection's
    run_secondary_not_billed: meta ema:wiring counts snb_past_limit and snb_past_limit_cents): money no list shows any more,
    retired by its rule. {'n', 'cents'}, or None when there is none. Read from meta, so the dashboard's copy shows it too;
    the Data tab's panel names it, so a share retired before it was ever Work now (Results counts as lost to deadlines only
    the items that expired on Work now) is never a silent drop."""
    return _wiring_count(conn, "snb_past_limit")


def medicaid_nothing_owed(conn: sqlite3.Connection) -> dict | None:
    """The claims to a Medicaid plan as a later payer on which the newest analysis found nothing owed: the plan's own rate
    less what the payers before it paid is $0 on every service, and its own answers as a later payer show it pays so
    (detection's _emit_open_claim: meta ema:wiring counts open_claim_medicaid_nothing_owed and its _cents, the shares those
    claims carry). Release 1 takes none of them off the list (the lead's decision of 14 Dec 2026): each stays listed for a
    person to check the plan's answer, and the Data tab's panel counts them with their dollars as claims kept for that
    check (the review of 11 Dec 2026, F5, and the second review's R2-3). {'n', 'cents'}, or None when there is none. Read
    from meta, so the dashboard's copy shows it too."""
    return _wiring_count(conn, "open_claim_medicaid_nothing_owed")


def _wiring_count(conn: sqlite3.Connection, name: str) -> dict | None:
    """{'n', 'cents'} of a count the newest analysis kept in meta ema:wiring with its dollars (name, name_cents), or None."""
    w = meta_get(conn, "ema:wiring", {}) or {}
    counts = w.get("counts") if isinstance(w, dict) else None
    if not isinstance(counts, dict):
        return None
    try:
        n, cents = int(counts.get(name) or 0), int(counts.get(f"{name}_cents") or 0)
    except (TypeError, ValueError):
        return None
    return {"n": n, "cents": cents} if n > 0 else None


def banner(conn: sqlite3.Connection) -> dict | None:
    """The one line every page shows while RemitWatch is blind or in safe mode (from meta, so the dashboard's copy shows
    it too): {'level': 'blind' | 'safe_mode', 'text'}, or None when there is nothing to say. Never 'all clear' while blind."""
    safe = meta_get(conn, K_SAFE, {}) or {}
    blind = meta_get(conn, K_BLIND, {}) or {}
    parts, level, safe_text = [], None, None
    if safe.get("on"):
        safe_text = "Safe mode: the worklist is the one from before RemitWatch's last run, which it is checking. Nothing was lost."
        if safe.get("new_line"):        # what became of that run's new items, with their dollars, and why
            safe_text += " " + str(safe["new_line"])
        parts.append(safe_text)
        level = "safe_mode"
    if blind.get("blind") and blind.get("banner"):
        parts.append(blind["banner"])
        level = level or "blind"
    # 'safe_mode' on its own: the pages draw it above everything, and the blind-spot bar already says the rest in dollars
    return {"level": level, "text": " ".join(parts), "safe_mode": safe_text} if parts else None


REQUESTS = ("audit", "accept")


def apply_request(conn: sqlite3.Connection, action: dict, *, today: Any = None) -> dict:
    """A person's request from the Data tab, applied by the run (on a serverless host the page journals it; on a server
    the route may call this itself): {'kind': 'selfcheck_request', 'what': 'audit'} runs the self-audit now;
    {'what': 'accept', 'checks': [...], 'user': ..., 'run_id': the run the page showed} accepts exactly what that run found
    (accept_findings)."""
    what = (action or {}).get("what")
    if what == "audit":
        return {"audit": self_audit(conn, today=today, force=True, why="on demand")}
    if what == "accept":
        rid = action.get("run_id")
        if not (isinstance(rid, str) and re.fullmatch(r"run-\d{8}T\d{6}Z(-[0-9a-f]{4,8})?", rid)):
            # an acceptance names the run the page showed: without one it could only take whatever the latest run found
            return {"accepted": {}, "refused": True,
                    "text": "Not accepted: the request did not say which run's findings to accept. Press Accept again on the Data tab."}
        got = accept_findings(conn, str(action.get("user") or "a person"), action.get("checks"), run_id=rid)
        if got.get("stale"):
            # the checks ran again between the page and this run (Vercel's journal): kept where the panel reads it, so
            # the owner who was told "Accepted" learns it was not, and why
            hist = list(meta_get(conn, K_ACCEPTED, []) or [])[-49:]
            hist.append({"at": got.get("at"), "by": got.get("by"), "run_id": rid, "latest": got.get("run_id"), "stale": True,
                         "checks": {c: 0 for c in (action.get("checks") or []) if isinstance(c, str)}})
            meta_set(conn, K_ACCEPTED, hist)
            conn.commit()
        return got
    return {"skipped": f"unknown request {what!r}"}


def data_health(conn: sqlite3.Connection, today: Any = None) -> list[dict]:
    """Items for insights.data_health (the Data health list), from meta only: blindness first, then safe mode, the failing
    checks (warnings go here, as the brief asks), and the self-audit's gaps. Each item: key, ok, title, detail, who."""
    out = []
    blind = meta_get(conn, K_BLIND, {}) or {}
    if blind.get("blind"):
        out.append({"key": "selfcheck_blind", "ok": False, "title": "RemitWatch cannot see part of the money",
                    "detail": blind.get("banner") or "", "who": "Billing lead: bring the feeds up to date (Upload page, Data tab)."})
    safe = meta_get(conn, K_SAFE, {}) or {}
    if safe.get("on"):
        out.append({"key": "selfcheck_safe_mode", "ok": False, "title": "Safe mode: the worklist is from before the last run",
                    "detail": safe.get("text") or "", "who": "Owner: download the diagnostic bundle from the Data tab for the maintainer."})
    ceil = ceiling_warning(conn)
    if ceil:
        out.append({"key": "selfcheck_ceiling", "ok": False, "severity": ceil["severity"],
                    "title": f"The store is near what a run can save in one piece ({ceil['share']:.0%})",
                    "detail": ceil["title"], "who": "Whoever looks after the hosting, if this stays for a week."})
    last = meta_get(conn, K_LAST, {}) or {}
    for c in last.get("checks") or []:
        if c.get("status") not in ("fail", "error") or c.get("id") in ("feed_835", "feed_ema"):
            continue
        out.append({"key": f"selfcheck_{c['id']}", "ok": False, "severity": c.get("severity"),
                    "title": c.get("text") or c.get("title"), "detail": c.get("sentence") or "",
                    "who": "Maintainer: " + ("the check could not run; the diagnostic bundle has its error" if c.get("status") == "error"
                                             else (c.get("what_to_check") or "see the diagnostic bundle"))})
    la = _audit_latest(conn)
    if _num(la.get("gaps_n")) > 0:
        cats = [x for x in (la.get("gaps_by_category") if isinstance(la.get("gaps_by_category"), list) else [])
                if isinstance(x, dict)][:4]
        out.append({"key": "selfcheck_audit", "ok": False,
                    "title": _money_gap_words(la, "with money to recover", verb=True),
                    "detail": f"From the self-audit of {_day_of(la) or 'an unknown day'}. "
                              + "; ".join(f"{CATEGORY_WORDS.get(str(x.get('category')), str(x.get('category')).replace('_', ' '))}: "
                                          f"{_num(x.get('n'))}" for x in cats)
                              + ("." if cats else "") + _beside_sentence(la) + _share_sentence(la),
                    "who": "Maintainer: the audit's gap list is on the Data tab (Running on its own)."})
    return out


def _share_sentence(la: dict) -> str:
    """' Money on the table: $X, P% of it on the lists.' from an audit's summary (nothing for one from before the money
    by kind): the dollar share beside the gaps on the Data tab, in Data health and in the AUDIT_GAPS alert."""
    tot = la.get("totals") if isinstance(la, dict) and isinstance(la.get("totals"), dict) else None
    if not tot or tot.get("on_table_cents") is None:
        return ""
    if not _num(tot.get("on_table_n")):
        return " Money on the table: none (Results shows it by kind)."
    share = tot.get("share_cents")
    pct = _pct_down(share) if isinstance(share, (int, float)) and not isinstance(share, bool) else None
    un = _num(tot.get("unsized_n"))
    # lines no usual payment sizes are named with their charge, never said as "$0"; the share is of the dollars
    fig = (_figure(tot.get("on_table_cents"), tot.get("on_table_n"), un, tot.get("unsized_charge_cents"), on_lines=False)[0]
           if un else _dollars(tot.get("on_table_cents")))
    return (f" Money on the table: {fig}"
            + (f", {pct}% of {'its dollars' if un else 'it'} on the lists" if pct is not None else "") + " (Results shows it by kind).")


def _money_gap_words(la: dict, what: str, verb: bool = False) -> str:
    """The gaps of money to recover in words, the lines no usual payment sizes named with their charge (never as $0). The
    Data tab: 'N lines with money and no item ($X), and M more with no usual payment on file ($C charged)'; Data health
    (verb): 'N lines with money to recover have no item ($X), and M more ...'."""
    n, cents = _num(la.get("gaps_n")), la.get("gaps_cents")
    unsized, charge = min(_num(la.get("gaps_unsized_n")), _num(la.get("gaps_n"))), la.get("gaps_unsized_charge_cents")
    sized = max(0, n - unsized)
    has = lambda k: (" has no item" if k == 1 else " have no item") if verb else ""      # noqa: E731
    more = f"{_n(unsized, 'more', 'more')} with no usual payment on file ({_dollars(charge)} charged)"
    if sized and unsized:
        return f"{_n(sized, 'line')} {what}{has(sized)} ({_dollars(cents)}), and {more}"
    if unsized:
        return f"{_n(unsized, 'line')} {what}{has(unsized)}, with no usual payment on file ({_dollars(charge)} charged)"
    return f"{_n(n, 'line')} {what}{has(n)} ({_dollars(cents)})"


def _beside_sentence(la: dict) -> str:
    """' Beside it: N credits to refund or fix ($X) and M months of payment fees ($Y) with no item.' (nothing when none)."""
    parts = []
    if _num(la.get("gaps_owed_back_n")) > 0:
        parts.append(f"{_n(_num(la['gaps_owed_back_n']), 'credit')} to refund or fix ({_dollars(la.get('gaps_owed_back_cents'))})")
    if _num(la.get("gaps_withheld_n")) > 0:
        parts.append(f"{_n(_num(la['gaps_withheld_n']), 'month')} of payment fees withheld ({_dollars(la.get('gaps_withheld_cents'))})")
    return f" Beside it, with no item: {' and '.join(parts)}." if parts else ""


def _past_sentence(la: dict) -> str:
    """' Past its window by RemitWatch's window rules: $X on N lines ($R closed in the last 90 days).' (nothing when none)."""
    tot = la.get("totals") if isinstance(la.get("totals"), dict) else {}
    pw = tot.get("past_window") if isinstance(tot.get("past_window"), dict) else {}
    if not _num(pw.get("n")):
        return ""
    return f" Past its window by RemitWatch's window rules: {_past_words(pw)}."


def _new_gap_words(au: dict) -> str:
    """What an audit's new gaps are, by kind of money: the lines with money to recover (those no usual payment sizes named
    with their charge), the credits to refund or fix and the months of payment fees, each with its dollars. An audit from
    before the kinds were counted gives its one figure."""
    by = au.get("new_gaps_by_kind") if isinstance(au.get("new_gaps_by_kind"), dict) else None
    if by is None:
        return (f"{_n(_num(au.get('new_gaps_n')), 'new line')} with money to recover that no item is working "
                f"({_dollars(au.get('new_gaps_cents'))})")
    k = lambda kind, f: _num((by.get(kind) if isinstance(by.get(kind), dict) else {}).get(f))   # noqa: E731
    n = sum(k(x, "n") for x in ON_TABLE_KINDS)
    unsized = sum(k(x, "unsized_n") for x in ON_TABLE_KINDS)
    charge = sum(k(x, "unsized_charge_cents") for x in ON_TABLE_KINDS)
    cents = sum(k(x, "cents") for x in ON_TABLE_KINDS)
    sized = max(0, n - unsized)
    money = []
    if sized:
        money.append(f"{_n(sized, 'new line')} with money to recover that no item is working ({_dollars(cents)})")
    if unsized:
        money.append(f"{_n(unsized, 'more' if sized else 'new line', 'more' if sized else 'new lines')} with no usual payment on "
                     f"file to size {'it' if unsized == 1 else 'them'} ({_dollars(charge)} charged)")
    beside = []
    if k("owed_back", "n"):
        beside.append(f"{_n(k('owed_back', 'n'), 'credit')} to refund or fix with no item ({_dollars(k('owed_back', 'cents'))})")
    if k("withheld", "n"):
        beside.append(f"{_n(k('withheld', 'n'), 'month')} of payment fees withheld by a payer with no item "
                      f"({_dollars(k('withheld', 'cents'))})")
    text = ", and ".join(money)
    if beside:
        text = (text + "; beside it, " if text else "") + " and ".join(beside)
    return text or f"{_n(_num(au.get('new_big_gaps')), 'new line')} with no item"


def _new_rules_sentence(au: dict) -> str:
    """' This is the first audit with its new rules (...): some of these were there before and are counted now for the
    first time.' when the audit's money rules are newer than those of the audit its new gaps are counted against."""
    if not au.get("new_rules"):
        return ""
    since = _version_num(au.get("rules_since"))
    words = [NEW_RULES_WORDS[str(v)] for v in range(since + 1, _version_num(au.get("audit_version") or AUDIT_VERSION) + 1)
             if str(v) in NEW_RULES_WORDS]
    return (" This is the first audit with its new rules" + (f" ({'; '.join(words)})" if words else "")
            + ": some of these were there before and are counted now for the first time.")
