"""PROBE (prints only, invented data): TB12 own-claim-first against detection's amount rule."""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.test_audit_money_rules import _env, audit, kind, usual  # noqa: E402,F401
from tests.test_audit_more_denials import TBB, TB_SVC, _takebacks, send  # noqa: E402
from tests.test_selfcheck import remit  # noqa: E402


def _pay(c, day, pcn, dollars, status="1"):
    remit(c, day, pcn, [("99213", 150, dollars, [("CO", "45", 150 - dollars)], TB_SVC)], status=status)


def _take(c, day, pcn, dollars):
    remit(c, day, pcn, [("99213", -150, -dollars, [("CO", "45", dollars - 150)], TB_SVC)], status="22")


@pytest.mark.parametrize("case", ["amount_of_the_duplicate_under_the_original", "reprocessed_then_voided",
                                  "both_taken_back_newest_first"])
def test_rv4_probe_tb12(kind, case):
    c = kind.conn
    send(c, "K1", TBB + "C001", "2026-03-05", "1", payer="TESTCARE", svc=TB_SVC)
    if case == "amount_of_the_duplicate_under_the_original":
        _pay(c, "2026-03-10", TBB + "C001", 90)
        send(c, "K2", TBB + "C002", "2026-03-25", "1", payer="TESTCARE", svc=TB_SVC)
        _pay(c, "2026-04-01", TBB + "C002", 60)
        send(c, "K3", TBB + "C002", "2026-04-05", "8", payer="TESTCARE", svc=TB_SVC)
        _take(c, "2026-05-01", TBB + "C001", 60)
    elif case == "reprocessed_then_voided":
        _pay(c, "2026-03-10", TBB + "C001", 90)
        _take(c, "2026-04-01", TBB + "C001", 90)
        _pay(c, "2026-04-01", TBB + "C001", 60)
        send(c, "K3", TBB + "C001", "2026-04-05", "8", payer="TESTCARE", svc=TB_SVC)
        _take(c, "2026-04-20", TBB + "C001", 60)
    else:
        _pay(c, "2026-03-10", TBB + "C001", 90)
        send(c, "K2", TBB + "C002", "2026-03-25", "1", payer="TESTCARE", svc=TB_SVC)
        _pay(c, "2026-04-01", TBB + "C002", 90)
        send(c, "K3", TBB + "C002", "2026-04-05", "8", payer="TESTCARE", svc=TB_SVC)
        _take(c, "2026-05-01", TBB + "C001", 90)
        _take(c, "2026-05-02", TBB + "C002", 90)
    items, r = _takebacks(kind)
    print("TB12", case, items, {k: r.get(k) for k in ("gap_n", "gap_cents", "listed_n", "listed_cents", "voided_n", "voided_cents")})
