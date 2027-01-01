"""A time limit a source confirms, for the tests of what happens once one has passed.

RemitWatch goes by the usual limit where nobody has confirmed a payer's own, and such a limit closes nothing by itself
(remitwatch/usual_limit.py, tests/test_a_limit_nobody_confirmed_closes_nothing.py). A test about a claim past its last day, whose payer's
limit is only the usual one, confirms it here first."""
from __future__ import annotations

import re

from remitwatch import codes


def every_limit_confirmed(monkeypatch) -> None:
    """Every limit of the tables closes an item on its last day, as if a source confirmed each: for the tests of what happens after that, and of
    the longer windows beside it."""
    monkeypatch.setattr(codes, "unconfirmed_until", lambda start, rule: None)


def confirm_filing(monkeypatch, match: str, days: int = 90) -> None:
    """The payer groups `match` names take a first claim until `days` days after the visit, as an invented manual of theirs says."""
    rule = {"match": match, "days": days, "verified": True, "label": f"an invented manual: {days} days from the date of service",
            "source": "an invented manual"}
    monkeypatch.setattr(codes, "FILING_RULES", [rule, *codes.FILING_RULES])


def confirm_appeal(monkeypatch, match: str, days: int = 180, legal: int | None = None) -> None:
    """The payer groups `match` names are asked about their answer until `days` days after their remittance (`legal`: their own later last day),
    as an invented manual of theirs says."""
    rule = {"match": match, "days": days, "verified": True, "label": f"an invented manual: {days} days from the remittance", "source": "an invented manual",
            **({"legal": {"days": legal}} if legal else {})}
    monkeypatch.setattr(codes, "APPEAL_RULES", [rule, *codes.APPEAL_RULES])


def confirm_the_tables_appeal(monkeypatch, group: str) -> None:
    """The rule the table holds for disputes with this payer group, words and days alike, as if a source confirmed it."""
    hit = [r for r in codes.APPEAL_RULES if re.search(r["match"], group) and not r.get("verified")]
    assert hit, group
    monkeypatch.setattr(codes, "APPEAL_RULES", [dict(r, verified=True) if r in hit else r for r in codes.APPEAL_RULES])
