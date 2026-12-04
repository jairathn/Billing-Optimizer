# lost-ahead: a loss the rules close early, dated in a week still to come

Status (2026-12-04): fixed on wip/rv-e4, not yet released. A first fix (9ab2ebc) was reverted (0231b35) after two
independent reviews; the second fix follows the design below. Nothing here changes a state: it is about which week a
loss sits in, an early loss taken back when its item comes back to Work now (review E-4), and a few readers that
disagreed about items the rules closed.

## What was built (4 Dec, wip/rv-e4)

- One day per loss, recorded once by the run that first sees the item closed (results._closing_day): the item's last day
  when that had passed, else the run's day, or its first flag day for an item already closed when first flagged (never
  before Jan 1, 2026: the run's day then). A day in a frozen week becomes the run's day; an item a frozen week already
  counts lost keeps a day in that week. The registry keeps it in lost_on, or flag_info 'closed_on' for a loss no run saw
  leave Work now; an older build's row moved once is marked 'lost_moved'. year_parts carries the days that differ from the
  item's own last day ('closed_days'), so year_figures, Today's "Window closed in the last 30 days" (insights.missed) and
  the Work list's missed deadlines (api._filters) read the same day on both hosts.
- E-4: an item back in Work now (or, for a 'closed_on' loss, open again in Waiting with nobody's decision) is no longer
  lost. If its week is frozen, the row is marked 'reopened': the frozen week keeps it, and it counts nowhere else until it
  closes again (then on its first day).
- The decided check compares a person's decision with the same one day. Figures stored ahead by an older build are read
  in the week of their run until the next analysis (year_figures). results.VERSION 5, so needs_compute works the figures
  out again after the deploy.
- selfcheck.given_up and results.live_sql ('given_up:recoverable', 'given_up:past') count a write-off on an item the rules
  closed as lost (rv-readers-5).
- rv-readers-6 was done by the E-3 fix on wip/rv-fix (the weekly report's due lists and the due alert read Work now only).
- Not done here: the Work tiles still date a C60 item by its own last day.
- Each rule has a test. Breaking each change on purpose showed rules no test held; tests/test_rv_e4_loss_day.py now
  holds them on both store kinds (a loss found after its week froze, a frozen week that already holds the loss, a day that
  never moves, an item back in Work now or in Waiting, a late decision, figures stored without closing days, a write-off
  on an item closed early, the version marker), and tests/test_rate_reviews_expire_past_every_window.py holds a rate
  review listed again whose new claims' week froze first.

## The Undo items of the 4 Dec brief (wip/rv-e4)

- (a) The panel's Undo of a Mark billed relabels the 'billed' line its Sent repeats as 'undone' (actions.undo_change, with
  results.repeated_line on the FOLD_DAYS pairing: the same person's line nearest the Sent). Every reader already leaves
  'undone' and 'undo' lines out, so the scoreboard, Today, Who is working, Results and the weekly email agree.
- (b) "Put it back on the list" (mistakes.apply_undo) is an Undo the same way: the report's line, and the line of a report
  it stood on, become 'undone', and the put-back's own line is 'undo'. The report's work day goes too, unless a person's
  standing Sent or Started, or a fax that went out, is on that day.
- tests/test_rv_e4_undo_work.py holds both on both store kinds and both hosts.

## The independent review of wip/rv-e4 (rvE4-1 to rvE4-3, fixed 4 Dec)

- rvE4-1 (high): a loss's day recorded once ('closed_on', or the registry's lost_on) was used again after its week froze
  without the loss (paid then and taken back, sent in time then marked Started, a registry loss settled by a payment
  then taken back). Now year_figures reads every loss by one frozen rule (results._frozen_rule): a loss a frozen week
  holds counts in that week; one whose day falls in a week frozen without it counts on the day of the run that first
  counted it after, recorded by that run's Results step (flag_info 'lost_moved', results._record_moved), so it never
  moves again. Between runs a page reads it on the day of the run that stored the figures. The frozen weeks and the
  losses they hold travel in the figures (year_parts 'frozen' and 'held'), so both hosts read the same. An item back in
  Work now has its loss taken back unless a frozen week holds it (the test was whether the week of its day had frozen,
  which kept a loss that no frozen week held).
- rvE4-2 (high, older): a loss decided late that no run saw expire was dated on its own last day in a week that froze
  without it. The same rule now dates it on the run's day; the decision is still weighed against the day its window
  closed (year_parts 'window_days'), so a late decision never takes the loss back. The same holds for an item first
  registered already closed: its 'closed_on' is the day its window closed, not the run's day. An heir carries its
  predecessor's late Sent with its own time (detect.carry_to_heirs); weighed against the run's day, that Sent took the
  loss back and the dollars were on no line.
- A moved loss whose item comes back to Work now loses its 'lost_moved' with the rest of the loss. Kept, Today counted
  the open window as closed, and the next loss was dated on the old day.
- rvE4-3 (medium): put-backs an older release saved (two 'manual' lines) still counted as work on the scoreboard, Results,
  the weekly email and Who is working, while Today left them out. detect.ensure_schema now relabels them once, as a
  put-back is written now (mistakes.relabel_older_put_backs: 'undone' and 'undo', the put-back's day out of the work
  days), at a server's start and at the start of every run on both hosts.
- Tests: tests/test_rv_e4_review_recorded_day.py, tests/test_rv_e4_review_late_decision.py and
  tests/test_rv_e4_review_older_put_back.py, both store kinds, both hosts where the pages read it. Each change was broken
  on purpose and failed its test.

## Open after wip/rv-e4

- A late decision on an item back in Work now. While its frozen week keeps its loss, the row is 'reopened'. If a person
  lets it go, or marks it Lost or Sent, after its new last day passed and before any run saw it close, it stays
  'reopened': the frozen week shows its loss and the Since line leaves it out, so the week rows add up to more than Since
  by its amount. The tests hold only that no second week counts it. This needs the owner's rule.
- The serverless site shows the figures the build before stored until someone presses "Run the analysis now".
- An expired item with no last day of its own that no run saw leave Work now gets no closing day, so year_figures' second
  path does not count it (as before this branch).
- A loss taken back when its item came back, whose lines another item counted (flag_info 'lost_elsewhere'), leaves that
  other item's loss uncounted. Rare.
- The owner's own lost work (owner_lost) is not in the frozen snapshots, so a frozen week does not hold it.
- A lost item with no line of its own (a whole-claim denial) whose id changes (detect.carry_to_heirs) is counted lost
  twice: the registry keeps its predecessor's loss, and year_figures' second path counts the heir again, since it tells
  one loss from another by the line key only. A line item's heir is counted once. It was so before this branch
  (d732590), with or without a frozen week; with one, the Since line counted the dollars twice and the week rows once,
  and now the week rows count them twice too (the frozen week, and the week of the run that counted the heir). Found
  with invented data while checking the heir case of rvE4-2. It needs its own test and fix: one loss per heir chain
  (finding_heirs), or by the claim for an item of a whole claim.
- Undo: on Vercel the dashboard's copy shows put-backs an older release wrote as work until the next run saves the store
  (the run relabels them; the copy is made from the store). A journal folded out of order across
  instances whose clocks differ can leave a 'billed' line counted. The panel's history words a relabelled 'billed' line as
  a status change; better words need static/features.js. A put-back also removes a work day that EMA's A/R notes gave the
  item on the same day. A put-back made while a server run is in flight comes back until the next run, since that run
  saves the work days it loaded.

## The owner's calls (defaults kept)

- While an item is back in Work now and its frozen week keeps the loss, the week rows add up to more than Since by its
  amount: a frozen week never changes, and the item is never lost and at risk at once.
- An item first flagged before Jan 1, 2026, already closed, counts on the run's day. A loss found after its week froze
  counts in the week of the run that found it.
- A loss is taken back only when its item is back in Work now; a 'closed_on' loss also when it is back in Waiting with
  nobody's decision.
- A report in force counts as worked on the scoreboard, and Today leaves it out (as before this branch).
- An Undo takes back only the same person's 'billed' line nearest its Sent. A put-back leaves the item with no person's
  decision, keeps its own note and status time (it is not an exact restore), and keeps a work day only for a standing
  Sent or Started or a fax.

- A week frozen before the scoreboard kept its own columns ($.lists.year) holds the registry's losses only and shows
  today's reading beside it: the frozen rule moves no loss out of that reading (rvE4-1 review fix).
- A loss its frozen week did not count is dated on the day of the run that first counted it after, not on the day of
  the event that made it a loss (the takeback, the Started, the late decision): a run records it, and a page between
  runs reads the day of the run that stored the figures. If the next run comes in a later week, it records its own
  day: the loss moves from the week the pages showed to that run's week, and no frozen week gains or loses it (the
  week the pages showed had not frozen).
