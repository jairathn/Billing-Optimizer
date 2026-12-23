"""Review B of main at 1d958e5, finding B-1: a recoupment that takes one service's payment in full and another's only in part
(a "claim taken in part") left the service taken in full on no item and in no count, unless the recoupment was a WO of
$500 or more (the only kind listed on its own). The owner's decision 9 (no dollar floor) and the rule HANDOFF records
for it: list such a service whatever the amount, not every small recoupment (most are recoveries of double payments).

Every name, member number, claim id, payer claim number, trace, payer id and amount here is invented. Each test runs on
both kinds of store: the server's file and the serverless image held in memory (compact)."""
from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch.detect import REVERSALS_NOT_ON_FILE_META  # noqa: E402
from tests.review3.r3helpers import clm, sv, visit_paid  # noqa: E402
from tests.test_features import clean_visits  # noqa: E402
from tests.test_fx_ledger import BILL, KY, OTHER, World, brief  # noqa: E402


@pytest.fixture(params=["file", "compact"])
def kind(request):
    return request.param


def _two_line_claim(pcn: str, dos: str = "20260401", payer_ctl: str = "PC300") -> str:
    """One claim paying two services: 99214 $117.60 and 17110 $91.31."""
    lines = (sv("99214", "223.65", "117.60", 1, "CAS*CO*45*106.05~", dos, allowed="117.60")
             + sv("17110", "177.56", "91.31", 1, "CAS*CO*45*86.25~", dos, allowed="91.31"))
    return clm(pcn, "1", "401.21", "208.91", lines, payer_ctl=payer_ctl, dos=dos)


def _mohs_claim(pcn: str, dos: str = "20260401", payer_ctl: str = "PC300") -> str:
    """One claim paying two services: 17311 $600.00 and 17312 $300.00."""
    lines = (sv("17311", "1200.00", "600.00", 1, "CAS*CO*45*600.00~", dos, allowed="600.00")
             + sv("17312", "700.00", "300.00", 1, "CAS*CO*45*400.00~", dos, allowed="300.00"))
    return clm(pcn, "1", "1900.00", "900.00", lines, payer_ctl=payer_ctl, dos=dos)


def _not_on_file(w: World) -> int:
    m = w.meta(REVERSALS_NOT_ON_FILE_META) or {}
    return (m.get("cents") or 0) + (m.get("older_cents") or 0)


def _withheld_listed(w: World) -> int:
    """Every dollar of a takeback on an item: TAKEBACK items (line or the recoupment's own listing), and what a denial carries."""
    tb = sum(r["shortfall_cents"] or 0 for r in w.rows("signal='TAKEBACK'"))
    carried = 0
    for r in w.rows("signal <> 'TAKEBACK'"):
        ev = json.loads(r["evidence"]) if r.get("evidence") else {}
        carried += int((ev.get("taken_back") or {}).get("cents") or 0)
    return tb + carried


def _world_with_claim(tmp_path, kind, **payer):
    w = World(tmp_path, kind)
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60"), "20260301", **payer)
    w.remit(clean_visits(40, 25, "17110", "177.56", "91.31"), "20260301", **payer)
    w.remit([_two_line_claim(f"{BILL}C017")], "20260415", **payer)
    return w


# ------------------------------------------------------------------------------------------------ the reviewer's tests
@pytest.mark.parametrize("cents", ["117.61", "150.00"])
def test_b1_a_small_recoupment_taking_one_service_in_full_and_another_in_part_is_on_no_item(tmp_path, kind, cents):
    """(reviewer) $117.61 or $150.00 withheld (PLB WO naming C017) takes the 99214's $117.60 in full and part of the 17110:
    the 99214, unpaid now, must be on an item or in a count."""
    w = _world_with_claim(tmp_path, kind)
    w.remit([visit_paid("CB0000900C017", who=OTHER, payer_ctl="PC900")], "20260803", plb=f"PLB*1777777772*20261231*WO:{BILL}C017*{cents}~")
    det = w.run("r1", today="2026-09-20")
    took = sorted((t[0]["procedure_code"], t[2]) for t in det.plb_took)
    standing = {l["procedure_code"]: det.standing.get(l["line_key"], 0) for l in det.lines if l["patient_control_number"] == f"{BILL}C017"}
    print("took", took, "standing", standing, "listed", _withheld_listed(w), "not on file", _not_on_file(w))
    print(brief(w.rows(f"patient_control_number LIKE '{BILL}%'")))
    assert standing.get("99214", 0) == 0, "the ledger took the 99214 payment in full"
    assert _withheld_listed(w) + _not_on_file(w) >= 11760, (
        f"${float(cents):.2f} withheld took the 99214 payment ($117.60) in full: no item and no Data-tab count holds it")
    w.store.close()


def test_b1_control_the_same_recoupment_of_exactly_one_payment_is_listed(tmp_path, kind):
    """(reviewer's control) Withholding exactly the 99214 payment lists it ($117.60)."""
    w = _world_with_claim(tmp_path, kind)
    w.remit([visit_paid("CB0000900C017", who=OTHER, payer_ctl="PC900")], "20260803", plb=f"PLB*1777777772*20261231*WO:{BILL}C017*117.60~")
    w.run("r1", today="2026-09-20")
    assert _withheld_listed(w) == 11760
    w.store.close()


