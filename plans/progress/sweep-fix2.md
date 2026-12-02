# Sweep fix 2: already-handled items the rules missed (branch wip/sweep-fix-2, from 762a7e1)

The owner's goal: no item on the billers' Work now may already be worked, paid or settled, and nothing that truly needs
work may leave it. The sweep of every listed item found six patterns for this unit (the spec file is private, in the
session's scratchpad: alex/patterns_fix2.json). Two other builders work on other patterns (wip/sweep-fix, wip/sweep-fix-3):
this unit keeps to the functions its specs name.

Tests: tests/test_sweep_fix2.py (invented data; the file store and the compact image, one P1 test on the image the
serverless site loads from bytes). Each test was run on the release first and failed for the reason found; each fix was
broken on purpose and its tests seen to fail, then restored exactly (git checkout of the file, git diff empty).

## Status

| # | Pattern | Code | State |
|---|---------|------|-------|
| P1 | a person's clean-up of unpaid denied lines (CO-16, CO-97 on many patients) read as a bulk posting | settled.bulk_days / batch_days, staff_writeoff; states._context; story (owner policy words) | done |
| P2 | a whole denied line written off by a person read as a small-balance clean-up | settled.staff_writeoff | done |
| P3 | SNB raised before the PR-187 rule, kept on Work now by the self-check | detect._snb_paid_by_account (run_secondary_not_billed); states.share_paid_by_account | done |
| P4 | a remittance add-on taken back by the same remittance (PLB WO) | ema_checks._own_offsets, _plb_named_claims, _claims_unposted, unposted_remits; detect.run_ema_unposted; states.posted_net_of_own_offset | done |
| P5 | filed late, shown by EMA's charge-entry date | stakes._charge_entry_facts, _timely_facts, _filed_late, _filed_late_by_charge | done |
| P6 | an authorization denial past its dispute window when the claim carried an authorization number | detect._emit, _auth_on_every_send; states.windows; stakes._auth_facts, auth_on_claim, _auth_window_closed | done |

## P1, P2

- settled.bulk_days(conn) -> (batch, sweeps). A day with one reason on 10 or more patients' lines and no payment that day
  is a person's clean-up when at least half its rows write off at least the line's charge less $1, on a line with no
  insurance money, posted after the line's first insurance posting (ema_lines.first_ins_posting), and the code is not 29.
  batch_days keeps its signature (the bulk postings only). states._context keeps both (ctx batch_days, sweep_days).
- staff_writeoff: a clean-up's rows are read one by one (all its other conditions unchanged: $5, half the line, no newer
  work, no To do since, no owner's Pursue); proof rows add a 'sweep' row (the day's lines and patients); the basis says
  "in a clean-up of N patients' lines the same day, after the payer's answer of <day>". The small-balance exit no longer
  applies to the whole charge (to $1) of a line neither insurance nor the patient paid anything on.
- story: "(owner policy: pursue)" only where ema:writeoff_policy holds Pursue for the item's pattern.
- What brings an item back: a payer's answer or EMA payment after the clean-up, EMA reversing the write-off, a person's
  To do, the owner's Pursue on the pattern (tested).

## P3: the path that still raised the items

The release's rule does not raise them (SNB_SHARE counts PR-187 since guard A's C21). The three items were raised by the
earlier release, then nothing raised them and nothing closed them, so selfcheck's vanished check kept them on Work now
(kept_by_selfcheck in their history, last_seen of the first run; seen on a measured copy, finding ids only). The fix gives
them a route with proof: detect._snb_paid_by_account makes such an item again (only when one is on record, open, not
stale; never a new one) and states.share_paid_by_account closes it as done (share_paid_by_account) on its own 835 line:
the share (PR-1/2/3) set off by PR-187 to $1 or less, the payment standing (not reversed, not taken back), no later
processing by the same payer leaving a share. A person's status on such an item is theirs (not made again).

## P4

- ema_checks._own_offsets: a payment's positive OFFSET_PLB amounts (WO, 72, FB...) matched to $1 by the negative CAS of
  its own paid lines (never a reversal's: status 22 negates an earlier answer), or naming one of its own claims; never
  when a reference names another claim on file (a recoupment of that claim). _claims_unposted takes it off what each bill
  lacks (per bill, capped by the PLB amount), counted apart (summary offset_self_n, offset_self_cents; evidence
  offset_self_cents). The rest is listed as before (EMA posted $40 of $77.23: $37.23 listed).
- When nothing else is missing no item is made; an item an earlier release listed for the payment is made again only when
  on record and open (detect.run_ema_unposted, 'only_if_listed'), and states.posted_net_of_own_offset closes it as done
  with the 835's add-on, the PLB and each EMA posting as proof rows.

## P5

- stakes._charge_entry_facts: each code's first charge entry in EMA for the patient that day, over every EMA claim of the
  patient's keyed person (a voided claim too), read in one pass for all timely-filing items. _timely_facts adds every 837
  of the same subscriber and day, the bill's own among them ('sends_all').
- _filed_late: where no 837 is on file for the service, or the item is about a whole claim (its codes of one date), the
  item is expired (filed_late, closed on the limit) when every code's entry came after the first-filing limit and no 837,
  835 received date or EMA submission date falls inside it. Proof rows: the charge entry, the limit, the CO-29.
- Not built: the safer variant for limits not confirmed in the payer's manual (the spec's risk note). The VA CCN limit
  reads as confirmed in codes.py; Anthem's commercial 90 days does not.

