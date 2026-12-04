"""
Listed by mistake: a person's one-click report that an item on a list was already worked or paid.

The owner, 1 Dec 2026: the practice manager must never again come back with "this has already been worked", and "learn
and encode every single pattern". Rules fix the patterns found so far; this module gives the billers one click to say so
on any item, takes the item off everyone's list at once as that person's decision, and turns the reports into the
patterns report that shows what to encode next.

A report. The button "Already worked or paid?" on an item's Work now row and in its panel opens a short choice (REASONS):
    worked_done     Already worked, nothing more to do         done
    worked_waiting  Already worked, waiting on the payer        Sent, waiting until the follow-up day (FOLLOW_UP_DAYS unless
                                                                the person picks another); back on Work now that day unless
                                                                a payer answer dated after the report has come (then done)
    paid            Already paid (this payer, another, the patient)  done
    paid_right      Paid right, nothing is owed                done
    patient         The patient's to pay: billed to the patient  done (the patient's side is a list of its own)
    not_owed        Not owed for another reason                 done
    other           Something else: a short note says what      done
with an optional note on any choice. It is a person's decision and goes through the machinery every person's status goes
through (actions.apply_status: Paid with $0.00 recovered, or Sent for the waiting choice (STATUS_OF); a 'manual' line in the
item's history, so actions.LAST_DECISION and detect.save keep it; and a row of the decision log, item_decisions, with the
reason), so no later run overwrites it. A payment the payer makes after a waiting report closes its Sent as Paid, as any
payment after a person's Sent does (detect.save), and that money is counted as money after the flag, never as a report.
The item's state is decided by remitwatch.states like any other (its rule for a report: RULES), and the report writes the
state it gives at once, so every list and count shows it before the next run. "Put it back on the list" undoes it: the item
gets back the status and the state it had, and the undo is recorded too. It is an Undo, as the panel's Undo of a status is
(actions.undo_change; release brief of 4 Dec, (b)): the report's own line is kept as undone and the put-back's line is an
Undo line, so neither is anyone's work on the scoreboard, Today, People or the weekly email, the item's history still
shows both, and a day of work the report's line gave the item (findings.work_days) goes with it. Never a day of real work:
the report records the item's days of work just before it (item_reports.work_days_before), and a day among them, or one
the item's evidence on file gives without the report's lines, stays (_take_back). A person's later status (a Started,
another report) ends the report in force (actions.end_reports): the later decision wins and both stay on record. A report
is in force only while the item stands as the report left it (in_force_sql): a status the run sets by itself (the Paid it
finds on a payment that came after a waiting report) supersedes it, so "Put it back on the list" never reopens that Paid,
and a held run that puts the item back as it was brings the report back with it.

Counting (the owner's rules 2 and 5). A report is not a recovery ($0.00 recovered, never a Paid the Results tab counts),
not a write-off, not money lost and never "given up without a decision" (it is a person's decision). The money accounting
is unchanged: the line's money is where the payer and EMA put it. Reports count apart, as "Listed by mistake": items and
dollars by reason, week by week, and by pattern (signal, payer group, procedure code, CARC group and reason), each pattern
with the items like it still on Work now (same signal, payer group, procedure code and CARC group: the one definition,
api._filters' pattern). Each item counts once: its newest report that was neither undone nor kept out. The daily spot
checks' "disagree" answers with reason already_worked or already_paid on an item picked from Work now or Waiting count as
reports too (SPOT_REASONS): a new answer reports the item through this machinery (api), an older one is counted as it is.

Storage: item_reports (in store.DDL, so every store, the serverless store image and the dashboard's copy have it;
cloud.SERVING_TABLES carries its rows into the copy; ensure_schema adds a column it gained since, NEWER_COLUMNS, where a
store, an image or a copy an older release made lacks it). On a server a report is applied to the store at once; on
Vercel it is a journal entry ('report', 'report_undo') applied at once to the dashboard's copy and folded into the store
image by the next run (actions.apply), as a status is. A person's free-text note stays in the store (the item's history
and this table): never in a state basis, a log line, an event detail, a manifest or the diagnostic bundle (bundle_counts
leaves it out).
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from datetime import date, datetime, timedelta, timezone
from typing import Any, Iterable

VERSION = "1"                   # the rules of a report's state and its counting: the decision log names it
REASONS = {
    "worked_done": "Already worked, nothing more to do",
    "worked_waiting": "Already worked, waiting on the payer",
    "paid": "Already paid",
    "paid_right": "Paid right, nothing is owed",
    "patient": "The patient's to pay",
    "not_owed": "Not owed for another reason",
    "other": "Something else",
}
WAITING = "worked_waiting"
NOTE_REQUIRED = frozenset({"other"})
# the spot checks' reasons that say an item was listed by mistake (results.SPOT_REASONS), and the strata an item was
# picked from while it was listed (results.SPOT_STRATA): a done item checked is not a listing
SPOT_REASONS = {"already_worked": "worked_done", "already_paid": "paid"}
SPOT_LISTED = ("work_now", "waiting")
FOLLOW_UP_DAYS = 30
FOLLOW_UP_MAX_DAYS = 365
NOTE_MAX = 5000                 # the same limit as a status note (api.MAX_NOTES)
REPORT_NOTE = "Listed by mistake"
UNDO_NOTE = "Put back on the list"
# the statuses of an item on a list: a report is taken only where the person's page showed one of these
REPORTABLE = ("open", "in_progress", "appealed")
# the states of an item on a list (Work now, Waiting, Can't be checked): only such an item can be reported (api)
LISTED = ("work_now", "waiting", "cant_check")
# The status a report sets, through actions.apply_status like any person's status. Every choice that says nothing more is
# to be done is Paid with $0.00 recovered (the owner's Done of decision 2 is the same: a person's decision, never money).
# "Already worked, waiting on the payer" is Sent: the item is open and waits on the payer, so the self-check's rule that
# nothing is both open and closed (selfcheck.check_open_and_closed) holds when it comes back on its follow-up day.
STATUS_OF = {"worked_waiting": "appealed"}
# the state rules of a report (remitwatch.states): done; waiting for the follow-up day; back on Work now that day; done
# because the payer answered after the report
RULE_DONE, RULE_WAITING, RULE_DUE, RULE_ANSWERED = ("person_reported", "person_reported_waiting", "person_reported_follow_up",
                                                    "person_reported_answered")
RULES = (RULE_DONE, RULE_WAITING, RULE_DUE, RULE_ANSWERED)
# the item's state columns a report writes at once and its undo puts back
STATE_COLS = ("work_state", "follow_up_on", "state_basis", "state_rule", "appeal_block")
SOURCES = ("button", "spot_check")
PATTERNS_SHOWN = 50             # the patterns report's rows (most reports first); the rest are counted in one line
_ISO_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")


# --------------------------------------------------------------------------------------------------------- the table
def _ddl() -> list[str]:
    """The table's statements as store.DDL holds them (one definition), each run by itself: executescript would commit a
    transaction the caller holds (a report is written inside the request's own)."""
    from .store import DDL
    return [s.strip() for s in DDL.split(";") if "item_reports" in s and s.strip()]


# the columns item_reports gained after its first release, which ensure_schema adds where a store, a store image or a
# dashboard copy an older release made lacks them (store.DDL makes them on a new one)
NEWER_COLUMNS = {"work_days_before": "TEXT"}     # the item's days of work just before the report (_take_back keeps them)


def ensure_schema(conn: sqlite3.Connection) -> None:
    """item_reports where a copy lacks it (a dashboard copy built by an older release), and the columns it gained since
    (NEWER_COLUMNS) where a store or copy an older release made lacks them. detect.ensure_schema runs it on every store
    and copy (a server's start, the start of every run on both hosts), and a report and its put-back run it on the copy at
    hand. Safe inside a transaction: none of these statements commits."""
    if not _table(conn, "item_reports"):
        for stmt in _ddl():
            conn.execute(stmt)
    have = _cols(conn, "item_reports")
    for col, decl in NEWER_COLUMNS.items():
        if col not in have:
            conn.execute(f"ALTER TABLE item_reports ADD COLUMN {col} {decl}")


def in_force_sql(r: str = "r.", f: str | None = None) -> str:
    """'The report is in force' as SQL over item_reports (alias `r`, with its dot): neither undone nor ended by a person's
    later decision, and the item still stands as the report left it (is_in_force: its newest status change, at the
    report's moment, to the report's status, with no automatic note). `f`: the alias of the item's own row in the outer
    query, else it is looked up. A status the run set by itself since (a Paid on the payer's payment, detect.save) leaves
    the report on record and out of force, with nothing written: a run the self-check holds puts the item's row back as it
    was, and the report is in force again with it."""
    status = "CASE " + " ".join(f"WHEN {r}reason = '{k}' THEN '{v}'" for k, v in STATUS_OF.items()) + " ELSE 'resolved' END"
    same = "{y}status_changed_at = " + r + "reported_at AND {y}status = " + status + " AND {y}auto_note IS NULL"
    if f:
        return f"({r}ended_at IS NULL AND {same.format(y=f)})"
    return (f"({r}ended_at IS NULL AND EXISTS (SELECT 1 FROM findings y WHERE y.finding_id = {r}finding_id "
            f"AND {same.format(y='y.')}))")


def is_in_force(reported_at: Any, reason: Any, item: dict) -> bool:
    """in_force_sql's rule for an item at hand (a run's items while it decides their states, before they are stored; a
    journal entry folded into a copy): the report's moment is the item's newest status change, its status the report's,
    and no automatic note says the run closed it since (a run's Paid can fall in the very second of the report)."""
    return (bool(reported_at) and reported_at == item.get("status_changed_at") and item.get("status") == status_of(str(reason or ""))
            and not item.get("auto_note"))


def reported_sql(f: str = "findings.") -> str:
    """'The item stands as a person's report that it was listed by mistake' as SQL over findings (alias `f`, with its dot):
    its report is in force. Such an item is no money and no work: never Paid back, Being worked or Sent on the Progress
    page, Today or the weekly report (it is counted apart, as Listed by mistake). '0' where the copy keeps no reports."""
    return f"EXISTS (SELECT 1 FROM item_reports r WHERE r.finding_id = {f}finding_id AND {in_force_sql('r.', f)})"


def report_event_sql(e: str = "e.") -> str:
    """'This line of an item's history is a report or its undo' as SQL over finding_events (alias `e`, with its dot): the
    person's status line a report wrote (its words start with REPORT_NOTE) or the one its undo wrote (UNDO_NOTE), each at
    the moment its record in item_reports keeps. Neither is work done or money moved: Today's "Sent or paid this week"
    leaves both out. A put-back relabels both lines ('undone', 'undo': apply_undo; one an older release wrote is relabeled
    by relabel_older_put_backs), which no reader counts as work; this rule still holds for a report in force, whose line
    stays 'manual' while it stands, and for a copy not yet relabeled."""
    rep, undo = REPORT_NOTE + ":", UNDO_NOTE + ":"
    return (f"((substr(COALESCE({e}note, ''), 1, {len(rep)}) = '{rep}' AND EXISTS (SELECT 1 FROM item_reports r "
            f"WHERE r.finding_id = {e}finding_id AND r.reported_at = {e}at)) "
            f"OR (substr(COALESCE({e}note, ''), 1, {len(undo)}) = '{undo}' AND EXISTS (SELECT 1 FROM item_reports r "
            f"WHERE r.finding_id = {e}finding_id AND r.undone_at = {e}at)))")


def _table(conn: sqlite3.Connection, name: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def _cols(conn: sqlite3.Connection, table: str) -> set[str]:
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}


# ------------------------------------------------------------------------------------------------------ the pattern
def carc_group_sql(a: str = "f.", adjustments: bool = True) -> str:
    """The group of an item's own reason (CO, PR, OA, PI, CR) as SQL over findings (alias `a`, with its dot): the group its
    evidence names (archive rule 8 keeps it), else the group of its reason on its own remittance line, else on its claim
    (an item of a whole claim), else ''. The one definition for a report's snapshot, the patterns and the similar items
    (api._filters' pattern): what states._carc_group reads from the item's own remittance."""
    ev = f"(CASE WHEN json_valid({a}evidence) THEN json_extract({a}evidence, '$.carc_group') END)"
    if not adjustments:
        return f"UPPER(COALESCE(NULLIF({ev}, ''), ''))"
    line = (f"(SELECT x.group_code FROM adjustments x WHERE {a}line_key IS NOT NULL AND x.line_key = {a}line_key "
            f"AND x.reason_code = {a}carc ORDER BY x.id LIMIT 1)")
    claim = (f"(SELECT x.group_code FROM adjustments x WHERE {a}line_key IS NULL AND {a}claim_key IS NOT NULL "
             f"AND x.claim_key = {a}claim_key AND x.reason_code = {a}carc ORDER BY x.id LIMIT 1)")
    return f"UPPER(COALESCE(NULLIF({ev}, ''), {line}, {claim}, ''))"


def pattern_key(signal: Any, payer_group: Any, code: Any, carc_group: Any) -> list[str]:
    """A pattern as the worklist filter takes it (api._filters' pattern, JSON): signal, payer group, procedure code, CARC
    group, each '' where the item has none."""
    return [str(signal or ""), str(payer_group or ""), str(code or ""), str(carc_group or "").upper()]


def read_pattern(raw: Any) -> list[str] | None:
    """A pattern sent by a page (JSON: four strings), or None when it does not read as one."""
    try:
        v = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        return None
    if not isinstance(v, list) or len(v) != 4 or not all(isinstance(x, str) and len(x) <= 200 for x in v) or not v[0]:
        return None
    return [v[0], v[1], v[2], v[3].upper()]


def pattern_sql(pattern: list[str]) -> tuple[str, list]:
    """'The item is of this pattern' as one condition over findings (with or without an alias: it names no outer table)."""
    return (f"finding_id IN (SELECT y.finding_id FROM findings y WHERE y.signal = ? AND COALESCE(y.payer_group, '') = ? "
            f"AND COALESCE(y.procedure_code, '') = ? AND {carc_group_sql('y.')} = ?)", list(pattern))


# ------------------------------------------------------------------------------------------------------ the words
def label(reason: Any) -> str:
    return REASONS.get(str(reason or ""), "Listed by mistake")


def _day(iso: Any) -> str:
    """A moment or a day as the pages write it ("Dec 1, 2026"), on the practice's calendar."""
    from .runtime import practice_date
    from .states import day
    s = str(iso or "")
    return day(practice_date(s) if len(s) > 10 else s[:10])


def practice_day(iso: Any) -> str:
    from .runtime import practice_date
    s = str(iso or "")
    return (practice_date(s) if len(s) > 10 else s[:10]) or ""


def history_text(reason: str, note: str | None, follow_up_on: str | None) -> str:
    """The line the item's history keeps (and its notes): the choice, the follow-up day, "billed to the patient" for the
    patient's share (the patient's side is a list of its own), then the person's note."""
    words = f"{REPORT_NOTE}: {label(reason)}"
    if reason == WAITING and follow_up_on:
        words += f" (follow up on {_day(follow_up_on)})"
    if reason == "patient":
        words += " (billed to the patient)"
    note = (note or "").strip()
    return words + (f": {note}" if note else "")


_SAID = {"worked_done": "it was already worked, with nothing more to do",
         "worked_waiting": "it was already worked and waits on the payer",
         "paid": "it was already paid (by this payer, another payer or the patient)",
         "paid_right": "it was paid right and nothing is owed",
         "patient": "it is the patient's to pay: billed to the patient",
         "not_owed": "it is not owed, for another reason",
         "other": "it needs nothing more (the note in its history says why)"}


def basis_text(who: Any, at: Any, reason: str) -> str:
    """The state's basis for a report: who said what, and when. Never the person's note (a basis reaches the decision log
    and, through it, a diagnostic bundle's examples): the note stays in the item's history."""
    return f"{REPORT_NOTE}: {str(who or '').strip() or 'a person'} said on {_day(at)} {_SAID.get(reason, _SAID['other'])}"


def status_of(reason: str) -> str:
    """The status a report sets (STATUS_OF): Sent for a waiting report, else Paid with $0.00 recovered."""
    return STATUS_OF.get(reason, "resolved")


def state_of_report(reason: str) -> tuple[str, str]:
    """(state, rule) a report gives when it is made: done, or waiting with its follow-up day. The day is compared with
    today by whoever reads it (the lists, from the follow-up day on: api._fresh_state; each run: states._reported, which
    reads the payer's answers too), never when it is written: a journal entry is folded in days later on Vercel."""
    return ("waiting", RULE_WAITING) if reason == WAITING else ("done", RULE_DONE)


def waiting_basis(base: str, follow_up_on: str | None, due: bool) -> str:
    if due:
        return f"{base}; no answer from the payer by {_day(follow_up_on)}: follow up"
    return f"{base}: follow up on {_day(follow_up_on)} if the payer has not answered"


def notice_text(at: Any, reason: Any) -> str:
    """The hint on a still-listed item like one a person reported (it changes no state, rank or amount)."""
    return f"A person said a similar item was already worked or paid on {_day(at)} ({label(reason).lower()}). Check EMA first."


# --------------------------------------------------------------------------------------------- the item reported
def _slug(s: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(s or "").lower()).strip("_")[:40] or "unknown"


def listing_rule(conn: sqlite3.Connection, fid: str, signal: Any, evidence: Any, run_id: Any) -> tuple[str, str | None]:
    """The rule that listed the item and its version: the decision log's 'raised' row, else the item's own evidence (an
    archive rule that raised it) or its signal's detection rule, with the version of the run that wrote it."""
    if _table(conn, "item_decisions"):
        r = conn.execute("""SELECT rule, rule_version FROM item_decisions WHERE finding_id=? AND kind='raised'
                            ORDER BY at DESC, id DESC LIMIT 1""", (fid,)).fetchone()
        if r and r[0]:
            return str(r[0]), r[1]
    try:
        ev = json.loads(evidence) if isinstance(evidence, str) and evidence else (evidence or {})
    except ValueError as exc:
        from . import runlog
        runlog.caught(exc, "mistakes:evidence", level="warning")        # damaged evidence: the signal's own rule
        ev = {}
    ar = ev.get("archive_rule") if isinstance(ev, dict) else None
    rule = (f"archive_rules:{_slug(ar.get('rule'))}" if isinstance(ar, dict) and ar.get("action") == "raise_item" and ar.get("rule")
            else f"detect:{_slug(signal)}")
    version = None
    if _table(conn, "detection_runs"):
        v = conn.execute("SELECT version FROM detection_runs WHERE run_id=?", (run_id,)).fetchone() if run_id else None
        v = v or conn.execute("SELECT version FROM detection_runs ORDER BY started_at DESC LIMIT 1").fetchone()
        version = v[0] if v else None
    return rule, version


def snapshot(conn: sqlite3.Connection, fid: str) -> dict | None:
    """The item when it was reported: its pattern (signal, payer group, procedure code, CARC group), its dollars, the rule
    and rule version that listed it, its status and state (what the undo puts back) and its days of work as they stand
    (findings.work_days: the put-back never takes one of them away, _take_back). None when the item is not here."""
    fc = _cols(conn, "findings")
    want = ("signal", "payer_group", "procedure_code", "shortfall_cents", "status", "recovered_cents", "run_id", "evidence",
            "appealed_at", "work_days") + STATE_COLS
    sel = ", ".join(f"f.{c}" if c in fc else f"NULL AS {c}" for c in want)
    cg = carc_group_sql("f.", adjustments=_table(conn, "adjustments"))
    r = conn.execute(f"SELECT {sel}, {cg} FROM findings f WHERE f.finding_id=?", (fid,)).fetchone()
    if r is None:
        return None
    d = dict(zip(want, tuple(r)[:len(want)]))
    rule, version = listing_rule(conn, fid, d["signal"], d["evidence"], d["run_id"])
    return {"signal": d["signal"], "payer_group": d["payer_group"], "procedure_code": d["procedure_code"],
            "carc_group": str(tuple(r)[-1] or ""), "cents": int(d["shortfall_cents"] or 0), "rule": rule, "rule_version": version,
            "status": d["status"], "recovered": d["recovered_cents"],
            # (appealed_at rides with the state: a waiting report's Sent sets it, and its undo puts the one before back)
            "state": dict({c: d[c] for c in STATE_COLS}, appealed_at=d["appealed_at"]),
            "work_days": day_list(d["work_days"])}


def day_list(raw: Any) -> list[str]:
    """Days as findings.work_days keeps them (a JSON list, or a list), each 'YYYY-MM-DD', sorted, once each. A value that
    does not read as a list gives none, as detect.merge_work_days reads it."""
    v = raw
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except ValueError:
            v = None
    return sorted({str(d or "")[:10] for d in (v if isinstance(v, list) else ()) if _ISO_DAY.fullmatch(str(d or "")[:10])})


def _report_id(fid: str, at: str, actor: str, reason: str) -> str:
    return "r" + hashlib.sha256(f"{fid}|{at}|{actor}|{reason}".encode()).hexdigest()[:23]


def clean_note(v: Any) -> str:
    return str(v or "").strip()[:NOTE_MAX]


def follow_day(v: Any, at: Any) -> str:
    """The follow-up day of a waiting report: the day given (a real date), else the report's day + FOLLOW_UP_DAYS."""
    s = str(v or "")[:10]
    try:
        if _ISO_DAY.fullmatch(s):
            date.fromisoformat(s)
            return s
    except ValueError:
        pass
    base = practice_day(at) or date.today().isoformat()
    return (date.fromisoformat(base) + timedelta(days=FOLLOW_UP_DAYS)).isoformat()


def _write_state(conn: sqlite3.Connection, fid: str, values: dict) -> None:
    """The item's state columns, those this copy has (a copy from before the states has none)."""
    have = _cols(conn, "findings")
    use = {k: v for k, v in values.items() if k in have}
    if use:
        conn.execute(f"UPDATE findings SET {', '.join(f'{k}=?' for k in use)} WHERE finding_id=?", (*use.values(), fid))


def _log(conn: sqlite3.Connection, fid: str, at: str, kind: str, rule: str, change: dict, evidence: list) -> None:
    """One row of the decision log (the drawer's "Why did this change?"), inside the caller's transaction: codes and
    states only, never the note or the person (runlog scrubs the row as every other)."""
    from . import runlog
    try:
        when = datetime.fromisoformat(str(at).replace("Z", "+00:00"))
        when = when if when.tzinfo else when.replace(tzinfo=timezone.utc)
    except ValueError:
        when = None
    runlog.record_changes(conn, "person", [{"finding_id": fid, "kind": kind, "rule": rule, "rule_version": VERSION,
                                            "change": change, "evidence": evidence}], step="report", now=when, commit=False)


def _insert(conn: sqlite3.Connection, rid: str, fid: str, at: str, who: str, reason: str, note: str, follow: str | None,
            source: str, spot_day: str | None, snap: dict, state: str | None, basis: str | None, ended: tuple | None = None) -> None:
    conn.execute("""INSERT OR IGNORE INTO item_reports (report_id, finding_id, reported_at, who, reason, note, follow_up_on, undone_at,
                    undone_by, ended_at, ended_how, source, spot_day, status_before, recovered_before, state_before, signal, payer_group,
                    procedure_code, carc_group, cents, rule, rule_version, state, basis, work_days_before)
                    VALUES (?,?,?,?,?,?,?,NULL,NULL,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                 (rid, fid, at, who, reason, note or None, follow, (ended or (None, None))[0], (ended or (None, None))[1], source, spot_day,
                  snap["status"], snap["recovered"], json.dumps(snap["state"], default=str), snap["signal"], snap["payer_group"],
                  snap["procedure_code"], snap["carc_group"], snap["cents"], snap["rule"], snap["rule_version"], state, basis,
                  # the item's days of work just before the report: the put-back never takes one of them away (_take_back)
                  json.dumps(snap.get("work_days") or [], separators=(",", ":"))))


def apply_report(conn: sqlite3.Connection, a: dict) -> bool:
    """Apply one report (a journal entry, or a server's request) to whichever copy of the store is at hand: {'finding_id',
    'reason', 'note', 'follow_up_on' (a waiting report's day), 'actor', 'at', 'seen' (the status the person's page showed),
    'entry' (the journal entry's id), 'source' ('button' or 'spot_check'), 'spot_day'}. False when the item is not in this
    copy (the journal keeps the entry and tries it again). Applied once by its id. A report pressed on a page drawn before
    the run changed the item by itself (a Paid it found, a reason hidden for the payer) is kept on record out of force and
    the item keeps the run's change, as a status is (actions.apply_status). Writes nothing that commits: the caller holds
    the transaction (a server's request) or commits after the journal (cloud.apply_actions)."""
    from . import actions
    reason = str(a.get("reason") or "")
    if reason not in REASONS:
        return True             # a choice this build does not know: nothing it could apply
    ensure_schema(conn)
    fid = actions.heir_of(conn, str(a.get("finding_id") or ""))
    if not fid:
        return True
    at = str(a.get("at") or actions._now())
    actor = str(a.get("actor") or "")
    entry = str(a.get("entry") or "") or None
    rid = entry or _report_id(fid, at, actor, reason)
    if conn.execute("SELECT 1 FROM item_reports WHERE report_id=?", (rid,)).fetchone():
        return True             # applied already (a journal entry read again)
    cur = conn.execute("SELECT status, auto_note FROM findings WHERE finding_id=?", (fid,)).fetchone()
    if cur is None:
        return False
    status, auto = cur[0], cur[1]
    note = clean_note(a.get("note"))
    follow = follow_day(a.get("follow_up_on"), at) if reason == WAITING else None
    seen = a.get("seen") if a.get("seen") in actions.STATUSES else None
    source = a.get("source") if a.get("source") in SOURCES else "button"
    spot_day = str(a.get("spot_day") or "")[:10] or None
    snap = snapshot(conn, fid)
    if snap is None:
        return False
    prior = conn.execute(f"SELECT r.status_before, r.recovered_before, r.state_before FROM item_reports r WHERE r.finding_id=? "
                         f"AND {in_force_sql()} ORDER BY r.reported_at DESC, r.rowid DESC LIMIT 1", (fid,)).fetchone()
    if prior is not None:
        # a report on top of one in force (two people at once): what the item was before the first, so "Put it back on the
        # list" puts it back on the list whichever report it undoes
        try:
            was = json.loads(prior[2]) if prior[2] else None
        except ValueError:
            was = None
        snap = dict(snap, status=prior[0] or snap["status"], recovered=prior[1], state=was if isinstance(was, dict) else snap["state"])
    what = actions._changed_by_run(conn, fid, status, auto) if seen and seen != status else None
    if what:
        # the page was drawn before the run changed the item by itself: the run's change stands, the report is kept out
        _insert(conn, rid, fid, at, actor, reason, note, follow, source, spot_day, snap, None, None, (at, "kept_out"))
        conn.execute("INSERT INTO finding_events (finding_id, at, kind, from_status, to_status, amount_cents, actor, note, run_id) "
                     "VALUES (?,?,?,?,?,NULL,?,?,?)",
                     (fid, at, actions.NOT_APPLIED, status, status, actor,
                      f"{REPORT_NOTE} ({label(reason)}) pressed on a page drawn before {what}: not applied.",
                      actions.JOURNAL_RUN + entry if entry else None))
        return True
    to = status_of(reason)
    if not actions.apply_status(conn, fid, to, history_text(reason, note, follow), 0 if to == "resolved" else None, actor, at, seen, entry):
        return False
    actions.end_reports(conn, fid, at)          # one in force per item: the newest (also where its status line was a repeat)
    state, rule = state_of_report(reason)
    base = basis_text(actor, at, reason)
    basis = waiting_basis(base, follow, False) if reason == WAITING else base
    _insert(conn, rid, fid, at, actor, reason, note, follow, source, spot_day, snap, state, basis)
    _write_state(conn, fid, {"work_state": state, "follow_up_on": follow if reason == WAITING else None, "state_basis": basis[:300],
                             "state_rule": rule, "appeal_block": "waiting" if state == "waiting" else None})
    _log(conn, fid, at, "reported", f"person:report:{reason}",
         {"status": [snap["status"], to], "work_state": [snap["state"].get("work_state"), state],
          **({"follow_up_on": [snap["state"].get("follow_up_on"), follow]} if follow else {})},
         [{"source": "person", "reason": reason, "rule": rule, "listed_by": snap["rule"]}])
    return True


def apply_undo(conn: sqlite3.Connection, a: dict) -> bool:
    """Put a report back ("Put it back on the list"): the item gets back the status and the state it had before the report,
    the report is marked undone (by whom, when) and stays on record, and the item's history and the decision log say so.
    It is an Undo (actions.undo_change): the report's line in the history (and the line of a report it stood on, two people
    at once) is kept as actions.UNDONE and the put-back's own line is actions.UNDO, so neither is anybody's work or decision
    anywhere and the item stands as before the report (_take_back). Nothing to undo (undone already, or a person's later
    decision ended the report: that one stands) changes nothing. A report the run superseded since (its Paid on the payer's
    payment: in_force_sql) is not undone either: the run's change and its money stand, and a line in the item's history
    says what was pressed (actions.NOT_APPLIED), as for a status pressed on a page drawn before the run's change. A journal
    entry is applied once by its id. False when the item is not in this copy."""
    from . import actions
    ensure_schema(conn)
    fid = actions.heir_of(conn, str(a.get("finding_id") or ""))
    if not fid:
        return True
    at = str(a.get("at") or actions._now())
    actor = str(a.get("actor") or "")
    entry = str(a.get("entry") or "") or None
    # applied already: its line is the put-back's Undo line (a put-back written before that was a 'manual' line)
    if entry and conn.execute(f"""SELECT 1 FROM finding_events WHERE finding_id=? AND kind IN ('manual', '{actions.UNDO}', '{actions.NOT_APPLIED}')
                                  AND run_id=?""", (fid, actions.JOURNAL_RUN + entry)).fetchone():
        return True
    now_row = conn.execute("SELECT status, auto_note, status_changed_at FROM findings WHERE finding_id=?", (fid,)).fetchone()
    if not now_row:
        return False
    item = {"status": now_row[0], "auto_note": now_row[1], "status_changed_at": now_row[2]}
    want = str(a.get("report_id") or "")
    rep = conn.execute("SELECT report_id, reason, status_before, recovered_before, state_before, reported_at, who, work_days_before "
                       "FROM item_reports WHERE finding_id=? AND ended_at IS NULL" + (" AND report_id=?" if want else "")
                       + " ORDER BY reported_at DESC, rowid DESC LIMIT 1", (fid, want) if want else (fid,)).fetchone()
    if rep is None:
        return True
    rid, reason, before, cents = rep[0], rep[1], rep[2], rep[3]
    if not is_in_force(rep[5], reason, item):
        # the item no longer stands as the report left it: a person's later status would have ended it, so the run changed
        # the item by itself (closed it as Paid on the payer's payment). That stands, with its money: never reopened from a
        # page drawn before it (on Vercel the press is a journal entry folded in after that run)
        what = actions._changed_by_run(conn, fid, now_row[0], now_row[1]) or "the run changed it"
        if entry or not conn.execute("SELECT 1 FROM finding_events WHERE finding_id=? AND at=? AND kind=? AND COALESCE(actor,'')=?",
                                     (fid, at, actions.NOT_APPLIED, actor)).fetchone():
            conn.execute("INSERT INTO finding_events (finding_id, at, kind, from_status, to_status, amount_cents, actor, note, run_id) "
                         "VALUES (?,?,?,?,?,NULL,?,?,?)",
                         (fid, at, actions.NOT_APPLIED, now_row[0], now_row[0], actor,
                          f"{UNDO_NOTE} (the report \"{label(reason)}\") pressed on a page drawn before {what}: not applied.",
                          actions.JOURNAL_RUN + entry if entry else None))
        return True
    before = before if before in actions.STATUSES else "open"
    keep = actions.ensure_undo_column(conn)
    top = conn.execute("SELECT COALESCE(MAX(id), 0) FROM finding_events WHERE finding_id=?", (fid,)).fetchone()[0]
    # the status the person's panel showed: the one the report set (apply_status keeps a change the run made since)
    if not actions.apply_status(conn, fid, before, f"{UNDO_NOTE}: the report \"{label(reason)}\" was taken back",
                                cents if before == "resolved" else None, actor, at, status_of(reason), entry):
        return False
    conn.execute("UPDATE item_reports SET undone_at=?, undone_by=?, ended_at=?, ended_how='undone' WHERE report_id=?", (at, actor, at, rid))
    try:
        was = json.loads(rep[4]) if rep[4] else {}
    except ValueError as exc:
        from . import runlog
        runlog.caught(exc, "mistakes:state_before", level="warning")    # the next run decides the state again
        was = {}
    if isinstance(was, dict):
        _write_state(conn, fid, dict({c: was.get(c) for c in STATE_COLS}, **({"appealed_at": was.get("appealed_at")} if "appealed_at" in was else {})))
    if keep:
        _take_back(conn, fid, rid, {"reported_at": rep[5], "who": rep[6], "reason": reason, "status_before": rep[2],
                                    "recovered_before": rep[3], "state_before": rep[4], "work_days_before": rep[7]}, top)
    _log(conn, fid, at, "report_undone", "person:report_undone", {"status": [status_of(reason), before]},
         [{"source": "person", "reason": reason}])
    return True


def _report_line(conn: sqlite3.Connection, fid: str, rep: dict, top: int) -> int | None:
    """The status line a report wrote in the item's history (apply_report: a 'manual' line at the report's moment, by its
    person, to its status, in its words), written before the put-back (id <= top), or None."""
    from . import actions
    prefix = REPORT_NOTE + ":"
    r = conn.execute(f"""SELECT MAX(id) FROM finding_events WHERE finding_id=? AND id <= ? AND kind='manual' AND at=?
                         AND COALESCE(actor, '')=? AND to_status=? AND substr(COALESCE(note, ''), 1, {len(prefix)})=?""",
                     (fid, top, rep["reported_at"], rep.get("who") or "", status_of(str(rep.get("reason") or "")), prefix)).fetchone()
    return int(r[0]) if r and r[0] is not None else None


def _stood_on(conn: sqlite3.Connection, fid: str, rep: dict, seen: set) -> dict | None:
    """The report this one stood on (two people at once: apply_report took the first's status and state as what the item
    was before, and the second's status ended the first at the second's moment), or None."""
    def same(r: dict) -> bool:
        try:
            a, b = (json.loads(x) if x else None for x in (r.get("state_before"), rep.get("state_before")))
        except ValueError:
            return False
        return (r.get("status_before"), r.get("recovered_before"), a) == (rep.get("status_before"), rep.get("recovered_before"), b)
    for row in conn.execute("""SELECT report_id, reported_at, who, reason, status_before, recovered_before, state_before, work_days_before
                               FROM item_reports WHERE finding_id=? AND ended_how='changed' AND ended_at=?
                               ORDER BY reported_at DESC, rowid DESC""", (fid, rep["reported_at"])).fetchall():
        r = dict(zip(("report_id", "reported_at", "who", "reason", "status_before", "recovered_before", "state_before",
                      "work_days_before"), tuple(row)))
        if r["report_id"] not in seen and same(r):
            return r
    return None


def _take_back(conn: sqlite3.Connection, fid: str, rid: str, rep: dict, top: int, line: int | None = None) -> None:
    """The put-back is an Undo (actions.undo_change): the report's line, and the line of each report it stood on, are kept
    as actions.UNDONE ({"was", "with"} in the undo column), and the put-back's own line (the one apply_status just wrote,
    after `top`) is actions.UNDO with what it put back ("restored": safe mode puts it back as it does an Undo,
    selfcheck._reapply_person_changes). Neither is anybody's work or decision anywhere (states._rw, results.work_of, the
    scoreboard, Today, api.people, hindsight) and the history still shows both. `line`: the put-back's own line where an
    older release wrote it as a person's status line (relabel_older_put_backs): that line alone, with nothing for safe
    mode to put back (the item may have changed since).

    The days of work (findings.work_days, the scoreboard's Worked). A waiting report's Sent (or a put-back an older release
    wrote to Sent or Started) that a run read as work in between left its day there (detect.merge_work_days keeps every
    day it saw), and that day goes too. Never a day of real work, which stays when:
      - a person's standing status (to Sent or Started) or a fax that went out that day is work of its own;
      - it was among the item's days of work just before the report (item_reports.work_days_before; for reports that
        stood one on another, two people at once, just before the first of them): a biller's EMA note of that day a run
        had read, which the A/R may no longer show (it keeps only a line's newest note);
      - the item's evidence on file gives it once the taken lines are left out (states.work_days_on_file, the rule the
        detection run keeps the days by): a note of that day a run read after the report.
    A report an older release wrote has no such record (work_days_before is NULL): its day goes unless a status or a fax
    keeps it, the rule before this record. Only the work_days list changes here: never a person's status, history line or
    decision."""
    from . import actions
    from .runtime import practice_date
    from .states import fax_day
    lines, seen, cur, first = [], {rid}, dict(rep), dict(rep)
    while cur is not None:
        lid = _report_line(conn, fid, cur, top)
        if lid is not None and lid not in lines:
            lines.append(lid)
        first = cur             # the first report of the chain, once the walk ends: its record counts
        cur = _stood_on(conn, fid, cur, seen)
        if cur is not None:
            seen.add(cur["report_id"])
    gone = lines + ([line] if line is not None else [])
    taken = [tuple(r) for r in conn.execute(f"SELECT id, at, to_status FROM finding_events WHERE id IN ({','.join('?' * len(gone))})",
                                            gone)] if gone else []
    for lid in lines:
        conn.execute(f"UPDATE finding_events SET kind=?, {actions.UNDO_COLUMN}=? WHERE id=?",
                     (actions.UNDONE, json.dumps({"was": "manual", "with": rid}), lid))
    if line is None:
        back = actions._undo_values(conn, fid, actions._findings_cols(conn))
        own_lines = [r[0] for r in conn.execute("SELECT id FROM finding_events WHERE finding_id=? AND id > ? AND kind='manual' ORDER BY id",
                                                (fid, top)).fetchall()]
    else:
        back, own_lines = None, [line]
    for own in own_lines:
        conn.execute(f"UPDATE finding_events SET kind=?, {actions.UNDO_COLUMN}=? WHERE id=?",
                     (actions.UNDO, json.dumps({"of": rid, "line": lines[0] if lines else None, "also": lines[1:], "restored": back,
                                                "reports": []}, default=str), own))
    days = {practice_date(str(at)) for _id, at, to in taken if to in ("appealed", "in_progress") and at}
    if not days or "work_days" not in actions._findings_cols(conn):
        return
    raw = conn.execute("SELECT work_days FROM findings WHERE finding_id=?", (fid,)).fetchone()
    try:
        kept = json.loads(raw[0]) if raw and raw[0] else []
    except ValueError as exc:
        from . import runlog
        runlog.caught(exc, "mistakes:work_days", level="warning")       # nothing read, nothing changed
        return
    if not isinstance(kept, list):
        return
    days &= {str(d)[:10] for d in kept}         # only a day the item keeps can go
    # a person's standing status (to Sent or Started) or a fax that went out on that day keeps the day
    for at, to in conn.execute("SELECT at, to_status FROM finding_events WHERE finding_id=? AND kind='manual'", (fid,)).fetchall():
        if to in ("appealed", "in_progress") and at:
            days.discard(practice_date(str(at)))
    if days and _table(conn, "faxes") and {"finding_id", "direction", "status", "sent_at", "created_at"} <= _cols(conn, "faxes"):
        for sent_at, created_at in conn.execute("""SELECT sent_at, created_at FROM faxes WHERE finding_id=? AND direction='out'
                                                   AND status='sent'""", (fid,)).fetchall():
            days.discard(fax_day(sent_at, created_at))
    if days and first.get("work_days_before") is not None:
        # a day of work the item had before the report stays (the report took nothing from it), and so does a day its
        # evidence on file gives without the taken lines (read last: it reads the item's facts)
        days -= set(day_list(first["work_days_before"]))
        if days:
            days -= _evidence_days(conn, fid)
    if days:
        left = [d for d in kept if str(d)[:10] not in days]
        conn.execute("UPDATE findings SET work_days=? WHERE finding_id=?",
                     (json.dumps(left, separators=(",", ":")) if left else None, fid))


def _evidence_days(conn: sqlite3.Connection, fid: str) -> set[str]:
    """The days the item's evidence on file gives as work (states.work_days_on_file), read once the report's lines are
    taken back (states._rw leaves them out). Where it cannot be read (a read that fails, logged here; a store whose shared
    facts would first be worked out and saved, states.work_days_on_file), none: the report's day then goes as before this
    record, and the next run keeps again every day the evidence still gives (detect.merge_work_days)."""
    from . import runlog, states
    cur = conn.execute("SELECT * FROM findings WHERE finding_id=?", (fid,))
    row = cur.fetchone()
    if row is None:
        return set()
    item = dict(zip([c[0] for c in cur.description], tuple(row)))
    try:
        got = states.work_days_on_file(conn, item)
    except Exception as exc:        # noqa: BLE001  (the put-back stands; its day goes as before this record)
        runlog.caught(exc, "mistakes:work_evidence", level="warning")
        return set()
    return set(got or ())


def relabel_older_put_backs(conn: sqlite3.Connection) -> int:
    """A put-back an older release wrote ("Put it back on the list" before 4 Dec 2026) left the report's line and its own
    as a person's status lines ('manual'): the scoreboard, Results, Who is working and the weekly email read them as work,
    while Today left both out (report_event_sql). Each is taken back as apply_undo takes one back now (_take_back): the
    report's line, and the line of a report it stood on, become actions.UNDONE and the put-back's line actions.UNDO, so
    every reader agrees and the history still shows both. A day of work the report's or the put-back's line gave the item
    goes as _take_back says: never one the item had before the report (its record, when this release made the report) or
    one its evidence on file gives, and for a report an older release made, unless a status or a fax keeps it.
    detect.ensure_schema runs this on every store and copy, at a server's start and at the start of every run on both
    hosts. Once only: a line taken back is no longer 'manual'. Returns how many put-backs it took back."""
    if not (_table(conn, "item_reports") and _table(conn, "finding_events")):
        return 0
    from . import actions
    if not actions.ensure_undo_column(conn):
        return 0
    ensure_schema(conn)         # the reports' record (work_days_before) on a store an older release made
    words = UNDO_NOTE + ":"
    rows = conn.execute(f"""SELECT r.report_id, r.finding_id, r.reported_at, r.who, r.reason, r.status_before, r.recovered_before,
                                   r.state_before, r.work_days_before,
                                   (SELECT MAX(e.id) FROM finding_events e WHERE e.finding_id = r.finding_id AND e.kind = 'manual'
                                      AND e.at = r.undone_at AND COALESCE(e.actor, '') = COALESCE(r.undone_by, '')
                                      AND substr(COALESCE(e.note, ''), 1, {len(words)}) = ?)
                            FROM item_reports r WHERE r.ended_how = 'undone' AND r.undone_at IS NOT NULL""", (words,)).fetchall()
    n = 0
    for rid, fid, at, who, reason, before, cents, state, days_before, own in rows:
        if own is None:
            continue            # taken back already, or written by this release (its lines are 'undone' and 'undo')
        _take_back(conn, fid, rid, {"reported_at": at, "who": who, "reason": reason, "status_before": before,
                                    "recovered_before": cents, "state_before": state, "work_days_before": days_before},
                   int(own) - 1, line=int(own))
        n += 1
    if n:
        from . import runlog
        runlog.event("schema", "older_put_backs_taken_back", counts={"put_backs": n})
    return n


# ------------------------------------------------------------------------------------------------------- reading
_REPORT_COLS = ("report_id", "finding_id", "reported_at", "who", "reason", "note", "follow_up_on", "undone_at", "undone_by",
                "ended_at", "ended_how", "source", "spot_day", "signal", "payer_group", "procedure_code", "carc_group", "cents", "rule",
                "rule_version", "state", "basis")


def in_force(conn: sqlite3.Connection, fids: Iterable[str]) -> dict[str, dict]:
    """The report in force of each item named (in_force_sql: neither undone nor ended by a later decision, and the item
    still stands as the report left it): {finding id: report}."""
    ids = sorted({str(x) for x in fids if x})
    out: dict[str, dict] = {}
    if not ids or not _table(conn, "item_reports"):
        return out
    cols = ", ".join("r." + c for c in _REPORT_COLS)
    for i in range(0, len(ids), 500):
        part = ids[i:i + 500]
        for r in conn.execute(f"SELECT {cols} FROM item_reports r WHERE r.finding_id IN ({','.join('?' * len(part))}) AND {in_force_sql()} "
                              "ORDER BY r.reported_at, r.rowid", part):
            out[r[1]] = dict(zip(_REPORT_COLS, tuple(r)))
    return out


def for_panel(rep: dict | None) -> dict | None:
    """What an item's panel shows of its report in force: who, when, the choice and its words, the note, the follow-up day."""
    if not rep:
        return None
    return {"report_id": rep["report_id"], "who": rep.get("who") or "", "at": rep.get("reported_at"), "on": _day(rep.get("reported_at")),
            "reason": rep.get("reason"), "label": label(rep.get("reason")), "note": rep.get("note") or "", "follow_up_on": rep.get("follow_up_on"),
            "source": rep.get("source") or "button", "text": history_text(rep.get("reason") or "", None, rep.get("follow_up_on"))}


def _spot_listed(s: dict) -> bool:
    return (s.get("answer") == "disagree" and s.get("reason") in SPOT_REASONS and s.get("stratum") in SPOT_LISTED
            and bool(s.get("finding_id")))


def counted(conn: sqlite3.Connection, spot_rows: Iterable[dict] | None = None) -> list[dict]:
    """Every item listed by mistake, once, with the report that counts it: an item's reports read in order, each one the
    newest word on it (a report a person's later status ended still counts: it was their word when they made it), an undo
    taking the item out ("Put it back on the list": the person says it was not listed by mistake) until a later report,
    and a report kept out (pressed on a page drawn before the run changed the item) changing nothing. And each spot check's
    "disagree" answer that said already worked or already paid on an item picked from Work now or Waiting, where the item
    has no report of its own (a new answer reports the item through apply_report, so its record decides). Oldest first."""
    out: dict[str, dict] = {}
    known: set[str] = set()
    if spot_rows is None:
        # the store's own spot checks (a server; a serverless run after results.merge_state): a serverless page passes the
        # state folder's
        from .results import spot_rows_all
        spot_rows = spot_rows_all(conn)
    if _table(conn, "item_reports"):
        cols = ", ".join(_REPORT_COLS)
        for r in conn.execute(f"SELECT {cols} FROM item_reports ORDER BY reported_at, rowid"):
            d = dict(zip(_REPORT_COLS, tuple(r)))
            known.add(d["finding_id"])
            if d["ended_how"] == "kept_out":
                continue
            if d["undone_at"]:
                out.pop(d["finding_id"], None)
                continue
            out[d["finding_id"]] = d
    spots = [s for s in spot_rows or () if isinstance(s, dict) and _spot_listed(s) and s["finding_id"] not in known]
    if spots:
        have = {}
        if _table(conn, "findings"):
            for fid in sorted({s["finding_id"] for s in spots}):
                snap = snapshot(conn, fid)
                if snap:
                    have[fid] = snap
        for s in sorted(spots, key=lambda x: str(x.get("answered_at") or x.get("day") or "")):
            snap = have.get(s["finding_id"]) or {}
            out[s["finding_id"]] = {"report_id": f"spot:{s.get('day')}:{s['finding_id']}", "finding_id": s["finding_id"],
                                    "reported_at": s.get("answered_at") or s.get("day"), "who": s.get("who") or "", "reason": SPOT_REASONS[s["reason"]],
                                    "note": None, "follow_up_on": None, "undone_at": None, "undone_by": None, "ended_at": None,
                                    "ended_how": "spot_check", "source": "spot_check", "spot_day": s.get("day"),
                                    "signal": s.get("signal") or snap.get("signal"), "payer_group": s.get("payer_group") or snap.get("payer_group"),
                                    "procedure_code": snap.get("procedure_code"), "carc_group": snap.get("carc_group") or "",
                                    "cents": int(s.get("cents") if s.get("cents") is not None else snap.get("cents") or 0),
                                    "rule": snap.get("rule"), "rule_version": snap.get("rule_version"), "state": None, "basis": None}
    return sorted(out.values(), key=lambda d: (str(d.get("reported_at") or ""), d["finding_id"]))


def _week(iso: Any) -> str | None:
    """The week of a report, as results.week_of names weeks: it dates a moment on the practice's calendar (a report
    pressed at 9 PM on a Sunday where the practice is belongs to that week, whatever day it is in UTC)."""
    from .results import week_of
    return week_of(iso)


def _group(r: dict) -> list[str]:
    return pattern_key(r.get("signal"), r.get("payer_group"), r.get("procedure_code"), r.get("carc_group")) + [str(r.get("reason") or "")]


def figures(conn: sqlite3.Connection, today: str | None = None, spot_rows: Iterable[dict] | None = None) -> dict:
    """The Results tab's "Listed by mistake": items and dollars, by reason, week by week (each week by reason), and by
    pattern (signal, payer group, procedure code, CARC group and reason: reports, dollars, the last day, the rule that
    listed them), each with the keys of the lists behind its numbers (list_entries). The similar items still on Work now
    are counted by the API with the worklist's own filter (api._filters' pattern), so the count is the list it opens."""
    from .runtime import practice_today
    t = (today or practice_today())[:10]
    reps = counted(conn, spot_rows)
    by_reason: dict[str, list] = {k: [0, 0] for k in REASONS}
    weeks: dict[str, dict] = {}
    groups: dict[str, dict] = {}
    for r in reps:
        c = int(r.get("cents") or 0)
        rs = r.get("reason") if r.get("reason") in REASONS else "other"
        by_reason[rs][0] += 1
        by_reason[rs][1] += c
        wk = _week(r.get("reported_at"))
        if wk:
            w = weeks.setdefault(wk, {"week": wk, "n": 0, "cents": 0, "by_reason": {}, "key": f"mistake:week:{wk}"})
            w["n"] += 1
            w["cents"] += c
            x = w["by_reason"].setdefault(rs, {"n": 0, "cents": 0, "key": f"mistake:week:{wk}:{rs}"})
            x["n"] += 1
            x["cents"] += c
        g = _group(dict(r, reason=rs))
        gk = json.dumps(g, separators=(",", ":"))
        p = groups.setdefault(gk, {"group": gk, "pattern": json.dumps(g[:4], separators=(",", ":")), "signal": g[0], "payer_group": g[1],
                                   "procedure_code": g[2], "carc_group": g[3], "reason": rs, "label": label(rs), "n": 0, "cents": 0,
                                   "last": "", "rule": None, "rule_version": None, "key": "mistake:group:" + gk})
        p["n"] += 1
        p["cents"] += c
        d = practice_day(r.get("reported_at"))
        if d >= p["last"]:
            p["last"], p["rule"], p["rule_version"] = d, r.get("rule") or p["rule"], r.get("rule_version") or p["rule_version"]
    pats = sorted(groups.values(), key=lambda p: (-p["n"], -p["cents"], p["group"]))
    this = _week(t)
    return {"n": len(reps), "cents": sum(int(r.get("cents") or 0) for r in reps), "key": "mistake:all", "today": t, "this_week": this,
            "by_reason": [{"reason": k, "label": REASONS[k], "n": v[0], "cents": v[1], "key": f"mistake:reason:{k}"}
                          for k, v in by_reason.items() if v[0]],
            "weeks": [weeks[k] for k in sorted(weeks, reverse=True)], "week_now": weeks.get(this or "", {"week": this, "n": 0, "cents": 0, "by_reason": {}}),
            "patterns": pats[:PATTERNS_SHOWN], "patterns_more": max(0, len(pats) - PATTERNS_SHOWN), "patterns_n": len(pats),
            "reasons": dict(REASONS), "version": VERSION,
            "basis": ("Items a person reported with Already worked or paid?, and spot checks that said an item on the list was already "
                      "worked or paid, each item once, at its dollars when it was reported. A report is not money recovered, written "
                      "off, lost or given up: the money stays where the payer and EMA put it. Put back on the list, it no longer counts.")}


def list_entries(conn: sqlite3.Connection, key: str, spot_rows: Iterable[dict] | None = None) -> list[list]:
    """The items behind one of the numbers above: [[finding id, cents], ...], newest report first. Keys: mistake:all,
    mistake:reason:<reason>, mistake:week:<week>[:<reason>], mistake:group:<the pattern and reason, JSON>. KeyError for
    any other."""
    parts = key.split(":", 2)
    if parts[0] != "mistake" or len(parts) < 2:
        raise KeyError(key)
    reps = counted(conn, spot_rows)
    kind, rest = parts[1], (parts[2] if len(parts) > 2 else "")
    if kind == "all":
        keep = reps
    elif kind == "reason" and rest in REASONS:
        keep = [r for r in reps if r.get("reason") == rest]
    elif kind == "week" and rest:
        wk, _s, rs = rest.partition(":")
        keep = [r for r in reps if _week(r.get("reported_at")) == wk and (not rs or r.get("reason") == rs)]
    elif kind == "group" and rest:
        try:
            g = json.loads(rest)
        except ValueError:
            raise KeyError(key)
        keep = [r for r in reps if _group(r) == g]
    else:
        raise KeyError(key)
    return [[r["finding_id"], int(r.get("cents") or 0)] for r in sorted(keep, key=lambda r: str(r.get("reported_at") or ""), reverse=True)]


def similar_index(conn: sqlite3.Connection, spot_rows: Iterable[dict] | None = None) -> dict[tuple, dict]:
    """The newest counted report of each pattern: {(signal, payer group, code, CARC group): report}, for the notice on
    still-listed items like it. spot_rows: the spot checks where the host keeps them (counted: a serverless page passes the
    state folder's, which its dashboard copy does not hold), so both hosts give the notice on the same answers."""
    out: dict[tuple, dict] = {}
    for r in counted(conn, spot_rows):
        out[tuple(pattern_key(r.get("signal"), r.get("payer_group"), r.get("procedure_code"), r.get("carc_group")))] = r
    return out


def week_line(conn: sqlite3.Connection, today: str | None = None, spot_rows: Iterable[dict] | None = None) -> str:
    """The weekly summary's one line: items listed by mistake this week by reason, and the top patterns since the first
    report (counts and dollars: no patient, claim or note)."""
    from .report import money, say_items, say_what
    f = figures(conn, today, spot_rows)
    w = f.get("week_now") or {}
    reasons = ", ".join(f"{label(k)} {v['n']}" for k, v in sorted((w.get("by_reason") or {}).items(), key=lambda kv: -kv[1]["n"]))
    head = (f"Listed by mistake this week: {say_items(w.get('n') or 0)}, {money(w.get('cents') or 0)}" + (f" ({reasons})" if reasons else "")
            + ".")
    top = f["patterns"][:3]
    if not top:
        return head + " No item has been reported as already worked or paid yet."
    words = "; ".join(f"{say_what(p['signal'])}, {p['payer_group'] or 'payer not known'}, {p['procedure_code'] or 'no code'}"
                      f"{', ' + p['carc_group'] if p['carc_group'] else ''} ({p['label'].lower()}): {say_items(p['n'])}, {money(p['cents'])}"
                      for p in top)
    return head + f" Top patterns since the first report: {words}."


def bundle_counts(conn: sqlite3.Connection) -> dict:
    """The diagnostic bundle's part: the reports counted by pattern (signal, payer group, code, CARC group, reason) with
    counts, dollars, the month of the newest and the finding ids. Never a note, a person or a day of one item."""
    reps = counted(conn)
    groups: dict[str, dict] = {}
    for r in reps:
        g = _group(r)
        k = json.dumps(g)
        p = groups.setdefault(k, {"signal": g[0], "payer_group": g[1], "procedure_code": g[2], "carc_group": g[3], "reason": g[4],
                                  "n": 0, "cents": 0, "month": "", "rule": r.get("rule"), "rule_version": r.get("rule_version"),
                                  "finding_ids": []})
        p["n"] += 1
        p["cents"] += int(r.get("cents") or 0)
        p["month"] = max(p["month"], practice_day(r.get("reported_at"))[:7])      # the newest report's month, never its day
        p["finding_ids"].append(r["finding_id"])
    undone = conn.execute("SELECT COUNT(*) FROM item_reports WHERE undone_at IS NOT NULL").fetchone()[0] if _table(conn, "item_reports") else 0
    return {"version": VERSION, "items": len(reps), "cents": sum(int(r.get("cents") or 0) for r in reps), "undone": undone,
            "by_reason": {k: sum(1 for r in reps if r.get("reason") == k) for k in REASONS},
            "patterns": sorted(groups.values(), key=lambda p: (-p["n"], -p["cents"]))[:200]}


def summary(conn: sqlite3.Connection, today: str | None = None) -> dict:
    """The self-check's track record keeps this apart from RemitWatch's own waits and closures: items and dollars listed
    by mistake, by reason, and the last twelve weeks."""
    f = figures(conn, today)
    return {"n": f["n"], "cents": f["cents"], "by_reason": {r["reason"]: {"n": r["n"], "cents": r["cents"]} for r in f["by_reason"]},
            "weeks": [{"week": w["week"], "n": w["n"], "cents": w["cents"]} for w in f["weeks"][:12]]}

