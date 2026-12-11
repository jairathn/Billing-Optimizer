export const meta = {
  name: 'prows-fix',
  description: 'Answer the review of the Work rows fix (WORK_AGAIN): bulk appeal, fax box, chase count, row words, row dates; then an independent review',
  phases: [
    { title: 'Fix', detail: 'one builder answers the review, test first' },
    { title: 'Review', detail: 'an independent skeptic' },
    { title: 'Fix after review', detail: 'answer the second review' },
    { title: 'Second review', detail: 'one more independent review' },
  ],
}

const S = '/tmp/claude-0/s/930212557688/scratchpad'
const REPO = '/home/user/Billing-Optimizer'
const WT = `${REPO}/.claude/worktrees/l-prows`
const BASE = '074e68c'
const CO_AUTHOR = 'Claude Opus 5.5 <noreply@anthropic.com>'
const SESSION_LINK = 'https://claude.ai/code/session_015emqhoDfQeAET3ePexbv2w'
const TESTCMD = "UNSET=$(env | cut -d= -f1 | grep -E '^(ANTHROPIC_BASE_URL|SRFAX_|DROPBOX_|TRIZETTO_|SMTP_|MODMED_|REMITWATCH_)' | sed 's/^/-u /' | tr '\\n' ' '); env $UNSET python3 -m pytest -q -p no:cacheprovider -o tmp_path_retention_policy=failed <files>"

const CONTEXT = `
WHY THIS WORK. RemitWatch's Work now list must hold only items that truly need work, each with the right kind of work, step,
date and amount; the owner's practice manager keeps finding rows that are wrong. Commits 5369cba, 36cb18e and 5335f19 (merged
at ${BASE}) gave an item that comes back to Work now after someone's work (states.WORK_AGAIN rules: follow_up_due,
touched_unsettled, touched_answered, check_first, settled_in_ema and others) a kind of work of its own ('follow' / 'check'),
read from findings.state_rule by insights.work_type, kind_sql, the counts, Today, the batches, the CSV and Ask. An independent
review of those commits (the full text: ${S}/listfix/prows_review.json; its failing probes, invented data only:
${S}/review_prows/test_review_p_rows.py, test_probe_trace_run.py, test_probe_bulk.py, test_probe_between_runs.py and the node
probes drawer_again_check.js, fax_preview_check.js, row_words_check.js, row_dates_check.js; run the pytest ones from a
checkout's root with: python3 -m pytest -q -p no:cacheprovider -p tests.conftest --rootdir=. <file>; the node ones take the
static folder and brief.json) found these defects, in order of risk:
1. The bulk appeal: hindsight's touched_unsettled and touched_answered leave route_of's route 'appeal' (appeal_ok true, no
   appeal_block, BULK_RULE true), so POST /api/appeals/send with bulk true (api.py, which re-checks only BULK_RULE) can fax an
   item the lists call 'Follow up' or 'Check first', and the item vanished from 'Appeal everything appealable' and from its
   Left out line. Route them in states.route_of (the review suggests 'decide', which fits RULE_BACK's words 'Check it before
   working it') so ROUTE_BLOCKS blocks them and the story, panel, Left out line and BULK_RULE agree, AND make the send-time
   bulk check refuse any WORK_AGAIN rule where the column exists (COALESCE(state_rule,'') NOT IN ...), with a test.
2. _appealable_cond hides follow/check items from the bulk view's Left out line (an item EMA shows settled is named nowhere;
   'likely paid' can no longer appear). Build the Left out rows from the signal's kinds and name WORK_AGAIN items with a
   reason of their own.
3. The panel's fax box follows the rule's kind, but the server keeps the signal's: faxes.js drops 'Send the appeal again' for
   an appeal whose every fax failed once its follow-up day passed, and drops 'Appeal by fax' for an open item hindsight put
   back; xpFaxPreview, build_packet and index.html read kindFor too. Give every fax path the signal's kind, as appeals_send does.
4. 'Chase claims the payer never answered' (api._no_answer_summary through kind_sql('chase')) no longer counts every claim no
   payer answered: a NO_ANSWER claim sent again per EMA and still unanswered moves to 'Follow up on work done', which has no
   Today step of its own; FORWARDED_TO_CARRIER under forwarded_late leaves Chase too. Keep the chase signals (NO_ANSWER,
   FORWARDED_TO_CARRIER) in 'chase' under the call rules that still mean no answer, in work_type, kind_sql and the brief's
   table alike (the row can still say 'Follow up now'), or give the follow kind a Today step whose count is its list.
5. False words: desk.js dueOf says 'worked before' for every WORK_AGAIN rule, and the kind's label 'Follow up on work done'
   and its how-text say someone already worked the item, though for check_first, settled_in_ema, patient_paid_co,
   payment_never_arrived, forwarded_late, second_role_short and the archive's follow_up_due after a payer's reversal nobody at
   the practice did anything. Reword the kind so it does not assert work (for example 'Follow up with the payer') or keep the
   words only for rules that follow a person's work.
6. The row's date: the same branch dates the row by its latest open day, not the day its counts use (states.last_day: the
   practice's target while it is open). Use the day the other rows use.
Gaps the review also named (cover them if they are small and safe, else say why not): between runs a waiting item whose
follow-up day passed shows under its first problem's kind on the default view (both hosts, longest on Vercel), the same for a
person's 'worked, waiting' report back on its day; decided_no_appeal in Work now still says 'Appeal by'. Nits: test_work_again
writes its brief to TMPDIR or /tmp instead of tmp_path; desk.js byPayerView groups the follow-ups due by payer but not the
new kind.`

