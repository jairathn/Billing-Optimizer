"""Claims listed only because nothing came back: whether the files on hand could have shown the answer.

"No answer came" is a fact only where a report that would show the answer runs past the day the answer was due. Before that day is on
file the claim may have been paid weeks ago, and a biller sent to chase it wastes the call. EMA's own reports are the ones that tell:
the remittances alone miss 37 in 100 of the second payers' payments EMA had posted by day 45, 36 in 100 of the answers to claims
sent again and 10 in 100 of the answers to first claims, and the claim files show only 40 in 100 of the bills sent to a second payer
(measured on 28 and 29 Dec 2026, when 535 of 2,471 rows of the billers' list rested on answers due after EMA's last report). Of the
claims a first payer had forwarded with nothing back by day 10, 77 in 100 were answered by day 45.

So such an item is work once EMA's reports run to the day its answer was due and show nothing. Until then it cannot be checked: it
leaves Work now with its dollars showing (rule RULE), and the next run after newer reports are loaded closes it or lists it. Two weeks
before its last day it is listed whatever the reports show, and its step says to look in EMA first. Only the automatic states that rest
on silence are read here: a refusal, a payment, a takeback or a person's own mark is an answer, never silence.

A claim in EMA's print batch is read the same way. Some payers' claims normally sit there for weeks before the practice prints them
(measured from EMA's own report, payer by payer: measure), and a claim younger than that when EMA last showed it is not stuck."""
from __future__ import annotations

import json
import sqlite3
from typing import Any

from . import runlog, unanswered, usual_limit

RULE = "cant_check_files_end"
BATCH_WAIT = "print_batch_usual"        # still inside the time its payer's claims usually sit in the batch
LEAD = "A newer EMA report is needed"   # the Results tab groups what cannot be checked by the words before the first colon
STEP = ("Leave it for now: once EMA's newer Production and A/R reports are loaded (Data tab), RemitWatch closes it or puts it back on the "
        "list. If it cannot wait, open the claim in EMA and look for the answer first.")

# the print batch: 14-day bands of the visits' age when EMA's report was made, and the share of them still in the batch
BATCH_KEY = "states:print_batch"
SERVICE_DAYS = 35         # an export of Production by Service Date comes once a month (uploads.EXPORTS), with a few days' grace
BAND_DAYS, MIN_VISITS, STILL_IN, BATCH_MAX = 14, 20, 0.05, 70

# what was due by the day, by the kind of silence: its words before "was due by" and what may have happened since
ANSWER, POSTING, CHECK, DAY = "answer", "posting", "check", "day"
DUE_WORDS = {ANSWER: ("its answer", "it may have come since", "so the answer may be posted there"),
             POSTING: ("its posting", "it may be posted by now", "so it may be posted by now"),
             CHECK: ("its next check", "it may have been worked since", "so it may have been worked since"),
             DAY: ("that day", "it may have been worked since", "so it may have been worked since")}      # (the day itself is named already)

# the rules that list a second payer's share, or a claim no payer answered, because nothing came back by a day
_SHARE_RULES = ("open", "open_late", usual_limit.RULE, "note_unread", "second_claim_not_seen", "second_skips_deductible", "second_needs_new_answer")
_CLAIM_RULES = ("open", "open_late", usual_limit.RULE, "note_unread")


