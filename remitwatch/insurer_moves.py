"""Prices that moved, and plans that are new: a part of the insurer map (insurer_map.BESIDE), the page "Price changes" and what the alerts
say of a plan.

A price of the map is the usual amount of a year of service. Where an insurer changes it inside the year, the year holds two prices, and the
one that counts is the later. changes() finds that on the days and amounts of a row's own full-price lines; the build reads the row's price
on the lines since (insurer_map._Build._rows_of), and every figure that stands on a price then stands on the price now. Detection's own
rate, and so the worklist, is read as before.

What the remittances show is that a service was paid one amount and is now paid another. They do not show why: nobody here says that the
insurer changed its contract, or that a few payments at the end are no mistake."""
from __future__ import annotations

import sqlite3
from bisect import bisect_left
from collections import Counter, defaultdict
from typing import Iterable, Iterator, NamedTuple

from . import insurer_map as im
from .detect import full_rate, real_day

TABLES: tuple[str, ...] = ("imap_moves", "imap_new_plans")
DDL: tuple[str, ...] = (
    """CREATE TABLE IF NOT EXISTS imap_moves (            -- one row a change of a code row's price in the price's year of service or the one
        --                                     before (first_month: since when one is told as a change)
        cell_id INTEGER, month TEXT,        -- of service: the first at the price since
        inside INTEGER,                     -- 1: inside a year of service. 0: between the year before and this one, whose January month is
        day TEXT,                           -- the first day of service at the price since (0: January 1). For the readers' own use, never shown
        before_cents INTEGER, now_cents INTEGER,
        lines_before INTEGER, lines_now INTEGER,        -- the plan's own full-price lines on each side, up to the next change
        year_cents INTEGER,                 -- what its year of services comes to at the price since, less what it does at the one before
        list_month TEXT,                    -- inside a year: the month its price list's own price moved so, where the plan went with it. NULL
        --                                     where the plan's own payments alone tell the change
        PRIMARY KEY (cell_id, day, inside))""",
    """CREATE TABLE IF NOT EXISTS imap_new_plans (        -- the plans whose first payment is of the last NEW_MONTHS months
        plan_id TEXT PRIMARY KEY, first_month TEXT,
        was_plan_id TEXT, was_patients INTEGER,         -- the insurer's plan most of its patients were on before, and how many: MIN_PATIENTS
        --                                                 or more, else NULL
        insurer_new INTEGER)                -- 1: the insurer itself has no earlier payment on file""",
)

# ------------------------------------------------------------------------------------------------------------- the change itself
SIDE_LINES = im.FEW_LINES       # lines on each side of a change (on fewer no amount is shown at all)...
SIDE_SHARE = im.PRICE_SHARE     # ...and this share of them at one amount
WRONG_SIDE = 10         # one in so many of a price's lines may lie where another price was paid: a visit the insurer priced late, or a
#                         correction. Two prices side by side all year (two products, two clinicians) have far more. So of nine lines or
#                         fewer none may: of five and five in any order, one in 126 looks like a change; with a stray one of each, one in 5
FACE_LINES = 3          # so an amount on fewer lines is the price of no side: SIDE_SHARE of SIDE_LINES
ODD = 10                # an amount on fewer than one in so many lines as were paid half of it is odd itself, and they are no halves
SWITCH = 2              # a stretch at another price has to explain more lines than this, or it is a few lines and no stretch
MOST_PRICES = 8         # the amounts a year is cut by, the most common first


class Move(NamedTuple):
    """One change of a price inside a year of service: the first day at the price since, what one unit was allowed before and is now (in
    cents), and the full-price lines on each side, second procedures left out, from the change before it and to the one after it."""
    day: str
    before: int
    now: int
    lines_before: int
    lines_now: int


