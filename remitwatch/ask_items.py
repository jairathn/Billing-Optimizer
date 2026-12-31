"""Ask's tools for one item, a payer's rules and the clinicians (remitwatch.api_chat reads TOOLS and RUN from here).

- item: one item as its panel shows it. api.finding_page (GET /api/findings/{id}?story=1) gives the item with the state a
  person's newer status gives it (api._report_state), the report in force (mistakes.for_panel), its faxes and its history,
  and what api._explained adds: story.explain's verdict and next step, the route card (routes.card) and EMA's block
  (ema_checks.claim_block). The decision log is api_ops.finding_decisions (GET /api/findings/{id}/decisions). An item the
  archive took opens from api_ops.archived_finding inside finding_page, and is said so. A reason or remark code alone is
  read from codes.CARC and codes.RARC (GET /api/codes).
- payer_rules: how a payer takes each kind of request (routes.table over payer_routes.json, by the research's payer group,
  routes.research_group), its confirmed fax numbers (api.fax_payers), why it does not pay a code (rarely_paid.why on its
  largest open item of that code, the evidence rows left out as api._with_payer_rules leaves them), what the note reviews
  found missing (lessons.summarize, as GET /api/lessons calls it) and the Faxes page as counts (api.faxes_list,
  api.fax_payers).
- providers and provider: the Providers tab (activity.overview, trend, recent and detail through api._activity, as the
  /api/activity routes call them) and the clinicians' denial rates (api_results.results_denials_clinicians), for everyone
  signed in: Ask is not locked to the owner (the owner's decision of 7 Dec 2026), though those routes keep the owner's
  password. The lessons view names the clinicians for everyone too.

Every answer is built from a list of fields, never a page's row as it comes: no patient's name or initials, record or
member number, claim id, check or trace number, note or fax text, or file name. A date is given as days from today, the
one form every tool uses; with today's date in Ask's instructions that tells the date, which the person asking may see on
the pages too (the owner's decision of 7 Dec 2026: Ask reads what the person asking may see). The rules' own sentences go
out with each date turned into days from today, the item's own claim numbers and
check tails taken out, and Ask's masker (api_chat.mask_question) over the rest. The labels are the pages' own: the
Python tables (states.LABELS, insights.SIGNAL_LABELS, WORK_TYPES, STATUS_LABELS) and, for words only a page script
holds, its label tables read from the script itself (static/features.js, faxes.js, providers.js, desk.js). Dollars,
never cents. Nothing here decides, changes or logs anything about an item."""
from __future__ import annotations

import datetime
import json
import re
from pathlib import Path
from typing import Any, Optional

from fastapi import HTTPException

from .api_chat import (DAYS_WORDS, FID, MAX_LIST, NOT_ANALYSED, ToolError, _activity, _api, _dollars, _given, _months,
                       _need_analysis, _owner_signals, _refused, _text, _who, _worth, day_fields, mask_question)

STATIC = Path(__file__).with_name("static")
PARTS = ("all", "next_step", "why_ranked", "codes", "history", "faxes", "route", "why_unpaid", "ema")
# the inputs each view takes: one it does not take is told to the model, never dropped (the trend, the recent weeks and
# the denial rates are every clinician's over every period, the Faxes page and the lessons every payer's)
VIEW_TAKES = {"route": {"payer", "request"}, "why_unpaid": {"payer", "code"}, "lessons": {"code"}, "faxes": set()}
PROVIDER_TAKES = {"overview": {"from", "to", "who"}, "trend": {"by", "metric"}, "recent": set(), "denials": set()}
VIEWS = tuple(VIEW_TAKES)
PROVIDER_VIEWS = tuple(PROVIDER_TAKES)
MAX_ROWS = 10               # rows of one list an item's answer carries (newest first), the rest counted
MAX_MONTHS = 24             # months or quarters a clinician's series carries, newest first
WORDS_CAP = 600             # characters of one sentence the rules wrote
STEP_CAP = 1800             # characters of what an item's page says to do: when not to do it stands at the end, and is never cut off
STEPS = 12                  # steps of an item's next step
COLLECTIONS = ("By month of service, from the payers' remittances (835s): insurer_paid is what payers paid on each clinician's "
               "services; patient payments are not in it. A month is incomplete until its claims are answered.")
PLACES = ("The places are states, read from Medicare's jurisdiction on each clinic day's Medicare claims, not offices: the "
          "remittances name no office.")
# the Providers tab's own words beside its figures (static/providers.js: each table column's head and tip, the notes under
# the tables, and the panel "What this cannot show"), sent beside the overview's rows; tests/test_ask_items.py keeps each
# one equal to the script
COLUMN_WORDS = {
    "days_per_week": ("Clinic days a week", "over the weeks between that clinician's first and last clinic day in these months"),
    "patients_per_week": ("Patients a week", "over the same weeks; a clinician with short days and more of them can match one with "
                                             "long days and fewer"),
    "patients": ("Patients seen", None),
    "per_clinic_day": ("Per clinic day", "median over clinic days"),
    "by_state": ("Per clinic day, by state", "median on clinic days that had a Medicare claim, by the state of the Medicare "
                                             "contractor that paid it, which follows the office where the visit took place. Days "
                                             "with no Medicare claim carry no state."),
    "new_per_day": ("New patients a clinic day", "mean over clinic days"),
    "new_share": ("New, share of visits", None),
    "other_contacts": ("Post-op and nurse contacts", "patient-days whose only service was a post-operative check, a light-box "
                                                     "session or an injection given by staff; not counted as patients seen"),
    "panel": ("Panel", "different patients seen in the twelve months ending with the last month chosen"),
    "kept_share": ("Kept from the year before", "of the patients this clinician saw in the twelve months before, the share seen "
                                                "again by anyone in the practice"),
    "kept_est_share": ("The same, established patients only", "leaving out patients who were new to this clinician in the "
                                                              "earlier year"),
    "kept_same_share": ("Came back to the same clinician", "of the patients this clinician saw in the twelve months before, the "
                                                           "share this clinician saw again"),
    "new_back_365": ("New patients back within a year †", "new patients who returned to anyone in the practice within 365 days"),
    "est_high_share": ("Established visits billed 99214 or 99215", None),
    "est_alone_high_share": ("The same, visits with no procedure", "established patient visits on a day with no biopsy, "
                                                                   "destruction, excision or injection for that patient"),
    "new_high_share": ("New visits billed 99204 or 99205", None),
    "downcoded_per_100_visits": ("Downcoded per 100 visits", "visits a payer paid at a lower level, per 100 visits billed "
                                                             "(count in brackets)"),
    "medicare_share": ("Medicare share of patients", "Medicare and Medicare Advantage"),
    "biopsied_per_100_medicare": ("Biopsied per 100, Medicare", None),
    "biopsied_per_100_other": ("Biopsied per 100, others", None),
    "lesions_per_biopsied_patient": ("Lesions per biopsied patient", None),
    "lesions_per_clinic_day": ("Lesions biopsied per clinic day", None),
    "path_read_share": ("Slides read here", "share of patients biopsied whose slide was billed by this practice the same day"),
    "cancer_per_100_biopsied": ("Skin cancer treated here per 100 first biopsies ‡", None),
    "allowed_per_patient": ("Allowed per patient seen", "pathology, radiation, skin substitute products and drugs left out"),
    "allowed_per_clinic_day": ("Allowed in the exam room, per clinic day", None),
    "clinic_allowed": ("Allowed in the exam room", None),
    "path_generated_per_patient": ("Pathology read here on their biopsies, per patient", "allowed for slides read in this "
                                   "practice on specimens this clinician took, billed under the reading physician"),
    "product_allowed": ("Skin substitutes and drugs", "allowed for the products themselves, which mostly covers what they cost"),
    "path_only": ("Pathology read", None),
    "radiation": ("Radiation", None),
    "allowed": ("Allowed, everything", None),
    "insurer_paid": ("Paid by insurers", "what the payers paid on these services, from their remittances (Ask calls it "
                                         "collections from insurers); patient payments are not in it"),
    "allowed_share_of_charge": ("Allowed as share of charges", None),
}
TABLE_NOTES = ("Read from the remittances, so it counts visits an insurer has decided. A self-pay or cosmetic visit never reaches "
               "a payer, and a payer whose remittances do not arrive here is missing too.",
               "A slide read on its own bill, a radiation treatment, a post-operative check and a visit to the nurse are counted "
               "apart from patients seen.",
               "A week is counted between that clinician's first and last clinic day in these months.",
               "Shares are left blank under 30 visits.")
CANNOT_SHOW = ("Whether a light day was an empty schedule or patients who did not come. That needs the appointment export from "
               "EMA (scheduled, arrived, no-show, cancelled, with clinician and office). Nothing here reads it yet.",
               "What each clinician costs: support staff, rooms, pay.",
               "Visits no insurer pays for, before the EMA exports begin, and visits paid by a payer whose remittances do not "
               "arrive here.",
               "What the pathology showed. A biopsy rate says how often, not how well chosen.")


def _tab_words(rows: list) -> dict:
    """The Providers tab's words for the columns the rows carry, its notes and what it cannot show."""
    have = {k for r in rows for k in r} if rows else set(COLUMN_WORDS)
    cols = {k: ({"column": h, "tip": t} if t else {"column": h}) for k, (h, t) in COLUMN_WORDS.items() if k in have}
    return {"columns": cols, "notes": list(TABLE_NOTES), "what_this_cannot_show": list(CANNOT_SHOW)}


# ------------------------------------------------------------------------------------------------ the pages' own words
_JS_TOKEN = re.compile(r"""\s*(?:(?P<str>'(?:[^'\\\n]|\\.)*'|"(?:[^"\\\n]|\\.)*")|(?P<name>[A-Za-z_$][\w$]*)|"""
                       r"""(?P<num>-?\d+(?:\.\d+)?)|(?P<p>[{}\[\]:,()]))""", re.S)
_PAGE_WORDS: dict = {}


def _unquote(s: str) -> str:
    return re.sub(r"\\(.)", lambda m: {"n": "\n", "t": "\t"}.get(m.group(1), m.group(1)), s[1:-1])


