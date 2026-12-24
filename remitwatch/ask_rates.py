"""Ask's tools for what payers pay and for the analysis pages' counts (remitwatch/api_chat.py plugs them in: TOOLS, RUN).

Each tool runs the page's own code, called the way its route calls it, so every figure is the one the page shows
(CLAUDE.md, "The dashboard is the answer"):

  rates      What payers pay. code_rates: Average paid by payer and code (ratebook.read, as GET /api/ratebook reads it), filtered here the
             way the tab's three boxes filter it, with the tab's one answer for a code and an insurer. contracts_table: the
             Contracts page's table (api.rates_matrix). vs_medicare and your_fees: Bigger wins' "Raise the rates" and "Your
             fees" (insights.contract_levers and insights.fee_levers' charge caps), measured from the day insights.brief
             measures them from.
  breakdown  The analysis pages' counts. breakdown: Who & what and the Downcoding page's panels (api.breakdown). overview:
             the Overview page (api.summary, with its tiles worked out as static/index.html works them out). payers:
             Findings by payer and clinician (api.payers, api.providers). trends: the lines per month by payer or finding type (api.trends).
             causes: Bigger wins' "Stop the leaks" (insights.denial_causes).

What a page keeps for the owner reaches Ask as it reaches the owner: Ask is open to everyone signed in (the owner's
decision of 7 Dec 2026: "Ask shouldn't be locked to Owners"), so the page's code is called with the owner's password
wherever one is set (_OwnerReq, read by api.owner_state), and the Contracts table's line counts that are one clinician's
volume (api._solo_rate_groups) and Who & what's lines billed and rates by clinician go out as the owner sees them. No
route these tools wrap is behind the owner's password itself (each is require_auth only), so no tool refuses for it.

Every answer is built field by field: codes, insurer names and payer groups, plan types, clinicians' names, finding types,
months, years, counts and dollars (never cents). Never a finding's id, a patient's name, a claim or member id, or a
clinician's NPI. A day goes out as days ago, the one form the tools give a date in; with today's date in Ask's
instructions that tells the date, which the pages show too. Labels are the pages' own words; those
the page scripts write are copied here and tests/test_ask_rates.py checks each copy against its script."""
from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any, Optional

from fastapi import HTTPException

from .api_chat import MONTH, ToolError, _api, _days_left, _dollars, _given, _need_analysis, _refused, _text

# ------------------------------------------------------------------------------------------------- the pages' words
# Who & what (static/features.js DIM_LABELS, FAMILY_LABELS)
DIM_WORDS = {"provider": "Provider", "payer": "Payer", "payer_kind": "Payer type", "plan": "Plan", "billed_code": "Billed code",
             "paid_code": "Paid code", "code_pair": "Billed → paid", "level_drop": "Levels dropped", "signal": "Signal",
             "category": "Category", "month": "Month paid", "quarter": "Quarter paid", "year": "Year paid", "modifier": "Modifier",
             "pos": "Place of service", "tier": "Provider type", "location": "Location", "diagnosis": "Diagnosis",
             "carc": "Reason code", "status": "Status", "code_category": "Service type", "action": "Action",
             "handling": "EMA handling"}
FAMILY_WORDS = {"downcoding": "Visit downcoding", "code_change": "Procedure code changes", "bundling": "Bundling",
                "denial": "Denials", "underpayment": "Underpayment", "all": "Everything"}
# the analysis pages' Status picker (static/index.html #statusSel); Who & what reads "All" as every status but Dismissed
# (features.js statusScope), the Overview as every status
STATUS_WORDS = {"open": "Open", "all": "All", "in_progress": "In progress", "appealed": "Appealed", "resolved": "Paid",
                "lost": "Lost", "dismissed": "Dismissed"}
# Bigger wins' "Who fixes it" (static/today.js OWNER_OF, 'Billing' for any other kind of work) and its trend: rising past
# 115% of the 90 days before, falling under 85%, none with nothing before
WHO_FIXES = {"fix": "Billing", "auth": "Front desk", "note": "Clinicians and coder", "rule": "Billing", "rate": "Billing",
             "check": "Front desk and billing", "bill": "Billing", "post": "Payment posting"}
RISING, FALLING = 1.15, 0.85
TIER_WORDS = {"physician": "physicians", "nonphysician": "PAs and NPs"}          # the Contracts table's select (desk.js)
TIME_DIMS = ("month", "quarter", "year")
TILES = ("Identified leakage", "Appealable", "Correctable billing errors", "Contract gap vs Medicare", "Bundled away",
         "Denied, never paid", "Downcoded", "Fees and takebacks", "Due in 30 days", "Contract questions for the owner",
         "Paid on a later remittance")                                          # the Overview's tiles (index.html kpi)

RATES_BASIS = ("What each insurer allows per unit of each code, and what you actually collect, by payer and plan type. "
               "From every line a primary payer paid at its full rate. Collected is the insurer's payment plus what it put on "
               "the patient (deductible, coinsurance, copay); allowed is the payer's own figure. This year's median allowed is "
               "set against what Medicare Part B allowed a physician for the same code this year.")
RATES_NOT_YET = "The rate book is built by the next analysis run. Come back once it has run."
RATES_FAILED = "The rate book could not be built in the last run. The Data tab's logs say why; the next run tries again."
ACCOUNTED_WORDS = "Each remittance line in the store is counted once, in the table or in the one reason it was left out."
TABLE_BASIS = ("Each payer's usual allowed amount for a code, against what Medicare paid this practice for the same code and "
               "clinician type that year. Red is under 80%, amber under 95%.")
LEVERS_BASIS = ("What each commercial and Medicare Advantage payer allowed for office services in the last full year, as a "
                "share of what Medicare paid you for the same codes and volume (100% is Medicare's rate; \"office visits\" is the "
                "99202 to 99215 codes alone). Below Medicare is a contract question, not an error the site can appeal. A year "
                "below Medicare under 0 means the payer paid above Medicare (the page shows a dash).")
LEVERS_MAP_BASIS = ("as a share of Medicare's published fee for the same services (100% is Medicare's fee; \"office visits\" is the 99202 "
                    "to 99215 codes alone). These are the Insurers page's own figures, added up by insurer. Skin substitutes, drugs and "
                    "radiation are left out, and so is an insurer when less than half of its money is in services whose price we can "
                    "tell. Below Medicare is a contract question, not an error the site can appeal.")
LEVERS_NONE = ("No payer to compare yet. This fills in once a full year of remittances for office services is on file, with "
               "Medicare's own payments for the same codes to compare with (the rates RemitWatch reads from the 835s).")
LEVERS_UNREAD = ("No insurer can be compared yet. A price is compared once at least 5 payments back it, and an insurer once half of its "
                 "money is in prices that can be told.")
FEES_BASIS = ("Codes billed below what a payer allows: payers pay the lesser of your charge and their rate, so they paid exactly "
              "your charge. Nothing to appeal. Fee and allowed amount are from the code's newest year.")
FEES_NONE = "No code is capped by your charge."
CAUSES_BASIS = ("Denial causes in the last 90 days of payments against the 90 days before. Appealing them one by one never "
                "ends; fixing the cause stops the next ones.")
