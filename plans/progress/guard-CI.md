# Guard unit CI: each dollar listed once (takebacks, one item per bill, credits and denials)

Branch wip/guard-CI (from dcc7194, wip/integ). Clusters: wave 1 K10, K15 and the -59 twin (K4); wave 2a cluster:denials F
and Q, cluster:ema-side C03, C10 and C12, cluster:coding K16 (the review of 1 and 2 Dec 2026).

Where the code is: `remitwatch/once.py` holds every rule of this unit. Small hooks elsewhere, each commented:
`detect._taken_back_items` and the PLB WO listing in `detect.run_aggregate_rules` keep the netting on the TAKEBACK
item's evidence (`netted`); `detect._emit_taken_back` takes it; `detect.later_payment` counts the -59 twin
(`once.twin_paid`); `detect._set_states` runs the cross-item pass (`once.listed_once`, with the store for the per-line
pass) right after `states.states_of`; `detect.run_credit_balances` sizes a credit from the 835s (`once.credit_by_835`,
kept on the item's evidence as `by_835`); `states._decide`'s fee branch decides a TAKEBACK (`once.takeback_settled`,
`once.second_share_correct`), its credit branch a credit the 835s sized (`once.credit_decided`, after the takebacks EMA
never posted), and after guard A's chain (`once.visit_paid_elsewhere`, `once.inside_global`); `selfcheck.expected_value`
ranks an item listed under another, and a credit that is only EMA's posting, at $0; `story` gives an item listed under
another no "the newest data would say" line, and a credit that is only EMA's posting its own step (fix the posting,
nobody is owed). The new state rule `credit_posting_gap` joins `credit_unposted_takeback` wherever that one is named
(the posting route, `selfcheck.POSTING_ONLY_RULES`, `archive_rules.OWED_BACK_RULES`, `states.SKIN_OWE_RULES`,
`api.ZERO_PAID_RULES`).