- Today's "Window closed in the last 30 days" and the Work list's missed deadlines follow the scoreboard's day for such
  a loss too (one day per loss on every reader), though its window closed earlier.

## The problem

- states.py rule C60 (in states._follow, near line 4000): when a claim was rebilled to another payer, that payer answered,
  and its window to dispute the answer closed, the item is Expired even while its own date (appeal_deadline, closes_on)
  is still ahead.
- results.year_figures (its second path, items no run saw leave Work now) dates the loss by the item's own last day
  (MAX of appeal_deadline, legal_deadline, closes_on). results.update_registry does the same when a run sees the item
  leave Work now (`lost_on = _deadline_of(f) or t`). So the week rows can show a loss in a week still to come.
- Totals are right and each loss is counted once. Only the week is wrong, and the row for a week still to come looks odd.
- On a private copy of the real store (24 Nov): 5 Expired items had their own last day ahead. 4 of them have an EMA
  write-off, so they count as given up, not lost. 1 showed as lost in the week after the current one.

## Why 9ab2ebc was reverted

It dated such a loss by comparing the item's own last day with the day the figures are read (`day >= t` gave first_seen).
The reviews (wf_f20ce2c6-e35, lenses money and readers) showed, each with a failing test:

- rv-money-2 / rv-readers-1 (high): the same loss sat in the week of its first flag while its own day was ahead, then in
  the week of its own day after it. Both weeks froze with it, so the week rows added up to twice the Since line.
