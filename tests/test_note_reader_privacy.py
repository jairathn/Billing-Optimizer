"""
What the note reader sends never carries the row's patient (the checker's findings on the note reader, 2 Dec 2026):
- each half of a hyphenated surname, and the name written without its accents, is removed like the whole name;
- a date labelled as a birth date is removed as [DOB] before dates become tokens, so it can never come back into the
  sentence the item shows.
Every name, note and date here is invented.
"""
from __future__ import annotations

from remitwatch import note_reader as nr


def test_each_half_of_a_hyphenated_surname_and_the_name_without_its_accents_stay_out():
    idents = nr.identifiers(name="Testerly-Sample, Renée", mrn="MRN0001", claim_id="CL0001")
    sent, _ = nr.prepare("Spoke w/ TESTERLY re claim. Sample family called back; Renee asked about the bill. "
                         "Testerly Sample paid nothing yet.", idents)
    for word in ("Testerly", "TESTERLY", "Sample", "Renee", "Renée"):
        assert word not in sent, (word, sent)
    assert "family called back" in sent and "paid nothing yet" in sent, sent


def test_a_birth_date_never_becomes_a_token_that_comes_back_into_the_sentence():
    sent, dates = nr.prepare("Pt DOB 3/4/1950. Called payer 5/6/26, allow 30 days. Date of birth: Mar 4, 1950.", [])
    assert "[DOB]" in sent, sent
    assert all("1950" not in d and d != "3/4" for d in dates.values()), dates
    assert "3/4/1950" not in sent and "1950" not in sent, sent
    assert any(d == "5/6/26" for d in dates.values()), dates           # the work's own date is still read
