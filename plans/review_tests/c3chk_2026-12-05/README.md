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
does not collect them; invented data only, both store kinds; all 8 cases failed on the fourth release). The fixes of 5
Dec 2026 (eae2beb, with [4] redone in baf0baf) make all 8 pass, and tests/test_837_sends_older.py holds the same cases
with controls, 54 cases in all (each fails on the fourth release or on eae2beb's first [4], and passes with the fix; each
new clause was broken on its own to see its test fail). The check rated three of the four high. Measured on the private
copy of 24 Nov, none of the four moves a Work now item (3,032 items, $1,227,936.15, before and after) or changes any
item's state:

- [4]: `_resends_837` and `correction_lost` built `answered` from the payer id of every send of the claim id dated on or
  before the payment date, whatever payer it went to, so a later bill to the patient's other plan could read as "Sent
  again electronically" to the payer that denied. The first fix (eae2beb) left out every send whose payer name the name
  rules place at another company. On the private copy it moved 5 items, all 5 wrongly: the practice's 837s send some of
  a Medicaid plan's claims under the name of the state's Medicaid program, which the name rules place at another
  company, so the plan's own resends stopped counting (2 timely-filing items, $101.33, went back into Work now; 3
  referral items, $150.99, came out of it; 3 more named the wrong payer). baf0baf takes the ids from the claim the
  payer received instead (states._known_ids): the payer's 835 says when it received the claim; the latest send of the
  claim id dated on or before that day (or dated the day after it and going to the payer's company, the day-after
  reading) that does not go elsewhere is that claim, whatever name it carries, and its payer id is the payer's; the
  other sends by then count unless placed elsewhere; a send after that day gives no id. With no received date, or no
  send on file by then, the release's rule stands. Measured, it touches one bill and moves no item: 2 of its items now
  say the later bills went to Medicare, which Medicare's own 835s prove (the release said they were sent again to the
  payer that denied), and 5 of its items (those 2 among them) lose one day from the scoreboard's Worked: a bill to
  Medicare dated the denial's own day, which the release read as a resend to the payer that denied. A bill to another
  payer counts as work when that payer received it after the denial (the 835 rule), so its later days stay.
- [5] (the check said high): P1's `answers_it` needed the answer's received date on or after the corrected claim's 837 date. Now an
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
- [7] (the check said high): with two answers of one claim id on one day, `answered_received` used only the earliest
  received date. Now each answer of the day is read by itself (states.answer_receipts, the payer's other answers of the
  claim id that day included) and the latest claim they answered is the one returned.

Left as released after a second independent check of these fixes (5 Dec 2026). Finding 5: a bill of the same claim id to
the patient's other plan, under a name the rules do not place, dated before the payer received its own claim, still
lends that plan's id to the payer; a later bill to the other plan can then read as sent again to the payer that denied
(C-3), and on the P1 side the same layout can read a corrected claim to the payer as not reaching it. With it, the three
cases the fixes document: (a) with no received date, or the payer's own claim not on file by then, a bill to the other
plan between the receipt and the answer still gives its id; (b) when the name rules place every send by the received
date elsewhere and two went to different payer ids, the latest is taken as the claim received; (c) a send after the
received date under a name the rules do not place no longer gives its id (the release counted it). A candidate fix for
finding 5 and (a) to (c) was built and measured on the private copy of 24 Nov: it moved no Work now item and no state, so
it was not shipped. Each item's proof names the send it relied on and where that send went, so a person checking an item
sees it.
