"""Ask: questions about the data in plain English, answered from the app's own figures (the owner's decisions of 7 Dec 2026).

A signed-in person types a question in the Ask panel, which stays at the bottom right on every screen; a Claude model
(REMITWATCH_CHAT_MODEL, default claude-sonnet-5-5, at REMITWATCH_CHAT_EFFORT, default medium: the owner's choice) answers it
by calling the read-only tools below. Each figure tool runs the dashboard's own code: this module's run the Worklist's
counts and lists (api_ema.count, api_ema.split, api.findings, under api_ema._where's filters) and the Results tab's
figures (what RemitWatch's work brought back, by payer, finding type, action and person; the scoreboard). The other
pages' tools are modules of their own, registered in TOOL_MODULES below: Today, the Data tab and the Alerts page
(ask_status); one item in full, a payer's rules and the Providers tab's clinician figures (ask_items: for everyone signed
in, since Ask is not locked to the owner, the owner's decision of 7 Dec 2026, though the Providers tab itself keeps the
owner's password); the averages by payer and code, the Contracts table, Bigger wins and the analysis pages' counts (ask_rates); Fees &
takebacks and the Write-off policy page (ask_money); the Results tab's Collections panel (ask_collections); the Insurers
page (ask_insurers: every price the page shows with what it rests on, the contracts on file, the prices that moved, the clinicians a
plan may not have set up and the surgery center's fees, for everyone signed in as well); the pages no
other tool reads, the Progress tab, the Data tab's panels, the Faxes page's batch, Listed by mistake, the team's week, the
visit notes appeals wait for and the Calculator (ask_pages); and the read-only query where no page has the figure
(ask_query). So every figure it gives is the one the pages show (CLAUDE.md, "The dashboard is the answer"). On request
it makes a document (Word, Excel, CSV or PDF), whose tables the server writes from the same tools, so that no figure is
copied by the model; it goes back to the browser to save and is kept nowhere. It knows which screen the person is on. It
decides nothing: no state, outcome, closure or record changes. What it reads is what the pages show, and the clinicians'
and the insurers' figures for everyone signed in, though their pages keep the owner's password.

What reaches the model is what the person asking may see on the pages (the owner's decision of 7 Dec 2026: "any data
you have access to, Ask should have access to"). The page tools send counts, dollars, codes, finding types, payer groups,
services, states, rules, the clinicians' names and figures and the staff names the pages show, and a claim's dates as
days from today: with today's date in the instructions those days tell the date, which the pages show too. The payments
behind an insurer's price give the day of service, with no claim's id. A patient's name, record number or member id goes
only through the query tool, and only where the site shows names (ask_query). It runs only where ANTHROPIC_API_KEY is
set; REMITWATCH_CHAT=0 turns it off. The question and the answer are never logged: a question's log lines (how many
lookups it took, how long, its token counts for the cost, and what a tool met) go to the server's event log beside the
store, or to a serverless host's function log (_question_log)."""
from __future__ import annotations

import base64
import contextlib
import csv
import datetime
import io
import json
import os
import re
import sqlite3
import threading
import time
import unicodedata
from typing import Any, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from fastapi.security import HTTPBasic, HTTPBasicCredentials

from . import refunds, usual_limit

router = APIRouter()
_security = HTTPBasic(auto_error=False)

DEFAULT_MODEL = "claude-sonnet-5-5"     # the owner's choice of 7 Dec 2026: Sonnet 5.5 at medium effort
DEFAULT_EFFORT = "medium"
EFFORTS = ("low", "medium", "high")
# models that take the server-side fallback: a question the model declines is answered by the fallback model in the same
# call instead of failing ("default" routes by the decline's category); Haiku has none. (What each asks of the Anthropic
# account is in docs/OPERATIONS.md)
FALLBACK_MODELS = ("claude-sonnet-5-5", "claude-sonnet-5-6", "claude-opus-5-5", "claude-opus-5-6", "claude-opus-5",
                   "claude-fable-5-2", "claude-fable-5-1")
FALLBACK_BETA = "server-side-fallback-2026-07-01"
MAX_ROUNDS = 10              # model calls for one question that may use tools; then it answers with what it has
MAX_TURNS = 20               # earlier questions and answers sent with a new question
MAX_CHARS = 2000             # one question or answer, as sent back
MAX_LIST = 25                # items one list call returns
MAX_TOKENS = 16000           # room for a document's content as well as the answer
MAX_FILES = 3                # documents one question makes
MAX_FILE_BYTES = 3 * 1024 * 1024
MAX_ROWS = 2000              # rows of one table in a document
MAX_BLOCKS = 300


def model() -> str:
    """The model that answers (REMITWATCH_CHAT_MODEL)."""
    return (os.environ.get("REMITWATCH_CHAT_MODEL") or "").strip() or DEFAULT_MODEL


def effort() -> str:
    """How hard it thinks before answering (REMITWATCH_CHAT_EFFORT: low, medium or high)."""
    e = (os.environ.get("REMITWATCH_CHAT_EFFORT") or "").strip().lower()
    return e if e in EFFORTS else DEFAULT_EFFORT


def enabled() -> bool:
    """On where the host has an Anthropic key, unless REMITWATCH_CHAT=0."""
    return bool(os.environ.get("ANTHROPIC_API_KEY")) and (os.environ.get("REMITWATCH_CHAT") or "1").strip() != "0"


def _client():
    """The Anthropic client (a seam for tests)."""
    import anthropic
    return anthropic.Anthropic(max_retries=1, timeout=120.0)


def _api():
    from . import api
    return api


def _ema():
    from . import api_ema
    return api_ema


def _user(request: Request, credentials: Optional[HTTPBasicCredentials] = Depends(_security)) -> str:
    """The same sign-in as every other route."""
    return _api().require_auth(request, credentials)


# ------------------------------------------------------------------------------------------------------- figure tools
LIST_WORDS = {
    "work_now": "Work now: the billers' list (Today's Work now tile and the Worklist's default list)",
    "owner_line": "the owner's line: contract questions the owner settles with payers, not in Work now",
    "waiting": "worked and waiting on the payer (billers' items)",
    "follow_ups_due": "waiting items whose follow-up day has come (billers' items)",
    "all_listed": "every billers' item in Work now or waiting",
    # the Worklist's other states (desk.js WL_STATES, in its words): the items the closed states keep
    "done": "the Worklist's state Done",
    "accepted": "the Worklist's state Accepted",
    "expired": "the Worklist's state Expired",
    "cant_check": "the Worklist's state Can't be checked",
    "skin_policy": "the Worklist's state Skin substitutes, not pursued",
    "traced": "the Worklist's state Waiting: something happened on the claim",
    # money paid too much, off the billers' list (the Data tab's lines, remitwatch.refunds)
    "refunds": "money paid too much that goes back: Medicare's, Medicaid's, other government plans' and patients' own money",
    "credit_postings": "credits that are only a posting to fix in EMA: nobody is owed that money",
}
# a list's name in a file, above its table
LIST_TITLES = {"work_now": "Work now", "owner_line": "For the owner", "waiting": "Waiting", "follow_ups_due": "Follow-ups due",
               "all_listed": "Work now and waiting", "done": "Done", "accepted": "Accepted", "expired": "Expired",
               "cant_check": "Can't be checked", "skin_policy": "Skin substitutes, not pursued",
               "traced": "Waiting, with something new on the claim", "refunds": "Refunds to send back",
               "credit_postings": "Credits to fix in EMA"}
STATE_LISTS = ("done", "accepted", "expired", "cant_check", "skin_policy", "traced")
PAID_BACK_LISTS = ("refunds", "credit_postings")
CATEGORIES = ("denial", "bundling", "downcoding", "underpayment", "owner")
SERVICES = ("skin_substitute", "radiation", "other")
# the Worklist's filing-date filter (today.js WL_DEADLINES), in its words
DEADLINE_WORDS = {"any": "Any date (the default)", "valid": "Window still open", "week": "Closes within 7 days",
                  "month": "Closes within 30 days", "decide": "To decide (no filing date, paid in the last 120 days)",
                  "older": "No filing date, paid before that", "followup": "Sent over 30 days ago, not paid",
                  "missed": "Window closed in the last 30 days", "none": "No filing date", "expired": "Window closed",
                  "longer": "Expired, a longer window may be open"}
DEADLINES = {k: ("" if k == "any" else k) for k in DEADLINE_WORDS}
# what EMA shows (desk.js WL_EMA), in its words
EMA_WORDS = {"auto_written_off": "EMA wrote it off when the denial posted", "written_off": "Written off in EMA",
             "contractual": "Written off as contractual", "paid_other": "Paid by another payer in EMA",
             "on_ar": "On EMA's A/R", "ema_only": "Only in EMA's reports", "worked": "Worked in EMA",
             "unworked": "Nobody has worked these"}
DIMS = {"payer": "payer_group", "category": "category", "signal": "signal", "code": "procedure_code"}
# the lists' orders: likely is the pages' default (remitwatch.flags: the likeliest win first, flagged items last)
SORTS = {"likely": "likely", "value": "value", "dollars": "shortfall"}


def _flag_filters() -> list[str]:
    from . import flags
    return list(flags.FILTERS)
FID = re.compile(r"[0-9a-f]{24}")

_FILTERS = {
    "list": {"type": "string", "enum": list(LIST_WORDS), "description": "Which list. " + "; ".join(f"{k}: {v}" for k, v in LIST_WORDS.items())},
    "category": {"type": "string", "enum": list(CATEGORIES), "description": "Only this kind of claim problem."},
    "payer": {"type": "string", "description": "Only this payer group, spelled exactly as group(by='payer') returns it."},
    "service": {"type": "string", "enum": list(SERVICES), "description": "Only skin substitutes, radiation, or the rest (other)."},
    "code": {"type": "string", "description": "Only this procedure code, e.g. 99213 or 17311."},
    "signal": {"type": "string", "description": "Only this finding type, e.g. DENIED_AUTH, as group(by='signal') returns it."},
    "deadline": {"type": "string", "enum": list(DEADLINES), "description": "The Worklist's filing-date filter: "
                 + "; ".join(f"{k}: {v}" for k, v in DEADLINE_WORDS.items()) + "."},
    "ema": {"type": "string", "enum": list(EMA_WORDS), "description": "The Worklist's EMA filter, what EMA shows: "
            + "; ".join(f"{k}: {v}" for k, v in EMA_WORDS.items()) + "."},
    "flag": {"type": "string", "enum": _flag_filters(),
             "description": "The flags, as the Worklist's Flags filter: out leaves out every flagged item (SKIN SUB, 77600 RADIATION, "
                            "RADIATION, BILL THE PATIENT); only keeps nothing else; skin_sub, radiation_77600, radiation or "
                            "bill_patient keeps that kind alone."},
}
_CELL = {"type": ["string", "number", "null"]}
# the results tool's parts, each with the name its answer gives it
RESULT_PARTS = {"money": "money_brought_back", "lost": "lost", "outcomes": "outcomes", "work": "work", "lift": "lift",
                "cost_and_return": "roi", "hours": "hours", "denials": "denials", "scoreboard": "scoreboard",
                "states": "items_by_state", "spot_checks": "spot_checks"}
TOOLS = [
    {"name": "count", "description": "How many items and how many dollars a list holds under the filters, as the dashboard "
                                     "counts them, with the parts by service (skin substitutes, radiation, the rest).",
     "input_schema": {"type": "object", "properties": dict(_FILTERS), "required": ["list"], "additionalProperties": False}},
    {"name": "group", "description": "The same list grouped by payer, category, signal or code, largest dollars first, with "
                                     "each group's items and dollars. The groups add up to count's total.",
     "input_schema": {"type": "object", "properties": dict(_FILTERS, by={"type": "string", "enum": list(DIMS) + ["service"]},
                                                           top={"type": "integer", "minimum": 1, "maximum": MAX_LIST}),
                      "required": ["list", "by"], "additionalProperties": False}},
    {"name": "list_items", "description": "The items themselves in the pages' order (likely, the default: the likeliest win "
                                          "first, flagged items last; or by expected money back, or by dollars): each with its "
                                          "id, finding type, category, payer group, code, clinician, office, dollars, state, days "
                                          "left to act, its flags and its chance in words. No patient details. When someone asks "
                                          "which claims to work, give each one's code, clinician, office and visit day, so that they "
                                          "can be told apart: query findings by finding_id for the day (service_date).",
     "input_schema": {"type": "object", "properties": dict(_FILTERS, sort={"type": "string", "enum": list(SORTS)},
                                                           limit={"type": "integer", "minimum": 1, "maximum": MAX_LIST}),
                      "required": ["list"], "additionalProperties": False}},
    {"name": "results", "description": "The Results tab: the money RemitWatch's work has brought back (in total, and by payer, "
                                       "finding type, action and the person who worked it, lists no page draws), what was "
                                       "lost, the outcomes of the worked items, whether the work made the difference (the "
                                       "lift), cost and return, hours saved, denials month by month (lines denied over lines "
                                       "answered, dollars denied, by payer group, rising and falling reasons), the "
                                       "scoreboard (recovered, lost to deadlines, at risk in the next 14 days, given up, week "
                                       "by week), every item by its state right now (Done, Accepted, Expired...), and the "
                                       "spot checks' agreement rate. The whole is long: with part it gives that part alone. "
                                       "Use part='denials' for the denial rate and how often each payer refuses.",
     "input_schema": {"type": "object", "properties": {"part": {"type": "string", "enum": list(RESULT_PARTS)}},
                      "additionalProperties": False}},
    {"name": "make_document", "description": "Make a file the person can download from the chat: a Word document (docx), an "
                                             "Excel workbook (xlsx), a CSV, or a PDF. Use only figures the other tools "
                                             "returned. Give a title, then blocks in order; each block has one of: heading, "
                                             "paragraph, bullets (a list of lines), table (columns and rows), or list (the "
                                             "Worklist's filters, as list_items takes them: the server writes every item that "
                                             "matches, up to 2,000, as a table with its day of service and claim id; use it "
                                             "whenever the person wants the items themselves), or query (a read-only SELECT, as the query tool takes it: the "
                                             "server writes every row it gives, up to 2,000), or insurers (the insurers tool's "
                                             "own inputs, or view='sheet' with an insurer or a plan: the server writes every row "
                                             "of that view as the page's own table, with its months and what each price rests "
                                             "on; or view='prices' for one table of every price of every plan, best in a workbook "
                                             "or a CSV; with against='contract' the money short of the practice's contracts; "
                                             "contracts, moves, signs and center as well; it writes its own heading and its own notes on how to read it, so put none before it). "
                                             "Use list, query and insurers for figures, so that none is copied by hand. A "
                                             "sheet is the paper to hand to that insurer: make it a file of its own, with nothing "
                                             "else in it. A workbook keeps the paragraphs and bullets on a sheet of notes after its "
                                             "tables; a CSV takes the tables, lists, queries and insurers only. Say in the answer "
                                             "that the file is ready and how many rows it has, or how many pages where that is given.",
     "input_schema": {"type": "object", "properties": {
         "format": {"type": "string", "enum": ["docx", "xlsx", "csv", "pdf"]},
         "title": {"type": "string"},
         "blocks": {"type": "array", "items": {"type": "object", "properties": {
             "heading": {"type": "string"}, "paragraph": {"type": "string"},
             "bullets": {"type": "array", "items": {"type": "string"}},
             "table": {"type": "object", "properties": {"columns": {"type": "array", "items": {"type": "string"}},
                                                        "rows": {"type": "array", "items": {"type": "array", "items": _CELL}}},
                       "required": ["columns", "rows"]},
             "list": {"type": "object", "properties": dict(_FILTERS, sort={"type": "string", "enum": list(SORTS)}),
                      "required": ["list"]},
             "query": {"type": "object", "properties": {"sql": {"type": "string"}}, "required": ["sql"]},
             "insurers": {"type": "object", "description": "view, insurer, code and the other inputs of the insurers tool; view is "
                                                           "also sheet, which needs insurer alone, or prices, which takes insurer, "
                                                           "service, against, percent and show, all of them optional."}}}}},
         "required": ["format", "title", "blocks"], "additionalProperties": False}},
]


