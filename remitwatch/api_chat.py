"""Ask: questions about the data in plain English, answered from the app's own figures (the owner's decision of 7 Dec 2026).

A signed-in person types a question on any page; a Claude model (REMITWATCH_CHAT_MODEL, default claude-sonnet-5-5, at
REMITWATCH_CHAT_EFFORT, default medium: the owner's choice of 7 Dec 2026) answers it by calling the read-only tools below. Each tool runs the
dashboard's own count or list (api_ema.count, api_ema.split, api.findings, under api_ema._where's filters), so every figure
it gives is the one the Worklist and Today show (CLAUDE.md, "The dashboard is the answer"). It decides nothing: no state,
outcome, closure or record changes, and it reads nothing a signed-in person could not read on the pages.

What reaches the model is counts, dollars, codes, signals, payer groups, services, states and days left: never a name, a
record number, a member id, a claim id, a check number, note text or a date of one claim (the A/R note reader's rule).
It runs only where ANTHROPIC_API_KEY is set; REMITWATCH_CHAT=0 turns it off. The question and the answer are never
logged: the event log keeps how many tool calls a question took and how long, nothing else."""
from __future__ import annotations

import datetime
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
# models that take the server-side fallback: a question the model declines is answered by the fallback model in the same
# call instead of failing ("default" routes by the decline's category); Haiku has none
FALLBACK_MODELS = ("claude-sonnet-5-5", "claude-opus-5-5", "claude-opus-5", "claude-fable-5-2", "claude-fable-5-1")
FALLBACK_BETA = "server-side-fallback-2026-07-01"
EFFORTS = ("low", "medium", "high")
MAX_ROUNDS = 6               # tool rounds for one question; then it answers with what it has
MAX_TURNS = 20               # earlier questions and answers sent with a new question
MAX_CHARS = 2000             # one question or answer, as sent back
MAX_LIST = 25                # items one list call returns
MAX_TOKENS = 4096


def model() -> str:
    """The model that answers (REMITWATCH_CHAT_MODEL)."""
    return (os.environ.get("REMITWATCH_CHAT_MODEL") or "").strip() or DEFAULT_MODEL


def effort() -> str:
    """How hard it thinks before answering (REMITWATCH_CHAT_EFFORT: low, medium or high; low is the quickest)."""
    e = (os.environ.get("REMITWATCH_CHAT_EFFORT") or "").strip().lower()
    return e if e in EFFORTS else DEFAULT_EFFORT


def enabled() -> bool:
    """On where the host has an Anthropic key, unless REMITWATCH_CHAT=0."""
    return bool(os.environ.get("ANTHROPIC_API_KEY")) and (os.environ.get("REMITWATCH_CHAT") or "1").strip() != "0"


def _client():
    """The Anthropic client (a seam for tests)."""
    import anthropic
    return anthropic.Anthropic(max_retries=1, timeout=60.0)


def _api():
    from . import api
    return api


def _ema():
    from . import api_ema
    return api_ema


def _user(request: Request, credentials: Optional[HTTPBasicCredentials] = Depends(_security)) -> str:
    """The same sign-in as every other route."""
    return _api().require_auth(request, credentials)


# ------------------------------------------------------------------------------------------------------------ the tools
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

_FILTERS = {
    "list": {"type": "string", "enum": list(LIST_WORDS), "description": "Which list. " + "; ".join(f"{k}: {v}" for k, v in LIST_WORDS.items())},
    "category": {"type": "string", "enum": list(CATEGORIES), "description": "Only this kind of claim problem."},
    "payer": {"type": "string", "description": "Only this payer group, spelled exactly as group(by='payer') returns it."},
    "service": {"type": "string", "enum": list(SERVICES), "description": "Only skin substitutes, radiation, or the rest (other)."},
    "code": {"type": "string", "description": "Only this procedure code, e.g. 99213 or 17311."},
    "signal": {"type": "string", "description": "Only this finding type, e.g. DENIED_AUTH, as group(by='signal') returns it."},
    "deadline": {"type": "string", "enum": list(DEADLINES), "description": "any (default); week or month: the window closes within it; missed: past it."},
}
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


def tool_count(args: dict) -> dict:
    ema = _ema()
    go = _go(args)
    whole = ema.count(dict(go))
    parts = ema.split(dict(go)) if whole.get("n") else []
    return {"list": LIST_WORDS[args.get("list") or "work_now"], "items": whole["n"], "dollars": _dollars(whole["cents"]),
            "by_service": [{"service": p["family"], "items": p["n"], "dollars": _dollars(p["cents"])} for p in parts]}


def tool_group(args: dict) -> dict:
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


