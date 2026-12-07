"""Ask: questions about the data in plain English, answered from the app's own figures (the owner's decisions of 7 Dec 2026).

A signed-in person types a question in the Ask panel, which stays at the bottom right on every screen; a Claude model
(REMITWATCH_CHAT_MODEL, default claude-sonnet-5-5, at REMITWATCH_CHAT_EFFORT, default medium: the owner's choice) answers it
by calling the read-only tools below. Each figure tool runs the dashboard's own code: the Worklist's counts and lists
(api_ema.count, api_ema.split, api.findings, under api_ema._where's filters), the Providers tab's clinician figures
(activity.overview, activity.detail, behind the owner's password where the site has one, as on that tab) and the Results
tab's figures (what RemitWatch's work brought back, by payer, finding type, action and person; the scoreboard). So every
figure it gives is the one the pages show (CLAUDE.md, "The dashboard is the answer"). On request it makes a document of those figures (Word, Excel, CSV or PDF), which goes
back to the browser to save and is kept nowhere. It knows which screen the person is on. It decides nothing: no state,
outcome, closure or record changes, and it reads nothing a signed-in person could not read on the pages.

What reaches the model is counts, dollars, codes, finding types, payer groups, services, states, rules, days left, the
clinicians' names and figures and the staff names the Results tab shows: never a patient's name, a record number, a member
id, a claim id, a check number, note text or a date of one claim (the A/R note reader's rule). It runs only where ANTHROPIC_API_KEY is set; REMITWATCH_CHAT=0 turns it off. The question and the answer
are never logged: the event log keeps how many lookups a question took, how long, and its token counts (for the cost)."""
from __future__ import annotations

import base64
import csv
import datetime
import io
import json
import os
import re
import time
from typing import Any, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from fastapi.security import HTTPBasic, HTTPBasicCredentials

router = APIRouter()
_security = HTTPBasic(auto_error=False)

DEFAULT_MODEL = "claude-sonnet-5-5"     # the owner's choice of 7 Dec 2026: Sonnet 5.5 at medium effort
DEFAULT_EFFORT = "medium"
EFFORTS = ("low", "medium", "high")
# models that take the server-side fallback: a question the model declines is answered by the fallback model in the same
# call instead of failing ("default" routes by the decline's category); Haiku has none
FALLBACK_MODELS = ("claude-sonnet-5-5", "claude-opus-5-5", "claude-opus-5", "claude-fable-5-2", "claude-fable-5-1")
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
}
CATEGORIES = ("denial", "bundling", "downcoding", "underpayment", "owner")
SERVICES = ("skin_substitute", "radiation", "other")
DEADLINES = {"any": "", "week": "week", "month": "month", "missed": "missed", "valid": "valid"}
DIMS = {"payer": "payer_group", "category": "category", "signal": "signal", "code": "procedure_code"}
SORTS = {"value": "value", "dollars": "shortfall"}
FID = re.compile(r"[0-9a-f]{24}")

