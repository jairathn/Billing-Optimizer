"""Reviewer probes (invented data only) for denials_writeoffs-1: a line whose charge row is outside Production's span."""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch.detect import Detector  # noqa: E402
from tests.test_audit_money_rules import WO_POSTED, WO_SVC, _env, audit, gaps, kind, usual  # noqa: E402,F401
from tests.test_audit_review_fixes_denials_writeoffs import TODAY_IN_WINDOW, _reason  # noqa: E402
from tests.test_selfcheck import ema_line  # noqa: E402

KEY = f"ZZ00T0631|{WO_SVC}|99214"


def _lines(c):
    return sorted((lst, x["key"], x["category"], x["cents"], x["finding_id"]) for lst in ("gap", "listed", "held")
                  for x in gaps(c, lst=lst) if x["key"] == KEY)


@pytest.mark.parametrize("shape", ["deductible_pr_row", "priced_denial_no_pr"])
def test_charge_row_outside_productions_span(kind, shape):
    """EMA only. The 99214's charge was posted before Production's span (no charge row: charges 0). Cigna's first answer
    posted Mar 28 inside the span with EMA's allowed amount $110 and a CO-97 $90 EMA's posting rule wrote off.
    deductible_pr_row: the $110 went to the deductible (EMA posted PR-1, the balance $110 on the patient).
    priced_denial_no_pr: nothing on the patient (the denial the payer priced)."""
    c = kind.conn
    usual(c, code="99214", payer="CIGNA", payer_id="CG001", paid=110, charge=200)
    pr = shape == "deductible_pr_row"
    ema_line(c, 631, svc=WO_SVC, cpt="99214", bill="ZZ00T0631", payer_group="Cigna", payer_kind="commercial", charges=0,
             ins_charges=0, ins_paid=0, contractual=0, noncontractual=9000, nonroutine=9000,
             balance=0, allowed=11000, denial_first_posted=WO_POSTED, first_charge_posted=None, status_class="paid")
    _reason(c, 631, "CO", "97", "bundling", 0, 9000)
    if pr:
        _reason(c, 631, "PR", "1", "patient", 0, 0)
    c.commit()
    kind.reopen()
    audit(kind.conn, TODAY_IN_WINDOW)
    got = _lines(kind.conn)
    Detector(kind.store, "d1", today=TODAY_IN_WINDOW).run()
    kind.reopen()
    items = [tuple(r) for r in kind.conn.execute("""SELECT signal, work_state, expected_cents, carc FROM findings
                                                    WHERE work_state IN ('work_now', 'waiting')""")]
    print("SHAPE", shape, "AUDIT", got, "ITEMS", items)
