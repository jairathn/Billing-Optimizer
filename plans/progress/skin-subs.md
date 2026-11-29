# Unit skin-subs: the owner's skin substitute policy and the late-date label

Branch `wip/skin-subs` from origin/main (dee2101). Worktree `$S/tk/wt/skin`, private folder `$S/tk/units/skin` (mode 700,
invented data only: no private world was opened).

## The owner's decision (28 Nov 2026)

"Skin subs should be flagged separately. We aren't going to get those back." Built as an owner-approved policy, by rules only.

## Done

- `codes.is_skin_substitute_product` (HCPCS Q4100 to Q4999, A2000 to A2999; never Q40xx, never C9xxx) and
  `codes.is_skin_substitute_application` (CPT 15271 to 15278). `SKIN_SUBSTITUTE_RE` (the pricing family) is unchanged.
- `states.py`: `SKIN_KEY` (meta `policy:skin_substitutes`), `SKIN_RULE` (`skin_substitute_policy`), `SKIN_BASIS` ("Not pursued:
  the owner's decision for skin substitutes (28 Nov 2026)"), `skin_policy(conn)` (the record; none saved: on, "the owner",
  2026-11-28), `skin_scope(fx)` (a line by its billed code; a claim-level item only when every code is covered; an application
  only beside a product on the same bill and date: the bill's 835 lines, its 837 sends, EMA's lines of the claim, the item's
  own codes), `_skin_policy(fx, res)` run in `decide()` after the ordinary rules: the four claim categories only, never a
  credit, takeback, posting or fee (SKIN_NOT_RECOVERY, SKIN_OWE_RULES), only open states (work now, waiting, can't be
  checked), never a person's decision (res person, a status a person set, To do included, a fax out through RemitWatch).
  (Review round: `owner_policy = 'skin_substitute'` now marks a covered item's write-off made on a day the policy was in
  force, see below.) `skin_on_at(pol, day)`: whether the
  policy was in force on a day (from 2026-11-28, as the newest switch on or before it left it, on the practice's calendar).
  An item whose last window closes while the policy holds it stays accepted under the policy's rule, whatever the switch
  says later (never Expired, never lost to the deadline: the owner let it go); one whose window closed before the decision
  or while the policy was off keeps its Expired.
- `detect.py`: findings columns `owner_policy`, `late_until`, `late_kind` (EXTRA_FINDING_COLS), stored by `_set_states`. The
  decision log records each move as kind `state`, rule `states:skin_substitute_policy`, the rule version, the line and claim
  keys and the (scrubbed) basis, before and after.
- `actions.apply_skin_policy` and journal kind `skin_policy` (newest by time wins, every change kept with who and when,
  none dropped: the closed items read the switch of their own day).
- `pipeline.people_changed_since_detection`: a switch saved after the last run asks for the next one (both hosts).
- `api_ema.py`: `GET /api/ema/policy` carries `skin` (record, pending, scope words, items n/cents/recoverable, by payer and
  reason); `POST /api/ema/policy/skin` {on, name}: owner only (require_owner, its own refusal words), require_xhr; server
  writes under BEGIN IMMEDIATE, Vercel through the journal.
- `api.py`: FINDING_COLS adds `state_rule, owner_policy, late_until, late_kind`; state filter `skin_policy`; desk tile
  `skin_policy`; a live list leaves the policy's items out unless it asks for accepted or skin_policy (`_skin_aside`);
  `/api/brief` carries `skin_policy` (results.skin_policy_figure).
- `insights.py` (`_not_skin`): work, batches, to_decide, missed leave the policy's items out (Today's plan).
- `results.py`: `skin_policy_figure` (n, dollars, still inside a window, by payer, by reason, written off in EMA, the record);
  in the scoreboard and the weekly email lines. Given up: the live figure leaves out the items the policy holds and every
  write-off made while it was in force (`owner_policy`); week by week (`given_up:weeks`) a write-off made before
  2026-11-28 or while the policy was off stays in its week (review round, below).
- `selfcheck.given_up` leaves the policy's items out (its stored weeks stay as they were).
- `report.py`: due, appealable, correctable leave the policy's items out; a section "Skin substitutes, not pursued (the
  owner's policy)" by payer and reason with what is still inside a window.
- `story.py`: the verdict's why and the next step's words (where the switch is, who may use it; for an item whose window
  closed under the policy: it stays let go even if the policy is turned off).
- `alerts.deadline_rule`: the weekly "reaches its filing deadline" alert leaves the policy's items out, and the claims of a
  rate pattern it holds.
