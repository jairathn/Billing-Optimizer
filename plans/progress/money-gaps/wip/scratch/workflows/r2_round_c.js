export const meta = {
  name: 'r2-round',
  description: 'Bring release 2\'s groups (audit and detection) to their gate: answer the open reviews test first, then a fresh skeptic per round that names any commit to leave out',
  phases: [
    { title: 'Answer', detail: 'a builder answers the open findings in the stream\'s own worktree, test first' },
    { title: 'Review', detail: 'a fresh skeptic in its own worktree checks each finding and the new commits, and names what stays out' },
  ],
}
const ARGS_ = {"slots": 2, "release": 2, "streams": [{"name": "denials", "kind": "audit2", "wt": "/home/user/Billing-Optimizer/.claude/worktrees/g-denials", "branch": "g-denials", "base": "0a348cbd", "answerFirst": true, "open": "THE LATEST REVIEW (review2 of round B, 18 Dec; in full in /home/user/Billing-Optimizer/plans/progress/money-gaps/wip/results/r2b_round.json, stream 'denials', reviews[1], with the round's answers before it) said fix. Answer its medium finding first; the lows if quick. Its scratch folder (probes, candidate diffs) moved to /tmp/claude-0/s/878973820359/scratchpad/rB_gate_denials_2/ and the review before it to /tmp/claude-0/s/878973820359/scratchpad/rB_gate_denials_1/: read them, copy a probe under tests/ to run it, never commit a scratch file. W was there before the branch: still fix it here, test first, as the review suggests (its candidate is w_whole_claim_candidate.diff; check it against detection's lineless branch of run_claim_rules before taking it). LDUP has a candidate too (l_dup_bill_rows_candidate.diff). What it left open: {\"answered_not_fixed\": [{\"id\": \"fourth-fix not_done: DN9 follow-up (1), the audit reads no claim-level-only answer\", \"severity\": \"low\", \"status\": \"not_fixed\", \"why\": \"No commit changes the audit for this. Earlier reviews called it not blocking. It is the same work as L1: sizing a claim with no lines from its own 837's services. It needs AUDIT_VERSION and new audit words.\"}, {\"id\": \"owner's CO-18 question (does a copy denial of a resend open a new window?)\", \"severity\": \"low\", \"status\": \"not_fixed\", \"why\": \"Needs the owner. Left as it is, as asked. The carry rules here decide only moved against removed, and they open no window.\"}, {\"id\": \"fourth-fix not_done: void_takebacks ignores the reversal's own amount and the payer's claim number\", \"severity\": \"low\", \"status\": \"not_fixed\", \"why\": \"Unchanged. Neither I nor the fixer found a case where it changes the reading.\"}, {\"id\": \"L1 (a bare claim's removal is on the report with $0)\", \"severity\": \"low\", \"status\": \"not_fixed\", \"why\": \"Left on purpose. The bare item has no amount anywhere (list, drawer, audit). Fixing it needs a claim with no lines sized from its own 837, the same design as follow-up (1). It stays visible: one item at $0 on the report, and docs/OPERATIONS.md says so.\"}, {\"id\": \"counts on real data (N1, GD2-A, L1 shapes)\", \"severity\": \"low\", \"status\": \"not_fixed\", \"why\": \"The private copy is not available to me. The session should measure the merged head there: short or paid items whose payment was reversed under another payer id of the same name, then resent and denied as a whole claim; bare duplicate denials of a resend where the bill's only standing primary payment is on another date; whole-claim items whose resend another payer, or another payer id, denied with no service lines (W); and bare charge_removed items at $0 on the staff report.\"}], \"new_findings\": [{\"id\": \"W\", \"severity\": \"medium\", \"summary\": \"This was there before the branch (the same at 0a348cbd). No commit is to blame and none needs to leave the release. It is the whole-claim twin of N3. settled._carried_answer computes `bare = _bare_settled(fx, day) if line else \\\"\\\"`, so a whole claim's item carries a whole-claim denial with no service lines only from its own payer (the loop's `own` set, by payer id, else name). Detection's lineless branch of run_claim_rules settles any payer's such denial with no item when one of these holds: a primary payment of the bill after it, a duplicate's top reason while the bill stands paid, or another payer's payment on that claim id. When another payer, or another payer id of the same company, gives that denial, nothing follows the resend. _rebill then reads the resend's 837 as a new bill, the item is done as charge_moved, and the person's removal is on no report. The audit's denials row holds nothing and shows no gap, so the miss is silent. The new docs paragraph says the first item carries such an answer, which is true only for line items. Fix (1 line plus 1 unit assertion): `bare = _bare_settled(fx, day)` for every item. The gate on the resend's own 837 having carried the item's service, and the mirror of detection's conditions, are unchanged. Candidate: /tmp/claude-0/s/878973820359/scratchpad/rB_gate_denials_2/w_whole_claim_candidate.diff.\", \"scenario\": \"Invented data. TESTCARE HEALTH (TC001) denies the visit's claim C001 as a whole (status 4, its 99213 line CO-27) on Mar 20; it is listed Apr 1 as CLAIM_DENIED_UNPAID. The practice bills OTHERPLAN HEALTH (OP001): the biopsy of the same bill on C003, paid $100 as primary on Oct 20, and the visit on C002 (837 Oct 1). OTHERPLAN denies C002 with no service lines (claim-level CO-31) on Oct 15. A person takes the visit's charge off in EMA (newest posting Oct 20). Analysis Nov 22 at head: C001 is done charge_moved, no C002 item, staff report (0, $0), audit denials row held 0 and gap 0. The same happens with CO-18 while the biopsy's earlier payment stands, and with TESTCARE's own other payer id (TC002) denying C002 as a duplicate while its payment of the biopsy on C003 stands. Results are the same on the file, compact and image stores, on 3.13 and 3.12 (3.11: file and compact). With the candidate: C001 is charge_removed and the report shows (1, $90) in all 9 cases. The guards pass at head and with the candidate: another payer's or payer id's bare CO-31 with no payment on the bill is C002's own item, done charge_removed, on the report once. With the candidate, test_audit_more_denials, test_guard_a_settled, test_states, test_settled_elsewhere, test_settled_in_ema and every earlier probe pass (682 plus 229), except the one unit assertion that pins today's scope (line 2051, the whole claim's item and OTHERPLAN's duplicate); the diff updates it and adds a CO-16 counter-assertion. Tests: /tmp/claude-0/s/878973820359/scratchpad/rB_gate_denials_2/test_gate2_probes.py (test_w_*).\"}, {\"id\": \"LDUP\", \"commit\": \"aee7fb18\", \"severity\": \"low\", \"summary\": \"_dup_of_processed reads the resend claim's top reason from the item's own dates only (rows + day_rows). Detection's run_claim_rules counts every line of that claim (claim_adj plus all its lines' reasons). This is the same kind of mismatch GD2-A fixed for _bare_settled. When the resend claim spans another date whose lines carry another reason more often than the duplicate's, detection's top reason is not a duplicate and C002 is its own item, while the states read CO-18 and carry it. The removal can then be on the report twice. It needs a resend claim with several dates of service and mixed reasons, which is rare. Fix (1 line): read the claim's lines from r835's bill_rows, falling back to rows + day_rows. Candidate: /tmp/claude-0/s/878973820359/scratchpad/rB_gate_denials_2/l_dup_bill_rows_candidate.diff.\", \"scenario\": \"Invented data. TC001 bundles the visit on C001 (CO-97, $90 allowed, nothing paid) beside a biopsy it paid (Mar 20, listed Apr 1). C002 resends the visit (Mar 2) with a destruction of Mar 9 on two lines, and TC001 denies C002 as a whole on Oct 15: the visit CO-18, each destruction line CO-16. The visit's charge is taken off in EMA. At head: C001 charge_removed and C002 charge_removed, staff (2, $285). With the candidate: C001 charge_moved and C002 charge_removed, staff (1, $195), on all three stores. The rv4 and branch duplicate cases still pass with the candidate (31 passed). Probe: test_l_dup_of_processed_reads_only_the_items_dates_of_a_two_date_resend in the same file.\"}]}", "unreviewed": [], "notes": "Round B's answers and reviews of this branch are in /home/user/Billing-Optimizer/plans/progress/money-gaps/wip/results/r2b_round.json (stream 'denials'). Earlier rounds: the files they name. Scratch tests go to /tmp/claude-0/s/878973820359/scratchpad/denials_scratch_c/ (outside the repository) when you are done; never commit one."}, {"name": "unanswered", "kind": "audit2", "wt": "/home/user/Billing-Optimizer/.claude/worktrees/g2-unanswered", "branch": "g2-unanswered", "base": "0a348cbd", "answerFirst": true, "open": "THE LATEST REVIEW (review2 of round B, 18 Dec; in full in /home/user/Billing-Optimizer/plans/progress/money-gaps/wip/results/r2b_round.json, stream 'unanswered', reviews[1], with the round's answers before it) said fix. Answer its medium finding first; the lows if quick. Its scratch folder (probes, candidate diffs) moved to /tmp/claude-0/s/878973820359/scratchpad/rB_gate_unanswered_2/ and the review before it to /tmp/claude-0/s/878973820359/scratchpad/rB_gate_unanswered_1/: read them, copy a probe under tests/ to run it, never commit a scratch file. NEW-3 is about d736c184: fix it forward in place (the review's prototype is proto_print_batch.diff), keeping that commit's other effect (a Payment Pending export newer than an A/R Rejected is read as reached). Check NEW-4 with a probe. What it left open: {\"answered_not_fixed\": [{\"id\": \"Round 2 low residual: f8626ae, the plan's limit can date a line earlier than detection\", \"severity\": \"low\", \"status\": \"not_fixed\", \"why\": \"Unchanged. The fix belongs in detection: pass EMA's plan to G8's dating.\"}, {\"id\": \"Round 2 low residual: claim_statuses by link does not read the claim-status export\", \"severity\": \"low\", \"status\": \"partly\", \"why\": \"d736c184 reads the export's status for the claim P1 chases. The by-link read that G8 shares is unchanged.\"}, {\"id\": \"Round 2 low residual: lines keyed link:<n> whose 837 went out are judged by their first charge\", \"severity\": \"low\", \"status\": \"not_fixed\", \"why\": \"Unchanged. No stored bridge from the EMA claim to the 837's bill.\"}], \"new_findings\": [{\"id\": \"NEW-3\", \"severity\": \"medium\", \"commit\": \"d736c184\", \"summary\": \"_cov_unanswered reads a print-batch word in the exports as 'never sent' only when the whole bill has no send on file (facts.sends(): every claim id's 837s and the exports' submission dates). P1 reads it per claim. The submission it chases is unsent when it has no submission date of its own and no 837 of its own claim id (detect.run_ema_open_claims: batched = not k['sent'] and PRINT_BATCH; unsent = batched and r8 is None). P1 then lists it as REJECTED_PRE_PAYER ('In EMA's print batch'), dated by the first-filing limit. So when a bill's first submission went out and its newer submission sits in the print batch, the audit reads the line as reached. After the limit it counts a gap to the appeal window, and that gap names P1's expired item. This is money counted as recoverable that detection treats as lost. It is a regression against the commit before (a716081d). There, the A/R's 'Batched for Printing', newer than the first send, dated the line by the limit as P1 does. This also goes against the commit's own words ('as P1 reads it'). Suggested fix: export_statuses records whether the chased claim id has a send of its own (a submission date in the exports, or a non-void 837 of that claim id). The audit then reads a print-batch word as not_sent when the chased claim has no send of its own. A prototype (/tmp/claude-0/s/878973820359/scratchpad/rB_gate_unanswered_2/proto_print_batch.diff) turns the probe green and keeps all 252 tests of tests/test_audit_unanswered_more.py green. Test: the case below side by side on three stores, with its control.\", \"scenario\": \"Invented data, real detection, on file, compact and image (also on 3.12, and on 3.11 for file and compact). Anthem bill ZZ00T0398, 99213 $150, service 2026-01-05, charged Jan 6. C001 went out by 837 on Jan 8; the export of Jan 15 gives C001 submission Jan 8 and Payment Pending. C002, the bill made again, is in the export of Mar 15 as 'Batched for Printing', with no submission date and no 837. Production (Jan 20) and the A/R (Jan 25, claim C002) say Batched for Printing. No answer, and a newer 835 is on file. On 2026-06-10, detection lists REJECTED_PRE_PAYER for ZZ00T0398C002, expired, last day 2026-04-05. At head, the audit counts line ZZ00T0398|2026-01-05|99213 as a gap of $80 to 2028-04-05 and names that expired finding. At a716081d the line is past its window on 2026-04-05, which agrees with detection. Control: with C002 given a submission date of Mar 10, detection lists NO_ANSWER work_now to 2028-04-09 and the audit lists the line by it, on both commits. Probe: /tmp/claude-0/s/878973820359/scratchpad/rB_gate_unanswered_2/test_zz_gate2_probe.py (copy it under tests/ to run it).\"}, {\"id\": \"NEW-4\", \"severity\": \"low\", \"commit\": \"d10ca285\", \"summary\": \"An extension of the builder's residual 1, reasoned from the code and not probed. Take an exports' claim whose newest export gives a submission date but no status word, so P1's export_at is ''. P1's report check then treats any A/R or Production 'Rejected' as newer and lists REJECTED_PRE_PAYER, dated by the limit. The audit reads that Rejected, older than the exports' submission date, as sent_since, which runs the appeal window. After the limit the audit counts a gap while P1's item has expired. Detection's reading is the quirk here: a submission after the rejection reached the payer. The lasting fix is in P1's report check. This depends on whether EMA's exports at the practice always carry a status, which I could not check.\", \"scenario\": \"Invented, from the code: C001 has an 837 on Jan 8. Production (Jan 20) and the A/R (Jan 25) say Rejected. The charge export of Feb 5 gives submission Feb 1 and no claim status, and no Claim & Claim Status export is loaded. P1: rejected, last day 2026-04-05. Audit: Jan 25 <= Feb 1, so sent_since, a gap to 2028.\"}]}", "unreviewed": [], "notes": "Round B's answers and reviews of this branch are in /home/user/Billing-Optimizer/plans/progress/money-gaps/wip/results/r2b_round.json (stream 'unanswered'). Earlier rounds: the files they name. Scratch tests go to /tmp/claude-0/s/878973820359/scratchpad/unanswered_scratch_c/ (outside the repository) when you are done; never commit one."}]}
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