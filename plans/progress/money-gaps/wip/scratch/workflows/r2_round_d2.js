export const meta = {
  name: 'r2-round',
  description: 'Bring release 2\'s groups (audit and detection) to their gate: answer the open reviews test first, then a fresh skeptic per round that names any commit to leave out',
  phases: [
    { title: 'Answer', detail: 'a builder answers the open findings in the stream\'s own worktree, test first' },
    { title: 'Review', detail: 'a fresh skeptic in its own worktree checks each finding and the new commits, and names what stays out' },
  ],
}
const ARGS_ = {"release": 2, "slots": 2, "streams": [{"name": "r1_leftovers", "kind": "list", "wt": "/home/user/Billing-Optimizer/.claude/worktrees/g4-r1left", "branch": "g4-r1left", "base": "5a4e0ae9d89814f2c7e0f776f2405add15153654", "answerFirst": false, "open": "Nobody has reviewed this branch yet. Its builder's record (14 commits, an outcome per finding, the tests, the notes) is in /home/user/Billing-Optimizer/plans/progress/money-gaps/wip/results/r2rest_round.json, stream 'r1_leftovers', answers[0]: read it in full; every commit is unreviewed. Not done, on purpose: patient-3, gate1-bonus-room, and amounts-1 (it waits on the owner). What the branch was asked to do: RELEASE 1'S LEFTOVERS (release 1 is on main since 14 Dec; its release review and fix round left these open). (a) story_export-1 and story_export-2: the story and export area's findings with those ids in /home/user/Billing-Optimizer/plans/progress/money-gaps/wip/results/release1_review.json. (b) amounts-3 with its review's N1 and N2: /home/user/Billing-Optimizer/plans/progress/money-gaps/wip/results/release1_fix_round.json, entry review1:r1_amounts; an unfinished answer to it is in /home/user/Billing-Optimizer/plans/progress/money-gaps/wip/scratch/amounts3_wip/ (a start, not a fix: read it and keep only what holds up). (c) The lows: G1 (/home/user/Billing-Optimizer/plans/progress/money-gaps/wip/results/release1_states_n3.json), the bonus check's room (release1_fix_round.json, entry review1:r1_unposted), story_export-3 and -4, patient-2 and -3, audit-2, critic-4 and critic-5, amounts-4 to amounts-6 (release1_review*.json in the same folder). Not amounts-1: it waits on the owner's choice (a Medicaid missing referral whose own lines disagree: 'size not known' or the year's middle amount instead of the full charge): leave it and say so. Work on release 1's head 5a4e0ae9. Each finding: read it in full, a failing invented-data test first, the fix, a break check; a finding that no longer holds on release 1's head is reported refuted with the test that shows it.", "unreviewed": ["An appeal past our target is due by its own last day in the row, the export and Ask", "The fax from an appeal's panel goes until the appeal's own last day, never the corrected claim's", "A Started on an item open only under a later window keeps that window's words and day in its step", "A denial is never sized at the highest of tied amounts when the payer's lines agree on none", "A Sent recorded in the same second as a To do still ends the check a later Started would show", "A patient's credit on a skin substitute claim stays on Work now under the owner's skin policy", "A change to any module whose rules decide what detection stores analyses the archive again", "A denial sized by the patient's own visit says whether the payer's usual rate is thin or missing", "The self-audit counts Medicaid's second-payer denial in an 835 only up to Medicaid's own rate", "The Data tab and Ask count the Medicaid claims kept for a check only while they are on Work now", "A decision not to appeal on Work now says to confirm it or appeal in the export and Ask, as the item does", "The corrected claim named in a dispute's or Medicare's step keeps its \"if the claim already did, let it go\"", "A denial the payer priced without the contract is worth the contract rate, not that price", "A denial sized by the middle of an even number of the payer's lines takes the lower middle amount"], "notes": "This branch is built on release 1's head 5a4e0ae9 (merge/money-gaps, release 1's code) and merges into merge/money-gaps after its gate, with a review of every resolution. Earlier rounds of this branch: /home/user/Billing-Optimizer/plans/progress/money-gaps/wip/results/r2rest_round.json, stream 'r1_leftovers'. Move your scratch tests to /tmp/claude-0/s/878973820359/scratchpad/work_r1_leftovers/ when you are done."}, {"name": "second_audit_b", "kind": "audit2", "wt": "/home/user/Billing-Optimizer/.claude/worktrees/g3-second_audit", "branch": "g3-second_audit", "base": "0a348cbde803af6ba5895dfbc38ae27afd7ca387", "answerFirst": true, "open": "THE LATEST REVIEW of this branch (18 Dec; in full in /home/user/Billing-Optimizer/plans/progress/money-gaps/wip/results/r2rest_round.json, stream 'second_audit_b', reviews[0], with the first answer's commits, outcomes and notes in answers[0]) said fix. Its scratch folder (probes) moved to /tmp/claude-0/s/878973820359/scratchpad/rest1_gate_second_audit_b_1/: read it, copy a probe under tests/ to run it, never commit a scratch file. Answer N1 (medium) first, then the lows N2 to N6 if quick. N1 has two halves: the audit's share_written_off read (selfcheck.py) and detection's own rule for a share EMA wrote off (detect.py, SECONDARY_NOT_BILLED, 'EMA wrote the share off'), which lists the voided claim. Fix both, in two commits. Detection's second payer rules were also changed on branch g3-second_detect, already merged into merge/r2 (read git show merge/r2:remitwatch/detect.py around that rule): write detection's guard so that it fits that code too, and check with git merge-tree --write-tree merge/r2 g3-second_audit that it adds no conflict of its own. What the review left open: {\"answered_not_fixed\": [], \"new_findings\": [{\"id\": \"N1\", \"severity\": \"medium\", \"commit\": \"a0bd1419\", \"summary\": \"The share_written_off branch (remitwatch/selfcheck.py:7357-7359) reads facts.second_answers for any line with balance <= $1 and has no voided-claim guard. The audit's own denial rule at selfcheck.py:6437 has one: skip when charges < 0, or charges == 0 after a charge posting. So when EMA voids a claim (charge, payment and write-down reversed to $0) while the first payer's 835 still shows patient responsibility on that bill, the audit counts a second payer share EMA 'wrote off' that does not exist. When the claim was rebilled, the audit counts the same share twice. Detection already lists the voided claim (SECONDARY_NOT_BILLED 'EMA wrote the share off'; detection is not changed by part B), so a wrong item is counted as listed coverage. Suggested fix: skip `e[\\\"charges\\\"] < 0 or (e[\\\"charges\\\"] == 0 and e[\\\"first_charge\\\"])`, or status_class 'void', before the second_answers read. Add the same guard in detection's rule, with tests on file, compact and image. Leaving the commit out is not advised: git revert of a0bd1419 on a5910eb2 conflicts in docs/OPERATIONS.md, remitwatch/selfcheck.py and tests/test_audit_second_payer_more.py (603e6733 and a5910eb2 build on it), and it would reopen the high other5.\", \"scenario\": \"Invented case, probes in /tmp/claude-0/s/878973820359/scratchpad/rest1_gate_second_audit_b_1/test_probe_b1.py (P3, P3b, P3e2e). EMA bill 8: 99213 for $100, second payer TEST MEDIGAP LIFE on file. The first payer's 835 pays $70 and leaves PR-2 $30. EMA then voids bill 8 on April 20: charge, payment and write-down reversed, so charges $0, ins_paid $0, balance $0, with or without status_class 'void'. Audit: a share_written_off gap of $30 on all three store kinds when no item exists. End to end, detection lists SECONDARY_NOT_BILLED work_now $30 and the audit counts it as listed $30. Variant P3b: EMA rebills as bill 9 (same person, date and code, $30 open, basis ema). The audit counts $60 recoverable for one $30 share. Expected: the voided bill counts nothing and the replacement counts $30.\"}, {\"id\": \"N2\", \"severity\": \"low\", \"commit\": \"ca76864e\", \"summary\": \"_paid_on_claims_other_line (selfcheck.py:7245) settles a line when the second payer's credit on another line of the claim is at least this line's share (cents >= mine) and the claim's balances sum to $0 or less. That test also passes when the second payer paid only the other line's own share and the other line's credit comes from a first payer duplicate. states._second_paid_on_claim has the same weakness, so the audit and detection agree on the miss.\", \"scenario\": \"Probe P2 (invented). Claim with 99213 ($30 share to Cigna) and 11102 ($30 share). CIGNA TEST PLAN pays only $30, on 11102. A first payer duplicate payment of $50 also sits on 11102 (balance -$50). The 99213's $30 is read as paid on the other line, so the audit shows no line. Expected: a secondary_not_billed gap of $30 on 99213. A patient overpayment on 11102 gives an ambiguous variant.\"}, {\"id\": \"N3\", \"severity\": \"low\", \"commit\": \"603e6733\", \"summary\": \"Three loose ends in SB2's zero rule. First, it counts any other group's $0 answer after the first payment as zero, including a payer that is not the second payer on file (this follows the spec and detection, and the note names it). Second, second_zero_n and second_zero_cents count lines before the past-window check, so lines past their window are included. Third, second_zero_held misses a holder that is a whole-claim item, or a denial item from a group other than the second payer's.\", \"scenario\": \"Invented: the second payer on file is CIGNA TEST PLAN, never billed. A TESTCARE HEALTH Medicaid plan answers CO-22 $0 after the first payer paid. The $30 line moves to second_zero (on the page) instead of a secondary_not_billed gap, although Cigna was never billed. A second line whose window closed last year is also added to second_zero_cents.\"}, {\"id\": \"N4\", \"severity\": \"low\", \"commit\": \"a5910eb2\", \"summary\": \"_save_ema_wiring keeps only errors[:20]. A run with more than 20 EMA step errors can cut off the secondary_not_billed error, so _second_rule_blind reads the step as not failed and counts the unheld next-payer lines as gaps, not as rule_blind. Loud in the wrong direction (gaps), not silent.\", \"scenario\": \"Invented: 25 EMA wiring steps fail in one run, secondary_not_billed among the last five. meta ema:wiring keeps the first 20 errors. The weekly audit shows next-payer gaps instead of 'not checked'.\"}, {\"id\": \"N5\", \"severity\": \"low\", \"commit\": \"a0bd1419\", \"summary\": \"Smaller points on other5. It adds one second_answers query for each line at $1 or less with a second payer (cost on a large store). A written-off share whose second payer later paid a lump on another line after EMA wrote this line off is listed by detection and counted by the audit (rare). AUDIT_VERSION stays at 4 while NEW_RULES_WORDS['4'] grows; plans/progress/money-gaps/wip/results/release_todo.md tracks the move to 5 at release.\", \"scenario\": \"Invented: 40,000 EMA lines at $0 balance with a second payer on file means 40,000 extra second_answers reads in the weekly audit.\"}, {\"id\": \"N6\", \"severity\": \"low\", \"commit\": \"603e6733\", \"summary\": \"Pre-existing, not added by part B: _past_window names holders from idx['service'] unfiltered. So a past next-payer line can name a first payer's item as its holder, while the live branch now filters by _next_payers_entries.\", \"scenario\": \"Invented: a next-payer line past its window, with a first payer's CO-45 denial item on the same service. The past-window note names the denial item as the holder.\"}], \"leave_out\": []}", "unreviewed": [], "notes": "Part A of this branch is the 11 commits through 9e69464c, part B the 9 after it (through a5910eb2); both were reviewed, and only N1 holds the branch back. The branch is clean at a5910eb2, is built on 0a348cbd and merges into merge/r2 (release 1's code with release 2's earlier groups) after its gate, with a review of every resolution. Earlier rounds of this branch: /home/user/Billing-Optimizer/plans/progress/money-gaps/wip/results/r2rest_round.json, stream 'second_audit_b'. Move your scratch tests to /tmp/claude-0/s/878973820359/scratchpad/work_second_audit_b/ when you are done."}]}
// args: { release: 2, slots: 1, streams: [{ name, kind: 'list'|'audit'|'audit2'|'detection', wt, branch, base, answerFirst, open, unreviewed: [subjects], notes }] }
const S = '/tmp/claude-0/s/878973820359/scratchpad'
const REPO = '/home/user/Billing-Optimizer'
const SAVED = `${REPO}/plans/progress/money-gaps/wip/scratch`
const OLD = '/tmp/claude-0/s/930212557688/scratchpad'
const CO = 'Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01CEMVgEtRgxAPMTNCdMiAoG'
const UNSET = "UNSET=$(env | cut -d= -f1 | grep -E '^(ANTHROPIC_BASE_URL|SRFAX_|DROPBOX_|TRIZETTO_|SMTP_|MODMED_|REMITWATCH_|CRON_)' | sed 's/^/-u /' | tr '\\n' ' ')"
const TESTCMD = `${UNSET}; env $UNSET <python> -m pytest -q -p no:cacheprovider -o tmp_path_retention_policy=failed <files>`
const PY = 'python3 (3.13, SQLite 3.53) and /root/rw-envs/py311/bin/python (3.11, SQLite 3.40: no SQL function newer than 3.40; tests that serialize a store image skip or fail there only for want of Connection.serialize)'
const PY3 = 'python3 (3.13, SQLite 3.53), /root/rw-envs/py312/bin/python (3.12, SQLite 3.45: SQL must not name an outer table inside a subquery\'s ORDER BY) and /root/rw-envs/py311/bin/python (3.11, SQLite 3.40)'
const AUDIT_FILES = 'every test file that names self_audit, _cov_, short_payments, SHORT_PAY or AUDIT_VERSION (grep -l "self_audit\\|_cov_\\|short_payments\\|SHORT_PAY\\|AUDIT_VERSION" tests/*.py tests/*/*.py) and tests/test_docs.py'
const SLOTS = ARGS_.slots || 1
const REL = ARGS_.release || 1
const RES = `${REPO}/plans/progress/money-gaps/wip/results`

