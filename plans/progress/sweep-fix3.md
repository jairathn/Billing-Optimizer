# Sweep fix 3: already-handled items the rules missed (progress)

Brief: the sweep of every listed item (December 2026) found patterns of items on the billers' Work now list that were
already worked, paid or settled. This unit builds seven of them (the spec's A, B, D, P2, P3, P4, P5). Branch
`wip/sweep-fix-3` from 762a7e1 (the live release). Not pushed. Rules: CLAUDE.md. Two other builders work other patterns
on wip/sweep-fix and wip/sweep-fix-2; this unit keeps to the functions its specs name.

Tests: tests/test_sweep_fix3.py (invented data, every test on the server's file store and the compact in-memory image).

## A. A second payer's takeback EMA never posted, hidden by the first payer's own reversal

The rule (remitwatch/states.py):
- `plb_unbooked`: a PLB (WO or 72) naming the claim is booked in EMA when a negative insurer posting on the item's EMA
  claims (any line of them: `_ema`'s new `link_negs`) matches its amount within a cent, alone, summed by posting day, or
  all together. EMA books one takeback as several rows of one day, over several lines.
- `plb_unposted` (new), payer company by company: a PLB on a check that carries that company's own reversal of the claim
  is the reversal's recoupment; on its other checks it is the negative balance a reversal carried forward (FB), recouped
  later and often in parts, as far as the company's reversals took back; a negative PLB gives money back and nets against
  its takebacks. Another company's reversal never accounts for a PLB.
- `unposted_takebacks` counts the reversal gaps as before and `plb_unposted`'s PLBs (no more blanket suppression when any
  reversal is on file). `credit_unposted_takeback` carries proof rows (`takeback_rows`: each takeback, the same payer's
  835 payments, EMA's credit and its report's day). story.py's balance line reads `plb_unposted` too.

Deviation from the spec, with the evidence: the spec pairs a PLB with a reversal only on the same check. On the private
copy that narrow rule moved 12 more credits ($3,907) to "post the takeback" that are not: Medicare (and one UHC plan)
reversed on one check, EMA posted the reversal, the check's negative balance was carried forward (PLB FB) and recouped on
later checks in two or three WO installments adding up to the reversal. Those installments are the reversal's own money.
The company-by-company absorption keeps them out; the controls test it.

Tests: the pattern (fails on 762a7e1), the same-check control, the later-check recoupment control, a takeback given back
(negative PLB), a forwarded balance recouped in parts, four EMA rows on one day, and the item leaving when EMA posts it.
Break checks (each restored exactly, `cmp` against the kept file): the old blanket suppression fails the pattern test;
the narrow same-check rule fails both forwarded-balance controls; no netting fails the given-back control; no per-day
sums fails the four-rows test.

States on the release's run store (read-only, the release's code against this branch's, CREDIT_BALANCE Work now items):
14 move from credit_refund to credit_unposted_takeback ($1,602.27 listed; 13 beside another company's reversal, 1 whose
reversal lines carry no amounts so its PLB is the real takeback); 17 credit_refund items are resized smaller ($436.35);
1 moves back to credit_refund ($36.45: EMA posted its takeback as four rows on one day). None of the 15 moved is in the
gold review; the two gold RIGHT credits the spec names stay credit_refund, sized at what is left.

## P3. A reversal filed under another payer group of the same company

The rule (remitwatch/states.py `_pair_reversals`, remitwatch/results.py `_pair_group`, alike): a reversal's candidate
also counts, whatever its payer group, when it carries the reversal's own non-empty payer claim number (CLP07) and claim
id, with the same code and charge (`states._same_claim_number`). Among candidates, after the received date, the mirrored
reasons and the opposite payment, an answer dated before the reversal beats one on the reversal's own remittance, then
the same group. Detect's ledger already pairs money reversals across UMR and Wausau by the claim number within one
company (LEDGER_COMPANIES); these reversals took no money, so the ledger is unchanged.

With the right pairing the old PI-B10 answer is reversed and the existing proof closes the item: the payer reversed the
denial and reprocessed it to the patient's deductible, EMA shows the patient paid (done, moved_to_patient, its 835 proof
row). On one same-day edge the sibling rule paid_by_patient_after_first_payer closes it (done, settled by the patient).

Tests: the pairing in states and in Results (fails on 762a7e1), an earlier answer beating the new answer on the
reversal's own remittance (PI-B10 again), controls (another claim number, another claim id), the full run (fails on
762a7e1), edges (the same day, two reversals of one claim number), controls (a new PI-B10 answer, another claim number:
still 'appeal it, or refund the patient'). Break checks: dropping the claim-number candidacy (states: 8 failures; Results:
2) and the old score order (states: 1; Results: 1), each restored exactly.

