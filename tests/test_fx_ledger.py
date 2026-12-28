"""The fix wave's F1 (ledger and takebacks): the review of 2026-11-26's money findings (money-1, 2, 5, 6, 8, 9), hosts-4
and answers-5's paid_proof part, ported from the reviewers' and verifiers' failing tests (plans/review_2026-11-26.md),
plus the residuals of plans/next_fixes_2026-11-24.md section 4 that fall in the ledger and paid_proof.

Every name, member number, claim id, payer claim number, trace, payer id and amount here is invented. Each test runs on
both kinds of store: the server's file and the serverless image held in memory (compact)."""
from __future__ import annotations

import datetime as dt
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from remitwatch import states  # noqa: E402
from remitwatch.detect import REVERSALS_NOT_ON_FILE_META, Detector  # noqa: E402
from remitwatch.store import Store  # noqa: E402
from tests.review3.r3helpers import clm, sv, visit_denied_line, visit_paid, visit_reversed  # noqa: E402
from tests.test_features import clean_visits  # noqa: E402
from tests.test_remitwatch import remit  # noqa: E402

OTHER = "ASH*RO****MI*W55500304"
KY = {"payer": "KY MEDICARE", "payer_id": "MCRKY"}
GAP = {"payer": "TESTGAP SUPPLEMENT", "payer_id": "TGAP1"}
BILL = "CB0000300"


@pytest.fixture(params=["file", "compact"])
def kind(request):
    return request.param


class World:
    """One test store of either kind, fed remittance files one at a time, with a pinned run day."""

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


def brief(rows: list[dict]) -> list[tuple]:
    """A row's signal, payer, status, line or claim item, shortfall and recovery, for the test output."""
    return [(r["patient_control_number"], r["procedure_code"], r["signal"], r["payer_name"], r["status"], r.get("stale"),
             "line" if r["line_key"] else "claim", r["shortfall_cents"], r["recovered_cents"], (r.get("auto_note") or "")[:110],
             (r.get("hint") or "")[:90]) for r in rows]


def left_on(det, pcn: str) -> int:
    return sum(det.standing.get(l["line_key"], 0) for l in det.lines if l["patient_control_number"] == pcn)


# ================================================================================================ money-1
# A recoupment under $500 naming a claim whose payment is not on file reconciles nowhere: no item, no Data-tab count.
def _not_on_file_counted(w: World) -> int:
    m = w.meta(REVERSALS_NOT_ON_FILE_META) or {}
    return (m.get("cents") or 0) + (m.get("older_cents") or 0)


def _recoup_not_on_file(w: World, ref: str, cents: str) -> None:
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60"), "20260301")
    w.remit([visit_denied_line(f"{BILL}C024", carc="16", payer_ctl="PC300B")], "20260415")
    w.remit([visit_paid("CB0000900C017", who=OTHER, payer_ctl="PC900")], "20260803", plb=f"PLB*1777777772*20261231*{ref}*{cents}~")


def test_money1_a_recoupment_of_a_payment_not_on_file_is_counted_somewhere(tmp_path, kind):
    """(reviewer) The payer withholds $85.00 (PLB WO) naming claim C024, whose only answer on file is a denial: the payment
    it recoups came on a remittance not on file. The $85.00 must be on an item or in a Data-tab count."""
    w = World(tmp_path, kind)
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60"), "20260301")
    w.remit([visit_denied_line(f"{BILL}C024", carc="16", payer_ctl="PC300B")], "20260415")
    w.remit([visit_paid("CB0000900C017", who=OTHER, payer_ctl="PC900")], "20260803",
            plb=f"PLB*1777777772*20261231*WO:87654321 {BILL}C024*85.00~")
    w.run("r1", today="2026-09-20")
    tb = sum(r["shortfall_cents"] or 0 for r in w.rows("signal='TAKEBACK'"))
    row = w.store.conn.execute("SELECT value FROM meta WHERE key=?", (REVERSALS_NOT_ON_FILE_META,)).fetchone()
    counted = json.loads(row[0]) if row and row[0] else {}
    cents = (counted.get("cents") or 0) + (counted.get("older_cents") or 0)
    print("TAKEBACK items", tb, "not-on-file count", counted)
    assert tb >= 8500 or cents >= 8500, "the payer withheld $85.00 naming C024 and no item or Data-tab count holds it"
    w.store.close()


@pytest.mark.parametrize("ref", [f"WO:87654321 {BILL}C024", f"WO:{BILL}C024"])
def test_money1_a_small_recoupment_of_a_payment_not_on_file_is_on_an_item_or_counted(tmp_path, kind, ref):
    """(verifier) The same, with the claim id among other text and as the whole reference."""
    w = World(tmp_path, kind)
    _recoup_not_on_file(w, ref, "85.00")
    det = w.run("r1", today="2026-09-20")
    tb = sum(r["shortfall_cents"] or 0 for r in w.rows("signal='TAKEBACK'"))
    took = [(t[2], t[3].get("claim")) for t in getattr(det, "plb_took", [])]
    print("ref", ref, "| plb_took", took, "| TAKEBACK", tb, "| not-on-file meta", w.meta(REVERSALS_NOT_ON_FILE_META))
    print("items on the bill:", brief(w.rows(f"patient_control_number LIKE '{BILL}%'")))
    assert tb >= 8500 or _not_on_file_counted(w) >= 8500, "the payer withheld $85.00 naming C024; no item and no Data-tab count holds it"
    w.store.close()


def test_money1_precedent_a_line_reversal_of_a_payment_not_on_file_is_counted(tmp_path, kind):
    """(verifier's control, T-I5) A reversal of $85.00 whose payment is not on file is counted for the Data tab."""
    w = World(tmp_path, kind)
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60"), "20260301")
    w.remit([visit_denied_line(f"{BILL}C024", carc="16", payer_ctl="PC300B")], "20260415")
    w.remit([clm(f"{BILL}C024", "22", "-223.65", "-85.00", sv("99214", "-223.65", "-85.00", -1, "CAS*CO*45*-138.65~"), payer_ctl="PC300B")],
            "20260803")
    w.run("r1", today="2026-09-20")
    print("not-on-file meta", w.meta(REVERSALS_NOT_ON_FILE_META))
    assert _not_on_file_counted(w) == 8500
    w.store.close()


def test_money1_a_large_recoupment_of_a_payment_not_on_file_keeps_its_listing(tmp_path, kind):
    """(verifier's control) The same recoupment at $600.00 keeps its own TAKEBACK listing (the $500 floor)."""
    w = World(tmp_path, kind)
    _recoup_not_on_file(w, f"WO:87654321 {BILL}C024", "600.00")
    w.run("r1", today="2026-09-20")
    rows = w.rows("signal='TAKEBACK'")
    print(brief(rows))
    assert [(r["line_key"] is None, r["shortfall_cents"]) for r in rows] == [(True, 60000)]
    w.store.close()


# ================================================================================================ money-2
# A second payer's share taken back in full is on no item, because the primary's payment counts as covering it.
def _primary_and_share(w: World, pcn: str, code: str, charge: str, allowed: str, paid: str, coins: str) -> None:
    co = f"{float(charge) - float(allowed):.2f}"
    w.remit(clean_visits(1, 25, code, charge, allowed), "20260301", **KY)
    w.remit([clm(pcn, "1", charge, paid, sv(code, charge, paid, 1, f"CAS*CO*45*{co}~CAS*PR*2*{coins}~", allowed=allowed), payer_ctl="MC1")],
            "20260415", **KY)
    oa = f"{float(charge) - float(coins):.2f}"
    w.remit([clm(pcn, "2", charge, coins, sv(code, charge, coins, 1, f"CAS*OA*23*{oa}~"), payer_ctl="GP1")], "20260425", **GAP)


def _mentions_takeback(rows: list[dict]) -> list[str]:
    out = []
    for r in rows:
        ev = json.loads(r["evidence"]) if r.get("evidence") else {}
        if ev.get("taken_back") or "taken back" in (r.get("hint") or "") or "taken back" in (r.get("title") or ""):
            out.append(r["signal"])
    return out


def test_money2_a_secondary_share_taken_back_is_listed(tmp_path, kind):
    """(reviewer) Medicare pays $64.00 (coinsurance $16.00); the supplement pays the $16.00 and later recoups it (PLB WO
    naming the claim). The supplement's $16.00 is open again: an item lists it."""
    w = World(tmp_path, kind)
    pcn = "CB0000300C017"
    _primary_and_share(w, pcn, "99214", "223.65", "80.00", "64.00", "16.00")
    w.remit([visit_paid("CB0000900C017", who=OTHER, payer_ctl="GP9", paid="16.00")], "20260803",
            plb=f"PLB*1777777772*20261231*WO:5550001 {pcn}*16.00~", **GAP)
    det = w.run("r1", today="2026-09-20")
    gone = sum(det.standing.get(l["line_key"], 0) for l in det.lines if l["patient_control_number"] == pcn and l.get("claim_status_code") == "2")
    assert gone == 0, "the ledger did not apply the supplement's recoupment"
    tb = w.rows("signal='TAKEBACK'")
    print([(r["line_key"] is not None, r["payer_name"], r["shortfall_cents"]) for r in tb])
    assert sum(r["shortfall_cents"] or 0 for r in tb) >= 1600, "the supplement took back its $16.00 share and no item lists it"
    w.store.close()


@pytest.mark.parametrize("code,charge,allowed,paid,coins", [("99214", "223.65", "80.00", "64.00", "16.00"),
                                                            ("17311", "1400.00", "800.00", "640.00", "160.00")])
def test_money2_a_second_payers_share_taken_back_is_on_an_item(tmp_path, kind, code, charge, allowed, paid, coins):
    """(verifier) The same at two sizes: the amount plays no part."""
    w = World(tmp_path, kind)
    pcn = "CB0000300C017"
    _primary_and_share(w, pcn, code, charge, allowed, paid, coins)
    w.remit([visit_paid("CB0000900C017", who=OTHER, payer_ctl="GP9", paid="16.00")], "20260803",
            plb=f"PLB*1777777772*20261231*WO:5550001 {pcn}*{coins}~", **GAP)
    det = w.run("r1", today="2026-09-20")
    share = [l for l in det.lines if l["patient_control_number"] == pcn and l.get("claim_status_code") == "2"]
    print("share standing", [det.standing.get(l["line_key"], 0) for l in share])
    rows = w.rows(f"patient_control_number='{pcn}'")
    print("items on the claim:", brief(rows))
    assert all(det.standing.get(l["line_key"], 0) == 0 for l in share), "the ledger did not apply the supplement's recoupment"
    listed = sum(r["shortfall_cents"] or 0 for r in w.rows("signal='TAKEBACK' AND status='open'"))
    assert listed >= int(float(coins) * 100) or _mentions_takeback(rows), \
        f"the supplement took back its ${coins} share; no item lists it or names the takeback"
    w.store.close()


def test_money2_control_a_second_payer_paying_twice_and_recouping_once_is_not_listed(tmp_path, kind):
    """(verifier's control) The supplement pays the same share again on a second claim of the bill and recoups that one:
    a double payment recovered, nothing owed, nothing listed."""
    w = World(tmp_path, kind)
    _primary_and_share(w, "CB0000300C017", "99214", "223.65", "80.00", "64.00", "16.00")
    w.remit([clm("CB0000300C024", "2", "223.65", "16.00", sv("99214", "223.65", "16.00", 1, "CAS*OA*23*207.65~"), payer_ctl="GP2")],
            "20260510", **GAP)
    w.remit([visit_paid("CB0000900C017", who=OTHER, payer_ctl="GP9", paid="16.00")], "20260803",
            plb="PLB*1777777772*20261231*WO:5550001 CB0000300C024*16.00~", **GAP)
    w.run("r1", today="2026-09-20")
    rows = w.rows("signal='TAKEBACK'")
    print("control TAKEBACK:", brief(rows))
    assert rows == []
    w.store.close()


# ================================================================================================ money-5
# The ledger's 'deferred' rule skips every later recoupment of a claim after an unrelated balance was carried forward.
def _readjudicated_then_recouped(w: World, carried: str, ref: str, cents: str) -> None:
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60"), "20260301")
    w.remit([visit_paid(f"{BILL}C024", payer_ctl="PC300B")], "20260520")
    # June: C024 re-adjudicated (reversed and paid the same again); the remittance may also carry $50.00 forward for another account
    w.remit([visit_reversed(f"{BILL}C024", payer_ctl="PC300B"), visit_paid(f"{BILL}C024", payer_ctl="PC300C")], "20260610", plb=carried)
    # August: the payer recoups C024's payment, naming the claim, from a check that pays another patient
    w.remit([visit_paid("CB0000900C017", who=OTHER, payer_ctl="PC900")], "20260803", plb=f"PLB*1777777772*20261231*{ref}*{cents}~")


@pytest.mark.parametrize("carried", ["", "PLB*1777777772*20261231*FB:ACCT77001*-50.00~"])
def test_money5_a_later_recoupment_is_applied_after_an_unrelated_carried_balance(tmp_path, kind, carried):
    """(reviewer)"""
    w = World(tmp_path, kind)
    _readjudicated_then_recouped(w, carried, f"WO:87654321 {BILL}C024", "117.60")
    det = w.run("r1", today="2026-09-20")
    left = left_on(det, f"{BILL}C024")
    tb = w.rows("signal='TAKEBACK'")
    print("carried" if carried else "control", "standing", left, [(r["line_key"] is not None, r["shortfall_cents"]) for r in tb])
    assert left == 0, f"the August recoupment of C024 was skipped: ${left/100:.2f} still stands as paid"
    w.store.close()


