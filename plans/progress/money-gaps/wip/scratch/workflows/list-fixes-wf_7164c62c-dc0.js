export const meta = {
  name: 'list-fixes',
  description: 'Fix the rules the judge read found wrong on Work now, test first; each group reviewed, answered and reviewed again',
  phases: [
    { title: 'Build', detail: 'builders in their worktrees, one task file each, test first' },
    { title: 'Review', detail: 'an independent skeptic per group' },
    { title: 'Fix after review', detail: 'the group answers its review' },
    { title: 'Second review', detail: 'one more independent review' },
  ],
}

const S = '/tmp/claude-0/s/930212557688/scratchpad'
const REPO = '/home/user/Billing-Optimizer'
const WT = `${REPO}/.claude/worktrees`
const BASE = '074e68c'
const CO_AUTHOR = 'Claude Opus 5.5 <noreply@anthropic.com>'
const SESSION_LINK = 'https://claude.ai/code/session_015emqhoDfQeAET3ePexbv2w'
const TESTCMD = "UNSET=$(env | cut -d= -f1 | grep -E '^(ANTHROPIC_BASE_URL|SRFAX_|DROPBOX_|TRIZETTO_|SMTP_|MODMED_|REMITWATCH_)' | sed 's/^/-u /' | tr '\\n' ' '); env $UNSET python3 -m pytest -q -p no:cacheprovider -o tmp_path_retention_policy=failed <files>"

const GROUPS = args.groups

const CONTEXT = `
WHY THIS WORK. The owner's practice manager keeps finding items on RemitWatch's Work now list that need no work: already
worked, paid by the patient (cash included), not owed, or with the wrong next step or amount. The owner's words: "Even losing
5% on a claim is an underpayment, but you have to make sure that wasn't paid by the patient or something. You need to be
checking your work, and building software that has the necessary checks in place to ensure that it doesn't need you anymore."
On 11 Dec a judge read checked 162 sampled Work now items (the first 60 the manager sees, and 102 drawn across the kinds of
work) against every raw row of a private copy of the practice's data: 56 were wrong. A skeptic re-read each wrong one. The
rules must now give the judge's answer by themselves, so that a deployed practice gets it with no Claude watching.
YOUR SHARE is a private task file (session scratch, never the repository): each item with the judge's verdict, the right
step and amount, the evidence the judge read (no names: D+n is n days after the first date of service), the judge's note on
the rule that went wrong, and whether the skeptic agreed. The judge's rule note is a hypothesis: find the code that produced
the wrong result and confirm it before you change anything. An item marked NOT YET CHECKED or DISPUTED needs your own check;
where the skeptic's reading holds (for example a clinician paid at 100% in one state and 85% in another), build to it, or
build nothing for it and say why.`

const RULES = `
HOW TO BUILD EACH FIX (CLAUDE.md is the house's rules; these are the ones that bite here):
1. Reproduce first: a test on INVENTED data (the builders in tests/fakes.py, tests/ema_fixtures.py, tests/test_features.py,
   tests/test_remitwatch.py, and the tests next to the code you change) that gives today's wrong result and fails. Never copy a
   finding id, amount, date, payer name or code combination from the task file into the repository; invent values that make
   the same shape. Where the code runs on both hosts (detection, states, story, ema_checks do), test on the file store AND the
   compact in-memory image (tests/test_runlog.py compact_store; tests/test_cloud.py), as the existing tests near the code do.
2. Fix the rule as narrowly as the evidence allows, and think about the money in both directions: a rule that takes an item
   off the list or shrinks it can hide money that is really owed (a silent mistake, the worst kind); one that adds or grows an
   item sends people after money that is not there. For each change, name the real items the same rule also touches and add a
   test that a real one stays (for example: a remittance with a BONUS line AND claim money is still claim money). states.py is
   the one place an item's state is decided; a person's decision is never overwritten by an automatic one; nothing is closed
   by EMA's claim status alone; an automatic closure keeps its proof rows and its decision log entry (the rule and evidence).
   When the rules cannot be sure, the item says so (a "check first" step naming what to check) instead of guessing.
3. What the biller reads must change with the rule: the step (story.py), the kind of work, the amount shown in the list AND in
   the drawer (they must agree), and docs/OPERATIONS.md where it describes the rule (plain English, short sentences, no em
   dashes, no jargon). detect.DETECT_VERSION hashes the rule files itself.
4. Run the test files that cover what you changed (grep tests/ for the functions you touched), the tests next to them, and
   tests/test_docs.py when docs changed: ${TESTCMD}. Other builders share this 4-CPU machine: do not run the whole suite.
5. Break check: undo the fix (keep the test), see the new test fail for the reason found, restore the fix exactly (git diff).
6. One commit per fix (git add by name, never -A), a plain-English message saying what the biller saw and what the rule now
   does, ending with these two lines:
   Co-Authored-By: ${CO_AUTHOR}
   Claude-Session: ${SESSION_LINK}
Never: touch another worktree or the main checkout, push, rebase or amend earlier commits, edit plans/, read the private data
folders, put patient data anywhere, mark a test skipped, or catch an exception without runlog.caught(exc, step). Files named
tests/test_scratch_* are scratch: never commit them.`

