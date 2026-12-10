export const meta = {
  name: 'money-gaps-continue',
  description: 'Finish the four build agents the usage limit stopped, each in its own worktree, then review each kind on the branch head',
  phases: [
    { title: 'Build', detail: 'continue each stopped builder in its worktree: check its commits, finish its items' },
    { title: 'Review', detail: 'an independent reviewer per kind replays the commits on the branch head and tries to refute each' },
  ],
}

const S = '/tmp/claude-0/s/301116028638/scratchpad'
const PATCHES = `${S}/patches`
const HEAD = 'd785ca3bacaf9e509e744cd7e51fa00e27bdf0b0'
const OLD = '0605648b793d8e8451a47b6d6d89e84df93af3e6'
const TR = '/root/.claude/projects/-home-user-Billing-Optimizer/31013fee-83ae-59b8-b731-e5ae6f4e74c1/subagents/workflows'
const WT = '/home/user/Billing-Optimizer/.claude/worktrees'
const TESTCMD = "UNSET=$(env | cut -d= -f1 | grep -E '^(ANTHROPIC_BASE_URL|SRFAX_|DROPBOX_|TRIZETTO_|SMTP_|MODMED_|REMITWATCH_)' | sed 's/^/-u /' | tr '\\n' ' '); env $UNSET python3 -m pytest -q -p no:cacheprovider -o tmp_path_retention_policy=failed <files>"

const GROUPS = [
  { name: 'denials', ref: 'w2', base: OLD, wt: `${WT}/wf_f9ee52a7-2e8-1`, tr: `${TR}/wf_f9ee52a7-2e8/agent-a2b519565a9b07201.jsonl`, scratch: `${S}/denials`, extra: '' },
  { name: 'writeoffs', ref: 'w2', base: OLD, wt: `${WT}/wf_f9ee52a7-2e8-2`, tr: `${TR}/wf_f9ee52a7-2e8/agent-af612d7a3f7084ace.jsonl`, scratch: `${S}/wo_agent`, extra: '' },
  { name: 'short_payments', ref: 'w1', base: HEAD, wt: `${WT}/wf_796e87e2-e99-1`, tr: `${TR}/wf_796e87e2-e99/agent-a96bd292d7c4e946b.jsonl`, scratch: `${S}/sp and ${S}/sp_runs`, extra: '' },
  { name: 'takebacks', ref: 'w1', base: HEAD, wt: `${WT}/wf_796e87e2-e99-2`, tr: `${TR}/wf_796e87e2-e99/agent-afb202cbbb5588759.jsonl`, scratch: `${S}/tbgroup`,
    extra: `
ALSO IN YOUR GROUP: an independent review of the commits already on the branch found problems in the same rule
(_cov_takebacks, from commits a95a0068, 6518764e and 347b67ee). They are in ${S}/sp17/review_findings_takebacks.json:
takebacks-1 (high: the worth read from the payer group's one-unit usual amount, for a multi-unit service, a plan paying above
the group, or a repayment itself taken back), takebacks-2 (a takeback of a payment no 835 on file carries now drops out with no
trace), takebacks-3 (a supplement's status-1 crossover answer, CARC 22 or 23, read as the primary paying again), takebacks-5
(the audit settles at half the worth while the item closes at 95% of what was taken), takebacks-6 (a TypeError that stops the
whole weekly audit when CLP06 or the payer name is missing). Leave takebacks-4 (states.py) alone: another agent fixes it.
For each: first write the failing test from its scenario (invented data, the three store kinds); if it cannot fail, or the
behaviour is right by the money and the owner's rules, do not change the code and say why. Fix what is truly wrong, the
smallest change, one commit per finding (or per pair that share one change). takebacks-6 is a crash: fix it first.` },
]

