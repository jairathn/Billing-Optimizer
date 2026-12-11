"""Scratch (fifth review only): two takebacks of one service on its newest day, by two payers of two windows: is the
line dated and named alike on every store? Invented data only."""
from __future__ import annotations

import pytest

from remitwatch import selfcheck as sc
from tests.test_audit_money_rules import OTHER, _env, audit, gaps, kind  # noqa: F401
from tests.test_audit_more_takebacks import PAID_ON, TAKEN_ON, back, line, remit


@pytest.mark.parametrize("order", ["ma_first", "other_first"])
def test_two_takebacks_on_the_newest_day(kind, order):
    c = kind.conn
    # Testcare's Medicare Advantage plan (16) paid $90 on Mar 10; Otherplan paid $90 on Mar 12; both took theirs back on
    # May 1, in two remittances written in `order`
    remit(c, PAID_ON, "ZZ00T0961C001", [line(c)], cfi="16")
    remit(c, "2026-03-12", "ZZ00T0961C001", [line(c)], **OTHER)
    first, second = (dict(cfi="16"), OTHER) if order == "ma_first" else (OTHER, dict(cfi="16"))
    remit(c, TAKEN_ON, "ZZ00T0961C001", [back(c)], status="22", **first)
    remit(c, TAKEN_ON, "ZZ00T0961C001", [back(c)], status="22", **second)
    kind.reopen()
    audit(kind.conn, "2026-06-01")
    got = sorted((lst, g["cents"], g.get("deadline"), g.get("payer_group")) for lst in sc.AUDIT_LISTS
                 for g in gaps(kind.conn, "takebacks", lst) if g["key"].startswith("ZZ00T0961"))
    print("RESULT sameday", order, kind.kind, got)