BREAKDOWN_BASIS = ("Every count sits next to the number of lines billed, so a busy provider or payer is not mistaken for a "
                   "targeted one. Per 100 is findings per 100 lines billed of the kind named. Dollars are how much each finding is "
                   "short: what the insurer usually allows for the service less what it allowed, the patient's part in both, never "
                   "the charge. Open is what can still be asked for, started and sent findings included. Expired is past every date to "
                   "ask for it. What is done or accepted is in neither.")
# said where something expired: the dollars of a row and "all" hold it, and an answer called the whole of them money to chase
OPEN_AND_EXPIRED = ("Open is what can still be asked for. Expired is past every date to ask for it: nothing of it can be recovered, except "
                    "where a longer window of the payer's may still cover it (count, the list expired with the deadline longer). No open "
                    "figure holds it, nor what is done or accepted, but a row's dollars, all_dollars and a total's dollars hold both: for "
                    "money to chase give open, and say beside it what expired. The Worklist (count, group) holds what can be worked.")
LOCKED_WORDS = ("Lines billed and rates are left out wherever they would show how busy one clinician is. They are kept for the "
                "owner and show here once the Providers tab has been opened with the owner's password.")
TABLE_LOCKED = ("A payer's line counts are left out where they are one clinician's volume. They show with the owner's "
                "password.")
PAYERS_BASIS = ("Findings and dollars by payer and by clinician. Open is what can still be asked for, of the billers' findings with the status "
                "Open. Expired is past every date to ask for it. The owner's open work (a contract question, a payment vendor's fees) is its "
                "own column, never added into either. All also holds what was started, sent, done, accepted, paid or lost.")
TRENDS_BASIS = "Monthly counts and dollars by payer group (or finding type) for a category or finding type, all statuses, by month of service."
OVERVIEW_BASIS = "Every finding by category, month and payer, including money past its filing window."

MAX_CODES = 20
MAX_RATE_ROWS = 60          # rate book rows one call returns: the whole book never goes to the model
MAX_NAMES = 60              # insurer names offered when a typed one matches nothing
MAX_TABLE_PAYERS = 25       # the Contracts table draws its first 25 payers (desk.js contractsDetails)
MAX_ROWS = 40
MAX_TREND_ROWS = 120
MAX_MONTHS = 24             # the Overview's months, newest first
BREAKDOWN_LIMIT = 2000      # api.breakdown's own ceiling: every row, so a time dimension can be cut to its newest
CODE = re.compile(r"[A-Z0-9]{1,8}")
SIGNAL = re.compile(r"[A-Z0-9_]{2,60}")
YEAR = re.compile(r"(19|20)[0-9]{2}")         # ASCII digits only, as the pages take a year


# ------------------------------------------------------------------------------------------------------------- helpers
class _OwnerReq:
    """The request as the pages' code reads it for the owner's password (api.owner_state), with no address: it carries
    the owner's password wherever one is set, since Ask is open to everyone signed in (the owner's decision of 7 Dec
    2026: "Ask shouldn't be locked to Owners"), so a page's owner-only parts reach Ask as they reach the owner."""
    client = None
    query_params: dict = {}

    def __init__(self):
        a = _api()
        self.headers = {a.OWNER_HEADER: a.OWNER_PASSWORD} if a.OWNER_PASSWORD else {}


def _page(fn, *args, **kw):
    """A page's own function; a refusal it raises is said in the page's own words, as the page shows it (the site's
    storage out of reach on a serverless host: api.db's sentence), and logged (api_chat._refused)."""
    try:
        return fn(*args, **kw)
    except HTTPException as exc:
        raise ToolError(_refused(exc)) from None


def _to_fixed(x: float, places: int) -> float:
    """Number.prototype.toFixed, as the page scripts round a figure to some places: half up, on the exact value."""
    from decimal import ROUND_HALF_UP, Decimal
    return float(Decimal(x).quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP))


def _per100(rate: Any) -> Optional[float]:
    """Who & what's per 100, as features.js per100 draws it: (100 * rate).toFixed(rate < 0.01 ? 2 : 1)."""
    if rate is None:
        return None
    return _to_fixed(100 * rate, 2 if rate < 0.01 else 1)


def _choice(v: Any, choices: Any, words: str) -> str:
    """An input that names one of a page's choices (a view, a tier, a family, a dimension, a status): a word among them,
    else told to the model in words. A list or an object is no word, and asked of a table of choices it would fail the
    whole question (unhashable) instead of being told."""
    if not isinstance(v, str) or v not in choices:
        raise ToolError(words)
    return v


def _js_round(x: float) -> int:
    """Math.round, as the page scripts round: halves up."""
    return math.floor(x + 0.5)


def _like(typed: str, value: Any) -> bool:
    """The averages page's insurer and plan boxes (rates.js want): the typed text anywhere in the name, in any case."""
    return typed.upper() in str(value or "").upper()


def _codes(raw: Any) -> list[str]:
    if raw in (None, "", []):
        return []
    items = raw if isinstance(raw, list) else re.split(r"[\s,;]+", str(raw))
    out: list[str] = []
    for c in items:
        c = _text(c, 12).upper()
        if c and not CODE.fullmatch(c):
            raise ToolError("A code is letters and digits, e.g. 99214 or G2211.")
        if c and c not in out:
            out.append(c)
    if len(out) > MAX_CODES:
        raise ToolError(f"At most {MAX_CODES} codes a call.")
    return out


def _code(raw: Any) -> Optional[str]:
    got = _codes(raw)
    if len(got) > 1:
        raise ToolError("One code here, e.g. 99214.")
    return got[0] if got else None


def _year(raw: Any) -> Optional[str]:
    y = _text(raw, 8)
    if y and not YEAR.fullmatch(y):
        raise ToolError("A year is four digits, e.g. 2026.")
    return y or None


def _month(raw: Any) -> Optional[str]:
    m = _text(raw, 10)
    if m and not MONTH.fullmatch(m):
        raise ToolError("Months are YYYY-MM, e.g. 2026-01.")
    return m or None


def _signals(raw: Any) -> Optional[str]:
    got = [s for s in re.split(r"[\s,]+", _text(raw, 400).upper()) if s]
    if any(not SIGNAL.fullmatch(s) for s in got):
        raise ToolError("A finding type is capital letters, digits and underscores, e.g. DENIED_AUTH.")
    return ",".join(got) or None


def _top(args: dict, default: int, most: int) -> int:
    try:
        n = int(args.get("top") or default)
    except (TypeError, ValueError):
        raise ToolError("top is a whole number.") from None
    return max(1, min(n, most))


def _days_ago(day: Any) -> Optional[int]:
    left = _days_left(day) if day else None
    return None if left is None else -left


def _words(signal: Any) -> Optional[str]:
    from .insights import SHORT_LABELS
    return SHORT_LABELS.get(str(signal or ""))


