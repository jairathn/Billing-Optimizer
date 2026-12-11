export const meta = {
  name: 'detection-denials-round4',
  description: 'Apply the third reviews\' tested fixes to detection (a supplement share alone) and denials (DN9 carried payer, TB12 own claim first), then a fourth review of each',
  phases: [
    { title: 'Fix', detail: 'one builder per group applies and checks the reviewer\'s candidate, test first' },
    { title: 'Review', detail: 'an independent skeptic per group' },
  ],
}
const S = '/tmp/claude-0/s/930212557688/scratchpad'
const REPO = '/home/user/Billing-Optimizer'
const BASE = '0a348cbde803af6ba5895dfbc38ae27afd7ca387'
const CO = 'Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_015emqhoDfQeAET3ePexbv2w'
const TESTCMD = "UNSET=$(env | cut -d= -f1 | grep -E '^(ANTHROPIC_BASE_URL|SRFAX_|DROPBOX_|TRIZETTO_|SMTP_|MODMED_|REMITWATCH_)' | sed 's/^/-u /' | tr '\\n' ' '); env $UNSET python3 -m pytest -q -p no:cacheprovider -o tmp_path_retention_policy=failed <files>"
const AUDIT_FILES = 'every test file that names self_audit, _cov_, short_payments, SHORT_PAY or AUDIT_VERSION (grep -l "self_audit\\|_cov_\\|short_payments\\|SHORT_PAY\\|AUDIT_VERSION" tests/*.py tests/*/*.py) and tests/test_docs.py'

const GROUPS = [
  { name: 'detection', wt: `${REPO}/.claude/worktrees/g-detection`, open: `${S}/listfix/detection_review3_open.json`,
    what: `684a1d1 (a supplement's status 1 share after the denying payer's answer read as a second payer's share): when ONLY the
supplement's status 1 share came after the denial, the denial is listed at $90 with no hint, where the same share sent with claim
status 2 gives $72 and the hint that the primary's payment is probably not on file. The reviewer's change reads the status 1 share
the same way in the two rules that already read the status 2 share: archive_rules.second_payer_share (sec takes a status 1 answer
after another payer's; the 'primary payment on file' test adds and not _after_other_payer(x)) and detect.answered_worth (K14).
Prototype: ${S}/rv3det_k2/proto_share_alone.diff; the reviewer's scratch worlds: ${S}/rv3det_k2/test_rv3det_scratch.py. The K14
part also resizes a Medicare denial whose supplement status 1 share came before it with no Medicare payment on file (status 2
already does this): say so in the commit and the docs. Also name in your notes (do not fix here) the two pre-existing issues the
reviewer found on the base (a worked routine-rate review and a later payment failing closure_proof; a supplement's status 1 share
line rated as an underpayment against the supplement's own rate), so they are kept for later.`,
    tests: `tests/test_detect_more_money_gaps.py, every test file that names the functions you change (grep tests/ for second_payer_share, answered_worth, _after_other_payer), tests/test_cloud.py, tests/test_runlog.py and ${AUDIT_FILES}`,
    detection: true },
  { name: 'denials', wt: `${REPO}/.claude/worktrees/g-denials`, open: `${S}/listfix/denials_review3_open.json`,
    what: `two small fixes the third review asked for, with tested candidates:
1. d3410df (DN9, states): settled._carried_answer reads the carried denial's payer by group (S._same_payer), but detection folds
   by different rules (a line's item carries a whole-claim denial of its service from ANY payer; a whole claim's item carries the
   same payer id's denials). So in the common coordination flow (a line denied CO-22 or CO-27, the visit billed to the other payer,
   which denies the whole claim, the charge removed) a person's charge removal closes as charge_moved and is on no report; the same
   when one payer id answers the resend as its other product; and with another payer id of the same group the write-off is reported
   twice. Candidate: ${S}/rv3_denials/dn9_carried_payer.diff (about 10 lines).
2. 9824270 (TB12, audit): pair a takeback with the payment under its own claim id first, as detection pairs reversals; otherwise a
   real takeback of an original claim, after the duplicate's claim was voided, is counted apart while detection lists it.
   Candidate: ${S}/rv3_denials/tb12_own_claim_first.diff (3 lines).
The reviewer's tests to adopt (invented data, three stores): ${S}/rv3_denials/test_rv3_denials_cases.py; probes:
${S}/rv3_denials/probe_rv3.py. Both candidates together passed test_audit_more_denials.py, test_guard_a_settled.py, the 25 files
that test these rules, test_cloud, test_runlog and test_selfcheck.`,
    tests: `tests/test_audit_more_denials.py, tests/test_guard_a_settled.py, every test file that names the functions you change (grep tests/ for _carried_answer, void_takebacks, settled.), tests/test_cloud.py, tests/test_runlog.py, tests/test_selfcheck.py and ${AUDIT_FILES}`,
    detection: false },
]