_FILTERS = {
    "list": {"type": "string", "enum": list(LIST_WORDS), "description": "Which list. " + "; ".join(f"{k}: {v}" for k, v in LIST_WORDS.items())},
    "category": {"type": "string", "enum": list(CATEGORIES), "description": "Only this kind of claim problem."},
    "payer": {"type": "string", "description": "Only this payer group, spelled exactly as group(by='payer') returns it."},
    "service": {"type": "string", "enum": list(SERVICES), "description": "Only skin substitutes, radiation, or the rest (other)."},
    "code": {"type": "string", "description": "Only this procedure code, e.g. 99213 or 17311."},
    "signal": {"type": "string", "description": "Only this finding type, e.g. DENIED_AUTH, as group(by='signal') returns it."},
    "deadline": {"type": "string", "enum": list(DEADLINES), "description": "any (default); week or month: the window closes within it; missed: past it."},
}
_CELL = {"type": ["string", "number", "null"]}
TOOLS = [
    {"name": "count", "description": "How many items and how many dollars a list holds under the filters, as the dashboard "
                                     "counts them, with the parts by service (skin substitutes, radiation, the rest).",
     "input_schema": {"type": "object", "properties": dict(_FILTERS), "required": ["list"], "additionalProperties": False}},
    {"name": "group", "description": "The same list grouped by payer, category, signal or code, largest dollars first, with "
                                     "each group's items and dollars. The groups add up to count's total.",
     "input_schema": {"type": "object", "properties": dict(_FILTERS, by={"type": "string", "enum": list(DIMS) + ["service"]},
                                                           top={"type": "integer", "minimum": 1, "maximum": MAX_LIST}),
                      "required": ["list", "by"], "additionalProperties": False}},
    {"name": "list_items", "description": "The items themselves, largest first (by expected money back, or by dollars): each "
                                          "with its id, finding type, category, payer group, code, dollars, state and days "
                                          "left to act. No patient details.",
     "input_schema": {"type": "object", "properties": dict(_FILTERS, sort={"type": "string", "enum": list(SORTS)},
                                                           limit={"type": "integer", "minimum": 1, "maximum": MAX_LIST}),
                      "required": ["list"], "additionalProperties": False}},
    {"name": "item", "description": "One item by its id (24 letters and digits, as list_items gives it or as the screen the "
                                    "person is on names it): its finding type, category, payer group, code, reason codes, "
                                    "dollars, state, the rule that set the state, and days left to act. No patient details.",
     "input_schema": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"], "additionalProperties": False}},
    {"name": "providers", "description": "Every clinician (provider) for a span of months of service, as the Providers tab "
                                         "shows them: clinic days, visits, new visits, patients seen, charges, what payers "
                                         "allowed, what insurers paid (from the payers' remittances; patient payments are not "
                                         "in it), paid as a share of allowed, downcoding, and the payer mix. Use it for any "
                                         "question about a clinician's production or collections. Months are YYYY-MM; the "
                                         "default is this year to date. Recent months are incomplete until the payers answer.",
     "input_schema": {"type": "object", "properties": {"from": {"type": "string"}, "to": {"type": "string"}},
                      "additionalProperties": False}},
    {"name": "provider", "description": "One clinician in detail for a span of months (YYYY-MM; default this year to date): "
                                        "their codes, payers, offices, weekdays and clinic days. Give the clinician's name "
                                        "(or part of it) or the id the providers tool gives.",
     "input_schema": {"type": "object", "properties": {"who": {"type": "string"}, "from": {"type": "string"},
                                                       "to": {"type": "string"}}, "required": ["who"], "additionalProperties": False}},
    {"name": "results", "description": "The Results tab: the money RemitWatch's work has brought back (in total and by payer, "
                                       "finding type, action and the person who worked it), what was lost, the outcomes of "
                                       "the worked items, and the scoreboard (recovered, lost to deadlines, at risk in the "
                                       "next 14 days, given up, week by week).",
     "input_schema": {"type": "object", "properties": {}, "additionalProperties": False}},
    {"name": "make_document", "description": "Make a file the person can download from the chat: a Word document (docx), an "
                                             "Excel workbook (xlsx), a CSV, or a PDF. Use only figures the other tools "
                                             "returned. Give a title, then blocks in order; each block has one of: heading, "
                                             "paragraph, bullets (a list of lines), or table (columns and rows). A workbook "
                                             "and a CSV take the tables only. Say in the answer that the file is ready.",
     "input_schema": {"type": "object", "properties": {
         "format": {"type": "string", "enum": ["docx", "xlsx", "csv", "pdf"]},
         "title": {"type": "string"},
         "blocks": {"type": "array", "items": {"type": "object", "properties": {
             "heading": {"type": "string"}, "paragraph": {"type": "string"},
             "bullets": {"type": "array", "items": {"type": "string"}},
             "table": {"type": "object", "properties": {"columns": {"type": "array", "items": {"type": "string"}},
                                                        "rows": {"type": "array", "items": {"type": "array", "items": _CELL}}},
                       "required": ["columns", "rows"]}}}}},
         "required": ["format", "title", "blocks"], "additionalProperties": False}},
]


class ToolError(Exception):
    """A tool call the filters cannot take: told to the model, never raised to the page."""


def _text(v: Any, n: int = 80) -> str:
    s = str(v or "").strip()
    if len(s) > n or any(ord(ch) < 32 for ch in s):
        raise ToolError("A filter value is too long or not plain text.")
    return s


def _go(args: dict) -> dict:
    """The Worklist filter (api_ema._where's `go`) a tool call asks for."""
    a, ema = _api(), _ema()
    lst = args.get("list") or "work_now"
    if lst not in LIST_WORDS:
        raise ToolError("Unknown list: use work_now, owner_line, waiting, follow_ups_due or all_listed.")
    go = {"work_now": lambda: dict(ema.TODO_GO), "owner_line": lambda: dict(a.OWNER_GO),
          "waiting": lambda: {"state": "waiting", "status": "all", "deadline": ""},
          "follow_ups_due": lambda: {"state": "followup_due", "status": "all", "deadline": ""},
          "all_listed": lambda: {"state": "work_now,waiting", "status": "all", "deadline": ""}}[lst]()
    if args.get("category"):
        if args["category"] not in CATEGORIES:
            raise ToolError("Unknown category: use denial, bundling, downcoding, underpayment or owner.")
        go["category"] = args["category"]
    if args.get("service"):
        if args["service"] not in SERVICES:
            raise ToolError("Unknown service: use skin_substitute, radiation or other.")
        go["family"] = args["service"]
    if args.get("deadline"):
        if args["deadline"] not in DEADLINES:
            raise ToolError("Unknown deadline: use any, week, month, missed or valid.")
        go["deadline"] = DEADLINES[args["deadline"]]
    if args.get("payer"):
        go["payer"] = _text(args["payer"])
    if args.get("code"):
        code = _text(args["code"], 12).upper()
        if not re.fullmatch(r"[A-Z0-9]{1,8}", code):
            raise ToolError("A code is letters and digits, e.g. 99213.")
        go["code"] = code
    if args.get("signal"):
        sig = _text(args["signal"], 60).upper()
        if not re.fullmatch(r"[A-Z0-9_]{2,60}", sig):
            raise ToolError("A finding type is capital letters, digits and underscores, e.g. DENIED_AUTH.")
        go["signal"] = sig
    return go


def _dollars(cents: Any) -> float:
    return round((cents or 0) / 100, 2)


def tool_count(args: dict, ctx: dict) -> dict:
    ema = _ema()
    go = _go(args)
    whole = ema.count(dict(go))
    parts = ema.split(dict(go)) if whole.get("n") else []
    return {"list": LIST_WORDS[args.get("list") or "work_now"], "items": whole["n"], "dollars": _dollars(whole["cents"]),
            "by_service": [{"service": p["family"], "items": p["n"], "dollars": _dollars(p["cents"])} for p in parts]}


def tool_group(args: dict, ctx: dict) -> dict:
    ema = _ema()
    by = args.get("by")
    top = max(1, min(int(args.get("top") or 10), MAX_LIST))
    go = _go(args)
    whole = ema.count(dict(go))
    if by == "service":
        parts = ema.split(dict(go)) if whole.get("n") else []
        return {"by": "service", "items": whole["n"], "dollars": _dollars(whole["cents"]),
                "groups": [{"service": p["family"], "items": p["n"], "dollars": _dollars(p["cents"])} for p in parts]}
    if by not in DIMS:
        raise ToolError("Group by payer, category, signal, code or service.")
    col = DIMS[by]
    with ema._conn() as c:
        w, params = ema._where(c, dict(go))
        rows = c.execute(f"""SELECT COALESCE({col}, '') AS k, COUNT(*), COALESCE(SUM(shortfall_cents), 0) FROM findings{w}
                             GROUP BY k ORDER BY 3 DESC, 2 DESC, k LIMIT ?""", list(params) + [top]).fetchall()
        base = c.execute(f"SELECT COUNT(*), COALESCE(SUM(shortfall_cents), 0) FROM findings{w}", list(params)).fetchone()
    shown_n, shown_c = sum(r[1] for r in rows), sum(r[2] for r in rows)
    out = {"by": by, "items": whole["n"], "dollars": _dollars(whole["cents"]),
           "groups": [{by: r[0] or "(none)", "items": r[1], "dollars": _dollars(r[2])} for r in rows]}
    if base[0] - shown_n:
        out["other_groups"] = {"items": base[0] - shown_n, "dollars": _dollars(base[1] - shown_c)}
    if whole["cents"] - base[1]:
        # the Worklist counts a routine-rate pattern by its claims in range (api._pattern_cents): not split by group
        out["routine_rate_patterns_in_range"] = {"dollars": _dollars(whole["cents"] - base[1])}
    return out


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


def _row(it: dict) -> dict:
    """An item as the model may see it: structured fields only, no free text, no dates."""
    return {"id": it.get("finding_id"), "type": it.get("signal"), "category": it.get("category"),
            "payer": it.get("payer_group"), "code": it.get("procedure_code"), "dollars": _dollars(it.get("shortfall_cents")),
            "state": it.get("work_state"), "service": it.get("service_family"), "days_left": _days_left(it.get("appeal_deadline"))}


def tool_list(args: dict, ctx: dict) -> dict:
    a = _api()
    go = _go(args)
    limit = max(1, min(int(args.get("limit") or 10), MAX_LIST))
    sort = SORTS.get(args.get("sort") or "value")
    if not sort:
        raise ToolError("Sort by value or dollars.")
    res = a.findings(signal=go.get("signal"), category=go.get("category") or _ema().MONEY_CATS, payer=go.get("payer"),
                     year=None, status=go.get("status") or "all", severity=None, actionable=None, q=None, provider=None,
                     code=go.get("code"), deadline=go.get("deadline") or None, handling=None, patient_of=None, sort=sort,
                     limit=limit, offset=0, kind=None, live=1, paid=0, min=0, ema=None, state=go.get("state"),
                     work_state=None, ema_outcome=None, source=None, owner_last=0, owner=go.get("owner") or "out",
                     pattern=None, family=go.get("family"), request=_Req(), _="ask")
    items = res.get("items", []) if isinstance(res, dict) else []
    out = [_row(it) for it in items[:limit]]
    return {"list": LIST_WORDS[args.get("list") or "work_now"], "items": out, "shown": len(out)}


def _owner_signals() -> tuple:
    from . import detect
    return tuple(detect.OWNER_WORK_SIGNALS)


def tool_item(args: dict, ctx: dict) -> dict:
    fid = str(args.get("id") or "").strip().lower()
    if not FID.fullmatch(fid):
        raise ToolError("An item id is 24 letters and digits, as list_items gives it.")
    with _ema()._conn() as c:
        cur = c.execute("SELECT * FROM findings WHERE finding_id = ?", (fid,))
        names = [d[0] for d in cur.description]
        r = cur.fetchone()
    if r is None:
        raise ToolError("No item has that id on this site.")
    it = dict(zip(names, r))
    out = _row(it)
    out.update({"reason_codes": it.get("carc"), "rule": it.get("state_rule"), "status": it.get("status"),
                "owner_line": bool(it.get("signal") in _owner_signals())})
    return out


# ----------------------------------------------------------------------------- the clinicians and the Results tab
OWNER_WORDS = ("The clinicians' figures open with the owner's password on this site: open the Providers tab, type it there, "
               "then ask again.")
MONTH = re.compile(r"\d{4}-(0[1-9]|1[0-2])")
DROP = ("lists", "spot", "settings", "labels", "minute_labels", "cost_labels", "errors", "snapshots", "baseline")


def _trim(o: Any, depth: int = 0, many: int = 20) -> Any:
    """A page's figures made small for the model: dollars from cents, lists cut to their first rows, the lists of item ids
    and the page's own settings and labels left out."""
    if depth > 5:
        return None
    if isinstance(o, dict):
        out = {}
        for k, v in o.items():
            k = str(k)
            if k in DROP:
                continue
            if k.endswith("_cents") and isinstance(v, (int, float)) and not isinstance(v, bool):
                out[k[:-6] + "_dollars"] = _dollars(v)
                continue
            t = _trim(v, depth + 1, many)
            if t is not None and t != {} and t != []:
                out[k] = t
        return out
    if isinstance(o, (list, tuple)):
        return [_trim(x, depth + 1, many) for x in list(o)[:many]]
    if isinstance(o, str):
        return o[:300]
    if o is None or isinstance(o, (int, float, bool)):
        return o
    return str(o)[:100]


def _months(args: dict) -> tuple[str, str]:
    from . import runtime
    today = runtime.practice_today()
    a = str(args.get("from") or f"{today[:4]}-01").strip()
    b = str(args.get("to") or today[:7]).strip()
    if not MONTH.fullmatch(a) or not MONTH.fullmatch(b):
        raise ToolError("Months are YYYY-MM, e.g. 2026-01.")
    return (a, b) if a <= b else (b, a)


def _owner(ctx: dict) -> None:
    if not ctx.get("owner"):
        raise ToolError(OWNER_WORDS)


def _activity(fn, *args) -> dict:
    out = _api()._activity(fn, *args)
    if not out.get("ready"):
        raise ToolError(out.get("message") or "The provider figures are not built yet on this site.")
    return out


def tool_providers(args: dict, ctx: dict) -> dict:
    _owner(ctx)
    from . import activity
    a, b = _months(args)
    out = _activity(activity.overview, a, b)
    rows = []
    for p in out.get("providers") or []:
        allowed, paid = p.get("allowed_cents") or 0, p.get("paid_cents") or 0
        down = p.get("downcoded") or {}
        rows.append({"id": p.get("provider_id"), "name": p.get("name"), "role": p.get("role"), "tier": p.get("tier"),
                     "kind": p.get("kind"), "clinic_days": p.get("clinic_days"), "visits": p.get("visits"),
                     "new_visits": p.get("new_visits"), "patients": p.get("patients"),
                     "charges": _dollars(p.get("charge_cents")), "allowed": _dollars(allowed), "insurer_paid": _dollars(paid),
                     "paid_share_of_allowed": round(paid / allowed, 3) if allowed else None,
                     "allowed_share_of_charge": p.get("allowed_share_of_charge"),
                     "allowed_per_clinic_day": _dollars(p.get("allowed_per_clinic_day")),
                     "downcoded": {"items": down.get("n", 0), "dollars": _dollars(down.get("cents"))},
                     "payers": {k: {"encounters": v.get("encounters"), "allowed": _dollars(v.get("allowed_cents"))}
                                for k, v in (p.get("payers") or {}).items()}})
    return {"from": out.get("from"), "to": out.get("to"), "providers": rows,
            "incomplete_months": [m.get("month") for m in out.get("incomplete_months") or []],
            "basis": "By month of service, from the payers' remittances (835s): insurer_paid is what payers paid on each "
                     "clinician's services; patient payments are not in it. A month is incomplete until its claims are answered."}


def _who(who: Any) -> str:
    """A clinician's id from a name, part of a name, or an id."""
    from . import activity
    text = _text(who, 80).lower()
    if not text:
        raise ToolError("Name the clinician.")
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


def tool_provider(args: dict, ctx: dict) -> dict:
    _owner(ctx)
    from . import activity
    pid = _who(args.get("who"))
    a, b = _months(args)
    out = _activity(activity.detail, pid, a, b)
    out.pop("ready", None)
    return _trim(out)


def tool_results(args: dict, ctx: dict) -> dict:
    from . import api_results, results
    a = _api()
    conn = a.db()
    try:
        d, _updating = api_results._ensure(conn)
        board = results.scoreboard(conn, api_results._today())
    finally:
        conn.close()
    if not d:
        return {"ready": False, "message": "The Results figures are worked out by the next analysis run.",
                "scoreboard": _trim(board)}
    return {"ready": True, "as_of": d.get("at"), "money_brought_back": _trim(d.get("money")), "lost": _trim(d.get("lost")),
            "outcomes": _trim(d.get("outcomes")), "work": _trim(d.get("work")), "scoreboard": _trim(board)}


# -------------------------------------------------------------------------------------------------------- documents
MIMES = {"docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
         "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "csv": "text/csv",
         "pdf": "application/pdf"}


def _cell(v: Any) -> str:
    """A cell as text; a value a spreadsheet would run as a formula is kept as text."""
    s = "" if v is None else (f"{v:,.2f}" if isinstance(v, float) else str(v))
    s = s.replace("\x00", "")[:500]
    return "'" + s if s[:1] in ("=", "+", "-", "@") and not re.fullmatch(r"-?[\d,]+(\.\d+)?", s) else s


def _blocks(args: dict) -> tuple[str, list[dict]]:
    title = _text(args.get("title") or "RemitWatch", 120) or "RemitWatch"
    blocks = args.get("blocks")
    if not isinstance(blocks, list) or not blocks or len(blocks) > MAX_BLOCKS:
        raise ToolError(f"A document needs 1 to {MAX_BLOCKS} blocks.")
    out = []
    for b in blocks:
        if not isinstance(b, dict):
            raise ToolError("Each block is an object with heading, paragraph, bullets or table.")
        if b.get("table") is not None:
            t = b["table"]
            cols, rows = (t.get("columns"), t.get("rows")) if isinstance(t, dict) else (None, None)
            if not isinstance(cols, list) or not cols or not isinstance(rows, list) or len(rows) > MAX_ROWS:
                raise ToolError(f"A table has columns and at most {MAX_ROWS} rows.")
            out.append({"table": ([_cell(c) for c in cols], [[_cell(v) for v in (r if isinstance(r, list) else [r])] for r in rows])})
        elif b.get("bullets") is not None:
            out.append({"bullets": [_cell(x)[:2000] for x in (b["bullets"] if isinstance(b["bullets"], list) else [b["bullets"]])]})
        elif b.get("heading"):
            out.append({"heading": str(b["heading"])[:200]})
        elif b.get("paragraph"):
            out.append({"paragraph": str(b["paragraph"])[:5000]})
    return title, out


def _docx(title: str, blocks: list[dict]) -> bytes:
    from docx import Document
    doc = Document()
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
            t = doc.add_table(rows=1, cols=len(cols))
            t.style = "Table Grid"
            for i, c in enumerate(cols):
                t.rows[0].cells[i].text = c
            for r in rows:
                cells = t.add_row().cells
                for i in range(len(cols)):
                    cells[i].text = r[i] if i < len(r) else ""
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _xlsx(title: str, blocks: list[dict]) -> bytes:
    import openpyxl
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    heading, n = title, 0
    for b in blocks:
        if "heading" in b:
            heading = b["heading"]
        elif "table" in b:
            n += 1
            name = re.sub(r"[\[\]\*\?/\\:]", " ", heading)[:28].strip() or f"Table {n}"
            ws = wb.create_sheet(f"{name}" if name not in wb.sheetnames else f"{name[:24]} {n}")
            cols, rows = b["table"]
            ws.append(cols)
            for r in rows:
                ws.append([_num(v) for v in r])
    if not wb.sheetnames:
        raise ToolError("A workbook needs at least one table.")
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _num(v: str) -> Any:
    """A figure stays a number in the workbook; anything else stays text."""
    if re.fullmatch(r"-?\$?[\d,]+(\.\d+)?", v or ""):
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


def _pdf(title: str, blocks: list[dict]) -> bytes:
    from xml.sax.saxutils import escape

    from reportlab.lib import colors
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import ListFlowable, ListItem, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    st = getSampleStyleSheet()
    story: list = [Paragraph(escape(title), st["Title"])]
    for b in blocks:
        if "heading" in b:
            story.append(Paragraph(escape(b["heading"]), st["Heading2"]))
        elif "paragraph" in b:
            story.append(Paragraph(escape(b["paragraph"]), st["BodyText"]))
        elif "bullets" in b:
            story.append(ListFlowable([ListItem(Paragraph(escape(x), st["BodyText"])) for x in b["bullets"]], bulletType="bullet"))
        elif "table" in b:
            cols, rows = b["table"]
            data = [[Paragraph(escape(c), st["BodyText"]) for c in cols]] + \
                   [[Paragraph(escape(r[i] if i < len(r) else ""), st["BodyText"]) for i in range(len(cols))] for r in rows]
            t = Table(data, repeatRows=1)
            t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.25, colors.grey),
                                   ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e8f0fe"))]))
            story.append(t)
        story.append(Spacer(1, 6))
    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=letter, title=title).build(story)
    return buf.getvalue()


