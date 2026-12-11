export const meta = {
  name: 'money-gaps-round3b',
  description: 'Build the second payer and open balance fixes (audit in two parts, detection with states), each reviewed, answered and reviewed again',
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
const S = '/tmp/claude-0/s/930212557688/scratchpad'
const CO_AUTHOR = 'Claude Opus 5.5 <noreply@anthropic.com>'
const SESSION_LINK = 'https://claude.ai/code/session_015emqhoDfQeAET3ePexbv2w'
const REPO = '/home/user/Billing-Optimizer'
const WT = `${REPO}/.claude/worktrees`
const HEAD = '0a348cbde803af6ba5895dfbc38ae27afd7ca387'
const PATCHES = `${S}/patches_r3`
const TESTCMD = "UNSET=$(env | cut -d= -f1 | grep -E '^(ANTHROPIC_BASE_URL|SRFAX_|DROPBOX_|TRIZETTO_|SMTP_|MODMED_|REMITWATCH_)' | sed 's/^/-u /' | tr '\\n' ' '); env $UNSET python3 -m pytest -q -p no:cacheprovider -o tmp_path_retention_policy=failed <files>"
const AUDIT_FILES = 'every test file that names self_audit, _cov_, short_payments, SHORT_PAY or AUDIT_VERSION (grep -l "self_audit\\|_cov_\\|short_payments\\|SHORT_PAY\\|AUDIT_VERSION" tests/*.py tests/*/*.py) and tests/test_docs.py'
const DET_FILES = 'every test file that names a function you changed in detect.py, ema_checks.py, states.py or codes.py (grep; for run_secondary_not_billed also grep SECONDARY_NOT_BILLED and secondary_not_billed in tests/), tests/test_cloud.py and tests/test_runlog.py'


const LISTNOTE = `ALSO IN FLIGHT: the list fixes of 11 Dec (the judge read of 162 Work now items) are on branches made at f6f2d07, a
later head that holds this worktree's base. Three commits on branch list/patient change the second payer's rule too: 14b8cb8 (a
second payer that paid $0 on every earlier bill is a patient balance at its follow-up), d382853 (a claim to a Medicaid plan
after the first payer is worth its rate less that payment) and d0bae29 (a second payer is not "never billed" before the
practice usually bills it); list/states' f7001ac and 82ba214 size a Medicaid member's missing referral and a Medicaid plan's
denial. Read them (git show <hash>, from your worktree) before you change run_secondary_not_billed, its sizing or the states'
second-payer rules. Do not copy them into your branch; keep your change compatible with theirs (the same money read the same
way), so the merge keeps both, and say in your notes where the two touch.`

const AUDIT = `
WHAT THIS IS. RemitWatch's weekly self-audit (remitwatch/selfcheck.py) counts "money on the table": every 2025+ line with money
still recoverable inside its window, by kind, and whether the lists hold it (an item in Work now or Waiting), a person decided
it, or no item holds it (a gap). It is the product's measure of "95% of the recoverable money is on the lists": a line wrongly
held hides money from the owner (a silent mistake, the worst kind); a line wrongly counted sends people after money that is
not there. Its rules are its own, never detection's code, yet each must agree with what detection (remitwatch/detect.py) and
the item states (remitwatch/states.py, what the billers see) do for the same money: where both sides need one test (the
Medicaid test, the self-pay pattern, the same-payer test), share one helper rather than copy it.
THE AUDIT'S CODE. self_audit calls _cov_all, which runs the _cov_* rules over class _Facts (temp.sc_svc, temp.sc_pr, the 835
answers keyed (bill, svc, code); facts.ema, EMA's lines keyed the same way...). _item_index indexes the items; _line_entries,
_covered, _held_as and LISTED_LINES_SIGNALS decide how a line is held. This round's kinds: secondary_not_billed (SB) and
open_balance_in_window (OB): _cov_secondary, _second_end; detection's rule is Detector.run_secondary_not_billed with
_ema_lines_for, _snb_ema_line_of, _snb_second_postings, and the states' paid_proof. The diagnosis of every way a line lands on
no list is the catalog in plans/progress/money-gaps.md (section "A second payer never billed and an open balance": each way's
id and status), with plans/progress/money-gaps/readers/map_second_payer.json ("mechanisms") and reproduce_second_payer.json
("results": per id, observed, refuted_or_caveat, fix, fix_risk, test_name; and "other_findings", numbered 1 to 13: NEW1 and
the rest), and plans/progress/money-gaps/scenarios/second_payer_scenarios.py. The reproductions' tests are that scenario
file itself (they assert the gap at an older head; read them; to run one, copy it under tests/ as test_scratch_gapdiag_*.py,
never committed; copy what you need into your own test file and turn each into a test of the fixed behaviour). Line numbers in that
JSON are from older commits: grep. Other agents change other parts of selfcheck.py, detect.py, ema_checks.py and states.py at
the same time (takebacks, denials with DN7, short payments, write-offs, never answered, never posted): keep your changes inside
this kind's functions and small new helpers.`

const RULES = `
HOW TO WORK (the project's "Working on a problem"; CLAUDE.md is the project's rules: follow them exactly):
1. Treat every item as a claim to test. Read its entries and the code. Build only a fix that is clearly right by the money
   and the owner's rules; otherwise say why in your result. Never invent an owner's decision (SB4's 209 question, SB8 and
   OB5's G2211 question, a true second policy with the same company (SB7, SB18) are the owner's or a sample's questions).
2. The failing test FIRST, invented data only (ZZ00T... bills, TESTCARE HEALTH, OTHERPLAN HEALTH and the payers the existing
   tests use; never a real-looking name, a 10-digit number, a real claim id, check number or payer alias), on every store kind
   the code runs on (the "kind" fixture of tests.test_audit_money_rules runs a test on the file store, the compact store and
   its image; a fixture must be imported into your module to be used; helpers: remit, usual, denial, ema_line, add_item,
   payment, gaps, audit, OTHER in tests.test_audit_money_rules and tests.test_selfcheck; for detection, the builders the
   existing secondary-not-billed tests use). Edge cases: zero, negative, reversal, duplicate, two payers, a year end. See it
   fail for the reason claimed.
3. The smallest fix, a comment that says why, the docstring updated in plain words. SQL on SQLite 3.40 (no unhex,
   octet_length, timediff, concat, concat_ws, string_agg, ORDER BY inside an aggregate, jsonb_*, IF()); never an outer table
   inside a subquery's ORDER BY. The compact store keeps only two indexes (ix_lines_claim, ix_claims_pcn): no per-line lookup
   on another column (one grouped pass, or an indexed temp table as _b6_table does). Every caught exception logged (_caught
   in selfcheck.py, runlog.caught elsewhere). Never a value read from a file in a message. No import cycle (move a shared
   pattern to codes.py if both sides need it).
4. Break each part of the fix on purpose (copy the file first), see its own test fail, restore, check with cmp. A part whose
   break no test catches needs another test case.
5. Before each commit, the item's own test file; after your last item, once: ${AUDIT_FILES} (for detect.py, ema_checks.py,
   states.py or codes.py also ${DET_FILES}). All pass, with only the private-word scan skipped. The command, from your
   worktree: ${TESTCMD}
6. One commit per item (or per pair sharing one change), house style (plain English, no em dashes: what the rule now does,
   and the id), ending with exactly these two lines:
   Co-Authored-By: ${CO_AUTHOR}
   Claude-Session: ${SESSION_LINK}
   Never a model's name or id anywhere else. Fix a problem in an earlier commit with a new commit, never by rewriting history.
   Scratch files go in ${S}/agents/ or in tests/test_scratch_*.py, which you delete before you finish and never commit.
NEVER: edit docs/*.md, README.md, ARCHITECTURE.md or anything under plans/ (return the sentence you propose for the docs in
doc_sentence); change AUDIT_VERSION or NEW_RULES_WORDS (set adds_lines when a fix can count a line the branch does not count
today); skip, delete or weaken a test; let anything but a rule decide a state, an outcome or a closure; push, change any other
checkout, or call the network.`

const DETECTION = `
WHAT DETECTION IS. remitwatch/detect.py (class Detector) makes the items the billers work; remitwatch/states.py decides each
item's state; remitwatch/story.py tells its story and next step. A change here changes what the billers see on both hosts:
the server (a file store) and the serverless site (a compact in-memory image: see how tests/test_cloud.py and
tests/test_runlog.py's compact_store run a cycle on each). So: build only a change that extends an existing rule and an
existing signal; a new item type needs its story, states and pages: return a precise design for such a one instead of
building it. Every test runs on both hosts where the code runs on both. The per-run invariants (selfcheck) stay green. A
person's decision is never overwritten; nothing is closed by EMA's claim status alone; every closure carries its proof rows.
What a rule skips is never silent: run_secondary_not_billed's docstring promises every line left out is counted in meta
ema:wiring, with its cents. Other agents change detect.py's denial and takeback closures (DN7 included) and states.py's
TAKEBACK branch at the same time: stay away from them.`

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

const BUILD = g => `You build the "${g.name}" part of RemitWatch's money-on-the-table work. Work ONLY in the git worktree
${WT}/${g.wt} (based on the development branch's head ${HEAD}, branch ${g.wt}): cd there first and run every command from
there. ${g.before || ''}

YOUR ITEMS, in this order: ${g.items}
${g.scope}
Your tests go in ${g.testfile}.
${LISTNOTE}
${g.detection ? DETECTION : ''}
${AUDIT}
${RULES}
WHEN DONE: run the test files of step 5 once; then rm -rf ${PATCHES}/${g.wt} && git format-patch ${HEAD}..HEAD -o ${PATCHES}/${g.wt}/ ;
return the result for every item, built or not, with every commit's hash (and, in notes, the design for any item that needs a
new item type, and what you left for the owner).`

const REVIEW = (g, built) => `You review commits another agent made to RemitWatch (CLAUDE.md is the project's rules). You are in
a fresh git worktree of your own. FIRST run: git checkout -q --detach ${HEAD}   (the development branch's head, where these
commits will be merged). Apply them: git am -3 ${PATCHES}/${g.wt}/*.patch ; if one does not apply, cherry-pick -x the hashes
instead (head ${built.head_commit} in the shared repository; git log ${HEAD}..${built.head_commit}) and say in applied_on what
you did. Never push, never change any other checkout, no network.

What the commits you judge answer: the "${g.name}" part: ${g.items}
${g.before ? 'The patches also hold an earlier part\'s commits, reviewed already: judge only the commits listed below, and check that the earlier ones still pass.' : ''}
${g.extra}
What the builder says it did:
${JSON.stringify(built.items, null, 1)}

Try to REFUTE each commit, as a skeptic. For each one:
- Is it right by the money, in both directions? Read the item's entries (plans/progress/money-gaps.md's catalog and
  readers/map_second_payer.json and reproduce_second_payer.json) and the code. Could it hide real recoverable money (a line
  that should stay counted, or an item that should stay open), or count money that is not there? Does it follow the owner's
  rules in CLAUDE.md (rules only; a person's decision never overwritten; nothing closed on EMA's claim status alone; every
  closure with its proof rows; what a rule skips is counted, never silent)? Think of the cases in between and write a test
  for any case you doubt (you commit nothing).
- Its tests: invented data only; on the file, compact and image stores (for detection: both hosts) where the code runs on
  them; they fail without the fix (revert only the commit's code change, keep its tests, run them: they must fail; restore).
- SQL on SQLite 3.40, no outer table inside a subquery's ORDER BY; no per-line lookup on an unindexed column of the compact
  store; every caught exception logged; no patient data or real identifier in code, tests or messages; no em dashes.
- Run the commits' test files and ${AUDIT_FILES} on the final head (for detect.py, ema_checks.py, states.py or codes.py also
  ${DET_FILES}): all must pass. The command: ${TESTCMD}
Verdict per commit: accept, fix_needed (say exactly what to change and the case that shows it) or reject (say why).
${g.detection ? DETECTION : ''}
${AUDIT}`

const AFTER = (g, review) => `An independent reviewer read the commits of the "${g.name}" part and asked for changes.
Work ONLY in the git worktree ${WT}/${g.wt}: cd there first and run every command from there (git log --oneline
${HEAD}..HEAD shows the commits).

The reviewer's verdicts:
${JSON.stringify(review.verdicts, null, 1)}
The reviewer's notes: ${review.notes}

For each verdict "fix_needed" or "reject": if the reviewer is right, mend it with a new commit (test first where it is a
behaviour; break check), or take the change out with a revert commit if it cannot be mended; if you are sure the reviewer is
wrong, show it with a test and say why. Leave accepted commits as they are.
${g.detection ? DETECTION : ''}
${AUDIT}
${RULES}
WHEN DONE: run the test files of step 5 once; rm -rf ${PATCHES}/${g.wt} && git format-patch ${HEAD}..HEAD -o ${PATCHES}/${g.wt}/ ;
return the result: one entry per verdict you answered (id: the item id; status built if mended, refuted if the reviewer was
wrong, not_built if you took it out), with the new commits.`

const REREVIEW = (g, built, review, after) => `${REVIEW(g, built)}

THIS IS A SECOND REVIEW. A first reviewer gave these verdicts:
${JSON.stringify(review.verdicts.map(v => ({ commit: v.commit, id: v.id, verdict: v.verdict, reasons: v.reasons })), null, 1)}
The builder answered (new commits are in the patches; head ${after.head_commit}):
${JSON.stringify(after.items, null, 1)}
Check each answer above all. Give a verdict for every commit of this part (for the ones accepted before, a brief check that
they still pass).`

const AUDIT_A = { name: 'second_audit_a', wt: 'g3-second_audit', testfile: 'a new file tests/test_audit_second_payer_more.py',
  items: 'SB14, SB6, SB15, SB16 with the shared Medicaid test (other finding 4 and 12), SB7 with other finding 3, SB1 with OB1, SB17 with OB7',
  scope: `The audit's sizing and skip tests in _cov_secondary, _second_end and _Facts (temp.sc_pr), made to agree with detection as
reproduce_second_payer.json's "fix" says for each. SB14: the share is PR 1, 2, 3 and 187 net, as detect.SNB_SHARE, and a share of
$1 or less is skipped. SB6: the patient's own payment (ema_lines.pat_paid_joined) reduces the share, as detection's owed does.
SB15: the self-pay pattern shared with detection (one pattern; move it to codes.py to avoid an import cycle). SB16: one Medicaid
test both sides call (the owner's and learned aliases through payer_group_of, so Passport and the like are Medicaid to both
sides); what that test means for 209 money stays SB4, the owner's question. SB7: the same-payer test is ec._same_payer, in each
own-group test of _cov_secondary (other finding 3: exact group names read Medicare's own payment as another payer's). SB1 and
OB1: _second_end applies stakes.second_limit as detection does. SB17 and OB7: a line is crossed when any status 19 is on the key
or the claim names a crossover carrier; the 45-day wait counts from the newest own-group first-payer 835 payment.`,
  extra: 'Cases to think of: a share netted by PR-187; the patient paid the whole share; a self-pay second payer; a Medicaid plan by an alias; Medicare under two group names; a second payer that is the first payer\'s own company; a crossover with no carrier named; a crossover past its 45 days.' }

const AUDIT_B = { name: 'second_audit_b', wt: 'g3-second_audit', testfile: 'tests/test_audit_second_payer_more.py (it exists after part A)',
  before: 'An earlier part (second_audit_a) committed its work in this worktree and was reviewed: git log --oneline ' + HEAD + '..HEAD shows it. Build on top of it; do not change its commits\' behaviour without a test that shows why.',
  items: 'SB5 with OB3, SB11 with OB4 and SB20, other finding 2 (any item on the service holds a next payer\'s line), SB19 (after detection\'s NEW1: see below), SB8, other finding 5 (EMA wrote the share off), SB2 with OB2, SB21',
  scope: `How the audit holds and counts the second payer's lines, as reproduce_second_payer.json's "fix" says for each. SB5 and OB3:
the second payer's posting of the whole claim's share on another line of the same EMA claim answers the line. SB11, OB4 and
SB20: the person's other EMA lines (ema_lines.person) for the same date and code, paid by another group on or after the first
payment, answer the line. Other finding 2: a next payer's line is held only by an item that asks someone to bill or chase that
next payer (never by a first payer's item on the service, such as a downcode; a person's dismissal of a first payer's item is
not a decision about the next payer). SB19: LISTED_LINES_SIGNALS gains NOT_SENT, REJECTED_PRE_PAYER and NO_ANSWER for the next
payer's claim items only; the detection group fixes NEW1 (the states' paid_proof closing a next payer's claim item done on the
first payer's earlier payment) in parallel: hold a line by such an item only while it is open, so a wrong closure never hides
the line. SB8: until the owner answers on G2211, the audit holds a G2211 line by a listed SECONDARY_NOT_BILLED item on an E/M
code of the same bill and date. Other finding 5: a share EMA wrote off with no 209 (balance $0) that detection lists is counted
by the audit too. SB2 and OB2: another group's later answer at any status (1, 4, 19, 22, 23) is an answer; other finding 8 warns
that no other kind then counts a second payer's $0 denial: count those lines apart (a named figure with its dollars, as the
audit does for voided lines), never drop them silently. SB21: while meta ema:wiring's newest errors name secondary_not_billed,
or its run predates the newest EMA report or 835 ingest, the two kinds are counted blind (their cents named), not as gaps.`,
  extra: 'Cases to think of: the second payer paid the whole claim on its first line; another bill for the same date and code; a first payer\'s downcode on the service; a person dismissed a first payer\'s item; a next payer\'s Rejected claim item closed done wrongly; a G2211 beside an E/M with an item; EMA wrote the share off; a $0 answer with status 19 and with status 1 from another group; a failed step.' }

const DETECT = { name: 'second_detect', wt: 'g3-second_detect', detection: true, testfile: 'a new file tests/test_detect_second_payer_more.py',
  items: 'NEW1 (other finding 1), SB10, SB12 with OB4\'s detection part, SB9 with OB6, SB13, SB3, other finding 7 (counted drops), SB18 (its clear part)',
  scope: `Detection (detect.py run_secondary_not_billed and its helpers) and the states (states.paid_proof), as
reproduce_second_payer.json's "fix" and "other_findings" say. NEW1 first (a wrong closure, the worst kind): for a claim item of
the next payer (CLAIM_SIGNALS), paid_proof keeps only payments by the item's own payer group, and an item with no date of its own
is dated from EMA's A/R status date; the existing NO_ANSWER paid_later_835 tests stay green. SB10: for this rule only, drop
product lines (flags & 1), not every flagged line. SB12 and OB4: the 'elsewhere' join on ema_lines.person, skipped when person is
null. SB9 and OB6: when the 835's bill has no conflict-free map row, find EMA's line by the posting vote (the line where EMA
posted this 835's own payment), or by person, date and code for a crossed line with no carrier. SB13: key candidates and the EMA
join by the billed code (COALESCE(original_procedure_code, procedure_code)). SB3: an EMA-only branch for lines where EMA posted
the first payer's payment, a second payer is on file and no 835 answers the key (its fix_risk's guards tested). Other finding 7:
every line the rule leaves out is counted in meta ema:wiring with its cents, by reason (no EMA line, self pay, same payer, owed
$1 or less, PR-187, G2211 and 99024, the crossover's 45-day wait). SB18: other_paid for another payer id's standing payment only
when it is not the same payer group; the true second policy with the same company is a sample question: leave it as it is and
say so. Not the audit's rules (another agent changes _cov_secondary now).`,
  extra: 'Detection changes what the billers see on both hosts: check each change on the server file store and the serverless compact image, that no item is closed without its proof rows, that a person\'s decision is never overwritten, and that the per-run invariants stay green. Cases to think of: a next payer\'s Rejected claim item and the first payer\'s earlier payment; product rows and Patient rows on a claim; two patients of the same keyed name; a map conflict; a recoded code; a first payer\'s payment only in EMA; a payer id change inside one group.' }

async function runPart(g) {
  const built = await agentC(BUILD(g), { label: `build:${g.name}`, phase: 'Build', schema: BUILD_SCHEMA })
  if (!built) return { name: g.name, built: null }
  const commits = built.items.flatMap(i => i.commits || [])
  if (!commits.length) return { name: g.name, built, review: null }
  const review = await agentC(REVIEW(g, built), { label: `review:${g.name}`, phase: 'Review', isolation: 'worktree', schema: REVIEW_SCHEMA })
  if (!review) return { name: g.name, built, review: null }
  const open = review.verdicts.filter(v => v.verdict !== 'accept')
  if (!open.length) return { name: g.name, built, review }
  log(`${g.name}: ${open.length} verdict(s) to answer: ${open.map(v => v.id + '=' + v.verdict).join(', ')}`)
  const after = await agentC(AFTER(g, review), { label: `after-review:${g.name}`, phase: 'Fix after review', schema: BUILD_SCHEMA })
  if (!after) return { name: g.name, built, review, after: null }
  const rereview = await agentC(REREVIEW(g, built, review, after), { label: `re-review:${g.name}`, phase: 'Fix after review', isolation: 'worktree', schema: REVIEW_SCHEMA })
  const still = rereview ? rereview.verdicts.filter(v => v.verdict !== 'accept') : []
  if (still.length) log(`${g.name}: still open after the second review: ${still.map(v => v.id + '=' + v.verdict).join(', ')}`)
  return { name: g.name, built, review, after, rereview }
}

phase('Build')
const out = await parallel([
  async () => { const a = await runPart(AUDIT_A); const b = await runPart(AUDIT_B); return [a, b] },
  async () => [await runPart(DETECT)],
])
return out.filter(Boolean).flat()
