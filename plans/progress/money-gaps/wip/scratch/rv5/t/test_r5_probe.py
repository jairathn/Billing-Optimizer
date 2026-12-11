"""Scratch probes (fifth review only, never committed): the takebacks-2 answers and TB14 at 56fdb7c. Invented data only."""
from __future__ import annotations

import pytest

from remitwatch import selfcheck as sc
from remitwatch.detect import Detector
from tests.review3.r3helpers import WHO, clm, sv, visit_paid, visit_reversed
from tests.test_audit_money_rules import _env, audit, gaps, kind, tk_of, usual  # noqa: F401
from tests.test_audit_more_takebacks import (ON, PAID_ON, TAKEN_ON, TESTCARE, WORLD_BILL, WORLD_ON, World, _answer_as,
                                             _both_read, add_claim, back, claim_number, line, remit, takeback_rows)
from tests.test_features import clean_visits

UMR = dict(payer="UNITED MEDICAL RESOURCES", payer_id="UMR01")
WAUSAU = dict(payer="WAUSAU", payer_id="WAUS1")


def _items(w):
    return sorted((r["signal"], r["work_state"], r.get("payer_group"), r.get("shortfall_cents"))
                  for r in w.rows("status = 'open' AND COALESCE(stale, 0) = 0") if r["patient_control_number"].startswith(WORLD_BILL))


def _lines(w):
    return sorted((lst, g["key"], g["category"], g["cents"], g.get("payer_group"), g.get("deadline")) for lst in sc.AUDIT_LISTS
                  for g in gaps(w.store.conn, None, lst) if g["key"].startswith(WORLD_BILL))


# ---- A: the price of a service whose repayment the company's reversal took again by claim number (`stands`)
@pytest.mark.parametrize("rev", ["wausau_by_number", "umr_itself"])
def test_remit_price_after_a_repayment_taken_again_by_claim_number(kind, rev):
    """UMR (its usual $60 for 99213) paid $90 on Mar 10 (PC300B); the reversal of Apr 1 took it; UMR paid again $90 on
    Apr 20 (PC300C); the reversal of May 1 took that. By Wausau naming each claim number, or by UMR itself."""
    c = kind.conn
    usual(c, payer=UMR["payer"], payer_id=UMR["payer_id"], paid=60)
    who = WAUSAU if rev == "wausau_by_number" else UMR
    claim_number(c, remit(c, PAID_ON, "ZZ00T0951C001", [line(c)], **UMR)[0], "PC300B")
    claim_number(c, remit(c, "2026-04-01", "ZZ00T0951C001", [back(c)], status="22", **who)[0], "PC300B")
    claim_number(c, remit(c, "2026-04-20", "ZZ00T0951C001", [line(c)], **UMR)[0], "PC300C")
    claim_number(c, remit(c, TAKEN_ON, "ZZ00T0951C001", [back(c)], status="22", **who)[0], "PC300C")
    kind.reopen()
    audit(kind.conn, ON)
    got = takeback_rows(kind.conn)
    print("RESULT A", rev, kind.kind if hasattr(kind, "kind") else "", got)


@pytest.mark.parametrize("wkind", ["file", "compact"])
@pytest.mark.parametrize("rev", ["wausau_by_number", "umr_itself"])
def test_world_price_after_a_repayment_taken_again_by_claim_number(tmp_path, wkind, rev):
    w = World(tmp_path, wkind)
    pcn = f"{WORLD_BILL}C024"
    who = WAUSAU if rev == "wausau_by_number" else UMR
    # UMR's usual for 99214 is $80 (25 clean visits), below the $117.60 it paid this visit
    w.remit(clean_visits(1, 25, "99214", "223.65", "80.00"), "20260301", **UMR)
    w.remit([visit_paid(pcn, payer_ctl="PC300B")], "20260420", **UMR)
    w.remit([visit_reversed(pcn, payer_ctl="PC300B")], "20260501", **who)
    w.remit([visit_paid(pcn, payer_ctl="PC300C")], "20260520", **UMR)
    w.remit([visit_reversed(pcn, payer_ctl="PC300C")], "20260610", **who)
    Detector(w.store, run_id="r1", today=WORLD_ON).run()
    items = _items(w)
    audit(w.store.conn, WORLD_ON)
    print("RESULT WA", rev, wkind, items, _lines(w))
    w.store.close()


# ---- B: UMR recodes the service after Wausau's reversal by claim number (TB9's recode reads the taker alone)
@pytest.mark.parametrize("wkind", ["file", "compact"])
@pytest.mark.parametrize("who_recodes", ["umr", "wausau", "umr_reversed_itself"])
def test_world_recode_after_a_reversal_by_claim_number(tmp_path, wkind, who_recodes):
    w = World(tmp_path, wkind)
    pcn = f"{WORLD_BILL}C024"
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60") + clean_visits(40, 25, "99213", "150.00", "80.00"), "20260301", **UMR)
    w.remit([visit_paid(pcn, payer_ctl="PC300B")], "20260520", **UMR)
    w.remit([visit_reversed(pcn, payer_ctl="PC300B")], "20260610", **(UMR if who_recodes == "umr_reversed_itself" else WAUSAU))
    again = visit_paid(pcn, paid="80.00", code="99213", charge="223.65", payer_ctl="PC300C")
    w.remit([again], "20260620", **(WAUSAU if who_recodes == "wausau" else UMR))
    Detector(w.store, run_id="r1", today=WORLD_ON).run()
    items = _items(w)
    audit(w.store.conn, WORLD_ON)
    print("RESULT B", who_recodes, wkind, items, _lines(w))
    w.store.close()


