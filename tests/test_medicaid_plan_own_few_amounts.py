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
OLD = "20250303"            # the year before
PAY = "20260410"
TODAY = "2026-05-01"


def _item(tmp_path, compact: bool, amounts: list[str], old: list[str] = (), cfi: str = "MC") -> tuple:
    """The plan (filed MC, unless `cfi` says otherwise): 25 clean visits of another code, the new-patient visits it allowed at
    `amounts` (and in the year before at `old`), and the denied one (PR-288, the $210.00 charge put on the member)."""
    book = clean_visits(1, 25, "99214", "223.65", "117.60", cfi=cfi, plan="", dos=DOS)
    paid = [claim(100 + i, svc("99203", "210.00", a, a, f"CAS*CO*45*{210 - float(a):.2f}~", dos=DOS), cfi=cfi, plan="", dos=DOS)
            for i, a in enumerate(amounts)]
    paid += [claim(200 + i, svc("99203", "210.00", a, a, f"CAS*CO*45*{210 - float(a):.2f}~", dos=OLD), cfi=cfi, plan="", dos=OLD)
             for i, a in enumerate(old)]
    denied = claim(300, svc("99203", "210.00", "0.00", None, "CAS*PR*288*210.00~", dos=DOS, mods="25"), cfi=cfi, plan="", dos=DOS)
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


# the year's own lines of the code that agree on no amount: one, two (too few for a middle, _own_median) and three or four
# (a middle of their own)
SPLIT_YEARS = [["61.40"], ["61.40", "58.10"], ["61.40", "58.10", "60.00"], ["61.40", "61.40", "58.10", "58.10"]]


@pytest.mark.parametrize("compact", [False, True], ids=["store_file", "compact_image"])
@pytest.mark.parametrize("amounts", SPLIT_YEARS, ids=["one", "two", "three", "four"])
def test_amounts_of_the_year_that_do_not_agree_leave_it_to_another_years_that_agree(tmp_path, compact, amounts):
    """The reviews of 14 Dec 2026 (M2, then its residual): the year's own amounts do not agree and the year before's do. For
    a Medicaid plan the year's amounts that do not agree size nothing, so the year before's agreeing amounts, the plan's own
    money, size the denial, however many of the year's own lines there are. With three or more the Detector read their
    middle (_own_median) first and the gate (Detector.own_amounts) then refused it, so the item kept the whole charge, about
    3.5 times the plan's own amounts of either year, while with one or two the year before's sized it. Before that, the gate
    said yes on the year before's lines while the year's middle sized the item."""
    from remitwatch import story
    store, f = _item(tmp_path, compact, amounts, old=["59.00", "59.00"])
    try:
        ev = json.loads(f["evidence"])
        assert ev.get("payer_rate_cents") == 5900, ev.get("payer_rate_basis")
        assert "own 2025 amount" in ev["payer_rate_basis"], ev["payer_rate_basis"]
        assert "none of its own for 2026" not in ev["payer_rate_basis"], ev["payer_rate_basis"]
        assert (f["expected_cents"], f["shortfall_cents"]) == (5900, 5900), (f["expected_cents"], f["shortfall_cents"])
        assert story.next_step(store.conn, f["finding_id"], today=TODAY)["expected_cents"] == 5900
    finally:
        store.close()


@pytest.mark.parametrize("compact", [False, True], ids=["store_file", "compact_image"])
@pytest.mark.parametrize("amounts", SPLIT_YEARS, ids=["one", "two", "three", "four"])
def test_amounts_of_the_year_that_do_not_agree_and_no_other_year_size_nothing(tmp_path, compact, amounts):
    """With no other year's lines, the year's amounts that do not agree size nothing however many there are: the charge."""
    store, f = _item(tmp_path, compact, amounts)
    try:
        assert "payer_rate_cents" not in json.loads(f["evidence"]), json.loads(f["evidence"]).get("payer_rate_basis")
        assert f["shortfall_cents"] == 21000, f["shortfall_cents"]
    finally:
        store.close()


@pytest.mark.parametrize("compact", [False, True], ids=["store_file", "compact_image"])
def test_a_plan_that_is_not_medicaid_keeps_the_years_own_middle_before_another_years_amounts(tmp_path, compact):
    """The check of 11 Dec 2026 stands for every other plan: the middle of the year's own lines (_own_median) sizes a line
    before another year's agreeing amounts (a Medicare Advantage plan's 2026 denial was sized by 2025 lines below what it
    pays in 2026). Only a Medicaid plan, whose amounts that do not agree size nothing, leaves it to the other year's."""
    store, f = _item(tmp_path, compact, ["61.40", "58.10", "60.00"], old=["59.00", "59.00"], cfi="CI")
    try:
        ev = json.loads(f["evidence"])
        assert ev.get("payer_rate_cents") == 6000, ev.get("payer_rate_basis")
        assert "own 2026 median" in ev["payer_rate_basis"], ev["payer_rate_basis"]
    finally:
        store.close()


@pytest.mark.parametrize("compact", [False, True], ids=["store_file", "compact_image"])
def test_with_no_amounts_of_its_own_that_year_the_year_befores_agreeing_amounts_size_it(tmp_path, compact):
    """No line of the code that year; the year before's agree: they are the plan's own money, and size its denial."""
    store, f = _item(tmp_path, compact, [], old=["59.00", "59.00"])
    try:
        ev = json.loads(f["evidence"])
        assert ev.get("payer_rate_cents") == 5900, ev.get("payer_rate_basis")
        assert "own 2025 amount" in ev["payer_rate_basis"], ev["payer_rate_basis"]
        assert f["shortfall_cents"] == 5900, f["shortfall_cents"]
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
