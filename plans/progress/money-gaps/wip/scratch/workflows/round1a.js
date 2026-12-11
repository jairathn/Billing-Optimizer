export const meta = {
  name: 'money-gaps-round1a',
  description: 'Fix the review findings (takeback rule with its group, holdings, takeback state), each stream reviewed, answered and reviewed again',
  phases: [
    { title: 'Build', detail: 'fixers and builders in their prepared worktrees, test first' },
    { title: 'Review', detail: 'a skeptic per stream replays the commits on the branch head' },
    { title: 'Fix after review', detail: 'the stream answers its review, then one more review' },
  ],
}

// Every build stream may find earlier builders' work in its worktree (plans/progress/money-gaps/wip/apply.sh puts it
// there from the saved patches); their transcripts are gone. Each build agent is told so first.
const resumeNote = () => 'EARLIER BUILDERS WORKED ON THIS TASK and were stopped by usage limits on 10 Dec 2026. Their work is in ' +
  'your worktree: their commits (git log --oneline ' + HEAD + '..HEAD) and, if any, an uncommitted diff (git status, git diff), ' +
  'applied from the patches in ' + REPO + '/plans/progress/money-gaps/wip/ (read README.md there, in the main checkout: the ' +
  'latest checkpoint, what each folder holds and what is not done; the copy of plans/progress/money-gaps/wip/ ' +
  'inside your worktree is an older one, of 02:00: ignore it and its diffs, except a file your task below ' +
  'names in it). ' +
  'The task below was written at 06:44 UTC on 10 Dec, before their later commits: where it calls an item unfinished or still ' +
  'to do, trust git log and that README over it. Their transcripts and scratch folders are gone: where the task below names ' +
  'one, skip it. First check each of their commits as a ' +
  'reviewer would (right by the money in both directions, the owner\'s rules, tests on invented data on every store kind that ' +
  'fail without the change); fix what is wrong in a new commit, never rewrite theirs. Finish the item in the uncommitted diff, ' +
  'then the rest of your task. Files named tests/test_scratch_* and *.keep are scratch: never commit them.'
async function agentC(prompt, opts) {
  const label = (opts || {}).label || ''
  return agent(label.startsWith('build:') ? resumeNote() + '\n\n' + prompt : prompt, opts)
}

// FOR A NEW SESSION, edit S (your scratchpad), REPO (your checkout of the branch), WT (the folder of the worktrees
// apply.sh made: check with `ls -d $WT/g*` that it holds the thirteen folders g-*, g2-* and g3-*), and CO_AUTHOR and
// SESSION_LINK (the two attribution lines your session's instructions give for commits: Co-Authored-By and
// Claude-Session). TR names the old session's transcripts, which are gone (builders are told to skip them); HEAD stays
// 0a348cbd.
const S = '/tmp/claude-0/s/930212557688/scratchpad'
const CO_AUTHOR = 'Claude Opus 5.5 <noreply@anthropic.com>'
const SESSION_LINK = 'https://claude.ai/code/session_015emqhoDfQeAET3ePexbv2w'
const REPO = '/home/user/Billing-Optimizer'
const WT = `${REPO}/.claude/worktrees`
const HEAD = '0a348cbde803af6ba5895dfbc38ae27afd7ca387'
const MAIN = '92ec0681e6297207ffc751ef5fba700ac3395486'
const PATCHES = `${S}/patches_r1`
const NOTES = `${REPO}/plans/progress/money-gaps`
const TR = '/root/.claude/projects/-home-user-Billing-Optimizer/31013fee-83ae-59b8-b731-e5ae6f4e74c1/subagents/workflows'
const TESTCMD = "UNSET=$(env | cut -d= -f1 | grep -E '^(ANTHROPIC_BASE_URL|SRFAX_|DROPBOX_|TRIZETTO_|SMTP_|MODMED_|REMITWATCH_)' | sed 's/^/-u /' | tr '\\n' ' '); env $UNSET python3 -m pytest -q -p no:cacheprovider -o tmp_path_retention_policy=failed <files>"
const AUDIT_FILES = 'every test file that names self_audit, _cov_, short_payments, SHORT_PAY or AUDIT_VERSION (grep -l "self_audit\\|_cov_\\|short_payments\\|SHORT_PAY\\|AUDIT_VERSION" tests/*.py tests/*/*.py) and tests/test_docs.py'

