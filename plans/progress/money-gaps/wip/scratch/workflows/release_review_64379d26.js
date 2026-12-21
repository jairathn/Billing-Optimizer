export const meta = {
  name: 'release-review-r2',
  description: 'Release 2: a fresh, unanchored review of everything between release 1 and the release head, by area; one verifier per area proves or refutes its serious findings with tests',
  phases: [
    { title: 'Find', detail: 'one skeptical reader per area of the release' },
    { title: 'Verify', detail: 'one verifier per area: an invented-data test per serious finding that proves or refutes it' },
    { title: 'Critic', detail: 'what the review did not cover, across areas' },
  ],
}
const ARGS_ = {"main": "5a4e0ae9d89814f2c7e0f776f2405add15153654", "head": "64379d26449c6b041f9d89ab639fae087477c5ba", "out": "/tmp/claude-0/s/878973820359/scratchpad/rr2", "critic": "Branches that met late and share code: the audit's\ndenial rules, the never-answered rules, the second payer's rules (audit and detection), the payments EMA never posted, release 1's\nleftovers (states, story, sizes) and the audit's rules for lines no item works.", "areas": [{"name": "audit-money", "refs": "Files: remitwatch/selfcheck.py, the rules that say what a payer still owes on a line; tests/test_audit_*.py.", "focus": "The weekly audit's rules for denied, written off, taken back and short paid lines: _cov_denials, _second_denials,\n_cov_auto_writeoffs, _cov_timely, _cov_takebacks, _cov_short_pay, and what they stand on: _Facts (denied_by, by_patient,\nanswers, dated, withdrawn, unvoided), _Answers and _answers_of (which of a payer's answers stand, what another payer's answer\nsays of a denial), _paid_elsewhere, _what_stands, _standing, _window_start and _appeal_end. Every line these rules now leave out\nor count apart in a note was a gap in release 1: for each such reason ask what invented set of remittances and EMA rows would\nmake the rule leave out money a payer still owes, and what set would still count money nobody owes. Try the orders of answers\nthat real practices get: denied, corrected, reversed (claim status 22) and answered again; two plans of one company; a second\npayer that answers with claim status 1; Medicaid as the second payer; one service billed in two units, in parts (26 and TC), or\non two bills; a patient's payment; EMA's own write-off of the same money. Check each reason counted apart is counted once, inside\nits window only, and named in the row's note with its dollars. Compare each rule with how detection reads the same shape\n(remitwatch/detect.py, archive_rules.py, codes.py's windows)."}, {"name": "audit-holdings", "refs": "Files: remitwatch/selfcheck.py (how an item holds a line, and the other rows), remitwatch/results.py, the Results page's reading of the audit; tests/test_audit_*.py, tests/test_money_table.py.", "focus": "How the audit decides that an item holds a line, and the rows about claims never answered, payments EMA never posted\nand second payers never billed: _item_index, _line_entries, _next_payers_entries, _g2211_em_items, _more_entries, _alt_entries,\n_whole_entries, _live, _covered, _held_as, _one_per_kind, _past_window, _cov_unanswered, _cov_secondary, _zero_answered,\n_paid_on_claims_other_line, _paid_for_person, _entered_again, _second_rule_blind, the rows about the payments' account, the money\ntable and its words (_table_row, _row_notes, _table_words, NOTE_FIGURES, NEW_RULES_WORDS), and AUDIT_VERSION. Look above all for a\nline that an item about OTHER money hides (a first payer's item holding a next payer's share, a closed or stale item, an item\nRemitWatch set aside by itself, a decision about another denial), for a line counted twice in two rows or two categories, for a\nline dropped with no figure anywhere, and for a listed, held, gap or past window total that does not add up. The audit's\ncoverage figure is the owner's proof of the second 95: a rule that flatters it is as bad as one that cries wolf. Check what the\nfirst audit after the upgrade says beside the last one of release 1 (the step from AUDIT_VERSION \"4\" to \"5\"): the page must not\ncompare the two as if one rule counted both."}, {"name": "detection", "refs": "Files: remitwatch/detect.py, archive_rules.py, ema_checks.py, once.py, hindsight.py, settled.py, codes.py, fees.py; tests/test_detect_*.py, tests/test_list_*.py, tests/test_archive_rules.py and the tests each merge added.", "focus": "Every item release 2 newly makes, and every item it no longer makes or now closes: a denial no item listed, a second\npayer's denial of its share (the share, not the visit), a denial of a claim billed again, a payment EMA never posted (one item\nper payment, a check number on several remittances, remittances with no trace number), a second payer never billed, a claim never\nanswered, a takeback answered again with nothing. For each: is the amount what the payer still owes, once? Can the same money be\non two items (the first payer's and the second's, a bill's and its copy's, an 835 rule's and an EMA rule's: once.py)? Is the next\nstep the right one for that payer and that reason, and the deadline the right payer's window from the right day? What closes the\nitem, with what proof, and can it close while the money is still owed? What happens to an item a person already worked, let go or\nsent when its rule changes its key, its size or its category? Try each rule on the serverless compact store too (no index on most\ncolumns) and think of a practice with ten times the rows."}, {"name": "states-story", "refs": "Files: remitwatch/states.py, story.py, stakes.py, notes and exports of an item (remitwatch/api.py and api_*.py, ask_query.py), remitwatch/static/ where the release changed it; tests/test_story.py, tests/test_guard_*.py, tests/test_list_*.py, tests/test_money_review_*.py, the node checks named *_check.js.", "focus": "What a biller reads. For one item of each kind the release touches, the list row, the drawer (verdict, Why, next step, dates,\namount), the export and Ask must say the same amount, step, reason and date. States: which rule decides (work now, waiting, done,\naccepted, expired, cannot check), whether a late window kept open by a person's work, a corrected claim's own limit and an appeal's\nlimit are told apart everywhere, whether a denial's size follows the payer's own record of paying the code (a majority, the middle\nof a year, a clinician's own lines, Medicaid's rate, the full charge only when nothing better is known), whether 'check first' is\nused where the rules are not sure, and whether a person's decision survives every automatic change. Read the words as a biller\nwould: plain English, no jargon, true for that item. Run node tests/calc_model_check.js and node tests/lab_review_check.js and the\nother node checks the release added."}, {"name": "hosts-upgrade", "refs": "Files: everything the release changed, read for how it runs: remitwatch/cloud.py, pipeline.py, store.py, selfcheck.py (invariants, safe mode, run time), detect.py's order and time, runlog.py, repair.py, docs/, README.md, ARCHITECTURE.md; tests/test_cloud.py, tests/test_runlog.py, tests/test_efficiency.py, tests/test_docs.py.", "focus": "The first run after the upgrade, on both hosts, on a store release 1 wrote: new columns or meta keys missing, items keyed or\nclosed under release 1's rules, a person's decisions on them, how many items the first run adds, closes or moves and whether safe\nmode's limits (selfcheck's invariants) hold or trip, decisions logged with the rule that made them. Going back to release 1 after\nrelease 2 has run once. Time and memory: any query with no index on the compact store, any loop that reads one row at a time over\nall lines, any temp table left behind or read before it is made, against the 300 seconds and 2 GB of the serverless host. SQL that\nSQLite 3.40 or 3.45 refuses. Errors caught and not logged, and log lines, exception messages, item texts or test data that carry a\nvalue read from a file. Tests: invented data only, each new test run on every store kind its code runs on, none skipped or marked to\nfail to make the suite pass. Docs: what docs/OPERATIONS.md, docs/TROUBLESHOOTING.md, ARCHITECTURE.md and README.md say about the\naudit's rows, the new items and the version, against the code. Docstrings must not hold details that identify the practice."}]}
// args: { main, head, out, critic, areas: [{ name, refs, focus }] }
const MAIN = ARGS_.main
const HEAD = ARGS_.head
const OUT = ARGS_.out
const UNSET = "UNSET=$(env | cut -d= -f1 | grep -E '^(ANTHROPIC_BASE_URL|SRFAX_|DROPBOX_|TRIZETTO_|SMTP_|MODMED_|REMITWATCH_|CRON_)' | sed 's/^/-u /' | tr '\\n' ' ')"
const TESTCMD = `${UNSET}; env $UNSET <python> -m pytest -q -p no:cacheprovider -o tmp_path_retention_policy=failed <files>`

