# scoreboard-year: the scoreboard from January 1, 2026 (the owner's request of 29 Nov 2026)

Branch wip/scoreboard-year, worktree scratchpad/tk/wt/scoreboard-year, from main d3bf8bc.

## Design (rules only, one definition each, both hosts)

- results.SCOREBOARD_FROM = "2026-01-01". Weeks: every practice week (results.week_of) from the week holding Jan 1, 2026
  through this week, plus any later row. No cap, no reset at a new year. A figure counts only days from Jan 1 on (the
  first row, the week of Dec 29, 2025, holds Jan 1 to Jan 4), on the practice's calendar.
- Worked (items): the days a person worked or decided an item, as the states read them (states.work_days over
  states._evidence: RemitWatch statuses and faxes sent, EMA claim actions, A/R notes, follow-up dates and decisions, a bill
  sent again: the payer's received date, EMA's claim-status export, the 837s), stored by detection on the item
  (findings.work_days, kept from every run by detect.merge_work_days so a newer A/R pull never erases an older day), plus
  the app's own marks live (finding_events kind manual, a person's work lines, faxes sent). Each item once per week. Work
  already on EMA's first report has no day of its own and is left out. The A/R keeps only the newest note of a line: an
  undercount, said so on the page and in the docs.
- Money back (cents): the attribution's money after RemitWatch flagged the item (returned:week lists, the existing part,
  kept in the figures as year_parts) plus the payment that closed an item on or before its flag day
  (findings.recovered_cents by recovered_date, status resolved, not stale, money categories), never a payment the
  attribution counted on the same day on the item's group or on another item of its line (paid_days, _line_mates).
  Without the run's attribution (a serverless copy, before the first run) every closing payment counts and the part says
  it is not worked out. Figures stored by an older run: the parts are read again from the lists it stored.
- Lost to deadlines (cents, items): the registry's losses (expired while in Work now) plus every item now expired the
  registry never counted, in the week its last window closed (max of appeal_deadline, legal_deadline, closes_on), each line
  once; never accepted (a person's let go, the owner's policy), never the skin policy's money; net of what the same item
  has given up or back this year. The registry now dates its losses by closes_on too (FINDING_FIELDS).
- Given up (cents, items): live_sql given_up:weeks by written_off_on, from Jan 1 on (as before).
- Since Jan 1, 2026 line: today's reading of every column (so a dollar is never counted twice), each with its basis and
  its list (worked:since, back:since, returned:since, lost:since, given_up:since).
- Frozen weeks: weeks from the first run's week freeze with the year figures and their lists (snapshot data.year,
  lists.year); a frozen week shows today's reading beside it where it moved (now, *:week_now:*). Weeks that ended before
  the first run are worked out from the files every time and say so (their money after the flag stays as frozen).
- Reads write nothing: line lookups use bound IN lists (results._in_rows), never temp tables, so the email, report and
  pages leave no transaction open.

## Status

- [x] states.work_days + detect column/carry (two detection runs on both store kinds keep both days)
- [x] results year computation, scoreboard, list_entries, snapshot freeze, email lines
- [x] report.py line, results.js page, rw.css (today.js unchanged: it reads the current week)
- [x] docs README + OPERATIONS (test holds them to the page's words)
- [x] tests/test_scoreboard_year.py (45 pass in python3)
- [x] break-and-restore: 28 breaks, each fails its test and is restored (tools in the unit's private folder)
- [x] speed: the practice's day of each moment found by bisecting the days' UTC starts (results._Days); 50k items and
      200k history lines: year 0.71 s to 0.46 s, the whole scoreboard 0.65 s
- [x] venv_sqlite340 (Python 3.11.1, SQLite 3.40.0), 19 touched files on d68f544: 980 passed, 16 skipped, 18 failed and
      78 errors, every one the missing Connection.serialize of that build (store-image tests in test_cloud, test_skin_subs,
      test_skin_label, test_merge_skin_rows); every test_scoreboard_year test passes there
- [x] node checks, test_docs with the private words (41 pass)
- [x] full suite once in python3 on d68f544: 5649 passed, 29 skipped, 1 xfailed (31 min)

## Next command

Done on the branch. Not merged or deployed: an integrator merges wip/scoreboard-year, runs the four environments on the
merge and releases.