def _payer_group(raw: Any) -> Optional[str]:
    """A payer group as the findings spell it (api.payers' rows), from the group or part of its name: the
    page's filters match a group exactly, so a typed one is found among them first."""
    typed = _text(raw, 80)
    if not typed:
        return None
    groups = [r["payer_group"] for r in _page(_api().payers, _="ask") if r.get("payer_group")]
    exact = [g for g in groups if g.lower() == typed.lower()]
    if exact:
        return exact[0]
    hits = sorted({g for g in groups if typed.lower() in g.lower()})
    if len(hits) == 1:
        return hits[0]
    if not hits:
        raise ToolError("No payer group by that name has findings on this site; the payers view lists them.")
    raise ToolError("More than one payer group matches: " + "; ".join(hits[:8]) + ".")


def _tell_apart(names: dict) -> dict:
    """{NPI: the clinician as Ask names them}: the name the pages show; two billing numbers under one name (a payer naming
    the clinician under the group's number too) told apart by the number's last four digits, where the pages show the
    whole number beside the name; a number with no name on file by its last four digits alone."""
    seen = Counter(str(v).strip().upper() for v in names.values() if v)
    out = {}
    for npi, name in names.items():
        tail = str(npi or "")[-4:]
        if not name:
            out[npi] = f"(a clinician with no name on file, NPI ending {tail})" if tail else "(no rendering provider on the remit)"
        elif seen[str(name).strip().upper()] > 1:
            out[npi] = f"{name} (NPI ending {tail})"
        else:
            out[npi] = str(name)
    return out


def _clinicians() -> dict:
    """Every clinician Who & what labels its rows with (api._provider_names), as Ask names them."""
    return _tell_apart(_page(_api()._provider_names))


def _clinician(raw: Any) -> tuple[str, str]:
    """(NPI, name) of a clinician named in full or in part (or by the NPI ending Ask gave), for Who & what's clinician
    filter; the NPI only goes to the page's filter, never to the model."""
    typed = _text(raw, 80)
    if not typed:
        raise ToolError("Name the clinician.")
    labels = _clinicians()
    for npi, label in labels.items():
        if str(npi).lower() == typed.lower():
            return npi, label
    words = [w for w in re.split(r"[\s,.()]+", typed.lower()) if w]
    hits = [k for k, v in labels.items() if words and all(w in v.lower() for w in words)]
    if len(hits) == 1:
        return hits[0], labels[hits[0]]
    if not hits:
        raise ToolError("No clinician by that name on this site; the breakdown by provider names them.")
    raise ToolError("More than one clinician matches: " + "; ".join(sorted(labels[k] for k in hits)[:8]) + ".")


def _wins(*names: str) -> dict:
    """Bigger wins' figures (insights' levers) as insights.brief works them out for GET /api/brief: from the day the
    remittances reach for most payers, else the newest payment; nothing on a store with no findings yet."""
    from . import insights
    conn = _page(_api().db)
    try:
        if "findings" not in insights._tables(conn):
            return {"ready": False}
        today = insights.utc_today()
        newest = insights.newest_payment(conn)
        feed = insights.feed_day(conn, today)
        out = {"ready": True, "day": feed or newest}
        for name in names:
            out[name] = getattr(insights, name)(conn, feed or newest)
        return out
    finally:
        conn.close()


# --------------------------------------------------------------------------------------------------------------- rates
RATES_TAKES = {"code_rates": {"codes", "payer", "plan", "accounted"}, "contracts_table": {"codes", "payer", "tier", "year"},
               "vs_medicare": {"payer"}, "your_fees": {"codes", "payer"}}


def _rate_row(r: dict, med: dict) -> dict:
    """One row of the averages' table, in its columns' words."""
    y, m = r["year_allowed_median_cents"], med.get(r["code"])
    return {"code": r["code"], "insurer": r["payer"], "plan_type": r["plan"], "lines": r["lines"],
            "collected_per_unit": _dollars(r["collected_avg_cents"]), "allowed_per_unit": _dollars(r["allowed_avg_cents"]),
            "insurer_paid_per_unit": _dollars(r["paid_avg_cents"]), "patient_owed_per_unit": _dollars(r["patient_avg_cents"]),
            "this_years_median_allowed": None if y is None else _dollars(y),
            # rates.js pct: this year's median allowed over Medicare Part B's, a whole percent
            "vs_medicare_pct": _js_round(100 * y / m) if m and y is not None else None,
            "short_of_allowed_all_lines": {
                "with_no_reason_given": {"lines": r["unexplained_lines"], "dollars": _dollars(r["unexplained_cents"])},
                "named_reductions": _dollars(r["named_gap_cents"]),
                # under 0: added by quality-program bonuses, net of sequestration (the tab's own reading)
                "medicare_sequestration_and_quality_adjustments": _dollars(r["law_gap_cents"])}}


def _rate_answer(rs: list[dict], code: str, payer: str, plan: str, med: dict, info: dict) -> dict:
    """The averages page's answer for a typed code and an insurer or plan type (rates.js rbDraw's answer): each figure the
    rows' per-unit amounts weighted by their lines, rounded to the cent as the page rounds; the short lines added up."""
    n = sum(r["lines"] for r in rs)

    def w(k: str) -> float:
        return _dollars(_js_round(sum(r[k] * r["lines"] for r in rs) / n))
    codes = list(dict.fromkeys(r["code"] for r in rs))
    out = {"code_typed": code, "insurer_typed": payer or "any insurer", "plan_type_typed": plan or None, "codes": codes,
           "paid_lines": n, "collected_per_unit": w("collected_avg_cents"), "allowed_per_unit": w("allowed_avg_cents"),
           "insurer_paid_per_unit": w("paid_avg_cents"), "patient_owed_per_unit": w("patient_avg_cents"),
           "short_with_no_reason_given": {"lines": sum(r["unexplained_lines"] for r in rs),
                                          "dollars": _dollars(sum(r["unexplained_cents"] for r in rs))}}
    if len(codes) == 1 and med.get(codes[0]):
        out["medicare_part_b_allowed"] = _dollars(med[codes[0]])
        out["medicare_year"] = info.get("year")
    return out


