"""Prices that moved and plans that are new (remitwatch/insurer_moves.py, and what the map's rows, its answers and its page say of a
price that changed inside a year).

The first tests are of the finder alone, on days and amounts. The rest run detection and the map on invented remittances, on both kinds of
store: the server's file and the image held in memory. Everything is invented: names, member numbers, plan names and amounts."""
from __future__ import annotations

import calendar
import json
import os
import random
import shutil
import subprocess
import sys
import time
from collections import defaultdict
from datetime import date, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import activity, api, insurer_map as im, insurer_map_read as read, insurer_moves as moves, runtime  # noqa: E402
from remitwatch.store import Store  # noqa: E402
from tests import imap_world as world  # noqa: E402
from tests.test_insurer_map import ANTHEM, UNITED, build, cell, got, plan, staff  # noqa: E402
from tests.test_plan_rates import DOC, DOC2, DR, NP, NR, types, visit  # noqa: E402
from tests.test_sizes_and_rates import World  # noqa: E402


# ------------------------------------------------------------------------------------------------------------- the change itself
def on(first: str, n: int, per: int, every: int = 7) -> list[tuple[str, int]]:
    """`n` lines at one amount, one each `every` days from a day of service."""
    day = date.fromisoformat(first)
    return [((day + timedelta(days=every * k)).isoformat(), per) for k in range(n)]


def found(*points) -> list[tuple]:
    return [tuple(m) for m in moves.changes([p for of in points for p in of])]


def test_a_price_that_moves_in_july():
    assert found(on("2026-01-05", 20, 7200), on("2026-07-06", 12, 6500)) == [("2026-07-06", 7200, 6500, 20, 12)]
    # the order the lines come in says nothing
    lines = on("2026-01-05", 20, 7200) + on("2026-07-06", 12, 6500)
    random.Random(7).shuffle(lines)
    assert found(lines) == [("2026-07-06", 7200, 6500, 20, 12)]
    assert found(on("2026-01-05", 20, 7200), on("2026-07-06", 12, 8000)) == [("2026-07-06", 7200, 8000, 20, 12)]        # a rise as a cut


def test_five_lines_on_each_side_and_no_fewer():
    assert found(on("2026-01-05", 5, 7200), on("2026-07-06", 5, 6500)) == [("2026-07-06", 7200, 6500, 5, 5)]
    assert found(on("2026-01-05", 30, 7200), on("2026-10-06", 4, 6500)) == []
    assert found(on("2026-01-05", 4, 7200), on("2026-07-06", 30, 6500)) == []
    assert found([]) == [] and found(on("2026-01-05", 40, 7200)) == []


def test_sixty_percent_of_each_side_at_one_amount():
    odd = [("2026-07-08", 3100), ("2026-07-09", 4100)]
    assert found(on("2026-01-05", 20, 7200), on("2026-07-06", 3, 6500), odd) == [("2026-07-06", 7200, 6500, 20, 5)]        # 3 of 5
    assert found(on("2026-01-05", 20, 7200), on("2026-07-06", 4, 6500), odd, [("2026-07-10", 5100)]) == []               # 4 of 7
    before = [("2026-02-0%d" % d, 1000 * d) for d in range(1, 4)]
    assert found(on("2026-01-05", 5, 7200), before, on("2026-07-06", 9, 6500)) == [("2026-07-06", 7200, 6500, 8, 9)]
    assert found(on("2026-01-05", 5, 7200), before, [("2026-02-04", 4000)], on("2026-07-06", 9, 6500)) == []              # 5 of 9


def test_two_amounts_within_a_percent_are_one_price():
    assert found(on("2026-01-05", 20, 10000), on("2026-07-06", 20, 10100)) == []
    assert found(on("2026-01-05", 20, 10000), on("2026-07-06", 20, 10102)) == [("2026-07-06", 10000, 10102, 20, 20)]
    # the new price itself to a cent or so
    assert found(on("2026-01-05", 20, 10000), on("2026-07-06", 9, 8000), on("2026-07-07", 3, 8001)) == [("2026-07-06", 10000, 8000, 20, 12)]


def test_two_prices_side_by_side_are_no_change():
    """Two products, or two clinicians, each at a price of their own all year."""
    both = on("2026-01-05", 20, 7200, 14), on("2026-01-09", 20, 6500, 14)
    assert found(*both) == []
    # ...and one of the two that only began in July, or ended in June: the other went on being paid
    assert found(on("2026-01-05", 40, 7200), on("2026-07-09", 12, 6500, 14)) == []
    assert found(on("2026-01-05", 12, 6500), on("2026-01-06", 40, 7200)) == []
    # by chance alone: the same two prices in a thousand orders of 11 and 11 lines
    told = 0
    for seed in range(1000):
        amounts = [7200] * 11 + [6500] * 11
        random.Random(seed).shuffle(amounts)
        told += bool(moves.changes([(day, per) for (day, _), per in zip(on("2026-01-05", 22, 0, 14), amounts)]))
    assert told <= 5, told


def test_at_most_one_line_in_ten_on_the_wrong_side():
    """An insurer's own correction, or a visit it priced late: not a second price. Under ten lines there is no room for one."""
    old, new = on("2026-01-05", 20, 7200), on("2026-07-06", 20, 6500)
    assert found(old, new, [("2026-08-01", 7200), ("2026-08-15", 7200)]) == [("2026-07-06", 7200, 6500, 20, 22)]        # 2 of 22
    assert found(old, new, [("2026-08-01", 7200), ("2026-08-15", 7200), ("2026-08-29", 7200)]) == []                    # 3 of 23
    assert found(old, new, [("2026-02-01", 6500), ("2026-02-15", 6500)]) == [("2026-07-06", 7200, 6500, 22, 20)]
    assert found(old, new, [("2026-02-01", 6500), ("2026-02-15", 6500), ("2026-03-01", 6500)]) == []
    assert found(on("2026-01-05", 8, 7200), new, [("2026-08-01", 7200)]) == []                                          # 1 of 9
    assert found(on("2026-01-05", 9, 7200), new, [("2026-08-01", 7200)]) == [("2026-07-06", 7200, 6500, 9, 21)]         # 1 of 10


def test_a_price_that_moves_back_is_two_changes():
    assert found(on("2026-01-05", 14, 7200), on("2026-05-04", 10, 6500), on("2026-08-03", 11, 7200)) == [
        ("2026-05-04", 7200, 6500, 14, 10), ("2026-08-03", 6500, 7200, 10, 11)]


def test_more_than_one_change_in_a_year():
    assert found(on("2026-01-05", 10, 7200), on("2026-04-06", 10, 7000), on("2026-08-03", 10, 6500)) == [
        ("2026-04-06", 7200, 7000, 10, 10), ("2026-08-03", 7000, 6500, 10, 10)]


def test_a_few_lines_at_the_end_undo_no_change():
    """Three late lines at the old amount: too few to be the price again, and few enough beside the forty to be no second price."""
    assert found(on("2026-01-05", 40, 7200, 3), on("2026-07-06", 20, 6500, 3), on("2026-10-05", 3, 7200)) == [("2026-07-06", 7200, 6500, 40, 23)]


@pytest.mark.parametrize("lines, told", [
    ([7200] * 9 + [6500] * 2 + [7200] + [6500] * 2, (9, 5)),            # one late visit at the old price, among only five since
    ([7200] * 2 + [6500] + [7200] * 2 + [6500] * 9, (5, 9))])           # one early at the new price, among only five before
def test_one_stray_line_hides_no_change(lines, told):
    day = date(2026, 3, 2)
    (move,) = found([((day + timedelta(days=k)).isoformat(), per) for k, per in enumerate(lines)])
    assert move == ((day + timedelta(days=told[0])).isoformat(), 7200, 6500, *told)


def test_a_stretch_that_says_no_price_is_no_change():
    """Five at $65.00 among four other amounts, between twenty and ten at $72.00: the middle agrees on nothing, and the price is one all year."""
    odd = [(day, per) for (day, _p), per in zip(on("2026-04-01", 9, 0, 3), (6500, 5100, 6500, 5300, 6500, 5500, 6500, 5700, 6500))]
    assert found(on("2026-01-05", 20, 7200, 4), odd, on("2026-06-01", 10, 7200)) == []


def test_nothing_is_told_where_the_last_price_does_not_follow():
    """$72.00, $65.00 and $58.00, each in its own part of the year, but two of the fourteen at $58.00 are from before. What it pays now is then not
    sure, and the first change alone would be told as if it were the last."""
    first, second, third = on("2026-01-05", 15, 7200), on("2026-04-20", 15, 6500), on("2026-08-03", 12, 5800)
    assert [m[1:3] for m in found(first, second, third)] == [(7200, 6500), (6500, 5800)]
    assert found(first, second, third, [("2026-02-04", 5800), ("2026-05-20", 5800)]) == []


def test_of_two_ways_to_cut_a_year_the_one_with_fewer_changes_counts():
    """$68.00 in February, $72.00 on four days of March, $68.00 on two, and $69.00 from April on: as three changes the year leaves no payment at another
    price, and as the one of April it leaves the four of March. A change counts as two payments, so both come to six."""
    days = {6800: ("02-19", "02-19", "02-21", "02-21", "03-09", "03-13"), 7200: ("03-03", "03-04", "03-05", "03-08"),
            6900: ("04-02", "04-04", "04-06", "04-07", "04-08")}
    assert found([(f"2026-{day}", per) for per, of in days.items() for day in of]) == [("2026-04-02", 6800, 6900, 10, 5)]


def test_the_lines_of_one_day_are_on_one_side():
    same_day = [("2026-07-06", 7200)]
    assert found(on("2026-01-05", 20, 7200), same_day, on("2026-07-06", 12, 6500)) == [("2026-07-06", 7200, 6500, 20, 13)]
    assert found([("2026-07-06", 7200)] * 10, [("2026-07-06", 6500)] * 10) == []


def test_forty_thousand_payments_at_two_prices_are_read_in_a_moment():
    """The payments of a large price list, two prices side by side all year. (Cut anew for each payment it took more than a minute.)"""
    draw = random.Random(3)
    lines = [((date(2026, 1, 1) + timedelta(days=draw.randrange(365))).isoformat(), draw.choice((7200, 6500))) for _ in range(40 * 1000)]
    began = time.process_time()
    assert found(lines) == [] and time.process_time() - began < 3


def test_a_procedure_at_half_and_a_day_no_calendar_has_say_nothing():
    halves = on("2026-02-02", 6, 3600), on("2026-07-20", 6, 3250)
    assert found(on("2026-01-05", 20, 7200), on("2026-07-06", 12, 6500), *halves) == [("2026-07-06", 7200, 6500, 20, 12)]
    assert found(on("2026-01-05", 20, 7200), on("2026-07-06", 12, 6500), [("2026-02-30", 6500)] * 9, [("", 6500)] * 9, [(None, 6500)]) == [
        ("2026-07-06", 7200, 6500, 20, 12)]
    # where the code is none the multiple-procedure rule cuts, half is an amount as any other
    assert moves.changes(on("2026-01-05", 20, 7200) + on("2026-07-06", 12, 3600), halves=False) == [("2026-07-06", 7200, 3600, 20, 12)]


def seconds(points):
    """The same lines, each done beside another procedure that day, as the map knows it (insurer_map._beside_another)."""
    return [(day, per, True) for day, per in points]


OLD = on("2026-01-05", 20, 10000)
WAS = OLD, seconds(on("2026-01-06", 10, 5000))          # $100.00, and second procedures at half of it
NOW = on("2026-07-06", 4, 8000, 20)
ODD = [("2026-08-0%d" % d, 9000) for d in (3, 4, 5)]


