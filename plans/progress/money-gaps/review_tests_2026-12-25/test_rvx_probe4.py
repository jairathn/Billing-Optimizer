"""probe: refusals of the corrected claim with EMA's exports on file and the insurer's remittances going on"""
from __future__ import annotations
import pytest
from remitwatch import detect
from tests.test_features import svc
from tests.test_workable import ema
from tests.test_rv_corrected_claim_refused import _refusal, _reversal
from tests.test_a_drug_at_a_token_charge_and_at_its_price import (  # noqa: F401
    ANT, DRUG, HUM, KYM, KINDS, PRICE, TOKEN, _no_step_fails_quietly, _remits, _store, answer, clm837, clp, pcn, prices, questions, run, send)

DAY = "20260810"


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("status", ["Denied", "Submitted"])
@pytest.mark.parametrize("reason, remark, back", [("18", "", False), ("29", "", False), ("16", "N822", False), ("16", "N822", True)])
def test_show(tmp_path, kind, status, reason, remark, back):
    who, cfi = HUM, "16"
    s = _store(tmp_path, kind)
    prices(s, tmp_path)
    answer(s, tmp_path, 5, TOKEN, 80, "2026-08-28", dos="2026-08-10", who=who, cfi=cfi)
    run(s, today="2026-10-01")
    send(s, tmp_path, [clm837(pcn(5, "C024"), [(DRUG, "15000.00", DAY)], payer=(who["payer"], who["payer_id"]), freq="7")], "20261010")
    _remits(s, tmp_path, ([_reversal(cfi)] if back else []) + [_refusal(cfi, reason, remark)], "20261110", **who)
    for c, d, st in ((pcn(5), "2026-08-11", "Closed"), (pcn(5, "C024"), "2026-10-10", status)):
        ema(s.conn, c, cpt=DRUG, service_date="2026-08-10", charges_cents=TOKEN if c == pcn(5) else PRICE, payer=who["payer"], payer_id=who["payer_id"], bill_created=d)
        ema(s.conn, c, family="claim_status", claim_status=st, claim_submission_date=d, payer=who["payer"], payer_id=who["payer_id"], service_date="2026-08-10", cpt=DRUG)
    s.conn.commit()
    for n, on in enumerate(("20261120", "20261220", "20270115", "20270215", "20270315"), 700):
        _remits(s, tmp_path, [clp(pcn(n), f"W{n:05d}00", svc("99213", "210.00", "75.00", "75.00", "CAS*CO*45*135.00~", dos="20261001"), cfi=cfi, dos="20261001", charge="210.00", paid="75.00")], on, **who)
    det = detect.Detector(s, run_id="r3", today="2027-03-20")
    det.run()
    rows = [dict(r) for r in s.query("SELECT * FROM findings")]
    print()
    print(kind, status, reason, remark, "taken back" if back else "stands", "->", [(r["signal"], r["shortfall_cents"], r["work_state"], r["stale"], (r["state_basis"] or "")[:60]) for r in rows] or "NOTHING LISTED",
          {k: v for k, v in det.ema_counts.items() if "dollar" in k})
    s.close()
