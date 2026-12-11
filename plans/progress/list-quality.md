# The billers' Work now: is each item real? (started 11 Dec 2026)

The owner, 11 Dec: every time an item goes to the practice manager, something is wrong with it: the patient's name is
not there to find it in EMA's financials, the patient paid (in cash), the claim was already worked. "Even losing 5% on a
claim is an underpayment, but you have to make sure that wasn't paid by the patient." The software has to have the
checks itself, so that it does not need a session to catch these.

## What was measured (main 92ec068 on the private copy of 10 Dec, cycled on 2026-11-24)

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

## Built (not merged)

- Lead 1, on branch p-rows from 0a348cbd (worktree .claude/worktrees/p-rows; its patch is `list-quality/0001-*.patch`, made
  with `git format-patch --zero-commit --full-index 0a348cbd..HEAD`): states.WORK_AGAIN, the kind of work of an item back in
  Work now after its work (Follow up on work done, a kind of its own so that Chase the payer stays the claims never
  answered; Check first) in every list, count, export and row. tests/test_work_again.py and tests/worked_row_check.js;
  break checks done; the second commit answers tests/test_workable and tests/test_hotfix2d, which the first broke. To
  merge with the money-gaps groups at step 4 (patches 0001 and 0002 in list-quality/).
- Names, measured again on world3 (837s read again with main's reader): 2 of 2,444 billers' Work now rows show no patient
  (25 more name a payment by design). Missing names are not the cause; the open question is whether the practice manager's
  site shows names (REMITWATCH_SHOW_PHI) and whether the payer's spelling matches EMA's.

## Waiting on the owner

The items the practice manager found wrong (claim numbers or item ids, and her reason for each): each becomes a test.
