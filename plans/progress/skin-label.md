# Unit skin-label: the owner's decision of 29 Nov 2026 (policy off by default, the Skin substitute label)

Branch `wip/skin-label` from the local merge 72b76e7 (main 4ef22b8 plus wip/skin-subs), one release with it:
`cloud.SERVING_BUILD` stays "13" (its comment names skin_kind). Worktree `$S/tk/wt/skin-label`, private folder
`$S/tk/units/skin-label` (mode 700, invented data only; no private world opened).

## The owner's decision (29 Nov 2026)

"Skin subs should be able to be worked if they are within the claim window, but they should have a label attached to
clearly indicate it's a skin sub case." So: the 28 Nov policy is off unless the owner turns it on, and every item that
involves a skin substitute carries a label that changes nothing else.

## Done

- `states.skin_policy`: no record means off (`on` False, `default` True, `by` and `at` empty). `states.skin_on_at`: off until
  the owner switches it on, then as the newest switch on or before the day left it. A recorded switch works as before.
- The label's one rule: `states.skin_kind(item)` ('product', 'application' or None) over `codes.skin_substitute_kind(code)`
  (any case, spaces, a modifier; Q40xx and C9xxx never). Stored as `findings.skin_kind` ('' for none) in detect's save
  loop for every item (`_set_states`, before the state); not tracked by the decision log (`runlog.TRACKED`).
- API: `FINDING_COLS` gains `skin_kind` (NULL on an older store); `_with_skin` labels a row saved before the column from its
  own codes by the same rule (evidence read for an item with no line); the list, `/api/findings/{id}` (and an archived
  item), `/api/claims/view` (`_label_skin`), both CSV views (a "Skin substitute" column). The dashboard's copy carries it.
- Pages: `features.js` `skinTagHtml` (hover and accessible name in the owner's words), the Work row beside the code, a
  third line on the phone card (`td.skin-ph`), the panel head, Find a claim's items (`claim.js` `claimItemHtml`), the
  takebacks list; `rw.css` `.skin-tag` (outlined, text-2, no height). The state menu offers no skin list and says "Any
  state" while nothing is held. The policy panel says it is off, the label, and what turning it on does.
- Weekly report: no skin section while the policy is at its default with nothing held or written off under it.
- Docs: README ("Skin substitute label", the policy off unless turned on), docs/OPERATIONS.md.
- Tests: tests/test_skin_subs.py turns the policy on explicitly (`owner_turns_it_on`, the store fixture and the site
  world; `bare_store` has no record); the one test that asserted on by default asserts off by default.

- Tests: tests/test_skin_label.py (68 cases: the rule at every edge, no-line items, every category and state, no decision
  row, every figure the same with the policy off as with no policy at all and with the label column emptied or gone, then
  the policy turned on sets aside exactly what it did; the lists, panel, Find a claim and both CSV views on a server and on
  the dashboard's copy, on a store saved before the column and one with no column at all; Work's counts and Results the
  same with and without the column on both hosts; the weekly report with no skin section while off; contrast measured
  from rw.css in both themes; the phone rule). tests/skin_label_check.js (13 checks, run from pytest). tests/test_features.py:
  the raw export's header now carries "Skin substitute" in place of the store's own column name.
- Break and restore: 28 breaks (`$S/tk/units/skin-label/breaks.py`, private), each fails its test; `git diff` clean after.
- Browser (private, invented world, `$S/tk/units/skin-label/label_page.py`): at 1366 and 1400 px skin rows and plain rows
  are both 56 px high, the payer and amount columns sit at the same x and width on every row, one tag shown per row and
  never cut; at 390 px a skin card is 83 px (a third line) against 60, the payer and amount boxes unchanged. Contrast of
  the tag's words on the row: 7.69 to 1 light, 8.4 to 1 dark (rw.css tokens: text-2 on surface, surface-2, surface-3 and
  bg all at 4.5 or more, held by the test).

## Half done / next

