export const meta = {
  name: 'r2-round',
  description: 'Bring release 2\'s groups (audit and detection) to their gate: answer the open reviews test first, then a fresh skeptic per round that names any commit to leave out',
  phases: [
    { title: 'Answer', detail: 'a builder answers the open findings in the stream\'s own worktree, test first' },
    { title: 'Review', detail: 'a fresh skeptic in its own worktree checks each finding and the new commits, and names what stays out' },
  ],
}
const ARGS_ = {"release": 2, "slots": 2, "streams": [{"name": "unposted_detect", "kind": "detection", "wt": "/home/user/Billing-Optimizer/.claude/worktrees/g2-unposted_detect", "branch": "g2-unposted_detect", "base": "5a4e0ae9d89814f2c7e0f776f2405add15153654", "answerFirst": true, "open": "THE LATEST REVIEW of this branch (18 Dec; in full in /home/user/Billing-Optimizer/plans/progress/money-gaps/wip/results/r2rest_round.json, stream 'unposted_detect', reviews[0], with the first answer's commits, outcomes and notes in answers[0]) said fix. Its scratch folder (probes) moved to /tmp/claude-0/s/878973820359/scratchpad/rest1_gate_unposted_detect_1/: read it, copy a probe under tests/ to run it, never commit a scratch file. Answer its three medium findings (N3, N1, N2) first, then the lows L1 to L5 if quick. What it left open: {\"answered_not_fixed\": [], \"new_findings\": [{\"id\": \"N3\", \"severity\": \"medium\", \"commit\": \"94bfe1fd (the NP11 branch in selfcheck._no_route); 177779ec and 7ab668ea (their item kinds have no way to leave)\", \"summary\": \"An unposted-payment item a biller has set to In progress stays on Work now after the biller posts the money in EMA. It leaves only when a person closes it. This affects multi-claim (NP6) items, partly posted (K8) items, split-check members and items from 835s with no trace number. _posted_in_ema compares EMA's checks on the trace with the 835's whole claim_paid_total, so none of these kinds can ever qualify. The NP11 branch then blocks facts_changed, the route that let the NP6 and partial items leave at 72e79d93. Items nobody worked leave correctly (retired:unposted_explained). The OPERATIONS.md text, which says a worked item leaves when EMA posts the payment, is not true for these kinds.\", \"scenario\": \"Invented data, file store. Check 880000xxx pays claim 1 $100 and claim 2 $50. EMA posted claim 1 only, so there is a $50 item. A biller sets it to In progress, then posts the $50 under the check. On the next run C4 no longer lists it, but the self-check keeps it on Work now with no route (vanished by_signal REMIT_NOT_POSTED 1). At 72e79d93 the same case went to done by facts_changed. The same happens to a split member ($80 on the second 835 under a shared number, later posted under that number), an 835 with no trace ($90, later posted under check EFT0000777) and an NP6 item. A one-claim item still leaves through posted_in_ema. Suggested fix: in the branch, and for split and trace-less items, let a worked item go to done with its proof rows when C4 reports it explained now (unposted_explained: EMA's postings on its claims, or under its own checks, cover the shortfall). Keep it while C4 still sees the money missing. Test each kind on both store kinds.\"}, {\"id\": \"N1\", \"severity\": \"medium\", \"commit\": \"177779ec\", \"summary\": \"Regression: when payers of two different families share one check number, a posting EMA files under one family's plan name is not counted for the other family's 835. The result is a false 'not posted' item. K8 and _posted_elsewhere cannot catch it, because both ignore postings under a number an 835 carries (in_835=1).\", \"scenario\": \"Invented data. A BCBS 835 under PAPER0001 pays claim 1 $100. A 'TESTCARE ADMINISTRATORS' 835 (the Self-funded plan TPAs family) under PAPER0001 pays claim 2 $70. EMA posted both under PAPER0001, filed under the BCBS plan name (the plan the TPA administers). Head: item 'Paid $70.00 by TESTCARE ADMINISTRATORS ... not posted in EMA' on Work now for $70, and the BCBS 835 counted over by $70 (over_n 1, 7000). Base: no item. Suggested fix: before listing an 835 from a family with no EMA check of its own on the shared number, count as its own the postings under that number on its own bills that no other 835 of the number paid, and take them out of the other family's posted total.\"}, {\"id\": \"N2\", \"severity\": \"medium\", \"commit\": \"7ab668ea\", \"summary\": \"_no_trace_copies drops only exact copies, and Store.mark_superseded handles only 835s with a trace number. So a re-dated trace-less copy of a traced 835, or a second version of a trace-less 835, is judged as a separate payment. The same money is listed twice, or a false 'Overpaid ... paid the same lines twice' item is raised. Before NP10, trace-less 835s were not judged at all.\", \"scenario\": \"Invented data. (1) A traced 835 dated 03-20 and a trace-less copy dated 03-21 both pay claim 1 $90; EMA posted neither. Two items for $180, against $90 of money. (2) The same, but EMA posted the traced one: a false 'Overpaid $90.00 ... paid the same lines twice' item is raised on the trace-less copy, which could lead a biller to refund money that was paid only once. (3) Trace-less v1 (claim 1 $90) and v2 (claims 1 and 2, $160) from one payer on one day, EMA posted neither: $250 listed against $160. Suggested fix: treat trace-less 835s of one payer and date that share a claim as versions (keep the newest), and treat a trace-less 835 whose claims a traced 835 of the payer paid identically within a few days as a copy.\"}, {\"id\": \"L1\", \"severity\": \"low\", \"commit\": \"177779ec\", \"summary\": \"story._short_gap reads outside_box but not 'moved'. A split member posted short gets a drawer whose figures do not add up to the listed amount.\", \"scenario\": \"A split check: member B is posted $20 short after part of the check's room is moved to member A. The drawer's sentence leaves out the moved amount, so its figures do not reconcile to the $20 listed.\"}, {\"id\": \"L2\", \"severity\": \"low\", \"commit\": \"72e79d93\", \"summary\": \"NP6: when Production's posted-date box covers a claim only partly, left = diff - outside can understate what is still missing. The same thing happened before the change, so this is not a regression.\", \"scenario\": \"A check with 3 claims, one of them posted on the edge of Production's box; the outside amount is taken off in full although part of that claim is inside the box.\"}, {\"id\": \"L3\", \"severity\": \"low\", \"commit\": \"9c552ee5\", \"summary\": \"short_small can count a remainder of $1 or less left after offsets, while docs/OPERATIONS.md says '$1 or less is not counted'.\", \"scenario\": \"A check $30 short with $29.40 offset: 60 cents is counted in short_small_cents.\"}, {\"id\": \"L4\", \"severity\": \"low\", \"commit\": \"94bfe1fd and 177779ec (docs and wording)\", \"summary\": \"OPERATIONS.md says a worked item 'leaves only when EMA posts the payment, its remittance is replaced, or a person decides', which N3 shows is not true for some kinds. The phrase 'one of N remittances under this number' reads wrongly for placeholder or reused numbers. A trace made only of punctuation reads as 'no trace number'.\", \"scenario\": \"An item under a placeholder number such as 000000 shows 'one of 3 remittances under this number' for 835s from three unrelated months.\"}, {\"id\": \"L5\", \"severity\": \"low\", \"commit\": \"present before the branch\", \"summary\": \"A payer reusing a check number: if the older 835 was paid before Production's first check posting (outside 'since'), the newer 835 under that number, never posted, is compared against the old posting and reads as over-posted, so it is hidden.\", \"scenario\": \"The same payer uses 880000555 on 2025-04-10 (claim 1 $100, posted) and again on 2026-03-20 (claim 2 $80, never posted), and Production starts after the first one. The $80 is not listed.\"}], \"leave_out\": []}", "unreviewed": [], "notes": "This branch is built on release 1's head 5a4e0ae9 (merge/money-gaps, release 1's code) and merges into merge/money-gaps after its gate, with a review of every resolution. The audit's side of never posted is another branch (g2-unposted): do not change selfcheck.py's audit rules here. Earlier rounds of this branch: /home/user/Billing-Optimizer/plans/progress/money-gaps/wip/results/r2rest_round.json, stream 'unposted_detect'. Move your scratch tests to /tmp/claude-0/s/878973820359/scratchpad/work_unposted_detect/ when you are done.", "dirty": "A FIRST TRY OF THIS SAME ANSWER was cut off by the usage limit on 18 Dec, and a second try was stopped after 15 minutes on 21 Dec; the worktree kept their state. They made two commits after the review's head 9c552ee5 (git log --oneline 9c552ee5..HEAD: f6a53f17 for N3, 828a2bdd for N1) and left uncommitted changes to docs/OPERATIONS.md, docs/TROUBLESHOOTING.md, remitwatch/ema_checks.py, remitwatch/selfcheck.py and tests/test_detect_unposted_more.py (most likely N2 and some lows in progress), and four untracked scratch tests (tests/test_scratch_n3.py, _n3b.py, _l1.py, _l3.py). Read git diff: keep what holds up (test first), finish it and commit. Check each of their commits as a reviewer would (its test fails without the fix: undo, run, restore exactly), keep what holds, fix what does not, then finish what is left. Report their commits with your own in your return (they are this round's answer too). Scratch tests are probes: never commit them."}, {"name": "unanswered_detect", "kind": "detection", "wt": "/home/user/Billing-Optimizer/.claude/worktrees/g2-unanswered_detect", "branch": "g2-unanswered_detect", "base": "5a4e0ae9d89814f2c7e0f776f2405add15153654", "answerFirst": true, "open": "THE LATEST REVIEW of this branch (18 Dec; in full in /home/user/Billing-Optimizer/plans/progress/money-gaps/wip/results/r2rest_round.json, stream 'unanswered_detect', reviews[0], with the first answer's commits, outcomes and notes in answers[0]) said fix. Its scratch folder (probes) moved to /tmp/claude-0/s/878973820359/scratchpad/rest1_gate_unanswered_detect_1/: read it, copy a probe under tests/ to run it, never commit a scratch file. Do it in this order, each step committed before the next. (1) NEW-1 (medium): fix it forward on this branch as the review suggests (a person's decision on a denial item of the same service carries the line), so that neither d189d4bf nor 31eb3d7c has to leave. (2) The lows NEW-2 to NEW-6, if quick. (3) NA1 (high): BUILD IT NOW. The first answer returned a precise design (answers[0].outcomes, id NA1; read it in full) and its review called that design right: a line-level never-answered rule as an extension of G8 and of P2 (the 837 pass), under their own signal NO_ANSWER, on a claim the payer answered on its other lines, with every guard the design and the reproducer's fix_risk name (plans/progress/money-gaps/readers/reproduce_unanswered_in_filing_limit.json, id NA1): the remainder answered by a later 835, a line answered with CO-97, a line matched by its original procedure code, a date read from DTM*472 or a one-day period, a G2211 beside a visit billed with modifier 25, 99024, a code under the payer's policy, an answer under 60 days old, the owner's rarely paid and code decisions, a person's decision on the same service (NEW-1's fix), and one item per claim that names the lines the answer left out. Write the guard tests first, on the file store and the compact image. The step (story.py), the kind of work, the amount (list and drawer agree), the last day, the proof rows of every automatic closure, the waiting view and docs/OPERATIONS.md follow the rule. NA1's commits go LAST on the branch and stand on their own, so that they can be left out without touching the rest if their review does not accept them. If a guard cannot be made to hold, stop, commit nothing of NA1, and say precisely why. What the review left open: {\"answered_not_fixed\": [{\"id\": \"NA1\", \"severity\": \"high\", \"status\": \"not_fixed\", \"why\": \"Nothing built; the builder returned the design, as this round allowed. The design is precise and extends G8 and P2 under their own signals. It replaces G8's bill-level 835 skip (bills835, _name_day_codes_835) with a per-line check, matched on original_procedure_code and dated by LINE_DAY_SQL with one-day periods (the NA10 risk). It keeps the 60-day wait and the first-filing limit. It skips G2211 beside a modifier-25 visit, 99024, payer-policy codes, CO-97 and a later 835. It does the same in P2, and lists the guard tests to write first on both stores. No commit is about NA1, so nothing leaves the release for it. The audit part (NA1c) belongs to selfcheck, on the g2-unanswered branch.\"}], \"new_findings\": [{\"id\": \"NEW-1\", \"commit\": \"d189d4bf\", \"severity\": \"medium\", \"summary\": \"A person's decision on E2's item is bypassed. NA9's claim-level NO_ANSWER for the same line waits under E2's EMA_DENIED (once.listed_once C10) only while that item is listed. Once a biller lets the E2 item go (dismissed) or marks it lost, the next run puts the NO_ANSWER for the same line on Work now, for money the person just decided on. If marked lost, the same dollars sit both under lost and as recoverable. Release 1 gave no item, because G8 skipped any claim with an answered line. C10's decided_on path only covers remainder_also_on items decided by the clock or the payer, so nothing holds the line. Deploying release 2 would also bring back every E2 line already let go.\", \"scenario\": \"Invented EMA claim 327 (tests' _partial_world, status Payment Pending): Blue Cross visit of 2026-03-02, a 99213 for $150 paid $80 plus CO-45 on 2026-04-01, and a 17000 for $120 with nothing posted. Run on 2026-06-10: EMA_DENIED 17000 is work_now and NO_ANSWER is listed_under. apply_status(EMA_DENIED, 'dismissed' or 'lost'). Run on 2026-06-11: NO_ANSWER is open, work_now, state_rule open, procedure_code 17000, beside EMA_DENIED accepted/person_let_go. Same result on the file store and the compact image. Probe: /tmp/claude-0/s/878973820359/scratchpad/rest1_gate_unanswered_detect_1/test_probe_gate1.py::test_probe_person_lets_the_left_unpaid_item_go_then_never_answered_item_surfaces. With remitwatch/ from 5a4e0ae9 the same probe passes (no NO_ANSWER).\"}, {\"id\": \"NEW-2\", \"commit\": \"fc2a7ad5\", \"severity\": \"low\", \"summary\": \"An old Rejected status for a quiet payer group is counted unseen as 'payer_quiet', not listed. The Data tab's words say EMA cannot show whether the payer answered, for a claim EMA says never reached the payer. A fresh Rejected status for the same payer is listed by C3f whatever the payer's postings. The claim is counted with its dollars and is not silent, and the quiet logic is defensible (a resend's answer may be unposted), so this is low. It needs a claim whose status was already more than 14 days old when first read (late Production, first install), or whose C3f item is no longer open.\", \"scenario\": \"Invented: Testcare Health last posted 2026-03-15. EMA claim 340, a 99213 of 2026-04-06, called Rejected in a Production of 2026-04-20, no A/R row. Run on 2026-06-10: no item; ema:unanswered_unseen by_reason payer_quiet is n 1, 15000 cents. Control: an A/R of 2026-06-01 calling it Rejected gives REJECTED_PRE_PAYER. Probes: test_probe_old_rejected_status_quiet_payer and test_probe_fresh_rejected_status_quiet_payer_control.\"}, {\"id\": \"NEW-3\", \"commit\": \"31eb3d7c\", \"severity\": \"low\", \"summary\": \"The unseen protos are removed before _g8_one_service, so one patient's service billed on two EMA claims is counted twice in the unseen figure. In listing mode the newer charge carries it as one item. While Production is stale, every rebilled pair is counted twice. Only a count's dollars are wrong; no item moves.\", \"scenario\": \"Invented: the same patient's 99213 of 2026-02-02 on EMA claims 342 (charged 02-04) and 343 (charged 02-20), Testcare, neither answered. Payer quiet: unseen payer_quiet is n 2, 30000 cents. Payer not quiet: one NO_ANSWER (claim 343). Probe: test_probe_same_service_on_two_ema_claims_unseen_counts_once.\"}, {\"id\": \"NEW-4\", \"commit\": \"d189d4bf\", \"severity\": \"low\", \"summary\": \"This is the reproducer's named fix_risk, and only its overpaid variant is guarded. Say EMA posts the payer's whole check on one line, below that line's charge and with no write-down. No balance goes negative, so the other line is listed as never answered though the payer paid it. The item's step (read the EOB first, then post it) is right for fixing EMA's books, so this is low.\", \"scenario\": \"Invented claim 344: 99213 for $150 posted $130 paid, no CO-45; 17000 for $120 with nothing posted. Run on 2026-06-10: NO_ANSWER for 17000. Probe: test_probe_whole_check_on_one_line_under_its_charge.\"}, {\"id\": \"NEW-5\", \"commit\": \"d189d4bf\", \"severity\": \"low\", \"summary\": \"answered_in_part dates the claim by its first answer, not its newest. An old denial followed by a recent payment skips the 60-day wait, and the hint and the drawer's step point to the old EOB and its check.\", \"scenario\": \"Invented claim 345: 99213 given a $0 CO-16 row on 2026-03-20, then paid on 2026-05-25; nothing on the 17000. Run on 2026-06-10, when the newest answer is 16 days old: listed now, and the hint says 'answered 99213 on 2026-03-20 (check ending 1345)'. Probe: test_probe_first_answer_old_newest_answer_new.\"}, {\"id\": \"NEW-6\", \"severity\": \"low\", \"summary\": \"The self-audit and detection disagree on NA9's claims that EMA calls paid. selfcheck._cov_unanswered skips any EMA line whose claim status is paid, settled, void or gave_up. On a Resolved/Paid claim, NA9 lists the open 17000 but the audit has no row for it, so it is outside the audit's 95% coverage figure (an undercount, not a gap). selfcheck belongs to the g2-unanswered branch; nothing to change here.\", \"scenario\": \"Invented claim 320 (Resolved/Paid, 99213 paid, 17000 open). After detection and selfcheck.self_audit(force=True): no selfcheck_audit_items row for the claim, while NO_ANSWER 17000 is work_now. For contrast, NA7's line shows as 'listed' by its item and NA4's quiet claim as a 'gap' with no item. Probe: test_probe_audit_agrees.\"}], \"leave_out\": [{\"commit\": \"d189d4bf\", \"subject\": \"A claim the payer answered on one line keeps its other lines on the list\", \"why\": \"NEW-1 (medium): after a person lets an E2 item go or marks it lost, NA9's NO_ANSWER brings the same line back to Work now. Reverting it alone does not apply cleanly at the head: 31eb3d7c edits the lines it added (conflicts in docs/OPERATIONS.md, remitwatch/detect.py, remitwatch/ema_checks.py and tests/test_detect_unanswered_more.py). Reverting 31eb3d7c and d189d4bf together applies cleanly, and the six test groups pass on Python 3.13 (2,200 passed, 1 skipped, as before). The better course is a small fix on top: in once.listed_once C10, or in G8 and _answered_rule, treat a person's decision on a denial item of the same service as carrying the line. Then neither commit needs to leave.\", \"reverts_cleanly\": false}, {\"commit\": \"31eb3d7c\", \"subject\": \"A claim only Production shows is counted when Production cannot judge it\", \"why\": \"Right on its own (lows only: NEW-3). It is listed only because it is built on d189d4bf's lines. Leaving out d189d4bf takes it along unless it is rebased onto fc2a7ad5 (cherry-picking it there conflicts in the same four files). It is the branch's tip, so reverting it alone is clean. Keep it if NEW-1 is fixed on top.\", \"reverts_cleanly\": true}]}", "unreviewed": [], "notes": "This branch is built on release 1's head 5a4e0ae9 (merge/money-gaps, release 1's code) and merges into merge/money-gaps after its gate, with a review of every resolution. The audit's side of never answered is another branch (g2-unanswered): do not change selfcheck.py's audit rules here. The branch is clean at 31eb3d7c. The audit side of NA1 (a G2211 beside a modifier 25 visit, NA1c) is on branch g2-unanswered (accepted at e200996c): read it there (git show g2-unanswered:remitwatch/selfcheck.py), never change it here. Earlier rounds of this branch: /home/user/Billing-Optimizer/plans/progress/money-gaps/wip/results/r2rest_round.json, stream 'unanswered_detect'. Move your scratch tests to /tmp/claude-0/s/878973820359/scratchpad/work_unanswered_detect/ when you are done."}]}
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