const RULES = `
HOW TO BUILD (CLAUDE.md is the house's rules; these bite here):
1. Test first, on invented data: turn the review's failing probes into real tests next to the code (tests/test_work_again.py,
   tests/test_workable.py, tests/test_bulk_pause.py, tests/test_api_review.py, tests/test_fax.py, tests/test_desk.py and the
   node checks the repository already runs), on the file store AND the compact image where the code runs on both hosts. See
   each fail for the reason named before you fix it.
2. Fix narrowly; think about both directions: an item that needs work must never drop off every list (a silent mistake), and
   no item may be faxed or appealed in bulk while any list calls it follow-up or check-first. states.py is the one place an
   item's state and route are decided; a person's decision is never overwritten by an automatic one.
3. What the biller reads changes with the rule: the kind's label and how-text, the row's words and date, Today's steps,
   docs/OPERATIONS.md where it describes these (plain English, short sentences, no em dashes, no jargon).
4. Run the test files that cover what you changed and the node checks (node tests/calc_model_check.js, node
   tests/lab_review_check.js remitwatch/static, and any node check a changed test runs): ${TESTCMD}. Other agents share this
   4-CPU machine: do not run the whole suite. SQL must run on SQLite 3.40 (no function newer than 3.40).
5. Break check: undo each fix (keep its test), see the test fail for the reason found, restore exactly (git diff).
6. One commit per fix (git add by name, never -A), a plain-English message saying what the biller saw and what now happens,
   ending with these two lines:
   Co-Authored-By: ${CO_AUTHOR}
   Claude-Session: ${SESSION_LINK}
Never: touch another worktree or the main checkout, push, rebase or amend earlier commits, edit plans/, read private data
folders, put patient data anywhere, mark a test skipped, or catch an exception without runlog.caught(exc, step). Files named
tests/test_scratch_* are scratch: never commit them.`

