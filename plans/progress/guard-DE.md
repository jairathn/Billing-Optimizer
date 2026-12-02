# guard-DE: same-day procedure ranking and expected amounts (progress)

Branch `wip/guard-DE`, from `wip/integ` (dcc7194). Not pushed, not merged. Built on the uncommitted partial work two
earlier, interrupted runs left in `fx/guard-D` (day ranking, on member-core) and `fx/guard-E` (sizing, on 52cf5eb): both
read, ported onto wip/integ, reviewed and changed where they were wrong (below).

Clusters: wave 1 K12, K13, K14 (`w1_causes.txt`); wave 2a `cluster:coding` K6 and K12, `cluster:denials` R (amounts).

## Per cluster

### K12: second procedure rightly paid at half; the day's higher procedure not found (6 items, all wrong)
- Verdict: fixed.
- Change (detect.py, `_settle_mppr_candidates`, `_rank_day`, `_facility_priced`, `_billed_at_facility`,
  `_retire_settled_days`; ema_checks.py `ema_denials`, `_paid_day_procedures`, `_worth_more_paid`):
  - The day is the person's: the same bill, or one person by member number and first name, or by the whole name
    (`_same_person`; member-core's rule kept: the core only where a name confirms it). A member id written with a suffix
    on one remittance no longer splits the day. Same clinician, or the same group (payee) where a claim names none.
  - Each line is ranked by its own setting's rate: a claim the 837 billed from a surgery center and the payer allowed its
    facility rate, or its share of it, is a facility line whatever place of service the remittance echoes.
  - The day is judged by its total: a later procedure paid above its share is not short; the highest-valued one paid
    below its rate is owed only what the day as a whole owes (the payer may take one procedure's cut from another line).
  - EMA-only denials (C5): a procedure the payer paid at its second-procedure share beside a higher one it paid on the
    patient's claims that day is paid, not denied.
  - An item the day now settles leaves by the self-check's `retired` route (counter named), unless a person worked it.
- Tests: tests/test_day_ranking.py (both store kinds): the suffixed member id (5e2bd146, a3613c56), another person's
  name keeps the item, the facility setting from the 837 (c80cceb5) and its control without an 837, the day paid in full
  plus half spread over two lines (2be8ea08) and a day short by the top's part, the group's day, another clinician's
  repair, the retired route with a worked item kept, the EMA-only cases (9a116d67), zero and negative answers.
- Break check: see "Break checks" below.
- Left: 35d83208 is a SECOND_RATE item (the owner's line, out of the billers' list already).

### K13: every procedure of the day cut; the money on the wrong line at the smaller half (11 items, right amount off)
- Verdict: fixed.
- Change (detect.py `_every_procedure_cut`, `_procedure_worth`, `_year_rate`, `_emit_day`, `_move_day_item`,
  `_close_fixed_day`): the item names the top procedure's claim and line and lists its missing half, sized by the payer's
  own rate for its setting and its service year (that year's rate record, or three or more of that year's lines agreeing,
  its halves counted: a 2026 day is never sized by the 2025 rate), never more than the day as a whole owes. Only where
  the top's rate is weak does it fall back to the lesser half on the candidate line, and the title says why.
- The move and people's work: the item's id is now the top line's own. The item the day had on the candidate's line
  leaves by a route the vanished self-check knows: the new item names it in its 'folded' list (rule `day_item_moved`),
  and save hands its work to the new item (heir keys). Where a person worked the item on the candidate's line (and
  nobody one on the top's line), it stays there under its id, with their status and notes, sized and worded as the top's
  (evidence `reprocess`, `kept_on_worked_line`). The reverse move (back to the candidate line) folds the same way.
- Tests: tests/test_day_ranking.py: the top line's missing half and id, the 2026 rate over the 2025 one, a weak top rate
  falling back with its title, a leap day, a year end, the repair billed twice (one item), the move by the `folded`
  route (selfcheck.check_vanished finds it), the worked item kept on its line, a note written while the run ran carried
  to the new item. tests/test_plan_rates.py: three tests updated to the new rule (the top's half on its own line).

### K14: an amount from a yardstick that does not fit (11 items, right amount off)
- Verdict: partly fixed.
- Change (detect.py):
  - `answered_worth`: a denied service is worth what the payer itself paid for it on an answer whose payment it took back
    (a reversal or a recoupment: `_gone`), before or after the denial, unless it paid the service again since and that
    stands; plus what that answer's claim paid on its other services that the new answer allows alike and no longer pays
    (`_shifted_by_denial`: the deductible the denial moved onto them), never more than the line's allowed then. Else, for
    traditional Medicare, its 80 percent share where another payer paid the coinsurance (0615a1ee, 1ee2ea96, fed32e5d).
  - `_unpaid_rank`, `_day_procedures`: a denied procedure is ranked with the day's procedures, its claim's and the
    person's other bills that day (9e3c6cc9 and the denials R second procedures).
  - `price_unanswered_lines`, `_unanswered_rate`, `_ema_allowed`, `_load_ema_allowed`, `_ema_keys_of`, `_tier_of_837`:
    claims no payer answered are priced line by line, every reducible procedure ranked; a PA's or NP's claim at the PA/NP
    rate once the 837 names its clinician (653c1879, 80b1965b); a code the payer's remittances never priced by EMA's own
    postings (the patient's own allowed amount from that payer, else the payer's), read from EMA's payments
    (ema_line_payments), never from ema_lines' allowed column, which adds up every posting row (above the charge on 157,289
    of 175,679 lines on the private copy); a payer with no remittance and nothing in EMA has no yardstick, said in the
    basis and ranked last (selfcheck.expected_value).
  - `_yardstick`: a payer's own few amounts that agree come before Medicare's fee for a plan that follows it.
- Left: 4b099323 (REMIT_NOT_POSTED: ema_checks.unposted_remits' left amount, another unit's), fef33ec4 (no right amount
  in the gold), a9c6d34e (see the measurement).

### coding K6: wrong amount (secondary paid, takeback, NP share, facility second procedure) (5 items: 3 amount off, 2 wrong)
- Verdict: fixed for 61ab8de9, 46d6ea96, b1ea2c91 (answered_worth), 8cc6b9aa (`_tier_from_837`: a line whose
  remittance names no clinician takes its 837's clinician type for the rules, the baselines left as they were) and
  abb636ed's amount (`_facility_claims` in the multiple-procedure branch: a second procedure billed from a surgery center
  measured against the facility rate). abb636ed's worked status is guard-A's.
- Tests: tests/test_expected_amounts.py sections 5 and 6.

### coding K12: underpaid against the payer-wide rate when the product's own rate was paid (3 items, wrong)
- Verdict: fixed (narrowly; insurer-map's product key can replace it when it is merged).
- Change: `_own_product_amount`, `_product_keys`: a line allowed exactly what its own product pays the code (payer group,
  claim filing indicator, office state, clinician type, setting, year and part; its plan's lines first, three or more,
  that amount on two in three and on another line) is no one-off underpayment. Never for a reducible procedure paid
  about half the payer's rate (the day's matter), never where the office's state is not known.
- Tests: tests/test_expected_amounts.py (HMO product with a PPO control; two lines prove nothing).

### denials R: listing right, amount wrong (8 items)
- Verdict: partly fixed. The second procedures (12cbcdd3, 1b4018e0, 45b4c078) and the Medicare reversal (28b4d569) by
  the rules above. 277db0e0 (an unposted PLB recoupment) is guard-B's and guard-C's. d498a3c9 (Aetna 13121): the
  payer's own lines are one in the 2026 office setting and three in 2024, too few for a yardstick of its own by today's
  rules; a yardstick from the payer's own lines of other years is a follow-up. 38d85a2f and b5973c3f: owner question
  below.

## Owner question
- A Medicaid plan's patient-group denial (PR-288, referral absent) is sized at what the plan put on the patient, the
  owner's decision 2 of 2026-11-26 ("Medicare and Medicaid follow the same rule"). The review says the plan pays $50.32
  and $84.20 for these visits, and a Medicaid patient usually cannot be billed for a missing referral. Should a
  Medicaid plan's PR-288 item be sized at the plan's own rate (worked by getting the referral and billing the plan)?

## Existing tests changed (the behavior they encoded is the one the review found wrong)
- tests/test_plan_rates.py: the every-cut day now lists the top procedure's missing half on its own line (3 tests).
- tests/test_ema_wiring.py: a code billed twice and both denied: the second lesion is the day's second procedure, so
  the items ask $300.00 and $150.00, and the recovery counted is at most what each asked (review money-4).

## Break checks
(filled in below)

## Measurement
(filled in below)
