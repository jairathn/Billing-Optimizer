# Sweep fix 2: already-handled items the rules missed (branch wip/sweep-fix-2, from 762a7e1)

The owner's goal: no item on the billers' Work now may already be worked, paid or settled, and nothing that truly needs
work may leave it. The sweep of every listed item found six patterns for this unit (the spec file is private, in the
session's scratchpad: alex/patterns_fix2.json). Two other builders work on other patterns (wip/sweep-fix, wip/sweep-fix-3):
this unit keeps to the functions its specs name.

Tests: tests/test_sweep_fix2.py (invented data, both store kinds). Each fix was broken on purpose and its tests seen to
fail, then restored exactly (git checkout of the file, git diff empty).

## Status

| # | Pattern | Code | State |
|---|---------|------|-------|
| P1 | a person's clean-up of unpaid denied lines (CO-16, CO-97 on many patients) read as a bulk posting | settled.bulk_days / batch_days, staff_writeoff; states._context; story (owner policy words) | done, committed |
| P2 | a whole denied line written off by a person read as a small-balance clean-up | settled.staff_writeoff | done, committed |
| P3 | SNB raised before the PR-187 offset rule, kept by the self-check | detect.run_secondary_not_billed, states (SNB) | next |
| P4 | a remittance add-on taken back by the same remittance (PLB WO) | ema_checks._claims_unposted, unposted_remits; detect.run_ema_unposted; states | to do |
| P5 | filed late, shown by EMA's charge-entry date | stakes._timely_facts, _filed_late | to do |
| P6 | an authorization denial past its dispute window when the claim carried an authorization number | detect._emit, states.windows, stakes | to do |

## P1, P2 (commit 99ba104)

- settled.bulk_days(conn) -> (batch, sweeps). A day with one reason on 10 or more patients' lines and no payment that day
  is a person's clean-up when at least half its rows write off at least the line's charge less $1, on a line with no
  insurance money, posted after the line's first insurance posting (ema_lines.first_ins_posting), and the code is not 29.
  batch_days keeps its signature (the bulk postings only). states._context keeps both (ctx batch_days, sweep_days).
- staff_writeoff: a clean-up's rows are read one by one (all its other conditions unchanged); the proof rows add a 'sweep'
  row (the day's lines and patients); the basis says "in a clean-up of N patients' lines the same day, after the payer's
  answer of <day>". The small-balance exit no longer applies to the whole charge (to $1) of a line nobody paid on.
- story: "(owner policy: pursue)" only where ema:writeoff_policy holds Pursue for the item's pattern.
- Break checks: no clean-up day (4 P1 tests fail); small exit for every line (2 P2 tests fail); Pursue always (2 story
  tests fail).
