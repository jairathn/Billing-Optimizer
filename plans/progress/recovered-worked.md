# recovered-worked: Recovered counts only money after work in RemitWatch

Owner, 29 Nov 2026: "RemitWatch hasn't saved us any money because nothing has been worked on the platform yet."

## State (2026-11-29 ~21:30 UTC)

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

## Next

1. Four-environment suite on db81d94 (tag rel19), the review workflow wf_efd1bcae-da9 (lenses: figures, words), fix
   what they find with tests.
2. Merge into claude/ecstatic-fermi-orfcgo, push it and main, check /api/health shows the commit, then CI.
3. Then the Medicare rule (plans/HANDOFF.md, "Start here", item 2).