class ToolError(Exception):
    """A tool call the filters cannot take: told to the model, never raised to the page."""


NOT_ANALYSED = "Nothing is analysed yet: the first analysis run has not finished (the pages say the same)."
FILTER_WORDS = "The Worklist does not know that filter."
STORAGE_WORDS = "The site could not read its figures just now. Try again in a minute."
PAGE_WORDS = "The page could not answer just now."


def _refused(exc: HTTPException) -> str:
    """What a page's refusal met inside a tool (an HTTPException the page's own function raised) tells the model: a filter
    the page does not know (400, 422) in the Worklist's words; anything else in the page's own sentence, as the pages show
    it (index.html's api() shows the refusal's detail), such as the words every page shows when a serverless host cannot
    reach its storage (api.db's 503); in words where it has no sentence (a structured or overlong detail). Logged, as
    every exception caught is (CLAUDE.md). The detail is the code's own sentence, never a value read from a file."""
    from . import runlog
    runlog.caught(exc, "chat.tool", level="warning")
    if exc.status_code in (400, 422):
        return FILTER_WORDS
    said = " ".join(exc.detail.split()) if isinstance(exc.detail, str) else ""
    if not said or len(said) > 300 or any(ord(ch) < 32 for ch in said):
        return STORAGE_WORDS if exc.status_code == 503 else PAGE_WORDS
    return said


def _need_analysis(*tables: str) -> None:
    """A store before its first analysis holds none of the analysis's tables (no findings, no transactions): a tool that
    reads them says so in words, as Today does (ask_status._analysed), instead of failing the whole question."""
    try:
        conn = _api().db()
    except HTTPException as exc:     # the site's storage out of reach (a serverless host): said in the pages' own words
        raise ToolError(_refused(exc)) from None
    try:
        have = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    finally:
        conn.close()
    if not set(tables or ("findings",)) <= have:
        raise ToolError(NOT_ANALYSED)


def _given(args: dict, view: str, takes: dict) -> None:
    """A view answers only for the inputs it takes: one it does not take is told to the model, never dropped quietly (a
    payer given to a view that counts every payer would read as that payer's figure)."""
    extra = sorted(k for k, v in args.items() if k != "view" and v not in (None, "", [], False) and k not in takes[view])
    if extra:
        raise ToolError(f"The {view} view does not take {', '.join(extra)}; it takes "
                        f"{', '.join(sorted(takes[view])) or 'no other input'}.")


def _takes(args: dict, props: Any, what: str) -> None:
    """A tool (or a document's list block) answers only for the inputs its definition names: one it does not take
    (payer_group for payer, a year or a month to a count, a state) is told to the model, never dropped quietly, which
    would give the whole list's figure as the one asked for. An empty value is no input."""
    if not isinstance(props, dict):
        return
    extra = sorted(str(k) for k, v in args.items() if k not in props and v not in (None, "", [], {}, False))
    if extra:
        raise ToolError(f"{what} does not take {', '.join(extra)}; it takes {', '.join(sorted(props)) or 'no input'}. "
                        "Ask again with those, or say the figure cannot be had that way.")


def _text(v: Any, n: int = 80, what: str = "A filter value") -> str:
    """A word or a short text the model sent, as plain text on one line; what it is (a filter value, a document's title, a
    code) names it in the words that refuse it."""
    if isinstance(v, bool) or (v is not None and not isinstance(v, (str, int, float))):
        raise ToolError(f"{what} is a word or a number, not a list or an object.")
    s = str(v or "").strip()
    if len(s) > n:
        raise ToolError(f"{what} is at most {n:,} characters.")
    if any(ord(ch) < 32 for ch in s):
        raise ToolError(f"{what} is plain text on one line.")
    return s


def _word(v: Any, choices: Any, words: str) -> str:
    """An input that names one of a tool's choices (a list, a deadline, a dimension, an order, a format): a word among
    them, else told to the model in words. A list or an object is no word: looked up in a table of choices it would fail
    the whole question (unhashable) instead of being told."""
    if not isinstance(v, str) or v not in choices:
        raise ToolError(words)
    return v


def _whole(args: dict, key: str, default: int, most: int) -> int:
    """A count the model asks for (top, limit): a whole number, as a number or as digits, held between 1 and most."""
    raw = args.get(key)
    if raw is None or raw == "":
        return default
    if isinstance(raw, float) and raw.is_integer():
        raw = int(raw)
    elif isinstance(raw, str) and re.fullmatch(r"\s*[0-9]+\s*", raw):
        raw = int(raw)
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise ToolError(f"{key} is a whole number from 1 to {most}.")
    return max(1, min(raw, most))


def _fold(s: str) -> str:
    """A payer group as people type it, for finding it: letters and digits only, in lower case ("Anthem BCBS" is "Anthem /
    BCBS")."""
    return re.sub(r"[^0-9a-z]+", "", str(s or "").lower())


def _worklist_values(col: str) -> list[str]:
    """The values a column of the Worklist's items holds (its payer groups, its finding types), or none before the first
    analysis."""
    conn = _api().db()
    try:
        if col not in {r[1] for r in conn.execute("PRAGMA table_info(findings)")}:
            return []
        return [r[0] for r in conn.execute(f"SELECT DISTINCT {col} FROM findings WHERE COALESCE({col}, '') != ''")]
    finally:
        conn.close()


def _payer_group(typed: str) -> str:
    """A payer group as the Worklist's items spell it, from the group or part of its name in any case: the Worklist's
    filter matches a group exactly, so a payer written another way would be counted as none (0 items, $0.00) and read as
    that payer's figure. Several groups that match are named; none is said, with the groups the lists hold."""
    groups = sorted(set(_worklist_values("payer_group")))
    if typed in groups:
        return typed
    want = _fold(typed)
    same = [g for g in groups if _fold(g) == want]
    if len(same) == 1:
        return same[0]
    hits = same or ([g for g in groups if want and want in _fold(g)] if want else [])
    if len(hits) == 1:
        return hits[0]
    if hits:
        raise ToolError("More than one payer group matches: " + "; ".join(hits[:8]) + ". Name one of them.")
    shown = "; ".join(groups[:30]) + ("; and more (group by payer lists them all)" if len(groups) > 30 else "")
    raise ToolError("No payer group by that name holds items on this site. The payer groups are: " + (shown or "none yet") + ".")


def _finding_type(typed: str) -> str:
    """A finding type the store or the app's labels know (insights.SIGNAL_LABELS): a misspelled one would be counted as
    none."""
    from .insights import SIGNAL_LABELS
    sig = typed.upper()
    if not re.fullmatch(r"[A-Z0-9_]{2,60}", sig):
        raise ToolError("A finding type is capital letters, digits and underscores, e.g. DENIED_AUTH.")
    if sig not in SIGNAL_LABELS and sig not in set(_worklist_values("signal")):
        raise ToolError(f"No finding type is called {sig}: group by signal lists the types the lists hold.")
    return sig


def _list_of(args: dict) -> Any:
    """The list a tool call names, else Work now; with the filter 'longer', which is about expired items, the list Expired."""
    return args.get("list") or ("expired" if args.get("deadline") == "longer" else "work_now")


def _go(args: dict) -> dict:
    """The Worklist filter (api_ema._where's `go`) a tool call asks for."""
    a, ema = _api(), _ema()
    lst = _word(_list_of(args), LIST_WORDS, "Unknown list: use " + ", ".join(LIST_WORDS) + ".")
    if args.get("deadline") == "longer" and lst != "expired":
        # any other list holds none of them, and its 0 would read as "no expired item has a longer window"
        raise ToolError("The filing-date filter longer is about expired items: use it with the list expired.")
    go = {"work_now": lambda: dict(ema.TODO_GO), "owner_line": lambda: dict(a.OWNER_GO),
          "waiting": lambda: {"state": "waiting", "status": "all", "deadline": ""},
          "follow_ups_due": lambda: {"state": "followup_due", "status": "all", "deadline": ""},
          "all_listed": lambda: {"state": "work_now,waiting", "status": "all", "deadline": ""},
          **{k: (lambda k=k: {"state": k, "status": "all", "deadline": ""}) for k in STATE_LISTS},
          **{k: (lambda k=k: {"state": k, "category": refunds.LIST_CATEGORIES, "status": "all", "deadline": ""}) for k in PAID_BACK_LISTS}}[lst]()
    if args.get("category") not in (None, ""):
        go["category"] = _word(args["category"], CATEGORIES, "Unknown category: use denial, bundling, downcoding, underpayment or owner.")
    if args.get("service") not in (None, ""):
        go["family"] = _word(args["service"], SERVICES, "Unknown service: use skin_substitute, radiation or other.")
    if args.get("deadline") not in (None, ""):
        go["deadline"] = DEADLINES[_word(args["deadline"], DEADLINES, "Unknown deadline: use " + ", ".join(DEADLINES) + ".")]
    if args.get("ema") not in (None, ""):
        go["ema"] = _word(args["ema"], EMA_WORDS, "Unknown EMA filter: use " + ", ".join(EMA_WORDS) + ".")
    if args.get("payer") not in (None, ""):
        go["payer"] = _payer_group(_text(args["payer"], 80, "A payer group"))
    if args.get("code") not in (None, ""):
        code = _text(args["code"], 12, "A code").upper()
        if not re.fullmatch(r"[A-Z0-9]{1,8}", code):
            raise ToolError("A code is letters and digits, e.g. 99213.")
        go["code"] = code
    if args.get("signal") not in (None, ""):
        go["signal"] = _finding_type(_text(args["signal"], 60, "A finding type"))
    if args.get("flag"):
        if args["flag"] not in _flag_filters():
            raise ToolError("Unknown flag filter: use out, only, skin_sub, radiation_77600, radiation or bill_patient.")
        go["flag"] = args["flag"]
    return go


def _dollars(cents: Any) -> float:
    return round((cents or 0) / 100, 2)


def _worth(cents: Any) -> float | None:
    """One item's own amount: null where nobody knows it (the pages write "not known"), never $0."""
    return None if cents is None else _dollars(cents)


EXPIRED_WORDS = ("Under the same filters, what is in the list Expired: its last day has passed and nothing can be recovered, except what "
                 "longer_window counts, where it is given. Where you say how much is left to chase or that little is, say this beside it.")
LONGER_WORDS = ("Of what expired, the items a longer window of the payer's may still cover: the remittance does not say, so a person checks "
                "each one first. List them with the list expired and the deadline longer.")


def _of_days(args: dict) -> bool:
    """Whether a list is asked for under the filing-date filter: 'any' is its own word for none (the Worklist's default)."""
    return bool(DEADLINES.get(args.get("deadline") or "any"))


def _expired_beside(args: dict) -> dict:
    """What expired beside what is left to work: asked what matters about a payer, Ask said how little was left to chase and not that the
    rest of it had expired unworked. Nothing under a filing-date filter, which asks for days, and nothing where nothing expired. With
    either, the part a longer window may still cover, as the Work page says it beside its count of expired items."""
    lst = _list_of(args)
    if lst not in ("work_now", "all_listed", "expired") or _of_days(args):
        return {}
    may = _ema().count(_go(dict(args, list="expired", deadline="longer")))
    longer = {"longer_window": {"items": may["n"], "dollars": _dollars(may["cents"]), "words": LONGER_WORDS}} if may.get("n") else {}
    if lst == "expired":
        return longer
    gone = _ema().count(_go(dict(args, list="expired")))
    return {"expired": {"items": gone["n"], "dollars": _dollars(gone["cents"]), "words": EXPIRED_WORDS, **longer}} if gone.get("n") else {}


def _basis() -> str:
    """What the lists' dollars rest on, in the words the pages show beside them."""
    from .api_ema import BASIS
    return BASIS["shortfall"]


def tool_count(args: dict, ctx: dict) -> dict:
    ema = _ema()
    _need_analysis()
    go = _go(args)
    whole = ema.count(dict(go))
    parts = ema.split(dict(go)) if whole.get("n") else []
    out = {"list": LIST_WORDS[_list_of(args)], "items": whole["n"], "dollars": _dollars(whole["cents"]),
           "dollars_basis": _basis(),
           "by_service": [{"service": p["family"], "items": p["n"], "dollars": _dollars(p["cents"])} for p in parts]}
    if whole.get("n") and not go.get("flag"):
        # its flagged part (the Worklist's counts beside its Flags filter): an item with two flags is in both kinds
        from . import flags
        part = ema.count(dict(go, flag="only"))
        out["flagged"] = {"items": part["n"], "dollars": _dollars(part["cents"]),
                          "by_flag": [{"flag": f["label"], "items": k["n"], "dollars": _dollars(k["cents"])}
                                      for f in flags.FLAGS for k in [ema.count(dict(go, flag=f["key"]))] if k["n"]]}
    if _list_of(args) == "work_now" and not _of_days(args):
        # Today's "closes in 7 days": To do and Started only (api_ema.today's due7), the figure Today and the red count show
        soon = ema.count(dict(go, status=ema.TODO, deadline="week"))
        out["closing_within_7_days"] = {"items": soon["n"], "dollars": _dollars(soon["cents"]),
                                        "words": "To do and Started items whose filing window closes within 7 days, as Today counts them"}
    return out | _expired_beside(args)


PATTERN_WORDS = ("A routine-rate review, or a question on a drug billed at a token charge, stands for many claims: under a deadline "
                 "filter it counts by its claims whose window falls in the range, as the Worklist counts it.")