def _js_value(src: str, name: str) -> Any:
    """The value of `const NAME = {...}` (or [...], or new Set([...])) in a page script, with any `NAME.key = '...';` after
    it: strings, numbers, lists and objects only. None when the script has no such table."""
    m = re.search(r"\bconst\s+" + re.escape(name) + r"\s*=\s*(?:new\s+Set\s*\(\s*)?", src)
    if not m:
        return None
    toks, pos, depth = [], m.end(), 0
    while True:
        t = _JS_TOKEN.match(src, pos)
        if not t or t.lastgroup is None:
            return None
        pos = t.end()
        tok = (t.lastgroup, t.group(t.lastgroup))
        if tok[0] == "p" and tok[1] in "()":
            continue
        toks.append(tok)
        if tok[0] == "p" and tok[1] in "{[":
            depth += 1
        elif tok[0] == "p" and tok[1] in "}]":
            depth -= 1
        if depth <= 0:
            break
    it = iter(toks)

    def value(tok: tuple) -> Any:
        kind, v = tok
        if kind == "str":
            return _unquote(v)
        if kind == "num":
            return float(v) if "." in v else int(v)
        if kind == "name":
            return {"true": True, "false": False, "null": None}.get(v, v)
        if v == "[":
            out: list = []
            for t in it:
                if t == ("p", "]"):
                    return out
                if t != ("p", ","):
                    out.append(value(t))
            raise ValueError("an unclosed list")
        if v == "{":
            obj: dict = {}
            for t in it:
                if t == ("p", "}"):
                    return obj
                if t == ("p", ","):
                    continue
                key = _unquote(t[1]) if t[0] == "str" else t[1]
                if next(it) != ("p", ":"):
                    raise ValueError("a key with no value")
                obj[key] = value(next(it))
            raise ValueError("an unclosed object")
        raise ValueError("an unexpected token")
    got = value(next(it))
    if isinstance(got, dict):
        for k, v in re.findall(r"\b" + re.escape(name) + r"\.([A-Za-z_]\w*)\s*=\s*('(?:[^'\\]|\\.)*'|\"(?:[^\"\\]|\\.)*\")\s*;", src):
            got[k] = _unquote(v)
    return got


def page_words(script: str, name: str) -> Any:
    """A label table of a page script (static/<script>), as the page draws it, read once; {} when it cannot be read (the
    keys then stand for themselves, and tests/test_ask_items.py fails so the reading is mended)."""
    key = (script, name)
    if key not in _PAGE_WORDS:
        try:
            got = _js_value((STATIC / script).read_text(encoding="utf-8"), name)
        except (OSError, ValueError, StopIteration) as exc:
            from . import runlog
            runlog.caught(exc, "ask_items.page_words", level="warning")
            got = None
        _PAGE_WORDS[key] = got if isinstance(got, (dict, list)) else {}
    return _PAGE_WORDS[key]


def page_number(script: str, name: str) -> Optional[float]:
    """A number a page script names (desk.js's LOW_CHANCE), or None."""
    key = (script, "#" + name)
    if key not in _PAGE_WORDS:
        try:
            m = re.search(r"\b" + re.escape(name) + r"\s*=\s*(-?\d+(?:\.\d+)?)", (STATIC / script).read_text(encoding="utf-8"))
            _PAGE_WORDS[key] = float(m.group(1)) if m else None
        except OSError as exc:
            from . import runlog
            runlog.caught(exc, "ask_items.page_number", level="warning")
            _PAGE_WORDS[key] = None
    return _PAGE_WORDS[key]


def _label(script: str, table: str, key: Any, absent: Any = "key") -> Any:
    """A key's words in a page's label table: the first of a pair (['Work now', 'xs-now']); the key itself when the table
    has none, or `absent` when given (a payer's decision the page draws no word for, 'none', shows nothing)."""
    v = page_words(script, table).get(str(key)) if key not in (None, "") else None
    if isinstance(v, list):
        v = v[0] if v else None
    return v if isinstance(v, str) else (key if absent == "key" else absent)


# ------------------------------------------------------------------------------------------------------ days and words
def _today() -> datetime.date:
    from . import runtime
    return datetime.date.fromisoformat(runtime.practice_today())


def _day_of(v: Any) -> Optional[datetime.date]:
    """The practice's day of a date or a moment the store keeps, or None."""
    s = str(v or "").strip()
    if not s:
        return None
    if len(s) > 10:
        from . import runtime
        s = runtime.practice_date(s)
    try:
        return datetime.date.fromisoformat(s[:10])
    except ValueError:
        return None


def _from_today(v: Any) -> Optional[int]:
    """Days from today to a date (negative: past)."""
    d = _day_of(v)
    return None if d is None else (d - _today()).days


def _ago(v: Any) -> Optional[int]:
    """Days since a date or a moment (0: today)."""
    n = _from_today(v)
    return None if n is None else -n


def _when(d: datetime.date) -> str:
    n = (d - _today()).days
    if n == 0:
        return "[today]"
    return f"[in {n} day{'s' if n != 1 else ''}]" if n > 0 else f"[{-n} day{'s' if n != -1 else ''} ago]"


_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_DAY_WORDS = re.compile(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})\b", re.I)
_DAY_ISO = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})(?:T\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?(?![\d-])")
_DAY_US = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4})\b")
_TAIL = re.compile(r"(?i)\b(ending(?:\s+in)?|last four(?: digits)?)\s+[A-Za-z0-9?]{1,12}\b")
_ROWS = re.compile(r"\s*\(rows?\s+\d+(?:\s*[-,]\s*\d+)*\)")


def _dated(text: str) -> str:
    """Every date written in a sentence as days from today ("[in 389 days]", "[12 days ago]")."""
    def swap(y: str, m: str, d: str, whole: str) -> str:
        try:
            return _when(datetime.date(int(y), int(m), int(d)))
        except ValueError:
            return "[a date]" if re.search(r"\d{4}", whole) else whole
    text = _DAY_WORDS.sub(lambda m: swap(m.group(3), str(_MONTHS.index(m.group(1)[:3].lower()) + 1), m.group(2), m.group(0)), text)
    text = _DAY_ISO.sub(lambda m: swap(m.group(1), m.group(2), m.group(3), m.group(0)), text)
    return _DAY_US.sub(lambda m: swap(m.group(3), m.group(1), m.group(2), m.group(0)), text)


def _said(text: Any, secrets: tuple = (), cap: int = WORDS_CAP) -> Optional[str]:
    """A sentence the rules wrote, as the model may read it: dates as days from today, the item's own claim numbers, check
    and trace tails and row numbers out, then Ask's masker (names the store holds, ids, long numbers)."""
    t = _untyped(str(text or "").strip(), secrets)
    if not t:
        return None
    t = _dated(t)
    for s in secrets:
        if not isinstance(s, _Typed):
            t = re.sub(re.escape(s), "[an id]", t, flags=re.I)
    t = _TAIL.sub(r"\1 [kept out]", t)
    t = _ROWS.sub("", t)
    t, _n = mask_question(t)
    t = re.sub(r"[ \t]{2,}", " ", t).strip()
    return t if len(t) <= cap else t[:cap].rsplit(" ", 1)[0] + "..."


class _Typed(str):
    """What a person typed on the item, held among its identifiers (_typed): no sentence about the item repeats it."""


def _typed(f: dict, page: dict) -> tuple:
    """The item's note and the notes of its history, longest first: Ask never gives a note, and the state's sentence of an item
    let go, lost, done or sent quotes one (a person can type a name the store does not hold, which no masker knows). Each
    also without its first words ("Done: ...", "Billed: ..."), as the sentence quotes it."""
    out: set[str] = set()
    for note in [f.get("notes")] + [e.get("note") for e in page.get("events") or [] if isinstance(e, dict)]:
        words = " ".join(str(note or "").split())
        out |= {words, words.partition(":")[2].strip()}
    return tuple(_Typed(w) for w in sorted(out - {""}, key=lambda w: (-len(w), w)))


# what a state's sentence says just before it quotes a person's note
_QUOTES = re.compile(r"\b(?:marked \w+|let go|patient billed|hidden|started) by [^;:]*$", re.I)


def _untyped(text: str, secrets: tuple) -> str:
    """The sentence without a note it quotes. A state's sentence quotes one after a colon ("Let go by A person on Mar 3, 2026:
    the note"), whole or as far as it goes before it is cut (300 characters). A note of a word or two goes only where a
    person's act stands before the colon: "no answer by Jun 4: follow up" is the rules' own, whoever typed "follow up"."""
    from os.path import commonprefix
    notes = [s for s in secrets if isinstance(s, _Typed)]
    if not notes:
        return text
    t, at = " ".join(text.split()), 0
    while (at := t.find(": ", at)) >= 0:
        rest, act = t[at + 2:], bool(_QUOTES.search(t[:at]))
        held = 0
        for n in notes:
            k = len(commonprefix([rest, n]))
            if k >= 12 or (act and k and (k == len(n) or not re.search(r"\w", rest[k:]))):
                held = max(held, k)
        t = t[:at] + (" (with a note, kept out here)" if held else ": ") + rest[held:].lstrip(" " if held else "")
        at += 2
    return t


def _told(part: dict, key: str, secrets: tuple) -> tuple[Any, Any]:
    """A verdict's or a step's (headline, the rest) as the panel shows them. Where its sentence quotes a note, both are cut from
    the sentence without it: the panel's own cut falls at a colon or a full stop, so inside the note."""
    whole = " ".join(str(part.get(key) or "").split())
    clean = _untyped(whole, secrets)
    if clean == whole:
        return part.get("headline"), part.get("why")
    from .story import _headline
    return _headline(clean)


def _secrets(*values: Any) -> tuple:
    """An item's own identifiers (claim ids, the bill, payer claim and trace numbers, EMA's claim numbers, file names),
    five characters or more, longest first: taken out of every sentence about it."""
    out: set[str] = set()
    for v in values:
        for x in (v if isinstance(v, (list, tuple, set)) else [v]):
            s = str(x or "").strip()
            if len(s) >= 5:
                out.add(s)
    return tuple(sorted(out, key=lambda s: (-len(s), s)))


def _newest(rows: list, n: int = MAX_ROWS) -> tuple[list, int]:
    """The first n rows of a list already newest first, and how many were left out."""
    rows = list(rows or [])
    return rows[:n], max(0, len(rows) - n)


# ------------------------------------------------------------------------------------------------------- reason codes
_CODE = re.compile(r"(?:(CO|PR|OA|PI|CR)[-\s]?)?([A-Z]{0,2}\d{1,4}[A-Z]?)")


def code_meaning(raw: Any) -> dict:
    """What a reason (CARC) or remark (RARC) code means, from the app's own tables (codes.CARC, codes.RARC: GET /api/codes)."""
    from .codes import CARC, RARC
    s = _text(raw, 20, "A reason or remark code (one at a time)").upper().replace(" ", "")
    m = _CODE.fullmatch(s)
    if not m:
        raise ToolError("A reason code looks like CO-197 or 197; a remark code like N386 or MA130.")
    group, code = m.group(1), m.group(2)
    out: dict = {"code": s}
    if code in CARC:
        out["reason"] = {"code": code, "group": group, "words": CARC[code], "table": "claim adjustment reason codes (CARC)"}
    if not group and code in RARC:
        out["remark"] = {"code": code, "words": RARC[code], "table": "remittance advice remark codes (RARC)"}
    if len(out) == 1:
        raise ToolError(f"{s} is not in the app's tables of reason and remark codes (they hold the codes the payers here send "
                        "most; the X12 code lists have the rest).")
    return out


