export const meta = {
  name: 'money-gaps-round1b',
  description: 'Finish the short-payment, write-off and denial groups from their saved work and build the detection group, each reviewed',
  phases: [
    { title: 'Build', detail: 'builders in their prepared worktrees, test first' },
    { title: 'Review', detail: 'a skeptic per group replays the commits on the branch head' },
    { title: 'Fix after review', detail: 'the group answers its review, then one more review' },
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
const S = '/tmp/claude-0/s/301116028638/scratchpad'
const CO_AUTHOR = 'Claude Opus 5.5 <noreply@anthropic.com>'
const SESSION_LINK = 'https://claude.ai/code/session_018uFtDwrMPzNudddATuXExN'
const REPO = '/home/user/Billing-Optimizer'
const WT = `${REPO}/.claude/worktrees`
const HEAD = '0a348cbde803af6ba5895dfbc38ae27afd7ca387'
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
   every test file naming the functions you changed, tests/test_cloud.py and tests/test_runlog.py). All pass, with only the
   private-word scan skipped. The command, from your worktree: ${TESTCMD}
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

const CONT = g => `You continue the ${g.name} group of RemitWatch's money-on-the-table work, which another agent started and a
usage limit stopped. Work ONLY in the git worktree ${WT}/g-${g.name}: cd there first and run every command from there.

WHERE IT STANDS. The worktree is the development branch's head ${HEAD} plus your predecessor's commits (git log --oneline
${HEAD}..HEAD): ${g.done}. ${g.unfinished} Its scratch files are in ${g.scratch}; its transcripts are ${g.tr} (JSONL, large:
read only their ends, with a short python filter over the last assistant messages and tool calls, if you need what it checked
and planned). First check each of its commits as a reviewer would: its test fails without its code (revert only the code,
run, restore), each part's break is caught.

YOUR GROUP'S SCOPE AND ITEMS: ${NOTES}/workflows/build_groups.json, list "${g.ref}", the entry whose name is "${g.name}" (read it
in full with python3 -c "import json; ..."). Items marked built in plans/progress/money-gaps.md's commit table are done: never
redo one. YOUR ITEMS NOW: ${g.todo}
Add your tests to tests/test_audit_more_${g.name}.py (it exists).
${AUDIT}
${RULES}
WHEN DONE: run the audit test files once (step 5); then rm -rf ${PATCHES}/${g.name} && git format-patch ${HEAD}..HEAD -o ${PATCHES}/${g.name}/ ;
return the result for every item of your group (the predecessor's, checked, and yours), built or not, with every commit's hash.`

const DET = `You build the detection group of RemitWatch's money-on-the-table work. Work ONLY in the git worktree
${WT}/g-detection (the development branch's head ${HEAD}, branch g-detection): cd there first and run every command from there.
A first agent started this group on 9 Dec and was stopped by a usage limit almost at once; nothing of it was kept.

YOUR GROUP'S SCOPE AND ITEMS: ${NOTES}/workflows/build_groups.json, list "w1", the entry whose name is "detection" (read its
scope and items in full with python3 -c "import json; ..."): DN2 with AW7b, TB7, TB2, DN13, DN7, in that order (largest money
first). Read also the section "## DN2: built in part, 4e6fc6cf" of plans/progress/money-gaps.md: the audit's side of DN2 is
built; what is left is detection's (min_paid at half the expected amount in the denial closures that call later_payment).

WHAT DETECTION IS. remitwatch/detect.py (class Detector) makes the items the billers work, remitwatch/states.py decides each
item's state, remitwatch/story.py tells its story and next step. A change here changes what the billers see on both hosts:
the server (a file store) and the serverless site (a compact in-memory image: see how tests/test_cloud.py and
tests/test_runlog.py's compact_store run a cycle on each). So: build only a change that extends an existing rule and an
existing signal; a new item type needs its story, states and pages: return a precise design for such a one instead of
building it. Every test runs on both hosts. The per-run invariants (selfcheck) stay green. The audit's own rule for the same
money stays as it is (other agents work on the audit's rules now). A person's decision is never overwritten; nothing is
closed by EMA's claim status alone; every closure carries its proof rows. Another agent changes states.py's TAKEBACK branch
(_decide) at the same time: if your item needs states.py, keep the change small and away from that branch.
Your tests go in a new file tests/test_detect_more_money_gaps.py (import the builders the existing detection tests use: grep
for later_payment, TAKEBACK and CLAIM_DENIED_UNPAID in tests/).
${AUDIT}
${RULES}
WHEN DONE: rm -rf ${PATCHES}/detection && git format-patch ${HEAD}..HEAD -o ${PATCHES}/detection/ ; return the result for every
item, built or not, with every commit's hash (and, in notes, the design for any item that needs a new item type).`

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
- Is it right by the money, in both directions? Read the item's entries (plans/progress/money-gaps.md's catalog and
  readers/map_<kind>.json and reproduce_<kind>.json) and the code. Could it hide real recoverable money (a line that should
  stay counted, or an item that should stay open), or count money that is not there? Does it follow the owner's rules in
  CLAUDE.md (rules only; a person's decision never overwritten; nothing closed on EMA's claim status alone; every closure
  with its proof rows)? Think of the cases in between and write a test for any case you doubt (you commit nothing).