def tool_group(args: dict, ctx: dict) -> dict:
    a, ema = _api(), _ema()
    by = _word(args.get("by"), tuple(DIMS) + ("service",), "Group by payer, category, signal, code or service.")
    top = _whole(args, "top", 10, MAX_LIST)
    _need_analysis()
    go = _go(args)
    whole = ema.count(dict(go))
    if by == "service":
        parts = ema.split(dict(go)) if whole.get("n") else []
        return {"by": "service", "items": whole["n"], "dollars": _dollars(whole["cents"]), "dollars_basis": _basis(),
                "groups": [{"service": p["family"], "items": p["n"], "dollars": _dollars(p["cents"])} for p in parts]} | _expired_beside(args)
    col = DIMS[by]
    deadline = go.get("deadline") or None
    with ema._conn() as c:
        w, params = ema._where(c, dict(go))
        got = c.execute(f"SELECT COALESCE({col}, '') AS k, COUNT(*), COALESCE(SUM(shortfall_cents), 0) FROM findings{w} GROUP BY k",
                        list(params)).fetchall()
        pats = c.execute(f"SELECT COALESCE({col}, ''), finding_id, COALESCE(shortfall_cents, 0) FROM findings{w}"
                         f"{' AND' if w else ' WHERE'} signal IN {a.DATED_SQL}", list(params)).fetchall() \
            if deadline in a.DEADLINE_RANGES else []
    groups = {k: [n, cents] for k, n, cents in got}
    if pats:
        # each routine-rate review in its own group by its claims in range, as the Worklist's count line and rows count it
        # (api._pattern_cents), so the groups add up to count's total
        _delta, each = a._pattern_cents(w, list(params), deadline)
        for k, fid, stored in pats:
            if fid in each:
                groups[k][1] += int(each[fid][0] or 0) - int(stored or 0)
    ordered = sorted(groups.items(), key=lambda kv: (-kv[1][1], -kv[1][0], kv[0]))
    out = {"by": by, "items": whole["n"], "dollars": _dollars(whole["cents"]), "dollars_basis": _basis(),
           "groups": [{by: k or "(none)", "items": n, "dollars": _dollars(cents)} for k, (n, cents) in ordered[:top]]}
    rest = ordered[top:]
    if rest:
        out["other_groups"] = {"groups": len(rest), "items": sum(n for _k, (n, _c) in rest),
                               "dollars": _dollars(sum(cents for _k, (_n, cents) in rest))}
    if pats:
        out["words"] = PATTERN_WORDS
    return out | _expired_beside(args)


class _Req:
    query_params: dict = {}
    headers: dict = {}


def _days_left(deadline: Any) -> Optional[int]:
    try:
        d = datetime.date.fromisoformat(str(deadline)[:10])
    except ValueError:
        return None
    from . import runtime
    return (d - datetime.date.fromisoformat(runtime.practice_today())).days


# a later window's verb on the Worklist's Due cell (static/desk.js LATE_VERB; tests/test_chat.py keeps it equal to it)
LATE_VERB = {"reopening": "Reopen by", "corrected": "Correct by", "appeal": "Dispute by", "first_filing": "File by"}
NOW_VERB = {"reopening": "Reopen now", "corrected": "Correct now", "appeal": "Dispute now", "first_filing": "Send now"}      # (desk.js NOW_VERB)
SKIN_RULE = "skin_substitute_policy"          # desk.js SKIN_RULE: let go by the owner's skin substitute policy
DAYS_WORDS = ("days_left: to the day to act by (the item's own safe date; for a routine-rate review the first of its claims "
              "in range, for a question on a drug billed at a token charge the next of its claims to close); last_day_days: to the payer's own last day, which can still be ahead when the safe date has "
              "passed; due_days: the last day any of its windows stays open, the day the lists count it by; "
              "late_window_days: a later window an item past its own last day is still open under (late_window_kind "
              "names it; a late_window_kind with no days: past the usual limit, which nobody has confirmed for this payer, so it goes now and no "
              "day is known); follow_up_in_days: a waiting item's follow-up day; due: the Due cell as the Worklist draws it; "
              "longer_window: an expired item a longer window of its payer's may still cover, with what to check first, how a "
              "biller can tell, and days_left to that window's last day")


def _when_words(n: Optional[int]) -> str:
    return "today" if n == 0 else "tomorrow" if n == 1 else f"in {n} days"


def due_words(f: dict) -> Optional[str]:
    """The Due cell of an item's row, as the Worklist draws it (static/desk.js dueOf), with days in place of dates: a
    waiting item by its follow-up day; an item past its own date and the payer's limit by the later window it is open
    under, marked late; else the day to act by, the payer's own limit as the last chance, or the window closed."""
    from .states import row_legal
    # the payer's own limit for the item's own request (states.row_legal), never another request's later limit
    own, legal, closes = f.get("next_deadline") or f.get("appeal_deadline"), row_legal(f), f.get("closes_on")
    if f.get("work_state") == "waiting" and f.get("follow_up_on"):
        n = _days_left(f["follow_up_on"])
        return None if n is None else ("Follow up: due now" if n <= 0 else f"Follow up {_when_words(n)}")
    if f.get("status") not in (None, "", "open", "in_progress"):
        return None
    if f.get("state_rule") == SKIN_RULE:
        days = sorted(d for d in (own, legal, closes or f.get("late_until")) if d)
        open_ = [d for d in days if (_days_left(d) or 0) >= 0]
        d = open_[-1] if open_ else (days[-1] if days else None)
        n = _days_left(d) if d else None
        return ("No filing date" if n is None else (f"Window open {_when_words(n)}" if open_ else f"Window closed {-n} days ago")) + \
            ", not pursued (the owner's skin substitute policy)"
    if _lost_ahead(f):
        return "Window closed: " + ("filed too late" if f.get("state_rule") == "filed_late" else "its last day has passed")     # (desk.js lostWhy)
    if usual_limit.taken(f):
        return ("Decide now" if f.get("state_rule") == "decided_no_appeal" else NOW_VERB.get(f["late_kind"]) or "Act now") + ": past the usual limit"
    if f.get("state_rule") == "open_late" and (f.get("late_until") or closes):
        last = closes or f.get("late_until")
        m = _days_left(last)
        verb = (LATE_VERB.get(f.get("late_kind") or "") or "Act by") if f.get("late_until") == last else "Act by"
        return None if m is None else f"{verb}: late, " + ("closed" if m < 0 else "last day" if m == 0 else _when_words(m))
    n = _days_left(own) if own else None
    if n is None:
        return "No filing date"
    if n >= 0:
        return f"Act by: {_when_words(n)}"
    m = _days_left(legal) if legal else None
    if m is not None and m >= 0:
        return "Act by the payer's own limit: " + ("last day" if m == 0 else f"{m} day{'s' if m != 1 else ''} left") + ", last chance"
    k = _days_left(closes) if closes and str(closes) > str(own) else None
    if k is not None and k >= 0:
        # the later window's own verb where the run stored it for that day (a person's Started keeps it), as under open_late;
        # "Act by" where it has not named one, or where a person confirms a decision (the row's "Decide by")
        named = f.get("late_until") == closes and f.get("state_rule") != "decided_no_appeal"
        return f"{(LATE_VERB.get(f.get('late_kind') or '') if named else None) or 'Act by'}: late, " + ("last day" if k == 0 else _when_words(k))
    shut = max((d for d in (legal, closes) if d and str(d) > str(own)), default=own)
    said, may = f"Window closed {-(_days_left(shut) or 0)} days ago", longer_window(f).get("longer_window")
    if not may:
        return said
    return f"{said}; a longer one may be open, " + ("last day" if may["days_left"] == 0 else f"{may['days_left']} day{'s' if may['days_left'] != 1 else ''} left")


def act_and_last(it: dict, today: str) -> list[str]:
    """[the day to act by, the last day] of an item, as a list's file shows them. The first is the export's File by (api.file_by_day). The last
    day is the payer's own limit while it is the later of the two, else that same day: our target and the item's own limit were
    both gone by for an item open only under a later window (a corrected claim after the window to appeal closed), and nothing
    in the file said what was still open. Neither for an expired item no day of its own can win (due_words)."""
    own, legal = str(it.get("next_deadline") or it.get("appeal_deadline") or "")[:10], str(it.get("legal_deadline") or "")[:10]
    act = _api().file_by_day(it, today, own=it.get("next_deadline"))
    if own and not act:
        return ["", ""]
    act = act or own
    return [act, legal if act == own or legal >= act else act]


def longer_window(f: dict) -> dict:
    """{'longer_window': the longer window of its payer's that may still cover an expired item}, from the mark its row and its panel
    show (api._with_longer: states.longer_mark), in days; {} for any other item."""
    mark = f.get("longer")
    if not mark:
        return {}
    from .ask_items import _dated
    return {"longer_window": {"words": _dated(mark["words"]), "how_to_tell": mark["how"], "days_left": _days_left(mark["until"])}}


def day_fields(f: dict) -> dict:
    """An item's days, as the lists and the item's panel give them (one helper, so the list and the item cannot drift
    apart): days from today to each day the store keeps, and the Due cell in words (due_words). No day of an item that is
    Expired while one of its own is still ahead (filed too late): nothing sent by that day can win it."""
    from .states import row_legal
    left = _days_left if not _lost_ahead(f) else (lambda _day: None)
    return {"days_left": left(f.get("next_deadline") or f.get("appeal_deadline")),
            "last_day_days": left(row_legal(f)), "due_days": None if usual_limit.taken(f) else left(f.get("closes_on")),
            "late_window_days": left(f.get("late_until")), "late_window_kind": f.get("late_kind") or None,
            "follow_up_in_days": _days_left(f.get("follow_up_on")), "due": due_words(f), **longer_window(f)}


def _lost_ahead(f: dict) -> bool:
    """An item that is Expired while a day of its own is still ahead: the claim reached the payer too late, so no appeal sent by that day
    can win it, or the window that counts was another payer's (static/desk.js lostWhy)."""
    from .states import row_legal
    own = f.get("next_deadline") or f.get("appeal_deadline")
    return bool(own) and f.get("work_state") == "expired" and any((_days_left(d) or 0) >= 0 for d in (own, row_legal(f), f.get("closes_on")) if d)


def _row(it: dict) -> dict:
    """An item as the model may see it: structured fields only, no free text, no dates (days from today: day_fields). A
    routine-rate review under a deadline filter is its claims in range (window_cents, next_deadline), as the row draws it.
    flags: its red boxes' labels; likelihood: its chance in the pages' words (remitwatch.flags)."""
    from . import flags
    from .insights import SHORT_LABELS
    out = {"id": it.get("finding_id"), "type": it.get("signal"), "type_words": (it.get("said") or {}).get("short") or SHORT_LABELS.get(it.get("signal")),
           "category": it.get("category"), "payer": it.get("payer_group"), "code": it.get("procedure_code"),
           "dollars": _worth(it["window_cents"] if it.get("window_cents") is not None else it.get("shortfall_cents")),
           "state": "owner_line" if it.get("work_state") == "work_now" and it.get("signal") in _owner_signals() else it.get("work_state"),
           "service": it.get("service_family"), **day_fields(it),
           "flags": [flags.LABELS[k] for k in flags.keys_of(it)], "likelihood": flags.likelihood(it)["words"],
           # (payer_name: the company, where "payer" is our own label for many of them; the filter still takes "payer")
           **{k: v for k, v in (("payer_name", it.get("payer_said")), ("clinician", it.get("rendering_provider_name")), ("office", it.get("location"))) if v}}
    if it.get("window_cents") is not None:
        n = int(it.get("window_lines") or 0)
        out["in_range"] = f"{n:,} line{'s' if n != 1 else ''} in range, of a review worth {_money_words(it.get('shortfall_cents'))} in all"
    return out


def _money_words(cents: Any) -> str:
    return f"${(cents or 0) / 100:,.2f}"


def _findings(go: dict, sort: str, limit: int) -> dict:
    """The Worklist's own rows and count line for a filter (api.findings, called as the Worklist calls it)."""
    a = _api()
    res = a.findings(signal=go.get("signal"), category=go.get("category") or _ema().MONEY_CATS, payer=go.get("payer"),
                     year=None, status=go.get("status") or "all", severity=None, actionable=None, q=None, provider=None,
                     code=go.get("code"), deadline=go.get("deadline") or None, handling=None, patient_of=None, sort=sort,
                     limit=limit, offset=0, kind=None, live=1, paid=0, min=0, ema=None, state=go.get("state"),
                     work_state=None, ema_outcome=None, source=None, owner_last=0, owner=go.get("owner") or "out",
                     pattern=None, family=go.get("family"), flag=go.get("flag"), flags_last=0, figure=None, request=_Req(), _="ask")
    return res if isinstance(res, dict) else {}


def tool_list(args: dict, ctx: dict) -> dict:
    limit = _whole(args, "limit", 10, MAX_LIST)
    sort = SORTS[_word(args.get("sort") or "likely", SORTS, "Sort by likely, value or dollars.")]
    _need_analysis()
    go = _go(args)
    res = _findings(go, sort, limit)
    items = res.get("items") or []
    out = [_row(it) for it in items[:limit]]
    total = int(res.get("total") or 0)
    return {"list": LIST_WORDS[_list_of(args)], "dollars_basis": _basis(), "items": out, "shown": len(out),
            # the Worklist's count line above its rows: the list's own count and dollars, whatever rows are shown
            "in_list": {"items": total, "dollars": _dollars(res.get("shortfall_cents")),
                        "words": (f"The list holds {total:,} items; these are its first {len(out)} by "
                                  f"{'their chance of being paid, flagged items last' if sort == 'likely' else 'expected money back' if sort == 'value' else 'dollars'}.")},
            "days_words": DAYS_WORDS}


def _owner_signals() -> tuple:
    from . import detect
    return tuple(detect.OWNER_WORK_SIGNALS)


# ------------------------------------------------- the clinicians (helpers for ask_items' tools) and the Results tab
MONTH = re.compile(r"[0-9]{4}-(0[1-9]|1[0-2])")       # the pages' MONTH_PATTERN: ASCII digits only
DROP = ("lists", "spot", "settings", "labels", "minute_labels", "cost_labels", "errors", "snapshots", "baseline")
# a money row's bare amounts (results._sum_rows, _by_event: {key, n, cents, a, b, c}) are cents too
ROW_MONEY = {"cents": "dollars", "a": "after_work_in_remitwatch_dollars", "b": "missed_not_worked_in_time_dollars",
             "c": "flagged_not_worked_in_time_dollars", "returned": "returned_dollars", "taken_back": "taken_back_dollars"}
TIME_LISTS = ("by_week", "by_month", "weeks", "months")       # kept oldest first by the pages: given newest first


