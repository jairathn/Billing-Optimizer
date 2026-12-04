"""Review B (ledger, takebacks, recoveries and closures) of main at 1d958e5: failing tests for the findings, on both store kinds.

Every name, member number, claim id, payer claim number, trace, payer id and amount here is invented."""
from __future__ import annotations

import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch.detect import REVERSALS_NOT_ON_FILE_META, Detector  # noqa: E402
from remitwatch.store import Store  # noqa: E402
from tests.review3.r3helpers import clm, sv, visit_paid  # noqa: E402
from tests.test_features import clean_visits  # noqa: E402
from tests.test_remitwatch import remit  # noqa: E402

BILL = "CB0000300"
KY = {"payer": "KY MEDICARE", "payer_id": "MCRKY"}
OTHER = "ASH*RO****MI*W55500304"


@pytest.fixture(params=["file", "compact"])
def kind(request):
    return request.param


class World:
    def __init__(self, tmp_path, kind: str):
        self.tmp, self.n = tmp_path, 0
        self.store = Store(str(tmp_path / "s.sqlite")) if kind == "file" else Store(":memory:", compact=True)

    def remit(self, claims: list[str], pay_date: str, plb: str = "", payer: str = "ANTHEM", payer_id: str = "ANTHM") -> None:
        self.n += 1
        p = self.tmp / f"r{self.n:04d}.RMT"
        p.write_bytes(remit("".join(claims), "100.00", payer=payer, payer_id=payer_id, seg_count=99, isa_ctrl=f"{self.n:09d}",
                            pay_date=pay_date, plb=plb))
        self.store.ingest_835_paths([str(p)])

    def run(self, run_id: str, today: str | None = None) -> Detector:
        det = Detector(self.store, run_id=run_id, today=today)
        det.run()
        return det

    def rows(self, where: str = "1=1") -> list[dict]:
        return [dict(r) for r in self.store.query(f"SELECT * FROM findings WHERE {where} ORDER BY finding_id")]

    def meta(self, key: str):
        row = self.store.conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row and row[0] else None


def _two_line_claim(pcn: str, dos: str = "20260401", payer_ctl: str = "PC300") -> str:
    """One claim paying two services: 99214 $117.60 and 17110 $91.31."""
    lines = (sv("99214", "223.65", "117.60", 1, "CAS*CO*45*106.05~", dos, allowed="117.60")
             + sv("17110", "177.56", "91.31", 1, "CAS*CO*45*86.25~", dos, allowed="91.31"))
    return clm(pcn, "1", "401.21", "208.91", lines, payer_ctl=payer_ctl, dos=dos)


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


def _world_with_claim(tmp_path, kind):
    w = World(tmp_path, kind)
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60"), "20260301")
    w.remit(clean_visits(40, 25, "17110", "177.56", "91.31"), "20260301")
    w.remit([_two_line_claim(f"{BILL}C017")], "20260415")
    return w


# ================================================================================================ B-1
# A recoupment that takes one service's payment in full and another's only in part is "a claim taken in part": the service
# taken in full gets no TAKEBACK item (its own listing is said to stand for the claim), but that listing exists only for a WO
# of $500 or more. A WO under $500, or an FB or J1 of any size, then leaves the money on no item and in no Data-tab count.
@pytest.mark.parametrize("cents", ["117.61", "150.00"])
def test_b1_a_small_recoupment_taking_one_service_in_full_and_another_in_part_is_on_no_item(tmp_path, kind, cents):
    w = _world_with_claim(tmp_path, kind)
    w.remit([visit_paid("CB0000900C017", who=OTHER, payer_ctl="PC900")], "20260803", plb=f"PLB*1777777772*20261231*WO:{BILL}C017*{cents}~")
    det = w.run("r1", today="2026-09-20")
    took = sorted((t[0]["procedure_code"], t[2]) for t in det.plb_took)
    standing = {l["procedure_code"]: det.standing.get(l["line_key"], 0) for l in det.lines if l["patient_control_number"] == f"{BILL}C017"}
    withheld = int(round(float(cents) * 100))
    print("took", took, "standing", standing, "listed", _withheld_listed(w), "not on file", _not_on_file(w))
    print([(r["signal"], r["procedure_code"], r["shortfall_cents"], r["status"]) for r in w.rows(f"patient_control_number LIKE '{BILL}%'")])
    assert standing.get("99214", 0) == 0, "the ledger took the 99214 payment in full"
    assert _withheld_listed(w) + _not_on_file(w) >= 11760, (
        f"${float(cents):.2f} withheld took the 99214 payment ($117.60) in full: no item and no Data-tab count holds it")
    w.store.close()


