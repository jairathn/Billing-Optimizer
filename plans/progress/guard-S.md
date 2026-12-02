# guard-S: the trace (the net under the named rules)

Branch wip/guard-S, from 52cf5eb. The owner's words (2 Dec 2026): trace every item we say needs work; leave it listed
only if it needs work; "I'm not saying that if a biller didn't recover money 5 times, you should drop it"; and "If a
payer denied something, it got worked, and the payer denied it again, just because it was worked once doesn't mean it
never needs to be worked again." So: no thresholds, no automatic dropping, no rule that grows by itself, no ranking
change. An earlier, stopped run of this unit had built those (learned evidence kinds, an owner's switch for them, a
handled share that lowered the ranking): all removed (actions.py, api_ops.py, static/ops.js, cloud.py's served tables,
selfcheck.apply_expected_values and its panel are back to the base).

## What it does (remitwatch/hindsight.py)

1. The trace, for every open item on every run (states.decide calls hindsight.summary): every dated activity on the
   item's claim and service (same bill, date of service and code) after the evidence the item rests on: 835s for the
   service from any payer, 837 sends to any payer, EMA postings of any kind on the line (payments, reversals,
   contractual and other adjustments, transfers to the patient, an adjustment put back, the charge posted again, any
   later posting), EMA claim status and action changes, A/R notes (with the reader's note kind) and worked marks, the
   patient's payments. Left out: the remittance's own posting on its posting day, the posting rule's write-off that
   day, statement runs. The run keeps it on the item (findings.trace, JSON with the text) and the drawer shows it in one
   block above the story ("The trace found nothing since the payer's answer of Mar 28, 2026: 835s from every payer:
   none since Mar 28, 2026; 837s: none since ...; EMA postings: none since ...; EMA claim status: ...; A/R notes: ...;
   patient payments: ..."). The dashboard's copy carries the column (SERVING_BUILD 15).
2. The hook (states._touched, the last fallback of states._decide, after every named rule). Handled evidence (the
   calibrated kinds, below) holds an item only while it waits for the answer to that activity:
   - EMA shows the line at $0, totals reconcile to the cent, money came in since the listing (a payment the trace saw: an
     835, EMA's posting or the patient's; the listing's own payment never counts, so a $0 reached by adjustments alone,
     a denied rest adjusted off with CO-45 say, is still recoverable), nothing written off since the listing nor on the
     listing's own posting day, on a report dated on or after the newest evidence: done, touched_settled, with the proof;
   - a payer's answer dated on or after the newest held activity (an 835, or EMA's posting of an answer; the same day
     counts): Work now at once, touched_answered, with the answer and the next step (the rest of a part payment, the
     records asked for, the reversal, the next level of appeal or a corrected claim);
   - else Waiting, touched_since, until 30 days after the first run that saw the activity ("Something happened on this
     claim since <date>: <what>. Check it before working it. It comes back on <date> unless something settles it."),
     then Work now again, touched_unsettled. The wait never costs a window (mend, below): like the named waits
     (states._follow), it ends FOLLOW_UP_MARGIN (14) days before the item's next deadline still ahead (its own, or its
     last window once its own has passed): "It comes back on <date>, two weeks before its deadline of <date>, unless
     something settles it." An item whose deadline is closer than that is Work now at once, touched_unsettled ("Its
     deadline of <date> is too near to wait for an answer. ..."). Every move has a decision-log row naming the
     evidence kind and date.
   A person's To do is theirs (mend 2): an activity dated on or before the day a person last set the item to To do never
   holds it again (hindsight.held_of, as states._work_seen drops RemitWatch's own marks); only a newer one does, with a
   wait of its own. For a SECONDARY_NOT_BILLED item, an 837 back to the first payer (its group or company, or the payer
   id of the claim it answered) is the claim sent again, which never holds it; only a send to another payer is the next
   payer's bill (next_payer_billed), as the named rules count only work that reached the second payer.
   Work now's count line says how many items wait because something happened on their claims, with a link to that list
   (the API's state "traced", a tile of its own).
3. Worked, then partly paid (mend, below; detect.rest_denied and Detector._emit_rests): a denial that a later answer
   of the payer that denied it pays in part, denying the rest again for a reason a person can work (groups CO, OA, PI;
   classes information, coding, authorization, medical necessity, frequency, timely filing, provider, not covered),
   closes as paid for the part that came (its recovery counts), and the rest is an item of its own on that answer's line:
   its own dollars (what the payer denied, never more than the service is expected to bring less what was paid), the
   payer's new answer as its evidence and its own deadline from that answer, Work now at once with the next step its
   reason calls for ("Paid $30.00 on Apr 20, 2026, and $80.00 of it denied again (CO-16): correct the claim and send it
   again for the rest"; an appeal for authorization, medical necessity and frequency; a check for the others). The rest
   is anchored on the first answer that left it, so it keeps its id and a person's work from run to run; a later answer
   that pays it closes it with its proof; one that pays part of it and denies the rest of that again lists that in turn.
   The closed denial's note names it ("...; the $80.00 it denied again is an item of its own (paid in part, the rest
   denied)"). Another payer's answer is never a rest (a second plan paying the patient's share and calling the rest not
   covered because the first plan paid it). The archive's paid-twice rule leaves a rest alone (the payer's earlier
   payment is the part the rest already leaves out). The precision guard reads the part payment as the closed
   denial's, not as paying the rest. When the hook holds an item and the payer then pays part of it, the item is Work
   now at once with what was paid, what EMA still shows open, and "appeal the rest" (touched_answered).
4. The miss record (hindsight.record, in selfcheck.after_detection; a held run records nothing): an item that left the
   billers' list because of evidence dated on or before the day it was listed (how 'rules': what moved it, the newest
   handled activity for the trace's own wait, else the newest activity of any kind on file, so anything dated after the
   listing means the rules could not have known; never an item a person acted on since its listing, a Sent or a Start;
   mend 2), an item a person closed with a note that says
   already paid, already worked, a duplicate or the patient's share (how 'person'; the note is matched in SQL and never
   kept), and a one-click report when that table exists (how 'one_click'). Each row: the signal, payer group, code,
   reason, the evidence kind and its date, the day it was listed. The weekly self-audit keeps the week's summary, the
   weekly email has "Listed but already handled: N items, $X; the evidence that showed it: <kind> (N)" with the
   patterns, the diagnostic bundle has misses.json (finding ids, kinds, codes, counts, dollars; no note, no date). For
   people to fix rules: nothing changes a rule, a state or the ranking.