# ---------------------------------------------------------------------------------------------------------- one item
def _work_kind(f: dict) -> dict:
    """The item's kind of work as the lists and the export name it (api.findings_csv): For the owner for the owner's
    signals, else insights.WORK_TYPES by insights.work_type."""
    from .insights import WORK_TYPES, work_type
    if f.get("signal") in _owner_signals():
        return {"key": "owner", "label": "For the owner"}
    key = work_type(f.get("signal"), f.get("actionable"), f.get("carc"), f.get("state_rule"), f.get("late_kind"))
    w = next((x for x in WORK_TYPES if x["key"] == key), None) or {}
    return {"key": key, "label": w.get("label"), "needs": w.get("needs"), "how": w.get("how")}


def _base(f: dict, secrets: tuple) -> dict:
    """The fields every answer about an item carries."""
    from .api import SERVICE_ROW_WORDS
    from .insights import SIGNAL_LABELS, STATUS_LABELS, due_now, what_happened
    from .runtime import practice_today
    from .states import LABELS
    sig = f.get("signal")
    said = SIGNAL_LABELS.get(sig or "")
    ws = f.get("work_state")
    owners = ws == "work_now" and sig in _owner_signals()       # on the owner's list, never the billers' (as api_chat._row says it)
    # under a follow-up or a check first, what is due now (the state's own words, as the export says it), never the first
    # step of the item's first problem beside a kind_of_work that names the follow-up; else the step its facts decide, as
    # the export and the item's What to do box say it (appeals.next_step: a dispute past a corrected claim's limit, a
    # corrected claim past the window to appeal, a Medicare route; the review of 14 Dec 2026, L2), else its signal's step
    from .appeals import next_step
    again = due_now(sig, f.get("actionable"), f.get("carc"), f.get("state_rule"), f.get("state_basis"), state=ws, item=f,
                    today=practice_today())
    step = None if again else next_step(f)
    return {
        "id": f.get("finding_id"), "type": sig, "what_happened": what_happened(f),
        "what_to_do": _said(again or step, secrets, STEP_CAP) if (again or step) else (said[1] if said else None),
        "kind_of_work": _work_kind(f), "category": f.get("category"), "payer": f.get("payer_group"), "payer_kind": f.get("payer_kind"),
        **({"payer_name": f["payer_said"]} if f.get("payer_said") else {}),
        "code": f.get("procedure_code"), "billed_code": f.get("billed_code"), "payer_changed_it_from": f.get("original_procedure_code"),
        "modifiers": f.get("modifiers"), "service": SERVICE_ROW_WORDS.get(f.get("service_family") or "unlabeled"),
        "dollars": _worth(f.get("shortfall_cents")),
        "state": "owner_line" if owners else ws, "state_label": "For the owner" if owners else LABELS.get(ws or "", ws),
        "rule": f.get("state_rule"),
        "state_basis": _said(f.get("state_basis"), secrets),
        "state_from_a_persons_status": bool(f.get("state_by_status")),
        "status": f.get("status"), "status_label": STATUS_LABELS.get(f.get("status") or "", f.get("status")),
        "worked_by": f.get("worked_by") if f.get("worked_to") == f.get("status") else None,
        # the item's days as the lists give them (api_chat.day_fields: one helper for the list and the item)
        **day_fields(f),
        "owner_line": sig in _owner_signals(), "off_the_lists": bool(f.get("stale")),
        # its red boxes and its chance, as the panel's head shows them (api.finding_page: remitwatch.flags)
        "flags": [x.get("label") for x in f.get("flags") or [] if isinstance(x, dict)],
        "likelihood": (f.get("likely") or {}).get("words") if isinstance(f.get("likely"), dict) else None,
        "days_words": DAYS_WORDS,
    }


def _ranked(f: dict, nx: dict, secrets: tuple) -> dict:
    """Why it sits where it does: the dollars times the payer's recovery rate for its pattern, with the basis (the owner's
    rule 4), and the chance the Worklist names (desk.js: low at or below LOW_CHANCE, high at or above HIGH_CHANCE)."""
    rate = f.get("recovery_rate")
    low, high = page_number("desk.js", "LOW_CHANCE"), page_number("desk.js", "HIGH_CHANCE")
    words = None
    if rate is not None and low is not None and high is not None:
        words = "low chance" if rate <= low else ("high chance" if rate >= high else None)
    rec = nx.get("recovery") if isinstance(nx.get("recovery"), dict) else {}
    return {"likely_worth": _dollars(f.get("expected_value_cents")) if f.get("expected_value_cents") is not None else None,
            "of_dollars": _worth(f.get("shortfall_cents")), "chance": rate, "chance_words": words,
            "basis": _said(f.get("recovery_basis"), secrets),
            "history_of_the_pattern": {k: rec.get(k) for k in ("n", "paid", "lost", "rate")} if rec else None,
            "ranked_dollars": _dollars(nx.get("ranked_cents")) if nx.get("ranked_cents") is not None else None,
            "how_ranked": "The lists rank by likely worth: the dollars times the payer's recovery rate for the pattern, then the deadline."}


def _buttons(keys: Any, nx: Optional[dict] = None) -> list:
    """The next step's buttons in the panel's words (features.js XP_BUTTON), never a fax the page would not offer
    (XP_NO_FAX: appeal_ok false for a line paid, credited, reprocessed or waiting)."""
    keys = [k for k in (keys or []) if isinstance(k, str)]
    nofax = page_words("features.js", "XP_NO_FAX")
    if nx and nx.get("appeal_ok") is False and nx.get("appeal_block") in (nofax if isinstance(nofax, list) else []):
        keys = [k for k in keys if k != "fax_payer"]
    return [_label("features.js", "XP_BUTTON", k) for k in keys]


def _story(f: dict, x: dict, secrets: tuple) -> dict:
    """The verdict and the next step as the panel shows them. A status a person set since the newest analysis decides
    what the panel says (features.js xpEffective, XP_BY_STATUS) until the next analysis works the item out again."""
    from .insights import STATUS_LABELS
    from .states import LABELS
    ex = x.get("explain") if isinstance(x.get("explain"), dict) else None
    if not ex:
        return {"verdict": None, "next_step": None,
                "story_words": _said(x.get("explain_error"), secrets) or "What to do could not be worked out just now."}
    v, nx, st = ex.get("verdict") or {}, ex.get("next_step") or {}, ex.get("state") or {}
    told = v.get("state") or st.get("work_state")
    ws = f.get("work_state")
    by_status = page_words("features.js", "XP_BY_STATUS")
    if f.get("state_by_status") and ws and ws != told and ws in by_status and not st.get("by_person"):
        action, buttons = (by_status[ws] + [None, None])[:2]
        who = f.get("worked_by") if (f.get("worked_by") and f.get("worked_to") == f.get("status")) else "a person"
        when = _when(_day_of(f.get("status_changed_at"))) if _day_of(f.get("status_changed_at")) else ""
        return {"verdict": {"state": ws, "label": LABELS.get(ws, ws),
                            "headline": f"{STATUS_LABELS.get(f.get('status') or '', f.get('status'))} by {who}" + (f" {when}" if when else "") + ".",
                            "from": "a person's status set since the last analysis; the next analysis works the item out again"},
                "next_step": {"route": "status", "headline": action, "buttons": _buttons(buttons)}}
    said, todo = _told(v, "sentence", secrets), _told(nx, "action", secrets)
    verdict = {"state": v.get("state"), "label": v.get("label"), "strength": v.get("strength"),
               "strength_words": _label("features.js", "XP_STRENGTH", v.get("strength")) if v.get("strength") else None,
               "rule": _said(v.get("rule"), secrets, 120), "headline": _said(said[0], secrets), "more": _said(said[1], secrets)}
    step = {"route": nx.get("route"), "who": _said(nx.get("who"), secrets, 120), "headline": _said(todo[0], secrets),
            "more": _said(todo[1], secrets), "steps": [w for w in (_said(s, secrets) for s in (nx.get("steps") or [])[:STEPS]) if w],
            "needs": [w for w in (_said(n, secrets, 200) for n in (nx.get("needs") or [])[:8]) if w],
            "buttons": _buttons(nx.get("buttons"), nx),
            "expected_dollars": _worth(nx.get("expected_cents")), "expected_basis": _said(nx.get("expected_basis"), secrets, 300),
            "appeal_ok": nx.get("appeal_ok"), "appeal_block": nx.get("appeal_block"), "payer_rule": nx.get("payer_rule"),
            "days_left": _from_today(nx.get("deadline")), "deadline_basis": _said(nx.get("basis"), secrets, 300),
            "also_open_on_this_visit": len(nx.get("siblings") or []), "pattern": nx.get("pattern")}
    return {"verdict": verdict, "next_step": step}


def _codes(page: dict, f: dict, secrets: tuple) -> dict:
    """The payer's reason and remark codes in the app's words: the item's own, then the claim's adjustments and remarks
    on its line or on the whole claim."""
    from .codes import CARC, RARC, rarc_text
    own_line = f.get("line_key")
    adj = [a for a in page.get("adjustments") or [] if not own_line or a.get("line_key") in (own_line, None) or a.get("level") == "claim"]
    rem = [r for r in page.get("remarks") or [] if not own_line or r.get("line_key") in (own_line, None) or r.get("level") == "claim"]
    out = {"reason": f.get("carc"), "reason_words": f.get("carc_text") or CARC.get(str(f.get("carc") or ""), "") or None,
           "remark": f.get("rarc"), "remark_words": f.get("rarc_text") or rarc_text(f.get("rarc")) or None,
           "adjustments": [{"code": f"{a.get('group_code')}-{a.get('reason_code')}" if a.get("group_code") else a.get("reason_code"),
                            "words": a.get("text") or CARC.get(str(a.get("reason_code") or ""), "") or None, "dollars": _dollars(a.get("amount_cents")),
                            "level": a.get("level")} for a in adj[:12]],
           "remarks": [{"code": r.get("code"), "words": r.get("text") or RARC.get(str(r.get("code") or ""), "") or None,
                        "level": r.get("level")} for r in rem[:12]]}
    if len(adj) > 12 or len(rem) > 12:
        out["left_out"] = max(0, len(adj) - 12) + max(0, len(rem) - 12)
    return out


