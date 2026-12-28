"""Probe: a refused corrected claim at a payer that has its own price for the drug (five doses paid $12,000.00)."""
import pytest
from tests.test_a_drug_at_a_token_charge_and_at_its_price import (  # noqa: F401
    ANT, DRUG, HUM, KINDS, PRICE, TOKEN, _no_step_fails_quietly, _remits, _store, answer, clm837, clp, pcn, prices, questions, run, send)
from tests.test_rv_corrected_claim_refused import _refusal, _reversal, DAY


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("who, cfi", [(HUM, "16"), (ANT, "12")], ids=["Humana", "Anthem"])
@pytest.mark.parametrize("reason, remark, back", [("29", "", 0), ("16", "N822", 0), ("18", "", 0), ("16", "N822", 1), ("197", "", 0)])
def test_listed(tmp_path, kind, who, cfi, reason, remark, back):
    s = _store(tmp_path, kind)
    for n in range(11, 17):
        answer(s, tmp_path, n, PRICE, 1_200_000, "2026-06-01", dos=f"2026-05-{n}", who=who, cfi=cfi)
    answer(s, tmp_path, 5, TOKEN, 80, "2026-08-28", dos="2026-08-10", who=who, cfi=cfi)
    run(s, today="2026-10-01")
    send(s, tmp_path, [clm837(pcn(5, "C024"), [(DRUG, "15000.00", DAY)], payer=(who["payer"], who["payer_id"]), freq="7")], "20261010")
    run(s, "r2", today="2026-10-20")
    _remits(s, tmp_path, ([_reversal(cfi)] if back else []) + [_refusal(cfi, reason, remark)], "20261110", **who)
    rows = run(s, "r3", today="2026-12-01")
    listed = [(r["signal"], r["shortfall_cents"], r["work_state"], (r["state_basis"] or "")[:90]) for r in rows.values() if not r["stale"]]
    print("LISTED", reason, remark, back, kind, who["payer"], listed)
