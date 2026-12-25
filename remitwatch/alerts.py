"""
Alerts: what changed in payer behaviour since the last look.

Runs after every detection run and compares the most recent four weeks of
payments with the six months before them. Payment dates are measured from the
newest remittance in the store, not from today's date, so a late upload does
not read as a quiet payer.

Kinds
-----
RAMP               a payer is doing more of something (downcoding, bundling, denials, underpayment) than its own recent rate
RISING             the slow version: the last quarter against the year before it, for a climb too gradual to trip RAMP
RESUMED            a payer went quiet for the whole baseline period and has started again
NEW_BEHAVIOR       a payer and signal combination never seen before
PROVIDER_TARGETED  one provider is downcoded by a payer far more often than the rest of the practice
RATE_CUT           a payer's usual allowed amount for a code dropped
RATE_RISE          a payer's usual allowed amount for a code rose (for information)
NEW_PLAN           a plan with 11 patients or more began to pay in the last three months (for information; on the server, where the
                   insurer map is: remitwatch.insurer_moves)
NEW_REASON_CODE    a payer started using an adjustment reason code it never used before
DEADLINE           open appealable money that reaches its filing deadline in the next 30 days (one alert per payer per week)
STALE_FEED         no new remittance files have arrived
REMITS_MISSING     a payer group's checks in one posted month that EMA posted and no 835 carries, though the payer's 835
                   series shows the remittances exist ($2,000 on at least 2 checks; remitwatch.ema_checks)
REMITS_NEVER_CAME  a payer goes on paying while the remittances of some days of the week, or those that answer some weeks'
                   claims, stopped arriving (remitwatch.missing_remits): since when, the claims and the dollars
EVERY_DOLLAR       money nobody is working grew since the week before, or an account of the every-dollar check does not close to
                   the cent (remitwatch.every_dollar_report): the dollars, by payer
EMA_STALE          EMA's A/R or Production report is more than 8 days old (it clears itself when a newer one arrives)
SAFE_MODE          a run was held by RemitWatch's self-check: the worklist from before it is kept, its closures held
                   (remitwatch.selfcheck; the rest of these kinds are the self-check's too)
CHECK_FAILED       a critical self-check failed, or could not run (the guard it gives is off until it runs again)
NEAR_LIMIT         the runs keep passing 80% of a budget (memory, time, /tmp, the store's size) and nothing more can be shed
NEAR_CEILING       a serverless store near the 1,024 MB block its save goes through: what would stop being checked, in
                   dollars and items
AUDIT_GAPS         the weekly self-audit found lines with money to recover that no item is working (any new gap)
WASTED_WORK        the weekly self-audit found items on Work now that look settled already
TRACK_RECORD       a closure rule whose closures are reopened too often
GIVEN_UP_RISING    money written off with no person's decision rose this week (any rise)
DENIAL_PATTERN, CREDENTIALING, CLINICIAN_BELOW_GROUP, BATCH_REPROCESSED, PATTERN_ERROR
                   the self-check's pattern watch: a denial pattern by code and reason, a clinician a payer stopped paying,
                   a clinician paid below the group, a payer that reprocessed a batch, a check that could not run
SELF_REPAIR_FAILED a self-repair rule ran out of attempts (remitwatch.repair): what failed, where, what was tried, the next step

An alert keeps one row for as long as the condition holds. When the condition
ends it is marked cleared, and if it comes back it is raised again as new. (The
three kinds of ONCE tell one change: the same change comes back as it was left,
and only another one is new.)
Notifications (email and an optional webhook) contain payer names, counts and
dollars only.

SWING (one analysis run added or removed far more open items or dollars than a
run normally does) is the one kind that does not clear when its condition ends:
it stays at the top of every page, and leads every alert mail, for seven days
after the run that moved, unless a person acknowledges it. See swing_rule.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import sqlite3
from typing import Any
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone

from .codes import carc_text, payer_group_kind
from .detect import DOWNCODE_SIGNALS, EM_SQL, SWING_OPEN_STATUSES, ensure_schema, feed_date, gap_words

RECENT_DAYS = int(os.environ.get("REMITWATCH_ALERT_RECENT_DAYS", "28"))
BASELINE_DAYS = int(os.environ.get("REMITWATCH_ALERT_BASELINE_DAYS", "182"))
STALE_DAYS = int(os.environ.get("REMITWATCH_STALE_DAYS", "10"))

ALERTS_DDL = """
CREATE TABLE IF NOT EXISTS alerts (
    alert_id TEXT PRIMARY KEY, kind TEXT, severity TEXT, title TEXT, detail TEXT,
    payer_group TEXT, family TEXT, scope TEXT,
    metric REAL, baseline REAL, n_recent INTEGER, cents_recent INTEGER,
    window_start TEXT, window_end TEXT,
    first_seen TEXT, last_seen TEXT, status TEXT DEFAULT 'new',
    acknowledged_at TEXT, notified_at TEXT, run_id TEXT
);
CREATE INDEX IF NOT EXISTS ix_alerts_status ON alerts(status);
"""

# signal families measured against their own exposure: visits for downcoding, every line for the rest
_DOWN = ",".join("'%s'" % x for x in DOWNCODE_SIGNALS)
FAMILIES: dict[str, dict] = {
    # visit downcoding is measured against visit lines, so only findings on a billed visit code belong to it
    "downcoding": {"label": "visit downcoding", "where": f"signal IN ({_DOWN}) AND billed_code IN ({EM_SQL})", "scope": "em"},
    "code_change": {"label": "procedure downcodes and code changes",
                    "where": f"(signal='CODE_CHANGED' OR (signal IN ({_DOWN}) AND (billed_code IS NULL OR billed_code NOT IN ({EM_SQL}))))", "scope": "all"},
    "bundling": {"label": "bundling", "where": "category='bundling'", "scope": "all"},
    "denial": {"label": "line denials", "where": "category='denial' AND line_key IS NOT NULL", "scope": "all"},
    "underpayment": {"label": "underpayment against its own rate", "where": "category='underpayment'", "scope": "all"},
}
LIVE = "status != 'dismissed' AND COALESCE(stale,0) = 0"       # findings that count toward a rate
# The rules of release 3 (detect.DETECT_RULES 2.14, the owner's answers of 22 Dec 2026) list payments 3 to 5 percent or $1 to $2
# short, and cuts called "bundled" inside a paid line. Their first run lists only those still inside the payer's window, so weeks
# and months compared with the time before it held them on one side alone: a payer that had always paid so was said to be climbing
# (the review of release 3). A comparison that reaches back past that first run counts the short payments both versions list.
SHORT_RULES = (2, 14)
SHORT_BEFORE = ("signal <> 'BUNDLED_IN_PART' AND COALESCE(shortfall_cents, 0) >= 200 "
                "AND COALESCE(shortfall_cents, 0) * 20 >= COALESCE(expected_cents, 0)")
# The rules of 23 Dec 2026 (2.15) did the same with payments for several units short of the price of one, and with a physician's visit paid
# the price for PAs and NPs where only the claim as sent names the clinician: only a comparison they read whole counts those
UNIT_RULES = (2, 15)
UNITS_BEFORE = "COALESCE(evidence, '') NOT LIKE '%\"units_billed\"%' AND COALESCE(evidence, '') NOT LIKE '%\"clinician_by_837\"%'"


# The alerts whose news is one change (a price's, a plan's first payment): the same one is never told twice, also where its alert had ended and
# comes back (AlertEngine._named, run). What the insurer map or two moving windows say can waver from one run to the next
ONCE = ("RATE_CUT", "RATE_RISE", "NEW_PLAN")
MOST_TOLD = 200         # the changes of one payer an alert remembers
PAID_WITHIN = 120       # days: the first visit at a new amount is no longer than this before the first payment at it
CHECK_CHARGE = "A good moment to check that your own charge for these codes is still above the new amount, so that it does not hold the payment down."


def _rules_of(version) -> tuple:
    """(2, 14) of a run's version '2.14-<hash of the rule files>'; () of anything else."""
    parts = str(version or "").split("-")[0].split(".")
    return tuple(int(x) for x in parts) if all(x.isdigit() for x in parts) else ()


def _aid(*parts) -> str:
    return hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()[:20]


def _shift(iso: str, days: int) -> str:
    return (date.fromisoformat(iso) + timedelta(days=days)).isoformat()


def poisson_sf(k: int, lam: float) -> float:
    """P(X >= k) for a Poisson count with mean lam."""
    if k <= 0:
        return 1.0
    if lam <= 0:
        return 0.0
    if lam > 400:       # exp(-lam) underflows for large means; the normal approximation is accurate there
        z = (k - 0.5 - lam) / math.sqrt(lam)
        return 0.5 * math.erfc(z / math.sqrt(2))
    term = math.exp(-lam)
    cdf = term
    for i in range(1, k):
        term *= lam / i
        cdf += term
    return max(0.0, 1.0 - cdf)


def money(c) -> str:
    return f"${(c or 0) / 100:,.0f}"


