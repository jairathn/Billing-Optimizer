"""
Weekly summary: what is new, what is due, what to do first.

Writes a Markdown report to data/reports/ and optionally emails it (SMTP).
"""
from __future__ import annotations

import json
import os
import smtplib
from datetime import date, datetime, timedelta, timezone
from email.message import EmailMessage
from typing import Any

from . import refunds, token_drug
from .store import Store

WEEKLY = 7          # REMITWATCH_REPORT_EVERY_DAYS's default: the weekly summary goes out once per ISO week (report_due)


def money(c) -> str:
    return f"${(c or 0) / 100:,.0f}"


def report_due(last_at: Any, last_day: Any, today: str, *, now: datetime | None = None) -> bool:
    """Whether the weekly summary is due in a run whose own day (where the practice is) is `today`, the same rule on both
    hosts. By default once per ISO week, Monday to Sunday, the week the self-audit counts (selfcheck.audit_due): due when
    the last one went out on a day of an earlier week (`last_day`; for a record kept before the day was, the practice's day
    of `last_at`, the time it went out), so the first run of each week that may send it does, with that week's money on
    the table, however early in the week it comes. REMITWATCH_REPORT_EVERY_DAYS set to another number spaces it that many
    days from the last one instead (0: every run). Never sent: due."""
    try:
        every = int(os.environ.get("REMITWATCH_REPORT_EVERY_DAYS", str(WEEKLY)))
    except ValueError:
        every = WEEKLY
    if not last_at and not last_day:
        return True
    if every != WEEKLY:
        try:
            at = datetime.fromisoformat(str(last_at).replace("Z", "+00:00"))
        except ValueError:
            return True
        at = at if at.tzinfo else at.replace(tzinfo=timezone.utc)
        return (now or datetime.now(timezone.utc)) - at >= timedelta(days=every)
    from .runtime import practice_date
    day = str(last_day or "")[:10] or practice_date(str(last_at or ""))
    try:
        last, cur = date.fromisoformat(day), date.fromisoformat(str(today)[:10])
    except ValueError:
        return True
    return last.isocalendar()[:2] < cur.isocalendar()[:2]


# The words of the weekly summary (DESIGN 2.2 and P14, unit ui-words): a status as the pages say it, what an item is in
# words (never its rule's code name), counts with their noun, and one date format. Every figure is the one it was.
STATUS_WORDS = {"open": "To do", "in_progress": "Started", "appealed": "Sent", "expired": "Expired (past every date to ask for it)",
                "settled": "Done or accepted (nothing left to ask for)", "resolved": "Paid", "lost": "Lost", "dismissed": "Let go", "reported": "Listed by mistake"}


def say_what(signal: str | None) -> str:
    from .insights import SIGNAL_LABELS
    label = (SIGNAL_LABELS.get(signal or "") or ("",))[0]
    return label or str(signal or "").replace("_", " ").lower().capitalize() or "Other"


def say_items(n: int, one: str = "item", many: str = "items") -> str:
    return f"{n:,} {one if n == 1 else many}"


def say_when(d: str | None, none: str = "") -> str:
    from .states import day
    return day(d) if d else none


