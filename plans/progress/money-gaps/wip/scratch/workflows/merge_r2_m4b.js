export const meta = {
  name: 'merge-r2',
  description: 'Merge accepted build branches into the merge branch, resolving conflicts by both sides\' intent; an independent review of every resolution',
  phases: [
    { title: 'Merge', detail: 'one merger, branch by branch, tests of both sides' },
    { title: 'Review', detail: 'an independent reviewer reads every resolution (remerge-diff) and reruns both sides\' tests' },
    { title: 'Fix', detail: 'the merger answers the review' },
  ],
}
const ARGS_ = {"tag": "r2m4b", "maxReviews": 3, "branches": [{"branch": "g-detection", "group": "detection (release 2's detection group: a claim paid on the 835 and EMA's money to post read as one, another payer's $0 'pays first' answer beside its later share, the rate review whose claims were all taken back, the self-audit's takebacks beside another payer's share; gate fixes M1, L1, L2 and the fourth review's)", "base": "0a348cbd", "results": "/home/user/Billing-Optimizer/plans/progress/money-gaps/wip/results/r2b_round.json", "key": "stream 'detection' (its answer and its review of 18 Dec, ACCEPT at 73a0acc4 with lows; earlier rounds: r2a_round.json in the same folder, entries answer2:detection and review1:detection, and lost_17dec.md, 'Round B')", "detection": true}], "holds": "merge/r2 is release 1 (5a4e0ae9: the write-offs, short payments, holdings and states groups and the list fixes) with three release 2 groups merged on top. (1) takebacks: merge 92e8a68a, docs b588ab50 (renamed takebacks' helper to _one_service_two_codes and its line field to 'also_keys'; added _refused_by_cut; paid_on dated by the payment the takeback took). (2) g2-unposted: merge 1aff1737 (selfcheck's money to post: NP-L runs after release 1's _live in _line_entries; _whole_checks keys checks by number and payer family and judges with DIFF_MIN only; release 1's 'own' became own_overs and g2's became recovered). (3) g3-second_detect: merge e0596bd1 (detection's second payer; hindsight._answers_posted now also pairs postings by trace_835), docs 17164c4c. Read the resolutions with git show --remerge-diff <merge> and their record in /home/user/Billing-Optimizer/plans/progress/money-gaps/wip/results/r2a_merge.json and r2m3_merge.json. Every behaviour of release 1 and of each branch merged here must hold after the merge.", "notes": "This is release 2's third merge into merge/r2; later batches merge denials, unanswered, second_audit, the two detection groups of round 2, critic5 and release 1's leftovers on top. g-detection changes detect.py's second payer reading (_second_payers_answer, _settled_on, _zero_paid_worth: the $0 CARC 22 or 23 answer beside another payer's paid answer), the rate review hint (_emit_pattern_settled) and selfcheck's _cov_takebacks (_others_shares, _shares_beside). g3-second_detect (merged) also changed detect.py's second payer rules, and takebacks (merged) changed _cov_takebacks: read both sides' intent and tests, and where a case is read two ways, say so as contradicted with the case. AUDIT_VERSION stays \"4\" in this merge: the release raises it to \"5\" for every release 2 rule at once (version 4 is live on main since release 1). Add the merged rules' words to NEW_RULES_WORDS[\"4\"] as the earlier merges did; the release moves them. Scratch files only under /tmp/claude-0/s/878973820359/scratchpad/mr2m4/ (other agents share the scratchpad: never write a file outside your own folder there). A FIRST TRY OF THIS MERGE was cut off by the five-hour usage limit on 18 Dec (the container restarted after; the worktree kept its state). It made the merge commit c19f317d (its message lists the resolutions) and left the docs step uncommitted in the worktree (git diff: docs/OPERATIONS.md, docs/TROUBLESHOOTING.md, remitwatch/selfcheck.py). Its scratch folder, /tmp/claude-0/s/878973820359/scratchpad/mr2m4/, holds its test logs: on Python 3.13 group 00 of its run ended exit=1, and it is not known whether that run came before or after its last change, so nothing in it counts as checked. Do not redo the merge and do not reset: treat c19f317d as your own merge to check. Read every resolution yourself (git show --remerge-diff c19f317d), check each against both sides' intent and tests, fix any that is wrong in a new commit, run the tests the merge calls for, then check and finish the docs step and commit it. Return c19f317d as the merge, with every conflict and how it was resolved, as if you had made it. Use /tmp/claude-0/s/878973820359/scratchpad/mr2m4b/ for your own scratch."}
// args: { branches: [{branch, group, base, results, key, detection}], holds: string, notes: string }
const S = '/tmp/claude-0/s/878973820359/scratchpad'
const REPO = '/home/user/Billing-Optimizer'
const MW = `${REPO}/.claude/worktrees/m-r2`
const RES = `${REPO}/plans/progress/money-gaps/wip/results`
const CO = 'Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01CEMVgEtRgxAPMTNCdMiAoG'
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
