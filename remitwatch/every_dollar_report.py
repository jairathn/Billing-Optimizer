"""
Every dollar, kept and shown: what the pass over every remittance (every_dollar.account) found, run after run.

The pass runs by itself on the server after each analysis (pipeline.run_cycle), and once a day without one. This keeps
  - the newest run's figures (META, counts and dollars by place, part, payer and reason: no claim, no patient);
  - its lines no item holds and no row explains, each with its claim, day and code (every_dollar_lines: the store only);
  - one row a week with the last run's figures (every_dollar_weeks), so money nobody is working is seen to grow or shrink;
and says them on the pages: the Results panel "Every dollar on your remittances" (page, lines), Today's one line
(home_line) and one alert when the money nobody is working grew since the week before, or an account does not close to the
cent (alert_candidates). A run that fails or takes too long never stops the cycle: the last figures stay, and the page says
from which day they are and that the last run did not finish.

Rules only, no model.
"""
from __future__ import annotations

import json
import sqlite3
import time
from collections import defaultdict
from datetime import date, datetime, timezone
from typing import Any

from . import every_dollar as ed

META = "every_dollar:latest"
META_FAILED = "every_dollar:failed"         # the last run that did not finish, until one does
WEEKS_KEPT = 104
WEEKS_SHOWN = 12
ROWS_SHOWN = 400
# a pass that takes this long is stopped (a store of 300,000 services takes under a minute): the cycle has other work
BUDGET_SECONDS = 240
# the money nobody is working grew when it is up by at least this much and this share since the week before
GROWN_CENTS, GROWN_SHARE = 50_000, 0.05
STALE_DAYS = 3                              # figures older than this many days are said to be old

DDL = """
CREATE TABLE IF NOT EXISTS every_dollar_lines (
  line_no INTEGER PRIMARY KEY, part TEXT NOT NULL, payer_group TEXT, reason TEXT, deadline TEXT NOT NULL, facility INTEGER NOT NULL DEFAULT 0,
  last_day TEXT, bill TEXT, line_key TEXT, claim_key TEXT, link INTEGER, svc TEXT, code TEXT, cents INTEGER NOT NULL, value_cents INTEGER,
  ema TEXT);
CREATE TABLE IF NOT EXISTS every_dollar_weeks (
  week TEXT PRIMARY KEY, today TEXT NOT NULL, at TEXT NOT NULL, run_id TEXT, figures TEXT NOT NULL);
"""
LINE_COLUMNS = ("part", "payer_group", "reason", "deadline", "facility", "last_day", "bill", "line_key", "claim_key", "link", "svc", "code",
                "cents", "value_cents", "ema")
OPEN_DEADLINES = ("inside", "unknown", "none")      # money that can still be worked, or that nothing says cannot
ON_LIST, DECIDED = ("work_now", "waiting"), ("accepted", "done")

# the places of a service's charge (every_dollar.PLACES), in the few groups the panel leads with
WHERE = (("Paid by an insurer", ("paid_posted", "paid_not_posted", "paid_too_new", "paid_ema_silent", "paid_notice", "paid_on_paper")),
         ("Paid by the patient", ("patient_paid",)),
         ("Above the payer's price, or withheld by law", ("price", "law")),
         ("The patient's share, or put on the patient", ("share_open", "share_unasked", "share_refused", "share_taken", "share_priced", "share_closed",
                                                          "share_unknown", "put_on_patient")),
         ("Refused, cut, short or taken back by the payer", ("refused", "short", "lowered", "taken_back")),
         ("Another insurer's part, and interest or a bonus added", ("other_insurer", "added")),
         ("The payer's own figures do not add up", ("unexplained",)))
# the services billed that no remittance answers (every_dollar's no_answer), apart from those answered under another code or day
NO_REMIT = {"no_answer": "No payer's answer on file", "no_answer_closed": "No payer's answer on file, closed in EMA",
            "paid_on_paper": "EMA shows an insurer's payment", "answered_on_paper": "EMA shows an insurer's answer",
            "refused_on_paper": "EMA shows a refusal", "patient_paid": "Paid by the patient", "patient_only": "Billed to the patient alone",
            "cancelled": "The practice cancelled the claim"}
CLOSES = {"checks": "the checks against the claims they paid", "plb": "the payment-level adjustments", "plb_at": "where the recoupments went",
          "claims_paid": "the claims' payments", "charges": "the charges on file", "places": "the places of each charge",
          "payments": "the payments against their places"}


