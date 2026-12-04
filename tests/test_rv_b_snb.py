"""Review B of main at 1d958e5 (B-3, its second site): a second payer a person billed (replay-fix-2a A4) is closed as Paid by
the money on its 835 answer LINES (Detector._snb_billed_answer: paid_835 and _credit_lines), never by what its claim paid.

Every name, claim number, check number, amount and date here is invented (tests/ema_fixtures.py). Both store kinds."""
from __future__ import annotations

import datetime as dt
import json

import pytest

from remitwatch import actions
from tests import ema_fixtures as F
from tests.test_billed_second_payer_closes_or_stays_listed import (DAY1, DAY2, BILLED_AT, KINDS, P, S, SVC, _env, _run, _snb,  # noqa: F401
                                                                   _store)
from tests.test_ema_wiring import adj, charge, denial_world, load, pay, remit

D = dt.date


@pytest.mark.parametrize("kind", KINDS)
def test_b3_a_billed_second_payer_whose_claim_paid_nothing_is_not_closed_as_paid(tmp_path, monkeypatch, kind):
    """Blue Cross paid $90 of the 99213 and left $30 coinsurance; a person billed Testcare Health for it. Testcare answers as
    second payer (claim status 2): its line pays $90 'as if first', and its claim takes the $90 back at the claim level
    (OA-23, the first payer's payment), so CLP04 is $0.00: nothing arrived, the $30 is still open. The run closes the item
    as 'Paid by Testcare Health as second payer: $90.00' with $30.00 recovered."""
    s, lg = _store(tmp_path, kind, monkeypatch)
    try:
        remit(s, trace="777000222", paid_on="2026-04-01",
              claims=[{"pcn": F.claim_id(8), "last": "SAMPLE", "first": "DELTA",
                       "lines": [(S, "99213", 150, 90, [("CO", "45", 30), ("PR", "2", 30)], {"allowed_cents": 12000})]}])
        kw = dict(patient=2, secondary=P["commercial"])
        rows = [charge(F.link_no(8), **kw), pay(F.link_no(8), "777000222", 90, posted=D(2026, 4, 3), **kw),
                adj(F.link_no(8), "CO-45", 30, posted=D(2026, 4, 3), contractual=True, **kw)]
        ar = [F.ar_row(claim=F.claim_id(8), link=F.link_no(8), status="Payment Pending", current=30, aging=D(2026, 4, 3), svc=SVC,
                       patient=2, secondary=P["commercial"])]
        denial_world(s, lg, tmp_path, rows, ar_rows=ar)
        _run(s, DAY1, 1)
        listed = [f for f in _snb(s) if not f["stale"]]
        assert len(listed) == 1
        fid = listed[0]["finding_id"]
        second = json.loads(listed[0]["evidence"])["second_payer"]
        assert actions.apply_event(s.conn, {"finding_id": fid, "event": "billed", "note": f"Billed: {second}, May 4",
                                            "actor": "Biller One", "at": BILLED_AT})
        assert actions.apply_status(s.conn, fid, "appealed", f"Billed: {second}, May 4", None, "Biller One", at=BILLED_AT)
        s.conn.commit()
        tk = remit(s, trace="777000333", paid_on="2026-05-12", payer="TESTCARE HEALTH", status="2",
                   claims=[{"pcn": F.claim_id(8), "last": "SAMPLE", "first": "DELTA",
                            "lines": [(S, "99213", 150, 90, [("CO", "45", 30), ("OA", "23", 30)], {"allowed_cents": 12000})]}])
        # the claim pays the difference: the line's $90 less the first payer's $90 (claim-level OA-23), $0.00
        s.conn.execute("UPDATE claims SET paid_cents = 0 WHERE transaction_key = ?", (tk,))
        s.conn.execute("UPDATE transactions SET claim_paid_total_cents = 0, payment_amount_cents = 0 WHERE transaction_key = ?", (tk,))
        s.conn.execute("INSERT INTO adjustments (transaction_key, claim_key, line_key, level, group_code, reason_code, amount_cents) "
                       "VALUES (?,?,NULL,'claim','OA','23',9000)", (tk, f"{tk}-0"))
        s.conn.commit()
        load(s, lg, tmp_path, [charge(F.link_no(98), cpt="99212", patient=3, svc=D(2026, 5, 4), posted=D(2026, 5, 13))])
        det = _run(s, DAY2, 2)
        lk = f"{tk}-0-0"
        f = [x for x in _snb(s) if x["finding_id"] == fid][0]
        print("claim share", det._claim_share(lk), (f["status"], f["work_state"], f.get("state_rule"), f["recovered_cents"], f.get("auto_note")))
        assert not (f["status"] == "resolved" and (f["recovered_cents"] or 0) > 0), (
            f"closed as Paid with ${(f['recovered_cents'] or 0) / 100:.2f} recovered, though the second payer's claim paid $0.00: "
            f"{f.get('auto_note')}")
    finally:
        lg.close()
        s.close()


