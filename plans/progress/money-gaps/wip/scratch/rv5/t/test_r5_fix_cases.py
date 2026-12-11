"""Scratch tests (fifth review only, never committed): two parts of the takeback rule that still read a payment its
company's reversal took by claim number as another payer's (takebacks-2). Each asserts the reading of the same money
taken back by the payer itself, which is detection's. They fail at 56fdb7c and pass with the sketch in
rv5/trees/fixAF (rv5/fix_sketch_takebacks2_r5.diff). Invented data only."""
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
    return sorted((r["signal"], r["work_state"]) for r in w.rows("status = 'open' AND COALESCE(stale, 0) = 0")
                  if r["patient_control_number"].startswith(WORLD_BILL))


def _lines(w):
    return sorted((lst, g["category"], g["cents"]) for lst in sc.AUDIT_LISTS for g in gaps(w.store.conn, None, lst)
                  if g["key"].startswith(WORLD_BILL))


# ---- TB9: the service recoded in the reversing remittance (Wausau's reversal naming UMR's claim number, 14301 paid
# again as 14021 beside it) is paid again, as when UMR reverses it itself
@pytest.mark.parametrize("rev", ["wausau_by_number", "umr_itself"])
def test_remit_a_recode_beside_a_reversal_by_claim_number_pays_the_service_again(kind, rev):
    c = kind.conn
    who = WAUSAU if rev == "wausau_by_number" else UMR
    claim_number(c, remit(c, PAID_ON, "ZZ00T0953C001", [line(c, "14301")], **UMR)[0], "PC300B")
    r = remit(c, TAKEN_ON, "ZZ00T0953C001", [back(c, "14301")], status="22", **who)[0]
    claim_number(c, r, "PC300B")
    add_claim(c, tk_of(c, r), "ZZ00T0953C001", [line(c, "14021")], **who)
    kind.reopen()
    audit(kind.conn, ON)
    assert takeback_rows(kind.conn) == []          # at 56fdb7c, by Wausau: a $90 gap


@pytest.mark.parametrize("wkind", ["file", "compact"])
@pytest.mark.parametrize("rev", ["wausau_by_number", "umr_itself"])
def test_world_a_recode_beside_a_reversal_by_claim_number_pays_the_service_again(tmp_path, wkind, rev):
    """Detection: TAKEBACK done (takeback_netted: part of a correction, 99214 paid again as 99213). The audit at 56fdb7c,
    by Wausau: a $117.60 gap."""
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
    assert (items, _lines(w)) == ([("TAKEBACK", "done")], [])
    w.store.close()


# ---- the price: a repayment its company's reversal took again by claim number is no payment again, as when UMR takes
# it back itself ("nothing of that payer stands, and its own payments say the price")
@pytest.mark.parametrize("rev,want", [
    ("wausau_by_number", 9000),          # at 56fdb7c: $60, UMR's usual for 99213 read as the price
    ("umr_itself", 9000),
    ("wausau_repaid_stands", None),      # the repayment not taken again: paid again, nothing owed
])
def test_remit_a_repayment_taken_again_by_claim_number_sets_no_price(kind, rev, want):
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
    assert takeback_rows(kind.conn) == ([] if want is None else [("gap", "ZZ00T0951|2026-03-02|99213", want, None)])


@pytest.mark.parametrize("wkind", ["file", "compact"])
@pytest.mark.parametrize("rev", ["wausau_by_number", "umr_itself"])
def test_world_a_repayment_taken_again_by_claim_number_sets_no_price(tmp_path, wkind, rev):
    """UMR's usual for 99214 is $80. Detection: two TAKEBACK items in Work now ($117.60 each). The audit at 56fdb7c, by
    Wausau: $80 listed (UMR's usual read as the price); by UMR itself: $117.60."""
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
    assert (items, _lines(w)) == ([("TAKEBACK", "work_now"), ("TAKEBACK", "work_now")],
                                  [("listed", "taken_back_in_window", 11760)])
    w.store.close()