class TimeUp(RuntimeError):
    """The pass ran past its time budget and was stopped."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def ensure_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(DDL)


def _add5(to: list, v: Any) -> list:
    """[n, cents, value cents, lines with no usual price, their charges], added."""
    for i in range(5):
        to[i] += int(v[i] or 0)
    return to


# ------------------------------------------------------------------------------------------------------------ the run
def due(conn: sqlite3.Connection, today: str, analysed: bool) -> bool:
    """After each analysis, and once a day without one (deadlines pass, a new release counts otherwise). A run that did not
    finish counts as the day's: the cycles of the day would each spend its whole time budget again."""
    if analysed:
        return True
    from .selfcheck import meta_get
    tried = [saved(conn), meta_get(conn, META_FAILED) or {}]
    return not any(t.get("today") == today and t.get("version") == ed.VERSION for t in tried)


def refresh(conn: sqlite3.Connection, *, today: str | None = None, run_id: str | None = None, budget: float = BUDGET_SECONDS) -> dict:
    """The pass over the whole store, and what it found kept. A run that fails, or passes its time budget, keeps the last
    result, notes that it did not finish, and raises (the cycle's step logs it and goes on)."""
    from .selfcheck import meta_set, today_of
    day, t0 = today_of(today), time.monotonic()
    conn.commit()                       # nothing of an earlier step may be undone with a run that fails

    def tick() -> None:
        if time.monotonic() - t0 > budget:
            raise TimeUp("the every-dollar pass ran past its time budget")
    try:
        got = _keep(conn, ed.account(conn, day, tick=tick), run_id)
    except Exception as exc:
        from . import runlog
        try:
            conn.rollback()
            meta_set(conn, META_FAILED, {"at": _now(), "today": day, "version": ed.VERSION, "too_long": isinstance(exc, TimeUp), "error": type(exc).__name__})
            conn.commit()
        except sqlite3.Error as err:
            runlog.caught(err, "every_dollar_failed", level="warning")
        raise
    return got


def _keep(conn: sqlite3.Connection, a: dict, run_id: str | None) -> dict:
    from .detect import DETECT_VERSION
    from .selfcheck import _week_of, meta_set
    ensure_schema(conn)
    conn.execute("DELETE FROM every_dollar_lines")
    conn.executemany(f"INSERT INTO every_dollar_lines ({', '.join(LINE_COLUMNS)}) VALUES ({', '.join('?' * len(LINE_COLUMNS))})",
                     (tuple(int(g[k]) if k == "facility" else g[k] for k in LINE_COLUMNS) for g in a["gap_lines"]))
    gap: dict[tuple, list] = {}
    payers: dict[str, list] = {}
    for g in a["gap"]:
        v = (g["n"], g["cents"], g["value_cents"], g["unsized_n"], g["unsized_cents"])
        _add5(gap.setdefault((g["part"], bool(g["facility"]), g["deadline"]), [0] * 5), v)
        if g["deadline"] in OPEN_DEADLINES and not g["facility"]:
            _add5(payers.setdefault(g["payer_group"] or "Unknown", [0] * 5), v)
    at = _now()
    out = {"version": a["version"], "rules": DETECT_VERSION, "today": a["today"], "at": at, "run_id": run_id, "ema_as_of": a["ema_as_of"],
           "seconds": a["seconds"], "off": a["checks"], "services": list(a["charges"]["services"]), "remits": {k: list(v) for k, v in a["remits"].items()},
           "places": {k: list(v) for k, v in a["places"].items()}, "no_answer": {k: list(v) for k, v in a["no_answer"].items()},
           "open": [[*k, *v] for k, v in sorted(a["open"].items())], "proved": [[*k, *v] for k, v in sorted(a["proved"].items())],
           "gap": [[*k, *v] for k, v in sorted(gap.items())], "unseen": {k: list(v) for k, v in a["unseen"].items()},
           "never_pays": a["never_pays"][:60], "listed_right": _listed_right(conn)}
    # the surgery center's own claims are counted apart: another business bills them, and its remittances can come elsewhere
    sums = {k: [0] * 5 for k in ("nobody", "nobody_past", "center", "center_past", "to_post", "listed")}
    parts: dict[str, list] = {}
    for (part, asc, when), v in gap.items():
        still = when in OPEN_DEADLINES
        _add5(sums[("center" if asc else "nobody") + ("" if still else "_past")], v)
        if still and not asc:
            _add5(parts.setdefault(part, [0] * 5), v)
            if part == "paid_not_posted":
                _add5(sums["to_post"], v)
    for (_part, holder), v in a["open"].items():
        if holder in ON_LIST:
            _add5(sums["listed"], v)
    out.update(sums)
    week = {"version": a["version"], "rules": DETECT_VERSION, "off": a["checks"], "services": out["services"], **sums, "parts": parts, "payers": payers}
    conn.execute("INSERT OR REPLACE INTO every_dollar_weeks (week, today, at, run_id, figures) VALUES (?, ?, ?, ?, ?)",
                 (_week_of(a["today"]), a["today"], at, run_id, json.dumps(week, sort_keys=True)))
    conn.execute("DELETE FROM every_dollar_weeks WHERE week NOT IN (SELECT week FROM every_dollar_weeks ORDER BY week DESC LIMIT ?)", (WEEKS_KEPT,))
    meta_set(conn, META, out)
    conn.execute("DELETE FROM meta WHERE key = ?", (META_FAILED,))
    conn.commit()
    return out


