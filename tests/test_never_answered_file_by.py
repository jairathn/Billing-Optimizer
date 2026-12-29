"""
A claim the payer never answered, sent on time, must reach the payer by its first-filing limit (the judge read of 11 Dec
2026). Such a claim is dated past that limit on purpose: most payers take proof of timely filing for a claim they have no
record of, so its date runs the payer's window to dispute a timely-filing denial past the limit and the item never
expires on the limit (detect._open_claim_dates; docs/OPERATIONS.md, "Claims the payer never answered"). Its step used that
later date as the day the claim "must reach the payer by", weeks before the first-filing limit itself passed.

Now detection keeps the first-filing limit in the item's evidence ('file_by'), and the step says to send it again by that
limit while it is ahead; past it, only with proof it was first sent on time, until the later date. A claim not sent on
time is dated by the limit itself, as before.

Since the hand read of the billers' list (24 Dec 2026) a limit that is days away or has passed leads the step: "Look it up
today". The day named is still the limit, never the later one, and the proof is still asked for. And while the limit is ahead
it is the item's own date too, on its row, its page and the export (unanswered.nearest_day): the later day, kept in the
evidence as 'proof_until', still closes it.

Every claim, member number, payer id, amount and date here is invented (the builders of tests/test_837_sends.py). Each
test runs detection on the server's store file and on the compact in-memory store the serverless cycle builds.
"""
from __future__ import annotations

import json

import pytest

from remitwatch import states, story
from tests.test_837_sends import _chased, _remits, _store, clm837, send
from tests.test_features import claim, svc

KINDS = ["file", "compact"]
PLAN = ("HUMANA TEST", "HUX01")                 # a commercial plan: 90 days to file, 18 months to dispute an answer
CLAIM = "CB0000W01C017"
DOS = "20260302"


def _world(tmp_path, kind: str, sent: str = "20260306"):
    """The plan paying 99213 on other claims through the spring (its usual rate, and remittances that reach the claim's due
    day), and the claim of Mar 2 sent to it on `sent`, which nothing answered."""
    s = _store(tmp_path, kind)
    send(s, tmp_path, [clm837(CLAIM, [("99213", "150.00", DOS)], payer=PLAN)], sent)
    _remits(s, tmp_path, [claim(i, svc("99213", "150.00", "82.40", "82.40", "CAS*CO*45*67.60~", dos="20260310"), dos="20260310")
                          for i in range(1, 26)], "20260501", payer=PLAN[0], payer_id="HUXRM")
    return s


def _step(s, today: str) -> tuple[dict, dict]:
    f = _chased(s, "t-" + today, today=today)[CLAIM]
    return f, story.next_step(s.conn, f["finding_id"], today=today)


def _window(s, f: dict, today: str) -> str:
    st = states.states_of(s.conn, [f], today=today)[f["finding_id"]]
    lead, end = story._verdict_window(f, st, today, "call")
    assert not lead, lead
    return end


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("today,action", [
    ("2026-05-05", "Look the claim up on Humana's portal or call: is it on file? If not, send it again now as a new claim: it must reach "
                   "Humana by May 31, 2026, its first-filing limit. After that, it goes only with proof it was first sent on time. (That limit is not confirmed for Humana: check it with them.)"),
    # days away: the limit leads (the hand read of 24 Dec 2026)
    ("2026-05-20", "Look it up today: its first-filing limit is May 31, 2026. Check Humana's portal or call; if Humana has no record of "
                   "it, send it again at once as a new claim, with proof it was first sent on time (the clearinghouse acceptance report "
                   "or EMA's submission date). (That limit is not confirmed for Humana: check it with them.)")])