def _code_rates(args: dict, ctx: dict) -> dict:
    """Average paid by payer and code (GET /api/ratebook: ratebook.read on the dashboard's database), its rows filtered as its boxes filter."""
    from . import ratebook
    codes = _codes(args.get("codes"))
    payer, plan = _text(args.get("payer"), 80), _text(args.get("plan"), 60)
    conn = _page(_api().db)
    try:
        d = ratebook.read(conn)
    finally:
        conn.close()
    if not d.get("ready"):
        return {"view": "code_rates", "page": "Average paid by payer and code", "ready": False, "message": RATES_FAILED if d.get("error") else RATES_NOT_YET}
    rows = [dict(zip(d["columns"], r)) for r in d["rows"]]
    med, info = d.get("medicare") or {}, d.get("info") or {}

    def keep(r: dict, code: str) -> bool:     # the tab's boxes: the code's start, the insurer's and the plan's text anywhere
        return ((not code or str(r["code"]).upper().startswith(code)) and (not payer or _like(payer, r["payer"]))
                and (not plan or _like(plan, r["plan"])))
    matched = [r for r in rows if any(keep(r, c) for c in (codes or [""]))]
    shown = matched[:MAX_RATE_ROWS]
    out = {"view": "code_rates", "page": "Average paid by payer and code", "ready": True, "basis": RATES_BASIS, "this_year": info.get("year"),
           "newest_payment_days_ago": _days_ago(info.get("last_payment")), "rows_matched": len(matched), "rows": [_rate_row(r, med) for r in shown]}
    if len(matched) > len(shown):
        out["rows_left_out"] = len(matched) - len(shown)
    on = sorted({r["code"] for r in shown if r["code"] in med})
    if on:
        out["medicare_part_b_allowed"] = {c: _dollars(med[c]) for c in on}
        out["medicare_year"] = info.get("year")
    if codes and (payer or plan):
        answers = []
        for c in codes:
            rs = [r for r in rows if keep(r, c)]
            if rs:
                answers.append(_rate_answer(rs, c, payer, plan, med, info))
        out["answers"] = answers
    if not matched:
        if payer:
            names = sorted({r["payer"] for r in rows})
            out["insurers_on_file"] = names[:MAX_NAMES]
            if len(names) > MAX_NAMES:
                out["insurers_left_out"] = len(names) - MAX_NAMES
        if plan:
            out["plan_types_on_file"] = sorted({r["plan"] for r in rows})
    if args.get("accounted"):
        acc = {"basis": ACCOUNTED_WORDS, "store_lines": info.get("lines"), "store_insurer_paid": _dollars(info.get("paid_cents")),
               "rows": [{"lines": b, "count": n, "insurer_paid": _dollars(c)} for b, n, c in d.get("recon") or []]}
        if info.get("copies_lines"):
            acc["not_counted_twice"] = {"lines": info["copies_lines"], "insurer_paid": _dollars(info.get("copies_paid_cents")),
                                        "words": "lines on earlier copies of remittances the payer sent again; their claims "
                                                 "are counted once, on the copy that stands"}
        out["every_line_accounted_for"] = acc
    return out


def _contracts_table(args: dict, ctx: dict) -> dict:
    """The Contracts page's table (GET /api/rates/matrix: api.rates_matrix, for the year the page asks for, with the
    question's owner state)."""
    a = _api()
    tier = _choice(args.get("tier") or "physician", TIER_WORDS, "The clinician type is physician, or nonphysician for PAs and NPs.")
    codes, payer = _codes(args.get("codes")), _text(args.get("payer"), 80)
    year = _year(args.get("year"))
    if not year:        # the page's own year: the last full year Bigger wins measures (desk.js: brief's contracts.year)
        wins = _wins("contract_levers")
        year = (wins.get("contract_levers") or {}).get("year") if wins.get("ready") else None
    title = f"Allowed as a share of Medicare, {year or ''}".strip(", ")
    if not year:
        return {"view": "contracts_table", "page": "Contracts", "title": title, "year": None, "payers": [], "message": LEVERS_NONE}
    _need_analysis()          # a year asked for on a store before its first analysis: no rate table to read yet
    res = _page(a.rates_matrix, year=year, tier=tier, request=_OwnerReq(), _="ask")
    table = list(res.get("codes") or [])
    use = [c for c in codes if c in table] if codes else table
    if codes and not use:
        raise ToolError("The Contracts table has the codes " + ", ".join(table) + "; for any other code use view code_rates (Average paid by payer and code).")
    payers = [p for p in res.get("payers") or [] if (not payer or _like(payer, p["payer_group"])) and any(c in p["codes"] for c in use)]
    shown = payers[:MAX_TABLE_PAYERS]
    rows = []
    for p in shown:
        cells = {}
        for c in use:
            x = p["codes"].get(c)
            if x:
                # desk.js draws it as a whole percent (Math.round(x.pct*100)); the exact share beside it
                cells[c] = {"usual_allowed": _dollars(x["cents"]),
                            "share_of_medicare_pct": None if x["pct"] is None else _js_round(100 * x["pct"]),
                            "share_of_medicare": x["pct"],
                            "medicare": None if x["medicare_cents"] is None else _dollars(x["medicare_cents"]), "lines": x["n"]}
        rows.append({"payer": p["payer_group"], "kind": p["payer_kind"], "lines": p["lines"], "codes": cells})
    out = {"view": "contracts_table", "page": "Contracts", "title": title, "year": year, "clinician_type": TIER_WORDS[tier],
           "basis": TABLE_BASIS, "codes": use, "payers": rows}
    if codes and len(use) < len(codes):
        out["not_on_this_table"] = [c for c in codes if c not in use]
    if len(payers) > len(shown):
        out["payers_left_out"] = len(payers) - len(shown)
    if any(r["lines"] is None or any(c["lines"] is None for c in r["codes"].values()) for r in rows):
        out["lines_left_out"] = TABLE_LOCKED
    return out


def _of_insurer(typed: str, rows: list[dict]) -> list[dict]:
    """The rows of these figures that a typed name fits. A row of the insurer map is an insurer's, so a name it goes by elsewhere fits
    too (UHC, Anthem / BCBS), and a line of business beside the name keeps the row of that one alone."""
    from . import codes, insurer_key
    kinds = []
    for kind, words in (("medicare_advantage", r"\bmedicare\s+advantage\b|\bMA\b"), ("commercial", r"\bcommercial\b")):
        typed, n = re.subn(words, " ", typed, flags=re.I)
        kinds += [kind] * bool(n)
    name = " ".join(typed.split())
    family = insurer_key.family_of(codes.payer_group_kind(name, None)[0], name) if name else None
    return [p for p in rows if (not kinds or p["payer_kind"] in kinds) and (not name or _like(name, p["payer_group"]) or p["payer_group"] == family)]


def _vs_medicare(args: dict, ctx: dict) -> dict:
    """Bigger wins' Raise the rates, and the Contracts page's Every payer against Medicare (GET /api/brief's contracts)."""
    payer = _text(args.get("payer"), 80)
    wins = _wins("contract_levers")
    lev = wins.get("contract_levers") or {"year": None, "payers": []}
    every = lev.get("payers") or []
    mapped = bool(lev.get("months"))       # the insurer map's figures, over its own months (insights.contract_levers)
    payers = _of_insurer(payer, every) if payer else every
    shown = payers[:MAX_ROWS]
    every_service, below = ("all_services_pct_of_medicare", "below_medicare_in_these_months") if mapped \
        else ("all_office_services_pct_of_medicare", "a_year_below_medicare")
    out = {"view": "vs_medicare", "page": "Bigger wins: Raise the rates (and the Contracts page: Every payer against Medicare)",
           **({"months": lev["when"], "basis": "What each insurer's commercial and Medicare Advantage plans allowed from "
                                               f"{lev['when']}, {LEVERS_MAP_BASIS} Under 0 means it paid above Medicare (the page shows a dash)."}
              if mapped else {"year": lev.get("year"), "basis": LEVERS_BASIS}),
           "payers": [{"payer": p["payer_group"], "kind": "Medicare Advantage" if p["payer_kind"] == "medicare_advantage" else "commercial",
                       # whole percents, as Bigger wins and the Contracts page draw them (Math.round(p.pct_of_medicare*100))
                       "lines": p["lines"], every_service: _js_round(100 * p["pct_of_medicare"]),
                       "office_visits_pct_of_medicare": None if p["visit_pct_of_medicare"] is None else _js_round(100 * p["visit_pct_of_medicare"]),
                       below: _dollars(p["gap_cents"])} for p in shown]}
    if len(payers) > len(shown):
        out["payers_left_out"] = len(payers) - len(shown)
    notes = [lev.get("message")]            # (the map's figures are behind the newest analysis, as the pages say)
    if not every:
        notes.append(LEVERS_UNREAD if mapped else LEVERS_NONE)
    elif not payers:
        notes.append(f"No insurer of that name can be compared here. Those that can: {'; '.join(dict.fromkeys(p['payer_group'] for p in every))}.")
    if any(notes):
        out["message"] = " ".join(filter(None, notes))
    return out


