# Guard A: a person's work, decided or settled items, and the patient's side

Branch wip/guard-A (from 52cf5eb). Commits: f66525b (K6), b7f16df (K7, K11 failing tests), 32fe696 (the rules),
d406309 (tests, the owner's switches, the weekly count), 8491d9b (C21), 7fa6c93 (the second pass the measurement asked
for), 5693f14 (the third pass the regression set asked for), 961e329 (README's layout), and this file; then the mend after
the independent check (below).

Where the code is: `remitwatch/settled.py` holds the new rules; `states._decide` calls them at fixed, commented points
(the hook after the owner's write-off policy, the patient-group branch, the SECONDARY_NOT_BILLED work filter, the fee
branch); `states._follow` holds the work-on-file changes. Small hooks elsewhere: `states._r835` keeps the bill's other
lines of the item's dates (`day_rows`), `states._context` reads the owner's switches and the bulk-posting days,
`actions.apply` kind `owner_switch`, `POST /api/ema/policy/switch`, the `staff_writeoff` Work filter, the Write-off policy
page's panel (`static/policy.js`), `selfcheck.given_up` counts staff write-offs each week, `detect.SNB_SHARE` (C21).

Tests: `tests/test_guard_a.py` (K6, K7, K11) and `tests/test_guard_a_settled.py` (wave 2a), invented data, both store
kinds, the switch's route on both hosts. Each rule was broken on purpose and its test seen to fail, then restored
(`git diff` clean): applied_to_share, charge_reversed, staff_writeoff, settled_by_patient, patient_share_written_off,
patient_answer, paper_answer, covering_payer, redecision_rows, secondary_sends, fees_stopped, recoded_on_837,
paid_on_work, claim_on_patient, SNB_SHARE, and the second pass's six changes.

## Per cluster

| Cluster | Verdict | Change |
|---|---|---|
| K6 | fixed (earlier run) | no clerical reopening for a records review or a post-payment re-adjudication |
| K7, K, K4, I, C11 | fixed | work on file waits for an answer dated after it: work first shown on a report waits from that report (work_stale gone); EMA's pending claim action outranks an inferred earlier answer; a follow-up date or a person's work first shown after the answer holds the item (one family of work recorded twice counts once); a rebill waits on its own payer under any group of its company; a duplicate rejection of a resend is no answer; a payment of the service since the work settles it (fewer units, a recode on the corrected claim); fees stopped for 60 days close the fee item; a facility claim no source carries is can't check |
| K11, D1 | fixed | a processing (status 1 or 19, any payer) that put the whole allowed amount on the patient's deductible, coinsurance or copay settles that service (never a neighbour line the processing denied); a whole claim on the patient (PR-200, PR-242, PR-27) is rule 8's patient side, read from the 835 rows; a paper answer EMA posted (allowed and the contract's reduction, check or routine reason of the payer) answers a NO_ANSWER |
| D2 | fixed | a second payer's denial of what the first payer left on the patient: done when the patient paid it (a small rest taken off the patient's balance included), else "bill the patient $X" on EMA's line only (never a bill on a guess); a Medicaid plan's member never billed |
| E, C05 | fixed (owner's switch) | the patient paid the whole charge (or paid part and the rest was taken off the patient's balance, named in the words), no insurance money, line at $0: done, settled by the patient (switch patient_paid_settles, on by default). Never for a denial that leaves the service on the practice (medical necessity, authorization or referral, late filing: what the patient paid may be owed back, review s-1), so 50c28dfa (CO-210) stays listed |
| S2 | fixed | the whole patient share taken off the patient's balance by a person: done, on the owner's report; rule 8 kept for open shares |
| S1 | fixed | as K11's whole claim |
| J | fixed | PR-26/27 while EMA's primary is another company's plan: rebill that plan (route cob), never bill the patient |
| H | fixed | EMA took the charge off the claim (no charge, no units, no money): done, charge_moved when the same patient's line of the day and code is on another EMA claim or an 837 of the bill carries it, else charge_removed (on the owner's report). A line that never carried the charge counts only after a denial naming another payer (e1b851d2, judged right, stays) |
| G | fixed | the archive's dropped_on_correction and recoded settle a denial; a later 837 of the date under another code of the same family that was paid is recoded; a corrected claim's paid code of the same family in place of the item's |
| K1, L1, M, C19, K2 | fixed (owner's switch) | a write-off a person posted in EMA after the payer's last answer, on a day no remittance was posted on the line, that closed the line, is that person's decision: accepted, on the owner's list of staff write-offs (switch staff_writeoffs, on by default; the owner's Pursue, a person's To do after it, wins). Not for a bulk posting (one reason on 10 or more patients' lines that day), a write-off under $5, or one older than the newest work |
| P | fixed | a resend, corrected claim or call with no answer, every window closed, nothing pending in EMA: expired (work_unanswered_expired; a filed appeal or records keep waiting for their answer); a resend denied again for the same reason or as late once the original's windows closed; a reversal answer past its window; the archive's reversed-no-answer past every window |
| K10 | fixed | the payer's re-decision on the practice's request (received after its first, unpaid answer and after every 837) is work answered: worked as that answer while its window is open (46d6ea96 stays listed), expired after; a payer's own review of a line it first paid is nobody's request |
| C06 | fixed | an 837 to a payer of another company on or after the first payer's answer, under any claim id of the bill, is the second payer's bill: the item waits for that payer's answer time |
| C20 | fixed (narrowed) | a note RemitWatch cannot read, with a date of its own after the denial, holds the item 30 days ("read the note first"); a note already on the first A/R keeps note_unread (its date may be older than the denial; judged-right items 06de4968, 1b958fd5, 2d9aca40, 360efef4 stay) |
| C21 | fixed | PR-187 nets the patient's share a second payer is billed for |
| K13 | owner question | not changed: the patient-money ranking belongs with guard E's expected amounts |
| C07 | fixed | as K11's paper answer |

## Owner questions (defaults built)

1. Staff write-offs (K1, L1, M): default leave the billers' list for the owner's page, counted weekly with what is still
   recoverable; 16 items the reviewers judged right only under the pursue policy move there (none is lost).
2. A patient's full payment settles a payer's denial or missing answer (E, C05), authorization denials included
   (50c28dfa): default yes.
3. A charge EMA removed with no new bill found (H): done and on the owner's report, or a biller's check? Some were owed by
   another payer that was never billed (676f6eef, 39260d35 per the review).
4. D2: a Medigap supplement that normally pays the Part B deductible but answered CO-96: close once the patient paid?
5. J: rule 8 amended so a coverage denial while another payer covered the day is rebilled, not billed to the patient.
6. P: no grace after every window closed for worked items; the 29 Nov rule keeps a supplement's own-reason answer worked
   after Medicare's windows (4dee0b0a, ff75ce5a: reviewers disagreed).
7. K10: a payer that upheld the first level: the billers get the next level while its window is open.
8. C20: hold a dated unreadable note 30 days.
9. K13: should a downcode whose gain lands on the patient's deductible be sized as patient money?
10. S2: PR-49 routine exams written off by policy: an owner-approved policy instead of rule 8?

## Left (not fixed here)

- 2afc351f, e30fe879 (K7): a modifier change between two answers with the same received date; a correction notice later
  reversed with nothing standing. f9866762: an Adjustment Request still showing in EMA past every window (C59 keeps it).
- bf49390b (K1), b4b52896 (C11), 52ffa070 (C05): EMA's posted insurance payment with no 835, a takeback, a partial
  patient adjustment: guard B's posted payments and takebacks.
- 53f3d093, b9ccf60c (K11, C07), 890b850f, acb5c620 (D2), 92b02bb2 (G), 3e3a0692 (H), the note_unread I and K items
  (05eb1f1f, 13dd318e, 77bafa30, 91e89a7b) and fa65c3f7: their evidence does not match the rules' shapes (no posting of
  the payer, a patient who has not paid, a recode on another bill, a note of unknown date).
- 4dee0b0a, ff75ce5a, 359439d9 (P): an answer window still open under the payer's own rule (Anthem's two years).
- The C06 items whose second payer's answer time passed are follow-ups due (the cluster's own design).
- archive_rules `_line_fate` (a corrected claim's re-answer with no line of the code is dropped, not reversed with no
  answer): not changed; those G6001 items now expire past every window instead of being listed.