@pytest.mark.parametrize("who_recodes", ["umr", "umr_reversed_itself"])
def test_remit_recode_after_a_reversal_by_claim_number(kind, who_recodes):
    c = kind.conn
    rev = UMR if who_recodes == "umr_reversed_itself" else WAUSAU
    claim_number(c, remit(c, PAID_ON, "ZZ00T0952C001", [line(c, "14301")], **UMR)[0], "PC300B")
    tk = tk_of(c, remit(c, TAKEN_ON, "ZZ00T0952C001", [back(c, "14301")], status="22", **rev)[0])
    claim_number(c, remit(c, "2026-05-20", "ZZ00T0952C001", [line(c, "14021")], **UMR)[0], "PC300C")
    kind.reopen()
    audit(kind.conn, ON)
    print("RESULT RB", who_recodes, takeback_rows(kind.conn))


# ---- C: the builder's residual: another payer answers as the first payer onto the deductible after the newest takeback
@pytest.mark.parametrize("wkind", ["file"])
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
    items = _items(w)
    audit(w.store.conn, WORLD_ON)
    print("RESULT C", st, wkind, items, _lines(w))
    w.store.close()


# ---- D: two by-number takebacks with the second payer's later answer: UMR's answer before the newest takeback
@pytest.mark.parametrize("wkind", ["file", "compact"])
@pytest.mark.parametrize("case", ["umr_ded_between", "umr_repaid_then_wausau_again_ded"])
def test_world_umr_answers_between_two_company_reversals(tmp_path, wkind, case):
    w = World(tmp_path, wkind)
    pcn = f"{WORLD_BILL}C024"
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60"), "20260301", **UMR)
    w.remit([visit_paid(pcn, payer_ctl="PC300B")], "20260420", **UMR)
    w.remit([visit_reversed(pcn, payer_ctl="PC300B")], "20260501", **WAUSAU)
    if case == "umr_ded_between":
        ded = sv("99214", "223.65", "0.00", 1, "CAS*PR*1*117.60~CAS*CO*45*106.05~")
        w.remit([_answer_as(pcn, "1", "223.65", "0.00", ded, "12", ctl="PC300C", patient="117.60")], "20260520", **UMR)
    else:
        w.remit([visit_paid(pcn, payer_ctl="PC300C")], "20260520", **UMR)
        w.remit([visit_reversed(pcn, payer_ctl="PC300C")], "20260610", **WAUSAU)
        ded = sv("99214", "223.65", "0.00", 1, "CAS*PR*1*117.60~CAS*CO*45*106.05~")
        w.remit([_answer_as(pcn, "1", "223.65", "0.00", ded, "12", ctl="PC300D", patient="117.60")], "20260620", **UMR)
    Detector(w.store, run_id="r1", today=WORLD_ON).run()
    items = _items(w)
    audit(w.store.conn, WORLD_ON)
    print("RESULT D", case, wkind, items, _lines(w))
    w.store.close()


# ---- E: TB14 by amount: the World test's items, and equal amounts
@pytest.mark.parametrize("wkind", ["file", "compact"])
@pytest.mark.parametrize("repaid", [("50.00", "40.00"), ("40.00",), ("50.00",), (), ("40.00", "40.00")])
def test_world_two_services_of_one_charge(tmp_path, wkind, repaid):
    from tests.test_audit_more_takebacks import _svc_line
    w = World(tmp_path, wkind)
    bill = f"{WORLD_BILL}C017"
    w.remit(clean_visits(1, 25, "11102", "150.00", "90.00") + clean_visits(30, 25, "11103", "100.00", "50.00")
            + clean_visits(60, 25, "11104", "100.00", "40.00"), "20260301", **TESTCARE)
    paid = (_svc_line("11102", "150.00", "90.00") + _svc_line("11102", "100.00", "50.00", "11103")
            + _svc_line("11102", "100.00", "40.00", "11104"))
    w.remit([_answer_as(bill, "1", "350.00", "180.00", paid, "12")], "20260520", **TESTCARE)
    taken = _svc_line("11102", "-100.00", "-50.00") + _svc_line("11102", "-100.00", "-40.00")
    w.remit([_answer_as(bill, "22", "-200.00", "-90.00", taken, "12")], "20260610", **TESTCARE)
    if repaid:
        again = "".join(_svc_line("11102", "100.00", x) for x in repaid)
        total = f"{sum(float(x) for x in repaid):.2f}"
        w.remit([_answer_as(bill, "1", f"{100 * len(repaid):.2f}", total, again, "12", ctl="PC2")], "20260620", **TESTCARE)
    Detector(w.store, run_id="r1", today=WORLD_ON).run()
    items = _items(w)
    audit(w.store.conn, WORLD_ON)
    print("RESULT E", repaid, wkind, items, _lines(w))
    w.store.close()