@pytest.mark.parametrize("ref", [f"WO:87654321 {BILL}C024", f"WO:{BILL}C024"])
@pytest.mark.parametrize("carried", ["", "PLB*1777777772*20261231*FB:ACCT77001*-50.00~"])
@pytest.mark.parametrize("cents", ["117.60", "40.00"])
def test_money5_a_later_recoupment_is_taken_after_an_unrelated_carried_balance(tmp_path, kind, carried, cents, ref):
    """(verifier) The whole recoupment and a partial one, the claim id among other text and as the whole reference."""
    w = World(tmp_path, kind)
    _readjudicated_then_recouped(w, carried, ref, cents)
    det = w.run("r1", today="2026-09-20")
    left = left_on(det, f"{BILL}C024")
    print("carried" if carried else "control", cents, "standing", left, brief(w.rows("signal='TAKEBACK'")))
    assert left == 11760 - int(round(float(cents) * 100)), f"the August recoupment of ${cents} naming C024 was skipped: ${left/100:.2f} stands"
    w.store.close()


def test_money5_control_a_reversals_carried_balance_recovered_naming_the_claim_is_taken_once(tmp_path, kind):
    """(verifier's control: the rule's own purpose) June reverses C024 with no re-payment and carries the $117.60 forward
    under its own number; August recovers it naming C024: taken once, standing 0, nothing taken twice."""
    w = World(tmp_path, kind)
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60"), "20260301")
    w.remit([visit_paid(f"{BILL}C024", payer_ctl="PC300B")], "20260520")
    w.remit([visit_reversed(f"{BILL}C024", payer_ctl="PC300B")], "20260610", plb="PLB*1777777772*20261231*FB:CARRY0001*-117.60~")
    w.remit([visit_paid("CB0000900C017", who=OTHER, payer_ctl="PC900")], "20260803",
            plb=f"PLB*1777777772*20261231*WO:87654321 {BILL}C024*117.60~")
    det = w.run("r1", today="2026-09-20")
    took = [(t[2], t[3].get("claim")) for t in getattr(det, "plb_took", [])]
    print("control: standing", left_on(det, f"{BILL}C024"), "plb took", took)
    assert left_on(det, f"{BILL}C024") == 0 and took == []
    w.store.close()


# ================================================================================================ money-6
# A WO of $500 or more naming a claim loses its own listing when the claim's payments on file are smaller.
def test_money6_every_dollar_a_recoupment_withheld_is_on_an_item(tmp_path, kind):
    """(reviewer) $600.00 withheld naming C024, whose only payment on file is $117.60: $482.40 must not vanish."""
    w = World(tmp_path, kind)
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60"), "20260301")
    w.remit([visit_paid(f"{BILL}C024", payer_ctl="PC300B")], "20260520")
    w.remit([visit_paid("CB0000900C017", who=OTHER, payer_ctl="PC900")], "20260803",
            plb=f"PLB*1777777772*20261231*WO:87654321 {BILL}C024*600.00~")
    w.run("r1", today="2026-09-20")
    tb = w.rows("signal='TAKEBACK'")
    listed = sum(r["shortfall_cents"] or 0 for r in tb)
    print([(r["line_key"] is not None, r["shortfall_cents"], r["title"]) for r in tb])
    assert listed >= 60000, (f"the payer withheld $600.00 naming {BILL}C024; the TAKEBACK items list ${listed/100:.2f}: "
                             f"${(60000 - listed)/100:.2f} is on no item")
    w.store.close()


@pytest.mark.parametrize("on_file", ["paid", "denied"])
def test_money6_every_dollar_a_large_recoupment_withheld_is_on_an_item(tmp_path, kind, on_file):
    """(verifier) The same with the claim paid on file and with only its denial on file."""
    w = World(tmp_path, kind)
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60"), "20260301")
    w.remit([visit_paid(f"{BILL}C024", payer_ctl="PC300B") if on_file == "paid" else visit_denied_line(f"{BILL}C024", payer_ctl="PC300B")],
            "20260520")
    w.remit([visit_paid("CB0000900C017", who=OTHER, payer_ctl="PC900")], "20260803",
            plb=f"PLB*1777777772*20261231*WO:87654321 {BILL}C024*600.00~")
    w.run("r1", today="2026-09-20")
    tb = w.rows("signal='TAKEBACK'")
    listed = sum(r["shortfall_cents"] or 0 for r in tb)
    print(on_file, brief(tb))
    assert listed >= 60000, f"$600.00 withheld naming {BILL}C024 ({on_file} on file); TAKEBACK items list ${listed/100:.2f}"
    w.store.close()


# ================================================================================================ hosts-4
# A TAKEBACK item's proof names a different reference depending on the order the remittances were read.
_FIRST = ("20260803", "PC900", "CB0000900C017", "PLB*1777777772*20261231*WO:AAA111 CB0000300C024*58.80~")
_SECOND = ("20260810", "PC901", "CB0000901C017", "PLB*1777777772*20261231*WO:BBB222 CB0000300C024*58.80~")


def _takeback_reference(tmp_path, kind: str, order: tuple) -> str | None:
    """Claim C024 is paid $117.60; the payer then takes it back in two equal parts from two later checks, each PLB entry
    naming the claim under its own reference. The remittances are read in `order`."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    w = World(tmp_path, kind)
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60"), "20260301")
    w.remit([visit_paid("CB0000300C024", payer_ctl="PC300B")], "20260520")
    for day, ctl, other, plb in order:
        w.remit([visit_paid(other, who=OTHER, payer_ctl=ctl)], day, plb=plb)
    w.run("r1")
    rows = w.rows("signal='TAKEBACK' AND patient_control_number='CB0000300C024'")
    w.store.close()
    assert rows, "the take-back of C024 is listed"
    return json.loads(rows[0]["evidence"]).get("reference")


def test_hosts4_a_takeback_names_the_same_reference_whatever_order_its_remittances_were_read_in(tmp_path, kind):
    a = _takeback_reference(tmp_path / "a", kind, (_FIRST, _SECOND))
    b = _takeback_reference(tmp_path / "b", kind, (_SECOND, _FIRST))
    assert a == b, f"the item's proof names {a!r} when the first check is read first and {b!r} when the second is"


# ================================================================================================ money-8 and money-9
# fix6's 'paid first elsewhere' (states.paid_first_elsewhere): the fixtures of tests/test_paid_first_elsewhere.py.
from tests import ema_fixtures as F  # noqa: E402
from tests import test_ema_wiring as EW  # noqa: E402
from tests.test_paid_first_elsewhere import (STATE, TODAY, _by_claim, _carry, _claim, _ema, _env, _history, _host,  # noqa: E402,F401
                                             _svc)


@pytest.mark.parametrize("reason", ["WO", "FB", "J1"])
def test_money8_a_takeback_naming_the_claim_keeps_the_denial_work_whatever_its_reason(tmp_path, kind, reason, monkeypatch):
    """(reviewer) A recoupment naming claim 31 after the first payer's payment keeps the Medicaid denial as work whether
    the payer wrote it WO, FB or J1 (the ledger reads all three as takebacks naming a claim)."""
    s, lg = _host(tmp_path, kind, monkeypatch)
    try:
        _history(s)
        paid_on = _claim(s, 31, payer=STATE, carc="96")          # the state's Medicaid denies claim 31
        rows, ar = _ema(31)                                       # the first payer paid $92.18 on a paper check before
        rows.append(_carry(dt.date(2026, 5, 25)))
        EW.load(s, lg, tmp_path, rows, ar)
        # after the payment, a recoupment naming claim 31 on a later remittance (PLB)
        tk = EW.remit(s, trace="777000931", paid_on=(paid_on + dt.timedelta(days=10)).isoformat(), payer=STATE,
                      claims=[{"pcn": "ZZ09X0001C001", "lines": [(_svc(1).isoformat(), "99214", 150, 70, [("CO", "45", 80)])]}])
        s.conn.execute("INSERT INTO plb (transaction_key, reason_code, reference, amount_cents, payer_name, payment_date, trace_number) "
                       "VALUES (?,?,?,?,?,?,?)", (tk, reason, f"{reason}:1234567 {F.claim_id(31)}", 9218, STATE,
                                                  (paid_on + dt.timedelta(days=10)).isoformat(), "777000931"))
        s.conn.commit()
        EW.run(s, today=TODAY)
        f = _by_claim(s)[F.claim_id(31)]
        st = states.state_of(s.conn, f, today=TODAY)
        print(reason, st["work_state"], st.get("rule"))
        assert st["work_state"] == "work_now", f"a {reason} naming the claim after the first payment left it {st['work_state']} ({st.get('rule')})"
    finally:
        lg.close()
        s.close()


def test_money9_a_medicaid_denial_is_not_done_while_the_first_payer_paid_under_medicaids_rate(tmp_path, kind, monkeypatch):
    """(reviewer) Medicaid's rate is $70.00 and the first payer paid $50.00 (over half, under the rate): up to $20.00 is
    still Medicaid's to pay, and EMA shows $70.00 open on the line. The item is not done."""
    s, lg = _host(tmp_path, kind, monkeypatch)
    try:
        _history(s)                                   # Medicaid's usual 99214: $70.00
        _claim(s, 44, payer=STATE, carc="96")         # the state's Medicaid denies its copy of claim 44
        rows, ar = _ema(44, first_paid=50, share="open")   # the first payer paid $50.00 on a paper check first; $70.00 open
        rows.append(_carry(dt.date(2026, 5, 25)))
        EW.load(s, lg, tmp_path, rows, ar)
        EW.run(s, today=TODAY)
        f = _by_claim(s)[F.claim_id(44)]
        st = states.state_of(s.conn, f, today=TODAY)
        print(f["expected_cents"], f["shortfall_cents"], st["work_state"], st.get("rule"), (st.get("proof") or {}).get("text"))
        assert st["work_state"] != "done", ("Medicaid's $70.00 rate less the first payer's $50.00 leaves up to $20.00 owed, yet the "
                                            f"denial is done: {(st.get('proof') or {}).get('text')}")
    finally:
        lg.close()
        s.close()


# ================================================================================================ answers-5 (paid_proof)
# A claim-level never-answered item is not put done by a payment of one of its services made before its send.
def test_answers5_the_exports_item_for_a_resend_with_an_added_line_is_not_put_done_by_the_original_lines_payment(tmp_path, kind):
    """(reviewer) Anthem paid bill CB0000L04's C017 (99214, August 20). The bill went out again as C024 (September 1) with
    the 99214 and a forgotten 17110; EMA's weekly exports list C024 and nothing answers it by November 10. The item is
    not done by the 99214's payment made before C024 was even sent: the 17110's $80 stays work."""
    from tests.test_837_sends import _remits, _store, _visits, answer, clm837, send
    from tests.test_features import claim, svc
    from tests.test_workable import ema
    s = _store(tmp_path, kind)
    rates = [claim(600 + i, svc("17110", "200.00", "80.00", "80.00", "CAS*CO*45*120.00~")) for i in range(25)]
    v1 = [("99214", "223.65", "20260730")]
    v2 = v1 + [("17110", "200.00", "20260730")]
    send(s, tmp_path, [clm837("CB0000L04C017", v1)], "20260801")
    _remits(s, tmp_path, [answer("CB0000L04C017", dos="20260730")], "20260820")
    send(s, tmp_path, [clm837("CB0000L04C024", v2, freq="7")], "20260901")
    ema(s.conn, "CB0000L04C024", service_date="2026-07-30", bill_created="2026-07-31")
    ema(s.conn, "CB0000L04C024", cpt="17110", charges_cents=20000, service_date="2026-07-30", bill_created="2026-07-31")
    ema(s.conn, "CB0000L04C024", family="claim_status", claim_status="Submitted", claim_submission_date="2026-09-01",
        service_date="2026-07-30")
    s.conn.commit()
    _remits(s, tmp_path, rates + _visits(), "20261110")
    Detector(s, run_id="t1").run()
    f = dict(s.query("SELECT signal, work_state, state_basis, shortfall_cents, evidence FROM findings "
                     "WHERE patient_control_number='CB0000L04C024'")[0])
    print(f["signal"], f["work_state"], "|", f["state_basis"], "|", f["shortfall_cents"], json.loads(f["evidence"])["lines"])
    assert f["work_state"] != "done", f"the 17110 was never answered, yet the item is done: {f['state_basis']}"
    s.close()


# ================================================================================================ F1's own edges of each fix
def test_money1_the_data_tab_names_a_recoupment_of_a_payment_not_on_file(tmp_path, kind):
    """The $85.00 recoupment of money-1 is on the Data tab beside the reversals of payments not on file: one claim, the
    amount, the entry, and words that say a recoupment took it."""
    from remitwatch.insights import data_health
    w = World(tmp_path, kind)
    _recoup_not_on_file(w, f"WO:87654321 {BILL}C024", "85.00")
    w.run("r1", today="2026-09-20")
    got = {h["key"]: h for h in data_health(w.store.conn, "2026-08-03", "2026-09-20")}.get("reversal_not_on_file")
    assert got and not got["ok"], got
    assert (got["claims"], got["cents"], got["lines"], got["entries"], got["recouped_claims"], got["recouped_cents"]) == (1, 8500, 0, 1, 1, 8500)
    assert "recoupment the payer withheld from a later check ($85.00)" in got["detail"], got["detail"]
    w.store.close()