def for_log(got: dict) -> dict:
    """The run's own totals for its manifest: counts and dollars only."""
    if not got:
        return {}
    return {"seconds": got["seconds"], "services": got["services"][0], "closes": not got["off"], "off": got["off"],
            **{k: dict(zip(("n", "cents", "value_cents", "unsized_n", "unsized_cents"), got[k])) for k in ("nobody", "nobody_past", "center", "listed")}}


def _listed_right(conn: sqlite3.Connection) -> dict:
    """The items on Work now by kind, in dollars, and of them those the newest weekly self-audit sees as settled or worked
    already: {'audit': its day, 'rows': [[category, n, cents, doubtful n, their cents]]}. {} before a first audit."""
    from . import selfcheck as sc
    if not sc._has_table(conn, "findings") or not sc._has_table(conn, "selfcheck_audits"):
        return {}
    r = conn.execute("SELECT audit_id, today FROM selfcheck_audits ORDER BY at DESC, rowid DESC LIMIT 1").fetchone()
    if not r:
        return {}
    doubt = {x for x, in ed._read(conn, "SELECT finding_id FROM selfcheck_audit_items WHERE audit_id = ? AND list = 'wasted'", (r[0],))}
    by: dict[str, list] = defaultdict(lambda: [0, 0, 0, 0])
    for it in sc._work_now_money(conn):
        cents = int(it.get("shortfall_cents") or 0) or max(0, int(it.get("expected_cents") or 0) - int(it.get("paid_cents") or 0))
        v = by[str(it.get("category"))]
        v[0] += 1
        v[1] += cents
        if it["finding_id"] in doubt:
            v[2] += 1
            v[3] += cents
    return {"audit": r[1], "rows": [[k, *v] for k, v in sorted(by.items(), key=lambda kv: -kv[1][1])]}


# ------------------------------------------------------------------------------------------------------ what was kept
def saved(conn: sqlite3.Connection) -> dict:
    from .selfcheck import meta_get
    got = meta_get(conn, META)
    return got if isinstance(got, dict) else {}


def weeks(conn: sqlite3.Connection, n: int = WEEKS_SHOWN) -> list[dict]:
    """The last run of each week, oldest first."""
    from .selfcheck import _has_table
    if not _has_table(conn, "every_dollar_weeks"):
        return []
    got = ed._read(conn, "SELECT week, today, at, figures FROM every_dollar_weeks ORDER BY week DESC LIMIT ?", (int(n),)).fetchall()
    return [dict(json.loads(f), week=w, today=t, at=at) for w, t, at, f in reversed(got)]


# ----------------------------------------------------------------------------------------------------- in plain words
def _day(iso: Any) -> str:
    try:
        d = date.fromisoformat(str(iso)[:10])
    except ValueError:
        return ""
    return f"{d:%b} {d.day}, {d.year}"


def _n(n: int, one: str = "service") -> str:
    return f"{n:,} {one if n == 1 else one + 's'}"


def worth(v: list, *, one: str = "service") -> str:
    """A figure of the gap in words: its services, what they are worth at the payer's usual price, and those with no usual
    price by their charge, never as $0."""
    n, _cents, value, un, uc = (int(x or 0) for x in v)
    if not n:
        return "nothing"
    if un >= n:
        return f"{_n(n, one)} with no usual price on file ({ed.usd(uc)} charged)"
    rest = f", and {_n(un, one)} with no usual price on file ({ed.usd(uc)} charged)" if un else ""
    return f"{ed.usd(value)} on {_n(n - un, one)}{rest}"


