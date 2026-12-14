# The billers' Work now: is each item real? (started 11 Dec 2026)

The owner, 11 Dec: every time an item goes to the practice manager, something is wrong with it: the patient's name is
not there to find it in EMA's financials, the patient paid (in cash), the claim was already worked. "Even losing 5% on a
claim is an underpayment, but you have to make sure that wasn't paid by the patient." The software has to have the
checks itself, so that it does not need a session to catch these.

## What was measured (main 92ec068 on the private copy of 10 Dec, cycled on 2026-11-24)

The private copy: the store image downloaded on 10 Dec at 18:57 UTC (its SHA-256 begins 13f1b396a3c67d1d) with EMA's
four reports of the same download, read into world3 with every 837 (plans/tools/world3/README.md). The judge read's
finding ids are those of main measured on that copy ($RW_PRIV/m_main): a copy built from a later store image may give
other ids.

- The app's own weekly self-audit calls the list 97.7% clean: 52 of 2,257 Work now items look settled to its rules
  (`selfcheck._precision`: paid after or before, an ASC twin, worked and waiting, a duplicate listing, expired).
- `plans/tools/probes/list_check.py` (an independent check, no state rules of the app): of the billers' 2,135 Work now
  items with money ($225,029; the owner's line left out), 268 ($16,454) show a sign of being settled and 139 ($24,165) a
  sign of being worked, 387 ($38,785) in all. Read item by item (`--sample SIGN N`, numbers only), most signs did not
  hold:
  - The patient paid "beyond the 835's share that day" (149 items) or "on the line" (95): copays and deductibles the 835
    already put on the patient, or the patient's money for other services that day (cosmetic, estimates). It does not
    settle a downcode or an underpayment: the payer still owes the gap. Not a rule.
  - A later remittance "paid it" (14): the second unit of a service paid while the first was denied as a duplicate
    (EMA's balance shows the unit still open), or a payment the payer took back in full (the item's evidence
    `taken_back`; the probe did not read takebacks). The app was right in every one read.
  - The same service sent again after the answer (67): the app knows (state rules follow_up_due, work_answered,
    note_unread). The item is back on Work now because a follow-up fell due.
- Work now by the state rule that put each item there (billers' list, 2,513 items): open 1,916 ($189,567, nothing on
  file says anyone worked it), credit_refund 226, follow_up_due 94 ($18,163), note_unread 80 ($8,230), post_payment 32,
  credit_unposted_takeback 23, settled_in_ema 22, work_answered 18, and smaller rules.
- Names: on this copy, with names on, 328 of 2,513 rows ($69,519) show no patient: never answered 202 of 204,
  EMA-only denials 73 of 103, rejected before the payer 20 of 39 (a remittance not posted 25 of 39: those name a
  payment, by design). This copy's claims_837 keeps no names (the live server read its 837s again for names after
  7 Dec): measure again on world3 (837s read again with main's reader) before acting.
- The A/R notes: 1,542 A/R rows carry a note; the keyword reader found a kind in about 330. ema_note_readings is empty on
  this copy: the 20 Nov A/R was applied before the note reader existed (2 Dec), and the reader reads a report's notes
  only when a report is applied.

## The live server, read on 11 Dec (the owner's sign-in, read only)

- Names are on (REMITWATCH_SHOW_PHI): the practice manager sees full names, never initials.
- EMA's A/R and Production reports on the server are as of 20 Nov (21 days old): for 2,593 items to work ($352,864)
  RemitWatch cannot see work or postings in EMA since, and says so on every page. The 835s are current. This alone puts
  items worked or paid in EMA since 20 Nov on the lists: the likeliest cause of "already worked" and "the patient paid".
- The note reader has read no note on the server: no A/R report has been applied since it was added (2 Dec), so the
  Data tab's notes line is empty and every note is read by keywords only.
- No item is marked Started or Sent in the app (Today's work: working 0): people's work is not recorded there.
- A critical self-check fails: 42 open items ($9,085) left the list in the run of 11 Dec 02:57 with no reason recorded.

## Checking items against EMA (the owner's offer of 11 Dec: read only, never sent)

Done in the owner's own signed-in browser, connected to the session (Remote Control), after fresh EMA exports were read
by the server (so a wrong item measures the rules, not a stale feed). Read only: nothing posted, noted or changed in EMA.
Patients' details stay in the conversation and the private folder ($RW_PRIV/ema_check/); only counts and verdict types
come into the repository.

The sample: the live Work now (billers' list), by kind of work, about 60 items, at least 5 of each kind, picked by a hash
of the finding id; a pilot of 10 first, timed.

For each item, in EMA (patient search, then the Financials tab, the claim of the row's claim ID and date of service):
1. The line's balance now and whose it is (insurance or patient).
2. Payments posted after the payer's answer: insurance (which payer), patient (cash at the desk included).
3. Adjustments and write-offs after it: by EMA's posting rule or by a person, with the reason.
4. Work after it: a corrected or new claim sent, an appeal, records sent, a call, a billing note (its date and gist).
5. The item's amount against what EMA shows (allowed, paid, the patient's share; a known cut such as sequestration or a
   multiple-procedure reduction).
6. The item's next step against what a biller would do now.
7. Whether the row's patient, claim ID and date found the claim at once.

Verdicts: real; already_worked (what and when); paid_payer; paid_patient; settled_other (a person's write-off with a
reason, moved to the patient and collected); not_owed (a correct denial: non-covered, the patient's responsibility);
amount_wrong (real, another amount); step_wrong (real, another next step); cant_find (what the row lacked). Each wrong
item gets its cause (stale feed, a rule, a sign the rules cannot see) and, where a rule, a test.

## The judge read of 11 Dec: 162 Work now items against their raw rows

On main's measure of world3 (the private copy), judges read 162 of the billers' Work now items against every raw row
(835s, 837s, EMA's postings, the A/R, the ledger): the first 60 the page shows (sort "likely", the owner's work last) and
102 drawn across the kinds of work. A skeptic re-read every item called wrong; it agreed on 50 of 56 and corrected 2 (one
was real after all: a clinician paid 100% by that payer at that office's state, so 85% there is short; one was a wrong
step, not work already done). Their verdicts are kept privately as a gold file in gold_check.py's form (R, W, A, S, U).

- First screen: 38 of 60 right (63%; $24,564 of $31,569 by shortfall, 78%). Wrong: 8 wrong step, 6 wrong amount, 3
  already worked, 3 not owed, 2 paid to the practice outside any claim.
- Drawn: 68 of 102 right when read (67%), 34 wrong in some way.
- Recency was not the cause of any of them. Each is a rule that reads the rows wrongly.

What went wrong, by rule (each becomes a test and a fix):
1. Payments EMA "has not posted" (ema_checks C4 and K8): 11 of the first 60. A payer's bonus check (every line code
   BONUS) read as claim money; a $0 reprocessing remittance whose PLB credits offset its takebacks; a reversal-only $0
   remittance; a $0 posting under the check number making the check "matched"; a person's later back-out under the same
   check read as posted short, with no claim named on a 55-claim check; a voided EMA charge after the claim went out; a
   reversal of a payment no 835 carries; a same-payer offset taken from another patient's money.
2. An add-on code "missing its main procedure" (story.py): any paid line counted as the main procedure. It must be the
   add-on's own primary codes on the same claim, and when those were denied the item is the primary's denial.
3. Follow-up and state rules (states.py): a follow-up due on EMA's date though the payer's answer is on file; a
   resubmission that changed nothing and came back with the same denial; an undated EMA action reopening a line a person
   wrote off; a claim rebilled to the payer that is really primary (the new claim in the A/R) still shown as unworked; a
   timely-filing write-off of the practice's own routed to "let it go" while the payer's window is open; an item past
   its corrected-claim limit but inside its dispute window still told to send a corrected claim (4 of the drawn).
4. Amounts: a second unit valued at 100% where the payer cuts it to 50%; a denial sized by the payer group's usual rate
   or an older year's rate instead of the line's own price (charge less the payer's CO-45) or a sibling line's; the list
   and the drawer disagreeing.
5. Patient side: a claim never answered that EMA shows paid by the patient (no claim link, so the rule never looked); a
   patient payment that exactly matches two split lines left unallocated; a credit made by netting only half a pair.
6. Second payers and others: a health-care sharing plan treated as an insurer; a second payer listed before EMA posted the
   first payer's payment; a Medicaid secondary's share overstated (Medicaid's own allowed less the primary's payment).

## Fixes under way (11 Dec, 08:05)

Five branches from f6f2d07 (the merged head), each built test first by builders working from private task files (the
judge's right step and amount for each item; nothing from them goes into the repository), then reviewed by an
independent skeptic, answered and reviewed again: list/unposted (1), list/story (2 and routing), list/states (3),
list/amounts (4 and the PA/NP rate by office state), list/patient (5 and 6). They merge with the money-gaps groups; the
measure at step 6 then reads the judge's gold file too (gold_check.py, `S` for a wrong step).

## Two releases (the owner asked at 12:30 on 11 Dec how much was left: about 15 hours in all)

Release 1 ships what fixes the billers' list first, then release 2 the rest of the money-gaps handoff.
- Release 1: merge/money-gaps as it stands (holdings, the takeback state, the Work rows fix f6f2d07, write-offs and short
  payments, once the merge's review accepts), the five list fixes (list/unposted, story, states, amounts, patient) and the
  row fix's answer (list/prows), each once its review accepts, merged with a review of every resolution
  (plans/progress/money-gaps/wip/scratch/workflows/merge_batch.js); the confirmed findings of verify_unread.js fixed on that head (step 5); then the measure
  on the private copy with the judge's verdicts (plans/tools/world3/measure.sh, RW_PRIVATE pointing at the judge's gold),
  the four environments, the scans, and the push to main (steps 6 to 9 of plans/progress/money-gaps.md's "Resume here").
  A whole-branch review (branch_review.js) runs beside the four environments.
- Release 2: the takeback group (its sixth round's fix, to review), detection and denials (one open finding each after
  their fourth reviews), round 2's audit groups (unanswered, unposted: four open findings after their re-reviews) and its
  two detection groups (built on release 1's head), and round 3 (the second payer), each once accepted, and the
  critic's five findings of verify_unread; then steps 6 to 9 again.
A group whose review is still open is left out of a release, never shipped with a known finding.

## Where each list fix stands (11 Dec, at the pause, 16:30 UTC)

The judge read's wrong items (162 read; 56 found wrong, 55 after the skeptics: W 16, S 26, A 11, U 2; "The judge read
of 11 Dec" above) were split into 11 task files, built in
five branches made at f6f2d07, with the row fix's answer in a sixth: list/unposted, list/states, list/story,
list/amounts, list/patient and list/prows (worktrees .claude/worktrees/l-*, saved by save_list.sh). The two runs' full
results, with every review's findings: `plans/progress/money-gaps/wip/results/list_fixes_A.json` and
`list_fixes_B.json` (both written before the fold: find a commit by its subject in `list-quality/fold_map.md`) (the judge read's real amounts there are replaced by [amount]), and `prows_fix.json`. Each group's
state is in `plans/progress/money-gaps.md`, "Resume here, 11 Dec", R1; the next steps are its R2.

The task files themselves (each wrong item's verdict, right step and amount, evidence and the judge's rule note) and
the judge's verdicts (`judge/gold.json`, R 107, W 16, S 26, A 11, U 2) are private, in this container only (the
session's scratchpad and `$RW_PRIV/judge`). The reviews' findings describe each open case with invented data, so the
next rounds can go on without them. The owner took them at the pause as a download (remitwatch_private_2026-12-11.tar.gz,
with the word lists, the unredacted results and main's measure outputs; its README says how to restore it): the
measure of release 1 against the judge's verdicts needs it uploaded to the new session.

## Leads, in order

1. The row shows the item's first problem ("Second payer not billed", "Referral denied") even when the work was done and
   what is due is a follow-up, a note to read, or the payer's answer to the work (follow_up_due, note_unread,
   work_answered, touched_answered: about 200 items). The panel says it; the row does not. The likeliest "already
   worked" the practice manager meets. Fix: the row leads with what was done and what is due now.
2. 1,916 open items have no work on file. Work done by phone or in a payer's portal with no A/R note is invisible to
   every rule; the one-click "Already worked or paid?" (remitwatch/mistakes.py) records it and teaches the patterns.
   This copy holds no report at all: the practice manager's verdicts are not reaching the app.
3. Names: see above, after world3.
4. The self-audit's precision is one overall figure with a narrow rule set; the owner's plan (CLAUDE.md) asks for it by
   category, with samples. Each confirmed failure mode becomes one of its reasons.

## Built

- Merged at f6f2d07 (11 Dec, 08:00; 326 tests of the rows, desk, workable, insights, Ask, states and docs pass). Lead 1, on branch p-rows from 0a348cbd (worktree .claude/worktrees/p-rows; its patch is `list-quality/0001-*.patch`, made
  with `git format-patch --zero-commit --full-index 0a348cbd..HEAD`): states.WORK_AGAIN, the kind of work of an item back in
  Work now after its work (Follow up on work done, a kind of its own so that Chase the payer stays the claims never
  answered; Check first) in every list, count, export and row. tests/test_work_again.py and tests/worked_row_check.js;
  break checks done; the second commit answers tests/test_workable and tests/test_hotfix2d, which the first broke. Merged
  at f6f2d07; its patches 0001 to 0003 in list-quality/ are kept for the record: never apply them.
- Names, measured again on world3 (837s read again with main's reader): 2 of 2,444 billers' Work now rows show no patient
  (25 more name a payment by design). Missing names are not the cause; the open question is whether the practice manager's
  site shows names (REMITWATCH_SHOW_PHI) and whether the payer's spelling matches EMA's.

## Waiting on the owner

The items the practice manager found wrong (claim numbers or item ids, and her reason for each): each becomes a test.
