# Work in progress, paused on 10 Dec 2026: not merged, not reviewed

Four build agents (the workflow `../workflows/money_gaps_build.js`, then `money_gaps_continue.js`) worked on the fixes
marked next in the catalog, one kind each, in their own worktrees. A usage limit stopped them on 9 Dec, a second run
continued them on 10 Dec, and the pause stopped that run. Their work is kept here as patches. None of it is on the branch
and none of it has had its independent review: each commit still needs the review stage (the second stage of
`money_gaps_continue.js`) before it is merged.

Each patch carries its tests (invented data, on the file store, the compact store and the image) and its own commit
message. The builders ran each item's test file, and most of their break checks, before committing. They did not run the
audit test set after their last item.

## What each folder holds

- `denials/` (made on 0605648b): 0001 DN9 with TB12 (a claim the practice voided, or a charge EMA voided or moved, is
  counted apart as `voided_n`, `voided_cents` and `voided_charge_cents`; a charge a person removed is held by that
  decision; the same reading leaves out a takeback of a voided claim's payment), 0002 DN10's audit part (a claim's
  reason never denies a line the same answer put on the patient's share), 0003 DN4 (a denial paid on another bill of the
  same patient counts that money). `uncommitted_DN5.diff`: DN5 (billed again under another code or date on the same bill,
  and paid), its code and eight tests written, its break checks running when it stopped. Not started: DN3.
- `writeoffs/` (made on 0605648b): 0001 AW6a with DN8's left part (an accepted payer-policy pattern holds its write-offs
  and denials: `_Facts.policy_holds`), 0002 AW6c (a write-off pattern names the line's first modifier), 0003 AW9b (the
  payer that denied dates and sizes an automatic write-off), 0004 AW8 (ii) (a Medicaid second payer's denial counts only
  up to Medicaid's rate). Not done: AW2 (its commit message was drafted, its code not kept), AW9a, AW10's void with the
  charge kept.
- `short_payments/` (made on d785ca3b): 0001 SP3 (the place of service read as detection reads it; a facility line with
  no facility rate of its own counted apart as `no_facility_rate_n` and `_cents`). `uncommitted_SP8.diff`: SP8 (a later
  procedure judged against the payer's learned multiple-procedure share; a listed line counted at what it is short of the
  share), code and eleven tests written, its runs in the other environments going when it stopped. SP6: not done (its
  choice, 20 lines or counted apart, is not made).
- `takebacks/` (made on d785ca3b): 0001 TB9 (a takeback paid again under another code on the claim or on another bill of
  the same patient counts what came back), 0002 TB14 (one service a payer filed under two codes is one takeback).
  `draft_TB15_tests.py`: TB15's tests, drafted, not applied, no code. Not done: TB15, TB10, and the review's findings
  takebacks-1, -2, -3, -5 and -6, which were given to this group (`../review/`).

## Applying them

On the branch head (0cf0bbd0, checked on 10 Dec): each folder's patches apply cleanly on their own with `git am -3`, and
`writeoffs`, `short_payments` and `takebacks` apply together in that order. `uncommitted_SP8.diff` applies with
`git apply` on top of SP3. `denials` applied last conflicts in five places in remitwatch/selfcheck.py, each an edit beside
another group's edit, where both sides are kept: `NOTE_FIGURES` (both add figures), `_cov_denials` (the owner's
payer-policy holding and the void reading), `_second_denials` (its docstring, and its line built with both
`policy_holds` and `unvoided`), and `_cov_takebacks`'s docstring. `uncommitted_DN5.diff` applies on top of the three
denials patches.

## How to continue

1. Make one worktree per group at the branch head, apply its patches (and its uncommitted diff), and commit that diff
   as work in progress only inside the worktree.
2. Run `../workflows/money_gaps_continue.js` with its paths edited: `GROUPS` names each worktree (`wt`), the branch head
   as `base`, and an empty `tr` (the transcripts did not survive the container); point `S` at the new scratch folder.
   It checks each commit, finishes the items (`build_groups.json` lists them), and reviews each kind on the branch head.
3. Merge the accepted commits in the order above (denials last, the five conflicts kept both ways), then the docs from
   each item's `doc_sentence`, the AUDIT_VERSION words for any that count new lines (version 4's words, not a new
   version: version 4 is not on main), and the catalog's statuses.
