export const meta = {
  name: 'merge-r2',
  description: 'Merge accepted build branches into the merge branch, resolving conflicts by both sides\' intent; an independent review of every resolution',
  phases: [
    { title: 'Merge', detail: 'one merger, branch by branch, tests of both sides' },
    { title: 'Review', detail: 'an independent reviewer reads every resolution (remerge-diff) and reruns both sides\' tests' },
    { title: 'Fix', detail: 'the merger answers the review' },
  ],
}
const ARGS_ = {"tag": "m5", "maxReviews": 3, "branches": [{"branch": "g-denials", "group": "denials (the weekly audit's denials and what the states and the owner's report of staff write-offs read of a claim sent again: DN3, DN9 and its follow-ups, N1 to N3, W, LDUP)", "base": "0a348cbd", "results": "/home/user/Billing-Optimizer/plans/progress/money-gaps/wip/results/r2c_round.json", "key": "stream 'denials' (ACCEPT at dedf25a5 on 18 Dec; earlier rounds: r2b_round.json and r2a_round.json in the same folder)", "detection": true}, {"branch": "g2-unanswered", "group": "unanswered (the weekly audit's never answered inside the filing limit: NA2, NA3, NA5, NA6, NA1c and their reviews; ema_checks' shared readings)", "base": "0a348cbd", "results": "/home/user/Billing-Optimizer/plans/progress/money-gaps/wip/results/r2c_round.json", "key": "stream 'unanswered' (ACCEPT at e200996c on 18 Dec; earlier rounds: r2b_round.json, r2a_round.json, round2a.json)", "detection": true}, {"branch": "g4-critic5", "group": "critic5 (the weekly audit's figure: a G2211 read as detection reads it, short payments that a reversal or the patient's share settled, a second lesion denied as a copy, a second payer's denial filed under that payer's own turn)", "base": "5a4e0ae9", "results": "/home/user/Billing-Optimizer/plans/progress/money-gaps/wip/results/r2rest_round.json", "key": "stream 'critic5' (ACCEPT at 33f08d9d on 18 Dec, with three lows)", "detection": false}], "holds": "merge/r2 is release 1 (5a4e0ae9: the write-offs, short payments, holdings and states groups and the list fixes) with four release 2 groups merged on top. (1) takebacks: merge 92e8a68a, docs b588ab50. (2) g2-unposted (the audit's money to post): merge 1aff1737. (3) g3-second_detect (detection's second payer): merge e0596bd1, docs 17164c4c. (4) g-detection (detection's money gaps and the audit's gates N3 and L2): merge c19f317d, docs 00135313, and a test fix 5fb7c33e. Read their resolutions with git show --remerge-diff <merge>, and the record of the first three in /home/user/Billing-Optimizer/plans/progress/money-gaps/wip/results/r2a_merge.json and r2m3_merge.json. Every behaviour of release 1 and of each branch merged here must hold after your merges.", "notes": "This is release 2's fourth merge into merge/r2; the last batch merges second_audit (parts A and B), round 2's two detection groups and release 1's leftovers on top. What the three branches change: g-denials changes selfcheck's _cov_denials and what holds a denial's line, settled.py (_carried_answer, _bare_settled, _dup_of_processed, _rebill), states.py (_r835 reads ledger_reversed and bill_rows, answered_again), detect.py, cloud.py (SERVING_TABLES and RUN_MADE carry ledger_reversed) and ask_query.py. g2-unanswered changes selfcheck's _cov_unanswered and _Facts (sends, export_statuses, claim_statuses) and ema_checks.py. g4-critic5 changes selfcheck's _g2211_correctable, SHORT_PAY_SQL, the second lesion's copy and _second_denials (their line id moves to the denying payer's own turn), ARCHITECTURE.md, TROUBLESHOOTING.md and static/ops.js. Takebacks and g-detection, both merged, also changed _cov_denials (_refused_by_cut, _shares_beside, _others_shares), and release 1's write-offs changed _second_denials (Medicaid's cap): read both sides' intent and tests there. AUDIT_VERSION stays \"4\" in this merge: the release raises it to \"5\" for every release 2 rule at once. Add the merged rules' words to NEW_RULES_WORDS[\"4\"] as the earlier merges did. An independent reviewer reads merge c19f317d and the two commits after it while you work; if it finds something, you or another agent fix it after your merges: do not stop for it.", "pre": {"head": "5fb7c33e", "commits": ["c19f317d Merge g-detection: detection's money gaps (release 2, third merge)", "00135313 Docs: detection's rules merged from g-detection", "5fb7c33e Tests: Ask's privacy sweep no longer fails by chance on the digits of a random key"], "context": "c19f317d merges branch g-detection (at 73a0acc4, built at 0a348cbd and accepted by its reviews: /home/user/Billing-Optimizer/plans/progress/money-gaps/wip/results/r2b_round.json, stream 'detection') into merge/r2, which held release 1, takebacks (92e8a68a), g2-unposted (1aff1737) and g3-second_detect (e0596bd1). Its merger was cut off after its tests (Python 3.13: one failure, the random one 5fb7c33e fixes; Python 3.11: failures only for want of serialize), so nobody has reviewed it. Its message lists every resolution: check each with git show --remerge-diff c19f317d. Two resolutions deserve the hardest look. First, _zero_paid_worth in detect.py, which now has to hold release 1's sizing (_sibling_size, _priced_size) for both the rule and gate M1's _settled_on. Second, _cov_takebacks in selfcheck.py, where the merger says two reviewed behaviours contradict (takebacks-3, TB14, takebacks-2 and the takebacks merge's own test counted another payer's second-payer share as money come back; gate L2 reads it as the patient's coinsurance paid) and changed the expected dollars of tests in tests/test_audit_more_takebacks.py ($60 to $80, $42 to $50, $40 to $50, $85 to $90, $70 to $90): is each new figure what detection lists for the same world and right by the money, and was no takebacks finding reopened? Look for silent clashes with g3-second_detect as well: both changed detection's reading of a second payer's answer."}}
// args: { branches: [{branch, group, base, results, key, detection}], holds: string, notes: string }
const S = '/tmp/claude-0/s/878973820359/scratchpad'
const REPO = '/home/user/Billing-Optimizer'
const MW = `${REPO}/.claude/worktrees/m-r2`
const RES = `${REPO}/plans/progress/money-gaps/wip/results`
const CO = 'Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01CEMVgEtRgxAPMTNCdMiAoG'
const TESTCMD = "UNSET=$(env | cut -d= -f1 | grep -E '^(ANTHROPIC_BASE_URL|SRFAX_|DROPBOX_|TRIZETTO_|SMTP_|MODMED_|REMITWATCH_|CRON_)' | sed 's/^/-u /' | tr '\\n' ' '); env $UNSET <python> -m pytest -q -p no:cacheprovider -o tmp_path_retention_policy=failed <files> (python3, and /root/rw-envs/py311/bin/python for SQLite 3.40)"
const AUDIT_FILES = 'every test file that names self_audit, _cov_, short_payments, SHORT_PAY or AUDIT_VERSION (grep -l "self_audit\\|_cov_\\|short_payments\\|SHORT_PAY\\|AUDIT_VERSION" tests/*.py tests/*/*.py) and tests/test_docs.py'
const DET_FILES = 'for a branch that changes detection, the states or the story (detect.py, ema_checks.py, archive_rules.py, states.py, settled.py, story.py, insights.py, api*.py, static/): every test file that names a function or signal it changed (grep tests/), tests/test_cloud.py, tests/test_runlog.py, tests/test_states.py, tests/test_work_again.py and tests/test_workable.py, and the node checks (node tests/calc_model_check.js; node tests/lab_review_check.js remitwatch/static) when static/ changed'
const B = ARGS_.branches