def _history(page: dict, fid: str, secrets: tuple) -> dict:
    """What people did (the item's history: kinds, statuses, who and days ago, never a note) and what the analyses
    changed (the decision log, api_ops.finding_decisions: rule, version, before and after), newest first."""
    from .insights import STATUS_LABELS
    people, left = _newest(page.get("events") or [])
    out: dict = {"people": [dict({"kind": e.get("kind"), "from": STATUS_LABELS.get(e.get("from_status") or "", e.get("from_status")),
                                  "to": STATUS_LABELS.get(e.get("to_status") or "", e.get("to_status")),
                                  "dollars": _dollars(e.get("amount_cents")) if e.get("amount_cents") else None,
                                  "by": e.get("by") or None, "days_ago": _ago(e.get("at"))}, **_event_what(e)) for e in people]}
    if left:
        out["people_left_out"] = left
    try:
        from . import api_ops
        dec = api_ops.finding_decisions(fid, "ask")
    except HTTPException as exc:        # the store out of reach just now: the people's history still goes, said in the log
        from . import runlog
        runlog.caught(exc, "ask_items.history", level="warning")
        dec = {"items": []}
    rows, left = _newest((dec or {}).get("items") or [])
    out["automatic"] = [{"kind": d.get("kind"), "rule": _said(d.get("rule"), secrets, 120), "rule_version": d.get("rule_version"),
                         "days_ago": _ago(d.get("at")), "change": _change(d.get("change"), secrets)} for d in rows]
    if left:
        out["automatic_left_out"] = left
    return out


def _event_what(e: dict) -> dict:
    """A history line's words where the panel gives it some (features.js eventWhat: EVENT_WORDS, a change undone, an
    Undo); a plain status change is its from and to."""
    from .insights import STATUS_LABELS
    to = STATUS_LABELS.get(e.get("to_status") or "", e.get("to_status"))
    if e.get("kind") == "undone":
        return {"what": f"Marked {to}, then undone"}
    if e.get("kind") == "undo":
        return {"what": f"Undone: back to {to}"}
    word = page_words("features.js", "EVENT_WORDS").get(str(e.get("kind") or ""))
    return {"what": word} if isinstance(word, str) else {}


_CHANGE_DATES = ("follow_up_on", "appeal_deadline", "legal_deadline", "recovered_date", "ema_outcome_on")


def _change(change: Any, secrets: tuple) -> dict:
    """A decision's {field: [before, after]} as the model may read it: dates as days from today, cents as dollars."""
    out: dict = {}
    for k, pair in (change.items() if isinstance(change, dict) else []):
        k = str(k)
        vals = pair if isinstance(pair, list) else [pair]
        if k in _CHANGE_DATES:
            out[k[:-3] + "_days" if k.endswith("_on") else k + "_days"] = [_from_today(v) if v else None for v in vals]
        elif k.endswith("_cents"):
            out[k[:-6] + "_dollars"] = [_dollars(v) if isinstance(v, (int, float)) else None for v in vals]
        elif k in ("finding_id", "folded_into"):
            out[k] = [v if isinstance(v, str) and FID.fullmatch(v) else None for v in vals]
        else:
            out[k] = [v if (v is None or isinstance(v, (bool, int, float))) else _said(v, secrets, 120) for v in vals]
    return out


def _faxes(page: dict, f: dict, secrets: tuple) -> dict:
    """The item's faxes as its panel lists them: to or from the payer, what it was, its level and state, pages, days
    since, and an incoming letter's kind and the payer's decision only (never its summary, number or the patient)."""
    rows, left = _newest(page.get("faxes") or [])
    out = {"faxes": [{"direction": "from the payer" if x.get("direction") == "in" else "to the payer",
                      "what": _label("faxes.js", "FAX_DOC" if x.get("direction") == "in" else "FAX_PURPOSE", x.get("purpose")),
                      "level": x.get("level"), "status": x.get("status") if x.get("direction") != "in" else None,
                      "pages": x.get("pages"), "error": _said(x.get("error"), secrets, 120) if x.get("error") else None,
                      "decision": _label("faxes.js", "FAX_DECISION", x.get("decision"), None),
                      "days_ago": _ago(x.get("created_at"))} for x in rows],
           "first_fax_went_days_ago": _ago(f.get("faxed_at")) if f.get("faxed_at") else None}
    if left:
        out["left_out"] = left
    return out


def _route(card: Any, secrets: tuple) -> Optional[dict]:
    """The route card without its filled fields (the patient, the member number, the payer's claim number, the dates of
    service): the request, the payer's channels easiest first, the ones it refuses, the time limit and the sources."""
    if not isinstance(card, dict):
        return None

    def channel(c: dict, full: bool) -> dict:
        out = {"rank": c.get("rank"), "channel": c.get("channel"), "name": c.get("name"), "where": c.get("where") or None,
               "minutes": c.get("minutes"), "verified": c.get("verified")}
        if full:
            act = c.get("action") or {}
            out.update(form=c.get("form") or None, notes=c.get("notes") or None, unverified_why=c.get("unverified_why") or None,
                       button=act.get("label") or None, attachments=[a.get("label") for a in c.get("attachments") or []],
                       sources=[{k: s.get(k) for k in ("title", "publisher", "date", "url")} for s in (c.get("sources") or [])[:3]])
            if isinstance(c.get("fax"), dict):
                fx = c["fax"]
                out["fax"] = {k: fx.get(k) for k in ("published", "on_file", "confirmed", "sendable", "by_hand")}
                out["fax"]["words"] = fx.get("words") or None
        return out
    best = card.get("best") if isinstance(card.get("best"), dict) else None
    return {"request": card.get("request"), "request_label": card.get("request_label"),
            "why_this_request": _said(card.get("request_why"), secrets, 300), "payer": card.get("payer") or card.get("payer_group"),
            "variant_why": _said(card.get("variant_why"), secrets, 300), "scope": card.get("scope"), "time_limit": card.get("time_limit"),
            "confidence": card.get("confidence"), "days_left": _from_today(card.get("deadline")),
            "deadline_note": _said(card.get("deadline_note"), secrets, 400),
            "best": channel(best, True) if best else None, "others": [channel(c, False) for c in (card.get("others") or [])[:6]],
            "others_left_out": max(0, len(card.get("others") or []) - 6),
            "not_accepted": [{"name": c.get("name"), "notes": c.get("notes") or None} for c in (card.get("not_accepted") or [])[:6]],
            "no_checked_route": _said(card.get("fallback"), secrets, 300), "checked": card.get("checked")}


def why_blocks(blocks: Any, secrets: tuple = ()) -> list:
    """rarely_paid.why's blocks as the drawer shows them, without their evidence rows: the run's counts of the code's
    lines the payer answered and paid, the published rule, what the note or claim must show, its condition and sources."""
    from .rarely_paid import VERDICT_WORDS
    out = []
    for b in blocks if isinstance(blocks, list) else []:
        if not isinstance(b, dict):
            continue
        ev = b.get("evidence") if isinstance(b.get("evidence"), dict) else {}
        out.append({"code": b.get("code"), "payer": b.get("payer_group"), "title": b.get("title"), "verdict": b.get("verdict"),
                    "verdict_label": VERDICT_WORDS.get(b.get("verdict") or "") or None, "verdict_words": _said(b.get("verdict_text"), secrets),
                    "rule": b.get("rule"), "what_to_show": b.get("what_to_show"), "condition": _said(b.get("condition"), secrets),
                    "period": b.get("period"), "researched": b.get("researched"), "match": b.get("match"),
                    "sources": [{k: s.get(k) for k in ("title", "publisher", "date", "url")} for s in (b.get("sources") or [])[:3]],
                    "answered_lines": ev.get("answered"), "paid_lines": ev.get("paid"), "widened_to_the_companys_plans": ev.get("widened"),
                    "counts_days_ago": _ago(b.get("as_of")) if b.get("as_of") else None,
                    "on_the_owners_table": b.get("in_table"), "decision": b.get("decision"), "decided_by": b.get("decided_by") or None,
                    "decided_days_ago": _ago(b.get("decided_at")) if b.get("decided_at") else None})
    return out


def _ema(f: dict, block: Any, secrets: tuple) -> dict:
    """What EMA's reports hold on the item: its status, balance, outcome and write-off, and the claim's lines, payments,
    write-offs and A/R rows as kinds, amounts and days ago (never a check number, a claim number or a note)."""
    out: dict = {"status": _said(f.get("ema_status"), secrets, 120), "as_of_days_ago": _ago(f.get("ema_as_of")),
                 "balance": _dollars(f.get("ema_balance_cents")) if f.get("ema_balance_cents") is not None else None,
                 "worked_days_ago": _ago(f.get("ema_worked_on")), "worked_how": _said(f.get("ema_worked_how"), secrets, 120),
                 "outcome": _label("features.js", "XP_OUTCOME", f.get("ema_outcome")) if f.get("ema_outcome") else None,
                 "outcome_days_ago": _ago(f.get("ema_outcome_on")),
                 "written_off": _dollars(f.get("written_off_cents")) if f.get("written_off_cents") else None,
                 "written_off_days_ago": _ago(f.get("written_off_on")), "written_off_kind": _said(f.get("written_off_kind"), secrets, 120),
                 "written_off_by": _said(f.get("written_off_source"), secrets, 120), "written_off_when": _said(f.get("written_off_when"), secrets, 160)}
    b = block if isinstance(block, dict) else {}
    lines = []
    for ln in (b.get("lines") or [])[:MAX_ROWS]:
        pays, more = _newest(sorted(ln.get("payments") or [], key=lambda p: str(p.get("posted") or ""), reverse=True), 6)
        lines.append({"code": ln.get("code"), "charges": _dollars(ln.get("charges_cents")), "insurer_paid": _dollars(ln.get("ins_paid_cents")),
                      "insurer_paid_with_no_835": _dollars(ln.get("ins_paid_no835_cents")), "contractual": _dollars(ln.get("contractual_cents")),
                      "written_off": _dollars(ln.get("noncontractual_cents")), "balance": _dollars(ln.get("balance_cents")),
                      "status": _said(ln.get("status"), secrets, 80), "action": _said(ln.get("action"), secrets, 80),
                      "payments": [{"dollars": _dollars(p.get("cents")), "days_ago": _ago(p.get("posted")), "remittance": p.get("remittance"),
                                    "payer": _said(p.get("payer"), secrets, 80)} for p in pays], **({"payments_left_out": more} if more else {})})
    writeoffs, wo_left = _newest(sorted(b.get("writeoffs") or [], key=lambda w: str(w.get("last_posted") or ""), reverse=True))
    ar, ar_left = _newest(b.get("ar") or [])
    posts, post_left = _newest(b.get("postings") or [], 15)
    out["lines"] = lines
    out["write_offs"] = [{"code": f"{w.get('group')}-{w.get('reason')}" if w.get("group") else w.get("reason"), "class": w.get("reason_class"),
                          "contractual": _dollars(w.get("contractual_cents")), "written_off": _dollars(w.get("noncontractual_cents")),
                          "payer": _said(w.get("payer"), secrets, 80), "first_posted_days_ago": _ago(w.get("first_posted")),
                          "last_posted_days_ago": _ago(w.get("last_posted"))} for w in writeoffs]
    out["ar_rows"] = [{"code": a.get("code"), "balance": _dollars(a.get("balance_cents")), "denied": _dollars(a.get("denial_cents")),
                       "status": _said(a.get("status"), secrets, 80), "status_class": a.get("status_class"), "has_note": bool(a.get("has_note")),
                       "worked_how": _said(a.get("worked_how"), secrets, 80), "worked_days_ago": _ago(a.get("worked_on")),
                       "first_seen_days_ago": _ago(a.get("first_seen"))} for a in ar]
    out["postings"] = [{"kind": _said(p.get("kind"), secrets, 60), "code": p.get("cpt"), "days_ago": _ago(p.get("posted")),
                        "insurer_paid": _dollars(p.get("ins_paid")), "patient_paid": _dollars(p.get("pat_paid")),
                        "contractual": _dollars(p.get("contractual")), "written_off": _dollars(p.get("noncontractual")),
                        "reason": (f"{p.get('grp')}-{p.get('code')}" if p.get("grp") and p.get("code") else p.get("code"))} for p in posts]
    left = {k: n for k, n in (("write_offs", wo_left), ("ar_rows", ar_left), ("postings", post_left)) if n}
    if left:
        out["left_out"] = left
    if b.get("postings_note"):
        out["postings_note"] = b["postings_note"]
    out = {k: v for k, v in out.items() if v not in (None, [], {})}
    return out or {"words": "EMA's reports on file show nothing for this claim."}