def changes(points: Iterable[tuple], halves: bool = True) -> list[Move]:
    """The changes of a price, from the days of service and amounts of its full-price lines in one year, the oldest first; the last one's
    `now` is the price now. None where the lines do not fall into an earlier and a later part: SIDE_LINES lines on each side, SIDE_SHARE of
    them at one amount, the two further apart than SAME_PRICE, and no more than one in WRONG_SIDE of either amount's lines where another was
    paid. All lines of one day are on one side.

    `halves`: a code the multiple-procedure rule cuts (detect.is_surgical). Its second procedures are no evidence of a price. A point's third
    says whether another procedure was done that day (insurer_map._beside_another), and halved() which of those were paid as a second one.
    Two prices half of one another are never told to be one that moved, nor two about half where most lines at the lower one were beside another
    procedure (_Side.alone); nor are two so far apart that the lower can be half of a price where nothing shows that it is one itself (_Side.full)."""
    seen = Counter((day, per, bool(halves and beside and beside[0])) for day, per, *beside in points if day and per > 0)
    real = {day for day in {day for day, _per, _beside in seen} if real_day(day)}
    lines = sorted((*of, n) for of, n in seen.items() if of[0] in real)     # (a day's alike as one, with their number: a large price list has thousands)
    kinds, every = _kinds(lines), Counter()
    for (per, _beside), n in kinds.items():
        every[per] += n
    faces = _faces(every)
    if len(faces) < 2 or sum(every.values()) < 2 * SIDE_LINES:
        return []
    cut = set(full_rate(every, halves=halves)["half"])      # (half of a usual amount of the year: second procedures, whatever else is known)
    price_of = {per: None if per in cut else next((i for i, face in enumerate(faces) if _same(per, face)), None) for per in every}
    suits = {per: [i for i, face in enumerate(faces) if about_half(per, face) and _near(every, face) >= _needed(kinds, per)] for per, beside in kinds if beside}
    days: dict[str, Counter] = defaultdict(Counter)         # how many lines a day has (None), and how many of them say or suit each price
    for day, per, beside, n in lines:
        for price in (None, price_of[per], *(suits[per] if beside else ())) if price_of[per] is not None else ():
            days[day][price] += n
    if not days:
        return []       # (each amount paid often enough is about half of a rarer one: none of them can be the price)
    year, stretches = _Year(lines, cut, price_of), _stretches(days, len(faces))
    while len(stretches) > 1:
        sides = year.sides(stretches)
        weak = next((j for j in reversed(range(len(sides))) if not sides[j].price), None)
        if weak is not None:
            del stretches[weak]         # (its lines go to the stretch before it, the first one's to the one after)
        elif halves and (twice := _twice(faces, price_of, stretches, sides)):
            j, price = twice
            until = sides[j + 1].start if j + 1 < len(sides) else "9"
            lines = [(day, per, beside or sides[j].start <= day < until and price_of[per] == stretches[j][0], n) for day, per, beside, n in lines]
            year, stretches[j] = _Year(lines, cut, price_of), (price, stretches[j][1])
        else:
            break
        stretches = [s for j, s in enumerate(stretches) if not j or s[0] != stretches[j - 1][0]]
    if len(stretches) < 2:
        return []
    of, wrong = Counter(), Counter()    # a price's lines, and those of them in a stretch of another
    for (price, _day), side in zip(stretches, sides):
        for per, n in side.lines.items():
            of[price_of[per]] += n
            wrong[price_of[per]] += n if price_of[per] != price else 0
    out: list[Move] = []
    for j in reversed(range(1, len(stretches))):
        was, side = sides[j - 1], sides[j]
        low, high = sorted((was, side), key=lambda s: s.price)
        if any(WRONG_SIDE * wrong[p] > of[p] for p in (stretches[j - 1][0], stretches[j][0])) \
                or halves and (near_half(low.price, high.price) or not low.alone and about_half(low.price, high.price)
                               or not low.full and far_below(low.price, high.price)):
            break                       # (what came before this one is not told either: the price now has to follow from the last)
        out.append(Move(side.start, was.price, side.price, sum(was.lines.values()), sum(side.lines.values())))
    return out[::-1]


