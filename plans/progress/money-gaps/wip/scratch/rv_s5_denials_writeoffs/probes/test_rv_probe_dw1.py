"""Reviewer probes (invented data only) for denials_writeoffs-1: a priced denial EMA wrote off, read beside a second EMA
claim of the same bill (a resubmission EMA made a claim of its own for), whose charge is still open with the insurer."""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch.detect import Detector  # noqa: E402
from tests.test_audit_money_rules import WO_POSTED, WO_SVC, _env, audit, gaps, kind, usual  # noqa: E402,F401
from tests.test_audit_review_fixes_denials_writeoffs import (PRICED_KEY, TODAY_IN_WINDOW, _on_the_table,  # noqa: E402
                                                             _priced_denial_835, _visit_in_ema)
from tests.test_selfcheck import ema_line  # noqa: E402


def _resubmission(c, link: int, bill: str, *, charges: int = 20000, status: str = "pending") -> None:
    """A second EMA claim for the same visit's 99214 under the same bill: its charge posted Apr 2, nothing answered yet,
    the whole charge open with the insurer."""
    ema_line(c, link, svc=WO_SVC, cpt="99214", bill=bill, payer_group="Cigna", payer_kind="commercial", charges=charges,
             ins_charges=charges, ins_paid=0, balance=charges, allowed=None, first_charge_posted="2026-04-02",
             status_class=status)
    c.commit()


@pytest.mark.parametrize("with_835", [False, True], ids=["ema_only", "with_835"])
def test_priced_denial_beside_a_resubmission_still_open(kind, with_835):
    c = kind.conn
    usual(c, code="99214", payer="CIGNA", payer_id="CG001", paid=110, charge=200)
    if with_835:
        _priced_denial_835(c)
    _visit_in_ema(c, 631, ins_paid=0, co45=9000, co97=11000, open_on_patient=0, allowed=11000)
    _resubmission(c, 632, "ZZ00T0631")
    got = _on_the_table(kind)
    assert sum(cents for _cat, cents in got) == 11000, got


def test_priced_denial_beside_a_resubmission_detection(kind):
    """What detection lists in that world (the 835 on file)."""
    c = kind.conn
    usual(c, code="99214", payer="CIGNA", payer_id="CG001", paid=110, charge=200)
    _priced_denial_835(c)
    _visit_in_ema(c, 631, ins_paid=0, co45=9000, co97=11000, open_on_patient=0, allowed=11000)
    _resubmission(c, 632, "ZZ00T0631")
    Detector(kind.store, "d1", today=TODAY_IN_WINDOW).run()
    kind.reopen()
    c = kind.conn
    items = c.execute("""SELECT finding_id, signal, work_state, expected_cents - paid_cents, procedure_code FROM findings
                         WHERE work_state IN ('work_now', 'waiting')""").fetchall()
    audit(c, TODAY_IN_WINDOW)
    lists = {lst: [(x["key"], x["category"], x["cents"], x["finding_id"]) for x in gaps(c, lst=lst) if x["key"] == PRICED_KEY]
             for lst in ("gap", "listed", "held", "wasted")}
    wasted = [(x.get("finding_id"), x.get("category"), x.get("cents")) for x in gaps(c, lst="wasted")]
    print("ITEMS", [tuple(r) for r in items])
    print("LISTS", lists)
    print("WASTED", wasted)
    assert any(s == "EM_BUNDLED_NO_MODIFIER" for _f, s, _w, _x, _p in items), items
    assert sum(x[2] for lst in ("gap", "listed") for x in lists[lst]) == 11000, (items, lists, wasted)
