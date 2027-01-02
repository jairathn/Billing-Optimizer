"""Ask's money tools (the owner's decisions of 7 Dec 2026; remitwatch/api_chat.py plugs them in): the Fees & takebacks tab
with the payments behind it (payments), and the Write-off policy page with the money given up without a decision (policy).

Each tool runs the code the page's route runs, called the way the route calls it, so a figure Ask gives is the figure the
page shows (CLAUDE.md, "The dashboard is the answer"):
  payments  fees               api.fee_payers (GET /api/fees/payers)
            takebacks          api.findings and api.desk for TAKEBACK, the calls the Fees tab makes (desk.js feesDesk), and
                               the same list with the route's own "window still open" filter (still disputable)
            payments_by_month  api.volume (GET /api/volume): by_month and by_payer_year
            held_back          api.volume's plb rows (the tab's Details chart)
            mips_sequestration api.summary's info rows (the tab's Details: MIPS and the federal 2% reduction)
  policy    given_up           the self-check's stored count (meta selfcheck:given_up, read as results._given_up_selfcheck
                               reads it; GET /api/ops/selfcheck shows it on the Data tab)
            patterns, rarely_paid, contractual, skin, codes, staff    api_ema.policy_table (GET /api/ema/policy)
            hidden             api.hide_list (GET /api/hide)
None of these routes asks for the owner's password, so neither tool does.

What goes out is built field by field from a whitelist: payer names and groups, codes, reasons, months, weeks, years,
counts, dollars (never cents), days from today, the words the pages use, and the staff names the pages show (who decided,
who hid a reason). Never a claim id or the takeback reference that names one, a check or trace number, an item id, or a
note a person typed. A takeback's day goes out as its month and its days left to dispute, and a moment the store keeps (a
decision, a request, a run) as days ago: the tools' one form for a date (with today's date in Ask's instructions that tells
the date, which the pages show too: Ask reads what the person asking may see, the owner's decision of 7 Dec 2026)."""
from __future__ import annotations

import re
from typing import Any, Callable, Optional

from fastapi import HTTPException

from .api_chat import MAX_LIST, MONTH, ToolError, _Req, _api, _days_left, _dollars, _ema, _need_analysis, _refused, _text

DEFAULT_ROWS = 10
PAY_VIEWS = ("fees", "takebacks", "payments_by_month", "held_back", "mips_sequestration")
POLICY_VIEWS = ("given_up", "patterns", "rarely_paid", "contractual", "skin", "codes", "hidden", "staff")
# the filters each view's page can apply. A filter a view cannot apply is refused, never ignored: the held-back chart has no
# payer split, so an answer "for Anthem" from it would be every payer's money under one payer's name
PAY_FILTERS = {"fees": {"payer"}, "takebacks": {"payer", "takebacks"}, "payments_by_month": {"payer", "from", "to"},
               "held_back": {"from", "to"}, "mips_sequestration": set()}
POLICY_FILTERS = {"given_up": {"payer", "reason", "month"}, "patterns": {"payer", "reason", "code"}, "rarely_paid": {"payer", "code"},
                  "contractual": {"payer", "reason"}, "skin": set(), "codes": set(), "hidden": {"payer"}, "staff": {"payer", "reason"}}

# the Fees tab's takebacks (desk.js feesDesk): what the rules still find, those to check (the Worklist's Work now and
# follow-ups due, whatever their age), every one open or started, and those of $5,000 or more
TAKEBACK_LISTS = {"to_check": {"state": "todo", "status": "all"}, "all": {}}
TAKEBACK_LIST_WORDS = {"to_check": "To check", "all": "All takebacks"}
TAKEBACK_BIG_DOLLARS = 5000
MONTHS_SHOWN = 24               # payments_by_month with no months asked: its 24 newest months
HELD_MONTHS_SHOWN = 12          # held_back with no months asked: its 12 newest months
MAX_MONTHS = 60                 # months one answer lists when a span is asked

# The Fees & takebacks tab's own words (desk.js PLB_WORDS and feesDetails); tests/test_ask_money.py reads desk.js and
# checks these are the same
PLB_WORDS = {"WO": "Taken back", "FB": "Forwarding balance", "CS": "Adjustment (payment fees)", "AH": "Origination fee",
             "L6": "Interest", "72": "Authorized return", "J1": "Non-reimbursable"}
MIPS_TITLE = "Medicare quality program (MIPS)"
MIPS_WORDS = "Net adjustment on Medicare lines; a positive number is a bonus."
SEQ_TITLE = "Federal 2% reduction"
SEQ_WORDS = "Withheld on Medicare and Medicare Advantage lines by law; not recoverable."
TAKEBACK_TODO = ("Match each takeback to the payer's letter. Not owed: dispute it. Taken because the claim was wrong: send a "
                 "corrected or new claim.")
FEE_TODO = "Ask each payer or its vendor for direct deposit with no fee."

FEE_WORDS = ("Payment fees: what payment vendors (such as Zelis) take out of a payer's payments, one row per payer as the "
             "remittance names it (the one a request for direct deposit with no fee goes to). The last 12 full months are the "
             "12 before the month the remittances reach (a month still being paid is not a full one). 'what_vendors_took' is "
             "the tab's tile: every fee month, asked or not. 'still_to_ask' and 'payers' are the payers not asked yet; "
             "'asked' are those asked and waiting for the change. On the Fees & takebacks tab each payer opens its request "
             "letter.")
TAKEBACK_WORDS = ("Takebacks: money a payer took back out of a later payment (an overpayment recovery of $500 or more, a "
                  "payment taken back in full, or a payment taken back in part that leaves the service under what the payer "
                  "usually allows, or a second insurer's share under what the first one left), as the Fees & takebacks tab "
                  "lists them. to_check: those in Work now and those "
                  "with a follow-up due, whatever their age. all: every one open or started. still_disputable: the window to "
                  "dispute has not closed (the route's own 'window open' filter). days_left_to_dispute: below zero, it closed "
                  "that many days ago; none, no date. days_left_to_send_a_claim: for a takeback whose dispute has closed and "
                  "whose payer still takes a corrected or new claim for the service (Kentucky Medicaid, 12 months). What to "
                  "do: " + TAKEBACK_TODO)
VOLUME_WORDS = ("Insurer payments from the remittances (835s): what payers paid on their remittances (the payment amounts, net "
                "of what they held back), by payment month since January 2023; patient payments are not in it. By payer and "
                "year lists only a payer-year over $10,000, the 60 largest. No page draws these two lists yet (the Fees & "
                "takebacks tab's Details draws only the money held back), so a person cannot check them on a page.")
HELD_WORDS = ("Money held back from the payers' payments (provider-level adjustments, PLB), by payment month and reason, as the "
              "Fees & takebacks tab's Details chart draws them: a positive amount was held back from a payment, a negative one "
              "was added to it. The chart draws the seven reasons named here; any other is listed with its code.")