def _your_fees(args: dict, ctx: dict) -> dict:
    """Bigger wins' Your fees (GET /api/brief's fees: the charge caps; the payment vendors' fees are the Fees page's)."""
    codes, payer = _codes(args.get("codes")), _text(args.get("payer"), 80)
    wins = _wins("fee_levers")
    f = wins.get("fee_levers") or {"charge_caps": [], "charge_cap_cents": 0}
    caps = [c for c in f.get("charge_caps") or []
            if (not codes or c["code"] in codes) and (not payer or any(_like(payer, p) for p in c["payers"]))]
    shown = caps[:MAX_ROWS]
    out = {"view": "your_fees", "page": "Bigger wins: Your fees", "basis": FEES_BASIS,
           "every_code": {"codes": len(f.get("charge_caps") or []), "left_unpaid_so_far": _dollars(f.get("charge_cap_cents"))},
           "codes": [{"code": c["code"], "years": c["year"] if c["first_year"] == c["year"] else f"{c['first_year']} to {c['year']}",
                      "your_fee": None if c["charge_cents"] is None else _dollars(c["charge_cents"]),
                      "a_payer_allows": None if c["top_rate_cents"] is None else _dollars(c["top_rate_cents"]),
                      "left_unpaid": _dollars(c["cents"]), "lines": c["lines"], "payers": list(c["payers"])} for c in shown]}
    if len(caps) > len(shown):
        out["codes_left_out"] = len(caps) - len(shown)
    if not f.get("charge_caps"):
        out["message"] = FEES_NONE
    return out


def tool_rates(args: dict, ctx: dict) -> dict:
    view = _choice(args.get("view") or "code_rates", RATES_TAKES, "The view is code_rates, contracts_table, vs_medicare or your_fees.")
    _given(args, view, RATES_TAKES)
    return {"code_rates": _code_rates, "contracts_table": _contracts_table, "vs_medicare": _vs_medicare,
            "your_fees": _your_fees}[view](args, ctx)


# ----------------------------------------------------------------------------------------------------------- breakdown
BREAKDOWN_TAKES = {"breakdown": {"family", "by", "then_by", "status", "payer", "provider", "plan", "code", "year", "month_from",
                                 "month_to", "signal", "top"},
                   "overview": {"year", "status"}, "payers": {"top"},
                   "trends": {"by", "category", "signal", "payer", "month_from", "month_to", "top"}, "causes": set()}


def _key(dim: str, k: Any, label: Any, who: dict) -> str:
    """A row's key in the page's words: a clinician by name (Who & what's label, told apart as _tell_apart does), never by
    NPI; a blank as the page says it."""
    if dim == "provider":
        if not k:
            return str(label or "(no rendering provider on the remit)")
        if k in who:
            return who[k]
        return str(label) if label and label != k else _tell_apart({k: None})[k]
    return "(none)" if k is None or k == "" else str(k)[:80]


def _split(r: dict) -> dict:
    """Open, Expired, and what is done or accepted, of a row or a total, as the page draws them (features.js openOf): the server's
    open money holds what expired, since nobody closed it, and Ask called the whole of it money still open."""
    gone_n, gone = r.get("expired_n") or 0, r.get("expired_cents") or 0
    return {"open": {"findings": (r.get("open_n") or 0) - gone_n, "dollars": _dollars((r.get("open_cents") or 0) - gone)},
            "expired": {"findings": gone_n, "dollars": _dollars(gone)},
            "done_or_accepted": {"findings": r.get("settled_n") or 0, "dollars": _dollars(r.get("settled_cents"))}}


def _cell(r: dict, dims: list[str], who: dict) -> dict:
    from .insights import STATUS_LABELS
    out: dict = {}
    for i, d in enumerate(dims, 1):
        k = r.get(f"k{i}")
        out[d] = _key(d, k, r.get(f"label{i}"), who)
        if d == "signal":
            out["signal_words"] = _words(k)
        elif d == "status":
            out["status_words"] = STATUS_LABELS.get(str(k or ""))
    rate = r.get("rate")
    out.update({"findings": r["n"], "dollars": _dollars(r["cents"]),
                **_split(r),
                "still_appealable": {"findings": r.get("live_n") or 0, "dollars": _dollars(r.get("live_cents"))},
                "paid_back": {"findings": r.get("resolved_n") or 0, "dollars": _dollars(r.get("recovered_cents"))},
                "lost": r.get("lost_n") or 0, "lines_billed": r.get("lines"),
                "per_100": _per100(rate)})
    return out