let active = 0
const waiting = []
async function slot(fn) {
  while (active >= SLOTS) await new Promise(r => waiting.push(r))
  active++
  try { return await fn() } finally { active--; const w = waiting.shift(); if (w) w() }
}

const PATHS = `Files the reviews name under ${OLD}/<folder> were saved in the repository: read them at ${SAVED}/<folder> (read-only;
copy what you run to your own scratch folder). Never read /root/rw-priv, ${S}/priv or any other private folder.`

const LIST_CTX = `WHY THIS WORK. The owner's practice manager keeps finding items on RemitWatch's Work now list that need no work: already
worked, paid by the patient (cash included), not owed, or with the wrong next step or amount. The owner's words: "Even losing
5% on a claim is an underpayment, but you have to make sure that wasn't paid by the patient or something. You need to be
checking your work, and building software that has the necessary checks in place to ensure that it doesn't need you anymore."
On 11 Dec a judge read checked 162 sampled Work now items against every raw row of a private copy of the practice's data: 56
were wrong. The rules must now give the judge's answer by themselves. This branch fixes some of those wrong items in the rules;
it was built, reviewed, answered and reviewed again on 11 Dec. The private task files the builders worked from (each item's
verdict, right step and amount) are not in this container: work from the reviews' findings, which tell each case with invented
data, and the judge read's notes in ${REPO}/plans/progress/list-quality.md ("The judge read of 11 Dec"). A review's [amount]
marks a real value taken out: never put a value back, invent one that makes the same shape. The branch's early commits were
folded on 11 Dec into one "part 1" commit (${REPO}/plans/progress/list-quality/fold_map.md): the reviews name old hashes, so
find a commit by its subject. The history findings of the first reviews (privacy-history, M4: task-file values in early test
commits) were answered by that fold; do not raise them again unless a commit after the fold adds such a value.`