@pytest.mark.parametrize("lines, says", [
    # $100.00 to $80.00, most lines since at half of it: down 20 percent, on the four that say it
    ((*WAS, NOW, seconds(on("2026-07-07", 30, 4000, 3))), [("2026-07-06", 10000, 8000, 20, 4)]),
    # ...also where the map does not know what else was done that day
    ((*WAS[:1], on("2026-01-06", 10, 5000), NOW, on("2026-07-07", 30, 4000, 3)), [("2026-07-06", 10000, 8000, 20, 4)]),
    # one line at $92.00 and five at half of it: too few to tell, and $46.00 is no price
    ((*WAS, [("2026-09-07", 9200)], seconds(on("2026-09-08", 5, 4600))), []),
    ((*WAS[:1], on("2026-01-06", 10, 5000), [("2026-09-07", 9200)], on("2026-09-08", 5, 4600)), []),
    # three at the price and two at half of it are five lines that say so; two and five are not, nor are three and any other share of it
    ((*WAS, on("2026-09-07", 3, 9200), seconds(on("2026-09-08", 2, 4600))), [("2026-09-07", 10000, 9200, 20, 3)]),
    ((*WAS, on("2026-09-07", 2, 9200), seconds(on("2026-09-08", 5, 4600))), []),
    ((on("2026-01-05", 3, 7000), seconds(on("2026-01-06", 2, 3500)), on("2026-02-02", 30, 10000, 5), on("2026-09-07", 2, 7000), seconds(on("2026-09-08", 5, 3500))), []),
    ((*WAS, on("2026-09-07", 3, 9200), seconds(on("2026-09-08", 9, 4300))), []),
    ((*WAS, on("2026-09-07", 5, 9200), seconds(on("2026-09-08", 9, 4300))), [("2026-09-07", 10000, 9200, 20, 5)]),
    ((on("2026-01-05", 3, 10000), seconds(on("2026-01-06", 2, 5000)), on("2026-07-06", 10, 8000)), [("2026-07-06", 10000, 8000, 3, 10)]),
    ((on("2026-01-05", 3, 10000), seconds(on("2026-01-06", 1, 5000)), on("2026-07-06", 10, 8000)), []),
    # about half is 40 to 60 percent; what is less or more is a line at another price
    *(((OLD, on("2026-07-06", 6, 9000), seconds(on("2026-07-07", 5, per))), says) for per, says in (
        (5400, [("2026-07-06", 10000, 9000, 20, 6)]), (5401, []), (3600, [("2026-07-06", 10000, 9000, 20, 6)]), (3599, []))),
    # done alone it is a line at another price too, whatever its amount
    ((OLD, on("2026-07-06", 6, 9000), on("2026-07-07", 5, 5400)), []),
    # only second procedures since: nobody knows the price
    ((OLD, seconds(on("2026-07-06", 12, 4500))), []),
    ((OLD, seconds(on("2026-07-06", 12, 3500))), []),
    ((OLD, seconds(on("2026-07-06", 11, 3500)), on("2026-07-07", 1, 3500)), [("2026-07-06", 10000, 3500, 20, 12)]),
    ((OLD, seconds(on("2026-07-06", 12, 7000))), [("2026-07-06", 10000, 7000, 20, 12)]),
    ((OLD, seconds(on("2026-07-06", 12, 6500)), seconds(on("2026-07-07", 1, 3250))), [("2026-07-06", 10000, 6500, 20, 12)]),
    ((OLD, seconds(on("2026-07-06", 12, 6500)), seconds(on("2026-07-07", 1, 3000))), []),
    # ...nor whether it rose: two lines say $80.00, and thirty at half of it are no $40.00
    ((on("2026-01-05", 20, 6000), on("2026-07-06", 2, 8000), seconds(on("2026-07-07", 30, 4000, 3))), []),
    ((on("2026-01-05", 20, 6000), NOW, seconds(on("2026-07-07", 30, 4000, 3))), [("2026-07-06", 6000, 8000, 20, 4)]),
    # two prices half of one another (45 to 55 percent) are none that moved, however sure each
    *(((OLD, on("2026-07-06", 12, per)), says) for per, says in (
        (4499, [("2026-07-06", 10000, 4499, 20, 12)]), (4500, []), (5500, []), (5501, [("2026-07-06", 10000, 5501, 20, 12)]))),
    ((on("2026-01-05", 12, 4600), on("2026-07-06", 20, 10000, 3)), []),
    # at 40 to 60 percent one moved where at least half of the payments at the lower price are for the procedure done alone, on either side of the change
    *(((OLD, on("2026-07-06", 12, per), seconds(on("2026-07-07", 12, per))), [("2026-07-06", 10000, per, 20, 24)]) for per in (4200, 5800)),
    *(((OLD, on("2026-07-06", 12, per), seconds(on("2026-07-07", 13, per))), []) for per in (4000, 4200, 5800, 6000)),
    ((OLD, on("2026-07-06", 1, 6001), seconds(on("2026-07-07", 23, 6001))), [("2026-07-06", 10000, 6001, 20, 24)]),
    ((OLD, on("2026-07-06", 1, 3999), seconds(on("2026-07-07", 23, 3999))), [("2026-07-06", 10000, 3999, 20, 24)]),
    ((on("2026-01-05", 6, 5800), seconds(on("2026-01-06", 6, 5800)), on("2026-07-06", 20, 10000, 3)), [("2026-07-06", 5800, 10000, 12, 20)]),
    ((on("2026-01-05", 6, 5800), seconds(on("2026-01-06", 7, 5800)), on("2026-07-06", 20, 10000, 3)), []),
    # ...and what came before such a one is not told either
    ((on("2026-01-05", 10, 10000), on("2026-04-06", 10, 4500), on("2026-08-03", 10, 4200)), [("2026-08-03", 4500, 4200, 10, 10)]),
    # most were second procedures before the change
    ((on("2026-01-05", 4, 10000, 20), on("2026-01-06", 30, 5000, 5), on("2026-07-06", 20, 8000), on("2026-07-07", 10, 4000)), [("2026-07-06", 10000, 8000, 4, 20)]),
    # ...and most since July, where the price stayed as it was
    ((on("2026-01-05", 8, 10000), on("2026-07-05", 60, 5000, 2), on("2026-07-06", 3, 10000, 30)), []),
    ((on("2026-01-05", 30, 9000, 4), on("2026-06-01", 5, 10000, 5), on("2026-07-05", 30, 5000, 3), on("2026-07-06", 3, 10000, 30)),
     [("2026-06-01", 9000, 10000, 30, 8)]),
    # a price, and a few payments at double: they are what is odd
    ((on("2026-01-05", 20, 5000), on("2026-07-06", 12, 5000), [(day, 10000) for day, _per in ODD]), []),
    ((on("2026-01-05", 20, 5000), on("2026-07-06", 12, 4500), ODD), [("2026-07-06", 5000, 4500, 20, 15)]),
    # (most first procedures of a day stand beside a second one. Where three were done alone they are as many as those at double, and two are not...
    ((on("2026-01-05", 20, 5000), seconds(on("2026-07-06", 9, 4500, 3)), on("2026-07-07", 3, 4500), ODD), [("2026-07-06", 5000, 4500, 20, 15)]),
    ((on("2026-01-05", 20, 5000), seconds(on("2026-07-06", 9, 4500, 3)), on("2026-07-07", 2, 4500), ODD), []),
    # ...but three at double are too few beside more than thirty, whatever else was done)
    ((on("2026-01-05", 40, 6000, 3), on("2026-07-06", 3, 9000, 1), seconds(on("2026-07-06", 31, 4500, 3))), [("2026-07-06", 6000, 4500, 40, 34)]),
    ((on("2026-01-05", 40, 6000, 3), on("2026-07-06", 3, 9000, 1), seconds(on("2026-07-06", 30, 4500, 3))), [("2026-07-06", 6000, 9000, 40, 3)]),
    ((OLD, on("2026-07-06", 9, 6500), [("2026-02-10", 13000), ("2026-03-10", 13000), ("2026-08-12", 13000)]), [("2026-07-06", 10000, 6500, 22, 10)]),
    ((OLD, on("2026-07-06", 31, 6500, 3), on("2026-07-07", 3, 13000, 1)), [("2026-07-06", 10000, 6500, 20, 34)]),
    # (a new price about half of January's counts as halves of that all year: so many make no price of four odd payments at double either)
    ((on("2026-01-05", 20, 13000, 3), on("2026-04-06", 20, 8150, 5), on("2026-08-03", 42, 6600, 2), on("2026-08-04", 4, 13200)),
     [("2026-04-06", 13000, 8150, 20, 24)]),
    # both prices on fewer lines than their halves
    ((on("2026-01-05", 4, 10000, 20), seconds(on("2026-01-06", 30, 5000, 5)), NOW, seconds(on("2026-07-07", 30, 4000, 3))), [("2026-07-06", 10000, 8000, 4, 4)]),
])
def test_a_second_procedure_is_no_evidence_of_a_price(lines, says):
    """What insurers pay about half for because another procedure was done that day says nothing of the price, on either side of a change."""
    assert found(*lines) == says


def test_a_year_of_second_procedures_alone_has_no_price_to_move():
    """Two lines at $100.00, and four each at two amounts near half of it: none of those can be the price."""
    assert found(on("2026-01-05", 2, 10000), on("2026-02-02", 4, 5000), on("2026-07-06", 4, 4750)) == []


def test_a_code_nobody_halves_has_no_second_procedures():
    """A visit at half its price is a visit at another price, whatever else was done."""
    points = [p for of in (OLD, seconds(on("2026-07-06", 12, 4500))) for p in of]
    assert moves.changes(points) == [] and moves.changes(points, halves=False) == [("2026-07-06", 10000, 4500, 20, 12)]


# --------------------------------------------------------------------------------------------------- a plan's price, on both kinds of store
ANTHEM_PLAN, FEE = "Anthem commercial PPO", 8952          # Medicare's fee of 2026 for a 99213 in an office, where no office is known
OLD_PLAN, SMALL = "Anthem commercial PPO (OAK PPO)", "Anthem commercial PPO (MAPLE PPO)"


@pytest.fixture(params=["file", "compact"])
def w(request, tmp_path):
    """A store of either kind that remittances are fed to."""
    made = World(tmp_path, request.param)
    yield made
    made.store.close()


def came(w: World, *runs, payer: tuple[str, str] = ANTHEM) -> None:
    """Visits paid in full: (the first claim's number, how many, the first day, what each was allowed, and more), a week apart and each of a
    patient of their own. All of a month are paid on its last day, or on that of the month `paid`. `nobody`: the remittance names no clinician.
    `second`: an excision of the same patient and day is paid in full on a claim of its own."""
    by_month = defaultdict(list)
    for start, n, first, allowed, *more in runs:
        kw = {"code": "99213", "charge": "160.00", "every": 7, "nobody": False, "second": False, "paid": None} | (more[0] if more else {})
        code, charge, every, nobody, second, paid = (kw.pop(k) for k in ("code", "charge", "every", "nobody", "second", "paid"))
        for k in range(n):
            day = (date.fromisoformat(first) + timedelta(days=every * k)).strftime("%Y%m%d")
            there = by_month[paid or day[:6]]
            there.append(visit(start + k, code, charge, allowed, dos=day, **kw).replace(f"NM1*82*{DR}****XX*{DOC}~" if nobody else "\n", ""))
            if second:
                there.append(visit(50000 + start + k, "11402", "250.00", "100.00", dos=day, **kw | {"pat": start + k}))
    for month, claims in sorted(by_month.items()):
        w.remit(claims, f"{month}{calendar.monthrange(int(month[:4]), int(month[4:]))[1]}", *payer)


def run(w: World):
    """Detection and the map, with every insurer's newest remittance of November 6, 2026: the months are November 2025 to October 2026, or
    as many of them as are on file."""
    for payer in w.store.conn.execute("SELECT DISTINCT payer_name, payer_id FROM transactions").fetchall():
        w.remit([""], "20261106", *payer)
    det = w.run(today="2026-11-12")
    build(det)
    return det


def told(w: World, name: str = ANTHEM_PLAN, **by) -> tuple:
    r = cell(w, name, **{"code": "99213"} | by)
    return r["price_cents"], r["price_from"], r["price_lines"], r["moved_month"], r["moved_from_cents"]


def saved(w: World, name: str | None = None) -> list[tuple]:
    """imap_moves: the month, whether inside a year, before, now, the lines on each side, and what a year's services come to more."""
    where, at = ("1=1", ()) if name is None else ("cell_id IN (SELECT cell_id FROM imap_cells WHERE plan_id = ?)", (plan(w, name)["plan_id"],))
    return [tuple(m[k] for k in ("month", "inside", "before_cents", "now_cents", "lines_before", "lines_now", "year_cents"))
            for m in got(w.store.conn, "imap_moves", where + " ORDER BY day, inside, cell_id", *at)]


def paid_to(w: World, name: str = ANTHEM_PLAN, code: str = "99213", year: str | None = None) -> dict[str, tuple]:
    """Who is paid what: {a clinician: what most of the payments shown were allowed, on how many, of how many, the price they are held to, until
    which month it was the price, and by how much they are under it}."""
    conn = w.store.conn
    activity.refresh(conn)
    conn.execute("UPDATE provider_roster SET tier = 'physician' WHERE provider_id IN (?, ?)", (DOC, DOC2))
    d = read.who_answer(conn, plan(w, name)["plan_id"], code, year=year)
    return {r["who"]: tuple(r["cells"][0][k] for k in ("per_cents", "lines", "all_lines", "price_cents", "until", "under_cents")) for r in d["rows"]}


def shown(w: World, name: str = ANTHEM_PLAN, code: str = "99213") -> dict:
    """The plan's page: its one row of a code."""
    (row,) = [r for r in read.plan_answer(w.store.conn, plan(w, name)["plan_id"])["rows"] if r["code"] == code]
    return row


JULY = (100, 20, "2026-01-05", "72.00"), (200, 12, "2026-07-06", "65.00")


def test_the_price_now_is_the_one_since_july(w):
    """20 visits at $72.00 until May, 12 at $65.00 from July 6: the price is $65.00, on those 12, and every figure stands on it. The year's 32
    services come to $7.00 less each."""
    staff(w)
    came(w, *JULY)
    run(w)
    assert told(w) == (6500, "few", 12, "2026-07", 7200) and saved(w) == [("2026-07", 1, 7200, 6500, 20, 12, -32 * 700)]
    row = shown(w)
    assert (row["price_cents"], row["pct"], row["gain_cents"]) == (6500, round(6500 / FEE, 4), 32 * (FEE - 6500))
    assert (row["moved_month"], row["moved_from_cents"], row["change"], row["units"], row["allowed_cents"]) == ("2026-07", 7200, None, 32, 222000)


