# The A/R note reader (wip/note-reader, from wip/integ)

The owner's decision of 2 Dec 2026: EMA's A/R billing notes are free text, and the keyword reader
(states.classify_note) leaves 79% of noted A/R lines with no kind, so work a person did is missed. "Put a lightweight
AI, like Haiku, to analyze the free text in the A/R reports." The owner's rules still hold: the rules decide states and
closures; the AI only reads a note into fixed facts. CLAUDE.md's sentence on where AI is used now says so.

## What is in the branch

- remitwatch/note_reader.py (new). One request per distinct note on the official SDK, as notes.py does it:
  `client.messages.stream(...)`, `get_final_message()`, structured output (`output_config.format` json_schema), the
  answer checked with `notes.schema_problems`, refusal and max_tokens handled. Model `REMITWATCH_AR_NOTE_MODEL`
  (default `claude-haiku-5-5`), effort low, max_tokens 1024, a 60-second timeout per request.
  - The fixed facts: `done` (call, appeal, records_sent, resubmitted, corrected_claim, write_off, patient_billed,
    payer_says_paid, payer_says_denied, payer_says_processing, waiting_on_payer, no_action, other, and two more, see
    below), `work_date` (the token of the work's date), `wait_days`, `says_paid`, `says_denied_again`, `summary` (one
    plain sentence, no names, no ids).
  - What is sent (`prepare`): the note only. Its first and last 4,000 characters when longer. Every date (4/27,
    04-27-26, 2026-04-27, Apr 27, 2026) becomes a token `[D1]`, `[D2]` in text order; the answer names the token and
    RemitWatch resolves it on the report's own date with the keyword reader's rules (`classify_note`). Anything shaped
    like an id (letters with three digits or more; a run of five digits or more, phones and SSNs included) becomes
    `[ID]`. Then `notes.scrub` with the A/R row's own identifiers: the patient's name and each part of it, the record
    number, the claim id and EMA's claim number. A span of days ("allow 10-20 days") is never taken for a date.
  - Where: when the A/R report is read (`ema_reports.apply_ar` -> `prepare_account`; `iter_ar` keeps the text of each
    distinct note with no reading, at most the run's room; `apply_ar_snapshot` calls `read_and_fill` after the duplicate
    check, so an export saved again sends nothing). The client is `ANTHROPIC_API_KEY`'s, as notes.py and fax.py decide
    it (no key: no reading). Tests pass a stand-in (`note_reader._CLIENT`).
  - The run's room: `REMITWATCH_AR_NOTES_PER_RUN` (400; 0 turns the reading off), counted per run id (a serverless host
    keeps the module between runs). Rounds of eight at once; the reading of one A/R stops early, the rest left for the
    next A/R report, when its time is up (90 seconds on a serverless host, 900 on a server: `SECONDS`) or when the API
    failed every note of a round (down, or the key refused): never one wait per note.
  - Failures (no key, an API error, a refusal, an answer cut short, not JSON, not the fixed form): the keywords'
    reading stands for that note, the first failure of each kind is logged with `runlog.caught` (a new RuntimeError with
    the stack and the kind or type only: never the message, which can quote what was sent), and an event `notes_read`
    carries the counts.
- The store (both store kinds): `ema_note_readings` (note_hash primary key, model, read_at, done, note_kind, work_date as
  the note wrote it, wait_days, says_paid, says_denied, said) in `ema_reports.DDL` and `EMA_TABLES`, so the server's
  store and the serverless image both have it. `ema_ar` gains `note_said` and `note_by` ('ai' or 'keywords'); the
  dashboard's copy never holds a keyed hash (KEY_COLUMNS), so it carries the reading on the A/R rows
  (`SERVING_BUILD` 15). Both are in `AR_CONTENT_SKIP` (the same export read by another build is still 'already'). The
  note's text is never stored.