def tool_list(args: dict) -> dict:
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
    out = []
    for it in items[:limit]:
        out.append({"id": it.get("finding_id"), "type": it.get("signal"), "category": it.get("category"),
                    "payer": it.get("payer_group"), "code": it.get("procedure_code"),
                    "dollars": _dollars(it.get("shortfall_cents")), "state": it.get("work_state"),
                    "service": it.get("service_family"), "days_left": _days_left(it.get("appeal_deadline"))})
    return {"list": LIST_WORDS[args.get("list") or "work_now"], "items": out, "shown": len(out)}


RUN = {"count": tool_count, "group": tool_group, "list_items": tool_list}


def run_tool(name: str, args: Any) -> tuple[dict, bool]:
    """One tool call: (result, is_error). A filter the Worklist cannot take is told to the model in words."""
    if name not in RUN or not isinstance(args, dict):
        return {"error": "No such tool."}, True
    try:
        return RUN[name](args), False
    except ToolError as exc:
        return {"error": str(exc)}, True
    except HTTPException:
        return {"error": "The Worklist does not know that filter."}, True


# ----------------------------------------------------------------------------------------------------------- the model
def system_prompt() -> str:
    from . import runtime
    return (f"You answer questions about a dermatology practice's insurance payments in RemitWatch, for the people who "
            f"work its lists. Today is {runtime.practice_today()}.\n"
            "Use the tools for every figure. Give only figures the tools returned; never estimate. If a question needs data "
            "the tools do not have, say so in one sentence and name the page that may show it (Today, Worklist, Results, "
            "Fees, Data).\n"
            "Words: Work now is the billers' list of claims to work now. The owner's line is contract questions the owner "
            "settles with payers; it is not in Work now. Waiting items were worked and wait on the payer. A service is "
            "skin substitutes, radiation, or the rest.\n"
            "Answer in plain English, in a few short sentences or a short list. Dollars like $1,234.56, counts like 1,234. "
            "The data holds no patient details: never ask for them.")


def _history(raw: Any) -> list[dict]:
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
    return turns


def _create(client, messages: list) -> Any:
    """One request to the model: with the server-side fallback where the model takes it."""
    kw = dict(model=model(), max_tokens=MAX_TOKENS, system=system_prompt(), tools=TOOLS, messages=messages,
              output_config={"effort": effort()})
    if model() in FALLBACK_MODELS:
        return client.beta.messages.create(betas=[FALLBACK_BETA], fallbacks="default", **kw)
    return client.messages.create(**kw)


def answer(raw_messages: Any, client=None) -> dict:
    """Answer the last question in the conversation: the model calls the tools until it can answer, at most MAX_ROUNDS."""
    from . import runlog
    messages = _history(raw_messages)
    client = client or _client()
    used: list[str] = []
    started = time.monotonic()
    text, stop = "", ""
    for rnd in range(MAX_ROUNDS + 1):
        resp = _create(client, messages)
        stop = getattr(resp, "stop_reason", "") or ""
        calls = [b for b in resp.content if getattr(b, "type", "") == "tool_use"]
        if stop == "tool_use" and calls and rnd < MAX_ROUNDS:
            messages.append({"role": "assistant", "content": resp.content})
            results = []
            for b in calls:
                out, err = run_tool(b.name, b.input)
                used.append(b.name)
                results.append({"type": "tool_result", "tool_use_id": b.id, "content": json.dumps(out, default=str),
                                "is_error": err})
            messages.append({"role": "user", "content": results})
            continue
        text = "".join(getattr(b, "text", "") for b in resp.content if getattr(b, "type", "") == "text").strip()
        break
    if stop == "refusal" or not text:
        text = "I could not answer that one from the data. Try asking it another way, or look on the Worklist."
    elif stop == "tool_use":
        text += "\n\n(I stopped after several lookups; ask a narrower question for the rest.)"
    ms = int((time.monotonic() - started) * 1000)
    runlog.event("chat", "asked", tool_calls=len(used), rounds=min(rnd + 1, MAX_ROUNDS + 1), ms=ms)
    return {"answer": text, "tools": used, "ms": ms}


# ----------------------------------------------------------------------------------------------------------- the routes
@router.get("/api/chat/status")
def chat_status(_: str = Depends(_user)):
    return {"on": enabled(), "model": model()}


@router.post("/api/chat")
def chat(request: Request, body: dict = Body(...), _: str = Depends(_user)):
    _api().require_xhr(request)
    if not enabled():
        raise HTTPException(503, "Ask is off on this site: it needs ANTHROPIC_API_KEY (and REMITWATCH_CHAT not 0).")
    try:
        return answer(body.get("messages") if isinstance(body, dict) else None)
    except HTTPException:
        raise
    except Exception as exc:     # the model or the network: said in words, never with a value from the data
        from . import runlog
        runlog.caught(exc, "chat.ask", level="warning")
        raise HTTPException(502, "Ask could not answer just now. Try again in a minute.") from None