MAKERS = {"docx": _docx, "xlsx": _xlsx, "csv": _csv, "pdf": _pdf}


def tool_document(args: dict, ctx: dict) -> dict:
    files = ctx["files"]
    fmt = args.get("format")
    if fmt not in MAKERS:
        raise ToolError("Make a docx, xlsx, csv or pdf.")
    if len(files) >= MAX_FILES:
        raise ToolError(f"At most {MAX_FILES} files a question.")
    title, blocks = _blocks(args)
    data = MAKERS[fmt](title, blocks)
    if len(data) > MAX_FILE_BYTES:
        raise ToolError("That document is too large; make a shorter one.")
    name = (re.sub(r"[^A-Za-z0-9 _-]+", "", title).strip().replace(" ", "_")[:60] or "RemitWatch") + "." + fmt
    files.append({"name": name, "mime": MIMES[fmt], "b64": base64.b64encode(data).decode("ascii")})
    return {"made": name, "format": fmt, "bytes": len(data)}


RUN = {"count": tool_count, "group": tool_group, "list_items": tool_list, "item": tool_item, "providers": tool_providers,
       "provider": tool_provider, "results": tool_results, "make_document": tool_document}


def run_tool(name: str, args: Any, ctx: Optional[dict] = None) -> tuple[dict, bool]:
    """One tool call: (result, is_error). A filter the Worklist cannot take is told to the model in words."""
    if name not in RUN or not isinstance(args, dict):
        return {"error": "No such tool."}, True
    try:
        return RUN[name](args, ctx if ctx is not None else {"files": [], "owner": False}), False
    except ToolError as exc:
        return {"error": str(exc)}, True
    except HTTPException:
        return {"error": "The Worklist does not know that filter."}, True