def _answered_as_second_with_nothing_paid(tmp_path, monkeypatch, kind):
    """The world above, up to the second run: the item a person billed, and Testcare Health's answer as second payer whose
    line pays $90 while its claim takes the $90 back (OA-23) and pays $0.00. Returns (store, ledger, the item's id)."""
    s, lg = _store(tmp_path, kind, monkeypatch)
    remit(s, trace="777000222", paid_on="2026-04-01",
          claims=[{"pcn": F.claim_id(8), "last": "SAMPLE", "first": "DELTA",
                   "lines": [(S, "99213", 150, 90, [("CO", "45", 30), ("PR", "2", 30)], {"allowed_cents": 12000})]}])
    kw = dict(patient=2, secondary=P["commercial"])
    rows = [charge(F.link_no(8), **kw), pay(F.link_no(8), "777000222", 90, posted=D(2026, 4, 3), **kw),
            adj(F.link_no(8), "CO-45", 30, posted=D(2026, 4, 3), contractual=True, **kw)]
    ar = [F.ar_row(claim=F.claim_id(8), link=F.link_no(8), status="Payment Pending", current=30, aging=D(2026, 4, 3), svc=SVC,
                   patient=2, secondary=P["commercial"])]
    denial_world(s, lg, tmp_path, rows, ar_rows=ar)
    _run(s, DAY1, 1)
    fid = [f for f in _snb(s) if not f["stale"]][0]["finding_id"]
    second = json.loads([f for f in _snb(s) if f["finding_id"] == fid][0]["evidence"])["second_payer"]
    assert actions.apply_event(s.conn, {"finding_id": fid, "event": "billed", "note": f"Billed: {second}, May 4",
                                        "actor": "Biller One", "at": BILLED_AT})
    assert actions.apply_status(s.conn, fid, "appealed", f"Billed: {second}, May 4", None, "Biller One", at=BILLED_AT)
    s.conn.commit()
    tk = remit(s, trace="777000333", paid_on="2026-05-12", payer="TESTCARE HEALTH", status="2",
               claims=[{"pcn": F.claim_id(8), "last": "SAMPLE", "first": "DELTA",
                        "lines": [(S, "99213", 150, 90, [("CO", "45", 30), ("OA", "23", 30)], {"allowed_cents": 12000})]}])
    s.conn.execute("UPDATE claims SET paid_cents = 0 WHERE transaction_key = ?", (tk,))
    s.conn.execute("UPDATE transactions SET claim_paid_total_cents = 0, payment_amount_cents = 0 WHERE transaction_key = ?", (tk,))
    s.conn.execute("INSERT INTO adjustments (transaction_key, claim_key, line_key, level, group_code, reason_code, amount_cents) "
                   "VALUES (?,?,NULL,'claim','OA','23',9000)", (tk, f"{tk}-0"))
    s.conn.commit()
    load(s, lg, tmp_path, [charge(F.link_no(98), cpt="99212", patient=3, svc=D(2026, 5, 4), posted=D(2026, 5, 13))])
    return s, lg, fid


@pytest.mark.parametrize("kind", KINDS)
def test_b3_a_billed_second_payers_answer_whose_claim_paid_nothing_stays_listed_at_the_share(tmp_path, monkeypatch, kind):
    """The same answer, read for what the item shows after the run (Detector._snb_billed_answer's own reading: what the
    second payer paid is what its claim paid). Testcare Health paid nothing, so the item is not closed at all, not even as
    Paid with $0.00 recovered: it stays on Work now at the $30.00 billed to Testcare Health, with its answer as the
    evidence ($0.00 paid, $30.00 left) for a person to work."""
    s, lg, fid = _answered_as_second_with_nothing_paid(tmp_path, monkeypatch, kind)
    try:
        _run(s, DAY2, 2)
        f = [x for x in _snb(s) if x["finding_id"] == fid][0]
        ev = json.loads(f["evidence"] or "{}")
        print((f["status"], f["work_state"], f.get("state_rule"), f["shortfall_cents"], f["recovered_cents"], f.get("auto_note")),
              ev.get("second_answer", {}).get("paid_cents"), ev.get("second_answer", {}).get("left_cents"))
        assert f["status"] != "resolved" and "paid_later" not in ev, (
            f"closed as {f['status']} though the second payer's claim paid $0.00: {f.get('auto_note')}")
        assert (f["work_state"], f["shortfall_cents"]) == ("work_now", 3000)
        assert (ev["second_answer"]["paid_cents"], ev["second_answer"]["left_cents"]) == (0, 3000)
    finally:
        lg.close()
        s.close()
