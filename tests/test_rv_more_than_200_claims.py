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
@pytest.mark.parametrize("same", [True, False], ids=["patients who had it at its price", "patients who never did"])
def test_the_step_says_the_items_own_amount_and_last_day(tmp_path, kind, same):
    """The three doses at the price are of three patients, who had all the others too, or of three who had no other."""
    s = _store(tmp_path, kind)
    for n in (1, 2, 3):
        answer(s, tmp_path, n, 5000, 4000, "2026-06-20", dos=f"2026-05-0{n}", code=DRUG)
    first = dt.date(2026, 1, 5)
    claims = [clp(pcn(n), f"W{n % 3 + 1 if same else n:05d}00", line(1, 1, code=DRUG, dos=(d := (first + dt.timedelta(days=n % 60)).isoformat())), status="1", cfi="MB",
                  dos=d.replace("-", ""), charge="0.01", paid="0.01") for n in range(100, 330)]
    _remits(s, tmp_path, claims[:210], "20260320", **KYM)               # 210 doses answered in March 2026, 20 in September
    _remits(s, tmp_path, claims[210:], "20260928", **KYM)
    f, = questions(run(s, today=TODAY))
    e, told = ev(f), token_drug.step(f, TODAY)
    said, cents = told["steps"][1], f["shortfall_cents"] if same else e["if_bought_cents"]
    assert (e["doses"], e["open"], cents, f["appeal_deadline"]) == (230, 230, 230 * 3999, "2027-09-28"), (e["doses"], e["open"], cents)
    assert usd(cents) in said and day(f["appeal_deadline"]) in said, (usd(cents), day(f["appeal_deadline"]), said)
    # what it says of the patients is said of them all, though it names 200 claims
    words = "though the same patients had it at its price on other days" if same else "None of these patients ever had it at its price"
    assert words in told["do"] and " of the 200 claims" not in told["do"] and "one answer" not in " ".join(told["steps"]), told
