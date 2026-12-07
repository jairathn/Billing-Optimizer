# The fix round check's tests (4 Dec 2026)

The independent check of the third 4 Dec release's fix round (074f161..7324fe5) wrote these tests. They are kept here so
they are not lost, named `rt_*.py` so a plain `pytest` run does not collect them. Each uses invented data only and runs
on both store kinds. Run one from the repository's root by naming it:

    python3 -m pytest -q plans/review_tests/frchk_2026-12-04/rt_frchk_b_ndc_whole_claim_drug.py

On the release (ef1e517), 16 fail and 6 pass:

- `rt_frchk_b_ndc_one_unit_bill.py` passes: 279a18f took back the units change it found.
- `rt_frchk_a_listed_reversed_topup.py`, `test_a_top_up_that_stands_keeps_the_late_answer_off_the_count` passes: it guards
  the fix round's own rule.
- Older than this release, to fix with the next rate work (sized on the private copy in plans/HANDOFF.md's release block):
  - `test_a_reversed_top_up_lists_what_the_payer_still_owes_not_the_whole_rate`: a reversed top-up with no new answer is
    listed at the whole rate. The check's fix: size what is left from every standing answer of the payer to that line.
  - `rt_frchk_b_ndc_whole_claim_drug.py`: a whole-claim denial adds nothing for its drug line when another line has a value.
    The check's fix: add rule 10's value for each drug code in the unpaid list that has none of its own.
  - `rt_frchk_b_ndc_svc07_units.py`: a drug dose of several units paid short a unit is on no list (under the J-code too).
    The check's fix: compare the allowed amount a unit with the payer's one-unit rate for the drug that quarter.
- The Data tab's late count (new in this release; Work now is not changed by these):
  - `test_a_top_up_the_payer_took_back_leaves_the_late_answers_dollars_on_a_list_or_counted` (also: the newer answer's
    item does not net a later provider-level takeback, which is older than this release).
  - `test_a_line_whose_newer_answer_lists_nothing_keeps_its_late_dollars_counted`.
- Kept as the record of a claim the practice's data contradicts, not to be made to pass: `rt_frchk_b_ndc_drug_value.py` and
  `rt_frchk_b_ndc_paid_later.py` read SVC05 under an NDC as a package count. On the private copy all 339 NDC answers carry
  the J-code's units in SVC05 (none sends SVC07). `rt_frchk_b_ndc_story_units.py` rests on the same reading for its
  "units paid 1 of 4"; its other half is real but small: the story of an NDC answer says "paid as" the 11-digit NDC, which
  reads like a code change.

Added at the push, from the check's third lens (answer waits, the patient's credit, Medicaid names) and from the check of
the G2211 fix (baaf100). On the release: `rt_frchk_c_status4_credit_kept.py` 6 fail and 6 pass,
`rt_frchk_c_answer_wait_realtime.py` 4 and 4, `rt_frchk_c_resend_on_answer_day.py` 4 and 2, `rt_frchk_c_medicaid_names.py`
21 and 6, `rt_g2chk_deductible_no_b6.py` 4 fail. Each is sized on the private copy in plans/HANDOFF.md.

- New in this release, fix first: `rt_frchk_c_answer_wait_realtime.py` (C-2). A payer that answers the day a bill is sent
  reads two months of answer time when a few claim ids had an earlier send that nothing answered, so a resend to it comes
  due for a follow-up a month late. The check's fix: pair a same-day answer with an earlier send only when the same-day
  send has a later answer of its own, and never measure from a send nothing answered.
  Fixed on `wip/fix-c2` (#702), then mended after the fix's own review (C2-1, C2-2, C2-3). detect._answer_days_837
  reads each claim id's answers from the latest back. Where the 835 gives the date the payer received the claim
  (DTM*050), that date decides a same-day answer. Received on or after the same-day send, the answer is that send's.
  Received before it, the answer is the latest send's on or before the received date (none on file that early: not
  measured). Received the day before, it is still the same-day send's when no send is dated in the week up to that day
  (an 837 is dated by the day its file was made, sometimes the day after the payer received it). With no received date, a same-day send that a later answer
  already took is a bill sent again (7324fe5's reading kept), and any other same-day answer is that send's own. So with
  no received date a same-day answer also pairs with a bill sent again that day that never gets an answer of its own
  (turned away, or a later send of the claim id took the answer). That answer then reads 0 days for good, and the
  earlier send's wait is never measured: only a received date tells it from a payer that answers the day a bill is
  sent. Two later answers never count as the same-day send's own: the payer's reprocessing (a reversal and a new answer
  on one day, unless a replacement claim went the day of the first answer) and a second payer's crossover answer
  (unless a bill went to the second payer that day). A reversal and a new answer on two days, with no received date,
  are still read as the same-day send's own later answer. The check's C-2 file passes; tests/test_answer_wait_real_time.py
  has 125 cases on the server's store, the compact store and the serverless image round trip (60 fail on the fix
  before the mend, and 8 of the first 14 on 0acc5ab).
- Older than this release:
  - `rt_frchk_c_resend_on_answer_day.py` (C-3): a replacement claim sent on the denial's payment date, or the day before,
    is not counted as the denial's work, so Work now says nobody has worked it. The check's fix: in states._resends_837,
    count a send to the denying payer dated after the received date of the claim the answer answered (DTM*050); with no
    received date, from settled.SEND_LEAD_DAYS before the payment date when the send is a replacement or carries the
    service under a newer claim id.
  - `rt_frchk_c_status4_credit_kept.py` (C-1): when the patient's credit on the visit stays listed, a whole claim's
    denial that also carries another line's CO-16 waits under that credit, and the other line is on no list. The check's
    fix: in once.listed_once's F pass, wait under a listed credit only when the credit holds all of the item's money.
  - `rt_frchk_c_medicaid_names.py` (C-4, C-5): a Medicaid brand written with a hyphen or a slash between its words, or a
    plan's newer name, is not read as Medicaid, and Healthy Blue's commercial products written that way are. The check's
    fix: turn each run of other characters into one space before matching, and check a plan's current names before
    adding them.
  - `rt_g2chk_deductible_no_b6.py`: G2211 answers that went to the deductible with no allowed amount (no AMT*B6). A listed
    G2211 at such a payer can have no amount, and when a contractual write-down sits beside the deductible each answer is
    read as a denial. The check's fix: take paid plus the patient's share (PR-1, 2, 3) as the allowed amount, and count a
    zero-paid answer whose other reasons are contractual write-downs (CO-45, CO-253) as covered.
- The check's verifiers added two. `rt_frchk_a_ver_split_and_overcount.py` (8 fail on the release): the late count drops
  the other line of a claim the payer answered in two parts, told apart by its control number or its modifier, and it
  counts $5.00 too much when two lines of one code have no control numbers (Data tab only).
  `rt_frchk_c_ver_c1_default_switches.py` (2 fail and 2 pass): C-1 with every switch as shipped, a visit answered CO-50
  (so the patient's payment stays a refund) beside a biopsy's CO-16.