def test_b1_control_the_same_recoupment_of_exactly_one_payment_is_listed(tmp_path, kind):
    """Control: withholding exactly the 99214 payment lists it ($117.60). One cent more (above) lists nothing."""
    w = _world_with_claim(tmp_path, kind)
    w.remit([visit_paid("CB0000900C017", who=OTHER, payer_ctl="PC900")], "20260803", plb=f"PLB*1777777772*20261231*WO:{BILL}C017*117.60~")
    w.run("r1", today="2026-09-20")
    assert _withheld_listed(w) == 11760
    w.store.close()


def test_b1_a_large_j1_withholding_taking_one_service_in_full_and_another_in_part_is_on_no_item(tmp_path, kind):
    """Medicare's J1 of $150.00 (any size: only a WO is ever listed on its own) naming the claim, on a later remittance that
    does not carry the claim: it takes the 99214 payment in full and the 17110 in part. Nothing lists the $150.00."""
    w = World(tmp_path, kind)
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60"), "20260301", **KY)
    w.remit(clean_visits(40, 25, "17110", "177.56", "91.31"), "20260301", **KY)
    w.remit([_two_line_claim(f"{BILL}C017")], "20260415", **KY)
    w.remit([visit_paid("CB0000900C017", who=OTHER, payer_ctl="PC900")], "20260803", plb=f"PLB*1777777772*20261231*J1:{BILL}C017*150.00~", **KY)
    det = w.run("r1", today="2026-09-20")
    took = sorted((t[0]["procedure_code"], t[2]) for t in det.plb_took)
    print("took", took, "listed", _withheld_listed(w), "not on file", _not_on_file(w))
    print([(r["signal"], r["procedure_code"], r["shortfall_cents"], r["status"]) for r in w.rows(f"patient_control_number LIKE '{BILL}%'")])
    assert ("99214", 11760) in took
    assert _withheld_listed(w) + _not_on_file(w) >= 11760, "the J1 took the 99214 payment in full: no item and no count holds it"
    w.store.close()


def _mohs_claim(pcn: str, dos: str = "20260401", payer_ctl: str = "PC300") -> str:
    """One claim paying two services: 17311 $600.00 and 17312 $300.00."""
    lines = (sv("17311", "1200.00", "600.00", 1, "CAS*CO*45*600.00~", dos, allowed="600.00")
             + sv("17312", "700.00", "300.00", 1, "CAS*CO*45*400.00~", dos, allowed="300.00"))
    return clm(pcn, "1", "1900.00", "900.00", lines, payer_ctl=payer_ctl, dos=dos)


@pytest.mark.parametrize("reason", ["J1", "FB"])
def test_b1_a_recoupment_of_700_by_j1_or_fb_taking_one_service_in_full_is_on_no_item(tmp_path, kind, reason):
    """A $700.00 J1 (Medicare's withholding) or FB (a balance recovered) naming the claim takes the 17311 payment ($600.00) in
    full and $100.00 of the 17312: only a WO is ever listed on its own, so the 17311 service, unpaid now, is on no item at
    any size, and the Data tab counts nothing."""
    w = World(tmp_path, kind)
    w.remit([_mohs_claim(f"{BILL}C017")], "20260415", **KY)
    w.remit([visit_paid("CB0000900C017", who=OTHER, payer_ctl="PC900")], "20260803",
            plb=f"PLB*1777777772*20261231*{reason}:{BILL}C017*700.00~", **KY)
    det = w.run("r1", today="2026-09-20")
    took = sorted((t[0]["procedure_code"], t[2]) for t in det.plb_took)
    print(reason, "took", took, "listed", _withheld_listed(w), "not on file", _not_on_file(w))
    print([(r["signal"], r["procedure_code"], r["shortfall_cents"], r["status"]) for r in w.rows()])
    assert ("17311", 60000) in took
    assert _withheld_listed(w) + _not_on_file(w) >= 60000, f"the {reason} took the 17311 payment ($600.00) in full: no item holds it"
    w.store.close()