def _kinds(lines: Iterable[tuple[str, int, bool, int]]) -> Counter:
    """How many of some lines there are of each amount, beside another procedure of the day and alone."""
    out: Counter = Counter()
    for _day, per, beside, n in lines:
        out[per, beside] += n
    return out


def may_move(amounts: Counter) -> bool:
    """Whether a year's amounts hold more than one that could be a price: with no such two there is no change to look for."""
    return len(_faces(amounts)) > 1


_same = im._same_price


def about_half(low: int, high: int) -> bool:
    """Whether an amount is what a second procedure of the day is paid of a price: 40 to 60 percent."""
    return 4 * high <= 10 * low <= 6 * high


def near_half(low: int, high: int) -> bool:
    """Whether nobody can tell an amount from half of a price: 45 to 55 percent."""
    return 9 * high <= 20 * low <= 11 * high


def far_below(low: int, high: int) -> bool:
    """Whether an amount is so far below a price, by more than 30 percent, that double of it is nearer."""
    return 10 * low < 7 * high


def halved(lines: Iterable[tuple[int, bool]] | Counter, price: int = 0) -> set[tuple[int, bool]]:
    """The second procedures among some lines of a code on one side of a change, each (what it was allowed, whether another procedure was done
    that day): those done beside another whose amount is about half of one that enough others there were paid in full (_needed). `price`: the
    price of that side, where it is known: then so is any line at half of it (SAME_PRICE), whatever is known of the day."""
    every = Counter(lines)
    full, about, out = Counter(), {}, set()         # what lines were paid in full there: amount -> how many, and how many about it
    for per in sorted({per for per, _beside in every}, reverse=True):
        if price and _same(2 * per, price):
            out |= {(per, False), (per, True)}
            continue
        second = bool(every[per, True] and price and about_half(per, price))
        if every[per, True] and not second and (there := [whole for whole in full if about_half(per, whole)]):
            about |= {whole: _near(full, whole) for whole in there if whole not in about}       # (counted once: no amount from here down is about it)
            second = max(about[whole] for whole in there) >= _needed(every, per)
        if second:
            out.add((per, True))
        if n := every[per, False] + (0 if second else every[per, True]):
            full[per] = n
    return out


def _near(lines: Counter, per: int) -> int:
    """How many lines were paid an amount, to SAME_PRICE."""
    return sum(n for amount, n in lines.items() if _same(amount, per))


def _needed(lines: Counter, per: int) -> float:
    """On how many lines an amount about twice as high has to be paid for what procedures done beside another were paid to be half of it. For a
    first procedure stands beside another too, and a few payments at double are what is odd then. So on more than the lower one was paid on to
    procedures done alone (of `lines`), and on one in ODD of all it was paid on."""
    alone, others = (sum(n for (amount, beside), n in lines.items() if beside == those and _same(amount, per)) for those in (False, True))
    return max(alone + 1, (alone + others) / ODD)


def _faces(every: Counter) -> list[int]:
    """The amounts that can be the price of a side: each on lines enough to be SIDE_SHARE of SIDE_LINES, the most common first (of two as
    common the higher), those nearer than SAME_PRICE as one."""
    faces: list[int] = []
    for per, n in sorted(every.items(), key=lambda x: (-x[1], -x[0])):
        if n >= FACE_LINES and not any(_same(per, face) for face in faces):
            faces.append(per)
    return faces[:MOST_PRICES]


def _stretches(days: dict[str, Counter], prices: int) -> list[tuple[int, str]]:
    """The year cut into stretches of one price each, [(the price, the day it begins)]: the cut that leaves the fewest lines at another
    price than their stretch's (a second procedure about half of it is not at another), a change counted as SWITCH lines; of two such cuts
    the one with fewer stretches."""
    order = sorted(days)
    best = [(0, 1, ((p, order[0]),)) for p in range(prices)]
    for day in order:
        lines, (cost, n, path) = days[day][None], min(best, key=lambda b: b[:2])
        best = [(cost + SWITCH, n + 1, (*path, (p, day))) if (cost + SWITCH, n + 1) < best[p][:2] else best[p] for p in range(prices)]
        best = [(cost + lines - days[day][p], n, path) for p, (cost, n, path) in enumerate(best)]
    return list(min(best, key=lambda b: b[:2])[2])