const AUDIT = `
WHAT THIS IS. RemitWatch's weekly self-audit (remitwatch/selfcheck.py) counts "money on the table": every 2025+ line with money
still recoverable inside its window, by kind, and whether the lists hold it (an item in Work now or Waiting), a person decided
it, or no item holds it (a gap). It is the product's measure of "95% of the recoverable money is on the lists": a line wrongly
held hides money from the owner (a silent mistake, the worst kind); a line wrongly counted sends people after money that is
not there. Its rules are its own, never detection's code, yet each must agree with what detection (remitwatch/detect.py) and
the item states (remitwatch/states.py, what the billers see) do for the same money.
THE AUDIT'S CODE. self_audit calls _cov_all, which runs the _cov_* rules over class _Facts (temp.sc_svc, the 835 answers keyed
(bill, svc, code); facts.ema, EMA's lines keyed the same way; facts.answers, facts.paid_net, facts.patient_share,
facts.reasons, facts.policy, facts.dated...). _item_index indexes the items by service key and other keys; _line_entries and
_covered decide how a line is held; _line_held makes a line's record; _held_as names a gap's holding; _one_per_kind keeps one
line per service, kind of money and payer's turn. Kinds: taken_back_in_window (TB), denial_in_window (DN), short_payments
(SP), auto_written_off_appealable (AW). The diagnosis of every way a line lands on no list is the catalog in
plans/progress/money-gaps.md (each way's id and status), with plans/progress/money-gaps/readers/map_<kind>.json ("mechanisms")
and reproduce_<kind>.json ("results"), and plans/progress/money-gaps/scenarios/*_scenarios.py (invented worlds that assert
main's gaps; pytest does not collect them). Line numbers in that JSON are from older commits: grep.`

const RULES = `
HOW TO WORK (the project's "Working on a problem"; CLAUDE.md is the project's rules: follow them exactly):
1. Treat every item as a claim to test. Read its entries and the code. Build only a fix that is clearly right by the money
   and the owner's rules; otherwise say why in your result. Never invent an owner's decision.
2. The failing test FIRST, invented data only (ZZ00T... bills, TESTCARE HEALTH, OTHERPLAN HEALTH and the payers the existing
   tests use; never a real-looking name, a 10-digit number, a real claim id, check number or payer alias), on every store kind
   the code runs on (the "kind" fixture of tests.test_audit_money_rules runs a test on the file store, the compact store and
   its image; a fixture must be imported into your module to be used; helpers: remit, usual, denial, ema_line, add_item,
   payment, _ema_writeoff, _writeoff_gaps, gaps, audit, OTHER in tests.test_audit_money_rules and tests.test_selfcheck). Edge
   cases: zero, negative, reversal, duplicate, two payers, a year end. See it fail for the reason claimed.
3. The smallest fix, a comment that says why, the docstring updated in plain words. SQL on SQLite 3.40 (no unhex,
   octet_length, timediff, concat, concat_ws, string_agg, ORDER BY inside an aggregate, jsonb_*, IF()); never an outer table
   inside a subquery's ORDER BY. The compact store keeps only two indexes (ix_lines_claim, ix_claims_pcn): no per-line lookup
   on another column (one grouped pass, or an indexed temp table as _b6_table does). Every caught exception logged (_caught
   in selfcheck.py, runlog.caught elsewhere). Never a value read from a file in a message.
4. Break each part of the fix on purpose (copy the file first), see its own test fail, restore, check with cmp. A part whose
   break no test catches needs another test case.
5. Before each commit, the item's own test file; after your last item, once: ${AUDIT_FILES} (for states.py or detect.py also
   every test file naming the functions you changed, and tests/test_cloud.py). All pass, with only the private-word scan
   skipped. The command, from your worktree: ${TESTCMD}
6. One commit per item (or per pair sharing one change), house style (plain English, no em dashes: what the rule now does,
   and the id), ending with exactly these two lines:
   Co-Authored-By: ${CO_AUTHOR}
   Claude-Session: ${SESSION_LINK}
   Never a model's name or id anywhere else. Fix a problem in an earlier commit with a new commit, never by rewriting history.
   Scratch files go in ${S}/agents/ or in tests/test_scratch_*.py, which you delete before you finish and never commit.
NEVER: edit docs/*.md, README.md, ARCHITECTURE.md or anything under plans/ (return the sentence you propose for the docs in
doc_sentence); change AUDIT_VERSION or NEW_RULES_WORDS (set adds_lines when a fix can count a line the branch does not count
today); skip, delete or weaken a test; let anything but a rule decide a state, an outcome or a closure; push, change any other
checkout, or call the network. Other agents change other parts of the same code at the same time, in other worktrees.`

