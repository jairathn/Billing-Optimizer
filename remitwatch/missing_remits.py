"""
Remittances that never came, said in dollars.

Five shapes, one cause: the payers go on paying and part of the remittances stops arriving, so nothing on file looks quiet.
  - A day of the week the payer paid on, week after week, carries nothing any more, while its other days go on (days).
  - Most weeks' claims to the payer are answered, and one week's are not, far above its usual share (weeks): the
    remittances that answered them never arrived.
  - A payer that has a remittance on most business days had none at all for a stretch of them (stretches), and has them again.
  - On one business day most of the payers that nearly always have a remittance on that day of the week have none (empty): the
    files of that day never came, whoever pays.
  - Nearly every Saturday and Sunday brought a remittance from someone, and then none does while business days go on (weekends):
    the files are fetched for Monday to Friday only.
And the claim files (837s) that never came (claim_files): a remittance says the day the payer received each claim, so a day
many of whose claims are in no claim file is one whose files are missing.
A payer's own remittances are only called missing with the claims to show for it: claims sent to it that no remittance answers,
or a fall in the claims it answers a week. A payer that only moved its paying day answers as many claims as before.

Rules only, from the store: the 835s' payment dates, the 837s' sends, EMA's postings. `refresh` saves what `find` says in
the meta table (META) after each analysis; the home screen's data checks (insights) and the alerts read it. Counts, days
and dollars by payer only: no claim, no patient.
"""
from __future__ import annotations

import sqlite3
from bisect import bisect_right
from collections import Counter, defaultdict
from datetime import date, timedelta
from math import log
from typing import Any

META = "remits:missing"
VERSION = "3"

HISTORY_WEEKS = 26              # a payer's usual is what the weeks before show, at most this many of them
MIN_WEEKS = 8                   # ... and at least this many: before that nothing is usual
DAY_SHARE = 0.05                # a day of the week carries at least this share of the payer's claims to be missed
DAY_WEEKS = 3                   # ... and has carried none for at least this many weeks the payer paid in
DAY_CHANCE = 0.01               # ... which would be chance less often than this, by how regular the day was
WEEK_SENT, WEEK_SILENT = 10, 3  # a send week is judged from this many claims sent, and this many unanswered
WEEK_POINTS = 0.10              # ... at least this far above the payer's usual unanswered share
WEEK_CHANCE = 0.01              # ... which would be chance less often than this at its usual share, over all the payer's weeks
LEAD_DAYS = 28                  # a payment answers a claim sent up to this many days before it
ANSWERS_PART = 0.25             # the payer a claim file names is the one whose remittances answer at least this part of its claims
STRETCH_DAYS = 5                # a payer had nothing at all for a stretch of at least this many business days
DAY_REGULAR = 0.7               # a payer is looked for on a day of the week it has a remittance on at least this often
EMPTY_PART = 0.5                # ... and a business day never came once more than this part of those payers have none on it
EMPTY_ALERT_DAYS = 365          # the alert names those of the last year: older claims are past every limit
CLAIM_FILE_DAYS = 365           # claim files are asked for when made in the last year: older claims are past every limit
PART_DAYS = 20                  # claims in no file on three in four of this many days, whose files are here: a time (_times), not each day by its date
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
            out[_group_kind(str(name or "").strip(), cfi)][day] += int(n)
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


def _business_days(first: str, last: str) -> list[date]:
    """The days banks pay on from `first` to `last`: no weekend, no Federal holiday. Offices close on the Friday before a holiday that
    falls on a Saturday, banks do not, and payers pay on it."""
    from .codes import federal_holidays
    a = date.fromisoformat(first)
    shut = lambda d: d in federal_holidays(d.year)      # noqa: E731
    return [d for d in (a + timedelta(days=i) for i in range((date.fromisoformat(last) - a).days + 1))
            if d.weekday() < 5 and (not shut(d) or d.weekday() == 4 and shut(d + timedelta(days=1)))]


def stretches(days: Counter) -> list[dict]:
    """The stretches of business days with no remittance at all from a payer that has one on most of them: [{'day' (None: not one
    day of the week), 'since', 'to'}], where that would be chance less often than WEEK_CHANCE in all its days. `days`:
    {payment date: claims}. A remittance dated on a weekend or a bank holiday counts with the business day before it, so that none
    lies between a stretch's two dates. Each is over (the newest day of `days` came after it): one that goes on is the feed
    check's (detect.PAYER_QUIET_DAYS)."""
    order = [d.isoformat() for d in _business_days(min(days), max(days))] if days else []
    had = {bisect_right(order, day) - 1 for day in days}
    out, came, i = [], [], 0
    while i < len(order):
        j = i
        while j < len(order) and j not in had:
            j += 1
        last = came[-5 * HISTORY_WEEKS:]
        if j - i >= STRETCH_DAYS and len(last) >= 5 * MIN_WEEKS and (1 - sum(last) / (len(last) + 1)) ** (j - i) < WEEK_CHANCE / len(order):
            out.append({"day": None, "since": order[i], "to": order[j - 1]})
        else:
            came += [0] * (j - i)
        came.append(1)
        i = j + 1
    return out