- `cloud.SERVING_BUILD` 13 (the three new findings columns reach the dashboard's copy).
- Pages: `desk.js` (the late-date label in the Due column: "Reopen by <date>", "Correct by <date>", marked late, the basis on
  hover; the "Skin substitutes, not pursued" group beside the counts with its list; rows say "Not pursued"), `today.js` (one
  quiet line), `policy.js` (the owner's switch panel; turned off, it still names the items whose windows closed while it
  was on), `results.js` (the figure under the scoreboard), `rw.css` (one rule).
- Docs: README ("What you get") and docs/OPERATIONS.md ("Skin substitutes (the owner's policy of Nov 28, 2026)").
- Tests: `tests/test_skin_subs.py` (137 cases at the build, 169 after the review round, both store kinds, both hosts),
  `tests/skin_late_row_check.js` (the Due column), `tests/skin_pages_check.js` (Today's line and the policy panel),
  `tests/skin_policy_page.js` (review round: the list and the switch in a browser).
- Break and restore: 27 breaks, each fails its test; three guards no test held at first (a person's status with no event on
  file, an older switch folded in after a newer one, the live lists other than the policy's own) now have their cases. `git
  diff` clean after each restore.
- Later in the round: CLAUDE.md's rule on caught errors (the switch's record that does not read, in actions and
  pipeline, and the serverless storage refusing the journal entry are logged through runlog.caught); the weekly report
  still counts what the policy let go after the owner turns it off, and dates the switch on the practice's calendar; tests
  that the record travels in the store image and the dashboard's copy, and that the policy's items stay findable (Find a
  claim, their own link) on both hosts. 33 breaks in all, each fails its test, `git diff` clean after each.
- Suites: the full suite in the four environments at 2386fda (python3 5227 passed, 29 skipped, 1 xfailed; newest
  libraries 5254 passed, 2 skipped, 1 xfailed; 3.12/SQLite 3.45 5254 passed, 2 skipped, 1 xfailed; 3.11.1/SQLite 3.40:
  every failure is the missing Connection.serialize but one timing-dependent page test, see Left), the two node checks
  (79 and 143 true, 0 false), test_docs with the private words. At the tip (0198509): the full python3 suite again (5232
  passed, 29 skipped, 1 xfailed), and the touched files' tests (test_skin_subs, test_cloud, test_ema_wiring,
  test_features, test_plan_rates, test_practice_day, test_swing) with the newest libraries (498 passed), on 3.12 (498
  passed) and on 3.11.1 (416 passed; each of the 20 failures and 62 errors is the missing Connection.serialize).
- Demo site (invented data, port 8841, deleted after): plans/tools/ui/checks.js on Work, Today, Write-off policy and
  Results at 1400x900 and 390x844, light and dark: 16 checked, 0 failed. A browser walk: the owner's switch asks the
  owner's password, turns off ("Turned off by", "The next analysis applies the change") and on again; the Work group shows
  3 and lists 3 rows saying "Not pursued"; the panel says the basis and where the switch is; a row open only under a
  reopening shows "Reopen by <date>" and late. No script error.

## Review round (two reviews at 90fd509: s-1 to s-8, b-1 to b-8)

Each finding verified on invented data with the reviewer's own test or page check (`$S/tk/units/skin-s`, `$S/tk/units/skin-b`),
then fixed, its test ported into `tests/test_skin_subs.py` (or the node checks), broken on purpose and restored.

- s-1 (high): a patient's payment on a denial the payer put on the practice (rule `patient_paid_co`: appeal it or refund the
  patient) stays in Work now. `SKIN_OWE_RULES` adds `patient_paid_co`: a state whose next step is a refund to a payer or a
  patient, or a posting, is never the policy's.
- s-2 and b-2 (high, one fix): `owner_policy` now marks a write-off EMA made on a day the policy was in force
  (`written_off_on`, `skin_on_at`), whatever the item's state, and never changes when the switch moves later. Turning the
  policy off never moves a write-off made under it back to given up; turning it on again never takes a write-off made
  while it was off out of its week; a write-off made before the decision on an item already expired stays given up. The
  weeks keep the write-offs of the items the policy holds as they were (`given_up:weeks`). b-2's second half: the policy's
  figure adds the write-offs it covers on items it does not hold (`given_up:skin`), in the scoreboard, the weekly mail
  ("Skin substitutes written off in EMA while the owner's policy was in force, on N items it does not hold") and the weekly
  report's section. In the live figures each skin substitute write-off counts once: under the policy or as given up.
- s-3 and b-1 (medium, high, one fix): a rate pattern (routine-rate review, repricing request: no line, no date of
  service) is the policy's only when every code it names is a product (`_pattern_codes`: its codes, its evidence's codes and
  its claims' codes). An application code's pattern never is. Tested on the Detector's own output (file store and compact
  image), with a visit code as the control.
- s-4 and b-5 (medium, one fix): work and decisions a person recorded in EMA, on the A/R or by a bill sent again (an appeal
  waiting on the payer, a call, a billing note, a follow-up date, a decision not to appeal) keep the item theirs.
  `_work_seen` is the rules' own definition, now shared by `_decide` and `_skin_policy`.
- s-5 (medium): an item that had already expired before this run (lost to its deadline then) is never turned into the
  policy's. Detect's save passes the stored state (`_prev_work_state`); the lapse needs it not to be expired.
- s-6 (low): the policy's list no longer says "Window closed: nothing to send" over items still inside a window; it says
  "Not pursued: the owner's policy for skin substitutes."
- s-7 (low): one held definition with the run's fresh status (`insights.skin_held_sql`, the same rule as Work's list):
  an item a person starts after the run is in Today's plan, its batches, the deadline alert, the weekly report and the
  policy figure at once, as it is in Work now.
- s-8 and b-3 (low, medium, one fix): the one last day follows the later window (`late_until`) in Python and SQL
  (`states.last_day`, `last_day_sql(has_late=...)`), used by the API's filters and sorts, Results' figures and lists, and
  Today's plan (`work`, `missed`). A row open only under its reopening is in "Closes in 7 days", sorts first, is at risk
  in the next 14 days and is not counted as a closed window, on both hosts. (s-8's own test used the real date; b-3's was
  ported, with a Python and SQL agreement test.)
- b-4 (medium): turned off and waiting for the next analysis, the panel says what the analysis puts back in Work now
  (items inside a window) and keeps "stay let go by it" for the rest; Today says the owner turned the policy off.
- b-6 (low): the amount column is 128 px wide, so "Not pursued" is never cut (checked in a browser at 1400 px).
- b-7 (low): with no owner's password set, nobody can switch the policy (403 with words that name
  REMITWATCH_OWNER_PASSWORD); the panel says so and its button is disabled.
- b-8 (low): Cancel says "Not changed: the owner's password was not given."; the password is asked in a plain line, not
  the red error line; focus returns to the switch; the policy's items are left out of Accepted (list and tile); the state
  menu says "Any state but skin substitutes"; a held row's Due cell says "Window open until <date>" muted (or "Window
  closed <date>"), never red; on Vercel the panel says to press Run the analysis now on the Data tab.
- Docs: README and docs/OPERATIONS.md follow (EMA work stays a person's, a patient-paid denial stays, an item already
  lost stays lost, write-offs counted by the day they were made, the switch needs REMITWATCH_OWNER_PASSWORD, the Vercel
  press, the late window).
- Break and restore (this round): 28 breaks, each fails the test that holds it, `git diff` clean after each
  (`$S/tk/units/skin-fix/breaks.py`, private).
- Suites at 594a5fc: the full python3 suite with the private words, 5265 passed, 28 skipped, 1 xfailed. The touched
  files' tests (test_skin_subs and 18 related files: states, story, results, selfcheck, one_definition, ema_wiring,
  ema_pages, ema_pages2, last_day, insights, practice_day, swing, rate_reviews_expire_past_every_window,
  results_expired_then_done_is_not_lost, api_review, cloud, features, plan_rates): newest libraries (Python 3.13.18,
  SQLite 3.53.1, FastAPI 0.165.0, Starlette 1.10.0) 1325 passed; Python 3.12.3 with SQLite 3.45.1, 1325 passed; Python
  3.11.1 with SQLite 3.40.0, 1205 passed, 27 skipped, 21 failed and 72 errors, each of the 93 the missing
  Connection.serialize. Node: calc_model_check 79 true and 0 false, lab_review_check 143 and 0, skin_pages_check 12 and 0,
  skin_late_row_check 7 and 0. test_docs with the private words: 41 passed.
- Both reviews' own tests at 594a5fc: 29 passed, 1 skipped, 3 fail by their own setup. s-8's dates the row's late window by
  the real clock while the site counts from the test's own day (b-3's version is the one ported, and passes). b-2's
  second test (both store kinds) writes a write-off into a stored row with no run; a write-off reaches an item only in a
  detection run, before its states are decided (detect: the EMA step, then `_set_states`), so the ported test decides
  the states again as the next run does.

## Left (next commands)

- Nothing in this unit's scope. For the orchestrator: the private measure on a copy of the real store (this unit never
  opens a private world), the merge to main and the check of both sites. The review round moves the estimate below both
  ways: items a person worked or decided in EMA (s-4, b-5) and denials the patient already paid (s-1) now stay in Work now,
  and rate patterns on products (s-3, b-1) now leave it; only the private measure says by how much.
- No demo site walk this round: the pages' changes are held by the browser test (tests/skin_policy_page.js, at 1400 px on
  a server) and the two skin node checks; the phone layout's amount column (8.5rem) was not changed.
- Seen, not changed (outside this unit): tests/test_shell.py::test_the_shell_in_a_browser is timing-dependent (it injects
  the bell's alerts 800 ms after the first paint; a later shellHeader() from the page's own loads can clear them). It
  failed once under the full 3.11.1 run's load and passed 5 of 6 times alone on the branch and 4 of 4 on dee2101.
- Kept as before: the Analysis pages' breakdowns (/api/summary) go by status, so they count the skin policy's items as
  they count the items the EMA write-off policy accepts. Today's plan, the work lists, the deadline alert and the weekly
  report leave the skin policy's items out; the write-off policy's accepted items keep their status-based counts there,
  as before this unit (a question for the owner, not changed here).

## Numbers

Invented data only. The brief's private measure (not reproduced here): about 13 open skin substitute denial items (about
$295,000) leave Work now; 3 credit items (about $14,700) stay; about 11 application lines (about $1,300). Measured before the
review round; see Left.

Review round (invented data): 169 tests in tests/test_skin_subs.py, 28 breaks, the suites above.