- The rules (states): the reading reaches them only through `note_kind`, `note_date`, `note_wait`. Mapping (`KIND_OF`):
  call and payer_says_processing -> call; appeal; records_sent -> records; resubmitted and corrected_claim ->
  resubmitted; reprocessing_requested -> reprocess; write_off; decided_not_to_appeal -> no_appeal (then appeal and
  resubmitted are dropped, as the keyword reader does); waiting_on_payer -> follow_up; payer_says_paid or says_paid ->
  paid (new); payer_says_denied or says_denied_again -> denied; patient_billed. A reading with a kind a rule acts on is
  written as the keyword reader writes it; with none, `''` (read: no work) or, when it says `other`, `NULL` (a note the
  rules cannot classify: read first by a person, held a month when written after the answer, as before).
  - New, as the task asks: `paid`. `_evidence` adds a `note_paid` row; `_decide`, after every rule that closes on a
    payment on file and before the work rules, puts the item on Work now with the rule `note_says_paid` and the basis
    "A note says it was paid; EMA does not show the payment yet: check EMA" (`NOTE_PAID_WORDS`). It is a check rule
    (`CHECK_RULES`: no packet, no fax, no Let go button), its route is "decide", its appeal_block `note_paid` (api:
    `BLOCK_WORDS`, and `CHECK_FIRST`: a person's "Checked: still unpaid" before one fax goes). Never a closure.
  - A note read as a write-off is the keyword reader's write_off (decided_no_appeal: Work now, appeal blocked), never
    guard A's staff write-off, which reads EMA's postings only (settled.staff_writeoff is unchanged).
  - `WORK_WORDS` gains words for paid, denied and patient_billed (never work that holds an item).
- The item: `story._rows_ar` adds `note_reader.describe(row)` to each A/R row of the drawer's story: "Note of Apr 27,
  2026 read as: <sentence> (read by the AI)", or "... read as: the call or portal check; allow 5 days. (read by keywords
  only)". `story._work_now_sentence` and `_decide_choices` have the note_says_paid verdict and step.
- The Data tab: `/api/ema/data` carries `notes` (`note_reader.notes_line`, the meta row `ema:ar_notes`, written when an
  A/R is applied, carried into the dashboard's copy). static/data.js shows it under EMA's reports: how many notes the AI
  read, how many keywords only, and why (no key; waiting for the next A/R over the run's limit; not sent this time; the
  AI could not read N, sent again with the next A/R).
- Docs: README.md (the feature, the layout, what goes to Anthropic), ARCHITECTURE.md (a section: the module, the table,
  both hosts, the copy), docs/OPERATIONS.md (a section: what it reads, the rules, the settings, the cost, the Data
  tab), docs/TROUBLESHOOTING.md (notes read by keywords only), .env.example, docs/SERVER_RUNBOOK.md,
  docs/VERCEL_SETUP.md (both settings, and ANTHROPIC_API_KEY's new use), CLAUDE.md.

Two values added to the task's list of what was done: `reprocessing_requested` and `decided_not_to_appeal`. Without
them a reading would replace the keyword reader's `reprocess` and `no_appeal` kinds with nothing the rules know (a
decision not to appeal would be lost), so the AI's reading covers every kind the rules already read.

## Second pass (the same branch, continued)

Read the two commits and the uncommitted test left by the first pass, then, each with a failing test first and a break
check (the fix broken on purpose made its test fail; restored exactly, `git diff` checked):
- A limit of 0 (`REMITWATCH_AR_NOTES_PER_RUN=0`) turns the reading off: no client is made, nothing is sent, and the notes
  line carries `off`; the Data tab says "the AI reading is turned off on this site", never that the notes wait for a next
  A/R report that would not read them either (the first pass's uncommitted test).
- The reading stops at the run's own deadline for reading its files: `ingest_file` already had it (a serverless run gives
  its files half of its time), `apply_ar` now hands it to the reader (`prepare_account(deadline=)`, `read_new`). A first
  report read late in a serverless run could otherwise read notes for 90 seconds more and leave the run too little time to
  save its image, losing the readings it paid for.
- Each request's own time limit is what the reading has left (60 seconds at most, 5 at least): a round cannot be cut short
  once sent, and the time check runs between rounds.
- The run's log says why the AI read no note when there is no exception to catch: the event `notes_not_read` at the step
  `ar_note_reader`, with the count and `no_key` or `off` (codes and counts only).
- tests/conftest.py takes `ANTHROPIC_API_KEY` out of every test's environment (`_no_live_ai`): the reader reads the notes
  of every A/R any test reads wherever the key is set, so a key in the shell running the suite would have sent invented
  notes to the real API. Checked with a throwaway probe under a dummy key and a base URL on a closed local port (nothing
  could leave): the key reached the test before, not after. A test of a site with a key still sets one itself.
- New tests (no fix needed, each made to fail by a break): the readings and the hashing key go with the serverless store
  image (`to_bytes`, `from_bytes`), so a note read on one run is never sent on the next; the work's date across a year end
  (12/30 and 12-30-26 on a January A/R) and a leap day (2/29, Feb 29, 2028), with no digit of either date sent.

## Mend (an independent check found two blocking problems; the same branch, continued)

1. The server's store was held while the notes were read. `apply_ar_snapshot` called the reader inside the snapshot's
   own transaction (the stage's first INSERT opened it; the duplicate check had read main), and `_keep` wrote each
   reading into main right after its round. A person's action in the web app during the first round made the
   snapshot's read stale, so the reader's first write failed at once ("database is locked", WAL): the A/R was not
   applied and none of the paid readings were kept. After the first round the cycle held the store's write lock through
   every later network round, so people's actions failed meanwhile. The serverless image (one connection) was not
   affected. Fix: `apply_ar_snapshot` commits before the reading (what is open there holds only the stage, temporary
   tables, this connection's own); `read_new` keeps each round's readings after the round in a short transaction of
   their own (`_keep(conn, kept)`, executemany then commit). The rows are applied in a new transaction after the
   reading, as before from the fill on.
2. On Vercel the reading's time limits did not hold. (a) The run's deadline for reading files reached the reader for
   uploads only: the Dropbox feed (`sync_and_ingest`, then `_ingest_batch`, then `ingest_new_files` with no deadline),
   the first-load archive (`ingest_zip`'s batches) and a report read again (`reread_waiting`) passed none. Fix:
   `_ingest_batch(..., deadline=)` hands it to `ingest_new_files`, and the three callers pass the run's own. (TriZetto's
   batches carry remittances only, never an A/R: unchanged.) (b) The SDK sent a request that timed out twice more by
   itself (`max_retries` 2), so "a minute at most" was about three. Fix: `client_for_host` makes
   `anthropic.Anthropic(max_retries=0)`; the reader's own rounds are the retries (a note not read is sent again with the
   next A/R report, and the Data tab counts it). The cost: a note the API fails once, for example while it is busy, now
   waits for the next A/R report instead of a retry a second later. Checked against the SDK's documented behaviour
   (timeouts are retried; wall time can reach timeout times attempts; `max_retries=0` turns that off).

Tests (tests/test_note_reader.py, failing first on the unfixed code, each for the reason found):
- `test_the_store_stays_free_for_the_web_app_while_the_notes_are_read` (both store kinds; a write from a second
  connection as the web process makes one, waiting half a second at most, during the first round and during the
  second): before the fix the first-round case raised "database is locked" from `_keep`, the second-round case had
  the web write fail with "database is locked", and on the compact image a transaction was open during the reading;
  after, no transaction is open, the web write is saved, the A/R is applied and all 16 readings are kept.
- `test_a_serverless_run_reads_the_notes_of_an_a_r_in_dropbox_only_within_its_time_for_files` (a full serverless run,
  budget 100 s: files until 50 s; the A/R loose in the Dropbox folder, and inside the first-load archive): the request
  got 60 s before, at most 50 after.
- `test_a_report_read_again_has_its_notes_read_only_within_the_runs_time_for_files` (both store kinds;
  `reread_waiting` with 20 s left): 60 s before, at most 20 after.
- `test_a_request_the_api_never_answers_is_sent_once_and_ends_within_its_own_time` (the real client from
  `client_for_host` with a dummy key and its base URL on a local socket that accepts and never answers; the test
  checks the base URL is 127.0.0.1 before sending, so nothing leaves the machine): 3 connections and 2.7 s for a
  0.5 s limit before; 1 connection after.

Break checks (each fix broken on its own, its test run, restored exactly: `git diff` hashed before and after, the
same): no commit before the reading (the two first-round cases fail), a round's readings not committed (the two
second-round cases fail), the SDK's retries back (the socket test fails), no deadline from `sync_and_ingest` (the
loose-file case fails), none from `ingest_zip` (the archive case fails), none from `reread_waiting` (both store kinds
fail), `_ingest_batch` not handing it on (both Dropbox cases fail).

Runs (the mend):
- tests/test_note_reader.py: 61 passed with python3 (3.13, SQLite 3.53), venv312 (3.12, SQLite 3.45) and venv-newest
  (anthropic 2.14); venv311 (3.11.1, SQLite 3.40.0) 58 passed, 3 failed, every one on `Connection.serialize` (the store
  image test and the two full serverless runs), as CLAUDE.md allows there.
- python3, the files covering what changed: test_note_reader, test_worked_again, test_guard_a, test_docs (147 passed,
  1 skipped as before: the private-words check needs REMITWATCH_PRIVATE_WORDS); test_ema_reports, test_runlog (127
  passed); test_cloud, test_ema_intake (110 passed). No page changed: the node checks were not needed.

Found, not changed (it is on wip/integ already, outside this mend): `cloud.reread_waiting` and
`cloud.apply_production_items` (the two `log(f"  EMA report ERROR ...")` lines) catch an exception and log a line
without `runlog.caught`, against CLAUDE.md's rule. One line each for the integrator, for example
`runlog.caught(exc, "ema_waiting")`.

## Tests

tests/test_note_reader.py (52 tests with the second pass, 61 with the mend; invented notes, a stand-in client, no API
call; both store kinds where a store is used):
- a note the keywords miss ("Phoned the insurer 4/27 ...") read as a call holds the item (work_waiting, dated Apr 27),
  and a denial dated after it brings the item back to Work now;
- a note read as paid never closes the item, on any day (past every window too), and its step says check EMA, with
  no packet, fax or Let go;
- a note read as a write-off is decided_no_appeal, never accepted;
- a note read once is never sent again (a newer A/R with the same note takes the reading by its hash);
- the row's name, its parts, the record number, claim id and claim number, a member id, a phone, an SSN and every
  date (a birth date as 01/02/1950 and as Jan 2, 1950 too) never reach the request;
- unicode (Spanish with accents and a check mark, a name with accents), a blank note (nothing sent) and a note of about
  100,000 characters (sent once, as its first and last parts);
- no key, an API error, a refusal, an answer cut short, not JSON and not the fixed form: the keywords' call holds the
  item exactly as before, note_by 'keywords', the Data tab's counts, the error logged, no word of the note in the log,
  the story says "(read by keywords only)";
- a note not read is sent again when the next A/R brings it;
- the Data tab's notes line on the server (the store) and on the serverless site (the dashboard's copy), through
  /api/ema/data;