GIVEN_UP_TITLE = "Written off with no decision (2025 on)"
GIVEN_UP_WORDS = ("The self-check's own count (the Data tab's Running on its own): every write-off standing now that EMA made "
                  "the day the payer's answer posted, on service from 2025 on, on an item no person let go and no owner-approved "
                  "policy covers; split into the part still inside a window (still_recoverable) and the part already lost. "
                  "The Results tab's 'Given up without a decision' counts since Jan 1, 2026 by its own rule: a different figure "
                  "(the results tool). The staff's decided write-offs are beside it, never in it.")
POLICY_WORDS = ("The Write-off policy page: what EMA writes off, by payer, code and reason. Pursue keeps the items in the work "
                "queue (or sends them there); Accept takes them off at the next run, and they stay findable. Dollars are "
                "estimates against the payer's usual rate (no contract is on file).")
# policy.js POL_KIND and its decision buttons and lines (polSegs, polWhen)
KIND_WORDS = {"write_off": "Written off in EMA", "payer_policy": "A code the payer almost never pays",
              "contractual": "Posted by EMA as contractual"}
DECISION_WORDS = {"pursue": "Pursue", "accept": "Accept", "decide": "Waits for your decision"}
HIDDEN_WORDS = ("Each line keeps one reason off the lists for one payer, or one code for every payer (the owner's rule, made "
                "on the Write-off policy page): its items are under Let go with the note. Show again puts the ones it hid back "
                "on the lists. items and dollars: what each rule itself hides now, not what a person let go by hand.")
SKIN_WORDS = ("The owner's skin substitute policy. On, the skin substitute items nobody has worked are set aside as Not "
              "pursued at the next analysis: off Work now and Today's plan, counted apart as let go by the owner's policy, "
              "never as given up. Off, they are worked like any other, in Work now while inside their windows, with their "
              "label. Only the owner switches it.")
CODES_WORDS = ("Codes not pursued from any payer (the owner's rule): every open item on the code goes to Let go, and so does "
               "every future one; a claim that also holds other codes stays listed for them, without this code. Money owed "
               "back stays listed.")
# said beside a filtered list whose totals line counts the whole page (the fees view says the same of its own totals)
FILTER_WORDS = "The totals and counts are the whole page's (every payer, reason and code); the rows are those that match."
STAFF_WORDS = ("Decided by staff, settled by the patient: written off by staff in EMA, a charge taken off a claim, a patient's "
               "share taken off, or a decision not to appeal in EMA's billing notes. A person decided each one, so none is "
               "given up without a decision; what can still be recovered is said beside it.")
# the staff's write-offs by the rule that counted them (settled.STAFF_RULES, DECIDED_RULES), in the page's own words
STAFF_RULE_WORDS = {"staff_writeoff": "Written off by staff in EMA", "charge_removed": "A charge taken off a claim",
                    "patient_share_written_off": "A patient's share taken off",
                    "decided_no_appeal": "A decision not to appeal in EMA's billing notes"}


# ---------------------------------------------------------------------------------------------------------- helpers
def _call(fn: Callable, *args, **kw) -> Any:
    """A page's function, called as its route calls it. What the route would answer with an HTTP error (the storage out of
    reach on a serverless host) is told to the model in words."""
    try:
        return fn(*args, **kw)
    except HTTPException as exc:        # said in the page's own words, and logged (api_chat._refused)
        raise ToolError(_refused(exc)) from None


def _usd(cents: Any) -> Optional[float]:
    """Dollars of a stored cents figure; a figure the run did not work out (None) stays None, never $0."""
    if isinstance(cents, bool) or not isinstance(cents, (int, float)):
        return None
    return _dollars(cents)


def _count(n: Any) -> Optional[int]:
    if isinstance(n, bool) or not isinstance(n, (int, float)):
        return None
    return int(n)


def _ago(stamp: Any) -> Optional[int]:
    """Days from a moment the store keeps (a decision, a request, a run: what the pages show as the practice's day) to
    today, where the practice is."""
    from . import runtime
    left = _days_left(runtime.practice_date(str(stamp))) if stamp else None
    return -left if left is not None else None


def _limit(args: dict, default: int = DEFAULT_ROWS) -> int:
    """How many rows of a list: a whole number (as a number, or digits), held between 1 and MAX_LIST as the other tools
    hold theirs; anything else is told to the model."""
    raw = args.get("limit")
    if raw is None:
        return default
    if isinstance(raw, float) and raw.is_integer():
        raw = int(raw)
    elif isinstance(raw, str) and raw.strip().isdigit():
        raw = int(raw.strip())
    if isinstance(raw, bool) or not isinstance(raw, int):
        raise ToolError(f"limit is a whole number from 1 to {MAX_LIST}.")
    return max(1, min(raw, MAX_LIST))


def _cut(rows: list, n: int) -> tuple[list, int]:
    return rows[:n], max(0, len(rows) - n)


def _view(tool: dict, args: dict, filters: dict) -> str:
    """The view asked for, after checking the call: a key the tool does not take, or a filter the view's page cannot
    apply, is told to the model (limit is taken by every view: it only says how many rows of a list to show)."""
    props = tool["input_schema"]["properties"]
    extra = sorted(set(args) - set(props))
    if extra:
        raise ToolError(f"The {tool['name']} tool takes {', '.join(props)}; not {', '.join(extra)}.")
    view = args.get("view") or props["view"]["enum"][0]
    if not isinstance(view, str) or view not in filters:
        raise ToolError(f"Unknown view: use {', '.join(filters)}.")
    off = sorted(k for k in args if k not in ("view", "limit") and args.get(k) not in (None, "") and k not in filters[view])
    if off:
        takes = sorted(filters[view])
        raise ToolError(f"The {view} view cannot be narrowed by {', '.join(off)}"
                        + (f": it takes {', '.join(takes)}." if takes else ": it takes no filter."))
    return view


def _words_of(args: dict, key: str, n: int = 120) -> Optional[str]:
    """A typed filter (a payer, a reason, a code): plain text, compared without case; None when not given."""
    v = args.get(key)
    if v is None:
        return None
    if not isinstance(v, str):
        raise ToolError(f"{key} is text.")
    t = _text(v, n).lower()
    return t or None


def _has(want: Optional[str], *names: Any) -> bool:
    return want is None or any(want in str(x or "").lower() for x in names)


def _span(args: dict) -> tuple[Optional[str], Optional[str]]:
    """The months asked for (YYYY-MM), in order; (None, None) when none."""
    got = []
    for k in ("from", "to"):
        v = args.get(k)
        if v is None or v == "":
            got.append(None)
            continue
        if not isinstance(v, str) or not MONTH.fullmatch(v.strip()):
            raise ToolError("Months are YYYY-MM, e.g. 2026-01.")
        got.append(v.strip())
    a, b = got
    if a and b and a > b:
        a, b = b, a
    return a, b


def _in_span(month: Any, lo: Optional[str], hi: Optional[str]) -> bool:
    m = str(month or "")[:7]
    return bool(m) and (lo is None or m >= lo) and (hi is None or m <= hi)


def _reason_words(reason: Any) -> str:
    """A payer's reason code in words (codes.CARC, as the Write-off policy page words it: api_ema._reason_text)."""
    return _ema()._reason_text(str(reason or "")) if reason else ""