const AUDIT_BASE = `RemitWatch's weekly self-audit (remitwatch/selfcheck.py: self_audit, _cov_all, the _cov_* rules over class _Facts) counts
money on the table: every line with money still recoverable inside its window, and whether the lists hold it. It is the
product's own measure of "95% of the recoverable money is on the lists", so it must be right in both directions: a line
wrongly dropped hides money from the owner (a silent mistake, the worst kind); a line wrongly counted sends people after money
that is not there. Its rules are its own, yet must agree with what detection (detect.py) and the states (states.py) do for the
same money.`
const AUDIT_CTX = `${AUDIT_BASE} This branch fixes confirmed findings of an earlier review (the findings and the verifiers' tests and drafts:
${SAVED}/review2/<finding>/, and ${REPO}/plans/progress/money-gaps/review/). Each fix was reviewed by a fresh skeptic on 11 Dec.`
const R2_COMMON = `This branch is one group of the money-gaps work: every line with money still recoverable must land on a list or on a
person's decision, and the self-audit must count it right. ${REPO}/plans/progress/money-gaps.md ("The catalog: every way a line
lands on no list, by kind") gives each finding id's case, class and status; ${REPO}/plans/progress/money-gaps/readers/ (the
readers' maps and the reproducers' invented cases) and ${REPO}/plans/progress/money-gaps/review/ give the detail. The group was
built on 10 and 11 Dec, test first, and reviewed by fresh skeptics in rounds; the results files (${RES}/) name OLD hashes (the
worktrees were made again from saved patches): find a commit by its subject (git log --format='%h %s' <base>..HEAD). Earlier
rounds' reviewer probes are saved under ${SAVED}/ (read-only). The practice's private data is not available to you: where a
review asked for a count on real data, say so in your report (the session measures the merged head on the private copy).`
const AUDIT2_CTX = `${AUDIT_BASE} ${R2_COMMON}`
const DET_CTX = `RemitWatch's detection (remitwatch/detect.py with archive_rules.py, ema_checks.py and link.py; an item's state in states.py,
its step in story.py) makes the items on the billers' lists from the 835s and EMA's reports. A detection change moves real items
on and off those lists: an item that needs work dropped, hidden or closed is a silent mistake, the worst kind; an item listed that
is not owed costs a person's time. The weekly self-audit (selfcheck.py) must agree with detection for the same money. ${R2_COMMON}`