def test_b1_a_large_j1_withholding_taking_one_service_in_full_and_another_in_part_is_on_no_item(tmp_path, kind):
    """(reviewer) Medicare's J1 of $150.00 naming the claim, on a later remittance that does not carry the claim: it takes the
    99214 payment in full and the 17110 in part. Only a WO is ever listed on its own."""
    w = _world_with_claim(tmp_path, kind, **KY)
    w.remit([visit_paid("CB0000900C017", who=OTHER, payer_ctl="PC900")], "20260803", plb=f"PLB*1777777772*20261231*J1:{BILL}C017*150.00~", **KY)
    det = w.run("r1", today="2026-09-20")
    took = sorted((t[0]["procedure_code"], t[2]) for t in det.plb_took)
    print("took", took, "listed", _withheld_listed(w), "not on file", _not_on_file(w))
    assert ("99214", 11760) in took
    assert _withheld_listed(w) + _not_on_file(w) >= 11760, "the J1 took the 99214 payment in full: no item and no count holds it"
    w.store.close()


@pytest.mark.parametrize("reason", ["J1", "FB"])
def test_b1_a_recoupment_of_700_by_j1_or_fb_taking_one_service_in_full_is_on_no_item(tmp_path, kind, reason):
    """(reviewer) A $700.00 J1 or FB naming the claim takes the 17311 payment ($600.00) in full and $100.00 of the 17312: the
    17311 service, unpaid now, must be on an item at any size."""
    w = World(tmp_path, kind)
    w.remit([_mohs_claim(f"{BILL}C017")], "20260415", **KY)
    w.remit([visit_paid("CB0000900C017", who=OTHER, payer_ctl="PC900")], "20260803",
            plb=f"PLB*1777777772*20261231*{reason}:{BILL}C017*700.00~", **KY)
    det = w.run("r1", today="2026-09-20")
    took = sorted((t[0]["procedure_code"], t[2]) for t in det.plb_took)
    print(reason, "took", took, "listed", _withheld_listed(w), "not on file", _not_on_file(w))
    assert ("17311", 60000) in took
    assert _withheld_listed(w) + _not_on_file(w) >= 60000, f"the {reason} took the 17311 payment ($600.00) in full: no item holds it"
    w.store.close()


def test_b1_control_a_700_wo_taking_one_service_in_full_is_listed_on_its_own(tmp_path, kind):
    """(reviewer's control) The same $700.00 as a WO is listed on its own (a WO of $500 or more), so the money is on an item,
    once: the 17311 gets no TAKEBACK line item beside the recoupment's own listing."""
    w = World(tmp_path, kind)
    w.remit([_mohs_claim(f"{BILL}C017")], "20260415", **KY)
    w.remit([visit_paid("CB0000900C017", who=OTHER, payer_ctl="PC900")], "20260803",
            plb=f"PLB*1777777772*20261231*WO:{BILL}C017*700.00~", **KY)
    w.run("r1", today="2026-09-20")
    assert _withheld_listed(w) == 70000
    assert not [r for r in w.rows("signal='TAKEBACK'") if r["line_key"]], "the recoupment's own listing carries the claim"
    w.store.close()


# ------------------------------------------------------------------------------------------------ this fix's own edges
@pytest.mark.parametrize("reason", ["WO", "J1", "FB"])
def test_b1_the_service_taken_in_full_is_its_own_takeback_item_at_its_payment(tmp_path, kind, reason):
    """$150.00 withheld naming C017 (a WO under $500, or a J1 or FB of any size) takes the 99214's $117.60 in full and
    $32.40 of the 17110: the 99214 is one TAKEBACK item of its own line, at $117.60, to work now. The 17110 is one too, at the
    $32.40 it is short: until the owner's decision of 23 Dec 2026 a part taken of a payment was only counted."""
    w = _world_with_claim(tmp_path, kind, **KY)
    w.remit([visit_paid("CB0000900C017", who=OTHER, payer_ctl="PC900")], "20260803",
            plb=f"PLB*1777777772*20261231*{reason}:{BILL}C017*150.00~", **KY)
    w.run("r1", today="2026-09-20")
    tb = [r for r in w.rows("signal='TAKEBACK' AND COALESCE(stale, 0) = 0")]
    print(reason, brief(tb), [(r["work_state"], r["state_basis"]) for r in tb])
    tb = sorted(tb, key=lambda r: r["procedure_code"], reverse=True)
    assert [(r["procedure_code"], r["shortfall_cents"], r["work_state"]) for r in tb] == [("99214", 11760, "work_now"), ("17110", 3240, "work_now")]
    assert all(r["line_key"] for r in tb), "line items, not the recoupment's own listing"
    assert [json.loads(r["evidence"])["taken_back"]["cents"] for r in tb] == [11760, 3240]
    assert [json.loads(r["evidence"]).get("taken_part", False) for r in tb] == [False, True]
    marks = dict(w.store.conn.execute("SELECT line_key, listed FROM ledger_taken").fetchall())
    assert [marks.get(r["line_key"]) for r in tb] == [1, 1], f"each takeback is marked as on an item of its own: {marks}"
    w.store.close()