def _can_explain(gap: dict, week: str) -> bool:
    """Whether a gap can be why claims sent in `week` have no answer on file: sent from a month before it on, and before it ended."""
    return _add(gap["since"], -LEAD_DAYS - 6) <= week <= (gap["to"] or week)


def _at_least(chances: list[float], k: int) -> float:
    """The chance that at least `k` of these happen, each by its own chance."""
    q = [1.0]
    for p in chances:
        q = [(q[i] * (1 - p) if i < len(q) else 0.0) + (q[i - 1] * p if i else 0.0) for i in range(len(q) + 1)]
    return sum(q[k:])


def _as_telling(chances: list[float], gone: list[bool]) -> float:
    """The chance of a day as telling as one on which these payers have none, each by its own chance of that: a payer that was never
    without one says more than one that is every fourth week (each counts by its odds, in logs, to a twentieth)."""
    weight = [round(20 * log((1 - p) / p)) for p in chances]
    sums: dict[int, float] = {0: 1.0}
    for p, w in zip(chances, weight):
        after: dict[int, float] = defaultdict(float)
        for t, q in sums.items():
            after[t] += q * (1 - p)
            after[t + w] += q * p
        sums = after
    seen = sum(w for w, g in zip(weight, gone) if g)
    return sum(q for t, q in sums.items() if t >= seen)


def empty_days(paid: dict[tuple, Counter], reach: str | None) -> list[dict]:
    """The business days on which most of the payers that nearly always have a remittance on that day of the week have none:
    [{'day', 'payers' (that have one all the same), 'missing', 'usual' (how many nearly always have one)}]. Judged against the
    same days of the week before it that came, and only where that would be chance less often than WEEK_CHANCE in all the days
    together. Never a day after `reach`, the one the remittances reach; and a payer counts once it has one of that day or later:
    the newest files of the others may not have been fetched yet, and one that pays no more misses nothing."""
    who: dict[str, set] = defaultdict(set)
    for group, days in paid.items():
        for day in days:
            who[day].add(group)
    order = _business_days(min(who), min(reach, max(who))) if who and reach else []
    out: list[dict] = []
    came: dict[int, list[set]] = defaultdict(list)
    for d in order:
        here, last = who.get(d.isoformat(), set()), came[d.weekday()][-HISTORY_WEEKS:]
        on = Counter(g for x in last for g in x) if len(last) >= MIN_WEEKS else Counter()
        usual = sorted(g for g, k in on.items() if k >= DAY_REGULAR * len(last) and max(paid[g]) >= d.isoformat())
        gone = [g for g in usual if g not in here]
        if len(gone) > EMPTY_PART * len(usual) \
                and _as_telling([1 - on[g] / (len(last) + 1) for g in usual], [g not in here for g in usual]) < WEEK_CHANCE / len(order):
            out.append({"day": d.isoformat(), "payers": len(here), "missing": len(gone), "usual": len(usual)})
        else:
            came[d.weekday()].append(here)
    return out


def weekends(paid: dict[tuple, Counter], reach: str | None) -> list[dict]:
    """The times the weekends' remittances stopped coming, from every payer together: [{'since' (the first Saturday or Sunday
    without one), 'to' (the last; None while it goes on), 'missing', 'had' (the few of its days that have one all the same), 'share'
    (of the weekend days before it that had one), 'went_on' (whether most business days of that time have one)}]. Each is the stretch with the most days missing beyond those that came, at least
    DAY_WEEKS weekends of them, after weekends that nearly always had one, and where that would be chance less often than WEEK_CHANCE
    in all; and so it has to be without the company that pays on weekends the most: one that stops, or moves its paying day, does
    it alone (stopped_days), and when the others stop with it nobody fetched the files."""
    from .detect import payer_company
    by: dict[str, set] = defaultdict(set)
    for (group, _), days in sorted(paid.items()):
        by[payer_company(group)].update(days)
    had = set().union(*by.values())
    if not had or not reach:
        return []
    d, last = date.fromisoformat(min(had)), date.fromisoformat(min(reach, max(had)))
    order = [x.isoformat() for x in (d + timedelta(days=i) for i in range((last - d).days + 1)) if x.weekday() >= 5]
    spans: list[tuple[int, int]] = []

    def look(a: int, b: int) -> None:
        best, total, start, at = 0, 0, a, None
        for i in range(a, b):
            if total <= 0:
                total, start = 0, i
            total += -1 if order[i] in had else 1
            if total > best:
                best, at = total, (start, i + 1)
        if at and best >= 2 * DAY_WEEKS:
            spans.append(at)
            look(a, at[0])
            look(at[1], b)
    look(0, len(order))
    out: list[dict] = []
    usual = list(order)                     # the weekend days that say what is usual: never those of a stretch found

    def judged(days: set, i: int, j: int) -> tuple[list[bool], float]:
        """Which weekend days before order[i:j] had one of `days`, and how likely it is by them that so many of i to j have none."""
        before = [day in days for day in usual if day < order[i]][-2 * HISTORY_WEEKS:]
        return before, _at_least([1 - sum(before) / (len(before) + 1)] * (j - i), sum(day not in days for day in order[i:j]))
    for i, j in sorted(spans):
        before, chance = judged(had, i, j)
        most = max(by, key=lambda c: len(by[c].intersection(order[:i])))
        others = judged(set().union(*(days for c, days in by.items() if c != most)), i, j)[1]
        if len(before) >= 2 * MIN_WEEKS and sum(before) >= DAY_REGULAR * len(before) and max(chance, others) < WEEK_CHANCE / len(order):
            came, works = [day for day in order[i:j] if day in had], [x.isoformat() for x in _business_days(order[i], order[j - 1])]
            out.append({"since": order[i], "to": order[j - 1] if j < len(order) else None, "missing": j - i - len(came), "had": came,
                        "share": round(sum(before) / len(before), 3), "went_on": 2 * sum(day in had for day in works) > len(works)})
            usual = [day for day in usual if not order[i] <= day <= order[j - 1]]
    return out


