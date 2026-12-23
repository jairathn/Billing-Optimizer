"""Ask's collections tool (remitwatch/api_chat.py registers it): the practice's money by the month EMA posted it and by
payer, from EMA's Production report, and EMA's A/R by age, by party, and insurance's by payer group as the panel draws it
(patients' A/R is one row of by_party: the panel draws no patients' A/R by payer group), from the A/R report, with the
reports' as-of dates and whether each is stale. It calls what the Results tab's Collections panel calls
(practice_collections.figures, GET /api/collections, with the months as asked), on the store or the dashboard's copy, so
every figure is the panel's, in dollars. Everyone signed in sees it, as the Results tab (no owner's password).

Summaries only, each built from a whitelist of fields: months, payer groups, parties, age bands, counts, dollars and the
reports' own as-of dates (the Production report's is its newest posting's day, which can be one claim's own day: the panel
shows it beside every EMA figure, and Ask reads what the person asking may see on the pages). Never a ledger line, a
payment, an A/R row, a claim id or a check number. Patient payments by clinician cannot be had (EMA's postings carry no
clinician): the tool says so."""
from __future__ import annotations

from typing import Any

from .api_chat import ToolError, _api, _dollars, _text

# payer groups one answer lists, as the Collections panel draws them (static/results.js RS_COLL_PAYERS, which
# tests/test_ask_collections.py reads), and the rest in the panel's own line: how many, and what they collected or hold
PAYERS = 25
# months one answer lists, newest first. The panel lists every month of the span, and the Production ledger keeps about
# three years (ema_ledger.RETAIN_DAYS), so only a longer span is cut: the tool says how many older months the panel lists
# besides, never a sum of them, which the panel does not show
MAX_MONTHS = 60
BY = ("month", "payer")
TAKES = ("from", "to", "by")
INSTEAD = ("What insurers paid by month, from the remittances, is on file all the same: ask payments with view=payments_by_month. Patient "
           "payments and write-offs are not in it.")
PARTY_WORDS = ("The A/R by payer group is insurance's only, as the Results tab's Collections panel draws it; patients' A/R is "
               "one row of by_party, by age.")

TOOLS = [
    {"name": "collections",
     "description": "The practice's collections and A/R, as the Results tab's Collections panel shows them. From EMA's "
                    "Production report, for each month EMA posted the money in (not the month of service): charges, what "
                    "insurers paid, what patients paid, the two together (collected), the contractual adjustments, and "
                    "what was written off by the payer's reason, late filing apart; by month (by='month', newest first) or "
                    "by payer group over the months (by='payer'). From EMA's A/R report: the A/R by age (0 to 30, 31 to "
                    "60, 61 to 90, 91 to 120, over 120 days from the aging date), for insurance and for patients, and "
                    "insurance's by payer group. With each report's as-of date and whether it is stale, and what cannot be had on this "
                    "site and why. Use it for total collections, patient payments, write-offs and the A/R. Months are "
                    "YYYY-MM; the default is this month and the twelve before it. Patient payments by clinician cannot "
                    "be had (use providers for what insurers paid on a clinician's services).",
     "input_schema": {"type": "object", "properties": {
         "from": {"type": "string", "description": "First posted month, YYYY-MM."},
         "to": {"type": "string", "description": "Last posted month, YYYY-MM."},
         "by": {"type": "string", "enum": list(BY), "description": "month (default): each posted month; payer: each payer group over the months."}},
         "additionalProperties": False}},
]


def _month(v: Any) -> str | None:
    if v is None or v == "":
        return None
    from .practice_collections import _MONTH
    if not isinstance(v, str) or not _MONTH.fullmatch(v.strip()):
        raise ToolError("Months are YYYY-MM, e.g. 2026-01.")
    return v.strip()


def _money(r: dict, words: dict) -> dict:
    """One month's, payer's or the span's figures in dollars, its write-offs by the payer's reason in words."""
    return {"charges": _dollars(r["charges_cents"]), "of_which_products": _dollars(r["products_cents"]),
            "insurance_paid": _dollars(r["ins_paid_cents"]), "patient_paid": _dollars(r["pat_paid_cents"]),
            "collected": _dollars(r["collected_cents"]), "contractual": _dollars(r["contractual_cents"]),
            "written_off": _dollars(r["written_off_cents"]), "of_which_late_filing": _dollars(r["late_filing_cents"]),
            "written_off_by_reason": {str(words.get(x["reason"], "another reason")): _dollars(x["cents"])
                                      for x in r.get("by_reason") or []}}


