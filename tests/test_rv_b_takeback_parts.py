"""Review B of main at 1d958e5, finding B-2: the takebacks ignored which part of a service a payment paid (review money-7,
left in F1's calls). A payment of the reading (88305-26) taken back was "covered" by a payment of the technical part
(88305-TC), closed as paid by one, and read as answered again or billed again by one. A TC payment never pays a 26 (T-C1).

Every name, member number, claim id, payer claim number, trace, payer id and amount here is invented. Each test runs on
both kinds of store: the server's file and the serverless image held in memory (compact)."""
from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.review3.r3helpers import clm, sv, visit_paid  # noqa: E402
from tests.test_fx_ledger import BILL, GAP, KY, OTHER, World, brief  # noqa: E402


@pytest.fixture(params=["file", "compact"])
def kind(request):
    return request.param


def _part(pcn: str, mods: str, paid: str, ctl: str, who: str = "ELM*BO****MI*W55500302", status: str = "1", pr: str = "") -> str:
    """One claim billing one part of 88305 ($150.00): paid `paid` (else denied CO-16), with the patient's coinsurance `pr`."""
    if float(paid) > 0:
        co = 150 - float(paid) - (float(pr) if pr else 0)
        cas = f"CAS*CO*45*{co:.2f}~" + (f"CAS*PR*2*{pr}~" if pr else "")
    else:
        cas = "CAS*CO*16*150.00~"
    return clm(pcn, status, "150.00", paid, sv("88305", "150.00", paid, 1, cas, allowed=paid if float(paid) > 0 else None, mods=mods),
               who=who, payer_ctl=ctl)


def _usual_parts(w: World, **payer) -> None:
    """Thirty paid readings, technical parts and whole services, so the payer has a usual rate for each part."""
    w.remit([_part(f"CB{1000 + i:07d}C017", "26", "40.00", f"PCU{i}", who=f"P{i:03d}*PAT****MI*W1{i:07d}") for i in range(30)]
            + [_part(f"CB{2000 + i:07d}C017", "TC", "30.00", f"PCT{i}", who=f"R{i:03d}*PAT****MI*W3{i:07d}") for i in range(30)]
            + [_part(f"CB{3000 + i:07d}C017", "", "70.00", f"PCG{i}", who=f"Q{i:03d}*PAT****MI*W2{i:07d}") for i in range(30)], "20260301",
            **payer)


def _wo(w: World, pcn: str, cents: str, day: str = "20260803", **payer) -> None:
    """A recoupment (PLB WO) naming claim `pcn`, on a check that pays another patient."""
    w.remit([visit_paid("CB0000900C017", who=OTHER, payer_ctl="PC900")], day, plb=f"PLB*1777777772*20261231*WO:{pcn}*{cents}~", **payer)


def _withheld_listed(w: World) -> int:
    tb = sum(r["shortfall_cents"] or 0 for r in w.rows("signal='TAKEBACK' AND COALESCE(stale, 0) = 0"))
    carried = sum(int((json.loads(r["evidence"]).get("taken_back") or {}).get("cents") or 0)
                  for r in w.rows("signal <> 'TAKEBACK' AND COALESCE(stale, 0) = 0") if r.get("evidence"))
    return tb + carried


# ------------------------------------------------------------------------------------------------ the reviewer's tests
def test_b2_a_professional_part_taken_back_is_listed_though_the_technical_part_stands(tmp_path, kind):
    """(reviewer) C017's reading (26) is paid $40.00 and C024's technical part (TC) $30.00 on the same bill; a WO of $40.00
    naming C017 takes the reading's payment back, and nobody pays the reading again: its TAKEBACK is listed."""
    w = World(tmp_path, kind)
    _usual_parts(w)
    w.remit([_part(f"{BILL}C017", "26", "40.00", "PC300A")], "20260415")
    w.remit([_part(f"{BILL}C024", "TC", "30.00", "PC300B")], "20260520")
    _wo(w, f"{BILL}C017", "40.00")
    det = w.run("r1", today="2026-08-20")
    took = sorted((t[0]["procedure_code"], t[0]["modifiers"], t[2]) for t in det.plb_took)
    print("took", took, brief(w.rows(f"patient_control_number LIKE '{BILL}%'")))
    assert took and took[0][2] == 4000
    assert _withheld_listed(w) == 4000, "the reading's $40.00 was taken back and nobody pays it: no TAKEBACK (the TC payment 'covers' it)"
    w.store.close()


