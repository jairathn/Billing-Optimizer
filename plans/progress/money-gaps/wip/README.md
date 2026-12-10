# Work in progress, checkpoint of 10 Dec 2026, 12:40 UTC: not merged, not reviewed

Ten build agents worked on the fixes marked next in the catalog, one group each, in their own worktrees made at the
branch head 0a348cbd. A usage limit stopped them all at about 06:00 UTC on 10 Dec; four runs restarted them at 06:44
(the session's `r1a-cont.js`, `r1b-cont.js`, `r2-cont.js`, `r3-cont.js`, copies of `money-gaps-resume-a/-b`,
`money-gaps-round2` and `money-gaps-round3` with a note telling each builder what its predecessor left), and a second
usage limit stopped them again at about 08:05. The owner asked not to restart them yet. Their work is kept here as
patches. None of it is on the branch and none of it has had its independent review.

This checkpoint replaces the one of 06:50. Each folder is one worktree: `NNNN-*.patch` are its commits (from
`git format-patch 0a348cbd`), in order, each with its tests (invented data, on the file store, the compact store and the
image) and its commit message; `uncommitted.diff` is what its builder had written and not yet committed when it stopped
(tests and code of the item in hand, not run in full). Scratch files (`tests/test_scratch_*`, `*.keep`) were left out.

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

1. Make one worktree per folder at 0a348cbd: `git worktree add -b wip/<folder> ../wt-<folder> 0a348cbd`.
2. In it: `git am -3 <folder>/*.patch`, then `git apply <folder>/uncommitted.diff` (leave it uncommitted, or commit it as
   work in progress inside the worktree only).
3. Continue each with its run's script (in `GROUPS`: each worktree as `wt`, 0a348cbd as `base`, an empty `tr`): it
   checks each commit as a reviewer would, finishes the group's items (`../workflows/build_groups.json` and the round 2
   and 3 lists in the catalog), then reviews the group on the branch head.
4. Merge the accepted commits on the branch in this order: writeoffs, short_payments, takebacks, holdings, states,
   detection, denials, then round 2, then round 3. A trial merge at 06:50 found three places in
   remitwatch/selfcheck.py where two groups each add to the same lines (`NOTE_FIGURES`, the takeback line's fields
   in `_cov_takebacks`, and denials' five places of 10 Dec 02:00): keep both sides. Then the docs from each item's
   `doc_sentence` in docs/OPERATIONS.md, the AUDIT_VERSION "4" words for any item that counts new lines (version 4 is
   not on main, so no new version), and the catalog's statuses.