def _report(page: dict, f: dict) -> Optional[dict]:
    """"Already worked or paid?": the report in force (mistakes.for_panel: its choice, who and days ago, the follow-up),
    never its note; whether the item can be reported; the hint of a similar item a person reported."""
    rep = page.get("report") if isinstance(page.get("report"), dict) else None
    sim = f.get("similar_report") if isinstance(f.get("similar_report"), dict) else None
    out = {"report_in_force": {"choice": rep.get("label"), "reason": rep.get("reason"), "by": rep.get("who") or None,
                               "days_ago": _ago(rep.get("at")), "follow_up_in_days": _from_today(rep.get("follow_up_on")),
                               "source": rep.get("source")} if rep else None,
           "can_be_reported": bool(page.get("reportable")),
           "similar_item_reported": {"choice": sim.get("label"), "days_ago": _ago(sim.get("on"))} if sim else None}
    return out if (rep or sim or out["can_be_reported"]) else None


def _archived(fid: str, page: dict) -> dict:
    """An item the archive took (an older, settled claim): said so, with why it left and when, from its history."""
    from .insights import SIGNAL_LABELS, STATUS_LABELS
    from .states import LABELS
    f = page.get("finding") if isinstance(page.get("finding"), dict) else {}
    secrets = _secrets(f.get("patient_control_number"), page.get("bill"), page.get("file"))
    left = next((e for e in reversed(page.get("events") or []) if isinstance(e, dict) and e.get("kind") == "archived"), {})
    said = SIGNAL_LABELS.get(f.get("signal") or "")
    return {"id": fid, "archived": True, "type": f.get("signal"), "what_happened": said[0] if said else None,
            "category": f.get("category"), "payer": f.get("payer_group"), "code": f.get("procedure_code"),
            "dollars": _worth(f.get("shortfall_cents")), "state": f.get("work_state"), "state_label": LABELS.get(f.get("work_state") or ""),
            "status_label": STATUS_LABELS.get(f.get("status") or "", f.get("status")),
            "why_it_left": _said(left.get("note"), secrets), "archived_days_ago": _ago(page.get("archived_at")),
            "words": "The archive took this item: an older claim, settled or past every window. Find a claim still opens it, and "
                     "reopening brings it back with the next analysis."}


def item_answer(fid: str, part: str = "all") -> dict:
    """One item as its panel shows it (see the module's words), cut to one part when asked."""
    a = _api()
    try:
        page = a.finding_page(fid, story=1, _="ask")
    except a.Refused as exc:
        from . import runlog
        runlog.caught(exc, "ask_items.item", level="warning")
        heir = str((exc.extra or {}).get("heir") or "")
        raise ToolError(f"This item has a new number since: {heir}. Ask about that one." if FID.fullmatch(heir)
                        else "No item has that id on this site.") from None
    except HTTPException as exc:
        if exc.status_code != 404:          # the store out of reach, a store being written: the page's own words
            raise ToolError(_refused(exc)) from None
        from . import runlog
        runlog.caught(exc, "ask_items.item", level="warning")
        raise ToolError("No item has that id on this site.") from None
    if page.get("archived"):
        return _archived(fid, page)
    f = page.get("finding") or {}
    claim, remit = page.get("claim") or {}, page.get("remit") or {}
    ema_block = page.get("ema_block") if isinstance(page.get("ema_block"), dict) else {}
    secrets = _secrets(f.get("patient_control_number"), page.get("bill"), claim.get("patient_control_number"),
                       claim.get("payer_claim_control_number"), claim.get("trace_number"), remit.get("trace_number"),
                       remit.get("source_name"), [h.get("trace_number") for h in page.get("history") or []],
                       [h.get("source_name") for h in page.get("ema") or []], [ln.get("line_control_number") for ln in page.get("lines") or []],
                       f.get("ema_link"), ema_block.get("links") or [], [r.get("claim_id") for r in ema_block.get("ar") or []]) + _typed(f, page)
    out = _base(f, secrets)
    nx = ((page.get("explain") or {}).get("next_step") or {}) if isinstance(page.get("explain"), dict) else {}
    want = (lambda p: part in ("all", p))
    told = _story(f, page, secrets)
    if (told.get("next_step") or {}).get("route") != "status" and nx.get("action") and f.get("work_state") != "expired":
        # the page's own words, worked out just now, never a second wording of them. An item whose status a person set since the newest
        # analysis keeps the lists' words until the next one, and an expired one says that it expired, or the window to check first
        from .story import list_line
        out["what_to_do"] = _said(list_line(f, nx), secrets, STEP_CAP)
    if want("next_step"):
        out.update(told)
        rep = _report(page, f)
        if rep:
            out["already_worked_or_paid"] = rep
    if want("why_ranked"):
        out["why_ranked"] = _ranked(f, nx, secrets)
    if want("codes"):
        out["reason_codes"] = _codes(page, f, secrets)
    if want("history"):
        out["history"] = _history(page, fid, secrets)
    if want("faxes"):
        out["faxes"] = _faxes(page, f, secrets)
    if want("route"):
        out["route"] = _route(page.get("route_card"), secrets) or {
            "words": _said(page.get("route_card_error"), secrets) or "No payer step: this item's work goes to no payer (or no route was worked out)."}
    if want("why_unpaid"):
        out["why_unpaid"] = why_blocks((page.get("explain") or {}).get("why_unpaid") if isinstance(page.get("explain"), dict) else [], secrets)
    if want("ema"):
        out["ema"] = _ema(f, ema_block, secrets) if not page.get("ema_block_error") else {"words": _said(page.get("ema_block_error"), secrets)}
    return out


def tool_item(args: dict, ctx: dict) -> dict:
    fid = str(args.get("id") or "").strip().lower()
    code = args.get("code")
    part = str(args.get("part") or "all")
    if part not in PARTS:
        raise ToolError("Ask for part all, next_step, why_ranked, codes, history, faxes, route, why_unpaid or ema.")
    if not fid and code in (None, ""):
        raise ToolError("Give an item's id (24 letters and digits), or a reason or remark code such as CO-197 or N386.")
    if not fid:
        return code_meaning(code)
    if not FID.fullmatch(fid):
        raise ToolError("An item id is 24 letters and digits, as list_items gives it.")
    _need_analysis()
    out = item_answer(fid, part)
    if code not in (None, ""):
        out["code_meaning"] = code_meaning(code)
    return out


# ------------------------------------------------------------------------------------------------------ a payer's rules
def _research(payer: str) -> tuple[Optional[str], Optional[str], dict]:
    """(the research's payer group, the words for a plan it did not cover, the Faxes page's row of the payer)."""
    from . import routes
    row = next((p for p in (_api().fax_payers("ask").get("payers") or []) if p.get("payer_group") == payer), {})
    group, not_covered = routes.research_group({"payer_group": payer, "payer_kind": row.get("payer_kind") or ""})
    return group, not_covered, row


def _numbers(row: dict) -> dict:
    """The Faxes page's row of one payer: its confirmed fax numbers with who confirmed each and how many days ago, or why
    its appeals are faxed by hand or not at all, and the phone and website its remittances give."""
    nums = {}
    for purpose, n in (row.get("numbers") or {}).items():
        if isinstance(n, dict):
            nums[purpose] = {"number": n.get("number"), "saved_by": n.get("by") or None, "saved_days_ago": _ago(n.get("at")),
                             "confirmed": n.get("confirmed"), "replaced": n.get("previous") or None,
                             "changed_days_ago": _ago(n.get("changed_at")) if n.get("changed_at") else None}
    return {"open_appeals": row.get("n") or 0, "open_appeals_dollars": _dollars(row.get("cents")), "fax_numbers": nums,
            "by_hand": row.get("by_hand"), "no_fax": row.get("no_fax"), "phone": row.get("phone"), "website": row.get("url"),
            "numbers_words": "Faxes go only to a number a person saved and confirmed on the Faxes page."}