# --------------------------------------------------------------------------------------------------------- payments
PAYMENTS_TOOL = {
    "name": "payments",
    "description": "The Fees & takebacks tab and the payments behind it, from the tab's own code. view fees (default): what "
                   "payment vendors such as Zelis take out of payments, by payer: the last 12 full months, since the first fee, "
                   "the vendors, and the payers already asked. view takebacks: money payers took back: those to check and "
                   "every one (counts, dollars, how many at $5,000 or more, how many can still be disputed) and the takebacks "
                   "themselves (payer, month taken, dollars, days left to dispute or to send a claim, status). view payments_by_month: what "
                   "insurers paid by payment month, and by payer and year, from the remittances (no patient payments). view "
                   "held_back: money held back from payments by month and reason (taken back, payment fees, interest and the "
                   "rest). view mips_sequestration: Medicare's MIPS adjustment and the federal 2% reduction by year.",
    "input_schema": {"type": "object", "properties": {
        "view": {"type": "string", "enum": list(PAY_VIEWS)},
        "payer": {"type": "string", "description": "Only this payer: part of its name as the page shows it (fees, "
                                                   "payments_by_month) or of its payer group (takebacks)."},
        "takebacks": {"type": "string", "enum": list(TAKEBACK_LISTS),
                      "description": "Which takebacks to list: to_check (default, as the tab opens) or all."},
        "from": {"type": "string", "description": "First month, YYYY-MM (payments_by_month, held_back)."},
        "to": {"type": "string", "description": "Last month, YYYY-MM (payments_by_month, held_back)."},
        "limit": {"type": "integer", "minimum": 1, "maximum": MAX_LIST, "description": "Rows of a list (default 10)."}},
        "additionalProperties": False},
}


def _fee_row(p: dict, asked: bool = False) -> dict:
    out = {"payer": p.get("payer_name") or None, "payer_group": p.get("payer_group"),
           "dollars_last_12_full_months": _usd(p.get("cents12")), "dollars_since_first_fee": _usd(p.get("cents")),
           "months_with_a_fee": _count(p.get("months")), "first_fee_month": p.get("first_month"),
           "last_fee_month": p.get("last_month"), "vendors": [str(v) for v in p.get("vendors") or []]}
    if asked:
        out["asked_days_ago"] = _ago(p.get("asked"))
    return out


def _fees(args: dict) -> dict:
    want, lim = _words_of(args, "payer"), _limit(args)
    fp = _call(_api().fee_payers, _="ask")
    every, asked_all = list(fp.get("payers") or []), list(fp.get("asked") or [])
    payers = [p for p in every if _has(want, p.get("payer_name"), p.get("payer_group"))]
    asked = [p for p in asked_all if _has(want, p.get("payer_name"), p.get("payer_group"))]
    if want and not payers and not asked:
        names = sorted({str(p.get("payer_name") or "") for p in every + asked_all} - {""})
        # (an answer, never a failure: that a payer takes no such fee is what was asked)
        return {"view": "fees", "words": FEE_WORDS, "payers": [],
                "none": "No payment fee is on file from a payer of that name. " + ("Those with fees: " + "; ".join(names[:15]) + "." if names else
                                                                                   "No payer has any.")}
    h = fp.get("history") or {}
    shown, left = _cut(payers, lim)
    shown_asked, left_asked = _cut(asked, lim)
    out = {"view": "fees", "words": FEE_WORDS, "what_to_do": FEE_TODO,
           "last_12_full_months": {"from": fp.get("from"), "to": fp.get("to")},
           "what_vendors_took": {"dollars_last_12_full_months": _usd(h.get("cents12")),
                                 "payers_last_12_full_months": _count(h.get("payers12")),
                                 "dollars_since_first_fee": _usd(h.get("cents")), "first_fee_month": h.get("since")},
           "still_to_ask": {"payers_still_charging": _count(fp.get("payers12")), "dollars_last_12_full_months": _usd(fp.get("cents12")),
                            "dollars_since_first_fee": _usd(fp.get("cents")),
                            # the page's own line: "N payers still charging; K more with no fee in that time" (desk.js
                            # feesDesk's older: every payer listed less those charging in the 12 months)
                            "more_payers_with_no_fee_in_that_time": max(0, len(every) - int(fp.get("payers12") or 0))},
           "payers": [_fee_row(p) for p in shown],
           # the page's own heading: "Asked, waiting for the change: N payers, $X in the last 12 full months" (desk.js
           # feeListHtml adds the asked payers' 12-month dollars)
           "asked": {"payers": len(asked_all), "dollars_last_12_full_months": _dollars(sum(int(p.get("cents12") or 0) for p in asked_all)),
                     "rows": [_fee_row(p, asked=True) for p in shown_asked]}}
    if left:
        out["payers_left_out"] = left
    if left_asked:
        out["asked"]["rows_left_out"] = left_asked
    if want:
        out["payer_filter"] = "The totals are the whole tab's; the rows are the payers that match."
    return out


def _takeback_finds(payer: Optional[str]) -> Callable:
    a = _api()

    def find(**kw) -> dict:
        # GET /api/findings as the Fees tab asks it (desk.js feesDesk's tb: signal, status and live), every other
        # parameter at the route's own default
        q = dict(signal="TAKEBACK", category=None, payer=payer, year=None, status="open,in_progress", severity=None,
                 actionable=None, q=None, provider=None, code=None, deadline=None, handling=None, patient_of=None,
                 sort="shortfall", limit=1, offset=0, kind=None, live=1, paid=0, min=0, ema=None, state=None,
                 work_state=None, ema_outcome=None, source=None, owner_last=0, owner=None, pattern=None, family=None,
                 request=_Req(), _="ask")
        q.update(kw)
        res = _call(a.findings, **q)
        return res if isinstance(res, dict) else {}
    return find


def _takeback_payer(args: dict) -> tuple[Optional[str], Optional[str]]:
    """The payer group a typed payer names, among the payer groups the takebacks hold (the route's own groups:
    sort=payer_money): the route filters by the group exactly. Beside it, in words, that no takeback is from such a payer."""
    want = _words_of(args, "payer")
    if want is None:
        return None, None
    groups = [str(g.get("payer_group") or "") for g in _takeback_finds(None)(sort="payer_money").get("groups") or []]
    groups = [g for g in groups if g]
    exact = [g for g in groups if g.lower() == want]
    hits = exact or [g for g in groups if want in g.lower()]
    if len(hits) == 1:
        return hits[0], None
    if not hits:
        return None, "No open takeback is from a payer of that name. " + ("The payers with takebacks: " + "; ".join(groups[:15]) + "."
                                                                          if groups else "There are none from any payer.")
    raise ToolError("More than one payer matches: " + "; ".join(hits[:10]) + ".")


def _counted(res: dict) -> dict:
    return {"items": int(res.get("total") or 0), "dollars": _dollars(res.get("shortfall_cents"))}