- the per-run cap (2 of 3 read, 1 left; a second A/R in the same run sends nothing; the next run reads the one left);
- an outage stops after one failed round (8 sent of 20, 12 not sent); a slow API stops when the reading's time is up;
- the reading shown on the item on the store and on the dashboard's copy.

tests/test_runlog.py: the planted-data full cycle on each host now carries an A/R note naming the planted patient (name,
birth date, member id, record number); a stand-in reads it (once on each host), nothing planted reaches what was sent,
and no word of the note or of its reading reaches any log, manifest, store log table or diagnostic bundle.

Failing first: the 31 tests of the first build failed on the unwired module (0 calls); the outage and time tests
failed before the rounds (20 calls of 20).

Break checks (each restored exactly, `git diff` empty after): the reading kept from the rules (B1), the row's
identifiers sent (B2), dates sent as written (B3), the paid rule off (B4), the notes read before forgotten (B5), no
per-run cap (B6), a failed note marked as read by the AI (B7), the note's words in the log (B8), the drawer without the
reading (B9), a write-off note read as no work (B10), the Data tab line never saved (B11), an outage not stopped
(B12), the reading's time not counted (B13): each made its test fail.

## Runs

- tests/test_note_reader.py in the four environments, 35 passed in each: Python 3.13 with SQLite 3.53 (python3),
  3.11.1 with SQLite 3.40.0 (venv311), 3.12 with SQLite 3.45 (venv312), the newest libraries (venv-newest).