const BUILD_SCHEMA = {
  type: 'object',
  properties: {
    group: { type: 'string' },
    head_commit: { type: 'string' },
    items: { type: 'array', items: { type: 'object', properties: {
      id: { type: 'string' },
      status: { type: 'string', enum: ['built', 'partly_built', 'not_built', 'refuted'] },
      commits: { type: 'array', items: { type: 'string' } },
      tests: { type: 'array', items: { type: 'string' } },
      break_checks: { type: 'array', items: { type: 'string' } },
      adds_lines: { type: 'boolean' },
      doc_sentence: { type: 'string' },
      notes: { type: 'string' },
    }, required: ['id', 'status', 'commits', 'tests', 'break_checks', 'adds_lines', 'doc_sentence', 'notes'] } },
    test_runs: { type: 'array', items: { type: 'string' } },
    notes: { type: 'string' },
  },
  required: ['group', 'head_commit', 'items', 'test_runs', 'notes'],
}

const REVIEW_SCHEMA = {
  type: 'object',
  properties: {
    group: { type: 'string' },
    applied_on: { type: 'string' },
    verdicts: { type: 'array', items: { type: 'object', properties: {
      commit: { type: 'string' },
      id: { type: 'string' },
      verdict: { type: 'string', enum: ['accept', 'fix_needed', 'reject'] },
      reasons: { type: 'string' },
      checks_run: { type: 'string' },
    }, required: ['commit', 'id', 'verdict', 'reasons', 'checks_run'] } },
    notes: { type: 'string' },
  },
  required: ['group', 'applied_on', 'verdicts', 'notes'],
}

const FIND_SCHEMA = {
  type: 'object',
  properties: {
    area: { type: 'string' },
    findings: { type: 'array', items: { type: 'object', properties: {
      id: { type: 'string' },
      commit: { type: 'string' },
      file: { type: 'string' },
      line: { type: 'integer' },
      severity: { type: 'string', enum: ['high', 'medium', 'low'] },
      category: { type: 'string', enum: ['hides_money', 'counts_money_not_there', 'owner_rule', 'privacy', 'sql_compat', 'performance', 'test_quality', 'docs_mismatch', 'other'] },
      claim: { type: 'string' },
      failure_scenario: { type: 'string' },
      evidence: { type: 'string' },
      suggested_fix: { type: 'string' },
    }, required: ['id', 'commit', 'file', 'line', 'severity', 'category', 'claim', 'failure_scenario', 'evidence', 'suggested_fix'] } },
    checks_run: { type: 'string' },
    notes: { type: 'string' },
  },
  required: ['area', 'findings', 'checks_run', 'notes'],
}

const HOLD_GUARD = `The commits these findings are about (606fce7e, 6a84dde0, f30b6717, fc0b29cf, 17955c98) each had a purpose, pinned by their tests in tests/test_audit_holdings.py, tests/test_audit_holdings_ema.py and tests/test_audit_money_rules.py: a whole-claim item holds the lines of the services it pursues; a person's decision on an item no longer raised still holds the line the decision was about; a stale EMA-only item a person decided holds the lines it lists; a code the owner never pursues is held by that decision. Every one of those tests must still pass unchanged: narrow the holdings, never remove them. Detection's own reading is the guide: CLAIM_DENIED_UNPAID's evidence lists the services it pursues (detect.py, the unpaid list, with the owner's codes under not_pursued; archive_rules.listed_codes reads it); a new item is a new matter and never takes an earlier Sent, Paid or Let go (detect.save).`