def _takebacks(args: dict) -> dict:
    from .insights import STATUS_LABELS
    which = args.get("takebacks") or "to_check"
    if not isinstance(which, str) or which not in TAKEBACK_LISTS:
        raise ToolError("takebacks is to_check or all.")
    lim = _limit(args)
    payer, none = _takeback_payer(args)
    if none:                    # (an answer, never a failure: that a payer took nothing back is what was asked)
        return {"view": "takebacks", "words": TAKEBACK_WORDS, "rows": [], "none": none}
    find = _takeback_finds(payer)
    a = _api()
    todo = TAKEBACK_LISTS["to_check"]
    now, tb_all, tb_big = find(**todo), find(), find(min=TAKEBACK_BIG_DOLLARS)
    # the tab's "Most: <payer> (n)": the first payer pile of the first kind of work, as the tab reads it from /api/desk
    dk = _call(a.desk, category="fees", payer=payer, min=0, status=todo["status"], deadline=None, signal="TAKEBACK",
               paid=0, tiles=0, kind=None, reason=None, q=None, year=None, handling=None, ema=None, state=todo["state"],
               tileset="all", owner=None, pattern=None, family=None, request=_Req(), _="ask")
    kinds = ((dk or {}).get("scope") or {}).get("kinds") or []
    top = ((kinds[0].get("piles") or [None])[0] if kinds else None) or None
    # still disputable: the same lists under the route's own "window still open" filter (api._filters' valid: the day
    # to dispute by has not passed)
    open_now, open_all = find(deadline="valid", **todo), find(deadline="valid")
    listed = find(sort="paid", limit=lim, **TAKEBACK_LISTS[which])           # the tab's list: newest taken first
    items = [r for r in listed.get("items") or [] if isinstance(r, dict)][:lim]
    rows = [{"payer": r.get("payer_group"), "month_taken": str(r.get("payment_date") or "")[:7] or None,
             "dollars": _dollars(r.get("shortfall_cents")), "days_left_to_dispute": _days_left(r.get("appeal_deadline")),
             **({"days_left_to_send_a_claim": _days_left(r.get("closes_on"))} if r.get("late_kind") == "corrected" and r.get("late_until") else {}),
             "status": STATUS_LABELS.get(str(r.get("status") or ""), r.get("status"))} for r in items]
    out = {"view": "takebacks", "words": TAKEBACK_WORDS,
           "to_check": dict(_counted(now), still_disputable=_counted(open_now)),
           "all": dict(_counted(tb_all), still_disputable=_counted(open_all), at_5000_or_more=_counted(tb_big)),
           "most_to_check": {"payer": top.get("payer"), "items": _count(top.get("n")), "dollars": _usd(top.get("cents"))}
           if isinstance(top, dict) else None,
           "list": TAKEBACK_LIST_WORDS[which], "rows": rows, "shown": len(rows),
           "left_out": max(0, int(listed.get("total") or 0) - len(rows))}
    if payer:
        out["payer"] = payer
    return out


# (superseded: an older version of a remittance also on file)
ONE_PAYER_BY_MONTH = ("SELECT substr(payment_date,1,7) AS month, SUM(payment_amount_cents) AS cents FROM transactions WHERE superseded = 0 AND "
                      "payer_name LIKE '%the payer%' GROUP BY month ORDER BY month DESC")


def _payments_by_month(args: dict) -> dict:
    lo, hi = _span(args)
    want, lim = _words_of(args, "payer"), _limit(args, MAX_LIST)
    vol = _call(_api().volume, _="ask")
    months = [r for r in (vol.get("by_month") or []) if _in_span(r.get("month"), lo, hi)][::-1]     # newest first
    shown, left = _cut(months, MAX_MONTHS if (lo or hi) else MONTHS_SHOWN)
    years = (lo[:4] if lo else None, hi[:4] if hi else None)
    payer_years = [r for r in vol.get("by_payer_year") or []
                   if _has(want, r.get("payer_name")) and (years[0] is None or str(r.get("year")) >= years[0])
                   and (years[1] is None or str(r.get("year")) <= years[1])]
    py_shown, py_left = _cut(payer_years, lim)
    out = {"view": "payments_by_month", "words": VOLUME_WORDS,
           "months": [{"month": r.get("month"), "remittances": _count(r.get("remits")), "insurer_dollars": _usd(r.get("paid_cents"))}
                      for r in shown],
           "by_payer_and_year": [{"payer": r.get("payer_name"), "year": r.get("year"), "remittances": _count(r.get("remits")),
                                  "insurer_dollars": _usd(r.get("paid_cents"))} for r in py_shown]}
    if left:
        out["months_left_out"] = left
    if py_left:
        out["payer_years_left_out"] = py_left
    if want:
        # the route adds every payer's payments by month, never one payer's: with a payer asked, the months would be
        # every payer's money under its name
        del out["months"]
        out.pop("months_left_out", None)
        out["payer_note"] = ("By payment month the route counts every payer together, never one payer: only by payer and year "
                             "is one payer's." + ("" if payer_years else " No payer-year over $10,000 matches that payer name.")
                             + " One payer by month is a query: " + ONE_PAYER_BY_MONTH)
    return out


def _held_back(args: dict) -> dict:
    lo, hi = _span(args)
    vol = _call(_api().volume, _="ask")
    by: dict[str, list] = {}
    for r in vol.get("plb") or []:
        if not _in_span(r.get("month"), lo, hi):
            continue
        code = str(r.get("reason_code") or "")
        by.setdefault(str(r.get("month"))[:7], []).append(
            {"reason": code, "words": PLB_WORDS.get(code) or f"Other provider-level adjustment ({code or 'no code'})",
             "adjustments": _count(r.get("n")), "dollars": _usd(r.get("cents"))})
    months = [{"month": m, "reasons": by[m]} for m in sorted(by, reverse=True)]       # newest first
    shown, left = _cut(months, MAX_MONTHS if (lo or hi) else HELD_MONTHS_SHOWN)
    out = {"view": "held_back", "words": HELD_WORDS, "months": shown}
    if left:
        out["months_left_out"] = left
    return out


def _mips_sequestration(args: dict) -> dict:
    # the Overview's summary, as the tab's Details reads it (index.html loadSummary: the year and status the page holds;
    # its info rows are every year's whatever the two)
    s = _call(_api().summary, year=None, status="open", _="ask")
    info = [r for r in (s or {}).get("info") or [] if isinstance(r, dict)]

    def years(signal: str) -> list[dict]:
        got = [r for r in info if r.get("signal") == signal]
        got.sort(key=lambda r: str(r.get("year") or ""), reverse=True)             # newest year first
        return [{"year": r.get("year"), "dollars": _usd(r.get("shortfall_cents"))} for r in got]
    return {"view": "mips_sequestration", "words": "For information: neither is money to recover.",
            "mips": {"title": MIPS_TITLE, "words": MIPS_WORDS, "years": years("MIPS_ADJUSTMENT")},
            "federal_2_percent_reduction": {"title": SEQ_TITLE, "words": SEQ_WORDS, "years": years("SEQUESTRATION")}}


def tool_payments(args: dict, ctx: dict) -> dict:
    view = _view(PAYMENTS_TOOL, args, PAY_FILTERS)
    _need_analysis("findings", "transactions")         # the Fees tab before the first analysis: nothing to count yet
    return {"fees": _fees, "takebacks": _takebacks, "payments_by_month": _payments_by_month, "held_back": _held_back,
            "mips_sequestration": _mips_sequestration}[view](args)