def nobody_words(s: dict) -> str:
    """What nobody is working, and how much of it is paid already and only has to be posted."""
    post = s["to_post"]
    return worth(s["nobody"]) + (f" ({ed.usd(post[2])} of it is paid already and has to be posted in EMA)" if post[0] and post[0] < s["nobody"][0] else
                                 " (paid already: it has to be posted in EMA)" if post[0] else "")


def off_words(off: dict) -> str:
    return "; ".join(f"{CLOSES.get(k, k)}: {ed.usd(int(v))}" for k, v in sorted(off.items()))


# the check's own short reasons, in words
REASON_WORDS = {"PLB": "taken out of a later check", "reversal": "the payer reversed the claim", "whole": "none of the payment is posted",
                "in part": "part of the payment is posted"}


def reason_words(reason: Any) -> str:
    """The payer's reason code in words; a reason in words already is itself."""
    from .codes import CARC
    r = str(reason or "")
    if r in REASON_WORDS:
        return REASON_WORDS[r]
    group, _, code = r.partition("-")
    return CARC.get(code, "") if len(group) == 2 and code else ""


def _grown(conn: sqlite3.Connection) -> dict | None:
    """What this week's last run shows against the week before it (the newest earlier one on file)."""
    got = weeks(conn, 2)
    if len(got) < 2:
        return None
    was, now = got
    more, before = now["nobody"][2] - was["nobody"][2], was["nobody"][2]
    n_more, n_before = now["nobody"][3] - was["nobody"][3], was["nobody"][3]
    dollars = more >= GROWN_CENTS and more >= GROWN_SHARE * before
    # services with no usual price have no dollars to compare: by their charge
    charge = now["nobody"][4] - was["nobody"][4]
    unsized = n_more > 0 and charge >= 10 * GROWN_CENTS and n_more >= GROWN_SHARE * n_before
    if not (dollars or unsized):
        return None
    payers = []
    for who, v in now["payers"].items():
        old = was["payers"].get(who) or [0] * 5
        payers.append((v[2] - old[2] if dollars else v[4] - old[4], v[0] - old[0], who))
    payers = [p for p in sorted(payers, key=lambda p: (-p[0], p[2])) if p[0] > 0][:4]
    return {"was": was, "now": now, "cents": more if dollars else charge, "sized": dollars, "payers": payers,
            "rules": was.get("rules") != now.get("rules") or was.get("version") != now.get("version")}


def alert_candidates(conn: sqlite3.Connection) -> list[dict]:
    """EVERY_DOLLAR: an account that does not close to the cent (until it does), and the money nobody is working having
    grown since the week before (one a week, cleared when it is back down). Payers, counts and dollars only."""
    s, out = saved(conn), []
    if s.get("off"):
        out.append({"kind": "EVERY_DOLLAR", "severity": "high", "key": ("EVERY_DOLLAR", "off"), "payer_group": None, "n": len(s["off"]),
                    "cents": sum(abs(int(v)) for v in s["off"].values()), "title": f"Every dollar on the remittances: not all of it adds up ({off_words(s['off'])})",
                    "detail": {"note": "The check that puts every charge and payment in one place found money it cannot place. Nothing is hidden: "
                                       "Results shows it. Download the diagnostic bundle from the Data tab for the maintainer."}})
    g = _grown(conn)
    if g:
        who = "; ".join(f"{p}: {ed.usd(c)}{'' if g['sized'] else ' charged'} more, on {n:,} more services" if n > 0 else
                        f"{p}: {ed.usd(c)}{'' if g['sized'] else ' charged'} more" for c, n, p in g["payers"])
        out.append({"kind": "EVERY_DOLLAR", "severity": "medium", "key": ("EVERY_DOLLAR", "grew", g["now"]["week"]), "payer_group": None,
                    "n": g["now"]["nobody"][0], "cents": g["cents"],
                    "title": f"Money nobody is working grew by {ed.usd(g['cents'])}{'' if g['sized'] else ' of charges with no usual price'} since the week before: "
                             f"now {worth(g['now']['nobody'])}",
                    "detail": {"note": f"{'Where: ' + who + '. ' if who else ''}"
                                       f"{'RemitWatch counts by other rules than the week before, which can be why. ' if g['rules'] else ''}"
                                       "Results, Every dollar on your remittances, lists each service."}})
    return out


