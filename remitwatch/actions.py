"""
What people record on findings and alerts: one function per action, applied to whichever copy of the store is at hand.

In server mode the API calls these on the store directly. In serverless mode each action is also written to a journal
in the state folder (remitwatch.cloud) so that it survives and reaches the next detection run.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import unicodedata
from datetime import datetime, timezone
from typing import Any

STATUSES = ("open", "in_progress", "appealed", "resolved", "lost", "dismissed")

# Who is working (CRITIQUE_biller change 5): everyone signs in with the one shared password, so the page asks each person
# for their own name once per computer and sends it with every change (api.PERSON_HEADER); it is kept as the actor of what
# they did, in the item's history, where the shared sign-in was kept before. Staff names live in the store with the
# item's history only: never in a log line, a manifest or a bundle (runlog.Scrubber learns them as it learns patients').
PERSON_MAX = 40
# what the app itself writes as an actor (a hide rule, a fax sent again by the hourly run, the run, a packet): never a
# person's name, so "by retry" in a history is always the app and a count by person never counts the app
APP_ACTORS = frozenset({"system", "hide rule", "packets", "fax", "remitwatch", "retry", "cli", "anonymous", "owner", "a person",
                        "someone", "the run", "nobody"})
_PERSON_MARKS = frozenset(" .'\u2019-")


def person_name(value) -> str:
    """A person's own name as kept with what they do, or '' when `value` is not one: letters of any script (with their
    accents and vowel signs), with spaces and . ' - between them, starting with a letter, two letters at least and
    PERSON_MAX characters at most, never a word the app writes as an actor itself (APP_ACTORS). Spaces are collapsed and
    the letters put in one Unicode form, so one person's name typed on two computers is one name."""
    s = unicodedata.normalize("NFC", " ".join(str(value or "").split()))
    if not s or len(s) > PERSON_MAX or not s[0].isalpha() or sum(ch.isalpha() for ch in s) < 2 or s.lower() in APP_ACTORS:
        return ""
    if any(not (ch.isalpha() or ch in _PERSON_MARKS or unicodedata.category(ch).startswith("M")) for ch in s):
        return ""
    if s == s.lower() and s != s.upper():
        # typed all in lower case ("grace", "mark wu"): kept with a name's capitals, as the history, the pages and the
        # scrubber (runlog.Scrubber.people_exact masks a one-word name as written, with its capital) all read it
        s = "".join(ch.upper() if i == 0 or s[i - 1] in _PERSON_MARKS else ch for i, ch in enumerate(s))
    return s


# Faxes sent and received (remitwatch.fax), each payer's confirmed fax numbers, and what each note review taught (the
# suggested templates): written through the journal like statuses, so they last on a serverless host too.
FAX_DDL = """
CREATE TABLE IF NOT EXISTS faxes (
    fax_key TEXT PRIMARY KEY, direction TEXT, finding_id TEXT, packet_id TEXT, payer_group TEXT, number TEXT, purpose TEXT,
    level INTEGER, provider TEXT, provider_id TEXT, status TEXT, pages INTEGER, error TEXT, created_at TEXT, updated_at TEXT,
    sent_at TEXT, doc TEXT
);
CREATE INDEX IF NOT EXISTS ix_fax_finding ON faxes(finding_id);
CREATE TABLE IF NOT EXISTS payer_fax (
    payer_group TEXT, purpose TEXT, number TEXT, confirmed_by TEXT, confirmed_at TEXT, previous TEXT, changed_at TEXT,
    auto_ok INTEGER, checked_by TEXT, checked_at TEXT, history TEXT, PRIMARY KEY (payer_group, purpose)
);
CREATE TABLE IF NOT EXISTS note_lessons (
    lesson_key TEXT PRIMARY KEY, created_at TEXT, finding_id TEXT, payer_group TEXT, payer_kind TEXT, signal TEXT, code TEXT,
    npi TEXT, provider TEXT, recommendation TEXT, supports TEXT, amount_cents INTEGER, gaps TEXT, tips TEXT
);
"""
# payer_fax, beyond the number and who saved it: the number it replaced and when (previous, changed_at), whether a person
# has confirmed a changed number for the sends nobody presses a button for (auto_ok, checked_by, checked_at; retries and
# follow-ups wait until then), and every save and confirmation (history)
PAYER_FAX_ADDED = (("previous", "TEXT"), ("changed_at", "TEXT"), ("auto_ok", "INTEGER"), ("checked_by", "TEXT"), ("checked_at", "TEXT"),
                   ("history", "TEXT"))
FAX_COLS = ("direction", "finding_id", "packet_id", "payer_group", "number", "purpose", "level", "provider", "provider_id", "status",
            "pages", "error", "created_at", "updated_at", "sent_at", "doc")
LESSON_COLS = ("created_at", "finding_id", "payer_group", "payer_kind", "signal", "code", "npi", "provider", "recommendation",
               "supports", "amount_cents", "gaps", "tips")


def ensure_fax_tables(conn: sqlite3.Connection) -> None:
    conn.executescript(FAX_DDL)
    have = {r[1] for r in conn.execute("PRAGMA table_info(payer_fax)")}
    for col, typ in PAYER_FAX_ADDED:
        if col not in have:             # a store made before these columns
            conn.execute(f"ALTER TABLE payer_fax ADD COLUMN {col} {typ}")


def heir_of(conn: sqlite3.Connection, finding_id):
    """The item a record written for `finding_id` belongs to now: the item itself while it exists; once detection gave its
    money a new id (detect.carry_to_heirs keeps the pair), its heir. A copy without these tables keeps the id as written."""
    if not finding_id:
        return finding_id
    try:
        if conn.execute("SELECT 1 FROM findings WHERE finding_id=?", (finding_id,)).fetchone():
            return finding_id
        r = conn.execute("SELECT new_id FROM finding_heirs WHERE old_id=?", (finding_id,)).fetchone()
    except sqlite3.OperationalError:            # no findings or finding_heirs table in this copy
        return finding_id
    return r[0] if r else finding_id


def upsert_fax(conn: sqlite3.Connection, rec: dict) -> None:
    """apply_fax for a store whose tables exist: it runs inside a transaction a caller holds (making the tables would end it).
    A fax recorded for an item whose money has a new id since is filed under the heir (heir_of)."""
    if rec.get("finding_id"):
        rec = dict(rec, finding_id=heir_of(conn, rec["finding_id"]))
    key = rec["fax_key"]
    vals = {k: (json.dumps(rec[k], default=str) if k == "doc" and not isinstance(rec[k], (str, type(None))) else rec[k])
            for k in FAX_COLS if k in rec}
    if conn.execute("SELECT 1 FROM faxes WHERE fax_key=?", (key,)).fetchone():
        if vals:
            conn.execute(f"UPDATE faxes SET {', '.join(f'{k}=?' for k in vals)} WHERE fax_key=?", (*vals.values(), key))
    else:
        conn.execute(f"INSERT INTO faxes (fax_key, {', '.join(vals)}) VALUES (?{', ?' * len(vals)})", (key, *vals.values()))


def apply_fax(conn: sqlite3.Connection, rec: dict) -> None:
    """Add a fax, or bring one up to date: only the fields given are changed (a status check sends only the status)."""
    ensure_fax_tables(conn)
    upsert_fax(conn, rec)


def apply_fax_new(conn: sqlite3.Connection, rec: dict) -> None:
    """Add a fax only where this copy has none under its key: a serverless send whose record was never written, found from
    its marker (remitwatch.api._adopt_marker). A copy that has the fax already keeps it as it is."""
    ensure_fax_tables(conn)
    if not conn.execute("SELECT 1 FROM faxes WHERE fax_key=?", (rec["fax_key"],)).fetchone():
        upsert_fax(conn, rec)


