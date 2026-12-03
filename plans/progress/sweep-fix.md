# Sweep fix: work already on file that the rules missed (the sweep of Dec 2, 2026)

Branch wip/sweep-fix, made from 762a7e1 (the live release). Not pushed. The specs are the sweep's six patterns of
already-handled items still on Work now; two of them describe the same pattern (the second payer's claim pending in EMA's
A/R), built once as P3. Commits: 27e2307 (P1), 0d18889 (P2, P3, P4, the rules version), fcd79a5 (P5), ec9e909
(P3: a line moved to another coverage), and this file. The mend after the independent check of Dec 3, 2026 is the last
section below (its own commit).

Every test is in tests/test_sweep_fix.py, invented data, on the server's file store and the compact in-memory image
(`[file]`, `[compact]`: the store fixture of tests/test_scoreboard_year.py). Every case that checks a fix fails on
762a7e1 (the whole file run on a worktree of it, under Tests run; P1, P2, P4 and P5 were also run before their fix was
written, P3's only on the release afterwards); each fix was then broken on purpose (the decision short-circuited) and its
tests failed again, and restored with `git diff --stat` unchanged.

## P1. A corrected-claim action keeps a lost item a follow-up after every window closed

- Root: states._decide, the branch where every piece of known work is dated only by the first report that showed it and
  every window has closed. `_pending_action` returned the same EMA claim action ("Corrected Claim Submission
  Electronic") that was the item's only work, so the work was its own proof that the claim was still at the payer: never
  expired, a follow-up for ever (and `_follow`'s expiry was blocked by the same guard).
- Fix: states.correction_lost, called from that branch. When the only work is EMA's corrected-claim action (or a
  resubmission note) on the first report, the pending action is a corrected claim, every window has closed, and the 837
  feed on file runs from before the item's answer to the last window (states._context's span_837): no 837 of the bill
  to the payer's company after its answer (or the payer answered the newest one, on its own code or on the bill's other
  lines of the date) makes it expired, work_unanswered_expired, closed on the last window. Proof rows: the denial (its
  reasons and remarks, $0 paid), the 837 sends ("none after the answer of ..."), the action and the report that showed
  it, the last window. Not while the payer answered since the action's report, a person set it To do since, or a
  follow-up date set in EMA is still ahead. Appeal, records and reprocessing actions are never decided this way.
- Tests: test_p1_a_* (expired at once after the report and months later, its proof and plain words), test_p1_b_* (a
  resend answered before the denial; a corrected claim under another code that the payer answered), the bring-backs (a
  new answer, a new send, a person's To do), the controls (a corrected claim sent and unanswered stays a follow-up; an
  appeal action; an 837 feed that ends early), test_p1_e (a leap-day service, a year-end window: lost on Dec 31, never a
  day early).

## P2. A decision not to appeal in EMA's billing note was listed in Work now

- Root: states._decide's decided branch put a person's recorded decision back in Work now (decided_no_appeal, work now).
- Fix: states._decided. A decision not to appeal, written from the payer's answer on, with no work in the same note
  (records, a call, a resubmission, a follow-up: read by a person first, as before) and no work, send or To do since, is
  accepted, decided_no_appeal, off Work now, with the denial and the note (its kinds and keyed hash) as proof, the words
  saying when the payer's window closes. A payer's answer since the note is worked (`_follow`: work_answered, or done when
  it paid); a person's Reopen (To do) after it is their newer decision. Counted every week with the staff's decisions:
  settled.staff_sql/staff_figure (DECIDED_RULES while accepted; the Write-off policy page and the self-check's weekly
  row), by payer and reason, with what is still recoverable. The drawer offers Reopen (story.ACCEPT_REOPENS).
- Kept as before on purpose: a note that records a write-off. The note reader's rule of Dec 2 (docs/OPERATIONS.md, and
  tests/test_note_reader.py's "a note read as a write-off is not a write-off") is that only EMA's posting of a write-off is
  one; a posted write-off is already accepted by guard A's staff write-off rule. The spec listed write_off with no_appeal.