- Its tests: invented data only; on the file, compact and image stores (for detection: both hosts) where the code runs on
  them; they fail without the fix (revert only the commit's code change, keep its tests, run them: they must fail; restore).
- SQL on SQLite 3.40, no outer table inside a subquery's ORDER BY; no per-line lookup on an unindexed column of the compact
  store; every caught exception logged; no patient data or real identifier in code, tests or messages; no em dashes.
- Run the commits' test files and ${AUDIT_FILES} on the final head (for states.py or detect.py also the files naming the
  functions changed, tests/test_cloud.py and tests/test_runlog.py): all must pass. The command: ${TESTCMD}
Verdict per commit: accept, fix_needed (say exactly what to change and the case that shows it) or reject (say why).
${AUDIT}`

const AFTER = (name, wt, review) => `An independent reviewer read the commits of the group "${name}" and asked for changes.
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

const GROUPS = [
  { name: 'detection', what: 'the detection group: DN2 with AW7b, TB7, TB2, DN13, DN7 (' + NOTES + '/workflows/build_groups.json, list "w1", "detection")',
    extra: 'Detection changes what the billers see on both hosts: check each change on the server file store and the serverless compact image, that no item is closed without its proof rows, that a person\'s decision is never overwritten, and that the per-run invariants stay green. Cases to think of: a later payment of exactly half the expected amount; a later payment by another payer; a reversal paired with a later standing payment; a $0 line with SVC06 and no B13; a second payer\'s routine denial.',
    prompt: DET },
  { name: 'denials', ref: 'w2', what: 'the denials group: DN9 with TB12, DN10\'s audit part, DN4 (the predecessor\'s), DN5 and DN3',
    done: "DN9 with TB12 (a claim the practice voided, or a charge EMA voided or moved, is counted apart as voided_n, voided_cents and voided_charge_cents; a charge a person removed is held by that decision; the same reading leaves out a takeback of a voided claim's payment), DN10's audit part (a claim's reason never denies a line the same answer put on the patient's share) and DN4 (a denial paid on another bill of the same patient counts that money)",
    unfinished: 'Its unfinished item is left uncommitted in the worktree (git status, git diff): DN5 (billed again under another code, another date or as its two parts on the same bill, and paid), its code and eight tests written; its break checks were running when it stopped. Check it, finish it and commit it.',
    scratch: `${S}/denials`, tr: `${TR}/wf_f9ee52a7-2e8/agent-a2b519565a9b07201.jsonl and ${TR}/wf_c102b81d-c7c/agent-a91885593bb79a7d3.jsonl (a short second run)`,
    todo: "check the three commits; finish and commit DN5; then DN3. Not DN8's payer-policy part (the write-offs group built it), not the detection parts of DN6, DN7 or DN13 (the detection group), not DN12 or DN10's CO-24 with a copay (the owner's questions). TB12 adds one call at the top of _cov_takebacks: keep it the only change there, because another agent changes the rest of that rule now.",
    extra: 'Cases to think of: a void followed by a resend that was paid; EMA moving a charge to another claim; a denial paid on another bill of the same patient for another date; a code billed again under another code on the same bill; a whole claim denied again after a resend.' },
  { name: 'writeoffs', ref: 'w2', what: 'the write-offs group: AW6a with DN8\'s left part, AW6c, AW9b, AW8 (ii) (the predecessor\'s), then AW9a, AW2 and AW10\'s void',
    done: "AW6a with DN8's left part (an accepted payer-policy pattern holds its write-offs and denials: _Facts.policy_holds), AW6c (a write-off pattern names the line's first modifier), AW9b (the payer that denied dates and sizes an automatic write-off) and AW8 (ii) (a Medicaid second payer's denial counts only up to Medicaid's rate)",
    unfinished: 'Nothing is left uncommitted.',
    scratch: `${S}/wo_agent`, tr: `${TR}/wf_f9ee52a7-2e8/agent-af612d7a3f7084ace.jsonl and ${TR}/wf_c102b81d-c7c/agent-aaa33129b608553e5.jsonl (a short second run)`,
    todo: "check the four commits; then AW9a, AW2 (its commit message was drafted, its code not kept: see the transcript's end) and AW10's void with its charge kept. Not AW3, AW4 or AW8's $5 floor (the owner's questions), not AW7b (the detection group).",
    extra: 'Cases to think of: a payer-policy pattern a person accepted for one code but not its modifier; a Medicare denial written off by EMA under a supplement as primary; a Medicaid second payer paying part of the share; EMA naming another claim id for the same service; a void with the charge kept.' },
  { name: 'short_payments', ref: 'w1', what: 'the short-payments group: SP3 (the predecessor\'s), SP8 and SP6',
    done: 'SP3 (the place of service read as detection reads it; a facility line with no facility rate of its own counted apart as no_facility_rate_n and _cents)',
    unfinished: "Its unfinished item is left uncommitted in the worktree (git status, git diff): SP8 (a later procedure judged against the payer's learned multiple-procedure share; a listed line counted at what it is short of the share), its code and eleven tests written; it was running the tests in the other environments when it stopped. Check it, finish it and commit it.",
    scratch: `${S}/sp and ${S}/sp_runs`, tr: `${TR}/wf_796e87e2-e99/agent-a96bd292d7c4e946b.jsonl`,
    todo: "check SP3; finish and commit SP8; then SP6 (the audit reads a rate from 8 lines, detection's rate evidence needs 20 clean lines at a 60% share, _backed): the choice left open was whether the audit asks 20 lines as detection does, or counts a line judged by a rate from fewer lines apart (a figure the row names, never a gap). Decide by the money and the rule that the audit agrees with what detection does for the same money, and explain the choice in notes.",
    extra: 'Cases to think of: a facility line with and without a facility rate of its own; a later procedure at the payer\'s learned share vs the 0.5/0.75/0.25 band; a payer with 19 and 20 clean lines at its rate; a rate from lines of another plan in the same group.' },
]

