export const meta = {
  name: 'r2-round',
  description: 'Bring release 2\'s groups (audit and detection) to their gate: answer the open reviews test first, then a fresh skeptic per round that names any commit to leave out',
  phases: [
    { title: 'Answer', detail: 'a builder answers the open findings in the stream\'s own worktree, test first' },
    { title: 'Review', detail: 'a fresh skeptic in its own worktree checks each finding and the new commits, and names what stays out' },
  ],
}
const ARGS_ = {"release": 2, "slots": 2, "streams": [{"name": "unposted_detect", "kind": "detection", "wt": "/home/user/Billing-Optimizer/.claude/worktrees/g2-unposted_detect", "branch": "g2-unposted_detect", "base": "5a4e0ae9d89814f2c7e0f776f2405add15153654", "answerFirst": true, "open": "NOTHING IS BUILT YET: build round 2's never-posted DETECTION group (the billers' items, not the audit), from release 1's head 5a4e0ae9 (release 1's code, which main holds as 09a34ee1). The full spec is the GROUPS entry named 'unposted_detect' in /home/user/Billing-Optimizer/plans/progress/money-gaps/wip/scratch/workflows/round2.js (its items, scope and extra: read them in full), with each item's 'fix' and 'fix_risk' in /home/user/Billing-Optimizer/plans/progress/money-gaps/readers/reproduce_era_payment_not_posted.json. Items: NP1, NP2, NP10, NP12 (detection part), NP6, NP5 with NP11 (the self-check part), NP4 (a) (count what the floors drop; leave the floor values: the owner sets them). Skip NP3: release 1's list/unposted fix did it (its A9). Release 1's list fixes changed ema_checks C4 and K8: for every item, first check whether release 1's code already does it, and say so (with the test that shows it) instead of building it again. Test file: tests/test_detect_unposted_more.py (new). Each item: a failing test on invented data first (server file store and serverless compact image where detection runs on both), the fix, a break check.", "unreviewed": [], "notes": "This branch is built on release 1's head 5a4e0ae9 (merge/money-gaps, release 1's code) and merges into merge/money-gaps after its gate, with a review of every resolution. The audit's side of never posted is another branch (g2-unposted): do not change selfcheck.py's audit rules here. A LOST EARLIER ROUND: this same step was done on 16 and 17 Dec and lost with its container before anything was saved (no commit hash it names exists). What survives of its report is in /home/user/Billing-Optimizer/plans/progress/money-gaps/wip/results/lost_17dec.md ('The rest of the list' and 'Verdicts and outcomes the session noted'). Use it as a guide to the cases and the fixes it found, but check everything again yourself: nothing in it was kept.", "dirty2": "A FIRST TRY OF THIS SAME ANSWER was cut off by the five-hour usage limit on 18 Dec (the container restarted after; the worktree kept its state). It made two commits after the review's head 9c552ee5 (git log --oneline 9c552ee5..HEAD: f6a53f17 for N3, 828a2bdd for N1) and left uncommitted changes to docs/OPERATIONS.md, docs/TROUBLESHOOTING.md, remitwatch/ema_checks.py, remitwatch/selfcheck.py and tests/test_detect_unposted_more.py (most likely N2 in progress), and two untracked scratch tests (tests/test_scratch_n3.py, tests/test_scratch_n3b.py). Read git diff: keep what holds up (test first), finish it and commit. Check each of its commits as a reviewer would (its test fails without the fix: undo, run, restore exactly), keep what holds, fix what does not, then finish what is left. Report its commits with your own in your return (they are this round's answer too). Scratch tests are probes: never commit them; move them to /tmp/claude-0/s/878973820359/scratchpad/gunpd_scratch/ when done."}, {"name": "unanswered_detect", "kind": "detection", "wt": "/home/user/Billing-Optimizer/.claude/worktrees/g2-unanswered_detect", "branch": "g2-unanswered_detect", "base": "5a4e0ae9d89814f2c7e0f776f2405add15153654", "answerFirst": true, "open": "NOTHING IS BUILT YET: build round 2's never-answered DETECTION group (the billers' items, not the audit), from release 1's head 5a4e0ae9 (release 1's code, which main holds as 09a34ee1). The full spec is the GROUPS entry named 'unanswered_detect' in /home/user/Billing-Optimizer/plans/progress/money-gaps/wip/scratch/workflows/round2.js (its items, scope and extra: read them in full), with each item's 'fix' and 'fix_risk' in /home/user/Billing-Optimizer/plans/progress/money-gaps/readers/reproduce_unanswered_in_filing_limit.json. Items: NA7, NA9, NA4 (counted and visible; whether 'unseen' counts as held is the owner's question: do not decide it), NA1 (design first; build it only as an extension of G8 or P2 with their existing signal and the fix_risk guards tested; otherwise return the precise design). For every item, first check whether release 1's code already does it and say so instead of building it again. Test file: tests/test_detect_unanswered_more.py (new). Each item: a failing test on invented data first (both hosts where detection runs on both), the fix, a break check.", "unreviewed": [], "notes": "This branch is built on release 1's head 5a4e0ae9 (merge/money-gaps, release 1's code) and merges into merge/money-gaps after its gate, with a review of every resolution. The audit's side of never answered is another branch (g2-unanswered): do not change selfcheck.py's audit rules here. A LOST EARLIER ROUND: this same step was done on 16 and 17 Dec and lost with its container before anything was saved (no commit hash it names exists). What survives of its report is in /home/user/Billing-Optimizer/plans/progress/money-gaps/wip/results/lost_17dec.md ('The rest of the list' and 'Verdicts and outcomes the session noted'). Use it as a guide to the cases and the fixes it found, but check everything again yourself: nothing in it was kept."}, {"name": "second_audit_b", "kind": "audit2", "wt": "/home/user/Billing-Optimizer/.claude/worktrees/g3-second_audit", "branch": "g3-second_audit", "base": "0a348cbde803af6ba5895dfbc38ae27afd7ca387", "answerFirst": true, "open": "BUILD PART B of the second payer audit, on top of part A, which this worktree holds (git log --oneline 0a348cbd..HEAD) and which its review accepted (results /home/user/Billing-Optimizer/plans/progress/money-gaps/wip/results/r2a_round.json, entry review1:second_audit): do not change part A's behaviour without a test that shows why. The full spec is the AUDIT_B entry in /home/user/Billing-Optimizer/plans/progress/money-gaps/wip/scratch/workflows/round3b.js (items, scope, extra, before: read them in full), with each item's 'fix' in /home/user/Billing-Optimizer/plans/progress/money-gaps/readers/reproduce_second_payer.json. Items: SB5 with OB3, SB11 with OB4 and SB20, other finding 2, SB19, SB8 (the owner's G2211 question is open: use the interim rule the spec gives), other finding 5, SB2 with OB2 (count a second payer's $0 denials apart as a named figure, never drop them), SB21. SB19 depends on detection's NEW1 fix on branch g3-second_detect (being reviewed now): hold a line by a next payer's claim item only while that item is open, so a wrong closure never hides the line. Test file: tests/test_audit_second_payer_more.py. Each item: a failing test first, the fix, a break check. Review only part B's new commits.", "unreviewed": [], "notes": "Part A of this branch is at its gate; part B's commits are reviewed by this stream. The branch is built on 0a348cbd and merges into merge/money-gaps (release 1's code) after its gate, with a review of every resolution. A LOST EARLIER ROUND: this same step was done on 16 and 17 Dec and lost with its container before anything was saved (no commit hash it names exists). What survives of its report is in /home/user/Billing-Optimizer/plans/progress/money-gaps/wip/results/lost_17dec.md ('The rest of the list' and 'Verdicts and outcomes the session noted'). Use it as a guide to the cases and the fixes it found, but check everything again yourself: nothing in it was kept.", "dirty": "A FIRST TRY OF THIS SAME ANSWER was cut off by the five-hour usage limit on 17 Dec (the container restarted after; the worktree kept its state). Part A is the branch's first 11 commits (through 9e69464c, 'Audit: a second payer's turn counts from the first payer's payment...'). The cut-off try made seven part B commits after it (git log --oneline 9e69464c..HEAD: SB5 with OB3, SB11 with OB4 and SB20, other finding 2, SB19, SB8, the money review's figures, other finding 5) and left uncommitted changes to docs/OPERATIONS.md, remitwatch/selfcheck.py and tests/test_audit_second_payer_more.py (its task list had SB2 with OB2 in progress and SB21 still to do): read git diff; keep what holds up (test first), finish it and commit. Check each of its commits as a reviewer would (its test fails without the fix: undo, run, restore exactly), keep what holds, fix what does not, then finish what is left. Report its commits with your own in your return (they are this round's answer too). Scratch tests (tests/test_scratch_*.py) are probes: never commit them; move them to /tmp/claude-0/s/878973820359/scratchpad/gsa_scratch/ when done."}, {"name": "critic5", "kind": "audit2", "wt": "/home/user/Billing-Optimizer/.claude/worktrees/g4-critic5", "branch": "g4-critic5", "base": "5a4e0ae9d89814f2c7e0f776f2405add15153654", "answerFirst": true, "open": "VERIFY, THEN FIX, the five findings the critic of verify_unread.js raised on 11 Dec, none verified yet, all about the weekly audit's figure (not the billers' lists): critic-1, the G2211 rule leaves out only two cases where detection lists a G2211 denial only on an information reason at a payer that usually pays it; critic-2, SHORT_PAY_SQL reads a payment the payer later reversed, and a re-adjudication onto the patient's share is not seen as made up; critic-3, b0a0812's second lesion exception is reached only in the wrong cases; critic-4, _second_denials files a second payer's denial as the first payer's turn, so _one_per_kind drops one payer's dollars; critic-5, ARCHITECTURE.md lists audit versions 2 and 3 only. Their full text: the critic agent's result in /home/user/Billing-Optimizer/plans/progress/money-gaps/wip/results/verify_unread.json and the entry 'verify_unread.js finished at 13:45' in /home/user/Billing-Optimizer/plans/progress/money-gaps/wip/README.md. Work on release 1's head 5a4e0ae9. For each: write an invented-data test of the claimed case; if it fails for the claimed reason the finding is real: fix it narrowly with that test and a break check; if it passes, report it refuted with the reason. A branch in flight may already fix one (short payments g-short_payments, write-offs g-writeoffs, second payer audit g3-second_audit: read their commit subjects with git log 0a348cbd..&lt;branch&gt;): say so where it does, and do not build the same fix twice.", "unreviewed": [], "notes": "This branch is built on release 1's head 5a4e0ae9 (merge/money-gaps, release 1's code) and merges into merge/money-gaps after its gate, with a review of every resolution. A LOST EARLIER ROUND: this same step was done on 16 and 17 Dec and lost with its container before anything was saved (no commit hash it names exists). What survives of its report is in /home/user/Billing-Optimizer/plans/progress/money-gaps/wip/results/lost_17dec.md ('The rest of the list' and 'Verdicts and outcomes the session noted'). Use it as a guide to the cases and the fixes it found, but check everything again yourself: nothing in it was kept.", "dirty": "A FIRST TRY OF THIS SAME ANSWER was cut off by the five-hour usage limit on 17 Dec (the container restarted after; the worktree kept its state). It made three commits (git log --oneline 5a4e0ae9..HEAD: critic-1, critic-2, critic-4) and left uncommitted work on critic-3 and critic-5: staged changes to docs/OPERATIONS.md, docs/TROUBLESHOOTING.md, remitwatch/selfcheck.py and tests/test_audit_money_rules.py, an unstaged change to ARCHITECTURE.md, and three untracked scratch tests (tests/test_scratch_c5_*.py). Read git diff --cached and git diff: keep what holds up (test first), finish it and commit. Check each of its commits as a reviewer would (its test fails without the fix: undo, run, restore exactly), keep what holds, fix what does not, then finish what is left. Report its commits with your own in your return (they are this round's answer too). Scratch tests (tests/test_scratch_*.py) are probes: never commit them; move them to /tmp/claude-0/s/878973820359/scratchpad/gc5_scratch/ when done."}, {"name": "r1_leftovers", "kind": "list", "wt": "/home/user/Billing-Optimizer/.claude/worktrees/g4-r1left", "branch": "g4-r1left", "base": "5a4e0ae9d89814f2c7e0f776f2405add15153654", "answerFirst": true, "open": "RELEASE 1'S LEFTOVERS (release 1 is on main since 14 Dec; its release review and fix round left these open). (a) story_export-1 and story_export-2: the story and export area's findings with those ids in /home/user/Billing-Optimizer/plans/progress/money-gaps/wip/results/release1_review.json. (b) amounts-3 with its review's N1 and N2: /home/user/Billing-Optimizer/plans/progress/money-gaps/wip/results/release1_fix_round.json, entry review1:r1_amounts; an unfinished answer to it is in /home/user/Billing-Optimizer/plans/progress/money-gaps/wip/scratch/amounts3_wip/ (a start, not a fix: read it and keep only what holds up). (c) The lows: G1 (/home/user/Billing-Optimizer/plans/progress/money-gaps/wip/results/release1_states_n3.json), the bonus check's room (release1_fix_round.json, entry review1:r1_unposted), story_export-3 and -4, patient-2 and -3, audit-2, critic-4 and critic-5, amounts-4 to amounts-6 (release1_review*.json in the same folder). Not amounts-1: it waits on the owner's choice (a Medicaid missing referral whose own lines disagree: 'size not known' or the year's middle amount instead of the full charge): leave it and say so. Work on release 1's head 5a4e0ae9. Each finding: read it in full, a failing invented-data test first, the fix, a break check; a finding that no longer holds on release 1's head is reported refuted with the test that shows it.", "unreviewed": [], "notes": "This branch is built on release 1's head 5a4e0ae9 (merge/money-gaps, release 1's code) and merges into merge/money-gaps after its gate, with a review of every resolution. A LOST EARLIER ROUND: this same step was done on 16 and 17 Dec and lost with its container before anything was saved (no commit hash it names exists). What survives of its report is in /home/user/Billing-Optimizer/plans/progress/money-gaps/wip/results/lost_17dec.md ('The rest of the list' and 'Verdicts and outcomes the session noted'). Use it as a guide to the cases and the fixes it found, but check everything again yourself: nothing in it was kept."}]}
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
${(prior ? st.dirty2 : st.dirty) || 'It must be clean (git status) when you start.'}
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