def build_report(store: Store, run_id: str | None = None, sync_stats: dict | None = None, ingest_stats: dict | None = None,
                 detail: bool = False, today: str | None = None) -> str:
    """Summary report. The emailed version (detail=False) carries payer names, counts and dollars only; the saved file adds claim-level rows.
    `today`: the run's own day, taken once when it started (both cycles pass it), so the summary, the self-audit's check
    and its "this week" are of one day even when the run crosses midnight; the practice's day by the clock when none is
    passed."""
    from . import runtime
    today = str(today)[:10] if today else runtime.practice_today()
    q = store.query
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    last_run = q("SELECT * FROM detection_runs ORDER BY started_at DESC LIMIT 1")
    run_id = run_id or (last_run[0]["run_id"] if last_run else None)
    lines = [f"# RemitWatch weekly report ({now})", ""]
    meta = q("SELECT COUNT(*) n, MAX(payment_date) last_payment FROM transactions WHERE superseded=0")[0]
    lines.append(f"Remits in store: {meta['n']:,} (latest payment date {meta['last_payment']}).")
    if sync_stats and sync_stats.get("skipped"):
        lines.append(f"Dropbox sync: {sync_stats['skipped']}.")
    elif sync_stats:
        lines.append(f"Dropbox sync: {sync_stats.get('downloaded', 0)} new files downloaded, {sync_stats.get('unchanged', 0)} unchanged, {sync_stats.get('errors', 0)} errors ({sync_stats.get('mode')} listing).")
    if ingest_stats:
        lines.append(f"Ingested: {ingest_stats.get('remits', 0)} remits, {ingest_stats.get('ema', 0)} EMA exports, {ingest_stats.get('claims_837', 0)} claim files.")
    lines.append("")
    try:
        alerts = q("SELECT severity, title FROM alerts WHERE status IN ('new','acknowledged') ORDER BY CASE severity WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END, cents_recent DESC LIMIT 25")
    except Exception:
        alerts = []
    lines.append("## Alerts")
    lines += [f"- [{a['severity']}] {a['title']}" for a in alerts] or ["No active alerts."]
    lines.append("")
    # the owner's work (a contract question, a payment vendor's fees: detect.OWNER_WORK_SIGNALS) is out of the open statuses,
    # the billers' money: it is said once, in its own section below. A closed status keeps every item
    from .detect import owner_work_sql
    own = owner_work_sql()
    # a person's report that an item was listed by mistake is a row of its own, never Paid or Sent (remitwatch.mistakes)
    reported = mistakes_sql(store)
    # what is past every date to ask for it is a row of its own too, and so is what the analysis found done or accepted though nobody
    # closed it: neither is money still to do, started or sent; an item a person took up since the run is theirs again (todo_sql)
    from .states import todo_sql
    fcols = {r[1] for r in store.conn.execute("PRAGMA table_info(findings)")}
    states = "work_state" in fcols
    # money paid too much is no money to get back, whatever the item's own category (remitwatch.refunds): on the refunds list
    paid_back = f" AND NOT (status IN ('open','in_progress','appealed') AND {refunds.aside_sql()})" if "state_rule" in fcols else ""
    over = f"status IN ('open','in_progress','appealed') AND NOT {todo_sql(store.conn, today)} AND work_state" if states else "0 AND 'x'"
    prog = q(f"""SELECT CASE WHEN {reported} THEN 'reported' WHEN {over} = 'expired' THEN 'expired' WHEN {over} IN ('done','accepted') THEN 'settled'
                             ELSE status END status, COUNT(*) n, SUM(shortfall_cents) cents,
                        SUM(recovered_cents) rec FROM findings
                 WHERE category IN ('downcoding','bundling','denial','underpayment') AND COALESCE(stale,0)=0
                   AND NOT (status IN ('open','in_progress','appealed') AND {own}){paid_back} GROUP BY 1""")
    by = {r["status"]: r for r in prog}
    lines.append("## Items by status")
    lines.append("| status | items | dollars |")
    lines.append("|---|---:|---:|")
    for st in STATUS_WORDS:
        if st in by:
            lines.append(f"| {STATUS_WORDS[st]} | {by[st]['n']:,} | {money(by[st]['rec'] if st == 'resolved' else by[st]['cents'])} |")
    lines.append("")
    yr = _year(store, today)
    lines += year_section(store, yr, today)
    lines += mistakes_section(store, today)
    # stale rows (worked findings the rules no longer produce, kept for their notes) are left out of every count here
    new = q("""SELECT category, signal, COUNT(*) n, SUM(shortfall_cents) cents FROM findings
               WHERE first_seen = (SELECT MAX(first_seen) FROM findings WHERE COALESCE(stale,0)=0) AND COALESCE(stale,0)=0
                 AND category IN ('downcoding','bundling','denial','underpayment','fees')
               GROUP BY 1,2 ORDER BY cents DESC""")
    lines.append("## New since the last analysis")
    if new:
        lines.append("| category | what | items | dollars |")
        lines.append("|---|---|---:|---:|")
        for r in new:
            lines.append(f"| {r['category']} | {say_what(r['signal'])} | {r['n']} | {money(r['cents'])} |")
    else:
        lines.append("Nothing new.")
    lines.append("")
    # the practice's day (runtime.practice_today, or the run's own): a window is open until midnight where the practice is
    horizon = (date.fromisoformat(today) + timedelta(days=45)).isoformat()
    from .detect import OWNER_WORK_SQL
    from .insights import _not_skin
    # the owner's skin substitute policy holds some items out of the work (remitwatch.states.SKIN_RULE): never in what is
    # due or appealable here, counted in a section of their own below. The owner's work is out too (OWNER_WORK_SQL): the
    # routine-rate reviews and repricing requests among it, whose claims close on their own days, are the owner's questions
    skin = _not_skin(store.conn)
    from .states import last_day_sql, todo_sql
    last = last_day_sql(today, has_legal="legal_deadline" in fcols, has_closes="closes_on" in fcols)
    # what is due and still appealable is what Work now lists (the To do and Started items the rules keep there, as
    # Today's step 1 counts them), never an item the rules put in Waiting, Done or Expired (review E-3)
    todo = "status IN ('open','in_progress') AND " + todo_sql(store.conn, today)
    # (one open only past a limit nobody confirmed has no day to name: remitwatch.usual_limit)
    past = "(COALESCE(late_kind, '') <> '' AND COALESCE(late_until, '') = '')" if {"late_kind", "late_until"} <= fcols else "0"
    due = q(f"""SELECT signal, payer_group, patient_control_number, service_date, procedure_code, shortfall_cents, {last} AS appeal_deadline, {past} AS past_usual
               FROM findings WHERE {todo} AND COALESCE(stale,0)=0 AND actionable IN ('appeal','correct_and_resubmit') AND {last} BETWEEN ? AND ?
                 AND signal NOT IN {OWNER_WORK_SQL}{skin}
               ORDER BY {last}, shortfall_cents DESC LIMIT 40""", (today, horizon))
    due_n = q(f"""SELECT COUNT(*) n FROM findings WHERE {todo} AND COALESCE(stale,0)=0 AND actionable IN ('appeal','correct_and_resubmit')
                  AND {last} BETWEEN ? AND ? AND signal NOT IN {OWNER_WORK_SQL}{skin}""", (today, horizon))[0]["n"]
    due = [dict(r) for r in due]
    lines.append("## Appeals due in the next 45 days")
    if due and not detail:
        lines.append(f"{say_items(due_n, 'item is', 'items are')} due; open Work in RemitWatch for the list.")
    elif due:
        lines.append("| due | payer | claim | date of service | code | what | dollars |")
        lines.append("|---|---|---|---|---|---|---:|")
        for r in due:
            lines.append(f"| {'now: past the usual limit' if r['past_usual'] else say_when(r['appeal_deadline'])} | {r['payer_group']} | {r['patient_control_number']} | {say_when(r['service_date'])} | "
                         f"{r['procedure_code'] or ''} | {say_what(r['signal'])} | {money(r['shortfall_cents'])} |")
    else:
        lines.append("Nothing due.")
    lines.append("")
    top = [dict(r) for r in q(f"""SELECT payer_group, COUNT(*) n, SUM(shortfall_cents) cents FROM findings
               WHERE {todo} AND COALESCE(stale,0)=0 AND category IN ('downcoding','bundling','denial','underpayment') AND {last} >= ?
                 AND signal NOT IN {OWNER_WORK_SQL}{skin} GROUP BY 1""", (today,))]
    top = sorted(top, key=lambda r: -(r["cents"] or 0))[:10]
    lines.append("## Open, still appealable, by payer")
    lines.append("| payer | items | dollars |")
    lines.append("|---|---:|---:|")
    for r in top:
        lines.append(f"| {r['payer_group']} | {r['n']} | {money(r['cents'])} |")
    lines.append("")
    fix = q(f"""SELECT signal, COUNT(*) n, SUM(shortfall_cents) cents FROM findings WHERE {todo} AND COALESCE(stale,0)=0 AND actionable='correct_and_resubmit' AND {last} >= ?
                 AND signal NOT IN {OWNER_WORK_SQL}{skin} GROUP BY 1 ORDER BY cents DESC""", (today,))
    lines.append("## Correctable billing errors (resubmit, no appeal needed)")
    for r in fix:
        lines.append(f"- {say_what(r['signal'])}: {say_items(r['n'], 'line', 'lines')}, {money(r['cents'])}")
    lines.append("")
    lines += owner_section(store, today, yr)
    lines += skin_section(store, today)
    lines += owner_rule_section(store, today)
    lines += ema_section(store, today)
    lines += table_section(store, today)
    lines += misses_section(store, today)
    # (a drug billed at a token charge is a question on the owner's own line, above: never a line for information)
    info = q("SELECT title FROM findings WHERE category='info' AND signal != ? AND COALESCE(stale,0)=0 ORDER BY signal, year", (token_drug.SIGNAL,))
    if info:
        lines.append("## Context")
        for r in info:
            lines.append(f"- {r['title']}")
    return "\n".join(lines)


