export const meta = {
  name: 'money-gaps-build',
  description: 'Build the verified money-on-the-table fixes, one agent per kind in its own worktree, each reviewed independently',
  phases: [
    { title: 'Build', detail: 'one agent per kind: failing test first, the fix, break checks, one commit per item' },
    { title: 'Review', detail: 'an independent reviewer per kind replays the commits and tries to refute each one' },
  ],
}

const PATCHES = '/tmp/claude-0/s/301116028638/scratchpad/patches'
const BASE = args.base
const GROUPS = args.groups

const TESTCMD = "UNSET=$(env | cut -d= -f1 | grep -E '^(ANTHROPIC_BASE_URL|SRFAX_|DROPBOX_|TRIZETTO_|SMTP_|MODMED_)' | sed 's/^/-u /' | tr '\\n' ' '); env $UNSET python3 -m pytest -q -p no:cacheprovider -o tmp_path_retention_policy=failed <files>"

const CTX = `
You are working on RemitWatch, in a fresh git worktree of the repository whose HEAD is commit ${BASE} of the development
branch claude/serene-rubin-kr4sui (main 92ec068 plus the self-audit fixes listed in plans/progress/money-gaps.md). CLAUDE.md
is the project's rules: follow them exactly. Work ONLY in your own worktree (your current directory): never change any other
checkout, never push, never call the network. Other agents work on other parts of the same code at the same time.

WHAT THIS IS. The weekly self-audit (remitwatch/selfcheck.py) counts "money on the table": every 2025+ line with money still
recoverable inside its window, by kind, and whether the lists hold it (an item in Work now or Waiting), a person decided it,
or no item holds it (a gap). Its rules are its own, never detection's code. Lines on no list keep the first 95 (95% of the
recoverable money on the lists) at about 51%. A session diagnosed every way a line lands on no list (the catalog in
plans/progress/money-gaps.md, with each way's id and status) and verified most of them with invented-data reproductions:
- plans/progress/money-gaps/readers/map_<kind>.json: "mechanisms", each way's mechanism, the code on both sides, a proposed
  fix and its risk; "audit_rule_summary" and "detection_paths".
- plans/progress/money-gaps/readers/reproduce_<kind>.json: "results", each way's verdict, what was observed, the fix, its
  risk and its tests; "other_findings".
- plans/progress/money-gaps/scenarios/*_scenarios.py: the reproducers' pytest files (invented worlds). They assert the gaps
  main had, so several fail on this branch by design; pytest does not collect them. Read them for the worlds.
Kinds: taken_back_in_window (TB), denial_in_window (DN), short_payments (SP), auto_written_off_appealable (AW).
The commits already on the branch are listed in the progress file's table: never redo one. Line numbers in the JSON are
from older commits: grep.

THE AUDIT'S CODE (selfcheck.py). self_audit calls _cov_all, which runs the _cov_* rules over class _Facts (temp.sc_svc, the
835 answers keyed (bill, svc, code); facts.ema, EMA's lines keyed the same way; facts.answers, facts.paid_net,
facts.patient_share, facts.reasons, facts.policy, facts.dated...). _item_index indexes the findings (items) by service key
and other keys; _line_entries and _covered decide how a line is held; _line_held makes a line's record; _held_as names a
gap's holding; _one_per_kind keeps one line per service, kind of money and payer's turn. The rules: _cov_takebacks,
_cov_denials (and _second_denials), _cov_auto_writeoffs, _cov_short_pay, _cov_unanswered, _cov_unposted and others.
Detection: remitwatch/detect.py (class Detector); item states: remitwatch/states.py (_decide); also ema_checks.py,
archive_rules.py, codes.py, story.py.

HOW TO BUILD EACH ITEM (the project's "Working on a problem"):
1. Read its map and reproduce entries and the code at HEAD. Decide whether its fix is clearly right by the money and the
   owner's rules (the money truth in the JSON, CLAUDE.md's rules). Do not build a fix that needs an owner's decision, or one
   you are not sure of: say why in your result instead. Never invent an owner's decision.
2. Write the failing test FIRST, with invented data only, in a NEW file tests/test_audit_more_<your group>.py (import what
   you need from tests.test_audit_money_rules and tests.test_selfcheck: remit, usual, denial, ema_line, add_item, payment,
   _ema_writeoff, _writeoff_gaps, gaps, audit, OTHER, and the fixture "kind", which runs each test on the file store, the
   compact store and its image; a pytest fixture must be imported into your module to be used). Never edit
   tests/test_audit_money_rules.py: other agents add to the branch at the same time. Test edge cases (zero, negative,
   reversal, duplicate, two payers, a year end). Run it and see it fail for the reason found.
3. Fix the code: the smallest change that follows the rule, a comment that says why, the docstring of the rule updated in
   plain words. SQL must run on SQLite 3.40 (no unhex, octet_length, timediff, concat, concat_ws, string_agg, ORDER BY
   inside an aggregate, jsonb_*, IF() as a function) and must never name an outer table inside a subquery's ORDER BY. The
   compact store keeps only two indexes (ix_lines_claim, ix_claims_pcn): a lookup per line on any other column is a full
   scan, so use one grouped pass or an indexed temp table (as _b6_table does). Every exception you catch is logged
   (_caught(exc, step) in selfcheck.py, runlog.caught elsewhere). Never put a value read from a file into a message.
4. Break each part of the fix on purpose (keep a copy of the file first), run the tests and see the part's own test fail;
   restore the copy and check it with cmp. A part whose break no test catches needs another test case.
5. Run the test files of the code you changed: every file that names self_audit, _cov_, short_payments, SHORT_PAY or
   AUDIT_VERSION (grep -l over tests/*.py tests/*/*.py) and tests/test_docs.py; for detect.py or states.py also every test
   file that names the functions you changed (grep). All must pass, with only the private-word scan skipped. The command:
   ${TESTCMD}
6. Commit: one commit per item (or one per pair of items that share one change), a message in the house style (plain
   English, no em dashes: what the audit or the rule now does, the catalog id), ending with these two lines exactly:
   Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
   Claude-Session: https://claude.ai/code/session_018uFtDwrMPzNudddATuXExN
   Never write a model's name or id anywhere else.

NEVER: edit docs/*.md, README.md, ARCHITECTURE.md or anything under plans/ (return the sentence you propose for the docs
instead); change AUDIT_VERSION or NEW_RULES_WORDS (say in your result when a fix can count a line the branch does not count
today); skip, delete or weaken a test; write a real-looking person's name, a 10-digit number shaped like an NPI, a real
claim id, check number or payer alias (use the fixtures' invented values: ZZ00T... bills, TESTCARE HEALTH, OTHERPLAN
HEALTH, Cigna and the other payers the existing tests use); let anything but a rule decide a state, an outcome or a closure.

WHEN DONE: run "git format-patch ${BASE}..HEAD -o ${PATCHES}/<your group>/" (create the folder), and return your result.
`