States on the release's run store (all 3,222 Work now items, read-only, release code against this branch's): 7
EM_BUNDLED_MOD25 move from patient_paid_co to done (moved_to_patient), $0.00 shortfall; no other Work now item changes
for P3. None of the 7 is in the gold review.

## D. A crossover payer's answer kept open after Medicare's own final $0 denial

The rule (remitwatch/states.py `crossover_moot`, called in `_decide` before the work block): when the only work on the
item is Medicare's own crossover, traditional Medicare's own newest answer on the service paid nothing and denied it as
filed too late (CO-29), no Medicare payment of the service still stands, the payer it crossed the claim over to paid
nothing since, and every window has closed (past_all): expired, with Medicare's CO-29 answer (and the day it received the
claim), the other payer's newest answer and Medicare's closed window as proof rows. While a window is open the release
already works it as Medicare's own denial (medicare_open), unchanged.

Deviation from the spec, with the evidence: the spec's condition is any $0 Medicare denial. That contradicts the owner's
29 Nov rule (K6): a supplement's answer with a reason of its own after a Medicare denial for another reason (medical
necessity, a records review) is still worked while its own window is open; 22 existing tests in tests/test_guard_a.py and
tests/test_medicare_window*.py failed under the spec's wide condition. Medicare allows nothing on a claim filed late, so no
supplement can owe on it: the rule is kept to CO-29, which is both of the pattern's items.

Tests: the pattern (fails on 762a7e1: work_answered), controls: Medicare paid the service again on a newer claim; a
Medicare payment that still stands (crossover_moot refuses); Medicare's window still open (medicare_open); a CO-50
denial whose supplement answered with its own reason (work_answered, the 29 Nov rule). Break checks: the rule off fails the
pattern; ignoring Medicare's standing payment fails that control; any denial instead of CO-29 fails the CO-50 control.

States on the release's run store (all Work now items, read-only): the 2 DENIED_TIMELY_FILING items move from
work_answered to expired ($856.73), both judged wrongly listed (W) in the gold review. No other Work now item changes.

## P5. A denial sized at the payer's rate when its own reversed answer put the service on the deductible

The rule (remitwatch/states.py `reversed_share` and `_reversed_share_state`, read in `_decide` just before guard A's
chain): for every service of a denial, the payer's own earlier answer of the same claim (the same claim id and payer
claim number), on or before this answer, since reversed, allowed the service and put all of it on the patient's
deductible, coinsurance or copay, paying $0; no later standing answer of that payer pays the service; no payment came
beside the reversal. The payer owes nothing for the service. Done, payer_share_was_patients (proof rows: the reversed
answers with their PR amounts, the reversals, EMA's line), when EMA shows nothing open and the patient's money covers the
share, or a person took the share off after the payer's answer (guard A's staff write-off takes it first, for the owner's
list; else EMA's own reading of a later write-off), or the plan is Medicaid. Else work_now, bill_patient, appeal_block
'patient_share', and detect's `_set_states` sizes the item at the share left (`size_cents`), never the payer's rate. A
share EMA's posting rule wrote off with the answer, nobody's decision, is still the patient's to bill. Work or a decision
on file after the answer holds the item as work in flight. (The first build closed any line with nothing open and did
not read the work on file: corrected in follow-up 2 below.)

Deviation from the spec, with the evidence: a coordination-of-benefits denial (CO-22) is left out. The money review's C13
(tests/test_story.py, test_a_coordination_of_benefits_denial_is_a_task_to_find_the_first_payer) is this very shape and
says finding the plan that pays first is a task of its own, whatever EMA shows (settled_in_ema holds the same). It
failed under the spec's rule. So the two UnitedHealthcare CO-22 items of the six stay listed, though the gold review
marks them wrongly listed: a question for the owner (should a reversed deductible answer settle a COB denial?).

Tests: the pattern (fails on 762a7e1: open), the share still open in EMA (bill_patient at $98.00, never $150.00),
controls (the first answer paid $50.00; part of it not covered, PR-96; no reversal: applied_to_patient_share; another
claim number; a CO-22 denial), what brings it back (a later payment). Break checks: the rule unwired; the sizing hook off;
no reversal required (the standing control fails); no claim-number match; not all on the patient's share (the PR-96
control); no COB exclusion (the CO-22 control). Each restored exactly.

