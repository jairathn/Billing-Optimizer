"""Ask's tool for the pages and panels no other tool reads (the owner's decisions of 7 Dec 2026: "Ask can answer any
question you can"). remitwatch/api_chat.py registers TOOLS and RUN.

Each view runs the page's own route function, called the way the page calls it, so each figure is the one the page shows:
  progress        the Progress tab: api.progress (GET /api/progress)
  loaded          the Data tab's What is loaded and Analysis runs: api.meta (GET /api/meta)
  ema_data        the Data tab's EMA panels (payments with no remittance, 835 payments EMA never posted, credits, the A/R
                  accounted for, the requests for copies): api_ema.data (GET /api/ema/data)
  coverage        the Data tab's remittance weeks that look missing and the newest months' completeness: api.coverage
                  (GET /api/coverage)
  appealable      the Faxes page's "Appeal everything appealable": api.appeals_appealable (GET /api/appeals/appealable)
  mistakes        the Results tab's Listed by mistake: api_results.results_mistakes (GET /api/results/mistakes)
  team            the Results tab's This week, The team: api.people (GET /api/people)
  uploads_needed  the Upload page's visit notes appeals wait for (a server's): api.uploads_needed (GET /api/uploads/needed)
  calculator      the Calculator: one clinician's or one role's schedule at each payer's rates (GET /api/activity/calculator)
  asc_rule        the Calculator's ASC view, the rule year (GET /api/activity/asc_rule)
  asc_rates       the Calculator's rate calculator, Medicare's ASC rates for codes (GET /api/activity/asc_rates)
The Calculator keeps the owner's password on its tab; Ask answers it for everyone signed in, as the Providers tab's
figures (the owner's decision of 7 Dec 2026).

What reaches the model is made small and safe the way every page tool's answer is: dollars from cents, lists cut to their
first rows with how many were left out, every day as days from today, and every sentence through ask_status._say (a
patient's name the store holds, anything shaped like an id, a long number and a birth date masked). Never a patient's
name, a claim id, an item id, a file's name, a note a person typed or a run's error text."""
from __future__ import annotations

import json
import re
from typing import Any

from .api_chat import (DROP, MONTH, ROW_MONEY, SERVICES, TIME_LISTS, ToolError, _activity, _api, _dollars, _given,
                       _need_analysis, _payer_group, _text, _who, _whole)


# ask_status's helpers, read when called: ask_status imports api_chat, whose registration imports this module, so a
# name taken from it at import would meet it half imported
def _ago(v: Any) -> Any:
    from .ask_status import _ago as ago
    return ago(v)


def _page(fn: Any) -> Any:
    from .ask_status import _page as page
    return page(fn)


def _say(v: Any, n: int = 600) -> Any:
    from .ask_status import _say as say
    return say(v, n)


MANY = 20                    # rows of one list (and keys of one table keyed by code or payer) the model is given
FEWER = 6                    # ... when that answer would be too long for one lookup
MOST_CHARS = 60_000          # the most one answer may be, as the model reads it
DEPTH = 7
_DAY = re.compile(r"\d{4}-\d{2}-\d{2}(?:[T ][0-9:.]+(?:Z|[+-]\d{2}:?\d{2})?)?$")
# what no view gives: patients' details, claim and item ids, file names, a note's or an error's own text, links
HIDDEN = frozenset({"patient", "patient_name", "patients_names", "claim_id", "claim_ids", "patient_control_number", "member_id",
                    "finding_id", "finding_ids", "ids", "item_ids", "claim_key", "line_key", "bill", "note_text", "notes_text",
                    "note", "notes", "claim_url", "ema_link", "link", "url", "trace", "check_no", "check_number", "trn",
                    "error", "errors", "stack", "traceback", "exception", "file_id", "sha", "sha256", "path", "file_name",
                    "filename", "original_name", "source_name", "uploaded_by_name", "title"})