5. A bug the earlier run left: runlog.record_decisions' new parameter shadowed a local name, and every run lost its
   decision rows (an exception caught as 'decisions'). Renamed (state_refs); a test pins it.

## Calibration (the reviewers' 1,200 judged Work now items, counts only)

Handled = W with cause already worked, already paid, patient share or duplicate. Right = R or A. An activity kind
counts once per item when it follows the item's listing evidence.

| kind | all: handled | all: right | fallback: handled | fallback: right |
|---|---|---|---|---|
| payer_answer (835 answer) | 43 | 17 | 2 | 8 |
| ema_payment | 39 | 24 | 4 | 12 |
| ema_writeoff | 27 | 16 | 7 | 14 |
| ema_contractual | 20 | 4 | 9 | 0 |
| claim_sent_other (837) | 19 | 3 | 0 | 1 |
| claim_resent (837) | 15 | 3 | 0 | 0 |
| payer_paid (835 payment) | 11 | 4 | 0 | 1 |
| ema_reversal | 7 | 1 | 1 | 1 |
| ema_adjustment_back | 5 | 1 | 1 | 1 |
| ema_posting | 5 | 2 | 2 | 2 |
| next_payer_billed (837) | 5 | 0 | 5 | 0 |
| ar_note | 2 | 0 | 0 | 0 |
| patient_payment | 2 | 1 | 0 | 0 |
| ema_charge | 0 | 1 | 0 | 1 |
| ema_to_patient | 0 | 2 | 0 | 0 |

All listed gold items: 209 handled, 391 right. Fallback population (what the named rules leave as untouched Work now,
where the hook acts): 58 handled, 290 right. Kept as handled evidence: ema_contractual and next_payer_billed, the only
kinds that separate where the hook acts. The 837 sends separate on the whole list, but the named rules already read
them (states._resends_837); A/R notes are too few to tell.