States on the release's run store (all Work now items, read-only), before the CO-22 exclusion: 6 items (the spec's
six): 5 done ($991.65), 1 bill_patient ($53.72); 3 judged wrongly listed in gold, 3 not reviewed. With the exclusion the
two UHC CO-22 items (gold W, $146.22) stay listed: 4 move.

## P2. A credit made by joining patient money to a claim line whose charge was posted off the claim's link

The rule: remitwatch/ema_ledger.py's Part A sums, beside the patient's money posted off the claim's link (link NULL,
patient side), the charge those postings carry, and joins it to the one claim line of the patient's day and code as a
new ema_lines column `pat_charge_joined` (when the join is to one line). The line's charges and balance are unchanged.
remitwatch/states.py `credit_off_claim`, read first in the CREDIT_BALANCE branch: every credit line holds no charge, no
insurer money and no write-down, its patient money is joined to it alone (pat_join 'one'), the postings off the link
carry the charge and net to $0 (charge = patient paid + patient adjustments), and either no cash was paid or the payer's
standing 835 answer put at least the patient's payment on the patient (PR, never PR-22): done, credit_settled_off_claim,
with the postings off the link, the 835's PR answers as proof rows. `ema_ledger.KEEP_RULE` goes from "2" to "3" so every
store (Vercel's through `behind()`) is summarized once more on release and the new column is filled.

Deviation from the spec, with the evidence: the spec's root fix joins the charge into every line's charges and balance.
On the private copy the wider shape (a zero-charge link, all patient money joined, the group netting to $0) is 37 links,
and the spec itself says 30 of them must stay listed (patients who paid for a CO denial or a PR-22 hold may be owed a
refund), two of them judged RIGHT in gold; the root fix would have erased all 37 credits at the source. The new column
keeps every balance as it was and lets the rule pick the 7.

Tests: the pattern on a leap-day service (fails on 762a7e1: listed as 'fix the posting'); controls (a CO-97 denial; PR-22
only; a group netting to -$50.00; a second EMA claim of the same patient, day and codes: nothing joined); a store
summarized under keep rule 2 is summarized again once and the column is filled. Break checks: the rule off; no PR check
(the CO-97 and PR-22 controls fail); no net-to-zero check; the ledger not carrying the charge; keep rule left at 2. Each
restored exactly.

## P4. MPPR_EXCESS paid at the policy share of the plan product's own full rate

The rule (remitwatch/detect.py `_own_product_share`, read before both MPPR_EXCESS emits of `run_line_rules`: the claim's
own ranking and the day's ranking across claims): the allowed amount over the policy share matches, within 2 cents, an
amount that the same payer id, filing indicator, contract class and service year allowed in full for the code on 10 or
more standing one-unit lines (the claim's first or only procedure), and that amount is 80 to 100 percent of the
yardstick. Then no item: retired with the counter mppr_own_product_rate (and mppr_own_product_rate_cents), so an item an
earlier run listed leaves by the route the self-check knows (a worked one stays, as every retired route keeps it).

Not built: the spec's second half (when the 835 names no clinician, take the tier from the 837 before choosing the
yardstick). All six items are settled by the product rule; the tier fill would also move the UNDERPAID_VS_OWN_RATE and
PROVIDER_RATE_GAP yardsticks (the spec's own risk), and detect already reads the 837's PA/NP for underpayments
(_tier_from_837, _paid_np_rate_by_837). Left for a unit that can re-measure those signals.

Tests: the pattern (fails on 762a7e1: $4.60 'short'); controls (allowed 25%, the product's half rate on 30 lines: under
80% of the yardstick; only 3 lines at the product's rate; another contract class). Break checks: the rule off; no 80-100%
band (the 25% control fails); no 10-line minimum; no contract class in the key. Each restored exactly.

Real data (the spec's sweep, release run store): 6 MPPR_EXCESS items match (5 of 17000, 1 of 69100; the product rate on
11 to 371 lines, 84% of the yardstick); the 7th (gold RIGHT, 25%) matches only the product's half rate, 42% of the
yardstick, and stays.

## B. A second payer's denial priced at its own primary rate when the first payer's payment is in EMA only

The rule (remitwatch/states.py `second_payer_share` and `_second_payer_share_state`, read after P5's in `_decide`): the
item's payer answered this bill as second payer on its own 835 (claim status 2 or 20, or a corrected priority payer it
named: `_r835` now reads claims.corrected_payer_name), EMA's primary for the lines is another company that paid first,
its payment known only from EMA (posted before the denial under a check no 835 carries; payments on 835s stay with the
archive's other_payer_paid_first), and the second payer has not paid or put the service on the patient since. The share
the first payer left = EMA's charges less its payments, less the write-downs posted under its name before this answer,
less what the patient paid. Nothing left: done (second_payer_share_none). Else work now, rule second_payer_share, route
corrected ("Send <payer> the claim again with <first payer>'s EOB attached"), sized at that share: detect's `_set_states`
stores the state's `size_cents` whatever rule then decides the state (P5's and this one's). Work or a decision on file
after the denial (the corrected claim sent, a note) holds the item as work in flight, at the share (follow-up 2 below).
Past every window the usual expiry decides. Proof rows: the second payer's processing as second payer, EMA's first-payer
payment row.

A limit to know: EMA keeps write-downs by reason code, not by payer (ema_line_reasons), so a write-down the second payer
posted under the first payer's own reason code counts as the first payer's and makes the share read smaller (never
larger than what EMA shows of the charge).

Tests: the pattern (fails on 762a7e1: $261.65 at the second payer's own rates; now $48.05, route corrected); controls:
the payer is EMA's primary and answered as primary; the first payer's payment on an 835; the second payer paid its share
since. Break checks: the rule off; the 'paid since' check off (that control fails); the sizing hook off (this and P5's
sizing tests fail). Dropping the 'payment known only from EMA' condition is not caught by a test: in the test world a
first payment on an 835 closes the claim earlier as paid elsewhere; on the release's run store the gold RIGHT item of
this kind (a payment on an 835) is untouched by the rule.

States on the release's run store (all Work now items, read-only): 1 CLAIM_DENIED_UNPAID moves from open to
second_payer_share ($234.28 listed; stays on Work now, resized to the share). The spec counted 2; the other did not meet
every condition here.

## The measurement (private copy of world3, two server cycles with the owner's 77600 rule between them, aggregates only)

`bash w3tools/measure.sh` on this branch (cef8d42), the copy deleted after (the tools do not delete it).

Gold line: `{'WRONG gone': 635, 'RIGHT kept': 266, 'UNSURE listed': 59, 'UNSURE gone': 27, 'WRONG still listed': 88,
'RIGHT left': 68, 'AMOUNT_OFF still off': 23, 'AMOUNT_OFF now right': 21, 'AMOUNT_OFF left': 13}`. RIGHT left 68, the same
as the live release's 68: no RIGHT item leaves Work now by these fixes. Work now 2,745 items, $295,123.20 short, sort value
$140,250.16 (the release's measure: 2,757, $298,955.19, $140,935.57).

WRONG still listed 88 (the release's measure: 86): this branch takes three gold-WRONG items off (P5's one of cluster K7, D's
two of cluster denia:P); five $0 items of cluster denia:C are listed again by the release itself, not by this branch: its
"no dollar floor" (the owner's decision of 2 Dec, commit 2df20f2) lists them, as the release's own code on the release's
run store confirms (all five 'open'); the earlier measures predate that commit.

Per pattern, listed items moved (the release's run store against this measured store):

| pattern | moved | from | to |
|---|---|---|---|
| A | 14 ($1,602.27) | credit_refund | credit_unposted_takeback (still listed: post the takeback, $0 expected) |
| A | 1 ($36.45) | credit_unposted_takeback | credit_refund (its takeback is posted in EMA: four rows of one day) |
| P3 | 7 ($0.00 short; sort value about $241) | patient_paid_co | done, moved_to_patient |
| D | 2 ($856.73) | work_answered | expired |
| P5 | 3 ($845.43) | open | done, payer_share_was_patients |
| P5 | 1 ($53.72) | open | bill_patient (still listed, the patient's share) |
| P2 | 9 ($1,996.11 of credits) | credit_refund (4), credit_posting_gap (5) | done, credit_settled_off_claim |
| P4 | 6 ($29.15) | MPPR_EXCESS open | not raised (retired: mppr_own_product_rate) |
| B | 1 ($234.28 listed) | open | second_payer_share (still listed, sized at the share the first payer left) |

Left Work now by this branch: 27 items (P3 7, D 2, P5 3, P2 9, P4 6). Still listed with the right work and size: A's 14
(posting fixes), P5's 1 and B's 1. None of the items that left is gold RIGHT or AMOUNT_OFF.

Run health: no error steps; the keep-rule bump re-summarized the ledger once (cycle 1: 25 s, 105 MB peak), not again in
cycle 2; detection's peak memory 1.41 GB (the release's 1.41 GB).

## Follow-up: the next step a person reads for P5 and B (found reading the whole diff before the suites)

What was wrong: the states were right, but the item's panel (remitwatch/story.py) said something else.

- P5's bill_patient: the panel read "Bill the patient $0", its step "Put $0 on the patient's next statement", worth $0
  "a Medicaid member is not billed beyond the plan's copay". The bill-the-patient step reads the share from a standing
  835 answer (states.paid_proof), and P5's share is on an answer the payer reversed. Now the state keeps what the step
  names (res['reversed_share']) and the panel says "Bill the patient $98.00: <payer>'s own first answer allowed $98.00
  and put all of it on the patient's deductible; it reversed that answer ...", with the step to take the rest of EMA's
  open balance off (the first answer's contractual reduction) before the bill, worth the share.
- A Medicaid plan's member is never billed beyond the plan's copay (the existing bill-the-patient step says so), so P5
  never makes a Medicaid item a bill to the patient: today's rules decide it (done still applies when EMA shows nothing
  open).
- B's corrected claim: the panel read the generic "Correct the claim as the reason and remark codes say ... frequency
  7", worth "the payer's usual rate for the code less what it paid". Now it reads the spec's step, "Send <payer> the
  claim again with <first payer>'s EOB attached (it asked for the primary's payment information): <first payer> paid
  first ($122.52, posted in EMA only), and <payer> can owe only the share <first payer> left, $48.05", worth "the share
  the first payer left". A Medicare second payer keeps this step (not Medicare's own reopening wording).
- B only for a denial that asks for the first payer's payment information (states.PRIMARY_INFO_CARCS 22, 226, 252;
  PRIMARY_INFO_RARCS MA04, N4, N479, N706): a second payer's denial for a reason of its own (CO-50) is worked as that
  reason says, never "send the EOB".

- A's posting fix: the panel's steps were the ones for a reversal ("Post the reversal as the 835 shows it ... the
  reversed adjustments"), but A's takebacks are provider-level adjustments with no reversal of the claim on any 835. Now
  each such takeback is its own step: post the amount from that payer as a negative payment on the claim, under the
  check that took it back, as the 835's adjustment (WO or 72) names it. A reversal keeps today's steps. And a payer
  group ending in s reads "Medicare Supplement carriers' takeback", never "carriers's" (states._takeback_words).

Tests (failed before, pass now, both store kinds): the P5 bill_patient test checks the panel (action, steps, $98.00
worth, its basis); a Medicaid control; the B test checks the panel (the EOB step, $48.05 worth, "the share the first
payer left"); a CO-50 control; A's test checks the takeback's own step and the possessive, and A's same-check control
keeps the reversal's steps. Break checks, each restored exactly: the P5 step's dispatch off, the Medicaid guard off, the
B reason check off, the B step off, A's takeback step off, the possessive back to 's: each makes its test fail on both
store kinds.

Effect on the release's run store (read-only, all 3,222 Work now items): no state moves against the measured branch (the
P5 item still billed to the patient is not a Medicaid plan's; B's item is a CO-226 N706 denial). The measurement above
stands; the panel text is not part of the gold line.

A limit of A to know (read-only count on the release's run store, all 9,951 open items, counts only): the spec's rule
pairs a PLB with a reversal of the same company on the same check, and plb_unposted then lets that company's reversals
absorb its PLBs on other checks. 78 reversals there carry a same-check PLB and also have unposted PLBs of their company
on other checks. In none of them does the same-check PLB equal the reversal; in 26 the other-check PLBs equal the
reversal exactly, in 11 the two add up to it (a split recoupment). So the same-check PLB is not always the reversal's
recoupment. Only 1 of these is a Work now credit item (it stays listed as a refund to decide, as on the release). A rule
that sizes by amount (each reversal less its same-check PLBs, then the PLBs elsewhere against what is left) would read
them better; not built here.

## Follow-up 2: work on file holds the item; P5 closes only on the patient's money or a person's write-off

Two faults in this branch's own P5 and B rules (commits 800b118 and ccf0c78), each with a failing test first (invented
data, both store kinds):

- Work already on file. P5's bill-the-patient and B's send-the-claim-again were decided before the work the item already
  carries was read, so an item whose appeal or corrected claim EMA's A/R already shows went back on Work now asking for
  work that was done (the release holds such an item as work in flight). Now work or a decision on file after the answer
  (`states._work_seen`, Medicare's own crossover aside) hands the item to today's rules for work in flight, worth the share
  these rules size: detect's sizing hook reads `size_cents` whatever rule then decides the state (`states.SIZED_RULES` is
  gone).
- P5's done. The first build closed any denial whose EMA line showed nothing open. The spec closes it only when the
  patient's share was paid or taken off by a person. Now: done when the patient's money covers the share, when guard A's
  staff write-off takes a person's later write-off (the owner's list), or when EMA's own reading (ema_checks: written off
  after the day it posted the payer's answer) says a person took it off; a Medicaid line with nothing open stays done. A
  share EMA's posting rule wrote off with the answer, nobody's decision and no patient money, is still the patient's to
  bill (the owner's rule 2), and the step says to put the share back on the line first.
- The panel. An item P5 or B sized and work on file then held (an appeal or a corrected claim in flight) showed its worth
  right ($98.00, $48.05) under the default words "the payer's usual rate for the code less what it paid", which is not
  where the figure comes from. The next step now names the state's own size (`story.SIZE_BASIS`, keyed by the state's
  `size_by`) whenever the worth is that size.

Break checks, each restored exactly: either hold off; decisions not held; done on any closed line; the later write-off
reading off; no staff write-off call; the sizing hook gated by rule; the share-back step off; the size words off. Each
makes its test fail on both store kinds.

Not measured on its own: the measurement above is at cef8d42, before both follow-ups. The merged tip's measurement
(release 3 with this branch) is recorded in plans/HANDOFF.md.

## State at the takeover (3 Dec 2026)

The next session restored this branch from the owner's bundle. On its tip (af29b0b) `tests/test_sweep_fix3.py` passes on
python3 (100 tests). Merged onto main cee56ec (release 3, sweep fixes parts 1 and 2) as `wip/integ3`: no textual
conflicts; the four environments, an independent check and the measurement follow there.

## The merge onto release 3 and its first independent check (3 Dec 2026)

Merged onto main cee56ec as `wip/integ3` (no textual conflicts). Two reviewers, one verifier per finding, found 14
problems; `wip/sf3-mend` answers each (7dde087, 406b756, 862efdb, 934dee4):
- A1, A2: a remittance delivered twice is read once (the superseded copy's PLB rows are left out).
- B1, B2: a later write-off closes a P5 item only where guard A's own exits do not hold.
- B3, B6: the P5 and B block runs after guard A, the once rules and guard JLM, and steps aside when an A/R note says the
  claim was paid.
- A3 to A6, B4, B5, one rule: a CO or PI answer means the patient owes nothing under it. P5 bills the patient only while a
  standing PR answer puts the share on the patient, with exactly one EMA line, no insurance money posted, not Medicaid and
  more than $1 left. Under a standing CO or PI denial the item is worth the share and the work is the payer's. With no EMA
  line P5 steps aside and rule 8 decides: a visit the Production report covers is billed as decided, an uncovered one is
  can't check (tested both ways: a report that starts after the visit, and none on file).
- B7: B steps aside when the second payer's own payment is posted in EMA under a check no 835 carries.
- B8: B and P5 leave out a service billed again under another code, and the size counts it once.
The verifiers of A5, A6 and B6 to B8 stopped on the weekly usage limit and were not run again; each of those findings
has a reviewer's test that fails on the merge and passes on the mend.

## The second independent check, of the mend: V1 to V6 (fc448db)

One checker read the mend and wrote a failing test for each of six findings (`tests/test_verify_sf3_mend.py`, ported
with its builder). The rules now:
- V1: P5 is done when the patient's money covers the share, whatever EMA still shows open beyond it; the basis names
  the open amount ("take it off in EMA"), since the patient does not owe it.
- V2: an insurer's money on the line decides first. Done when insurance and the patient together cover the share;
  otherwise Work now, Check first (`settled_in_ema`, kind `reversed_share`): the next step names the insurer's money, the
  patient's and what is open, and asks which payer paid before the patient is billed any of the share. Never handed to
  rule 8.
- V3: the standing answer is read per service. Any service that stands on the practice makes the whole item the payer's
  work, sized at the whole share (`reversed_share_practice`); a bill needs every service on the patient.
- V4: a PR answer that names no plan (`referral_member` is "unclear") goes to rule 8's coverage check before any bill.
- V5: under an A/R note read as paid, P5 and B size the item only; the note's own state (`note_says_paid`) decides.
- V6: B7's guard counts only the second payer's EMA payments posted after its own denial.
Each fix was broken on purpose and its test failed, then restored (V5 twice: the size-only switch and the gate in
`_decide`; V5 runs for P5 under CO, P5 under PR and B). The related suites pass (`test_sweep_fix3`, `test_review_sf3_a`,
`test_review_sf3_B`, `test_verify_sf3_mend`).

Measured on a copy of world3 (two server cycles as measure.sh runs them, aggregates only): Work now 2,565 items
($279,107.39), the same as the mend before V1 to V6. Gold: RIGHT kept 263, RIGHT left 70, WRONG still listed 82, amounts
off now right 21, on the same items as the mend. Every count the run keeps (states, sizes, the EMA checks' counters) is
the same too: V1 to V6 move no item on world3. They close cases the reviewers built that this world does not hold.

Four environments on fc448db's code: Python 3.13 with SQLite 3.53: 7,634 passed, 29 skipped, 1 xfailed, nothing failed. The other three ran as two shards each; those runs stopped at the session's 30-minute limit after 88 to 99.5 percent of their tests, and the rest of each was run from the test file where it stopped (a few files ran twice). Newest libraries: 3,998 and 3,372 passed before the stop, 334 after, nothing failed. Python 3.12 with SQLite 3.45: 3,979 and 3,238 before, 51 and 476 after, nothing failed. Python 3.11.1 with SQLite 3.40.0: 314 failures and errors, every one a store image's Connection.serialize, which that build lacks (Vercel's has it); the 304 from before the stop were run again by id and failed the same way, the rest passed.

Open, for the owner or the next unit:
- Rule 8's words and size disagree on 9 Work now items (`bill_patient_denial`): the words say "bill the patient $X"
  where X is not the item's size (words $2,758.07 in all, sizes $1,244.07). The same 9 are on release 3 alone.
- Share or charge: under a standing PR answer with no EMA line on a covered visit, rule 8's words bill the charge while
  P5's size is the share (V4's items too). This release keeps the share as the stake; the owner decides.
- Under a note read as paid, a P5 item the patient's money already covers keeps the payer's rate as its size.
- B's share does not subtract a payment the second payer posted in EMA before its own denial (V6 kept to its finding).
- `states.taken_back_since` and paid_proof's PLB reading do not leave out a superseded copy's rows (older than this
  release; nothing measured here moves by it). Rule 8's K11 does not read EMA's insurance money (older).