def _trim(o: Any, depth: int = 0, many: int = 20, key: str = "") -> Any:
    """A page's figures made small for the model: dollars from cents (a *_cents field, and a money row's bare amounts),
    lists cut to their first rows (a list in time order cut to its newest rows, newest first) with how many were left
    out said beside the list (<key>_left_out), the lists of item ids and the page's own settings and labels left out."""
    if depth > 5:
        return None
    if isinstance(o, dict):
        out = {}
        money = "cents" in o
        for k, v in o.items():
            k = str(k)
            if k in DROP:
                continue
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                if k.endswith("_cents"):
                    out[k[:-6] + "_dollars"] = _dollars(v)
                    continue
                if money and k in ROW_MONEY:
                    out[ROW_MONEY[k]] = _dollars(v)
                    continue
            t = _trim(v, depth + 1, many, k)
            if t is not None and t != {} and t != []:
                out[k] = t
                if isinstance(v, (list, tuple)) and len(v) > many:
                    out[f"{k}_left_out"] = len(v) - many
        return out
    if isinstance(o, (list, tuple)):
        rows = list(o)[::-1] if key in TIME_LISTS else list(o)
        return [_trim(x, depth + 1, many) for x in rows[:many]]
    if isinstance(o, str):
        return o[:1000]             # a page's basis sentence goes whole
    if o is None or isinstance(o, (int, float, bool)):
        return o
    return str(o)[:100]


def _months(args: dict) -> tuple[Optional[str], Optional[str]]:
    """The months of service asked for (YYYY-MM), in order; None for one not named, so the Providers tab's own default
    stands (activity._window: the last 12 complete months, as the tab opens)."""
    got: list = []
    for k in ("from", "to"):
        v = args.get(k)
        if v is None or v == "":
            got.append(None)
            continue
        if not isinstance(v, str) or not MONTH.fullmatch(v.strip()):
            raise ToolError("Months are YYYY-MM, e.g. 2026-01.")
        got.append(v.strip())
    a, b = got
    return (b, a) if a and b and a > b else (a, b)


def _activity(fn, *args) -> dict:
    out = _api()._activity(fn, *args)
    if not out.get("ready"):
        raise ToolError(out.get("message") or "The provider figures are not built yet on this site.")
    return out


def _who(who: Any) -> str:
    """A clinician's id from a name, part of a name, or an id. The Providers tab's own readiness first (api._activity):
    before the provider tables are built there is no roster to look in, and the tab's words say so."""
    from . import activity
    text = _text(who, 80, "A clinician's name").lower()
    if not text:
        raise ToolError("Name the clinician.")
    _activity(lambda conn: {})
    conn = _api().db()
    try:
        roster = activity._roster(conn)
    finally:
        conn.close()
    if text in {k.lower() for k in roster}:
        return next(k for k in roster if k.lower() == text)
    words = [w for w in re.split(r"[\s,.]+", text) if w]
    hits = [k for k, v in roster.items() if all(w in str(v.get("name") or "").lower() for w in words)]
    if len(hits) == 1:
        return hits[0]
    if not hits:
        raise ToolError("No clinician by that name on this site; the providers tool lists them.")
    raise ToolError("More than one clinician matches: " + "; ".join(str(roster[k].get("name")) for k in hits[:8]) + ".")


# the Results tab's money lists no page script draws (static/results.js draws money's totals and groups): said so beside
# them, as ask_money says of its own (tests/test_chat.py keeps the list equal to what no page reads)
MONEY_LISTS = ("by_payer", "by_signal", "by_action", "by_person", "by_week", "by_month")
MONEY_LISTS_WORDS = ("Worked out by the Results run; no page draws these lists (" + ", ".join(MONEY_LISTS) + "), so a person "
                     "cannot check them on a page.")
UPDATING_WORDS = ("Updating after the newest analysis: these are the figures stored before it, as the Results tab says; "
                  "reload in a minute for the new ones.")
SCOREBOARD_WEEKS = 60           # every week of the scoreboard (since the week of Jan 1, 2026), as the tab lists them


GROUP_WORDS = ("Each payer's answered and denied lines, as first or as second insurer, are of its own months_of_payments, the first to the last month it "
               "answered a claim in: give the months with them. Beside figures of the last 12 full months, such as the Insurers page's, give "
               "last_12_full_months. A payer's Medicare Advantage plans are a row of their own. A payer that has no row here is one of the "
               "smaller ones: count its lines with query.")
SIX_MONTHS_OF = 10          # the payers whose last six months the page shows (results.js rsDenialsHtml)


def _denials(x: Any) -> dict:
    """The Results tab's "Denials, month by month" (static/results.js rsDenialsHtml), newest month first: lines denied over
    lines answered and dollars denied over dollars billed, by payer group, the rising and falling reasons, and the fixes
    people recorded with the rate before and after. Never an item id; a fix's day as days ago. A payer's counts say which months they are of,
    each beside its own: told once for all of them, two years' refusals were written under a heading of 12 months. The payers are all of the
    page's own table (results._rate_table), and what that table leaves out is counted."""
    from .insights import fee_months
    from .results import _add, _pct
    x = x if isinstance(x, dict) else {}
    months = [m for m in (x.get("months") or []) if isinstance(m, dict)][::-1]
    # (a payer's totals are of every month read, which is one more than the 24 the months' own list holds: results.denials)
    first = str(_add(x.get("newest_835"), -730) or "")[:7] if len(months) >= 24 else ""
    year = fee_months(x["newest_835"]) if MONTH.fullmatch(str(x.get("newest_835") or "")[:7]) else None

    def of_the_year(g: dict) -> Optional[dict]:
        """A payer's lines of the last 12 full months of payments, the months the Insurers page is of."""
        got = [m for m in g.get("months") or [] if isinstance(m, dict) and year and year[0] <= str(m.get("month")) <= year[1]]
        n, denied = (sum(int(m.get(k) or 0) for m in got) for k in ("answered", "denied"))
        return {"from": year[0], "to": year[1], "answered_lines": n, "denied_lines": denied, "line_rate": _pct(denied, n)} if got else None

    def its_own(g: dict) -> Optional[dict]:
        """The first and the last month a payer answered a line in: Testcare had been a payer for a year, and its counts stood as two years'."""
        got = [m for m in g.get("months") or [] if isinstance(m, dict)]
        if not got:
            return None
        before = int(g.get("answered") or 0) > sum(int(m.get("answered") or 0) for m in got)     # (a month older than the 24 listed)
        return {"from": first if before and first else got[0].get("month"), "to": got[-1].get("month")}

    def rate(m: dict) -> dict:
        return {"month": m.get("month"), "answered_lines": m.get("answered"), "denied_lines": m.get("denied"),
                "line_rate": m.get("line_rate"), "dollar_rate": m.get("dollar_rate")}

    def reasons(rows: Any) -> list:
        return [{"reason": z.get("reason"), "meaning": (str(z.get("meaning") or "")[:120] or None), "lines_before": z.get("before"),
                 "lines_recent": z.get("recent")} for z in (rows or []) if isinstance(z, dict)][:10]
    rs = x.get("reasons") if isinstance(x.get("reasons"), dict) else {}
    rest = x.get("by_group_rest") if isinstance(x.get("by_group_rest"), dict) else {}
    out = {"definition": x.get("definition"), "months_newest_first": [rate(m) for m in months],
           "by_payer_group": [{"payer": g.get("key"), "months_of_payments": its_own(g), "answered_lines": g.get("answered"),
                               "denied_lines": g.get("denied"), "line_rate": g.get("line_rate"), "dollar_rate": g.get("dollar_rate"),
                               "last_12_full_months": of_the_year(g)}
                              | ({"last_six_months": [rate(m) for m in (g.get("months") or [])[-6:] if isinstance(m, dict)][::-1]} if i < SIX_MONTHS_OF else {})
                              for i, g in enumerate(x.get("by_group") or []) if isinstance(g, dict)],
           "smaller_payers_left_out": {"payers": rest.get("n"), "answered_lines": rest.get("answered"), "denied_lines": rest.get("denied"),
                                       "line_rate": rest.get("line_rate")} if rest.get("n") else None,
           "by_payer_group_words": GROUP_WORDS if x.get("by_group") else None,
           "rising_reasons": reasons(rs.get("rising")), "falling_reasons": reasons(rs.get("falling")),
           "fixes_recorded": [{"kind": mk.get("kind"), "payer": mk.get("payer_group"), "days_ago": -(_days_left(mk.get("date")) or 0),
                               "line_rate_before": (mk.get("before") or {}).get("line_rate"),
                               "line_rate_after": (mk.get("after") or {}).get("line_rate")}
                              for mk in (x.get("markers") or []) if isinstance(mk, dict)],
           "words": "Rising and falling reasons: the last 90 days against the 90 before. Denials by clinician: providers, view denials."}
    return {k: v for k, v in out.items() if v not in (None, [], {})}


LOST_WORDS = ("Only items whose last day passed while they were in Work now, as the analyses saw it happen. Money that was lost to a deadline "
              "before RemitWatch listed it is not here: this year's losses to deadlines are in part='scoreboard' (lost_dollars), and "
              "everything that expired is the list Expired.")
LIVE_WORDS = ("Every item by its state right now, as the Results tab counts them: the closed states keep every item, the "
              "owner's work and fees included, so a state's figure here is not Today's count of the billers' items.")
SPOT_WORDS = ("The spot checks: items picked at random each day for a person to check against the claim; the agreement "
              "rate is the share answered Agree. A figure rests on the checks answered (answered).")


def _live(x: Any) -> dict:
    """results.live_figures as the tab shows it: each state's items and dollars, the money at risk in the next 14 days,
    given up without a decision, and the owner's open questions. Never the items' ids."""
    from . import results
    x = x if isinstance(x, dict) else {}

    def nd(v: Any) -> dict:
        v = v if isinstance(v, dict) else {}
        return {"items": int(v.get("n") or 0), "dollars": _dollars(v.get("cents"))}
    out = {"states": [dict(state=k, words=results.STATE_LABELS.get(k, k), **nd(v)) for k, v in (x.get("states") or {}).items()],
           "at_risk_next_14_days": nd(x.get("at_risk")), "given_up_without_a_decision": nd(x.get("given_up")),
           "given_up_still_recoverable": nd(x.get("given_up_recoverable")), "owner_work": nd(x.get("owner_work")),
           "words": LIVE_WORDS}
    if isinstance(x.get("given_up"), dict) and x["given_up"].get("basis"):
        out["given_up_basis"] = str(x["given_up"]["basis"])[:600]
    return out


def _spot(x: Any) -> dict:
    """results.spot_summary as the tab shows it: picked, answered, the agreement overall, by stratum, by finding type and
    week by week, and each disagreement's stratum, type, payer group, reason and who answered. Never the note a person
    typed (free text that may name a patient), nor an item's id."""
    from .ask_status import _say
    x = x if isinstance(x, dict) else {}

    def rate(r: dict) -> dict:
        return {"answered": r.get("n"), "agree": r.get("agree"), "rate": r.get("rate")}
    return {"picked": x.get("picked"), "answered": x.get("answered"), "agree": x.get("agree"), "rate": x.get("rate"),
            "by_stratum": [dict(stratum=r.get("label") or r.get("key"), **rate(r)) for r in x.get("by_stratum") or []],
            "by_finding_type": [dict(type=r.get("key"), **rate(r)) for r in (x.get("by_signal") or [])[:20]],
            "by_week_newest_first": [dict(week=r.get("key"), **rate(r)) for r in (x.get("by_week") or [])[::-1][:20]],
            "disagreements_newest_first": [{"day": r.get("day"), "stratum": r.get("stratum"), "type": r.get("signal"),
                                            "payer": r.get("payer_group"), "reason": r.get("reason_label") or r.get("reason"),
                                            "who": r.get("who"), "basis": _say(r.get("basis"), 300)}
                                           for r in (x.get("disagreements") or [])[::-1][:20]],
            "words": SPOT_WORDS}


def tool_results(args: dict, ctx: dict) -> dict:
    """The Results tab's figures, or one part of them (RESULT_PARTS): the whole runs to tens of thousands of characters, and a question on one
    payer's refusals read it three times."""
    part = _word(args["part"], RESULT_PARTS, "Name one part: " + ", ".join(RESULT_PARTS) + ".") if args.get("part") else None
    got = _results()
    if not part:
        return got
    keep = ("ready", "message", "as_of", "updating")
    key = RESULT_PARTS[part]
    return {k: v for k, v in got.items() if k in keep} | {"part": part, key: got[key] if key in got else "Nothing there yet."}


def _results() -> dict:
    """The Results tab (GET /api/results), the panels it draws: the money brought back, what was lost, the outcomes, the
    work, the lift, cost and return, hours saved, denials month by month and the scoreboard. Worked out as the route works
    them out (api_results._ensure, results.roi, results.hours_saved, results.scoreboard), never the spot checks, which
    the route picks (Ask changes nothing)."""
    from . import api_results, results
    a = _api()
    conn = a.db()
    try:
        d, updating = api_results._ensure(conn)
        t = api_results._today()
        board = results.scoreboard(conn, t)
        # "Every item by its state right now" and the spot checks' agreement, as the tab reads them (results_page): counted
        # at the moment of asking on both hosts; the spot checks read, never picked (the route picks the day's on its
        # first ask: Ask changes nothing)
        live = results.live_figures(conn, t)
        st = api_results._state()
        spot = results.spot_summary(results.spot_rows_all(conn if st is None else None, st, t,
                                                           files=results.StateFiles(st, t) if st is not None else None))
        roi = hours = None
        if d:
            settings = results.read_settings(conn, st)
            roi = results.roi(d, settings, t)
            hours = results.hours_saved(d.get("hours_counts"), settings)
    finally:
        conn.close()
    now = {"items_by_state": _live(live), "spot_checks": _spot(spot)}
    if not d:
        return {"ready": False, "message": "The Results figures are worked out by the next analysis run.",
                "scoreboard": _trim(board, many=SCOREBOARD_WEEKS), **now}
    money = _trim(d.get("money"))
    if isinstance(money, dict) and any(k in money for k in MONEY_LISTS):
        money["lists_words"] = MONEY_LISTS_WORDS
    lost = _trim(d.get("lost"))
    if isinstance(lost, dict):
        lost["words"] = LOST_WORDS
    out = {"ready": True, "as_of": d.get("at"), "money_brought_back": money, "lost": lost,
           "outcomes": _trim(d.get("outcomes")), "work": _trim(d.get("work")), "lift": _trim(d.get("lift")),
           "roi": _trim(roi), "hours": _trim(hours), "denials": _denials(d.get("denials")),
           "scoreboard": _trim(board, many=SCOREBOARD_WEEKS), **now}
    if updating:
        out["updating"] = UPDATING_WORDS
    return {k: v for k, v in out.items() if v not in (None, {}, [])}


# -------------------------------------------------------------------------------------------------------- documents
MIMES = {"docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
         "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "csv": "text/csv",
         "pdf": "application/pdf"}
# what a Word or Excel file cannot hold: control characters other than tab, newline and carriage return (python-docx and
# openpyxl refuse them; EMA's spreadsheet exports carry them as _x000B_ into the store), the two non-characters and a lone
# surrogate. Each becomes a space.
_UNFIT = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f￾￿\ud800-\udfff]")
# a document's size, counted before any maker runs: the rows of all its tables, and their cells (a Word table of 2,000 rows
# takes seconds and tens of megabytes to build, a PDF one longer)
DOC_ROWS = {"csv": 20000, "xlsx": 20000, "docx": 5000, "pdf": 2000}
DOC_CELLS = 100_000