def test_b1_control_a_700_wo_taking_one_service_in_full_is_listed_on_its_own(tmp_path, kind):
    """Control: the same $700.00 as a WO is listed on its own (the $500 floor), so the money is on an item."""
    w = World(tmp_path, kind)
    w.remit([_mohs_claim(f"{BILL}C017")], "20260415", **KY)
    w.remit([visit_paid("CB0000900C017", who=OTHER, payer_ctl="PC900")], "20260803",
            plb=f"PLB*1777777772*20261231*WO:{BILL}C017*700.00~", **KY)
    w.run("r1", today="2026-09-20")
    assert _withheld_listed(w) == 70000
    w.store.close()


# ================================================================================================ B-2
# _taken_back_items judges whether a payment taken back still has its service paid with paid_cover(part=None): a payment of
# the other part of the service (88305-TC) on another claim of the bill "covers" the professional part (88305-26) taken
# back, so the TAKEBACK is never listed, and a listed one is closed as Paid by the TC payment with a recovery (money-7's
# component-blind closure, left in F1's calls).
def _part(pcn: str, mods: str, paid: str, ctl: str, who: str = "ELM*BO****MI*W55500302") -> str:
    cas = f"CAS*CO*45*{150 - float(paid):.2f}~" if float(paid) > 0 else "CAS*CO*16*150.00~"
    return clm(pcn, "1", "150.00", paid, sv("88305", "150.00", paid, 1, cas, allowed=paid if float(paid) > 0 else None, mods=mods),
               who=who, payer_ctl=ctl)


def _usual_parts(w: World) -> None:
    w.remit([_part(f"CB{1000 + i:07d}C017", "26", "40.00", f"PCU{i}", who=f"P{i:03d}*PAT****MI*W1{i:07d}") for i in range(30)]
            + [_part(f"CB{2000 + i:07d}C017", "TC", "30.00", f"PCT{i}", who=f"R{i:03d}*PAT****MI*W3{i:07d}") for i in range(30)]
            + [_part(f"CB{3000 + i:07d}C017", "", "70.00", f"PCG{i}", who=f"Q{i:03d}*PAT****MI*W2{i:07d}") for i in range(30)], "20260301")


def test_b2_a_professional_part_taken_back_is_listed_though_the_technical_part_stands(tmp_path, kind):
    w = World(tmp_path, kind)
    _usual_parts(w)
    w.remit([_part(f"{BILL}C017", "26", "40.00", "PC300A")], "20260415")
    w.remit([_part(f"{BILL}C024", "TC", "30.00", "PC300B")], "20260520")
    w.remit([visit_paid("CB0000900C017", who=OTHER, payer_ctl="PC900")], "20260803", plb=f"PLB*1777777772*20261231*WO:{BILL}C017*40.00~")
    det = w.run("r1", today="2026-08-20")
    took = sorted((t[0]["procedure_code"], t[0]["modifiers"], t[2]) for t in det.plb_took)
    rows = w.rows(f"patient_control_number LIKE '{BILL}%'")
    print("took", took, [(r["signal"], r["procedure_code"], r["modifiers"], r["shortfall_cents"], r["status"]) for r in rows])
    assert took and took[0][2] == 4000
    assert _withheld_listed(w) == 4000, "the reading's $40.00 was taken back and nobody pays it: no TAKEBACK (the TC payment 'covers' it)"
    w.store.close()


def test_b2_a_listed_professional_part_takeback_is_not_closed_by_a_technical_part_payment(tmp_path, kind):
    w = World(tmp_path, kind)
    _usual_parts(w)
    w.remit([_part(f"{BILL}C017", "26", "40.00", "PC300A")], "20260415")
    w.remit([visit_paid("CB0000900C017", who=OTHER, payer_ctl="PC900")], "20260803", plb=f"PLB*1777777772*20261231*WO:{BILL}C017*40.00~")
    w.run("r1", today="2026-08-20")
    first = w.rows("signal='TAKEBACK'")
    print("run 1", [(r["procedure_code"], r["modifiers"], r["shortfall_cents"], r["status"]) for r in first])
    assert [(r["shortfall_cents"], r["status"]) for r in first] == [(4000, "open")]
    w.remit([_part(f"{BILL}C024", "TC", "30.00", "PC300B")], "20260901")
    w.run("r2", today="2026-09-20")
    after = w.rows("signal='TAKEBACK'")
    print("run 2", [(r["procedure_code"], r["modifiers"], r["shortfall_cents"], r["status"], r["recovered_cents"], r["auto_note"]) for r in after])
    assert after and after[0]["status"] == "open", (
        f"the 26 takeback was closed by the TC payment: {after[0]['auto_note'] if after else None}, "
        f"recovered {after[0]['recovered_cents'] if after else None}")
    w.store.close()


