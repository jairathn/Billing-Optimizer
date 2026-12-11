"""Scratch probes (sixth round of takebacks-2, never committed): what detection and the audit read. Invented data only."""
from __future__ import annotations

import pytest

from remitwatch import selfcheck as sc
from remitwatch.detect import Detector
from tests.review3.r3helpers import clm, sv, visit_paid, visit_reversed
from tests.test_audit_money_rules import _env, audit, gaps, kind, tk_of, usual  # noqa: F401
from tests.test_audit_more_takebacks import (ON, PAID_ON, TAKEN_ON, TESTCARE, WORLD_BILL, WORLD_ON, World, add_claim, back,
                                             claim_number, line, remit, takeback_rows)
from tests.test_features import clean_visits

UMR = dict(payer="UNITED MEDICAL RESOURCES", payer_id="UMR01")
WAUSAU = dict(payer="WAUSAU", payer_id="WAUS1")


def _items(w):
    return sorted((r["signal"], r["procedure_code"], r["work_state"], r.get("shortfall_cents"))
                  for r in w.rows("status = 'open' AND COALESCE(stale, 0) = 0") if r["patient_control_number"].startswith(WORLD_BILL))


def _lines(w):
    return sorted((lst, g["key"], g["category"], g["cents"], g.get("deadline")) for lst in sc.AUDIT_LISTS
                  for g in gaps(w.store.conn, None, lst) if g["key"].startswith(WORLD_BILL))


def two(code1, code2, sign=1, ctl="PC300B", status="1"):
    s = "-" if sign < 0 else ""
    u = -1 if sign < 0 else 1
    a = "" if sign < 0 else "x"
    l1 = sv(code1, f"{s}150.00", f"{s}90.00", u, f"CAS*CO*45*{s}60.00~", allowed=("90.00" if a else None))
    l2 = sv(code2, f"{s}223.65", f"{s}117.60", u, f"CAS*CO*45*{s}106.05~", allowed=("117.60" if a else None))
    return clm(f"{WORLD_BILL}C024", status, f"{s}373.65", f"{s}207.60", l1 + l2, payer_ctl=ctl)


# P1: UMR answers the whole claim again after Wausau's reversal by claim number, 11102 as 11104 beside the visit
@pytest.mark.parametrize("wkind", ["file", "compact"])
@pytest.mark.parametrize("who_again", ["umr", "umr_reversed_itself", "nobody"])
def test_p1_world_whole_again(tmp_path, wkind, who_again):
    w = World(tmp_path, wkind)
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60") + clean_visits(40, 25, "11102", "150.00", "90.00")
            + clean_visits(70, 25, "11104", "150.00", "90.00"), "20260301", **UMR)
    w.remit([two("11102", "99214")], "20260520", **UMR)
    w.remit([two("11102", "99214", -1, status="22")], "20260610", **(UMR if who_again == "umr_reversed_itself" else WAUSAU))
    if who_again != "nobody":
        w.remit([two("11104", "99214", ctl="PC300C")], "20260620", **UMR)
    Detector(w.store, run_id="r1", today=WORLD_ON).run()
    items = _items(w)
    audit(w.store.conn, WORLD_ON)
    print("RESULT P1", who_again, wkind, items, _lines(w))
    w.store.close()


# P2: Wausau's reversal naming UMR's claim number with the recode beside it, then Testcare's payment and takeback (newest)
@pytest.mark.parametrize("wkind", ["file", "compact"])
@pytest.mark.parametrize("rev", ["wausau", "umr"])
def test_p2_world_recode_then_another_payers_newest_takeback(tmp_path, wkind, rev):
    w = World(tmp_path, wkind)
    pcn = f"{WORLD_BILL}C024"
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60") + clean_visits(40, 25, "99213", "223.65", "80.00"), "20260301", **UMR)
    w.remit([visit_paid(pcn, payer_ctl="PC300B")], "20260420", **UMR)
    w.remit([visit_reversed(pcn, payer_ctl="PC300B"),
             visit_paid(pcn, paid="80.00", code="99213", charge="223.65", payer_ctl="PC300C")], "20260501",
            **(WAUSAU if rev == "wausau" else UMR))
    w.remit([visit_paid(pcn, payer_ctl="TC9")], "20260505", **TESTCARE)
    w.remit([visit_reversed(pcn, payer_ctl="TC9")], "20260610", **TESTCARE)
    Detector(w.store, run_id="r1", today=WORLD_ON).run()
    items = _items(w)
    audit(w.store.conn, WORLD_ON)
    print("RESULT P2", rev, wkind, items, _lines(w))
    w.store.close()


def one(code, sign=1, ctl="TC9", status="1"):
    s = "-" if sign < 0 else ""
    u = -1 if sign < 0 else 1
    return clm(f"{WORLD_BILL}C024", status, f"{s}150.00", f"{s}90.00",
               sv(code, f"{s}150.00", f"{s}90.00", u, f"CAS*CO*45*{s}60.00~", allowed=None if sign < 0 else "90.00"), payer_ctl=ctl)


