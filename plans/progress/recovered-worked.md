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

## The second review and its fixes (2026-11-29, late evening)

The second review (workflow wf_d4247f79-d1a, two lenses: money, and hosts, pages and words) found two serious money
problems and eleven smaller ones. All are fixed with tests/test_recovered_review2.py (44 tests: the reviewers' own, three
changed where the fix took another road and said so in their docstrings, and nine of my own; both store kinds where a
store is used). 42 of them failed on 073ebbc; the other 2 are a control (a call made before the remittance was read
counts, before and after). Break-and-restore: the session's scratchpad tk/rv2fix/break_restore3.py --all runs the first
round's 27 breaks and this round's 28 (tk/rv2fix/breaks_rv3.py): all 55 caught and restored. Two were missed at first and
fixed: the same-day order of a reprocessing is guarded by the first round's reprocessing test (the break pointed at the
wrong file), and the fault test now runs one more run with nothing new to read, the only kind that checks the figures.

- Money (results.settle, _assign_events, _bucket, _money_events):
  - A reversal takes back the payment it names (`reverses`), never the newest money: before, a reversal of a payment
    after the work took the money of a later unworked payment instead and left the reversed one counted (rv3-money-2).
  - On one day, reversals of money paid on an earlier day come first, then payments, then other takebacks: a
    reprocessing (old payment reversed, new one paid on one remittance) has the new payment pay the old money back.
  - Money taken back and paid again counts in the weaker of the two payments' groups (STRENGTH a > b > c), the weakest
    owed money first: money paid again after the payer's answer time, or first paid before anyone worked the item, is
    never Recovered (rv3-money-1). The part carries the day the money was first paid (`paid_on`): the proof names it
    (rv3-money-6) and the lift reads it, so the work is never credited with money paid before it (rv3-money-4).
  - Work after RemitWatch read the payment's remittance never brought it (files.ingested_at, states' row 'read', compared
    by the moment when both are known): an 835 often comes days before the payment date it carries (rv3-money-3). The
    proof says the day the remittance was on file and the work that came after it.
  - A reversal of money paid before the flag (`before_flag`) never takes money paid after it.
  - EMA's check an 835 reversal took back is marked reversed (no answer won) and its row says so (rv3-money-7).
  - An archived item an older build saved (no money_events) gets balancing events dated on the last day it showed, so
    every split by day, work or person adds up to its own split (rv3-money-5).
- Hosts: a serverless run works the Results figures out after its analysis when it has RESULTS_MIN_LEFT_S (45 s) left;
  with less it leaves them to the chain's last run (cloud.tidy_due 'results'), and a weekly email due in that run waits
  for them (`report_waits`), so an email never carries the figures of the press before (rv3-hosts-1). The figures' check
  (results.stale) is inside the step's own try, under deadline_guard (hard=False) (rv3-hosts-2). An email whose figures
  were worked out on an earlier day says that day (rv3-hosts-3). The server is unchanged (it works the figures out in the
  cycle that analyses). A first try had the run that analyses never work the figures out: every press then cost a second
  run, which tests/test_hook_review.py's "a press stays one run unless something else is due" caught (the owner's
  decision to run Vercel only on a press is about cost); dropped for this.
- Pages and words: a week frozen under earlier counting rules (rules_version != VERSION) says so beside today's reading
  (rv3-version-1); the list behind a figure names each part with the groups' own names; the Overview KPI, the Analysis
  page's Progress card, the Progress tab's chart and the item's panel (mark it Paid, api.PAID_LATER, story's next step,
  OPERATIONS step 5, README) say Paid, never recovered, for money nobody worked (rv3-words-1..4).
- Private copy (24 Nov store): no item's split moved: $2,021.29 after the flag on 24 items, all with no work in
  RemitWatch, Recovered $0, taken back $77.92; the figures take 4.7 s and 117 MB.

## Next

1. Four-environment suite on the branch tip, then merge into claude/ecstatic-fermi-orfcgo, push it and main, check
   /api/health shows the commit, then CI.
2. Then the Medicare rule (plans/HANDOFF.md, "Start here", item 2).
3. To offer the owner: Week by week has no per-week Recovered column (each week would read $0 until someone works an
   item in RemitWatch); say if one is wanted.
4. Small, older than this change: at phone width (390 px) the list a Results figure opens is wider than its window, so
   the Dollars column sits past the edge (it scrolls sideways). The group names now wrap inside that column; a layout
   that puts the dollars under each item on a phone belongs to the UI pass.