Commits, first run: 62dbb3f (K10, C12), 4de6bf7 (C10, F), d680793 (the -59 twin), 356018d (K16, K15 global period),
2f77e45 (K15 one item per bill), ca09cc0 (drawer checks), d1ed356 (two rules narrowed), 7bfd29c (a follow-up day for an
item listed under another), 8d828dc (README), 4957bde (test clinician numbers). Second run: 182b4f1 (Q, C10's decided
carrier, F for any item; tests/test_fx_people.py's superseded expectation), f94b134 (C03 sizing, C12 across bills),
2d2fbf3 and 7df397e (two more abstentions of the sizing, found by the measurement), dcc3c69 (a decided carrier is an
expired or settled one: a person's write-off in EMA is no answer, tests/test_gap_unseen.py), and this file. The mend after
the independent check of 2 Dec 2026 (below): cec774b (K10 netted per service, never per day; C03's patient share is every
PR amount, a refund never above EMA's credit), e177172 (each service a recoupment took needs a standing payment of its
own), 9cf1d54 (once.py in detect.RULE_FILES: a change to it re-analyses after a deploy), b293339 (found by measuring the
mend: a recode is tied to its claim by the reversal of its payment or by a corrected claim answered as a whole; EMA's books
alone never net a payment the 835s show paid once), and this file.

Tests: `tests/test_guard_ci.py` (82 tests: invented data, both store kinds through a detection run where the rule lives
in detection or in a state the run stores; the cross-item pass also on its own). Each test that fixes a cluster failed on
the code before its fix for the reason the cluster names, and passes now.

## Per cluster

| Cluster | Verdict | Change |
|---|---|---|
| K10 (5 WRONG) | fixed | a takeback is netted per service, never per day (`once.correction_net`, the mend of 2 Dec 2026): the code taken back, the code it was billed as, and the code that replaced it when the same claim was answered again recoded (`once.replaced_by`: by the same payer company, either with the payer's reversal of the claim, tied by the line it reverses or by the claim's payer claim number, the replacement in its remittance or under one of those numbers, or as a whole, a corrected claim carrying every other code the first answer had; exactly that code gone and one code new: 14301 paid again as 14021 or 14001). Another code's payment on the same bill and day never counts (a split claim's other payer claim number, a reprocessing that dropped or denied the code). The service was paid again, a payment of it still stands, and what stands is at least the payer's newest full payment of it after every reversal and recoupment (the 835s): done, `takeback_netted`, the netting as proof, the services and any recode named. A recoupment listing nets the services of the answer its reference names (pooled across them only: the ledger spreads one recoupment over the lines it names), each service with a standing payment of its own. Where the 835s on file net short, EMA's postings of each service's lines (at least one takeback posted, the newest full payment still held from that company, nothing open) are the proof, and the gap between EMA and the 835s is named in the item's words. Otherwise the takeback is work, or waits under the reprocessing's denial (C10) |
| C12 (1 WRONG, 2 UNSURE) | fixed | a second payer's share taken back after the first payer's newest standing answer of the code and day (on or before the takeback) paid nothing and left nothing on the patient (CO, OA or PI only): done, `second_share_taken_back_correctly`. A replacement of its own payment nets as K10. Netting by service across a void and its replacement (`once.person_net`, the second run): a takeback of one part of a service (-26, -TC or the whole) is netted across the same patient's other bills of that service by the same payer company (the same member id and name on the claims, read in memory only): billed whole on one bill and again in its parts on others, one full payment still standing (the newest whole payment, or the newest of each part together) means the takeback returned a duplicate (done, `takeback_netted`, the bills counted in the words). A part on two bills is two units and is never netted. When the whole payment was taken back too, nothing stands and both takebacks stay work (the reviewers' other reading; one decision for the service is not built) |
| C10 (4 WRONG, 1 UNSURE) | fixed | after every state is decided, an item beside a listed item carrying the same money on the same service waits under it (`once.listed_once`, rule `listed_under`, the kept item named, ranked $0, its follow-up day the kept item's or 30 days): a NO_ANSWER under the payer's denial of every code it lists (EMA_DENIED, or an 835 denial by the same payer company), or under the items its evidence names as carrying its remainder when nothing of its own is left, also when those were decided by the clock or the payer (77e83f2c: its remainder sits on a denial that expired before the review; it waits under it, the denial's state named, decided again every run; a remainder a person wrote off in EMA, accepted on the owner's list of staff write-offs, is no answer from the claim's payer and the claim stays work, as tests/test_gap_unseen.py has it); a TAKEBACK under the credit balance item of its service when EMA's line no longer holds the payment taken back; a TAKEBACK under the payer's denial of the service (its code or the code it was billed as) answered with the takeback or after it |
| F (5 WRONG) | fixed | an item whose state is the credit on its line (`credit_refund`, `patient_paid_co`) waits under the credit balance item of that line: a denial, and now any other item (an underpayment decided as the credit on its line, 17311 on the copy); a whole-claim denial is matched by the codes its evidence lists. The cluster asked for the denial decided alone (expired, else open); listed under the credit instead, it is counted once now, and when the credit leaves the lists the next run decides the denial alone (expired if its windows closed) |
| Q (1 WRONG, 1 UNSURE) | fixed (its WRONG was already off Work now at dcc7194) | the items still listed on one EMA line whose money together passes what the line can still be owed (the larger of its open balance and its charges less every payment: a balance EMA wrote off is still money a denial can recover) are one piece of work: newest answer first (then an answer over a claim nobody answered), each kept while the line still holds its money, the rest wait under the newest answer's item. Two answers to one unit (the claim's and its corrected claim's, kept apart by archive rule 7 because a biller had worked the first) are one item; two units of a code each denied once are two. On the copy before this pass: 16 EMA lines claimed $4,418.87 more than they could be owed (7 of them two units each denied once, which stay) |
| K15 (3 WRONG) | fixed for 2 | 3097fcfd: a wound drained or closed again (10140, 10180, 12020, 12021, 13160) inside the 10- or 90-day global period of a surgery the patient had paid, by any clinician, with no 78 or 79: done, `inside_global_period`, the period named. c24e9ef0: an older whole-claim denial (CLAIM_DENIED_UNPAID) of a bill and day whose codes the newest answer lists again waits under the newest (it had already expired at dcc7194). 2675a944 is not fixed (below) |
| -59 twin (5 WRONG in K4) | fixed | `detect.later_payment` counts a payment of the code on the claim's other line with a distinct-service modifier (59, XE, XS, XP, XU) in the same answer (`once.twin_paid`); the units check still needs every unit billed of the code paid |
| K16 (1 WRONG) | fixed | an office visit denied CO-97 or CO-18, no procedure that day on any of the patient's claims, while the same patient's visit of that day and rendering clinician was paid on another claim: done, `visit_paid_other_claim`, the paid line as proof, and where the denied level is higher the difference named (owed only if the note supports it; then correct the paid claim) |
| C03 (3 WRONG, 4 AMOUNT_OFF, 1 UNSURE) | sized and named; the WRONG stay listed as posting tasks (owner question 1) | `once.credit_by_835`: where every insurer dollar EMA holds on the claim is on an 835 (else today's sizing and words stand: a hand-keyed payment, CHAMPVA or Tricare with no 835), each payer company's processings of each service are netted (what its paying lines still hold after reversals and recoupments) against its newest answer (a copy's CO-18 or B13 denial is not one): more is its overpayment (paid twice, never taken back). The patient's share is every PR amount of the first payer's newest answer (a deductible, coinsurance or copay, and a service not covered: PR-96, 204, 27; the mend of 2 Dec 2026) less what second payers paid of it; the patient's payments above it are theirs, never sized above EMA's credit (the sizing abstains: today's sizing, the credit, stands). What is left of EMA's credit is EMA's own posting. Nothing owed back: `credit_posting_gap`, "EMA's postings differ from the 835s by $X. Fix the posting; nobody is owed", a posting task ranked $0, its own step in the drawer. Owed back: `credit_refund` sized at what is owed back, each part named, the posting part beside it. Abstains where a second payer paid above the share the first payer left (Medicaid's rule, owner question), no first payer's 835 answered a line, the 835s hold a reversal of the services, a payer paid other amounts or its newest answer is $0 beside a payment, money received above the first payer's allowed is not assigned (two payers paying one share), or a paying second payer reads the patient's share otherwise |

Every rule was broken on purpose and its tests seen to fail, then restored exactly (`git diff` clean). First run: the 835
netting (4 failed), the EMA netting (2), the second share (2), F (1), C10 takeback (3), C10 claim nobody answered (2),
one item per bill (1), the -59 twin (2), K16 (2), K15 global period (2), the drawer line for an item listed under
another (2), the follow-up day (3, against the code before 7bfd29c). Second run: C10's decided carrier (1), F for any
item (1), a whole-claim item's codes (1), the per-line pass (2), its cap with a written-off line (2), C03's payer
overpayment (2), its posting gap (2), its abstention on EMA money with no 835 (2), the detection hook (6), the same
payment twice (2), the reversal (2), the copy's denial (2), the drawer step (2), C12 across bills (2), a part on two
bills (2), unassigned money above the allowed (2), a second payer's own reading of the share (2), and the decided
carrier's states both ways (an accepted carrier: 1; an expired one left out: 1).

tests/test_fx_people.py: one expectation changed on purpose. Its 'denied' case (a second payer's takeback after the first
payer's standing CO-50 left nothing on the patient) was work ("fees"); the owner's rule of 2 Dec 2026 (C12) makes it a
correct recovery (done, `second_share_taken_back_correctly`). The test still asserts what it was written for (no bill to
the patient, no Billed the patient button) and keeps the case with no first payer's answer on file as the takeback's own
work. Nothing was skipped or deleted.

## The independent check of 2 Dec 2026 (the mend)

Two blocking problems, both confirmed with failing tests (invented data, both store kinds) before the fix:

1. K10 netted the whole service day, not the service. `full` was the newest processing's total and `net` every paying line
   of the bill's day from that payer company, so another code's payment closed a real takeback as "returned a duplicate
   payment" (the checker's probes: a split claim whose other payer claim number paid 11102 while 17311's payment was
   recouped or reversed; on the copy 37805959, 751b4848, 4c28e037, f63f5784). Fixed: netted per service (the code, the
   code it was billed as, the code that replaced it when the same claim was answered again recoded: `once.replaced_by`),
   a correction on the 835s required for both proofs (a service paid by two processings), a standing payment of each
   service, a service short on its own paid again, pooling only across a recoupment's own services, EMA's proof per
   service, and a recoupment listing netting the answer its reference names. Otherwise the takeback stays work, or waits
   under the reprocessing's denial (C10's rule is no longer pre-empted).
2. C03 counted only PR 1, 2, 3 and 187 as the patient's share and did not cap the patient's part at the credit, so a
   non-covered amount the patient paid (PR-96, 204, 27) read as an overpayment and was sized above EMA's credit. Fixed:
   every PR amount of the first payer's newest answer is the patient's share (and a second payer's own reading of it is
   read the same way), and a patient's refund the 835s read above EMA's credit abstains (today's sizing, the credit).

Tests added to tests/test_guard_ci.py (both store kinds unless noted): a recoupment of one split claim's payment, a
reversal of one split claim with nothing paying its code again (across a year end), a replacement that dropped the code
taken back (37805959's shape), PR-96 and PR-204 shares the patient paid (on a leap day), a refund the 835s read above
EMA's credit (across a year end), two direct tests of correction_net (a service paid once never covered by another
service's surplus; a service whose every payment was taken back never covered either), and, from the measurement below, a
recode whose reversal carries another payer claim number, a one-line recode tied to its claim only by the reversal of its
payment, a corrected claim answered after the recoupment with the code recoded, and EMA's books never netting alone a
payment the 835s show paid once. A last test keeps once.py among the files that version detection. Two K10 tests changed on purpose:
the corrected-claim recoupment now asserts the figures of the services it took ($922.78: 17311 and 14040) instead of the
day's ($1,000.34), and the EMA proof asserts each recoupment's own services (PC100's two, PC200's three). Nothing was
skipped or deleted.

Break checks (each restored exactly, the file's hash compared): the day pooled again (6 failed), no recode (2), the
recoupment's named answer ignored (4), a service paid once covered by pooling (1), a service with nothing standing
covered by pooling (1), the cost share only (4), no cap at the credit (2), once.py left out of the rule files (1), the
reversal tied by its payer claim number only (2), no corrected claim answered as a whole (2), EMA alone allowed to net
(2), a split answer allowed to join without the first answer's other codes (4).

## What is left, and why

- 2675a944 (K15): a NO_ANSWER whose second payer (a Medicaid plan) answered $0 on its own check, posted by EMA on an EMA
  claim the A/R does not tie to this bill. Reading that posting as the answer needs the patient's identity on the 837
  (guard B's C24 found the same limit); not built.
- C03's three WRONG items stay on Work now: two are now named as postings EMA made (`credit_posting_gap`, $0, "fix the
  posting; nobody is owed"), and they leave the billers' list only when the owner answers question 1. The third (4240,
  the patient's money after the payer reprocessed the deductible) needs the first payer's 835 of the reprocessing; where
  the 835s hold a reversal the sizing abstains on purpose (below).
- C03's sizing abstains wherever the 835s hold a reversal of the claim's services: the first measurement of the sizing
  (before the abstention) showed reversals sent with lines that carry no amounts, which made a reversed payment look like
  a second payment ($37.06 credits read as $52,410.11 owed back). Which payment stands after a reversal is K10's
  netting; joining it to the credit sizing is left.
- C12's two UNSURE items: netted across the bills when the whole payment still stands; when it was taken back too, both
  takebacks stay (one decision for the service, one item, is not built).

- K10 after the mend: a one-line claim recoded by a corrected claim with no reversal is not read as a replacement
  (nothing but a reversal ties a one-line answer to the one it replaces: a split claim's halves share the claim id), and
  two codes recoded at once are not netted (which replaced which is unknown): such a takeback stays work, visible. One
  shape on the copy (53a9e712) is the other way round: the code taken back was itself a corrected claim's recode of a
  repair already paid under the first code, and that first payment still stands; per service it reads as lost (expired,
  as in the original store) though the repair is paid once. A recoupment whose reference names no answer of the claim
  nets the lines the ledger applied it to.
- For the integrator: remitwatch/settled.py (guard A) is not in detect.RULE_FILES either (once.py now is, 9cf1d54), so a
  change to it alone leaves DETECT_VERSION as it was and neither host analyses again after a deploy.

## Owner questions (defaults built)

1. C03: should EMA posting corrections (a credit EMA's own postings made, nobody owed: `credit_posting_gap`) go to the
   billers' Work now or to a separate posting list? Default: Work now, ranked $0, named as a posting to fix.
4. C03: when Medicaid pays as second payer above the share the first payer left (up to its own allowed), is the amount
   above the member's copay an overpayment to refund, or Medicaid's to keep? Default: unchanged (the credit keeps
   today's sizing and words; the 835 sizing abstains).
2. K10: a takeback the 835s on file leave short, while EMA's postings hold the newest full payment with nothing open (a
   person reposted the takeback): default done, the gap named on the item. Should such a gap also go to the owner's list?
3. K16: the level difference when the higher visit was denied and the lower paid on another claim: default done, the
   difference named in the words, never listed.

## Suites

- The covering files (the 68 the first run listed, plus every file naming a credit, the cross-item pass or the posting
  rules: 83 files, 3,746 tests) on python3 3.13 with SQLite 3.53 after f94b134: 4 failed, all in
  tests/test_gap_unseen.py (a second payer's claim whose remainder a person wrote off): fixed by dcc3c69, then that file
  and tests/test_guard_ci.py again (130 passed). Before the second run's changes the same files showed only
  tests/test_fx_people.py's superseded expectation (fixed in 182b4f1). The 14 files touching the last changes (credits,
  the posting rules, the states, the drawer, takebacks, tests/test_fx_people.py) ran again on the final code: 1,301
  passed. tests/test_docs.py: 40 passed, 1 skipped.
- tests/test_guard_ci.py and tests/test_gap_unseen.py in the four environments on the final code: 130 passed on each
  (3.11.1 with SQLite 3.40.0, 3.12.3 with 3.45.1, the newest libraries, python3 3.13 with 3.53.1).
  tests/test_fx_people.py on 3.11.1 with SQLite 3.40.0: 9 failed, all "Connection has no attribute serialize" (a store
  image serialized: the allowed exception on that build), the same 9 as on dcc7194; 173 passed with test_guard_ci.py on
  3.12 with 3.45, the newest libraries and python3.
- No page changed: no node checks.
- The mend, on its final code (b293339): the covering files (every test file naming a takeback, a credit balance, a
  reversal or a recoupment, and tests/test_docs.py: 62 files) on python3 3.13 with SQLite 3.53: 827, 1,373 (1 skipped)
  and 1,306 passed, nothing failed. tests/test_guard_ci.py (82 tests) passed on each of the four environments (3.11.1
  with SQLite 3.40.0, 3.12.3 with 3.45.1, the newest libraries 3.13.18 with 3.53.1, python3). The takeback, credit and
  rule-version files (15 files, 510 tests) on 3.12.3 with SQLite 3.45.1: all passed; on 3.11.1 with SQLite 3.40.0 one
  failed, tests/test_payer_code_rules.py's serverless panel test, "Connection has no attribute serialize" (a store image
  serialized: the allowed exception on that build).

## Measurement after the mend (2 Dec 2026)

One cycle of the final code (b293339) on a fresh private copy (the backup API; the originals never changed), the gold
check with the owner's work left out, aggregates only; the copy deleted after. Against this unit's previous final
measurement (m5, 1d601ad, the code the checker read):

| | m5 (1d601ad) | mend (b293339) |
|---|---|---|
| Work now (billers' list) | 3,247 items, $453,673.40, sort value $220,122.76 | 3,251 items, $453,789.13, sort value $220,238.49 |
| WRONG gone / still listed | 403 / 320 | 403 / 320 |
| RIGHT left the list | 34 (the same 34 as the base) | 34 (the same 34) |
| AMOUNT_OFF now right / still off / left | 5 / 49 / 3 | 5 / 49 / 3 |

Every CHECK line of the gold check is the same, and wave 1's K10 stays at 0 WRONG listed (9faf72e2 and 4be6c1f6 netted as
recodes, 16b63b53, 88072937 and 4a227930 as recoupments of the answer each names). The 4 more Work now items ($115.73)
are takebacks the reviewers never saw whose own code was never paid again, back on the list as in the original store:
37805959 and 649d900e (99213 dropped or reprocessed to $0) and a second payer's two per-unit shares of 11301 taken back.

Takebacks: 29 netted ($10,190.88: 13 by the 835s, 16 by EMA's books), 9 of them recodes (14301 as 14001 twice, as
14021 four times, 11404 as 11402 twice, 77401 as 0394T once). Of the 45 netted at 1d601ad, 29 still are and 16 are not:
8 expired as in the original store ($11,843.89 counted as lost again, among them 751b4848's J3245, 4c28e037 and
f63f5784), 3 wait under the reprocessing's denial (C10), 2 are work (above), 2 are the second payer's shares (above), and
be1bafd3 is decided by C12's own rule (taken back correctly). An intermediate measurement of the mend (m7, e177172) had
lost three true recodes (a reversal under a new payer claim number; a corrected claim after a recoupment) and netted two
payments the 835s show paid once from EMA's books alone; b293339 fixed both, each with its failing test first.

Credits: unchanged on the copy (49 of 300 open credit items sized from the 835s: 27 refunds, 17 posting gaps, 5 takebacks
EMA never posted; 19 patient refunds, $3,225.09). As the checker found, no live credit carries a PR reason outside 1, 2,
3 and 187, and no patient refund the 835s read passes EMA's credit.

## Measurement (the first two runs)

One cycle of each tree on a private copy of world.sqlite and ema_ledger.sqlite (sqlite backup API, the originals never
changed; plans/tools/world/cycle_run.py, run day 2026-11-24), then the gold check with the owner's work left out
(GOLD_EXCLUDE_AFTER as the task gives it). Aggregates only; each copy deleted after.

| | base dcc7194 | first run (m2) | final (m5, 7df397e and dcc3c69) |
|---|---|---|---|
| Work now (billers' list) | 3,300 items, $463,020.94, sort value $228,834.68 | 3,252, $454,014.00, $220,352.03 | 3,247, $453,673.40, $220,122.76 |
| WRONG gone / still listed | 380 / 343 | 401 / 322 | 403 / 320 |
| RIGHT left the list | 34 | 34 (the same 34) | 34 (the same 34 as the base: none is this unit's) |
| AMOUNT_OFF now right / still off / left | 4 / 50 / 3 | 4 / 50 / 3 | 5 / 49 / 3 |

This unit's clusters, WRONG still listed (base -> final): K10 5 -> 0, K15 2 -> 1 (2675a944), the -59 twin (in K4)
160 -> 155, codin:K16 1 -> 0, denia:F 4 -> 0, ema-s:C10 4 -> 0, ema-s:C12 1 -> 0, ema-s:C03 3 -> 3 (owner question 1),
denia:Q 0 -> 0 (its WRONG was already off). Beside them ema-s:C11 2 -> 1 and the unclustered 11 -> 10 left too.
Items waiting under another on the copy: 39 (9 TAKEBACK, 7 DENIED_NONCOVERED, 5 DENIED_MISSING_INFO, 4 NO_ANSWER, 3
PROCEDURE_BUNDLED, 1 each of CODE_CHANGED, DENIED_CODING, EM_BUNDLED_MOD25), each naming the item that carries it.

The credit sizing on the copy (final): 49 of 300 open credit items were sized from the 835s (17 `credit_posting_gap`,
27 `credit_refund` with the parts named, 5 `credit_unposted_takeback` as before); the other 251 abstained and keep
today's sizing and words. AMOUNT_OFF 91f27fbe is now right ($70.19); 01ccd730 (WRONG) is named a posting to fix. The
cluster's RIGHT checks hold: 6d925965 and da5ded67 keep the payer's overpayment, 09aa519b and 39bce058 keep "post the
takeback", 020fdc91 and 4182c55c keep the patient's refund, 5291e7b2 and 0533a469 keep today's words, and 01d391ee and
0bfcd587 keep today's words: an intermediate measurement (m4) had read 01d391ee (one coinsurance paid by two payers) as
"nobody is owed" and 0bfcd587 (a second payer's own reading of the share) as the patient's refund, which 2d2fbf3 and
7df397e fixed, each with its failing test first. A first measurement of the sizing (m3, before the abstentions) showed
why it abstains on reversals: reversal lines sent with no amounts made reversed payments look like second payments.