const CTX = `
You review code for RemitWatch (CLAUDE.md is the project's rules) as an independent, skeptical reader, before its release 2
goes to main and both live sites. You are in your own fresh git worktree. FIRST run:
  git checkout -q --detach ${HEAD}
The release is everything between release 1's code ${MAIN} (what both sites run now) and ${HEAD}: git log --first-parent
--oneline ${MAIN}..${HEAD}; each "Merge ..." commit brings in one reviewed branch (git log --oneline <merge>^1..<merge>^2 lists
its commits, git diff <merge>^1 <merge> shows what it changed). Every branch and every merge was reviewed on its own; your job
is a fresh read of the whole as it stands at ${HEAD}, where the branches now meet. Never push, commit nothing, never change
another checkout, never call the network. Never read /root/rw-priv, any folder named priv, or any file outside this repository
that is not named here: they hold patients' data. Do NOT read plans/progress/ or plans/HANDOFF.md: they are the authors' own
notes, and this review must not be anchored on them. Read the code, the diffs, the tests and the docs.

WHAT RELEASE 2 IS. The owner's bar is "95 and 95": at least 95% of what the lists show truly needs work, and at least 95% of
the money still recoverable is on the lists. Release 1 made the list right. The weekly self-audit (remitwatch/selfcheck.py:
self_audit, _cov_all and the _cov_* rules) then showed about 65% of the recoverable lines on the lists. Release 2 closes the gap
from both ends: the audit's rules no longer count money that is not recoverable (takebacks repaid or answered, denials
answered, write-offs that were contractual, claims answered on paper or resent, payments that were posted), and detection
(remitwatch/detect.py, archive_rules.py, ema_checks.py, states.py, story.py) lists the money the audit found that no item
covered (denials with no item, a second payer never billed, payments EMA never posted, claims never answered), plus the
leftovers of release 1's own review. A silent mistake is the worst kind: an item that needs work dropped, hidden or closed, or
a gap the audit stops counting, hides money; an item listed that is not owed, or with a wrong amount, step or date, wastes a
biller's time and erodes trust. Both directions matter equally.

THE RULES that bite here (CLAUDE.md has them all): states.py is the one place an item's state is decided; a person's decision
is never overwritten by an automatic one; nothing is closed by EMA's claim status alone; an automatic closure keeps its proof
rows and a decision log entry; when the rules cannot be sure the item says so ("check first") instead of guessing; the list
row, the drawer, the export and Ask must agree on an item's amount, step and date; the audit and detection read one shape one
way (a gap the audit counts that detection's rule excludes on purpose, or the reverse, is a fault in one of them); every caught
exception is logged (runlog.caught); patient data never in code, tests, logs or messages, and tests use invented data; SQL runs
on SQLite 3.40 (no unhex, concat, string_agg, ORDER BY inside an aggregate, IF() and the like) and never names an outer table
inside a subquery's ORDER BY (3.45); the serverless compact store keeps only the indexes cloud.py builds, so a per-line lookup
on any other column is a full scan, and a run has 300 s; tests run on each store kind the code runs on (the "kind" fixture:
file, compact, image); pages and docs in plain English, no em dashes.
The test command (run from your worktree, in groups of at most 8 files, two groups side by side at most; other agents share
this 4-CPU machine, so never run the whole suite): ${TESTCMD}, with python3 (3.13, SQLite 3.53), /root/rw-envs/py312/bin/python
(3.12, SQLite 3.45) or /root/rw-envs/py311/bin/python (3.11.1, SQLite 3.40; tests that serialize a store image fail there only
for want of Connection.serialize, which is allowed). Put a time limit on every command and never wait on a background job with
sleep loops longer than 60 seconds.
Scratch files only under ${OUT}/ (outside the repository), in a folder of your own.
`