- The files covering what changed, python3: test_worked_again, test_guard_a, test_guard_a_settled, test_states,
  test_story, test_ema_reports, test_note_hold_list, test_recovered_worked (422 passed); test_runlog, test_cloud,
  test_ema_pages2, test_gap_unseen, test_archive, test_ema_ledger, test_scoreboard_year, test_skin_subs, test_uploads,
  test_guard_b_ema_side, test_guard_paid_elsewhere, test_guard_unposted_claims, test_taken_back_states,
  test_precision_guard_counts_only_standing_money (786 passed); test_runlog and test_docs again on the final code
  (101 passed, 1 skipped as before: the private-words check needs REMITWATCH_PRIVATE_WORDS).
- node tests/calc_model_check.js (79 checks) and tests/lab_review_check.js (143 checks): all pass.
- The whole suite was not run (the owner's usage this week): the integrator runs it on the integration branch.

- Second pass, python3 (3.13, SQLite 3.53): test_note_reader, test_worked_again, test_guard_a, test_docs (138 passed, 1
  skipped: the private-words check needs REMITWATCH_PRIVATE_WORDS); test_ema_reports, test_runlog (127 passed); test_cloud,
  test_ema_pages2 (107 passed).
- Second pass, tests/test_note_reader.py: 52 passed in venv312 (3.12, SQLite 3.45) and venv-newest (anthropic 2.14);
  venv311 (3.11.1, SQLite 3.40.0): 51 passed, 1 failed, the store image test, on `Connection.serialize`, which that build
  lacks (CLAUDE.md: only tests that serialize a store image may fail there; Vercel has it).
- Second pass, tests/test_runlog.py and tests/test_ema_reports.py: 127 passed in venv312 and venv-newest; venv311 122
  passed, 5 failed, every one on `Connection.serialize` (the compact image tests), as allowed there.
- node tests/calc_model_check.js (79 checks) and tests/lab_review_check.js (143 checks): all pass; static/data.js parses.
- The SDK's `messages.stream` takes `output_config` and `timeout` in every environment (anthropic 2.9, 2.12 and 2.14),
  checked from the signature with a client made on a dummy key: no request.

## Cost (estimate, no call made)

The rubric is about 450 tokens; a note with the schema's overhead about 650 to 700 input tokens and an answer about 100
output tokens. At Haiku 5.5's $0.10 and $0.50 per million: about $0.07 for the 607 notes on file today, each host that
reads them (each keeps its own salt, so each reads its own once), then a fraction of a cent a week for the new notes.

## Not done, and for the owner or the integrator

1. The trace (wip/guard-S, remitwatch/hindsight.py) is not on wip/integ, so this branch shows the reading in the
   drawer's story (its evidence table, "The story"), which is the trace of what was checked that wip/integ has. On
   merging guard-S: its A/R loop adds an `ar_note` activity with the first kind (`value=nk`); to show the reading there,
   word that activity with `note_reader.describe(r)` (the A/R rows of `fx["ar"]` carry note_said and note_by:
   states._ar selects them). On merging the trace: `hindsight.summary`'s A/R part reads `note_kind` (now the AI's kinds where it
   read the note: call, appeal, paid, denied ...) and can say who read it from `note_by`. The sentence (`note_said`)
   is patient data: before the trace's text (findings.trace) carries `note_reader.describe(row)`, check that nothing
   logs that text (the decision log scrubs a state_basis but keeps its words); the state's basis here names only the
   kind and the date for that reason.