# ----------------------------------------------------------------------------------------------------------- policy
POLICY_TOOL = {
    "name": "policy",
    "description": "The Write-off policy page and the money EMA wrote off, from the pages' own code. view given_up "
                   "(default): what EMA wrote off with no decision (2025 on): dollars, the part still recoverable and the part "
                   "lost, by payer, reason and month of service, and week by week. view patterns: write-off patterns (payer, "
                   "code, reason) with dollars, what is still appealable, the decision and who made it. view rarely_paid: "
                   "codes a payer almost never pays, with the share it paid. view contractual: reasons EMA posts as "
                   "contractual. view skin: the skin substitute policy and what it lets go. view codes: codes not pursued from "
                   "any payer (77600). view hidden: reasons hidden for a payer and what each hides. view staff: write-offs "
                   "staff decided in EMA, the owner's switches and the nothing-at-stake floor. Never a pattern's items.",
    "input_schema": {"type": "object", "properties": {
        "view": {"type": "string", "enum": list(POLICY_VIEWS)},
        "payer": {"type": "string", "description": "Only this payer group (or part of its name)."},
        "reason": {"type": "string", "description": "Only this payer's reason code, e.g. CO-197 or 197."},
        "code": {"type": "string", "description": "Only this procedure code (patterns, rarely_paid)."},
        "month": {"type": "string", "description": "Only this month of service, YYYY-MM (given_up)."},
        "limit": {"type": "integer", "minimum": 1, "maximum": MAX_LIST, "description": "Rows of a list (default 10)."}},
        "additionalProperties": False},
}


_REASON = re.compile(r"(?:(CO|PR|OA|PI|CR)-?)?([A-Z0-9]{1,5})")


def _reason_parts(reason: Any) -> tuple[Optional[str], str]:
    """A reason code's group and code: CO-197 is (CO, 197); a bare 197 (how the self-check and the staff's write-offs keep
    a reason) is (None, 197)."""
    s = str(reason or "").upper().replace(" ", "")
    m = _REASON.fullmatch(s)
    return (m.group(1), m.group(2)) if m else (None, s)


def _reason_of(args: dict) -> Optional[tuple[Optional[str], str]]:
    """A typed reason code (CO-197, CO197 or 197) as its group and code."""
    r = _words_of(args, "reason", 12)
    if r is None:
        return None
    r = r.upper().replace(" ", "")
    if not _REASON.fullmatch(r):
        raise ToolError("A reason code is like CO-197 or 197.")
    return _reason_parts(r)


def _reason_hit(want: Optional[tuple[Optional[str], str]], reason: Any) -> bool:
    """Whether a row's reason is the one asked: the same code, in the same group where both name one (197 is CO-197,
    OA-197 and 197; CO-197 is CO-197 and a bare 197, never OA-197)."""
    if want is None:
        return True
    group, code = _reason_parts(reason)
    return code == want[1] and (want[0] is None or group is None or group == want[0])


def _code_of(args: dict) -> Optional[str]:
    c = _words_of(args, "code", 12)
    if c is None:
        return None
    c = c.upper()
    if not re.fullmatch(r"[A-Z0-9]{1,8}", c):
        raise ToolError("A code is letters and digits, e.g. 99213.")
    return c


def _month_of(args: dict) -> Optional[str]:
    m = args.get("month")
    if m is None or m == "":
        return None
    if not isinstance(m, str) or not MONTH.fullmatch(m.strip()):
        raise ToolError("A month is YYYY-MM, e.g. 2026-03.")
    return m.strip()


def _given_up(args: dict) -> dict:
    from . import results, runtime
    want, reason, month, lim = _words_of(args, "payer"), _reason_of(args), _month_of(args), _limit(args, 15)
    conn = _call(_api().db)
    try:
        # the stored figure as results._given_up_selfcheck reads it (meta selfcheck:given_up); its parts from the same row
        g = results._given_up_selfcheck(conn, runtime.practice_today())
        stored = results._meta(conn, "selfcheck:given_up", None) if g else None
    finally:
        conn.close()
    if not g:
        return {"view": "given_up", "title": GIVEN_UP_TITLE, "ready": False,
                "message": "The self-check has not counted it yet: the next analysis run does."}
    raw = stored if isinstance(stored, dict) else {}

    def money(r: dict) -> dict:
        rc, lc = r.get("recoverable_cents"), r.get("lost_cents")
        # a cell's dollars as the self-check totals and sorts them (selfcheck.given_up: recoverable plus lost)
        total = (int(rc or 0) + int(lc or 0)) if rc is not None or lc is not None else None
        return {"items": _count(r.get("items")), "dollars": _usd(total), "still_recoverable_dollars": _usd(rc), "lost_dollars": _usd(lc)}
    by_payer = [dict({"payer": r.get("payer_group")}, **money(r)) for r in raw.get("by_payer") or [] if isinstance(r, dict)
                and _has(want, r.get("payer_group"))]
    by_reason = [dict({"reason": r.get("reason"), "words": _reason_words(r.get("reason"))}, **money(r))
                 for r in raw.get("by_reason") or [] if isinstance(r, dict) and _reason_hit(reason, r.get("reason"))]
    by_month = [dict({"service_month": r.get("month")}, **money(r)) for r in raw.get("by_month") or [] if isinstance(r, dict)
                and (month is None or r.get("month") == month)]
    weeks = [w for w in g.get("weeks") or [] if isinstance(w, dict)][::-1]            # newest first (kept 26 weeks)
    staff = raw.get("by_staff") if isinstance(raw.get("by_staff"), dict) else {}
    out = {"view": "given_up", "title": GIVEN_UP_TITLE, "words": GIVEN_UP_WORDS, "ready": True, "counted_days_ago": _ago(g.get("at")),
           "items": _count(g.get("n")), "dollars": _usd(g.get("cents")), "still_recoverable_dollars": _usd(g.get("recoverable_cents")),
           "lost_dollars": _usd(raw.get("lost_cents")),
           "window_judged_by_the_payers_appeal_window_dollars": _usd(raw.get("window_from_payer_cents")),
           "no_date_counted_as_recoverable_dollars": _usd(raw.get("window_unknown_cents")),
           "written_off_at_posting_with_no_item_dollars": _usd(raw.get("with_no_item_cents")),
           "by_payer": by_payer[:lim], "by_reason": by_reason[:lim], "by_service_month": by_month[:lim],
           "weeks": [{"week": w.get("week"), "dollars": _usd(w.get("cents")), "still_recoverable_dollars": _usd(w.get("recoverable_cents")),
                      "lost_dollars": _usd(w.get("lost_cents")), "items": _count(w.get("items")),
                      "staff_decided_dollars": _usd(w.get("staff_cents")), "staff_decided_items": _count(w.get("staff_items"))}
                     for w in weeks],
           "staff_decided_when_counted": {"items": _count(staff.get("items")), "dollars": _usd(staff.get("cents")),
                                          "still_recoverable_dollars": _usd(staff.get("recoverable_cents")),
                                          "lost_dollars": _usd(staff.get("lost_cents"))} if staff else None,
           "lists_hold": "The self-check keeps the 15 largest payers, reasons and months of service, largest first."}
    if want or reason or month:
        # the cells the self-check keeps (payer group, reason and month of service; its 200 largest), those that match: the
        # totals and the lists are worked out from them, so a payer's figure is that payer's, never every payer's under its
        # name; what it keeps for every payer together goes apart, named so
        every = [r for r in raw.get("rows") or [] if isinstance(r, dict)]
        cells = [r for r in every if _has(want, r.get("payer_group")) and _reason_hit(reason, r.get("reason"))
                 and (month is None or r.get("month") == month)]
        tot = _cells_by(cells, None)
        out.update(items=tot["items"], dollars=_dollars(tot["recoverable_cents"] + tot["lost_cents"]),
                   still_recoverable_dollars=_dollars(tot["recoverable_cents"]), lost_dollars=_dollars(tot["lost_cents"]),
                   by_payer=[dict({"payer": r["payer_group"]}, **money(r)) for r in _cells_by(cells, "payer_group")][:lim],
                   by_reason=[dict({"reason": r["reason"], "words": _reason_words(r["reason"])}, **money(r))
                              for r in _cells_by(cells, "reason")][:lim],
                   by_service_month=[dict({"service_month": r["month"]}, **money(r)) for r in _cells_by(cells, "month")][:lim],
                   lists_hold="Worked out from the cells that match, largest first.",
                   worked_out_from=_cells_words(every, g))
        out["every_payer"] = dict({"words": "The self-check keeps these for every payer together, never split by payer, reason or "
                                            "month: they are not this filter's figures."},
                                  **{k: out.pop(k) for k in ("weeks", "window_judged_by_the_payers_appeal_window_dollars",
                                                             "no_date_counted_as_recoverable_dollars",
                                                             "written_off_at_posting_with_no_item_dollars", "staff_decided_when_counted")})
        shown, left = _cut(cells, lim)
        out["cells"] = [dict({"payer": r.get("payer_group"), "reason": r.get("reason"), "service_month": r.get("month")}, **money(r))
                        for r in shown]
        out["cells_left_out"] = left
        out["cells_hold"] = "The cells are the self-check's 200 largest (payer, reason and month of service), largest first."
    return out