const FIND_SCHEMA = {
  type: 'object',
  properties: {
    area: { type: 'string' },
    findings: {
      type: 'array',
      items: {
        type: 'object',
        properties: {
          id: { type: 'string' },
          commit: { type: 'string' },
          file: { type: 'string' },
          line: { type: 'integer' },
          severity: { type: 'string', enum: ['high', 'medium', 'low'] },
          category: { type: 'string', enum: ['hides_money', 'lists_money_not_owed', 'wrong_amount_step_or_date', 'owner_rule', 'privacy', 'sql_compat', 'performance', 'hosts_differ', 'test_quality', 'docs_mismatch', 'other'] },
          claim: { type: 'string' },
          failure_scenario: { type: 'string' },
          evidence: { type: 'string' },
          suggested_fix: { type: 'string' },
        },
        required: ['id', 'commit', 'file', 'line', 'severity', 'category', 'claim', 'failure_scenario', 'evidence', 'suggested_fix'],
      },
    },
    checks_run: { type: 'string' },
    notes: { type: 'string' },
  },
  required: ['area', 'findings', 'checks_run', 'notes'],
}

const VERIFY_SCHEMA = {
  type: 'object',
  properties: {
    verdicts: {
      type: 'array',
      items: {
        type: 'object',
        properties: {
          id: { type: 'string' },
          verdict: { type: 'string', enum: ['confirmed', 'refuted', 'uncertain'] },
          severity: { type: 'string', enum: ['high', 'medium', 'low'] },
          on_release1_too: { type: 'boolean' },
          reasons: { type: 'string' },
          test_file: { type: 'string' },
          test_output: { type: 'string' },
          fix: { type: 'string' },
        },
        required: ['id', 'verdict', 'severity', 'on_release1_too', 'reasons', 'test_file', 'test_output', 'fix'],
      },
    },
    notes: { type: 'string' },
  },
  required: ['verdicts', 'notes'],
}