def _year(store: Store, today: str) -> dict | None:
    """The scoreboard's figures from Jan 1, 2026 as read today (results.year_figures), read once for the email's year
    section and the owner's section; None when they cannot be read (both sections then say what they can; logged)."""
    from . import runlog
    from .results import year_figures
    try:
        return year_figures(store.conn, today)
    except Exception as exc:        # noqa: BLE001  (the rest of the report stands; the error is logged)
        runlog.caught(exc, "report.year_figures")
        return None


def year_section(store: Store, yr: dict | None = None, today: str | None = None) -> list[str]:
    """What RemitWatch recovered (money after work in it) and, apart, what came back with no work in it inside the payer's
    answer time (results.recovered_lines, the owner's decision of 29 Nov 2026: "RemitWatch hasn't saved us any money
    because nothing has been worked on the platform yet"), then the scoreboard's totals from Jan 1, 2026, one line each:
    items worked, money back with its part after RemitWatch flagged it, lost to deadlines, given up without a decision.
    The figures Results shows, as read today (the run's day when passed, else the practice's by the clock; one definition
    each); nothing when they cannot be read. yr: the year's figures already read (_year)."""
    from . import runlog, runtime
    from .results import recovered_lines, year_lines
    try:
        today = today or runtime.practice_today()
        got = recovered_lines(store.conn, today) + year_lines(store.conn, today, yr=yr)
    except Exception as exc:        # noqa: BLE001  (the rest of the report stands; the error is logged)
        runlog.caught(exc, "report.year_section")
        return []
    return [f"- {x}" for x in got] + [""] if got else []