def test_money1_a_recoupment_of_a_payment_made_before_the_archive_begins_is_counted_as_expected(tmp_path, kind):
    """The claim's service is dated before the payer's first remittance on file: the payment it recoups was made before
    the archive begins. It is counted with the older ones (expected), not as a missing remittance."""
    w = World(tmp_path, kind)
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60"), "20260301")
    w.remit([visit_denied_line(f"{BILL}C024", carc="16", payer_ctl="PC300B", dos="20251110")], "20260415")
    w.remit([visit_paid("CB0000900C017", who=OTHER, payer_ctl="PC900")], "20260803",
            plb=f"PLB*1777777772*20261231*WO:87654321 {BILL}C024*85.00~")
    w.run("r1", today="2026-09-20")
    m = w.meta(REVERSALS_NOT_ON_FILE_META)
    assert (m["cents"], m["older_cents"], m["older_recouped_cents"], m["older_entries"], m["older_claims"]) == (0, 8500, 8500, 1, 1), m
    w.store.close()


def test_money1_a_recoupment_the_ledger_applied_is_not_counted(tmp_path, kind):
    """Control: a recoupment that took a payment on file is no gap."""
    w = World(tmp_path, kind)
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60"), "20260301")
    w.remit([visit_paid(f"{BILL}C024", payer_ctl="PC300B")], "20260520")
    w.remit([visit_paid("CB0000900C017", who=OTHER, payer_ctl="PC900")], "20260803",
            plb=f"PLB*1777777772*20261231*WO:87654321 {BILL}C024*117.60~")
    det = w.run("r1", today="2026-09-20")
    assert left_on(det, f"{BILL}C024") == 0
    m = w.meta(REVERSALS_NOT_ON_FILE_META)
    assert m["cents"] == 0 and m["older_cents"] == 0 and m["entries"] == 0, m
    w.store.close()


def test_money5_a_recoupment_larger_than_the_carried_balance_takes_the_rest_from_the_repayment(tmp_path, kind):
    """June: the payer reverses C024's $117.60 and pays it again at $40.00; the $77.60 it is owed is carried forward under
    its own number (FB naming no claim). August: it withholds $100.00 naming C024. $77.60 of it is that balance (the
    reversal already took it); the other $22.40 comes off the $40.00 re-payment."""
    w = World(tmp_path, kind)
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60"), "20260301")
    w.remit([visit_paid(f"{BILL}C024", payer_ctl="PC300B")], "20260520")
    w.remit([visit_reversed(f"{BILL}C024", payer_ctl="PC300B"), visit_paid(f"{BILL}C024", paid="40.00", payer_ctl="PC300C")], "20260610",
            plb="PLB*1777777772*20261231*FB:900000000000001*-77.60~")
    w.remit([visit_paid("CB0000900C017", who=OTHER, payer_ctl="PC900")], "20260803",
            plb=f"PLB*1777777772*20261231*WO:87654321 {BILL}C024*100.00~")
    det = w.run("r1", today="2026-09-20")
    assert left_on(det, f"{BILL}C024") == 4000 - 2240
    w.store.close()


def test_money5_a_carried_balance_excuses_one_recovery_only(tmp_path, kind):
    """The same June, then two recoupments of $77.60 naming C024 (August 3 and 10): the first recovers the carried
    balance; the second takes the $40.00 re-payment, and the $37.60 it could not apply is counted for the Data tab."""
    w = World(tmp_path, kind)
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60"), "20260301")
    w.remit([visit_paid(f"{BILL}C024", payer_ctl="PC300B")], "20260520")
    w.remit([visit_reversed(f"{BILL}C024", payer_ctl="PC300B"), visit_paid(f"{BILL}C024", paid="40.00", payer_ctl="PC300C")], "20260610",
            plb="PLB*1777777772*20261231*FB:900000000000001*-77.60~")
    w.remit([visit_paid("CB0000900C017", who=OTHER, payer_ctl="PC900")], "20260803",
            plb=f"PLB*1777777772*20261231*WO:87654321 {BILL}C024*77.60~")
    w.remit([visit_paid("CB0000901C017", who=OTHER, payer_ctl="PC901")], "20260810",
            plb=f"PLB*1777777772*20261231*WO:87654322 {BILL}C024*77.60~")
    det = w.run("r1", today="2026-09-20")
    assert left_on(det, f"{BILL}C024") == 0
    m = w.meta(REVERSALS_NOT_ON_FILE_META)
    assert m["recouped_cents"] + m["older_recouped_cents"] == 3760, m
    w.store.close()


def test_money2_a_share_another_second_payer_answered_since_is_not_listed(tmp_path, kind):
    """The supplement pays its $16.00 share, then recoups it; meanwhile another supplement (the right one) answered the
    service as second payer: the right payer was billed, so no item lists the first supplement's takeback."""
    w = World(tmp_path, kind)
    pcn = "CB0000300C017"
    _primary_and_share(w, pcn, "99214", "223.65", "80.00", "64.00", "16.00")
    w.remit([clm(pcn, "2", "223.65", "16.00", sv("99214", "223.65", "16.00", 1, "CAS*OA*23*207.65~"), payer_ctl="GQ1")], "20260601",
            payer="OTHERGAP SUPPLEMENT", payer_id="OGAP1")
    w.remit([visit_paid("CB0000900C017", who=OTHER, payer_ctl="GP9", paid="16.00")], "20260803",
            plb=f"PLB*1777777772*20261231*WO:5550001 {pcn}*16.00~", **GAP)
    w.run("r1", today="2026-09-20")
    assert w.rows("signal='TAKEBACK'") == [], brief(w.rows("signal='TAKEBACK'"))
    w.store.close()


def test_money2_the_share_item_says_who_took_it_and_what_to_do(tmp_path, kind):
    """The item of a second payer's share taken back says so: bill the patient, or dispute the takeback; its evidence marks
    the second payer."""
    w = World(tmp_path, kind)
    pcn = "CB0000300C017"
    _primary_and_share(w, pcn, "99214", "223.65", "80.00", "64.00", "16.00")
    w.remit([visit_paid("CB0000900C017", who=OTHER, payer_ctl="GP9", paid="16.00")], "20260803",
            plb=f"PLB*1777777772*20261231*WO:5550001 {pcn}*16.00~", **GAP)
    w.run("r1", today="2026-09-20")
    (r,) = w.rows("signal='TAKEBACK'")
    ev = json.loads(r["evidence"])
    assert ev["second_payer"] is True and ev["taken_back"]["cents"] == 1600
    assert "bill the patient, or dispute the takeback" in r["title"] and "second payer" in r["title"], r["title"]
    w.store.close()


def test_money6_the_rest_of_two_recoupments_is_on_their_own_listings(tmp_path, kind):
    """$600.00 and $550.00 withheld naming C024, whose only payment on file is $117.60: the service's item lists the
    $117.60, the $600.00 recoupment its whole amount and the $550.00 one the $432.40 left. Every dollar is on an item."""
    w = World(tmp_path, kind)
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60"), "20260301")
    w.remit([visit_paid(f"{BILL}C024", payer_ctl="PC300B")], "20260520")
    w.remit([visit_paid("CB0000900C017", who=OTHER, payer_ctl="PC900")], "20260803",
            plb=f"PLB*1777777772*20261231*WO:87654321 {BILL}C024*600.00~")
    w.remit([visit_paid("CB0000901C017", who=OTHER, payer_ctl="PC901")], "20260810",
            plb=f"PLB*1777777772*20261231*WO:87654322 {BILL}C024*550.00~")
    w.run("r1", today="2026-09-20")
    tb = w.rows("signal='TAKEBACK'")
    got = sorted((r["line_key"] is None, r["shortfall_cents"]) for r in tb)
    assert got == [(False, 11760), (True, 43240), (True, 60000)], brief(tb)
    part = next(r for r in tb if r["shortfall_cents"] == 43240)
    assert json.loads(part["evidence"])["not_applied_cents"] == 43240 and "$432.40 of it takes back no payment on file" in part["title"]
    w.store.close()


def test_hosts4_equal_recoupments_on_one_day_name_one_reference_whatever_the_order(tmp_path, kind):
    """Two equal recoupments ($58.80 each) of one $117.60 payment on two checks of the same day, under two references:
    the proof names the same reference whichever check was read first."""
    # (an item keeps the words of a reference that name a claim, ours or the insurer's number of one on file: returned.kept)
    first = ("20260803", "PCA900", "CB0000900C017", "PLB*1777777772*20261231*WO:PCA900 CB0000300C024*58.80~")
    second = ("20260803", "PCB901", "CB0000901C017", "PLB*1777777772*20261231*WO:PCB901 CB0000300C024*58.80~")
    a = _takeback_reference(tmp_path / "a", kind, (first, second))
    b = _takeback_reference(tmp_path / "b", kind, (second, first))
    assert a == b and a in ("PCA900 CB0000300C024", "PCB901 CB0000300C024"), (a, b)


@pytest.mark.parametrize("reason", ["CS", "72"])
def test_money8_a_recoupment_its_own_adjustment_cancels_leaves_the_denial_done(tmp_path, kind, reason, monkeypatch):
    """A WO naming claim 31 and, in the same remittance, a CS or 72 of the same amount naming it: they cancel (the ledger
    nets them), no money was taken, and the Medicaid denial stays done on the first payer's payment."""
    s, lg = _host(tmp_path, kind, monkeypatch)
    try:
        _history(s)
        paid_on = _claim(s, 31, payer=STATE, carc="96")
        rows, ar = _ema(31)
        rows.append(_carry(dt.date(2026, 5, 25)))
        EW.load(s, lg, tmp_path, rows, ar)
        on = (paid_on + dt.timedelta(days=10)).isoformat()
        tk = EW.remit(s, trace="777000931", paid_on=on, payer=STATE,
                      claims=[{"pcn": "ZZ09X0001C001", "lines": [(_svc(1).isoformat(), "99214", 150, 70, [("CO", "45", 80)])]}])
        for code, cents in (("WO", 9218), (reason, -9218)):
            s.conn.execute("INSERT INTO plb (transaction_key, reason_code, reference, amount_cents, payer_name, payment_date, trace_number) "
                           "VALUES (?,?,?,?,?,?,?)", (tk, code, f"{code}:1234567 {F.claim_id(31)}", cents, STATE, on, "777000931"))
        s.conn.commit()
        EW.run(s, today=TODAY)
        st = states.state_of(s.conn, _by_claim(s)[F.claim_id(31)], today=TODAY)
        assert (st["work_state"], st.get("rule")) == ("done", "paid_first_other_payer"), st
    finally:
        lg.close()
        s.close()


def test_money9_a_first_payment_under_medicaids_rate_with_nothing_open_in_ema_is_done(tmp_path, kind, monkeypatch):
    """The first payer paid $50.00 of Medicaid's $70.00 and EMA wrote the rest off (nothing open): nothing is left of
    Medicaid's share to recover, so the denial is done as before."""
    s, lg = _host(tmp_path, kind, monkeypatch)
    try:
        _history(s)
        _claim(s, 44, payer=STATE, carc="96")
        rows, ar = _ema(44, first_paid=50)                 # the rest written off (CO-B7): $0.00 open
        rows.append(_carry(dt.date(2026, 5, 25)))
        EW.load(s, lg, tmp_path, rows, ar)
        EW.run(s, today=TODAY)
        st = states.state_of(s.conn, _by_claim(s)[F.claim_id(44)], today=TODAY)
        assert (st["work_state"], st.get("rule")) == ("done", "paid_first_other_payer"), st
    finally:
        lg.close()
        s.close()


def test_money9_the_open_denial_names_what_medicaid_still_owes(tmp_path, kind, monkeypatch):
    """The money-9 case: its basis names the first payment and the $20.00 still Medicaid's to pay."""
    s, lg = _host(tmp_path, kind, monkeypatch)
    try:
        _history(s)
        _claim(s, 44, payer=STATE, carc="96")
        rows, ar = _ema(44, first_paid=50, share="open")
        rows.append(_carry(dt.date(2026, 5, 25)))
        EW.load(s, lg, tmp_path, rows, ar)
        EW.run(s, today=TODAY)
        st = states.state_of(s.conn, _by_claim(s)[F.claim_id(44)], today=TODAY)
        assert st["work_state"] == "work_now", st
        assert "Medicaid owes up to $20.00 as second payer ($70.00 open in EMA)" in st["state_basis"], st["state_basis"]
    finally:
        lg.close()
        s.close()


