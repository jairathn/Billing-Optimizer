# Work in progress, final checkpoint of the pause, 11 Dec 2026, 16:30 UTC: every agent stopped, every worktree saved

**Read first (11 Dec, at the pause).** The paragraphs just below are the history of these saves, from 10 Dec on; the
newest checkpoint line (the last one before "What each folder holds") gives the counts each worktree must show when
apply.sh makes it again. "What each folder holds" describes the folders as they were on 10 Dec: they now hold many
more patches (the counts), and holdings, the takeback state (g-states), write-offs and short payments are merged on the
work branch (eaaa616, 104a1a1, 6e86766), so apply.sh's worktrees of those four groups are only a record. The state of
every group and the next steps: plans/progress/money-gaps.md, "Resume here, 11 Dec". The list fixes and the step-5
fixes are saved beside plans/progress/list-quality/save_list.sh.

Thirteen builders worked on the fixes marked next in the catalog, one group each, in their own worktrees made at the
branch head 0a348cbd; ten of them left work. A usage limit stopped them all at about 06:00 UTC on 10 Dec; four runs
restarted them at 06:44 (the session's own scripts, not kept: `../workflows/round1a.js` to `round3.js` are their
general versions, which tell each builder that earlier builders' work is in its worktree), and a second usage limit
stopped them again at about 08:05. The owner asked not to restart them yet. Their work is kept here as patches. None
of it is on the branch and none of it has had its independent review.

This checkpoint replaces the one of 06:50 (`save.sh` makes the next one). Each folder is one worktree with work (ten of
the thirteen; g-states, g2-unposted_detect and g2-unanswered_detect have none, and apply.sh makes them clean):
`NNNN-*.patch` are its commits (from `git format-patch 0a348cbd`), in order, each with its tests (invented data, on the
file store, the compact store and the image) and its commit message; `uncommitted.diff` is what its builder had written
and not yet committed when it stopped (tests and code of the item in hand, not run in full). New scratch files
(`tests/test_scratch_*`, `*.keep`) were left out; a change to a tracked file of that name is kept. At 18:40 the hardened
`save.sh` saved the same work again: the same patches, now with zero commit ids and full blob ids, so a later save of
unchanged work gives the same files in any clone (`.gitignore` keeps save.sh's working folders out of git).

Checkpoint of 11 Dec, 01:10 (the next session's, on the owner's go-ahead of 10 Dec): the builders were restarted one
script at a time, round 1a first (a container restart at about 00:20 stopped it; it was resumed from its cache, every
finished agent's work already committed). By 01:10 it had added to g-takebacks 0009 to 0013 (tests for takebacks-5 and
TB9; TB15 with TB10, a second payer's share owed nothing and a takeback answered again with a denial are the denial's;
the review's fix, a takeback takes its own payer's payment), committed holdings-2 and the review's fix in g-holdings
(0003, 0004) and the takeback state with the review's fix in g-states (0001, 0002); its last review (of g-states) was
running. No worktree held work in hand from round 1a. Round 1a finished at 01:45 (its result: `results/round1a.json`):
holdings accepted after the second review; takebacks-2 and TB14 (g-takebacks) and takebacks-4 (g-states) still open after
it. A follow-up run (round1a_fix.js, the session's own, built from round1a.js's prompts) answers them, then a third review:
by 02:15 g-states had 0003 and 0004 (a recoupment on a later 835 counts against the repayment; the takeback's 835 dates
across a year end) and g-takebacks work in hand. The follow-up finished at 03:25 (`results/round1a_fix.json`): takebacks-4
accepted (g-states, 4 commits); g-takebacks at 15 commits, its third review still asking for two fixes (TB14: a repayment
of a reprocessed service left under the takeback's code; takebacks-2: a reversal under another id and name of the payer's
company naming the payment's claim number, which detection pairs). The reviewer left a tested sketch of both in the
session's scratchpad; a fourth round (fix, then review) runs after round 1b. Round 1b started at 03:28.
Merged on the branch by 04:00 (step 4): g-holdings and g-states (no conflict between them or with the branch), with their
docs in OPERATIONS.md and NEW_RULES_WORDS["4"]; the merged head passed the audit, state, takeback, cloud and docs tests
(6,432 passed, 1 skipped: the private-word scan). The other groups merge once their reviews close. Counts at 04:30:
g-writeoffs 6 and 2, g-short_payments 1 and 2, g-takebacks 15 and 0, g-holdings 4 and 0, g-states 4 and 0, g-detection
7 and 0, g-denials 10 and 0, g2-unanswered 10 and 0, g2-unposted 4 and 2, g2-unposted_detect and g2-unanswered_detect 0
and 0, g3-second_audit 6 and 2, g3-second_detect 5 and 2 (commits, then files in hand).
At 05:40 round 1b's four builders were done (g-writeoffs 12 and 0, g-short_payments 5 and 0, g-detection 7 and 0,
g-denials 10 and 0) and its reviews under way.
At 06:45: g-denials 11 and 0 (its answer to the review), g-writeoffs 12 and 2 (its answer in hand), the others as before. `save.sh` now writes `uncommitted.diff` with full blob ids too,
so it is the same file in any clone.
At 07:50: g-writeoffs 14 and 0 (its answer to the review committed), g-detection 8 and 0, g-short_payments 5 and 2 (their answers to the reviews in hand), the others as before.
At 08:55: g-short_payments 8 and 0, g-detection 9 and 0 (their answers to the reviews committed; their re-reviews running), the others as before. The list fixes (plans/progress/list-quality/, save_list.sh) are saved beside them: l-unposted 2 and 5, l-story 3 and 4, l-states 7 and 0, l-patient 3 and 0.
Round 1b finished at 09:05 (`results/round1b.json`): short payments accepted; write-offs accepted once its series was squashed as the second reviewer asked (a test had named a real payer plan, removed by a later commit: the lead applied the reviewer's squashed series of 13 commits, the same tree, so no saved patch holds the name); detection: TB2's two commits, which net to nothing, dropped by the lead (the branch replayed without them, the same tree), and two verdicts open (a rate review a person worked, a supplement read as another payer); denials: TB12 and DN9 open. At 09:25 round1b_fix.js (the session's own, from round1b.js's prompts) answers those with a third review; round1a_fix2.js answers takebacks' third review with a fourth and reviews the row fix; round 2's two audit groups (unanswered, unposted) build. Round 2's two detection groups wait for the list fixes, which change C4, K8 and G8 too.
At 10:05: g-takebacks 16 and 2 (its fourth round), g-detection 8 and 2, g-denials 11 and 2 (their third round), g2-unanswered 12 and 0, g2-unposted 5 and 2 (round 2, audit groups), the others as before; the list fixes l-unposted 5 and 5, l-story 7 and 0, l-states 14 and 3, l-amounts 5 and 5, l-patient 5 and 7. A merger works in the merge worktree on write-offs and short payments (merge-groups, the session's own), with a review of every resolution; the checkpoints leave that worktree alone until it is done.

At 11:20: g-takebacks 20 and 0 (its fourth round committed, its review running), g-detection 9 and 0, g-denials 13 and 0 (their third round committed; denials' third review running), g2-unanswered 14 and 0, g2-unposted 9 and 0 (round 2's audit groups built, their reviews running), the others as before; the list fixes l-unposted 9 and 0, l-story 7 and 8, l-states 21 and 1, l-amounts 8 and 0, l-patient 10 and 0 (all but the last builder done, their reviews starting). The review of the row fix (round1a_fix2) asks for a fix to states.WORK_AGAIN; it is answered with the list fixes' merge. The merger still works on write-offs and short payments.

At 12:25: g-takebacks 22 and 0 (its fifth round, answering the fourth review's two open verdicts on takebacks-2, running; TB14 accepted), g-detection 9 and 0 and g-denials 13 and 0 (their third reviews running), g2-unanswered 20 and 0 and g2-unposted 9 and 0 (answering their reviews), g3-second_audit 9 and 0 and g3-second_detect 6 and 2 (round 3, restarted at 11:25 with a note on the list fixes that touch the second payer's rule), the others as before; the list fixes l-unposted 11 and 5, l-story 10 and 4, l-states 23 and 0, l-amounts 13 and 0, l-patient 10 and 0, l-prows 3 and 6 (the answer to the row fix's review). The merger merged write-offs and short payments on merge/money-gaps (fee1cba, 5342a24, docs dafa564); its review is running. verify_unread.js (the earlier review's findings on short payments and denials and write-offs) is running.

At 13:30: g-takebacks 24 and 0 (its fifth review running), g-detection 9 and 3 and g-denials 14 and 2 (their fourth round, applying the third reviews' tested fixes), g2-unanswered 20 and 0 (its re-review running), g2-unposted 13 and 0 (answering its review), g3-second_audit 10 and 0 (part A in review), g3-second_detect 10 and 0, the others as before; the list fixes l-unposted 18 and 0, l-story 11 and 0, l-states 30 and 7, l-amounts 13 and 0, l-patient 10 and 0, l-prows 11 and 0. verify_unread.js confirmed all four of the earlier review's serious findings (short_payments-1 and denials_writeoffs-1 high, short_payments-2 and denials_writeoffs-2 medium), each with a failing test and a drafted fix in the session's scratchpad; they are fixed on the merged head for release 1 (step 5). Two list-fix reviews found that builders had copied a few of the judge read's real amounts and code combinations into tests, replaced in later commits: each list branch is folded into clean commits before it is merged, and the saved list patches are made again from them.

verify_unread.js finished at 13:45 (`results/verify_unread.json`): the four serious findings confirmed (step 5 fixes them on release 1's head: scratchpad wf/step5.js, two streams, short payments and denials and write-offs, each reviewed). Its critic found four more medium cases and one low, not verified: critic-1 (the G2211 rule leaves out only two cases where detection lists a G2211 denial only on an information reason at a payer that usually pays it), critic-2 (SHORT_PAY_SQL reads a payment the payer later reversed; a re-adjudication onto the patient's share is not seen as made up), critic-3 (b0a0812's second lesion exception is reached only in the wrong cases), critic-4 (_second_denials files a second payer's denial as the first payer's turn, so _one_per_kind drops one payer's dollars), critic-5 (ARCHITECTURE.md lists audit versions 2 and 3 only). Most of them were already so on main; they are the weekly audit's figure, not the billers' lists, and go to release 2 (verify, then fix).

At 14:55 (the owner asked at 14:20 to pause at a good stopping point: the agents in flight finish their step, nothing new starts): g-takebacks 26 and 2 (its sixth round's fix in hand), g-detection 10 and 0, g-denials 15 and 0 (their fourth reviews running), g2-unanswered 20 and 0, g2-unposted 13 and 0 (its re-review running), g3-second_audit 11 and 0, g3-second_detect 10 and 0 (round 3: part A answering its review, the detection part in review), the others as before; the list fixes l-unposted 20 and 3, l-story 17 and 2, l-states 35 and 2, l-amounts 13 and 0, l-patient 15 and 3, l-prows 11 and 0 (stopped after its review: one medium open); the step-5 fixes s5-sp 0 and 4, s5-dw 3 and 0 (their fixes in hand). merge-groups' second review is running.

At 16:30 (the pause; every agent stopped, every worktree saved; the counts apply.sh and save_list.sh's recipe must give,
commits then files in hand): g-writeoffs 13 and 0, g-short_payments 8 and 0, g-takebacks 27 and 0, g-holdings 4 and 0,
g-states 4 and 0, g-detection 10 and 0, g-denials 15 and 0, g2-unanswered 20 and 0, g2-unposted 13 and 0,
g2-unposted_detect 0 and 0, g2-unanswered_detect 0 and 0, g3-second_audit 11 and 0, g3-second_detect 10 and 0; the
list fixes (folded, list-quality/fold_map.md) l-unposted 7 and 0, l-states 20 and 0, l-story 20 and 0, l-amounts 4 and 0,
l-patient 3 and 0, l-prows 11 and 0; the step-5 fixes s5-sp 2 and 0, s5-dw 3 and 3 (its 3 files: an answer to its review
cut off at the stop, a start only). Holdings, g-states, write-offs and short payments are merged on the work branch.

## What each folder holds

Round 1 (the audit's rules, the review's findings, detection):
- `g-writeoffs/`: 0001 an accepted payer-policy pattern holds its write-offs and denials (AW6a, DN8's left part),
  0002 a write-off pattern names the line's first modifier (AW6c), 0003 the payer that denied dates and sizes an
  automatic write-off (AW9b), 0004 a Medicaid second payer's denial counts only up to Medicaid's rate (AW8 (ii)). Its
  second builder had just started when the limit came. Not done: AW9a, AW2, AW10's void with the charge kept.
- `g-short_payments/`: 0001 short payments read the place of service (SP3). `uncommitted.diff`: SP8 (a later procedure
  judged against the payer's learned multiple-procedure share), code and tests written. Not done: SP6.
- `g-takebacks/`: 0001 TB9 (paid again under another code or bill), 0002 TB14 (one service filed under two codes),
  0003 the review's takebacks-6 (no filing indicator or payer name never stops the audit), 0004 TB9 (a line with no
  code), 0005 takebacks-1 (a repaid takeback is worth every unit it paid; a repayment taken back again is none),
  0006 takebacks-2 (a takeback of a payment no 835 on file carries is counted), 0007 takebacks-3 (a supplement's answer
  after a takeback is never the service's price), 0008 takebacks-5 (paid again on paper settles only at the bar its item
  closes on). Not done: TB15, TB10.
- `g-holdings/`: 0001 holdings-1 (a whole claim's denial holds only the services it lists), 0002 a whole claim's denial
  holds a takeback from the payment it took. `uncommitted.diff`: holdings-2 (when a person's decision on an older item
  still holds a line), code and tests written. Not done: holdings-3.
- `g-states` (the review's takebacks-4, states.py): nothing yet; its builder had just started.
- `g-detection/`: 0001 a later payment closes a denial only when it settles it (DN2, AW7b), 0002 a payment taken back
  answers nothing, the $0 answer after it is listed (TB7), 0003 and 0004 TB2 (a company's reversal under its other ids;
  0004 undoes 0003's pairing: the claim number decides), 0005 a changed code paid nothing beside a restated line is read
  as its own denial (DN13). Not done: DN7.
- `g-denials/`: 0001 DN9 with TB12 (a voided claim's denial or takeback counted apart), 0002 DN10 (a claim's reason
  never denies a line on the patient's share), 0003 DN4 (paid on another bill of the same patient), 0004 DN5 (billed
  again under the corrected code or date and paid), 0005 to 0007 DN3 (a repeated denial dated from the payer's first
  decision; two of them change states.py: a denial denied again as a whole claim after a resend stays in Work now
  under that answer's window).

Round 2 (never answered, never posted):
- `g2-unanswered/`: NA2 (0001, 0006, 0007: dated as detection dates its item; a service any of whose EMA claims has no
  status reached the payer; a bill that went out is on time by its first send), NA3 (0002: waits by detection's clock),
  NA5 (0003, 0010: a claim item lists the EMA claim it names, and holds the lines of its bill it does not name), NA6
  (0004, 0008: a copy of a service its payer answered is counted apart), NA10 (0005: an 835 line dated by its service
  period), NA1c (0009: a G2211 beside a visit billed with modifier 25 is no money never answered).
- `g2-unposted/`: 0001 NP7 (a check is one payer's when the audit judges it whole), 0002 NP12 (a large check posted a
  visit short keeps that money to post), 0003 NP-L (only an item that asks for the posting lists money to post),
  0004 NP8 (3) (a remittance that moved no money funds nothing unless a recovery took it). `uncommitted.diff`: NP8 (4)
  (a takeback named by the payer's claim number takes the payment back), code and tests written. Not done: NP6b, NP11.
- `g2-unposted_detect`, `g2-unanswered_detect`: nothing yet; their builders had just started.

Round 3 (the second payer):
- `g3-second_audit/`: 0001 SB14 (what the spending account left), 0002 SB6 (what the patient paid comes off the
  share), 0003 SB15 (the patient named as the second payer), 0004 SB16 with other findings 4 and 12 (one Medicaid test,
  the owner's aliases included; it also changes detection), 0005 SB7 with other finding 3 (the first payer matched as
  detection matches it), 0006 SB1 and OB1 (the second payer's last day as detection dates it). `uncommitted.diff`:
  SB17 with OB7, in hand. Not started: the second part of the group (SB5/OB3, SB11/OB4/SB20, SB19, SB8, SB2/OB2, SB21).
- `g3-second_detect/`: 0001 NEW1 (a second payer's own claim never closed by the first payer's payment, states.py),
  0002 SB10, 0003 SB12 with OB4, 0004 SB9 with OB6, 0005 the item's title names its own code. `uncommitted.diff`: SB13,
  in hand. Not done: SB3, other finding 7's counters, SB18's clear part.

## Applying them

1. From the branch's checkout: `bash plans/progress/money-gaps/wip/apply.sh <folder for the worktrees>`. It makes one
   worktree per folder at 0a348cbd, on a branch named like the folder (`g-writeoffs`...), applies the folder's patches
   with `git am -3` and its `uncommitted.diff` with `git apply`, left uncommitted, and prints each one's count of commits
   and changed files (the progress file's step 2 gives the counts to expect). It leaves alone a worktree or branch that
   already exists, unchecked; if a patch does not apply, it removes that worktree and its branch and stops. Checked on
   10 Dec in a fresh clone, again at 18:40: the commits' trees and the files in hand came out the same as the agents'.
2. By hand instead: `git worktree add -b <folder> <path> 0a348cbd`, then in it `git am -3 <folder>/*.patch` and
   `git apply <folder>/uncommitted.diff`.
3. Only on the owner's word (the progress file's "Resume here", step 0), continue them with `../workflows/round1a.js`,
   `round1b.js`, `round2.js` and `round3.js`, one at a time (S, REPO, WT, CO_AUTHOR and SESSION_LINK edited at their
   top; WT is the folder of step 1): each builder checks the earlier builders' commits as a reviewer would, finishes its
   group's items (`../workflows/build_groups.json` and the round 2 and 3 lists in the catalog), then a skeptic reviews
   the group on the branch head, the builder answers, and a second review follows. Save each script's return value in
   `results/`, and the worktrees with `save.sh` at least every hour; then bring this README (its title's checkpoint
   time, what each folder holds) and the progress file's step 2 counts up to date from what save.sh prints.
4. Merge the accepted commits on the branch in this order: writeoffs, short_payments, takebacks, holdings, states,
   detection, denials, then round 2, then round 3. First `bash plans/progress/money-gaps/wip/conflicts.sh` (from the
   checkout; it merges each pair of branches in memory with `git merge-tree` and names where they collide). On the 12:40
   commits ten pairs collide, all in remitwatch/selfcheck.py:
   - takebacks with holdings: `_line_entries` (13 lines) and `_cov_takebacks` (76 and 16 lines);
   - takebacks with denials: `_cov_takebacks` (54 lines); takebacks with unposted: `_line_entries` (9 and 20 lines);
   - holdings with unanswered: `_item_index` (8 lines); holdings with unposted: `_line_entries` (15 lines);
   - writeoffs with denials: `_cov_denials` (11 lines) and `_second_denials` (9 and 10 lines);
   - short_payments with denials, short_payments with unanswered, denials with unanswered: `NOTE_FIGURES` and the
     comment above it (12 to 14 lines);
   - unanswered with unposted: `_cov_unposted` (15 lines).
   Detection, second_audit and second_detect collide with none. The trial merge of 06:50, on fewer commits, found three
   of these. Resolve each by reading both sides and running both groups' tests, never by keeping both sides blindly:
   `_line_entries` and `_item_index` decide which lines are held. Then the docs from each item's `doc_sentence` in
   docs/OPERATIONS.md (from the saved results of the round scripts, `results/`; where none was saved, from the commit's
   message and tests), the AUDIT_VERSION "4" words for any item that counts new lines (version 4 is not on main, so no
   new version), and the catalog's statuses.
