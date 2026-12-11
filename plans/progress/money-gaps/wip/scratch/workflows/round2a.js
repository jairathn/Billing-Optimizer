export const meta = {
  name: 'money-gaps-round2-audit',
  description: 'Build the never-answered and never-posted audit fixes (round 2, audit groups only), each reviewed, answered and reviewed again',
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
const PATCHES = `${S}/patches_r2`
const NOTES = `${REPO}/plans/progress/money-gaps`
const TESTCMD = "UNSET=$(env | cut -d= -f1 | grep -E '^(ANTHROPIC_BASE_URL|SRFAX_|DROPBOX_|TRIZETTO_|SMTP_|MODMED_|REMITWATCH_)' | sed 's/^/-u /' | tr '\\n' ' '); env $UNSET python3 -m pytest -q -p no:cacheprovider -o tmp_path_retention_policy=failed <files>"
const AUDIT_FILES = 'every test file that names self_audit, _cov_, short_payments, SHORT_PAY or AUDIT_VERSION (grep -l "self_audit\\|_cov_\\|short_payments\\|SHORT_PAY\\|AUDIT_VERSION" tests/*.py tests/*/*.py) and tests/test_docs.py'
const DET_FILES = 'every test file that names a function you changed in ema_checks.py, detect.py or states.py (grep), and tests/test_ema_checks*.py, tests/test_cloud.py, tests/test_runlog.py'

const AUDIT = `
WHAT THIS IS. RemitWatch's weekly self-audit (remitwatch/selfcheck.py) counts "money on the table": every 2025+ line with money
still recoverable inside its window, by kind, and whether the lists hold it (an item in Work now or Waiting), a person decided
it, or no item holds it (a gap). It is the product's measure of "95% of the recoverable money is on the lists": a line wrongly
held hides money from the owner (a silent mistake, the worst kind); a line wrongly counted sends people after money that is
not there. Its rules are its own, never detection's code, yet each must agree with what detection (remitwatch/detect.py,
remitwatch/ema_checks.py) and the item states (remitwatch/states.py, what the billers see) do for the same money.
THE AUDIT'S CODE. self_audit calls _cov_all, which runs the _cov_* rules over class _Facts (temp.sc_svc, the 835 answers keyed
(bill, svc, code); facts.ema, EMA's lines keyed the same way; facts.answers, facts.paid_net, facts.dated...). _item_index
indexes the items by service key and other keys; _line_entries and _covered decide how a line is held; _line_held makes a
line's record; _held_as names a gap's holding; _one_per_kind keeps one line per service, kind of money and payer's turn.
This round's kinds: unanswered_in_filing_limit (NA; _cov_unanswered; detection's G8 is ema_checks.unanswered_claims, P2 and
the 837 path in detect.py) and era_payment_not_posted (NP; _cov_unposted, _whole_checks, _by_whole_check, _bill_postings,
_plb_by_bill; detection's C4 is ema_checks.unposted_remits with K8 _claims_unposted). The diagnosis of every way a line lands
on no list is the catalog in plans/progress/money-gaps.md (sections "Never answered" and "Never posted": each way's id and
status), with plans/progress/money-gaps/readers/map_<kind>.json ("mechanisms") and reproduce_<kind>.json ("results": per id,
observed, refuted_or_caveat, fix, fix_risk, test_name), and plans/progress/money-gaps/scenarios/<unanswered|unposted>_scenarios.py
(invented worlds that assert main's gaps; pytest does not collect them). The reproductions' failing tests are those
two scenario files themselves (they assert the gap; read them; to run one, copy it under tests/ as test_scratch_gapdiag_*.py,
never committed; copy what you need into your own test file and turn each into a test of the fixed behaviour). Line numbers in that JSON are from older commits: grep. Another round of agents changes other parts of
selfcheck.py and detect.py at the same time (takebacks, denials, short payments, write-offs, how lines are held): keep your
changes inside your kind's functions and small new helpers.`

const RULES = `
HOW TO WORK (the project's "Working on a problem"; CLAUDE.md is the project's rules: follow them exactly):
1. Treat every item as a claim to test. Read its entries and the code. Build only a fix that is clearly right by the money
   and the owner's rules; otherwise say why in your result. Never invent an owner's decision (NA8, NP9 (a), NP4's floor
   values, SB4, SB8 and the like are the owner's questions: not yours).
2. The failing test FIRST, invented data only (ZZ00T... bills, TESTCARE HEALTH, OTHERPLAN HEALTH and the payers the existing
   tests use; never a real-looking name, a 10-digit number, a real claim id, check number or payer alias), on every store kind
   the code runs on (the "kind" fixture of tests.test_audit_money_rules runs a test on the file store, the compact store and
   its image; a fixture must be imported into your module to be used; helpers: remit, usual, denial, ema_line, add_item,
   payment, gaps, audit, OTHER in tests.test_audit_money_rules and tests.test_selfcheck; for detection, the builders the
   existing ema_checks and detection tests use). Edge cases: zero, negative, reversal, duplicate, two payers, a year end. See
   it fail for the reason claimed.
3. The smallest fix, a comment that says why, the docstring updated in plain words. SQL on SQLite 3.40 (no unhex,
   octet_length, timediff, concat, concat_ws, string_agg, ORDER BY inside an aggregate, jsonb_*, IF()); never an outer table
   inside a subquery's ORDER BY. The compact store keeps only two indexes (ix_lines_claim, ix_claims_pcn): no per-line lookup
   on another column (one grouped pass, or an indexed temp table as _b6_table does). Every caught exception logged (_caught
   in selfcheck.py, runlog.caught elsewhere). Never a value read from a file in a message.
4. Break each part of the fix on purpose (copy the file first), see its own test fail, restore, check with cmp. A part whose
   break no test catches needs another test case.
5. Before each commit, the item's own test file; after your last item, once: ${AUDIT_FILES} (for ema_checks.py, states.py or
   detect.py also ${DET_FILES}). All pass, with only the private-word scan skipped. The command, from your worktree: ${TESTCMD}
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
WHAT DETECTION IS. remitwatch/detect.py (class Detector) and remitwatch/ema_checks.py (the EMA report checks: G8 never
answered, C4 never posted, K8 the claims a check left unposted) make the items the billers work; remitwatch/states.py decides
each item's state; remitwatch/story.py tells its story and next step. A change here changes what the billers see on both
hosts: the server (a file store) and the serverless site (a compact in-memory image: see how tests/test_cloud.py and
tests/test_runlog.py's compact_store run a cycle on each). So: build only a change that extends an existing rule and an
existing signal; a new item type needs its story, states and pages: return a precise design for such a one instead of
building it. Every test runs on both hosts where the code runs on both. The per-run invariants (selfcheck) stay green. A
person's decision is never overwritten; nothing is closed by EMA's claim status alone; every closure carries its proof rows.
What a check skips is never silent: count it in the check's meta (as P2's unseen count does) with its dollars and a reason.
Other agents change detect.py's denial and takeback closures and states.py's TAKEBACK branch at the same time: stay away from
them.`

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

const BUILD = g => `You build the "${g.name}" group of RemitWatch's money-on-the-table work. Work ONLY in the git worktree
${WT}/g2-${g.name} (the development branch's head ${HEAD}, branch g2-${g.name}): cd there first and run every command from there.

YOUR ITEMS, in this order (largest money first): ${g.items}
${g.scope}
Your tests go in a new file ${g.testfile}.
${g.detection ? DETECTION : ''}
${AUDIT}
${RULES}
WHEN DONE: run the test files of step 5 once; then rm -rf ${PATCHES}/${g.name} && git format-patch ${HEAD}..HEAD -o ${PATCHES}/${g.name}/ ;
return the result for every item, built or not, with every commit's hash (and, in notes, the design for any item that needs a
new item type, and what you left for the owner).`

const REVIEW = (g, built) => `You review commits another agent made to RemitWatch (CLAUDE.md is the project's rules). You are in
a fresh git worktree of your own. FIRST run: git checkout -q --detach ${HEAD}   (the development branch's head, where these
commits will be merged). Apply them: git am -3 ${PATCHES}/${g.name}/*.patch ; if one does not apply, cherry-pick -x the hashes
instead (they are in the shared repository: ${built.items.flatMap(i => i.commits || []).join(', ')}; head ${built.head_commit})
and say in applied_on what you did. Never push, never change any other checkout, no network.

What the commits answer: the "${g.name}" group: ${g.items}
${g.extra}
What the builder says it did:
${JSON.stringify(built.items, null, 1)}

Try to REFUTE each commit, as a skeptic. For each one:
- Is it right by the money, in both directions? Read the item's entries (plans/progress/money-gaps.md's catalog and
  readers/map_<kind>.json and reproduce_<kind>.json) and the code. Could it hide real recoverable money (a line that should
  stay counted, or an item that should stay open), or count money that is not there? Does it follow the owner's rules in
  CLAUDE.md (rules only; a person's decision never overwritten; nothing closed on EMA's claim status alone; every closure
  with its proof rows; what a check skips is counted, never silent)? Think of the cases in between and write a test for any
  case you doubt (you commit nothing).
- Its tests: invented data only; on the file, compact and image stores (for detection: both hosts) where the code runs on
  them; they fail without the fix (revert only the commit's code change, keep its tests, run them: they must fail; restore).
- SQL on SQLite 3.40, no outer table inside a subquery's ORDER BY; no per-line lookup on an unindexed column of the compact
  store; every caught exception logged; no patient data or real identifier in code, tests or messages; no em dashes.
- Run the commits' test files and ${AUDIT_FILES} on the final head (for ema_checks.py, states.py or detect.py also
  ${DET_FILES}): all must pass. The command: ${TESTCMD}
Verdict per commit: accept, fix_needed (say exactly what to change and the case that shows it) or reject (say why).
${g.detection ? DETECTION : ''}
${AUDIT}`

const AFTER = (g, review) => `An independent reviewer read the commits of the group "${g.name}" and asked for changes.
Work ONLY in the git worktree ${WT}/g2-${g.name}: cd there first and run every command from there (git log --oneline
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
WHEN DONE: run the test files of step 5 once; rm -rf ${PATCHES}/${g.name} && git format-patch ${HEAD}..HEAD -o ${PATCHES}/${g.name}/ ;
return the result: one entry per verdict you answered (id: the item id; status built if mended, refuted if the reviewer was
wrong, not_built if you took it out), with the new commits.`

const REREVIEW = (g, built, review, after) => `${REVIEW(g, built)}

THIS IS A SECOND REVIEW. A first reviewer gave these verdicts:
${JSON.stringify(review.verdicts.map(v => ({ commit: v.commit, id: v.id, verdict: v.verdict, reasons: v.reasons })), null, 1)}
The builder answered (new commits are in the patches; head ${after.head_commit}):
${JSON.stringify(after.items, null, 1)}
Check each answer above all. Give a verdict for every commit in the patches (for the ones accepted before, a brief check that
they still pass).`

const GROUPS = [
  { name: 'unanswered', testfile: 'tests/test_audit_unanswered_more.py',
    items: 'NA2, NA3, NA5, NA6, NA10, NA1c (the audit\'s side of each)',
    scope: `All in the audit (selfcheck.py), as reproduce_unanswered_in_filing_limit.json's "fix" says for each. NA2: date a line
by the deadline detection uses; prefer one helper both sides call (a new function in ema_checks.py that detection then calls
with exactly the results it gives today: detection's own tests must stay green unchanged). NA3: the due date as detection
works it out; a line not yet due is held as waiting (and a stalled feed never freezes a line forever: a line due by today but
not by the feeds' last day is counted as can't check, as fix_risk says). NA5: file a listed claim item under its EMA claim's
key too. NA6: a line answered on another EMA claim of the same patient, date and code (charge within 2%, same part) is counted
apart, never as a gap. NA10: date an 835 line by its service period as detection does (archive.LINE_DAY_SQL), in the answers
and in never posted's line read. NA1c: a G2211 beside a visit billed with modifier 25, read as _cov_denials reads it. Not NA1's
detection rule, NA4, NA7, NA9 (the detection groups), not NA8 (the owner's question).`,
    extra: 'Cases to think of: a Medicare claim past its year; a commercial claim first charged after its limit; a claim sent again whose resend is still inside its wait; a stalled feed; a visit billed on two EMA claims; a line dated only by its service period; a G2211 beside a 25-modified visit the payer answered.' },
  { name: 'unposted', testfile: 'tests/test_audit_unposted_more.py',
    items: 'NP7, NP12 (audit part), NP-L (reproduce\'s "CAVEAT (line lookup)"), NP8 (3) and (4), NP6b, NP11 (its audit part: "P4 done")',
    scope: `All in the audit (selfcheck.py), as reproduce_era_payment_not_posted.json's "fix" says for each. NP7: _whole_checks keyed
by check and payer group (EMA's group is ema_checks.payer_group); a member paid before Production's first posting left out as
the fix says. NP12: a 'full' check's short lines go to the posted-elsewhere note only up to what EMA posted over the 835 on the
check's other bills; the rest stays a posted-short line. NP-L: in _line_entries, for era_payment_not_posted, look the payment
up by the line's tks first and accept a service entry only when its signal does the posting (REMIT_NOT_POSTED); name no
unrelated item in held_as (_line_entries is shared: change only that kind's branch). NP8 (3): a NON or $0 remittance funds
nothing unless a PLB with an OFFSET_PLB reason took the money, as C4's offset_sql does. NP8 (4): resolve a provider-level
adjustment's reference by the payer's claim number when no claim id is found (_plb_by_bill), as ema_checks does. NP6b: a
never-posted line whose service date no Production service box covers goes to the unchecked note, not to lines. NP11: a check
with no trusted link nets the payer's own same-remittance recovery as C4 does (ema_checks._own_offsets). Not NP1 to NP6, NP10,
NP12's detection part, NP5 (the detection group), not NP9 (a) (the owner's question).`,
    extra: 'Cases to think of: one check number used by two payers or in two years; a check EMA posted all but $40 of; a $0 or NON remittance with and without an offsetting PLB; an underpayment item on the same service as an unposted payment; a service before Production\'s first service date; a recovery in the same remittance.' },
  { name: 'unposted_detect', detection: true, testfile: 'tests/test_detect_unposted_more.py',
    items: 'NP1, NP2, NP3, NP10, NP12 (detection part), NP6, NP5 with NP11 (its self-check part: "worked, stale"), NP4 (a) (counted, not the floor)',
    scope: `Detection in ema_checks.py (C4, ema_checks.unposted_remits, and K8) and the self-check (selfcheck._facts_of,
_keep_vanished, _no_route), as reproduce_era_payment_not_posted.json's "fix" says for each. NP1: C4 judges every payment in
Production's span (since = min(today - 365, Production's first posting), never before the service floor). NP2: a check number
carried by several 835s (count a payment as matched only by an EMA check of its payer group or with no group). NP3: offset a
short only by an over-posting that touches it (or one exactly equal to it, as fix_risk says). NP10: judge a payment with no
trace by its claims (K8). NP12: K8 on the check's claims before the tolerance. NP6: coverage per claim. NP5 and NP11: an item
about a payment keeps its fingerprint (_facts_of), so a listed multi-claim payment never leaves the list as "facts changed".
NP4 (a): count what the floors drop in the check's meta (short_small_n, short_small_cents) so the floor is visible; leave the
floor values as they are (the owner sets them). The audit's own rules stay as they are (another agent changes them now).`,
    extra: 'Detection changes what the billers see on both hosts: check each change on the server file store and the serverless compact image, that no item is closed without its proof rows, that a person\'s decision is never overwritten, and that the per-run invariants stay green. Cases to think of: a payment older than 365 days inside Production\'s span; a split check; an over-posted check of the same payer 30 days away; a trace-less 835; a check posted all but $40; a multi-claim payment that turns 365 days old; a worked item.' },
  { name: 'unanswered_detect', detection: true, testfile: 'tests/test_detect_unanswered_more.py',
    items: 'NA7, NA9, NA4 (counted, visible), NA1 (design first; build only if it extends G8 or P2 with their existing signal)',
    scope: `Detection in ema_checks.py (G8, ema_checks.unanswered_claims) and detect.py (Detector._answered_rule, the 837 path), as
reproduce_unanswered_in_filing_limit.json's "fix" says for each. NA7: an old Rejected or not-sent status (older than C3f's and
C3b's 14 days, so no check lists it) is listed as never answered, with what EMA last called it. NA9: when EMA's postings answer
a claim, keep the lines EMA's line-level answers do not cover and whose balance is above $0. NA4: count every claim G8 skips for
a quiet payer group or a stale Production in the check's meta with a reason and its dollars (as P2's unseen count does), so the
Data tab can say it; whether 'unseen' counts as held is the owner's question: do not decide it. NA1: a line-level never-answered
rule beside G8 and P2; its fix_risk names what it could list wrongly (another date, another code, NA10's dating): build it only
as an extension of an existing rule and signal, with those guards tested; otherwise return the precise design. The audit's own
rules stay as they are (another agent changes them now).`,
    extra: 'Detection changes what the billers see on both hosts: check each change on the server file store and the serverless compact image, that no item is closed without its proof rows, that a person\'s decision is never overwritten, and that the per-run invariants stay green. Cases to think of: a claim EMA called Rejected 20 days ago and never sent again; a claim answered on three lines of four; a quiet payer; a G2211 line the 835 does not name; a line answered under another date or code.' },
]

async function runGroup(g) {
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
// 11 Dec: the two detection groups wait for the list fixes (list/unposted and list/patient change C4, K8 and G8 now)
return await pipeline(GROUPS.filter(g => !g.detection), g => runGroup(g))