2. A note that says the payer denied again is stored (says_denied in the reading; `denied` in note_kind beside work of
   a kind a rule acts on, else note_kind is '') and shown,
   but, as asked, no rule changed for it: a call or appeal in the same note still holds the item until a payer answer
   dated after the work, or its wait. Whether a note's own report of a new denial should bring the item back at once
   (as guard A's rule does for a denial on file) is the owner's call.
3. `other` work keeps the old handling of a note the rules cannot classify (a person reads it first), with the AI's
   sentence on the item; the state's words still say RemitWatch cannot read it.
4. The live call was never made (no AI call from this session). Check the first readings by hand on the server: the
   Data tab's line, and a few items' "Note of ... read as" against EMA. `output_config` on `messages.stream` is as
   notes.py and fax.py send it; `timeout` is the SDK's own per-request option (both in the signature of anthropic 2.9,
   2.12 and 2.14).
5. Settled by the mend: the reader's client sends each note once (`max_retries=0`), so no request outlives what the
   reading has left. If the first live runs show many API failures while the API is busy (the Data tab's "the AI could
   not read N"), lower `WORKERS` (eight at once) before bringing the SDK's retries back: retries would again let a
   stalled API hold a serverless run past its time.
6. A note left over by the run's limit is read when the next A/R report brings it (the note's text is never kept, so a
   run with no new A/R cannot read it). With weekly A/R pulls and 400 a run, the 607 notes on file today take two
   pulls on each site; raise the setting on the server for one pull if wanted.