def _cells_by(cells: list[dict], key: Optional[str]) -> Any:
    """The self-check's cells added up by one of their keys (payer group, reason, month of service), the most dollars
    first; with no key, their whole: {items, recoverable_cents, lost_cents}."""
    agg: dict = {}
    for r in cells:
        a = agg.setdefault(r.get(key) if key else None, {"items": 0, "recoverable_cents": 0, "lost_cents": 0})
        a["items"] += int(r.get("items") or 0)
        a["recoverable_cents"] += int(r.get("recoverable_cents") or 0)
        a["lost_cents"] += int(r.get("lost_cents") or 0)
    if not key:
        return agg.get(None) or {"items": 0, "recoverable_cents": 0, "lost_cents": 0}
    rows = [dict({key: k}, **v) for k, v in agg.items()]
    return sorted(rows, key=lambda r: (-(r["recoverable_cents"] + r["lost_cents"]), str(r[key])))


def _cells_words(every: list[dict], g: dict) -> str:
    """Whether the cells the self-check kept are all it counted: then a filter's figures are exact; else they are worked
    out from its 200 largest, and the smaller cells' items and dollars (every payer's together) are said beside them."""
    kept = _cells_by(every, None)
    more_n = int(g.get("n") or 0) - kept["items"]
    more_c = int(g.get("cents") or 0) - kept["recoverable_cents"] - kept["lost_cents"]
    if more_n <= 0 and more_c <= 0:
        return ("Worked out from the self-check's cells (payer, reason and month of service) that match: it kept every cell it "
                "counted, so these are this filter's own figures.")
    return (f"Worked out from the self-check's 200 largest cells (payer, reason and month of service) that match. The smaller "
            f"cells it did not keep hold {max(more_n, 0):,} more item{'s' if more_n != 1 else ''} and ${max(more_c, 0) / 100:,.2f} "
            "for every payer together, not split here: this filter's figures can be up to that much higher.")


def _policy_table() -> dict:
    ema = _ema()
    try:
        with ema._conn() as c:                  # GET /api/ema/policy: policy_table on the store or the dashboard's copy
            return ema.policy_table(c)
    except HTTPException as exc:        # said in the page's own words, and logged (api_chat._refused)
        raise ToolError(_refused(exc)) from None


def _decision(p: dict) -> dict:
    out = {"decision": p.get("decision"), "decision_words": DECISION_WORDS.get(str(p.get("decision") or ""), p.get("decision"))}
    if p.get("decided_by"):
        out.update(decided_by=p.get("decided_by"), decided_days_ago=_ago(p.get("decided_at")))
    if p.get("pending"):
        out["next_run_applies_it"] = True
    return out


def _pattern_filters(args: dict) -> tuple:
    """The filters of a view of the policy table (payer, reason, code) and its rows, checked before the table is read."""
    return _words_of(args, "payer"), _reason_of(args), _code_of(args), _limit(args)


def _pattern_rows(t: dict, kind: str, flt: tuple) -> list[dict]:
    """The table's rows of one kind, as the page shows them (its order), that the filters keep. A reason EMA posts as
    contractual is every row carrying such items (policy_table's own c7: a write-off pattern of the same key joins it)."""
    want, reason, code, _lim = flt
    rows = []
    for p in t.get("patterns") or []:
        if not isinstance(p, dict):
            continue
        mine = p.get("contractual_items") if kind == "contractual" else p.get("kind") == kind
        if mine and _has(want, p.get("payer_group")) and _reason_hit(reason, p.get("reason")) \
                and (code is None or str(p.get("code") or "").upper() == code):
            rows.append(p)
    return rows