def _nobody_sentences(s: dict) -> str:
    """The same figures as nobody_words, each in a short sentence of its own: Today has one line for them."""
    n, _cents, value, un, uc = (int(x or 0) for x in s["nobody"])
    out = [f"Nobody is working {ed.usd(value)} on {_n(n - un)}." if n > un else
           f"Nobody is working {_n(un)} with no usual price on file ({ed.usd(uc)} charged)."]
    if un and n > un:
        out.append(f"{un:,} more {'service has' if un == 1 else 'services have'} no usual price on file ({ed.usd(uc)} charged).")
    post = s["to_post"]
    if post[0]:
        out.append(f"{ed.usd(post[2]) + ' of it' if post[0] < n else 'It'} is paid already and has to be posted in EMA.")
    return " ".join(out)


def home_line(conn: sqlite3.Connection, today: str) -> dict | None:
    """Today's one line; None before a first run."""
    s = saved(conn)
    if not s:
        return None
    day = f"Every dollar checked {_day(s['today'])}"
    if s["off"]:
        text = f"{day}. Not all of it adds up ({off_words(s['off'])}). See where."
    elif s["nobody"][0]:
        text = f"{day}. {_nobody_sentences(s)} See it."
    else:
        text = f"{day}. Each one has its place, and none is left that nobody is working."
    old = _old(s, today)
    return {"text": f"{text} {old}" if old else text, "nobody_cents": s["nobody"][2], "nobody_n": s["nobody"][0], "closes": not s["off"], "today": s["today"]}


def _old(s: dict, today: str) -> str:
    try:
        n = (date.fromisoformat(today[:10]) - date.fromisoformat(s["today"])).days
    except (TypeError, ValueError):
        return ""
    return f"These figures are {n} days old." if n >= STALE_DAYS else ""


# ------------------------------------------------------------------------------------------------------------ the page
def page(conn: sqlite3.Connection, today: str) -> dict:
    """The Results panel: does every account close, where the charges went, the money that needs someone by who holds it,
    what nobody is working by payer and reason, week by week, and how complete the lists are. Counts and dollars only."""
    from . import runtime
    from .selfcheck import meta_get
    s, failed = saved(conn), meta_get(conn, META_FAILED) or {}
    if not s:
        said = ("This check runs on the server, after each analysis: open the server's site to see it." if runtime.serverless() else
                "This check has not run yet. It runs by itself after the next analysis.")
        return {"ready": False, "text": said + (" The last run did not finish." if failed else "")}
    n, charged = s["services"]
    held: dict[str, dict[str, list]] = defaultdict(lambda: defaultdict(lambda: [0] * 5))
    for part, holder, *v in s["open"]:
        to = "listed" if holder in ON_LIST else "decided" if holder in DECIDED else "past" if holder == "expired" else "unchecked"
        _add5(held[part][to], v)
    for part, _why, *v in s["proved"]:
        _add5(held[part]["explained"], v)
    for part, asc, when, *v in s["gap"]:
        _add5(held["center" if asc else part]["nobody" if when in OPEN_DEADLINES else "past"], v)
    labels = {**ed.OPEN_PARTS, "center": "The surgery center's own claims, with no item (counted apart: its remittances can come another way)"}
    parts = [dict({k: held[p].get(k, [0] * 5) for k in ("listed", "decided", "explained", "past", "unchecked", "nobody")}, part=p, label=label)
             for p, label in labels.items() if p in held]
    explained: dict[str, list] = {}
    for _part, why, *v in s["proved"]:
        _add5(explained.setdefault(why, [0] * 5), v)
    rows, more = gap_rows(conn)
    wk = weeks(conn)
    for i, w in enumerate(wk):
        w["rules_changed"] = bool(i) and (wk[i - 1].get("rules"), wk[i - 1].get("version")) != (w.get("rules"), w.get("version"))
    silent = [{"label": label, "n": s["no_answer"][k][0], "cents": s["no_answer"][k][1]} for k, label in NO_REMIT.items() if s["no_answer"].get(k, (0, 0))[1]]
    lead = [f"{_n(n)} on your remittances, {ed.usd(charged)} billed" + (f", and {_n(sum(x['n'] for x in silent))} billed that no remittance "
            f"answers, {ed.usd(sum(x['cents'] for x in silent))}." if silent else ".")]
    lead.append("Every account closes to the cent: the checks, the charges, where each charge went, and the payments." if not s["off"] else
                f"This does not add up, and is shown instead of dropped: {off_words(s['off'])}.")
    notes = [x for x in (_old(s, today), f"The last run, on {_day(failed.get('today'))}, {'took too long and was stopped' if failed.get('too_long') else 'did not finish'}: "
                         "these are the figures of the run before it." if failed else "") if x]
    return {"ready": True, "today": s["today"], "at": s["at"], "ema_as_of": s["ema_as_of"], "closes": not s["off"], "lead": lead, "notes": notes,
            "nobody": s["nobody"], "nobody_words": nobody_words(s), "past": s["nobody_past"], "past_words": worth(s["nobody_past"]),
            "where": [{"label": label, "n": sum(s["places"].get(k, (0, 0))[0] for k in ks), "cents": sum(s["places"].get(k, (0, 0))[1] for k in ks),
                       "of": [{"label": ed.PLACES[k], "n": s["places"][k][0],
                               "cents": s["places"][k][1]} for k in ks if s["places"].get(k, (0, 0))[0]]} for label, ks in WHERE],
            "no_remit": silent,
            "parts": parts, "explained": [{"why": ed.PROVED.get(k, k), "figure": v} for k, v in sorted(explained.items(), key=lambda kv: -kv[1][1])],
            "rows": rows, "rows_more": more, "weeks": [{k: w[k] for k in ("week", "today", "nobody", "nobody_past", "listed", "rules_changed")} for w in wk],
            "shares": shares(s), "listed_right": right(s)}