- rv-money-1 / rv-readers-3 (medium): an item first flagged before Jan 1, 2026 (or on UTC's Jan 1 before 5 AM, Dec 31 in
  the practice's time) dropped out of 2026's totals while its own day was ahead.
- rv-money-3 / rv-readers-2 (medium): an item Waiting when flagged and closed later was put in its first-flag week, which
  had frozen without it.
- rv-money-4 (medium): the record of losses kept an early loss after the item came back to Work now and expired again.
- rv-money-3b, rv-money-6, rv-money-7, rv-readers-9 (low): a stored row moved into a frozen week, a missing first_seen
  wandering week to week, stored figures not worked out again, and docs that promised more than the code did.

## Older problems the reviews found (not caused by 9ab2ebc)

- rv-money-5 / rv-readers-8: a person's let go made after the rules closed the item, but before its own day, takes the
  loss back on year_figures' second path, while the record of losses keeps it. One rule should decide both.
- rv-readers-5: selfcheck.given_up and results.live_sql ('given_up:recoverable', 'given_up:past') call an item the rules
  closed "still appealable" because they look at its own last day only, never at work_state.
- rv-readers-6: report.build_report's due list and "Open, still appealable, by payer", and the due alert in alerts.py,
  include items the rules closed (work_state expired). The weekly email can send a biller to a closed item.
- rv-readers-4 / rv-money-7: after a deploy that changes a figure's rule, stored figures are not worked out again until a
  new analysis (results.needs_compute compares detect_run only). Bump results.VERSION and compare it there.
- rv-readers-7: insights.missed (Today's "Window closed in the last 30 days") dates a closing by the item's own last day.

## The design both reviewers arrived at

1. results.update_registry records once, in the row's flag_info, the day a run first saw the item Expired
   (expired_seen), and whether a run had seen it open before. It is dropped when the item is seen open again.
2. results._year_parts carries {finding id: expired_seen} in year_parts, so both hosts read the same day.
3. year_figures' second path dates the loss by min(own last day, expired_seen). first_seen is a fallback only for an item
   no run saw open, and never a day before Jan 1, 2026 that would drop a 2026 loss.
4. The decided check (a person's let go, Sent or Done) compares the decision with that same closing day.
5. An early loss in the record of losses is taken back when the item comes back to Work now, unless its week is frozen.
6. results.VERSION bumped and compared in needs_compute; one press of Run the analysis now on the serverless site.
7. docs/OPERATIONS.md (the Lost bullet) and results.YEAR_BASIS['lost'] say exactly what the code then does.

## The reviewers' tests

- plans/progress/lost-ahead_needs_tests_money.py (rv1 to rv7) and plans/progress/lost-ahead_needs_tests_readers.py (rv1
  to rv8), invented data only, written against 9ab2ebc. Port them into tests/ for the next unit. On 787cae3 some fail for
  the original reason (a week still to come) and some pass (they guard against 9ab2ebc's regressions): both kinds must
  pass after the real fix.

## One loss per item across its ids (#691, 4 Dec 2026, 10df11b)

When new information changes a line's signal, detection gives the line's money a new id, and the new id inherits the old
one's status (detect.carry_to_heirs keeps the pair in finding_heirs). The scoreboard counted a whole-claim item lost twice:
once on the registry's row of the old id, and once on the heir, still expired, on year_figures' second path. A whole-claim
item has no line key, so the line-key check that stopped this for line items did not apply.

The rule now (results.py: _heirs, _counted_lost, _lost_of, _chain_losses, _lost, and year_figures reading each id as the
first id of its chain):
- An item and the ids it had before are one item's money. Its loss counts once on the chain, in the week it was first
  counted.
- Money back on the heir takes the loss back.
- An heir back in Work now takes its loss back as the item itself would (E-4), unless a frozen week holds it. The loss
  counts again once the heir closes again unworked.
- Two losses an older build recorded on one chain count once, the first.
- Rate patterns are left out: a pattern's id is not one line's money.

Tests: tests/test_rv_e4_heir_loss.py, 16 cases on both store kinds, invented data. On the private world copy of 4 Dec a
forced analysis with this build lists exactly what the live build lists: 3,004 items, $1,227,521.69 short, no column
different on any item.

Two gaps stay, both older than this change and the same for an item that keeps one id:
- A frozen week keeps the loss of an item that came back to Work now, so the week rows add up to more than Since by that
  amount while the item or its heir is listed. That is E-4's rule (a frozen week never changes) and is on the owner's list
  of questions in plans/HANDOFF.md.
- A loss taken back because the item came back to Work now is not counted again if a person then lets the item or its
  heir go: year_figures' second path counts only a closing nobody decided. Whether a person's let go after a counted loss
  keeps the loss is rv-money-5's question above; one rule should decide both.

## A question for the owner (not a code bug)

C60 counts a claim as closed when it was rebilled to another payer as the payer that pays first, that payer answered and
its window closed, whatever the first payer's own window says. On the private copy, 4 Medicare denials had been sent to a
state Medicaid plan as the first payer; Medicaid paid nothing and its window closed. On 24 Nov two of them were still
inside Medicare's own appeal window. If the billers meant Medicaid as the second payer, Medicare's denial still matters and
those could still be appealed. Asked on 29 Nov.