class _Side(NamedTuple):
    """A stretch as its lines say it: the day of its first line at its own price, that price (0 where they say none: too few of them, or too
    few that agree), what its lines were allowed without the second procedures, whether one of them shows that the price is no half of
    another (a line at it was done alone, or a second procedure was paid half of it), and whether at least half of the lines at it were done
    alone."""
    start: str
    price: int
    lines: Counter
    full: bool
    alone: bool


class _Year:
    """The lines of a year, so that what a stretch of it holds is known at once: those of each kind with their days, and how many there were
    before each. (On a large price list the prices can change places a hundred times before the weak stretches are gone.)"""

    def __init__(self, lines: list[tuple[str, int, bool, int]], cut: set[int], price_of: dict[int, int | None]):
        self.cut, self.price_of = cut, price_of
        self.of: dict[tuple[int, bool], tuple[list[str], list[int]]] = {}
        self.known: dict[tuple[int, str, str], _Side] = {}
        for day, per, beside, n in lines:       # (the oldest first)
            days, before = self.of.setdefault((per, beside), ([], [0]))
            days.append(day)
            before.append(before[-1] + n)

    def sides(self, stretches: list[tuple[int, str]]) -> list[_Side]:
        """Each stretch as its lines say it. The first begins with the year, each other with its first line at its own price."""
        starts = [self._first(*of) if j else "" for j, of in enumerate(stretches)] + ["9"]
        for j, (price, _begins) in enumerate(stretches):
            if (price, starts[j], starts[j + 1]) not in self.known:
                self.known[price, starts[j], starts[j + 1]] = self._side(price, starts[j], starts[j + 1])
        return [self.known[price, starts[j], starts[j + 1]] for j, (price, _begins) in enumerate(stretches)]

    def _first(self, price: int, begins: str) -> str:
        return min((days[at] for (per, _beside), (days, _n) in self.of.items()
                    if self.price_of[per] == price and (at := bisect_left(days, begins)) < len(days)), default="9")

    def _side(self, price: int, start: str, end: str) -> _Side:
        """(Second procedures at half of a price that FACE_LINES lines were paid are lines that say it too, where it takes them to have
        SIDE_LINES.)"""
        there = Counter({kind: n for kind, (days, before) in self.of.items() if (n := before[bisect_left(days, end)] - before[bisect_left(days, start)]) > 0})
        seconds = halved(Counter({l: n for l, n in there.items() if l[0] not in self.cut})) | {l for l in there if l[0] in self.cut}
        amounts, at = Counter(), Counter()      # what the others were allowed; and those at the price: beside another procedure, and alone
        for (per, beside), n in there.items():
            if (per, beside) not in seconds:
                amounts[per] += n
                at[beside] += n if self.price_of[per] == price else 0
        read = full_rate(amounts, halves=False)
        halves = sum(n for l, n in there.items() if l in seconds and _same(2 * l[0], read["mode"])) if read else 0
        n = sum(amounts.values()) + (halves if sum(at.values()) >= max(FACE_LINES, halves / ODD) else 0)
        told = read and n >= SIDE_LINES and read["share"] >= SIDE_SHARE and self.price_of[read["mode"]] == price
        return _Side(start, read["mode"] if told else 0, amounts, bool(halves or at[False]), at[False] >= at[True])