const MERGE = `You merge reviewed work into RemitWatch's merge branch (CLAUDE.md is the project's rules). Work ONLY in the git
worktree ${MW} (branch merge/r2, made at release 1's code 5a4e0ae9): cd there first; it must be clean (git status). Never push, never touch another
worktree or the main checkout, never rewrite history, no network. Never read /root/rw-priv or any other private folder.

Merge these branches, in this order, each with git merge --no-ff (a merge commit of its own):
${B.map((b, i) => `${i + 1}. ${b.branch}: ${b.group}, built at ${b.base} and accepted by its reviews (${b.results ? `the reviews and the builders' notes are in ${b.results}${b.key ? `, the entry named "${b.key}"` : ''}` : 'its commits say what each fix does'}).`).join('\n')}
${ARGS_.holds}
${ARGS_.notes || ''}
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
Commit each merge as soon as its tests pass, before the next starts: a usage limit can stop you at any moment, and the next
agent starts from what you committed. Run test files in two or three groups side by side in one command (never more: the
machine is shared). The scratchpad ${S} is shared by every agent: write only under ${S}/mr2_${ARGS_.tag || 'b'}/ (make it).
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
in a fresh git worktree of your own: FIRST run git checkout -q --detach ${m.head}. Never push, never change another checkout. Never read /root/rw-priv or any other private folder.
The merger merged: ${JSON.stringify(m.merges)}; it says it resolved: ${JSON.stringify(m.conflicts)}; docs: ${m.docs_commit || 'none'}.
The branches and their reviews: ${JSON.stringify(B)}.
For each merge: git show --remerge-diff <sha> shows exactly how its conflicts were resolved (git 2.36+). Try to REFUTE each
resolution: does the merged code still do what EACH side's reviewed commits did, for the money in both directions (a line held
that one side counts, money counted twice, an item dropped or closed that one side keeps open, a step or amount one side fixed
undone by the other)? Look for silent semantic clashes as well (no textual conflict, the same money changed twice). Write
invented cases where you doubt it (outside the repository, under ${S}/merge_review_${ARGS_.tag || 'b'}/; commit nothing). Run every test file
either side added or changed, ${AUDIT_FILES}, and ${DET_FILES}: ${TESTCMD}. Check the docs: every merged rule said once in
plain English, no em dashes, NEW_RULES_WORDS extended for audit rules, tests/test_docs.py passing.
Severity: high = wrong money or a reviewed behaviour lost; medium = a case the resolution gets wrong; low = docs, wording.`
const FIX = (m, r) => `You merged branches into RemitWatch's merge branch in ${MW} (head ${m.head}); an independent review found:
${JSON.stringify(r.findings)}
Fix every high and medium finding in new commits on merge/r2 (Never read /root/rw-priv or any other private folder.) (test first where it is a behaviour), the lows if quick;
where you disagree, show it with a test. Run the tests the review names, ${AUDIT_FILES} and ${DET_FILES}: ${TESTCMD}. Commit
messages end with:
${CO}
Return the same shape as before, with head the new head.`