const BUILD_SCHEMA = {
  type: 'object',
  properties: {
    head_commit: { type: 'string' },
    commits: { type: 'array', items: { type: 'object', properties: { sha: { type: 'string' }, subject: { type: 'string' }, answers: { type: 'string' } }, required: ['sha', 'subject'] } },
    not_done: { type: 'array', items: { type: 'object', properties: { item: { type: 'string' }, why: { type: 'string' } }, required: ['item', 'why'] } },
    doc_sentence: { type: 'string' },
    notes: { type: 'string' },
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

const fixPrompt = g => `You are the builder of the ${g.name} group of RemitWatch's money-on-the-table work. Work ONLY in the git worktree
${g.wt} (cd there first; built at ${BASE}; git log --oneline ${BASE}..HEAD). Its third independent review accepted every commit but
${g.what}
The review's open verdicts and notes in full: ${g.open}.
Do this: tests first on invented data (the kind fixture of tests.test_audit_money_rules or the World helpers the group's tests use;
file store, compact store and image), seen failing for the reason named; then the fix (start from the candidate, check it, do not
trust it blindly); then a break check per fix (undo, see the test fail, restore exactly, git diff). Every earlier reviewed test of
the group must still pass unchanged. ${g.detection ? 'Detection changes what the billers see on both hosts: no item closed without its proof rows, a person\'s decision never overwritten, the per-run invariants green. ' : ''}Run ${g.tests}: ${TESTCMD}.
Other agents share this 4-CPU machine: run files in groups, never the whole suite. SQL must run on SQLite 3.40. One commit per
fix, git add by name, a plain-English message, ending with:
${CO}
Never push, rebase or amend; never touch another worktree; no patient data anywhere; files tests/test_scratch_* are scratch.
Return head_commit, your commits, what you did not do and why, a one-sentence doc_sentence for the docs, notes, and the tests run.`

const reviewPrompt = (g, fix) => `You review commits another agent made to RemitWatch (CLAUDE.md is the project's rules). You are in a fresh
git worktree of your own: FIRST run git checkout -q --detach ${fix.head_commit}. Never push, never change another checkout.
This is the FOURTH review of the ${g.name} group (built at ${BASE}). The third review accepted every commit but:
${g.what}
The third review's open verdicts and notes: ${g.open}. The builder answered with: ${JSON.stringify(fix)}.
Try to REFUTE each new commit: right by the money in both directions (a real item or line dropped, held or closed wrongly; money
counted twice; an item now listed that is not owed), tests that fail without it (undo, run, restore exactly), every earlier test of
the group still passing. Run ${g.tests}: ${TESTCMD}, and the third reviewer's scratch tests named above. Write any case you doubt
outside the repository, under ${S}/rv4_${g.name}/; commit nothing.
Verdict per new commit: accept, fix_needed (exactly what to change, with the case) or reject. Keep to the new commits; the rest was
accepted.`

const out = await parallel(GROUPS.map(g => async () => {
  const fix = await agent(fixPrompt(g), { label: `fourth-fix:${g.name}`, phase: 'Fix', schema: BUILD_SCHEMA })
  if (!fix) return { name: g.name, fix: null }
  const review = await agent(reviewPrompt(g, fix), { label: `fourth-review:${g.name}`, phase: 'Review', isolation: 'worktree', schema: REVIEW_SCHEMA })
  return { name: g.name, fix, review }
}))
return out