const RULES = `HOW TO WORK (CLAUDE.md is the house's rules; these are the ones that bite here):
1. Reproduce first: a test on INVENTED data (the builders in tests/fakes.py, tests/ema_fixtures.py, tests/test_features.py,
   tests/test_remitwatch.py, and the tests next to the code you change) that gives today's wrong result and fails. Where the
   code runs on both hosts (detection, states, story, ema_checks, the audit do), test on the file store AND the compact
   in-memory image, as the existing tests near the code do.
2. Fix the rule as narrowly as the evidence allows, and think about the money in both directions: a rule that takes an item
   off the list or shrinks it can hide money really owed (a silent mistake, the worst kind); one that adds or grows an item
   sends people after money that is not there. states.py is the one place an item's state is decided; a person's decision is
   never overwritten by an automatic one; nothing is closed by EMA's claim status alone; an automatic closure keeps its proof
   rows and its decision log entry. When the rules cannot be sure, the item says so (a "check first" step naming what to
   check) instead of guessing.
3. What the biller reads must change with the rule: the step (story.py), the kind of work, the amount in the list AND in the
   drawer (they must agree), the export and Ask where they repeat it, and docs/OPERATIONS.md where it describes the rule
   (plain English, short sentences, no em dashes, no jargon).
4. Run the test files that cover what you changed, the tests next to them, and tests/test_docs.py when docs changed, in
   ${PY}: ${TESTCMD}. Another agent shares this 4-CPU machine: never run the whole suite; run files in groups.
5. Break check: undo the fix (keep the test), see the new test fail for the reason found, restore the fix exactly (git diff).
6. One commit per fix (git add by name, never -A), a plain-English message saying what the biller saw and what the rule now
   does, ending with these two lines:
${CO}
   Commit each fix as soon as its test and its break check pass, before you start the next one: a usage limit can stop you
   at any moment, and the next agent starts from what you committed.
7. Make slow steps finish sooner without skipping any: run test files in two or three groups side by side in one command
   (never more: the machine is shared), and never sit through a run you could read other code beside.
Never: touch another worktree or the main checkout (${REPO} itself), push, rebase or amend earlier commits, edit plans/, put
patient data anywhere, mark a test skipped, delete a test, or catch an exception without runlog.caught(exc, step); stop only
processes you started, by pid (never pkill or killall by pattern). Files named tests/test_scratch_* are scratch: never commit
them. ${PATHS}`