async function runGroup(g) {
  const built = await agentC(g.prompt || CONT(g), { label: `build:${g.name}`, phase: 'Build', schema: BUILD_SCHEMA })
  if (!built) return { name: g.name, built: null }
  const commits = built.items.flatMap(i => i.commits || [])
  if (!commits.length) return { name: g.name, built, review: null }
  const review = await agentC(REVIEW(g.name, g.what, built, g.extra), { label: `review:${g.name}`, phase: 'Review', isolation: 'worktree', schema: REVIEW_SCHEMA })
  if (!review) return { name: g.name, built, review: null }
  const open = review.verdicts.filter(v => v.verdict !== 'accept')
  if (!open.length) return { name: g.name, built, review }
  log(`${g.name}: ${open.length} verdict(s) to answer: ${open.map(v => v.id + '=' + v.verdict).join(', ')}`)
  const after = await agentC(AFTER(g.name, `${WT}/g-${g.name}`, review), { label: `after-review:${g.name}`, phase: 'Fix after review', schema: BUILD_SCHEMA })
  if (!after) return { name: g.name, built, review, after: null }
  const rereview = await agentC(REREVIEW(g.name, g.what, built, review, after, g.extra), { label: `re-review:${g.name}`, phase: 'Fix after review', isolation: 'worktree', schema: REVIEW_SCHEMA })
  const still = rereview ? rereview.verdicts.filter(v => v.verdict !== 'accept') : []
  if (still.length) log(`${g.name}: still open after the second review: ${still.map(v => v.id + '=' + v.verdict).join(', ')}`)
  return { name: g.name, built, review, after, rereview }
}

phase('Build')
return await pipeline(GROUPS, g => runGroup(g))