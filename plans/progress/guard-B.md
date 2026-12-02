# Guard unit B: what EMA posted, and payments found elsewhere

Branch wip/guard-B (from 52cf5eb). Clusters: wave 1 K8 and K9; wave 2a C02, C04 and C24 (the review of 2026-12-01).
Every change sits in its own helper with a short hook where it meets shared code, so the merges with guard-A (states.py),
guard-C (detect.py) and the others stay small.

## Commits

1. 411ea90 (an earlier run of this unit): C4 judges each claim, not the trace (`_claims_unposted`); a claim no payer
   answered that the patient paid is done (`patient_paid_no_answer`); a takeback to post ranks at $0.
2. defec26: an explained payment leaves Work now (the retire hook); the payer's final word guards the review's RIGHT
   checks; money paid too much waits, then is a refund (C04).
3. b5717ee: K9: NO_ANSWER's EMA search (re-keyed export charges counted once, UnitedHealthcare's Dual Complete plan,
   answered claims retired on purpose); a denied line EMA shows paid at its rank share; a B13 answer that finds the earlier
   payment; a service another Medicare contractor paid; c6_closed_no835 counts the checks no 835 carries (rule 3).
4. 7461317: one payment on two remittances the same day (a paper check and its EFT): EMA's postings under either copy count.
5. The commit after 29f53f6: the independent checker's three blocking problems (below): a paper check and the vendor's
   EFT of it a week later are one payment; the offset pairing removes both halves of what the claims explain; a repeat
   denial folds into its service before EMA's payment closes it.

## Per cluster

### Measurement (the private copy of main's run of 2026-11-24, one cycle of 7461317, gold_check.py)

- Work now: 4,454 items, sort value $1,323,754.98 before; 4,375 items, $1,304,616.41 after.
- Left Work now, 80: REMIT_NOT_POSTED 43 ($8,804.01), NO_ANSWER 31 ($4,250.75), DENIED_MEDICAL_NECESSITY 1 ($3,172.67),
  DENIED_MISSING_INFO 2 ($452.94), DENIED_MISSING_PRIMARY 1 ($443.14), DENIED_NONCOVERED 1 ($366.96), CODE_CHANGED 1 ($54.89).
  How: payments C4 now explains, retired on purpose (24 reviewed WRONG, 17 not reviewed); money paid too much waiting for
  the payer's takeback (3 WRONG); claims no payer answered that the patient paid (7 WRONG, 11 not reviewed); claims EMA
  shows answered, retired on purpose (2 WRONG, 9 not reviewed, 1 AMOUNT_OFF, below); denials paid elsewhere (another
  Medicare contractor 1, the rank share 3, the B13 answer 2).
- Joined, 1: a NO_ANSWER of $0.00 (a one-cent token charge from EMA's reports). It joined already in the first measurement
  of this session (411ea90 with the Dual Complete change), before this session's code; not traced further.
- Gold: WRONG gone 42 (8 at the start of this session), RIGHT left 0, AMOUNT_OFF left 1: a9c6d34e (NO_ANSWER, reviewed
  "right, $202.41"). Its evidence shows the review wrong: with the claim's own three lines (the exports had doubled them),
  the content bridge finds one EMA claim of its payer, Resolved/Paid, insurer paid $200.37, $0 open, after the send.
- C4's counts (meta ema:unposted): explained claim by claim 101 ($60,166.72); paid too much 17 ($1,603.48: 11 refund
  decisions on Work now ranked at $0, $1,429.07; 6 waiting for the takeback, $174.41); paid twice 8 ($1,276.77).
- Paid per EMA with the check in no 835 (c6_closed_no835): 5 closures, $634.56.

### K8: REMIT_NOT_POSTED when EMA did post the money (18 WRONG, $7,654.19): fixed (16 gone; 2 now refund decisions)
- Change: 411ea90 judged each claim; but every item stayed listed because the self-check's vanished check kept it (no route
  out). unposted_remits hands back the payments it judged and no longer lists ('gone'); the detector retires them
  ('unposted_explained'). One payment on two remittances the same day counts once (7461317).
- Tests: tests/test_guard_unposted_claims.py (11, from 411ea90; the paid-twice test now expects the overpaid item);
  tests/test_guard_b_ema_side.py: an explained payment leaves Work now (run before and after, both store kinds); a paper
  check and its EFT reversed since.
- Break check: retire removed, 2 failed; restored exactly.
- Left: 717da1c5 and 75b65486 (paid twice, EMA holding the other payment) are refund decisions ranked at $0 after 60
  days (owner question 1). The review read 717da1c5 as a first check voided and paid again: the 835s carry no void.