const ANSWER_SCHEMA = {
  type: 'object',
  properties: {
    commits: { type: 'array', items: { type: 'object', properties: { sha: { type: 'string' }, subject: { type: 'string' }, answers: { type: 'array', items: { type: 'string' } } }, required: ['sha', 'subject'] } },
    outcomes: { type: 'array', items: { type: 'object', properties: { id: { type: 'string' }, status: { type: 'string', enum: ['fixed', 'disagreed', 'not_done'] }, how: { type: 'string' } }, required: ['id', 'status', 'how'] } },
    tests_run: { type: 'string' },
    head: { type: 'string' },
    notes: { type: 'string' },
  },
  required: ['commits', 'outcomes', 'tests_run', 'head'],
}
const REVIEW_SCHEMA = {
  type: 'object',
  properties: {
    verdict: { type: 'string', enum: ['accept', 'fix'] },
    head: { type: 'string' },
    answered: { type: 'array', items: { type: 'object', properties: { id: { type: 'string' }, severity: { type: 'string', enum: ['high', 'medium', 'low'] }, status: { type: 'string', enum: ['fixed', 'partly', 'not_fixed', 'refuted'] }, why: { type: 'string' } }, required: ['id', 'severity', 'status', 'why'] } },
    new_findings: { type: 'array', items: { type: 'object', properties: { id: { type: 'string' }, severity: { type: 'string', enum: ['high', 'medium', 'low'] }, commit: { type: 'string' }, summary: { type: 'string' }, scenario: { type: 'string' } }, required: ['id', 'severity', 'summary', 'scenario'] } },
    leave_out: { type: 'array', items: { type: 'object', properties: { commit: { type: 'string' }, subject: { type: 'string' }, why: { type: 'string' }, reverts_cleanly: { type: 'boolean' } }, required: ['commit', 'why'] } },
    tests_run: { type: 'string' },
  },
  required: ['verdict', 'answered', 'new_findings', 'leave_out', 'tests_run'],
}