# ------------------------------------------------------------------------------------------------- the print batch
def measure(conn: sqlite3.Connection) -> dict:
    """{payer group: days}: how long the group's claims usually sit in EMA's print or sending batch after their first charge
    posting, from EMA's newest word on every visit: the end of the last 14-day band, counted from the first one without a gap, in which
    more than 5 in 100 visits were still there. Only the groups for which that is more than one band. Visits older than BATCH_MAX days are
    not read, so a batch nobody prints any more is still listed."""
    from . import states as S
    need = {"payer_group", "link", "svc", "as_of", "status", "first_charge_posted"}
    if not S._table(conn, "ema_lines") or not need <= S._cols(conn, "ema_lines"):
        return {}
    seen: dict[Any, dict[int, list[int]]] = {}
    for grp, band, visits, held in conn.execute(
            """SELECT g, CAST((julianday(seen) - julianday(since)) / ? AS INTEGER), COUNT(*), SUM(held)
               FROM (SELECT payer_group g, link, svc, substr(MAX(as_of), 1, 10) seen, substr(MIN(COALESCE(first_charge_posted, svc)), 1, 10) since,
                            MAX(CASE WHEN status LIKE '%batch%' OR status LIKE '%print%' THEN 1 ELSE 0 END) held
                     FROM ema_lines WHERE svc IS NOT NULL AND as_of IS NOT NULL GROUP BY payer_group, link, svc)
               WHERE since <= seen AND julianday(seen) - julianday(since) < ? GROUP BY 1, 2""", (BAND_DAYS, BATCH_MAX)):
        if grp:
            seen.setdefault(grp, {})[int(band)] = [int(visits), int(held or 0)]
    out = {}
    for grp, bands in seen.items():
        n = 0
        while n in bands and bands[n][0] >= MIN_VISITS and bands[n][1] > STILL_IN * bands[n][0]:
            n += 1
        if n > 1:
            out[grp] = n * BAND_DAYS
    return out


def save(conn: sqlite3.Connection) -> int:
    """Keep the measure in meta, once a run (the pages and the dashboard's copy read it). The number of groups measured."""
    got = measure(conn)
    conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (BATCH_KEY, json.dumps(got, sort_keys=True)))
    conn.commit()               # (at once: a person's press waits for nothing while the states are decided)
    return len(got)


def usual(conn: sqlite3.Connection) -> dict:
    """The measure the last run kept (save), else worked out here (a store no run has read since this rule came)."""
    from . import states as S
    got = S._meta(conn, BATCH_KEY, None)
    if isinstance(got, dict):
        return got
    try:
        return measure(conn)
    except sqlite3.Error as exc:
        runlog.caught(exc, "silence:measure", level="warning")
        return {}


# ------------------------------------------------------------------------------------------------- what was awaited
def mark(res: dict, rule: str, due: str | None, said: str, kind: str = ANSWER) -> dict:
    """Put on a state that says "nothing came by <day>", right after it is decided: the day the answer was due, what was asked and when, and
    what was due (`kind`: DUE_WORDS). It counts only while `rule` decides the item (awaited): a bill to the patient may come out as another
    state, and a later step may decide it again. Never put on a state that rests on an answer. Returns `res`."""
    if due:
        res["nothing_by"] = {"rule": rule, "due": str(due)[:10], "said": str(said).strip().rstrip(".;,"), "kind": kind}
    return res


def reaches(fx: dict) -> str | None:
    """The day EMA's reports on file run to for the item's own service, or None where they cannot tell (no report on file, or an older
    visit no report covers: read as before). The newest Production report that holds its line or covers its date of service, carried on by
    the reports exported by posting date that follow it without a gap, and the newest A/R that shows its line. A visit after every
    report's end is reached by none: the reports end before it."""
    from . import states as S
    svc = str(fx["item"].get("service_date") or "")[:10]
    boxes = (fx.get("ctx") or {}).get("boxes") or []
    ema = (fx.get("ema") or {}).get("lines") or []
    days = [str(x.get("as_of") or "")[:10] for x in ema]
    days += [str(a.get("as_of") or "")[:10] for a in fx.get("ar") or [] if (a.get("balance") or 0) > 0]
    days += [str(b.get("as_of") or "")[:10] for b in boxes
             if b.get("scope") != "posted" and svc and str(b.get("svc_lo") or "") <= svc <= str(b.get("svc_hi") or "")]
    seen = max((d for d in days if d), default="")
    for b in sorted((b for b in boxes if b.get("scope") == "posted"), key=lambda b: str(b.get("posted_lo") or "")):
        lo, end = str(b.get("posted_lo") or "")[:10], str(b.get("as_of") or "")[:10]
        if end > seen and (not lo or lo <= svc or (seen and lo <= (S._add(seen, 1) or ""))):
            seen = end
    if seen:
        return seen
    newest = max((str(b.get("as_of") or "")[:10] for b in boxes), default="")
    return newest if newest and svc > newest else None