const STATE_GUARD = `ce156973's purpose, pinned by its tests in tests/test_taken_back_states.py: a takeback is closed as paid again only on money that came back after it, never on the payment it took back. Its tests must still pass unchanged. states.py decides what the billers see on both hosts: your tests run on the file store and the compact store as tests/test_taken_back_states.py does, and on the image where that file's helpers allow; a person's decision is never overwritten (the TAKEBACK rule runs after the person-status checks in _decide). Run every test file that names the functions you change (grep), tests/test_taken_back_states.py, tests/test_cloud.py and the audit test files.`

const T1 = `You continue the takebacks group of RemitWatch's money-on-the-table work, which another agent started and a usage limit
stopped. Work ONLY in the git worktree ${WT}/g-takebacks: cd there first and run every command from there.

WHERE IT STANDS. The worktree is the development branch's head ${HEAD} plus your predecessor's two commits (git log --oneline
${HEAD}..HEAD): TB9 (a takeback paid again under another code on the claim, or on another bill of the same patient, counts
what came back) and TB14 (one service a payer filed under two codes is one takeback). Its scratch files are in ${S}/tbgroup
and its transcript is ${TR}/wf_796e87e2-e99/agent-afb202cbbb5588759.jsonl (JSONL, large: read only its end, with a short
python filter over the last assistant messages, if you need what it checked). First check both commits as a reviewer would:
each test fails without its code (revert only the code, run, restore), each part's break is caught.

YOUR SCOPE: the audit's takeback rule, selfcheck._cov_takebacks and the helpers it alone uses (the group's entry: ${NOTES}/workflows/build_groups.json, list "w1", name "takebacks").
YOUR ITEMS NOW, in this order: the independent review's findings on the takeback rule as it stands on the branch (commits
a95a0068, 6518764e, 347b67ee), written out in ${NOTES}/review/review_findings_takebacks.json (claim, failure_scenario,
evidence, suggested_fix):
- takebacks-6 FIRST (low money, but it stops the whole weekly audit): two answers on the same day where one has no filing
  indicator (CLP06) or payer name raise a TypeError in the comparison of "again" (max() over tuples holding None).
- takebacks-1 (high, hides money): a repaid takeback's worth is read from the payer group's one-unit usual amount: too small
  for a service of several units, a plan paying above its group, or a repayment itself taken back.
- takebacks-2 (medium, hides money): the takeback of a payment no 835 on file carries drops out with no trace (main counted it).
- takebacks-3 (medium, hides money): a supplement's crossover answer (status 1 with CARC 22 or 23) is read as the primary paying again.
- takebacks-5 (low): the audit settles at half the worth while the item closes at 95% of what was taken: between the two, the
  line is counted nowhere. Read states.py's TAKEBACK branch for the item's side, but do not change states.py: another agent
  fixes takebacks-4 there.
Leave takebacks-4 alone. Leave TB15 and TB10: the agent after you does them.
For each: the failing test FIRST in tests/test_audit_more_takebacks.py (it exists: add to it); if it cannot fail, or the
behaviour is right by the money and the owner's rules, do not change the code: status "refuted" and say why. One commit per
finding (or per pair that shares one change).
${AUDIT}
${RULES}
WHEN DONE: return the result for TB9 and TB14 (checked: status built, their commits) and for every finding, with every
commit's hash. Do not write patches: the agent after you does.`

const T2 = prev => `You continue the takebacks group of RemitWatch's money-on-the-table work. Work ONLY in the git worktree
${WT}/g-takebacks: cd there first and run every command from there.

WHERE IT STANDS. git log --oneline ${HEAD}..HEAD: TB9, TB14 and the fixes for the review's takeback findings that the agent
before you made. Its result: ${prev ? JSON.stringify(prev.items.map(i => ({ id: i.id, status: i.status, commits: i.commits, notes: i.notes })), null, 1) : 'none (it did not finish: check git log and git status, and finish any review finding it left first: takebacks-6, -1, -2, -3, -5 in ' + NOTES + '/review/review_findings_takebacks.json)'}

YOUR ITEMS NOW: TB15 and TB10 of the takebacks group (${NOTES}/workflows/build_groups.json, list "w1", name "takebacks";
the catalog's entries in plans/progress/money-gaps.md; readers map_taken_back_in_window.json and
reproduce_taken_back_in_window.json; scenarios takebacks_scenarios.py). TB15's tests were drafted but never applied or run:
plans/progress/money-gaps/wip/takebacks/draft_TB15_tests.py in your own worktree (it is at ${HEAD}; the branch head no longer has it). Read them, check them against the money, and use what is right. Not TB11 (the
owner's question), not TB2 or TB7 (the detection group), not voids (TB12: the denials group).
Add your tests to tests/test_audit_more_takebacks.py.
${AUDIT}
${RULES}
WHEN DONE: run the audit test files once (step 5), then: rm -rf ${PATCHES}/takebacks && git format-patch ${HEAD}..HEAD -o ${PATCHES}/takebacks/
and return the result for TB15 and TB10 (and anything you finished for the agent before you).`

