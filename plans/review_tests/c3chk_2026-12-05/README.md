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

The other four are older than dd5a0bc. Their tests were saved in `rt_c3chk_older.py` (named `rt_*` so a plain `pytest` run
does not collect them; invented data only, both store kinds; all 8 cases failed on the fourth release). The fix of 5 Dec
2026 makes all 8 pass, and tests/test_837_sends_older.py holds the same cases with controls (each fails on the fourth
release and passes with the fix; each new clause was broken on its own to see its test fail):

- [4] (high, moved Work now): `_resends_837` and `correction_lost` built `answered` from the payer id of every send of the
  claim id dated on or before the payment date, whatever payer it went to, so a later bill to the patient's other plan
  read as "Sent again electronically" to the payer that denied. Now a send the 837 places at another company (the VA's
  network by its payer id, or a payer name the name rules place: states._837_elsewhere) never gives a payer id the
  answering payer is known by, in `answered`, in `before` and in P1. A name the rules do not place may be the answering
  payer's own name for itself, so its id still counts.
- [5] (high): P1's `answers_it` needed the answer's received date on or after the corrected claim's 837 date. Now an
  answer received the day before that date answers it too, when that day is after the claim the item's answer answered,
  no other send to the payer since that claim is dated on or before it, and the answer's CLP09 fits the corrected claim.
- [6] (a judgment call, decided by the data): any earlier send of the claim id to the answering payer blocked the
  day-after reading. Measured on the private copy (5 Dec 2026): 95% of answers are received within a week of the latest
  file dated on or before the receipt, and of the 34 answers where a send 8 or more days older blocked the reading, 14 had
  the day-after file answered on its own (a separate claim) and 20 did not. Now an older send blocks only when it is
  within a week of the receipt (states.RECEIPT_LAG_DAYS), or when the payer answered the day-after file on its own (a
  claim of the id received on or after the file's date, before the next send). With no older send on file, the reading
  is the release's (49 of 4,640 such answers have a later answer received on or after the file's date, likely a
  reprocessing of the same claim; left as released).
- [7] (high, moved Work now): with two answers of one claim id on one day, `answered_received` used only the earliest
  received date. Now each answer of the day is read by itself (states.answer_receipts, the payer's other answers of the
  claim id that day included) and the latest claim they answered is the one returned.