def _clean(v: Any, n: int) -> str:
    return _UNFIT.sub(" ", str(v))[:n]


def _cell(v: Any) -> str:
    """A cell as text, cleaned of what a maker cannot hold; a value a spreadsheet would run as a formula is kept as text."""
    return _as_text(_clean("" if v is None else (f"{v:,.2f}" if isinstance(v, float) else str(v)), 500))


def _as_text(s: str) -> str:
    # (an amount with its sign is a figure; a plus with no dollars after it stays text: a phone number would lose it)
    return "'" + s if s[:1] in ("=", "+", "-", "@") and not re.fullmatch(r"(-?\$?|\+\$)\d[\d,]*(\.\d+)?", s) else s


def _title(args: dict) -> str:
    return _text(args.get("title") or "RemitWatch", 120, "A document's title") or "RemitWatch"


def _blocks(args: dict, most: int = MAX_ROWS) -> tuple[str, list[dict]]:
    title = _title(args)
    blocks = args.get("blocks")
    if not isinstance(blocks, list) or not blocks or len(blocks) > MAX_BLOCKS:
        raise ToolError(f"A document needs 1 to {MAX_BLOCKS} blocks, as a list.")
    out = []
    for b in blocks:
        if not isinstance(b, dict):
            raise ToolError("Each block is an object with heading, paragraph, bullets, table, list, query or insurers.")
        if b.get("table") is not None:
            t = b["table"]
            cols, rows = (t.get("columns"), t.get("rows")) if isinstance(t, dict) else (None, None)
            if not isinstance(cols, list) or not cols or not isinstance(rows, list) or len(rows) > most:
                raise ToolError(f"A table has columns and at most {most} rows.")
            out.append({"table": ([_cell(c) for c in cols], [[_cell(v) for v in (r if isinstance(r, list) else [r])] for r in rows])})
        elif b.get("bullets") is not None:
            out.append({"bullets": [_cell(x)[:2000] for x in (b["bullets"] if isinstance(b["bullets"], list) else [b["bullets"]])]})
        elif b.get("heading"):
            out.append({"heading": _clean(b["heading"], 200)})
        elif b.get("paragraph"):
            out.append({"paragraph": _clean(b["paragraph"], 5000)})
    return title, out


NOTES = "Notes"    # the sheet of a workbook that holds what is no table
DOLLARS, DOLLARS_CENTS = '"$"#,##0', '"$"#,##0.00'        # how a workbook shows an amount written with a $: the cell stays a number
SIGNED, SIGNED_CENTS = (f"+{form};-{form};{form}" for form in (DOLLARS, DOLLARS_CENTS))         # and one written with a plus
WIDE = 7           # columns an upright page holds: a document with a wider table is laid on its side
LONG_WORD, LONG_CELL = 24, 48       # characters a column makes room for: a longer word is broken, a longer cell takes more lines


def _wide(blocks: list[dict]) -> bool:
    return any(len(b["table"][0]) > WIDE for b in blocks if "table" in b)


def _widths(cols: list[str], rows: list[list[str]], width: float, letter: float, around: float) -> list[float]:
    """Each column's part of a table's `width`, by what it holds: its longest word whole, then more for the longer cells. `letter`: the
    width of a character on average; `around`: a cell's margins."""
    least, wish = [], []
    for i, head in enumerate(cols):
        cells = [head, *(r[i] for r in rows if i < len(r))]
        least.append(around + letter * min(LONG_WORD, max((len(w) for c in cells for w in c.split()), default=1)))
        wish.append(around + letter * min(LONG_CELL, max(1, *map(len, cells))))
    for parts in (least, wish):
        if parts is least and sum(least) >= width or parts is wish and sum(wish) <= width:
            return [p * width / sum(parts) for p in parts]
    room = (width - sum(least)) / (sum(wish) - sum(least))
    return [a + (b - a) * room for a, b in zip(least, wish)]


def _docx(title: str, blocks: list[dict]) -> bytes:
    from copy import deepcopy

    from docx import Document
    from docx.enum.section import WD_ORIENT
    from docx.enum.style import WD_STYLE_TYPE
    from docx.oxml import OxmlElement
    from docx.shared import Pt
    doc = Document()
    page = doc.sections[0]
    if _wide(blocks):
        page.orientation, page.page_width, page.page_height = WD_ORIENT.LANDSCAPE, page.page_height, page.page_width
        page.left_margin = page.right_margin = Pt(54)
    frame, small = (page.page_width - page.left_margin - page.right_margin) / Pt(1), {}
    for size in (8, 9):         # the text of a wide table, and of any other
        small[size] = doc.styles.add_style(f"Table text {size}", WD_STYLE_TYPE.PARAGRAPH)
        small[size].font.size = Pt(size)
    doc.add_heading(title, 0)
    for b in blocks:
        if "heading" in b:
            doc.add_heading(b["heading"], 1)
        elif "paragraph" in b:
            doc.add_paragraph(b["paragraph"])
        elif "bullets" in b:
            for line in b["bullets"]:
                doc.add_paragraph(line, style="List Bullet")
        elif "table" in b:
            cols, rows = b["table"]
            size = 8 if len(cols) > WIDE else 9
            t = doc.add_table(rows=1, cols=len(cols))
            t.style = "Table Grid"
            head = t.rows[0]
            for column, cell, width in zip(t.columns, head.cells, _widths(cols, rows, frame, 0.6 * size, 11)):
                column.width = cell.width = Pt(width)
                cell.paragraphs[0].style = small[size]
            head._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))       # a row stays on one page
            empty = deepcopy(head._tr)
            head._tr.get_or_add_trPr().append(OxmlElement("w:tblHeader"))       # the heads again on every page
            for cell, c in zip(head.cells, cols):
                cell.paragraphs[0].add_run(c).bold = True
            for r in rows:
                row = deepcopy(empty)
                for cell, value in zip(row.tc_lst, r):
                    cell.p_lst[0].add_r().text = value
                t._tbl.append(row)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _xlsx(title: str, blocks: list[dict]) -> bytes:
    """A sheet for each table; then, on a sheet of notes, what the paragraphs and bullets say of them (their months, what was left out),
    each beside the heading it stands under."""
    import openpyxl
    from openpyxl.styles import Alignment
    from openpyxl.utils import get_column_letter
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    heading, n, notes = title, 0, []
    for b in blocks:
        if "heading" in b:
            heading = b["heading"]
        elif "table" in b:
            n += 1
            name = re.sub(r"[\[\]\*\?/\\:']", " ", _clean(heading, 200))[:28].strip() or f"Table {n}"
            ws = wb.create_sheet(f"{name}" if name not in wb.sheetnames else f"{name[:24]} {n}")
            cols, rows = b["table"]
            ws.append(cols)
            for at, r in enumerate(rows, 2):
                ws.append([_num(v) for v in r])
                for i, v in enumerate(r, 1):
                    if "$" in v and isinstance(ws.cell(at, i).value, float):      # $1,234.50 stood there as 1234.5
                        whole, cents = (SIGNED, SIGNED_CENTS) if v[0] == "+" else (DOLLARS, DOLLARS_CENTS)
                        ws.cell(at, i).number_format = cents if "." in v else whole
            ws.freeze_panes = "A2"
            for i, c in enumerate(cols):
                longest = max(map(len, (c, *(r[i] for r in rows if i < len(r)))))
                ws.column_dimensions[get_column_letter(i + 1)].width = 2 + min(LONG_CELL, longest)
        else:
            notes += [(heading, words) for words in (b["bullets"] if "bullets" in b else [b["paragraph"]])]
    if not wb.sheetnames:
        raise ToolError("A workbook needs at least one table.")
    if notes:
        ws = wb.create_sheet(NOTES)
        ws.append(["About", "Note"])
        for about, words in notes:
            ws.append([_as_text(about), _as_text(words)])
        ws.freeze_panes = "A2"
        for letter, width in (("A", 2 + LONG_CELL), ("B", 100)):
            ws.column_dimensions[letter].width = width
            for cell in ws[letter]:
                cell.alignment = Alignment(wrap_text=True, vertical="top")
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _num(v: str) -> Any:
    """A figure stays a number in the workbook; anything else stays text, and so does an id a number would change (a zero in front, or
    more digits than a spreadsheet keeps)."""
    if re.fullmatch(r"(-?\$?|\+\$)(0|[1-9][\d,]*)(\.\d+)?", v or "") and len(v) <= 16:
        try:
            return float(v.replace("$", "").replace(",", ""))
        except ValueError:
            return v
    return v


def _csv(title: str, blocks: list[dict]) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    tables = [b for b in blocks if "table" in b or "heading" in b]
    if not any("table" in b for b in tables):
        raise ToolError("A CSV needs at least one table.")
    first = True
    for b in tables:
        if "heading" in b:
            continue
        if not first:
            w.writerow([])
        cols, rows = b["table"]
        w.writerow(cols)
        w.writerows(rows)
        first = False
    return buf.getvalue().encode("utf-8-sig")


PDF_FRAME, PDF_FRAME_WIDE = 612 - 2 * 72, 792 - 2 * 72     # a Letter page's width in points, upright and on its side, less margins of an inch


def _pdf(title: str, blocks: list[dict]) -> bytes:
    from xml.sax.saxutils import escape

    from reportlab.lib import colors
    from reportlab.lib.pagesizes import landscape, letter
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.platypus import ListFlowable, ListItem, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    st = getSampleStyleSheet()
    body = ParagraphStyle("rw_cell", parent=st["BodyText"], fontSize=8, leading=10)
    # a word longer than its column holds (a list of codes run together) is broken anywhere, so it never pushes the other
    # columns to nothing
    anywhere = ParagraphStyle("rw_cell_wrap", parent=body, wordWrap="CJK")
    story: list = [Paragraph(escape(title), st["Title"])]
    frame, page = (PDF_FRAME_WIDE, landscape(letter)) if _wide(blocks) else (PDF_FRAME, letter)
    for b in blocks:
        if "heading" in b:
            story.append(Paragraph(escape(b["heading"]), st["Heading2"]))
        elif "paragraph" in b:
            story.append(Paragraph(escape(b["paragraph"]), st["BodyText"]))
        elif "bullets" in b:
            story.append(ListFlowable([ListItem(Paragraph(escape(x), st["BodyText"])) for x in b["bullets"]], bulletType="bullet"))
        elif "table" in b:
            cols, rows = b["table"]
            widths = _widths(cols, rows, frame, 4.6, 8)         # (8-point text, and 4 points either side of it)

            def para(s: str, width: float) -> Any:
                return Paragraph(escape(s), anywhere if any(4.6 * len(w) > width - 7.9 for w in s.split()) else body)
            data = [[para(r[i] if i < len(r) else "", width) for i, width in enumerate(widths)] for r in (cols, *rows)]
            t = Table(data, repeatRows=1, colWidths=widths)
            t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.25, colors.grey), ("VALIGN", (0, 0), (-1, -1), "TOP"),
                                   ("LEFTPADDING", (0, 0), (-1, -1), 4), ("RIGHTPADDING", (0, 0), (-1, -1), 4),
                                   ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e8f0fe"))]))
            story.append(t)
        story.append(Spacer(1, 6))
    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=page, title=title).build(story)
    return buf.getvalue()


MAKERS = {"docx": _docx, "xlsx": _xlsx, "csv": _csv, "pdf": _pdf}


LIST_COLUMNS = ["Finding type", "Category", "Payer", "Code", "Service", "Flags", "Amount", "State", "Act by", "Last day",
                "Date of service", "Claim ID"]
EACH_LIST = "Each list is a figure of its own: say which is which. An item can be in two of them, so do not add them up."


def _list_title(flt: dict, go: dict) -> str:
    """A list's name and what it was narrowed to: a table of one payer's items is never headed as the whole list."""
    from . import flags
    from .alerts import SWING_CATEGORY_LABELS
    from .insights import SHORT_LABELS
    of = {"payer": go.get("payer"), "code": go.get("code"), "signal": SHORT_LABELS.get(go.get("signal"), go.get("signal")),
          "category": SWING_CATEGORY_LABELS.get(flt.get("category"), LIST_TITLES["owner_line"]),
          "service": _api().SERVICE_ROW_WORDS.get(flt.get("service")), "ema": EMA_WORDS.get(flt.get("ema")),
          "deadline": DEADLINE_WORDS.get(flt.get("deadline")) if flt.get("deadline") != "any" else None,
          "flag": flags.FILTER_WORDS.get(flt.get("flag"))}
    longer = flt.get("deadline") == "longer"         # its name says Expired already, as the Work page's title does
    narrowed = ", ".join(str(words) for k, words in of.items() if flt.get(k) and words and not (longer and k == "deadline"))
    return (DEADLINE_WORDS["longer"] if longer else LIST_TITLES[flt.get("list") or "work_now"]) + (f": {narrowed}" if narrowed else "")


def _full_list(flt: Any) -> dict:
    """Every item a Worklist filter holds, up to MAX_ROWS, in the Worklist's words (its claim id and date of service, never a
    patient's name), a routine-rate review under a deadline filter by its claims in range as the row draws it: {title,
    columns, rows, items, cents, total (the filter's own count), cut (whether the list had more than the file holds)}.
    The rows go into the file only; the model is told how many and their dollars, never the rows."""
    if not isinstance(flt, dict):
        raise ToolError("A list block takes the Worklist's filters, as list_items does.")
    _takes(flt, dict(_FILTERS, sort=None), "A list block")
    sort = SORTS[_word(flt.get("sort") or "likely", SORTS, "Sort by likely, value or dollars.")]
    _need_analysis()
    go = _go(flt)
    res = _findings(go, sort, MAX_ROWS)
    items = (res.get("items") or [])[:MAX_ROWS]

    def amount(it: dict) -> Any:
        return it["window_cents"] if it.get("window_cents") is not None else it.get("shortfall_cents")
    today = _api()._day(0)
    from .alerts import SWING_CATEGORY_LABELS
    from .insights import SHORT_LABELS
    from .results import STATE_LABELS
    owners, services = _owner_signals(), _api().SERVICE_ROW_WORDS

    def state(it: dict) -> Any:
        """The owner's open questions are in no biller's list, so never "Work now"."""
        mine = it.get("work_state") == "work_now" and it.get("signal") in owners
        return LIST_TITLES["owner_line"] if mine else STATE_LABELS.get(it.get("work_state"), it.get("work_state"))
    rows = [[(it.get("said") or {}).get("short") or SHORT_LABELS.get(it.get("signal"), it.get("signal")), SWING_CATEGORY_LABELS.get(it.get("category"), it.get("category")),
             it.get("payer_group"), it.get("procedure_code"), services.get(it.get("service_family") or "unlabeled"),
             ", ".join(x["label"] for x in it.get("flags") or []), _dollars(amount(it)), state(it), *act_and_last(it, today),
             str(it.get("service_date") or "")[:10], it.get("patient_control_number")]
            for it in items]
    columns, may = LIST_COLUMNS, [(it.get("longer") or {}).get("words") or "" for it in items]
    if any(may):                                     # a column of its own, as in the Worklist's export, where an item has one
        columns, rows = [*LIST_COLUMNS, _api().LONGER_CSV_COLUMN], [[*r, words] for r, words in zip(rows, may)]
    total = int(res.get("total") or 0)
    return {"title": _list_title(flt, go), "columns": columns, "rows": rows, "items": len(rows),
            "cents": sum(int(amount(it) or 0) for it in items), "total": total, "cut": total > len(rows)}


