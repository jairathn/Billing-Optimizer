"""Review: a dose of two syringes went out as two lines of $1.00. The corrected claim puts the price on the first line and leaves the second at $1.00
(or the claim went out so from the start). A dose counts "at the token charge when every line of it is" (token_drug._by_payer), so the question drops
the claim whole: the second syringe's $12,000.00 is in no question, on no list and in no count, beside a line of the same drug, on the same claim,
that shows the practice bought it.

docs/OPERATIONS.md names what the question leaves out (a drug always at the token charge, claims past their last day, a dose only a second payer
answered): a dose corrected in part is none of them."""
from __future__ import annotations

import pytest

from tests.test_a_drug_at_a_token_charge_and_at_its_price import (  # noqa: F401
    DRUG, KINDS, KYM, PRICE, TODAY, TOKEN, _no_step_fails_quietly, _remits, _store, clm837, clp, ev, line, pcn, prices, questions, run, send, usd)

DAY = "2026-09-10"


def _two_lines(s, tmp_path, first: tuple, second: tuple, on: str, claim: str) -> None:
    """Medicare's answer to one dose of two syringes, a line each: (charge, paid)."""
    _remits(s, tmp_path, [clp(pcn(5, claim), "W0000500", line(*first, dos=DAY) + line(*second, dos=DAY), status="1", cfi="MB", dos="20260910",
                              charge=usd(first[0] + second[0]), paid=usd(first[1] + second[1]))], on.replace("-", ""), **KYM)


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("how", ["from the start", "corrected, answered", "corrected, sent"])
def test_a_syringe_left_at_a_dollar_beside_one_at_its_price_is_asked_about(tmp_path, kind, how):
    s = _store(tmp_path, kind)
    prices(s, tmp_path)                                                         # three doses of one syringe, paid $12,000.00 each
    if how == "from the start":
        _two_lines(s, tmp_path, (PRICE, 1_200_000), (TOKEN, 80), "2026-09-28", "C017")
    else:
        _two_lines(s, tmp_path, (TOKEN, 80), (TOKEN, 80), "2026-09-28", "C017")
        assert [c[0] for f in questions(run(s, today="2026-10-01")) for c in ev(f)["claims"]] == [pcn(5)]
        send(s, tmp_path, [clm837(pcn(5, "C018"), [(DRUG, "15000.00", "20260910"), (DRUG, "1.00", "20260910")], payer=("KENTUCKY MEDICARE", "15102"),
                                  freq="7")], "20261010")
        if how == "corrected, answered":
            _two_lines(s, tmp_path, (PRICE, 1_200_000), (TOKEN, 80), "2026-11-10", "C018")
    rows = run(s, "r2", today=TODAY)
    left = [(r["signal"], r["shortfall_cents"], r["work_state"]) for r in rows.values()]
    assert sum(r["shortfall_cents"] or 0 for r in rows.values() if r["work_state"] == "work_now") >= 1_000_000, \
        f"one syringe of the two is still billed at $1.00; on the lists: {left or 'nothing'}"