def _share(fx: dict, res: dict) -> dict | None:
    """The day a second payer's own answer was due on the share the first payer left."""
    from . import second_payer as sp, states as S
    f, rule = fx["item"], res.get("rule")
    if rule not in _SHARE_RULES or (rule == sp.SKIPS and (res.get("skips") or {}).get("by") != "bill"):
        return None
    name, first = S.second_payer_named(fx)[0], S.first_words(f)
    if rule == "second_needs_new_answer":
        since = str(f.get("payment_date") or "")[:10]
        return {"due": S._add(since, S.FORWARD_WAIT_DAYS), "said": f"{first} answered again on {S.day(since)}, and {name} owes a new answer"} if since else None
    asked = sp.asked(fx, res)
    if asked and asked[0]:
        way = sp.way_of(fx)
        wait = max(S.FORWARD_WAIT_DAYS, int(way["days"]) if way and way["paper"] else 0)
        return {"due": S._add(asked[0], wait),
                "said": f"{first} sent the claim on to {name} on {S.day(asked[0])}" if asked[1] else f"{name} was billed on {S.day(asked[0])}"}
    since = S._first_share_day(fx)
    return {"due": S._add(since, S.SECOND_BILL_DAYS), "said": f"{first} left this share to {name} on {S.day(since)}"} if since else None


def _claim(fx: dict, res: dict) -> dict | None:
    """The day the payer's answer was due on a claim no payer answered. None where EMA itself says it was answered or refused, or holds its
    charge with no claim: that waits for a claim, not for an answer."""
    from . import states as S
    from .detect import NO_ANSWER_DAYS
    f = fx["item"]
    if res.get("rule") not in _CLAIM_RULES or unanswered.held_word(f) or unanswered.answered_in_ema(f) or unanswered.in_ema_now(f):
        return None
    ev, svc = S._ev(f), str(f.get("service_date") or "")[:10]
    sent = str(ev.get("sent") or "")[:10]
    due = str(ev.get("answer_due") or "")[:10] or S._add(sent or svc, NO_ANSWER_DAYS)
    who = unanswered._payer(f)
    return {"due": due, "said": f"the claim went to {who} on {S.day(sent)}" if sent else f"the visit of {S.day(svc)} was billed to {who}"} if due else None


def _batch(fx: dict) -> dict | None:
    """A first claim EMA last showed in its print or sending batch, of a payer whose claims usually sit there for weeks: the day it would
    have left the batch, and the day of EMA's word on it. None for any other claim, and where the batch was never measured."""
    from . import states as S
    f = fx["item"]
    ev = S._ev(f)
    days = ((fx.get("ctx") or {}).get("in_batch") or {}).get(f.get("payer_group"))
    kind = unanswered.batch_of(f)
    if not kind or not days or ev.get("first_answered"):
        return None
    posted = str(ev.get("entered_on") or ev.get("since") or ev.get("charged") or "")[:10]
    since = posted or str(ev.get("sent") or f.get("service_date") or "")[:10]       # (the weekly exports give no posting day: the bill's, or the visit's)
    own = "charges were posted" if posted else "bill was made" if "bill" in str(ev.get("sent_basis") or "") else "visit was"
    seen = str(ev.get("status_as_of") or ev.get("export_as_of") or "")[:10]
    due = S._add(since, int(days)) if since else None
    if not due or not seen:
        return None
    who = unanswered._payer(f)
    return {"due": due, "seen": seen, "batch": kind, "days": int(days), "since": since,
            "said": f"{unanswered._poss(who)} claims usually leave EMA's {kind} batch within {days} days, and this one's {own} on {S.day(since)}"}