def test_twenty_payments_since_are_the_plans_own_price(w):
    staff(w)
    came(w, JULY[0], (200, 20, "2026-07-06", "65.00", {"every": 5}))
    run(w)
    assert told(w) == (6500, "plan", 20, "2026-07", 7200) and shown(w)["note"] is None


def test_few_payments_since_are_still_held_against_last_year(w):
    """24 visits at $75.00 in 2025, 20 at $72.00 in spring and 12 at $65.00 since July. Twelve alone would be too few to compare the plan's own price
    with last year's, but the plan's own 32 of this year say what both are."""
    staff(w)
    came(w, (50, 24, "2025-02-03", "75.00"), *JULY)
    run(w)
    row = shown(w)
    assert (row["price_cents"], row["last_cents"], row["change"], row["moved_from_cents"]) == (6500, 7500, round(6500 / 7500 - 1, 4), 7200)
    assert saved(w) == [("2026-01", 0, 7500, 7200, 24, 20, -32 * 300), ("2026-07", 1, 7200, 6500, 20, 12, -32 * 700)]


def test_an_item_on_a_payment_before_the_change_is_no_question_about_it(w):
    """One April visit at $50.00 is on the worklist, and none since July is: nobody asks whether the price since July is a mistake."""
    staff(w)
    came(w, (100, 12, "2026-01-05", "72.00"), (150, 1, "2026-04-20", "50.00"), (200, 25, "2026-07-06", "65.00", {"every": 4}))
    run(w)
    items = got(w.store.conn, "findings", "status = 'open' AND procedure_code = '99213'")
    assert [i["service_date"] for i in items] == ["2026-04-20"]
    assert told(w) == (6500, "plan", 25, "2026-07", 7200) and shown(w)["note"] is None


def test_an_item_since_a_rise_is_no_question_about_it(w):
    staff(w)
    came(w, (100, 14, "2026-01-05", "72.00"), (200, 25, "2026-07-06", "80.00", {"every": 4}), (300, 1, "2026-09-01", "60.00"))
    run(w)
    assert "2026-09-01" in [i["service_date"] for i in got(w.store.conn, "findings", "status = 'open' AND procedure_code = '99213'")]
    assert told(w) == (8000, "plan", 26, "2026-07", 7200) and shown(w)["note"] is None


def test_a_price_that_moved_back_is_the_first_one_again(w):
    """$72.00, then $65.00 from May, then $72.00 again from August: the price is $72.00, and both changes are kept. The 35 visits of the year
    are each worth $7.00 less at the first change, and as much more at the second."""
    staff(w)
    came(w, (100, 14, "2026-01-05", "72.00"), (200, 10, "2026-05-04", "65.00"), (300, 11, "2026-08-03", "72.00"))
    run(w)
    assert told(w) == (7200, "few", 11, "2026-08", 6500)
    assert saved(w) == [("2026-05", 1, 7200, 6500, 14, 10, -35 * 700), ("2026-08", 1, 6500, 7200, 10, 11, 35 * 700)]
    assert shown(w)["gain_cents"] == 35 * (FEE - 7200)


def test_two_clinicians_prices_side_by_side_are_no_change(w):
    staff(w)
    types(w, (DOC2, "127.80", DR, 70))
    came(w, (100, 20, "2026-01-05", "72.00", {"every": 14}), (200, 20, "2026-01-09", "65.00", {"every": 14, "npi": DOC2}))
    run(w)
    assert saved(w) == [] and told(w) == (None, "differ", 40, None, None)          # ($72.00 on 20, $65.00 on 20)


def test_a_few_payments_at_the_end_are_told_as_what_they_are(w):
    """Five October visits at $65.00 after 36 at $72.00. The price now is what those five say, on few payments of few people; and as the worklist
    asks for the difference, the row says that it may be a mistake."""
    staff(w)
    came(w, (100, 36, "2026-01-05", "72.00"), (200, 5, "2026-10-01", "65.00", {"every": 5}))
    run(w)
    assert told(w) == (6500, "few", 5, "2026-10", 7200) and cell(w, ANTHEM_PLAN, code="99213")["few_patients"] == 1
    assert shown(w)["note"] == im.NOTES["asked"]
    ((row,),) = [g["rows"] for g in read.moves_answer(w.store.conn)["down"]]
    assert (row["lines_now"], row["few_patients"], row["asked"]) == (5, True, True)
    # once the item is closed nobody asks for it any more
    w.store.conn.execute("UPDATE findings SET status = 'dismissed', status_changed_at = '9999-01-01T00:00:00+00:00'")
    assert shown(w)["note"] is None and read.moves_answer(w.store.conn)["down"][0]["rows"][0]["asked"] is False


def test_a_price_that_moved_twice_in_the_year(w):
    """$72.00, $68.00 from April and $60.00 from July, twelve visits each: the 36 at the price now are what each change and the gain are worked out on."""
    staff(w)
    came(w, (100, 12, "2026-01-05", "72.00"), (200, 12, "2026-04-06", "68.00"), (300, 12, "2026-07-06", "60.00"))
    run(w)
    assert told(w) == (6000, "few", 12, "2026-07", 6800) and shown(w)["gain_cents"] == 36 * (FEE - 6000)
    assert saved(w) == [("2026-04", 1, 7200, 6800, 12, 12, 36 * -400), ("2026-07", 1, 6800, 6000, 12, 12, 36 * -800)]
    assert sorted(r["year_cents"] for g in read.moves_answer(w.store.conn)["down"] for r in g["rows"]) == [36 * -800, 36 * -400]


def test_last_years_money_where_last_years_price_moved_too(w):
    """$72.00 until October 2025, $65.00 until January, $60.00 since. Twenty visits at each of last year's prices were paid for in November and December,
    so they are of the page's months: all 64 count at $60.00, and the step of January is of all 64."""
    staff(w)
    came(w, (100, 20, "2025-05-05", "72.00", {"every": 5, "paid": "202511"}), (200, 20, "2025-10-01", "65.00", {"every": 4, "paid": "202512"}),
         (300, 24, "2026-01-05", "60.00"))
    run(w)
    row = shown(w)
    assert (row["price_cents"], row["last_cents"], row["units"], row["gain_cents"]) == (6000, 6500, 64, 64 * (FEE - 6000))
    assert saved(w) == [("2025-10", 1, 7200, 6500, 20, 20, 64 * -700), ("2026-01", 0, 6500, 6000, 20, 24, 64 * -500)]
    assert [r["year_cents"] for g in read.moves_answer(w.store.conn)["down"] for r in g["rows"]] == [64 * -500]


def test_four_payments_at_the_end_change_nothing(w):
    staff(w)
    came(w, (100, 36, "2026-01-05", "72.00"), (200, 4, "2026-10-01", "65.00", {"every": 5}))
    run(w)
    assert told(w) == (7200, "plan", 40, None, None) and saved(w) == []


def test_a_rise(w):
    staff(w)
    came(w, JULY[0], (200, 12, "2026-07-06", "80.00"))
    run(w)
    assert told(w) == (8000, "few", 12, "2026-07", 7200) and saved(w) == [("2026-07", 1, 7200, 8000, 20, 12, 32 * 800)]
    row, d = shown(w), read.moves_answer(w.store.conn)
    assert row["gain_cents"] == 32 * (FEE - 8000) and row["note"] is None and d["down"] == [] and len(d["up"]) == 1


def test_a_nurse_practitioners_price(w):
    """Their own row, held to 85 percent of Medicare's fee. The physicians' at the same plan stands where it was."""
    staff(w)
    theirs = {"npi": NP, "prov": NR}
    came(w, (100, 20, "2026-01-05", "61.20", theirs), (200, 12, "2026-07-06", "56.00", theirs), (300, 25, "2026-01-08", "72.00"))
    run(w)
    assert told(w, clinician="pa_np") == (5600, "few", 12, "2026-07", 6120) and told(w, clinician="physician") == (7200, "plan", 25, None, None)
    assert saved(w) == [("2026-07", 1, 6120, 5600, 20, 12, -32 * 520)]
    (row,) = [r for r in read.plan_answer(w.store.conn, plan(w, ANTHEM_PLAN)["plan_id"])["rows"] if r["clinician"] == "pa_np"]
    assert row["medicare_cents"] == 7609 and row["gain_cents"] == 32 * (7609 - 5600)


def test_a_price_list_that_moved_moves_the_plans_on_it(w):
    """OAK's 44 visits say that their price list moved in July. MAPLE, on the same list, was paid its price in spring and has no visit since: it is
    told the list's price now, not the old one. ELDER was never paid the list's price, so nothing is known of what it pays now."""
    staff(w)
    oak = {"cls": "OAK PPO"}
    came(w, (100, 24, "2026-01-05", "72.00", oak), (200, 20, "2026-07-06", "65.00", oak | {"every": 5}), (300, 12, "2026-02-02", "72.00", {"cls": "MAPLE PPO"}),
         (400, 12, "2026-02-03", "58.00", {"cls": "ELDER PPO"}))
    run(w)
    assert told(w, OLD_PLAN) == (6500, "plan", 20, "2026-07", 7200) and told(w, SMALL) == (6500, "list", 20, "2026-07", 7200)
    assert told(w, "Anthem commercial PPO (ELDER PPO)") == (5800, "few", 12, None, None)
    assert saved(w, OLD_PLAN) == [("2026-07", 1, 7200, 6500, 24, 20, -44 * 700)] and saved(w, SMALL) == [("2026-07", 1, 7200, 6500, 12, 0, -12 * 700)]
    assert shown(w, SMALL)["gain_cents"] == 12 * (FEE - 6500) and months_of(w) == [(SMALL, "2026-07", "2026-07"), (OLD_PLAN, "2026-07", "2026-07")]
    # one row of the page for the two, with both names, and none for the third
    (group,) = read.moves_answer(w.store.conn)["down"]
    (row,) = group["rows"]
    assert [p["name"] for p in group["plans"]] == [OLD_PLAN, SMALL] and group["name"] == "Anthem / BCBS"         # (the list's own name)
    assert (row["plans_n"], row["plan"], row["lines_before"], row["lines_now"], row["year_cents"]) == (2, None, 36, 20, -56 * 700)


def test_a_plans_own_payments_since_come_before_its_price_list(w):
    """OAK's price list moved in July, as MAPLE is told, which had visits in spring alone. BIRCH was paid the list's old price then and is paid it still: no
    change. CEDAR has payments since July alone, at the new price: that is its price, and nothing says that it was ever paid another."""
    staff(w)
    oak = {"cls": "OAK PPO", "every": 3}
    came(w, (100, 54, "2026-01-05", "72.00", oak), (200, 30, "2026-07-06", "65.00", oak), (250, 12, "2026-02-02", "72.00", {"cls": "MAPLE PPO"}),
         (300, 8, "2026-02-02", "72.00", {"cls": "BIRCH PPO"}), (310, 6, "2026-07-08", "72.00", {"cls": "BIRCH PPO"}),
         (400, 12, "2026-07-07", "65.00", {"cls": "CEDAR PPO"}))
    run(w)
    birch, cedar = ("Anthem commercial PPO (" + name + " PPO)" for name in ("BIRCH", "CEDAR"))
    assert told(w, OLD_PLAN) == (6500, "plan", 30, "2026-07", 7200) and told(w, SMALL) == (6500, "list", 48, "2026-07", 7200)
    assert told(w, birch) == (7200, "few", 14, None, None) and saved(w, birch) == []
    assert told(w, cedar) == (6500, "list", 48, None, None) and saved(w, cedar) == []


def test_a_plan_with_no_payment_this_year_has_its_lists_price_now(w):
    """MAPLE's last visits are of autumn 2025, at its price list's $72.00. The list moved in July 2026: that is what MAPLE's next visit is paid, and the
    twelve of the last 12 months come to $7.00 less each."""
    staff(w)
    oak = {"cls": "OAK PPO", "every": 3}
    came(w, (100, 24, "2025-07-07", "72.00", oak), (150, 54, "2026-01-05", "72.00", oak), (250, 30, "2026-07-06", "65.00", oak),
         (300, 12, "2025-11-03", "72.00", {"cls": "MAPLE PPO", "every": 4}))
    run(w)
    row = shown(w, SMALL)
    assert told(w, SMALL) == (6500, "list", 30, "2026-07", 7200) and saved(w, SMALL) == [("2026-07", 1, 7200, 6500, 0, 0, -12 * 700)]
    assert (row["last_cents"], row["units"], row["allowed_cents"], row["gain_cents"]) == (7200, 12, 86400, 12 * (FEE - 6500))


