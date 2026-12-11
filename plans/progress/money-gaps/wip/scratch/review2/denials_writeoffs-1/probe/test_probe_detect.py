"""Probe (invented data): what detection lists for the same priced denial, and what the audit counts beside it."""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.getcwd())

from remitwatch import selfcheck as sc  # noqa: E402
from remitwatch.detect import Detector  # noqa: E402
from tests.test_audit_money_rules import WO_POSTED, WO_SVC, audit, gaps, usual  # noqa: E402
from tests.test_selfcheck import ema_line, remit  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from test_denials_writeoffs_1 import _env, kind, _priced_denial_in_ema  # noqa: E402,F401


@pytest.mark.parametrize("with_835", [True, False])
def test_probe(kind, with_835):
    c = kind.conn
    usual(c, code="99214", payer="CIGNA", payer_id="CG001", paid=110, charge=200)
    if with_835:
        remit(c, WO_POSTED, "ZZ00T0631C001",
              [("11102", 150, 100, [("CO", "45", 50)], WO_SVC),
               ("99214", 200, 0, [("CO", "45", 90), ("CO", "97", 110)], WO_SVC, {"allowed": 110})],
              payer="CIGNA", payer_id="CG001")
        ema_line(c, 631, svc=WO_SVC, cpt="11102", bill="ZZ00T0631", payer_group="Cigna", payer_kind="commercial",
                 charges=15000, ins_charges=15000, ins_paid=10000, contractual=5000, balance=0, allowed=10000,
                 last_ins_paid=WO_POSTED, first_charge_posted=WO_SVC, status_class="paid")
    _priced_denial_in_ema(c, 631, beside_co45=True)
    Detector(kind.store, "r1", today="2026-05-03").run()
    kind.reopen()
    c = kind.conn
    rows = c.execute("""SELECT signal, procedure_code, status, work_state, shortfall_cents, expected_cents FROM findings
                        WHERE procedure_code = '99214' OR procedure_code IS NULL""").fetchall()
    print("\nDETECTION", with_835, [tuple(r) for r in rows])
    audit(c, "2026-05-03")
    print("AUDIT", with_835, [(x["key"], x["category"], x["cents"], lst) for lst in ("gap", "listed", "held")
                              for x in gaps(c, lst=lst) if "99214" in x["key"] and "0631" in x["key"]])