const SEV = `Severity: high = wrong money on the list or in the audit in a case a practice will meet, an item that needs work
dropped, hidden or closed, a person's decision overwritten, a privacy break, or a crash of the cycle on either host; medium = a
rarer case the release gets wrong (a wrong step, amount or date on a listed item; the hosts disagreeing; a SQL or time limit
broken); low = wording, docs, test gaps, a shape that needs an unlikely mix of records. Say whether the same fault is in release 1
(${MAIN}) too: a fault the release did not add or make worse is still worth reporting, marked so, but it does not hold the
release back.`

phase('Find')
const reviewed = await pipeline(
  ARGS_.areas,
  a => agent(`${CTX}
YOUR AREA: ${a.name}. ${a.refs}
${a.focus}
For each change in your area: is it right by the money, both directions? Does it follow the owner's rules? Where it meets
another branch's change to the same function or rule, do the two agree at ${HEAD}? Do its tests use invented data, run on
every store kind the code runs on, and fail without the change (try two or three of the riskiest: revert only the code in your
worktree, keep the tests, run them, restore with git checkout)? SQL on SQLite 3.40 and 3.45? Any per-line lookup on an unindexed
column of the compact store? Every caught exception logged? Do the docs (docs/OPERATIONS.md, docs/TROUBLESHOOTING.md,
ARCHITECTURE.md, README.md) say what the code does?
Prove what you report where you can: a short probe with invented data beats an argument. Report only real problems you can
describe with a concrete failure scenario (invented inputs, state, the wrong figure, step or date a biller would see). Rank by
money and risk. An empty list is a fine answer if the area is right. ${SEV}
Give each finding an id "${a.name}-1", "${a.name}-2"...`,
    { label: `find:${a.name}`, phase: 'Find', isolation: 'worktree', schema: FIND_SCHEMA }),
  (found, a) => {
    if (!found) return { area: a.name, found: null, verdicts: [] }
    const serious = found.findings.filter(f => f.severity !== 'low')
    const minor = found.findings.filter(f => f.severity === 'low')
    if (minor.length) log(`${a.name}: ${minor.length} low finding(s) kept without a verifier: ${minor.map(f => f.id).join(', ')}`)
    if (!serious.length) return { area: a.name, found, verdicts: [] }
    return agent(`${CTX}
Another reviewer claims ${serious.length} problem(s) in the release (area ${a.name}). Your job: PROVE or REFUTE each, as a
skeptic. Default to "refuted" if you cannot make it happen. One verdict for each id.

${serious.map(f => `=== ${f.id} (${f.severity}, ${f.category}, commit ${f.commit})
The claim: ${f.claim}
Where: ${f.file}:${f.line}
Failure scenario: ${f.failure_scenario}
Their evidence: ${f.evidence}
Their fix: ${f.suggested_fix}`).join('\n\n')}

For each: write a pytest test with invented data only (no real-looking names, ids, NPIs; build on the helpers and fixtures the
tests next to the code use, and the "kind" fixture where the store kind matters) that shows the wrong figure, step or date at
${HEAD}. Save it as ${OUT}/<id>/test_<id with underscores>.py (create the folder; it imports from the repository's tests package,
so run it from your worktree with its path). Run it. Confirmed means the test fails at ${HEAD} for the reason claimed AND the
behaviour is truly wrong by the money and the owner's rules (not just different from what the reviewer expected). Then check out
${MAIN} in your worktree (git checkout -q --detach ${MAIN}), run the same test where it applies, and say whether the fault is in
release 1 too; go back to ${HEAD}. If confirmed, say the smallest fix and check it: apply it in your worktree at ${HEAD}, see your
test pass and the tests next to the code still pass, then put the fix's diff in "fix" (do not commit), and restore the tree
before the next claim. Set severity to your own judgement. ${SEV}`,
      { label: `verify:${a.name}`, phase: 'Verify', isolation: 'worktree', schema: VERIFY_SCHEMA })
      .then(v => ({ area: a.name, found, verdicts: v ? v.verdicts : [], verify_notes: v ? v.notes : 'the verifier did not finish' }))
  },
)