def _routes_view(args: dict) -> dict:
    from . import routes
    payer = _text(args.get("payer"), 120)
    if not payer:
        raise ToolError("Name the payer group, spelled as group(by='payer') gives it (e.g. Humana).")
    t = routes.table()
    request = str(args.get("request") or "")
    if request and request not in t["requests"]:
        raise ToolError("Ask for one of these requests: " + ", ".join(t["requests"]) + ".")
    group, not_covered, row = _research(payer)
    out: dict = {"payer": payer, "checked": t["checked"],
                 "confirmed_numbers": _numbers(row) if row else {"words": "No appeal is open for this payer and no fax number is "
                                                                          "saved for it on the Faxes page."}}
    if not group:
        out["words"] = ((not_covered + " ") if not_covered else "") + routes.FALLBACK
        return out
    out["researched_as"] = (t["groups"].get(group) or {}).get("label") or group
    if not request:
        kinds = []
        for req, label in t["requests"].items():
            rows = routes._rows(group, req)
            if rows:
                first = next((c for c in rows[0]["channels"] if c["channel"] != "not_accepted"), {})
                kinds.append({"request": req, "label": label, "variants": len(rows), "easiest": first.get("name"),
                              "where": first.get("where") or None, "time_limit": rows[0].get("time_limit")})
        out["requests"] = kinds
        out["words"] = "Ask again with a request for its channels in full."
        return out
    rows = routes._rows(group, request)
    out["request"], out["request_label"] = request, t["requests"][request]
    if not rows:
        out["words"] = f"The checked routes hold no {t['requests'][request].lower()} for this payer."
        return out

    def channel(c: dict) -> dict:
        srcs = [dict(t["sources"][s], id=s) for s in c.get("sources") or [] if s in t["sources"]]
        return {"rank": c.get("rank"), "channel": c.get("channel"), "name": c.get("name"), "where": c.get("where") or None,
                "form": c.get("form") or None, "minutes": c.get("minutes"), "notes": c.get("notes") or None,
                "verified": c.get("verified"), "unverified_why": c.get("unverified_why") or None,
                "attachments": c.get("attachments") or [], "sources": [{k: s.get(k) for k in ("title", "publisher", "date", "url")} for s in srcs[:3]]}
    out["variants"] = [{"variant": r.get("variant"), "when": r.get("when") or None, "scope": r.get("scope"), "time_limit": r.get("time_limit"),
                        "time_limit_verified": r.get("time_limit_verified", True), "confidence": r.get("confidence"),
                        "channels": [channel(c) for c in r["channels"] if c["channel"] != "not_accepted"],
                        "not_accepted": [{"name": c.get("name"), "notes": c.get("notes") or None} for c in r["channels"]
                                         if c["channel"] == "not_accepted"]} for r in rows]
    return out


def _code_arg(raw: Any) -> str:
    code = _text(raw, 12).upper()
    if not re.fullmatch(r"[A-Z0-9]{4,6}", code):
        raise ToolError("A procedure code is letters and digits, e.g. 17110 or G2211.")
    return code


def _why_view(args: dict) -> dict:
    from . import rarely_paid
    payer = _text(args.get("payer"), 120)
    if not payer or args.get("code") in (None, ""):
        raise ToolError("Name the payer group and the code, e.g. Humana and 17110.")
    code = _code_arg(args.get("code"))
    a = _api()
    conn = a.db()
    try:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(findings)")}
        codes = " OR ".join(f"{c} = ?" for c in ("procedure_code", "billed_code", "original_procedure_code") if c in cols)
        if not codes:           # no items' table yet, or one that names no code: nothing to look the code up in
            raise ToolError(NOT_ANALYSED)
        stale = " AND COALESCE(stale, 0) = 0" if "stale" in cols else ""
        cur = conn.execute(f"""SELECT * FROM findings WHERE payer_group = ? AND ({codes}) AND status IN ('open', 'in_progress'){stale}
                               ORDER BY COALESCE(shortfall_cents, 0) DESC, finding_id LIMIT 1""",
                           [payer] + [code] * codes.count("?"))
        names = [d[0] for d in cur.description]
        r = cur.fetchone()
        f = dict(zip(names, r)) if r else None
        blocks = rarely_paid.why(conn, f) if f else []
    finally:
        conn.close()
    out: dict = {"payer": payer, "code": code}
    if f:
        out["read_on_item"] = f["finding_id"]
        out["blocks"] = why_blocks(blocks, _secrets(f.get("patient_control_number")))
        if not blocks:
            out["words"] = (f"Neither a published rule of {payer} for {code} is on file nor did the analysis find {payer} rarely "
                            f"pays it: work the items as their reasons say.")
        return out
    e = rarely_paid.entry_for(payer, code)
    if e:
        out["researched_rule"] = {"verdict": e.get("verdict"), "verdict_label": rarely_paid.VERDICT_WORDS.get(e.get("verdict") or ""),
                                  "rule": e.get("rule"), "what_to_show": e.get("what_to_show"),
                                  "period": rarely_paid.period_words(e.get("period")) or None, "match": e.get("match"),
                                  "researched": e.get("researched"),
                                  "sources": [{k: s.get(k) for k in ("title", "publisher", "date", "url")} for s in (e.get("sources") or [])[:3]]}
        out["words"] = "No open item of this payer and code: the published rule on file, with no counts (an item's panel has them)."
    else:
        out["words"] = f"No open item of {payer} and {code}, and no published rule of {payer} for {code} on file."
    return out


def _lessons_view(args: dict) -> dict:
    """What the note reviews found missing, by code, as GET /api/lessons gives it with the owner's password: the
    clinicians named for everyone signed in, since Ask is not locked to the owner (the owner's decision of 7 Dec 2026),
    though the route itself keeps them behind the password."""
    from . import lessons
    code = _text(args.get("code"), 12).upper() if args.get("code") not in (None, "") else ""
    conn = _api().db()
    try:
        got = lessons.summarize(conn, with_providers=True)
    finally:
        conn.close()
    groups = [g for g in got.get("codes") or [] if not code or str(g.get("code") or "").upper() == code]
    shown, left = _newest(groups, 15)
    out = {"notes_fell_short": got.get("n") or 0, "dollars": _dollars(got.get("cents")),
           "could_not_be_appealed_at_all": got.get("lost_n") or 0, "could_not_be_appealed_dollars": _dollars(got.get("lost_cents")),
           "codes": [{"code": g.get("code"), "label": g.get("label"), "notes_fell_short": g.get("n"), "dollars": _dollars(g.get("cents")),
                      "not_appealable": g.get("lost_n"), "not_appealable_dollars": _dollars(g.get("lost_cents")),
                      "payers": [{"payer": p.get("payer_group"), "notes": p.get("n")} for p in (g.get("payers") or [])[:8]],
                      **({"clinicians": [{"name": p.get("name"), "notes": p.get("n")} for p in (g.get("providers") or [])[:8]]}
                         if g.get("providers") else {}),
                      "missing": [w for w in (_said(x, (), 240) for x in (g.get("gaps") or [])[:8]) if w],
                      "document_next_time": [w for w in (_said(x, (), 240) for x in (g.get("tips") or [])[:8]) if w],
                      "elements": [{"field": e.get("field"), "what": e.get("what")} for e in g.get("elements") or []],
                      "newest_days_ago": _ago(g.get("last"))} for g in shown]}
    if left:
        out["codes_left_out"] = left
    if code and not groups:
        out["words"] = f"No note review fell short for {code}."
    return out


def _faxes_view() -> dict:
    """The Faxes page as counts (api.faxes_list and api.fax_payers): what went out by state, kind and payer; what came in
    by kind and decision and how many wait for a person to match; the follow-ups due; payers with appeals and no number."""
    a = _api()
    fx, pp = a.faxes_list("ask"), a.fax_payers("ask")
    sent, got, due = fx.get("sent") or [], fx.get("received") or [], fx.get("due") or []

    def count(rows: list, key) -> list:
        tally: dict = {}
        for r in rows:
            k = key(r)
            t = tally.setdefault(k, {"n": 0, "pages": 0, "cents": 0})
            t["n"] += 1
            t["pages"] += int(r.get("pages") or 0)
            t["cents"] += int(r.get("shortfall_cents") or 0)
        return sorted(tally.items(), key=lambda kv: (-kv[1]["n"], str(kv[0])))
    pushes = [d for d in due if d.get("action") != "person" and not d.get("hold")]
    people = [d for d in due if d.get("action") == "person" or d.get("hold")]
    no_number = [p for p in pp.get("payers") or [] if (p.get("n") or 0) > 0 and not p.get("by_hand") and not p.get("no_fax")
                 and not (p.get("numbers") or {}).get("appeal")]
    return {"line_set_up": bool(fx.get("configured")), "sends_from_this_site": bool(fx.get("sends")),
            "not_here": fx.get("not_here"), "practice_details_missing": len(fx.get("practice_missing") or []),
            "reading_incoming_faxes": bool(fx.get("review")),
            "sent": {"n": len(sent), "today": sum(1 for s in sent if _ago(s.get("created_at")) == 0),
                     "last_7_days": sum(1 for s in sent if _within(s.get("created_at"), 7)),
                     "by_state": [{"state": k, "n": v["n"], "pages": v["pages"]} for k, v in count(sent, lambda s: s.get("status"))],
                     "by_kind": [{"what": _label("faxes.js", "FAX_PURPOSE", k), "n": v["n"]} for k, v in count(sent, lambda s: s.get("purpose"))],
                     "by_payer": [{"payer": k, "n": v["n"], "pages": v["pages"]} for k, v in count(sent, lambda s: s.get("payer_group"))][:MAX_LIST],
                     "payers_left_out": max(0, len({s.get("payer_group") for s in sent}) - MAX_LIST),
                     "failed_by_error": [{"error": _said(k, (), 160), "n": v["n"]}
                                         for k, v in count([s for s in sent if s.get("status") == "failed"], lambda s: s.get("error") or "")]},
            "came_in": {"n": len(got), "need_a_person_to_match": sum(1 for g in got if not g.get("finding_id")),
                        "by_kind_and_decision": [{"what": _label("faxes.js", "FAX_DOC", k[0]),
                                                  "decision": _label("faxes.js", "FAX_DECISION", k[1], None), "n": v["n"]}
                                                 for k, v in count(got, lambda g: (g.get("purpose"), g.get("decision")))]},
            "follow_ups_due": {"n": len(pushes), "dollars": _dollars(sum(int(d.get("shortfall_cents") or 0) for d in pushes)),
                               "by_action": [{"action": k, "words": _follow_up_words(k), "n": v["n"], "dollars": _dollars(v["cents"])}
                                             for k, v in count(pushes, lambda d: d.get("action"))],
                               "by_payer": [{"payer": k, "n": v["n"], "dollars": _dollars(v["cents"])}
                                            for k, v in count(pushes, lambda d: d.get("payer_group"))][:MAX_LIST],
                               "payers_left_out": max(0, len({d.get("payer_group") for d in pushes}) - MAX_LIST)},
            "for_a_person": {"n": len(people), "dollars": _dollars(sum(int(d.get("shortfall_cents") or 0) for d in people))},
            "payers_with_appeals_and_no_fax_number": [{"payer": p.get("payer_group"), "open_appeals": p.get("n"), "dollars": _dollars(p.get("cents"))}
                                                      for p in no_number][:MAX_LIST],
            "payers_with_no_fax_number_left_out": max(0, len(no_number) - MAX_LIST)}


def _within(moment: Any, days: int) -> bool:
    """Whether a moment fell on one of the last `days` days, today included."""
    n = _ago(moment)
    return n is not None and 0 <= n < days