- CLAUDE.md's map should name remitwatch/settled.py (not edited here: it is the owner's file).

## Measurement (private copy, main's run of 2026-11-24, one cycle of 7fa6c93; aggregates only)

Bulk postings checked first on the copy: of 1,493 write-offs posted on a day with no payment on the line (after the
line's first payment), 15 days carried one reason on 10 or more claims (one day: OA-274 at the same $29.19 on 39
patients' claims; others CO-97, CO-16, CO-29, CO-288, OA-23 small balances on 13 to 27 patients). Those (day, reason)
pairs are read as bulk postings, never a person's decision on the item; write-offs under $5 likewise.

Work now (work now, or waiting past its follow-up): 4,454 items before, 3,822 after; shortfall $1,815,046.53 to
$1,517,354.78; sort value $1,323,754.98 to $1,251,360.61. 635 left ($72,425 of sort value), 3 joined ($31: whole claims
the payer put on the patient, past every payer window, now "bill the patient" under rule 8, which no payer window closes).

Left by the rule that now decides them: staff_writeoff 308 ($19,952), expired 52 ($34,436: K6's records reviews and the
archive's reversals with no answer past every window), work_waiting 92 ($5,854), settled_by_patient 58 ($2,443),
paper_answer 13 ($2,016), archive_dropped_on_correction 19 ($1,002), applied_to_patient_share 16 ($1,028),
paid_by_patient_after_first_payer 16 ($251), work_unanswered_expired 15 ($948), patient_share_written_off 5 ($1,192),
cant_check_patient 7 ($881), cant_check_facility 1 ($787), paid_on_correction 8 ($668), charge_removed 14 ($452),
charge_moved 3 ($129), ema_follow_up 2 ($335), fees_stopped 3 ($12), archive_recoded 2, recoded 1 ($40).
By signal: DENIED_MEDICAL_NECESSITY 65 ($36,278), CODE_CHANGED 24 ($6,942), EMA_DENIED 36 ($6,147), NO_ANSWER 33
($4,201), PROCEDURE_BUNDLED 38 ($3,126), DENIED_NONCOVERED 88 ($2,767), CLAIM_DENIED_UNPAID 42 ($2,445),
DENIED_MISSING_INFO 24 ($1,814), EM_BUNDLED_MOD25 85 ($1,595), EM_BUNDLED_MOD57_MAJOR 44 ($1,135), DENIED_FREQUENCY 26
($1,039), SECONDARY_NOT_BILLED 32 ($991), and 18 smaller signals.

The third pass (5693f14) changes two of those items ($0) back to Work now (Medicare's own answer after its crossover,
work_answered) and moves 69 settled_by_patient items to the existing moved_to_patient words (both done).

Review's verdicts (1,200 items): WRONG gone 153 of 723 on the original Work now (13 at the start of this unit's run);
RIGHT kept 319, RIGHT left 15 and AMOUNT_OFF left 1, every one by staff_writeoff: a write-off a person posted in EMA after
the payer's answer, which the reviewers kept only under the pursue policy (K1's owner question names them). They move to
the owner's list of staff write-offs, counted every week with what is still recoverable; none is lost, and the owner's
switch staff_writeoffs (on by default) or Pursue on an item brings it back.

