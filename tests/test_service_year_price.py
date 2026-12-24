"""
What a refused line is worth where the payer has no price of its own for the code in the service's year (row 138 of the hand
read of the billers' list, 24 Dec 2026). Its amount came from another year's payments, or from Medicare's fee, though the payer
had allowed the claim's other lines at one steady share of the same prices: the refused line is sized at that share too, and
its words say so. With no steady share, one other line only, or a price of the service's own year, the amount stays.

Every claim, member number, name, amount and date here is invented; each test runs on the server's store file and on the
compact in-memory store.
"""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from tests.test_expected_amounts import KINDS, KY, World, ev, usual  # noqa: E402
from tests.test_refused_procedure_size import CLAIM, FREEZE, PLAN, SHAVE, answer, paid, refused, size, item  # noqa: E402

VISIT, SLIDE = "99213", "88305"             # $95.00 and $75.00 last year; the shave $120.00
WHY = ("CO", "16", "N822")
LAST_YEAR = "2025" + "0610"


def priced(w: World, *pairs: tuple[str, str], dos: str = LAST_YEAR, day: str = "20250630", plan: dict = PLAN, start: int = 100,
           cfi: str = "16", n: int = 25) -> None:
    """The plan's usual price for each (code, amount) in the year of `dos`: 25 (`n`) other patients' lines paid at it."""
    claims = []
    for i, (code, amount) in enumerate(pairs):
        claims += usual(code, f"{float(amount) * 2:.2f}", amount, start + 30 * i, n=n, payer_cfi=cfi, dos=dos)
    w.remit(claims, day, **plan)


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("visit, slide, worth", [(0.95, 0.95, 11400), (1.03, 1.03, 12360), (0.95, 1.0, 12000), (1.0, 1.0, 12000),
                                                 (0.95, None, 12000)],
                         ids=["both at 95%", "both raised 3%", "no steady share", "as last year", "one other line"])
def test_last_years_price_takes_the_share_the_claims_other_lines_show(tmp_path, kind, visit, slide, worth):
    """The plan has no 2026 price for the shave. It allowed the claim's visit and slide at 95% of their 2025 prices, so the shave's
    $120.00 of 2025 is $114.00 this year."""
    w = World(tmp_path, kind)
    priced(w, (SHAVE, "120.00"), (VISIT, "95.00"), (SLIDE, "75.00"))
    lines = [paid(VISIT, "95.00", visit, mods="25")] + ([paid(SLIDE, "75.00", slide)] if slide else [])
    w.remit([answer(CLAIM, *lines, refused(SHAVE, "120.00", WHY))], "20260420", **PLAN)
    w.run()
    assert size(w, SHAVE) == worth, ev(item(w, SHAVE)).get("basis")
    assert ("allowed this claim's other lines at" in ev(item(w, SHAVE))["basis"]) is (worth != 12000), ev(item(w, SHAVE))["basis"]
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_later_procedure_paid_at_half_says_nothing_of_the_years_prices(tmp_path, kind):
    """The freezing paid at half of its price is the day's second procedure: only the visit and the slide say what the year pays."""
    w = World(tmp_path, kind)
    priced(w, (SHAVE, "120.00"), (VISIT, "95.00"), (SLIDE, "75.00"), (FREEZE, "70.00"), ("11440", "200.00"))
    w.remit([answer(CLAIM, paid("11440", "200.00", 0.95), paid(FREEZE, "70.00", 0.475), paid(VISIT, "95.00", 0.95, mods="25"),
                    paid(SLIDE, "75.00", 0.95), refused("88342", "100.00", WHY), refused(SHAVE, "120.00", WHY))], "20260420", **PLAN)
    w.run()
    assert size(w, SHAVE) == 5700, ev(item(w, SHAVE)).get("basis")
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("this_year, worth, year", [(("114.00",) * 3, 11400, "2026"), (("114.00",) * 2, 11400, "2026"),
                                                    (("114.00", "118.00"), 12000, "2025"), (("114.00",), 12000, "2025"),
                                                    (("57.00",) * 3, 12000, "2025"), (("55.00",) * 3, 12000, "2025")],
                         ids=["three alike", "two alike", "two that differ", "one alone", "all paid at half", "half of a lower price"])