## P6

- stakes._auth_facts adds, for an authorization denial from a remittance, the bill's sends (no voids) and how many carried
  an authorization number. auth_on_claim: every send carried one and nobody worked the item in RemitWatch (a person's
  event: a status, a note, a retro authorization recorded; or a fax). There is no action named "retro authorization" in
  the app: any person's action on the item keeps the corrected route.
- detect._emit no longer extends the limit with the corrected-claim window for such an item (_auth_on_every_send reads the
  same: the bills' sends once per run, a person's events on the item); states.windows leaves that window out;
  stakes._auth_window_closed closes it past every window as expired (auth_on_claim), with the 837, the CO-197 and the
  dispute window as proof.

## Tests run

- tests/test_sweep_fix2.py: 55 tests (the file store and the compact image for each), every new one failing on the release
  for the reason found first.
- The 80 existing test files that name the changed functions or signals (grep of tests/ for staff_writeoff, batch_days,
  SECONDARY_NOT_BILLED, unposted_remits, REMIT_NOT_POSTED, filed_late, the auth facts, windows, last_window, corrected_rule,
  deadline_basis, written_off_later, DENIED_AUTH, DENIED_TIMELY_FILING, EMA_DENIED ...), newest Python (3.13, SQLite 3.53)
  on 58a4b01: 4552 passed, 1 skipped. On the final code in venv-newest, venv312 (SQLite 3.45) and venv311 (SQLite 3.40):
  see below.

## Measured on the private copy (world3, two cycles and the owner's 77600 rule, gold check)

The live release (762a7e1), measured the same way today: Work now 2,770 items, $298,955.19 (sort value $140,935.57); gold:
RIGHT left 68, WRONG still listed 91. (The figures of 2,757 items and 86 wrong in the handoff were measured just before the
no-dollar-floor commit: 5 wrong $1.50 J-code lines, cluster denia:C, are listed again on the release itself.)

This unit's final code (c537bfe; the later commits change words only): Work now 2,705 items, $288,847.98 (sort value
$139,377.00). Gold: RIGHT left 68, the same 68 ids as the live release's; RIGHT kept 266; WRONG still listed 87, WRONG gone
636 (4 more wrong items off the list than the release: the add-on taken back, C02; the PR-187 pair, C21; one $1.50 J-code
written off whole, denia:C); AMOUNT_OFF left 13 (unchanged). Joined: the same 43 as the release. 65 items left the list that
the release lists, every one by this unit's rules.

Per pattern, items moved off the live release's list (by signal, against the release's own measure) and the items each
rule decided in all (counts only; finding ids compared privately):
- P1 clean-up read as a person's decision: 37 moved (27 Humana MA DENIED_MISSING_MODIFIER, 9 Humana MA EM_BUNDLED_MOD57_MAJOR,
  1 Anthem EM_BUNDLED_MOD25: the sweep's 37). The rule decided 59 in all: 22 others (20 CODE_CHANGED Anthem, 1
  PROCEDURE_BUNDLED, 1 DENIED_NONCOVERED) were already off the list and are now named staff write-offs.
- P2 whole small line written off: 6 moved (5 Anthem J3301 DENIED_MISSING_INFO, the sweep's 5; 1 Medicare J-code
  DENIED_MISSING_MODIFIER the gold calls wrong), $5.56.
- P3 share paid by the spending account: 3 moved (2 UMR, 1 UHC Integrated Services), $204.81; none kept by the self-check.
- P4 added and taken back on the same remittance: 1 moved, $72.77; C4 counts it apart (offset_self 1, $72.77).
- P5 filed late by EMA's charge entry: 14 moved (7 VA Community Care EMA_DENIED, the sweep's 7; 7 Anthem CLAIM_DENIED_UNPAID,
  the sweep counted 5); the rule decided 15 in all ($5,631.63).
- P6 authorization on the claim, window closed: 4 moved ($611.92, the sweep's 4). The rule decided 213 in all: the other 209
  were already past every window (expired) and are now named by this rule's words.