# ----------------------------------------------------------------------------------------------------------- the model
SCREENS = {"today": "Today", "denials": "Denials", "bundling": "Bundling & modifiers", "downcoding": "Downcoding",
           "contracts": "Contracts & underpayment", "fees": "Fees & takebacks", "worklist": "Worklist", "faxes": "Faxes",
           "wins": "Bigger wins", "results": "Results", "progress": "Progress", "data": "Data", "providers": "Providers",
           "calculator": "Calculator", "rates": "Rates", "more": "More", "alerts": "Alerts", "upload": "Upload"}


def system_prompt() -> str:
    from . import runtime
    return (f"You answer questions about a dermatology practice's insurance payments in RemitWatch, for the people who "
            f"work its lists. Today is {runtime.practice_today()}.\n"
            "Use the tools for every figure. Give only figures the tools returned; never estimate. If a question needs data "
            "the tools do not have, say so in one sentence and name the page that may show it (Today, Worklist, Results, "
            "Fees, Data).\n"
            "What the tools hold: the claims with money to recover (count, group, list_items, item: the Worklist and "
            "Today); every clinician's production and collections by month of service (providers, provider: clinic days, "
            "visits, patients, charges, allowed, what insurers paid, payer mix, codes; the Providers tab); and what "
            "RemitWatch's work has brought back, by payer, type, action and the staff member who worked it (results; the "
            "Results tab). A person's name in a question is usually a clinician (use providers) or a staff member (use "
            "results); look before saying you cannot answer.\n"
            "Words: Work now is the billers' list of claims to work now. The owner's line is contract questions the owner "
            "settles with payers; it is not in Work now. Waiting items were worked and wait on the payer. A service is "
            "skin substitutes, radiation, or the rest. Collections for a clinician are what insurers paid on their "
            "services (insurer_paid); say that patient payments are not in it.\n"
            "A question may start with the screen the person is on, in brackets; 'this screen' or 'this item' means it.\n"
            "When the person asks for a document, a report, a spreadsheet or a file, gather the figures with the tools, "
            "then call make_document once with them, and say in one sentence what is in it.\n"
            "Answer in plain English, in a few short sentences or a short list. Dollars like $1,234.56, counts like 1,234. "
            "The data holds no patient details (it does hold the clinicians and the staff by name): never ask for them.")