7. Each site with a key reads its own notes (its own salt): a site whose `ANTHROPIC_API_KEY` is set for the visit-note
   review reads its A/R notes too, unless `REMITWATCH_AR_NOTES_PER_RUN=0` there.

## Leftovers (3 Dec 2026, handoff item 4)

1. The unread count. When a run could not read (the client could not be made, the site has no key, or the reading is
   off), `prepare_account` returned before it loaded the notes already read, so the A/R reader counted every note on the
   A/R as not read, including notes read on earlier runs: the Data tab said "the AI could not read 3 notes" when one was
   new. It now loads the readings first, whatever the run can do. Test:
   `test_notes_read_on_an_earlier_run_are_never_counted_as_not_read` (the three cases, both store kinds). Broken on
   purpose (the old order): all six fail with `{'api_error': 3}` and `unread: 3`; restored, they pass. The readings table
   exists by then: `apply_ar` runs `ensure_schema` before `prepare_account`, its only caller.
2. The note's sentence. The AI's sentence (`note_said`, `ema_note_readings.said`) has one reader outside this module:
   story.py's drawer row, built when the page asks. The trace words an A/R note as "a billing note in EMA's A/R report"
   with the note's kind code only; the trace's record keeps fixed labels (`SAID`), never note text. The privacy test in
   tests/test_runlog.py does not reach this path (its planted note is never read into an item's state), so a new test
   does: `test_the_ai_sentence_of_a_note_reaches_the_drawer_only_never_the_state_the_decision_log_or_the_bundle` (both
   store kinds). An invented lower-case word in the sentence (a capitalized one is masked by the scrubber as a name, which
   would hide a leak) reaches the drawer and nothing else: the item's state, basis and trace, the decision log, the
   trace's tables and the bundle. Broken on purpose twice (the sentence put into the state basis; into the bundle's
   misses part): each fails; restored, both pass.
3. Seen while breaking it, not fixed here: the bundle's scrubber kept a month and day with no year ("4/27") from the
   broken-in sentence. Nothing puts note text in the bundle today, but a log line with such a date would keep it. For
   the next unit on runlog's scrubber: decide whether a bare month and day is masked.
