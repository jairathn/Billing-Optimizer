"""
Remittances that never came, said in dollars.

Two shapes, one cause: a payer goes on paying and part of its remittances stops arriving, so nothing on file looks quiet.
  - A day of the week the payer paid on, week after week, carries nothing any more, while its other days go on (days).
  - Most weeks' claims to the payer are answered, and one week's are not, far above its usual share (weeks): the
    remittances that answered them never arrived.
Either is only called missing with the claims to show for it: claims sent to that payer that no remittance answers, or a
fall in the claims it answers a week. A payer that only moved its paying day answers as many claims as before.

Rules only, from the store: the 835s' payment dates, the 837s' sends, EMA's postings. `refresh` saves what `find` says in
the meta table (META) after each analysis; the home screen's data checks (insights) and the alerts read it. Counts, days
and dollars by payer only: no claim, no patient.
"""
from __future__ import annotations

import sqlite3
from collections import Counter, defaultdict
from datetime import date, timedelta
from typing import Any

META = "remits:missing"
VERSION = "2"

HISTORY_WEEKS = 26              # a payer's usual is what the weeks before show, at most this many of them
MIN_WEEKS = 8                   # ... and at least this many: before that nothing is usual
DAY_SHARE = 0.05                # a day of the week carries at least this share of the payer's claims to be missed
DAY_WEEKS = 3                   # ... and has carried none for at least this many weeks the payer paid in
DAY_CHANCE = 0.01               # ... which would be chance less often than this, by how regular the day was
WEEK_SENT, WEEK_SILENT = 10, 3  # a send week is judged from this many claims sent, and this many unanswered
WEEK_POINTS = 0.10              # ... at least this far above the payer's usual unanswered share
WEEK_CHANCE = 0.01              # ... which would be chance less often than this at its usual share, over all the payer's weeks
LEAD_DAYS = 28                  # a payment answers a claim sent up to this many days before it
DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def _add(day: str, n: int) -> str:
    return (date.fromisoformat(day[:10]) + timedelta(days=n)).isoformat()


