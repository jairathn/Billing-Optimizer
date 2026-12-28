"""Review: the question leaves for good on the day the corrected claim goes out. When the payer then refuses that claim, or never answers it,
nothing lists the dose: the refusal is closed as "already paid: $0.80", or dropped as worth less than a dollar.

The owner's rule 1: a dollar that does not reconcile becomes a visible gap with an amount, never a silent drop. docs/OPERATIONS.md tells the
owner "No press is needed. A claim leaves the question once a claim file or an answer shows the price"."""
from __future__ import annotations

import pytest

from tests.test_a_drug_at_a_token_charge_and_at_its_price import (  # noqa: F401
    ANT, DRUG, HUM, KINDS, PRICE, TOKEN, _no_step_fails_quietly, _remits, _store, answer, clm837, clp, pcn, prices, questions, run, send)

DAY = "20260810"


def _line(charge: str, paid: str, group: str, reason: str, off: str, remark: str = "") -> str:
    return f"SVC*HC:{DRUG}*{charge}*{paid}**1~DTM*472*{DAY}~CAS*{group}*{reason}*{off}~" + (f"LQ*HE*{remark}~" if remark else "")


def _reversal(cfi: str) -> str:
    return clp(pcn(5), "W0000500", _line("-1.00", "-0.80", "CO", "45", "-0.20"), status="22", cfi=cfi, dos=DAY, charge="-1.00", paid="-0.80")


def _refusal(cfi: str, reason: str, remark: str = "") -> str:
    return clp(pcn(5, "C024"), "W0000500", _line("15000.00", "0.00", "CO", reason, "15000.00", remark), status="1", cfi=cfi, dos=DAY,
               charge="15000.00", paid="0.00")


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("who, cfi", [(HUM, "16"), (ANT, "12")], ids=["Humana MA", "Anthem"])
@pytest.mark.parametrize("answered", ["too late (CO-29), the first payment stands", "a modifier (CO-16 N822), the first payment stands",
                                      "a duplicate (CO-18), the first payment stands", "a modifier (CO-16 N822), the first payment taken back",
                                      "never"])
def test_a_corrected_claim_that_was_refused_or_never_answered_is_still_on_a_list(tmp_path, kind, who, cfi, answered):
    s = _store(tmp_path, kind)
    prices(s, tmp_path)                                                                         # three doses paid $12,000.00 each at Medicare
    answer(s, tmp_path, 5, TOKEN, 80, "2026-08-28", dos="2026-08-10", who=who, cfi=cfi)         # the token dose, paid 80 cents
    f, = questions(run(s, today="2026-10-01"))
    assert f["work_state"] == "work_now" and f["shortfall_cents"] == 1_199_920
    # the practice did buy it: the claim goes out again at its price, as the question says
    send(s, tmp_path, [clm837(pcn(5, "C024"), [(DRUG, "15000.00", DAY)], payer=(who["payer"], who["payer_id"]), freq="7")], "20261010")
    run(s, "r2", today="2026-10-20")
    reason, remark = ("29", "") if "29" in answered else ("18", "") if "18" in answered else ("16", "N822")
    if answered != "never":
        _remits(s, tmp_path, ([_reversal(cfi)] if "taken back" in answered else []) + [_refusal(cfi, reason, remark)], "20261110", **who)
    rows = run(s, "r3", today="2026-12-01" if answered != "never" else "2027-03-20")
    listed = [(r["signal"], r["shortfall_cents"], r["work_state"], r["state_basis"]) for r in rows.values()]
    still = sum(r["shortfall_cents"] or 0 for r in rows.values() if r["work_state"] in ("work_now", "waiting"))
    assert still >= 1_000_000, f"$15,000.00 billed again and nothing of it paid; on the lists: {listed or 'nothing'}"