# --------------------------------------------------------------------------- SWING: one run moved the worklist far more than runs do
# An interim guard, alert only: it holds nothing and changes no item. Whatever the reason (one stray remittance, a file
# dated in the future, a release, something nobody has thought of yet), a detection run that adds or removes far more open
# items or dollars than a run normally does is put at the top of every page and in the alert mail, with its numbers,
# before anyone works the new list. Each run is compared with the run before it from what the store keeps per run:
# progress_snapshots (items and dollars by category and status) and detection_runs (when, and under which rules). What
# people changed between the two runs (a Paid, a Let go, a reason hidden for a payer) is their work, not the run's, and is
# taken out first.
#
# The levels come from data, not guesses: the live store (copy of 2026-11-22). Its own history holds four runs, all of them
# release re-analyses with no new remittance in between: -948, -3 and +170 open items (-$18,358, -$238, +$47,361), at most
# -681 items in one category. It holds no ordinary day, so a day of remittances was measured from the archive: the open
# items each payment date created, minus the items that date's payments closed, over the last twelve months (330 payment
# days, 53 weeks), all categories but the context rows. A day: -77 to +290 items (99th percentile -45 and +63), -$32,209
# to +$103,563; in one category -97 to +179 items (denials both), dollars down to -$33,273 and up to +$102,721 (fees: one
# takeback). A week: -74 to +421 items, -$25,471 to +$154,871; in one category -88 to +190 items, -$34,801 (denials) to
# +$162,083 (fees). Normal falls are far smaller than normal rises (items close a few at a time, new remittances come in
# batches), so each direction has its own level, set above the largest normal change in that direction. A catch-up of
# several weeks of remittances in one run can pass the rise levels; that is meant: a list that grew by a month at once
# deserves a look before it is worked.
SWING_RISE_ITEMS = 500                  # open items one run adds, all categories (largest normal: +421, a week)
SWING_RISE_CENTS = 25_000_000           # $250,000 of open items added, all categories (largest normal: +$154,871, a week)
SWING_RISE_ITEMS_CATEGORY = 300         # open items added in one category (largest normal: +190, a week)
SWING_RISE_CENTS_CATEGORY = 20_000_000  # $200,000 added in one category (largest normal: +$162,083 of fees, a week)
SWING_FALL_ITEMS = 200                  # open items one run removes, all categories (largest normal: -77, a day)
SWING_FALL_CENTS = 10_000_000           # $100,000 removed, all categories (largest normal: -$32,209, a day)
SWING_FALL_ITEMS_CATEGORY = 150         # open items removed in one category (largest normal: -97, a day)
SWING_FALL_CENTS_CATEGORY = 7_500_000   # $75,000 removed in one category (largest normal: -$34,801, a week)
SWING_DAYS = 7                          # on every page for seven days, counting the day of the run, unless acknowledged
SWING_OPEN = SWING_OPEN_STATUSES        # To do, Started, Sent: an item someone can still work (detect.py counts the same)
SWING_CONTACT = "the practice owner"    # who the setup page says to tell when something is wrong
SWING_CATEGORY_LABELS = {"denial": "Denials", "bundling": "Bundling and modifiers", "downcoding": "Downcoding",
                         "underpayment": "Underpayment", "contract": "Contract rates", "fees": "Fees and takebacks"}
# File kinds in plain words. Only these words are used: no text read from a file (its name, its folder) reaches an alert.
SWING_FILE_KINDS = {"835": ("remittance (835) file", "remittance (835) files"), "837": ("claim (837) file", "claim (837) files"),
                    "ema:charge_lines": ("EMA Encounter & Charge Lines export", "EMA Encounter & Charge Lines exports"),
                    "ema:claim_status": ("EMA Claim & Claim Status export", "EMA Claim & Claim Status exports"),
                    "ema:era_lines": ("EMA ERA & Payment Line Adjustments export", "EMA ERA & Payment Line Adjustments exports"),
                    "ema": ("other EMA export", "other EMA exports"), "other": ("other file", "other files")}


def _signed(n: int) -> str:
    return f"{n:+,}"


def _signed_money(c) -> str:
    return ("-" if (c or 0) < 0 else "+") + money(abs(c or 0))


def _utc(iso: str | None) -> str:
    """An analysis's time as people read it, on the practice's clock (DESIGN 2.2: never UTC on a page):
    '2026-11-22T10:17:55+00:00' is 'Nov 22, 2026, 5:17 AM' where the practice is in New York."""
    from .runtime import practice_zone
    from .states import day
    try:
        t = datetime.fromisoformat(str(iso or "").replace("Z", "+00:00"))
    except ValueError:
        return "an unknown time"
    t = (t if t.tzinfo else t.replace(tzinfo=timezone.utc)).astimezone(practice_zone())
    return f"{day(t.date().isoformat())}, {t.strftime('%I:%M %p').lstrip('0')}"


def _when(value: Any) -> str:
    """A day or a moment as a biller reads it (DESIGN 2.2, unit ui-words): Mar 3, 2026, on the practice's calendar; never
    an ISO date or a UTC time. A value that is not a date is kept as it was written."""
    from .runtime import practice_date
    from .states import day
    v = str(value or "")
    d = practice_date(v) if "T" in v else v[:10]
    return day(d) if d and re.fullmatch(r"\d{4}-\d{2}-\d{2}", d) else v

def _month(month: str | None) -> str:
    """'Oct 2026' of 2026-10."""
    return date.fromisoformat(f"{month}-01").strftime("%b %Y") if month else "an earlier month"


def _three(names: list[str]) -> str:
    """At most three names, each once, and how many more there are (a name several share stands for all of those)."""
    named = list(dict.fromkeys(names))[:3]
    more = sum(name not in named for name in names)
    return f"{', '.join(named)} and {more} more" if more else _and(named)


def _and(parts: list[str]) -> str:
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


def _swing_over(n: int, cents: int, rise_n: int, rise_c: int, fall_n: int, fall_c: int) -> list[str]:
    return [w for w, hit in (("items", n > rise_n or -n > fall_n), ("dollars", cents > rise_c or -cents > fall_c)) if hit]


def _moves_over(m: dict, rise_n: int, rise_c: int, fall_n: int, fall_c: int) -> list[str]:
    """The levels the items that appeared (against the rise levels) and those that vanished (against the fall levels) pass,
    counted item by item: what a run did even when its totals hardly moved."""
    hits = (("items appeared", m["appeared_n"] > rise_n), ("dollars appeared", m["appeared_cents"] > rise_c),
            ("items vanished", m["vanished_n"] > fall_n), ("dollars vanished", m["vanished_cents"] > fall_c))
    return [w for w, hit in hits if hit]