def test_b2_a_listed_professional_part_takeback_is_not_closed_by_a_technical_part_payment(tmp_path, kind):
    """(reviewer) The reading's TAKEBACK is listed; the technical part is paid afterwards: the TAKEBACK stays open (the TC
    payment pays nothing of the reading, and is no recovery of it)."""
    w = World(tmp_path, kind)
    _usual_parts(w)
    w.remit([_part(f"{BILL}C017", "26", "40.00", "PC300A")], "20260415")
    _wo(w, f"{BILL}C017", "40.00")
    w.run("r1", today="2026-08-20")
    first = w.rows("signal='TAKEBACK'")
    assert [(r["shortfall_cents"], r["status"]) for r in first] == [(4000, "open")]
    w.remit([_part(f"{BILL}C024", "TC", "30.00", "PC300B")], "20260901")
    w.run("r2", today="2026-09-20")
    after = w.rows("signal='TAKEBACK'")
    print("run 2", [(r["procedure_code"], r["modifiers"], r["shortfall_cents"], r["status"], r["recovered_cents"], r["auto_note"]) for r in after])
    assert after and after[0]["status"] == "open", (
        f"the 26 takeback was closed by the TC payment: {after[0]['auto_note'] if after else None}, "
        f"recovered {after[0]['recovered_cents'] if after else None}")
    w.store.close()


def test_b2_a_professional_part_taken_back_is_listed_though_the_technical_part_was_billed_on_another_bill(tmp_path, kind):
    """(reviewer) The same with the technical part billed on a bill of its own (CB0000301): the 'billed again on another
    claim' skip read the TC's answer as the reading's new answer."""
    w = World(tmp_path, kind)
    _usual_parts(w)
    w.remit([_part(f"{BILL}C017", "26", "40.00", "PC300A")], "20260415")
    w.remit([_part("CB0000301C017", "TC", "30.00", "PC301A")], "20260520")
    _wo(w, f"{BILL}C017", "40.00")
    det = w.run("r1", today="2026-08-20")
    took = sorted((t[0]["procedure_code"], t[0]["modifiers"], t[2]) for t in det.plb_took)
    print("took", took, brief(w.rows("signal='TAKEBACK'")))
    assert took and took[0][2] == 4000
    assert _withheld_listed(w) == 4000, "the reading's $40.00 was taken back; the TC billed on another bill is no answer of it"
    w.store.close()


# ------------------------------------------------------------------------------------------------ controls (pass before and after)
def test_b2_control_a_reading_paid_again_after_its_takeback_closes_it_with_that_payment(tmp_path, kind):
    """The reading's TAKEBACK is listed, then the reading is paid again on C024: closed as paid, $40.00 recovered."""
    w = World(tmp_path, kind)
    _usual_parts(w)
    w.remit([_part(f"{BILL}C017", "26", "40.00", "PC300A")], "20260415")
    _wo(w, f"{BILL}C017", "40.00")
    w.run("r1", today="2026-08-20")
    w.remit([_part(f"{BILL}C024", "26", "40.00", "PC300B")], "20260901")
    w.run("r2", today="2026-09-20")
    after = w.rows("signal='TAKEBACK'")
    print([(r["status"], r["recovered_cents"], r["auto_note"]) for r in after])
    assert [(r["status"], r["recovered_cents"]) for r in after] == [("resolved", 4000)]
    w.store.close()


def test_b2_control_a_whole_service_payment_still_pays_the_reading_taken_back(tmp_path, kind):
    """A payment of the whole service (no modifier) on C024 pays the reading too: the reading's payment taken back from C017
    is a double payment recovered, not listed."""
    w = World(tmp_path, kind)
    _usual_parts(w)
    w.remit([_part(f"{BILL}C017", "26", "40.00", "PC300A")], "20260415")
    w.remit([_part(f"{BILL}C024", "", "70.00", "PC300B")], "20260520")
    _wo(w, f"{BILL}C017", "40.00")
    w.run("r1", today="2026-08-20")
    assert not w.rows("signal='TAKEBACK'"), brief(w.rows("signal='TAKEBACK'"))
    w.store.close()


