# guard-DE: same-day procedure ranking and expected amounts (progress)

Branch `wip/guard-DE`, from `wip/integ` at dcc7194. Not pushed, not merged. Commits:
- 7c7e7a6: the work of an earlier, interrupted run of this unit (built on the uncommitted partial work of two runs before
  it, `fx/guard-D` and `fx/guard-E`, read, ported onto wip/integ and changed where they were wrong).
- ad357f4, f2e9c2e, 5cab348 (this run): what the earlier run left uncommitted (kept), the fixes the covering tests and
  the measurement on the private copy showed were needed (below, "What the mend changed"), and smaller indexes.
- d17d23a (the second mend, 2026-12-02): the independent checker's two blocking findings on 2b4e25e (below, "The second
  mend"). wip/integ already holds 2b4e25e; the integrator merges d17d23a and this file's update on top of it.

Clusters: wave 1 K12, K13, K14 (`w1_causes.txt`); wave 2a `cluster:coding` K6 and K12, `cluster:denials` R (amounts).

## Per cluster

### K12: second procedure rightly paid at half; the day's higher procedure not found (6 items, all wrong)
- Verdict: fixed. All six leave the billers' list on the copy (35d83208 is SECOND_RATE, the owner's line).
- Change (detect.py `_settle_mppr_candidates`, `_rank_day`, `_day_person`, `_facility_priced`, `_facility_figure`,
  `_billed_at_facility`, `_retire_settled_days`; ema_checks.py `ema_denials`, `_paid_day_procedures`, `_worth_more_paid`):
  - The day is the person's: the same bill, or one person by member number and first name (the number's core, with or
    without the payer's plan prefix, member-core's rule kept: the core only where a name confirms it), or the whole name
    with one member number the other's plus a person code of one or two digits. The same whole name under another member
    number is two people. On the copy, the K12 examples' two claims carry the plan-prefix form (9 against 12 characters,
    the same core), not a suffix as the cluster text said; both forms are covered and tested.
  - Same clinician, or the same group (payee) where a claim names none; the same payer group.
  - Each line ranked by its own setting's figure: a claim the 837 billed from a surgery center and allowed the payer's
    facility figure (its facility rate, else its own office rate at the fee schedule's facility share), or its share of
    it, is a facility line whatever place of service the remittance echoes.
  - The day judged by its total: a later procedure paid above its share is not short; the highest-valued one paid below
    its rate is owed only what the day as a whole owes (the payer may take one procedure's cut from another line).
  - EMA-only denials (C5): a procedure paid at its second-procedure share beside a higher one on the patient's claims that
    day is paid, not denied (9a116d67 and 24ccdd4b leave).
  - Every item a day now settles leaves by the self-check's `retired` route with its counter, unless a person worked it.
- Tests: tests/test_day_ranking.py (both store kinds): the suffixed member id; the same whole name under five member
  number shapes (one or two digits after the number: one person; three, or another number: two people); another first
  name; the facility setting from the 837 and its control; the day paid in full plus half spread over two lines; a day
  short by the top's part; the group's day; another clinician's repair; the retired route with a worked item kept; the
  EMA-only cases; zero and negative answers.
- Break checks: seen failing and restored exactly (below).
- Left: nothing of the cluster.

### K13: every procedure of the day cut; the money on the wrong line at the smaller half (11 items, right amount off)
- Verdict: fixed. On the copy, ten items moved to the top procedure's line at exactly the reviewer's amount ($346.96,
  $308.56 three times, $331.94 three times, $378.76, $284.57, $346.95 for $346.96); ae9f5cd8 stays on its line at the
  reviewer's $34.10 (the repair paid in full offsets most of it).
- Change (detect.py `_every_procedure_cut`, `_procedure_worth`, `_year_rate`, `_emit_day`, `_move_day_item`,
  `_close_fixed_day`): the item names the top procedure's claim and line and lists its missing half, sized by the
  payer's own rate for its setting and its service year (a 2026 day is never sized by the 2025 rate), never more than the
  day as a whole owes. Only where the top's rate is weak does it fall back to the lesser half, and the title says why.
- The move: the item's id is the top line's own. The item the day had on the candidate's line leaves by a route the
  vanished self-check knows: the new item names it in its 'folded' list (rule `day_item_moved`), and the save hands its
  work to the new item (heir keys). Where a person worked the item on the candidate's line, it stays there under its id,
  their status and notes kept, sized and worded as the top's.
- Six more items of the same pattern, judged right as listed (0d490784, 6f6d2f82, 850871c5, bd232d00, e491c0f3,
  e67edfe8), moved the same way, now at the top's missing half ($294.72 and $289.17 where they asked $292.56 and $287.49).
  They are still on the list, under the top line's id; the gold check counts them as "RIGHT left" because it follows ids.
- Tests: tests/test_day_ranking.py: the top line's missing half and id, the 2026 rate over the 2025 one, a weak top rate
  falling back with its title, a leap day, a year end, the repair billed twice, the move by the `folded` route, the worked
  item kept on its line, a note written while the run ran carried to the moved item. tests/test_plan_rates.py: three tests
  updated to the new rule (the top's half on its own line).
- Left: nothing of the cluster.

### K14: an amount from a yardstick that does not fit (11 items, right amount off)
- Verdict: fixed for 8 of 11, one by design elsewhere, two left.
  - Now at the reviewer's amount: 0615a1ee $563.48, 1ee2ea96 $243.01, fed32e5d $292.23 (the payment Medicare took back),
    3b847ce1 and 5cd0f45d $628.90 (SIHO: the patient's own allowed amount in EMA), 653c1879 $256.17 and 80b1965b $273.03
    (the NP's claims at the PA/NP rate), 9e3c6cc9 $339.20 (Humana's own 14040 at the second procedure's share).
  - 4b099323 (REMIT_NOT_POSTED): ema_checks.unposted_remits' left amount, another unit's, left alone as asked.
  - fef33ec4: $266.78 now ($294.15 before); the review gives no amount.
  - a9c6d34e: no row in the base's run either (its item left before this unit). The count of one charge listed by two EMA
    exports is right on the base already; tests/test_expected_amounts.py keeps it as a guard (it passes on the base).
- Change (detect.py):
  - `answered_worth`: a denied service is worth what the payer itself paid for it on an answer whose payment it took back,
    unless it paid the service again since and that stands, plus the deductible the denial moved onto the claim's other
    lines (`_shifted_by_denial`). Else, for traditional Medicare, its 80 percent where another payer's payment of the
    coinsurance stands, but not where Medicare paid the service again since (the whole worth came back: the mend).
  - `_unpaid_rank`, `_day_procedures`: a denied procedure is ranked with the day's procedures, its claim's and the
    person's other bills that day (the same person rule as K12: never the name alone). Not where the line's own answer
    priced it above a later procedure's share (`_priced_as_first`: the charge less CO-45, the rest denied).
  - `price_unanswered_lines`, `_unanswered_rate`, `_ema_allowed`, `_load_ema_allowed`, `_ema_keys_of`, `_tier_of_837`:
    unanswered claims priced line by line, a PA's or NP's at the PA/NP rate once the 837 names the clinician, a code the
    payer's remittances never priced by EMA's own postings (the patient's own allowed amount from that payer, else the
    payer's), a payer with nothing on file has no yardstick, said in the basis and ranked last (selfcheck.expected_value).
  - `_yardstick`: a plan's own few amounts that agree before Medicare's fee; the payer's own agreeing amounts of its
    nearest other year before other plans' typical amounts (`_few_own_other_year`, the mend).
- Tests: tests/test_expected_amounts.py sections 1 to 6 (both store kinds), leap day and year end included.

### coding K6: wrong amount (secondary paid, takeback, NP share, facility second procedure) (5 items: 3 amount off, 2 wrong)
- Verdict: fixed. 46d6ea96 $70.64, 61ab8de9 $296.00, b1ea2c91 $43.80 (reviewer $44.40) now right; 8cc6b9aa and abb636ed
  leave the list.
- Change: 8cc6b9aa: `_tier_from_837` and `_paid_np_rate_by_837`: a line whose remittance names no clinician and whose 837
  names a PA or NP, allowed the PA/NP rate within $1, is no underpayment (the lines themselves are left as the remittances
  have them: changing their tier changed the routine-rate review, as six tests of test_review_rates.py showed). abb636ed:
  `_facility_figure`: Humana has no facility line of 11102; its own office rate, $82.33, at the 2025 fee schedule's
  facility share is $32.75, and the line was allowed half of it. Both items, and every other item these rules now settle,
  leave by the retired route with their counter (paid_np_rate_by_837, mppr_at_facility_rate). abb636ed's worked status is
  guard-A's.
- Tests: tests/test_expected_amounts.py sections 5 and 6, and the routes out (each case also with a person's note: kept).

### coding K12: underpaid against the payer-wide rate when the product's own rate was paid (3 items, wrong)
- Verdict: fixed (narrowly; insurer-map's product key can replace it when it is merged). All three leave.
- Change: `_own_product_amount`, `_product_keys`: a line allowed exactly what its own product pays the code (payer group,
  claim filing indicator, office state, clinician type, setting, year and part; its plan's lines first; three lines or
  more, that amount on two in three and on another line) is no one-off underpayment. Judged after the routine-rate review
  (five lines or more at one amount stay the owner's review). Never for a reducible procedure paid about half the payer's
  rate, never where the office's state is not known. The items it settles leave by the retired route
  (paid_product_own_amount): 16 on the copy, the three of the cluster among them.
- Tests: tests/test_expected_amounts.py (an HMO product with a PPO control; two lines prove nothing; the route out).

### denials R: listing right, amount wrong (8 items)
- Verdict: partly fixed. Now at the reviewer's amount: 12cbcdd3 $87.13, 1b4018e0 $76.18 (reviewer $78.71, within 5
  percent), 45b4c078 $110.52, 28b4d569 $100.84, 277db0e0 $360.48 (with guard-B's netting).
- Left: d498a3c9 (Aetna 13121, reviewer $347.82): the detector's clean lines of Aetna's 13121 do not agree in any year
  (2024: three lines at three amounts; 2026: one), so the new other-year step does not apply; the reviewer's mode comes
  from 18 lines the yard does not count as clean. A yardstick from those lines is a follow-up for whoever owns the yard's
  clean-line rule. 38d85a2f and b5973c3f: the owner question below.

## What the mend changed (this run), and why
- The day's person: the earlier run matched one person by the whole name alone. Unrelated patients who share a name were
  joined (test_review_rates.py's R2, R2b, R2c, D1, D2, P4, P5 failed). `_day_person` now needs the member number too.
- Routes out: the product rule, the PA/NP-by-837 rule and the facility share settled lines without naming a route, so the
  self-check kept their old items as vanished (on the copy, the coding K6 and K12 items stayed listed). Each now retires
  its old item with a counter.
- The facility figure: on the copy, Humana has no facility rate of its own for 11102, so the facility check never applied.
- `_priced_as_first`: the day's ranking cut a denied procedure to half its rate, below the price its own answer put on it
  (3f6980bf).
- Medicare's 80 percent: test_fx_recover.py showed a Medicare denial paid again since, the supplement paying after it,
  whose recovery was capped at 80 percent ($94.08 of the $105.00 that came back).
- An unanswered PA's or NP's claim: its priced lines carry the 837's clinician, the claim id and the date, so the visit's
  state is read as for an answered line (a payer that pays PAs and NPs by the office's state); the lower rate only where
  the state cannot be read.
- Memory: the two largest indexes the sizing rules build were made smaller (measurement below).
- Test fixtures: test_code_policy.py, test_desk.py and test_insights.py gave dozens of unrelated claims one patient on one
  day, which the new rule rightly ranks together. Each claim now has its own invented patient; the three files pass on the
  base too, so they test what they tested before.

## The second mend (2026-12-02): the checker's two blocking findings
An independent checker read 2b4e25e and found two blocking problems. Each was confirmed with a failing test on invented
data (both store kinds), fixed, broken on purpose and restored (below).

1. EMA-only denials (ema_checks.ema_denials, C5): the later-procedure share was applied to codes the multiple-procedure
   rule never reduces. A visit, an add-on or a drug denied on a day that also held a reducible procedure the payer paid
   beside a higher one was cut to half; paid in part, it was dropped as 'paid_at_day_share' (and an item listed before was
   retired by that route). On the copy: dc45dc72 (EMA_DENIED 99213, UMR, reviewed right at $76.15) asked $38.08.
   - Change: only a procedure the rule ranks and reduces (`_reducible`: no visit, add-on or drug) is ranked with its day.
   - Test: tests/test_expected_amounts.py
     `test_a_code_the_multiple_procedure_rule_never_reduces_keeps_its_full_rate_beside_the_days_procedures` (a 99213
     denied whole; a 99213 paid $30.00 of its $90.00; a 17312 add-on stage; each on both store kinds: 6 cases, all failing
     on 2b4e25e: $45.00, no item, $185.00).
   - On the copy: dc45dc72 is back at $76.15, the reviewer's amount. No code the rule does not reduce is cut any more
     (the checker's probe: none); the six lines left out as paid at the day's share are all reducible procedures.
2. Claims no payer answered (detect.price_unanswered_lines): a procedure no yardstick prices dropped out of the
   multiple-procedure order, so a lower procedure beside it was priced as the day's first, at its full rate; the claim's
   size left the unpriced line out without saying so (the Production pass even wrote that line as $0.00), and the item
   was ranked as if fully sized. On the copy: ee491fbf (NO_ANSWER, United Healthcare Shared Services, reviewed right)
   $915.01: 14060 nothing, 17311 $747.92 at its full rate, 99204 $167.09.
   - Change: `_unanswered_order`: every procedure of the claim takes its place. Where a yardstick prices only some, all
     are ranked on one scale the payer's fees follow: Medicare's fee schedule (the line's year, else the nearest on
     file), else the charges per unit; one neither scale places ranks first, so the priced lines take the later, smaller
     share (an unknown is ranked low, never sized up). The later lines' basis says how they were ranked. The unpriced line
     keeps no amount (None, never $0.00). `_unsized_lines`: both never-answered passes name the lines the size leaves out,
     with their charges, in the item's evidence ('unsized_lines'), only where the size is the lines' own sum (a size set
     by what the payer before it left, or by the claim's charges, covers every line). `selfcheck._sized_in_part`: such an
     item's rank says so, on the amount's hover in Work now (both hosts: detection's save writes it): "Sized in part:
     nothing prices 14060 (billed $1,263.03) at this payer, so its $541.05 counts only the lines that have a yardstick and
     it is ranked by those; the claim may be worth more".
   - Tests: tests/test_expected_amounts.py (both store kinds): `test_a_procedure_no_yardstick_prices_still_takes_its_place_
     in_the_days_ranking` (a 14060 worth more on the fee schedule though charged less; an 11102 worth less; a 15824 the fee
     schedule does not price, ranked by the charges both ways; one with no charge either), `test_an_unanswered_claim_sized_
     in_part_says_so_and_is_ranked_by_the_part_it_can_size` (the Production pass, through the whole run),
     `test_an_837_claim_sized_in_part_says_so` (the 837 pass), `test_a_later_payers_claim_sized_by_what_the_first_payer_
     left_is_not_sized_in_part`, `test_the_rank_of_a_claim_sized_in_part_names_what_it_leaves_out` (a charge not known,
     five lines, none).
   - On the copy: ee491fbf is $541.05 (14060 not priced, named with its $1,263.03 charge; 17311 $373.96 as the second
     procedure beside it; 99204 $167.09), and its rank says it was sized in part. It is the only claim on the billers' list
     sized in part; 33 more listed claims have no yardstick at all (ranked last, as before), and one second payer's claim
     sized by what the first payer left is not called sized in part.
3. Also from the checker's notes (not blocking): its break B7 (a plan's own few amounts read after Medicare's fee) passed
   because the test world had no Medicare rate on file. `test_a_medicare_advantage_plans_own_few_amounts_come_before_
   medicares_fee` now has Kentucky's carrier's twelve 99213 lines ($89.52), and that break fails it.

## Owner question
- A Medicaid plan's patient-group denial (PR-288, referral absent) is sized at what the plan put on the patient, the
  owner's decision 2 of 2026-11-26 ("Medicare and Medicaid follow the same rule"). The review says the plan pays $50.32
  and $84.20 for these visits, and a Medicaid patient usually cannot be billed for a missing referral. Should a
  Medicaid plan's PR-288 item be sized at the plan's own rate (worked by getting the referral and billing the plan)?
  (38d85a2f, b5973c3f.)

## Existing tests changed
- tests/test_plan_rates.py: the every-cut day now lists the top procedure's missing half on its own line (3 tests).
- tests/test_ema_wiring.py: a code billed twice and both denied: the second lesion is the day's second procedure, so the
  items ask $300.00 and $150.00, and the recovery counted is at most what each asked (review money-4).
- tests/test_code_policy.py, tests/test_desk.py, tests/test_insights.py: fixtures only (each claim its own patient, above).

## Break checks
`fx/guard-DE_tools/breaks2.py`: each fix broken in the committed tree, its tests run (they must fail), the file restored
from the text read before the break, `git diff HEAD` empty after each. All 29 seen failing and restored exactly: the day's
person (3: by member number and name, never the name alone for the day and for a denial's day), the facility setting,
the day's total, the top line, the service year, the move by fold, the worked line kept, the payment taken back (2), the
deductible moved, Medicare's 80 percent, Medicare's whole worth where it paid again (test_fx_recover.py), the denied
procedure ranked with its day, EMA's per-payment allowed amounts, a plan's own amounts before Medicare's fee, the
product's own amount, the PA/NP rate by the 837, the facility second procedure, the three routes out, the facility share
of the office rate, another year's own amounts, a denied line priced as a first, an unanswered NP's claim at its visit's
state, EMA's day share, no yardstick ranked last.
- The second mend (`fx/guard-DE_tools/breaks3.py`, on d17d23a, the same way): all 13 seen failing on both store kinds and
  restored exactly: C5's later share for reducible procedures only (6 failed); an unpriced procedure keeps its place (8);
  the fee schedule's scale (2); the charges' scale (2); neither scale, the unpriced first (2); an unpriced later line not
  cut (6, a TypeError before); the 837 pass names the unpriced lines (2); only where the size is the lines' own sum (2);
  the Production pass names them (2); keeps no amount, not $0.00 (2); the rank says sized in part (8); the rank reads the
  evidence it needs (6); and the checker's B7, a plan's own few amounts read after Medicare's fee (2; it passed before the
  test had Medicare's rate on file).

## Tests run
- Python 3.13 / SQLite 3.53, the 93 test files that cover the rules this unit changes (grep for their signals and
  functions in tests/): 4,734 passed, 1 skipped, 0 failed (31 minutes, on the code of the mend's first commit). Before the
  mend they had 8 failures (the name-alone day, the Medicare 80 percent; listed above), and test_review_rates.py had 5
  failures and 2 errors with the earlier run's uncommitted part, 11 and 2 with its commit alone.
- After the two later commits (the visit's state, the smaller indexes): the files that price and size denials and
  unanswered claims (test_837_sends, test_fx_837, test_workable, test_expected_amounts, test_gap_unseen,
  test_one_answer_one_item: 371 passed; test_expected_amounts, test_fx_recover, test_837_sends,
  test_takebacks_and_recoveries, test_review_takeback: 304 passed).
- This unit's test files (tests/test_day_ranking.py, tests/test_expected_amounts.py: 166 tests, both store kinds) in the
  four environments, one at a time, on the last commit: Python 3.13 / SQLite 3.53: 166 passed; 3.12 / 3.45: 166 passed;
  3.11.1 / 3.40.0: 166 passed; the newest libraries: 166 passed.
- The second mend (d17d23a): its failing tests first, then, Python 3.13 / SQLite 3.53, the 16 files covering the changed
  functions (test_day_ranking, test_expected_amounts, test_ema_checks, test_ema_wiring, test_recovery_rates,
  test_selfcheck, test_837_sends, test_fx_837, test_gap_unseen, test_workable, test_one_answer_one_item,
  test_guard_b_ema_side, test_fx_ema, test_m1_exports, test_code_policy, test_owner_work): 1,045 passed. After the last
  change (the unpriced lines named only where the size is the lines' own sum): test_expected_amounts, test_day_ranking,
  test_837_sends, test_fx_837 353 passed; test_gap_unseen, test_workable, test_one_answer_one_item, test_selfcheck,
  test_recovery_rates, test_m1_exports, test_ema_checks 465 passed. This unit's two files (194 tests, both store kinds) in
  the other three environments, one at a time: the newest libraries 194 passed; 3.12 / 3.45 194 passed; 3.11.1 / 3.40.0
  194 passed. The SQL added (instr) is in SQLite 3.40.
- No page changed: the node checks do not apply.

## Measurement (private copy, aggregates only)
One cycle of each tree on its own copy of `eit/run/world.sqlite` and `ema_ledger.sqlite` (main's run of 2026-11-24,
Work now 4,454 items), `plans/tools/world/cycle_run.py` with today 2026-11-24, then `eit/gold_check.py` with the owner's
signals left out (GOLD_EXCLUDE_AFTER as the task gives it). The base is dcc7194 measured the same way (no owner's 77600 rule
applied, so its numbers differ from the handoff's). Each copy deleted once its numbers were taken.

| | base dcc7194 | this branch (5cab348) |
|---|---|---|
| the billers' Work now | 3,300 items, $463,020.94 | 3,271 items, $447,558.00 |
| WRONG gone / still listed | 380 / 343 | 391 / 332 |
| RIGHT kept / left | 300 / 34 | 294 / 40 |
| AMOUNT_OFF now right / still off / left | 4 / 50 / 3 | 22 / 22 / 13 |
| detection: seconds, peak memory | 290 s, 1,204 MB | 327 s, 1,290 MB |

- Against the base, items that left the billers' list: 45 (UNDERPAID_VS_OWN_RATE 42, EMA_DENIED 2, MPPR_EXCESS 1); joined:
  16 (UNDERPAID_VS_OWN_RATE, every one the moved item of a cut day, its 'folded' list naming the item it replaces). Every
  one that left did so by a route the vanished self-check knows (an item with none would have been kept on the list):
  the 16 moved by day_item_moved; the others retired with their counter, as the decision log shows (paid_product_own_amount
  16, paid_np_rate_by_837 2, mppr_other_claim and mppr_day_total_paid 4 of those checked, mppr_at_facility_rate 1).
- The reviewers' items that left against the base: exactly the 16 moved day items (10 K13 items now at the reviewer's
  amount, 6 judged right as listed now at the top procedure's half). No other R or A item left. The gold check counts the
  16 as RIGHT left and AMOUNT_OFF left because it follows finding ids; they are listed under the top line's id.
- Every wrong item of this unit's clusters left: K12 6 of 6, coding K12 3 of 3, coding K6 2 of 2.
- Amounts the review judged off, now at the reviewer's amount (within $5 or 5 percent): K13 11 of 11, K14 8 of 11 (the
  other three: another unit's, no review amount, no row in the base either), coding K6 3 of 3, denials R 5 of 8 (left:
  d498a3c9, and the two Medicaid PR-288 items of the owner question). Also right now outside the clusters: 3ecd8a8e,
  43a990ab, 6fa44f68.
- Amounts that moved away from the review's figure, each checked on its evidence:
  - 12d0972d (DENIED_MISSING_PRIMARY, Medicare): $34.47, the payment Medicare made for the service and took back (also
    EMA's balance on the line and the A/R denial amount); the review's $43.68 is the allowed share before the supplement's
    $8.74. By the owner's rule (a reversed payment by the payment taken back; Medicare by its share after the supplement's
    coinsurance) $34.47 is the money missing.
  - b23ad740 (NO_ANSWER, UnitedHealthcare, an NP's claim): $109.25. The NP's Medicare claims that day went to Indiana's
    carrier, and this payer's own lines pay NPs 85 percent in Indiana's offices; the basis now says so. The review's
    $124.18 is the full rate.
  - 2a62152d (denials N, not this unit's): $290.00 from $580.00 (the review: $247.12, the payer's own amount from lines
    the yard does not count as clean; same follow-up as d498a3c9).
- Memory: the sizing rules' indexes held 139 MB more during detection on the copy; after the last commit 66 MB (the
  payer's payments only for the services paid nothing, EMA's per-person amounts as pairs). Detection's peak is 86 MB
  above the base's on the server's store. Not measured on Vercel's image: worth one run there before the release.

### The second mend, measured
The same way, one copy at a time, each deleted once its numbers were taken: the checker's measurement of 2b4e25e, and
this mend's commit d17d23a (measured twice: before and after its last change, which names the unpriced lines only where
the size is the lines' own sum; the two billers' lists are the same row for row).

| | 2b4e25e (the checker's run) | d17d23a |
|---|---|---|
| the billers' Work now | 3,271 items, $447,558.00 | 3,271 items, $447,222.11 |
| WRONG gone / still listed | 391 / 332 | 391 / 332 |
| RIGHT kept / left | 294 / 40 | 294 / 40 |
| AMOUNT_OFF now right / still off / left | 22 / 22 / 13 | 22 / 22 / 13 |
| detection: seconds, peak memory | | 351 s, 1,289 MB |

- No item left or joined the billers' list; exactly two changed amount: dc45dc72 $38.08 to $76.15 (the reviewer's) and
  ee491fbf $915.01 to $541.05 (sized in part, said on its rank). No R or A item left; no wrong item of the clusters came
  back. Against the base dcc7194 the first table's comparison stands (the same 45 left and 16 joined).
- The rank words on the copy: ee491fbf alone says "Sized in part"; 33 listed claims with no yardstick at all keep "No
  yardstick ... ranked last"; a second payer's claim sized by what the first payer left (77e83f2c) keeps the usual words.