# ================================================================================================ residual: PLB/J1 in paid_proof
@pytest.mark.parametrize("reason", ["WO", "FB", "J1"])
def test_a_payment_a_recoupment_took_back_proves_nothing_paid(tmp_path, kind, reason):
    """C017's visit is denied (missing information); the corrected claim C024 is paid $117.60; the payer then answers the
    service again on C031 (a duplicate denial), and in August withholds the $117.60 naming C024 from a check that pays
    another patient. The ledger takes C024's payment back. No item of the service may be done on that payment: the
    takeback left it unpaid (next_fixes section 4: paid_proof saw reversals, not PLB or J1 takebacks)."""
    w = World(tmp_path, kind)
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60"), "20260301")
    w.remit([visit_denied_line(f"{BILL}C017", carc="16")], "20260415")
    w.remit([visit_paid(f"{BILL}C024", payer_ctl="PC300B")], "20260520")
    w.remit([visit_denied_line(f"{BILL}C031", carc="18", payer_ctl="PC300C")], "20260615")
    w.remit([visit_paid("CB0000900C017", who=OTHER, payer_ctl="PC900")], "20260803",
            plb=f"PLB*1777777772*20261231*{reason}:87654321 {BILL}C024*117.60~")
    det = w.run("r1", today="2026-09-20")
    assert left_on(det, f"{BILL}C024") == 0, "the ledger did not take the payment back"
    rows = w.rows(f"patient_control_number LIKE '{BILL}%' AND COALESCE(stale, 0) = 0")
    print(brief(rows), [(r["patient_control_number"], r["work_state"], r["state_basis"]) for r in rows])
    done = [(r["patient_control_number"], r["signal"], r["state_basis"]) for r in rows if r["work_state"] == "done"]
    assert not done, f"done on a payment the payer took back: {done}"
    assert any(r["work_state"] == "work_now" for r in rows), "the service the takeback left unpaid is on no work item"
    w.store.close()


MCD = {"payer": "KY MEDICAID", "payer_id": "MCDKY"}


@pytest.mark.parametrize("reason", ["WO", "J1"])
def test_a_takeback_on_an_item_of_its_own_is_not_worked_again_on_another_payers_denial(tmp_path, kind, reason):
    """(hand trace of the measurement) Medicaid denies the whole of claim C017 in April; Medicare, the first payer, pays
    its 99214 $117.60 in May, then withholds the $117.60 naming C017 from a June check that pays another patient. The
    takeback is a TAKEBACK item of Medicare's line (find out why, then dispute or bill the right payer). Medicaid's
    denial still rests on Medicare's answer: listing it as work (or as lost to its deadline) too would put the same
    service's money on two items. The ledger marks the takeback as listed on its own item (ledger_taken.listed) and the
    denial's proof names it."""
    w = World(tmp_path, kind)
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60"), "20260301", **KY)
    w.remit([clm(f"{BILL}C017", "4", "223.65", "0.00", sv("99214", "223.65", "0.00", 1, "CAS*CO*22*223.65~"), payer_ctl="PC300D")],
            "20260415", **MCD)
    w.remit([visit_paid(f"{BILL}C017", payer_ctl="PC300M")], "20260520", **KY)
    w.remit([visit_paid("CB0000900C017", who=OTHER, payer_ctl="PC900")], "20260615",
            plb=f"PLB*1777777772*20261231*{reason}:87654321 {BILL}C017*117.60~", **KY)
    det = w.run("r1", today="2026-09-20")
    assert left_on(det, f"{BILL}C017") == 0, "the ledger did not take the payment back"
    rows = w.rows(f"patient_control_number LIKE '{BILL}%' AND COALESCE(stale, 0) = 0")
    print(brief(rows), [(r["signal"], r["payer_group"], r["work_state"], r["state_basis"]) for r in rows])
    tb = [r for r in rows if r["signal"] == "TAKEBACK"]
    assert len(tb) == 1 and tb[0]["work_state"] == "work_now", "Medicare's takeback is its own work item"
    mcd = [r for r in rows if r["signal"] != "TAKEBACK" and "Medicaid" in (r["payer_group"] or "")]
    assert mcd, "Medicaid's denial is an item"
    for r in mcd:
        assert r["work_state"] == "done", f"Medicaid's denial is listed again ({r['work_state']}): {r['state_basis']}"
        assert "took" in (r["state_basis"] or "") and "back" in (r["state_basis"] or ""), r["state_basis"]
    listed = dict(w.store.conn.execute("SELECT line_key, listed FROM ledger_taken").fetchall())
    assert listed.get(tb[0]["line_key"]) == 1, f"the takeback is marked as listed on its own item: {listed}"
    w.store.close()


@pytest.mark.parametrize("wo,listing", [("517.60", True), ("467.60", False)])
def test_a_recoupment_listed_on_its_own_carries_what_it_took_from_a_claim_in_part(tmp_path, kind, wo, listing):
    """Medicaid denies the whole of claim C017 in April; Medicare, the first payer, pays its 99214 $117.60 and its 11102
    $450.00 in May, then withholds `wo` naming C017 from an August check that pays another patient. The ledger takes the
    11102's $450.00 and part of the 99214's payment: C017 is a claim the recoupment took from only in part, and a
    recoupment of $500 or more keeps its own listing at its whole amount (match it to the payer's letter), with no TAKEBACK
    line item beside it. That listing carries what it took: Medicaid's denial still rests on Medicare's payments (done, the
    takeback named), never the same money worked twice. A recoupment under $500 has no listing of its own: the service it
    left unpaid (the 11102, taken in full) is a TAKEBACK item of its own instead, whatever the amount (review B-1, the
    owner's decision 9: it was on no item), and Medicaid's denial rests on Medicare's payments the same way (done, the
    takeback named). The 99214, taken in part, is left $17.60 under what Medicare usually allows for it, so it is listed for
    that (the owner's decision of 23 Dec 2026; before it, a part taken was only counted): the two items ask for the whole
    $467.60, each dollar once."""
    w = World(tmp_path, kind)
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60"), "20260301", **KY)
    w.remit([clm(f"{BILL}C017", "4", "723.65", "0.00", sv("99214", "223.65", "0.00", 1, "CAS*CO*22*223.65~")
                 + sv("11102", "500.00", "0.00", 1, "CAS*CO*22*500.00~"), payer_ctl="PC300D")], "20260415", **MCD)
    w.remit([clm(f"{BILL}C017", "1", "723.65", "567.60", sv("99214", "223.65", "117.60", 1, "CAS*CO*45*106.05~", allowed="117.60")
                 + sv("11102", "500.00", "450.00", 1, "CAS*CO*45*50.00~", allowed="450.00"), payer_ctl="PC300M")], "20260520", **KY)
    w.remit([visit_paid("CB0000900C017", who=OTHER, payer_ctl="PC900")], "20260803",
            plb=f"PLB*1777777772*20261231*WO:87654321 {BILL}C017*{wo}~", **KY)
    w.run("r1", today="2026-09-20")
    rows = w.rows(f"COALESCE(stale, 0) = 0 AND (patient_control_number LIKE '{BILL}%' OR signal = 'TAKEBACK')")
    print(wo, brief(rows), [(r["signal"], r["work_state"], r["state_basis"]) for r in rows])
    lines = [r for r in rows if r["signal"] == "TAKEBACK" and r["line_key"]]
    if listing:
        assert not lines, "a claim taken from in part has no TAKEBACK line item beside the recoupment's own listing"
    else:
        assert sorted((r["procedure_code"], r["shortfall_cents"]) for r in lines) == [("11102", 45000), ("99214", 1760)], brief(lines)
    own = [r for r in rows if r["signal"] == "TAKEBACK" and not r["line_key"]]
    assert bool(own) is listing, brief(own)
    taken = {code: listed for code, listed in w.store.conn.execute(
        "SELECT l.procedure_code, t.listed FROM ledger_taken t JOIN lines l ON l.line_key = t.line_key")}
    assert taken == {"11102": 1, "99214": 1}, taken
    mcd = [r for r in rows if r["signal"] != "TAKEBACK" and "Medicaid" in (r["payer_group"] or "")]
    assert mcd, "Medicaid's denial is an item"
    assert all(r["work_state"] == "done" for r in mcd), [(r["work_state"], r["state_basis"]) for r in mcd]
    assert all("worked on its own takeback item" in (r["state_basis"] or "") for r in mcd), [r["state_basis"] for r in mcd]
    w.store.close()


def test_a_takeback_no_item_carries_leaves_the_payment_unmarked(tmp_path, kind):
    """The control of the test above: the payer answers the service again after its payment (a medical-necessity denial on
    another claim), so no TAKEBACK item carries the takeback (that answer is the work): the ledger leaves it unmarked and the
    payment proves nothing paid (test_a_payment_a_recoupment_took_back_proves_nothing_paid). (A duplicate denial restating
    the payment is no such answer since fx-ledger-r1-1: test_a_takeback_after_the_services_later_answer_is_not_lost_to_that_answers_window.)"""
    w = World(tmp_path, kind)
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60"), "20260301")
    w.remit([visit_paid(f"{BILL}C024", payer_ctl="PC300B")], "20260520")
    w.remit([visit_denied_line(f"{BILL}C031", carc="50", payer_ctl="PC300C")], "20260615")
    w.remit([visit_paid("CB0000900C017", who=OTHER, payer_ctl="PC900")], "20260803",
            plb=f"PLB*1777777772*20261231*WO:87654321 {BILL}C024*117.60~")
    w.run("r1", today="2026-09-20")
    rows = w.rows(f"patient_control_number LIKE '{BILL}%' AND COALESCE(stale, 0) = 0")
    assert not [r for r in rows if r["signal"] == "TAKEBACK"], "the payer's later denial is the work, not a TAKEBACK item"
    taken = w.store.conn.execute("SELECT taken_cents, listed FROM ledger_taken").fetchall()
    assert [tuple(t) for t in taken] == [(11760, 0)], taken
    w.store.close()


def _states_store(tmp_path, kind: str):
    """A store of either kind with EMA's tables and the derived tables, as tests/test_states.py's store."""
    from remitwatch import detect as D, ema_reports as er
    from tests import test_states as TS
    if kind == "file":
        return TS.new_store(str(tmp_path / "store.sqlite"))
    s = Store(":memory:", compact=True)
    er.ensure_schema(s.conn)
    D.ensure_schema(s.conn)
    s.conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES ('ema:key_salt', ?)", (TS.SALT_HEX,))
    s.conn.commit()
    return s


@pytest.mark.parametrize("taken,done", [(0, True), (3000, True), (7000, False), (11000, False)])
def test_paid_proof_counts_only_what_the_ledger_left_of_a_later_payment(tmp_path, kind, taken, done):
    """A denial of 99213 ($90.00 expected), then a later payment of the same line ($110.00). The ledger found a recoupment
    took `taken` of that payment (ledger_taken): what is left must still reach half of the expected amount to prove the
    denial paid; a payment taken back in full proves nothing."""
    from tests import test_states as TS
    s = _states_store(tmp_path, kind)
    try:
        tk0 = TS.denied(s)
        TS.item(s, line_key=TS.line_key(s, tk0), claim_key=f"{tk0}-0", transaction_key=tk0)
        tk1 = TS.remit(s, trace="T1", paid_on="2026-04-10", claims=[{"pcn": F.claim_id(1), "pccn": "PCN-A", "received": "2026-03-05",
                                                                    "lines": [TS.ln("99213", 150, 110, [("CO", "45", 40)], lcn="1")]}])
        s.conn.execute("CREATE TABLE IF NOT EXISTS ledger_taken (line_key TEXT PRIMARY KEY, taken_cents INTEGER, taken_on TEXT, "
                       "standing_cents INTEGER)")
        if taken:
            s.conn.execute("INSERT INTO ledger_taken VALUES (?,?,?,?)", (TS.line_key(s, tk1), taken, "2026-04-20", 11000 - taken))
        s.conn.commit()
        st = TS.state(s)
        print(taken, st["work_state"], st.get("rule"), st.get("state_basis"))
        assert (st["work_state"] == "done") is done, (taken, st["work_state"], st.get("state_basis"))
        if done:
            assert st["proof"]["cents"] == 11000 - taken, st["proof"]
    finally:
        s.close()


# ================================================================================================ residual: reversals under another company name
UMR_PAY = {"payer": "UNITED MEDICAL RESOURCES", "payer_id": "UMR01"}


@pytest.mark.parametrize("rev_payer,rev_ctl,paired", [
    ({"payer": "WAUSAU", "payer_id": "WAUS1"}, "PC300B", True),       # UMR's former name, the payer's own claim number
    ({"payer": "WAUSAU", "payer_id": "WAUS1"}, "PC300X", False),      # another claim number: another version's payment
    ({"payer": "AETNA", "payer_id": "AETN1"}, "PC300B", False),       # another company, whatever its claim number
])
def test_a_reversal_under_another_name_of_the_payers_company_pairs_by_its_claim_number(tmp_path, kind, rev_payer, rev_ctl, paired):
    """UMR pays C024 $117.60 under its own name and id; the payer later reverses it under 'WAUSAU' (UMR's former name) and
    another id. The ids never join, so before this the reversal stayed unpaired (counted as reversing a payment not on file)
    and the payment stood. The payer's own claim number and the amount pair them, within one payer company (next_fixes
    section 4: 27 such reversals on the real copy)."""
    w = World(tmp_path, kind)
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60"), "20260301", **UMR_PAY)
    w.remit([visit_paid(f"{BILL}C024", payer_ctl="PC300B")], "20260520", **UMR_PAY)
    w.remit([visit_reversed(f"{BILL}C024", payer_ctl=rev_ctl)], "20260610", **rev_payer)
    det = w.run("r1", today="2026-09-20")
    m = w.meta(REVERSALS_NOT_ON_FILE_META)
    print(rev_payer, rev_ctl, left_on(det, f"{BILL}C024"), m)
    if paired:
        assert left_on(det, f"{BILL}C024") == 0 and m["lines"] + m["older_lines"] == 0, (left_on(det, f"{BILL}C024"), m)
    else:
        assert left_on(det, f"{BILL}C024") == 11760 and m["lines"] + m["older_lines"] == 1, (left_on(det, f"{BILL}C024"), m)
    w.store.close()


