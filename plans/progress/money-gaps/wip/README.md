# Work in progress, checkpoint of 10 Dec 2026, 06:50 UTC: not merged, not reviewed

Ten build agents worked on the fixes marked next in the catalog, one group each, in their own worktrees made at the
branch head 0a348cbd. A usage limit stopped every one of them at about 06:00 UTC on 10 Dec, in the middle of its work.
Their work is kept here as patches. None of it is on the branch and none of it has had its independent review. Four
continuation runs were started at 06:44 UTC on the same worktrees (their scripts in the session's workflow folder,
`r1a-cont.js`, `r1b-cont.js`, `r2-cont.js`, `r3-cont.js`, copies of `money-gaps-resume-a/-b`, `money-gaps-round2` and
`money-gaps-round3` with a note that tells each builder what its predecessor left). If those runs finish, the merged
commits replace these patches; if the container is lost first, start from here.

This checkpoint replaces the one of 10 Dec 02:00 (folders `denials/`, `writeoffs/`, `short_payments/`, `takebacks/`):
those patches were applied in the worktrees below, and the work since then is in these folders.

Each folder is one worktree: `NNNN-*.patch` are its commits (from `git format-patch 0a348cbd`), in order, each with its
tests (invented data, on the file store, the compact store and the image) and its commit message;
`uncommitted.diff` is what its builder had written and not yet committed when it stopped (tests and code of the item in
hand, not run in full). Scratch files (`tests/test_scratch_*`, `*.keep`) were left out.

## What each folder holds

Round 1 (the audit's rules and the review's findings):
- `g-writeoffs/`: 0001 an accepted payer-policy pattern holds its write-offs and denials (AW6a, DN8's left part),
  0002 a write-off pattern names the line's first modifier (AW6c), 0003 the payer that denied dates and sizes an
  automatic write-off (AW9b), 0004 a Medicaid second payer's denial counts only up to Medicaid's rate (AW8 (ii)).
  Not done: AW2, AW9a, AW10's void with the charge kept.
- `g-short_payments/`: 0001 short payments read the place of service (SP3). `uncommitted.diff`: SP8 (a later procedure
  judged against the payer's learned multiple-procedure share). SP6 not done.
- `g-takebacks/`: 0001 a takeback paid again under another code or bill counts what came back (TB9), 0002 one service
  a payer filed under two codes is one takeback (TB14), 0003 an 835 with no filing indicator or payer name never stops
  the takeback audit (the review's takebacks-6), 0004 a line with no code is no recode of a takeback (TB9), 0005 a
  takeback paid again is worth every unit it paid, and a repayment taken back again is none (takebacks-1).
  `uncommitted.diff`: the review's takebacks-2 (a takeback of a payment no 835 on file carries), in hand; -3 and -5
  not started.
- `g-holdings/`: 0001 a whole claim's denial holds only the services it lists (the review's holdings-1).
  `uncommitted.diff`: holdings-2 (when a person's older decision still holds a line), in hand; -3 not started.
- `g-detection/`: no commit. `uncommitted.diff`: DN2 with AW7b (a later payment under half the expected amount
  leaves the denial listed at the rest), in archive_rules.py, detect.py, story.py and tests/test_detect_more_money_gaps.py
  (a new file in the diff). TB7, TB2, DN13 and DN7 not started.
- `g-denials/`: 0001 a denial or takeback of a claim the practice voided is counted apart (DN9, TB12), 0002 a claim's
  reason never denies a line put on the patient's share (DN10), 0003 a denial paid on another bill of the same patient
  counts that money (DN4), 0004 a denial billed again under the corrected code or date and paid is settled (DN5),
  0005 a repeated denial is dated from the payer's first decision where its rule says so (DN3).
- `g-states` (the review's takebacks-4, what the billers see): no commit and no diff; its builder had not started.

Round 2 (never answered, never posted):
- `g2-unanswered/`: 0001 a line never answered is dated as detection dates its item (NA2), 0002 it waits by
  detection's clock (NA3), 0003 a claim item lists the EMA claim it names (NA5), 0004 a copy of a service its payer
  answered is counted apart (NA6). `uncommitted.diff`: NA10, in hand; NA1c not started.
- `g2-unposted/`: 0001 a check is one payer's when the audit judges it whole (NP7). `uncommitted.diff`: NP12 (a big
  check posted short), in hand; NP-L, NP8, NP6b and NP11 not started.
- `g2-unposted_detect`, `g2-unanswered_detect`: not started (they wait for the audit groups above).

Round 3 (the second payer):
- `g3-second_audit/`: 0001 a second payer's share is what the spending account left of it (SB14), 0002 what the
  patient paid on the line comes off a second payer's share (SB6). `uncommitted.diff`: SB15, in hand (codes.py, detect.py,
  selfcheck.py and its tests); SB16 and the rest of the group not started.
- `g3-second_detect/`: 0001 a second payer's own claim is never closed by the first payer's payment (NEW1, states.py),
  0002 a patient's payment on the claim no longer hides the line (SB10), 0003 a namesake's payment no longer answers
  the line (SB12, OB4). `uncommitted.diff`: the first lines of the next item's tests only.

## Applying them

1. Make one worktree per folder at 0a348cbd: `git worktree add -b wip/<folder> ../wt-<folder> 0a348cbd`.
2. In it: `git am -3 <folder>/*.patch`, then `git apply <folder>/uncommitted.diff` (leave it uncommitted, or commit it as
   work in progress inside the worktree only).
3. Continue each with its run's script (the paths in `GROUPS`: each worktree as `wt`, 0a348cbd as `base`, an empty
   `tr`): it checks each commit as a reviewer would, finishes the group's items (`../workflows/build_groups.json` and the
   round 2 and 3 lists in the catalog), then reviews the group on the branch head.
4. Merge the accepted commits on the branch in this order: writeoffs, short_payments, takebacks, holdings, states,
   detection, denials (five conflicts in remitwatch/selfcheck.py, each an edit beside another group's edit: keep both
   sides), then round 2, then round 3. Then the docs from each item's `doc_sentence` in docs/OPERATIONS.md, the
   AUDIT_VERSION "4" words for any item that counts new lines (version 4 is not on main, so no new version), and the
   catalog's statuses.
