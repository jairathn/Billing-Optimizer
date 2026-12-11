"""Scratch (fifth review only): the builder's residual, another payer's first answer onto the deductible after a takeback.
Self-contained so it runs at the group's base."""
from __future__ import annotations

import pytest

from remitwatch import selfcheck as sc
from remitwatch.detect import Detector
from tests.review3.r3helpers import NPI, WHO, sv, visit_paid, visit_reversed
from tests.test_audit_money_rules import _env, audit, gaps  # noqa: F401
from tests.test_features import clean_visits
from tests.test_takebacks_and_recoveries import World

WORLD_ON, WORLD_BILL = "2026-09-20", "CB0000300"
TESTCARE = dict(payer="TESTCARE HEALTH", payer_id="TC001")
UMR = dict(payer="UNITED MEDICAL RESOURCES", payer_id="UMR01")


def _answer_as(pcn, status, charge, paid, lines, cfi, ctl="PC1", patient="0.00"):
    return (f"CLP*{pcn}*{status}*{charge}*{paid}*{patient}*{cfi}*{ctl}*11~NM1*QC*1*{WHO}~NM1*82*2*TEST PROVIDER*****XX*{NPI}~"
            f"DTM*232*20260401~{lines}")


@pytest.mark.parametrize("wkind", ["file", "compact"])
@pytest.mark.parametrize("st", ["1", "2"])
def test_world_other_payer_first_answer_onto_the_deductible(tmp_path, wkind, st):
    w = World(tmp_path, wkind)
    pcn = f"{WORLD_BILL}C024"
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60"), "20260301", **TESTCARE)
    w.remit([visit_paid(pcn, payer_ctl="TC9")], "20260520", **TESTCARE)
    w.remit([visit_reversed(pcn, payer_ctl="TC9")], "20260610", **TESTCARE)
    ded = sv("99214", "223.65", "0.00", 1, "CAS*PR*1*117.60~CAS*CO*45*106.05~")
    w.remit([_answer_as(pcn, st, "223.65", "0.00", ded, "12", ctl="PC300C", patient="117.60")], "20260620", **UMR)
    Detector(w.store, run_id="r1", today=WORLD_ON).run()
    items = sorted((r["signal"], r["work_state"]) for r in w.rows("status = 'open' AND COALESCE(stale, 0) = 0")
                   if r["patient_control_number"].startswith(WORLD_BILL))
    audit(w.store.conn, WORLD_ON)
    lines = sorted((lst, g["category"], g["cents"]) for lst in sc.AUDIT_LISTS for g in gaps(w.store.conn, None, lst)
                   if g["key"].startswith(WORLD_BILL))
    print("RESULT C", st, wkind, items, lines)
    w.store.close()
