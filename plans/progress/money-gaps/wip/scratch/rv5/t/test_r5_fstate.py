"""Scratch (fifth review only): why detection's TAKEBACK is done when the reversing remittance recodes the service."""
from __future__ import annotations

import pytest

from remitwatch.detect import Detector
from tests.review3.r3helpers import visit_paid, visit_reversed
from tests.test_audit_money_rules import _env  # noqa: F401
from tests.test_audit_more_takebacks import WORLD_BILL, WORLD_ON, World
from tests.test_features import clean_visits

UMR = dict(payer="UNITED MEDICAL RESOURCES", payer_id="UMR01")
WAUSAU = dict(payer="WAUSAU", payer_id="WAUS1")


@pytest.mark.parametrize("rev", ["wausau_by_number", "umr_itself"])
def test_f_state(tmp_path, rev):
    w = World(tmp_path, "file")
    pcn = f"{WORLD_BILL}C024"
    who = WAUSAU if rev == "wausau_by_number" else UMR
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60") + clean_visits(40, 25, "99213", "223.65", "80.00"), "20260301", **UMR)
    w.remit([visit_paid(pcn, payer_ctl="PC300B")], "20260520", **UMR)
    w.remit([visit_reversed(pcn, payer_ctl="PC300B"),
             visit_paid(pcn, paid="80.00", code="99213", charge="223.65", payer_ctl="PC300C")], "20260610", **who)
    Detector(w.store, run_id="r1", today=WORLD_ON).run()
    for r in w.rows("signal = 'TAKEBACK'"):
        print("ITEM", rev, {k: r.get(k) for k in ("status", "work_state", "state_rule", "state_basis", "auto_note",
                                                  "state_detail") if k in r}, sorted(k for k in r if "state" in k or "reason" in k or "why" in k))
    w.store.close()
