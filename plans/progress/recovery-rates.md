# recovery-rates: the ranking reads every answer the store holds, the payer's own record first

Status (2026-12-01): done on branch wip/recovery-rates, from 52cf5eb. Commits 7ebdda7 (failing tests first), 08c80ad (the
fix), a77beca (the order of the payer's own levels; an overturned EMA denial), a851692 (failing test first: a denial EMA
shows with no reason), fc4adb3 (its fix), and this note. Not pushed.

## The problem

Found by the item-by-item review of the real Work now list (2026-12-01). Owner rule 4 ranks work by dollars times the
payer's historical recovery rate for the pattern, with the basis shown. selfcheck.recovery_rates took the rate from the
835 archive only. VA Community Care's remittances never reach the store: its answers to 77600 are in EMA's books only
(232 answered, 3 paid). With no 835 case for VA, each of its EMA_DENIED items fell through every level to every payer's
rate for its reason (83% for CO-B15) and ranked near the top of the billers' list, while the item's own "Why VA
Community Care does not pay 77600" block (rarely_paid.py) said VA almost never pays the code. The owner's decision 4
(HANDOFF 3b) keeps such codes listed and pursued, so the fix is the ranking and its words, not hiding them.

## What changed (remitwatch/selfcheck.py, section 12)

1. Every answer, counted once. recovery_rates adds the denials only EMA's books hold (_ema_denial_cases) to the 835
   archive's (_denial_cases, unchanged). An EMA case is a claim line its primary payer denied for a reason of its own
   (CO, OA or PI, not a routine reduction, at least $5 net) with no insurance money on the line by that day; it is
   recovered when insurance money was posted after the denial on the line, or on another of EMA's claims for the same
   patient, date and code (a claim sent again). A line counts only when no remittance answers it, C5's ground: no 835
   line for its bill, date and code (or a whole-claim 835 denial that day); no 835 line for its patient, date and code;
   no check on its EMA claim that an 835 carries. EMA's cases are mature 90 days before the newest posting EMA's books
   show (their own clock). Payer groups are EMA's, as its EMA_DENIED items name them. The tables read are the store's
   summaries of the ledger's postings (ema_lines, ema_line_reasons, ema_line_payments), which both hosts hold.
2. A denial EMA posted and then took back (two rows or more of the reason, netting under $5) counts when insurance
   money followed it: the payer overturned it and paid. The 835 archive counts such a denial line and its later
   payment; counted only while it stands, the wins of an appeal would never show in the payer's record. Taken back with
   nothing paid after it (a posting corrected, or the amount moved to the patient), or a single $0 reason row, it
   decides nothing.
3. A payer group x code level. The order (expected_value):
   - the run's own count for the payer and code (rarely_paid's facts, meta rarely_paid:why, the drawer's "Why <payer>
     does not pay <code>") when it says the payer almost never pays the code (rarely_paid.is_rare: at least 20 answers,
     5% or less paid): the rate is that count, the words name it;
   - the payer's own denials: code x reason x modifier, code x reason, reason (any code), then its record for the code:
     code (any reason), then the facts' count of its answers to the code where it holds 10;
   - only then every payer's: reason, then all denials, the words saying how few cases the payer has ("VA Community
     Care has 4 denials of 77600 on file, fewer than 10").
4. A denial EMA shows with no reason posted (C5's "A/R Denied" item, no reason code) was ranked by its full dollars
   under words for a short payment or an unanswered claim. It is the payer's denial of the code: the levels that need no
   reason decide (the payer's denials of the code, then its answers, then all denials), and the words say "EMA shows no
   reason for this denial". A second payer never billed and the claim-level items keep their full dollars.
5. The words name whose count it is, and say when EMA's books hold the cases, so a person checks the right books:
   "payer group x code, all answers: VA Community Care paid 3 of 232 of its answers to 77600 (1%; EMA's books, services
   from 2025-01-01)", "payer group x code x reason: <payer> later paid 4 of 12 of its denials of 99213 for reason 197
   (33% of their dollars)", "..., all from EMA's books". The facts' count is the one with more answers, the remittances'
   on a tie, which is the count the drawer shows for that payer. The basis is kept to 300 characters (was 200).
6. Facts the run did not write as counts (text, true, negative, more paid than answered) decide nothing.
7. apply_expected_values reads the columns rarely_paid.item_codes needs (the service date; the evidence of an EMA denial
   or a whole-claim denial only), in batches. Both hosts call it from detection's save (detect._after_save_checks: the
   server's cycle through pipeline.run_detection, the serverless one through cloud.py's Detector run), as before. The
   summary in meta selfcheck:rates adds the cases by source and the number of facts.