def swing_between(conn: sqlite3.Connection, before: dict, after: dict) -> dict | None:
    """What one detection run (`after`) did to the open worklist against the run before it (`before`): the open items and
    dollars each run saw, by category; people's own status changes between the two (every change in finding_events the
    analysis did not make); and what is left once those are taken out, the run's own change. `over` names the alarm levels
    the change passes (empty for an ordinary run); `files` counts the files read between the two runs, by kind. None when a
    run's snapshot cannot be known: no row for it and none from any run before it (a store older than progress_snapshots,
    or a first run on an empty store, whose next run is the first load and not a swing). A run with no row while earlier runs
    have rows left no open item at all: that is everything gone, the largest fall there is, and it counts as zero."""
    have = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    seen = []
    for run in (before, after):
        rows = conn.execute("SELECT category, status, n, cents FROM progress_snapshots WHERE run_id=?", (run["run_id"],)).fetchall()
        if not rows and conn.execute("SELECT 1 FROM progress_snapshots WHERE at < ? LIMIT 1", (run["started_at"],)).fetchone() is None:
            return None
        got: dict[str, list[int]] = defaultdict(lambda: [0, 0])
        for cat, status, n, cents in rows:
            if cat != "info" and status in SWING_OPEN:         # the context rows are not work
                got[cat][0] += n or 0
                got[cat][1] += cents or 0
        seen.append(got)
    t0, t1 = before["started_at"], after["started_at"]
    people: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    if {"finding_events", "findings"} <= have:
        for cat, was, now, cents in conn.execute("""SELECT f.category, e.from_status, e.to_status, COALESCE(f.shortfall_cents, 0)
                                                    FROM finding_events e JOIN findings f ON f.finding_id = e.finding_id
                                                    WHERE e.at > ? AND e.at <= ? AND COALESCE(e.actor, '') != 'system'""", (t0, t1)):
            step = (now in SWING_OPEN) - (was in SWING_OPEN)      # +1 back onto the open list, -1 off it
            if step and cat != "info":
                people[cat][0] += step
                people[cat][1] += step * cents
    # the run's own moves item by item (detect.record_moves): what it put on the open list and what it took off, which the
    # totals above cannot show when a run replaces many items with as many others (guard audit L3-9)
    moves: dict[str, tuple] = {}
    if "swing_moves" in have:
        for cat, a_n, a_c, v_n, v_c in conn.execute("""SELECT category, appeared_n, appeared_cents, vanished_n, vanished_cents
                                                       FROM swing_moves WHERE run_id=?""", (after["run_id"],)):
            if cat != "info":
                moves[cat] = (a_n or 0, a_c or 0, v_n or 0, v_c or 0)
    cats = []
    for cat in sorted(set(seen[0]) | set(seen[1]) | set(people) | set(moves)):
        (bn, bc), (an, ac), (pn, pc) = seen[0].get(cat, (0, 0)), seen[1].get(cat, (0, 0)), people.get(cat, (0, 0))
        c = {"category": cat, "label": SWING_CATEGORY_LABELS.get(cat, str(cat).replace("_", " ").capitalize()),
             "before_n": bn, "after_n": an, "before_cents": bc, "after_cents": ac, "people_n": pn, "people_cents": pc,
             "change_n": an - bn - pn, "change_cents": ac - bc - pc}
        c["over"] = _swing_over(c["change_n"], c["change_cents"], SWING_RISE_ITEMS_CATEGORY, SWING_RISE_CENTS_CATEGORY,
                                SWING_FALL_ITEMS_CATEGORY, SWING_FALL_CENTS_CATEGORY)
        c["appeared_n"], c["appeared_cents"], c["vanished_n"], c["vanished_cents"] = moves.get(cat, (0, 0, 0, 0))
        c["moves_over"] = _moves_over(c, SWING_RISE_ITEMS_CATEGORY, SWING_RISE_CENTS_CATEGORY, SWING_FALL_ITEMS_CATEGORY,
                                      SWING_FALL_CENTS_CATEGORY)
        cats.append(c)
    total = {k: sum(c[k] for c in cats) for k in ("before_n", "after_n", "before_cents", "after_cents", "people_n", "people_cents",
                                                    "change_n", "change_cents")}
    gross = {k: sum(c[k] for c in cats) for k in ("appeared_n", "appeared_cents", "vanished_n", "vanished_cents")}
    over = [f"all {w}" for w in _swing_over(total["change_n"], total["change_cents"], SWING_RISE_ITEMS, SWING_RISE_CENTS,
                                            SWING_FALL_ITEMS, SWING_FALL_CENTS)]
    over += [f"{c['label']} {w}" for c in cats for w in c["over"]]
    over += [f"all {w}" for w in _moves_over(gross, SWING_RISE_ITEMS, SWING_RISE_CENTS, SWING_FALL_ITEMS, SWING_FALL_CENTS)]
    over += [f"{c['label']} {w}" for c in cats for w in c["moves_over"]]
    files: Counter = Counter()
    if "files" in have:
        for k, n in conn.execute("SELECT kind, COUNT(*) FROM files WHERE ingested_at > ? AND ingested_at <= ? GROUP BY kind", (t0, t1)):
            files[k if k in SWING_FILE_KINDS else ("ema" if str(k).startswith("ema:") else "other")] += n
    return {"before": before, "after": after, "by_category": cats, "total": total, "over": over, "files": dict(files),
            "moves": gross if moves else None}


def _swing_lead(m: dict) -> str:
    """The first words of the alert: the change that passed an alarm level, all categories first."""
    t = m["total"]
    verb = lambda x: "added" if x > 0 else "removed"       # noqa: E731
    if "all items" in m["over"]:
        return f"One analysis {verb(t['change_n'])} {abs(t['change_n']):,} open items ({_signed_money(t['change_cents'])})"
    if "all dollars" in m["over"]:
        return f"One analysis {verb(t['change_cents'])} {money(abs(t['change_cents']))} of open items ({_signed(t['change_n'])} items)"
    net = [c for c in m["by_category"] if c["over"]]
    if not net:
        return _moves_lead(m)
    c = max(net, key=lambda c: (abs(c["change_n"]), abs(c["change_cents"])))
    if "items" in c["over"]:
        return f"One analysis {verb(c['change_n'])} {abs(c['change_n']):,} open items in {c['label']} ({_signed_money(c['change_cents'])})"
    return f"One analysis {verb(c['change_cents'])} {money(abs(c['change_cents']))} of open items in {c['label']} ({_signed(c['change_n'])} items)"


def _moves_lead(m: dict) -> str:
    """The headline when only the item-by-item count passed a level: the totals hardly moved, but the run replaced items."""
    hit = [c for c in m["by_category"] if c["moves_over"]]
    if any(w.startswith("all ") and ("appeared" in w or "vanished" in w) for w in m["over"]) or not hit:
        g, where = m["moves"] or {"appeared_n": 0, "appeared_cents": 0, "vanished_n": 0, "vanished_cents": 0}, ""
    else:
        g = max(hit, key=lambda c: (c["appeared_n"] + c["vanished_n"], c["appeared_cents"] + c["vanished_cents"]))
        where = f" in {g['label']}"
    a, v = g["appeared_n"], g["vanished_n"]
    if a and v:
        return (f"One analysis put {a:,} open items on the list and took {v:,} off{where} ({money(g['appeared_cents'])} "
                f"on, {money(g['vanished_cents'])} off)")
    if a:
        return f"One analysis put {a:,} new open items on the list{where} ({money(g['appeared_cents'])})"
    return f"One analysis took {v:,} open items off the list{where} ({money(g['vanished_cents'])})"


def _swing_files(files: dict, since: str) -> str:
    if not files:
        return "No files were read between the two analyses."
    parts = []
    for k in sorted(files, key=lambda k: (k != "835", k)):
        one, many = SWING_FILE_KINDS[k]
        parts.append(f"{files[k]:,} {one if files[k] == 1 else many}")
    return f"Read since the analysis before ({_when(since)}): {_and(parts)}."


# A change the rules of a release made alone: no file was read between its two runs, so there is none to check.
SWING_NOTHING_TO_CHECK = ("Nothing to check: no file was read between the two analyses, so the release's new rules made this change. "
                          "Work the list as it is.")
SWING_NOTE_STAYS = f"This note stays at the top of every page for {SWING_DAYS} days after the analysis, unless someone closes it."


def _swing_raised_before(detail: str | None) -> str | None:
    """The detail of a change an earlier release raised, with today's words when there is no file to check. Its numbers stay."""
    d = json.loads(detail or "{}")
    if not d.get("rules_changed") or d.get("files") != {} or d.get("nothing_to_check"):
        return detail
    lines = [SWING_NOTE_STAYS if str(x).startswith("This alert stays at the top") else x for x in d.get("lines") or ()]
    return json.dumps({**d, "lines": lines, "action": SWING_NOTHING_TO_CHECK, "nothing_to_check": True}, default=str)


def _swing_levels() -> str:
    return (f"Alarm levels for one analysis: more than {SWING_RISE_ITEMS:,} open items or {money(SWING_RISE_CENTS)} added, or more than "
            f"{SWING_FALL_ITEMS:,} items or {money(SWING_FALL_CENTS)} removed, in all; in one category, more than "
            f"{SWING_RISE_ITEMS_CATEGORY:,} items or {money(SWING_RISE_CENTS_CATEGORY)} added, or more than "
            f"{SWING_FALL_ITEMS_CATEGORY:,} items or {money(SWING_FALL_CENTS_CATEGORY)} removed. The same levels apply to the open "
            "items that appeared (the added levels) and that vanished (the removed levels) in one analysis, counted item by item, even "
            "when the totals hardly move. Changes people made themselves between the two analyses do not count.")