# ================================================================================================ residual: takebacks on voided claims
@pytest.mark.parametrize("sends,listed", [
    ([("8", "20260615")], False),                       # the practice voided C024 after the payment: the takeback answers it
    ([("8", "20260615"), ("7", "20260615")], True),     # a void and a new claim the same day is a replacement, not a void
    ([("8", "20260501")], True),                        # a void sent before the payment: the payment came after it
])
def test_a_takeback_of_a_claim_the_practice_voided_is_no_work(tmp_path, kind, sends, listed):
    """Anthem pays C024 $117.60 on May 20; the practice sends C024 again as a void (837 frequency 8); in August Anthem
    recoups the $117.60 naming C024. The takeback is the payer's answer to the void: nothing to dispute or bill (next_fixes
    section 2: TAKEBACK items on voided claims). A void followed by a new claim the same day is a replacement and leaves
    the takeback listed; so does a void sent before the payment."""
    from tests.test_837_sends import clm837, send
    w = World(tmp_path, kind)
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60"), "20260301")
    send(w.store, tmp_path, [clm837(f"{BILL}C024", [("99214", "223.65", "20260401")])], "20260402")
    w.remit([visit_paid(f"{BILL}C024", payer_ctl="PC300B")], "20260520")
    for freq, day in sends:
        send(w.store, tmp_path, [clm837(f"{BILL}C024", [("99214", "223.65", "20260401")], freq=freq)], day)
    w.remit([visit_paid("CB0000900C017", who=OTHER, payer_ctl="PC900")], "20260803",
            plb=f"PLB*1777777772*20261231*WO:87654321 {BILL}C024*117.60~")
    det = w.run("r1", today="2026-09-20")
    assert left_on(det, f"{BILL}C024") == 0
    tb = w.rows("signal='TAKEBACK'")
    print(sends, brief(tb))
    assert bool(tb) is listed, brief(tb)
    w.store.close()


@pytest.mark.parametrize("status,charges,listed", [("Inactive/Voided", 0, False), ("Inactive/Voided", 22365, True),
                                                   ("Payment Pending", 0, True)])
def test_a_takeback_of_a_charge_ema_shows_voided_is_no_work(tmp_path, kind, status, charges, listed):
    """EMA's lines of the service show the charge voided (every line's status a void, the charges netting to nothing): the
    practice withdrew the charge, and the payer's recoupment of its payment is no work. A void status with the charge
    still on the line, or a zero charge under another status, is not enough (a status alone never closes or drops an item)."""
    from remitwatch import ema_reports as er
    w = World(tmp_path, kind)
    er.ensure_schema(w.store.conn)
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60"), "20260301")
    w.remit([visit_paid(f"{BILL}C024", payer_ctl="PC300B")], "20260520")
    w.remit([visit_paid("CB0000900C017", who=OTHER, payer_ctl="PC900")], "20260803",
            plb=f"PLB*1777777772*20261231*WO:87654321 {BILL}C024*117.60~")
    w.store.conn.execute("INSERT INTO ema_lines (link, svc, cpt, bill, claim_id, status, charges, ins_paid, balance) VALUES (?,?,?,?,?,?,?,?,?)",
                         (7001, "2026-04-01", "99214", BILL, f"{BILL}C024", status, charges, 0, 0))
    w.store.conn.commit()
    w.run("r1", today="2026-09-20")
    tb = w.rows("signal='TAKEBACK'")
    assert bool(tb) is listed, (status, charges, brief(tb))
    w.store.close()


# ================================================================================================ the fix round's review (fx-ledger-r1, r2)
# The two reviewers of F1 measured the branch on a private copy of the real store and wrote these failing tests with
# invented data ($S/tk/review/fx-ledger-r1-tests, fx-ledger-r2-tests). Each runs on both kinds of store.

# ------------------------------------------------------------------------------------------------ fx-ledger-r1-1
@pytest.mark.parametrize("today,open_", [("2028-07-10", True), ("2028-08-20", False)])
def test_a_takeback_after_the_services_later_answer_is_not_lost_to_that_answers_window(tmp_path, kind, today, open_):
    """(r1-1) Anthem pays C024's 99214 $117.60 on May 20, 2026; on June 15 it answers the service again on C031 as a
    duplicate (CO-18: a restatement of that payment); on August 3 it withholds the $117.60 naming C024 from a check that pays
    another patient. Anthem's window to dispute is two years from its remittance: the duplicate denial's closes on June 15,
    2028, the takeback's on August 3, 2028. On July 10, 2028 the $117.60 can still be disputed: no item of the service may
    be expired, and one must be work now. (Control: on August 20, 2028 both windows have closed and expired is right.)"""
    w = World(tmp_path, kind)
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60"), "20260301")
    w.remit([visit_paid(f"{BILL}C024", payer_ctl="PC300B")], "20260520")
    w.remit([visit_denied_line(f"{BILL}C031", carc="18", payer_ctl="PC300C")], "20260615")
    w.remit([visit_paid("CB0000900C017", who=OTHER, payer_ctl="PC900")], "20260803",
            plb=f"PLB*1777777772*20261231*WO:87654321 {BILL}C024*117.60~")
    w.run("r1", today=today)
    rows = w.rows(f"patient_control_number LIKE '{BILL}%' AND COALESCE(stale, 0) = 0")
    print(today, [(r["patient_control_number"], r["signal"], r["work_state"], r["appeal_deadline"], r["state_basis"]) for r in rows])
    if open_:
        assert not [r for r in rows if r["work_state"] == "expired"], (
            "the $117.60 Anthem took back on Aug 3, 2026 can be disputed until Aug 3, 2028, yet its item is lost to the "
            f"deadline of the earlier duplicate denial: {brief(rows)}")
        assert [r for r in rows if r["work_state"] == "work_now"], f"the takeback is on no work item: {brief(rows)}"
        dup = [r for r in rows if r["signal"] != "TAKEBACK"]
        assert dup and all(r["work_state"] == "done" and "worked on its own takeback item" in (r["state_basis"] or "") for r in dup), (
            "the restatement stays done, the takeback named on it: " + repr([(r["work_state"], r["state_basis"]) for r in dup]))
    else:
        assert not [r for r in rows if r["work_state"] in ("work_now", "waiting")], brief(rows)
    w.store.close()


@pytest.mark.parametrize("today,open_", [("2027-12-20", True), ("2028-02-20", False)])
def test_a_restatement_split_into_pieces_is_not_the_takebacks_work(tmp_path, kind, today, open_):
    """(r1-1, found by the hand trace of the real copy) Humana pays C024's 17000 $23.04 (the patient's $25.00 copay and a
    $12.13 contractual beside it) on May 20, 2026; five days later it restates the claim in pieces on its own lines, each
    paying nothing: the $23.04 payment marked B13, the $12.13 CO-45 and the $25.00 PR-3; on July 30 it withholds the $23.04
    naming C024. The pieces are one restatement of the payment, never the takeback's work: the TAKEBACK is listed within its
    own window (Humana's 18 months from July 30, 2026), the B13 restatement is done with the takeback named."""
    hum = {"payer": "HUMANA", "payer_id": "HUMAN"}
    pcn = f"{BILL}C024"
    w = World(tmp_path, kind)
    w.remit(clean_visits(1, 25, "17000", "60.64", "23.04"), "20260301", **hum)
    lcn = "REF*6R*1~"            # the payer keeps the line's control number on every piece of its restatement
    w.remit([clm(pcn, "1", "60.64", "23.04", sv("17000", "60.64", "23.04", 1, "CAS*PR*3*25.00~CAS*CO*45*12.13~") + lcn, payer_ctl="HU1")],
            "20260520", **hum)
    w.remit([clm(pcn, "1", "60.64", "0.00", sv("17000", "12.13", "0.00", 1, "CAS*CO*45*12.13~") + lcn + sv("17000", "23.04", "0.00", 1, "CAS*CO*B13*23.04~")
                 + lcn + sv("17000", "25.00", "0.00", 1, "CAS*PR*3*25.00~") + lcn, payer_ctl="HU1")], "20260525", **hum)
    w.remit([visit_paid("CB0000900C017", who=OTHER, payer_ctl="HU9")], "20260730",
            plb=f"PLB*1777777772*20261231*WO:87654321 {pcn}*23.04~", **hum)
    w.run("r1", today=today)
    rows = w.rows(f"patient_control_number LIKE '{BILL}%' AND COALESCE(stale, 0) = 0")
    print(today, [(r["signal"], r["work_state"], r["appeal_deadline"], r["state_basis"]) for r in rows])
    tb = [r for r in rows if r["signal"] == "TAKEBACK"]
    assert len(tb) == 1, f"the takeback of the restated payment is on no item of its own: {brief(rows)}"
    assert tb[0]["work_state"] == ("work_now" if open_ else "expired"), (tb[0]["work_state"], tb[0]["appeal_deadline"])
    for r in rows:
        if r["signal"] != "TAKEBACK":
            assert r["work_state"] == "done" and "worked on its own takeback item" in (r["state_basis"] or ""), (r["signal"], r["work_state"], r["state_basis"])
    w.store.close()


@pytest.mark.parametrize("today,open_", [("2028-06-01", True), ("2028-08-20", False)])
def test_the_denial_that_carries_a_takeback_keeps_the_takebacks_window(tmp_path, kind, today, open_):
    """(r1-1, the other way) Anthem denies C017's 99214 as not medically necessary on April 15, 2026; the corrected claim
    C024 is paid $117.60 on May 20; on August 3 Anthem withholds the $117.60 naming C024. The service is one item, Anthem's
    denial, with the takeback named on it. Its own window closes on April 15, 2028; the takeback's on August 3, 2028. On
    June 1, 2028 the item is not lost to the deadline (control: on August 20, 2028 both have closed)."""
    w = World(tmp_path, kind)
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60"), "20260301")
    w.remit([visit_denied_line(f"{BILL}C017", carc="50")], "20260415")
    w.remit([visit_paid(f"{BILL}C024", payer_ctl="PC300B")], "20260520")
    w.remit([visit_paid("CB0000900C017", who=OTHER, payer_ctl="PC900")], "20260803",
            plb=f"PLB*1777777772*20261231*WO:87654321 {BILL}C024*117.60~")
    w.run("r1", today=today)
    rows = w.rows(f"patient_control_number LIKE '{BILL}%' AND COALESCE(stale, 0) = 0")
    print(today, [(r["patient_control_number"], r["signal"], r["work_state"], r["appeal_deadline"], r["state_basis"]) for r in rows])
    assert not [r for r in rows if r["signal"] == "TAKEBACK"], "the payer's own denial carries the takeback: one item"
    den = [r for r in rows if r["patient_control_number"] == f"{BILL}C017"]
    assert len(den) == 1 and "taken_back" in json.loads(den[0]["evidence"] or "{}"), brief(den)
    if open_:
        assert den[0]["work_state"] == "work_now", (den[0]["work_state"], den[0]["appeal_deadline"], den[0]["state_basis"])
        assert den[0]["appeal_deadline"] >= "2028-08-03", (den[0]["appeal_deadline"], den[0]["deadline_basis"])
    else:
        assert den[0]["work_state"] == "expired", (den[0]["work_state"], den[0]["state_basis"])
    w.store.close()


@pytest.mark.parametrize("listed,words", [(1, "worked on its own takeback item"), (2, "worked on the payer's own denial of the service")])
def test_a_proof_names_where_the_takeback_of_its_payment_is_worked(tmp_path, kind, listed, words):
    """(r1-1) A later payment ($110.00) of a 99213 denial, which a recoupment took back in full since: worked on an item of
    its own (ledger_taken.listed 1) or on the payer's own denial of the service, which the payment had answered (listed 2:
    _taken_back_items' 'mine'). The denial rests on the payment, its proof naming the takeback and where it is worked."""
    from tests import test_states as TS
    s = _states_store(tmp_path, kind)
    try:
        tk0 = TS.denied(s)
        TS.item(s, line_key=TS.line_key(s, tk0), claim_key=f"{tk0}-0", transaction_key=tk0)
        tk1 = TS.remit(s, trace="T1", paid_on="2026-04-10", claims=[{"pcn": F.claim_id(1), "pccn": "PCN-A", "received": "2026-03-05",
                                                                    "lines": [TS.ln("99213", 150, 110, [("CO", "45", 40)], lcn="1")]}])
        s.conn.execute("CREATE TABLE IF NOT EXISTS ledger_taken (line_key TEXT PRIMARY KEY, taken_cents INTEGER, taken_on TEXT, "
                       "standing_cents INTEGER, listed INTEGER NOT NULL DEFAULT 0)")
        s.conn.execute("INSERT INTO ledger_taken VALUES (?,?,?,?,?)", (TS.line_key(s, tk1), 11000, "2026-04-20", 0, listed))
        s.conn.commit()
        st = TS.state(s)
        print(listed, st["work_state"], st.get("state_basis"))
        assert st["work_state"] == "done" and words in (st.get("state_basis") or ""), (st["work_state"], st.get("state_basis"))
    finally:
        s.close()