def test_small_plans_together_are_told_no_change(w):
    """Eight people of MAPLE had twelve biopsies at $100.00 in spring, eight of ELDER twelve at $90.00 since August. Both plans are too small to name, so
    the page has them in one row. Neither was ever paid two prices, and their price list's new ones came with new people."""
    staff(w)
    small = {"code": "11102", "charge": "300.00"}
    came(w, (100, 30, "2026-01-05", "72.00", {"cls": "OAK PPO"}),
         *((300 + k, 1, f"2026-{2 + k % 3:02d}-{1 + k:02d}", "100.00", small | {"cls": "MAPLE PPO", "pat": 900 + k % 8}) for k in range(12)),
         *((400 + k, 1, f"2026-{8 + k % 3:02d}-{1 + k:02d}", "90.00", small | {"cls": "ELDER PPO", "pat": 920 + k % 8}) for k in range(12)))
    run(w)
    (fold,) = [p for p in got(w.store.conn, "imap_plans") if p["fold"]]
    assert fold["patients"] == 16 and told(w, fold["name"], code="11102")[3:] == (None, None) and saved(w) == []


OAK, MAPLE = {"cls": "OAK PPO"}, {"cls": "MAPLE PPO"}
THE_LISTS = (1000, 60, "2026-01-05", "72.00", OAK | {"every": 3}), (1100, 56, "2026-07-06", "65.00", OAK | {"every": 2})      # until July 1, then from July 6


def rows_of_the_code(w: World, code: str = "99213") -> list[tuple]:
    """The page of a code: each row's plans, price, month it moved, price before, payments behind the price and services of the year."""
    return [([p["name"] for p in r["plans"]], r["price_cents"], r["moved_month"], r["moved_from_cents"], r["price_lines"], r["units"])
            for r in read.code_answer(w.store.conn, code)["rows"]]


def test_a_plan_still_paid_the_old_price_does_not_go_with_its_list(w):
    """OAK's 116 visits say that the price list moved in July. All 34 of MAPLE's were paid $72.00, the four since July too: its own payments
    decide, however few, so it keeps its price, its percent and its gain, in a row of its own on the page of the code."""
    staff(w)
    came(w, *THE_LISTS, (1300, 30, "2026-01-06", "72.00", MAPLE | {"every": 5}), (1340, 4, "2026-07-20", "72.00", MAPLE | {"every": 14}))
    run(w)
    assert told(w, OLD_PLAN) == (6500, "plan", 56, "2026-07", 7200) and told(w, SMALL) == (7200, "plan", 34, None, None) and saved(w, SMALL) == []
    row = shown(w, SMALL)
    assert (row["pct"], row["gain_cents"], row["note"]) == (round(7200 / FEE, 4), 34 * (FEE - 7200), None)
    assert rows_of_the_code(w) == [([OLD_PLAN], 6500, "2026-07", 7200, 56, 116), ([SMALL], 7200, None, None, 34, 34)]


def test_a_price_list_that_moved_for_the_doctors_and_the_nurse_practitioners_of_one_plan(w):
    """The list goes from $72.00 to $65.00, and to 85 percent of it for a nurse practitioner. MAPLE has two payments of each since: the doctors' go with
    the doctors' price, the nurse practitioner's with theirs."""
    staff(w)
    nurse = {"npi": NP, "prov": NR}
    came(w, *THE_LISTS, (100, 12, "2026-01-06", "72.00", MAPLE), (120, 2, "2026-08-04", "65.00", MAPLE),
         (200, 12, "2026-01-07", "61.20", MAPLE | nurse), (220, 2, "2026-08-05", "55.30", MAPLE | nurse))
    run(w)
    assert told(w, SMALL, clinician="physician") == (6500, "list", 58, "2026-07", 7200)
    assert told(w, SMALL, clinician="pa_np") == (round(6500 * .85), "list", 58, "2026-07", 6120)


@pytest.mark.parametrize("doctors, before, since, says", [
    (60, 7, [(200, 2, "2026-08-05", "55.30")], (None, "none", 2, "2026-07", 6120)),     # (two payments since say no price)
    (60, 4, [(200, 2, "2026-08-05", "55.30")], (None, "none", 2, "2026-07", 6120)),     # (four before say none of the list's: the year's six do)
    (30, 7, [(200, 2, "2026-08-05", "55.30")], (None, "none", 2, "2026-07", 6120)),     # (and where most of the doctors' are since, those before do)
    (60, 7, [], (None, "none", 0, "2026-07", 6120)),
    (60, 7, [(200, 2, "2026-08-05", "61.20")], (6120, "few", 9, None, None)),           # (paid the price before, so it stands)
])
def test_a_price_list_that_moved_for_the_doctors_passes_on_no_old_price_to_a_nurse_practitioner(w, doctors, before, since, says):
    """The list went from $72.00 to $65.00 in July. A nurse practitioner on MAPLE was paid $61.20 on each visit before. With under ten payments to them in
    the year nobody can tell what percent of the doctors' price the list pays them, so not what it pays them since: $61.20 is no price now."""
    staff(w)
    nurse = MAPLE | {"npi": NP, "prov": NR}
    came(w, (1000, doctors, "2026-01-05", "72.00", OAK | {"every": 3}), THE_LISTS[1], (300, 12, "2026-01-06", "72.00", MAPLE), (100, before, "2026-01-07", "61.20", nurse), *((*of, nurse) for of in since))
    run(w)
    assert told(w, SMALL, clinician="pa_np") == says and [m for m in saved(w, SMALL) if m[2] == 6120] == []


def months_of(w: World) -> list[tuple]:
    """imap_moves: whose change, its month, and the month its price list's price moved so, where the plan went with it."""
    names = {c["cell_id"]: next(p["name"] for p in got(w.store.conn, "imap_plans", "plan_id = ?", c["plan_id"])) for c in got(w.store.conn, "imap_cells")}
    return sorted(((names[m["cell_id"]], m["month"], m["list_month"]) for m in got(w.store.conn, "imap_moves")), key=lambda m: m[:2])


def test_the_plans_of_one_price_list_that_moved_in_different_months(w):
    """The price list goes from $72.00 to $65.00 on July 6, with OAK's 116 visits. MAPLE was paid $65.00 from March 2 on: 15 of the 131. The page of the
    code has both in one row, since July and on the 59 payments at the list since. Before, all were said to be since March."""
    staff(w)
    came(w, *THE_LISTS, (100, 7, "2026-01-06", "72.00", MAPLE), (200, 5, "2026-03-02", "65.00", MAPLE | {"every": 14}), (300, 3, "2026-07-20", "65.00", MAPLE))
    run(w)
    assert rows_of_the_code(w) == [([OLD_PLAN, SMALL], 6500, "2026-07", 7200, 59, 131)]
    assert months_of(w) == [(SMALL, "2026-03", None), (OLD_PLAN, "2026-07", "2026-07")]


def test_a_price_list_moved_in_its_own_month_whenever_its_largest_plan_was_paid_next(w):
    """The list goes from $72.00 to $65.00 with MAPLE's visit of July 6. OAK, the larger plan, has none between July 1 and August 3: its own row says
    August, and the row of both says July. (It was paid $65.00 until February too: that change has nothing to do with July's.)"""
    staff(w)
    came(w, (1000, 15, "2026-01-05", "65.00", OAK | {"every": 3}), (1020, 45, "2026-02-19", "72.00", OAK | {"every": 3}),
         (1100, 60, "2026-08-03", "65.00", OAK | {"every": 1}), (100, 12, "2026-01-06", "72.00", MAPLE | {"every": 14}),
         (200, 12, "2026-07-06", "65.00", MAPLE | {"every": 2}))
    run(w)
    assert [told(w, n)[3] for n in (OLD_PLAN, SMALL)] == ["2026-08", "2026-07"]
    assert rows_of_the_code(w) == [([OLD_PLAN, SMALL], 6500, "2026-07", 7200, 72, 144)]
    assert months_of(w) == [(SMALL, "2026-07", "2026-07"), (OLD_PLAN, "2026-02", None), (OLD_PLAN, "2026-08", "2026-07")]


def test_which_change_of_a_plan_is_its_price_lists(w):
    """OAK and its list go from $72.00 to $65.00 on July 6. MAPLE goes with them, and to $60.00 in September. ELDER goes from $72.00 to $60.00 in August,
    BIRCH from $68.00 to $65.00. CEDAR went from $72.00 to $65.00 in March, before the list, and to $60.00 in September. All but MAPLE's first are
    the plans' own."""
    staff(w)
    birch, cedar, elder = ({"cls": f"{name} PPO", "every": 14} for name in ("BIRCH", "CEDAR", "ELDER"))
    came(w, *THE_LISTS, (100, 12, "2026-01-06", "72.00", MAPLE | {"every": 14}), (200, 8, "2026-07-07", "65.00", MAPLE), (300, 10, "2026-09-07", "60.00", MAPLE | {"every": 3}),
         (400, 10, "2026-01-07", "72.00", elder), (420, 10, "2026-08-03", "60.00", elder | {"every": 7}),
         (500, 10, "2026-01-08", "68.00", birch), (520, 10, "2026-08-04", "65.00", birch | {"every": 7}),
         (600, 5, "2026-01-09", "72.00", cedar | {"every": 7}), (620, 5, "2026-03-06", "65.00", cedar), (640, 10, "2026-09-08", "60.00", cedar | {"every": 3}))
    run(w)
    assert [(name.partition("(")[2][:5], *months) for name, *months in months_of(w)] == [
        ("BIRCH", "2026-08", None), ("CEDAR", "2026-03", None), ("CEDAR", "2026-09", None), ("ELDER", "2026-08", None),
        ("MAPLE", "2026-07", "2026-07"), ("MAPLE", "2026-09", None), ("OAK P", "2026-07", "2026-07")]


def test_plans_that_moved_alone_on_a_list_that_did_not(w):
    """OAK moved in July and MAPLE in March, both from $72.00 to $65.00: side by side for four months, so the list has no change of its own. The row of
    both has the change of the plan with the most money."""
    staff(w)
    came(w, (1000, 24, "2026-01-05", "72.00", OAK), (1100, 24, "2026-07-06", "65.00", OAK | {"every": 4}), (100, 8, "2026-01-06", "72.00", MAPLE),
         (200, 40, "2026-03-03", "65.00", MAPLE | {"every": 5}))
    run(w)
    assert months_of(w) == [(SMALL, "2026-03", None), (OLD_PLAN, "2026-07", None)]
    assert rows_of_the_code(w) == [([OLD_PLAN, SMALL], 6500, "2026-07", 7200, 64, 96)]


def test_a_plan_that_came_up_to_its_lists_price_does_not_move_the_others(w):
    """BIRCH's price rose from $68.00 to the list's $72.00 in March, and it has more visits than either of the two others. They were paid $72.00 all
    year, and are most of the row: it says no change, on the payments of the whole year."""
    staff(w)
    came(w, (1000, 30, "2026-01-05", "72.00", OAK), (100, 28, "2026-01-06", "72.00", MAPLE), (2000, 8, "2026-01-07", "68.00", {"cls": "BIRCH PPO"}),
         (2100, 40, "2026-03-04", "72.00", {"cls": "BIRCH PPO", "every": 5}))
    run(w)
    birch = "Anthem commercial PPO (BIRCH PPO)"
    assert told(w, birch) == (7200, "plan", 40, "2026-03", 6800) and months_of(w) == [(birch, "2026-03", None)]
    assert rows_of_the_code(w) == [([birch, OLD_PLAN, SMALL], 7200, None, None, 106, 106)]


def test_the_payments_since_that_keep_a_plan_at_its_old_price(w):
    """One payment since the list moved is enough where it is at the old price; three of five are (60 percent), and two of four are not."""
    staff(w)
    since = {"ELDER PPO": ["72.00"], "BIRCH PPO": ["72.00"] * 3 + ["65.00"] * 2, "MAPLE PPO": ["72.00"] * 2 + ["65.00"] * 2}
    came(w, *THE_LISTS, *((2000 + 100 * at, 12, "2026-01-06", "72.00", {"cls": cls}) for at, cls in enumerate(since)),
         *((2050 + 100 * at + k, 1, f"2026-08-{3 + 5 * k:02d}", allowed, {"cls": cls}) for at, (cls, of) in enumerate(since.items()) for k, allowed in enumerate(of)))
    run(w)
    assert told(w, "Anthem commercial PPO (ELDER PPO)") == (7200, "few", 13, None, None)
    assert told(w, "Anthem commercial PPO (BIRCH PPO)") == (7200, "few", 17, None, None)
    assert told(w, SMALL) == (6500, "list", 66, "2026-07", 7200)


def test_five_payments_since_that_say_neither_price_hold_a_plan_where_it_was(w):
    """Of MAPLE's five since July three were $58.00 and two $72.00: they do not say the list's new price, and five are enough to stand against it.
    Its year says $72.00."""
    staff(w)
    came(w, *THE_LISTS, (1300, 12, "2026-01-06", "72.00", MAPLE),
         *((1340 + k, 1, f"2026-08-{3 + 5 * k:02d}", allowed, MAPLE) for k, allowed in enumerate(["58.00", "72.00", "58.00", "72.00", "58.00"])))
    run(w)
    assert told(w, SMALL) == (7200, "few", 17, None, None) and saved(w, SMALL) == []