def awaited(fx: dict, res: dict) -> dict | None:
    """What an item in Work now is waiting for, where it is listed only because nothing came back: {'due': the day it was due by, 'said': what
    was asked and when, and for a claim in the print batch 'seen', 'batch', 'days'}. None where anything else lists it."""
    f = fx["item"]
    if f.get("signal") in unanswered.SIGNALS and unanswered.batch_of(f):
        return _batch(fx)
    got = res.get("nothing_by")
    if got and got.get("rule") == res.get("rule") and got.get("due"):
        return got
    if f.get("signal") == "SECONDARY_NOT_BILLED":
        return _share(fx, res)
    return _claim(fx, res) if f.get("signal") == "NO_ANSWER" else None


# ------------------------------------------------------------------------------------------------- the state
def hold(fx: dict, res: dict, today: str) -> None:
    """Moves an item listed because nothing came back out of Work now where EMA's reports end before the day the answer was due (`res` is
    changed in place). Never where a person's own mark decides the item (one the run itself started is nobody's decision), and never from
    two weeks before its last day on: then it stays listed, and what it says starts with a look in EMA."""
    from . import states as S
    f = fx["item"]
    if res.get("work_state") != "work_now" or res.get("person"):
        return
    got = awaited(fx, res)
    if not got:
        return
    due, seen = got["due"], got.get("seen") or reaches(fx)
    if not seen or seen >= due or (due > today and not got.get("batch")):
        return
    kind = got.get("kind") or ANSWER
    noun, since, _look = DUE_WORDS[kind]
    ends = f"EMA's reports on file end on {S.day(seen)}"
    if got.get("batch"):
        when, since = f"EMA last showed it there on {S.day(seen)}", "it may have gone out since"
        look = f"its last word here is of {S.day(seen)}, and {since}"
    else:
        when = f"{ends}, before that day" if kind == DAY else f"{noun} was due by {S.day(due)}, and {ends}"
        look = f"its reports here end on {S.day(seen)}, before " + ("that day" if kind == DAY else f"{noun} was due")
    # (past a limit nobody confirmed there is no later day to wait for: it stays listed as on the days before that one)
    late = res.get("late_window") or {}
    last = late["ended"] if late.get("unconfirmed") else S.last_day(S._deadline(f)[0], S.row_legal(f), today, (res.get("last_window") or {}).get("date"))
    back = S._add(last, -S.FOLLOW_UP_MARGIN) if last else None
    row = {"source": "production", "kind": "feed_gap", "date": seen,
           "text": f"{got['said'][:1].upper()}{got['said'][1:]}; {when}"}
    res["silence"] = {"due": due, "seen": seen, "back": back, "batch": got.get("batch"), "kind": kind, "why": "ends_before"}
    res["evidence"] = [row] + list(res.get("evidence") or [])
    if back and today >= back:
        # too near its last day to wait for a report: the work stands, and it starts with a look in EMA
        res["silence"]["why"] = "near"
        was = str(res.get("state_basis") or "").rstrip(" .")
        res["state_basis"] = S._fit(f"{was}. Look in EMA first: {look}", f"{was}. Look in EMA first", was)
        return
    res.pop("bills_patient", None)
    res["appeal_block"] = "waiting"
    if got.get("batch") and due > today and (not back or due <= back):
        res.update(work_state="waiting", rule=BATCH_WAIT, follow_up_on=due,
                   state_basis=S._fit(f"Not late yet: {got['said']}. Check on {S.day(due)}",
                                      f"Not late yet: its payer's claims usually leave EMA's {got['batch']} batch within {got['days']} days. Check on {S.day(due)}"))
        return
    res.update(work_state="cant_check", rule=RULE, follow_up_on=back,
               state_basis=S._fit(f"{LEAD}: {got['said']}; {when}, so {since}", f"{LEAD}: {when}, so {since}"))