# ================================================================================================ B-3
# A closure by the payer's own later answer as secondary (_close_by_answer) credits the money standing on its answer LINES
# (_credit_lines, and the owed-in-that-role check), never what its CLAIM paid: a second payer whose line pays $50.00 'as if
# first' while its claim takes $30.00 back at the claim level (OA-23 naming the first payer's payment, CLP04 $20.00) is
# recorded as $50.00 recovered and closed as paid in full, though $20.00 arrived and it still owes part of its share.
# _recover reads the claim's share (_claim_share, the fx-recover hand trace's fix); _credit_lines does not.
SEC = {"payer": "TESTUMW HEALTH PLAN", "payer_id": "TUMW1"}


def test_b3_a_secondary_closure_by_its_own_answer_records_what_its_claim_paid(tmp_path, kind):
    w = World(tmp_path, kind)
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60"), "20260201", **SEC)
    # the first payer paid on 2026-03-01: $94.08, the patient's coinsurance $23.52
    w.remit([clm(f"{BILL}C017", "1", "223.65", "94.08",
                 sv("99214", "223.65", "94.08", 1, "CAS*CO*45*106.05~CAS*PR*2*23.52~", allowed="117.60"), payer_ctl="PCM1")],
            "20260301", **KY)
    # the second payer, billed as if it were primary, denied it CO-22 (another payer covers it first)
    w.remit([clm(f"{BILL}C017", "1", "223.65", "0.00", sv("99214", "223.65", "0.00", 1, "CAS*CO*22*223.65~"), payer_ctl="PCU1")],
            "20260415", **SEC)
    # then processed it as secondary: the line pays $50.00, the claim takes $30.00 back (OA-23) and pays $20.00
    w.remit([clm(f"{BILL}C017", "2", "223.65", "20.00",
                 sv("99214", "223.65", "50.00", 1, "CAS*CO*45*106.05~CAS*OA*23*67.60~", allowed="117.60"),
                 payer_ctl="PCU1", claim_cas="CAS*OA*23*30.00~")],
            "20260601", **SEC)
    det = w.run("r1", today="2026-07-01")
    rows = w.rows(f"patient_control_number LIKE '{BILL}%'")
    print([(r["signal"], r["payer_name"], r["status"], r["shortfall_cents"], r["recovered_cents"], (r["auto_note"] or "")[:140]) for r in rows])
    lk = next(l["line_key"] for l in det.lines if l["patient_control_number"] == f"{BILL}C017" and l.get("claim_status_code") == "2")
    print("claim share of the secondary's line", det._claim_share(lk))
    sec = [r for r in rows if r["payer_name"] == SEC["payer"]]
    assert sec, "the second payer's CO-22 denial is an item"
    got = sec[0]
    assert (got["recovered_cents"] or 0) <= 2000, (
        f"recorded ${(got['recovered_cents'] or 0) / 100:.2f} recovered; the second payer's claim paid $20.00 (its line's $50.00 less "
        f"the $30.00 its claim took back): {got['auto_note']}")
    w.store.close()