def owner_section(store: Store, today: str, yr: dict | None = None) -> list[str]:
    """The owner's open questions, once, on a line of their own (results.owner_work_figure, the figure the scoreboard gives
    them): a contract question or a payment vendor's fees (detect.OWNER_WORK_SIGNALS), in none of the billers' money
    above, with what their windows took since Jan 1, 2026. Nothing when there is none (or when it cannot be read)."""
    from . import runlog
    from .results import owner_line, owner_work_figure
    try:
        # with the year's figures unreadable, the open questions alone (what their windows took is said when they can be read)
        line = owner_line(owner_work_figure(store.conn, today, yr=yr if yr is not None else {"weeks": {}, "flag_known": False}), money)
    except Exception as exc:        # noqa: BLE001  (the rest of the report stands; the error is logged)
        runlog.caught(exc, "report.owner_section")
        return []
    return ["## For the owner", line, ""] if line else []


def mistakes_sql(store: Store) -> str:
    """'The item stands as a person's report that it was listed by mistake' (remitwatch.mistakes.reported_sql), or '0'
    for a store that keeps no reports."""
    from . import mistakes
    has = store.conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='item_reports'").fetchone()
    return mistakes.reported_sql("findings.") if has else "0"


def mistakes_section(store: Store, today: str | None = None) -> list[str]:
    """One line: the items people reported as listed by mistake this week ("Already worked or paid?"), by reason, and the
    top patterns, in counts and dollars (remitwatch.mistakes.week_line: no patient, claim, person or note). Nothing when
    it cannot be read. today: the run's day (else the practice's by the clock)."""
    from . import mistakes, runlog, runtime
    try:
        return [f"- {mistakes.week_line(store.conn, today or runtime.practice_today())}", ""]
    except Exception as exc:        # noqa: BLE001  (the rest of the report stands; the error is logged)
        runlog.caught(exc, "report.mistakes_section")
        return []


