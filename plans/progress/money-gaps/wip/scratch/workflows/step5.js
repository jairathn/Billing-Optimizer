export const meta = {
  name: 'step5-fixes',
  description: 'Fix the confirmed findings of the earlier review (short payments 1 and 2, denials and write-offs 1, 2 and 3) on the merged head, test first, each reviewed by a fresh skeptic',
  phases: [
    { title: 'Fix', detail: 'one builder, one finding at a time, test first' },
    { title: 'Review', detail: 'a fresh skeptic per fix' },
    { title: 'Answer', detail: 'the builder answers a review that asks for a change' },
  ],
}
// args: { base: '<merge/money-gaps head the worktree s5 was made at>' }
const S = '/tmp/claude-0/s/930212557688/scratchpad'
const REPO = '/home/user/Billing-Optimizer'
const WT = `${REPO}/.claude/worktrees/s5`
const BASE = args.base
const CO = 'Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_015emqhoDfQeAET3ePexbv2w'
const TESTCMD = "UNSET=$(env | cut -d= -f1 | grep -E '^(ANTHROPIC_BASE_URL|SRFAX_|DROPBOX_|TRIZETTO_|SMTP_|MODMED_|REMITWATCH_)' | sed 's/^/-u /' | tr '\\n' ' '); env $UNSET python3 -m pytest -q -p no:cacheprovider -o tmp_path_retention_policy=failed <files>"
const AUDIT_FILES = 'every test file that names self_audit, _cov_, short_payments, SHORT_PAY or AUDIT_VERSION (grep -l "self_audit\\|_cov_\\|short_payments\\|SHORT_PAY\\|AUDIT_VERSION" tests/*.py tests/*/*.py) and tests/test_docs.py'
const R2 = `${S}/review2`
const FINDINGS = `${REPO}/plans/progress/money-gaps/review/review_findings_short_payments.json and review_findings_denials_writeoffs.json (in the main checkout)`

const CTX = `
RemitWatch's weekly self-audit (remitwatch/selfcheck.py: self_audit, _cov_all, the _cov_* rules over class _Facts) counts money on
the table: every line with money still recoverable inside its window, and whether the lists hold it. It is the product's own
measure of "95% of the recoverable money is on the lists", so it must be right in both directions: a line wrongly dropped hides
money from the owner (a silent mistake, the worst kind); a line wrongly counted sends people after money that is not there. Its
rules are its own, yet must agree with what detection (detect.py) and the states (states.py) do for the same money.
An earlier review of the branch's audit commits (findings: ${FINDINGS}) was verified on 11 Dec at 0a348cbd by skeptics who wrote
failing tests and drafted fixes; all four serious findings were confirmed:
- short_payments-1 (high): the SP1 rule reads a plan's rate from 3 lines with 2 in 3 at one amount, counting the lines it judges,
  under insurer_key.split_keys (group number, product type, contract class with no office state); lines detection lists in Work now
  leave the audit's money entirely, so with no item they are not even a gap. Test: ${R2}/short_payments-1/test_short_payments_1.py;
  drafted fix: ${R2}/short_payments-1/fix.diff (K12 keys bound to the office state; a line leaves the money only when paid exactly its
  own product's amount and never when the payer allows that amount on 5 or more lines; a group read apart only by detection's
  read-apart test).
- short_payments-2 (medium): _made_up_since builds 'later' from facts.answers(key), read by bill, date and code only, so a later
  answer to ANOTHER lesion of the same code makes up the short one. Test: ${R2}/short_payments-2/test_short_payments_2.py; the draft
  is in the verifier's result (journal of run wf_9481f033-107, agent label verify:short_payments-2, field fix).
- denials_writeoffs-1 (high): _cov_auto_writeoffs treats all of EMA's allowed amount beyond the insurance money as the patient's
  share (moved = max(patient_share, allowed - ins_paid)), so a priced denial (B6 allowed, paid $0, CO-97, written off by EMA's
  posting rule) is dropped silently. Test: ${R2}/denials_writeoffs-1/test_denials_writeoffs_1.py; draft in the verifier's result and
  ${REPO}/plans/progress/money-gaps/review/drafts/denials_writeoffs-1.diff.
- denials_writeoffs-2 (medium): _cov_auto_writeoffs drops every reason in ROUTINE_CARCS, which includes 42 and B6, so a whole line
  written off under CO-42 or CO-B6 with nothing paid or allowed is skipped, while detection lists it (EMA_DENIED / DENIED_OTHER).
  Test: ${R2}/denials_writeoffs-2/test_denials_writeoffs_2.py; draft: ${R2}/denials_writeoffs-2/fix.patch and
  ${REPO}/plans/progress/money-gaps/review/drafts/denials_writeoffs-2.diff.
- denials_writeoffs-3 (low, not verified): the write-off rule decides which G2211 question holds a line by EMA's primary payer name,
  while the owner's G2211_DENIED question is keyed by the 835 payer name, so in many-payer groups (plan administrators, supplement
  carriers) a differing EMA name leaves the line an unheld gap. Its suggested fix: for a G2211 in a many-payer group, take the payer
  name and id from the service's newest 835 answer when one is on file. Draft: ${REPO}/plans/progress/money-gaps/review/drafts/denials_writeoffs-3.diff.
The drafts are leads, never applied as they are: the merged head has moved (write-offs and short payments groups merged since
0a348cbd changed these same rules: read git log ${'0a348cbde803af6ba5895dfbc38ae27afd7ca387'}..HEAD -- remitwatch/selfcheck.py).`