## Tests (tests/test_trace_net.py, invented data, the file store and the compact image)

Worked and nothing since waits visibly and comes back on its day (a later run keeps the day); worked then denied
again on an 835 (the item rests on the new answer, with its next step) and in EMA only (touched_answered with the
answer and the next step); worked then partly paid comes back for the rest (the hook on each store kind's own facts); worked twice and denied twice stays
listed, run after run; an answer the same day as the activity never holds; every open item's trace and the drawer's;
the dashboard's copy shows the run's trace; the trace by source; settled with proof, a write-off never settles, an old
report proves nothing; a late feed is a miss with its kind, date and decision row, and the weekly lines; a person's
"Already paid in EMA" is a miss and the note never reaches the bundle; the count line counts what its list holds.

Break checks (each restored exactly, git diff clean): no answer check (8 fail), the decision log's shadowed name back (2
fail), the hook off (4 fail). (A fourth, part payments closed again, belonged to the detection change since reverted.)

Environments for tests/test_trace_net.py: python3 (newest), venv-newest (3.13, SQLite 3.53.1), venv312 (3.12.3,
SQLite 3.45.1), venv311 (3.11.1, SQLite 3.40.0): 25 passed in each. Existing files covering the change: test_states,
test_story, test_selfcheck, test_diagnose, test_runlog, test_decisions, test_decisions_review, test_archive_rules,
test_ema_wiring, test_answer_needs_proof, test_net_zero_later_payment, test_one_answer_one_item,
test_paid_first_elsewhere, test_decision_log_keeps_stale_after_a_persons_status, test_docs, test_cloud, test_ema_pages,
test_ema_pages2, test_replay_selfcheck, test_scrubber_state, test_taken_back_states, the two m1 ledger files: all pass.
Node checks pass.

## Measured on the private copy (one cycle, 2026-11-24; aggregates only; the folder deleted after)

The first attempt was held by safe mode (the precision guard, see 3 above); this is the run after the revert, not held,
no failing self-check. Every open item now carries its trace (10,539 of 10,539).

Work now 4,454 items ($1,815,046.53 shortfall) before, 4,366 ($1,810,484.74) after: 88 left, none joined.
By signal: SECONDARY_NOT_BILLED 468 to 399 ($16,428 to $14,151), NO_ANSWER 253 to 239 ($46,656 to $44,561),
EM_BUNDLED_MOD57_MAJOR 296 to 295, EM_BUNDLED_MOD25 278 to 277, DENIED_AUTH 222 to 221, CODE_CHANGED 190 to 189,
CLAIM_DENIED_UNPAID 154 to 153; every other signal unchanged.

What the hook did: 87 waiting (touched_since: 67 billed to the next payer since the listing, $2,205.21; 20 with a
contractual adjustment EMA posted since, $2,336.29), each on the Waiting list with its dollars and its day; 3 Work now
with the payer's newer answer and the next step (touched_answered); 1 done, settled with EMA's reconciling proof
($20.29). 88 decision-log rows name the evidence kind and date.

Gold (1,200 judged items, all listed before): 13 of the 209 judged handled leave Work now (all touched_since); 1 judged
wrong for another reason closes as settled. No item judged right (R or A) leaves: 334 right kept, so the rule was not
narrowed. The 196 handled items that stay: 153 are decided by named rules (work_answered 22, post_payment 24,
work_stale 29, patient_paid_co 22, follow_up_due 14, owner_decision 9, note_unread 9, settled_in_ema 7, fees 7, and
others), the units guard-A, guard-B and guard-F work on; 43 are untouched Work now, 33 of them with nothing on file
since their listing evidence (what showed them handled predates it or is in no source the store holds) and 10 with
activity of kinds that do not separate (payments, write-offs, answers). The trace shows that activity on each.

The trace over the whole Work now list before: 860 of 4,454 items show activity since their listing evidence
($269,111 shortfall), 144 of a handled kind ($9,049). By kind (items, shortfall): EMA write-off 399 ($76,015), EMA
payment 308 ($41,288), 835 answer 266 ($68,244), 837 to another payer 83 ($14,818), EMA contractual 75 ($6,747), 837
to the same payer 71 ($7,579), 837 to the next payer 69 ($2,302), 835 payment 55 ($6,447), EMA reversal 28 ($70,662),
patient payment 22 ($1,300), later EMA posting 20 ($2,221), adjustment put back 18 ($80,228), moved to the patient 14
($1,133), A/R note 8 ($1,684), charge posted again 1 ($340). Example finding ids per kind are in the private report.