def skin_section(store: Store, today: str) -> list[str]:
    """The money the owner's skin substitute policy lets go (results.skin_policy_figure, the one figure Today and Results
    show): by payer and by reason, with what is still inside a window; never counted as given up or as lost."""
    from .results import skin_policy_figure
    from .runtime import practice_date
    sk = skin_policy_figure(store.conn, today)
    if sk.get("default") and not sk["n"] and not sk.get("other_written_off_cents"):
        # off as the owner decided on 29 Nov 2026 and never switched on: nothing is set aside, so no section (skin
        # substitute items are in the work above, each with its label)
        return []
    out = ["## Skin substitutes, not pursued (the owner's policy)"]
    at = str(sk.get("at") or "")
    when = say_when(at if len(at) <= 10 else practice_date(at))       # the switch's day where the practice is
    if not sk["on"]:
        out.append(f"The owner turned the policy off on {when}: skin substitute items are worked like any other from the next analysis.")
        if sk["n"]:
            # an item whose last window closed while the policy held it stays let go by it (states.skin_on_at)
            out.append(f"{say_items(sk['n'])}, {money(sk['cents'])}, whose windows closed while it was on stay let go by it.")
    elif not sk["n"]:
        out.append("No skin substitute item is open: nothing is set aside.")
    else:
        out.append(f"The owner decided on Nov 28, 2026 not to pursue skin substitutes (in force since {when}): {say_items(sk['n'])}, "
                   f"{money(sk['cents'])}, of it {money(sk['recoverable_cents'])} still inside a window. They are off the work lists and "
                   "counted here, never as given up or lost.")
    if sk.get("other_written_off_cents"):
        # written off in EMA while the policy was in force on items it does not hold (one whose windows had closed before the
        # owner decided, one turned back to the work since): the policy's money too, never given up (results.live_sql)
        out.append(f"EMA wrote off {money(sk['other_written_off_cents'])} on {say_items(sk['other_written_off_n'])} the policy does "
                   "not hold while it was in force: let go by the owner's policy too, never counted as given up.")
    if sk["n"]:
        out += ["| payer | items | dollars | still inside a window |", "|---|---:|---:|---:|"]
        out += [f"| {r['payer_group']} | {r['n']} | {money(r['cents'])} | {money(r['recoverable_cents'])} |" for r in sk["by_payer"][:10]]
        out += ["", "| reason | items | dollars |", "|---|---:|---:|"]
        out += [f"| {r['reason'] or 'none given'}{': ' + r['text'] if r.get('text') else ''} | {r['n']} | {money(r['cents'])} |" for r in sk["by_reason"][:10]]
    out.append("")
    return out


def owner_rule_section(store: Store, today: str) -> list[str]:
    """What the owner's rule for a code from every payer lets go (results.owner_rule_figure, the one figure Today and Results
    show; the owner's decision of 1 Dec 2026: 77600 is never pursued, from any payer): on its own line, by payer; never
    counted as given up or as lost. Nothing when no such rule has let anything go."""
    from .results import owner_rule_figure
    fig = owner_rule_figure(store.conn, today)
    if not (fig["n"] or fig["parts_n"]):
        return []
    out = ["## Not pursued by the owner's rule", fig["words"],
           "They are off the work lists and counted here, never as given up or lost."]
    if fig["by_payer"]:
        out += ["", "| payer | items | dollars |", "|---|---:|---:|"]
        out += [f"| {r['payer_group']} | {r['n']} | {money(r['cents'])} |" for r in fig["by_payer"][:10]]
    out.append("")
    return out


def table_section(store: Store, today: str) -> list[str]:
    """Money on the table (remitwatch.selfcheck.money_table, the one reader Results, Today and the Data tab use): the
    weekly self-audit's figure with its date and its parts by kind, or that it was not measured this week and the last
    figure, never a figure without its date. Counts and dollars only."""
    from . import runlog, selfcheck
    try:
        words = selfcheck.money_table(store.conn, today)["words"]
    except Exception as exc:        # noqa: BLE001  (the rest of the report stands; the error is logged)
        runlog.caught(exc, "report.table_section")
        return []
    return ["## Money on the table"] + list(words["email"]) + [""]


def misses_section(store: Store, today: str) -> list[str]:
    """The week's items listed but already handled (remitwatch.hindsight's miss record), by the evidence that showed it
    and by pattern, in counts and dollars (the weekly self-audit keeps the same figures): for people to fix the rules."""
    from . import hindsight, runlog
    try:
        return hindsight.week_lines(hindsight.week_summary(store.conn, today))
    except Exception as exc:        # noqa: BLE001  (the rest of the report stands; the error is logged)
        runlog.caught(exc, "report.misses_section")
        return []


def _meta(store: Store, key: str):
    try:
        r = store.conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return json.loads(r[0]) if r and r[0] else None
    except (ValueError, TypeError, Exception):     # noqa: BLE001  (a store without the table, or an unreadable value)
        return None


