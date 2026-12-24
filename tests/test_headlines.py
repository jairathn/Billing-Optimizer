"""
DESIGN rule 7 (review d-7): the line a biller reads first, an item's verdict and its next step, is 20 words or fewer. The
whole sentence stays in `sentence` and `action` (and the step's text keeps every word in its fold); the headline is its
first sentence, cut at its first clause (a colon or a semicolon) when that sentence alone is longer. Measured over every
open item of the invented tests/test_ema_pages world, and over every sentence of a claim no payer answered, never sent or
rejected (remitwatch/unanswered.py), with the longest payer names the rules give.
"""
from __future__ import annotations

import re
import sqlite3

import pytest

from tests.conftest import _own_scratch_folder  # noqa: F401
from tests.test_ema_pages import _site, world  # noqa: F401

LIMIT = 20


def _words(s: str) -> int:
    return len(re.findall(r"[^\s]+", s or ""))


def test_every_verdict_and_next_step_headline_is_twenty_words_or_fewer(world, tmp_path, monkeypatch):  # noqa: F811
    from remitwatch import story
    site = _site(world, tmp_path, monkeypatch, "server")
    conn = sqlite3.connect(site.db)
    conn.row_factory = sqlite3.Row
    try:
        ids = [r[0] for r in conn.execute("SELECT finding_id FROM findings WHERE status IN ('open','in_progress') ORDER BY finding_id")]
        assert ids
        long = []
        for fid in ids:
            out = story.explain(conn, fid)
            for part in ("verdict", "next_step"):
                head = (out.get(part) or {}).get("headline") or ""
                if _words(head) > LIMIT:
                    long.append((part, _words(head), head))
    finally:
        conn.close()
    assert not long, f"{len(long)} of {2 * len(ids)} headlines over {LIMIT} words: {sorted(long, key=lambda x: -x[1])[:8]}"


FIRST, PLAN = "Medicare KY (CGS J15)", "WellCare / Ambetter (Centene) Medicare Advantage"      # (the rules' longest names)
SENT_TWICE = {"sent_837": {"first": "2026-03-05", "day": "2026-04-09", "sends": 2}, "file_by": "2026-08-29"}


@pytest.mark.parametrize("signal,evidence,says", [
    ("NOT_SENT", {"ema_status": "Batched for Printing", "not_sent": True, "since": "2026-04-08"}, "Release it from EMA's print batch"),
    ("NOT_SENT", {"ema_status": "Batched for Printing", "not_sent": True, "first_answered": {"first_payer": FIRST, "on": "2026-04-20"}},
     "Take this claim out of EMA's print batch"),
    ("NOT_SENT", {"ema_status": "Invalid", "not_sent": True}, "Read what is invalid"),
    ("REJECTED_PRE_PAYER", {"ema_status": "Rejected"}, "Open the clearinghouse's rejection"),
    ("REJECTED_PRE_PAYER", {"ema_status": "Rejected", "asked_share": {"first": FIRST}}, "Open the clearinghouse's rejection"),
    ("NO_ANSWER", {"medicare_first": {"send_by": "2027-03-02"}}, "Find Medicare's answer first"),
    ("NO_ANSWER", {"ema_bare_zero": {"on": "2026-04-20", "check_tail": "0007"}}, "Open EMA's posting on this claim"),
    ("NO_ANSWER", {"secondary_answer": {"no_reason": True, "payer": FIRST, "date": "2026-04-20"}}, "Call Medicare KY"),
    ("NO_ANSWER", {"earlier_refusal": {"codes": ["CO-27"], "on": "2026-04-20"}}, "Look up which plan covered the patient"),
    ("NO_ANSWER", {"answers_missing": {"weeks": 2, "from": "2026-04-01", "to": "2026-04-14"}}, "Look it up on"),
    ("NO_ANSWER", SENT_TWICE, "Find out why before you send it again"),
    ("NO_ANSWER", {"file_by": "2026-08-29"}, "Look it up today")])
def test_a_never_answered_claims_step_starts_with_twenty_words_or_fewer_whoever_the_payer_is(signal, evidence, says):
    """Before: 21 words for a claim in EMA's print batch at Anthem, and 29 to 35 here for a second payer's claim there, an invalid
    claim and a rejected one."""
    from remitwatch import story, unanswered
    f = {"signal": signal, "payer_group": PLAN, "payer_name": "WELLCARE MEDICARE", "payer_kind": "medicare_advantage", "service_date": "2026-03-02",
         "evidence": evidence}
    said = unanswered.says(f, "2026-11-02", "2026-09-10")
    head, _rest = story._headline(said)
    assert said.startswith(says), said
    assert 3 <= _words(head) <= LIMIT, (_words(head), head)
