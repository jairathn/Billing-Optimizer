"""One recovery on two items of a claim of several services: it is counted twice.

A claim of a visit and a biopsy: Medicare refuses the visit, withholds its $120.00, approves the claim again on a remittance of $0
(the entry J1 beside the new answer holds back the $120.00 it adds) and sends the money on another check. The author's rule
(detect._held_money, test_medicare_gives_money_back): "What came is one recovery: the takeback item's where one was listed for that
payment, else the refusal's". On a claim of the visit alone the two items hold $120.00 together. With the biopsy beside it they hold
$228.00: the rule finds the held payment only where the J1 is as large as the whole new answer, biopsy included.

Every name, claim id, insurer's number, trace and amount here is invented."""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.review3.r3helpers import WHO, clm, sv  # noqa: E402
from tests.test_medicare_gives_money_back import (  # noqa: E402,F401
    C, FULL, World, approved, kind, names, number, others, own_number, paid_then_withheld, usual, withheld)


def visit_and_biopsy(status: str, n: int, visit_paid: float) -> str:
    """One claim of two services: the visit, and a biopsy paid $90.00 in every answer."""
    s = -1 if status == "22" else 1
    cas = f"CAS*CO*45*{s * (240 - visit_paid):.2f}~" if visit_paid else f"CAS*CO*97*{s * 240:.2f}~"
    return clm(C, status, f"{s * 440:.2f}", f"{s * (visit_paid + 90):.2f}",
               sv("99214", f"{s * 240:.2f}", f"{s * visit_paid:.2f}", s, cas, "20260401", allowed=FULL if s > 0 and visit_paid else None)
               + sv("11102", f"{s * 200:.2f}", f"{s * 90:.2f}", s, f"CAS*CO*45*{s * 110:.2f}~", "20260401", allowed="90.00" if s > 0 else None),
               who=WHO, payer_ctl=number(n))


@pytest.mark.parametrize("money", ["a WO that names the claim", "a 72 of its own number"])
@pytest.mark.parametrize("claim", ["the visit alone", "the visit and a biopsy"])
def test_the_money_that_came_back_is_one_recovery(tmp_path, kind, claim, money):
    """Run three times, as every day does: refused (May 20), approved and the money not here yet (Jun 18), the money here (Jun 25). The
    check of Jun 20 brought $120.00, so the claim's items hold $120.00 recovered between them, never more."""
    w = World(tmp_path, kind)
    usual(w)
    if claim == "the visit alone":
        paid_then_withheld(w)
    else:
        w.remit([visit_and_biopsy("1", 1, 120)], "20260410", amount="210.00")
        w.remit([visit_and_biopsy("22", 1, 120), visit_and_biopsy("1", 2, 0)], "20260501", [("FB", names(2), -120.0)], amount="0.00")
        w.remit([others(1)], "20260515", [("WO", withheld(2), 120.0)], amount="0.00")
    w.run("r1", today="2026-05-20")
    if claim == "the visit alone":
        approved(w)
    else:
        w.remit([visit_and_biopsy("22", 2, 0), visit_and_biopsy("1", 3, 120)], "20260615", [("J1", names(2), 120.0)], amount="0.00")
    w.run("r2", today="2026-06-18")
    entry = ("WO", withheld(3), -120.0) if money.startswith("a WO") else ("72", own_number(5), -120.0)
    w.remit([others(5)], "20260620", [entry], amount="240.00")
    w.run("r3", today="2026-06-25")
    got = {r["signal"]: r["recovered_cents"] or 0 for r in w.rows(f"patient_control_number = '{C}' AND status = 'resolved'")}
    assert sum(got.values()) == 12000, got