- Found while building it: story._state_of, when the stored state differs from the newest data's, kept the stored
  (empty) appeal block, so a decision read since the last analysis would have let a bulk appeal through until the next
  analysis. The newest data's block now stands when the stored row has none (tests/test_medicare_window_r2_stored.py and
  r2v_stored's bulk-check tests failed on it, and pass).
- Existing tests whose precondition was the old Work now for a recorded decision now expect accepted (the owner's goal):
  test_medicare_window_r2_stored, test_medicare_window_r2v_stored (v1a, v2), test_skin_subs (the decision row). Their
  main checks (never on the bulk list, no appeal offered, never the skin policy's) are unchanged.
- Tests: test_p2_a_* (accepted, proof, plain words, Reopen, the staff figure and the weekly row; past every window still
  the person's, never a loss), test_p2_b (a payer's answer after it), test_p2_c (a person's To do), the controls (a note
  that records work too; a write-off only a note records; a decision dated before the payer's answer).

## P3. The second payer's claim pending in EMA's A/R (built once for the two specs)

- Root: detect's SNB pass and the states never read ema_ar's coverage: a line EMA moved to the second payer's claim
  (Secondary coverage, Payment Pending) stayed 'never billed' on Work now.
- Fix: settled.second_pending_in_ema, called from states._decide for a SECONDARY_NOT_BILLED item with no other work
  (only notes or follow-up dates). The A/R row of the item's line on the Secondary coverage, the insurance's, under
  another submission of the bill than the first payer's claim (the spec's mitigation: never the first payer's claim
  showing the next bucket), naming the item's second payer, of an A/R on or after the first payer's answer, Payment
  Pending with a balance, and nothing from the second payer since: waiting, second_pending_in_ema, from the first A/R
  that showed the claim for the second payer's answer time (states.response_days 'secondary'; a later follow-up date a
  person set in EMA wins); then work now, follow_up_due ("ask <second payer> about its claim", the story's call step). A
  newer A/R that shows the claim rejected, denied or invalid after it was pending: work now, second_rejected_in_ema
  (correct it and send it again). The claim gone from the newest A/R with nothing paid: follow_up_due at once; moved back
  to another coverage: the usual states, 'never billed'. A billing note on the line is named, to be read when it comes
  back. Facts added: _ar loads each row's balance, payer group and its history's first status; _ar_gone the bill's A/R
  lines the newest A/R no longer lists.
- Tests: test_p3_a_* (waits, its follow-up day, the call step, the second payer's payment closes it; a duplicate row
  counts once), test_p3_b (rejected after pending; the newest A/R wins), test_p3_c (left the A/R), test_p3_c2 (moved back to
  the primary: never billed), test_p3_d (six controls: Primary coverage, Rejected from the start, the first payer's own
  claim, a $0 balance, an A/R older than the answer, another payer named), test_p3_e (a billing note), test_p3_f (a
  year-end A/R).

## P4. The second payer billed before the first payer's payment date, or with its answer in the COB loop (C06's gap)

- Root: settled.secondary_sends dropped every send dated before the item's payment date (its newest processing's), and
  _s837 did not load the claim's COB loop.
- Fix: a send to another company, carrying the service, not a void, dated no earlier than 3 days before the first payer
  company's first answer of the service (an ERA is posted before the payment date it carries; a reprocessing moves the
  item's own date past the send), or naming the first payer's company in its COB loop with what it paid ($0 included):
  the second payer's bill, work on the item (before_answer). It waits on the second payer's own answers only (`_follow`
  now treats the second payer's bill as K7 treats a bill to another payer: the first payer's own answer, dated after a
  send made from its ERA, is no answer to it) and its own answer time where the 837s measure none. A first-payer
  processing after the send that changed the patient's share by more than $1: work now, second_needs_new_answer, "send
  <second payer> the new answer" (the story's bill_secondary step says so).
- Not as the spec named it: the waiting and due states keep the rules the 57 sends C06 already accepted show
  (work_waiting, then follow_up_due), as tests/test_guard_a_settled.py's C06 test holds, rather than a new second_billed.
- Tests: test_p4_a_* (a day before the payment date, with its COB; 3 days without a COB counts, 4 do not), test_p4_b (a COB
  loop of any date, $0 paid, two sends one day; another company named is not), test_p4_c (the share changed after the
  send; unchanged, the bill stands and its follow-up is due), test_p4_d (a leap-day and a year-end payment date).

## P5. A whole-claim denial whose code a paid corrected claim replaced

- Root: settled.recoded_on_837 began with the item's procedure_code and returned at once for a whole-claim denial, whose
  codes are in its evidence only.
- Fix: each unpaid service (evidence 'unpaid', the item's date as fallback) is checked with the same tests (_recode_of);
  done, recoded, only when every one passes, with the 837 and the payment per service as proof. A partial recode leaves
  the rest to work: whatever state decides it names the recoded services (states' noted words and rows), and the run
  sizes it without their money (res recoded_part, detect._set_states, the claim's own rate from evidence rate_expected).
  A reversal of the replacement's payment, or a later send that bills the old code again, brings it back (line items
  too).
- Tests: test_p5_a (done, recoded, both proof rows), test_p5_b (partial: listed, named, $110 off), test_p5_c (a reversal,
  the old code billed again), test_p5_d (a code of another family; a send the day of the first answer), test_p5_e (a
  leap-day service).

## The rules version

settled.py and stakes.py hold rules the states decide by but were not in detect.RULE_FILES, so a change to them alone
would not have re-analysed the archive after a deploy. Both are in it now (test_a_change_to_the_states_own_rule_files_*).
This release's version changes anyway (states.py, story.py, detect.py changed).

## Tests run

- tests/test_sweep_fix.py: 77 tests (38 cases on both store kinds and the rules-version check). On the live release
  (762a7e1, the test file copied into a worktree of it) 47 fail and 30 pass: every case that checks a fix fails there, the
  rules-version check too, and every one that passes is a control that holds on both (P3's moved-back case among them: it
  guards the refinement, and failed when the refinement was broken). Each fix was broken on purpose and its cases failed again
  (P1: 10, P2: 8, P3: 10 and the refinement's 2, P4: 10, P5: 8, the rules version: 1), then restored (`git diff --stat`
  unchanged).
- The existing test files that cover what changed, the same 63 files (3,362 tests) in each environment, one at a time
  (the states and the guards, the story and the bulk send's check, the notes, the Medicare window, the skin policy, the
  second payer, the 837s, the windows and expiry, Results and the scoreboard, the self-check, the policy pages, routes,
  both hosts (cloud, runlog), docs, style, the rules version, the trace, the decision log, the listed-by-mistake reports):
  - Python 3.12, SQLite 3.45: 3,361 passed, 1 skipped.
  - Python 3.11.1, SQLite 3.40.0: 3,164 passed, 35 skipped; 60 failed and 86 errors, every one `Connection.serialize` or
    `deserialize` (the store image this build lacks). The same 146 fail on the live release in the same environment, and
    none fails on the branch that passes there.
  - Python 3.13, SQLite 3.53, the newest libraries: 3,361 passed, 1 skipped (Python 3.13.18, SQLite 3.53.1, FastAPI 0.165, Starlette 1.10).
  - An earlier run of 59 story and next-step files (3,000 tests) with P2 and the story change passed on Python 3.12; a full
    run on Python 3.12 was stopped at 23% (1,725 passed, 2 skipped, 1 expected failure, none failed) when the shared machine
    slowed it to hours.
- The two node checks (static/policy.js changed): calc_model_check 79 of 79, lab_review_check 143 of 143.
- Existing tests changed, each only where its precondition was the old Work now for a decision recorded in EMA (now
  accepted): tests/test_medicare_window_r2_stored.py, tests/test_medicare_window_r2v_stored.py (two),
  tests/test_skin_subs.py (one parameter). Their own checks are unchanged.

## Measured on the private copy (world3, two server cycles, aggregates only; the copy deleted after)

`bash scratchpad/w3tools/measure.sh <tree> world3.sqlite world3_ema_ledger.sqlite m_sweep1`: two server cycles with the
owner's 77600 rule between them, both clean (no EMA step errors; detection 307 s, peak 1.4 GB), then the gold check.

- Gold line: WRONG gone 632, RIGHT kept 266, UNSURE listed 59, UNSURE gone 27, WRONG still listed 91, RIGHT left 68,
  AMOUNT_OFF still off 23, now right 21, left 13. RIGHT left is 68, the live release's 68: no item judged right leaves.
- WRONG still listed is 91 against 86 in the release's own measurement (m_jlmf): the 5 more are cluster C, lines charged
  $5 or less, listed by the release's no-dollar-floor decision of Dec 2 (2df20f2). The release's own code (762a7e1) lists
  them the same way on the same data (checked on the measured copy); that measurement predates the decision. The same holds
  for the 13 items ($0) that joined the list against it. Nothing here comes from this branch.
- The billers' Work now (the owner's work left out): 2,735 items, $297,653.60 short (the release's measurement: 2,757).

What each pattern moved, of the items the release's measured store lists (counts and dollars only):

| Pattern | Left Work now | Still listed, the step corrected |
| --- | --- | --- |
| P1 corrected-claim action, lost | 3 items, $204.11 (expired) | |
| P2 decision not to appeal | 1 item, $55.50 (accepted) | |
| P3 the second payer's claim pending in EMA | 28 items, $904.98 (waiting) | |
| P4 the second payer's 837 | 2 items, $57.78 (waiting) | 7 items, $121.98: 6 follow-ups with the second payer, 1 send it the new answer |
| P5 whole-claim recode | 1 item, $79.22 (done) | |
| All | 35 items, $1,301.59 | 7 items, $121.98 |

Of the specs' own counts: P1 moved 3 of its 4 (the fourth also has an appeal on file, which waits for its answer: the
spec's own exclusion); P2 1 of 1; P3 30 of its 34 (28 by P3, 2 that have the second payer's 837 too by P4's path; the other
4 show the Secondary row on the first payer's own claim id, left 'never billed' by the spec's mitigation); P4 9 of its 10
(the tenth has neither a COB loop nor a send within 3 days of the first answer); P5 1 of its 2 (the other's corrected
claim carries no code of the denied code's family, so it is no recode by the rule). The copy was deleted after the
counts (only the aggregate outputs are kept).

## Left

- P2, a write-off a note records: kept for a person to read (see P2). If the owner wants a note's write-off to count as a
  person's decision as well, it is one line in states._decided; the note reader's rule of Dec 2 says otherwise today.
- P3, the 4 Secondary rows on the first payer's own claim id: EMA shows the next bucket on the same claim, which the spec
  warned may be a claim that never left. A biller can say whether those were billed; nothing changed for them.
- P4 and P3 keep the existing rule names for the waiting and the follow-up (work_waiting, follow_up_due) where the second
  payer's 837 is the work, and second_pending_in_ema for EMA's claim, rather than the specs' second_billed and
  second_billed_in_ema: one rule per kind of evidence, as the 57 sends C06 already handled are named.
- The full suite in the three environments was not run to the end on this shared machine; the covering files were.

## The mend after the independent check (Dec 3, 2026)

An independent check of this branch found two blocking problems and three minor ones. All five were real. Each has tests
that fail for the reason found: the final tests/test_sweep_fix.py (132 tests) run on b8e7c73, the branch before the
mend, in a temporary worktree: 49 of the 55 new cases fail there, the 6 controls and the 77 earlier tests pass. Then the
fix, and a break check for each part.

1. P2 accepted notes that still have work to do (blocking).
   - Root: both note readers dropped "appeal" and "resubmitted" whenever words of a decision matched
     (states.classify_note, note_reader.facts), so `_decided` could never see a resubmission or a planned appeal beside
     them: "no appeal rights, resubmit corrected claim", "not appealable, resubmitted corrected claim", "not yet appealed,
     will appeal" and "did not appeal yet" were all accepted for good. And `_decided` did not ask what read the note: on a
     host with the AI reader, the AI's "decided not to appeal" alone took an item off the list.
   - Fix, the keyword reader: the other kinds are read on the note with the decision's words taken out (the words "no
     appeal" are no appeal; a resubmission written beside them is one), and a mark, `decision_only`
     (states.NOTE_DECISION_ONLY), goes beside `no_appeal` only for a person's choice not to appeal and nothing else
     (`_chooses`: "decided not to", "will not", "won't", "do not", "don't", "not to", "not going to", "not worth", or "no
     appeal" before a stop, "per" or the note's end; never "no appeal rights", "not appealable", "not appealed", "did not
     appeal" or "no appeal filed"; and no "yet", "until", "for now", "unless", "if", "pending" or "waiting" anywhere in the
     note). `no_appeal` itself is written as before, so every other rule reads the same.
   - Fix, the decision: `_decided` accepts only on that mark (the note's kinds exactly `no_appeal` and the mark), with
     nothing else on file from the note's day on that speaks of work (another note, a claim action, a follow-up date set in
     EMA, a send) and no EMA claim action showing work at the payer. Everything else stays work now, decided_no_appeal, as
     on 762a7e1.
   - Fix, the AI: note_reader.facts keeps every kind the AI reads (`kinds_of`); `fill_stage` works each kept reading's
     kinds out again from its facts (readings kept before the mend had dropped the work) and keeps the keywords' mark on a
     row only where the AI read that decision and nothing else. The AI can take the mark away, never give it: no state is
     decided by the AI.
   - A reading stored before the mend carries no mark: a person reads it first, until the next A/R reads the note again.
     The mark is never shown as what a note records (story._rows_ar, note_reader.describe).
   - Tests: test_p2_g (six notes on both store kinds; what the keyword reader stores), test_p2_h (the AI's facts keep the
     work; a kept reading read again from its facts, a malformed one keeping its kind; a decision only the AI read stays on
     Work now; the AI can only take a decision away, three readings; a reading stored before the mend).
2. P1 called a corrected claim sent before the answer's payment date lost (blocking).
   - Root: `correction_lost` counted only sends after the item's payment date, though the ERA comes a day or three before
     it (settled.SEND_LEAD_DAYS).
   - Fix: "after its answer" is after the claim the answer answered: a send after the day the payer received that claim
     (the 835's received date), or, with no received date, from SEND_LEAD_DAYS before the payment date on. An answer of
     such a send is one of a claim the payer received on or after it, whenever it came (a duplicate rejection can come
     before the item's own answer); with no received date, only one dated after the item's own answer too. So the item's
     own answer is never taken for the corrected claim's, nor is the first claim answered again (that also stops a false
     "the payer answered the corrected claim").
   - Tests: test_p1_f (sends on days 25, 26, 27 and 29 against the answer of day 29 to a claim received on day 24: all
     follow-ups; with no received date, days 26 and 29 follow up and day 25 is lost; the first claim answered again after a
     corrected claim under another code), and the resend answered before the denial (below).
   - Found by the mend's own measurement: the first version of this fix kept one of the sweep's three lost items on Work
     now. Its resend went after the payer had received the claim it denied, and was answered (a duplicate rejection) before
     that denial; the first version counted only answers after the denial. A test holds it (invented data, the same order
     of days): test_p1_b_a_resend_the_payer_rejected_before_answering_an_earlier_claim_is_answered, lost, the resend's
     answer as proof.
3. P1 read the whole 837 feed's span, not the bill's (minor).
   - Fix: "none went" needs the bill's own claim to the payer among the 837s on file. Test: test_p1_g.
4. A decision not to appeal counted twice, and filed as the owner's policy (minor).
   - Fix: selfcheck.given_up leaves out what settled.staff_figure counts (the same items: staff_sql, not dismissed, lost
     or resolved). results._closure closes an accepted decision of a person in EMA (results.STAFF_DECISION_RULES: a
     write-off a person posted, a charge removed, a decision not to appeal) as "A person's decision in EMA (a write-off, or
     no appeal)", and the work section's "Accepted by the owner's policy or a hide rule" leaves them out.
   - Guard A's staff write-offs had the same two faults since guard A (on 762a7e1 too), and are mended with them: on the
     measured copy 38 staff write-offs ($15,167.05 written off at posting) were counted both as given up without a decision
     and with the staff's decisions, and 467 accepted staff write-offs were closed as the owner's policy.
   - Test: test_p2_i (counted once; closed as a person's decision; the skin policy and a hide rule stay the owner's; the two
     lists of rules held equal).
5. The second payer's work states never expired (minor).
   - Fix: states._past_every_window, the one reading of "every window has closed" (the item's last window and legal
     limit, and the second payer's own limit for the claim, the later; never while EMA's claim action shows work at the
     payer), which `_follow` now uses too. second_needs_new_answer and settled.second_pending_in_ema's work-now states (the
     follow-up, the rejected claim, the claim that left the A/R) are lost to the deadline once it has passed:
     work_unanswered_expired, closed on that day, the window as a proof row, words that lead with what can no longer be done
     ("Too late to send UMR its claim again: the last window closed on ..."). The wait itself is never cut short.
   - Tests: test_p4_e, test_p3_g (2028 and 2030 or 2031: lost; the closing day itself: still work now; the story's words
     plain, nothing left to do).

Existing test changed: tests/test_skin_subs.py's decision case. The reader's new value (`no_appeal,decision_only`) is
accepted, a reading without the mark stays on Work now (both are cases now), and the note to read is unchanged.

Break checks (each part broken on purpose, its tests run, the file restored; the `git diff` hash unchanged after all 15):
`_decided` back to the sweep's check (10 fail), the reader reading the whole note (1), every decision marked (7), the AI's
facts dropping the work (3), the mark kept whatever the AI read (4), only sends after the payment date (14), an answer of
the send counted only after the item's own answer (4), every answer after the send counted (10), no need for the bill's
own 837 (2), counted twice (2), closed as the owner's policy (2), the owner's policy list (2), the new answer never expiring
(2), the claim in EMA never expiring (6).

### Tests run (the mend)

TESTS_RUN

### Measured on the private copy (the mend; world3, two server cycles, aggregates only; the copy deleted after)

The same measurement as above, on the mend's final code: both cycles clean (detection 225 s and 220 s, peak 1.4 GB).

- Gold line unchanged: WRONG gone 632, RIGHT kept 266, UNSURE listed 59, UNSURE gone 27, WRONG still listed 91, RIGHT left
  68, AMOUNT_OFF still off 23, now right 21, left 13. No gold item changed its verdict.
- The billers' Work now: 2,736 items, $297,709.10 short; the sweep's own measurement had 2,735, $297,653.60. The one item
  more is P2's decision note ($55.50): it was read before the mend, so it carries no mark and a person reads it first
  until the next A/R reads the note again. Nothing else moved.
- P1: the same 3 items lost, $204.11 (two with "none after the answer", one now with the resend's own answer as proof).
- P3 and P4: 29 items waiting on the second payer's claim in EMA ($911.22) and 1 "send the second payer the new answer"
  ($17.43); none is past every window today, so none expired.
- Given up without a decision: 1,751 items, $165,669.15; with the staff's decisions: 488 items, $65,875.84. The 38 staff
  write-offs counted in both before ($15,167.05) are now counted once, with the staff.

### Left (the mend)

- The one decision note on file today (read before the mend) is back on Work now until the next A/R. The next A/R reads it
  with the new reader: if its words are a choice not to appeal and nothing else, it leaves Work now again.
- On a host where the AI reads the notes, a decision leaves Work now only when the keywords read it alone and the AI read
  the same; one the keywords cannot read ("not appealing per the office", "no appeal needed") stays for a person. That is on
  purpose: a person's decision is never guessed.
- Guard A's staff write-offs now count once and close as a person's decision (item 4): the weekly figure of money given up
  without a decision drops by those 38 items from the next run on.
