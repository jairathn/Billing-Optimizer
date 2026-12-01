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
- Pages: the row's button (desk.js, on the second line of What happened; on a phone's card too), the choice in the page's
  dialog (one click each, note, follow-up day), the panel's box with "Put it back on the list" (index.html calls
  desk.js reportDrawerHtml / bindReportDrawer), the hint under a similar row and in its panel, the Worklist's pattern
  chip, the Results panel "Listed by mistake" (results.js). CSS in rw.css.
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

## Environments (final, at the head of the branch)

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

## Pages checked (screenshots in the scratchpad only, never committed)

The Worklist at 1400 px (the button on every row, the hint rows), the choice dialog, the panel after a report (box and
Put it back on the list), the Results panel (totals, by reason, week by week, by pattern with the rule and similar
items), the Worklist opened from the similar items' link (one row, the pattern chip), and at 390 px the cards with the
button, the hint at the card's width, the dialog and the Results panel (no sideways scroll).

## What is left

- The patterns report shows what to encode; encoding the patterns themselves is the other units' work (rules only).
- Not measured on the private copy of the real store (no reports exist there yet).
- With the item's panel docked beside the Worklist, the row's button is cut to "Already..." (the panel has the button).
