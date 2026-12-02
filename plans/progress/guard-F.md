# guard-F: "Already worked or paid?" and the patterns report

The owner, 1 Dec 2026: the practice manager keeps opening items that were already worked or paid; "learn and encode
every single pattern". Rules fix the patterns found so far (other units). This unit gives the billers one click to say
so on any listed item, takes the item off everyone's list at once as that person's decision, and turns the reports into
a patterns report that shows what to encode next and which similar items are still listed.

Branch `wip/guard-F` on 52cf5eb (worktree in the session's scratchpad, fx/guard-F). Not pushed.

## What

- `remitwatch/mistakes.py` (new): the seven choices (REASONS), the table's rules, apply_report / apply_undo (any copy of
  the store), the counting (counted, figures, list_entries), the pattern (signal, payer group, procedure code, CARC group)
  and its SQL, the hint's words, the weekly line, the bundle's counts, the track record's summary.
- Storage: `item_reports` in `store.DDL` (server store, compact store image, dashboard copy alike); `cloud.SERVING_TABLES`
  carries its rows; `detect` moves a report with the item's money to its heir; `runlog.PEOPLE_COLUMNS` learns its names.
- A person's decision: `actions.apply_status` (Paid with $0.00 recovered; "waiting on the payer" is Sent, so the self-check
  open_and_closed holds when it comes back on its day), a `manual` history line, an `item_decisions` row with the reason
  (`runlog.record_changes(commit=False)`, inside the request's transaction). A later status ends the report
  (`actions.end_reports`): the later decision wins, both stay on record. Journal kinds `report`, `report_undo` on Vercel.
- State rule (`states._reported`, rules only): done; or waiting until the follow-up day, then Work now that day unless a
  payer answer dated after the report came (a reversal alone is none); a payment after a waiting report closes its Sent as
  Paid as for any Sent. The lists read a fresh report's own state before the next run (`api._fresh_state`).
- API: `POST /api/findings/{id}/report` and `/report/undo` (both hosts; only an item on a list; 409 for a fax going out or
  a run's own change since the page was drawn), `GET /api/results/mistakes` (by reason, week by week, by pattern, each
  pattern's similar items counted through the Worklist's own filter, `api.similar_listed`), the `pattern` filter on
  `/api/findings`, `/api/desk`, `/api/worklist/counts` and the CSV, the `mistake:*` lists of `/api/results/list`, the
  hint `similar_report` on list rows and in the panel, `report` and `reportable` in the panel. A spot check's disagree
  with already_worked or already_paid reports its item (`api._report_from_spot`); older answers count as they are.
- Counting (`results`): the open book's closure "reported"; a report's Sent is never work in RemitWatch (no bucket a);
  never lost after the deadline while the report stands; never given up (a person's decision). `selfcheck` keeps a report's
  wait out of its own waits and adds `listed_by_mistake` to the track record. Today's Sent follow-ups (30 days) leave a
  waiting report out until its own day and for good once answered (`insights.report_kept_away`, the `followup` filter).
- Pages: the row's button (desk.js, beside the second line of What happened where it fits whole: see the mend below;
  always in the item's panel), the choice in the page's dialog (one click each, note, follow-up day), the panel's box with
  "Put it back on the list" (index.html calls desk.js reportDrawerHtml / bindReportDrawer), the hint under a similar row
  and in its panel, the Worklist's pattern chip, the Results panel "Listed by mistake" (results.js), the Progress card
  "Listed by mistake" (features.js). CSS in rw.css.
- Weekly report: one line (`report.mistakes_section`). Bundle: `listed_by_mistake.json`.
- Docs: README.md (the button), ARCHITECTURE.md (the table, both hosts), docs/OPERATIONS.md (reading the patterns report,
  turning a pattern into a rule), docs/TROUBLESHOOTING.md (when reports pile up).

## Tests

- `tests/test_listed_by_mistake.py` (52): each choice on both hosts (server store; Vercel's journal and dashboard copy),
  refusals, the follow-up day's return before a run, undo, two people at once, a report racing a status, journal entries
  folded in order, later runs on both store kinds (the file store and the compact image: kept, returns with no answer,
  stays away when a payer answer after the report arrives, denied again or paid), the heir, the counting (not recovered,
  written off, lost, given up; counted apart by reason and week; the money unchanged), the patterns report and its
  similar items equal to the Worklist filter's list and count line, every number's list, the hint and its absence, only
  a listed item, unicode and the longest note, the spot checks (new and older answers), the weekly line and the bundle,
  no work and no late loss for a waiting report, no 30-day Sent follow-up, the dashboard copy, the practice's week, and the pages in a browser
  (tests/report_page.js through node: button, note, choice, hint, drawer, undo, waiting, panel, similar, phone).
- `tests/test_runlog.py`: both planted-data cycles now carry a report whose note names the planted patient (server: applied
  to the store; Vercel: a journal entry folded in by the next run); no byte of any log, manifest or bundle holds it.

## Break checks (each broken on purpose, its tests failed, restored with git checkout, git diff empty)

B1 the report's state rule; B2 waiting as Sent (as Paid the self-check held the run); B3 the open book's closure; B5 the
CARC group in the pattern; B6 a report's Sent as no work; B7 no loss made late; B8 only an item on a list; B9 a later
status ends the report; B10 the spot check's answer reports; B11 the hint; B12 the report follows the money to its heir;
B13 the waiting report's day in the lists; B14 and B15 the Sent follow-ups' list and Today's count; the phone hint's
width (CSS). The practice's week test passes with or without the line it was written for: results.week_of already dates a
moment on the practice's calendar, so it stays as a guard, not a fix. Privacy: putting the note into the decision log's evidence, or unscrubbed into the bundle's part, still
leaves no planted byte (the scrubber and the bundle's second pass mask it): the planted test stays green by design, two
layers deep.

## Environments (at 4b4f454, before the mend)

- `tests/test_listed_by_mistake.py` (52) and `tests/test_runlog.py` (61): 113 passed on python3 (3.13, SQLite 3.53), on
  3.12 with SQLite 3.45, and with the newest libraries (venv-newest).
- 3.11.1 with SQLite 3.40.0: 106 passed, 7 failed, every one an AttributeError on Connection.serialize or deserialize (the
  compact store image), as CLAUDE.md allows: three of this unit's later-run tests on the compact store, and four of
  test_runlog.py that fail the same way on the base commit 52cf5eb.
- Related files in python3, after the last change to each: 838 passed (results, scoreboard, recovered, this week,
  selfcheck, states, status and sends, people, decisions), 671 passed (desk, ui pages, style, shell, parity, EMA pages,
  workable, insights, payer rules, skin, one definition, practice day, coverage, cloud, API review, diagnose, runlog,
  decisions review, last day), and 798 passed, 1 skipped (the page, insights, results, selfcheck and docs files again after
  the last page changes).
- Node checks: calc_model_check.js and lab_review_check.js pass.

## Pages checked at 4b4f454 (screenshots in the scratchpad only, never committed)

The Worklist at 1400 px (the button on every row, the hint rows), the choice dialog, the panel after a report (box and
Put it back on the list), the Results panel (totals, by reason, week by week, by pattern with the rule and similar
items), the Worklist opened from the similar items' link (one row, the pattern chip), and at 390 px the cards with the
button, the hint at the card's width, the dialog and the Results panel (no sideways scroll).

## Mend (an independent check of 4b4f454 found five blocking problems)

Each confirmed with a failing test first (invented data), then fixed, then broken on purpose and restored.

1. The row's button cut the owner's Skin substitute tag beside the docked panel and broke two tests of
   `tests/test_skin_label.py` (`skin_label_check.js`: row_tag_first, application_words; `skin_label_layout.js`:
   tag_whole_docked). The What cell's second line is `<span class="l2">` again, exactly as before the unit; the button sits
   beside it in a grid (`.wk-what`) and shows only where the What column has room for it whole beside the tag and the code
   (a container query at 16.5rem: the button is 157 px, its gap 8, the tag about 95). Beside the docked panel, on a narrow
   laptop (the What column is 219 px at 1280 px) and on a phone's card the item's panel has the button; a phone's card
   keeps its two lines (60 px, was 84). Measured: shown and whole at 1366 px and wider with no panel, the tag whole at the
   threshold. `tests/report_page.js` gains `docked` (no row shows a cut button; the panel's button opens the choice) and
   its `phone` check opens the item's sheet for the button and checks the cards keep their two lines.
2. A payment after a waiting report closed it as Paid but left the report in force, so "Put it back on the list" reopened
   a paid item and dropped its recovery. A report is in force only while the item stands as it left it
   (`mistakes.in_force_sql`; `is_in_force` for the items a run is deciding and for a journal entry): its newest status
   change, at the report's moment, to the report's status, with no automatic note (the run's Paid can fall in the very
   second of the report). Nothing is written when the run supersedes it, so a self-check that holds the run brings the
   report back with the item. `states._rw`, `results.year_figures`, the lists' fresh state (`api._report_col`), the panel
   and the undo all read that one rule. The undo API refuses with "This item changed since your page loaded: it is now
   Paid. It was not changed." (409); an undo folded from the journal after that run is a `not_applied` line in the item's
   history, and the report stays on record, not undone. It still counts as listed by mistake (the person's word then).
3. Reports were counted as sent or paid on Today ("Sent or paid this week": a report's status line and its undo's are
   left out, `mistakes.report_event_sql`), on the Progress page (Paid back, paid later, average days to payment, Being
   worked, the share paid back, by payer: an item whose report is in force is a row of its own, `reported`,
   `mistakes.reported_sql`, shown as the card "Listed by mistake") and in the weekly report's items by status (a row
   "Listed by mistake"). A person's own Sent still counts.
4. The hint on similar items missed the spot checks a serverless host keeps in its state folder (its dashboard copy holds
   none). The lists and the panel read them where the host keeps them (`api._spot_rows_here`): a server's store; on
   Vercel the state folder, read again by an instance every `api.SPOT_HINT_SECONDS` (15, as often as it looks for the
   journal), at once after an answer there, and from the reports alone (the error logged) when storage does not answer.
5. `remitwatch/mistakes.py` quoted the owner with the practice manager's first name: it says "the practice manager" now.
   `git grep -iw` finds the name nowhere in the tree.
6. Found while checking the pages (not one of the five), fixed the same way: on a phone the hint sat 8 px under its own
   card and 4 px over the next, so it read as the next item's (the group row's margins, later in the same block, won over
   the hint's). `tests/report_page.js` checks each hint is nearer its own card: it failed before the fix (8 above, 4
   below) and passes after (2 above, 8 below). The Progress card's words were made plain at the same time.

### Tests (all in `tests/test_listed_by_mistake.py`, 52 to 64)

- `test_a_payment_that_closes_a_waiting_report_ends_it_and_nothing_puts_the_paid_item_back` (server; Vercel with the
  journal folded into the store image, the run, the dashboard's copy saved and loaded again): no report in force, no
  button, 409 with the words above, the Paid and $80.00 stand run after run, no `report_undone`, still counted.
- `test_put_back_pressed_before_the_run_closed_the_item_as_paid_is_kept_out` (file store and compact image; the run's
  Paid a second later or in the same second as the report): the Paid stands, the `not_applied` line, not undone, read
  again changes nothing, the next run keeps it.
- `test_a_report_is_never_sent_or_paid_on_today_the_progress_page_or_the_weekly_report` (both hosts).
- `test_a_spot_check_answer_that_reported_nothing_gives_the_hint_on_both_hosts` (the check's probe: an older answer in
  each host's own place) and `test_an_answer_on_an_item_no_longer_listed_gives_the_hint_at_once_on_both_hosts` (through
  the API, the instance's own answer read again at once).
- On 4b4f454 the new tests gave 8 failed (both hosts for 2 and 3, both store kinds for the undo, serverless for 4) and
  2 passed (the server's hint). The name: `tests/test_docs.py::test_private_words_stay_out_of_the_repository` with
  REMITWATCH_PRIVATE_WORDS naming the outside list plus the manager's first name in its two forms failed on
  `remitwatch/mistakes.py` ("word on line 256 of the list") and passes now. The outside list itself lacks the name: the
  copy used is `guard-F_mend/tools/private_words_plus.txt` in the session's scratchpad.

### Break checks of the mend (each broken in a second worktree, its tests failed, restored with git checkout, git diff empty)

M1a the button back inside the What line (`test_skin_label.py` nothing_else_moves: failed); M1b the button shown at any
width (never_cut: failed); M2a the undo's own check of the run's change (kept_out: 4 failed); M2b in force as "not undone
or ended" (never_sent_or_paid and kept_out: failed); M2c in force by the moment alone (kept_out same_second: failed; the
first try passed, so the test now folds the undo after a same-second Paid too); M2d the panel's report by the old rule
(payment_that_closes: failed); M3a Today's week counts a report; M3b Progress counts it as paid or worked; M3c the weekly
table counts it as Paid or Sent (each: never_sent_or_paid failed); M4a the hint without the host's spot checks
(reported_nothing and no_longer_listed: serverless failed); M4b an answer here not read again at once (no_longer_listed:
serverless failed); M5 the name back in mistakes.py (the private words test with the list above: failed); M6 the phone
hint's margins (pages_report: failed). All caught.

### Environments of the mend

- python3 (3.13.18, SQLite 3.53.1), the full suite on 10c036c in two shards: 6131 passed, 2 skipped, 1 xfailed, 1 failed:
  `tests/test_panel.py::test_the_panel_works_without_a_browser_box_from_the_keyboard_and_at_once[server-390]` (after Let go
  the panel had not walked on yet, with the machine's load at 7 on 4 cores). The same test passed three times in a row
  alone (all four of its cases each time), and again on e2ec941 below.
- 3.12.3 with SQLite 3.45.1, and the newest libraries (venv-newest: 3.13.18, FastAPI 0.165.0, Starlette 1.10.0, the
  latest releases): the 23 related files (this unit's, skin label, runlog, docs, style, desk, features, api review, recovered
  reviews, decisions review, results, scoreboard year, states, selfcheck, insights, workable, EMA pages, cloud, ui pages,
  review rates, this week, status and sends) all passed in both.
- 3.11.1 with SQLite 3.40.0: the same 23 files; every failure is an AttributeError on Connection.serialize or deserialize
  (the compact store image), as CLAUDE.md allows. In the 22 files that exist on the base commit the 49 failing tests are
  exactly those that fail on 52cf5eb in the same build; the other 5 are this unit's compact-store cases (later runs, and
  the undo kept out).
- After the second round (e2ec941), in the four environments, this unit's file (64), skin label (104), style, features, ui
  pages, desk, docs and panel: 289 passed and 1 skipped on python3, the newest libraries and 3.12 each (the panel's four
  cases among them, so the 3.13 one above was the load). On 3.11.1 the only failures are serialize or deserialize ones:
  the unit's 5 compact-store cases, the skin label's 5 compact-store errors and the panel's 2 serverless cases (the same
  2 fail on 52cf5eb in that build).
- Node checks: calc_model_check.js and lab_review_check.js pass; skin_label_check.js and skin_label_layout.js pass.

### Pages checked (screenshots in the scratchpad only, never committed)

The Worklist at 1400 px (the button whole on every row, the tag line as before), beside the docked panel at 1400 px (no
row button, the panel's button opens the choice), at 390 px (cards of two lines, no row button, the hint under its own
card, the sheet's button opens the choice and it fits), the Progress page with two reports (Paid back $0, Being worked
$0, the card Listed by mistake $160 with 2 items) and Today (Sent or paid this week $0, 0 items).

## What is left

- The patterns report shows what to encode; encoding the patterns themselves is the other units' work (rules only).
- Not measured on the private copy of the real store (no reports exist there yet).
- The outside list of private words (REMITWATCH_PRIVATE_WORDS) does not hold the practice manager's first name; the mend's
  check used a copy with it added in its two forms. Add it to the list the release checks use.
- `cloud.SERVING_BUILD` was not raised when `item_reports` joined `SERVING_TABLES`: a dashboard copy built before the
  release makes the table itself when the first report is applied to it, and the next run's copy carries it. Raise it at
  integration if a fresh copy is wanted at once (other units may raise it too).
