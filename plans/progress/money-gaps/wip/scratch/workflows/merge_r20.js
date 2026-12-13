export const meta = {
  name: 'merge-r20',
  description: 'Fix the merge branch\'s open medium (a newer own-bill denial hidden behind a held write-off) and its three lows, test first; an independent review until none high or medium is left',
  phases: [
    { title: 'Build', detail: 'one builder in the merge worktree: failing tests first, the fix, break checks, docs' },
    { title: 'Review', detail: 'a fresh reviewer in its own worktree tries to refute each fix with invented cases' },
  ],
}
const S = '/tmp/claude-0/s/301116028638/scratchpad'
const REPO = '/home/user/Billing-Optimizer'
const MW = `${REPO}/.claude/worktrees/m-merge`
const RES = `${REPO}/plans/progress/money-gaps/wip/results`
const PROBES = `${REPO}/plans/progress/money-gaps/wip/scratch/merge_review2/probes`
const CO = 'Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_018uFtDwrMPzNudddATuXExN'
const UNSET = "UNSET=$(env | cut -d= -f1 | grep -E '^(ANTHROPIC_BASE_URL|SRFAX_|DROPBOX_|TRIZETTO_|SMTP_|MODMED_|REMITWATCH_|CRON_)' | sed 's/^/-u /' | tr '\\n' ' ')"
const TESTCMD = `${UNSET}; env $UNSET <python> -m pytest -q -p no:cacheprovider -o tmp_path_retention_policy=failed <files>`
const PYS = 'python3 (3.13, SQLite 3.53), /root/rw-envs/py312/bin/python (3.12, SQLite 3.45: SQL must not name an outer table inside a subquery\'s ORDER BY) and /root/rw-envs/py311/bin/python (3.11, SQLite 3.40: no SQL function newer than 3.40; only tests that serialize a store image may fail there, the "image" kind skips itself)'
const AUDIT_FILES = 'every test file that names self_audit, _cov_, short_payments, SHORT_PAY or AUDIT_VERSION (grep -l "self_audit\\|_cov_\\|short_payments\\|SHORT_PAY\\|AUDIT_VERSION" tests/*.py tests/*/*.py) and tests/test_docs.py'
const FINDINGS = args.findings
const BASE_HEAD = args.head

const RULES = `Rules for this work (CLAUDE.md has them all): invented data only in tests and scratch files; never put a value
read from a file into a message; no em dashes and plain English in docs and comments; never push, never rewrite history
(new commits only), never touch another worktree or the main checkout (${REPO} itself), no network; stop only processes
you started, by their pid (never pkill or killall by pattern: other test runs share this machine); scratch files go under
${S}/r20/ (outside the repository), never in the worktree. Tests run with: ${TESTCMD} (the live feeds' variables unset;
the private words test skips itself without its list, which is right here).`