def _sends(conn: sqlite3.Connection) -> tuple[dict, dict]:
    """The first claim file of each bill to its first payer: {bill: (day, payer group, kind, charge cents, answered)}, a bill
    the practice cancelled left out; and each bill's EMA money from insurers and answers: {bill: (cents, answers)}. A
    payer the 837s name is the group its answers came from, where those answer a fair part of the claims sent to that id
    (ANSWERS_PART), else its own name's: a program that sends no remittances had two claims in thousands answered by
    Medicare, and all of them were counted as claims Medicare left unanswered."""
    from .detect import real_day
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
            said[b] = _group_kind(str(name or "").strip(), cfi)
    cols = set(_cols(conn, "claims_837"))
    c = lambda name: name if name in cols else "NULL"      # noqa: E731
    first: dict[str, tuple] = {}
    void: dict[str, str] = {}
    last: dict[str, str] = {}
    votes: dict[Any, Counter] = defaultdict(Counter)
    asked: Counter = Counter()
    for pcn, on, pid, name, cfi, charge, freq, resp in conn.execute(
            f"""SELECT patient_control_number, substr(COALESCE({c('bht_created')}, ''), 1, 10), {c('payer_id')}, {c('payer_name')},
                       {c('filing_indicator')}, COALESCE({c('total_charge_cents')}, 0), TRIM(COALESCE({c('frequency_code')}, '')),
                       {c('payer_resp')} FROM claims_837 WHERE patient_control_number IS NOT NULL"""):
        b = bill_of(pcn)
        if not real_day(on) or str(resp or "P").upper() not in ("P", ""):
            continue
        if freq == "8":
            void[b] = max(void.get(b, ""), on)
            continue
        last[b] = max(last.get(b, ""), on)
        who = (pid or "", " ".join(str(name or "").upper().split()))
        if b not in first or on < first[b][0]:
            first[b] = (on, who, cfi, int(charge))
        asked[who] += 1
        if b in said:
            votes[who][said[b]] += 1
    out = {}
    for b, (on, who, cfi, charge) in first.items():
        if void.get(b, "") >= last[b]:
            continue
        voted, n = votes[who].most_common(1)[0] if votes.get(who) else (None, 0)
        group, kind = voted if voted and n >= ANSWERS_PART * asked[who] else _group_kind(who[1], cfi)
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