def test_a_plan_and_its_list_that_moved_on_one_day_moved_once(w):
    """MAPLE's own six visits since July 6 say what the list's 62 do: one change, told once."""
    staff(w)
    came(w, *THE_LISTS, (1300, 12, "2026-01-06", "72.00", MAPLE), (1340, 6, "2026-07-06", "65.00", MAPLE | {"every": 10}))
    run(w)
    assert told(w, SMALL) == (6500, "list", 62, "2026-07", 7200) and saved(w, SMALL) == [("2026-07", 1, 7200, 6500, 12, 6, -18 * 700)]


def test_a_price_list_moves_by_as_little_as_its_plans_price_does(w):
    """A fall of 1 percent of the old price is 1.01 percent of the new one. OAK's own 60 visits say that its price fell from $80.00 to $79.20 in July,
    the new one the more common of the two; so its price list fell too, and MAPLE, with no visit since, went with it. The other way round, the old
    price the more common, the two are one price: neither moved."""
    staff(w)
    for payer, at, before, since in ((ANTHEM, 1000, 20, 40), (UNITED, 2000, 24, 20)):
        came(w, (at, before, "2026-01-05", "80.00", OAK), (at + 100, since, "2026-07-06", "79.20", OAK | {"every": 2}),
             (at + 200, 12, "2026-02-02", "80.00", MAPLE), payer=payer)
    run(w)
    assert told(w, OLD_PLAN)[3:] == ("2026-07", 8000) and told(w, SMALL) == (7920, "list", 40, "2026-07", 8000)
    assert [told(w, f"UnitedHealth commercial PPO ({name} PPO)")[3:] for name in ("OAK", "MAPLE")] == [(None, None)] * 2


def test_a_list_moves_where_the_plans_that_were_paid_the_old_price_get_the_new_one(w):
    """Eleven payments since July are of OAK, which was paid $72.00 before, and as many of MAPLE, which began then: half is enough to say that the
    list itself moved. So are three of OAK's beside MAPLE's twenty. So ELDER, with no visit since, is told the price now. Two of OAK's say nothing."""
    staff(w)
    for payer, at, own, theirs in ((ANTHEM, 1000, 11, 11), (UNITED, 2000, 3, 20), (("HUMANA", "61101"), 3000, 2, 20)):
        came(w, (at, 24, "2026-01-05", "72.00", OAK), (at + 100, own, "2026-07-06", "65.00", OAK), (at + 200, theirs, "2026-07-07", "65.00", MAPLE | {"every": 5}),
             (at + 300, 12, "2026-02-02", "72.00", {"cls": "ELDER PPO"}), payer=payer)
    run(w)
    assert [told(w, f"{name} commercial PPO (ELDER PPO)") for name in ("Anthem", "UnitedHealth", "Humana")] == [
        (6500, "list", 22, "2026-07", 7200), (6500, "list", 23, "2026-07", 7200), (7200, "list", 58, None, None)]


@pytest.mark.parametrize("full, halves", [(5, 0), (4, 2), (3, 2)])
def test_a_price_list_moves_on_as_few_payments_as_its_plans_price_does(w, full, halves):
    """MAPLE's biopsies say that the price went from $100.00 to $80.00 in March, on three or four payments and two second procedures at half of it as on
    five. So its price list moved too, which its own change says. OAK is on that list: its three payments are all of January, and nobody can tell what it
    is paid now."""
    staff(w)
    came(w, (1000, 40, "2026-01-05", "100.00", WART | MAPLE | {"every": 1}), (1100, full, "2026-03-02", "80.00", WART | MAPLE | {"every": 14}),
         (1200, halves, "2026-03-03", "40.00", WART | MAPLE | {"second": True}), (1300, 3, "2026-01-06", "100.00", WART | OAK),
         (1310, 11, "2026-03-04", "101.00", OAK | {"code": "99214", "charge": "240.00"}))
    run(w)
    assert told(w, SMALL, code="17110") == (8000, "few", full, "2026-03", 10000) and cell(w, SMALL, code="17110")["list_cents"] is None
    assert told(w, OLD_PLAN, code="17110") == (None, "none", 0, "2026-03", 10000) and saved(w, OLD_PLAN) == []
    assert [(m["month"], m["list_month"]) for m in got(w.store.conn, "imap_moves", "cell_id = ?", cell(w, SMALL, code="17110")["cell_id"])] == [("2026-03",) * 2]


def test_a_plans_own_few_payments_come_before_its_lists_price_of_the_year_before_it_began(w):
    """The list pays $72.00 in both years, on OAK's visits. MAPLE's first visit is of March, and it was paid $58.00 on each of twelve: that is its price.
    It was told the $72.00 the list paid in 2025, which nobody ever paid on MAPLE."""
    staff(w)
    came(w, (900, 30, "2025-03-03", "72.00", OAK), (1000, 40, "2026-01-05", "72.00", OAK), (1200, 12, "2026-03-02", "58.00", MAPLE))
    run(w)
    row = shown(w, SMALL)
    assert told(w, SMALL) == (5800, "few", 12, None, None) and cell(w, SMALL, code="99213")["price_year"] == "2026"
    assert (row["units"], row["allowed_cents"], row["gain_cents"]) == (12, 12 * 5800, 12 * (FEE - 5800))


def test_the_year_befores_price_goes_on_showing_where_the_plan_was_paid_it(w):
    """As above, but three of MAPLE's visits were of 2025 and paid the list's $72.00: it was MAPLE's price then, and twelve payments are too few to say another."""
    staff(w)
    came(w, (900, 30, "2025-03-03", "72.00", OAK), (950, 3, "2025-03-04", "72.00", MAPLE), (1000, 40, "2026-01-05", "72.00", OAK), (1200, 12, "2026-03-02", "58.00", MAPLE))
    run(w)
    assert told(w, SMALL) == (7200, "list", 33, None, None) and cell(w, SMALL, code="99213")["price_year"] == "2025"


def test_a_plan_with_no_payment_before_its_list_moved_is_told_no_change(w):
    """MAPLE's six visits are all since August, at $65.00. Its price list moved in July, but on 18 payments since it has no price that counts:
    MAPLE's price is what its own say, and nobody ever paid it $72.00."""
    staff(w)
    came(w, (1000, 24, "2026-01-05", "72.00", OAK), (1100, 12, "2026-07-06", "65.00", OAK), (1200, 6, "2026-08-03", "65.00", MAPLE),
         (1300, 11, "2026-08-04", "101.00", MAPLE | {"code": "99214", "charge": "240.00"}))
    run(w)
    assert told(w, OLD_PLAN) == (6500, "few", 12, "2026-07", 7200) and told(w, SMALL) == (6500, "few", 6, None, None) and saved(w, SMALL) == []


def test_a_plan_that_began_to_pay_after_its_list_moved_is_told_no_change(w):
    """The list pays $72.00 all last year, and $65.00 from July 6. MAPLE's three visits are all since: nobody was ever paid $72.00 on that plan, so it is told
    no change in July, and none in January either. With last year's six visits at $72.00 ELDER went with its list: in July, and in no January."""
    staff(w)
    elder = {"cls": "ELDER PPO"}
    came(w, (900, 24, "2025-03-03", "72.00", OAK), (1000, 24, "2026-01-05", "72.00", OAK), (1100, 20, "2026-07-06", "65.00", OAK | {"every": 5}),
         (1200, 3, "2026-08-03", "65.00", MAPLE), (1210, 11, "2026-08-04", "101.00", MAPLE | {"code": "99214", "charge": "240.00"}),
         (1300, 6, "2025-04-07", "72.00", elder), (1310, 3, "2026-08-03", "65.00", elder), (1320, 11, "2026-08-04", "101.00", elder | {"code": "99214", "charge": "240.00"}))
    run(w)
    assert told(w, OLD_PLAN) == (6500, "plan", 20, "2026-07", 7200)
    assert told(w, SMALL) == (6500, "list", 26, None, None) and saved(w, SMALL) == []         # (the list's 26 payments since)
    name = "Anthem commercial PPO (ELDER PPO)"
    assert told(w, name) == (6500, "list", 26, "2026-07", 7200)
    assert [m[:6] for m in saved(w, name)] == [("2026-07", 1, 7200, 6500, 0, 3)]
    assert [(m["day"], m["list_month"]) for m in got(w.store.conn, "imap_moves", "cell_id IN (SELECT cell_id FROM imap_cells WHERE plan_id = ?)", plan(w, name)["plan_id"])] \
        == [("2026-07-06", "2026-07")]


def test_a_plan_new_this_year_is_told_no_step_from_its_lists_price_of_last_year(w):
    """The list pays $72.00 in 2025 and $65.00 from January on. MAPLE's first visit ever is of March: what the list paid last year was never its price."""
    staff(w)
    came(w, (900, 24, "2025-03-03", "72.00", OAK), (1000, 24, "2026-01-05", "65.00", OAK), (1200, 3, "2026-03-02", "65.00", MAPLE),
         (1210, 11, "2026-03-03", "101.00", MAPLE | {"code": "99214", "charge": "240.00"}))
    run(w)
    assert saved(w, OLD_PLAN) == [("2026-01", 0, 7200, 6500, 24, 24, 24 * -700)]
    assert told(w, SMALL)[:3] == (6500, "list", 27) and saved(w, SMALL) == []


def test_the_payments_since_a_plans_own_change_end_where_its_lists_begins(w):
    """MAPLE goes from $60.00 to $72.00, its list's price, in April. The list goes to $78.00 in July, and MAPLE's two visits since say that it went along:
    twelve payments stand behind April's price, not the two of July as well."""
    staff(w)
    came(w, (1000, 24, "2026-01-05", "72.00", OAK), (1100, 20, "2026-07-06", "78.00", OAK | {"every": 5}),
         (1200, 12, "2026-01-06", "60.00", MAPLE), (1220, 12, "2026-04-07", "72.00", MAPLE), (1240, 2, "2026-08-03", "78.00", MAPLE))
    run(w)
    assert [m[:6] for m in saved(w, SMALL)] == [("2026-04", 1, 6000, 7200, 12, 12), ("2026-07", 1, 7200, 7800, 12, 2)]


def test_with_too_few_payments_since_there_is_no_price_and_not_last_years(w):
    """MAPLE was paid $72.00 on 24 visits of 2025 and on eight of 2026, until its price list moved in July. On three visits since nobody can tell what
    it pays now: the row says so, and does not go back to 2025's price."""
    staff(w)
    came(w, (1000, 24, "2026-01-05", "72.00", OAK), (1100, 12, "2026-07-06", "65.00", OAK), (1300, 24, "2025-03-03", "72.00", MAPLE),
         (1330, 8, "2026-01-06", "72.00", MAPLE), (1340, 3, "2026-08-03", "65.00", MAPLE))
    run(w)
    assert told(w, SMALL) == (None, "none", 3, "2026-07", 7200) and cell(w, SMALL, code="99213")["price_year"] == "2026"


def test_last_years_price_beside_one_that_moved_takes_twenty_payments_of_the_year(w):
    """Seven visits since July. With 13 before them the year holds twenty, as many as 2025's price was read on; with twelve it does not."""
    staff(w)
    for payer, at, before in ((ANTHEM, 1000, 13), (UNITED, 2000, 12)):
        came(w, (at, 24, "2025-03-03", "72.00"), (at + 30, before, "2026-01-05", "72.00"), (at + 50, 7, "2026-07-06", "65.00"), payer=payer)
    run(w)
    assert [(told(w, name), cell(w, name, code="99213")["last_cents"]) for name in (ANTHEM_PLAN, "UnitedHealth commercial PPO")] == [
        ((6500, "few", 7, "2026-07", 7200), 7200), ((6500, "few", 7, "2026-07", 7200), None)]


ONE_DOCTOR = (100, 24, "2026-01-05", "72.00"), (180, 2, "2026-08-05", "72.00", {"every": 30})
TWO = {"npi": DOC2, "prov": DR}


def test_another_clinicians_price_is_no_change_of_the_plans(w):
    """Doctor One is paid $72.00 all year, 24 visits before July and two since. Doctor Two begins on July 6 and is paid $65.00 on twenty: nobody's price
    moved, and the plan has no one price. So too where Doctor One stops in June. What a drug costs is not its clinician's: that price moved."""
    staff(w)
    types(w, (DOC2, "127.80", DR, 70))
    drug = {"code": "J3301", "charge": "40.00"}
    came(w, (3000, 20, "2026-01-05", "20.00", drug), (3100, 12, "2026-07-06", "18.00", drug | TWO))
    came(w, *ONE_DOCTOR, (200, 20, "2026-07-06", "65.00", TWO | {"every": 5}))
    came(w, (2100, 24, "2026-01-05", "72.00"), (2200, 20, "2026-07-06", "65.00", TWO | {"every": 5}), payer=UNITED)
    run(w)
    assert told(w) == (None, "differ", 46, None, None) and told(w, "UnitedHealth commercial PPO") == (None, "differ", 44, None, None)
    assert [m[:4] for m in saved(w)] == [("2026-07", 1, 2000, 1800)] and read.moves_answer(w.store.conn)["down"] == []