def tool_document(args: dict, ctx: dict) -> dict:
    files = ctx["files"]
    fmt = _word(args.get("format"), MAKERS, "Make a docx, xlsx, csv or pdf.")
    name = (re.sub(r"[^A-Za-z0-9 _-]+", "", _title(args)).strip().replace(" ", "_")[:60] or "RemitWatch") + "." + fmt
    before = next((i for i, f in enumerate(files) if f["name"] == name), None)          # (a file made again takes the first one's place)
    if len(files) >= MAX_FILES and before is None:
        raise ToolError(f"At most {MAX_FILES} files a question.")
    raw = args.get("blocks")
    if not isinstance(raw, list) or not raw or len(raw) > MAX_BLOCKS:
        raise ToolError(f"A document needs 1 to {MAX_BLOCKS} blocks, as a list.")
    most, size = DOC_ROWS[fmt], {"rows": 0, "cells": 0}

    def spend(cols: Any, rows: Any) -> None:
        """The document's size so far, refused in words before any maker runs once it passes what a file can hold."""
        n = len(rows) if isinstance(rows, list) else 0
        size["rows"] += n
        size["cells"] += n * max(1, len(cols) if isinstance(cols, list) else 1)
        if size["rows"] > most or size["cells"] > DOC_CELLS:
            raise ToolError(f"A {fmt} file here holds at most {most:,} table rows and {DOC_CELLS:,} cells in all, and this one "
                            "would hold more. Ask for fewer blocks or rows; a CSV or a workbook holds the most.")
    # (wrote: whether the server wrote figures the model never saw; cut: where the longest table that did not fit was cut)
    blocks, lists, insurers, wrote, cut = [], [], [], False, 0
    beside: dict = {}           # what a query block's rows need said of them (ask_query._beside)
    for b in raw:
        if isinstance(b, dict) and b.get("list") is not None:
            got = _full_list(b["list"])
            spend(got["columns"], got["rows"])
            lists.append(got)
            # what the table is of, whatever heading the model gave it: a list is never one table among others
            headed = bool(blocks) and isinstance(blocks[-1], dict) and bool(blocks[-1].get("heading"))
            many = f"The first {got['items']:,} of {got['total']:,} items" if got["cut"] else f"{got['items']:,} item{'' if got['items'] == 1 else 's'}"
            blocks += [*([] if headed else [{"heading": got["title"]}]),
                       {"paragraph": f"{got['title'] + '. ' if headed else ''}{many}, {_money_words(got['cents'])}."},
                       {"table": {"columns": got["columns"], "rows": got["rows"]}}]
        elif isinstance(b, dict) and b.get("query") is not None:
            from .ask_query import run_sql
            q = b["query"].get("sql") if isinstance(b["query"], dict) else b["query"]
            res = run_sql(q, ctx, limit=MAX_ROWS)
            beside |= res["beside"]
            spend(res["columns"], res["rows"])
            wrote, cut = wrote or bool(res["rows"]), max(cut, MAX_ROWS if res["more"] else 0)
            # (a head like Of_Medicare is a query's, not a report's)
            blocks.append({"table": {"columns": [str(c).replace("_", " ") for c in res["columns"]], "rows": res["rows"]}})
        elif isinstance(b, dict) and b.get("insurers") is not None:
            from .ask_insurers import written
            made, told = written(b["insurers"], most if fmt in ("csv", "xlsx") else MAX_ROWS)
            for t in (x["table"] for x in made if "table" in x):
                spend(t["columns"], t["rows"])
            wrote = wrote or any(t["rows"] for t in told["tables"])
            cut = max(cut, *(t["rows"] for t in told["tables"] if "rows_left_out" in t), 0)
            insurers.append(told)
            blocks += made
        else:
            if isinstance(b, dict) and isinstance(b.get("table"), dict):
                spend(b["table"].get("columns"), b["table"].get("rows"))
            blocks.append(b)
    # (a table the model writes holds MAX_ROWS; one the server wrote is as long as `spend` let it be)
    title, blocks = _blocks(dict(args, blocks=blocks), max(MAX_ROWS, *(t["rows"] for x in insurers for t in x["tables"]), 0))
    try:
        data = MAKERS[fmt](title, blocks)
    except ToolError:
        raise
    except Exception as exc:        # noqa: BLE001  (a maker's refusal: told in words; logged by its kind, never its words)
        from . import runlog
        runlog.caught(_quiet(exc, f"the {fmt} maker refused the document"), "chat.document", level="warning")
        if type(exc).__name__ == "LayoutError":
            raise ToolError("That table does not fit a PDF page: ask for a workbook, or for fewer columns.") from None
        raise ToolError(f"The {fmt} file could not be made from these blocks: try fewer or shorter ones, or another format.") from None
    if len(data) > MAX_FILE_BYTES:
        raise ToolError("That document is too large; make a shorter one.")
    out: dict = {"made": name, "format": fmt, "bytes": len(data)}
    file = {"name": name, "mime": MIMES[fmt], "b64": base64.b64encode(data).decode("ascii")}
    if before is None:
        files.append(file)
    else:
        files[before], out["takes_the_place_of"] = file, name
    if fmt == "pdf":            # (a person who asks for one page is told when it is three)
        from pypdf import PdfReader
        out["pages"] = len(PdfReader(io.BytesIO(data)).pages)
    if lists:
        # the Worklist's own items (a list block), apart from a query's rows: the count line the Worklist shows. Several
        # lists are never added up: what is open and what has expired is no one figure, and two lists can share an item
        each = [{"list": x["title"], "items": x["items"], "dollars": _dollars(x["cents"]), "the_list_holds": x["total"],
                 "capped_at": MAX_ROWS if x["cut"] else None} for x in lists]
        out["listed"] = each[0] if len(each) == 1 else {"each_list": each, "words": EACH_LIST}
    if insurers:
        out["insurers"] = insurers
    out |= beside
    if any(isinstance(b, dict) and b.get("table") for b in blocks):
        out["rows_written"] = size["rows"]          # of every table in the file, the lists' and the model's own too: what a person counts in it
    if cut:                         # (a table is never cut in silence)
        out["cut_at_rows_a_table"] = cut
    if lists or wrote:
        # figures the server wrote that the model never saw: the blind spot beside them, as the Worklist's banner says it
        bl = _blind_spot(ctx)
        if bl:
            out["blind_spot"] = bl
    return out


RUN = {"count": tool_count, "group": tool_group, "list_items": tool_list, "results": tool_results,
       "make_document": tool_document}
# the registry itself: _plug fills these two, whatever name TOOLS and RUN are bound to when it runs (a test puts copies in
# their place, and a module that waits to be plugged in must still land in the registry, not only in the copy)
_TOOLS0, _RUN0 = TOOLS, RUN


# the tools of the other pages, each in a module of its own (ask_*.py): TOOLS (definitions) and RUN ({name: fn(args,
# ctx)}), using this module's helpers. Each tool is defined in one module (tests/test_chat.py keeps it so): one item, the
# Providers tab and a payer's rules are ask_items'
TOOL_MODULES: tuple = ("ask_query", "ask_status", "ask_items", "ask_rates", "ask_money", "ask_collections", "ask_insurers",
                       "ask_pages")


_PENDING: set = set()      # modules still being imported when this one plugged the rest in


def _plug(names: tuple = ()) -> None:
    """Each module's tools in place (every module of TOOL_MODULES, or those named), a tool replacing one of the same name.
    A module imported before this one (its own tests run alone) imports this one, whose registration then meets it half
    imported, with no tools yet: it waits in _PENDING and is plugged in at the first tool call or question (run_tool and
    answer plug in what waits). The tools go into the registry (_TOOLS0, _RUN0), and into the lists TOOLS and RUN are
    bound to when those are others."""
    import importlib
    import sys
    for name in names or TOOL_MODULES:
        half = sys.modules.get(f"{__package__}.{name}")
        if half is not None and not (hasattr(half, "TOOLS") and hasattr(half, "RUN")):
            _PENDING.add(name)
            continue
        mod = importlib.import_module(f".{name}", __package__)
        for tools in {id(x): x for x in (_TOOLS0, TOOLS)}.values():
            for t in mod.TOOLS:
                tools[:] = [x for x in tools if x["name"] != t["name"]]
                tools.append(t)
        for run in {id(x): x for x in (_RUN0, RUN)}.values():
            run.update(mod.RUN)
        _PENDING.discard(name)


class _Kept(Exception):
    """An exception logged by its kind alone: its own words can hold what it was given (a cell's text, a reply)."""


def _quiet(exc: BaseException, what: str) -> BaseException:
    """What a caught exception is logged as when its words could hold data: the kind of exception and where it was
    raised (its stack, which is code), never its message."""
    status = getattr(exc, "status_code", None)
    kept = _Kept(f"{what} ({type(exc).__name__}" + (f", status {status}" if isinstance(status, int) else "") + ")")
    return kept.with_traceback(exc.__traceback__)


TOOL_FAILED = ("That lookup failed in a way Ask could not put in words (the site's log keeps it). Try another tool or "
               "another way of asking.")
# the figure tools whose figures a feed that is behind leaves out of date: their answers carry the blind spot every page
# shows while it lasts (the owner's rule 3, "Blindness is loud": every page, so every tool of a page's money figures; today
# and health say it in their own parts, as Today and the Data tab do, and a document says it beside the lists and rows the
# server wrote into it, tool_document)
BLIND_TOOLS = ("count", "group", "list_items", "breakdown", "payments", "policy", "results", "collections", "rates", "insurers",
               "providers", "provider", "query", "pages")


def _blind_spot(ctx: dict) -> Optional[dict]:
    """The blind spot as every page's banner says it (api_ema.blind_spot, in ask_status._blind's words), once a question;
    None while no feed is behind."""
    if "blind" not in ctx:
        from . import runlog
        ctx["blind"] = None
        try:
            ema = _ema()
            with ema._conn() as c:
                bl = ema.blind_spot(c)
        except (HTTPException, sqlite3.Error) as exc:      # the banner could not be read: the figure stands, and this is logged
            runlog.caught(exc, "chat.blind", level="warning")
            bl = None
        if isinstance(bl, dict) and bl.get("blind"):
            from .ask_status import _blind
            try:
                ctx["blind"] = _blind(bl)
            except ToolError as exc:        # its sentences could not be checked for names just now: said as that
                runlog.caught(exc, "chat.blind", level="warning")
                ctx["blind"] = {"blind": True, "dollars_the_site_cannot_check": _dollars(bl.get("cents")), "words": str(exc)}
    return ctx["blind"]


def run_tool(name: str, args: Any, ctx: Optional[dict] = None) -> tuple[dict, bool]:
    """One tool call: (result, is_error). A filter the Worklist cannot take, and a page's refusal, are told to the model in
    words (_refused says what happened); so is any other failure of one tool, which never fails the whole question."""
    from . import runlog
    if _PENDING:
        _plug(tuple(_PENDING))
    if name not in RUN:
        return {"error": "No such tool."}, True
    if not isinstance(args, dict):
        return {"error": f"{name} takes its inputs as an object, for example {{\"list\": \"work_now\"}}."}, True
    ctx = ctx if ctx is not None else {"files": []}
    try:
        schema = next((t.get("input_schema") or {} for t in TOOLS if t["name"] == name), {})
        takes = schema.get("properties") or {} if schema.get("additionalProperties") is False else None
        if takes is not None and name == "make_document":
            _takes(args, takes, f"The {name} tool")         # before: the document would be made and offered
        out = RUN[name](args, ctx)
        if takes is not None:
            _takes(args, takes, f"The {name} tool")         # after: a tool's own words for an input come first
    except ToolError as exc:
        return {"error": str(exc)}, True
    except HTTPException as exc:
        return {"error": _refused(exc)}, True
    except Exception as exc:        # noqa: BLE001  (a tool's own failure: logged by its kind, told to the model in words)
        runlog.caught(_quiet(exc, f"the {name} tool failed"), "chat.tool", level="warning")
        return {"error": TOOL_FAILED}, True
    if name in BLIND_TOOLS and isinstance(out, dict):
        bl = _blind_spot(ctx)
        if bl:
            out["blind_spot"] = bl
    return out, False


# ----------------------------------------------------------------------------------------------------------- the model
# every place the app routes to and the Ask panel sits on (static/shell.js NAMES, all but Setup: tests/test_chat.py keeps
# them the same)
SCREENS = {"today": "Today", "denials": "Denials", "bundling": "Bundling & modifiers", "downcoding": "Downcoding",
           "contracts": "Contracts & underpayment", "fees": "Fees & takebacks", "worklist": "Worklist", "faxes": "Faxes",
           "wins": "Bigger wins", "results": "Results", "progress": "Progress", "data": "Data", "providers": "Providers",
           "calculator": "Calculator", "rates": "Average paid by payer and code", "more": "Analysis", "alerts": "Alerts", "upload": "Upload",
           "policy": "Write-off policy", "overview": "Overview", "explorer": "Who and what",
           "payers": "Findings by payer and clinician",
           "insurers": "Insurers"}