# ------------------------------------------------------------------------------------------------ fx-ledger-r1-3
def test_a_payment_medicare_withheld_by_j1_is_on_a_work_item_not_closed_on_the_supplements_coinsurance(tmp_path, kind):
    """(r1-3) Medicare pays C017's 99214 $117.60 (coinsurance $29.40); the supplement pays the $29.40, answering with claim
    status 1 and OA-23 for Medicare's payment; Medicare reverses and denies the 99214 (bundled); then reverses the denial
    and pays the 99214 again, withholding the new payment by a J1 of $117.60 naming the claim. Medicare's $117.60 has not
    arrived: it must be on a work item of Medicare (the denial or a TAKEBACK), never closed on the supplement's coinsurance
    as if another plan had paid as primary."""
    w = World(tmp_path, kind)
    pcn = f"{BILL}C017"
    w.remit(clean_visits(1, 25, "99214", "223.65", "147.00"), "20260301", **KY)
    w.remit([clm(pcn, "19", "223.65", "117.60", sv("99214", "223.65", "117.60", 1, "CAS*CO*45*76.65~CAS*PR*2*29.40~", allowed="147.00"),
                 payer_ctl="MC1")], "20260415", **KY)
    w.remit([clm(pcn, "1", "223.65", "29.40", sv("99214", "223.65", "29.40", 1, "CAS*CO*45*76.65~CAS*OA*23*117.60~", allowed="147.00"),
                 payer_ctl="GP1")], "20260425", **GAP)
    w.remit([clm(pcn, "22", "-223.65", "-117.60", sv("99214", "-223.65", "-117.60", -1, "CAS*CO*45*-76.65~CAS*PR*2*-29.40~",
                                                     allowed="-147.00"), payer_ctl="MC1"),
             clm(pcn, "1", "223.65", "0.00", sv("99214", "223.65", "0.00", 1, "CAS*CO*97*223.65~"), payer_ctl="MC2")], "20260520", **KY)
    w.remit([clm(pcn, "22", "-223.65", "0.00", sv("99214", "-223.65", "0.00", -1, "CAS*CO*97*-223.65~"), payer_ctl="MC2"),
             clm(pcn, "1", "223.65", "117.60", sv("99214", "223.65", "117.60", 1, "CAS*CO*45*76.65~CAS*PR*2*29.40~", allowed="147.00"),
                 payer_ctl="MC3"),
             visit_paid("CB0000900C017", who=OTHER, payer_ctl="PC900", paid="200.00")], "20260620",
            plb=f"PLB*1777777772*20261231*J1:{pcn}*117.60~", **KY)
    det = w.run("r1", today="2026-09-20")
    mcr = [l for l in det.lines if l["patient_control_number"] == pcn and l.get("claim_status_code") == "1" and (l.get("paid_cents") or 0) == 11760]
    assert mcr and all(det.standing.get(l["line_key"], 0) == 0 for l in mcr), "the ledger did not apply Medicare's J1"
    rows = w.rows(f"patient_control_number LIKE '{BILL}%' AND COALESCE(stale, 0) = 0")
    print([(r["signal"], r["payer_group"], r["work_state"], r["shortfall_cents"], r["state_basis"]) for r in rows])
    medicare = [r for r in rows if "Medicare" in (r["payer_group"] or "") and "Supplement" not in (r["payer_group"] or "")]
    assert [r for r in medicare if r["work_state"] in ("work_now", "waiting")], (
        "Medicare withheld its $117.60 re-payment (J1) and no Medicare item is work: " + repr(brief(rows)))
    assert not [r for r in medicare if r["work_state"] == "done" and "another plan" in (r["state_basis"] or "")], (
        "Medicare's denial is closed on the supplement's $29.40 coinsurance as another plan's answer: " + repr(brief(rows)))
    w.store.close()


@pytest.mark.parametrize("supplement_status", ["1", "2"])
def test_a_primarys_payment_taken_back_is_not_covered_by_the_supplements_share(tmp_path, kind, supplement_status):
    """(r1-3, _taken_back_items' cover) Medicare pays C017's 99214 $117.60; the supplement pays the $29.40 coinsurance (with
    claim status 1 and OA-23, or status 2); in August Medicare withholds its $117.60 naming C017 (WO). The supplement's
    share never pays the primary's part: Medicare's takeback is a TAKEBACK item, whatever status the supplement reported."""
    w = World(tmp_path, kind)
    pcn = f"{BILL}C017"
    w.remit(clean_visits(1, 25, "99214", "223.65", "147.00"), "20260301", **KY)
    w.remit([clm(pcn, "1", "223.65", "117.60", sv("99214", "223.65", "117.60", 1, "CAS*CO*45*76.65~CAS*PR*2*29.40~", allowed="147.00"),
                 payer_ctl="MC1")], "20260415", **KY)
    w.remit([clm(pcn, supplement_status, "223.65", "29.40", sv("99214", "223.65", "29.40", 1, "CAS*CO*45*76.65~CAS*OA*23*117.60~",
                                                               allowed="147.00"), payer_ctl="GP1")], "20260425", **GAP)
    w.remit([visit_paid("CB0000900C017", who=OTHER, payer_ctl="PC900", paid="200.00")], "20260803",
            plb=f"PLB*1777777772*20261231*WO:87654321 {pcn}*117.60~", **KY)
    w.run("r1", today="2026-09-20")
    tb = [r for r in w.rows(f"patient_control_number LIKE '{BILL}%' AND COALESCE(stale, 0) = 0") if r["signal"] == "TAKEBACK"]
    print(supplement_status, brief(tb))
    assert [(r["payer_name"], r["shortfall_cents"], r["work_state"]) for r in tb] == [("KY MEDICARE", 11760, "work_now")], brief(tb)
    w.store.close()


def test_a_supplements_status_1_answer_after_medicare_is_no_other_plans_primary_payment(tmp_path, kind):
    """(r1-3, paid_proof alone) Medicare paid C017's 99214, the supplement paid the coinsurance with claim status 1 and OA-23,
    then Medicare reversed its payment and denied the service (bundled). paid_proof never reads the supplement's $29.40 as
    another plan's primary payment ('another plan's answer and owes nothing'): it processed the claim after Medicare's.
    (The archive rule other_payer_paid_first reads it the same wrong way; that rule is not F1's: see the progress file's
    'Needs from others', need_status_1_supplement_not_primary.py.)"""
    w = World(tmp_path, kind)
    pcn = f"{BILL}C017"
    w.remit(clean_visits(1, 25, "99214", "223.65", "147.00"), "20260301", **KY)
    w.remit([clm(pcn, "19", "223.65", "117.60", sv("99214", "223.65", "117.60", 1, "CAS*CO*45*76.65~CAS*PR*2*29.40~", allowed="147.00"),
                 payer_ctl="MC1")], "20260415", **KY)
    w.remit([clm(pcn, "1", "223.65", "29.40", sv("99214", "223.65", "29.40", 1, "CAS*CO*45*76.65~CAS*OA*23*117.60~", allowed="147.00"),
                 payer_ctl="GP1")], "20260425", **GAP)
    w.remit([clm(pcn, "22", "-223.65", "-117.60", sv("99214", "-223.65", "-117.60", -1, "CAS*CO*45*-76.65~CAS*PR*2*-29.40~",
                                                     allowed="-147.00"), payer_ctl="MC1"),
             clm(pcn, "1", "223.65", "0.00", sv("99214", "223.65", "0.00", 1, "CAS*CO*97*223.65~"), payer_ctl="MC2")], "20260520", **KY)
    w.run("r1", today="2026-09-20")
    (f,) = [r for r in w.rows(f"patient_control_number LIKE '{BILL}%' AND COALESCE(stale, 0) = 0") if r["signal"] != "TAKEBACK"]
    fx = states.facts_of(w.store.conn, [f], today="2026-09-20")[f["finding_id"]]
    proof = states.paid_proof(fx)
    print(proof)
    assert not proof or proof["rule"] != "paid_before_other_payer", (
        f"the supplement's coinsurance (status 1, OA-23) is read as another plan's primary payment: {proof}")
    w.store.close()


@pytest.mark.parametrize("carc,group", [("23", "OA"), ("22", "OA"), ("22", "CO")])
def test_paid_proof_reads_a_status_1_answer_after_another_payer_as_a_second_payers_share(tmp_path, kind, carc, group):
    """(r1-3, the edges) The supplement's status-1 answer carries CARC 22 or 23 (OA or CO): never another plan's primary
    payment. Control below: another plan's status-1 payment with no such reason is one (two plans each taking itself for
    primary: the right one paid)."""
    w = World(tmp_path, kind)
    pcn = f"{BILL}C017"
    w.remit(clean_visits(1, 25, "99214", "223.65", "147.00"), "20260301", **KY)
    w.remit([clm(pcn, "1", "223.65", "29.40", sv("99214", "223.65", "29.40", 1, f"CAS*CO*45*76.65~CAS*{group}*{carc}*117.60~", allowed="147.00"),
                 payer_ctl="GP1")], "20260425", **GAP)
    w.remit([visit_denied_line(pcn, carc="97", payer_ctl="MC2")], "20260520", **KY)
    w.run("r1", today="2026-09-20")
    (f,) = [r for r in w.rows(f"patient_control_number LIKE '{BILL}%' AND COALESCE(stale, 0) = 0") if "Supplement" not in (r["payer_group"] or "")]
    proof = states.paid_proof(states.facts_of(w.store.conn, [f], today="2026-09-20")[f["finding_id"]])
    print(carc, group, proof)
    assert not proof or proof["rule"] != "paid_before_other_payer", proof
    w.store.close()


def test_paid_proof_control_another_plans_primary_payment_still_answers_the_denial(tmp_path, kind):
    """The control: another plan paid C017's 99214 as primary ($117.60, status 1, no CARC 22 or 23), then Anthem, which also
    took itself for primary, denied it: Anthem's denial is another plan's answer and owes nothing."""
    w = World(tmp_path, kind)
    pcn = f"{BILL}C017"
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60"), "20260301")
    w.remit([visit_paid(pcn, payer_ctl="AE1")], "20260425", payer="AETNA", payer_id="AETN1")
    w.remit([visit_denied_line(pcn, carc="97", payer_ctl="AN2")], "20260520")
    w.run("r1", today="2026-09-20")
    (f,) = [r for r in w.rows(f"patient_control_number LIKE '{BILL}%' AND COALESCE(stale, 0) = 0") if r["payer_name"] == "ANTHEM"]
    proof = states.paid_proof(states.facts_of(w.store.conn, [f], today="2026-09-20")[f["finding_id"]])
    print(proof)
    assert proof and proof["rule"] == "paid_before_other_payer", proof
    w.store.close()


# ------------------------------------------------------------------------------------------------ fx-ledger-r1-4
def test_emas_posting_of_a_payment_the_payer_took_back_does_not_close_the_duplicate_denial(tmp_path, kind):
    """(r1-4) $120.00 paid on the 17313; the replacement claim denied as a duplicate (OA-18); a WO of $120.00 naming the
    claim on a later check, which the detection run's ledger applied and listed on no item of its own (ledger_taken);
    EMA posted the payment and the contractual, never the takeback, so its line looks settled. Nothing pays the 17313
    now: the duplicate denial is not done on EMA's posting of the payment the payer took back."""
    import datetime as dt_
    from remitwatch import ema_ledger as el
    from tests import test_states as TS
    s = _states_store(tmp_path, kind)
    lg = el.Ledger.open(str(tmp_path / "ema_ledger.sqlite"))
    try:
        pcn = F.claim_id(1)
        tk1 = TS.remit(s, trace=F.check_no(1), paid_on="2026-03-20", claims=[{"pcn": pcn, "pccn": "PCN-A", "received": "2026-03-05",
                       "lines": [TS.ln("17313", 150, 120, [("CO", "45", 30)], lcn="1")]}])
        tk2 = TS.remit(s, trace=F.check_no(2), paid_on="2026-04-20", claims=[{"pcn": pcn, "pccn": "PCN-B", "received": "2026-04-05",
                       "freq": "7", "lines": [TS.ln("17313", 150, 0, [("OA", "18", 150)], lcn="1")]}])
        TS.item(s, signal="DENIED_DUPLICATE_UNPAID", carc="18", procedure_code="17313", billed_code="17313", payment_date="2026-04-20",
                charge_cents=15000, expected_cents=12000, shortfall_cents=12000, line_key=TS.line_key(s, tk2), claim_key=f"{tk2}-0",
                transaction_key=tk2)
        TS.remit(s, trace=F.check_no(3), paid_on="2026-05-20", claims=[{"pcn": F.claim_id(9), "lines": [TS.ln("99213", 150, 90, [("CO", "45", 60)])]}],
                 plb=[("WO", f"WO:7777 {pcn}", 120)])
        s.conn.execute("CREATE TABLE IF NOT EXISTS ledger_taken (line_key TEXT PRIMARY KEY, taken_cents INTEGER, taken_on TEXT, "
                       "standing_cents INTEGER, listed INTEGER NOT NULL DEFAULT 0)")
        s.conn.execute("INSERT INTO ledger_taken VALUES (?,?,?,?,0)", (TS.line_key(s, tk1), 12000, "2026-05-20", 0))
        s.conn.commit()
        TS.load(s, lg, tmp_path, [TS.charge(F.link_no(1), cpt="17313"),
                                  TS.pay(F.link_no(1), F.check_no(1), 120, cpt="17313", posted=dt_.date(2026, 3, 21)),
                                  TS.adj(F.link_no(1), "CO-45", 30, cpt="17313", contractual=True, posted=dt_.date(2026, 3, 21)),
                                  TS.later(posted=dt_.date(2026, 6, 1))])
        st = TS.state(s, today="2026-06-10")
        print(st["work_state"], st.get("rule"), "|", st.get("state_basis"))
        assert st["work_state"] != "done", ("the payer took back the $120.00 it paid (PLB WO naming the claim) and nothing pays the "
                                            f"17313 now, yet the duplicate denial is done: {st.get('rule')}: {st.get('state_basis')}")
        # the same takeback worked on an item of its own: the denial rests on the payment again, the takeback named
        s.conn.execute("UPDATE ledger_taken SET listed = 1")
        s.conn.commit()
        st = TS.state(s, today="2026-06-10")
        print(st["work_state"], st.get("rule"), "|", st.get("state_basis"))
        assert st["work_state"] == "done" and "worked on its own takeback item" in (st.get("state_basis") or ""), (
            st["work_state"], st.get("state_basis"))
    finally:
        lg.close()
        s.close()