@pytest.mark.parametrize("one, nobody, two, says", [
    ([(6, "65.00")], 0, 6, (6500, "few", 12, "2026-07", 7200)),             # (half of the payments since are Doctor One's)
    ([(3, "65.00")], 0, 12, (6500, "few", 15, "2026-07", 7200)),            # (or three are)
    ([(2, "65.00")], 1, 12, (6500, "few", 15, "2026-07", 7200)),            # (one that names nobody counts as one)
    ([(2, "65.00")], 0, 12, (7200, "plan", 54, None, None)),
    ([(3, "65.00"), (2, "72.00")], 0, 12, (6500, "few", 17, "2026-07", 7200)),          # (three of Doctor One's five: 60 percent)
    ([(3, "65.00"), (3, "72.00")], 0, 12, (7200, "plan", 58, None, None)),
])
def test_a_price_moved_where_the_clinicians_who_were_paid_the_old_one_get_the_new_one(w, one, nobody, two, says):
    """Doctor One was paid $72.00 on forty visits before July. Doctor Two began then and is paid $65.00. That alone would be Doctor Two's own price, but
    where Doctor One's visits since are paid $65.00 too the plan pays less, however many of the visits since are Doctor Two's."""
    staff(w)
    types(w, (DOC2, "127.80", DR, 70))
    came(w, (1000, 40, "2026-01-05", "72.00", {"every": 4}), *((1100 + 10 * k, n, f"2026-07-{6 + k:02d}", paid, {"every": 14}) for k, (n, paid) in enumerate(one)),
         (1200, nobody, "2026-08-03", "65.00", {"nobody": True}), (1300, two, "2026-07-07", "65.00", TWO | {"every": 7}))
    run(w)
    assert told(w) == says


WART = {"code": "17110", "charge": "300.00"}            # insurers pay about half of its price where another procedure was done that day


def test_second_procedures_do_not_say_whose_price_moved(w):
    """A wart at $100.00 until June. Since July three at $80.00 are of Doctor One, and of plan OAK, who were paid the old price; so are three second
    procedures of the day at half of it, and ten more are Doctor Two's, or of MAPLE, which began then. The price moved: those thirteen say nothing."""
    staff(w)
    types(w, (DOC2, "127.80", DR, 70))
    for payer, at, before, new in ((ANTHEM, 1000, {}, TWO), (UNITED, 2000, OAK, MAPLE)):
        came(w, (at, 40, "2026-01-05", "100.00", WART | before | {"every": 4}), (at + 100, 3, "2026-07-06", "80.00", WART | before | {"every": 14}),
             (at + 200, 3, "2026-07-07", "40.00", WART | before | {"second": True}), (at + 300, 10, "2026-07-08", "40.00", WART | new | {"second": True}), payer=payer)
    came(w, (2500, 12, "2026-02-02", "100.00", WART | {"cls": "ELDER PPO"}), payer=UNITED)
    run(w)
    assert told(w, code="17110") == (8000, "few", 3, "2026-07", 10000)
    assert told(w, "UnitedHealth commercial PPO (ELDER PPO)", code="17110") == (None, "none", 0, "2026-07", 10000)


@pytest.mark.parametrize("known", [True, False])
def test_second_procedures_at_half_of_a_new_price_are_not_the_price(w, known):
    """Warts at $100.00 until May. Since July 6 four at $80.00 and thirty at half of it, Doctor Two's after another clinician's excision: down 20 percent
    on four payments, and not 60 on 34. So it is where the excisions are not on file. The other insurer paid one since at $92.00 and five at half of it:
    nobody can tell that change yet, and $46.00 is no price."""
    staff(w)
    types(w, (DOC2, "127.80", DR, 70))
    half = WART | TWO | {"second": known}
    came(w, (100, 20, "2026-01-05", "100.00", WART), (200, 10, "2026-01-06", "50.00", half), (300, 4, "2026-07-06", "80.00", WART | {"every": 20}),
         (400, 30, "2026-07-07", "40.00", half | {"every": 3}))
    came(w, (1100, 24, "2026-01-05", "100.00", WART | {"every": 9}), (1200, 6, "2026-01-06", "50.00", half | {"every": 20}), (1300, 1, "2026-09-07", "92.00", WART),
         (1400, 5, "2026-09-08", "46.00", half | {"every": 9}), payer=UNITED)
    run(w)
    assert told(w, code="17110") == (8000, "few", 4, "2026-07", 10000) and saved(w, ANTHEM_PLAN) == [("2026-07", 1, 10000, 8000, 20, 4, -(4020 - 500) * 25)]
    assert told(w, "UnitedHealth commercial PPO", code="17110") == (10000, "plan", 30, None, None) and saved(w, "UnitedHealth commercial PPO") == []
    row = shown(w, code="17110")
    assert (row["change"], row["units"], row["few_patients"], row["price_lines"]) == (None, 64, True, 4)
    (group,) = read.moves_answer(w.store.conn)["down"]
    assert [(r["change"], r["lines_now"], r["few_patients"]) for r in group["rows"]] == [(-0.2, 4, True)]


def test_a_price_list_read_without_its_second_procedures(w):
    """OAK's visits say that the list went from $100.00 to $80.00: 40 before, and 20 since. ELDER's thirty since are second procedures at $45.00: they are
    no price, and no other plan's patients who came at one. So are MAPLE's three since: they say nothing against its list. Nor do BIRCH's seven
    before July say that it was not paid the list's price then: its five others were."""
    staff(w)
    second = WART | {"second": True}
    came(w, (1000, 40, "2026-01-05", "100.00", WART | OAK | {"every": 4}), (1100, 20, "2026-07-06", "80.00", WART | OAK | {"every": 4}),
         (1200, 30, "2026-07-07", "45.00", second | {"cls": "ELDER PPO", "every": 3}), (1300, 12, "2026-01-06", "100.00", WART | MAPLE),
         (1340, 3, "2026-08-03", "45.00", second | MAPLE), (1400, 5, "2026-01-06", "100.00", WART | {"cls": "BIRCH PPO"}),
         (1410, 7, "2026-01-07", "50.00", second | {"cls": "BIRCH PPO"}))
    run(w)
    assert (told(w, "Anthem commercial PPO (BIRCH PPO)", code="17110"), saved(w, "Anthem commercial PPO (BIRCH PPO)")[0][4:6]) == (
        (8000, "list", 20, "2026-07", 10000), (5, 0))
    assert told(w, OLD_PLAN, code="17110") == (8000, "plan", 20, "2026-07", 10000)
    assert told(w, SMALL, code="17110") == (8000, "list", 20, "2026-07", 10000) and saved(w, SMALL) == [("2026-07", 1, 10000, 8000, 12, 0, -(1200 + 135 - 240) * 25)]


def test_a_price_list_is_never_told_to_have_gone_to_half(w):
    """Warts at $108.00, six at $101.00 in summer and thirty at $53.00 since. That is about half, and for such a code a price that went to half looks as
    second procedures do: no change is told, not of the list to $53.00 either, and MAPLE, with no visit since, is not said to be paid that, nor is a
    nurse practitioner there 85 percent of it."""
    staff(w)
    came(w, (100, 40, "2026-01-05", "108.00", WART | OAK | {"every": 5}), (200, 6, "2026-07-27", "101.00", WART | OAK | {"every": 2}),
         (300, 30, "2026-08-10", "53.00", WART | OAK | {"every": 2}), (400, 12, "2026-01-06", "108.00", WART | MAPLE | {"every": 14}), (500, 12, "2026-01-07", "91.80", WART | MAPLE | {"npi": NP, "prov": NR}))
    run(w)
    assert saved(w) == [] and [told(w, n, code="17110", clinician=who)[::3] for n, who in ((OLD_PLAN, "physician"), (SMALL, "physician"), (SMALL, "pa_np"))] == [
        (10800, None), (10800, None), (9180, None)]


def test_a_plan_at_the_old_price_whose_second_procedures_are_many(w):
    """Since July MAPLE was paid the old $100.00 twice, and $50.00 for four second procedures: the two decide, so it did not go with its list."""
    staff(w)
    came(w, (1000, 40, "2026-01-05", "100.00", WART | OAK | {"every": 4}), (1100, 24, "2026-07-06", "80.00", WART | OAK | {"every": 4}),
         (1300, 12, "2026-01-06", "100.00", WART | MAPLE), (1320, 2, "2026-08-03", "100.00", WART | MAPLE), (1340, 4, "2026-08-04", "50.00", WART | MAPLE | {"second": True}))
    run(w)
    assert told(w, SMALL, code="17110") == (10000, "few", 14, None, None) and saved(w, SMALL) == []


def test_another_clinician_from_january_on_is_no_change_either(w):
    """2025's visits are Doctor One's at $72.00, 2026's Doctor Two's at $65.00: each year has its price, and no price moved. Where half of 2026's are
    Doctor One's, or three, the plan pays less since January. (What a drug costs is not its clinician's: whoever gave it, its price moved.)"""
    staff(w)
    types(w, (DOC2, "127.80", DR, 70))
    drug = {"code": "J3301", "charge": "40.00", "every": 5}
    for payer, at, runs in ((ANTHEM, 1000, [(24, "2026-01-05", "65.00", TWO)]),
                            (UNITED, 2000, [(12, "2026-01-05", "65.00", TWO), (12, "2026-01-06", "65.00")]),
                            (("HUMANA", "61101"), 4000, [(21, "2026-01-05", "65.00", TWO), (3, "2026-01-06", "65.00")])):
        came(w, (at, 24, "2025-05-05", "72.00"), *((at + 100 * k, *of) for k, of in enumerate(runs, 1)), payer=payer)
    came(w, (3000, 20, "2025-05-06", "20.00", drug), (3100, 20, "2026-01-07", "18.00", drug | TWO))
    run(w)
    others = [f"{name} commercial PPO" for name in ("UnitedHealth", "Humana")]
    assert [(told(w, n)[0], cell(w, n, code="99213")["last_cents"]) for n in (ANTHEM_PLAN, *others)] == [(6500, 7200)] * 3
    assert [saved(w, n) for n in others] == [[("2026-01", 0, 7200, 6500, 24, 24, -24 * 700)]] * 2
    assert [m[:4] for m in saved(w, ANTHEM_PLAN)] == [("2026-01", 0, 2000, 1800)]         # the drug's alone


RADIATION = {"code": "77600", "charge": "900.00", "every": 5}


def test_radiation_that_another_clinician_is_paid_less_for_is_no_price_cut(w):
    """2025's treatments are Doctor One's at $400.00. Since January nearly all are Doctor Two's at $120.00, while Doctor One's three since are paid $420.00:
    no price fell, the plan pays Doctor Two less, and last year's price is not set beside that. It fell where Doctor One's three are paid $120.00 too, or
    two of four, and where Doctor One has two or none, too few to say (as a rule nobody has a price of their own for radiation, a drug or a test)."""
    staff(w)
    types(w, (DOC2, "127.80", DR, 70))
    since = {ANTHEM: [(3, "420.00")], UNITED: [(3, "120.00")], ("HUMANA", "61101"): [], ("CIGNA", "62308"): [(2, "420.00")], ("AETNA", "60054"): [(2, "120.00"), (2, "420.00")]}
    for at, (payer, theirs) in zip(range(1000, 9000, 1000), since.items()):
        came(w, (at, 24, "2025-08-18", "400.00", RADIATION), (at + 100, 40, "2026-01-05", "120.00", RADIATION | TWO),
             *((at + 200 + 10 * k, n, f"2026-01-{6 + k:02d}", paid, RADIATION) for k, (n, paid) in enumerate(theirs)), payer=payer)
    run(w)
    others = ("UnitedHealth", "Humana", "Cigna", "Aetna")
    rows = {name: cell(w, f"{name} commercial PPO", code="77600") for name in ("Anthem", *others)}
    assert [(r["price_cents"], r["last_cents"]) for r in rows.values()] == [(12000, None)] + [(12000, 40000)] * 4
    assert saved(w, ANTHEM_PLAN) == [] and [[m[:4] for m in saved(w, f"{name} commercial PPO")] for name in others] == [[("2026-01", 0, 40000, 12000)]] * 4
    page = read.moves_answer(w.store.conn)
    assert sorted(g["insurer"] for g in page["apart"]) == sorted(others) and not page["down"]
    (row,) = read.plan_answer(w.store.conn, plan(w, ANTHEM_PLAN)["plan_id"])["apart"]
    assert (row["code"], row["price_cents"], row["last_cents"], row["change"]) == ("77600", 12000, None, None)
    # what the last months of 2025 were allowed is not turned into another clinician's price
    assert read._today(rows["Anthem"]) == rows["Anthem"]["year_allowed_cents"] and read._today(rows["Humana"]) < rows["Humana"]["year_allowed_cents"]


@pytest.mark.parametrize("theirs, says", [
    ([(3, "400.00")], (40000, "plan", 63, None, None)),             # (Doctor One's three since are paid what they were)
    ([(2, "120.00"), (3, "400.00")], (40000, "plan", 65, None, None)),              # (three of five: 60 percent)
    ([(2, "120.00"), (2, "400.00")], (12000, "plan", 24, "2026-07", 40000)),        # (half of them: they do not say)
    ([(2, "400.00")], (12000, "plan", 22, "2026-07", 40000)),       # (two payments say nothing)
])
def test_radiation_moves_inside_a_year_unless_those_paid_the_price_before_say_no(w, theirs, says):
    """Doctor One gives forty treatments at $400.00 before July; Doctor Two begins then and is paid $120.00 on twenty."""
    staff(w)
    types(w, (DOC2, "127.80", DR, 70))
    came(w, (1000, 40, "2026-01-05", "400.00", RADIATION | {"every": 4}), (1100, 20, "2026-07-06", "120.00", RADIATION | TWO),
         *((1200 + 10 * k, n, f"2026-07-{7 + k:02d}", paid, RADIATION) for k, (n, paid) in enumerate(theirs)))
    run(w)
    assert told(w, code="77600") == says


