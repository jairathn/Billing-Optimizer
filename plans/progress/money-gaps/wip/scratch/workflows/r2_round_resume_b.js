export const meta = {
  name: 'r2-round',
  description: 'Bring release 2\'s groups (audit and detection) to their gate: answer the open reviews test first, then a fresh skeptic per round that names any commit to leave out',
  phases: [
    { title: 'Answer', detail: 'a builder answers the open findings in the stream\'s own worktree, test first' },
    { title: 'Review', detail: 'a fresh skeptic in its own worktree checks each finding and the new commits, and names what stays out' },
  ],
}
const ARGS_ = {"slots": 2, "release": 2, "streams": [{"name": "detection", "kind": "detection", "wt": "/home/user/Billing-Optimizer/.claude/worktrees/g-detection", "branch": "g-detection", "base": "0a348cbd", "answerFirst": true, "open": "THE LATEST REVIEW (review1 of round B, 16 Dec; its full text was lost) said fix with three findings, which the lost answer2 described in its outcomes (read them in full in the file named below, 'Round B'): M1 medium: another payer's $0 answer with CARC 22 sent as primary (claim status 1 or 19) beside a later answer is read two ways: the denial rules close the denial on the later answer while the second payer's share rules (later_payment, archive_rules.second_payer_share) read the later answer as a share, so one service can be listed twice (a denial and a rate item) or the two rule sets disagree; cases: (a) N2's world with OTHERPLAN's usual $90 on file, (b) TESTCARE's CO-22 then OTHERPLAN's $18 status 1 share with OA-23, (c) Medicare's CO-22 then the supplement's $18; also a $0 CO-22 answer that comes AFTER the paid answer. L1 low: the taken-back rate review's hint says it was not closed as paid, untrue in its words when a person marked it Lost or Let go. L2 low: the audit's takeback rule counts another payer's second-payer share as money that came back for the takeback ($30 where detection's $40 is right). EARLIER OPEN LIST (round A): review1 of round A (/home/user/Billing-Optimizer/plans/progress/money-gaps/wip/results/r2a_round.json, entry label review1:detection) said fix: 'fourth-fix base problem 1' (a worked routine-rate review answered again) partly fixed, and a new medium N1 (a worked routine-rate review whose every claim the payer took back, with nothing repaid since, still closes with no proof: closure_proof fails on every run and the practice stays in safe mode; already so on the base), lows N2 to N4. Its earlier open list: the fourth review (/home/user/Billing-Optimizer/plans/progress/money-gaps/wip/results/detection_denials_round4.json, entry fourth-review:detection): the commit 'Detection: another payer's share sent with claim status 1 alone reads as the same share sent with claim status 2' is fix_needed (read its reasons in full: how a lone status 1 share of 40 to 50 percent of the full amount should read, and K14's 'Medicare paid again' check reading the payer id where it should read the payer group). Also the fourth fix's not_done list (entry fourth-fix:detection) and its notes, including the two problems the reviewer found already on the base (fix them if they are real and narrow, each with its own test). Earlier probes: /home/user/Billing-Optimizer/plans/progress/money-gaps/wip/scratch/rv4_detection/, /home/user/Billing-Optimizer/plans/progress/money-gaps/wip/scratch/rv3det_k2/, /home/user/Billing-Optimizer/plans/progress/money-gaps/wip/scratch/k2fix/.", "unreviewed": ["Docs: how another payer's larger payment reads beside a Medicare denial, without the contradiction (gate N4)", "Self-audit: a supplement's share beside Medicare's own part payment counts as detection counts it (gate N3)", "Detection: another payer's $0 answer that says another payer pays first makes no later answer a second payer's share (gate N2)", "Detection: a worked rate review whose every claim was taken back, with nothing more paid, is not closed as paid (gate N1)"], "notes": "Round A's answer is in /home/user/Billing-Optimizer/plans/progress/money-gaps/wip/results/r2a_round.json, entry label answer2:detection (it answers review1:detection, same file): its commits, an outcome per finding and its notes; review every commit named here. RELEASE 1 IS ON MAIN since 14 Dec (main 09a34ee1; its code is merge/money-gaps 5a4e0ae9). This branch is still built on 0a348cbd and merges into release 1 after its gate, with a review of every resolution. A LOST EARLIER ROUND: this same step was done on 16 and 17 Dec and lost with its container before anything was saved (no commit hash it names exists). What survives of its report is in /home/user/Billing-Optimizer/plans/progress/money-gaps/wip/results/lost_17dec.md ('Round B': detection's answer2 report). Use it as a guide to the cases and the fixes it found, but check everything again yourself: nothing in it was kept."}, {"name": "denials", "kind": "audit2", "wt": "/home/user/Billing-Optimizer/.claude/worktrees/g-denials", "branch": "g-denials", "base": "0a348cbd", "answerFirst": false, "open": "the fourth review (/home/user/Billing-Optimizer/plans/progress/money-gaps/wip/results/detection_denials_round4.json, entry fourth-review:denials): DN9's commit 'States: the denial an item carries is the one detection folds into it (DN9)' is fix_needed (read its reasons in full); TB12 was accepted. Also the fourth fix's not_done list (entry fourth-fix:denials) and its notes: a line the payer paid carrying no later whole-claim denial of its service; states.answered_again (DN3's window) still reading the payer by payer group; the builder's DN9 follow-ups (the audit reads no claim-level-only answer; a bare resend item stays in Work now beside a line's item). The owner's CO-18 question (does a copy denial of a resend open a new window?) needs the owner: leave it as it is and say so. Earlier probes: /home/user/Billing-Optimizer/plans/progress/money-gaps/wip/scratch/rv4_denials/, /home/user/Billing-Optimizer/plans/progress/money-gaps/wip/scratch/rv3_denials/.", "unreviewed": ["States: a short-paid line's item carries the claim sent again and denied as a whole (DN9)", "States: a resend denied with no service lines reads the charge taken off its own claim (DN9)", "States: a resend denied under the same payer id as another of its products dates the item by that product's window (DN3)", "States: a line's denial reversed under another payer id of the group still carries the resend's denial (DN9)", "States: a bundled line's item carries the same payer's duplicate denial of the resend (DN9)"], "notes": "This round's answer is in /home/user/Billing-Optimizer/plans/progress/money-gaps/wip/results/r2a_round.json, entry label answer:denials (two of its five commits were made on 13 Dec by a stopped answer that it checked and kept): its commits, an outcome per finding and its notes; review every commit named here. RELEASE 1 IS ON MAIN since 14 Dec (main 09a34ee1; its code is merge/money-gaps 5a4e0ae9). This branch is still built on 0a348cbd and merges into release 1 after its gate, with a review of every resolution. A review of this round on 16 Dec (lost; you are its redo) found GD1-N1 medium: settled._paid_standing reads a reversal by payer id while the ledger joins ids by name, so a removal is counted twice; GD1-N2 and GD1-N3 medium and N4 to N6 low (their text was lost). Look for those too. A LOST EARLIER ROUND: this same step was done on 16 and 17 Dec and lost with its container before anything was saved (no commit hash it names exists). What survives of its report is in /home/user/Billing-Optimizer/plans/progress/money-gaps/wip/results/lost_17dec.md ('Verdicts and outcomes the session noted'). Use it as a guide to the cases and the fixes it found, but check everything again yourself: nothing in it was kept.", "dirty": "A FIRST TRY OF THIS SAME ANSWER was cut off by the five-hour usage limit on 17 Dec (the container restarted after; the worktree kept its state). It made five commits (git log --oneline 2cf13816..HEAD: GD1-N1, GD1-N2, GD1-N3, gate L2, gate L3) and left the tree clean; its task list had L1 and the test groups on both Pythons still to do. Check each of its commits as a reviewer would (its test fails without the fix: undo, run, restore exactly), keep what holds, fix what does not, then finish what is left. Report its commits with your own in your return (they are this round's answer too). Scratch tests (tests/test_scratch_*.py) are probes: never commit them; move them to /tmp/claude-0/s/878973820359/scratchpad/gden_scratch/ when done."}, {"name": "unanswered", "kind": "audit2", "wt": "/home/user/Billing-Optimizer/.claude/worktrees/g2-unanswered", "branch": "g2-unanswered", "base": "0a348cbd", "answerFirst": false, "open": "round 2's re-review (/home/user/Billing-Optimizer/plans/progress/money-gaps/wip/results/round2a.json, entry re-review:unanswered): two commits are fix_needed, 'Money on the table: a line never answered is dated by its claims' newest status, as detection routes them (NA2)' and 'Money on the table: a copy needs a claim its payer paid in EMA or answered in an 835 (NA6)' (read those verdicts' reasons and the entry's notes in full); every other commit was accepted. Detection's side of never answered is a later group (not this branch). Earlier probes: /home/user/Billing-Optimizer/plans/progress/money-gaps/wip/scratch/na_review/.", "unreviewed": ["Money on the table: a copy needs a payment of its claim's own payer, or a line EMA shows settled (NA6)", "Money on the table: a rejection older than the bill's newest send no longer dates a line never answered (NA2)"], "notes": "This round's answer is in /home/user/Billing-Optimizer/plans/progress/money-gaps/wip/results/r2a_round.json, entry label answer:unanswered: its commits, an outcome per finding and its notes; review every commit named here. RELEASE 1 IS ON MAIN since 14 Dec (main 09a34ee1; its code is merge/money-gaps 5a4e0ae9). This branch is still built on 0a348cbd and merges into release 1 after its gate, with a review of every resolution. A review of this round on 16 Dec (lost; you are its redo) said fix; its findings were lost.", "dirty": "A FIRST TRY OF THIS SAME ANSWER was cut off by the five-hour usage limit on 17 Dec (the container restarted after; the worktree kept its state). It made two commits (git log --oneline 472406b1..HEAD, both NA2) and left three untracked scratch tests (tests/test_scratch_gate1.py, test_scratch_gaveup.py, test_scratch_new2.py): read them as its probes. Check each of its commits as a reviewer would (its test fails without the fix: undo, run, restore exactly), keep what holds, fix what does not, then finish what is left. Report its commits with your own in your return (they are this round's answer too). Scratch tests (tests/test_scratch_*.py) are probes: never commit them; move them to /tmp/claude-0/s/878973820359/scratchpad/gunans_scratch/ when done."}]}
// args: { release: 2, slots: 1, streams: [{ name, kind: 'list'|'audit'|'audit2'|'detection', wt, branch, base, answerFirst, open, unreviewed: [subjects], notes }] }
const S = '/tmp/claude-0/s/878973820359/scratchpad'
const REPO = '/home/user/Billing-Optimizer'
const SAVED = `${REPO}/plans/progress/money-gaps/wip/scratch`
const OLD = '/tmp/claude-0/s/930212557688/scratchpad'
const CO = 'Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>\nClaude-Session: https://claude.ai/code/session_01CEMVgEtRgxAPMTNCdMiAoG'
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
${st.dirty ? st.dirty : 'It must be clean (git status) when you start.'}
${ctx(st)}
${openOf(st, prior)}
${st.notes || ''}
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
  for (let n = 1; n <= 2; n++) {
    const r = await slot(() => agent(reviewPrompt(st, n, out), { label: `review${n}:${st.name}`, phase: 'Review', isolation: 'worktree', schema: REVIEW_SCHEMA }))
    out.reviews.push(r)
    if (!r) { log(`${st.name}: review ${n} returned nothing`); break }
    const open = bad(r)
    log(`${st.name}: review ${n} ${r.verdict}, ${open.length} high or medium open, leave out ${r.leave_out.length}`)
    if (!open.length || n === 2) break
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