def _median(xs: list[float]) -> float:
    xs = sorted(xs)
    return xs[len(xs) // 2] if len(xs) % 2 else (xs[len(xs) // 2 - 1] + xs[len(xs) // 2]) / 2


def _paid_days(conn: sqlite3.Connection, today: str) -> dict[tuple, Counter]:
    """{(payer group, kind): {payment date: claims answered that day}}, remittances replaced by a newer copy left out."""
    from .detect import real_day
    from .selfcheck import _group_kind
    out: dict[tuple, Counter] = defaultdict(Counter)
    for name, cfi, day, n in conn.execute(
            """SELECT t.payer_name, cl.claim_filing_indicator, substr(t.payment_date, 1, 10), COUNT(*)
               FROM claims cl JOIN transactions t ON t.transaction_key = cl.transaction_key
               WHERE COALESCE(t.superseded, 0) = 0 AND t.payment_date IS NOT NULL GROUP BY 1, 2, 3"""):
        if real_day(day) and day <= today:
            out[_group_kind(name, cfi)][day] += int(n)
    return out


def stopped_days(days: Counter) -> list[dict]:
    """The days of the week a payer used to pay on and does not any more, or did not for a while: [{'day' (0 is Monday),
    'share' (of its claims, before), 'since' (the first one missed), 'to' (the last one missed; None while it goes on),
    'weeks', 'missed' (the claims its share says would have come)}]. `days`: {payment date: claims}."""
    if not days:
        return []
    weeks: dict[str, Counter] = defaultdict(Counter)
    for day, n in days.items():
        d = date.fromisoformat(day)
        weeks[(d - timedelta(days=d.weekday())).isoformat()][d.weekday()] += n
    end = date.fromisoformat(max(days))
    order = [w for w in sorted(weeks) if date.fromisoformat(w) + timedelta(days=6) <= end or weeks[w][end.weekday()]]
    out = []
    for wd in range(7):
        usual: list[Counter] = []           # the weeks before that say what is usual: never one of a hole
        run: list[str] = []
        for w in [*order, None]:
            here = weeks[w] if w else None
            # the newest week can still end before this day of the week came
            if w and not here[wd] and date.fromisoformat(w) + timedelta(days=wd) > end:
                continue
            if w and not here[wd]:
                run.append(w)
                continue
            hole = _hole(wd, usual, run, weeks) if run else None
            if hole:
                out.append(dict(hole, to=None if w is None else _add(run[-1], wd)))
            else:
                usual += [weeks[x] for x in run]
            run = []
            if w:
                usual.append(here)
                usual = usual[-HISTORY_WEEKS:]
    return out


def _hole(wd: int, usual: list[Counter], run: list[str], weeks: dict[str, Counter]) -> dict | None:
    on = sum(1 for w in usual if w[wd])
    total = sum(sum(w.values()) for w in usual)
    if on < MIN_WEEKS or len(run) < DAY_WEEKS or not total:
        return None
    share = sum(w[wd] for w in usual) / total
    if share < DAY_SHARE or share >= 1 or (1 - on / (len(usual) + 1)) ** len(run) > DAY_CHANCE:
        return None
    return {"day": wd, "share": share, "since": _add(run[0], wd), "weeks": len(run),
            "missed": round(share / (1 - share) * sum(sum(weeks[w].values()) for w in run))}


def _sends(conn: sqlite3.Connection) -> tuple[dict, dict]:
    """The first claim file of each bill to its first payer: {bill: (day, payer group, kind, charge cents, answered)}, a bill
    the practice cancelled left out; and each bill's EMA money from insurers and answers: {bill: (cents, answers)}. A
    payer the 837s name is the group its answers came from (most of the claims sent to that id), else its own name's."""
    from .selfcheck import _cols, _group_kind, _has_table, _link_bills, bill_of
    if not (_has_table(conn, "claims_837")):
        return {}, {}
    said: dict[str, tuple] = {}             # bill -> the group of its first payer's newest answer on file
    seen: set[str] = set()
    for pcn, name, cfi, st in conn.execute(
            """SELECT DISTINCT cl.patient_control_number, t.payer_name, cl.claim_filing_indicator, cl.claim_status_code
               FROM claims cl JOIN transactions t ON t.transaction_key = cl.transaction_key
               WHERE COALESCE(t.superseded, 0) = 0 AND cl.patient_control_number IS NOT NULL"""):
        b = bill_of(pcn)
        seen.add(b)
        if str(st or "") in ("1", "19", "4"):
            said[b] = _group_kind(name, cfi)
    cols = set(_cols(conn, "claims_837"))
    c = lambda name: name if name in cols else "NULL"      # noqa: E731
    first: dict[str, tuple] = {}
    void: dict[str, str] = {}
    last: dict[str, str] = {}
    votes: dict[Any, Counter] = defaultdict(Counter)
    for pcn, on, pid, name, cfi, charge, freq, resp in conn.execute(
            f"""SELECT patient_control_number, substr(COALESCE({c('bht_created')}, ''), 1, 10), {c('payer_id')}, {c('payer_name')},
                       {c('filing_indicator')}, COALESCE({c('total_charge_cents')}, 0), TRIM(COALESCE({c('frequency_code')}, '')),
                       {c('payer_resp')} FROM claims_837 WHERE patient_control_number IS NOT NULL"""):
        b = bill_of(pcn)
        if not on or str(resp or "P").upper() not in ("P", ""):
            continue
        if freq == "8":
            void[b] = max(void.get(b, ""), on)
            continue
        last[b] = max(last.get(b, ""), on)
        who = (pid or "", " ".join(str(name or "").upper().split()))
        if b not in first or on < first[b][0]:
            first[b] = (on, who, cfi, int(charge))
        if b in said:
            votes[who][said[b]] += 1
    out = {}
    for b, (on, who, cfi, charge) in first.items():
        if void.get(b, "") >= last[b]:
            continue
        got = votes.get(who)
        group, kind = got.most_common(1)[0][0] if got else _group_kind(who[1], cfi)
        out[b] = (on, group, kind, charge, b in seen)
    ema: dict[str, list] = {}
    if _has_table(conn, "ema_lines"):
        links = _link_bills(conn)
        for b, link, paid, n in conn.execute("SELECT bill, link, SUM(COALESCE(ins_paid, 0)), SUM(COALESCE(ins_answer_rows, 0)) "
                                             "FROM ema_lines GROUP BY 1, 2"):
            v = ema.setdefault(b or links.get(link) or f"link:{link}", [0, 0])
            v[0] += int(paid or 0)
            v[1] += int(n or 0)
    return out, ema


def silent_weeks(weeks: dict[str, list]) -> tuple[list[str], float | None]:
    """The send weeks whose unanswered share stands far above the payer's usual, and that usual ({week: [sent, unanswered]};
    the weeks before, never one of those found). ([], None) with too few weeks to say what is usual."""
    from .alerts import poisson_sf
    order = [w for w in sorted(weeks) if weeks[w][0] >= 5]
    if len(order) < MIN_WEEKS:
        return [], None
    chance = WEEK_CHANCE / len(order)
    # the first weeks are judged once there are enough of them, by their median: one of them may be a hole itself
    first = [weeks[w][:2] for w in order[:MIN_WEEKS]]
    usual = _median([silent / n for n, silent in first])
    found: list[str] = []
    before: list[list[int]] = []
    for i, w in enumerate(order):
        n, silent = weeks[w][:2]
        if i >= MIN_WEEKS:
            # by the median and by all their claims together, whichever is more: weeks of a few claims say little one by one
            last = before[-HISTORY_WEEKS:]
            usual = max(_median([s / k for k, s in last]), sum(s for _, s in last) / sum(k for k, _ in last)) if last else usual
        if _stands_out(n, silent, usual, chance, poisson_sf):
            found.append(w)
        else:
            before.append([n, silent])
    return found, usual


def _stands_out(n: int, silent: int, usual: float, chance: float, sf: Any) -> bool:
    return (n >= WEEK_SENT and silent >= WEEK_SILENT and silent / n >= usual + WEEK_POINTS
            and sf(silent, n * max(usual, 0.02)) < chance)


# a claim with no remittance that nobody has to look for: nothing is owed on it, or its answer is on file under another claim
NO_MATTER = ("cancelled", "nothing_owed", "newer_bill", "another_bill", "answered", "policy")


def _judged(conn: sqlite3.Connection) -> dict[str, tuple[str, int]]:
    """{bill: (what the analysis decided on it, what EMA shows the insurers paid)} for the claims no remittance answers (table
    claim_verdicts). EMA's line of such a claim often names no bill, because the bill comes from a remittance; the
    analysis pairs the two by the visit. Of a bill with several decisions the one that asks the most is read."""
    from .claim_verdicts import ORDER, TABLE
    from .selfcheck import _has_table, bill_of
    out: dict[str, tuple[str, int]] = {}
    if not _has_table(conn, TABLE):
        return out
    for claim, bill, verdict, paid in conn.execute(f"SELECT claim, bill, verdict, paid_cents FROM {TABLE}"):
        b = bill_of(str(bill or claim or ""))
        v, had = out.get(b, (None, 0))
        first = v is None or ORDER.get(verdict, 99) < ORDER.get(v, 99)
        out[b] = (verdict if first else v, max(had, int(paid or 0)))
    return out


def find(conn: sqlite3.Connection, today: str | None = None) -> dict:
    """Every payer part of whose remittances never came, the most money first:
    {'version', 'as_of' (the day the remittances reach), 'payers': [{payer_group, payer_kind, days (names of the days of the
    week that stopped), day_share, since, to (None while it goes on), weeks: [{week, sent, unanswered}], usual_share, sent,
    claims, charge_cents, ema_paid_claims, ema_paid_cents, ema_unpaid_claims, listed_claims (on the worklist), listed_cents,
    unseen_claims (nothing shows an answer), unseen_cents}],
    'moved': [payers whose paying day stopped and whose claims are answered as before: groups only]}."""
    from .detect import NO_ANSWER_DAYS, feed_date, week_of
    from .runtime import practice_today
    today = today or practice_today()
    feed = feed_date(conn, today)
    out: dict[str, Any] = {"version": VERSION, "as_of": feed, "payers": [], "moved": []}
    if not feed:
        return out
    paid = _paid_days(conn, today)
    sends, ema = _sends(conn)
    judged = _judged(conn)
    weeks: dict[tuple, dict[str, list]] = defaultdict(dict)
    for b, (on, group, kind, charge, answered) in sends.items():
        days = paid.get((group, kind))
        # judged where an answer could be on file: due by the payer's newest remittance, and sent since its first
        if not days or _add(on, NO_ANSWER_DAYS) > min(feed, max(days)) or on < min(days):
            continue
        v = weeks[(group, kind)].setdefault(week_of(on), [0, 0, []])
        v[0] += 1
        if not answered:
            v[1] += 1
            v[2].append(b)
    for who, days in sorted(paid.items()):
        holes = stopped_days(days)
        found, usual = silent_weeks(weeks.get(who, {}))
        newest = max((h["since"] for h in holes if h["to"] is None), default=None)
        # one entry a payer: the hole that goes on, else its newest (each day of the week that was missing at the same time);
        # the weeks that stand out from a month before it on
        now = [h for h in holes if h["to"] is None]
        if holes and not now:
            it = max(holes, key=lambda h: h["since"])
            now = [h for h in holes if h["since"] <= it["to"] and h["to"] >= it["since"]]
        start = min((h["since"] for h in now), default=None)
        fell = _fell(days, start, sum(h["share"] for h in now)) if newest else False
        near = [w for w in found if start and w >= _add(start, -LEAD_DAYS - 6)]
        if now and not near and not fell:
            out["moved"].append(who[0])
            now, start = [], None
        if not now and not found:
            continue
        bills = [b for w in found for b in weeks[who][w][2] if judged.get(b, ("",))[0] not in NO_MATTER]
        got = {k: [0, 0] for k in ("paid", "unpaid", "listed", "unseen")}
        ema_paid = 0
        for b in bills:
            cents, n = ema.get(b, (0, 0))
            said, paid_in_ema = judged.get(b, ("", 0))
            if said == "answered_in_ema" and cents <= 0:
                cents, n = paid_in_ema, n or 1
            k = "listed" if said == "listed" else "paid" if cents > 0 else "unpaid" if n else "unseen"
            got[k][0] += 1
            got[k][1] += sends[b][3]
            ema_paid += max(0, cents) if k == "paid" else 0
        going = any(h["to"] is None for h in now)
        out["payers"].append({
            "payer_group": who[0], "payer_kind": who[1], "days": [DAYS[h["day"]] for h in sorted(now, key=lambda h: h["day"])],
            "day_share": round(sum(h["share"] for h in now), 3) if now else None,
            "since": start or found[0], "to": None if going else max([h["to"] for h in now if h["to"]] + [_add(w, 6) for w in found]),
            "missed_claims": sum(h["missed"] for h in now), "usual_share": None if usual is None else round(usual, 3),
            "weeks": [{"week": w, "sent": weeks[who][w][0], "unanswered": weeks[who][w][1]} for w in found],
            "sent": sum(weeks[who][w][0] for w in found), "claims": len(bills), "charge_cents": sum(sends[b][3] for b in bills),
            "ema_paid_claims": got["paid"][0], "ema_paid_cents": ema_paid, "ema_unpaid_claims": got["unpaid"][0],
            "ema_unpaid_cents": got["unpaid"][1], "listed_claims": got["listed"][0], "listed_cents": got["listed"][1],
            "unseen_claims": got["unseen"][0], "unseen_cents": got["unseen"][1]})
    out["payers"].sort(key=lambda p: (-p["charge_cents"], p["payer_group"]))
    return out


def _fell(days: Counter, since: str, share: float) -> bool:
    """Whether the payer answers fewer claims a week since a paying day stopped, by at least half of what that day carried
    (the eight weeks before it against the weeks since)."""
    from .detect import week_of
    by: Counter = Counter()
    for day, n in days.items():
        by[week_of(day)] += n
    whole = sorted(by)[:-1]                 # (the newest week may not be over)
    start = week_of(since)
    was, now = [by[w] for w in whole if w < start][-MIN_WEEKS:], [by[w] for w in whole if w >= start]
    return bool(was and now) and sum(now) / len(now) <= (1 - share / 2) * sum(was) / len(was)


def refresh(conn: sqlite3.Connection, today: str | None = None) -> dict:
    """find, saved for the pages and the alerts (the caller's step commits or not: this one does)."""
    from .selfcheck import meta_set
    got = find(conn, today)
    meta_set(conn, META, got)
    conn.commit()
    return got


def saved(conn: sqlite3.Connection) -> dict:
    from .selfcheck import meta_get
    got = meta_get(conn, META)
    return got if isinstance(got, dict) else {}


# --------------------------------------------------------------------------------------------------------- in plain words
def _day(iso: str | None) -> str:
    if not iso:
        return ""
    d = date.fromisoformat(iso[:10])
    return f"{d:%b} {d.day}, {d.year}"


def _and(parts: list[str]) -> str:
    return parts[0] if len(parts) == 1 else f"{', '.join(parts[:-1])} and {parts[-1]}"


def _usd(cents: int) -> str:
    return f"${int(cents or 0) / 100:,.2f}"


def _n(n: int, one: str = "claim", many: str = "claims") -> str:
    return f"{n:,} {one if n == 1 else many}"


def words(p: dict) -> str:
    """One payer of `find` in plain sentences: which remittances are missing, the claims that show it, and what EMA shows."""
    if p.get("days"):
        when = f"since {_day(p['since'])}" if not p.get("to") else f"from {_day(p['since'])} to {_day(p['to'])}"
        lead = (f"{p['payer_group']}: no remittance dated on a {_and(p['days']).replace(' and ', ' or ')} has come {when}. Before, "
                f"those days carried {round(100 * (p.get('day_share') or 0))}% of its claims.")
    else:
        wk = p.get("weeks") or []
        lead = (f"{p['payer_group']}: the remittances for claims sent in the {'week' if len(wk) == 1 else 'weeks'} of "
                f"{_and([_day(w['week']) for w in wk[:6]])}{f' and {len(wk) - 6} more' if len(wk) > 6 else ''} never came.")
    if not p.get("claims"):
        return lead + f" About {_n(p.get('missed_claims') or 0)} would have been on them."
    usual = p.get("usual_share")
    out = [lead, f"Of {_n(p['sent'])} sent to it in {'that week' if len(p['weeks']) == 1 else 'those weeks'}, {p['claims']:,} "
                 f"{'has' if p['claims'] == 1 else 'have'} no remittance on file ({round(100 * p['claims'] / max(1, p['sent']))}%, "
                 f"{_usd(p['charge_cents'])} billed)" + (f"; its usual is {round(100 * usual)}%." if usual is not None else ".")]
    if p.get("ema_paid_claims"):
        out.append(f"EMA shows a payment on {p['ema_paid_claims']:,} of them ({_usd(p['ema_paid_cents'])}).")
    if p.get("ema_unpaid_claims"):
        out.append(f"EMA shows an answer that paid nothing on {_n(p['ema_unpaid_claims'])}.")
    if p.get("listed_claims"):
        out.append(f"{_n(p['listed_claims'])} {'is' if p['listed_claims'] == 1 else 'are'} on the worklist.")
    if p.get("unseen_claims"):
        rest = "other claim" if p["unseen_claims"] == 1 else f"other {p['unseen_claims']:,} claims"
        out.append(f"Nothing shows an answer to the {rest if len(out) > 2 else rest.replace('other ', '')} ({_usd(p['unseen_cents'])} billed): a refusal or a "
                   "short payment there would not be seen.")
    return " ".join(out)


WHO = ("Billing lead: ask TriZetto (or the payer) for the remittances of those days, and put the files in the Dropbox folder. "
       "RemitWatch reads them on its next run.")


def data_health(conn: sqlite3.Connection) -> list[dict]:
    """The home screen's data check: every payer part of whose remittances never came, in one item, the most money first."""
    ps = saved(conn).get("payers") or []
    if not ps:
        return []
    total = lambda k: sum(p.get(k) or 0 for p in ps)       # noqa: E731
    claims, unseen, listed = total("claims"), total("unseen_claims"), total("listed_claims")
    who = ps[0]["payer_group"] if len(ps) == 1 else f"{len(ps)} payers"
    said = []
    if claims - unseen - listed:
        said.append(f"EMA shows the answer to {'all of them' if claims == claims - unseen - listed else f'{claims - unseen - listed:,}'}")
    if listed:
        said.append(f"{listed:,} {'is' if listed == 1 else 'are'} on the worklist")
    if unseen:
        said.append(f"nothing shows one for {unseen:,} ({_usd(total('unseen_cents'))} billed)" if said else
                    f"Nothing shows an answer to {'them' if unseen == claims else f'{unseen:,}'} ({_usd(total('unseen_cents'))} billed)")
    # the dollars are what nothing shows: what EMA answers and what the worklist holds is not money nobody can see
    return [{"key": "missing_remits", "ok": False, "n": len(ps), "payers": len(ps), "claims": claims, "cents": total("unseen_cents"),
             "billed_cents": total("charge_cents"),
             "title": f"Remittances from {who} never came" + (f", for {_n(claims)}. {'; '.join(said)}" if claims else ""),
             "detail": " ".join(words(p) for p in ps[:4]) + (f" And {len(ps) - 4} more." if len(ps) > 4 else ""), "who": WHO}]


def alert_candidates(conn: sqlite3.Connection) -> list[dict]:
    """One alert a payer, raised when its hole starts and cleared when its remittances have come (alerts.AlertEngine)."""
    out = []
    for p in saved(conn).get("payers") or []:
        if p.get("to") and p.get("claims") and not p.get("unseen_claims"):
            continue                                        # it ended, and every claim's answer is known: nothing to act on
        what = (f"no remittance dated on a {_and(p['days']).replace(' and ', ' or ')} since {_day(p['since'])}" if p.get("days") and not p.get("to")
                else f"no remittance on file for {_n(p.get('claims') or 0)} sent from {_day(p['since'])}")
        out.append({"kind": "REMITS_NEVER_CAME", "severity": "high" if not p.get("to") else "medium", "payer_group": p["payer_group"],
                    "key": ("REMITS_NEVER_CAME", p["payer_group"], p["payer_kind"], p["since"]), "n": p.get("unseen_claims") or 0,
                    "cents": p.get("unseen_cents") or 0, "title": f"Remittances missing from {p['payer_group']}: {what}",
                    "detail": {"note": f"{words(p)} {WHO}"}})
    return out
