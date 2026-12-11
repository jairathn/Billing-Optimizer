"""Reviewer probe (invented data only): what detection lists for the worlds where the audit reads CO-42 as a cut."""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch.detect import Detector  # noqa: E402
from tests.test_audit_money_rules import WO_POSTED, WO_SVC, _env, audit, gaps, kind, usual  # noqa: E402,F401
from tests.test_audit_review_fixes_denials_writeoffs import TODAY_IN_WINDOW  # noqa: E402
from tests.test_selfcheck import ema_line, remit  # noqa: E402


@pytest.mark.parametrize("ema_allowed,patient_reason,on_835", [(6000, False, False), (0, True, False), (0, False, True)],
                         ids=["allowed_amount", "patient_reason", "the_835"])
def test_detection_on_co42_beside_a_deductible(kind, ema_allowed, patient_reason, on_835):
    c = kind.conn
    usual(c, code="99214", payer="CIGNA", payer_id="CG001", paid=110, charge=200)
    if on_835:
        remit(c, WO_POSTED, "ZZ00T0611C001", [("99214", 200, 0, [("PR", "1", 60), ("CO", "42", 140)], WO_SVC, {"allowed": 60})],
              payer="CIGNA", payer_id="CG001")
    ema_line(c, 611, svc=WO_SVC, cpt="99214", bill="ZZ00T0611", payer_group="Cigna", payer_kind="commercial", charges=20000,
             ins_charges=20000, ins_paid=0, noncontractual=14000, nonroutine=14000, balance=6000, allowed=ema_allowed,
             denial_first_posted=WO_POSTED, first_charge_posted=WO_SVC, status_class="paid")
    for grp, carc, cls, cents in (("CO", "42", "other", 14000),) + ((("PR", "1", "patient", 0),) if patient_reason else ()):
        c.execute("""INSERT INTO ema_line_reasons (link, svc, cpt, grp, code, reason_class, payer, contractual, noncontractual,
                     rows, first_posted, last_posted) VALUES (611, ?, '99214', ?, ?, ?, 'CIGNA', 0, ?, 1, ?, ?)""",
                  (WO_SVC, grp, carc, cls, cents, WO_POSTED, WO_POSTED))
    c.commit()
    Detector(kind.store, "d1", today=TODAY_IN_WINDOW).run()
    kind.reopen()
    c = kind.conn
    items = [tuple(r) for r in c.execute("""SELECT signal, work_state, expected_cents, carc FROM findings
                                           WHERE work_state IN ('work_now', 'waiting')""")]
    audit(c, TODAY_IN_WINDOW)
    lines = sorted((lst, x["key"], x["category"], x["cents"], x["finding_id"]) for lst in ("gap", "listed", "held")
                   for x in gaps(c, lst=lst))
    print("CASE", ema_allowed, patient_reason, on_835, "ITEMS", items, "AUDIT", lines)
