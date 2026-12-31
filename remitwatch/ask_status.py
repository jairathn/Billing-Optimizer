"""Ask's tools for Today, the Data tab with the banners every page shows, and the Alerts page (the owner's decisions of 7 Dec
2026: Ask reaches every figure the app shows). remitwatch/api_chat.py registers TOOLS and RUN.

Each tool runs the page's own code, called the way the page's route calls it, so each figure is the one the page shows:
  today   Today and the red counts in the header: api.brief (GET /api/brief) and api_ema.today (GET /api/ema/today), the
          two calls Today's page makes.
  health  The Data tab and the banners: api_ema.today's blind spot, report ages and EMA line (GET /api/ema/today, as the
          Data tab's EMA line and Today read them), the EMA exports' checklist (api_uploads.ema_exports_list, GET
          /api/ema/exports), api.sync_status (GET /api/sync/status), selfcheck.panel and api_ops.analysis_status on one
          connection (GET /api/ops/panels), selfcheck.banner (GET /api/meta) and insights.data_health (GET /api/brief's
          'health').
  alerts  The Alerts page and the bell: api.alerts_list (GET /api/alerts) over the alerts table remitwatch/alerts.py writes.

What reaches the model is built from a whitelist of fields: counts, dollars (never cents), codes, payer groups, months, the
words the pages use and the rules' own sentences. A sentence goes through _say first: every written day becomes a count of
days from today, the one form the tools give every date in (with today's date in Ask's instructions that tells the date,
which the pages show too: Ask reads what the person asking may see, the owner's decision of 7 Dec 2026), and a birth date,
anything shaped like an id or a long number (api_chat's shapes for a typed question), and a patient's name the store holds
written as a name, are masked. Never an item, a claim, a check or trace number, a file name a person chose, a self-check's
or an alert's example items, or a run's error text (the Data tab shows it)."""
from __future__ import annotations

import datetime
import json
import re
from typing import Any, Callable, Optional

from fastapi import HTTPException

from . import api_chat
from .api_chat import (_CODE_SHAPE, _DIGIT_RUN, _ID_SHAPE, MAX_LIST, SCREENS, ToolError, _api, _dollars, _ema, _refused,
                       _text)

# ------------------------------------------------------------------------------------------- dates, words, sentences
_MONTH_NO = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
# a day as the store and the rules write it: 2026-04-01, a moment 2026-04-01T17:30:18+00:00 (or '2026-04-01 17:30 UTC'),
# Apr 1, 2026 (states.day) and 4/1/2026
_ISO_DAY = re.compile(r"\b\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?(?: UTC)?)?(?!\d)")
_LONG_DAY = re.compile(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.? (\d{1,2}),? (\d{4})\b", re.I)
_US_DAY = re.compile(r"\b(\d{1,2})/(\d{1,2})/(\d{4}|\d{2})\b")
_MONTH = re.compile(r"[0-9]{4}-(0[1-9]|1[0-2])")
_CODE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.:-]{0,59}")
_WORD = re.compile(r"[a-z][a-z_ -]{0,39}")
# a run of six digits or more that api_chat's digit-run shape leaves when a comma or a stop follows it ('check 880000001,')
_LONG_RUN = re.compile(r"(?<![\w.$,])\d(?:[- ]?\d){5,}(?!\d)")


def _today() -> datetime.date:
    from . import runtime
    return datetime.date.fromisoformat(runtime.practice_today())


def _day_of(v: Any) -> Optional[datetime.date]:
    """The practice's day of a stored day or moment (a moment with its zone is dated where the practice is, as the pages
    date it: runtime.practice_date), else None."""
    from . import runtime
    s = str(v or "").strip()
    if not s:
        return None
    try:
        return datetime.date.fromisoformat((runtime.practice_date(s) if len(s) > 10 else s)[:10])
    except ValueError:
        return None


def _ago(v: Any) -> Optional[int]:
    """Days from a stored day or moment to today (0 today; negative for a day still ahead), None when it is no day."""
    d = _day_of(v)
    return (_today() - d).days if d else None


def _ahead(v: Any) -> Optional[int]:
    """Days from today to a stored day (0 today; negative once it has passed), None when it is no day."""
    d = _day_of(v)
    return (d - _today()).days if d else None