def test_b2_control_a_whole_service_taken_back_and_billed_again_as_its_two_parts_is_not_listed(tmp_path, kind):
    """The rule's own case for 'billed again': the whole service paid on C017 and taken back, then billed again as its two
    parts on another bill of the same patient: the new claims' answers are the work."""
    w = World(tmp_path, kind)
    _usual_parts(w)
    w.remit([_part(f"{BILL}C017", "", "70.00", "PC300A")], "20260415")
    _wo(w, f"{BILL}C017", "70.00")
    w.remit([_part("CB0000301C017", "26", "40.00", "PC301A"), _part("CB0000302C017", "TC", "0.00", "PC302A")], "20260810")
    w.run("r1", today="2026-08-20")
    assert not w.rows("signal='TAKEBACK'"), brief(w.rows("signal='TAKEBACK'"))
    w.store.close()


# ------------------------------------------------------------------------------------------------ the sibling paths
def test_b2_the_technical_part_answered_again_is_no_new_answer_of_the_reading(tmp_path, kind):
    """`again`: the payer denied the technical part on C024 after the reading's payment (CO-16). That is no new answer of the
    reading: the reading's payment taken back is still its own TAKEBACK."""
    w = World(tmp_path, kind)
    _usual_parts(w)
    w.remit([_part(f"{BILL}C017", "26", "40.00", "PC300A")], "20260415")
    w.remit([_part(f"{BILL}C024", "TC", "0.00", "PC300B")], "20260520")
    _wo(w, f"{BILL}C017", "40.00")
    w.run("r1", today="2026-08-20")
    tb = w.rows("signal='TAKEBACK'")
    print(brief(tb))
    assert [(r["procedure_code"], r["modifiers"], r["shortfall_cents"]) for r in tb] == [("88305", "26", 4000)]
    w.store.close()


def test_b2_the_payers_denial_of_the_technical_part_does_not_carry_the_readings_takeback(tmp_path, kind):
    """`mine`: C017 bills both parts on two lines; the payer pays the reading $40.00 and denies the technical part (CO-16,
    an item). A WO of $40.00 naming C017 takes the reading's payment back: the TC denial is not the payer's answer that
    payment had answered, so it does not carry the takeback, and the reading's TAKEBACK is listed."""
    w = World(tmp_path, kind)
    _usual_parts(w)
    lines = (sv("88305", "150.00", "40.00", 1, "CAS*CO*45*110.00~", allowed="40.00", mods="26")
             + sv("88305", "150.00", "0.00", 1, "CAS*CO*16*150.00~", mods="TC"))
    w.remit([clm(f"{BILL}C017", "1", "300.00", "40.00", lines, payer_ctl="PC300A")], "20260415")
    _wo(w, f"{BILL}C017", "40.00")
    w.run("r1", today="2026-08-20")
    rows = w.rows(f"patient_control_number LIKE '{BILL}%' AND COALESCE(stale, 0) = 0")
    print(brief(rows))
    tc = [r for r in rows if r["signal"] != "TAKEBACK" and r["modifiers"] == "TC"]
    assert tc, "the technical part's denial is an item"
    assert not any(json.loads(r["evidence"] or "{}").get("taken_back") for r in tc), "the TC denial carries the reading's takeback"
    tb = [r for r in rows if r["signal"] == "TAKEBACK"]
    assert [(r["modifiers"], r["shortfall_cents"]) for r in tb] == [("26", 4000)], brief(tb)
    w.store.close()


def _part_reversed(pcn: str, mods: str, paid: str, ctl: str) -> str:
    """The payer's reversal (claim status 22) of a claim that paid one part of 88305 `paid`."""
    co = 150 - float(paid)
    return clm(pcn, "22", "-150.00", f"-{paid}", sv("88305", "-150.00", f"-{paid}", -1, f"CAS*CO*45*-{co:.2f}~", mods=mods), payer_ctl=ctl)