const FIXER = (name, ids, file, code, guard, testfile) => `You fix problems an independent review found in commits on
RemitWatch's development branch. Work ONLY in the git worktree ${WT}/g-${name} (the branch head ${HEAD}, branch g-${name}): cd
there first and run every command from there.

THE FINDINGS: ${ids}, written out in ${file} (JSON: claim, failure_scenario, evidence, suggested_fix).
The code: ${code}.
GUARD: ${guard}
FOR EACH FINDING: treat it as a claim to test, not a fact. Write the failing test FIRST from its scenario in ${testfile} (a new
file; import helpers and the "kind" fixture from tests.test_audit_money_rules, tests.test_selfcheck, tests.test_audit_holdings
or tests.test_taken_back_states). See it fail for the reason claimed. If it cannot fail, or the behaviour is right by the money
and the owner's rules, do not change the code: status "refuted" and say why. One commit per finding (or per pair sharing one
change).
${AUDIT}
${RULES}
WHEN DONE: rm -rf ${PATCHES}/${name} && git format-patch ${HEAD}..HEAD -o ${PATCHES}/${name}/ ; return the result.`

const REVIEW = (name, what, built, extra) => `You review commits another agent made to RemitWatch (CLAUDE.md is the project's
rules). You are in a fresh git worktree of your own. FIRST run: git checkout -q --detach ${HEAD}   (the development branch's
head, where these commits will be merged). Apply them: git am -3 ${PATCHES}/${name}/*.patch ; if one does not apply,
cherry-pick -x the hashes instead (they are in the shared repository: ${built.items.flatMap(i => i.commits || []).join(', ')};
head ${built.head_commit}) and say in applied_on what you did. Never push, never change any other checkout, no network.

What the commits answer: ${what}
${extra || ''}
What the builder says it did:
${JSON.stringify(built.items, null, 1)}

Try to REFUTE each commit, as a skeptic. For each one:
- Is it right by the money, in both directions? Read the item's entries (a review finding: its JSON in ${NOTES}/review/; a
  catalog item: plans/progress/money-gaps.md and readers/map_<kind>.json and reproduce_<kind>.json) and the code. Could it
  hide real recoverable money (a line that should stay counted), or count money that is not there? Does it follow the
  owner's rules in CLAUDE.md (rules only; a person's decision never overwritten; nothing closed on EMA's claim status alone)?
  Think of the cases in between and write a test for any case you doubt (keep such tests out of the repository's history:
  you commit nothing).
- Its tests: invented data only; on the file, compact and image stores where the code runs on them; they fail without the
  fix (revert only the commit's code change, keep its tests, run them: they must fail; then restore).
- SQL on SQLite 3.40, no outer table inside a subquery's ORDER BY; no per-line lookup on an unindexed column of the compact
  store; every caught exception logged; no patient data or real identifier in code, tests or messages; no em dashes.
- Run the commits' test files and ${AUDIT_FILES} on the final head (for states.py or detect.py also the files naming the
  functions changed, and tests/test_cloud.py): all must pass. The command: ${TESTCMD}
Verdict per commit: accept, fix_needed (say exactly what to change and the case that shows it) or reject (say why).
${AUDIT}`