def _hours_ago(v: Any) -> Optional[float]:
    """Hours since a stored moment (a run's start or end), to a tenth: a run's time is no claim's date, and 'today' says
    too little of it."""
    try:
        t = datetime.datetime.fromisoformat(str(v or "").strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if t.tzinfo is None:
        t = t.replace(tzinfo=datetime.timezone.utc)
    return round((datetime.datetime.now(datetime.timezone.utc) - t).total_seconds() / 3600, 1)


def _when(d: Optional[datetime.date]) -> str:
    if d is None:
        return "a day"
    n = (_today() - d).days
    return {0: "today", 1: "yesterday", -1: "tomorrow"}.get(n) or (f"{n:,} days ago" if n > 0 else f"in {-n:,} days")


def _undate(s: str) -> str:
    """Every written day in a sentence as days from today ('No payment newer than 250 days ago')."""
    def long(m: re.Match) -> str:
        try:
            return _when(datetime.date(int(m.group(3)), _MONTH_NO[m.group(1)[:3].lower()], int(m.group(2))))
        except (KeyError, ValueError):
            return "a day"

    def us(m: re.Match) -> str:
        y = int(m.group(3))
        try:
            return _when(datetime.date(y + 2000 if y < 100 else y, int(m.group(1)), int(m.group(2))))
        except ValueError:
            return "a day"
    s = _ISO_DAY.sub(lambda m: _when(_day_of(m.group(0).replace(" UTC", "+00:00") if m.group(0).endswith(" UTC") else m.group(0))), s)
    s = _US_DAY.sub(us, _LONG_DAY.sub(long, s))
    return re.sub(r"\bby in ([\d,]+) days\b", r"within \1 days", s)      # 'reach their deadline by <a day ahead>'


def _say(v: Any, n: int = 600) -> Optional[str]:
    """A sentence the rules or the pages wrote, as the model may see it. A birth date is masked first (so no age can be
    read from it once days are counted), then each written day is given as days from today, then anything shaped like
    an id or a long number is masked as a typed question's is (api_chat's shapes, codes kept), and a patient's name the
    store holds is masked where it is written as a name (with its capital: the rules' sentences are written from codes,
    payers and counts, and a lowercase 'will' or 'long' in them is a word, not someone). None for nothing."""
    from .note_reader import _DOB
    s = str(v or "").strip()
    if not s:
        return None
    s = _undate(_DOB.sub("[a birth date]", s[:3000]))

    def shape(word: str) -> Callable[[re.Match], str]:
        return lambda m: m.group(0) if _CODE_SHAPE.match(m.group(0)) else word
    s = _LONG_RUN.sub(shape("[a number]"), _DIGIT_RUN.sub(shape("[a number]"), _ID_SHAPE.sub(shape("[an id]"), s)))
    s = api_chat.mask_names(s, capital=True)
    return s if len(s) <= n else s[:n].rsplit(" ", 1)[0] + " (cut short)"


def _num(v: Any) -> Optional[float]:
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _nd(x: Any, unit: str = "items") -> dict:
    """{n, cents} as the model reads it: {items, dollars}, with the upper bound a count line keeps apart (api_ema.count:
    what EMA wrote off on items no rate prices, never in the total) when there is one."""
    x = x if isinstance(x, dict) else {}
    out = {unit: int(x.get("n") or 0), "dollars": _dollars(x.get("cents"))}
    if x.get("upper_n"):
        out["not_in_this_total"] = {"items": int(x["upper_n"]), "up_to_dollars": _dollars(x.get("upper_cents")),
                                    "words": "EMA wrote these off on lines no rate prices: up to the charge less what was paid"}
    return out


def _parts(parts: Any) -> list[dict]:
    """A figure's parts by service (api.family_parts), in the words the page uses (api.FAMILY_WORDS)."""
    return [{"service": p.get("family"), "words": p.get("label"), "items": int(p.get("n") or 0), "dollars": _dollars(p.get("cents"))}
            for p in (parts or []) if isinstance(p, dict)]


def _part(args: dict, parts: tuple, default: str) -> str:
    p = args.get("part") or default
    if p not in parts:
        raise ToolError("Ask for part " + ", ".join(parts) + ".")
    return p


def _page(fn: Callable[[], Any]) -> Any:
    """A page's own function; a refusal it gives (storage out of reach, a store being written) is told to the model in
    the page's own words, and logged (api_chat._refused)."""
    try:
        return fn()
    except HTTPException as exc:
        raise ToolError(_refused(exc)) from None


def _left(rows: list, shown: list) -> dict:
    return {"shown": len(shown), "left_out": max(0, len(rows) - len(shown))}


# ---------------------------------------------------------------------------------------------------------- Today
# Today's plan in the page's own words (static/today.js tdSteps); tests/test_ask_status.py keeps each one there
STEP_WORDS = {"due7": "Work what closes this week", "none7": "Nothing closes this week",
              "none7_blind": "Nothing closes this week in the payments on file", "written_off": "Work what EMA wrote off",
              "chase": "Chase claims the payer never answered", "follow_up": "Follow up on what you sent",
              "batch": "Clear the biggest batch", "decide": "Decide on new items with no filing date",
              "undated": "Items with no filing date"}
# the lines under the plan's steps, as today.js writes them, {them} and {days} where it puts its own (kept equal to it by the
# same test)
STEP_LINES = {"due7": "Their filing window closes within 7 days.",
              "written_off": "Written off in EMA but still inside the filing window",
              "written_off_do": "Reverse the write-off in EMA when the payer pays.",
              "chase": "Sent and never answered: look {them} up on the payer's portal or call",
              "follow_up": "Sent more than {days} days ago and still unpaid. Check the portal or call.",
              "undated": "A person has to say what they are."}
# what Today's strip and tiles say of a figure, in its words (static/today.js; kept equal to it by the same test)
DUE7_WORDS = "Inside Work now: not sent yet, and the filing window closes within 7 days (step 1 of the plan)"
TILE_WORDS = {"auto_written_off": "Auto write-offs still appealable: written off by EMA's rule, unworked",
              "unworked": "Nobody has worked these: of Work now, nothing done in 21 days"}
# the red number on each tab (api.brief's badges), named as the tabs are (api_chat.SCREENS)
BADGE_TAB = {"denial": SCREENS["denials"], "bundling": SCREENS["bundling"], "downcoding": SCREENS["downcoding"],
             "underpayment": SCREENS["contracts"]}
TODAY_PARTS = ("all", "counts", "plan", "batches", "week", "owner")
BATCHES_SHOWN = 10


def _kinds(b: dict) -> dict:
    """Each kind of work's label (insights.WORK_TYPES, as the brief carries them)."""
    return {t.get("key"): t.get("label") for t in (b.get("work_types") or []) if isinstance(t, dict)}


def _blind(bl: Any) -> dict:
    """The blind spot as every page's banner says it (api_ema.blind_spot): whether a feed is behind, the dollars the site
    cannot check and their parts with their words and what they rest on, the banner's lines, and each feed's age."""
    bl = bl if isinstance(bl, dict) else {}
    out: dict = {"blind": bool(bl.get("blind")),
                 "feeds": [{"feed": f.get("feed"), "label": f.get("label"), "days_old": _num(f.get("days")), "stale": bool(f.get("stale"))}
                           for f in bl.get("feeds") or [] if isinstance(f, dict)]}
    if not out["blind"]:
        return out
    out["dollars_the_site_cannot_check"] = _dollars(bl.get("cents"))
    # each part with its dollars, words and basis where the page draws them (worked out on the page); the run's own figure
    # (meta selfcheck:blind) is drawn as its total and its lines, since its EMA parts count the same items once in the total
    if bl.get("parts"):
        out["parts"] = [{"feed": p.get("feed"), "dollars": _dollars(p.get("cents")), "words": p.get("words"), "basis": p.get("basis")}
                        for p in bl["parts"] if isinstance(p, dict) and p.get("cents")]
    out["lines"] = [x for x in (_say(t) for t in (bl.get("lines") or [])[:6]) if x]
    out["since_days_ago"] = _ago(bl.get("since"))
    return out


def _counts(b: dict, td: dict) -> dict:
    """Today's strip and the counts by state, as /api/ema/today counts them with the Worklist's own filter."""
    st = td.get("states") or {}
    todo, fu = st.get("todo") or {}, st.get("followup_due") or {"n": 0, "cents": 0}
    out: dict = {"ready": bool(td.get("ready"))}
    if td.get("ready"):
        # the new part is Work now less its follow-ups due, as Today's strip draws it (today.js tdStripHtml)
        out["work_now"] = dict(_nd(todo), words=todo.get("label"),
                               new={"items": max(0, int(todo.get("n") or 0) - int(fu.get("n") or 0)),
                                    "dollars": _dollars(max(0, int(todo.get("cents") or 0) - int(fu.get("cents") or 0)))},
                               follow_ups_due=_nd(fu),
                               closes_within_7_days=dict(_nd(todo.get("due7")), words=DUE7_WORDS),
                               by_service=_parts(todo.get("parts")))
        out["waiting"] = _nd(st.get("waiting"))
        out["not_on_todays_list"] = {k: dict(_nd(st.get(k)), words=(st.get(k) or {}).get("label"))
                                     for k in ("done", "accepted", "expired", "cant_check")}
    if td.get("auto_written_off") is not None:
        out["auto_write_offs_still_appealable"] = dict(_nd(td["auto_written_off"]), words=TILE_WORDS["auto_written_off"])
    if td.get("unworked") is not None:
        out["nobody_has_worked"] = dict(_nd(td["unworked"]), counted_to_days_ago=_ago(td["unworked"].get("data_through")),
                                        words=TILE_WORDS["unworked"])
    other = td.get("other") or {}
    out["payments_to_post_in_ema"] = _nd(other.get("post"), "payments")
    # money paid too much, as the Data tab's three lines say it (remitwatch.refunds): what goes back, a posting to fix, and the
    # insurers' own, which they have to ask for
    back = other.get("refund") or {}
    out["credits_to_refund"] = _nd(back, "credits")
    if back.get("past_n") or back.get("next_due"):
        out["refunds_due"] = {"past_their_due_date": _nd({"n": back.get("past_n"), "cents": back.get("past_cents")}, "credits"),
                              "next_due_in_days": _ahead(back.get("next_due"))}
    out["credits_to_fix_in_ema"] = dict(_nd(other.get("credit_post"), "credits"), words="Only EMA's posting is wrong: nobody is owed this money")
    out["insurers_overpayments"] = dict(_nd(other.get("insurers"), "overpayments"),
                                        words="What insurers paid too much. Nothing to send: each has to ask for its own")
    rj = (b.get("no_answer") or {}).get("rejected") or {}
    out["never_reached_the_payer"] = {"claims": int(rj.get("n") or 0), "dollars": _dollars(rj.get("cents")),
                                      "words": "Rejected, or still in EMA's print batch (under Fix and resubmit)"}
    out["red_counts"] = {BADGE_TAB.get(k, k): _nd(v) for k, v in (b.get("badges") or {}).items()}
    out["red_counts_words"] = "The red number on each tab: To do and Started items whose filing window closes within 7 days"
    out["dollars_basis"] = (td.get("basis") or {}).get("shortfall")
    return out


def _plan(b: dict, td: dict) -> list[dict]:
    """Today's plan, step by step, as today.js tdSteps builds it from the brief: each step's count and dollars, and the
    filing dates as days from today."""
    work = b.get("work") or {}
    w = work.get("total") or {}
    kinds = _kinds(b)
    blind = bool((td.get("blind") or {}).get("blind"))
    steps: list[dict] = []

    def by_kind(field: str) -> list[dict]:
        rows = sorted((t for t in work.get("types") or [] if t.get(field + "_n")), key=lambda t: -(t.get(field + "_cents") or 0))
        return [{"kind": kinds.get(t.get("key"), t.get("label")), "items": t.get(field + "_n"), "dollars": _dollars(t.get(field + "_cents"))}
                for t in rows]
    if w.get("due7_n"):
        steps.append({"title": STEP_WORDS["due7"], "line": STEP_LINES["due7"], "items": w["due7_n"], "dollars": _dollars(w.get("due7_cents")),
                      "by_kind": by_kind("due7")})
    else:
        steps.append({"title": STEP_WORDS["none7_blind" if blind else "none7"], "items": 0, "dollars": 0.0,
                      "closes_within_30_days": {"items": int(w.get("due30_n") or 0), "dollars": _dollars(w.get("due30_cents")),
                                                "by_kind": by_kind("due30")},
                      "note": "A feed is behind: what closes is what the files on hand show." if blind else None})
    wo = b.get("written_off") or {}
    if wo.get("n"):
        steps.append({"title": STEP_WORDS["written_off"], "line": STEP_LINES["written_off"] + ".", "what_to_do": STEP_LINES["written_off_do"],
                      "items": wo["n"], "dollars": _dollars(wo.get("cents")),
                      "written_off_in_ema_dollars": _dollars(wo.get("written_off_cents")),
                      "first_written_off_days_ago": _ago(wo.get("since")),
                      "payers": [{"payer": p.get("payer_group"), "items": p.get("n"), "dollars": _dollars(p.get("cents"))}
                                 for p in (wo.get("payers") or [])[:3]]})
    na = (b.get("no_answer") or {}).get("chase") or {}
    rj = (b.get("no_answer") or {}).get("rejected") or {}
    if na.get("n"):
        steps.append({"title": STEP_WORDS["chase"], "line": STEP_LINES["chase"].format(them="it" if na["n"] == 1 else "them") + ".",
                      "claims": na["n"], "dollars": _dollars(na.get("cents")),
                      "soonest_must_be_filed_in_days": _ahead(na.get("first_deadline")),
                      "never_reached_the_payer": {"claims": int(rj.get("n") or 0), "dollars": _dollars(rj.get("cents"))}})
    fu = b.get("follow_ups") or {}
    if fu.get("n"):
        steps.append({"title": STEP_WORDS["follow_up"], "line": STEP_LINES["follow_up"].format(days=fu.get("days")),
                      "items": fu["n"], "dollars": _dollars(fu.get("cents")),
                      "sent_more_than_days_ago": fu.get("days"), "note": _say(fu.get("note"))})
    top = (b.get("batches") or [None])[0]
    if top:
        steps.append({"title": STEP_WORDS["batch"], "kind": kinds.get(top.get("kind"), top.get("kind")), "payer": top.get("payer_group"),
                      "claims": top.get("claims"), "mostly_code": top.get("top_code"), "items": top.get("n"), "dollars": _dollars(top.get("cents")),
                      "first_window_closes_in_days": _ahead(top.get("first_deadline"))})
    dec = b.get("decide") or {}
    older_n = max(0, int(work.get("undated_n") or 0) - int(dec.get("n") or 0))
    older_c = max(0, int(work.get("undated_cents") or 0) - int(dec.get("cents") or 0))
    labels = b.get("labels") or {}
    if dec.get("n"):
        g = (dec.get("groups") or [None])[0]
        steps.append({"title": STEP_WORDS["decide"], "items": dec["n"], "dollars": _dollars(dec.get("cents")), "paid_in_the_last_days": dec.get("days"),
                      "biggest": {"type": (labels.get(g.get("signal")) or {}).get("label") or g.get("signal"), "payer": g.get("payer_group"),
                                  "items": g.get("n"), "dollars": _dollars(g.get("cents"))} if g else None,
                      "older_with_no_filing_date": {"items": older_n, "dollars": _dollars(older_c)}})
    elif older_n:
        steps.append({"title": STEP_WORDS["undated"], "line": STEP_LINES["undated"], "items": older_n, "dollars": _dollars(older_c)})
    for i, s in enumerate(steps, 1):
        s["step"] = i
    return [{k: v for k, v in s.items() if v is not None} for s in steps]


def _batch(b: dict, x: dict) -> dict:
    return {"kind": _kinds(b).get(x.get("kind"), x.get("kind")), "payer": x.get("payer_group"), "items": x.get("n"), "claims": x.get("claims"),
            "dollars": _dollars(x.get("cents")), "first_window_closes_in_days": _ahead(x.get("first_deadline")),
            "closing_within_7_days": x.get("due7_n"), "closing_within_14_days": x.get("due14_n"), "started": x.get("started_n"),
            "sent": x.get("sent_n"), "mostly_code": x.get("top_code")}


def _week(b: dict) -> dict:
    """This week as Today's strip says it: sent or paid (insights.done) and the scoreboard's own money back after the flag
    and lost to deadlines for the current week (api._score_week; None when the scoreboard could not be read: Today shows
    a dash)."""
    done, sw = b.get("done") or {}, b.get("score_week")
    return {"sent_or_paid_this_week": {"items": int(done.get("week_n") or 0), "dollars": _dollars(done.get("week_cents"))},
            "changed_today": int(done.get("today_n") or 0), "week_started_days_ago": _ago(done.get("week_start")),
            "came_back_after_flagging_this_week_dollars": _dollars(sw.get("after_flag_cents")) if isinstance(sw, dict) else None,
            "lost_to_deadlines_this_week_dollars": (_dollars(sw.get("lost_cents")) if isinstance(sw, dict) and sw.get("lost_cents") is not None
                                                    else None),
            "words": "Sent or paid this week (items, and the dollars of those sent or marked Paid); lost to deadlines: windows "
                     "closed, unworked, as Results' scoreboard counts them"}


def _owner_lines(b: dict, td: dict) -> dict:
    """The lines Today keeps apart from Work now and the plan: the owner's open questions, the owner's skin substitute
    policy, the owner's rule for a code from every payer, and the write-off patterns that wait for the owner."""
    ow = b.get("owner_work") or {}
    out: dict = {"owner_line": {"words": ow.get("label"), "items": int(ow.get("n") or 0), "dollars": _dollars(ow.get("cents")),
                                "by_service": _parts(ow.get("parts")),
                                "note": "Not in Work now or the plan: the owner settles each once with the payer or the vendor."}}
    sk = b.get("skin_policy")
    if isinstance(sk, dict) and sk.get("n"):
        out["skin_substitutes_not_pursued"] = {
            "policy_on": sk.get("on"), "items": int(sk.get("n") or 0), "dollars": _dollars(sk.get("cents")),
            "still_inside_a_window": {"items": int(sk.get("recoverable_n") or 0), "dollars": _dollars(sk.get("recoverable_cents"))},
            "words": _say(sk.get("basis")), "note": "Not in Work now or the plan.",
            "by_payer": [{"payer": p.get("payer_group"), "items": p.get("n"), "dollars": _dollars(p.get("cents"))}
                         for p in (sk.get("by_payer") or [])[:8] if isinstance(p, dict)]}
    rule = b.get("owner_rule")
    if isinstance(rule, dict) and (rule.get("n") or rule.get("parts_n")):
        out["owner_rule"] = {"words": _say(rule.get("words")), "items": int(rule.get("n") or 0), "dollars": _dollars(rule.get("cents")),
                             "codes": [c for c in rule.get("codes") or [] if isinstance(c, str) and _CODE.fullmatch(c)],
                             "still_inside_a_window": {"items": int(rule.get("recoverable_n") or 0), "dollars": _dollars(rule.get("recoverable_cents"))},
                             "left_out_of_items_kept_for_other_codes": {"items": int(rule.get("parts_n") or 0),
                                                                        "dollars": _dollars(rule.get("parts_cents"))},
                             "note": "Not in Work now or the plan, never counted as given up or lost."}
    dc = td.get("decide") or {}
    out["write_off_patterns_waiting_for_the_owner"] = {"patterns": int(dc.get("patterns") or 0), "items": int(dc.get("items") or 0),
                                                       "dollars": _dollars(dc.get("cents")),
                                                       **({"of_them_lines_a_remittance_left_out": int(dc["left_out_n"])}
                                                          if dc.get("left_out_n") else {}),
                                                       "basis": (td.get("basis") or {}).get("payer_policy")}
    return out


def tool_today(args: dict, ctx: dict) -> dict:
    part = _part(args, TODAY_PARTS, "all")
    a, ema = _api(), _ema()
    b = _page(lambda: a.brief("ask"))
    if not b.get("ready"):
        return {"ready": False, "message": "Nothing is analysed yet: the first analysis run has not finished (Today says the same)."}
    td = _page(lambda: ema.today("ask"))
    rows = [_batch(b, x) for x in b.get("batches") or [] if isinstance(x, dict)]
    shown = rows[:MAX_LIST if part == "batches" else BATCHES_SHOWN]
    sections = {
        "counts": lambda: _counts(b, td),
        "plan": lambda: {"steps": _plan(b, td), "blind": bool((td.get("blind") or {}).get("blind"))},
        "batches": lambda: dict(_left(rows, shown), batches=shown, count=len(rows),
                                inside_a_filing_window_dollars=_dollars(((b.get("work") or {}).get("total") or {}).get("cents")),
                                words="One kind of work for one payer, so one person can clear a pile in one sitting; the most dollars first"),
        "week": lambda: _week(b),
        "owner": lambda: _owner_lines(b, td),
    }
    out: dict = {"ready": True}
    for name, make in sections.items():
        if part in ("all", name):
            out[name] = make()
    if part in ("all", "counts", "plan"):
        out["blind_spot"] = _blind(td.get("blind"))
    return out


# ------------------------------------------------------------------------------------------------ the Data tab
# a self-check's status in the Data tab's words (static/ops.js OP_STATUS; kept equal to it by the test)
CHECK_STATUS = {"ok": "Passed", "fail": "Failing", "error": "Could not run", "skip": "Not checked", "warn": "Warning"}
# a check's past runs: its status then, or no result where the check had not run (the page's '-')
RUN_MARK = dict(CHECK_STATUS, **{"-": "No result"})
HEALTH_PARTS = ("all", "feeds", "run", "checks", "audit", "money", "data_health")
# the checklist's figures that are counts or shares, and those that are cents (insights.data_health, selfcheck.data_health,
# ema_checks.data_health, archive.data_health): any other field (a list of payers, a gap's dates, a file) stays out
HEALTH_NUMBERS = ("n", "days", "claims", "weeks", "payers", "lines", "entries", "payments", "items", "open_items", "fixes",
                  "share", "recouped_claims", "older_claims", "matched_n")
HEALTH_CENTS = ("cents", "open_cents", "recouped_cents", "older_cents", "matched_cents")
# a checklist entry whose detail lists single remittances (their trace numbers and payment dates): its title says it
HEALTH_NO_DETAIL = ("remit_versions", "remit_copy_lost")
AUDIT_WEEKS = 13
CHECK_RUNS = 14


def _health_item(h: dict) -> dict:
    out: dict = {"key": h.get("key") if isinstance(h.get("key"), str) and _CODE.fullmatch(h["key"]) else None,
                 "ok": bool(h.get("ok")), "title": _say(h.get("title")), "who_fixes_it": _say(h.get("who"))}
    if isinstance(h.get("severity"), str) and _WORD.fullmatch(h["severity"]):
        out["severity"] = h["severity"]
    if h.get("key") not in HEALTH_NO_DETAIL and h.get("detail"):
        out["detail"] = _say(h.get("detail"))
    if h.get("key") in ("missing_remits", "missing_claim_files") and h.get("asks"):
        # payers, days of the week and the dates of files that never came, in the rules' own words: of no claim, so the days stay days
        out["to_ask_for"] = [f"{a['who']}: {a['what']}" for a in h["asks"]]
    for k in HEALTH_NUMBERS:
        if _num(h.get(k)) is not None:
            out[k] = h[k]
    for k in HEALTH_CENTS:
        if _num(h.get(k)) is not None:
            out[k[:-6] + "_dollars" if k != "cents" else "dollars"] = _dollars(h[k])
    if isinstance(h.get("month"), str) and _MONTH.fullmatch(h["month"]):
        out["month"] = h["month"]
    for k, v in h.items():          # a figure kept as {n, cents} (the credits over 60 days)
        if isinstance(v, dict) and set(v) <= {"n", "cents"} and v:
            out[k] = _nd(v)
    return {k: v for k, v in out.items() if v is not None}


def _analysed() -> bool:
    """Whether the store (or the dashboard's copy) holds an analysis: before the first run there is nothing to count, and
    Today says so rather than counting."""
    from . import insights
    conn = _api().db()
    try:
        return "findings" in insights._tables(conn)
    finally:
        conn.close()


def _data_health() -> list[dict]:
    """The Data tab's checklist ("Can the numbers be trusted"): insights.data_health called as insights.brief calls it for
    GET /api/brief, on the store or the dashboard's copy."""
    from . import insights
    conn = _api().db()
    try:
        if "findings" not in insights._tables(conn):
            return []
        today = insights.utc_today()
        newest = insights.newest_payment(conn)
        feed = insights.feed_day(conn, today)
        return [h for h in insights.data_health(conn, newest, today, feed) if isinstance(h, dict)]
    finally:
        conn.close()


def _panel() -> tuple[dict, dict, Optional[dict]]:
    """"Running on its own" and "Analysis on this site" as GET /api/ops/panels reads them (selfcheck.panel, then
    api_ops.analysis_status, on one connection), with the banner every page shows (selfcheck.banner, as GET /api/meta)."""
    from . import api_ops, selfcheck
    with api_ops._Conn() as c:
        panel = selfcheck.panel(c)
        analysis = api_ops.analysis_status(c)
        banner = selfcheck.banner(c)
    return panel, analysis, banner


def _feeds(td: dict, exports: list, health: list) -> dict:
    fr = td.get("fresh") or {}
    feed = next((h for h in health if h.get("key") == "feed"), None)
    out: dict = {"blind_spot": _blind(td.get("blind"))}
    if feed:
        out["remittances"] = {"days_behind": _num(feed.get("days")), "current": bool(feed.get("ok")),
                              "last_file_came_days_ago": _ago(feed.get("last_file")), "says": _say(feed.get("title")),
                              "missing_weeks": ({"from_days_ago": _ago(feed["gap"].get("from")), "to_days_ago": _ago(feed["gap"].get("to"))}
                                                if isinstance(feed.get("gap"), dict) else None)}
        out["remittances"] = {k: v for k, v in out["remittances"].items() if v is not None}
    if fr:
        ema = _ema()
        out["ema_reports"] = {"ar_report": {"days_old": _num(fr.get("ar_days")), "current": fr.get("ar_fresh"),
                                            "at_most_days": ema.AR_STALE_DAYS},
                              "production_report": {"days_old": _num(fr.get("production_days")), "current": fr.get("production_fresh"),
                                                    "at_most_days": ema.PRODUCTION_STALE_DAYS}}
    out["ema_exports"] = [{"title": e.get("title"), "days_old": _num(e.get("age_days")), "at_most_days": _num(e.get("overdue_days")),
                           "flag": e.get("flag") if isinstance(e.get("flag"), str) and _WORD.fullmatch(e["flag"]) else None,
                           "overdue": bool(e.get("overdue")), "says": _say(e.get("state_line"))}
                          for e in exports if isinstance(e, dict)]
    rm = td.get("remits_missing")
    if isinstance(rm, dict):
        out["payments_with_no_remittance_last_month"] = {"month": rm.get("month") if isinstance(rm.get("month"), str) and _MONTH.fullmatch(rm["month"]) else None,
                                                         "dollars": _dollars(rm.get("cents")), "ok": bool(rm.get("ok")), "says": _say(rm.get("title"))}
    out["ema_reports_held_for_a_decision"] = int(td.get("reports_held") or 0)
    out["ema_reports_waiting_for_the_next_run"] = int(td.get("reports_pending") or 0) + len(td.get("reports_waiting") or [])
    return out


def _run(sync: dict, panel: dict, analysis: dict, banner: Optional[dict]) -> dict:
    """The last run as the Data tab's Feed panel and "Running on its own" say it, safe mode and the banner. A run's error
    text is never sent (it can name a file): that it failed is, and the Data tab shows the rest."""
    lc = sync.get("last_cycle") or {}
    ing, al = lc.get("ingest") or {}, lc.get("alerts") or {}
    trig = lc.get("trigger")
    last = {"finished_hours_ago": _hours_ago(lc.get("finished")), "started_hours_ago": _hours_ago(lc.get("started")),
            "trigger": trig if isinstance(trig, str) and _WORD.fullmatch(trig) else None, "failed": bool(lc.get("error")),
            "remittances_read": _num(ing.get("remits")), "ema_exports_read": _num(ing.get("ema")), "claim_files_read": _num(ing.get("claims_837")),
            "files_it_could_not_use": len(ing.get("failed") or []) if isinstance(ing.get("failed"), list) else None,
            "new_alerts": _num(al.get("new")) if isinstance(al, dict) else None} if lc else None
    safe = panel.get("safe_mode") or {}
    reg = panel.get("regulation") or {}
    out: dict = {"host": "serverless" if sync.get("mode") == "serverless" else "server", "last_run": {k: v for k, v in (last or {}).items() if v is not None} or None,
                 "running": bool(sync.get("running")), "newest_payment_days_ago": _num(sync.get("days_behind")),
                 "last_remittance_file_came_days_ago": _ago(sync.get("last_remit_ingested")),
                 "safe_mode": {"on": bool(safe.get("on")), "says": _say(safe.get("text")) if safe.get("on") else None},
                 "banner": _say((banner or {}).get("text"), 1500) if banner else None,
                 "lines": [x for x in (_say(t, 1200) for t in panel.get("lines") or []) if x]}
    if reg.get("level"):
        out["working_lighter"] = {"level": reg.get("name"), "actions": [x for x in (_say(t, 300) for t in reg.get("actions") or []) if x]}
    if out["host"] == "server":
        out["automatic_sync_every_minutes"] = _num(sync.get("interval_minutes"))
        out["scheduler_running"] = bool(sync.get("scheduler_running"))
    if analysis.get("press_only"):          # the Vercel site: it analyses only on a press (the owner's decision 1)
        an, lists = analysis.get("analysed") or {}, analysis.get("lists") or {}
        out["analysis_on_this_site"] = {
            "says": analysis.get("text"), "ema_reports": analysis.get("ema") or None,
            "last_analysed_hours_ago": _hours_ago(an.get("at")) if isinstance(an, dict) else None,
            "a_run_is_going": bool(analysis.get("running")),
            "on_its_lists": {"open_items": int(lists.get("n") or 0), "dollars": _dollars(lists.get("cents"))} if lists else None,
            "the_last_run_stopped": _say((analysis.get("failed") or {}).get("text")) if isinstance(analysis.get("failed"), dict) else None,
            "the_last_run_could_not_check": _say((analysis.get("unchecked") or {}).get("text")) if isinstance(analysis.get("unchecked"), dict) else None}
    return out


def _checks(panel: dict, every: bool = True) -> dict:
    """The self-checks after the last run as "Running on its own" lists them: each with its status in the page's words,
    its items and dollars, what it says and checks, and its last runs newest first. Never its example items."""
    checks = [c for c in panel.get("checks") or [] if isinstance(c, dict)]
    last = panel.get("last_check") or {}
    rows = []
    for c in checks:
        st = c.get("status")
        if not every and st == "ok":
            continue
        rows.append({k: v for k, v in {
            "title": c.get("title"), "status": CHECK_STATUS.get(st, st), "severity": c.get("severity"),
            "items": _num(c.get("n")), "dollars": _dollars(c.get("cents")), "new_items": _num(c.get("new")),
            "says": _say(c.get("text")), "rule": _say(c.get("sentence")),
            "what_to_check": _say(c.get("what_to_check")) if st != "ok" else None,
            "last_runs_newest_first": [RUN_MARK.get(h, h) for h in list(c.get("history") or [])[::-1][:CHECK_RUNS]]}.items()
            if v is not None})
    count = {w: sum(1 for c in checks if c.get("status") == k) for k, w in (("ok", "passed"), ("fail", "failing"), ("error", "could_not_run"))}
    return dict(count, checks=rows, checked_hours_ago=_hours_ago(last.get("at")),
                kept_items=_num(last.get("kept")), kept_words="Items the newest analysis no longer lists, with no reason found, "
                                                              "kept on the worklist until a person accepts the change")


def _by(rows: Any, key: str, name: str, unit: str = "lines", words: bool = False) -> list[dict]:
    out = []
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        v = r.get(key)
        x = {name: v if isinstance(v, str) else None, unit: _num(r.get("n")), "dollars": _dollars(r.get("cents"))}
        if words and isinstance(v, str):
            x["words"] = v.replace("_", " ")     # as the Data tab's checklist names a category (selfcheck.data_health)
        out.append(x)
    return out


def _audit(panel: dict, brief: bool = False) -> dict:
    """The weekly self-audit as the run stored it (meta selfcheck:audit, which "Running on its own" serves): its two shares
    (the lines with money to recover that a list holds; the Work now items with no sign of being settled), the money no
    item covers by category and payer group, and the items that look settled. Never its list rows or notes."""
    au = panel.get("audit") or {}
    la = au.get("latest") or {}
    if not la:
        return {"ran": False, "says": "The weekly self-audit has not run yet: it runs in the first run of the week that does not analyse."}
    cov, prec = la.get("coverage") or {}, la.get("precision") or {}
    out: dict = {"ran": True, "days_ago": _ago(la.get("today")), "why": la.get("why") if isinstance(la.get("why"), str) and _WORD.fullmatch(la["why"]) else None,
                 "coverage": {"share": _num(cov.get("share")), "lines_needing_work": _num(cov.get("lines")), "listed": _num(cov.get("listed")),
                              "held_by_a_reason": _num(cov.get("held_by_reason")), "missed": _num(cov.get("missed")),
                              "missed_dollars": _dollars(cov.get("missed_cents")),
                              # (an audit from before it was told apart counted such lines as missed: no figure, never 0)
                              "cannot_be_judged_yet": _num(cov.get("unseen")), "cannot_be_judged_yet_dollars": None if cov.get("unseen_cents") is None else _dollars(cov["unseen_cents"]),
                              "words": "Of the lines with money to recover that need work (and have no reason to be left), the share an "
                                       "item lists in Work now or Waiting or a person's decision covers. Lines that cannot be judged "
                                       "until newer files come are in neither part of it"},
                 "precision": {"share": _num(prec.get("share")), "work_now_items": _num(prec.get("work_now")),
                               "look_settled": _num(prec.get("possible_waste")), "look_settled_dollars": _dollars(prec.get("possible_waste_cents")),
                               "words": "Of the items in Work now, the share the audit found no sign of being paid or settled"},
                 "lines_with_money_and_no_item": {"lines": _num(la.get("gaps_n")), "dollars": _dollars(la.get("gaps_cents")),
                                                  "by_category": _by(la.get("gaps_by_category"), "category", "category", words=True)},
                 "work_now_items_that_look_settled": {"items": _num(la.get("wasted_n")), "dollars": _dollars(la.get("wasted_cents"))}}
    if brief:
        return out
    out["lines_with_money_and_no_item"]["by_payer"] = _by(la.get("gaps_by_payer"), "payer_group", "payer")
    out["lines_with_money_and_no_item"]["by_how_held"] = _by(la.get("gaps_by_holding"), "held_as", "held_as")
    out["work_now_items_that_look_settled"]["by_reason"] = _by(la.get("wasted_by_reason"), "reason", "reason", "items")
    out["work_now_items_that_look_settled"]["by_type"] = _by(la.get("wasted_by_signal"), "signal", "type", "items")
    out["new_since_the_audit_before"] = {"lines": _num(la.get("new_gaps_n")), "dollars": _dollars(la.get("new_gaps_cents")),
                                         "items_that_look_settled": _num(la.get("new_wasted_n"))}
    from . import selfcheck
    weeks = [w for w in au.get("weeks") or [] if isinstance(w, dict)]            # stored oldest first: given newest first
    shown = weeks[-AUDIT_WEEKS:]
    changed = selfcheck.rules_changed(shown)
    out["weeks_newest_first"] = [{"days_ago": _ago(w.get("today")), "lines_with_no_item": _num(w.get("gaps_n")),
                                  "dollars": _dollars(w.get("gaps_cents")), "look_settled": _num(w.get("wasted_n")),
                                  "look_settled_dollars": _dollars(w.get("wasted_cents")),
                                  "counted_by_rules": selfcheck._version_num(w.get("audit_version")) or None,
                                  **({"rules_changed": True} if other else {})} for w, other in zip(shown[::-1], changed[::-1])]
    out["weeks_left_out"] = len(weeks) - len(shown)
    if any(changed):        # as Results' strip says it: a step where the audit's own rules changed is not the money's
        out["weeks_words"] = ("The self-audit's rules changed in each week marked rules_changed. The weeks before it and from it "
                              "on are not counted the same way: a step there can come from the rules, not from the money.")
    return out


def _money(panel: dict) -> dict:
    """The money lines of "Running on its own": what the money checks could not tie to the cent, written off with no
    decision (2025 on) and the part still appealable, second payers' shares past their filing limit, and claims to a
    Medicaid plan after another payer on which its own rate finds nothing owed, kept on the list for a person's check."""
    m = panel.get("money") or {}
    gaps = m.get("gaps") if isinstance(m.get("gaps"), dict) else {}
    gu = panel.get("given_up") or {}
    past = panel.get("second_payer_past_limit") or {}
    mcd = panel.get("medicaid_nothing_owed") or {}
    return {"money_the_checks_could_not_tie_dollars": _dollars(gaps.get("total_cents")) if gaps else None,
            "money_checked_days_ago": _ago(m.get("at")),
            "written_off_with_no_decision": ({"dollars": _dollars(gu.get("cents")), "still_appealable_dollars": _dollars(gu.get("recoverable_cents")),
                                              "items": _num(gu.get("items")), "words": "Written off with no person's decision and no owner policy, "
                                                                                       "service from 2025 on"}
                                             if gu.get("cents") is not None else None),
            "second_payers_past_their_limit": {"shares": int(past.get("n") or 0), "dollars": _dollars(past.get("cents"))} if past else None,
            "claims_to_medicaid_kept_for_a_check": ({"claims": int(mcd.get("n") or 0), "shares_dollars": _dollars(mcd.get("cents")),
                                                     "words": "Claims to a Medicaid plan after another payer whose own rate less "
                                                              "what was paid before it is $0 on every service, kept on the Work "
                                                              "now list for a person to check the plan's answer before anyone is "
                                                              "billed"} if mcd else None)}


def tool_health(args: dict, ctx: dict) -> dict:
    part = _part(args, HEALTH_PARTS, "all")
    a, ema = _api(), _ema()
    out: dict = {"part": part}
    need_health = part in ("all", "feeds", "data_health")
    health = _page(_data_health) if need_health else []
    if part in ("all", "feeds"):
        from . import api_uploads
        td = _page(lambda: ema.today("ask")) if _page(_analysed) else {}
        exports = (_page(lambda: api_uploads.ema_exports_list("ask")) or {}).get("exports") or []
        out["feeds"] = _feeds(td, exports, health)
    if part in ("all", "run", "checks", "audit", "money"):
        panel, analysis, banner = _page(_panel)
        if part in ("all", "run"):
            out["run"] = _run(_page(lambda: a.sync_status("ask")), panel, analysis, banner)
        if part in ("all", "checks"):
            out["checks"] = _checks(panel, every=part == "checks")
        if part in ("all", "audit"):
            out["audit"] = _audit(panel, brief=part == "all")
        if part in ("all", "money"):
            out["money"] = _money(panel)
    if need_health:
        items = [_health_item(h) for h in health]
        out["data_health"] = {"not_ok": sum(1 for h in items if not h["ok"]), "ok": sum(1 for h in items if h["ok"]),
                              "items": items if part == "data_health" else [h for h in items if not h["ok"]]}
    return out


# ----------------------------------------------------------------------------------------------------------- Alerts
# each kind's chip on the Alerts page (static/features.js ALERT_KIND; kept equal to it by the test); a kind it does not name
# is shown by its code, as the page shows it
ALERT_KIND = {"RAMP": "Ramping up", "RISING": "Climbing", "RESUMED": "Started again", "NEW_BEHAVIOR": "New behavior",
              "PROVIDER_TARGETED": "One provider singled out", "RATE_CUT": "Rate cut", "RATE_RISE": "Rate rise",
              "NEW_PLAN": "New plan", "NEW_REASON_CODE": "New reason code",
              "DEADLINE": "Deadlines", "STALE_FEED": "Feed stopped", "SWING": "Big change in one run",
              "EVERY_DOLLAR": "Every dollar", "REMITS_NEVER_CAME": "Remittances missing"}
ALERT_STATUS = ("active", "new", "cleared", "all")
# what the Alerts page says of its alerts (static/features.js alertsTab; kept equal to it by the test)
ALERTS_WORDS = ("Each run compares the last four weeks of payments with the six months before them, per payer. An alert stays until "
                "the pattern stops, then clears itself. If the same pattern returns it is raised again.")
RATE_KINDS = ("RAMP", "RISING", "RESUMED", "NEW_BEHAVIOR", "PROVIDER_TARGETED")
# the detail fields alerts.py stores in cents under a dollar name
CENTS_NAMED_DOLLARS = ("dollars", "recent_dollars")
# a detail row's words that are codes or a rule's keys (a payer group is kept as written); anything else in a row (a title,
# an id, a key, a date) stays out
ROW_WORDS = ("category", "reason", "signal", "code", "tier", "pos_class", "held_as", "kind")
DETAIL_ROWS = ("codes", "by_payer", "by_category", "by_reason", "breakdown", "checks")
DETAIL_SENTENCES = ("note", "action", "detail")


def _kind_means() -> dict:
    """What each kind means, from alerts.py's own list of kinds (its module text): {kind: words}. Empty where that text
    is not kept (python -OO)."""
    from . import alerts
    m = re.search(r"\nKinds\n-+\n(.*?)\n\n", alerts.__doc__ or "", re.S)
    out: dict = {}
    kinds: list[str] = []
    words: list[str] = []

    def flush() -> None:
        for k in kinds:
            out[k] = re.sub(r"\s+", " ", " ".join(words)).strip()
    for line in (m.group(1).splitlines() if m else []):
        head = re.match(r"([A-Z][A-Z_]+(?:, [A-Z][A-Z_]+)*)(?:\s+(\S.*))?$", line)
        if head and not line.startswith(" "):
            flush()
            kinds, words = head.group(1).split(", "), [head.group(2) or ""]
        else:
            words.append(line.strip())
    flush()
    return out


KIND_MEANS = _kind_means()


def _figure(k: str, v: float) -> tuple[str, float]:
    """A figure of an alert's detail under the name the model reads: every amount in dollars (a *_cents field, a bare
    'cents', and the fields alerts.py keeps in cents under a dollar name)."""
    if k.endswith("_cents"):
        return k[:-6] + "_dollars", _dollars(v)
    if k == "cents":
        return "dollars", _dollars(v)
    return k, (_dollars(v) if k in CENTS_NAMED_DOLLARS else v)


def _row(r: dict) -> dict:
    """One row of an alert's detail: its codes and keys, its payer group, its figures (amounts in dollars), and a rate
    cut's start as the month it began (alerts.py stores the day the new amount was first seen)."""
    out: dict = {k: r[k] for k in ROW_WORDS if isinstance(r.get(k), str) and _CODE.fullmatch(r[k])}
    if isinstance(r.get("payer_group"), str):
        out["payer_group"] = r["payer_group"][:80]
    for k, v in r.items():
        if _num(v) is not None:
            name, val = _figure(k, v)
            out[name] = val
    if isinstance(r.get("since"), str) and _MONTH.match(r["since"]):
        out["since_month"] = r["since"][:7]
    if isinstance(r.get("id"), str):            # a safe mode's checks name the check by its id (selfcheck.CHECKS)
        from .selfcheck import CHECKS
        if r["id"] in CHECKS:
            out["check"] = r["id"]
    return out


def _detail(kind: str, d: Any) -> dict:
    """An alert's detail with its figures and codes only (the plan's whitelist): numbers (cents as dollars), the rate
    cuts by code, the rows by payer, category or reason, the finding types with their counts, the reason code and its
    words, a stored day as days from today (a rate cut's start as its month too), and the rules' own sentences through
    _say. Never an id, an example, a key or a window's dates as written."""
    if not isinstance(d, dict):
        return {}
    out: dict = {}
    for k, v in d.items():
        if _num(v) is not None:
            name, val = _figure(k, v)
            out[name] = val
        elif isinstance(v, str) and _day_of(v) and re.match(r"\d{4}-\d{2}-\d{2}", v):
            ago = _ago(v)
            if ago is not None and ago < 0:         # a day still ahead (a deadline's horizon): days from today to it
                out[k + "_in_days"] = -ago
            else:
                out[k + "_days_ago"] = ago
            if k == "since":
                out["since_month"] = v[:7]
        elif isinstance(v, list) and len(v) == 2 and all(isinstance(x, str) and re.match(r"\d{4}-\d{2}-\d{2}", x) for x in v):
            out[k + "_days_ago"] = [_ago(x) for x in v]
        elif isinstance(v, list) and k in DETAIL_ROWS:
            out[k] = [_row(r) for r in v[:15] if isinstance(r, dict)]
        elif isinstance(v, dict) and k == "signals":
            out[k] = {s: n for s, n in v.items() if isinstance(s, str) and re.fullmatch(r"[A-Z0-9_]{2,60}", s) and _num(n) is not None}
        elif isinstance(v, dict) and k == "owner_work":
            out[k] = _row(v)
        elif k == "reason_code" and isinstance(v, str) and _CODE.fullmatch(v):
            out[k] = v
        elif k == "text" and kind == "NEW_REASON_CODE" and isinstance(v, str):
            out["reason_words"] = _say(v, 300)
        elif k == "check" and isinstance(v, str) and _CODE.fullmatch(v):
            out[k] = v
        elif k in DETAIL_SENTENCES and isinstance(v, str):
            out[k] = _say(v, 400)
        elif k == "lines" and kind == "SWING" and isinstance(v, list):
            out[k] = [x for x in (_say(t, 300) for t in v[:8] if isinstance(t, str)) if x]
    return out


def _alert(x: dict) -> dict:
    kind = str(x.get("kind") or "")
    try:
        d = x.get("detail") if isinstance(x.get("detail"), dict) else json.loads(x.get("detail") or "{}")
    except (TypeError, ValueError) as exc:      # an alert's stored detail that is not JSON: listed without it, and logged
        from . import runlog
        runlog.caught(exc, "ask_status.alert_detail", level="warning")
        d = {}
    det = _detail(kind, d)
    out: dict = {"kind": kind, "kind_words": ALERT_KIND.get(kind, kind), "kind_means": KIND_MEANS.get(kind),
                 "severity": x.get("severity"), "status": x.get("status"), "title": _say(x.get("title")),
                 "payer": x.get("payer_group"), "family": x.get("family"),
                 "count": _num(x.get("n_recent")), "dollars": _dollars(x.get("cents_recent")) if x.get("cents_recent") is not None else None,
                 "first_seen_days_ago": _ago(x.get("first_seen")), "last_checked_days_ago": _ago(x.get("last_seen")),
                 "window_days_ago": [_ago(x.get("window_start")), _ago(x.get("window_end"))] if x.get("window_start") else None,
                 "detail": det or None}
    if kind in RATE_KINDS:
        out["recent_rate"], out["baseline_rate"] = _num(x.get("metric")), _num(x.get("baseline"))
    elif kind == "STALE_FEED":
        out["days_behind"], out["limit_days"] = _num(x.get("metric")), _num(x.get("baseline"))
    elif _num(x.get("metric")) is not None:
        out["measure"], out["baseline"] = x["metric"], _num(x.get("baseline"))
    return {k: v for k, v in out.items() if v is not None}


def tool_alerts(args: dict, ctx: dict) -> dict:
    status = args.get("status") or "active"
    if status not in ALERT_STATUS:
        raise ToolError("Ask for status active, new, cleared or all.")
    kind = _text(args.get("kind"), 40).upper()
    if kind and not re.fullmatch(r"[A-Z_]{2,40}", kind):
        raise ToolError("A kind is a word in capitals, e.g. RAMP or RATE_CUT.")
    payer = _text(args.get("payer"), 80)
    res = _page(lambda: _api().alerts_list(status, "ask"))
    items = [x for x in res.get("items") or [] if isinstance(x, dict)]
    pick = [x for x in items if (not kind or x.get("kind") == kind) and (not payer or str(x.get("payer_group") or "").lower() == payer.lower())]
    rows = [_alert(x) for x in pick[:MAX_LIST]]
    counts = res.get("counts") or {}
    return dict(_left(pick, rows), status=status, counts={s: int(counts.get(s) or 0) for s in ("new", "acknowledged", "cleared")},
                matching=len(pick), alerts=rows,
                order="As the Alerts page lists them: new, then acknowledged, then cleared; the most severe and the most dollars first",
                words=ALERTS_WORDS)


# ------------------------------------------------------------------------------------------------- the tools
_PART = {"type": "string"}
TOOLS = [
    {"name": "today", "description": "Today's page and the red counts in the header, as Today shows them. counts: Work now (items and "
                                     "dollars, its new part and the follow-ups due, what in it closes within 7 days among the To do "
                                     "and Started items, its parts by service), Waiting, the items not on today's list (done, "
                                     "accepted, expired, can't be checked), EMA's automatic write-offs still appealable, items nobody "
                                     "has worked, payments to post, credits to refund with those past their due date, credits to fix in EMA, "
                                     "what insurers overpaid and have to ask for, claims that never reached the payer, and "
                                     "the red count on each tab. plan: the plan's steps in order (what closes this week by kind of "
                                     "work, what EMA wrote off still inside a window, claims the payer never answered, follow-ups on "
                                     "what was sent, the biggest batch, new items with no filing date to decide). batches: one kind "
                                     "of work for one payer, the most dollars first. week: sent or paid this week, changed today, "
                                     "money back after flagging and lost to deadlines this week. owner: contract questions for the "
                                     "owner, skin substitutes not pursued, the owner's rule for a code, write-off patterns waiting "
                                     "for the owner. Filing dates come as days from today. The default, all, gives every part.",
     "input_schema": {"type": "object", "properties": {"part": dict(_PART, enum=list(TODAY_PARTS))}, "additionalProperties": False}},
    {"name": "health", "description": "The Data tab and the banners on every page. feeds: how old each feed is (the remittances, "
                                      "EMA's A/R and Production reports, EMA's weekly exports), payments EMA posted last month with "
                                      "no remittance, and the blind spot: what the site cannot check while a feed is behind, in "
                                      "dollars. run: the last analysis run (hours ago, what it read, whether it failed), a run "
                                      "going, safe mode, the banner and the self-check's summary lines. checks: every self-check "
                                      "after the last run (passed, failing or could not run, with its items and dollars). audit: "
                                      "the weekly self-audit (the share of lines with money to recover that a list holds, the share "
                                      "of Work now items with no sign of being settled, the money no item covers by category and "
                                      "payer). money: money the checks could not tie, written off with no decision, second payers "
                                      "past their limit. data_health: the Data tab's checklist of what in the data hides money, "
                                      "each with who fixes it. The default, all, gives the headlines of each part.",
     "input_schema": {"type": "object", "properties": {"part": dict(_PART, enum=list(HEALTH_PARTS))}, "additionalProperties": False}},
    {"name": "alerts", "description": "The Alerts page and the bell: what changed in how payers pay (a payer ramping up or climbing "
                                      "on denials, bundling, downcoding or underpayment, starting again or for the first time, one "
                                      "clinician singled out, a rate cut on codes, a new reason code), deadlines, a feed that "
                                      "stopped, a big change in one run, and the self-check's alerts. Counts by status, then each "
                                      "alert as the page lists it: its kind in words, severity, title, payer group, the recent "
                                      "rate against its baseline, its count and dollars, days since first seen and since last "
                                      "checked, and from its details only figures and codes. status: active (new and acknowledged, "
                                      "the default), new, cleared or all; kind (e.g. RAMP, RATE_CUT) and payer narrow the list.",
     "input_schema": {"type": "object", "properties": {"status": dict(_PART, enum=list(ALERT_STATUS)), "kind": _PART,
                                                       "payer": dict(_PART, description="A payer group, spelled as the alerts give it.")},
                      "additionalProperties": False}},
]
RUN = {"today": tool_today, "health": tool_health, "alerts": tool_alerts}