This unit's clusters: WRONG gone 107 of 144, still listed 37; UNSURE gone 12, listed 13. Per cluster (gone/listed):
K6 8/0, K7 12/4, K11 4/3 (2 are rule 8's "bill the patient"), G 7/1, H 4/1, L1 7/0, M 3/0, P 4/4, K 6/2, D1 6/0, D2 7/1,
E 4/1 (50c28dfa, an authorization denial: kept as a possible refund), I 1/4, S1 2/1 (rule 8), S2 1/2 (rule 8), J 0/1
(rebill the covering payer, by design), K1 3/1, K2 8/0, K4 5/0, K10 0/2 (the new decision, window open, by design),
C05 6/0, C06 2/5 (the second payer's answer time passed: follow-ups due), C07 6/0, C11 0/2, C19 1/0, C21 0/2.
C21's fix is in detection (SECONDARY_NOT_BILLED nets PR-187): this copy's cycle read no new EMA report, and EMA-native
items are not retired on such a run, so the two items still show here; the test covers it on both store kinds.

Tests: tests/test_guard_a.py and tests/test_guard_a_settled.py, 119 cases with the updated C26 test, pass on python3 3.13
(SQLite 3.53), the newest libraries, 3.12 (SQLite 3.45) and 3.11.1 (SQLite 3.40.0); the node checks pass (policy.js
changed). The regression set (every test file that reads the states, the story or the policy page) was run on 32fe696
(12 failures, each traced to these rules and fixed or updated with the reason in 7fa6c93 and 5693f14) and again on
5693f14: 4,789 passed, 1 skipped (as before), 1 failed (the README layout did not name remitwatch/settled.py; named in
961e329, tests/test_docs.py then 40 passed, 1 skipped).

## Mend after the independent check (2 Dec 2026)

The check found four blocking problems in e679606. Each got a failing test first (invented data, both store kinds), the
fix, a break of the fix that made the test fail, and an exact restore (`git diff` and `cmp` clean).

| Finding | Change | Test (tests/test_guard_a_settled.py) |
|---|---|---|
| H pre-empted J | `charge_removed` needs a real reversal: every EMA line first carried the charge. A line that never carried it (only the payer's $0 posting) closes only as `charge_moved` when the new bill is on file; otherwise the later rules decide, so a coverage denial while EMA holds another company's plan is "send it to that plan" (J). The old H test's second half encoded the wrong removal and now asserts the corrected rule. | `test_h_a_line_that_never_carried_the_charge_is_no_removal_the_covering_payer_is_billed` (with and without the new bill) |
| The owner's Pursue ignored | `staff_writeoff` stands down when the owner chose Pursue on the Write-off policy page for the item's pattern (EMA's outcome pattern, or the pattern of a write-off a person posted). The switch's words say so. | `test_k1_the_owners_pursue_on_the_write_off_pattern_keeps_staff_write_offs_on_work_now` |
| A bill to another payer expired on the first payer's windows | `settled.other_payer_window`: a rebill to another payer (K7-d) or the second payer's bill (C06) expires only once that payer's own limit for the claim has closed too (`codes.second_claim_window`, the later of its safe date and its own last day). | `test_p_a_bill_to_another_payer_is_lost_only_when_that_payers_own_limit_closes`, `test_p_k7_d_the_bill_to_the_payer_that_pays_first_is_followed_up_inside_that_payers_limit` |
| `recoded_on_837` closed wrongly by design | A recode is the practice's own bill (frequency 7, or the item's own company), sent after the payer first answered the item's code, carrying a code no claim of the date carried beside the item's code (837s and the claims the 835s answered), of the item's own narrow family (E/M; radiation treatment delivery; the skin's surgery by procedure: biopsy, shave, excision, repair and tissue transfer, destruction, Mohs; else the first three characters), paid by the payer it went to. Counting from the first answer found three real recodes billed before the payer's reprocessing (6706a412, c4234eb0, f0bd442c; e679606 found 6706a412 only through the supplement's 837). | `test_g_a_recode_is_the_practices_own_bill_of_a_new_code_of_the_family` (five cases), `test_g_a_recode_billed_before_the_payers_reprocessing_under_the_same_claim_id_settles_the_old_code` (three) |
| J had no limit (new, from H's fix) | "Send it to the covering plan" expires once that plan's own stated limit closed (the denying plan's windows keep nothing open). A limit the filing table only guesses (a plan it does not know, such as a federal employee plan) never closes the item. | `test_j_the_covering_payer_is_billed_only_while_its_own_limit_is_open`, `test_j_a_covering_plans_limit_no_rule_states_never_closes_the_item` |

Tests: tests/test_guard_a.py and tests/test_guard_a_settled.py, 144 cases, pass on python3 3.13 (SQLite 3.53), the newest
libraries, 3.12 (SQLite 3.45) and 3.11.1 (SQLite 3.40.0). Eleven breaks, each failing its test: the reversal, the Pursue,
the other payer's limit, J's limit, J's stated limit, and the recode's company, family, beside-codes (837 and 835 sides),
first answer and payer. The regression set on d0c7c5c (python3 3.13, SQLite 3.53): the 76 test files that read the states
or name the changed rules, 4,276 passed and 1 skipped (as before); the 30 further files that read the story, the policy
page or the switches, 988 passed; tests/test_docs.py 40 passed, 1 skipped. No page changed (static/ untouched).

### Measurement (private copy, main's run of 2026-11-24; one cycle of this tree, then every state recomputed by the final code)

Work now: 4,454 items before, 3,831 after; shortfall $1,815,046.53 to $1,517,355.95. 626 left ($72,227.28 of
shortfall), 3 joined ($30.87, rule 8's "bill the patient", as before).

Left by signal: DENIED_MEDICAL_NECESSITY 65 ($36,277.83), CODE_CHANGED 22 ($6,942.09), EMA_DENIED 36 ($6,146.94),
NO_ANSWER 33 ($4,200.51), PROCEDURE_BUNDLED 38 ($3,126.46), DENIED_NONCOVERED 85 ($2,659.86), CLAIM_DENIED_UNPAID 42
($2,445.08), DENIED_MISSING_INFO 24 ($1,813.74), EM_BUNDLED_MOD25 85 ($1,594.50), EM_BUNDLED_MOD57_MAJOR 44 ($1,135.13),
DENIED_FREQUENCY 26 ($1,039.06), SECONDARY_NOT_BILLED 32 ($990.82), and smaller signals.
Left by rule: expired 52 ($34,422.00), staff_writeoff 308 ($19,953.00), work_waiting 92 ($5,853.63), settled_by_patient
58 ($2,442.69), paper_answer 13 ($2,016.12), patient_share_written_off 5 ($1,191.53), applied_to_patient_share 16
($1,028.06), archive_dropped_on_correction 19 ($1,002.16), work_unanswered_expired 15 ($948.27), cant_check_patient 7
($880.82), cant_check_facility 1 ($786.63), paid_on_correction 6 ($668.52), ema_follow_up 2 ($335.04),
paid_by_patient_after_first_payer 16 ($250.82), recoded 3 ($195.65), charge_moved 3 ($128.63), charge_removed 5
($111.99), fees_stopped 3 ($11.72), archive_recoded 2.

Review's verdicts: WRONG gone 153 of 723 on the original Work now; RIGHT kept 319; RIGHT left 15 and AMOUNT_OFF left 1,
all by staff_writeoff as before (owner question 1). This unit's clusters: WRONG gone 107, listed 37; UNSURE gone 9,
listed 16.

The fixes' rules on the copy: charge_removed 16 ($667.83; the check's run had 41, $4,014.47: the lines that never carried
a charge no longer close), charge_moved 6 ($226.00), rebill_covering_payer 11 on Work now ($443.95), J expired on a
stated limit 1 ($26.66), recoded 23 ($1,670.42: every one the payer's first answer, then the practice's bill to the same
payer with a code of the family no claim carried beside, paid; 3 left Work now, all judged wrong (6706a412, 92b02bb2,
f01b5fc8); 20 were expired on the original run, counted as lost, and are recodes the payer paid), work_unanswered_expired
27 ($1,250.25), staff_writeoff 466 accepted.

The check's named items: 676f6eef and 39260d35 (unsure, H) are "send it to the covering plan" on Work now (that plan's
limit is not in the filing table: never expired on a guess). 61e864a5, 2bc40af8, 3f1f6080, 7e4797f2 stay expired: the
other plan's own limit closed too (389 to 564 days before the run for the Medicare Advantage plans; 7e4797f2 is 95 days
past the item's own later window). 31d5330a (wrong, H) moved from a wrong charge_removed to J's route: the service was
billed only to the plan that denied it, and the review's "rebill paid" was the separate pathology claim's own bill.

Owner questions added:
11. P: a bill to another payer with no answer is lost once that payer's own limit and the item's windows closed. A
    claim filed in time can often still be pursued with proof of timely filing: keep the P default (question 6)?
12. J: the covering plan's limit decides; with no limit stated in the filing table (MHBP and other federal employee plans,
    which run to the end of the next year) the item stays listed. The table's payer rules are another unit's work.
