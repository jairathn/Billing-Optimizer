# Sweep fix 2: already-handled items the rules missed (branch wip/sweep-fix-2, from 762a7e1)

The owner's goal: no item on the billers' Work now may already be worked, paid or settled, and nothing that truly needs
work may leave it. The sweep of every listed item found six patterns for this unit (the spec file is private, in the
session's private scratchpad, patterns_fix2.json). Two other builders work on other patterns (wip/sweep-fix, wip/sweep-fix-3):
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
| P4 | a remittance add-on taken back by the same remittance (PLB WO) | ema_checks._own_offsets (by payment and bill since the review), _plb_named_claims, _claims_unposted (a newer answer of the bill by the payer brings it back, since the check), unposted_remits; detect.run_ema_unposted; states.posted_net_of_own_offset | done |
| P5 | filed late, shown by EMA's charge-entry date | stakes._charge_entry_facts, _held_through (the review: Production must hold the service through the limit), _timely_facts, _filed_late, _filed_late_by_charge; money_or_paid_note (the check) | done |
| P6 | an authorization denial past its dispute window when the claim carried an authorization number | detect._emit, _auth_on_every_send; states.windows; stakes._auth_facts, auth_on_claim, _auth_window_closed; money_or_paid_note, number_questioned (the check) | done |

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
- Since the review: only where EMA's Production reports on file hold every posting of the service through the limit
  (stakes._held_through), as the 837 rule asks that the 837s reach back; else the item stays listed.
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

## Review of the built code (3 Dec, a second pass over the diff against the six specs)

Two gaps found and fixed, each with a failing test first (invented data, both store kinds), broken on purpose and seen
to fail, then restored exactly:
- P5 (df631a3): the charge-entry rule had no counterpart to the 837 rule's reach check (the 837s must reach back before
  the service). An export of EMA's Production by posted date that starts after the service cannot show an entry made in
  time and voided since, so the late entry it shows proved nothing. stakes._held_through reads Production's current
  boxes (an export by service date holds the service to its as_of; exports by posted date carry that on while they
  meet); _filed_late_by_charge needs that day on or after the payer's limit. The tests' "lost" worlds are now exports by
  service date, as the practice's are (the private copy's two Production files are service-year exports, so the measure
  does not move). Tests: test_p5_a_charge_entry_proves_nothing_where_emas_reports_do_not_hold_the_service_back_to_its_date
  (expired on the earlier code), test_p5_how_far_emas_reports_hold_every_posting_of_a_service.
- P4 (9261b91): _own_offsets grouped the negative CAS rows by bill across every payment judged in the pass, so two
  payments of one bill (a claim and its resubmission) pooled their add-ons: one payment's PLB could be matched by the
  other's CAS and hide money still to post, and the other lost its own offset. Keyed by payment and bill now. Test:
  test_p4_a_plb_is_matched_by_its_own_payments_lines_never_by_another_payment_of_the_same_bill (the earlier payment's own
  $52.77 read as $0 on the earlier code).

Checked, no change needed: a person's Done, Paid, Lost, Hidden or Started wins in states._decide before P3's and P4's
automatic done; P4's items made again include a person's Started or Appealed ones, whose status still wins; the
dashboard's copy shows the stored state (story._state_of), so rules reading keyed EMA columns it drops do not change what
the pages show; every new except calls runlog.caught; no SQL newer than SQLite 3.40. One known difference, left as it is:
P6's detection reads only a person's events in RemitWatch, while states also reads EMA's and the A/R's work since the
denial. For an item with such work, states and closes_on keep the corrected-claim window (states.windows adds it back),
so the item stays listed by its work; only the detection's deadline sentence leaves the corrected route out.

## The independent check (3 Dec): three findings, each mended (3974c15, 9082af0, f6683a6)

Every finding was real. Each mend has a failing test first (invented data; the file store and the compact image),
failing on 087a0d2 for the reason the check found, then was broken on purpose and seen to fail, then restored exactly
(the file copied back, git diff compared with the saved patch). Tests: the test_m1_*, test_m2_* and test_m3_* tests at the
end of tests/test_sweep_fix2.py.

1. Blocking. P5 and P6 took work off Work now that the release keeps there. stakes.decide runs before the release's
   later rules in states._decide (states.settled_in_ema, then the note that says paid), and P6's guard read only work.
   A late filing (CO-29) or a missing authorization (CO-197) leaves the service on the practice, so what the patient paid
   for it may be owed back ('appeal it, or refund the patient', patient_paid_co); a note read as paid is checked in EMA
   first (note_says_paid). Mend: stakes.money_or_paid_note. _filed_late and _auth_window_closed close nothing where
   settled_in_ema finds money on EMA's line (insurance money, a share a later answer put on the patient, the patient's
   payment) or a note says the payer paid since the answer; the release's own rules then decide, as on 762a7e1. The
   release's own 837 route of _filed_late had the same gap (an 837 sent late plus the patient's payment was expired on
   762a7e1 too): the guard sits at the top of _filed_late, so it closes that gap as well. The check's three probes, as
   tests: the P6 item with the patient's $180 or with a note read as paid; Anthem's whole-claim CO-29 with the patient's
   payment; and beside them VA's EMA denial (P5) with the patient's payment or a paid note, and UnitedHealthcare's 837
   route with the patient's payment. On the release's code the P6 and P5 probes pass (the release lists them), the 837
   route fails (the release's own gap), and the P5 note test fails at its control (the release has no P5). The drawer of
   the kept P6 items keeps the wording rules and offers the work (a refund, a check of EMA).
2. Blocking. P4: a newer answer of the claim by the payer did not bring the payment back. In the check's world the payer
   reversed the whole $150.00 and paid $77.23 again, so the add-on was taken back twice ($4.46 in hand against a final
   word of $77.23), and _claims_unposted still took the payment's own offset off the final word's gap: no item at all,
   C4 counting the $72.77 as offset_self. Mend: _claims_unposted drops the own offset on a bill the same payer processed
   again after the payment (a reversal, a new answer), so the release's rules judge it: $72.77 listed again. Not a newer
   answer: another company's answer of the same claims, or the same payment again on a paper check (_one_payment, as
   _final_word_gap reads it; found while writing the controls, its own failing test first: the copy listed $72.77). An
   item P4 closed as done (posted_net_of_own_offset) comes back to Work now with its $72.77 when the newer answer lands.