# the file names a person chose: the reports and remittances on file are named by them on the Data tab
FILE_NAMES = frozenset({"name", "file", "files_named", "names", "sync"})
ROLES = ("mohs", "general", "apps")
VIEWS = {
    "progress": ((), "The Progress tab: the items by status with what was paid back, window open and window closed (every "
                     "claim to do is in one of the two), the owner's work, money paid back by month, the cohorts by month of "
                     "service, by payer (paid back, lost, open, average days to be paid), downcoding and family trends, "
                     "and the newest activity (who changed what, as days ago)."),
    "loaded": ((), "The Data tab's What is loaded and Analysis runs: the files read (835s, EMA), the remittances (count, "
                   "first and newest payment, total), the lines (first and newest date of service), EMA's rows by kind, "
                   "the last five analysis runs, and what this site does (fax, TriZetto, uploads, bulk appeals)."),
    "ema_data": ((), "The Data tab's EMA panels: how fresh each report is, payments EMA posted with no remittance and 835 "
                     "payments EMA never posted, credits, the A/R accounted for by bucket, the requests for copies by payer "
                     "and month, the write-off patterns waiting for the owner, the payments to post, and money paid too much: "
                     "what goes back, with its due dates, credits that are only a posting to fix, and what insurers have to "
                     "ask for."),
    "coverage": ((), "The Data tab's remittance weeks that look missing (a payer that pays every week sent next to nothing, "
                     "then resumed) and how complete the newest months of service are."),
    "appealable": (("payer", "service"), "The Faxes page's \"Appeal everything appealable\": the batch it would send by payer "
                                         "(items, dollars, kinds of work, fax number or by hand), what is left out and why, "
                                         "and what stands in the way (the fax line, the practice's details, EMA). payer "
                                         "and service narrow it, as the Worklist's choices do."),
    "mistakes": ((), "The Results tab's Listed by mistake: the items people reported as already worked or paid, and the "
                     "spot checks that said so, by reason, week by week and by pattern, each pattern with the items like "
                     "it still on Work now."),
    "team": (("days",), "The Results tab's This week, The team: each person's items and status changes today and over the "
                        "last days (7 by default, at most 31), what they marked paid, and the lines they wrote down."),
    "uploads_needed": ((), "The Upload page's visit notes appeals wait for (a server only): open items that rest on the "
                           "visit note, inside their window, with no packet yet, soonest window first, and whether an "
                           "uploaded note covers each."),
    "calculator": (("who", "from", "to", "months"), "The Calculator: what one clinician's schedule, or the practice's "
                                                    "average Mohs surgeon (who=mohs, the default), general dermatologist "
                                                    "(general) or APP (apps), is worth at each payer's rates: clinic days, "
                                                    "how the schedule turns into billed codes, each payer's rate and "
                                                    "Medicare's, and what was allowed. months: the window (3 to 24, 6 by "
                                                    "default), or from and to (YYYY-MM)."),
    "asc_rule": (("from", "to", "months"), "The Calculator's ASC view: the practice's cases at its ASC over the window (12 "
                                           "months by default), Medicare's ASC and physician rates in the year before and "
                                           "the rule year, and what each kind of payer pays against Medicare."),
    "asc_rates": (("codes", "state", "county"), "The Calculator's rate calculator: Medicare's ASC amounts for the codes named "
                                                "(whole codes, the start of a code, or a range, e.g. 17311 or 11600-11646), "
                                                "nationally and in a county (state as two letters, county as named), in the "
                                                "rule year against the year before. CMS's published rates, no practice "
                                                "figure."),
}
TAKES = {k: set(v[0]) for k, v in VIEWS.items()}
ANALYSED = ("progress", "loaded", "ema_data", "appealable", "mistakes", "uploads_needed")   # views of the analysis's tables
DAYS_WORDS = "Every day comes as days ago (_days_ago; a negative number is days ahead)."