const CTX = g => `
You are continuing work that another agent started on RemitWatch and could not finish: a usage limit stopped it. Work ONLY in
the git worktree ${g.wt}: cd there first and run every command from there. Never change any other checkout, never push,
never call the network. Other agents work on other parts of the same code at the same time.

WHERE YOUR PREDECESSOR STOPPED. The worktree's HEAD holds its commits on top of ${g.base} (git log --oneline ${g.base}..HEAD,
git show <hash>); uncommitted changes there (git status, git diff) are its unfinished item. Its scratch files are in
${g.scratch}. Its transcript is ${g.tr} (JSONL, large: read only its end, for example with a short python filter over the
last assistant messages and tool calls) if you need to know what it checked and planned. First check each of its commits as a
reviewer would: its test fails without its code (revert only the code, run, restore), each part's break is caught, the audit
tests pass. Fix a problem in an earlier commit with a new commit, never by rewriting history.

YOUR GROUP: ${g.name}. Its scope and items are in ${S}/sp17/groups.json, list "${g.ref}", the entry whose name is "${g.name}"
(read it with python3 -c "import json; ..."). Items marked built in plans/progress/money-gaps.md's commit table are done:
never redo one.${g.extra}

WHAT THIS IS. The weekly self-audit (remitwatch/selfcheck.py) counts "money on the table": every 2025+ line with money still
recoverable inside its window, by kind, and whether the lists hold it (an item in Work now or Waiting), a person decided it,
or no item holds it (a gap). Its rules are its own, never detection's code. A session diagnosed every way a line lands on no
list (the catalog in plans/progress/money-gaps.md, with each way's id and status) and verified most with invented-data
reproductions: plans/progress/money-gaps/readers/map_<kind>.json ("mechanisms": each way's mechanism, the code on both sides,
a proposed fix and its risk) and reproduce_<kind>.json ("results": each way's verdict, what was observed, the fix, its risk
and its tests); plans/progress/money-gaps/scenarios/*_scenarios.py are the reproducers' invented worlds (they assert main's
gaps, so several fail by design; pytest does not collect them). Line numbers in the JSON are from older commits: grep.

THE AUDIT'S CODE (selfcheck.py). self_audit calls _cov_all, which runs the _cov_* rules over class _Facts (temp.sc_svc, the
835 answers keyed (bill, svc, code); facts.ema, EMA's lines keyed the same way; facts.answers, facts.paid_net,
facts.patient_share, facts.reasons, facts.policy, facts.dated...). _item_index indexes the items by service key and other keys;
_line_entries and _covered decide how a line is held; _line_held makes a line's record; _held_as names a gap's holding;
_one_per_kind keeps one line per service, kind of money and payer's turn. Detection: remitwatch/detect.py; item states:
remitwatch/states.py.

HOW TO BUILD EACH ITEM (the project's "Working on a problem"):
1. Read its map and reproduce entries and the code. Build only a fix that is clearly right by the money and the owner's rules;
   otherwise say why in your result. Never invent an owner's decision.
2. The failing test FIRST, invented data only, in your group's file tests/test_audit_more_${g.name}.py (it may already exist:
   add to it). Import what you need from tests.test_audit_money_rules and tests.test_selfcheck (remit, usual, denial, ema_line,
   add_item, payment, _ema_writeoff, _writeoff_gaps, gaps, audit, OTHER, and the fixture "kind", which runs each test on the
   file store, the compact store and its image; a fixture must be imported into your module to be used). Never edit
   tests/test_audit_money_rules.py. Edge cases: zero, negative, reversal, duplicate, two payers, a year end. See it fail.
3. The smallest fix, a comment that says why, the rule's docstring updated in plain words. SQL on SQLite 3.40 (no unhex,
   octet_length, timediff, concat, concat_ws, string_agg, ORDER BY inside an aggregate, jsonb_*, IF()); never an outer table
   inside a subquery's ORDER BY. The compact store keeps only two indexes (ix_lines_claim, ix_claims_pcn): no per-line lookup on
   another column (one grouped pass, or an indexed temp table as _b6_table does). Every caught exception is logged (_caught).
   Never a value read from a file in a message.
4. Break each part on purpose (copy the file first), see its own test fail, restore, check with cmp.
5. Run every test file that names self_audit, _cov_, short_payments, SHORT_PAY or AUDIT_VERSION (grep -l over tests/*.py
   tests/*/*.py) and tests/test_docs.py, once, after your last item (each item's own file before its commit). All pass, with
   only the private-word scan skipped. The command: ${TESTCMD}
6. One commit per item (or per pair sharing one change), the house style (plain English, no em dashes: what the rule now does,
   the catalog id), ending with these two lines exactly:
   Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
   Claude-Session: https://claude.ai/code/session_018uFtDwrMPzNudddATuXExN
   Never a model's name or id anywhere else. Delete your scratch test files (tests/test_scratch_*.py) before you finish; never
   commit them.

NEVER: edit docs/*.md, README.md, ARCHITECTURE.md or anything under plans/ (return the sentence you propose for the docs);
change AUDIT_VERSION or NEW_RULES_WORDS (say when a fix can count a line the branch does not count today: adds_lines); skip,
delete or weaken a test; write a real-looking name, a 10-digit number, a real claim id, check number or payer alias (the
fixtures' invented values: ZZ00T... bills, TESTCARE HEALTH, OTHERPLAN HEALTH and the payers the tests use); let anything but a
rule decide a state, an outcome or a closure.

WHEN DONE: rm -rf ${PATCHES}/${g.name} && git format-patch ${g.base}..HEAD -o ${PATCHES}/${g.name}/ ; then return the result
for every item of your group (and every review finding given to you), built or not, with every commit's hash.`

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
    applied_on: { type: 'string' },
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
  required: ['group', 'applied_on', 'verdicts', 'notes'],
}

