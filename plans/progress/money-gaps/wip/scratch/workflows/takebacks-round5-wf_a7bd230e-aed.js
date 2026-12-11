export const meta = {
  name: 'takebacks-round5',
  description: 'Answer the fourth review of the takeback group (takebacks-2: a reversal paired by claim number within a company, and its window), then a fifth review',
  phases: [
    { title: 'Fix', detail: 'the builder answers the two open verdicts, test first' },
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
RemitWatch's weekly self-audit (remitwatch/selfcheck.py) counts money on the table: every line with money still recoverable
inside its window, and whether the lists hold it. It must agree with what detection (detect.py) and the states (states.py) do
for the same money: a line wrongly counted sends people after money that is not there; a line wrongly held hides real money.
The takeback group (worktree ${WT}, branch g-takebacks, built at ${BASE}; git log --oneline ${BASE}..HEAD) has had four
reviews. The fourth accepted every commit but two answers on finding takebacks-2:
- ac748d5 (a reversal under another payer id and name of the payer's company takes the payment whose claim number it names):
  the pairing is right and matches detection, but the payer of a payment taken by claim number must also be read as the taker
  for the share moved and for TB10 (_redenied). Otherwise the paying payer's later answer onto the deductible or coinsurance
  after the company's reversal becomes a false gap ($117.60 or $60 in the World test, where detection lists nothing); the CO-50
  case is the same.
- 8ad8c92 (a takeback is dated by the filing indicator of the payment it took back): date and name the line by the whole
  identity of the payment the newest takeback took (payer name, CLP06 as stored, plan, payer id), as detection's TAKEBACK item
  is the paying line's own claim (_emit_taken_back: claim=dict(p, payment_date=day); states.windows dates it by that line's
  payer_group and payer_kind, codes.rule_facts by its name, plan, id and filing indicator). Cases: a Medicaid plan reversed
  under its community-plan name (365 days against 90); a nameless reversal of a Medicare Advantage payment (a regression);
  and the commit's own pinned (None, '16') case, which flips to detection's reading.
The full verdicts and the reviewer's notes: ${S}/listfix/takebacks_review4_open.json. The reviewer's prototype covering both
fixes: ${S}/rv4/fix_sketch_takebacks2.diff (it passes test_audit_more_takebacks.py and test_audit_holdings.py except that
pinned window case, which flips to detection's reading, and passes test_audit_money_rules.py, test_selfcheck.py and
test_money_review_fixes2.py). The reviewer's scratch tests: ${S}/rv4/t/ (test_r4_tb2.py, test_r4_window.py, test_r4_tb14.py;
run from a tree with python3 -m pytest --rootdir=${S}/rv4/t <file>). Optional: the f9bad10 equal-charge residual (name it in
the docstring, or pair by amount first).`

const BUILD_SCHEMA = {
  type: 'object',
  properties: {
    head_commit: { type: 'string' },
    commits: { type: 'array', items: { type: 'object', properties: { sha: { type: 'string' }, subject: { type: 'string' }, answers: { type: 'string' } }, required: ['sha', 'subject'] } },
    not_done: { type: 'array', items: { type: 'object', properties: { item: { type: 'string' }, why: { type: 'string' } }, required: ['item', 'why'] } },
    doc_sentence: { type: 'string' },
    tests_run: { type: 'string' },
  },
  required: ['head_commit', 'commits', 'not_done', 'tests_run'],
}
const REVIEW_SCHEMA = {
  type: 'object',
  properties: {
    verdicts: { type: 'array', items: { type: 'object', properties: { commit: { type: 'string' }, id: { type: 'string' }, verdict: { type: 'string', enum: ['accept', 'fix_needed', 'reject'] }, reasons: { type: 'string' } }, required: ['commit', 'verdict', 'reasons'] } },
    notes: { type: 'string' },
    tests_run: { type: 'string' },
  },
  required: ['verdicts', 'tests_run'],
}

phase('Fix')
const fix = await agent(`You are the builder of the takeback group. Work ONLY in the git worktree ${WT} (cd there first).
${CTX}
Answer both open verdicts: tests first on invented data (the kind fixture of tests.test_audit_money_rules: file, compact,
image; the World helpers the group's tests already use), seen failing for the reason named; then the fix (start from the
prototype, check it, do not trust it blindly); then a break check per fix (undo, see the test fail, restore exactly, git diff).
Update the pinned (None, '16') case to detection's reading only if the money says so, and say why in the commit. Keep every
earlier reviewed behaviour of the group (its tests must still pass unchanged unless a commit shows why). Run
tests/test_audit_more_takebacks.py, tests/test_audit_holdings.py and ${AUDIT_FILES}: ${TESTCMD}. Other agents share this
4-CPU machine: run files in groups, not the whole suite. SQL must run on SQLite 3.40. One commit per fix, git add by name, a
plain-English message, ending with:
${CO}
Never push, rebase or amend; never touch another worktree; no patient data anywhere; files tests/test_scratch_* are scratch.
Return head_commit, your commits, what you did not do and why, a one-sentence doc_sentence for the docs, and the tests run.`,
  { label: 'fifth-fix:takebacks', phase: 'Fix', schema: BUILD_SCHEMA })
if (!fix) return { fix: null }
const review = await agent(`You review commits another agent made to RemitWatch (CLAUDE.md is the project's rules). You are in a
fresh git worktree of your own: FIRST run git checkout -q --detach ${fix.head_commit}. Never push, never change another checkout.
${CTX}
The builder answered with: ${JSON.stringify(fix)}.
Try to REFUTE each new commit: is it right by the money in both directions (a false gap left, a real takeback now held or
dropped), does the audit now agree with detection's TAKEBACK item on the cases named and on the World test on the file and
compact stores, do its tests fail without it (undo, run, restore exactly), and do every earlier commit's tests still pass?
Run tests/test_audit_more_takebacks.py, tests/test_audit_holdings.py and ${AUDIT_FILES}: ${TESTCMD}, and the reviewer's
scratch tests in ${S}/rv4/t/. Write any case you doubt outside the repository, under ${S}/rv5/; commit nothing.
Give a verdict per new commit (accept, fix_needed with exactly what to change and the case, or reject) and a brief check
that the group's earlier commits still pass.`,
  { label: 'fifth-review:takebacks', phase: 'Review', isolation: 'worktree', schema: REVIEW_SCHEMA })
return { fix, review }