@pytest.mark.parametrize("code, charge, before, price", [("99213", "160.00", "72.00", "65.00"), ("77600", "900.00", "400.00", "120.00")])
def test_no_price_moved_where_those_paid_the_one_before_are_paid_it_still(w, code, charge, before, price):
    """Since January Doctor Two is paid the new price on twelve, and Doctor One, who was paid the one before in 2025, that one on eight of twelve: the most
    common price of the year is another, and for Doctor One it did not move, though half of the payments since are Doctor One's. It did where most of
    Doctor One's are at the new price too, or as many as at the one before."""
    staff(w)
    types(w, (DOC2, "127.80", DR, 70))
    of = {"code": code, "charge": charge, "every": 5}
    for payer, at, (old, new) in ((ANTHEM, 1000, (8, 4)), (UNITED, 2000, (4, 8)), (("HUMANA", "61101"), 3000, (6, 6))):
        came(w, (at, 24, "2025-05-05", before, of), (at + 100, 12, "2026-01-05", price, of | TWO), (at + 200, old, "2026-01-06", before, of),
             (at + 300, new, "2026-01-07", price, of), payer=payer)
    run(w)
    was, now = round(float(before) * 100), round(float(price) * 100)
    plans = (ANTHEM_PLAN, "UnitedHealth commercial PPO", "Humana commercial PPO")
    assert [(cell(w, n, code=code)["price_cents"], cell(w, n, code=code)["last_cents"]) for n in plans] == [(now, None), (now, was), (now, was)]
    assert [[m[:4] for m in saved(w, n)] for n in plans] == [[], *[[("2026-01", 0, was, now)]] * 2]


def test_a_clinicians_payments_are_held_to_the_price_of_their_days(w):
    """$60.00 until March, $68.00 from April 6 and $72.00 from July 6. Doctor Two's twelve visits are of January to March, at what the plan paid then:
    nothing is short, and nothing may say so in red."""
    staff(w)
    types(w, (DOC2, "127.80", DR, 70))
    came(w, (100, 14, "2026-01-05", "60.00", {"every": 6}), (200, 12, "2026-01-07", "60.00", TWO | {"every": 6}),
         (300, 14, "2026-04-06", "68.00", {"every": 6}), (400, 20, "2026-07-06", "72.00", {"every": 5}))
    run(w)
    assert [m[:4] for m in saved(w)] == [("2026-04", 1, 6000, 6800), ("2026-07", 1, 6800, 7200)]
    assert paid_to(w) == {DOC: (7200, 20, 48, 7200, None, None), DOC2: (6000, 12, 12, 6000, "2026-04", None)}


def test_a_change_of_last_year_is_kept_for_its_payments_and_is_no_news(w):
    """$60.00 until May 2025, $72.00 from June 2 and through 2026. Asked who was paid what in 2025: Doctor Two's visits of that winter are held to the
    $60.00 of their days. The change itself is of before the 12 months the page is of, and is not told there."""
    staff(w)
    types(w, (DOC2, "127.80", DR, 70))
    came(w, (100, 20, "2025-01-06", "60.00"), (200, 12, "2025-01-07", "60.00", TWO), (300, 28, "2025-06-02", "72.00"), (400, 30, "2026-01-05", "72.00"))
    run(w)
    assert saved(w) == [("2025-06", 1, 6000, 7200, 32, 28, 36 * 1200)] and moves.first_month(w.store.conn) == "2025-11"
    assert paid_to(w, year="2025") == {DOC: (7200, 28, 48, 7200, None, None), DOC2: (6000, 12, 12, 6000, "2025-06", None)}
    assert paid_to(w) == {DOC: (7200, 30, 30, 7200, None, None)}
    d = read.moves_answer(w.store.conn)
    assert [d[k] for k in ("since", "down", "up", "medicare", "apart")] == ["2025-11", [], [], [], []]


def test_without_a_map_no_change_is_told(w):
    im.ensure_schema(w.store.conn)
    assert moves.first_month(w.store.conn) > "9999-12"


def test_a_price_list_does_not_move_because_other_patients_came(w):
    """MAPLE's visits stop in spring at $72.00 and OAK's begin in July at $65.00: two plans with a price each, and no change of either."""
    staff(w)
    came(w, (100, 24, "2026-01-05", "72.00", {"cls": "MAPLE PPO"}), (200, 20, "2026-07-06", "65.00", {"cls": "OAK PPO", "every": 5}))
    run(w)
    assert told(w, SMALL) == (7200, "plan", 24, None, None) and told(w, OLD_PLAN) == (6500, "plan", 20, None, None) and saved(w) == []


def test_a_plan_too_small_to_name_is_told_no_change(w):
    """Ten people on MAPLE, paid less since July: their plan is put together with others, so no change of a price can be said to be its own."""
    staff(w)
    came(w, (100, 30, "2026-01-05", "72.00", {"cls": "OAK PPO"}),
         *((300 + k, 1, f"2026-{month:02d}-{1 + k % 12:02d}", allowed, {"code": "11102", "charge": "300.00", "cls": "MAPLE PPO", "pat": 900 + k % 10})
           for k, (month, allowed) in enumerate([(2, "100.00")] * 12 + [(8, "90.00")] * 12)))
    run(w)
    assert all("MAPLE" not in p["name"] for p in got(w.store.conn, "imap_plans"))
    assert saved(w) == [] and [g["name"] for k in ("down", "up", "medicare", "apart") for g in read.moves_answer(w.store.conn)[k]] == []


def test_the_step_from_last_years_price(w):
    """$72.00 in 2025 and $75.60 in 2026, a change of 5 percent between the two years: one row of January. Where the price moved inside 2025 as
    well, before the months the figures are of, that is kept, and is no news."""
    staff(w)
    came(w, (100, 20, "2025-01-06", "60.00"), (150, 24, "2025-06-02", "72.00"), (200, 24, "2026-01-07", "75.60"))
    run(w)
    assert told(w) == (7560, "plan", 24, None, None)
    assert saved(w) == [("2025-06", 1, 6000, 7200, 20, 24, 26 * 1200), ("2026-01", 0, 7200, 7560, 24, 24, 26 * 360)]
    ((row,),) = [g["rows"] for g in read.moves_answer(w.store.conn)["up"]]
    assert (row["month"], row["inside"], row["change"], row["asked"]) == ("2026-01", False, 0.05, False)


def test_two_changes_of_one_price_in_one_month_are_told_as_one(w):
    """$76.00 in 2025. The new year begins at $65.00, on six visits until January 9, and goes on at $70.00 from the 14th. The table keeps both changes, for
    the payments of those days. The reader is told one: $76.00 before January, $70.00 since."""
    staff(w)
    came(w, (100, 30, "2025-02-03", "76.00"), (200, 6, "2026-01-02", "65.00", {"every": 1}), (300, 24, "2026-01-14", "70.00"))
    run(w)
    steps = saved(w)
    assert [m[:6] for m in steps] == [("2026-01", 0, 7600, 6500, 30, 6), ("2026-01", 1, 6500, 7000, 6, 24)]
    ((row,),) = [g["rows"] for g in read.moves_answer(w.store.conn)["down"]]
    assert [row[k] for k in ("month", "before_cents", "now_cents", "lines_before", "lines_now", "year_cents")] == [
        "2026-01", 7600, 7000, 30, 24, steps[0][6] + steps[1][6]]
    assert read.moves_answer(w.store.conn)["up"] == []


def test_a_price_that_was_back_within_the_month_is_told_no_change(w):
    """$70.00 in 2025, $65.00 on six visits until January 9 and $70.00 again from the 14th: nobody has to ask an insurer about that."""
    staff(w)
    came(w, (100, 30, "2025-02-03", "70.00"), (200, 6, "2026-01-02", "65.00", {"every": 1}), (300, 24, "2026-01-14", "70.00"))
    run(w)
    assert [m[:4] for m in saved(w)] == [("2026-01", 0, 7000, 6500), ("2026-01", 1, 6500, 7000)]
    assert [read.moves_answer(w.store.conn)[k] for k in ("down", "up", "medicare", "apart")] == [[], [], [], []]


@pytest.mark.parametrize("since", [0, 3])
def test_a_nurse_practitioner_whose_price_list_moved_with_the_physicians(w, since):
    """Doctors were paid $100.00 and are paid $110.00 from March. The nurse practitioner's twelve visits of January are at $85.00, with none or three
    since: their list's price goes with the physicians', and so does theirs. (Two rows of one code are read here, the physicians' and theirs.)"""
    staff(w)
    came(w, (100, 40, "2026-01-05", "100.00", {"every": 1}), (200, 24, "2026-03-02", "110.00", {"every": 1}),
         (300, 12, "2026-01-05", "85.00", {"npi": NP, "prov": NR, "every": 1}),
         *([(400, since, "2026-03-03", "93.50", {"npi": NP, "prov": NR, "every": 1})] if since else []))
    run(w)
    assert told(w, clinician="physician")[:2] == (11000, "plan") and told(w, clinician="pa_np") == (9350, "list", 24, "2026-03", 8500)


# ------------------------------------------------------------------------------------------------------------------------ plans that are new
def news(w: World) -> list[tuple]:
    names = {p["plan_id"]: p["name"] for p in got(w.store.conn, "imap_plans")}
    return [(names[r["plan_id"]], r["first_month"], names.get(r["was_plan_id"]), r["was_patients"], r["insurer_new"])
            for r in got(w.store.conn, "imap_new_plans")]


BEFORE = (100, 14, "2025-09-01", "72.00", {"every": 30, "cls": "OAK PPO"})          # 14 patients, September 2025 to September 2026


def test_a_plan_that_began_to_pay_in_the_last_three_months(w):
    """Twelve patients of MAPLE, the first payment in August 2026. In July it would be no news, and with ten patients it has no name."""
    staff(w)
    came(w, BEFORE, (300, 12, "2026-08-03", "72.00", {"cls": "MAPLE PPO"}), (400, 12, "2026-07-06", "72.00", {"cls": "ELDER PPO"}),
         (500, 10, "2026-08-03", "72.00", {"cls": "BIRCH PPO"}))
    run(w)
    assert news(w) == [(SMALL, "2026-08", None, None, 0)]
    d = read.moves_answer(w.store.conn)
    assert d["long_enough"] and [(n["name"], n["patients"], n["was"], n["insurer_new"]) for n in d["new_plans"]] == [(SMALL, 12, None, False)]


def test_a_plan_you_know_under_a_new_name(w):
    """Eleven of MAPLE's twelve patients came on OAK before: the page says so. The one of UNITED's plan is that insurer's first, and the patient
    who came on OAK only since is no sign of anything."""
    staff(w)
    came(w, BEFORE, *((300 + k, 1, "2026-08-03", "72.00", {"cls": "MAPLE PPO", "pat": 100 + k if k < 11 else 990}) for k in range(12)))
    came(w, (700, 11, "2026-09-01", "70.00", {"every": 5}), payer=UNITED)
    run(w)
    assert sorted(news(w)) == [(SMALL, "2026-08", OLD_PLAN, 11, 0), ("UnitedHealth commercial PPO", "2026-09", None, None, 1)]


@pytest.mark.parametrize("patients, was", [(22, (OLD_PLAN, 11)), (23, (None, None))])
def test_the_plan_before_had_half_of_the_patients_or_more(w, patients, was):
    """Eleven of MAPLE's patients came on OAK before. Of 22 that is half, and it may be OAK under a new name. Of 23 it is less, and nothing is said."""
    staff(w)
    came(w, BEFORE, *((300 + k, 1, "2026-08-03", "72.00", {"cls": "MAPLE PPO", "pat": 100 + k if k < 11 else 900 + k}) for k in range(patients)))
    run(w)
    assert news(w) == [(SMALL, "2026-08", *was, 0)]


def test_an_older_plan_with_the_same_people_since_is_not_the_one_before(w):
    """MAPLE's twelve patients were on OAK too, but only from October on: nobody was paid for by OAK before MAPLE."""
    staff(w)
    came(w, BEFORE, *((300 + k, 1, "2026-08-03", "72.00", {"cls": "MAPLE PPO", "pat": 800 + k}) for k in range(12)),
         *((330 + k, 1, "2026-10-05", "72.00", {"cls": "OAK PPO", "pat": 800 + k}) for k in range(12)))
    run(w)
    assert news(w) == [(SMALL, "2026-08", None, None, 0)]