const results = reviewed.filter(Boolean)
let critic = null
if (ARGS_.critic) {
  phase('Critic')
  critic = await agent(`${CTX}
A review of the release between ${MAIN} and ${HEAD}, by area, found and verified these:
${JSON.stringify(results.map(r => ({ area: r.area, findings: r.found ? r.found.findings.map(f => ({ id: f.id, commit: f.commit, severity: f.severity, claim: f.claim })) : 'the reader did not finish', verdicts: r.verdicts.map(v => ({ id: v.id, verdict: v.verdict, severity: v.severity, on_release1_too: v.on_release1_too })) })), null, 1)}
The areas were: ${JSON.stringify(ARGS_.areas.map(a => a.name))}. ${ARGS_.critic}
You are the completeness critic. What did the review NOT check that could still be wrong at ${HEAD}? For example: where two
branches' rules meet on one item or one line (a line two rules both list; an item one rule makes and another rule's closure
closes; the audit's holding rules against the items detection now makes), the list row against the drawer, the export and Ask for
the same item, the first run after the upgrade on a store release 1 wrote (items keyed or closed under release 1's rules, a
person's decisions on them, the size of the first batch of new items and closures against safe mode's limits), both hosts (the
compact image's indexes, the cycle's 300 s, the dashboard's copy), SQLite 3.40, the pages (remitwatch/static; node
tests/calc_model_check.js and node tests/lab_review_check.js), the docs against the code. Check the most likely gaps yourself
(read the code, run what you need), and report each real problem as a finding with a concrete failure scenario; give ids
"critic-1"... ${SEV}`,
    { label: 'critic', phase: 'Critic', isolation: 'worktree', schema: FIND_SCHEMA })
}

const open = [
  ...results.flatMap(r => r.verdicts.filter(v => v.verdict !== 'refuted' && v.severity !== 'low').map(v => `${v.id} ${v.verdict} ${v.severity}${v.on_release1_too ? ' (in release 1 too)' : ''}`)),
  ...results.flatMap(r => (r.found ? r.found.findings : []).filter(f => f.severity !== 'low' && !r.verdicts.some(v => v.id === f.id)).map(f => `${f.id} not verified ${f.severity}`)),
  ...results.filter(r => !r.found).map(r => `${r.area}: the reader did not finish`),
  ...((critic && critic.findings) || []).filter(f => f.severity !== 'low').map(f => `${f.id} not verified ${f.severity}`),
]
log(`release review of ${HEAD}: ${open.length} high or medium not refuted: ${open.join('; ') || 'none'}`)
return { head: HEAD, results, critic, open }