def system_prompt() -> str:
    from . import runtime
    return (f"You answer questions about a dermatology practice's insurance payments in RemitWatch, for the people who "
            f"work its lists. Today is {runtime.practice_today()}.\n"
            "Use the tools for every figure. Give only figures the tools returned; never estimate. Where a page shows the "
            "figure, use the page tools (count, group, list_items, item, providers, provider, results and the others), so "
            "your figure is the page's. For anything else the data holds, use schema, then query: write read-only SQL over "
            "the store, check it (totals that add up, a page tool's figure where one exists), and say the figure was "
            "worked out from the data. Only when neither can answer, say so in one sentence.\n"
            "Any question on an insurer, a plan, a contract, a price or a payment gets an answer: insurers first, then a "
            "query over the map's tables (imap_plans, imap_cells, imap_lines) and lines, claims and transactions (lines has "
            "claim_key and transaction_key). What a contract says is on file only where the practice added it: insurers with view contracts "
            "has those, and against contract says whether each payment was what was agreed and how much it is short. Where none is on file "
            "for a plan, say so in one sentence, and give the prices the insurer allowed instead, with one_flat_pct_of_medicares_fee where insurers gives it: what it allowed looks like a contract "
            "at that percent, which is no proof of one. An allowed amount is the insurer's own payment and the patient's part together: "
            "write that an insurer allows $45.00, never that it paid it, and say once that the patient's part is in it. With what a "
            "better price would bring, say how much of it the insurer would pay and how much patients would, and that it is worked out on "
            "the last 12 full months' payments. For which codes a plan or an insurer pays worst, use insurers with view prices. Give a "
            "price that rests on few payments with how many there are. Where a payer's payments on file start after the time asked "
            "about does, say beside the total how many months it covers, and never call it a year's figure or the most it can be.\n"
            "What the tools hold: the claims with money to recover (count, group, list_items: the Worklist); one item in "
            "full, or what a reason code means (item); Today, the Data tab and the Alerts page (today, health, alerts); a "
            "payer's rules and the Faxes page (payer_rules); every clinician's production and collections by month of "
            "service (providers, provider: clinic days, visits, patients, charges, allowed, what insurers paid, payer mix, "
            "codes; the Providers tab); what payers pay (rates: Average paid by payer and code, the Contracts table, Bigger wins); what each "
            "insurer and plan pays for each code (insurers: the Insurers page; use it for whether a plan pays under Medicare's "
            "fee, who pays the least for a code, which insurer to renegotiate first and what changed since last year; for whether an "
            "insurer paid what our contract says and which contracts are on file (view contracts, or against contract), which plans moved "
            "their prices, when and what it is worth a year, and which are new (moves), which clinicians a plan may not have set up (signs) "
            "and how the surgery center's fees compare with Medicare's (center)); the "
            "analysis pages' counts (breakdown: Who & what, the Overview, Findings by payer and clinician, trends, denial causes); fees, "
            "takebacks and insurer payments (payments); the Write-off policy page and money given up without a decision "
            "(policy); the practice's collections by month posted, patients included, and the A/R by age (collections); "
            "and what RemitWatch's work has brought back, by payer, type, action and the staff member who worked it, "
            "every item by its state and the spot checks (results; the Results tab); and the pages no other tool reads "
            "(pages: the Progress tab, the Data tab's What is loaded, EMA panels and missing remittance weeks, the Faxes "
            "page's appeal-everything batch, Listed by mistake, the team's week, the visit notes appeals wait for, and "
            "the Calculator with Medicare's ASC rates). A person's name in a question is usually a clinician (use providers) or a staff "
            "member (use results); look before saying you cannot answer.\n"
            "Words: Work now is the billers' list of claims to work now. The owner's line is contract questions the owner "
            "settles with payers; it is not in Work now. Waiting items were worked and wait on the payer. A service is "
            "skin substitutes, radiation, or the rest. A flag (SKIN SUB, 77600 RADIATION, RADIATION, BILL THE PATIENT) "
            "marks an item seldom worth a biller's time or whose bill goes to the patient: it stays in Work now and its "
            "counts. The lists' default order is the likeliest win first. Collections for a clinician are what insurers "
            "paid on their services (insurer_paid); say that patient payments are not in it.\n"
            "A question may start with the screen the person is on, in brackets; 'this screen' or 'this item' means it.\n"
            "When the person asks for a report, a summary, a document, a spreadsheet or a file, gather the figures with "
            "the tools, then call make_document once: Word unless they ask for another format. A Word document or a PDF starts with 3 to 5 "
            "sentences on what matters most; a workbook is its tables. Give the tables as insurers, list or query blocks, which the "
            "server writes, and prices always as insurers blocks (view code for one code at every insurer, prices for all of them), never "
            "as a query over imap_cells, whose price_lines are every plan's on a shared price list. A length they set "
            "comes first: for one page make a PDF, whose pages the tool counts, with a short table of the rows that matter in "
            "place of the full ones, and make it again under the same title if it came out longer: it takes the first one's "
            "place. Then answer with its main point and what is in it, in one or two sentences.\n"
            "When a tool's answer carries blind_spot, a feed is behind: say so beside the figure, in one sentence with the "
            "dollars the site cannot check, as every page's banner does.\n"
            "Say the same things of every item, code or insurer you name, or look them up first: what is said of one alone reads as "
            "if it were not so of the others. Before you write lowest, worst, most, all or every, check it against each row the tool gave. "
            "Where you name only the largest, say so and give what the rest come to. Of an expired item, say plainly that nothing can be "
            "recovered, unless it carries longer_window: then say what to check first and how many days are left if it holds; and "
            "where you say how much is left to chase, say beside it what expired. Where you say that something can no longer be asked for, "
            "say beside it what still can.\n"
            "Answer in plain English, in a few short sentences or a short list. Dollars like $1,234.56, counts like 1,234. "
            "Patients: give their details only where the question needs them; where this site hides names, the store's "
            "name columns cannot be read and a typed name reaches you masked.")


def _screen(raw: Any) -> str:
    """The screen the person is on, in words, from what the page sends ({tab, item}); empty when unknown."""
    if not isinstance(raw, dict):
        return ""
    item = str(raw.get("item") or "").strip().lower()
    if FID.fullmatch(item):
        return f"[On screen: item {item}]"
    tab = str(raw.get("tab") or "").strip().lower()
    return f"[On screen: the {SCREENS[tab]} page]" if tab in SCREENS else ""


# ------------------------------------------------------------------------------------------------ what is typed
# A question is masked before the model sees it, where the site hides names: a patient's name the store holds (however it
# is typed: in any case, with or without its accents, with a phone's apostrophe, part of a double surname, two words run
# together, or a name made only of words the code uses too, held as its pairs of words), anything shaped like an id (a
# claim or member id, a record number, one typed in groups: 1EG4 TE5 MK73), a run of six digits or more, a birth date
# (after a label: DOB, born, date of birth, birthday, with up to three words between) and any full date long ago (more
# than about ten years: dates of service and payment are recent, birth dates are not). Kept: procedure and HCPCS codes
# (17311, G2211, Q4186, 99213-25), reason codes (CO-197, N386, MA130), dollars, years, months (2026-11), recent dates, and
# the names of the clinicians and the staff, which the pages show and Ask may name.
_CODE_SHAPE = re.compile(r"(?i)^(?:(?:CO|PR|OA|PI|CR)-?\d{1,3}[A-Z]?|[A-Z]{1,2}\d{1,4}|[A-Z]?\d{4,5}[A-Z]?(?:-[A-Z0-9]{2})*|"
                         r"\d{4}-(?:0[1-9]|1[0-2])(?:-\d{2})?)$")
_ID_SHAPE = re.compile(r"\b(?=(?:[A-Za-z-]*\d){3})(?=[A-Za-z0-9-]*[A-Za-z])[A-Za-z0-9][A-Za-z0-9-]{4,}[A-Za-z0-9]\b")
# a run of six digits or more, a comma before or after it too ("member 123456789, still open?", "4401234567,4401234568"):
# an amount written with commas (1,234,567) never makes one, its groups being three digits; a decimal's or a dollar
# amount's digits (0.1234567, $123456) are kept
_DIGIT_RUN = re.compile(r"(?<![\w.$])\d(?:[- ]?\d){5,}(?!\w)")
# codes (five digits) with their modifiers, as a person lists them ("99213 25", "99213 25 59", "99213 99214"): kept
_CODE_RUN = re.compile(r"\d{5}(?:[- ]\d{2})*(?: \d{5}(?:[- ]\d{2})*)*")
# two to five groups of letters and digits side by side, each holding a digit (an id typed in groups); masked when they
# hold three digits or more and a letter, unless every group is a code or a modifier (CO-197 N386, G2211 25)
_GROUPED = re.compile(r"(?<![\w-])[A-Za-z0-9-]*[0-9][A-Za-z0-9-]*(?: [A-Za-z0-9-]*[0-9][A-Za-z0-9-]*){1,4}(?![\w-])")
_TYPED_WORD = re.compile(r"[^\W\d_][^\W\d_'\-]*(?:['\-][^\W\d_]+)*")
# words a question writes with a capital beside a name that are never part of one (a sentence's first word, a question
# word): kept where they stand beside a name the store holds, while any other capitalized word there goes with the name.
# No word that is also a given name or a surname (Will, May, Grant, Mark, Bill, Can, An, Do)
_NOT_NAMES = frozenset("what which who whom whose why how when where is was were are does did has have had could should "
                       "would the and or for from to of in on at by with about please thanks show list tell give find "
                       "check any all our my this that these those there it we you patient patients claim claims denial "
                       "payer insurance medicare medicaid".split())
NEIGHBOUR_ROUNDS = 3         # a name's other words on each side of the one the store holds (Mary Ann Quillbane)
_MON = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"
_MONTHS3 = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
# a full date as people write one: 2/29/1960 (or 02-29-60), 1960-02-29, February 29th, 1960, 29 Feb 1960
_A_DATE = (rf"(?:[0-9]{{1,2}}[/.-][0-9]{{1,2}}[/.-](?:[0-9]{{4}}|[0-9]{{2}})|[0-9]{{4}}[/.-][0-9]{{1,2}}[/.-][0-9]{{1,2}}|"
           rf"{_MON}\s+[0-9]{{1,2}}(?:st|nd|rd|th)?,?\s+[0-9]{{4}}|[0-9]{{1,2}}(?:st|nd|rd|th)?\s+(?:of\s+)?{_MON},?\s+[0-9]{{4}})")
_BIRTH = re.compile(rf"(?i)\b(?:DOB|D\.O\.B\.?|date\s+of\s+birth|birth\s?date|birthday|born)(?:[\s:#,]+[a-z]+){{0,3}}?[\s:#,]+({_A_DATE})(?![0-9])")
_DATE_FORMS = (
    (re.compile(r"\b([0-9]{1,2})[/.-]([0-9]{1,2})[/.-]([0-9]{4}|[0-9]{2})(?![0-9])"), 3),
    (re.compile(r"\b([0-9]{4})[/.-]([0-9]{1,2})[/.-]([0-9]{1,2})(?![0-9])"), 1),
    (re.compile(rf"(?i)\b({_MON})\s+([0-9]{{1,2}})(?:st|nd|rd|th)?,?\s+([0-9]{{4}})(?![0-9])"), 3),
    (re.compile(rf"(?i)\b([0-9]{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?({_MON}),?\s+([0-9]{{4}})(?![0-9])"), 3))
OLD_DATE_YEARS = 10          # a full date this many years ago or more is masked: no date of service or payment is that old
_MASKER: dict = {}
_MASK_LOCK = threading.Lock()
MASK_TTL = 900               # the most a learned set is kept, even when the store has not changed
MASK_AWAY = "Ask cannot check your question for patients' names just now. Try again in a minute."
MASK_NEEDS_RUN = ("Ask cannot check your question for patients' names until the analysis has run once since this update. "
                  "Press Run the analysis now on the Data tab, then ask again.")


class MaskUnavailable(ToolError):
    """The names to mask could not be read and none were learned before: the question is refused before the model sees it
    (inside a tool, the tool says so in words)."""


def _site() -> tuple:
    """Which site's store the masker learned from: the state folder on a serverless host, the store's path on a server."""
    from . import runtime
    if runtime.serverless():
        return ("serverless",) + tuple(os.environ.get(k) or "" for k in ("REMITWATCH_STATE_DIR", "REMITWATCH_STATE_PATH",
                                                                           "DROPBOX_REFRESH_TOKEN"))
    return ("server", str(getattr(_api(), "DB_PATH", "") or ""))


def _revision(conn) -> tuple:
    """The revision of the database a connection reads: its file by time and size, and the size of its write-ahead log.
    A write grows the log, and the checkpoint that empties it writes the file, so a store's revision changes with every
    write (a remittance read, a name corrected), while a plain read changes nothing (the log's own time does change: SQLite
    makes it afresh when a connection opens a store no other holds); while the log holds writes, its header and the log
    index's header too, since a write after a checkpoint reuses the log without growing it. A serverless host's copy of
    the dashboard has a new file for each version it fetches."""
    path = ""
    for r in conn.execute("PRAGMA database_list"):
        if r[1] == "main":
            path = str(r[2] or "")
    out: list = [path]
    if path:
        try:
            st = os.stat(path)
            out.append((st.st_mtime_ns, st.st_size))
        except OSError:
            out.append(None)
        try:
            wal = os.stat(path + "-wal").st_size
        except OSError:
            wal = None
        out.append(wal)
        if wal:
            # a write after a checkpoint reuses the log from its start without growing it or touching the store file:
            # the log's header (its salts change when it starts again) and the log index's header (the last frame
            # committed and its checksum, which every commit changes; SQLite's documented WAL format) tell it. A plain
            # read changes neither; an empty log (a store no other connection holds) has none to read
            out.append(_head(path + "-wal", 0, 32))
            out.append(_head(path + "-shm", 16, 40))
    return tuple(out)


def _head(path: str, start: int, end: int) -> Optional[bytes]:
    """Bytes start..end of a file, None when it cannot be read."""
    try:
        with open(path, "rb") as fh:
            fh.seek(start)
            return fh.read(end - start)
    except OSError:
        return None


def _masks():
    """The patients' names to mask (remitwatch.name_mask.Masks), learned again whenever the store has changed (at most
    MASK_TTL seconds apart): on a server from the store itself; on a serverless host from the table the run wrote into the
    dashboard's copy (the copy holds only the items' claims; the table holds the whole store's names, hashed). When the
    store cannot be read, a read inside the learning fails, or a copy carries no table (one built before it), the last set
    learned stands; when none was learned, MaskUnavailable."""
    from . import name_mask, runlog
    site = _site()
    with _MASK_LOCK:
        last = _MASKER.get("masks") if _MASKER.get("site") == site else None
        try:
            conn = _api().db()
        except Exception as exc:        # noqa: BLE001  (the store out of reach: the last set stands, else the question waits)
            runlog.caught(_quiet(exc, "the store could not be opened to learn the names"), "chat.mask", level="warning")
            if last is not None:
                return last
            raise MaskUnavailable(MASK_AWAY) from None
        try:
            rev = _revision(conn)
            if last is not None and _MASKER.get("rev") == rev and time.monotonic() - float(_MASKER.get("at") or 0) < MASK_TTL:
                return last
            masks = name_mask.masks_of(conn, copy=site[0] == "serverless")
        except Exception as exc:        # noqa: BLE001  (a store being written, a damaged table, a copy with no names: as above)
            runlog.caught(_quiet(exc, "the names could not be learned"), "chat.mask", level="warning")
            if last is not None:
                return last
            raise MaskUnavailable(MASK_NEEDS_RUN if isinstance(exc, name_mask.NoTable) else MASK_AWAY) from None
        finally:
            conn.close()
        _MASKER.clear()
        _MASKER.update(site=site, rev=rev, at=time.monotonic(), masks=masks)
        return masks


def _held(masks, word: str, folded: str, capital: bool) -> bool:
    """Whether one typed word is a patient's name the store holds: the word as typed (folded), or, for a word with a
    hyphen or an apostrophe, its letters run together or one of its parts. A word of two letters only with its capital
    (Le, Ng: "to", "do", "an" stay); in a rule's sentence (capital) any word only with its capital."""
    from . import name_mask
    if capital and not word[:1].isupper():
        return False
    if len(folded) < 2 or (len(folded) == 2 and not word[:1].isupper()):
        return False
    if masks.word(folded):
        return True
    bits = name_mask.parts(folded)
    if len(bits) > 1:
        if masks.word("".join(bits)):
            return True
        return any((len(p) >= 3 or (len(p) == 2 and word[:1].isupper())) and masks.word(p) for p in bits)
    return False


