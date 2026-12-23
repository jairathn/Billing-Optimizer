"""
Audit logs for every run, on both hosts: the run manifest, the structured event log, the decision log of automatic
changes to items, the one scrubber every writer goes through, and where the logs live and for how long.

    rl = runlog.start_run("cycle", trigger="cron", conn=store.conn, state=state)    # serverless; db_path=... on a server
    with rl.step("ingest", inputs={"files": 3}):           # wall time, memory, /tmp; an exception is logged with its
        ...                                                # stack and the step's inputs (ids only), then raised again
    rl.event("detect", "items_raised", counts={"raised": 12})
    log = rl.log                                           # in place of print for the existing code's progress lines
    except Exception as exc: runlog.caught(exc, "trizetto")   # every exception a step contains, with its stack
    print(rl.finish(conn=store.conn, out=out))             # the one line Vercel's own function log keeps

    before = runlog.snapshot_items(conn)                   # the decision log: before and after a step that changes
    ...                                                    # items (detection's save, the archive, a hide rule)
    runlog.record_decisions(conn, run_id, before)          # one row per automatic change, with its rule and evidence

Where the logs live (a sink):
  server       <the store's folder>/logs (/data/logs on AWS): events-YYYY-MM-DD.jsonl written line by line while the
               run goes (a killed run leaves its trail), runs-YYYY-MM-DD.jsonl (one manifest per line), both gzipped
               once the day is over and deleted after SERVER_KEEP_DAYS; index.json (the last runs, for the Data tab),
               open/<run_id>.json (a run in progress), repair_state.json (remitwatch.repair).
  serverless   the state folder's logs/: runs/YYYY-MM-DD/<run_id>.jsonl.gz (the manifest, then the events: one file
               per run, written when it ends), open/<run_id>.json (written at the start and at the big steps, so a
               run the platform kills is found by the next one), index.json, repair_state.json. Pruned by the run
               itself once a day after SERVERLESS_KEEP_DAYS.
  Both keep a size budget: past it the oldest files go first and the drop is logged. Vercel's own function log gets
  one line per run (run id and outcome), never detail. Logs are never in git (data/ is ignored).
The store keeps a short copy of each manifest (table run_log, for the Data tab's panel) and the decision log
(table item_decisions, read by the item drawer's "Why did this change?").

Privacy: nothing that names or identifies a patient goes into a log line, an error message, a manifest or a bundle:
no name, birth date, record number, member id, claim id, check number, note text or cell text. Every writer goes
through Scrubber (scrub, scrub_text): quoted values, dates, long numbers, ids that mix letters and digits, e-mail
addresses, phone numbers, links, file paths and file names are masked, and so are the patient names the store holds
(learn). What stays: finding ids, the store's own keys (line, claim and transaction keys made from file hashes),
payer groups, codes, counts and dollars. The decision log keeps no free text but the scrubbed basis of a state.

The clock is read in one place (utcnow; set_clock drives it in tests) and the environment in one place (_env).
"""
from __future__ import annotations

import ast
import contextlib
import contextvars
import gzip
import hashlib
import io
import json
import operator
import os
import platform
import re
import secrets
import shutil
import sqlite3
import sys
import tempfile
import time
import traceback
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Iterable

SCHEMA = 1
EVENT_KEYS = ("ts", "run_id", "step", "level", "event", "rule", "rule_version", "item", "counts", "ms", "mem_mb", "detail", "error")
MAX_EVENTS = 5000               # events kept per run; past it only errors and warnings are kept and the rest counted
MAX_ERRORS = 200                # errors kept per run (each with its stack)
MAX_INPUTS = 2000               # input files listed one by one in a manifest; past it they are counted by kind and result
STACK_FRAMES = 40
TEXT_CAP = 600                  # characters kept of one free-text value (after scrubbing)
LIST_CAP = 100                  # items kept of one list inside an event or a manifest section (a bundle keeps them all)
TRAIL_EVENTS = 20               # the last events an open marker carries, so a run the platform kills keeps its trail
SERVER_KEEP_DAYS = 180
SERVERLESS_KEEP_DAYS = 90
SERVER_BUDGET_BYTES = 512 << 20
SERVERLESS_BUDGET_BYTES = 100 << 20
INDEX_KEEP = 200                # runs in index.json
STORE_RUNS_KEEP_DAYS = 200      # run_log rows in the store
STORE_RUNS_MAX = 2000
DECISIONS_KEEP_DAYS = 400       # item_decisions rows: an appeal window and more
DECISIONS_ORPHAN_DAYS = 90      # rows of items no longer in the store
DECISIONS_MAX_ROWS = 500_000
VALUE_MIN_CENTS = 500           # a change of an item's dollars is logged from $5 or 10% (smaller drifts are not decisions)
VALUE_MIN_SHARE = 0.10
FOLLOW_UP_MIN_DAYS = 3          # a follow-up day that moves less than this is not logged on its own
CHECKPOINT_SECONDS_REMOTE = 20  # serverless: the open marker is rewritten at most this often (each write is a Dropbox call)
SERVER_STALE_SECONDS = 3 * 3600 + 600       # an open marker this old on a server was left by a killed run
SERVERLESS_STALE_SECONDS = 420              # the same on a serverless host (cloud.lock_stale_seconds)

# ----------------------------------------------------------------------------------------------------- clock, environment
_CLOCK: Any = None


def set_clock(value: Any) -> None:
    """Drive the clock in tests: a datetime (aware), a callable returning one, or None for the real clock."""
    global _CLOCK
    _CLOCK = value


def utcnow() -> datetime:
    """The one place this module reads the clock."""
    if _CLOCK is not None:
        v = _CLOCK() if callable(_CLOCK) else _CLOCK
        return v if v.tzinfo else v.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc)


def _iso(dt: datetime | None = None) -> str:
    return (dt or utcnow()).astimezone(timezone.utc).isoformat(timespec="seconds")


def _env(env: dict | None = None) -> dict:
    """The one place this module reads the environment."""
    return os.environ if env is None else env


def host_mode(env: dict | None = None) -> str:
    e = _env(env)
    mode = (e.get("REMITWATCH_MODE") or "").lower()
    if mode in ("server", "serverless"):
        return mode
    return "serverless" if e.get("VERCEL") else "server"


def new_run_id(now: datetime | None = None) -> str:
    """run-YYYYMMDDTHHMMSSZ-xxxx: the detection run's own id format, with a suffix so two runs in one second differ."""
    return (now or utcnow()).strftime("run-%Y%m%dT%H%M%SZ") + "-" + secrets.token_hex(2)


# ---------------------------------------------------------------------------------------------------------- the scrubber
_RUN_ID = r"run-\d{8}T\d{6}Z(?:-[0-9a-f]{4,8})?"
_KEY = r"[0-9a-f]{16}(?::[0-9A-Za-z]{1,12}){1,4}"
_HEX = r"(?=[0-9a-f]*[a-f])[0-9a-f]{7,64}"
_PROTECT = re.compile(rf"\b(?:{_RUN_ID}|{_KEY}|{_HEX})\b")
_ISO_TS = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?$")
_URL = re.compile(r"\bhttps?://[^\s'\"<>]+", re.I)
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
_QUOTED = re.compile(r"(['\"])(.*?)\1", re.S)
_LABELED = re.compile(r"(?i)\b(patient(?:'s)?(?:\s+name)?|name|first\s+name|last\s+name|member(?:\s+id)?|subscriber(?:\s+id)?|"
                      r"insured(?:\s+id)?|dob|date\s+of\s+birth|birth\s*date|mrn|medical\s+record(?:\s+number)?|ssn|"
                      r"policy(?:\s+number)?|account(?:\s+number)?|claim\s+(?:id|number)|check(?:\s+number)?)\s*[:=#]\s*"
                      r"([^\s,;]+(?:[ \t]+[^\s,;:=]+)?)")
_PATIENT_WORDS = re.compile(r"\b([Pp]atient(?:'s)?)\s+([A-Z][A-Za-z'\-]+(?:\s+[A-Z][A-Za-z'\-]+)?)")
_EXT = r"(?:pdf|csv|tsv|txt|xlsx|xlsm|xls|zip|gz|json|jsonl|sqlite|rmt|835|837|edi|x12|docx|doc|png|jpe?g|tiff?|html?|md|part)"
_PATH = re.compile(r"(?:[A-Za-z]:)?(?:[\w.~-]*[\\/])+[\w.~-]*")
_FILENAME = re.compile(rf"\b[\w.~-]+\.({_EXT})\b", re.I)
_MONTHS = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"
_DATES = [re.compile(r"\b\d{4}[-/.]\d{1,2}[-/.]\d{1,2}(?:[T ]\d{1,2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?"),
          re.compile(r"\b\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}\b"),
          re.compile(rf"(?i)\b{_MONTHS}\s+\d{{1,2}}(?:st|nd|rd|th)?,?\s+\d{{2,4}}\b"),
          re.compile(rf"(?i)\b\d{{1,2}}(?:st|nd|rd|th)?\s+{_MONTHS},?\s+\d{{2,4}}\b")]
_SSN = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
_PHONE = re.compile(r"(?:\+?1[\s.-]?)?\(?\b\d{3}\)?[\s.-]\d{3}[\s.-]\d{4}\b")
_GROUPED = re.compile(r"\b\d{1,3}(?:,\d{3})+(?:\.\d+)?\b")            # 1,234,567: a count or an amount, never an id
_ALNUM = re.compile(r"\b(?=[A-Za-z0-9-]*\d)(?=[A-Za-z0-9-]*[A-Za-z])[A-Za-z0-9][A-Za-z0-9-]{4,}[A-Za-z0-9]\b")
_DIGITS = re.compile(r"(?<![\w.$])\d[\d-]{3,}\d(?![\w])")
_WORD = re.compile(r"[^\W\d_](?:[^\W\d_]|['\-]){2,}")      # a word of letters in any script (a name with accents too)
_WORD2 = re.compile(r"(?<![\w'\-])[^\W\d_]{2}(?![\w'\-])")  # a word of exactly two letters (Le, Ng, Wu, Vu, Do: surnames)
_NAME_WORD = re.compile(r"[^\W\d_](?:[^\W\d_]|['\-])+")    # a word of a name as the store holds it, two letters or more
# two-letter words a store's name never adds to the names masked: English words every message starts with, and
# RemitWatch's own codes (claim adjustment groups, A/R): masking them would leave the logs unreadable
_TWO_LETTER_KEEP = frozenset("of to in is it on at by or as an be we he me my no so up us if go am ok id co pr oa pi cr ar".split())
# what stands between the words of one name: "Last, First", "First Last", and the 835's own "LAST*FIRST"
_NAME_GAPS = (" ", ", ", ",", "  ", "*")
# the same with a middle initial or a name's suffix between them ("Mark J Smith", "SMITH JR, MARK"); never a word
# of two letters ("Blue Shield Of Texas" is no name)
_NAME_GAP_RX = re.compile(r"(?: {1,2}|, ?|\*)(?:(?:[A-Z]\.?|[JS][Rr]\.?|II|IV)(?: {1,2}|, ?|\*))?")
_START = operator.methodcaller("start")
# the level words of the logs' own lines: the only words of the code's own kept beside a name the store holds
_LOG_WORDS = frozenset("error warning warn info debug critical".split())
_ALNUM_OK = frozenset({"sha256", "x86-64", "utf-16", "utf-32", "base64", "py313", "py312", "py311"})
_ID_QUOTED = re.compile(r"^(?:[a-z][a-z0-9]*(?:_[a-z0-9]+)+|[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+|[a-z_][a-z0-9_]*(?:\.[a-z_][a-z0-9_]*)+|"
                        r"%[-A-Za-z%/ :.]*|[A-Z][a-z]+(?:[A-Z][a-z]+)+(?:Error|Exception|Warning))$")
_POSSESSIVE = re.compile(r"'[sS]$")
_PLACEHOLDER = re.compile(r"\x00(\d+)\x00")
# (written with {3}: three quotes side by side in this line would pair with the wrong ones when this file's own words are read)
_TRIPLE = re.compile(r'("{3}|\'{3})(?:.|\n)*?\1')
_COMMENT = re.compile(r"#[^\n]*")
_NAME_STOP = frozenset("the and for with from this that not none null true false payer payers claim claims line lines bill "
                       "paid patient insurance medicare medicaid".split())
# Where the store keeps a person's own name beside what they did (actions.person_name, api.acting): the items' histories
# and the decisions that keep who made them. Staff names live there only; Scrubber.learn_people learns them from there.
PEOPLE_COLUMNS = (("finding_events", "actor"), ("hide_rules", "actor"), ("payer_fax", "confirmed_by"), ("payer_fax", "checked_by"),
                  ("archive_requests", "actor"), ("ema_report_files", "decided_by"), ("selfcheck_baseline", "accepted_by"),
                  ("spot_checks", "who"), ("uploads", "uploaded_by"), ("uploaded_notes", "uploaded_by"),
                  ("item_reports", "who"), ("item_reports", "undone_by"))
# meta records whose entries say who decided ({"by": ...} at any depth): the write-off policy, the owner's acceptances of
# what the self-checks found, the Results settings
PEOPLE_META = ("ema:writeoff_policy", "selfcheck:acceptances", "results:settings")
_PAREN = re.compile(r"\s*\([^)]*\)\s*$")       # "Priya (owner's password)": the note in brackets is not the name


def _bys(value: Any, depth: int = 0) -> list[str]:
    """Every "by" value in a meta record, however deep (a policy is {pattern: {decision, by, at}}, a history a list)."""
    if depth > 6:
        return []
    if isinstance(value, dict):
        out = [str(value["by"])] if isinstance(value.get("by"), str) else []
        return out + [x for v in value.values() if isinstance(v, (dict, list)) for x in _bys(v, depth + 1)]
    if isinstance(value, list):
        return [x for v in value[:500] for x in _bys(v, depth + 1)]
    return []


def _digits_in(s: str) -> int:
    return sum(ch.isdigit() for ch in s)


def ar_name(name: Any) -> tuple[str, str | None]:
    """EMA's A/R report's patient name as (last, first): "Last, First M" or "First Last"."""
    text = str(name or "")
    if "," in text:
        last, first = text.split(",", 1)
        return last, first
    words = text.split()
    return (words[-1], " ".join(words[:-1])) if len(words) > 1 else (text, None)