def _patterns(args: dict) -> dict:
    flt = _pattern_filters(args)
    lim = flt[-1]
    t = _policy_table()
    rows = _pattern_rows(t, "write_off", flt)
    shown, left = _cut(rows, lim)
    tot = t.get("totals") or {}
    dc, c7 = tot.get("decide") or {}, tot.get("contractual") or {}
    out = {"view": "patterns", "words": POLICY_WORDS, "kind": KIND_WORDS["write_off"], "analysed_days_ago": _ago(t.get("run_at")),
           # the page's totals line (policy.js polTotalsHtml): every row of the table, the write-off patterns' money, and
           # the two other kinds in a line each
           "totals": {"patterns_on_the_page": len(t.get("patterns") or []), "items": _count(tot.get("items")),
                      "dollars": _usd(tot.get("cents")), "still_appealable_items": _count(tot.get("appealable")),
                      "still_appealable_dollars": _usd(tot.get("appealable_cents")),
                      "only_inside_the_payers_own_limit_items": _count(tot.get("legal_only")),
                      "only_inside_the_payers_own_limit_dollars": _usd(tot.get("legal_only_cents")), **_later_window(tot),
                      "patterns_accepted": _count(tot.get("accepted")),
                      "codes_a_payer_almost_never_pays_waiting_for_your_decision": _waits(dc),
                      "reasons_ema_posts_as_contractual": {"reasons": _count(c7.get("patterns")), "items": _count(c7.get("items")),
                                                           "written_off_dollars": _usd(c7.get("written_off_cents"))}},
           "rows": [dict({"payer": p.get("payer_group"), "code": p.get("code") or None, "modifier": p.get("modifier") or None,
                          "reason": p.get("reason") or None, "reason_words": p.get("reason_text") or None,
                          "items": _count(p.get("items")), "dollars": _usd(p.get("cents")),
                          "still_appealable_items": _count(p.get("appealable")), "still_appealable_dollars": _usd(p.get("appealable_cents")),
                          "only_inside_the_payers_own_limit_items": _count(p.get("legal_only")),
                          "only_inside_the_payers_own_limit_dollars": _usd(p.get("legal_only_cents")), **_later_window(p),
                          "by_emas_rule": _count(p.get("auto")), "paid_later_before_share": p.get("later_paid_share"),
                          "not_priced": {"items": _count(p.get("upper_n")), "up_to_dollars": _usd(p.get("upper_cents"))}
                          if p.get("upper_n") else None}, **_decision(p)) for p in shown],
           "shown": len(shown), "left_out": left}
    if any(flt[:3]):
        out["filter_words"] = FILTER_WORDS
    return out


def _later_window(p: dict) -> dict:
    """What only a later window still holds, past the items' own last day (a corrected claim, a dispute, a reopening), where
    there is any: it can still be recovered, and is not in the part still appealable (policy.js polLater)."""
    return ({"past_their_own_deadline_with_a_later_window_still_open_items": _count(p["later_only"]),
             "past_their_own_deadline_with_a_later_window_still_open_dollars": _usd(p.get("later_only_cents"))} if p.get("later_only") else {})


def _waits(dc: dict) -> dict:
    """What the policy page's totals say waits for the owner under the codes a payer almost never pays (totals.decide):
    denials, and the lines a remittance left out where there are any (policy.js policyWaits)."""
    left = int(dc.get("left_out_n") or 0)
    return {"codes": _count(dc.get("patterns")), "denials": _count(int(dc.get("items") or 0) - left),
            **({"lines_a_remittance_left_out": _count(left)} if left else {}), "dollars": _usd(dc.get("cents"))}


def _rarely_paid(args: dict) -> dict:
    flt = _pattern_filters(args)
    lim = flt[-1]
    t = _policy_table()
    rows = _pattern_rows(t, "payer_policy", flt)
    shown, left = _cut(rows, lim)
    dc = (t.get("totals") or {}).get("decide") or {}

    def row(p: dict) -> dict:
        r = p.get("research") if isinstance(p.get("research"), dict) else {}
        return dict({"payer": p.get("payer_group"), "code": p.get("code") or None, "services": p.get("modifier") or None,
                     "share_paid": p.get("later_paid_share"), "lines_paid": _count(p.get("paid")),
                     "lines_answered": _count(p.get("answered")), "denials": _count(p.get("items")), "dollars": _usd(p.get("cents")),
                     "research": r.get("verdict_words") or ("Not researched yet" if not r else None),
                     "decided_for_every_date": True if p.get("decided_on") else None,
                     # NA1: lines a remittance of the payer left out, apart from its denials (policy.js polLeftOut)
                     **({"lines_a_remittance_left_out": {"lines": _count(p["left_out_n"]), "dollars": _usd(p.get("left_out_cents")),
                                                         "on_no_list_until_pursue": not (p.get("decided_by") or p.get("decided_at"))}}
                        if p.get("left_out_n") else {})}, **_decision(p))
    return {"view": "rarely_paid", "words": POLICY_WORDS, "kind": KIND_WORDS["payer_policy"],
            "how": "Their denials stay in the Worklist, pursued (nothing is accepted by default); Accept takes them off Work "
                   "now at the next run. share_paid: of the lines this payer answered for the code, the share it paid."
                   + (" A line a remittance of the payer left out (it answered the claim's other lines and did not name this "
                      "one) has no denial to appeal: it is on no list until someone presses Pursue for the code."
                      if any(p.get("left_out_n") for p in rows) else ""),
            "waiting_for_your_decision": _waits(dc),
            "rows": [row(p) for p in shown], "shown": len(shown), "left_out": left,
            **({"filter_words": FILTER_WORDS} if any(flt[:3]) else {})}


def _contractual(args: dict) -> dict:
    flt = _pattern_filters(args)
    lim = flt[-1]
    t = _policy_table()
    rows = _pattern_rows(t, "contractual", flt)
    shown, left = _cut(rows, lim)
    c7 = (t.get("totals") or {}).get("contractual") or {}
    return {"view": "contractual", "words": POLICY_WORDS, "kind": KIND_WORDS["contractual"],
            "how": "Denial reasons EMA posts as contractual (the payer's reason on every code): what EMA wrote off that way is "
                   "in no money total. Accept: EMA is right to post it as contractual. Pursue: have EMA post the reason as "
                   "non-contractual, so its lines reach the denial queue.",
            "totals": {"reasons": _count(c7.get("patterns")), "items": _count(c7.get("items")),
                       "written_off_dollars": _usd(c7.get("written_off_cents"))},
            "rows": [dict({"payer": p.get("payer_group"), "reason": p.get("reason") or None, "reason_words": p.get("reason_text") or None,
                           "items": _count(p.get("contractual_items")), "written_off_dollars": _usd(p.get("written_off_cents")),
                           "inside_a_window_dollars": _usd(p.get("inside_cents")), "lines": _count(p.get("lines"))}, **_decision(p))
                     for p in shown],
            "shown": len(shown), "left_out": left, **({"filter_words": FILTER_WORDS} if any(flt[:3]) else {})}


def _skin(args: dict) -> dict:
    lim = _limit(args)
    sk = _policy_table().get("skin") or {}
    it = sk.get("items") or {}
    changes, changes_left = _cut([h for h in sk.get("history") or [] if isinstance(h, dict)][::-1], lim)     # newest first
    by_payer = [r for r in sk.get("by_payer") or [] if isinstance(r, dict)][:lim]
    by_reason = [r for r in sk.get("by_reason") or [] if isinstance(r, dict)][:lim]
    return {"view": "skin", "words": SKIN_WORDS,
            "policy": "Skin substitutes: " + ("not pursued" if sk.get("on") else "pursued"), "on": bool(sk.get("on")),
            "never_turned_on": bool(sk.get("default")), "next_run_applies_a_change": bool(sk.get("pending")),
            "owner_password_set": sk.get("owner_set"), "scope": sk.get("scope"),
            "held_now": {"items": _count(it.get("n")), "dollars": _usd(it.get("cents")),
                         "still_inside_a_window_items": _count(it.get("recoverable_n")),
                         "still_inside_a_window_dollars": _usd(it.get("recoverable_cents")),
                         "written_off_dollars": _usd(it.get("written_off_cents"))},
            "by_payer": [{"payer": r.get("payer_group"), "items": _count(r.get("n")), "dollars": _usd(r.get("cents")),
                          "still_inside_a_window_dollars": _usd(r.get("recoverable_cents"))} for r in by_payer],
            "by_reason": [{"reason": r.get("reason") or None, "words": r.get("text") or None, "items": _count(r.get("n")),
                           "dollars": _usd(r.get("cents")), "still_inside_a_window_dollars": _usd(r.get("recoverable_cents"))}
                          for r in by_reason],
            "lists_hold": "The page lists the 10 largest payers and reasons.",
            "changes": [{"turned": "on" if h.get("on") else "off", "by": h.get("by") or None, "days_ago": _ago(h.get("at"))}
                        for h in changes], "changes_left_out": changes_left}