const ctx = st => ({ audit: AUDIT_CTX, audit2: AUDIT2_CTX, detection: DET_CTX }[st.kind] || LIST_CTX)
const isAudit = st => st.kind === 'audit' || st.kind === 'audit2'
const DET_FILES = 'every test file that names a function, signal or rule the branch changes (grep -l over tests/*.py tests/*/*.py), the states and story tests where an item\'s state or step can change, and tests/test_docs.py'
const openOf = (st, prior) => prior
  ? `The latest review of this branch found (answer these): ${JSON.stringify({ answered: prior.answered.filter(a => a.status !== 'fixed' && a.status !== 'refuted'), new_findings: prior.new_findings })}`
  : `WHAT IS OPEN: ${st.open}`

const answerPrompt = (st, prior) => `You answer an independent review of a fix in RemitWatch (CLAUDE.md is the project's rules). Work ONLY in the git
worktree ${st.wt} (branch ${st.branch}, made at ${st.base}); cd there first and read git log --oneline ${st.base}..HEAD.
${(prior ? st.dirty2 : st.dirty) || 'It must be clean (git status) when you start.'}
${ctx(st)}
${openOf(st, prior)}
${st.notes || ''}
The scratchpad ${S} is shared by every agent: write only under ${S}/work_${st.name}/ (make it), never in a file of another's.
Answer every high and medium finding: a test that fails first, the narrowest fix, a break check, restored exactly; the lows
if quick. Where you disagree with a finding, show it with a test and say why. New commits only.
${RULES}${isAudit(st) ? `\nFor the audit also run ${AUDIT_FILES} (python3 and py311). SQL must run on SQLite 3.40. Where an audit rule's words change, extend selfcheck.NEW_RULES_WORDS for the current AUDIT_VERSION and docs/OPERATIONS.md's "Money on the table".` : ''}${st.kind === 'detection' ? `\nFor detection also run ${DET_FILES} (python3 and py311). SQL must run on SQLite 3.40. A detection change is described in docs/OPERATIONS.md where that rule is.` : ''}
Return your commits (sha, subject, the finding ids each answers), an outcome per finding id, the tests you ran with their
results per Python, and the new head.`