# ------------------------------------------------------------------------------------------------ fx-ledger-r2-1 (money-6)
def _paid_600(w: World, pcn: str) -> None:
    w.remit(clean_visits(1, 25, "17311", "1400.00", "600.00"), "20260301")
    w.remit([visit_paid(pcn, paid="600.00", code="17311", charge="1400.00", payer_ctl="PC300B")], "20260520")


def test_a_carried_balance_recovered_naming_the_claim_is_not_listed_again_beside_its_denial(tmp_path, kind):
    """(r2-1) May 20: Anthem pays C024's 17311 $600.00. June 10: it reverses that payment and denies the service again
    (CO-50), and the claim's -$600.00 is carried forward under the claim's own id (FB naming C024). August 3: it withholds
    $600.00 naming C024 (WO). The denial lists the $600.00; the ledger nets the FB and the WO (the reversal took the payment).
    Listing the WO as 'Overpayment recovery of $600.00 withheld' too puts the same money on two items."""
    pcn = f"{BILL}C024"
    w = World(tmp_path, kind)
    _paid_600(w, pcn)
    w.remit([visit_reversed(pcn, paid="600.00", code="17311", charge="1400.00", payer_ctl="PC300B"),
             visit_denied_line(pcn, carc="50", code="17311", charge="1400.00", payer_ctl="PC300C")], "20260610",
            plb=f"PLB*1777777772*20261231*FB:{pcn}*-600.00~")
    w.remit([visit_paid("CB0000900C017", who=OTHER, payer_ctl="PC900")], "20260803",
            plb=f"PLB*1777777772*20261231*WO:87654321 {pcn}*600.00~")
    w.run("r1", today="2026-09-20")
    rows = w.rows("COALESCE(stale, 0) = 0")
    mine = [r for r in rows if r["patient_control_number"] == pcn]
    own = [r for r in rows if r["signal"] == "TAKEBACK" and not r["line_key"]]
    print("items on the claim:", brief(mine), "| recoupment listings:", brief(own))
    assert any(r["signal"] != "TAKEBACK" and (r["shortfall_cents"] or 0) >= 60000 for r in mine), "the denial lists the $600.00"
    assert own == [], f"the WO's listing puts the denial's $600.00 on a second item: {brief(own)}"
    w.store.close()


def test_a_recoupment_its_own_adjustment_cancels_in_the_same_remittance_is_not_listed(tmp_path, kind):
    """(r2-1) August 3: Anthem's remittance holds a WO of $600.00 naming C024 and a CS of -$600.00 naming C024: they cancel,
    and nothing was withheld. No 'Overpayment recovery of $600.00 withheld' item."""
    pcn = f"{BILL}C024"
    w = World(tmp_path, kind)
    _paid_600(w, pcn)
    w.remit([visit_paid("CB0000900C017", who=OTHER, payer_ctl="PC900")], "20260803",
            plb=f"PLB*1777777772*20261231*WO:87654321 {pcn}*600.00~PLB*1777777772*20261231*CS:87654321 {pcn}*-600.00~")
    det = w.run("r1", today="2026-09-20")
    own = [r for r in w.rows("COALESCE(stale, 0) = 0") if r["signal"] == "TAKEBACK"]
    print("standing", left_on(det, pcn), brief(own))
    assert left_on(det, pcn) == 60000, "nothing was withheld: the payment stands"
    assert own == [], f"a recoupment its own adjustment cancelled is listed as money withheld: {brief(own)}"
    w.store.close()


def test_a_recoupment_its_adjustment_cancels_in_part_is_listed_at_what_it_withheld(tmp_path, kind):
    """(r2-1, the edge) A WO of $600.00 and a CS of -$100.00 naming C024, whose only answer on file is a denial: the payer
    withheld $500.00 net, and no payment on file shows what it took. The listing carries the $500.00, not the $600.00."""
    pcn = f"{BILL}C024"
    w = World(tmp_path, kind)
    w.remit(clean_visits(1, 25, "17311", "1400.00", "600.00"), "20260301")
    w.remit([visit_denied_line(pcn, carc="16", code="17311", charge="1400.00", payer_ctl="PC300B")], "20260520")
    w.remit([visit_paid("CB0000900C017", who=OTHER, payer_ctl="PC900")], "20260803",
            plb=f"PLB*1777777772*20261231*WO:87654321 {pcn}*600.00~PLB*1777777772*20261231*CS:87654321 {pcn}*-100.00~")
    w.run("r1", today="2026-09-20")
    own = [r for r in w.rows("COALESCE(stale, 0) = 0") if r["signal"] == "TAKEBACK"]
    print(brief(own))
    assert [r["shortfall_cents"] for r in own] == [50000], brief(own)
    assert "$500.00 of it takes back no payment on file" in own[0]["title"], own[0]["title"]
    w.store.close()


def test_a_recoupment_the_same_remittances_reversal_reports_is_not_listed_again(tmp_path, kind):
    """(r2-1, the edge) Anthem pays C024's 17311 $600.00 on May 20; on August 3 one remittance reverses that payment and
    lists a WO of $600.00 naming C024: the same money twice (the ledger takes it once, by the reversal). No 'Overpayment
    recovery of $600.00 withheld' listing beside it."""
    pcn = f"{BILL}C024"
    w = World(tmp_path, kind)
    _paid_600(w, pcn)
    w.remit([visit_reversed(pcn, paid="600.00", code="17311", charge="1400.00", payer_ctl="PC300B"),
             visit_paid("CB0000900C017", who=OTHER, payer_ctl="PC900", paid="1200.00")], "20260803",
            plb=f"PLB*1777777772*20261231*WO:87654321 {pcn}*600.00~")
    det = w.run("r1", today="2026-09-20")
    own = [r for r in w.rows("COALESCE(stale, 0) = 0") if r["signal"] == "TAKEBACK" and not r["line_key"]]
    print(left_on(det, pcn), brief(own))
    assert left_on(det, pcn) == 0, "the reversal took the payment"
    assert own == [], brief(own)
    w.store.close()


# ------------------------------------------------------------------------------------------------ fx-ledger-r2-2 (voids)
@pytest.mark.parametrize("voided", ["second_payers_claim", "the_paid_claim"])
def test_a_void_of_another_payers_claim_of_the_bill_does_not_drop_the_primarys_takeback(tmp_path, kind, voided):
    """(r2-2) Anthem (primary) pays C017's 99214 $117.60 on May 20. The practice bills the supplement on C024 (June 1),
    then voids C024 (June 15: the wrong second payer), and sends nothing later. In August Anthem withholds the $117.60
    naming C017. Anthem's claim was never voided: its recoupment is a takeback to work. The control voids C017 itself
    (Anthem's claim), which reads as the practice withdrawing the charge."""
    from tests.test_837_sends import clm837, send
    gap837 = ("TESTGAP SUPPLEMENT", "TGAP1")
    v = [("99214", "223.65", "20260401")]
    w = World(tmp_path, kind)
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60"), "20260301")
    send(w.store, tmp_path, [clm837(f"{BILL}C017", v)], "20260402")
    w.remit([visit_paid(f"{BILL}C017", payer_ctl="PC300B")], "20260520")
    if voided == "second_payers_claim":
        send(w.store, tmp_path, [clm837(f"{BILL}C024", v, payer=gap837)], "20260601")
        send(w.store, tmp_path, [clm837(f"{BILL}C024", v, payer=gap837, freq="8")], "20260615")
    else:
        send(w.store, tmp_path, [clm837(f"{BILL}C017", v, freq="8")], "20260615")
    w.remit([visit_paid("CB0000900C017", who=OTHER, payer_ctl="PC900")], "20260803",
            plb=f"PLB*1777777772*20261231*WO:87654321 {BILL}C017*117.60~")
    det = w.run("r1", today="2026-09-20")
    assert left_on(det, f"{BILL}C017") == 0, "the ledger took Anthem's payment back"
    tb = w.rows("signal='TAKEBACK'")
    print(voided, brief(tb))
    if voided == "second_payers_claim":
        assert sum(r["shortfall_cents"] or 0 for r in tb) == 11760, (
            f"Anthem took back its $117.60 and only the supplement's claim was voided; no item lists the takeback: {brief(tb)}")
    else:
        assert tb == [], brief(tb)
    w.store.close()


def test_a_send_to_another_payer_after_the_void_does_not_undo_the_void(tmp_path, kind):
    """(r2-2, the mirror) Anthem pays C017's 99214 $117.60 on May 20; the practice voids C017 (June 15), then bills the
    supplement on C024 (July 1). In August Anthem withholds the $117.60 naming C017: Anthem's claim stays voided (the send
    to the supplement replaces nothing of Anthem's), so the takeback answers the void and is no work."""
    from tests.test_837_sends import clm837, send
    gap837 = ("TESTGAP SUPPLEMENT", "TGAP1")
    v = [("99214", "223.65", "20260401")]
    w = World(tmp_path, kind)
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60"), "20260301")
    send(w.store, tmp_path, [clm837(f"{BILL}C017", v)], "20260402")
    w.remit([visit_paid(f"{BILL}C017", payer_ctl="PC300B")], "20260520")
    send(w.store, tmp_path, [clm837(f"{BILL}C017", v, freq="8")], "20260615")
    send(w.store, tmp_path, [clm837(f"{BILL}C024", v, payer=gap837)], "20260701")
    w.remit([visit_paid("CB0000900C017", who=OTHER, payer_ctl="PC900")], "20260803",
            plb=f"PLB*1777777772*20261231*WO:87654321 {BILL}C017*117.60~")
    det = w.run("r1", today="2026-09-20")
    assert left_on(det, f"{BILL}C017") == 0
    tb = w.rows("signal='TAKEBACK'")
    assert tb == [], brief(tb)
    w.store.close()


# ------------------------------------------------------------------------------------------------ fx-ledger-r2-3 (money-9)
@pytest.mark.parametrize("first_paid,done", [(10.00, False), (120.00, True)])
def test_a_medicaid_denial_with_no_expected_amount_needs_half_its_charges_paid_first(tmp_path, kind, monkeypatch, first_paid, done):
    """(r2-3) Medicaid denies claim 44's 99214 ($150.00 charged). The first payer paid `first_paid` on a paper check before,
    and EMA shows the rest of the charge open (nothing written off). Nothing on file says what the item should bring (its
    expected amount and size are $0.00, as on a code no payer history prices). $10.00 is far under half of the $150.00
    charged: the denial is not settled. $120.00 is over half (control: done)."""
    s, lg = _host(tmp_path, kind, monkeypatch)
    try:
        _history(s)
        _claim(s, 44, payer=STATE, carc="96")
        rows, ar = _ema(44, first_paid=first_paid, share="open")
        rows.append(_carry(dt.date(2026, 5, 25)))
        EW.load(s, lg, tmp_path, rows, ar)
        EW.run(s, today=TODAY)
        f = dict(_by_claim(s)[F.claim_id(44)], expected_cents=0, shortfall_cents=0)
        st = states.state_of(s.conn, f, today=TODAY)
        print(first_paid, st["work_state"], st.get("rule"), (st.get("proof") or {}).get("text"))
        assert (st["work_state"] == "done") is done, (
            f"the first payer paid ${first_paid:.2f} of a $150.00 charge, EMA shows the rest open, and nothing says what the "
            f"item should bring: work_state {st['work_state']} ({st.get('rule')}): {(st.get('proof') or {}).get('text')}")
    finally:
        lg.close()
        s.close()


# ------------------------------------------------------------------------------------------------ fx-ledger-r2-5 (money-2)
AARP = {"payer": "AARP MEDICARE SUPPLEMENT", "payer_id": "AARP1"}       # another carrier, another payer group