def test_b2_a_reading_paid_again_as_the_whole_service_recovers_what_came_for_it(tmp_path, kind):
    """The closure's recovery counts the reading's own part only: the reading's TAKEBACK is listed; then the payer reverses
    the technical part it had paid on C024 ($50.00) and pays the whole service on C031 ($70.00). The whole service pays the
    reading again: closed, $40.00 recovered. The technical part's reversal is no loss of the reading's (counted with every
    part, the recovery shrank to $20.00)."""
    w = World(tmp_path, kind)
    _usual_parts(w)
    w.remit([_part(f"{BILL}C017", "26", "40.00", "PC300A")], "20260415")
    w.remit([_part(f"{BILL}C024", "TC", "50.00", "PC300B")], "20260520")
    _wo(w, f"{BILL}C017", "40.00")
    w.run("r1", today="2026-08-20")
    assert [(r["modifiers"], r["shortfall_cents"], r["status"]) for r in w.rows("signal='TAKEBACK'")] == [("26", 4000, "open")]
    w.remit([_part_reversed(f"{BILL}C024", "TC", "50.00", "PC300B")], "20260825")
    w.remit([_part(f"{BILL}C031", "", "70.00", "PC300C")], "20260901")
    w.run("r2", today="2026-09-20")
    after = w.rows("signal='TAKEBACK'")
    print([(r["modifiers"], r["status"], r["recovered_cents"], r["auto_note"]) for r in after])
    assert [(r["status"], r["recovered_cents"]) for r in after] == [("resolved", 4000)], [(r["status"], r["recovered_cents"]) for r in after]
    w.store.close()


def test_b2_a_listed_reading_closed_by_a_whole_service_payment_names_that_payment(tmp_path, kind):
    """What closes the reading's TAKEBACK is a payment toward the reading: the technical part is paid on C024 on Sep 1 and
    the whole service on C031 on Sep 10. Closed by C031's payment, $40.00 recovered; never by the technical part's ($30.00)."""
    w = World(tmp_path, kind)
    _usual_parts(w)
    w.remit([_part(f"{BILL}C017", "26", "40.00", "PC300A")], "20260415")
    _wo(w, f"{BILL}C017", "40.00")
    w.run("r1", today="2026-08-20")
    w.remit([_part(f"{BILL}C024", "TC", "30.00", "PC300B")], "20260901")
    w.remit([_part(f"{BILL}C031", "", "70.00", "PC300C")], "20260910")
    w.run("r2", today="2026-09-20")
    after = w.rows("signal='TAKEBACK'")
    print([(r["status"], r["recovered_cents"], r["auto_note"]) for r in after])
    assert [(r["status"], r["recovered_cents"]) for r in after] == [("resolved", 4000)]
    paid = json.loads(after[0]["evidence"])["paid_later"]
    assert paid.get("claim") == f"{BILL}C031" and paid.get("payment_date") == "2026-09-10", paid
    w.store.close()


def test_b2_a_second_payers_small_share_of_the_technical_part_does_not_shrink_the_readings_takeback(tmp_path, kind):
    """The second payer's money check counts its shares of the reading only: the supplement's $8.00 share of the reading is
    taken back, and its $3.00 share of the technical part (on C024) stands. The reading's share is listed whole ($8.00),
    never less the technical part's $3.00."""
    w = World(tmp_path, kind)
    _usual_parts(w, **KY)
    w.remit([_part(f"{BILL}C017", "26", "32.00", "PCM1", pr="8.00"), _part(f"{BILL}C024", "TC", "27.00", "PCM2", pr="3.00")], "20260415", **KY)
    w.remit([_part(f"{BILL}C017", "26", "8.00", "PCG1", status="2"), _part(f"{BILL}C024", "TC", "3.00", "PCG2", status="2")], "20260425", **GAP)
    _wo(w, f"{BILL}C017", "8.00", **GAP)
    w.run("r1", today="2026-08-20")
    tb = w.rows("signal='TAKEBACK'")
    print(brief(tb))
    assert [(r["modifiers"], r["shortfall_cents"]) for r in tb] == [("26", 800)], brief(tb)
    w.store.close()