# ================================================================================================ B-5
# _voided_denials closes a denial as "Voided by the practice" when _voided_services finds a void of the claim: by its claim
# id, by a send whose original reference (REF*F8) is the claim's payer claim number, or by a send to the same payer that
# lists the service. Its proof row looks the void up by the item's own claim id only, so a void sent under the next
# submission's claim id (EMA gives every send a new suffix; the void names the payer's claim number) is written up as
# "EMA shows the charge voided", with no date, though EMA shows nothing: the closure's proof is false and cannot be
# hand-checked.
def _void_world(tmp_path, kind, ref: bool):
    from tests.test_837_sends import clm837, send
    from tests.review3.r3helpers import visit_denied_line
    w = World(tmp_path, kind)
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60"), "20260301")
    send(w.store, tmp_path, [clm837(f"{BILL}C017", [("99214", "223.65", "20260401")])], "20260402")
    w.remit([visit_denied_line(f"{BILL}C017", carc="16", payer_ctl="PC300A")], "20260415")
    void = clm837(f"{BILL}C024", [("99214", "223.65", "20260401")], freq="8")
    if ref:
        void = void.replace("*Y*A*Y*Y~", "*Y*A*Y*Y~REF*F8*PC300A~", 1)
    send(w.store, tmp_path, [void], "20260420")
    w.run("r1", today="2026-09-20")
    return w


@pytest.mark.parametrize("ref", [True, False])
def test_b5_a_denial_closed_as_voided_names_the_void_that_closed_it(tmp_path, kind, ref):
    w = _void_world(tmp_path, kind, ref)
    rows = w.rows(f"patient_control_number = '{BILL}C017' AND procedure_code = '99214' AND COALESCE(stale, 0) = 0")
    print([(r["signal"], r["work_state"], r["state_rule"], r["state_basis"]) for r in rows])
    assert rows
    r = rows[0]
    ev = json.loads(r["evidence"]) if r.get("evidence") else {}
    proof = (ev.get("archive_rule") or {}).get("proof") or []
    print(json.dumps(proof, indent=1)[:900])
    has_ema = w.store.conn.execute("SELECT name FROM sqlite_master WHERE name = 'ema_lines'").fetchone()
    ema_rows = w.store.conn.execute("SELECT COUNT(*) FROM ema_lines").fetchone()[0] if has_ema else 0
    assert r["work_state"] == "done", "the practice's void closes the denial"
    texts = " ".join(str(p.get("text") or "") for p in proof)
    assert not ("EMA shows the charge voided" in texts and not ema_rows), (
        f"the proof says EMA shows the charge voided; EMA holds {ema_rows} lines: the void was the 837 sent on 2026-04-20: {texts}")
    w.store.close()


# ================================================================================================ B-6
# A reversal the payer sends with no service lines (CLP02 22, a negative CLP04, no SVC) takes back the claim's payments in
# the ledger (_build_ledger's "reversal" takebacks), but those takes go to neither plb_took nor rev_took: _taken_back_items
# never judges them, so a payment taken back this way that no new answer followed is on no item and in no Data-tab count,
# where the same reversal sent with its lines is listed (m1-fx-ledger-1).
def test_b6_a_claim_reversed_without_lines_and_never_answered_again_is_on_an_item(tmp_path, kind):
    w = World(tmp_path, kind)
    w.remit(clean_visits(1, 25, "17311", "1400.00", "600.00"), "20260301")
    w.remit([visit_paid(f"{BILL}C024", paid="600.00", code="17311", charge="1400.00", payer_ctl="PC300B")], "20260520")
    w.remit([clm(f"{BILL}C024", "22", "-1400.00", "-600.00", "", payer_ctl="PC300B"),
             visit_paid("CB0000900C017", who=OTHER, payer_ctl="PC900", paid="1200.00")], "20260803")
    det = w.run("r1", today="2026-09-20")
    left = sum(det.standing.get(l["line_key"], 0) for l in det.lines if l["patient_control_number"] == f"{BILL}C024")
    rows = w.rows("COALESCE(stale, 0) = 0")
    print("standing", left, [(r["signal"], r["procedure_code"], r["shortfall_cents"], r["status"]) for r in rows
                             if r["signal"] == "TAKEBACK" or (r["patient_control_number"] or "").startswith(BILL)], "not on file", _not_on_file(w))
    assert left == 0, "the claim-level reversal took the $600.00 payment back"
    assert _withheld_listed(w) + _not_on_file(w) >= 60000, "the $600.00 the payer reversed is on no item and counted nowhere"
    w.store.close()


