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
  Every covered item carries `owner_policy = 'skin_substitute'` whatever its state. `skin_on_at(pol, day)`: whether the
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
  in the scoreboard and the weekly email lines. Given up: the live figure leaves out every item the policy covers
  (`owner_policy`); week by week (`given_up:weeks`) a write-off dated before 2026-11-28 stays in its week.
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
- Tests: `tests/test_skin_subs.py` (128 cases, both store kinds, both hosts), `tests/skin_late_row_check.js` (the Due
  column), `tests/skin_pages_check.js` (Today's line and the policy panel).
- Break and restore: 27 breaks, each fails its test; three guards no test held at first (a person's status with no event on
  file, an older switch folded in after a newer one, the live lists other than the policy's own) now have their cases. `git
  diff` clean after each restore.
- Demo site (invented data, port 8841, deleted after): plans/tools/ui/checks.js on Work, Today, Write-off policy and
  Results at 1400x900 and 390x844, light and dark: 16 checked, 0 failed. A browser walk: the owner's switch asks the
  owner's password, turns off ("Turned off by", "The next analysis applies the change") and on again; the Work group shows
  3 and lists 3 rows saying "Not pursued"; the panel says the basis and where the switch is; a row open only under a
  reopening shows "Reopen by <date>" and late. No script error.

## Left (next commands)

- The full suite in the four environments at the final tip (plans/tools/four_envs.sh), the two node checks, test_docs with
  the private words; then push `wip/skin-subs`.

## Numbers

Invented data only. The brief's private measure (not reproduced here): about 13 open skin substitute denial items (about
$295,000) leave Work now; 3 credit items (about $14,700) stay; about 11 application lines (about $1,300).