def _who_and_what(args: dict, ctx: dict) -> dict:
    """Who & what and the Downcoding page's panels (GET /api/breakdown: api.breakdown, with the question's owner state)."""
    a = _api()
    family = _choice(args.get("family") or "all", a.FAMILY, "The family is " + ", ".join(a.FAMILY) + ".")
    dims = "A dimension is one of " + ", ".join(sorted(a.DIMS)) + "."
    by = _choice(args.get("by") or "payer", a.DIMS, dims)
    then_by = _choice(args["then_by"], a.DIMS, dims) if args.get("then_by") else None
    if then_by == by:
        raise ToolError("Give two different dimensions.")
    status = _choice(args.get("status") or "open", STATUS_WORDS, "The status is " + ", ".join(STATUS_WORDS) + ".")
    scope = "active" if status == "all" else status        # Who & what's reading of the Status picker (features.js statusScope)
    payer, plan, code = _payer_group(args.get("payer")), _text(args.get("plan"), 80) or None, _code(args.get("code"))
    year, mf, mt, signal = _year(args.get("year")), _month(args.get("month_from")), _month(args.get("month_to")), _signals(args.get("signal"))
    npi, clinician = _clinician(args.get("provider")) if args.get("provider") else (None, None)
    top = _top(args, 20, MAX_ROWS)
    res = _page(a.breakdown, dim=by, dim2=then_by, family=family, status=scope, payer=payer, provider=npi, plan=plan, code=code,
                year=year, month_from=mf, month_to=mt, signal=signal, limit=BREAKDOWN_LIMIT, request=_OwnerReq(), _="ask")
    rows = list(res.get("rows") or [])
    if by in TIME_DIMS:         # a list in time order goes newest first; within a period, the page's order (dollars)
        rows.sort(key=lambda r: str(r.get("k1") or ""), reverse=True)
    shown = rows[:top]
    dims = [by] + ([then_by] if then_by else [])
    labels = _clinicians() if "provider" in dims else {}
    total = res.get("total") or {}
    level = res.get("denominator_for")
    out = {"view": "breakdown", "page": "Who & what", "family": FAMILY_WORDS[family], "by": DIM_WORDS[by],
           "then_by": DIM_WORDS.get(then_by) if then_by else None,
           "status": STATUS_WORDS[status] + (" (every status but Dismissed)" if status == "all" else ""),
           "filters": {k: v for k, v in (("payer", payer), ("provider", clinician), ("plan", plan), ("billed_code", code), ("year", year),
                                          ("month_from", mf), ("month_to", mt), ("signal", signal)) if v},
           "basis": BREAKDOWN_BASIS, "per_100_of": res.get("rate_scope"),
           "lines_billed_by": {None: "neither: lines billed are not kept for this dimension", 1: "the first dimension",
                               2: "both dimensions"}.get(level, "the first dimension"),
           "rows": [_cell(r, dims, labels) for r in shown],
           "total": {"findings": total.get("n") or 0, "dollars": _dollars(total.get("cents")), **_split(total)},
           "total_lines_billed": res.get("total_lines"), "rates_locked": bool(res.get("rates_locked"))}
    if total.get("expired_n"):
        out["expired_words"] = OPEN_AND_EXPIRED
    if res.get("rates_locked"):
        out["locked"] = LOCKED_WORDS
    if len(rows) > len(shown):
        out["left_out"] = {"rows": len(rows) - len(shown), "findings": (total.get("n") or 0) - sum(r["n"] for r in shown),
                           "dollars": _dollars((total.get("cents") or 0) - sum(r["cents"] for r in shown))}
        if len(rows) >= BREAKDOWN_LIMIT:
            out["left_out"]["more_rows_than_counted"] = True
    return out


def _overview(args: dict, ctx: dict) -> dict:
    """The Overview page (GET /api/summary: api.summary for the year and status asked). Left out as no page draws them:
    by_year, by_provider and by_handling; and the context rows' titles and evidence."""
    from .detect import OWNER_WORK_WORDS
    a = _api()
    year = _year(args.get("year"))
    status = _choice(args.get("status") or "open", STATUS_WORDS, "The status is " + ", ".join(STATUS_WORDS) + ".")
    s = _page(a.summary, year=year, status=status, _="ask")
    # the tiles, as static/index.html overview() works them out of the same answer
    cat: dict = {}
    for r in s.get("by_category") or []:
        cat[r["category"]] = cat.get(r["category"], 0) + (r["shortfall_cents"] or 0)

    def sig(names: tuple) -> int:
        return sum(r["shortfall_cents"] or 0 for r in s.get("by_signal") or [] if r["signal"] in names)
    act = {r["actionable"]: r for r in s.get("by_actionable") or []}

    def left(what: str, count: str) -> dict:        # the page's: without what expired and what is done or accepted, which it names beside
        r = act.get(what) or {}
        return {"dollars": _dollars((r.get("shortfall_cents") or 0) - (r.get("expired_cents") or 0) - (r.get("settled_cents") or 0)),
                count: (r.get("n") or 0) - (r.get("expired_n") or 0) - (r.get("settled_n") or 0),
                "expired_dollars": _dollars(r.get("expired_cents")), "done_or_accepted_dollars": _dollars(r.get("settled_cents"))}

    def past(kind: str, less: tuple = ()) -> dict:      # how much of one kind of money is each (less: the signals its box leaves out)
        return {f"of_it_{word}_dollars": _dollars(sum(r.get(key) or 0 for r in s.get("by_category") or [] if r["category"] == kind)
                                                  - sum(r.get(key) or 0 for r in s.get("by_signal") or [] if r["signal"] in less))
                for word, key in (("expired", "expired_cents"), ("done_or_accepted", "settled_cents"))}
    dl = {r["bucket"]: r for r in s.get("deadlines") or []}
    d30, exp = dl.get("due_30d") or {}, dl.get("expired") or {}
    owner = s.get("owner_work") or {}
    later = s.get("resolved_by_later_remit") or {}
    tiles = [{"tile": TILES[0], "dollars": _dollars(sum(r["shortfall_cents"] or 0 for r in s.get("by_category") or [])),
              "words": "all categories", "of_it_expired_dollars": _dollars((s.get("expired") or {}).get("cents")),
              "of_it_done_or_accepted_dollars": _dollars((s.get("settled") or {}).get("cents"))},
             {"tile": TILES[1], **left("appeal", "findings")},
             {"tile": TILES[2], **left("correct_and_resubmit", "lines_to_resubmit")},
             {"tile": TILES[3], "dollars": _dollars((cat.get("contract") or 0) - sig(("CHARGE_BELOW_RATE",))), "words": "commercial and MA rates",
              **past("contract", ("CHARGE_BELOW_RATE",))},
             {"tile": TILES[4], "dollars": _dollars(cat.get("bundling")), "words": "E/M, add-ons, Mohs stages", **past("bundling")},
             {"tile": TILES[5], "dollars": _dollars((cat.get("denial") or 0) - sig(("NO_ANSWER", "REJECTED_PRE_PAYER"))),
              "words": "lines and whole claims; not claims unanswered or rejected before the payer", **past("denial", ("NO_ANSWER", "REJECTED_PRE_PAYER"))},
             {"tile": TILES[6], "dollars": _dollars(cat.get("downcoding")), "words": "code or level reduced", **past("downcoding")},
             {"tile": TILES[7], "dollars": _dollars(cat.get("fees")), "words": "PLB withholds", **past("fees")},
             {"tile": TILES[8], "dollars": _dollars(d30.get("shortfall_cents")), "appeals": d30.get("n") or 0,
              "date_passed_dollars": _dollars(exp.get("shortfall_cents"))}]
    if owner.get("n"):
        tiles.append({"tile": TILES[9], "dollars": _dollars(owner.get("cents")), "items": owner["n"],
                      "words": "open, settled once with the payer or the vendor; in none of the figures beside it"})
    tiles.append({"tile": TILES[10], "dollars": _dollars(later.get("shortfall_cents")), "lines": later.get("n") or 0,
                  "words": "paid on a later remittance, worked or not, closed by the rules (Results counts as recovered only "
                           "money paid after work in RemitWatch)"})
    sigs = [r for r in s.get("by_signal") or [] if r.get("category") != "info"]
    context = sorted(s.get("info") or [], key=lambda r: str(r.get("year") or ""), reverse=True)     # newest year first
    months: dict = {}
    for r in s.get("by_month") or []:
        months.setdefault(r["month"], {})[r["category"]] = {"findings": r["n"], "dollars": _dollars(r["shortfall_cents"])}
    newest = sorted(months, reverse=True)
    out = {"view": "overview", "page": "Overview", "basis": OVERVIEW_BASIS, "year": year or "every year",
           "status": STATUS_WORDS[status], "tiles": tiles,
           "by_category": [{"category": r["category"], "findings": r["n"], "dollars": _dollars(r["shortfall_cents"])}
                           for r in s.get("by_category") or []],
           "by_signal": [{"signal": r["signal"], "words": _words(r["signal"]), "category": r["category"], "severity": r["severity"],
                          "action": r["actionable"], "findings": r["n"], "dollars": _dollars(r["shortfall_cents"])} for r in sigs[:MAX_ROWS]],
           "by_payer": [{"payer": r["payer_group"], "kind": r["payer_kind"], "findings": r["n"], "dollars": _dollars(r["shortfall_cents"])}
                        for r in s.get("by_payer") or []],
           "by_month_of_service": [{"month": m, "by_category": months[m]} for m in newest[:MAX_MONTHS]],
           "deadlines": {"words": "the billers' appeals and corrections still open, by when their windows close; the owner's work and what is done or accepted are out",
                         **{"date_passed" if b == "expired" else b: {"findings": (dl.get(b) or {}).get("n") or 0, "dollars": _dollars((dl.get(b) or {}).get("shortfall_cents"))}
                            for b in ("expired", "due_30d", "due_90d", "later")}},
           "owner_line": {"words": OWNER_WORK_WORDS, "items": owner.get("n") or 0, "dollars": _dollars(owner.get("cents"))},
           "context": [{"signal": r["signal"], "words": _words(r["signal"]), "year": r["year"], "dollars": _dollars(r["shortfall_cents"])}
                       for r in context[:MAX_ROWS]],
           "years": list(s.get("years") or [])}
    if len(sigs) > MAX_ROWS:
        out["signals_left_out"] = len(sigs) - MAX_ROWS
    if len(context) > MAX_ROWS:
        out["context_left_out"] = len(context) - MAX_ROWS
    if len(newest) > MAX_MONTHS:
        out["older_months_left_out"] = len(newest) - MAX_MONTHS
    return out