def test_b6_control_the_same_reversal_with_its_line_is_listed(tmp_path, kind):
    from tests.review3.r3helpers import visit_reversed
    w = World(tmp_path, kind)
    w.remit(clean_visits(1, 25, "17311", "1400.00", "600.00"), "20260301")
    w.remit([visit_paid(f"{BILL}C024", paid="600.00", code="17311", charge="1400.00", payer_ctl="PC300B")], "20260520")
    w.remit([visit_reversed(f"{BILL}C024", paid="600.00", code="17311", charge="1400.00", payer_ctl="PC300B"),
             visit_paid("CB0000900C017", who=OTHER, payer_ctl="PC900", paid="1200.00")], "20260803")
    w.run("r1", today="2026-09-20")
    assert _withheld_listed(w) == 60000
    w.store.close()


def test_b2_a_professional_part_taken_back_is_listed_though_the_technical_part_was_billed_on_another_bill(tmp_path, kind):
    """The same with the technical part billed on a bill of its own (CB0000301): _taken_back_items' 'billed again on
    another claim' skip (same patient, code and date, any part, any payer) reads the TC's answer as the 26's new answer."""
    w = World(tmp_path, kind)
    _usual_parts(w)
    w.remit([_part(f"{BILL}C017", "26", "40.00", "PC300A")], "20260415")
    w.remit([_part("CB0000301C017", "TC", "30.00", "PC301A")], "20260520")
    w.remit([visit_paid("CB0000900C017", who=OTHER, payer_ctl="PC900")], "20260803", plb=f"PLB*1777777772*20261231*WO:{BILL}C017*40.00~")
    det = w.run("r1", today="2026-08-20")
    took = sorted((t[0]["procedure_code"], t[0]["modifiers"], t[2]) for t in det.plb_took)
    print("took", took, [(r["signal"], r["patient_control_number"], r["modifiers"], r["shortfall_cents"], r["status"]) for r in w.rows()
                         if r["signal"] == "TAKEBACK" or (r["procedure_code"] == "88305" and r["patient_control_number"].startswith("CB000030"))])
    assert took and took[0][2] == 4000
    assert _withheld_listed(w) == 4000, "the reading's $40.00 was taken back; the TC billed on another bill is no answer of it"
    w.store.close()


# ================================================================================================ B-7
# selfcheck._plb_taken (replay-fix-2b B3, the precision guard's later money) takes every positive WO, FB, J1 and L6 entry
# naming the claim, never netting it with the payer's CS or 72 entries naming the same claim, nor with a balance the same
# payer carried forward (a negative FB): the ledger nets them (a recoupment its own adjustment cancels withholds nothing,
# fx-ledger-r2-1). A payment the ledger says stands is counted as taken, so the guard does not see an item whose money came.
def test_b7_the_precision_guard_counts_a_later_payment_whose_recoupment_the_payer_cancelled(tmp_path, kind):
    from remitwatch import selfcheck
    from tests.review3.r3helpers import visit_denied_line
    w = World(tmp_path, kind)
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60"), "20260301")
    w.remit([visit_denied_line(f"{BILL}C017", carc="16", payer_ctl="PC300A")], "20260415")
    w.remit([visit_paid(f"{BILL}C024", payer_ctl="PC300B")], "20260520")
    # the payer lists a recoupment of C024 and, in the same remittance, its own adjustment of the same amount cancelling it
    w.remit([visit_paid("CB0000900C017", who=OTHER, payer_ctl="PC900")], "20260803",
            plb=f"PLB*1777777772*20261231*WO:{BILL}C024*117.60*CS:{BILL}C024*-117.60~")
    det = w.run("r1", today="2026-09-20")
    standing = sum(det.standing.get(l["line_key"], 0) for l in det.lines if l["patient_control_number"] == f"{BILL}C024")
    item = {"finding_id": "X1", "patient_control_number": f"{BILL}C017", "service_date": "2026-04-01", "procedure_code": "99214",
            "payment_date": "2026-04-15", "category": "denial", "payer_group": "Anthem / BCBS", "paid_cents": 0}
    got = selfcheck.later_payments(w.store.conn, [item])["X1"]
    print("ledger standing", standing, "guard's later money", got)
    assert standing == 11760, "the ledger nets the WO with the CS: the payment stands"
    assert got["total"] >= 11760, f"the guard counts {got['total']} of the $117.60 that stands (it takes the cancelled WO)"
    w.store.close()
