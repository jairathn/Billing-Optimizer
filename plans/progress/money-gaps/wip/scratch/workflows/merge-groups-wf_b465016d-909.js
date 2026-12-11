export const meta = {
  name: 'merge-groups',
  description: 'Merge reviewed build groups into the merge branch, resolving conflicts by both sides\' intent; an independent review of every resolution',
  phases: [
    { title: 'Merge', detail: 'one merger, branch by branch, tests of both sides' },
    { title: 'Review', detail: 'an independent reviewer reads every resolution (remerge-diff) and reruns both sides\' tests' },
    { title: 'Fix', detail: 'the merger answers the review' },
  ],
}
const S = '/tmp/claude-0/s/930212557688/scratchpad'
const REPO = '/home/user/Billing-Optimizer'
const MW = `${REPO}/.claude/worktrees/m-merge`
const BASE = '0a348cbde803af6ba5895dfbc38ae27afd7ca387'
const RES = `${REPO}/plans/progress/money-gaps/wip/results`
const CO = 'Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_015emqhoDfQeAET3ePexbv2w'
const TESTCMD = "UNSET=$(env | cut -d= -f1 | grep -E '^(ANTHROPIC_BASE_URL|SRFAX_|DROPBOX_|TRIZETTO_|SMTP_|MODMED_|REMITWATCH_)' | sed 's/^/-u /' | tr '\\n' ' '); env $UNSET REMITWATCH_PRIVATE_WORDS=/nonexistent python3 -m pytest -q -p no:cacheprovider -o tmp_path_retention_policy=failed <files>"
const AUDIT_FILES = 'every test file that names self_audit, _cov_, short_payments, SHORT_PAY or AUDIT_VERSION (grep -l "self_audit\\|_cov_\\|short_payments\\|SHORT_PAY\\|AUDIT_VERSION" tests/*.py tests/*/*.py) and tests/test_docs.py'
const B = args.branches   // [{branch, group, results, key}]

const MERGE = `You merge reviewed work into RemitWatch's merge branch (CLAUDE.md is the project's rules). Work ONLY in the git
worktree ${MW} (branch merge/money-gaps): cd there first; it must be clean (git status). Never push, never touch another
worktree or the main checkout, never rewrite history, no network.

Merge these branches, in this order, each with git merge --no-ff (a merge commit of its own):
${B.map((b, i) => `${i + 1}. ${b.branch}: the ${b.group} group of the money-on-the-table work, built at ${BASE} and accepted by its reviews (the reviews and the builders' notes, with each item's doc_sentence, are in ${RES}/${b.results}, in "result", the entry named "${b.key}").`).join('\n')}
The merge branch already holds the holdings and states groups (merged at eaaa616 and 104a1a1, their docs at 99857da: read
git show 99857da to see how docs were added) and the Work rows' fix (074e68c). The groups were built in parallel from the
same base, so they conflict where two of them changed the same rule (git merge-tree showed: selfcheck.py WHOLE_CLAIM_HELD,
_more_entries, _second_denials, reached, NOTE_FIGURES).

RESOLVE BY INTENT, never by picking a side: for each conflict, read both sides' commits (git log -p ${BASE}..<side> -- <file>,
and for the merge branch's side the merged groups' commits), their tests and the reviews' notes, and write the code that does
what BOTH sides' tests and reviews require. Where the two intents truly contradict (one holds a line the other counts), say so
in your report and keep the reviewed behaviour of both where their cases differ; never drop a test of either side. After
each merge: run every test file either side added or changed (git diff --name-only ${BASE}..<branch> -- tests; the same for
the merge branch's groups) and ${AUDIT_FILES}: ${TESTCMD}. All must pass; a failure that the merge caused is fixed in the
merge commit (git commit --amend is allowed ONLY on your own merge commit before the next merge starts).
DOCS: as 99857da did, add each merged item's doc_sentence (plain English, no em dashes) to docs/OPERATIONS.md where the
weekly audit's "Money on the table" is described, and extend selfcheck.NEW_RULES_WORDS["4"] (AUDIT_VERSION "4"'s words for
the owner) with the merged rules, in one docs commit after the merges; run tests/test_docs.py and the audit files again.
Each commit message (the merges' too) says what was merged and how each conflict was resolved, and ends with:
${CO}
Return: the merge commits (sha, branch), each conflict (file, function, how resolved, whether the intents contradicted), the
docs commit, and the tests run with their result.`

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
For each merge: git show --remerge-diff <sha> shows exactly how its conflicts were resolved (git 2.36+). Try to REFUTE each
resolution: does the merged code still do what EACH side's reviewed commits did (read both sides' commits: git log -p
${BASE}..<side>, and the reviews in ${RES}), for the money in both directions (a line held that one side counts, money
counted twice, an item dropped)? Write invented cases where you doubt it (outside the repository, under ${S}/merge_review/;
commit nothing). Run every test file either side added or changed and ${AUDIT_FILES}: ${TESTCMD}. Check the docs: every
merged item's rule said once in plain English, no em dashes, NEW_RULES_WORDS["4"] extended, tests/test_docs.py passing.
Severity: high = wrong money or a reviewed behaviour lost; medium = a case the resolution gets wrong; low = docs, wording.`
const FIX = (m, r) => `You merged branches into RemitWatch's merge branch in ${MW} (head ${m.head}); an independent review found:
${JSON.stringify(r.findings)}
Fix every high and medium finding in new commits on merge/money-gaps (test first where it is a behaviour), the lows if quick;
where you disagree, show it with a test. Run the tests the review names and ${AUDIT_FILES}: ${TESTCMD}. Commit messages end with:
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
}
return out