def _left(rows: list[dict], shown: int, n: str, cents: str) -> Optional[dict]:
    rest = rows[shown:]
    if not rest:
        return None
    return {"rows": len(rest), "findings": sum(r[n] or 0 for r in rest), "dollars": _dollars(sum(r[cents] or 0 for r in rest))}


def _payers(args: dict, ctx: dict) -> dict:
    """Findings by payer and clinician (GET /api/payers and /api/providers: api.payers, api.providers)."""
    a = _api()
    top = _top(args, 25, MAX_ROWS)
    ps = list(_page(a.payers, _="ask") or [])
    pv = list(_page(a.providers, _="ask") or [])
    # each clinician named as Who & what names them (the page's NPI column stays on the page)
    labels = _clinicians()
    named = {r["npi"]: labels.get(r["npi"]) or _tell_apart({r["npi"]: r["name"]})[r["npi"]] for r in pv}

    def money(r: dict) -> dict:         # the dollar columns of both tables
        part = _split(r)
        return {**{f"{k}_dollars": v["dollars"] for k, v in part.items()},
                "for_the_owner_dollars": _dollars(r["owner_cents"]), "all_dollars": _dollars(r["shortfall_cents"])}
    out = {"view": "payers", "page": "Findings by payer and clinician", "basis": PAYERS_BASIS,
           "by_payer": [{"payer": r["payer_group"], "kind": r["payer_kind"], "findings": r["findings"], **money(r)} for r in ps[:top]],
           "by_rendering_provider": [{"provider": named[r["npi"]], "type": r["tier"], "findings": r["findings"], **money(r)}
                                     for r in pv[:top]]}
    if any(r.get("expired_n") for r in ps[:top] + pv[:top]):
        out["expired_words"] = OPEN_AND_EXPIRED
    for key, rows in (("payers_left_out", ps), ("providers_left_out", pv)):
        rest = _left(rows, top, "findings", "shortfall_cents")
        if rest:
            out[key] = rest
    return out


def _trends(args: dict, ctx: dict) -> dict:
    """The category pages' lines per month (GET /api/trends: api.trends), narrowed here to a payer and months."""
    a = _api()
    by = _choice(args.get("by") or "payer", ("payer", "signal"), "Trends go by payer or by signal (finding type).")
    category = args.get("category") or None
    if category:
        category = _choice(category, a.MONEY_CATEGORIES, "The category is " + ", ".join(a.MONEY_CATEGORIES) + ".")
    if by == "signal" and args.get("payer") not in (None, ""):
        # GET /api/trends by finding type counts every payer together: a payer's rows would be none, read as no findings
        raise ToolError("Trends by finding type count every payer together, as the page does. For one payer's months ask "
                        "trends by payer, or breakdown by signal with that payer.")
    signal, payer = _signals(args.get("signal")), _payer_group(args.get("payer"))
    mf, mt = _month(args.get("month_from")), _month(args.get("month_to"))
    top = _top(args, 60, MAX_TREND_ROWS)
    got = _page(a.trends, category=category, signal=signal, by="signal" if by == "signal" else "payer_group", _="ask")
    rows = [r for r in got or [] if (not payer or r["grp"] == payer) and (not mf or r["month"] >= mf) and (not mt or r["month"] <= mt)]
    rows.sort(key=lambda r: (str(r["month"]), r["n"] or 0), reverse=True)       # newest month first, the most findings first in it
    out = {"view": "trends", "page": "the category pages' Lines per month (every status)", "basis": TRENDS_BASIS,
           "by": "payer" if by == "payer" else "signal",
           "filters": {k: v for k, v in (("category", category), ("signal", signal), ("payer", payer), ("month_from", mf), ("month_to", mt)) if v},
           "rows": [{"month": r["month"], by: r["grp"], **({"words": _words(r["grp"])} if by == "signal" else {}),
                     "findings": r["n"], "dollars": _dollars(r["cents"])} for r in rows[:top]]}
    rest = _left(rows, top, "n", "cents")
    if rest:
        out["left_out"] = rest
    return out


def _causes(args: dict, ctx: dict) -> dict:
    """Bigger wins' Stop the leaks (GET /api/brief's causes), with who fixes each and its trend as the page words them."""
    wins = _wins("denial_causes")
    causes = wins.get("denial_causes") or []

    def trend(c: dict) -> Optional[str]:      # today.js winsTab's trend
        if not c.get("n_prev"):
            return None
        return "rising" if c["cents90"] > c["cents_prev"] * RISING else ("falling" if c["cents90"] < c["cents_prev"] * FALLING else "steady")
    return {"view": "causes", "page": "Bigger wins: Stop the leaks", "basis": CAUSES_BASIS,
            "through_days_ago": _days_ago(wins.get("day")) if wins.get("ready") else None,
            "causes": [{"cause": c["label"], "finding_type": c["signal"], "who_fixes_it": WHO_FIXES.get(c["work"], "Billing"),
                        "last_90_days": {"items": c["n90"], "dollars": _dollars(c["cents90"])},
                        "the_90_days_before": {"items": c["n_prev"], "dollars": _dollars(c["cents_prev"])},
                        "trend": trend(c)} for c in causes]}


