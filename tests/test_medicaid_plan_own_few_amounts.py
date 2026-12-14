"""
A Medicaid plan's own agreeing amounts for a code, too few for a rate of its own, size its denial (archive rule 8).

The judge's reads of 11 Dec 2026: a Medicaid plan's missing-referral denial of a new patient's visit was listed at the
whole charge, though the plan's own allowed amount for the visit was on file. A rate of the payer's own needs five clean
lines. With fewer that agree (at least two at one amount, more than half of them), the Detector sizes a denial by them
(usual_rate, "too few for a rate of its own"), but archive rule 8 took only a rate record for a Medicaid plan, so that
figure was thrown out as if it were another payer's and the item kept the charge.

Now the plan's own agreeing amounts count as its own (Detector.own_amounts): the plan's missing-referral denial is worth
them. Medicare's fee schedule and other plans' typical amounts still never size a Medicaid plan's line, and amounts that do
not agree size nothing. Invented data only (the X12 builders of tests/test_features.py, detection over them), on the
server's store file and on the compact image.
"""
from __future__ import annotations

import json

import pytest

from tests.test_features import claim, clean_visits, svc
from tests.test_payer_windows import _run

DOS = "20260302"
PAY = "20260410"
TODAY = "2026-05-01"


def _item(tmp_path, compact: bool, amounts: list[str]) -> tuple:
    """The plan (filed MC): 25 clean visits of another code, the new-patient visits it allowed at `amounts`,
    and the denied one (PR-288, the $210.00 charge put on the member)."""
    book = clean_visits(1, 25, "99214", "223.65", "117.60", cfi="MC", plan="", dos=DOS)
    paid = [claim(100 + i, svc("99203", "210.00", a, a, f"CAS*CO*45*{210 - float(a):.2f}~", dos=DOS), cfi="MC", plan="", dos=DOS)
            for i, a in enumerate(amounts)]
    denied = claim(300, svc("99203", "210.00", "0.00", None, "CAS*PR*288*210.00~", dos=DOS, mods="25"), cfi="MC", plan="", dos=DOS)
    got = _run(tmp_path, compact, book + paid + [denied], PAY, "BIGCO HEALTH", "BIG01", today=TODAY)
    return got.pop("_store"), got["DENIED_REFERRAL"]


@pytest.mark.parametrize("compact", [False, True], ids=["store_file", "compact_image"])
def test_the_plans_own_few_agreeing_amounts_size_its_missing_referral(tmp_path, compact):
    from remitwatch import story
    store, f = _item(tmp_path, compact, ["61.40", "61.40", "61.40"])
    try:
        ev = json.loads(f["evidence"])
        assert ev["payer_rate_cents"] == 6140, ev.get("payer_rate_cents")
        assert "own" in ev["payer_rate_basis"] and "too few for a rate of its own" in ev["payer_rate_basis"], ev["payer_rate_basis"]
        assert (f["expected_cents"], f["shortfall_cents"]) == (6140, 6140), (f["expected_cents"], f["shortfall_cents"])
        assert story.next_step(store.conn, f["finding_id"], today=TODAY)["expected_cents"] == 6140
    finally:
        store.close()


@pytest.mark.parametrize("compact", [False, True], ids=["store_file", "compact_image"])
def test_amounts_of_its_own_that_do_not_agree_size_nothing(tmp_path, compact):
    store, f = _item(tmp_path, compact, ["61.40", "61.40", "58.10", "58.10"])
    try:
        assert "payer_rate_cents" not in json.loads(f["evidence"])
        assert f["shortfall_cents"] == 21000, f["shortfall_cents"]
    finally:
        store.close()


def test_a_medicaid_line_is_still_never_sized_from_medicares_fee_schedule():
    """The fake Detector of tests/test_archive_rules.py, with own_amounts: a fallback that is not the plan's own stays out."""
    from remitwatch import archive_rules as ar
    from tests.test_archive_rules import _RateDet

    class _Det(_RateDet):
        def __init__(self, line, own_few: bool, **kw):
            super().__init__(line, **kw)
            self.own_few = own_few

        def own_amounts(self, l, code):
            return self.own_few
    line = {"claim_key": "C1", "line_key": "L1", "payer_group": "Bigco Health Medicaid", "payer_kind": "medicaid", "year": "2026",
            "provider_tier": "physician", "pos_class": "office"}
    assert ar._det_rate(_Det(line, False, fallback=11760)).by_line("C1", "L1", "99214")[0] is None
    assert ar._det_rate(_Det(line, True, fallback=6140)).by_line("C1", "L1", "99214")[0] == 6140
