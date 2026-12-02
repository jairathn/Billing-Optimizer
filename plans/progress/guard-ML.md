# guard-ML: money owed that no item lists (progress)

Brief: the workflow's unit ML (the owner, 1-2 Dec 2026: no money left on the table; anything that needs work is listed).
Branch `wip/guard-ML` from dcc7194 (the base of wip/integ that holds member-core, owner-work, recovery-rates, guard-F,
code-policy, guard-A and guard-B; the A/R note reader merged into wip/integ since is another unit's). Not pushed. Rules:
CLAUDE.md. No clusters file: the groups come from the independent auditor's money left on the table
(plans/tools/claim_audit_a17.py, `left_on_table` in its summary), judged unit by unit.

Commits: bb3a4cc and eb17d9d (D1, D2: an earlier run of this unit), ea48e8f (E1), f036f7b and 3cdd48b (E2, N1),
fd61eba (a D2 test); c20f239, the mend after the independent check (D1: the run's check, one line of several units).

## The auditor on the base (dcc7194, one cycle on a fresh private copy, as of 2026-11-24, services of 2026)

| owed with no item | units | dollars |
|---|---|---|
| denied | 618 | $31,924 |
| never answered | 354 | $24,877 |
| short | 295 | $10,696 |
| worked, waiting, resent and overdue | 7 | $254 |

Where those units stand in RemitWatch (aggregates; an item found by the unit's bill or EMA claim, any code):
- Denied: 85 units ($18,952) already have an open EMA_DENIED item on the same code (work now), and 55 more ($6,195) sit
  under an open item of the same claim or EMA claim in another state. The auditor maps an item to units by its line key,
  claim key or never-answered lines only, so an item about a denial only EMA saw (no 835 line or claim) is invisible to
  it. 377 units ($6,677) have no item at all: 289 EMA-only (202 of them drug units under $5, 29 G2211) and 88 on 835s
  (49 G2211, 7 a second lesion denied as a duplicate: group D1, 6 a deductible beside CO-131).
- Never answered: 340 units ($22,352) have no item. A traced detection run on the copy (each claim's path through the
  837 pass and the exports' pass) shows 221 of them ($6,012) on RemitWatch's waiting view (not yet due by the payer's own
  measured answer time), 1 counted unseen (its payer's remittances stopped), and 118 ($16,181) answered by RemitWatch's
  one answered rule. Of those, 113 are answered through EMA's postings for the visit (the EMA claim RemitWatch's content
  and send-day bridges find, or the patient's keyed name): there 109 units ($15,381) show insurance paid or the line
  settled (the payer's write-down posted, the allowed amount paid by the patient), 4 ($475) show the balance still open
  for insurance (group N1 below). The auditor found no EMA claim for most of them (its bridge is by bill).
- Short: 249 units ($7,766) have no item: 153 paid lines below the payer's usual rate by the auditor's yardstick and 96
  lines whose allowed amount went to the patient's deductible, coinsurance or copay.

## The sample: 45 units judged from their evidence (15 denied, 15 never answered, 15 short; spread over payers and codes)

Each unit's 835 lines and adjustments, 837 sends, EMA lines and A/R rows, and every item on its bill or EMA claim (with
its decision log) were read on the private copy (aggregates and store keys only printed).

| verdict | denied | never answered | short | all |
|---|---|---|---|---|
| real gap: money owed, no item (now fixed: D2, E1, E2, N1) | 3 ($206.21) | 1 ($167.09) | 0 | 4 ($373.30) |
| auditor wrong: an item lists it | 3 ($692.27) | 0 | 0 | 3 ($692.27) |
| auditor wrong: not owed (answered, settled, placeholder, deductible) | 4 ($1,683.94) | 11 ($1,519.07) | 1 ($142.76) | 16 ($3,345.77) |
| the claim's open item holds the work (one rebill or one contract call) | 1 ($29.19) | 0 | 0 | 1 ($29.19) |
| on the waiting view, not yet due by the payer's answer time | 0 | 3 ($1,126.71) | 0 | 3 ($1,126.71) |
| the owner's pattern (G2211 denied by the payer: G2211_DENIED) | 3 ($53.73) | 0 | 0 | 3 ($53.73) |
| below RemitWatch's appeal rule (the payer's routine amount, under a one-off appeal's worth) | 0 | 0 | 6 ($67.70) | 6 ($67.70) |
| the allowed amount on the patient's share, below the payer's usual (owner question 1) | 0 | 0 | 7 ($184.30) | 7 ($184.30) |
| the day's ranking of procedures (the DE unit's) | 0 | 0 | 1 ($171.30) | 1 ($171.30) |
| uncertain | 1 ($59.95) | 0 | 0 | 1 ($59.95) |
| total | 15 ($2,725.29) | 15 ($2,812.87) | 15 ($566.06) | 45 ($6,104.22) |

So 4 of 45 units (9%, $373 of $6,104) were money owed that no item listed; 19 ($4,038) were the auditor's own mistakes;
the other 22 are listed elsewhere, not yet due, or the owner's (patterns, appeal threshold, the patient's share).

By unit (the auditor's dollars):
- Denied. Real gaps: a UMR biopsy line with nothing posted in EMA while the payer paid the claim's two other lines, no 835
  on file ($112.74, group E2); a WellCare Medicaid 99213-25 the payer priced at $38.37 and denied CO-97 N525 beside a paid
  17110 ($38.37, group D2); a Medicare Indiana 99213-24-57 denied in EMA with the secondary's 835 on file ($55.10, group
  E1). Listed already: Humana MA 99214-57 CO-97, Optum 77600 CO-96, Aetna 99212-25 CO-97 (open EMA_DENIED items the
  auditor cannot map). Not owed: J3301 billed at $1.00 that EMA shows paid $0.72; J3245 billed at $1.00 for 100 units (a
  supplied drug's placeholder line); a TPA's 17311 allowed $390.24 on the deductible (CO-131 is the plan's discount, not
  a denial); Cigna 12032 CO-147 allowed $159.10 on the deductible, the claim's DENIED_CONTRACT_RATE item open. The claim's
  item holds the work: a TPA's G2211 on a CO-109 claim whose 99203 item (rebill the right payer) is open. Owner's
  pattern: G2211 at Ambetter (CO-16 M20) and two TPAs (CO-234, CO-45): each has a G2211_DENIED item for the owner.
  Uncertain: Anthem 96904 answered OA-23 with nothing allowed on a primary claim, written off as contractual in EMA, no
  rate of the payer's on file.
- Never answered. Not owed (EMA shows the answer): eight claims where the payer's write-down is posted and the patient paid
  the allowed amount (a health share, TPAs, UMR, Cigna, Altrua), an Anthem and a TRICARE claim RemitWatch's bridge finds
  settled or paid in EMA (the auditor's bridge found no EMA claim), and an Ambetter G2211 of a settled claim. Waiting
  view: a Humana MA claim rejected and sent again corrected 20 days before, two TPA claims of payers with no ERA, not
  due by their measured answer time. Real gap: a Medicaid plan's 99204, its write-down posted, paid and the payment
  taken back, nothing paid since, $84.20 still open for insurance (group N1).
- Short. Not owed: an Anthem 13121 the payer reversed and answered again at $285.52 on the deductible. The rest are the
  auditor's yardstick against RemitWatch's rules: paid lines $6 to $17 under the payer's usual amount (RemitWatch lists a
  one-off underpayment only above an appeal's worth, and a routine second amount as the owner's pattern), and lines whose
  allowed amount went to the patient (RemitWatch reads only paid lines for underpayment). One is the day's ranking (DE).

## Groups, verdicts, changes

### D1 (found in the no-item 835 denials): a second lesion denied as the first's duplicate
- Verdict: real gap, fixed. The 837 billed a code twice that day (two shaves, two biopsies of the ear, two destructions);
  the payer answered the bill's lines on answers of their own, paid one line and denied the other as an exact duplicate
  (OA-18). Detection's duplicate rule counted only the denied answer's lines, so the paid line covered the denied one;
  the archive's units rule tied the payment to the denied line (the code billed once on its answer); states' paid-later
  proof and the EMA closure did the same. EMA held the second line's balance open.
- Change: `archive_rules.claim_file_units` (the units the bill's claim file billed for a code, date and part: the
  largest single send, never the sum of sends; a dose code, a $0 line and a count past 20 left out). Hooks: detect's
  duplicate rule and `later_payment` need every unit the claim file billed (`Detector._billed_on_837`, 0 for a code paid
  at most once a day); `Detector._code_once` and the EMA closure read EMA's figures only where the claim file billed the
  code once; the archive's `units_split` needs the claim file's units and no longer ties a payment to the line by "the
  code billed once"; `states.code_once` (via `_filed_units`) and the paid-later proof accept a payment on another answer
  only once every unit the claim file billed is paid.
- On the copy: 12 DENIED_DUPLICATE_UNPAID items joined the billers' list ($742 sort value; 11 Medicare KY and 1 UMR),
  each with the claim file's two lines of the code (59, RT/LT or none), one paid, the other OA-18 or PI-18, and EMA
  holding one unit's charge open. One (6483e723, UMR 11401) had been closed by "the code billed once"; it is a corrected
  claim with modifier 76 sent and unanswered, now follow-up due (the auditor's worked-waiting unit of $249.46). Two
  Humana MA 17263-79 CO-4 items left (2e43b1b6, reviewed WRONG: already paid; and its twin 8b744a9d): the claim file
  billed the code once, so the payment on the bill's other answer is theirs (done, paid later).
- Tests (tests/test_left_on_table.py, both store kinds): the second lesion listed (work now, sized at the payer's rate),
  on 2026-09-14, a leap day 2028-02-29 and a year end 2026-12-31; EMA's payment of the first lesion closes nothing; the
  corrected claim's payment takes it off the list (unworked: the decision log says no longer raised) or, worked, it waits
  on the person with the payment as proof ("mark it Paid"); paid before the first run, nothing is listed; guards: one
  lesion billed and its copy denied, the bill sent twice with one lesion, no claim file; a person's decision (lost) stands.
- Break check: each of the seven hooks broken alone on a copy fails its tests (the duplicate rule 12 tests, later payment
  10, the archive's units rule 10, states' code-once 10, the paid-later proof 2, detect's code-once and the EMA closure 2
  each); restored exactly (git diff clean).

### D1, the mend (2 Dec 2026: the independent check's two blocking problems)
- Problem 1, the run's critical self-check. 'No item to work was already paid after its denial' (precision_guard:
  critical, the run held above 5 new offenders) read the first lesion's payment, made a week after the second lesion's
  duplicate denial, as payment of that denial: `selfcheck.later_payments` matched by bill, date and code only. On the
  private copy 5 of D1's 12 items were offenders ($407.42), the check exactly at its limit: one more such item and the
  run goes to safe mode (the last good worklist kept, automatic closures held). cycle_run.py runs no self-check, so the
  unit's own measurement could not see it; the mend's measurement runs the check on the measured copy.
  - Change: `selfcheck._other_lesions_unpaid`: the payer answered the item's line apart from another lesion of the code
    and has not paid them all (the claim file billed the code on lines of their own, the item's own answer carries fewer
    of those units, and the item's payer paid fewer units than the claim file billed, on its standing answers less its
    reversals). Hook: `later_payments` counts none of the later 835 money of the code for such an item (EMA's postings
    no 835 carries still count). later_payments feeds the run's check and the weekly audit's "paid after" reading.
    Lesions the payer answered together keep the check's reading as before, so it stays as strict wherever nothing tells
    the lesions apart.
- Problem 2, one line of several units. `claim_file_units` counted a code billed on ONE claim-file line of several units
  (11103 x 2, 17003 x 7) as that many lesions, and a denial often leaves its units unreported (SVC05 0 or empty), so
  `states.code_once` turned false for a denial of a line another payer had paid in full, and every rule that reads it
  stopped tying that payment to the line. On the copy 2 items moved from done (paid before by another payer) to
  expired, $22.31 added to lost to deadlines (9948f664, a Medicare Supplement's denial of 11103 x 2; 17b03b03, 17003).
  - Change: `archive_rules.claim_file_units` counts a code only where one send billed it on two lines or more (its new
    `lines` argument, 2 by default): a second lesion is a line of its own. Every D1 hook reads it (detect's duplicate
    rule, later payment and code-once; the archive's units rule; states.code_once; the self-check), so a line of several
    units is read as before D1 in all of them at once. `lines=1` (the whole claim file, any lines) is kept for
    `states.paid_proof`'s test "every unit the claim file billed is paid": a code the payer's answer carries on two lines
    that the claim file billed once (the payer repeated the line) is paid by the payer's later payment of it. D1's first
    commit closed 2 Humana MA 17263-79 CO-4 items that way (2e43b1b6, reviewed WRONG, and its twin 8b744a9d); the line
    gate alone brought both back to the list (measurement 1 below); `lines=1` keeps them off.
- Tests (tests/test_left_on_table.py, each on both store kinds): the listed second lesion passes the run's check, and the
  check names it once the corrected claim's payment of the second lesion is on file; another payer's share of the first
  lesion, and a payment of the second lesion the payer took back, pay nothing; the weekly audit's paid-after reading
  agrees; lesions answered together keep the check's reading (the later $60.00 counts); another plan's denial of an
  11103 x 2 line Medicare paid stays done (paid before by another payer) with its units reported as 0, 1 or not at all;
  the same payer's later CO-16 copy of a 17003 x 7 line it paid is not listed; 17263-79 billed once and answered on two
  lines is done once paid later; claim_file_units counts a second line, not a line's units; a line's own payment (its
  line control number) before its duplicate denial still closes it (rule 1's reclass, done). On ddac591 16 of the 24
  fail (the check, the own money, the audit, the 11103 and the claim-file tests); the 17003 case and the two controls
  pass before and after (guards); the 17263 case passes on ddac591 and fails on the line gate alone.
- Break check (each alone, restored exactly: cmp, git diff unchanged): no line gate fails 8 tests; the paid-later proof
  on the line gate 2; the self-check hook off 8; every payer's units counted 2; reversals not subtracted 2; lesions
  answered apart not required 2; units paid not read 2.
- Not changed, the paid-first variant of D1 (a follow-up, below): where the payer paid the first lesion before it
  denied the second as a duplicate, a paid-before rule closes the denial. A change to the archive's rule 1 alone was
  tried and taken out: on the copy it would have listed five 77401 duplicates (a per-day code, not owed) and left the
  states rule's closures as they are.

### D2 (sample DE10): a visit the payer priced, then denied
- Verdict: real gap, fixed. The payer reported its allowed amount (AMT*B6 $38.37) and paid nothing, CO-97 taking the whole
  charge (or the allowed part beside CO-45), nothing on the patient. The zero-paid line rule read only lines allowed
  nothing, and the underpayment rule only paid lines: the line fell through every rule.
- Change: `Detector._denied_as_priced`: on a claim processed as primary, denial reasons (CO, PI, OA, the routine
  reductions left out) taking at least the allowed amount make the line a zero-paid denial; a duplicate's reasons stay
  with the duplicate rule.
- On the copy: 2 EM_BUNDLED_MOD25 items joined (WellCare Medicaid 99213-25, CO-97 on the whole charge, $38.37 each).
- Tests: the 99213-25 bundling denial listed (both CAS shapes, both store kinds); a person's decision (lost) stands;
  guards: the allowed amount on the deductible, a second payer's OA-23, a duplicate, a reason short of the allowed amount,
  the visit paid.
- Break check: `_denied_as_priced` returning False fails the 4 listing tests and the 2 decision tests; restored exactly.

### E1 (sample DE11): the first payer's denial in EMA beside only the second payer's 835
- Verdict: real gap, fixed. EMA's denial rule (C5, `ema_checks.ema_denials`) counted any 835 line of the bill (or of
  the patient), date and code as the denial's own remittance. When the only 835 on file is the second payer's answer
  (processed as secondary, CLP02 2, 3, 20 or 21: OA-23 for the first payer's decision), the first payer's own denial was
  never listed, and no 835 rule lists a second payer's OA-23. On the store, 2 such lines in 2026 besides a 77600 the
  second payer paid: a Medicare Indiana 99213-24-57 (Anthem's 835 only) and a Humana MA 99214-57 CO-97 (TRICARE's only).
- Change: `ema_checks._later_payer_answers` (of the lines of a visit with a second payer that an 835 line covers, those
  whose every 835 line is a later payer's answer, with those payers' groups) and `_first_payers_own_denial` (the denial
  is the line's first payer's and none of those 835s is that payer's own). Hooks in `ema_denials`: the coverage test
  became `covered_835` (unchanged rules); a covered line waits for that test once the denying payer is known.
- On the copy: both lines listed (3af6bd5d Medicare IN, 0c951533 Humana MA; work now).
- Tests: listed on both store kinds, three dates (2026-03-02, a leap day 2024-02-29, a year end 2025-12-31: EMA's readers
  take no posting dated after today) and two shapes (the payer's CO-97 with its $0 answer; the A/R's Denied row with no
  reason, as in the sample); listed on the billers' list by a full detection run and a person's decision stands; guards:
  an answer as primary, the first payer's own 835 as secondary (CO-22), the second payer's own denial (before and after
  the first paid), a later payer's denial under another name, paid since, reversed, a denial netting to $0.
- Break check: `_later_payer_answers` returning nothing fails the 14 listing tests; `_first_payers_own_denial` returning
  True fails 4 guards, without its payer test 2, without its first-payer test 2; restored exactly. Its first commit named
  a tuple LATER_PAYER_STATUSES that shadowed the module's frozenset of the same name and broke the unposted-payments
  check (6 tests of test_ema_checks and test_ema_wiring caught it on the covering run; the measured copy that ran it was
  thrown away); f036f7b uses the module's own.

### E2 and N1 (samples DE7 and NE7): a line the payer left unpaid after it answered the visit
- Verdict: real gaps, fixed. E2: EMA shows nothing posted on a line, open with insurance and nothing on the patient,
  while the visit's first payer paid the claim's other lines, and no remittance of the visit is on file (the payer's
  answer of the line, a bundling denial most often, was never posted). N1: the payer's own answer of the line (its
  write-down under its check) left the rest open and paid nothing, or the payer paid the line and took the payment back
  and nothing was paid since. The answered rule calls the claim answered, and C5 read only lines with a denial reason
  or the A/R's Denied row with an amount, so no rule listed the money.
- Change: `ema_checks._left_unpaid` adds such lines to C5 (each with the payer's answer date and how), and
  `_reason_text` names them on the item ("Nothing paid", "Payment taken back"); the item is titled "Not paid in EMA (the
  payer answered the visit and paid nothing here)" or "(the payer took its payment back and has not paid again)". A line
  still Payment Pending is listed UNPAID_WAIT_DAYS (60) after the payer's answer (EMA posts the rest within weeks and a
  payer may hold one line for records); one EMA shows Denied is listed at once, as the A/R's Denied row with an amount
  is. Any 835 of the visit on file decides instead (the line's own, or a trace on the EMA claim). Sized at no more than
  the line still holds open. Hooks in `ema_denials`: the lines join before C5 reads anything; an unpaid line skips the
  "no reason" exit, is dated by the payer's answer, and its expected amount is capped at its balance.
- On the copy: 5 items (2 E2 at VA Community Care, 15275 $150.01 and 77600 $492.13; a UHC MA 99214 of 2025 $63.89; a
  Humana MA line beside an A/R Denied line $94.66; and NE7, the Medicaid plan's 99204 taken back, $84.20, listed as
  expired: past the plan's window, so it counts as lost to deadlines). DE7 and two Medicare Advantage visits with an
  E/M left unposted are not listed yet: their other lines were paid 40, 36 and 4 days before the run day, under the
  60-day wait (owner question 3). The 77600 item goes to the owner's line once the owner's rule for 77600 (1 Dec: not
  pursued) is applied, as the code-policy unit does through the owner's decision.
- Tests: E2, E2 shown Denied (listed 10 days after the answer), N1 and N1 taken back, each listed on both store kinds on
  three dates (2026-03-02, a leap day 2024-02-29, a year end 2025-12-31); a full detection run lists E2 on the billers'
  list and a person's decision (lost) stands; guards: answered recently, the visit's 835 with and without the line, the
  patient's share, a line charged after the answer, paid since, under $5, settled in EMA, rejected before the payer, the
  other lines' payment taken back (the biopsy is not listed; those lines are, as taken back), N1 answered recently,
  another payer's write-down, paid since, taken back recently, taken back and paid again, another payer's payment taken
  back.
- Break check, each alone, restored exactly (cmp): no rule fails 14 tests; no wait 4; no late-charge test 2; any payer's
  write-down 2; no payment test 4; no 835 test 2; no cap 6; the other line's payment not standing 2; no Denied status 6;
  no wait exemption for Denied 6; no taken-back branch 8; any payer's takeback 2; no wait for a takeback 2; one reason
  text for both 8.

## Measurement (private copy of main's run of 2026-11-24, one cycle per tree, gold_check.py with the owner's work left out)

| | base dcc7194 | D1, D2 (eb17d9d) | all (3cdd48b) |
|---|---|---|---|
| Work now (billers' list) | 3,300 items, $463,020.94, sort value $228,834.68 | 3,312, $463,939.54, $229,414.43 | 3,317, $464,864.01, $229,568.14 |
| WRONG gone / still listed | 380 / 343 | 381 / 342 | 381 / 342 |
| RIGHT left the list | 34 | 34 (the same 34 ids) | 34 (the same 34 ids) |
| AMOUNT_OFF now right / still off / left | 4 / 50 / 3 | 4 / 50 / 3 | 4 / 50 / 3 |
| auditor, denied (2026, owed, no item) | 618, $31,924 | 607, $30,833 | 607, $30,833 |
| auditor, never answered | 354, $24,877 | 354, $24,877 | 354, $24,877 |
| auditor, short | 295, $10,696 | 295, $10,696 | 295, $10,696 |
| auditor, worked and waiting | 7, $254 | 6, $4 | 6, $4 |

- Joined the billers' list against the base (3cdd48b): 19 items, sort value $907.44: 12 D1, 2 D2, 2 E1, 3 E2/N1. None
  is a reviewed item, so no reviewed WRONG item joined. Left: 2 (the Humana MA pair above, one reviewed WRONG). No RIGHT
  or AMOUNT_OFF item left; nothing a person decided reopened (each group's decision test; the run's decision rules are
  untouched).
- The auditor's totals fall by the fixed groups it can see: denied -11 units, -$1,091 (D1 and D2: the earlier estimate
  was 11 units, $1,095), worked and waiting -1 unit, -$250 (the D1 resend). It cannot see an item about a denial only EMA
  saw (an EMA_DENIED item has no 835 line or claim key), so E1, E2 and N1 move none of its totals. Read by EMA claim and
  code instead (cover.py), 4 of its units ($474) moved from no item to listed: the two E1 lines ($157, work now), an E2
  line ($150, work now) and NE7 ($167, expired).
- Every C5 step ran without error on 3cdd48b (ema_error_steps empty); EMA_DENIED items 406 to 418 (12 more: some
  expired or waiting, 5 on the list).

### The mend's measurement (c20f239, one cycle on a fresh private copy, the gold check, then the run's precision guard on
### the measured copy; the copy deleted after)

| | ddac591 (the checker's run) | measurement 1 (the line gate and the check, no lines=1) | the mend, c20f239 |
|---|---|---|---|
| precision guard ('No item to work was already paid after its denial') | fail, 5 offenders, $407.42 (all D1) | ok, 0 | ok, 0 |
| Work now (billers' list) | 3,317 items, $464,864.01, sort value $229,568.14 | 3,319, $465,190.93, $229,757.04 | 3,317, $464,864.01, $229,568.14 |
| WRONG gone / still listed | 381 / 342 | 380 / 343 (2e43b1b6 back) | 381 / 342 |
| RIGHT left the list | 34 | 34 | 34 (the same 34 ids as the base) |
| AMOUNT_OFF now right / still off / left | 4 / 50 / 3 | 4 / 50 / 3 | 4 / 50 / 3 |
| auditor: denied, never answered, short, worked and waiting | 607 $30,833; 354 $24,877; 295 $10,696; 6 $4 | the same | the same |

- Against ddac591 exactly two items changed state, both the checker's: 9948f664 and 17b03b03 went from expired back to
  done (paid before by another payer, as on the base), $22.31 less lost to deadlines. The billers' list is the same
  3,317 items; against the base it gained D1's 12, D2's 2, E1's 2 and E2/N1's 3 (19, $907.44) and lost the Humana MA
  17263-79 pair (2e43b1b6 reviewed WRONG): no RIGHT or AMOUNT_OFF item left.
- The 12 D1 items stay listed and the run's check passes: the five it named (c6eba7d1, c4a01b2a, be14c649, ddcc8d13,
  633fd156) are second lesions whose payer answered them apart and paid one of the two lines.

## What is left of the auditor's in-scope list (3cdd48b, by where RemitWatch stands)
- Denied, 607 units ($30,833): 87 ($19,109) on the same code and 54 more ($6,088) on the claim sit under open items
  (EMA_DENIED and others) the auditor cannot map; 287 EMA-only with no item ($2,140): 200 drug placeholder units ($370),
  one 45-unit Q9999 line ($592) EMA shows paid in part ($342 paid, $249 open: a short payment, not a denial), G2211 (the
  owner's pattern), and a few lines under the E2 wait; 74 on 835s with no item ($2,858): G2211 (the owner's), CO-131
  beside the deductible (6 units $1,501: not a denial), 13 units of a 17003 OA-16 on a claim all on the deductible ($174:
  the payer would pay nothing more), and singles; 101 drug units on closed items ($101).
- Never answered, 354 units ($24,877): 281 ($15,380) and 51 ($4,882) with no item: per the earlier trace, the waiting
  view (not yet due) and EMA's answers the auditor's bridge does not find (answered: auditor wrong).
- Short, 295 units ($10,696): owner questions 1 and 2 (249 units, $7,766), the day's ranking (DE unit), the rest listed.
- Follow-up, D1 paid first (found in the mend, not changed). On the copy (measurement 1 of the mend), 14
  DENIED_DUPLICATE_UNPAID items are closed as paid before although the bill's claim file billed the code on two lines and
  the payer paid fewer units than it billed: 5 are 77401 at Humana MA ($33.99 each: a per-day code, so the second line is
  not owed), 2 17311 ($550.49 and $540.95), 3 69100, 2 17263, 1 11402 (Medica, $191.74), 1 40490. Seven are closed by
  the archive's rule 1 (`same_payer_paid_before`, which ties the earlier payment to the line because the denial's answer
  bills the code once) and seven by states' own paid_before_duplicate rule. Listing them needs both rules changed
  together and a test that tells a code paid once a day (detect.once_codes measures it from the archive) from a second
  lesion; the 77401 five must stay closed.

## Owner questions
1. Lines whose allowed amount went to the patient's deductible, coinsurance or copay below the payer's usual rate (96
   units, $3,412 in 2026 by the auditor): RemitWatch never reads a line paid nothing for underpayment. The payer pays
   nothing more on a deductible (the patient would owe more after a repricing); on a copay the payer would pay the
   difference. List them, or leave them to the owner's rate patterns?
2. Paid lines under the payer's usual amount by less than a one-off appeal is worth, or at an amount the payer uses
   routinely (153 units, $4,354): the auditor counts them; RemitWatch leaves them to the owner's rate patterns.
3. E2's wait: a line still Payment Pending with nothing posted is listed 60 days after the payer paid the visit's other
   lines. At 30 days, DE7 (UMR, 40 days) and a UHC MA visit (36 days) would be listed now. Keep 60?

## The auditor's own gaps (for the auditor's next round, plans/tools)
- Items about a denial only EMA saw (EMA_DENIED with no 835 line or claim key) take no units: 87 units ($19,109) in 2026
  are listed and counted as left on the table, and E1, E2 and N1's items cannot lower its totals.
- Its EMA bridge is by bill (and a unique line match): an EMA claim RemitWatch finds by content, send-day twins or the
  patient's keyed name is missed, and the write-down plus the patient's payment is not read as the payer's answer.
- A $1.00 placeholder line billed for many units is priced per unit at a rate, not as a placeholder.
- CO-131 (a plan's negotiated discount) beside PR-1 is read as a denial.
- A line EMA has not finished posting (the payer paid the visit's other lines days ago) counts as denied at once.

## Tests run
- tests/test_left_on_table.py (106 tests): Python 3.11.1 with SQLite 3.40.0, 3.12.3 with 3.45.1, the newest libraries
  (3.13.18 with 3.53.1) and python3 3.13.18 with 3.53.1: 106 passed in each.
- The files covering C5 and the states (25 files: test_left_on_table, test_ema_checks, test_ema_wiring, test_fx_ema,
  test_answer_needs_proof, test_code_policy, test_guard_a, test_guard_a_settled, test_guard_paid_elsewhere,
  test_worked_again, test_payer_code_rules, test_recovery_rates, test_m1_exports, test_merge_vanished_policy,
  test_gap_unseen, test_last_window, test_fx_windows, test_payer_windows, test_payer_windows_review, test_ema_pages,
  test_ema_pages2, test_decisions_review, test_archive, test_docs, test_selfcheck) on a frozen copy of 3cdd48b with
  python3: 1,535 passed, 1 skipped (one of those files' own conditional skips). D1 and D2's covering files (35
  files, the earlier run): 2,312 passed. No page changed (no node checks). The new SQL is plain selects and joins (no
  function newer than SQLite 3.40).
- The mend (c20f239): tests/test_left_on_table.py has 152 tests. With test_selfcheck, test_precision_guard_counts_only_
  standing_money, test_archive_rules and test_docs: Python 3.11.1 with SQLite 3.40.0 597 passed, 37 skipped (test_
  selfcheck's store-image tests: that build cannot serialize; test_left_on_table alone 152 passed, none skipped), 3.12.3
  with 3.45.1 633 passed, 1 skipped, the newest libraries (3.13.18 with 3.53.1) 633 passed, 1 skipped (a first run there
  ended in 94 setup errors while the shared disk was full; rerun alone, then whole, clean). The 25 files covering the
  changed functions (test_archive, test_archive_rules, test_decisions, test_decisions_review, test_ema_checks,
  test_features, test_fx_837, test_fx_ema, test_fx_hosts, test_gap_one_claim, test_guard_a, test_guard_a_settled,
  test_hotfix2d, test_left_on_table, the four test_medicare_window files, test_plan_rates, test_precision_guard_counts_
  only_standing_money, test_selfcheck, test_sizes_and_rates, test_skin_subs, test_states, test_story) with python3:
  1,976 passed. The new SQL is a plain select with joins (SQLite 3.40 and 3.45 alike).