const AFTER = (name, wt, review) => `An independent reviewer read the commits of the stream "${name}" and asked for changes.
Work ONLY in the git worktree ${wt}: cd there first and run every command from there (git log --oneline ${HEAD}..HEAD shows
the commits).

The reviewer's verdicts:
${JSON.stringify(review.verdicts, null, 1)}
The reviewer's notes: ${review.notes}

For each verdict "fix_needed" or "reject": if the reviewer is right, mend it with a new commit (test first where it is a
behaviour; break check), or take the change out with a revert commit if it cannot be mended; if you are sure the reviewer is
wrong, show it with a test and say why. Leave accepted commits as they are.
${AUDIT}
${RULES}
WHEN DONE: run the audit test files once (step 5); rm -rf ${PATCHES}/${name} && git format-patch ${HEAD}..HEAD -o ${PATCHES}/${name}/ ;
return the result: one entry per verdict you answered (id: the item id; status built if mended, refuted if the reviewer was
wrong, not_built if you took it out), with the new commits.`

const REREVIEW = (name, what, built, review, after, extra) => `${REVIEW(name, what, built, extra)}

THIS IS A SECOND REVIEW. A first reviewer gave these verdicts:
${JSON.stringify(review.verdicts.map(v => ({ commit: v.commit, id: v.id, verdict: v.verdict, reasons: v.reasons })), null, 1)}
The builder answered (new commits are in the patches; head ${after.head_commit}):
${JSON.stringify(after.items, null, 1)}
Check each answer above all. Give a verdict for every commit in the patches (for the ones accepted before, a brief check that
they still pass).`

async function buildStream(s) {
  let built = null
  if (s.name === 'takebacks') {
    const t1 = await agentC(T1, { label: 'build:takebacks-review-findings', phase: 'Build', schema: BUILD_SCHEMA })
    const t2 = await agentC(T2(t1), { label: 'build:takebacks-TB15-TB10', phase: 'Build', schema: BUILD_SCHEMA })
    if (!t1 && !t2) return { name: s.name, built: null }
    built = { group: 'takebacks', head_commit: (t2 || t1).head_commit, items: [...(t1 ? t1.items : []), ...(t2 ? t2.items : [])],
      test_runs: [...(t1 ? t1.test_runs : []), ...(t2 ? t2.test_runs : [])], notes: [(t1 || {}).notes, (t2 || {}).notes].filter(Boolean).join(' | ') }
  } else {
    built = await agentC(s.prompt, { label: `build:${s.name}`, phase: 'Build', schema: BUILD_SCHEMA })
  }
  if (!built) return { name: s.name, built: null }
  const commits = built.items.flatMap(i => i.commits || [])
  if (!commits.length) return { name: s.name, built, review: null }
  const review = await agentC(REVIEW(s.name, s.what, built, s.extra), { label: `review:${s.name}`, phase: 'Review', isolation: 'worktree', schema: REVIEW_SCHEMA })
  if (!review) return { name: s.name, built, review: null }
  const open = review.verdicts.filter(v => v.verdict !== 'accept')
  if (!open.length) return { name: s.name, built, review }
  log(`${s.name}: ${open.length} verdict(s) to answer: ${open.map(v => v.id + '=' + v.verdict).join(', ')}`)
  const after = await agentC(AFTER(s.name, `${WT}/g-${s.name}`, review), { label: `after-review:${s.name}`, phase: 'Fix after review', schema: BUILD_SCHEMA })
  if (!after) return { name: s.name, built, review, after: null }
  const rereview = await agentC(REREVIEW(s.name, s.what, built, review, after, s.extra), { label: `re-review:${s.name}`, phase: 'Fix after review', isolation: 'worktree', schema: REVIEW_SCHEMA })
  const still = rereview ? rereview.verdicts.filter(v => v.verdict !== 'accept') : []
  if (still.length) log(`${s.name}: still open after the second review: ${still.map(v => v.id + '=' + v.verdict).join(', ')}`)
  return { name: s.name, built, review, after, rereview }
}