def test_b2_a_double_payment_of_the_reading_recovered_from_a_claim_that_billed_both_parts_is_not_listed(tmp_path, kind):
    """The units the payment taken back paid are its own part's: C024 pays the reading ($40.00); then C017, billing both parts
    on two lines, is paid both ($40.00 and $30.00). A WO of $40.00 naming C017 takes C017's reading payment back: C024's
    payment still pays the reading (a double payment recovered), so nothing is listed. The technical part's line on C017 is
    no unit of the reading to pay again."""
    w = World(tmp_path, kind)
    _usual_parts(w)
    w.remit([_part(f"{BILL}C024", "26", "40.00", "PC300B")], "20260410")
    lines = (sv("88305", "150.00", "40.00", 1, "CAS*CO*45*110.00~", allowed="40.00", mods="26")
             + sv("88305", "150.00", "30.00", 1, "CAS*CO*45*120.00~", allowed="30.00", mods="TC"))
    w.remit([clm(f"{BILL}C017", "1", "300.00", "70.00", lines, payer_ctl="PC300A")], "20260415")
    _wo(w, f"{BILL}C017", "40.00")
    det = w.run("r1", today="2026-08-20")
    took = sorted((t[0]["patient_control_number"], t[0]["modifiers"], t[2]) for t in det.plb_took)
    print("took", took, brief(w.rows("signal='TAKEBACK'")))
    assert took == [(f"{BILL}C017", '["26"]', 4000)], took
    assert not w.rows("signal='TAKEBACK'"), brief(w.rows("signal='TAKEBACK'"))
    w.store.close()


def test_b2_a_whole_service_taken_back_is_not_paid_by_one_part_alone(tmp_path, kind):
    """The whole service is paid by the whole service or by both parts (T-C1): C024 paid the reading ($40.00) in April, then
    C017 the whole service ($70.00); a WO of $70.00 naming C017 takes that back. The reading's payment alone leaves the
    technical part unpaid: the whole service's TAKEBACK is listed."""
    w = World(tmp_path, kind)
    _usual_parts(w)
    w.remit([_part(f"{BILL}C024", "26", "40.00", "PC300B")], "20260410")
    w.remit([_part(f"{BILL}C017", "", "70.00", "PC300A")], "20260415")
    _wo(w, f"{BILL}C017", "70.00")
    w.run("r1", today="2026-08-20")
    tb = w.rows("signal='TAKEBACK'")
    print(brief(tb))
    assert [(r["patient_control_number"], r["modifiers"]) for r in tb] == [(f"{BILL}C017", None)], brief(tb)
    w.store.close()


def test_b2_control_a_whole_service_taken_back_with_both_parts_paid_elsewhere_is_not_listed(tmp_path, kind):
    """The control: both parts were paid before on other claims of the bill (C024 the reading, C031 the technical part):
    the whole service taken back from C017 is a double payment recovered, not listed."""
    w = World(tmp_path, kind)
    _usual_parts(w)
    w.remit([_part(f"{BILL}C024", "26", "40.00", "PC300B")], "20260410")
    w.remit([_part(f"{BILL}C031", "TC", "30.00", "PC300C")], "20260412")
    w.remit([_part(f"{BILL}C017", "", "70.00", "PC300A")], "20260415")
    _wo(w, f"{BILL}C017", "70.00")
    w.run("r1", today="2026-08-20")
    assert not w.rows("signal='TAKEBACK'"), brief(w.rows("signal='TAKEBACK'"))
    w.store.close()


def test_b2_a_second_payers_share_of_the_reading_is_not_covered_by_its_share_of_the_technical_part(tmp_path, kind):
    """The second payer's branch: Medicare pays both parts as primary (on C017 and C024) and leaves the coinsurance; the
    supplement pays its share of each ($8.00 of the reading, $6.00 of the technical part), then takes back its $8.00 share
    of the reading (WO naming C017). Its share of the technical part is no share of the reading: the reading's share taken
    back is listed."""
    w = World(tmp_path, kind)
    _usual_parts(w, **KY)
    w.remit([_part(f"{BILL}C017", "26", "32.00", "PCM1", pr="8.00"), _part(f"{BILL}C024", "TC", "24.00", "PCM2", pr="6.00")], "20260415", **KY)
    w.remit([_part(f"{BILL}C017", "26", "8.00", "PCG1", status="2"), _part(f"{BILL}C024", "TC", "6.00", "PCG2", status="2")], "20260425", **GAP)
    _wo(w, f"{BILL}C017", "8.00", **GAP)
    det = w.run("r1", today="2026-08-20")
    took = sorted((t[0]["procedure_code"], t[0]["modifiers"], t[0]["claim_status_code"], t[2]) for t in det.plb_took)
    tb = w.rows("signal='TAKEBACK'")
    print("took", took, brief(tb))
    assert took == [("88305", '["26"]', "2", 800)], took
    assert [(r["modifiers"], r["shortfall_cents"]) for r in tb] == [("26", 800)], brief(tb)
    w.store.close()