const BUILD_SCHEMA = {
  type: 'object',
  properties: {
    commits: { type: 'array', items: { type: 'object', properties: { sha: { type: 'string' }, subject: { type: 'string' }, answers: { type: 'array', items: { type: 'string' } } }, required: ['sha', 'subject'] } },
    not_done: { type: 'array', items: { type: 'object', properties: { item: { type: 'string' }, why: { type: 'string' } }, required: ['item', 'why'] } },
    tests_run: { type: 'string' },
    notes: { type: 'string' },
  },
  required: ['commits', 'not_done', 'tests_run'],
}
const REVIEW_SCHEMA = {
  type: 'object',
  properties: {
    verdict: { type: 'string', enum: ['accept', 'fix'] },
    findings: { type: 'array', items: { type: 'object', properties: {
      id: { type: 'string' }, severity: { type: 'string', enum: ['high', 'medium', 'low'] }, commit: { type: 'string' },
      summary: { type: 'string' }, scenario: { type: 'string' } }, required: ['id', 'severity', 'summary', 'scenario'] } },
    tests_run: { type: 'string' },
  },
  required: ['verdict', 'findings', 'tests_run'],
}

const buildPrompt = `You are a builder in the worktree ${WT} (branch list/prows, made at ${BASE}). Work only there.
${CONTEXT}
Fix defects 1 to 6, then the gaps and nits where small and safe.
${RULES}
Return your commits (sha, subject, which defects each answers), what you did not do and why, and the tests you ran.`

const reviewPrompt = prior => `You are an independent skeptic reviewing the commits in the worktree ${WT} (git log --oneline ${BASE}..HEAD,
branch list/prows). Do not commit anything; scratch tests go in tests/test_scratch_review_*.py and are deleted when done.
${CONTEXT}
${prior ? `This is the SECOND review. The first review's findings were: ${JSON.stringify(prior.findings)}. Check each high and medium one is fixed with a test, and look again at everything committed since.` : 'Check that each of the six defects is fixed with a test that fails without its fix, using the probes named above.'}
Also: (a) both directions of money and work: find any item that now drops off every list or whose amount or date is now
wrong, and any follow/check item still offered for a bulk or single appeal fax by a page or the server; (b) the lists still
agree with each other (every row in exactly one kind; each count equals its list; the export, Today, the batches and Ask read
the same kind), on the file store, the compact image and a copy without state_rule; (c) the owner's rules in CLAUDE.md and the
house style (no em dashes in pages or docs); (d) SQL on SQLite 3.40. Run the test files that cover the changed code and the
node checks: ${TESTCMD}. Do not run the whole suite (shared machine).
Severity: high = an item faxed or appealed wrongly, a real item hidden, wrong money; medium = a case a practice will meet that
the fix misses; low = wording, docs, test gaps. Give each finding a concrete failing scenario. Verdict "fix" when any high or
medium finding stands.`

const fixPrompt = review => `You are a builder in the worktree ${WT} (branch list/prows). Earlier commits are there (git log --oneline ${BASE}..HEAD): read them.
An independent review found: ${JSON.stringify(review.findings)}
${CONTEXT}
Answer the review: fix every high and medium finding, each with a test that fails first; the low ones that are quick. Where you
disagree, test it and say why. New commits only.
${RULES}
Return your commits, what you did not do and why, and the tests you ran.`

const needsFix = r => r && Array.isArray(r.findings) && r.findings.some(f => f.severity === 'high' || f.severity === 'medium')

phase('Fix')
const build = await agent(buildPrompt, { label: 'fix:prows', phase: 'Fix', schema: BUILD_SCHEMA })
const r1 = await agent(reviewPrompt(null), { label: 'review:prows', phase: 'Review', schema: REVIEW_SCHEMA })
const out = { build, r1 }
if (needsFix(r1)) {
  out.fix1 = await agent(fixPrompt(r1), { label: 'after-review:prows', phase: 'Fix after review', schema: BUILD_SCHEMA })
  out.r2 = await agent(reviewPrompt(r1), { label: 'review2:prows', phase: 'Second review', schema: REVIEW_SCHEMA })
  if (needsFix(out.r2)) {
    out.fix2 = await agent(fixPrompt(out.r2), { label: 'after-review2:prows', phase: 'Fix after review', schema: BUILD_SCHEMA })
  }
}
return out