const BUILD = `You fix the audit in RemitWatch's merge branch (CLAUDE.md is the project's rules). Work ONLY in the git worktree
${MW} (branch merge/money-gaps, head ${BASE_HEAD}): cd there first; it must be clean (git status).

The merge branch merged the write-offs group and the holdings group of the weekly self-audit's "Money on the table"
(selfcheck.self_audit: every line with money still recoverable is listed, held by a person's decision, or a gap). Two
reviews read the merge (${RES}/merge_groups.json: "result", entries review:merge and review2:merge; the merger's answers
in fix:merge). The second review left these open:
${JSON.stringify(FINDINGS, null, 1)}

Fix the medium r2-one-key-newer-denial-held. The rule to keep (CLAUDE.md: every dollar is accounted for once, and a
person's decision holds only the work it was about, never a newer denial nobody decided): one service is one line; it
is a gap when either reading finds a gap (ee6ef83's rule across two bills), on the write-off's own key too. The second
reviewer's note: a plain gap-first tie-break on one key gives the $100 gap but leaves the other bill's held line counted
beside it (two lines for one service), so the fix must carry the write-off's alt keys to the line it keeps. Look at the
same-bill form too (probe test_pa_same_bill_variant: bill 681's own item let go before a newer denial of bill 681 that
nobody decided counts $0 on every tree): decide by the rules whether it is a gap, and pin the answer with a test either
way. Then the three lows if they can be done well: r2-past-window-reverse-double-count (carry the alt keys on the
write-off's past entry; skip it when an alt identity is inside its window), r2-merged-line-decided-over-listed (prefer a
listed line over a decided one among lines that are not gaps, or say the choice plainly in the docstring and the docs),
r2-docs-one-service (docs/OPERATIONS.md's general paragraph "One service, several kinds of money" and the two-unit
sentence).

Where to look: remitwatch/selfcheck.py (_one_service, _one_per_kind, _past_window, _alt_entries, _cov_auto_writeoffs and
its denied_on, _live, _idents); tests/test_audit_more_writeoffs.py (the one-service tests: denied_again, own_item, the
past-window and two-unit tests, about lines 690 to 800) and tests/test_audit_money_rules.py (its kind fixture runs the
file, compact and image stores). The second reviewer's probes are in ${PROBES} (test_probe_r2.py, with the first
review's test_probe_merge1.py and test_probe_merge2.py). They import a helper module, wo_helpers, that was not saved:
rebuild what you need from test_probe_merge1.py's own imports (tests.test_audit_money_rules, tests.test_audit_more_writeoffs,
tests.test_selfcheck.add_item), or write the cases straight into the repository's tests.

How: every behaviour change starts with a test in the repository's tests (invented data, the kind fixture's three stores)
that fails for the reason found; see it fail, fix, see it pass; then break the fix on purpose and see the test fail, and
restore it exactly (git diff shows only your intended change). Keep every existing test passing; never delete or skip one;
if an existing expectation must move, say why in the commit message. The audit's version stays "4" (main is at 3; this
release brings 4): if what the audit counts changes, say it in selfcheck.NEW_RULES_WORDS["4"] (the owner's words) and in
docs/OPERATIONS.md where the weekly audit's "Money on the table" is described, once, in plain English; update the catalog
entry AW9 in plans/progress/money-gaps.md (its Status and Left). Run the tests you touched and ${AUDIT_FILES} in all three
Pythons: ${PYS}. Commit in small commits on merge/money-gaps; each message says what changed and why, and ends with:
${CO}
${RULES}
Return: the commits (sha, subject), each finding's outcome (fixed, documented, disagreed with a test, or not done and why),
the break checks you ran, the tests run with their results per Python, and the new head.`

const BUILD_SCHEMA = {
  type: 'object',
  properties: {
    commits: { type: 'array', items: { type: 'object', properties: { sha: { type: 'string' }, subject: { type: 'string' } }, required: ['sha', 'subject'] } },
    outcomes: { type: 'array', items: { type: 'object', properties: { id: { type: 'string' }, status: { type: 'string', enum: ['fixed', 'documented', 'disagreed', 'not_done'] }, how: { type: 'string' }, tests: { type: 'string' } }, required: ['id', 'status', 'how'] } },
    break_checks: { type: 'string' },
    tests_run: { type: 'string' },
    head: { type: 'string' },
    notes: { type: 'string' },
  },
  required: ['commits', 'outcomes', 'tests_run', 'head'],
}
const REVIEW_SCHEMA = {
  type: 'object',
  properties: {
    verdict: { type: 'string', enum: ['accept', 'fix'] },
    checked: { type: 'array', items: { type: 'object', properties: { id: { type: 'string' }, result: { type: 'string', enum: ['fixed', 'partly', 'not_fixed', 'disagreement_holds'] }, why: { type: 'string' } }, required: ['id', 'result', 'why'] } },
    findings: { type: 'array', items: { type: 'object', properties: { id: { type: 'string' }, severity: { type: 'string', enum: ['high', 'medium', 'low'] }, where: { type: 'string' }, summary: { type: 'string' }, scenario: { type: 'string' } }, required: ['id', 'severity', 'summary', 'scenario'] } },
    tests_run: { type: 'string' },
  },
  required: ['verdict', 'checked', 'findings', 'tests_run'],
}