@pytest.mark.parametrize("people, on_oak, was", [(24, 12, 12), (24, 11, None), (11, 11, 11), (12, 10, None)])
def test_most_of_its_patients_and_eleven_of_them_say_which_plan_it_was(w, people, on_oak, was):
    staff(w)
    came(w, BEFORE, *((300 + k, 1, "2026-08-03", "72.00", {"cls": "MAPLE PPO", "pat": 100 + k if k < on_oak else 900 + k}) for k in range(people)))
    run(w)
    assert news(w) == [(SMALL, "2026-08", OLD_PLAN if was else None, was, 0)]


def test_another_insurers_plan_is_not_the_one_before(w):
    """The people of MAPLE were all with another insurer until July: they changed their insurance, and no plan got a new name."""
    staff(w)
    came(w, (100, 14, "2025-09-01", "72.00", {"every": 30, "cls": "OAK PPO"}))
    came(w, *((500 + k, 1, "2026-02-02", "70.00", {"pat": 800 + k}) for k in range(12)), payer=UNITED)
    came(w, *((300 + k, 1, "2026-08-03", "72.00", {"cls": "MAPLE PPO", "pat": 800 + k}) for k in range(12)))
    run(w)
    assert news(w) == [(SMALL, "2026-08", None, None, 0)]


def test_small_plans_together_are_no_new_plan_and_none_before(w):
    """MAPLE's twelve people were on two plans of six each before: no one plan is it under another name. And two plans of seven people each that both
    began in September are too small to name: the row they share is no plan."""
    staff(w)
    came(w, BEFORE, *((500 + k, 1, "2026-02-02", "72.00", {"cls": "BIRCH PPO" if k < 6 else "CEDAR PPO", "pat": 800 + k}) for k in range(12)),
         *((300 + k, 1, "2026-08-03", "72.00", {"cls": "MAPLE PPO", "pat": 800 + k}) for k in range(12)))
    came(w, *((600 + k, 1, "2026-09-08", "70.00", {"cls": "ASH PPO" if k < 7 else "ELM PPO"}) for k in range(14)), payer=UNITED)
    run(w)
    assert sorted(p["patients"] for p in got(w.store.conn, "imap_plans") if p["fold"]) == [12, 14] and news(w) == [(SMALL, "2026-08", None, None, 0)]


@pytest.mark.parametrize("first, told", [("2025-12-15", False), ("2025-11-15", True)])
def test_no_plan_is_new_on_a_file_of_less_than_a_year(w, first, told):
    """Eleven full months are on file, or twelve."""
    staff(w)
    came(w, (100, 12, first, "72.00", {"cls": "OAK PPO", "every": 28}), (300, 12, "2026-08-03", "72.00", {"cls": "MAPLE PPO"}))
    run(w)
    assert im.info(w.store.conn)["months"]["n"] == 11 + told
    assert [n[0] for n in news(w)] == [SMALL] * told and read.moves_answer(w.store.conn)["long_enough"] is told


# ------------------------------------------------------------------------------------------------------------ the answer, its address, its page
@pytest.fixture(params=["file", "compact"])
def practice(request, tmp_path, monkeypatch):
    """The invented practice of tests/imap_world.py, with its raise at two plans, on a store of either kind."""
    monkeypatch.setattr(runtime, "_utc_now", lambda: datetime.fromisoformat(world.TODAY + "T18:00:00+00:00"))
    st = Store(str(tmp_path / "s.sqlite")) if request.param == "file" else Store(":memory:", compact=True)
    world.write_rows(st.conn)
    world.at_two_plans(st.conn)
    yield st.conn
    st.close()


def test_the_answer_of_the_invented_practice(practice):
    """Humana's PPO: 24 biopsies, $80.00 on the 13 until June and $72.00 on the 11 since July; the year's 22 come to $8.00 less each. Aetna's two
    PPOs of one price list: a 99214 at $95.00 in 2025 (22 visits of MAPLE's, 9 of BIRCH's) and at $100.00 in 2026 (33 and 11); the year's 46 are
    worth $5.00 more each. Medicare's fees rose by 0.8 and 8.7 percent, so neither change is its own."""
    d = read.moves_answer(practice)
    assert world.misfits(d, moves.ANSWERS["/api/insurers/moves"], of=moves) == []
    plans = {p["name"]: {"plan_id": p["plan_id"], "name": p["name"]} for p in world.tables()["imap_plans"]}
    office = {"part": "", "place": "office", "clinician": "physician", "plan": None, "few_patients": False, "asked": False}
    assert {k: v for k, v in d.items() if k not in read.head(practice) or k == "ready"} == {
        "ready": True, "failed": None, "since": "2025-12", "long_enough": True, "new_plans": [], "medicare": [], "apart": [],
        "down": [{"name": "Humana commercial PPO", "insurer": "Humana", "plans": [plans["Humana commercial PPO"]], "negotiable": True, "year_cents": -22 * 800, "codes": 1,
                  "rows": [office | {"code": "11102", "family": "Biopsies", "plans_n": 1, "month": "2026-07", "inside": True, "before_cents": 8000, "now_cents": 7200,
                                     "change": -0.1, "medicare_change": 0.008, "lines_before": 13, "lines_now": 11, "year_cents": -22 * 800}]}],
        "up": [{"name": "Aetna", "insurer": "Aetna", "plans": [plans["Aetna commercial PPO (MAPLE PPO)"], plans["Aetna commercial PPO (BIRCH PPO)"]], "negotiable": True,
                "year_cents": 46 * 500, "codes": 1,
                "rows": [office | {"code": "99214", "family": "Established patient visits", "plans_n": 2, "month": "2026-01", "inside": False, "before_cents": 9500,
                                   "now_cents": 10000, "change": 0.0526, "medicare_change": 0.0866, "lines_before": 31, "lines_now": 44, "year_cents": 46 * 500}]}]}


def test_the_page_tells_the_changes_of_the_maps_months(practice):
    """Of the first of them on, December 2025: one of the month before is kept in the table and is not told."""
    for month, told_there in (("2025-12", ["Humana commercial PPO"]), ("2025-11", [])):
        practice.execute("UPDATE imap_moves SET month = ?, day = ? WHERE inside = 1", (month, month + "-30"))
        assert [g["name"] for g in read.moves_answer(practice)["down"]] == told_there


@pytest.mark.parametrize("before, now, fees, told_as", [
    # down 10 percent: as Medicare's fee did where that went down by 8 percent (a quarter of its own change off) to 13.33
    (8000, 7200, (10000, 9000), "medicare"), (8000, 7200, (10000, 9200), "medicare"), (8000, 7200, (10000, 9210), "down"),
    (8000, 7200, (10000, 8667), "medicare"), (8000, 7200, (10000, 8660), "down"),
    (8000, 7200, (10000, 11000), "down"), (8000, 7200, (10000, 10000), "down"),                         # up, and not at all
    # a small change of Medicare's is no measure of one twice as large, by however little they differ
    (10000, 10175, (12500, 12600), "up"), (583, 574, (1000, 993), "down"), (10000, 10175, (10000, 10150), "medicare"),
    # a cent either way, where a quarter of its change is less than one: $1.00 at Medicare's plus 2.4 percent is $1.024
    (100, 103, (1000, 1024), "medicare"), (100, 104, (1000, 1024), "up"), (100, 102, (1000, 1035), "up"), (100, 98, (1000, 990), "medicare"),
    (50, 49, (1000, 1000), "down"), (50, 49, (1000, 1005), "down"),                                     # (nor where Medicare's went the other way)
    (8000, 7200, (None, 9000), "down"), (8000, 7200, (10000, None), "down")])                           # no fee to hold it to
def test_a_change_of_medicares_own_percent_stands_apart(practice, before, now, fees, told_as):
    """The price since is the one before times what Medicare's fee did that year, to a cent or a quarter of Medicare's own change: told apart. Anything
    else is the insurer's."""
    humana = practice.execute("SELECT cell_id FROM imap_moves WHERE inside = 1").fetchone()[0]
    practice.execute("UPDATE imap_moves SET before_cents = ?, now_cents = ? WHERE inside = 1", (before, now))

    def where() -> list[str]:
        d = read.moves_answer(practice)
        return [k for k in ("down", "up", "medicare", "apart") if any(g["insurer"] == "Humana" for g in d[k])]
    practice.execute("UPDATE imap_cells SET medicare_years = ? WHERE cell_id = ?", (json.dumps({y: f for y, f in zip(("2025", "2026"), fees) if f}), humana))
    assert where() == [told_as]
    # what Medicare paid the practice, where no fee is published
    practice.execute("UPDATE imap_cells SET medicare_years = '{}', medicare_last_cents = ?, medicare_cents = ? WHERE cell_id = ?", (*fees, humana))
    assert where() == [told_as]
    # drugs, skin substitutes and radiation are in none of the three
    practice.execute("UPDATE imap_cells SET group_name = 'drugs' WHERE cell_id = ?", (humana,))
    assert where() == ["apart"]


def test_the_largest_change_in_dollars_comes_first(practice):
    """Aetna's 99214 as a fall, worth $230.00 a year, before Humana's $176.00; and behind it once Humana's is worth $300.00."""
    practice.execute("UPDATE imap_moves SET before_cents = 10500, year_cents = -year_cents WHERE inside = 0")
    assert [g["name"] for g in read.moves_answer(practice)["down"]] == ["Aetna", "Humana commercial PPO"]
    practice.execute("UPDATE imap_moves SET year_cents = -30000 WHERE inside = 1")
    assert [g["name"] for g in read.moves_answer(practice)["down"]] == ["Humana commercial PPO", "Aetna"]


def test_a_price_lists_ups_and_downs_are_rows_of_their_own(practice):
    """One of Aetna's two plans was cut and the other raised, on a drug: two entries, each with its own dollars, never one with the difference."""
    cells = [r[0] for r in practice.execute("SELECT cell_id FROM imap_moves WHERE inside = 0 ORDER BY lines_now DESC").fetchall()]
    practice.executemany("UPDATE imap_cells SET group_name = 'drugs' WHERE cell_id = ?", [(c,) for c in cells])
    practice.execute("UPDATE imap_moves SET before_cents = 10500, year_cents = -year_cents WHERE cell_id = ?", (cells[1],))
    d = read.moves_answer(practice)
    assert [(g["name"], g["year_cents"] > 0, len(g["plans"])) for g in d["apart"]] == [
        ("Aetna commercial PPO (MAPLE PPO)", True, 1), ("Aetna commercial PPO (BIRCH PPO)", False, 1)] and d["up"] == []


def test_a_part_that_failed_says_so(w, monkeypatch):
    """The map stands and the page of this part says that it could not be made, with the error's type alone."""
    staff(w)
    came(w, *JULY)
    monkeypatch.setattr(moves, "_moves", lambda build: {}["a value of a file"])
    for payer in (ANTHEM, ("MEDICARE", "MEDICARE")):
        w.remit([""], "20261106", *payer)
    det = w.run(today="2026-11-12")
    im.refresh(det)
    d = read.moves_answer(w.store.conn)
    assert (d["ready"], d["failed"], d["down"], d["new_plans"]) == (True, "KeyError", [], []) and told(w)[0] == 6500


KEY = "a-second-long-password-9"


@pytest.fixture
def site(tmp_path, monkeypatch):
    """The app over a server's store that holds the map, with an owner's password set."""
    monkeypatch.setattr(runtime, "_utc_now", lambda: datetime.fromisoformat(world.TODAY + "T18:00:00+00:00"))
    monkeypatch.delenv("REMITWATCH_MODE", raising=False)
    db = str(tmp_path / "site.sqlite")
    st = Store(db)
    world.write_rows(st.conn)
    st.conn.commit()
    st.close()
    for name, value in (("DB_PATH", db), ("USERNAME", "oda"), ("PASSWORD", "a-long-password-for-tests"), ("OWNER_PASSWORD", KEY), ("_FAILED", {}), ("_OWNER_FAILED", {})):
        monkeypatch.setattr(api, name, value)
    client = TestClient(api.app)
    client.auth = ("oda", "a-long-password-for-tests")
    return client


def test_the_address_is_the_owners_and_only_a_server_has_the_map(site, monkeypatch):
    assert site.get("/api/insurers/moves").status_code == 403
    got = site.get("/api/insurers/moves", headers={"X-Owner-Password": KEY})
    assert got.status_code == 200 and got.json()["ready"] and [g["name"] for g in got.json()["down"]] == ["Humana commercial PPO"]
    monkeypatch.setattr(runtime, "serverless", lambda: True)
    d = site.get("/api/insurers/moves", headers={"X-Owner-Password": KEY}).json()
    assert d["ready"] is False and "down" not in d


def test_the_page(practice, tmp_path):
    """Every part of the page "Price changes", from the invented practice's own answer (tests/insurer_moves_view_check.js)."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not installed")
    here = os.path.dirname(os.path.abspath(__file__))
    (tmp_path / "answer.json").write_text(json.dumps(read.moves_answer(practice)))
    r = subprocess.run([node, os.path.join(here, "insurer_moves_view_check.js"), os.path.join(os.path.dirname(here), "remitwatch", "static"), str(tmp_path / "answer.json")],
                       capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stdout + r.stderr
    said = json.loads(r.stdout)
    assert said["checks"] > 20 and said["wrong"] == {}


if __name__ == "__main__":
    sys.exit(pytest.main([__file__, "-q"]))
