export const meta = {
  name: 'takebacks-round6',
  description: 'Last round of the takeback group: the claim-number reading in TB9 and the price, from the fifth review\'s sketch; then a short review',
  phases: [
    { title: 'Fix', detail: 'the builder applies and checks the sketch, test first' },
    { title: 'Review', detail: 'an independent skeptic' },
  ],
}
const S = '/tmp/claude-0/s/930212557688/scratchpad'
const REPO = '/home/user/Billing-Optimizer'
const WT = `${REPO}/.claude/worktrees/g-takebacks`
const BASE = '0a348cbde803af6ba5895dfbc38ae27afd7ca387'
const CO = 'Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_015emqhoDfQeAET3ePexbv2w'
const TESTCMD = "UNSET=$(env | cut -d= -f1 | grep -E '^(ANTHROPIC_BASE_URL|SRFAX_|DROPBOX_|TRIZETTO_|SMTP_|MODMED_|REMITWATCH_)' | sed 's/^/-u /' | tr '\\n' ' '); env $UNSET python3 -m pytest -q -p no:cacheprovider -o tmp_path_retention_policy=failed <files>"
const AUDIT_FILES = 'every test file that names self_audit, _cov_, short_payments, SHORT_PAY or AUDIT_VERSION (grep -l "self_audit\\|_cov_\\|short_payments\\|SHORT_PAY\\|AUDIT_VERSION" tests/*.py tests/*/*.py) and tests/test_docs.py'
const CTX = `
The takeback group of RemitWatch's weekly self-audit (worktree ${WT}, branch g-takebacks, built at ${BASE}) has had five reviews.
The fifth accepted every commit but cc684b7 (the payer of a payment its company's reversal took by claim number answers as the
taking payer): the same reading is still missing from two more parts of the rule, where the audit disagrees with detection and with
the same money reversed by the paying payer itself (residuals, not regressions):
(1) TB9, a recode in the reversing remittance, gives a false gap: _replaced_payments looks for the claim that paid the code before
the first takeback by the reversing payer's key alone. Change: in the TB9 pass, build the takers as _cov_takebacks does (the newest
takeback's payer key, plus the payers of payments the taking payer's own takebacks took by claim number: _what_stands(d['rows'])[3],
with the same filter), pass them to _replaced_payments, and read both its paid_by claim and the new claim's payer with _of_payers.
(2) The price: a payment its own payer took back after it is no payment again, but d['taken_by'] holds only the reversing payer's
key, so the paying payer's repayment, which a second company reversal took by claim number, still counts as standing and sets the
price.
The full verdict and notes: ${S}/listfix/takebacks_review5_open.json. The reviewer's sketch: ${S}/rv5/fix_sketch_takebacks2_r5.diff;
its asserting cases: ${S}/rv5/t/test_r5_fix_cases.py (run from a tree with python3 -m pytest --rootdir=${S}/rv5/t <file>).
Optional nit: two takebacks on the same newest day are read in storage order (no ORDER BY); a tie-break by line key makes it
deterministic.`
const BUILD_SCHEMA = { type: 'object', properties: { head_commit: { type: 'string' }, commits: { type: 'array', items: { type: 'object', properties: { sha: { type: 'string' }, subject: { type: 'string' } }, required: ['sha', 'subject'] } }, not_done: { type: 'array', items: { type: 'object', properties: { item: { type: 'string' }, why: { type: 'string' } }, required: ['item', 'why'] } }, doc_sentence: { type: 'string' }, tests_run: { type: 'string' } }, required: ['head_commit', 'commits', 'not_done', 'tests_run'] }
const REVIEW_SCHEMA = { type: 'object', properties: { verdicts: { type: 'array', items: { type: 'object', properties: { commit: { type: 'string' }, verdict: { type: 'string', enum: ['accept', 'fix_needed', 'reject'] }, reasons: { type: 'string' } }, required: ['commit', 'verdict', 'reasons'] } }, notes: { type: 'string' }, tests_run: { type: 'string' } }, required: ['verdicts', 'tests_run'] }
phase('Fix')
const fix = await agent(`You are the builder of the takeback group. Work ONLY in ${WT} (cd there first; git log --oneline ${BASE}..HEAD).
${CTX}
Tests first on invented data (the kind fixture: file, compact, image; and the World helpers the group's tests use), seen failing for
the reason named; then the fix (start from the sketch, check it); then a break check per fix (undo, see it fail, restore exactly).
Every earlier test of the group must still pass unchanged. Run tests/test_audit_more_takebacks.py, tests/test_audit_holdings.py and
${AUDIT_FILES}: ${TESTCMD}. Other agents share this 4-CPU machine: run files in groups. SQL on SQLite 3.40. One commit per fix, git
add by name, a plain-English message ending with:
${CO}
Never push, rebase or amend; never touch another worktree; no patient data; tests/test_scratch_* are scratch.
Return head_commit, commits, not_done with why, a doc_sentence and the tests run.`, { label: 'sixth-fix:takebacks', phase: 'Fix', schema: BUILD_SCHEMA })
if (!fix) return { fix: null }
const review = await agent(`You review commits another agent made to RemitWatch's weekly self-audit (CLAUDE.md is the project's rules).
You are in a fresh git worktree of your own: FIRST run git checkout -q --detach ${fix.head_commit}. Never push or change another checkout.
${CTX}
The builder answered: ${JSON.stringify(fix)}.
Try to REFUTE each new commit (right by the money both ways; agrees with detection on the cases named and the World test on file and
compact; its tests fail without it; every earlier test of the group still passes). Run tests/test_audit_more_takebacks.py,
tests/test_audit_holdings.py and ${AUDIT_FILES}: ${TESTCMD}, and the fifth reviewer's cases in ${S}/rv5/t/. Scratch only under
${S}/rv6/; commit nothing. A verdict per new commit. Name any further residual you find, but mark fix_needed only for a regression
or a case where the audit now counts money wrongly that it counted rightly before this round.`, { label: 'sixth-review:takebacks', phase: 'Review', isolation: 'worktree', schema: REVIEW_SCHEMA })
return { fix, review }