def _codes(args: dict) -> dict:
    lim = _limit(args)
    k = _policy_table().get("codes") or {}
    fig = k.get("figure") or {}
    rules, rules_left = _cut([r for r in k.get("rules") or [] if isinstance(r, dict)][::-1], lim)    # newest first
    return {"view": "codes", "words": CODES_WORDS, "owner_password_set": k.get("owner_set"),
            "rules": [{"code": r.get("code"), "made_by": r.get("actor") or None, "days_ago": _ago(r.get("at"))} for r in rules],
            "rules_left_out": rules_left,
            "let_go": {"items": _count(fig.get("n")), "dollars": _usd(fig.get("cents")),
                       "still_inside_a_window_items": _count(fig.get("recoverable_n")),
                       "still_inside_a_window_dollars": _usd(fig.get("recoverable_cents")),
                       "left_out_of_items_kept_for_their_other_codes": {"items": _count(fig.get("parts_n")),
                                                                        "dollars": _usd(fig.get("parts_cents"))},
                       "codes": [str(c) for c in fig.get("codes") or []], "words": fig.get("words") or None},
            "by_code": [{"code": r.get("code") or None, "items": _count(r.get("n")), "dollars": _usd(r.get("cents"))}
                        for r in (k.get("by_code") or [])[:lim] if isinstance(r, dict)]}


def _hidden(args: dict) -> dict:
    want, lim = _words_of(args, "payer"), _limit(args)
    h = _call(_api().hide_list, patterns=0, _="ask")
    every = [r for r in (h or {}).get("rules") or [] if isinstance(r, dict)]
    rules = [r for r in every if r.get("every_payer") or _has(want, r.get("payer_group"))] if want else every
    shown, left = _cut(rules, lim)                        # newest first, as the route lists them

    def grain(v: Any) -> Optional[str]:
        return None if v in (None, "", "*") else str(v)
    return {"view": "hidden", "words": HIDDEN_WORDS,
            # the page's line: "Hidden: N reasons (M items)" (desk.js hiddenLine adds each rule's items)
            "reasons_hidden": len(every), "items_hidden": sum(int(r.get("n") or 0) for r in every),
            "rows": [{"payer": "Every payer" if r.get("every_payer") else r.get("payer_group"), "reason": r.get("label"),
                      "finding_type": grain(r.get("signal")), "code": grain(r.get("code")), "modifier": grain(r.get("modifier")),
                      "payers_reason_code": grain(r.get("reason")), "hidden_by": r.get("actor") or None,
                      "days_ago": _ago(r.get("at")), "items": _count(r.get("n")), "dollars": _usd(r.get("cents"))} for r in shown],
            "shown": len(shown), "left_out": left, **({"filter_words": FILTER_WORDS} if want else {})}


def _staff(args: dict) -> dict:
    want, reason, lim = _words_of(args, "payer"), _reason_of(args), _limit(args)
    t = _policy_table()
    st = t.get("staff") or {}
    rows = [r for r in st.get("rows") or [] if isinstance(r, dict) and _has(want, r.get("payer_group"))
            and _reason_hit(reason, r.get("reason"))]
    shown, left = _cut(rows, lim)
    fl = t.get("floor") or {}
    fl_last = ([h for h in fl.get("history") or [] if isinstance(h, dict)] or [None])[-1] or {}

    def switch(w: dict) -> dict:
        last = ([h for h in w.get("history") or [] if isinstance(h, dict)] or [None])[-1] or {}
        return {"title": w.get("title"), "on": bool(w.get("on")), "words": w.get("on_words") if w.get("on") else w.get("off_words"),
                "never_changed": bool(w.get("default")), "next_run_applies_it": bool(w.get("pending")),
                "changed_by": (last.get("by") or w.get("by")) or None, "changed_days_ago": _ago(last.get("at") or w.get("at"))}
    totals = {"items": _count(st.get("items")), "dollars": _usd(st.get("cents")),
              "still_recoverable_dollars": _usd(st.get("recoverable_cents")), "lost_dollars": _usd(st.get("lost_cents"))}
    apart = {}
    if want or reason:
        # the page holds every row (settled.staff_figure): a payer's or a reason's totals add up the rows that match, never
        # every payer's under its name; the switches and the floor are the site's own settings
        rec, lost = (sum(int(r.get(k) or 0) for r in rows) for k in ("recoverable_cents", "lost_cents"))
        totals = {"items": sum(int(r.get("items") or 0) for r in rows), "dollars": _dollars(rec + lost),
                  "still_recoverable_dollars": _dollars(rec), "lost_dollars": _dollars(lost)}
        apart = {"every_payer": "The switches and the nothing-at-stake floor, with the items it accepted, are the whole site's, "
                                "not this filter's."}
    return {"view": "staff", "words": STAFF_WORDS, **totals, **apart,
            "rows": [{"payer": r.get("payer_group"), "reason": r.get("reason"), "reason_words": _reason_words(r.get("reason")) or None,
                      "how": STAFF_RULE_WORDS.get(str(r.get("rule") or ""), r.get("rule")), "items": _count(r.get("items")),
                      "still_recoverable_dollars": _usd(r.get("recoverable_cents")), "lost_dollars": _usd(r.get("lost_cents"))}
                     for r in shown],
            "shown": len(shown), "left_out": left,
            "switches": [switch(w) for w in t.get("switches") or [] if isinstance(w, dict)],
            "nothing_at_stake": {"title": fl.get("title"), "floor_dollars": _usd(fl.get("cents")), "words": fl.get("words"),
                                 "accepted_items": _count(fl.get("items")), "charged_dollars": _usd(fl.get("charged_cents")),
                                 "never_changed": bool(fl.get("default")), "next_run_applies_it": bool(fl.get("pending")),
                                 "set_by": (fl_last.get("by") or fl.get("by")) or None,
                                 "set_days_ago": _ago(fl_last.get("at") or fl.get("at"))} if fl else None}


def tool_policy(args: dict, ctx: dict) -> dict:
    view = _view(POLICY_TOOL, args, POLICY_FILTERS)
    return {"given_up": _given_up, "patterns": _patterns, "rarely_paid": _rarely_paid, "contractual": _contractual,
            "skin": _skin, "codes": _codes, "hidden": _hidden, "staff": _staff}[view](args)


TOOLS = [PAYMENTS_TOOL, POLICY_TOOL]
RUN = {"payments": tool_payments, "policy": tool_policy}