class Scrubber:
    """Masks what could identify a patient in free text and in structured values. One instance per process (SCRUB);
    learn() adds the patient names a store holds, so a name that reaches an error message unquoted is masked too."""

    def __init__(self) -> None:
        self.names: set[str] = set()
        self._pair_heads: set[str] = set()      # first words of the pairs in names
        # staff names of one word the code uses too (Grace, Mark, Pat, An): a one-word name has no pair to learn, so it is
        # kept as written, with its capital, and masked wherever it is written so
        self.people_exact: set[str] = set()
        self._vocab: set[str] | None = None
        self._code_words: set[str] | None = None

    # ---------------------------------------------------------------- what may stay
    def vocab(self) -> set[str]:
        """The store's own table and column names: a quoted one in an error message is kept (KeyError: 'status')."""
        if self._vocab is None:
            words: set[str] = set()
            try:
                from . import store as _store
                words |= set(re.findall(r"\b[a-z_][a-z0-9_]*\b", _store.DDL))
            except Exception as exc:        # noqa: BLE001  (a vocabulary is a convenience: without it more is masked)
                _note_internal("vocab", exc)
            self._vocab = words
        return self._vocab

    def code_words(self) -> set[str]:
        """The words of RemitWatch's own source, lowercased (its messages, its payer and code tables): a capitalized word
        that is one of them is the code's own (Medicare Advantage, Dropbox, TriZetto), not a person's name."""
        if self._code_words is None:
            words: set[str] = set()
            here = os.path.dirname(os.path.abspath(__file__))
            try:
                for fn in os.listdir(here):
                    if fn.endswith(".py"):
                        with open(os.path.join(here, fn), encoding="utf-8", errors="ignore") as fh:
                            # comments and docstrings left out: their examples ("John Smith") are not the code's words
                            src = _COMMENT.sub("", _TRIPLE.sub("", fh.read()))
                        words |= {w.lower() for w in re.findall(r"[A-Za-z]{3,}", src)}
            except OSError as exc:
                _note_internal("code_words", exc)
            self._code_words = words
        return self._code_words

    def learn(self, conn: sqlite3.Connection, limit: int = 400_000) -> int:
        """Add the names the store holds: the patients' and subscribers' (the 835's names, _learn_patients) and the staff
        names kept with what each person did (learn_people). Returns how many it knows."""
        self._learn_patients(conn, limit)
        return self.learn_people(conn)

    def _learn_patients(self, conn: sqlite3.Connection, limit: int = 400_000, strict: bool = False) -> int:
        """Add the patient and subscriber names the store holds (the 835's names, and the 837's and EMA's A/R report's,
        kept since 7 Dec 2026): words of three letters or more that
        are not RemitWatch's own words, and words of two letters (Le, Ng, Wu) but the few in _TWO_LETTER_KEEP. A name
        none of whose words that leaves (PRICE, WILL ROSE: words the code uses too) is kept as its pairs of words side
        by side ("will rose", "rose price"; a pair holds a space, a word never does). Returns how many it knows. strict
        (Ask's masker, remitwatch.name_mask): a read that fails is raised after it is noted, never taken for a store that
        holds no names (a log line masks what it can; a question must not go out unmasked)."""
        cols = ("patient_last", "patient_first", "insured_last", "insured_first", "corrected_patient_last", "corrected_patient_first")
        try:
            have = {r[1] for r in conn.execute("PRAGMA table_info(claims)")}
        except sqlite3.Error:
            if strict:
                raise
            return len(self.names)
        # one pass over each pair of columns gives both the words and the pairs (a second pass over the claims would
        # cost a second each run on the real store)
        both = [(a if a in have else "NULL", b if b in have else "NULL") for a, b in zip(cols[0::2], cols[1::2]) if a in have or b in have]
        stop = self.code_words() | _NAME_STOP
        cur = conn.cursor()
        cur.row_factory = None
        whole: list[tuple[list[str], list[str]]] = []

        def take(last: Any, first: Any) -> None:
            lw = [w.lower().strip("'-") for w in _NAME_WORD.findall(str(last))] if last is not None else []
            fw = [w.lower().strip("'-") for w in _NAME_WORD.findall(str(first))] if first is not None else []
            for w in lw + fw:
                if (len(w) >= 3 and w not in stop) or (len(w) == 2 and w.isalpha() and w not in _TWO_LETTER_KEEP):
                    self.names.add(w)
            if lw and fw:
                whole.append((lw, fw))
        try:
            for last_col, first_col in both:
                for last, first in cur.execute(f"SELECT DISTINCT {last_col}, {first_col} FROM claims WHERE {last_col} IS NOT NULL "
                                               f"OR {first_col} IS NOT NULL LIMIT {int(limit)}"):
                    take(last, first)
            # the names the 837s and EMA's A/R report keep since 7 Dec 2026 (the owner's decision: names are shown), learned
            # as the 835's are, so a claim no payer answered is masked in a log line as well as one a remittance names
            if "patient_last" in {r[1] for r in cur.execute("PRAGMA table_info(claims_837)")}:
                for last, first in cur.execute("SELECT DISTINCT patient_last, patient_first FROM claims_837 WHERE patient_last IS NOT NULL "
                                               f"OR patient_first IS NOT NULL LIMIT {int(limit)}"):
                    take(last, first)
            if "patient_name" in {r[1] for r in cur.execute("PRAGMA table_info(ema_ar)")}:
                for (name,) in cur.execute(f"SELECT DISTINCT patient_name FROM ema_ar WHERE COALESCE(patient_name, '') != '' LIMIT {int(limit)}"):
                    take(*ar_name(name))
            # the names of the bills and A/R rows the cold archive took out of the store (remitwatch.archive keeps them in
            # archive_names), so a patient whose every bill was archived is masked still
            if "last" in {r[1] for r in cur.execute("PRAGMA table_info(archive_names)")}:
                for last, first in cur.execute(f"SELECT last, first FROM archive_names LIMIT {int(limit)}"):
                    take(last or None, first or None)
        except sqlite3.Error as exc:
            _note_internal("learn", exc)
            if strict:
                raise
        for lw, fw in whole:
            for seq in (lw + fw, fw + lw):          # "LAST, FIRST" as the 835 writes it, "First Last" as people do
                for x, y in zip(seq, seq[1:]):
                    if len(x) >= 2 and len(y) >= 2 and x not in self.names and y not in self.names:
                        self.names.add(f"{x} {y}")
                        self._pair_heads.add(x)
        return len(self.names)

    def learn_people(self, conn: sqlite3.Connection, limit: int = 20_000) -> int:
        """Add the staff names the store holds beside what each person did (PEOPLE_COLUMNS: the items' histories and the
        decisions that keep who made them, and the meta records in PEOPLE_META), learned as patients' names are: a staff
        name is never logged, and should one reach a log line, a manifest or a bundle it is masked there. Cheap (a
        DISTINCT per column), so a run calls it again once the journal's changes are in. Returns how many it knows."""
        values: set[str] = set()
        cur = conn.cursor()
        cur.row_factory = None
        for table, col in PEOPLE_COLUMNS:
            try:
                if col not in {r[1] for r in cur.execute(f"PRAGMA table_info({table})")}:
                    continue
                values.update(str(v) for (v,) in cur.execute(f"SELECT DISTINCT {col} FROM {table} WHERE COALESCE({col}, '') != '' "
                                                             f"LIMIT {int(limit)}"))
            except sqlite3.Error as exc:
                _note_internal("learn_people", exc)
        for key in PEOPLE_META:
            try:
                row = cur.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
            except sqlite3.Error:
                continue
            if not row or not row[0]:
                continue
            try:
                values.update(_bys(json.loads(row[0])))
            except (TypeError, ValueError):
                continue
        self.add_people(values)
        return len(self.names)

    def add_people(self, values: Iterable[Any]) -> None:
        """Staff names as the store keeps them ("Priya", "Priya (owner's password)", "Ines (oda)"): the words of each name
        the way learn() takes a patient's (a word of the code's own is kept as a pair with its neighbour), never what the
        app writes as an actor itself (actions.APP_ACTORS) nor the note in brackets after a name."""
        from .actions import APP_ACTORS
        stop = self.code_words() | _NAME_STOP
        for v in values:
            s = _PAREN.sub("", str(v or "")).strip()
            if not s or s.lower() in APP_ACTORS or len(s) > 120:
                continue
            raw = [w.strip("'-") for w in _NAME_WORD.findall(s)]
            words = [w.lower() for w in raw]
            for w in words:
                if (len(w) >= 3 and w not in stop) or (len(w) == 2 and w.isalpha() and w not in _TWO_LETTER_KEEP):
                    self.names.add(w)
            for w, r in zip(words, raw):
                # a word of the name that is also a word of the code's own ("Grace", "Mark") or a short English word ("An")
                # is masked as written: a pair cannot hold it when the name is one word, when its other word is already
                # a name ("Grace Le", "Wu, Mark") or when it stands beside a word in lower case ("Grace van Dyke")
                if w not in self.names and len(r) >= 2 and r[:1].isupper() and (len(raw) == 1 or len(w) >= 3):
                    self.people_exact.add(r)
            for x, y in zip(words, words[1:]):
                if len(x) >= 2 and len(y) >= 2 and x not in self.names and y not in self.names:
                    self.names.add(f"{x} {y}")
                    self._pair_heads.add(x)

    def add_names(self, words: Iterable[str]) -> None:
        """Words that are names, whatever else they are (a test's planted names, a bundle's `known` words)."""
        for v in words:
            for w in _NAME_WORD.findall(str(v)):
                w = w.lower().strip("'-")
                if len(w) >= 2:
                    self.names.add(w)

    # ---------------------------------------------------------------- free text
    def text(self, value: Any, cap: int = TEXT_CAP) -> str:
        """Free text with everything that could identify a patient masked."""
        s = value if isinstance(value, str) else str(value)
        if len(s) > cap * 4:
            s = s[:cap * 4]
        kept: list[str] = []

        def protect(m: re.Match) -> str:
            kept.append(m.group(0))
            return f"\x00{len(kept) - 1}\x00"
        s = s.replace("\x00", "")
        s = _PROTECT.sub(protect, s)
        s = _URL.sub("<url>", s)
        s = _EMAIL.sub("<email>", s)
        for rx in _DATES:               # dates first: a label rule taking two words must never leave a birth year behind
            s = rx.sub("<date>", s)
        s = _QUOTED.sub(self._quoted, s)
        s = _LABELED.sub(lambda m: m.group(0)[:m.start(2) - m.start(0)] + "<redacted>", s)
        s = _PATIENT_WORDS.sub(lambda m: m.group(1) + " <name>", s)
        s = _FILENAME.sub(lambda m: "<file>." + m.group(1).lower(), s)
        s = _PATH.sub(self._path, s)
        s = _SSN.sub("<id>", s)
        s = _PHONE.sub("<phone>", s)
        s = _GROUPED.sub(protect, s)
        s = _ALNUM.sub(lambda m: "<id>" if _digits_in(m.group(0)) >= 3 and m.group(0).lower() not in _ALNUM_OK else m.group(0), s)
        s = _DIGITS.sub(lambda m: "<n>" if _digits_in(m.group(0)) >= 5 else m.group(0), s)
        s = self._names(s)
        s = _PLACEHOLDER.sub(lambda m: kept[int(m.group(1))], s)
        return s[:cap] + ("..." if len(s) > cap else "")

    def _names(self, s: str) -> str:
        """Names that reached the text unquoted: a word the store's patients carry (learn; one of two letters only when
        it is written with a capital, so "to do" stays), an ALL-CAPS word of four letters or more (an 835 name), or two
        capitalized words side by side ("Last, First" or "First Last"), unless the word is one of RemitWatch's own
        (code_words); a name the store holds made only of the code's words (its pairs: learn); and a capitalized word
        of two letters beside any of those ("NGUYEN, AN")."""
        toks = list(_WORD.finditer(s))
        names = self.names
        words2 = list(_WORD2.finditer(s)) if names else []
        exact = self.people_exact
        if exact and not words2:
            words2 = list(_WORD2.finditer(s))
        short = [m for m in words2 if not m.group(0).islower() and (m.group(0).lower() in names or m.group(0) in exact)]
        heads = self._pair_heads if names else None
        if not toks and not short and not (heads and len(words2) > 1):
            return s
        code = self.code_words()

        def known(w: str) -> bool:
            lw = w.lower().strip("'-")
            return lw in code or lw in _TWO_LETTER_KEEP      # "Denied CO-45": the group code is the code's own

        mask = [False] * len(toks)
        for i, m in enumerate(toks):
            w = m.group(0)
            bare = _POSSESSIVE.sub("", w.strip("'-"))      # a name's possessive ("Grace's", "Le's") is the name
            lw = bare.lower()
            if (names and lw in names) or (exact and bare in exact):
                mask[i] = True
            elif len(w) >= 4 and w.isupper() and not known(w):
                mask[i] = True
            if i + 1 < len(toks) and w[:1].isupper():
                n = toks[i + 1]
                nxt = n.group(0)
                if nxt[:1].isupper() and _NAME_GAP_RX.fullmatch(s, m.end(), n.start()) and not (known(w) and known(nxt)):
                    # the unknown word goes; a known one beside it goes too unless it is an ALL-CAPS word of the code's
                    # own (ERROR, EMA): "John Smith" loses both, "ERROR Smith" keeps ERROR. Beside a name the store
                    # holds only the level word stays: the 835 writes "SMITH, MARK", and MARK is a word of the code's
                    # own too
                    held = bool(names) and (lw in names or nxt.lower().strip("'-") in names)
                    for j, x in ((i, w), (i + 1, nxt)):
                        if not known(x) or not x.isupper() or (held and x.lower().strip("'-") not in _LOG_WORDS):
                            mask[j] = True
        spans = {(m.start(), m.end()) for m, hide in zip(toks, mask) if hide} | {(m.start(), m.end()) for m in short}
        if heads:
            # a name the store holds made only of words the code uses too (learn keeps its pairs): its words go where
            # they stand together with capitals ("PRICE, WILL ROSE", "Will Rose Price")
            capped = sorted((m for m in toks + words2 if m.group(0)[:1].isupper()), key=_START)
            for a, b in zip(capped, capped[1:]):
                la = a.group(0).lower().strip("'-")
                if (la in heads and _NAME_GAP_RX.fullmatch(s, a.end(), b.start())
                        and f"{la} {b.group(0).lower().strip(chr(39) + '-')}" in names):
                    spans.update(((a.start(), a.end()), (b.start(), b.end())))
        if not spans:
            return s
        # a capitalized word of two letters beside a masked name is part of it ("ZORVATHIQ, AN", "My He Quillbrandt"):
        # the English words _TWO_LETTER_KEEP keeps out of the names learned are given names and surnames too (An, My,
        # He, No, Go), so they go with the name they stand beside, and only there
        two = [(m.start(), m.end()) for m in (words2 or _WORD2.finditer(s)) if m.group(0)[:1].isupper() and (m.start(), m.end()) not in spans]
        while two:
            starts, ends = {a for a, _ in spans}, {b for _, b in spans}
            near = [(a, b) for a, b in two
                    if any((s[b:b + len(g)] == g and b + len(g) in starts) or (a >= len(g) and s[a - len(g):a] == g and a - len(g) in ends)
                           for g in _NAME_GAPS)]
            if not near:
                break
            spans.update(near)
            two = [t for t in two if t not in spans]
        out, at = [], 0
        for start, end in sorted(spans):
            if start < at:
                continue
            out.append(s[at:start])
            out.append("<name>")
            at = end
        out.append(s[at:])
        return "".join(out)

    def _quoted(self, m: re.Match) -> str:
        inner = m.group(2)
        if inner and (_ID_QUOTED.match(inner) or inner in self.vocab()) and not _digits_in(inner) >= 5:
            if not (self.names and inner.lower() in self.names):
                return m.group(0)
        return m.group(1) + "<value>" + m.group(1)

    @staticmethod
    def _path(m: re.Match) -> str:
        p = m.group(0)
        if "\x00" in p or p in ("/", "\\") or re.fullmatch(r"[\d.]+/[\d.]+", p) or re.fullmatch(r"[a-z]+/[a-z]+", p):
            return p            # a ratio, "and/or", a kept id: not a path
        return "<path>"

    # ---------------------------------------------------------------- structured values
    def value(self, v: Any, key: str | None = None, depth: int = 0, cap: int | None = LIST_CAP) -> Any:
        """A structured value made safe: dicts and lists walked (lists cut at `cap` items with a note of how many more,
        dicts at twice that; cap=None keeps them whole, as a bundle does), numbers kept, strings kept as they are only
        when their key has a strict shape and the string fits it (a timestamp, a run or finding id, a code, a version,
        a target), otherwise scrubbed as free text: a key that only names a kind of word (status, source, how) does not
        make free text safe."""
        if v is None or isinstance(v, (bool, int, float)):
            return v
        if depth > (8 if cap is not None else 40):
            return "<deep>"
        if isinstance(v, dict):
            out = {}
            for k, x in (list(v.items()) if cap is None else list(v.items())[:cap * 2]):
                sk = self.key(k)
                out[sk] = self.value(x, str(k), depth + 1, cap)
            return out
        if isinstance(v, (list, tuple, set, frozenset)):
            seq = list(v)
            out_l = [self.value(x, key, depth + 1, cap) for x in (seq if cap is None else seq[:cap])]
            if cap is not None and len(seq) > cap:
                out_l.append(f"... {len(seq) - cap} more")
            return out_l
        if isinstance(v, (bytes, bytearray)):
            return f"<{len(v)} bytes>"
        s = str(v)
        if key is not None:
            shape = KEY_SHAPES.get(key)
            if (shape is not None and shape.fullmatch(s) and not (self.names and _has_name(s, self.names))
                    and not (key in _PAYER_KEYS and _ID_LIKE.search(s))):
                return s
        return self.text(s)

    def key(self, k: Any) -> str:
        s = str(k)
        if re.fullmatch(r"[a-z_][a-z0-9_:.\-]{0,60}", s) and not (self.names and s.lower() in self.names):
            return s
        return self.text(s, cap=80)


def _has_name(s: str, names: set[str]) -> bool:
    return (any(w.lower().strip("'-") in names for w in _WORD.findall(s))
            or any(not w.islower() and w.lower() in names for w in _WORD2.findall(s)))


_TS = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?")
_PAYER = re.compile(r"[A-Za-z][A-Za-z0-9 .,&'()/+-]{0,79}")
_PAYER_KEYS = frozenset({"payer_group", "payer", "payer_kind"})
_ID_LIKE = re.compile(r"\d{4,}|\d[/.\-]\d")             # a payer's name holds no date and no long number
_FID = re.compile(r"(?=[0-9a-f]*[a-f])[0-9a-f]{8,64}")
_SHA = re.compile(r"(?:dropbox:|sha256:)?[0-9a-f]{8,64}")
# a version of the code, Python or SQLite (3.11.10, 2.11-b9ce3828): never a date, which the free-text rules would see in it
_VERSION = re.compile(r"\d{1,2}(?:\.\d{1,3}){0,3}(?:[-+][0-9A-Za-z.]{1,40})?")
# what a self-repair acts on: a feed, a step, a lock, a table, or a file's kind and content hash (never a name)
_TARGET = re.compile(r"(?:[a-z_]{1,30}:)?(?:[0-9a-f]{8,64}|[a-z_][a-z0-9_.\-]{0,60})")
KEY_SHAPES: dict[str, re.Pattern] = {}
for _k in ("ts", "at", "started", "finished", "started_at", "finished_at", "first_seen", "last_seen", "heartbeat", "created_at",
           "saved_at", "taken_at", "since", "last_change", "built", "modified", "next_at", "last_at", "first_at"):
    KEY_SHAPES[_k] = _TS
for _k in ("run_id", "previous_run", "killed_run"):
    KEY_SHAPES[_k] = re.compile(_RUN_ID)
