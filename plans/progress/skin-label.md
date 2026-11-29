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

## Half done / next

- tests/test_skin_label.py and tests/skin_label_check.js (the rule at every edge, both store kinds and hosts, API, CSV, no
  decision row, counts unchanged, off by default), breaks, suites.

## Numbers

- tests/test_skin_subs.py: 169 passed (python3) after the switch-on helper.