def due_of(f: dict) -> str | None:
    """The day the wait of a stored item ended before it was held for a newer report (kept with its trace); None for any other item."""
    if f.get("state_rule") != RULE:
        return None
    try:
        return str((json.loads(f.get("trace") or "{}") or {}).get("due") or "")[:10] or None
    except (TypeError, ValueError, AttributeError) as exc:
        runlog.caught(exc, "silence:due", level="warning")          # a trace nobody can read: counted from the newest activity again
        return None


def live(st: dict) -> bool:
    """Whether an item's money is still to be worked: in Work now or Waiting, or held here until a newer report says (it keeps the amount it
    had on the list, and no second item of the same money comes up in its place)."""
    return st.get("work_state") in ("work_now", "waiting") or st.get("rule") == RULE


def steps(st: dict, facts: str | None = None) -> list[str]:
    """The steps under STEP in the drawer: how to look by hand, and when it comes back by itself."""
    from . import states as S
    back = st.get("follow_up_on")
    return [*([facts] if facts else []),
            "An answer is there: post it or work what it says, then Log what happened. Nothing is there: leave it. The next report will say the "
            "same and put it back on the list.",
            *([f"It is back on the list on {S.day(back)}, two weeks before its last day, whatever the reports show."] if back else [])]


LOOK = "Look at the claim in EMA first: "


def first_look(res: dict) -> str | None:
    """The first step of an item that stays listed near its last day though EMA's reports end before its answer was due; None for any other."""
    from . import states as S
    s = res.get("silence") or {}
    if s.get("why") != "near":
        return None
    noun, _since, look = DUE_WORDS[s.get("kind") or ANSWER]
    return (f"{LOOK}the newest report here is of {S.day(s['seen'])}, "
            + ("and it may have left the batch since." if s.get("batch") else
               f"before {noun}{'' if s.get('kind') == DAY else ' was due'}, {look}."))


# ------------------------------------------------------------------------------------------------- the dollars nobody can check
def held(conn: sqlite3.Connection) -> dict:
    """{'items', 'cents'}: what is held under this rule now, for the banner and the Data tab (blindness is loud: the owner's rule 3)."""
    n, cents = conn.execute("""SELECT COUNT(*), COALESCE(SUM(CASE WHEN shortfall_cents > 0 THEN shortfall_cents ELSE 0 END), 0) FROM findings
                               WHERE work_state = 'cant_check' AND state_rule = ? AND COALESCE(stale, 0) = 0
                                 AND status IN ('open', 'in_progress', 'appealed')""", (RULE,)).fetchone()
    return {"items": int(n), "cents": int(cents)}


def blind_words(conn: sqlite3.Connection) -> dict:
    """held() with the banner's sentence (None with nothing held)."""
    got = held(conn)
    n = got["items"]
    return dict(got, text=(f"{n:,} more item{'s' if n != 1 else ''} (${got['cents'] / 100:,.0f}) {'are' if n != 1 else 'is'} under Can't be checked: "
                           "the answer was due after EMA's reports end, so nobody can tell from here whether it came. They settle "
                           "themselves once newer reports are loaded.") if n else None)