def _history(raw: str | None, entry: dict) -> str:
    try:
        hist = json.loads(raw or "[]")
    except ValueError:
        hist = []
    hist = [h for h in (hist if isinstance(hist, list) else []) if isinstance(h, dict)]
    if entry not in hist:
        hist.append(entry)
    return json.dumps(sorted(hist, key=lambda h: str(h.get("at") or ""))[-40:])


def apply_payer_fax(conn: sqlite3.Connection, a: dict) -> None:
    """A payer's fax number for one purpose ('appeal', 'level_2'), confirmed by a person; an empty number removes it (the
    row stays, with no number, so the removal is dated like any change). The newest save wins whatever order the saves
    arrive in: an instance of a serverless host can apply an older save after its own. A number that replaces another is
    not used by a send nobody pressed a button for (a retry, a follow-up) until a person confirms it (apply_payer_fax_check).
    Every save is kept in the row's history: the number, who, when."""
    ensure_fax_tables(conn)
    pg, purpose = a["payer_group"], a.get("purpose") or "appeal"
    num, who, at = a.get("number") or "", a.get("actor") or "", a.get("at") or _now()
    r = conn.execute("SELECT number, confirmed_at, previous, changed_at, auto_ok, history FROM payer_fax WHERE payer_group=? AND purpose=?",
                     (pg, purpose)).fetchone()
    hist = _history(r[5] if r else None, {"number": num, "by": who, "at": at})
    cur = (r[0] or "") if r else ""
    if r and ((r[1] or "") > at or ((r[1] or "") == at and cur == num)):
        # an older save than the one in place (or this very save, applied again): it changes nothing but the history
        conn.execute("UPDATE payer_fax SET history=? WHERE payer_group=? AND purpose=?", (hist, pg, purpose))
        return
    if r and cur == num:
        # the same number saved again: who saved it last, nothing else
        conn.execute("UPDATE payer_fax SET confirmed_by=?, confirmed_at=?, history=? WHERE payer_group=? AND purpose=?", (who, at, hist, pg, purpose))
        return
    before = cur or ((r[2] or "") if r else "")         # the number in use before this save (a removal keeps it as previous)
    changed = bool(before) and num != before
    if changed or not num:
        previous, changed_at = before, at
    else:                                                 # the first number, or the one removed saved again
        previous, changed_at = "", (r[3] if r else None)
    auto_ok = 0 if (changed and num) else 1
    conn.execute("""INSERT OR REPLACE INTO payer_fax (payer_group, purpose, number, confirmed_by, confirmed_at, previous, changed_at, auto_ok,
                    checked_by, checked_at, history) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                 (pg, purpose, num, who, at, previous, changed_at, auto_ok, None if auto_ok == 0 else who, None if auto_ok == 0 else at, hist))


def apply_payer_fax_check(conn: sqlite3.Connection, a: dict) -> None:
    """A person confirms a payer's changed fax number, as shown to them: from then on retries and follow-ups use it. A
    confirmation of a number that is no longer the one saved changes nothing."""
    ensure_fax_tables(conn)
    pg, purpose = a["payer_group"], a.get("purpose") or "appeal"
    num, who, at = a.get("number") or "", a.get("actor") or "", a.get("at") or _now()
    r = conn.execute("SELECT number, confirmed_at, history FROM payer_fax WHERE payer_group=? AND purpose=?", (pg, purpose)).fetchone()
    if not r or not num or (r[0] or "") != num or (r[1] or "") > at:
        return
    conn.execute("UPDATE payer_fax SET auto_ok=1, checked_by=?, checked_at=?, history=? WHERE payer_group=? AND purpose=?",
                 (who, at, _history(r[2], {"number": num, "by": who, "at": at, "confirmed": True}), pg, purpose))


def apply_event(conn: sqlite3.Connection, a: dict) -> bool:
    """A line in an item's history that changes no status: a follow-up faxed, the payer's answer received
    (remitwatch.fax). False when the item is not in this copy, so the journal keeps the entry and tries it again. A line for
    an item whose money has a new id since goes into the heir's history (heir_of)."""
    fid = heir_of(conn, a["finding_id"])
    r = conn.execute("SELECT status FROM findings WHERE finding_id=?", (fid,)).fetchone()
    if not r:
        return False
    at, kind, note = a.get("at") or _now(), a.get("event") or "fax", a.get("note") or ""
    if not conn.execute("SELECT 1 FROM finding_events WHERE finding_id=? AND at=? AND kind=? AND COALESCE(note,'')=?",
                        (fid, at, kind, note)).fetchone() and not _taken_back(conn, fid, at, kind, note):
        conn.execute("INSERT INTO finding_events (finding_id, at, kind, from_status, to_status, amount_cents, actor, note) VALUES (?,?,?,?,?,?,?,?)",
                     (fid, at, kind, r[0], r[0], a.get("amount_cents"), a.get("actor") or "", note))
    return True


def _taken_back(conn: sqlite3.Connection, finding_id: str, at: str, kind: str, note: str) -> bool:
    """Whether this line is in the item's history already, taken back by an Undo with the Sent it went with (undo_change:
    kept as UNDONE, its own kind in its undo column). A journal entry folded again (the next run, another instance's copy)
    must not write it a second time, as work nobody undid."""
    if UNDO_COLUMN not in {r[1] for r in conn.execute("PRAGMA table_info(finding_events)")}:
        return False
    return any(_json_dict(r[0]).get("was") == kind for r in conn.execute(
        f"SELECT {UNDO_COLUMN} FROM finding_events WHERE finding_id=? AND at=? AND kind=? AND COALESCE(note,'')=?",
        (finding_id, at, UNDONE, note)))


# Hide rules: a reason a payer is known not to pay (a visit with modifier 57 at a payer that never pays it) leaves the lists.
# Its open items go to Let go with the rule's note, and so do new ones after each analysis; an item a person has worked or
# reopened is left alone. Removing the rule reopens what it hid (and nothing another rule in force still covers). A removed
# rule stays as a row with the date it was removed (removed_at), so that journal entries applied again later (a serverless
# instance loading a new copy, a cycle whose journal delete failed), in any order, change nothing: an add or a remove older
# than the rule's last change is skipped.
# A rule is payer x signal x code x modifier x reason (remitwatch.archive_rules.hide_rule: '*' for any; a code, a comma
# list or an '@family'; one modifier or 'none'; a reason with or without its group). A rule saved before the finer grain is
# the same rule with '*' for code, modifier and reason.
HIDE_DDL = """
CREATE TABLE IF NOT EXISTS hide_rules (
    payer_group TEXT, signal TEXT, code TEXT DEFAULT '*', modifier TEXT DEFAULT '*', reason TEXT DEFAULT '*', actor TEXT, at TEXT,
    note TEXT, removed_at TEXT, PRIMARY KEY (payer_group, signal, code, modifier, reason)
);
"""
HIDE_GRAIN = ("code", "modifier", "reason")
HIDE_ACTOR = "hide rule"
# the start of the line an item's history gets when the owner's rule for a code from every payer lets it go (rule_event_note)
OWNER_RULE_NOTE = "Not pursued, the owner's rule"
# The rule lets an item go only while its money is wholly on the rule's codes. An analysis that finds an item it let go
# holding money on another code too (a reason EMA posts as contractual gains a G2211's write-off within its year; a claim
# gains a line) lists it again (Detector.save): its history gets this line (owner_rule_back_note), the decision log this rule
OWNER_RULE_BACK = "Listed again: it now holds money on codes other than"
OWNER_RULE_BACK_RULE = "hide_rule:every payer|the owner's code rule no longer covers it"
_OWNER_RULE_CODES = re.compile(r"for code (.+?) from every payer")
# Never hidden wholesale for a payer: a claim no payer answered (or one rejected before reaching the payer, or one that
# never left EMA) is not a reason the payer won't pay; neither is a payment EMA never posted, a second payer nobody
# billed, or a credit to refund. Each is money nobody has asked for yet (or owed back), so each one is let go only by a
# person, one at a time.
NEVER_HIDDEN = frozenset({"NO_ANSWER", "REJECTED_PRE_PAYER", "NOT_SENT", "REMIT_NOT_POSTED", "SECONDARY_NOT_BILLED", "CREDIT_BALANCE"})
# What decided an item's status last, for SQL over `findings f`: a line in its history that changes no status (a payer's
# fax read, a follow-up faxed) does not count, so an item the payer wrote about is still the rule's to bring back.
DECIDING_KINDS = "('manual','hidden','unhidden','paid_on_later_remit','reopened')"
LAST_DECISION = (f"(SELECT e.kind FROM finding_events e WHERE e.finding_id=f.finding_id AND e.kind IN {DECIDING_KINDS} "
                 "ORDER BY e.at DESC, e.id DESC LIMIT 1)")


def ensure_hide_rules(conn: sqlite3.Connection) -> None:
    """The hide_rules table at the five-part grain. A table made before removed rules were kept gains removed_at; one made
    before the finer grain (keyed by payer and signal) is rebuilt with the five-part key in one transaction, every rule kept
    as it was ('*' for code, modifier and reason), so it hides and shows again exactly what it did."""
    conn.executescript(HIDE_DDL)
    have = {r[1] for r in conn.execute("PRAGMA table_info(hide_rules)")}
    if "removed_at" not in have:
        conn.execute("ALTER TABLE hide_rules ADD COLUMN removed_at TEXT")     # a store made before removed rules were kept
        have.add("removed_at")
    if not set(HIDE_GRAIN) <= have:
        conn.executescript(f"""BEGIN;
            ALTER TABLE hide_rules RENAME TO hide_rules_payer_signal;
            {HIDE_DDL}
            INSERT OR REPLACE INTO hide_rules (payer_group, signal, code, modifier, reason, actor, at, note, removed_at)
                SELECT payer_group, signal, '*', '*', '*', actor, at, note, removed_at FROM hide_rules_payer_signal;
            DROP TABLE hide_rules_payer_signal;
            COMMIT;""")


def rules_in_force(conn: sqlite3.Connection) -> str:
    """SQL that keeps the rules in force (not removed): every rule, in a store made before removed rules were kept."""
    have = {r[1] for r in conn.execute("PRAGMA table_info(hide_rules)")}
    return "removed_at IS NULL" if "removed_at" in have else "1=1"


def hide_rule_of(a: dict) -> dict:
    """A rule (or a journal entry naming one) in its canonical five-part form (remitwatch.archive_rules.hide_rule); an
    entry written before the finer grain names payer and signal only."""
    from .archive_rules import hide_rule
    return hide_rule(a.get("payer_group") or "", a.get("signal"), a.get("code"), a.get("modifier"), a.get("reason"))


def _never(alias: str = "") -> str:
    a = f"{alias}." if alias else ""
    return f"{a}signal NOT IN ({','.join(repr(x) for x in sorted(NEVER_HIDDEN))})"


def rule_event_note(rule: dict, note: str) -> str:
    """The line an item's history gets when a rule lets it go: the rule's note; for the owner's rule for a code from every
    payer (archive_rules.code_rule_ok), what the rule is and the owner's words. The state (states.py), the Hidden list and
    the figure of what the owner's rule lets go (results.owner_rule_figure) read it from there."""
    from .archive_rules import every_payer, rule_codes
    if every_payer(rule):
        return f"{OWNER_RULE_NOTE} for code {', '.join(sorted(rule_codes(rule)))} from every payer: {note}".rstrip(": ")
    return note


# what code_rule_rows reads of an item: what archive_rules.hide_match tests, for the owner's rule and a payer's alike
CODE_RULE_COLS = ("finding_id", "signal", "payer_group", "procedure_code", "original_procedure_code", "billed_code", "line_key",
                  "evidence", "state_rule", "code_category", "modifiers", "carc", "shortfall_cents", "status")


def code_rule_rows(conn: sqlite3.Connection, rule: dict, where: str = "1=1", params: tuple | list = ()) -> list[dict]:
    """The findings rows the owner's rule for a code from every payer covers, among those `where` keeps (SQL over
    `findings f` with its `params`): the rows that name one of its codes anywhere (a code column, the evidence's text, a
    signal about one code), then archive_rules.code_rule_covers on each, which decides (a claim's evidence lists the codes
    its money is on; one SQL condition cannot tell a claim of 77600 alone from one of 77600 and 17311). Each row a dict of
    CODE_RULE_COLS the store has."""
    from .archive_rules import SIGNAL_CODES, code_rule_covers, rule_codes
    cols = {r[1] for r in conn.execute("PRAGMA table_info(findings)")}
    codes = sorted(rule_codes(rule))
    if not codes or not cols:
        return []
    want = [c for c in CODE_RULE_COLS if c in cols]
    q = ",".join("?" * len(codes))
    pre: list[str] = []
    args: list = []
    for c in ("procedure_code", "original_procedure_code", "billed_code"):
        if c in cols:
            pre.append(f"f.{c} IN ({q})")
            args += codes
    if "evidence" in cols:
        for code in codes:              # a code is letters and digits only (rule_codes): nothing in it is a LIKE pattern
            pre.append("f.evidence LIKE ?")
            args.append(f'%"{code}"%')
    sigs = sorted(s for s, c in SIGNAL_CODES.items() if c in codes)
    if sigs and "signal" in cols:
        pre.append(f"f.signal IN ({','.join('?' * len(sigs))})")
        args += sigs
    if not pre:
        return []
    got = conn.execute(f"SELECT {', '.join('f.' + c for c in want)} FROM findings f WHERE ({' OR '.join(pre)}) AND {where}",
                       (*args, *params)).fetchall()
    return [x for x in (dict(zip(want, r)) for r in got) if code_rule_covers(rule, x)]


def _still_covers(rule: dict, item: dict) -> bool:
    """Whether a rule in force covers an item a removed rule had let go, so it stays let go: a payer's rule never covers a
    kind of item it never lets go (NEVER_HIDDEN); the owner's rule for a code, as it lets go."""
    from .archive_rules import every_payer, hide_match
    return hide_match(rule, item) and (every_payer(rule) or item.get("signal") not in NEVER_HIDDEN)


def hide_candidates(conn: sqlite3.Connection, payer_group: str, signal: str, at: str, code: str | None = "*",
                    modifier: str | None = "*", reason: str | None = "*") -> list[str]:
    """The open items one rule lets go now: what the hide preview counts and what _hide_matching moves. Never an item a
    person has changed (their decision stands), one whose status was decided after `at` (an entry applied again must not
    undo what came after it), nor one of a kind that is let go only one at a time (NEVER_HIDDEN). The owner's rule for a
    code from every payer lets go what the practice would chase on its codes whatever the kind (a claim nobody answered or
    never sent, a second payer never billed): archive_rules.code_rule_covers, never money owed back."""
    from .archive_rules import code_rule_ok, every_payer, hide_sql
    have = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "findings" not in have:
        return []
    rule = hide_rule_of({"payer_group": payer_group, "signal": signal, "code": code, "modifier": modifier, "reason": reason})
    touched, t_params = "", []
    if "finding_events" in have:
        touched = f"AND f.finding_id NOT IN (SELECT finding_id FROM finding_events WHERE kind='manual' OR (kind IN {DECIDING_KINDS} AND at > ?))"
        t_params = [at]
    if every_payer(rule):
        if not code_rule_ok(rule):
            return []
        # nothing is left to chase on an item that is done (paid, or settled by the patient or a second payer), and one
        # another owner's policy accepted is that policy's: neither is the rule's to let go
        cols = {r[1] for r in conn.execute("PRAGMA table_info(findings)")}
        live = " AND COALESCE(f.work_state,'') NOT IN ('done','accepted')" if "work_state" in cols else ""
        return [r["finding_id"] for r in code_rule_rows(conn, rule, f"f.status='open' AND COALESCE(f.stale,0)=0{live} {touched}",
                                                       t_params)]
    if signal in NEVER_HIDDEN or not rule["payer_group"]:
        return []
    cond, params = hide_sql(rule, alias="f")
    return [r[0] for r in conn.execute(f"""SELECT f.finding_id FROM findings f WHERE {cond} AND {_never('f')} AND f.status='open'
                                           AND COALESCE(f.stale,0)=0 {touched}""", tuple(params) + tuple(t_params))]


def _hide_matching(conn: sqlite3.Connection, payer_group: str, signal: str, note: str, at: str, code: str | None = "*",
                   modifier: str | None = "*", reason: str | None = "*", skip: list | None = None) -> int:
    """Move the open items of one rule to Let go (hide_candidates says which), leaving out those in `skip` (a fax was
    going out for them when the rule was added: api.hide_add)."""
    have = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    left_out = set(skip or ())
    ids = [i for i in hide_candidates(conn, payer_group, signal, at, code, modifier, reason) if i not in left_out]
    said = rule_event_note(hide_rule_of({"payer_group": payer_group, "signal": signal, "code": code, "modifier": modifier,
                                         "reason": reason}), note)
    for fid in ids:
        conn.execute("UPDATE findings SET status='dismissed', status_changed_at=? WHERE finding_id=?", (at, fid))
        if "finding_events" in have:
            conn.execute("INSERT INTO finding_events (finding_id, at, kind, from_status, to_status, amount_cents, actor, note) "
                         "VALUES (?,?,'hidden','open','dismissed',NULL,?,?)", (fid, at, HIDE_ACTOR, said))
    return len(ids)


def apply_hide_rule(conn: sqlite3.Connection, a: dict) -> None:
    """Add a rule and hide what it covers, or remove one and reopen what it hid (and nothing a person has changed since,
    nor what another rule in force still covers). An entry older than the rule's last change (added or removed) is
    skipped, so applying the journal again is harmless. An entry for every payer that does not name its codes alone
    (archive_rules.code_rule_ok: the page and the API never send one) is never stored: it would let go far more than the
    owner looked at."""
    from .archive_rules import code_rule_ok, every_payer, hide_sql
    ensure_hide_rules(conn)
    r = hide_rule_of(a)
    if every_payer(r) and not code_rule_ok(r):
        return
    pg, sig, at = r["payer_group"], r["signal"], a.get("at") or _now()
    key = (pg, sig, r["code"], r["modifier"], r["reason"])
    where = "payer_group=? AND signal=? AND code=? AND modifier=? AND reason=?"
    row = conn.execute(f"SELECT at, removed_at FROM hide_rules WHERE {where}", key).fetchone()
    if row and max(row[0] or "", row[1] or "") > at:
        return
    if a.get("op") == "remove":
        if row:
            conn.execute(f"UPDATE hide_rules SET removed_at=? WHERE {where}", (at, *key))
        else:           # a copy that never had the rule keeps the date too, so an older add applied after this one is skipped
            conn.execute("INSERT INTO hide_rules (payer_group, signal, code, modifier, reason, actor, at, note, removed_at) "
                         "VALUES (?,?,?,?,?,?,NULL,'',?)", (*key, a.get("actor") or "", at))
        have = {x[0] for x in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "finding_events" not in have or "findings" not in have:
            return
        others = [o for o in _rules_now(conn) if (o["payer_group"], o["signal"], o["code"], o["modifier"], o["reason"]) != key]
        cols = {x[1] for x in conn.execute("PRAGMA table_info(findings)")}
        if every_payer(r):
            # what the owner's rule let go and no other rule in force covers comes back (code_rule_covers decides, row by row;
            # the items' last decisions read in one pass, last_decisions)
            last = last_decisions(conn)
            reopen = [x["finding_id"] for x in code_rule_rows(conn, r, "f.status='dismissed'")
                      if (last.get(x["finding_id"]) or ("", ""))[0] == "hidden" and not any(_still_covers(o, x) for o in others)]
        else:
            cond, params = hide_sql(r, alias="f")
            by_payer = [o for o in others if not every_payer(o)]
            by_code = [o for o in others if every_payer(o)]
            sql_others = [hide_sql(o, alias="f") for o in by_payer]
            # an item another payer's rule in force covers stays hidden; a rule's test on a column the item lacks (no original
            # or billed code, no reason code) is NULL there, not FALSE, and counts as not covering it: the item is reopened.
            # One the owner's rule for a code from every payer covers stays hidden too (code_rule_covers, row by row)
            still = (" AND NOT COALESCE((" + " OR ".join(f"({c})" for c, _p in sql_others) + "), 0)") if sql_others else ""
            want = [c for c in CODE_RULE_COLS if c in cols]
            got = conn.execute(f"""SELECT {', '.join('f.' + c for c in want)} FROM findings f WHERE {cond} AND f.status='dismissed'
                                   AND {LAST_DECISION}='hidden'{still}""", (*params, *[x for _c, p in sql_others for x in p])).fetchall()
            reopen = [x["finding_id"] for x in (dict(zip(want, g)) for g in got) if not any(_still_covers(o, x) for o in by_code)]
        for fid in reopen:
            conn.execute("UPDATE findings SET status='open', status_changed_at=? WHERE finding_id=?", (at, fid))
            conn.execute("INSERT INTO finding_events (finding_id, at, kind, from_status, to_status, amount_cents, actor, note) "
                         "VALUES (?,?,'unhidden','dismissed','open',NULL,?,?)", (fid, at, a.get("actor") or "", "rule removed"))
        return
    note = (a.get("note") or "").strip()[:300] or (f"Code {r['code']}: not pursued" if every_payer(r) else
                                                    f"Hidden: {pg} is not expected to pay these")
    conn.execute("INSERT OR REPLACE INTO hide_rules (payer_group, signal, code, modifier, reason, actor, at, note, removed_at) "
                 "VALUES (?,?,?,?,?,?,?,?,NULL)", (*key, a.get("actor") or "", at, note))
    _hide_matching(conn, pg, sig, note, at, r["code"], r["modifier"], r["reason"],
                   a.get("skip") if isinstance(a.get("skip"), list) else None)


def _rules_now(conn: sqlite3.Connection) -> list[dict]:
    """The rules in force, five-part, with their notes (remitwatch.archive_rules.read_hide_rules reads any grain)."""
    from .archive_rules import read_hide_rules
    return read_hide_rules(conn)


def last_decisions(conn: sqlite3.Connection) -> dict[str, tuple[str, str]]:
    """Each item's last decision in its history ({finding id: (kind, note)}, DECIDING_KINDS, newest by time then id, as
    LAST_DECISION reads it), in one pass over the history: the compact store the serverless run holds has no index on it,
    and a lookup per item would read the whole history once per item. Empty without the history."""
    try:
        got = conn.execute(f"SELECT finding_id, kind, note, at, id FROM finding_events WHERE kind IN {DECIDING_KINDS}").fetchall()
    except sqlite3.Error as exc:
        from . import runlog
        runlog.caught(exc, "actions:last_decisions", level="warning")      # no history in this copy: no decision is known
        return {}
    newest: dict[str, tuple] = {}
    for fid, kind, note, at, eid in got:
        key = (str(at or ""), int(eid or 0))
        if fid not in newest or key > newest[fid][0]:
            newest[fid] = (key, kind, note)
    return {fid: (kind, str(note or "")) for fid, (_k, kind, note) in newest.items()}


def owner_rule_ever(conn: sqlite3.Connection) -> bool:
    """Whether an owner's rule for a code from every payer was ever made in this store (in force or taken back: hide_rules
    keeps a removed rule). Without one no item can carry its line, so the figures that read the whole history for it
    (owner_rule_ids, results.owner_rule_figure: Today reads it on every visit) skip that read."""
    from .archive_rules import ANY_PAYER
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='hide_rules'").fetchone():
        return False        # no hide_rules table in this copy: no rule was ever made in it
    return conn.execute("SELECT 1 FROM hide_rules WHERE payer_group = ? LIMIT 1", (ANY_PAYER,)).fetchone() is not None


def owner_rule_ids(conn: sqlite3.Connection, prefix: str = OWNER_RULE_NOTE) -> set[str]:
    """The items the owner's rule for a code from every payer let go and that stay let go by it: Let go, and the last
    decision in the item's history is that rule's line (rule_event_note; `prefix` narrows it to one rule's codes). A
    person's later status, Show again, or an analysis that lists it again (OWNER_RULE_BACK) takes an item out. Stale items
    too (the caller leaves them out where it counts)."""
    return set(_owner_rule_lines(conn, prefix))


def _owner_rule_lines(conn: sqlite3.Connection, prefix: str = OWNER_RULE_NOTE) -> dict[str, str]:
    """owner_rule_ids' items with the rule's line in their history ({finding id: the line}), read in one pass."""
    if not owner_rule_ever(conn):
        return {}
    mine = {fid: note for fid, (kind, note) in last_decisions(conn).items() if kind == "hidden" and note.startswith(prefix)}
    if not mine:
        return {}
    return {r[0]: mine[r[0]] for r in conn.execute("SELECT finding_id FROM findings WHERE status='dismissed'") if r[0] in mine}


def owner_rule_held(conn: sqlite3.Connection) -> tuple[dict[str, str], list[dict]]:
    """For an analysis's save (Detector.save): the items the owner's rule for a code from every payer let go and that stay
    let go by it ({finding id: the codes its line names}, as owner_rule_ids reads them) and the hide rules in force, so the
    save can list again one that no rule covers any more (still_covered). Nothing is read where no such rule was ever made."""
    held = _owner_rule_lines(conn)
    if not held:
        return {}, []
    out = {}
    for fid, note in held.items():
        m = _OWNER_RULE_CODES.search(note)
        out[fid] = m.group(1) if m else ""
    return out, _rules_now(conn)


def still_covered(rules: list[dict], item: dict) -> bool:
    """Whether a hide rule in force covers an item (a findings row or the analysis's own item) that the owner's rule let
    go: the owner's rule for a code as it lets go (archive_rules.code_rule_covers: the item's money wholly on its codes), a
    payer's rule never on a kind it never lets go (_still_covers)."""
    return any(_still_covers(r, item) for r in rules)


def owner_rule_back_note(codes: str) -> str:
    """The line an item's history gets when an analysis lists it again after the owner's rule let it go (OWNER_RULE_BACK):
    `codes` as the rule's own line named them ('77600', or '77600, 77610')."""
    c = codes or "the owner's codes"
    return f"{OWNER_RULE_BACK} {c}. The owner's rule lets go only what is wholly on {c}, and leaves {c} out of its amount."


def owner_codes(conn: sqlite3.Connection) -> frozenset[str]:
    """The codes the owner's rules for every payer name, in force now (archive_rules.code_rule_ok): what the analysis leaves
    out of a claim's item that holds them among other lines (remitwatch.detect). Empty without the table."""
    from .archive_rules import code_rule_ok, rule_codes
    try:
        return frozenset(c for r in _rules_now(conn) if code_rule_ok(r) for c in rule_codes(r))
    except sqlite3.Error as exc:
        from . import runlog
        runlog.caught(exc, "actions:owner_codes", level="warning")      # no rule read: every claim keeps all its lines
        return frozenset()


def apply_hide_rules(conn: sqlite3.Connection) -> int:
    """After an analysis: every rule in force hides the new items it covers. A table at the old grain is brought to the
    five-part key first (ensure_hide_rules), on whichever host runs the analysis."""
    have = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "hide_rules" not in have:
        return 0
    ensure_hide_rules(conn)
    at = _now()
    return sum(_hide_matching(conn, r["payer_group"], r["signal"], r.get("note") or "", at, r["code"], r["modifier"], r["reason"])
               for r in _rules_now(conn))


def apply_lesson(conn: sqlite3.Connection, rec: dict) -> None:
    ensure_fax_tables(conn)
    vals = {k: (json.dumps(rec.get(k)) if k in ("gaps", "tips") else rec.get(k)) for k in LESSON_COLS}
    conn.execute(f"INSERT OR IGNORE INTO note_lessons (lesson_key, {', '.join(vals)}) VALUES (?{', ?' * len(vals)})",
                 (rec["lesson_key"], *vals.values()))


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


JOURNAL_RUN = "journal:"        # a manual event's run_id: the journal entry it came from, so a replay applies it once
# A person's change pressed on a page drawn before the run changed the item by itself is kept out (apply_status): this line
# in the item's history says so. It changes no status, so it is no decision anywhere (DECIDING_KINDS, detect.save).
NOT_APPLIED = "not_applied"
STATUS_WORDS = {"open": "To do", "in_progress": "Started", "appealed": "Sent", "resolved": "Paid", "lost": "Lost", "dismissed": "Let go"}
# Undo, the toast's button after a status change in an item's panel (static/features.js panelUndo, review G-1). The change
# is named by its id (api's set_status answers with it; on a serverless host it is the journal entry's own id), and its
# line keeps what the item had before it and a digest of what it had right after (finding_events.undo: UNDO_FIELDS, the
# state the rules wrote, the reports it ended). Undo puts all of that back, and only while the item stands as the change
# left it (no later decision in its history and the same digest: no other person, no run, no second change) and within
# UNDO_SECONDS: else it is refused and nothing changes. The change's line stays in the history as UNDONE and the Undo
# writes a line of its own (UNDO): neither is a decision (DECIDING_KINDS) nor anybody's work (states._rw, results.work_of,
# api.people, hindsight, the decision log's person check), so every rule reads the item as if the change was never made.
# The line the change's status line repeats goes with it (results.repeated_line, results' one rule of "the same work"):
# Mark billed writes its own 'billed' line and then the Sent that says who was billed; the Undo of that Sent keeps the
# 'billed' line too as UNDONE, its kind in its undo column ({"was", "with"}), so neither press counts as work anywhere
# and the history still shows both. "Put it back on the list" (remitwatch.mistakes.apply_undo) is an Undo the same way.
UNDONE = "undone"
UNDO = "undo"
UNDO_COLUMN = "undo"
UNDO_SECONDS = 120          # the page offers Undo for 10 seconds; the rest allows for the network and a busy store
UNDO_FIELDS = ("status", "notes", "status_changed_at", "recovered_cents", "recovered_date", "appealed_at", "auto_note", "prev_status")
UNDO_STATE = ("work_state", "follow_up_on", "state_basis", "state_rule", "appeal_block")
UNDO_WATCH = ("run_id", "last_seen", "stale")       # what an analysis writes on every item it finds: a run since moves them


def _changed_by_run(conn: sqlite3.Connection, finding_id: str, status: str, auto_note: str | None) -> str | None:
    """What the run did to an item by itself, in words for its history, or None: closed it as Paid on a payment it found
    (Paid with its automatic note), or let it go under a reason hidden for its payer (Let go, the hide rule's decision last)."""
    if status == "resolved" and auto_note:
        return "the run closed it as Paid"
    if status == "dismissed":
        try:
            last = conn.execute(f"""SELECT kind FROM finding_events WHERE finding_id=? AND kind IN {DECIDING_KINDS}
                                    ORDER BY at DESC, id DESC LIMIT 1""", (finding_id,)).fetchone()
        except sqlite3.OperationalError:            # a copy without the history
            return None
        if last and last[0] == "hidden":
            return "its reason was hidden for this payer"
    return None


def apply_status(conn: sqlite3.Connection, finding_id: str, status: str, notes: str | None = None, recovered_cents: int | None = None,
                 actor: str = "", at: str | None = None, seen: str | None = None, entry: str | None = None,
                 change: str | None = None) -> bool:
    """Set a finding's status and log the change. Returns False when the finding does not exist. `seen` is the status the
    person was looking at when they made the change (recorded in the journal on a serverless host): it is logged as the
    status they changed from, because the copy this is replayed on may have moved since. `entry`: the journal entry's own
    id; an entry is applied once by that id (an entry whose change was undone since stays applied: UNDONE). An entry
    written before entries had one is recognised as before. A status written for an item whose money has a new id since
    (a page opened before the run, a journal entry folded after it) is the heir's (heir_of): applied to it, and checked
    against it for being applied already. A change whose page showed another status than the item has now, where the
    change since was the run's own (a Paid it found, a reason hidden for the payer), is not applied: a line in the item's
    history says so (NOT_APPLIED), and a person decides. `change`: the id a person's Undo names this change by (one item's
    change from its panel): its line keeps what Undo puts back (undo_change)."""
    if status not in STATUSES:
        raise ValueError("bad status")
    conn.row_factory = sqlite3.Row
    finding_id = heir_of(conn, finding_id)
    r = conn.execute("SELECT status, shortfall_cents, appealed_at, auto_note FROM findings WHERE finding_id=?", (finding_id,)).fetchone()
    if not r:
        return False
    now = at or _now()
    if entry:
        if conn.execute(f"SELECT 1 FROM finding_events WHERE finding_id=? AND kind IN ('manual', '{NOT_APPLIED}', '{UNDONE}') AND run_id=?",
                        (finding_id, JOURNAL_RUN + entry)).fetchone():
            return True     # a journal entry being replayed: it is already in this copy (undone since, it stays undone)
    elif at and conn.execute("SELECT 1 FROM finding_events WHERE finding_id=? AND at=? AND kind='manual' AND to_status=? AND COALESCE(actor,'')=?",
                             (finding_id, at, status, actor or "")).fetchone():
        return True     # a journal entry being replayed: it is already in this copy
    what = _changed_by_run(conn, finding_id, r["status"], r["auto_note"]) if seen and seen != r["status"] else None
    if what:
        # The page was drawn before the run changed the item by itself. On a serverless host the dashboard's copy can be a
        # refresh behind the store, so the change passed the check there and was journaled; applied now it would undo the
        # run's Paid (and its recovery) or the hide. The item keeps its status, its history says what was pressed.
        pressed = STATUS_WORDS.get(status, status) + (f" (${recovered_cents / 100:,.2f})" if status == "resolved" and recovered_cents is not None else "")
        if entry or not conn.execute("SELECT 1 FROM finding_events WHERE finding_id=? AND at=? AND kind=? AND COALESCE(actor,'')=?",
                                     (finding_id, now, NOT_APPLIED, actor or "")).fetchone():
            conn.execute("INSERT INTO finding_events (finding_id, at, kind, from_status, to_status, amount_cents, actor, note, run_id) VALUES (?,?,?,?,?,?,?,?,?)",
                         (finding_id, now, NOT_APPLIED, r["status"], r["status"], recovered_cents if status == "resolved" else None, actor,
                          f"{pressed} pressed on a page drawn before {what}: not applied." + (f" Its note: {notes}" if notes else ""),
                          JOURNAL_RUN + entry if entry else None))
        return True
    recovered =(recovered_cents if recovered_cents is not None else r["shortfall_cents"]) if status == "resolved" else None
    # A person's status replaces whatever the automatic resolution recorded: its note no longer describes the finding, and
    # the next analysis does not close it again on the same grounds (remitwatch.detect save()). A Paid pressed at 8 PM
    # Eastern was recovered that day where the practice is (its week and year on the scoreboard), not UTC's next day.
    from .runtime import practice_date
    keep = have = None
    if change and ensure_undo_column(conn):
        # what this change's Undo puts back (undo_change): the item as it is now, and the reports the change ends
        have = _findings_cols(conn)
        keep = {"id": change, "before": _undo_values(conn, finding_id, have), "reports": _reports_ended_by(conn, finding_id, now)}
    conn.execute("""UPDATE findings SET status=?, notes=COALESCE(?, notes), status_changed_at=?, recovered_cents=?, recovered_date=?,
                    appealed_at=CASE WHEN ?='appealed' AND appealed_at IS NULL THEN ? ELSE appealed_at END, auto_note=NULL, prev_status=NULL
                    WHERE finding_id=?""",
                 (status, notes, now, recovered, practice_date(now) if status == "resolved" else None, status, now, finding_id))
    line = conn.execute("INSERT INTO finding_events (finding_id, at, kind, from_status, to_status, amount_cents, actor, note, run_id) VALUES (?,?,?,?,?,?,?,?,?)",
                        (finding_id, now, "manual", seen or r["status"], status, recovered if status == "resolved" else r["shortfall_cents"], actor, notes,
                         JOURNAL_RUN + entry if entry else None)).lastrowid
    end_reports(conn, finding_id, now)
    if keep is not None:
        keep["after"] = _undo_digest(conn, finding_id, have)
        conn.execute(f"UPDATE finding_events SET {UNDO_COLUMN}=? WHERE id=?", (json.dumps(keep, default=str), line))
    return True


def end_reports(conn: sqlite3.Connection, finding_id: str, at: str) -> None:
    """A person's status set on an item ends the report of it that was in force (remitwatch.mistakes: "Already worked or
    paid?"), whatever came first in the same second: the later decision wins and both stay on record. A report written
    after this (mistakes.apply_report calls this first) is the one in force then."""
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='item_reports'").fetchone():
        conn.execute("UPDATE item_reports SET ended_at=?, ended_how='changed' WHERE finding_id=? AND ended_at IS NULL AND reported_at <= ?",
                     (at, finding_id, at))


# ------------------------------------------------------------------------------------------------ Undo of a status change
def ensure_undo_column(conn: sqlite3.Connection) -> bool:
    """finding_events.undo, where a status change keeps what its Undo puts back: detect.ensure_schema adds it to every store
    and to the dashboard's copy, and a copy an older build made gets it here. False where the copy keeps no history."""
    have = {r[1] for r in conn.execute("PRAGMA table_info(finding_events)")}
    if not have:
        return False
    if UNDO_COLUMN not in have:
        conn.execute(f"ALTER TABLE finding_events ADD COLUMN {UNDO_COLUMN} TEXT")
    return True


def _findings_cols(conn: sqlite3.Connection) -> set[str]:
    return {r[1] for r in conn.execute("PRAGMA table_info(findings)")}


def _undo_values(conn: sqlite3.Connection, finding_id: str, have: set[str]) -> dict:
    """The fields an Undo puts back, as the item has them now (the columns this copy has)."""
    cols = [c for c in UNDO_FIELDS + UNDO_STATE if c in have]
    r = conn.execute(f"SELECT {', '.join(cols)} FROM findings WHERE finding_id=?", (finding_id,)).fetchone()
    return dict(zip(cols, tuple(r))) if r else {}


def _undo_digest(conn: sqlite3.Connection, finding_id: str, have: set[str]) -> str | None:
    """A digest of what a person's change and a run write on the item: equal before an Undo only while nothing moved it."""
    cols = [c for c in UNDO_FIELDS + UNDO_STATE + UNDO_WATCH if c in have]
    r = conn.execute(f"SELECT {', '.join(cols)} FROM findings WHERE finding_id=?", (finding_id,)).fetchone()
    if r is None:
        return None
    return hashlib.sha256(json.dumps(dict(zip(cols, tuple(r))), sort_keys=True, default=str).encode()).hexdigest()[:32]


def _reports_ended_by(conn: sqlite3.Connection, finding_id: str, at: str) -> list[str]:
    """The reports in force that a status set at `at` ends (end_reports' own rule)."""
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='item_reports'").fetchone():
        return []
    return [r[0] for r in conn.execute("SELECT report_id FROM item_reports WHERE finding_id=? AND ended_at IS NULL AND reported_at <= ?",
                                       (finding_id, at))]


def _soon_after(then: Any, now: Any) -> bool:
    """Whether `now` is within UNDO_SECONDS of `then` (both moments as the history keeps them)."""
    try:
        a, b = (datetime.fromisoformat(str(x).replace("Z", "+00:00")) for x in (then, now))
    except ValueError as exc:
        from . import runlog
        runlog.caught(exc, "actions:soon_after", level="warning")      # a moment that does not read: not soon after
        return False
    a, b = (x if x.tzinfo else x.replace(tzinfo=timezone.utc) for x in (a, b))
    return abs((b - a).total_seconds()) <= UNDO_SECONDS


def _json_dict(raw: Any) -> dict:
    try:
        v = json.loads(raw) if isinstance(raw, str) else None
    except ValueError as exc:
        from . import runlog
        runlog.caught(exc, "actions:json_dict", level="warning")      # a record that does not read: an empty one
        return {}
    return v if isinstance(v, dict) else {}


def undo_change(conn: sqlite3.Connection, finding_id: str, change: str, actor: str = "", at: str | None = None,
                entry: str | None = None, write: bool = True) -> tuple[str, str]:
    """Undo one status change, named by its id, on whichever copy of the store is at hand: (verdict, the item's id). The
    verdicts: 'undone' (put back; with write=False, it would be), 'replayed' (this journal entry is in this copy already),
    'missing' (no such item here), 'unknown' (no change by that id on the item), 'not_applied' (the change itself was kept
    out: NOT_APPLIED), 'undone_already', 'changed' (the item moved since: a later decision in its history, another
    person's, a hide, the run's Paid or reopening, a second change, or fields no longer as the change left them, as after
    an analysis), 'too_late' (more than UNDO_SECONDS after the change). Only 'undone' with write=True writes: the item's
    fields as before the change, the reports the change ended in force again, the change's line kept as UNDONE (and the
    line its status line repeats: Mark billed's 'billed' line, results.repeated_line) and a line for the Undo, from the
    status the change set to the one put back. Writes nothing that commits: the caller holds the transaction (a server's
    request) or commits after the journal (cloud.apply_actions)."""
    conn.row_factory = sqlite3.Row
    fid = heir_of(conn, finding_id)
    if not fid or not conn.execute("SELECT 1 FROM findings WHERE finding_id=?", (fid,)).fetchone():
        return "missing", fid
    if UNDO_COLUMN not in {r[1] for r in conn.execute("PRAGMA table_info(finding_events)")}:
        return "unknown", fid               # a copy that never kept what an Undo puts back
    if entry and conn.execute(f"SELECT 1 FROM finding_events WHERE finding_id=? AND kind IN ('{UNDO}', '{NOT_APPLIED}') AND run_id=?",
                              (fid, JOURNAL_RUN + entry)).fetchone():
        return "replayed", fid
    line, snap = None, {}
    for r in conn.execute(f"""SELECT id, at, kind, to_status, {UNDO_COLUMN} FROM finding_events WHERE finding_id=?
                              AND {UNDO_COLUMN} IS NOT NULL AND kind IN ('manual', '{UNDONE}') ORDER BY id DESC""", (fid,)):
        d = _json_dict(r[4])
        if change and d.get("id") == change:
            line, snap = r, d
            break
    if line is None:
        if change and conn.execute(f"SELECT 1 FROM finding_events WHERE finding_id=? AND kind='{NOT_APPLIED}' AND run_id=?",
                                   (fid, JOURNAL_RUN + change)).fetchone():
            return "not_applied", fid
        return "unknown", fid
    if line["kind"] == UNDONE:
        return "undone_already", fid
    have = _findings_cols(conn)
    if conn.execute(f"SELECT 1 FROM finding_events WHERE finding_id=? AND id > ? AND kind IN {DECIDING_KINDS} LIMIT 1",
                    (fid, line["id"])).fetchone() or _undo_digest(conn, fid, have) != snap.get("after"):
        return "changed", fid
    now = at or _now()
    if not _soon_after(line["at"], now):
        return "too_late", fid
    if not write:
        return "undone", fid
    before = snap.get("before") if isinstance(snap.get("before"), dict) else {}
    back = {c: before.get(c) for c in UNDO_FIELDS + UNDO_STATE if c in have and c in before}
    if back:
        conn.execute(f"UPDATE findings SET {', '.join(f'{c}=?' for c in back)} WHERE finding_id=?", (*back.values(), fid))
    reports = [str(x) for x in snap.get("reports") or [] if x]
    if reports and conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='item_reports'").fetchone():
        # the report the change ended is in force again (end_reports wrote exactly this end)
        conn.execute(f"""UPDATE item_reports SET ended_at=NULL, ended_how=NULL WHERE finding_id=? AND ended_how='changed' AND ended_at=?
                         AND report_id IN ({','.join('?' * len(reports))})""", (fid, line["at"], *reports))
    from .results import repeated_line
    also = [x for x in [repeated_line(conn, fid, line["id"])] if x is not None]     # read while the status line still counts
    conn.execute("UPDATE finding_events SET kind=? WHERE id=?", (UNDONE, line["id"]))
    for x in also:
        was = conn.execute("SELECT kind FROM finding_events WHERE id=?", (x,)).fetchone()[0]
        conn.execute(f"UPDATE finding_events SET kind=?, {UNDO_COLUMN}=? WHERE id=?", (UNDONE, json.dumps({"was": was, "with": change}), x))
    conn.execute(f"""INSERT INTO finding_events (finding_id, at, kind, from_status, to_status, amount_cents, actor, note, run_id, {UNDO_COLUMN})
                     VALUES (?,?,?,?,?,NULL,?,NULL,?,?)""",
                 (fid, now, UNDO, line["to_status"], back.get("status", line["to_status"]), actor, JOURNAL_RUN + entry if entry else None,
                  json.dumps({"of": change, "line": line["id"], "also": also, "restored": back, "reports": reports}, default=str)))
    return "undone", fid


# what a refused Undo's line in the item's history says (apply_status_undo), by verdict
UNDO_KEPT_OUT = {"changed": "the item changed after that change (another change, or an analysis)",
                 "too_late": "it came too long after the change"}


def apply_status_undo(conn: sqlite3.Connection, a: dict) -> bool:
    """A journal entry's Undo ('status_undo': finding_id, change, actor, at, entry), applied once by its id. Where the copy
    it is folded into shows that the item moved since the change (or the Undo came too late), the item keeps what it has:
    a line in its history says the Undo was not applied (NOT_APPLIED), and the run's log says why. False while the item
    or the change is not in this copy (the journal keeps the entry and tries it again)."""
    entry = str(a.get("entry") or "") or None
    at = str(a.get("at") or "") or None
    actor = str(a.get("actor") or "")
    verdict, fid = undo_change(conn, str(a.get("finding_id") or ""), str(a.get("change") or ""), actor, at, entry)
    if verdict in ("undone", "replayed"):
        return True
    if verdict in ("missing", "unknown"):
        return False
    from . import runlog
    # kept out on the store though the page took it: a warning; pressed twice, or a change that was itself kept out: noted
    runlog.event("journal", "undo_refused", level="warning" if verdict in UNDO_KEPT_OUT else "info", item=fid, detail={"why": verdict})
    if verdict in UNDO_KEPT_OUT:
        st = conn.execute("SELECT status FROM findings WHERE finding_id=?", (fid,)).fetchone()[0]
        conn.execute("INSERT INTO finding_events (finding_id, at, kind, from_status, to_status, amount_cents, actor, note, run_id) VALUES (?,?,?,?,?,NULL,?,?,?)",
                     (fid, at or _now(), NOT_APPLIED, st, st, actor, f"Undo pressed: not applied, {UNDO_KEPT_OUT[verdict]}.",
                      JOURNAL_RUN + entry if entry else None))
    return True


def apply_alert_ack(conn: sqlite3.Connection, alert_id: str, at: str | None = None) -> None:
    conn.execute("UPDATE alerts SET status='acknowledged', acknowledged_at=? WHERE alert_id=? AND status='new'", (at or _now(), alert_id))


def apply_skin_policy(conn: sqlite3.Connection, a: dict) -> bool:
    """The owner's switch of the skin substitute policy (remitwatch.states.SKIN_KEY): {'on': true or false, 'actor', 'at'}.
    Every change is kept with who and when, none ever dropped: which closed items the policy let go reads the switch of
    their own day (states.skin_on_at), and only the owner can add one. The newest by its own time decides, so a replay, or
    an older entry read after a newer one, changes nothing but its one line in the history. The items follow at the next
    run."""
    from .states import SKIN_KEY
    on = a.get("on")
    if not isinstance(on, bool):
        return True         # nothing a later run could do with it either
    conn.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")
    row = conn.execute("SELECT value FROM meta WHERE key=?", (SKIN_KEY,)).fetchone()
    try:
        rec = json.loads(row[0]) if row and row[0] else {}
    except ValueError as exc:
        from . import runlog
        runlog.caught(exc, "actions:skin_policy", level="warning")      # a record that does not read: this switch starts it again
        rec = {}
    hist = [h for h in (rec.get("history") if isinstance(rec, dict) else None) or [] if isinstance(h, dict)]
    entry = {"on": on, "by": str(a.get("actor") or "")[:80], "at": str(a.get("at") or _now())[:40]}
    if entry not in hist:
        hist.append(entry)
    hist = sorted(hist, key=lambda h: str(h.get("at") or ""))
    top = hist[-1]
    conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
                 (SKIN_KEY, json.dumps({"on": bool(top.get("on")), "by": top.get("by"), "at": top.get("at"), "history": hist})))
    return True


def apply(conn: sqlite3.Connection, action: dict) -> bool:
    """Apply one journal entry. Unknown kinds are ignored so an older deployment can read a newer journal."""
    kind = action.get("kind")
    if kind == "status":
        return apply_status(conn, action["finding_id"], action["status"], action.get("notes"), action.get("recovered_cents"),
                            action.get("actor") or "", action.get("at"), action.get("seen"), action.get("entry"), action.get("change"))
    if kind == "status_undo":
        # the panel's Undo of one status change (undo_change), refused where the item moved since
        return apply_status_undo(conn, action)
    if kind == "alert_ack":
        apply_alert_ack(conn, action["alert_id"], action.get("at"))
        return True
    if kind == "fax":
        apply_fax(conn, action["record"])
        return True
    if kind == "fax_new":
        apply_fax_new(conn, action["record"])
        return True
    if kind == "payer_fax":
        apply_payer_fax(conn, action)
        return True
    if kind == "payer_fax_check":
        apply_payer_fax_check(conn, action)
        return True
    if kind == "lesson":
        apply_lesson(conn, action["record"])
        return True
    if kind == "event":
        return apply_event(conn, action)
    if kind == "hide_rule":
        apply_hide_rule(conn, action)
        return True
    if kind == "ema_report_decision":
        # a person's decision on a held EMA report: 'discard' closes it, 'apply' lets the next run read it again
        # (remitwatch.ema_reports.decide; a replay of a decision already made changes nothing)
        from . import ema_reports
        res = ema_reports.decide(conn, str(action.get("file_id") or ""), str(action.get("decision") or ""),
                                 str(action.get("actor") or ""))
        return "error" not in res
    if kind == "ema_policy":
        # the owner's write-off policy for one pattern (remitwatch.ema_checks.set_policy's record, with the person's own
        # time): the newest decision for a pattern wins, so a replay, or an older entry read after a newer one, changes nothing
        from .ema_checks import POLICY_KEY
        pattern, decision = str(action.get("pattern") or "")[:200], str(action.get("decision") or "")
        if not pattern or decision not in ("accept", "pursue"):
            return True
        conn.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")
        row = conn.execute("SELECT value FROM meta WHERE key=?", (POLICY_KEY,)).fetchone()
        try:
            pol = json.loads(row[0]) if row and row[0] else {}
        except ValueError:
            pol = {}
        pol = pol if isinstance(pol, dict) else {}
        at = str(action.get("at") or _now())
        if str((pol.get(pattern) or {}).get("at") or "") > at:
            return True
        pol[pattern] = {"decision": decision, "by": str(action.get("actor") or "")[:80], "at": at}
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (POLICY_KEY, json.dumps(pol)))
        return True
    if kind == "skin_policy":
        return apply_skin_policy(conn, action)
    if kind == "report":
        # "Already worked or paid?": a person's report that the item was listed by mistake (remitwatch.mistakes)
        from . import mistakes
        return mistakes.apply_report(conn, action)
    if kind == "report_undo":
        # the report put back: the item returns to the list as it was before it (remitwatch.mistakes)
        from . import mistakes
        return mistakes.apply_undo(conn, action)
    if kind == "owner_switch":
        # one of the owner's named switches (remitwatch.settled.SWITCHES): who and when kept with every change, the newest
        # by its own time decides
        from .settled import record_switch
        return record_switch(conn, action)
    if kind == "owner_floor":
        # the owner's floor for nothing at stake (remitwatch.stakes, guard JLM): who and when kept with every change, the
        # newest by its own time decides
        from .stakes import record_floor
        return record_floor(conn, action)
    if kind == "trizetto_hold":
        # the /setup test on a serverless host: a sign-in that worked ends the hold, a refusal starts one (remitwatch.trizetto)
        from . import trizetto
        if action.get("op") == "clear":
            # only a hold older than the test that passed: a refusal after it stands. Applied once, whether or not a hold was there
            row = conn.execute("SELECT value FROM meta WHERE key=?", (trizetto.REFUSED_META,)).fetchone() if \
                conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='meta'").fetchone() else None
            try:
                held_at = json.loads(row[0]).get("at") if row else None
            except (TypeError, ValueError):
                held_at = ""
            if row and (held_at or "") <= (action.get("at") or "~"):
                trizetto.forget_refusal(conn)
            return True
        conn.execute("CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT)")
        # the kind of refusal goes with it, so Today says "refused the password" only when TriZetto refused a password
        conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
                     (trizetto.REFUSED_META, json.dumps({"who": action.get("who") or "", "at": action.get("at") or _now(),
                                                         "detail": str(action.get("detail") or "")[:300],
                                                         "kind": str(action.get("refused_kind") or "")})))
        return True
    return False
