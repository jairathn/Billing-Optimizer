export const meta = {
  name: 'merge-batch2',
  description: 'Merge accepted build branches into the merge branch, resolving conflicts by both sides\' intent; an independent review of every resolution',
  phases: [
    { title: 'Merge', detail: 'one merger, branch by branch, tests of both sides' },
    { title: 'Review', detail: 'an independent reviewer reads every resolution (remerge-diff) and reruns both sides\' tests' },
    { title: 'Fix', detail: 'the merger answers the review' },
  ],
}
// args: { branches: [{branch, group, base, results, key, detection}], holds: string, notes: string }
const S = '/tmp/claude-0/s/301116028638/scratchpad'
const REPO = '/home/user/Billing-Optimizer'
const MW = `${REPO}/.claude/worktrees/m-merge`
const RES = `${REPO}/plans/progress/money-gaps/wip/results`
const CO = 'Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_018uFtDwrMPzNudddATuXExN'
const TESTCMD = "UNSET=$(env | cut -d= -f1 | grep -E '^(ANTHROPIC_BASE_URL|SRFAX_|DROPBOX_|TRIZETTO_|SMTP_|MODMED_|REMITWATCH_|CRON_)' | sed 's/^/-u /' | tr '\\n' ' '); env $UNSET <python> -m pytest -q -p no:cacheprovider -o tmp_path_retention_policy=failed <files> (python3, and /root/rw-envs/py311/bin/python for SQLite 3.40)"
const AUDIT_FILES = 'every test file that names self_audit, _cov_, short_payments, SHORT_PAY or AUDIT_VERSION (grep -l "self_audit\\|_cov_\\|short_payments\\|SHORT_PAY\\|AUDIT_VERSION" tests/*.py tests/*/*.py) and tests/test_docs.py'
const DET_FILES = 'for a branch that changes detection, the states or the story (detect.py, ema_checks.py, archive_rules.py, states.py, settled.py, story.py, insights.py, api*.py, static/): every test file that names a function or signal it changed (grep tests/), tests/test_cloud.py, tests/test_runlog.py, tests/test_states.py, tests/test_work_again.py and tests/test_workable.py, and the node checks (node tests/calc_model_check.js; node tests/lab_review_check.js remitwatch/static) when static/ changed'
const B = args.branches

const MERGE = `You merge reviewed work into RemitWatch's merge branch (CLAUDE.md is the project's rules). Work ONLY in the git
worktree ${MW} (branch merge/money-gaps): cd there first; it must be clean (git status). Never push, never touch another
worktree or the main checkout, never rewrite history, no network.

Merge these branches, in this order, each with git merge --no-ff (a merge commit of its own):
${B.map((b, i) => `${i + 1}. ${b.branch}: ${b.group}, built at ${b.base} and accepted by its reviews (${b.results ? `the reviews and the builders' notes are in ${b.results}${b.key ? `, the entry named "${b.key}"` : ''}` : 'its commits say what each fix does'}).`).join('\n')}
${args.holds}
${args.notes || ''}
BEFORE EACH MERGE: git merge-tree --write-tree HEAD <branch> to see the conflicts coming, and read both sides' commits for
each conflicted file (git log -p <base>..<branch> -- <file>, and the merge branch's own history of that file since <base>).

RESOLVE BY INTENT, never by picking a side: write the code that does what BOTH sides' tests and reviews require. Where the two
intents truly contradict (one holds a line the other counts, one closes an item the other keeps open), say so in your report
and keep the reviewed behaviour of both where their cases differ; never drop a test of either side. Watch for silent
semantic clashes too (no textual conflict, but two changes to the same money): a rule fixed twice in two ways, a helper renamed
on one side and called on the other, a version constant bumped on both sides, a list of rules or signals extended on both.
AFTER EACH MERGE: run every test file either side added or changed (git diff --name-only <base>..<branch> -- tests; and the
merge branch's since <base>), ${AUDIT_FILES}, and ${DET_FILES}: ${TESTCMD}. Other agents share this 4-CPU machine: run files
in groups, not the whole suite. All must pass; a failure the merge caused is fixed in the merge commit (git commit --amend is
allowed ONLY on your own merge commit before the next merge starts). A test that fails on the merge branch before your merge
too is reported, not hidden. SQL must run on SQLite 3.40.
DOCS: add each merged item's rule (plain English, short sentences, no em dashes, no jargon) to docs/OPERATIONS.md where the
rule is described (the weekly audit's "Money on the table" for audit rules; the detection, state or list section for the
others), where the branch did not already, and extend selfcheck.NEW_RULES_WORDS for the current AUDIT_VERSION with merged audit
rules, in one docs commit after the merges; run tests/test_docs.py and the audit files again.
Each commit message (the merges' too) says what was merged and how each conflict was resolved, and ends with:
${CO}
Return: the merge commits (sha, branch), each conflict (file, function, how resolved, whether the intents contradicted), the
docs commit, the tests run with their result, and head.`