const BUILD_SCHEMA = {
  type: 'object',
  properties: {
    id: { type: 'string' },
    status: { type: 'string', enum: ['fixed', 'already_right', 'refuted', 'not_done'] },
    head_commit: { type: 'string' },
    commits: { type: 'array', items: { type: 'object', properties: { sha: { type: 'string' }, subject: { type: 'string' } }, required: ['sha', 'subject'] } },
    doc_sentence: { type: 'string' },
    notes: { type: 'string' },
    tests_run: { type: 'string' },
  },
  required: ['id', 'status', 'head_commit', 'commits', 'tests_run'],
}
const REVIEW_SCHEMA = {
  type: 'object',
  properties: {
    verdict: { type: 'string', enum: ['accept', 'fix_needed', 'reject'] },
    reasons: { type: 'string' },
    tests_run: { type: 'string' },
  },
  required: ['verdict', 'reasons', 'tests_run'],
}

const STREAMS = [
  { name: 'short_payments', wt: `${REPO}/.claude/worktrees/s5-sp`, branch: 's5/short_payments', ids: ['short_payments-1', 'short_payments-2'] },
  { name: 'denials_writeoffs', wt: `${REPO}/.claude/worktrees/s5-dw`, branch: 's5/denials_writeoffs', ids: ['denials_writeoffs-1', 'denials_writeoffs-2', 'denials_writeoffs-3'] },
]
const STREAM_SCHEMA = {
  type: 'object',
  properties: {
    head_commit: { type: 'string' },
    findings: { type: 'array', items: BUILD_SCHEMA },
    tests_run: { type: 'string' },
  },
  required: ['head_commit', 'findings', 'tests_run'],
}