The miss record had nothing to record on a first run (no earlier list to compare with, and no closing note on file says
already paid or worked): it starts with the next run.

## Mend: an independent checker's two blocking findings (2 Dec 2026)

1. The trace's wait ignored the item's deadline: it came back 30 days after the first run that saw the activity, with
   no cap at the item's windows, and states._decide expires an item past every window before the hook runs, so a held
   item could go from Waiting straight to Expired (the checker: 7 held items whose last window closed before their
   return day, $399.86, one of them an EM_BUNDLED_MOD25 item that was Work now before the build; 7 more back with
   fewer than 14 days left). Fixed in hindsight.decide (_due_by): the wait ends two weeks before the next deadline
   still ahead, or the item is Work now at once when that is nearer (2 above).
2. Worked, then partly paid with the rest denied again: in a real cycle the denial closed as paid (detect.later_payment)
   and the denied rest was on no list; the old test only called hindsight.decide on hand-edited facts. Fixed in
   detection (3 above): the rest is an item of its own, through a real run.

Failing tests first (invented data, both store kinds): on the committed code (9566137) the new tests fail, 12 of 37 at
the time: the wait capped at the last window (two weeks before it, and Work now through the window, never Waiting
then Expired; and never held when the window is within two weeks), worked then partly paid comes back for the rest
through a run (the denial closed for the $30.00 with its recovery and a note naming the rest; the rest Work now at
once with its own $80.00, the payer's answer, its next step and a trace that found nothing since that answer; the
precision guard clean; the dashboard's copy shows the same rest and trace; the next run keeps its id; the payer paying
the rest closes it as paid, $80.00 recovered, never dropped), a part payment of the rest lists the rest of that, a
denial paid in part and denied again with nobody working it stays listed for the rest (and one whose rest is only a
contractual cut and the patient's share closes as before), the precision guard never reads the part payment as paying
the rest. Added after the first measure: another payer's part payment is never a rest of the denial.

Break checks (each restored byte for byte, git diff identical after): the wait cap off (4 fail), the rest not listed
(8 fail), the rest anchored on the newest answer instead of the first (4 fail), the archive's paid-twice rule reading a
rest (2 fail), the rest's next step back to "appeal the rest" for every reason (4 fail), a rest from any payer (2
fail), the closed denial's note without its rest (2 fail).

Environments: tests/test_trace_net.py (39 tests) passes in python3 3.13 (SQLite 3.53.1), venv-newest, venv312
(3.12.3, SQLite 3.45.1) and venv311 (3.11.1, SQLite 3.40.0). The full suite and the related files: see the commit.

Measured again on a fresh private copy (one cycle, 2026-11-24, aggregates only, the folder deleted after; no EMA step
error, the precision guard clean, every open item carries its trace, 10,550 of 10,550):
- Work now 4,454 ($1,815,046.53) before, 4,376 ($1,810,749.44) after: 79 left (SECONDARY_NOT_BILLED 61 $2,084.37,
  NO_ANSWER 14 $2,095.13, CLAIM_DENIED_UNPAID 1, CODE_CHANGED 1, EM_BUNDLED_MOD57_MAJOR 1, DENIED_AUTH 1 at $0.00),
  1 joined (a rest, DENIED_NONCOVERED). Nine fewer leave than before the mend: their deadlines are near.
- The hook: 78 waiting (touched_since, $4,283.00), none coming back later than two weeks before its last window; 8 of
  them with the wait cut to the deadline ($425.72); 9 Work now at once because the deadline is too near ($258.50),
  among them the EM_BUNDLED_MOD25 item the checker named; 3 Work now with the payer's newer answer; 1 settled with
  EMA's reconciling proof.
