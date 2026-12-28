"""probe: is the corrected claim that is never answered on a list when the insurer's remittances go on, and with EMA's exports on file"""
from __future__ import annotations
import json
import pytest
from remitwatch import detect, claim_verdicts
from tests.test_features import claim, svc
from tests.test_workable import ema
from tests.test_a_drug_at_a_token_charge_and_at_its_price import (  # noqa: F401
    ANT, DRUG, HUM, KYM, KINDS, PRICE, TOKEN, _no_step_fails_quietly, _remits, _store, answer, clm837, clp, pcn, prices, questions, run, send)

DAY = "20260810"


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("exports", [False, True])
@pytest.mark.parametrize("who, cfi", [(HUM, "16"), (ANT, "12")], ids=["Humana MA", "Anthem"])
@pytest.mark.parametrize("press", [None, "appealed"])
def test_show(tmp_path, kind, who, cfi, exports, press):
    s = _store(tmp_path, kind)
    prices(s, tmp_path)
    answer(s, tmp_path, 5, TOKEN, 80, "2026-08-28", dos="2026-08-10", who=who, cfi=cfi)
    f, = questions(run(s, today="2026-10-01"))
    if press:
        s.conn.execute("UPDATE findings SET status=?, appealed_at='2026-10-10', status_changed_at='2026-10-10T15:00:00+00:00' WHERE finding_id=?", (press, f["finding_id"]))
        s.conn.commit()
    send(s, tmp_path, [clm837(pcn(5, "C024"), [(DRUG, "15000.00", DAY)], payer=(who["payer"], who["payer_id"]), freq="7")], "20261010")
    if exports:
        for c, d, st in ((pcn(5), "2026-08-11", "Closed"), (pcn(5, "C024"), "2026-10-10", "Submitted")):
            ema(s.conn, c, cpt=DRUG, service_date="2026-08-10", charges_cents=TOKEN if c == pcn(5) else PRICE, payer=who["payer"], payer_id=who["payer_id"], bill_created=d)
            ema(s.conn, c, family="claim_status", claim_status=st, claim_submission_date=d, payer=who["payer"], payer_id=who["payer_id"], service_date="2026-08-10", cpt=DRUG)
        s.conn.commit()
    # the insurer's remittances go on: a visit a week through March 2027
    for n, on in enumerate(("20261120", "20261220", "20270115", "20270215", "20270315"), 700):
        _remits(s, tmp_path, [clp(pcn(n), f"W{n:05d}00", svc("99213", "210.00", "75.00", "75.00", "CAS*CO*45*135.00~", dos="20261001"), cfi=cfi, dos="20261001", charge="210.00", paid="75.00")], on, **who)
    det = detect.Detector(s, run_id="r3", today="2027-03-20")
    det.run()
    rows = [dict(r) for r in s.query("SELECT * FROM findings")]
    print()
    print(kind, who["payer"], "exports" if exports else "no exports", press, "->", [(r["signal"], r["shortfall_cents"], r["work_state"], r["stale"], (r["state_basis"] or "")[:80]) for r in rows] or "NOTHING LISTED")
    row = s.conn.execute("SELECT value FROM meta WHERE key LIKE 'verdict%' OR key LIKE '%waiting%'").fetchall()
    try:
        print([tuple(r) for r in s.conn.execute("SELECT * FROM claim_verdicts WHERE claim_id LIKE 'CB0000005%'")])
    except Exception as e:
        print("verdicts:", type(e).__name__)
    s.close()