def _shape(o: Any, depth: int = 0, key: str = "", hide: frozenset = HIDDEN, many: int = MANY, cents: bool = False) -> Any:
    """A page's answer made small and safe for the model (the module's words): cents as dollars (a *_cents field, a money
    row's bare amounts, and every number a *_cents table or list holds: `cents`), a full day as days ago, lists cut to
    `many` rows (a list in time order newest first) and tables to `many` keys, with how many were left out, the hidden
    keys left out, and every sentence through _say."""
    if depth > DEPTH:
        return None
    if isinstance(o, dict):
        out: dict = {}
        money = "cents" in o
        items = list(o.items())
        if len(items) > 2 * many:           # a table keyed by code, payer or month: its first rows
            out["entries_left_out"] = len(items) - many
            items = items[:many]
        for k, v in items:
            k = str(k)
            if k in hide or k in DROP:
                continue
            in_cents = cents or k.endswith("_cents")
            name = k[:-6] + "_dollars" if k.endswith("_cents") else k
            if isinstance(v, bool) or v is None:
                out[name] = v
            elif isinstance(v, (int, float)):
                if in_cents:
                    out[name] = _dollars(v)
                elif money and k in ROW_MONEY:
                    out[ROW_MONEY[k]] = _dollars(v)
                else:
                    out[k] = v
            elif isinstance(v, str) and _DAY.match(v.strip()):
                out[k + "_days_ago"] = _ago(v.strip())
            else:
                t = _shape(v, depth + 1, k, hide, many, in_cents)
                if t not in (None, {}, [], ""):
                    out[name] = t
                    if isinstance(v, (list, tuple)) and len(v) > many:
                        out[f"{name}_left_out"] = len(v) - many
        return out
    if isinstance(o, (list, tuple)):
        rows = list(o)[::-1] if key in TIME_LISTS else list(o)
        return [_shape(x, depth + 1, "", hide, many, cents) for x in rows[:many]]
    if isinstance(o, str):
        s = o.strip()
        return _ago(s) if _DAY.match(s) else _say(s, 600)
    if isinstance(o, (int, float)) and not isinstance(o, bool):
        return _dollars(o) if cents else o
    return o if isinstance(o, bool) else None


def _json(resp: Any) -> Any:
    """A route's answer: a JSONResponse's body read back, anything else as it is."""
    body = getattr(resp, "body", None)
    return json.loads(body) if isinstance(body, (bytes, bytearray)) else resp


def _window(args: dict, default: int) -> tuple:
    """(from, to, months) as the Calculator's routes take them: months 3 to 24, from and to as YYYY-MM."""
    got = []
    for k in ("from", "to"):
        v = args.get(k)
        if v in (None, ""):
            got.append(None)
            continue
        if not isinstance(v, str) or not MONTH.fullmatch(v.strip()):
            raise ToolError("Months are YYYY-MM, e.g. 2026-01.")
        got.append(v.strip())
    a, b = got
    if a and b and a > b:
        a, b = b, a
    return a, b, max(3, min(24, _whole(args, "months", default, 24)))


def _clinician(args: dict) -> str:
    who = args.get("who")
    if who in (None, ""):
        return "mohs"
    text = _text(who, 80, "A clinician or a role").strip().lower()
    if text in ROLES or text == "physicians":
        return text
    return _who(who)