const FIND_CTX = `
You review code for RemitWatch as an independent, skeptical reader. You are in your own fresh git worktree. FIRST run:
  git checkout -q --detach ${HEAD}
The commits under review are on the development branch, between main ${MAIN} and ${HEAD}. Never push, never change any
other checkout, never call the network. Do NOT read plans/progress/money-gaps.md, plans/progress/money-gaps/ or the newest
blocks of plans/HANDOFF.md: they are the authors' own notes, and this review must not be anchored on them. Read the code, the
diffs (git show <commit>), the tests and the docs.

WHAT THE CODE IS. remitwatch/selfcheck.py's weekly self-audit (self_audit, _cov_all, the _cov_* rules over class _Facts)
counts "money on the table": every 2025+ line with money still recoverable inside its payer's window, by kind (taken back,
denied, short paid, written off by EMA, never answered, never posted...), and whether the practice's lists hold it (an item
in Work now or Waiting, found by _item_index, _line_entries, _covered, _held_as, _line_held), a person decided it, or no item
holds it: a gap. It is the product's own measure of "95% of the recoverable money is on the lists", so it must be right in
both directions: a line wrongly taken out of the gap hides real money from the owner (a silent mistake, the worst kind); a
line wrongly counted sends people after money that is not there. Its rules are meant to be its own reading of the 835s and
EMA's reports, never a copy of detection's code, yet each must agree with what detection (remitwatch/detect.py) and the item
states (remitwatch/states.py) do for the same money.

THE RULES that matter most here (CLAUDE.md has them all): every dollar is accounted for; rules, not a model; a person's
decision is never overwritten by an automatic one; nothing is closed by EMA's claim status alone; patient data never in code,
tests, logs or messages; every caught exception logged (_caught in selfcheck.py); SQL runs on SQLite 3.40 and never names an
outer table inside a subquery's ORDER BY; the serverless compact store keeps only two indexes (ix_lines_claim,
ix_claims_pcn), so a per-line lookup on any other column is a full scan; tests use invented data and run on each store kind
the code runs on (the "kind" fixture: file, compact, image). The test command (run from your worktree): ${TESTCMD}`

const AREAS = [
  { name: 'denials_writeoffs', commits: ['7dbe2a51', '37795dc0', 'b0a0812e', '4e6fc6cf', 'e731bc59'],
    focus: "Denials and EMA's automatic write-offs: G2211 and the post-op visit read as detection reads them, a copy of a service the payer already allowed is no denial, a denial a later answer settled between payment and the patient's share is no money (80% of the usual amount), EMA's write-offs reading their reasons (routine CO-42 and B6), the patient's share and a reversed charge. Ask: can a real, appealable denial or write-off be read as routine, settled or reversed when it is not? Is each threshold (80%, routine codes) the same one detection uses for the same money?" },
  { name: 'short_payments', commits: ['03b9ee4b', '6088df3a'],
    focus: "Short payments: the allowed amount read beside the patient's share (AMT*B6 that repeats the payment), the rate capped at the charge, split pieces judged together, a shortfall made up since or shown paid in full by EMA left out, then each line read in its own plan and line of business (rate base, employer group, product type, contract class, the office state from the latest 837, a plan rate from 3 lines at a 2-in-3 share, the lower of the base and plan rates). Ask: can a plan rate from few lines hide a real underpayment? Can the made-up-since check credit money from another service? Are AUDIT_VERSION \"4\" and NEW_RULES_WORDS[\"4\"] true to what can now count a line main did not? Performance on a large store (300k lines) and on the compact store." },
]