def _follow_up_words(action: Any) -> Optional[str]:
    from .fax import PURPOSE_WORDS
    return PURPOSE_WORDS.get(str(action or ""))


def tool_payer_rules(args: dict, ctx: dict) -> dict:
    view = str(args.get("view") or "route")
    if view not in VIEWS:
        raise ToolError("Ask for view route, why_unpaid, lessons or faxes.")
    _given(args, view, VIEW_TAKES)
    _need_analysis()
    if view == "route":
        return _routes_view(args)
    if view == "why_unpaid":
        return _why_view(args)
    if view == "lessons":
        return _lessons_view(args)
    return _faxes_view()


# ------------------------------------------------------------------------------------------------------ the clinicians
def _payer_word(kind: Any) -> Any:
    return _label("providers.js", "PAYER_LABEL", kind)


def _overview_row(p: dict) -> dict:
    """One clinician's row of the Providers tab (activity.overview), dollars from cents."""
    down = p.get("downcoded") or {}
    per = p.get("per_day") or {}
    return {
        "id": p.get("provider_id"), "name": p.get("name"), "role": p.get("role"), "tier": p.get("tier"), "kind": p.get("kind"),
        "clinic_days": p.get("clinic_days"), "days_any": p.get("days_any"), "days_per_week": p.get("days_per_week"),
        "patients": p.get("patients"), "patients_per_week": p.get("patients_per_week"),
        "per_clinic_day": {k: per.get(k) for k in ("median", "p25", "p75", "mean", "max")},
        "by_state": [{"state": x.get("place"), "clinic_days": x.get("clinic_days"), "per_clinic_day": x.get("per_day"), "mean": x.get("mean")}
                     for x in p.get("places") or []],
        "clinic_days_no_state": p.get("clinic_days_no_state"),
        "visits": p.get("visits"), "new_visits": p.get("new_visits"), "est_visits": p.get("est_visits"), "proc_only": p.get("proc_only"),
        "other_contacts": p.get("other_contacts"), "new_share": p.get("new_share"), "new_per_day": p.get("new_per_day"),
        "path_only": p.get("path_only"), "radiation": p.get("radiation"),
        "biopsy_patients": p.get("biopsy_patients"), "biopsy_lesions": p.get("biopsy_lesions"),
        "biopsied_per_100_patients": p.get("biopsied_per_100_patients"), "lesions_per_biopsied_patient": p.get("lesions_per_biopsied_patient"),
        "lesions_per_clinic_day": p.get("lesions_per_clinic_day"), "path_read_share": p.get("path_read_share"),
        "visit_levels": p.get("levels") or {}, "est_high_share": p.get("est_high_share"), "new_high_share": p.get("new_high_share"),
        "est_alone_high_share": p.get("est_alone_high_share"),
        "charges": _dollars(p.get("charge_cents")), "allowed": _dollars(p.get("allowed_cents")), "insurer_paid": _dollars(p.get("paid_cents")),
        "clinic_allowed": _dollars(p.get("clinic_allowed_cents")), "path_generated": _dollars(p.get("path_generated_cents")),
        "product_allowed": _dollars(p.get("product_allowed_cents")),
        "allowed_per_patient": _dollars(p.get("allowed_per_patient")) if p.get("allowed_per_patient") is not None else None,
        "path_generated_per_patient": _dollars(p.get("path_generated_per_patient")) if p.get("path_generated_per_patient") is not None else None,
        "allowed_per_clinic_day": _dollars(p.get("allowed_per_clinic_day")) if p.get("allowed_per_clinic_day") is not None else None,
        "allowed_share_of_charge": p.get("allowed_share_of_charge"),
        "families": [{"family": x.get("family"), "label": x.get("label"), "items": x.get("items"), "units": x.get("units"),
                      "allowed": _dollars(x.get("allowed_cents")), "charges": _dollars(x.get("charge_cents"))} for x in p.get("families") or []],
        "payers": {k: {"label": _payer_word(k), "encounters": v.get("encounters"), "allowed": _dollars(v.get("allowed_cents")),
                       "patients_seen": v.get("seen"), "biopsied": v.get("biopsied")} for k, v in (p.get("payers") or {}).items()},
        "medicare_share": p.get("medicare_share"), "biopsied_per_100_medicare": p.get("biopsied_per_100_medicare"),
        "biopsied_per_100_other": p.get("biopsied_per_100_other"),
        "panel": p.get("panel"), "panel_month": p.get("panel_month"), "kept_share": p.get("kept_share"),
        "kept_est_share": p.get("kept_est_share"), "kept_same_share": p.get("kept_same_share"),
        "new_back_365": p.get("new_back_365"), "new_back_90": p.get("new_back_90"), "return_visits_per_new": p.get("return_visits_per_new"),
        "cancer_per_100_biopsied": p.get("cancer_per_100_biopsied"),
        "downcoded": {"items": down.get("n", 0), "dollars": _dollars(down.get("cents"))},
        "downcoded_per_100_visits": p.get("downcoded_per_100_visits"),
    }


def _overview(args: dict) -> dict:
    from . import activity
    a, b = _months(args)
    pid = _who(args["who"]) if args.get("who") not in (None, "") else None
    out = _activity(activity.overview, a, b)
    rows = [p for p in out.get("providers") or [] if not pid or p.get("provider_id") == pid]
    if pid and not rows:
        raise ToolError("That clinician saw no patients in these months.")
    recall = out.get("recall") or {}
    cov = out.get("coverage") or {}
    shown = [_overview_row(p) for p in rows]
    return {"view": "overview", "from": out.get("from"), "to": out.get("to"), "weeks": out.get("weeks"),
            "providers": shown,
            "not_a_clinician": [{"name": p.get("name"), "patients": p.get("patients"), "allowed": _dollars(p.get("allowed_cents")),
                                 "insurer_paid": _dollars(p.get("paid_cents"))} for p in out.get("unassigned") or []] if not pid else None,
            "unassigned_share": out.get("unassigned_share"),
            "incomplete_months": [{"month": m.get("month"), "complete": m.get("complete")} for m in out.get("incomplete_months") or []],
            "clinic_day_min": out.get("clinic_day_min"),
            "recall": {"as_of_days_ago": _ago(recall.get("as_of")), "cancer_patients": recall.get("cancer_patients"),
                       "overdue_12": recall.get("overdue_12"), "overdue_18": recall.get("overdue_18"),
                       "by_provider": [{"name": r.get("name"), "tier": r.get("tier"), "cancer_patients": r.get("cancer_patients"),
                                        "overdue_12": r.get("overdue_12"), "overdue_18": r.get("overdue_18")}
                                       for r in recall.get("by_provider") or [] if not pid or r.get("provider_id") == pid]},
            "followed": out.get("followed"),
            "coverage": {k: cov.get(k) for k in ("first_month", "last_month", "last_complete_month")},
            "basis": COLLECTIONS, "places": PLACES, "words": _tab_words(shown)}


SERIES_KEYS = ("clinic_days", "patients", "per_day", "per_day_mean", "new_visits", "est_high_share", "est_alone_high_share",
               "new_high_share", "biopsied_per_100_patients")


def _trend(args: dict) -> dict:
    from . import activity
    by = str(args.get("by") or "quarter")
    if by not in ("quarter", "month"):
        raise ToolError("Trend by quarter or month.")
    metrics = page_words("providers.js", "PV_METRICS")
    metric = str(args.get("metric") or "")
    if metric and metric not in metrics:
        raise ToolError("A trend metric is one of: " + ", ".join(metrics) + ".")
    out = _activity(activity.trend, by)
    periods = list(out.get("periods") or [])
    keep = list(range(len(periods)))[::-1][:MAX_MONTHS]

    def point(s: Any) -> Any:
        if not isinstance(s, dict):
            return None
        p = {k: s.get(k) for k in SERIES_KEYS}
        p.update(allowed=_dollars(s.get("allowed_cents")), clinic_allowed=_dollars(s.get("clinic_allowed_cents")),
                 allowed_per_patient=_dollars(s.get("allowed_per_patient")) if s.get("allowed_per_patient") is not None else None)
        if metric:
            p = {"clinic_days": p.get("clinic_days"), metric: p.get(metric)}
        return p
    words = {k: {"label": v[0], "note": v[1] or None} for k, v in metrics.items() if isinstance(v, list) and v and (not metric or k == metric)}
    return {"view": "trend", "by": by, "metric": metric or None, "metric_words": words,
            "periods": [{"period": periods[i].get("period"), "complete": periods[i].get("complete"),
                         "unassigned_share": periods[i].get("unassigned_share")} for i in keep],
            "periods_left_out": max(0, len(periods) - len(keep)),
            "providers": [{"id": p.get("provider_id"), "name": p.get("name"), "tier": p.get("tier"), "patients": p.get("patients"),
                           "series": [point((p.get("series") or [None] * len(periods))[i]) for i in keep]} for p in out.get("providers") or []],
            "complete_share_needed": (out.get("coverage") or {}).get("complete_share"),
            "clinic_day_min": out.get("clinic_day_min"), "order": "newest period first", "basis": COLLECTIONS,
            "words": "The tab draws only the periods from the first to the last whose complete share reaches complete_share_needed."}


def _recent(args: dict) -> dict:
    from . import activity
    out = _activity(activity.recent)
    ema = out.get("ema") or {}
    rows = []
    for p in out.get("providers") or []:
        lag = p.get("lag") or {}
        rows.append({"name": p.get("provider"), "id": p.get("provider_id"), "role": p.get("role"), "tier": p.get("tier"),
                     "clinic_days": p.get("clinic_days"), "days_waiting": p.get("days_waiting"), "hold_days": p.get("hold_days"),
                     "patients_per_day": p.get("patients_per_day"), "insured_per_day": p.get("insured_per_day"),
                     "insured_share": p.get("insured_share"), "named_share": p.get("named_share"),
                     "charges_per_day": _dollars(p.get("charges_per_day_cents")) if p.get("charges_per_day_cents") is not None else None,
                     "new_per_day": p.get("new_per_day"), "est_high_share": p.get("est_high_share"), "lesions_per_day": p.get("lesions_per_day"),
                     "raw_patients_per_day": p.get("raw_patients_per_day"), "raw_days": p.get("raw_days"),
                     "visit_to_bill_days": {k: lag.get(k) for k in ("median", "p75", "p90", "bills", "basis", "at_least")},
                     "remit_days": p.get("remit_days"), "remit_patients_per_day": p.get("remit_patients_per_day"),
                     "ema_patients_per_day_same_days": p.get("ema_patients_per_day_same_days"), "remit_share": p.get("remit_share"),
                     "offices": [{"name": o.get("name"), "share": o.get("share")} for o in p.get("offices") or []]})
    return {"view": "recent", "counted_from_days_ago": _ago(out.get("counted_from")), "counted_to_days_ago": _ago(out.get("counted_to")),
            "exports": ema.get("exports"), "exports_with_bill_dates": ema.get("exports_with_bill_dates"),
            "newest_bill_days_ago": _ago(ema.get("last_bill_created")) if ema.get("last_bill_created") else None,
            "providers": rows, "clinic_day_min": out.get("clinic_day_min"),
            "words": "Recent weeks from EMA's charge exports (every visit, self-pay too). A day counts once an export pulled late "
                     "enough to hold its bills covers it; the days still waiting are counted apart."}