const reviewPrompt = (st, n, out) => `You are an independent skeptic: review ${n} of this round, the last gate before RemitWatch's release ${REL} for one fix
(CLAUDE.md is the project's rules). You are in a fresh git worktree of your own: FIRST run git checkout -q --detach ${st.branch}
(its own worktree is ${st.wt}: never change it; the fix's commits: git log --oneline ${st.base}..${st.branch}). Never push;
commit nothing; scratch files only under ${S}/gate_${st.name}_${n}/ (outside the repository).
${ctx(st)}
WHAT WAS OPEN BEFORE THIS ROUND: ${st.open}
${st.unreviewed && st.unreviewed.length ? `Commits nobody has reviewed yet (find them by subject): ${JSON.stringify(st.unreviewed)}.` : ''}
${out.answers.length ? `This round's answers (newest last; review every commit they made): ${JSON.stringify(out.answers.filter(Boolean).map(a => ({ commits: a.commits, outcomes: a.outcomes, notes: a.notes })))}` : ''}
${out.reviews.length ? `The review before yours in this round: ${JSON.stringify(out.reviews.filter(Boolean).map(r => ({ answered: r.answered, new_findings: r.new_findings })))}` : ''}
DO THIS:
1. For each high and medium finding that was open: is it fixed now, with a test that fails without the fix? (undo the fix in
   your worktree, run, restore exactly). Say fixed, partly, not_fixed or refuted (the finding was wrong: show why). Give each
   its severity. Lows: say whether each is fixed; a low left open does not hold the branch back.
2. Read every commit not reviewed before (the unreviewed ones named above and this round's answers) as a skeptic: right by the
   money in both directions (an item that needs work dropped, hidden or closed; an item listed that is not owed; a wrong
   amount, step or date; list and drawer disagreeing), both hosts (the file store and the compact image), a person's decision
   never overwritten, nothing closed by EMA's status alone, proof rows on every closure, no em dashes in docs or pages, no
   value that looks copied from real data. Report each new high or medium finding with a concrete invented case.
3. Name the commits that must stay out of release ${REL}: any commit that a not_fixed or partly fixed high or medium finding, or a
   new one, is about. For each, try git revert of it on the branch's head in your own worktree (then git reset --hard back to
   the head) and say whether it applies cleanly and leaves the tests passing. Keep this list as short as the evidence allows:
   a commit that is right stays in. A finding in the folded "part 1" commit cannot be left out alone: say so.
4. Run the test files that cover the branch's changes (git diff --name-only ${st.base}..${st.branch} -- tests, and the tests of
   the code it changes${isAudit(st) ? `, and ${AUDIT_FILES}` : ''}${st.kind === 'detection' ? `, and ${DET_FILES}` : ''}) in ${PY3}: ${TESTCMD}. Another agent shares this 4-CPU
   machine: run files in groups, never the whole suite.
${PATHS}
Severity: high = wrong money, an item that needs work dropped or hidden, or a privacy break; medium = a case the fix misses or
gets wrong that a practice will meet; low = wording, docs, test gaps. Verdict "fix" when any high or medium finding stands.
Return verdict, head (the commit you reviewed), answered, new_findings, leave_out and the tests run.`

const bad = r => !r ? [] : [
  ...(r.answered || []).filter(a => a.severity !== 'low' && a.status !== 'fixed' && a.status !== 'refuted'),
  ...(r.new_findings || []).filter(f => f.severity !== 'low'),
]

async function runStream(st) {
  const out = { name: st.name, answers: [], reviews: [] }
  if (st.answerFirst) {
    out.answers.push(await slot(() => agent(answerPrompt(st, null), { label: `answer:${st.name}`, phase: 'Answer', schema: ANSWER_SCHEMA })))
  }
  const MAXR = st.maxReviews || 2
  for (let n = 1; n <= MAXR; n++) {
    const r = await slot(() => agent(reviewPrompt(st, n, out), { label: `review${n}:${st.name}`, phase: 'Review', isolation: 'worktree', schema: REVIEW_SCHEMA }))
    out.reviews.push(r)
    if (!r) { log(`${st.name}: review ${n} returned nothing`); break }
    const open = bad(r)
    log(`${st.name}: review ${n} ${r.verdict}, ${open.length} high or medium open, leave out ${r.leave_out.length}`)
    if (!open.length || n === MAXR) break
    const a = await slot(() => agent(answerPrompt(st, r), { label: `answer${n + 1}:${st.name}`, phase: 'Answer', schema: ANSWER_SCHEMA }))
    out.answers.push(a)
    if (!a) break
  }
  const last = out.reviews.filter(Boolean).slice(-1)[0]
  out.gate = last ? { verdict: last.verdict, open: bad(last), leave_out: last.leave_out, head: last.head } : null
  return out
}

log(`streams: ${ARGS_.streams.map(s => s.name).join(', ')}; ${SLOTS} agent(s) at a time`)
return await pipeline(ARGS_.streams, st => runStream(st))