"""probe: how the refused corrected claim is sized and closed"""
from __future__ import annotations
import json
import pytest
from remitwatch import detect
from tests.test_a_drug_at_a_token_charge_and_at_its_price import (  # noqa: F401
    ANT, DRUG, HUM, KYM, KINDS, PRICE, TOKEN, _no_step_fails_quietly, _remits, _store, answer, clm837, clp, pcn, prices, questions, run, send, bought)
from tests.test_rv_corrected_claim_refused import _refusal, _reversal, DAY


def show(rows, tag):
    for r in rows.values():
        print(tag, r["signal"], r["payer_group"], "exp", r["expected_cents"], "short", r["shortfall_cents"], r["work_state"], r["state_rule"], "|", (r["state_basis"] or "")[:200], "|", r["title"][:120])


@pytest.mark.parametrize("own_price", [False, True])
@pytest.mark.parametrize("reason, remark", [("29", ""), ("16", "N822"), ("18", ""), ("197", "")])
def test_show(tmp_path, reason, remark, own_price):
    s = _store(tmp_path, "file")
    prices(s, tmp_path)
    if own_price:
        for n, d in ((61, "2026-05-02"), (62, "2026-05-03"), (63, "2026-05-04"), (64, "2026-05-05"), (65, "2026-05-06")):
            answer(s, tmp_path, n, PRICE, 1_200_000, "2026-06-20", dos=d, who=HUM, cfi="16")
    answer(s, tmp_path, 5, TOKEN, 80, "2026-08-28", dos="2026-08-10", who=HUM, cfi="16")
    run(s, today="2026-10-01")
    send(s, tmp_path, [clm837(pcn(5, "C024"), [(DRUG, "15000.00", DAY)], payer=(HUM["payer"], HUM["payer_id"]), freq="7")], "20261010")
    run(s, "r2", today="2026-10-20")
    _remits(s, tmp_path, [_refusal("16", reason, remark)], "20261110", **HUM)
    det = detect.Detector(s, run_id="r3", today="2026-12-01")
    det.run()
    rows = {r["finding_id"]: dict(r) for r in s.query("SELECT * FROM findings")}
    print()
    show(rows, f"{reason}{remark} own_price={own_price}")
    print({k: v for k, v in det.ema_counts.items() if v and ("dollar" in k or "token" in k or "dup" in k or "paid" in k)})
    s.close()