## Decisions, with the evidence (the private copy; aggregates only)

- The payer's reason record before its code record. The task text reads two ways: "the payer's answers to the code
  decide even if the reason-specific level is thin" can mean the payer x code x reason level or every one of the
  payer's reason levels. A leave-one-out test over the 26,678 matured denials, on the 2,228 whose payer x code x reason
  level is thin while both payer x code and payer x reason hold 10: payer x reason predicts the recovery better on
  every score (Brier on paid 0.208 against 0.231; on the share of dollars 0.156 against 0.183; dollar-weighted error
  0.270 against 0.351; every payer's reason rate scores 0.237, 0.176 and 0.282 there). So the payer's reason levels come
  first. Putting the code first instead (measured on the same copy) moves 1,482 items of payers with remittances (178 on
  Work now, 509 of them up, +$3,825 of expected value) from payer x reason to payer x code; the first 25 claim rows stay
  the same 25 items in another order, 96 of the first 100 stay. It is one line to change (the order tuple in
  expected_value) if the owner prefers the code. Where the payer's reason levels are thin too (167 cases), the payer's
  code record and every payer's reason rate each win on some scores; the task's rule (the payer's own record first)
  decides there.
- The facts outrank the payer's detailed levels. On the copy, 554 items moved to the facts from the payer's own
  levels (525 from payer x code x reason x modifier, 28 from payer x code x reason, 1 from payer x reason); none of
  them said 30% or more before (the highest 15.7%, 553 under 10%). They are UnitedHealthcare Medicare Advantage's
  G6001 (500 items, now 2.2%: 8 of 365), UnitedHealthcare's G6001 (27, 0%) and Anthem / BCBS's 77600 from 2026 (27,
  3.9%). 245 moved to the facts from every payer's levels: VA's EMA denials of 77600 (218), UHC Medicare Advantage's
  EMA denials of G6001 (26), one Medicaid (other) 88305. Of the 212 that moved from a rate of 30% or more, 211 are
  VA's EMA denials of 77600.
- The coverage rule leaves out any line a remittance may answer. Over the 9,669 mature EMA denial lines: 8,443 of those
  left out have their denial on an 835 (the archive counts them); 457 were paid by the day of the denial; 22 unpaid
  denials are counted by neither source; no line was denied outside the 835s and paid later, so the rule hides no
  recovery here.
- The two vocabularies of payer groups (the 835s', EMA's) are kept apart: an EMA_DENIED item reads EMA's cases under
  EMA's name, an 835 item the 835 cases under the 835's. Four companies' plans are held under two names (Anthem, Humana
  and UHC Medicare Advantage; the Medicaid programs). Measured: of the EMA_DENIED items ranked by a level that mixes
  payers, 2 (none on Work now, $95) would have found the same payer's 835 record for the code under the other name.
  Matching by company (ema_checks._family) would also merge Kentucky's and Indiana's Medicaid, so it is left out.
- VA's one 77600 line paid after a denial had its CO-96 taken back when VA paid: the overturned-denial rule adds 2
  cases on the copy (that one, and a Tricare 99214), both paid later; it is what lets such wins count as more of VA's
  appeals succeed. VA's own EMA cases for 77600: 190, 1 paid later (its answers in the facts: 232, 3 paid).

## Tests (tests/test_recovery_rates.py, invented data, 38 cases)

Each case on the file store, the compact in-memory store and its serialized image (cloud.load_raw's way); the cycle
case through EMA's readers and the detection run on the file store and the compact store.
- a payer whose answers only EMA's books hold is ranked by its own record for the code, below a smaller item of a
  pattern that pays (the Worklist's own order expression);
- a denial EMA shows with no reason: the payer's own denials of the code, else all denials, never its full dollars;
  ranked below a smaller item of a pattern that pays; a second payer never billed keeps its full dollars;
- the reason level across payers only when the payer has too few cases for the code, the words saying so;
- a payer with remittance history keeps today's level (its words now name it);
- an answer in both the 835s and EMA's books is counted once: by the bill, by a check an 835 carries, by the patient,
  date and code;
- the run's facts decide the rate and the words, the same count as the drawer; fewer than 20 answers do not;
- the payer's own record order: reason, then code, then its answers, then every payer's;
- EMA's books are judged mature by their own newest posting (a leap day, across the year's end);
- which EMA lines are a payer's denial: paid the day it was denied (no), money taken back (not paid), the denial
  taken back (only when paid after), a second payer's denial (no), a claim sent again and paid (recovered, 71 days), a
  routine reason (no), too recent (no);
- malformed facts and payer names in other scripts;
- the cycle: VA denied 77600 on 25 claims only EMA's books show, paid 1; its 24 items are worth 1 of 25 in the
  drawer's words and rank below Blue Cross's smaller B15 denial.
All 35 of the first commit failed on 52cf5eb (the cycle case with exactly the review's symptom: 0.8333 from "reason: 10
of 12 denials like this later paid"); the 3 of the no-reason case failed on a77beca (no rate: full dollars). Breaking
each part made its own tests fail, restored with git checkout each time (git diff clean after): no EMA source (29
failed); each of the three coverage rules (3 each); no facts override (8); the facts deciding even when not rare (6);
code before reason (6); no payer x code level (12); no answers-count step (3); paid on the denial day counted, a second
payer's denial counted, a taken-back unpaid denial counted, taken-back denials never counted, a resubmission's payment
ignored (3 each); the 835's clock for EMA's books (8); text read as counts (3); a denial with no reason at its full
dollars (3); its words dropped (3); words without whose count (23).

## Measured (private world copy, eit/run/world.sqlite with its ledger; aggregates only)

Run as detection's save runs it (apply_expected_values(conn, recovery_rates(conn)) on the store's connection), base
code (52cf5eb) first, then this tree (fc4adb3), on one copy; the Worklist read through /api/findings as desk.js asks
(the four money categories, live, state todo, sort value, the owner's rate patterns last), day 2026-11-24. The copies
were deleted after the measurement.
- Cases: 26,115 from the 835 archive (unchanged) and 563 from EMA's books; 23 pairs of facts. Rates in 5.8 s (2.0 s
  before) on the server's store; Vercel reads no Production by default, so EMA's line tables add nothing there.
- Value changed on 1,930 of 16,433 items (633 on Work now; 561 up; -$57,352 of expected value, -$37,395 on Work now).
  By signal: EMA_DENIED 384, CLAIM_DENIED_UNPAID 332, DENIED_MEDICAL_NECESSITY 267, DENIED_AUTH 260, DENIED_NONCOVERED
  169, PROCEDURE_BUNDLED 156, DENIED_PLAN_EXCLUSION 108, DENIED_OTHER 45, the others under 40 each. By signal and payer
  group, the largest: EMA_DENIED VA Community Care 227 (all down, -$41,102); DENIED_MEDICAL_NECESSITY 265 and
  DENIED_AUTH 234 UnitedHealthcare Medicare Advantage (G6001 by its own count: up, +$437 and +$550); CLAIM_DENIED_UNPAID
  Anthem / BCBS 169 (-$126), Medicaid KY 109 (-$993), Medicaid IN 29; DENIED_PLAN_EXCLUSION Medicare KY (CGS J15) 95;
  PROCEDURE_BUNDLED Humana Medicare Advantage 87; DENIED_NONCOVERED Self-funded plan TPAs 56, Humana Medicare Advantage
  55 (-$1,152); EMA_DENIED Humana Medicare Advantage 55 (-$1,569, 27 of them denials with no reason), Anthem Medicare
  Advantage 33 (-$1,128), UHC Medicare Advantage 26; DENIED_OTHER Anthem / BCBS 20 (-$6,868: 77600 from 2026, no
  reason on file, now Anthem's own count); then smaller groups. Most of the rest moved within one level because EMA's
  cases joined its counts.
- Level moves: 498 payer x code x reason x modifier to the facts (G6001); 245 every payer's reason rate to the facts;
  140 every payer's reason rate and 84 all denials to payer x code; 36 denials with no reason from full dollars (26 to
  payer x code, 10 to all denials); 20 DENIED_OTHER with no reason from full dollars to the facts.
- VA Community Care's 135 EMA denials of 77600 on the Worklist: before, best rank 68, median 494, 33 in the first 100;
  after, best rank 2,422, median 2,778, none in the first 500. Its 139 EMA_DENIED items on Work now: expected value
  $28,492 before, $894 after, of $67,261 at stake; 135 of them on its own count (3 of 232).
- The first 25 claim rows of the Worklist are the same 25 items before and after; rows 18 and 19 swap
  (CLAIM_DENIED_UNPAID Anthem / BCBS and NO_ANSWER UnitedHealthcare Medicare Advantage). Before and after, in order:
  DENIED_MISSING_MODIFIER Medicare KY (CGS J15); DENIED_MEDICAL_NECESSITY Medicare KY (CGS J15) x5; Medicare IN (WPS
  J8); Medicare KY (CGS J15) x4; NO_ANSWER UHC Integrated Services (Wausau); NO_ANSWER Tricare x2; NO_ANSWER
  UnitedHealthcare Medicare Advantage; NO_ANSWER United Healthcare Shared Services; REJECTED_PRE_PAYER VA Community
  Care; (18, 19); NO_ANSWER Anthem / BCBS; NO_ANSWER UnitedHealthcare Medicare Advantage; NO_ANSWER VA Community Care;
  DENIED_MEDICAL_NECESSITY Medicare IN (WPS J8); Medicare KY (CGS J15); UMWA Health & Retirement Funds.
- The first 100 claim rows: 66 the same items. Left: VA's EMA denials (33) and one UMWA denial with no reason; in: 22
  CODE_CHANGED Anthem / BCBS, 3 CLAIM_DENIED_UNPAID Anthem / BCBS, and single items of other kinds.

## Suites

On fc4adb3, one file at a time: the files that read the ranking or rarely_paid (grep tests/ for recovery_rates,
expected_value, apply_expected_values, recovery_basis, recovery_rate, rarely_paid, sort=value, _value_sql:
test_recovery_rates, test_selfcheck, test_payer_code_rules, test_decisions_review, test_ema_pages, test_fx_ema,
test_hooks, test_merge_skin_rows, test_merge_vanished_policy, test_rate_reviews_expire_past_every_window, test_results,
test_scoreboard_year, test_skin_label), with test_ema_wiring (the cycle the new cycle case runs) and test_docs.
- Python 3.13.18, SQLite 3.53.1: 1,056 passed, 1 skipped (test_docs' own skip).
- The same in a fresh virtual environment with pip install --upgrade -r requirements-dev.txt (FastAPI 0.165.0, Starlette
  1.10.0, pydantic 2.14.4, anthropic 2.15.0): 1,056 passed, 1 skipped.
- Python 3.12.3, SQLite 3.45.1: 1,056 passed, 1 skipped.
- Python 3.11.1, SQLite 3.40.0: 980 passed, 40 skipped (the image kind: no Connection.serialize in that build); 26
  failed and 11 errors, every one AttributeError: 'sqlite3.Connection' object has no attribute 'serialize' (test_hooks
  25 and 5, test_payer_code_rules 1, test_merge_skin_rows 1, test_skin_label 5): the same list fails on 52cf5eb in
  that environment. The new file there: 26 passed, 12 skipped.
- static/ did not change: the node checks were not needed. test_docs ran again on the commit that adds this note.

## For the integrator

- selfcheck.py is not one of detect.RULE_FILES: a deploy alone does not re-analyse. The ranking changes at the next
  analysis (the server's next cycle with a new file; on Vercel, the next "Run the analysis now"). The decision log will
  record the value change of each item it moves ("selfcheck:recovery_rate"): about 1,930 rows on the first run.
- Pre-existing, kept on purpose: a denial's expected dollars in the rate are the payer's usual amount for the code,
  else what was paid later, else 40% of the charge, so with no usual amount on file a paid case weighs more than an
  unpaid one in the dollar rate. EMA's cases follow the same rule so the two sources share one scale.
- Left as before: a whole-claim denial with no reason on file (CLAIM_DENIED_UNPAID, 8 on Work now, $1,147) keeps its
  full dollars: its code and whether the payer or the patient owes it need a look of their own.
- The drawer's own recovery step (states.recovery_of, story._recovery_step: the outcomes of earlier items like this) is
  a different figure and is unchanged.