const REVIEW = (b, n, prior) => `You independently review fixes to the weekly self-audit in RemitWatch's merge branch (CLAUDE.md is the
project's rules). You are in a fresh git worktree of your own: FIRST run git checkout -q --detach ${b.head}. Never push,
never commit, never change another checkout. The fixes are the commits after ${BASE_HEAD} (git log -p ${BASE_HEAD}..${b.head}).
They answer these findings of the merge's second review: ${JSON.stringify(FINDINGS)}
${prior ? `This is review ${n}; the review before found: ${JSON.stringify(prior.findings)}, and the builder answered: ${JSON.stringify(b.outcomes)}. Check each is fixed.` : `The builder reports: ${JSON.stringify(b.outcomes)}; break checks: ${b.break_checks || 'none said'}.`}
Try to REFUTE each fix with invented cases (put them under ${S}/r20_review${n}/, outside the repository; the second
reviewer's probes in ${PROBES} are a start: they import a helper module, wo_helpers, that was not saved, so rebuild what
you need from test_probe_merge1.py's imports). For the money in both directions: a service counted twice or not at all,
a line held that a newer undecided denial should make a gap, a person's decision overwritten or ignored, a line dropped,
the file, compact and image stores disagreeing. Check the new tests fail without the fix (break it on purpose in your own
worktree, then restore it). Run the tests the commits touch and ${AUDIT_FILES} in all three Pythons: ${PYS}. Check the
docs: each rule said once in plain English, no em dashes, NEW_RULES_WORDS["4"] and the catalog's AW9 entry up to date,
tests/test_docs.py passing.
${RULES.replace(`${S}/r20/`, `${S}/r20_review${n}/`)}
Severity: high = wrong money or a reviewed behaviour lost; medium = a case the fix gets wrong; low = docs, wording, a
case named but untested. Verdict accept only when no high or medium is left.`

const FIX = (b, r) => `You fixed the weekly self-audit in RemitWatch's merge branch in ${MW} (branch merge/money-gaps, now at ${b.head}).
An independent review of your commits found:
${JSON.stringify(r.findings, null, 1)}
and checked your earlier outcomes: ${JSON.stringify(r.checked)}
Answer every high and medium finding in new commits (test first where it is a behaviour: see the test fail, fix, break
the fix on purpose and see it fail, restore exactly), the lows if quick; where you disagree, show it with a test and say
why. Run the tests you touched and ${AUDIT_FILES} in all three Pythons: ${PYS}. Commit messages end with:
${CO}
${RULES}
Return the same shape as before, with head the new head and outcomes for this review's findings.`

phase('Build')
let b = await agent(BUILD, { label: 'build:r20', phase: 'Build', schema: BUILD_SCHEMA })
if (!b) return { build: null }
const out = { builds: [b], reviews: [] }
let prior = null
for (let n = 1; n <= 3; n++) {
  const r = await agent(REVIEW(b, n, prior), { label: `review${n}:r20`, phase: 'Review', isolation: 'worktree', schema: REVIEW_SCHEMA })
  out.reviews.push(r)
  if (!r) { log(`review ${n} returned nothing`); break }
  const open = r.findings.filter(f => f.severity !== 'low')
  log(`review ${n}: ${r.verdict}, ${open.length} high or medium, ${r.findings.length - open.length} low`)
  if (!open.length || n === 3) break
  const f = await agent(FIX(b, r), { label: `fix${n}:r20`, phase: 'Build', schema: BUILD_SCHEMA })
  if (!f) { log(`fix ${n} returned nothing`); break }
  out.builds.push(f)
  b = f
  prior = r
}
out.head = b.head
return out