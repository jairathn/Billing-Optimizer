"""Review: a question with more than 200 claims (a common drug at a cent) names the first 200 and gives their sum and their last day as if they
were all of them. The step then says another amount and another last day than the item itself, and "they are listed here"."""
from __future__ import annotations

import datetime as dt

import pytest

from remitwatch import token_drug
from remitwatch.states import day, usd
from tests.test_a_drug_at_a_token_charge_and_at_its_price import (  # noqa: F401
    KINDS, KYM, TODAY, _no_step_fails_quietly, _remits, _store, answer, clp, line, ev, pcn, questions, run)

DRUG = "J3301"              # a common injection: $50.00 at its price ($40.00 paid), and one cent on 230 doses


@pytest.mark.parametrize("kind", KINDS)
def test_the_step_says_the_items_own_amount_and_last_day(tmp_path, kind):
    s = _store(tmp_path, kind)
    for n in (1, 2, 3):
        answer(s, tmp_path, n, 5000, 4000, "2026-06-20", dos=f"2026-05-0{n}", code=DRUG)
    first = dt.date(2026, 1, 5)
    claims = [clp(pcn(n), f"W{n:05d}00", line(1, 1, code=DRUG, dos=(d := (first + dt.timedelta(days=n % 60)).isoformat())), status="1", cfi="MB",
                  dos=d.replace("-", ""), charge="0.01", paid="0.01") for n in range(100, 330)]
    _remits(s, tmp_path, claims[:210], "20260320", **KYM)               # 210 doses answered in March 2026, 20 in September
    _remits(s, tmp_path, claims[210:], "20260928", **KYM)
    f, = questions(run(s, today=TODAY))
    e, said = ev(f), token_drug.step(f, TODAY)["steps"][1]
    assert (e["doses"], e["open"], f["shortfall_cents"], f["appeal_deadline"]) == (230, 230, 230 * 3999, "2027-09-28"), (e["doses"], e["open"], f["shortfall_cents"])
    assert usd(f["shortfall_cents"]) in said and day(f["appeal_deadline"]) in said, (usd(f["shortfall_cents"]), day(f["appeal_deadline"]), said)
