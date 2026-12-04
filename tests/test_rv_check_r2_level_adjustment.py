"""Release check of wip/rv-fix, round 2 (F3 after b93f5cf): a visit the payer itself says it cut for the level stays
listed, whatever the size of its cut.

detect.py's level branch (DOWNCODE_LEVEL_REDUCED) sizes a visit by the payer's own level-of-care adjustment (CO-186) while
allowed + that adjustment stays under the payer's usual rate; at or above it, the usual rate caps the item (the payer
computes its adjustment from the physician fee even when the visit is paid at a lower rate). The review found that since
b93f5cf a usual rate of a later year than the service's then dropped the visit (_later_year_short: no item, and an item
listed before left by the retired route, counted later_year_rate): a 99214 of December 2025 allowed $118.00 with the
payer's own CO-186 of $5.00 was listed, but the same visit with a CO-186 of $9.00, $10.00 or $20.00 was not listed at all.

Now the payer's own adjustment is what calls the visit short, whatever its size; the later year's rate only caps what the
item is worth, and its basis says both. So every such visit is listed: worth the payer's own adjustment while that stays
under the usual rate ($5.00, $8.99), else the gap to the usual rate ($9.00), never more than the adjustment. An item an
earlier release listed for such a visit stays on Work now.

World: the fixer's own (_visit_world of tests/test_rv_check_later_year_rate.py): the payer's 2026 rate for 99214 is $127.00
on 25 visits, it has no 2025 rate of its own. Every name, number and amount is invented. Both store kinds."""
from __future__ import annotations

import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from tests.test_rv_check_later_year_rate import MONEY, _env, _old_listed, _visit_world, kind  # noqa: E402,F401


def _cas(level: str) -> str:
    """The visit's adjustments: CO-45 for the rest of the $105.65 written down, CO-186 (level of care) for `level`."""
    return f"CAS*CO*45*{105.65 - float(level):.2f}**186*{level}~"


@pytest.mark.parametrize("level", ["5.00", "8.99", "9.00", "10.00", "20.00"])
def test_a_visit_cut_by_the_payers_own_level_adjustment_stays_listed_whatever_its_size(tmp_path, kind, level):
    w = _visit_world(tmp_path, kind, _cas(level))
    rows = w.rows(MONEY)
    got = [(r["signal"], r["expected_cents"], r["shortfall_cents"], r["ev"].get("level_adjustment_cents")) for r in rows]
    bases = [str(r["ev"].get("basis") or "") for r in rows]
    w.store.close()
    assert [g[0] for g in got] == ["DOWNCODE_LEVEL_REDUCED"], (
        f"the payer reports its own level-of-care cut of ${level} (CO-186) on the visit, and the visit is not listed", got)
    cut = round(float(level) * 100)
    short = min(cut, 12700 - 11800)          # the payer's own cut, capped at its usual (2026) rate for the visit
    assert got == [("DOWNCODE_LEVEL_REDUCED", 11800 + short, short, cut)], got
    assert f"the payer's own level-of-care adjustment (186 ${level})" in bases[0], bases


def test_an_item_listed_before_this_round_for_such_a_visit_does_not_leave_work_now(tmp_path, kind):
    """The release before this round listed the visit (expected $127.00, short $9.00); the payer's own CO-186 of $10.00 is
    on its answer. The run keeps it on Work now: the payer itself reports the cut, so the later-year route never retires it."""
    w = _visit_world(tmp_path, kind, _cas("10.00"))
    fid = _old_listed(w, "CB0000900C017", "99214", "DOWNCODE_LEVEL_REDUCED", 900)
    det = w.run(today="2026-02-15")
    row = w.store.conn.execute("SELECT stale, work_state FROM findings WHERE finding_id=?", (fid,)).fetchone()
    retired = det.retired.get(fid)
    w.store.close()
    assert retired is None and row is not None and not row["stale"] and row["work_state"] in ("work_now", "waiting"), (
        "a visit the payer cut by its own CO-186 of $10.00 left Work now", retired, dict(row) if row else None)
