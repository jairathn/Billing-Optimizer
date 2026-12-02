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
   - EMA shows the line at $0, totals reconcile to the cent, money came in, nothing written off since the listing, on a
     report dated on or after the newest evidence: done, touched_settled, with the proof;
   - a payer's answer dated on or after the newest held activity (an 835, or EMA's posting of an answer; the same day
     counts): Work now at once, touched_answered, with the answer and the next step (the rest of a part payment, the
     records asked for, the reversal, the next level of appeal or a corrected claim);
   - else Waiting, touched_since, until 30 days after the first run that saw the activity ("Something happened on this
     claim since <date>: <what>. Check it before working it. It comes back on <date> unless something settles it."),
     then Work now again, touched_unsettled. Every move has a decision-log row naming the evidence kind and date.
   Work now's count line says how many items wait because something happened on their claims, with a link to that list
   (the API's state "traced", a tile of its own).
3. Worked, then partly paid: when the hook holds an item and the payer then pays part of it, the item is Work now at
   once with what was paid, what EMA still shows open, and "appeal the rest". But the named closure rules close most
   part payments before the hook sees them: detect.later_payment and the archive's "Paid on this line" close a denial
   once later payments cover its units, whatever the amount, and EMA's closure (C6) closes a denial with no fee baseline
   on any EMA payment, setting its dollars to what was paid. The rest that the payer denied is then on no list. I tried
   keeping those open (a later paying line that also denied part, for a reason a person can work): the precision guard
   then held the run on the private copy (7 items, $521.34, read as already paid), because the item still carries the
   whole denial's dollars. Reverted. The right fix is the paid part closed and the denied rest its own item with its own
   dollars, and the guard told about it: an owner question (below).
4. The miss record (hindsight.record, in selfcheck.after_detection; a held run records nothing): an item that left the
   billers' list on evidence dated before it was listed (how 'rules'), an item a person closed with a note that says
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

## Left, and questions for the owner

- A part payment whose rest the payer denied is closed as paid by the named closure rules (3 above). Should the rest be
  its own item with its own dollars? That is a detection change with the precision guard, not the trace's.
- 33 items judged already handled show nothing since their listing evidence: the missing evidence is in no source the
  store reads (the miss record will name them as people close them as already worked or paid).