def claim_files(conn: sqlite3.Connection) -> tuple[list[dict], list[dict]]:
    """The days of the last year whose claim files (837s) are not all on file: [{'day', 'claims' (answered claims that are in no
    claim file), 'held' (claims the files of that day hold; 0 when there is no file of it)}], oldest first. An insurer's answer says the
    day it received the claim, which is the day it was sent or, for one in ten, the day after. A few claims are always in no file (sent
    on paper, or entered on a payer's site): a day stands out as a week without answers does (silent_weeks). At most half as many claims
    on the day after one that stands out are the late ones of that day (more than one in four were, once); where claims can be of the
    business day before all the same, that day is asked for too, with no claims. And apart the times in which it goes on for weeks
    although each day's files are here (`_times`): one file of each day is not fetched any more, or those claims are sent another way."""
    from .codes import next_workday
    from .detect import real_day
    from .selfcheck import _cols, _has_table
    if not _has_table(conn, "claims_837") or "received_date" not in _cols(conn, "claims"):
        return [], []
    held = {day: n for day, n in conn.execute(
        "SELECT SUBSTR(bht_created, 1, 10), COUNT(DISTINCT patient_control_number) FROM claims_837 GROUP BY 1") if real_day(day)}
    if not held:
        return [], []
    # from a week after the first claim file on: a claim received in the first days can have been sent before it
    first, last = _add(min(held), 7), max(held)
    days = {day: [n, gone] for day, n, gone in conn.execute(
        """SELECT day, COUNT(*), SUM(gone) FROM (
               SELECT MIN(SUBSTR(cl.received_date, 1, 10)) AS day, NOT EXISTS (
                      SELECT 1 FROM claims_837 s WHERE s.patient_control_number = cl.patient_control_number) AS gone
               FROM claims cl JOIN transactions t ON t.transaction_key = cl.transaction_key
               WHERE cl.received_date IS NOT NULL AND cl.patient_control_number IS NOT NULL AND COALESCE(t.superseded, 0) = 0
               GROUP BY cl.patient_control_number)
           WHERE day BETWEEN ? AND ? GROUP BY day""", (first, last)) if real_day(day)}
    out: Counter = Counter()
    home: dict[str, str] = {}               # a day of late claims -> the day they are of
    found = silent_weeks(days)[0]
    times = _times(days, found, held)
    found = [day for day in found if not held.get(day) or not any(t["since"] <= day <= (t["to"] or day) for t in times)]
    for day in found:
        at = date.fromisoformat(day)
        works, eve = next_workday(at) == at, at - timedelta(days=1)
        while next_workday(eve) != eve:
            eve -= timedelta(days=1)
        before = eve.isoformat()
        if before in found and 2 * days[day][1] <= days[before][1]:
            home[day] = home.get(before, before)
            out[home[day]] += days[day][1]
            continue
        if not works or held.get(day) and not held.get(before):
            out[before] += 0
        out[day] += days[day][1]
    since = _add(last, -CLAIM_FILE_DAYS)
    return ([{"day": day, "claims": n, "held": held.get(day, 0)} for day, n in sorted(out.items()) if day >= since],
            [t for t in times if (t["to"] or last) >= since])


