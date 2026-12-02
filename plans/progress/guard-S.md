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
3. Worked, then partly paid: a later payment whose line the payer also denied in part for a reason a person can work
   (information, authorization, medical necessity, non-covered, provider, timely filing, coding, frequency, duplicate)
   no longer closes the denial as paid (detect.later_payment and archive_rules' "Paid on this line"). Both closed such
   an item before, and the rest was on no list.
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
answer and the next step); worked then partly paid comes back for the rest; worked twice and denied twice stays
listed, run after run; an answer the same day as the activity never holds; every open item's trace and the drawer's;
the dashboard's copy shows the run's trace; the trace by source; settled with proof, a write-off never settles, an old
report proves nothing; a late feed is a miss with its kind, date and decision row, and the weekly lines; a person's
"Already paid in EMA" is a miss and the note never reaches the bundle; the count line counts what its list holds.

Break checks (each restored exactly, git diff clean): no answer check (8 fail), part payments closed again (2 fail),
the decision log's shadowed name back (2 fail), the hook off (4 fail).

Environments for tests/test_trace_net.py: python3 (newest), venv-newest (3.13, SQLite 3.53.1), venv312 (3.12.3,
SQLite 3.45.1), venv311 (3.11.1, SQLite 3.40.0): 25 passed in each. Existing files covering the change: test_states,
test_story, test_selfcheck, test_diagnose, test_runlog, test_decisions, test_decisions_review, test_archive_rules,
test_ema_wiring, test_answer_needs_proof, test_net_zero_later_payment, test_one_answer_one_item,
test_paid_first_elsewhere, test_decision_log_keeps_stale_after_a_persons_status, test_docs, test_cloud, test_ema_pages,
test_ema_pages2, test_replay_selfcheck, test_scrubber_state, test_taken_back_states, the two m1 ledger files: all pass.
Node checks pass.
