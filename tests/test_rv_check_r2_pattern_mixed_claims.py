"""Release check of wip/rv-fix (F1, 0cb7d52): T-N4 treats a new routine-rate review and one-off items of its claims alike,
claim by claim, also when its claims are on both sides of their due dates.

detect.save's T-N4 drops a new rate item whose due date (appeal_deadline) has passed. A one-off item is due on its own
claim's target date; a review is due on the last of its claims' due dates (0cb7d52). The release check found that a review
first made with some claims past their target and some inside it was made with every claim: the claims a one-off item would
never have been made for (T-N4 drops each of them) were listed, counted in its dollars and its claims.

What the code does now (Detector._listed_or_due): the reason for a review still reads every line (the payer's routine), but
a claim already past its own due date joins the review only when the review on file already lists it (by its line, or by
its claim row). Any other such claim is the one-off item it would be, which save makes only when that item is on file. So a
new review lists the claims one-off items of them would list, and a review on file keeps the claims it lists. Its reason still
counts every line, so its note says how many of them it leaves out (detect._left_out_note).

The fixer's own world (tests/test_rv_check_pattern_dates.py: _both, _feed with the second batch): five FEP visits on a
remittance of 10 December 2024 (due 8 June 2025, the payer's own last day 10 December 2026) and five on one of 10 January
2025 (due 9 July 2025). The first analysis runs on 20 June 2025: the first batch is past its due date, the second is not.
As one-off items, only the second batch's five are made ($88.00), and the review lists the same five. Every name, number
and amount is invented. Both store kinds."""
from __future__ import annotations

import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from remitwatch import detect as det_mod  # noqa: E402
from tests.test_review_rates import claim  # noqa: E402
from tests.test_rv_check_pattern_dates import FEP, SHORT, _both, _claims_listed, _clock, _env, _listed, kind  # noqa: E402,F401
from tests.test_sizes_and_rates import World  # noqa: E402


def _probe(w, _d):
    rows = _listed(w)
    return _claims_listed(rows), sum(r["shortfall_cents"] or 0 for r in rows), sorted({r["signal"] for r in rows})


def test_a_new_review_with_claims_on_both_sides_of_their_due_dates_lists_what_one_offs_list(tmp_path, kind, monkeypatch):
    got = _both(tmp_path, kind, monkeypatch, ["2025-06-20"], _probe, second=True)
    pattern, one_off = got[("pattern", "2025-06-20")], got[("one_off", "2025-06-20")]
    assert len(one_off[0]) == 5 and one_off[1] == 5 * SHORT, one_off     # the second batch only: T-N4 drops the first's
    assert (len(pattern[0]), pattern[1]) == (len(one_off[0]), one_off[1]), (
        f"a new review lists {len(pattern[0])} claims (${pattern[1] / 100:.2f}); one-off items of the same claims list "
        f"{len(one_off[0])} (${one_off[1] / 100:.2f}): T-N4 let in the claims past their due dates with the review", pattern, one_off)
    assert pattern[0] == one_off[0] and pattern[2] == ["SECOND_RATE"], pattern


def test_control_a_review_on_file_keeps_the_claims_it_lists_past_their_due_dates(tmp_path, kind, monkeypatch):
    """Made on 15 January 2025, inside every claim's due date: the review lists all ten claims, as ten one-off items would.
    On 20 June 2025 the first batch is past its due date and inside the payer's own last day: one-off items on file stay
    listed, and so do the review's claims (the review on file lists them). Only a claim new to the review is left to its
    one-off item."""
    got = _both(tmp_path, kind, monkeypatch, ["2025-01-15", "2025-06-20"], _probe, second=True)
    for day in ("2025-01-15", "2025-06-20"):
        pattern, one_off = got[("pattern", day)], got[("one_off", day)]
        assert len(one_off[0]) == 10 and one_off[1] == 10 * SHORT, (day, one_off)
        assert (pattern[0], pattern[1]) == (one_off[0], one_off[1]), (day, pattern, one_off)


def test_a_claim_new_to_a_review_on_file_and_past_its_due_date_is_left_out_as_its_one_off_is(tmp_path, kind, monkeypatch):
    """The second batch is read first: on 20 June 2025 the review lists its five claims, as five one-off items would. The
    first batch's remittance (10 December 2024, due 8 June 2025) is read only after: on 25 June 2025 its claims are past
    their due date and new to the review on file, so the review leaves them out, as no one-off item of them is made, and
    keeps the five it lists."""
    got = {}
    for mode in ("pattern", "one_off"):
        with monkeypatch.context() as m:
            if mode == "one_off":
                m.setattr(det_mod, "SECOND_RATE_MIN_LINES", 10 ** 6)
            (tmp_path / mode).mkdir()
            w = World(tmp_path / mode, kind)
            w.remit([claim(100 + i, "99214", "223.65", "117.60", dos="20241101") for i in range(25)], "20241201")
            w.remit([claim(300 + i, "99214", "223.65", "100.00", dos="20241103", plan=FEP) for i in range(5)], "20250110")
            _clock(m, "2025-06-20")
            w.run(today="2025-06-20")
            got[(mode, 1)] = _probe(w, None)
            w.remit([claim(200 + i, "99214", "223.65", "100.00", dos="20241102", plan=FEP) for i in range(5)], "20241210")
            _clock(m, "2025-06-25")
            w.run(today="2025-06-25")
            got[(mode, 2)] = _probe(w, None)
            w.store.close()
    for run in (1, 2):
        pattern, one_off = got[("pattern", run)], got[("one_off", run)]
        assert len(one_off[0]) == 5 and one_off[1] == 5 * SHORT, (run, one_off)
        assert (pattern[0], pattern[1]) == (one_off[0], one_off[1]), (run, pattern, one_off)
        assert pattern[2] == ["SECOND_RATE"], (run, pattern)


def _note(w, _d):
    return [json.loads(r[0]).get("note") or "" for r in w.store.conn.execute(
        "SELECT evidence FROM findings WHERE signal='SECOND_RATE' AND COALESCE(stale,0)=0")]


def test_the_reviews_note_says_how_many_of_the_payers_lines_it_leaves_out(tmp_path, kind, monkeypatch):
    """The reason counts the payer's routine on all ten lines ("10 of the 10 lines are under the plan"). A new review that
    lists five says the other five were past their due dates before any review listed them, so its counts and its claims
    add up for a person checking it by hand. One made inside every claim's due date leaves nothing out and says nothing of
    it."""
    said = "The payer paid this amount on 10 lines in all. 5 of them were past their due dates before any review listed them"
    for sub, day, left_out in (("late", "2025-06-20", True), ("inside", "2025-01-15", False)):
        (tmp_path / sub).mkdir()
        notes = _both(tmp_path / sub, kind, monkeypatch, [day], _note, second=True)[("pattern", day)]
        assert len(notes) == 1 and "10 of the 10 lines" in notes[0], notes
        assert (said in notes[0]) is left_out, (day, notes[0])


def test_the_left_out_sentence_reads_right_for_one_line_and_after_a_note_with_no_full_stop():
    """The note with no reason the remittances show ends with no full stop; one line left out is said in the singular."""
    assert det_mod._left_out_note("No reason explains it. Ask the payer once", 6, 1) == (
        "No reason explains it. Ask the payer once. The payer paid this amount on 6 lines in all. 1 of them was past its due "
        "date before any review listed it, so it is not listed here.")
    assert det_mod._left_out_note("A plan reason. Check it.", 7, 2) == (
        "A plan reason. Check it. The payer paid this amount on 7 lines in all. 2 of them were past their due dates before "
        "any review listed them, so they are not listed here.")