def _twice(faces: list[int], price_of: dict[int, int | None], stretches: list[tuple[int, str]], sides: list[_Side]) -> tuple[int, int] | None:
    """A stretch whose lines agree on half of what FACE_LINES others of them were paid, or one in ODD where that is more, far below the price
    beside it (of the stretch before, the first one's of the one after): most were second procedures, and the map does not know what else was
    done. Which stretch, and what its price is then. (Near the price beside it that amount is the price, and the few at double are odd.)"""
    for j, (price, _begins) in enumerate(stretches):
        double = next((i for i, face in enumerate(faces) if _same(face, 2 * faces[price])), None)
        half, whole = (sum(n for per, n in sides[j].lines.items() if price_of[per] == p) for p in (price, double))
        if double is not None and whole >= max(FACE_LINES, half / ODD) and far_below(faces[price], faces[stretches[j - 1 if j else 1][0]]):
            return j, double
    return None


# ---------------------------------------------------------------------------------------------------------------- the two tables
NEW_MONTHS = 3          # a plan is new while its first payment is of the last so many full months, or of this one


def work(build) -> dict[str, list[tuple]]:
    """The rows of TABLES, from a build whose prices are read."""
    return {"imap_moves": list(_moves(build)), "imap_new_plans": list(_new_plans(build))}


def first_month(conn: sqlite3.Connection) -> str:
    """The month of service from which on a change of imap_moves is told, on the page, in an alert and in an answer: the first of the map's 12.
    (The table has the older ones too: a clinician's payments are held to the price of their days.) After every month where no map is on file."""
    return (im.info(conn).get("months") or {}).get("from") or "~"


def told(conn: sqlite3.Connection) -> list[dict]:
    """The changes as a reader is told them: those from first_month on, and two of one price in one month as one, from the price before the first
    of them to the one since the last. (A new year can begin with a price that stands for two weeks.) None where that is the same price."""
    out: dict[tuple[int, str], dict] = {}
    for r in conn.execute("SELECT * FROM imap_moves WHERE month >= ? ORDER BY cell_id, day, inside", (first_month(conn),)):
        m, first = dict(r), out.get((r["cell_id"], r["month"]))
        out[m["cell_id"], m["month"]] = m if not first else m | {
            "before_cents": first["before_cents"], "lines_before": first["lines_before"], "year_cents": first["year_cents"] + m["year_cents"]}
    return [m for m in out.values() if not _same(m["before_cents"], m["now_cents"])]


def _moves(build) -> Iterator[tuple]:
    """Each change of each code row's price: those inside the year before its price's, the step between the two years (where last year's price
    was read the same way), and those inside its own year."""
    from .insurer_map_read import _today
    for cell, year, now, before, last, money in build.moved:
        first, lines = (now.moves[0].before, now.moves[0].lines_before) if now.moves else (now.cents, now.year_lines)
        def inside(price) -> list[tuple]:
            return [(1, m, price.with_list[1] if price.with_list and price.with_list[0] == m.day else None) for m in price.moves]
        steps = inside(before) if before else []
        if last and not _same(first, last):
            steps.append((0, Move(f"{year}-01-01", last, first, before.moves[-1].lines_now if before.moves else before.year_lines, lines), None))
        today = _today(money)
        for within, m, with_list in (*steps, *inside(now)):
            if m.now:
                yield (cell, m.day[:7], within, m.day, m.before, m.now, m.lines_before, m.lines_now,
                       im.rounded(today * (m.now - m.before), now.cents), with_list)