def gap_rows(conn: sqlite3.Connection, limit: int = ROWS_SHOWN) -> tuple[list[dict], int]:
    """What nobody is working by part, payer, reason, deadline and place of care, the most money first (the surgery center's
    own claims after the practice's), and how many more rows there are."""
    from .selfcheck import _has_table
    if not _has_table(conn, "every_dollar_lines"):
        return [], 0
    got = ed._read(conn, """SELECT part, payer_group, reason, deadline, facility, COUNT(*), SUM(cents), SUM(COALESCE(value_cents, 0)),
                                   SUM(value_cents IS NULL), SUM(CASE WHEN value_cents IS NULL THEN cents ELSE 0 END), MIN(last_day)
                            FROM every_dollar_lines GROUP BY 1, 2, 3, 4, 5""").fetchall()
    got.sort(key=lambda r: (bool(r[4]), r[3] not in OPEN_DEADLINES, -r[7], -r[6], str(r[0]), str(r[1]), str(r[2])))
    out = [{"part": p, "label": ed.OPEN_PARTS.get(p, p), "payer_group": g, "reason": r, "reason_words": reason_words(r), "what_to_do": what_to_do(p, r, d),
            "deadline": d, "deadline_words": ed.DEADLINES.get(d, d), "facility": bool(f), "figure": [n, c, v, un, uc], "first_day": last}
           for p, g, r, d, f, n, c, v, un, uc, last in got[:limit]]
    return out, max(0, len(got) - limit)


def lines(conn: sqlite3.Connection, *, part: str, payer: str | None, reason: str | None, deadline: str, facility: bool, page: int = 0, per: int = 50,
          show_phi: bool = False) -> dict:
    """The services behind one row of gap_rows, the most money first: payer, code, month of service, dollars, last day. The
    claim's number, its day of service and what opens it only where the site shows names."""
    from .selfcheck import _has_table
    if not _has_table(conn, "every_dollar_lines"):
        return {"n": 0, "page": 0, "per": per, "items": []}
    where = "part = ? AND payer_group IS ? AND reason IS ? AND deadline = ? AND facility = ?"
    args = (part, payer, reason, deadline, int(facility))
    n = conn.execute(f"SELECT COUNT(*) FROM every_dollar_lines WHERE {where}", args).fetchone()[0]
    items = []
    for bill, ck, link, svc, code, cents, value, last, ema in ed._read(
            conn, f"""SELECT bill, claim_key, link, svc, code, cents, value_cents, last_day, ema FROM every_dollar_lines WHERE {where}
                      ORDER BY COALESCE(value_cents, 0) DESC, cents DESC, line_no LIMIT ? OFFSET ?""", (*args, int(per), int(page) * int(per))).fetchall():
        row = {"code": code, "month": str(svc or "")[:7], "cents": cents, "value_cents": value, "last_day": last, "ema": ema}
        if show_phi:
            known = bill and not str(bill).startswith(("claim:", "link:"))
            row.update(service_date=str(svc or "")[:10] or None, claim_id=bill if known else None, ema_claim=link,
                       opens=bool(known and (ck or _in_exports(conn, bill))))
        items.append(row)
    return {"n": n, "page": page, "per": per, "items": items, "label": ed.OPEN_PARTS.get(part, part), "reason_words": reason_words(reason),
            "what_to_do": what_to_do(part, reason, deadline)}