- The rests: 12 ($521.50): 1 Work now ($6.20), 1 already paid by a later answer (closed with its proof), 10 past their
  windows ($480.01, all the payer's own CO-96, not covered, on part of a paid line). 12 closed denials name their rest.
  None shares its service with another open item. The first attempt (before the payer rule) also listed 4 rests from a
  second plan's crossover answer (the patient's share paid, the rest called not covered because the first plan paid
  it): that is why a rest is the denying payer's only.
- Gold: no item judged right (R or A) leaves (334 kept); 12 of the 209 judged handled leave Work now (touched_since,
  each on the Waiting list; 13 before the mend, one now has its deadline near), 1 judged wrong for another reason
  closes as settled.

## Mend 2: the checker's four minor findings (2 Dec 2026)

Under the owner's rules each is real. Each now has a test that failed on the code before this mend, through a real run
on both store kinds (invented data):
1. A person's To do was overwritten: a held item a person started and then set back to To do was held again by the next
   run, with a fresh 30 days. Now hindsight.held_of leaves out activity dated on or before the day a person last set
   the item to To do (states._work_seen drops RemitWatch's own marks the same way); only a newer activity holds it again,
   with a wait of its own. Test: Start, then To do on May 4; the runs of May 5 and Jun 10 keep it on Work now, its
   trace still shown; a contractual adjustment of Jun 11 holds it again, back on Jul 13.
2. A denied rest adjusted off with a routine contractual code closed as settled: the settled closure took the listing's
   own part payment as the money that came in. Now it needs a payment since the listing (an 835, EMA's posting or the
   patient's), and a write-off posted on the listing's own posting day blocks it as well. Test: the rest of a part
   payment ($80.00) whose open $60.00 staff adjust off with CO-45 on May 5 stays open and listed at $80.00, never
   touched_settled. The hand-made settled test now carries the payer's payment since the listing; the same $0 without
   it is held, and a $0 that a posting-day write-off reached is the payer's answer to the work (Work now), never settled.
3. For SECONDARY_NOT_BILLED, an 837 back to the first payer counted as the next payer's bill. Now it is the claim sent
   again (claim_resent: on the trace, never holding the item); a send to the second payer the evidence names, or to
   another payer, is next_payer_billed. Test: the claim sent back to Blue Cross leaves the item on Work now; the one sent
   to Testcare Health holds it, back on Jun 7.
4. The miss record counted an item that left with any activity on file before its listing. Now it counts only what
   moved it (hindsight._moved_by: the newest handled activity for the trace's own wait, else the newest activity of any
   kind, so anything dated after the listing means the rules could not have known), and never an item a person acted
   on since its listing (any line of its history not the run's own). Tests: a person's Sent the day it was listed, and a
   contractual adjustment posted after the listing, record no miss; the late feed of the earlier test is still a miss
   with its kind, its date and its decision row.

Break checks (each restored byte for byte, the hash of git diff identical after): the first payer's 837 as the next
payer's bill (2 fail), the To do filter off (2 fail), the money since the listing not needed (3 fail), the posting-day
write-off not read (1 fail), a person's action not read (2 fail), anything before the listing as the cause (2 fail);
and for the first mend again: the wait cap off (4 fail), the rest not listed (10 fail).

Environments, the full suite on commit 4b86059 (the four ran at once on a machine shared with other units):
- venv-newest (the newest libraries) and venv312 (3.12.3, SQLite 3.45.1): 6,119 passed, 2 skipped, 1 xfailed each.
- python3 (3.13.18, SQLite 3.53.1): 6,118 passed, 1 failed: test_fx_people's f1need billed-the-patient case [file]. It
  reads the wall clock (states._today(None), a status with no time given) and a named rule decides it, never the
  trace; it passes alone and with its whole file (114 passed), and in the two full runs above.
- venv311 (3.11.1, SQLite 3.40.0): 183 failed and 121 errors, run again by id: 301 are the store image's
  Connection.serialize, which that build lacks (the one exception CLAUDE.md allows; the runtime self-test's failure is
  the same), and the 3 others (two pages driven in a browser, one timing out) pass on the rerun.
- The two node checks: 222 cases pass.

Measured after mend 2 on a fresh private copy (one cycle, 2026-11-24, aggregates only, the folder deleted after; no EMA
step error, the precision guard clean, every open item carries its trace, 10,550 of 10,550):
- Work now 4,454 ($1,815,046.53 shortfall) before, 4,377 ($1,810,752.89) after: 78 left, 1 joined (a rest,
  DENIED_NONCOVERED). By signal (shortfall): SECONDARY_NOT_BILLED 468 $16,427.67 to 408 $14,346.75, NO_ANSWER 253
  $46,656.23 to 239 $44,561.10, EM_BUNDLED_MOD57_MAJOR 296 to 295, DENIED_AUTH 222 to 221 (a $0.00 item), CODE_CHANGED
  190 to 189, CLAIM_DENIED_UNPAID 154 to 153, DENIED_NONCOVERED 209 to 210; every other signal unchanged.
- The hook: 78 waiting (touched_since, $4,299.84), none back later than two weeks before its last window; 8 with the wait
  cut to the deadline ($425.72); 9 Work now at once because the deadline is too near ($258.50), the EM_BUNDLED_MOD25
  item the checker named among them; 2 Work now with the payer's newer answer ($593.48; 3 before this mend); settled by
  the trace: none (1 before: the CODE_CHANGED item, $20.29, whose only money was its listing's own; it now waits on the
  Waiting list, and the reviewers judged it wrong to list, correctly paid).
- The next payer's bill: the SECONDARY_NOT_BILLED item the checker named ($3.45) is Work now again, its 837 back to the
  first payer on its trace as the claim sent again; 2 items show only such an 837, both on Work now; 1 with an 837 to the
  next payer as well waits on that one.
- A person's To do: no item on the copy has one over handled activity. The miss record: nothing on a first run, as before.
- Gold: no item judged right (R or A) leaves (334 kept), so the rule was not narrowed; 12 of the 209 judged handled leave
  Work now (touched_since, each on the Waiting list); 1 judged wrong for another reason waits (the CODE_CHANGED item).
  The 197 handled items that stay: named rules decide 153 (work_stale 29, post_payment 25, patient_paid_co 22,
  work_answered 22, follow_up_due 14, note_unread 9, owner_decision 9, fees 7, settled_in_ema 7, others); 44 are
  untouched Work now, 34 of them with nothing on file since their listing evidence, 10 with activity of kinds that do not
  separate (EMA write-offs 7, payments 2, later postings 2, an 835 answer 1).
- The trace over the whole Work now list before: 860 of 4,454 show activity since their listing evidence ($269,110.81),
  142 of a handled kind ($8,989.49). By kind (items, shortfall): EMA write-off 399 ($76,015.26), EMA payment 308
  ($41,287.97), 835 answer 266 ($68,244.50), 837 to another payer 83 ($14,818.08), EMA contractual 75 ($6,747.18), 837
  back to the same payer 74 ($7,683.35), 837 to the next payer 67 ($2,242.31), 835 payment 55 ($6,447.28), EMA reversal
  28 ($70,661.62), patient payment 22 ($1,300.00), later EMA posting 20 ($2,221.40), adjustment put back 18
  ($80,227.74), moved to the patient 14 ($1,133.02), A/R note 8 ($1,684.32), charge posted again 1 ($339.61). Example
  finding ids per kind are in the private report.

## Left, and questions for the owner

- An item held on the next payer's bill that then gets a $0 answer reads "the claim sent again was denied too: appeal at
  the next level, or correct what the denial names": right for the next payer's denial, loose when it is the first
  payer answering again. No instance on the copy; the wording is not changed in this mend.
- The settled closure's posting-day write-off check is pinned by the hand-made facts test only: a run that reaches it
  (a payment since the listing on a line whose denial the posting rule wrote off that day) was not built.
- The rest of a part payment comes from detect.later_payment only. A denial closed by EMA's closure (C6, a payment on a
  check no 835 carries) or by the archive's "Paid on this line" when later_payment did not close it lists no rest; and a
  later $0 answer upholding the denial of a rest is read by the named rules on the rest item, not by this mend.
- Ten rests on the private copy are the payer's own CO-96 (not covered) on part of a paid line, all past their windows
  ($480.01): they now show as money lost to the deadline. Keep them, or read CO-96 on a paid line as the payer's price?
- 34 items judged already handled (of 44 the named rules leave untouched) show nothing since their listing evidence:
  the missing evidence is in no source the store reads (the miss record will name them as people close them as already worked or paid).
