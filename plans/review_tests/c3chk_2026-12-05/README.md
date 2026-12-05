# The day-after reading's check (5 Dec 2026)

The independent check of dd5a0bc (states.answered_received: an 837 dated the day after the payer's received date is the
claim the payer received) found eight problems. The fourth 4 Dec release fixes three of them, with tests of its own in
tests/test_837_sends_check.py and tests/test_sweep_fix.py:

- [0] the day-after file must go to the payer that answered (same company), so a bill to the patient's other plan the
  day after the receipt is never the claim the payer received, and its payer id never joins the payers that answered;
- [1] the day-after file's frequency must fit the answer's CLP09: a replacement is not the original the payer answered
  (unless its claim id is a newer submission of the bill), and an original is not the replacement it answered;
- [3] after a same-day answer, P1's proof names the file dated the day after as the claim the payer answered, never "none
  after the answer" beside a send dated after it.

One was refuted: [2] said the shifted received date should not cover a correction under a newer claim id sent in the
same day's files. C-3 has always read a send on or before the received date as the claim the payer answered or a copy of
it (tests/test_837_sends.py, the on_received case), and the newer claim id may have gone in the same late batch as the
original. The day-after reading makes that case match the same-day one. No test is kept for it.

The other four are older than dd5a0bc and still open. Their tests are in `rt_c3chk_older.py`, named `rt_*` so a plain
`pytest` run does not collect them; invented data only, both store kinds. Run it from the repository's root by naming
it. On the release all 8 cases fail (4 tests, 2 store kinds):

- [4] (high, moves Work now): `_resends_837` and `correction_lost` build `answered` from the payer id of every send of the
  claim id dated on or before the payment date, whatever payer it went to. A later bill to the patient's other plan
  then reads as "Sent again electronically" to the payer that denied, and the denial waits though nobody worked it.
  P1's `ours` and `answered` take other payers' ids the same way.
- [5] (high): the same day-after quirk on the answer side. P1's `answers_it` needs the answer's received date on or after
  the corrected claim's 837 date, so an answer received the day before the file date is missed and the item stays a
  follow-up in Work now instead of lost to the deadline.
- [6] (high, a judgment call): any earlier send of the claim id to the answering payer blocks the day-after reading, so a
  day-after file still reads as a resend when an older send of the id was never answered. The release narrowed this to
  sends to the answering company; the earlier send of the same company still blocks.
- [7] (high, moves Work now): with two answers of one claim id on one day, `answered_received` uses only the earliest
  received date, so the replacement that the second answer answered still reads as the denials' resend.

Before changing code for [4] and [7], measure them on a private copy (the items they move, in counts and dollars, and a
hand trace of each moved item), as every change to these rules has been.