def _name_spans(text: str, masks, capital: bool = False, taken: Optional[list] = None) -> list[tuple[int, int]]:
    """Where a patient's name stands in a text: each word the store holds as a name, two words side by side (or with a
    middle initial between, "Mark J. Young") whose pair it holds (a name made only of words the code uses too: YOUNG,
    MARK), and two words that run together into a name it holds ("O Zorban" for O'ZORBAN). Never a word inside a span
    already masked (taken)."""
    from . import name_mask
    from .runlog import _NAME_GAP_RX
    if not masks:
        return []
    taken = taken or []
    toks = [m for m in _TYPED_WORD.finditer(text) if not any(a < m.end() and m.start() < b for a, b in taken)]
    folded = [name_mask.fold(m.group(0), possessive=True) for m in toks]
    hit = {i for i, m in enumerate(toks) if _held(masks, m.group(0), folded[i], capital)}
    for i, m in enumerate(toks):
        for j in (i + 1, i + 2):
            if j >= len(toks) or not _NAME_GAP_RX.fullmatch(text, m.end(), toks[j].start()):
                continue
            if capital and not (m.group(0)[:1].isupper() and toks[j].group(0)[:1].isupper()):
                continue
            x, y = folded[i], folded[j]
            if masks.pair(x, y) or (j == i + 1 and text[m.end():toks[j].start()] == " " and masks.word(x + y)):
                hit.update((i, j))
    # a capitalized word beside a name the store holds is the rest of that name, a word of the code's own too: the store
    # holds HENDERSON, GRANT or MARK only as a pair with a word that is no name ("Quellina Henderson", "Mark Quillbane"),
    # and AN not at all ("An Zorvathiq"), as the log scrubber masks them (runlog.Scrubber._names)
    grow = sorted(hit)
    for _round in range(NEIGHBOUR_ROUNDS):
        more = []
        for i in grow:
            for j in (i - 2, i - 1, i + 1, i + 2):
                if j < 0 or j >= len(toks) or j in hit:
                    continue
                a, b = (j, i) if j < i else (i, j)
                w = toks[j].group(0)
                if (len(w) < 2 or not w[:1].isupper() or folded[j] in _NOT_NAMES
                        or not _NAME_GAP_RX.fullmatch(text, toks[a].end(), toks[b].start())):
                    continue
                hit.add(j)
                more.append(j)
        if not more:
            break
        grow = more
    return [(toks[i].start(), toks[i].end()) for i in sorted(hit)]


def _old_date(m: re.Match, year_group: int) -> bool:
    from . import runtime
    y = m.group(year_group)
    year = int(y)
    if len(y) == 2:
        now = int(runtime.practice_today()[2:4])
        year += 2000 if year <= now else 1900
    return year <= int(runtime.practice_today()[:4]) - OLD_DATE_YEARS


def _grouped_id(s: str) -> bool:
    groups = s.split(" ")
    digits = sum(ch.isdigit() for ch in s)
    if digits < 3 or not any(ch.isalpha() for ch in s):
        return False
    return not all(_CODE_SHAPE.match(g) or re.fullmatch(r"[A-Za-z0-9]{2}", g) for g in groups)


def _apply(text: str, spans: list[tuple[int, int, str]]) -> str:
    out, at = [], 0
    for a, b, word in sorted(spans):
        if a < at:
            continue
        out.append(text[at:a])
        out.append(word)
        at = b
    out.append(text[at:])
    return "".join(out)


def mask_question(text: str) -> tuple[str, int]:
    """The question as the model may see it, and how many things were masked. MaskUnavailable when the names to mask
    cannot be read and none were learned before."""
    from . import name_mask
    t = unicodedata.normalize("NFC", str(text or "")).translate(name_mask.APOSTROPHES)
    spans: list[tuple[int, int, str]] = []

    def free(a: int, b: int) -> bool:
        return not any(x < b and a < y for x, y, _w in spans)

    def take(rx: re.Pattern, word: str, keep=None, group: int = 0) -> None:
        for m in rx.finditer(t):
            a, b = m.span(group)
            if (keep is None or not keep(m)) and free(a, b):
                spans.append((a, b, word))
    take(_BIRTH, "[a birth date]", group=1)
    for rx, year in _DATE_FORMS:
        take(rx, "[an old date]", keep=lambda m, y=year: not _old_date(m, y))
    take(_ID_SHAPE, "[an id]", keep=lambda m: bool(_CODE_SHAPE.match(m.group(0))))
    take(_DIGIT_RUN, "[a number]", keep=lambda m: bool(_CODE_SHAPE.match(m.group(0)) or _CODE_RUN.fullmatch(m.group(0))))
    take(_GROUPED, "[an id]", keep=lambda m: not _grouped_id(m.group(0)))
    spans += [(a, b, "[a name]") for a, b in _name_spans(t, _masks(), taken=[(a, b) for a, b, _w in spans])]
    return _apply(t, spans), len(spans)


def mask_names(text: str, capital: bool = True) -> str:
    """The patients' names in a sentence the rules or the pages wrote, masked (the shapes are the caller's): with their
    capital only, since the rules' sentences are written from codes, payers and counts, and a lowercase 'will' or 'long'
    in them is a word, not someone."""
    if not text:
        return text
    return _apply(text, [(a, b, "[a name]") for a, b in _name_spans(text, _masks(), capital=capital)])


def _cut(text: str, n: int) -> str:
    """A text cut to n characters at a word's end: a word the cut falls inside is left out whole, so the first letters of
    a name or the first digits of an id never go out where the whole would have been masked."""
    if len(text) <= n:
        return text
    head = text[:n]
    if re.match(r"[\w'\u2019\-]", text[n]):
        head = re.sub(r"[\w'\u2019\-]+$", "", head)
    return head


def _history(raw: Any, screen: str = "") -> list[dict]:
    if not isinstance(raw, list) or not raw:
        raise HTTPException(400, "Send the question as messages: [{role, text}].")
    turns = []
    for m in raw[-MAX_TURNS:]:
        if not isinstance(m, dict) or m.get("role") not in ("user", "assistant") or not isinstance(m.get("text"), str):
            raise HTTPException(400, "Each message is {role: user or assistant, text}.")
        if getattr(_api(), "SHOW_PHI", False):
            text, hidden = _cut(m["text"].strip(), MAX_CHARS), 0
        else:
            try:
                text, hidden = mask_question(_cut(m["text"].strip(), MAX_CHARS))
            except MaskUnavailable as exc:      # no names to mask with: the question waits, never goes out unmasked
                raise HTTPException(503, str(exc)) from None
        if hidden and m["role"] == "user":
            text += ("\n[Masked before you saw it: a patient's name, an id or a birth date. Ask never sees patient details; "
                     "to ask about one claim, the person opens it and asks with it open.]")
        if text:
            turns.append({"role": m["role"], "content": text})
    while turns and turns[0]["role"] != "user":
        turns.pop(0)
    if not turns or turns[-1]["role"] != "user":
        raise HTTPException(400, "The last message must be the question.")
    if screen:
        turns[-1]["content"] = f"{screen}\n{turns[-1]['content']}"
    return turns


# a question's own time: a serverless function is stopped at 300 seconds (vercel.json's maxDuration), a server is not, but
# a person waits; each call to the model is given what is left, and the last call is kept time to answer in
QUESTION_SECONDS = {"serverless": 240, "server": 420}
LAST_CALL_SECONDS = 60
CALL_SECONDS = 120.0            # one call, as the client allows it (_client)
LAST_WORDS = "That was the last lookup: answer now with the figures you have, and say what is left."
OUT_OF_TIME = "Out of time for this question: answer with the figures you have, and say what is left."
CUT_OFF_WORDS = ("The answer was cut off: it was longer than one answer can be. For a long file, ask for the rows as a list or "
                 "query block (the server writes them), or for fewer tables at a time.")
NO_ANSWER_WORDS = "I could not answer that one from the data. Try asking it another way, or look on the Worklist."
STOPPED_WORDS = "I stopped after several lookups before I could write the answer. Ask a narrower question."


def question_seconds() -> int:
    from . import runtime
    return QUESTION_SECONDS["serverless" if runtime.serverless() else "server"]


def _create(client, messages: list, same: dict, last: bool = False, left: Optional[float] = None) -> Any:
    """One request to the model: the instructions and tools (`same`) cached between the calls of a question, and the
    server-side fallback where the model takes it. The last call of a question may not look anything up (tool_choice none;
    the tools stay defined, since the history holds their calls), and no call is given more time than the question has left."""
    kw = dict(model=model(), max_tokens=MAX_TOKENS, messages=messages, output_config={"effort": effort()},
              cache_control={"type": "ephemeral"}, **same)
    if last:
        kw["tool_choice"] = {"type": "none"}
    if left is not None and hasattr(client, "with_options"):
        per = max(5.0, min(CALL_SECONDS, left))
        client = client.with_options(timeout=per, max_retries=1 if left >= 2 * per + 5 else 0)
    if model() in FALLBACK_MODELS:
        return client.beta.messages.create(betas=[FALLBACK_BETA], fallbacks="default", **kw)
    return client.messages.create(**kw)


USAGE = ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")


def answer(raw_messages: Any, client=None, screen: Any = None) -> dict:
    """Answer the last question in the conversation: the model calls the tools until it can answer, at most MAX_ROUNDS
    rounds of lookups and inside the question's own time (question_seconds), then one call that answers with what it has.
    The log keeps how many lookups, how long and the token counts, never the question or the answer."""
    from . import runlog
    started = time.monotonic()
    deadline = started + question_seconds()
    messages = _history(raw_messages, _screen(screen))
    client = client or _client()
    used: list[str] = []
    files: list[dict] = []
    ctx = {"files": files, "deadline": deadline}
    if _PENDING:
        _plug(tuple(_PENDING))
    # worked out once a question: the instructions name today, so one asked just before midnight had another day in its later
    # calls, and the newest models refuse a question whose instructions or tools change between its calls
    same = {"system": system_prompt(), "tools": list(TOOLS)}
    tokens = dict.fromkeys(USAGE, 0)
    text, stop, rnd, cut, last = "", "", 0, False, False
    for rnd in range(MAX_ROUNDS + 1):
        left = deadline - time.monotonic()
        last = rnd == MAX_ROUNDS or left < LAST_CALL_SECONDS
        if last and rnd and isinstance(messages[-1].get("content"), list):
            # after the tool results, in the same turn: the model is asked to answer with what it has
            messages[-1]["content"].append({"type": "text", "text": LAST_WORDS})
        resp = _create(client, messages, same, last=last, left=left)
        usage = getattr(resp, "usage", None)
        for k in USAGE:
            tokens[k] += int(getattr(usage, k, 0) or 0)
        stop = getattr(resp, "stop_reason", "") or ""
        if stop == "max_tokens":        # cut off: its text can say a file is ready that was never made, its calls are cut
            cut = True
            break
        calls = [b for b in resp.content if getattr(b, "type", "") == "tool_use"]
        if stop == "tool_use" and calls and not last:
            messages.append({"role": "assistant", "content": resp.content})
            results = []
            for b in calls:
                if deadline - time.monotonic() < LAST_CALL_SECONDS:
                    out, err = {"error": OUT_OF_TIME}, True
                else:
                    out, err = run_tool(b.name, b.input, ctx)
                used.append(b.name)
                results.append({"type": "tool_result", "tool_use_id": b.id, "content": json.dumps(out, default=str),
                                "is_error": err})
            messages.append({"role": "user", "content": results})
            continue
        text = "".join(getattr(b, "text", "") for b in resp.content if getattr(b, "type", "") == "text").strip()
        break
    if cut:
        text = CUT_OFF_WORDS
    elif stop == "refusal" or not text:
        text = ("Your file is ready below." if files and stop != "refusal" else
                STOPPED_WORDS if stop == "tool_use" else NO_ANSWER_WORDS)
    elif stop == "tool_use":
        text += "\n\n(I stopped after several lookups; ask a narrower question for the rest.)"
    ms = int((time.monotonic() - started) * 1000)
    runlog.event("chat", "asked", counts={"tool_calls": len(used), "rounds": rnd + 1, "files": len(files),
                                          "cut_off": int(cut), "last_call": int(last), **tokens}, ms=ms)
    return {"answer": text, "tools": used, "files": files, "ms": ms}


@contextlib.contextmanager
def _question_log():
    """Where a question's log lines go (how many lookups, how long, its token counts, and what a tool met: a page's
    refusal, a failure; never the question or the answer): the run in progress when there is one; else a log of the
    question's own, which a server writes line by line to its event log beside the store (events-YYYY-MM-DD.jsonl, as a
    run's events) and a serverless host prints to its function log (writing to its state folder would be a Dropbox call
    a question). It is no run of the analysis: no manifest, no marker, nothing the Data tab lists as a run."""
    from . import runlog, runtime
    if runlog.current() is not None:
        yield runlog.current()
        return
    serverless = runtime.serverless()
    db = str(getattr(_api(), "DB_PATH", "") or "")
    sink = runlog.MemorySink() if serverless or not db or db == ":memory:" else runlog.DirSink(runlog.logs_dir_for(db))
    rl = runlog.RunLog("ask", trigger="question", host="serverless" if serverless else "server", sink=sink)
    with runlog.run_context(rl):
        try:
            yield rl
        finally:
            if isinstance(sink, runlog.MemorySink):
                for line in sink.lines:         # each line scrubbed by RunLog.event, as every log line is
                    print(f"RemitWatch Ask {line}", flush=True)


# ----------------------------------------------------------------------------------------------------------- the routes
@router.get("/api/chat/status")
def chat_status(_: str = Depends(_user)):
    return {"on": enabled(), "model": model()}


@router.post("/api/chat")
def chat(request: Request, body: dict = Body(...), _: str = Depends(_user)):
    _api().require_xhr(request)
    if not enabled():
        raise HTTPException(503, "Ask is off on this site: it needs ANTHROPIC_API_KEY (and REMITWATCH_CHAT not 0).")
    if not isinstance(body, dict):
        raise HTTPException(400, "Send the question as messages: [{role, text}].")
    from . import runlog
    with _question_log():
        try:
            # everyone signed in asks the same Ask (the owner's decision of 7 Dec 2026: not locked to the owner)
            return answer(body.get("messages"), screen=body.get("screen"))
        except HTTPException:
            raise
        except Exception as exc:     # noqa: BLE001  (the model or the network: said in words, logged by its kind alone)
            runlog.caught(_quiet(exc, "the question could not be answered"), "chat.ask", level="warning")
            raise HTTPException(502, "Ask could not answer just now. Try again in a minute.") from None


_plug()