- Nothing in this unit's scope. For the orchestrator: the four environments on the final tip, the merge to main with the
  merge commit 72b76e7 as one release, and both sites' /api/health. With no switch on file the live sites hold nothing and
  label every skin substitute item at the first page after the deploy (derived from the row's codes) and in the store from
  the first analysis.

## Numbers

- tests/test_skin_subs.py 169 passed; tests/test_skin_label.py 68 passed; the touched API, pages and log files (test_api_review,
  test_cloud, test_ema_pages2, test_features, test_resolution, test_review7, test_review_rates, test_ema_pages, test_desk,
  test_runlog, test_style) 401 passed, 1 skipped after the export header update.
- Node: calc_model_check 79 true 0 false; lab_review_check 143 true 0 false; skin_late_row_check, skin_pages_check,
  skin_label_check exit 0. test_docs with the private words: 41 passed.
- Full suite, python3 (3.13, SQLite 3.5x), at 32fda49: 5538 passed, 29 skipped, 1 xfailed in 30:54.
- Python 3.11.1 with SQLite 3.40.0 (`$S/fix/venv_sqlite340`), the touched files (test_skin_label, test_skin_subs, test_features,
  test_style, test_desk, test_ema_pages): 310 passed, 1 failed and 65 errors, each of the 66 the missing
  Connection.serialize of that build (the compact store kind and the store image test).

## The review round (29 Nov 2026, reviewed tip 08fbd5b; private folder `$S/tk/units/skin-label-fix`)

Each finding checked against the branch with the reviewer's own checks and tests (invented data), then fixed worst first.

- r-1 (high, verified: 4 of 6 page checks false, WHOLE had no mixed flag). The label's words follow the work, from one place
  for both hosts: `states.skin_owed` (a refund owed or a payment to post: SKIN_OWE_RULES, CREDIT_BALANCE, REMIT_NOT_POSTED,
  a refund item), `states.skin_mixed` (an item with no line that stands for other services beside the skin substitute),
  `states.skin_code` (the skin code the words name, never a visit's code on a whole-claim item). `api._with_skin` adds
  `skin_code`, `skin_owed`, `skin_mixed` (`api.SKIN_WORDS`), `_label_skin` copies them (Find a claim, Results, the policy
  page), the raw CSV leaves them out. features.js `skinTagSay`: owed says "money the practice owes back or must post. Work it
  as usual."; mixed says "on a bill with other services that are still worth chasing. Check the skin substitute part before
  you work it."; any other labeled item keeps the owner's words. Takebacks and fees keep the owner's words (disputing one is
  chasing money); their posting state (credit_unposted_takeback) is owed.
- r-2 (medium, verified: amount 4 px off on skin rows). The hidden last cell is gone: td.num is the last cell again.
- r-3 (medium, verified: tag cut beside the docked panel). The tag comes first on the What line, then the code; one short
  word set ("Skin substitute") for both kinds; the hover and screen-reader words keep "application".
- r-4 (medium, verified: skin cards 83 px against 60). The phone card keeps two lines: a short copy ("Skin sub", the owner's
  own words) beside the amount, hidden at every other width; the amount never gives way (the copy does). The reviewer's idea
  (the tag inside td.what .l1) was measured first: that cell is 79 px at 390 px, narrower than the 94 px tag, so it would be cut.
- r-5 (medium, verified: Results' list rows had no skin_kind on all 4 hosts; the archived panel drew no tag). `api._label_skin`
  runs on /api/results/list and /api/ema/policy/items; the tag is drawn in results.js rsOpenList, policy.js polItems (table and
  phone list), data.js dtItemsOpen (table and phone list; /api/findings already labels them) and ops.js opArchivedItem.
- r-7 (low, one-line, fixed): `codes.skin_substitute_kind` labels a facility's C5271 to C5278 as applications (the owner's
  words cover every item that involves a skin substitute). The label only: the policy's scope keeps 15271 to 15278 (a test
  holds it). If the owner wants them out of the label, revert that one line and its EDGES rows.
- r-8 (low): `SKIN_OFF_DECIDED` (never read) removed. The rest (Today, Results, the report and the basis naming the switch
  day instead of 28 Nov) waits: it only shows once the owner turns the policy on, the held item's own evidence already says
  "on since <switch day>", and it touches four places and their checks.
- r-6 (low) waits: on a phone the takebacks list's payer cell (65 px) cuts the tag; fixing it needs new markup and phone CSS in
  a list that has no page check yet (pull out a takebackRowHtml first). The item's panel shows the tag whole.

Tests: tests/test_skin_label.py gains the r-1 rule tests (skin_owed, skin_mixed, skin_code at the edges, JSON and dict evidence),
the API's words on both hosts with and without the column, Results' lists and the policy items route on both hosts, the C527x
edges and the policy-scope guard, the phone CSS rule (the old third-line assertion now asserts two lines, as r-4 decided), and
a browser test (tests/skin_label_layout.js, skipped without Playwright). tests/skin_label_check.js now holds the tag first,
the phone copy and the last cell, the words by work, and the tag on Results, the policy page, the Data tab and the archived
panel (23 checks). tests/test_features.py's names-hidden test allows the label's word keys (codes and yes or no).
Breaks: the reviewer's checks and the new tests fail at 08fbd5b; 13 targeted breaks (`$S/tk/units/skin-label-fix/breaks.py`)
each fail their test and restore exactly.

Numbers for the review round (at 439eb02, the same code as the tip below):
- python3 (3.13): tests/test_skin_label.py 104 passed. The touched files (test_api_review, test_claims, test_ema_pages,
  test_ema_pages2, test_ema_wiring, test_hooks, test_last_day, test_last_window, test_practice_day, test_repair,
  test_workable, test_features, test_skin_subs, test_results, test_desk): 997 passed, 1 skipped. The page tests that load the
  changed pages in a browser (test_panel, test_shell, test_hotfix2_pages, test_hook_review, test_ask_page, test_routes):
  128 passed. test_docs with the private words and test_style: 53 passed (no new style attribute).
- Python 3.11.1 with SQLite 3.40.0, the touched files (test_skin_label, test_skin_subs, test_features, test_style, test_desk,
  test_ema_pages, test_results): 537 passed, 1 failed and 65 errors, each of the 66 the missing Connection.serialize of
  that build (every [compact] case and the store image test), the allowed failure there.
- Node: calc_model_check 0 false, lab_review_check 143 true 0 false; skin_label_check (23 checks), skin_late_row_check,
  skin_pages_check, one_payer_row_check exit 0; skin_label_layout (a browser) exit 0.
- Not run in this unit: the newest-libraries venv and Python 3.12 with SQLite 3.45, and the full suite (the orchestrator's,
  on the final tip).