# P3: UMR recodes the whole claim after Wausau's reversal by claim number; Testcare then pays 11102 and takes it back (newest)
@pytest.mark.parametrize("wkind", ["file", "compact"])
@pytest.mark.parametrize("rev", ["wausau", "umr"])
def test_p3_world_recode_then_another_payers_newest_takeback(tmp_path, wkind, rev):
    w = World(tmp_path, wkind)
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60") + clean_visits(40, 25, "11102", "150.00", "90.00")
            + clean_visits(70, 25, "11104", "150.00", "90.00"), "20260301", **UMR)
    w.remit([two("11102", "99214")], "20260420", **UMR)
    w.remit([two("11102", "99214", -1, status="22")], "20260501", **(WAUSAU if rev == "wausau" else UMR))
    w.remit([two("11104", "99214", ctl="PC300C")], "20260503", **UMR)
    w.remit([one("11102")], "20260505", **TESTCARE)
    w.remit([one("11102", -1, status="22")], "20260610", **TESTCARE)
    Detector(w.store, run_id="r1", today=WORLD_ON).run()
    items = _items(w)
    audit(w.store.conn, WORLD_ON)
    print("RESULT P3", rev, wkind, items, _lines(w))
    w.store.close()


# P4: remit form, the same edge on the three stores
@pytest.mark.parametrize("rev", ["wausau", "umr"])
def test_p4_remit_recode_then_another_payers_newest_takeback(kind, rev):
    c = kind.conn
    who = WAUSAU if rev == "wausau" else UMR
    claim_number(c, remit(c, PAID_ON, "ZZ00T0954C001", [line(c, "11102"), line(c, "99213")], **UMR)[0], "PC300B")
    claim_number(c, remit(c, "2026-04-01", "ZZ00T0954C001", [back(c, "11102"), back(c, "99213")], status="22", **who)[0], "PC300B")
    remit(c, "2026-04-03", "ZZ00T0954C001", [line(c, "11104"), line(c, "99213")], **UMR)
    remit(c, "2026-04-05", "ZZ00T0954C001", [line(c, "11102")], **TESTCARE)
    remit(c, TAKEN_ON, "ZZ00T0954C001", [back(c, "11102")], status="22", **TESTCARE)
    kind.reopen()
    audit(kind.conn, ON)
    print("RESULT P4", rev, takeback_rows(kind.conn))


# P5: the price: UMR's repayment taken again by Wausau's reversal naming its claim number (World)
@pytest.mark.parametrize("wkind", ["file", "compact"])
@pytest.mark.parametrize("case", ["taken_again", "taken_again_by_umr", "taken_again_another_number", "repaid_stands"])
def test_p5_world_price(tmp_path, wkind, case):
    w = World(tmp_path, wkind)
    pcn = f"{WORLD_BILL}C024"
    rev = UMR if case.endswith("_by_umr") else WAUSAU
    w.remit(clean_visits(1, 25, "99214", "223.65", "80.00"), "20260301", **UMR)
    w.remit([visit_paid(pcn, payer_ctl="PC300B")], "20260420", **UMR)
    w.remit([visit_reversed(pcn, payer_ctl="PC300B")], "20260501", **rev)
    w.remit([visit_paid(pcn, payer_ctl="PC300C")], "20260520", **UMR)
    if case != "repaid_stands":
        w.remit([visit_reversed(pcn, payer_ctl="PC300X" if case.endswith("number") else "PC300C")], "20260610", **rev)
    Detector(w.store, run_id="r1", today=WORLD_ON).run()
    items = _items(w)
    audit(w.store.conn, WORLD_ON)
    print("RESULT P5", case, wkind, items, _lines(w))
    w.store.close()


# P6: the recode cases on the unified dates (pay Apr 20, reversal May 1, whole again May 3)
@pytest.mark.parametrize("wkind", ["file", "compact"])
@pytest.mark.parametrize("case", ["beside", "beside_by_umr", "whole_again", "whole_again_by_umr"])
def test_p6_world_recode(tmp_path, wkind, case):
    w = World(tmp_path, wkind)
    pcn = f"{WORLD_BILL}C024"
    rev = UMR if case.endswith("_by_umr") else WAUSAU
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60") + clean_visits(40, 25, "11102", "150.00", "90.00")
            + clean_visits(70, 25, "11104", "150.00", "90.00") + clean_visits(100, 25, "99213", "223.65", "80.00"), "20260301", **UMR)
    if case.startswith("beside"):
        w.remit([visit_paid(pcn, payer_ctl="PC300B")], "20260420", **UMR)
        w.remit([visit_reversed(pcn, payer_ctl="PC300B"),
                 visit_paid(pcn, paid="80.00", code="99213", charge="223.65", payer_ctl="PC300C")], "20260501", **rev)
    else:
        w.remit([two("11102", "99214")], "20260420", **UMR)
        w.remit([two("11102", "99214", -1, status="22")], "20260501", **rev)
        w.remit([two("11104", "99214", ctl="PC300C")], "20260503", **UMR)
    Detector(w.store, run_id="r1", today=WORLD_ON).run()
    items = _items(w)
    audit(w.store.conn, WORLD_ON)
    print("RESULT P6", case, wkind, items, _lines(w))
    w.store.close()