def lines_csv(conn: sqlite3.Connection, *, part: str, payer: str | None, reason: str | None, deadline: str, facility: bool, show_phi: bool = False) -> str:
    """One row's services as a list a biller works from, the most money first: the claim (only where the site shows names),
    the service, what it is worth, its last day and what to do. No item can be made here: only detection's rules make one."""
    import csv
    import io
    from .results import _csv_safe, _dollars
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([*(("Claim", "EMA claim") if show_phi else ()), "Payer", "Service", "Code", "Worth", "Billed", "Last day", "In EMA", "What happened",
                "Reason", "What to do"])
    page, n = 0, None
    while n is None or page * 500 < n:
        got = lines(conn, part=part, payer=payer, reason=reason, deadline=deadline, facility=facility, page=page, per=500, show_phi=show_phi)
        n, page, said = got["n"], page + 1, got.get("reason_words")
        for x in got["items"]:
            w.writerow([*((x["claim_id"] or "", x["ema_claim"] or "") if show_phi else ()), _csv_safe(payer), x.get("service_date") or x["month"], x["code"],
                        "" if x["value_cents"] is None else _dollars(x["value_cents"]), _dollars(x["cents"]), x["last_day"] or ed.DEADLINES.get(deadline),
                        x["ema"], got["label"], _csv_safe(f"{reason or ''}{': ' + said if said else ''}"), got["what_to_do"]])
    return buf.getvalue()


def _in_exports(conn: sqlite3.Connection, bill: str) -> bool:
    """Whether the claim's own page can open a claim no remittance answers: EMA's exports name it."""
    from .selfcheck import _has_table
    return _has_table(conn, "ema_rows") and conn.execute("SELECT 1 FROM ema_rows WHERE claim_id >= ? AND claim_id < ? LIMIT 1",
                                                         (bill, bill + "\uffff")).fetchone() is not None