def _new_plans(build) -> Iterator[tuple]:
    """The plans with a row of their own (so MIN_PATIENTS or more) whose first payment is of the last months, on a file that goes back 12
    months or more: on a shorter one every plan would look new."""
    if not build.months or build.months["n"] < 12:
        return
    y, m = divmod(12 * int(build.last[:4]) + int(build.last[5:7]) - NEW_MONTHS, 12)
    since = f"{y:04d}-{m + 1:02d}"
    new = {row: first for row in build.rows if not row.fold and (first := min(row.months & build.paid_months, default="")) >= since}
    if not new:
        return
    patients: dict = defaultdict(set)
    begins: dict[str, str] = {}             # an insurer -> the month of its first payment
    for i, l in build._numbered(build.lines):
        row, insurer = build.row_of[l.iprod], build.products[l.iprod].family
        if l.month in build.paid_months and l.month < begins.get(insurer, "~"):
            begins[insurer] = l.month
        if row in new and build.who[i]:
            patients[row].add(build.who[i])
    theirs = set().union(*patients.values())
    were: dict = defaultdict(dict)          # (an insurer, a plan of it with a row of its own) -> the new plans' patients on it, each from which month
    for i, l in build._numbered(build.lines):
        row, who = build.row_of[l.iprod], build.who[i]
        if who in theirs and l.month in build.paid_months and row not in new and not row.fold and row.plan_id:
            on = were[build.products[l.iprod].family, row]
            on[who] = min(l.month, on.get(who, l.month))
    for row, first in new.items():
        insurer = row.plans[0][0]
        n, was = max(((sum(1 for who in patients[row] if on.get(who, first) < first), old.plan_id) for (of, old), on in were.items() if of == insurer),
                     default=(0, None))
        enough = n >= im.MIN_PATIENTS and 2 * n >= len(patients[row])
        yield row.plan_id, first, was if enough else None, n if enough else None, int(begins.get(insurer, "") >= since)


# ------------------------------------------------------------------------------------------------------------ the shape of the answer
# /api/insurers/moves takes nothing. As insurer_map._SHAPES writes the others down
_SHAPES = """
MovesAnswer + Answer: /api/insurers/moves
  failed              text?       the error's type where the newest build could not make this part of the map; the lists are then empty
  since               month?      the changes are of services from this month on: the first of `months`
  down                [MoveGroup] services now paid less than before, the group with the largest change in dollars first
  up                  [MoveGroup] services now paid more
  medicare            [MoveGroup] both ways: moved as Medicare's own fee did from the year before, to a cent or a quarter of its change
  apart               [MoveGroup] both ways: drugs, skin substitutes and radiation, which are priced by the product or counted apart
  long_enough         flag        the file goes back 12 months or more: on a shorter one no plan can be told to be new
  new_plans           [NewPlan]   the most patients first
MoveGroup: the prices that moved at one price list, or at one plan that shares none, one way
  name                text        the plan's where there is one, else the price list's
  insurer             text
  negotiable          flag        whether the practice can negotiate with one of the plans
  plans               [PlanName]  those they moved at, the most allowed first
  year_cents          cents       what the year's services come to at the new prices, less what they do at the old ones: its rows added up
  codes               count
  rows                [MoveRow]   the largest change in dollars first
MoveRow + Service: one change of one price, of all the plans it was the same for
  plan                PlanName?   the plan it moved at, where it is not every plan of the group; null for several
  plans_n             count       at how many
  month               month       of service: the first at the new price. Where inside is false, the January of the year
  inside              flag        inside a year; false: between the price of the year before and this year's
  before_cents        cents
  now_cents           cents       the price from then on; where it moved again, that is a row of its own
  change              share
  medicare_change     share?      what Medicare's fee did from the year before to that one; null where it is not known
  lines_before        count       their own full-price payments at each side
  lines_now           count
  year_cents          cents
  few_patients        flag        as in CodeRow: each of its plans' rows has it
  asked               flag        the worklist asks for the difference on payments since: it may be a mistake
NewPlan: a plan that paid first in the last months. It may be one the practice knows under another name
  plan_id             id
  name                text
  insurer             text
  first_month         month
  patients            count       MIN_PATIENTS or more
  allowed_cents       cents       in the months
  was                 PlanName?   the insurer's plan that paid for most of its patients before
  was_patients        count?      how many of them: MIN_PATIENTS or more; null with was
  insurer_new         flag        the insurer has no earlier payment on file: its remittances themselves may have begun to come then
"""
SHAPES = {**im.SHAPES, **im.read_shapes(_SHAPES, im.SHAPES)}
CHOICES = im.CHOICES
ANSWERS = {"/api/insurers/moves": "MovesAnswer"}