phase('Build')
const results = await pipeline(
  GROUPS,
  g => agent(CTX(g), { label: `build:${g.name}`, phase: 'Build', schema: BUILD_SCHEMA }),
  (built, g) => {
    if (!built) return null
    const commits = built.items.flatMap(i => i.commits || [])
    if (!commits.length) return { built, review: null }
    return agent(`You review commits another agent made to RemitWatch (CLAUDE.md is the project's rules). You are in a fresh git
worktree. FIRST run: git checkout -q --detach ${HEAD}   (the development branch's head, where these commits will be merged).
Apply the commits with "git am -3 ${PATCHES}/${g.name}/*.patch"; if one does not apply, use git cherry-pick -x on the hashes
(they are in the shared repository: ${commits.join(', ')}; head ${built.head_commit}), and say in applied_on what you did.
Never push, never change another checkout, no network.

What the builder says it did:
${JSON.stringify(built.items, null, 1)}

Try to REFUTE each commit, as a skeptic. For each one:
- Is the fix right by the money? Read the item's entries in plans/progress/money-gaps/readers/map_<kind>.json and
  reproduce_<kind>.json (for a review finding: ${S}/sp17/review_findings_${g.name}.json) and the code. Could it hide real
  recoverable money (a line that should stay counted), or count money that is not there? Does it follow the owner's rules in
  CLAUDE.md (rules only; a person's decision never overwritten; nothing closed on EMA's claim status alone)?
- Do its tests use invented data only, run on the file, compact and image stores, and fail without the fix? Check: revert
  only the commit's code change (keep its tests) and run its tests: they must fail; then restore.
- SQL on SQLite 3.40, no outer table inside a subquery's ORDER BY; no per-line lookup on an unindexed column of the compact
  store; every caught exception logged; no patient data or real identifier in code, tests or messages.
- Run the commit's test file and the audit test files (grep -l "self_audit\\|_cov_\\|short_payments\\|SHORT_PAY\\|AUDIT_VERSION"
  tests/*.py tests/*/*.py, plus tests/test_docs.py) on the final head: all must pass. The command: ${TESTCMD}
Verdict per commit: accept, fix_needed (say exactly what to change) or reject (say why).`,
      { label: `review:${g.name}`, phase: 'Review', isolation: 'worktree', schema: REVIEW_SCHEMA })
      .then(review => ({ built, review }))
  },
)
return results