const BUILD_SCHEMA = {
  type: 'object',
  properties: {
    group: { type: 'string' },
    head_commit: { type: 'string' },
    items: {
      type: 'array',
      items: {
        type: 'object',
        properties: {
          id: { type: 'string' },
          status: { type: 'string', enum: ['built', 'partly_built', 'not_built'] },
          commits: { type: 'array', items: { type: 'string' } },
          tests: { type: 'array', items: { type: 'string' } },
          break_checks: { type: 'array', items: { type: 'string' } },
          adds_lines: { type: 'boolean' },
          doc_sentence: { type: 'string' },
          notes: { type: 'string' },
        },
        required: ['id', 'status', 'commits', 'tests', 'break_checks', 'adds_lines', 'doc_sentence', 'notes'],
      },
    },
    test_runs: { type: 'array', items: { type: 'string' } },
    notes: { type: 'string' },
  },
  required: ['group', 'head_commit', 'items', 'test_runs', 'notes'],
}

const REVIEW_SCHEMA = {
  type: 'object',
  properties: {
    group: { type: 'string' },
    verdicts: {
      type: 'array',
      items: {
        type: 'object',
        properties: {
          commit: { type: 'string' },
          id: { type: 'string' },
          verdict: { type: 'string', enum: ['accept', 'fix_needed', 'reject'] },
          reasons: { type: 'string' },
          checks_run: { type: 'string' },
        },
        required: ['commit', 'id', 'verdict', 'reasons', 'checks_run'],
      },
    },
    notes: { type: 'string' },
  },
  required: ['group', 'verdicts', 'notes'],
}

phase('Build')
const results = await pipeline(
  GROUPS,
  g => agent(`${CTX}

YOUR GROUP: ${g.name}. ${g.scope}

THE ITEMS, in order (largest money first where known):
${g.items}

Return the result for every item listed, built or not.`, { label: `build:${g.name}`, phase: 'Build', isolation: 'worktree', schema: BUILD_SCHEMA }),
  (built, g) => {
    if (!built) return null
    const commits = built.items.flatMap(i => i.commits || [])
    if (!commits.length) return { built, review: null }
    return agent(`You review commits another agent made to RemitWatch (CLAUDE.md is the project's rules). You are in a fresh
git worktree at commit ${BASE}. The commits to review are in ${PATCHES}/${g.name}/ (git format-patch files, in order) and in
the shared repository by hash: ${commits.join(', ')} (head ${built.head_commit}). Apply them in your worktree with
"git am ${PATCHES}/${g.name}/*.patch" (or cherry-pick the hashes). Never push, never change another checkout, no network.

What the builder says it did:
${JSON.stringify(built.items, null, 1)}

Try to REFUTE each commit, as a skeptic. For each one:
- Is the fix right by the money? Read the item's entries in plans/progress/money-gaps/readers/map_<kind>.json and
  reproduce_<kind>.json and the code. Could it hide real recoverable money (a line that should stay counted), or count money
  that is not there? Does it follow the owner's rules in CLAUDE.md (rules only; a person's decision never overwritten;
  nothing closed on EMA's claim status alone)?
- Do its tests use invented data only, run on the file, compact and image stores where the code runs on them, and fail
  without the fix? Check: revert only the commit's code change (keep its tests) and run its tests: they must fail; then
  restore.
- SQL on SQLite 3.40 and no outer table inside a subquery's ORDER BY; no per-line lookup on an unindexed column of the
  compact store; every caught exception logged; no patient data or real identifier in code, tests or messages.
- Run the commit's test file and the audit test files (grep -l "self_audit\\|_cov_\\|short_payments\\|SHORT_PAY\\|AUDIT_VERSION"
  tests/*.py tests/*/*.py, plus tests/test_docs.py) on the final head: all must pass. The command:
  ${TESTCMD}
Verdict per commit: accept, fix_needed (say exactly what to change) or reject (say why).`,
      { label: `review:${g.name}`, phase: 'Review', isolation: 'worktree', schema: REVIEW_SCHEMA })
      .then(review => ({ built, review }))
  },
)
return results