def ema_section(store: Store, today: str | None = None) -> list[str]:
    """What EMA's A/R and Production reports add (counts and dollars only): the work nobody has touched, what EMA showed
    paid this week (items closed), claims that never left EMA, payments EMA never posted, automatic write-offs still
    appealable, and the A/R accounted for. Empty until the practice sends the reports. today: the run's day (else the
    practice's by the clock)."""
    wiring = _meta(store, "ema:wiring") or {}
    if not wiring.get("on"):
        return []
    q = store.query
    cols = {r["name"] for r in q("PRAGMA table_info(findings)")}
    if "ema_outcome" not in cols:
        return []
    out = ["## From EMA's reports"]
    from . import runtime
    from .states import todo_sql
    today = today or runtime.practice_today()
    # counts of work read what Work now lists, never an item the rules closed or put in Waiting (review E-3)
    todo = todo_sql(store.conn, today)
    unworked = _meta(store, "ema:unworked") or {}
    if unworked:
        out.append(f"- Untouched work inside its window: {say_items(unworked.get('n', 0))}, {money(unworked.get('cents'))} "
                   f"(EMA's postings through {say_when(unworked.get('data_through'), 'the newest data')})")
    # this week: closed since the start of the practice's day a week ago (a stored time, compared as the store writes them;
    # never SQL's datetime('now'), which is UTC and written with a space that a stored time passes all its day)
    week = q("""SELECT COUNT(*) n, COALESCE(SUM(recovered_cents),0) cents FROM findings WHERE status='resolved' AND COALESCE(stale,0)=0
                AND auto_note IS NOT NULL AND (auto_note LIKE 'EMA shows%' OR auto_note LIKE 'Rebilled to%')
                AND status_changed_at >= ?""", (runtime.practice_day_start(runtime.practice_today(-7)),))[0]
    out.append(f"- Closed this week because EMA shows them paid: {say_items(week['n'])}, {money(week['cents'])}")
    # (a payment the payer made twice is money paid too much, never money to post: remitwatch.refunds)
    paid_back = f"AND category <> 'refund' AND NOT {refunds.aside_sql()}" if "state_rule" in cols else ""
    for sig, words in (("NOT_SENT", "Claims that never left EMA"), ("REMIT_NOT_POSTED", "Payments on an 835 that EMA never posted")):
        r = q(f"""SELECT COUNT(*) n, COALESCE(SUM(shortfall_cents),0) cents FROM findings WHERE signal=? AND COALESCE(stale,0)=0
                 AND status IN ('open','in_progress') AND {todo} {paid_back}""", (sig,))[0]
        out.append(f"- {words}: {r['n']:,}, {money(r['cents'])}")
    # still appealable by a biller: the owner's work (detect.OWNER_WORK_SIGNALS) is a contract question no biller appeals,
    # said once in the owner's own section, as Today's count of the same write-offs leaves it out
    from .detect import owner_work_sql
    from .states import last_day_sql
    last = last_day_sql(today, has_legal="legal_deadline" in cols, has_closes="closes_on" in cols)
    auto = q(f"""SELECT COUNT(*) n, COALESCE(SUM(shortfall_cents),0) cents FROM findings WHERE ema_outcome='auto_written_off'
                 AND COALESCE(stale,0)=0 AND status IN ('open','in_progress') AND {todo} AND {last} >= ? AND NOT {owner_work_sql()}""",
             (today,))[0]           # the practice's day, never SQL's date('now') (UTC)
    out.append(f"- Written off automatically by EMA and still appealable: {say_items(auto['n'])}, {money(auto['cents'])}")
    acc = _meta(store, "ema:ar_accounted") or {}
    if acc.get("buckets"):
        labels = acc.get("labels") or {}
        total = acc.get("total") or {}
        out.append(f"- The insurance A/R of {say_when(acc.get('as_of'), 'the newest pull')}: {total.get('n', 0):,} rows, {money(total.get('cents'))}"
                   + ("" if acc.get("adds_up") else " (the buckets do not add up: tell the maintainer)"))
        for key, b in acc["buckets"].items():
            if b.get("n"):
                out.append(f"  - {labels.get(key, key)}: {b['n']:,}, {money(b.get('cents'))}")
    out.append("")
    return out


def save_report(text: str, out_dir: str = "data/reports") -> str:
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, f"remitwatch-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M')}.md")
    with open(path, "w") as fh:
        fh.write(text)
    return path


def email_report(text: str, subject: str = "RemitWatch weekly report") -> bool:
    host = os.environ.get("SMTP_HOST")
    to = os.environ.get("REPORT_TO")
    if not host or not to:
        return False
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = os.environ.get("SMTP_FROM", os.environ.get("SMTP_USER", "remitwatch@localhost"))
    msg["To"] = to
    msg.set_content(text)
    port = int(os.environ.get("SMTP_PORT", "587"))
    with smtplib.SMTP(host, port, timeout=30) as s:
        if os.environ.get("SMTP_STARTTLS", "1") == "1":
            s.starttls()
        if os.environ.get("SMTP_USER"):
            s.login(os.environ["SMTP_USER"], os.environ.get("SMTP_PASS", ""))
        s.send_message(msg)
    return True