def test_a_claim_sent_on_time_must_reach_the_payer_by_its_first_filing_limit_not_the_later_date(tmp_path, kind, today, action):
    """The judge's shape: sent four days after the visit, never answered. The plan's 18 months to dispute run past its 90-day
    limit of May 31, 2026, to Nov 30, 2027. In May the step, the day beside it and the sentence above it say May 31, never the
    later date, which only closes the item. On May 5 in the words of 11 Dec 2026; on May 20, with 11 days left, the limit
    leads the step and the item counts as closing within 14 days."""
    s = _world(tmp_path, kind)
    f, nxt = _step(s, today)
    ev = json.loads(f["evidence"])
    assert (f["signal"], f["payer_group"], f["appeal_deadline"], f["legal_deadline"]) == ("NO_ANSWER", "Humana", "2026-05-31", None), (
        f["signal"], f["payer_group"], f["appeal_deadline"], f["legal_deadline"])
    assert ev["file_by"] == "2026-05-31" and "file_by_early" not in ev and ev["proof_until"] >= "2027-11-30", ev
    assert f["closes_on"] >= "2027-11-30" and "The date shown is that limit" in f["deadline_basis"], (f["closes_on"], f["deadline_basis"])
    # the day after the limit, before the next analysis: still open, by the later day
    assert states.last_day(f["appeal_deadline"], f["legal_deadline"], "2026-06-01", f["closes_on"]) == f["closes_on"]
    assert states.states_of(s.conn, [f], today="2026-06-01")[f["finding_id"]]["work_state"] == "work_now"
    assert "2027" not in story.explain(s.conn, f["finding_id"], today=today)["verdict"]["sentence"]
    # where the sentence above the step names a day (a note to read first), it is the same one
    assert _window(s, f, today) == " If it has to go again, it must reach the payer by May 31, 2026, its first-filing limit."
    assert nxt["deadline"] == "2026-05-31", nxt["deadline"]
    assert nxt["route"] == "call", nxt["route"]
    assert nxt["action"] == action, nxt["action"]
    assert "2027" not in nxt["action"]
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_past_its_first_filing_limit_the_claim_goes_only_with_proof_it_was_sent_on_time(tmp_path, kind):
    """The same claim on Jun 15: its first-filing limit passed. The item stays (the plan may take proof of timely filing),
    and the step says to send it with that proof. It says at once, not "by Nov 30, 2027" as before the hand read of 24 Dec
    2026 (a day 17 months ahead reads as time to wait); that day is still the item's own, shown as its date."""
    s = _world(tmp_path, kind)
    f, nxt = _step(s, "2026-06-15")
    assert f["work_state"] == "work_now", f["state_basis"]
    assert nxt["action"] == ("Look it up today: its first-filing limit passed on May 31, 2026. Check Humana's portal or call; if Humana has "
                             "no record of it, send it again at once as a new claim, with proof it was first sent on time (the "
                             "clearinghouse acceptance report or EMA's submission date). It can go that way until Nov 30, 2027."
                             " (That limit is not confirmed for Humana: check it with them.)"), nxt["action"]
    assert nxt["deadline"] == "2027-11-30" == f["appeal_deadline"], (nxt["deadline"], f["appeal_deadline"])
    assert "proof_until" not in json.loads(f["evidence"]), f["evidence"]
    assert _window(s, f, "2026-06-15") == (" Its first-filing limit passed on May 31, 2026: it can still go again with proof it was first sent on time, "
                                           "until Nov 30, 2027.")
    s.close()


@pytest.mark.parametrize("kind", KINDS)
def test_a_claim_sent_after_its_first_filing_limit_keeps_the_limit_as_its_date(tmp_path, kind):
    """The rule's other case stays: a claim first sent after its limit was not sent on time, so its item is dated by the
    limit itself, keeps no later date, and the step names that day as before."""
    s = _world(tmp_path, kind, sent="20260605")
    _remits(s, tmp_path, [claim(i, svc("99213", "150.00", "82.40", "82.40", "CAS*CO*45*67.60~", dos="20260610"), dos="20260610")
                          for i in range(30, 35)], "20260720", payer=PLAN[0], payer_id="HUXRM")
    f = _chased(s, "late", today="2026-07-25").get(CLAIM)
    assert f is not None and f["appeal_deadline"] == "2026-05-31", f and f["appeal_deadline"]
    assert "file_by" not in json.loads(f["evidence"])
    s.close()
