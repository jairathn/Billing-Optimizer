"""Scratch probe (never committed): TB15 when the second payer's share is reversed by its company's reversal by claim
number. Invented data only."""
from __future__ import annotations

import pytest

from remitwatch import selfcheck as sc
from remitwatch.detect import Detector
from tests.review3.r3helpers import sv, visit_denied_line
from tests.test_audit_money_rules import _env, audit, gaps, kind, usual  # noqa: F401
from tests.test_audit_more_takebacks import (SVC_DAY, TAKEN_ON, ON, TESTCARE, WORLD_BILL, WORLD_ON, World, _answer_as, back,
                                             claim_number, line, remit)
from tests.test_features import clean_visits

UMR = dict(payer="UNITED MEDICAL RESOURCES", payer_id="UMR01")
WAUSAU = dict(payer="WAUSAU", payer_id="WAUS1")


@pytest.mark.parametrize("rev", ["wausau", "umr"])
def test_tb15_remit(kind, rev):
    if kind.kind != "file":
        pytest.skip("probe on the file store only")
    c = kind.conn
    usual(c)
    remit(c, "2026-03-05", "ZZ00T0961C001", [("99213", 150, 0, [("CO", "50", 150)], SVC_DAY)])
    claim_number(c, remit(c, "2026-03-20", "ZZ00T0961C001", [line(c, paid=20)], status="2", **UMR)[0], "PC300B")
    claim_number(c, remit(c, TAKEN_ON, "ZZ00T0961C001", [back(c, paid=20)], status="22", **(WAUSAU if rev == "wausau" else UMR))[0],
                 "PC300B")
    audit(c, ON)
    print("RESULT TB15 remit", rev, sorted((lst, g["category"], g["cents"]) for lst in sc.AUDIT_LISTS for g in gaps(c, None, lst)
                                           if g["key"].startswith("ZZ00T0961")))


@pytest.mark.parametrize("rev", ["wausau", "umr"])
def test_tb15_world(tmp_path, rev):
    w = World(tmp_path, "file")
    pcn = f"{WORLD_BILL}C024"
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60"), "20260301", **TESTCARE)
    w.remit([visit_denied_line(pcn, carc="50")], "20260420", **TESTCARE)
    share = sv("99214", "223.65", "20.00", 1, "CAS*CO*45*203.65~", allowed="20.00")
    w.remit([_answer_as(pcn, "2", "223.65", "20.00", share, "12", ctl="PC300B")], "20260520", **UMR)
    rshare = sv("99214", "-223.65", "-20.00", -1, "CAS*CO*45*-203.65~")
    w.remit([_answer_as(pcn, "22", "-223.65", "-20.00", rshare, "12", ctl="PC300B")], "20260610",
            **(WAUSAU if rev == "wausau" else UMR))
    Detector(w.store, run_id="r1", today=WORLD_ON).run()
    items = sorted((r["signal"], r["procedure_code"], r["work_state"], r.get("shortfall_cents"))
                   for r in w.rows("status = 'open' AND COALESCE(stale, 0) = 0") if r["patient_control_number"].startswith(WORLD_BILL))
    audit(w.store.conn, WORLD_ON)
    print("RESULT TB15 world", rev, items, sorted((lst, g["category"], g["cents"]) for lst in sc.AUDIT_LISTS
                                                  for g in gaps(w.store.conn, None, lst) if g["key"].startswith(WORLD_BILL)))
    w.store.close()