async function reviewUnread() {
  const found = await parallel(AREAS.map(a => () => agentC(`${FIND_CTX}
YOUR AREA: ${a.name}. Commits: ${a.commits.join(', ')} (read each with git show, then the code as it stands at ${HEAD}).
${a.focus}
For each commit: is it right by the money, both directions? Does it follow the owner's rules? Do its tests use invented data,
run on every store kind the code runs on, and fail without the change (try it: revert only the code of the commit in your
worktree, keep its tests, run them, then restore with git checkout)? SQL on SQLite 3.40? Any per-line lookup on an unindexed
column of the compact store? Every caught exception logged? Do the docs the commit changed (docs/OPERATIONS.md,
docs/TROUBLESHOOTING.md) say what the code does?
Report only real problems you can show with a concrete failure scenario (inputs, state, wrong figure), each proven by an
invented-data test you ran (put its path and output in evidence; keep tests under ${S}/review_r1/<id>/, never in the repository).
Rank by money and risk. An empty list is a fine answer if the area is right. Give each finding an id "${a.name}-1", "${a.name}-2"...`,
    { label: `find:${a.name}`, phase: 'Find', isolation: 'worktree', schema: FIND_SCHEMA })))
  const results = found.filter(Boolean)
  const critic = await agentC(`${FIND_CTX}
Two earlier finders of this review (areas holdings and takebacks) left their findings in ${NOTES}/review/review_findings_holdings.json
and review_findings_takebacks.json (you may read those two files; fixes for them are being made now). Two more areas were
just reviewed:
${JSON.stringify(results.map(r => ({ area: r.area, findings: r.findings.map(f => ({ id: f.id, commit: f.commit, severity: f.severity, claim: f.claim })) })), null, 1)}
You are the completeness critic of the review of the commits between ${MAIN} and ${HEAD}. What did the review NOT check that
could still be wrong in these commits? For example: interactions between commits (a line held by one rule and counted by
another; one line in two kinds), _one_per_kind and the payer's turn, the audit's totals reconciling across kinds,
AUDIT_VERSION and NEW_RULES_WORDS, the docs against the code, both store kinds and the image, SQLite 3.40, run time on a
large store. Check the most likely gaps yourself (read the code, run what you need; tests under ${S}/review_r1/critic/), and
report each real problem as a finding with a concrete failure scenario; ids "critic-1"...`,
    { label: 'critic', phase: 'Find', isolation: 'worktree', schema: FIND_SCHEMA })
  return { name: 'unread_review', findings: results, critic }
}

const STREAMS = [
  { name: 'takebacks', what: 'TB9, TB14 (catalog items), the review findings takebacks-1, -2, -3, -5 and -6 (' + NOTES + '/review/review_findings_takebacks.json), then TB15 and TB10 (catalog items)',
    extra: 'Leave takebacks-4 (states.py) out: another agent fixes it. Cases to think of: a takeback paid again by another payer, on another date, before the takeback; a repayment itself taken back; a multi-unit service; a supplement crossover answer (CARC 22 or 23); two answers on the same day with a missing CLP06 or payer name; EMA-only lines keyed link:<n>.' },
  { name: 'holdings', what: 'the review findings holdings-1, -2 and -3 (' + NOTES + '/review/review_findings_holdings.json)', extra: 'The guard they had to keep: ' + HOLD_GUARD + ' Cases to think of: a whole-claim item whose evidence lists no service; two whole-claim items on one bill; a decision made on the same day as the later answer; a stale item beside a current item of another kind; EMA-only lines keyed link:<n>.',
    prompt: FIXER('holdings', 'holdings-1, holdings-2 and holdings-3', `${NOTES}/review/review_findings_holdings.json`,
      'selfcheck.py: _item_index (both passes, the G2211 pass, _rate_index), WHOLE_CLAIM_HELD, _key_entries, _line_entries, _line_held, _hold_owner_codes, _decided, and the rules that read them (_cov_takebacks, _cov_auto_writeoffs, _cov_denials, _second_denials, _cov_unanswered); other agents change the takeback, denial, write-off and short-payment rules themselves at the same time, so keep your change to the holding functions where you can',
      HOLD_GUARD, 'tests/test_audit_review_holdings.py') },
  { name: 'states', what: 'the review finding takebacks-4 (' + NOTES + '/review/review_findings_takebacks.json): EMA\'s late posting of the 835\'s own takeback is subtracted again, so a takeback the payer repaid stays in Work now', extra: 'The guard it had to keep: ' + STATE_GUARD + ' Cases to think of: the 835\'s late posting in EMA on another day than the repayment; two takebacks of one payment; a repayment smaller than the takeback; a person\'s status on the item.',
    prompt: FIXER('states', "takebacks-4 only (the other takeback findings are another agent's)", `${NOTES}/review/review_findings_takebacks.json`,
      'remitwatch/states.py: the TAKEBACK branch of _decide and its EMA gathering (the postings with in_835 and trace_key), changed by commit ce156973 ("A takeback is closed as paid again only on what came back after it"); states.py decides what the billers see on both hosts',
      STATE_GUARD, 'tests/test_taken_back_late_posting.py') },
]

phase('Build')
// the unread areas were read on 10 Dec (plans/progress/money-gaps/review/): verify_unread.js verifies them
const out = await pipeline(STREAMS, s => buildStream(s))
return out