// merge_batch3 (14 Dec): the merge and an optional review of earlier unreviewed commits (ARGS_.pre) run side by side; then
// review and fix rounds, up to ARGS_.maxReviews (default 3), always ending on a review.
const MAXR = ARGS_.maxReviews || 3
const PRE = p => `You independently review commits on RemitWatch's merge branch that nobody has reviewed yet (CLAUDE.md is the
project's rules). You are in a fresh git worktree of your own: FIRST run git checkout -q --detach ${p.head}. Never push, never
change another checkout. Never read /root/rw-priv or any other private folder. The commits: ${JSON.stringify(p.commits)}. ${p.context}
Try to REFUTE each commit: does it fix what it says, for the money in both directions, on both hosts (the file store and the
compact image), without undoing a reviewed behaviour? Is every finding it answers really closed? Write invented cases where you
doubt it (outside the repository, under ${S}/merge_review_${ARGS_.tag}_pre/; commit nothing). Run the tests the commits add or
change, the tests of the findings, ${AUDIT_FILES} and ${DET_FILES}: ${TESTCMD}. Check the docs: plain English, no em dashes,
tests/test_docs.py passing.
Severity: high = wrong money or a reviewed behaviour lost; medium = a case the commits get wrong; low = docs, wording.`

phase('Merge')
const both = await parallel([
  () => agent(MERGE, { label: 'merge', phase: 'Merge', schema: MERGE_SCHEMA }),
  () => ARGS_.pre ? agent(PRE(ARGS_.pre), { label: 'review:pre', phase: 'Review', isolation: 'worktree', schema: REVIEW_SCHEMA }) : Promise.resolve(null),
])
const m = both[0], pre = both[1]
const out = { merge: m, pre, rounds: [] }
if (!m) return out
let cur = m
const seen = []
if (pre && pre.findings.some(f => f.severity !== 'low')) {
  out.prefix = await agent(FIX(m, pre) + `\nThese findings are about the commits ${JSON.stringify(ARGS_.pre.commits)}, which sit below your merges.`, { label: 'fix:pre', phase: 'Fix', schema: MERGE_SCHEMA })
  if (out.prefix) cur = Object.assign({}, out.prefix, { merges: m.merges, conflicts: m.conflicts.concat(out.prefix.conflicts || []), docs_commit: out.prefix.docs_commit || m.docs_commit })
  seen.push(...pre.findings)
}
for (let n = 1; n <= MAXR; n++) {
  const extra = (out.prefix && n === 1 ? `\nThe merger then answered a review of the commits below the merges (${JSON.stringify(ARGS_.pre.commits)}), whose findings were: ${JSON.stringify(pre.findings)}. Review those answers (git log ${m.head}..${cur.head}) too and check each finding is fixed.` : '')
    + (n > 1 ? `\nThis is review ${n}; the earlier reviews found: ${JSON.stringify(seen)}. Check each is fixed, and review the commits since ${out.rounds[n - 2].head_before} as hard as the merges.` : '')
  const r = await agent(REVIEW(cur) + extra, { label: `review${n}:merge`, phase: 'Review', isolation: 'worktree', schema: REVIEW_SCHEMA })
  out.rounds.push({ review: r, head_before: cur.head })
  if (!r) break
  seen.push(...r.findings)
  if (!r.findings.some(f => f.severity !== 'low') || n === MAXR) break
  const fx = await agent(FIX(cur, r), { label: `fix${n}:merge`, phase: 'Fix', schema: MERGE_SCHEMA })
  out.rounds[out.rounds.length - 1].fix = fx
  if (!fx) break
  out.rounds[out.rounds.length - 1].head_before = cur.head
  cur = Object.assign({}, fx, { merges: m.merges, conflicts: m.conflicts.concat(fx.conflicts || []), docs_commit: fx.docs_commit || cur.docs_commit })
}
out.head = cur.head
const last = out.rounds.length ? out.rounds[out.rounds.length - 1].review : null
log(`batch ${ARGS_.tag}: ${out.rounds.length} review(s); last ${last ? last.verdict : 'none'}; open high or medium: ${last ? last.findings.filter(f => f.severity !== 'low').length : 'unknown'}; head ${cur.head}`)
return out