const BUILD_SCHEMA = {
  type: 'object',
  properties: {
    commits: { type: 'array', items: { type: 'object', properties: { sha: { type: 'string' }, subject: { type: 'string' }, items: { type: 'array', items: { type: 'string' } } }, required: ['sha', 'subject'] } },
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
    items_checked: { type: 'string' },
    tests_run: { type: 'string' },
  },
  required: ['verdict', 'findings', 'tests_run'],
}

const taskFiles = g => g.tasks.map(t => `${S}/listfix/${t}.md`).join(', ')
const buildPrompt = (g, t, i) => `You are a builder in the worktree ${WT}/${g.wt} (branch list/${g.name}, made at ${BASE}, the merged head of the
fixes now under way). Work only there.${i > 0 ? ` Earlier builders of this group committed before you (git log --oneline ${BASE}..HEAD): read their commits first and do not undo them.` : ''}
${CONTEXT}
YOUR TASK FILE: ${S}/listfix/${t}.md. Fix every item in it.
${RULES}
Return the commits you made (sha, subject, the finding id prefixes each answers), what you did not do and why, and the tests you ran with their result.`

const reviewPrompt = (g, prior) => `You are an independent skeptic reviewing the commits in the worktree ${WT}/${g.wt} (git log --oneline ${BASE}..HEAD,
branch list/${g.name}). Do not commit anything; you may write scratch tests named tests/test_scratch_review_*.py and delete
them when done.
${CONTEXT}
The task files the builders worked from: ${taskFiles(g)}.
${prior ? `This is the SECOND review. The first review's findings were: ${JSON.stringify(prior.findings)}. Check that each high and medium one is now fixed with a test, and look again at everything committed since.` : ''}
For every commit: (a) does the rule now give the judge's answer for its items (right step, off the list, right amount), and
does the list amount agree with the drawer's; (b) the money in both directions: find the real items the changed rule also
touches and show, with an invented case, whether one is now dropped, hidden or shrunk (the worst mistake) or a false one
added; (c) the owner's rules in CLAUDE.md (a person's decision never overwritten, nothing closed by EMA's status alone, proof
rows on every closure, both hosts and store kinds, privacy: no value copied from the task files into the repository, no em
dashes in docs or pages); (d) does each new test fail without its fix (undo the fix, run it, restore exactly, git diff
clean); (e) edge cases: empty, duplicate, reversal, zero and negative amounts, year-end and leap-day dates, two payers, a
person acting. Run the test files that cover the changed code: ${TESTCMD}. Do not run the whole suite (shared machine).
Items in the task files that the builders left undone: say whether the reason holds.
Severity: high = wrong money, a real item dropped or hidden, or a privacy break; medium = a case the fix misses or gets
wrong that a practice will meet; low = wording, docs, test gaps. Give each finding a concrete failing scenario. Verdict
"fix" when any high or medium finding stands.`

const fixPrompt = (g, review) => `You are a builder in the worktree ${WT}/${g.wt} (branch list/${g.name}). Earlier builders' commits are there
(git log --oneline ${BASE}..HEAD): read them. An independent review found:
${JSON.stringify(review.findings)}
${CONTEXT}
The task files: ${taskFiles(g)}.
Answer the review: fix every high and medium finding, each with a test that fails first; fix the low ones that are quick.
Where you disagree with a finding, test it and say why in your report. New commits only.
${RULES}
Return your commits, what you did not do and why, and the tests you ran.`

const needsFix = r => r && Array.isArray(r.findings) && r.findings.some(f => f.severity === 'high' || f.severity === 'medium')

async function runGroup(g) {
  const builds = []
  for (let i = 0; i < g.tasks.length; i++) {
    builds.push(await agent(buildPrompt(g, g.tasks[i], i), { label: `build:${g.tasks[i]}`, phase: 'Build', schema: BUILD_SCHEMA }))
  }
  const r1 = await agent(reviewPrompt(g, null), { label: `review:${g.name}`, phase: 'Review', schema: REVIEW_SCHEMA })
  const out = { group: g.name, builds, r1 }
  if (!needsFix(r1)) return out
  out.fix1 = await agent(fixPrompt(g, r1), { label: `after-review:${g.name}`, phase: 'Fix after review', schema: BUILD_SCHEMA })
  out.r2 = await agent(reviewPrompt(g, r1), { label: `review2:${g.name}`, phase: 'Second review', schema: REVIEW_SCHEMA })
  if (needsFix(out.r2)) {
    out.fix2 = await agent(fixPrompt(g, out.r2), { label: `after-review2:${g.name}`, phase: 'Fix after review', schema: BUILD_SCHEMA })
  }
  return out
}

log(`groups: ${GROUPS.map(g => g.name + ' (' + g.tasks.join(', ') + ')').join('; ')}`)
const results = await parallel(GROUPS.map(g => () => runGroup(g)))
return results