const fixPrompt = st => `You fix confirmed findings in RemitWatch's weekly self-audit. Work ONLY in the git worktree ${st.wt}
(branch ${st.branch}, made at ${BASE}, the merged head); cd there first.
${CTX}
YOUR FINDINGS, in this order: ${st.ids.join(', ')}. For each:
1. Copy its verifier's test (or, for denials_writeoffs-3, write one: the many-payer group, an EMA name that differs from the 835's,
   the owner's G2211 question open, with and without the 835 on file) into tests/ under a real name (one file for this stream,
   tests/test_audit_review_fixes_${st.name}.py), invented data only, on the file store, the compact store and the image. Run it on
   this head: if it passes already (a merged group fixed it), say already_right and commit the test alone as a pin. If its premise
   does not hold on this head, say refuted with the case.
2. Otherwise fix the rule as narrowly as the evidence allows, starting from the draft, checking it against what detection does for
   the same money (run the real Detector on the test's world where the verifier did). Then break-check (undo the fix, see the test
   fail for the reason found, restore exactly).
3. Run the new test file and ${AUDIT_FILES}: ${TESTCMD}. Other agents share this 4-CPU machine: run files in groups, never the
   whole suite. SQL must run on SQLite 3.40. Where an audit rule's words change, extend selfcheck.NEW_RULES_WORDS for the current
   AUDIT_VERSION and docs/OPERATIONS.md's "Money on the table" in plain English (no em dashes).
4. Commit each fix on its own (git add by name, never -A), a plain-English message saying what the audit got wrong and what it now
   does, ending with:
${CO}
Never push, rebase or amend; never touch another worktree; no patient data anywhere; tests/test_scratch_* are scratch.
Return head_commit, one entry per finding (id, status, head_commit, commits, doc_sentence, notes, tests_run) and the tests run.`

const reviewPrompt = (st, fix, prior) => `You review fixes another agent made to RemitWatch's weekly self-audit (CLAUDE.md is the project's rules).
You are in a fresh git worktree of your own: FIRST run git checkout -q --detach ${fix.head_commit}. Never push, never change another
checkout. The commits under review: git log --oneline ${BASE}..${fix.head_commit}.
${CTX}
THE FINDINGS: ${st.ids.join(', ')}. The builder's report: ${JSON.stringify(fix)}.
${prior ? `This is a SECOND review; the first said: ${JSON.stringify(prior)}. Check each point is answered.` : ''}
For each finding, try to REFUTE the fix: right by the money in both directions (a real line now dropped or held wrongly, money
counted twice, a line counted that detection rightly leaves)? Does the audit now agree with detection on the finding's cases and on
the other cases the change touches (find the other callers of what changed)? Does its test fail without it (undo, run, restore
exactly)? Do the merged groups' audit tests still pass? Run the new test file and ${AUDIT_FILES}: ${TESTCMD}. Write any case you
doubt outside the repository, under ${S}/rv_s5_${st.name}/; commit nothing.
Return one verdict per finding.`
const RV_SCHEMA = {
  type: 'object',
  properties: {
    verdicts: { type: 'array', items: { type: 'object', properties: { id: { type: 'string' }, verdict: { type: 'string', enum: ['accept', 'fix_needed', 'reject'] }, reasons: { type: 'string' } }, required: ['id', 'verdict', 'reasons'] } },
    tests_run: { type: 'string' },
  },
  required: ['verdicts', 'tests_run'],
}
const answerPrompt = (st, fix, review) => `${fixPrompt(st)}
YOU ALREADY WORKED THESE FINDINGS (your report: ${JSON.stringify(fix)}). A fresh reviewer answered: ${JSON.stringify(review)}.
Answer every verdict that is not accept with new commits (test first, break check), or show with a test why the reviewer is wrong.
Return the same shape.`

phase('Fix')
const out = await parallel(STREAMS.map(st => async () => {
  const fix = await agent(fixPrompt(st), { label: `fix:${st.name}`, phase: 'Fix', schema: STREAM_SCHEMA })
  if (!fix) return { name: st.name, fix: null }
  const res = { name: st.name, fix }
  res.review = await agent(reviewPrompt(st, fix, null), { label: `review:${st.name}`, phase: 'Review', isolation: 'worktree', schema: RV_SCHEMA })
  if (res.review && res.review.verdicts.some(v => v.verdict !== 'accept')) {
    res.answer = await agent(answerPrompt(st, fix, res.review), { label: `answer:${st.name}`, phase: 'Answer', schema: STREAM_SCHEMA })
    if (res.answer) res.review2 = await agent(reviewPrompt(st, res.answer, res.review), { label: `review2:${st.name}`, phase: 'Review', isolation: 'worktree', schema: RV_SCHEMA })
  }
  return res
}))
return out