def _screen(raw: Any) -> str:
    """The screen the person is on, in words, from what the page sends ({tab, item}); empty when unknown."""
    if not isinstance(raw, dict):
        return ""
    item = str(raw.get("item") or "").strip().lower()
    if FID.fullmatch(item):
        return f"[On screen: item {item}]"
    tab = str(raw.get("tab") or "").strip().lower()
    return f"[On screen: the {SCREENS[tab]} page]" if tab in SCREENS else ""


def _history(raw: Any, screen: str = "") -> list[dict]:
    if not isinstance(raw, list) or not raw:
        raise HTTPException(400, "Send the question as messages: [{role, text}].")
    turns = []
    for m in raw[-MAX_TURNS:]:
        if not isinstance(m, dict) or m.get("role") not in ("user", "assistant") or not isinstance(m.get("text"), str):
            raise HTTPException(400, "Each message is {role: user or assistant, text}.")
        text = m["text"].strip()[:MAX_CHARS]
        if text:
            turns.append({"role": m["role"], "content": text})
    while turns and turns[0]["role"] != "user":
        turns.pop(0)
    if not turns or turns[-1]["role"] != "user":
        raise HTTPException(400, "The last message must be the question.")
    if screen:
        turns[-1]["content"] = f"{screen}\n{turns[-1]['content']}"
    return turns