def _taken_in_part(w: World) -> dict:
    from remitwatch.detect import TAKEN_IN_PART_META
    return w.meta(TAKEN_IN_PART_META) or {}


@pytest.mark.parametrize("reason", ["WO", "J1", "FB"])
def test_b1_what_a_recoupment_with_no_listing_took_of_a_payment_it_left_standing_is_an_item(tmp_path, kind, reason):
    """The rest of B-1's gap: what the same $150.00 took of the 17110 ($32.40, the payment left standing at $58.91 of the
    $91.31 the payer usually allows). It was a count on the Data tab while the owner had not said whether such a cut is work.
    The owner did (23 Dec 2026: list it), so it is an item, the Data tab counts nothing of it, and every dollar withheld is
    still on an item or in a count (the owner's rule 1)."""
    from remitwatch.insights import data_health
    w = _world_with_claim(tmp_path, kind, **KY)
    w.remit([visit_paid("CB0000900C017", who=OTHER, payer_ctl="PC900")], "20260803",
            plb=f"PLB*1777777772*20261231*{reason}:{BILL}C017*150.00~", **KY)
    w.run("r1", today="2026-09-20")
    got = _taken_in_part(w)
    print(reason, got, _withheld_listed(w))
    assert got.get("cents", 0) == 0, got
    assert _withheld_listed(w) == 15000, "every dollar withheld is on an item"
    assert "taken_in_part" not in {h["key"] for h in data_health(w.store.conn, "2026-08-03", "2026-09-20")}
    w.store.close()


def test_b1_a_repricing_a_listing_of_its_own_carries_is_not_counted_again(tmp_path, kind):
    """The control: a WO of $500 or more naming a claim taken in part is listed on its own at the claim's whole net: what it
    took of the payment it left standing is on that item, so the Data tab counts nothing."""
    from remitwatch.insights import data_health
    w = World(tmp_path, kind)
    w.remit([_mohs_claim(f"{BILL}C017")], "20260415", **KY)
    w.remit([visit_paid("CB0000900C017", who=OTHER, payer_ctl="PC900")], "20260803",
            plb=f"PLB*1777777772*20261231*WO:{BILL}C017*700.00~", **KY)
    w.run("r1", today="2026-09-20")
    assert _taken_in_part(w).get("cents", 0) == 0, _taken_in_part(w)
    assert "taken_in_part" not in {h["key"] for h in data_health(w.store.conn, "2026-08-03", "2026-09-20")}
    w.store.close()


def test_b1_a_j1_of_700_is_on_items_and_counts_to_the_cent(tmp_path, kind):
    """A $700.00 J1 that takes the 17311 ($600.00) in full and $100.00 of the 17312: $600.00 on the 17311's TAKEBACK item and
    $100.00 counted on the Data tab, $700.00 in all: nothing on file says what the payer usually allows for a 17312, so what is
    left of its payment cannot be called short (the reason is counted with it since 23 Dec 2026)."""
    w = World(tmp_path, kind)
    w.remit([_mohs_claim(f"{BILL}C017")], "20260415", **KY)
    w.remit([visit_paid("CB0000900C017", who=OTHER, payer_ctl="PC900")], "20260803",
            plb=f"PLB*1777777772*20261231*J1:{BILL}C017*700.00~", **KY)
    w.run("r1", today="2026-09-20")
    tb = [(r["procedure_code"], r["shortfall_cents"]) for r in w.rows("signal='TAKEBACK'")]
    assert tb == [("17311", 60000)], tb
    assert _taken_in_part(w) == {"claims": 1, "payments": 1, "cents": 10000, "why": {"no_price": [1, 10000]}}, _taken_in_part(w)
    w.store.close()


def test_b1_a_double_payment_recovered_from_a_claim_taken_in_part_is_not_listed(tmp_path, kind):
    """Not every small recoupment is listed: the 99214 was paid twice (on C017 and on C024), and $117.61 withheld naming C017
    takes C017's 99214 payment in full and a cent of its 17110. The 99214 is still paid by C024's payment (a recovery of a
    double payment): no TAKEBACK."""
    w = _world_with_claim(tmp_path, kind)
    w.remit([visit_paid(f"{BILL}C024", payer_ctl="PC300B")], "20260520")
    w.remit([visit_paid("CB0000900C017", who=OTHER, payer_ctl="PC900")], "20260803", plb=f"PLB*1777777772*20261231*WO:{BILL}C017*117.61~")
    det = w.run("r1", today="2026-09-20")
    took = sorted((t[0]["patient_control_number"], t[0]["procedure_code"], t[2]) for t in det.plb_took)
    print("took", took, brief(w.rows("signal='TAKEBACK'")))
    assert (f"{BILL}C017", "99214", 11760) in took
    assert not w.rows("signal='TAKEBACK'"), "the service is still paid by the other claim's payment"
    w.store.close()