def _times(days: dict[str, list], found: list[str], held: dict[str, int]) -> list[dict]:
    """The times in which day after day has claims in no claim file although its own files are here (three in four of PART_DAYS days at
    least): [{'since', 'to' (None while it goes on), 'claims' (in no file), 'share' (of the claims answered)}]. Their days, named one
    by one, would be asked for without an end."""
    order = [day for day in sorted(days) if days[day][0] >= WEEK_SENT and held.get(day)]
    on = [day in found for day in order]
    most = [i for i in range(len(order) - PART_DAYS + 1) if 4 * sum(on[i:i + PART_DAYS]) >= 3 * PART_DAYS]
    out = []
    while most:
        first, last = on.index(True, most[0]), most[0]
        for i in most:
            last = i if i <= last + PART_DAYS else last
        end = max(i for i in range(first, last + PART_DAYS) if on[i])
        goes_on = end >= len(order) - 3
        time = order[first:] if goes_on else order[first:end + 1]
        gone = sum(days[day][1] for day in time)
        out.append({"since": order[first], "to": None if goes_on else order[end], "claims": gone, "share": round(gone / sum(days[day][0] for day in time), 3)})
        most = [i for i in most if i > end]
    return out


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
    week that stopped), gaps: [{day, since, to (None while it goes on)}] (each of those days with the dates it brought nothing
    between, and with day None a stretch it brought nothing at all), day_share, since, to (the whole of it, the gaps and the weeks:
    never the dates of a day), weeks: [{week, sent, unanswered}], ask_weeks (those of them no gap and no day of 'empty' can
    explain), usual_share, sent, claims, charge_cents, ema_paid_claims, ema_paid_cents, ema_unpaid_claims, listed_claims (on the
    worklist), listed_cents, unseen_claims (nothing shows an answer), unseen_cents}],
    'empty': [{day, payers, missing, usual}] (empty_days: business days without most payers' remittances),
    'weekends': [{since, to, missing, had, share}] (weekends: every payer's Saturdays and Sundays stopped),
    'claim_files': [{day, claims, held}] (claim_files: the days whose claim files are not all on file),
    'claim_times': [{since, to, claims, share}] (_times: weeks whose claims are partly in no file, each day's files being here),
    'moved': [payers whose paying day stopped and whose claims are answered as before: groups only]}."""
    from .detect import NO_ANSWER_DAYS, feed_date, week_of
    from .runtime import practice_today
    today = today or practice_today()
    feed = feed_date(conn, today)
    out: dict[str, Any] = {"version": VERSION, "as_of": feed, "payers": [], "empty": [], "weekends": [], "claim_files": [], "claim_times": [],
                           "moved": []}
    if not feed:
        return out
    paid = _paid_days(conn, today)
    out["empty"], out["weekends"] = empty_days(paid, feed), weekends(paid, feed)
    out["claim_files"], out["claim_times"] = claim_files(conn)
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
        if not answered and judged.get(b, ("",))[0] not in NO_MATTER:
            v[1] += 1
            v[2].append(b)
    for who, days in sorted(paid.items()):
        holes = stopped_days(days)
        found, usual = silent_weeks(weeks.get(who, {}))
        newest = max((h["since"] for h in holes if h["to"] is None), default=None)
        # one entry a payer: the hole that goes on, else its newest (each day of the week that was missing at the same time).
        # A hole is only named with the weeks whose claims it can have left without an answer: sent from a month before it on,
        # and before it ended. (Weeks long after one that ended were joined to it: "no remittance on a Thursday" from a
        # February to the September of the next year, with one on most Thursdays between)
        now = [h for h in holes if h["to"] is None]
        if holes and not now:
            it = max(holes, key=lambda h: h["since"])
            now = [h for h in holes if h["since"] <= it["to"] and h["to"] >= it["since"]]
        start = min((h["since"] for h in now), default=None)
        fell = _fell(days, start, sum(h["share"] for h in now)) if newest else False
        near = [h for h in now if any(_can_explain(h, w) for w in found)]
        if now and not near and not fell:
            out["moved"].append(who[0])
        now = [] if not near and not fell else now if newest else near      # (while one goes on, each day that brings nothing is said)
        gaps = sorted(({"day": DAYS[h["day"]], "since": h["since"], "to": h["to"]} for h in now), key=lambda g: (g["since"], DAYS.index(g["day"])))
        gaps += [g for g in stretches(days) if any(_can_explain(g, w) for w in found)]
        start = min((g["since"] for g in gaps), default=None)
        if not now and not found:
            continue
        # a day most payers have none on, or everyone's weekends, can only be why where this payer paid on such days
        reasons = gaps + [{"since": e["day"], "to": e["day"]} for e in out["empty"]
                          if not days.get(e["day"]) and _part_on(days, {date.fromisoformat(e["day"]).weekday()}, e["day"]) >= DAY_SHARE]
        reasons += [w for w in out["weekends"] if _part_on(days, {5, 6}, w["since"]) >= DAY_SHARE]
        bills = [b for w in found for b in weeks[who][w][2]]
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
            "gaps": gaps,
            "day_share": round(sum(h["share"] for h in now), 3) if now else None,
            "since": start or found[0], "to": None if going else max([g["to"] for g in gaps] + [_add(w, 6) for w in found]),
            "missed_claims": sum(h["missed"] for h in now), "usual_share": None if usual is None else round(usual, 3),
            "weeks": [{"week": w, "sent": weeks[who][w][0], "unanswered": weeks[who][w][1]} for w in found],
            "ask_weeks": [w for w in found if not any(_can_explain(g, w) for g in reasons)],
            "sent": sum(weeks[who][w][0] for w in found), "claims": len(bills), "charge_cents": sum(sends[b][3] for b in bills),
            "ema_paid_claims": got["paid"][0], "ema_paid_cents": ema_paid, "ema_unpaid_claims": got["unpaid"][0],
            "ema_unpaid_cents": got["unpaid"][1], "listed_claims": got["listed"][0], "listed_cents": got["listed"][1],
            "unseen_claims": got["unseen"][0], "unseen_cents": got["unseen"][1]})
    out["payers"].sort(key=lambda p: (-p["charge_cents"], p["payer_group"]))
    return out


def _part_on(days: Counter, wds: set[int], before: str) -> float:
    """The share of a payer's claims it answered on these days of the week until `before`."""
    n = Counter({day: k for day, k in days.items() if day < before})
    return sum(k for day, k in n.items() if date.fromisoformat(day).weekday() in wds) / (sum(n.values()) or 1)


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


def _listed(dates: list[str], last: str = "and") -> str:
    """Dates have commas of their own: "Oct 16, 2025; Apr 15, 2026 and Oct 1 to Oct 2, 2026"."""
    return dates[0] if len(dates) == 1 else f"{'; '.join(dates[:-1])} {last} {dates[-1]}"


def _usd(cents: int) -> str:
    return f"${int(cents or 0) / 100:,.2f}"


def _n(n: int, one: str = "claim", many: str = "claims") -> str:
    return f"{n:,} {one if n == 1 else many}"


def _gaps(p: dict) -> list[dict]:
    """The days of the week that bring nothing, each with its own dates. What the release before saved has one stretch for the
    days and the weeks together: it is the days' own only where no week was found."""
    if "gaps" in p:
        return p["gaps"]
    return [] if p.get("weeks") else [{"day": d, "since": p["since"], "to": p.get("to")} for d in p.get("days") or []]


def _gap_dates(p: dict) -> list[tuple[str, str, bool]]:
    """Which remittances never came, and when: [("dated on a Saturday or Sunday", "since Sep 19, 2026", True while it goes on)]. Days
    that stopped in the same week, and came back in the same week, are one; any other day has dates of its own, so that no day with
    a remittance is in them. A stretch with none is ("at all", "from ... to ...", False)."""
    from .detect import week_of
    same: dict[tuple, list[dict]] = {}
    for g in _gaps(p):
        if g["day"]:
            same.setdefault((week_of(g["since"]), week_of(g["to"]) if g.get("to") else None), []).append(g)
    out = []
    for (_, ended), gs in same.items():
        on = " or ".join(g["day"] for g in sorted(gs, key=lambda g: DAYS.index(g["day"])))
        first = min(g["since"] for g in gs)
        out.append((f"dated on a {on}", f"from {_day(first)} to {_day(max(g['to'] for g in gs))}" if ended else f"since {_day(first)}", not ended))
    return out + [("at all", f"from {_day(g['since'])} to {_day(g['to'])}", False) for g in _gaps(p) if not g["day"]]


def _gaps_said(p: dict, tense: bool = True) -> str:
    """"no remittance dated on a Saturday has come since Sep 19, 2026, and none dated on a Sunday since Oct 11, 2026"."""
    out: list[str] = []
    for which, when, on in _gap_dates(p):
        verb = "" if not tense or out and which != "at all" else " has come" if on else " came"
        out.append(f"{'none' if out else 'no remittance'} {which}{verb} {when}")
    return ", ".join(out[:1] + [f"and {x}" for x in out[1:]])


def _runs_said(days: list[tuple[str, str]], follows: Any, last: str = "and") -> str:
    """Days or weeks (each its first and last day) in words, every one of them, those in a row as one stretch: "Sep 22 to Sep 28,
    2025; Nov 10 to Dec 28, 2025 and Aug 31 to Sep 6, 2026". `follows` says the day after a stretch that would go on with it."""
    runs: list[list[str]] = []
    for a, b in sorted(days):
        if runs and follows(runs[-1][1]) == a:
            runs[-1][1] = b
        else:
            runs.append([a, b])
    return _listed([_day(a) if a == b else f"{_day(a).rsplit(',', 1)[0] if a[:4] == b[:4] else _day(a)} to {_day(b)}" for a, b in runs], last)


def _weeks_said(weeks: list[str]) -> str:
    """The weeks a payer's unanswered claims were sent in, by their Mondays."""
    return _runs_said([(w, _add(w, 6)) for w in weeks], lambda day: _add(day, 1))


def _days_said(empty: list[dict], last: str = "and") -> str:
    """Business days, those in a row as one stretch: a Friday and the Monday after it are two (a Saturday's file may have come)."""
    return _runs_said([(e["day"], e["day"]) for e in empty], lambda day: _add(day, 1), last)


def _empty_said(empty: list[dict]) -> str:
    """The days most payers' files never came, in plain words: first those without any."""
    none, few = [e for e in empty if not e["payers"]], [e for e in empty if e["payers"]]
    out = [f"No payer's remittance with claims on it is dated {_days_said(none, 'or')}."] if none else []
    if few:
        said = _listed([f"{_day(e['day'])} ({e['missing']} of {e['usual']})" for e in few])
        out.append(f"Of the payers that nearly always have one on that day of the week, most have none dated {said}.")
    return " ".join(out)


def _span(w: dict) -> str:
    return f"from {_day(w['since'])} to {_day(w['to'])}" if w.get("to") else f"since {_day(w['since'])}"


def _weekends_of(w: dict) -> str:
    """"every weekend since Sep 6, 2025", and no more than that where some of its days have a remittance."""
    n = len(w["had"])
    return f"{'every weekend' if not n else 'nearly every weekend' if 10 * n <= n + w['missing'] else 'most weekends'} {_span(w)}"


def _weekends_said(w: dict) -> str:
    """A time without the weekends' remittances, in plain words, with what it most often is."""
    but = f", but for {_listed([_day(x) for x in w['had']])}" if 0 < len(w["had"]) <= 3 else f", but for {len(w['had'])} of those days" if w["had"] else ""
    said = f"No payer's remittance dated on a Saturday or Sunday {'came' if w.get('to') else 'has come'} {_span(w)}{but}. Before, {round(100 * w['share'])}% of those days had one"
    if not w.get("went_on", True):
        return said + ". Most business days of that time have none either: no files may have been downloaded then at all."
    return (said + f", and business days {'went' if w.get('to') else 'go'} on: the files may be downloaded for Monday to Friday only. A download has to cover the "
            "whole week.")


def words(p: dict) -> str:
    """One payer of `find` in plain sentences: which remittances are missing, the claims that show it, and what EMA shows."""
    gaps, sent_in = _gaps(p), _weeks_said([x["week"] for x in p["weeks"]]) if p.get("weeks") else ""
    if gaps:
        on = {g["day"] for g in gaps if g["day"]}
        lead = f"{p['payer_group']}: {_gaps_said(p)}." + (
            f" Before, {'that day' if len(on) == 1 else 'those days'} carried {round(100 * (p.get('day_share') or 0))}% of its claims." if on else "")
    else:
        lead = f"{p['payer_group']}: remittances are missing for claims sent from {sent_in}."
    if not p.get("claims"):
        return lead + f" About {_n(p.get('missed_claims') or 0)} would have been on them."
    usual = p.get("usual_share")
    then = f"from {sent_in}" if gaps else "in that week" if len(p["weeks"]) == 1 else "in those weeks"
    out = [lead, f"Of {_n(p['sent'])} sent to it {then}, {p['claims']:,} "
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


# Downloading an archived 835 in TriZetto's portal again, or having it sent again, can send it to ModMed again
# (docs/TRIZETTO_REQUEST.md), and its payments could be posted twice there. Every page and document says this one thing about it
# (tests/test_missing_remits.py).
OLD_FILES = ("Files that are new in TriZetto are downloaded the usual way. Where it shows one as archived or already downloaded, do not download it "
             "again: that can send it to ModMed a second time. Ask TriZetto in writing (the portal's Contact Us) for a copy that does not go to ModMed.")


def _who(weekends_on: bool = False) -> str:
    """Who does what; first what keeps the weekends from going missing again."""
    return ("Billing lead: " + ("from now on, download the files of Saturdays and Sundays too, not only Monday to Friday. Get" if weekends_on else "get")
            + f" the missing remittances from TriZetto (a payer's own site often has them too) and put the files in the Dropbox folder. {OLD_FILES} "
              "RemitWatch reads the files on its next run and names what is still missing then. The check numbers EMA posted are in the Data tab's "
              "Payments with no remittance.")


def _weekend_of(gap: dict, w: dict) -> bool:
    """Whether a payer's Saturdays or Sundays stopped with everyone's: all of its gap lies in theirs."""
    return gap["day"] in DAYS[5:] and w["since"] <= gap["since"] and (not w.get("to") or bool(gap.get("to")) and gap["to"] <= w["to"])


def asks(got: dict) -> list[dict]:
    """What to ask for first, a line a payer: [{'who', 'what'}]. The days most payers have none on and the weekends nobody has, each
    payer's own gaps, and the weeks of claims none of them can explain. The answers to every other week can be in those files: once
    they are in, the list is worked out again."""
    empty, stopped = got.get("empty") or [], got.get("weekends") or []
    every = ([f"every remittance dated {_days_said(empty)}"] if empty else []) + [f"every remittance dated on a Saturday or Sunday {_span(w)}" for w in stopped]
    out = [{"who": "Every payer", "what": "; ".join(every)}] if every else []
    for p in got.get("payers") or []:
        own = [g for g in _gaps(p) if not any(_weekend_of(g, w) for w in stopped)]
        what = [f"every remittance {'dated' if which == 'at all' else which} {when}" for which, when, _ in _gap_dates(dict(p, gaps=own))]
        weeks = p.get("ask_weeks", [x["week"] for x in p.get("weeks") or []])
        if weeks:
            what.append(f"the remittances for claims sent from {_weeks_said(weeks)}")
        if what:
            out.append({"who": p["payer_group"], "what": "; ".join(what)})
    return out


def _claim_files_item(days: list[dict], times: list[dict] = ()) -> dict:
    """The data check on claim files that never came: which days' to ask for, and the answered claims that show it; and apart the times
    in which claims are in no file though each day's files are here (`_times`)."""
    sure, claims, more = [d for d in days if d["claims"]], sum(d["claims"] for d in days), sum(t["claims"] for t in times)
    then = " and ".join(_span(t) for t in times)
    what = "; ".join(([f"all of those made on {_days_said(days)}"] if days else []) + [f"all of those made {_span(t)}" for t in times])
    # (a day that stands out has three such claims at least: silent_weeks)
    shown = [f"{_day(d['day'])}: " + (
        "asked for as well: the claims received next can have been sent then." if not d["claims"] else
        f"the claim files here for that day hold {_n(d['held'])}. Insurers answered {d['claims']:,} more that are in no file." if d["held"] else
        f"no claim file is here for that day. Insurers answered {d['claims']:,} claims that are in no file.") for d in days]
    shown += [f"Files of each day are here {_span(t)}, and {round(100 * t['share'])}% of the claims insurers answered in that time ({t['claims']:,}) are in none "
              "of them. One of each day's files may not be downloaded, or those claims are sent another way, such as on an insurer's own site." for t in times]
    title = (f"Claim files are missing for {_n(len(sure), 'day', 'days')}: insurers answered {claims:,} claims that are in no claim file here"
             + (f". Also in none: {more:,} claims they answered {then}" if times else "") if days else
             f"Insurers answered {more:,} claims {then} that are in no claim file here, though files of each day are")
    return {"key": "missing_claim_files", "ok": False, "n": len(sure) + len(times), "days": len(sure), "claims": claims + more, "title": title,
            "detail": f"To ask for: Claim files: {what}.", "asks": [{"who": "Claim files", "what": what}], "asks_for": "claim files (837 files)",
            "shown": shown + ["A claim in a missing file that no insurer ever answers can only be noticed in EMA's reports."],
            "who": f"Billing lead: get the claim files (837s) of {'that day' if len(days) == 1 and not times else 'those days'} from TriZetto and put them in "
                   "the Dropbox folder. Where TriZetto shows none to download, ask it in writing (the portal's Contact Us) for copies. RemitWatch reads them "
                   "on its next run."
                   + (f" Where TriZetto has no other files of the days {then}, those claims are sent another way and nothing is missing." if times else "")}


def data_health(conn: sqlite3.Connection) -> list[dict]:
    """The home screen's data checks: the days most payers' files never came and the weekends nobody's did, then every payer part of
    whose remittances never came, in one item, the most money first; and the days whose claim files never came."""
    got = saved(conn)
    days, times = got.get("claim_files") or [], got.get("claim_times") or []
    return _remits_item(got) + ([_claim_files_item(days, times)] if days or times else [])


MOST = "from most payers that usually have one"


def _remits_item(got: dict) -> list[dict]:
    ps, empty, stopped = got.get("payers") or [], got.get("empty") or [], got.get("weekends") or []
    if not ps and not empty and not stopped:
        return []
    total = lambda k: sum(p.get(k) or 0 for p in ps)       # noqa: E731
    claims, unseen, listed = total("claims"), total("unseen_claims"), total("listed_claims")
    who = ps[0]["payer_group"] if len(ps) == 1 else f"{len(ps)} payers"
    days, ends = _n(len(empty), "day", "days"), " and ".join(_weekends_of(w) for w in stopped)
    title = (f"Remittances from {who} never came" if ps else f"The remittances of {days} never came, {MOST}" if empty else f"The remittances of {ends} never came")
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
             "title": title + (f", for {_n(claims)}. {'; '.join(said)}" if claims else "")
                      + (f". Those of {days} are missing {MOST}" if ps and empty else "")
                      + (f"{', and' if ps and empty else '. Also missing:'} those of {ends} from all" if stopped and (ps or empty) else ""),
             "detail": f"To ask for: {' '.join(a['who'] + ': ' + a['what'] + '.' for a in asks(got))}",
             "asks": asks(got), "asks_for": "remittances (835 files)", "shown": ([_empty_said(empty)] if empty else []) + [_weekends_said(w) for w in stopped] + [words(p) for p in ps],
             "who": _who(any(not w.get("to") and w.get("went_on", True) for w in stopped))}]


def alert_candidates(conn: sqlite3.Connection) -> list[dict]:
    """One alert a payer, raised when its hole starts and cleared when its remittances have come (alerts.AlertEngine), one for the
    days most payers' files never came, and one for the weekends nobody's did."""
    out = []
    got = saved(conn)
    empty = got.get("empty") or []
    new = [e for e in empty if e["day"] >= _add(got["as_of"], -EMPTY_ALERT_DAYS)]
    if new:
        out.append({"kind": "REMITS_NEVER_CAME", "severity": "high", "payer_group": None, "n": len(new), "cents": 0,
                    "key": ("REMITS_NEVER_CAME", "most payers", new[-1]["day"]),
                    "title": f"Remittances missing {MOST}: the files of {_days_said(new)}",
                    "detail": {"note": f"{_empty_said(empty)} {_who()}"}})
    for w in got.get("weekends") or []:
        if (w.get("to") or got["as_of"]) >= _add(got["as_of"], -EMPTY_ALERT_DAYS):
            out.append({"kind": "REMITS_NEVER_CAME", "severity": "high", "payer_group": None, "n": w["missing"], "cents": 0,
                        "key": ("REMITS_NEVER_CAME", "weekends", w["since"]),
                        "title": f"Remittances missing from every payer: those of {_weekends_of(w)}",
                        "detail": {"note": f"{_weekends_said(w)} {_who(not w.get('to') and w.get('went_on', True))}"}})
    for p in got.get("payers") or []:
        if p.get("to") and p.get("claims") and not p.get("unseen_claims"):
            continue                                        # it ended, and every claim's answer is known: nothing to act on
        what = (_gaps_said(p, tense=False) if _gaps(p) and not p.get("to")
                else f"no remittance on file for {_n(p.get('claims') or 0)} sent from {_day((p.get('weeks') or [{}])[0].get('week') or p['since'])}")
        out.append({"kind": "REMITS_NEVER_CAME", "severity": "high" if not p.get("to") else "medium", "payer_group": p["payer_group"],
                    "key": ("REMITS_NEVER_CAME", p["payer_group"], p["payer_kind"], p["since"]), "n": p.get("unseen_claims") or 0,
                    "cents": p.get("unseen_cents") or 0, "title": f"Remittances missing from {p['payer_group']}: {what}",
                    "detail": {"note": f"{words(p)} {_who()}"}})
    return out