def tool_breakdown(args: dict, ctx: dict) -> dict:
    view = _choice(args.get("view") or "breakdown", BREAKDOWN_TAKES, "The view is breakdown, overview, payers, trends or causes.")
    _given(args, view, BREAKDOWN_TAKES)
    if view != "causes":        # Stop the leaks says so itself on a store not analysed (insights' levers: nothing yet)
        _need_analysis()
    return {"breakdown": _who_and_what, "overview": _overview, "payers": _payers, "trends": _trends,
            "causes": _causes}[view](args, ctx)


# ------------------------------------------------------------------------------------------------------- definitions
def _list(words: dict) -> str:
    return "; ".join(f"{k}: {v}" for k, v in words.items())


_DIMS = list(DIM_WORDS)
TOOLS = [
    {"name": "rates",
     "description": "What payers pay, from the pages that show it. view code_rates (the default, the page Average paid by payer and code): for each "
                    "procedure code, insurer and plan type, the paid lines, what was collected per unit (the insurer's payment "
                    "plus what it put on the patient) against the payer's allowed amount, this year's median allowed and that "
                    "as a share of what Medicare Part B allowed, and what came up short of allowed (with no reason given, "
                    "named reductions, Medicare's sequestration and quality adjustments); with codes and an insurer or plan "
                    "type it also gives that page's one answer for each code. view contracts_table (the Contracts page's "
                    "table): each payer group's usual allowed amount for the table's codes as a share of what Medicare paid "
                    "for the same code and clinician type in the last full year. view vs_medicare (Bigger wins, Raise the "
                    "rates): each insurer's commercial plans, and its Medicare Advantage ones, as a share of Medicare, and what "
                    "bringing them up to Medicare would be worth a year (one plan at a time: the insurers tool). view your_fees (Bigger wins, Your fees): codes whose "
                    "fee is below what a payer allows, and what that left unpaid. Dollars throughout.",
     "input_schema": {"type": "object", "properties": {
         "view": {"type": "string", "enum": list(RATES_TAKES), "description": "Which page's figures (default code_rates)."},
         "codes": {"type": "array", "items": {"type": "string"}, "maxItems": MAX_CODES,
                   "description": "code_rates: codes, each matched from its start as the page's Code box matches (99214, "
                                  "17311). contracts_table: some of the table's codes. your_fees: whole codes."},
         "payer": {"type": "string", "description": "An insurer or payer group, or part of its name (Humana, Anthem). code_rates "
                                                    "matches the insurer as the remittances name it. vs_medicare also knows the other "
                                                    "names of an insurer (UHC, BCBS), and with Medicare Advantage or commercial after "
                                                    "the name gives that row alone. The other views match the payer group."},
         "plan": {"type": "string", "description": "code_rates: a plan type, or part of it (PPO, HMO, Medicare Advantage, "
                                                   "Medicaid, Medicare Part B)."},
         "tier": {"type": "string", "enum": list(TIER_WORDS), "description": "contracts_table: physician (default), or "
                                                                            "nonphysician for PAs and NPs."},
         "year": {"type": "string", "description": "contracts_table: the year (YYYY); default the last full year, as the page shows."},
         "accounted": {"type": "boolean", "description": "code_rates: also give the page's Every line accounted for."}},
         "additionalProperties": False}},
    {"name": "breakdown",
     "description": "Findings counted and summed as the analysis pages count them; never the items behind a figure. view "
                    "breakdown (the default; Who & what, and the Downcoding page's panels): one family of findings by one or "
                    "two dimensions (clinician, payer, plan, code, billed to paid code, finding type, category, month, quarter "
                    "or year paid, modifier, place of service, clinician type, location, diagnosis, reason code, status and "
                    "more), each row with its findings, dollars, open, expired, still appealable, paid back and lost, and the lines "
                    "billed behind it with findings per 100 lines. Use it for any question about a clinician's or a payer's "
                    "denials, downcoding or bundling. view "
                    "overview (the Overview page): the money by category, finding type, payer and month of service, its tiles "
                    "(appealable, correctable, denied never paid, due in 30 days...), the owner's contract questions, and the "
                    "context rows (MIPS, the 2% reduction). view payers (Findings by payer and clinician): each payer's findings and dollars (open "
                    "for the billers, expired, open for the owner, all), and each rendering clinician's. view trends: findings and "
                    "dollars per month of service by payer or by finding type, every status. view causes (Bigger wins, Stop "
                    "the leaks): the denial causes of the last 90 days of payments against the 90 days before, who fixes each "
                    "and whether it is rising. Dollars throughout.",
     "input_schema": {"type": "object", "properties": {
         "view": {"type": "string", "enum": list(BREAKDOWN_TAKES), "description": "Which page's figures (default breakdown)."},
         "family": {"type": "string", "enum": list(FAMILY_WORDS),
                    "description": "breakdown: which findings (default all). " + _list(FAMILY_WORDS)},
         "by": {"type": "string", "enum": _DIMS, "description": "breakdown: the first dimension (default payer). trends: payer "
                                                                "(default) or signal. " + _list(DIM_WORDS)},
         "then_by": {"type": "string", "enum": _DIMS, "description": "breakdown: a second dimension, for a table of the two."},
         "status": {"type": "string", "enum": list(STATUS_WORDS),
                    "description": "breakdown and overview, as the pages' Status picker: open (default), all (on breakdown, "
                                   "every status but dismissed), in_progress, appealed, resolved (paid), lost, dismissed (let go)."},
         "payer": {"type": "string", "description": "breakdown and trends: only this payer group, or part of its name."},
         "provider": {"type": "string", "description": "breakdown: only this clinician, by name or part of it."},
         "plan": {"type": "string", "description": "breakdown: only this plan, as the plan rows spell it."},
         "code": {"type": "string", "description": "breakdown: only this billed code, e.g. 99214."},
         "year": {"type": "string", "description": "breakdown: only findings paid in this year (YYYY). overview: only this year "
                                                   "(default every year)."},
         "month_from": {"type": "string", "description": "breakdown (month paid) and trends (month of service): from this "
                                                         "month, YYYY-MM."},
         "month_to": {"type": "string", "description": "breakdown and trends: to this month, YYYY-MM."},
         "signal": {"type": "string", "description": "breakdown and trends: only this finding type (several comma separated), "
                                                     "e.g. DENIED_AUTH."},
         "category": {"type": "string", "enum": ["downcoding", "bundling", "denial", "underpayment", "fees", "contract"],
                      "description": "trends: only this category."},
         "top": {"type": "integer", "minimum": 1, "maximum": MAX_TREND_ROWS,
                 "description": f"breakdown and payers: at most this many rows (default 20 and 25, at most {MAX_ROWS}); trends: "
                                f"at most this many rows (default 60, at most {MAX_TREND_ROWS})."}},
         "additionalProperties": False}},
]
RUN = {"rates": tool_rates, "breakdown": tool_breakdown}
