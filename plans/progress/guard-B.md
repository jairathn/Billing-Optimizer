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
