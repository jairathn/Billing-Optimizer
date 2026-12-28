"""Review: the price of each dose at the token charge is looked for in the whole list of the drug's paid doses, one dose at a time (token_drug._price).
Twice as many doses take four times the work: a common injection (J3301) goes out thousands of times a year."""
from __future__ import annotations

import datetime as dt

from remitwatch import token_drug
from tests.test_a_drug_at_a_token_charge_and_at_its_price import KYM, TODAY, _no_step_fails_quietly, _remits, _store, clp, line, pcn, questions, run  # noqa: F401

DRUG = "J3301"


def _looked_at(tmp_path, monkeypatch, n: int) -> int:
    """How many paid doses the run reads to price n doses at the token charge beside n at their price."""
    (tmp_path / str(n)).mkdir()
    s = _store(tmp_path / str(n), "compact")
    first = dt.date(2026, 5, 1)
    claims = []
    for i in range(2 * n):
        cents, d = (1, 1) if i % 2 else (5000, 4000), (first + dt.timedelta(days=i % 90)).isoformat()
        claims.append(clp(pcn(i + 1), f"W{i:05d}00", line(*cents, code=DRUG, dos=d), status="1", cfi="MB", dos=d.replace("-", ""),
                          charge=f"{cents[0] / 100:.2f}", paid=f"{cents[1] / 100:.2f}"))
    _remits(s, tmp_path / str(n), claims, "20260920", **KYM)
    read, price = [0], token_drug._price

    def counted(pool, *rest):
        read[0] += len(pool)
        return price(pool, *rest)
    monkeypatch.setattr(token_drug, "_price", counted)
    f, = questions(run(s, today=TODAY))
    monkeypatch.setattr(token_drug, "_price", price)
    assert f["title"].startswith(f"{DRUG} went to")
    return read[0]


def test_twice_the_doses_take_twice_the_work(tmp_path, monkeypatch):
    small, large = _looked_at(tmp_path, monkeypatch, 40), _looked_at(tmp_path, monkeypatch, 80)
    assert large <= 3 * small, (small, large)