for _k in ("finding_id", "item", "fid", "alert_id", "upload_id", "carrier", "folded_into", "old_id", "new_id", "finding_ids"):
    KEY_SHAPES[_k] = _FID
for _k in ("line_key", "claim_key", "transaction_key"):
    KEY_SHAPES[_k] = re.compile(_KEY)
for _k in ("sha256", "sha", "file_id", "content_hash", "cursor", "ledger_rev", "rev", "commit", "rules_hash", "fingerprint"):
    KEY_SHAPES[_k] = _SHA
for _k in ("code", "cpt", "procedure_code", "billed_code"):
    KEY_SHAPES[_k] = re.compile(r"[A-Z0-9]{5}")
for _k in ("carc", "rarc", "reason", "carc_group"):
    KEY_SHAPES[_k] = re.compile(r"(?:[A-Z]{2}-)?[A-Z]{0,2}\d{1,4}[A-Z]?|[A-Z]{2}")
for _k in ("rule_version", "rules_version", "detect_rules", "version", "python", "sqlite", "remitwatch"):
    KEY_SHAPES[_k] = _VERSION
KEY_SHAPES["target"] = _TARGET
# step, event, level, rule, kind, signal, status, source, how, action, type... are scrubbed as free text: what they
# really hold ("detect:no_answer", "in_progress", "rebilled to another payer") comes through unchanged, and a name,
# a date or an id that a bug puts there does not
for _k in ("payer_group", "payer", "payer_kind"):
    KEY_SHAPES[_k] = _PAYER
# a stack frame's place in the code (error_info): a file of the repository or a library, a function, file:line in function
KEY_SHAPES["file"] = re.compile(r"(?:(?:remitwatch|tests|api|scripts|site-packages)/)?[\w./-]{1,120}\.py")
KEY_SHAPES["function"] = re.compile(r"<?[A-Za-z_][\w.]{0,80}>?")
KEY_SHAPES["where"] = re.compile(r"[\w./-]{1,120}\.py:\d+ in <?[A-Za-z_][\w.]{0,80}>?")
for _k in ("month", "service_month"):
    KEY_SHAPES[_k] = re.compile(r"\d{4}-\d{2}")
# an item's own dates, once cut to their month (coarse_dates, for a bundle): a month is kept, a day is not
for _k in ("follow_up_on", "appeal_deadline", "legal_deadline", "service_date", "payment_date", "recovered_date", "ema_outcome_on"):
    KEY_SHAPES[_k] = re.compile(r"\d{4}-\d{2}")
for _k in ("newest_payment", "newest_payment_date", "last_payment", "first_payment", "as_of", "asof", "last_file_ingested", "day",
           "window_start", "window_end", "horizon", "pruned_on"):
    KEY_SHAPES[_k] = re.compile(r"\d{4}-\d{2}-\d{2}")

SCRUB = Scrubber()


def scrub_text(value: Any, cap: int = TEXT_CAP) -> str:
    return SCRUB.text(value, cap)


def scrub(value: Any, key: str | None = None, *, cap: int | None = LIST_CAP) -> Any:
    """A structured value made safe (Scrubber.value). cap=None: no list or dict is cut (a bundle's whole records)."""
    return SCRUB.value(value, key, cap=cap)


def safe_id(value: Any) -> str | None:
    """A finding id (hex) or None: what the event log's `item` field accepts."""
    s = str(value or "")
    return s if _FID.fullmatch(s) else None


def coarse_dates(value: Any, ref: date | None = None) -> Any:
    """For a bundle: exact dates of one item become their month ("2026-03"), so no claim's own date leaves the store.
    Timestamps of runs (with a time part) are kept."""
    if isinstance(value, dict):
        return {k: coarse_dates(v, ref) for k, v in value.items()}
    if isinstance(value, list):
        return [coarse_dates(v, ref) for v in value]
    if isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return value[:7]
    return value


# ------------------------------------------------------------------------------------------------------------ errors
def _rel(path: str) -> str:
    """A frame's file as a path inside the repository or a library, never a home folder's name."""
    p = "/" + (path or "").replace("\\", "/").lstrip("/")
    for marker in ("/remitwatch/", "/tests/", "/api/", "/scripts/"):
        if marker in p:
            return marker.strip("/") + "/" + p.split(marker, 1)[1]
    if "site-packages/" in p:
        return "site-packages/" + p.split("site-packages/", 1)[1]
    return os.path.basename(p)


def error_info(exc: BaseException, where: str | None = None) -> dict:
    """{type, message, stack: [{file, line, function, code}], where, causes}: everything about an exception a person needs
    to find its root cause, with the message scrubbed (a converter's message can hold a cell)."""
    frames = traceback.extract_tb(exc.__traceback__) if exc.__traceback__ else []
    stack = [{"file": _rel(f.filename), "line": f.lineno, "function": f.name, "code": scrub_text((f.line or "").strip(), 200)}
             for f in frames][-STACK_FRAMES:]
    if not where:
        own = [s for s in stack if s["file"].startswith("remitwatch/")]
        last = own[-1] if own else (stack[-1] if stack else None)
        where = f"{last['file']}:{last['line']} in {last['function']}" if last else None
    causes = []
    seen = {id(exc)}
    nxt = exc.__cause__ or exc.__context__
    while nxt is not None and len(causes) < 3 and id(nxt) not in seen:
        seen.add(id(nxt))
        tb = traceback.extract_tb(nxt.__traceback__) if nxt.__traceback__ else []
        causes.append({"type": type(nxt).__name__, "message": scrub_text(str(nxt), 300),
                       "where": f"{_rel(tb[-1].filename)}:{tb[-1].lineno} in {tb[-1].name}" if tb else None})
        nxt = nxt.__cause__ or nxt.__context__
    return {"type": type(exc).__name__, "message": scrub_text(str(exc), 500), "stack": stack, "where": where, "causes": causes}


_INTERNAL: list[dict] = []


def _note_internal(what: str, exc: BaseException) -> None:
    """The logger's own trouble: never raised into the run, never lost. Kept for the run's manifest (logging_problems)."""
    if len(_INTERNAL) < 50:
        _INTERNAL.append({"what": what, "type": type(exc).__name__, "message": scrub_text(str(exc), 200)})


# ------------------------------------------------------------------------------------------------------------- memory
def memory() -> dict:
    """{rss_mb, peak_mb}: now, and the most this run has held (remitwatch.runtime.peak_mb: since the run's start set the
    high-water mark back; Linux /proc, else getrusage)."""
    out: dict = {"rss_mb": None, "peak_mb": None}
    try:
        with open("/proc/self/status") as fh:
            for ln in fh:
                if ln.startswith("VmRSS:"):
                    out["rss_mb"] = int(ln.split()[1]) >> 10
    except (OSError, ValueError, IndexError):
        pass
    try:
        from .runtime import peak_mb
        out["peak_mb"] = peak_mb()
    except (ImportError, OSError, ValueError):
        pass
    return out


def tmp_usage(folder: str | None = None) -> dict:
    """The temporary folder's use: {used_mb, free_mb, ours_mb} (ours = RemitWatch's own scratch folder)."""
    base = folder or _env().get("REMITWATCH_TMP") or tempfile.gettempdir()
    out: dict = {}
    try:
        du = shutil.disk_usage(base)
        out["used_mb"], out["free_mb"] = du.used >> 20, du.free >> 20
    except OSError:
        pass
    ours = os.path.join(base, "remitwatch")
    total = 0
    for dp, _d, fs in os.walk(ours):
        for f in fs:
            try:
                total += os.path.getsize(os.path.join(dp, f))
            except OSError:
                pass
    out["ours_mb"] = total >> 20
    return out


# ----------------------------------------------------------------------------------------------------------- the sinks
def _gz(data: bytes) -> bytes:
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", compresslevel=6, mtime=0) as g:
        g.write(data)
    return buf.getvalue()


def _jl(obj: Any) -> str:
    return json.dumps(obj, default=str, separators=(",", ":"), ensure_ascii=False)