# what a person does with a service of each part that no item holds: look, then work it in EMA or with the payer
WHAT_TO_DO = {
    "refused": "Read the payer's reason. If the claim can be corrected or appealed, do it before the last day; if not, write it off in EMA with a note.",
    "taken_back": "Check why the payer took the payment back. If it should stand, dispute it before the last day.",
    "taken_unfiled": "The first payment is older than the remittances on file. Check in EMA what it was for, and whether taking it back is right.",
    "lowered": "The payer took its payment back and paid less. Check the new price against the first one, then ask for a reopening.",
    "short": "The plan paid less than it usually pays for this code. Check the contract's price, then ask the payer to pay the difference.",
    "put_on_patient": "The payer refused it and made it the patient's bill. Check the reason before the patient is billed: if the payer should pay, correct or appeal it.",
    "share_unasked": "Bill the second insurer for the share the first one left.",
    "share_refused": "Read the second insurer's reason, then correct or appeal it. A patient with Medicaid may not be billed for it.",
    "share_taken": "Ask the second insurer why it took its payment back. If that is wrong, dispute it before the last day. If it is right, bill the patient, but never one with Medicaid.",
    "paid_not_posted": "The payer has paid it. Post the payment in EMA from the remittance.",
    "no_answer": "Look the claim up with the payer. If it was never received, send it again before the last day.",
    "no_answer_closed": "EMA shows it closed with no payer's answer on file. Check why, and send the claim again if it was never answered.",
    "refused_on_paper": "EMA shows the refusal and no remittance is on file. Read the paper answer, then correct or appeal it.",
}
# ... and where the reason says more than the part does
WHAT_TO_DO_FOR = {
    ("taken_back", "PLB"): "The payer kept it out of a later check. Ask the payer which letter or review it was for. If the payment was right, dispute it before the last day.",
    ("refused", "B13"): "The payer says it paid this before. Find that payment. If there is none, ask the payer for its check number, or appeal.",
    ("refused", "181"): "The payer says the code was not valid on that day. Check the code for the day of service, then send a corrected claim.",
    ("refused", "22"): "The payer says another insurer pays first. Ask the patient which one, bill that insurer, and do not bill the patient yet.",
    ("refused", "227"): "The payer waits for an answer from the patient. Call the patient, then ask the payer to work the claim again.",
    ("refused", "19"): "The payer says workers' compensation pays for it. Ask the patient whether it was a work injury, then tell the payer it was not, or bill that insurer.",
    ("refused", "20"): "The payer says somebody's liability insurance pays for it. Ask the patient about the injury, then tell the payer, or bill that insurance.",
    ("refused", "21"): "The payer says the car's insurance pays for it. Ask the patient whether it was a car accident, then tell the payer it was not, or bill that insurance.",
    ("refused", "32"): "The payer does not hold the patient as an eligible dependent. The member who holds the policy has to send it the form, or the patient has another plan.",
    ("put_on_patient", "119"): "The payer says the plan's limit for this service is used up. Check the count and the dates; appeal if it is wrong, or bill the patient if it is right.",
    ("share_unasked", "sent on by the first insurer, no answer"): "The first insurer sent the claim on and the second one never answered. Look it up with the second insurer, and "
                                                                  "bill it yourself if it has no claim.",
    ("share_unasked", "claim sent, no answer"): "The second insurer was billed and never answered. Look the claim up with it, and send it again if it has none.",
    ("no_answer", "billed in EMA, no claim file"): "No claim file shows it went out. Check in EMA whether it was sent, and send it before the last day.",
    ("no_answer", "the payer's answer leaves the line out"): "The payer answered the rest of the claim and said nothing of this line. Ask the payer about it, and send a corrected "
                                                             "claim if it never saw the line.",
    ("no_answer", "EMA calls it denied or closed, no answer on file"): "EMA shows it denied or closed, and no remittance says so. Find the payer's answer, then correct it, appeal it "
                                                                       "or send it again.",
}
TOO_LATE = "Every deadline has passed. Look at it only to see why it was missed, then write it off in EMA with a note."


def what_to_do(part: str, reason: Any, deadline: str | None = None) -> str:
    """The next step for the services of one row: by the reason where it names a step of its own, else by the part. Past
    every deadline there is one step left, but for money the payer paid already (it only has to be posted)."""
    if deadline == "past" and part != "paid_not_posted":
        return TOO_LATE
    r = str(reason or "").removeprefix("nothing judged it: ")
    group, _, code = r.partition("-")
    return WHAT_TO_DO_FOR.get((part, r)) or (WHAT_TO_DO_FOR.get((part, code)) if len(group) == 2 else None) or WHAT_TO_DO.get(part, "")


def shares(s: dict) -> list[dict]:
    """How complete the lists are, by part, in dollars at the payers' usual prices: what items hold that can still be worked
    or a person decided, over that and what nobody is working. None where a part has no dollars to measure."""
    held: dict[str, list] = defaultdict(lambda: [0, 0])
    for part, holder, *v in s["open"]:
        if holder in (*ON_LIST, "accepted"):
            held[part][0] += v[2]
    for part, asc, when, *v in s["gap"]:
        if when in OPEN_DEADLINES and not asc:
            held[part][1] += v[2]
    out = []
    for part, label in ed.OPEN_PARTS.items():
        a, b = held.get(part, (0, 0))
        if a or b:
            out.append({"part": part, "label": label, "held_cents": a, "nobody_cents": b, "pct": int(100 * a / (a + b))})
    a, b = sum(v[0] for v in held.values()), sum(v[1] for v in held.values())
    if a + b:
        out.append({"part": "all", "label": "All of it", "held_cents": a, "nobody_cents": b, "pct": int(100 * a / (a + b))})
    return out


def right(s: dict) -> dict:
    """How right Work now is, by kind, in dollars: the items the newest weekly self-audit sees no sign of being settled or
    worked on. Its rules' word, not a person's: the page says so."""
    from .alerts import SWING_CATEGORY_LABELS
    got = s.get("listed_right") or {}
    return {"audit": got.get("audit"), "rows": [
        {"category": k, "label": SWING_CATEGORY_LABELS.get(k, k.replace("_", " ").capitalize()), "n": n, "cents": c, "doubt_n": dn, "doubt_cents": dc,
         "pct": int(100 * (c - dc) / c) if c else None} for k, n, c, dn, dc in got.get("rows") or []]}