def tool_pages(args: dict, ctx: dict) -> dict:
    view = args.get("view")
    if not isinstance(view, str) or view not in VIEWS:
        raise ToolError("Ask for a view: " + ", ".join(VIEWS) + ".")
    _given(args, view, TAKES)
    if view in ANALYSED:
        _need_analysis()            # before the first analysis: said in words, as the pages say it
    a = _api()
    hide = HIDDEN
    if view == "progress":
        got = _page(lambda: a.progress("ask"))
    elif view == "loaded":
        got = _page(lambda: a.meta("ask"))
        hide = HIDDEN | FILE_NAMES
    elif view == "ema_data":
        from . import api_ema
        got = _page(lambda: api_ema.data("ask"))
        hide = HIDDEN | FILE_NAMES
    elif view == "coverage":
        got = _page(lambda: a.coverage("ask"))
    elif view == "appealable":
        payer = _payer_group(_text(args["payer"], 80, "A payer group")) if args.get("payer") not in (None, "") else None
        fam = args.get("service") or None
        if fam is not None and fam not in SERVICES:
            raise ToolError("Unknown service: use " + ", ".join(SERVICES) + ".")
        # by name: the route's arguments grow (its Flags filter came after family), and a caller's name passed in a filter's
        # place is refused as an unknown filter
        got = _page(lambda: a.appeals_appealable(payer=payer, limit=2000, family=fam, flag=None, _="ask"))
    elif view == "mistakes":
        from . import api_results
        got = _json(_page(lambda: api_results.results_mistakes("ask")))
    elif view == "team":
        days = _whole(args, "days", 7, 31)
        got = _page(lambda: a.people(days, "ask"))
    elif view == "uploads_needed":
        got = _page(lambda: a.uploads_needed(100, "ask"))
        got = dict(got, items=[dict(i, note_found=i.get("note") == "found") for i in got.get("items") or [] if isinstance(i, dict)])
    elif view == "calculator":
        who = _clinician(args)
        f, t, months = _window(args, 6)
        got = _page(lambda: a._calculated(who, f, t, months))
    elif view == "asc_rule":
        from . import calculator
        f, t, months = _window(args, 12)
        got = _page(lambda: _activity(calculator.asc_rule, months, f, t))
    else:
        from . import ascrates
        codes = _text(args.get("codes"), 200, "The codes")
        state = _text(args.get("state"), 2, "A state").upper()
        if state and not re.fullmatch(r"[A-Z]{2}", state):
            raise ToolError("A state is two letters, e.g. NY.")
        county = _text(args.get("county"), 60, "A county")
        got = _page(lambda: ascrates.lookup(codes, state or None, county or None, 0, 50))
    if got is None:
        raise ToolError("The page has nothing to show for that.")
    out = _shape(got, hide=hide)
    if len(json.dumps(out, default=str)) > MOST_CHARS:
        out = _shape(got, hide=hide, many=FEWER)
        if len(json.dumps(out, default=str)) > MOST_CHARS:
            raise ToolError(f"The {view} view is too long for one answer here; narrow it (a shorter window, fewer codes).")
    if not isinstance(out, dict):
        out = {"rows": out}
    return dict(out, view=view, words=VIEWS[view][1] + " " + DAYS_WORDS)


TOOLS = [
    {"name": "pages", "description": (
        "The pages and panels no other tool reads, each as its page shows it. view: " +
        " ".join(f"{k}: {v[1]}" for k, v in VIEWS.items()) + " Days come as days ago."),
     "input_schema": {"type": "object", "properties": {
         "view": {"type": "string", "enum": list(VIEWS)},
         "payer": {"type": "string", "description": "appealable: one payer group, spelled as group(by='payer') returns it."},
         "service": {"type": "string", "enum": list(SERVICES), "description": "appealable: only these services."},
         "days": {"type": "integer", "minimum": 1, "maximum": 31, "description": "team: the last this many days (7 by default)."},
         "who": {"type": "string", "description": "calculator: a clinician's name, or mohs, general or apps (the practice's "
                                                  "average of that role; mohs by default)."},
         "from": {"type": "string", "description": "calculator, asc_rule: the first month, YYYY-MM."},
         "to": {"type": "string", "description": "calculator, asc_rule: the last month, YYYY-MM."},
         "months": {"type": "integer", "minimum": 3, "maximum": 24, "description": "calculator, asc_rule: the window in months."},
         "codes": {"type": "string", "description": "asc_rates: the codes, e.g. 17311, 1160 or 11600-11646."},
         "state": {"type": "string", "description": "asc_rates: a state, two letters."},
         "county": {"type": "string", "description": "asc_rates: a county in that state."}},
        "required": ["view"], "additionalProperties": False}},
]
RUN = {"pages": tool_pages}