class DirSink:
    """The server's logs folder."""
    remote = False
    keep_days = SERVER_KEEP_DAYS
    budget = SERVER_BUDGET_BYTES

    def __init__(self, root: str):
        self.root = os.path.abspath(root)

    def _p(self, name: str) -> str:
        p = os.path.abspath(os.path.join(self.root, name))
        if not p.startswith(self.root + os.sep):
            raise ValueError("name escapes the logs folder")
        return p

    def describe(self) -> str:
        return "the logs folder beside the store"

    def append_event(self, line: str, day: str) -> None:
        os.makedirs(self.root, exist_ok=True)
        fd = os.open(self._p(f"events-{day}.jsonl"), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            os.write(fd, (line + "\n").encode("utf-8"))
        finally:
            os.close(fd)

    def write_run(self, run_id: str, day: str, manifest: dict, events: list[dict]) -> None:
        """The server writes events as they happen; at the end only the manifest is added to the day's file."""
        os.makedirs(self.root, exist_ok=True)
        fd = os.open(self._p(f"runs-{day}.jsonl"), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        try:
            os.write(fd, (_jl(manifest) + "\n").encode("utf-8"))
        finally:
            os.close(fd)

    def read_json(self, name: str) -> Any:
        try:
            with open(self._p(name), encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return None

    def write_json(self, name: str, value: Any) -> None:
        p = self._p(name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        tmp = f"{p}.{secrets.token_hex(3)}.part"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(value, fh, default=str, ensure_ascii=False)
        os.chmod(tmp, 0o600)
        os.replace(tmp, p)

    def delete(self, name: str) -> None:
        try:
            os.remove(self._p(name))
        except FileNotFoundError:
            pass

    def list(self, prefix: str = "") -> list[dict]:
        out = []
        base = self._p(prefix) if prefix else self.root
        for dp, _d, fs in os.walk(base):
            for f in fs:
                full = os.path.join(dp, f)
                try:
                    st = os.stat(full)
                except OSError:
                    continue
                out.append({"name": os.path.relpath(full, self.root).replace(os.sep, "/"), "size": st.st_size,
                            "modified": datetime.fromtimestamp(st.st_mtime, timezone.utc).isoformat(timespec="seconds")})
        return sorted(out, key=lambda m: m["name"])

    def read_lines(self, name: str) -> list[str]:
        p = self._p(name)
        try:
            if p.endswith(".gz"):
                with gzip.open(p, "rt", encoding="utf-8") as fh:
                    return fh.read().splitlines()
            with open(p, encoding="utf-8") as fh:
                return fh.read().splitlines()
        except (OSError, EOFError, gzip.BadGzipFile):
            return []

    def rotate(self, today: str) -> int:
        """Gzip the daily files of days before today. Returns how many were packed."""
        n = 0
        if not os.path.isdir(self.root):
            return 0
        for f in sorted(os.listdir(self.root)):
            m = re.fullmatch(r"(events|runs)-(\d{4}-\d{2}-\d{2})\.jsonl", f)
            if not m or m.group(2) >= today:
                continue
            src = os.path.join(self.root, f)
            dst = src + ".gz"
            with open(src, "rb") as fh:
                data = fh.read()
            if os.path.exists(dst):             # a day's file packed before and written to again: keep both parts
                with gzip.open(dst, "rb") as old:
                    data = old.read() + data
            tmp = dst + ".part"
            with open(tmp, "wb") as out:
                out.write(_gz(data))
            os.chmod(tmp, 0o600)
            os.replace(tmp, dst)
            os.remove(src)
            n += 1
        return n

    def day_of(self, name: str) -> str | None:
        m = re.search(r"(\d{4}-\d{2}-\d{2})", name)
        return m.group(1) if m else None


class StateSink:
    """The serverless state folder's logs/ (remitwatch.state: LocalState or DropboxState)."""
    remote = True
    keep_days = SERVERLESS_KEEP_DAYS
    budget = SERVERLESS_BUDGET_BYTES
    PREFIX = "logs"

    def __init__(self, state: Any):
        self.state = state

    def _n(self, name: str) -> str:
        return f"{self.PREFIX}/{name}"

    def describe(self) -> str:
        return "the logs folder in the state folder"

    def append_event(self, line: str, day: str) -> None:
        return None                 # events are kept in memory and written with the run (one file per run)

    def write_run(self, run_id: str, day: str, manifest: dict, events: list[dict]) -> None:
        body = "\n".join([_jl(manifest)] + [_jl(e) for e in events]) + "\n"
        self.state.put(self._n(f"runs/{day}/{run_id}.jsonl.gz"), _gz(body.encode("utf-8")))

    def read_json(self, name: str) -> Any:
        try:
            raw = self.state.get(self._n(name))
            return json.loads(raw) if raw else None
        except ValueError:
            return None

    def write_json(self, name: str, value: Any) -> None:
        self.state.put(self._n(name), json.dumps(value, default=str, ensure_ascii=False).encode("utf-8"))

    def delete(self, name: str) -> None:
        self.state.delete(self._n(name))

    def list(self, prefix: str = "") -> list[dict]:
        got = self.state.list(self._n(prefix) if prefix else self.PREFIX)
        cut = len(self.PREFIX) + 1
        return [dict(m, name=m["name"][cut:]) for m in got if m["name"].startswith(self.PREFIX + "/")]

    def read_lines(self, name: str) -> list[str]:
        raw = self.state.get(self._n(name))
        if not raw:
            return []
        try:
            data = gzip.decompress(raw) if name.endswith(".gz") else raw
            return data.decode("utf-8").splitlines()
        except (OSError, EOFError, UnicodeDecodeError):
            return []

    def rotate(self, today: str) -> int:
        return 0

    def day_of(self, name: str) -> str | None:
        m = re.search(r"(\d{4}-\d{2}-\d{2})", name)
        return m.group(1) if m else None


class MemorySink:
    """Nowhere: for a run with no logs folder (a test, a one-off command). Keeps what it was given in memory."""
    remote = False
    keep_days = SERVER_KEEP_DAYS
    budget = SERVER_BUDGET_BYTES

    def __init__(self) -> None:
        self.files: dict[str, Any] = {}
        self.lines: list[str] = []
        self.runs: list[tuple[dict, list]] = []

    def describe(self) -> str:
        return "memory only"

    def append_event(self, line: str, day: str) -> None:
        self.lines.append(line)

    def write_run(self, run_id: str, day: str, manifest: dict, events: list[dict]) -> None:
        self.runs.append((manifest, events))

    def read_json(self, name: str) -> Any:
        return self.files.get(name)

    def write_json(self, name: str, value: Any) -> None:
        self.files[name] = json.loads(json.dumps(value, default=str))

    def delete(self, name: str) -> None:
        self.files.pop(name, None)

    def list(self, prefix: str = "") -> list[dict]:
        return [{"name": n, "size": len(json.dumps(v))} for n, v in sorted(self.files.items()) if n.startswith(prefix)]

    def read_lines(self, name: str) -> list[str]:
        return []

    def rotate(self, today: str) -> int:
        return 0

    def day_of(self, name: str) -> str | None:
        return None


def logs_dir_for(db_path: str) -> str:
    """The server's logs folder: beside the store (/data/logs on AWS)."""
    return os.path.join(os.path.dirname(os.path.abspath(db_path)), "logs")


def sink_for(*, db_path: str | None = None, state: Any = None, logs_dir: Any = None):
    """The sink for this host: a state folder (serverless), a logs folder, or a store path's logs folder."""
    if logs_dir is not None and not isinstance(logs_dir, str):
        if isinstance(logs_dir, (DirSink, StateSink, MemorySink)):
            return logs_dir
        return StateSink(logs_dir)
    if logs_dir:
        return DirSink(logs_dir)
    if state is not None:
        return StateSink(state)
    if db_path and db_path != ":memory:":
        return DirSink(logs_dir_for(db_path))
    return MemorySink()


# ------------------------------------------------------------------------------------------------------------- the run
_CURRENT: contextvars.ContextVar = contextvars.ContextVar("remitwatch_runlog", default=None)
_ERROR_WORD = re.compile(r"\bERROR\b")                  # how the code marks a progress line about a failure
_WARN_WORD = re.compile(r"\bWARN(?:ING)?\b", re.I)
_LOGGED_FLAG = "_remitwatch_logged"                     # (run id, record number) on an exception already logged


def _shape_of(exc: BaseException) -> tuple:
    """An exception's type, message and innermost place: what tells it apart from another whose memory took its id."""
    tb = exc.__traceback__
    while tb is not None and tb.tb_next is not None:
        tb = tb.tb_next
    return (type(exc).__name__, str(exc)[:200], (tb.tb_frame.f_code.co_filename, tb.tb_lineno) if tb is not None else None)


def _trail(events: list[dict]) -> list[dict]:
    """The last events of a run, small enough for its open marker: what a run the platform kills leaves behind."""
    out = []
    for e in events[-TRAIL_EVENTS:]:
        d = e.get("detail")
        if d is not None and len(_jl(d)) > 300:
            d = {"truncated": True, "text": _jl(d)[:300]}
        err = e.get("error")
        out.append({**{k: e.get(k) for k in ("ts", "step", "level", "event", "rule", "item", "counts", "ms", "mem_mb")},
                    "detail": d, "error": {k: err.get(k) for k in ("type", "message", "where")} if isinstance(err, dict) else None})
    return out


def current() -> "RunLog | None":
    return _CURRENT.get()


class _Step:
    def __init__(self, rl: "RunLog", name: str, inputs: dict | None, contain: bool, checkpoint: bool):
        self.rl, self.name, self.inputs, self.contain, self.checkpoint = rl, name, inputs, contain, checkpoint
        self.failed: BaseException | None = None
        self.counts: dict = {}

    def __enter__(self):
        self.t0 = time.monotonic()
        self.m0 = memory()
        self.prev = self.rl._step
        self.rl._step = self.name
        if self.checkpoint:
            self.rl.checkpoint(self.name)
        self.rl.event(self.name, "step_start", detail={"inputs": self.inputs} if self.inputs else None)
        return self

    def __exit__(self, kind, exc, tb):
        ms = int((time.monotonic() - self.t0) * 1000)
        m1 = memory()
        rec = {"ms": ms, "rss_mb": m1.get("rss_mb"), "peak_mb": m1.get("peak_mb"),
               "peak_rise_mb": (m1["peak_mb"] - self.m0["peak_mb"]) if (m1.get("peak_mb") is not None and self.m0.get("peak_mb") is not None) else None}
        if self.rl.host == "serverless":
            rec["tmp"] = tmp_usage()
        if self.counts:
            rec["counts"] = scrub(self.counts)
        self.rl.manifest["steps"].append(dict(rec, step=self.name, ok=exc is None))
        self.rl._step = self.prev
        if exc is not None and isinstance(exc, Exception):
            self.failed = exc
            self.rl.error(self.name, exc, inputs=self.inputs, contained=True if self.contain else None)
            self.rl.event(self.name, "step_end", level="error", ms=ms, counts=self.counts or None)
            if self.contain:
                # contained: never raised again, its stack is in the log. Its frames (and the data they held: a
                # downloaded report, a reader's buffers) must not live on through the rest of the run in `.failed`
                exc.__traceback__ = None
            return self.contain
        self.rl.event(self.name, "step_end", ms=ms, counts=self.counts or None)
        return False


class RunLog:
    """One run's manifest and events. Made by start_run; finish() writes them."""

    def __init__(self, kind: str, *, trigger: str = "manual", host: str | None = None, run_id: str | None = None,
                 sink=None, now: datetime | None = None, env: dict | None = None):
        self.kind = kind
        self.host = host or host_mode(env)
        t = now or utcnow()
        self.run_id = run_id or new_run_id(t)
        self.started = t
        self.sink = sink if sink is not None else MemorySink()
        self.events: list[dict] = []
        self.dropped = 0
        self.errors = 0
        self.warnings = 0
        self.log_errors = 0             # progress lines the code marked ERROR (a file that failed, contained)
        self.uncontained = False
        self._step = "run"
        self._last_checkpoint = 0.0
        self._marker_step: str | None = None
        self._token = None
        self._finished: str | None = None
        # the errors logged so far, by a serial number the exception carries (never the exception itself: it holds its
        # frames, and their data, for as long as it is referenced)
        self._records: dict[int, dict] = {}
        self._fallback: dict[int, tuple] = {}
        self._serial = 0
        self._marker = False
        self._t0 = time.monotonic()
        self.manifest: dict = {
            "schema": SCHEMA, "run_id": self.run_id, "kind": kind, "host_mode": self.host, "trigger": scrub(trigger, "trigger"),
            "started_at": _iso(t), "finished_at": None, "seconds": None, "outcome": "running",
            "code": {"commit": code_commit(env, self.host), **rules_version()},
            "versions": versions(), "settings": settings_names(env), "inputs": [], "inputs_summary": {},
            "positions": {}, "outputs": {}, "steps": [], "invariants": None, "self_regulation": None, "repairs": [],
            "errors": [], "memory": {}, "sections": {},
        }

    # ---------------------------------------------------------------- events
    def event(self, step: str | None, event: str, *, level: str = "info", rule: str | None = None, rule_version: str | None = None,
              item: Any = None, counts: dict | None = None, ms: int | None = None, detail: Any = None, error: dict | None = None) -> dict:
        """One line of the event log, in the stable schema (EVENT_KEYS). Scrubbed here; nothing else writes a line."""
        ev = {"ts": _iso(), "run_id": self.run_id, "step": scrub(step or self._step, "step"), "level": level,
              "event": scrub(event, "event"), "rule": scrub(rule, "rule") if rule else None,
              "rule_version": scrub(rule_version, "rule_version") if rule_version else None, "item": safe_id(item),
              "counts": scrub(counts) if counts else None, "ms": ms, "mem_mb": memory().get("rss_mb"),
              "detail": _cap_detail(scrub(detail)) if detail is not None else None, "error": error}
        if level == "error":
            self.errors += 1
        elif level == "warning":
            self.warnings += 1
        keep = len(self.events) < MAX_EVENTS or (level in ("error", "warning") and self.errors + self.warnings <= MAX_ERRORS)
        if keep:
            self.events.append(ev)
            try:
                self.sink.append_event(_jl(ev), ev["ts"][:10])
            except Exception as exc:        # noqa: BLE001  (the logs folder full or gone: the run goes on, the trouble is kept)
                _note_internal("append_event", exc)
        else:
            self.dropped += 1
        if self._marker and getattr(self.sink, "remote", False) and time.monotonic() - self._last_checkpoint >= CHECKPOINT_SECONDS_REMOTE:
            self.checkpoint(self._step)         # a long step on a serverless host: its marker carries the newest trail
        return ev

    def log(self, *args: Any, **_kw: Any) -> None:
        """A drop-in for the existing code's `log=print`: each progress line becomes an event, scrubbed. Its level comes
        from the scrubbed line, by whole words: ERROR (how the code marks a file or step that failed) or WARN/WARNING;
        a file whose name holds "errors" is not one. On a server the line is also printed to the console's error stream
        when echo is on; on Vercel nothing is printed."""
        text = scrub_text(" ".join(str(a) for a in args))
        level = "error" if _ERROR_WORD.search(text) else ("warning" if _WARN_WORD.search(text) else "info")
        if level == "error":
            self.log_errors += 1
        self.event(None, "log", level=level, detail={"text": text})
        if self._echo is not None:
            try:
                self._echo(text)
            except Exception as exc:        # noqa: BLE001
                _note_internal("echo", exc)

    _echo: Callable | None = None

    def echo_to(self, fn: Callable | None) -> "RunLog":
        """Also hand each log line (scrubbed) to fn, e.g. a server console. Never set on Vercel."""
        self._echo = fn if self.host != "serverless" else None
        return self

    def error(self, step: str | None, exc: BaseException, *, inputs: Any = None, contained: bool | None = True,
              level: str = "error") -> dict:
        """An exception caught at a step boundary: its full stack, the step's inputs (ids only) and whether the run
        carried on (contained True: the run went on; None: raised to the caller; False: it ended the run). Kept in the
        manifest's errors too (up to MAX_ERRORS). The same exception logged again (a step logged it, then the caller's
        except block caught it) only updates the first record: the exception carries a mark naming its record, and
        the run log keeps no reference to it, so its frames go when the caller lets it go."""
        rec = self._record_of(exc)
        if rec is not None:
            if contained is not None:
                rec["contained"] = bool(contained)
            if contained is False:
                self.uncontained = True
            return {"run_id": self.run_id, "event": "error", "repeat": True}
        info = error_info(exc)
        info["contained"] = contained
        if contained is False:
            self.uncontained = True
        rec = dict(info, step=scrub(step or self._step, "step"), at=_iso(), inputs=scrub(inputs) if inputs is not None else None)
        if len(self.manifest["errors"]) < MAX_ERRORS:
            self.manifest["errors"].append(rec)
        self._remember(exc, rec)
        return self.event(step, "error", level=level, detail={"inputs": inputs} if inputs is not None else None, error=info)

    def _remember(self, exc: BaseException, rec: dict) -> None:
        if len(self._records) >= 500:
            return                      # past that, a repeat is logged twice rather than kept in memory
        self._serial += 1
        self._records[self._serial] = rec
        try:
            setattr(exc, _LOGGED_FLAG, (self.run_id, self._serial))
        except (AttributeError, TypeError):         # an exception that takes no attribute: known by its id and shape
            self._fallback[id(exc)] = (_shape_of(exc), self._serial)

    def _record_of(self, exc: BaseException) -> dict | None:
        mark = getattr(exc, _LOGGED_FLAG, None)
        if isinstance(mark, tuple) and len(mark) == 2 and mark[0] == self.run_id:
            return self._records.get(mark[1])
        fb = self._fallback.get(id(exc))
        if fb is not None and fb[0] == _shape_of(exc):
            return self._records.get(fb[1])
        return None

    def fail(self, exc: BaseException, step: str | None = None) -> dict:
        """The exception that ended the run (the cycle's own except block)."""
        return self.error(step, exc, contained=False)

    def step(self, name: str, *, inputs: dict | None = None, contain: bool = False, checkpoint: bool = True) -> _Step:
        """`with rl.step(name):` times a step (ms, memory, /tmp on serverless) and logs an exception with its stack. With
        contain=True the exception is kept from the caller (the run carries on; `.failed` holds it)."""
        return _Step(self, name, inputs, contain, checkpoint)

    # ---------------------------------------------------------------- manifest sections
    def set(self, section: str, value: Any) -> None:
        """Attach a section to the manifest: invariants and self_regulation (remitwatch.selfcheck), archive
        (remitwatch.archive), decisions (record_decisions' summary), positions, outputs, or any other named part."""
        v = scrub(value)
        if section in ("invariants", "self_regulation", "positions", "outputs"):
            self.manifest[section] = v
        else:
            self.manifest["sections"][scrub(section, "section")] = v

    def add_inputs(self, items: Iterable[dict]) -> None:
        """Input files: {sha256 (or file_id), size, kind, origin, result, rows}. Never a name or a path."""
        for it in items:
            it = {k: it.get(k) for k in ("sha256", "file_id", "size", "kind", "origin", "result", "rows", "report", "reason", "attempts")
                  if it.get(k) is not None}
            for k in ("sha256", "file_id"):
                if k in it:
                    it[k] = str(it[k]).replace("dropbox:", "")[:12]
            s = self.manifest["inputs_summary"]
            key = f"{it.get('kind') or 'file'}:{it.get('result') or 'listed'}"
            s[key] = s.get(key, 0) + 1
            if len(self.manifest["inputs"]) < MAX_INPUTS:
                self.manifest["inputs"].append(scrub(it))

    def repair(self, entry: dict) -> None:
        """A self-repair attempt (remitwatch.repair records it here as well as in its own log)."""
        if len(self.manifest["repairs"]) < MAX_ERRORS:
            self.manifest["repairs"].append(scrub(entry))
        self.event("repair", "repair_" + str(entry.get("outcome") or "attempt"), level="warning" if entry.get("outcome") in ("held", "gave_up") else "info",
                   rule=entry.get("remedy"), detail={k: entry.get(k) for k in ("remedy", "target", "attempt", "outcome", "next_step")})

    # ---------------------------------------------------------------- a run in progress
    def checkpoint(self, step: str, force: bool = False) -> None:
        """Mark how far the run got (the open marker: the step it is in, its memory, its last events), so a run killed
        by the platform is found by the next one and blamed on the step it was in. Written whenever a step starts; on
        a serverless host (each write is a Dropbox call) rewritten within one step at most every
        CHECKPOINT_SECONDS_REMOTE seconds unless forced. Never after the run finished: a marker written then would make
        the next run record a run that ended well as killed."""
        if self._finished is not None:
            return
        now = time.monotonic()
        if (getattr(self.sink, "remote", False) and not force and step == self._marker_step
                and now - self._last_checkpoint < CHECKPOINT_SECONDS_REMOTE):
            return
        self._last_checkpoint = now
        mem = memory()
        body = {"run_id": self.run_id, "kind": self.kind, "host_mode": self.host, "trigger": self.manifest["trigger"],
                "started_at": self.manifest["started_at"], "last_step": scrub(step, "step"), "last_at": _iso(),
                "pid": os.getpid(), "host": _host_tag(), "rss_mb": mem.get("rss_mb"), "peak_mb": mem.get("peak_mb"),
                "steps_done": [s["step"] for s in self.manifest["steps"]][-30:], "trail": _trail(self.events)}
        try:
            self.sink.write_json(f"open/{self.run_id}.json", body)
            self._marker = True
            self._marker_step = step
        except Exception as exc:        # noqa: BLE001
            _note_internal("checkpoint", exc)

    def outcome(self, out: dict | None = None) -> str:
        """failed: an exception ended the run (fail(), or a cycle summary with an error and no finish); safe_mode: the
        self-check held this run's closures; partial: it finished, and a step failed and was contained (a feed that did
        not answer, a file held); ok otherwise."""
        if out and out.get("skipped"):
            return "skipped"
        if self.uncontained or (out and out.get("error") and not out.get("finished")):
            return "failed"
        if self.manifest.get("sections", {}).get("safe_mode"):
            return "safe_mode"
        if self.errors or (out and out.get("error")):
            return "partial"
        return "ok"

    def finish(self, *, conn: sqlite3.Connection | None = None, out: dict | None = None, outcome: str | None = None,
               state: Any = None, now: datetime | None = None, tables: bool = False) -> str:
        """End the run: positions and outputs taken from the store when given, the manifest and events written to the
        sink, the open marker removed, the index updated, old logs pruned (once a day), and a short copy of the
        manifest kept in the store (run_log) when conn is given and writable. Returns the one line for the platform's
        own log. Safe to call twice (the second call returns the same line)."""
        if self._finished is not None:
            return self._finished
        t = now or utcnow()
        m = self.manifest
        m["finished_at"] = _iso(t)
        m["seconds"] = round(time.monotonic() - self._t0, 1)
        if out is not None:
            m["sections"]["cycle"] = _cycle_summary(out)
        m["memory"] = memory()
        if self.host == "serverless":
            m["memory"]["tmp"] = tmp_usage()
        if conn is not None:
            try:
                pos = positions(conn, state)
                before = m["positions"].get("before") if isinstance(m["positions"], dict) else None
                m["positions"] = {"before": before, "after": pos}
                m["outputs"] = dict(m.get("outputs") or {}, **outputs_summary(conn))
                if not m["inputs"]:
                    self.add_inputs(inputs_from_store(conn, m["started_at"]))
                if tables:
                    m["store"] = store_tables(conn)
            except Exception as exc:        # noqa: BLE001
                _note_internal("finish_store", exc)
        m["outcome"] = outcome or self.outcome(out)
        m["logged_errors"] = self.log_errors
        # the index first (it remembers the day logs were last pruned), then the pruning (its note is one of this run's
        # events), then the run's own file with every event, then the open marker goes
        idx = None
        try:
            idx = update_index(self.sink, summary_of(m), whole=True)
        except Exception as exc:        # noqa: BLE001
            _note_internal("index", exc)
        try:
            prune_logs(self.sink, now=t, run=self, index=idx)
        except Exception as exc:        # noqa: BLE001
            _note_internal("prune", exc)
        m["events"] = {"kept": len(self.events), "dropped": self.dropped, "errors": self.errors, "warnings": self.warnings,
                       "logged_errors": self.log_errors}
        if _INTERNAL:
            m["logging_problems"] = list(_INTERNAL)
            _INTERNAL.clear()
        day = m["started_at"][:10]
        try:
            self.sink.write_run(self.run_id, day, m, self.events)
        except Exception as exc:        # noqa: BLE001
            _note_internal("write_run", exc)
        try:
            if self._marker:
                self.sink.delete(f"open/{self.run_id}.json")
        except Exception as exc:        # noqa: BLE001
            _note_internal("open_marker", exc)
        if conn is not None:
            try:
                save_run_row(conn, m)
            except sqlite3.Error as exc:
                _note_internal("run_row", exc)
        if self._token is not None:
            try:
                _CURRENT.reset(self._token)
            except ValueError:
                _CURRENT.set(None)          # finished in another context than it started in
            self._token = None
        self._finished = one_line(m)
        return self._finished

    def save_to_store(self, conn: sqlite3.Connection) -> None:
        """Serverless: write the run's row (outcome so far) into the store before the store is saved. The final outcome
        reaches the store at the next run (sync_store_from_index)."""
        m = dict(self.manifest, outcome=self.outcome() if self.manifest["outcome"] == "running" else self.manifest["outcome"],
                 seconds=round(time.monotonic() - self._t0, 1))
        try:
            save_run_row(conn, m)
        except sqlite3.Error as exc:
            _note_internal("run_row", exc)


def _cap_detail(v: Any) -> Any:
    s = _jl(v)
    if len(s) <= 4000:
        return v
    return {"truncated": True, "text": s[:3900]}


def _cycle_summary(out: dict) -> dict:
    """A cycle's own summary (pipeline.run_cycle's or cloud.run_cloud_cycle's `out`), scrubbed and cut to its figures."""
    keep = {}
    for k, v in (out or {}).items():
        if k in ("report",):
            continue
        keep[k] = v
    return _cap_detail(scrub(keep))


def one_line(m: dict) -> str:
    """The single line for Vercel's own function log: the run id and its outcome, no detail."""
    return f"RemitWatch run {m.get('run_id')}: {m.get('outcome')} ({m.get('seconds')} s)"


def _host_tag() -> str:
    """Which machine a marker came from, as a hash (a host's name is never written)."""
    try:
        import socket
        return hashlib.sha256(socket.gethostname().encode()).hexdigest()[:8]
    except OSError:
        return ""


def start_run(kind: str = "cycle", *, trigger: str = "manual", conn: sqlite3.Connection | None = None, db_path: str | None = None,
              state: Any = None, logs_dir: Any = None, host: str | None = None, run_id: str | None = None,
              now: datetime | None = None, env: dict | None = None, learn: bool = True, make_current: bool = True) -> RunLog:
    """Begin a run's logs. The sink is the state folder's logs/ (state), a logs folder (logs_dir) or the store's logs
    folder (db_path). With conn: the scrubber learns the store's patient names, the feed positions are taken, and
    the run_log rows of earlier runs are brought up to date from the index. Runs that left an open marker and are
    gone (killed) are recorded as killed. Never raises: a logging failure must not stop a run."""
    sink = sink_for(db_path=db_path, state=state, logs_dir=logs_dir)
    rl = RunLog(kind, trigger=trigger, host=host, run_id=run_id, sink=sink, now=now, env=env)
    if make_current:
        rl._token = _CURRENT.set(rl)
    try:
        sink.rotate(rl.manifest["started_at"][:10])
    except Exception as exc:        # noqa: BLE001
        _note_internal("rotate", exc)
    if conn is not None:
        if learn:
            SCRUB.learn(conn)
        try:
            rl.manifest["positions"] = {"before": positions(conn, state)}
        except Exception as exc:        # noqa: BLE001
            _note_internal("positions", exc)
    try:
        killed = find_killed_runs(sink, now=rl.started, exclude=rl.run_id, host=rl.host)
        for k in killed:
            rl.event("run", "previous_run_killed", level="warning",
                     detail={"killed_run": k.get("run_id"), "last_step": k.get("last_step"), "last_at": k.get("last_at"),
                             "peak_mb": k.get("peak_mb")})
        if killed:
            rl.manifest["sections"]["killed_runs"] = scrub([{k: v for k, v in x.items() if k in ("run_id", "started_at", "last_step", "last_at",
                                                                                                    "peak_mb", "trigger")} for x in killed])
    except Exception as exc:        # noqa: BLE001
        _note_internal("killed_runs", exc)
    if conn is not None:
        try:
            sync_store_from_index(conn, sink)
        except Exception as exc:        # noqa: BLE001
            _note_internal("sync_index", exc)
    if not getattr(sink, "remote", False):
        rl.checkpoint("start", force=True)      # a local file: cheap. On a serverless host the first big step writes it
    rl.event("run", "run_start", detail={"kind": kind, "trigger": trigger, "host_mode": rl.host})
    return rl


def event(step: str | None, name: str, **fields: Any) -> dict | None:
    """Log to the run in progress (G, E and the hooks use this); nothing when no run is in progress."""
    rl = current()
    return rl.event(step, name, **fields) if rl is not None else None


def caught(exc: BaseException, step: str | None = None, *, inputs: Any = None, level: str = "error") -> dict | None:
    """In an except block that contains an exception: log it with its stack to the run in progress (if any). One line
    in each such block is what keeps a failure from being swallowed silently."""
    rl = current()
    if rl is None:
        return None
    return rl.error(step, exc, inputs=inputs, contained=True, level=level)


# --------------------------------------------------------------------------------------------------- manifest helpers
def code_commit(env: dict | None = None, host: str | None = None) -> str | None:
    """The commit this code was deployed from: Vercel's VERCEL_GIT_COMMIT_SHA, the server image's REMITWATCH_COMMIT."""
    e = _env(env)
    for k in (("VERCEL_GIT_COMMIT_SHA", "REMITWATCH_COMMIT") if (host or host_mode(env)) == "serverless" else ("REMITWATCH_COMMIT", "VERCEL_GIT_COMMIT_SHA")):
        sha = (e.get(k) or "").strip().lower()
        if re.fullmatch(r"[0-9a-f]{7,64}", sha):
            return sha[:12]
    return None


def rules_version() -> dict:
    try:
        from .detect import DETECT_RULES, DETECT_VERSION
        return {"detect_rules": DETECT_RULES, "rules_version": DETECT_VERSION}
    except Exception as exc:        # noqa: BLE001
        _note_internal("rules_version", exc)
        return {"detect_rules": None, "rules_version": None}


def versions() -> dict:
    try:
        from . import __version__
    except ImportError:
        __version__ = None
    return {"python": platform.python_version(), "sqlite": sqlite3.sqlite_version, "remitwatch": __version__,
            "serialize": hasattr(sqlite3.Connection, "serialize")}


SETTING_PREFIXES = ("REMITWATCH_", "TRIZETTO_", "SRFAX_", "MODMED_", "DROPBOX_", "SMTP_", "PRACTICE_", "APPEAL_", "ALERT_",
                    "REPORT_", "ANTHROPIC_", "CRON_", "VERCEL", "SITE_", "AWS_LAMBDA_FUNCTION_MEMORY_SIZE")


def settings_names(env: dict | None = None) -> list[str]:
    """The names (never the values) of the settings in force."""
    return sorted(k for k in _env(env) if k.startswith(SETTING_PREFIXES) and re.fullmatch(r"[A-Z0-9_]{2,80}", k))


def fingerprint(value: Any) -> str | None:
    if value in (None, ""):
        return None
    return hashlib.sha256(str(value).encode()).hexdigest()[:12]


def positions(conn: sqlite3.Connection | None = None, state: Any = None) -> dict:
    """The feed positions a run moves: the Dropbox cursor and the posting ledger's revision (fingerprints only)."""
    out: dict = {}
    if conn is not None:
        cur = conn.cursor()
        cur.row_factory = None
        for key, name in (("sync:cursor", "cursor"), ("ema:ledger_seq", "ledger_seq"), ("ema:ledger_rev", "ledger_rev"),
                          ("cloud:data_rev", "data_rev")):
            try:
                r = cur.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
            except sqlite3.Error:
                r = None
            if r and r[0] is not None:
                out[name] = fingerprint(r[0]) if name in ("cursor", "ledger_rev") else str(r[0])[:20]
    if state is not None:
        try:
            raw = state.get("cursor.json")
            if raw:
                out["cursor"] = fingerprint(json.loads(raw).get("cursor"))
            m = state.meta("ema_ledger.sqlite.gz")
            if m:
                out["ledger_state_rev"] = fingerprint(m.get("rev"))
        except Exception as exc:        # noqa: BLE001
            _note_internal("state_positions", exc)
    return out


def outputs_summary(conn: sqlite3.Connection) -> dict:
    """Items by state and by signal (counts and dollars), from the findings table as the run left it."""
    cur = conn.cursor()
    cur.row_factory = None
    try:
        have = {r[1] for r in cur.execute("PRAGMA table_info(findings)")}
    except sqlite3.Error:
        return {}
    if not have:
        return {}
    ws = "COALESCE(work_state,'')" if "work_state" in have else "''"
    out: dict = {"by_state": {}, "by_signal": {}}
    for st, n, cents in cur.execute(f"SELECT {ws}, COUNT(*), COALESCE(SUM(shortfall_cents),0) FROM findings WHERE COALESCE(stale,0)=0 GROUP BY 1"):
        out["by_state"][st or "none"] = {"n": n, "cents": cents}
    for sig, n in cur.execute("SELECT signal, COUNT(*) FROM findings WHERE COALESCE(stale,0)=0 GROUP BY 1 ORDER BY 2 DESC LIMIT 60"):
        out["by_signal"][sig or "none"] = n
    return out


def store_tables(conn: sqlite3.Connection, budget_s: float = 3.0) -> dict:
    """Row counts of every table (stops when budget_s is spent; the rest are named with no count)."""
    cur = conn.cursor()
    cur.row_factory = None
    names = [r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
    out: dict = {}
    t0 = time.monotonic()
    for n in names:
        if time.monotonic() - t0 > budget_s:
            out[n] = None
            continue
        try:
            out[n] = cur.execute(f'SELECT COUNT(*) FROM "{n}"').fetchone()[0]
        except sqlite3.Error:
            out[n] = None
    return out


def inputs_from_store(conn: sqlite3.Connection, since: str, limit: int = MAX_INPUTS) -> list[dict]:
    """The input files a run brought in, as the store recorded them (files read since `since`, report catalog rows
    received, applied or decided since then): hash prefix, size, kind, where it came from, result. Never a name."""
    cur = conn.cursor()
    cur.row_factory = None
    out: list[dict] = []
    try:
        for sha, size, kind, status, path in cur.execute(
                "SELECT sha256, size, kind, status, source_path FROM files WHERE ingested_at >= ? ORDER BY ingested_at LIMIT ?", (since, limit)):
            out.append({"sha256": sha, "size": size, "kind": kind, "result": status, "origin": _origin_of(path)})
    except sqlite3.Error as exc:
        _note_internal("inputs_files", exc)
    try:
        for fid, report, via, status, rows, attempts, reason in cur.execute(
                """SELECT file_id, report, via, status, rows_applied, attempts, status_reason FROM ema_report_files
                   WHERE COALESCE(received_at,'') >= ? OR COALESCE(applied_at,'') >= ? OR COALESCE(decided_at,'') >= ? LIMIT ?""",
                (since, since, since, limit)):
            out.append({"file_id": fid, "kind": "report", "report": report, "origin": via, "result": status, "rows": rows,
                        "attempts": attempts, "reason": reason})
    except sqlite3.Error:
        pass            # a store without EMA's reports
    return out


def _origin_of(path: str | None) -> str:
    p = (path or "").replace("\\", "/")
    if "/batch/" in p:
        return "dropbox"
    if "/incoming/" in p or "/uploads/" in p:
        return "upload"
    if "/trizetto" in p.lower():
        return "trizetto"
    return "folder" if p else "unknown"


# -------------------------------------------------------------------------------------------------- index and pruning
def summary_of(m: dict) -> dict:
    """A run's line in the index: what the Data tab's panel lists, and the steps that went well (a later run's
    registry reads them to clear the count of runs killed at one of those steps)."""
    errs = m.get("errors") or []
    steps_ok = list(dict.fromkeys(str(s.get("step")) for s in (m.get("steps") or []) if isinstance(s, dict) and s.get("ok") and s.get("step")))
    return {"run_id": m.get("run_id"), "kind": m.get("kind"), "host_mode": m.get("host_mode"), "trigger": m.get("trigger"),
            "started_at": m.get("started_at"), "finished_at": m.get("finished_at"), "seconds": m.get("seconds"),
            "outcome": m.get("outcome"), "errors": len(errs), "logged_errors": m.get("logged_errors") or 0,
            "repairs": len(m.get("repairs") or []), "peak_mb": (m.get("memory") or {}).get("peak_mb"),
            "first_error": {k: errs[0].get(k) for k in ("type", "where", "step")} if errs else None,
            "commit": (m.get("code") or {}).get("commit"), "rules_version": (m.get("code") or {}).get("rules_version"),
            "steps_ok": steps_ok[-40:]}


def update_index(sink, entry: dict, whole: bool = False) -> Any:
    """Add or replace a run's line in index.json (the last INDEX_KEEP runs). Returns the runs, or the whole index."""
    idx = sink.read_json("index.json") or {}
    runs = [r for r in (idx.get("runs") or []) if isinstance(r, dict) and r.get("run_id") != entry.get("run_id")]
    runs.append(entry)
    runs = sorted(runs, key=lambda r: r.get("started_at") or "")[-INDEX_KEEP:]
    idx["runs"] = runs
    idx["schema"] = SCHEMA
    sink.write_json("index.json", idx)
    return idx if whole else runs


def read_index(sink) -> list[dict]:
    idx = sink.read_json("index.json") or {}
    return [r for r in (idx.get("runs") or []) if isinstance(r, dict)]


def find_killed_runs(sink, *, now: datetime | None = None, exclude: str | None = None, host: str = "server") -> list[dict]:
    """Open markers of runs that are gone: on a server, a marker whose process is not running here or that is older
    than SERVER_STALE_SECONDS; on a serverless host, one older than SERVERLESS_STALE_SECONDS. Each is recorded in the
    index as killed, given a record of its own (_write_killed_record: the step it was in, its memory, its last events)
    and its marker removed."""
    t = now or utcnow()
    out = []
    for meta in sink.list("open"):
        name = meta.get("name") or ""
        if not name.endswith(".json"):
            continue
        body = sink.read_json(name)
        if not isinstance(body, dict) or body.get("run_id") == exclude:
            continue
        try:
            last = datetime.fromisoformat(str(body.get("last_at") or body.get("started_at")).replace("Z", "+00:00"))
            age = (t - last).total_seconds()
        except (TypeError, ValueError):
            age = 1e9
        if host == "serverless" or body.get("host_mode") == "serverless":
            gone = age > SERVERLESS_STALE_SECONDS
        else:
            same_host = body.get("host") == _host_tag()
            gone = age > SERVER_STALE_SECONDS or (same_host and not _pid_alive(body.get("pid")))
        if not gone:
            continue
        out.append(_record_killed(sink, name, body))
    return out


def _record_killed(sink, name: str, body: dict) -> dict:
    """A run that is gone, from its open marker: in the index as killed, with a record of its own; its marker removed."""
    entry = {"run_id": body.get("run_id"), "kind": body.get("kind"), "host_mode": body.get("host_mode"),
             "trigger": body.get("trigger"), "started_at": body.get("started_at"), "finished_at": None,
             "outcome": "killed", "last_step": body.get("last_step"), "last_at": body.get("last_at"),
             "peak_mb": body.get("peak_mb"), "errors": 0, "repairs": 0}
    update_index(sink, entry)
    _write_killed_record(sink, body)
    sink.delete(name)
    return entry


FINISHED = ("ok", "partial", "safe_mode")       # outcomes of a run that went past every step it had to


def killed_since(sink, last: dict | None, found: Iterable[dict] | None = None) -> list[dict]:
    """The runs that were killed since the last cycle that finished (`last`: its summary, with its run id and its start; None
    when none ever did), oldest first, whoever found them. On a server the web process is mostly first (note_child_exit, as
    soon as its child ends), and it takes the open marker away: the index has every one of them. `found`: what the run
    that starts now found itself, which counts when the index cannot be read too. Never a cycle that finished, nor one the
    server ended because it stopped (`stopped_by`): nothing ran short there. A store made anew beside the old logs, or put
    back from a backup, remembers no newer cycle: the ones the index saw finish count as well, or kills of months ago would.
    A run that stopped at once (no store in its folder) is listed as partial too: it passed no step, and ends nothing."""
    since, done = str((last or {}).get("started") or ""), (last or {}).get("run_id")
    runs = {k.get("run_id"): k for k in found or ()}
    try:
        index = read_index(sink)
        runs.update((r.get("run_id"), r) for r in index if r.get("outcome") == "killed")
        since = max([since, *(str(r.get("started_at") or "") for r in index if r.get("outcome") in FINISHED and r.get("steps_ok"))])
    except Exception as exc:        # noqa: BLE001
        _note_internal("killed_since", exc)
    return sorted((r for rid, r in runs.items() if (rid is None or rid != done) and not r.get("stopped_by")
                   and str(r.get("started_at") or "") >= since), key=lambda r: str(r.get("started_at") or ""))


TAKEOVER_MATCH_SECONDS = 120        # a run's marker starts this soon after it took its lock (the lock names no run id)


def started_near(started_at: Any, took: datetime) -> bool:
    """Whether a run that started at `started_at` is the one that took a lock at `took` (an older build's lock names no run)."""
    try:
        t = datetime.fromisoformat(str(started_at).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return False
    t = t if t.tzinfo else t.replace(tzinfo=timezone.utc)
    return -5 <= (t - took).total_seconds() <= TAKEOVER_MATCH_SECONDS


def claim_killed(sink, *, run_id: str | None = None, started: str | None = None, exclude: str | None = None) -> dict | None:
    """The open marker of the run whose lock a later run took over (the platform stopped it), recorded as killed now, as
    find_killed_runs does (the index, its record, the marker removed), so no later run counts the same run again. Found by
    its run id, or, for a lock that names none, as the marker of a run that started as the lock was taken (`started`).
    None when no such marker is open."""
    took = None
    if not run_id:
        try:
            took = datetime.fromisoformat(str(started).replace("Z", "+00:00"))
            took = took if took.tzinfo else took.replace(tzinfo=timezone.utc)
        except (TypeError, ValueError):
            return None
    for meta in sink.list("open"):
        name = meta.get("name") or ""
        if not name.endswith(".json"):
            continue
        body = sink.read_json(name)
        if not isinstance(body, dict) or not body.get("run_id") or body.get("run_id") == exclude:
            continue
        if (body.get("run_id") == run_id) if run_id else started_near(body.get("started_at"), took):
            return _record_killed(sink, name, body)
    return None


def _write_killed_record(sink, body: dict) -> None:
    """The record of a run the platform stopped, written by the run that found its marker: a manifest (outcome killed,
    the steps it finished, the step it was in, its memory) and its last events, so the panel and the bundle show
    where it was. On a server its events are already in the day's events file; only the manifest is added."""
    rid = str(body.get("run_id") or "")
    if not re.fullmatch(_RUN_ID, rid):
        return
    steps = [{"step": s, "ok": True} for s in (body.get("steps_done") or []) if isinstance(s, str)]
    if body.get("last_step"):
        steps.append({"step": body.get("last_step"), "ok": False, "killed": True})
    m = {"schema": SCHEMA, "run_id": rid, "kind": body.get("kind"), "host_mode": body.get("host_mode"), "trigger": body.get("trigger"),
         "started_at": body.get("started_at"), "finished_at": None, "seconds": None, "outcome": "killed",
         "last_step": body.get("last_step"), "last_at": body.get("last_at"),
         "memory": {"rss_mb": body.get("rss_mb"), "peak_mb": body.get("peak_mb")}, "steps": steps, "inputs": [], "errors": [],
         "repairs": [], "sections": {},
         "note": "The platform stopped this run before it finished (memory or time). The next run wrote this record from the "
                 "run's last marker: the step it was in, its memory then, and its last events."}
    events = [dict(e, run_id=rid) for e in (body.get("trail") or []) if isinstance(e, dict)]
    try:
        sink.write_run(rid, str(body.get("started_at") or _iso())[:10], scrub(m, cap=None), scrub(events, cap=None))
    except Exception as exc:        # noqa: BLE001  (the index already says the run was killed)
        _note_internal("killed_record", exc)


def _pid_alive(pid: Any) -> bool:
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid == os.getpid():
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as fh:
            return b"remitwatch" in fh.read()
    except OSError:
        return True


def prune_logs(sink, *, now: datetime | None = None, run: RunLog | None = None, force: bool = False, index: dict | None = None) -> dict:
    """Delete log files older than the sink's keep_days, then the oldest until the folder fits its budget. Once a day
    (index.json remembers the day) unless forced. The drop is logged to the run. `index`: index.json as the caller
    just wrote it (saves reading it again from Dropbox)."""
    t = now or utcnow()
    today = t.date().isoformat()
    idx = index if index is not None else (sink.read_json("index.json") or {})
    if not force and idx.get("pruned_on") == today:
        return {"skipped": True}
    files = [m for m in sink.list("") if (m.get("name") or "").startswith(("events-", "runs-", "runs/"))]
    cutoff = (t.date() - timedelta(days=sink.keep_days)).isoformat()
    gone: list[str] = []
    for m in files:
        d = sink.day_of(m["name"])
        if d and d < cutoff:
            gone.append(m["name"])
    left = [m for m in files if m["name"] not in set(gone)]
    total = sum(int(m.get("size") or 0) for m in left)
    over: list[str] = []
    if total > sink.budget:
        for m in sorted(left, key=lambda m: (sink.day_of(m["name"]) or "", m["name"])):
            if total <= sink.budget:
                break
            if sink.day_of(m["name"]) == today:
                break           # never today's own file
            over.append(m["name"])
            total -= int(m.get("size") or 0)
    names = gone + over
    _delete_many(sink, names)
    idx = sink.read_json("index.json") or {}
    idx["pruned_on"] = today
    sink.write_json("index.json", idx)
    res = {"old": len(gone), "over_budget": len(over), "bytes_left": total}
    if names and run is not None:
        run.event("logs", "logs_pruned", level="warning" if over else "info", counts=res)
    return res


def _delete_many(sink, names: list[str]) -> None:
    if not names:
        return
    st = getattr(sink, "state", None)
    if st is not None and hasattr(st, "delete_many"):
        st.delete_many([f"{StateSink.PREFIX}/{n}" for n in names])
        return
    for n in names:
        sink.delete(n)


def read_run(sink, run_id: str) -> tuple[dict | None, list[dict]]:
    """A run's manifest and events from the sink (a server's daily files or a serverless run file)."""
    day = run_id[4:8] + "-" + run_id[8:10] + "-" + run_id[10:12] if re.match(r"run-\d{8}", run_id or "") else None
    manifest, events = None, []
    if isinstance(sink, StateSink):
        names = [m["name"] for m in sink.list("runs") if m["name"].endswith(f"/{run_id}.jsonl.gz")]
        for n in names[:1]:
            lines = sink.read_lines(n)
            if lines:
                manifest = _obj(lines[0])
                events = [e for e in (_obj(x) for x in lines[1:]) if e]
        return manifest, events
    days = [day] if day else []
    if day:
        nxt = (date.fromisoformat(day) + timedelta(days=1)).isoformat()
        days.append(nxt)            # a run that went past midnight writes its manifest on the next day's file
    for d in days:
        for suffix in (".jsonl", ".jsonl.gz"):
            for ln in sink.read_lines(f"runs-{d}{suffix}"):
                m = _obj(ln)
                if m and m.get("run_id") == run_id:
                    manifest = m
            for ln in sink.read_lines(f"events-{d}{suffix}"):
                if f'"run_id":"{run_id}"' in ln:
                    e = _obj(ln)
                    if e and e.get("run_id") == run_id:
                        events.append(e)
    return manifest, events


def _loads(s: str) -> Any:
    try:
        return json.loads(s)
    except ValueError:
        return None


def _obj(s: str) -> dict | None:
    """A log line that is a JSON object, else None: a damaged line (a number, a string, half an object) is skipped,
    never a reason for a reader or a bundle to stop."""
    v = _loads(s)
    return v if isinstance(v, dict) else None


# ---------------------------------------------------------------------------------------------------- the store tables
RUN_LOG_DDL = """
CREATE TABLE IF NOT EXISTS run_log (run_id TEXT PRIMARY KEY, kind TEXT, started_at TEXT, finished_at TEXT, host_mode TEXT,
  trigger TEXT, outcome TEXT, seconds REAL, peak_mb INTEGER, errors INTEGER, warnings INTEGER, repairs INTEGER,
  commit_sha TEXT, rules_version TEXT, summary TEXT);
CREATE INDEX IF NOT EXISTS ix_run_log_started ON run_log(started_at);
"""
DECISIONS_DDL = """
CREATE TABLE IF NOT EXISTS item_decisions (id INTEGER PRIMARY KEY AUTOINCREMENT, finding_id TEXT, at TEXT, run_id TEXT,
  step TEXT, kind TEXT, rule TEXT, rule_version TEXT, change TEXT, evidence TEXT);
CREATE INDEX IF NOT EXISTS ix_idec_finding ON item_decisions(finding_id);
CREATE INDEX IF NOT EXISTS ix_idec_run ON item_decisions(run_id);
"""


def ensure_schema(conn: sqlite3.Connection) -> None:
    """run_log and item_decisions (the dashboard's copy makes them too, empty)."""
    conn.executescript(RUN_LOG_DDL + DECISIONS_DDL)


def save_run_row(conn: sqlite3.Connection, m: dict) -> None:
    ensure_schema(conn)
    small = {k: m.get(k) for k in ("run_id", "kind", "host_mode", "trigger", "started_at", "finished_at", "seconds", "outcome",
                                    "code", "versions", "positions", "outputs", "steps", "invariants", "self_regulation",
                                    "inputs_summary", "events", "memory")}
    small["errors"] = [{k: e.get(k) for k in ("type", "message", "where", "step", "contained")} for e in (m.get("errors") or [])[:20]]
    small["repairs"] = (m.get("repairs") or [])[:20]
    small["sections"] = {k: v for k, v in (m.get("sections") or {}).items() if k in ("decisions", "archive", "safe_mode", "killed_runs", "cycle")}
    text = _jl(small)
    if len(text) > 32000:
        small.pop("steps", None)
        small["sections"] = {k: v for k, v in small["sections"].items() if k != "cycle"}
        text = _jl(small)[:32000]
    conn.execute("""INSERT OR REPLACE INTO run_log (run_id, kind, started_at, finished_at, host_mode, trigger, outcome, seconds,
                    peak_mb, errors, warnings, repairs, commit_sha, rules_version, summary) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                 (m.get("run_id"), m.get("kind"), m.get("started_at"), m.get("finished_at"), m.get("host_mode"), m.get("trigger"),
                  m.get("outcome"), m.get("seconds"), (m.get("memory") or {}).get("peak_mb"), len(m.get("errors") or []),
                  (m.get("events") or {}).get("warnings"), len(m.get("repairs") or []), (m.get("code") or {}).get("commit"),
                  (m.get("code") or {}).get("rules_version"), text))
    conn.commit()


def sync_store_from_index(conn: sqlite3.Connection, sink) -> int:
    """Bring the store's run_log in line with the sink's index (a serverless run's final outcome, a killed run)."""
    runs = read_index(sink)
    if not runs:
        return 0
    ensure_schema(conn)
    cur = conn.cursor()
    cur.row_factory = None
    have = dict(cur.execute("SELECT run_id, outcome FROM run_log WHERE started_at >= ?", (min(r.get("started_at") or "" for r in runs),)).fetchall())
    n = 0
    for r in runs[-50:]:
        rid = r.get("run_id")
        if not rid or have.get(rid) == r.get("outcome"):
            continue
        if rid in have:
            conn.execute("UPDATE run_log SET outcome=?, finished_at=COALESCE(?, finished_at), seconds=COALESCE(?, seconds) WHERE run_id=?",
                         (r.get("outcome"), r.get("finished_at"), r.get("seconds"), rid))
        else:
            conn.execute("""INSERT OR IGNORE INTO run_log (run_id, kind, started_at, finished_at, host_mode, trigger, outcome, seconds,
                            peak_mb, errors, repairs, summary) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                         (rid, r.get("kind"), r.get("started_at"), r.get("finished_at"), r.get("host_mode"), r.get("trigger"),
                          r.get("outcome"), r.get("seconds"), r.get("peak_mb"), r.get("errors"), r.get("repairs"), _jl(r)))
        n += 1
    if n:
        conn.commit()
    return n


def prune_store(conn: sqlite3.Connection, *, now: datetime | None = None) -> dict:
    """Keep run_log to STORE_RUNS_KEEP_DAYS (at most STORE_RUNS_MAX rows) and item_decisions to DECISIONS_KEEP_DAYS,
    the rows of items no longer in the store to DECISIONS_ORPHAN_DAYS, and at most DECISIONS_MAX_ROWS rows."""
    ensure_schema(conn)
    t = now or utcnow()
    out = {}
    cut_runs = _iso(t - timedelta(days=STORE_RUNS_KEEP_DAYS))
    c = conn.execute("DELETE FROM run_log WHERE started_at < ?", (cut_runs,))
    out["run_log"] = c.rowcount
    conn.execute(f"DELETE FROM run_log WHERE run_id NOT IN (SELECT run_id FROM run_log ORDER BY started_at DESC LIMIT {STORE_RUNS_MAX})")
    c = conn.execute("DELETE FROM item_decisions WHERE at < ?", (_iso(t - timedelta(days=DECISIONS_KEEP_DAYS)),))
    out["old"] = c.rowcount
    has_findings = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='findings'").fetchone()
    if has_findings:
        c = conn.execute("DELETE FROM item_decisions WHERE at < ? AND finding_id NOT IN (SELECT finding_id FROM findings)",
                         (_iso(t - timedelta(days=DECISIONS_ORPHAN_DAYS)),))
        out["orphans"] = c.rowcount
    n = conn.execute("SELECT COUNT(*) FROM item_decisions").fetchone()[0]
    if n > DECISIONS_MAX_ROWS:
        conn.execute(f"DELETE FROM item_decisions WHERE id IN (SELECT id FROM item_decisions ORDER BY id LIMIT {n - DECISIONS_MAX_ROWS})")
        out["over"] = n - DECISIONS_MAX_ROWS
    conn.commit()
    return out


# --------------------------------------------------------------------------------------------------------- decision log
# fields compared between two snapshots of the findings table, and fields carried along to explain a change
TRACKED = ("status", "work_state", "follow_up_on", "appeal_deadline", "legal_deadline", "signal", "stale", "shortfall_cents",
           "expected_cents", "expected_value_cents", "recovery_rate", "ema_outcome")
CARRIED = ("line_key", "claim_key", "category", "payer_group")
# (a person's status change they undid, actions.UNDONE, and the Undo's own line, actions.UNDO, are a person's too: an Undo
# after the run's 'before' puts the item back to what it was before the person's change, never the run's doing)
_PERSON_KINDS = ("manual", "unhidden", "undone", "undo")
KIND_ORDER = ("closed", "reopened", "hidden", "raised", "signal_changed", "folded", "gone", "state", "outcome", "deadline",
              "value", "follow_up", "stale", "status")


class Snapshot:
    """The tracked fields of every item at one moment (finding id -> tuple), with when it was taken, when the previous
    detection run ended, and the newest history line (finding_events id) written by then: a person's action written
    after it is theirs, not an automatic change; one written before it is already in the snapshot."""
    __slots__ = ("taken_at", "prev_run_at", "cols", "rows", "max_event")

    def __init__(self, taken_at: str, prev_run_at: str | None, cols: tuple, rows: dict, max_event: int | None = None):
        self.taken_at, self.prev_run_at, self.cols, self.rows = taken_at, prev_run_at, cols, rows
        self.max_event = max_event

    def __len__(self) -> int:
        return len(self.rows)

    def get(self, fid: str, col: str) -> Any:
        r = self.rows.get(fid)
        if r is None or col not in self.cols:
            return None
        return r[self.cols.index(col)]


def snapshot_items(conn: sqlite3.Connection, *, now: datetime | None = None) -> Snapshot:
    """Take the tracked fields of every item (a few MB for tens of thousands of items)."""
    cur = conn.cursor()
    cur.row_factory = None
    taken = _iso(now)
    try:
        have = {r[1] for r in cur.execute("PRAGMA table_info(findings)")}
    except sqlite3.Error:
        have = set()
    prev = None
    try:
        r = cur.execute("SELECT MAX(finished_at) FROM detection_runs").fetchone()
        prev = r[0] if r else None
    except sqlite3.Error:
        pass
    # the newest history line at this moment (finding_events ids only grow): no history yet is 0, so a person's line
    # written after this snapshot is told from one already in it by its id, never by a time stored to the second
    try:
        r = cur.execute("SELECT MAX(id) FROM finding_events").fetchone()
        max_event = int(r[0] or 0) if r else 0
    except sqlite3.Error:
        max_event = 0
    if "finding_id" not in have:
        return Snapshot(taken, prev, (), {}, max_event)
    cols = tuple(c for c in TRACKED + CARRIED if c in have) + ("auto",)
    auto = "(auto_note IS NOT NULL AND auto_note <> '')" if "auto_note" in have else "0"
    sql = f"SELECT finding_id, {', '.join(c for c in cols if c != 'auto')}, {auto} FROM findings"
    rows: dict = {}
    intern = sys.intern
    for r in cur.execute(sql):
        rows[r[0]] = tuple(intern(x) if isinstance(x, str) and len(x) <= 40 else x for x in r[1:])
    return Snapshot(taken, prev, cols, rows, max_event)


def _days(a: Any, b: Any) -> int | None:
    try:
        return (date.fromisoformat(str(b)[:10]) - date.fromisoformat(str(a)[:10])).days
    except (TypeError, ValueError):
        return None


def _value_moved(a: Any, b: Any) -> bool:
    if a == b:
        return False
    if a is None or b is None:
        return True
    try:
        d = abs(float(b) - float(a))
    except (TypeError, ValueError):
        return True
    return d >= VALUE_MIN_CENTS or (d >= 100 and d >= VALUE_MIN_SHARE * abs(float(a)))


def _diff(b: dict, a: dict) -> dict:
    """The tracked fields that changed, by the rules of what counts as a decision."""
    ch: dict = {}
    for col in ("status", "work_state", "signal", "ema_outcome", "appeal_deadline", "legal_deadline"):
        if col in a and b.get(col) != a.get(col):
            ch[col] = [b.get(col), a.get(col)]
    if "stale" in a and bool(b.get("stale")) != bool(a.get("stale")):
        ch["stale"] = [b.get("stale") or 0, a.get("stale") or 0]
    if "follow_up_on" in a and b.get("follow_up_on") != a.get("follow_up_on"):
        d = _days(b.get("follow_up_on"), a.get("follow_up_on"))
        if d is None or abs(d) >= FOLLOW_UP_MIN_DAYS or "work_state" in ch:
            ch["follow_up_on"] = [b.get("follow_up_on"), a.get("follow_up_on")]
    for col in ("shortfall_cents", "expected_cents", "expected_value_cents"):
        if col in a and _value_moved(b.get(col), a.get(col)):
            ch[col] = [b.get(col), a.get(col)]
    if "expected_value_cents" in ch and "recovery_rate" in a:
        ch["recovery_rate"] = [b.get("recovery_rate"), a.get("recovery_rate")]
    if b.get("auto") != a.get("auto") and ("status" in ch):
        ch["closed_automatically"] = [bool(b.get("auto")), bool(a.get("auto"))]
    return ch


def _kind_of(ch: dict, b: dict, a: dict) -> str:
    st = ch.get("status")
    if st and st[1] == "resolved" and a.get("auto"):
        return "closed"
    if st and st[0] == "resolved" and st[1] != "resolved" and b.get("auto"):
        return "reopened"
    if st and st[1] == "dismissed":
        return "hidden"
    for k, kind in (("signal", "signal_changed"), ("work_state", "state"), ("ema_outcome", "outcome"), ("appeal_deadline", "deadline"),
                    ("legal_deadline", "deadline"), ("shortfall_cents", "value"), ("expected_cents", "value"),
                    ("expected_value_cents", "value"), ("follow_up_on", "follow_up"), ("stale", "stale")):
        if k in ch:
            return kind
    return "status"


_DATE_FIELDS = ("follow_up_on", "appeal_deadline", "legal_deadline", "recovered_date", "ema_outcome_on")
_ISO_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")


def _safe_change(change: dict) -> dict:
    """A decision's {field: [before, after]}: the item's own values are kept (it lives in the store, beside the item:
    dates of its deadlines included; a bundle cuts them to months), anything else is scrubbed."""
    out = {}
    for field, pair in (change or {}).items():
        f = SCRUB.key(field)
        vals = pair if isinstance(pair, (list, tuple)) else [pair]
        kept = []
        for v in vals:
            if v is None or isinstance(v, (bool, int, float)):
                kept.append(v)
            elif field in _DATE_FIELDS and isinstance(v, str) and _ISO_DAY.fullmatch(v[:10]) and len(v) <= 25:
                kept.append(v)
            else:
                kept.append(scrub(v, field))
        out[f] = kept
    return out


def _slug(s: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(s or "").lower()).strip("_")[:40] or "unknown"


def _details(conn: sqlite3.Connection, ids: list[str]) -> dict[str, dict]:
    """evidence, state_basis and deadline_basis of the items named (500 at a time)."""
    cur = conn.cursor()
    cur.row_factory = None
    have = {r[1] for r in cur.execute("PRAGMA table_info(findings)")}
    cols = [c for c in ("evidence", "state_basis", "deadline_basis", "recovery_basis") if c in have]
    if not cols:
        return {}
    out: dict = {}
    for i in range(0, len(ids), 500):
        part = ids[i:i + 500]
        q = f"SELECT finding_id, {', '.join(cols)} FROM findings WHERE finding_id IN ({','.join('?' * len(part))})"
        for r in cur.execute(q, part):
            out[r[0]] = dict(zip(cols, r[1:]))
    return out


def _ev_json(raw: Any) -> dict:
    if isinstance(raw, dict):
        return raw
    try:
        v = json.loads(raw) if raw else {}
        return v if isinstance(v, dict) else {}
    except (TypeError, ValueError):
        return {}


def _evidence_refs(row: dict, det: dict, ev: dict, change: dict | None = None, kind: str | None = None) -> list[dict]:
    """The evidence a decision rests on, as row keys and rule names only (no claim id, check number or free text but
    the scrubbed basis). A basis comes with the change it explains: the state's with a state, a closure or a raise; the
    deadline's with a moved deadline or a raise; the recovery rate's with a moved expected value or a raise."""
    change = change or {}
    out: list[dict] = []
    if row.get("line_key") or row.get("claim_key"):
        out.append({"source": "item", "line_key": row.get("line_key"), "claim_key": row.get("claim_key")})
    ar = ev.get("archive_rule")
    if isinstance(ar, dict):
        proof = []
        for p in (ar.get("proof") or [])[:5]:
            if isinstance(p, dict):
                proof.append({k: p.get(k) for k in ("source", "kind", "line_key", "claim_key", "amount_cents", "decisive") if p.get(k) is not None})
        out.append({"source": "archive_rules", "rule": ar.get("rule"), "action": ar.get("action") or ar.get("reclass"),
                    "strength": ar.get("strength"), "rows": proof})
    pl = ev.get("paid_later")
    if isinstance(pl, dict):
        out.append({"source": "paid_later", "how": pl.get("how"), "amount_cents": pl.get("paid_cents"),
                    "claim_status": pl.get("claim_status"), "from": pl.get("source"), "payer": pl.get("payer")})
    folded = ev.get("folded")
    if isinstance(folded, list) and folded:
        out.append({"source": "folded", "items": [x.get("finding_id") for x in folded if isinstance(x, dict)][:20]})
    wanted = {"state_basis": "work_state" in change or kind in ("closed", "reopened", "raised", "hidden", "state", "signal_changed"),
              "deadline_basis": "appeal_deadline" in change or "legal_deadline" in change or kind == "raised",
              "recovery_basis": "expected_value_cents" in change or kind == "raised"}
    for k, src in (("state_basis", "states"), ("deadline_basis", "deadline"), ("recovery_basis", "recovery")):
        if det.get(k) and wanted[k]:
            out.append({"source": src, "basis": scrub_text(det[k], 300)})
    return scrub(out)


def _closed_rule(ev: dict, row: dict) -> str:
    ar = ev.get("archive_rule")
    if isinstance(ar, dict) and ar.get("rule"):
        return f"archive_rules:{_slug(ar.get('rule'))}"
    pl = ev.get("paid_later")
    if isinstance(pl, dict):
        how = str(pl.get("how") or "later payment")
        if how.lower().startswith("rebilled to"):
            how = "rebilled to another payer"           # one rule, whichever payer (the payer is in the evidence)
        return f"paid_later:{_slug(how)}"
    if row.get("ema_outcome"):
        return f"ema_outcome:{_slug(row.get('ema_outcome'))}"
    return "detect:auto_close"


def _person_touched(conn: sqlite3.Connection, since: str | None, after_event: int | None = None) -> set[str]:
    """The items a person changed after the run's 'before' was taken: a status, unhide or Undo line (finding_events,
    _PERSON_KINDS) whose id is above the snapshot's newest (after_event). A line written before the snapshot is already in
    it, so what differs between before and after on that item is the run's own doing and is logged (review r1 of
    replay-fix-2a: a status set before the run hid the run's own changes from the log). With no id to go by (a snapshot
    built by hand), the lines written since `since` (the previous run's end) count, as before."""
    cur = conn.cursor()
    cur.row_factory = None
    kinds = ",".join("?" * len(_PERSON_KINDS))
    try:
        if after_event is not None:
            return {r[0] for r in cur.execute(f"SELECT DISTINCT finding_id FROM finding_events WHERE id > ? AND kind IN ({kinds})",
                                              (after_event, *_PERSON_KINDS))}
        if not since:
            return set()
        return {r[0] for r in cur.execute(f"SELECT DISTINCT finding_id FROM finding_events WHERE at >= ? AND kind IN ({kinds})",
                                          (since, *_PERSON_KINDS))}
    except sqlite3.Error:
        return set()


def _hidden_now(conn: sqlite3.Connection, since: str) -> set[str]:
    cur = conn.cursor()
    cur.row_factory = None
    try:
        return {r[0] for r in cur.execute("SELECT DISTINCT finding_id FROM finding_events WHERE kind='hidden' AND at >= ?", (since,))}
    except sqlite3.Error:
        return set()


def _owner_rule_hidden(conn: sqlite3.Connection, since: str) -> set[str]:
    """The items the owner's rule for a code from every payer let go since `since` (its line in their history,
    actions.rule_event_note): the decision log names that rule, never the item's own payer and reason."""
    from .actions import OWNER_RULE_NOTE
    cur = conn.cursor()
    cur.row_factory = None
    try:
        return {r[0] for r in cur.execute("SELECT DISTINCT finding_id FROM finding_events WHERE kind='hidden' AND at >= ? AND "
                                          "substr(COALESCE(note, ''), 1, ?) = ?", (since, len(OWNER_RULE_NOTE), OWNER_RULE_NOTE))}
    except sqlite3.Error as exc:
        caught(exc, "decisions:owner_rule_hidden", level="warning")      # the rows then name the payer's hide instead
        return set()


def _owner_rule_back(conn: sqlite3.Connection, after_event: int | None, since: str) -> set[str]:
    """The items the analysis listed again after the owner's rule for a code from every payer let them go (its line,
    actions.OWNER_RULE_BACK, written after the snapshot: by id when the snapshot has one, else by time): the decision log
    names that rule for them, never a payment that no longer stands nor a state rule."""
    from .actions import OWNER_RULE_BACK
    cur = conn.cursor()
    cur.row_factory = None
    after, arg = ("id > ?", after_event) if after_event is not None else ("at >= ?", since)
    try:
        return {r[0] for r in cur.execute(f"SELECT DISTINCT finding_id FROM finding_events WHERE kind='reopened' AND {after} AND "
                                          "substr(COALESCE(note, ''), 1, ?) = ?", (arg, len(OWNER_RULE_BACK), OWNER_RULE_BACK))}
    except sqlite3.Error as exc:
        caught(exc, "decisions:owner_rule_back", level="warning")        # the rows then name the state the item came to
        return set()


def _latest_version(conn: sqlite3.Connection) -> str | None:
    try:
        r = conn.execute("SELECT version FROM detection_runs ORDER BY finished_at DESC LIMIT 1").fetchone()
        return r[0] if r else None
    except sqlite3.Error:
        return None


def record_decisions(conn: sqlite3.Connection, run_id: str, before: Snapshot, after: Snapshot | None = None, *,
                     step: str = "detect", rule_version: str | None = None, rules: dict | None = None,
                     now: datetime | None = None, write: bool = True, retired: dict | None = None,
                     state_refs: dict | None = None) -> dict:
    """Compare the items before and after a step and write one row per item that changed automatically: raised, closed
    with proof, reopened, hidden by a rule, signal changed, folded into another, no longer raised, state changed,
    outcome, deadline, dollars or follow-up day moved. Each row names the rule (from the item's own evidence: the
    archive rule, the later payment, the EMA outcome; the state rule when `rules` gives it; for an item detection stopped
    raising on purpose, the counter that holds its dollars, `retired`: detect:snb_past_limit, detect:unseen) and the rule
    version, the evidence row keys, and before and after. A change a person made (a status set by hand since the previous
    run) is left to their own events. state_refs: evidence rows a step adds to an item's rows (the activity since its listing
    that moved it, remitwatch.hindsight: its kind and day). Returns counts for the run's manifest."""
    # the names people used since the run began (a server's app writes to the store while a cycle runs): learned before
    # any row is scrubbed, as a serverless run learns its journal's (cheap: a DISTINCT per column)
    SCRUB.learn_people(conn)
    after = after if after is not None else snapshot_items(conn, now=now)
    at = _iso(now)
    version = rule_version or _latest_version(conn)
    since = before.prev_run_at or before.taken_at
    person = _person_touched(conn, since, getattr(before, "max_event", None))
    hidden = _hidden_now(conn, before.taken_at)
    by_owner = _owner_rule_hidden(conn, before.taken_at) if hidden else set()
    back = _owner_rule_back(conn, getattr(before, "max_event", None), before.taken_at)
    bcols, acols = before.cols, after.cols

    def rowd(snap_cols: tuple, tup: tuple) -> dict:
        return dict(zip(snap_cols, tup))
    raised = [f for f in after.rows if f not in before.rows]
    gone = [f for f in before.rows if f not in after.rows]
    out_rows: list[tuple] = []
    counts: Counter = Counter()
    by_rule: Counter = Counter()
    raised_by: Counter = Counter()
    # a signal change gives an item a new id on the same line: pair what went with what came, by line and category
    gone_by_line: dict = {}
    for f in gone:
        r = rowd(bcols, before.rows[f])
        if r.get("line_key"):
            gone_by_line.setdefault((r["line_key"], r.get("category")), f)
    pairs: dict[str, str] = {}
    for f in raised:
        r = rowd(acols, after.rows[f])
        old = gone_by_line.pop((r.get("line_key"), r.get("category")), None) if r.get("line_key") else None
        if old:
            pairs[f] = old
    moved_from = set(pairs.values())
    changed: dict[str, dict] = {}
    kinds: dict[str, str] = {}
    same_cols = bcols == acols
    for f, tup in after.rows.items():
        old_t = before.rows.get(f)
        if old_t is None or (same_cols and old_t == tup):
            continue
        b, a = rowd(bcols, old_t), rowd(acols, tup)
        ch = _diff(b, a)
        if ch:
            changed[f] = ch
            kinds[f] = _kind_of(ch, b, a)
    need = list(changed) + raised + [f for f in gone if f not in moved_from]
    det = _details(conn, need) if need else {}
    # where folded items went: the carriers' evidence lists them, with the rule that folded each (the heir route's
    # review_replaced is detection's own: an item that took a review's place, or a review kept off the lists beside it)
    folded_into: dict[str, str] = {}
    folded_rule: dict[str, str] = {}
    if gone or changed:
        cur = conn.cursor()
        cur.row_factory = None
        try:
            for fid, raw in cur.execute("SELECT finding_id, evidence FROM findings WHERE evidence LIKE '%\"folded\"%'"):
                for x in _ev_json(raw).get("folded") or []:
                    if isinstance(x, dict) and x.get("finding_id"):
                        folded_into[x["finding_id"]] = fid
                        folded_rule[x["finding_id"]] = str(x.get("rule") or "")
        except sqlite3.Error:
            pass
    # a review the heir route replaced and the review that took its place (its status, first day and history): paired as a
    # line's heir is, never written up as a new item raised from nothing (the insurer map's check 4)
    gone_set = set(gone) - moved_from
    review_pairs: dict[str, str] = {}
    for f in raised:
        if f in pairs:
            continue
        for x in _ev_json(det.get(f, {}).get("evidence")).get("folded") or []:
            old = x.get("finding_id") if isinstance(x, dict) and x.get("rule") == "review_replaced" else None
            if old in gone_set and old not in review_pairs.values():
                review_pairs[f] = old
                break
    moved_from |= set(review_pairs.values())

    def add(fid: str, kind: str, rule: str, change: dict, evidence: list) -> None:
        counts[kind] += 1
        by_rule[rule] += 1
        extra = (state_refs or {}).get(fid)
        if extra and kind in ("state", "raised", "follow_up", "stale"):
            evidence = list(evidence) + scrub(list(extra))
        out_rows.append((fid, at, run_id, step, kind, rule, version, _jl(_safe_change(change)), _jl(evidence)))
    for f in raised:
        r = rowd(acols, after.rows[f])
        d = det.get(f, {})
        ev = _ev_json(d.get("evidence"))
        refs = _evidence_refs(r, d, ev, kind="signal_changed" if f in pairs else "raised")
        if f in pairs:
            old = pairs[f]
            ob = rowd(bcols, before.rows[old])
            ch = {"signal": [ob.get("signal"), r.get("signal")], "finding_id": [old, f]}
            add(f, "signal_changed", "detect:signal_changed", ch, refs)
            add(old, "signal_changed", "detect:signal_changed", ch, refs)
            continue
        if f in review_pairs:
            old = review_pairs[f]
            ch = {"finding_id": [old, f]}
            add(f, "signal_changed", "detect:review_replaced", ch, refs)
            add(old, "signal_changed", "detect:review_replaced", ch, refs)
            continue
        ar = ev.get("archive_rule") if isinstance(ev.get("archive_rule"), dict) else {}
        rule = f"archive_rules:{_slug(ar.get('rule'))}" if ar.get("action") == "raise_item" else f"detect:{_slug(r.get('signal'))}"
        raised_by[r.get("signal") or "none"] += 1
        ch = {k: [None, r.get(k)] for k in ("signal", "status", "work_state", "shortfall_cents", "appeal_deadline") if r.get(k) is not None}
        add(f, "raised", rule, ch, refs)
    for f in gone:
        if f in moved_from:
            continue
        b = rowd(bcols, before.rows[f])
        if f in folded_into:
            add(f, "folded", "detect:review_replaced" if folded_rule.get(f) == "review_replaced" else "archive_rules:fold_into",
                {"folded_into": [None, folded_into[f]], "status": [b.get("status"), None]},
                [{"source": "item", "line_key": b.get("line_key"), "claim_key": b.get("claim_key")}])
        else:
            why = (retired or {}).get(f)
            add(f, "gone", f"detect:{_slug(why)}" if why else "detect:no_longer_raised",
                {"signal": [b.get("signal"), None], "status": [b.get("status"), None], "work_state": [b.get("work_state"), None]},
                [{"source": "item", "line_key": b.get("line_key"), "claim_key": b.get("claim_key")}])
    for f, ch in changed.items():
        a = rowd(acols, after.rows[f])
        kind = kinds[f]
        if f in back and kind != "closed":
            kind = "reopened"           # listed again by the analysis: the owner's rule no longer covers it (Detector.save)
        automatic_status = kind == "closed" or (kind == "reopened" and f not in person) or (kind == "hidden" and f in hidden)
        if f in person and not automatic_status and kind in ("state", "follow_up", "status", "hidden", "stale", "reopened"):
            if "stale" not in ch:
                counts["after_person"] += 1         # the person's own change, in their own history lines
                continue
            # a change that carries the stale mark is the run's whoever worked the item: Detector.save takes an item off
            # the lists (or brings it back) by its rules alone, never a person (replay-fix-2a A3: a month-by-month replay
            # left 393 of 719 such changes out of the log). The person's own status in the same change (a Let go, a reopen
            # pressed while the run ran) stays theirs: the row carries the stale mark and the state it brings, never the
            # status, and is never written up as a hide rule or a payment that no longer stands (review r1 of replay-fix-2a)
            ch = {k: ch[k] for k in ("stale", "work_state", "follow_up_on") if k in ch}
            kind = "stale"
        d = det.get(f, {})
        ev = _ev_json(d.get("evidence"))
        refs = _evidence_refs(a, d, ev, ch, kind)
        if kind == "closed":
            rule = _closed_rule(ev, a)
        elif kind == "reopened":
            if f in back:
                from .actions import OWNER_RULE_BACK_RULE
                rule = OWNER_RULE_BACK_RULE
            else:
                rule = "detect:payment_no_longer_stands"
        elif kind == "hidden":
            rule = ("hide_rule:every payer|the owner's code rule" if f in by_owner else
                    f"hide_rule:{a.get('payer_group') or 'payer'}|{a.get('signal') or 'signal'}")
        elif kind in ("state", "stale") and "stale" in ch and (ch["stale"][1] or 0) and folded_rule.get(f) == "review_replaced":
            rule = "detect:review_replaced"     # a review kept off the lists beside the one that lists its claims with others
        elif kind == "state" and "stale" in ch:
            # the run took the item off the lists (or listed it again): the state change follows from that, not a state rule
            rule = "detect:no_longer_listed" if (ch["stale"][1] or 0) else "detect:listed_again"
        elif kind == "state":
            rule = f"states:{_slug((rules or {}).get(f) or a.get('work_state'))}"
        elif kind == "outcome":
            rule = "ema_checks:line_outcome"
        elif kind == "deadline":
            rule = "codes:deadline"
        elif kind == "value":
            rule = "selfcheck:recovery_rate" if "expected_value_cents" in ch and len(ch) <= 2 else "detect:amount"
        elif kind == "stale":
            rule = "detect:no_longer_listed" if (ch["stale"][1] or 0) else "detect:listed_again"
        else:
            rule = f"detect:{kind}"
        add(f, kind, rule, ch, refs)
    if write and out_rows:
        ensure_schema(conn)
        conn.executemany("INSERT INTO item_decisions (finding_id, at, run_id, step, kind, rule, rule_version, change, evidence) "
                         "VALUES (?,?,?,?,?,?,?,?,?)", out_rows)
        conn.commit()
    closed_by = Counter()
    for row in out_rows:
        if row[4] == "closed":
            closed_by[row[5]] += 1
    return {"written": len(out_rows) if write else 0, "items_before": len(before), "items_after": len(after),
            "by_kind": dict(counts), "closed_by_rule": dict(closed_by.most_common(30)),
            "raised_by_signal": dict(raised_by.most_common(30)), "by_rule": dict(by_rule.most_common(40))}


def record_changes(conn: sqlite3.Connection, run_id: str, changes: Iterable[dict], *, step: str, rule_version: str | None = None,
                   now: datetime | None = None, commit: bool = True) -> int:
    """Write decisions a module makes directly (the archive retiring an item, a self-check holding a closure): each
    {"finding_id", "kind", "rule", "change": {field: [before, after]}, "evidence": [...]}. Scrubbed like the rest.
    commit=False leaves the commit to the caller: a person's report is written inside the request's one transaction
    (remitwatch.mistakes), where a commit here would end it half way."""
    SCRUB.learn_people(conn)
    at = _iso(now)
    rows = []
    for c in changes:
        fid = safe_id(c.get("finding_id"))
        if not fid:
            continue
        rows.append((fid, at, run_id, scrub(step, "step"), scrub(c.get("kind") or "status", "kind"), scrub(c.get("rule") or step, "rule"),
                     c.get("rule_version") or rule_version, _jl(_safe_change(c.get("change") or {})), _jl(scrub(c.get("evidence") or []))))
    if rows:
        if commit:
            ensure_schema(conn)
        else:
            # the tables as ensure_schema makes them, without executescript (which commits whatever is open first)
            for stmt in (RUN_LOG_DDL + DECISIONS_DDL).split(";"):
                if stmt.strip():
                    conn.execute(stmt)
        conn.executemany("INSERT INTO item_decisions (finding_id, at, run_id, step, kind, rule, rule_version, change, evidence) "
                         "VALUES (?,?,?,?,?,?,?,?,?)", rows)
        if commit:
            conn.commit()
    return len(rows)


def decisions_for(conn: sqlite3.Connection, finding_id: str, limit: int = 50) -> dict:
    """The automatic changes to one item, newest first: the body of GET /api/findings/{finding_id}/decisions."""
    cur = conn.cursor()
    cur.row_factory = None
    try:
        rows = cur.execute("""SELECT at, run_id, step, kind, rule, rule_version, change, evidence FROM item_decisions
                              WHERE finding_id=? ORDER BY at DESC, id DESC LIMIT ?""", (finding_id, int(limit))).fetchall()
    except sqlite3.Error:
        rows = []
    items = [{"at": r[0], "run_id": r[1], "step": r[2], "kind": r[3], "rule": r[4], "rule_version": r[5],
              "change": _loads(r[6]) or {}, "evidence": _loads(r[7]) or []} for r in rows]
    return {"items": items}


# --------------------------------------------------------------------------------------------------------- the panel
def panel(conn: sqlite3.Connection | None, logs_dir: Any = None, *, now: datetime | None = None, limit: int = 20) -> dict:
    """The Data tab's "Logs and diagnostics" panel: the last runs with their outcome, errors and self-repair attempts,
    open problems, and how to get the diagnostic bundle. conn: the store (server) or the dashboard's copy (Vercel);
    logs_dir: the logs folder (server), the state folder (Vercel) or a sink."""
    t = now or utcnow()
    runs: dict[str, dict] = {}
    if conn is not None:
        cur = conn.cursor()
        cur.row_factory = None
        try:
            for r in cur.execute("""SELECT run_id, kind, started_at, finished_at, host_mode, trigger, outcome, seconds, peak_mb, errors,
                                    repairs, summary FROM run_log ORDER BY started_at DESC LIMIT ?""", (limit,)):
                s = _loads(r[11]) or {}
                errs = s.get("errors") or []
                runs[r[0]] = {"run_id": r[0], "kind": r[1], "started_at": r[2], "finished_at": r[3], "host_mode": r[4], "trigger": r[5],
                              "outcome": r[6], "seconds": r[7], "peak_mb": r[8], "errors": r[9] or 0, "repairs": r[10] or 0,
                              "logged_errors": ((s.get("events") or {}) if isinstance(s.get("events"), dict) else {}).get("logged_errors") or 0,
                              "first_error": ({k: errs[0].get(k) for k in ("type", "where", "step")}
                                              if errs and isinstance(errs, list) and isinstance(errs[0], dict) else None)}
        except sqlite3.Error:
            pass
    sink = None
    if logs_dir is not None:
        sink = sink_for(logs_dir=logs_dir)
        try:
            for r in read_index(sink):
                runs[r["run_id"]] = dict(runs.get(r["run_id"], {}), **{k: v for k, v in r.items() if v is not None})
        except Exception as exc:        # noqa: BLE001
            _note_internal("panel_index", exc)
    listed = sorted(runs.values(), key=lambda r: r.get("started_at") or "", reverse=True)[:limit]
    repairs: list[dict] = []
    problems: list[dict] = []
    try:
        from . import repair as _repair
        if conn is not None:
            repairs = _repair.recent(conn, limit=limit)
        problems = _repair.open_problems(conn=conn, sink=sink)
    except Exception as exc:        # noqa: BLE001
        _note_internal("panel_repairs", exc)
    last = listed[0] if listed else None
    stale = False
    if last is None:
        sentence = "No run has been logged yet."
    else:
        try:
            ago_h = (t - datetime.fromisoformat(str(last.get("started_at")).replace("Z", "+00:00"))).total_seconds() / 3600
        except (TypeError, ValueError):
            ago_h = None
        when = "just now" if ago_h is not None and ago_h < 1 else (f"{ago_h:.0f} hours ago" if ago_h is not None and ago_h < 48
                                                                  else (f"{ago_h / 24:.0f} days ago" if ago_h is not None else "at an unknown time"))
        n_err = int(last.get("errors") or 0) + int(last.get("logged_errors") or 0)
        words = {"ok": "finished with no errors",
                 "partial": f"finished, with {n_err} error(s) logged; each was contained and the run carried on",
                 "failed": "failed", "killed": f"was stopped before it finished (killed during {last.get('last_step') or 'an unknown step'})",
                 "skipped": "was skipped: another run was going", "safe_mode": "finished in safe mode: automatic closures were held",
                 "running": "is still running"}
        sentence = f"The last run started {when} and {words.get(last.get('outcome'), last.get('outcome'))}."
        gap = _usual_gap(listed)
        if (last.get("host_mode") or host_mode()) == "serverless":
            # the owner's decision 1: this host runs only when a person presses, so days with no run are normal there and
            # there is no schedule to check
            if ago_h is not None and ago_h >= 24:
                sentence += (f" This site runs only when someone presses Run the analysis now (the Data tab): nobody has for "
                             f"{_span(ago_h * 3600)}.")
        elif gap and ago_h is not None and ago_h * 3600 > max(2 * gap, 3600):
            stale = True
            sentence += (f" No run has started for {_span(ago_h * 3600)}, though runs usually start {_every(gap)}. Check that the "
                         "server's container is running: its scheduler starts the runs.")
    if problems:
        sentence += f" {len(problems)} problem(s) could not be repaired automatically: see below."
    return {"title": "Logs and diagnostics", "sentence": sentence, "last_run": last, "runs": listed, "repairs": repairs,
            "open_problems": problems, "stale": stale,
            "bundle": {"route": "/api/ops/diagnostic-bundle", "command": "python -m remitwatch.diagnose --days 7",
                       "what": "A zip with the run logs, errors, self-checks and repairs, and the store's layout. It holds no "
                               "patient data. Give it to Claude Code with the repository to find the cause of a problem."},
            "logs": {"where": sink.describe() if sink is not None else "the store", "keep_days": getattr(sink, "keep_days", None)}}


def _usual_gap(runs: list[dict]) -> float | None:
    """How often runs start, in seconds: the upper quartile of the gaps between the listed runs' starts (a burst of
    runs that continue one another does not make the usual gap a minute). None with fewer than three runs."""
    starts = []
    for r in runs:
        try:
            starts.append(datetime.fromisoformat(str(r.get("started_at")).replace("Z", "+00:00")).timestamp())
        except (TypeError, ValueError):
            continue
    starts.sort()
    gaps = sorted(b - a for a, b in zip(starts, starts[1:]) if b - a >= 60)
    if len(starts) < 3 or not gaps:
        return None
    return gaps[min(len(gaps) - 1, (3 * len(gaps)) // 4)]


def _span(seconds: float) -> str:
    if seconds < 7200:
        return f"{round(seconds / 60)} minutes"
    if seconds < 48 * 3600:
        return f"{round(seconds / 3600)} hours"
    return f"{round(seconds / 86400)} days"


def _every(seconds: float) -> str:
    if seconds <= 90:
        return "every minute"
    if seconds < 3600:
        return f"every {round(seconds / 60)} minutes"
    if 0.8 * 86400 <= seconds <= 1.25 * 86400:
        return "every day"
    if seconds < 86400:
        return f"every {round(seconds / 3600)} hours"
    return f"every {round(seconds / 86400)} days"


# ------------------------------------------------------------------------------------- runs that ended outside a run log
def record_early_failure(exc: BaseException, step: str = "open_store", *, kind: str = "cycle", trigger: str = "manual",
                         db_path: str | None = None, state: Any = None, logs_dir: Any = None, host: str | None = None,
                         now: datetime | None = None) -> str | None:
    """A run that failed before its run log could start: a store that cannot be opened or brought up to date (a
    migration bug, a full disk, a damaged file), a lock that cannot be read. Writes one failed run, with the error's
    stack, to the logs folder (which needs no store), so the panel and the bundle show it instead of the last good
    run. Returns the run's one line; never raises (None when even the logs folder cannot be written)."""
    try:
        rl = start_run(kind, trigger=trigger, db_path=db_path, state=state, logs_dir=logs_dir, host=host, now=now,
                       learn=False, make_current=False)
        rl.fail(exc, step)
        return rl.finish(now=now)
    except Exception as err:        # noqa: BLE001  (nothing more can be done from here; the caller raises its own error)
        _note_internal("early_failure", err)
        return None


def note_child_exit(db_path: str, returncode: int | None, *, trigger: str = "schedule", started: float | None = None,
                    now: datetime | None = None, kind: str = "cycle", stopped: bool = False) -> dict | None:
    """The scheduler's child process (a cycle) ended with an error code (a negative one: a signal killed it). If the
    child's run log said so already, nothing more. If it left an open marker, that run is recorded as killed now.
    Otherwise a run is added from the exit code, so the panel and the bundle show it: a cycle that died before its run
    log started is never silent. started: when the child started (seconds since the epoch). stopped: the server itself
    ended the child because it stops, which the record says (`stopped_by`): it is no sign that a cycle takes too much
    (killed_since). Never raises."""
    if not returncode:
        return None
    try:
        sink = sink_for(db_path=db_path)
        t = now or utcnow()
        began = datetime.fromtimestamp(started, timezone.utc) if started else t - timedelta(hours=12)
        since = _iso(began)
        by = {"stopped_by": "server"} if stopped else {}
        for k in find_killed_runs(sink, now=t, host="server"):
            if str(k.get("started_at") or "") >= since:
                if by:
                    k.update(by)
                    update_index(sink, k)
                return k
        if any(str(r.get("started_at") or "") >= since for r in read_index(sink)):
            return None
        rid = new_run_id(began)
        outcome = "killed" if returncode < 0 else "failed"
        note = (f"The scheduled {kind} ended with exit code {int(returncode)} before its run log could say why: a store that "
                "could not be opened, or the process was stopped. Run the cycle by hand on a copy to see the error.")
        entry = {"run_id": rid, "kind": kind, "host_mode": "server", "trigger": scrub(trigger, "trigger"), "started_at": since,
                 "finished_at": _iso(t), "seconds": round((t - began).total_seconds(), 1), "outcome": outcome,
                 "exit_code": int(returncode), "errors": 0, "repairs": 0, "note": note, **by}
        m = dict(entry, schema=SCHEMA, errors=[], repairs=[], steps=[], inputs=[], sections={})
        update_index(sink, entry)
        sink.write_run(rid, since[:10], m, [])
        return entry
    except Exception as err:        # noqa: BLE001
        _note_internal("child_exit", err)
        return None


# -------------------------------------------------------------------------------------------- silent exception census
_LOGGING_CALLS = re.compile(r"(log|print|warn|caught|error|record|note|event|append|exception)", re.I)


_BROAD = {"Exception", "BaseException"}


def _broad(t: ast.expr | None) -> bool:
    """A bare except, or one that catches Exception or BaseException (alone or in a tuple): what can hide a code bug.
    A handler for one named exception (ProcessLookupError, ValueError on a parse) is the code's own control flow."""
    if t is None:
        return True
    names = t.elts if isinstance(t, ast.Tuple) else [t]
    return any((isinstance(n, ast.Name) and n.id in _BROAD) or (isinstance(n, ast.Attribute) and n.attr in _BROAD) for n in names)


def silent_excepts(paths: Iterable[str]) -> list[dict]:
    """Bare or broad except blocks (Exception, BaseException) that swallow an exception without a word: their body is
    only pass, continue, break, a return of a constant or a constant. A block that logs, records the error, assigns,
    calls anything or raises is not counted. Returns [{"file", "line", "handler"}]."""
    out = []
    for path in paths:
        try:
            with open(path, encoding="utf-8") as fh:
                tree = ast.parse(fh.read(), filename=path)
        except (OSError, SyntaxError) as exc:
            out.append({"file": _rel(path), "line": 0, "handler": f"not parsed: {type(exc).__name__}"})
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.ExceptHandler) or not _broad(node.type):
                continue
            if all(_silent_stmt(s) for s in node.body):
                typ = ast.unparse(node.type) if node.type is not None else "(bare)"
                out.append({"file": _rel(path), "line": node.lineno, "handler": typ})
    return out


def _silent_stmt(s: ast.stmt) -> bool:
    if isinstance(s, (ast.Pass, ast.Continue, ast.Break)):
        return True
    if isinstance(s, ast.Return):
        return s.value is None or isinstance(s.value, ast.Constant)
    if isinstance(s, ast.Expr) and isinstance(s.value, ast.Constant):
        return True
    return False


@contextlib.contextmanager
def run_context(rl: RunLog):
    """Make rl the run in progress for a block (for code that runs in another thread or context)."""
    tok = _CURRENT.set(rl)
    try:
        yield rl
    finally:
        _CURRENT.reset(tok)