def _create(client, messages: list) -> Any:
    """One request to the model: the instructions and tools cached between the calls of a question, and the server-side
    fallback where the model takes it."""
    kw = dict(model=model(), max_tokens=MAX_TOKENS, system=system_prompt(), tools=TOOLS, messages=messages,
              output_config={"effort": effort()}, cache_control={"type": "ephemeral"})
    if model() in FALLBACK_MODELS:
        return client.beta.messages.create(betas=[FALLBACK_BETA], fallbacks="default", **kw)
    return client.messages.create(**kw)


USAGE = ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")


def answer(raw_messages: Any, client=None, screen: Any = None, owner: bool = False) -> dict:
    """Answer the last question in the conversation: the model calls the tools until it can answer, at most MAX_ROUNDS."""
    from . import runlog
    messages = _history(raw_messages, _screen(screen))
    client = client or _client()
    used: list[str] = []
    files: list[dict] = []
    ctx = {"files": files, "owner": bool(owner)}
    tokens = dict.fromkeys(USAGE, 0)
    started = time.monotonic()
    text, stop, rnd = "", "", 0
    for rnd in range(MAX_ROUNDS + 1):
        resp = _create(client, messages)
        usage = getattr(resp, "usage", None)
        for k in USAGE:
            tokens[k] += int(getattr(usage, k, 0) or 0)
        stop = getattr(resp, "stop_reason", "") or ""
        calls = [b for b in resp.content if getattr(b, "type", "") == "tool_use"]
        if stop == "tool_use" and calls and rnd < MAX_ROUNDS:
            messages.append({"role": "assistant", "content": resp.content})
            results = []
            for b in calls:
                out, err = run_tool(b.name, b.input, ctx)
                used.append(b.name)
                results.append({"type": "tool_result", "tool_use_id": b.id, "content": json.dumps(out, default=str),
                                "is_error": err})
            messages.append({"role": "user", "content": results})
            continue
        text = "".join(getattr(b, "text", "") for b in resp.content if getattr(b, "type", "") == "text").strip()
        break
    if stop == "refusal" or not text:
        text = ("Your file is ready below." if files and stop != "refusal" else
                "I could not answer that one from the data. Try asking it another way, or look on the Worklist.")
    elif stop == "tool_use":
        text += "\n\n(I stopped after several lookups; ask a narrower question for the rest.)"
    ms = int((time.monotonic() - started) * 1000)
    runlog.event("chat", "asked", tool_calls=len(used), rounds=rnd + 1, ms=ms, files=len(files), **tokens)
    return {"answer": text, "tools": used, "files": files, "ms": ms}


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
    try:
        # the clinicians' figures open as the Providers tab opens them: with no owner's password set, or with it sent
        owner = _api().owner_state(request) == "open"
        return answer(body.get("messages"), screen=body.get("screen"), owner=owner)
    except HTTPException:
        raise
    except Exception as exc:     # the model or the network: said in words, never with a value from the data
        from . import runlog
        runlog.caught(exc, "chat.ask", level="warning")
        raise HTTPException(502, "Ask could not answer just now. Try again in a minute.") from None