def test_the_years_own_few_payments_come_before_last_years_rate(tmp_path, kind, this_year, worth, year):
    """Twenty-five payments of 2025 at $120.00 and a few of 2026 that agree on $114.00: a line refused in 2026 is worth what the
    payer pays in 2026. A single payment, or two that differ, say too little: last year's rate stands. So do three at about half
    of last year's rate: they were the second procedures of their days, not the year's price."""
    w = World(tmp_path, kind)
    priced(w, (SHAVE, "120.00"))
    for i, amount in enumerate(this_year):
        priced(w, (SHAVE, amount), dos="20260210", day="20260301", start=400 + i, n=1)
    w.remit([answer(CLAIM, paid(VISIT, "95.00", 1.0, mods="25"), refused(SHAVE, "120.00", WHY))], "20260420", **PLAN)
    w.run()
    assert size(w, SHAVE) == worth, ev(item(w, SHAVE)).get("basis")
    assert year in ev(item(w, SHAVE))["basis"], ev(item(w, SHAVE))["basis"]
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("drug_refused", [True, False], ids=["the drug is refused", "a drug is among the others"])
def test_a_drugs_price_moves_on_its_own(tmp_path, kind, drug_refused):
    """A drug is priced from its market's average each quarter, not from the year's fees: the visit's and the slide's share of last
    year's prices says nothing of a refused drug, and a drug beside them says nothing of the refused shave."""
    w = World(tmp_path, kind)
    priced(w, (SHAVE, "120.00"), (VISIT, "95.00"), (SLIDE, "75.00"), ("J3301", "40.00"))
    lines = ([paid(VISIT, "95.00", 0.95, mods="25"), paid(SLIDE, "75.00", 0.95), refused("J3301", "40.00", WHY)] if drug_refused else
             [paid(VISIT, "95.00", 0.95, mods="25"), paid(SLIDE, "75.00", 0.95), paid("J3301", "40.00", 0.7), refused(SHAVE, "120.00", WHY)])
    w.remit([answer(CLAIM, *lines)], "20260420", **PLAN)
    w.run()
    code, worth = ("J3301", 4000) if drug_refused else (SHAVE, 11400)
    assert size(w, code) == worth, ev(item(w, code)).get("basis")
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("others_too", [False, True], ids=["the shave alone", "every code"])
def test_a_price_of_the_services_own_year_comes_first(tmp_path, kind, others_too):
    """What the payer usually pays for the code in the service's year is its price, whatever share this claim's other lines show."""
    w = World(tmp_path, kind)
    priced(w, (SHAVE, "120.00"), (VISIT, "95.00"), (SLIDE, "75.00"))
    priced(w, (SHAVE, "118.00"), *([(VISIT, "95.00"), (SLIDE, "75.00")] if others_too else []), dos="20260210", day="20260301", start=400)
    w.remit([answer(CLAIM, paid(VISIT, "95.00", 0.95, mods="25"), paid(SLIDE, "75.00", 0.95), refused(SHAVE, "120.00", WHY))],
            "20260420", **PLAN)
    w.run()
    assert size(w, SHAVE) == 11800, ev(item(w, SHAVE)).get("basis")
    w.store.close()


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("share, worth", [(0.9, 9000), (1.0, 10000)])
def test_medicares_fee_takes_the_share_the_plan_paid_of_it_on_the_same_claim(tmp_path, kind, share, worth):
    """A Medicare Advantage plan with no price of its own for any of the codes: the claim's other lines were allowed at 90% of
    Medicare's fees, so the refused line is worth 90% of Medicare's fee for it."""
    w = World(tmp_path, kind)
    priced(w, (SHAVE, "100.00"), (VISIT, "90.00"), (SLIDE, "70.00"), dos="20260210", day="20260301",
           plan=KY, cfi="MB")
    w.remit([answer(CLAIM, paid(VISIT, "90.00", share, mods="25"), paid(SLIDE, "70.00", share), refused(SHAVE, "100.00", WHY))],
            "20260420", **PLAN)
    w.run()
    assert size(w, SHAVE) == worth, ev(item(w, SHAVE)).get("basis")
    w.store.close()


def test_a_service_with_no_claim_of_its_own_keeps_its_price():
    """A service only EMA shows, or one priced for a second payer, comes with no remittance's claim: there are no other lines to read."""
    from remitwatch import refused_day
    line = {"year": "2027", "claim_key": None, "payer_kind": "medicare", "service_date": "2027-03-01"}
    record = {"key": ("Medicare", "2026", SHAVE, "office", "")}
    assert refused_day.at_the_claims_share(None, line, SHAVE, 12000, "usual 2026 rate", record) == (12000, "usual 2026 rate")