const MERGE_SCHEMA = {
  type: 'object',
  properties: {
    merges: { type: 'array', items: { type: 'object', properties: { sha: { type: 'string' }, branch: { type: 'string' } }, required: ['sha', 'branch'] } },
    conflicts: { type: 'array', items: { type: 'object', properties: { file: { type: 'string' }, where: { type: 'string' }, how: { type: 'string' }, contradicted: { type: 'boolean' } }, required: ['file', 'where', 'how'] } },
    docs_commit: { type: 'string' },
    tests_run: { type: 'string' },
    head: { type: 'string' },
  },
  required: ['merges', 'conflicts', 'tests_run', 'head'],
}
const REVIEW_SCHEMA = {
  type: 'object',
  properties: {
    verdict: { type: 'string', enum: ['accept', 'fix'] },
    findings: { type: 'array', items: { type: 'object', properties: { id: { type: 'string' }, severity: { type: 'string', enum: ['high', 'medium', 'low'] }, where: { type: 'string' }, summary: { type: 'string' }, scenario: { type: 'string' } }, required: ['id', 'severity', 'summary'] } },
    tests_run: { type: 'string' },
  },
  required: ['verdict', 'findings', 'tests_run'],
}
const REVIEW = m => `You independently review merge commits in RemitWatch's merge branch (CLAUDE.md is the project's rules). You are
in a fresh git worktree of your own: FIRST run git checkout -q --detach ${m.head}. Never push, never change another checkout.
The merger merged: ${JSON.stringify(m.merges)}; it says it resolved: ${JSON.stringify(m.conflicts)}; docs: ${m.docs_commit || 'none'}.
The branches and their reviews: ${JSON.stringify(B)}.
For each merge: git show --remerge-diff <sha> shows exactly how its conflicts were resolved (git 2.36+). Try to REFUTE each
resolution: does the merged code still do what EACH side's reviewed commits did, for the money in both directions (a line held
that one side counts, money counted twice, an item dropped or closed that one side keeps open, a step or amount one side fixed
undone by the other)? Look for silent semantic clashes as well (no textual conflict, the same money changed twice). Write
invented cases where you doubt it (outside the repository, under ${S}/merge_review_${args.tag || 'b'}/; commit nothing). Run every test file
either side added or changed, ${AUDIT_FILES}, and ${DET_FILES}: ${TESTCMD}. Check the docs: every merged rule said once in
plain English, no em dashes, NEW_RULES_WORDS extended for audit rules, tests/test_docs.py passing.
Severity: high = wrong money or a reviewed behaviour lost; medium = a case the resolution gets wrong; low = docs, wording.`
const FIX = (m, r) => `You merged branches into RemitWatch's merge branch in ${MW} (head ${m.head}); an independent review found:
${JSON.stringify(r.findings)}
Fix every high and medium finding in new commits on merge/money-gaps (test first where it is a behaviour), the lows if quick;
where you disagree, show it with a test. Run the tests the review names, ${AUDIT_FILES} and ${DET_FILES}: ${TESTCMD}. Commit
messages end with:
${CO}
Return the same shape as before, with head the new head.`

phase('Merge')
const m = await agent(MERGE, { label: 'merge', phase: 'Merge', schema: MERGE_SCHEMA })
if (!m) return { merge: null }
const r = await agent(REVIEW(m), { label: 'review:merge', phase: 'Review', isolation: 'worktree', schema: REVIEW_SCHEMA })
const out = { merge: m, review: r }
if (r && r.findings.some(f => f.severity !== 'low')) {
  out.fix = await agent(FIX(m, r), { label: 'fix:merge', phase: 'Fix', schema: MERGE_SCHEMA })
  if (out.fix) out.review2 = await agent(REVIEW(out.fix) + `\nThis is a SECOND review; the first found: ${JSON.stringify(r.findings)}. Check each is fixed.`, { label: 'review2:merge', phase: 'Review', isolation: 'worktree', schema: REVIEW_SCHEMA })
  if (out.review2 && out.review2.findings.some(f => f.severity !== 'low')) {
    out.fix2 = await agent(FIX(out.fix, out.review2), { label: 'fix2:merge', phase: 'Fix', schema: MERGE_SCHEMA })
  }
}
return out