@pytest.mark.parametrize("order", ["other_paid_first", "other_paid_after"])
def test_a_share_another_second_payer_already_paid_is_a_double_payment_not_listed(tmp_path, kind, order):
    """(r2-5) Medicare pays C017's 99214 $64.00 (coinsurance $16.00, April 15). The patient's two supplements both pay the
    $16.00 share (one on April 20, the other on April 25), and in August the test supplement recoups its $16.00 naming
    C017. The coinsurance is still paid by the other supplement: nothing to bill or dispute, whichever paid first."""
    w = World(tmp_path, kind)
    pcn = f"{BILL}C017"
    w.remit(clean_visits(1, 25, "99214", "223.65", "80.00"), "20260301", **KY)
    w.remit([clm(pcn, "1", "223.65", "64.00", sv("99214", "223.65", "64.00", 1, "CAS*CO*45*143.65~CAS*PR*2*16.00~", allowed="80.00"),
                 payer_ctl="MC1")], "20260415", **KY)

    def share(ctl):
        return [clm(pcn, "2", "223.65", "16.00", sv("99214", "223.65", "16.00", 1, "CAS*OA*23*207.65~"), payer_ctl=ctl)]
    if order == "other_paid_first":
        w.remit(share("AA1"), "20260420", **AARP)
        w.remit(share("GP1"), "20260425", **GAP)
    else:
        w.remit(share("GP1"), "20260420", **GAP)
        w.remit(share("AA1"), "20260425", **AARP)
    w.remit([visit_paid("CB0000900C017", who=OTHER, payer_ctl="GP9", paid="16.00")], "20260803",
            plb=f"PLB*1777777772*20261231*WO:5550001 {pcn}*16.00~", **GAP)
    w.run("r1", today="2026-09-20")
    tb = w.rows("signal='TAKEBACK'")
    print(order, brief(tb))
    assert tb == [], (f"the other supplement's $16.00 still pays the coinsurance ({order}); the test supplement's recovery of "
                      f"its double payment is listed as work: {brief(tb)}")
    w.store.close()


# ------------------------------------------------------------------------------------------------ fx-ledger-r2-6 (answers-5)
def test_a_resend_paid_in_full_since_its_send_is_done_though_it_bills_a_zero_dollar_line(tmp_path, kind):
    """(r2-6) Bill CB0000L05: C017 (99214 and a $0.00 99024) sent August 1; the replacement C024 (the same two lines) sent
    September 1; Anthem answers C017 on September 20, after C024 went out: 99214 paid $117.60 in full, 99024 $0.00 (a
    post-operative visit no payer pays). EMA's exports list C024 and nothing answers C024 itself by November 10. The
    whole visit is paid since the resend: an item for C024 must not be work."""
    from tests.test_837_sends import _remits, _store, _visits, clm837, send
    from tests.test_features import claim, svc
    from tests.test_workable import ema
    s = _store(tmp_path, kind)
    v = [("99214", "223.65", "20260730"), ("99024", "0.00", "20260730")]
    send(s, tmp_path, [clm837("CB0000L05C017", v)], "20260801")
    send(s, tmp_path, [clm837("CB0000L05C024", v, freq="7")], "20260901")
    answer = ("CLP*CB0000L05C017*1*223.65*117.60*0.00*12*PL05C017*11~NM1*QC*1*SAMPLE*PAT****MI*W0L05C00~"
              "NM1*82*2*TEST PROVIDER*****XX*1777777772~DTM*232*20260730~"
              + svc("99214", "223.65", "117.60", "117.60", "CAS*CO*45*106.05~", dos="20260730")
              + svc("99024", "0.00", "0.00", None, "", dos="20260730"))
    _remits(s, tmp_path, [answer], "20260920")
    ema(s.conn, "CB0000L05C024", service_date="2026-07-30", bill_created="2026-07-31")
    ema(s.conn, "CB0000L05C024", cpt="99024", charges_cents=0, service_date="2026-07-30", bill_created="2026-07-31")
    ema(s.conn, "CB0000L05C024", family="claim_status", claim_status="Submitted", claim_submission_date="2026-09-01",
        service_date="2026-07-30")
    s.conn.commit()
    _remits(s, tmp_path, [claim(600 + i, svc("17110", "200.00", "80.00", "80.00", "CAS*CO*45*120.00~")) for i in range(25)] + _visits(),
            "20261110")
    Detector(s, run_id="t1").run()
    rows = [dict(r) for r in s.query("SELECT signal, work_state, state_basis, shortfall_cents, evidence FROM findings "
                                     "WHERE patient_control_number LIKE 'CB0000L05%' AND COALESCE(stale,0)=0")]
    for r in rows:
        print(r["signal"], r["work_state"], "|", r["state_basis"], "|", r["shortfall_cents"])
    assert all(r["work_state"] != "work_now" for r in rows), [(r["signal"], r["work_state"], r["state_basis"]) for r in rows]
    s.close()


@pytest.mark.parametrize("lines,zero", [
    ([["99024", "2026-07-30", 0, None], ["99214", "2026-07-30", 22365, 11760]], {("2026-07-30", "99024")}),
    ([["99024", "2026-07-30", None, None]], set()),             # a charge not known is not a $0.00 charge
    ([["2026-07-30", "99024", 0]], set()),                      # the exports' [date, code, ...] shape says nothing of a charge
    ([{"cpt": "99024", "svc": "2026-07-30", "charges": 0}, {"cpt": "99214", "svc": "2026-07-30", "charges": 22365}], {("2026-07-30", "99024")}),
])
def test_the_services_a_claim_item_bills_at_nothing(lines, zero):
    """(r2-6) Which services a claim-level item bills at $0.00 (states._zero_billed): only a known charge of nothing."""
    assert states._zero_billed({"evidence": json.dumps({"lines": lines}), "service_date": "2026-07-30"}) == zero


# ------------------------------------------------------------------------------------------------ fx-ledger-r2-7 (money-1)
@pytest.mark.parametrize("claim", ["on_file_denied", "not_on_file"])
def test_a_small_recoupment_naming_a_claim_id_no_remittance_answers_is_counted(tmp_path, kind, claim):
    """(r2-7) Anthem withholds $85.00 from an August check, its reference 'WO:87654321 <claim id>'. The control names claim
    C024, whose only answer on file is a denial (money-1's case). The other names CB0000777C017, a claim of the practice no
    remittance on file answers (paid and recouped outside the archive): the $85.00 withheld is on no item and must be in
    the Data tab's count."""
    w = World(tmp_path, kind)
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60"), "20260301")
    w.remit([visit_denied_line(f"{BILL}C024", carc="16", payer_ctl="PC300B")], "20260415")
    named = f"{BILL}C024" if claim == "on_file_denied" else "CB0000777C017"
    w.remit([visit_paid("CB0000900C017", who=OTHER, payer_ctl="PC900")], "20260803",
            plb=f"PLB*1777777772*20261231*WO:87654321 {named}*85.00~")
    w.run("r1", today="2026-09-20")
    tb = sum(r["shortfall_cents"] or 0 for r in w.rows("signal='TAKEBACK'"))
    m = w.meta(REVERSALS_NOT_ON_FILE_META) or {}
    print(claim, "TAKEBACK", tb, "| counted", m)
    assert tb >= 8500 or _not_on_file_counted(w) >= 8500, f"Anthem withheld $85.00 naming {named}; no item and no Data-tab count holds it ({m})"
    if claim == "not_on_file":
        assert m.get("recouped_claims", 0) + m.get("older_recouped_claims", 0) == 1, m
    w.store.close()


# ------------------------------------------------------------------------------------------------ fx-ledger-r2-8 (money-5)
WHO_B = "OAK*CY****MI*W55500404"


def test_one_carried_balance_excuses_no_more_than_it_carried_over_two_reversed_claims(tmp_path, kind):
    """(r2-8) May 20: Anthem pays claim A and claim B $117.60 each. June 10: one remittance reverses both (no re-payment),
    pays another patient, and carries $50.00 forward under its own number (FB naming no claim). July 1: Anthem pays A and B
    again ($117.60 each, the same claim ids). August 3: it withholds $117.60 naming A and $117.60 naming B. Of the $235.20
    withheld, at most the $50.00 carried in June recovers a balance; the other $185.20 takes back the July payments, so
    at most $50.00 of them still stands."""
    a, b = "CB0000300C024", "CB0000400C024"
    w = World(tmp_path, kind)
    w.remit(clean_visits(1, 25, "99214", "223.65", "117.60"), "20260301")
    w.remit([visit_paid(a, payer_ctl="PA1"), visit_paid(b, who=WHO_B, payer_ctl="PB1")], "20260520")
    w.remit([visit_reversed(a, payer_ctl="PA1"), visit_reversed(b, who=WHO_B, payer_ctl="PB1"),
             visit_paid("CB0000900C017", who=OTHER, payer_ctl="PC900", paid="185.20")], "20260610",
            plb="PLB*1777777772*20261231*FB:900000000000001*-50.00~")
    w.remit([visit_paid(a, payer_ctl="PA2"), visit_paid(b, who=WHO_B, payer_ctl="PB2")], "20260701")
    w.remit([visit_paid("CB0000901C017", who=OTHER, payer_ctl="PC901")], "20260803",
            plb=f"PLB*1777777772*20261231*WO:87654321 {a}*117.60~PLB*1777777772*20261231*WO:87654322 {b}*117.60~")
    det = w.run("r1", today="2026-09-20")
    stands = left_on(det, a) + left_on(det, b)
    print("standing A", left_on(det, a), "B", left_on(det, b))
    assert stands == 5000, (f"June carried $50.00 forward, yet ${stands / 100:.2f} of the July payments the August recoupments "
                            "took back still stands as paid")
    w.store.close()


def test_one_carried_balance_shared_by_two_reversed_claims_is_used_in_one_order_whatever_the_reading_order(tmp_path, kind):
    """(r2-8, the order) The same two claims, read in the other order: the $50.00 carried budget goes to the same claim
    (the first by claim id), whatever order the remittances' claims came in."""
    a, b = "CB0000300C024", "CB0000400C024"
    got = []
    for order in ((a, b), (b, a)):
        sub = tmp_path / ("ab" if order[0] == a else "ba")
        sub.mkdir()
        w = World(sub, kind)
        who = {a: "ELM*BO****MI*W55500302", b: WHO_B}
        w.remit(clean_visits(1, 25, "99214", "223.65", "117.60"), "20260301")
        w.remit([visit_paid(x, who=who[x], payer_ctl=f"P{x[-4:]}1") for x in order], "20260520")
        w.remit([visit_reversed(x, who=who[x], payer_ctl=f"P{x[-4:]}1") for x in order]
                + [visit_paid("CB0000900C017", who=OTHER, payer_ctl="PC900", paid="185.20")], "20260610",
                plb="PLB*1777777772*20261231*FB:900000000000001*-50.00~")
        w.remit([visit_paid(x, who=who[x], payer_ctl=f"P{x[-4:]}2") for x in order], "20260701")
        w.remit([visit_paid("CB0000901C017", who=OTHER, payer_ctl="PC901")], "20260803",
                plb="".join(f"PLB*1777777772*20261231*WO:8765432{i} {x}*117.60~" for i, x in enumerate(order)))
        det = w.run("r1", today="2026-09-20")
        got.append((left_on(det, a), left_on(det, b)))
        w.store.close()
    assert got[0] == got[1] and sum(got[0]) == 5000, got


# ------------------------------------------------------------------------------------------------ fx-ledger-r2-9 (money-8)
NUMBER = "MCD31000777"          # the payer's own claim number of claim 31 (invented)


@pytest.mark.parametrize("names", ["claim_id", "payer_claim_number", "claim_id_lower_case"])
def test_a_takeback_naming_the_claim_by_the_payers_number_keeps_the_denial_work(tmp_path, kind, monkeypatch, names):
    """(r2-9) As money-8's test: the state's Medicaid denies claim 31, the first payer had paid it on a paper check, and a
    WO of $92.18 naming claim 31 follows on a later remittance. Written with the claim id (control), with the payer's own
    claim number of claim 31, or with the claim id in lower case (the ledger reads both as naming that claim), it keeps
    the denial as work."""
    s, lg = _host(tmp_path, kind, monkeypatch)
    try:
        _history(s)
        paid_on = _claim(s, 31, payer=STATE, carc="96")
        s.conn.execute("UPDATE claims SET payer_claim_control_number = ? WHERE patient_control_number = ?", (NUMBER, F.claim_id(31)))
        s.conn.commit()
        rows, ar = _ema(31)
        rows.append(_carry(dt.date(2026, 5, 25)))
        EW.load(s, lg, tmp_path, rows, ar)
        on = (paid_on + dt.timedelta(days=10)).isoformat()
        tk = EW.remit(s, trace="777000931", paid_on=on, payer=STATE,
                      claims=[{"pcn": "ZZ09X0001C001", "lines": [(_svc(1).isoformat(), "99214", 150, 70, [("CO", "45", 80)])]}])
        ref = {"claim_id": f"WO:1234567 {F.claim_id(31)}", "payer_claim_number": f"WO:{NUMBER}",
               "claim_id_lower_case": f"wo:1234567 {F.claim_id(31).lower()}"}[names]
        s.conn.execute("INSERT INTO plb (transaction_key, reason_code, reference, amount_cents, payer_name, payment_date, trace_number) "
                       "VALUES (?,?,?,?,?,?,?)", (tk, "WO", ref, 9218, STATE, on, "777000931"))
        s.conn.commit()
        EW.run(s, today=TODAY)
        st = states.state_of(s.conn, _by_claim(s)[F.claim_id(31)], today=TODAY)
        print(names, st["work_state"], st.get("rule"))
        assert st["work_state"] == "work_now", (f"a WO naming claim 31 by {names} after the first payment left it {st['work_state']} "
                                                f"({st.get('rule')}): {(st.get('proof') or {}).get('text')}")
    finally:
        lg.close()
        s.close()