class AlertEngine:
    def __init__(self, conn: sqlite3.Connection, run_id: str | None = None, today: str | None = None, asof: str | None = None):
        self.conn = conn
        conn.row_factory = sqlite3.Row
        ensure_schema(conn)
        conn.executescript(ALERTS_DDL)
        self.run_id = run_id
        self.now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        from . import runtime
        self.today = today or runtime.practice_today()     # the practice's day, as every caller passes it
        # the day the remittances reach for most payers (detect.feed_date), not the newest payment of any one: one stray file
        # must not move every window and clear the stale-feed alert. asof can be set to replay history. gap: the weeks with no
        # remittance from any payer that day stops at, if it stops at a hole (detect.feed_gap), which the stale-feed alert names
        hole: dict = {}
        self.asof = asof or feed_date(conn, self.today, hole) or self.today
        self.gap = hole or None
        self.recent_start = _shift(self.asof, -RECENT_DAYS)
        self.base_start = _shift(self.recent_start, -BASELINE_DAYS)
        self.active: dict[str, dict] = {}
        self.rules_since: dict | None = None    # the day the rules of SHORT_RULES and of UNIT_RULES first ran (_where); "" when none is on file
        self.names = {r["npi"]: r["name"] for r in conn.execute("SELECT npi, name FROM providers")}

    # ------------------------------------------------------------------ helpers
    def _raise(self, kind, severity, title, detail, payer=None, family=None, scope=None, metric=None, baseline=None, n=None, cents=None, key=None):
        aid = _aid(kind, *(key or (payer, family, scope)))
        self.active[aid] = {"alert_id": aid, "kind": kind, "severity": severity, "title": title, "detail": json.dumps(detail, default=str),
                            "payer_group": payer, "family": family, "scope": scope, "metric": metric, "baseline": baseline,
                            "n_recent": n, "cents_recent": cents, "window_start": self.recent_start, "window_end": self.asof}

    def _exposure(self, scope: str, start: str, end: str, by_npi: bool = False) -> dict:
        """Line counts in (start, end] by payer (and provider)."""
        cond = {"em": "AND scope IN ('em','em4')", "em4": "AND scope='em4'"}.get(scope, "")
        cols = "payer_group, npi" if by_npi else "payer_group"
        out = {}
        for r in self.conn.execute(f"SELECT {cols}, SUM(lines) n FROM exposure_daily WHERE day > ? AND day <= ? {cond} GROUP BY {cols}", (start, end)):
            out[(r["payer_group"], r["npi"]) if by_npi else r["payer_group"]] = r["n"] or 0
        return out

    def _where(self, fam: str, start: str) -> str:
        """The items of a family that a comparison reaching back to `start` counts (SHORT_BEFORE and UNITS_BEFORE, above)."""
        where = FAMILIES[fam]["where"]
        if fam != "underpayment":
            return where
        if self.rules_since is None:
            have = self.conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='detection_runs'").fetchone()
            runs = [(_rules_of(r["version"]), r["at"][:10]) for r in self.conn.execute("SELECT version, MIN(started_at) at FROM detection_runs "
                                                                                       "GROUP BY version") if r["at"]] if have else []
            self.rules_since = {before: min((at for ran, at in runs if ran >= rules), default="")
                                for rules, before in ((SHORT_RULES, SHORT_BEFORE), (UNIT_RULES, UNITS_BEFORE))}
        return " AND ".join([f"({where})", *(before for before, since in self.rules_since.items() if since > start)])

    # ------------------------------------------------------------------ rules
    def ramp_rules(self) -> None:
        for fam, spec in FAMILIES.items():
            exp_recent = self._exposure(spec["scope"], self.recent_start, self.asof)
            exp_base = self._exposure(spec["scope"], self.base_start, self.recent_start)
            recent, base, ever, last_before = Counter(), Counter(), Counter(), {}
            cents = Counter()
            sig_recent: dict[str, Counter] = defaultdict(Counter)
            for r in self.conn.execute(f"""SELECT payer_group, signal, payment_date d, shortfall_cents c FROM findings
                                           WHERE {self._where(fam, self.base_start)} AND {LIVE} AND payment_date IS NOT NULL
                                             AND payer_group IS NOT NULL"""):
                p, d = r["payer_group"], r["d"]
                if self.recent_start < d <= self.asof:
                    recent[p] += 1
                    cents[p] += max(r["c"] or 0, 0)
                    sig_recent[p][r["signal"]] += 1
                elif self.base_start < d <= self.recent_start:
                    base[p] += 1
                elif d <= self.base_start:
                    ever[p] += 1
                if d <= self.recent_start and d > last_before.get(p, ""):
                    last_before[p] = d
            for p, k in recent.items():
                n_recent, n_base = exp_recent.get(p, 0), exp_base.get(p, 0)
                if k < 3 or n_recent <= 0:
                    continue
                rate_recent = k / n_recent
                detail = {"recent_count": k, "recent_lines": n_recent, "baseline_count": base[p], "baseline_lines": n_base,
                          "recent_dollars": cents[p], "signals": dict(sig_recent[p].most_common(5)),
                          "recent_window": [self.recent_start, self.asof], "baseline_window": [self.base_start, self.recent_start]}
                sev = "high" if (cents[p] >= 250000 or k >= 10) else "medium"
                if base[p] == 0:
                    if n_base < 20:
                        continue        # no baseline volume with this payer: nothing to compare against
                    if ever[p] > 0:
                        quiet = (date.fromisoformat(self.recent_start) - date.fromisoformat(last_before[p])).days if p in last_before else None
                        detail["quiet_days"] = quiet
                        self._raise("RESUMED", sev, f"{p} has restarted {spec['label']}: {k} lines worth {money(cents[p])} in the last {RECENT_DAYS} days "
                                    f"after about {quiet} quiet days", detail, p, fam, None, rate_recent, 0.0, k, cents[p])
                    else:
                        self._raise("NEW_BEHAVIOR", sev, f"{p} has started {spec['label']}: {k} lines worth {money(cents[p])} in the last {RECENT_DAYS} days, "
                                    "never seen from this payer before", detail, p, fam, None, rate_recent, 0.0, k, cents[p])
                    continue
                if k < 4 or n_base <= 0:
                    continue
                rate_base = base[p] / n_base
                p_value = poisson_sf(k, rate_base * n_recent)
                detail.update({"recent_rate": round(rate_recent, 4), "baseline_rate": round(rate_base, 4), "p_value": round(p_value, 5)})
                if rate_recent >= 2 * rate_base and p_value < 0.01:
                    if fam in ("denial", "bundling"):
                        try:        # which code x reason drives it (remitwatch.selfcheck's pattern watch: extends RAMP)
                            from . import selfcheck
                            detail["breakdown"] = selfcheck.pattern_breakdown(self.conn, p, asof=self.asof)
                        except Exception as exc:       # noqa: BLE001  (the alert stands without its breakdown)
                            from . import runlog
                            runlog.caught(exc, "alerts:breakdown", level="warning")
                    self._raise("RAMP", sev, f"{p} is ramping up {spec['label']}: {k} of {n_recent:,} lines ({rate_recent:.1%}) in the last {RECENT_DAYS} days "
                                f"against {rate_base:.1%} over the prior six months, worth {money(cents[p])}", detail, p, fam, None, rate_recent, rate_base, k, cents[p])

    def rising_rule(self) -> None:
        """A slow climb: the last 91 days against the 365 days before them. A payer that adds a little every month never
        doubles its own recent rate, so the four-week rule alone would miss it."""
        recent_start = _shift(self.asof, -91)
        base_start = _shift(recent_start, -365)
        covered = {(a["payer_group"], a["family"]) for a in self.active.values() if a["kind"] in ("RAMP", "RESUMED", "NEW_BEHAVIOR")}
        for fam, spec in FAMILIES.items():
            exp_recent = self._exposure(spec["scope"], recent_start, self.asof)
            exp_base = self._exposure(spec["scope"], base_start, recent_start)
            recent, base, cents = Counter(), Counter(), Counter()
            for r in self.conn.execute(f"""SELECT payer_group, payment_date d, shortfall_cents c FROM findings
                                           WHERE {self._where(fam, base_start)} AND {LIVE} AND payment_date > ? AND payment_date <= ?
                                             AND payer_group IS NOT NULL""", (base_start, self.asof)):
                if r["d"] > recent_start:
                    recent[r["payer_group"]] += 1
                    cents[r["payer_group"]] += max(r["c"] or 0, 0)
                else:
                    base[r["payer_group"]] += 1
            for p, k in recent.items():
                n_recent, n_base = exp_recent.get(p, 0), exp_base.get(p, 0)
                if (p, fam) in covered or k < 6 or n_recent < 30 or n_base < 100 or base[p] == 0:
                    continue
                rate_recent, rate_base = k / n_recent, base[p] / n_base
                p_value = poisson_sf(k, rate_base * n_recent)
                if rate_recent >= 1.75 * rate_base and p_value < 0.01:
                    self._raise("RISING", "high" if (cents[p] >= 250000 or k >= 15) else "medium",
                                f"{p} has been climbing on {spec['label']}: {k} of {n_recent:,} lines ({rate_recent:.1%}) over the last three months "
                                f"against {rate_base:.1%} over the year before, worth {money(cents[p])}",
                                {"recent_count": k, "recent_lines": n_recent, "baseline_count": base[p], "baseline_lines": n_base, "recent_dollars": cents[p],
                                 "recent_rate": round(rate_recent, 4), "baseline_rate": round(rate_base, 4), "p_value": round(p_value, 5),
                                 "recent_window": [recent_start, self.asof], "baseline_window": [base_start, recent_start]},
                                p, fam, None, rate_recent, rate_base, k, cents[p], key=(p, fam, "rising"))

    def provider_rule(self) -> None:
        """One provider carrying a payer's downcoding: the lists payers keep are per provider."""
        start = _shift(self.asof, -90)
        spec = FAMILIES["downcoding"]
        exp = self._exposure("em4", start, self.asof, by_npi=True)
        hits: Counter = Counter()
        cents: Counter = Counter()
        for r in self.conn.execute(f"""SELECT payer_group, rendering_provider_npi npi, shortfall_cents c FROM findings
                                       WHERE {spec['where']} AND {LIVE} AND payment_date > ? AND payment_date <= ?
                                         AND rendering_provider_npi IS NOT NULL AND billed_code IN ('99204','99205','99214','99215')""", (start, self.asof)):
            hits[(r["payer_group"], r["npi"])] += 1
            cents[(r["payer_group"], r["npi"])] += max(r["c"] or 0, 0)
        for (payer, npi), k in hits.items():
            n = exp.get((payer, npi), 0)
            if k < 4 or n < k:
                continue
            k_other = sum(v for (p, x), v in hits.items() if p == payer and x != npi)
            n_other = sum(v for (p, x), v in exp.items() if p == payer and x != npi)
            if n_other < 30:
                continue
            rate, rate_other = k / n, k_other / n_other
            p_value = poisson_sf(k, max(rate_other, 0.002) * n)
            if rate >= 3 * max(rate_other, 0.002) and p_value < 0.01:
                name = self.names.get(npi) or npi
                self._raise("PROVIDER_TARGETED", "high" if k >= 8 else "medium",
                            f"{payer} is downcoding {name} far more than the rest of the practice: {k} of {n} level 4 and 5 visits ({rate:.0%}) "
                            f"in 90 days against {rate_other:.1%} for everyone else", {"npi": npi, "provider": name, "count": k, "visits": n, "others_count": k_other,
                                                                            "others_visits": n_other, "dollars": cents[(payer, npi)], "p_value": round(p_value, 5),
                                                                            "window": [start, self.asof]},
                            payer, "downcoding", npi, rate, rate_other, k, cents[(payer, npi)])

    def swing_rule(self) -> None:
        """SWING: one detection run added or removed far more open items or dollars than an analysis normally does (the levels,
        and how they were set, are above SWING_RISE_ITEMS). Every pair of consecutive runs whose later run is less than
        SWING_DAYS old and ran under this code's rules (DETECT_VERSION) is compared, so the alert is raised again by every
        run for seven days after the run that moved and never clears itself at the next quiet run; one a person
        acknowledged keeps that status (run() never resets it). A pair whose later run ran under other rules is history
        (misuse check CH-3): after a release, the old rules' own runs are not raised again as a big change.
        When the rules version changed between the two analyses (a release re-analyses every claim once) the alert says so
        and is info, not high."""
        from .detect import DETECT_VERSION      # read when the rule runs: the rules of the code that runs it
        have = {r[0] for r in self.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {"detection_runs", "progress_snapshots"} <= have:
            return
        from .runtime import practice_date
        today = date.fromisoformat(self.today)

        def recent(iso) -> bool:
            # the run's day where the practice is (a run at 9 PM Eastern ran that day, not UTC's next), as today is
            try:
                return (today - date.fromisoformat(practice_date(str(iso or "")))).days < SWING_DAYS
            except ValueError:
                return False
        runs = [dict(r) for r in self.conn.execute("""SELECT run_id, started_at, version FROM detection_runs WHERE started_at IS NOT NULL
                                                     ORDER BY finished_at, started_at, run_id""")]
        for before, after in zip(runs, runs[1:]):
            if recent(after["started_at"]) and after.get("version") == DETECT_VERSION:
                m = swing_between(self.conn, before, after)
                if m and m["over"]:
                    self._raise_swing(m)
        # One raised already stays raised all week with the numbers it was raised with, even when its two runs can no
        # longer be compared the same way (a journal entry folded late, a snapshot that is gone).
        for r in self.conn.execute("SELECT * FROM alerts WHERE kind='SWING' AND status != 'cleared'").fetchall():
            if r["alert_id"] not in self.active and recent(r["window_end"]):
                self.active[r["alert_id"]] = {k: r[k] for k in ("alert_id", "kind", "severity", "title", "detail", "payer_group", "family",
                                                               "scope", "metric", "baseline", "n_recent", "cents_recent",
                                                               "window_start", "window_end")}
                self.active[r["alert_id"]]["detail"] = _swing_raised_before(r["detail"])

    def _raise_swing(self, m: dict) -> None:
        before, after, t = m["before"], m["after"], m["total"]
        changed = (before.get("version") or "") != (after.get("version") or "")
        ours = changed and not m["files"]      # nothing was read in between: a release's rules did it all, and no file is to be checked
        since, at = _utc(before["started_at"]), _utc(after["started_at"])
        lead = _swing_lead(m)
        title = f"{lead} under new rules from a release" if changed else f"{lead}, far more than an analysis normally does"
        lines = [f"Open items in all categories (To do, Started and Sent): {t['before_n']:,} at the analysis before ({_when(since)}), "
                 f"{t['after_n']:,} after this analysis ({at}); {money(t['before_cents'])} before, {money(t['after_cents'])} after."]
        if t["people_n"] or t["people_cents"]:
            moved = (f"took {abs(t['people_n']):,} items ({money(abs(t['people_cents']))}) off the open list" if t["people_n"] < 0 else
                     f"put {t['people_n']:,} items ({money(abs(t['people_cents']))}) back on the open list" if t["people_n"] > 0 else
                     f"changed the open dollars by {_signed_money(t['people_cents'])}")
            lines.append(f"People's own status changes between the two analyses {moved}; that is left out of what this analysis did.")
        lines.append(f"What this analysis did: {_signed(t['change_n'])} open items, {_signed_money(t['change_cents'])}.")
        for c in sorted(m["by_category"], key=lambda c: (-abs(c["change_n"]), -abs(c["change_cents"]), c["category"])):
            if c["change_n"] or c["change_cents"]:
                lines.append(f"{c['label']}: {c['before_n']:,} to {c['after_n']:,} open items, this analysis {_signed(c['change_n'])} "
                             f"({_signed_money(c['change_cents'])}).")
        for c in sorted(m["by_category"], key=lambda c: (-(c["appeared_n"] + c["vanished_n"]), c["category"])):
            if c["appeared_n"] or c["vanished_n"]:
                lines.append(f"{c['label']}, item by item: {c['appeared_n']:,} appeared and {c['vanished_n']:,} vanished in this analysis "
                             f"({money(c['appeared_cents'])} on, {money(c['vanished_cents'])} off).")
        lines.append(_swing_files(m["files"], since))
        if changed:
            lines.append(f"The rules changed between the two analyses (version {before.get('version') or 'unknown'} to "
                         f"{after.get('version') or 'unknown'}): a release re-checks every claim once, so "
                         f"{'all' if ours else 'part or all'} of this change {'comes' if ours else 'can come'} from the release.")
        lines.append(SWING_NOTE_STAYS if ours else
                     f"This alert stays at the top of every page for {SWING_DAYS} days after the analysis, unless someone acknowledges it "
                     "once the files are checked.")
        lines.append(_swing_levels())
        action = SWING_NOTHING_TO_CHECK if ours else \
            (f"Before working new items, open the Data tab and check the files read since {_when(since)}. "
             f"If one is wrong, tell {SWING_CONTACT} and do not work the new items yet.")
        detail = {"run": after["run_id"], "run_before": before["run_id"], "at": after["started_at"], "since": before["started_at"],
                  "rules": [before.get("version"), after.get("version")], "rules_changed": changed,
                  "before": {"n": t["before_n"], "cents": t["before_cents"]}, "after": {"n": t["after_n"], "cents": t["after_cents"]},
                  "people": {"n": t["people_n"], "cents": t["people_cents"]}, "change": {"n": t["change_n"], "cents": t["change_cents"]},
                  "by_category": m["by_category"], "over": m["over"], "files": m["files"], "moves": m.get("moves"),
                  "headline": lead, "lines": lines,
                  "action": action, "nothing_to_check": ours}
        self._raise("SWING", "info" if changed else "high", title, detail, None, "swing", after["run_id"], t["change_n"], None,
                    abs(t["change_n"]), abs(t["change_cents"]), key=("swing", after["run_id"]))
        a = self.active[_aid("SWING", "swing", after["run_id"])]
        a["window_start"], a["window_end"] = before["started_at"], after["started_at"]       # the two runs, not a payment window

    def rate_rule(self) -> None:
        """RATE_CUT and RATE_RISE, one rule both ways: a payer's usual allowed amount for a code in the last 60 days of payments, against the 180
        days before them. The amount since was at most half as common before. One alert a payer and way, with every code that moved so. A rise asks
        for no work, so it is for information."""
        from .insurer_map import is_surgical
        from .insurer_moves import about_half
        recent_start = _shift(self.asof, -60)
        base_start = _shift(recent_start, -180)
        recent: dict[tuple, Counter] = defaultdict(Counter)
        base: dict[tuple, Counter] = defaultdict(Counter)
        paid: dict[tuple, list[tuple]] = defaultdict(list)
        kinds: dict[str, str] = {}
        for r in self.conn.execute("SELECT * FROM rate_points WHERE day > ? AND day <= ?", (base_start, self.asof)):
            key = (r["payer_group"], r["code"], r["tier"], r["pos_class"])
            kinds[r["payer_group"]] = r["payer_kind"]
            (recent if r["day"] > recent_start else base)[key][r["allowed_cents"]] += r["n"]
            paid[key].append((r["day"], r["allowed_cents"], r["n"]))
        moved: dict[tuple[str, bool], list[dict]] = defaultdict(list)       # (payer, whether down) -> the codes
        for key, cnt in recent.items():
            n_r, n_b = sum(cnt.values()), sum(base[key].values())
            if n_r < 12 or n_b < 30:
                continue
            mode_r, share_r = cnt.most_common(1)[0][0], cnt.most_common(1)[0][1] / n_r
            mode_b, share_b = base[key].most_common(1)[0][0], base[key].most_common(1)[0][1] / n_b
            if share_r < 0.5 or share_b < 0.5 or mode_b <= 0 or mode_b * 0.98 <= mode_r <= mode_b * 1.02:
                continue
            if 2 * base[key][mode_r] / n_b > share_r:       # two amounts side by side, for two products or two clinicians, change places by chance
                continue
            payer, code, tier, pos = key
            if is_surgical(code) and about_half(*sorted((mode_r, mode_b))):     # second procedures of the day: the map, which knows of the others, tells a real one
                continue
            moved[payer, mode_r < mode_b].append({
                "code": code, "tier": tier, "pos_class": pos, "old_cents": mode_b, "new_cents": mode_r, "pct": round(mode_r / mode_b - 1, 4),
                "since": self._since(code, paid[key], mode_r, recent_start), "recent_lines": n_r, "baseline_lines": n_b,
                "annual_cents": int(abs(mode_b - mode_r) * (n_r + n_b) * 365 / 240)})
        for (payer, down), items in moved.items():
            annual = sum(i["annual_cents"] for i in items)
            if annual < 25000:
                continue
            items.sort(key=lambda i: -i["annual_cents"])
            since = min(i["since"] for i in items)
            follows_medicare = kinds.get(payer) in ("medicare", "medicare_advantage", "medicaid") and since[5:7] == "01"
            codes = sorted({i["code"] for i in items})
            least, most = min(abs(i["pct"]) for i in items), max(abs(i["pct"]) for i in items)
            span = f"{least:.0%} to {most:.0%}" if round(least, 2) != round(most, 2) else f"{most:.0%}"
            shown = "; ".join(f"{i['code']} ${i['old_cents']/100:.2f} to ${i['new_cents']/100:.2f}" for i in items[:4])
            what = (f"its usual allowed amount on {len(codes)} code{'s' if len(codes) != 1 else ''} by {span} from about {_when(since)} "
                    f"({shown}), roughly {money(annual)} a year")
            medicares = "January changes at Medicare-based payers usually follow the fee schedule update."
            detail = {"codes": items, "since": since, "annual_cents": annual}
            rest = (payer, "rate", None, None, None, sum(i["recent_lines"] for i in items), annual)
            plans = self._plans_moved(payer, items, down)
            if down:
                self._raise("RATE_CUT", "info" if follows_medicare else ("high" if annual >= 500000 else "medium"),
                            f"{payer} cut {what} at current volume{plans}",
                            detail | {"note": medicares if follows_medicare else
                                      "No contract change explains this unless the payer sent notice; ask for the fee schedule in effect."}
                            | self._named("RATE_CUT", (payer, "rate", None), items), *rest)
            else:
                self._raise("RATE_RISE", "info", f"{payer} raised {what} more at current volume{plans}",
                            detail | {"note": f"{medicares} {CHECK_CHARGE}" if follows_medicare else CHECK_CHARGE}
                            | self._named("RATE_RISE", (payer, "rate", None), items), *rest)

    @staticmethod
    def _since(code: str, paid: list[tuple], now: int, recent_start: str) -> str:
        """The day of the first payment at a new amount. Where the payments fall into those before it and those since (insurer_moves), it is that day,
        whatever part of them the two windows still hold; else the first one of the last 60 days."""
        from .insurer_map import _same_price, is_surgical
        from .insurer_moves import changes
        got = changes(((day, per) for day, per, n in paid for _ in range(n)), is_surgical(code))
        return next((m.day for m in reversed(got) if _same_price(m.now, now)), None) or min(day for day, per, _n in paid if per == now and day > recent_start)

    def _named(self, kind: str, key: tuple, items: list[dict]) -> dict:
        """What keeps the change of a price from being news twice: every change this alert has told, now or before it last ended, and the 'mail'
        figure, which is another one only when a change is added (_mail_again, run). The same change: the same code and the same amount since,
        from a day no later than the last this alert looked at."""
        from .insurer_map import _same_price
        prev = self.conn.execute("SELECT detail, window_end FROM alerts WHERE alert_id = ?", (_aid(kind, *key),)).fetchone()
        told, until = (_detail(prev["detail"]).get("told") or [], prev["window_end"] or "") if prev else ([], "")
        way = ("code", "tier", "pos_class")
        added = [{k: i[k] for k in (*way, "new_cents", "since")} for i in items
                 if not any(all(t[k] == i[k] for k in way) and _same_price(t["new_cents"], i["new_cents"]) and i["since"] <= until for t in told)]
        told = told[-MOST_TOLD:] + added if added else told
        return {"told": told, "mail": _aid(*(t[k] for t in told for k in t))}

    def _map(self) -> bool:
        """Whether the insurer map is on file, with its part of moves and new plans (the serverless site has none)."""
        from . import insurer_map
        return bool(insurer_map.info(self.conn)) and len(self.conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name IN ('imap_moves', 'imap_new_plans')").fetchall()) == 2

    def _plans_moved(self, payer: str, items: list[dict], down: bool) -> str:
        """The plans behind a payer's change, the most allowed first: those it was seen at (the same code at the same amount since, from a visit not
        long before the first payment), else all of that payer's. In the app's own words, as the sheet for an insurer has them: an alert is mailed,
        so never by a name the practice gave a plan, nor by a '#' label."""
        try:
            if not self._map():
                return ""
            from .insurer_map import _same_price
            from .insurer_map_read import _plain
            from .insurer_moves import told
            plans = self.conn.execute("""SELECT p.plan_id, p.name, p.short_name FROM imap_plans p JOIN imap_lists l ON l.list_id = p.list_id
                                         LEFT JOIN imap_uses u ON u.plan_id = p.plan_id WHERE l.base = ? AND p.fold = ''
                                         GROUP BY p.plan_id, p.name, p.short_name ORDER BY SUM(u.year_allowed_cents) DESC, p.name""", (payer,)).fetchall()
            of = {r["cell_id"]: r for r in self.conn.execute("SELECT cell_id, plan_id, code FROM imap_cells WHERE cell_id IN (SELECT cell_id FROM imap_moves)")}
            at = {of[m["cell_id"]]["plan_id"] for m in told(self.conn) if (m["now_cents"] < m["before_cents"]) == down and any(
                      i["code"] == of[m["cell_id"]]["code"] and _same_price(i["new_cents"], m["now_cents"]) and m["day"] >= _shift(i["since"], -PAID_WITHIN)
                      for i in items)}
        except sqlite3.Error as exc:            # (the alert stands without its plans' names)
            from . import runlog
            runlog.caught(exc, "alerts:plans")
            return ""
        seen = [p for p in plans if p["plan_id"] in at]
        named = [_plain(p["name"], p["short_name"]) for p in seen or plans]
        s = "s" if len(named) > 1 else ""
        return (f". Seen at the plan{s} " if seen else f". Plan{s} of this payer: ") + _three(named) if named else ""

    def new_plan_rule(self) -> None:
        """NEW_PLAN: a plan whose first payment is of the last three months, as the insurer map has them (insurer_moves; none under 11 patients, and
        none where the file goes back less than a year). Told once: its key stays when its price list or its name changes."""
        from . import insurer_map
        try:
            plans = self.conn.execute("""SELECT p.plan_key, p.name, p.insurer, p.patients, n.first_month, n.was_patients, n.insurer_new, w.name was
                                         FROM imap_new_plans n JOIN imap_plans p ON p.plan_id = n.plan_id
                                         LEFT JOIN imap_plans w ON w.plan_id = n.was_plan_id""").fetchall() if self._map() else []
            until = (insurer_map.info(self.conn)["months"] or {}).get("to") if plans else None
        except sqlite3.Error as exc:            # (the other alerts stand; this one is as it was left once the tables can be read)
            from . import runlog
            runlog.caught(exc, "alerts:new_plans")
            return
        for p in plans:
            before = f"{p['was_patients']} of them were on {p['was']} before, so it may be that plan under a new name" if p["was"] else \
                f"Nothing from {p['insurer']} is on file before that month" if p["insurer_new"] else "It may be a plan you know under a new name"
            since = "are on it so far" if until and p["first_month"] > until else f"were on it by the end of {_month(until)}"
            self._raise("NEW_PLAN", "info", f"New plan: {p['name']}. Its first payment came in {_month(p['first_month'])}, and {p['patients']} patients "
                        f"{since}. {before}",
                        {"note": "If you know it, give it that name on the Insurers page. If you have a contract with it, check what it pays there.",
                         "mail": p["plan_key"]}, p["insurer"], None, None, None, None, p["patients"], None, key=(p["plan_key"],))

    def new_code_rule(self) -> None:
        seen: dict[tuple, list] = {}
        for r in self.conn.execute("""SELECT l.payer_name, cl.claim_filing_indicator cfi, a.reason_code rc, a.group_code g, MIN(l.payment_date) first, COUNT(*) n,
                                             SUM(CASE WHEN l.payment_date > ? THEN 1 ELSE 0 END) recent, SUM(CASE WHEN l.payment_date > ? THEN a.amount_cents ELSE 0 END) cents
                                      FROM adjustments a JOIN lines l ON l.line_key = a.line_key JOIN claims cl ON cl.claim_key = l.claim_key
                                      JOIN transactions t ON t.transaction_key = l.transaction_key
                                      WHERE t.superseded = 0 AND a.group_code IN ('CO','PI','OA') GROUP BY 1,2,3""", (self.recent_start, self.recent_start)):
            grp, kind = payer_group_kind(r["payer_name"], r["cfi"])
            s = seen.setdefault((grp, r["rc"]), ["9999", 0, 0, 0])
            s[0] = min(s[0], r["first"] or "9999")
            s[1] += r["n"]
            s[2] += r["recent"] or 0
            s[3] += r["cents"] or 0
        payer_first: dict[str, str] = {}
        for (grp, _rc), s in seen.items():
            payer_first[grp] = min(payer_first.get(grp, "9999"), s[0])
        for (grp, rc), s in seen.items():
            if s[0] > self.recent_start and s[2] >= 5 and payer_first[grp] <= self.base_start:
                self._raise("NEW_REASON_CODE", "medium" if s[3] >= 50000 else "info",
                            f"{grp} started using reason code {rc} ({carc_text(rc) or 'no description'}): {s[2]} lines, {money(s[3])} since {s[0]}",
                            {"reason_code": rc, "text": carc_text(rc), "lines": s[2], "cents": s[3], "first_seen": s[0]}, grp, "reason_code", rc, None, None, s[2], s[3])

    def deadline_rule(self) -> None:
        week = date.fromisoformat(self.today).isocalendar()
        horizon = _shift(self.today, 30)
        # the billers' money reaching its last day: the owner's work (detect.OWNER_WORK_SIGNALS: a contract question, a
        # payment vendor's fees) is the owner's to settle once, never an appeal a biller sends, so it is out of the figure
        # and named apart, once (owner_work below)
        from .detect import OWNER_WORK_SQL, OWNER_WORK_WORDS, pattern_windows
        from .insights import _not_skin, skin_held_sql
        # never the items the owner's skin substitute policy holds (remitwatch.states.SKIN_RULE): nobody works them before
        # their windows close, as they are out of Work now and Today's plan
        skin = _not_skin(self.conn)
        # the last day the money can be asked for, as Work and Today date it (states.last_day_sql): a last-chance item is due
        from .states import last_day_sql
        cols = {r[1] for r in self.conn.execute("PRAGMA table_info(findings)")}
        last = last_day_sql(self.today, has_legal="legal_deadline" in cols, has_closes="closes_on" in cols)
        # only what Work now lists: an item the rules put in Waiting, Done or Expired is no money reaching its last day
        # unworked (states.todo_sql; review E-3)
        from .states import todo_sql
        rows = [dict(r) for r in self.conn.execute(
            f"""SELECT payer_group, COUNT(*) n, SUM(shortfall_cents) cents, MIN({last}) first FROM findings
               WHERE status IN ('open','in_progress') AND {todo_sql(self.conn, self.today)} AND COALESCE(stale,0) = 0
                 AND actionable IN ('appeal','correct_and_resubmit')
                 AND signal NOT IN {OWNER_WORK_SQL}{skin}
                 AND {last} >= ? AND {last} <= ? GROUP BY 1 ORDER BY cents DESC""", (self.today, horizon))]
        rows = sorted(rows, key=lambda r: -(r["cents"] or 0))
        n, cents = sum(r["n"] for r in rows), sum(r["cents"] or 0 for r in rows)
        # the owner's routine-rate reviews and repricing requests (every rate pattern is the owner's work) whose claims'
        # own windows close in the period: each review once, with those claims' dollars
        held = {r[0] for r in self.conn.execute(f"SELECT finding_id FROM findings WHERE {skin_held_sql(self.conn)}")} if skin else set()
        mine: dict[str, int] = {}
        for fid, _grp, _code, d, _n, c in pattern_windows(self.conn, ("open", "in_progress"), today=self.today):
            if d and self.today <= d <= horizon and fid not in held:
                mine[fid] = mine.get(fid, 0) + (c or 0)
        owner = {"n": len(mine), "cents": sum(mine.values())}
        # raised for either part: the owner's claims reaching their windows are money that goes as surely as a biller's, so
        # they raise the alert on their own too (never a silent loss), said as the owner's and never added into the billers'
        if cents >= 100000 or owner["cents"] >= 100000:
            head = f"{n} open findings worth {money(cents)} reach their filing deadline by {horizon}" if n else ""
            if head:
                head += ": " + ", ".join(f"{r['payer_group']} {money(r['cents'])}" for r in rows[:4])
            mine_words = (f"{OWNER_WORK_WORDS}, apart: {owner['n']} with {money(owner['cents'])} of claims reaching their windows by then, "
                          "not counted here" if head else
                          f"{OWNER_WORK_WORDS}: {owner['n']} with {money(owner['cents'])} of claims reach their filing windows by {horizon}")
            title = ". ".join(x for x in (head, mine_words if owner["n"] else "") if x)
            self._raise("DEADLINE", "high" if max(cents, owner["cents"]) >= 1000000 else "medium", title,
                        {"count": n, "cents": cents, "horizon": horizon, "by_payer": rows[:15], "owner_work": owner},
                        None, "deadline", None, None, None, n, cents, key=("deadline", week[0], week[1]))

    def stale_rule(self) -> None:
        from .runtime import practice_date
        r = self.conn.execute("SELECT MAX(ingested_at) last FROM files WHERE kind='835'").fetchone()
        # the day the last file came where the practice is, as today is: a file read at 8:30 PM Eastern came that day
        last_ingest = practice_date(r["last"] or "") if r else ""
        behind = (date.fromisoformat(self.today) - date.fromisoformat(self.asof)).days
        since_ingest = (date.fromisoformat(self.today) - date.fromisoformat(last_ingest)).days if last_ingest else None
        if behind > max(STALE_DAYS, 14) or (since_ingest is not None and since_ingest > STALE_DAYS):
            # weeks missing, then newer files (misuse check CH-6): what to look for is those weeks' files, not new ones
            title = gap_words(self.gap) if self.gap else (
                f"No new remittances: the remittances on file reach {_when(self.asof)} for most payers ({behind} days ago) and the last new "
                f"file arrived {_when(last_ingest) if last_ingest else 'never'}. Check the TriZetto download and the Dropbox upload.")
            self._raise("STALE_FEED", "high", title,
                        {"newest_payment": self.asof, "days_behind": behind, "last_file_ingested": last_ingest, "days_since_ingest": since_ingest,
                         "gap": self.gap},
                        None, "feed", None, behind, STALE_DAYS, None, None, key=("feed",))

    # ------------------------------------------------------------------ run
    def evaluate(self) -> dict[str, dict]:
        """Compute the alerts that hold now without storing anything."""
        tables = {r[0] for r in self.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "findings" in tables and "exposure_daily" in tables:
            self.ramp_rules()
            self.rising_rule()
            self.provider_rule()
            self.rate_rule()
            self.new_plan_rule()
            self.new_code_rule()
            self.deadline_rule()
            self.swing_rule()
        self.stale_rule()
        self.never_came_rule()
        self.every_dollar_rule()
        if "ema_report_files" in tables:
            self.ema_rule()
        self.repair_rule()
        self.selfcheck_rule()           # last: the pattern watch does not repeat a payer RAMP or RISING already names
        return self.active

    def selfcheck_rule(self) -> None:
        """The self-check's alerts (remitwatch.selfcheck.alert_candidates): safe mode, failing checks and checks that could
        not run, near the limits, the weekly self-audit, the track record, money given up without a decision, and the
        pattern watch."""
        try:
            from . import selfcheck
            cands = selfcheck.alert_candidates(self.conn, today=self.today, active=self.active)
        except Exception as exc:       # noqa: BLE001  (logged; the other alerts stand)
            from . import runlog
            runlog.caught(exc, "alerts:selfcheck")
            return
        for a in cands:
            self._raise(a["kind"], a.get("severity") or "medium", a["title"], a.get("detail") or {}, a.get("payer_group"),
                        "selfcheck", None, None, None, a.get("n"), a.get("cents"), key=tuple(a["key"]))

    def never_came_rule(self) -> None:
        """REMITS_NEVER_CAME: a payer goes on paying while the remittances of some days, or of some weeks' claims, stopped
        arriving (remitwatch.missing_remits, worked out after each analysis). It clears by itself once they are in."""
        try:
            from . import missing_remits
            cands = missing_remits.alert_candidates(self.conn)
        except Exception as exc:        # noqa: BLE001  (logged; the other alerts stand)
            from . import runlog
            runlog.caught(exc, "alerts:missing_remits", level="warning")
            return
        for a in cands:
            self._raise(a["kind"], a["severity"], a["title"], a["detail"], a["payer_group"], "remits", None, None, None, a["n"], a["cents"],
                        key=tuple(a["key"]))

    def every_dollar_rule(self) -> None:
        """EVERY_DOLLAR: money the every-dollar check cannot place, or more that nobody is working than the week before
        (remitwatch.every_dollar_report, worked out after each analysis). It clears by itself."""
        try:
            from . import every_dollar_report
            cands = every_dollar_report.alert_candidates(self.conn)
        except Exception as exc:        # noqa: BLE001  (logged; the other alerts stand)
            from . import runlog
            runlog.caught(exc, "alerts:every_dollar", level="warning")
            return
        for a in cands:
            self._raise(a["kind"], a["severity"], a["title"], a["detail"], a["payer_group"], "every_dollar", None, None, None, a["n"], a["cents"],
                        key=tuple(a["key"]))

    def repair_rule(self) -> None:
        """SELF_REPAIR_FAILED: a self-repair rule (remitwatch.repair) ran out of attempts. The title says what failed,
        where, what was tried and the next step; it clears by itself once the target works again."""
        try:
            from . import repair
            cands = repair.alert_candidates(self.conn)
        except Exception as exc:        # noqa: BLE001
            from . import runlog
            runlog.caught(exc, "alerts:repair", level="warning")
            return
        for a in cands:
            self._raise(a["kind"], a["severity"], a["title"], a["detail"], None, "repair", None, None, None, a.get("n"), None,
                        key=tuple(a["key"]))

    def ema_rule(self) -> None:
        """REMITS_MISSING and EMA_STALE, from EMA's reports (remitwatch.ema_checks.alert_candidates), once the practice
        sends them."""
        try:
            if not self.conn.execute("SELECT 1 FROM ema_report_files LIMIT 1").fetchone():
                return
            from . import ema_checks as ec
            cands = ec.alert_candidates(self.conn, today=self.today)
        except (sqlite3.Error, ImportError, KeyError, TypeError, ValueError):
            return
        for a in cands:
            self._raise(a["kind"], a.get("severity") or "medium", a["title"], {"detail": a.get("detail"), "n": a.get("n"), "cents": a.get("cents")},
                        a.get("payer_group"), "ema", None, None, None, a.get("n"), a.get("cents"), key=tuple(a["key"]))

    def run(self) -> dict:
        self.evaluate()
        existing = {r["alert_id"]: dict(r) for r in self.conn.execute("SELECT * FROM alerts")}
        new_ids = []
        for aid, a in self.active.items():
            prev = existing.get(aid)
            # news that was told before its alert ended: it stands again as it was left, mailed or not, acknowledged or not
            back = prev and prev["status"] == "cleared" and a["kind"] in ONCE and mail_token(prev["detail"]) == mail_token(a["detail"]) is not None
            if back:
                new_ids.append(aid)             # (it is on the list again, so the serverless site has to make its copy again)
                self.conn.execute("UPDATE alerts SET status = CASE WHEN acknowledged_at IS NULL THEN 'new' ELSE 'acknowledged' END WHERE alert_id = ?", (aid,))
            if prev and (prev["status"] != "cleared" or back):
                # an alert that names lines its mail did not (the weekly self-audit's, rerun mid-week: its 'mail' figure
                # changed) is new again, so it is mailed again; otherwise it stands as it was mailed and acknowledged
                again = ", status='new', notified_at=NULL, acknowledged_at=NULL" if _mail_again(prev.get("detail"), a["detail"]) else ""
                self.conn.execute(f"""UPDATE alerts SET severity=?, title=?, detail=?, metric=?, baseline=?, n_recent=?, cents_recent=?,
                                      window_start=?, window_end=?, last_seen=?, run_id=?{again} WHERE alert_id=?""",
                                  (a["severity"], a["title"], a["detail"], a["metric"], a["baseline"], a["n_recent"], a["cents_recent"],
                                   a["window_start"], a["window_end"], self.now, self.run_id, aid))
            else:
                new_ids.append(aid)
                self.conn.execute("""INSERT OR REPLACE INTO alerts (alert_id, kind, severity, title, detail, payer_group, family, scope, metric, baseline,
                                     n_recent, cents_recent, window_start, window_end, first_seen, last_seen, status, acknowledged_at, notified_at, run_id)
                                     VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?, 'new', NULL, NULL, ?)""",
                                  (aid, a["kind"], a["severity"], a["title"], a["detail"], a["payer_group"], a["family"], a["scope"], a["metric"], a["baseline"],
                                   a["n_recent"], a["cents_recent"], a["window_start"], a["window_end"], self.now, self.now, self.run_id))
        cleared = [aid for aid, prev in existing.items() if aid not in self.active and prev["status"] != "cleared"]
        self.conn.executemany("UPDATE alerts SET status='cleared', last_seen=? WHERE alert_id=?", [(self.now, aid) for aid in cleared])
        self.conn.commit()
        return {"active": len(self.active), "new": len(new_ids), "cleared": len(cleared), "asof": self.asof,
                "by_kind": dict(Counter(a["kind"] for a in self.active.values()))}


def _detail(d: Any) -> dict:
    try:
        d = json.loads(d) if isinstance(d, str) else d
    except ValueError:
        return {}
    return d if isinstance(d, dict) else {}


def _mail_again(prev_detail: Any, detail: Any) -> bool:
    """Whether an alert standing from an earlier run names something its mail did not: its detail's 'mail' figure (the
    weekly self-audit's: the audit that last found new lines) changed. An alert whose earlier detail has no such figure (an
    older build's) stands as it was."""
    old, new = _detail(prev_detail), _detail(detail)
    return "mail" in old and bool(new.get("mail")) and new.get("mail") != old.get("mail")


def mail_token(detail: Any) -> str | None:
    """An alert's 'mail' figure (None for one with none): what its mail named. The serverless host keeps it with its record
    of what was mailed (cloud.MARKS), so a mark never puts back as mailed an alert that now names more."""
    v = _detail(detail).get("mail")
    return v if isinstance(v, str) and v else None


def run_alerts(conn: sqlite3.Connection, run_id: str | None = None, today: str | None = None) -> dict:
    return AlertEngine(conn, run_id, today).run()


SEV_ORDER = {"high": 0, "medium": 1, "info": 2}


def pending_notifications(conn: sqlite3.Connection) -> list[dict]:
    conn.row_factory = sqlite3.Row
    # a big change in one run is mailed whatever its severity: a release's is info, and it still moves the list people work
    rows = [dict(r) for r in conn.execute("""SELECT * FROM alerts WHERE status='new' AND notified_at IS NULL
                                             AND (severity IN ('high','medium') OR kind='SWING')""")]
    return sorted(rows, key=lambda a: (SEV_ORDER.get(a["severity"], 9), -(a["cents_recent"] or 0)))


def _swing_detail(a: dict) -> dict:
    d = a.get("detail")
    try:
        d = json.loads(d) if isinstance(d, str) else d
    except ValueError:
        d = None
    return d if isinstance(d, dict) else {}


def digest(alerts: list[dict], swings: list[dict] | None = None) -> str:
    """The alert mail. A big change in one run (`swings`: every one nobody has acknowledged, mailed before or not) leads it
    with its numbers and what to do; the other alerts follow, one line each."""
    lead = list(swings or [])
    known = {a.get("alert_id") for a in lead}
    lead += [a for a in alerts if a.get("kind") == "SWING" and a.get("alert_id") not in known]
    lines = [f"RemitWatch: {len(alerts)} new alert{'s' if len(alerts) != 1 else ''}", ""]
    for a in lead:
        d = _swing_detail(a)
        lines.append(f"[{a['severity'].upper()}] {a['title']}")
        lines += [f"  - {x}" for x in d.get("lines") or []]
        lines += [f"  What to do: {d['action']}", ""] if d.get("action") else [""]
    for a in alerts:
        if a.get("kind") != "SWING":
            lines.append(f"[{a['severity'].upper()}] {a['title']}")
    lines += ["", "Open the dashboard, Alerts tab, for the lines behind each alert. This message contains no patient information."]
    return "\n".join(lines)


def notify(conn: sqlite3.Connection, log=print) -> dict:
    """Send new alerts by email (SMTP settings of the weekly report) and to ALERT_WEBHOOK_URL when set. Each alert is sent once;
    a big change in one run that nobody has acknowledged also leads every later alert mail while it lasts."""
    alerts = pending_notifications(conn)
    if not alerts:
        return {"sent": 0}
    swings = [dict(r) for r in conn.execute("SELECT * FROM alerts WHERE kind='SWING' AND status='new' ORDER BY window_end DESC")]
    text = digest(alerts, swings)
    head = swings[0] if swings else alerts[0]
    sent_email = sent_hook = False
    try:
        from .report import email_report
        sent_email = email_report(text, subject=f"RemitWatch alert: {(_swing_detail(head).get('headline') or head['title'])[:90]}")
    except Exception as e:        # a mail failure must never stop the pipeline
        log(f"alert email failed: {e}")
    url = os.environ.get("ALERT_WEBHOOK_URL")
    if url:
        try:
            import requests
            r = requests.post(url, json={"text": text}, timeout=15)
            sent_hook = r.status_code < 300
        except Exception as e:
            log(f"alert webhook failed: {type(e).__name__}")       # the error text would carry the address, which is the secret
    if sent_email or sent_hook:
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        conn.executemany("UPDATE alerts SET notified_at=? WHERE alert_id=?", [(now, a["alert_id"]) for a in alerts])
        conn.commit()
    return {"sent": len(alerts) if (sent_email or sent_hook) else 0, "email": sent_email, "webhook": sent_hook, "pending": len(alerts)}