def _ar_row(r: dict) -> dict:
    from .practice_collections import BAND_LABELS
    return {"total": _dollars(r["total_cents"]), "lines": int(r["lines"]),
            "by_age": {BAND_LABELS[k]: _dollars(v) for k, v in r["bands"].items() if v},
            "of_which_on_lines_ema_shows_denied": _dollars(r["denied_cents"])}


def _ar(ar: dict) -> dict:
    out: dict = {"available": bool(ar["available"])}
    if not ar["available"]:
        out["why"] = ar["why"]
        return out
    out.update({"as_of": ar["as_of"], "days_old": ar["days"], "stale": bool(ar["stale"]), "basis": ar["basis"],
                "adds_up": bool(ar["adds_up"]),
                "by_party": [dict(_ar_row(r), party=r["party"]) for r in ar["by_party"]]})
    if ar["stale_words"]:
        out["stale_words"] = ar["stale_words"]
    if ar["window_words"]:
        out["window_words"] = ar["window_words"]
    if ar["data_tab"] is not None:
        out["same_as_the_data_tabs_insurance_a_r"] = bool(ar["data_tab"]["matches"])
    rows = [r for r in ar["by_payer"] if r["party"] == "insurance"]           # as the panel draws it: insurance's only
    out["by_payer"] = [dict(_ar_row(r), party=r["party"], payer=r["payer"]) for r in rows[:PAYERS]]
    if len(rows) > PAYERS:
        rest = rows[PAYERS:]          # the panel's line: "N more payers hold $X of the insurance A/R"
        out["other_payers"] = {"payers": len(rest), "total": _dollars(sum(r["total_cents"] for r in rest))}
    return out


def tool_collections(args: dict, ctx: dict) -> dict:
    from . import practice_collections as pc
    if args.get("party") not in (None, "", "insurance"):
        raise ToolError(PARTY_WORDS)
    extra = sorted(k for k in args if k not in TAKES and k != "party")
    if extra:
        raise ToolError(f"The collections tool takes from, to and by; not {', '.join(extra)}.")
    a, b = _month(args.get("from")), _month(args.get("to"))
    by = args.get("by") or "month"
    if by not in BY:
        raise ToolError("by is month or payer.")
    conn = _api().db()
    try:
        # the months as asked, worked out once where the panel works them out (GET /api/collections hands figures the
        # months it was given), so the default, the order and the figures are the panel's
        d = pc.figures(conn, a, b)
    except ValueError as exc:
        from . import runlog
        runlog.caught(exc, "ask_collections.figures", level="warning")
        raise ToolError("Months are YYYY-MM, e.g. 2026-01.") from None
    finally:
        conn.close()
    words = d["reasons"]
    p = d["production"]
    prod: dict = {"available": bool(p["available"])}
    if p["available"]:
        prod.update({"as_of": p["as_of"], "days_old": p["days"], "stale": bool(p["stale"]),
                     "months_on_file": {"from": p["first_month"], "to": p["last_month"]}})
        for k in ("stale_words", "coverage_words", "outside_words"):
            if p[k]:
                prod[k] = p[k]
    else:
        prod["why"] = p["why"]
        prod["instead"] = INSTEAD
    out: dict = {"from": d["from"], "to": d["to"], "basis": d["basis"], "production": prod,
                 "clinicians": d["clinicians"], "ar": _ar(d["ar"])}
    if p["available"] and d["totals"] is not None:
        out["totals"] = _money(d["totals"], words)
        out["adds_up"] = bool(d["reconciled"]["adds_up"])
        if not d["reconciled"]["adds_up"]:
            out["does_not_add_up"] = d["reconciled"]["words"]
        if by == "month":
            months = d["months"]           # newest first, as the panel lists them
            out["months"] = [dict(_money(m, words), month=m["month"], partial=bool(m["partial"])) for m in months[:MAX_MONTHS]]
            if len(months) > MAX_MONTHS:
                n = len(months) - MAX_MONTHS
                out["older_months_left_out"] = {
                    "months": n, "words": (f"The Collections panel lists {n:,} older month{'s' if n != 1 else ''} of this span "
                                           f"too. To have {'them' if n != 1 else 'it'}, ask again with "
                                           f"to={months[MAX_MONTHS]['month']}.")}
        else:
            payers = d["payers"]           # most collected first, as the panel lists them
            out["payers"] = [dict(_money(r, words), payer=r["payer"]) for r in payers[:PAYERS]]
            if len(payers) > PAYERS:
                rest = payers[PAYERS:]     # the panel's line: "N more payers collected $X"
                out["other_payers"] = {"payers": len(rest), "collected": _dollars(sum(r["collected_cents"] for r in rest))}
    checks = [{"check": c["id"], "status": c["status"], "words": c["text"]} for c in d["checks"]]
    if checks:
        out["ledger_checks"] = checks
    return out


RUN = {"collections": tool_collections}
