"""A line on the patient at its plan's own amount is not short (the review of the deductible lines, 5 Dec 2026).

The owner's rule of 5 Dec lists a line the payer allowed below its usual rate with all of the allowed amount on the
patient's deductible, coinsurance or copay. The read of the first such items found most of them at the amount the
patient's own plan allows for the code (a narrow-network or marketplace plan of the payer, with a schedule of its own):
another bill of the same plan was allowed the same amount, or, for a later procedure of the day, double it (the plan's
full amount, halved for the second procedure). A plan's own amount is no underpayment, so such a line is not listed.

The plan is the payer group with the claim's contract class (REF*CE) or its group number (REF*1L). A line with neither
is held to the payer's rate as before: the payer's other bills at the same amount say nothing about its plan. The line's
own bill does not count (the same answer delivered twice is not a second bill).

Invented data only; both store kinds (the server's file store and the compact in-memory image)."""
from __future__ import annotations

import pytest

from remitwatch import detect
from tests.test_guard_jlm import KINDS
from tests.test_plan_rates import DR, claim, many, types
from tests.test_sizes_and_rates import DOC, World, sv


@pytest.fixture(autouse=True)
def _rule_on(monkeypatch):
    """These tests check the rule switched on (detect.ON_PATIENT_RATE), whatever the release holds."""
    monkeypatch.setattr(detect, "ON_PATIENT_RATE", True)


def on_deductible(code: str, charge: str, allowed: str, dos: str) -> str:
    """A line allowed at `allowed`, all of it on the patient's deductible, paid $0."""
    co = f"{float(charge) - float(allowed):.2f}"
    return sv(code, charge, "0.00", allowed, "1", f"CAS*PR*1*{allowed}~CAS*CO*45*{co}~", dos)


def listed(w: World, signal: str) -> dict[str, list[int]]:
    out: dict[str, list[int]] = {}
    for r in w.rows(f"signal = '{signal}'"):
        out.setdefault(r["patient_control_number"], []).append(r["shortfall_cents"])
    return out


def test_a_line_on_the_patient_at_an_amount_another_bill_of_its_plan_was_allowed_is_not_listed(tmp_path):
    """The payer's usual 99213 is $94.00 (25 paid lines). Two bills of the HMO class were allowed $76.00 each on the
    deductible, and two bills of group G1 $71.00 each: the plan's own amount, no item. Controls, each listed at its gap:
    two bills with no class or group number at $66.00 (the payer's other bills say nothing about a plan), and a bill alone
    in its group at $61.00. A bill of another class at the HMO's $76.00 is the only one of its plan: nobody knows that
    plan's price, so it is counted and not listed (24 Dec 2026, remitwatch/plan_price.py)."""
    for kind in KINDS:
        (tmp_path / kind).mkdir()
        w = World(tmp_path / kind, kind)
        w.remit(many(100, 25, "99213", "156.00", "94.00"), "20260301")

        def bill(i: int, allowed: str, **kw) -> str:
            return claim(i, on_deductible("99213", "156.00", allowed, "20260302"), "156.00", "0.00", dos="20260302", **kw)

        w.remit([bill(500, "76.00", cls="HMO"), bill(501, "76.00", cls="HMO"),
                 bill(510, "71.00", group="G1"), bill(511, "71.00", group="G1"),
                 bill(520, "66.00"), bill(521, "66.00"),
                 bill(530, "76.00", cls="EPO"),
                 bill(540, "61.00", group="G2")], "20260410")
        det = w.run(today="2026-06-15")
        got = listed(w, "UNDERPAID_VS_OWN_RATE")
        want = {"CB0000520C017": [2800], "CB0000521C017": [2800], "CB0000540C017": [3300]}
        assert {k: v for k, v in got.items() if k.startswith("CB00005")} == want, (kind, got)
        assert (det.ema_counts.get("short_no_plan_price"), det.ema_counts.get("short_no_plan_price_cents")) == (1, 1800), dict(det.ema_counts)
        w.store.close()


def test_a_later_procedure_on_the_patient_at_half_what_its_plan_allowed_on_another_bill_is_not_listed(tmp_path):
    """The payer's usual 11102 is $100.00 (25 lines). A bill of the HMO class was allowed 11102 at $40.00 as the day's
    only procedure. Another HMO bill has 11642 at its usual $250.00 and 11102 second, allowed $20.00 on the deductible:
    half of the plan's own $40.00, so not short (against the payer's rate it would be $30.00 short, MPPR_EXCESS). The same
    bill with no class or group number, and with another class, are listed at $30.00."""
    for kind in KINDS:
        (tmp_path / kind).mkdir()
        w = World(tmp_path / kind, kind)
        types(w, (DOC, "127.80", DR, 1))
        w.remit(many(100, 25, "11102", "150.00", "100.00") + many(200, 25, "11642", "400.00", "250.00"), "20260301")
        alone = claim(910, sv("11102", "150.00", "40.00", "40.00", "1", "CAS*CO*45*110.00~", "20260302"), "150.00", "40.00",
                      dos="20260302", cls="HMO")

        def two(i: int, **kw) -> str:
            return claim(i, sv("11642", "400.00", "250.00", "250.00", "1", "CAS*CO*45*150.00~", "20260303")
                         + on_deductible("11102", "150.00", "20.00", "20260303"), "550.00", "250.00", dos="20260303", **kw)

        w.remit([alone, two(911, cls="HMO"), two(912), two(913, cls="PPO")], "20260410")
        w.run(today="2026-06-15")
        got = listed(w, "MPPR_EXCESS")
        assert {k: v for k, v in got.items() if k.startswith("CB00009")} == {"CB0000912C017": [3000],
                                                                            "CB0000913C017": [3000]}, (kind, got)
        w.store.close()


@pytest.mark.parametrize("bills", [2, 3, 4])
def test_paid_lines_of_a_plan_with_too_few_payments_are_counted_until_three_others_show_its_price(tmp_path, bills):
    """The rule above is for lines on the patient only. Two or three paid bills of the HMO class at $76.00, the only ones of that plan:
    nobody knows its price, so none is listed and the run counts them with their dollars (24 Dec 2026, remitwatch/plan_price.py). With
    a fourth, three others show it for each: $76.00 is the plan's own price."""
    for kind in KINDS:
        (tmp_path / kind).mkdir()
        w = World(tmp_path / kind, kind)
        w.remit(many(100, 25, "99213", "156.00", "94.00"), "20260301")
        paid = [claim(i, sv("99213", "156.00", "76.00", "76.00", "1", "CAS*CO*45*80.00~", "20260302"), "156.00", "76.00",
                      dos="20260302", cls="HMO") for i in range(550, 550 + bills)]
        w.remit(paid, "20260410")
        det = w.run(today="2026-06-15")
        got = listed(w, "UNDERPAID_VS_OWN_RATE")
        assert not [k for k in got if k.startswith("CB00005")], (kind, got)
        by = "short_no_plan_price" if bills < 4 else "short_at_plan_price"
        assert (det.ema_counts.get(by), det.ema_counts.get(by + "_cents")) == (bills, 1800 * bills), (by, dict(det.ema_counts))
        w.store.close()
