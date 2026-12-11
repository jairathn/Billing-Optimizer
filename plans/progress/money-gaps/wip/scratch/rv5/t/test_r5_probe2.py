"""Scratch probes (fifth review only, never committed), second batch. Invented data only."""
from __future__ import annotations

import pytest

from remitwatch import selfcheck as sc
from remitwatch.detect import Detector
from tests.review3.r3helpers import visit_paid, visit_reversed
from tests.test_audit_money_rules import _env, audit, gaps, kind, tk_of, usual  # noqa: F401
from tests.test_audit_more_takebacks import (ON, PAID_ON, TAKEN_ON, WORLD_BILL, WORLD_ON, World, add_claim, back, claim_number,
                                             line, remit, takeback_rows)
from tests.test_features import clean_visits

UMR = dict(payer="UNITED MEDICAL RESOURCES", payer_id="UMR01")
WAUSAU = dict(payer="WAUSAU", payer_id="WAUS1")


def _items(w):
    return sorted((r["signal"], r["work_state"], r.get("payer_group"), r.get("shortfall_cents"))
                  for r in w.rows("status = 'open' AND COALESCE(stale, 0) = 0") if r["patient_control_number"].startswith(WORLD_BILL))


def _lines(w):
    return sorted((lst, g["key"], g["category"], g["cents"], g.get("payer_group"), g.get("deadline")) for lst in sc.AUDIT_LISTS
                  for g in gaps(w.store.conn, None, lst) if g["key"].startswith(WORLD_BILL))


# ---- F: a recode in the reversing remittance itself (TB9's 'with_reversal'), by the company or by the payer itself
@pytest.mark.parametrize("wkind", ["file", "compact"])
@pytest.mark.parametrize("rev", ["wausau_by_number", "umr_itself"])
def test_world_recode_beside_the_reversal(tmp_path, wkind, rev):
    w = World(tmp_path, wkind)
    pcn = f"{WORLD_BILL}C024"
    who = WAUSAU if rev == "wausau_by_number" else UMR
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60") + clean_visits(40, 25, "99213", "223.65", "80.00"), "20260301", **UMR)
    w.remit([visit_paid(pcn, payer_ctl="PC300B")], "20260520", **UMR)
    w.remit([visit_reversed(pcn, payer_ctl="PC300B"),
             visit_paid(pcn, paid="80.00", code="99213", charge="223.65", payer_ctl="PC300C")], "20260610", **who)
    Detector(w.store, run_id="r1", today=WORLD_ON).run()
    items = _items(w)
    audit(w.store.conn, WORLD_ON)
    print("RESULT F", rev, wkind, items, _lines(w))
    w.store.close()


@pytest.mark.parametrize("rev", ["wausau_by_number", "umr_itself"])
def test_remit_recode_beside_the_reversal(kind, rev):
    c = kind.conn
    who = WAUSAU if rev == "wausau_by_number" else UMR
    claim_number(c, remit(c, PAID_ON, "ZZ00T0953C001", [line(c, "14301")], **UMR)[0], "PC300B")
    r = remit(c, TAKEN_ON, "ZZ00T0953C001", [back(c, "14301")], status="22", **who)[0]
    claim_number(c, r, "PC300B")
    add_claim(c, tk_of(c, r), "ZZ00T0953C001", [line(c, "14021")], **who)
    kind.reopen()
    audit(kind.conn, ON)
    print("RESULT RF", rev, takeback_rows(kind.conn))


# ---- A again (for the sketch tree): the price of a repayment the company's reversal took again by claim number
@pytest.mark.parametrize("rev", ["wausau_by_number", "umr_itself", "wausau_repaid_stands"])
def test_remit_price_after_a_repayment_taken_again_by_claim_number(kind, rev):
    c = kind.conn
    usual(c, payer=UMR["payer"], payer_id=UMR["payer_id"], paid=60)
    who = UMR if rev == "umr_itself" else WAUSAU
    claim_number(c, remit(c, PAID_ON, "ZZ00T0951C001", [line(c)], **UMR)[0], "PC300B")
    claim_number(c, remit(c, "2026-04-01", "ZZ00T0951C001", [back(c)], status="22", **who)[0], "PC300B")
    claim_number(c, remit(c, "2026-04-20", "ZZ00T0951C001", [line(c)], **UMR)[0], "PC300C")
    if rev != "wausau_repaid_stands":
        claim_number(c, remit(c, TAKEN_ON, "ZZ00T0951C001", [back(c)], status="22", **who)[0], "PC300C")
    kind.reopen()
    audit(kind.conn, ON)
    print("RESULT A2", rev, takeback_rows(kind.conn))


@pytest.mark.parametrize("wkind", ["file", "compact"])
@pytest.mark.parametrize("rev", ["wausau_by_number", "umr_itself"])
def test_world_price_after_a_repayment_taken_again_by_claim_number(tmp_path, wkind, rev):
    w = World(tmp_path, wkind)
    pcn = f"{WORLD_BILL}C024"
    who = WAUSAU if rev == "wausau_by_number" else UMR
    w.remit(clean_visits(1, 25, "99214", "223.65", "80.00"), "20260301", **UMR)
    w.remit([visit_paid(pcn, payer_ctl="PC300B")], "20260420", **UMR)
    w.remit([visit_reversed(pcn, payer_ctl="PC300B")], "20260501", **who)
    w.remit([visit_paid(pcn, payer_ctl="PC300C")], "20260520", **UMR)
    w.remit([visit_reversed(pcn, payer_ctl="PC300C")], "20260610", **who)
    Detector(w.store, run_id="r1", today=WORLD_ON).run()
    items = _items(w)
    audit(w.store.conn, WORLD_ON)
    print("RESULT WA2", rev, wkind, items, _lines(w))
    w.store.close()
