"""Review: a supplement that answers as a first payer does (claim status 1, reason 23 for what Medicare paid) is taken for the first payer.

docs/OPERATIONS.md: "the second payer's (a supplement, often with claim status 1 and reason 23)"; detect._after_other_payer: "A supplement
answering with claim status 1 pays its share as second payer, never the primary's payment". token_drug._by_payer reads the status alone."""
from __future__ import annotations

import pytest

from remitwatch import token_drug
from tests.test_a_drug_at_a_token_charge_and_at_its_price import (  # noqa: F401
    DRUG, KINDS, MEDICARE, PRICE, SECOND, TOKEN, _no_step_fails_quietly, _remits, _store, answer, clp, ev, pcn, questions, run)

TODAY = "2026-12-01"


def supplement(s, tmp_path, n: int, charge: int, medicare_paid: int, share: int, on: str, dos: str) -> None:
    """The supplement's answer: status 1, what Medicare paid in reason 23 (OA), the rest paid, nothing left."""
    usd = lambda c: f"{c / 100:.2f}"            # noqa: E731
    seg = f"SVC*HC:{DRUG}*{usd(charge)}*{usd(share)}**1~DTM*472*{dos.replace('-', '')}~CAS*OA*23*{usd(charge - share)}~AMT*B6*{usd(share)}~"
    _remits(s, tmp_path, [clp(pcn(n), f"W{n:07d}", seg, status="1", cfi="12", dos=dos.replace("-", ""), charge=usd(charge), paid=usd(share))],
            on.replace("-", ""), **SECOND)


@pytest.mark.parametrize("kind", KINDS)
def test_the_question_is_medicares_when_the_supplement_answers_with_status_1(tmp_path, kind):
    """A token dose Medicare paid 80 cents of on Sep 28 and its supplement 20 cents on Oct 12. The claim to correct is Medicare's: a reopening
    within a year of its first answer."""
    s = _store(tmp_path, kind)
    for n, day in ((1, "2026-05-04"), (2, "2026-05-11"), (3, "2026-05-18")):        # three doses at the price, paid by Medicare and a second payer
        answer(s, tmp_path, n, PRICE, 960_000, "2026-06-01", dos=day, left=240_000)
        answer(s, tmp_path, n, PRICE, 240_000, "2026-06-15", dos=day, who=SECOND, cfi="12", status="2")
    answer(s, tmp_path, 5, TOKEN, 80, "2026-09-28", dos="2026-09-10", left=20)
    supplement(s, tmp_path, 5, TOKEN, 80, 20, "2026-10-12", "2026-09-10")
    rows = questions(run(s, today=TODAY))
    assert [f["payer_group"] for f in rows] == [MEDICARE], [(f["payer_group"], token_drug.step(f, TODAY)["steps"][1]) for f in rows]
    assert rows[0]["appeal_deadline"] == "2027-09-28", rows[0]["appeal_deadline"]


@pytest.mark.parametrize("kind", KINDS)
def test_the_price_is_medicares_own_when_the_supplements_answer_with_status_1(tmp_path, kind):
    """Medicare paid three doses at the price $9,600.00 each and a supplement (status 1) the other $2,400.00: Medicare HAS paid doses at the price."""
    s = _store(tmp_path, kind)
    for n, day in ((1, "2026-05-04"), (2, "2026-05-11"), (3, "2026-05-18")):
        answer(s, tmp_path, n, PRICE, 960_000, "2026-06-01", dos=day, left=240_000)
        supplement(s, tmp_path, n, PRICE, 960_000, 240_000, "2026-06-15", day)
    answer(s, tmp_path, 5, TOKEN, 80, "2026-09-28", dos="2026-09-10", left=20)
    f, = questions(run(s, today=TODAY))
    e = ev(f)
    assert (e["price_from"], e["price_first_cents"], e["price_second_cents"]) == ("payer", 960_000, 240_000), token_drug.step(f, TODAY)["do"]