### K9: paid elsewhere (8 WRONG, $6,005.41): fixed (all 8 gone)
- 9a1f8332, 6aca8098: done, patient_paid_no_answer (411ea90).
- 76a31903, bad91875: a denied line its own payer then paid in EMA under a check no 835 carries closes at the payer's share
  for the line's rank (ema_checks._paid_at_rank: what the payer's own 835 paid for the line before, or 40% of the expected
  amount when the payer ranked it below another procedure it paid that day and EMA's line is closed).
- a11708ea: a B13 answer of the claim sent again closes on the payer's payment EMA shows (states.previously_paid).
- 6ac13f4f: another Medicare contractor paid the service as first payer (states.paid_by_another_contractor).
- 18550713: UnitedHealthcare Dual Complete is UHC Medicare Advantage (codes.PAYER_RULES); the answered claim is retired.
- 7f552fdb: two export layouts keyed one charge by two bill item ids, doubling the claim's content
  (detect._one_per_export); the answered claim is retired (the 837 pass and the exports' pass).
- Tests: tests/test_guard_paid_elsewhere.py (rank share x2, B13, other contractor, Dual Complete x2) and
  tests/test_guard_b_ema_side.py (export ids, a claim the exports list twice, the answered-claim retire). Edge cases: a
  leap day, a year end, another payer, a token payment, an open line, a reversed payment, a payment before the denial.
- Break checks: each of rank share, B13, other contractor, Dual Complete, one charge per export and the retire failed its
  tests when broken; every file restored exactly.

### C02: posted under other checks, recouped, reversed and repaid (8 WRONG examples, $751.51): fixed for 7
- Change: where the payer reversed the claim since, or the payment took money back, all EMA holds from the payer (under
  every processing's checks, a check no 835 carries, or none) must reach the payer's final word (_final_word_gap).
- RIGHT checks 753c3dba and 68ce5f85 stay listed (tests: a reversal EMA took back twice; a payment posted short beside its
  reprocessing's takeback). 51d8247d (reviewed WRONG) has the same shape as 753c3dba and stays listed with it (owner
  question 3).
- Left: d63b9851 ($72.77): EMA holds $77.23 of the payer's $150.00, the line closed; no other posting on file.
- Break check: the final word disabled, 4 failed; restored exactly.

### C04: money paid too much (6 WRONG, 2 UNSURE): partly fixed (2 wait, 4 are refund decisions at $0, 2 UNSURE stay)
- Change: a payment a person backed out under its own check with nothing left open, or the same lines paid twice with EMA
  holding the other payment, is never "post it": it waits 60 days for the payer's takeback (overpaid_wait), then is a
  refund to decide (overpaid_refund, route refund, ranked $0). With money still open on the claim, it stays a payment to
  post (dfb30f01 and 8347d1e5, both UNSURE, stay so).
- Tests: tests/test_guard_b_ema_side.py (backed out: waits, then a refund at $0; the control with money open; the rank).
- Break checks: overpaid state, backed out and the $0 rank each failed when broken; restored exactly.

### C24: NO_ANSWER while an unmapped EMA claim of the visit was paid (1 WRONG, $138.45): not fixed
- Two EMA claims carry the visit's content that day; one is tied to another bill. Leaving that one out chose the other,
  but the claim's 837 keeps no patient name and no 835 names the member, so nothing shows the survivor is this patient's:
  the existing guard (tests/test_fx_exports.py, a lone twin of another patient never answers a claim) failed, and the
  change was reverted. It needs the patient's identity from the 837 (its NM1 name or birth date) to choose safely.

### Suites
- The covering files (49, 2,571 tests) on python3; then the touched files again after the last changes (508 and 141).
- The unit's three test files in the four environments: 3.11.1 with SQLite 3.40.0, 3.12 with 3.45, the newest libraries,
  and python3 3.13 with 3.53: 57 passed in each. No page changed (no node checks).

## The independent checker of 2026-12-02: three blocking problems (the commit after 29f53f6)

### 1. A paper check's remittance and the vendor's EFT of it are one payment (C04, K8): fixed
- Cause: the paid-twice branch of `_claims_unposted` (dup = min(short - el, twice)) read a plan's paper-check remittance
  (CHK, deposit equal to the claims paid) and its payment vendor's EFT remittance of the same payment a week later (ACH,
  the same payer claim numbers, claim and line payments, no reversal, deposit lower by a 2.47% PLB CS fee naming no
  claim) as two payments. After 60 days the item told the biller to refund money the practice received once:
  75b65486, d95f40e7, 3368c5be, acf3bc72 ($678.42, Self-funded plan TPAs). Commit 7461317 had covered only the same-day
  copy, and only in `_final_word_gap`.
- Change: `ema_checks._one_payment`: two processings of one claim by one payer with the same payer claim number (CLP07),
  status and payment, one by paper check (CHK) and the other by EFT (ACH, BOP, FWT), at most 31 days apart
  (`COPY_DAYS`), with no reversal of the claim between them, are one payment. In the paid-twice loop such a match is
  'copy' (EMA holds the other remittance: paid once, explained, the item retired 'unposted_explained'), never 'twice';
  `_final_word_gap` counts such a copy once too. The summary counts them apart (`copy_n`, `copy_cents`).
- Tests (tests/test_guard_b_ema_side.py, both store kinds): the paper check listed to post before the EFT arrives, then
  no item at all once EMA holds the EFT (not waiting, not a refund), retired on purpose; the control: the same claim
  numbers paid on two EFTs stay paid twice. tests/test_guard_unposted_claims.py's paid-twice test now gives the second
  payment new claim numbers (a second adjudication, which is what paid twice means); its expectations are unchanged.
- Break check: `_one_payment` always false: the copy test failed (2); restored exactly.
- Left: four payments still read as paid twice (4, $598.35), each an EFT paid again on another EFT, none a paper check:
  717da1c5, 718b7b95 (both reviewed WRONG; the review's C04 asks for an owner's refund list), 3e3e830d and one of
  $13.84. They stay refund decisions ranked at $0 (owner question 1).

### 2. The offset pairing removes both halves of what the claims explain (K8): fixed
- Cause: after the claim-by-claim check, a payment the claims explained (584477aa: $76.52 taken back by two later
  reversals) no longer absorbed the over-postings those reversals caused (EMA left them out: two payments $38.26 over),
  so the 60-day pairing gave them to the nearest payment of the payer that really is unposted: 4b099323 fell from $364.00
  (the review's amount) to $287.48 (it was $325.74 at 52cf5eb, where the pairing was already wrong by one of them).
- Change: `_offset_touches`: an over-posting touches a short payment when both carry claims of one bill (the one took back
  what the other paid) or EMA holds money on the over's bill under the short's check (EMA posted the takeback under that
  number). An over-posting first meets what the claims explained of the payments it touches (both halves of one story
  removed together); only the rest is offered to the others, the payments it touches first, then the nearest.
- Tests: an over-posting the claims explain (a reversal EMA left out) and a takeback EMA posted under a later payment's
  check: in both a third, unposted payment of $364.00 stays listed for all of it (both failed at 29f53f6 with $325.74
  and $318.29).
- Break checks: no explained consumption, and no touches: both tests failed each time; restored exactly.

### 3. A repeat denial folds into its service before EMA's payment closes it (K9): fixed
- Cause: the rank-share closure (paid_in_ema) closed repeat denials of one service (de72f6fd, 16f83a65 beside 6c0787df)
  before archive_rules.hook_fold folded them; hook_fold keeps an item closed in between, so three closures of one
  service on one payment were saved.
- Change: `ema_checks.waiting_to_fold(det)`: the folds the archive's rules found this run whose carrier is listed and
  whose item no person worked; `paid_in_ema(folding=...)` leaves them out, so the carrier is judged for the service and
  the repeat folds into it. detect.run_ema_outcomes passes them (one guarded step, one argument).
- Test: a 17110 denied twice a week apart, then paid in EMA under a check no 835 carries: one closed item for the
  service, the earlier denial folded into it (failed at 29f53f6: two resolved items).
- Break check: the skip removed: the test failed (2); restored exactly.

### Measurement (the private copy of main's run of 2026-11-24, one cycle of the fixed tree, gold_check.py)
- Work now: 4,454 items, sort value $1,323,754.98 before; 4,372 items, $1,304,697.71 after (7461317: 4,375, $1,304,616.41).
- Left 84 (80 at 7461317): REMIT_NOT_POSTED 47 ($9,482.43: the 43 before and the four copies, $678.42), NO_ANSWER 31
  ($4,250.75), DENIED_MEDICAL_NECESSITY 1 ($3,172.67), DENIED_MISSING_INFO 2 ($452.94), DENIED_MISSING_PRIMARY 1
  ($443.14), DENIED_NONCOVERED 1 ($366.96), CODE_CHANGED 1 ($54.89).
- Joined 2: the NO_ANSWER of $0.00 (as before), and a REMIT_NOT_POSTED of $4.78 (112cee2b, not reviewed): a payment of
  $35.43 whose claims EMA holds nothing for. The base run offset all of it against two over-postings of the payer that
  touch none of its bills; one of them (a takeback EMA posted under a later payment's check) now meets its own other half,
  so $4.78 is listed. The other $30.65 is still offset by the 60-day pairing against a takeback EMA left out.
- Changed: 4b099323 $325.74 -> $364.00, the review's amount (gold: AMOUNT_OFF now right). The other changed amounts are
  the earlier commits' (d63b9851, e327ef03 by the claim check, the same under 29f53f6; the refund decisions ranked $0).
- Gold: WRONG gone 45 (42 at 7461317: 75b65486, d95f40e7, 3368c5be joined them), RIGHT left 0, AMOUNT_OFF now right 5,
  AMOUNT_OFF left 1 (a9c6d34e, as before: the evidence shows the review wrong, above). This unit's WRONG still listed:
  K8 1 and C04 2 (refund decisions ranked $0: 717da1c5, 718b7b95, f4cbfd05), C02 1 (d63b9851, $72.77), C24 1 ($138.45).
- C4's counts (meta ema:unposted): explained claim by claim 101 ($60,166.72); one payment on two remittances 4
  ($678.42); paid twice 4 ($598.35); paid too much 13 ($925.06); offsets 3 ($144.11; 26, $51,165.02 in the base run).
- Resolved items carrying a fold decision: 0 (2 at 29f53f6). 6c0787df is closed once for its service; its two repeats
  folded into it and were not saved.

### Suites
- The covering files (20 files, 1,581 tests) on python3 3.13 with SQLite 3.53: all passed. The fold hook then became a
  guarded EMA step; the unit's files with test_ema_wiring, test_archive_rules, test_ema_checks and test_fx_ema ran again
  on the final code: 485 passed.
- The unit's three files in 3.11.1 with SQLite 3.40.0, 3.12.3 with 3.45.1 and the newest libraries (3.13.18 with 3.53.1):
  67 passed in each. No page changed (no node checks). The new SQL (_offset_touches) is plain joins.

### Left for later (code, not the owner's)
- The 60-day pairing still offers an over-posting's unexplained rest to a payment it touches nowhere (112cee2b's $30.65),
  and it never pairs a payment with an over-posting of the same day (`_days(...) or 999` reads 0 days as none). Claim by
  claim, an over-posting could only answer for the bills it touches; that would list such payments in full.
- A payment the payer reversed on one 835 and paid again on a later one, with EMA holding only the first payment, would
  read as paid twice (the twice loop does not ask whether the first payment was taken back since). None in this data.

## Owner questions

1. C04: when a biller backs an overpayment out of EMA, is a refund always sent? The default built: a payment a person
   backed out (or the same lines paid twice with EMA holding the other payment) waits 60 days from the day it was known
   (`states.OVERPAID_WAIT_DAYS`) for the payer to take it back, then is listed as a refund to decide (rule
   `overpaid_refund`, route refund, ranked at $0). A refund record or the payer's takeback closes it; EMA's status never does.
2. K9 rank share: a denied line its payer then paid in EMA, ranked below another procedure it paid that day, closes at
   40% of what the line is expected to bring (`ema_checks.RANKED_SHARE`) with the line closed in EMA. If the payer ranked
   the procedures wrong (the review's 17313 beside 13121: the plan paid 13121 in full and 17313 at half), the difference
   is an underpayment for the ranking unit (guard-D) or the owner's rates, not this denial.
3. C02: the review judged two Anthem payments with the same shape differently (one RIGHT, one WRONG: each a payment EMA
   posted $80.95 short, reprocessed lower later, with a PLB of -$80.95 naming the claim). Both stay listed for $80.95;
   which reading of that PLB is right decides both.
4. One payment on two remittances (the checker of 2026-12-02): a plan's paper-check remittance and its payment vendor's
   EFT remittance of the same payment (same payer claim numbers and payments, no reversal, at most 31 days apart,
   `ema_checks.COPY_DAYS`) are read as one payment: no item, counted apart on the Data tab's figures (copy_n). The
   review's C04 asked to list them for the owner to confirm a refund. If the practice could have deposited both the paper
   check and the EFT, say so: they would then be refund decisions like the payments paid twice.
