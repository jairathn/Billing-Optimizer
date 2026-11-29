# recovered-worked: Recovered counts only money after work in RemitWatch

Owner, 29 Nov 2026: "RemitWatch hasn't saved us any money because nothing has been worked on the platform yet."

## State (2026-11-29 ~21:30 UTC, before the review)

- Branch `wip/recovered-worked`, commit db81d94 (on 966c1a7, which runs live). Pushed.
- Done: results.scoreboard (Recovered = money["a_cents"], counts a_items, key returned:a, new basis words), results.roi
  (headline = bucket a by month; lift-adjusted = a x factor, no money found), results.email_lines (first line "Recovered
  through work in RemitWatch", second line the money that came back with no work, never RemitWatch's; no "may have come
  back anyway"), results._money (lists returned:a_month:<month>), results.js (money panel headline = a; the a/b/c tiles as
  the breakdown; list titles; cost and return; chart words), today.js (TD_SCORE Recovered label and hover), README.md,
  docs/OPERATIONS.md (Money back and Recovered).
- Tests: tests/test_recovered_worked.py (11, both store kinds; each change broken on purpose fails it). Seven older tests
  updated to the new rule (test_results: scoreboard figures, server and serverless routes, email, money panel links, the
  return; test_scoreboard_year and test_one_definition: the scoreboard's keys now include recovered).
- Related suites in python3: 431 passed; node checks 79 and 143 pass.
- Private copy of the real store (24 Nov): money after the flag $2,021.29 on 24 items, all of it bucket (c); Recovered
  $0 on 0 items; return on cost 0; the email says the $2,021.29 came back with no work in RemitWatch.

## The review and its fixes (2026-11-29, later)

The review (workflow wf_efd1bcae-da9, two lenses: figures and words) found three serious problems and a dozen smaller
ones. All are fixed on this branch with tests/test_recovered_review.py (52 tests, both store kinds where a store is used;
the reviewers' own tests ported, plus cases of my own). Each of 28 fixes was broken on purpose and a test caught it,
then restored exactly (the script: the session's scratchpad tk/rv2fix/break_restore.py; it gives every run a fresh
bytecode cache, since two edits in one second can leave a stale cached module that hides a break).

- Money (results.py): an 835 payment after the flag that a later reversal cancels now counts where it was paid, and its
  reversal takes it back on the same item (before, both were dropped and a repayment after the work was credited to
  the work in full). settle() keeps money counted after the flag and taken back on a later day as owed: the next
  payment pays it back first, in the group it was counted in, then the rest is new money. A reversal and a payment on
  the same day net on that day and leave nothing owed (the reviewer's prototype recorded it as owed, which would have
  credited a later unworked payment to RemitWatch: caught by test_a_same_day_reprocessing_of_money_paid_before_the_flag_
  leaves_nothing_owed). A reversed payment is never an answer won. Bookkeeping (a payment marked posted) is never work
  that brings money (real_work in _bucket). Every counted dollar (money_events) feeds the return, the months, weeks,
  people, the gaps from work to money and the scoreboard's paid days; the 12 kept events are for display only. The
  return runs to the newest month with money after work and counts every month (the page shows the newest 24).
  bc_items counts an item with money in two groups once. VERSION 2; needs_compute compares it, so a server's page works
  the figures out again after the deploy; list_entries builds a return month's list from an older build's stored detail.
  The (a) proof names the item that holds the work when it is another item of the same service.
- Words and pages: one name per group everywhere (BUCKET_LABELS, the tiles, "How this is counted", the CSV): After work
  in RemitWatch; Missed by your systems, not worked in time; Flagged, not worked in time. Nothing says "found by
  RemitWatch", "may have come back anyway", "paid after rework" or calls money paid late on a worked item unworked.
  Week by week's tile is "Recovered through RemitWatch" and opens returned:a with its own basis; This week's Back has
  its own words; the chart of money after the flag moved from the Recovered panel to Week by week, with "Paid after
  RemitWatch flagged the item, worked or not" in its key. The week rows' money after the flag is after_flag_cents
  (Recovered is only bucket a; figures an older build stored with recovered_cents are read the same: results._after_flag).
  Progress tab, the explorer's column and the item's field say Paid back / Paid; the status filter says Paid.
- Hosts: pipeline.run_cycle and cloud.run_cloud_cycle (in the run that settles, with at least 45 s left; else tidy_due
  hands 'results' to the next run of the chain) call results.refresh after the analysis and before the weekly email.
  Measured on the private copy: 4 s and about 100 MB. The email both hosts send (report.year_section) now opens with
  results.recovered_lines; its status table is "## Items by status".
- Private copy (24 Nov store, the serverless image): the same totals as before the fixes ($2,021.29 after the flag, all
  of it with no work in RemitWatch; Recovered $0). The email's first lines: "Recovered through work in RemitWatch: $0.00
  on 0 items." and "Came back on flagged items with no work in RemitWatch inside the payer's answer time: $2,021.29 on 24
  items (not counted as RemitWatch's)."
- Screenshots of the invented-data demo at 1400 and 390 px: no overflow, no page errors.

## Next

1. Four-environment suite on the branch tip, then merge into claude/ecstatic-fermi-orfcgo, push it and main, check
   /api/health shows the commit, then CI.
2. Then the Medicare rule (plans/HANDOFF.md, "Start here", item 2).
3. To offer the owner: Week by week has no per-week Recovered column (each week would read $0 until someone works an
   item in RemitWatch); say if one is wanted.