def _denials(args: dict) -> dict:
    from . import api_results
    resp = api_results.results_denials_clinicians("ask")
    got = json.loads(bytes(resp.body).decode("utf-8")) if hasattr(resp, "body") else (resp or {})
    rows = []
    for c in got.get("clinicians") or []:
        months, left = _newest(list(reversed(c.get("months") or [])), MAX_MONTHS)
        rows.append({"name": c.get("name") or None, "answered_lines": c.get("answered"), "denied_lines": c.get("denied"),
                     "line_rate": c.get("line_rate"), "billed": _dollars(c.get("billed_cents")), "denied": _dollars(c.get("denied_cents")),
                     "dollar_rate": c.get("dollar_rate"),
                     "months": [{"month": m.get("month"), "answered": m.get("answered"), "denied": m.get("denied"), "line_rate": m.get("line_rate")}
                                for m in months], **({"months_left_out": left} if left else {})})
    return {"view": "denials", "clinicians": rows,
            "words": ("Denied lines over the lines the payers answered, and denied dollars over billed dollars, by clinician and "
                      "month of service, as the Results tab works them out at each analysis.") if rows else
                     "The Results figures are worked out by the next analysis run."}


def tool_providers(args: dict, ctx: dict) -> dict:
    view = str(args.get("view") or "overview")
    if view not in PROVIDER_VIEWS:
        raise ToolError("Ask for view overview, trend, recent or denials.")
    _given(args, view, PROVIDER_TAKES)
    # a page's refusal (the store out of reach, a store being written) is said in its own words and logged by run_tool
    return {"overview": _overview, "trend": _trend, "recent": _recent, "denials": _denials}[view](args)


def tool_provider(args: dict, ctx: dict) -> dict:
    from . import activity
    pid = _who(args.get("who"))
    # no months named: the overview's own window, as the tab opens a clinician's detail (activity._window's default)
    a, b = _months(args)
    try:
        out = _activity(activity.detail, pid, a, b)
    except HTTPException as exc:
        if exc.status_code != 404:
            raise ToolError(_refused(exc)) from None
        from . import runlog
        runlog.caught(exc, "ask_items.provider", level="warning")
        raise ToolError("No clinician by that name on this site; the providers tool lists them.") from None
    who = out.get("provider") or {}
    months, left = _newest(list(reversed(out.get("months") or [])), MAX_MONTHS)
    share = (out.get("coverage") or {}).get("complete_share") or activity.COMPLETE_SHARE
    return {
        "provider": {"id": who.get("provider_id") or pid, "name": who.get("name"), "kind": who.get("kind"), "tier": who.get("tier"),
                     "role": who.get("role")},
        "from": out.get("from"), "to": out.get("to"),
        "months": [{"month": m.get("month"), "clinic_days": m.get("clinic_days"), "patients": m.get("patients"), "per_day": m.get("per_day"),
                    "new_visits": m.get("new_visits"), "allowed": _dollars(m.get("allowed_cents")),
                    "clinic_allowed": _dollars(m.get("clinic_allowed_cents")), "complete": m.get("complete")} for m in months],
        "complete_share_needed": share,
        **({"months_left_out": left} if left else {}),
        "clinic_days_by_size": [{"patients_from": h.get("from"), "days": h.get("days")} for h in out.get("histogram") or []],
        "weekdays": [{"day": w.get("day"), "clinic_days": w.get("clinic_days"), "per_day": w.get("per_day")} for w in out.get("weekdays") or []],
        "by_state": [{"state": x.get("place"), "clinic_days": x.get("clinic_days"), "per_day": x.get("per_day"), "mean": x.get("mean")}
                     for x in out.get("places") or []],
        "codes": [{"code": c.get("code"), "family": c.get("family"), "label": activity.FAMILY_LABEL.get(c.get("family"), c.get("family")),
                   "items": c.get("items"), "units": c.get("units"), "denied": c.get("denied"), "charges": _dollars(c.get("charge_cents")),
                   "allowed": _dollars(c.get("allowed_cents")), "insurer_paid": _dollars(c.get("paid_cents"))} for c in out.get("codes") or []],
        "total_allowed": _dollars(out.get("total_allowed_cents")),
        "payers": [{"kind": p.get("payer_kind"), "label": _payer_word(p.get("payer_kind")), "encounters": p.get("encounters"),
                    "allowed": _dollars(p.get("allowed_cents")), "insurer_paid": _dollars(p.get("paid_cents"))} for p in out.get("payers") or []],
        "clinic_day_min": out.get("clinic_day_min"), "order": "newest month first; codes by allowed dollars, the top 40",
        "basis": COLLECTIONS, "places": PLACES, "what_this_cannot_show": list(CANNOT_SHOW),
    }


# --------------------------------------------------------------------------------------------------- the definitions
_MONTH_ARGS = {"from": {"type": "string", "description": "First month of service, YYYY-MM (default: the last 12 complete "
                                                         "months, as the tab opens)."},
               "to": {"type": "string", "description": "Last month of service, YYYY-MM (default: the last complete month)."}}
TOOLS = [
    {"name": "item", "description": (
        "One item as its panel shows it, by its id (24 letters and digits, as list_items gives it or as the screen the person "
        "is on names it): what happened and its kind of work (what it needs and how it is done), its state as the lists show "
        "it now (a status a person just set counts), the verdict and the next step in the rules' own words (who does it, what "
        "it needs, the panel's buttons), the payer's reason and remark codes with their meanings, why it ranks where it does "
        "(likely worth, the chance and its basis), days left to act and to the payer's last day, the item's history (what "
        "people did, what the analyses changed and why), its faxes and what the payer answered, how to send it to its payer "
        "(the route card: channels easiest first, time limit, the confirmed fax), why the payer does not pay the code, and "
        "what EMA's reports show. Dates come as days from today. An item the archive took is said so. With code alone (a "
        "reason code such as CO-197 or 197, or a remark code such as N386), what that code means. part narrows the answer."),
     "input_schema": {"type": "object", "properties": {
         "id": {"type": "string", "description": "The item's id."},
         "code": {"type": "string", "description": "A reason or remark code to explain, e.g. CO-197, 197, N386 or MA130."},
         "part": {"type": "string", "enum": list(PARTS), "description": "all (default), or one part: next_step, why_ranked, codes, "
                  "history, faxes, route, why_unpaid or ema."}},
         "additionalProperties": False}},
    {"name": "payer_rules", "description": (
        "A payer's rules and the Faxes page. view route (default): how the payer takes a kind of request (request: "
        "reconsideration_or_first_appeal, medicare_redetermination, medicare_reopening, second_level_appeal, corrected_claim, "
        "records_or_attachments, overpayment_refund, claim_status_or_reprocess, timely_filing_proof; leave it out to list "
        "them), channels easiest first with the address or number, the channels it refuses, the time limit and the sources, "
        "and its confirmed fax numbers with who saved them. view why_unpaid: why the payer does not pay a code (payer and "
        "code), the published rule, what the note must show and the analysis's counts of lines answered and paid. view "
        "lessons: what the note reviews found missing, by code (code optional). view faxes: the Faxes page as counts: sent "
        "by state, kind and payer, failures, what came in by kind and decision, faxes waiting for a person to match, "
        "follow-ups due, and payers with appeals and no fax number."),
     "input_schema": {"type": "object", "properties": {
         "view": {"type": "string", "enum": list(VIEWS)},
         "payer": {"type": "string", "description": "The payer group, spelled as group(by='payer') gives it."},
         "request": {"type": "string", "description": "The kind of request, for view route."},
         "code": {"type": "string", "description": "A procedure code, for why_unpaid or lessons, e.g. 17110."}},
         "additionalProperties": False}},
    {"name": "providers", "description": (
        "The Providers tab, for everyone signed in. view overview (default): every clinician "
        "for a span of months of service (default: the last 12 complete months, as the tab opens): clinic days and days a "
        "week, patients and patients a "
        "week, patients per clinic day (median and spread, by state), new share, visit levels and the 99214/99215 and "
        "99204/99205 shares, downcoded per 100 visits, Medicare share, biopsies, slides read, panel and kept share, returns, "
        "allowed per patient and per clinic day, allowed by service family, charges, what payers allowed and what insurers "
        "paid (collections from insurers: patient payments are not in it), the payer mix, and the skin-cancer patients "
        "overdue at 12 and 18 months; who narrows it to one clinician. view trend: by quarter or month (by), newest first, "
        "one metric if named. view recent: the newest weeks from EMA's charge exports. view denials: denial rates by "
        "clinician and month. Months are YYYY-MM; recent months are incomplete until the payers answer."),
     "input_schema": {"type": "object", "properties": dict(_MONTH_ARGS, **{
         "view": {"type": "string", "enum": list(PROVIDER_VIEWS)},
         "who": {"type": "string", "description": "A clinician's name, part of it, or the id providers gives (overview only)."},
         "by": {"type": "string", "enum": ["quarter", "month"], "description": "For trend."},
         "metric": {"type": "string", "description": "For trend: per_day, clinic_days, patients, new_visits, est_high_share, "
                    "est_alone_high_share, biopsied_per_100_patients or allowed_per_patient."}}),
         "additionalProperties": False}},
    {"name": "provider", "description": (
        "One clinician in detail for a span of months of service (YYYY-MM; default: the last 12 complete months, as the "
        "tab opens): each month newest "
        "first, clinic days by size, weekdays, states worked in (from Medicare's jurisdiction, "
        "not offices), the top codes with charges, allowed, insurer paid and denials, and the payer kinds. Give the "
        "clinician's name (or part of it) or the id the providers tool gives."),
     "input_schema": {"type": "object", "properties": dict(_MONTH_ARGS, who={"type": "string"}), "required": ["who"],
                      "additionalProperties": False}},
]
RUN = {"item": tool_item, "payer_rules": tool_payer_rules, "providers": tool_providers, "provider": tool_provider}
__all__ = ["TOOLS", "RUN", "code_meaning", "item_answer", "page_words", "why_blocks"]