3. Minor. P6 closed an authorization denial whose own answer says the number on the claim was wrong for it, with "a
   corrected claim has nothing new to add". Mend: stakes.number_questioned (CARC 15; RARC M62, and N54, "claim
   information inconsistent with pre-certified/authorized services", which a corrected claim also fixes), read on the
   item's own reasons and remarks and every adjustment and remark of its remittance rows (the line's and the claim's), by
   auth_on_claim (the state) and detect._auth_on_every_send (the saved deadline). The spec listed 15 among the reasons;
   the rule still counts CO-15 as an authorization denial, it only keeps its corrected route. Tests: detection on both
   store kinds (listed until Dec 10, 2025, the deadline naming the corrected claim, as on the release); the state of an
   item saved with only the dispute window (as a run of P6 before the check saved it); the reading of the codes (case,
   lists, no code inside another, empty and malformed input).

Left as they are, for a later unit: the release's words for patient_paid_co ('appeal it, or refund the patient') still
offer an appeal where the late filing is proven, though the refund is the work (the words are in states.py, which the
other two builders change; the state is right). And P4 in a payment of several bills judges each bill alone: where the
payer answered one bill again since, the others keep their own offset, so the item names only the offset it counted
(the 835's own add-ons and PLB stay in its proof rows). On the private copy the rule matches one payment, of one claim.

## Tests run

- tests/test_sweep_fix2.py: 55 tests (the file store and the compact image for each), every new one failing on the release
  for the reason found first. 60 after the review (the three new tests above, two of them on both store kinds).
- The 80 existing test files that name the changed functions or signals (grep of tests/ for staff_writeoff, batch_days,
  SECONDARY_NOT_BILLED, unposted_remits, REMIT_NOT_POSTED, filed_late, the auth facts, windows, last_window, corrected_rule,
  deadline_basis, written_off_later, DENIED_AUTH, DENIED_TIMELY_FILING, EMA_DENIED ...), newest Python (3.13, SQLite 3.53)
  on 58a4b01: 4552 passed, 1 skipped. On 566a9ad in venv-newest and venv312 (SQLite 3.45): 4561 passed, 1 skipped; in
  venv311 (SQLite 3.40): 4267 passed, 100 skipped, and 88 failed with 88 errors, every one the AttributeError of a build
  with no Connection.serialize or deserialize (a store image; CLAUDE.md allows exactly these there).
- On the final code (9261b91), the same files plus five more that run detection or EMA's readers on both hosts
  (test_cloud, test_remitwatch, test_ema_ledger, test_ema_reports, test_fx_hosts): 86 files, one environment at a time.
  venv-newest (Python 3.13, SQLite 3.53, FastAPI 0.165, Starlette 1.10): 4808 passed, 1 skipped (the private-words scan,
  run on its own below). venv312 (Python 3.12.3, SQLite 3.45.1): 4808 passed, 1 skipped. venv311 (Python 3.11.1, SQLite
  3.40.0): 4471 passed, 100 skipped, 118 failed and 101 errors, all 219 the AttributeError of a build with no
  Connection.serialize or deserialize (read section by section from the log; test_cloud, test_hooks, test_hook_review,
  test_skin_subs and the like, and in this unit's file only the P1 test that loads the serverless image from bytes).
- tests/test_docs.py with REMITWATCH_PRIVATE_WORDS set to the private list kept outside the repository: 41 passed.
- No page, setting or doc changed: the node checks and .env.example are untouched.

## Measured on the private copy (world3, two cycles and the owner's 77600 rule, gold check)

The live release (762a7e1), measured the same way today: Work now 2,770 items, $298,955.19 (sort value $140,935.57); gold:
RIGHT left 68, WRONG still listed 91. (The figures of 2,757 items and 86 wrong in the handoff were measured just before the
no-dollar-floor commit: 5 wrong $1.50 J-code lines, cluster denia:C, are listed again on the release itself.)

This unit's final code (9261b91, after the review's two fixes; measured again on 3 Dec, and the release measured again
beside it, 2,770 items and the same gold line as above): Work now 2,705 items, $288,847.98 (sort value $139,377.00), as
on c537bfe: the review's fixes move nothing on this copy (its Production files are exports by service year, and C4's
figures are unchanged: offset_self 1, $72.77; not posted 23, $16,051.99; short 9, $1,528.92). Gold: RIGHT left 68, the same 68 items as the live release's; RIGHT kept
266; WRONG still listed 87, WRONG gone 636 (4 more wrong items off the list than the release: the add-on taken back, C02;
the PR-187 pair, C21; one $1.50 J-code written off whole, denia:C); AMOUNT_OFF left 13 (unchanged). Joined: the same 43 as
the release. Against the release's own list: 65 items left, every one by this unit's rules, and none joined.

Per pattern, items moved off the live release's list (by signal, against the release's own measure) and the items each
rule decided in all (counts only; finding ids compared privately, the same on 9261b91 as on c537bfe):
- P1 clean-up read as a person's decision: 37 moved, $3,580.52 (27 Humana MA DENIED_MISSING_MODIFIER, 9 Humana MA EM_BUNDLED_MOD57_MAJOR,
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