def out_of_sight(conn: sqlite3.Connection, today: str) -> dict:
    """The items to work whose EMA claim only the Production report by Service Date can show as worked, where the newest such export that
    covers the visit is more than a month old: {'items', 'cents', 'since', 'years', 'text'}, or {}. The A/R lists open balances only, and a
    Production export by Posted Date only claims with something new posted: an appeal sent on a claim EMA wrote off is on neither until its
    payer answers. An older year's newest posting can be weeks older than the export, so a file counts as pulled when those that arrived with
    it the same day were. Asked only while the Production report as a whole is fresh: an old one puts every item to work in doubt, and the
    banner says that already."""
    from . import ema_checks as ec, refunds, states as S
    from .detect import owner_work_sql
    if not {"work_state", "state_rule", "ema_link", "service_date"} <= S._cols(conn, "findings") or not S._table(conn, "ema_ar"):
        return {}
    boxes = ec.freshness(conn, today)["boxes"]
    if not boxes:
        return {}
    came = {r[0]: str(r[1] or "")[:10] for r in conn.execute("SELECT file_id, received_at FROM ema_report_files WHERE report = 'production'")}
    ends_of = [(str(b.get("as_of") or "")[:10], came.get(b.get("file_id")), b) for b in boxes]
    spans, first = [], S._add(today, -SERVICE_DAYS) or ""
    for end, day, b in ends_of:
        if end and b.get("scope") != "posted":
            pulled = max([end] + [e for e, d, _b in ends_of if d and d == day and end < e <= (S._add(end, SERVICE_DAYS) or "")])
            spans.append((pulled, end, str(b.get("svc_lo") or ""), str(b.get("svc_hi") or "")))
    n = cents = 0
    ends, years, bare = set(), set(), set()
    for svc, short in conn.execute(f"""SELECT substr(f.service_date, 1, 10), f.shortfall_cents FROM findings f
            WHERE f.work_state = 'work_now' AND COALESCE(f.stale, 0) = 0 AND f.category IN ('denial', 'bundling', 'downcoding', 'underpayment')
              AND NOT {owner_work_sql('f.')} AND NOT {refunds.aside_sql('f.')} AND f.ema_link IS NOT NULL AND f.service_date IS NOT NULL
              AND NOT EXISTS (SELECT 1 FROM ema_ar a WHERE a.link = f.ema_link)"""):
        pulled, end = max(((p, e) for p, e, lo, hi in spans if lo <= svc <= hi), default=(None, None))
        if pulled and pulled >= first:
            continue
        n, cents = n + 1, cents + max(0, int(short or 0))
        years.add(svc[:4])
        (ends if end else bare).add(end or svc[:4])
    if not n:
        return {}
    names = lambda ys: " and ".join(filter(None, (", ".join(sorted(ys)[:-1]), sorted(ys)[-1])))      # noqa: E731
    one, since = n == 1, min(ends, default=None)
    known = f"The newest one on file runs to {S.day(since)}" if since else ""
    none = (f"none covers the visits of {names(bare)}" if since else f"No such report on file covers the visit{'' if one else 's'}") if bare else ""
    return {"items": n, "cents": cents, "since": since, "years": sorted(years),
            "text": f"EMA's A/R does not list the claim{'' if one else 's'} of {n:,} item{'' if one else 's'} to work (${cents / 100:,.0f}): only its "
                    f"Production report by Service Date shows an appeal sent on {'it' if one else 'them'}. {'; '.join(filter(None, (known, none)))}. "
                    f"Pull it by Service Date for {names(years)}{', one file for each year' if len(years) > 1 else ''}."}


def came_due(conn: sqlite3.Connection, today: str) -> int:
    """How many items' own day has come since the day of the last analysis: a wait that ended, or a held item that is back two weeks
    before its last day. An analysis is due then even with no new file: until it runs, the page shows an ended wait as work though no
    newer report says that nothing came."""
    from . import states as S
    row = conn.execute("SELECT started_at FROM detection_runs ORDER BY finished_at DESC, rowid DESC LIMIT 1").fetchone()
    since = S._pday(row[0]) if row else ""
    if not since:
        return 0
    return int(conn.execute("""SELECT COUNT(*) FROM findings WHERE work_state IN ('waiting', 'cant_check') AND COALESCE(stale, 0) = 0
                                 AND status IN ('open', 'in_progress', 'appealed') AND follow_up_on > ? AND follow_up_on <= ?""",
                            (since, today)).fetchone()[0])
